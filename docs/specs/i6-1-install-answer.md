# An app install's refusal comes back in the install request's own reply

## Goal

Bench finding F7 (integration-16cdceba on Bronze, 2026-11-19): `POST /api/v1/apps/install?id=X`
always answers `200 {"state":"installing"}`. A refusal shows only in the apps list's
`try_stem`/`try_why` (or on the console as `appinstall: install: …`), and a reboot clears it.
Cause: `h_apps_install` (`main/net/orb_net.c` ~8234–8268) only queues the job
(`orb_app_install_post`, `main/app/orb_app_install.c` ~1283) and returns at once; every check runs
later on the worker (`install_job` → `install_from_stem` → `install_ladder`).

Fix: the door posts the job and then **waits, bounded, for the job to reach its first decision**
and answers with it. The checks stay where they are, on the worker, in their current order
(nothing is duplicated on the httpd task): a refusal before the copy answers with a real status
and the ladder's own sentence; reaching the knob card answers `confirming`; passing every check
answers `installing` with `"checked":true`; a job that has not decided inside the bound answers
`installing` with `"checked":false`, exactly as today. The last outcome stays readable in the
apps list, now with a machine code beside the sentence.

## Read first

- `main/app/orb_app_install.c`: `try_note` and `s_try_*` (~210–232); `install_failed` (~340);
  `read_and_check_header`, `verify_payload` (~356–480); `open_verified_stem` (~501–542); `sig_gate`
  (~690–776); `install_ladder` (~856–1080: every `install_failed` call and its order); `install_from_stem`,
  `orb_app_install`, `orb_app_install_image` (~1089–1150); `install_job`, `orb_app_install_post` (~1245–1300).
- `main/app/orb_app_install.h` ~100–135 (the post API and the try accessors).
- `main/net/orb_net.c`: `h_apps_install` (~8225–8268); the apps list's try tail (~8205–8216);
  `json_put` (~6945); `door_http_status` (~8282); the OTA refusal bodies (`ota_refuse`,
  `same_version`, `signature` ~5327–5590) — the app door's codes follow their shape.
- `tools/host_app_upload_test.py`: the harness style to imitate (lift real functions verbatim,
  dying by name when they move; compile with the shipping reader `main/app/orb_app_manifest.c`
  under `-fsanitize=address,undefined`; shims only for the platform; `--root`, `--mutations`).
- `tools/host_orbapp_install_test.py` (~700–900): source lints that pin texts in this file
  (`install_from_stem(stem, false, why, whysz)`, `install_from_stem(r->stem, true, why, sizeof why)`,
  the refusal sentences, `sig_gate(src, h, &seal`, `if (lan_ask) {`, the `install_failed(ESP_ERR_NO_MEM,
  "out of memory for the settings table",` block, …). They must keep passing **unmodified**, so
  every pinned text stays byte-identical; add beside it, never rewrite it.
- `tools/orbsign.py --help`, `tools/make_app_fixture.py`, `tests/fixtures/plain.orbapp`: how to
  make a real container for the harness.
- `docs/specs/k1-design.md` decisions 5, 7, 8 (unsigned vs untrusted, version order, the knob wait).

## Files owned

- modify: `main/app/orb_app_install.c` — the answer rendezvous, the refusal kinds, `try_error`
- modify: `main/app/orb_app_install.h` — the answer type, the new post signature, the accessor
- modify: `main/net/orb_net.c` — `h_apps_install`'s reply; `"try_error"` in the apps list
- create: `tools/host_app_install_answer_test.py` — the behavioural host test

## Contract

### 1. Types and API (`orb_app_install.h`)

```c
typedef enum {
    ORB_APP_ANS_PENDING = 0,  /* no decision inside the wait: the job runs on */
    ORB_APP_ANS_COPYING,      /* every check passed; the slot copy is about to start */
    ORB_APP_ANS_CONFIRMING,   /* the knob card is going up (K1-3's LAN downgrade ask) */
    ORB_APP_ANS_REFUSED,      /* refused before anything was erased */
} orb_app_ans_state_t;

typedef struct {
    orb_app_ans_state_t state;
    const char *code;                 /* REFUSED: a static code word (table below); else NULL */
    int         http;                 /* REFUSED: the status number (403, 404, …) */
    char        why[128];             /* REFUSED: the ladder's sentence, verbatim (s_try_why's text) */
    char        version[ORBAPP_VERSION_MAX]; /* same_version: the incoming stamp; CONFIRMING: "to" */
    char        from[ORBAPP_VERSION_MAX];    /* CONFIRMING: the installed stamp */
    char        verdict[12];          /* code "signature": "unsigned" | "damaged" | "tampered" */
} orb_app_answer_t;

#define ORB_APP_ANSWER_WAIT_MS 3000   /* the door's bound; see Notes */

/* Queue the LAN install and wait up to wait_ms for its first decision, written into *ans
 * (PENDING when none came). The return codes are today's: ESP_ERR_INVALID_ARG (bad stem),
 * ESP_ERR_INVALID_STATE (a card job is running), ESP_ERR_NO_MEM (queue full); ans is then
 * untouched. ans may be NULL (no wait). */
esp_err_t orb_app_install_post(const char *stem, bool defer, orb_app_answer_t *ans, uint32_t wait_ms);

/* The code word of the last failed install (empty after a success or a fresh post), beside
 * orb_app_install_try_stem()/_try_why(). */
const char *orb_app_install_try_error(void);

/* Render an answer as h_apps_install's reply: writes the full status line (e.g. "403 Forbidden")
 * into status and the JSON body into body. Pure: no globals, host-testable. Returns the body
 * length, or -1 when bodysz is too small (the caller then answers a fixed 500 body). */
int orb_app_answer_reply(const orb_app_answer_t *a, const char *stem,
                         char *status, size_t statussz, char *body, size_t bodysz);
```

### 2. Refusal kinds (who decides what)

The worker records the kind of a refusal right where the ladder refuses, by a one-line call
placed **before** the existing `install_failed(...)` / `return` (so every pinned line stays as it
is), e.g. `ans_refuse("bad_file", 422);`. A refusal with no kind recorded is `"install_failed"`
500. The table (code → HTTP; the sentence is always the ladder's existing one):

| where | sentence(s) today | code | HTTP |
|---|---|---|---|
| `install_from_stem`: no apps partition | "this board has no app storage" | `no_app_storage` | 503 |
| `open_verified_stem`: no source / not mounted / no card / no file | "no \"apps\" file source declared", `orb_sd_why()`, "no card in the socket", "no such app on the card" | `not_found` | 404 |
| `open_verified_stem`: the reader refused it; `read_and_check_header` | "that file failed the app reader — see the /apps row", the reader's sentence | `bad_file` | 422 |
| `verify_payload` CRC / short file | "… re-copy it", "… does not match its checksum …" | `bad_file` | 422 |
| any "out of memory for …" before the copy (chunk, settings table, schema buffer) | as today | `no_memory` | 503 |
| identical version (LAN) | "<title> <version> is already installed" | `same_version` (+ `version`) | 409 |
| `sig_gate` `ORB_SIG_UNSIGNED` with developer mode off | "this app is not signed by a key this orb trusts; turn on developer mode in Settings to install it" | `signature` (+ `verdict":"unsigned"`) | 403 |
| `sig_gate` `ORB_SIG_DAMAGED` | "the app's signature block is damaged: …" | `signature` (+ `"damaged"`) | 403 |
| `sig_gate` `ORB_SIG_TAMPERED` | "the app's signature does not match it: …" | `signature` (+ `"tampered"`) | 403 |
| `sig_gate` IO / short code read / hash failure | as today | `bad_file` | 422 |
| `sig_gate` `ORB_SIG_NOMEM` | as today | `no_memory` | 503 |
| settings table read / unpack, schema CRC | as today | `bad_file` | 422 |
| `install_decide` refuses (size, wasm bound, quota, cap, slot range) | `v.why` | `no_room` | 507 |
| F14: a LAN downgrade while another card holds the glass (pairing, reset, another ask): `orb_confirm_would_busy()` before `confirming` is published | "another question is on the orb's glass; try again" | `confirm_busy` | 409 |

After the knob card has gone up (the door has already answered `confirming`), or after the copy
started (`installing`), outcomes are asynchronous and recorded only in `try_*` with these codes:
`confirm_busy` (ORB_CONFIRM_BUSY from the ask itself — only a card that arrived between the F14
probe and the ask, an accepted race), `changed_while_asking` (F13: the card lock is given back
for the knob ask, and the second hold found the file's length or SHA-256, or the installed row's
version, different from what the first hold checked; nothing is copied), `downgrade_not_confirmed` (NO or TIMEOUT), `no_room` (registry
full), `flash` (any erase/copy/read-back/seal/header failure), and the table's codes for anything
after the knob that refuses (settings, schema, decide).

### 3. The rendezvous

- State lives in one `EXT_RAM_BSS_ATTR static orb_app_answer_t` (PSRAM, F2: no new internal
  `.bss` beyond a few words) plus two `volatile uint32_t` sequence numbers: `posted` and `decided`.
- `orb_app_install_post`: clears the last outcome (`try_note(stem, NULL)` and the code, as today),
  increments `posted`, carries that number in `install_req_t` (add a field; the struct is copied
  by `orb_jobs_post`), posts the job. When `ans != NULL && wait_ms > 0` it then polls every 20 ms
  (`vTaskDelay(pdMS_TO_TICKS(20))`) until `decided == this seq` or `wait_ms` passed, and copies
  the answer out only when the sequence matches (otherwise `ans->state = ORB_APP_ANS_PENDING`).
  No semaphore, no allocation, no card lock, no mutex taken on the httpd task.
- The worker publishes **at most one decision per job** ("the first decision wins"): fields first,
  then `__sync_synchronize()`, then `decided = seq`. Publish points:
  - REFUSED: in `install_job`, right after `install_from_stem(r->stem, true, why, sizeof why)`
    returns non-OK, with the kind recorded by the ladder (default `install_failed`/500) and `why`.
    If a CONFIRMING or COPYING decision was already published for this job, nothing more is
    published (the outcome is in `try_*`).
  - CONFIRMING: in `install_ladder` immediately before `orb_confirm_ask(` (the one call), with
    `from` = installed stamp and `version` = incoming stamp.
  - COPYING: in `install_ladder` immediately before `copy_prefix(p, src, h` — after `install_decide`
    accepted and after the fresh-install wipe.
- Only the LAN job publishes: a "current job sequence" static is set by `install_job` around its
  `install_from_stem` call and is 0 otherwise, and every publish/record call is a no-op at 0, so
  `orb_app_install()` (the menu) and `orb_app_install_image()` never write the answer.
- `try_*`: `install_job` sets the code beside `try_note(...)` on every failure (sync or async) and
  clears it on success; `orb_app_install_try_error()` returns it.

### 4. `h_apps_install` (orb_net.c)

- The 400 / 409 `{"error":"a card job is already running"}` / 503 queue-full / 500 `job refused: …`
  replies are unchanged, byte for byte.
- Otherwise it calls `orb_app_install_post(stem, defer, &ans, ORB_APP_ANSWER_WAIT_MS)` with `ans`
  in PSRAM (`EXT_RAM_BSS_ATTR static`; httpd is one task), renders with `orb_app_answer_reply`
  into static PSRAM buffers, sets the status and sends the body. Bodies:
  - PENDING → `200 {"state":"installing","stem":"<stem>","checked":false}`
  - COPYING → `200 {"state":"installing","stem":"<stem>","checked":true}`
  - CONFIRMING → `200 {"state":"confirming","stem":"<stem>","from":"<from>","to":"<to>"}`
  - REFUSED → `<http> {"error":"<code>","stem":"<stem>","detail":"<why>"}` plus
    `,"version":"<v>"` for `same_version` and `,"verdict":"<v>"` for `signature`, inserted before
    `"detail"`. Status lines: `403 Forbidden`, `404 Not Found`, `409 Conflict`,
    `422 Unprocessable Entity`, `500 Internal Server Error`, `503 Service Unavailable`,
    `507 Insufficient Storage`.
  - Every string value is JSON-escaped (`"` `\` and control characters; the title inside the
    same_version sentence comes from the file). No body contains the words `card job` (the hub's
    `CardJobBusy` test reads them as "wait and retry").
- The apps list adds `,"try_error":"<code>"` right after `"try_why":"…"` (escaped like its
  neighbours). Nothing else in the list changes.

## Behaviour and edge cases

- A refusal costs exactly what it costs today: no erase, the row and the card untouched.
- The menu's install and the image install behave exactly as today.
- Two installs in a row: the second's reply never carries the first's answer (the sequence).
- A job slower than the bound: the door answers `checked:false`; the late decision is not lost —
  its outcome lands in `try_*` as today.
- Defer, live landing, `owe`, the reboot decision: unchanged.
- **Persistence (decided, do not add):** the last refusal is not written to NVS. Every refusal
  that can be decided before the copy now reaches the caller in its own reply; the remaining
  async ones (knob declined/busy, a flash failure) never reboot the orb themselves, and the
  hub reads them from `try_*` within its poll. An NVS write per refusal would let any LAN caller
  turn install requests into flash wear on the `storage` partition, which also holds Wi-Fi,
  pairings and the downgrade log.

## The host test `tools/host_app_install_answer_test.py`

Lift verbatim (dying by name when a function moves): `install_ladder`, `verify_payload`,
`read_and_check_header`, `src_read`, `src_len`, `rd_at`, `sig_src_read`, `sig_gate`,
`install_failed`, `install_decide`, `open_verified_stem`, `resolve_entry`, `install_close`,
`install_from_stem`, `orb_app_install`, `install_job`, `orb_app_install_post`, `try_note` and the
accessors, every new answer function, and `h_apps_install` from `orb_net.c` (with `json_put` /
whatever it needs). Link the shipping reader (`main/app/orb_app_manifest.c`). Shims only:
`orb_jobs_post` (copies the arg and runs the job on a pthread), `vTaskDelay`/`pdMS_TO_TICKS`
(real sleeps), the `orb_sd_*`/`orb_files_*` card layer over a temp dir (as host_app_upload_test),
`orb_sig_app_check` (a scripted verdict per case, counting calls), `orb_sigstore_devmode`,
`orb_sigstore_downlog`, `orb_app_find_slug` / `orb_app_card_has` / `orb_app_card_upsert`
(a scripted installed row), `orb_confirm_ask` (a scripted answer; it asserts the answer was
already published as CONFIRMING when it is called), `read_slots`, `copy_prefix` (asserts COPYING
was already published; records "erase began"), `verify_slot_geom`, `write_slot_seal`,
`write_slot_header`, `orb_svc_forget_row`, `land_post`, `owe`, `orb_jobs_reboot_soon`,
`esp_partition_*`, `heap_caps_*` (counted), the httpd calls `h_apps_install` makes (record the
status and the body), `q_param`, `ESP_LOG*`. Containers come from the repo's tools. Cases, each a
named PASS/FAIL line, each also parsing the body with Python's `json`:

1. unsigned container, developer mode off → 403, `error` signature, `verdict` unsigned, `detail`
   the K1 sentence; `try_stem`/`try_why`/`try_error` set; copy never began.
2. same, developer mode on → 200 installing `checked:true`; the copy began after the decision.
3. damaged and tampered verdicts → 403 with `verdict` damaged / tampered.
4. identical version installed → 409 same_version with `version`; `orb_sig_app_check` not called.
5. older version installed → 200 confirming with `from`/`to`; the scripted NO then leaves
   `try_error` `downgrade_not_confirmed` and the K1 sentence; with YES the copy begins.
6. geometry CRC flipped → 422 bad_file; no such stem → 404 not_found; no partition → 503
   no_app_storage.
7. `install_decide` refusal (a scripted full dial) → 507 no_room.
8. a job held past the bound (shim delays the verdict past a test-sized wait) → 200
   `checked:false`; the later refusal shows in `try_*`.
9. a title with `"` and `\` in a same_version refusal → the body still parses and the detail
   round-trips.
10. the menu front `orb_app_install(stem, …)` refuses an unsigned file → the published answer and
    `decided` are untouched.
11. two posts in a row (refused, then accepted) → each reply is its own.
12. no reply body of any case contains `card job`; heap and card-lock balance after every case;
    ASan/UBSan clean.

`--root DIR` reads the sources from DIR. Against the pre-fix tree the harness must still compile
(detect the old `orb_app_install_post(const char *stem, bool defer)` and call it the old way; it
has no answer API, so `h_apps_install` sends its constant 200) and **case 1 must FAIL on
behaviour** (status 200 where 403 is wanted). `--mutations` applies at least these and requires
each to be caught: COPYING never published (case 2); the signature kind dropped so it falls to
500 (case 1); the sequence check removed so a stale answer is copied (case 11); the JSON escape
removed (case 9); the publish moved after `copy_prefix` (case 2's order assertion); `try_error`
never set (case 1).

## Acceptance criteria

1. `python3 tools/host_app_install_answer_test.py` → exit 0, every case PASS.
2. `python3 tools/host_app_install_answer_test.py --mutations` → every mutant caught.
3. `T=$(mktemp -d); git archive d052b5ed | tar -x -C "$T"; python3 tools/host_app_install_answer_test.py --root "$T"` → non-zero, and case 1 is a FAIL line about the 200 status.
4. `python3 tools/host_orbapp_install_test.py`, `python3 tools/host_orbapp_wasm_test.py`, `python3 tools/host_app_upload_test.py` → pass, unmodified.
5. `bash docs/specs/i6-gate.sh` → `i6-gate: green` (it includes the DIRAM `.bss` ceiling).

## Out of scope

- orbfake, Orb Manager, the SDK, docs: the next step (i6-2) mirrors this contract there. The hub
  keeps working meanwhile: it already treats a non-2xx reply as an error and reads `try_*`.
- No change to the checks themselves, their order, their sentences, the knob wait (60 s, K1
  decision 8), the OTA door, the upload door, the theme code.
- Do not modify: `tools/host_orbapp_install_test.py`, `tools/host_orbapp_wasm_test.py`,
  `tools/host_app_upload_test.py`, `docs/specs/i6-gate.sh`, `docs/specs/i4-dram-check.sh`,
  anything under `tools/orb-manager/`.

## Notes

- The bound (3000 ms) is under the hub's 8 s management budget (`deviceTimeout`,
  tools/orb-manager/main.go) with room for Wi-Fi, and above what the bench measured for the whole
  of a 1 MB clock install including the copy (`installed "Clock" … in 1005 ms`). The httpd task
  is held at most that long; the handler holds no lock while it waits.
- The worker holds the card lock across the ladder as today; the waiting handler never takes it.
