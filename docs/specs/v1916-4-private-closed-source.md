# Closed builds come from the private orb-apps release, or not at all

## Goal

Slice v1916-shelf, step 4 of 6. Owner ruling 2026-11-30 (`docs/specs/vendored-shelf-design.md`
§11, option (a)): there is no public copy of a closed app anywhere. The public `vendored-shelf`
prerelease that `tools/vendor_app.py` reads by default is retired; the closed builds are read
straight from the private gregtakacs/orb-apps release, by pin, with a read-only token. A build
that has no token (CI, a fork) builds without the closed apps, on purpose and in words:
`ORB_CLOSED=absent`. Without that switch a missing closed build is still a failure, so a local
`make check` and the release never lose them silently.

## Read first

- `docs/specs/vendored-shelf-design.md` §11.
- `tools/vendor_app.py` — docstring (1-62), `Mirror` and `mirror_from` (83-135), `fetch` (296-327),
  `fetch_pinned` (329-388), `main` (390-490).
- `tools/vendored_apps.py` — `verify` (≈415), `verify_themes` (≈619), `check_pins` and its CLI
  (≈712-796), `mirror_app`/`mirror_theme`/`mirror_notices` (the mirror names).
- `tools/make_embeds.py` — docstring and `vendored()` (≈226).
- `.github/workflows/vendor.yml` lines 95-200 — how the private release is read today (the
  API, the HTTP status words, the asset names `<slug>.orbapp`, `<slug>-NOTICES.txt`,
  `<slug>-scope.orbtheme`). This step writes the same reads in Python.
- `tools/host_vendored_shelf_test.py`, `tools/host_make_embeds_test.py` — test style, and the
  mutants table (≈1050-1110) that pins key lines of these tools.
- `Makefile` `embeds:` (≈361-370) and `tools/orb-manager/vendored_test.go`.

## Files owned

- modify: `tools/vendor_app.py`, `tools/vendored_apps.py`, `tools/make_embeds.py`, `Makefile`
- modify: `tools/host_vendored_shelf_test.py`, `tools/host_make_embeds_test.py`
- create: `tools/host_vendor_private_test.py` — the private source against a local fake API.
- modify: `tools/orb-manager/vendored_test.go` and, only where a test reads a closed app out of
  the real embed, `tools/orb-manager/extract_test.go`, `tools/orb-manager/editor_gate_test.go`,
  `tools/orb-manager/editor_hosted_test.go`, `tools/orb-manager/editororigin_test.go`,
  `tools/orb-manager/theme_test.go`, `tools/orb-manager/installflow_test.go`,
  `tools/orb-manager/seed_test.go`, `tools/orb-manager/ui_test.go`,
  `tools/orb-manager/device_contract_test.go`, `tools/orb-manager/maps_test.go`,
  `tools/orb-manager/glass_busy_test.go`, `tools/orb-manager/pairing_test.go`,
  `tools/orb-manager/sa1_import_test.go`, `tools/orb-manager/seedverify_test.go`
- modify: `tools/rebake_shelf.py`, `tools/make_factory_apps.py` — only if their checks need the
  absent rule beyond what `vendored_apps.verify`/`verify_themes` give them.
- create: `docs/specs/v1916-absent-gate.sh` — the absent-mode gate below (executable).

## Contract

1. **The private source.** A class `OrbApps` in `vendor_app.py` with the same `get(name)` /
   `__str__` interface as `Mirror`, so `fetch` and `fetch_pinned` use it unchanged. `get(name)`
   takes a mirror name and maps it to the orb-apps release and asset:
   `<slug>-<ver>.orbapp` → release `<slug>-<ver>`, asset `<slug>.orbapp`;
   `<slug>-<ver>-scope.orbtheme` → asset `<slug>-scope.orbtheme`;
   `<slug>-<ver>-NOTICES.txt` → asset `<slug>-NOTICES.txt` (slug `[a-z][a-z0-9_]*`, ver
   `v\d+\.\d+\.\d+`; any other name is a VendorError). It answers `None` when the release exists
   and lacks the asset.
   - API base: env `ORB_APPS_API`, default `https://api.github.com`. Accepted values: exactly
     `https://api.github.com`, or `http://127.0.0.1:<port>` / `http://localhost:<port>` (the
     tests). Anything else: VendorError `ORB_APPS_API must be https://api.github.com (or a
     loopback test server); the read token is sent there`.
   - Requests: `GET {api}/repos/gregtakacs/orb-apps/releases/tags/{release}` (once per release
     per process, cached), then `GET {asset.url}` with `Accept: application/octet-stream`.
     Headers: `Authorization: Bearer <token>` added with `add_unredirected_header` (it must never
     reach the host a 302 sends the download to), `X-GitHub-Api-Version: 2022-11-28`,
     `User-Agent: gorb-os-vendor-app`. Timeout and `FETCH_MAX` as the `Mirror` has them.
   - HTTP words (VendorError text, no token in any of them):
     401 `the orb-apps read token was refused (HTTP 401): it has expired or was revoked (RELEASING.md, "The orb-apps read token")`;
     403 `the orb-apps read token may not read gregtakacs/orb-apps (HTTP 403: missing Contents: read, or the API rate limit)`;
     404 on the release `gregtakacs/orb-apps has no release {release}, or the token was not given that repository (HTTP 404)`;
     other `GitHub answered HTTP {code} for orb-apps release {release}`.
   - The token: env `ORB_APPS_READ`, else env `GH_TOKEN`, else the output of `gh auth token`
     (only when `gh` is on PATH; 15 s timeout; stdout stripped; stderr discarded). None: a
     VendorError `the closed builds are read from the private gregtakacs/orb-apps release and no
     token reads it: set ORB_APPS_READ, or log in with gh (gh auth login), or point
     ORB_VENDOR_MIRROR at a directory holding them, or set ORB_CLOSED=absent to build without
     them`. The token is never printed, logged, written to a file or put in an exception.
2. **The default.** `mirror_from(arg)`: `--mirror`, else `ORB_VENDOR_MIRROR`, else `OrbApps()`.
   `DEFAULT_MIRROR` and every mention of the public `vendored-shelf` prerelease in this tool's
   docstring and messages go (an explicit `--mirror https://...` or a directory still works; that
   is how `make_embeds.release_file` reads gorb-os's own public releases). The words
   `vendored-shelf lacks` become `the closed-app source lacks`.
3. **`ORB_CLOSED`.** Unset or empty: today's rules. `absent`: `fetch_pinned` reads nothing and
   writes nothing, contacts no host, and answers the one line
   `closed apps: not fetched (ORB_CLOSED=absent; this build carries only the open apps)`; and
   `vendored_apps.verify` / `verify_themes` judge a pinned file that is **not present** in the
   embed path as fine (a present one is judged in full, as today). Any other value: VendorError
   `ORB_CLOSED must be empty or absent, not {value}` from both modules (and `make_embeds` exits 2
   with it). `--fetch <tag>` (pinning a new release) ignores `ORB_CLOSED`.
4. **`vendored_apps.py --check-pins`** loses `--assets` (the mirror listing is retired); it keeps
   judging both manifests with no bytes. Update its usage text and tests.
5. **`make_embeds.py`** docstring: the vendored line names the private source, the token order,
   `ORB_VENDOR_MIRROR` and `ORB_CLOSED=absent`; `Nothing here needs a token` becomes true only of
   the other kinds. The `Makefile` `embeds:` comment says the same in one sentence.
6. **Go tests under absent.** A helper in `vendored_test.go`:
   `func closedEmbedded(t *testing.T, slug string) bool` — true when `apps/<slug>.orbapp` is in
   `shippedLib`; when it is not and `ORB_CLOSED=absent`, it calls
   `t.Skipf("%s is not embedded: ORB_CLOSED=absent (a build without the closed apps)", slug)`;
   when it is not and the switch is unset, `t.Fatalf` naming `make embeds`. Every test that reads
   a closed app out of the real embed goes through it. Tests that use fixtures are untouched.
7. **`docs/specs/v1916-absent-gate.sh`** (bash, `set -u`): moves every closed embed file
   (`tools/orb-manager/apps/<slug>.orbapp` for each row of `apps/vendored.json`, and each
   `themes/vendored.json` row's `file`) into a temp dir, restores them on EXIT (trap), then runs
   with `ORB_CLOSED=absent`: `make check-apps`, `make -C tools/orb-manager check BUILD_DIR=/nonexistent`
   and `python3 tools/host_vendored_shelf_test.py`; then, with `ORB_CLOSED` unset, asserts
   `make check-apps` FAILS (a missing closed build is a refusal without the switch). Exits 0 only
   when all of that holds; prints one line per part.

## Behaviour and edge cases (tests in host_vendor_private_test.py)

A fake API on `http://127.0.0.1:<free port>` (`http.server` in a thread) serving
`/repos/gregtakacs/orb-apps/releases/tags/<tag>` JSON with assets whose `url` points back at the
fake, and asset bytes behind a 302 to a second path that records the request headers:
- fetch-pinned through `OrbApps` with a fixture pin set (temp `--root`) writes the files and they
  hold their pins; the redirected download request carried NO `Authorization` header; the API
  request carried `Bearer <token>`.
- 401, 403, 404 answers → each refusal text above, exit 1, nothing written.
- a sha256 that is not the pin's → refused, nothing written.
- no token anywhere (env cleared, `PATH` without `gh`) → the no-token refusal.
- `ORB_APPS_API=https://example.com` → the refusal, and no request is made.
- `ORB_CLOSED=absent` → the one line, exit 0, no request reached the fake.
- `ORB_CLOSED=yes` → the refusal.
- the token never appears in stdout, stderr or any written file (assert on a unique token string).

## Acceptance criteria

1. `python3 tools/host_vendor_private_test.py` → all pass.
2. `python3 tools/host_vendored_shelf_test.py && python3 tools/host_make_embeds_test.py` → pass.
3. `ORB_VENDOR_MIRROR=/home/greg/scratch/claude/v1916/closed-mirror make embeds 2>&1 | tail -5` → fills every embed.
4. `bash docs/specs/v1916-absent-gate.sh` → exits 0.
5. `ORB_VENDOR_MIRROR=/home/greg/scratch/claude/v1916/closed-mirror make check-sandbox 2>&1 | tail -3` → green apart from its named skips.

## Out of scope

- The workflows (step 6), vendor.yml, RELEASING.md, the shelf zip and check_app_versions (step 5).
- Deleting the public prerelease (the owner does that by hand).

## Notes

- While you work, run only this step's own tests; run the verify command once at the end of the round, and again only after a fix. The full gate takes about 25 minutes: never poll it with sleeps, and never run it more than the verify needs.
- `/home/greg/scratch/claude/v1916/closed-mirror` holds the current closed builds under their
  mirror names (read-only in your sandbox). It is how every verify here gets them; never copy
  those files into a tracked path.
- No em dash in anything you write.
- If you need a tool or library the image lacks, stop and ask under QUESTIONS; never vendor or
  download it at runtime as a workaround.
