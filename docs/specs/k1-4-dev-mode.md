# k1-4: developer mode — the Settings page, its two physical presses, the DEV badge

## Goal

Slice K1, step 4 of 6 (ruling 53's developer mode). The owner turns developer mode on or off
only on the orb: Settings > DEVELOPER, one press to arm, a second press to confirm, both from
the physical knob. Each change restarts the orb (k1-design decision 6), so held unsigned apps
load after it goes on (k1-3's boot rule) and stop after it goes off; they are kept, not
deleted. While it is on, a **DEV** badge stands on the glass over every app. `GET
/api/v1/status` reports `dev_mode`. No LAN route can change it.

## Read first

- `docs/specs/k1-design.md` decisions 5 and 6; orb-os-net ruling 53 ("Developer mode").
- `main/sign/orb_sigstore.h` (k1-2, k1-3): namespace `orb.sig` on partition `"storage"`.
- `main/menu/menu_view.c`: the page enum (append **just before `PG_N`**, after k1-2's
  `PG_CONFIRM`), `s_top[]` (~601), `rows_*`/`label_*`/`title_*`/`hint_*` for a small page such as
  DISPLAY (~780), the two-press arm pattern (`s_uninst_arm`, ~916 and ~1470: arm on the first
  press, act on the second press of the same row, disarm on moving off), the page table (~2667).
- `main/input/input_router.c` `poll_timer_cb`: k1-2's physical latch (`phys_press`).
- `main/app/orb_jobs.h` `orb_jobs_reboot_soon(why)` — the restart to use.
- `main/app/orb_map_credit.c` and `main/app/orb_carousel.c` (`orb_carousel_init`) — a label on
  `lv_layer_top()` with a `gfx_keepout_set` box; `main/gfx/orb_gfx.h` line ~187
  (`GFX_KO_CHIP, GFX_KO_CREDIT, GFX_KO_N`).
- `main/main.c` ~356 (`orb_carousel_init()` and the init order around it).
- `main/net/orb_net.c` `h_status` (~2282) and its frame-size comment.
- `tools/host_menu_test.py` — what it checks in `menu_view.c` (keep it passing).

## Files owned

- modify: `main/sign/orb_sigstore.c`, `main/sign/orb_sigstore.h` — `orb_sigstore_set_devmode`
- modify: `main/menu/menu_view.c`, `main/menu/menu_view.h` — the DEVELOPER row and `PG_DEV`
- modify: `main/input/input_router.c`, `main/input/input_router.h` — `input_router_press_physical()`
- create: `main/app/orb_dev_badge.c`, `main/app/orb_dev_badge.h` — the badge
- modify: `main/gfx/orb_gfx.h` — `GFX_KO_DEV` before `GFX_KO_N`
- modify: `main/main.c` — create the badge after the carousel
- modify: `main/net/orb_net.c` — `h_status` only: `"dev_mode"`
- modify: `main/CMakeLists.txt` — the new source
- modify: `tools/host_menu_test.py` — add the checks below, weaken none
- modify: `tools/orb-manager/internal/orbfake/device.go` — the fake's status carries `dev_mode` (the hub's device-contract test holds the two to each other)
- create: `tools/host_dev_mode_test.py` — structural lints for the badge, status and the physical rule

## Contract

- `esp_err_t orb_sigstore_set_devmode(bool on);` — writes `orb.sig`/`devmode` (u8) and commits;
  logs `ESP_LOGW("developer mode on|off (knob)")`.
- `bool input_router_press_physical(void);` — true while the poll being dispatched carries a
  press that came from the encoder (k1-2's `phys_press`), false for an injected one. Set before
  dispatch, cleared after.
- Top page: a row `{ "DEVELOPER", PG_DEV, NULL }` after APPS. `PG_DEV` (title `DEVELOPER`, hint
  `rotate: choose   push: change`) has two rows:
  - `developer mode:  off` / `developer mode:  on` (the selected-highlight on when on);
  - `<- back`.
- A **physical** press on the mode row arms it: the row reads
  `press again to turn on (unsigned apps run; restarts)` or
  `press again to turn off (unsigned apps stop; restarts)`. A second physical press on the
  armed row calls `orb_sigstore_set_devmode(!on)` and `orb_jobs_reboot_soon("developer mode")`,
  and the row reads `restarting...`. A turn, leaving the page, a long press, or an injected
  press disarms (an injected press never arms or confirms). A failed NVS write shows
  `could not save; nothing changed` and does not restart.
- `esp_err_t orb_dev_badge_init(void);` — when `orb_sigstore_devmode()` is true at boot, a
  `DEV` label on `lv_layer_top()`: white text on a red (`0xC62828`) pill, `lv_font_montserrat_20`,
  centred at the top of the round glass, 24 px down from the edge, never clickable, floating,
  and its box in `gfx_keepout_set(GFX_KO_DEV, ...)` so the direct-push compositor never paints
  over it. It is never hidden while the mode is on (the mode only changes with a restart). Off:
  nothing is created.
- `GET /api/v1/status` gains `"dev_mode":true|false`; re-measure and keep the frame comment true.

## Behaviour and edge cases

- The badge stands over every app, the menu and the cards (it is on the top layer, created once).
- Factory reset (`nvs_flash_erase_partition("storage")`) turns developer mode off: prove it by a
  lint that `orb_sigstore` opens namespace `orb.sig` on partition `"storage"` and that
  `net_factory_reset` still erases that whole partition.
- No HTTP handler, serial command or app API may call `orb_sigstore_set_devmode`: a lint greps
  every caller and allows only `menu_view.c`.

## Acceptance criteria

1. `python3 tools/host_dev_mode_test.py` → 0 failed (the lints above; the badge init creates
   the label only under `orb_sigstore_devmode()`; `GFX_KO_DEV` is set; `h_status` emits
   `dev_mode`; the arm and confirm both require `input_router_press_physical()`).
2. `python3 tools/host_menu_test.py` → 0 failed, with the DEVELOPER row and page checked.
3. `bash docs/specs/k1-idf-build.sh` → ok.
4. `bash docs/specs/k1-gate.sh` → green.

## Out of scope

- Any LAN, serial or Orb Manager control of developer mode. App install rules (k1-3, done).
- Do not change other pages' rows or their order, or any other handler in `orb_net.c`.
