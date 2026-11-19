# k2b-3: the orb's glass — the factory-reset card, the physical-knob guard, the IP QR

## Goal

Slice K2b (orb-os-net ruling 55, amended). k2b-1 gave the firmware the factory-reset state
machine and its accessors (`orb_net_reset_on_glass`, `orb_net_reset_answer`,
`orb_net_card_on_glass`, `orb_net_page_url`). This step puts the reset card on the glass — forced
over any page like K2's pairing card, answered **only by the physical knob** (a press after the arm
delay erases, a turn or long press cancels) — widens the router's erasure of synthetic knob events
to any card, and points the glass QR at the orb's IP (`orb_net_page_url`) instead of
`orb-xxxxxx.local`, deleting `orb_net_local_url`.

## Read first

- `docs/specs/k2b-design.md` §3.3, §3.4, §5, §10 (the "remote knob / injection" row).
- `main/net/orb_net.h` — k2b-1's accessors and their comments; `orb_net_local_url` (~241).
- `main/net/orb_net.c` — `orb_net_reset_on_glass`, `orb_net_reset_answer`, `orb_net_card_on_glass`,
  `orb_net_page_url`, `orb_net_local_url` (~10046) and its disabled-build stub (~10130).
- `main/menu/menu_view.c`:
  - ~85–110 `page_t` (`PG_PAIR` then `PG_N`: append `PG_RESET` just before `PG_N`);
  - ~1960–2075 the pairing card: `s_pair_up`, `s_pair_painted`, `rows_pair`/`label_pair`/
    `title_pair`/`hint_pair`, `pair_copy_build`, `menu_view_pair_gate` — the exact pattern to copy;
  - ~2240–2295 `qr_url`, `qr_build`; ~2405 the repaint's `PG_PAIR` branch; ~2480–2495 where the URL
    is printed under the code; ~2997–3050 `s_pages[]` (`[PG_PAIR] = …`);
  - ~2720–2745 `pos_restorable` (the card is never a restorable page).
- `main/menu/menu_view.h` ~110–130 — `menu_view_pair_gate`'s declaration and comment.
- `main/input/input_router.c` ~485–600 — the erasure block (`if (orb_net_pair_on_glass(...)) { s_inj_* = 0 …; s_ctl_* = 0 … }`),
  `phys_delta`/`phys_pressed`/`phys_lpress`, the share gate, and `menu_view_pair_gate(phys_…)`.
- `tools/host_menu_test.py` — how it lifts `menu_view.c` functions verbatim (~150–260 the lifts and
  stub declarations, ~846 the `orb_net_local_url` stub, ~1950–1962 the QR test, ~2050–2105 the
  pairing-gate tests, ~3120 the router text checks).
- `tools/host_auth_gate_test.py` ~745–780 — its pins on the router's erasure block and the K2
  accessor declarations; its `pairing-card-steers` mutation (~555).

## Files owned

- modify: `main/menu/menu_view.c`, `main/menu/menu_view.h` — `PG_RESET`, `menu_view_reset_gate`, the QR URL
- modify: `main/input/input_router.c` — erasure on any card; the reset gate in the poll
- modify: `main/net/orb_net.c`, `main/net/orb_net.h` — delete `orb_net_local_url` (and its stub) only
- modify: `tools/host_menu_test.py` — the reset-gate and QR tests
- modify: `tools/host_auth_gate_test.py` — its router pins follow the new erasure condition

## Contract

- `bool menu_view_reset_gate(int32_t delta, bool press, bool lpress)` in `menu_view.h` with a
  comment like the pairing gate's. Called by the router right after `menu_view_pair_gate(...)`,
  with the **physical** values: `if (menu_view_reset_gate(phys_delta, phys_pressed, phys_lpress)) return;`
- Behaviour, mirroring `menu_view_pair_gate`:
  - `orb_net_reset_on_glass(name, &kind)` is 0 → if the card was up, take it off once
    (`input_router_menu_exit()`, log once) and return false; else return false.
  - USB share window open (`CONFIG_ORB_USB_MSC` / `orb_usb_msc_window_open()`) → return false.
  - Otherwise claim `PG_RESET`, go home if needed, paint on the edge (once per card, again when a
    different requester's card replaces it, again when the state goes WAITING → CONFIRMED, and when
    a repaint put a normal page back), then: WAITING and `press` → `orb_net_reset_answer(true)`;
    WAITING and (`delta != 0` or `lpress`) → `orb_net_reset_answer(false)`; CONFIRMED → no answer
    at all (the knob is spent). Return true.
- The pairing gate keeps precedence: the router calls the pairing gate first; the two cards can't
  both be up (the core refuses with `card_busy`).
- Copy (k2b-design §3.3, verbatim): title `RESET`; WAITING body
  `"%s" (%s) asks to erase this orb: Wi-Fi, settings and pairings. Apps stay. Press the knob to erase. Turn it to cancel.`
  (name ≤ 32 bytes, kind ≤ 8 — size the buffer for the longest); WAITING row
  `press the knob to erase`; CONFIRMED body `Erasing. The orb restarts as a new orb in a moment.`
  and row `erasing…`. `PG_RESET` has no rows to choose (`rows` → 0, like `rows_pair`), is reachable
  from no row, and is not restorable.
- Router: the erasure block's condition becomes `orb_net_card_on_glass()` (pairing **or** reset
  card), erasing every `s_inj_*` and `s_ctl_*` exactly as today. Its comment says both cards.
- QR: `qr_url` returns `orb_net_page_url()` when non-empty, else writes `""` (no code to show);
  `qr_build`/the painter handle an empty URL by showing no code and no address (check what the
  painter does today when `qr_build` fails and keep that path). The comment says why the IP: many
  Android phones can't resolve `.local`, and the page's pairing belongs to the address the phone
  opened.
- `orb_net_local_url` deleted from `orb_net.c` (both builds) and `orb_net.h`; nothing calls it.
  `orb_mdns_hostname()` and the host check's `.local` name stay.

## Behaviour and edge cases (tests in `tools/host_menu_test.py`, lifting the shipped code)

1. No card → `menu_view_reset_gate` returns false and reads the state once.
2. WAITING → true, the page is `PG_RESET`, the hint is the WAITING copy with the stub's name and
   kind, the row says `press the knob to erase`.
3. WAITING + press → one `orb_net_reset_answer(true)`; + turn → one `answer(false)`; + long press →
   one `answer(false)`; press and turn in one poll → yes wins (as pairing).
4. CONFIRMED → true, the CONFIRMED copy, and press / turn / long press produce **no** answer.
5. The card going away → the first poll after returns false and exits the menu once; the next
   poll does nothing more.
6. Share window open → false, no answer.
7. Router text checks (in the style of the existing ~3120 checks): `menu_view_reset_gate(` is
   called with `phys_delta, phys_pressed, phys_lpress` and only after `menu_view_pair_gate(`; the
   erasure block's condition is `orb_net_card_on_glass()`; the reset gate is never handed `delta`,
   `pressed` or `lpress` (the folded values).
8. QR: with the stub's page URL `http://192.168.2.34/` `qr_url` gives exactly that; with `""` it
   gives `""`; no `.local` URL is produced. Replace the old `.local` QR test (~1950–1962) with these.

`tools/host_auth_gate_test.py`: its router pins check the erasure under `orb_net_card_on_glass()`;
keep the `pairing-card-steers` mutation working (re-anchor if its line moved) and add
`reset-card-hears-remote`: the reset gate fed the folded `delta, pressed, lpress` — must be caught
(by `host_menu_test.py` or this suite; say which). Drop its `orb_net_local_url` pin if it has one.

## Acceptance criteria

1. `python3 tools/host_menu_test.py | tail -2` → all passed.
2. `python3 tools/host_auth_gate_test.py | tail -3` → all passed; `--mutations | tail -1` → all caught.
3. `python3 tools/host_auth_test.py | tail -1` → all passed.
4. `! grep -rn "orb_net_local_url" main/ tools/host_menu_test.py tools/host_auth_gate_test.py`.
5. `grep -n "menu_view_reset_gate(phys_delta, phys_pressed, phys_lpress)" main/input/input_router.c` → one line.
6. `make check-sandbox` → green apart from its named skips (it builds the firmware first).

## Out of scope

- The auth core, the handlers, `net_reset_confirmed` (k2b-1's), the page, Go, the bench tools.
- No change to the pairing card's behaviour or copy, the PAIRED page, the share window.

## Notes

- The press that confirms erases the orb: the arm delay lives in the core (a press within 1500 ms
  of the request is ignored there); the gate just forwards the physical press.
- Keep stored page numbers stable: `PG_RESET` goes immediately before `PG_N`.
- `host_menu_test.py` lifts functions by regex: if you add a function the tests need, add its lift
  and any stub (`orb_net_reset_on_glass`, `orb_net_reset_answer`) the same way the pairing ones are.
