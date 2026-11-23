# An app upload says "stored" only when the card holds the bytes that were sent

## Goal

Bench finding F3 (integration-16cdceba on Bronze, 2026-11-19): `clock-unsigned.orbapp` and
`clock-app-a.orbapp` carry the same header (`v1.8.2+8da806e`); the signed one is the unsigned one
plus a K1 signature trailer (1060328 vs 1060448 bytes). With the unsigned one on the card,
`POST /api/v1/sd/app?overwrite=1` with the signed one answered `{"state":"stored","bytes":1060448}`
and the card kept the unsigned bytes. Cause: `orb_app_upload_end()` (`main/app/orb_app_install.c`
~2024–2140) calls a file "unchanged — kept as is" when the HEADER identity tuple matches, before it
looks at `overwrite`, and the tuple cannot see the trailer (nor any byte the header's CRCs do not
cover). Fix the door: "unchanged" means byte-identical; a differing file of the same stamp is
replaced with `overwrite=1` and refused honestly without it; and orbfake's double follows the same
rule.

## Read first

- `main/app/orb_app_install.c`: `rd_at`, `app_hdr_validate` (~1934), `orb_app_upload_begin/data/end/cancel` (~1957–2160), the duplicate-policy comment block.
- `main/app/orb_app_install.h` (~195–275): the upload API and `ORB_APP_UPLOAD_E_DUP`.
- `main/net/orb_net.c` `h_app_upload` (~8893–9075): the replies.
- `tools/host_orbapp_install_test.py` (~480–560) and `tools/host_orbapp_wasm_test.py` (~380–400, ~480–490): source lints that pin the identity tuple's words. They must keep passing unchanged: the tuple stays, the byte check is added beside it.
- `tools/host_orbapp_reader_test.py`: how the reader (`orbapp_parse_header`, `orbapp_check_header`, `orbapp_check_file_layout`) is compiled for the host.
- `tools/orbapp.py`, `tools/make_app_fixture.py`, `tests/fixtures/plain.orbapp`, and `tools/orbsign.py sign-app --key tests/fixtures/keys/private/TEST-ONLY-app-a… IN OUT` (read its `--help`): how to make a container and its signed twin.
- `tools/orb-manager/internal/orbfake/apps.go` `serveAppUpload` (~1036–1105) and its tests in `apps_test.go` / `k1_test.go`.

## Files owned

- modify: `main/app/orb_app_install.c` — the byte comparison and the three outcomes
- modify: `main/app/orb_app_install.h` — `ORB_APP_UPLOAD_KEPT` and the comment that describes the policy
- modify: `main/net/orb_net.c` — `h_app_upload`'s reply for the kept case only
- create: `tools/host_app_upload_test.py` — the behavioural host test
- modify: `tools/orb-manager/internal/orbfake/apps.go` — the same rule in the double
- modify: `tools/orb-manager/internal/orbfake/apps_test.go` — Go tests for the double's rule

## Contract

1. A new result code in `orb_app_install.h`: `#define ORB_APP_UPLOAD_KEPT ((esp_err_t)0x0101F4)` —
   "the card already holds exactly these bytes under that name; nothing was written".
2. `orb_app_upload_end(u, overwrite, why)`, once the new file has passed `app_hdr_validate` and the
   destination `final` is known, and a file already exists at `final`:
   - **byte-identical** (same size AND same bytes, compared by reading both files from the card in
     chunks) → unlink the scratch, return `ORB_APP_UPLOAD_KEPT`;
   - **different** (any byte or the size differs; also when the existing file fails
     `app_hdr_validate`) and `overwrite` false → unlink the scratch, `*why = "a different app with
     that name is already on the card"`, return `ORB_APP_UPLOAD_E_DUP`;
   - **different** and `overwrite` true → replace (`unlink(final)` then `rename`), return `ESP_OK`.
   - The header identity tuple stays in the code exactly as written (the lints pin it): it is a cheap
     first test — a tuple mismatch is already "different" without reading the old file's bytes; a
     tuple match must still pass the byte comparison before it can be called identical. Compare the
     sizes (`fstat`/`stat`) before reading any byte; different sizes are different.
   - The comparison buffer: two chunks of at most 512 bytes each, allocated with
     `heap_caps_malloc(n, MALLOC_CAP_SPIRAM)` (falling back to plain `malloc` only if PSRAM gives
     none), freed on every path. No new static buffer, no stack buffer over 64 bytes (the httpd task
     has 8 KB and the FatFs chain already uses much of it). A read error on either file is
     "different" (and logged), never "identical".
   - Every existing path (no file at `final` → rename; a rejected header → 422 path; the scratch
     always removed on failure; the card lock released on every return) keeps its behaviour.
3. `h_app_upload` (orb_net.c): `ORB_APP_UPLOAD_KEPT` → `200 {"state":"stored","bytes":N,"unchanged":true}`
   (the card holds those bytes, so "stored" is true); `ESP_OK` → `200 {"state":"stored","bytes":N}`
   as today; `ORB_APP_UPLOAD_E_DUP` → the existing 409 body, unchanged. No other reply changes.
4. orbfake `serveAppUpload`: keep a SHA-256 of each stored container's bytes in the fake's app row
   (a new unexported field; it must not change any JSON the fake serves). Same slug already on the
   card: identical hash → 200 `{"state":"stored","bytes":N,"unchanged":true}` with nothing changed;
   different and no `overwrite=1` → today's 409; different with `overwrite=1` → today's replace.
   (Today the fake refuses even an identical re-send without `overwrite=1`; the firmware never did.)

## Behaviour and edge cases

The host test `tools/host_app_upload_test.py` drives the REAL `orb_app_upload_begin/data/end/cancel`,
`app_hdr_validate` and `rd_at` lifted verbatim from `orb_app_install.c` (dying by name if they move),
compiled with the host compiler with `-fsanitize=address,undefined`, linked with the real header
reader, against real files in a temp directory. Shim only: `orb_files_src` / `orb_files_path`
(pointing at the temp `apps/` dir, appending `.orbapp`), `orb_sd_ensure_mounted`,
`orb_sd_ensure_store_dirs`, `orb_sd_lock` / `orb_sd_unlock` (count them: every return must leave
the count balanced), `orb_sd_note_write`, `heap_caps_malloc` / `heap_caps_free` (count live
allocations: zero after every call), `ESP_LOG*`. Containers come from the repo's own tools (a
valid unsigned container and its `sign-app` twin with a TEST key from `tests/fixtures/keys/private`).
Cases, each a named check:

1. Empty card, upload A → ESP_OK; the file at `apps/<slug>.orbapp` is byte-identical to A.
2. A on card, upload A again → `ORB_APP_UPLOAD_KEPT`, file unchanged, scratch gone.
3. **The bench case:** unsigned A on card, upload signed A′ (same header, longer) with overwrite=1 →
   ESP_OK and the card file is A′'s bytes.
4. Unsigned A on card, upload A′ without overwrite → `ORB_APP_UPLOAD_E_DUP`, card still A, scratch gone.
5. Same size, one byte flipped inside a region the header CRCs do not cover (for example inside the
   trailer of a signed container, or the last byte) → treated as different: E_DUP without overwrite,
   replaced with it.
6. Existing file at `final` that fails `app_hdr_validate` (truncated) + new valid upload with
   overwrite=1 → replaced; without → E_DUP.
7. A new upload whose own header is invalid → the 422 path (ESP_ERR_INVALID_ARG), card unchanged.
8. A second `orb_app_upload_begin` while one is open → ESP_ERR_INVALID_STATE; `cancel` removes the scratch.
9. Lock and allocation balance after every case; ASan/UBSan clean.

`--root DIR` reads `orb_app_install.c` and the reader from DIR; `--mutations` applies at least these
and requires each to be caught: the byte comparison always answers "identical"; the size check
removed AND the compare reads only the first chunk; the kept case returns ESP_OK without the
comparison (the old behaviour); the overwrite branch skips `unlink(final)`.

## Acceptance criteria

1. `python3 tools/host_app_upload_test.py` → exit 0, every case named above passes.
2. `python3 tools/host_app_upload_test.py --mutations` → every mutant caught.
3. Against the pre-fix tree the bench case FAILS: `T=$(mktemp -d); git archive c2b6649e | tar -x -C "$T"; python3 tools/host_app_upload_test.py --root "$T"` → non-zero, and the failing check is case 3 (the bench case). (The old code has no `ORB_APP_UPLOAD_KEPT`; let the harness define it when the source does not, so the old tree compiles and fails on behaviour, not on a missing name.)
4. `python3 tools/host_orbapp_install_test.py` and `python3 tools/host_orbapp_wasm_test.py` → pass unchanged.
5. `cd tools/orb-manager && go test ./internal/orbfake/ -run 'Upload' -count=1 -v` → the new tests (identical re-send kept with no overwrite; differing same-version file refused without overwrite and replaced with it, and `sd/ls` shows the new size) pass.
6. The full gate: `bash docs/specs/i4-gate.sh` → `i4-gate: green`.

## Out of scope

- The theme upload door (`orb_theme_upload_end`) has the same shape; do not touch it (follow-up).
- No change to the install path, the signature check, or what Orb Manager sends.
- Do not modify `tools/host_orbapp_install_test.py`, `tools/host_orbapp_wasm_test.py`, `docs/specs/i4-gate.sh`.

## Notes

- The comparison runs on the httpd task under the card lock, like the rest of `upload_end`; a 1 MB
  app compares in about the time it took to write, which is acceptable for an upload door.
- `orb_sd` reads into a non-DMA buffer bounce through the card driver; that is why the buffer is
  small and in PSRAM, not internal.
