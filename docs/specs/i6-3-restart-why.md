# A flash erase is not a frozen glass, and every software restart says who asked for it

## Goal

Bench finding F8, item 1 (integration-16cdceba on Bronze, 2026-11-19): one software restart
(`rst_name: sw`) about 7 s after an unsigned-image refusal, during the next upload; not reproduced
on a retry. `rst_name: sw` means `esp_restart()` ran — not a watchdog (`task_wdt`/`int_wdt`) and
not a panic (`panic`). Twelve call sites in `main/` call it, and nothing records which one did.

The lead's reading of the code found one site that fits the bench: the display-stall self-heal in
`main/input/input_router.c` `switch_window_close()` (~145–220). Every OTA upload parks the glass
(`orb_theme_upload_park`, main/art/orb_theme.c ~1924: a switch to the home row) and an unpark
switches back (each switch opens the heal's 1.5 s window), and `h_ota_body`'s `esp_ota_begin`
(main/net/orb_net.c ~5495) then erases about 1.3 MB **with the flash cache disabled**, starving
the LVGL task for seconds. The heal excuses a silent glass only while the card lock was used in the
last 5 s or while the display's DMA ring is lent; the OTA path touches neither (the band buffer is
lent only when internal DMA RAM is short, which is why it would not trip every time). With frames
already drawn and the card idle, the heal calls `esp_restart()` — mid-erase of the next upload.
`h_ota` already brackets the whole upload with `orb_io_heavy_begin/end` (orb_net.c ~5619), the
signal `orb_io_window.h` exists to give "code that judges itself by the wall clock"; the heal never
asks it.

This step (a) makes the heal honour that bracket, and (b) because a reading is not a proof, makes
every software restart leave its reason, and the OTA door its last stage, in RTC memory that a
software reset keeps, printed at boot, so the next occurrence names itself.

## Read first

- `main/input/input_router.c` ~110–220 (`s_sw_*`, `SW_WINDOW_MS`, `SW_CARD_QUIET_MS`,
  `switch_window_close`) and ~295–320 (where a window opens).
- `main/util/orb_io_window.h` / `.c` (`orb_io_heavy_now`, `orb_io_heavy_gen`).
- `main/util/orb_panic.c` / `.h` — the RTC_NOINIT record pattern (magic, checksum, validated at
  boot) to imitate; `main/main.c` ~150–170 (`orb_panic_boot` is called first thing).
- Every `esp_restart()` call in `main/`: `git grep -n 'esp_restart()' -- main` (orb_jobs.c
  `reboot_fire`; input_router.c heal; orb_net.c setup-done, rescue, sojourn, serial MODE and RESET,
  `reboot_timer_cb`, `reprov_timer_cb`, `factory_restart_cb` and the two factory fallbacks).
- `main/net/orb_net.c` `h_ota_body` (~5366–5610).
- `main/CMakeLists.txt` ~155–165 (the util sources list).
- `tools/host_app_upload_test.py` — the lift-verbatim harness style.

## Files owned

- modify: `main/input/input_router.c` — the heal's excuse
- create: `main/util/orb_restart.c`, `main/util/orb_restart.h` — the restart note and the OTA stage
- modify: `main/CMakeLists.txt` — add `util/orb_restart.c`
- modify: `main/main.c` — print the note at boot
- modify: `main/net/orb_net.c` — a note before each `esp_restart()`; OTA stages in `h_ota_body`
- modify: `main/app/orb_jobs.c` — a note in `reboot_fire` and `orb_jobs_reboot_soon`'s reason
- create: `tools/host_switch_heal_test.py` — behavioural test of the heal
- create: `tools/host_restart_note_test.py` — behavioural test of the note, plus the call-site lint

## Contract

### 1. The heal (`input_router.c`)

- A silent window is excused, exactly like the card lock and the DMA loan already excuse it, when
  `orb_io_heavy_now()` is true, or when `orb_io_heavy_gen()` moved since the window opened (a
  transfer began, and maybe ended, inside it). Store the generation when a window opens (beside
  `s_sw_open_us`). Excused means: re-arm the window, log the existing "waiting" line once — the
  same branch the card takes; name the transfer in that line's text ("a large transfer").
- Everything else stays: the 1.5 s window, the 5 s card quiet, the `f > 0` fuse, the lock-held
  refusal, and the restart itself for a genuinely unexplained stall.

### 2. The restart note (`orb_restart.h`)

```c
/* Record why this restart happens, just before esp_restart(). why is copied (truncated to 47
 * chars, non-printables as '?'). Callable from any task and from an esp_timer callback. */
void orb_restart_note(const char *why);

/* The OTA door's stage, kept for the boot after a restart: stage is a short word
 * ("receiving", "asking", "erasing", "writing", "verifying", "refused", "staged", "aborted"),
 * done/total in bytes. Cheap: plain stores to RTC memory, no lock, no log. */
void orb_restart_ota_stage(const char *stage, uint32_t done, uint32_t total);

/* Validate the RTC record (magic + checksum, as orb_panic.c), log ONE line describing the
 * last restart, then clear the note so it is never reported twice. Called once in app_main,
 * after orb_panic_boot(). rst is esp_reset_reason() as an int. */
void orb_restart_boot(int rst);

/* The line orb_restart_boot logged ("" when none), kept for the rest of this boot, for the
 * log door (step i6-4). */
const char *orb_restart_last(void);
```

- Storage: one `RTC_NOINIT_ATTR` struct: magic `"ORBR"`, `why[48]`, `up_ms` at the note,
  `ota_stage[12]`, `ota_done`, `ota_total`, `ota_up_ms`, checksum. Validated and cleared exactly
  like `orb_panic.c`'s record; a cold power-on (garbage) reads as "no note". The kept line for
  `orb_restart_last` is a small static (≤ 160 B) — put it in PSRAM with `EXT_RAM_BSS_ATTR`
  (`esp_attr.h`; define it empty on the host build as orb_app_install.c does).
- The boot line, at `ESP_LOGW` when the reset reason is software (`ESP_RST_SW` = 3), else
  `ESP_LOGI`: `last restart: <why> (at +<s>.<ms>s)` and, when an OTA stage is recorded,
  `; ota was <stage> <done>/<total> B (at +<s>s)`. With no note and a software reset:
  `last restart: software, reason not recorded`. With no note and another reset: nothing.
- The OTA stage is cleared by `h_ota_body` when it ends cleanly (refusals and `staged` record
  their final stage and keep it — the point is the last thing the door did before a restart).
- **Call sites:** every `esp_restart()` in `main/` is preceded (within the 3 lines before it) by
  `orb_restart_note("<site>")` with a distinct, honest reason, e.g. `"display stall heal: <screen>"`
  (use `s_sw_name`), `"reboot requested (POST /api/v1/reboot)"`, `"orb_jobs: <why>"` (the reason
  `orb_jobs_reboot_soon` was given — keep it in a static the timer reads), `"setup done"`,
  `"rescue: stored network refused"`, `"provisioning sojourn expired"`, `"serial MODE"`,
  `"serial RESET ALL"`, `"reprovision requested"`, `"factory reset"`.
- **OTA stages** in `h_ota_body`: `receiving` once busy is taken; `asking` before
  `orb_confirm_ask`; `erasing` before `esp_ota_begin`; `writing` with progress after each
  `esp_ota_write` (stores only); `verifying` before `orb_sig_fw_check`; `refused` (total = clen) on
  every refusal after busy was taken; `staged` on success; `aborted` when the client vanished.

## Behaviour and edge cases

- The heal never restarts while `h_ota`'s bracket is open or opened during the window; a real stall
  with no transfer still heals, as before.
- No new key in `/api/v1/status` (`tools/host_dev_mode_test.py` pins its frames); the note is a
  boot log line now and is shown by `/api/v1/log` in step i6-4.
- No new internal `.bss` beyond a few words: RTC memory and PSRAM only.

## The host tests

`tools/host_switch_heal_test.py` lifts `switch_window_close` and the statics/defines it uses
verbatim from `input_router.c` (dying by name if they move), with shims for
`display_bench_snapshot`, `orb_sd_lock_idle_ms`, `orb_sd_lock_held_ms`, `display_dma_lent`,
`orb_io_heavy_now`, `orb_io_heavy_gen`, `orb_restart_note` (records), `orb_svc_note_clean_reboot`,
`esp_restart` (counts, returns), `ESP_LOG*`, and drives a fake clock. Cases: (1) frames frozen past
the window, card idle 6 s, no transfer, f > 0 → one restart (the heal kept); (2) the same with the
heavy bracket open → no restart, window re-armed; (3) a bracket that began and ended inside the
window (generation moved) → no restart; (4) card lock used 1 s ago → no restart (existing excuse);
(5) f == 0 → no restart; (6) a frame committed → window closes, no restart. Against the pre-fix
tree case 2 must FAIL (`--root`). `--mutations`: the heavy-now excuse removed (2); the generation
excuse removed (3); the card excuse removed (4).

`tools/host_restart_note_test.py` compiles `orb_restart.c` on the host (with `RTC_NOINIT_ATTR`
and `EXT_RAM_BSS_ATTR` empty, `ESP_LOG*` captured) and checks: a note survives a simulated
"reset" (keep the struct, re-run boot) and is logged once with its why and the OTA stage; a second
boot logs nothing; a garbage record (random bytes) reads as none; truncation and non-printables;
`rst == 3` with no note logs the "not recorded" line. Plus a lint over `main/`: every
`esp_restart()` call has an `orb_restart_note(` within the 3 lines before it, and the reasons are
pairwise distinct (`--root` against the pre-fix tree fails this lint).

## Acceptance criteria

1. `python3 tools/host_switch_heal_test.py` and `--mutations` → pass / every mutant caught.
2. `T=$(mktemp -d); git archive d052b5ed | tar -x -C "$T"; python3 tools/host_switch_heal_test.py --root "$T"` → non-zero, case 2 FAIL.
3. `python3 tools/host_restart_note_test.py` → pass; with `--root` on the pre-fix tree → non-zero (the lint).
4. `python3 tools/host_menu_test.py | tail -2` and `python3 tools/host_confirm_test.py | tail -1` → pass, unmodified.
5. `bash docs/specs/i6-gate.sh` → `i6-gate: green`.

## Out of scope

- Do not change what any restart does or when (only add the note before it), the OTA door's
  replies or order, the install door, the upload park, the log ring, `/api/v1/status`.
- Do not modify: `main/app/orb_app_install.c`, `main/app/orb_app_install.h`, `tools/orb-manager/`,
  `tools/host_menu_test.py`, `tools/host_confirm_test.py`, `tools/host_dev_mode_test.py`,
  `docs/specs/i6-gate.sh`, `docs/specs/i4-dram-check.sh`.

## Notes

- If reading the code while doing this shows a second plausible `sw` source on the refusal path,
  do not fix it blind: describe it under NOTES in your report.
