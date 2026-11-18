# k2-4: the orb's glass — the pairing card, Settings' PAIRED page, the `.local` QR

## Goal

Slice K2 (ruling 55). The orb shows a pairing's 6-digit code and the caller's name over any page
and takes the **physical** knob's answer (press pairs, turn or long press cancels); Settings
lists the paired callers with their last use and removes one with two presses; the QR code and
the address under it point at `http://orb-xxxxxx.local/` so a new IP from the router keeps the
phone's pairing.

## Read first

- `docs/specs/k2-design.md` §3 step 3, §9.
- `main/net/orb_net.h` — k2-3's accessors (`orb_net_pair_on_glass`, `orb_net_pair_answer`,
  `orb_net_paired_count`, `orb_net_paired_row`, `orb_net_paired_remove_row`, `orb_net_local_url`).
- `main/menu/menu_view.c`:
  - 85–135 `page_t` (append new pages **just before `PG_N`**: stored page numbers keep their
    meaning), `menu_row_t`, `menu_page_t`;
  - ~600 the top page's rows (`{ "ABOUT", PG_ABOUT, NULL }`): PAIRED joins them, before ABOUT;
  - 1700–1800 the share card: `rows_share`/`title_share`/`hint_share` and
    `menu_view_share_gate(bool press)` — the pattern for a card forced over any page, called by
    the router on every poll, painting on the edge, claiming the knob;
  - ~900–925 the two-press arm pattern (`s_uninst_arm`, `s_cardrm_arm`);
  - 1953–2000 the QR (`QR_VER_MAX`, the URL it encodes, the address its painter prints);
  - ~2690 the page table.
- `main/app/orb_app.c` / `orb_app.h` — `orb_app_share_gate` (how the router reaches the share gate).
- `main/input/input_router.c` — where `orb_app_share_gate` is called in the poll, and k2-3's
  pairing-on-glass zeroing of synthetic events.
- `tools/host_menu_test.py` — what it already checks in `menu_view.c` (keep it passing).

## Files owned

- modify: `main/menu/menu_view.c`, `main/menu/menu_view.h` — the pairing card, PAIRED page, QR
- modify: `main/input/input_router.c` — call the pairing gate in the poll
- modify: `main/app/orb_app.c`, `main/app/orb_app.h` — only if the gate is reached the way the share gate is
- modify: `tools/host_menu_test.py` — add the checks below (do not weaken existing ones)

## Contract

- `bool menu_view_pair_gate(int32_t delta, bool press, bool lpress)` — called by the router's
  poll with the **physical** knob's consumed values (after k2-3 zeroed synthetic ones), before
  normal dispatch, the same way the share gate is. While `orb_net_pair_on_glass(...)` is true:
  it forces page `PG_PAIR` (title `PAIR`), paints on the edge, and answers true (the poll is
  spent). A press → `orb_net_pair_answer(true)`; a non-zero turn or a long press →
  `orb_net_pair_answer(false)`. When the pairing ends (paired, cancelled, expired) the card
  leaves the glass and the router returns to where the owner stood (`input_router_menu_exit`'s
  behaviour), once.
- The card's words (pure ASCII, fits the card's fold like the share card's):
  - title `PAIR`
  - the code large, as `123 456`
  - body `"<name>" (<kind>) wants to pair. If your screen shows the same number, press the knob. Turn it to cancel.`
- `PG_PAIRED` (title `PAIRED`): one row per caller `name · kind`, its label's second part the
  last use (`used today`, `used <n> days ago`, `never used`; computed from the orb's clock only
  when `orb_net_time_synced()`, else `used this boot`/`never used`), then `<- back`. With no
  callers: one inert row `nobody is paired`. A press on a caller row arms it (`press again to
  remove <name>`); a second press on the same row removes it (`orb_net_paired_remove_row`);
  moving off the row disarms. The row list is read fresh each repaint (a phone can pair or be
  removed while the page is open).
- QR: encodes `orb_net_local_url()` when it is non-empty (else today's IP URL); the address the
  painter prints under it is the `.local` name. Keep `QR_VER_MAX` large enough for
  `http://orb-xxxxxx.local/` (24 bytes; version 4 holds it at the current ECC — prove it with the
  qrcodegen capacity, do not guess).
- The page's hint for the PAIRED page: `rotate: choose   push: remove`.

## Behaviour and edge cases

- The pairing card wins over every page and every app, including an armed one; it does not
  win over the USB share window (the share window freezes the card; a pairing that times out
  meanwhile simply ends).
- A synthetic knob event (control channel, debug injection) can never answer the card (k2-3
  zeroes them; the gate only sees what the poll consumed from the knob ISR).
- Removing the caller that is in use right now is allowed.

## Acceptance criteria

1. `python3 tools/host_menu_test.py` → rc 0 and it now checks: `PG_PAIR` and `PG_PAIRED` sit
   after `PG_PHONE` and before `PG_N`; the top page has a `PAIRED` row; `menu_view_pair_gate`
   calls `orb_net_pair_answer(true)` only on a press and `(false)` on a turn or long press; the
   QR source uses `orb_net_local_url`.
2. `python3 tools/host_auth_gate_test.py && python3 tools/host_auth_test.py` → rc 0.
3. `make check-sandbox` → green (firmware builds).

## Out of scope

- No change to `orb_net.c` or `orb_auth.c` (k2-3's accessors are the interface; if one is
  missing or wrong, stop and report rather than editing them).
- The orb page (k2-5). No new settings, no other pages.
- Do not touch `tools/orb-manager/internal/firmware/`, `tools/orb-manager/cmd/orbpack`,
  `tools/orb-manager/packaging`, `.github/workflows/release.yml`.

## Notes

- This is on-device UI the sandbox cannot see; the bench check is the owner's. Keep the card
  in the share card's exact mechanism so it inherits its proven painting.
