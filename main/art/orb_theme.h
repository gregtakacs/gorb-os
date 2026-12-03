/**
 * orb_theme.h — the theme that is actually on the dial, and how a new one gets
 * there.
 *
 * THE PROBLEM THIS SOLVES. A bake has always produced a pair: the pixel bank
 * (assets/clock_assets.bin, into the `assets` partition, mmap'd by art_bank.c)
 * and the geometry that describes it (assets/clock_assets.h, COMPILED INTO THE
 * APP). orb_stage.c reads that geometry in 85 places. So a theme arriving from a
 * browser could bring its pixels but not its numbers, and loading an arbitrary
 * theme was impossible without a reflash. The container in tools/orbtheme.py
 * carries the geometry next to the pixels, and the accessor macros below are how
 * orb_stage.c stops reading it as compile-time constants — with the compiled-in
 * pair left in place as the fallback, which is what keeps `idf.py flash` and the
 * shipped dial working exactly as they did.
 *
 * ONE 8 MB SLOT AT THE HEAD OF THE `assets` PARTITION (Migration 1).
 * A single slot holds one theme: a 4 KB header at offset 0, geometry tables at
 * 0x1000, pixel banks at 0x10000, an 8 MB ceiling. There is no second slot and no
 * A/B switch. The `assets` partition row in partitions.csv does not change — the
 * retired A/B pair was two regions inside the same 8 MB partition.
 *
 * A store erases the slot, writes the payload and geometry, reads them back and
 * checksums them, and writes the header LAST. A store interrupted at any point —
 * power cut, card pulled, a killed upload — leaves the slot headerless and invalid,
 * so the next boot falls to the base digital face and one re-store recovers it. The
 * loading page during a store is what protects the live pixels: there are no live
 * pixels to protect, because a store IS the theme change and the only answer to a
 * torn store is to press it again.
 *
 * The choice of which theme the dial draws is gone: the one slot holds the one
 * theme. `orb_theme_source()` answers "slot" when that theme is a valid drawable
 * bundle and "none" otherwise. The `theme_live` NVS key and the damage-reporting
 * pair are retired; `theme_staged` survives as a witness that a store was armed and
 * never completed. A board carrying old slot-B-only data boots themeless once and
 * re-stores.
 */
#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "esp_err.h"
#if __has_include("sdkconfig.h")
#include "sdkconfig.h"     /* CONFIG_ORB_DEBUG_HTTP: the C0 bench (absent on the host) */
#endif
#include "clk_types.h"   /* clk_theme_t, clk_bg_rect_t + the baked-in fallback */
#include "orb_clock3.h"  /* clk_sound_t, CLK_SND_*: orb_theme_sounds() answers in them */
#include "orb_voice.h"   /* orb_voice_t: an app's voice bank (theme-cache-plan §2.6) */
#include "orb_bundle.h"  /* orb_bundle_sec_t — orb_theme_live_sec() hands one back */
#include "orb_assets.h"  /* orb_asset_ans_t, ORB_ASSET_PREVIEW — orb_theme_preview_read answers */

#define ORB_THEME_EXT      ".orbtheme"
#define ORB_THEME_NAME_MAX 56      /* the one name field in a FORMAT-2 header */
#define ORB_THEME_ID_HEX   12      /* sha256("<slug>/<name>")[:12] — the stem's identity tail */
/* The card filename stem: "<slug>-<token>-<ID_HEX>", the app that owns the theme,
 * a legible cut of the theme name, and the app-scoped hash that makes the pair a
 * handle. ORB_THEME_HANDLE_MAX is the stem's length ceiling, and it equals
 * ORB_SD_NAME_MAX by rule — a theme name the validator would refuse is a file
 * the card cannot hold — pinned by an assert in orb_theme.c. */
#define ORB_THEME_HANDLE_MAX 55
#define ORB_THEME_APP_MAX    23      /* ORB_BUNDLE_SLUG_MAX: the stem's leading token */
/* The most themes one listing holds — the card walk, the hub's /api/v1/sd, the
 * glass picker and the D18 service family all read this one number. It was 8 on
 * the glass and 16 on the wire, sized to "a card realistically holds a handful";
 * the composer ships 17 presets, so a full shelf hid themes from both. Every copy
 * of the list lives in PSRAM, so the ceiling costs no internal RAM. A listing
 * opens each file's header: 17 rows answered /api/v1/sd in 0.3 s on orb-B
 * (2026-11-01). max_entries is now uint16_t (§0 ruling 8); orb_theme.c's
 * _Static_assert bounds this at 255. */
#define ORB_THEME_LIST_MAX   128

/* Partition offsets inside `assets`. One slot at the head of the partition: a 4 KB
 * header at offset 0, 64 KB-aligned geometry at 0x1000 and pixels at 0x10000. See
 * orb_theme.c's SLOT_* defines for the authoritative layout. ORB_THEME_SLOT_CAP is
 * what a theme has to fit in; the 8 MB ceiling is the whole `assets` partition.
 * (Migration 1 retired the old A/B slot pair — two 4 MB regions inside this same 8 MB
 * partition — so the header no longer names a slot letter.) */

/* The complication/aux record types and the CLK_KIND_/CLK_SRC_/CLK_FLAG_
 * vocabularies moved to clk_types.h with D32 slice 2: the FORMAT 3 projection
 * fills them from a bundle's BANK rows, and that file compiles on a host with
 * nothing but clk_types.h and orb_bundle.h. This header includes it. */

/* What orb_stage.c reads in place of the generated header's constants. */
typedef struct {
    clk_theme_t   *theme;
    clk_bg_rect_t *rects;
    uint16_t      *rect_first;
    uint16_t      *gif_delays;
    uint32_t      *bg_frames;
    /* The complication/indicator tables. NULL/0 for any theme baked before they
     * existed, which is why the paint path tests the counts and not the pointer.
     * All three live in the one arena the loader allocated, and like the four
     * tables above they are never freed while the dial is running. Non-const for
     * the same reason rects is: orb_clock3_parse() fills them in place. */
    clk_comp_t   *comps;
    clk_row_t    *rows;        /* D42: every hand, pointer, ring and the carriage */
    clk_sprite_t *bank;
    uint16_t      n_comps;
    uint16_t      n_rows;
    uint16_t      n_bank;
    size_t         art_size;          /* pixel bytes, not partition bytes */
    uint32_t       blob_off;          /* the theme's bank's offset inside the mapped
                                       *   art region. Zero for FORMAT 2 and for the
                                       *   compiled pair, whose payload starts at the
                                       *   region's first byte; a FORMAT 3 bundle
                                       *   packs one bank per section, so the clock's
                                       *   pixels begin wherever its record said and
                                       *   the stage's blob base must follow. */
    bool           from_container;    /* false = the compiled-in pair */
    char           name[ORB_THEME_NAME_MAX + 1];  /* the installed theme's owner name */
    /* radar-plan §2.11: the theme's values, as the projection found them: their offset
     * in this theme's bank (after blob_off), their length (0 = none), the app's layout
     * version. The app reads them through orb_stage_values. */
    uint32_t       values_off, values_len;
    uint16_t       values_ver;
    /* §64.9 / overlay-design §4: the theme's overlay colour as the parse found it,
     * 0x01RRGGBB or 0 when the theme names none. A scalar copied out of the region
     * before it is freed, exactly as values_off is an offset and not a pointer. */
    uint32_t       overlay;
} orb_theme_geo_t;

/* The five accessors orb_stage.c reads through — clk_theme, clk_bg_rects,
 * clk_bg_rect_first, clk_gif_delays, clk_bg_frames, CLK_BLOB_BYTES — live in
 * orb_theme_geo.h, NOT here. They cannot be here: assets/clock_assets.h defines
 * those very names, and a macro would expand inside its own definition line.
 * orb_stage.c includes the generated header first and the macro header second. */

/**
 * Read the one slot's header, verify its bytes, and hand back the geometry the
 * dial draws. Call BEFORE stage_init(), which maps the bank — this reads the
 * same multi-megabyte region the paint path is about to map, and resolving first is
 * what stops the dial drawing half of one theme and half of another.
 *
 * It reads and verifies ONLY. Nothing installs from the card here (D13): the boot
 * path that opened the card, copied a container and kept a retry counter was a boot
 * that could spend seconds on a card it did not need and could be left half-installed
 * by a power cut. Storing is orb_theme_install_bundle()'s job, and the only thing
 * that decides when it runs is a press.
 */
esp_err_t orb_theme_boot(void);

/** Register the clock app's "themes" file source with the OS walk (orb_files).
 *  The declaration lives in orb_theme.c because the theme doors read it on boots
 *  where the clock app never built — a hub that installs and enables the clock
 *  over the wire reaches the upload door before any reboot can run the app's own
 *  init (bench, 2026-10-29). orb_theme_boot() calls this, and stage_init()
 *  calls it again as an ordinary re-declaration. */
esp_err_t orb_theme_src_register(void);

/** The resolved geometry; valid from orb_theme_boot() onwards, never NULL. */
const orb_theme_geo_t *orb_theme_geo(void);

/** D39: the adopted dial's sounds, in slot order, and the hour pattern they share.
 *  *n is 0 (and the return NULL) when the theme carries none. A row's pcm_off is
 *  relative to the same bank base orb_theme_geo()->blob_off indexes. */
const clk_sound_t *orb_theme_sounds(uint32_t *n, uint8_t *pattern);

/** The residency verdict: true only when boot adopted a valid, drawable theme and
 *  published its geometry. Distinct from art_bank_ready(), which answers only
 *  whether a pixel span is mapped — a mapped span whose clock projection refused
 *  is bytes with no dial, and a fallback that tests only the mapping walks the
 *  themed leg over them. A themed leg needs both: see stage_init()'s gate. */
bool orb_theme_resident(void);

/** The adopted bundle's section for `slug`, with the offset at which that
 *  section's own art bank begins inside the payload art_bank_ptr() maps. True
 *  fills both; false (a base-face dial, or a bundle carrying no such section)
 *  leaves them untouched. The returned section is the reader's live view of the
 *  adopted bytes: walk it with orb_bundle_elem_at() and orb_elems_at(), read
 *  only, and expect it to stand for the life of the adoption — a flip reboots,
 *  so it stands for the life of the boot. This is the door an app resolves its
 *  elements through; the geometry adapter is what the clock's legacy path
 *  reads until Migration 2 deletes it. */
bool orb_theme_live_sec(const char *slug, const orb_bundle_sec_t **sec,
                        uint32_t *bank_off);


/** The theme's own preview plane, read transiently out of its `.orbtheme` card
 *  file. The OS's per-app picker calls it on the worker when the cursor lands on
 *  a row (never the LVGL task: a card read while another task holds the mutex
 *  freezes the dial for the hold's length). The plane is class `ORB_ASSET_PREVIEW`
 *  (9) at slot 0, one frame, RGB565 (2 B/px), and lives in the theme's own section
 *  bank. Any app's picker may resolve its themes through this call: the handle's
 *  leading token names the section the reader finds, and the class is fixed at 9
 *  so a bundle that files the same handle under another class refuses with
 *  ORB_ASSET_CLASS rather than painting the wrong layer at the right address.
 *
 *  The caller supplies `buf` sized for the preview it will draw. `cap` is that
 *  size in bytes. `*w` and `*h` come back as the plane's own extent on OK; the
 *  reader refuses with ORB_ASSET_ROOM if `cap` is smaller than `w * h * 2` so the
 *  caller can log the actual figure rather than draw a torn preview. When the
 *  theme carries no preview row (the common case: `preview` is optional by design),
 *  the answer is ORB_ASSET_NO_CONTENT and the row stays text-only — an absent
 *  preview is never an error. When the handle's file is missing, corrupt, or filed
 *  under a different stem than it names, the answer is ORB_ASSET_NO_SLOT and
 *  `why` carries the sentence (bounded by `whysz`; a NULL `why` asks for the answer
 *  alone). Any other answer means the file is on the card and the row is not
 *  drawable as a preview: a caller that shows status lines prints `why`, and a
 *  caller that does not still falls back to the text row it would have shown
 *  before the plane existed.
 *
 *  If `buf`/`*w`/`*h` are NULL the reader still verifies the row's presence and
 *  the caller's cap fits it, and returns ORB_ASSET_OK with nothing copied: the
 *  picker can use the shape (the plane's own extent in `*w`/`*h`) to size a PSRAM
 *  buffer before the real read, in one call and one card open.
 *
 *  A transient read: opens the card, mmaps the region into a PSRAM scratch,
 *  parses, copies the plane into `buf`, and returns. Nothing here stays resident
 *  between cursor moves, and no lock outlives the call. */
/* D43 P7: a card theme's app design, streamed: begin(size, crc) then chunks. NO_CONTENT
 * (with why) when the theme carries none or its pointer is outside the file. */
orb_asset_ans_t orb_theme_design_stream(const char *handle,
                                        esp_err_t (*begin)(void *arg, uint32_t size, uint32_t crc),
                                        esp_err_t (*chunk)(void *arg, const uint8_t *p, size_t n),
                                        void *arg, char *why, size_t whysz);
#if CONFIG_ORB_DEBUG_HTTP
/* theme-cache-plan C0: copy card theme `id` into the pool's free space past the packed run, as
 * a fill would (erase, the card read a chunk at a time under its own lock, the flash write,
 * the read-back), never writing the table, and log what each phase cost. Posted to the jobs
 * worker; ESP_ERR_INVALID_STATE while one runs. chunk_kb 4..64; pace_ms > 0: each 4 KB sector
 * erased and written alone, then pace_ms for the dial; urgent: the ring comes back after each
 * read rather than the network's window. */
esp_err_t orb_theme_bench_fill(const char *id, uint32_t chunk_kb, uint32_t pace_ms, bool urgent);
const char *orb_theme_bench_fill_last(void);
/* C5 bench: drop `slug`'s display entry as an eviction would, then reboot. */
esp_err_t orb_theme_bench_evict(const char *slug);
/* C5c bench: `slug`'s choice disagrees with its file; the reconcile looks again. */
esp_err_t orb_theme_bench_stale(const char *slug);   /* the last run's line, "" before one */
#endif

/* theme-cache-plan §2.6: `slug`'s voice bank, mapped from boot whatever the stage is bound to,
 * and its start in *bank; NULL for an app with none. A sound's PCM is bank + s[k].pcm_off. */
const orb_voice_t *orb_theme_voice(const char *slug, const uint8_t **bank);
/* theme-cache-plan §2.1: each app's choice, the order of the glass and the pool's entries, as
 * JSON into b (cap bytes); answers the length. GET /api/v1/theme_cache. */
size_t orb_theme_cache_json(char *b, size_t cap);
/* theme-cache-plan §2.4: copy `slug`'s chosen theme back from the card, on the worker, when
 * its display entry has left the pool; false when there is nothing to fill (it is in the
 * pool, or nothing is chosen) or a fill already runs. The app on the glass rebinds when it
 * lands (orb_wasm_theme_landed). */
bool orb_theme_fill_post(const char *slug);
/* Ruling 7, once per card mount: each choice's file against its copies' CRC (a changed file is
 * stored again, a file gone takes both copies). LVGL task, every poll; it posts the work. */
void orb_theme_service(void);
/* theme-cache-plan C6: `stem` is an app's choice (in the pool or on the card only: the row's
 * `stored` says which). */
bool orb_theme_chosen(const char *stem);
/* Owner, 2026-11-09 (the carousel's LED): 1 when `slug`'s theme is in the pool and opens at
 * once, 0 when it is chosen but on the card only (it fills when the app opens), -1 when the
 * app wears none. */
int orb_theme_hot(const char *slug);
/* Owner, 2026-11-09: `slug`'s chosen theme's preview, deflated, straight from its resident
 * entry's window in flash (plain memory: any task may read it), with *n its bytes and *side
 * its square's side; NULL when it has none for what it wears. *n == side * side * 2 is an
 * older bake's raw square instead (RGB565, native order, no deflate). Non-NULL holds the
 * previews' lock: read, then call orb_theme_preview_release. */
const uint8_t *orb_theme_preview_hold(const char *slug, uint32_t *n, uint16_t *side);
void orb_theme_preview_release(void);
/* Why `slug` has no theme on the glass when it should: true with a few words for its dial
 * row (*brief: "no card", "file deleted", "copy failed", "send it again") and a sentence
 * for the hub (why, may be NULL); false when there is nothing to explain (it wears its theme,
 * it is on the card only and will come back, or it never had one). */
bool orb_theme_absent(const char *slug, const char **brief, char *why, size_t whysz);
/* True when opening `slug` would post a fill (its theme is chosen, on the card only, and no
 * fill runs): the carousel zooms it to the fill's face, not the glass. */
bool orb_theme_fill_wanted(const char *slug);
/* Ruling 5: the owner left `slug`'s app; its fill stops at the next chunk and keeps its mark,
 * so the next fill_post for it goes on from there while the pool is as it left it. */
void orb_theme_fill_pause(const char *slug);
/* The strip has the glass (`up`), and has a frame to draw (`owed`): a fill lets the card, and
 * with it the display's DMA ring, go between its chunks while up, and waits while owed. */
void orb_theme_fill_glass(bool up, bool owed);
/* A fill's progress for its face: true while `slug` is filling. */
bool orb_theme_fill_progress(const char *slug, uint32_t *done, uint32_t *total);

orb_asset_ans_t orb_theme_preview_read(const char *handle,
                                       uint8_t *buf, size_t cap,
                                       uint16_t *w, uint16_t *h,
                                       char *why, size_t whysz);
/** §60: the same preview's STORED bytes when it is deflated (its disc, zlib), copied as they
 *  lie into buf with their count in *zsize; ORB_ASSET_CLASS when it is not deflated, and
 *  the caller reads it with orb_theme_preview_read. The hub inflates them (/api/v1/sd/preview
 *  ?enc=z), so a full-glass preview crosses the air at ~100 KB instead of 434 KB. */
orb_asset_ans_t orb_theme_preview_z(const char *handle, uint8_t *buf, size_t cap,
                                    uint16_t *w, uint16_t *h, uint32_t *zsize,
                                    char *why, size_t whysz);
/** §60.2: a deflated preview's stored bytes as an exact-size PSRAM copy (*n of them, the
 *  square's side in *side), or NULL when the theme's preview is absent or not deflated.
 *  The one call of the pair that holds the card (and so the display's DMA ring). */
uint8_t *orb_theme_preview_zcopy(const char *handle, uint32_t *n, uint16_t *side,
                                 char *why, size_t whysz);
/** §60.3: the same, read a segment at a time with the card (and the ring) given back between
 *  segments, so the glass draws while a preview loads. keep(arg, done, total) is asked
 *  between segments with the bytes read so far (§61: the theme carousel's progress ring);
 *  false abandons the read (NULL, no reason) — the cursor has moved on. */
uint8_t *orb_theme_preview_zcopy_ex(const char *handle, uint32_t *n, uint16_t *side,
                                    char *why, size_t whysz,
                                    bool (*keep)(void *arg, uint32_t done, uint32_t total),
                                    void *arg);
/** §60.2: those bytes as the side x side RGB565 square (native order, corners black), in a
 *  fresh PSRAM buffer, or NULL. CPU only (~60-90 ms for the glass): no card, no ring. */
uint8_t *orb_preview_inflate(const uint8_t *z, uint32_t n, uint16_t side);
/** §61: the same into the caller's buffer (cap >= side*side*2): the theme carousel keeps one
 *  square for every load, since a fresh 434 KB block stops being there once PSRAM is cut up
 *  by thumbnails (Gold, 2026-11-08: one theme in four came back grey). */
bool orb_preview_inflate_into(const uint8_t *z, uint32_t n, uint16_t side, uint8_t *sq, size_t cap);


/** "slot" when the dial draws the slot's bundle, "none" for the base face. */
const char *orb_theme_source(void);
/** D50: the slug of the app the live theme belongs to, "" when no theme is live. */
const char *orb_theme_live_slug(void);

/* The live theme's overlay colour (§64.9, docs/specs/overlay-design.md §4): 0x01RRGGBB, or 0 when
 * the theme names none — a theme baked before this, the compiled-in pair, or no theme at all.
 * Callable from the LVGL task: it reads a scalar the bind wrote before the theme went live. */
uint32_t orb_theme_overlay(void);
/* theme-pool-plan P4: whether `slug` has a theme in the pool, and making it the one the
 * paint path reads (its tables projected, its banks mapped) for the stage to build on. */
bool        orb_theme_has(const char *slug);
/* The card stem of `slug`'s theme in the pool ("clock-wave-8112e546a0fc"), the handle
 * orb_theme_preview_read takes; false when the app has no theme in the pool. The
 * carousel's preview cache reads each app's preview through it (plan §54). */
bool        orb_theme_pool_stem(const char *slug, char *out, size_t outsz);
esp_err_t   orb_theme_bind(const char *slug);
/** The owner name of the theme currently on the wall, "" for the base face. */
const char *orb_theme_active_name(void);

/* True when `id` is a card filename stem this device could have issued: a legal
 * app slug, a '-', a legible token carrying no dot, and a tail of exactly
 * ORB_THEME_ID_HEX chars of [0-9a-f]. The token between the pair is NOT checked
 * — it is decoration, and a hand rename that keeps the slug and the hex keeps
 * the theme addressable. The HTTP handlers call it to reject a malformed id at
 * the edge; install/delete re-check it on the resolve path. */
bool orb_theme_id_ok(const char *id);

/** D30's `staged` word (§20.4): the card stem of a store whose pixels reached
 *  the slot and whose header never did, and the sentence for its row. ""/"" when
 *  nothing is staged. Read-only — under the single slot the word is only a witness
 *  that a store was armed and never completed; boot draws the base face and one
 *  re-store clears the word. */
const char *orb_theme_staged_id(void);
const char *orb_theme_staged_why(void);

/** The boot arena refill §20.5(2) measured: whole milliseconds of the fused
 *  read-and-CRC pass over the chosen slot, and the bytes it moved. Both 0 on a
 *  boot that drew the default, which maps instead of refilling (D13). */
uint32_t orb_theme_refill_ms(void);
uint32_t orb_theme_refill_bytes(void);

/** C3 (§5.3): true from the store's unmap of the primary bank until the reboot
 *  that re-establishes it. Between those two points the theme's pixels are gone
 *  for this boot, so the dial must not be re-posed from cached descriptors —
 *  the stage's bounce refuses to wake on it. False until a store parks, and
 *  false again only on the next boot. */
bool orb_theme_store_torn(void);
/* True from the moment a store parks the dial until the reboot that ends it: the
 * router refuses every switch but the one to home, since any other screen may draw
 * from the bank the store is unmapping. */
bool orb_theme_glass_held(void);

/** BF7/BF8 (docs/specs/bf-v191-bench-fixes-firmware.md §7.3): what became of the switch to the
 *  app of the last theme a store chose — an ORB_STUDIO_SHOW_* value (orb_studio_core.h), the
 *  app's slug into slug, and a count that moves on with every such store (so a caller that read
 *  it before posting a store knows when the answer is about its own). Any task. */
int orb_theme_show_fate(char *slug, size_t cap, uint32_t *gen);

/** The last streaming bundle store (P6.4): milliseconds of the fused card-to-slot
 *  pass and the bytes of art it moved. Both 0 until a bundle installs. The page
 *  reads the pair so the §20.5(1) copy rate needs no serial cable. */
uint32_t orb_theme_bundle_ms(void);
uint32_t orb_theme_bundle_bytes(void);

/* The theme job's stage, for the hub's step list (/api/v1/sd job_stage, owner
 * 2026-11-06: copied to the card, moved to flash, reorganised to fit, each a row of its
 * own). "" when no store is running, else "checking", "parking", "making room",
 * "storing" or "rebooting"; done/total are the stage's bytes (0/0 for a stage with no
 * byte count). Word-sized reads of words one task writes: no lock. */
const char *orb_theme_job_stage(uint32_t *done, uint32_t *total);

/** Put a FORMAT 3 app bundle in the single slot: streaming ingest (§22.3, P6.3).
 *  Each section's bank is checksummed as its bytes cross from the card, the region
 *  is verified before the first erase, and the installed bytes are read back and
 *  checksummed from the partition before the header makes them live.
 *
 *  This is the only theme-store door, and it writes the ONE slot at offset 0. It
 *  makes no choice and reboots on its own; the caller that posts it asks for the
 *  reboot on success (orb_jobs_reboot_soon), because under the single slot the
 *  stored bundle IS the theme the next boot draws. A store that returns an error
 *  left the slot headerless — the base face on the next boot, recoverable by
 *  pressing again.
 *
 *  Returns the esp_err_t/`why` pair the picker and page show. */
esp_err_t orb_theme_install_bundle(const char *id, char *why, size_t whysz);

/**
 * Queue the streaming bundle store (orb_theme_install_bundle) on the shell's one
 * worker, then reboot on success. This is the ONLY way anything below main/ triggers
 * a theme change: the dial's picker and the browser's Store and upload doors all post
 * here, so the knob and the page cannot hold two opinions about what picking a theme
 * does. A stored bundle is the theme the next boot draws, so a successful store asks
 * for the reboot that draws it.
 *
 * Returns what the queue said — ESP_ERR_INVALID_STATE when another job is
 * outstanding, ESP_ERR_NO_MEM when the queue refused — and never blocks, so a
 * page handler may call it from the httpd task and the shell's poll from the LVGL
 * one. The reason a refused store costs is in orb_theme_try_why(), which the
 * row and the page read as one string.
 */
esp_err_t orb_theme_post_bundle(const char *id);

/** What the last pick could not do: the id it was asked for and the sentence
 *  the ladder answered with. Both "" after a success, and the picker puts them on
 *  the row that was pressed rather than in a status line nothing can reach. */
const char *orb_theme_try_id(void);
const char *orb_theme_try_why(void);

typedef struct {
    char      name[ORB_THEME_NAME_MAX + 1];  /* the owner's name, from the header */
    char      id[ORB_THEME_HANDLE_MAX + 1];  /* "<slug>-<token>-<hex12>": the card stem,
                                              * the handle every later request carries */
    char      app[ORB_THEME_APP_MAX + 1];    /* the stem's leading token: which app owns
                                              * this theme; "" when the name did not
                                              * parse and the row is only a refusal */
    char      why[72];            /* why it is unloadable; empty when err == ESP_OK */
    uint32_t  art_size;
    uint32_t  serial;
    uint32_t  fmt;                /* 2 or 3, from the FORMAT word; 0 = unreadable.
                                   * A fmt 3 row is a BUNDLE: loadable through
                                   * orb_theme_post_bundle(), never through the
                                   * picker, and never active until it is the one
                                   * theme in the slot. */
    uint32_t  n_sections;         /* fmt 3 only: the index's app count; 0 for v2 */
    uint32_t  design_size;        /* D43 P7: the app design after the banks; 0 = none
                                   * (the theme installs but cannot be reopened) */
    uint32_t  baked_s;            /* fmt 3: when it was baked, Unix seconds; 0 = unstated */
    esp_err_t err;              /* ESP_OK = loadable */
    bool      active;           /* this file is what the dial is drawing */
    bool      changed;          /* the installed copy of this name has different bytes */
    bool      stored;           /* the single slot holds this file's bytes.
                                 * Migration 1: repurposed from the A/B 'A'/'B' slot
                                 * designator to a plain "is this the stored theme".
                                 * With one slot it is the stem's app-scoped id
                                 * re-derived from the slot's stored name. */
} orb_theme_entry_t;

/**
 * List /sd/themes, up to cap entries; -1 when the card is not mounted. A bad
 * entry is RETURNED with its err set rather than hidden — "no themes" and "three
 * themes, all damaged" are different problems (the card's vs the bake's) and the
 * page has to be able to tell the owner which one they have.
 */
int orb_theme_scan(orb_theme_entry_t *out, int cap);
/* theme-pool-plan P5: one app's themes alone (orb_theme_scan lists every app's). */
int orb_theme_scan_app(const char *app, orb_theme_entry_t *out, int cap);

/** How many files the last scan's walk saw carrying the theme extension at all,
 *  the listing cap and other apps' files included: the "shown of on the card"
 *  pair. 0 before the first successful scan. */
int orb_theme_scan_counted(void);

/* ---- uploading a theme FROM the browser TO the card -------------------------
 *
 * The upload is chunked because a theme is ~3.7 MB and the httpd worker has no
 * business holding that in RAM: the page streams the file in, and the device cannot
 * say whether it is a theme until the last byte arrives and the checksums can run.
 * So bytes land in <slug>.orbtheme.part, are verified, and only then rename() into
 * place. A half-uploaded file stays invisible to orb_theme_scan() because it does not
 * carry the .orbtheme extension — writing straight to the final name and deleting on
 * failure would leave the page listing a theme that is two thirds of a file.
 *
 * One upload at a time, holding orb_sd's lock for its duration. While one is in
 * progress orb_theme_scan() reports busy instead of queueing behind a multi-second
 * card write: a page that cannot poll is indistinguishable from a dead device, and
 * this one is in somebody's hand during the wait.
 */
typedef struct orb_theme_up orb_theme_up_t;

/* The whole `assets` partition (8 MB) plus room for the header and the alignment
 * gap. A bigger body is refused on Content-Length, before a byte of it reaches the
 * card. The single slot's payload ceiling is 8 MB less the 64 KB header block. */
#define ORB_THEME_UPLOAD_MAX  (0x00800000u + 0x20000u)

esp_err_t orb_theme_upload_begin(orb_theme_up_t **out);
esp_err_t orb_theme_upload_data(orb_theme_up_t *u, const void *buf, size_t n);
/* A distinct code so the page can tell a name collision (offer overwrite, then
 * retry with ?overwrite=1) from any other refusal, which is a plain error the owner
 * fixes by re-baking. Chosen above the ESP common-error range so it cannot collide
 * with an esp_err_t the transport already assigns a meaning to. */
#define ORB_THEME_UPLOAD_E_DUP  ((esp_err_t)0x0101F2)
/* The card already holds EXACTLY these bytes under that name (same size, every byte
 * equal): nothing was written and the scratch was dropped. A success, not a refusal —
 * an owner's re-send of an unchanged file is idempotent — but distinct from ESP_OK so
 * h_theme_upload can say "unchanged":true and the caller learns no bytes moved. The
 * app door's ORB_APP_UPLOAD_KEPT rule (bench F3) on the theme door: the identity tuple
 * (name, geom_crc, art_crc, serial) cannot see the header's bake stamps or the D43 P7
 * design carried after the banks, so a re-bake that changed only those was kept as the
 * old file while the reply said "stored". Chosen beside the other door codes, above
 * the ESP common-error range. */
#define ORB_THEME_UPLOAD_KEPT   ((esp_err_t)0x0101F5)
/* Verifies the whole .part file and renames it into place under the name its own
 * header carries (the filename is theme_id(header.name), never an upload argument).
 * Duplicate policy: an existing file is "unchanged" only when it is BYTE-IDENTICAL to
 * the one that arrived, and then ORB_THEME_UPLOAD_KEPT is returned. The identity
 * tuple (name + geom_crc/art_crc/serial) is a cheap first test only: a mismatch is
 * already "different", but a match must still pass the byte comparison. A DIFFERENT
 * file under an existing name — and an existing file the card cannot read, which is
 * never called identical — is refused with ORB_THEME_UPLOAD_E_DUP unless overwrite,
 * which replaces it. On failure nothing is committed and the
 * .part is removed, so a bad upload cannot be loaded by mistake. On success (ESP_OK,
 * or ORB_THEME_UPLOAD_KEPT) the
 * committed card stem is copied into `committed_id` (buffer ORB_THEME_HANDLE_MAX
 * + 1, may be NULL); orb_theme_upload_begin
 * already armed the slot invalid, so the caller re-stores this id (post_bundle) to land
 * the theme and reboot. */
esp_err_t orb_theme_upload_end(orb_theme_up_t **u, bool overwrite, const char **why,
                               char *committed_id);
void      orb_theme_upload_cancel(orb_theme_up_t **u);

/* The confirmed answer to a duplicate refusal, with no second body. upload_end keeps
 * the verified scratch (upload.part) when it answers ORB_THEME_UPLOAD_E_DUP, and one
 * one-shot token names it: orb_theme_staged_commit() is that token, empty when no
 * scratch waits. recommit() accepts an upload only carrying that token, re-verifies
 * the scratch from the card, and files it exactly as a completed upload would — so a
 * replaced theme crosses the radio once, not twice. Any error (ESP_ERR_NOT_FOUND for
 * a scratch that is gone or no longer tokened) means the caller must upload for real;
 * the bytes of the answer are never a client's guess: the token came from this
 * module's own RNG. */
esp_err_t orb_theme_upload_recommit(const char *token, const char **why,
                                    char *committed_id, uint32_t *bytes);
const char *orb_theme_staged_commit(void);   /* "" when nothing is staged */

/* True while an upload owns the card, so the status endpoint can answer instead of
 * blocking the httpd worker behind the write. */
bool orb_theme_upload_busy(void);

/* Put the copy-to-card progress on the glass. The upload is the longest wait an
 * owner sees with the dial frozen, and it used to name nothing: these park the
 * compositor the way the store's park does, black the panel, and draw the
 * overlay's stage frames until the body has landed. park() returns false if
 * the park could not take the glass (a resume raced it), in which case the
 * upload must proceed without the frames rather than fight the compositor; it
 * has already then returned the dial. Call park() after upload_begin succeeds
 * (the slot arms the moment the file opens, so the base-face promise is already
 * made), and unpark() on every refusal after it. A completed upload does NOT
 * unpark: the store the door queues takes the glass from here and reboots.
 *
 * `stage` names the wait in the one word the band shows: "copying" for the
 * card uploads this was built for, "updating" for the OTA push that borrowed
 * the same discipline, "rebooting" for the gap a POST /api/v1/reboot opens.
 * The overlay draws it as-is from its compiled font, so lowercase and short. */
bool orb_theme_upload_park(uint32_t total, const char *stage);
void orb_theme_upload_progress(uint32_t done, uint32_t total);
void orb_theme_upload_unpark(void);
/* F5 (v1.9.16c bench): the park after a kept confirm card (orb_confirm_ask_keep). The card
 * left the glass on home; `took` (from the ask) says it had pulled the glass off another
 * entry, which is then where the unpark goes back instead of home. */
bool orb_theme_upload_park_after_card(uint32_t total, const char *stage, bool took);
/* F5: end a park with a held last frame. `stage` non-empty paints that one line alone on
 * black first (a failed update's sentence); NULL keeps the frame on the glass as it is (a
 * staged update's full bar). The glass stays parked for hold_ms, then goes back exactly as
 * orb_theme_upload_unpark() would; a park that arrives meanwhile (the reboot's) takes the
 * parked glass over instead, and an unpark ends the hold at once. hold_ms 0 = unpark now. */
void orb_theme_upload_unpark_after(const char *stage, uint32_t hold_ms);

/** Delete one theme file from the card by its device-issued id (12 hex chars),
 *  resolved by walking the themes directory and re-verified against the file's
 *  header name. Never builds a path from the caller's string.
 *
 *  D38: deleting the theme an app is WEARING is also a deactivation — the copies and
 *  the choice go (clear_job), no reboot of the device. §63 narrowed what the app is
 *  left wearing: an installed app does not fall to its plain face while the card holds
 *  another theme for it. It wears its next theme — `next` (nullable, "" for no
 *  opinion) is the replacement the remover proposes, honoured only when the card holds
 *  that file for that same app, and otherwise the app's most recently added loadable
 *  theme is stored in its place, on the worker, and the app restarts onto it. Only
 *  with no theme left — or a store that refused — does it go bare, and only then is the
 *  gone message posted to the app.
 *
 *  `deactivating` (nullable) reads back true when the active theme was removed and the
 *  clear was queued; it reads false for an inactive theme, and false when the delete
 *  removed the wall's card file but the clear could not be queued (the face stands
 *  until the next store). The card file is unlinked before either, so the delete always
 *  lands. */
esp_err_t orb_theme_delete(const char *id, const char *next, bool *deactivating);

/** O4: an orb that changed owner removes every theme — each card file, then each app's
 *  stored theme and choice — in one jobs-worker job, so the previous owner's private designs
 *  don't leave with it. ESP_ERR_INVALID_STATE while another job is outstanding (try again).
 *  BF §12: `done` (or NULL) runs on the worker at the job's end, after one whole pass. */
esp_err_t orb_theme_post_reset_all(void (*done)(void));

/** v1.9.16 (owner, bench 27): the factory reset's theme half. Called before the theme module
 *  starts this boot (the deferred reset runs at the boot's top): when it starts, the pool is
 *  emptied instead of loaded, so no stored theme survives and no choice is re-seeded from one.
 *  The card copies go with the card erase; the OS art in `assets` is not the pool's. */
void orb_theme_wipe_pool_this_boot(void);

/** Deactivate the worn theme without touching any card file: erase the active
 *  slot's header and reboot onto the base face. The dial menu's "wear nothing"
 *  press. Refuses with ESP_ERR_INVALID_STATE if no theme is currently worn. */
esp_err_t orb_theme_deactivate(void);

/* ORB_THEME_SLOT_CAP is defined exactly once, in orb_bundle.h — the header the
 * format's readers and tools share — and reaches this file through the include
 * above. It names the ceiling a bundle's total art must fit within (Migration 1
 * made the whole 8 MB `assets` partition one slot). Do not re-declare it here
 * or in any tool: §7.4 is the record of what four restatements cost. */
