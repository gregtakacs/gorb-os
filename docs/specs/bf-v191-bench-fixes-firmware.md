# BF (v1.9.1): fixes for the v1.9.0 bench findings — the firmware half

Status: **design only, for review** (2026-11-23). Base `release/v1.9.0-full` at 70252f0c. The site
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
| page → orb | `TELEMETRY <0\|1>\r\n` | **new** | §6 |
| orb → page | `TELEMETRY-ACK <0\|1>` / `TELEMETRY-NAK not-linked` | **new** | |
| page → orb | `SDWIPE\r\n` | as sdw-design | used by the site's erase (site §5) |

An older firmware answers each new verb with `serial cmd: unknown verb "<verb>"`
(`main/net/orb_net.c:4919` per O2 §2.2). The page reads that as "v1.9.0 or older" (site §3.1).

### 1.2 Device doors (orb ↔ `/api/orb/v1/*`)

| Door | Change |
|---|---|
| `GET /work` item | gains `"name"`: the design's display name, 1–55 bytes of UTF-8. It is optional, and the orb skips the item's other unknown keys as before (O3 §3.2) |
| `POST /report` `delivery` | gains `"worn"`: `true`, or `false` with a `"wornWhy"` word from §7.3. It is optional. The v1.9.0 site **refuses unknown keys** (orb-os-net `src/lib/orb-delivery.ts:197-203`, `onlyKeys`), so **the site ships first** (site §8) |
| `GET /seed/app`, `/seed/theme` | owner Q1: served to an **unlinked** orb as well, with no token, for the orb that the page's `SEED` named (§5) |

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
7. **SEED** (§5), M, only if Q1 says yes.

Every `tools/host_*_test.py` (each with `--mutations`), `go test ./...` in `tools/orb-manager` and an `idf.py build` run at steps 3, 5 and the last
one; the others run their own host tests plus the contract test.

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

## Owner rulings (greg, 2026-11-24)

- **Q1 seed:** yes. An unlinked orb fetches the clock and its starter face once, during /setup, when the box is ticked (on by default). Amends ruling 52.
- **Q2:** yes. A linked orb asks on the glass before every cable claim, including a re-claim by the same account.
- **Q3:** accepted. Software on a computer may claim an *unclaimed* orb unattended (BF6).
- **Q4 erase:** both. "Erase and reinstall" is the visible choice; "Blank the chip" sits behind typing `ERASE`.
- **Q5 bake:** the editor bakes on save and the site keeps one bake per design. **Q5b: yes**, bakes are kept for shared designs too, so anyone can Send a shared design without the editor. Overturns ruling 27. The design must now cover who bakes a shared design: the owner's save, with no server-side baking, and what happens to a shared design that has no bake yet.
- **Q6:** yes. Install and Wi-Fi work without signing in; only Link needs an account.
- **Q7:** yes. The usage-data question is asked once, after Link, and is off by default.
