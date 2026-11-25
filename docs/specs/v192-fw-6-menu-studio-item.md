# The major menu item: Link to account when unlinked, Studio Mode when linked

## Goal

BF37 for v1.9.2: one top-level menu row (docs/specs/v192-fw-design.md §7; ruling 6) whose label
follows the orb's state — `Link to account` opens today's code+QR page, `Studio Mode` opens the
standard window in one press, raises the green pill, and returns to the last active app. Icons
are named placeholders; the art is the visual round's.

## Read first

- `docs/specs/v192-fw-design.md` §7 — the row's two states, its press answers, the pill carrier
  decision
- `main/menu/menu_view.c` — `rows_top()`/`label_top()` (:704, :197), the service run's page
  table (:3606-3680: PG_STUDIO `back_cur 6`, PG_LINK `back_cur 7`), the WL page's paint/act
  (:1045+, :4018+), and `input_router_menu_exit()`'s call sites (:2246, :3511, :3998)
- `main/app/orb_link_badge.h` — the pill's contract: `orb_link_badge_note(const char *note)`
  plus the held-card idiom this step's green pill imitates (a note, not a hold)
- `docs/specs/wl-wifi-link-firmware.md` §5 — the LINK TO ACCOUNT page this row opens
- `tools/host_menu_test.py` — the page-table pin suite to grow

## Files owned

- modify: `main/menu/menu_view.c` — the state-following top row: its label branch in
  `label_top()`, its enter in the top page's act path (unlinked → `menu_go(PG_LINK)`; linked →
  the studio open + `input_router_menu_exit()`), the real card ids `orb_ui_icon_link_*` / `orb_ui_icon_studio_*`
  (main/assets/orb_ui_icons.h, already committed) in the label path's icon slot if that path grows one
- modify: `main/app/orb_link_badge.c`, `main/app/orb_link_badge.h` — the studio-open pill state
  through the existing note path (design Q's pick), opened/closed by two calls
- modify: `main/net/orb_studio.c` — only the two hook calls at the session's open/close that
  raise and drop the pill (the studio module already owns the session's lifecycle)
- modify: `main/net/words.en.json` — the row's two words (exact: `Link to account`, `Studio
  Mode`) and the pill's note text (exact: `Studio Mode is on for 15 minutes; send a design now`
  — the same key step 5 adds; here it is only reused, never reworded)
- modify: `tools/host_menu_test.py` — the row-order and label rows
- create: `tools/host_link_pill_test.py` — the pill state matrix (small; pure state, if the
  note path can be exercised through `orb_link_badge.c`'s host seam; if step 8's badge host
  seam suffices, extend `tools/host_orbchrome_test.py` instead and delete nothing)

## Contract

- The top row list grows by exactly one row, sitting after the phone-connect row and before the
  app run; `rows_top()` grows the same single +1; the exit row stays last.
- Unlinked press: enters PG_LINK verbatim — no new page, no duplicated QR code path.
- Linked press: one press → `orb_studio_start(true)` through the same door `act_studio` uses
  (`main/menu/menu_view.c:1032-1040`; O3's one-session rule holds), then the same
  `input_router_menu_exit()` the back
  row uses — the glass returns to the app it was worn on. The pill shows while the session is
  open and goes when it closes, including the close-by-idle and the relink-reopen (one pill,
  not two).
- Icon slots: `ICON_LINK_MAJOR` and `ICON_STUDIO_MAJOR` compile to the existing placeholder
  draw (whatever `label_top` shows for a row with no icon today); no art files owned here.
- The pill's note is the ruling-5 sentence, painted by the badge's own budget rules.

## Behaviour and edge cases

- Studio Mode already open, press again: re-arms the idle timer, no second session, no second
  pill (matches O3).
- Press during a setup boot: unlinked label, PG_LINK opens — the page already says what a setup
  boot can do; no special case invented here.
- Session ends while the menu is open: pill drops at the hook; the row's next label read says
  `Studio Mode` still (linked) — the state word is the link, not the session.
- The row must not appear while the glass is in knob-edit mode or the share/pair/reset cards are
  installed (the page table's existing gates).

## Acceptance criteria

1. `python3 tools/host_menu_test.py` → green with rows: the new row's two labels by state, the
   +1 row count, the exit row still last, PG_LINK/PG_STUDIO back_cur pins unmoved (6 and 7).
2. The pill suite (which of the two names above the step chose) → green: open/close/idle/
   relink matrix, exactly-one-note.
3. `python3 tools/host_err_words_test.py` + `tools/host_orb_page_words_test.py` → green on the
   new keys.
4. `make check-host` → green.
5. Bench (as-built note): linked orb → top row `Studio Mode`, one press returns to the worn app
   with the pill up; release → the row reads `Link to account` and opens the code+QR page.

## Out of scope

- Icon art (already drawn and generated: use the ids, never edit tools/ui_icons/** or main/assets/**); the carousel card hookup in main/display/** (the orchestrator wires it), the studio session machinery (step 5 — this step only
  calls its door and hooks its pill), the Settings rows (untouched), Orb Manager surfaces.
- Do not modify `main/net/orb_studio_core.*`, `main/display/**`.

## Notes

- The ruling says "not buried in Settings" — the row's placement is a top-page row, and the
  two service pages keep their entries: the finding was about reach, not about deleting doors.
- If you need a tool or library the image lacks, stop and ask under QUESTIONS; never vendor or
  download it at runtime as a workaround.
