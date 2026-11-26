# OM firmware (v1.9.3) — the orb fetches apps and firmware from Orb Studio

*Author: orchestrator (Claude lead), 2026-11-25. The site half and the whole slice: orb-os-net `docs/specs/om-design.md` (branch `om-site`); §3 below is that document's §8, word for word, so either repo can be read alone.*
*Base: `release/v1.9.2` (signed; not modified). This lands on branch `om-fw` for the next release, v1.9.3, unsigned. Chain: `docs/specs/om-fw-chain.json`.*

---

## 1. What this is

The owner (2026-11-25) wants My Orbs on the site to apply firmware, app and theme updates and to add apps, with the orb's own settings page doing everything that removes or configures. Themes already arrive through Studio Mode. This firmware half makes the orb:

1. tell the site its private LAN address and which work kinds it fetches;
2. read app and firmware items in a work answer, and a firmware offer it can fetch in a session answer;
3. confirm each one on the glass, refuse anything not strictly newer, fetch the release-signed artifact from the site itself, install it through the existing signed-only paths, and report;
4. open one Studio Mode session by itself when a check-in answer says work is waiting;
5. offer a *Check for updates now* button on its own settings page that only makes it ask the site.

## 2. Rulings (binding; recorded in the site design §2)

- **OM-R1: no removal from Orb Studio.** There is no remove work kind. Removing apps and themes stays on this orb's own settings page.
- **OM-R2: the split.** Orb Studio sends what comes into the orb; the orb's own page owns what is on it (deletes, Wi-Fi, display, local settings, the live inventory, local-file and Orb Manager theme installs). **One delivery path:** wherever an update starts, the orb itself fetches the release-signed artifact from the site. The settings page's *Check for updates now* only makes the orb ask the site (the existing session with `ask`), never a second install mechanism.
- **Every word in word files.** Page words: `orb.settings.*` entries in `main/net/words.en.json` (through `tools/orb_page_words.py`). Glass words: `orb.link.*` entries in the same file, with the C copy held byte for byte by a host test (the idiom of `tools/host_link_pill_test.py` and `tools/host_boot_words_test.py`).

## 3. The wire contract (identical to orb-os-net `docs/specs/om-design.md` §8)

### 3.1 Orb → site bodies

- **Session body** (`POST /api/orb/v1/session`) gains two optional keys:
  - `"lan": {"ip": "<dotted quad>"}` — the orb's station IPv4 when it has one and it is private. Exactly the key `ip`; a string of 7..15 bytes.
  - `"fetch": ["app", "firmware"]` — the work kinds beyond `theme` this orb fetches. Each of `"app"`, `"firmware"` at most once; nothing else; at most 4 entries. Absent stores `[]`.
- **Check-in body** (`POST /api/orb/v1/checkin`) gains `"lan"`, same grammar. (With SH: keys `firmware, apps, freeKb, telemetry, holds, lan`.)
- **Report body** (`POST /api/orb/v1/report`) gains `"work": {"id": "<work id>", "ok": true|false, "sentence"?: "<≤120 bytes>", "declined"?: true}` — `sentence` required when `ok` is false; `declined: true` only with `ok: false` and means the knob said *not now*.
- The orb validates `lan.ip` itself (private only) and the site validates again: RFC1918 (`10/8`, `172.16/12`, `192.168/16`) or link-local `169.254/16`, four decimal octets 0..255 without leading zeros. Anything else well-formed is dropped (stored as null), not refused.

### 3.2 Site → orb answers

- **Session answer** `updates.firmware`: for an orb whose `fetch` includes `"firmware"`, when the newest live firmware is newer and its signed `gorb-os.bin` is in the stored bundle: `{"version": "v1.9.3", "cable": false, "size": <bytes>, "sha256": "<64 hex>"}`. Otherwise exactly as today `{"version", "cable": true}`.
- **Work answer** `deliveries` items, at most 4 in all, themes first:
  - theme: unchanged `{"id", "kind": "theme", "size", "sha256", "overwrite", "name"?}`;
  - app: `{"id": "<work id>", "kind": "app", "slug", "version", "size", "sha256", "release": "<AppRelease id>"}`;
  - firmware: `{"id": "<work id>", "kind": "firmware", "version", "size", "sha256"}`.
  App and firmware items go only to an orb whose `fetch` names the kind.
- **Check-in answer** gains `"work": true` when any servable delivery or open work item waits for this orb; the key is absent otherwise.
- **Doors:** the app container is `GET /api/orb/v1/app/<release>` (existing; it now also serves a release named by an open `app` work item of this orb). The firmware image is `GET /api/orb/v1/firmware/<version>` (new): the signed `gorb-os.bin` member of that release's firmware bundle, only for the newest live firmware and only to an orb reporting an older one; `application/octet-stream`, `content-length`, no `Range`; anything else 404.

## 4. Decisions

- **F-D1 — what is confirmed on the glass.** Firmware: always, before a byte is fetched (the orb restarts; the person in the room decides). App install: always, after the download and before the install, with the capabilities the downloaded container declares (D19's consent; never the site's list). App update from a work item: always (the session prompt already asks for session-offered updates; a site button must not install what a person at the orb did not allow). Themes: never (unchanged). A knob turn reports `declined`; no answer (timeout, or the glass busy with another question) reports nothing and the item is not asked again in this session.
- **F-D2 — the site path installs only strictly newer.** `orb_version_order(running_or_installed, offered)` must be `ORB_VER_NEWER`; anything else (older, same, another build of the same release, unparsable) is refused before any byte is fetched, with no knob option — the knob-allowed downgrade stays a LAN-only path for a person at the orb (docs/signing.md §5). After the firmware download, the image's embedded version must equal the offered version.
- **F-D3 — one firmware stager, two callers.** The K1-2 signed-only order inside `h_ota_body` (`main/net/orb_net.c`) moves into `main/net/orb_ota_stage.c` behind a push API (begin / feed / finish / abort) with a policy: `LAN` (today's behaviour exactly, knob for non-newer) or `SITE` (non-newer refused, expected size and sha256 enforced). `h_ota` becomes a caller; the studio's firmware fetch is the other. No second copy of the signature, version or slot logic.
- **F-D4 — slugs and ids from the site are data, never paths.** Every slug passes `orb_studio_slug_ok` and every id `orb_studio_id_ok` in the reader, before any use; the card file an app lands in is named by the existing upload path from the container's own identity, exactly as session updates are today.
- **F-D5 — `work: true` opens a session.** A linked orb that is not in Studio Mode, whose *Check for updates* setting (`orb_studio_checkin_enabled`) is on, opens one session (`orb_studio_start(false)`) when its check-in answer carries `work: true`. Nothing else wakes it.
- **F-D6 — the LAN address.** The station IPv4 string the HTTP gate already uses (`s_ip` in `orb_net.c`), through a new getter; sent only when it passes the same private-IPv4 rule as the site's (`orb_studio_core_private_ipv4`), else the `lan` key is left out.
- **F-D7 — the body cap.** Bodies stay ≤ 4096 bytes. `lan` costs ≤ 34 bytes and `fetch` 28; they are written before `themes`, whose existing cut-to-fit keeps the body legal (SH's later check-in `holds.themes` truncation must keep doing the same).

## 5. Hostile cases (each is an acceptance item in the step named)

| # | Case | Expected | Step |
|---|---|---|---|
| F1 | A work item of unknown kind, a known kind missing a required key, a key twice, a fifth item, duplicate ids, a slug `../x` or `a/b` or 33 chars, a version off grammar, a size over the door's ceiling (app: `ORB_APP_UPLOAD_MAX`, firmware: the OTA slot), a bad sha | the reader refuses as the existing reader does: a broken required field or a fifth item → A_BAD (the whole answer ignored); an unknown kind → the item kept, `takeable` false, never fetched | F1 |
| F2 | `updates.firmware` with `cable: false` but no `size`/`sha256` | read as `cable: true` (announced only), never fetched | F1 |
| F3 | `lan` building: no station IP, a public IP, `0.0.0.0` | no `lan` key | F1 |
| F4 | An app item for a version not newer than the installed one; a firmware item / offer not newer than the running firmware | refused before fetching, reported ok:false with the sentence; no knob | F3 |
| F5 | A firmware download whose bytes are unsigned, signed by an untrusted key, damaged, a different sha256 than offered, longer or shorter than offered, or of another version | refused; the staged slot's first sector erased; boot partition unchanged; reported ok:false | F2, F3 |
| F6 | The LAN OTA after the refactor | every existing `/api/v1/ota` behaviour and test unchanged (same answers, same knob rule) | F2 |
| F7 | A question already on the glass when an item wants to confirm | not installed, nothing reported, asked at the next session | F3 |
| F8 | `POST /api/v1/studio/check` without the settings scope; unlinked orb | refused by the gate (401/403 as every scoped route); 409 `{"error":"not_linked"}` | F4 |

## 6. Steps (`docs/specs/om-fw-chain.json`)

| Step | What | Hard |
|---|---|---|
| F1 `om-fw-1-grammar` | core: bodies (`lan`, `fetch`, report `work`), work items app/firmware, the `cable:false` offer, check-in `work`, private-IPv4 rule; host tests | yes |
| F2 `om-fw-2-stager` | `orb_ota_stage.c` extracted from `h_ota_body`, policies LAN and SITE; `h_ota` a caller; pure policy host-tested | yes |
| F3 `om-fw-3-fetch-and-confirm` | glue: app/firmware items and the firmware offer — confirm, fetch, install, report; `work: true` → session; the LAN address; glass words | yes |
| F4 `om-fw-4-check-now` | settings page button, `POST /api/v1/studio/check`, the auth table row, page words | no (last step: full gate) |

### 6.1 Review fixes (2026-11-26, after F4)

An independent review of F2-F4 found these; each has a host test that failed before its fix.

- **R-F1** `orb_ota_stage_finish` returned `INVALID_ARG` for every unanswered stage, i.e. every good upload, so no firmware update could stage on either door. It refuses only a NULL stage now. The same driver found two release bugs: `abort` never erased a written, uncommitted slot (it now erases on `wrote && !committed`) and the glass was unparked twice. `tools/host_ota_stage_test.py` §4 compiles the stager verbatim and drives it to `200 OK` for both policies, both callers and every chunking.
- **R-F2** the site fetch's sink fed `orb_https`'s `(NULL, Content-Length)` announcement to the stager. The announcement is now checked against the offered size and never fed; a status other than 200 never reaches the stager.
- **R-F3** a chunk that overran the 4 KB head lost its tail. `feed` now writes the rest of that chunk in the same call.
- **R-F4** app work trusted the site's slug and label. The staged container's own header must name the item's slug and, over an installed copy, a strictly newer version; the glass shows the header's version. Same in `update_app`. `tools/host_studio_test.py` lifts the glue and drives F2 and F4.
- **R-F6** the work reports' sentences moved into `orb.link.work-*` words (`host_om_words_test.py` pins them). An app that is not newer has its own word, `orb.link.work-app-not-newer`, and another app's file has `orb.link.work-other-app`.

## 7. Not here

- Any remove kind (OM-R1). Orb Manager (`tools/orb-manager`) changes. A push channel. Signing v1.9.3 (a release step).
- Bench: the end-to-end "site queues firmware → orb confirms → restarts on v1.9.3" needs a real orb and a site serving a signed newer bundle. The chain cannot do it; the lead names it in the report as a bench item.
