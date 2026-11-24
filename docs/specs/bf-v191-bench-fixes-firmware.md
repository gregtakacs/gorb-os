# BF (v1.9.1): fixes for the v1.9.0 bench findings — the firmware half

Status: **design only, for review** (2026-11-23; second round §10-§22 added 2026-11-24). Base `release/v1.9.0-full` at 70252f0c. The site
half is orb-os-net `docs/specs/bf-v191-bench-fixes-design.md` (branch `bench-fixes-spec` off
`beta`): the page flow, the words, the doors. **The shared wire contract is §1 of this file**, and
the site spec points here for it. The doors the site alone owns (the ownership lookup, the
delivery states) are in the site spec's §1, and this file points there.

Findings (greg's bench, `/setup` on a v1.8.5 orb with Wi-Fi, night log 2026-11-22):

| # | Finding | Firmware work here | Site work |
|---|---|---|---|
| BF1 | the first Wi-Fi scan after the update reboot said "no networks"; the second listed every AP | §2: the serial scan always settles with a line, and is not lost to a connect in flight | retry, and words that tell an empty scan from a lost one |
| BF2/BF6 | the cable claim needs Settings → Set up over USB and a 5-minute window | §3: the window goes. An unlinked orb is claimed at once; a linked orb asks on the glass | words, and no menu trip |
| BF3 | no way to reinstall the newest firmware | none (the site's choice) | Reinstall / Erase and reinstall |
| BF4 | an "Erase orb" on `/setup` | §4: `INFO`, so the page knows what it would erase | the erase choices |
| BF5 | the owner's setup vision | §4 `INFO`, §5 `SEED` (owner question), §6 `TELEMETRY` | the whole flow |
| BF7 | "sent", but the glass showed nothing | §7: an arriving card and progress, the name on `/work`, `worn` in the report | the states |
| BF8 | the theme arrived, and the glass went to (or stayed on) Settings | §8: the diagnosis plan and the missing log line, not a fix | read the report |
| BF9 | Send needs the editor page open to bake | none (the bake format is unchanged) | owner question (it overturns ruling 27) |

Second round: the full v1.9.0 bench (Bronze against test.theorb.studio, 2026-11-23/24,
`~/orb-bench/bench-v190/orb-bench-v190/findings.md`, logs in `logs/`). It confirms BF8's cause
(§8.4) and adds:

| # | Finding | Firmware work here | Site work |
|---|---|---|---|
| BF10 | with the seven shelf apps, every HTTPS fetch fails after ~30 min, then the card read fails | §10: the app fetcher's TLS goes back to PSRAM; a full table says so; the card's reads never meet the general heap; a soak | none |
| BF11 | every shelf theme with label rows draws without them | §11: the element reader learns the clear label; a bind check of the whole shelf | none |
| BF12 | **SECURITY:** an owner change leaves the old owner's paired devices in control | §12: every owner change clears the pairings, crash-safe | words |
| BF13 | the starter clock comes only inside a Studio Mode session | §13: the seed rides the check-in and survives a reboot | `seed` on the check-in answer |
| BF14 | a released orb links to production, not to the site it came from | §14: a kept home origin, `HOME` over the cable | `/setup` sends `HOME` |
| BF15 | the takeover page waits for a restart that never comes | §15: a refused claim in a setup boot restarts into the dial | the page carries on by itself |
| BF16 | a failed move is never told to the home site or the glass | §16: `move/done` failed is sent; a card on the glass | the outcome on `/me/orbs`; a far site behind a login proxy |
| BF17 | the ring stays grey during Studio downloads | §17 | none |
| BF18 | Flights' "set home" line is clipped and names a tab that does not exist | §18 | none |
| BF19 | Orb Manager's firmware tab never says the firmware is signed | §19 | none |
| BF20 | the site's picture of the orb is stale (holdings, Studio Mode, "Installed" for a queued send) | §20: holdings on every report | most of it (site §16) |
| BF21 | one release carries two version stamps (Orb Manager's bundle 49cd7b1, the release 70252f0) | §21: one build, stamped once | none |
| BF22 | the smaller ODDs | §22 | §17 |

---

## 1. The shared wire contract (v1.9.1)

The serial door's line rule is unchanged (O1 §1.1: ≤ 526 bytes, CR/LF, ESP-IDF log lines, tag
`orb_site` for the claim's lines and `orb_net` for the rest). **Nothing already printed changes
shape.** The v1.9.0 site matches `^ORB-PING (\S+) fw=(\S{1,40})$` (orb-os-net
`src/lib/setup/console-lines.ts:124`, anchored), and Orb Manager pins the printf string
(`tools/orb-manager/firmware_contract_test.go:307`). So new facts come on a **new verb**, never as
new fields on an old line.

### 1.1 Serial lines

| Dir | Line | New? | Meaning |
|---|---|---|---|
| page → orb | `SCAN\r\n` | changed | §2: always ends in exactly one of the three lines below, within 15 s |
| orb → page | `PROVSCAN-BEGIN <n>` … `PROVSCAN-END <n>` | as today | a finished scan. `n = 0` now means the radio really heard nothing |
| orb → page | `PROVSCAN-BUSY` | **new** | the station is joining. The orb scans by itself once the join settles (§2), so the page just keeps waiting |
| orb → page | `PROVSCAN-FAIL <word>` | **new** | `driver`, `timeout` or `aborted`. The page offers *Scan again* |
| page → orb | `INFO\r\n` | **new** | §4 |
| orb → page | `ORB-INFO v=1 wifi=<0\|1> link=<0\|1> themes=<n> apps=<n> sd=<0\|1> hw=<mac>` | **new** | one line, key order fixed, unknown keys to be skipped by readers. `hw` is the base MAC, lowercase with colons: the same id the claim call sends (O1 §2.4) |
| page → orb | `CLAIM <code> <hex-origin>\r\n` | gate changed | §3: accepted in every boot. There is no window |
| orb → page | `CLAIM-CONFIRM` | wider | today it is printed only for a site-offered takeover. Now it is printed **before the call** on any orb that holds a link record (§3) |
| orb → page | `CLAIM-NAK declined-wait` | **new** | a card was turned away less than 30 s ago (§3.3) |
| orb → page | `CLAIM-FAIL not-confirmed` | as O4 | the card was turned, long-pressed, timed out, or a card already held the glass |
| orb → page | `CLAIM-NAK not-in-setup` | **retired** | v1.9.1 never prints it. The site keeps a sentence for v1.9.0 orbs (site §3.2) |
| page → orb | `SEED <hex-origin>\r\n` | **new, owner Q1** | §5 |
| orb → page | `SEED-ACK` / `SEED-NAK <word>` | **new** | `bad-origin`, `has-clock`, `no-card` |
| page → orb | ~~`TELEMETRY <0\|1>\r\n`~~ | **removed by R1** | §6; now an unknown verb |
| orb → page | ~~`TELEMETRY-ACK <0\|1>` / `TELEMETRY-NAK not-linked`~~ | **removed by R1** | |
| page → orb | `SDWIPE\r\n` | as sdw-design | used by the site's erase (site §5) |
| page → orb | `HOME <hex-origin>\r\n` | **new, BF14** | §14: the site that installed this orb. Kept in NVS as the fallback link origin |
| orb → page | `HOME-ACK` / `HOME-NAK bad-origin` | **new** | |
| page → orb | `SEED …` | **changed, BF13** | §13: the order is kept in NVS, not RAM, so a chip reset does not lose it |

An older firmware answers each new verb with `serial cmd: unknown verb "<verb>"`
(`main/net/orb_net.c:4919` per O2 §2.2). The page reads that as "v1.9.0 or older" (site §3.1).

### 1.2 Device doors (orb ↔ `/api/orb/v1/*`)

| Door | Change |
|---|---|
| `GET /work` item | gains `"name"`: the design's display name, 1–55 bytes of UTF-8. It is optional, and the orb skips the item's other unknown keys as before (O3 §3.2) |
| `POST /report` `delivery` | gains `"worn"`: `true`, or `false` with a `"wornWhy"` word from §7.3. It is optional. The v1.9.0 site **refuses unknown keys** (orb-os-net `src/lib/orb-delivery.ts:197-203`, `onlyKeys`), so **the site ships first** (site §8) |
| `GET /seed/app`, `/seed/theme` | owner Q1: served to an **unlinked** orb as well, with no token, for the orb that the page's `SEED` named (§5) |
| `POST /checkin` answer | **BF13:** may carry `"seed"`, the same object as the session answer's. A v1.9.0 orb skips it (`orb_studio_core.c:636`) |
| `holds.apps[]` (session, check-in, report) | **BF8:** gains `"held": true` on a row the load rule holds. The v1.9.0 site refuses unknown keys (`asApp`), so **the site ships first** |
| `POST /report` `delivery.wornWhy` | **BF8:** a seventh word, `app-held` (§8.4) |
| `POST /report` `seed` | **BF20:** carries `holds` (with themes), as the delivery report does |
| session-open body | **BF20:** gains `themes` (the same rows as `holds.themes`). Site first: `parseSessionBody` allows only `firmware`, `apps`, `freeKb`, `ask` (orb-os-net `src/lib/orb-delivery.ts:167-169`) |
| `POST /move/done` | **BF16:** now actually sent on a failed move, with the new word `redirect` for a 3xx from the far site |

---

## 2. BF1 — the serial scan after a reboot

### 2.1 Current behaviour

- The serial `SCAN` sets `s_serial_scan_wanted` and posts `NET_CMD_SCAN_BOOT`
  (`main/net/orb_net.c:5102-5116`). `scan_boot_begin` **returns without a word** if the state is
  `SCAN_SCANNING` or `SCAN_BUSY` (`:5450-5456`).
- `scan_begin` gets `ESP_ERR_WIFI_STATE` while a `connect()` is in flight, and sets `SCAN_BUSY`
  (`:5432-5437`). Nothing is printed to the console. Only the phone page's `?fresh` ever clears
  BUSY (`:5569`). So **a serial SCAN on an orb that is still joining its stored network gets no
  answer, and every later serial SCAN is ignored** until something else resets the state.
- The `WIFI_EVENT_SCAN_DONE` status is never read (`:2300-2306`). A scan the driver aborted, which
  happens around a connect, drains 0 records and prints `PROVSCAN-BEGIN 0` / `PROVSCAN-END 0`
  (`:5540-5548`): "no networks", said as a fact.
- `SCAN_FAILED` from `scan_begin` (`:5439-5442`) or from `scan_collect` (`:5555`) also prints no
  `PROVSCAN-END`.
- The page waits 20 s for `scan-end`, then returns whatever it collected
  (orb-os-net `src/lib/setup/serial-session.ts:237-254`), which is `[]` after a timeout. The
  wording is the same as for a true empty scan (`src/components/setup-flow.tsx:427`).

**The likely bench cause:** right after the update's reset the orb boots with stored credentials
and starts joining. The page reaches its Wi-Fi step within seconds (`setup-flow.tsx:236-243`,
`goWifi` at `:170-180`), which is inside the join window. The scan comes back BUSY with no line, or
aborted with 0 records. On the second pass the orb was already joined. The serial log of the first
pass would tell the two apart (BUSY prints nothing; an aborted scan prints `scan done: 0 distinct
networks`). The fix covers both.

### 2.2 Design

1. **A pure decision, host-tested**: `orb_scan_core.c` (new, pure C, the clock passed in). Its
   input is the request (serial or page), the scan state, whether the station is joining, the
   SCAN_DONE status and the record count, and the time since the request. Its output is
   *start now*, *defer*, or a reply word. `orb_net.c` keeps the driver calls and asks the core.
2. **A serial SCAN while joining is deferred, not dropped.** The orb prints `PROVSCAN-BUSY`, keeps
   `s_serial_scan_wanted`, and starts the scan on the first of: `GOT_IP`, a `disassociated`, or
   8 s. The deferral is the core's.
3. **A serial SCAN re-arms from BUSY, FAILED and READY**, as the page's `?fresh` already does. It
   is still a no-op mid-scan, so eager re-pushes cannot stack scans.
4. **SCAN_DONE's status is read** (`wifi_event_sta_scan_done_t.status`, posted with the event).
   - A failed status within the first 20 s of boot is retried once, 2 s later.
   - A failed status after that prints `PROVSCAN-FAIL aborted`.
5. **Zero records in the first 20 s of a boot are retried once** before being printed. A real empty
   room still prints `PROVSCAN-END 0`, about 4 s later.
6. **Every serial SCAN ends in one line within 15 s**: END, `PROVSCAN-FAIL driver` (scan_start
   error or render failure), or `PROVSCAN-FAIL timeout` (no SCAN_DONE in `SCAN_TIMEOUT_US`).
   BUSY is not an ending; it is followed by one of those.
7. The phone page's handler (`:5562-5597`) keeps its JSON answers. Only its BUSY gets the same
   deferred start, so a phone tapping Rescan during a join gets results, not a 409.

### 2.3 Acceptance

| # | Test | Expect |
|---|---|---|
| A1.1 | `tools/host_scan_test.py`, core: request while joining | `defer`, BUSY printed once. Start on GOT_IP, on disassociated, or at 8 s, whichever comes first |
| A1.2 | core: request in BUSY, FAILED or READY | start. In SCANNING: no-op, and no second line |
| A1.3 | core: SCAN_DONE status=1 at uptime 6 s | one retry at +2 s. A second failure prints `PROVSCAN-FAIL aborted` |
| A1.4 | core: 0 records at uptime 6 s, then 7 records | END 7 only (no END 0 printed first) |
| A1.5 | core: 0 records at uptime 60 s | END 0 at once |
| A1.6 | core: no SCAN_DONE | `PROVSCAN-FAIL timeout` at 15 s, and a late SCAN_DONE frees the list without printing |
| A1.7 | hostile: 50 SCAN lines in 1 s | one scan, and at most one BUSY plus one ending |
| A1.8 | `--mutations` | each of 2–6 removed makes a test fail |
| A1.9 | bench | update a v1.9.0 orb with Wi-Fi to v1.9.1 at `/setup`, choose *Change network* at once. The list fills on the first pass, and the console shows `PROVSCAN-BUSY` then `PROVSCAN-END n>0` |

Size: S–M (about 150 lines of core plus 60 of glue). Files: `main/net/orb_scan_core.{c,h}` (new),
`main/net/orb_net.c` (scan glue, SCAN verb, SCAN_DONE post), `tools/host_scan_test.py` (new),
`main/CMakeLists.txt`.

**As built (step 2, 2026-11-24).** `main/net/orb_scan_core.{c,h}` (226 lines),
`tools/host_scan_test.py` (12 cases, 12 mutants), and the glue in `orb_net.c`. §2.2.1's split was
taken one step further than drawn: the core answers every call with what to do — `DO_START`, `WAIT`,
`LIST`, `FREE`, `PRINT` — plus the state to settle to, the seconds to arm the one-shot for, and the
line to print, so the glue (`scan_answer()`) applies answers and makes no transition of its own. Four
notes on where that landed differently from the sketch:

- §2.2.2's `joining` is `s_joining || s_boot_connect_live`. The boot's own connect of the pair in
  flash is the one BF1 measures, and nothing tracked it: the latch is set where `s_boot_join` is set,
  and cleared by both endings of the join — `on_ip()` and the `STA_DISCONNECTED` arm — which also post
  `NET_CMD_SCAN_TICK` so a deferred scan starts on the radio task rather than from an event handler.
- One one-shot (`s_scan_timer`) serves the 8 s, the 2 s and the 15 s. The core keeps all three
  deadlines and answers with the soonest, in whole seconds **rounded up** — so a 2 s retry never eats
  the settle timeout, and a deadline with 300 ms left is never armed for 0 and lost (M10).
- The 15 s of §2.2.6 belongs to a console ask; the page keeps the handler's existing 20 s, and the
  driver's refusal (`ESP_ERR_WIFI_STATE`) restarts the console's 8 s deferral under the same 15 s
  rather than ending the ask. A page-only wait is dropped on a refusal: §2.1's silent 409 is what a
  phone gets today, and its Rescan is a fresh ask.
- §2.2.7's phone fix rides `orb_scan_core_deferred()`: a BUSY with a deferred start behind it answers
  the same `{"status":"scanning"}` the SCANNING arm answers, and a BUSY with nothing behind it stays
  the 409. The handler still owns the 409-vs-scanning choice, which is why `?fresh` during a join now
  posts `NET_CMD_SCAN` and lets the core turn the arm into a deferral.

§2.2.3's rule is the one that was broken all along: `scan_boot_begin()` no longer early-returns on
BUSY (that line is what dropped every later SCAN of the bench's first pass), and the console's
one-shot flag is cleared by `orb_scan_core_wants_console()` rather than only by the mirror, so a
timeout ending releases it too. `scan_on_air()` is unchanged — a deferred scan is not on the air and
must not hold the hub's lane. The SCAN verb still posts `NET_CMD_SCAN_BOOT` and sets
`s_serial_scan_wanted` (the 2026-10-15 fix, which `tools/orb-manager/scancmd_test.go` pins).

A1.1–A1.8 pass on host: `python3 tools/host_scan_test.py --mutations` (twelve mutants — BUSY once
per ask, the 15 s armed, the empty retry, the status retry, the mid-scan no-op, the late DONE freeing
only, the deferral, the refused page not left pending, the disassociation release, rounding up, the
8 s from the first ask, and re-arming from BUSY — each of which turns the suite red). A1.9 is open
until the bench run: the shape to look for is `SCAN-ARMED`, `PROVSCAN-BUSY`, then `PROVSCAN` lines
and `PROVSCAN-END n>0` within 8 s of the first, on the first pass of *Change network* after an
over-the-air update from v1.9.0.

---

## 3. BF2/BF6 — the cable claim without a window

### 3.1 Current behaviour

- `orb_claim_serial` reads `window_open()` (`main/net/orb_claim.c:957-964`). That is true on a
  first boot, or within 5 minutes of a physical press on Settings → SET UP OVER USB
  (`orb_claim_usb_window`, `:966-972`; `ORB_CLAIM_USB_WINDOW_US`, `main/net/orb_claim.h:57`).
  `orb_claim_core_line` answers `CLAIM-NAK not-in-setup` first when it is closed
  (`main/net/orb_claim_core.c:144`).
- The menu page is `PG_USB` (`main/menu/menu_view.c:125`, row `:689`, the page `:1007-1060`, its
  table entry `:3727-3728`, the countdown repaint `:4079`).
- A takeover asks on the glass only after the site answers 409 with the offer, and never in a
  setup boot (`orb_claim_core_ask`, `orb_claim_core.c:224-230`; O4 §2–§3).

### 3.2 Design (owner's final word: unclaimed → it just happens; claimed → pop-up, press to accept)

- **The window is gone.** `orb_claim_core_line` loses its `window_open` argument, and `CLAIM` is
  parsed in every boot, setup boots included (recovery boots too: the press, not the boot kind, is
  now the guard on a linked orb).
- **An orb with no link record** (`s_linked_origin[0] == 0`) goes `HELD → CALLING` as today. No
  card. The site decides from there:
  - 200: it is claimed;
  - 409 `orb_owned`: `CLAIM-FAIL owned`. The orb has no token to prove anything, which is the case
    of an orb erased behind its owner's back, and O4's anti-theft rule (site §5.3);
  - anything else: O1's words.
- **An orb with a link record** asks **before** the call. `HELD →` (new) `CONFIRMING`, which prints
  `CLAIM-CONFIRM` and raises the card. The card's words (`main/net/orb_claim_words.h`):
  *Link this orb to a new setup? It is linked to an account. Press to let the computer on the USB
  cable link it (if that is another account, its themes are removed). Turn to keep it as it is.*
  - **A physical press** → `CALLING`, with `sm->pressed = true`. If the site then answers 409 +
    `takeover: true`, `orb_claim_core_ask` sees `pressed` and goes straight to the takeover call
    (token, O4 §3) **without a second card**. One claim, one press.
  - **A turn, a long press, 60 s, or another card holding the glass** → `CLAIM-FAIL not-confirmed`.
    The code is wiped.
  - The press is O4's: `orb_confirm_ask` (`main/app/orb_confirm.h`), physical values latched in
    `input_router`, injected input never reaching it (O4 §1).
- **In a setup boot** the menu is not up. The card is drawn by the setup screen instead, the way
  sdw-design's erase card already is (`main/setup/setup_view.c`, sdw-design §2). So a linked orb
  in a setup boot can be confirmed too, and O4's "setup boot: CLAIM-FAIL owned" rule
  (`orb_claim_core.c:226`) goes. The takeover's TLS call then runs in the setup boot, as the
  claim's already does (O1 §5).
- **Removed:** `PG_USB` and its row, `orb_claim_usb_window*`, `ORB_CLAIM_USB_WINDOW_US`,
  `orb_claim_set_first_boot`'s only use (the window), and the "finish on /setup" label. The claim's
  status words (`orb_claim_describe`) move to the existing LINK page (PG_LINK, wl-wifi-link §5) as
  one row.

### 3.3 Hostile cases (each a test in `tools/host_claim_test.py` unless marked)

| # | Case | Expect |
|---|---|---|
| H3.1 | unlinked orb, valid CLAIM, normal boot (the window was the only gate before) | `CLAIM-ACK`, the call goes, no card. **Accepted residual** (BF6 final): software on a computer the orb is plugged into can claim an *unclaimed* orb unattended. Stated in the site's words (site §3.4) |
| H3.2 | linked orb, valid CLAIM | `CLAIM-CONFIRM`, card up, **no network call** until a physical press |
| H3.3 | linked orb, injected knob press (`/api/v1/control/knob`) | the card does not answer. `not-confirmed` at 60 s (bench row B3.2) |
| H3.4 | linked orb, card turned away, then 20 CLAIM lines with fresh codes | each `CLAIM-NAK declined-wait` for 30 s from the turn-away, and no new card. After 30 s, one card again. A nagging loop cannot keep the glass |
| H3.5 | linked orb, CONFIRMING, a different code arrives | `CLAIM-NAK busy`. The same line: `CLAIM-ACK` (O1's re-push rule) |
| H3.6 | linked orb, pressed, site 409 + takeover | takeover call with Bearer token, no second card. The token is still sent only to the record's own origin (`orb_claim_core.c:227`) |
| H3.7 | linked orb, pressed, CLAIM's origin ≠ record origin | plain claim at the new origin, no token sent. On 200 the record is replaced whole (O1 §5) |
| H3.8 | unlinked orb, site 409 `orb_owned` + `takeover:true` | `CLAIM-FAIL owned`: no token, so no takeover |
| H3.9 | setup boot, linked orb (Wi-Fi forgotten) | the card is on the setup screen. Press → call after the lease. The deferred reboot waits for the result (O1 §5) |
| H3.10 | malformed lines (O1's set: oversize, three fields, upper-case hex, an origin of 64 bytes) | unchanged NAKs. `not-in-setup` is never printed (a lint greps the source) |
| H3.11 | `--mutations` | dropping the link-record check, the press flag or the declined-wait each fails a test |
| B3.1 | bench | v1.9.1 orb linked to account A, `/setup` signed in as B: card on the glass, press → moved, themes reset |
| B3.2 | bench | the same, with `curl …/control/knob` instead of a hand: nothing moves |
| B3.3 | bench | freshly flashed orb: claimed with no card and no menu trip |

Size: M (core about 80 lines, glue 60, the menu removal −120, the setup-screen card 80). Files:
`main/net/orb_claim_core.{c,h}`, `main/net/orb_claim.{c,h}`, `main/net/orb_claim_words.h`,
`main/menu/menu_view.c`, `main/setup/setup_view.c`, `tools/host_claim_test.py`,
`docs/specs/o1-claim-design.md` §2 and `o4-takeover-design.md` §1–§2 (amended with a pointer here).

---

## 4. BF4/BF5 — `INFO`: what is on this orb

The page has to offer *keep* or *wipe* before it writes anything (BF5 step 2), and to warn before
an erase drops an account link (BF4). Today it knows only `b` / `c-sta` and the stamp (PING).

- `INFO` answers one line: `ORB-INFO v=1 wifi=<0|1> link=<0|1> themes=<n> apps=<n> sd=<0|1>
  hw=<mac>`.
  - `wifi`: credentials stored.
  - `link`: a link record is held (O1 §5). It says nothing of which account or origin.
  - `themes` / `apps`: registry rows.
  - `sd`: card mounted. In a setup boot the card is never mounted (sdw-design §1.1), so the orb
    prints `sd=0` and the readers treat it as unknown.
- **No secret and no name in it.** The orb's name, SSID, origin and token stay off the line. `hw`
  is not a secret (design.md §14.2) and the claim call already sends it.
- It runs on the radio task like every verb, and reads RAM copies that the boot already loaded. It
  makes no flash read on the reader task.

| # | Test | Expect |
|---|---|---|
| A4.1 | `tools/host_net_send_test.py` (or a new `host_info_test.py`), the formatter | fixed key order; ≤ 120 bytes; `hw` lowercase with colons |
| A4.2 | lint | the formatter names neither the token, nor the SSID, nor the origin |
| A4.3 | Orb Manager `firmware_contract_test.go` | pins the `ORB-INFO v=1` printf, as it pins PING |
| A4.4 | bench | a v1.9.1 orb with Wi-Fi and a link: `wifi=1 link=1` |

Size: S. Files: `main/net/orb_net.c` (verb), `tools/orb-manager/firmware_contract_test.go`.

---

## 5. BF5 — `SEED`: a first face without the account (owner question Q1)

**Current:** a board flashed at `/setup` has no clock and no theme. It boots to the shell menu
(O1 §9; orb-os-net O2 §11 item 4). The only seed in v1.9.0 rides the **claimed** orb's first
Studio Mode session (o3-extras-firmware §1). So the owner's step 2 ("after flashing, the orb is
fully usable on its own, never needing the site") does not hold today. Without a claim, or Orb
Manager on the LAN, the orb has nothing to show.

**Why the firmware cannot carry it:** clock (1,268,411 B) and Skeleton (3,495,144 B) do not fit
the app slot's 851,968 B free (e185a25d), and the `apps` partition is 0xD0000 = 851,968 B
(`partitions.csv`).

**Design (recommended, needs Q1 because it amends ruling 52: an unlinked orb calls the site):**

- After Wi-Fi, the page asks: *Download the clock and its starter face onto the orb from
  <site>? (about 5 MB, once)* — on by default.
- If yes, the page sends `SEED <hex-origin>`. The orb keeps the origin in RAM, and on its first
  normal boot with a lease it fetches `GET <origin>/api/orb/v1/seed/app` and `/seed/theme`,
  **without a token**.
  - These are the same doors, streams, hash checks and NVS seed mark as o3-extras §1.3. The
    hashes come from the cable: the page sends them as `SEED <hex-origin> <sha-app> <sha-theme>`,
    taken from the site's seed registry. So a captured origin cannot swap the bytes.
  - It sends nothing about the orb but `firmware` in a header.
  - One try per boot, and three boots at most. Then the mark is dropped.
- `SEED-NAK has-clock` when a clock row exists, so it never overwrites the owner's own (o3-extras
  §1.2's rule). `SEED-NAK no-card` without a card.
- A setup boot holds `SEED` across its reboot only in RAM. So the page sends it **after** PROV's
  ACK and the orb keeps it through the deferred reboot exactly as a held claim (O1 §5). Nothing
  is written to flash but the seed mark.
- Alternative without a ruling change: the page tells the user to open Orb Manager once (it seeds
  over the LAN, F28), or to copy the shelf files to the SD card (`/sd/apps`, `/sd/themes`). Both
  already work. They are the fallback words either way (site §4).

| # | Test | Expect |
|---|---|---|
| A5.1 | `tools/host_studio_test.py`, seed plan with an unlinked orb | fetch with no `Authorization`; the hash must match the cable's, else drop |
| A5.2 | hostile: a seed body whose hash differs from the cable's | refused, nothing installed, `seed: hash mismatch` logged, mark kept for the next boot (3 max) |
| A5.3 | hostile: SEED with a 64-byte origin, an `http:` origin in a release build, or non-hex | `SEED-NAK bad-origin` |
| A5.4 | hostile: SEED on an orb with a clock | `SEED-NAK has-clock` |
| A5.5 | bench | a blank board: flash, Wi-Fi, seed yes, unplug, and the orb comes up on the Skeleton clock with no claim |

Size: M. Files: `main/net/orb_studio.c` (seed fetch without a token), `orb_studio_core.c`,
`main/net/orb_net.c` (verb), `tools/host_studio_test.py`.

---

## 6. BF5 — `TELEMETRY`: the opt-in from `/setup`

**Current:** the setting exists (`ST_KEY_TELEMETRY`, `main/net/orb_studio.c:46`, default 0;
`s_telemetry_on` `:81`). It is set from the orb's own settings only.

**Design:**

- `TELEMETRY <0|1>` sets it, on a linked orb only (`TELEMETRY-NAK not-linked` otherwise: there is
  nowhere to send it). It answers `TELEMETRY-ACK <v>`.
- Turning it **on** over the cable shows a 5 s toast on the glass: *Usage data: on (set over
  USB). Settings → Studio to change.* A program on the cable cannot switch it on unseen.
- The fields sent are unchanged (§14.6: only the listed ones).

| # | Test | Expect |
|---|---|---|
| A6.1 | host | an unlinked orb: NAK; a linked orb: NVS written on the radio task, ACK after the commit |
| A6.2 | hostile: `TELEMETRY 2`, `TELEMETRY`, `TELEMETRY 1 x` | `TELEMETRY-NAK bad` |
| A6.3 | bench | the toast shows, and the setting reads on in Settings |

Size: S.

---

## 7. BF7 — the glass says a design is arriving

### 7.1 Current behaviour

- `take_delivery` (`main/net/orb_studio.c:705-778`) downloads with the copy arc **quieted**
  (`orb_net_copy_quiet(true)`, `:547`). It never calls a glass function.
- The link pill (`main/app/orb_link_badge.c:31-50`) shows `STUDIO`, or `update x/n` for app
  updates only.
- The only thing on the glass is the store job's "storing x/n" overlay (`main/art/orb_theme.c:2009-2013`,
  `:2898`), which comes after the whole download.
- On the site, `fetched` is set on the first byte of `GET /delivery/<id>`
  (orb-os-net `src/lib/orb-delivery.ts:543`). The words are "Installing…"
  (`src/lib/send-bar-script.ts:59-65`).

### 7.2 Design

1. **On the poll that lists a takeable delivery** (`orb_studio.c:1103`), before the download,
   the pill reads `receiving` and a card slides up for 3 s: *Arriving: Kid's watch* (the `/work`
   item's `name`, §1.2). Without a name: *A design is arriving*.
2. **While downloading**, the pill shows `receiving 43%` from the stream's byte count against the
   item's `size`. It repaints at most every 500 ms (the badge's own cadence).
3. **Storing**: the store job's existing overlay is kept.
4. **Then wearing**: after `input I "screen -> <slug>"` the pill goes back to `STUDIO`. The report
   carries `worn` (§7.3).
5. **The name is untrusted text.**
   - It is cut to 24 glyphs on a UTF-8 boundary.
   - Control characters, bidi overrides (U+202A–202E, U+2066–2069) and zero-widths are stripped.
   - Glyphs missing from the menu font become `?`.
   - An empty result means no name.
   The sanitizer is pure, next to `ssid_sanitize`, and host-tested.
6. Several deliveries in one poll: the card says *Arriving: 3 designs*, and the pill counts `1/3`.

### 7.3 `worn` in the report (also BF8's main instrument)

- The report waits up to 10 s after the store for the switch.
  - `worn:true` once the app wearing the theme is `input_router_current()`.
  - Otherwise `worn:false` with `wornWhy`, one of: `no-app` (§8 point B), `app-refused` (D),
    `card-held` (E), `overtaken` (F), `glass-held` (C), `timeout`.
- The wait runs on the studio task. The idle timer is paused for it, as it is for a delivery.

| # | Test | Expect |
|---|---|---|
| A7.1 | `tools/host_studio_test.py` | a takeable item raises `arriving(name)` once per id; progress is monotone; a repeated poll raises no second card |
| A7.2 | sanitizer | `"‮evil"` → `evil`; 80 bytes → 24 glyphs, no split rune; `"\x07\x1b[31m"` → empty → no name |
| A7.3 | hostile: `name` is a number, an object, 4 KiB, or present twice | the item is kept and the name dropped (O3's one-object, once-each rule) |
| A7.4 | `worn` | each `wornWhy` has its own forced path in the host fake of the router |
| A7.5 | bench | send from the site: the card shows within one poll (≤ 15 s); the pill counts up; the face changes; the site reads *Showing on Kitchen orb* |

Size: M. Files: `main/net/orb_studio.c`, `orb_studio_core.{c,h}`, `main/app/orb_link_badge.c`,
`main/net/orb_net.c` (sanitizer), `tools/host_studio_test.py`.

---

## 8. BF8 — the theme arrived, and the glass was on Settings: diagnosis plan (no fix)

### 8.1 What the code says first

- **Studio Mode is turned on from Settings → STUDIO MODE** (`main/menu/menu_view.c:1096-1097`;
  "check for updates now" at `:1104`). So during a send the glass is usually **already on
  Settings**.
- A delivery never parks the glass and never moves it to the menu. The only call that leaves
  Settings for the theme's app is `orb_theme_service` (`main/art/orb_theme.c:4102-4111`). It
  calls `input_router_request(app)` only if `app && app->installed && app->kind ==
  ORB_APP_KIND_APP`.
- So "went to Settings" may be "never left Settings".
- The report goes **before** that switch (`delivered()`, `main/net/orb_studio.c:688`; the switch
  is asynchronous). So the site's "installed" says nothing about the glass.

### 8.2 The points where the glass ends on or stays on the menu

| Pt | Where | Condition | Console line to grep | In the report? |
|---|---|---|---|---|
| A | `orb_studio.c:696`, `orb_theme.c:3640` | a delivery or store failure, e.g. "no installed app wears that theme" (`:1367`, clock missing), any "… re-bake it" (`orb_clock3.c:419/563`, `orb_bundle.c:197/255`) | `orb_studio W delivery <id> failed:`, `orb_theme W install:` | yes, `ok:false` |
| A′ | `orb_studio.c:728/735/743` | 404, card busy, broken stream | `delivery <id>: …; at the next poll` (404 silent) | no |
| B | `orb_theme.c:4103-4110` | stored, but the slug does not resolve or the row is not an installed APP | **none**: the gap §8.4 closes | no |
| C | `input_router.c:318` | a store holds the glass | `input W switch to <slug> refused: a theme store holds the glass` | no |
| D | `input_router.c:356-361`, `orb_app.c:962` | activation refused: a failed app, a missing iface or ABI, lazy init — **the old or owed-restart clock after v1.8.5 → v1.9.0** | `input E switch to <slug> refused (…) — staying on menu`, `app E <slug>: lazy init refused`, `appinstall W live landing …` (`orb_app_install.c:1570`) | no |
| E | `input_router.c:691-722` | the request came under a question card (confirm, pairing, reset) | `input I a screen request made under a question card is dropped…` | no |
| F | `input_router.c:995-1002` | a later request overwrote the single slot (park/unpark `orb_theme.c:1936/1954`, `orb_net.c:3865/6752`, `orb_app_install.c:1577/2255`) | `input I screen -> clock` then `screen -> menu` (the F21 pair) | no |
| G | `main/display/orb_strip.c:1043-1045` | the carousel picked Settings | `opened settings`, `input I settings from the carousel` | no |
| H | `input_router.c:884-895` | a reboot (seed or update `orb_studio.c:1010/867`, a torn store `orb_theme.c:2909`) with no app that activates | no `boot: the carousel's first app` line, only `screen -> menu` | no |

Line numbers were read from `bench-fixes-spec` at 70252f0c.

### 8.3 The plan

1. **Ask the owner where the glass was when he pressed Send.** If it was on Settings → STUDIO
   MODE, the question is "why no switch" (B, D, E), not "why a switch to Settings".
2. **From the console capture**, find the lines between `GET /work` listing the delivery and the
   end. Then:
   - `delivery <id> installed` **and** `stored "<name>" … for <slug>` with no later
     `screen -> <slug>` → B or E. With `refused (…)` → D.
   - `screen -> clock` then `screen -> menu` → F (what logged just before names the requester).
   - `delivery … failed` → A, and the sentence says which.
   - `boot:` lines → H.
3. **From the site**: the `orbDelivery` row's state and sentence for that send (site §7). From
   the orb over the LAN: `GET /api/v1/status` (`apps[]`: is there a `clock` row, `installed`,
   which version, `failed`), and the theme list (which theme is chosen for `clock`).
4. **Prime suspect: D.** The orb went v1.8.5 → v1.9.0 by the cable *update*, which keeps
   `storage` and the `apps` partition (O2 §1 step 3). So it still ran the v1.8.5-era clock, or a
   clock owed a restart (`orb_app_install_owed`). A theme baked by the v1.9.0 editor and stored
   fine (format 3 parses) can still fail the older clock's activation. Check the status `apps[]`
   clock version against `v1.9.0+6eda042` (e185a25d's clock).
5. **Reproduce** on the spare orb with the same design:
   - send again from the site (a fresh bake; the old one is purged 10 minutes after its report,
     orb-os-net `src/lib/orb-delivery.ts` sweep), once from Settings and once from the dial;
   - then push the same `.orbtheme` over the LAN store door (Orb Manager). If the LAN path wears
     it and the Studio path does not, the difference is in `take_delivery`.
6. **Instrument before the fix round** (small, safe, lands in v1.9.1 regardless):
   - a log line at point B: `orb_theme W stored for <slug> but no installed app to show it (row:
     <missing|not-installed|not-app>)`;
   - `worn` in the report (§7.3).

| # | Test | Expect |
|---|---|---|
| A8.1 | host (`tools/host_theme_*` fake of `orb_theme_service`) | each of the three B reasons prints its line |
| A8.2 | bench | the rerun's capture names one of A–H |

Size: S for the instrumentation. The fix is sized once the logs name the point.

### 8.4 Confirmed on the v1.9.0 bench: point D, a held clock (the fix)

**Evidence.** `logs/20261123-222238.log:89-131`: `W appinstall: app slot 0 ("clock"): held — needs
developer mode`, then `boot: the carousel's first app, weather`. `:253-278`: the Kids Watch
delivery is fetched, `stored … for clock: chosen`, `E input: switch to clock refused
(ESP_ERR_INVALID_STATE) — staying on menu`, then `delivery <id> installed`. Screenshot
`me-orbs-2230-bf8.png` (the site says *installed*). The held file is
`evidence/bronze-card-clock.orbapp` (unsigned, dated Nov 22). After a card wipe and an erase, the
seeded signed clock installs and the same send lands (`logs/20261123-223742.log`, 22:43:56 and
22:47:39). So BF8 is point D. The orb carried the pre-signing clock from its v1.8.5 life, because
the cable update keeps the `apps` partition and the card (O2 §1 step 3).

**Cause, in three parts (V = read in code):**

1. **Nothing replaces a held shelf app.** The boot resolver marks the row `ORB_APP_SIG_HELD` and
   `failed` (`main/app/orb_app_install.c:1864-1885`). The rule is `orb_seal_load_rule`
   (`main/app/orb_app_seal.c:69-87`). Then every path that could bring the signed copy stands
   down because "a clock is there":
   - the site's seed: `has_clock = orb_app_card_has("clock")` (`main/net/orb_studio.c:957`), and
     `orb_studio_core_seed_plan` skips when it is set and the seed mark is not 1
     (`orb_studio_core.c:677-678`, "the owner's own clock: never touched");
   - Orb Manager's seed: `shelfHoldsOwnersContent` stands down for a shelf that verifies
     (`tools/orb-manager/installflow.go:600-625`). A held row is not checked for (V, read; that a
     held row passes `verifySeedRun` is inferred).
2. **The report says `installed`.** The delivery is reported from `delivered()` before the switch
   (§8.1). The switch refusal is not in the report (§8.2 D).
3. **The glass says nothing.** The refusal logs and stays on the menu (`input_router.c:356-361`).
   The held row's sentence goes only to the LAN page (`orb_svc_note_refused`, `orb_app_install.c:1881`).

**Fix:**

- **A held app is not the owner's app.** A row that is `HELD` for `needs developer mode`, `no
  recorded signature check` or `seal does not match` counts as *absent* for every seed and shelf
  rule. In `run_seed`, `has_clock` becomes "a clock row that is not held". Orb Manager's
  `shelfHoldsOwnersContent` skips held rows; it reads `sig: "held"` from the status `apps[]`
  (`main/net/orb_net.c:8819-8823`).
- **Replace, keep the old file.** Installing the signed copy over a held row first renames the
  card's container to `/sd/apps/<slug>.orbapp.held`. The scanner lists only `*.orbapp` ("named the
  extension"), so the kept file never loads. Only one `.held` is kept per slug, and the newest
  replaces it. A developer who wants their unsigned build back turns on Developer Mode and
  installs it again. Owner question Q8.
- **On the cable update path.** The first boot after an update that finds a held app with a shelf
  slug (`clock`, `flights`, `gallery`, `color_picker`, `pomodoro`, `radar`, `weather`) sets the
  NVS seed mark for it. So on a linked orb the next check-in (§13) brings the signed clock. On an
  unlinked orb, the glass card below says where to get it.
- **Say so on the glass.** Once per boot, after the dial is up, a notice card: *Clock can't start:
  it isn't signed. Turn on Developer Mode to run it, or install the signed Clock from Orb Manager
  or the site.* It names the first held app, and adds "+N more" when there are others. Words go
  in `main/net/words.en.json`. A refused switch to a held app (point D with a held row) raises the
  same card instead of staying silent on the menu.
- **The site hears the truth.**
  - The report waits for the switch (§7.3). When the app that wears the theme is held, it reports
    `worn:false, wornWhy:"app-held"`, a seventh word.
  - The session, check-in and report `holds.apps[]` rows gain `"held": true`. So `/me/orbs`
    says *Clock (not signed: it can't run)*, and the send panel's "the orb will refuse it" warning
    is right when it fires (site §10).

| # | Test | Expect |
|---|---|---|
| A8.3 | `tools/host_studio_test.py`, seed plan | `has_clock` with a held row → `SEED_BOTH`. With a signed row and mark 0 → `SKIP`, as today |
| A8.4 | host fake of the install path | a held `clock.orbapp` is renamed `.held` before the signed write. A second replace keeps only the newest `.held`. A non-held row is never renamed |
| A8.5 | hostile: a card that carries `clock.orbapp.held` plus a forged `clock.orbapp` with a bad seal | the forged one is held too, and nothing ever loads the `.held` |
| A8.6 | hostile: Developer Mode on, an unsigned clock that runs | not held, not replaced: the owner's dev build stands |
| A8.7 | `worn` | a delivery for a held clock reports `worn:false, wornWhy:"app-held"`, and the site shows its sentence |
| A8.8 | bench | copy `evidence/bronze-card-clock.orbapp` onto a clean orb's card and reboot: the card appears; a site or Orb Manager seed replaces the file and the clock runs; `/me/orbs` reads right before and after |

Size: M. Files: `main/app/orb_app_install.c`, `main/net/orb_studio.c`, `orb_studio_core.c`,
`main/input/input_router.c`, `main/net/words.en.json`, `tools/orb-manager/installflow.go`,
`tools/host_studio_test.py`, `tools/orb-manager/installflow_test.go`. Build order: step 11
(§9), after site step 8.

---

## 9. Step order (firmware)

Each step is its own branch off `release/v1.9.0-full`, merged into `release/v1.9.1`.

1. **INFO** (§4), S. It is needed by the site's flow (site step 3).
2. **Scan** (§2), S–M.
3. **Claim gate** (§3), M. Needs site step 2's words live first, or the beta shows the old
   sentences for a new orb (harmless, but confusing).
4. **BF8 instrumentation and `worn`** (§8.3 step 6, §7.3), S. Needs site step 1 (the report
   accepts `worn`) deployed **first**: a v1.9.0 site refuses the report whole.
5. **Arriving** (§7), M. Needs site step 1 (`name` on `/work`); without it the orb shows the
   nameless card.
6. **TELEMETRY** (§6), S.
7. **SEED** (§5), M. Q1 said yes. It goes together with step 12 (§13), which changes where the order is kept.

The second round (§10-§22), in this order. The product-breaking and security steps come first:

8. **BF12 pairings on an owner change** (§12), M, `hard`. Needs site step 9 (`sameOwner` on
   the claim answers) first. Without it, every claim clears the pairings, which is safe and
   costs one press.
9. **BF10 TLS placement and the card's reads** (§10), M, `hard` (`idf.py build` plus the bench soak A10.5).
10. **BF11 the clear label in the element reader, and the shelf bind check** (§11), S.
11. **BF8 held apps** (§8.4), M. Needs site step 8 (`held`, `app-held`) deployed first.
12. **BF13 the seed on the check-in** (§13), M. Needs site step 10. Goes with step 7.
13. **BF14 home origin and `HOME`** (§14), S–M, with site step 11.
14. **BF16 the failed move** (§16), S. Its `redirect` word passes the v1.9.0 site's word rule, so no site step is needed first.
15. **BF15 restart after a refused claim in a setup boot** (§15), S, with site step 12.
16. **BF17 ring, BF18 Flights line, BF20 holdings, BF22 ODDs** (§17, §18, §20, §22), S each. §20 needs site step 13 first.
17. **BF19 Orb Manager's signed line** (§19), S–M.
18. **BF21 one build per release** (§21), S, last before the v1.9.1 tag. It changes the release workflow.

Every `tools/host_*_test.py` (each with `--mutations`), `go test ./...` in `tools/orb-manager` and an `idf.py build` run at steps 3, 5 and the last
one; the others run their own host tests plus the contract test.

---

# Second round: the full v1.9.0 bench

Evidence paths are relative to `~/orb-bench/bench-v190/orb-bench-v190/`. Code lines were read at
`bench-fixes-spec` (b7fc4437, which differs from 70252f0c only in this file). "V" marks a cause
read in the code. "I" marks an inference, which comes with the step that confirms it.

## 10. BF10 — HTTPS and then the card fail with the full shelf

**Evidence.**
- `logs/20261123-234353.log:3736,3743` (00:00:46): `mbedtls_ssl_setup returned -0x7F00`
  (MBEDTLS_ERR_SSL_ALLOC_FAILED). It was the first app fetch of that boot. Every flights GET after
  it fails (`ESP_ERR_HTTP_CONNECT` at :4399, :5012, :6449, :7498, :8474) while the laptop reaches
  both services in 0.2 s.
- `:8436` (00:13:54): `heapmin: internal free 1871 min 164 largest 1280`. Then `:8458-8461`
  (00:13:56): `sdmmc_cmd: allocate_dma_buf: not enough mem` → `orb_sd: mkdir /sd/themes: I/O
  error — theme uploads will fail`.
- After the reboot, `logs/20261124-001416.log`: every flights GET answers 200 (:335, :1246, …,
  :6471), **with an internal largest block of 11776**, smaller than the 17408 under which it
  failed.

Internal heap over time (heapmin, `main/util/orb_panic.c:174`, once a minute):

| When | Internal free / min / largest | PSRAM free (KB) | Event |
|---|---|---|---|
| 23:44 | 39875 / 33288 / 28672 | 6605 | boot, clock only |
| 23:45 | 39003 / 27668 / 25600 | 3525 | Studio Mode, **site move** (the claim task starts) |
| 23:50:54 | 33947 / 17328 / 17408 | 3261 | flights installed |
| 23:56:54 | 31147 / 17132 / 17408 | 1813 | all seven installed |
| 00:00:54 | 29951 / 16016 / 17408 | 1752 | first TLS failure at 00:00:46 |
| 00:09:54 | 31959 / 164 / 17408 | 1455 | a connect timeout with internal TLS |
| 00:13:54 | 1871 / 164 / 1280 | 1454 | an internal handshake in flight; the card fails 2 s later |
| 00:16 (after the reboot) | 33347 / 21108 / 11776 | 1580 | every fetch works |

**Cause (V, except where marked):** it is placement first and fragmentation second.

- mbedTLS uses the custom allocator (`CONFIG_MBEDTLS_CUSTOM_MEM_ALLOC=y`, `sdkconfig.defaults:338-349`).
  It gives PSRAM only to tasks that called `orb_tls_mem_psram_for_me()`
  (`main/net/orb_tls_mem.c:102-109`, `:122-139`). Everything else lands in internal RAM.
- That table holds **two** tasks (`ORB_TLS_PSRAM_TASKS 2`, `orb_tls_mem.c:36`). Three tasks ask:
  - studio (`main/net/orb_studio.c:1243`), at boot;
  - claim (`main/net/orb_claim.c:919`), started by the site move at 23:45:23 (`234353.log:229`);
  - appnet (`main/app/orb_app_net.c:299`), started on the first app fetch, so it comes third.
- The third caller is dropped **silently**. Compare the scope table, which warns (`:83-86`).
  appnet's 16 KB IN and 4 KB OUT record buffers and its handshake then go to internal RAM, and
  ssl_setup fails.
- After the reboot no move ran, so the claim task never took a slot. appnet got one, and every
  fetch worked even with a smaller largest block. **This pair is the proof of placement.** The
  confirming log line is in the fix.
- Slots are never given back. A task that ends keeps its slot, and a new task can reuse its
  handle (I: whether `orbclaim` ever ends was not traced; it is static, `orb_claim.c:947`).
- The card's DMA arena is 3072 B, and it serves only asks of 1024 B or less from the card-lock
  holder (`main/sd/orb_sd_dma.c:61-63, 74-91, 140-146`). Any other ask falls through to the
  general heap. At 00:13:56 that heap had a 1280 B largest block, during an internal handshake.
  I: the `mkdir` came from a task that did not hold the card lock, or the arena was busy. The
  fix's log line names which.
- Fragmentation, secondary (I): free stays ~30 KB while the largest block is stuck at 17408 (or
  11776). Long-lived internal pieces are created at runtime, between per-fetch churn: task TCBs
  (appnet `orb_app_net.c:327`, blob `orb_app_blob.c:551`), esp_http_client rx/tx buffers
  (`main/net/orb_https.c:84-92`), the install chunk (`orb_app_install.c:262`), lwIP, Wi-Fi and
  httpd sockets. wasm3 itself is all PSRAM (`components/wasm3/source/m3_core.c:159-177`), so the
  apps' own memory is not the cause, and an app memory budget would not help.

**Fix:**

1. **A per-task mark, not a table.** `orb_tls_mem_psram_for_me()` sets a FreeRTOS thread-local
   storage pointer on the calling task (`vTaskSetThreadLocalStoragePointer`, one index reserved
   in `orb_tls_mem.h`). `tls_calloc` reads it. There is no limit and nothing to give back, and the
   mark dies with the task. Fallback, if a TLS index cannot be spared: the table goes to 6, a
   freed slot is cleared from the task's exit path, and a full table logs `W tls_mem: task "%s"
   gets no PSRAM slot (table full)` once.
2. **Say when an opted-in task's TLS lands internal.** If PSRAM refuses (it is never expected to,
   with 1.4 MB free), log once per minute `W tls_mem: PSRAM refused <n> B for "<task>"; internal
   instead`.
3. **Every outbound TLS task opts in.** studio, claim, appnet and the OTA/check-in path are all
   listed in `orb_tls_mem.h`'s comment. A host test fails when a new `esp_http_client_init` or
   `orb_https_new` caller's task does not opt in (grep-based, like `check_closed_paths.py`).
4. **The card never meets the general heap.** The arena serves any card ask up to 4096 B from
   any task, under the arena's own mutex, not only the lock holder's. It is sized at boot to
   4608 B internal DMA (+1536 B against today). An ask the arena cannot serve logs
   `W sd_dma: <n> B from "<task>" fell through (arena busy|too big)`.
5. **Pre-create the long-lived pieces at boot.** The appnet task and its TCB start at boot
   (`orb_app_net.c:333`), before the first app runs, so they sit low in the heap and not between
   fetches. The same goes for the blob task's TCB.
6. **A largest-block watch.** orb_panic's minute timer (`orb_panic.c:191-212`) already tracks
   `s_hlargest`. When the internal largest block stays under 8 KB for 3 minutes, it logs `W
   heapmin: internal largest <n> B for 3 min (owner of the last big alloc: <task>)` and puts
   `heap_low:true` on `/api/v1/status`. It does not reboot.

| # | Test | Expect |
|---|---|---|
| A10.1 | new `tools/host_tls_mem_test.py` (host-gcc `orb_tls_mem.c` with a fake FreeRTOS TLS pointer and `heap_caps`) | five tasks opt in: all five get PSRAM. A task that never opted in gets internal. A dead task's handle reused by a new task does not inherit PSRAM |
| A10.2 | same, PSRAM refusal | the internal fallback logs once per minute, not per call |
| A10.3 | `tools/host_sd_test.py` (extend) | a 1024 B and a 4096 B ask from a task without the card lock are served from the arena. A 4097 B ask falls through and logs |
| A10.4 | opt-in guard | a fixture caller of `orb_https_new` in a task without the opt-in fails the check |
| A10.5 | bench soak, `tools/bench/heap_soak.py` with a new `--apps-fetch` mode | seven shelf apps, home set, Orb Manager paired, plus one site move at minute 5 (the bench's trigger). Run 2 h and read `status tls.internal_live` every 60 s. Pass: no `-0x7F00`, no `allocate_dma_buf`, `internal_live == 0` between fetches, and every flights/weather fetch 200 |
| A10.6 | bench, the pair | the bench's own order (move first, then install the apps): fetches work. On 70252f0 the same order fails, which confirms the cause |

Size: M. Files: `main/net/orb_tls_mem.{c,h}`, `main/app/orb_app_net.c`, `main/sd/orb_sd_dma.c`,
`main/util/orb_panic.c`, `main/net/orb_net.c` (status key), `tools/host_tls_mem_test.py` (new),
`tools/host_sd_test.py`, `tools/bench/heap_soak.py`, `tools/host_heap_soak_test.py`. Order: step 9.

**As built (step 9, 2026-11-24).** The mark is a thread-local pointer, not a table:
`ORB_TLS_PSRAM_TLS_INDEX` is 1 in `orb_tls_mem.h` (index 0 is IDF's own — the head of
`tcb.h`), and two guards keep the collision impossible rather than unlikely: an `#error` in
`orb_tls_mem.c` when `configNUM_THREAD_LOCAL_STORAGE_POINTERS` is under 2, and the A10.6 case
of the new suite, which compiles the shipped file with that count at 1 and demands the refusal.
`sdkconfig.defaults` raises the FreeRTOS count to 2. `ORB_TLS_PSRAM_TASKS` and its slot table
are gone entirely, so fix 1's fallback was not needed and the `table full` sentence ships
nowhere: there is nothing to give back and the mark dies with the task. A PSRAM refusal for an
opted-in task logs fix 2's sentence once a minute — `W tls_mem: PSRAM refused <n> B for
"<task>"; internal instead`, named with `orb_task_rename()` like the heapmin line — and the
suite drives it by stubbing the allocator to NULL. The opt-in guard (A10.4) lives in
`tools/host_tls_mem_test.py` as `check_tls_optin()`, because the spec names no new
`check_*.py`: it scans `main/**/*.c` for callers of `orb_https_new` or `esp_http_client_init`
whose own file never calls `orb_tls_mem_psram_for_me()`, exempting only `orb_tls_mem.c` itself;
`orb_https.c` is shared plumbing, not a task, and is not exempt. A fixture caller in a
non-opting fixture file names red, and stripping the call from the shipped `orb_app_net.c`
names red too. Fix 4's arena is 4608 B, serves any task's ask up to 4096 B under its own
mutex, and an ask it will not serve is logged per ask as `W sd_dma: <n> B from "<task>" fell
through (arena busy|too big)` — too-big asks count in `dma_falls` as well, on the reasoning
that the card's own buffers top out at 4096 and a larger ask is the same fall-through to see.
Fix 5 pre-creates the appnet task and the blob task's TCB at boot. Fix 6's sentence is
`W heapmin: internal largest <n> B for 3 min (owner of the last big alloc: <task>)` — the
owner read from a new `orb_bigalloc_low_task()` accessor, `unknown` when bigalloc never
marked one — and `heap_low:true` rides inside the full status's `internal{}` object, true
only while the watch is fired; the full frame grew 6364 B → 6418 B and `host_dev_mode_test`'s
lint bound was raised with the comment that says why. On the bench side, `heap_soak.py`
answers `--apps-fetch`: at every reading it re-dials every GET the installed apps are
configured with — the URLs discovered once from GET /api/v1/apps plus each app's settings
route, so the bench fetches what the orb itself would — and records the internal `tls_live`
read back after them in a `tls_internal_live` tsv column and summary line, the only column
the mode adds; without the flag the heap.tsv contract is byte for byte what it was.
`host_heap_soak_test.py` proves the mode against a two-app feed stub (one feed answering 200,
one 500): 36/36. A10.5's 2 h soak and A10.6's pair were not run here: no orb and no IDF in
this sandbox.

## 11. BF11 — shelf themes draw without their labels

**Evidence.** `logs/20261123-234353.log:389-399` (flights: `layer table: 29 rows, 0 hidden, 9
refused`, `aux slot 20..23 is 240x23 in the table and 0x0 in the bank`, `render path: l4=no
src=lvgl`). It has 85 such lines across flights (9), radar (9), weather (9) and pomodoro (4).
Skeleton, Kids Watch and Swiss RAILWAY bind with `refused=0`.

**The owner's suspicion does not hold (V).** The shelf themes are not stale. They were re-baked in
the *new* format, and the firmware's generic reader was never taught that format's exception.

- b0abeb4b (2026-11-22 09:15, "a glyph label with a clear panel ships no panel") made the bakers
  emit an **empty frame (0x0, 0 B)** for a label whose panel draws nothing (`B.label` in
  `tools/orb-manager/web/runtime/baker@1/orbtheme-baker.js`). It taught `main/art/orb_clock3.c`
  (~1060, `CLK_FLAG_LABEL_CLEAR` at :1270-1271) and `orb_label.c:168`. **It did not touch
  `main/art/orb_elems.c`.**
- cb6bedb7 (2026-11-22 10:28) moved weather, flights, radar and pomodoro to `B.label` and re-baked
  them, saying "no firmware reader changes". d7546542 and 1bd967f9 re-baked and re-vendored them
  after that. So the themes carry clear labels.
- The stage's layer build calls `orb_elems_at` (`main/stage/orb_stage.c:2072-2082`). Its
  `seat()` refuses any row whose table extent differs from the bank's
  (`main/art/orb_elems.c:143-149`). A clear label is 240x23 against 0x0, so it is refused. The
  clear-label branch right below it (`orb_stage.c:2110-2119`) is never reached. Any refusal
  vetoes L4 (`main/gfx/orb_sched.c:285-288`).
- The site's bakes refuse nothing because their labels draw panels (I: not checked byte by byte).
- **Why `rebake_shelf.py --check` passed:** it checks versions and hashes, not binding. It
  rebakes only clock and flights (`DEFAULTS`, `tools/rebake_shelf.py:47`). `--check`
  (`:139-152`) compares `appVersion` with `version.txt` (`:66-74`) and the vendored rows' sha256,
  slug and version (`tools/vendored_apps.py:411-474`). It never parses a theme with the
  firmware's C. The only bind-like shelf check, `shelf_label_battery`
  (`tools/host_clock3_test.py:1362-1380`), runs `orb_clock3.c`, which was taught the exception.

**Fix:**

- `seat()` gets orb_clock3.c's exception: on a `CLS_AUX` text row, a bank frame with `w == h ==
  0` and size 0 is accepted as a clear label (the panel draws nothing, the glyphs draw). Every
  other mismatch stays torn. One rule, written once in `orb_elems.c` and called by both readers,
  so they cannot drift again.
- Not a rollback of the themes: shipping drawn panels again would only hide the reader gap.

**The check that would have caught it:**

- `tools/host_orbelems_test.py` (which host-gccs the shipped `orb_elems.c`, driver :161-240)
  gains a **shelf battery**. For every `.orbtheme` in `tools/orb-manager/themes/`, every element
  row through `orb_elems_at` must be OK. A second pass replays `orb_stage.c`'s pick loop and
  asserts `refused == 0` for each theme.
- `rebake_shelf.py --check` runs that battery, so the release's own gate (RELEASING.md step 1)
  binds the shelf, not only its versions.
- The same battery runs on a fixture of today's site bake (one theme per baker feature), so a
  baker feature that the firmware cannot read fails at the gorb-os gate.

| # | Test | Expect |
|---|---|---|
| A11.1 | `host_orbelems_test.py` shelf battery on 70252f0's themes, with today's `orb_elems.c` | fails, naming flights, radar, weather and pomodoro (this proves the check) |
| A11.2 | same, with the fix | every shelf theme passes, `refused == 0` |
| A11.3 | hostile: an AUX **image** row (not text) with a 0x0 frame; a text row with a 0x0 frame but size 12; a non-AUX row with 0x0 | all still torn |
| A11.4 | bench | flights, radar, weather and pomodoro from the shelf: `refused=0`, `l4=yes`, and the labels show (greg) |

Size: S (the fix) + S (the battery). Files: `main/art/orb_elems.c`, `main/stage/orb_stage.c`
(calls the shared rule), `tools/host_orbelems_test.py`, `tools/rebake_shelf.py`, `RELEASING.md`
(one line). Order: step 10.

**As built (step 10, 2026-11-24).** The rule is one `static inline bool orb_elems_clear_label()`
in `main/art/orb_elems.h` plus the `ORB_ELEMS_CLEAR_LABEL()` macro that takes the four bank words
and returns it — not a `main/art/orb_elems.c` static as §11.2 drew it, so two files join the list
above: the header carries the rule, and `main/art/orb_clock3.c` now calls it instead of spelling
the exception a second time. Three translation units ask
the question (`seat()`, the stage's pick arm, clock3's walk), the header already carries its
neighbours (`orb_stage_clk_slot_kind`, `orb_clock3_parse_meta`), and a suite that links `orb_clock3.c`
alone would otherwise need the reader object in as well. Two consequences of where the rule lives,
both checked: it needs the class, so `ORB_ELEMS_CLS_AUX 8u` and `ORB_ELEMS_AUX_TEXT 2u` are now in the
header, mirrored against the bundle table's own `aux_class` field word, `clk_types.h`'s `AUX_*`, and the
editor's `theme_schema.py` — and mutants that break either id go red, so the day the vocabulary moves the
rule will not read a class as another class in silence. `orb_elems_clear_label_elem()` takes a resolved
record for callers that already hold one.

A clear label answers `ORB_ELEMS_OK` with the row's own extent, a 0x0 plane and `size 0` (so `masked
= 1`), and leaves `e->plane_*` and `e->size` at 0: the stage draws those rows through the shared font.
The exemption is from the extent comparison and nothing else — a label row whose bank row claims bytes
still fails the reader's size guard first, because a 0x0 plane is `masked` only at 0 B. §11.3's hostile
vectors say so: the label's own bank row claiming 12 B, an AUX row of a kind that is not text at a 0x0
frame, and a plate row at a 0x0 frame all stay torn, each one naming its own defect. And every clear
label the shelf actually ships is class 8 shape 2 — the rule's kind half is not dead code, and the
battery prints the two counts per theme so the two halves cannot be confused.

The battery is 629 checks (649 with `--mutations --pre-fix`): the five `.orbtheme` files the shelf ships,
a four-row fixture (slug `auxtest`, ABI 6 — the 0x0 pairing has existed only since v6, which is the
version every theme here is baked at), and four hostile vectors. The fourth is the bench's own
`clock:0` — the label row with its class word forged to TEXT, a font row claiming 240x23 at a 0x0 frame,
torn like the boot log said.
`--pre-fix` builds the reader with the exception removed and *asserts* A11.1 rather than describing it:
the four themed sections the bench refused — flights, radar, weather, pomodoro, by name, the fifth being
Skeleton — fail the battery with the refusal counts that log wrote, 9, 9, 9 and 4, and Skeleton's zero
refusals hold unchanged. Restating that tally wrongly makes the suite red, so the assertion is not a
caption.
With the fix every one of them answers `refused=0 bad=0`: flights binds 38 rows of which 9 are clear
labels, radar 15/9, weather 51/9, pomodoro 7/4, skeleton 7/0 — and the pre-fix run refuses exactly those
nine, nine, nine and four, which is the bench's own tally. The count is read off what the reader
answered, not off the row's kind: flights and radar each carry eleven AUX text rows, and the two in each
that are not clear labels — flights' slots 24 and 38, radar's 11 and 18 — are panels the baker did ship,
99036 B and 66300 B, 43200 B and 82080 B, and they answer their own extent either way. `tools/rebake_shelf.py --check` now runs
that suite with both flags — so the release gate carries the mutant battery and the pre-fix
assertion, not just the walk — and refuses with the first line it failed on; a tree with no
`main/art` — the tools-only copy `tools/host_vendored_shelf_test.py` builds — skips the battery and says
so in the summary instead of claiming labels bind. Thirteen mutants, all caught, including the dropped
exception and both vocabulary ids. A11.4 stays the bench's.

## 12. BF12 — SECURITY: an owner change leaves the old owner's devices in control

**Evidence.** findings 4.1. After the claimable claim at 23:31-23:32
(`logs/20261123-232512.log:3079-3107`: `reset content: 3 theme file(s) removed …`), the old
owner's paired browser ("Phone · this phone, used today") still read and changed the new
owner's settings from the LAN.

**Cause (V):**

- Pairings live in one blob, NVS namespace `orb.pair`, key `callers`
  (`main/net/orb_net.c:3201-3246`, `orb_auth.h:127-156`). Phones, SDK callers and Orb Manager
  (`ORB_KIND_MANAGER`, `orb_auth.h:88`) share it.
- `orb_auth_may` lets a phone or manager do every class, settings included
  (`main/net/orb_auth.c:363-374`, classes :248-281).
- The list is cleared only by `gate_auth_clear_locked` (`orb_net.c:3224`), and its only caller
  is factory reset (`:1220`).
- Every owner change runs `orb_claim_reset_content()` (`main/net/orb_claim.c:374`):
  - the handover, `orb_studio.c:391`;
  - the cable claim and takeover, LINK TO ACCOUNT and the move, all via `run_call` (`orb_claim.c:417`).
  That reset is themes, places and home only (`main/art/orb_theme.c:4220-4269`).
- Not crash-safe either: the link is committed first (`orb_claim.c:1060-1083`), and the reset is
  a job retried from a RAM timer (`orb_claim.c:351-366`). It has no owed mark, so a power cut
  between the two leaves the new owner linked with the old owner's content, for good.

**Design:**

- **What counts as an owner change.** These do: every handover, every takeover, and every claim,
  link or move that ends in a new link record. The exception is when the site's answer says
  `"sameOwner": true`. Only a re-claim by the account that already owns the orb (Q2) gets it
  (site §11). A missing key means *changed*, so a v1.9.0 site's answers clear the pairings.
  That fails safe, and the cost is one press to pair again.
- **An owner epoch makes it atomic.**
  - A `u32` epoch is kept in the same NVS namespace and **the same commit** as the link record
    (`storage`/`orb.site`, key `epoch`). Each owner change increments it.
  - Each caller record stores the epoch it was paired in. That is a blob format bump; old
    records load as epoch 0, and an orb that upgrades starts at epoch 0, so nothing changes until
    the first owner change.
  - `orb_auth_check` (`orb_auth.c:781`) refuses a caller whose epoch is not current, with 401
    `paired-before-owner-change`.
  - So the old owner's devices lose access **the moment the new link commits**, whatever happens next.
- **The list is purged as cleanup.** Right after the commit, on the radio task and before
  CLAIM-OK or the first call with the new token, `gate_auth_purge_epoch()` drops every caller
  whose epoch is not current, and writes `orb.pair`. Then the content reset job runs, as today.
- **Owed marks for the content reset.** The same commit writes `reset_owed` (bits: content,
  forget-Wi-Fi). The job clears each bit when it finishes. On boot, a set bit re-posts the job
  before the dial starts. A purge interrupted by a crash needs no mark, because the epoch check
  already refuses the stale callers and the next boot's load runs the purge again.
- **What clears:** every caller kind (phone, manager, SDK), every bearer control key, and every
  signed key the old owner's devices minted. Not cleared: Wi-Fi (that is `forgetWifi`'s choice),
  Developer Mode, units and time zone.
- **The glass.** The owner-change card that already shows ("linked to the new owner") gains a
  line: *Phones and computers paired before are signed out.*
- **Not an owner change:** a release on its own. The orb learns of it on a 401
  (`orb_studio.c:398`, `unlink_now`). The owner may keep using the orb on the LAN without the
  site, so the pairings stay until the next claim clears them. Owner question Q9.

| # | Hostile case | Expect |
|---|---|---|
| H12.1 | after a handover, the old owner's phone: `GET /api/v1/paired`, `POST /api/v1/name`, a settings write, `control/knob` | 401 `paired-before-owner-change`, nothing changed |
| H12.2 | the old owner's Orb Manager after a takeover | 401, and Orb Manager says *This orb no longer knows this computer: pair again* |
| H12.3 | a bearer control key and a signed key minted before the change | refused |
| H12.4 | power cut injected (host fake) after the link commit, before the purge | the next boot refuses the old callers from its first request (epoch), purges, and `reset_owed` re-runs the content reset |
| H12.5 | power cut during the content job | the next boot finishes it once; the log shows `reset content: owed from the last boot` |
| H12.6 | a request from an old phone racing the commit (host: request between commit and purge) | refused (the epoch is read under the auth mutex) |
| H12.7 | the new owner pairs a phone before the purge has finished | the new phone stays (current epoch) |
| H12.8 | a same-account re-claim with `sameOwner:true` | the pairings and content stay; epoch unchanged |
| H12.9 | `sameOwner:true` on a **takeover** or **handover** answer (a confused or hostile site) | ignored: those are owner changes by definition |
| H12.10 | released, then claimed over the cable by another account (v1.9.0 site, no key) | cleared |
| H12.11 | a site move to another site | cleared (the far site cannot vouch for the same person) |
| H12.12 | a caller blob from v1.9.0 (no epochs) | loads as epoch 0 and works until the first owner change |

Size: M. Files: `main/net/orb_auth.{c,h}` (epoch on the record, the check, blob version),
`main/net/orb_net.c` (purge, load), `main/net/orb_claim.c` (commit epoch + `reset_owed`, the
`sameOwner` read), `orb_claim_core.c`, `main/net/orb_studio.c` (handover), `main/art/orb_theme.c`
(clear the owed bit), `tools/host_claim_test.py`, `tools/host_auth_test.py`, `tools/host_auth_gate_test.py`, Orb Manager's 401 sentence. Order: step 8 (`hard`).

### 12.1 As built (v191-fw-own)

- **The refusal.** The code is spelled `paired_before_owner_change`: every K2 code is snake_case,
  and Orb Manager's parity test reads the firmware's table with `[a-z_]+`. It is appended after
  page-auth's rows, in this table's order (Orb Manager's `Refusals` and `MSGS[]` both):

| code | status | error |
|---|---|---|
| `paired_before_owner_change` | 401 | `this orb has a new owner since this was paired: pair again` |

- **"The same commit."** NVS has no transaction across two keys (each `nvs_set_*` is atomic for
  its own entry only), so the owner record (`storage`/`orb.site`/`epoch`: version, the `u32`
  epoch, the owed bits, one blob) is written **before** the link record, and the gate's RAM epoch
  moves before both, under `s_auth_mu`. A power cut between the two writes leaves the new epoch
  with the old link: the old owner's callers are already refused (the site had already moved the
  orb when it answered 200), never the other way round. The purge (`orb_auth_purge_epoch`, the
  list rewritten) runs after the link commits and before `CLAIM-OK`; the next boot's load purges
  again. A record that is present but unreadable reads as a lost epoch that no caller matches.
- **The owed marks.** `content` is written with the epoch when the answer said `resetContent`; the
  theme job clears it at the end of one whole pass, done or not (a mark left set would erase the
  new owner's own themes at every boot). A setup boot never runs the job (no card is mounted
  there): the dial's boot does. `forget-Wi-Fi` (a handover's `forgetWifi`) is cleared just before
  the network is forgotten, so a cut between the two keeps the network rather than forget the
  new owner's own after setup.
- **The caller blob** is version 2 (records of 92 B, the epoch big-endian at 88). A v1 blob loads
  with every caller at epoch 0.

## 13. BF13 — the starter clock comes only inside a Studio Mode session (with Q1)

**Evidence.** findings 1.4: the claim at 22:37:14, then a chip reset at 22:37:42
(`logs/20261123-223742.log:1-190`): `site link: linked`, and then nothing for 6 minutes. The seed
ran only when Studio Mode was turned on by hand at 22:43:40 (1.4b).

**Cause (V):**

- The seed is read only from the session answer (`orb_studio.c:1074`, `run_seed` :955-1011).
- `seed_fetch` ends when the session is off (`:623`, `:665`).
- The check-in reader drops `seed` (`orb_studio_core.c:636`, `notice = true` :669-672).
- The session after a claim is owed only through RTC memory (`orb_net.c:1795-1800`,
  `orb_studio.c:1406-1410`, read only after `ESP_RST_SW` :1371-1372). The bench's
  `USB_UART_CHIP_RESET` cleared it.
- The first check-in comes 1 h + rand(0..24 h) after boot (`orb_studio_core.c:1042-1050`).
- Q1's own §5 design keeps the `SEED` order "only in RAM", so it would have been lost the same way.

**Design (one seed, two sources; it amends §5):**

- **The order is kept in NVS.** The key is `storage`/`orb.studio`/`seed`, and it holds one of:
  - `{kind: linked}`, written in the same commit as a claim's link record when the claim answer
    says the site holds a seed (site §12: the box was ticked);
  - `{kind: unlinked, origin, sha_app, sha_theme}`, written by `SEED` (§5).
  Both carry `tries`, 3 at most, counted per boot as today. The key is erased on success, after
  3 tries, or by a factory reset.
- **On any boot with a lease and an order**, the studio task acts within 10 s, with no session:
  - a linked order makes one check-in at once, not on the 1 h+ schedule, and that answer may
    carry `seed` (contract §1.2);
  - an unlinked order uses the token-less doors (§5).
  `seed_fetch` keys its end on "a seed run is in progress", not on the session. The rest of the
  machinery (streams, hashes, the NVS seed mark, `run_seed`'s plan) is as built.
- **The owed session stays in RTC.** It is a convenience (the page's "in Studio Mode"), and the
  seed no longer depends on it.
- **The glass:** the §7 arriving card, *Getting the clock… 1/2*, with the ring (§17).
- **The two seeds meet:** a ticked box with a claim writes `linked`, and the token-less order is
  dropped. A ticked box with no claim writes `unlinked`. An unticked box writes neither, and the
  site holds no seed for that claim either (site §12, owner question Q10).

| # | Test | Expect |
|---|---|---|
| A13.1 | `tools/host_studio_test.py` | a claim with seed → NVS `linked`; a fake boot with no RTC → one check-in within 10 s; its `seed` runs `run_seed`; success erases the key |
| A13.2 | hostile: a check-in answer `seed` with a hash that does not match the bytes | dropped, `tries` +1; after 3 boots the key is gone and the glass says *Couldn't get the clock: install it from Orb Manager* |
| A13.3 | hostile: `seed` in a check-in answer with **no** order in NVS (a site that offers it unasked) | runs only under o3-extras §1.2's rules (no clock, or the seed mark is 1). It never overwrites a signed clock |
| A13.4 | a check-in storm guard | the immediate check-in happens at most once per boot. After it, the normal schedule |
| A13.5 | bench, the bench's own case | claim, then pull the cable within 30 s: after the next boot the clock and Skeleton arrive without Studio Mode |

Size: M. Files: `main/net/orb_studio.c`, `orb_studio_core.{c,h}`, `main/net/orb_claim.c`
(write the order with the link), `main/net/orb_net.c` (`SEED` writes NVS),
`tools/host_studio_test.py`. Order: step 12, with step 7.

## 14. BF14 — a released orb links to production, not to the site it came from

**Evidence.** findings 3.1, `logs/20261123-223742.log:9518`: `link call: POST
https://theorb.studio/api/orb/v1/link/start` after the release on the beta, then `link: ended
(no-internet)`, though the internet was fine.

**Cause (V):**

- `link_origin()` takes the linked origin, else `CONFIG_ORB_LINK_DEFAULT_ORIGIN`
  (`main/net/orb_claim.c:426-429`, `main/Kconfig:192-195`).
- A release's 401 → `unlink_now` (`orb_studio.c:178-185`) → `orb_claim_unlink_on_radio`
  (`orb_claim.c:1085-1102`), which erases the record **and** `s_linked_origin`. No origin
  survives.
- The wrong word: `classify()` maps `ESP_ERR_HTTP_FETCH_HEADER` (a timeout) to LOST
  (`orb_claim.c:216-227`), and `judge_start`'s `default:` turns it into `no-internet`
  (`orb_link_core.c:321-324`).

**Design (the owner's rule: an orb belongs to whichever site installed or paired it):**

- **A home origin**, kept in NVS (`storage`/`orb.site`/`home`), separate from the link record:
  - written by `HOME <hex-origin>` over the cable. `/setup` sends it after every install and
    after Wi-Fi, so an install alone makes the site its home (site §13, owner question Q11);
  - rewritten by every successful claim, link or move to that link's origin;
  - **never** erased by an unlink or a release. Only a factory reset or "Blank the chip" erases it.
- `link_origin()` becomes: linked origin → home → the Kconfig default. LINK TO ACCOUNT's page on
  the glass names the host it will use: *Link to test.theorb.studio*.
- `HOME`'s validation is CLAIM's origin rule: https only in a release build, at most 63 bytes,
  scheme + host (+ port), no path. Otherwise `HOME-NAK bad-origin`. A linked orb stores it too,
  but its link still wins. There is no LAN door for it: it needs the cable, like `CLAIM`.
- Orb Manager flashing does not send `HOME`, so a hub-flashed orb keeps whatever home it had.
- **The word:** a timeout or no answer from the site becomes `site-silent`. `no-internet` is kept
  for no lease, no DNS or no route. The glass words stay as they are (*Can't connect to site*,
  correct).

| # | Test | Expect |
|---|---|---|
| A14.1 | `tools/host_claim_test.py` | after unlink, `link_origin()` = home; with no home, the Kconfig default |
| A14.2 | hostile: `HOME http://x` in a release build, `HOME` with a path, 64 bytes, non-hex | `HOME-NAK bad-origin`, nothing stored |
| A14.3 | hostile: a site's link answer naming another origin | it cannot: home is written from the origin the orb called, never from a body field |
| A14.4 | a header timeout from the site | the log word is `site-silent`, the glass says *Can't connect to site* |
| A14.5 | bench | install and claim on the beta, release, then LINK TO ACCOUNT: the call goes to test.theorb.studio |

Size: S–M. Files: `main/net/orb_claim.c`, `orb_link_core.c`, `main/net/orb_net.c` (verb),
`main/menu/menu_view.c` (the host on the LINK page), `main/net/words.en.json`,
`tools/host_claim_test.py`. Order: step 13.

## 15. BF15 — the takeover in a setup boot waits for a restart that never comes

**Evidence.** findings 4.3a (23:38:5x, page console only; the logger was off): `claim call:
POST …/claim: status 409` → `CLAIM-FAIL owned`, then it stays in the setup boot with the AP QR.
The page says *Once it has restarted into its dial…*.

**Cause (V):**

- In a setup boot the claim core refuses to ask (`orb_claim_core.c:226`), because no menu runs to
  paint the card (`orb_claim.c:75`). So `takeover()` returns `owned` (`orb_claim.c:322-324`) and
  `run_call` prints `CLAIM-FAIL owned` (`:414`).
- A claim result never asks for a reboot. `NET_CMD_CLAIM_DONE` (`orb_net.c:2033-2038`) only
  releases a reboot that `ap_close()` had deferred (`:1490-1513`).
- I: the 120 s AP hold (`:2465`, `:1942`) should then have closed the AP, which did not happen
  in the 3 minutes greg watched. A1 below pins it.

**Design:**

- In a setup boot with the station up and the credentials stored, `CLAIM-FAIL owned` is followed
  by a new line, `SETUP-RESTART dial`, and a reboot into the dial 1.5 s later. It goes through
  `setup_reboot` (`orb_net.c:1480`), the same path as a successful claim.
- The page waits for the next `ORB-PING` with the dial state and sends `CLAIM` again. In the dial
  boot, with §3's gate (no window), the 409 with `takeover:true` raises CLAIM-CONFIRM, and the
  owner presses (site §14).
- With no station up, there is no restart. The orb stays in setup, and the page says to check the
  Wi-Fi first.

| # | Test | Expect |
|---|---|---|
| A15.1 | `tools/host_claim_test.py` | a setup boot + 409 `owned` + station up → `CLAIM-FAIL owned`, `SETUP-RESTART dial`, reboot posted. Station down → no restart |
| A15.2 | hostile: repeated CLAIMs that each get `owned` | one restart per setup boot; a dial boot never restarts on `owned` (it asks) |
| A15.3 | bench | 4.3a again: the orb restarts within 3 s, the page re-sends, the card asks, a press → *Bronze is yours* |
| A15.4 | bench | why the AP hold did not close: read `ap_close` and `AP_EXPIRED` around the refused claim |

Size: S. Files: `main/net/orb_claim.c`, `main/net/orb_net.c`, `tools/host_claim_test.py`.
Order: step 15.

## 16. BF16 — a failed move is never told to the home site or the glass

**Evidence.** `logs/20261123-234353.log:229-234`: `the site moved this orb: to
orb.takacsfamily.com` → `move: POST https://orb.takacsfamily.com/api/orb/v1/link/start` → `link
call: status 302` → `link: ended (server)`. No `move done` line after it. 35 minutes later,
`/me/orbs` still said *hasn't come back from there yet*. The 302 is the far site's login proxy
(authentik), a deployment fault (site §15).

**Cause (V):**

- On a start failure, `orb_link_core_started` calls `orb_link_core_init(sm)`
  (`main/net/orb_link_core.c:355-363`), which wipes `sm->move`.
- `move_end` then builds the body with `orb_link_core_move_done_body`, which returns 0 when
  `!sm->move` (`:609-611`). So no `POST /move/done` is ever made for a failure that ends in
  `started`.
- A 302 maps to the generic `server` (`:350`).
- The glass: no card. The `Moving to …` row (`orb_claim_words.h:48`, `orb_claim.c:873-889`)
  shows only on the menu's LINK page.

**Design:**

- `move_run` (`orb_claim.c:633-755`) keeps its own copy of the move fields (the far origin, the
  flag) in its frame. `move_end` builds the body from that copy, not from the state machine, so no
  ending can lose it.
- **Every** ending of a move that does not link at B sends `POST <home>/api/orb/v1/move/done
  {"failed":"<word>"}` with the home token (still in NVS). If the post fails, it retries on the
  next poll or check-in. The word is held in RAM, at most 3 tries.
- New word `redirect` for any 3xx from the far site (no redirect is followed). The other words are
  as built: `tls`, `no_reply`, `server`, `site-silent` (§14) and so on.
- **The glass:** a notice card for 8 s: *Couldn't move to orb.takacsfamily.com: <reason>. Bronze
  stays with test.theorb.studio.* `redirect` reads *it sent the orb to a sign-in page*.

| # | Test | Expect |
|---|---|---|
| A16.1 | `tools/host_link_test.py` | the far site answers 302, 401, an HTML 200, a TLS failure or no DNS: each sends `move/done` with its word, once |
| A16.2 | hostile: a far site that 302s to a host that would answer | not followed: `redirect` |
| A16.3 | hostile: the far site answers with a 1 MB body | read is capped, `server` |
| A16.4 | the home post fails once | sent at the next poll; at most 3 tries |
| A16.5 | after a failed move | the home token still works (work 200) |
| A16.6 | bench | the 5.2 run again: the glass card, and `/me/orbs` says why within a poll |

Size: S. Files: `main/net/orb_claim.c`, `orb_link_core.{c,h}`, `main/net/orb_claim_words.h`,
`main/net/words.en.json`, the host tests. Order: step 14.

## 17. BF17 — the ring stays grey during Studio downloads

**Evidence.** findings 1.4c (greg, during the seed downloads, 22:43:41-22:44:34).

**Cause (V):** `orb_net_copy_quiet(true)` sets the arc to 0 and pauses the dial
(`main/net/orb_net.c:9960-9978`). Only the LAN upload loops advance it (`:10188`, `:10346`).
`orb_studio.c` never calls `orb_edge_arc_set` (`main/display/orb_edge_arc.h:22`).

**Fix:** in the shared `dl_sink` (`main/net/orb_studio.c:475-506`), after a successful
`orb_*_upload_data` (`:502-505`), call `orb_edge_arc_set(d->dl.got * 1000 / d->dl.size)` when the
value moves by 5 permille or more. A size of 0 leaves it at 0. A resume keeps `got` (`:621`), so
the ring does not jump back. This covers `download()` and `seed_fetch()`.

| # | Test | Expect |
|---|---|---|
| A17.1 | `tools/host_studio_test.py` (fake arc) | monotone from 0 to 1000 in at most 201 calls; size 0 → no call above 0; a resume continues |
| A17.2 | bench | the ring fills during a delivery and a seed |

Size: S. Order: step 16.

**As built (step 16, 2026-11-24).** The rule is a pure function, `int orb_studio_core_arc(orb_studio_dl_t *dl)`
in `main/net/orb_studio_core.{c,h}`: it takes the bytes the sink has just accepted and answers with the
whole-tenth permille the ring should show, or `-1` when there is nothing new to say — no size, a body that ran
past its size, a ring that has not reached the next whole tenth since it was last told, a transfer that is over. The answer is kept on the handle as
`permille`, opened at `-1` by `orb_studio_dl_begin`, so a resume recomputes from `got` and the ring carries on
where it stood instead of jumping back, which is what A17.1's resume case checks. `dl_sink` makes the one call,
`orb_edge_arc_set()`, after an upload that returned successfully; it stays the only voice that moves the ring
during a download, so `download()` and `seed_fetch()` are both covered by the one place. The suite is
`tools/host_studio_test.py` with the arc faked: monotone from 0 to 1000, at most 201 calls for one transfer, a
size of 0 never moving it off 0. A17.2 — the ring visibly filling on the glass — is a bench row and was not
run here.

## 18. BF18 — Flights' "set home" line is clipped and points at a missing tab

**Evidence.** findings 6.0b (greg: "…et home to the hub (Orb tab…").

**Cause (V):** `apps/flights/main.c:938` prints `set home in the hub (Orb tab)` in amber whenever
no home is set. It is wider than the glass's chord at that height. Orb Manager v1.9.0 has no
Orb tab: home is set under **Location**.

**Fix:**
- The line becomes `No home set`.
- A second, smaller line below it reads `Orb Manager › Location`. Each line is checked against
  the chord at its own y, with 12 px of margin.
- The words are the app's string table, so a later rename of the tab is one edit.
- A host check measures each status string Flights can print (with the SDK's text width)
  against the chord at its row.

| # | Test | Expect |
|---|---|---|
| A18.1 | flights' host build or `tools/fbgrab.py` screenshot | both lines whole, inside the glass |
| A18.2 | a long place name on that row | ellipsized inside the chord, never clipped at both ends |

Size: XS. Files: `apps/flights/main.c`, the app's version bump and its shelf rebuild (§21's one
build). Order: step 16.

**As built (step 16, 2026-11-24).** The footer's homeless arm now says `No home set`, in the warning colour it
had, and the pointer `Orb Manager > Location` is a second line of the app's own, both held in the app's string
table (`LAB_UNSET_1`, `LAB_UNSET_2`) so renaming the tab is one edit. Three notes on where it landed:

- **The second line stands above the footer, not below it.** The ink row the footer occupies sits at y≈450,
  where the glass leaves 125 px after §18's margin; a line below it is nearer the pole and narrower still, so
  the pointer would have been clipped exactly as badly as the line it replaces. One row higher, at y≈421, the
  same measure leaves 263 px and the line's 180 px are whole. Nothing else moves: the ladder's other arms keep
  their rows.
- The theme writes four label rows and this is a fifth, so the pointer is a widget the app builds on every
  face, hidden by the same door the footer's arm uses, and its copy is fitted once where it is built rather
  than every second.
- `>` rather than the typographic `›`: the baked theme's charset has no U+203A, and a missing glyph draws a box
  over the words that are supposed to be the answer.

The app has no text-width import, so `main.c` carries the two advance tables it needs (`FT_ADV_14`,
`FT_ADV_18`, one ceil'd byte per code point, the suite checks them against the montserrat sources when the SDK's
fonts are on the machine). A line's budget is the glass's chord at the ink's own y, less `FT_EDGE` 6 px off
either end — the 12 px of margin §18 asks for — and on a themed face the theme's own 236 px box as well, less a
fifth, since an app cannot measure the face a theme baked. `ft_fit()` keeps the whole line when it fits, else
the longest start that fits with `...` on it, else the bare longest start that fits — a row too narrow for both
letters and dots tells no lie about having cut something — and else nothing. The suite is
`tools/host_flights_text_test.py`: it lifts the copy and the width code into a host binary and measures every
status string Flights can print against the row it is printed on, which is §18's host row and A18.2; 150 checks
and 9 mutants. A18.1's screenshot is a bench row. The app builds (`orbsdk.py build apps/flights`: 49014 B, 51
imports, unchanged) and carries v1.9.1; the bump re-bakes its shelf default with §18's own editor (`tools/rebake_shelf.py
flights`, which `tools/host_vendored_shelf_test.py` holds to), and repacking the app's shelf container belongs to
`make check-apps` and the release build, not to this branch.

## 19. BF19 — Orb Manager's firmware tab never says the firmware is signed

**Evidence.** `om-firmware-tab.png`; findings 7.2.

**Cause (V):** `/api/build` (`tools/orb-manager/firmware.go:119`) returns `present, images,
source, version, project, sha256, …`, and `refreshBuild` (`tools/orb-manager/web/app.js:430-455`)
prints only those. Orb Manager never reads the app image's SBv2 signature sector. Only
`tools/orbsign.py verify-bundle` does (RELEASING.md:205-211). No Go parser was found.

**Fix:**
- A new `tools/orb-manager/internal/firmware/sbv2.go` reads the app image's signature sector. It
  digests the public key and compares that with the release key's digest, which is embedded from
  `keys/release` at build time.
- `/api/build` gains `signature: {"state": "release"|"other-key"|"unsigned"|"damaged", "key":
  "6f4d9937…a513d1"}`.
- The tab shows one of:
  - *Signed with the release key (6f4d9937…a513d1)*;
  - *Signed, but not with the release key: an orb takes it over USB only*;
  - *Not signed: an orb takes it over USB only*;
  - *Its signature is damaged*.
- The same applies to a file the user picks (`handleFirmwareUpload`).
- `TestBuildPanelFieldsMatchBetweenClientAndHandler` gets the new key.

| # | Test | Expect |
|---|---|---|
| A19.1 | `go test ./internal/firmware` | the shipped bundle → `release` with the right key digest |
| A19.2 | hostile: a bundle signed by a fresh key; a truncated sector; a zeroed sector; a sector whose digest field was edited | `other-key`, `damaged`, `unsigned`, `damaged` |
| A19.3 | UI | each state's line shows, escaped |

Size: S–M. Files: `tools/orb-manager/firmware.go`, `internal/firmware/sbv2.go` (new) and its
test, `web/app.js`, `web/words.en.js`, `api_test.go`. Order: step 17.

**As built (step 17, 2026-11-24).** `sbv2.go` walks the app image's own packed header (the same
walk as `orb_sig_fw_image_len` and `orbsign.py`'s `image_len`) to find the sector, reads the three
redundant blocks, and answers one of the four states the table names. Where it landed against the
sketch:

- The trust is embedded as the release **public** keys (`trusted_keys/*.pem`, `go:embed`), and the
  block's own `(n, e)` is rebuilt into a SPKI digest to look them up — so a block cannot claim a
  key by copying a digest field. `TestTrustedKeysMatchCheckout` fails if the copy drifts from
  `keys/release`, which is the same single source of truth `make trusted-keys-check` reads for the
  orb's own list.
- The payload carries `key` as the full 64-hex id and `short` as the spec's form (`6f4d9937…a513d1`,
  first 8 and last 6), so the browser never slices a digest and the panel prints exactly the table's
  example line. A lone sector (`SignatureOfSector`, no image digest to compare) may read `other-key`
  at best: without the image it cannot claim a release signature.
- The rules mirror `fw_check`, including where it stops rather than falling through: a present block
  with a broken CRC is `damaged` on the spot, a foreign key type counts as signed-but-untrusted, and
  a sector that holds no block is fw_check's "no signature block" — `unsigned`, USB only. A file that
  is not a walkable ESP image is `damaged`, never `unsigned`: guessing "no sector" is how a torn file
  gets offered to an orb. A merged whole-flash image is read at its ota_0 slot; a bundle with nothing
  app-shaped in it reports `unsigned`.
- `TestBuildPanelFieldsMatchBetweenClientAndHandler` got the key, as ordered. The suite:
  `internal/firmware/sbv2_test.go` (A19.1's shipped-image check, A19.2's four hostile rows plus a
  forged signature, a wrong-exponent block, an erased flash and a sector swapped between two images
  it did not sign), `firmware_sig_test.go` (the payload half: build/upload/reset answers, and an
  in-test re-signed bundle that must read `other-key` at the upload door), and
  `tools/host_firmware_sigline_test.py` (A19.3: the four sentences word for word, the closed
  state→word table, the escaping, and no line for a state the handler never answers with; it lifts
  the functions out of app.js and runs the render in node: 43 checks, 6 mutants). `tools/orb-manager/sbv2_mutants.py` mutates the eight refusal rules; all 8 are caught.

## 20. BF20 — the site's picture of the orb is stale (the firmware's part)

**Evidence.** findings 2.x (holdings: *Holds 0 apps · 2 themes · 16384.0 MB free* after a wipe,
and a false "replace it?") and 2.3 (*Installed* for a queued send). Screenshots
`swiss-send-panel-2302.png`, `swiss-editor-installed-2303.png`, `me-orbs-2303.png`.

**Cause (V):** `holds_of(h, themes)` (`main/net/orb_studio.c:231-242`) carries themes only on a
delivery report (`:691`) and the last app-update report (`:828`). The session open (`:1047`) and
the check-in (`:1160`) send apps only, and the seed report (`:1004`) sends nothing. The site
keeps the old themes (site §16). `free_kb` caps at `ORB_STUDIO_FREEKB_MAX` (`:189-194`), which
is the site's `FREE_KB_MAX`, 16 GB. So the cap is honest; the site's words are what is wrong.
The rest of 2.3 is site-only (site §16).

**Fix:** the session open and the seed report carry `holds_of(h, true)` (contract §1.2: site
first). Nothing else changes.

| # | Test | Expect |
|---|---|---|
| A20.1 | `tools/host_studio_test.py` | a session-open body and a seed report both hold `themes`, within the body cap at the maximum theme count |

Size: S. Order: step 16, after site step 13.

**As built (step 16, 2026-11-24).** One writer serves both bodies: `static void put_themes(wr_t *w, const
orb_studio_holds_t *h, size_t reserve)` in `main/net/orb_studio_core.c` emits the array of `{id, serial}` the
holdings pass collects, counting every element against the writer's cap with the `reserve` its caller hands it.
`put_holds`, which already carried themes in a report, now calls it instead of spelling the loop out. The
session-open body gained the member and the cap's respect for it: it passes a reserve of 31, the most the tail
it still owes (`,"freeKb":999999,"ask":false}`) can cost, and it emits the member only when the board actually
knows its themes (`h->n_themes >= 0`) — a report that cannot say says nothing rather than filing an empty list
the site would believe. `session_open()` now asks for the themes it used to skip, and the seed report passes the
holds it already had. The order stands: site step 13 deploys first, per §1's contract that a new member is read
before it is sent. A20.1 is in `tools/host_studio_test.py`, which builds both bodies and checks them inside the
cap at the maximum theme count; the picture itself is the site's half (site step 13) and not this branch's.

## 21. BF21 — one release carries two version stamps

**Evidence.** findings 0 and 7.2: the orb runs `v1.9.0+70252f0`, and Orb Manager v1.9.0 carries
`v1.9.0+49cd7b1`. `git log 49cd7b1..70252f0c`: e185a25d built the embedded bundle (at 49cd7b1),
and 70252f0c signed that bundle and the shelf apps. The release workflow then built the
firmware again at the tag. So the same source went out as two builds with two stamps. They are
identical by source (greg), but not by bytes, and nothing proves it.

**Cause (V):** RELEASING.md step 1 has the bundle committed ahead of the tag (`make firmware`,
"the firmware bundle must be at the OS version", `RELEASING.md:26-30`). The stamp is
`git describe`'s commit (`CMakeLists.txt:36-55`), so the signing commit changes it.

**Fix:**
- The release workflow builds the firmware **once**, in its `build` job. That one artifact is
  signed, published as the release firmware, and embedded in Orb Manager, which is built after
  it in the same run.
- The committed bundle becomes a development convenience. The release overwrites it with the
  run's own build before Orb Manager compiles, and a check refuses a hub whose embedded bundle
  sha256 differs from the release asset's.
- Until that lands, a release check refuses the tag when the bundle's stamp commit and the tag
  differ in any firmware source path
  (`git diff --quiet <stamp>..<tag> -- main components sdkconfig.defaults partitions.csv CMakeLists.txt version.txt`).

| # | Test | Expect |
|---|---|---|
| A21.1 | release dry run (workflow on a test tag) | the release asset's sha256 equals Orb Manager's `/api/build` sha256 |
| A21.2 | hostile: a firmware source edit after the bundle commit | the tag is refused |

Size: S. Files: `.github/workflows/release.yml`, `release-check.yml`, `RELEASING.md`, `tools/orb-manager/Makefile`.
Owner question Q12. Order: step 18.

**As built (step 18, 2026-11-24).** The release now builds its firmware once. Where it landed
against the sketch:

- The one build lives in the existing `firmware` job, not inside `build` — that job exists because
  the asset needs ESP-IDF and `ubuntu-latest` carries none, and it is already the pack-and-sign
  site. The dependency graph inverted to match the intent: `firmware` runs first with no needs;
  `build` needs `firmware` and, before `make release` compiles, downloads the `dist-firmware`
  artifact into `embed-staging/`, overwrites `internal/firmware/bundle/orb-firmware.zip` with it,
  and refuses the pair unless `tools/release_bundle_check.py --digest-check` confirms the embedded
  bytes hash to the artifact's sha256 (A21.1 — `/api/build` reports sha256 of the embedded zip
  bytes, `digestOf` in `internal/firmware`, so the hub's number is the asset's number by
  construction); `publish` gained `sign` in its needs so unsigned embeds can never draft.
  *Corrected at the v1.9.1 integration (k1-5-workflow-check caught it):* step 18 had `sign`
  follow `build` while `build` downloads `signed-embeds` on a tag — an artifact that could not
  exist yet — and `sign` still re-signed the committed bundle instead of the run's own build.
  The order is now `firmware` → `sign` → `build`: `sign` needs `firmware`, takes its signed
  `dist-firmware` zip unchanged as the built-in bundle (digest-checked, never re-signed), signs
  only the shelf apps, verifies both and uploads `signed-embeds`; `build` needs both, runs when
  `firmware` succeeded and `sign` succeeded or was skipped (a by-hand run), and still embeds
  `dist-firmware`'s exact zip behind the digest gate. The asset upload path did not move: publish still merges `dist-*` and
  its checksums still name exactly one firmware file.
- The committed bundle is a dev convenience: RELEASING.md step 1 and the Makefile's `firmware`
  comment say so, and both say the tag must still carry a current one, because a manual
  `make release` from a checkout embeds it. The refusal is `tools/release_bundle_check.py
  --stamp-check`, the spec's exact `git diff --quiet <stamp>..<tag>` over the six firmware source
  paths, the stamp read from the bundle's own `images/gorb-os.bin` (`esp_app_desc_t.version`,
  image byte 48, `v1.9.0+49cd7b1` form; a `-N` suffix does not hide the commit). It runs on the
  tag path of `release.yml` before the IDF build, as a new `bundle-stamp` job in
  `release-check.yml` on every published or hand-picked tag, and on a laptop via
  `make -C tools/orb-manager firmware-check` (A21.2's hostile row is its scenario suite).
- A21.1's dry-run row cannot be run from this sandbox (no tag push, no idf.py), so the equality is
  enforced where it becomes true: the embed step's digest check, asserted live by
  `tools/host_release_bundle_test.py` against the real committed bundle and the real history —
  29 checks and 18 mutants, covering the job-order relapse, a deleted overwrite, a digest gate
  wired to nothing, a stamp gate deleted or inverted, and the version field moved off byte 48.
- Today's committed bundle (stamped 49cd7b1) is older than HEAD on firmware sources — the
  bf-15..18 work — so `firmware-check` and any tag refusal on this slice are honest interim
  state: the next release follows RELEASING.md step 1 as written and passes.

## 22. BF22 — the smaller ODDs

| Finding | Evidence | Cause | Fix | Size |
|---|---|---|---|---|
| "1 app(s) let go" while the clock stays | `logs/20261123-232512.log:3107` | it counts the apps whose stored theme choice was cleared (`main/art/orb_theme.c:4241-4267`), not uninstalls (V) | the word becomes `N app(s) back on their plain face` | XS |
| every Orb Manager app install ends with `parse_block: incomplete (0/5) … 400 Bad Request` | `logs/20261123-234353.log:334-335`, `:1246` | I: after the bulk lane takes the body off the httpd task (`orb_net: bulk lane`, :331), the socket's next bytes are parsed as a new request. Harmless today (the install lands), but every install leaves a 400 | diagnose first: the same install against `internal/orbfake` and a real orb with a pcap. Then either the lane hands back a drained socket, or Orb Manager closes after the upload | S |
| the Orb Manager Apps row keeps its Install button and the "6 apps" count until a reload | findings 6.0 | I: the install-done handler in `tools/orb-manager/web/app.js` does not refresh the apps list | refresh the list on `install done`; disable the row's button while it installs | XS |
| one 0.66 s display flush after the Kids Watch landing | findings 2.x (`lvgl 597 ms/s` at 22:47:41) | I: the first frame of a fresh L4 theme | note only. Measure it again in A10.5's soak; act if greg saw a hitch | — |
| `httpd_accept_conn: error in accept (128)`, once | findings 6.0 | I: socket exhaustion while Orb Manager polls (LWIP_MAX_SOCKETS 16) | watched by A10.5; no change | — |
| the Gallery pane was not found in Orb Manager | findings 6.3 (NOT TESTED), `gallery.localhost:3780` 404 | unknown | owner question Q13 | — |

**As built (step 16, 2026-11-24).** Row by row.

- *the words around a cleared theme* — `main/art/orb_theme.c` logs `%d app(s) back on their plain face`, and
  `tools/host_claim_test.py` checks the sentence and kills a mutant that puts the old one back.
- *the 400 after every install* — untouched, as the row says: it asks for a pcap against `internal/orbfake` and
  a real orb before anything changes, and this run has no bench.
- *the Apps row that keeps its button and its count* — the face's own press was already honest (`tabs.js`:
  `installRun` disables the button before the first byte leaves and re-reads the ledger when the run ends, with
  the retry for a board that is mid-boot). The gap was the third door, `app.js`'s editor Update: it streamed an
  install, reopened the editor and left the Apps face standing on the pre-press truth. It now re-reads it the
  way the themes pane's own install does.
- *the 0.66 s flush* and *the one accept error* — note-only and watched, as the rows say; no change here.
- *the Gallery pane* — Q13: out of v1.9.1.

## Owner questions

Each comes with a recommendation. The site spec's own questions are listed there, and Q1–Q3 are
repeated there.

1. **Q1 (BF5 step 2): may an unlinked orb fetch the clock and its starter face from the site once,
   when the person at `/setup` ticks the box?** It amends ruling 52 (only a claimed orb calls the
   site). **Recommend yes** (§5): it is the only way the "fully usable on its own" promise holds
   for someone without Orb Manager. The bytes are public shelf items, bound by hashes sent down
   the cable, and no identity goes up. If no, the page's words point to Orb Manager or the SD card
   (site §4).
2. **Q2 (BF6): the card on a linked orb asks before every claim, including a re-claim by the same
   account.** The alternative is to ask only when the site says "another account" (O4 as built).
   **Recommend ask on any linked orb.** The orb cannot know the account before calling. Asking
   first means no network call happens on a linked orb without a hand at the orb, and a same-account
   re-claim is rare (one press).
3. **Q3 (BF6): accept the residual risk H3.1** (software on a computer can claim an unclaimed orb
   unattended). It is your ruling as stated. Recorded so it is a decision, not an accident.
   **Recommend accept**, with the site's words saying an unclaimed orb links without a press.

Second round (2026-11-24, from the full v1.9.0 bench):

8. **Q8 (BF8, §8.4): replace a held (unsigned, Developer Mode off) shelf app with the signed one
   automatically, keeping the old file as `/sd/apps/<slug>.orbapp.held`?** The other choice is
   to ask on the glass first. **Recommend automatic.** A held app cannot run, so nothing the owner
   uses is lost, the old file stays on the card, and with Developer Mode on nothing is held or
   replaced.
9. **Q9 (BF12, §12): which events clear the paired devices?** **Recommend:** every handover,
   takeover, claim, link or move that ends in a new link, unless the site says `sameOwner`
   (Orb Manager pairings included, one press to pair again). A release on its own does **not**
   clear them, because the owner may keep using the orb on the LAN without the site; the next
   claim clears them. Alternative: clear on release too, which is safer for an orb that is
   given away without a claim, but signs the owner's own phone out.
10. **Q10 (BF13, §13 with Q1): does an unticked seed box at `/setup` also stop the seed the site
    queues after a claim?** Today every claim queues one. **Recommend yes**: one box, one
    meaning.
11. **Q11 (BF14, §14): does an install at `/setup` alone, with no claim, make that site the orb's
    home for a later LINK TO ACCOUNT?** **Recommend yes.** It is your rule ("whichever site
    installed or paired it"). An orb flashed by Orb Manager keeps the home it had, else the
    production default.
12. **Q12 (BF21, §21): build the firmware once per release, in the release workflow, and embed
    that build in Orb Manager** (the committed bundle becomes a dev convenience)? **Recommend
    yes.** It ends the two-stamp releases and proves the hub flashes the published bytes.
13. **Q13 (BF22): where should the Gallery pane live in Orb Manager?** v1.9.0 shows no Open
    control and `gallery.localhost:3780` answers 404 (findings 6.3, not tested). **Recommend:** a
    pointer from you, then a small slice of its own, outside v1.9.1 unless it is a regression.
14. **Q14 (BF16, site §15): exempt `/api/orb/v1/*` on orb.takacsfamily.com from its authentik
    proxy?** That is a change to a live deployment outside these repos, so it needs your word.
    **Recommend yes, those device doors only.** The user pages (`/link` included) stay behind the
    proxy, so a person still signs in there.

## Owner rulings (greg, 2026-11-24)

- **Q1 seed:** yes. An unlinked orb fetches the clock and its starter face once, during /setup, when the box is ticked (on by default). Amends ruling 52.
- **Q2:** yes. A linked orb asks on the glass before every cable claim, including a re-claim by the same account.
- **Q3:** accepted. Software on a computer may claim an *unclaimed* orb unattended (BF6).
- **Q4 erase:** both. "Erase and reinstall" is the visible choice; "Blank the chip" sits behind typing `ERASE`.
- **Q5 bake:** the editor bakes on save and the site keeps one bake per design. **Q5b: yes**, bakes are kept for shared designs too, so anyone can Send a shared design without the editor. Overturns ruling 27. The design must now cover who bakes a shared design: the owner's save, with no server-side baking, and what happens to a shared design that has no bake yet.
- **Q6:** yes. Install and Wi-Fi work without signing in; only Link needs an account.
- **Q7:** yes. The usage-data question is asked once, after Link, and is off by default.

## Owner rulings, round 2 (greg, 2026-11-24)

Q8 through Q13 are accepted as recommended:
- **Q8:** a held unsigned shelf app is replaced automatically by the signed one, and the old file is kept as `.held`.
- **Q9:** paired devices are cleared on every owner change, Orb Manager included, unless the site says `sameOwner`. A release alone clears nothing; the next claim does.
- **Q10:** an unticked seed box also stops the seed the site queues after a claim.
- **Q11:** installing at /setup makes that site the orb's home, even without a claim.
- **Q12:** the release builds the firmware once and Orb Manager embeds that same build.
- **Q13:** the Gallery pane in Orb Manager stays out of v1.9.1.

**Q14: yes, device doors only.** On orb.takacsfamily.com, `/api/orb/v1/*` comes out from behind authentik through its own router, with the beta's rate limit. It is done at the v1.9.1 deploy.

## As built (BF9 editor)

Q5 and Q5b, the editor half, built in `tools/orb-manager/web/runtime` for v1.9.1.

- **Who bakes:** the editor, in the background, after every explicit save on the site. The save's own
  line stays on screen — the bake is not awaited and never blocks the save — and it posts the bake it
  just made to `POST /studio-api/theme/bake?app=&design=&version=&sha256=[&kind=credited]`, the
  `.orbtheme` bytes as the body, under the own name and, for a shared design, the credited name. The
  credited name is the one the kit already builds (`<name> by @<handle>`, the handle from the site's
  listing), so the file the site keeps is named the way the share link names it (BF19).
- **What is not a save:** the journal's autosave steps are not saves, so nothing posts for them, and
  Orb Manager's local hub (`/editor/hub/<slug>/`, kind `hub`) never posts: only a `web` host does.
  A quiet save — Send to orb's own first step — is a save, so it posts; its failure line holds off
  while a send is in flight, so the send's own lines stand.
- **A failed post:** one status line — `session.couldn-t-prepare-the-quick`, "couldn't prepare the
  quick send; Send still works" — and the design is remembered as owed at that version. The next
  explicit save retries it (its own bake, so a newer save simply supersedes the debt), and a save
  that posts clears it. The version in the query is the rev the save's answer gave, falling back to
  the library entry's stamp. Nothing else is said: Send still works, because Send bakes for itself.
- **The door itself (site side, orb-os-net):** the site checks the sha256 against the posted bytes,
  keeps the bake only for the design's newest version, and holds the credited copy beside the own
  one. The share dialog's bake status is the site's own answer about that stored bake, not anything
  this kit queues; the shared-link refusal for a design with no bake yet is the site's door too.
  Neither is this repo's half, and the kit reads no status back: an unsent bake is a debt in the
  editor session, retried at the next save and gone when the page reloads.

Checks: `headless-bakepost.test.js`, in the kit's own style with a fake site (its routes answer as
the door above does) and the kit's fake hub, covers the post after a save with the right query,
body and sha256; no post for a journal step and none on Orb Manager's local hub page; the credited
post only for a shared design, under both names; a 4xx that leaves the save green, says the one
line, owes the design, retries at the next save and clears on success.
`make check-editor && make check-closed` cover the rest.

## Owner rulings, round 3 (greg, 2026-11-24): the /setup fix pass

From benching the new /setup with a v1.9.0 orb after a wiped reinstall (BF23–BF25). Numbered
here so both halves cite them alike.

1. **R1, telemetry is bound to linking (BF24).** There is no separate usage-data question.
   Linking an orb to an account *is* consent to usage data: "the price of the studio". The Link
   step says so plainly, as part of what linking gives and costs. The orb turns telemetry on when
   it is linked and off when it is released or unlinked. The privacy pages (PV1) and the telemetry
   policy text say that linking = usage data, which fields are sent, and how to stop it (release
   the orb). Overturns Q7 above and the opt-in half of ruling 52.
2. **R2, install types: decided by what the orb runs *before* the install (flash FROM).**
   - gorb-os ≤ v1.9.0, a blank board, or The Orb OS: the SD card is wiped and the person is
     *told* (a clean slate, no choice);
   - gorb-os ≥ v1.9.1: the page *offers* keep or wipe for the SD card.
   The cutoff is the firmware the orb is flashed FROM, whatever it is flashed TO. v1.9.1 stands in
   for v2.0.0 (the public launch) until launch: one constant, moved to v2.0.0 then.
3. **R3, BF23: an orb owned by another account.** When the orb runs < v1.9.1, the Link step says
   "Update this orb's firmware to move it here: the orb will ask you to confirm" (the takeover
   needs the v1.9.1 glass card). The erase/wipe step says a wipe does not remove the orb from its
   owner's account; only the owner releasing it does.
4. **R4, BF25: say why, not a bare "no".** When the seed box was ticked but the orb can't take a
   seed (firmware < v1.9.1), the Done card says "needs v1.9.1 firmware" instead of "Clock and
   starter face: no". The same for any other step a v1.9.0 orb can't do.
5. **R5, drop the v1.9.0 special cases.** The v1.9.0-only claim/link/takeover compatibility code
   goes from site and firmware (the 3 s CLAIM re-send loop, the setup-window sentences, the
   v1.9.0 replug/"Claim again" path, the "update and this step goes away" note). Only greg's one
   orb runs v1.9.0 and he accepts the plain message until it is on v1.9.1. Kept: R2's clean slate
   for flashing FROM ≤ v1.9.0, R3's and R4's plain messages, and the site still accepting a v1.9.0
   orb's existing device calls (reports, sessions, check-ins).

### As built (round 3, branch `v191-setup2`)

- **R1:** `orb_studio_telemetry_enabled()` is `orb_studio_linked()`, and the check-in's telemetry
  (`.on`) follows it. The check-in runs only with the link in hand, so a claim turns usage data on
  and a release (the 401 erase), an unlink or a move turns it off; there is no other state. Gone:
  the `telemetry` NVS setting (no longer read; an old value is ignored), the STUDIO MODE menu row
  (the page is now session, check for updates, notice, back), the `TELEMETRY` serial verb (now an
  unknown verb) and its glass toast `ORB_STUDIO_W_TELEMETRY_ON`. Tests: `host_studio_test.py` lints
  plus mutants (usage data without a link, the check-in ignoring the link, a returning menu row);
  `host_menu_test.py` holds the four-row page.
- **R5, firmware side:** no v1.9.0-only claim/link/takeover shim existed in `main/` to remove; the
  v1.9.0 compatibility paths were all on the site (listed in its spec's as-built note).
- R2–R4 are the site's (the clean slate sends `SDWIPE` after the full install; the knob still
  confirms it, sdw ruling 6 unchanged).


## Owner rulings, round 3 continued (greg, 2026-11-24): the answers to the build's questions

6. **R6, the clean slate needs no press** (answers Q1). A clean-slate install erases the SD card
   *without* a knob press, but only in the setup boot right after a clean-slate install over the
   cable (the chip was just fully erased). Every other SD erase keeps the press. The firmware must
   know it is that boot from a mark only the full-erase install path can produce, never from
   anything a cable command can set on a running orb; a running or updated orb must still demand
   the press, and a forged "fresh" ask over serial must not skip it.
7. **R7, keep/wipe only on Wipe and install** (answers Q2): accepted as built.
8. **R8, a linked orb checks in daily** (answers Q3). A linked orb sends usage data whatever
   *Check for updates* says: it still dials in once a day. That setting only stops the automatic
   update notice/offer. The privacy text and the Done/Link words say so.

### As built (R6-R8)

- **R6:** `app_main` calls `orb_sdw_note_boot_flash()` before `nvs_flash_init()`. It reads the
  32-byte header of every page of the default `nvs` partition, and the boot counts as fresh only
  when all of them are 0xFF. Only a full chip erase leaves them that way: every boot formats `nvs`,
  a factory reset erases `storage` but not `nvs`, an update or OTA keeps it, and no serial verb
  writes it. The bit lives in RAM for that boot. `SDWIPE fresh` (`orb_sdw_serial_op`) is confirmed
  with no press, and its record stored from the radio task, only in a setup boot with that bit
  set and no card already up. On any other boot it is the plain ask (`SDWIPE-WAIT`, the knob
  decides). Outside a setup boot it gets `NAK not-setup`, and any other operand gets `NAK bad`.
  A failed store ends the card failed with `NAK store`. The site sends `SDWIPE fresh` only for
  the clean slate (install or erase-and-reinstall). If the orb raises the card instead, the page
  switches to the press words. Residual: a power cut between the corrupt-`nvs` recovery's erase
  and its re-init would leave `nvs` blank for one more boot, and getting there already needs
  write access to the flash.
- **R8:** `checkin()` no longer returns early when the setting is off. The setting gates only the
  update notice, and switching it off clears the notice showing. The privacy policy's check-in
  row and paragraph, and `docs/design.md`, now say a linked orb checks in daily.
- **Q4:** `release/v1.9.1` (0a0f7d4c) is merged in. `host_release_bundle_test.py` judges only
  release tags at or after `JUDGED_FROM = (1, 9, 1)`, each with the bundle committed at that tag.
  A `judged()` table shows v1.9.1, v1.9.1-rc2, v1.10.0 and v2.0.0 are judged and v1.9.0 is not.
  The checker itself is unchanged.
