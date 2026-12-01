# v1916-seed-1: the core reads the three-app seed, plans it, and keeps the cable's app list

## Goal

Slice v1916-seed (owner ruling, docs/app-platform-plan.md §72): Clock, News and Flights are
installed on every new orb with two themes each, from the studio site too. The site (orb-os-net
v1916) now sends a full seed as a new key `seed.apps`. This step is the PURE half, all in
`main/net/orb_studio_core.{c,h}`: read `seed.apps` as untrusted input, plan the install steps of a
multi-app seed against what the card holds and a resume mark, build each file's fetch path, the
report note, and the cable's new `SEEDAPP` line and its NVS record. No glue in
`main/net/orb_studio.c` changes in this step (step 2 calls what you build here); the firmware must
still build.

## Read first

- `main/net/orb_studio_core.h` lines 185-275 (`orb_studio_seed_t`, `orb_studio_updates_t`, the B8
  seed plan) and 470-510 (the BF5/BF13 order).
- `main/net/orb_studio_core.c` 700-765 (`read_seed_part`, `read_seed`: the style to imitate: every
  field once, `once()`, `take_str`, `take_size`, `sha_ok`, `skip_value`, `tail_clean`), 816-930
  (`read_answer`: how `seed` and `licences` are skipped whole and read alone afterwards, so a
  broken part drops only itself), 1513-1620 (`take_sha`, `orb_studio_core_seed_line`, the order
  record), 1890-1990 (`s_link_words`, `orb_studio_core_word`, `word_fill`).
- `tools/host_studio_test.py`: the HARNESS C string (ops `H`, `P`, `oseed`, `cseed`, around lines
  60-500), `core_checks` B8 block (1242-1300) and `bf_core_checks` (1473+): imitate exactly how a
  hostile JSON is fed (`hx()`), how a result line is printed and checked with `ck()`, and how
  `--mutations` proves checks bite.
- `tools/host_om_words_test.py`: the PIN table that holds `s_link_words` and
  `main/net/words.en.json` to each other.
- The site's shape is given verbatim under Contract below (from orb-os-net main,
  `src/lib/orb-delivery.ts` `seedFor`/`seedAnswer`/`sizedAnswer`, and the `/api/orb/v1/seed/<sha256>` route).
  That repo is not mounted for you; the Contract section is authoritative.

## Files owned

- modify: `main/net/orb_studio_core.h` — the new types, constants and functions below
- modify: `main/net/orb_studio_core.c` — the reader, planner, path, note, SEEDAPP line, apps record, words
- modify: `main/net/words.en.json` — the four new `orb.link.seed-*` words
- modify: `main/net/orb_studio.c` — only `run_order`'s one call to `orb_studio_core_order_seed`, which gains a `NULL`
- modify: `tools/host_studio_test.py` — harness ops and checks for everything below; `OM_WORDS_N`
- modify: `tools/host_om_words_test.py` — the four new words in PIN

## Contract

### What the site sends (the wire, verbatim shapes)

```json
"seed": {
  "app":   {"slug":"clock","version":"v1.9.16","size":1276716,"sha256":"<64 hex>"},
  "theme": {"name":"Skeleton","size":3495144,"sha256":"<64 hex>"},
  "apps": [
    {"slug":"clock","version":"v1.9.16","size":1276716,"sha256":"<same as app>",
     "themes":[{"name":"Skeleton","size":3495144,"sha256":"<same as theme>"},
               {"name":"Second","size":2000000,"sha256":"<64 hex>"}]},
    {"slug":"news","version":"v1.2.0","size":900000,"sha256":"<64 hex>","themes":[ ... 0 to 2 ... ]},
    {"slug":"flights","version":"v1.4.0","size":800000,"sha256":"<64 hex>","themes":[ ... ]}
  ]
}
```

`app` and `theme` are exactly what shipped firmware reads (unchanged). `apps` is present only when
it says more than `app`+`theme`; the site drops it when the whole answer would pass 8192 bytes.
`apps[0]` is always the clock, equal to `app`, and its `themes[0]` equals `theme`. Theme order is
slot order: `themes[0]` is worn, `themes[1]` is only stored. An app may have zero themes.

### Header additions (`main/net/orb_studio_core.h`)

```c
/* v1916 (app-platform-plan §72): the default apps a seed may bring, in this order. A slug's
 * index here is its bit in the resume mark; no other slug is ever seeded. */
#define ORB_STUDIO_SEED_APPS_MAX    3
#define ORB_STUDIO_SEED_THEMES_MAX  2
#define ORB_STUDIO_SEED_STEPS_MAX   (ORB_STUDIO_SEED_APPS_MAX * (1 + ORB_STUDIO_SEED_THEMES_MAX))
/** "clock" 0, "news" 1, "flights" 2; -1 for any other string (NULL included). */
int orb_studio_core_seed_app_index(const char *slug);

typedef struct {
    char     name[ORB_STUDIO_SEED_NAME_MAX + 1];  /* "" when it came over the cable          */
    uint32_t size;                                /* 0 when it came over the cable          */
    char     sha256[65];
} orb_studio_seed_file_t;

typedef struct {
    char     slug[ORB_STUDIO_SLUG_MAX + 1];
    char     version[ORB_STUDIO_VER_MAX + 1];     /* "" when it came over the cable          */
    uint32_t size;                                /* 0 when it came over the cable           */
    char     sha256[65];
    int      n_themes;                            /* 0..2: themes[0] worn, themes[1] stored  */
    orb_studio_seed_file_t themes[ORB_STUDIO_SEED_THEMES_MAX];
} orb_studio_seed_app_t;
```

`orb_studio_seed_t` gains, after its existing fields (which keep their names, meaning and bytes):

```c
    bool                  full;    /* apps came from seed.apps or SEEDAPP lines, not the pair alone */
    int                   n_apps;  /* 1..3 whenever on; 0 when !on                              */
    orb_studio_seed_app_t apps[ORB_STUDIO_SEED_APPS_MAX];
```

Whenever a seed is read `on`, `apps[]` is filled: from `seed.apps` when it passed every rule below
(`full` true), else from the legacy pair (`n_apps` 1, `apps[0]` = the clock from `app`, with one
theme from `theme` or none; `full` false). Callers only ever walk `apps[]`.

```c
/* The resume mark (NVS u16, step 2 stores it): bit i = default app i was installed by the seed;
 * bit 3 + 2*i + k = its theme slot k is done. */
#define ORB_STUDIO_SEED_MK_APP(i)       ((uint16_t)(1u << (i)))
#define ORB_STUDIO_SEED_MK_THEME(i, k)  ((uint16_t)(1u << (3 + 2 * (i) + (k))))

/* What the card holds of a seeded app, as the glue reports it to the planner. */
enum {
    ORB_STUDIO_SEED_HAVE_NONE = 0,   /* no card row                                              */
    ORB_STUDIO_SEED_HAVE_OWNERS,     /* a row the load rule does not hold: the owner's app        */
    ORB_STUDIO_SEED_HAVE_HELD,       /* a held, replaceable row (BF8 §8.4) not newer than offered */
    ORB_STUDIO_SEED_HAVE_HELD_NEWER, /* a held row whose version is newer than the one offered    */
};
/* Why an app is left alone (kept[i]); 0 = it is not. */
enum {
    ORB_STUDIO_SEED_KEPT_OWNERS = 1, /* the owner's own app: never touched, nor its themes */
    ORB_STUDIO_SEED_KEPT_REMOVED,    /* the seed brought it and it is gone: the owner removed it */
    ORB_STUDIO_SEED_KEPT_NEWER,      /* the card's copy is newer: never replaced */
};
enum { ORB_STUDIO_STEP_APP = 1, ORB_STUDIO_STEP_WEAR, ORB_STUDIO_STEP_FILE };
typedef struct { uint8_t app; uint8_t kind; uint8_t slot; } orb_studio_seed_step_t;  /* app: index into s->apps */

/** The steps of an on seed, in order, into out[ORB_STUDIO_SEED_STEPS_MAX]; returns their count
 *  (0 when !s or !s->on). have[i] is what the card holds of s->apps[i]; mark is the resume mark;
 *  kept[i] (array of ORB_STUDIO_SEED_APPS_MAX, may be NULL) gets why app i is left alone. */
int orb_studio_core_seed_steps(const orb_studio_seed_t *s, const int *have, uint16_t mark,
                               orb_studio_seed_step_t *out, int *kept);

/** The door a seed file is fetched from: "/api/orb/v1/seed/app" for the clock's file
 *  (sha == s->app_sha256), "/api/orb/v1/seed/theme" for the clock's worn theme
 *  (s->theme && sha == s->theme_sha256), else "/api/orb/v1/seed/<sha>". false (out "") when
 *  sha is not 64 lowercase hex or out is too small. */
bool orb_studio_core_seed_path(const orb_studio_seed_t *s, const char *sha, char *out, size_t cap);

/** The report's ok-sentence for the first kept app (in apps order), or out "" when none was kept.
 *  The kept clock that is the owner's keeps today's bytes "this orb already has a clock"; every
 *  other case is its orb.link.seed-* word with APPNAME = the slug. */
void orb_studio_core_seed_note(const orb_studio_seed_t *s, const int *kept, char *out, size_t cap);
```

### The cable's app list (`SEEDAPP`, read now, wired in step 3)

```c
/* v1916: SEEDAPP lines stage the seed's other apps before SEED commits the order (the page sends
 * them first; firmware without the verb ignores them and takes SEED as before). */
typedef struct {
    int n;
    struct {
        char slug[ORB_STUDIO_SLUG_MAX + 1];
        char sha_app[65];
        int  n_themes;                                   /* 0..2 */
        char sha_theme[ORB_STUDIO_SEED_THEMES_MAX][65];
    } a[ORB_STUDIO_SEED_APPS_MAX];
} orb_studio_order_apps_t;
#define ORB_STUDIO_ORDER_APPS_KEY     "seedapps"   /* storage / orb.studio: beside seedord      */
#define ORB_STUDIO_ORDER_APPS_REC_MAX 640          /* the apps record's bytes, at most          */

/** SEEDAPP's operand "<slug> <sha-app>[ <sha-theme>[ <sha-theme>]]": NULL with the app staged
 *  into *x (a slug already staged is replaced in place; hashes lowercased), else "bad-app"
 *  (a slug outside the three, a hash that is not 64 hex digits, a third theme, a missing or extra
 *  field, a double space, a NULL operand). x is left as it was on any refusal. */
const char *orb_studio_core_seedapp_line(const char *operand, orb_studio_order_apps_t *x);
/** The staged list against SEED's order: NULL when it fits, else "bad-app" (a staged clock whose
 *  app hash is not the order's sha_app, or whose first theme is not the order's sha_theme, or that
 *  has no theme; any two files of the list sharing a hash). */
const char *orb_studio_core_order_apps_check(const orb_studio_order_t *o, const orb_studio_order_apps_t *x);
/** The apps record "<slug>:<sha>[:<sha>[:<sha>]]" per app, joined by one space, in staged order:
 *  its length, 0 when x->n is 0, it does not fit cap, or any entry breaks the rules above. */
size_t orb_studio_core_order_apps_write(const orb_studio_order_apps_t *x, char *out, size_t cap);
/** A record read back (n bytes, not NUL-terminated, parsed in place: no copy of it on the stack):
 *  true only for one order_apps_write could have written. */
bool orb_studio_core_order_apps_read(const char *rec, size_t n, orb_studio_order_apps_t *x);
```

`orb_studio_core_order_seed` changes signature to

```c
void orb_studio_core_order_seed(const orb_studio_order_t *o, const orb_studio_order_apps_t *x,
                                orb_studio_seed_t *s);   /* x NULL or x->n 0: the pair alone */
```

It fills the legacy fields exactly as today, and `apps[]`: the clock first (sha from the order,
themes: the order's sha_theme, then a staged clock's second theme if any), then the staged
non-clock apps in staged order; sizes 0, names and versions ""; `full` true when x had any entry.
Update its one caller in `main/net/orb_studio.c` (`run_order`) to pass `NULL` for now: that is the
only edit to that file in this step.

### Words (`s_link_words` in orb_studio_core.c AND `main/net/words.en.json`, byte for byte)

| key | text |
|---|---|
| `orb.link.seed-has-app` | `this orb already has APPNAME` |
| `orb.link.seed-removed` | `APPNAME was removed from this orb, so the seed left it off` |
| `orb.link.seed-newer` | `this orb has a newer APPNAME than the seed` |
| `orb.link.seed-theme-other-app` | `that theme file is for another app; nothing was worn` |

Add them to `tools/host_om_words_test.py` PIN and bump `OM_WORDS_N` in host_studio_test.py by 4.
No em dash in any word.

## Behaviour and edge cases

### Reading `seed.apps` (in `read_seed`)

- `apps` is skipped whole while `read_seed` walks the seed object, then read alone afterwards (the
  way `read_answer` treats `seed`): **any defect in `apps` drops `apps` alone**. The seed then
  stays `on` with the legacy pair (`full` false, `n_apps` 1). `apps` never makes a seed `on` that
  would not be on without it: no `app` still means no seed.
- `apps` must be an array of 1..3 objects. Each object: `slug` (string, `orb_studio_core_seed_app_index` >= 0),
  `version` (`orb_studio_version_ok`), `size` (`take_size` against app_max), `sha256` (`sha_ok`),
  `themes` (an array of 0..2 objects); every one of the five required and each at most once;
  unknown keys skipped. A theme object is read exactly as `seed.theme` is (`name` non-empty, no
  control byte, at most 64 bytes; `size` against theme_max; `sha256`; all required, once; unknown keys skipped).
- Cross rules (each a drop of `apps`): `apps[0].slug` is not "clock"; `apps[0]` version, size or
  sha256 differ from `seed.app`'s; `seed.theme` present and `apps[0].themes[0]` missing or
  different from it (name, size, sha256); `seed.theme` absent and the clock lists any theme; a slug
  twice; any sha256 appearing twice among all app and theme files of the list.
- `apps: null` is the same as no `apps` (legacy pair). `apps` twice inside one seed drops `apps`.
- The check-in answer reads `seed` the same way (it already shares `read_answer`).

### Planning (`orb_studio_core_seed_steps`)

For each `apps[i]` in order, with `b = orb_studio_core_seed_app_index(apps[i].slug)`:

| have[i] | mark APP(b) | app step | theme steps | kept[i] |
|---|---|---|---|---|
| NONE | clear | APP | every slot k whose THEME(b,k) is clear | 0 |
| NONE | set | none | none | REMOVED |
| OWNERS | set | none | every slot k whose THEME(b,k) is clear | 0 |
| OWNERS | clear | none | none | OWNERS |
| HELD | any | APP | every slot k whose THEME(b,k) is clear | 0 |
| HELD_NEWER | any | none | none | NEWER |

A theme step for slot 0 is `WEAR`, for slot 1 `FILE`; steps of one app follow its APP step, apps in
list order. `have` values outside the enum count as OWNERS (never touched).

Legacy equivalence that must hold for a clock-only seed (pin each as a check): no clock row →
APP then WEAR; the owner's clock with mark 0 → nothing, kept OWNERS, note "this orb already has a
clock"; clock row with mark APP(0) (= today's mark 1) → WEAR only; mark APP(0)|THEME(0,0) → no step.
The one intended change from `orb_studio_core_seed_plan`: a clock the seed brought that is now gone
is REMOVED, not installed again. Leave `orb_studio_core_seed_plan` and its checks as they are.

### Paths, note

- `orb_studio_core_seed_path`: as the contract says; uppercase or short hash → false.
- `orb_studio_core_seed_note`: first i with kept[i] != 0; OWNERS and slug "clock" →
  `this orb already has a clock`; OWNERS other → `orb.link.seed-has-app`; REMOVED →
  `orb.link.seed-removed`; NEWER → `orb.link.seed-newer`; APPNAME filled with `word_fill`.

### SEEDAPP / apps record

- Grammar exactly as the contract; fields separated by exactly one space; hashes may arrive in
  either case and are stored lowercase.
- A record read back must re-pass every rule (slug allow-list, hash grammar, theme count, no slug
  twice, no hash twice, n 1..3, no trailing space, n <= ORB_STUDIO_ORDER_APPS_REC_MAX).

## Acceptance criteria (each a `ck(...)` in tools/host_studio_test.py, named "V16 ...")

Reader, hostile cases (expected outcome in brackets):
1. A full three-app answer with two themes each, built like the site's (APP/THM fixtures plus news
   and flights) → seed on, `full` 1, n_apps 3, every field read; the answer's `updates` still read.
2. Oversize answer (`over=1`) → whole answer bad, no seed [as today].
3. Four apps → `apps` dropped, seed on with the legacy pair, n_apps 1.
4. Three themes on one app → `apps` dropped, legacy pair.
5. Duplicate slug (news twice) → `apps` dropped.
6. Unknown slug ("radar") → `apps` dropped.
7. Bad hex / sha length (63 chars; uppercase; a `g`) in an app and, separately, in a theme → `apps` dropped.
8. Size 0, size over app_max for an app, over theme_max for a theme, fractional, string → `apps` dropped.
9. News with `themes: []` → accepted; news has n_themes 0.
10. A news entry without `themes` → `apps` dropped.
11. Truncated JSON (the answer cut inside `apps`) → whole answer bad [as any malformed JSON].
12. `apps[0]` not the clock; clock sha differs from `app`; clock themes[0] differs from `theme`;
    `theme` absent but the clock lists a theme → `apps` dropped each time.
13. One file hash used twice (news theme = flights theme) → `apps` dropped.
14. `apps` a string, an object, `[]`, `null`, twice → dropped / legacy pair (null: legacy pair, no drop needed).
15. Unknown keys inside an app and inside a theme → skipped, apps kept.
16. A check-in answer with the full seed → read the same as the session answer.

Planner:
17. Every row of the planning table, for each of the three slugs, with the mark bits that matter.
18. An app the orb already has newer (HELD_NEWER) → no step, kept NEWER, note `this orb has a newer news than the seed`.
19. A reboot between app and theme: mark APP(1) with have OWNERS → only news's theme steps;
    mark APP(1)|THEME(1,0) → only its FILE step; all bits set → zero steps.
20. The owner removed news after the seed brought it (mark APP(1), have NONE) → no step, note
    `news was removed from this orb, so the seed left it off`.
21. Idempotent: the same seed planned twice with the same inputs gives the same steps; a seed
    whose every app is OWNERS with mark 0 gives zero steps and the clock's legacy note.
22. The four legacy-equivalence cases above.

Paths and cable:
23. seed_path: clock app → `/api/orb/v1/seed/app`; clock worn theme → `/api/orb/v1/seed/theme`;
    clock second theme, news app, news theme → `/api/orb/v1/seed/<sha>`; uppercase sha → false; cap too small → false.
24. SEEDAPP: good lines with 0, 1, 2 themes; the same slug twice replaces; "radar", a 63-hex hash,
    a third theme, a trailing space, a double space, an empty and a NULL operand → `bad-app` and x unchanged.
25. order_apps_check: clock app hash or first theme not the order's → `bad-app`; a staged clock with
    no theme → `bad-app`; a hash twice → `bad-app`; a list without a clock → NULL.
26. Record round trip for 1, 2, 3 apps; every hostile record (unknown slug, slug twice, bad hash,
    a fourth hash, trailing space, n past the cap, a NUL inside) → false.
27. order_seed with x NULL fills exactly today's fields (the existing `oseed` checks stay green) and
    n_apps 1; with a staged clock second theme and news → apps clock(2 themes), news, full 1.

Words: 28. `python3 tools/host_om_words_test.py` passes with the four words pinned both ways.

Commands:
- `python3 tools/host_studio_test.py` → rc 0, all checks pass
- `python3 tools/host_studio_test.py --mutations` → every mutant killed (add mutants for: the slug
  allow-list, the theme count cap, the clock cross rule, the REMOVED row, the theme-done bit)
- `python3 tools/host_om_words_test.py` → rc 0
- the step's verify (the full gate) → green

While you work, run only this step's own tests; run the verify once at the end of the round, and again only after a fix.

Commit your work before the verify: `make dev` refuses a dirty tree. Commit with
`git -c user.name="Greg Takacs" -c user.email="20398441+gregtakacs@users.noreply.github.com" commit`,
a message in the repo's style (`net: ...`), no Co-Authored-By or "Generated with" trailers.

## Out of scope

- Any change to `main/net/orb_studio.c` beyond the one `orb_studio_core_order_seed(..., NULL, ...)` call.
- `main/net/orb_net.c`, the NVS mark, `run_seed`, the SEEDAPP serial verb (steps 2 and 3).
- `tools/orb-manager/**` (another slice owns installflow/seed.go), the site (orb-os-net), `main/auth/**`, glass code.
- Do not delete or loosen any existing check in host_studio_test.py; the existing B8/BF5/BF13 checks stay green unchanged.

## Notes

- Keep `seed.app`/`seed.theme` parsing byte-for-byte as today: shipped behaviour for answers without `apps`.
- No new array above 256 bytes on a stack in core functions (the apps record is parsed in place).
  `orb_studio_updates_t` and `orb_studio_seed_t` live in EXT_RAM statics in the glue; never put one on a stack in tests' C either beyond what the harness already does.
- If you need a tool or library the image lacks, stop and ask under QUESTIONS; never vendor or download it at runtime as a workaround.
