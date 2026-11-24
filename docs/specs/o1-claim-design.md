# O1-claim: the firmware half of web onboarding (`CLAIM`, the claim call, the device token)

Source: orb-os-net `docs/specs/o2-setup-design.md` §2.4 (the O1 contract the site is built and
tested against, branch `o2-setup` 23bf478), its §1 step 6 and §11 (firmware-side gaps), and
`docs/design.md` §14.1, §14.2, §14.6, §14.7 ("The device address"), rulings 46, 47, 52, 53, 55.
Owner ruling 2026-11-23: O1's claim half ships in v1.9.0.

Built on `release/v1.9.0-full` at c28fc135. Every `file:line` below is that commit.

## 0. What this slice is, and what of the O1 row it is not

The O1 row of design.md §12 is the whole device side of the site: device address, setup screen,
`CLAIM`, the claim call, the token, Studio Mode, the daily check-in, telemetry, the move order and
the Server setting. **This slice is the part `/setup` waits on**:

| In | Out (later O1 work, named so nobody reads it as done) |
|---|---|
| `CLAIM <code> <hex-origin>` on the serial door, its window and its answers | `PROV … CLAIM=` (design.md §14.6): the built site sends a separate `CLAIM` line (o2 §1 step 6), so the field has no sender |
| the claim call `POST <origin>/api/orb/v1/claim`, its answers as `CLAIM-OK` / `CLAIM-FAIL <word>` | Studio Mode, the work poll, the report (O3 lands the site half) |
| the device token and the device origin in `storage`, one record | the daily check-in, telemetry, the move order, the fleet key |
| **Settings → SET UP OVER USB**, the physical-presence window | the locked **Server** row on the orb's settings page and in Orb Manager (§14.7): this slice's only writer of the origin is the cable claim |
| the first-boot lease-then-reboot holding for a claim | the knob confirmation for a takeover and the claimable screen (O4) |
| the `FLASHING` courtesy notice | the seed of clock + Skeleton on a `/setup` orb — **blocked, see §9** |
| an oversize serial line dropped whole (a door fix the claim needs) | narrowing `PROV` to the window (§14.1 says "also takes PROV"); `PROV` stays open as today, see §10 Q4 |

## 1. Wire messages

All orb lines are ESP-IDF log lines `I (<ms>) orb_site: <text>` (tag `orb_site`, the tag the site's
fake orb already uses, o2 `tests/fixtures/o2/fake-orb.mjs:104-114`); the page matches on the text
after the tag (`src/lib/setup/console-lines.ts:138-145`).

| Dir | Line | Where |
|---|---|---|
| page → orb | `CLAIM <code> <hex-origin>\r\n` | dispatched by `dispatch_serial_cmd` (`main/net/orb_net.c:4847`), parsed by `orb_claim_core_line` (`main/net/orb_claim_core.c`) |
| orb → page | `CLAIM-ACK` | the code and origin are held in RAM; the call goes at once if the orb has a lease, else on the lease |
| orb → page | `CLAIM-NAK not-in-setup` | the window is closed (§2). Checked **first**, so a closed door says the same thing to every line |
| orb → page | `CLAIM-NAK bad-code` / `CLAIM-NAK bad-origin` | not exactly two fields; a code that is not 32 lowercase hex; an origin that fails §4.1 |
| orb → page | `CLAIM-NAK busy` | **new word** (§10 Q1): a different code arrives while a call is in flight |
| orb → page | `CLAIM-OK <orb-id>` | the site answered 200 with a well-formed body **and the record is committed to NVS** |
| orb → page | `CLAIM-FAIL <word>` | `invalid` (403), `expired` / `used` (410 by its `error`), `owned` / `limit` (409 by its `error`), `busy` (429 after the retries of §4.3), `refused` (400/413/415), `server` (5xx, any other status, or a 200 whose body fails §4.2), `no-internet`, `tls`, and **new**: `orb-error` (the orb itself could not finish: no memory for the call, or the NVS commit failed) |
| orb → page | `CLAIM-FAIL expired` | also when a held code saw no lease in its 10 minutes |
| page → orb | `FLASHING\r\n` | §6 |
| orb → page | `FLASHING-ACK` | **new, informational**: the page ignores it (no pattern matches it); it replaces today's `serial cmd: unknown verb "FLASHING"` |

A repeat of the **same** `CLAIM` line (the page's `sendUntil` re-pushes every 2 s until it hears an
answer, `src/components/setup-flow.tsx:283-284`) answers `CLAIM-ACK` again in every state: an ACK
lost on the wire must not turn into a refusal on the re-push.

### 1.1 The serial door's line rule

`prov_reader_task` reads with `fgets` into a 528-byte buffer (`orb_net.c:5053`, `:5096`). A longer
line used to arrive as several "lines", each dispatched (the tail of an oversize `PROV` could be read
as a verb). Now a fragment that fills the buffer without a newline marks the line oversize, and the
whole line — that fragment and every fragment up to its newline — is dropped with one warning
`serial door: line over 526 bytes dropped` (the buffer less its newline and NUL). The rule is the pure `orb_serial_guard_feed`
(`orb_claim_core.c`), host-tested. No valid verb is near the limit: the longest `PROV` is 198 bytes,
the longest `CLAIM` 165.

## 2. The window (physical presence, design.md §14.1 and §14.5)

> **Amended by BF §3 (v1.9.1, `docs/specs/bf-v191-bench-fixes-firmware.md` §3).** The window is
> gone: `CLAIM` is taken in every boot, `CLAIM-NAK not-in-setup` is never printed, and Settings →
> SET UP OVER USB is removed. An orb with no link record is claimed at once; an orb that holds one
> prints `CLAIM-CONFIRM` and asks on the glass (K1's physical-knob card, painted by the setup screen
> in a setup boot) before any call. A turned card answers `CLAIM-NAK declined-wait` for 30 s. The
> text below is the v1.9.0 design, kept for its reasons.

`CLAIM` is accepted only while one of these holds:

1. **A first boot:** a setup boot with **no stored credentials** (`s_setup_boot &&
   !s_prov_recovery_session`, latched at `orb_net.c:11244-11251`). A board just flashed at `/setup`
   or factory-reset is in this state. A *recovery* setup boot (stored network refused, or a
   requested re-provision) does **not** open it: the rescue boot comes on its own after an outage,
   and `/api/v1/reprov` is a LAN route, so neither proves a person is at the orb.
2. **Settings → SET UP OVER USB is open and armed:** the page's first row arms a 5-minute window
   on a **physical** knob press only (`input_router_press_physical()`, the DEVELOPER page's latch,
   `main/input/input_router.c:867`). An injected press (`/api/v1/control/knob`, bench injection)
   never arms it and disarms it. The window closes on a second press, on leaving the page, when the
   menu disarms (`menu_view_set_armed(false)`), and when its 5 minutes run out, whichever is first.
   The deadline is kept by the claim module, so a menu that is left by a path that runs no `leave()`
   (a hold, the carousel) still closes the door on time.

Every other moment answers `CLAIM-NAK not-in-setup`. A code accepted while the window was open
stays held after it closes: the window decides who may hand the orb a code, not how long the call
may take.

## 3. The state machine (`orb_claim_core.c`, pure C, the clock passed in)

```
            CLAIM (window open, valid)                lease, or held + already leased
   IDLE ─────────────────────────────▶ HELD ───────────────────────────────▶ CALLING
    ▲  ◀── 10 min with no lease: CLAIM-FAIL expired      │                      │
    │                                                     │ CLAIM same: ACK      │ CLAIM same: ACK
    │      CLAIM different: replace, ACK (newest wins) ◀──┘                      │ CLAIM different: NAK busy
    └──────────────────────────── CLAIM-OK / CLAIM-FAIL <word> ◀────────────────┘
```

- Only RAM. The code never reaches flash (§5 says why); the 10 minutes are counted on the
  monotonic uptime, which needs no wall clock.
- One call at a time, and the core decides every retry (§4.3), so the host test drives the whole
  machine, retries included, with no network.
- The code and the response buffer are zeroed when the call ends, whatever the end.

## 4. The claim call

```
POST <origin>/api/orb/v1/claim
content-type: application/json
accept: application/json
user-agent: gorb-os/<stamp> (claim)
{"code":"<32 hex>","hardwareId":"aa:bb:cc:dd:ee:ff","board":"esp32s3","firmware":"<stamp>"}
```

Exactly those four keys in that order, nothing else (the site refuses any fifth,
o2 `src/lib/orbs.ts:175-179`). `hardwareId` is the **base** MAC (`esp_read_mac(…, ESP_MAC_BASE)`,
the one `h_status` reports, `orb_net.c:2584-2590`) lowercase with colons; `firmware` is
`esp_app_get_description()->version`. The body is built by `orb_claim_core_body` with JSON escaping
(the stamp grammar needs none, but a hand-built image's stamp is not trusted to keep it).

The call runs on its own task (`orbclaim`, 8 KB stack in PSRAM, its TLS in PSRAM through
`orb_tls_mem_psram_for_me()`, the `appnet` pattern, `main/app/orb_app_net.c:322-335`), created on
the first claim and parked between claims. It uses the OS's client (`main/net/orb_https.c`), one
connection, not kept, 10 s timeout. It waits up to 20 s for a 1536-byte internal block (appnet's
`NET_MIN_LARGEST`) before it opens, and fails `orb-error` if none comes.

### 4.1 The origin

`<hex-origin>` decodes (PROV's hex rule, `orb_net.c:4810-4826`) to `https://<host>[:<port>]`:
host of letters, digits, `-` and `.` (labels non-empty, no leading/trailing `-` or `.`), a port of
1–5 digits in 1–65535, no userinfo, path, query or fragment, **at most 63 bytes** (the client's
`origin[64]`, `orb_https.c:21`). Stored lowercase. `http://` is refused (`bad-origin`) unless the
firmware is built with `CONFIG_ORB_CLAIM_ALLOW_HTTP=y` — a developer option, default `n`, absent
from `sdkconfig.defaults`, and a host lint fails the suite if either changes.

TLS: `esp_crt_bundle_attach` on every client (`orb_https.c:81`), the bundle gorb-os already carries;
esp-tls checks the host name against the certificate. No redirect is followed (the client reads
with `open`/`fetch_headers`, never `perform`): a 3xx is `server`.

### 4.2 The answer

The body is read into a 1024-byte buffer; a declared or actual length over that stops the read and
is `server`. Statuses map as in §1. For 409 and 410 the `error` word picks the CLAIM-FAIL word; a
missing or unreadable `error` reads as `owned` / `expired`.

A 200 is accepted only as **one JSON object** (orb_json, `main/app/orb_json.c`, nothing after it but
white space) holding:

- `token`: a string `orbd.` + 43 base64url characters, nothing else (o2 `src/lib/orbs.ts:41`);
- `orb`: an object whose `id` is a string of 1–64 of `[A-Za-z0-9_-]` (a cuid, printed on the
  console in `CLAIM-OK`, so its alphabet is checked before it is printed).

Each of `orb`, `token`, `orb.id` at most once (a second `token` is a refusal, never "the last one
wins"). **Unknown keys are ignored**, at any depth, so O3 can add to the answer without breaking
every v1.9.0 orb; they cannot reach anything, because nothing but the two checked strings is kept.
A body that fails any rule is `server`, and the token in it is discarded.

### 4.3 Retries (all in the core)

- connect failures before a byte is sent (`ESP_ERR_HTTP_CONNECT`): once more after 3 s — the first
  connect right after a lease can meet a resolver not ready yet. A request that was sent is never
  re-sent on a transport error, because the site may have redeemed the code: re-sending would only
  earn `used`.
- 429: twice more, after `Retry-After` seconds (default 5, capped at 30).
- nothing else is retried, and the whole call gives up 90 s after it started.

Transport failures are told apart by esp-tls's last error (`orb_https_last_tls_error`, new):
certificate flags set or an mbedTLS handshake error → `tls`; anything else (resolve, connect,
timeout) → `no-internet`.

## 5. What is stored, and the first-boot reboot

**One NVS record**, partition `storage` (the credentials' partition, `orb_net.c:167`), namespace
`orb.site`, key `link`, one blob:

```
u8 version = 1 | u8 n | origin[n] | u8 n | orb_id[n] | u8 n | token[n]     (≤ 1+64+65+49 bytes)
```

- Written only after a 200 passed §4.2, by **one** `nvs_set_blob` + `nvs_commit` on the radio task
  (the serial verbs' task, internal stack: a flash write from the claim task's PSRAM stack would
  assert, `orb_net.c:1696-1712`). NVS writes one entry atomically, so power lost mid-write leaves
  the old record or the new one, never an origin from one claim with a token from another.
- Read back as unlinked when any field fails its own grammar (the pairing store's rule,
  `orb_net.c:3139-3146`).
- **The token is never logged, printed, put in `/api/v1/status` or any LAN answer, or sent
  anywhere** — this slice has no caller that sends it at all. A host lint pins that no log or
  print call in `orb_claim.c` names it, and that no LAN handler includes `orb_claim`.
- `RESET ALL` and the factory reset erase it with the whole partition (`orb_net.c:1192`); a
  `/setup` full flash erases the chip.
- **Changing the origin unlinks**: a new claim's record replaces the old one whole, so the old token
  is gone the moment a claim at another origin succeeds, and it was never sent to the new one. A
  failed claim leaves the old record as it was.

**The first-boot reboot: the claim completes before it, nothing is persisted.** A setup boot reboots
into the dial once its lease is held and the AP has closed (`ap_close`, `orb_net.c:1459-1479`, 120 s
after the lease by `CONFIG_ORB_NET_AP_HOLD_S`). With a claim `HELD` or `CALLING`, `ap_close` closes
the AP and **defers** the reboot; the claim's end (its result line printed first) brings the
deferred reboot. The claim is bounded at 90 s, so the deferral is too.

Why not persist the pending code across the reboot: the code is a bearer credential for binding the
orb to an account. Written to flash it outlives the session on a part with no flash encryption
(ruling 53), it needs a single-use mark and an expiry that the next boot must enforce before SNTP has
given it a clock, and it turns a power cut into a replay window. Held in RAM it dies with the boot.
The cost of the RAM choice is one case: power lost after the site redeemed the code but before the
orb committed the token. The site then holds a token the orb never got; the owner re-runs `/setup`,
and the same owner's re-claim mints a new token and revokes the lost one (o2 H7). Nothing is left
half-linked on the orb.

The claim runs in the setup boot, where nothing of the dial is up; the TLS handshake there has not
been measured on hardware (§11 bench step 3 measures it).

## 6. `FLASHING`

The courtesy notice before `/setup` writes an update (o2 §1 step 3). The orb answers `FLASHING-ACK`
and, in a normal boot, parks the dial behind the overlay reading `updating over usb` (the store
door's own park, `orb_theme_upload_park`, posted to the jobs worker). If no flash follows — the page
was closed, the write was refused — the dial comes back after 3 minutes. A repeat re-arms the 3
minutes without parking twice. In a setup boot there is no dial to stop; the QR stays.

The cable can already reboot and reset the orb (`MODE`, `RESET ALL`), so a notice that parks the
dial for 3 minutes gives a program on the cable nothing new.

## 7. The device origin and the site's `ORB_DEVICE_HOST`

The orb calls whatever origin the cable gave it — the site's `deviceOrigin()` (o2
`src/lib/orb-doors.ts:44-49`): `https://<ORB_DEVICE_HOST>` when the site has a device host, else the
main origin. There is **no baked-in host and no fallback** (§14.7): an orb whose record is gone is
set up again at `/setup`. The record's origin is the "Server" of ruling 52 as far as this slice
goes; the settings-page row that changes it (behind an unlock and a confirmation) is later O1 work,
and when it lands it must erase the record, which this slice's record layout makes one delete.

## 8. Threat model

| Who | Wants | Stopped by |
|---|---|---|
| a program on a computer the orb is plugged into, nobody at the orb | bind the orb to its own account | the window (§2): first boot only, or a physical press; a configured orb answers `not-in-setup` |
| the same program, during the window | a malformed line that crashes or confuses the door | the line guard (§1.1), exact two-field parse, fixed buffers, PROV's hex rule |
| a network attacker | a fake site that hands the orb a token, or reads the code | TLS against the bundled CAs with the host checked; no http in release builds; no redirect followed |
| a malicious or broken site (or a captured domain) | overflow the orb, smuggle state | 1 KiB cap, one JSON object, two checked strings kept, duplicates refused, everything else dropped |
| anyone on the LAN | read the token | nothing serves it: not status, not any route; it is in `storage` only |
| someone holding the board | read the token from flash | not addressed (no flash encryption, ruling 53); the owner releases the orb on `/me/orbs`, which revokes the token |
| a replayed code | claim twice | the site's single-use mutex; the orb never re-sends a request it sent |
| power loss | a half-written link | one blob, one commit (§5) |

## 9. Seeding clock + Skeleton on a `/setup` orb — blocked on a decision

The ask: a board flashed and claimed at `/setup` must not boot to a bare shell; seed it as F28's
cable onboarding does. **That path cannot run from the firmware**, and this slice does not pretend
to: F28 (a20e6bb9) is Orb Manager's join pushing `clock.orbapp` (1,268,411 B) and
`skeleton.orbtheme` (3,495,144 B) from its own shelf (`tools/orb-manager/apps/`, `themes/`) over the
LAN store door. The firmware image carries no shelf (D36; the app slot is 2.75 MB and the image
already 2,590,992 B, `partitions.csv`), the release's flash plan carries only bootloader, table,
otadata and app (the shipped bundle `tools/orb-manager/internal/firmware/bundle/orb-firmware.zip`
holds exactly those four images), and the site has no door that
serves an app or theme to an orb (`src/app/api/orb/v1/` holds only `claim`). The bytes are not on
the orb, and no built door can bring them. Options are in the report (Q2).

## 10. Contract changes for the site (o2 §2.4)

1. `CLAIM-NAK busy` (new word): `claimOutcome` already words any NAK other than `not-in-setup` as
   "The orb refused the setup code." — acceptable; a sentence of its own would be better.
2. `CLAIM-FAIL orb-error` (new word): falls to `claimFailSentence`'s default ("couldn't reach the
   site"), which is wrong for it. Suggested: "The orb couldn't finish the claim (it ran out of memory
   or couldn't save). Restart it and try again."
3. `FLASHING-ACK` (new, ignored by the page).
4. `CLAIM-FAIL busy` comes after the orb's own two retries, so "The orb will try again" in
   `claimFailSentence("busy")` is no longer true when the page reads it.
5. An origin over 63 bytes is `bad-origin`: `ORB_DEVICE_HOST` must keep `https://<host>` within
   63 bytes (the beta's `https://test.theorb.studio` is 26).
6. A recovery setup boot answers `not-in-setup`, and the page then tells the owner to open
   Settings → Set up over USB — which a setup boot has no menu for. After the PROV lands and the
   orb reboots into the dial, the owner can; the page could say so for a `b`-state orb.

The fake orb (`tests/fixtures/o2/fake-orb.mjs`) is updated to these lines in a patch handed to the
site's owner (the report names it); this repo does not write to orb-os-net.

## 11. Acceptance (each a test unless marked bench)

`tools/host_claim_test.py` compiles `orb_claim_core.c` and `orb_json.c` verbatim with a harness, and
lints the glue; `--mutations` proves each check bites.

| # | Hostile case | Expected | Test |
|---|---|---|---|
| A1 | a line over 526 bytes; one of exactly 526 plus its newline; a run of fragments; a newline-only line | the oversize line dropped whole (no fragment dispatched), the next line read normally | core `guard` |
| A2 | `CLAIM` with 0, 1, 3 fields; a 31/33-char code; uppercase hex; odd-length or bad-nibble origin hex; `-` as origin | `bad-code` / `bad-origin` | core `line` |
| A3 | origins: `http://` (release), `ftp://`, userinfo, a path, `?q`, `#f`, port 0, 65536, 6 digits, empty host, `..`, a trailing `.`, a leading `-`, 64 bytes, an embedded NUL | `bad-origin`; with the dev option, `http://` only is let through | core `origin` |
| A4 | `CLAIM` outside the window (normal boot; recovery setup boot; the USB window expired, closed, or armed by an injected press) | `not-in-setup`, nothing held | core `line` + menu test + glue lint |
| A5 | the same line twice in each state; a different code while HELD; while CALLING | ACK, ACK, replace + ACK, `busy` | core `sm` |
| A6 | a held code with no lease for 10 min (at 9:59 and 10:00) | dropped, `CLAIM-FAIL expired` | core `sm` |
| A7 | replayed or expired code (site 410 `claim_used` / `claim_expired`) | `used` / `expired`, nothing stored | core `answer` + live (§12) |
| A8 | a TLS failure (wrong CA, wrong host name) | `tls`, no retry | core `retry` + live |
| A9 | a non-JSON 200; an array; trailing bytes; a body over 1024 B (declared and undeclared) | `server`, no token kept | core `answer` |
| A10 | a 200 with unknown fields (top-level, nested, an object or array value) | accepted, unknown dropped | core `answer` |
| A11 | a 200 with a second `token`; a token of 42/44 chars, a bad char, `orbd.` missing; an id with a space or quote or 65 chars; `orb` not an object | `server` | core `answer` |
| A12 | 403/409 owned/409 limit/429/400/413/415/500/302/404 | the §1 words; 429 retried twice with Retry-After capped at 30 | core `answer`, `retry` |
| A13 | power lost mid-claim | the record is one blob, one commit; a truncated or corrupt blob reads as unlinked | core `rec` + glue lint |
| A14 | the token in logs, status or any LAN route | absent | glue lint |
| A15 | the first-boot reboot while a claim is held or in flight | deferred until the result line | glue lint + bench |
| A16 | the body's four keys | exactly `code, hardwareId, board, firmware`, accepted by the real site | core `body` + live |
| A17 | `CONFIG_ORB_CLAIM_ALLOW_HTTP` | default n, not in `sdkconfig.defaults` | lint |

## 12. Proof without hardware

The real site (orb-os-net `o2-setup`) against a throwaway Postgres, behind a TLS terminator with a
test CA; the host build of `orb_claim_core.c` builds each body and judges each answer, with Python's
`ssl` standing in for esp_http_client + the CA bundle (the one part the host cannot run). Codes come
from the site's own `POST /api/orbs/claims` with a seeded session.

### 12.1 As built

`drive.py` (kept with the lead's evidence, not in this repo) ran 24 checks green against
o2-setup 8efe5c6 with `ORB_DEVICE_HOST=orbs.test:8443`: a code from `POST /api/orbs/claims` claimed
(`CLAIM-OK`, the row A's, `tokenHash` = sha256 of the token the core kept, the record round-trips);
the replay `used`; an unknown code `invalid`; an expired one `expired`; B's code for A's orb
`owned` with A's token untouched and B's code unspent; a certificate from another CA and one for
another name each `tls`, the code unspent by either, then claimed; the owner's re-claim `CLAIM-OK`
with a new token and the old revoked; `http://` `bad-origin`; a closed window `not-in-setup`; the
main host 404 on `/api/orb/v1/claim` once a device host is set; and a burst the site throttled,
each `Retry-After` waited out (60 s capped to 30) and every call still ending in the site's answer.

## 13. Bench (greg, the spare orb, `/setup` on test.theorb.studio once v1.9.0 is loaded)

Each step names what only the hardware can show. The console is the page's own log; a separate
read is `tools/capf.py <secs> <log> --no-reset` (bounded; never a held-open port).

1. **Blank or erased orb, the whole way.** `/setup` → Connect → Install (full) → name it → Wi-Fi →
   claim. The console shows `CLAIM-ACK`, `PROV-ACK`, `associated: …`, `claim call: status 200 …`,
   `CLAIM-OK <id>`, then `setup done (…): rebooting into the dial`; the page says "… is yours" and
   `/me/orbs` lists it. Proves the first-boot window, the claim landing **before** the setup boot's
   reboot, TLS against the real certificate with the bundle, and the handshake fitting a setup
   boot's memory (read the `… B in … ms` figure). After the reboot the boot log says
   `site link: linked`: the record survived.
2. **Nothing leaks.** `curl -s "http://<ip>/api/v1/status?full=1" | grep -c orbd.` → `0`.
3. **The door shut.** Run `/setup` again on the configured orb with *Keep its Wi-Fi*: the page says
   the setup door is closed (`CLAIM-NAK not-in-setup`).
4. **The door opened by a hand.** Settings → SET UP OVER USB → press: the row counts down from
   `open 5:00`. Run the claim again: `CLAIM-OK` for the same orb id; the page's poll turns
   "claimed"; the words row reads `linked to test.theorb.studio`.
5. **Not by an injection.** With the page open and the door shut,
   `curl "http://<ip>/api/v1/screen?push=1"` (the bench door): the row stays
   `press to open for 5 minutes`. With it open, the same request closes it.
6. **The clock shuts it.** Open it and wait 5 minutes on the page: the row returns to
   `press to open…`, and a CLAIM is `not-in-setup`.
7. **FLASHING.** Update an orb on an older v1.9.0 build from `/setup` (the update plan): the glass
   reads `updating over usb` while the page writes, instead of a frozen face. Typing `FLASHING` on a
   console alone parks the dial, and it returns by itself after 3 minutes.
8. **Release and claim again.** Release the orb on `/me/orbs`, then claim it from `/setup` with the
   window open: `CLAIM-OK`, a new token (the old one is refused by the site).
