# K1 (gorb-os half): signatures and one version order (orb-os-net rulings 53 and 56)

Source: orb-os-net `docs/design.md` (branch td1) rulings 53, 56, §14.8, §14.9 and the K1 row
of §12. The wire and file formats are `docs/signing.md`, which every step treats as binding.
The site half (the app key at go-live, R1's check of `sha256sums.txt.sig`) is orb-os-net
branch `k1-site`, `docs/specs/k1-site-design.md`, and checks the vectors this half writes.

## Decisions (owner questions, decided by the K1 lead; each marked with the pick)

1. **Who decides which release keys the orb trusts.** (a) IDF's built-in check
   (`CONFIG_SECURE_SIGNED_ON_UPDATE_NO_SECURE_BOOT=y`), which trusts the keys whose blocks
   sign the *running* image; (b) **picked:** our own check against the compiled-in list
   (two per role), with IDF's on-update check off. Why: rotation then needs only the next
   *public* key in a release (IDF's way needs every release dual-signed, both private keys
   in CI at once), an unsigned cable-flashed bench build can still take a signed release
   over Wi-Fi, and the check compiles for the host, so the code that ships is the code the
   tests run. The image format stays IDF's SBv2 sector (espsecure-compatible).
2. **The release manifest** is `sha256sums.txt`; its signature is `sha256sums.txt.sig`
   (JSON, signed message binds the tag). **Picked** over signing `manifest.json` inside the
   firmware zip: the sums already name every file of a release, and R1 already reads them.
3. **Where an app's signature travels.** **Picked:** a trailer after the container
   (`docs/signing.md` §3), not a detached file and not the header's `sig` word (every
   pre-K1 orb refuses a non-zero `sig`). The trailer reaches the orb by every path that
   carries the `.orbapp` (site, Orb Manager, card) with no path changed, and pre-K1 orbs
   ignore it.
4. **Apps installed before K1** keep running, marked unsigned (ruling 53's switch-over):
   the first boot of a K1 firmware records every live slot that has no seal as `legacy`
   (once; never again). A slot with no seal that is not on that list does not load.
5. **A signature from a trusted key that does not verify is refused even in developer
   mode** (`TAMPERED`); a signature from a key the orb doesn't trust counts as unsigned.
   A damaged trailer is refused always.
6. **Developer mode** lives in NVS (`storage` partition, namespace `orb.sig`, so a factory
   reset turns it off), is changed only on the orb (Settings > DEVELOPER, two presses), and
   **restarts the orb** both ways so nothing unsigned stays resident after it goes off and
   held apps load after it goes on. No LAN route can read-write it except the read-only
   `dev_mode` in status.
7. **Version order** (`docs/signing.md` §5): only strictly newer goes without the knob; the
   same release built differently, an unparseable or empty version, or older all need the
   knob; the identical string is refused, for developers too (bump the version or use a
   pre-release `-dev.N`). Installs started from the orb's own menu are exempt (the person
   is at the orb).
8. **The knob wait** is 60 s and physical knob only (never an injected event). `POST
   /api/v1/ota` holds its request open for it (the upload stalls in TCP until the answer);
   a LAN app install's worker waits for it.
9. **CI:** the release key is **required on tag pushes** (the release fails, naming
   `ORB_RELEASE_SIGNING_KEY`, when the secret is absent or does not match `keys/release/`);
   a by-hand run builds unsigned and says so. Three jobs use it, all in the `release`
   environment: a new `sign` job before `build` (signs Orb Manager's built-in firmware bundle
   and shelf apps), `firmware` (signs the release's firmware file), and `publish` (signs
   `sha256sums.txt`; the owner approves `publish` as well as the platform jobs).
10. **Downgrades are logged on the orb** in the log ring (`/api/v1/log`) and the last four in
    NVS (`orb.sig`/`downlog`), printed at boot.
11. **The fleet role** gets its key list now (empty); nothing reads it until the move-order
    slice.

## The slot seal (the install's recorded check)

The check runs once, at install, and its result is written into the slot's header sector at
offset `0x800`, **before** the header (D9: the header is still written last, so a torn
install is an absent app). 92 bytes, little-endian:

    magic "OSEAL1\0\0" (8) | state u32 | role u32 | key_id [32] | code_sha256 [32] | hdr_crc u32 | crc u32

- `state` 1 = `SIGNED` (role 1 release or 2 app, `key_id` the verifying key), 2 =
  `UNSIGNED_DEV` (installed in developer mode; role 0, key_id zero).
- `code_sha256` is the SHA-256 of the container's code region as installed (all zero when it
  has none). A row whose code is read from the card at load (a card-tier row) is hashed while it
  is read and refused on a mismatch, so a card file swapped after a signed install cannot run.
- `hdr_crc` is a copy of the slot header's `hdr_crc` word, binding the seal to that header.
- `crc` is CRC32 (`esp_rom_crc32_le(0, ...)`, the one `orb_app_manifest.c` uses) of the 88
  bytes before it.
- All `0xFF` (an erased region) = no seal. Any other content that does not validate =
  damaged seal: the slot does not load.

**Boot (`orb_app_install_resolve_boot`):** `SIGNED` loads; `UNSIGNED_DEV` loads only while
developer mode is on; no seal loads only when the slot is on the legacy list (slot index and
`hdr_crc` both match); anything else is kept but not loaded, with a reason the apps list shows
(`held: needs developer mode`, `held: no recorded signature check`, `held: damaged seal`).

## Steps (`docs/specs/k1-chain.json`)

| Step | What |
|---|---|
| k1-1 | test keys, `tools/orbsign.py`, `tools/make_trusted_keys.py`, `main/sign/orb_sig.{c,h}` + `orb_version.{c,h}` (portable C on mbedTLS), host harness `tools/host_sig_test.py`, cross-implementation vectors `tests/fixtures/k1/` |
| k1-2 | firmware over Wi-Fi: sdkconfig, the knob-confirm card, `POST /api/v1/ota` version order + signature check, the downgrade log |
| k1-3 | app installs: trailer check, seal, legacy list, boot rule, version order for LAN installs, apps-list fields |
| k1-4 | developer mode: Settings > DEVELOPER, DEV badge, `dev_mode` in status |
| k1-5 | release workflow: sign job, firmware signing, sums signature, embeds, checks, RELEASING.md |
| k1-6 | Orb Manager: `force` no longer skips the rule, identical refused, app version order, the orb's new refusals, orbfake |

## Files K2 also touches (merge notes)

`main/net/orb_net.c` (K1: `h_ota`, `h_status`, `h_apps_list`; K2: the auth gate and new
routes), `main/menu/menu_view.c` and `.h` (K1: the confirm card and DEVELOPER page; K2: the
pairing card and PAIRED page — both append pages before `PG_N` and add a top row),
`main/input/input_router.c` (both add a gate before dispatch, both on physical knob values
only), `main/app/orb_app.c/.h` (gate pass-through), `main/CMakeLists.txt`,
`tools/host_menu_test.py`, `tools/orb-manager/internal/orbfake/*`. When both land, the
pairing card and the confirm card must not be on the glass together: the second asker gets
`busy`.

## Bench checklist (owner; not run by the chain)

Build and sign with the **test** keys only on the bench (`docs/signing.md` §1;
`tools/make_trusted_keys.py --keys-dir tests/fixtures/keys/trusted` writes a bench key list;
never commit it).

1. `espefuse.py summary` before anything; keep the output.
2. Cable-flash an unsigned build with the bench key list; it boots.
3. Wi-Fi update with an image signed by `TEST-ONLY-release-a`: installs and boots.
4. Wi-Fi update with an unsigned image, then one signed by `TEST-ONLY-untrusted-release`:
   both refused (403), the orb still runs the previous version after a reboot.
5. Wi-Fi update with an image signed only by `TEST-ONLY-release-b` (the "next" key) on an
   orb whose list holds a and b: accepted; on a build whose list holds only a: refused.
6. Same version again: refused 409 `same_version`. Older version: the knob card shows;
   turn → refused, orb unchanged; press → installs; `/api/v1/log` shows the downgrade.
   Orb Manager's Update with force on the same version: refused by the hub.
7. Install an unsigned app over Wi-Fi: refused. Turn on developer mode (two presses, orb
   restarts, DEV badge on the glass): installs and runs. Turn it off: restarts, the app is
   listed `held: needs developer mode` and does not load; turn it on again: it runs.
8. Install an app signed by the site (test app key on a test site): accepted, apps list
   says `signed` with role `app`.
9. An older app over Wi-Fi: the knob card; the identical version: refused.
10. `espefuse.py summary` after: identical to step 1.
