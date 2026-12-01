# wm-2: the safe switch on the orb (W1): try a network, keep it only on a lease, else go back

## Goal

Slice WM (`docs/specs/wm-design.md`), W1's firmware. A new pure C core `main/net/orb_wtry.c` / `.h`
holds the try's state machine of §1.2–§1.3. `main/net/orb_net.c` makes `POST /api/v1/wifi/join` and
serial `PROV` on a running orb a try, adds `GET /api/v1/wifi/try` and serial `TRY`, refuses a scan
or a second try while one runs, re-applies the stored network when a try fails, never posts the
rescue during a try, and raises the "moved" flag for the glass (wm-3). Today, a join on a running
orb that the new network refuses keeps retrying the new network until the rescue reboots the orb
into its hotspot; after this step it is back on its old network within about 30 seconds.

## Read first

- `docs/specs/wm-design.md` §1, §2.4, §2.5, §8 (the try rows) — this step's contract.
- `main/net/orb_scan_core.c` / `.h` and `tools/host_scan_test.py` — the pattern: a pure decision
  core compiled with gcc and driven by a host suite, the glue linted by text pins.
- `main/net/orb_net.c`:
  - ~179–183 the retry constants; ~233–252 the `NET_CMD_*` enum; ~255–260 the timers;
    ~267–284 `s_sta_up`, `s_joining`, `s_boot_connect_live`; ~353–364 `s_setup_boot`,
    `s_creds_stored`, `s_assoc_fails`;
  - ~405–455 `json_find`, `json_str`; ~1084–1180 `net_msg_t`, `net_post`, `net_post_join`, the
    pending pair (`pend_set`, `pend_clear`, `lease_verifies_creds`), `creds_commit`;
  - ~1220–1250 `net_factory_reset`; ~1877–2121 `net_task_loop` (`NET_CMD_JOIN`,
    `NET_CMD_STORE_CREDS`, `NET_CMD_RESCUE`); ~2128–2153 `reason_name`;
    ~2194–2296 `sta_leave_is_self_inflicted` and `on_wifi` (`STA_DISCONNECTED`, the rescue post at
    ~2292); ~2502–2565 `on_ip`;
  - ~5378–5425 the serial `PROV` verb (and how other verbs are matched and answered);
  - ~5838–5881 `h_wifi_scan`; ~5883–6047 `h_wifi_join`; ~10712–10739 `net_apply_sta_config`;
  - ~11040–11080 the URI table; ~11330–11345 the boot's credential read; the disabled-network
    stubs at the end of the file.
- `main/net/orb_auth.c` ~272–357 `ROUTES[]`; `tools/host_auth_gate_test.py` (its route checks);
  `tools/host_err_words_test.py` (every coded literal needs `orb.err.<code>`).
- `main/CMakeLists.txt` ~161 (where `orb_scan_core.c` is listed).
- `tools/orb-manager/internal/orbauth/orbauth.go` ~730–760 (the Go route table).

## Files owned

- create: `main/net/orb_wtry.c`, `main/net/orb_wtry.h` — the try core
- create: `tools/host_wifi_try_test.py` — the core's suite, the glue's text pins, mutations
- modify: `main/CMakeLists.txt` — list `net/orb_wtry.c`
- modify: `main/net/orb_net.c`, `main/net/orb_net.h` — the glue, `GET /api/v1/wifi/try`, serial `TRY`, `orb_net_wifi_moved_take`
- modify: `main/net/orb_auth.c` — the `ROUTES[]` row GET `/api/v1/wifi/try` → `ORB_AUTH_WIFI`
- modify: `main/net/words.en.json` — `orb.err.wifi_trying`, `orb.err.pass_rejected`
- modify: `tools/host_auth_gate_test.py`, `tools/host_auth_test.py` — the new route's class
- modify: `tools/orb-manager/internal/orbauth/orbauth.go` — the route row only
- modify: `tools/orb-manager/internal/orbauth/orbauth_test.go`, `tools/orb-manager/internal/orbfake/auth_test.go`, `tools/orb-manager/device_contract_test.go` — only the guards that pin the Go refusal table, the design docs it reads (add `wm-design.md`) and the device route set, for this step's new rows

## Contract

### The core (`orb_wtry.h` exactly as `wm-design.md` §1.3)

- `orb_wtry_creds_why(ssid, pass)`: NULL, `"ssid_required"` or `"pass_rejected"` by §1.3's rule
  (NULL pointers count as empty).
- `orb_wtry_start`: -1 when busy; else records ssid/from (each cut to 32 bytes, NUL-ended),
  `t0`, zeroes `refusals`, `ip`, `why`, the flags, state `TRYING`, returns `DO_APPLY_NEW`.
- `orb_wtry_refused(why, self_inflicted)`: only in `TRYING` and only when not self-inflicted it
  counts; the `ORB_WTRY_REFUSALS`th count → `RETURNING`, `why` copied (≤ 23 bytes), `old_owed`,
  returns `DO_APPLY_OLD`. Elsewhere `DO_NOTHING`.
- `orb_wtry_tick(now)`: `TRYING` and `now - t0 >= ORB_WTRY_LIMIT_MS` → `RETURNING`, why
  `"no-answer"`, `old_owed`, `DO_APPLY_OLD`. Elsewhere `DO_NOTHING`.
- `orb_wtry_old_due`: true exactly once per entry into `RETURNING` (sets `old_applied`), false in
  every other state.
- `orb_wtry_lease(ip)`: `TRYING`, or `RETURNING` with `!old_applied` → `JOINED`, `ip`, `moved`,
  `DO_COMMIT`. `RETURNING` with `old_applied` → `BACK`, `ip`, `DO_NOTHING`. Elsewhere `DO_NOTHING`
  (an ordinary reconnect).
- `orb_wtry_moved_take`: true once after `JOINED` with its ip.
- `orb_wtry_json`: §1.1's five shapes exactly (key order as written there), `left_s` =
  ceil((LIMIT − elapsed)/1000) clamped to 0..30; SSIDs escaped per §1.1. Returns the length, or -1
  (out empty) when cap is too small.

### The glue (`orb_net.c`)

- State: one `static orb_wtry_t s_wtry` and a FreeRTOS mutex created where the other mutexes are;
  a RAM mirror `s_creds_ssid[NET_SSID_MAX + 1]` of `storage`'s `ssid`, set by the boot's read, by
  `creds_commit`, and emptied by `net_factory_reset` (which also re-inits `s_wtry`).
- `h_wifi_join`: after the body is read and `ssid` parsed —
  - setup boot: today's flow, plus §1.1's `pass_rejected` when `pass` is present (`json_find`
    finds it, its value is not `""`) and `json_str` refuses it;
  - running orb: `pass` as above (present-but-unreadable → `pass_rejected`), then
    `orb_wtry_creds_why`, then tz/name checks as today, then under the mutex `orb_wtry_start`
    (busy → 409 `wifi_trying` literal, §2.4's sentence), then tz/name applied as today, `s_assoc_fails
    = 0`, the 200 `{"state":"trying","ssid":…,"from":…,"limit_s":30}` (its SSIDs escaped by one
    helper in the core, `size_t orb_wtry_esc(char *dst, size_t cap, const char *src)`, which
    `orb_wtry_json` uses too), the 250 ms flush, then `net_post_join`. Arm a one-shot `s_wtry_timer` for
    `ORB_WTRY_LIMIT_MS` that posts `NET_CMD_WTRY_TICK`.
- `h_wifi_scan`: first thing, `orb_wtry_busy` → 409 `wifi_trying` literal; nothing armed.
- New `GET /api/v1/wifi/try` handler `h_wifi_try`: `orb_wtry_json` under the mutex, 200,
  `application/json`, `Cache-Control: no-store`.
- `NET_CMD_WTRY_TICK` (append to the enum): `orb_wtry_tick`; on `DO_APPLY_OLD` run the old apply.
  `NET_CMD_WTRY_OLD` (append): the old apply. **The old apply** (radio task only): under the mutex
  `orb_wtry_old_due`; if true, `pend_clear()`, `s_joining = false`, `s_assoc_fails = 0`,
  `s_retry_pending = false`, read `ssid`/`pass` from `s_nvs`, `net_apply_sta_config` them and arm
  the retry timer as `NET_CMD_JOIN` does. The password buffer is wiped after use.
- `on_wifi` `STA_DISCONNECTED`: when not a setup boot, `orb_wtry_refused(name-or-code-<n>,
  sta_leave_is_self_inflicted(reason))`; `DO_APPLY_OLD` → `net_post(NET_CMD_WTRY_OLD, 0)`. The
  rescue post gains `&& !orb_wtry_busy(&s_wtry)` (read under the mutex).
- `on_ip`: when not a setup boot, `d = orb_wtry_lease(&s_wtry, s_ip, now)` and
  `store_creds = (d == ORB_WTRY_DO_COMMIT) && s_pend_valid`; a setup boot keeps
  `lease_verifies_creds(s_pend_valid, answers_a_join)` exactly. Stop `s_wtry_timer` on `DO_COMMIT`.
- Every state change prints `WIFI-TRY <json>` once (`ESP_LOGI`), from the task that made it.
- Serial `PROV` on a running orb: `orb_wtry_creds_why` (refused → `PROV-NAK pass` /
  `PROV-NAK ssid`), then `orb_wtry_start` (busy → `PROV-NAK trying`), then today's `PROV-ACK`, the
  timer, `net_post_join`. A setup boot: today's verb unchanged.
- Serial `TRY` (exactly the three letters, no operand): `TRY-STATE <json>`.
- `orb_net.h`: `bool orb_net_wifi_moved_take(char ip[16]);` (`orb_wtry_moved_take` under the mutex;
  disabled-network stub `false`).
- `ROUTES[]` row GET `/api/v1/wifi/try` → `ORB_AUTH_WIFI`; URI row; Go table row (`ClassWifi`).

## Behaviour and edge cases (tests in `tools/host_wifi_try_test.py`)

Core, compiled with gcc behind a small verb driver (imitate `host_scan_test.py`):
- refused twice (not self-inflicted) → `returning` with the second why, `old_due` once, lease →
  `back` with the old address, JSON exact; a self-inflicted leave never counts.
- one refusal then a lease → `joined`, `DO_COMMIT`, `moved_take` true once.
- no lease for 29 999 ms → still `trying`; at 30 000 → `returning`, why `no-answer`.
- lease after the limit but before `old_due` was taken → `joined`, and `old_due` is then false.
- start while `trying` or `returning` → -1, the first try untouched; start after `joined` / `back`
  → a new try.
- creds rule: SSID 0 and 33 bytes, a 0x1f byte, a 0x7f byte → `ssid_required`; password 7 and 65
  bytes, 64 non-hex, 64 hex (ok), 8 and 63 printable (ok), a control byte → as §1.3.
- JSON: an SSID with `"`, `\` and a 0x01 byte is escaped/dropped; a cap one byte short → -1.
Glue text pins (read `orb_net.c` as text, as `host_scan_test.py` lints its glue):
- the rescue post carries `!orb_wtry_busy`; `h_wifi_scan` checks `orb_wtry_busy` before it arms
  anything; `h_wifi_join`'s running branch calls `orb_wtry_creds_why` and `orb_wtry_start` before
  `net_post_join`; `on_ip`'s non-setup commit is the core's `DO_COMMIT`; the old apply is gated on
  `orb_wtry_old_due`; the serial `PROV` checks busy; no `ESP_LOG` line prints `pass`.
- `--mutations` (each must fail the suite): the refusal limit off by one; self-inflicted counted;
  the limit check `>` vs `>=` flipped to never; `old_due` true twice; the rescue gate removed; the
  scan refusal removed; the commit made on any lease.

## Acceptance criteria

1. `python3 tools/host_wifi_try_test.py | tail -2` → all passed.
2. `python3 tools/host_wifi_try_test.py --mutations | tail -2` → every mutation caught.
3. `python3 tools/host_auth_test.py | tail -2`, `python3 tools/host_auth_gate_test.py | tail -2`,
   `python3 tools/host_err_words_test.py | tail -1`, `python3 tools/host_scan_test.py | tail -1`,
   `python3 tools/host_captive_routes_test.py | tail -1` → pass.
4. `cd tools/orb-manager && go test ./internal/orbauth/ ./internal/orbfake/` → ok.
5. `make check-sandbox` → green apart from its named skips (the firmware builds, the stack budget holds).

## Out of scope

- The glass card (wm-3), the page (wm-5), orbfake's try (wm-4), Orb Manager (wm-6).
- No change to the setup boot's join other than the overlong-password refusal; no change to
  `/api/v1/reprov`, the hotspot, the scan core (`orb_scan_core.c`), or the boot's own join.
- Do not modify: `main/menu/`, `main/input/`, `main/net/settings.html`, `main/net/setup.html`.

## Notes

- While you work, run only this step's own tests; run the verify command once at the end of the round, and again only after a fix.
- `on_ip` and `on_wifi` run on the default event loop: they may take the mutex and post, never
  call the driver. Only the radio task calls `net_apply_sta_config`.
- `s_nvs` reads are fine on the radio task (internal stack); never read the password on the httpd
  task.
- The JSON of a try carries SSIDs only, never a password.
- If you need a tool or library the image lacks, stop and ask under QUESTIONS; never vendor or
  download it at runtime as a workaround.
