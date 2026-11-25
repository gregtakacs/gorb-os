# v1.9.2 firmware design: the bench findings round (fw area)

Source: the owner's v1.9.2 fix list (`v192-scope-source.md`, the log since the v1.9.1 cut at
`21441c72`). This design covers the **firmware and release-side half** of the items assigned to
the `fw` area; the site (`orb-os-net`) half of BF33, BF38, the editor findings and the account
page are not here. Style and the shared wire-contract idiom follow
`docs/specs/bf-v191-bench-fixes-firmware.md`; everything below is written against the tree at
`21441c72`, and every file:line cited was read there.

This is a design document: no product code here. The steps it plans are
`docs/specs/v192-fw-1-boot-words.md` through `docs/specs/v192-fw-8-hub-pairing-erase.md`,
chained by `docs/specs/v192-fw-chain.json`.

## 0. Owner rulings (binding, quoted from the source)

Each ruling is quoted word for word and given a number the step specs reuse. Rulings from the
v1.9.1 round that already stand (`R1…R8` of `bf-v191-bench-fixes-firmware.md`) still stand.

1. **BF26 — the erase never leaves an empty chip.** "greg's intent (BF4): erase should leave the
   'lonely' / 'I used to be an orb' firmware, not an empty chip. My mistake: I designed (b) as a
   bare erase. Fix: erase = full erase then flash the lonely image; never leave an empty chip."
2. **BF31 — the erase shows on the glass.** "the blank stretch was the clean-slate SD-card erase.
   Fix: show 'Erasing the SD card…' (with progress) on the glass during it." And the wider BF31:
   "show something on the glass from the first moment (boot splash / 'starting up' before the
   long first-boot work: NVS format, SD card, assets)".
3. **R6 stands (from the v1.9.1 round, restated by the owner):** "clean-slate install erases the
   SD card WITHOUT a knob press (only in the setup boot right after a clean-slate install over the
   cable); every other SD erase keeps the press." Step 2 must not move this boundary.
4. **R8 stands:** "a linked orb sends telemetry REGARDLESS of 'Check for updates': it still dials
   in once a day; that setting only stops the automatic update notice." Steps 3–5 build on the
   daily check-in this rules in.
5. **BF36 — linking always opens the standard window.** "linking an orb (cable claim, Wi-Fi link,
   or the glass 'Link this orb?' press) starts the STANDARD 15-minute Studio Mode window, not
   45 s; Done/Link pages say 'Studio Mode is on for 15 minutes; send a design now'."
6. **BF37 — the major menu item.** "a MAJOR menu item beside 'phone connect' (not buried in
   Settings), with two states and their own icons + flows: UNLINKED orb -> 'Link to account'
   (shows the code + QR, today's LINK TO ACCOUNT flow); LINKED orb -> 'Studio Mode' (one press:
   turns on the 15-min window, green pill, returns to the last active app). ... icons are visual
   design work (Claude, not the local worker)."
7. **D.4 — a send stores, it does not switch** (bench line, binding for this round): "a Flights
   design sent while on the clock SWITCHED the glass to Flights (should store, not show); the
   site's report was honest."
8. **D-queued — a queued send must leave 'Queued' when it lands** (bench line): "a send made
   while Studio Mode was off stays 'Queued' in the editor after it landed and shows."
9. **BF35 / D.5 — the site's picture of the holdings is wrong** (bench lines): "'Holds 0 apps' is
   wrong while the clock is installed -> holdings report/refresh after the seed (BF20) not
   reaching the site", and D.5: "/me/orbs '0 apps' vs 7 on the orb; /setup cards disagree
   (0 themes / 4 themes / 11 apps)".
10. **B-wording — a refused pairing says the true sentence** (bench line): "Orb Manager's
    refused-pairing wording says 'Pairing needed … the orb may be mid-boot' (should be 'This orb
    no longer knows this computer: pair again') and floods '5 of 5 sessions open' while refused."

## 1. The shared wire contract (v1.9.2)

Lines the site round (`orb-os-net`) and this firmware round both code against. Same idiom as §1
of the v1.9.1 contract.

### 1.1 Device doors (orb ↔ `/api/orb/v1/*`)

- `POST /api/orb/v1/report` — **v1.9.2:** a report may now arrive more than once for one `dl_id`
  (the firmware journals an unacked delivery report and resends it: step 4). The site must treat
  a repeated report for a `dl_id` it already answered for this session as idempotent: answer
  `ok`, move nothing. The report body shape is unchanged: `holds` always carries both `themes`
  and `apps` when present (**v1.9.2 fix: the check-in body carries `themes` too**, step 3).
- `worn` in the report — **v1.9.2:** the `wornWhy` word set gains `"store-only"`: a theme/app
  delivery that installed and deliberately did not switch (step 5). Full set: `no-app`,
  `app-refused`, `card-held`, `overtaken`, `glass-held`, `timeout`, `app-held`, `store-only`.
  A studio send on a linked orb always answers `worn:false, wornWhy:"store-only"` in v1.9.2;
  the words the site shows for it must say *saved*, never *failed*.
- Studio Mode window — **v1.9.2:** every link path (cable claim, Wi-Fi link, glass press) opens
  the **standard 15-minute** session (`ORB_STUDIO_IDLE_US`, already 15 min at
  `main/net/orb_studio_core.h:44`). The site's claim window must carry `window: 900` in the claim
  answer; the 45 s claim window is gone. (Firmware never had a 45 s window — BF36's 45 s was the
  site's claim TTL; the contract row is what keeps the two from drifting again.)
- `ORB-INFO` serial line — **v1.9.2:** `themes=` counts installed shelf themes, `apps=` counts
  installed apps, both from the same reader the report uses (step 3), so bench and site agree.

### 1.2 Hub doors (site/desktop ↔ hub `/api/*`)

- The hub offers **one** end-of-orb-life door: `POST /api/lonely` (whole-chip erase + lonely
  image + NVS/storage region erase, `confirm:"LONELY"`). There is no `/api/wipe` and there will
  not be one (`tools/orb-manager/wipe.go` header, `main.go:1401`); the bare ROM wipe stays in
  `cmd/orbflash -mode wipe` for headless bench recovery. **v1.9.2 contract row: a `/setup`
  "Erase orb" step calls `POST /api/lonely` and nothing else** — this is ruling 1, and step 8
  guards it with a hub test.
- A pairing refusal caused by an owner change answers 401 with the firmware sentence "this orb
  has a new owner since this was paired: pair again" (`main/net/orb_auth.c:74`,
  `main/net/words.en.json:400`). The hub must surface exactly ruling 10's sentence for it on
  **every** surface that can see it — step 8.

## 2. BF29 — missing words on the install and flashing screens (step 1)

**Current behaviour.** On v1.9.0 the /setup "Erase orb" run showed "updating ov xxxs" on the
glass with holes where words should be. The re-check note ("re-check on v1.9.1 before fixing")
is honored: v1.9.1's label family (BF11) is fixed, and what remains is the boot overlay's own
word path. The overlay paints with a compiled-in 5×7 ASCII font
(`main/display/orb_boot_overlay.c:41`); any byte outside 0x20–0x7E renders as `?` (`band_text`,
`main/display/orb_boot_overlay.c:212-215`) — the file's own comment names the em dash and the
store sentences. The stage strings callers pass are C literals, not words: `"starting"`,
`"mapping"`, `"ready"` (`main/main.c:275,291,358`), `"erasing sd card"` (`main/sd/orb_sdw.c:209`),
`"updating over usb"` (`main/net/orb_claim.c:1432`), `"updating"` (`main/net/orb_net.c:6403`),
and the upload stages in `main/art/orb_theme.c:1947,1953,1987,2019,2917,2959`. Two defects fall
out: (a) a stage string carrying a UTF-8 character (the ellipsis ruling 2 asks for, an em dash)
paints `?` glyphs — the reported symptom; (b) the words live in code, which the repo's word rule
forbids — user-facing words belong in `main/net/words.en.json`, checked by the host suite family
(`tools/host_err_words_test.py`, `tools/host_orb_page_words_test.py`).

**Design.** A small word+fold layer owned by the overlay:

- New keys in `main/net/words.en.json`: `orb.boot.starting`, `orb.boot.mapping`,
  `orb.boot.ready`, `orb.boot.erasing-sd-card` (text exactly `Erasing the SD card…` — ruling 2's
  words, with the real ellipsis), `orb.boot.updating-usb` (`Updating over USB…`),
  `orb.boot.storing`, `orb.boot.store-failed`, plus keys for the `orb_theme.c` upload stages.
- New `main/display/orb_boot_words.{c,h}`: an enum `orb_boot_word_id_t`, `orb_boot_word(id)`
  returning the display string, and `orb_boot_fold_ascii(char *s)` folding the UTF-8 the word
  file can carry (`…`→`...`, en/em dash→`-`, curly quotes→straight). `orb_boot_overlay()` folds
  a local copy itself before painting, so every caller — including composed free-form lines like
  `"theme load failed %.6s"` (`main/main.c:314`) — is covered at once, and any remaining
  non-ASCII still becomes `?` exactly as today. Literal callers move to
  `orb_boot_overlay_word(ORB_BOOT_*)`.
- Free-form lines that embed a runtime value (`"updating: step %d of %d"` at
  `main/net/orb_studio.c:1784`, `"theme load failed %.6s"`) keep their format strings in code
  **around** a word, never inside one: the word sits in `words.en.json` and the number rides on
  it at the call site.

**Acceptance.** A new host suite `tools/host_boot_words_test.py` (new on purpose:
`tools/host_boot_overlay_test.py` sits on `check-sandbox`'s skip list for `strlcpy`, and step 1's
evidence must run in the sandbox): compiles `orb_boot_words.c` with gcc under the same idiom the
other host suites use. (1) every `orb.boot.*` key in `words.en.json` maps to exactly one enum id
and back — the err-words test's drift check, both directions; (2) the fold turns
`Erasing the SD card…` into a 0x20–0x7E-only string that fits the overlay's 47-byte budget
(`s_last_stage[48]`, `orb_boot_overlay.c:193`), and leaves pure ASCII byte-identical; (3) hostile
rows: a lone `…` at the end, an em dash mid-word, a byte that is neither foldable nor ASCII
(U+200E) → one `?`, a string that would fold past 47 bytes truncates on a character boundary and
never mid-sequence, a malformed UTF-8 lead byte followed by garbage paints `?`s and does not read past
the terminator; (4) grep guard: `orb_boot_overlay("` with a literal appears only in the
`%.Ns`/composed family the section names, never for a stage word. `idf.py build` green.

## 3. BF31 — the glass speaks from the first moment, and through the erase (step 2)

**Current behaviour.** After a full install over the cable the dial stays black "a good while".
The overlay ladder itself already starts early — `display_panel_early()` then
`orb_boot_overlay("starting", …)` (`main/main.c:274-275`) — so the blank stretch is **inside the
setup boot** (`setup_boot()`, taken at `main/main.c:278-282`), where the long job is the
clean-slate SD-card erase. `orb_sdw_boot()` paints `orb_boot_overlay("erasing sd card", 0, 0, 0)`
(`main/sd/orb_sdw.c:209`) — no total, so no bar and no percent, and the format-mount worker
(`orb_sd_format_mounted`) reports nothing to it. Ruling 2 is the fix sentence; ruling 3 (R6) is
the boundary the step must not move: the press-free erase stays legal only in the setup boot
right after a clean-slate cable install, and step 2 changes no gate that reads the R6 fresh flag.

**Design.**

- Progress plumbing through the erase: `orb_sd_format_mounted()` grows a progress callback
  argument (a `void (*pct)(void *ctx, unsigned done, unsigned total)` like the store stages
  already use) and the format loop calls it per partition-erase unit; `orb_sdw_boot()` passes a
  thunk that repaints `orb_boot_overlay_word(ORB_BOOT_ERASING_SD_CARD)` with `done/total` —
  which lights the bar and the `NN% ddd/dddKB` line under the stage (overlay layout,
  `orb_boot_overlay.c:5-13`) and honors the overlay's own 10 Hz stamp rule.
- "From the first moment": the setup-boot path paints `orb.boot.starting` **before** its first
  slow call (NVS format on the fresh flag, then the erase): today the first paint in a setup
  boot is whatever the menu shell or `orb_sdw_boot()` reaches first. The step asserts by grep
  that `setup_boot()`'s first display-affecting call is `display_panel_early()` + the word, and
  adds it if not (`main/main.c`'s `setup_boot()`).
- The `NNs` tail (a 4 s-old frame appends seconds, `orb_boot_overlay.c:11`) already answers
  "measure where the time goes": with progress painting, a stuck erase now reads as a frozen
  `0%` plus a running clock instead of black glass.
- Word: the erase stage is the step-1 word `orb.boot.erasing-sd-card`, so the ellipsis folds
  right (steps 1 and 2 meet only in `words.en.json` and the ids header; step 2 builds on step 1).

**Acceptance.** Host: the format worker is already exercised through the existing host seams
where it is testable; the new part is the thunk, and a small pure function
`orb_sdw_erase_progress(done,total,&overlay_done,&overlay_total)` normalizes the figures (total
0 → percent 0, done clamped to total, monotone) goes to `tools/host_sdw_erase_test.py` with
hostile rows (done > total, total at the card's largest partition count, wrap of a `uint32_t`
byte counter). Bench rows in the spec's own words, run by the worker where hardware allows and
otherwise filed NOT TESTED: (1) clean-slate install over the cable on a v1.9.1 orb → the glass
shows `Erasing the SD card…` with a moving bar within 2 s of the first erase call and reaches
the setup menu within the same screen, no black stretch; (2) a **non**-setup-boot SD erase (menu
wipe) still asks for the knob press first and then paints the same progress (ruling 3); (3) a
forged-fresh board (`erase-all` from `orbflash`, no install behind it) still refuses the press-
free erase exactly as R6 built it. The R6 flag tests (`tools/host_sdw_*` family, as built in
v1.9.1) still pass untouched.

**As built (step 2).** Landed as designed. Four things below differ from the sketch — where the
count comes from, the shape of the pure function, what the refusal line is made of, and one new
macro name — and the rest of the note records what the design left to find out.

- **The count is the diskio write path, not "per partition-erase unit".** `f_mkfs` has no such
  unit; what it has is `disk_write`, and every sector the erase really writes crosses it.
  `orb_sd.c` registers a counting copy of the sdmmc glue on the drive the card is bound to
  (`ff_diskio_register`, `orb_sd.c:915`), reports `(done, total)` per successful write, and hands
  the drive back to IDF's own `ff_diskio_register_sdmmc()` before it returns (`orb_sd.c:917`).
  The copy is needed, not lazy: IDF 5.5.6 declares its five glue entries `static`
  (`diskio_sdmmc.c:37-91`), so a counting wrapper cannot forward to them — it calls the same
  public `sdmmc_*` functions they call, and lives on the drive only for the length of one format.
  A `--wrap=` link flag would have been cleaner and is not available: `main/CMakeLists.txt` is
  outside this step's files.
- **`total` is priced, or the bar is absent.** `fmt_estimate_sectors()` (`orb_sd.c:757`) works the
  geometry `f_mkfs` works — `b_vol = N_SEC_TRACK = 63`, `n_clst = (cap-63)/pau`,
  `sz_fat = (n_clst*4+8+ss-1)/ss`, FAT32 only inside `0xFFF5 < n_clst <= 0x0FFFFFF5`
  (`ff.c:6043,6247-6251`), `pau` from `ORB_SD_ALLOC_UNIT` (16 KB, the number the mount config now
  names once at `orb_sd.c:62` and reads at both places) — and answers **0** for every geometry it
  would not price FAT32 for, for a card reporting no sector size or no capacity, and for a total
  that would not fit the counter. 32 GB → 30,757 sectors. The paint rule turns `total == 0` into
  the stage line with the figures `(0, 0)`: no bar, no percentage, never a lie (ruling 3's other
  half).
- **The pure function is `orb_sdw_erase_step(v, done, total, now_us)`** (`orb_sdw.c:214`), not the
  sketched out-parameter form: the clock arrives as an argument, so the 100 ms throttle, the
  monotone rule and the frame that fills the bar are all testable as exact frames rather than as
  timing races. It clamps `done` to `total`, refuses a step backwards, drops a frame inside the
  window unless it is the last one, and forces figures `(0, 0)` when the total is unknown.
  `tools/host_sdw_erase_test.py` drives it over a whole 30,757-sector erase both forwards and
  backwards, and the estimate against an independent Python reading of the same `ff.c` lines.
- **An erase that will not run, or did not finish, says so in plain words.** There is no ruled
  word for `sd erase refused` / `sd erase failed` (step 1 shipped the one word this stage needed,
  and `words.en.json` is step 1's file), so both go through the raw `orb_boot_overlay()` stage
  path `main.c` already uses for its composed one-off lines, with the figures spelled as
  `ORB_SDW_NO_FIGURES` (`orb_sdw.c:269-276`): refusal on the plan's `ACT_CLEAR` and on a record
  that cannot be stored, failure when the format returns. A failed erase paints the count where it
  stopped, then the sentence over it — a frozen 60 % under a stage line would read as a stall.
- **"From the first moment" needed no reordering**: `app_main` already does
  `display_panel_early()` then `orb_boot_overlay_word(ORB_BOOT_STARTING, …)` at `main/main.c:275`
  and `276`, ahead of `setup_boot()` (`:279`) and of `orb_sdw_boot()` (`:357`). The new suite pins
  that order by lint instead of relying on it staying put, and `orb_sdw_boot()` now paints its own
  first frame before it looks at the card, so a card that never answers still leaves a true line.
- **R6 untouched**: no new NVS key, no new flag, no change on any press-gate path. The suite pins
  the fresh bit is still RAM-only and still appears at exactly three places, and that the erase's
  progress code names no storage, no knob and no door.
- **Host evidence**: `python3 tools/host_sdw_erase_test.py` (lifts the two shipped functions and
  compiles them; 13 hostile geometry rows, clamp/monotone/throttle/final-frame/`uint32`-edge rows,
  and the lints above) and `python3 tools/host_sdw_test.py` (the R6 and boot-step family, anchors
  moved to the new signatures, pins unchanged) both `ok 0 failure(s)`; `idf.py build` green,
  `tools/stack_budget.py build` green.
- **`make check-sandbox` cannot go green on this box, for two reasons that are neither of them this
  step** (each alone is fatal, and the step's own scope gate forbids the only files that could fix
  either). (a) `tools/host_heap_soak_test.py` fails on load: it gives a ~22 s soak a 30 s wall limit
  of its own (line 380), so it passes standalone and times out inside a full suite loop — the
  identical failure reproduces on an untouched `git archive` base tree. (b) `check-editor`'s clock
  text snapshot is red every day at midnight: `--write` filters live strings by capturing twice
  seconds apart, which cannot see day-scale instability, so a live weekday+date got frozen into
  `clock-text-before.json` on 24 Nov — the only fatal text is `FAIL no longer drawn: "TUE 24"`, and
  two suites draw it (`headless-flow`, `headless-reset`, from `watch-engine.js`'s upper-cased
  today-date). Re-capturing the fixture turns it green for exactly one day and then fails as
  `"WED 25"`, so it is not a fix; the fix that holds is to pin the clock in the capture, the way
  `capture()` already pins `TZ`, which strengthens the check rather than loosening it. The rest of
  `check-editor` passes behind it (`orb-page-text`, `tokens-lint`, `headless-studio`,
  `svg-vectors`). Neither file is in this step's allowed list.
- **Bench rows NOT TESTED** (no dial in this sandbox — ruling: file them, do not claim them):
  (1) clean-slate cable install on a v1.9.1 orb — `orbflash` install, watch the glass for
  `Erasing the SD card…` with a moving bar within 2 s of the first erase call and no black
  stretch; (2) menu wipe still asks for the knob press and then paints the same bar; (3) a forged
  fresh board — `orbflash -mode erase-all` with no install behind it — still refuses the
  press-free erase exactly as R6 built it. Row (1) is also the measurement ruling 2 asks for: the
  erase's own log line already times it (`formatting … (setup erase)` … `SD card erased`, `%lld us`).

## 4. BF35 / D.5 — the holdings truth (step 3)

**Current behaviour.** The site's picture says `Holds 0 apps` while a clock is installed, and
the /setup cards disagree with each other. Three separate wrong reads, one root: the three
reporters do not share one reader. (a) The check-in body — the only thing a linked orb sends
daily under ruling 4 — is built by `orb_studio_core_checkin_body()` with **no** `themes`
(`main/net/orb_studio_core.c`, `put_holds`), while the session body carries them; the caller
passes `holds_of(&hd, false)` (`main/net/orb_studio.c`, check-in path). The bench saw exactly
this: Themes 0, clock installed. (b) After a seed or a store (BF20's path) nothing re-reports —
`report()` is called at delivery outcomes and session events only, so a seed that lands outside
a session is invisible until the next session (and the site's `0 apps` right after claim, BF34
sighting, is the same hole). (c) `ORB-INFO` counts themes from the slot/bank view
(`main/net/orb_info_core.c`: `themes=`/`apps=` from `orb_theme_*` getters) while the report
counts the installed-app manifest and the theme bank list — the /setup disagreement (0/4/11) is
two of those three disagreeing with each other.

**Design.**

- One reader: a single `orb_studio_holds_t` gatherer, `holds_of()` (`main/net/orb_studio.c`) —
  already the report's source — becomes the only holdings reader: the check-in body passes
  `holds_of(&hd, true)` so `themes` is present there too (its `gather_themes()` already exists,
  used by the session body). Contract row §1.1.
- Report-after-change: a dirty flag bumped wherever the holds set mutates (store complete,
  delivery installed, seed installed, app removed), checked by the same task that runs the daily
  check-in: a dirty linked orb posts `report()` with the fresh holds within its next dial
  window (not a new door — the existing report door, §1.1). An unlinked orb just marks it; the
  next claim session's body carries the truth.
- `ORB-INFO` re-uses the same gatherer so the serial line, the site and /setup cannot disagree.
  The INFO formatter keeps its `themes=`/`apps=` names (the bench parses them).
- Hostile rows belong with the body writers (they serialize untrusted names): a theme slug
  straight from a store carrying `"` or `\` or a control byte must arrive in the report escaped
  (the existing `put_str` path) and a 32-name/over-long-name holdings set must fit or drop
  whole entries with the `holds_truncated:true` shape the session body already uses — the
  check-in body gains the same rule, never a half-written name.

**Acceptance.** Host: extend the studio-core body suite (`tools/host_studio_*` family already
covers the session body) with: check-in body carries a non-empty `themes` array when a theme is
held and `"themes":[]` (not absent) when none; the holds-dirty flag round-trips (set → report →
clear → set); INFO and report built from the same fake holds set print the same counts; the
truncation row. Bench: after a seed-on-claim and after a /setup store, `/me/orbs` on the site
shows the same counts the glass's INFO line prints, without opening a session (ruling 4's daily
check-in may be the carrier — the wait is at most one dial).

**As built (step 3).** Landed as designed — one reader, one bool of debt, one line. Six things
below differ from the sketch, and the rest records what the design left to find out.

- **The design's `holds_truncated:true` premise does not exist in the code.** No body writer ever
  emitted such a flag; the shipped truncation rule *is* drop-whole-entries (`put_themes` stops at
  the last id+serial that fits, so the array is always a prefix, never a half name). The check-in
  body gains exactly that rule, and a suite row asserts the body stays one whole object with its
  `freeKb` and `telemetry` tail after a 40-theme truncation. Adding a marker word would be a wire
  change §1.1 does not list, so none was added.
- **A card that cannot be listed sends no `themes` key at all, not `"themes":[]`.** The acceptance
  row's `[]` is for "nothing held"; `gather_themes()` returning −1 (card busy) means *unknown*, and
  `[]` would be the exact lie this step exists to kill. The core emits `themes` only when
  `n_themes >= 0`, between `apps` and `freeKb` (`reserve=110` keeps the telemetry tail writable).
- **The debt is one file-static `volatile bool`, not a struct field**, and the seam is three pure
  functions on a `bool *` in the core (`orb_studio_core_holds_mark/_owed/_fold`) so the whole
  round-trip is host-testable without a session. Fold clears on carried-and-answered only — an
  unanswered 200-class, or an answered carry that carried nothing, keeps the debt.
- **Marked at the five places the holds set actually mutates**: delivery store-complete, app
  update ok, seed theme-stored, seed app-installed, handover content reset — and folded at the two
  places an orb *pays*: `report()` on an ANSWER that carried the holds, and the check-in re-report.
- **The re-report rides the check-in itself** (the acceptance text blesses the daily check-in as
  the carrier): when the 200 answer arrives and the flag is set and the card was listable, the same
  open client `POST`s the holds-only report body and pays it on 204/404, then folds. An unlinked or
  unanswered orb keeps the debt; the next claim-session `report()` pays it. The live wire shape of
  that second POST is host-unreachable (the studio harness drives bodies, not HTTP) — it is pinned
  by lint rows here and bench row (1) below is the behavioral proof.
- **`orb_info_core.c` needed no call-site change and no format change**: the gatherer publishes
  `(n_themes, n_apps)` into a two-field snapshot the formatter prefers over its arguments, so the
  `ORB-INFO` line is byte-for-byte the old line whenever counts come from the gatherer, and a
  board with no gather yet prints what its caller passes. A busy card keeps printing the last true
  count (`themes=-1` never overrides) rather than lying with `themes=0`. Headers are still frozen
  at this cut, so the cross-module functions are declared locally where used, as this file already
  did for `orb_info_line`; the v1.9.2 header cut moves them up.
- **Host evidence**: `python3 tools/host_studio_test.py` → `all 719 checks pass` (was 697; the
  +22 are the BF35 body rows, the mark→owed→clear→set round-trip rows on a new `U` op, the glue
  lints, and nine new mutants); `python3 tools/host_info_test.py` → `all checks pass` (new `H` op
  drives the snapshot, four override rows, two glue lints, three new mutants, ten of ten killed);
  `make check-host` rc=0, `make check-sandbox` rc=0.
- **Bench rows NOT TESTED** (no dial in this sandbox — filing, not claiming): (1) a linked orb with
  a fresh store dials, the check-in answers, and the `POST /v1/apps/me/holds` re-report follows on
  the same connection within the same tick, the site's `Holds` row changes with it, and the INFO
  line on the console prints the same counts the site shows, without opening a session; (2) after a
  seed-on-claim the same line moves from `themes=0` to the seeded count before any session is
  opened (ruling 4's daily check-in may be the carrier — the wait is at most one dial); (3) the
  INFO line during the re-report itself still matches the format `ORB-INFO v=1 wifi=%s link=%s
  themes=%u apps=%u sd=%s hw=%s` byte for byte, which the bench log scrapers parse.

## 5. D-queued — a delivery report that does not land comes back (step 4)

**Current behaviour.** A send made while Studio Mode was off lands on the orb (the check-in
order carries it, the glass shows it) and the editor stays `Queued` forever. The report that
would move the site's row is fire-and-forget: `report()` (`main/net/orb_studio.c`) POSTs once
and, on a failed post **or a body that overflows the send budget**, drops it — the delivered
outcome (`delivered_worn()` → `report(&r)`, `main/net/orb_studio.c:740-757`) is gone with it.
The site can only flip `Queued` on a report it receives. The v1.9.1 contract already makes a
fetch re-deliverable until the orb has *confirmed* it; a delivery can therefore complete while
its confirmation is lost, which is precisely the stuck `Queued`.

**Design.** A journal of owed reports, small and boring:

- One pending report in NVS (namespace `orb_studio`, key `rpt_pend`): the CBOR-less plain form
  the report builder already accepts — `dl_id`, outcome, sentence (folded to the existing
  96-byte cap), holds snapshot generation marker (counts only, not the lists — the lists ride
  the fresh gather at resend time, §4), `tries`. Written **before** the POST attempt, cleared
  after the site's `ok`; a power loss between the two is a re-send, which §1.1 says the site
  takes idempotently. As-built (fw-4): the record is one plain length-prefixed blob in the
  studio's **own** namespace (`orb.site` on partition `storage`, where every other studio key
  already lives — a second namespace for one key would buy nothing), capped at 192 bytes
  (`ORB_STUDIO_RPT_REC_MAX`), versioned by a leading byte like the owner record. The counts
  are held for the log line only; a resend re-gathers the lists, per §4.
- Resend points: the next successful session open, the next daily check-in (ruling 4 guarantees
  the dial even with updates off), and an immediate retry on the same session after a failed
  post, with the fetch-retry backoff idiom the delivery poller uses (2 polls, then the session
  boundary). Three owed-report attempts over three boundaries drops the journal with a
  `W studio: owed report for %s dropped` line — the site's own re-poll of holds then heals the
  row, because the check-in now carries themes (§4).
- Overflow is a failure, not silence: `report()` currently truncates or skips when the body
  would not fit (the `holds_truncated` path); that path now **also** journals, because a
  dropped outcome is the bug being fixed.
- The editor side (`Queued` → `Saved`) is the site round's half; the contract row §1.1
  (idempotent re-report) is what makes this side safe to build first.

**Acceptance.** Host suite (studio report family, new file `tools/host_report_journal_test.py`
if the serializer seam is cleaner as its own suite — the step spec decides; both names are in
step 4's scope): a journal written and read back survives a simulated restart (the reader must
take a torn record: half the key/value pairs, a `dl_id` longer than `ORB_STUDIO_ID_MAX`, a
sentence with a NUL byte — each is *discarded*, never posted); an ack clears it; three failed
attempts drop it exactly once; a resend re-gathers holds instead of reserializing the old lists.
Bench: with Studio Mode off, send a design; kill Wi-Fi for the first dial, restore it; the
editor's chip leaves `Queued` at the next dial and the site shows the send as saved
(`worn:false`, reason `store-only`, §6).

**As-built (fw-4, bench criterion).** No hardware bench was run for this step in this
environment; the as-built path is the host-proved one: `report()` journals before the POST, so
a dial that never connects leaves the record; `session_open` (point a), `checkin` over its own
open client (point b) and a failed post's same-session retry (point c) resend through the
ordinary throat with holds re-gathered; the third failed attempt erases the key and logs
`W studio: owed report for %s dropped`, once. The clean path logs nothing about owed reports
because nothing was ever owed: the send's post landed and no record was written. Both host
suites pin this (`host_report_journal_test.py`, and the `§5` lint family in
`host_studio_test.py`); the bench line above stands as the on-hardware confirmation for the
v1.9.2 bench round.

## 6. D.4 + BF36 — a send stores; a link opens the full window (step 5)

**Current behaviour (D.4).** `take_delivery()` installs a theme and then `wait_worn()`
(`main/net/orb_studio.c:760-792`) waits up to 10 s for the glass to *switch to the app that
wears it*, with the core verdict `orb_studio_core_worn()` (`main/net/orb_studio_core.c:1320-1349`)
mapping `show × route` onto `worn`/`wornWhy`. On the bench the clock was worn, a Flights design
arrived, and the glass jumped to Flights — the v1.9.1 rule ("deliveries wear themselves when the
glass lets them", BF7/BF8's design) meeting a send that the owner meant as *store*. Ruling 7
settles it: **store, never switch**.

**Design (D.4).** The studio delivery path stops asking for a switch: on a linked orb, after a
successful install the report carries `worn:false, wornWhy:"store-only"` with no `wait_worn()`
call at all — the new word joins `WORN_WHYS` (`orb_studio_core.c:1320`) and
`orb_studio_core_worn_why_ok()` accepts it (the hostile gate for the site's parser). The wear
*request* machinery (`orb_theme_show_fate`, `input_router_watch_fate`) stays exactly as BF8
built it: it is still how the glass-side "wear this" press answers, and the claim-seeded clock
(BF13's starter theme) still wears itself — ruling 5's window is only useful if the seeded clock
shows; what changes is that a **send** no longer switches a worn face. The `worn` column the
site's Holds card reads therefore says `store-only` for studio sends, and the site's words for
it (its half) must read *saved, press it on the orb's Themes to show it*.

**Current behaviour (BF36) and design.** Firmware's window **is already the standard 15 min**
(`ORB_STUDIO_IDLE_US`, `orb_studio_core.h:44`), and the cable claim opens exactly one session
through `s_hooks.linked` (`main/net/orb_claim.c:606`, O3) — the firmware had no 45 s window;
the 45 s was the site's claim TTL. Two firmware obligations remain for ruling 5: (a) the
**glass Link page** and the post-link answer must say the window words — new
`words.en.json` strings `orb.link.studio-on-15` = `Studio Mode is on for 15 minutes; send a
design now`, painted on the Link success overlay and shown by the LINK TO ACCOUNT page after a
press-linked orb answers; (b) the session-open on link must survive the handover: the
`s_reopen` path (`orb_studio.c:108,434`) already re-opens a session a relink closed, and the
step pins it with a test row — link on the glass while a session runs → one session open after,
15-min clock restarted.

**Acceptance.** Host: `WORN_WHYS` round-trip (the new word accepted, a near-miss `storeonly`
rejected, `orb_studio_core_worn` never *produces* `store-only` — only the delivery path names
it, so the pure function's rows keep their old set); a delivery-succeeded fake answers
`worn:false,store-only` with no `show` request logged; the claim seed path's unit rows still
answer worn. Word drift check: `orb.link.studio-on-15` in `words.en.json` and everywhere the
page templates render it (the existing page-words suite family). Bench: claim Bronze over the
cable → within one second a Studio Mode session is open (INFO/hub card agree), send a design at
minute 14 → it lands; send while the glass shows the clock → clock still on the glass after,
Holds shows the new theme, `worn:false (store-only)`, and the Themes strip can wear it by hand.

**As built (step 5).** The word is in as planned: `"store-only"` is the eighth and **last**
`WORN_WHYS` entry (`orb_studio_core.c:1399-1405`), `orb_studio_core_worn_why_ok()` accepts it
while `storeonly`, `store_only` and `store-only ` are refused, and `orb_studio_core_worn()`
answers only its seven — pinned by a row over every `show × route × late × held`. The tail
(`take_delivery`, `orb_studio.c:1072-1080`) is `const char *answer = "store-only"` and the report
goes the moment the store job is done, with no wear asked for; the delivery's own log line carries
the store's word at INFO (`delivered_worn`, `orb_studio.c:936-939`), because under ruling 5 a
stored send is the ordinary case and not an anomaly. **`wait_worn()` is sealed, not
deleted:** the function stands inside `#if ORB_STUDIO_WORN_WAIT` (`orb_studio.c:965-994`, 0 in
the tree) and the tail's only call sits in that same arm, so a build that defines the macro
non-zero gets the old route back — the pause, the 10 s, the word — with no other file touched.
`orb_app_install` is untouched, and the claim seed still wears itself: `run_seed()`/`seed_theme()`
call neither the wait nor a show request, pinned by a row.

The window is what a link now shows, on one figure. `orb_studio_link_changed()` — the hook the
cable claim calls (`orb_net.c:1836`) and the handover calls (`orb_studio.c:605`), and nothing
else — raises `s_link_arms` (`orb_studio.c:2006-2018`); `orb_studio_start()` paints the sentence
as the window opens, logs the window's minutes off `ORB_STUDIO_IDLE_US`, and clears the mark, so
one link paints once (`orb_studio.c:2035-2044`). A relink's handover takes the same road through
`s_reopen` (`orb_studio.c:1746-1748`), which re-opens exactly one session with a fresh 15-minute
clock — pinned by a row. A boot reads no state and opens no window at all (§1), so it paints
nothing, and the menu's ON row opens a window the sentence does not claim. The hold is
`orb_link_badge_note(…, 8000)`, the store-done family's own, and a row pins the number.

**As built (words file).** The sentence lives in `main/net/words.en.json` as planned, under
`orb.link.studio-on-15` (`:379`, between the `orb.boot.*` stage sentences and the `orb.err.*`
table). The generator carries it because `tools/orb_page_words.py`'s `KEY` grammar gained the
`link` group and its idle-entry rule skips `orb.link.*` the way it skips `orb.boot.*` — firmware-read
words no page template uses (a752a5d1, the companion change to this step). Because the note goes up
the instant the window opens, before the page server has any reason to answer, the glass cannot read
the file at that moment, so the entry's text also stands as `ORB_STUDIO_LINK_NOTE`
(`orb_studio.c:55`): the file is the source of copy, the `#define` is its compiled mirror, and
`tools/host_studio_test.py` pins the two to the same bytes — the drift check
`tools/host_boot_words_test.py` runs on the dial's sentences — with mutants for drift on either
side. `orb.link.studio-on-15` therefore means: this text, this one place.

## 7. BF37 — the major menu item: Link to account / Studio Mode (step 6)

**Current behaviour.** Both states exist but are buried: the LINK TO ACCOUNT page hangs off
Settings (`main/menu/menu_view.c`, the PG_LINK service page — `back_cur 7` in the page table
around `menu_view.c:3640-3700`), and Studio Mode opens from its own service page PG_STUDIO
(`back_cur 6`) or a dial to the site. A linked orb shows nothing about Studio Mode on the top
page; an unlinked orb gives no code/QR from the top page. The green pill the ruling asks for
exists in another context: `main/app/orb_link_badge.{c,h}` paints the link-status pill and the
held note card (`orb_link_badge_note`) — the visual idiom to reuse, not rebuild.

**Design.** One new top-level row in the main page's row list (`menu_view.c`'s top-page dynamic
run, beside the phone-connect row — ruling 6's "beside 'phone connect'"):

- Label from the words the menu already uses: unlinked → `Link to account`; linked →
  `Studio Mode`. Icon slots take the **named placeholders** `ICON_LINK_MAJOR` /
  `ICON_STUDIO_MAJOR` (ruling 6: icons are visual design work; the plumbing must compile and
  lay out with the placeholder in place, and the real art drops in without touching this
  step's logic).
- Press, unlinked: enters today's LINK TO ACCOUNT page verbatim (the code + QR flow) — the row
  is a door, not a duplicate of the page.
- Press, linked: **one press** does all three things: opens the standard session through the
  same ask the PG_STUDIO service page uses (so the 15-min window and the §1.1 window row hold),
  raises the green pill while the session is open, and leaves the menu the way its own back row
  leaves it — `input_router_menu_exit()` (`main/menu/menu_view.c:2246,3511,3998`) already
  returns to the app the menu came from, which is ruling 6's "returns to the last active app"
  mechanism. No new last-app state is invented.
- The pill rides the existing badge plumbing: `orb_link_badge` grows one *studio-open* state
  (green) drawn on the same band path, raised by a session-open/close hook pair rather than a
  poll (the studio module already calls its hooks at `session_open()`/close,
  `main/net/orb_studio.c:1236`).
- Page-table hygiene: the new row claims its own `back_cur` slot; the two service pages keep
  working exactly as today (the row beside them is a shortcut, not a replacement).

**Acceptance.** Host: the menu page-table suite (`tools/host_menu_*` family) grows rows for the
new item's two labels + placeholder ids, its enter-target (PG_LINK page vs the studio ask), and
a `back_cur` collision check; the badge state test: studio-open sets/clears the pill through the
hook pair, twice open → one pill. Bench: Bronze linked → top row reads `Studio Mode`, press →
pill green, glass back on the clock in under a second, site says session open (window 15 min);
after a release → the same row reads `Link to account` and press shows the code + QR page.

**As built (step 6).** One row, at the run's tail (`s_top[]`'s ninth, `menu_view.c:710`), after the
phone-connect row and before the app run: it was appended rather than inserted because the two
service pages' `back_cur` are pinned numbers (PG_STUDIO 6, PG_LINK 7) and the exit row is derived —
`rows_top()` grows by the entry's own count, and `tools/host_menu_test.py` now counts nine OS rows
and pins the order, so a later row that moves a number cannot pass quietly. Its label is state, not
table text: `label_top()` branches on `r->act == act_link_major` and answers `orb_studio_linked()`
with `Studio Mode` or `Link to account` (the two words are `orb.link.row-studio` /
`orb.link.row-account` in `words.en.json`, mirrored by `ORB_MENU_W_*` macros and pinned byte for
byte, the way step 5 pinned its sentence); `ICON_LINK_MAJOR` / `ICON_STUDIO_MAJOR` stand above the
table naming the committed cards (`orb_ui_icon_link` / `orb_ui_icon_studio`, `main/assets/orb_ui_icons.h`
— art round 217b03f6), which is all the plumbing can say while the list's label path
carries no icon column. `act_link_major()` is the door: unlinked it is `go_to(PG_LINK, 0)`, what the
row above it does; linked it is `orb_studio_start(true)` then `input_router_menu_exit()`, one press
for the window, the pill and the way home — and O3's one-session rule means a press with a window
open starts nothing, which is also why a second pill is unreachable from this path. The pill is the
note card, standing: `orb_link_badge_studio_open(text)` / `_close()` ride `orb_link_badge_note`'s
path with `ms = 0` as the sticky convention the note door itself refuses, a timed note takes the
card transiently and the pill comes back on the note's own expiry, and a `_close()` while a timed
note holds the card drops only the pill; the two hook calls sit in `orb_studio.c`'s `session_open()`
(after the answer's own work) and `session_close()` (its first line), so the idle timer, a stop and a
relink's handover all move one pill. `tools/host_menu_test.py` walks the row's two states and both
presses (two mutants); `tools/host_link_pill_test.py` lifts the note path and walks open, idle-out,
relink-reopen, a note over a pill, a close over a note and the refusals (seven mutants).

## 8. The 12,057 fall-throughs — the DMA arena flood (step 7)

**Current behaviour.** The v1.9.1 bench soak logged **12,057 `card DMA arena busy` fall-throughs
in 52 min** with everything else healthy (no TLS/OOM errors, largest internal block steady
12–14 KB). The counter is `fell_through()` (`main/sd/orb_sd_dma.c`), which logs every allocation
that asked the 4,608-byte SD DMA arena and gave up. Reading the call sites, the flood is not the
SD card's: `too_big_fall()` counts **every internal-DMA allocation over `MAX_ASK` (4,096 B)**,
and the display tile ring asks exactly that — 18,640-byte tile allocations on every repaint
(`main/display/display.c:774`, the ring paths at `:1500-1562`). So the "loop" the finding asks
us to find is the paint path itself: each ring allocation logs its `too big` fall-through on the
way to the heap path it should have asked for in the first place. At ~1 line per frame the
count is exactly the size of a soak.

**Design.**

- The ring allocation stops asking the arena: `display.c` takes its tiles through the plain
  internal-heap / PSRAM allocator directly (the arena serves SD-DMA-able small blocks; an
  18,640 B ask can never be served by a 4,608 B arena — a call bug, not a contention symptom).
  Where a tile genuinely needs DMA-able memory the step routes it through `orb_sd_dma` asks
  inside `MAX_ASK`, which the arena serves without falling.
- The log coalesces regardless, so one noisy caller can never flood again: `fell_through()`
  counts per source tag, logs the **first** occurrence of each source verbatim, then at most
  one summary line per 60 s (`W sd_dma: 12051 more from "display" (too big)`), and the running
  counts land in the `/api/v1/log` readout (`orb_net.c:8020` family) so a soak can read them
  without the log.
- Hostile rows the fall path deserves: an ask of exactly 4,096 still served (boundary), 4,097
  coalesced-logged once and counted, a source tag at the 24-byte cap, the 60 s window boundary.

**Acceptance.** Host: a new `tools/host_sd_dma_fall_test.py` over the extracted coalescer (no
`host_sd_dma_*` suite exists today): counts move on the rows above; a caller registered twice
shares its counter; the `dma_falls` total never moves. Bench: a 10-minute clock + weather
watch → the serial capture shows **one** fall-through line for the display source and no
repeats; the step spec's as-built note records the before/after numbers.

**As built (step 7).** The coalescer lives between `orb_sd_dma fall coalescer
begin/end` markers in `main/sd/orb_sd_dma.c` — pure C99, lifted verbatim by
`tools/host_sd_dma_fall_test.py` (26 checks incl. a `--mutations` mode that
falsifies every rule above). A source is one (task name, size bucket) pair; the
bucket boundary is `MAX_ASK` itself, which is also the §3 wording split
(`too big` over it, `arena busy` at or under), so the first `too big` and the
first `arena busy` from one task are two sources and both survive. The window
is measured from the last line a row actually printed, closes at `>= 60 s`, and
carries the fall that closes it. The flood loop named above is
`ring_refund()` (`main/display/display.c:768-785`): two 18,640 B
`INTERNAL|DMA` asks (`:773-776`, TILE_BUFS of them), retried at `:1042-1046`
and re-funded through `display_dma_return()` (`:2114`) from the card-release
path (`main/sd/orb_sd.c:1106`) — that path alone accounted for the soak's every line;
the SPI-bounce ask at `display.c:1586` is the second suspect and coalesces the
same way. Counts never moved: `dma_falls` (and this module's `s_falls`) still
count every fall, ISR-context callers still pass through unlogged, cache-off
falls are counted into `unshown` so the readout can say what the log could not
have shown. The `/api/v1/log` door renders `# sd:` lines through
`orb_sd_dma_fall_line()` via a weak seam — a harness or build without the SD
module links with no `# sd:` line rather than failing. Evicted rows fold into
the readout (`folded`/`owed`/`lost`), a row's count saturates at 10,000 and
prints `9999+` exactly once, and a clock that jumps backwards reopens the
window instead of wedging it shut. **Not re-run here:** the bench 10-minute
watch and its before/after capture (no device in this sandbox) — run it before
closing the step.


## 9. BF26 + the refused-pairing wording + the session-line flood (step 8)

**Current behaviour.** BF26's FAIL itself happened on the site's /setup (orb-os-net's half):
that step ran a bare erase and left a boot-looping empty chip. The hub in **this** repo already
does ruling 1's thing — `POST /api/lonely` = full erase + lonely image + NVS/storage erase
(`tools/orb-manager/lonely.go`), no `/api/wipe` anywhere (`wipe.go` header; `main.go:1401` says
it out loud) — but three gaps let the family recur: (a) nothing **guards** that shape: the
embedded `lonely.bin` could go stale or empty (README:557's own warning — `go:embed` freezes it
at build time), and no door-inventory test fails if a bare-wipe door ever appears; (b) ruling
10's sentence exists (`words.en.js:197 hub.pair.orb-no-longer-knows-this-computer`, mapped at
`web/tabs.js:2408`) but **only on the Pair tab**; the bench hit the refusal on the fleet/location
card path, which showed `hub.page.pairing-needed` (`words.en.js:47`) plus the mid-boot excuse
(`hub.loc.the-location-did-not-load-message`, `words.en.js:443`) — a refusal dressed as a
mid-boot, and its retry ladder (`homeWake`, `tabs.js:234-242`, `HOME_WAKE_MAX 24` beats at 5 s)
keeps dialing an orb that has already answered "new owner" — which is also the engine behind the
`5 of 5 sessions open` flood: every retry consumes one of the orb's five httpd sessions
(`main/net/orb_net.c:5036`) and the firmware prints its full-table warning (`orb_net.c:5096`,
throttled to one per 10 s) while the retries hold them.

**Design.**

- One refusal sentence, everywhere: a single `pairRefusalText(say)` helper in `tabs.js` (the
  regex pair `pairReadList` uses today moves into it) used by every surface that renders a hub
  refusal — pair tab, fleet card, location card, console error lines — and the retry ladders
  (`homeWake`, status poll) **stop** on a refusal: a pairing refusal is a final answer, not a
  mid-boot (the ladder retires and shows ruling 10's sentence verbatim). One new word row if
  the fleet card needs its own frame; the sentence itself is already in `words.en.js`.
- Firmware side of the flood: the refusal answer gets `Connection: close` (401s from
  `orb_auth.c`'s deny path), so a refused caller cannot pin one of the five sessions across
  keep-alive; the full-table warning keeps its 10 s throttle. With the hub ladder stopped the
  flood cannot recur from the retry engine, and the line stays because a genuinely busy orb
  should still say so.
- Guards as tests: a hub test that fails if any route outside `/api/lonely` erases flash
  (walking the mux table), and a lonely-embed test — `lonely.bin` non-empty, starts with the
  ESP image magic `0xE9`, sha256 pinned in the test (bump with a rebuild; the pin is the
  staleness tripwire README:557 asks for).

**Acceptance.** Go: `make -C tools/orb-manager check` — the new door-inventory test, the embed
test, and the existing `lonely_test.go`/`security_test.go` family green; the refusal-stop
asserted where the web tests run today (`ui_test.go`/`editor_gate_test.go` patterns — the step
spec names the file it grows). Firmware: the deny-path header row is covered by the auth host
family. Bench: refuse a re-pair on an owner-changed orb → the card says exactly `This orb no
longer knows this computer: pair again`, no second dial inside 30 s, and the serial line
`5 of 5 sessions open` never appears during the refusal. `/setup` half (site): contract row §1.2
— its Erase step hits `/api/lonely`.

## 10. F.1 — no Wi-Fi scan in Settings: documented, not built

The bench's F.1 step ("watch the Settings Wi-Fi scan") could not run because **no such feature
exists in v1.9.1 and none is planned**: the Settings page's Wi-Fi section shows the connection
state and a `Set up again` button (`main/net/settings.html:327-331`, its row text at `:997`, the
button at `:2489-2493`), which reboots into provisioning. What *does* scan is the phone-facing
dial page, and only in a setup boot — the flow the /setup site page drives (four networks
scanned is the bench's own recovery-install sighting). The scan serializer stays in the firmware
either way (`main/net/orb_scan_core.c`), so a future Settings scan has its data path. **No
step**: this section is the answer the finding asks for — the finding was the test plan, not the
orb. If the owner wants a linked-orb scan later it is its own slice, behind the same card-busy
rules (`sd_busy` refusal, `orb_auth.c:67`).

## 11. BF21 — one release, one build: verify-only

Already fixed in this tree: the workflow runs firmware → sign → build (`9f1130f6`), the sign job
embeds the firmware job's signed zip behind a digest gate and never re-signs it, and
`k1-5-verify.sh` checks a release-signed tree against `keys/` (`21441c72`). The plan holds as
designed; no step. The chain's last step ends on the repo gate, which runs the workflow-check
host suite and `tools/release_bundle_check.py` family where the sandbox allows; the CI-only
parts stay CI-only and this design does not pretend otherwise.

## 12. Step order (firmware)

Eight steps, each one coherent change, each under ~1,500 lines. Verifies are written by hand in
`docs/specs/v192-fw-chain.json`; the repo gate is `make check-sandbox` and the quick step check
is `make check-host` (`Makefile:63` and `:89`). Hard steps touch a boundary (erase, claims,
pairings, tokens, untrusted answers) and run the full gate.

| # | spec | finding(s) | files (core) | hard |
|---|------|-----------|--------------|------|
| 1 | `v192-fw-1-boot-words.md` | BF29 | `main/display/orb_boot_words.{c,h}`, `orb_boot_overlay.c`, `main/net/words.en.json`, stage callers, `tools/host_boot_words_test.py` | no |
| 2 | `v192-fw-2-erase-progress.md` | BF31 (+rulings 2,3) | `main/sd/orb_sd.[ch]`, `main/sd/orb_sdw.c`, `main/main.c`, `tools/host_sdw_erase_test.py` | yes |
| 3 | `v192-fw-3-holdings-truth.md` | BF35/D.5 | `main/net/orb_studio.c`, `orb_studio_core.c`, `orb_info_core.c`, `tools/host_studio_test.py`, `tools/host_info_test.py` | no |
| 4 | `v192-fw-4-report-journal.md` | D-queued | `main/net/orb_studio.c`, journal helpers, `tools/host_report_journal_test.py` | yes |
| 5 | `v192-fw-5-store-and-window.md` | D.4, BF36 | `main/net/orb_studio.c`, `orb_studio_core.c/.h`, `words.en.json` (link copy), studio/link tests | yes |
| 6 | `v192-fw-6-menu-studio-item.md` | BF37 | `main/menu/menu_view.c`, `main/app/orb_link_badge.[ch]`, `main/net/orb_studio.c` (two hooks), `words.en.json` (two row words), `tools/host_menu_test.py`, `tools/host_link_pill_test.py` (new: the note path's pill matrix) | no |
| 7 | `v192-fw-7-dma-flood.md` | soak flood | `main/display/display.c`, `main/sd/orb_sd_dma.[ch]`, `tools/host_sd_dma_fall_test.py` | no |
| 8 | `v192-fw-8-hub-pairing-erase.md` | BF26, B-wording, session flood | `tools/orb-manager/web/tabs.js`, `words.en.js`, hub Go tests, `main/net/orb_auth.c`, deny-path tests | yes |

Order logic: 1 is vocabulary everything else paints; 2 hangs on 1's word; 3–5 deepen one dial
thread (holdings → owed reports → send/window semantics) and must land in that order; 6 rides 5
(session ask + pill); 7 is independent; 8 closes the hub/release surface last (it is also the
plan's last step, so it runs the full gate on its own).

## 13. Owner questions

No blocker; each picks an option and marks it.

- **Q1 (step 5):** does the claim-seeded starter clock still *wear itself* on first boot, or does
  store-only cover that too? **Pick: it still wears** — BF13's starter face rule predates D.4,
  and a 15-minute window with nothing on the glass would read as the old BF13 bug. Bench says
  the seed showed, so the ruling is about *sends*.
- **Q2 (step 7):** the tile ring is the biggest internal-DMA ask; PSAM-first is picked, with
  internal RAM only where the panel driver requires DMA-capable memory. If the panel path in
  fact needs the ring in internal DMA RAM, the step falls back to coalesced logging only and
  records that in its as-built note.
- **Q3 (step 8):** pinning `lonely.bin`'s sha256 in a hub test trips every intentional rebuild,
  which is the point; if the owner would rather diff it in review, the pin becomes a length+magic
  check. **Pick: pin.**

