# Signatures: firmware, apps and release manifests (K1)

This page is the whole contract between everything that **signs** (the release workflow,
`tools/orbsign.py`, the public site) and everything that **checks** (the orb, the site's
release pull). orb-os-net `docs/design.md` rulings 53 and 56 and §14.8 are the source; the
choices this page settles are listed in `docs/specs/k1-design.md` ("Decisions"). A reader
written in another language is written against this page and the vectors in
`tests/fixtures/k1/`.

## 1. Keys and roles

| Role | Algorithm | Signs | Private half held by |
|---|---|---|---|
| `release` | RSA-3072, e = 65537 | firmware app images, each release's `sha256sums.txt`, the apps compiled into Orb Manager | GitHub Actions secret `ORB_RELEASE_SIGNING_KEY` in the `release` environment (owner's approval) |
| `app` | ECDSA P-256 | each app version the site puts live | the site, Docker secret file `ORB_APP_SIGNING_KEY_FILE` |
| `fleet` | ECDSA P-256 | move orders (a later slice) | the owner, offline |

- A **key id** is the lowercase hex SHA-256 of the public key's DER `SubjectPublicKeyInfo`.
- The firmware trusts **at most two public keys per role** (the current and the next).
  They are committed as PEM files under `keys/<role>/*.pem` (public keys only) and compiled
  into the image as `main/sign/orb_trusted_keys.c`, which `tools/make_trusted_keys.py`
  writes and `--check`s. A malformed key list is a build failure, never a smaller list:
  a file that is not one PEM public key, the wrong algorithm or size for its role, a
  private key, more than two keys in a role, the same key twice (in one role or in two),
  or a file outside `release/`, `app/`, `fleet/`.
- **Test keys** live only in `tests/fixtures/keys/` and every file name starts with
  `TEST-ONLY-`. The release workflow refuses to build a release whose trusted list holds
  any of them (by key id), or whose `release` role is empty.
- **Rotating a key:** a release adds the next public key to `keys/<role>/`; later
  releases sign with it; a later one deletes the old file. Nothing else changes.

## 2. Firmware images (release key)

The format is ESP-IDF's Secure Boot V2 signature sector, RSA scheme, produced without
secure boot (`CONFIG_SECURE_SIGNED_APPS_NO_SECURE_BOOT=y`,
`CONFIG_SECURE_SIGNED_APPS_RSA_SCHEME=y`, `CONFIG_SECURE_SIGNED_ON_UPDATE_NO_SECURE_BOOT`
**off**, `CONFIG_SECURE_BOOT_BUILD_SIGNED_BINARIES` **off**: the build pads the image with
`--secure-pad-v2` and never signs; signing is a release step). No eFuse is ever read for
keys or written, and the bootloader checks nothing: a cable flash of any image boots.

- `image_len` is the length of the ESP app image as the bootloader reads it: the 24-byte
  header, every segment (8-byte header plus data), padding to 16 bytes with the checksum
  byte last, and the 32-byte SHA-256 when the header's `hash_appended` byte is 1.
- The **signed region** is `[0, ALIGN_UP(image_len, 4096))`; its SHA-256 is the image
  digest. The **signature sector** is the 4096 bytes after it, and a signed image file is
  exactly `ALIGN_UP(image_len, 4096) + 4096` bytes long.
- The sector holds up to 3 blocks of 1216 bytes (`ets_secure_boot_sig_block_t`): magic
  `0xE7`, version `0x02`, two reserved bytes, the 32-byte image digest, the RSA public key
  (`n` 384 bytes, `e` u32, `rinv` 384 bytes, `mdash` u32), the 384-byte RSA-PSS signature
  over the image digest (SHA-256, MGF1-SHA-256, salt 32), and a CRC32 over the block's first
  1196 bytes, then 16 bytes of padding. Byte order is exactly what `espsecure.py
  sign_data --version 2` writes; `tools/orbsign.py` writes the same bytes and its tests
  prove it against `espsecure.py verify_signature --version 2`. The rest of the sector is
  `0xFF`.
- **The orb's check** (`orb_sig_fw_check`, `main/sign/orb_sig.c`):
  1. the image parses and the file is exactly the signed length (a short file, a missing
     sector or a byte past it is refused);
  2. every block whose magic and version are right and whose CRC holds is *present*; a
     block that has the magic but a bad CRC is refused as damaged;
  3. a present block whose `n` and `e` equal a trusted **release** key is *trusted*;
     the orb then checks its image digest against the one it computed and its signature
     with the **trusted** key's `n` and `e` (never the block's `rinv`/`mdash`);
  4. accepted when at least one trusted block verifies **and no trusted block fails**; a
     present block from an untrusted key is ignored; no trusted block at all is
     "not signed by a release key this orb trusts".
- Over Wi-Fi (`POST /api/v1/ota`) the image is staged, checked, and only then made the
  boot partition. A refused image never becomes bootable: the staged slot's first sector is
  erased, and the running firmware is untouched. Over the cable anything goes.

## 3. Apps: the signature trailer (app or release key)

An `.orbapp` stays byte-for-byte the container `tools/orbapp.py` writes (its header `sig`
word stays 0, which every reader requires). A signature is a **trailer appended after the
container**; every existing reader ignores bytes past the regions its header names, so a
signed app installs on an orb from before K1 unchanged.

All integers little-endian.

    file    := body trailer?
    trailer := count:u8  reserved:u8[3] (= 0)  record{count}  footer
    record  := role:u8  alg:u8  sig_len:u16  key_id:u8[32]  sig:u8[sig_len]
    footer  := block_len:u32  crc:u32  magic:"ORBSIG01" (8 bytes)

- A file **has a trailer** when its last 8 bytes are `ORBSIG01`. Otherwise it is unsigned
  and the whole file is the body.
- `block_len` is the trailer's own length, header to magic inclusive; `crc` is zlib's CRC32
  of the trailer bytes before the footer. `body` is the file's first `len - block_len`
  bytes.
- `count` is 1 to 4. `role` 1 = release with `alg` 1 = RSA-PSS-SHA256 (3072) and
  `sig_len` 384; `role` 2 = app with `alg` 2 = ECDSA-P256-SHA256 and `sig_len` 64 (raw
  `r || s`, 32 bytes each, big-endian). The records exactly fill the trailer.
- Anything else with the magic present is a **damaged trailer** and is refused: a
  `block_len` shorter than the smallest trailer or longer than the file, a CRC mismatch,
  a reserved byte not 0, `count` 0 or over 4, an unknown role or alg, a role/alg pair not
  in the list, a `sig_len` that is not the alg's, records that under- or over-fill the
  trailer.
- **The signed message** is ASCII, with the slug and version read from the body's own
  header (the NUL-terminated `slug` and `version` fields, `tools/orbapp.py`
  `parse_header`):

      "orbapp-sig-v1\n" + slug + "\n" + version + "\n" + hex(sha256(body)) + "\n"

  ECDSA signs SHA-256 of that message; RSA-PSS (MGF1-SHA-256, salt 32) signs SHA-256 of it.
- **The orb's check** (`orb_sig_app_check`) answers one of:
  - `SIGNED` (role, key id): some record's key id is a trusted key **of the record's role**
    and its signature verifies, and no record from a trusted key fails;
  - `UNSIGNED`: no trailer, or no record from a trusted key;
  - refused, `DAMAGED`: the trailer is malformed (above);
  - refused, `TAMPERED`: a record from a trusted key does not verify (the body, slug or
    version changed after signing, or the signature bytes did).
  App installs accept `SIGNED`; `UNSIGNED` only in developer mode; never `DAMAGED` or
  `TAMPERED`, developer mode or not.
- **Signing** (`tools/orbsign.py sign-app`, the site at go-live): strip an existing
  well-formed trailer, then append a trailer of one record. A damaged trailer is never
  re-signed over: the signer refuses the file.
- **The paid message** (M1f, `docs/specs/m1f-licence-design.md`): a paid app's app-role
  record signs, instead of the message above,

      "orbapp-paid-v1\n" + slug + "\n" + version + "\n" + hex(sha256(body)) + "\n"

  The orb tries the `orbapp-sig-v1` message first and then this one, for app-role records
  only: either verifies → `SIGNED`, and `paid` when any trusted app record verified over the
  paid message; neither → `TAMPERED`. A release-role record is never paid. A firmware from
  before M1f tries only the first message and so refuses a paid app as `TAMPERED`. Signing:
  `tools/orbsign.py sign-app --paid` (app keys only; a release key is refused), and the site
  when it delivers an app whose price applies to the receiving account. A paid app installs
  only with a licence (§6).

## 4. Release manifests (release key)

Each release's `sha256sums.txt` is signed by `sha256sums.txt.sig`, attached beside it and
never listed in it.

    {"format":1,"alg":"rsa-pss-sha256","key":"<key id>","sig":"<base64>"}

- One JSON object, exactly these four keys, at most 4096 bytes, one optional trailing
  newline. `key` is 64 lowercase hex characters; `sig` is canonical standard base64
  (padding, no whitespace) of exactly 384 bytes.
- The signed message is ASCII:

      "orb-release-sums-v1\n" + tag + "\n" + hex(sha256(sha256sums.txt bytes)) + "\n"

  where `tag` is the GitHub release tag (`v1.9.0`, `v1.9.0-2`). RSA-PSS, MGF1-SHA-256,
  salt 32, over SHA-256 of the message.
- The site's pull (R1) verifies it with the release public keys it is configured with,
  before it downloads anything else. The tag in the message means a signature cannot be
  moved to another release.

## 5. Version order (ruling 56)

One rule for firmware and apps, kept by the orb (`orb_version_order`) and mirrored by Orb
Manager's server:

- versions parse as `v<MAJOR>.<MINOR>.<PATCH>[-<pre>][+<build>]` (semver precedence; build
  metadata, including a `-dirty` inside it, never orders);
- **identical strings** are refused (`same_version`), whatever the path over Wi-Fi;
- **strictly newer** installs without asking;
- **anything else** (older, the same release built differently, a string that does not
  parse, an empty app version) needs a **knob press on the orb**: the orb shows the two
  versions and waits 60 s for the physical knob (press allows; a turn, a long press or the
  timeout refuses). Every allowed downgrade is logged on the orb and by Orb Manager.
- Over the cable, and installs started from the orb's own menu (someone is at the orb),
  the rule does not apply.

## 6. App licences (app key, M1f)

A licence lets one account's orbs run one paid app (`docs/specs/m1f-licence-design.md`). It
travels as unpadded base64url (RFC 4648 §5, canonical: re-encoding gives the same text),
at most 200 characters, of:

    licence := ver:u8 (=1)  kind:u8 (=1)  issued:u32  holder:u8[16]
               slug_len:u8  slug:u8[slug_len]  key_id:u8[32]  sig:u8[64]

- Exactly `119 + slug_len` bytes, `slug_len` 1 to 31, the slug `[a-z0-9_-]`. Any other
  length, trailing bytes or slug: `malformed`. `ver` or `kind` other than 1: `unknown`.
  There is no expiry: an app is bought once and owned forever.
- `holder` is the account's tag, `sha256("orb-holder-v1\n" + account id)[0:16]`
  (`orbsign.py holder-of`). `issued` is Unix seconds on the signer's clock; the orb only
  compares two licences' `issued` with each other, never with its own clock.
- `key_id` must be a trusted key of the **app** role (else `untrusted`), and `sig` its raw
  `r || s` ECDSA P-256 SHA-256 signature over the ASCII message (else `tampered`):

      "orbapp-licence-v1\n" + slug + "\n" + hex(holder) + "\n" + decimal(issued) + "\n"

- Tools: `orbsign.py sign-licence --key PRIV --slug S --holder HEX32 --issued N` and
  `orbsign.py verify-licence --keys-dir DIR FILE`. Vectors: `tests/fixtures/m1f/`.
