# K2: the orb's LAN API, paired and signed (orb-os-net ruling 55)

This is the binding contract for every K2 step (`k2-1` … `k2-7`). Each step spec names the part
it builds; nothing here may be changed by a step. Where a step needs a detail this file does
not settle, the step stops and reports it (`blocked`) rather than inventing one.

Source: orb-os-net `docs/design.md` ruling 55, ruling 53 (developer mode and factory reset stay
on the knob; the cable can do anything), §14.9 (callers, `control` routes, what stays exposed),
§12 row K2 (its gate is the test list in §11 below).

## 1. Primitives, and why X25519

- **Key agreement: X25519** (RFC 7748). Every side has it without a dependency: Go's
  `crypto/ecdh.X25519()`, a 30-line pure-Python Montgomery ladder over ints (Python's stdlib has
  no EC at all, and `apps/sdk/` vendors nothing), a short BigInt ladder in the orb page's JS (no
  WebCrypto on plain http), and one portable C file on the orb. P-256 would need a big-number
  library in the page and in Python, and point validation everywhere; X25519 needs neither (any
  32 bytes is a valid public key; only an all-zero shared secret is refused).
- **Hash / MAC: SHA-256, HMAC-SHA256** (FIPS 180-4, RFC 2104).
- On the orb all three are **portable C in `main/net/orb_crypto.c`**, used identically by the
  firmware and by the host test, so the code that ships is the code that is tested against the
  RFC vectors. No mbedTLS call in K2 code.
- Random bytes on the orb: `esp_fill_random` (true random once the radio is on; every K2 use
  happens with the network up). Python `os.urandom`, Go `crypto/rand`, JS `crypto.getRandomValues`
  (available on plain http).
- Every comparison of a MAC, a secret or a commitment is constant time (`orb_ct_eq`,
  `hmac.Equal` / `subtle.ConstantTimeCompare`, `hmac.compare_digest`, an XOR-accumulate loop in JS).

Known vectors every implementation's test checks (verified):
- SHA-256("abc") = `ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad`
- HMAC-SHA256(key "Jefe", "what do ya want for nothing?") =
  `5bdcc146bf60754e6a042426089575c75a003f089d2739839dec58b964ec3843` (RFC 4231 case 2)
- X25519 (RFC 7748 §6.1): Alice private `77076d0a7318a57d3c16c17251b26645df4c2f87ebc0992ab177fba51db92c2a`,
  public `8520f0098930a754748b7ddcb43ef75a0dbf3a0d26381af4eba4a98eaa9b4e6a`;
  Bob private `5dab087e624a8a4b79e17f8b83800ee66f3bb1292618b6fd1c2f8b27ff88e0eb`,
  public `de9edb7d7b7dc1b4d35b61c2ece435373f8343c85b78674dadfc7e146f882b4f`;
  shared `4a5d9d5ba4ce2de1728e3bf480350f25e07e21c947d19e3376f09b3c1e161742`.
  Scalars are clamped as RFC 7748 decodeScalar25519; the u-coordinate's top bit is masked.

`tests/fixtures/k2-auth-vectors.json` (written in k2-1 by `apps/sdk/orbauth.py`) carries these
plus protocol vectors (§3–§5: a commitment, a code, a secret, a canonical string and its
signature, a key wrap). The C, Go, Python and JS implementations are each tested against that
one file, so the four cannot drift.

Hex is always lowercase on the wire; a reader refuses upper case or any non-hex character.

## 2. Callers

At most **8 paired callers** (`ORB_AUTH_MAX_CALLERS`). Each record:
`id` (8 random bytes, shown as 16 hex), `secret` (32 bytes), `kind` (`manager`, `phone`, `sdk`,
`key`), for a key `type` (`signed` or `bearer`) and `scopes`, `name` (1–32 bytes of printable
UTF-8: no byte < 0x20, no 0x7f, no `"` or `\`), `created` and `last_use` (the orb's epoch
seconds; 0 = never).

Persisted as one versioned blob in NVS namespace `orb.pair`, key `callers`, **on the
`NET_NVS_PARTITION` partition** (the one `net_factory_reset` erases whole), so every factory
reset (serial `RESET ALL`) empties it. A blob that fails validation loads as an empty list and
logs one line; it never crashes and never half-loads. Written on: pairing confirmed, key created,
caller removed, cable pairing; `last_use` is kept in RAM and written at most once per hour per
caller (flash wear).

## 3. Pairing (phone, Orb Manager, orbsdk)

Unauthenticated routes, class `PAIRING`. Each needs `Content-Type: application/json` (else
**415** `json_only`), a body of at most 512 bytes (else **413** `too_large`), and well-formed
JSON with exactly the keys listed (else **400** `bad_request`).

1. Caller makes an X25519 key pair (skC, pkC) and sends a commitment to pkC **before** it sees
   the orb's key: `POST /api/v1/pair/begin`
   `{"name":"<1-32>","kind":"manager"|"phone"|"sdk","commit":"<hex SHA-256(pkC)>"}`
   → **200** `{"pair":"<16 hex>","orb_pub":"<64 hex pkO>","expires":120}`.
   The orb makes a fresh (skO, pkO) for this pairing only.
   - 8 callers already → **409** `full`. Another pairing still waiting → **409** `pairing_busy`
     (a waiting pairing is cancelled by a turn on the orb, or expires 120 s after its begin).
2. `POST /api/v1/pair/reveal` `{"pair":"<16 hex>","pub":"<64 hex pkC>"}` → the orb checks
   SHA-256(pkC) against the commitment (constant time); a mismatch → **400** `bad_commit` and the
   pairing is dropped. shared = X25519(skO, pkC); all-zero → **400** `bad_key`, dropped. Otherwise
   **200** `{"state":"confirm"}` and the orb's glass shows the 6-digit code, the caller's name and
   kind, and "press to pair, turn to cancel". The orb never sends the code.
3. Both screens show `code` = big-endian uint32 of SHA-256("GORB-CODE-1" ‖ pkC ‖ pkO)[0:4],
   mod 1 000 000, as 6 digits with leading zeros. The owner compares and presses the **physical**
   knob. A turn or a long press cancels. A synthetic knob event (`/api/v1/control/knob`, the
   debug `/api/v1/screen`) never reaches the pairing card (§7).
4. Caller polls `POST /api/v1/pair/wait` `{"pair":"<16 hex>"}` about once a second →
   **200** `{"state":"confirm"}` while waiting, **200** `{"state":"paired","id":"<16 hex>"}` once
   pressed (kept answerable for 30 s, then forgotten), **410** `no_pairing` once cancelled, expired
   or unknown. A press with 8 callers already stored (a cable pairing raced it) → the pairing
   ends **410** `full`.
5. Both sides derive `secret` = SHA-256("GORB-PAIR-1" ‖ shared ‖ pkC ‖ pkO) (32 bytes). Labels
   are their ASCII bytes with no terminator. Private keys and the shared value are wiped after
   use. The secret never crosses the network: a capture of the whole exchange (commit, pkO, pkC,
   the pairing id, the caller id) yields nothing that signs.

The commitment is what makes 6 digits enough: a man in the middle must fix its key to the orb
before it sees pkO, and send its key to the phone before it sees pkC, so it gets one 1-in-a-million
guess per attempt, and every attempt puts a code on the orb's glass.

**Over the USB cable** (ruling 53: the cable is trusted): serial verb `PAIR <hex name>` (the
operand is hex-encoded UTF-8, like `NAME`'s; the kind is `manager`). → `PAIR-ACK <id16> <secret64>`,
or `PAIR-NAK full` / `PAIR-NAK bad-hex` / `PAIR-NAK bad-name`. The ACK line is written with
`printf` to the console and **never through `ESP_LOG*`**, so the log ring (and the debug
`/api/v1/log` door) never holds a secret. No knob press: holding the cable is the proof.

## 4. Signed requests

Every request that is not `OPEN`, `CAPTIVE`, `PAIRING` (or `WIFI_SETUP` during a setup boot)
carries either a signature or, on `CONTROL` routes only, a bearer key (§5).

Headers:
- `X-Orb-Caller: <16 hex id>`
- `X-Orb-Boot: <32 hex>` — the orb's boot id (16 random bytes made once per boot)
- `X-Orb-Time: <decimal seconds>` — on the **orb's** clock (1–12 digits, no sign)
- `X-Orb-Nonce: <32 hex>` — 16 fresh random bytes per request
- `X-Orb-Body: <64 hex SHA-256 of the exact body bytes>` (of the empty string when there is no body)
- `X-Orb-Sig: <64 hex HMAC-SHA256(secret, canonical)>`

`canonical` is these eight lines joined by `\n`, with no trailing newline:
```
GORB-HMAC-1
<METHOD, upper case, e.g. POST>
<request-target exactly as sent: path and ?query, e.g. /api/v1/sd/ls?path=%2Fmaps>
<X-Orb-Body value>
<X-Orb-Time value>
<X-Orb-Nonce value>
<X-Orb-Boot value>
<X-Orb-Caller value>
```

A client learns the orb's clock and boot id from the open `GET /api/v1/status`
(`"epoch"`, `"boot"`, and `"auth":1` meaning "this firmware enforces K2"), keeps
`offset = epoch − local_now`, and signs with `local_now + offset`. On **401** `stale_time` or
`stale_boot` the refusal body carries `"epoch"` and `"boot"`; the client re-syncs and retries
**once** with a new nonce. A client with no pairing for an orb whose status has no `auth` field
(older firmware) sends unsigned requests as before.

**The clock decision.** The orb checks `|X-Orb-Time − time(NULL)| ≤ 300` against its own
clock, whatever it says, synced or not (an AP-isolated orb never syncs). The boot id in every
signature is what makes that safe: the nonce store lives in RAM and starts empty each boot, so
without the boot id a request captured just before a reboot could be replayed after it, and an
unsynced orb's clock restarts at the same epoch every boot. With it, a signature is good for one
boot and at most 5 minutes of it, and inside that window each nonce is accepted once. An SNTP
step mid-boot just makes callers re-sync once (stale_time).

**Nonce store** (amended by bench integration-7 F17): one store **per caller**, 32 entries
(nonce, time) and a **floor**, in PSRAM (`orb_auth_t.replay`, 6,272 B for the 8 callers). An entry
is live while its time is above its caller's floor and within 300 s of now. A request whose
`X-Orb-Time` is at or below its caller's floor, or whose nonce is live in its own store or in another
listed caller's → **401** `replayed`. A new nonce takes a free or non-live slot; when all 32 of the
caller's entries are live, the **oldest is evicted and the floor rises to its time**; only when that
oldest entry is not older than the new request (more than 32 requests from one caller in one
second) → **429** `busy`, for that caller alone. Nonces are recorded only after the signature checked
out, so garbage cannot fill a store.

Why this shape: the first store was one table of 96 entries for the whole orb, fail closed when
all were live. Ordinary traffic (a signed apps read every 2 s, the log every 10 s, Orb Manager's
polls: ~0.6 requests a second) filled it in about 2.5 minutes, and from then on every signed caller,
the hub included, got 429 for the rest of the window. Per-caller stores mean no caller can spend
another's room. The floor keeps replay protection exact without a store sized for 300 s of traffic:
every nonce accepted in the window is either still stored or at or below the floor, so its replay is
refused either way. What a busy caller gives up is reordering only — its acceptance window behind its
newest request shrinks from 300 s to the span of its last 32 requests (32 s at one a second), and
clients sign as they send. The one availability cost: an orb clock stepped backward by more than that
span makes a caller's re-synced requests `replayed` until the clock passes its floor again.

**Body integrity:** the signature covers `X-Orb-Body`, checked before the handler runs, so an
unpaired or forged request is refused before one body byte is read. The body itself is hashed as
the handler reads it (§8, the recv wrapper); when the last declared byte arrives and the hash
differs, that read fails (`HTTPD_SOCK_ERR_FAIL`) and the handler aborts as for a dropped client,
before anything is committed. `Content-Length: 0` with a non-empty-string hash → 401 `bad_signature`.

## 5. API keys

`POST /api/v1/keys` (class `PAIRADMIN`: a person caller, never a key)
`{"name":"<1-32>","type":"signed"|"bearer","scopes":[...]}` →
**200** `{"id":"<16 hex>","type":"…","scopes":[…],"wrapped":"<64 hex>"}`.
- `signed`: a non-empty list without duplicates from `read`, `settings`, `themes`, `apps`,
  `control`, each one the creator itself holds (a phone cannot make an `apps` key).
- `bearer`: exactly `["control"]`.
- Anything else → **400** `bad_request`; 8 callers → **409** `full`.
- The key's 32-byte secret is random; `wrapped` = secret XOR SHA-256("GORB-WRAP-1" ‖
  creator's secret ‖ the key id as its 16 ASCII hex chars ‖ the request's `X-Orb-Nonce` as its 32
  ASCII hex chars). Only the creator can unwrap it; it is shown once and never again (the list
  never carries a secret).
- A signed key signs exactly like any caller (§4). A bearer key sends
  `Authorization: Bearer orbk_<id16>_<secret64>`; the orb compares the secret in constant time.
  A bearer key is replayable by anyone watching the LAN, which is why it reaches only `CONTROL`.

## 6. Route classes and rights

`orb_auth_route_class(path_without_query, method)` answers one class for every route in
`orb_net.c`'s table; a route not in the table is `NEVER` (fail closed).

| Class | Routes |
|---|---|
| `OPEN` | GET `/`, `/manifest.webmanifest`, `/icon.png`, `/maps.js`, `/api/v1/status` (the SD preview was OPEN until v1.9.15; READ since, owner 2026-11-30) |
| `CAPTIVE` | GET `/generate_204`, `/hotspot-detect.html`, `/favicon.ico`, `/gen_204`, `/connect/test.php`, `/connecttest.txt`, `/redirect` (Windows' NCSI pair, bench integration-9b note) |
| `PAIRING` | POST `/api/v1/pair/begin`, `/api/v1/pair/reveal`, `/api/v1/pair/wait` |
| `WIFI_SETUP` | GET `/api/v1/wifi/scan`, POST `/api/v1/wifi/join`, POST `/api/v1/wifi/ap` |
| `WIFI` | POST `/api/v1/wifi/mode`, POST `/api/v1/reprov` |
| `FIRMWARE` | POST `/api/v1/ota` |
| `NEVER` | POST `/api/v1/factory`, and anything not in the table |
| `DEBUG` | every route registered under `CONFIG_ORB_DEBUG_HTTP` (`/api/v1/screen`, `/fb`, `/log`, `/api/v1/debug/*`) |
| `PAIRADMIN` | GET `/api/v1/paired`, POST `/api/v1/paired/remove`, POST `/api/v1/keys` |
| `CONTROL` | POST `/api/v1/control/show`, POST `/api/v1/control/knob` |
| `FILES` | POST `/api/v1/sd/mkdir`, `/api/v1/sd/rm`, `/api/v1/sd/write`, `/api/v1/images/delete` (§71.6, v1.9.0) |
| `THEMES` | POST `/api/v1/sd/theme`, `/api/v1/sd/bundle`, `/api/v1/sd/delete`, `/api/v1/sd/rescan` |
| `APPS` | POST `/api/v1/apps/install`, `/api/v1/apps/face`, `/api/v1/apps/uninstall`, `/api/v1/apps/clear`, `/api/v1/sd/app` (v1.9.16 briefly had a permissions POST here; it is gone: permissions are shown, not switched, owner ruling 2026-12-02) |
| `SETTINGS` | every other POST in the table (config, name, home, places, places/maps, sound, sound/test, units, display, carousel, apps/cfg, reboot, studio) |
| `READ` | every other GET in the table (config, home, places, sound, units, display, apps, apps/editor, apps/cfg, apps/settings, carousel, sd, sd/ls, sd/preview since v1.9.15, sd/design, theme_cache) |

Rights (`orb_auth_may(caller, class)`):
- `manager`, `sdk`: every class but `NEVER`.
- `phone`: `READ`, `SETTINGS`, `THEMES`, `FILES`, `WIFI_SETUP`, `WIFI`, `PAIRADMIN`, `CONTROL`
  (§14.9: settings, places, theme choice, maps, app settings, Wi-Fi set-up-again; not app
  installs, firmware or debug).
- signed key: its scopes, `read`→`READ`, `settings`→`SETTINGS`, `themes`→`THEMES`,
  `apps`→`APPS`, `control`→`CONTROL`. Never anything else.
- bearer key: `CONTROL` only.
- During a setup boot (`s_setup_boot`: the orb is on its own hotspot with no working network)
  `WIFI_SETUP` is open to anyone, because the hotspot is the only way in and nobody can have
  paired yet. Outside a setup boot it is a person caller's.

Developer mode has no LAN route and gets none; factory reset over the LAN is `NEVER`
(**403** `not_over_lan`): it stays on the orb and the cable (serial `RESET ALL`).

## 7. The `control` routes

`POST /api/v1/control/show` `{"slug":"<app slug>"}` → the router's own switch
(`input_router_request`, applied on the LVGL task by the same `set_screen` the rotation's
`input_router_show` uses), **no reboot**, nothing stored.
- **200** `{"state":"accepted","slug":"…"}`; unknown slug → **404** `no_such_app`; found but
  not `ORB_APP_KIND_APP` (the shell, the menu, a non-walkable row) → **409** `not_walkable`;
  a pairing on the glass → **409** `pairing_on_glass`.

`POST /api/v1/control/knob` with exactly one of `{"turn":n}`, `{"press":true}`, `{"hold":true}`:
- `n` an integer with 1 ≤ |n| ≤ 10. A fraction, 0, |n| > 10, `1e999`, a string, `null`, two
  keys, an unknown key → **400** `bad_request`.
- Delivered through the knob's own input path, on a **control channel** of its own in
  `input_router.c`, which the poll applies only while the current entry is an
  `ORB_APP_KIND_APP` entry and no pairing card or share window holds the glass; otherwise the
  queued events are dropped. So a key can never steer the menu, Settings or the pairing card.
- Refused up front: a pairing on the glass → **409** `pairing_on_glass`; the current entry is
  not an app → **409** `not_app_on_glass`; a `turn` while the app does not own the knob
  (nothing armed: a turn would step the carousel, which is `show`'s job) → **409** `not_armed`.
- Bounded: one global token bucket, 5 tokens, one back every 250 ms (4 events/s sustained).
  Empty → **429** `slow_down` with `Retry-After: 1`. Each accepted request costs one token.
- **200** `{"state":"accepted"}`.

"Start the pomodoro" is `show {"slug":"pomodoro"}` then `knob {"press":true}`.

Both bodies: `Content-Type: application/json` (415), ≤ 512 bytes (413), malformed (400).

## 8. The gate (firmware)

Every route in `orb_net.c`'s table registers through one wrapper, `h_gate`, whose `user_ctx`
points at the original table entry; nothing else calls a handler. Order of checks (first
failure answers):
1. **Host check** (skipped for `CAPTIVE`): the `Host` header, lower-cased, a trailing dot and a
   `:80` (the configured port) allowed, must equal the station IP, the hotspot IP (while the
   hotspot is up) or the mDNS host name `orb-xxxxxx.local`. Missing or anything else → **421**
   `wrong_host`. (DNS rebinding: a page on `evil.example` that rebinds to the orb still sends
   `Host: evil.example`.)
   **The setup hotspot's portal (bench F16, i7):** during a setup boot with the hotspot up, a
   **GET** whose `Host` was sent and is not one of the above is answered **302** to
   `http://<hotspot IP>/` (`orb_auth_portal_url`, verdict code `portal`) instead of 421, and no
   handler runs. The captive DNS answers every name with the hotspot, so a phone's sign-in
   browser asks under the probe's name; the 302 carries nothing of the orb's, and the page it
   leads to loads under the hotspot IP, where this check holds as written. Every other method, a
   missing `Host`, no hotspot, and any boot that is not a setup boot still get 421. The captive
   probes' own 302 names the same absolute URL (a relative `/` resolves against the probe's host).
2. A request-target not starting with `/` → **400** `bad_request`.
3. Class: `OPEN`, `CAPTIVE`, `PAIRING`, and `WIFI_SETUP` during a setup boot → handler.
4. `NEVER` → **403** `not_over_lan` for `/api/v1/factory`, **403** `forbidden` otherwise.
5. `Authorization: Bearer …` present: a bearer key whose secret matches (constant time) else
   **401** `unpaired`; class not `CONTROL` → **403** `forbidden`; else handler.
6. `X-Orb-Caller` missing or not a stored caller, or a bearer key trying to sign → **401** `unpaired`.
7. `X-Orb-Boot` ≠ this boot → **401** `stale_boot`.
8. `X-Orb-Time` malformed or more than 300 s off → **401** `stale_time`.
9. `X-Orb-Nonce`, `X-Orb-Body`, `X-Orb-Sig` malformed, or the HMAC differs → **401** `bad_signature`.
10. `orb_auth_may` says no → **403** `forbidden`.
11. Time at or below the caller's floor, or nonce live → **401** `replayed`; the caller's store full
    of entries no older than this request → **429** `busy`; else recorded (evicting the caller's
    oldest entry under its floor when full, §4).
12. Body hash armed for the recv wrapper; `last_use` updated in RAM; handler.

The recv wrapper: after its includes `orb_net.c` defines
`#define httpd_req_recv(r, b, n) orb_gate_recv((r), (b), (n))`; `orb_gate_recv` calls the real
`(httpd_req_recv)(…)` (parenthesised, so the macro does not recurse), feeds what it read to the
armed SHA-256, and at the last declared byte compares; a mismatch returns `HTTPD_SOCK_ERR_FAIL`.
One static gate context is enough: httpd runs one task.

Refusals are JSON, `Cache-Control: no-store`, shaped `{"error":"<sentence>","code":"<code>"}`;
`stale_time` and `stale_boot` add `"epoch":<orb now>,"boot":"<boot id>"`. The page shows
`error` as it does today. Codes and sentences, verbatim:

| code | status | error |
|---|---|---|
| `wrong_host` | 421 | `this orb answers only to its own address` |
| `unpaired` | 401 | `pair with this orb first` |
| `stale_boot` | 401 | `the orb restarted since this was signed` |
| `stale_time` | 401 | `the request's time is more than five minutes from the orb's clock` |
| `bad_signature` | 401 | `the request's signature did not check out` |
| `replayed` | 401 | `this request was already used` |
| `forbidden` | 403 | `this caller is not allowed to do that` |
| `not_over_lan` | 403 | `a factory reset is done on the orb itself or over the USB cable` |
| `busy` | 429 | `too many signed requests at once; try again in a minute` |
| `slow_down` | 429 | `too many knob events; slow down` |
| `too_large` | 413 | `the request body is too large` |
| `bad_request` | 400 | `the request is not valid` |
| `json_only` | 415 | `send this as application/json` |
| `full` | 409 / 410 | `this orb already has 8 paired callers; remove one first` |
| `pairing_busy` | 409 | `another pairing is waiting on the orb's screen` |
| `no_pairing` | 410 | `that pairing is not waiting any more` |
| `bad_commit` | 400 | `the key does not match its commitment` |
| `bad_key` | 400 | `that key cannot be used` |
| `no_such_caller` | 404 | `no paired caller with that id` |
| `no_such_app` | 404 | `no installed app by that name` |
| `not_walkable` | 409 | `that app can't be put on the display` |
| `pairing_on_glass` | 409 | `a pairing is waiting on the orb's screen` |
| `not_app_on_glass` | 409 | `knob input goes to an app; show one first` |
| `not_armed` | 409 | `a turn goes to an app that owns the knob; press first` |

## 9. The paired list

`GET /api/v1/paired` (`PAIRADMIN`) → `{"max":8,"you":"<caller id>","callers":[{"id":"…",
"name":"…","kind":"manager|phone|sdk|key","type":"signed|bearer" (keys only),"scopes":[…]
(keys only),"created":N,"last_use":N}]}`. `POST /api/v1/paired/remove` `{"id":"<16 hex>"}` →
**200** `{"removed":"<id>"}` (RAM and NVS at once: the removed caller's very next request is
401 `unpaired`), unknown → **404** `no_such_caller`. A caller may remove itself.

On the orb: Settings gains a **PAIRED** page listing each caller as `name · kind`, with last
use; a press on a row arms "press again to remove <name>", a second press removes it (two-press,
like the app doors). The pairing card (§3 step 3) is forced over any page while a pairing waits.
The orb page's QR code and its home-screen hint use `http://orb-xxxxxx.local/`.

## 10. Status additions

Both `/api/v1/status` bodies gain `"auth":1,"boot":"<32 hex>"` (`epoch` is already there).

## 11. Hostile cases (the K2 gate): each is a test with this outcome

| Case | Outcome | Tested in |
|---|---|---|
| unpaired write (no headers) | 401 `unpaired`, nothing changes | C core, orbfake, orbsdk, Orb Manager |
| bad signature (one byte off; wrong secret; body swapped after signing) | 401 `bad_signature`; a swapped body fails at the last read | C core, orbfake |
| replay (same nonce twice) | second is 401 `replayed` | C core, orbfake, orbsdk |
| stale / future time (±301 s), wrong boot | 401 `stale_time` / `stale_boot` with epoch+boot; client re-syncs once | C core, orbfake, clients |
| Host header for another name | 421 `wrong_host` | C core, orbfake |
| hostile page's no-cors POST (`text/plain`, no headers) to a write, and to `pair/begin` | 401 `unpaired`; `pair/begin` 415 `json_only`, no code on the glass | C core, orbfake |
| capture of a whole pairing | no value derivable from the transcript signs; the secret appears nowhere in it | C core, Python |
| 9th pairing (and 9th key) | 409 `full` | C core, orbfake |
| bearer key on a non-control route | 403 `forbidden`; on `control/show` + `knob press` 200 (the pomodoro starts) | C core, orbfake, Orb Manager |
| knob burst over the cap | the 6th request inside a second is 429 `slow_down` | C core, orbfake |
| huge / non-finite / fractional / zero `turn` | 400 `bad_request` | C core, orbfake |
| `show` an unknown slug / a non-walkable entry | 404 `no_such_app` / 409 `not_walkable` | firmware glue (build), orbfake |
| oversized body on a small route | 413 `too_large` | C core, orbfake |
| malformed JSON | 400 `bad_request` | C core, orbfake |
| removing a paired caller | its next write 401 `unpaired` | C core, orbfake, Orb Manager |
| factory reset | the list is empty (blob on `NET_NVS_PARTITION`; RAM cleared) | C core (textual + RAM), orbfake |
| synthetic knob press while a pairing waits | 409 `pairing_on_glass`; the pairing is not confirmed | C core, glue |

## 12. What K2 does not do (named omissions)

- TLS on the LAN (§14.9: no phone trusts a certificate the orb could have; RAM).
- App APIs joining `control` (a later slice). Home Assistant discovery and pairing (shelved).
- orbsdk cable pairing (Python has no serial port in the stdlib); Orb Manager pairs over the
  cable when it holds the orb's port.
- The bench scripts under `tools/bench/` and `tools/fbgrab.py` dial debug routes unsigned and
  stop working against K2 firmware until they sign (they can use `apps/sdk/orbauth.py`).
