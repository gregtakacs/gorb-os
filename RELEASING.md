# Releasing Orb Manager

This page covers the release workflow and its signing setup. The build steps that come
before a tag (firmware bundle, shelf apps, `make check`) are in
[BUILDING.md § Cutting a release](BUILDING.md#cutting-a-release).

A release is the hub for three platforms as a single executable, with the current
firmware, the shelf apps and the default theme built in:

| File | For | Signed with |
|---|---|---|
| `orb-manager-<tag>-windows-amd64.zip` | Windows 10/11, x64 | Azure Artifact Signing |
| `orb-manager-<tag>-macos.dmg` | macOS 12+, Apple silicon and Intel (universal) | Developer ID, notarized and stapled |
| `orb-manager-<tag>-linux-amd64.tar.gz` | Linux x86-64 | none (the sha256sums cover it) |
| `orb-sdk-<os version>.tar.gz` | app developers ([apps/README.md](apps/README.md)); it carries the editor runtime and the migration runner, so `orbsdk.py check-migrations` works outside this repo | none |
| `orb-firmware-<os version>.zip` | flashing a board over USB; the images and their flash plan ([docs/firmware-release-file.md](docs/firmware-release-file.md)) | none |
| `orb-runtimes-<tag>.zip` | a site that hosts the editors: every runtime id, the migration runner and the editor API contract, with the `orb-runtimes.json` manifest the Orb Studio site's release pull reads (SH1) | none (the sha256sums cover it) |

`.github/workflows/release.yml` builds and signs all three on GitHub Actions. It does
the signing only when the secrets below exist. Without them it still ships: the
Windows exes go out unsigned and the Mac app is ad-hoc signed, and the release notes
tell users how to get past the warning.

## Cutting a release

1. Commit everything. The firmware bundle must be at the OS version (`make firmware`),
   and the shelf apps must be re-baked (`tools/make_factory_apps.py`). These are the
   usual flows. Commit the source before `idf.py build`: the image stamps the tree it was
   built from, and `make firmware`, the hub tests and the release all refuse a `-dirty`
   stamp. The release also refuses a bundle whose version is not `version.txt`, and (spec
   21) refuses a tag whose bundle stamp commit differs from the tag on any firmware source
   path — rehearse that with `make -C tools/orb-manager firmware-check`. The committed
   bundle is a dev convenience now: a release builds its firmware once in the workflow and
   embeds that build. It is the manual `make release` from a checkout, and anyone building
   a tag by hand later, that still reads this file — which is why the tag carries a current
   one. Write the release's notes in `docs/releases/<tag>.md` and preview them with
   `tools/release_notes.sh <tag>`: the workflow puts them at the top of the release and
   refuses a tag without them ([docs/releases/README.md](docs/releases/README.md)).
   `python3 tools/rebake_shelf.py --check` also walks every theme on the shelf through the
   device's own element reader (BF11: a clear label's empty panel is a panel, not a torn
   bundle), asserts the reader's mutant battery and the bench's pre-fix refusal counts, so
   it needs the C toolchain and not just the stamps. Shelf bakes are made with
   `make rebake-shelf`: the baker image of `tools/bake` (pinned base, pinned apt snapshot,
   pinned packages), because a bake is only portable if every machine bakes in the same
   environment — CI's bake-drift job holds the committed defaults to a forced re-bake in
   that image, byte-for-byte apart from the wall-clock stamps every re-bake moves.
2. Tag and push. The tag must equal `version.txt`. For a hub-only rebuild of the same
   OS, add a suffix, e.g. `v1.2.6-2`.
   ```sh
   git tag v1.2.6 && git push origin v1.2.6
   ```
3. **Approve the signing.** The run's Windows and macOS jobs wait for your approval before
   they can read the signing secrets (the `release` environment's required reviewer): open
   the run under Actions → release, press **Review deployments**, tick `release` and press
   **Approve and deploy**. Nothing can sign as you without that press. Then wait for the
   run. Notarization is usually the slowest step: Apple answers in minutes, but has taken
   more than 3 hours (v1.8.0). The run waits about 5 hours for Apple. It ends with a
   **draft** release that has the three downloads, `sha256sums.txt`,
   and notes: yours, then the firmware and app versions built in, then every commit since
   the previous tag, folded.
4. Read the draft over. To publish it, open the draft under Releases, choose Edit, and press
   **Publish release** at the bottom of the edit page. Nothing is public until you do.
   Publish it as it is: do not remove or add files on the edit page. `sha256sums.txt` names
   every file the run attached, the `release-check` workflow fails on a published release whose
   files and checksums disagree, and the Orb Studio site's release pull refuses such a release whole
   (v1.7.0 to v1.8.3 were published without the `orb-web-<tag>.tar.gz` their checksums list). A
   file that must change takes a new tag.

To rebuild a draft after more commits, move the tag and push it again
(`git tag -f v1.2.6 && git push -f origin v1.2.6`). The run replaces the old draft.
It refuses a release that is already published; a fix after publishing takes a new
tag, such as `v1.2.6-2` for a hub-only rebuild.

To build and sign without releasing, use Actions → release → Run workflow. The files
land on the run's page.

To try the packaging locally, run `make dist` in `tools/orb-manager`. It builds the
Linux and Windows archives on any host, plus the Mac .dmg when run on a Mac. Nothing
local is signed.

## One-time setup: Apple (macOS signing and notarization)

You need the Apple Developer Program ($99/year). Enroll as an individual or as an
organization at developer.apple.com/programs.

1. **Developer ID Application certificate.** On a Mac, open Xcode → Settings →
   Accounts → your team → Manage Certificates → + → *Developer ID Application*. Only
   the account holder can create it. Without Xcode: make a CSR in Keychain Access
   (Certificate Assistant → Request a Certificate from a CA), upload it at
   developer.apple.com → Certificates → +, then double-click the downloaded .cer.
2. **Export it.** In Keychain Access, open My Certificates, right-click
   *Developer ID Application: …*, choose Export, and save it as a .p12 with a strong
   password. Make sure the private key comes along: expand the row to check.
3. **Find the identity string:**
   ```sh
   security find-identity -v -p codesigning
   # "Developer ID Application: Your Name (TEAMID1234)"
   ```
4. **Notary API key.** In App Store Connect, go to Users and Access → Integrations →
   App Store Connect API → Team Keys and press +. Give it the role *Developer*.
   Download the `AuthKey_XXXX.p8`; Apple lets you download it only once. Note the
   **Key ID** and the **Issuer ID** shown above the table.

Secrets:

| Secret | Value |
|---|---|
| `MACOS_CERT_P12` | `base64 -i cert.p12` output |
| `MACOS_CERT_PASSWORD` | the .p12 export password |
| `MACOS_SIGN_IDENTITY` | the full identity string from step 3 |
| `APPLE_API_KEY_P8` | `base64 -i AuthKey_XXXX.p8` output |
| `APPLE_API_KEY_ID` | Key ID |
| `APPLE_API_ISSUER` | Issuer ID |

The workflow signs only if both `MACOS_CERT_P12` and `APPLE_API_KEY_P8` are set. It
signs the bundle (hardened runtime, secure timestamp), then the .dmg. It
submits the .dmg to Apple for notarization, waits about 5 hours for an answer (asking once a
minute), staples the ticket, and fails the run if Apple or Gatekeeper rejects the result.

If Apple has not answered by then, the run still succeeds, with a warning on its summary,
and the draft goes out **without the Mac download**. The run keeps the signed .dmg and its
submission id for 14 days (artifact `macos-signed`), and Apple goes on working on the
submission. To finish it, open Actions → notarize → **Run workflow** with that release
run's id (the number in its URL) and the tag, and approve it. It waits for Apple again,
staples the ticket, attaches the .dmg to the release and brings `sha256sums.txt` up to
date. Publish the draft only once the .dmg is on it. If it times out too, run it again later.

The Developer ID certificate lasts 5 years. When it expires, replace `MACOS_CERT_P12`.
Apps you already shipped keep working, because the signature carries a timestamp.

## One-time setup: Azure Artifact Signing (Windows)

Microsoft renamed this service; older docs call it *Trusted Signing*. It costs about
$10/month on the Basic tier. It is a cloud signing service, so there is no key file or
hardware token to look after. It is open to organizations and to individual developers
in supported countries (check the current eligibility page). Identity validation for
an individual means a government ID check and can take a few days.

1. **Azure subscription.** Use portal.azure.com. Pay-as-you-go is fine.
2. **Register the provider.** Go to Subscriptions → yours → Resource providers and
   register `Microsoft.CodeSigning`.
3. **Create an Artifact Signing account.** Search the portal for "Artifact Signing"
   (or "Trusted Signing") and choose Create. Pick a region; it determines the
   **endpoint**, e.g. East US is `https://eus.codesigning.azure.net/`. Note the
   **account name**.
4. **Identity validation.** In the account, go to Identity validation → New →
   *Public* (individual or organization) and follow the ID check. Wait for
   *Completed*.
5. **Certificate profile.** In the account, go to Certificate profiles → Create →
   *Public Trust* and pick the validated identity. Note the **profile name**.
6. **An identity for CI.** In Microsoft Entra ID, go to App registrations → New
   registration (e.g. `orb-manager-signing`). Note the **Application (client) ID** and
   **Directory (tenant) ID**. Then go to Certificates & secrets → New client secret and
   copy its **value**.
7. **Let it sign.** On the signing account, go to Access control (IAM) → Add role
   assignment. Choose *Artifact Signing Certificate Profile Signer* (in older portals:
   *Trusted Signing Certificate Profile Signer*) and assign it to the app registration
   from step 6.

Secrets:

| Secret | Value |
|---|---|
| `AZURE_TENANT_ID` | Directory (tenant) ID |
| `AZURE_CLIENT_ID` | Application (client) ID |
| `AZURE_CLIENT_SECRET` | the client secret value |
| `AZURE_SIGNING_ENDPOINT` | e.g. `https://eus.codesigning.azure.net/` |
| `AZURE_SIGNING_ACCOUNT` | account name |
| `AZURE_CERT_PROFILE` | certificate profile name |

The workflow signs only if `AZURE_CLIENT_SECRET` is set. It then checks the
signature on the runner and fails the run if it does not verify.

The client secret expires, after 24 months at most. Put a renewal date in your
calendar. When it lapses, the Windows job fails loudly; it does not ship unsigned.
SmartScreen reputation builds up over the first downloads. A brand-new identity can
still show "Windows protected your PC" for a short while, even when signed.

## Adding the secrets

The secrets live in the **`release` environment** (Settings → Environments → release), not
in the repository: only the two signing jobs use that environment, only `main` and `v*`
tags may deploy to it, and every run waits for the owner to approve it. `v*` tags
themselves can only be created, moved or deleted by a repository admin (the ruleset
"Release tags: owner only"). So a push, a pull request or a collaborator's tag cannot sign
a build.

Set `SIGNING_SECRETS_ENV=release` for the script below so it writes to the environment.

`tools/signing_secrets.sh` sets them from the repo root: `windows` asks for the six
Azure values at hidden prompts, `mac cert.p12 AuthKey_XXXX.p8` encodes the two files and
asks for the other four, and `check` lists which are set. GitHub never shows a secret
again, so with `SIGNING_SECRETS_DIR` set the script also files each value there (one
owner-only file per secret) and loads it from there next time. With the values on file,
every mode then probes them with the vendors (`tools/signing_probe.py`): one test signature
from the Azure account and profile, the .p12 opened with its password and matched to the
identity, and the notary key checked with Apple. A wrong account name shows as a FAIL line
in seconds; in a release it is a bare 403 from Azure half an hour in. Or, in GitHub, go to the repo →
Settings → Environments → release → Add environment secret. Or by hand with the
CLI (`base64 -i` is macOS's spelling; on Linux use `base64 -w0`):

```sh
base64 -i cert.p12 | gh secret set --env release MACOS_CERT_P12
gh secret set --env release MACOS_CERT_PASSWORD      # prompts for the value
gh secret set --env release MACOS_SIGN_IDENTITY --body 'Developer ID Application: Your Name (TEAMID1234)'
base64 -i AuthKey_XXXX.p8 | gh secret set --env release APPLE_API_KEY_P8
gh secret set --env release APPLE_API_KEY_ID --body XXXX
gh secret set --env release APPLE_API_ISSUER --body xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx
gh secret set --env release AZURE_TENANT_ID --body …   # and the other five the same way
```

Then run the workflow once by hand (Run workflow) and check that each job's signing
step ran, before you push a tag.

## Signing (K1)

A tag release signs what it ships (`docs/specs/k1-5-release-signing.md`): the firmware
bundle (its app image carries the SBv2 signature sector, and the sizes and digest the
bundle itself records for that image — in `flash.json` when it carries a plan, in
`flasher_args.json` wherever it states them — are rewritten to describe the signed
bytes; `sign-bundle` never adds or removes a member, so the planless built-in bundle
stays planless), every built-in shelf app, and `sha256sums.txt` — the last
as a detached `sha256sums.txt.sig`, RSA-3072 with PSS-SHA256 throughout.
`python3 tools/orbsign.py verify-bundle <zip> --keys-dir keys` (and `verify-app`,
`verify-sums`) checks one, and the release and pre-release workflows refuse to ship or
accept a release without them.

**Generating a keypair.** Two commands, anywhere the private key may live — never in this
repository, and the public half named for the year it was made:

```sh
openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:3072 -out release.pem
chmod 600 release.pem
openssl pkey -in release.pem -pubout -out keys/release/release-$(date +%Y).pem
python3 tools/orbsign.py key-id keys/release/release-$(date +%Y).pem  # the id the tool works by
```

The id is the sha256 hex of the DER public key — 64 lowercase hex characters, and the
*only* thing that identifies the key. File names and `key_id` labels are decoration.

**Storing the secret.** Base64 the PEM and set it as the `release`-environment secret
`ORB_RELEASE_SIGNING_KEY`, next to the Apple and Azure values (`gh secret set --env
release ORB_RELEASE_SIGNING_KEY` after `base64 -w0 release.pem | tr -d '\n' |
gh secret set --env release ORB_RELEASE_SIGNING_KEY`). Only the `sign` and `publish`
jobs read it, only on a pushed tag, behind the same environment protection as the other
signing secrets. On a by-hand run there is no secret and the release is unsigned on
purpose — the workflow says so in a notice.

**Committing the public half.** The private PEM goes to the secret and to offline storage;
only the public PEM is committed, as `keys/release/release-<yyyy>.pem`. Regenerate the
compiled-in list with `make trusted-keys` (it writes `main/sign/orb_trusted_keys.c` from
the three role directories); `python3 tools/make_trusted_keys.py --check` is the gate that
says the C file matches `keys/`, and `--release-check` refuses a release role with no key.
The `sign` job runs both before it signs anything.

**Rotation.** A release-key rotation is a sequence of commits, not a config change: add
the next public key to `keys/release/` (two keys there is the maximum a role holds) in one
release, switch the `ORB_RELEASE_SIGNING_KEY` secret to the new private half in a later
one, and delete the old public key only after no shipped artifact anybody still checks
was signed by it. Until then verifiers accept both, so past releases keep verifying.

**App key.** The `app` role key belongs to the site (orb-os-net): its public half is
committed under `keys/app/` and every hub checks network-delivered shelf apps against it
(docs/signing.md §3). The site holds the private half and signs what it publishes; this
repository's built-in shelf apps are different — the release `sign` job signs every
`tools/orb-manager/apps/*.orbapp` with the **release** key, the same key the bundle
carries, and the desktop installer ships those signed files verbatim. The release commit may carry
those signed files: the shelf checks accept a release-key trailer (and only that) and hold the
body under it to its source or its `vendored.json` row (docs/specs/vendored-shelf-design.md §5).

**Fleet key.** Fleet-signed images are the third key, and this one never goes near
GitHub: it signs in the field, on the bench or at the gate, against a site's trust file
(`tools/serve.py`-signed policy), so its private half belongs offline, on the machine or
token that runs `python3 tools/orbsign.py sign --image ... --key ...` there. Keep it off
any CI runner.

**Test keys.** The repository ships throwaway keys for tests under
`tests/fixtures/keys/` (every name `TEST-ONLY-*`); host tests and CI sign with them
against fixture key dirs only. Never commit one of them — or a bench key of your own —
under `keys/`: `--check` already refuses a private key there, refuses a release-role key
that is not RSA-3072 with e=65537, and refuses the same key twice. A test key that
enters `keys/` has stopped being a test key.

**What a tag release now runs.** The `firmware` job runs first (spec 21, one build per
release): the bundle stamp gate, the IDF build, `orb-firmware.sh`, `sign-bundle` with the
release key and `orb-firmware.sh --check` + `verify-bundle` on the release's own file, uploaded
as `dist-firmware`. Then `sign`: `--check` and `--release-check` on the pinned lists, the
firmware job's signed file taken unchanged as the built-in bundle (its digest held to the
artifact's; it is never signed twice), `sign-app` on every shelf app, and a verify of both,
uploaded as `signed-embeds`. Then `build`, which waits for both: it overlays the signed
embeds, embeds `dist-firmware`'s exact zip, refuses a bundle whose digest differs from that
artifact's, and compiles; a by-hand run skips `sign` and builds unsigned. Then `publish`:
`sign-sums`/`verify-sums` and `--require-sig` on both asset checks.
`release-check.yml` runs `verify-sums-when-present` and the stamp gate again on every
published release. Every refusal is an `::error::` naming the file and the key.


## Publishing the shelf apps to the site

A release also publishes the shelf. The `apps` job of the release workflow runs once the
draft release is made, on a pushed tag only: it posts each shelf app **whose
`apps/<slug>/version.txt` went up since the previous release tag** to the site's CI door
through `apps/sdk/orbsdk.py publish` — the same client an outside developer uses — and
reports the site's answer per app in the run's summary. A vendored shelf app (built
elsewhere, listed in `tools/orb-manager/apps/vendored.json`) counts the same way, with its
version read from its row in the tag's manifest and in the previous release's. Apps that did not move are already
on the site under that stamp and are named unchanged, not sent. A refused app fails the
job, not the release: the draft is out by the time the job runs, so fix the refusal and
push the tag again (the site answers a re-send `already published`).

**The secret `ORB_SITE_TOKEN`** is one developer token (orb-os-net ruling 57) for the
whole shelf: mint it on the site's `/dev` page with the account that owns the shelf apps —
it is shown once — and store it as a **repository secret** (Settings → Secrets and
variables → Actions → New repository secret; not a `release` environment secret: this job
publishes with the tag push and waits for no signing approval). The token publishes every
app its account owns, which is why one secret is enough. A shelf app that
is new to the site must be **claimed once on `/dev` first** (apps/README.md, step 5): a
developer token publishes apps, it cannot create a slug.

**The variable `ORB_SITE`** (same settings page, the Variables tab) names the Orb Studio
site's host. Without it the job publishes to the site's production host, `theorb.studio`
(`DEFAULT_SITE` in `apps/sdk/orbsdk.py`, the one place this repo names it); set it to the
beta's host, `test.theorb.studio`, to publish there instead.

With no secret, the job prints what it would have published and a notice, and passes: a
fork, and this repo before the first token, release exactly as before this job existed.
The token never reaches a fork or a pull request — the job runs only on a tag pushed to
this repository, and only its one publish step sees the token (GitHub gives secrets to
neither a fork's workflows nor a pull request from one). To stop publishing: revoke the
token on `/dev`, then delete the secret; the job reverts to its notice. To see what a tag
would publish before pushing it, from a clone with the tags fetched:
`python3 tools/publish_shelf.py --site HOST --tag TAG --dry-run`.

## What is in the box

- **The executable, and nothing else to run.** It has the web UI, the editor runtime
  (React, Babel, 36 fonts), the firmware bundle and the shelf compiled in, so it needs
  no network to flash or edit. The shelf is every app in `tools/orb-manager/apps` plus
  the default theme in `themes/`. On first run `seed.go` copies it into the user's
  library: `%AppData%\orb-manager` on Windows, `~/Library/Application Support/orb-manager`
  on macOS, `~/.config/orb-manager` on Linux. A ledger there (`.seeded.json`) makes the
  rules hold: a file the owner deleted is never put back; a later release replaces only
  a copy nobody changed (apps only at a higher version); a file the owner had or edited
  is never touched. Deleting the folder brings the shipped set back.
- **README.txt.** First-run notes per OS (`tools/orb-manager/packaging/<os>/README.txt`).
- **LICENSE.txt and THIRD_PARTY_NOTICES.txt.** The second covers everything the
  release redistributes: Go modules, React/ReactDOM/Babel, the fonts (all OFL-1.1),
  and the firmware components in the embedded image (ESP-IDF, esp_tinyusb/TinyUSB,
  esp_lcd_co5300, LVGL, wasm3). Regenerate it when a dependency changes, with `python3 packaging/notices.py >
  packaging/THIRD_PARTY_NOTICES.txt`.
- **Linux extras.** `install.sh` (per-user install with a menu entry), a `.desktop`
  file, and `60-orb.rules`, which grants the logged-in user USB serial access without
  needing the dialout group.
- **Not in the box: `orb-web-<tag>.tar.gz`.** The web release is no longer attached to a
  release: the release publishes `orb-runtimes-<tag>.zip` instead, and the file a site used to
  pull from the release is one of the two things that file now carries. `make web` still builds
  it (reproducibly: two runs on one tree give one sha256), `make check-web` still opens each of
  its editors in headless Chromium against a stub hub, and a release run keeps it on its run
  page as the `web-release` artifact — as `runtime/` laid out by `orb-manager export-runtime`
  (the bytes this build gives a dial), `runner/` with the migration runner, `apps/` with every
  shelf `.orbapp`, `contract/` with the hub's editor API fixtures a site replays, and
  `version.txt`. A site pinned to an orb-web build makes it from the commit its lock names, with
  `make web`.
- **`orb-runtimes-<tag>.zip`.** The editor runtimes as a release file of their own (SH1,
  orb-os-net design §12): `runtime/<id>/<file>` for every runtime id this hub serves,
  `runner/` with the migration runner, `contract/editor-api.json`, and the `orb-runtimes.json`
  manifest that names all of it — the archive the Orb Studio site's release pull reads with its own
  zip reader, and the one a site of your own can serve the editors from. `make runtimes` builds
  it from the hub binary you just built (the release job runs the same
  `packaging/orb-runtimes.py` directly); it is reproducible the way `make web` is, so two runs on
  one tree give one sha256 and the release's `sha256sums.txt` names the file and not the minute
  it was packed. `packaging/orb-runtimes.py --check <zip>` re-applies the site's rules to a file
  you have: the archive's shape (plain zip, no zip slip, no symlink, sizes and CRCs, every
  member inflated) and its manifest (every member listed, every listed file present, digests and
  sizes matching, the runner complete). The release job runs it on the way out; `--self-test`
  proves the refusals still bite.

## Tested releases

The owner downloads each published package on a real machine and runs it before
the release is announced.

| Release | Package | Tested | Notes |
|---|---|---|---|
| v1.2.7 | Windows zip | 2026-11-03 | Unsigned. Ran from the browser download; the only prompt was the firewall (private networks, allowed). SmartScreen did not warn on this machine, which is not a promise for others. |
| v1.2.7 | macOS dmg | 2026-11-03 | Not notarized. macOS showed "could not verify"; System Settings › Privacy & Security › Open Anyway let it run. The release notes' right-click → Open no longer works on macOS 15 and later; fixed for v1.2.7-2. |

Not done yet: auto-update, Windows ARM64 and Linux ARM64 builds, a Windows installer
(.msi), and Linux distro packages (.deb, Flatpak). The archive layout is the same on
every OS, so adding any of these later is a packaging change, not a hub change.
