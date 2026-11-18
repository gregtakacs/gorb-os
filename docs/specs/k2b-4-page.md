# k2b-4: the orb's own page — Factory reset, the IP address, phones mint any key

## Goal

Slice K2b (orb-os-net ruling 55, amended). The orb's page (`main/net/settings.html`, served by the
orb itself) gains a **Factory reset** section whose button asks the orb over the signed LAN API and
then follows the knob's answer on the orb's glass; the home-screen tip and the unpaired hint stop
suggesting `orb-xxxxxx.local` (the page's pairing belongs to the address it was opened at, the IP);
and the API-key form offers the `apps` scope, which a phone now holds.

## Read first

- `docs/specs/k2b-design.md` §3.1 (the three routes and their answers), §5 (the two sentences),
  §6 (the section's HTML and the flow's copy, verbatim), §1 (phones mint every scope).
- `main/net/settings.html`:
  - ~92–180 the sections (Wi-Fi ~141–148, `pairSec`, `pairedSec`, `keysSec`, the footer);
  - ~192–215 `queued`, `say`, `saving`; ~365–420 the pairing store (`STORE`, `pairForget`,
    `CUR`, `ORB_NEEDS`, `pairFlow`); ~425–505 `orbSign`, `orbFetch` (it forgets the pairing on
    401 `unpaired`), `call`, `postJSON`;
  - ~505–590 the pairing flow (`pairInit`, `pairPoll` with its generation check) — the model for
    a polled flow with a Cancel;
  - ~590–700 the paired list and the key form (`KEY_SCOPES`, `keyScopes`);
  - ~755–790 `authView` (the unpaired view's `locHint` with its `.local` suggestion);
  - ~790–830 `homeTip` (the `.local` probe);
  - ~1490–1509 the Wi-Fi "Set up again" handler, `fail`, the start-up.
- `tools/host_settings_page_test.py` — the page's static checks: the list `want` of doors the page
  must use (~72) and "every door the page calls is registered in orb_net.c".
- `tools/host_page_auth_test.py` — how a page test runs JS under node (`node(driver_text, env)`),
  and its static promises (one signed door, the secret only in `localStorage`).

## Files owned

- modify: `main/net/settings.html` — the section, the flow, the two sentences, `KEY_SCOPES`
- modify: `tools/host_settings_page_test.py` — the new doors in `want`; the `.local` probe gone
- create: `tools/host_page_reset_test.py` — the flow, run under node against a stub DOM and a mock orb

## Contract

- The `resetSec` section of k2b-design §6, verbatim, placed right after the Wi-Fi section. It is
  hidden in the unpaired view by `authView` (which already hides every section but `pairSec`).
- The flow of §6, steps 1–6, copy verbatim, through `postJSON` (so every request is signed by
  `orbFetch` and refusals carry the orb's own sentence). Requests:
  `postJSON("/api/v1/factory", {confirm: "ALL"})`,
  `postJSON("/api/v1/factory/wait", {reset: id})` about once a second,
  `postJSON("/api/v1/factory/cancel", {reset: id})`. A generation counter (like `pairFlow`) makes a
  Cancel or a newer flow stop the old poll loop. Polls go through `queued` like every request.
- On `resetting`: `pairForget()`, the button disabled, no further polls.
- §5: `homeTip` sets the one sentence of §5 verbatim and nothing else (no request to any `.local`
  name, no link); `authView("unpaired")` sets `locHint` to §5's sentence verbatim whatever the
  hostname. Comments that say the page prefers `.local` are rewritten (the pairing belongs to the
  address the phone opened; many Android phones can't resolve `.local`).
- `KEY_SCOPES = ["read", "settings", "themes", "apps", "control"]`.
- The footer `Installing apps and making themes are in Orb Manager.` stays (the page builds no
  install UI in this slice).

## Behaviour and edge cases (`tools/host_page_reset_test.py`)

Run the page's whole `<script>` under node with a small stub: `document.getElementById` returning
stub elements created on demand (`textContent`, `hidden`, `disabled`, `onclick`, `value`,
`appendChild`, `querySelectorAll` returning the sections), `localStorage` as a Map, `location`
`http://192.168.2.34/`, `setTimeout` driven by the test (no real waiting), and `fetch` answered by a
mock orb that records each request (path, method, body, whether it carried `X-Orb-Sig`). Seed a
pairing in `localStorage["orbpair:v1"]` and a status with `"auth":1`. Then click `rs` and check:

1. The request is POST `/api/v1/factory`, signed, body `{"confirm":"ALL"}`; the message is step 1's
   sentence and the button says `Cancel`.
2. Polls to `/api/v1/factory/wait` with the id while the mock answers `confirm`.
3. Mock answers `resetting` → step 3's sentence, the button disabled, no more polls,
   `localStorage` no longer holds `orbpair:v1`.
4. A fresh run, mock answers 410 `no_reset` → step 4's sentence, button `Factory reset`, enabled.
5. A fresh run, clicking `Cancel` while waiting → a POST `/api/v1/factory/cancel` with the id, step
   2's sentence, no further wait polls (advance the timers to prove it).
6. A fresh run, the request refused 409 `card_busy` with its `error` → that sentence is shown,
   no poll starts, the button stays `Factory reset`.
7. A fresh run, a wait poll that fails at the network → step 6's sentence, polling stops.
8. The unpaired view: no stored pairing → `pairSec` visible, `resetSec` hidden, `locHint` is §5's
   sentence; and no request ever goes to a `.local` host (the mock records hosts).
9. `homeTip` text is §5's sentence; the key form offers `apps`.

If a stub detail makes the whole-script approach unworkable, extract exactly the reset-flow
functions by regex (as `host_menu_test.py` lifts C) and drive them with the same mock; say which
you did. The test SKIPs (prints `SKIP`, exits 0) only when `node` is absent.

`tools/host_settings_page_test.py`: `want` gains `/api/v1/factory`, `/api/v1/factory/wait`,
`/api/v1/factory/cancel` (they are registered in `orb_net.c` since k2b-1); a check that the page
contains no `.local"` string literal and no `orb-` host construction.

## Acceptance criteria

1. `command -v node` → a path (the worker image has node).
2. `python3 tools/host_page_reset_test.py | tail -2` → all passed, and it does not print `SKIP`.
3. `python3 tools/host_settings_page_test.py | tail -2` and `python3 tools/host_page_auth_test.py | tail -2` → all passed.
4. `! grep -n '\.local' main/net/settings.html | grep -v '^\s*//' | grep -q 'orb-'` (no `.local` host built).
5. `make check-sandbox` → green apart from its named skips.

## Out of scope

- No install, firmware or file-manager UI on the page (named omission, k2b-design §11).
- No change to the pairing flow, signing, the store key, the paired list or the API key flow
  beyond `KEY_SCOPES`.
- `main/net/orb_net.c` and every other file not listed above.

## Notes

- The page must stay dependency-free (no framework, no CDN); `say`/`saving`/`fail` are its message
  helpers. Use `textContent`, never `innerHTML`, for anything from the orb (`host_page_auth_test.py`
  checks this).
- The page is a small phone UI: the section must read well on a 360 px wide screen; reuse the
  existing `row`/`lab`/`help`/`act`/`msg` classes, add no CSS unless one is needed.
- A Cancel on the page only cancels this phone's own card; a turn on the orb cancels too and the
  page learns it from the 410.
