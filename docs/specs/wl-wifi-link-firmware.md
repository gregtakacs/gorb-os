# WL: Link to account over Wi-Fi — the firmware half

Source: owner ruling (greg, 2026-11-23): an orb onboarded without the website (Orb Manager, or the
orb's own Wi-Fi setup page) can later be added to a theorb.studio account without the USB cable,
by a device-code link (RFC 8628's shape). The contract is orb-os-net
`docs/specs/wl-wifi-link-design.md` (branch `wifi-link`); this note is the firmware's half of it.
Built on `release/v1.9.0-full` 9706b25d: O1's claim (`o1-claim-design.md`: the physical-press
rule, the claim call, the one NVS record), O3's session (`o3-delivery-firmware.md`) and O4's
takeover (`o4-takeover-design.md`).

## 0. What this half is

| In | Out (named so nobody reads it as done) |
|---|---|
| **Settings → LINK TO ACCOUNT**, armed by a physical knob press only | linking from Orb Manager or any LAN route (ruling 58; O1's rule: a person, not a program) |
| the start and poll calls, the code and QR on the glass, the bounded poll | showing a claimable orb's transfer code (O4 owner question 3) |
| the card that names the account before anything is claimed | telling the site about a refusal on the glass (site owner question 3) |
| handing the poll's setup code to O1's claim machine, so CLAIM-OK, the record, O3's session and O4's takeover are the cable's own | |
| the default site address as a build-time config | the settings-page Server row (later O1 work) |

## 1. The rule that makes it safe

The code reaches the glass only after a **physical** press (`input_router_press_physical()`, the
latch DEVELOPER, SET UP OVER USB and telemetry already use); an injected press
(`/api/v1/control/knob`, the bench door `/api/v1/screen?push=1`) never starts a link and stops one
that runs. The code is shown on the glass and nowhere else: not on the console, in
`/api/v1/status`, the orb's page or any LAN answer. The device code is never shown, logged or
served. And before the orb makes the claim call, it names the account that confirmed on its glass
— *Link this orb? To @greg on theorb.studio. Press to link it; turn to refuse.* — and only a
physical press on that card (K1's `orb_confirm_ask`, which injected input never reaches) goes on.
So a person who read the code off someone else's glass and confirmed it in their own account gets
a card the orb's owner turns away.

## 2. The site's address

The link goes to **O1's stored origin** when the orb holds a record (the server that issued its
token, §14.7), else to **`CONFIG_ORB_LINK_DEFAULT_ORIGIN`** (Kconfig string, default
`https://theorb.studio`). The literal lives in `main/Kconfig` only; no C file names a host (a lint
pins it). The value must pass O1's origin grammar (`orb_claim_origin_ok`, https only unless
`CONFIG_ORB_CLAIM_ALLOW_HTTP`); a build whose default fails it shows *no site is set in this build*
and calls nothing. A beta build sets it to `https://test.theorb.studio` in its own sdkconfig.

## 3. The state machine (`main/net/orb_link_core.c`, pure C, the clock passed in)

```
 IDLE ─press─▶ STARTING ─200─▶ SHOWING ─poll 200 {code, account}─▶ ASKING ─press─▶ CLAIMING ─▶ IDLE
  ▲               │ fail          │ pending / slow_down: wait          │ turn / 60 s        (O1's claim
  └───────────────┴───────────────┴─ expired / denied / 3 failures ────┴──── IDLE           machine)
                 a second press, leaving the page, an injected press: IDLE (cancelled)
```

- **Start**: `POST <origin>/api/orb/v1/link/start` `{hardwareId, board, firmware, name}` — the base
  MAC, `esp32s3`, the app's version stamp, `orb_net_name()` (≤ 32 bytes, JSON-escaped). One retry
  of a connect that sent nothing (O1 §4.3), one 429 retry after `Retry-After` (capped at 30 s).
- **The answer** is one JSON object (≤ 1 KiB, nothing after it, no `\u0000`): `deviceCode` 43
  base64url, `userCode` `XXXX-XXXX` of the 20 consonants, `verificationUri` `https://<host>[:port]/link`
  with the host part passing O1's grammar (≤ 68 bytes), `expiresIn` an integer 60–1800,
  `interval` an integer 1–60 (absent: 5). Each at most once; unknown keys ignored; anything else
  is *the site gave a broken answer*.
- **Polling**: `POST <origin>/api/orb/v1/link/poll` `{deviceCode, hardwareId}` every `interval`,
  floored at 5 s and capped at 60 s on the orb whatever the site says. `slow_down` and a 429 add
  5 s (a 429's `Retry-After` is waited, at most 60 s); `authorization_pending` waits; a transport
  failure or a 5xx doubles the wait once and counts — three in a row end the link (*can't reach
  <host>*). `access_denied` → *declined on the site*; `expired_token`/`invalid_grant` → *the code
  expired*. The link ends at `expiresIn` after the start, at most 15 minutes, whatever the site
  answers: at most ~180 polls, one connection each, not kept.
- **Approved**: a 200 `{"code":"<32 hex>","account":"@<handle>"|null}` (one object, each once,
  `code` O1's grammar, `account` `@[a-z][a-z0-9_-]{2,23}` or null) → ASKING: the card of §1, 60 s.
  A press → the code goes to O1's claim machine as if it had come down the cable for this origin
  (`orb_claim_core_take`: IDLE → CALLING, the code and origin checked by O1's grammar), and the
  claim call, its judgement, its record write before `CLAIM-OK`, its O3 `linked` hook and O4's
  takeover (§4) run unchanged. A turn, a long press or 60 s: the code is wiped and nothing is sent.
- Only RAM; the device code, user code and setup code are wiped when the link ends, however.

## 4. An orb another account owns (O4)

The claim answers `409 orb_owned` with `takeover:true`; O4's `may_ask` holds (a normal boot, a
record for this same origin) → O4's card, worded for this road: *Move this orb? It belongs to
another account. Press to move it to @greg; its themes, places and home are removed. Turn to keep
it.* (O3 extras B15: the content reset clears the places and the home too, on either road.) A press →
the takeover call with the record's token as the bearer (O4 §3, unchanged). No record for this
origin → `CLAIM-FAIL owned`, and the page reads *belongs to another account*. Two presses move an
owned orb over Wi-Fi: one to accept the account, one to accept the move.

## 5. The page (`main/menu/menu_view.c`, PG_LINK, the ninth of the service run)

| Row | Says | A press |
|---|---|---|
| 0 | `press for a code` / `getting a code...` / the code + QR (below) / `look at the card` / `linking...` / the last result | physical: start, or stop a running link; injected: stops a running link, never starts |
| 1 | `linked to <host>` / `not linked - links to <host>` | nothing |
| 2 | `<- back` | back |

While a code is up and the cursor is on row 0, the list gives way to the QR (ABOUT's painter,
`QR_VER_MAX` 5 for an origin of up to 63 bytes + `/link?c=XXXX-XXXX`), the title line reads the
code, and the line under the QR the address to type (`theorb.studio/link`) and the hardware id's
tail (`ee:ff`), which the site's confirm page shows too. After 2 minutes the QR gives way to the
rows (an AMOLED left on a code burns, setup_view's rule); a turn back to row 0 shows it again.
Leaving the page or the menu cancels the link (the code is no longer on the glass). Every word of
the page and both cards is in `main/net/orb_claim_words.h`.

## 6. Acceptance (`tools/host_link_test.py`, `--mutations` proves each check bites)

| # | Case | Expected |
|---|---|---|
| F1 | an injected press on row 0, idle and running | no start; a running link stops |
| F2 | the code on the console, status, a LAN route; the device code anywhere | absent (glue lint: no log/print names them; no LAN handler includes the link) |
| F3 | start answers: missing/duplicate/oversize fields, a userCode of the wrong alphabet or shape, a deviceCode of 42/44, a verificationUri with http (release), a path other than `/link`, userinfo, 69 bytes, `expiresIn` 0/59/1801/`"600"`, `interval` 0/61, trailing bytes, an array, `\u0000`, > 1 KiB | refused, nothing shown |
| F4 | poll answers: pending, slow_down, 429 with/without Retry-After, 5xx, transport ×3, denied, expired, invalid_grant, a 200 with a bad code / a second code / a bad account / an account of 26 / trailing bytes | wait / +5 s / waited ≤ 60 + 5 s / doubled, counted / ended / declined / expired / expired / broken answer |
| F5 | the interval floor and cap; the 15-minute deadline at 14:59 and 15:00 | 5 s, 60 s; ends at 15:00 |
| F6 | approved → the card: a turn, 60 s, a press | nothing sent, code wiped / same / O1's CALLING with this origin and the code |
| F7 | `orb_claim_core_take` with a bad code, a bad origin, the claim machine busy | refused, the link ends *busy*; nothing called |
| F8 | the default origin | only in Kconfig; no host literal in a C file; a default failing O1's grammar calls nothing |
| F9 | the QR text | `<verificationUri>?c=<userCode>` fits a version-5 code at ECC M for a 63-byte origin |
| F10 | the takeover card on this road | O4's ask, the link's words, the bearer only after the press (O4's lints hold) |
| F11 | the cards' words | within K1's limits (title ≤ 15, body ≤ 160, ASCII) for the longest handle and host |

Plus the end-to-end proof against the real site (orb-os-net WL §4; the lead's evidence).

## 7. As built

| Part | Where |
|---|---|
| Every decision (bodies, judgements, pace, card, glass text) | `main/net/orb_link_core.c` / `.h`, pure C |
| The hand-over to O1's machine | `orb_claim_core_take` (`main/net/orb_claim_core.c`) |
| The glue: the run on the `orbclaim` task, one `attempt()` shared with the claim, the page's readers | `main/net/orb_claim.c` (`link_run`, `orb_claim_link_*`) |
| O4's card worded for this road | `takeover()` in `orb_claim.c`, `ORB_LINK_W_TAKEOVER_BODY` |
| The page | `main/menu/menu_view.c` `PG_LINK` (`rows_link` … `leave_link`, `link_qr_on`, the service tick) |
| Words | `main/net/orb_claim_words.h` (`ORB_LINK_W_*`) |
| The default site | `main/Kconfig` `ORB_LINK_DEFAULT_ORIGIN` |
| Tests | `tools/host_link_test.py` (51 mutants killed); `host_claim_test.py` (52) and `host_menu_test.py` (147) grew the takeover body and the page |

Deviations from §3–§5, each the closest thing to the intent:

1. The poll holds the carousel and the idle app off the glass (`input_router_page_activity`, the
   phone page's hold) so the code stays up for its 10 minutes; the dim never comes meanwhile.
2. A press while a cable claim is held or in flight answers `the site is busy` (one claim machine).
3. Every ending of the core (a start or poll word) leaves it IDLE with every code wiped; the glue's
   `link_end` only records the word.

**Measured** (`xtensa-esp32s3-elf-size`, clean builds of 9706b25d and this branch, sdkconfig.defaults,
Layout E): `.flash.text` +8,984 B, `.flash.rodata` +1,824 B (≈ +10.8 KB of image); DIRAM `.data`
+16 B, `.bss` +184 B; PSRAM `.bss` +1,352 B (the link machine, its body and card buffers). The padded
`gorb-os.bin` stays 0x2A0000 = 2,752,512 B in the 0x380000 slot: **917,504 B (25 %) free**, unchanged.

**Proof without hardware** (the lead's `drive_wl.py`, not in this repo): orb-os-net `wifi-link` 0ea64e0
against a throwaway Postgres behind a TLS terminator with a test CA (`ORB_DEVICE_HOST=orbs.test:8443`),
the orb played by this branch's two cores compiled on the host with Python as the transport, the clock
and the knob — **53 checks, 0 failed**: the whole road (press, code + QR to the main site's `/link`,
confirm, poll, card, CLAIM-OK, the record, O3's session 200, the `claimed/wifi` event, the mail);
replay (`invalid_grant`, `code_used`, `claim_used`); a link's setup code refused for another hardware
id and left unspent; a code entered by an attacker reaching the glass as a card naming the attacker,
turned away with nothing claimed; deny → `declined`; expiry on both sides; `slow_down` growing the
interval; start and guessing throttles; an owned orb moved only by O4's card and its token
(`taken_over/wifi`, reset, both mails, the old token 401), and refused as `owned` without a record;
an orb already in the account re-linked with a new token; no route, another CA and another host name
(`no-internet` after one retry, `tls`); the main host 404 on the orb's door; `/link` signed out → login.

## 8. Bench (greg's spare orb, test.theorb.studio)

The beta has no device host, so the bench build sets `CONFIG_ORB_LINK_DEFAULT_ORIGIN="https://test.theorb.studio"`
in its own sdkconfig (or uses an orb that already holds a record for it). Console:
`tools/capf.py <secs> <log> --no-reset`. Each step names what only the hardware shows.

1. **The whole road on an orb set up by Orb Manager** (no record: `site link: not linked` at boot).
   Settings → LINK TO ACCOUNT reads `not linked - links to test.theorb.studio`. Press: `getting a
   code...`, then the code is the title, the QR and `test.theorb.studio/link   id <tail>` under it.
   Scan it with a phone signed in as A, check the page names the orb and the tail, press *Yes, link it*.
   Within an interval the glass shows **Link this orb?** *To @<A> on test.theorb.studio…*; press. The
   console: `link: confirmed on the site by @<A>`, `claim call: …/claim`, `CLAIM-OK <id>`, then
   `studio mode: on`. Shows: the QR scans off the round glass, the TLS handshakes from the claim task in
   the dial's memory (read the `… B in … ms` lines), the card over the menu.
2. **Nothing leaks.** `curl -s "http://<ip>/api/v1/status?full=1" | grep -c -E "orbd\.|[B-Z]{4}-[B-Z]{4}"` → 0;
   the console shows no user code.
3. **Not by an injection.** On the page, `curl "http://<ip>/api/v1/screen?push=1"`: no code; with a code up, the same request stops it.
4. **A turn refuses.** Start again, confirm on the site as B, turn the knob on the card: `link: not confirmed`, the row
   `not confirmed on the orb`, `/me/orbs` for B unchanged.
5. **The QR rests.** Leave a code up 2 minutes: the QR gives way to `code XXXX-XXXX - turn to show it`; turn back to the row: it returns.
6. **Leaving stops it.** With a code up, long-press out of the page: the code dies (the site's page stays *waiting*, then expires).
7. **Owned by another account.** With the orb A's (step 1), link it as B and press both cards (**Link this orb?**, then **Move
   this orb?** naming @B): `CLAIM-OK`, the themes removed, A mailed.
8. **No Wi-Fi.** Forget the network (or power the AP off) and press: `not on Wi-Fi: join a network first`, nothing sent.
