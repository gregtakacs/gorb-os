# M1f: the orb-side licence check for paid apps (design, 2026-11-29)

Status: **approved to build (2026-11-29), the eight picks standing.** Since the review: app and
storage subscriptions are leaving the site entirely, so the site's "may have" rule is ownership
only (bought, owner, joint payee, or the app free for that reader), and R1 (§6) is a binding rule. Source rulings: orb-os-net `docs/specs/m1-money-design.md` §7 and
§9 (greg, 2026-11-27), corrected by greg on 2026-11-29: *apps are bought once and owned forever;
there are no app subscriptions*. A licence therefore **never expires**, has no grace period and no
expiry field. The site half (signing, delivery, the check-in answer) is orb-os-net
`docs/specs/m1f-licence-design.md`, written against §1 and §2 of this page, which are the contract.

## As built (gorb-os `feat/m1f`, 2026-11-29): where the build differs from the sections below

The sections below are the design as reviewed; these are the changes the build made, each for
the reason given. Where they disagree, this list is the truth.

1. **Update offers carry no `licence`** (§1.3). The session answer's `licences` map already names
   every held app, and an update is always of a held app, so one place carries them. The site must
   therefore name, in `licences`, every slug of the body's `apps` that has a paid copy **or whose
   offered update is a paid copy**. Work items (new apps) keep their `licence`.
2. **Long strings**: `orb_json` keeps at most 95 bytes of a string; a licence is up to 200. The
   reader takes a licence's base64url straight from the body behind the parsed string (it holds no
   quote and no escape), and refuses anything else (`take_b64_long`, host-tested past 95).
3. **`OSEAL2` is the same 92 bytes** (§2.4): the flags sit in the word OSEAL1 keeps as zero padding
   inside the CRC cover. Only the magic and that word differ. A pre-M1f firmware still reads it as
   damaged (the magic), and an OSEAL1 never reads as paid whatever its padding holds.
4. **Licences are verified when received, not at boot** (§2.5, risk R6 closed). The boot runs on
   the main task's 3.5 KB stack, so it parses the stored licences (structure only); a licence is
   stored only after its signature verified. Editing NVS by hand is past casual.
5. **The card file is encrypted at its first install, not at filing** (§3.4). Filing runs on the
   httpd task for a LAN upload, which must not run the ECDSA check; the install already runs K1's
   check on the worker. Every delivery installs right after filing, so the plain window is the same
   seconds. A swap cut by a power cut is finished by the boot's card sweep (a `<x>.orbapp.enc`
   whose `<x>.orbapp` is gone is put in its place; any other `.enc`, and `upload.part`, go).
6. **No allocation in the card layer**: the GCM context is embedded in `orb_enc_t`, and the one
   open encrypted file's state and its two chunk buffers are PSRAM statics, guarded by the card lock
   (the walk's callback may not allocate).
7. **The notice is the existing held badge** (§2.5, §2.7). BF8's badge already speaks once a boot
   and on a refused switch to a held app; for a row held for its licence it now says the
   `orb.lic.glass-*` sentence after the app's title. The `orb.lic.stopped-*` words are not used.
   Words as shipped: `orb.lic.held-{no-link,none,bad,other,withdrawn}` (apps list, ≤ 44 B),
   `orb.lic.{no-link,none,bad,other-account,withdrawn,card-other-orb,card-damaged}` (install and
   report sentences, ≤ 120 B), `orb.lic.glass-{no-link,none,bad,other,withdrawn}` (the badge), and
   `orb.err.licence` (the install answer's new code, 403; orbfake answers it too).
8. **The restart is made when nothing is mid-way**: armed by any licence change that moves a paid
   row's decision, made after the check-in's dial or when a session ends, never during a session or
   a card job. A row K1 holds for its own reasons never arms it.
9. **Held rows never load**, whatever cleared their fault word since (a guard in `wasm_row_load`),
   and the fault-clear door refuses a row held for its licence with the licence sentence.
10. **`fetch` gains `licence`** in the session body, and `tests/fixtures/studio-shelf-bodies.json`
    (the site's copy too) carries it.

## 0. What M1f is, in one screen

- **Not a lockout.** It stops casual sharing so buying is the convenient way. Nothing permanent is
  written to the chip: no eFuse, no flash encryption, no secure boot change. Every refusal here
  leaves an app *held* (kept, listed, not run), never a broken orb. Rolling back to an older
  firmware holds paid apps and touches nothing else.
- **The paid mark is signed.** The site signs a paid app's container with a second message
  (`orbapp-paid-v1`, §1.1) using the same K1 app key. The orb learns that an app is paid from that
  signature and from nothing else, so a stripped licence cannot turn a paid app into a free one,
  and a pre-M1f orb refuses a paid app as `TAMPERED` (D12 holds even if delivery gating fails).
- **The licence names the account** (§1.2): slug, holder (a 16-byte tag of the buyer's account),
  issue time, K1 app-key signature. It covers every version (D3) and every orb the account links
  (D13). No expiry.
- **The orb learns its holder from the site** (`holder` in the session and check-in answers) and
  forgets it on unlink, on a new claim, on a site move and on a factory reset.
- **A paid app runs only while** its licence verifies, names this slug, names the orb's current
  holder, and is newer than any licence the site has withdrawn for that slug on this orb.
- **Refunds reach the orb at the daily check-in**: the answer lists each paid app the orb holds
  with a licence or `null`; `null` withdraws it. The orb never reads its own clock for licences.
- **On the card, a paid app's file is encrypted** (AES-256-GCM in 4 KiB chunks, §3) with a key
  derived from the orb's factory MAC. A file lifted off one orb's card is not readable on another.
  The installed copy in the internal `apps` partition is unchanged (plaintext flash, as today).
- **Free apps are untouched**: no licence, no encryption, the same seal, the same paths.
- **Orb Manager never sees paid apps** (D10), and an unlinked orb has no holder, so a paid app on
  it is held.
- **Lands after v1.9.14** (§7).

## 1. The wire formats (the contract with the site)

Integers little-endian unless stated. Hex lower case. Base64url without padding (RFC 4648 §5).

### 1.1 The paid mark: a second signed message

The trailer format (`docs/signing.md` §3) does not change. A paid app's trailer holds one record,
role 2 (app), alg 2 (ECDSA P-256), from a trusted app key, whose signature is over:

    "orbapp-paid-v1\n" + slug + "\n" + version + "\n" + hex(sha256(body)) + "\n"

instead of `orbapp-sig-v1`. Slug and version come from the body's own header, as for v1.

- **M1f firmware** (`orb_sig_app_check`): for an app-role record from a trusted key, verify the v1
  message; if that fails, verify the paid message. v1 verifies: `SIGNED`, free. Paid verifies:
  `SIGNED` with `paid = true`. Neither: `TAMPERED`, as today. A release-role record is never paid
  (only the v1 message is tried), so Orb Manager's shelf apps can never be paid.
- **Pre-M1f firmware** tries only v1, the trusted key's signature fails, and the file is refused
  `TAMPERED`. No old orb runs a paid app.
- **The site** signs the paid message when it delivers an app whose price applies to the receiving
  account (orb-os-net half, §S2). The free-signed file of the same version stays what everyone else
  gets. `tools/orbsign.py sign-app --paid` writes test vectors.
- `docs/signing.md` §3 gains the paid message and the rule above (step F1).

### 1.2 The licence

Binary, then base64url on the wire (at most 200 characters):

    licence := ver:u8 (=1)  kind:u8 (=1, app bought once)  issued:u32  holder:u8[16]
               slug_len:u8  slug:u8[slug_len]  key_id:u8[32]  sig:u8[64]

- `slug_len` 1 to 31, the slug grammar `[a-z0-9_-]` (`orb_studio_slug_ok`). The decoded length is
  exactly `119 + slug_len` bytes; anything shorter, longer, or with trailing bytes is refused.
- `ver` other than 1 or `kind` other than 1: refused (`unknown`), never guessed at. A later format
  is a new `ver`. **There is no expiry field** (owner 2026-11-29); `kind` stays so a later kind is a
  new number, not a reinterpretation.
- `issued`: Unix seconds on the site's clock when it signed. The orb only ever compares two
  `issued` values with each other (§2.5), never with its own clock.
- `holder`: the account's tag, `sha256("orb-holder-v1\n" + accountId)[0:16]` on the site. Not a
  secret and not reversible to an email; it only has to differ between accounts.
- `key_id`, `sig`: a trusted **app-role** key (`keys/app/*.pem`, docs/signing.md §1) and its raw
  `r || s` ECDSA P-256 SHA-256 signature over:

      "orbapp-licence-v1\n" + slug + "\n" + hex(holder) + "\n" + decimal(issued) + "\n"

  A release-role or fleet-role key, or an untrusted key id: refused (`untrusted`). A bad signature
  from a trusted key: refused (`tampered`).
- The licence names **no version**: one purchase covers every version (D3). It names no orb: every
  orb linked to the account takes the same licence (D13).

### 1.3 Where the orb is told

All additions are new keys in answers the orb already reads. Every pre-M1f reader skips unknown
members (`orb_studio_core.c`, "unknown member: skipped"), so old orbs are unaffected.

| Answer | New key | Meaning |
|---|---|---|
| session (§3.1), check-in (§3.6) | `holder`: 32 hex | the orb's current account tag. Absent on a site without M1f: the orb keeps what it has. |
| session, check-in | `licences`: `{ "<slug>": "<licence>" \| null, ... }` | one entry per app in the body's `apps` that the site has ever delivered paid-signed; a licence when the account may have it, `null` when it may not (refund, dispute, unlink). At most 16 entries. |
| work item, kind `app` (§3.2) | `licence`: string | the licence for this app when the file is paid-signed. |
| session update item (§3.1 `updates[]`) | `licence`: string | the same, for an update the orb fetches. |

Reading rules (the orb, in `orb_studio_core.c`, host-tested):

- `holder` that is not exactly 32 lower-case hex: dropped (as if absent). Twice: the answer is
  `A_BAD` (the existing "a known key at most once" rule).
- `licences` that is not an object, has a key that fails the slug grammar, a value that is neither
  a string of 1 to 200 base64url characters nor `null`, a slug twice, or over 16 entries: the
  `licences` member alone is dropped; the rest of the answer stands (the `seed` precedent).
- An item's `licence` that is malformed is dropped and the item kept (the BF7 `name` precedent):
  a paid file then meets the install's "no licence" refusal and the report says so.

The orb adds one word to what it sends: the session body's `fetch` becomes
`["app","firmware","licence"]`. **The site's reader is strict (`asFetch`, orb-os-net
`src/lib/orb-work.ts`), so the site must know `licence` before any firmware sends it**: the site
half deploys first (§7). The site delivers paid-signed files and licences only to an orb whose last
session said `licence` (D12's other half). No other new word goes from the orb to the site: work
and update results stay free sentences, and the apps list keeps `held` as a flag.

## 2. On the orb

### 2.1 Where things live

NVS, partition `storage` (so a factory reset or `RESET ALL` erases it, the K1 `orb.sig` rule),
namespace `orb.lic`:

| Key | Value |
|---|---|
| `holder` | 16 bytes, the holder the site last named; absent = no holder |
| `l` + 14 hex | one licence blob as decoded (≤ 150 B); the key is `l` + hex(sha256(slug)[0:7]) |
| `w` + 14 hex | u32 watermark per slug: a licence for this slug with `issued <=` it is refused (§2.5) |

At most 16 licences and 16 watermarks are kept (8 app slots plus slack); a ninth-to-sixteenth
licence for an app not installed is kept, a seventeenth is refused (`full`) and logged.

Why NVS and not a file beside the app on the card: the card is what gets lifted and copied, a
factory reset must forget the licences with the link, and NVS writes one entry atomically.
"Beside the app" (§7 of the money design) is read as "on the orb, keyed by the app".

### 2.2 The holder: where it comes from and when it changes

- **Set** from `holder` in a session or check-in answer. A new value different from the stored
  one (or the first one) erases the whole `orb.lic` namespace, then writes `holder`, then stores
  the answer's licences. A power cut in between leaves no holder, which holds paid apps until the
  next answer: safe.
- **Cleared** (namespace erased) when the link record is erased (the 401 `V_UNLINK` path,
  `key_refused`), when a claim stores a new link record (`orb_claim.c`, a new claim or a takeover),
  and when a site move hands the orb to another site (SM). Factory reset and `RESET ALL` erase the
  partition anyway.
- **Not linked** (Orb Manager only, or never claimed): no holder, so no paid app runs. That is D10.

The holder is not signed: it reaches the orb over the same TLS session and device token as every
other answer. Faking it means faking the site's TLS, which is past "casual" (§6, risk R3).

### 2.3 Install (`orb_app_install`, and every path into it)

The paid check sits after K1's signature check and before the first erase:

1. K1's check answers `SIGNED` with `paid` (§1.1). Free, unsigned-dev and legacy rows: no change.
2. Look up the licence for the container's own slug (never the site's or the request's slug).
3. Refuse, keeping the card file, with the row's sentence (words §2.7), when: there is no holder
   (`orb.lic.no-link`), no licence (`orb.lic.none`), the licence fails §1.2 (`orb.lic.bad`), its
   slug is another app's (`orb.lic.bad`), its holder is not the orb's (`orb.lic.other-account`), or
   its `issued` is at or below the slug's watermark (`orb.lic.withdrawn`).
4. Otherwise install, and write the slot's seal as **`OSEAL2`** (§2.4) with the paid flag set.

The Studio paths store the item's `licence` (§1.3) **before** the download: a licence that does not
verify, names another app or another holder is reported failed at once with that sentence, and
nothing is fetched. A LAN install (`/api/v1/apps/install`, the /apps page, Orb Manager's door) of
a paid-signed file uses whatever licence the orb already holds; without one it is refused.

### 2.4 The seal: `OSEAL2` for paid rows only

K1's seal (`main/app/orb_app_seal.c`, 92 B at 0x800 of the slot's header sector) gains a second
form, 96 B:

    magic "OSEAL2\0\0" (8) | state u32 | role u32 | key_id [32] | code_sha256 [32] | hdr_crc u32 |
    flags u32 (bit 0 = paid; others 0) | crc u32 (over the 92 bytes before it)

- Free rows keep writing `OSEAL1`, so a firmware rollback loads them exactly as today.
- A pre-M1f firmware reads `OSEAL2` as a damaged seal and holds the row. A rollback therefore holds
  paid apps (by design: an old firmware has no licence check) and nothing else.
- `flags` other than 0 or 1, or `OSEAL2` with state not `SIGNED` or role not app: damaged.

### 2.5 Load (`orb_app_install_resolve_boot`), and the boot as the one authority

At boot, after K1's rule passes, a row whose seal is `OSEAL2` paid runs only when §2.3 step 3
would accept its licence now. Otherwise the row is held with the matching reason
(`ORB_LOAD_HELD_LIC_*`, one per word in §2.7), listed, kept on the card and in its slot, and its
state is replaceable (a reinstall with a good licence clears it, `orb_seal_held_replaceable`).

**Withdrawal.** When a session or check-in answer says `null` for a slug, the orb sets the slug's
watermark to the `issued` of the licence it holds (or keeps the higher one) and deletes that
licence. A replay of that licence, or of any older one, is refused from then on; a new purchase
brings a licence issued later, which passes. A `null` for a slug the orb holds no licence for
changes nothing.

**Stopping a running app.** Any licence change that can change a paid row's load decision (a
withdrawal, a holder change, a holder cleared, a licence arriving for a held paid row) arms **one
restart**, made through the existing owed-restart path (`restart_owed`, v1.9.10) after the current
answer is handled and never in the middle of an install. The boot then decides. This is K1's
developer-mode precedent (a change of what may run restarts the orb), it needs no live unload
path, and a race between an install and a check-in always ends in the boot's verdict (hostile case
H12). Before the restart the orb writes a one-shot notice (§2.7) naming the app and why; the
first boot shows it once on the glass and clears it.

Cost at boot: one ECDSA P-256 verify per paid row (mbedTLS, software on the S3; the same call K1's
install check makes). With a typical 0 to 2 paid apps this is well under a second; the bench
measures it (B4).

### 2.6 Offline, and the clock

- An orb that cannot reach the site keeps running the paid apps whose licences it holds, for as
  long as it is offline. No expiry exists, and this is not a lockout.
- An orb unlinked on the site while offline keeps running them until it next talks to the site:
  the 401 then unlinks it, clears the holder, and the restart holds them.
- The orb never compares a licence with its own clock. No time sync, a wrong RTC or a skewed site
  clock change nothing.

### 2.7 Words (`main/net/words.en.json`, no em dash)

Held reasons are shown in the apps list's `held` cell, which is cut at 44 bytes, so each is ≤ 44:

| Key | Text |
|---|---|
| `orb.lic.held-no-link` | needs this orb linked to Orb Studio |
| `orb.lic.held-none` | waiting for its licence from Orb Studio |
| `orb.lic.held-other` | bought on another Orb Studio account |
| `orb.lic.held-withdrawn` | no longer owned on this orb's account |

Install refusals and Studio report sentences (≤ 120 bytes, the report cap):

| Key | Text |
|---|---|
| `orb.lic.no-link` | Paid apps run only on an orb linked to the Orb Studio account that bought them. |
| `orb.lic.none` | This orb has no licence for this app yet. Send it again from Orb Studio. |
| `orb.lic.bad` | The licence for this app did not check out. Send it again from Orb Studio. |
| `orb.lic.other-account` | This app was bought on another Orb Studio account. |
| `orb.lic.withdrawn` | This app is no longer owned on this orb's account. |
| `orb.lic.card-other-orb` | This app's file on the card was made for another orb. Send it again from Orb Studio. |
| `orb.lic.card-damaged` | This app's file on the card is damaged. Send it again from Orb Studio. |

The one-shot notice after a restart (title, body with `APPNAME`):

| Key | Text |
|---|---|
| `orb.lic.stopped-title` | App stopped |
| `orb.lic.stopped-account` | APPNAME stopped: this orb is no longer linked to the account that bought it. |
| `orb.lic.stopped-withdrawn` | APPNAME stopped: it is no longer owned on this orb's account. |

The K1 held reasons stay C strings as today (not M1f's to move). The apps list (`h_apps_list`)
adds `"paid":true` to a paid row; Orb Manager's hub decodes with unknown fields ignored, so it only
shows the held sentence it already shows (step F6 checks orbfake).

## 3. The card: encrypting a paid app's file

### 3.1 The key

    K_orb  = HMAC-SHA256(key = "gorb-os card key v1", msg = base MAC, 6 bytes)
    K_file = HMAC-SHA256(K_orb, "orbenc-v1\n" + slug + "\n" + salt)          (32 B, AES-256)
    kcv    = HMAC-SHA256(K_file, "kcv")[0:8]

- **Identity source: the factory base MAC**, `esp_read_mac(mac, ESP_MAC_BASE)`, the same value the
  claim sends as `hardwareId` (`orb_claim.c`). The firmware sets no custom base MAC, so this is the
  eFuse factory MAC. No chip change. It is visible on the network and the derivation is in this
  open repo: someone determined can decrypt a file, which the ruling accepts.
- HMAC is `orb_crypto`'s (`main/net/orb_crypto.h`, portable, already host-tested). `salt` is 16
  random bytes per file (`esp_fill_random`), so two versions never share a key and nonce.
- `kcv` lets the reader tell "made for another orb" (kcv mismatch) from "damaged" (kcv matches,
  a tag fails), so the words in §2.7 are true.

### 3.2 The file

Same name as today, `/sd/apps/<slug>.orbapp`, so every walk, delete, `.held` keep and dup rule
stays as it is; the first 8 bytes tell the two kinds apart (a container starts with its magic
word, never with `ORBENC01`).

    header  := magic "ORBENC01" (8)  ver:u8 (=1)  chunk_log2:u8 (=12)  reserved:u16 (=0)
               plain_len:u32  salt:u8[16]  nonce_prefix:u8[8]  kcv:u8[8]          (48 B)
    chunks  := for i in 0..n-1:  ct_i  tag_i:u8[16]
               n = ceil(plain_len / 4096); ct_i is 4096 B, the last one plain_len - 4096 (n-1)

- **Cipher: AES-256-GCM** per chunk (`mbedtls_gcm_*`, linked already for TLS; on the S3 the AES
  rounds run on the AES peripheral through IDF's port, GHASH in software). Nonce = `nonce_prefix
  || u32 big-endian i`. AAD = the 48-byte header `||` u8 `last` (1 for chunk n-1, else 0). The
  header is therefore bound to every chunk, a chunk cannot move, and the file cannot be cut short
  at a chunk boundary.
- The plaintext is the **whole signed file** as the site sent it (container and trailer), so K1's
  check and the seal hash run over exactly the bytes they run over today.
- `plain_len` 1 to `ORB_APP_UPLOAD_MAX`; the file's size must be exactly `48 + plain_len + 16 n`.
  Anything else, `ver` not 1, `chunk_log2` not 12, a reserved byte not 0: `orb.lic.card-damaged`.
- Overhead: 0.4 % plus 48 B.

### 3.3 One reader for both kinds

A new portable module, `main/sign/orb_cardenc.{c,h}` (mbedTLS GCM + `orb_crypto` HMAC, no IDF), and
its glue in `orb_app_install.c`, give every card reader of app files one interface:

    orb_cardfile_open(path, slug, &f)   -> plain or sealed, kcv checked
    orb_cardfile_pread(&f, off, dst, n) -> decrypts and authenticates the chunks it touches
    orb_cardfile_len(&f)                -> the plaintext length

`orb_sig_read_fn` already abstracts reads, so K1's check runs over it unchanged. The readers that
move to it: the install ladder (header, regions, whole-payload checksum, K1 check), the header-only
scan (`orb_app_scan.c`, which reads the first chunk only and authenticates it), the editor door
(`orb_app_editor_read`), the editor piece door (`orb_app_region_pread`) and the upload's
byte-identical duplicate test. A plain file goes through the same calls at no cost beyond one
branch. The editor region of a paid app is served decrypted to the paired LAN client as for a
free app (owner question Q6).

### 3.4 Writing it

The site sends plaintext over TLS (nothing changes in the download). Filing
(`orb_app_upload_end`) already re-opens and fully verifies the scratch `upload.part` before it
renames it. For a file whose K1 check answers paid, the rename becomes: encrypt `upload.part`
chunk by chunk into `<slug>.orbapp.enc` (sync, verify the first chunk decrypts), rename it over
`<slug>.orbapp`, then delete `upload.part`. A free file is renamed exactly as today.

The plaintext scratch exists on the card for the seconds the filing takes. A power cut in that
window leaves it, so the boot's card walk deletes any `upload.part` and `*.orbapp.enc` it finds
(both are names the install never selects).

### 3.5 Memory and time on the ESP32-S3

- **No new internal-RAM buffer.** Chunk buffers (4 KiB plaintext + 4 KiB + 16 ciphertext) are in
  PSRAM (`MALLOC_CAP_SPIRAM`), allocated per open and freed at close, as `wasm_row_load`'s module
  buffer is. The GCM context (~400 B) is heap, PSRAM through `CONFIG_MBEDTLS_CUSTOM_MEM_ALLOC`. Stack
  use stays under 512 B per call on the worker and studio tasks; `tools/stack_budget.py` (run by
  `check-sandbox`) pins it.
- **No new TLS session.** Licences and the holder ride the answers already fetched; the check-in
  answer grows by at most 16 x ~250 B inside its existing 8 KiB buffer. The OTA memory work
  (v1.9.14) is not touched.
- **Load path unchanged in cost**: the module is read from the internal `apps` partition, never the
  card, so no decryption happens at load. Only the licence verify is added (§2.5).
- **Install**: the card is read twice already (checksum pass, copy pass); both now decrypt. AES-GCM
  at the S3's rates is far faster than the SD card, so the bench expects under 10 % added time on a
  100 KB app and measures it (B3). The filing's encrypt-copy adds one card read and write of the
  file (≤ ~2.5 MiB with an editor region).

## 4. Interactions

- **K1 signatures.** The trailer format, roles, key list and the four verdicts are unchanged; §1.1
  adds the paid message for app-role records. `TAMPERED` and `DAMAGED` are refused as ever.
- **Developer mode** does not lift the licence check: a paid-signed app without a good licence is
  held with developer mode on. An unsigned app is never paid (it has no paid signature), so a
  developer's own unsigned build runs under developer mode as any unsigned app does. (Someone who
  decrypts a paid file, strips its trailer and runs it in developer mode gets around M1f; that is
  past casual, and the DEV badge stays on the glass: risk R5.)
- **Legacy slots** (installed before K1) and `OSEAL1` rows are free by construction.
- **The app's own developer** is entitled on the site (owner and joint payees count as having it),
  so their orbs get licences like a buyer's.
- **Orb Manager** never receives paid apps (D10: no download door, no shelf entry, release-role
  records are never paid). If someone side-loads a paid-signed file over LAN, the install refuses it
  without a licence for the orb's holder, and an Orb Manager-only orb has none. Orb Manager needs no
  change beyond orbfake learning the `paid` field and the new held sentences (F6).
- **The site's delivery and report flow.** The only new orb-to-site word is `licence` in `fetch`
  (§1.3), added to the site's `FETCH_KINDS` first. Licence refusals come back as the existing free
  `sentence` of a work or update report. The site's report parser needs nothing new.
- **Seed (B8).** The clock is free; the seed path is unchanged.

## 5. Hostile cases (acceptance; each a host test unless marked bench)

| # | Case | Expected |
|---|---|---|
| H1 | Licence for another account (holder differs) | install refused `orb.lic.other-account`; at boot held `held-other` |
| H2 | Another orb's encrypted file copied onto this card | kcv mismatch: install refused `orb.lic.card-other-orb`; the scan lists it as not installable; nothing decrypted; the file is kept |
| H3 | Licence with one flipped byte (any field) | `tampered`: not stored; the work item is reported with `orb.lic.bad`; nothing fetched |
| H4 | Licence signed by an untrusted key, or by a release-role key | `untrusted`: as H3 |
| H5 | ~~Expired subscription past grace~~ | withdrawn by the 2026-11-29 correction: licences have no expiry |
| H6 | Clock skew, no SNTP, RTC at 1970 | no effect: the orb never compares licence times with its clock |
| H7 | Licence for a different app | slug mismatch: refused `orb.lic.bad`, not used for the other slug |
| H7b | Licence from an older version's purchase on a newer version | accepted: a licence names no version (D3) |
| H8 | Truncated, oversized, trailing bytes, bad base64url, `ver` 2, `kind` 2 | refused before any verify; the answer's other parts stand |
| H9 | Replay of the old licence after a refund (re-sent by a stale answer, or restored) | after the `null` the watermark refuses any licence with `issued <=` it; a re-purchase (newer `issued`) passes |
| H10 | Unlinked orb (401, or never linked) | holder cleared; paid apps held `held-no-link` after one restart; free apps run |
| H11 | Developer mode on | paid-signed app without a good licence still held; unsigned apps behave as K1 says |
| H12 | Free app with a stray licence | licence stored or ignored, never consulted: the app runs as free; no `OSEAL2` |
| H13 | Concurrent install (LAN, worker task) and check-in withdrawal (studio task) | the `orb.lic` store is one mutex; whichever order, the armed restart's boot verdict is the outcome: held if withdrawn |
| H14 | Paid-signed app on a pre-M1f firmware | `TAMPERED`, refused (host: the v1 verifier over the paid vector) |
| H15 | Paid app copied as plaintext (taken from the site door or decrypted) onto another orb | installs only with a licence for that orb's holder; else refused |
| H16 | `OSEAL2` read by K1's old parser; `OSEAL2` with flags 2 | damaged seal, row held; never runs |
| H17 | Encrypted file truncated at a chunk boundary, chunk swapped, header `plain_len` edited | `orb.lic.card-damaged` |
| H18 | Holder in an answer malformed or twice | dropped / `A_BAD`; stored holder unchanged |
| H19 | Power cut between holder erase and holder write; during the encrypt-copy | no holder (held until next answer); `upload.part` / `.enc` removed at boot, the old card file intact |
| H20 | 17th licence | refused `full`, logged; existing licences intact |
| H21 | Site sends `licences` naming a slug the orb does not hold | stored (cap permitting) or ignored; nothing else changes |
| H22 | Firmware rollback with paid apps installed (bench) | old firmware holds paid rows (damaged seal), runs free rows, boots |

## 6. Risks

- **R1 Deploy order: a binding rule (orchestrator, 2026-11-29).** Firmware that sends
  `fetch:["app","firmware","licence"]` to a site without M1f gets its session refused 400.
  **The site half is deployed to the beta and is live before any firmware that sends `licence`
  ships, and the firmware release (v1.9.15) says so in its notes.** Beta carries it before the
  bench.
- **R2 Free-signed copies.** A version delivered free-signed (before its price, or while paid apps
  are not public, M1c §1) runs free forever on the orbs that have it. Only paid-signed deliveries are
  protected. Accepted as the cost of signing per delivery rather than per version.
- **R3 The holder is unsigned** (TLS-only). A TLS-faking proxy could name any holder. Past casual.
- **R4 Plaintext in internal flash.** The installed slot is plaintext; `esptool read_flash` gets it.
  Past casual, accepted by the ruling (no flash encryption).
- **R5 Developer mode + decrypted, stripped file** runs as an unsigned app. Past casual.
- **R6 ECDSA verify time** at boot and on each licence received (software P-256 on the S3). Measured
  in B4; if it is over ~300 ms per licence, verify at receipt only and keep a CRC-sealed verdict.
- **R7 Seal v2** is a format change in K1's most careful code; the host suite's mutations cover it.

## 7. Which release

**After v1.9.14, in the first release cut from `main` after it (v1.9.15).** v1.9.14 is a
stabilisation line (the OTA memory fix and the wake channel) already merged forward from v1.9.13;
M1f changes K1's install, seal and signature check and adds card encryption, which needs its own
bench. Nothing waits on it: D12 keeps paid apps private until this firmware ships, and the site half
can go to beta beside v1.9.14 because old orbs ignore every new key. M1f branches from `main` and
merges to `main`; v1.9.15 is cut from `main` once v1.9.14 has merged back.

**R1 in the release notes.** `docs/releases/v1.9.15.md` (written by hand at release, RELEASING.md)
carries, for whoever publishes it: "This firmware tells Orb Studio it checks paid-app licences.
Publish it only after the Orb Studio site that knows this (M1f, site half) is live on the beta and
on the public site: an older site refuses this firmware's Studio sessions." The publisher checks
the beta and the live site's `FETCH_KINDS` holds `licence` before approving the release.

## 8. Steps (gorb-os)

Each step: its files, its tests, its acceptance command. Every host suite added runs with
`--mutations` (the repo's style: each guard deleted or inverted must fail the suite).

| Step | What | Files | Tests and acceptance |
|---|---|---|---|
| F1 | Paid message: verifier and signer, vectors | `main/sign/orb_sig.{c,h}` (paid flag on `orb_sig_app_check`), `tools/orbsign.py` (`sign-app --paid`, `sign-licence`), `docs/signing.md` §3 + new §6 (licence), `tests/fixtures/m1f/` (paid app, licence good/tampered/untrusted/release-role/short/long/ver2, holder vectors) | `tools/host_sig_test.py --mutations` grows H3, H4, H8, H14; `python3 tools/orbsign.py --self-test` |
| F2 | Licence parse/verify and the load decision (pure) | `main/sign/orb_licence.{c,h}` | new `tools/host_licence_test.py --mutations`: H1, H3, H4, H6, H7, H7b, H8, H9, H12, H20 |
| F3 | Card encryption (pure) and the reader | `main/sign/orb_cardenc.{c,h}` | new `tools/host_cardenc_test.py --mutations`: round trip, H2, H17, kcv, AAD, last-chunk flag, sizes 1 / 4096 / 4097 / max, vectors in `tests/fixtures/m1f/` |
| F4 | Seal v2, install and boot rule, filing encrypt, boot sweep | `main/app/orb_app_seal.{c,h}`, `main/app/orb_app_install.c`, `main/app/orb_app_scan.c`, `main/app/orb_app_licence.{c,h}` (NVS `orb.lic`, the mutex, holder, watermarks), `main/CMakeLists.txt` | `tools/host_orbapp_install_test.py --mutations` (OSEAL2 pack/parse, H16, boot rule with licence, H10, H11, H13 ordering lint), `host_orbapp_scan_test.py` |
| F5 | Studio: `holder`, `licences`, item `licence`, `fetch` word, restart and notice | `main/net/orb_studio_core.{c,h}`, `main/net/orb_studio.c`, `main/net/orb_claim.c` (clear on claim), `main/net/words.en.json` | `tools/host_studio_test.py --mutations`: readers (H18, H21, malformed licences), session body `fetch`, H10 path, word lengths ≤ 44 / ≤ 120 |
| F6 | Apps list `paid`, Orb Manager's orbfake | `main/net/orb_net.c` (`h_apps_list`), `tools/orb-manager/internal/orbfake/apps.go` + test | `make -C tools/orb-manager check` |
| Gate | whole slice | | `/home/greg/scratch/claude/9f5a7c33-a46b-4541-9997-de4f8b01f5d2/gates/fw-make.sh <worktree> make check-sandbox` (firmware build + `stack_budget.py` + every host suite) |

As built, the suites that hold each step: F1 `host_sig_test.py` (paid cases, both checkers);
F2 `host_licence_test.py --mutations` (parse, verify, rule, put decision, watermark, NVS key, the
word mirror, vectors); F3 `host_cardenc_test.py --mutations` (against a Python AES-GCM twin);
F4 `host_app_seal_test.py --mutations` (OSEAL2), `host_orbapp_scan_test.py` and
`host_app_install_answer_test.py --mutations` (the lifted ladder with the card layer in it);
F5 `host_studio_test.py --mutations` (holder, licences, item licence, the fetch word),
`host_claim_test.py --mutations`, `host_err_words_test.py --mutations`; F6 orbfake's go tests.

Cross-repo vectors: `tests/fixtures/m1f/` is written by `orbsign.py` with the TEST-ONLY app key
(`tests/fixtures/keys/TEST-ONLY-*`) and checked byte for byte by the site's tests (orb-os-net §S6).

## 9. Bench (greg; only what automation cannot prove)

On beta (test.theorb.studio with the site half, paid apps visible to the admin account only),
a spare orb flashed with the M1f build signed by the release keys, test app key on the site.

1. Buy a test-priced app as the admin account (Stripe test card), send it to the orb: it asks,
   installs and runs. The apps list shows `paid`. Pull the card: `<slug>.orbapp` starts `ORBENC01`.
2. Put that card file on a second orb's card: the /apps page refuses it "made for another orb".
3. Time an install of the same app free vs paid (step 1 vs the free-signed twin): under 10 % apart.
4. Reboot with two paid apps: note the boot time against a build without them (R6).
5. Refund in the 14 days on the site, wait for (or force) the check-in: the orb restarts once, the
   notice says the app is no longer owned, the app is listed held. Buy again: it runs again.
6. Release the orb from the account on the site: next contact, one restart, paid app held
   "needs this orb linked", free apps run.
7. Flash v1.9.14 back over the cable: it boots, free apps run, the paid app is held (damaged seal).

## 10. What M1f does not do

No expiry, no subscriptions, no trials, no per-orb limit (D13), no eFuse or flash encryption, no
encryption of free apps, no change to the internal `apps` partition's contents, no new TLS call,
no licence for themes or for system-level services (storage, remote access: time-limited
purchases that are not app licences and are out of scope).

## Owner questions (picks marked; the build goes ahead on the picks)

1. **Stopping a running paid app when its licence goes**: (a) **picked:** one restart, then the
   boot holds it, with a one-shot notice (K1's developer-mode precedent, no unload path to get
   wrong); (b) unload it live without a restart.
2. **Where the licence lives**: (a) **picked:** NVS `orb.lic` (erased by factory reset, atomic, not
   on the card that gets copied); (b) a `.orblic` file beside the app on the card.
3. **Key source for the card**: (a) **picked:** the factory base MAC, as the ruling says ("derived
   from the orb's own identity"); (b) a random secret made at first boot and kept in NVS (a factory
   reset would then also make old card files unreadable).
4. **Offline orbs**: (a) **picked:** a paid app keeps running offline for as long as the orb is
   offline (no expiry, not a lockout); (b) hold paid apps after N days without contact.
5. **Free-signed copies of a now-paid app** (R2): (a) **picked:** they keep running free; (b) the
   site withdraws them (needs a licence for every app ever priced, and breaks honest free users).
6. **A paid app's editor region over LAN**: (a) **picked:** served decrypted to the paired client
   like a free app's (the owner is at their own orb); (b) refused for paid apps.
7. **The expiry field**: (a) **picked:** dropped entirely; `ver` and `kind` leave room for a later
   format; (b) reserved and always absent.
8. **Release line**: (a) **picked:** after v1.9.14 (v1.9.15 from `main`); (b) in v1.9.14.
