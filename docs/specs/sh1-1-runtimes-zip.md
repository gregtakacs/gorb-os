# SH1 step 1: `orb-runtimes-<tag>.zip`, the editor runtimes as their own release file

## Goal

Slice SH1 of orb-os-net `docs/design.md` §12, gorb-os half, step 1 of 3. The owner ruled
(2026-11-18) that the editor runtimes (`theme@1`, `studio@1`, `baker@1`, ...) become their own
release file, `orb-runtimes-<tag>.zip`, that the site's release pull (R1) reads, so a gorb-os
release needs no site change. The site half already exists and defines the archive; this step
writes the program that **builds** it reproducibly from a built `orb-manager`, **checks** it
(the same rules the site applies), and **self-tests** the checker against hostile archives.
Step 2 wires it into the release workflow; this step does not touch any workflow.

## Read first

- `/home/greg/docker/worktrees/orb-os-net-sh1-site-ro` (read-only mount, a snapshot of the site's `sh1-site`
  branch): `docs/specs/sh1-design.md` section "The runtime zip" (the contract, quoted below) and
  the "Hostile inputs" table; `src/lib/zip.ts` (the site's zip reader: what it refuses) and
  `src/lib/runtime-bundle.ts` (the manifest rules: `verifyRuntimesZip`, `checkRuntimeEntries`,
  `checkRunnerEntries`, `checkContract`, `checkNothingExtra`). Your `--check` must refuse
  everything those refuse, with its own sentences. Read them; do not copy TypeScript.
- `tools/orb-manager/packaging/orb-web.sh` — the existing release-file packer: the same three
  inputs (export-runtime from the binary, `web/runtime/_runner/`, `contract/`), the
  reproducibility argument, the refusal to overwrite an existing output.
- `tools/orb-manager/packaging/orb-firmware.sh` — O0's packer: its `--check` / `--self-test`
  shape (lines 1-60 for the interface, `zip_bytes` near line 466 for fixed member dates, the
  fixture table after line 479). Imitate that shape in Python, as one program.
- `tools/orb-manager/extract.go` 553-615 — `export-runtime`: it writes `<out>/<id>/<file>` and
  `<out>/runtime.json` = `{"format":1,"hub":"<version>","ids":[{"id","vendor","files":[{"name","bytes","sha256"}]}]}`,
  ids sorted, files sorted by name.
- `tools/orb-manager/contract/editor-api.json` (top level: `format` 1, `steps` list, plus other
  keys) and `tools/orb-manager/web/runtime/_runner/` (today one file, `migrate.js`).
- `tools/orb-manager/Makefile` — `web:` target (around line 283) and `manager:` (101): the shape of
  the new `runtimes:` target. Root `Makefile` — the `web:` target and the header comment list.
- `tools/host_publish_test.py` — host-suite style: module docstring that says what is under test,
  subprocess-driven cases, `ok`/`FAIL` lines, exit 0 only when every case passed.

## Files owned

- create: `tools/orb-manager/packaging/orb-runtimes.py` — build / `--check` / `--self-test`, one program, Python 3 stdlib only.
- create: `tools/host_runtimes_zip_test.py` — host suite (picked up by `make check-host` and `make check-sandbox` automatically).
- modify: `tools/orb-manager/Makefile` — `runtimes` target.
- modify: `Makefile` — `runtimes` target, `.PHONY`, header comment line.

## Contract

### The archive (verbatim from the site's sh1-design.md)

A plain zip (stored or deflated members only; no zip64, no encryption, no symlinks), at most
64 MiB, at most 4096 members, no member over 16 MiB uncompressed, at most 128 MiB uncompressed in
total. **No top folder**: members sit at the zip's root.

```
orb-runtimes.json                 the manifest (required, at most 1 MiB)
runtime/<id>/<file>               every runtime file, laid out by URL exactly as
                                  `orb-manager export-runtime` lays out runtime/ today
runner/<file>                     the migration runner; optional, but if any runner file
                                  is listed, runner/migrate.js must be one of them
contract/editor-api.json          the hub editor-API contract; optional
```

Every member must be listed in the manifest, and every listed file must be present. (The site
ignores directory entries; **we write none**.) `runtime/runtime.json` (export-runtime's report)
is **not** a member: its content becomes the manifest.

`orb-runtimes.json`, format 1:

```json
{
  "format": 1,
  "version": "v1.9.0",
  "hub": "v1.9.0",
  "runtimes": [
    { "id": "theme@1", "vendor": false, "files": [ { "name": "session.js", "bytes": 18234, "sha256": "<64 lowercase hex>" } ] }
  ],
  "runner": [ { "name": "migrate.js", "bytes": 5120, "sha256": "<64 lowercase hex>" } ],
  "contract": { "bytes": 40211, "sha256": "<64 lowercase hex>" }
}
```

- `format`: the integer 1.
- `version`: the release tag; equals the tag in the file name.
- `hub`: runtime.json's `hub` (the binary's own version) — the builder copies it, never invents it.
- `runtimes`: runtime.json's `ids` entries **unchanged** (`id`, `vendor`, `files`), in
  runtime.json's order. Ids match `^[a-z][a-z0-9_-]*@[0-9][0-9A-Za-z.-]*$`, at most 64
  characters, each once, at most 256 ids; `files` non-empty; each `name` a plain relative path
  (no `..` segment, no leading `/`, no `\`, no `:`, no NUL, no empty segment), at most 255
  characters, once per id; `bytes` its exact length, `sha256` its lowercase hex digest. Member:
  `runtime/<id>/<name>`.
- `runner`: every regular file under `tools/orb-manager/web/runtime/_runner/`, recursively,
  sorted by relative name (`/`-separated), same three keys; member `runner/<name>`. The builder
  refuses when `migrate.js` is not among them.
- `contract`: `{"bytes", "sha256"}` of `tools/orb-manager/contract/editor-api.json`; member
  `contract/editor-api.json`. The builder refuses a contract that is not JSON with `format` == 1
  and a list `steps`.

Manifest bytes: `json.dumps(doc, indent=2, ensure_ascii=True) + "\n"`, keys in the order shown
(`format, version, hub, runtimes, runner, contract`; inside a runtime `id, vendor, files`; inside
a file `name, bytes, sha256`).

### Reproducible zip

- Member order: `orb-runtimes.json`, then every `runtime/<id>/<name>` (manifest id order, then
  name order), then `runner/<name>` (name order), then `contract/editor-api.json`.
- Every member: `zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))`, `compress_type = ZIP_DEFLATED`,
  written with `compresslevel=9`, `create_system = 3`, `external_attr = 0o100644 << 16`, no extra
  field, no comment, written with `writestr` into an in-memory `io.BytesIO` (so no data
  descriptors and no zip64). No directory entries.
- Written to `<out dir>/orb-runtimes-<tag>.zip` through a temporary file in the same directory
  and `os.replace`, so a failed build leaves no partial file.
- The build packs **twice in memory** and refuses if the two byte strings differ
  (`orb-runtimes.py: two packs of one tree gave different bytes`), then runs the full `--check`
  on the written file before printing success.

### Command line (`tools/orb-manager/packaging/orb-runtimes.py`, executable, `#!/usr/bin/env python3`)

```
orb-runtimes.py <tag> <out dir> <orb-manager binary>
orb-runtimes.py --check <zip>...
orb-runtimes.py --self-test
```

- `<tag>`: must match `^v[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z][0-9A-Za-z.-]*)?$` and be at most 64
  characters (a release tag `v1.8.4`, a rebuild `v1.8.4-2`, or `git describe` output such as
  `v1.8.4-3-gabc1234` / `v1.8.4-dirty` on a by-hand run). Anything else: exit 1,
  `orb-runtimes.py: <repr> is not a release tag (vX.Y.Z or vX.Y.Z-N)`, nothing written, the out
  dir not created.
- The output file already exists → exit 1, `orb-runtimes.py: <path> already exists: remove it to rebuild it`.
- `<orb-manager binary>` not an executable file → exit 1, `orb-runtimes.py: no executable orb-manager at <path> — run make manager first`.
- Build: runs `<bin> export-runtime <tmp>/runtime` (stdout discarded, stderr passed through; a
  non-zero exit → exit 1 naming the exit code), reads `<tmp>/runtime/runtime.json`, and refuses
  (exit 1, one sentence) when: runtime.json is missing or not format 1; a listed file is missing
  or its bytes/sha256 differ from runtime.json; the export tree holds a file runtime.json does not
  list (other than runtime.json itself); any manifest rule above fails; a limit (64 MiB archive,
  4096 members, 16 MiB a member, 128 MiB total, 1 MiB manifest) would be exceeded. The temporary
  directory is removed on every path (success, refusal, exception).
- Success prints exactly two lines on stdout: the zip's path, then `<sha256>  orb-runtimes-<tag>.zip`
  (the `sha256sum` format). Exit 0.
- `--check <zip>...`: checks each file; prints `ok   <path>: <n> runtimes, <m> files, <version>`
  per accepted file; on the first refusal prints `orb-runtimes.py: <path>: <sentence>` on stderr
  and exits 1. It never writes anything.
- `--self-test`: see below. Exit 0 only when the good archive is accepted and every hostile
  one is refused **for the reason it was built for** (its expected phrase is in the refusal).
  Last line: `self-test: 1 accepted, <N> refused as built`.
- Wrong usage (no args, unknown flag, `--check` with no file, wrong argument count) → exit 2 with
  the three usage lines on stderr.

### What `--check` refuses (each a sentence naming the member or field)

The file name is not `orb-runtimes-<tag>.zip` with a tag as above; the file is over 64 MiB; it is
not a zip / is cut short; a zip64 end-of-central-directory record or locator is present
(signatures `PK\x06\x06` / `PK\x06\x07` in the tail); more than 4096 members; a member is
encrypted (flag bit 0); a compression method other than 0 or 8; a symlink member
(`(external_attr >> 16) & 0o170000 == 0o120000`); a member name that is absolute, contains `..`
as a segment, `\`, `:`, NUL, or an empty segment (`a//b`); two members with the same name; a
member that is also a folder of another member (`a` and `a/b`); a member over 16 MiB declared or
actual; over 128 MiB in total; a CRC mismatch or a member that inflates to other than its
declared size (read every member fully); no `orb-runtimes.json`; a manifest over 1 MiB, not
UTF-8 JSON, not an object, or with a duplicate key anywhere (`object_pairs_hook`); `format` not
the integer 1 (`true` is not 1); `version` not a string equal to the file name's tag; `hub` not a
non-empty string of at most 64 characters; `runtimes` missing, empty, not a list, or over 256;
any id/file rule in the Contract above; `runner` present but not a list, or non-empty without
`migrate.js`; `contract` present, not null, and not an object with `bytes`/`sha256`, or its
member missing, or the member not JSON `{"format": 1, "steps": [...]}`; a listed member missing;
a member's length or sha256 not the manifest's; any member the manifest does not list (directory
entries — names ending `/` with size 0 — are ignored, as the site ignores them). Unknown keys in
the manifest and its entries are allowed (the site ignores them).

### `--self-test`

In a `tempfile.mkdtemp()` directory (removed at the end, pass or fail), build a good archive
**from synthetic inputs** through the same internal pack function the build uses (two runtime
ids with two files each, one in a subfolder, a runner `migrate.js`, a contract), check it is
accepted, then build at least these hostile archives and require each refused with its phrase:
member not in the manifest; manifest names a missing member; wrong sha256; wrong bytes; format 2;
format `true`; version not the file name's tag; bad runtime id (`Theme@1`); id listed twice; file
listed twice under one id; file name with `..`; member named `../x`; member named `/x`; member
`a\b`; duplicate member; file-and-folder (`runtime/theme@1/a` and `runtime/theme@1/a/b`);
symlink member; encrypted flag; method 12 (bzip2, set by patching the header bytes); CRC
mismatch (one payload byte flipped in a stored member); runner listed without `migrate.js`;
contract not `{"format":1,"steps":[]}`; manifest with a duplicate key; no manifest; not a zip;
file name not `orb-runtimes-<tag>.zip`; a zip64 locator appended. Fixtures are built with
`zipfile` plus byte patches where `zipfile` cannot write the hostile shape.

### Make targets

- `tools/orb-manager/Makefile`:
  ```make
  ## runtimes: the release's runtimes file, bin/runtimes/orb-runtimes-<version>.zip (SH1): every
  ## runtime id this build serves, the migration runner and the editor API contract, with the
  ## orb-runtimes.json manifest the site's release pull reads. Reproducible.
  runtimes: manager
  	@rm -f $(BIN_DIR)/runtimes/orb-runtimes-*.zip
  	python3 packaging/orb-runtimes.py $(VERSION) $(BIN_DIR)/runtimes $(BIN_DIR)/orb-manager
  ```
  and `runtimes` added to that Makefile's `.PHONY`.
- Root `Makefile`: `runtimes:` → `$(MAKE) -C tools/orb-manager runtimes`, `runtimes` in `.PHONY`,
  and a header line `#   make runtimes       the release's runtimes file, into tools/orb-manager/bin/runtimes/ (SH1)`.

### `tools/host_runtimes_zip_test.py`

Stdlib only, no Go, no network. Cases (each prints `ok   <case>` or `FAIL <case>: <why>`, the
suite exits 1 on any FAIL):

1. `--self-test` exits 0 and its last line matches `self-test: 1 accepted, \d+ refused as built`
   with at least 25 refused.
2. A **fake `orb-manager`** (a Python script the test writes into its temp dir and marks
   executable; on `export-runtime <dir>` it writes two ids, `theme@1` with `session.js` and
   `fonts/a.woff2`, `ui@1` with `ui.css`, and a correct runtime.json with `hub` = `v9.9.9-test`)
   builds `orb-runtimes-v9.9.9.zip` into out dir A and out dir B: both exit 0, the two files are
   byte-identical, stdout's second line is the sha256 line of the file.
3. That zip's member list is exactly, in order: `orb-runtimes.json`,
   `runtime/theme@1/fonts/a.woff2`, `runtime/theme@1/session.js`, `runtime/ui@1/ui.css`,
   `runner/migrate.js`, `contract/editor-api.json` (the real runner and contract from the tree);
   every member has date `(1980,1,1,0,0,0)`, method 8, mode `0o100644`; no name ends with `/`;
   the manifest has `version` `v9.9.9`, `hub` `v9.9.9-test`, `vendor` kept, digests right.
4. `--check` accepts it; `--check` of a copy renamed `orb-runtimes-v9.9.8.zip` is refused
   (version vs name).
5. Refusals with nothing written: bad tags (`''`, `1.8.4`, `latest`, `v1.8`, `../x`, `v1.8.4/x`);
   an existing output file (left untouched: same bytes after); a missing binary; a fake binary
   that exits 3; a fake binary whose tree holds an unlisted extra file; one whose runtime.json
   lies about a digest. Each exits 1 with `orb-runtimes.py:` on stderr and leaves no
   `orb-runtimes-*.zip` (nor a temporary file) in the out dir.
6. Usage errors exit 2.

## Acceptance criteria

1. `python3 tools/host_runtimes_zip_test.py` → exit 0, every case `ok`.
2. `python3 tools/orb-manager/packaging/orb-runtimes.py --self-test | tail -1` → `self-test: 1 accepted, N refused as built`, N ≥ 25.
3. `make -C tools/orb-manager runtimes VERSION=v9.9.9` twice (copy the first zip aside) → both
   succeed, `cmp` says the two zips are identical, `--check` accepts the result, and its
   manifest lists `theme@1`, `studio@1`, `baker@1` with `hub` == `v9.9.9`.
4. `make check-sandbox` green (no `FAIL`, no `make: ***`), `sh docs/specs/s3-gotest.sh` green.

## Out of scope

- Any workflow (`.github/**`), `RELEASING.md`, `BUILDING.md`, `tools/release_notes.sh`: step 2.
- `orb-web.sh` and the orb-web tarball stay exactly as they are.
- No Go change: export-runtime already gives everything.
- Do not modify: `tools/orb-manager/packaging/orb-firmware.sh`, anything under `tools/orb-manager/internal/`, `apps/`.

## Notes

- Python 3 stdlib only (`zipfile`, `zlib`, `json`, `hashlib`, `struct`): it runs on the GitHub
  ubuntu runner and in the worker image's system python, neither of which has extra packages.
- Never source `$IDF_PATH/export.sh` in the shell that runs `make check-sandbox`; the IDF venv's
  python has no tzdata and the host suites break. `make check-sandbox` builds the firmware itself.
- `check_app_versions.py` (inside the gate) needs the release tags; they are in this checkout.
- The site's reader is the authority; the lead runs it against your real zip after the chain.
  Your `--check` exists so a bad archive fails the release job, not the site's pull.
