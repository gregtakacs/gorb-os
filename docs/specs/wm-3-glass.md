# wm-3: the glass shows where the orb went (W3) and who just paired (W4)

## Goal

Slice WM (`docs/specs/wm-design.md`), the glass. wm-2 raises a "moved" flag when a try ends
`joined`; wm-1 gave the glass its own invite and the "paired" note. This step puts the **moved
card** on the glass (§3.1: a QR for `http://<new address>/#invite=<32 hex>`, the address in words,
up for 2 minutes or until a physical press or turn), shows **"Paired: <name>"** through the note
card when an invite pairing lands (§3.2), and adds the `orb.glass.*` words with their C copy (§3.3).

## Read first

- `docs/specs/wm-design.md` §3, §7 (the `orb.glass.*` rows).
- `docs/specs/k2b-3-glass.md` — how the reset card was added; this card is built the same way.
- `main/net/orb_net.h` — wm-1's `orb_net_invite_glass`, `orb_net_invite_glass_live`,
  `orb_net_invite_glass_cancel`, `orb_net_paired_note_take`; wm-2's `orb_net_wifi_moved_take`.
- `main/menu/menu_view.c`:
  - ~100–120 `page_t` (`PG_PAIR`, `PG_RESET`; append `PG_MOVED` just before `PG_N`);
  - ~2420–2660 the pairing card and the reset card (`menu_view_pair_gate`, `menu_view_reset_gate`,
    `s_reset_up`, `s_reset_painted`, the home switch and the F9 re-claim, `input_router_menu_exit`);
  - ~2848–2945 the QR (`QR_VER_MAX`, `qr_url`, `qr_build`, `paint_qr`) and ~1280–1295
    `about_qr_on`; where the URL is printed under the code (search `s_qr_url` / `hint_about`);
  - ~3130–3200 the repaint's `PG_PAIR` / `PG_RESET` branches; ~3840–3870 `s_pages[]`;
    `pos_restorable` (a card is never a restorable page).
- `main/menu/menu_view.h` ~140–160 — the gates' declarations.
- `main/input/input_router.c` ~700–730 — the gates in the poll, on the physical values.
- `main/app/orb_link_badge.h` ~19–30 — `orb_link_badge_note(text, ms)`.
- `main/net/orb_wtry.c` / `.h` (wm-2) — where the word table goes.
- `tools/host_menu_test.py` — the lifts and stubs (~88–260), the reset-gate tests, the QR tests.
- `tools/orb_page_words.py` ~205–212 — the exemptions for firmware-only word namespaces.
- `tools/host_om_words_test.py` or `tools/host_boot_words_test.py` — the "C copy pinned both ways"
  idiom.

## Files owned

- modify: `main/menu/menu_view.c`, `main/menu/menu_view.h` — `PG_MOVED`, `menu_view_moved_gate`, the paired note poll
- modify: `main/input/input_router.c` — the moved gate after the reset gate
- modify: `main/net/orb_wtry.c`, `main/net/orb_wtry.h` — `orb_wtry_word`, `orb_wtry_word_fill`
- modify: `main/net/words.en.json` — the three `orb.glass.*` entries
- modify: `tools/orb_page_words.py` — exempt `orb.glass.*`
- modify: `tools/host_menu_test.py` — the moved-card and note tests
- modify: `tools/host_wifi_try_test.py` — the word table pinned both ways
- modify: `tools/host_card_request_test.py` — its lifted router poll now holds the moved gate (stub, case 6)

## Contract

- `orb_wtry.h`: `const char *orb_wtry_word(const char *key);` (NULL for a key the table lacks) and
  `void orb_wtry_word_fill(char *out, size_t cap, const char *key, const char *name);` (`{name}`
  filled, cut to fit, always terminated, empty for an unknown key). The table holds exactly the
  `orb.glass.*` entries of `wm-design.md` §7, byte for byte.
- `menu_view.h`: `bool menu_view_moved_gate(int32_t delta, bool press, bool lpress);` with a
  comment in the style of the reset gate's.
- `input_router.c`: `if (menu_view_moved_gate(phys_delta, phys_pressed, phys_lpress)) { s_card_held = true; return; }`
  right after the reset gate.
- The gate, each poll:
  1. `orb_net_paired_note_take(name)` → `orb_link_badge_note(filled orb.glass.paired-note, 4000)`
     (whether or not the card is up).
  2. Not up: `orb_net_wifi_moved_take(ip)` true → `orb_net_invite_glass(hex)`; build the URL
     `http://<ip>/#invite=<hex>` and the words address `http://<ip>/`; up, `s_moved_until = now +
     120 s`, `idle_dim_activity("card")`, claim `PG_MOVED` and the home switch exactly as the reset
     gate does. No invite (false) → the card still comes up with `http://<ip>/` alone in the QR.
  3. Up: the share window open → return false (it outranks); any `delta != 0`, `press` or `lpress`,
     `now >= s_moved_until`, or `!orb_net_invite_glass_live()` while it showed an invite → down:
     `orb_net_invite_glass_cancel()`, the URL buffers wiped, `input_router_menu_exit()`, return
     false. Else paint on the edge and return true.
- The card's paint: title `orb.glass.moved-title` (Montserrat 48 as the other cards), the QR plane
  through `qr_build`/`paint_qr` (its `qr_url` answers the moved URL while the card is up, before the
  link and ABOUT cases), the address in words `http://<ip>/` where ABOUT prints its address, and
  the hint `orb.glass.moved-hint`. The words address never carries the fragment.
- `PG_MOVED` is reachable from no row and never restorable; while the pairing or reset card is up
  the moved gate is not reached (the router returns earlier), and the card stands under them.

## Behaviour and edge cases (tests in `tools/host_menu_test.py`, lifting the shipped code)

- moved flag → card up, the QR URL is `http://10.0.0.7/#invite=<32 hex>` (stubbed accessors),
  the printed address is `http://10.0.0.7/`; one invite minted.
- a press, a turn, a long press → down, the glass invite cancelled once, the menu exited once.
- 119 999 ms → still up; 120 000 ms → down.
- the invite used (live false) → down without a press.
- no invite available → the card shows the bare address QR and still comes down on a press.
- a paired note → `orb_link_badge_note` called once with `Paired: Kitchen phone`, 4000 ms; no
  second call on the next poll.
- the share window open → the gate returns false and the card does not repaint.
- the router: the moved gate is called with the `phys_*` values, after the reset gate (text pin).
- `host_wifi_try_test.py`: every `orb.glass.*` entry is in the C table with the same text and
  every table row is an entry (both ways), no em or en dash, ASCII only (the glass font).

## Acceptance criteria

1. `python3 tools/host_menu_test.py | tail -2` → all passed.
2. `python3 tools/host_wifi_try_test.py | tail -2` → all passed.
3. `python3 tools/orb_page_words.py --check` → ok; `python3 tools/host_auth_gate_test.py | tail -2` → pass.
4. `idf.py build 2>&1 | tail -3` → the build ends without an error.
5. `make check-host` → every suite ok.

## Out of scope

- The page (wm-5), Orb Manager (wm-6); any change to the pairing or reset cards' behaviour; the
  ABOUT and link QR behaviour (only the new first case in `qr_url`).
- Do not modify: `main/net/orb_auth.c`, `main/net/orb_net.c` (the accessors exist; if one is
  missing or wrong, stop and report it).

## Notes

- While you work, run only this step's own tests; run the verify command once at the end of the round, and again only after a fix.
- The glass is an LVGL task: never call into the network stack except through the `orb_net_*`
  accessors; the URL is built into static PSRAM buffers as the reset card's copy is.
- If you need a tool or library the image lacks, stop and ask under QUESTIONS; never vendor or
  download it at runtime as a workaround.
