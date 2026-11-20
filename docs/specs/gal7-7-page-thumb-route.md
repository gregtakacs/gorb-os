# gal7-7: the page's thumbnail route — the dial's own 18 KB `.th`, served, and keyed so two folders can hold one name

Step 7 of gal7, ruling 29's first half. Design: `docs/specs/gal7-design.md` §11.1-§11.5 and §11.8,
§8's checks 5, 9 and 13. Base: `gal-int` plus gal7-1 through gal7-6. OS **v1.9.0**, unreleased. **No
new import, no `apps/sdk/` file, no `orb_app_wasm.c` line, no app file** — this is a route, and routes
are the OS's page server's business, not the SDK's.

## 0. The ruling, and the three rules it does not move

Ruling 29: **the page's grid uses the small thumbnails.** Today `apps/gallery/page/gallery.js` loads
each tile from `cropjpg`, else `preview` — 80-195 KB JPEGs — where the card already holds each photo's
`cache/<key>.th`: **96×96 RGB565, headerless, exactly 18,432 bytes**, the dial's own thumbnail
(`PB_TH 96` at `main/gallery/orb_photo.c:417`, written by `pb_thumb` at `:893` and `:1171`, sized by
`res->th_bytes = PB_TH * PB_TH * 2`, and pinned at `18432` by `tools/host_photo_test.py:3841` and
`:3862`). The step that makes the grid use it is a **route** plus (in step 8) the page that calls it.

Three rules this step does not move:

1. **The cache is the cache.** No file changes format, no header is added, no second thumbnail is
   rendered, nothing is re-encoded: the route serves the 18,432 bytes that are already on the card,
   and a photo with no `.th` because the card ran out of room for it (`orb_photo.c:991`: no room for
   the peek is not no room for the photo, and the thumb shares that window) simply 404s.
2. **The gate is the gate.** The route registers through `orb_page_routes_add` and answers only to
   `Origin: null` with the per-boot token, on the app's own URI, through `orb_page_h_api` — the four
   siblings' door, unchanged. `main/page/` is byte-for-byte untouched by this step (§9's diff line),
   `orb_page_owner_ok` still returns true and files nothing, and the CSP, the token and the CORS rules
   are not loosened, commented on, or worked around.
3. **The key is the key.** `gal_key` (`orb_photo_fmt.c:47-66`) stays FNV-1a-64 over *name, NUL, decimal
   size*, truncated to 12 lowercase hex, and `orb_photo_cache_path` keeps its five-extension whitelist
   (`orb_photo.c:1306-1314`) and its `orb_files_path` (`:1846`). What changes is **which name goes in**
   for a row that lives in a folder, and that is §3.

## 1. Files owned

No `apps/sdk/` file and no `main/app/orb_app_wasm.c` line: the app never sees a cache key, and the
count stays **114** (design §6.1, §11.6).

```
main/gallery/orb_photo_http.c        h_gal_thumb, its row in s_routes, the display-path helper the
                                     refusal ladder and the key both use, and the two error shapes
main/gallery/orb_photo_http.h        its first line: eleven routes become twelve
main/gallery/orb_photo.c             the key's spelling on both sides of the walk: the walk's own
                                     gal_key call for a folder's entry, the merge's, request()'s,
                                     the heal's (gal63's cache-walker arm), and crop_save's
main/gallery/orb_photo.h             orb_photo_display_name's declaration (or the helper's home, if
                                     §3 puts it in orb_photo_fmt.c — that file is then owned too)
main/gallery/orb_photo_fmt.c         gal_key's comment: the name it hashes is the display path, and
                                     the one place a root row's name is used bare
main/gallery/orb_photos.c            the glance's and the show's row lookup — unchanged behaviour, and
                                     the §9 grep that proves the queue learned nothing about folders
apps/gallery/page/gallery.js         the caller's half of the contract: a row whose thumb 404s asks
                                     once and falls back (step 8 owns the loader; this step owns the
                                     sentence in the file's header comment, and nothing else)
tools/orb-manager/pageproxy.go       the relay's content-type pass-through, proved not widened (§5)
tools/host_photo_http_test.py        the twelve rows of §7, the lint, the refusals
tools/host_photo_test.py             the key's two spellings, the heal, the crop-save, the walk
tools/host_card_writes_test.py       the funnel's witness: this step adds no card writer
tools/orb-manager/pageproxy_test.go  one row: a thumb relayed through the hub is byte-identical
docs/gallery-plan.md                 §2.6's `thumb` row (the table is the page's contract)
```

## 2. The route

```c
static const orb_page_route_t s_routes[] = {
    … the four GET media rows …
    { "thumb",      HTTP_GET,  h_gal_thumb },      /* gal7-7: ruling 29's 18 KB tile */
    { "state",      HTTP_GET,  h_gal_state },      /* gal7-4 */
    { "api/v1/status", HTTP_GET, h_gal_status },   /* gal7-6 */
    … the five POST rows …
};
```

`GET /api/v1/apps/gallery/thumb?name=<path>` answers the `.th` file for that one photo, always **exactly
18,432 bytes**, `Content-Type: image/x-rgb565` (a type no browser will ever guess at and none will
render: the caller must know it is raw), `Cache-Control: no-store` (the token is per-boot, and a cached
tile behind a stale token is a tile of the wrong photo), `X-Content-Type-Options: nosniff`, streamed by
`gal_stream_file` — the same one PSRAM piece per request the previews use, so no new read path exists
and a thumb costs one 32 KB buffer like everything else.

The order, which is §6's ladder and the suite's rows:

| step | what | on failure |
|---|---|---|
| 1 | `gal_http_allowed` — the Origin door | 403 `{"error":"not allowed"}` |
| 2 | the query and the `name` parameter (`gal_name`'s rules: one key, `%`-escapes, 55 B max) | 400 `{"error":"not a photo name"}` |
| 3 | **the album's spelled** — the optional `album=<n\|name>` parameter, §4's ladder | 400 `{"error":"bad_album"}` / 404 `{"error":"no_such_album"}` |
| 4 | the display path, and `gal_key` over it (§3) | 404 `{"error":"no_photo"}` for a name no row carries |
| 5 | `orb_photo_cache_path(key, ".th")` | 404 `{"error":"no_photo"}` — the path door refusing is the same answer as no row |
| 6 | the file, whole | `gal_stream_file`'s existing 404 with `{"error":"no_thumb"}` (the `.jpg` siblings' shape, one word different), and the size is checked against `PB_TH*PB_TH*2` **after** the answer is written: a short body is a torn file, and the RST that ends it is what `gal_stream_file` already does for a read that fails mid-leg |
| 7 | the stamp | by `orb_page_h_api`, before this handler (§6.1), so a refused burst is still activity |

The two error words are new to this file and they are the two the page can act on: `no_thumb` means
"fall back to `cropjpg` or `preview`", `no_photo` means "this row is not on the card, forget it". A grid
that cannot tell those two apart re-asks for a deleted photo on every reload.

## 3. The key's folder, which is the step's one real risk

`gal_photo_name_ok` rejects `/` (`orb_photo_fmt.c:105-118`, the byte list at `:113`), so a row's `name`
field is one file's name and a folder's photo has never been *addressable* by its row alone. Step 2
gives the row an album byte; a byte is not a path. The rule this step writes, in one place
(`orb_photo_display_name(rows, count, row, out)` in `orb_photo_http.c`, and its twin inside the walk):

> **The key hashes the display path: the bare file name for a root row, `<folder>/<name>` for a
> folder's.** Album 0 contributes no prefix, so a card with no folders keys exactly as it does today
> and its cache survives the upgrade untouched — which is the whole shelf's population, and the reason
> the sentence is written that way round.

Consequences, each one a test row (§7):

- `orb_photo_http.c`'s stat-then-key ladder (the shape at `:327-345` today: stat the original, derive
  the key, read the cache) grows the prefix between the stat and the hash, **once**, in the helper — so
  `preview`, `cropjpg`, `orig`, `delete` and the new `thumb` cannot drift apart, and the §9 grep finds
  one call site of `gal_key` in this file;
- the walk (`orb_photo.c:2511-2560`), `request()` (`:3298`), the crop save (`:2744`), the merge and the
  heal must all spell it the same way, and the walk is where a mistake is permanent: a folder's rows
  walked with the bare key would be re-added as *new* rows on every walk and every cache file rebuilt,
  forever, in silence. The test for that is the walk-run-twice row, and it is the step's reason for
  being `hard`-adjacent;
- `gal_unlink_key` (`orb_photo_http.c:792`, the five extensions) and the cache sweep are **key-scoped**
  and stay so: a delete unlinks the five files of the key it computed, and a neighbour's identically
  named photo in another folder keeps its own — which is exactly the bug the `folder` prefix closes, and
  §7's row 13 is the two-folders-one-name witness;
- `orb_files_path` (`main/sd/orb_files.c:417`) refuses a key that is not the source's `name_prefix` plus
  the extension, and the gallery's sources are declared with an empty prefix and a `.th` extension
  (`orb_photo.c:468`), so a key is never trusted as a path fragment: it is re-prefixed and
  re-suffixed by the file door, and a `name` that could smuggle a directory component would fail the
  door rather than reach it. That is why `..`, `%2e%2e` and `a/../../b.jpg` all answer 404 in §7's
  traversal row and none of them is answered by a *new* check;
- the alternative — keying on `<album-id> + name + size` — is rejected, and it is Owner question 8:
  a byte is not a folder name, so renaming `2019 Road Trip` to `Road Trip 2019` would orphan every
  cache file in it (≈570 KB per photo, unreclaimable until a full rebuild) and lose each photo's crop
  row, which is the owner's work. Hashing the path makes a **rename** the one album operation that is
  expensive, and tells the truth about what happened; `docs/gallery-plan.md` §2.6's row says so in the
  page's words.

## 4. The album's spelled, and the refusal ladder

A grid that lists every album (`gal7-8`'s filter) must be able to ask for a folder's tile, and two
folders can hold `IMG_147.jpg`. The parameter, first-match wins, in this order:

1. **no `album` parameter** — the row's own album, looked up by name across the whole index. With no
   folders and no parameter this is today's behaviour exactly: a single match answers, **two** matches
   answer `{"error":"ambiguous_name"}` and the page then re-asks with the folder spelled. Ambiguity is
   refused rather than resolved to the first match because the first match depends on walk order, and a
   grid that paints one folder's photo in another's tile is a grid that lies;
2. `album=<n>`, the index from the `albums` array — the form the app and the page's own state use, and
   the form that survives a folder rename;
3. `album=<name>` — the form a human reads in a URL, matched case-folded the way `orb_photo_canon_name`
   folds (`orb_photo.c:1615-1631`), and it resolves against the index's **album table**, never against
   the filesystem, so a folder the name rule refused (`bad_folders`, `gal7-2` §3) is not an album and
   404s here as it does in step 4's settings route;
4. `album=0` is the root, always, and `album=""` is refused 400 — an empty parameter is a page bug, not
   a request for the root, and the two must not be the same word.

`orb_page_rest_ok` is why the URI is `/apps/gallery/thumb` and not `/apps/gallery/thumb.jpg` or
`status.png`: it forbids a dot and an upper-case letter in an app route's rest
(`main/page/orb_page_rules.c:56-80`), and `orb_page_parse_api` caps the rest at 32 bytes (`:138-181`),
which is why step 6's route is `api/v1/status` (inner slash legal, 13 bytes) and no route in the slice
is dotted. Nothing in `main/page/` changes to make either route legal; they were always legal.

## 5. The headers, the CSP, and the hub's relay

The page's CSP is the orb's own and this step does not touch it (`ORB_PAGE_CSP`,
`main/page/orb_page_rules.h:28`): it has always allowed `img-src data:`, and a step that draws a canvas
needs no relaxation — **no `blob:` is introduced anywhere in the slice** (design §11.7: `blob:` would
let a hosted page hold an object URL to the orb's bytes across the token's life, and a one-use canvas
is the smaller power).

The hub's relay (step 5) already streams `GET` and `POST` bodies through `pageapi` with the answer's
content type. Step 7 adds **no** hub code and one hub test: a `thumb` relayed through
`/pageapi/gallery/thumb?…` arrives byte-identical, with `image/x-rgb565` intact, no charset appended,
and the relay's four-header rule (`pageproxy.go`, step 5 §2) unchanged. The row exists because a relay
that decided to be helpful about a binary type is the failure nobody would notice until a grid of grey
squares.

## 6. What it costs, and why 18 KB is the number

A pageful is 48 tiles. The ruling's own comparison: **48 × 18,432 B = 884,736 B** against 48 × 80-195 KB
= **3.8 MB to 9.4 MB** — a pageful today costs up to eleven times the bytes it will cost after this
step, and the plan's measured SPI throughput (`docs/gallery-plan.md` §4's Gold numbers) is the same
ratio in seconds. That is ruling 28's other half: the page stops competing with the gallery for the
card, and the hold in step 6 then rarely needs to be long.

And the win is not only bytes: the tile is **the dial's own pixels** — the same `pb_thumb` box, the same
96×96, the same crop and rotation the glass applies — so the grid and the dial agree about what a photo
looks like, which a `cropjpg` (the *editor's* auto-crop, re-encoded at quality 75 into a ~1 kB JPEG)
and a `preview` (a different scale, a different quantiser) never could. Three renderers of one photo is
the number this step reduces to two.

The refusal ladder's cost, in one line: the tile is not in the index's `list` answer, and a grid that
learned "no tile" at 404 does not re-ask it — step 8's `gallery_thumb` flag keeps a pre-gal7 orb from
asking at all, so a 404 burst is not a device's afternoon.

## 7. Tests

`tools/host_photo_http_test.py`, parts 2 and 5 (the shipped `orb_photo_http.c` compiled verbatim against
the fixture httpd, a scripted card, a scripted index, a `D` dump line):

| # | scenario | the check |
|---|---|---|
| 1 | `GET thumb` on a root row | 200, **exactly 18432** bytes, `image/x-rgb565`, `no-store`, `nosniff`, and the bytes are the fake's `.th` file whole |
| 2 | a folder's row, `?name=2019%20Road%20Trip/IMG_147.jpg` | the key is FNV over the **display path** and the file served is that key's — the two spellings differ, so a mutant that drops the prefix serves nothing and the row bites it |
| 3 | two folders, one `IMG_147.jpg`, 3040 bytes each, different tiles | both answer, and **different bytes**; and the bare `?name=IMG_147.jpg` answers `ambiguous_name` |
| 4 | `album=1` and `album=2019 Road Trip` and `album=0` | the same three answers, and `album=` (empty) 400s, `album=17` and `album=No%20Such` 404 `no_such_album` |
| 5 | a photo with no `.th` (the room case: the row is READY, the peek and the thumb were skipped) | 404 `{"error":"no_thumb"}`, and the `list` route is unchanged — the row is still ready and the glass still shows it |
| 6 | a folder the name rule refused (`Photos/Bad*Name/IMG_1.jpg`) | 404 `no_such_album`, and the `bad_folders` tally in `state` is where the story is told — the same pair of answers step 4 §4 row 6 established |
| 7 | `..`, `%2e%2e%2f`, `a/../../b.jpg`, `a%00.th`, a 56-byte name, a name with a `?` | every one refused **by the existing doors** (`gal_name`, `orb_files_path`, `orb_photo_cache_path`) with the existing status, and the traversal witness is that the fake's `open()` was never called outside the cache directory |
| 8 | a `.th` on the card whose size is 18,431 or 18,433 | answered whole-and-only-18432: the size check runs **after** the headers, so the answer is a torn stream and `sent_any` is set — the same branch `preview`'s rows already drive |
| 9 | the four refusals (real Origin, no token, wrong token, stale token) | the page server's answers, before the handler, unchanged from step 4's rows — this step changes no gate |
| 10 | `--mutations`: every route in `s_routes` answered by a handler, and the table's count read not typed | the lint step 4 wrote, now twelve rows, and a row added without a handler fails here |
| 11 | `GET thumb` stamps the activity table once (step 6's fake counts) | the counter moves by one for a *let-by* request and by zero for each of the four refusals |
| 12 | the `list` route's `folder` field is **not** present (step 8 adds it), and `gallery_thumb` in `state` is true | the step's boundary: this step adds the route and the key, and the page's half is step 8's |

`tools/host_photo_test.py`: **the walk twice** (the same folder yields the same keys, and the second
pass re-opens nothing — the anti-mutant for a permanent re-convert loop); a `crop` saved on a folder's
photo, then the walk, then `cropjpg` — the crop row survives, which is the owner's work and the reason
question 8 is answered with the path; `request()`'s key for a folder's file; the heal: a cache file
whose key matches a folder row's display path is **kept**, and one that matches nothing is reclaimed;
and the two spellings of `gal_key` differ by construction (a root row's key is unchanged from v1, a
folder row's is not the same as its own bare name's).

`tools/host_card_writes_test.py`: no new writer — the step's one card-touching function is a `stat` and
an `open(O_RDONLY)` through the existing funnels, so `orb_sd_write_begin`'s call count does not move.

## 8. Gate checks a reviewer can run

```bash
make check-sandbox                                              # the slice's gate, always
python3 tools/host_photo_http_test.py --mutations               # every mutant caught, no MISSED
git diff --name-only gal-int -- main/page/                      # EMPTY across the whole slice, §8 check 5
git diff --name-only gal7-6..HEAD                                # only the files §1 names
grep -c "gal_key(" main/gallery/orb_photo_http.c                 # 1: the ladder, in one place
grep -c "orb_photo_display_name" main/gallery/orb_photo.c main/gallery/orb_photo_http.c   # 1 each, no third
grep -n '"thumb",      HTTP_GET' main/gallery/orb_photo_http.c  # the row
python3 -c "import json;print(len(json.load(open('apps/sdk/binds.json'))['binds']))"   # 114, unchanged
grep -rn "blob:" apps/gallery/page/ tools/orb-manager/pageproxy.go                     # nothing, §5
grep -rn "frame-ancestors" tools/orb-manager/ | wc -l            # still exactly 1 (step 5's, in pageproxy.go)
```

and `gal7-design` §8's check 13 (the size claim: `18432` appears in the route's check and in the suite
and nowhere else as a literal), plus check 5 re-run because this step is the one a reviewer will suspect
of touching the gate.

## 9. Ship

One commit on `gal7`: `gal7-7: the page's thumbnail route — the dial's own .th, keyed by display path
(ruling 29)`, with `docs/gallery-plan.md` §2.6's `thumb` row in the same commit. Both `version.txt`
files unchanged (design §6.1). No device (ruling 19): the bench row this step would want — a grid of
forty-eight tiles on a card with two folders of the same basename, over SPI, timed against a preview
grid — is the orchestrator's, and the byte counts to compare are §6's.
