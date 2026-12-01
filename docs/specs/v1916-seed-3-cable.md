# v1916-seed-3: the cable's SEEDAPP lines carry the other apps into the unlinked order

## Goal

Slice v1916-seed (docs/app-platform-plan.md §72), step 3 of 3. An orb set up at `/setup` without an
account gets its seed over the cable: today `SEED <hex-origin> <sha-app> <sha-theme>` (BF5/BF13,
docs/specs/bf-v191-bench-fixes-firmware.md §5, §13) carries the clock and one theme, and the hashes
from the cable bind the bytes. This step adds the other apps the same way: the page sends one
`SEEDAPP <slug> <sha-app>[ <sha-theme>[ <sha-theme>]]` line per app BEFORE `SEED`; the orb stages
them in RAM, and `SEED` commits them with the order, in one NVS commit, as a second key beside the
order record. At the order's boot, `run_order` builds the full seed (step 1's `orb_studio_core_order_seed`
with the staged list) and step 2's `run_seed` installs it, every file fetched without a token
by its hash at `/api/orb/v1/seed/<sha>` (the clock and its worn theme keep `/seed/app` and `/seed/theme`).
Firmware without the verb ignores SEEDAPP and takes SEED exactly as before, so an old orb and a new
page, or a new orb and an old page, both still get the clock.

## Read first

- `docs/specs/v1916-seed-1-core.md` "The cable's app list" — `orb_studio_order_apps_t`,
  `orb_studio_core_seedapp_line`, `orb_studio_core_order_apps_check`, `_write`, `_read`,
  `ORB_STUDIO_ORDER_APPS_KEY`, `ORB_STUDIO_ORDER_APPS_REC_MAX`, the new `orb_studio_core_order_seed`.
- `docs/specs/bf-v191-bench-fixes-firmware.md` §5 and §13 — the SEED order's rules (they all stay).
- `main/net/orb_net.c` 5470-5490 — the `SEED` verb dispatch (imitate for `SEEDAPP`).
- `main/net/orb_studio.h` — `orb_studio_seed_serial`'s declaration (add the new one beside it).
- `main/net/orb_studio.c`: 185-195 (`s_order`, the order state), 2085-2110 (`run_order`),
  2570-2620 (`order_put`, `order_get`), 2655-2670 (the radio task's order write/erase), 2700-2730
  (`orb_studio_init`: the order read, the three-boot give-up and its glass word), 2915-2950
  (`orb_studio_seed_serial`).
- `main/net/orb_claim_words.h` 105-115 — `ORB_STUDIO_W_SEED_GAVE_UP`.
- `tools/host_studio_test.py` 1860-1900 — the lints on the order and the SEED verb.

## Files owned

- modify: `main/net/orb_net.c` — the `SEEDAPP` verb dispatch, beside `SEED`
- modify: `main/net/orb_studio.h` — `orb_studio_seedapp_serial`
- modify: `main/net/orb_studio.c` — the staging, the SEED commit of both keys, the order's apps at boot, run_order
- modify: `main/net/orb_claim_words.h` — one new glass word
- modify: `tools/host_studio_test.py` — lints for all of it

## Contract

### The serial verb

```
SEEDAPP <slug> <sha-app>[ <sha-theme>[ <sha-theme>]]      ->  SEEDAPP-ACK | SEEDAPP-NAK bad-app
```

- `orb_net.c`: `if (vlen == 7 && !memcmp(line, "SEEDAPP", 7))` →
  `ESP_LOGI(TAG, "%s", orb_studio_seedapp_serial(vlen < strlen(line) ? operand : NULL));` and
  `return true;`, placed next to the `SEED` arm (the `SEED` arm tests `vlen == 4`, so the two never meet).
- `orb_studio.h`: `const char *orb_studio_seedapp_serial(const char *operand);` with a comment in the
  SEED declaration's style.
- `orb_studio.c`: `EXT_RAM_BSS_ATTR static orb_studio_order_apps_t s_seed_stage;` touched only by
  `orb_studio_seedapp_serial` and `orb_studio_seed_serial` (both run on the radio task: no lock).
  `orb_studio_seedapp_serial`: `orb_studio_core_seedapp_line(operand, &s_seed_stage)` → NULL:
  `"SEEDAPP-ACK"`; else `"SEEDAPP-NAK bad-app"` (the stage is unchanged). Nothing is written to flash.

### SEED commits the staged list

In `orb_studio_seed_serial`, in today's order of checks, and every return path clears the stage
(`memset(&s_seed_stage, 0, sizeof s_seed_stage)`) before it answers:
1. `orb_studio_core_seed_line` refuses → `SEED-NAK bad-origin` (as today).
2. a staged list (`s_seed_stage.n > 0`) that `orb_studio_core_order_apps_check(&o, &s_seed_stage)` refuses → `"SEED-NAK bad-app"`.
3. `has-clock`, `no-card`, a held linked order (`SEED-ACK`, the claim wins) exactly as today.
4. `order_put(&o, n ? &s_seed_stage : NULL)` writes BOTH keys in ONE `nvs_commit`: the order record
   (`ST_KEY_ORDER`, unchanged format) and the apps record (`ORB_STUDIO_ORDER_APPS_KEY` = "seedapps",
   `orb_studio_core_order_apps_write`), or erases "seedapps" when there is no list.
   `order_put(NULL, NULL)` erases both. Its buffers are not on the radio task's stack past 256 B
   (use a static for the 640-byte apps record).
5. RAM: `s_order` and a new `EXT_RAM_BSS_ATTR static orb_studio_order_apps_t s_order_apps;` set
   together under `lock()` (as `s_order` is today).
6. `SEED-ACK` only after the commit (as today).

### The order at boot (`orb_studio_init`) and its run

- `order_get` also reads "seedapps" (into a static buffer) when the order is UNLINKED:
  `orb_studio_core_order_apps_read` true → `s_order_apps`; false (garbage) → the order stands with
  the clock alone, "seedapps" is erased in the same commit as any other init write, log
  `seed order: the app list is unreadable; the clock alone`. A "seedapps" key beside a LINKED order is ignored and erased.
- The give-up after `ORB_STUDIO_ORDER_TRIES` boots erases both keys; the glass says
  `ORB_STUDIO_W_SEED_GAVE_UP_APPS` when the order carried an apps list, else today's `ORB_STUDIO_W_SEED_GAVE_UP`.
- The radio task's order write/erase (`s_pend_order`) writes/erases both keys the same way.
- `run_order`: copy `s_order` and `s_order_apps` under one lock; for UNLINKED,
  `orb_studio_core_order_seed(&o, s_order_apps.n ? &apps : NULL, &sd)` (both copies EXT_RAM statics,
  never on the stack); then `seed_alone(&sd, client_anon(o.origin), true)` as today.
- `order_clear` clears `s_order_apps` with `s_order`.

### Glass word (`main/net/orb_claim_words.h`, beside ORB_STUDIO_W_SEED_GAVE_UP)

```c
#define ORB_STUDIO_W_SEED_GAVE_UP_APPS "Couldn't get the starter apps: install them from Orb Manager"
```

## Behaviour and edge cases (hostile cable input; expected outcome)

- SEEDAPP with "radar", a 63-hex hash, a fourth hash, a trailing space, no operand → `SEEDAPP-NAK bad-app`, stage unchanged.
- SEEDAPP news twice → the second replaces the first (the page may resend); `SEEDAPP-ACK` both times.
- SEEDAPP lines and then no SEED → nothing is written; a reboot forgets them.
- SEED after a staged clock whose app hash or first theme is not SEED's → `SEED-NAK bad-app`, nothing written, stage cleared.
- SEED with no SEEDAPP before it → exactly today's behaviour and record; "seedapps" erased if a stale one was there.
- SEED on an orb with the owner's clock → `SEED-NAK has-clock` as today (stage cleared). (Owner question in the slice report.)
- A torn/hostile "seedapps" record at boot → the order runs with the clock alone; the record is erased.
- A power loss between SEED's two writes cannot happen: one commit.
- Unlinked fetches stay token-less with `x-orb-firmware` (BF5), sizes from each answer's Content-Length within the door's ceiling (step 2 already uses `size` 0 → adopt).

## Tests (tools/host_studio_test.py, lints named "V16 cable ...", plus the existing §5/§13 lints kept green)

1. the verb dispatch: `vlen == 7 && !memcmp(line, "SEEDAPP", 7)` calls `orb_studio_seedapp_serial` and logs its answer;
2. SEEDAPP touches no NVS, only `s_seed_stage`; only the two serial functions reference `s_seed_stage`;
3. every return of `orb_studio_seed_serial` is preceded by the stage's clear (count the `return` statements and the clears);
4. the apps check comes before `order_put`, and `SEED-ACK` after a successful `order_put`;
5. `order_put` writes or erases "seedapps" before its single `nvs_commit`;
6. the existing lint "flash: the order is written only by ..." still lists exactly
   `orb_studio_nvs_on_radio` and `orb_studio_seed_serial`;
7. init: garbage "seedapps" erased and logged; give-up erases both and picks the apps word when there was a list;
8. `run_order` passes the apps (`orb_studio_core_order_seed(&o, ` with the apps) and still runs `seed_alone(&sd, client_anon(o.origin), true)`.
Add mutants for: the stage not cleared on the has-clock return, SEEDAPP writing flash, `order_put` committing before the apps key.

## Acceptance criteria

1. `python3 tools/host_studio_test.py` → rc 0; `--mutations` → every mutant killed
2. `. "$IDF_PATH/export.sh" >/dev/null 2>&1 && idf.py build` → builds; `python3 tools/stack_budget.py build` → ok
3. the step's verify (the full gate) → green

While you work, run only this step's own tests; run the verify once at the end of the round, and again only after a fix.

Commit your work before the verify: `make dev` refuses a dirty tree. Commit with
`git -c user.name="Greg Takacs" -c user.email="20398441+gregtakacs@users.noreply.github.com" commit`,
a message in the repo's style (`net: ...`), no Co-Authored-By or "Generated with" trailers.

## Out of scope

- The site's `/setup` page (orb-os-net) that will send SEEDAPP: not this repo.
- `main/net/orb_studio_core.{c,h}` (step 1), `main/net/orb_claim.c` (the claim's linked order is unchanged), `run_seed` (step 2).
- `tools/orb-manager/**`, `main/auth/**`, glass/LVGL code.

## Notes

- If you need a tool or library the image lacks, stop and ask under QUESTIONS; never vendor or download it at runtime as a workaround.
