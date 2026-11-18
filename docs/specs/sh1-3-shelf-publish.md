# SH1 step 3: a release publishes its raised shelf apps to the site, with one developer token

## Goal

Slice SH1, gorb-os half, step 3 of 3. Ruling 45: the shelf apps become ordinary apps on the
site, owned by the owner's developer account and published through the CI door like any app.
Ruling 57 (slice TD1, being built on the site in parallel) gives a **developer token** that
publishes every app the account owns, so this repo, which holds all the shelf apps, needs one
secret. On every release tag push, after the draft release is made, a new `apps` job posts
each shelf app **whose version went up since the previous release** to the site's CI door with
`apps/sdk/orbsdk.py publish`, and reports the site's answer per app. No secret → the job says so
with a notice and passes.

## Read first

- `apps/sdk/orbsdk.py` 706-860 — `site_url`, `site_post`, `cmd_publish`: the client this step
  drives. Its output contract: on success one line `publish: <slug> <version> -> <label>` with
  label `pending`, `live`, `skipped` or `already published`, exit 0; on refusal
  `publish: <the site's sentence>` (or `publish: HTTP <n>`), exit 1; token missing → exit 2.
  The token is read only from `ORB_SITE_TOKEN` in the environment. Do not change orbsdk.py.
- `tools/check_app_versions.py` — `parse_version` and `RELEASE_RE` (reuse them by import, via
  `importlib` as that file loads `make_factory_apps`), and its idea of a reference release.
- `tools/orbapp.py` 1356-1416 — `parse_header(raw)` gives `slug` and `version` of a container.
- `apps/sdk/template/.github/workflows/build.yml` 30-50 — the template's publish step (token in
  the step's `env`, `vars.ORB_SITE` default): the same idiom.
- `.github/workflows/release.yml` — the `windows` job's `HAS_AZURE` (a job-level env computed from
  a secret so a step's `if:` can see it; a step's own `env` is not visible to its own `if:`), and
  the `publish` job (the draft).
- `tools/host_publish_test.py` — the stand-in site (`start_stub`, `script`, `child_env`) to reuse
  in the new suite's own copy; host-suite style.
- `RELEASING.md` (the secrets section) and `apps/README.md` 215-240 ("Folding an app into gorb-os",
  step 5 and the paragraph after it).

## Files owned

- create: `tools/publish_shelf.py` — the publisher.
- create: `tools/host_publish_shelf_test.py` — its host suite.
- modify: `.github/workflows/release.yml` — the `apps` job.
- modify: `RELEASING.md`
- modify: `apps/README.md`

## Contract

### `tools/publish_shelf.py` (executable, `#!/usr/bin/env python3`, stdlib only)

```
publish_shelf.py --site HOST --tag TAG [--root DIR] [--dry-run]
```

- `--root` defaults to the repo root (the parent of `tools/`). All repo content is read **from
  the tag's tree** with `git -C ROOT show TAG:<path>` (bytes exact), never from the working tree.
- `--site`: must match `^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?(:[0-9]{1,5})?$` (a host or
  host:port; no scheme, no path). Otherwise exit 2: `publish_shelf: --site wants a host such as orb.takacsfamily.com, not <repr>`.
- `--tag`: must resolve with `git rev-parse --verify --quiet TAG^{commit}`; otherwise exit 2
  `publish_shelf: <tag> is not a commit in <root>`.
- **Shelf apps**: every `apps/<slug>/app.json` in the tag's tree (`git ls-tree --name-only TAG apps/`)
  whose JSON has `"shelf": true`, sorted by slug. The container is
  `tools/orb-manager/apps/<slug>.orbapp` at the tag; the version is `apps/<slug>/version.txt` at
  the tag, stripped.
- **The previous release**: among `git tag --merged TAG` the names matching
  `^v(\d+)\.(\d+)\.(\d+)(?:-(\d+))?$`, excluding `TAG` itself and every tag whose commit is TAG's
  commit, the greatest by `(X, Y, Z, N)` with N = 0 for a plain tag. (Unlike
  check_app_versions' reference, a `-N` rebuild tag counts: it is a release that published apps.)
  None → `no earlier release`, and every shelf app counts as new.
- **Per app** (all apps are judged before any request is sent):
  - version unparseable by `parse_version` → `failed: version.txt says <v>, which is not vX.Y.Z`;
  - app absent at the previous release, or its version there is lower → it **went up**;
  - same version → `not published: <v> unchanged since <prev>`;
  - lower than at the previous release → `failed: <v> is lower than <prev v> at <prev>`;
  - a raised app whose container is missing, unreadable by `orbapp.parse_header`, or whose header
    `slug`/`version` differ from the directory / version.txt → `failed: the shelf container says <slug> <version>, apps/<slug>/version.txt says <v>: run make apps`
    (or `failed: no tools/orb-manager/apps/<slug>.orbapp at <tag>` / `failed: <slug>.orbapp: <reason>`).
- **No token**: `ORB_SITE_TOKEN` unset or empty and not `--dry-run` → no request; each raised app
  reports `not sent: ORB_SITE_TOKEN is not set`; prints
  `::notice::ORB_SITE_TOKEN is not set, so no shelf app was published to <site> (RELEASING.md)`;
  exit 0 unless some app `failed`.
- **`--dry-run`**: no request, no token needed; raised apps report `would publish to <site>`.
- **Publishing**: for each raised, checked app in slug order, write its container bytes to
  `<tmpdir>/<slug>.orbapp` and run
  `[sys.executable, ROOT/apps/sdk/orbsdk.py (from the working tree), "publish", "--site", HOST, <file>]`
  with the inherited environment (the token only ever travels in `ORB_SITE_TOKEN`, never in argv),
  `timeout=300`, capturing output. The outcome is the last line starting `publish: `:
  rc 0 and `-> pending` → `pending review`; `-> live` → `live`; `-> skipped` → `skipped by the site`;
  `-> already published` → `already published`; rc 0 with anything else, or rc ≠ 0 →
  `refused: <the line after "publish: ">` (or `refused: no answer` when there is no such line, or
  `refused: timed out` on timeout). Every app is attempted even after one is refused. The temp
  dir is removed at the end.
- **Never print the token.** Before printing anything captured from a child, replace every
  occurrence of the token value with `***` (orbsdk never prints it; this is a second line).
- **Report**: first line `shelf apps for <tag> on <site>, against <prev or "no earlier release">`;
  then one line per shelf app, `<slug> <version>: <outcome>`; then
  `shelf apps: <p> published, <u> unchanged, <f> failed` (published = live + pending review +
  skipped by the site + already published). When `GITHUB_STEP_SUMMARY` is set, **append** a
  markdown section: `### Shelf apps on <site>`, a line naming the tag and the previous release,
  and a table `| App | Version | Outcome |` with one row per shelf app (`|` in a site sentence
  escaped as `\|`).
- **Exit**: 1 when any app is `failed` or `refused`, else 0. Usage errors exit 2.

### The `apps` job in `release.yml`

Added after `publish`, exactly this shape (comments in the file's voice above it: ruling 45 and
57, only raised apps, why the token lives only in one step, why the job runs only on a pushed tag):

```yaml
  apps:
    if: github.event_name == 'push' && github.ref_type == 'tag'
    needs: [build, publish]
    runs-on: ubuntu-latest
    permissions:
      contents: read
    env:
      HAS_SITE_TOKEN: ${{ secrets.ORB_SITE_TOKEN != '' }}
      ORB_SITE: ${{ vars.ORB_SITE || 'orb.takacsfamily.com' }}
    defaults:
      run:
        working-directory: .
    steps:
      - uses: actions/checkout@v7
        with:
          fetch-depth: 0          # the previous release is found among the tags
          persist-credentials: false
      - name: No site token
        if: env.HAS_SITE_TOKEN != 'true'
        run: python3 tools/publish_shelf.py --site "$ORB_SITE" --tag "$GITHUB_REF_NAME" --dry-run && echo "::notice::ORB_SITE_TOKEN is not set, so no shelf app was published to $ORB_SITE (RELEASING.md)"
      - name: Publish the shelf apps
        if: env.HAS_SITE_TOKEN == 'true'
        env:
          ORB_SITE_TOKEN: ${{ secrets.ORB_SITE_TOKEN }}
        run: python3 tools/publish_shelf.py --site "$ORB_SITE" --tag "$GITHUB_REF_NAME"
```

`secrets.ORB_SITE_TOKEN` appears in release.yml exactly in those two places. `orb-studio.net`
does not appear in release.yml. No other job changes.

### `RELEASING.md`

A section `## Publishing the shelf apps to the site` after the signing secrets: what the `apps`
job does (only apps whose `apps/<slug>/version.txt` went up since the previous release tag, each
through `orbsdk.py publish`, its outcome per app in the run's summary; a refused app fails the
job but not the release, which is already drafted); **the secret `ORB_SITE_TOKEN`**: a developer
token (ruling 57) minted on the site's `/dev` page by the account that owns the shelf apps,
shown once, stored as a repository secret (Settings → Secrets and variables → Actions → New
repository secret); **the variable `ORB_SITE`**: the site's host, default
`orb.takacsfamily.com`, set to `orb-studio.net` when that site goes live (Variables tab); with
no secret the job prints what it would have published and a notice, and passes; a shelf app
that is new to the site is claimed once on `/dev` first, because a developer token cannot create
a slug; the token never reaches a fork or a pull request (the job runs only on a tag pushed to
this repository, and only its one step sees the token); revoke it on `/dev` and delete the
secret to stop. `python3 tools/publish_shelf.py --site HOST --tag TAG --dry-run` previews it.

### `apps/README.md`

Step 5 of "Folding an app into gorb-os" becomes: **Claim its slug on the site before it ships.**
The shelf apps are ordinary apps owned by the owner's developer account (orb-studio.net
rulings 45 and 57): claim the new slug on the site's `/dev` with that account (a first upload),
and from then on every release whose `apps/<slug>/version.txt` went up publishes it through the
CI door (RELEASING.md, "Publishing the shelf apps to the site"). The paragraph after the list
says the arrangement is no longer transitional in that sense: a shelf app is an ordinary app that
the hub also carries built in; its versions are reviewed by the site's rules like any app's.

### `tools/host_publish_shelf_test.py`

Stdlib only; no network beyond a stub site on `127.0.0.1:0` (copy the stub from
host_publish_test.py; `--site 127.0.0.1:<port>` is http there, which orbsdk allows for
localhost). Builds a throw-away git repo per case (`git init`, local `user.name`/`user.email`,
commits, `git tag`), containing `apps/<slug>/app.json` (`{"slug": ..., "shelf": true|false}`),
`apps/<slug>/version.txt`, and `tools/orb-manager/apps/<slug>.orbapp` **copied from this repo's
real shelf containers** (`clock.orbapp`, `weather.orbapp`, `flights.orbapp`), with version.txt
set to each real container's header version where the case needs them to agree. Runs
`tools/publish_shelf.py --root <tmp repo>` in a subprocess (it uses this repo's
`apps/sdk/orbsdk.py`). Cases, each asserting exit code, printed lines and stub hits:

1. Release 1 tagged `v1.0.0` with clock at `v1.0.0`, weather at its real version; release 2
   tagged `v1.0.1` with clock at its real version, weather unchanged: exactly one POST (clock's
   container bytes, `Authorization: Bearer <token>`, path `/api/dev/release`); clock `live`
   (stub answers `{"status":"live","version":...}`), weather `not published: ... unchanged since v1.0.0`; exit 0.
2. Two raised apps, the stub refuses the first with 403 `{"error":"this token cannot publish clock"}`
   and accepts the second as pending: both POSTed, `refused: this token cannot publish clock`,
   `pending review`, exit 1.
3. No token: zero hits, `not sent: ORB_SITE_TOKEN is not set`, the `::notice::` line, exit 0.
4. `--dry-run` with no token: zero hits, `would publish to 127.0.0.1:<port>`, exit 0.
5. Reference choice: tags `v1.0.0`, then `v1.0.0-2` (clock raised there), then `v1.0.1` (no
   change): against `v1.0.0-2`, clock unchanged, zero hits. Another tag on the same commit as
   the released tag is not the reference.
6. No earlier tag: every shelf app posted.
7. A version lower than at the previous release: `failed: ... is lower than ...`, not posted, exit 1.
8. version.txt raised but the container's header still says the old version: `failed: the shelf container says ...`, not posted, exit 1.
9. A `"shelf": false` app is not reported and not posted.
10. The stub answers `{"status":"duplicate"}`: `already published`, exit 0.
11. `--site https://x`, `--site x/y`, `--tag nosuch`: exit 2, zero hits.
12. `GITHUB_STEP_SUMMARY` pointed at a file holding `before\n`: afterwards it starts with
    `before\n`, holds the `### Shelf apps on` heading and one table row per shelf app.
13. Across every case, the token string never appears in stdout, stderr or the summary file.

## Acceptance criteria

1. `python3 tools/host_publish_shelf_test.py` → exit 0.
2. `python3 tools/publish_shelf.py --site orb.takacsfamily.com --tag v1.8.3-2 --dry-run` in this
   checkout → exit 0; first line names `against v1.8.3`; `would publish` for clock v1.8.2,
   flights v1.8.2, pomodoro v1.8.3, weather v1.8.2; `unchanged` for color_picker and radar.
3. `/opt/esp/tools/python_env/idf5.4_py3.13_env/bin/python3 docs/specs/sh1-3-workflow-check.py`
   and `... docs/specs/sh1-2-workflow-check.py` → exit 0 (the lead's checks; do not edit them).
4. `make check-sandbox` green, `sh docs/specs/s3-gotest.sh` green.

## Out of scope

- `apps/sdk/orbsdk.py`, `tools/check_app_versions.py`, `tools/host_publish_test.py`: unchanged.
- Any other job of release.yml, release-check.yml, notarize.yml.
- Creating any secret or variable; network calls to a real site.

## Notes

- Decisions already made: the job runs after the draft exists (`needs: publish`), so a failed
  release never publishes apps and a refused app never blocks the release; publishing at tag
  push, not at GitHub publish, because a tag push is the owner's act and the site keeps its own
  review (a re-pushed tag re-sends the same bytes, which the site answers `duplicate`).
- `ORB_SITE` default is `orb.takacsfamily.com` until go-live. Never write `orb-studio.net` into
  release.yml at all, comments included (the check greps the whole file); say "the public site".
- The check counts `secrets.ORB_SITE_TOKEN` in the whole file, comments included: comments may
  name `ORB_SITE_TOKEN` but must not spell `secrets.ORB_SITE_TOKEN`.
