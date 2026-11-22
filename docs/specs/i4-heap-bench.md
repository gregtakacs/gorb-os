# Bench procedure: the orb's internal RAM after integration-4 (finding F2)

The integration-16cdceba bench on Bronze (2026-11-19) saw internal RAM at 17 KB free at boot
(largest block 7 KB) and 6–8 KB a few minutes later (largest 3.3–3.8 KB, `min_free` ~320 B, DMA
`min_free` 19 B). TLS failed, signed GETs timed out, and `GET /` sent its headers and no body.

## What the host proved (no device)

- **Static internal RAM.** Measured with `idf.py size` in delegate-worker:gorb3:
  - DIRAM `.bss` was 98,440 B at v1.8.3 and 118,224 B at integration-3: **+20,050 B, all from
    K1/K2/K2b.** The extra came from `orb_net.c` (+11,317: the gate's header copies and the K2
    handlers' scratch) and `orb_sig.c` (+7,589: the check buffers).
  - Every one of those bytes came off the boot heap.
  - integration-4 moves them to PSRAM: DIRAM `.bss` is now **98,984 B (−19,240 B)**, IRAM is
    unchanged. `docs/specs/i4-dram-check.sh` holds it under 100,000.
- **Transient cost of a signature check.** Measured by `python3 tools/host_sig_test.py --heap`
  (host mbedTLS):
  - an RSA-3072 release-image check peaks at 7,368 B in 18 allocations;
  - a P-256 app check peaks at 3,704 B, but in about 1,550 allocations.
  - Before this slice, every one of those came from internal RAM; 7,368 B is more than the largest
    block Bronze had at boot. They now go to PSRAM (`orb_tls_mem_psram_begin/end`).
  - No check leaks: `live_after=0` everywhere, and `--soak 200` is clean under LeakSanitizer.
- **No leaks in the auth core.** `tools/host_heap_test.py` loops 5,000 signed requests, 100
  pairings, 100 key creations and 100 reset rounds under LSan: zero leaks. The auth core makes no
  heap allocation at all.
- **The page.** `GET /`, `/orbmap.js` and `/icon.png` now go out one TCP segment per write, the
  way previews already did. The old code made one 24 KB write, which needs a chain of internal
  buffers for a single send. The reply is now chunked; a cut-off page is visible as a broken
  stream instead of a `Content-Length` with no body.

## What only the bench can show

The host has no Wi-Fi, no display, no wasm clock and no lwIP traffic. It cannot say how far the
running heap falls, or whether the v1.8.2 clock costs more than v1.8.0. New readings in
`/api/v1/status?full=1` help with that:

- `uptime_s`;
- `internal.tls_live`: the internal bytes mbedTLS holds right now. With the flight feed on PSRAM,
  this should sit near zero outside a Wi-Fi handshake.

## Procedure

You need an orb on this kit's firmware, paired with this computer
(`python3 apps/sdk/orbsdk.py pair <ip>`, knob press). Then:

1. Cable-flash, then install the **v1.8.0 clock**. Power-cycle, and leave the clock on the glass.
2. Right after boot:
   `python3 tools/bench/heap_soak.py <ip> run --label clock-v1.8.0`
   - The defaults are: 10 minutes idle (a reading every 60 s, nothing else), then 10 minutes with
     signed `GET /api/v1/apps`, `/api/v1/paired` and `/api/v1/status?full=1` every 10 s, plus a
     reading and a whole `GET /` every 60 s.
   - Don't touch the orb, and run nothing else against it.
3. Install the **v1.8.2 clock**, power-cycle, and repeat with `--label clock-v1.8.2`.
4. `python3 tools/bench/heap_soak.py compare heap-soak-clock-v1.8.0-* heap-soak-clock-v1.8.2-*`
5. Send back both directories (`heap.tsv`, `meta.json`, `summary.txt`).

## How to read it

- **Healthy:**
  - boot `heap_internal` well above integration-16cdceba's 17 KB (expect about 36 KB if nothing
    else changed);
  - `min_free` never near zero;
  - every busy round `req_ok`;
  - every page `page_ok=1`.
- **A slow fall in `heap_internal` with requests, and recovery when idle:** sockets or lwIP buffers
  (a TCP or Wi-Fi tuning question, not a leak).
- **A fall that never recovers:** a leak. Note which phase it happens in; `tls_live` rising points
  at mbedTLS.
- **A large gap between the two clocks in the idle phase:** the clock build itself.
- **`uptime_s` going down, or `rst_name` changing:** the orb rebooted. `summary.txt` says so.
