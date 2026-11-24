# k1-5: the release signs — firmware images, the built-in bundle and shelf apps, sha256sums.txt

## Goal

Slice K1, step 5 of 6. A tag release signs, with the release key held in the `release`
environment's secret `ORB_RELEASE_SIGNING_KEY`: the app image inside the release's
`orb-firmware-<os>.zip`, the app image inside Orb Manager's built-in firmware bundle, every
shelf `.orbapp` compiled into Orb Manager, and the release's `sha256sums.txt`
(`sha256sums.txt.sig`). Each signed thing is verified against the committed `keys/release/`
before it leaves its job. A by-hand run builds the same files unsigned and says so. Nothing in
this step creates a key or a secret; the workflow names the secret and RELEASING.md tells the
owner how to make it.

## Read first

- `docs/signing.md` (binding), `docs/specs/k1-design.md` decision 9.
- `tools/orbsign.py`, `tools/make_trusted_keys.py`, `tools/host_sig_test.py --cli` (k1-1).
- `.github/workflows/release.yml` (whole), `.github/workflows/release-check.yml`,
  `.github/workflows/notarize.yml` (how it re-uploads; it must keep passing the assets check).
- `tools/release_assets_check.py` and `tools/host_release_assets_test.py` (SH1).
- `tools/orb-manager/packaging/orb-firmware.sh` (`--check`, the member layout),
  `tools/orb-manager/cmd/orbpack/main.go` (how the zip is written: member order, dates, method),
  `tools/orb-manager/internal/firmware/firmware.go` (`AppImage`: which member is the app image)
  and the `BuiltInBundle*` tests.
- `RELEASING.md`, `BUILDING.md`, `docs/firmware-release-file.md`, `tools/release_notes.sh`.
- `docs/specs/k1-5-workflow-check.py` — the lead's structural check of the workflow; read it
  first, it is the contract for the YAML.

## Files owned

- modify: `tools/orbsign.py` — `sign-bundle`, `verify-bundle`
- create: `tools/host_orbsign_bundle_test.py` — the bundle tests
- modify: `tools/release_assets_check.py`, `tools/host_release_assets_test.py` — the `.sig` asset
- modify: `.github/workflows/release.yml`, `.github/workflows/release-check.yml`
- modify: `tools/release_notes.sh` — one line naming the signing state
- modify: `RELEASING.md`, `BUILDING.md`, `docs/firmware-release-file.md`

## Contract

### `tools/orbsign.py`

    orbsign.py sign-bundle --key PRIV IN.zip OUT.zip
    orbsign.py verify-bundle --keys-dir DIR ZIP        (one-line verdict, exit as verify-image)

- `sign-bundle` signs the app image member (the one `firmware.AppImage` picks, found the same
  way from `flash.json`/`manifest.json`; refuse a zip where that is ambiguous or absent) with
  `sign-image`'s rules, replaces its bytes, and rewrites every `size` and `sha256` that names
  that member in `flash.json` (both plans) and `manifest.json` (if it records them). Every other
  member is copied byte for byte. The zip is written the way `orbpack` writes it: same member
  order, same compression method per member, the same fixed member date. A bundle whose app image
  is already signed is refused. The private key is read once and never written or printed.
- `verify-bundle` checks that member with `verify-image`'s rules and that `flash.json`'s sha256
  and size for it match the member.
- `orb-firmware.sh --check OUT.zip` passes on a signed bundle; the hub's `BuiltInBundle*` Go
  tests pass with a signed bundle in place of the committed one.

### `tools/release_assets_check.py`

`sha256sums.txt.sig` is the one file a release may carry that `sha256sums.txt` does not list
(in `--dist` and in `--release` mode). New flag `--require-sig`: the release must carry it (tag
releases pass it). Without the flag a missing `.sig` is fine; a stray file of any other unlisted
name is still refused exactly as before.

### `.github/workflows/release.yml` (held to `docs/specs/k1-5-workflow-check.py`)

- New job **`sign`**, first: `if: github.ref_type == 'tag'`, `environment: release`,
  `runs-on: ubuntu-24.04`. Steps: checkout; a venv with `cryptography==44.0.3`; fail with
  `::error::ORB_RELEASE_SIGNING_KEY is not set in the release environment` when the secret is
  empty; `make_trusted_keys.py --check` and `--release-check`; write the secret to
  `$RUNNER_TEMP/release-key.pem` under `umask 077` in the **same step** that uses it and remove it
  with a `trap` on exit (the secret is in that step's `env` only, never the job's); refuse when
  `orbsign.py key-id` of the key is not one of `keys/release/`'s ids; `sign-bundle` the committed
  `tools/orb-manager/internal/firmware/bundle/orb-firmware.zip` and `sign-app` every
  `tools/orb-manager/apps/*.orbapp`; `verify-bundle`/`verify-app` each against `keys/` (ok and
  role release, or the job fails); upload them as artifact `signed-embeds`.
- **`build`**: `needs: sign` and
  `if: ${{ !cancelled() && (needs.sign.result == 'success' || needs.sign.result == 'skipped') }}`.
  On a tag it downloads `signed-embeds` over the committed files before its tests and build (and
  verifies them again); otherwise it prints `::notice::by-hand run: the built-in firmware and
  shelf apps are unsigned`.
  *Since BF21 (bf-v191 firmware spec §21, one build per release):* the order is `firmware` →
  `sign` → `build`. `sign` needs `firmware` and takes its signed `dist-firmware` zip as the
  built-in bundle unchanged (digest-checked, no second `sign-bundle`); the key rules above now
  hold on its `sign-app` step. `build` needs `[firmware, sign]` and adds
  `needs.firmware.result == 'success'` to the condition above, and embeds `dist-firmware`'s zip
  behind `release_bundle_check.py --digest-check`. `k1-5-workflow-check.py` holds this order.
- **`firmware`**: gains `environment: release`. After `orb-firmware.sh` packs, on a tag: the same
  secret-in-one-step rule, `sign-bundle` the packed zip in place (to a temp file, then moved),
  `orb-firmware.sh --check`, `verify-bundle` against `keys/`. Not a tag: the `::notice::` that
  the firmware file is unsigned.
- **`publish`**: gains `environment: release`. After `Checksums`: sign `dist/sha256sums.txt`
  with `sign-sums --tag "$VERSION"` into `dist/sha256sums.txt.sig` (secret-in-one-step), then
  `verify-sums --keys-dir keys`. The `--dist` check and the draft's `--release` check pass
  `--require-sig`; the draft uploads `dist/*` (the `.sig` included).
- `release-check.yml`: after its assets check, when the release carries `sha256sums.txt.sig`,
  `verify-sums --keys-dir keys --tag <tag>` (from the tag's own checkout) must pass; a release
  without one passes with a notice (releases before K1).
- No `secrets.ORB_RELEASE_SIGNING_KEY` anywhere but those step `env`s and the
  `HAS_RELEASE_KEY`-style boolean, and the key file path is only ever under `$RUNNER_TEMP`.

### Docs

- `RELEASING.md`: a "Signing (K1)" section: the secret's name and environment; how the owner
  makes the key (`openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:3072 -out release.pem`,
  `openssl pkey -in release.pem -pubout -out keys/release/release-<yyyy>.pem`), stores the
  private PEM as the secret and offline, and commits only the public half; rotation (add the next
  public key in one release, switch the secret in a later one, delete the old public key after);
  the app key belongs to the site (orb-os-net) and its public half goes in `keys/app/`; the fleet
  key stays offline; test keys never go in `keys/`. The new checks a tag release runs.
- `BUILDING.md`: a bench build with test keys (`make_trusted_keys.py --keys-dir
  tests/fixtures/keys/trusted --out main/sign/orb_trusted_keys.c`, never committed; signing a
  bench image with `orbsign.py sign-image --key tests/fixtures/keys/private/TEST-ONLY-release-a.pem`).
- `docs/firmware-release-file.md`: a "Signatures" section: the app image carries an SBv2
  signature sector (`docs/signing.md` §2), the release's sums are signed (§4), and a reader that
  pushes over Wi-Fi should expect the orb to refuse an unsigned image; the cable is unaffected.
- `release_notes.sh`: the template's signing paragraph says the firmware, the built-in apps and
  `sha256sums.txt` are signed with the release key (its id from `keys/release/`).

## Acceptance criteria

1. `bash docs/specs/k1-5-verify.sh` → `k1-5-verify: ok` (the real build packed, signed with
   the test key, checked by the firmware's C checker, refused when unsigned or wrongly signed;
   the built-in bundle signed and the hub's bundle tests passing; the workflow check; the assets
   check's `.sig` cases).
2. `python3 tools/host_orbsign_bundle_test.py` → 0 failed (sign/verify round trip; a second
   signing refused; a zip with no app image, two candidates, a member path outside the zip;
   flash.json rewritten in both plans; untouched members byte-identical).
3. `python3 tools/host_release_assets_test.py` → 0 failed, with the `.sig` cases (allowed,
   required, a stray other file still refused).
4. `bash docs/specs/k1-gate.sh` → green.

## Out of scope

- Generating or committing any real key; any repository, environment or secret setting.
- The Go hub (k1-6), the firmware (done), the site.
- Do not edit `docs/specs/k1-5-workflow-check.py` or `docs/specs/k1-5-verify.sh`.
