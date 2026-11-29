# OTA memory: where the internal RAM goes during a Studio firmware download

Branch `fix/ota-memory`, from `release/v1.9.11`. The v1.9.11 bench (B2, 2026-11-28) logged the
internal heap at about 3.3 KB free at its lowest while a Studio update downloaded from the site, and
the dial at about 6 fps during the download. Nothing below was measured on an orb: sizes come from
the compiler (`sizeof` probes against this build's sdkconfig, IDF v5.5.6) or from the source, and the
next bench proves or disproves the estimates with the `OTA1` line (section 4).

## 1. Every internal-RAM consumer live during a Studio firmware download

The path: `orb_studio.c fetch_firmware` (studio task, PSRAM stack) reads the body through the
session's kept `esp_http_client` (`orb_https.c`) and hands each 1 KB piece to the jobs worker
(`hop_job`, internal 8 KB stack), which runs `orb_ota_stage_feed` -> `esp_ota_write`.

| Consumer | Where | Size | Before | After |
|---|---|---|---|---|
| Overlay band (the "updating" card) | `orb_boot_overlay.c band_get`, at the park | 11,184 B internal DMA | from the heap when its largest block allows, else from the lent ring | always out of the lent ring (the ring is lent before the park) |
| Display tile ring | `display.c`, 2 x 18,640 B, 1 x 18,640 after a card mount | 18,640-37,280 B internal DMA | held, idle, behind the parked dial (lent only when the band could not fit) | **lent to the heap from the stage's claim (SITE) or the park (LAN) to the release** |
| `esp_tls_t` | `esp_tls_init` calloc, live all session | 1,764 B (probe) | internal | unchanged (see 3) |
| `esp_http_client` + 2 transports | client 224, parser 32+40, auth 48, req/resp 2 x (48+24), rx buf 512, tx buf 768, transports 2 x (64+112), list 8 | ~2,130 B + header strings and heap overhead, ~2.6 KB | internal | unchanged (see 3) |
| AES-CTR DMA bounce, per TLS record | `esp_aes_dma_core.c esp_aes_process_dma_ext_ram` (record buffer in PSRAM, output not cache-line aligned; GCM is the partial-hardware path, no `HARDWARE_GCM`) | 1,600 B + 2 descriptors, transient | internal | unchanged (see 3) |
| SHA DMA partial-block copy | `sha.c esp_sha_dma` (context in PSRAM) | <= 64 B, transient | internal | unchanged |
| Wi-Fi RX buffers held by lwIP pbufs | `LWIP_TCP_WND_DEFAULT=2880` = 2 segments | ~2 x 1.7 KB ~ 3.4 KB at a full window (pinned while the worker erases or writes) | internal | unchanged (already halved in v1.8; a smaller window costs throughput on every socket) |
| Socket: netconn + tcp_pcb + recv mbox | lwIP | 52 + 208 + ~100 B | internal | unchanged |
| Flash-hop semaphores | `orb_studio.c hop_open`, 2 x binary semaphore | 2 x 84 B + overhead | internal, fetch only | unchanged |
| `esp_ota` ops entry | `esp_ota_begin` calloc | 52 B | internal | unchanged |
| Image verify SHA context | `esp_ota_end` -> `bootloader_sha256_start` | 108 B, transient | internal | unchanged |
| Flash write staging | `esp_flash_write` from a PSRAM source | 32 B on the jobs worker's stack | stack (preallocated) | 256 B page on the same stack (`OTA_PAGE`); no heap either way |
| Jobs worker stack + TCB | `orb_jobs.c`, created at boot | 8,192 + 340 B | internal, permanent | unchanged (not part of the dip) |
| Studio task TCB | `orb_studio.c task_up` | 340 B | internal, permanent | unchanged; its 12 KB stack is PSRAM |
| mbedTLS session, handshake, 16 KB in / 4 KB out record buffers | `orb_tls_mem.c`, the studio task is marked | ~22 KB | PSRAM already | PSRAM |
| OTA 4 KB chunk buffer, studio read buffer (1 KB), stage struct | `orb_ota_stage.c s_ota_buf`, studio stack, `EXT_RAM_BSS` | | PSRAM already | PSRAM (the new OTA1 fields and line buffer too) |

## 2. What changed

1. **The tile ring is lent for the update** (`orb_ota_stage.c`). The display's tile ring is the one
   large freeable internal block on the board, and while the dial is parked it does nothing. The
   stager now calls `display_dma_borrow()`:
   - SITE (the Studio download): at the claim, before the request's first byte. That door has no
     knob and nothing to draw before the park, so the window before the gate (the request, the first
     4 KB, the TLS records' bounces, a full TCP window of Wi-Fi buffers) runs with the same headroom
     as the body.
   - LAN: at the park, after the knob, because a downgrade's confirm card is drawn through the ring.
     The stager also returns any loan before it asks the knob, whatever the policy.

   The park's band is then allocated out of the freed ring. The loan is returned at the unpark
   (after the band is freed) and again, idempotently, at the release, on every path. The return
   leaves the ring parked with the loan closed: the flush path re-funds it on the LVGL task once
   the network has had its window (`display_dma_return`, `ring_refund_due`), the same mechanism the
   card's loans use. While the loan is open the flush path drops frames, which the parked dial does
   not need.

   The loan is paired on the loan count, not on the bytes: `display_dma_borrow_counted()` (new in
   `display.c`) says whether the caller now holds a share. A loan nested inside the card's hands
   over 0 bytes but still counts; the old pattern every caller uses (return only when the bytes
   were non-zero) would leave that count up and the ring never re-funded, a frozen dial. The
   existing callers keep `display_dma_borrow()` unchanged.
2. **Flash writes go through an internal page** (`st_write`). From a PSRAM buffer,
   `esp_flash_write` cannot write directly (`spi_flash_hal_supports_direct_write` is false on SPI1)
   and copies 32 bytes per cache-off window: 128 windows per 4 KB, each stalling the other core and
   the render task with it. `st_write` now copies 256 bytes at a time, cut on the slot's page grid,
   onto the caller's own internal stack (the jobs worker, or httpd for the LAN door) and writes one
   page per window: 16 windows per 4 KB. The LAN door benefits the same way.
3. **The `OTA1` line** (section 4).

## 3. Estimated new low, and the levers not pulled

**Estimate.** Under the two readings of B2:

- *The band came from the heap* (the heap's largest block was at least 11,184 B at the park). Then
  the low was set inside the park, and the loan adds the ring's bytes to it: about 3.3 + 18.6 =
  **~21.9 KB** with a card mounted (one tile), **~40.6 KB** with two tiles.
- *The band was already borrowed* (largest block under 11,184 B, which fits a pool that idles near
  11 KB): then the park was not the low, and the low was in the stretch before the gate, with the
  session's client and a full window live. The SITE loan from the claim covers that stretch too:
  the same +18.6 KB (one tile) applies there. The stretch the loan does not cover is the session
  itself outside the stage (its handshake and polls), which this fix does not change.

Either way the estimate for the low during the download is above 20 KB with a card mounted, against
the 6.5 KB target. It is an estimate: the bench must show it (section 5).

**Not done, and why** (each is the next lever if the bench disagrees):

- *A PSRAM-only TLS connection for the firmware body* (the wake channel's `conn_t` in `EXT_RAM_BSS`,
  raw mbedTLS, no `esp_tls`), with the session's `esp_http_client` freed for the download: about
  1,764 + ~2,600 B. Not taken tonight because it puts a new TLS and HTTP client on the update path
  with no hardware to run it on, and the ring loan already clears the target by an order of
  magnitude on paper.
- *ChaCha20-Poly1305 first* (`CONFIG_MBEDTLS_CHACHA20_C`, `POLY1305_C`, `CHACHAPOLY_C`): no AES DMA,
  so no 1,600 B bounce per record. mbedTLS puts ChaCha first in its default list, so enabling it
  changes the cipher of every TLS session on the orb (claim, apps, studio), not only this one.
- *A smaller TCP window*: global, and the window is already two segments.
- *Task notifications instead of the two hop semaphores*: about 0.2 KB, while the hop exists only
  for the fetch.

## 4. The OTA1 line

One line per stage, logged at its release (`orb_ota_stage_abort`, which every caller ends with), for
the Studio download and the LAN door alike:

    OTA1 src=site res=staged status=200 bytes=2883584 ms=41000 body_ms=29000 bps=99434 erase_ms=6100
         write_ms=9000 write_max_ms=12 int_start=24576 int_low=21000 int_low_seen=21500
         largest_min=7400 ring=18640 frames=5 card=200 fps_x10=50

(one line on the serial log; wrapped here)

| Key | Meaning |
|---|---|
| `src` | `site` (Studio download, SITE policy) or `lan` |
| `res` | `staged`, `refused` (the ladder answered: gate, signature, hash, write failure) or `aborted` (the body stopped and the release answered it) |
| `status` | the answer's HTTP status (200 staged), 0 for none |
| `bytes` | bytes written to the slot |
| `ms`, `body_ms` | claim to release; first body byte to last |
| `bps` | `bytes` over `body_ms` |
| `erase_ms` | `esp_ota_begin` (the slot's erase) |
| `write_ms`, `write_max_ms` | all `esp_ota_write` time; the longest single `st_write` call |
| `int_start` | internal free at the claim |
| `int_low` | **the internal low over the stage**, from the heap's own minimum tracking (`heap_caps_monitor_local_minimum_free_size_start/stop`, updated on every allocation). It is the sum of each internal heap's own low, so it can read slightly below the true joint low, never above it. `-1` when another user held the monitor; then read `int_low_seen` |
| `int_low_seen` | the lowest internal free the stage sampled itself (each feed) |
| `largest_min` | the smallest largest-free internal block sampled (every 16 KB written, at the park and at the release) |
| `ring` | tile-ring bytes lent (`0`: none, no ring or a tile out on the card) |
| `frames`, `card`, `fps_x10` | dial frames flushed (`display_frames()`; a parked dial with the ring lent drops its frames, so expect few), "updating" card frames painted (`orb_boot_overlay_frames()`, the card redraws at most at 10 Hz), and both together per second x10 over the stage |

While a stage runs, `heap_caps_get_minimum_free_size()` (the `/api/v1/status` lifetime low) reads
the stage's low; the stop folds it back, so the lifetime low after the stage is right.

## 5. What the next hardware bench must check

On one orb with a card mounted (the usual case) and, if possible, one without:

1. A Studio firmware update from the site, start to restart, with a serial capture. Find the `OTA1
   src=site` line. Pass: `res=staged`, `ring` > 0, `int_low` >= 6,500 (estimate: above 20,000),
   `largest_min` large enough for a Wi-Fi frame (>= 1,700).
2. In the same capture: `tile ring back: …` after the stage (the ring re-funded) on a refused
   update, and the dial drawing again. Force one refusal: offer a firmware with a wrong hash or cut
   the Wi-Fi mid-download, and check the dial comes back within a couple of seconds of the
   refusal, with `res=refused` or `res=aborted` in its `OTA1` line.
3. The `job done, N B stack never used` line after the fetch (the jobs worker's headroom with the
   256 B page on its stack). Pass: N comfortably above 1 KB.
4. The card's progress during the download: does it keep moving, and is `card` over `body_ms` (its
   ceiling is 10 per second) better than what the eye saw on the v1.9.11 run? The dial itself is
   parked for the whole download by design (`orb_theme_upload_park`), so "the dial's 6 fps" on B2
   was most likely this card, whose ceiling is 10 Hz (inferred from the code; B2's log does not say). `write_max_ms` and `write_ms` against `body_ms` show how much of the
   download the flash took.
5. A LAN update (Orb Manager, `POST /api/v1/ota`), including a downgrade that asks the knob: the
   confirm card must appear and answer (the ring is home while it asks), and the `OTA1 src=lan` line
   must print.
6. `bps` against B2's download time: the page writes should not slow the download (expected: the
   same or faster).
