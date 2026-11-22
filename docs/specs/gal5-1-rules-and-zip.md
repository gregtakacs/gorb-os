# gal5-1: the page rules and the bounded zip reader, pure C pinned on the host

## Goal

Slice G5 of `docs/gallery-plan.md` §2.8, step 1 of 4 (`docs/specs/gal5-design.md` §3.2, §3.4,
§3.5). Write the two pure modules every later step stands on: `orb_page_rules` (the URI
parsers, the path rule that keeps a request inside an app's own page, the gate and preflight
decisions, the token compare, the MIME table, the generated `orb-page.js`) and `orb_page_zip`
(a zip reader that bounds every offset against the region and frames a deflated member as a
gzip body). No httpd, no card, no ESP-IDF call: both compile on the host with gcc and are
pinned by a new suite with a `--mutations` mode. This is a security boundary: a check that
does not bite is a hole.

## Read first

- `docs/specs/gal5-design.md` — all of it; §3.2 (the URLs and the path rule), §3.4 (the gate
  and preflight tables), §3.5 (the zip's proofs) and §3.6 (the threat ids) are this step's
  contract.
- `main/app/orb_app_manifest.c` lines 30-50 — `slug_ok`: the slug rule `orb_page_slug_ok` must
  equal, byte for byte (`[a-z0-9_]`, 1-23 chars, `ORBAPP_SLUG_MAX` 24 with the NUL).
- `tools/host_photo_test.py` — the suite pattern to copy: the shipped `.c` compiled verbatim
  with `gcc -std=gnu11 -Wall -Wextra -Werror` beside a driver that speaks a line protocol over
  stdin, python holding the references, `check()` lines, the closing `N passed, 0 failed`, and
  `--mutations` (a list of (label, old, new) text swaps in a private copy, each rebuilt and run,
  `BIT` / `MISSED` per mutant, a closing `mutants caught N/M`, exit 0 only when all bit; an
  anchor that is not found exactly once reports `MISSED`).
- `main/gallery/orb_photo_fmt.h` — the header style (a top comment that says what the module
  is for, then each function with its contract).
- `main/CMakeLists.txt` — the `SRCS` list (the `gallery/orb_photo_fmt.c` lines ~124-128) and
  `INCLUDE_DIRS` (`"gallery"` ~166).

## Files owned

- create: `main/page/orb_page_rules.h`, `main/page/orb_page_rules.c` — the rules
- create: `main/page/orb_page_zip.h`, `main/page/orb_page_zip.c` — the zip reader and gzip framing
- create: `tools/host_page_test.py` — the slice's suite (later steps extend it)
- modify: `main/CMakeLists.txt` — the two sources, and `"page"` on the include path

## Contract

### `main/page/orb_page_rules.h`

Includes only `<stdbool.h> <stddef.h> <stdint.h>`. Exactly these names:

```c
#define ORB_PAGE_SLUG_MAX   24u    /* == ORBAPP_SLUG_MAX, NUL included */
#define ORB_PAGE_TOKEN_LEN  32u    /* hex digits; 16 random bytes */
#define ORB_PAGE_PATH_MAX   90u    /* a page path, after the token directory */
#define ORB_PAGE_MEMBER_MAX 96u    /* "page/" + path, NUL excluded */
#define ORB_PAGE_REST_MAX   32u    /* an app route's path after /api/v1/apps/<slug>/ */
#define ORB_PAGE_CSP "sandbox allow-scripts allow-forms; default-src 'self'; ...; frame-ancestors 'none'"  /* v1.9.0: gal5-design §3.3 rule 1 spells it */

bool orb_page_slug_ok(const char *s);
bool orb_page_path_ok(const char *p);
bool orb_page_rest_ok(const char *r);

typedef enum {
    ORB_PU_NONE = 0,   /* not a page URI, or a bad slug: 404 */
    ORB_PU_ENTRY,      /* /apps/<slug> or /apps/<slug>/ */
    ORB_PU_DIR,        /* /apps/<slug>/<seg>  (no slash after seg) */
    ORB_PU_FILE,       /* /apps/<slug>/<seg>/<path>; path may be "" */
} orb_page_uri_kind_t;

typedef struct {
    orb_page_uri_kind_t kind;
    char slug[ORB_PAGE_SLUG_MAX];
    char seg[ORB_PAGE_TOKEN_LEN + 1];   /* "" unless DIR/FILE; a seg longer than 32 → kind stays DIR/FILE with seg "" (never equals a token) */
    char path[ORB_PAGE_PATH_MAX + 1];   /* FILE only: "" means index.html */
    bool path_ok;                       /* FILE only: orb_page_path_ok(path) or path == "" */
} orb_page_uri_t;

void orb_page_parse_uri(const char *uri, orb_page_uri_t *out);

/* /api/v1/apps/<slug>/<rest>: true with slug and rest filled when the shape, the slug rule and
 * orb_page_rest_ok all pass. "/api/v1/apps/editor", "/api/v1/apps/settings" (no second slash)
 * are false: those are the OS's. */
bool orb_page_parse_api(const char *uri, char slug[ORB_PAGE_SLUG_MAX], char rest[ORB_PAGE_REST_MAX + 1]);

/* "null" in any case with surrounding spaces/tabs trimmed. NULL (absent) is false. */
bool orb_page_origin_is_null(const char *origin);

typedef enum {
    ORB_PG_ALLOW = 0,
    ORB_PG_FOREIGN_ORIGIN,   /* 403: an Origin that is present and not null */
    ORB_PG_NO_TOKEN,         /* 403: X-Orb-Page absent, or no token issued for the slug */
    ORB_PG_BAD_TOKEN,        /* 403: X-Orb-Page present and not the slug's token */
} orb_page_gate_t;

/* origin / hdr_tok NULL = header absent; want_tok NULL = no token issued this boot. */
orb_page_gate_t orb_page_gate(const char *origin, const char *hdr_tok, const char *want_tok);

typedef enum {
    ORB_PF_OK = 0,
    ORB_PF_ORIGIN,    /* Origin absent or not null */
    ORB_PF_METHOD,    /* Access-Control-Request-Method absent or not exactly GET / POST */
    ORB_PF_HEADERS,   /* a requested header outside x-orb-page, content-type */
} orb_page_pf_t;

/* req_headers NULL or "" = none requested. The list is comma separated, items trimmed of
 * spaces/tabs, compared case-insensitively; an empty item (",,") is ORB_PF_HEADERS. On OK,
 * *method_out is 0 for GET, 1 for POST. */
orb_page_pf_t orb_page_preflight(const char *origin, const char *req_method,
                                 const char *req_headers, int *method_out);

/* Constant time over ORB_PAGE_TOKEN_LEN bytes: true only when both are exactly 32 lowercase
 * hex digits and equal. NULL either side is false. The loop runs the full length always. */
bool orb_page_tok_eq(const char *a, const char *b);

/* 16 bytes → 32 lowercase hex digits + NUL. */
void orb_page_tok_hex(const uint8_t raw[16], char out[ORB_PAGE_TOKEN_LEN + 1]);

/* By the extension after the last '.', case-insensitive. Unknown or none:
 * "application/octet-stream". */
const char *orb_page_mime(const char *path);

/* The generated orb-page.js, exactly the text in "orb-page.js" below with <slug> and <tok>
 * substituted. Returns the length written (NUL excluded), or 0 when cap is too small, the slug
 * fails orb_page_slug_ok, or tok is not 32 lowercase hex. */
size_t orb_page_js(char *out, size_t cap, const char *slug, const char *tok);

/* A refused request's JSON body for a gate result (the status is always "403 Forbidden"):
 * the bodies under "Gate bodies" below. ORB_PG_ALLOW → NULL. */
const char *orb_page_gate_body(orb_page_gate_t g);
```

**The rules, exactly.**

- `orb_page_path_ok`: 1..`ORB_PAGE_PATH_MAX` bytes, each in `[A-Za-z0-9._-/]`; not starting
  or ending with `/`; no `//`; no segment (between slashes, or at either end) whose first byte
  is `.`. So `a.js`, `img/x.png`, `a-b_c.d.css` pass; `""`, `/a`, `a/`, `a//b`, `../a`,
  `a/../b`, `./a`, `.env`, `a/.git/x`, `%2e%2e/a`, `a%2fb`, `a\b`, `a b`, a NUL inside a
  longer buffer (stops early — the function reads a C string), 91 bytes all fail.
- `orb_page_rest_ok`: 1..`ORB_PAGE_REST_MAX` bytes in `[a-z0-9_-/]`, same slash rules as the
  path (no leading/trailing `/`, no `//`); no dots at all.
- `orb_page_parse_uri`: works on the bytes up to the first `?` (a query never matters). Prefix
  `/apps/` exact, case-sensitive; the slug runs to the next `/` or the end and must pass
  `orb_page_slug_ok`, else `ORB_PU_NONE`. `/apps/<slug>` and `/apps/<slug>/` are `ENTRY`.
  `/apps/<slug>/<seg>` with nothing after `seg` is `DIR`. `/apps/<slug>/<seg>/<rest>` is
  `FILE` with `path` = rest (possibly ""); `path_ok` = `rest == ""` or `orb_page_path_ok(rest)`;
  a rest longer than `ORB_PAGE_PATH_MAX` gives `path` "" and `path_ok` false. `/apps`,
  `/apps/`, `/appsx/…`, `/apps//x`, `/apps/Bad/` are `NONE`.
- `orb_page_parse_api`: prefix `/api/v1/apps/` exact; then slug to the next `/` (a `/` must
  follow); then rest to `?` or the end, passing `orb_page_rest_ok`.
- `orb_page_gate`, in this order: origin present and not null → `FOREIGN_ORIGIN`; `want_tok`
  NULL or `hdr_tok` NULL → `NO_TOKEN`; `!orb_page_tok_eq(hdr_tok, want_tok)` → `BAD_TOKEN`;
  else `ALLOW`. (`hdr_tok` is compared as sent: no trimming, no case folding.)
- `orb_page_mime` table: `html htm` → `text/html; charset=utf-8`; `js mjs` →
  `text/javascript; charset=utf-8`; `css` → `text/css; charset=utf-8`; `json` →
  `application/json`; `svg` → `image/svg+xml`; `png` → `image/png`; `jpg jpeg` → `image/jpeg`;
  `gif` → `image/gif`; `webp` → `image/webp`; `ico` → `image/x-icon`; `woff2` → `font/woff2`;
  `txt` → `text/plain; charset=utf-8`; `wasm` → `application/wasm`; `webmanifest` →
  `application/manifest+json`.

**Gate bodies** (`orb_page_gate_body`): `FOREIGN_ORIGIN` →
`{"error":"an app's routes answer its own page only"}`; `NO_TOKEN` and `BAD_TOKEN` →
`{"error":"this route answers its app's page only: open the page from the orb's settings"}`.

**orb-page.js**, one line plus a trailing newline, verbatim (`<slug>`, `<tok>` substituted):

```
window.orbPage=Object.freeze({slug:"<slug>",api:"/api/v1/apps/<slug>/",fetch:function(p,o){o=Object.assign({},o||{});var h=new Headers(o.headers||{});h.set("X-Orb-Page","<tok>");o.headers=h;return fetch("/api/v1/apps/<slug>/"+String(p).replace(/^\/+/,""),o);}});
```

### `main/page/orb_page_zip.h`

Includes only `<stdbool.h> <stddef.h> <stdint.h>`.

```c
#define ORB_PZ_CD_MAX      32768u           /* the central directory's cap: one piece */
#define ORB_PZ_UNCOMP_MAX  (8u * 1024u * 1024u)
#define ORB_PZ_GZ_HEAD     10u
#define ORB_PZ_GZ_TAIL     8u

/* Read n bytes at off into dst. 0 on success; any other value is an I/O failure. The reader
 * never asks for a range past `size`, and the callback must refuse one if asked. */
typedef int (*orb_pz_read_fn)(void *ctx, uint32_t off, uint8_t *dst, uint32_t n);

typedef enum {
    ORB_PZ_OK = 0,
    ORB_PZ_NOT_FOUND,  /* no record of that name */
    ORB_PZ_BAD,        /* the region is not a zip this reader admits, or it lies */
    ORB_PZ_STORED,     /* the member exists but is not deflated */
    ORB_PZ_DUP,        /* two records carry the wanted name */
    ORB_PZ_IO,         /* the callback failed */
} orb_pz_res_t;

typedef struct {
    uint32_t data_off;     /* region-relative start of the deflate stream */
    uint32_t comp_size;
    uint32_t uncomp_size;
    uint32_t crc32;
} orb_pz_entry_t;

/* scratch must hold ORB_PZ_CD_MAX bytes (the caller's one PSRAM piece buffer). `why`, when
 * not NULL, gets a static sentence naming the first proof that failed ("" on OK). */
orb_pz_res_t orb_pz_find(orb_pz_read_fn rd, void *ctx, uint32_t size, uint8_t *scratch,
                         uint32_t scratch_size, const char *member, orb_pz_entry_t *out,
                         const char **why);

void orb_pz_gzip_head(uint8_t out[ORB_PZ_GZ_HEAD]);           /* 1f 8b 08 00 00 00 00 00 00 ff */
void orb_pz_gzip_tail(const orb_pz_entry_t *e, uint8_t out[ORB_PZ_GZ_TAIL]);  /* crc32 LE, uncomp LE */
```

`orb_pz_find` proves every item of `docs/specs/gal5-design.md` §3.5, in that order, with
these exact refusals: `size < 22`, a scratch smaller than `ORB_PZ_CD_MAX`, a NULL argument,
and a member longer than `ORB_PAGE_MEMBER_MAX` are `ORB_PZ_BAD` (the zip header must not
include orb_page_rules.h: define its own `ORB_PZ_NAME_MAX 96u` and the suite checks the two
agree). All arithmetic on offsets is `uint64_t`. Reads it makes: the last 22 bytes, then the
central directory in one call (`cd_size` bytes into scratch), then the wanted record's local
header: its fixed 30 bytes into a stack buffer, then its name (`name_len` bytes, which must
equal the central name's length, so ≤ `ORB_PZ_NAME_MAX`) into a second stack buffer of
`ORB_PZ_NAME_MAX` bytes. The local extra field is never read; only its length enters
`data_off`. It inflates nothing and allocates nothing.

## Behaviour and edge cases

- The suite's zip fixtures are built in python with `zipfile` (`ZIP_DEFLATED`, level 9, the
  SDK's fixed date) and then damaged by byte surgery, one fault per fixture: end record moved
  (a comment added), wrong signature, disk numbers ≠ 0, counts disagreeing, `cd_off + cd_size`
  ≠ `size − 22`, `cd_size` over 32768, a count larger than fits, a record's name length running
  past the directory, the walk ending short of / past `cd_size`, a duplicate name, a stored
  member, flag bit 0, flag bit 3, `comp_size` 0 and 1, `uncomp_size` over 8 MiB, a local header
  offset past `cd_off`, `data_off + comp_size` past `cd_off`, a local signature wrong, a local
  name differing by one byte, local method / CRC / sizes differing from the central record, a
  local extra so long that `data_off + comp_size` passes `cd_off`, `0xFFFFFFFF` sizes (zip64), offsets that wrap 32 bits, and members
  named `../evil`, `page/../evil`, `/abs`, `page\\x`. Each must come back with the result the
  rules above name, and a read callback that counts proves no read went past `size`.
- **Gzip round trip:** for every good member of a fixture (an empty file, a 1-byte file, a
  100 KB compressible text, a 70 KB incompressible random blob, a file in a subdirectory),
  the suite asks the C for the entry, cuts `region[data_off : data_off + comp_size]`, wraps it
  in the C's head and tail, and `gzip.decompress` must return the original bytes.
- **The URI and path rules** are judged against a python model over a corpus of at least 200
  strings (every case listed above, plus generated ones: random bytes from the allowed set
  and from all of 0x20-0x7e, each with slashes and dots sprinkled), and `orb_page_slug_ok`
  agrees with `slug_ok` from `orb_app_manifest.c` — the suite lifts that static function
  out of the shipped file by text (the way host_photo_test lifts what it needs) and runs both
  over the same corpus.
- `orb_page_tok_eq`: equal, one digit off at the first / last place, uppercase hex, 31 and 33
  digits, a non-hex byte, NULLs. A lint pins that its loop has no early `return`/`break`.
- `orb_page_preflight`: every case of the table, including `"X-Orb-Page, Content-Type"`,
  `"content-type"`, `" x-orb-page "`, `"x-orb-page,authorization"` (headers),
  `"get"` (method: refused — exact match), `"PUT"`, an absent method.
- `orb_page_js`: the exact text for `pagefix` and a known token; cap one byte short → 0; a
  bad slug → 0; an uppercase token → 0.

## Acceptance criteria

1. `python3 tools/host_page_test.py` → ends with `N passed, 0 failed`, N ≥ 250.
2. `python3 tools/host_page_test.py --mutations` → `mutants caught M/M` with M ≥ 30, no
   `MISSED`. The mutants must cover at least: each path-rule clause (dot segment, `//`, leading
   and trailing `/`, the allowed set, the length cap), the slug rule's length, the query cut,
   each `orb_page_gate` branch and its order, each preflight clause, `tok_eq`'s length and hex
   checks, each zip proof listed in Behaviour (one mutant per proof at least), the 64-bit
   overflow check, the gzip head's bytes and the tail's byte order.
3. The test file names the design's threat ids it pins here: `grep -c 'T-traversal\|T-zip-lies\|T-token-shape' tools/host_page_test.py` → ≥ 3, and the run prints a line containing each.
4. `make check-host PYTHON=/usr/bin/python3` → every suite `ok`.
5. The firmware builds in-tree and from `sdkconfig.defaults` in a scratch dir (the chain's
   verify runs both), with the two new sources compiled (`-Werror` is the build's).

## Out of scope

- No httpd handler, no card read, no route registration, no change to `main/net/orb_net.c`:
  gal5-2 and gal5-3.
- No inflate anywhere, no zlib, no miniz.
- Do not modify `main/app/*`, `main/net/*`, `apps/*`, any other suite.

## Notes

- Both modules are pure so the suite can compile them verbatim; keep `esp_*`, `ESP_LOG*`,
  FreeRTOS and `sdkconfig.h` out of them entirely.
- The suite's later sections (gal5-2's fake httpd, gal5-3's lints, gal5-4's SDK cross-check)
  will be added to the same file: give it sections (`def section_rules()`, `def
  section_zip()`, …) and one `main()` that runs them, so the next steps add a section and a
  mutant list rather than rewriting it.
- There is no device in this step and no network: never try to reach an orb.
