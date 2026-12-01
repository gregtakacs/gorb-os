# Workflows: closed builds read privately by one job, the apps job retired, CI starts sooner

## Goal

Slice v1916-shelf, step 6 of 6 (the last). Owner ruling 2026-11-30
(`docs/specs/vendored-shelf-design.md` §11): the release run reads the closed builds from the
private gregtakacs/orb-apps release with a read-only token held by ONE job (the pattern
`vendor.yml`'s `fetch` uses), the public `vendored-shelf` prerelease is retired, and the
release-seal `apps` job (and `tools/publish_shelf.py`) is retired. CI (`ci.yml`) holds no secret
and builds without the closed apps (`ORB_CLOSED=absent`, step 4). And CI's host-suite job
(`firmware`, "firmware build and host suites") stops waiting for the `shelf` job before its
6-minute firmware build: only its host-suite step reads the shelf, so the job starts at once and
waits for the shelf's artifact right before that step.

## Read first

- `docs/specs/vendored-shelf-design.md` §11.
- `.github/workflows/release.yml` — whole file. `.github/workflows/release-seal.yml` — header
  (1-42) and `apps` (≈304-339). `.github/workflows/vendor.yml` — whole file.
  `.github/workflows/ci.yml` — whole file.
- `tools/check_workflows.py` — whole file; `tools/host_check_workflows_test.py`.
- `tools/vendor_app.py` (as step 4 left it): `--fetch-pinned --dest-root DIR`, the token order
  (`ORB_APPS_READ` first), `ORB_CLOSED=absent`.
- `tools/publish_shelf.py`, `tools/host_publish_shelf_test.py`, `tools/host_publish_test.py`
  (it pins release.yml's `ORB_SITE` line).

## Files owned

- modify: `.github/workflows/release.yml`, `.github/workflows/release-seal.yml`,
  `.github/workflows/vendor.yml`, `.github/workflows/ci.yml`
- modify: `tools/check_workflows.py`, `tools/host_check_workflows_test.py`
- delete: `tools/publish_shelf.py`, `tools/host_publish_shelf_test.py`
- modify: `tools/host_publish_test.py` — drop its pin on release.yml's `ORB_SITE` line (the line
  goes); keep everything else it checks.
- modify: `tools/vendored_apps.py` — only docstring mentions of publish_shelf.
- create: `tools/ci_wait_artifact.py`, `tools/host_ci_wait_artifact_test.py`

## Contract

### release.yml

1. A new job **`closed`**, placed after `shelf`:
   ```yaml
   # The closed builds (vendored-shelf-design §11): read by pin from the private orb-apps
   # release. The one job of a release run that holds ORB_APPS_READ, in one step's env; it runs
   # nothing but the checkout, vendor_app.py and the upload. Its artifact lives one day.
   closed:
     needs: [preflight]
     if: needs.preflight.outputs.mode != 'dry'
     runs-on: ubuntu-24.04
     environment: orb-apps
     permissions:
       contents: read
   ```
   Steps: checkout (`persist-credentials: false`); "The read token is in the environment" (the
   `HAVE: ${{ secrets.ORB_APPS_READ != '' }}` check with the error naming the `orb-apps`
   environment and RELEASING.md "The orb-apps read token"); "The closed builds, by pin, from the
   private orb-apps release": `env: ORB_APPS_READ: ${{ secrets.ORB_APPS_READ }}`, `run: python3
   tools/vendor_app.py --fetch-pinned --dest-root "$RUNNER_TEMP/closed"`; upload-artifact
   `closed-unsigned`, path `${{ runner.temp }}/closed/tools/orb-manager` (so it unpacks into
   `tools/orb-manager/{apps,themes}`), `if-no-files-found: error`, `retention-days: 1`.
2. **`shelf`**: job-level `env: ORB_CLOSED: absent`; its "The vendored apps and themes, by pin"
   step is removed (the open shelf only; its gates then judge only the files present).
   Header comment and the job's comments say so.
3. **`sign-embeds`**: `needs: [preflight, firmware, shelf, closed]`; downloads `closed-unsigned`
   into the same path as `shelf-unsigned`, so it signs every `.orbapp` of both (the step that
   signs must not change otherwise); its `signed-embeds` upload gets `retention-days: 1` (it
   carries the signed closed builds). Nothing else in this job changes (check_workflows holds it).
4. **`build`**: `needs` gains `closed`; the `if:` gains
   `&& (needs.closed.result == 'success' || (needs.preflight.outputs.mode == 'dry' && needs.closed.result == 'skipped'))`;
   the `Test` step exports `ORB_CLOSED=absent` when `MODE` is `dry` (a by-hand dry run has no
   token and embeds no closed app). The `release-binaries` artifact keeps its 3 days (binaries
   are what publishes anyway). `web-release` and `dist-shelf` now carry no closed app (step 5's
   packers); add a step after "Shelf release file" that asserts it with
   `python3 packaging/orb-shelf.py --check` (already there) and, for the web tarball,
   `tar -tzf bin/web/*.tar.gz | grep -E '/apps/(<closed slugs>)\.orbapp$'` must find nothing,
   the slugs read from `apps/vendored.json` with one `python3 -c`.
5. **preflight**: the step "The pins name files the mirror carries" becomes "The pins are well
   formed": `python3 tools/vendored_apps.py --check-pins` (no `gh release view vendored-shelf`).
   The `ref` step's loop no longer stops at the first tag: it skips HEAD's own tags and every tag
   whose release is not published (`gh release view "$t" --json isDraft -q .isDraft` is not
   `false`: a draft, or no release at all), printing
   `::notice::$t was never published: skipped as the reference`, and takes the first published
   one; then the shelf/no-shelf branches as today. (So v1.9.16's run measures against v1.8.3,
   past the unpublished v1.9.15 and v1.9.14.)
6. **`apps-dry-run`** job: removed. The workflow-level `env: ORB_SITE` (and its comment) goes:
   nothing reads it any more. The header comment's job list: `closed` added, the `apps [site]`
   mention removed, `shelf` described as the open shelf.

### release-seal.yml

7. The `apps` job is removed, and its line in the header comment. Nothing else changes.

### vendor.yml

8. The `mirror` job is removed (no public prerelease). `fetch` keeps every check it makes
   (input, token, the commit, the download, the site took the version, every vendored check
   through `vendor_app.py --fetch ... --mirror "$out"`), and its last step writes the pin rows
   and `commits.txt` into `$GITHUB_STEP_SUMMARY` (what `mirror`'s "The pin row" step wrote, minus
   the "mirrored onto vendored-shelf" words): the summary tells the owner to run, on a branch,
   `python3 tools/vendor_app.py --fetch <tag> --commit <commit>` (which now reads the private
   release with their own gh login) and merge the branch into main. The `vendor-files` artifact
   upload is removed (nothing downloads it; the closed files must not sit on a run page). The
   `concurrency` group can stay. Header comment rewritten to match.

### ci.yml

9. Workflow-level `env: ORB_CLOSED: absent` with a comment: CI holds no secret, so it builds and
   tests without the closed apps; the release run, which reads them, runs the hub suite with them
   (release.yml `build`), and a local `make check` runs everything. The `shelf` job's vendored
   fetch step is removed; the header comment drops the public mirror.
10. The `shelf` job's reference walk (the step "The fresh bake against the reference release's
    shelf") skips unpublished tags exactly as release.yml's `ref` step does (item 5).
11. **The `firmware` job no longer `needs: [shelf]`.** Before its `download-artifact` of
    `embeds`, a new step "Wait for the shelf's embeds" runs
    `python3 tools/ci_wait_artifact.py --name embeds --job-prefix shelf --timeout 2400` with
    `env: GH_TOKEN: ${{ github.token }}`; the job's `permissions` become
    `contents: read` + `actions: read`. The comment above the job states the proof: the
    `Build`, toolchain and bundle steps read nothing the shelf makes; only `Host suites` reads
    `tools/orb-manager/apps` and `themes` (the suites that do: host_news_wasm_test,
    host_code_boot_test, host_app_fixture_test, host_orbapp_install_test, host_page_test,
    host_clock3_test, host_orbelems_test, host_news_test), so the job waits for the artifact
    right before that step and not before its 6-minute build (CI run 2026-11-30: shelf 6m40s,
    firmware pre-suite steps 6m28s).

### tools/ci_wait_artifact.py (stdlib only; it runs in the IDF container's python3)

12. `ci_wait_artifact.py --name NAME --job-prefix PREFIX [--timeout SECONDS] [--interval SECONDS]`
    (defaults 2400 and 10). Reads `GITHUB_API_URL` (default `https://api.github.com`),
    `GITHUB_REPOSITORY`, `GITHUB_RUN_ID`, and the token from `GH_TOKEN`. Each round:
    `GET {api}/repos/{repo}/actions/runs/{run}/artifacts?name={NAME}` → when `total_count >= 1`,
    print `{NAME} is ready (after {s} s)` and exit 0; else
    `GET {api}/repos/{repo}/actions/runs/{run}/jobs?per_page=100` → a job whose `name` starts with
    PREFIX and whose `status` is `completed` with a `conclusion` other than `success` → print
    `::error::the {job name} job ended {conclusion}: there is no {NAME} to test` and exit 1; a
    PREFIX job completed `success` with no artifact yet → keep polling (the upload is its last
    step; allow up to 60 s more, then exit 1 with `::error::the {job} job succeeded but no {NAME}
    artifact appeared`). Timeout → `::error::{NAME} did not appear within {timeout} s` exit 1.
    HTTP errors are retried each round (printed once per distinct status), never fatal before the
    timeout. Missing env → exit 2 with a usage line. The token is never printed.
13. `tools/host_ci_wait_artifact_test.py`: a fake API (`http.server` on 127.0.0.1, set as
    `GITHUB_API_URL`) covering: artifact present at once → 0; appears on the third poll → 0; the
    shelf job failed → 1 with the words; cancelled → 1; succeeded but artifact never appears → 1
    after the grace; timeout → 1; a 500 then success → 0; missing `GITHUB_RUN_ID` → 2; the token
    string never in output. Use `--interval 0.05` and short timeouts so it runs in seconds.

### tools/check_workflows.py

14. New rules (each one refused finding, one line, like the existing ones):
    - `ORB_APPS_READ` may be named only in `vendor.yml` job `fetch` and `release.yml` job
      `closed`; anywhere else (another job, a workflow-level or job-level `env`) is a finding.
      In those two jobs it may appear only in a step's `env` (and the `HAVE:` check of whether
      it is set, which is also a step env); a job-level env naming it is a finding.
    - Those two jobs must have the environment `vendor` (fetch) and `orb-apps` (closed)
      respectively; `closed` must have `permissions: {contents: read}` exactly, no `container`,
      no `services`, and its steps may be only actions/checkout (with
      `persist-credentials: false`), actions/upload-artifact, and `run:` steps whose commands are
      shell builtins, file tools, or `python3 tools/vendor_app.py` (reuse `shell_commands` and
      `command_refusal` with a closed-job tool set; no pip/apt/npm/curl/wget).
    - `ci.yml` names no secret at all: any `secrets.` in it is a finding
      (`ci.yml holds no secret: it runs on every push and builds without the closed apps`).
    - `ORB_SITE_TOKEN` named anywhere is a finding (the site publish is retired, §11).
    - An upload-artifact step in the `closed` job, and the `signed-embeds` upload in
      `sign-embeds`, must set `retention-days: 1`.
    Docstring updated to list them.
15. `tools/host_check_workflows_test.py`: for each new rule, a minimal workflow text that breaks
    it is refused with the expected line, and the repaired text passes; the real workflows pass.

### Retired

16. Delete `tools/publish_shelf.py` and `tools/host_publish_shelf_test.py`; no file in the tree
    (outside `docs/`) may still name `publish_shelf` (grep).

## Acceptance criteria

1. `python3 tools/check_workflows.py` → clean, exit 0.
2. `python3 tools/host_check_workflows_test.py && python3 tools/host_ci_wait_artifact_test.py && python3 tools/host_publish_test.py` → all pass.
3. `grep -rn 'vendored-shelf\|publish_shelf\|ORB_SITE_TOKEN\|apps-dry-run' .github tools Makefile | grep -v '^tools/host_check_workflows_test.py'` → no output except deliberate refusal words in check_workflows.py (list each remaining hit in your report and why).
4. `python3 -c "import yaml,glob; [yaml.safe_load(open(f)) for f in glob.glob('.github/workflows/*.yml')]"` → no error (when PyYAML is installed; else say so).
5. `ORB_VENDOR_MIRROR=/home/greg/scratch/claude/v1916/closed-mirror make check-sandbox 2>&1 | tail -3` → green apart from its named skips.

## Out of scope

- RELEASING.md (the lead writes it), environments and secrets on GitHub (the owner sets them),
  the site.
- Any job not named above; any pinned action version.

## Notes

- While you work, run only this step's own tests; run the verify command once at the end of the round, and again only after a fix. The full gate takes about 25 minutes: never poll it with sleeps, and never run it more than the verify needs.
- Values reach scripts through `env`, never as `${{ }}` inside `run:` (check_workflows refuses it).
- The `closed-unsigned` and `signed-embeds` artifacts are the only places a closed build sits on
  a run page; keep both at one day and say why in a comment.
- No em dash in anything you write.
- If you need a tool or library the image lacks, stop and ask under QUESTIONS; never vendor or
  download it at runtime as a workaround.
