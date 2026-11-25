# OM F3: the orb fetches, confirms, installs and reports app and firmware work

## Goal

Slice OM firmware step 3 of `docs/specs/om-fw-design.md` (§4 F-D1 F-D2 F-D4 F-D5 F-D6, §5 F4 F5 F7): the Studio Mode glue (`main/net/orb_studio.c`) acts on what F1 reads. App items: refuse what is not strictly newer, download, confirm on the glass (install: with the downloaded container's capabilities), install through the installer's own signature check, report. Firmware items and the session's fetchable firmware offer: refuse what is not strictly newer, confirm on the glass first, stream the image from the site into the F2 stager (policy SITE), report, restart. A check-in answer with `work: true` opens one session. The bodies carry `lan` and `fetch`.

## Read first

- `docs/specs/om-fw-design.md` (all), and `docs/specs/om-fw-1-grammar.md`, `docs/specs/om-fw-2-stager.md` (what F1 and F2 built).
- `main/net/orb_studio.c` — `session_open`, `session_poll`, `take_delivery`, `delivered`, `update_app` (the app path to imitate: download into the card upload, `orb_app_upload_end`, `orb_app_install_post`, `job_wait`), `run_update`, `prompt`, `checkin`, `holds_of`, `report`, `download`, `dl_sink`, `dl_cancel`, `set_step`, `orb_jobs_reboot_soon`.
- `main/net/orb_studio_core.c` `orb_studio_core_prompt` (the session prompt's words today).
- `main/net/orb_ota_stage.h` (F2), `orb_version_order` (docs/signing.md §5).
- `main/app/orb_app_install.h` (`orb_app_install_post`, the upload API, its abort path), `main/app/orb_app_manifest.c` (reading a container header's caps), `orbapp_caps_names()`.
- `main/menu/orb_confirm.h` — `orb_confirm_ask(title, body, timeout_ms)`, its BUSY answer.
- `main/net/orb_net.c` — `s_ip` (the station address string the gate uses), and where `orb_studio_*` hooks are wired.
- `main/net/words.en.json` `orb.link.*` entries and `tools/host_link_pill_test.py` (the C-copy-held-by-test idiom).
- `tools/host_studio_test.py` lints (no call without the link; nothing filed before the hash matched; the update run stops at its first failure).

## Files owned

- modify: `main/net/orb_studio.c` — the behaviour below.
- modify: `main/net/orb_studio_core.c`, `main/net/orb_studio_core.h` — only: the prompt's firmware line for a fetchable offer, and the new glass word table (pure).
- modify: `main/net/orb_net.c`, `main/net/orb_net.h` — `const char *orb_net_sta_ip(void)` (a copy-safe getter of `s_ip`, `""` when none).
- modify: `main/net/words.en.json` — the `orb.link.*` entries below.
- modify: `tools/host_studio_test.py` — new lints and mutants.
- create: `tools/host_om_words_test.py` — the glass words held byte for byte.

## Contract

### Glass words (`main/net/words.en.json`, verbatim; the C table in `orb_studio_core.c` holds the same text)

| key | text |
|---|---|
| `orb.link.add-app-title` | `ADD APP` |
| `orb.link.add-app` | `Add {app} {version}? It asks for: {caps}. push: add  turn: not now` |
| `orb.link.add-app-nothing` | `nothing` |
| `orb.link.update-app-title` | `UPDATE` |
| `orb.link.update-app` | `Update {app} to {version}? push: update  turn: not now` |
| `orb.link.firmware-title` | `FIRMWARE` |
| `orb.link.firmware` | `Install firmware {version} over {running}? The orb restarts when it is done. push: install  turn: not now` |
| `orb.link.firmware-prompt` | `firmware {version}, then a restart. ` |

Report sentences (sent to the site; same file, same idiom): `orb.link.work-not-newer` `not newer than the installed version`, `orb.link.work-not-now` `not now on the orb`, `orb.link.work-no-slot` `no free app slot on this orb`, `orb.link.work-no-room` `not enough room on the card`, `orb.link.work-gone` `the site no longer offers this`.

`{caps}` is the comma-separated `orbapp_caps_names()` of the **downloaded** container's header, or `orb.link.add-app-nothing` when it declares none. The site's answer never supplies it. A body that would pass `ORB_CONFIRM_BODY_MAX` is cut at a word with `...` before ` push:` (the prompt's existing rule).

### Behaviour

- **Bodies:** `holds_of` sets `lan_ip = orb_net_sta_ip()` (F1's writer drops a non-private one) for the session and check-in bodies; the session body sets `fetch = true`.
- **Work items** in `session_poll`, after the theme deliveries of the same answer, in answer order; each reports with the report's `work` key (never `delivery`):
  - **app** (`k == ORB_STUDIO_K_APP`):
    1. installed row with this slug → `orb_version_order(installed, item.version)` must be NEWER, else report `ok:false` `work-not-newer`, nothing fetched. Not installed and the slot cap full → `work-no-slot`.
    2. room check as `run_update` does (`work-no-room`).
    3. download `P_APP + item.release` with `item.size`/`item.sha256` through the same `download(..., false, ...)` as `update_app` (a 404 → `work-gone`).
    4. confirm: new install → `orb.link.add-app-title` / `orb.link.add-app`; update → `orb.link.update-app-title` / `orb.link.update-app`; `ORB_CONFIRM_WAIT_MS`.
    5. YES → `orb_app_upload_end` + `orb_app_install_post` exactly as `update_app` (K1-3's signature check is the installer's; its refusal sentence is the report's). NO → abort the staged upload (the card is unchanged), report `ok:false, declined:true, sentence: work-not-now`. Timeout or BUSY → abort the upload, report nothing, remember the id so this session does not ask again (a ring of `ORB_STUDIO_SEEN_MAX`).
  - **firmware** (`k == ORB_STUDIO_K_FIRMWARE`): `orb_version_order(running, item.version)` NEWER or report `work-not-newer`; then confirm `orb.link.firmware-title` / `orb.link.firmware` (NO → `declined`; timeout/BUSY → nothing, remembered); YES → `fetch_firmware(version, size, sha256)`:
    - `orb_io_heavy_begin()`; `orb_ota_stage_begin(&s, size, ORB_OTA_SITE, version, sha256)`; GET `/api/orb/v1/firmware/<version>` with a sink that feeds the stager (a feed refusal stops the transfer); a broken transfer → `orb_ota_stage_abort`; then `orb_ota_stage_finish`; `orb_io_heavy_end()`.
    - success → report `ok:true`, then `orb_jobs_reboot_soon("site firmware update")`; refusal → report `ok:false` with `orb_ota_stage_why()`.
    - the idle timer pauses for the whole fetch (`orb_studio_sm_pause/resume`), as `run_update` does.
  - Firmware runs last in a poll's list (after apps), so a restart never cuts another item short.
  - Unknown kinds (`ORB_STUDIO_K_OTHER`) are skipped silently: no report, no download (they are not `takeable`; the existing theme path keeps its own words for themes).
- **Session offer:** when `s_upd.fw && !s_upd.fw_cable`, the prompt includes `orb.link.firmware-prompt` instead of the cable line, and the prompt is shown even when no app is offered; YES runs the app updates first (as today) then `fetch_firmware` with the offer's version, size and sha256 after the same NEWER check; NO reports `declined.firmware` as today.
- **Check-in `work: true`** (`s_cupd.work`): when linked, not in a session, and `s_checkin_on` → `orb_studio_start(false)` after the check-in's own work (seed, holds) is done.
- **Never** a path from site input: the app download path is `P_APP` + an id that passed `orb_studio_id_ok`; the firmware path `P_FIRMWARE` + a version that passed the firmware grammar; the card file comes from the container (the existing upload path).

## Acceptance criteria

1. `python3 tools/host_studio_test.py && python3 tools/host_studio_test.py --mutations` → rc 0; new lints: an app or firmware item is confirmed (`orb_confirm_ask`) before `orb_app_install_post` / `orb_ota_stage_finish`; the firmware confirm precedes `orb_ota_stage_begin`; `orb_version_order` precedes every fetch of a work item; work outcomes use the report's `work` key; `orb_jobs_reboot_soon` follows a successful finish only; the firmware fetch is bracketed by `orb_io_heavy_begin/end`; `orb_studio_start(false)` on `work` is gated by `s_checkin_on`; each with a caught mutant.
2. `python3 tools/host_om_words_test.py` → rc 0: every entry above exists in `main/net/words.en.json` and equals the C table byte for byte, both directions.
3. `python3 tools/host_ota_stage_test.py && python3 tools/host_confirm_test.py` → rc 0.
4. `make check-sandbox` → green apart from its named skips (the IDF build included).

## Out of scope

- The settings page and its door (F4); the hub; any remove path (OM-R1); theme delivery behaviour.
- Do not modify: `main/net/orb_ota_stage.c` (F2's; call it, do not change it), `main/sign/**`, `main/app/orb_app_install.c`, `main/net/settings.html`, `tools/orb-manager/**`.

## Notes

- `P_FIRMWARE` is `"/api/orb/v1/firmware/"`, beside `P_APP`.
- If the staged app upload has no abort that leaves the card unchanged, stop and ask under QUESTIONS rather than writing the card first.
- If you need a tool or library the image lacks, stop and ask under QUESTIONS; never vendor or download it at runtime as a workaround.
