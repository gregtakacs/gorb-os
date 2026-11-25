# Erase progress on the glass: the clean-slate SD erase shows a moving bar

## Goal

BF31 for v1.9.2: after a full install the dial is black through the setup boot's SD-card erase;
it must instead show `Erasing the SD card…` with progress from the first moment (design rulings
2, 3; docs/specs/v192-fw-design.md §3). The knob-press boundary (R6) does not move.

## Read first

- `docs/specs/v192-fw-design.md` §3 — cause, plumbing shape, acceptance
- `docs/specs/v192-fw-1-boot-words.md` — this step paints its word id; step 1 lands first
- `main/sd/orb_sd.c` — `orb_sd_format_mounted()` (:699) and `orb_sd_format_unreadable()`
  (:738): the format call, the remount fallback, the sector-bounce comment naming the arena
- `main/sd/orb_sdw.c` — the boot step, the R6 fresh flag's use, today's total-less
  `orb_boot_overlay("erasing sd card", 0, 0, 0)` at :209
- `main/main.c` — `setup_boot()` and where the overlay first paints today (:274-282)

## Files owned

- modify: `main/sd/orb_sd.h`, `main/sd/orb_sd.c` — a progress callback argument on the format
  path (`orb_sd_format_mounted(void (*pct)(void*, uint32_t, uint32_t), void *ctx)`), counted on
  the diskio sector-write path against the FAT32 geometry estimate; when the estimate cannot be
  computed the callback is not invoked and the caller shows total 0 — the bar never lies
- modify: `main/sd/orb_sdw.c` — the thunk repainting the overlay at the 10 Hz rule, and the
  first-moment paint before the first slow call of the setup boot
- modify: `main/main.c` — `setup_boot()` paints `orb_boot_overlay_word(ORB_BOOT_READY)`-family
  first frame before NVS/SD work, if the boot-word step left it late
- create: `tools/host_sdw_erase_test.py` — the normalization thunk's suite
- modify: `tools/host_sdw_test.py` — new rows only if its caller-shape pin needs the callback
  argument (it pins orb_sdw as the format's only caller; keep that pin true)

## Contract

- Progress figures: `done` = sectors written by the format so far, `total` = sectors the FAT32
  geometry says the format will write (BS + 2×FAT + reserved cluster zero-fill), clamped so
  `done <= total` always; unknown total → `total = 0`, stage line + `NNs` tail only.
- The overlay is repainted at most every 100 ms (the overlay's own throttle rule) and always
  once at done==total.
- Stage text is step 1's word `orb.boot.erasing-sd-card`; this step passes it through
  `orb_boot_overlay_word(ORB_BOOT_ERASING_SD_CARD, done, total, 0)`.
- No new NVS/flag behavior: the R6 fresh-chip rule is untouched, and this step's diff must not
  appear in any press-gate code path.

## Behaviour and edge cases

- A format that fails mid-way (FR_DISK_ERR): the overlay shows the failure stage word and the
  boot continues as today; no frozen bar.
- The remount fallback branch (format ok, `esp_vfs_fat_info` fail): progress stops at the value
  it reached; the line after it is the normal setup-menu paint.
- A card swapped mid-erase (the CID guard of §sdw): refusal paints the refusal stage, not a bar.
- `orb_sd_format_unreadable()` (the interrupted-erase repair) gets the same thunk, same rules.

## Acceptance criteria

1. `python3 tools/host_sdw_erase_test.py` → green: normalization rows (done>total clamps,
   total 0 → percent 0 and no bar figures, a `uint32_t` sector counter at the largest card
   geometry, monotone never rewinding across callback reorder).
2. `python3 tools/host_sdw_test.py` → green, its only-caller pin intact.
3. `grep -n "orb_boot_overlay" main/sd/orb_sdw.c` → the stage call carries done/total figures
   (no `(0, 0, 0)` left on the erase line).
4. On-bench (record in the as-built note; NOT TESTED in the sandbox with the command that was
   missed): clean-slate cable install on a bench orb → `Erasing the SD card…` with a moving bar
   within 2 s of the format's first write, setup menu follows on the same screen; a menu-driven
   wipe still asks the knob press first (ruling 3); forged-fresh (bare `orbflash -mode wipe`)
   still refuses the press-free erase (R6 rows of v1.9.1 stay green).
5. `make check-sandbox` → green apart from its named skips.

## Out of scope

- BF29 fold/word mechanics (step 1), the menu row (step 6), report traffic (steps 3–5).
- Do not modify `main/net/orb_studio*`, `tools/orb-manager/**`.

## Notes

- The bar-vs-ring deviation note in `orb_boot_overlay.c` is the precedent for honest geometry on
  this screen; the sector estimate may be conservative (bar finishes early is allowed, a bar
  that stalls or rewinds is not).
- If you need a tool or library the image lacks, stop and ask under QUESTIONS; never vendor or
  download it at runtime as a workaround.
