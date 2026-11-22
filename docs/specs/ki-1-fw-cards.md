# ki-1: one card on the glass across pairing, factory reset and the K1 confirm ask (firmware)

## Goal

K1 (`docs/specs/k1-design.md`) and K2/K2b (`docs/specs/k2-design.md`, `docs/specs/k2b-design.md`)
were built apart and are now merged on branch `integration`. Each slice keeps its own card off
the glass while its own card is up (K2b: `card_busy` between pairing and reset; K1: one confirm
ask at a time, `confirm_busy`), but nothing stops a pairing or reset card and a K1 confirm card
from being up together. This step makes it **one card on the glass at a time across all three**,
in the C firmware, with host tests for every cross pair. These are hostile cases (a LAN caller
racing the owner's knob), so the rules below are exact.

The three cards:

- **pairing** (K2): held while the auth core's pairing is `P_BEGIN` or `P_CONFIRM`;
- **reset** (K2b): held while the core's reset card is `ORB_RESET_WAITING` or `ORB_RESET_CONFIRMED`;
- **confirm** (K1, `main/app/orb_confirm.{c,h}`): held while an `orb_confirm_ask()` is in flight
  (asked and not yet consumed by its asker). Its askers are `h_ota` (firmware downgrade or
  unprovable version, `main/net/orb_net.c`) and the LAN app install worker (an older app,
  `main/app/orb_app_install.c`). Developer mode is NOT a confirm ask (it is the DEVELOPER page's two
  physical presses, K1-4); nothing about it changes here.

## Read first

- `docs/specs/k2b-design.md` §3.1, §3.2, §3.5, §4 — `card_busy`, the reset state machine, the
  control-route refusals; the same rules extended here.
- `docs/specs/k1-2-ota.md` — the confirm ask, `confirm_busy`.
- `main/net/orb_auth.h` (the `orb_auth_t` struct's tail, the reset API) and `main/net/orb_auth.c`
  — `orb_auth_pair_begin` (the `card_busy` check before `pairing_busy`, around the
  `reset_prune(a, now);  /* K2b §3.1: one card at a time */` line), `orb_auth_reset_request`
  (its `card_busy` check), the refusal code table at the top (`card_busy`, `reset_on_glass`,
  `pairing_on_glass` rows), `pair_prune`, `reset_prune`.
- `main/app/orb_confirm.h`, `main/app/orb_confirm.c`, `main/app/orb_confirm_core.c` — the ask,
  its mutex `s_mux`, `s_asker`.
- `main/net/orb_net.c` — `gate_auth_init`, `s_auth_mu` (a recursive mutex), `gate_pair_verb`,
  `h_factory`, `gate_pairing_on_glass`, `gate_reset_on_glass`, `h_control_show`,
  `h_control_knob`, and `h_ota`'s `ORB_CONFIRM_BUSY` → `409 {"error":"confirm_busy"}`.
- `main/input/input_router.c` — the poll's card block (already merged: it erases injected and
  control events while `orb_net_card_on_glass() || orb_confirm_pending(NULL, NULL, NULL)`).
- `tools/host_auth_test.py` (the driver verbs, `t_reset_card`, `t_vocab`, `MUTATIONS`),
  `tools/host_auth_gate_test.py` (text checks of `orb_net.c` and the router, `MUTATIONS`),
  `tools/host_confirm_test.py` (core tests, `lint_*`, `MUTATIONS`) — the test styles to follow.

## Files owned

- modify: `main/net/orb_auth.h`, `main/net/orb_auth.c` — the `ext_card` input, `orb_auth_card_held`, the `confirm_on_glass` code
- modify: `main/app/orb_confirm.h`, `main/app/orb_confirm.c` — the guard hook and `orb_confirm_busy`
- modify: `main/net/orb_net.c` — set `ext_card`, install the guard, the control routes' new refusal
- modify: `tools/host_auth_test.py`, `tools/host_auth_gate_test.py`, `tools/host_confirm_test.py` — the cross-card tests and mutations

## Contract

### Auth core (`orb_auth.h` / `orb_auth.c`, stays pure C: no ESP-IDF, FreeRTOS or NVS include)

1. Append one field to the **end** of `orb_auth_t` (after `r_begin`):
   ```c
   /* Integration (ki-1): another card — K1's confirm ask — holds the glass. An INPUT, set by
    * orb_net under s_auth_mu immediately before orb_auth_pair_begin / orb_auth_reset_request and
    * cleared right after; never in the blob, never set by the core itself. */
   bool     ext_card;
   ```
   If a host test pins `sizeof(orb_auth_t)` or the blob layout, the blob layout must not change
   (the field is not saved); update only a size pin, and say so in the report.
2. New function, declared next to the reset API:
   ```c
   /* Integration (ki-1): true while the pairing card (P_BEGIN or P_CONFIRM) or the reset card
    * (WAITING or CONFIRMED) holds the glass, after pruning both against `now` (monotonic ms) —
    * the question K1's confirm ask asks before it may arm. */
   bool orb_auth_card_held(orb_auth_t *a, int64_t now);
   ```
   It calls `pair_prune(a, now)` and `reset_prune(a, now)` (the same pruning the two request
   functions do) and returns `a->r_st != ORB_RESET_NONE || a->p_st == P_BEGIN || a->p_st == P_CONFIRM`.
   `a == NULL` → false.
3. `orb_auth_pair_begin`: `a->ext_card` → **409 `card_busy`**, checked at the same place as the
   existing reset check (after `cap_hit`, before `pairing_busy`), so the order of refusals is:
   … `full`/cap → `card_busy` (reset or ext_card) → `pairing_busy`.
4. `orb_auth_reset_request`: `a->ext_card` → **409 `card_busy`**, in the existing busy condition
   (after the body and caller checks, so a key still gets `forbidden` and a bad body `bad_request`
   first, exactly as today).
5. New refusal code row in the code table, beside `reset_on_glass`:
   `{ "confirm_on_glass", 409, "a confirmation is waiting on the orb's screen" }`.
   `orb_auth_status_of("confirm_on_glass")` = 409, `orb_auth_sentence` the sentence verbatim.

### Confirm ask (`orb_confirm.h` / `orb_confirm.c`)

6. New declarations in `orb_confirm.h` (glue section):
   ```c
   /* Integration (ki-1): the other cards' guard. `enter` is called by orb_confirm_ask BEFORE it
    * takes its own lock and returns true when another card (a pairing or a factory reset)
    * holds the glass; `leave` is called after the ask has armed (or refused) and released its own
    * lock. orb_net installs the pair: enter takes s_auth_mu and asks orb_auth_card_held, leave
    * gives s_auth_mu back. Lock order everywhere: s_auth_mu, then the confirm lock — never the
    * other way round. NULL hooks (no guard installed) mean no other card can exist. */
   void orb_confirm_install_guard(bool (*enter)(void), void (*leave)(void));
   /* Integration (ki-1): true while an ask is in flight — armed and not yet consumed by its
    * asker (the card is up, or its answer is on its way back). Takes only the confirm lock, so a
    * caller holding s_auth_mu may call it (the lock order above). */
   bool orb_confirm_busy(void);
   ```
7. `orb_confirm_ask`: after the LVGL-task check, call `enter` (when installed) and keep its
   result; take `s_mux`; if `enter` said another card is up → release `s_mux`, call `leave`,
   return **`ORB_CONFIRM_BUSY`** without touching the core; otherwise arm exactly as today, set
   `s_asker`, release `s_mux`, then call `leave` before the wait loop (never hold `s_auth_mu`
   while waiting). Every path that called `enter` calls `leave` exactly once, including the
   malformed-ask and core-busy paths.
8. `orb_confirm_busy()`: under `s_mux`, `s_asker != NULL || orb_confirm_core_poll(&s_core, now) == ORB_CONFIRM_CORE_PENDING`.

### orb_net.c

9. `gate_pair_verb` and `h_factory`: while holding `s_auth_mu`, set
   `s_auth.ext_card = orb_confirm_busy();` immediately before the core call and
   `s_auth.ext_card = false;` immediately after it.
10. Two static functions, installed with `orb_confirm_install_guard` in `gate_auth_init` right
    after `s_auth_mu` is created successfully:
    - `net_confirm_guard_enter`: `xSemaphoreTake(s_auth_mu, portMAX_DELAY)` and return
      `orb_auth_card_held(&s_auth, esp_timer_get_time() / 1000)`;
    - `net_confirm_guard_leave`: `xSemaphoreGive(s_auth_mu)`.
11. `h_control_show` and `h_control_knob`: after the `reset_on_glass` line, add
    `if (orb_confirm_pending(NULL, NULL, NULL)) return gate_refuse(req, "confirm_on_glass");`
    (same position in both, so the refusal order is parse → `pairing_on_glass` →
    `reset_on_glass` → `confirm_on_glass` → the rest). Include `orb_confirm.h` if not included.
12. Nothing else in `h_ota` or `orb_app_install.c` changes: a confirm ask refused by the guard
    comes back `ORB_CONFIRM_BUSY`, which `h_ota` already answers `409 {"error":"confirm_busy"}`
    and the app install already refuses with `another question is on the orb's glass; try again`.

## Behaviour and edge cases (each one is a test)

C core (`tools/host_auth_test.py`, through the driver; add verbs as needed, e.g. `ext <0|1>` to
set `A.ext_card` and `held <ms>` to call `orb_auth_card_held`):

- `ext_card` set → a pair begin answers 409 `card_busy` (not `pairing_busy`), no pairing starts
  (`p_st` stays none; the glass shows nothing); cleared → the same begin succeeds.
- `ext_card` set → a reset request from a person answers 409 `card_busy`, no card
  (`rglass` none); from a key still 403 `forbidden`; a bad body still 400 `bad_request`.
- `ext_card` set while a pairing is already `P_CONFIRM` → a second begin is `card_busy`
  (ext_card is checked first) and the existing pairing is unchanged.
- `orb_auth_card_held`: false on a fresh core; true after a begin (P_BEGIN, not revealed); true
  after reveal (P_CONFIRM); false once that pairing expired (move the clock past its window) or
  ended; true while a reset card waits; true after its confirming press (CONFIRMED); false after a
  turn cancels it, after its 120 s TTL, after the requester's cancel.
- `confirm_on_glass` is in the vocabulary with 409 and its sentence (extend `t_vocab`'s table).
- Mutations (add to `MUTATIONS` in `host_auth_test.py`, each must be caught): the pair-begin
  `ext_card` check removed; the reset-request `ext_card` check removed; `orb_auth_card_held`
  forgetting `P_BEGIN`; forgetting `ORB_RESET_CONFIRMED` (e.g. `r_st == ORB_RESET_WAITING`
  instead of `!= ORB_RESET_NONE`); not pruning first.

Glue text checks (`tools/host_auth_gate_test.py` for `orb_net.c` and the router;
`tools/host_confirm_test.py` for `orb_confirm.c`), each with a mutation that the check catches:

- `gate_pair_verb` and `h_factory` each set `s_auth.ext_card = orb_confirm_busy();` before their
  core call and clear it after, inside the `s_auth_mu` take/give pair.
- `gate_auth_init` installs `orb_confirm_install_guard(net_confirm_guard_enter, net_confirm_guard_leave)`
  after the mutex exists; the enter function takes `s_auth_mu` and returns `orb_auth_card_held(`;
  the leave function gives it.
- Both control handlers refuse `confirm_on_glass` on `orb_confirm_pending(NULL, NULL, NULL)`,
  after `reset_on_glass`.
- `orb_confirm_ask` calls the enter hook before `pthread_mutex_lock(&s_mux)`, returns
  `ORB_CONFIRM_BUSY` when it said true, and calls the leave hook before the wait loop (the
  `xTaskNotifyWait` loop) on every path; `orb_confirm_busy` reads `s_asker` under `s_mux`.
- The router's erasure condition names both `orb_net_card_on_glass()` and
  `orb_confirm_pending(NULL, NULL, NULL)` (already merged; pin it), and the three gates
  (`orb_app_confirm_gate`, `menu_view_pair_gate`, `menu_view_reset_gate`) are each called once on
  `phys_delta, phys_pressed, phys_lpress`.

## Acceptance criteria

1. `python3 tools/host_auth_test.py | tail -1` → `host_auth_test: N/N passed`;
   `python3 tools/host_auth_test.py --mutations | tail -1` → `mutations: M/M caught`.
2. `python3 tools/host_auth_gate_test.py` passes; `--mutations` → all caught.
3. `python3 tools/host_confirm_test.py` passes (and its `--mutations` if it has the flag).
4. The firmware builds: `( . "$IDF_PATH/export.sh" >/dev/null 2>&1 && idf.py build )`.
5. Every other host suite still passes (`make check-sandbox`; never source export.sh before it in
   the same shell), and `sh docs/specs/s3-gotest.sh` is green.
6. `grep -E '#include *[<"](esp_|freertos|nvs)' main/net/orb_auth.c main/net/orb_auth.h` finds nothing.

## Out of scope

- Go code (`tools/orb-manager/**`): the next step mirrors this in orbauth and orbfake.
- The menu (`main/menu/**`), the router (`main/input/**`), `main/app/orb_app_install.c`, the
  confirm core `orb_confirm_core.c` — no change needed; do not edit them.
- Any new HTTP route, any change to `card_busy`, `pairing_busy`, `confirm_busy` wording.

## Notes

- The firmware's httpd serves one request at a time, so while `h_ota` waits on the knob no
  pair/begin can even arrive; the cross-card rule still matters for the app install worker (its
  own task) and must hold regardless — do not reason it away.
- `s_auth_mu` is recursive, created by `xSemaphoreCreateRecursiveMutex`; use the same
  `xSemaphoreTake/Give` calls the file already uses with it.
- Do not weaken or delete any existing check. Where an existing pin legitimately changes (a struct
  size), update it and name it in the report.
