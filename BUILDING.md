# Building gorb-os

This repo builds four things, and each one feeds the next:

```
 main/  ──idf.py build──▶  firmware image ─┐
                                           │  make embeds (gitignored embed paths
 apps/<slug>/ ──orbsdk──▶  <slug>.orbapp ──┤  under tools/orb-manager/, never committed)
 vendored.json pins ──mirror──▶ .orbapp ───┤
 apps/clock/editor/ (inside clock.orbapp) ─┘
                                           ▼
                tools/orb-manager ──go build──▶  orb-manager (one executable:
                                                 firmware, apps and default theme inside)
```

The repository holds sources and pins, never what is built from them
([docs/specs/release-flow-design.md](docs/specs/release-flow-design.md) §4): the firmware
bundle, the shelf apps and the shelf themes the hub compiles in are **build outputs**, made
by the release's own jobs in CI and, on your machine, by `make embeds`. Building the hub
needs Go and one `make embeds` first; you need the other toolchains only for the part you
change. `tools/check_no_binaries.py` (in `make check-closed`, the pre-push hook and CI)
refuses a built file in a tracked path.

## What to install

| To work on | You need |
|---|---|
| the hub (`tools/orb-manager`) | Go 1.27.2 or newer (`go.mod`) |
| apps (`apps/`) | Python 3.10+, clang and lld with the wasm32 target (clang 21 is what the shelf is baked with) |
| the firmware (`main/`) | ESP-IDF v5.5.6, target `esp32s3` |
| the host test suites (`tools/host_*_test.py`) | Python 3, gcc, Pillow and NumPy |
| the theme editor tests | Node 20+, plus Python with Pillow and NumPy |

On Debian or Ubuntu:

```sh
sudo apt install build-essential python3 python3-pil python3-numpy clang lld
# Go: https://go.dev/dl/   Node: https://nodejs.org/   (or your package manager)
# ESP-IDF v5.5.6: https://docs.espressif.com/projects/esp-idf/en/v5.5.6/esp32s3/get-started/
```

On macOS, Homebrew's `llvm` and `lld` provide a wasm-capable clang (set
`ORB_CLANG=$(brew --prefix llvm)/bin/clang`). On Windows, use WSL.

## The one command

```sh
make embeds                               # once, and after a change to what the hub embeds
make check
```

`make embeds` fills the hub's gitignored embed paths, each from the first source that has it,
and needs no token:

- the firmware bundle (`tools/orb-manager/internal/firmware/bundle/orb-firmware.zip`): from
  `EMBED_FROM=DIR`'s `firmware/`, else a current `idf.py build` in `build/` (`make -C
  tools/orb-manager firmware`), else the bundle already there, else the reference release's
  `orb-firmware-<tag>.zip`, held to that release's signed `sha256sums.txt` (no release before
  v1.9.14 carries one, so until then take it from a build or `EMBED_FROM`);
- the in-tree shelf apps: `make apps`;
- the vendored apps and their default themes: `tools/vendor_app.py --fetch-pinned`, each file
  downloaded from the public `vendored-shelf` prerelease and held to its pin's sha256
  (`ORB_VENDOR_MIRROR=<https base or local dir>` points it elsewhere);
- the in-tree shelf themes: kept when their design names the app's release, else
  `make rebake-shelf` in the pinned baker where Docker is, else the reference release's
  `orb-shelf-<tag>.zip` (said out loud: those are the released bakes).

This runs every check that needs no board: the host suites, the app/SDK checks, the
hub's Go suite (with vet and a type-check of every release platform), and the editor's
node suites. Two host suites read a configured firmware tree, so run `idf.py build` once
first. CI runs the same targets on every pull request. Each piece runs on its own
too: `make check-host`, `check-apps`, `check-hub`, `check-editor`.

**In a delegate worker's sandbox, run `make check-sandbox`** (the image is
`.delegate/Dockerfile`, built on the host with `delegate build --repo .` and chosen for every
task on this repo by delegate 0.8.6+: clang 21, Go, ESP-IDF v5.5.6, tzdata). It builds the
firmware first, then runs everything `check` runs except the suites named in the
Makefile's `SANDBOX_SKIP`, each printed as SKIP with its reason (an older glibc, a WSL2
sanitizer flake). Nothing is weakened: `make check` stays the full gate, run on the host
before a slice lands and by CI. A worker never edits a test to get its gate green.

`check-web`, `check-runner` and `check-migrations` are deliberately not in `check`: they
open editors (the release file's, a scratch one, each app's schema fixtures) in headless
Chromium, so they need a browser and a few minutes. `check-migrations` is
`orbsdk.py check-migrations` over every app in `apps/`, which needs Node 18+; apps/README.md
§ Theme designs, schemas and migrations says what it checks.

## The hub

```sh
make hub                                  # tools/orb-manager/bin/orb-manager
make -C tools/orb-manager run             # build and open the app window
make -C tools/orb-manager run ARGS=--no-window   # serve on 127.0.0.1:3779, no window
make web                                  # tools/orb-manager/bin/web/orb-web-<version>.tar.gz
make runtimes                             # tools/orb-manager/bin/runtimes/orb-runtimes-<version>.zip
make check-web                            # that file's editors, in headless Chromium
```

`web/` is embedded at compile time, so after a UI edit you rebuild and reload
(`make -C tools/orb-manager reload` hard-reloads the open window). The hub's own
README, [tools/orb-manager/README.md](tools/orb-manager/README.md), covers its
architecture, flags and endpoints.

## Apps

```sh
make apps                                 # build the shelf into tools/orb-manager/apps/ (gitignored)
python3 apps/sdk/orbsdk.py build apps/flights    # compile one app, no packing
python3 apps/sdk/orbsdk.py install apps/flights --orb 192.168.1.50
make check-migrations                     # every app's schema fixtures, opened in its packed editor
```

An app's bytes are tied to its stamp. If a change alters an app's container, bump
`apps/<slug>/version.txt`. `make apps` refuses to overwrite a container whose bytes
changed under the same version, and `make_factory_apps.py --check` holds each built container
to a second build of the same sources in a temporary directory (reproducible or refused).
[apps/README.md](apps/README.md) is the app developer's
guide, and it also covers writing apps outside this repo.

The clock's theme editor ships inside `clock.orbapp`. After editing anything in
`apps/clock/editor/`:

1. Regenerate the extracted component (the snippet in
   [apps/clock/editor/_selftest/README.md](apps/clock/editor/_selftest/README.md)).
2. Run `make check-editor`.
3. Bump `apps/clock/version.txt`, then run `make apps`.

## Firmware

```sh
. ~/esp/esp-idf/export.sh                 # once per shell
idf.py build                              # build/gorb-os.bin and friends
idf.py -p /dev/ttyACM0 flash monitor      # flash over the board's USB-C and watch the log
```

The image's version is `version.txt` plus the commit, stamped at configure time by
`tools/orb_version.sh`. After bumping `version.txt`, run `idf.py reconfigure` before
building, or the image keeps the old stamp.
[docs/firmware-versioning.md](docs/firmware-versioning.md) has the details.

Ways to get a build onto a board:

- `idf.py flash` writes the bootloader, partition table, otadata and app. The theme
  slot stays empty: the hub sends the default theme when it sets the orb up.
- The hub's **Flash firmware → A file from this computer** takes a bundle zip or a
  whole-flash `.bin`.
- `tools/serflash.sh` writes the app slot only, after checking the board's MAC against
  this clone's `.orb-target`. It is the bench tool, and a changed `partitions.csv` still
  needs one full `idf.py flash`.
- In WSL there is no serial port until you attach it with usbipd-win.
  [docs/wsl-usb-reattach.md](docs/wsl-usb-reattach.md) gives the commands.

To make a hub you build carry your firmware, re-pack its bundle from your build (`make
embeds` does the same when it finds a current `build/`). The bundle is a build output: it is
never committed, and a release embeds the firmware its own CI job built.

```sh
make -C tools/orb-manager firmware        # build/ -> internal/firmware/bundle/orb-firmware.zip
```

The hub suite refuses a bundle that disagrees with a `build/` directory beside it, so a
stale bundle cannot slip past `make check` on a machine that has built the firmware.

A published release ships the same artifact as the asset `orb-firmware-<version>.zip`.
`orbpack` adds the `flash.json` plan member when both paths under `-images` and
`-storage` are given — the pair is what makes a plan honest, so one flag without the
other is a refusal, not a warning — and the reader-side contract for the file lives in
[docs/firmware-release-file.md](docs/firmware-release-file.md).

### Signing on the bench

Tests sign with the fixture keys, and a bench build can too. Point the trusted list at
the fixture dir and sign an image the same way CI does — never committing the result of
the first line, and never putting a test key under `keys/`:

```sh
python3 tools/make_trusted_keys.py --keys-dir tests/fixtures/keys/trusted \
  --out main/sign/orb_trusted_keys.c          # generated list: do not commit this
python3 tools/orbsign.py sign-image \
  --key tests/fixtures/keys/private/TEST-ONLY-release-a.pem \
  build/gorb-os.bin /tmp/bench-signed.bin
python3 tools/orbsign.py verify-image /tmp/bench-signed.bin \
  --keys-dir tests/fixtures/keys/trusted      # ok release <id>
git checkout -- main/sign/orb_trusted_keys.c  # back to the real pinned list
```

Bench signing of whole bundles and shelf apps works the same way with `sign-bundle` and
`sign-app`; `verify-bundle` refuses an unsigned file (exit 3) and a key that is not in
the directory it is given (`untrusted`), which is the tool telling the truth about a
toy key. Production keys, their secrets and their rotation: RELEASING.md, "Signing (K1)".

## Development builds: `make dev`

For fast iteration on DOCKER-BOY or a laptop, `make dev` builds into the gitignored
`dist/dev/`, and every name carries `-dev-<git describe>` so a file found on an orb is
recognisable as a dev build ([docs/specs/release-flow-design.md](docs/specs/release-flow-design.md) §11):

```sh
make dev                                  # idf.py build + pack (when ESP-IDF is exported), every shelf app
make dev APP=clock                        # that one app, no firmware
make dev SIGN_KEY=/path/outside/the/repo/release.pem   # the same, signed by tools/orbsign.py
```

`dist/dev/firmware/orb-firmware-<version>-dev-<describe>.zip` goes onto a board through a
released Orb Manager's **Flash firmware → A file from this computer** (or over the LAN, when
signed); `dist/dev/apps/<slug>-dev-<describe>.orbapp` through **Library → import** and Install.
Signed with the release key (ruled 2026-11-29), a dev build installs on any orb without
developer mode; unsigned, an app needs developer mode and a Wi-Fi firmware update is refused.
`make dev` refuses, before building anything, a `SIGN_KEY` path inside the repository and a
key whose id is not one of `keys/release/*.pem`'s (`KEYS_DIR=` points that check at another
set, as the test suite does with `tests/fixtures/keys/trusted`). The key is read only by
`openssl pkey -pubout` (for its id) and `tools/orbsign.py`, and never printed or copied.
`make embeds EMBED_FROM=dist/dev` builds an Orb Manager around the dev outputs instead, when
it is Orb Manager itself you are testing.

## The default theme

The theme every new orb receives is `tools/orb-manager/themes/skeleton.orbtheme`, baked
by the editor's own export path, with the preset's sounds (the classic tick, Westminster
quarters and the hour bell). The whole bake is one command: `make rebake` re-bakes every
shelf default whose app's version has moved past the release its design names (it needs a
headless Chrome or Chromium and a few minutes, so it is not part of `make check`; `make
check-apps` only `--check`s the shelf). It finds the browser on Linux, macOS, native Windows
and WSL — the Windows Chrome under WSL when it is there, otherwise any Chrome/Chromium on the
default search path — and `ORB_CHROME` points it at one that is not. To change the default by
hand instead, bake with
`apps/clock/editor/_selftest/bank3-drive.html?dial=skeleton&name=Skeleton&appv=<clock version>`
in Chrome, save the result as `skeleton.orbtheme`, then install it with
`python3 tools/make_default_theme.py <file>`. `--check` re-verifies the copy in the embed path
(after `make embeds`), and refuses one that carries no sound; `make check-apps` runs it. The
file is a build output like the rest of the shelf: never committed.

## Automated builds on GitHub

Two workflows live in `.github/workflows/`:

| Workflow | Runs on | Does |
|---|---|---|
| `ci.yml` | every pull request and push to `main` | the four jobs below; a red one blocks the merge |
| `release.yml` | a pushed tag `v*`, or by hand | builds, signs and packages the hub for Windows, macOS and Linux, plus the app SDK and the web release file, as a **draft** release |

`ci.yml`'s jobs:

- **apps and SDK**: `make check-apps` with clang 21, then the SDK tarball is unpacked
  and used to build a fresh app from the template outside the tree
- **orb-manager**: `make check-hub`
- **theme editor**: `make check-editor`
- **firmware build and host suites**: `idf.py build` in the `espressif/idf:v5.5.6`
  container, then `make check-host` in the same tree. The suites need what a configured
  firmware tree has: `build/config/sdkconfig.h` and ESP-IDF's NVS generator. The image is
  kept as a run artifact.

## Cutting a release

A release is the hub executable for three platforms, with the current firmware, the shelf
apps and the default theme built in, plus `orb-sdk-<version>.tar.gz` for app developers,
`orb-firmware-<version>.zip` for flashing a board over USB, and
`orb-runtimes-<version>.zip` (every editor runtime the hub serves, the migration runner and
the editor API contract) for a site hosting the editors. `orb-web-<version>.tar.gz` is built
by the same run and kept as its `web-release` artifact, not attached: see
[RELEASING.md](RELEASING.md).

1. **Firmware.** If `main/` changed since the last release, bump `version.txt`, run
   `idf.py reconfigure && idf.py build`, and check it on a board. Commit the sources only:
   the release's own job builds the firmware it ships, and `tools/check_app_versions.py`
   refuses changed firmware sources under an unraised `version.txt`.
2. **Apps.** If an app changed, bump its `version.txt` and commit the sources; `make apps`
   builds it locally to check, and the release builds the one it ships.
3. **Notes.** Write `docs/releases/<tag>.md`: what the release brings users
   (docs/releases/README.md says what goes in), and preview the whole release's notes with
   `tools/release_notes.sh <tag>`. The release workflow refuses a tag without it.
4. **Check.** Run `make check`, and make sure CI is green on `main`.
5. **Tag.** `git tag v1.2.6 && git push origin v1.2.6`. The tag must equal `version.txt`.
   A hub-only rebuild of the same OS takes a suffix (`v1.2.6-2`).
6. **Publish.** When the run finishes, open the draft under Releases, choose Edit, and press
   **Publish release** at the bottom of the edit page.

[RELEASING.md](RELEASING.md) covers signing (Apple Developer ID and notarization, Azure
Artifact Signing), the secrets each needs, and the unsigned fallback. `make dist` builds
the same archives locally, unsigned.
