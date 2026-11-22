# k2-5: the orb's own page pairs this phone and signs every request in its own JS

## Goal

Slice K2 (ruling 55). The page the orb serves (`main/net/settings.html`) gets **Pair this
phone**: it runs design §3 in the page's own JavaScript (plain http has no WebCrypto, so SHA-256,
HMAC-SHA256 and X25519 are a small inline library), keeps the secret in `localStorage`, and
signs every request it sends to the orb (design §4). Unpaired, the page shows the pair card and
what needs no pairing (the name, firmware and address from status); paired, everything as
today, plus a **Paired** section (the list, last use, Remove) and **API keys** (make one, shown
once). The home-screen hint points at `http://orb-xxxxxx.local/`.

## Read first

- `docs/specs/k2-design.md` §3, §4, §5, §8 (codes and sentences), §9.
- `main/net/settings.html` — all of it, once: the lane (`queued`), `call`/`postJSON`, `say`,
  `saving`, `loadStatus`, `homeTip` (it already probes `orb-<mac6>.local`), the sections, the
  direct `fetch(` sites (maps listing ~508, `cardPost` ~573, previews ~663; the tile and Leaflet
  fetches go to other hosts and stay unsigned), the start-up chain at the bottom.
- `apps/sdk/orbauth.py` and `tests/fixtures/k2-auth-vectors.json` — the reference and vectors.
- `tools/host_settings_page_test.py` — the existing page checks (keep them passing).

## Files owned

- modify: `main/net/settings.html` — the JS library, pairing, signing, Paired and API keys sections
- create: `tools/host_page_auth_test.py` — node-driven checks of the page's own JS
- modify: `tools/host_settings_page_test.py` — only to follow a renamed element it checks (say which)

## Contract

### The library (one block in the page's script, between `// ---- orbauth.js` and `// ---- end orbauth.js`)

Plain ES2017 (BigInt is fine: every phone browser that loads this page has it), no external
code, no `eval`, defined as one object `OA` with:
`OA.sha256(bytes) -> Uint8Array`, `OA.hmac(keyBytes, msgBytes) -> Uint8Array`,
`OA.x25519(scalar, u) -> Uint8Array`, `OA.x25519Base(scalar)`, `OA.hex(bytes)`,
`OA.unhex(str)` (lower-case only, throws otherwise), `OA.utf8(str) -> Uint8Array`,
`OA.random(n)` (`crypto.getRandomValues`), `OA.code(pkC, pkO) -> "123456"`,
`OA.secret(shared, pkC, pkO)`, `OA.canonical(method, target, bodyHex, t, nonceHex, bootHex, callerHex) -> string`,
`OA.unwrap(wrappedHex, creatorSecret, keyIdHex, nonceHex) -> Uint8Array`, `OA.eq(a, b)` (constant time).

### Pairing and storage

- `localStorage` key `orbpair:v1` holds `{"id":"<16 hex>","secret":"<64 hex>","mac":"<status mac>"}`.
  A stored pairing whose `mac` differs from status's is ignored (another orb answered at this
  address). The secret is never written anywhere else, never logged, never put in the DOM.
- **Pair this phone** (a section first on the page while unpaired; a button `Pair this phone`):
  name field prefilled `Phone` (1–32), then begin → reveal → show the code as `123 456` with
  `Check the orb shows the same number, then press its knob.` → poll `pair/wait` once a second
  → on `paired` store it and load the rest of the page; on 410 say `Pairing ended. Try again.`;
  409 `full`/`pairing_busy` show the orb's own sentence. A `Cancel` link stops polling (the
  orb's pairing then expires on its own).
- Kind is `phone`.

### Signing

- One function `orbFetch(url, opt)` is the only way the page talks to the orb: it resolves the
  target as `new URL(url, location.href)` → `pathname + search` (the exact bytes the browser
  sends), hashes the body (a string → UTF-8; an `ArrayBuffer`/`Uint8Array`/`Blob` → its bytes,
  read before sending), signs with the stored pairing and the clock learned from status
  (`offset = status.epoch − now_s`, `boot = status.boot`), and on 401 `stale_time`/`stale_boot`
  re-syncs from the refusal's `epoch`/`boot` and retries once with a new nonce. On 401
  `unpaired` it forgets the stored pairing and shows the pair card. `call`, `postJSON`, the maps
  listing, `cardPost` and the previews all go through it, inside the existing lane.
- `/api/v1/status` and `/api/v1/sd/preview` are open: `orbFetch` may sign them or not; nothing
  else is sent unsigned. Requests to other hosts (tiles, Leaflet) never carry `X-Orb-*`.
- Signed requests carry no cookies and no credentials beyond the headers.

### Paired and API keys sections (shown only while paired)

- **Paired**: `GET /api/v1/paired`; one row per caller: name, kind (`phone`, `Orb Manager` for
  `manager`, `orbsdk` for `sdk`, `API key (control)` / `API key (read, settings)` for keys), last
  use (`used today` / `used N days ago` / `never used`, from the orb's epoch), `this phone` on
  the `you` row, and a `Remove` button (confirm with `Remove <name>? It will have to pair again.`).
  Removing this phone forgets the stored pairing and shows the pair card.
- **API keys**: a form: name, type (`signed` / `bearer`), and for `signed` the scope checkboxes
  `read`, `settings`, `themes`, `control` (a phone cannot make `apps`: don't offer it), for
  `bearer` the fixed scope `control`. Make → `POST /api/v1/keys` → unwrap → show once:
  bearer: the full header value `Bearer orbk_<id>_<secret>`; signed: `id <id>` and
  `secret <hex>`; with `Copy it now: the orb never shows it again.` and a `Done` button that
  clears it from the page. Help line: `A bearer key can only put an app on the display and send
  it knob input. Anyone on your Wi-Fi who sees it can use it.`

### The home-screen hint

`homeTip` suggests `http://orb-<mac6>.local/` first (pairing lives per address: a phone that
paired at `.local` keeps it when the router changes the IP), keeping today's fallback text for a
phone that cannot resolve it.

## Behaviour and edge cases

- Every message uses the orb's `error` sentence when it sent one (unchanged `call` behaviour).
- A page opened at an IP while a pairing is stored for `.local` (different origins have different
  storage) simply shows the pair card: say under it `Already paired at orb-xxxxxx.local? Open that address instead.`
- Nothing in the page puts an orb-supplied string into `innerHTML`; text goes through
  `textContent` (`el()`), so a hostile caller name cannot script the page that holds the secret.
- The page keeps working on a firmware without `auth` in status: no pairing card, unsigned requests.

## `tools/host_page_auth_test.py`

Runs `node` (skip with a printed `SKIP: no node` and rc 0 only when node is absent) over the
`// ---- orbauth.js` block extracted from the page:
- every vector of `tests/fixtures/k2-auth-vectors.json` (sha256, hmac, x25519, pairing's
  commit/code/secret, sign's canonical and sig, wrap) reproduced by `OA`;
- 100 random SHA/HMAC/X25519 cross-checks against Python (`hashlib`, `hmac`, `orbauth.x25519`);
- `OA.unhex` refuses upper case, odd length, non-hex;
- textual: no `fetch(` in the page outside `orbFetch` whose URL is relative or starts with `/`;
  no `innerHTML` assignment carrying a variable; `localStorage` key `orbpair:v1` is the only
  place the secret is stored; the page never logs (`console.`) anything holding `secret`.
- `--mutations` (≥ 5: a SHA constant, the HMAC opad, the X25519 clamp, the canonical's line order,
  the unwrap label) each caught.

## Acceptance criteria

1. `python3 tools/host_page_auth_test.py` and `--mutations` → all passed / all caught, rc 0.
2. `python3 tools/host_settings_page_test.py` → rc 0.
3. `node -e` syntax check of the page's script passes inside the test (the test extracts every
   `<script>` body and runs `node --check` on it).
4. `make check-sandbox` → green (the page is gzipped into the firmware by the build).

## Out of scope

- No firmware C change. No Orb Manager change. No new external dependency, CDN or font.
- Do not touch `tools/orb-manager/internal/firmware/`, `tools/orb-manager/cmd/orbpack`,
  `tools/orb-manager/packaging`, `.github/workflows/release.yml`.

## Notes

- Size: the page is gzipped in the firmware; keep the library compact (well under 8 KB of source).
- UI copy above is verbatim; layout follows the page's existing `section`/`row`/`btns` classes.
