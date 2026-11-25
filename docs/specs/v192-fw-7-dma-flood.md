# Stop the fall-through flood: per-source coalescing on the sd_dma log

## Goal

The v1.9.1 bench soak watched 12,057 `fell through (arena busy|too big)` lines in 52 minutes
while nothing was actually failing (design §8). Find the loop, prove what it is, and make the
log say it once per source per minute while keeping every count honest.

## Read first

- `docs/specs/v192-fw-design.md` §8 — the diagnosis, the coalescing rule, acceptance
- `main/sd/orb_sd_dma.c` — the wrap functions (`__wrap_heap_caps_*`, :180-216), `for_arena()`
  (:128), `fell_through()` (:138), `too_big_fall()` (:150), `s_falls` and the readout it feeds
- `main/display/display.c` — the tile ring: `ring_refund()` (:768-785, two 18,640 B
  INTERNAL|DMA asks), `dma_dirty_bands_locked()`'s refund retry (:1042-1046), the loan block
  comment (:1023+), the SPI bounce note (:1586)
- `main/sd/orb_sd.c` — the borrow/return pair that re-funds the ring around card work (:846, :854)
- `main/display/orb_boot_overlay.c` — the overlay's own borrow/return (:284-313): a legitimate
  low-frequency caller, useful as a control in the bench watch

## Files owned

- modify: `main/sd/orb_sd_dma.c` — `fell_through()` grows per-source coalescing: first
  occurrence of a (task-name, size-bucket) pair logs verbatim, later ones within 60 s only
  bump a counter, and the summary line prints `N more from "X" (too big|arena busy)` when the
  window closes; `s_falls` keeps counting every fall exactly as today
- modify: `main/sd/orb_sd_dma.h` — the stats getter grows the per-source table (it already
  feeds the log door; follow the existing getter's shape, no new door)
- modify: `main/net/orb_net.c` — only the `# sd:` readout line (the `# net:` family, :8020) if
  the stats struct grows fields it prints
- create: `tools/host_sd_dma_fall_test.py` — the coalescer extracted as a pure function
  (`orb_sd_dma_fall_note(task, size, now_us, &out_line)` → log / swallow / summarize) is what
  the host compiles, same idiom as the rest of the wrap's extraction (no `host_sd_dma_*` suite
  exists today; this is the first)
- modify: `main/display/display.c` — only if the bench watch (below) shows the ring's refund
  is not the whole story: named fix only, no refactor; out-of-scope changes here stop the step

## Contract

- The line text for a first occurrence is unchanged (`%u B from "%s" fell through (%s)`) so
  anything parsing today's captures still sees today's shape; the summary line is new and
  greppable (`fell through: %u more from "%s" (%s) in %us`).
- Buckets: exact task name + one of two size buckets (`too big` > 4096, `arena busy` ≤ 4096).
  At most 8 live sources remembered, oldest-evicted; the counts of evicted sources fold into
  the totals, never vanish.
- `dma_falls` (the existing total the log door already reports) does not move by even one.
- ISR-context callers are still passed through unlogged (today's rule, `fell_through`'s cache
  check and `!xPortInIsrContext()` guards unchanged).
- 60 s window and the 8-source cap are `#define`s at the top of the file with the other two.

## Behaviour and edge cases

- A new source appearing mid-window gets its own verbatim line (it is new information).
- Two callers with the same task name share a source row: correct — the name is the key.
- Counter wrap: counts are `uint32_t`, saturating; a saturated row prints `9999+`-style once.
- Time base is `esp_timer_get_time()`; a clock that reads backward (it cannot, monotonic) —
  the window resets to "now" defensively rather than going silent forever.

## Acceptance criteria

1. Host suite green: coalescer rows (first-verbatim, swallow-inside-window, summarize-at-close,
   new-mid-window, evict-and-fold, saturate) — run via `python3 tools/host_sd_dma*.py`.
2. `make check-host` → green (ordinary step: verify ends `make check-host`).
3. On a bench (record the two numbers in the step's as-built note; NOT TESTED from the sandbox
   with the run it names): a 10-minute clock-face watch on a linked orb after a weather update
   → the capture holds at most one verbatim + one summary per source-minute for the display/
   sd task pair, while `curl :port/api/v1/log`'s `# sd:` line shows the same `dma_falls`
   delta the old build's line count implied.
4. The loop is named in the as-built note with its call sites (the design's suspects: the
   loan/return cycle re-funding two 18,640 B tiles around every card op, and the SPI master's
   bounce on PSRAM-direct paths).

## Out of scope

- No ring-size, TILE_BUFS, MAX_ASK or arena-size change; no PSAM conversion of the tile ring
  (a design question — §8 leaves it open; this step's promise is a legible log, not new
  fragmentation math).
- Do not touch the overlay, orb_net beyond its `# sd:` readout line, or the hub.

## Notes

- The current comment at :148-151 says large DMA asks are counted "with the rest" on purpose;
  keep the counting philosophy, fix only the shouting. Update that comment to say so.
- If you need a tool or library the image lacks, stop and ask under QUESTIONS; never vendor or
  download it at runtime as a workaround.
