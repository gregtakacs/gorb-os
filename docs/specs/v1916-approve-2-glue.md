# v1916-approve-2: an approved app installs without a glass question; an approved firmware shows the restart notice

## Goal

Slice v1916-approve, ruling D53 (`docs/app-platform-plan.md` §0.17, read it whole first). Step 1
gave the core `orb_studio_delivery_t.approved`, `orb_studio_core_work_approved()`,
`orb_studio_core_notice_verdict()`, `ORB_STUDIO_NOTICE_MS` and the words `orb.link.fw-notice-title`,
`orb.link.fw-notice`, `orb.link.work-cancelled`. This step wires them into the work runner in
`main/net/orb_studio.c` ("OM F3"), and gives the OTA stager one new call that takes a staged
firmware back (the owner turned the knob during the notice). Every check an item goes through today
still runs for an approved item; only the glass question is replaced.

## Read first

- `docs/app-platform-plan.md` §0.17 (D53).
- `main/net/orb_studio.c` lines 1350-1840: `work_asked`, `work_not_answered`, `work_report`, the
  flash-hop block (`hop_op_t`, `hop_job`, `hop_open`/`hop_call`/`hop_close`, `stage_*`),
  `fetch_firmware`, `run_fw_work`, `run_app_work`, `run_work_items`, `restart_owed`.
- `main/net/orb_ota_stage.h` and `main/net/orb_ota_stage.c` lines 900-1100 (`orb_ota_stage_finish`:
  where `esp_ota_set_boot_partition(s->target)` commits the slot; `orb_ota_stage_abort`; how a
  refusal erases the first sector) and the header comment on why every flash call runs on the jobs
  worker's internal stack.
- `main/app/orb_confirm.h` — `orb_confirm_ask`, `orb_confirm_would_busy`, the answers.
- `main/net/orb_restart*.h` — `orb_restart_ota_mark` and its stage words.
- `tools/host_studio_test.py`: the lifted glue (`glue_lift`, ~3232), the flow harness
  (`FLOW_PRE`/`FLOW_POST`, `flow_checks` ~3400 with `line()` and its cases), `glue_checks` (~3568),
  the fake `orb_confirm_ask_glue` (~3125), and the source lints around 2420-2445 and the mutation
  table around 2780-2820 that pin today's order ("asks before upload_end", "asks before
  fetch_firmware", "reboot only after ok").
- `tools/host_ota_stage_test.py`: the stager's fake ESP-IDF (`esp_ota_set_boot_partition` ~577,
  `esp_ota_get_running_partition` ~541, `P0`/`P1`), its lints (~180-260) and how a stager case is
  driven.

## Files owned

- modify: `main/net/orb_studio.c` — the approved paths, the hop's new op, the identical-version rule
- modify: `main/net/orb_ota_stage.h`, `main/net/orb_ota_stage.c` — `orb_ota_stage_unstage()`
- modify: `tools/host_studio_test.py` — driven cases for every behaviour below; updated lints
- modify: `tools/host_ota_stage_test.py` — the fake learns the running slot; unstage cases

## Contract

### The stager: `esp_err_t orb_ota_stage_unstage(void);`

Takes back a staged firmware that has not been booted: when `esp_ota_get_boot_partition()` is not
`esp_ota_get_running_partition()`, call `esp_ota_set_boot_partition(running)`; when that fails,
erase the first sector of the boot partition that was set (the same erase a refusal uses, so the
bootloader cannot boot it and falls back to the running image), then return ESP_OK only if the
next boot is the running image or the staged image can no longer boot. Nothing staged (boot ==
running) → ESP_OK, no flash call. NULL partitions → ESP_ERR_INVALID_STATE. Record
`orb_restart_ota_mark("unstaged")` on success (11 chars max: "unstaged" fits; add it to the stage
words comment in the header). It must refuse (ESP_ERR_INVALID_STATE) while a stage is open
(`orb_ota_stage_busy()` true). It runs flash operations, so the studio task calls it only through
the flash hop (below), never directly.

### The flash hop

Add `HOP_UNSTAGE` to `hop_op_t`; `hop_job` serves it with `r->rc = orb_ota_stage_unstage();`. A
helper `static esp_err_t unstage_fw(void)` does `hop_open()` → `hop_call(HOP_UNSTAGE)` →
`hop_close()` and returns the rc (ESP_ERR_INVALID_STATE when the hop could not open).

### `fetch_firmware` gains `bool hold`

`static int fetch_firmware(const char *ver, uint32_t size, const char *sha, const char *id, bool hold)`.
`hold == false` is today's behaviour exactly (both existing callers pass false). With `hold == true`
and the stage finished (`FW_STAGED`): no `work_report`, no `orb_jobs_reboot_soon`; the caller owns
both. Failures and FW_BUSY behave as today in both modes (a failure is reported under `id`).

### `run_fw_work(dv, staged)`

Unchanged order first: `work_asked` → version check. Then:

- **Identical version** (`orb_version_order(running, dv->version) == ORB_VER_IDENTICAL`): report
  ok (`work_report(dv->id, true, NULL, false)`) — the requested firmware is already running (the
  restart came before the report). Any other not-newer order → today's `work-not-newer` refusal.
- **Not approved** (`!orb_studio_core_work_approved(dv)`): today's glass question, unchanged.
- **Approved:**
  1. `orb_confirm_would_busy()` true → `work_not_answered(dv)`, nothing fetched, return.
  2. `fetch_firmware(..., dv->id, true)`. FW_BUSY → `work_not_answered`. FW_FAILED → (already
     reported) return.
  3. FW_STAGED → `orb_confirm_ask(word("orb.link.fw-notice-title"), word("orb.link.fw-notice"),
     ORB_STUDIO_NOTICE_MS)`, read with `orb_studio_core_notice_verdict`:
     - GO → `work_report(dv->id, true, NULL, false)`, then `orb_jobs_reboot_soon("site firmware update")`,
       `*staged = true`.
     - DECLINE → `unstage_fw()`; then `work_report(dv->id, false, word("orb.link.work-cancelled"), true)`.
     - DEFER (busy glass, refused words) → `unstage_fw()`; then `work_not_answered(dv)`.
     - If `unstage_fw()` fails on DECLINE or DEFER: log an error naming the item, report the item
       refused with `orb.link.work-ota-busy`'s word (declined false), and arm NO restart; the
       session goes on. (The slot is then the next boot's; that is logged loudly, and it is what
       the owner approved on the site.)
  Log one line per approved item saying it was approved on the site and what the notice answered.

### `run_app_work(dv)`

- **Identical version** installed (`orb_version_order(installed->version, dv->version) ==
  ORB_VER_IDENTICAL`): report ok, mark holds dirty; any other not-newer order → today's refusal.
- Everything else in today's order (slot, room, licence, download with size and sha256, staged
  header slug and version via `staged_caps`) runs for approved and unapproved alike.
- Where today's code asks the glass, an approved item does not ask: the answer is taken as YES
  (`const orb_confirm_t a = approved ? ORB_CONFIRM_YES : orb_confirm_ask(...)`), and a log line
  names the item, its version and the caps from the staged header ("approved on the site"). The
  install then runs exactly as a glass yes does (upload end, `orb_app_install_post`, the
  installer's signature check, the report).

### Unchanged

`prompt()` (the session's own update offer: nobody requested it, it keeps its glass question),
`offer_firmware`, `run_update`, `update_app`, every unapproved path, `work_report`'s shape.

## Behaviour and edge cases (each a driven host case, in the lifted glue or flow harness)

1. Approved app, good file → installed, no `ask(` event, report ok.
2. Approved app whose download's sha256 differs from the item's → refused as damaged, nothing
   installed, no ask.
3. Approved app whose staged header names another slug, or a version not newer → refused with
   today's sentence, no ask, nothing installed.
4. Approved app whose file fails the installer's signature check → refused with the installer's
   words, no ask.
5. Approved app while another question holds the glass (fake confirm BUSY) → installed anyway
   (the glass is never asked).
6. Unapproved app → asked exactly as before (the existing cases still pass unchanged).
7. Approved firmware, notice TIMEOUT (no turn) → staged, report ok, one
   `reboot(site firmware update)`, boot slot set.
8. Approved firmware, notice YES (a press) → same as 7.
9. Approved firmware, notice NO (a turn in the window) → unstaged (boot slot back on the running
   image), report declined with `orb.link.work-cancelled`'s text, no reboot (unless an app's owed
   restart, which `restart_owed` still arms once).
10. Approved firmware, notice BUSY or BAD → unstaged, `unanswered`, nothing reported, no reboot.
11. Approved firmware with the glass already busy when the item comes → `unanswered`, no
    `get-fw` event at all.
12. Approved firmware, download sha256 mismatch or site 404/500 → reported as today, no notice
    asked, no reboot.
13. Approved firmware, site 429/503 on every try → `unanswered`, no notice, no reboot.
14. Reboot between download and install: an approved (or unapproved) firmware item whose version
    equals the running one → report ok, nothing fetched; an app item whose version equals the
    installed one → report ok, nothing fetched. An older version still reports not-newer.
15. An apps-and-approved-firmware work answer: the apps install first, then the firmware notice,
    then ONE restart (the B2-1 ordering cases extended with an approved line).
16. Stager (host_ota_stage_test.py): `orb_ota_stage_unstage` after a finished stage → boot slot is
    the running one; with nothing staged → ESP_OK and no flash call; with a stage open → refused;
    `esp_ota_set_boot_partition` failing → the staged slot's first sector erased; every flash call
    on the worker stack (the existing FLASH_OP check covers it).

## Tests

- Extend `line()` / the flow and glue harnesses with an approved flag and a separate scripted
  answer for the notice (the glass question and the notice may need different answers in one run),
  and with a scripted `orb_confirm_would_busy()`.
- The source lints that pin today's order: keep every one for the unapproved path, and re-express
  the ones the ruling changes (an approved app has no ask before `orb_app_upload_end`; an approved
  firmware arms its restart only after the notice's GO). Never delete a lint without a stronger
  driven case in its place, and keep `--mutations` biting: add mutants for (a) an approved app that
  skips `staged_caps`, (b) a firmware whose restart is armed before the notice, (c) a DECLINE that
  does not unstage, (d) `hold` ignored in `fetch_firmware`.

## Acceptance criteria

1. `python3 tools/host_studio_test.py --mutations 2>&1 | tail -6` → passes, mutants killed.
2. `python3 tools/host_ota_stage_test.py --mutations 2>&1 | tail -4` → passes (drop
   `--mutations` only if the suite has no such flag; check its docstring).
3. `python3 tools/host_om_words_test.py 2>&1 | tail -2` → passes.
4. The step's verify (firmware build, stack budget, the full gate) passes.

While you work, run only this step's own tests; run the verify once at the end of the round, and
again only after a fix.

## Out of scope

- `prompt()`'s session offer, Orb Manager, the site, `main/net/orb_net.c`.
- Any change to the stager's existing begin/feed/finish/abort behaviour or its SITE/LAN policies.
- A live countdown on the glass (the notice is the owner's static sentence).

## Notes

- Approval is untrusted input: an approved item must fail every check an unapproved one fails.
  When in doubt, the approved path is the unapproved path minus the one `orb_confirm_ask`.
- `orb_studio.c` runs on a PSRAM stack: never call a flash operation (`esp_ota_*`, partition
  erase) from it directly; that is why unstage goes through the hop.
- Commit your work before the verify runs: `make dev` refuses a dirty tree.
- If you need a tool or library the image lacks, stop and ask under QUESTIONS; never vendor or
  download it at runtime as a workaround.
