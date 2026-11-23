# O3-delivery: the firmware half (Studio Mode, the work poll, the report, the check-in)

Source: orb-os-net `docs/specs/o3-delivery-design.md` (branch `o3-delivery`, b077f4b + dc45995) —
§3 (the orb's doors and their exact JSON), §9 (the firmware half), §10's firmware table F1–F7 —
and design.md §14.4, §14.7, rulings 48, 52, 53, 56, 58. Builds on O1-claim
(`docs/specs/o1-claim-design.md`): the `storage` / `orb.site` / `link` record holding origin, orb
id and device token, and the claim task's PSRAM-stack + PSRAM-TLS pattern. Owner-approved
2026-11-23 for v1.9.0. Built on `o1-claim` at 688ef95e.

## 1. As built (firmware)

| Part | Where |
|---|---|
| The pure core: answers, judgement, state machine, waits, bodies, schedule, words | `main/net/orb_studio_core.c` / `.h` (no IDF include; the clock and the randomness passed in) |
| The glue: the `orbstudio` task, the client, the store door and the app door, the prompt, NVS | `main/net/orb_studio.c` / `.h` |
| The link's one reader and one eraser | `main/net/orb_claim.c:381` `orb_claim_link_get`, `:393` `orb_claim_unlink_on_radio` |
| CLAIM-OK opens one session | `main/net/orb_claim.c:239` (the `linked` hook) → `main/net/orb_net.c:1778` `claim_linked` |
| The radio task's NVS turn (401 erase, the reset count) | `main/net/orb_net.c:2007` `NET_CMD_STUDIO_NVS` |
| The bulk lane and the copy arc, lent to the download | `main/net/orb_net.c` `orb_net_bulk_take` / `orb_net_bulk_give` / `orb_net_copy_quiet` (`orb_net.h`) |
| The response status for a sink | `main/net/orb_https.c` `orb_https_status` |
| Settings → STUDIO MODE | `main/menu/menu_view.c:1051` (`rows_studio` … `act_studio`), the table entry `PG_STUDIO` |
| The link mark on the glass | `main/app/orb_link_badge.c` (keep-out slot `GFX_KO_LINK`, `main/gfx/orb_gfx.h`) |
| Host test | `tools/host_studio_test.py` (287 checks, 59 mutants); `tools/host_menu_test.py` grew the STUDIO MODE walk |

### 1.1 What calls, and when (§9.1)

- **No link, no call.** `orb_studio_start` refuses without a record (`orb_studio_linked`); the
  session's open (`session_open`) and the check-in (`checkin`) each take the link with
  `orb_claim_link_get` before `client_new`, the one place a client is made, always for the link's
  own origin. The lint pins all three (F5).
- **Studio Mode** runs from the STUDIO MODE row, from the notice row (with `ask:true`), from
  CLAIM-OK, and from an update that ends in a restart (§1.4). A setup boot calls nothing but the
  claim (`orb_studio_init` returns before its task exists).
- **The check-in**: first at boot + 1 h + a random 0–24 h, then every 24 h ± 30 min
  (`orb_studio_core_checkin_first` / `_next`), only while *check for updates* is on (NVS
  `storage`/`orb.site`/`checkin`, default 1) and only when no session runs.
- **Telemetry** (NVS `orb.site`/`telemetry`, default 0) rides the check-in as exactly §3.6's four
  fields; off sends `"telemetry":false`, which the site reads as "delete my rows".

### 1.2 The session (§9.2)

- One task, `orbstudio`: 12 KB stack in PSRAM, its TLS in PSRAM (`orb_tls_mem_psram_for_me`),
  priority 2, created at boot (normal boots only), asleep on a notification between calls.
- One kept-open client per session (`client_new(true)`, 10 s timeout), `Authorization: Bearer
  <token>` and `Content-Type: application/json` set once; freed and the link copy wiped when the
  session ends (`session_close`).
- `POST /api/orb/v1/session` {firmware, apps, freeKb, ask} → the prompt when `updates.apps` is
  non-empty (§1.3) → `GET /api/orb/v1/work` every 15 s + 0–1 s.
- The idle timer: 15 min, restarted by each delivery, paused through an update run.
- Ends on: the timer; the row pressed again; `end:true`; 401 (the record erased on the radio
  task, the row then reads `not linked to <host>`); three transport failures in a row; any
  reboot except the one an update run asks for (§1.4).
- A delivery (§9.4): an unknown kind → `failed` "this orb can't take that kind of delivery"; no
  card → "there is no card in the orb"; less free card space than the size + 64 KiB → "not
  enough room on the card" — all three without a fetch. Otherwise the bulk lane is taken (the
  LAN doors' own: a LAN upload meanwhile answers 409), the copy arc shown, and
  `GET /api/orb/v1/delivery/<id>` streams into the store door's own scratch
  (`orb_theme_upload_begin/data`) with a running mbedTLS sha256. Only a 200's body reaches the
  card (`dl_sink`); more bytes than `size`, a declared length that is not `size`, fewer bytes,
  or another hash → the scratch is deleted (`orb_theme_upload_cancel`) and the delivery is
  `failed` "the download was damaged". After the hash matched, and only then,
  `orb_theme_upload_end(overwrite)` files it and `orb_theme_post_bundle` stores it — the hub
  send's exact road — and the store job's own sentence (`orb_theme_try_why`) is the outcome.
  `POST /api/orb/v1/report` {delivery, holds}.
- The menu row shows `on - 14:59 left`, `off - press to start`, `updating: step 2 of 5`,
  `not linked to <host>`, or why the last session ended (`the site did not answer`,
  `the site refused it`).
- The glass: a `STUDIO` pill under the DEV badge's place while a session is up, `update 2/5`
  during an update run.

### 1.3 The update prompt (§9.5)

The prompt is the OS's knob confirm card (`orb_confirm_ask("UPDATES", …)`, K1-2):
*"weather v1.9.1, pomodoro v1.9.2. firmware v1.9.1 needs the cable (/setup). push: update now
turn: not now"* (≤ 160 printable ASCII, cut with "..." past it). Injected presses never reach the
card.

- **Not now** (a turn or a long press) → `report {declined: {firmware?, apps}}` and the session
  goes on.
- **No answer in 60 s** → nothing is reported; the next session asks again.
- **Update now** (a press) → the idle timer pauses; the card's free space is checked against the
  sum of the sizes (+ 64 KiB); `report {step:{x:1,n}}`; per app `GET /api/orb/v1/app/<id>` with the
  same streaming hash check into the **app door's** scratch, `orb_app_upload_end(overwrite)`, then
  `orb_app_install_post(slug, defer=true)` — the installer's own ladder, K1-3's signature check
  and ruling 56's version order untouched. Each result goes in one report with what comes next
  (`{app, step:{x+1,n}}`, or at the run's end, a failure included, `{app, step:null, holds}`), so a
  run of n apps costs 2n + 1 calls against the site's per-orb bucket. The first failure stops the
  run with its sentence; what landed stays; the session goes on. The carousel and the idle app
  are held still through the run (`input_router_page_activity`, the phone page's 60 s hold,
  refreshed at each step); nothing of the owner's rotation is changed, so it is "as it was"
  when the hold lapses.
- A firmware alone (no apps) asks nothing; the boot log and the session say it needs the cable.

### 1.4 The one restart

A code app copied with `defer` loads at the next boot (`orb_app_install_owed`). After the run,
if anything is owed, the orb restarts once (`orb_jobs_reboot_soon("site app update")`) and **the
session goes on after it**: the run marks one session owed in RTC memory
(`orb_studio_owe_session`, `RTC_NOINIT`), and the next boot opens it at its first lease — only
after a software restart (`esp_reset_reason() == ESP_RST_SW`), read once and cleared, so a power
cut forgets it. The same mark is how a setup boot's CLAIM-OK reaches the dial: the setup boot
reboots as soon as the claim ends, so it owes the session to the dial's boot instead of opening
one it would kill.

### 1.5 The check-in (§9.6)

`POST /api/orb/v1/checkin` on its own client (not kept), one call per turn: a 429/503 or a
transport failure moves the check-in that far on (the failure run lasting across the tries; a
third gives the day up) instead of holding the task. A 200's `updates` become the notice
(`weather v1.9.1 available (+1 more)`, or `firmware v1.9.1: use the cable (/setup)`) on the STUDIO
MODE page's fourth row; its press opens a session with `ask:true`. 401 unlinks as in §1.2.
Nothing is installed by a check-in.

## 2. Deviations from §9 (each the closest thing to the intent)

1. **The failure run.** "three transport failures in a row (15 s, 30 s, 60 s apart)" is built as:
   the call at its usual moment fails (the poll 15 s after the last), then it is made again 30 s
   later, then 60 s later; the third failure in a row ends the session. A transport failure is a
   missing status line (connect, TLS, timeout, no lease), a 1xx, a 3xx, or a 5xx other than 503.
   429/503 never count: they wait `Retry-After` (F3) and the idle timer still bounds them.
2. **Duplicate keys** are refused for every key the orb reads (top level and inside each
   delivery, update and firmware object). A duplicate of a key the orb ignores is ignored with
   it: it cannot change what the orb does.
3. **`kind`**: a kind that is not a string of `[a-z0-9_-]{1,16}` breaks the answer (ignored
   whole, F1); a well-formed kind other than `theme` is reported `failed` without a fetch (§9.4.2).
4. **All five delivery fields are required**, `overwrite` included; the session answer's app
   entries need all five of `id, slug, version, size, sha256`; the check-in's need `slug, version`.
5. **`poll` and `idle` in the session answer are not read**: the orb keeps 15 s and 15 min (§9.2's
   numbers). A later slice can start reading them without a contract change.
6. **The prompt** is the K1 confirm card (press = Update now, turn or long press = Not now), not a
   two-choice picker; an unanswered prompt (60 s) declines nothing.
7. **The carousel "pause"**: there is no pause in the OS; the phone page's rotation hold is used
   (§1.3). An owner turning the knob during a run still moves the dial.
8. **The token stays in RAM (PSRAM) for the life of the boot** (`orb_claim.c` `s_cur`): O1 read the
   record and wiped it; Studio Mode needs it on a PSRAM-stack task, and a flash read from a PSRAM
   stack is the cache-disabled abort, so the claim module keeps the copy it loaded (and the one a
   claim stores). It is read only through `orb_claim_link_get` and wiped by the 401 eraser.
9. **`holds`** goes with every delivery report and with the run's last report; the session body
   carries no themes (§3.1's keys). `themes` is cut to what fits the site's 4 KiB body (about 40
   ids of the usual length); when the card cannot be listed at that moment (a store or upload
   holds it) the report carries **no** `holds` rather than an empty list the precheck would
   believe.
10. **A delivery fetch answered 404** (expired, already reported) is dropped with no report: the
    site would answer the report 404 too.
11. **A fetch that broke mid-body** is fetched again at the next poll; a second break is reported
    `failed` "the download was damaged".
12. **4xx on the session open** (400/404/409/413/415) ends the session ("the site refused it"); on
    the work poll it is read as a broken answer (logged once a session) and the poll goes on.
13. **No lease** when a call is due counts as a transport failure (no call is attempted).
14. **`resets`** is the number of boots since the last answered check-in (an NVS byte bumped on the
    boot task, zeroed by the radio task after a check-in), capped at 255.
15. **Sentences** are cut to 120 bytes with control bytes as spaces and every non-ASCII byte as
    `?`; an empty one is "the orb gave no reason".
16. **Telemetry turns on only for a physical press** on the STUDIO MODE page (any press turns it
    off); an injected press (`/api/v1/control/knob`) cannot start sharing.
17. **"Check for updates"** is two rows: the daily check-in's switch (`check for updates: on`) and
    the notice row, which reads `check for updates now` when there is no notice and opens a
    session with `ask:true` either way.
18. **The `x-orb-sha256` header is not read**: the orb's expected hash is the one the work answer
    gave over its own token (§1 of the spec); the header would only repeat it.

## 3. The contract with the site's §3 (things the site half must match)

No field name differs from §3. What the orb's reading adds, for the site half and its fake orb:

- The orb sends its `firmware` stamp exactly as `esp_app_get_description()->version` (the same
  string the claim sent and the site accepted).
- `apps` carries only installed card apps whose slug passes `[a-z0-9_-]{1,32}` and version
  `v?<1-4 digits>.<1-4>.<1-4>`; any other is left out, never sent to earn a 400.
- Every answer is read only up to 8 KiB; a declared length over that stops the read (A_BAD).
- A `200` work answer with neither `end` nor `deliveries` is "nothing waits" (same as 204).
- `Retry-After` in HTTP-date form reads as absent (15 s), as `orb_https` already parses it.
- 204 is read with no `Content-Length` (esp_http_client answers 0 for an absent length); a bench
  step confirms the kept connection survives a 204 (§5 step 3).
- The update run's call pattern is `report{step 1}`, then per app `GET /app/<id>` +
  `report{app, step next|null[, holds]}`: 2n + 1 calls. With the per-orb bucket (3 burst, 1 per
  10 s) a run of 3 apps waits out two or three 429s (≈ 20–30 s); the orb honours each.

## 4. Measured

- **Flash** (`idf.py size`, a clean clone of each commit in `delegate-worker:gorb3`, the gate's
  build): `o3-delivery` 55359484 total image **2,735,267 B** against `o1-claim` 688ef95e's
  **2,710,659 B** — **+24,608 B** (the spec estimated 14–20 KB). By object: `orb_studio.c` 9,208 B
  of code, `orb_studio_core.c` 9,896 B, `orb_link_badge.c` 567 B; the menu page, the claim's
  reader/eraser, the net hooks and `orb_https_status` ~1.1 KB; strings the rest. The app slot is
  0x2C0000 = 2,883,584 B: **148,317 B free** unpadded. The padded `.bin` stays 0x2A0000 on both
  commits (`check_sizes.py`: 0x20000 = 131,072 B free), with 17,245 B left before its next
  64 KiB step.
- **Internal RAM:** DIRAM `.bss` **+240 B** (95,832 → 96,072): the mutex, the task's hooks and
  flags. Every buffer of the module is PSRAM (`EXT_RAM_BSS_ATTR`: PSRAM `.bss` +26,272 B, of it
  the 8 KiB answer buffer, the 4 KiB body buffer, the holds tables and the two update lists), the
  task's 12 KiB stack is PSRAM-allocated, and the theme listing is a PSRAM block freed per report.
  The task's TCB (~350 B) is the one internal allocation, made once at boot.
- **Host test:** `python3 tools/host_studio_test.py` — 287 checks; `--mutations` — 59 mutants,
  all killed. `tools/host_menu_test.py` (with its 147 mutations) walks the STUDIO MODE page.

## 5. Bench (greg's spare orb, after both halves are on test.theorb.studio)

Each step names what only the hardware shows. Console: `tools/capf.py <secs> <log> --no-reset`.

1. **Claim opens a session.** `/setup` a blank orb. After `CLAIM-OK` the setup boot logs
   `studio mode: one session is owed to the next boot`; the dial's boot logs
   `a session is owed`, then at the lease `studio mode: on`, `POST /api/orb/v1/session: 200`.
   Shows: the RTC mark surviving the setup boot's `esp_restart`, and the first handshake from a
   PSRAM stack in the dial's memory (read the `… B in … ms`).
2. **Nothing leaks.** `curl -s "http://<ip>/api/v1/status?full=1" | grep -c orbd.` → `0`; the
   console shows no `orbd.` (`grep -c orbd. <log>` → 0).
3. **The kept connection.** In a session, watch 5 polls: the 2nd–5th log `, kept connection` and
   `GET /api/orb/v1/work: 204`. Shows: TLS kept across 204s on the
   orb's memory (the one thing a host run cannot).
4. **A delivery from the studio.** Send Skeleton from the clock editor with this orb chosen: the
   copy arc runs, `delivery <id> installed`, the dial wears it, the send bar says `installed`.
   Shows: the store door fed from a download (3.5 MB at the radio's rate) and the store job's
   outcome. Then send the same design again: `installed` (the store door's KEPT).
5. **A refusal.** Send a flights theme to an orb without flights: the bar shows the orb's
   sentence. Shows the door's own refusal reaching the site.
6. **The prompt.** Put an older weather on the orb, publish a newer signed release, open Studio
   Mode: the UPDATES card on the glass. Turn → `not now`; next session no card; *check for
   updates now* → the card again; press → `update 1/1` on the pill, the app installs, the orb
   restarts once and logs `studio mode: on` after the boot. Shows the card, the pill, the app door
   fed from a download, and the owed session across the install's restart.
7. **The timer.** Leave a session alone: the row counts down from `on - 15:00 left`; at 0 the pill
   goes and the log says `15 minutes with nothing sent`. *End session* on `/me/orbs` ends it at
   the next poll (`the owner ended the session on the site`).
8. **Unlinked.** Release the orb on `/me/orbs` while in a session: the next poll logs `401`, the
   row reads `not linked to test.theorb.studio`, and after a reboot the boot log says
   `site link: not linked`. Shows the radio-task erase.
9. **The check-in.** (Optional, long: the first comes 1–25 h after boot.) The log says
   `check-in: weather v1.9.1 available` and the notice row shows it; with telemetry turned on by a
   hand on the row, the site's row for the day carries the four fields.

## 6. Owner questions

- **Q1** The flash cost is +24.6 KB against the spec's 14–20 KB estimate (148 KB unpadded left in
  the slot). Accept for v1.9.0, or trim (the menu page's and the glue's log sentences are the
  cheapest bytes)? Recommendation: accept; trim only if a later slice needs the room.
- **Q2** An update that ends in a restart resumes its session once after the reboot (RTC memory,
  §1.4), which §9.2 lists as O5's. Keep it (the owner pressed Update now inside a session they
  expect to continue), or end the session at the restart? Recommendation: keep.
- **Q3** Telemetry can be turned on only by a hand on the orb (§2 item 16). Keep, or let the
  settings page / Orb Manager turn it on too? Recommendation: keep for v1.9.0 (ruling 52's
  opt-in is the owner's own act).
