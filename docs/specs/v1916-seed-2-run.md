# v1916-seed-2: run_seed installs every seeded app and its themes, resumably

## Goal

Slice v1916-seed (docs/app-platform-plan.md §72), step 2 of 3. Step 1 taught the core to read
`seed.apps` into `orb_studio_seed_t.apps[]`, plan the steps (`orb_studio_core_seed_steps`), name each
file's door (`orb_studio_core_seed_path`) and the ok-sentence (`orb_studio_core_seed_note`). This
step makes the firmware glue in `main/net/orb_studio.c` act on it: every planned app is fetched by
hash, size-capped and sha256-checked, its header must name that app, it is installed through the
installer; its slot-0 theme is stored AND worn (the store job, as today), its slot-1 theme is only
filed on the card; a u16 resume mark in NVS makes the run resumable across a reboot and idempotent;
one report at the end with the holdings. Linked path (session answer and check-in answer) and the
unlinked path (the cable's order, still clock + theme until step 3) both go through this one `run_seed`.

## Read first

- `docs/specs/v1916-seed-1-core.md` — the contract you call (types, enums, mark macros, planning table).
- `main/net/orb_studio_core.h` — the step-1 declarations (search `v1916`).
- `main/net/orb_studio.c`:
  - 60-200: keys (`ST_KEY_SEED`), paths (`P_SEED_APP`, `P_SEED_THEME`), `ST_SEED_SLUG`, `s_seed_mark`, `s_pend_seed`.
  - 918-1020: `seed_fetch` (keep it; it already takes `path`, `size`, `sha_hex`, `theme`).
  - 1140-1185: how a studio theme send files then stores (`orb_theme_upload_end`, `ORB_THEME_UPLOAD_E_DUP`, `ORB_THEME_UPLOAD_KEPT`, `orb_theme_post_bundle` with its 40 x 250 ms retry, `job_wait`, `orb_theme_try_id/why`).
  - 1195-1230: `staged_caps` and `staged_word` (the header must name the app).
  - 1868-2040: `seed_mark`, `seed_app`, `seed_theme`, `seed_has_clock`, `run_seed` (the function you generalise).
  - 2640-2660 (`orb_studio_nvs_on_radio`, the mark's write) and 2700-2712 (`orb_studio_init`, the mark's read).
- `main/net/orb_net.c` 10425-10440: `?keep=1` files a theme without choosing it (upload_end alone, no post_bundle): the model for slot 1.
- `main/art/orb_theme.h` 405-440 and 500-520: post_bundle chooses (wears) the theme for its app and does not reboot; upload_end files it.
- `main/app/orb_app.h` 390-400 (`orb_app_card_has`, `orb_app_card_held`), `main/app/orb_app.c` 440-460 and `orb_app_find_slug` (642+); `main/sign/orb_version.h` (`orb_version_cmp`).
- `main/net/orb_claim_words.h` 105-115: the glass's seed words.
- `tools/host_studio_test.py` 1860-1960 and 2255-2345: the lints that pin today's `run_seed`, `seed_app`, `seed_theme`, the mark and BF35's holds marks.

## Files owned

- modify: `main/net/orb_studio.c` — run_seed and its helpers, the u16 mark, its NVS read/write
- modify: `main/net/orb_claim_words.h` — the one new glass word
- modify: `main/app/orb_app.c`, `main/app/orb_app.h` — only if a held card row's version is not reachable today (one accessor, see below)
- modify: `tools/host_studio_test.py` — the lints, rewritten to pin the generalised run (see below)

## Contract

### The resume mark

- `static volatile uint16_t s_seed_mark;` (was uint8_t). NVS: new key `#define ST_KEY_SEEDMK "seedmk"` (u16), written on the
  radio task in `orb_studio_nvs_on_radio` where `ST_KEY_SEED` is written today; in the same turn the
  legacy key `ST_KEY_SEED` (u8) gets `(s_seed_mark & ORB_STUDIO_SEED_MK_APP(0)) ? 1 : 0`, so a
  downgraded firmware reads today's meaning. Use the file's existing nvs helpers (add an `nvs_put_u16`/`nvs_u16` pair beside `nvs_put_u8`/`nvs_u8` in their style if none exists).
- Read in `orb_studio_init`: `seedmk` when the key exists; else today's `seed == 1` becomes
  `ORB_STUDIO_SEED_MK_APP(0)`; else 0.
- `seed_mark(uint16_t m)` keeps its shape (sets, raises `s_pend_seed`, pokes `post_nvs`). Callers:
  after an APP step succeeded `seed_mark(s_seed_mark | ORB_STUDIO_SEED_MK_APP(b))`; after a theme
  step succeeded `| ORB_STUDIO_SEED_MK_THEME(b, k)`; after the whole run succeeded `seed_mark(0)`
  (today's place, followed by `order_clear`). `b` is `orb_studio_core_seed_app_index(slug)`.
- No `nvs_*` call is added to any function the studio task runs (the existing flash lints stay).

### What the card holds (`have[]`)

`static int seed_have(const orb_studio_seed_app_t *a)`:
- no card row for `a->slug` → `ORB_STUDIO_SEED_HAVE_NONE`;
- a row that `orb_app_card_held(slug)` is false for → `ORB_STUDIO_SEED_HAVE_OWNERS`;
- a held row: `ORB_STUDIO_SEED_HAVE_HELD_NEWER` when `a->version[0]` and the held row's version
  both parse and `orb_version_cmp(held, a->version, &c) == 0 && c > 0`; else `ORB_STUDIO_SEED_HAVE_HELD`.
  Read the held row's version through `orb_app_find_slug(slug)->version` if that returns card rows
  (read `orb_app.c` to be sure); if it does not, add `const char *orb_app_card_version(const char *slug)`
  (NULL when no row) beside `orb_app_card_held` in `orb_app.{c,h}`, in that file's style.
`seed_has_clock()` stays (the cable verb uses it).

### `run_seed(const orb_studio_seed_t *sd)` (same signature, same return values)

1. `have[i] = seed_have(&sd->apps[i])` for every app; `n = orb_studio_core_seed_steps(sd, have, s_seed_mark, steps, kept)`;
   `orb_studio_core_seed_note(sd, kept, note_buf, sizeof note_buf)`; note = note_buf[0] ? note_buf : NULL.
   `!sd->on` → `SEED_R_DONE` with nothing done (as today).
2. `n == 0`: nothing fetched; log one line; then the common tail (mark 0, order cleared, report ok
   with the note). This replaces today's SKIP and DONE arms.
3. `n > 0`: pause the idle timer when not alone (as today); no card → `"there is no card in the orb"`;
   free space below the sum of the planned files' sizes + `ST_CARD_SPARE` → `"not enough room on the card"`
   (both before any fetch, as today). Then each step x of n, stopping at the first failure:
   - glass: `set_step(x, n)`; the badge note is `ORB_STUDIO_W_SEED_GETTING` when `!sd->full` (today's
     bytes, "Getting the clock... x/n") and the new `ORB_STUDIO_W_SEED_GETTING_APPS` when `sd->full`;
     `input_router_page_activity(NULL, false)`.
   - **APP**: `seed_app(sd, i, held, &end)`: path from `orb_studio_core_seed_path(sd, a->sha256, ...)`;
     `seed_fetch(path, a->size, a->sha256, false, &d, &why)` (DL_END → end; DL_GONE → today's
     "the site no longer offers the seed"); then, before `orb_app_upload_end`,
     `staged_caps(d.aup, a->slug, NULL, ver, sizeof ver, caps, sizeof caps)`: anything but `ST_HDR_OK`
     → `dl_cancel(&d)` and `staged_word(hc)` (a container that is another app is never filed); for a
     HELD row, a header version older than the held row's (`orb_version_cmp(held, ver, &c) == 0 && c > 0`)
     → `dl_cancel` and the word `orb.link.seed-newer` filled with the slug; then `orb_app_upload_end(&d.aup, true, &door)`,
     `dl_release()`, `orb_app_install_post(a->slug, true, NULL, 0)`, `job_wait()`, the try-error check
     exactly as today's `seed_app` with `a->slug` in place of `ST_SEED_SLUG`. On success: mark the
     APP bit, `orb_studio_core_holds_mark(&s_holds_dirty)`, log `seed: %s %s installed`.
   - **WEAR** / **FILE**: `seed_theme(sd, i, k, wear, &end, &tnote)`: path from `orb_studio_core_seed_path`;
     `seed_fetch(path, f->size, f->sha256, true, ...)`; `orb_theme_upload_end(&d.tup, false, &door, committed)`;
     `dl_release()`. `ORB_THEME_UPLOAD_E_DUP` → done with today's note "a theme with that name is
     already on this orb" (nothing worn); other errors as today. Then the committed id must belong to
     the app: it starts with `a->slug` followed by `-` (`orb_theme_t.id` is `<slug>-<token>-<hex12>`);
     if not → `orb.link.seed-theme-other-app` (the file stays filed; nothing is chosen). WEAR only:
     `orb_theme_post_bundle(committed)` with today's 40 x 250 ms retry, `job_wait()`, the try-why
     check as today. FILE never calls `orb_theme_post_bundle`. On success: mark THEME(b,k),
     `orb_studio_core_holds_mark(&s_holds_dirty)`, log `seed: "%s" %s for %s` (name or "(cable)", "worn"/"filed", slug).
   - resume the idle timer when not alone; `set_step(0, 0)`.
4. Tail, unchanged in order and meaning: `end` → `SEED_R_END` (no report); success → `seed_mark(0)`
   and `order_clear("the seed is done")`; failure → keep the mark (the done steps stay done) and log;
   `s_seed_trouble`; one report when `!s_anon` with `.has_seed = true, .seed_ok = why == NULL,
   .seed_sentence = why ? why : (note ? note : tnote), .holds = &hd` after `holds_of(&hd, true)`;
   the owed-install reboot exactly as today (log line names "the apps" instead of "the clock" when `sd->full`).

The two-step functions keep their file-local names `seed_app` / `seed_theme` so the lints can find
them. `ST_SEED_SLUG`, `P_SEED_APP`, `P_SEED_THEME` may stay (the cable verb and seed_has_clock use the slug).

### Glass word (`main/net/orb_claim_words.h`, beside ORB_STUDIO_W_SEED_GETTING)

```c
#define ORB_STUDIO_W_SEED_GETTING_APPS "Getting apps and themes... %d/%d"
```

## Behaviour and edge cases (each must hold; the pure half is step 1's tests)

- A full seed on an empty card: clock, its worn theme, its filed theme, news + 2, flights + 2: 9
  steps, 9 fetches, one report, one restart after (owed installs).
- A reboot (power loss) between an app and its theme: the APP bit was written, the next run (next
  session, check-in or cable order boot) plans only the owed themes; nothing is fetched twice that was done.
- The owner removed an app the seed brought before the run finished: never installed again.
- The owner's own app (row present, not held, bit clear): never touched, nor its themes.
- A held app (BF8) not newer than offered: replaced; newer: left, note says so.
- A size mismatch / sha mismatch mid-stream: `seed_fetch` refuses as today; nothing is filed; the
  run stops; the report says why; the bits of finished steps stay for the next run.
- A container whose header names another app than its entry: refused before filing, "That file is
  another app, not this one. Nothing was changed."
- A theme file for another app: filed but never worn; the run fails with `orb.link.seed-theme-other-app`.
- A legacy seed (no `apps`): exactly today's behaviour, same glass words, same report bytes, with
  the one intended change from step 1 (a removed seeded clock is not reinstalled).

## Tests (tools/host_studio_test.py)

The lints that pin today's `run_seed`, `seed_app`, `seed_theme` and the mark are rewritten to pin
the same promises on the generalised code: keep each promise's name (S2, S3/S4, S5, S9, A5.1,
A13.1, §13, G20, BF35), change only the text it matches, and never drop a promise. Promises to pin:
1. the card is read (`seed_have`) and the core plans (`orb_studio_core_seed_steps`) before any `seed_fetch`;
2. no card / no room are decided before the first fetch;
3. an APP bit is set only after the install succeeded; an app's steps come before its themes (core order);
4. the app container is held to its slug (`staged_caps(..., a->slug, ...)`) before `orb_app_upload_end`, then the installer (K1-3);
5. a theme is filed only after the hash; `orb_theme_post_bundle` is reached only on the WEAR path (FILE never wears);
6. the theme's committed id is checked against the slug before `orb_theme_post_bundle`;
7. one report, after the work, with the holdings, never from SEED's doors (`!s_anon`), none on `end`;
8. success clears the mark and the order (one `order_clear` in run_seed); failure keeps both;
9. the mark is written only on the radio task, u16 `seedmk` plus the legacy `seed` mirror; init's read migrates `seed == 1`;
10. BF35's holds-mark count: update the totals to the new count of call sites and say in the check's
    name why (app step and theme step each mark once); keep "every mutation point marks".
Add mutants (`--mutations`) for: FILE calling post_bundle, the APP bit set before install, the slug check dropped.

## Acceptance criteria

1. `python3 tools/host_studio_test.py` → rc 0
2. `python3 tools/host_studio_test.py --mutations` → every mutant killed
3. `. "$IDF_PATH/export.sh" >/dev/null 2>&1 && idf.py build` → builds; `python3 tools/stack_budget.py build` → ok
4. the step's verify (the full gate) → green

While you work, run only this step's own tests; run the verify once at the end of the round, and again only after a fix.

Commit your work before the verify: `make dev` refuses a dirty tree. Commit with
`git -c user.name="Greg Takacs" -c user.email="20398441+gregtakacs@users.noreply.github.com" commit`,
a message in the repo's style (`net: ...`), no Co-Authored-By or "Generated with" trailers.

## Out of scope

- The cable's SEEDAPP verb, the apps record in NVS, `run_order`'s apps (step 3).
- `main/net/orb_studio_core.{c,h}` (step 1 owns them; if a core function is wrong, say so under QUESTIONS).
- `tools/orb-manager/**`, the site, `main/auth/**`, glass/LVGL code, `main/net/orb_net.c`.
- No new report keys: the site's report reader refuses keys it does not know.

## Notes

- `orb_studio_seed_t` is large now: never put one on a stack (the callers already use EXT_RAM statics).
- Steps arrays (`orb_studio_seed_step_t steps[ORB_STUDIO_SEED_STEPS_MAX]`, `int have[3]`, `kept[3]`) are small and may sit on the studio task's stack; the note buffer at most 128 bytes.
- If you need a tool or library the image lacks, stop and ask under QUESTIONS; never vendor or download it at runtime as a workaround.
