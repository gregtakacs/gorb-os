# gal5-4: the SDK learns "page" — checked at build time, packed deflated into the editor region — and the fixture app

## Goal

Slice G5 of `docs/gallery-plan.md` §2.8, step 4 of 4 (`docs/specs/gal5-design.md` §3.8, §5).
`app.json` may name a page (`"page": "page/index.html"`); `apps/sdk/orbsdk.py` checks it when
the app is built and packs the page's files into the app's editor region as `page/<path>`
members, **deflated**, so the orb (gal5-2) serves each one as a gzip body without inflating
anything. Add the fixture app `tests/fixtures/pagefix`, whose page is the bench's self-test
of the whole path, and prove the SDK's output is what the firmware's reader admits by running
gal5-1's C reader over a region the SDK built.

## Read first

- `docs/specs/gal5-design.md` §3.2 (the path rule — the SDK enforces the same rule on every
  member, so nothing it packs is unservable), §3.4 (the `pagefix` echo route), §3.8, §5.
- `apps/sdk/orbsdk.py` lines 90-145 (`MANIFEST_KEYS`, `manifest()`, the `os_min` rule),
  396-420 (`EDITOR_KEYS`, `editor_dir`), 561-660 (`editor_region`, `container`), 766-800
  (`cmd_new`, `cmd_build`, `cmd_pack`).
- `tools/make_factory_apps.py` lines 85-110 — the tree-built editor case (the clock's), which
  passes region bytes into `container(editor=…)`.
- `tools/host_sdk_editor_test.py` — the suite pattern for the SDK: scratch app directories,
  regions read back with `zipfile`, `--mutations` over a private copy of `orbsdk.py`.
- `main/page/orb_page_rules.h` (`ORB_PAGE_PATH_MAX` 90, `ORB_PAGE_MEMBER_MAX` 96),
  `main/page/orb_page_zip.h` (`ORB_PZ_CD_MAX` 32768) — the numbers the SDK must not pass;
  read them out of the headers in the suite rather than restating them.
- `apps/sdk/template/` — the template `orbsdk.py new` scaffolds from.
- `tools/host_page_test.py` — gal5-1's C reader harness; add a `section_sdk()` that reuses it.

## Files owned

- modify: `apps/sdk/orbsdk.py` — the `page` key, its check, the packing, the read-back
- create: `tests/fixtures/pagefix/**` — the fixture app (app.json, version.txt, main.c, page/)
- create: `tools/host_sdk_page_test.py` — the SDK's page checks and mutants
- modify: `tools/host_page_test.py` — `section_sdk()`: the C reader over SDK-built regions
- modify: `apps/README.md` — the `page` row of the app.json table (after `editor`, ~line 49) and the `os_min` sentence (~line 211: it needs an editor or a page)

## Contract

**`app.json` `"page"`** (added to `MANIFEST_KEYS`), checked in `manifest()`:

- A string matching `^([a-z0-9_][a-z0-9_-]{0,31})/index\.html$`; group 1 is the page
  directory. Else fail: `<path>: page names <dir>/index.html, a directory of the app and its
  index.html, not <value!r>`.
- The directory exists in the app directory, is not the app's `editor` directory, and holds a
  regular file `index.html`. Else fail with a sentence naming which.
- `os_min` is allowed when the app has an editor **or** a page (the stamp rides either); the
  sentence for neither becomes `os_min rides the editor region, and this app ships neither an
  editor nor a page`.

**The members** (`page_members(appdir, m)` → a sorted list of `(name, bytes)`):

- Every regular file under the page directory, walked in sorted order; a name or directory
  starting with `.` is skipped (not packed, not an error); a symlink anywhere is a failure.
- Member name `page/<relative path with "/">`. Each relative path must pass the device's rule
  (`docs/specs/gal5-design.md` §3.2: segments of `[A-Za-z0-9_-][A-Za-z0-9._-]*`, so no space,
  `%`, `\`, non-ASCII, and no segment starting with `.`), at most 4 segments, at most
  `ORB_PAGE_PATH_MAX` (90) bytes, so the member name is at most 96.
- `orb-page.js` at the page directory's top is a failure: `the orb serves orb-page.js itself;
  rename the page's file`.
- At most 128 files (a module constant `PAGE_FILES_MAX = 128`).

**The region** (`editor_region` stays the one builder; give it the page):

- An app with an editor directory: the editor's members exactly as today (stored, same order,
  same bytes — a region for an app without a page is **byte-identical** to today's), then the
  page members.
- An app with a page and no editor: the `orb-app.js` stamp member (stored, same text as
  today's stamp) then the page members. No `editor.json`.
- Page members are written `ZIP_DEFLATED` at `compresslevel=9`, `ZIP_DATE`, mode 0644; an
  empty file still deflated.
- The read-back covers the page members: each `compress_type == ZIP_DEFLATED`, its CRC, its
  bytes. The zip has no comment. Its central directory (the end record's `cd_size`) is at most
  32768 B, else fail `the page's file list is too long for the orb (<n> B of directory, 32768
  at most): fewer or shorter names`. The region stays at most `EDITOR_MAX`.
- `container()` builds the region when the app has an editor directory **or** a page. A page
  together with a tree-built editor (region bytes passed in, the clock's case) is a failure:
  `a page rides an editor directory's region, and <slug>'s is built by the tree`.

**`apps/README.md`**: one table row, `| `page` | the app's own web page: names `<folder>/index.html`, a folder of the app; `orbsdk.py` packs the folder's files, deflated, into the editor region, and the orb serves them at `http://<orb>/apps/<slug>/`, sandboxed, with an Open button on its settings page. The page calls its app's own routes through `orbPage.fetch(path, init)` from the `orb-page.js` the orb serves beside it (`<script src="orb-page.js"></script>`); it can reach no other route, has no storage, and cannot be framed |`; and the `os_min` sentence says it needs an `"editor"` or a `"page"`.

**The fixture `tests/fixtures/pagefix/`**: scaffold with `python3 apps/sdk/orbsdk.py new
tests/fixtures/pagefix --slug pagefix --title "Page fixture"`, then add `"page":
"page/index.html"` to its app.json and these files (plain, small, no framework, no external
URL, no `localStorage` — the sandbox has no storage):

- `page/index.html` — `<title>Page fixture</title>`, a `<ul id="out">`, `<script
  src="orb-page.js"></script><script src="app.js"></script>`, a `<link rel="stylesheet"
  href="style.css">`, and a form `<form method="post" action="/api/v1/sound/test"><button>Try
  an OS route (the orb must stay silent)</button></form>`.
- `page/app.js` — runs four checks in order and appends one `<li>` per check, text
  `ok: <what>` or `FAIL: <what> (<detail>)`:
  1. `orbPage.fetch("echo")` answers 200 JSON with `ok` true and `method` "GET";
  2. `orbPage.fetch("echo", {method: "POST", headers: {"Content-Type": "application/json"},
     body: '{"a":1}'})` answers 200 with `bytes` 7;
  3. `fetch("/api/v1/status")` must **fail** (a rejected promise or a non-ok status): ok when
     it does;
  4. `fetch("/api/v1/apps/clock/echo", {headers: {"X-Orb-Page": "0".repeat(32)}})` must fail
     the same way: ok when it does.
- `page/style.css` — a few lines of plain styling.
- `page/img/dot.svg` — a tiny SVG the page shows, so a nested member is served.

The fixture is not on the shelf and no tool iterates `tests/fixtures/` for apps; it is packed
on demand (`python3 apps/sdk/orbsdk.py pack tests/fixtures/pagefix -o <dir>`).

## Behaviour and edge cases — `tools/host_sdk_page_test.py`

Scratch app directories (copied from the fixture, then altered), each a check, each failure
judged by its sentence:

- accepted: the fixture as it is (page only); the fixture plus an editor directory (a minimal
  standalone editor like host_sdk_editor_test's); the fixture with `os_min` and no editor;
  a dotfile and a dot-directory inside the page (skipped, not packed).
- refused: `page` of `page.html`, `page/main.html`, `../page/index.html`, `Page/index.html`,
  `/page/index.html`, `page/index.htm`, a number; the directory missing; `index.html` missing;
  the page directory equal to the editor directory; a symlink; a file name with a space, a
  `%`, a `\`, or a non-ASCII byte; 5 segments; a 91-byte path; 129 files; `orb-page.js` at the
  top; a central directory over 32768 B (unreachable under the 128-file cap with 96-byte names,
  so the suite raises the module's `PAGE_FILES_MAX` constant by monkeypatching and packs 260
  files with 90-byte paths — the guard must still bite); a page that pushes the region over `EDITOR_MAX`; a
  page with a tree-built editor.
- accepted names at the edge: `-a.js` and `a..b.txt` (only a leading dot is refused),
  `js/orb-page.js` (only the top-level name is the OS's), a 90-byte path, 4 segments, 128 files.
- the region: page members deflated, editor members stored, the stamp present when there is
  no editor, names sorted, no comment, CRCs right.
- regression: an app without a page builds a region byte-identical to the one it built before
  this step — proved for the shelf by acceptance 4 (`make_factory_apps.py --check` compares the
  committed seed containers), and in this suite by an editor-only scratch app whose region's
  members, order, methods and bytes the suite asserts exactly.
- `--mutations`: at least 15 mutants over a private copy of `orbsdk.py` (each refusal above,
  the deflate flag, the read-back's deflate check, the 32768 cap, the sort, the stamp for a
  page-only app, the os_min relaxation), `mutants caught M/M`, no `MISSED`.

**`section_sdk()` in `tools/host_page_test.py`** (id `T-sdk-region`): build the fixture's
region with `orbsdk.editor_region` (no clang needed for that), write it to a file, and for
every page member ask gal5-1's compiled `orb_pz_find` for `page/<path>`; wrap with the C's
gzip head and tail; `gzip.decompress` equals the fixture's file. `page/index.html` is found;
`editor.json` is not found in a page-only region; the stamp `orb-app.js` comes back
`ORB_PZ_STORED` (not servable, as it must be).

## Acceptance criteria

1. `python3 tools/host_sdk_page_test.py` → `N passed, 0 failed`; `--mutations` → `mutants
   caught M/M`, M ≥ 15, no `MISSED`.
2. `python3 tools/host_page_test.py` → `0 failed` with a `T-sdk-region` line;
   `--mutations` → all caught.
3. `python3 apps/sdk/orbsdk.py pack tests/fixtures/pagefix -o /tmp/pagefix-out` → writes
   `/tmp/pagefix-out/pagefix.orbapp`; `python3 apps/sdk/orbsdk.py inspect
   /tmp/pagefix-out/pagefix.orbapp` reads it back.
4. `python3 tools/make_factory_apps.py --check` → the seed containers are fresh (no shelf app
   changed by a byte); `python3 tools/host_sdk_editor_test.py` passes unchanged.
5. `make check-host PYTHON=/usr/bin/python3` → all `ok`; the firmware builds in-tree and from
   `sdkconfig.defaults` in a scratch dir.

## Out of scope

- `main/**` (the firmware is done), Orb Manager (`tools/orb-manager/**`), the shelf
  (`apps/*/`), `tools/make_factory_apps.py`.
- No `inspect` output changes beyond what already prints, no new CLI command.

## Notes

- The worker has clang 21 (the SDK's build); `pack` compiles the fixture's `main.c`.
- Nothing is installed anywhere: the orchestrator installs the fixture on a real orb later.
  Never run `orbsdk.py install` or reach an orb.
