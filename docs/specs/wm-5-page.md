# wm-5: the orb's page: Change network, Pair new device, and pairing from a scanned code

## Goal

Slice WM (`docs/specs/wm-design.md`) §4. On the orb's own page (`main/net/settings.html`): the
Wi-Fi fold becomes **Change network** (scan while connected, pick, password, a warning, try, the
outcome), with the hotspot as a last-resort row, and is absent when the page is hosted in Orb
Manager; Paired devices gains **Pair new device** (a one-time invite drawn as a QR by the page's
own encoder); and a page opened at `#invite=<code>` pairs with the invite and no knob press,
without the invite ever leaving the page.

## Read first

- `docs/specs/wm-design.md` §1.1 (the doors and their answers), §2 (invites, the proof), §4, §7
  (every `orb.settings.*` word), §8 (the page rows).
- `main/net/settings.html`:
  - ~195–210 `#pairSec`; ~327–336 the Wi-Fi fold; ~378–392 `#pairedSec`;
  - ~560–625 the `// ---- orbauth.js` block (`OA.unwrap`, `OA.random`, `OA.hex`, `OA.unhex`,
    `OA.utf8`, `OA.hmac`…); ~630–660 `STORE`, `HOSTED`, `PAIR_URLS`, `pairFlow`;
    ~690–780 `orbSign` (`orbSign.lastNonce`), `call`, `postJSON`, `say`, `saving`, `orbSaid`;
  - ~786–900 the pairing flow (`pairInit`, `pairShowCode`, `pairPoll`, `pairOk`, `pairBack`);
  - ~903–1000 `loadPaired`, `pairedDraw`, the keys form's unwrap (~1000);
  - ~1040–1110 `loadStatus`, `authView`, `pairedRun`, the hosted switches;
  - ~2567–2575 the Wi-Fi set-up-again handler; ~2675–2704 the boot tail (`OPEN_ASK`, the
    `history.replaceState` idiom, `pairInit()`, `loadStatus()`).
- `managed_components/lvgl__lvgl/src/libs/qrcode/qrcodegen.c` and `.h` (present once the firmware
  has been built: `idf.py build` fetches it) — the library to port.
- `tools/host_page_reset_test.py` — the node-driven harness (the page's whole script under a stub
  DOM with a fake orb) to imitate; `tools/host_page_auth_test.py` — the orbauth block's vector run;
  `tools/host_settings_page_test.py` — the page's text promises (words, hosted switches).
- `tools/orb_page_words.py` — how words reach the page (`{{key}}`, `W("key")`, `--check`).

## Files owned

- modify: `main/net/settings.html` — the Wi-Fi fold, Pair new device, the `#invite` landing, the QR encoder, `OA.unwrap16`, `OA.inviteProof`
- modify: `main/net/words.en.json` — every `orb.settings.*` entry of `wm-design.md` §7, and `orb.settings.wifi-help`'s new text
- create: `tools/host_page_wifi_test.py` — the Change network flow under node
- create: `tools/host_page_invite_test.py` — Pair new device and the landing under node
- create: `tools/host_page_qr_test.py` — the JS encoder against the C library
- create: `tests/fixtures/qr-vectors.json` — the encoder's pinned outputs
- modify: `tools/host_page_auth_test.py` — the invite vector through the page's `OA`
- modify: `tools/host_settings_page_test.py` — the hosted page hides the Wi-Fi fold

## Contract

### The orbauth block

`OA.unwrap16(wrappedHex, creatorSecretHex, idHex, nonceHex)` → 16 bytes (K2 §5's mask cut to 16)
and `OA.inviteProof(invite16, pairIdHex, pkC, pkO, name)` → 32 bytes (`wm-design.md` §2.2), both
checked against the fixture's `invite` vector in `host_page_auth_test.py`.

### Change network (`wm-design.md` §4.1)

- Markup: the fold keeps `<span id="wifi">` and its help (new text); the "Set up again" row is
  replaced by a `#wcRow` row (`orb.settings.wifi-change`, its help, button `#wc`), a chooser
  `#wcBox` (hidden until `#wc`): `#wcList` (radio rows: SSID, and a lock glyph when not open),
  `#wcRescan`, `#wcPass` (type password) with `#wcShow`, `#wcOpen` (shown instead of the password
  for an open network), `#wcTry`, `#wcCancel`, `#wcMsg`; and a last-resort row `#wcHot`
  (`orb.settings.wifi-hotspot`, its help, the existing `#rp` button and handler, unchanged).
- Scan: `GET /api/v1/wifi/scan` (signed, through the page's one door), every 1.5 s while
  `{"status":"scanning"}`, at most 20 s; `#wcRescan` adds `?fresh=1`. 409 `wifi_trying` and 500s
  show `orb.settings.wifi-scan-failed` with the orb's sentence as `{why}`. Empty list →
  `orb.settings.wifi-none`. SSIDs go into the DOM as text only.
- Try: no network picked → nothing; the password rule of §1.3 checked first
  (`orb.settings.wifi-pass-rule`, no request); then `confirm(W("orb.settings.wifi-move-ask",
  {ssid}))` (declined → no request); then `postJSON("/api/v1/wifi/join", {ssid, pass})` (an open
  network sends `pass: ""`). A 200 shows `orb.settings.wifi-trying` with `{n}` = `limit_s`; a
  refusal shows the orb's sentence. Then `GET /api/v1/wifi/try` every 2 s for at most 90 s, a
  network error or a 5xx counting as "no answer yet":
  `back` → `orb.settings.wifi-back` (chooser stays); `joined` → `orb.settings.wifi-joined` and a
  link `orb.settings.wifi-open-there` to `http://<ip>/` (an `<a>` whose `href` is set from the
  dotted IPv4 only after `/^\d{1,3}(\.\d{1,3}){3}$/` matches); at the end, last state `returning` →
  `orb.settings.wifi-returning`, else `orb.settings.wifi-lost`. The password field is cleared
  when the flow ends. `#wcCancel` stops a scan or the chooser (never a try already sent).
- One flow at a time (`wcFlow` generations). `HOSTED`: the whole Wi-Fi `<details>` is hidden at
  start and no Wi-Fi function runs a request.

### Pair new device (`wm-design.md` §4.2)

- Markup in `#pairedSec`'s body, after `#paired`: a row `#invRow` (`orb.settings.invite`, its help,
  button `#inv`), and a hidden `#invBox` with `<canvas id="invQr">`, `#invMsg` and `#invClose`.
- `#inv` → `postJSON("/api/v1/pair/invite", {})`; the invite is `d.invite` when the answer carries
  it (hosted relay) else `OA.unwrap16(d.wrapped, CUR.secret, d.id, orbSign.lastNonce)`. The QR text
  is `"http://" + location.host + "/#invite=" + hex`. Draw: canvas side = (modules + 8) × scale
  (scale 4), white, dark modules `fillRect`; show `#invBox`, `orb.settings.invite-scan`. Poll
  `/api/v1/pair/invite/wait {id}` every 2 s: `used` → `orb.settings.invite-used` ({name} as text),
  box hidden, `loadPaired()`; 410 → `orb.settings.invite-ended`, box hidden. `#invClose`, closing
  the fold, or `#inv` again → `/api/v1/pair/invite/cancel {id}` (its answer ignored), canvas cleared,
  the variable holding the invite set to null. The invite is never written to the DOM as text, to
  storage, to the console or into any request.

### The `#invite=` landing (`wm-design.md` §4.3)

- At the top of the boot tail, before `pairInit()` and `loadStatus()`: `var INVITE = inviteOf(location.hash)`
  (`/^#invite=([0-9a-f]{32})$/`, else null) and `if (/^#invite=/.test(location.hash))
  history.replaceState(null, "", location.pathname + location.search)`.
- When the status says `auth` and no stored pairing is accepted (the unpaired view): `INVITE`
  non-null → `orb.settings.invite-pairing` in `#pairMsg`, then begin (`name` = `pairName.value`,
  `kind:"phone"`, `device: DEV`, `commit`), reveal `{pair, pub, proof: OA.hex(OA.inviteProof(...))}`
  → 200 `paired` → derive the secret as `pairShowCode` does and `pairOk(…, id)`; `no_invite` →
  `orb.settings.invite-gone`; `bad_proof` → `orb.settings.invite-bad`; anything else the orb's
  sentence; `INVITE = null` in every case. A paired page sets `INVITE = null` and does nothing else.

### The QR encoder (`wm-design.md` §4.4)

Between `// ---- qr.js` and `// ---- end qr.js`: `var QR = { encode: function (text) → {size,
get(x, y) → bool} | null }`, a faithful port of `qrcodegen_encodeText` with `qrcodegen_Ecc_MEDIUM`,
`minVersion 1`, `maxVersion 10`, `qrcodegen_Mask_AUTO`, `boostEcl true`, byte mode for every input
(UTF-8 bytes), exactly as the glass calls it. A header comment names the source (Project Nayuki's
QR Code generator library, MIT, the copy LVGL ships at the path above) and its licence line.

## Behaviour and edge cases

`tools/host_page_wifi_test.py` (node, the page's whole script, a fake orb answering by route):
- the full flow: scan `scanning` then a list; pick; `confirm` returns true; the join body is
  exactly `{"ssid":"Attic","pass":"hunter22"}` (signed headers present); try polls `trying`,
  network error, then `back` → the back sentence with `{why}` and `{from}`.
- `joined` → the joined sentence and an `<a>` whose href is `http://10.0.0.9/`; a hostile `ip`
  (`"x/onerror"`) → no link.
- no answer for 90 s (fake clock) → `wifi-lost`; last `returning` → `wifi-returning`.
- a 7-character password → the rule sentence and **no** request; `confirm` false → no request.
- 409 `wifi_trying` on join → the orb's sentence; scan 409 → `wifi-scan-failed`.
- hosted (`window.orbHosted = {v:1}`): the Wi-Fi fold is hidden and the fake orb sees no request
  to `/api/v1/wifi/*` or `/api/v1/reprov` across a full boot.
- an SSID `<img src=x>` renders as text.

`tools/host_page_invite_test.py`:
- Pair new device: the mint is signed, the invite is unwrapped with `lastNonce` (the fake orb
  wraps with the test's secret), the canvas got `fillRect` calls matching `QR.encode` of the
  expected URL, wait `used` → the used sentence and a paired reload; Close sends cancel with the
  id; hosted, `d.invite` is used as given.
- the landing at `http://10.0.0.7/#invite=<hex>`: `history.replaceState` runs before the first
  `fetch`; across the whole flow no request's URL, header or body contains the invite hex (nor
  its upper-case form); the reveal's `proof` equals `orbauth.invite_proof(...)` computed in Python
  from the recorded begin/reveal; 200 → stored pairing; `no_invite` and `bad_proof` → their
  sentences and the ordinary pair card; a malformed `#invite=zz` is dropped and nothing is begun;
  already paired → no `/api/v1/pair/*` request.

`tools/host_page_qr_test.py`:
- the JS `QR.encode` against `tests/fixtures/qr-vectors.json` (at least: `""`-free strings of 1, 17,
  42, 63, 84, 100 and 150 bytes, a UTF-8 string, the longest invite URL
  `http://255.255.255.255/#invite=<32 hex>`), module for module, and the version it chose;
- when `managed_components/lvgl__lvgl/src/libs/qrcode/qrcodegen.c` exists: the C library compiled
  with gcc and 200 random strings (seeded) compared module for module, and the line
  `qr: C library compared` printed; else `SKIP` that half with the reason (the fixture half always
  runs);
- `--gen` rewrites the fixture from the C library (refuses without it);
- `--mutations`: a flipped format bit, a wrong mask penalty, a dropped ECC block each fail.

## Acceptance criteria

1. `idf.py reconfigure >/dev/null 2>&1; python3 tools/host_page_qr_test.py` → all passed, and it
   printed `qr: C library compared`.
2. `python3 tools/host_page_qr_test.py --mutations | tail -2` → every mutation caught.
3. `python3 tools/host_page_wifi_test.py | tail -2`, `python3 tools/host_page_invite_test.py | tail -2`,
   `python3 tools/host_page_auth_test.py | tail -1`, `python3 tools/host_page_reset_test.py | tail -1`,
   `python3 tools/host_settings_page_test.py | tail -1` → pass.
4. `python3 tools/orb_page_words.py --check` → ok.
5. `make check-host` → every suite ok.

## Out of scope

- Firmware C, Go, Orb Manager's own web files (wm-6), the setup page (`setup.html`).
- Other branches edit this page (the look switch, the Order row, Factory reset's place): change
  only the Wi-Fi fold, the Paired devices fold's body, the orbauth block (two functions), the new
  qr.js block, the invite flow and the boot tail's landing lines. No reformatting elsewhere.

## Notes

- While you work, run only this step's own tests; run the verify command once at the end of the round, and again only after a fix.
- The page runs on plain http: no WebCrypto; `OA` is the only crypto.
- If you need a tool or library the image lacks, stop and ask under QUESTIONS; never vendor or
  download it at runtime as a workaround.
