# k1-2: firmware over Wi-Fi — signed images only, one version order, the knob confirm card

## Goal

Slice K1, step 2 of 6. `POST /api/v1/ota` installs only firmware signed by a release key the
orb trusts (k1-1's `orb_sig_fw_check` against the compiled-in list), refuses the identical
version, and holds an older (or not-provably-newer) one until the owner presses the physical
knob on a confirm card. A refused image never becomes bootable and the running firmware is
untouched. The build gains ESP-IDF's signed-app format without secure boot; the cable still
flashes anything.

## Read first

- `docs/signing.md` §2 and §5 (binding), `docs/specs/k1-design.md` decisions 1, 7, 8, 10.
- `main/sign/orb_sig.h`, `main/sign/orb_version.h`, `main/sign/orb_trusted_keys.h` (k1-1).
- `main/net/orb_net.c` 4500–4715: `ota_reject`, `h_ota_body`, `h_ota` — the staging flow this
  step changes; `NET_NVS_PARTITION` (line ~116, `"storage"`).
- `main/input/input_router.c` `poll_timer_cb` (~452–530): the physical knob values, the
  injection fold, and where `orb_app_share_gate` is called.
- `main/app/orb_app.c` ~1319 `orb_app_share_gate`, `main/app/orb_app.h` ~581 — the pass-through
  pattern from the router to the menu.
- `main/menu/menu_view.c`: the page enum (84–103; new pages go **just before `PG_N`**), the
  share card (`menu_view_share_gate`, ~1700–1800) — the pattern for a card forced over any page
  that claims the knob and paints on the edge — and the page table (~2667).
- `sdkconfig.defaults` (the comment style; the rollback block ~150–165).
- `tools/host_orbapp_install_test.py` (how a host suite lifts firmware C and lints structure).

## Files owned

- modify: `sdkconfig.defaults` — the signed-apps block
- create: `main/app/orb_confirm.h`, `main/app/orb_confirm.c` — the blocking ask (FreeRTOS glue)
- create: `main/app/orb_confirm_core.c` — the pure state machine (no ESP-IDF include)
- create: `main/sign/orb_sigstore.h`, `main/sign/orb_sigstore.c` — NVS namespace `orb.sig`: the downgrade log
- modify: `main/app/orb_app.c`, `main/app/orb_app.h` — `orb_app_confirm_gate` pass-through
- modify: `main/menu/menu_view.c`, `main/menu/menu_view.h` — the confirm card (`PG_CONFIRM`) and `menu_view_confirm_gate`
- modify: `main/input/input_router.c` — latch the physical values, call the gate
- modify: `main/net/orb_net.c` — `h_ota_body` only (and the static helpers it needs)
- modify: `main/main.c` — print the downgrade log once at boot (one call)
- modify: `main/CMakeLists.txt` — the new sources
- create: `tools/host_confirm_test.py` — the state machine + the router/OTA structure lints

## Contract

### sdkconfig.defaults

    CONFIG_SECURE_SIGNED_APPS_NO_SECURE_BOOT=y
    CONFIG_SECURE_SIGNED_APPS_RSA_SCHEME=y
    # CONFIG_SECURE_SIGNED_ON_UPDATE_NO_SECURE_BOOT is not set
    # CONFIG_SECURE_BOOT_BUILD_SIGNED_BINARIES is not set

with a comment block saying why (decision 1, no secure boot / no eFuse / no flash encryption,
the cable flashes anything, signing is a release step, `docs/signing.md`). The generated
`sdkconfig` must also show `# CONFIG_SECURE_BOOT is not set` and no
`CONFIG_SECURE_FLASH_ENC_ENABLED=y`. If IDF refuses this combination, stop and report
`blocked` with its message — do not enable secure boot or the on-update check.

### The confirm ask (`main/app/orb_confirm.h`)

```c
typedef enum { ORB_CONFIRM_YES = 1, ORB_CONFIRM_NO, ORB_CONFIRM_TIMEOUT, ORB_CONFIRM_BUSY } orb_confirm_t;
#define ORB_CONFIRM_WAIT_MS 60000
/* Blocks the CALLING task (never the LVGL task: returns ORB_CONFIRM_BUSY if called from it)
 * until the physical knob answers or timeout_ms passes. One ask at a time: a second caller
 * gets ORB_CONFIRM_BUSY at once. title <= 15 chars, body <= 160 chars, ASCII; copied. */
orb_confirm_t orb_confirm_ask(const char *title, const char *body, uint32_t timeout_ms);
/* LVGL task side, for the menu's card: */
bool orb_confirm_pending(const char **title, const char **body, uint32_t *left_ms);
void orb_confirm_answer(bool yes);   /* from the card; no-op when nothing is pending */
```
The core (`orb_confirm_core.c`, pure, host-tested) holds the state: idle → pending(deadline)
→ answered(yes|no) | timed out → idle; an answer after the deadline is ignored; a second ask
while pending is busy; the deadline uses a monotonic microsecond clock passed in.

### The card (`menu_view.c`)

- `bool menu_view_confirm_gate(int32_t delta, bool press, bool lpress)`, reached through
  `orb_app_confirm_gate` like the share gate. While `orb_confirm_pending(...)`: it forces page
  `PG_CONFIRM` (appended just before `PG_N`), paints on the edge, and returns true (the whole poll
  is spent: no event reaches an app or the menu). A **press** answers yes; a non-zero **turn** or
  a **long press** answers no. When the ask ends (answered, timed out) the card leaves the glass
  and the owner returns to where they stood, once (the share card's behaviour).
- The card shows the ask's title, the body, and `<n> s left` (whole seconds, repainted at most
  once a second). Words: pure ASCII, the share card's fold.

### The router (`input_router.c`)

Latch the encoder's own `delta`, `pressed` and `lpress` **before** the injection fold
(`phys_delta`, `phys_press`, `phys_long`). Right after the `orb_app_share_gate` line add
`if (orb_app_confirm_gate(phys_delta, phys_press, phys_long)) return;` — so an injected event
(debug `h_screen`, any later control route) can never answer the card, and nothing reaches
anything else while a card is up.

### `POST /api/v1/ota` (`h_ota_body`), in this order

1. Existing guards (buffer, Content-Length, min size, busy, slots, too large) unchanged.
2. Receive the first `min(clen, 4096)` bytes into the buffer **before** `esp_ota_begin` (and
   before parking the glass). `orb_sig_fw_version` on that buffer; failure →
   `400 {"error":"not_an_image","detail":"<why>"}`.
3. `orb_version_order(running->version, incoming)`:
   - `ORB_VER_IDENTICAL` → `409 {"error":"same_version","version":"<v>"}`;
   - `ORB_VER_ASK` → `orb_confirm_ask("OLDER FIRMWARE", "Install firmware <to> over <from>? Press the knob to allow. Turn it to cancel.", ORB_CONFIRM_WAIT_MS)`
     (title `"SAME RELEASE"` and body `"Install another build of <to> over <from>? ..."` when both parse and compare equal; `"FIRMWARE"` / `"Install firmware <to>? This orb can't tell if it is newer than <from>. ..."` when either does not parse).
     `YES` → `orb_sigstore_downlog("firmware", from, to)` and continue;
     `NO`/`TIMEOUT` → `409 {"error":"downgrade_not_confirmed","from":"<from>","to":"<to>"}`;
     `BUSY` → `409 {"error":"confirm_busy"}`.
   - `ORB_VER_NEWER` → continue.
   Versions in JSON are escaped (they are client bytes; `orb_sig_fw_version` already refuses
   non-printables, still escape `"` and `\`).
4. Park, `esp_ota_begin`, write the buffered first chunk, stream the rest, `esp_ota_end` — as today.
5. **The signature:** `orb_sig_fw_check` over the staged partition (a reader on
   `esp_partition_read(target, off, ...)`, `file_len = clen`, the compiled-in keys). Not OK →
   `esp_partition_erase_range(target, 0, 4096)` (the slot can never boot), then
   `403 {"error":"signature","verdict":"<orb_sig_result_name>","detail":"<why>"}`.
   With `orb_trusted_keys_n == 0` or no release key in it, the verdict is `untrusted` and the
   detail says `this build trusts no release key: update it over the USB cable`.
6. `esp_ota_set_boot_partition` and the `staged` answer, unchanged.
Every refusal unparks the glass and clears `s_ota_busy` (as `ota_reject` does today). Log one
`ESP_LOGW` line per refusal and per allowed downgrade.

### `orb_sigstore` (namespace `orb.sig` on partition `"storage"`)

```c
void orb_sigstore_downlog(const char *kind, const char *from, const char *to);  /* ESP_LOGW + keep the last 4 in NVS blob "downlog" */
void orb_sigstore_print_downlog(void);  /* at boot: one ESP_LOGI line per kept entry */
```
The blob is versioned (`u8 version = 1`, up to 4 fixed-size entries of kind[12], from[32],
to[32], uptime-or-epoch u32); a blob that does not validate is ignored and rewritten.

## Behaviour and edge cases

- The version check runs before any flash erase: a refused downgrade costs no erase and no
  glass park.
- A client that disconnects while the card is up: the ask still ends by timeout or answer; the
  handler then sees the recv failure and refuses as today; nothing staged.
- Two uploads: the second gets `409 an update is already in progress` (unchanged busy flag),
  and a second *ask* from another task while one is up gets `confirm_busy`.
- Unsigned, untrusted-key, tampered, damaged, truncated, over-long images: each 403 with its
  verdict; the running slot and `otadata` untouched; the staged slot's first sector erased.
- `esp_ota_end` failing keeps today's 400/500 answers (the signature check never runs on an
  image IDF already refused).

## Acceptance criteria

1. `python3 tools/host_confirm_test.py` → 0 failed: the state machine (ask, yes, no, timeout,
   answer after timeout ignored, busy, back to idle), and structural lints proving in
   `orb_net.c`'s `h_ota_body`: `orb_sig_fw_version` and `orb_version_order` before
   `esp_ota_begin`; `orb_sig_fw_check` after `esp_ota_end` and before
   `esp_ota_set_boot_partition`; `esp_partition_erase_range` on the refusal path; and in
   `input_router.c`: the physical latch before the injection fold and the confirm gate call
   using the latched names after the share gate.
2. `bash docs/specs/k1-idf-build.sh` → `k1-idf-build: ok`; then
   `grep -q '^CONFIG_SECURE_SIGNED_APPS_NO_SECURE_BOOT=y' sdkconfig && grep -q '^# CONFIG_SECURE_SIGNED_ON_UPDATE_NO_SECURE_BOOT is not set' sdkconfig && grep -q '^# CONFIG_SECURE_BOOT is not set' sdkconfig && ! grep -q '^CONFIG_SECURE_FLASH_ENC_ENABLED=y' sdkconfig`.
3. The real build signs and checks: `python3 tools/orbsign.py sign-image --key tests/fixtures/keys/private/TEST-ONLY-release-a.pem build/gorb-os.bin /tmp/k1-signed.bin`,
   `python3 tools/host_sig_test.py --cli /tmp/k1-sigcheck --keys-dir tests/fixtures/keys/trusted`,
   `/tmp/k1-sigcheck fw /tmp/k1-signed.bin` → `ok release <id>`; `/tmp/k1-sigcheck fw build/gorb-os.bin`
   → not ok; `/tmp/k1-sigcheck fwver /tmp/k1-signed.bin` prints the build's version; and
   `python3 -c "import os;s=os.path.getsize('/tmp/k1-signed.bin');assert s<=0x2C0000,s"`.
4. `bash docs/specs/k1-gate.sh` → `k1-gate: green`.

## Out of scope

- App installs (k1-3), developer mode and status fields (k1-4), Orb Manager (k1-6), the workflow (k1-5).
- Do not touch any other handler in `orb_net.c`, the bootloader, `partitions.csv`, or any eFuse API.

## Notes

- `esp_ota_begin` with rollback enabled refuses while this boot is PENDING_VERIFY; unchanged.
- The ask must not be called on the LVGL task (the card is painted there); `h_ota` runs on the
  httpd task, which is the point: the upload's remaining bytes wait in TCP while the owner decides.
