# Card listings wider than 255, and the invariant that allows a runtime reader

## Goal

Slice gal1 step 1 of `docs/specs/gal1-design.md` §1 (rows "§0 ruling 8" and "§0 ruling 7").
Two one-line-shape changes with wide reverberations, deliberately alone in a step so their
audit is reviewable: `orb_file_src_t.max_entries` widens from `uint8_t` to `uint16_t` (plan §0
ruling 8, §2.2 "The 255 cap") with every user checked for an 8-bit assumption, and the
"never a runtime read path" sentence in `main/usb/orb_usb_msc.h` is rewritten to name the
gallery as the reader the OS now allows (plan §0 ruling 7). No gallery code exists yet — that
is gal1-2..4; nothing here changes any behaviour on a card with fewer than 256 files.

## Read first

- `docs/specs/gal1-design.md` §0 (rulings 7 and 8 as this step applies them), §1's table rows,
  §10's host-suite contract for this step.
- `docs/gallery-plan.md` §0 rulings 7 and 8, §2.2 "The 255 cap" paragraph.
- `main/sd/orb_files.h` — the struct (line ~71), the header's threading essay (do not disturb
  it), the `ORB_FILES_MAX_NAME` comment's habit of explaining value changes in place.
- `main/sd/orb_files.c` — the registration log (line ~154, `(unsigned)` cast on `%u`), the
  walk's cap compare (line ~259, `kept >= (int)src->max_entries`).
- `main/app/orb_app_scan.c` — the drop-zone declaration (line ~166) and its boot log's cast.
- `main/art/orb_theme.c` — the `_Static_assert` (line ~4418) and the two source declarations;
  `main/art/orb_theme.h` line ~69's comment that names the uint8_t as the bound.
- `main/usb/orb_usb_msc.h` — the header comment block, the paragraph that starts "The trade is
  ownership"; the sentence to rewrite is the second bullet's parenthetical.
- `tools/host_files_test.py` — the lifted harness, its driver, and its MUT list style.

## Files owned

- modify: `main/sd/orb_files.h` — `max_entries` becomes `uint16_t`; the comment on the field
  says the cap counts callbacks and that a caller sizes it against its own buffers, with the
  gallery's 2048 named as the reason of the widening (plan §0 ruling 8, dated).
- modify: `main/sd/orb_files.c` — the walk's cap compare reads
  `kept >= (unsigned)src->max_entries` (unsigned operands both sides); no other line moves.
- modify: `main/app/orb_app_scan.c` — audit only: the value stays `ORB_APP_SCAN_MAX`, the log
  already casts `(unsigned)`; add nothing.
- modify: `main/art/orb_theme.c` — the `_Static_assert` becomes
  `_Static_assert(ORB_THEME_LIST_MAX <= 255, "the theme pool sizes its listing arrays for 255; the uint8_t was never the reason")`:
  the cap stays a policy of the theme layer, it stops being a type accident; message only.
- modify: `main/art/orb_theme.h` — line ~69's comment: the type no longer bounds the value;
  the same sentence names `orb_theme.c`'s assert as what does.
- modify: `main/usb/orb_usb_msc.h` — the invariant sentence (see Contract 3).
- modify: `tools/host_files_test.py` — the pins below, in its existing style, with mutations.

## Contract

1. The field: `uint16_t max_entries;` in `orb_file_src_t`. Every existing source keeps its
   numeric value (themes 128, apps `ORB_APP_SCAN_MAX`); the log formats stay `(unsigned)`-cast.
   `orb_files_register()` gains no validation: 0 remains a legal "list nothing" declaration
   today, and inventing a floor here would change three apps' behaviour to satisfy none of them.
2. The walk's cap compare moves both operands to `unsigned` (the only place the 16-bit value
   could silently truncate on this branch's compilers, and the one mutation the suite must
   catch). `kept` stays an `int` and cannot pass 65,535 within a directory.
3. `orb_usb_msc.h`: the clause at lines 13-15, "the card is an install source, never a runtime
   read path, which is what makes giving it away acceptable at all" (it wraps across those
   lines — after the change `grep 'install source' main/usb/orb_usb_msc.h` must find nothing),
   is replaced with text that keeps the paragraph's shape and states the new rule: the
   gallery's OS worker reads the card at runtime (plan §0 ruling 7), and giving the card away
   stays acceptable because the dial draws from flash, the worker idles for the whole window
   (it checks `orb_sd_usb_owned()`), and only the gallery goes dark until the reboot that ends
   the window. Keep every other
   sentence, including the MTP paragraph above and the no-in-window-remount bullet below.
4. `tools/host_files_test.py`:
   - the driver gains `_Static_assert(sizeof(((orb_file_src_t *)0)->max_entries) == 2, ...)`,
     a case registering `max_entries = 300` and expecting acceptance (the driver's register
     cases already echo the declaration log, so assert on the log or the return — its style),
     and a text-lint over `main/sd/orb_files.c` that the cap compare reads exactly
     `kept >= (unsigned)src->max_entries` and that each `%u` printf of the field carries the
     `(unsigned)` cast — the suite's existing "reads the shipped source" family.
   - `--mutations` gains: reverting the field to `uint8_t` (caught by the static assert), and
     rewriting the compare back to `(int)src->max_entries` (caught by the text lint).

## Behaviour and edge cases

- A card with 300 `.orbapp` files lists exactly as many rows as before at `ORB_APP_SCAN_MAX`
  (which is not 300): the type change must not change any existing cap's value, only the
  ceiling of what a future source may declare.
- An app still cannot declare more than the table's memory allows — unchanged, out of scope.
- The MSC header change is comment-only; it must compile identically (it is a header read by
  `orb_usb_msc.c`'s build gate; `CONFIG_ORB_USB_MSC` default state does not move).

## Acceptance criteria

1. `python3 tools/host_files_test.py` → all cases ok, 0 failed.
2. `python3 tools/host_files_test.py --mutations` → rc 0 (every mutation caught, none SURVIVED).
3. `idf.py build` (CI's own form, into the ignored `build/`) then `make check-host` → green
   — design §11 explains the dependency; the chain's verify already orders it.
4. Firmware build from the defaults (ruling 18), the scratch-dir command written in the
   chain's verify → "Project build complete". Then `git checkout -- dependencies.lock` if a
   build touched it.
5. `grep -qE 'uint16_t[[:space:]]+max_entries' main/sd/orb_files.h` passes; the walk's compare
   matches the literal of Contract 2; `grep -q 'install source' main/usb/orb_usb_msc.h` fails.

## Out of scope

- No gallery module, no `ORB_GAL_*`, no Kconfig, no `sdkconfig.defaults` change (nothing here
  needs one — both options it touches already default as needed).
- Do not modify: `main/net/orb_net.c` (step 3 owns that file's gallery block), `main/main.c`,
  `main/CMakeLists.txt`, `tools/host_sd_test.py` (its lifts read values that do not move).

## Notes

- The alerts chain (`docs/specs/alerts-chain.json`) shows the verify shape: host suite, then
  its `--mutations`, then the full gate, plus step greps.
- `docs/gallery-plan.md` line 26-28 is the ruling itself — quote the ruling number in the
  commit message, the repo's habit; the header text follows the plan's §2.3 wording ("the dial
  keeps drawing from flash and only the gallery goes dark").
