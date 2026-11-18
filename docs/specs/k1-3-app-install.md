# k1-3: app installs — the signature check, the slot seal, the boot rule, the version order

## Goal

Slice K1, step 3 of 6. Every app install (card file or memory, LAN or menu) checks the
`.orbapp`'s signature trailer with k1-1's `orb_sig_app_check` before the first erase, and
records the result as a **seal** in the slot (`docs/specs/k1-design.md`, "The slot seal").
At boot an app loads only with a seal that allows it (or as a pre-K1 legacy app); a card-tier
app's code is checked against the seal's hash when it is read. A LAN install of the identical
version is refused and an older one waits for the knob (k1-2's confirm ask).

## Read first

- `docs/signing.md` §3 and §5; `docs/specs/k1-design.md` decisions 4, 5, 7, "The slot seal".
- `main/sign/orb_sig.h`, `main/sign/orb_version.h`, `main/sign/orb_sigstore.h`,
  `main/app/orb_confirm.h` (k1-1, k1-2).
- `main/app/orb_app_install.h` (whole) and `main/app/orb_app_install.c`: `appsrc_t`/`src_read`
  (281–310), `read_and_check_header` (326), `open_verified_stem` (471), `install_ladder` (674 —
  erase, copy, `verify_slot_geom`, `write_slot_header` last), `orb_app_install` (830),
  `orb_app_install_image` (864), the worker behind `orb_app_install_post` (~900–1040),
  `orb_app_install_resolve_boot` (1040; it runs on the main task with a 3.5 KB stack — no big
  stack buffers), `wasm_row_load` (1200) and `orb_app_install_load_row` (1257).
- `main/app/orb_app.h` — `orb_app_t` (`installed`, `failed`, …) and the refused-at-boot
  mechanism (~389, ~458): a row that is listed but never run, with its reason.
- `main/net/orb_net.c` `h_apps_list` (~7049) — the installed rows' JSON and its buffer sizing
  comment; `h_apps_install` (~7206).
- `main/app/orb_app_manifest.h` — `orbapp_hdr_t` (`slug`, `version`, the code triple).
- `tools/host_orbapp_install_test.py` — what it lifts and lints in `orb_app_install.c`
  (`install_decide`, the device-only ordering); it must keep passing, extended, not weakened.

## Files owned

- modify: `main/app/orb_app_install.c`, `main/app/orb_app_install.h` — check, seal, boot rule, version order
- modify: `main/app/orb_app.c`, `main/app/orb_app.h` — the row's signature state and held reason
- modify: `main/sign/orb_sigstore.c`, `main/sign/orb_sigstore.h` — `devmode` read, the legacy list
- create: `main/app/orb_app_seal.h`, `main/app/orb_app_seal.c` — the seal's pack/parse (pure, host-tested)
- modify: `main/net/orb_net.c` — `h_apps_list` only: the new row fields
- modify: `main/CMakeLists.txt` — the new source
- modify: `ORB_APP_UPLOAD_MAX` in `main/app/orb_app_install.h` — grow by the largest trailer (4 RSA records)
- modify: `tools/host_orbapp_install_test.py` — the new structure lints
- create: `tools/host_app_seal_test.py` — the seal and the boot rule as pure functions

## Contract

### The check (every source, one place in the shared ladder)

After the header ladder accepted the body's header and before anything is erased:
`orb_sig_app_check(reader over the source, file_len = the file's / image's full length,
h->slug, h->version, orb_trusted_keys, orb_trusted_keys_n, &v)`. The card source gets its length
from the open fd (`fstat` or `lseek` end), under the same card lock the copy holds.

| verdict | installs as | otherwise refused with |
|---|---|---|
| `OK` | seal `SIGNED` (v.role, v.key_id) | |
| `UNSIGNED`, developer mode on | seal `UNSIGNED_DEV` | |
| `UNSIGNED`, developer mode off | | `this app is not signed by a key this orb trusts; turn on developer mode in Settings to install it` |
| `DAMAGED` | | `the app's signature block is damaged: <why>` |
| `TAMPERED` | | `the app's signature does not match it: <why>` |
| `IO`, `NOMEM` | | the existing read-failure sentences |

The code region the installer copies is hashed (SHA-256, mbedTLS) during the check pass; the
seal stores it. Refusals leave the slot exactly as today's refusals do (nothing erased).

### The seal (`orb_app_seal.h`, layout in k1-design)

```c
#define ORB_SEAL_OFF   0x800u   /* inside the slot's header sector */
#define ORB_SEAL_BYTES 92u
typedef enum { ORB_SEAL_NONE = 0, ORB_SEAL_SIGNED = 1, ORB_SEAL_UNSIGNED_DEV = 2, ORB_SEAL_DAMAGED = 99 } orb_seal_state_t;
typedef struct { orb_seal_state_t state; uint32_t role; uint8_t key_id[32]; uint8_t code_sha256[32]; uint32_t hdr_crc; } orb_seal_t;
void orb_seal_pack(const orb_seal_t *s, uint8_t out[ORB_SEAL_BYTES], uint32_t (*crc32)(uint32_t, const uint8_t *, size_t));
orb_seal_state_t orb_seal_parse(const uint8_t in[ORB_SEAL_BYTES], orb_seal_t *s, uint32_t (*crc32)(uint32_t, const uint8_t *, size_t));
/* all 0xFF -> NONE; bad magic/crc/state/role -> DAMAGED */

typedef enum { ORB_LOAD_YES = 1, ORB_LOAD_HELD_DEV, ORB_LOAD_HELD_NOCHECK, ORB_LOAD_HELD_DAMAGED, ORB_LOAD_HELD_STALE } orb_load_rule_t;
/* stale: the seal's hdr_crc is not the slot header's */
orb_load_rule_t orb_seal_load_rule(orb_seal_state_t st, const orb_seal_t *s, uint32_t slot_hdr_crc,
                                   bool devmode, bool on_legacy_list);
const char *orb_seal_held_reason(orb_load_rule_t r);
/* "needs developer mode", "no recorded signature check", "damaged seal", "seal does not match the app" */
```
`install_ladder` writes the seal at `slot_base + ORB_SEAL_OFF` after `verify_slot_geom` and
**before** `write_slot_header` (the header stays last, D9), and reads it back and compares
before writing the header.

### Boot (`orb_app_install_resolve_boot`)

- First boot of this firmware (`orb.sig` key `legdone` absent): every slot whose header parses
  and whose seal is `NONE` goes on the legacy list (blob `legacy`: version byte, up to 8 entries
  of slot u8 + hdr_crc u32), then `legdone` = 1. Never again, even if the list is empty.
- Each parsed slot: read the seal, `orb_seal_load_rule(...)`. `ORB_LOAD_YES` resolves as today;
  any held rule registers the row as refused at boot with `held: <reason>` (listed, never run,
  its grants and settings untouched, not walkable) — through the existing refused-at-boot
  mechanism, not a new parallel one.
- A row resolved with a seal keeps its seal state and role on the row (`orb_app_t` gains
  `uint8_t sig_state` = signed|dev|legacy and `uint8_t sig_role`).
- An uninstall erases the slot as today (the seal goes with the header sector) and drops a
  legacy entry for that slot.

### Card-tier code

Where a row's code is read from the card at load (`wasm_row_load` or wherever the card-tier
path reads it), hash it as it is read; on a seal with a non-zero `code_sha256` that does not
match, refuse the load with `the app's code on the card changed since it was installed`.
Legacy rows (no seal) load as today.

### Version order on LAN installs

The job `orb_app_install_post` queues is a LAN install; `orb_app_install` (the menu) and
`orb_app_install_image` are not. For a LAN install whose slug already has a slot:
`orb_version_order(installed_version, incoming_version)`:
- `IDENTICAL` → refused `<title> <v> is already installed` (nothing erased);
- `ASK` → `orb_confirm_ask("OLDER APP", "Install <title> <to> over <from>? Press the knob to allow. Turn it to cancel.", ORB_CONFIRM_WAIT_MS)` (same title/body variants as k1-2 for the same-release and unparseable cases, with `app` in place of `firmware`); YES →
  `orb_sigstore_downlog("app", "<slug> <from>", "<slug> <to>")` (truncated to the field) and install;
  NO/TIMEOUT → `the older version was not allowed on the orb`; BUSY → `another question is on the orb's glass; try again`;
- `NEWER` → install.
The ask happens on the install worker task, after the signature check and before any erase.

### `orb_sigstore` additions

```c
bool orb_sigstore_devmode(void);   /* NVS orb.sig "devmode" u8; absent/unreadable = false */
int  orb_sigstore_legacy_load(uint8_t slots[8], uint32_t crcs[8]);   /* count, 0 if none */
esp_err_t orb_sigstore_legacy_capture(const uint8_t *slots, const uint32_t *crcs, int n);  /* also sets legdone */
bool orb_sigstore_legacy_done(void);
esp_err_t orb_sigstore_legacy_drop(uint8_t slot);
```

### `GET /api/v1/apps` installed rows

Add `"sig":"signed"|"dev"|"legacy"|"held"`, `"sig_role":"release"|"app"` (signed rows only),
`"held":"<reason>"` (held rows only), and — where a row does not carry it yet — `"version"`: the
slot header's own version string, JSON-escaped (Orb Manager's server applies the version order
to it in k1-6). Compiled-in rows (no slot) carry `"sig":"builtin"`. Re-measure the response frame as the handler's comment
asks (eight rows at the longest fields) and resize it with the measurement in the comment.

## Behaviour and edge cases (each in a host test or a structural lint)

- Signed by app-a / app-b / release-a → installs, seal `SIGNED` with that role and key id.
- Unsigned, untrusted key → refused with dev mode off, `UNSIGNED_DEV` with it on.
- Damaged trailer, tampered body, a signature over another slug or version → refused, dev mode
  or not; nothing erased.
- Next key: app-b-signed with only app-a trusted → unsigned (dev-mode rule).
- Seal: all `0xFF` → NONE; one flipped bit anywhere → DAMAGED; state 3, role 7 → DAMAGED; a seal
  whose `hdr_crc` is another header's → `HELD_STALE`.
- Load rule table, all combinations of state × devmode × legacy (host test enumerates them).
- Legacy capture runs once: a second boot with a new sealless slot does not add it.
- The identical LAN reinstall is refused before the signature work; a menu reinstall is not.

## Acceptance criteria

1. `python3 tools/host_app_seal_test.py` → 0 failed (pack/parse round trip, every damage, the
   full load-rule table, the reasons' exact words).
2. `python3 tools/host_orbapp_install_test.py` → 0 failed, with new lints proving: the check is
   called in the shared ladder (both sources) before the first `esp_partition_erase_range`; the
   seal write sits after `verify_slot_geom` and before `write_slot_header`; `orb_confirm_ask` is
   reached only on the LAN path; `resolve_boot` calls the load rule for every parsed slot.
3. `bash docs/specs/k1-idf-build.sh` → ok.
4. `bash docs/specs/k1-gate.sh` → green.

## Out of scope

- Turning developer mode on or off, the DEV badge, status fields (k1-4). Orb Manager (k1-6).
- Do not change `install_decide`'s verdicts, the header format, the `sig` word rule, or any
  other handler in `orb_net.c`.
