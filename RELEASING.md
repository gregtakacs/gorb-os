# Releasing Orb Manager

This page covers the release workflows, their environments and secrets, and the signing.
CI builds, signs and ships every file (docs/specs/release-flow-design.md): the repository
commits no built binary — no firmware bundle, no shelf `.orbapp`, no baked `.orbtheme`, no
vendored file — only sources and the pins of the vendored apps
(`tools/orb-manager/apps/vendored.json`, `tools/orb-manager/themes/vendored.json`). Building
locally is in [BUILDING.md](BUILDING.md); local builds go to the gitignored `dist/` and are
never committed or shipped.

A release is the hub for three platforms as a single executable, with the release's own
firmware, the shelf apps and the shelf themes built in, plus the files a site and app
developers take:

| File | For | Signed with |
|---|---|---|
| `orb-manager-<tag>-windows-amd64.zip` | Windows 10/11, x64 | Azure Artifact Signing |
| `orb-manager-<tag>-macos.dmg` | macOS 12+, Apple silicon and Intel (universal) | Developer ID, notarized and stapled |
| `orb-manager-<tag>-linux-amd64.tar.gz` | Linux x86-64 | none (the signed sha256sums cover it) |
| `orb-sdk-<os version>.tar.gz` | app developers ([apps/README.md](apps/README.md)); it carries the editor runtime and the migration runner, so `orbsdk.py check-migrations` works outside this repo | none |
| `orb-firmware-<os version>.zip` | flashing a board over USB or Wi-Fi; the images and their flash plan ([docs/firmware-release-file.md](docs/firmware-release-file.md)) | the release key (`sign-bundle`) |
| `orb-runtimes-<tag>.zip` | a site that hosts the editors: every runtime id, the migration runner and the editor API contract, with the `orb-runtimes.json` manifest the Orb Studio site's release pull reads (SH1) | none (the signed sha256sums cover it) |
| `orb-shelf-<tag>.zip` | the public, signed record of the DEFAULT apps that shipped (Clock, News, Flights: each `.orbapp` release-signed) and their themes, each app's worn theme first, and `shelf.json`; the Orb Studio site seeds new orbs from it, and it is ruling 39's and the next release's bake-or-reuse reference. A closed app is built into Orb Manager and is in no release file (vendored-shelf-design §11) | the release key (each `.orbapp`) |
| `sha256sums.txt` + `sha256sums.txt.sig` | every file above, and the signature over the list, bound to the tag | the release key (`sign-sums --tag`) |

## The workflows

| Workflow | When | What |
|---|---|---|
| `release.yml` | a pushed tag `vX.Y.Z` / `vX.Y.Z-N` (mode `release`), `test-vX.Y.Z-N` (mode `test`), or Run workflow (mode `dry`) | preflight → firmware, shelf, closed → sign-embeds → build → windows, macos → draft → seal (release-seal.yml) |
| `release-seal.yml` | started by `release.yml`'s `draft` (its own run, so its `seal` job gets the `release-signing` key; a called workflow did not, v1.9.14); by hand after a late Mac | collect → seal → attach → **publish** (your click) |
| `notarize.yml` | by hand, when Apple answered after the release run stopped waiting | attaches the stapled dmg to the **draft** |
| `release-check.yml` | every published `v*` release (prereleases skipped), or by hand | the files against their sums and `.sig`; the firmware's signature and stamp |
| `vendor.yml` | by hand, from `main`, per orb-apps release | checks one closed-app release against every vendored rule and prints the pin rows; it uploads nothing |
| `ci.yml` | every push to `main` | the whole tree and the open shelf, made as the release makes it; no secrets, so no closed app (`ORB_CLOSED=absent`) |

What a tag release runs, job by job:

- **`preflight`** (seconds, no secrets): the mode; the tag against `version.txt` (`vX.Y.Z`, or
  `vX.Y.Z-N`, or for a test `test-vX.Y.Z-N`); the tagged commit on `origin/main` (releases come
  from main only); `docs/releases/<tag>.md` written; `tools/check_workflows.py`
  (every action pinned to a commit, the key only in the two signing jobs, those jobs running
  only the signer); the closed-path and no-binaries guards, and the embed paths empty in the
  checkout; `make_trusted_keys.py --check` and `--release-check`; the pins against the
  manifests (`vendored_apps.py --check-pins`: rows only; the bytes are the `closed` job's); ruling 39
  against the reference release (the newest PUBLISHED `vX.Y.Z` release whose tag is reachable from
  the commit: a draft or a deleted release, v1.9.14's and v1.9.15's case, is passed over; its
  `orb-shelf` zip when it has one), closed apps measured by their pins; and, on a `-N` tag, the
  published base release whose firmware it reuses.
- **`firmware`** (IDF container pinned by digest, no environment, no secret): the one IDF build
  and `orb-firmware.sh`, unsigned. The `firmware` job runs first among the build jobs and is the
  release's only firmware build (spec 21). On a `-N` tag with a published base release it
  builds nothing: it takes that release's signed `orb-firmware-<os>.zip`, checks its
  `sha256sums.txt.sig` against `keys/` and its digest, and passes it on (ruling 39: one version,
  one set of bytes; there is no rebuild fallback).
- **`shelf`** (no secret, `ORB_CLOSED=absent`): the OPEN shelf: the in-tree apps with clang 21, the
  in-tree themes baked in the pinned baker; an in-tree theme whose bake equals the reference release's stamps aside ships the
  released bytes (so hubs do not re-seed an untouched theme).
- **`closed`** (environment `orb-apps`: `ORB_APPS_READ`, no reviewer, `v*`/`test-v*` tags only;
  skipped on a by-hand dry run): the one job of a release that holds the orb-apps read token, in
  one step's env. `vendor_app.py --fetch-pinned` reads every closed build and its theme by pin from
  the private gregtakacs/orb-apps release (sha256 held to the pin, every vendored check) and hands
  them to `sign-embeds` as `closed-unsigned`, kept one day, as is `signed-embeds` (the only two
  places a closed build sits on a run page). `tools/check_workflows.py` refuses the token anywhere
  else.
- **`sign-embeds`** (environment `release-embeds`: the key, no reviewer, `v*`/`test-v*` tags only): only `tools/orbsign.py`,
  in the IDF container, no install. `sign-bundle` on the firmware (unless reused), `sign-app` on
  every `.orbapp`, open and closed, both verified against `keys/`.
- **`build`**: re-verifies the signed embeds, embeds them (the bundle's digest held to the
  release file's), runs the hub's suite, cross-compiles, packs Linux, the SDK, the runtimes and
  `orb-shelf-<tag>.zip` (the default apps only; the build holds it and the web file to carrying no
  closed file).
- **`windows` / `macos`** (environment `release`: no reviewer, `v*`/`test-v*` tags only): Azure and Apple signing.
- **`draft`**: every file onto a **draft** release. No `sha256sums.txt` yet.
- **`seal`** → `release-seal.yml`, started by `draft` as its own run under Actions → release-seal: `collect` downloads the draft's files; **`seal`**
  (environment `release-signing`: the key, **no reviewer** since 2026-11-30) re-verifies the
  firmware and every `.orbapp` inside the `orb-shelf` zip, writes `sha256sums.txt` and signs it
  bound to the tag; `attach` puts the sums and `.sig` on the draft and holds the draft to them by
  GitHub's own digests. The draft is now sealed and waits.
- **`publish`** (environment `publish`, **you approve: the one click**, owner 2026-11-30):
  holds the draft to the sums once more, publishes, holds the published release to them again
  (a failure after the flip turns it back into a draft), then starts `release-check.yml` on it
  by name (a release published with the run's own token raises no `published` run). Not
  approving leaves the sealed draft unpublished.

`release-check.yml` then runs on the `published` event: the files against `sha256sums.txt`,
`verify-sums` against `keys/`, and the firmware's `verify-bundle` plus its stamp commit equal to
the tag's (or, on a `-N` tag, to the base release's). Every refusal is an `::error::` in words.

## Cutting a release

1. **On `main`** (the only line a release is cut from; work on a branch, merge it into main
   when it is release-worthy, then tag main): bump `version.txt` to the new
   `vX.Y.Z`, write `docs/releases/vX.Y.Z.md` (what the release brings users; preview with
   `tools/release_notes.sh vX.Y.Z`), raise `apps/<slug>/version.txt` for every in-tree shelf app
   whose bytes changed (ruling 39), and merge. Nothing built is committed. Commit the source
   before anything builds: the firmware stamps the commit it was built from.
2. **Rehearse with a test tag only when the pipeline changed** (owner 2026-11-30): run one when
   the release workflows, a packer or the toolchain changed since the last good release. When
   only app or firmware code changed, go straight to step 3: the real tag's draft waits at
   `publish` too, so the owner tests the real-signed files before anything goes public. A test
   tag exists to find pipeline failures without spending a version or touching the release key;
   it proves nothing about the release itself (its files are TEST-ONLY signed, no real orb takes
   them, and its `publish` deletes instead of publishing).
   `git tag test-vX.Y.Z-1 && git push origin test-vX.Y.Z-1`.
   The whole run happens — real Azure and Apple signing included — but every firmware and app is
   signed with the TEST-ONLY key no real orb trusts, the real release key is only *probed* (it
   signs the word "probe" under the tag `probe-<run id>`, which nothing accepts), the draft is
   named `TEST …` and is sealed with the TEST-ONLY key, then **waits at `publish`**: download
   and test from the draft under Releases, then approve `publish`, which for a test tag only
   **deletes** the draft (it never publishes). Its files also stay on the
   run page for 3 days as `draft-assets`. Push `test-vX.Y.Z-2` for a second rehearsal.
3. **Tag and push.**
   ```sh
   git tag vX.Y.Z && git push origin vX.Y.Z
   ```
   For a hub-only rebuild of an OS version already published, tag `vX.Y.Z-2` (it reuses that
   release's signed firmware).
4. **Approve, under Actions → release-seal → the run → Review deployments** (owner 2026-11-30:
   one click, and it means "publish"; sign-embeds, windows, macos and the seal run on their own):
   1. When the run waits at **publish**, the draft is already sealed: read and test it under
      Releases (files, notes, `sha256sums.txt`). Then approve `publish`: the release goes public
      seconds later. To stop, reject it or leave it; the draft stays sealed and unpublished.
   Nothing can sign as you from a branch: the environments admit `v*` and `test-v*` tags only,
   only the owner can push those (the tag ruleset), nothing publishes without the seal and your
   `publish` approval, and no administrator bypasses that reviewer.
5. **A late Mac.** When Apple has not answered within the run's ~5 hours, the run says so,
   drafts without the dmg and does **not** seal. When Apple answers: Actions → notarize → Run
   workflow, **Use workflow from: Tags → vX.Y.Z**, with the release run's id and the tag; approve
   `release`. It attaches the stapled dmg to the draft. Then Actions → release-seal → Run
   workflow, **Use workflow from: Tags → vX.Y.Z**, tag `vX.Y.Z`; it seals on its own and waits
   at `publish` for your approval, as above.

To rebuild a draft after more commits, move the tag and push it again
(`git tag -f vX.Y.Z && git push -f origin vX.Y.Z`): the run replaces the earlier draft. A
published release is never replaced; a fix after publishing takes a new tag (`vX.Y.Z-2` for a
hub-only rebuild, else the next version). Never edit a published release's files on the edit
page: its signed sums name every file, `release-check` fails on any difference, and the Orb
Studio site's release pull refuses such a release whole.

To build without releasing, use Actions → release → Run workflow (mode `dry`): firmware,
shelf and hub are built and packed **unsigned** onto the run page; no environment is asked for
and nothing is drafted.

To try the packaging locally, run `make dist` in `tools/orb-manager` after `make embeds`. It
builds the Linux and Windows archives on any host, plus the Mac .dmg when run on a Mac. Nothing
local is committed.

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

If Apple has not answered by then, the run still succeeds, with a warning on its summary: the
draft goes out **without the Mac download** and is **not sealed** (nothing is published). The
run keeps the signed .dmg and its submission id for 14 days (artifact `macos-signed`), and Apple
goes on working on the submission. To finish it, open Actions → notarize → **Run workflow**,
"Use workflow from" **Tags → the release's tag**, with that release run's id (the number in its
URL) and the tag, and approve `release`. It waits for Apple again, staples the ticket and
attaches the .dmg to the **draft**; it never touches `sha256sums.txt`. Then run Actions →
release-seal from the same tag (Cutting a release, step 5): it writes and signs the sums over
every file, the dmg included, and waits for your `publish` approval. If notarize times out too, run it again
later.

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

## Environments, secrets and settings

Only the owner sets these; no workflow and no agent ever does. Each secret lives in the one
environment whose jobs need it, so a job that runs third-party code never holds a key it does
not use:

| Environment | Who deploys | Holds | Read by |
|---|---|---|---|
| `release-signing` | tags `v*`, `test-v*`; no reviewer (owner 2026-11-30: the click is `publish`); no admin bypass | `ORB_RELEASE_SIGNING_KEY` | `release-seal.yml` `seal` — like `sign-embeds`, a job that runs nothing but `tools/orbsign.py` (`tools/check_workflows.py` refuses the name in any other job) |
| `release-embeds` | tags `v*`, `test-v*`; no reviewer (owner 2026-11-29) | `ORB_RELEASE_SIGNING_KEY` (the same key) | `release.yml` `sign-embeds` |
| `release` | tags `v*`, `test-v*`; no reviewer (owner 2026-11-29) | the Apple and Azure secrets below | `windows`, `macos`, `notarize` |
| `publish` | tags `v*`, `test-v*`; reviewer the owner; no admin bypass | nothing | `release-seal.yml` `publish` (the only job that may flip a draft: `tools/check_workflows.py`) |
| `orb-apps` | tags `v*`, `test-v*`; no reviewer; no admin bypass | `ORB_APPS_READ` | `release.yml` `closed` (the release's one reader of the closed builds) |
| `vendor` | branch `main`; reviewer the owner | `ORB_APPS_READ` (the same token) | `vendor.yml` `fetch` |

The `site` environment and its `ORB_SITE_TOKEN` are retired with the release-seal `apps` job
(vendored-shelf-design §11): the site takes the default apps from its release pull, and the closed
apps through its developer pages. Delete both when you like; nothing reads them.

Run from a gorb-os checkout; `gh` reads each value from stdin or a hidden prompt, never from
the command line:

```sh
# 1. environments (Settings → Environments → New environment, or):
gh api -X PUT repos/gregtakacs/gorb-os/environments/publish \
  -F 'reviewers[][type]=User' -F "reviewers[][id]=$(gh api users/gregtakacs -q .id)" \
  -F prevent_self_review=false -F can_admins_bypass=false -F 'deployment_branch_policy[protected_branches]=false' \
  -F 'deployment_branch_policy[custom_branch_policies]=true'
gh api -X POST repos/gregtakacs/gorb-os/environments/publish/deployment-branch-policies -f name='v*' -f type=tag
gh api -X POST repos/gregtakacs/gorb-os/environments/publish/deployment-branch-policies -f name='test-v*' -f type=tag
#    `release-signing` the same tag rules with no reviewer: --input with {"reviewers":[], ...} as JSON;
#    the same for `orb-apps` (tags v* and test-v*) and `vendor` (branch main only: -f name=main -f type=branch),
#    and narrow `release` to tags v* and test-v* with can_admins_bypass=false
# 2. secrets
base64 -w0 release.pem | gh secret set --env release-signing ORB_RELEASE_SIGNING_KEY
gh secret set --env vendor ORB_APPS_READ          # paste the fine-grained token
gh secret set --env orb-apps ORB_APPS_READ        # the same token, for release.yml's closed job
# orb-apps (private, GitHub Free: no environment rules there): a plain repository secret; its
# publish job stays tags-only by its own if:
gh secret set -R gregtakacs/orb-apps ORB_SITE_TOKEN
gh variable set -R gregtakacs/orb-apps ORB_SITE --body test.theorb.studio
```

UI equivalents: Settings → Environments → `publish` → Required reviewers: gregtakacs;
"Allow administrators to bypass configured protection rules": **off**; Deployment branches and
tags: "Selected branches and tags" → Add rule → Tag → `v*`, then `test-v*`. The same for `orb-apps`
(tags `v*` and `test-v*`, no reviewer) and `vendor` (branch `main`). `~/orb-bench/orb-apps-token-env.sh`
sets up `orb-apps` and its secret (names only; the token at a hidden prompt). The `release` environment keeps its Apple and Azure
secrets; turn its admin bypass off and narrow its rules to the tags `v*` and `test-v*` (it no
longer needs `main`: a by-hand run of `release.yml` signs nothing, and `notarize.yml` runs
from the release's tag). Settings → Rules → the ruleset "Release tags: owner only": add
`test-v*` to its targets. Settings → Actions → General: "Fork pull request
workflows from outside collaborators: Require approval for all outside collaborators";
"Workflow permissions: Read repository contents" (every job that writes asks for it itself).

After setting: `gh secret list --env release-signing` (names only), then one `test-v*` run
(Cutting a release, step 2). After the release key is in GitHub, the copy on the laptop that
made it belongs in offline storage (and, for `make dev` builds, the owner's
`~/docker/secrets/` on DOCKER-BOY, mode 600; BUILDING.md).

### The Apple and Azure secrets

They live in the `release` environment. `tools/signing_secrets.sh` sets them from the repo
root with `SIGNING_SECRETS_ENV=release`: `windows` asks for the six Azure values at hidden
prompts, `mac cert.p12 AuthKey_XXXX.p8` encodes the two files and asks for the other four, and
`check` lists which are set. GitHub never shows a secret again, so with `SIGNING_SECRETS_DIR`
set the script also files each value there (one owner-only file per secret) and loads it from
there next time. With the values on file, every mode then probes them with the vendors
(`tools/signing_probe.py`): one test signature from the Azure account and profile, the .p12
opened with its password and matched to the identity, and the notary key checked with Apple. A
wrong account name shows as a FAIL line in seconds; in a release it is a bare 403 from Azure
half an hour in. Or by hand with the CLI (`base64 -i` is macOS's spelling; on Linux use
`base64 -w0`):

```sh
base64 -i cert.p12 | gh secret set --env release MACOS_CERT_P12
gh secret set --env release MACOS_CERT_PASSWORD      # prompts for the value
gh secret set --env release MACOS_SIGN_IDENTITY --body 'Developer ID Application: Your Name (TEAMID1234)'
base64 -i AuthKey_XXXX.p8 | gh secret set --env release APPLE_API_KEY_P8
gh secret set --env release APPLE_API_KEY_ID --body XXXX
gh secret set --env release APPLE_API_ISSUER --body xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx
gh secret set --env release AZURE_TENANT_ID --body …   # and the other five the same way
```

A `test-v*` tag is the check that they still work: it runs the real Azure and Apple signing
and publishes nothing.

### The orb-apps read token

`ORB_APPS_READ` is a **fine-grained personal access token**: resource owner `gregtakacs`,
repository access **only `gregtakacs/orb-apps`**, permission **Contents: Read-only** (Metadata:
read comes with it). Make it at github.com → Settings → Developer settings → Fine-grained
tokens, with an expiry of at most a year, and set it with
`gh secret set --env vendor ORB_APPS_READ`. Note its expiry date here when you set it:

| Set | Expires |
|---|---|
| — | — |

It is set in two environments, `vendor` and `orb-apps`, and read by exactly two jobs:
`vendor.yml` `fetch` and `release.yml` `closed`, each in one step's env
(`tools/check_workflows.py` refuses it anywhere else). It never reaches `ci.yml` or any other
job. On your own machine `vendor_app.py` (and so `make embeds`) reads the same release with
`ORB_APPS_READ`, else `GH_TOKEN`, else your `gh` login; with none of them, `ORB_CLOSED=absent`
builds without the closed apps, or `ORB_VENDOR_MIRROR` names a directory holding them. Leaked, it reads closed source and writes nothing. When it expires or is
revoked the vendor run and the release's `closed` job fail in words at its first request (HTTP 401: "the token has expired
or was revoked"); make a new one the same way and set it again.

## Vendoring a closed-app release

The closed shelf apps (radar, weather, pomodoro, color_picker) are built, baked, released and
published to the site by gregtakacs/orb-apps (its tag `<slug>-vX.Y.Z`). gorb-os never holds a copy:
it holds the PIN (a row of `tools/orb-manager/apps/vendored.json`, and of `themes/vendored.json`
for the app's theme), and every build reads the bytes by that pin from the private release
(vendored-shelf-design §11: no public copy anywhere). Taking a new version:

1. **Check it (optional).** Actions → vendor → Run workflow from `main`, tags `radar-v1.9.6` (or
   several at once, one per app); approve `vendor` once. The run refuses an input that is not
   `<slug>-vX.Y.Z`, reads the private release, requires its `<slug>-site.txt` to show the site took
   the version (`live`, `pending` review or `already published`), runs every vendored check
   through `tools/vendor_app.py --fetch`, and prints the pin rows and each tag's commit in its
   summary. It uploads nothing.
2. **Pin it.** On a branch: `python3 tools/vendor_app.py --fetch radar-v1.9.6 --commit <sha>` (it
   reads the private release with your `gh` login, or `ORB_APPS_READ`) writes the two pin rows and
   no file in a tracked path; run `make check`, then merge the branch into main. The next gorb-os
   tag's `closed` job fetches by the new pin.

The old public `vendored-shelf` prerelease is retired: delete it once
(`gh release delete vendored-shelf --yes`; the tag can stay).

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

**Storing the secret.** Base64 the PEM and set it as the **`release-signing`**-environment
secret `ORB_RELEASE_SIGNING_KEY` (`base64 -w0 release.pem | gh secret set --env
release-signing ORB_RELEASE_SIGNING_KEY`). Only `release.yml`'s `sign-embeds` and
`release-seal.yml`'s `seal` read it, and only on a `v*` or `test-v*` tag, which only you can push.
Those two jobs run in the ESP-IDF image pinned by digest (its venv carries the `cryptography`
`orbsign.py` needs, so nothing is installed), check out with no credentials, use no action but
checkout, download-artifact and upload-artifact, and run nothing but `orbsign.py`,
`make_trusted_keys.py`, `release_bundle_check.py`, `release_assets_check.py`,
`orb-shelf.py --check`, `sha256sum`, `openssl pkey -pubout` and `base64`; the key is in one
step's env, decoded under `umask 077` into the runner's temp dir and deleted by a trap on every
exit, and a key whose id is not one of `keys/release/`'s is refused before it signs anything.
`tools/check_workflows.py` holds both jobs to that on every pull request and in preflight. A
by-hand run (mode `dry`) reaches no signing job: its files are unsigned on purpose and the run
says so.

**Committing the public half.** The private PEM goes to the secret and to offline storage;
only the public PEM is committed, as `keys/release/release-<yyyy>.pem`. Regenerate the
compiled-in list with `make trusted-keys` (it writes `main/sign/orb_trusted_keys.c` from
the three role directories); `python3 tools/make_trusted_keys.py --check` is the gate that
says the C file matches `keys/`, and `--release-check` refuses a release role with no key
and a test key among the trusted ones. `preflight` runs both before anything is built.

**Rotation.** A release-key rotation is a sequence of commits, not a config change: add
the next public key to `keys/release/` (two keys there is the maximum a role holds) in one
release, switch the `ORB_RELEASE_SIGNING_KEY` secret to the new private half in a later
one, and delete the old public key only after no shipped artifact anybody still checks
was signed by it. Until then verifiers accept both, so past releases keep verifying.

**App key.** The `app` role key belongs to the site (orb-os-net): its public half is
committed under `keys/app/` and every hub checks network-delivered shelf apps against it
(docs/signing.md §3). The site holds the private half and signs what it publishes; this
repository's built-in shelf apps are different — `sign-embeds` signs every `.orbapp` of the
run's shelf with the **release** key, the same key the bundle carries, and the desktop
installer and `orb-shelf-<tag>.zip` ship those signed files verbatim. Nothing signed is
committed: the shelf checks hold each file's body under its trailer to its source or its
`vendored.json` row (docs/specs/vendored-shelf-design.md §5).

**Fleet key.** Fleet-signed images are the third key, and this one never goes near
GitHub: it signs in the field, on the bench or at the gate, against a site's trust file
(`tools/serve.py`-signed policy), so its private half belongs offline, on the machine or
token that runs `python3 tools/orbsign.py sign --image ... --key ...` there. Keep it off
any CI runner.

**Test keys.** The repository ships throwaway keys for tests under
`tests/fixtures/keys/` (every name `TEST-ONLY-*`); host tests sign with them against fixture
key dirs only, and a `test-v*` release signs with `TEST-ONLY-release-a.pem` and verifies
against `tests/fixtures/keys/trusted/`, so nothing a test run makes installs on a real orb as
signed. Never commit one of them — or a bench key of your own — under `keys/`: `--check`
already refuses a private key there, refuses a release-role key that is not RSA-3072 with
e=65537, and refuses the same key twice; `--release-check` refuses a test key's id among the
trusted ones. A test key that enters `keys/` has stopped being a test key.

## The shelf apps on the site

No release job posts an app to the site any more (vendored-shelf-design §11; the release-seal
`apps` job and `tools/publish_shelf.py` are retired). The site takes the default apps (Clock, News,
Flights) and their themes from the verified release pull, out of `orb-shelf-<tag>.zip`, as it
takes the firmware, and seeds new orbs with them. The closed apps reach the site like any
developer's: owned by your account, uploaded through the site's developer pages, reviewed and
signed there.

## What is in the box

- **The executable, and nothing else to run.** It has the web UI, the editor runtime
  (React, Babel, 36 fonts), the firmware bundle and the shelf compiled in, so it needs
  no network to flash or edit. The shelf is the run's own `tools/orb-manager/apps/*.orbapp`
  (built, or fetched by pin) and `themes/*.orbtheme` (baked, or fetched by pin). On first run `seed.go` copies the
  default apps and every theme into the user's library: `%AppData%\orb-manager` on Windows,
  `~/Library/Application Support/orb-manager` on macOS, `~/.config/orb-manager` on Linux. The
  closed apps are never written there: they are listed and installed from the copy compiled into
  the program, and no door saves one to a file; a copy an earlier version seeded and nobody
  changed is removed at launch. Every app the hub ships is always listed (at the newer of its
  library copy and its built-in one) and has no "Remove from hub library"; apps an operator added
  keep theirs. A ledger (`.seeded.json`) makes the rules hold for files: a later release replaces
  only a copy nobody changed (apps only at a higher version); a file the owner had or edited is
  never touched; a theme the owner deleted is never put back.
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

