# k2b-1: the auth core and the firmware gate — phones are person callers, factory reset over the LAN

## Goal

Slice K2b (orb-os-net ruling 55, the owner's amendments). In the pure C core
(`main/net/orb_auth.c` / `.h`, no IDF include), make a phone a person caller with every right
Orb Manager has, add the `RESET` route class for `/api/v1/factory`, `/factory/wait` and
`/factory/cancel`, and add the factory-reset state machine (request, wait, cancel, the card's
state, the knob's answer). In the firmware gate (`main/net/orb_net.c` / `.h`), serve the three
routes through the core, expose the card to the glass, run serial `RESET ALL`'s reset when the
knob confirms, refuse the `control` routes while a reset card is up, and add the IP-based page
URL. Every hostile case of `docs/specs/k2b-design.md` §10 that the core and the gate can show is a
host test. The glass (menu card, router) is k2b-2's.

## Read first

- `docs/specs/k2b-design.md` — all of it; §1–§5 and §10 are this step's contract.
- `docs/specs/k2-design.md` §3, §6, §8 — what K2 built and what stays.
- `main/net/orb_auth.h` — the whole header: the class enum, `orb_auth_t`, the pairing API to imitate.
- `main/net/orb_auth.c`:
  - ~40–70 the refusal table; ~225–300 `ROUTES[]` and `orb_auth_route_class`;
  - ~315–360 `PHONE_OK`, `scope_of_class`, `orb_auth_may`;
  - ~540–630 `orb_auth_check` (step 4's `factory` special case ~555 and ~580);
  - ~815–1045 the pairing state machine (`P_*`, `pair_prune`, `pair_drop`, `orb_auth_pair_begin`
    with its `pairing_busy`, `orb_auth_pair_on_glass`, `orb_auth_pair_answer`), `body_pre`,
    `body_scan`, `hex_field`, `deny`, `person_scopes` (~989), `orb_auth_clear` (~419).
- `main/net/orb_net.c`:
  - ~1120–1310 `net_factory_reset`, `RESET_ALL_INTENT_MAGIC`, `s_reset_all_intent`,
    `orb_net_apply_pending_factory_reset`; ~4440 serial `RESET ALL` (what a confirmed reset repeats);
  - ~2928 `NET_GATE_AP_IP`, ~3062 `rq->ap_ip = s_ap_up ? …` (the hotspot address rule);
  - ~3240–3460 `gate_is_json`, `gate_body`, `gate_pair_verb`, `h_pair_*`, `h_keys_create`
    (how a handler gets the verdict's caller `s_gate_idx`), `gate_pairing_on_glass`,
    `h_control_show`, `h_control_knob`;
  - ~5445 `h_factory` (today a refusal); ~9393–9440 the URI table (`/api/v1/factory` row);
  - ~9960–10060 the K2 accessors (`orb_net_pair_on_glass`, `orb_net_pair_answer`,
    `orb_net_local_url`) and ~10070–10135 the disabled-network stubs.
- `main/net/orb_net.h` ~215–245 — the K2 accessors' declarations.
- `tools/host_auth_test.py` — how the core is driven (the C probe and its `P.v(...)` verbs, the
  rights table ~760–790, the phone-mint test ~853–865, the pairing tests ~1050+) and its
  **mutation table**, whose entries string-match lines of `orb_auth.c`.
- `tools/host_auth_gate_test.py` — the class table it compiles (~235, ~370–410), §4 "factory reset
  is not a network verb" (~682–690), its MUTATIONS (~540+; `factory-lan-open`), the accessor
  declarations it pins (~745–760).

## Files owned

- modify: `main/net/orb_auth.h`, `main/net/orb_auth.c` — rights, class, codes, reset state machine
- modify: `main/net/orb_net.c`, `main/net/orb_net.h` — the three handlers, accessors, the confirmed reset, `orb_net_page_url`
- modify: `tools/host_auth_test.py` — new tests, the updated rights table, the mutation anchors
- modify: `tools/host_auth_gate_test.py` — the factory checks and mutations rewritten for the new door

## Contract

### The core: exactly `docs/specs/k2b-design.md` §1, §2, §3.1, §3.2 and §4

- `ORB_AUTH_RESET` appended after `ORB_AUTH_READ` in `orb_auth_class_t`.
- `ROUTES[]`: POST `/api/v1/factory` → `ORB_AUTH_RESET` (replacing its `NEVER` row); new rows POST
  `/api/v1/factory/wait`, POST `/api/v1/factory/cancel` → `ORB_AUTH_RESET`.
- `orb_auth_may`: `ORB_KIND_MANAGER`, `ORB_KIND_SDK`, `ORB_KIND_PHONE` → true for every class but
  `NEVER`; keys exactly as before (`scope_of_class(ORB_AUTH_RESET)` is 0). `PHONE_OK` deleted.
- `person_scopes(ORB_KIND_PHONE)` = all five scopes.
- `orb_auth_check` step 4: `NEVER` → 403 `forbidden`, no `factory` special case. The
  `not_over_lan` row deleted; the four new rows of §4 added verbatim.
- §3.2's C API verbatim (two defines, the enum, five functions); the state fields appended at the
  **end** of `orb_auth_t` (e.g. `uint8_t r_st, r_id[8], r_cid[8]; char r_name[ORB_AUTH_NAME_MAX+1];
  uint8_t r_kind; int64_t r_begin;`).
- Answer bodies exactly `{"state":"confirm","reset":"<16 hex>","expires":120}`,
  `{"state":"confirm"}`, `{"state":"resetting"}`, `{"state":"cancelled"}`; refusals through the
  same `deny(...)` the pairing routes use.
- `orb_auth_pair_begin`: after its body checks and `pair_prune`, a reset `WAITING`/`CONFIRMED` →
  409 `card_busy`, checked **before** `pairing_busy`.
- `orb_auth_clear` also resets the reset state. Ids compared with `orb_ct_eq`.
- A `reset_prune(a, now)` (expiry at 120 s, requester no longer in the list) runs at the top of
  every reset function and in `orb_auth_reset_on_glass`.

### The gate glue (`orb_net.c` / `orb_net.h`)

- `h_factory`: reads the body with `gate_body`, then under `s_auth_mu` calls
  `orb_auth_reset_request(&s_auth, s_gate_idx, gate_is_json(req), body, n, esp_timer_get_time()/1000, out, sizeof out)`
  and answers like `gate_pair_verb` (refusal via `gate_answer_refusal`, else `gate_send_json`).
  `h_factory_wait` and `h_factory_cancel` the same with their core functions. Log one `ESP_LOGW`
  when a card goes up naming nothing secret (`"factory: a reset card is up, the knob decides"`).
- URI table: the `/api/v1/factory` row stays (comment rewritten: a signed person request puts a
  card on the glass; the knob decides); new rows `/api/v1/factory/wait` and
  `/api/v1/factory/cancel`, POST, `h_factory_wait` / `h_factory_cancel`, registered through
  `h_gate` like every row.
- `orb_net.h` gains (and the disabled-network build stubs to `0`/nothing/`false`/`""`):
  - `int orb_net_reset_on_glass(char name[33], const char **kind);` — `ORB_RESET_NONE` (0),
    `ORB_RESET_WAITING` (1) or `ORB_RESET_CONFIRMED` (2); name and kind filled when not 0, emptied
    when 0 (as `orb_net_pair_on_glass` does). Callers include `orb_auth.h` for the enum values or
    compare against the documented numbers; declare the meaning in the header comment.
  - `void orb_net_reset_answer(bool yes);` — under `s_auth_mu` calls `orb_auth_reset_answer`; when
    it returns true, **after releasing the lock**, calls `net_reset_confirmed()`.
  - `bool orb_net_card_on_glass(void);` — true while a pairing card (`orb_auth_pair_on_glass`) or
    a reset card (WAITING or CONFIRMED) is up.
  - `const char *orb_net_page_url(void);` — `"http://<s_ip>/"` when the station has an address,
    else `"http://192.168.4.1/"` (`NET_GATE_AP_IP`) while the hotspot is up (`s_ap_up`), else `""`.
    A static buffer, like `orb_net_local_url`. **Keep `orb_net_local_url`** in this step (the menu
    still calls it; k2b-2 switches the menu and deletes it).
- `static void net_reset_confirmed(void)` (design §3.4): `s_reset_all_intent = RESET_ALL_INTENT_MAGIC;`
  `ESP_LOGW(TAG, "factory: confirmed on the knob — erasing at the next boot");`
  `ESP_LOGI(TAG, "RESET-ACK rebooting unconfigured");` `orb_svc_note_clean_reboot();` then a
  one-shot `esp_timer` (created once, static) whose callback calls `esp_restart()`, started for
  `2000 * 1000` µs. If the timer cannot be created or started, call `esp_restart()` directly (the
  intent is set; rebooting now is the honest fallback). It never calls `net_factory_reset()` or
  `nvs_flash_erase*` itself: the erase is the boot-top path's.
- `h_control_show` and `h_control_knob`: right after their `pairing_on_glass` refusal, a reset card
  (WAITING or CONFIRMED) → `gate_refuse(req, "reset_on_glass")`.

### `tools/host_auth_gate_test.py`

- Its class table and route compile: `/api/v1/factory`, `/factory/wait`, `/factory/cancel` are
  `RESET`; add `RESET` to its class-name lists in the enum's order; GET `/api/v1/factory` and
  unknown routes `NEVER`; no check names `not_over_lan` (delete the sentence checks).
- §4 becomes "a LAN factory reset only puts a card up": `h_factory` calls
  `orb_auth_reset_request(&s_auth` and contains none of `nvs_flash_erase`, `net_factory_reset(`,
  `esp_restart`, `s_reset_all_intent`; `RESET_ALL_INTENT_MAGIC` is assigned in exactly two places
  (the serial `RESET ALL` branch and `net_reset_confirmed`); `net_reset_confirmed(` is called only
  inside `orb_net_reset_answer`, and only after `orb_auth_reset_answer(` returned true;
  `orb_net_reset_answer` is the only caller of `orb_auth_reset_answer(`.
- Both control handlers refuse `reset_on_glass`.
- MUTATIONS: replace `factory-lan-open` with one that makes `h_factory` call `net_reset_confirmed()`
  directly (must be caught), and add one that drops the `true` check before `net_reset_confirmed()`
  in `orb_net_reset_answer`, and one that drops the `reset_on_glass` refusal in `h_control_knob`.

## Behaviour and edge cases (tests in `tools/host_auth_test.py`)

Rights and gate (through `orb_auth_check` with real signatures, the way existing tests sign):
1. A phone passes the gate on `APPS` (`/api/v1/apps/install`), `FIRMWARE` (`/api/v1/ota`),
   `DEBUG` (`/api/v1/log`), `FILES`, `WIFI`, `RESET` (`/api/v1/factory`). The rights table
   (~767–775) has `phone` wherever `manager` is, plus `apps`, `firmware`, `debug`, `reset` rows. A
   phone mints an `apps` key (200): the old "a phone minted an apps key" assertion is inverted.
2. `/api/v1/factory`: bearer key → 403 `forbidden`; signed key with all five scopes → 403
   `forbidden`; unsigned with `text/plain` → 401 `unpaired`; the same signed phone request twice →
   the second 401 `replayed`; time ±301 s → 401 `stale_time`; another boot → 401 `stale_boot`;
   a foreign Host → 421. Class of the three routes `ORB_AUTH_RESET`; GET `/api/v1/factory` NEVER.

State machine (a fake monotonic clock):
3. Request → 200, 16-hex id, `"expires":120`; `orb_auth_reset_on_glass` → WAITING, name and kind.
4. A second request (same caller; another caller) → 409 `card_busy`; the first card unchanged.
5. Request while a pairing is `P_BEGIN`, and while `P_CONFIRM` → 409 `card_busy`. Pairing begin
   while a reset waits, and while confirmed → 409 `card_busy`.
6. `answer(yes)` at +1499 ms → false, still WAITING; at +1500 ms → true, CONFIRMED; any later
   answer → false. Then wait → `resetting`; cancel → 409 `too_late`; a request → 409 `card_busy`.
7. `answer(no)` → NONE; wait → 410 `no_reset`.
8. Another caller's wait / cancel with my id → 410 `no_reset`; my card still WAITING.
9. Cancel by the requester → 200 `cancelled`; then wait 410; a press then → false.
10. +120 001 ms → NONE (wait 410); a press then → false.
11. Removing the requester (`orb_auth_remove_index`, and `orb_auth_paired_remove`) → NONE.
12. Bodies `{}`, `{"confirm":"all"}`, `{"confirm":"ALL","x":1}`, `{"confirm":1}`, not JSON →
    400; `text/plain` → 415; 513 bytes → 413; a `reset` that is not 16 lowercase hex → 400.
13. A key's index as `caller` → 403 `forbidden`, no card.
14. `orb_auth_clear` with a card up → NONE.

Mutations in `host_auth_test.py`: add entries that each break one guard and must be caught (the
arm-delay compare, `card_busy` in `pair_begin`, the requester-id check in wait, the key refusal in
request, the phone's `RESET` right). Where you change a line an existing entry anchors on
(`orb_auth_may`'s body, `PHONE_OK`, step 4's `factory` line), re-anchor it deliberately so it still
mutates the same guard, or delete it when the guard is gone (`not_over_lan`), and list which in
your report. Every mutation must still be caught.

## Acceptance criteria

1. `python3 tools/host_auth_test.py | tail -1` → `host_auth_test: N/N passed`.
2. `python3 tools/host_auth_test.py --mutations | tail -1` → `mutations: M/M caught`.
3. `python3 tools/host_auth_gate_test.py | tail -3` → all pass;
   `python3 tools/host_auth_gate_test.py --mutations | tail -1` → `mutations: M/M caught`.
4. `! grep -E '#include *[<"](esp_|freertos|nvs)' main/net/orb_auth.c main/net/orb_auth.h`.
5. `! grep -rn not_over_lan main/ tools/host_auth_test.py tools/host_auth_gate_test.py`.
6. The firmware builds: `( . "$IDF_PATH/export.sh" >/dev/null 2>&1 && idf.py build 2>&1 | tail -3 )`
   ends without `error:` (run it in a subshell, never in the shell that runs the Python suites:
   the IDF venv's python has no tzdata).
7. Every host suite passes except `make check-sandbox`'s named skips:
   `for t in tools/host_*_test.py; do case $t in *boot_overlay*|*host_json_test*|*host_mdns_test*) continue;; esac; python3 $t >/tmp/k2b.log 2>&1 || { echo FAIL $t; tail -20 /tmp/k2b.log; }; done`
   prints no `FAIL`.
   (`make check-sandbox` itself is not this step's gate: its Go suite compares the Go route table
   and refusal sentences with `orb_auth.c`, and the Go mirror is k2b-2's. Do not edit Go.)

## Out of scope

- `main/menu/`, `main/input/`, `main/net/settings.html`, `tools/host_menu_test.py`, anything
  under `tools/orb-manager/`, `apps/`, `tests/fixtures/`, `tools/bench/`. The glass, Go, the page
  and the bench tools are other steps.
- No change to signing, pairing crypto, the nonce store, API key scopes, bearer rules, serial
  `RESET ALL`, `net_factory_reset` or the boot-top apply.

## Notes

- The pairing state machine is the model: prune at every entry, `deny()` for refusals, the
  monotonic `now` in ms. `CONFIRMED` never expires within a boot (the orb restarts 2 s later).
- `s_auth_mu` is a recursive mutex; still release it before `net_reset_confirmed()` (it logs and
  touches the service layer).
- Keep K2's comment voice: short, saying why. Rewrite comments that say a phone may not install,
  that factory reset is NEVER, or that the LAN door is closed.
