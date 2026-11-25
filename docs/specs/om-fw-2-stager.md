# OM F2: one firmware stager with two callers (the LAN door and the site)

## Goal

Slice OM firmware step 2 of `docs/specs/om-fw-design.md` (§4 F-D2 F-D3, §5 F5 F6): the K1-2 signed-only order that today lives inside `h_ota_body` (`main/net/orb_net.c`) moves into one module with a push API and a policy, so the studio can stage a firmware it downloads from the site through exactly the same version check, slot handling, signature check and boot commit as `POST /api/v1/ota`. `h_ota` becomes a caller with byte-identical behaviour. No studio code calls the stager yet (F3 does).

## Read first

- `docs/specs/om-fw-design.md` §4, §5.
- `docs/signing.md` §2 (firmware images, the orb's check) and §5 (the version order).
- `main/net/orb_net.c` from the comment block "OTA: upload an app image over the LAN" (~line 6110) through `h_ota` (~6565): `ota_reject`, `ota_too_large_body`, `ota_confirm_words`, the readers `ota_mem_read`/`ota_part_read`, `h_ota_body`, `h_ota`, `s_ota_busy`.
- `main/sign/orb_sig.h` (`orb_sig_fw_version`, `orb_sig_fw_check`), the version order (`orb_version_order`, `orb_version_cmp`), `orb_confirm_ask`, `orb_sigstore_downlog`.
- The tests that pin the ladder today: `tools/host_confirm_test.py` (the `h_ota_body` order lints, `ota_too_large_body` compiled alone), `tools/host_auth_gate_test.py` (`"h_ota_body": r"ota_reject\("`), `tools/host_err_words_test.py` (`"h_ota_body": "POST /api/v1/ota"`), `tools/host_switch_heal_test.py` (the `orb_io_heavy_begin/end` bracket in `h_ota`), `tools/host_heap_test.py`, `tools/host_menu_test.py`.

## Files owned

- create: `main/net/orb_ota_stage.c`, `main/net/orb_ota_stage.h` — the stager.
- create: `main/net/orb_ota_policy.c`, `main/net/orb_ota_policy.h` — the pure decision (no IDF include).
- modify: `main/net/orb_net.c` — `h_ota_body` becomes a receive loop over the stager; the moved code leaves.
- modify: `main/CMakeLists.txt` — the two new sources.
- modify: `tools/host_confirm_test.py`, `tools/host_auth_gate_test.py`, `tools/host_err_words_test.py`, `tools/host_switch_heal_test.py`, `tools/host_heap_test.py`, `tools/host_menu_test.py` — retarget every lint that reads the moved code to where it now lives (only those that read it; each keeps its check and its mutant).
- create: `tools/host_ota_stage_test.py` — the policy's host test and the stager's lints.
- modify: `main/net/words.en.json` — the five `orb.link.ota-*` entries.

## Contract

`main/net/orb_ota_policy.h` (pure, host-compiled):

```c
typedef enum { ORB_OTA_LAN = 0, ORB_OTA_SITE = 1 } orb_ota_policy_t;
typedef enum { ORB_OTA_ALLOW = 0, ORB_OTA_ASK_KNOB, ORB_OTA_REFUSE_SAME, ORB_OTA_REFUSE_NOT_NEWER } orb_ota_decision_t;
/** ord is orb_version_order(running, incoming). LAN: NEWER allow, SAME refuse-same, else ask the knob
 *  (today's rule). SITE: NEWER allow, SAME refuse-same, everything else refuse-not-newer (no knob). */
orb_ota_decision_t orb_ota_policy_decide(orb_ota_policy_t p, int ord);
```

`main/net/orb_ota_stage.h`:

```c
typedef struct orb_ota_stage orb_ota_stage_t;   /* opaque; one at a time (the s_ota_busy rule moves here) */
/** Claim the stager. SITE: want_version (the offered stamp) and want_sha (64 hex of the whole file)
 *  must be given and are enforced; LAN: both NULL. ESP_ERR_INVALID_STATE when busy. */
esp_err_t orb_ota_stage_begin(orb_ota_stage_t **out, size_t clen, orb_ota_policy_t p,
                              const char *want_version, const char *want_sha);
/** Bytes in order. The first chunk (up to OTA_CHUNK) is buffered until the version can be read; then
 *  the size check, the version, the policy (and, LAN only, the knob), then esp_ota_begin and writes.
 *  ESP_OK to go on; anything else is a refusal (the stage is aborted, the slot's first sector erased
 *  when anything was written). */
esp_err_t orb_ota_stage_feed(orb_ota_stage_t *s, const void *buf, size_t n);
/** All clen bytes fed: esp_ota_end, the signature check (orb_sig_fw_check), SITE: the whole-file
 *  sha256 equals want_sha and the image's version equals want_version, then
 *  esp_ota_set_boot_partition. On any refusal the slot's first sector is erased and the boot
 *  partition is not touched. Releases the stager. */
esp_err_t orb_ota_stage_finish(orb_ota_stage_t *s);
/** Give up (a broken download): erase what was written, release the stager. */
void orb_ota_stage_abort(orb_ota_stage_t *s);
/** The refusal's answer for the LAN door (status + the same JSON bodies as today) and, for SITE,
 *  a short report sentence (≤ 120 bytes, printable ASCII). Valid until the next begin. */
int         orb_ota_stage_http_status(const orb_ota_stage_t *s);
const char *orb_ota_stage_json(const orb_ota_stage_t *s);
const char *orb_ota_stage_why(const orb_ota_stage_t *s);
```

SITE refusal sentences (verbatim, lower case, the report's style): `"not newer than the running firmware"`, `"the image is not the version offered"`, `"the download is damaged"` (sha256 or length), `"not signed by a release key this orb trusts"` (the signature check's existing word), `"too large for this orb's update slot"`. These are report sentences sent to the site (the site shows them as the orb's words); they live in the C table and in `main/net/words.en.json` as `orb.link.ota-not-newer`, `orb.link.ota-not-offered`, `orb.link.ota-damaged`, `orb.link.ota-unsigned`, `orb.link.ota-too-large`, held byte for byte by `tools/host_ota_stage_test.py`.

## Behaviour and edge cases

- **LAN is unchanged, byte for byte:** every status, JSON body, knob card, log line and the downgrade audit (`orb_sigstore_downlog`) of `POST /api/v1/ota` stay what they are. The existing tests prove it once retargeted.
- **SITE never asks the knob** and never calls `orb_confirm_ask` (the glue confirms before downloading — F3). A SITE stage whose `want_version` does not parse, or whose decision is not ALLOW, refuses before `esp_ota_begin` (nothing erased, nothing written).
- **SITE sha256** is computed over every fed byte; a mismatch at finish refuses after the signature check fails or passes — either way the boot partition is untouched.
- The stager owns the "one upload at a time" flag; a LAN upload while a SITE stage runs answers the same busy JSON as today's second upload.
- The `orb_io_heavy_begin/end` bracket stays with the callers (`h_ota` keeps it; F3's caller adds its own).

## Acceptance criteria

1. `python3 tools/host_ota_stage_test.py` → rc 0: the decision table for both policies across NEWER, SAME, OLDER, REBUILD and UNPARSABLE; lints that `orb_ota_stage.c` reads the version before `esp_ota_begin`, checks the signature after `esp_ota_end` and before `esp_ota_set_boot_partition`, erases on every refusal path after a write, never calls `orb_confirm_ask` for `ORB_OTA_SITE`, and that `orb_net.c` no longer calls `esp_ota_begin`, `esp_ota_set_boot_partition` or `orb_sig_fw_check`; the five SITE sentences equal their word-file entries. `--mutations` catches a mutant of each.
2. `python3 tools/host_confirm_test.py && python3 tools/host_confirm_test.py --mutations` → rc 0 (retargeted, every check kept).
3. `make check-sandbox` → green apart from its named skips (the IDF build included).

## Out of scope

- Any studio glue (F3); the settings page (F4); the hub (`tools/orb-manager`).
- Changing any LAN OTA answer, knob wording, or the signature format.
- Do not modify: `main/sign/**`, `main/net/orb_studio*.c`, `main/net/orb_studio*.h`.

## Notes

- Moving a lint's target is not weakening it: each retargeted check must read the same facts in the new file and its mutant must still be caught. Deleting a check is not allowed; if one cannot be expressed against the new layout, stop and ask under QUESTIONS.
- If you need a tool or library the image lacks, stop and ask under QUESTIONS; never vendor or download it at runtime as a workaround.
