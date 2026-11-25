# OM F4: "Check for updates now" on the orb's own settings page

## Goal

Slice OM firmware step 4 of `docs/specs/om-fw-design.md` (§2 OM-R2, §5 F8): the orb's settings page (the LAN page it serves) gets an **Orb Studio** section with one button that makes the orb ask the site what is new — it opens a Studio Mode session with `ask` set (the existing `orb_studio_start(true)` path, so declined versions are offered again and firmware and apps still ask on the glass). It installs nothing itself: OM-R2's one delivery path.

## Read first

- `docs/specs/om-fw-design.md` §2, §5.
- `main/net/settings.html` — the `<details class="sec">` sections (the Wi-Fi one at ~line 326 is the pattern: `.row`, `.lab`, `.help`, `button.act`, `.msg`), `postJSON`, `saving`, `W("key")`, `{{key}}`.
- `tools/orb_page_words.py` and `tools/host_orb_page_words_test.py` — how page words are filled and checked.
- `main/net/orb_net.c` — the route table (~line 11250), a small POST handler such as `h_reboot` for the answer style, `orb_studio_start`, `orb_studio_linked`, `orb_studio_on` (`main/net/orb_studio.h`).
- `main/net/orb_auth.c` ~line 280-330 — the route → scope table; `tools/host_auth_gate_test.py` (every registered route has a row).
- `tools/host_err_words_test.py` — the handler → error words map, if a new error code needs an entry.

## Files owned

- modify: `main/net/settings.html` — the section and its script.
- modify: `main/net/words.en.json` — the `orb.settings.*` entries below.
- modify: `main/net/orb_net.c` — `h_studio_check` and its route row.
- modify: `main/net/orb_auth.c` — the scope row.
- modify: `tools/host_auth_gate_test.py`, `tools/host_err_words_test.py` — only the rows the new route needs.
- create: `tools/host_check_now_test.py` — the answer table and lints.

## Contract

Route: `POST /api/v1/studio/check`, scope `ORB_AUTH_SETTINGS` (`{ "/api/v1/studio/check", ORB_AUTH_M_POST, ORB_AUTH_SETTINGS }`), no body. Answers (JSON, as the other doors write them):

| Situation | Status | Body |
|---|---|---|
| linked, no session running → `orb_studio_start(true)` returned true | 200 | `{"state":"asking"}` |
| linked, a session already running (`orb_studio_on()`) → `orb_studio_start(true)` still called (it raises the next open's ask) | 200 | `{"state":"already_on"}` |
| not linked (`!orb_studio_linked()`) | 409 | `{"error":"not_linked"}` |
| gate refusals (no pairing, wrong scope) | as every scoped route | unchanged |

Words (`main/net/words.en.json`, verbatim):

```json
  "orb.settings.studio": {"text": "Orb Studio"},
  "orb.settings.check-now-label": {"text": "Check for updates now"},
  "orb.settings.check-now-help": {"text": "The orb asks Orb Studio what is new. Firmware and apps ask you on the orb's glass before they install. Removing apps and themes is done here, on this page."},
  "orb.settings.check-now": {"text": "Check now"},
  "orb.settings.check-now-asking": {"text": "Asking Orb Studio. Look at the orb's glass."},
  "orb.settings.check-now-already": {"text": "Studio Mode is already on; the orb asks again at its next session."},
  "orb.settings.check-now-not-linked": {"text": "This orb is not linked to an Orb Studio account."},
```

Markup, a new section right after the Wi-Fi section:

```html
<details class="sec">
  <summary><span class="t">{{orb.settings.studio}}</span></summary>
  <div class="body">
    <div class="row">
      <div class="lab">{{orb.settings.check-now-label}}<div class="help">{{orb.settings.check-now-help}}</div></div>
      <button class="act" id="chk" type="button">{{orb.settings.check-now}}</button>
      <div class="msg" id="chkmsg"></div>
    </div>
  </div>
</details>
```

Script: `$("chk").onclick` → disable the button, `postJSON("/api/v1/studio/check", {})`; `asking` → `W("orb.settings.check-now-asking")`, `already_on` → `check-now-already`, 409 `not_linked` → `check-now-not-linked`, any other refusal → the page's existing refusal display; re-enable after 10 s.

## Behaviour and edge cases

- The door changes nothing the orb runs: it is not in `GLASS_GATED` and must not be added there.
- No body is read; a body sent anyway is ignored.
- Pressing twice is harmless (`orb_studio_start` is idempotent while a session runs).

## Acceptance criteria

1. `python3 tools/host_check_now_test.py` → rc 0: lints that the handler answers exactly the three bodies above, calls `orb_studio_start(true)` and never `orb_app_install_post`, `orb_ota_stage_begin` or any write; the route row and the auth row exist and agree; the page's button posts to that route.
2. `python3 tools/host_orb_page_words_test.py && python3 tools/host_auth_gate_test.py` → rc 0.
3. The repo's full gate: `make check-sandbox` (the IDF build included) and `make -C tools/orb-manager check` (inside it).

## Out of scope

- Anything in the studio glue or the stager; the hub; any remove or install control on this page.
- Do not modify: `main/net/orb_studio*.c`, `main/net/orb_ota_stage.c`, `tools/orb-manager/**`.

## Notes

- If you need a tool or library the image lacks, stop and ask under QUESTIONS; never vendor or download it at runtime as a workaround.
