# Every card takes the glass over any app, and gives it back

## Goal

Bench finding F4 (integration-16cdceba on Bronze, 2026-11-19): with the clock app on the glass the
K1 confirm cards (OLDER FIRMWARE, OLDER APP) were never seen; the orb waited its 60 s and refused.
With Settings on the glass the same card appeared at once. Cause: `menu_view_confirm_gate()`
(`main/menu/menu_view.c` ~2084–2102) claims the menu's page and paints the card on the MENU's
screen, but never brings that screen onto the glass. The pairing card (`menu_view_pair_gate`,
~2169) and the factory-reset card (`menu_view_reset_gate`, ~2291) already do
(`if (input_router_current() != orb_app_home()) input_router_home();`) and give the glass back
with `input_router_menu_exit()` when they end. This step makes the confirm card do the same, makes
all three cards wake a dimmed glass, and makes the claim beat an app-picker carousel in flight.

## Read first

- `main/menu/menu_view.c`: `menu_view_share_gate` (~2031), `menu_view_confirm_gate` (~2063–2102),
  `menu_view_pair_gate` (~2169–2230), `menu_view_reset_gate` (~2291–2360), and `repaint()`'s confirm
  branch (~2707–2742): the card paints whenever an ask is pending, whatever `s_pg` says.
- `main/input/input_router.c`: the poll's gate order (~497–612), `set_screen()`'s
  `s_before_shell` memory (~330–342), `input_router_home()` (~810) and `input_router_menu_exit()`
  (~820), the requested-screen path's strip aborts (~620–632).
- `main/app/orb_confirm.c` (`orb_confirm_pending`, `orb_confirm_answer`) and `main/power/idle_dim.h`
  (`idle_dim_activity(const char *why)`, `idle_dim_dimmed()`); `main/display/orb_strip.h`, `main/menu/theme_strip.h`.
- `tools/host_menu_test.py`: how it lifts `menu_view_pair_gate`/`menu_view_reset_gate` (~172), its
  `input_router_home` / `input_router_menu_exit` fakes (~490–505), and the pairing/reset card tests
  (~2230–2370) that already run "with an app on the glass" (`g_current = NULL; g_home_of = …`).
  `--root DIR` and `--mutations` already exist there.
- `tools/host_confirm_test.py`: its router and menu lints (~270–330).

## Files owned

- modify: `main/menu/menu_view.c` — the confirm gate; the idle wake in the three card gates
- modify: `main/input/input_router.c` — `input_router_home()` aborts a carousel in flight
- modify: `tools/host_menu_test.py` — lift and test the confirm gate; the wake checks; new mutations
- modify: `tools/host_confirm_test.py` — only if one of its lints pins text this step changes

## Contract

1. `menu_view_confirm_gate(delta, press, lpress)`, while an ask is pending:
   - on the FIRST poll that finds the ask (the up-edge), remembers the page under the card
     (`s_confirm_prev`, as today) and whether the glass showed some entry other than home
     (`input_router_current() != orb_app_home()`) in a new `static bool s_confirm_took`;
   - claims the page (`s_pg = P(PG_CONFIRM); s_cur = 0;`) BEFORE any screen switch, the pairing
     card's order, and then, on every poll that finds the glass off home, calls
     `input_router_home()` (the same `!=` guard the pairing card uses, so it re-asks if anything
     moved the glass while the card is up);
   - on the up-edge only, calls `idle_dim_activity("card")` so a dimmed glass lights for the card;
   - paints and answers exactly as today: press → `orb_confirm_answer(true)`; turn or long press →
     `orb_confirm_answer(false)`; returns true (the poll is spent).
2. When the ask is no longer pending and the card was up:
   - if `s_confirm_took` is set: clear it, drop `s_confirm_prev`, and call
     `input_router_menu_exit()` — the glass goes back to the entry it showed before the card (the
     router's `s_before_shell`), the pairing card's way out;
   - otherwise (the card came up over the menu itself): restore `s_confirm_prev` as today and
     `repaint()`;
   - return false (the poll is the dial's again). This happens once per ask, not on every later poll.
3. `menu_view_pair_gate` and `menu_view_reset_gate`: on their own up-edge (`!was_up` → up), call
   `idle_dim_activity("card")` once. Nothing else in them changes.
4. `input_router_home()`: before `set_screen(orb_app_home(), true)`, abort a carousel in flight the
   way the requested-screen path does: `if (orb_strip_active()) orb_strip_abort();` and
   `if (theme_strip_active()) theme_strip_abort();`, then the existing `orb_carousel_cancel();
   disarm_all();`.
5. Answering still hears only the PHYSICAL knob: the router keeps handing the gates `phys_delta`,
   `phys_pressed`, `phys_lpress`; do not touch that wiring or the one-card rule.

## Behaviour and edge cases

- Confirm asked while an app (the clock) is current → the glass switches to home with the card on
  it; the owner presses → the ask is answered yes; the next poll sees no ask → the glass returns to
  the clock.
- Confirm asked while Settings (home) is current, on some sub-page → no screen switch; the card
  covers the page; when it ends the same sub-page comes back (today's behaviour).
- The ask times out with nobody touching the knob → same exits as above.
- A second ask after the first ended starts fresh (`s_confirm_took` recomputed on its own up-edge).
- The glass dimmed when the ask arrives → it lights (one `idle_dim_activity` per card, not per poll).
- An app-picker or theme carousel in flight when a card arrives → aborted, the card shows.

## Acceptance criteria

1. In `tools/host_menu_test.py`, lift `menu_view_confirm_gate` beside the pair and reset gates, with
   fakes for `orb_confirm_pending` (settable pending, title, body, seconds left) and
   `orb_confirm_answer` (records yes/no), and a fake `idle_dim_activity` that counts calls. New checks,
   each a named `ck(...)`:
   - ask pending with an app current → the gate returns true, `s_pg == &s_pages[PG_CONFIRM]`,
     `g_homes == 1`, one `idle_dim_activity` call; a second poll → still true, no second wake, no
     second home switch (the fake home leaves `g_current` on home);
   - press on it → one yes; turn → one no; long press → one no;
   - ask ends → the next poll returns false and calls `input_router_menu_exit()` exactly once; a
     further poll calls nothing;
   - ask pending with home current on some page P → no `input_router_home`, card page claimed; ask
     ends → `s_pg` is P again, no `input_router_menu_exit`;
   - the pairing card and the reset card over an app each wake the glass once on their up-edge.
   - New mutations in its `--mutations` list, each caught: the confirm gate's `input_router_home()`
     call removed; its `input_router_menu_exit()` removed; the up-edge wake removed from each of the
     three gates.
2. `python3 tools/host_menu_test.py` → passes; `python3 tools/host_menu_test.py --mutations` → every mutant caught.
3. Against the pre-fix tree the new confirm checks FAIL: `T=$(mktemp -d); git archive c2b6649e | tar -x -C "$T"; python3 tools/host_menu_test.py --root "$T"` → non-zero exit naming the confirm card checks (the NEW test file, run with `--root` pointing at the old tree).
4. `python3 tools/host_confirm_test.py` → passes.
5. The full gate: `bash docs/specs/i4-gate.sh` → `i4-gate: green`.

## Out of scope

- The share card (D38) is unchanged. No change to `orb_confirm.c`, `orb_confirm_core.c`, the one-card
  rule, the wording of any card, or which knob values answer.
- No change to the OTA or app-install askers.
- Do not modify `docs/specs/i4-gate.sh`.

## Notes

- The fake `input_router_home` in host_menu_test sets `g_current = g_home_of`; keep that shape for
  the new checks so "parks once" and "parks every poll" stay distinguishable.
- `idle_dim_activity` is called on the LVGL task by the router itself every touching poll, so calling
  it from a gate (same task) is safe; do not add a new idle_dim API.
- If the menu's show hook (run by `input_router_home` → `set_screen`) resets `s_pg`, the card still
  paints (repaint's confirm branch keys on the pending ask), and the next poll re-claims `s_pg`. Do
  not let that later poll overwrite `s_confirm_prev`: only the up-edge records it.
