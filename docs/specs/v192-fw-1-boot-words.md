# Boot overlay words: every stage sentence from the word file, folded to the font

## Goal

BF29 for v1.9.2: the install/flashing screens never paint holes where words should be, and the
stage sentences stop being C literals. Implement docs/specs/v192-fw-design.md §2 (rulings 1–2
there; the words the glass shows become `words.en.json` content with an ASCII fold so the 5×7
font can always paint them).

## Read first

- `docs/specs/v192-fw-design.md` §2 — cause, keys, fold design, acceptance rows
- `main/display/orb_boot_overlay.c` — the caller contract, the 47-byte stage budget
  (`s_last_stage[48]`), the `?` rule in `band_text`, the 10 Hz stamp rule
- `main/net/words.en.json` + `tools/host_err_words_test.py` — the word-file drift check idiom
  to imitate (both-direction round trip)
- `docs/specs/bf-v191-bench-fixes-firmware.md` §1 — the serial-words idiom this reuses

## Files owned

- create: `main/display/orb_boot_words.c`, `main/display/orb_boot_words.h` — word ids,
  `orb_boot_word(id)`, `orb_boot_fold_ascii()`
- modify: `main/display/orb_boot_overlay.c` — fold inside `orb_boot_overlay()`, new
  `orb_boot_overlay_word(id)` entry point
- modify: `main/net/words.en.json` — the `orb.boot.*` keys of design §2
- modify: `main/main.c` — stage literals become word ids
- modify: `main/sd/orb_sdw.c` — the erase stage becomes the word id (text arrives with step 2's
  progress; the word arrives here)
- modify: `main/art/orb_theme.c` — upload/store stages become word ids
- modify: `main/net/orb_claim.c` — `"updating over usb"` becomes the word id
- modify: `main/net/orb_net.c` — `"updating"` becomes the word id
- modify: `main/CMakeLists.txt` — add `display/orb_boot_words.c` to SRCS
- create: `tools/host_boot_words_test.py` — the suite named in Acceptance

## Contract

- `typedef enum { ORB_BOOT_STARTING, ORB_BOOT_MAPPING, ORB_BOOT_READY,
  ORB_BOOT_ERASING_SD_CARD, ORB_BOOT_UPDATING_USB, ORB_BOOT_STORING, ORB_BOOT_STORE_FAILED,
  ORB_BOOT_UPLOAD_STAGE_FIRST, ORB_BOOT_UPLOAD_STAGE_LAST } orb_boot_word_id_t;` in
  `orb_boot_words.h`; `const char *orb_boot_word(orb_boot_word_id_t)`; an unknown id returns
  `""` (never NULL — the overlay's contract is "always paints something").
- `words.en.json` keys are the ids' slugs: `orb.boot.starting` … `orb.boot.upload.<stage>`;
  `orb.boot.erasing-sd-card` text is exactly `Erasing the SD card…` and
  `orb.boot.updating-usb` is exactly `Updating over USB…`.
- `void orb_boot_overlay_word(orb_boot_word_id_t id, uint32_t done, uint32_t total,
  uint32_t flags)` — fetch, fold, delegate. `orb_boot_overlay()` keeps its signature and folds
  a local copy itself (free-form lines like `"theme load failed %.6s"` are covered this way).
- Fold table: U+2026 `…` → `...`; U+2013/U+2014 –/— → `-`; U+2018/U+2019 → `'`; U+201C/U+201D →
  `"`; any other non-ASCII → `?` per byte of the sequence, matching today's `band_text` rule.
  Output never exceeds the overlay's 47-byte budget (truncate on a character boundary first).

## Behaviour and edge cases

- Pure ASCII passes byte-identically (no fold, no copy cost beyond one `strlen`).
- A malformed UTF-8 lead byte folds to `?`s and must not read past the terminator.
- A word that still overflows after folding truncates the same way the overlay's right-edge
  clip rule already does (head always reads, design §2/§32.3).
- No behavior of the throttle, the `NNs` tail, or the bar changes.

## Acceptance criteria

1. `python3 tools/host_boot_words_test.py` → all rows green (key/enum round trip both
   directions, fold rows of design §2, truncation rows, mutation rows if the suite carries a
   `--mutations` idiom like its neighbors).
2. `grep -rn 'orb_boot_overlay("' main/ --include=*.c` → only the composed free-form lines the
   design names (`main/main.c` staged-store line, `orb_studio.c` step line); no stage word.
3. `make check-host` → green.

## Out of scope

- No erase progress, no new stage states (step 2 owns those).
- Do not touch `tools/host_boot_overlay_test.py` (sandbox-skipped; this step's evidence must run).
- Do not modify `tools/orb-manager/**`.

## Notes

- The overlay file's own comment (em dashes as `?`) documents today's symptom; keep that comment
  honest after the fold lands.
- If you need a tool or library the image lacks, stop and ask under QUESTIONS; never vendor or
  download it at runtime as a workaround.
