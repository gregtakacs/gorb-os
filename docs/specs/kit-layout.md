# The bench kit's layout

The owner's hardware bench flashes a cable kit, pushes images over Wi-Fi, installs shelf apps
and runs Orb Manager against test orbs, all with TEST signing keys. One command builds the
whole thing:

    bash tools/bench/make_kit.sh OUT_DIR

`OUT_DIR` must not exist yet; the command fills it with exactly the layout below and then
checks every artifact it wrote (signing verdicts, header names in the images, every stamp
against its file name, and the untouched checkout it cloned). Nothing in the checkout is
modified: the build runs in a throwaway clone of HEAD under `$TMPDIR`, and the trusted-key
list is generated from `tests/fixtures/keys/` with `tools/make_trusted_keys.py --keys-dir`,
never from `keys/`. The command runs in the worker image (`delegate-worker:gorb3`, ESP-IDF
v5.5.6) and refuses to start when the IDF it finds is not the one `dependencies.lock` pins —
the last two hand-built kits were built on 5.4 and their stamps say so.

| Path | What |
|---|---|
| `firmware-cable/` | the files `idf.py flash` writes (bootloader/bootloader.bin, partition_table/partition-table.bin, ota_data_initial.bin, gorb-os.bin, flash_args, flasher_args.json) for **v1.8.4**, trusting TEST release-a+b and app-a+b |
| `firmware-cable-a-only/` | the same v1.8.4, trusting only TEST release-a / app-a |
| `wifi/older-v1.8.4-release-a.{bin,zip}` | v1.8.4 (a+b trust), signed release-a |
| `wifi/v1.8.5-release-a.{bin,zip}` | v1.8.5 (a+b trust), signed release-a |
| `wifi/v1.8.6-release-b.{bin,zip}` | v1.8.6 (a+b trust), signed only by release-b |
| `wifi/v1.8.6-untrusted-release.{bin,zip}` | v1.8.6, signed by TEST-ONLY-untrusted-release |
| `wifi/v1.8.6-unsigned.{bin,zip}` | v1.8.6, unsigned |
| `apps/clock-v1.8.2-unsigned.orbapp` | the shelf clock as shipped in `tools/orb-manager/apps/`, unsigned |
| `apps/clock-v1.8.3-app-a.orbapp` | the same clock code re-versioned v1.8.3, signed TEST app-a |
| `apps/clock-v1.8.1-app-a.orbapp` | the same clock code re-versioned v1.8.1, signed TEST app-a |
| `apps/clock-v1.8.0-app-a.orbapp` | the clock as of the `v1.8.0` tag, signed TEST app-a |
| `orb-manager/orb-manager-{linux-amd64,darwin-arm64,darwin-amd64,windows-amd64}/orb-manager[.exe]` | Orb Manager, version `bench-<short sha>`, with the embedded firmware bundle = the v1.8.5 release-a zip, and the embedded shelf apps signed TEST release-a |
| `elf/firmware-cable.{elf,map}`, `elf/firmware-cable-a-only.{elf,map}` | the ELF and linker map each cable image was linked from (pass 1's also decodes `wifi/older-v1.8.4-release-a`): `xtensa-esp32s3-elf-addr2line -pfiaC -e elf/firmware-cable.elf <pcs>` turns a bench backtrace into the exact source lines (F26: the 9b kit had no ELF, and a local rebuild decoded to an impossible chain) |
| `elf/v1.8.5.elf`, `elf/v1.8.6.elf` | the ELF of passes 2 and 3: every `wifi/` image and Orb Manager's embedded bundle. The kit's checks hold each image's `app_elf_sha256` (the `ELF file SHA256` an orb prints at boot) to the sha256 of a file here |
| `orb-manager-library/{apps,themes}/` | the library to run that Orb Manager with (`-library <kit>/orb-manager-library`): the same TEST app-a signed shelf apps it embeds, and the shelf's themes (Skeleton among them). A library copied from a checkout holds the unsigned shelf, which a TEST-key orb with developer mode off refuses (bench integration-9b F29) |
| `orb-manager/sha256sums.txt`, `sha256sums.txt` | checksums of the Orb Manager binaries, and of every file in the kit |
| `BUILD.txt` | the source commit, the IDF version (`idf.py --version`), the date, every image's version stamp, and every ELF's sha256 |

## How a row is made

Every row is the existing tool for that job, not a new one:

| Row | Tool |
|---|---|
| a firmware build at a named version | edit `version.txt` in the clone, `idf.py reconfigure && idf.py build` (the stamp is `vX.Y.Z+<sha>`, composed by `tools/orb_version.sh` at configure time) |
| the trusted-key list a build carries | `tools/make_trusted_keys.py --keys-dir tests/fixtures/keys/trusted` (a+b) / `--keys-dir tests/fixtures/keys/a-only` (a only) |
| a `.zip` | `tools/orb-manager/packaging/orb-firmware.sh <version> <dir> <build dir>` — the release's own firmware file, checked on the way out |
| a signed `.zip` / `.bin` | `tools/orbsign.py sign-bundle` / `sign-app`, signing at `tests/fixtures/keys/private/`, keys from `tests/fixtures/keys/` |
| a `.bin` beside a `.zip` | the app member of that zip, extracted at 0x20000 — the same bytes the bundle flashes, so `.bin` and `.zip` never disagree |
| a re-versioned clock | copy `apps/clock`, write its `version.txt`, `apps/sdk/orbsdk.py pack` — the same build and writer an outside app uses |
| the clock at `v1.8.0` | `git archive v1.8.0 apps/clock`, packed the same way |
| Orb Manager | the Makefile's `release` target with `VERSION=bench-<short sha>`, after the clone's `internal/firmware/bundle/orb-firmware.zip` and `apps/*.orbapp` are replaced with the signed bench embeds |

## The four firmware builds behind the rows

One clone, one `build/` directory, four passes. The version and the key list are the only
things that move between them, and each pass is a commit in the clone, because `orbpack`
refuses a `-dirty` stamp and a commit is what makes these honest bench images rather than a
tree nobody can check out. `BUILD.txt` names both the source commit and each image's own
stamp.

| Pass | `version.txt` | `--keys-dir` | Rows it feeds |
|---|---|---|---|
| 1 | v1.8.4 | `tests/fixtures/keys/trusted` | `firmware-cable/`, `wifi/older-v1.8.4-release-a.*` |
| 2 | v1.8.5 | `tests/fixtures/keys/trusted` | `wifi/v1.8.5-release-a.*`, the embedded bundle |
| 3 | v1.8.6 | `tests/fixtures/keys/trusted` | the three v1.8.6 rows |
| 4 | v1.8.4 | `tests/fixtures/keys/a-only` | `firmware-cable-a-only/` |
