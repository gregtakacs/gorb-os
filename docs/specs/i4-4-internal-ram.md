# Give the orb back the internal RAM K1, K2 and K2b took, and send big pages one segment at a time

## Goal

Bench finding F2 (integration-16cdceba on Bronze, 2026-11-19): internal RAM 17 KB free at boot
(largest block 7 KB), 6–8 KB minutes later (largest 3.3–3.8 KB, internal `min_free` ~320 B, DMA
`min_free` 19 B); TLS failed (`esp-aes: Failed to allocate memory`), signed GETs timed out, and
`GET /` sent `Content-Length: 24426` and then no body.

Measured on the host (lead, 2026-11-19, `idf.py size` / `size-files` in delegate-worker:gorb3):
static internal RAM (DIRAM .bss) grew from 98,440 B at v1.8.3 (74384327) to 118,224 B at
integration-3: **+20,050 B, all from the K slices**, every byte of it boot heap the orb lost:

| object | v1.8.3 | integration-3 | what |
|---|---|---|---|
| `orb_net.c` | 14,125 | 25,442 | `gate_collect()`'s header copies and `target[1025]`; eight `body[513]` and the `out[2048]`, `out[1024]`×2, `out[256]` of the K2/K2b handlers; the OTA refusal `js[384/256/160]`; `s_gate_body`, `s_gate_nonce`; the serial PAIR verb's `pname/pid/psec`; `url[48]` |
| `orb_sig.c` | 0 | 7,589 | `s_buf[4096]`, `s_trailer[1700]`, `s_block[1216]`, `s_be[384]`, `s_hash`, `s_hex` |
| `menu_view.c` | 896 | 1,484 | `s_pair_copy[224]`, `s_reset_copy[208]`, … |

All of these are CPU-only scratch: filled by `httpd_req_recv`/`httpd_req_get_hdr_value_str`/
`snprintf`/`esp_partition_read`/`read`, read by the CPU, copied into lwIP by the send. The repo
already puts that kind of buffer in PSRAM with `EXT_RAM_BSS_ATTR`
(`CONFIG_SPIRAM_ALLOW_BSS_SEG_EXTERNAL_MEMORY=y`; see the `json[6144]` buffers at orb_net.c ~2416,
~2884 and `s_auth` at ~2938). This step moves them, keeps the K1 signature checks' mbedTLS working
set out of internal RAM, sends the big flash-resident pages one TCP segment per write the way
`send_paced` already sends previews, and adds two readings to the status body.

## Read first

- `sdkconfig.defaults` ~250–360: `CONFIG_SPIRAM_MALLOC_ALWAYSINTERNAL=16384` (every malloc under
  16 KB is internal), `CONFIG_MBEDTLS_CUSTOM_MEM_ALLOC`, `CONFIG_SPIRAM_ALLOW_BSS_SEG_EXTERNAL_MEMORY`.
- `main/net/orb_tls_mem.c` / `.h`: the per-task PSRAM allocator for mbedTLS and `orb_tls_mem_internal_live()`.
- `main/net/orb_net.c`: `gate_collect()` (~3058); the K2/K2b handlers ~3320–3510 and ~5750–5830; the
  OTA refusal JSON ~5420–5560 and the `orb_sig_fw_version` (~5410) / `orb_sig_fw_check` (~5538)
  calls; the serial PAIR verb ~4580; `url[48]` ~10537; `send_paced()` (~7228) and its comment
  block above it; `h_index`, `h_maps_js`, `h_icon` (~9440–9480); `h_status` (~2500–2810).
- `main/sign/orb_sig.c` top (~1–80): the scratch buffers; it is ALSO compiled for the host by
  `tools/host_sig_test.py` (via `tools/host_sig_driver.c`), so anything ESP-only must be guarded.
- `main/app/orb_app_install.c` `sig_gate()` (~689).
- `main/menu/menu_view.c` ~2135–2140 and ~2252–2256 (`s_pair_copy`, `s_reset_copy`).
- `tools/host_sig_test.py` (how it builds mbedTLS and the driver, `SAN` flags) and
  `tools/host_sig_driver.c`.
- `docs/specs/i4-dram-check.sh` (the lead's budget check this step must pass; do not edit it).

## Files owned

- modify: `main/net/orb_net.c` — `EXT_RAM_BSS_ATTR` on the K-era scratch; the PSRAM scope around the two firmware sig calls; paced sends for the three blob routes; two status fields
- modify: `main/sign/orb_sig.c` — `EXT_RAM_BSS_ATTR` on its scratch, host-safe
- modify: `main/net/orb_tls_mem.c`, `main/net/orb_tls_mem.h` — a scoped PSRAM switch for the calling task
- modify: `main/app/orb_app_install.c` — the PSRAM scope around `orb_sig_app_check` in `sig_gate()`
- modify: `main/menu/menu_view.c` — `s_pair_copy`, `s_reset_copy` to PSRAM
- modify: `tools/host_sig_test.py`, `tools/host_sig_driver.c` — `--heap` and `--soak` modes
- create: `tools/host_heap_test.py` — the structural checks and the leak soak of the auth core
- modify: `tools/orb-manager/internal/orbfake/*.go`, `tools/orb-manager/*_test.go`, `tools/orb-manager/contract/**` — only if a contract test pins the full status body's field list and needs the two new fields (say which in your summary)

## Contract

1. **Static scratch to PSRAM.** Mark `EXT_RAM_BSS_ATTR` on every buffer in the table above:
   in `orb_net.c` the function-local statics of `gate_collect()` (`host, boot, tstamp, nonce,
   caller, auth, sha, sig, target`), `s_gate_nonce`, `s_gate_body`, every `body[ORB_AUTH_BODY_MAX + 1]`
   and `out[...]` in the K2/K2b handlers, the OTA refusal `js[...]` buffers, `pname/pid/psec`,
   `url[48]`; in `orb_sig.c` `s_buf, s_block, s_trailer, s_be, s_hash, s_hex` (NOT `s_lock_buf`,
   `s_lock`, `s_lock_init`: FreeRTOS objects stay internal); in `menu_view.c` `s_pair_copy` and
   `s_reset_copy`. Variables with a non-zero initialiser (`s_gate_idx = -1`) stay as they are.
   In `orb_sig.c`, include `esp_attr.h` only under `#if defined(ESP_PLATFORM)` and define an empty
   `EXT_RAM_BSS_ATTR` otherwise, so the host build is unchanged. Before marking any buffer, check
   that nothing hands it to a DMA engine or keeps it across a flash-cache-disabled window; if one
   cannot move, leave it, and say which and why in a comment beside it and in your summary.
2. **mbedTLS out of internal RAM during signature checks.** In `orb_tls_mem.h/.c` add
   `void orb_tls_mem_psram_begin(void);` and `void orb_tls_mem_psram_end(void);`: between them the
   CALLING task's mbedTLS allocations go to PSRAM (falling back to internal only if PSRAM is out, as
   `tls_calloc` already does). Nestable per task (a count), at most 4 tasks in a scope at once (a
   fifth falls back to today's behaviour and logs once), safe against concurrent callers (a
   `portMUX_TYPE` critical section around the table). `tls_free` is unchanged (it already frees
   either kind). Wrap the three check calls: `orb_sig_fw_version` and `orb_sig_fw_check` in
   orb_net.c's OTA handler, and `orb_sig_app_check` in `sig_gate()`, each with begin before and end
   after on every path.
3. **Big flash-resident bodies, one segment per write.** `h_index` (the settings page,
   `settings_html_gz`), `h_maps_js` and `h_icon` send their body through `send_paced()` (chunked,
   `PREVIEW_CHUNK` bytes per write, airtime between writes) instead of one `httpd_resp_send` of the
   whole blob. Headers (type, `Cache-Control`, `Content-Encoding: gzip` where it is today) are
   unchanged. No heap or static copy of the blob: the chunks point into flash. A short send logs one
   `ESP_LOGW` naming the route, the bytes left and internal free/largest, and returns `ESP_FAIL`.
   The setup boot's `HTML_LANDING` path is unchanged. `send_paced` must be declared above its new
   callers (move it or add a prototype; do not duplicate it).
4. **Readings.** The FULL status body (`?full=1`) gains, inside the existing `"internal":{…}`
   object, `"tls_live":N` (`orb_tls_mem_internal_live()`, clamped at 0), and at top level
   `"uptime_s":N` (`esp_timer_get_time()/1000000`). The plain body is unchanged (§65.4 keeps it
   small). The existing heap fields stay exactly as they are.
5. **Host evidence.**
   - `python3 tools/host_sig_test.py --heap` builds the driver WITHOUT sanitizers and with
     `-Wl,--wrap=calloc -Wl,--wrap=free` (or the mbedTLS platform hooks if the host mbedTLS build
     has `MBEDTLS_PLATFORM_MEMORY`), runs one release-image check (RSA-3072), one app check
     (P-256), one unsigned and one tampered of each, and prints one line per case:
     `heap: <case> peak=<bytes> allocs=<count> live_after=<bytes>`. It fails if any `live_after`
     is not 0. These numbers are what the bench doc quotes; they are the transient internal RAM a
     check took before this step (PSRAM after it).
   - `python3 tools/host_sig_test.py --soak 200` runs every fixture case 200 times through the ASan
     driver and passes only if LeakSanitizer reports nothing. It first proves LSan is live: a tiny
     program that leaks one block on purpose, built with the same flags, must be reported; if it is
     not, the run fails "LeakSanitizer is not active here" (never a silent pass).
   - `tools/host_heap_test.py`: (a) builds `orb_auth.c` + `orb_crypto.c` + `orb_json.c` with ASan
     and LSan (host_auth_test's way, its rng-queue driver pattern) and loops 5,000 signed requests
     (passes and each refusal kind), 100 pairings, 100 keys creations, 100 reset request/cancel
     rounds; zero leaks, same LSan-is-live proof; (b) structural checks over the shipped source:
     each buffer named in contract 1 carries `EXT_RAM_BSS_ATTR`; `h_index`, `h_maps_js`, `h_icon`
     call `send_paced` and no longer call `httpd_resp_send(req, (const char *)settings_html_gz_start`
     (nor the maps/icon equivalents); each of the three sig calls sits between
     `orb_tls_mem_psram_begin()` and `orb_tls_mem_psram_end()` in its function; the full status
     format string carries `"tls_live"` and `"uptime_s"`. `--mutations` drops each of these in turn
     and every drop must be caught.

## Behaviour and edge cases

- A phone fetching `/` on a thin heap gets either the whole page (chunked) or a cut-off chunked
  stream that the browser reports as an error, never `200` + `Content-Length` + no body.
- An OTA or app install whose signature check runs while the flight feed's TLS session is also in
  PSRAM: both use PSRAM; nothing shares state (the scope is per task).
- PSRAM exhausted during a check → internal fallback (today's behaviour), never a failed check for
  lack of the scope.

## Acceptance criteria

1. `bash docs/specs/i4-dram-check.sh` → `i4-dram-check: ok`, DIRAM .bss ≤ 100,000 (print the
   before/after lines in your summary), IRAM not grown (it is at 16,383 of 16,384: add nothing that
   lands in IRAM).
2. `python3 tools/host_sig_test.py` (unchanged default run) → passes.
3. `python3 tools/host_sig_test.py --heap` → passes, prints the per-case lines (quote them in your summary).
4. `python3 tools/host_sig_test.py --soak 200` → passes with the LSan-live proof line.
5. `python3 tools/host_heap_test.py` and `python3 tools/host_heap_test.py --mutations` → pass.
6. The full gate: `bash docs/specs/i4-gate.sh` → `i4-gate: green`.

## Out of scope

- Pre-K buffers that were internal at v1.8.3 (`rx[4096]` the OTA chunk, `fm_rx[4096]`, `s_row`,
  `s_txt`, `s_scan_tbl`, …): leave them; list them in your summary as candidates with what you know.
- `CONFIG_SPIRAM_MALLOC_ALWAYSINTERNAL`, Wi-Fi/lwIP buffer counts, `CONFIG_LV_MEM_SIZE`: no sdkconfig change.
- No change to the K2 protocol, the gate's decisions, or any reply other than the two status fields.
- Do not modify `docs/specs/i4-gate.sh` or `docs/specs/i4-dram-check.sh`.

## Notes

- The SHA-256 engine's DMA path accepts PSRAM input on the S3 (IDF `port/sha/dma/sha.c`,
  `esp_ptr_dma_ext_capable`), so hashing `s_buf` from PSRAM costs no internal bounce buffer.
- `esp_partition_read` into a PSRAM buffer is supported (the flash driver bounces internally in small pieces).
- The K2 handlers run on the one httpd task, one request at a time; moving their scratch changes no
  concurrency.
