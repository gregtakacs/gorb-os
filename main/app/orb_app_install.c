/*
 * main/app/orb_app_install.c — the app installer (plan P4, §2/§3.2/D9).
 *
 * Two halves, split on the same line every sibling layer draws:
 *
 *   install_decide() is PURE — the cap, the quota, the slot assignment and the
 *   serial, decided over a header the reader already accepted and a slot state
 *   the caller read under the lock. tools/host_orbapp_install_test.py lifts it
 *   verbatim (the way host_orbapp_scan_test.py lifts row_decide) and drives it
 *   with the real writer's headers plus a synthetic over-cap / over-quota state,
 *   so the ordering the device depends on is pinned off the board.
 *
 *   orb_app_install() is the ladder — resolve by walk, re-verify identity inside
 *   the card lock, checksum the whole payload OFF the card, then and only then
 *   erase, copy the geometry, read it back and CRC it FROM the partition, and
 *   write the slot header last. It mirrors orb_theme_install_bundle() (orb_theme.c:1456)
 *   and inherits that function's card-lock discipline whole: this runs on the
 *   worker task (posted through orb_jobs), never on the LVGL task or the httpd
 *   task, and it never takes the mutex a lock holder is already holding. The
 *   one thing that makes a slot live is the header write (D9); a copy torn by a
 *   power cut or a pulled card has no header and so reads as an ABSENT app, never
 *   as corrupt art, and the boot ladder falls back rather than drawing it.
 *
 *   Grants are NOT written here (D19): orb_app_install fills orb_app_t.caps from
 *   the manifest and never a grant word, so an absent orb.grants means
 *   as-declared for the new app exactly as the broker already reads it.
 */
#include "orb_app_install.h"

#include <stdio.h>
#include <string.h>

#include "orb_svc.h"   /* ORB_CFG_QUOTA_BYTES, ORB_SET_STRING, orb_setting_desc_t */
#include "orb_app_wasm.h"
#include "orb_app_net.h"   /* orb_app_cred_forget: uninstall erases the app's secrets (§43) */  /* P7.4: orb_wasm_loaded/_load/_bind_app for the load rung */
#include "input_router.h"  /* D38: input_router_request — the task-safe home switch */
#include "orb_rotation.h"  /* §68: an uninstalled idle app leaves the setting at Dim */
#include "../gallery/orb_photo.h"   /* §71.6: orb_photo_forget — uninstall lets the engine go */
#include "lvgl.h"          /* §63: lv_async_call — a landed install builds its face on the LVGL task */
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

/* How long the uninstall door waits for its own home request to land on the
 * glass. The router poll runs every 10 ms; 1500 ms is two orders of margin for
 * a dial mid-frame, and it bounds the one httpd worker rather than hanging it. */
#define UNHOME_WAIT_MS 1500

#define APPS_STR_WORST ((uint32_t)sizeof(((orb_setting_desc_t *)0)->def_str))
#define APPS_NUM_WORST 4u   /* one nvs_set_u32 value: int/enum/toggle */

/* The pure decision. It fills v->why and returns false to refuse; on accept it
 * has chosen the slot and the serial. The gates are ordered so the cheapest and
 * most specific refusal wins: an oversized geometry is said before the cap is
 * counted, so a 9th app that is ALSO too big is refused for its size — the one
 * the owner can act on without uninstalling anything. */
bool install_decide(const orbapp_hdr_t *h, const orbapp_install_slots_t *sl,
                    orbapp_install_verdict_t *v)
{
    v->accept = false;
    v->slot = -1;
    v->reinstall = false;
    v->serial = 0;
    v->cfg_worst = 0;
    v->why[0] = '\0';

    /* Gate 1 — the manifest+geometry+code prefix the slot must hold. The blob
     * copied into a slot is the container's bytes [0, region_end): header, the
     * settings table the reader unpacked, the geometry the app draws from, and —
     * since P7 — the wasm code region that rides the sector-aligned slot art's
     * payload vacated. D27 is that "a module that cannot fit never writes a byte of
     * flash", so the code region enters this arithmetic and an oversized module is
     * refused before the erase, not after a slot is spent. Since D21 (§0.9) no art
     * term enters: the reader refuses any container with art bytes before here. The
     * reader already capped code_size at ORBAPP_CODE_BYTES_MAX, so the max() term
     * fires only if that cap and the slot geometry drift apart. == cap is ACCEPTED:
     * the last word before the header sector. */
    uint64_t blob = (uint64_t)h->geom_off + h->geom_size;
    if (h->code_size) {
        const uint64_t code_end = (uint64_t)h->code_off + h->code_size;
        if (code_end > blob)
            blob = code_end;
    }
    if (blob > (uint64_t)APPS_SLOT_GEOM_CAP) {
        snprintf(v->why, sizeof v->why,
                 "its manifest, geometry and code are %llu B: a slot holds %u B —"
                 " re-bake the app smaller",
                 (unsigned long long)blob, (unsigned)APPS_SLOT_GEOM_CAP);
        return false;
    }

    /* Gate 1b — D27's memory ceiling, enforced off the board's real budget before
     * the erase. The reader already refused a bound past ORBAPP_WASM_MEM_MAX, so
     * this is the defensive twin the host suite drives: a code-bearing app whose
     * declared linear memory this build cannot allocate never gets a slot to try,
     * and the refusal names the ceiling so the owner can act on it. */
    if (h->wasm_mem_max > (uint32_t)ORBAPP_WASM_MEM_MAX) {
        snprintf(v->why, sizeof v->why,
                 "declares a %u B wasm memory bound past the %u B this build gates "
                 "at (D27) — re-package it smaller",
                 (unsigned)h->wasm_mem_max, (unsigned)ORBAPP_WASM_MEM_MAX);
        return false;
    }


    /* Gate 2 — the config quota, priced at the declared settings' NVS worst case
     * (§9.4 item 4). A STRING can be written to its full def_str width at runtime,
     * so it is charged there and not at its default's length; an int/enum/toggle
     * costs the four bytes nvs_set_u32 stores. A legal manifest fits this by
     * construction (16 rows x 32 B = 512 B < the 2048 B quota), so the refusal is
     * the defensive boundary the host suite drives by re-pricing the quota —
     * the installer refuses the PACKAGE here, before the erase, so an app that
     * could never store its own settings is never given a slot to try. */
    uint32_t worst = 0;
    const int n = (sl->n_settings > (int)ORBAPP_SETTINGS_MAX)
                      ? (int)ORBAPP_SETTINGS_MAX : sl->n_settings;
    for (int i = 0; i < n; i++) {
        const orb_setting_desc_t *s = &sl->settings[i];
        worst += (s->type == ORB_SET_STRING) ? APPS_STR_WORST : APPS_NUM_WORST;
    }
    v->cfg_worst = worst;
    if (worst > ORB_CFG_QUOTA_BYTES) {
        snprintf(v->why, sizeof v->why,
                 "its %d setting(s) need %u B against the %d B app quota — "
                 "uninstall one that declares less",
                 n, (unsigned)worst, ORB_CFG_QUOTA_BYTES);
        return false;
    }

    /* Gate 3 — the cap (B5) and the slot that follows from it. A slug already
     * installed is a REUSE, not a new install: it does not bill the cap and it
     * keeps its slot's serial, so re-copying the same app can never be the thing
     * that fills the dial or moves the broker's grant word. A new slug must find
     * room among the 8 slots, and the cap is hard — the answer to the 9th names
     * the number. */
    if (sl->existing_slot >= 0) {
        if (sl->existing_slot >= APPS_N_SLOTS) {
            snprintf(v->why, sizeof v->why, "its slot number is out of range");
            return false;
        }
        v->accept = true;
        v->reinstall = true;
        v->slot = sl->existing_slot;
        v->serial = sl->slot_serial[sl->existing_slot];   /* kept, not bumped */
        return true;
    }

    if (sl->installed_count >= APPS_N_SLOTS) {
        snprintf(v->why, sizeof v->why,
                 "the dial already holds %d apps — uninstall one to make room",
                 (int)sl->installed_count);
        return false;
    }

    int free_slot = -1;
    for (int i = 0; i < APPS_N_SLOTS; i++)
        if (!sl->slot_used[i]) { free_slot = i; break; }
    if (free_slot < 0) {
        snprintf(v->why, sizeof v->why,
                 "the dial already holds %d apps — uninstall one to make room",
                 (int)sl->installed_count);
        return false;
    }

    v->accept = true;
    v->reinstall = false;
    v->slot = free_slot;
    v->serial = sl->slot_serial[free_slot] + 1u;   /* fresh slot: 0+1; a stale
                                                    * slot keeps counting up */
    return true;
}

/* v1.9.8 (Bronze, 2026-11-28): is the container about to go into a slug's own slot a
 * DIFFERENT build from the one that slot held? Two consecutive crashes mark a slot
 * "FAILED until reinstall" (orb_svc.c), and that word lives in NVS per slot, so before
 * this a new build of the app went into the slot and inherited the old build's verdict:
 * the promise said reinstall, the reinstall changed nothing. A new build earns a clean
 * fault record; the identical bytes again (the menu's re-copy of the same card) keep it,
 * because nothing about the code that crashed has changed. The build is the D37/S6
 * identity tuple the upload's duplicate policy compares (geometry, the code pair, the
 * editor, the release stamp); serial is the slot's, kept on reuse, so it says nothing
 * about the build. An unknown previous build (`was` NULL or !known) is a new one. PURE:
 * host_install_faults_test.py lifts it. */
bool install_new_build(const orbapp_build_t *was, const orbapp_hdr_t *h)
{
    if (!was || !was->known) return true;
    return was->geom_crc != h->geom_crc || was->code_crc != h->code_crc ||
           was->code_size != h->code_size || was->editor_crc != h->editor_crc ||
           strcmp(was->version, h->version) != 0;
}

/* =========================================================================== *
 * The device half. Nothing below install_decide() is lifted by the host suite —
 * it is the ladder that mirrors orb_theme_install_bundle() (orb_theme.c:1456), reached
 * only from the worker task. It keeps that function's three card rules whole:
 * every path that opens a file on /sd takes the one card lock itself, never
 * through a helper that already holds it; the WHOLE payload checksums off the
 * card before the first erase; and the slot header goes last, so a torn copy
 * reads absent rather than corrupt (D9).                                     *
 * =========================================================================== */
#include <errno.h>
#include <fcntl.h>
#include <stdlib.h>          /* calloc/free for the upload state */
#include <unistd.h>
#include <sys/stat.h>        /* K1-3: fstat — the card file's full length for the checker */
#include <dirent.h>          /* M1f: the boot's card sweep */

#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_partition.h"
#include "esp_rom_crc.h"
#include "esp_timer.h"

#include "app/orb_app_scan.h"   /* the ("orb","apps") source id + dir + ext */
#include "orb_jobs.h"           /* orb_app_install_post's worker posting */
#include "sd/orb_files.h"       /* the OS owns the walk; this interprets it */
#include "sd/orb_sd.h"          /* lock/unlock, mounted, name_ok, path */
#include "app/orb_app_seal.h"   /* K1-3: the seal's pack/parse and the boot rule */
#include "orb_sig.h"            /* K1-3: the install-time signature check */
#include "orb_tls_mem.h"        /* F2: the scoped PSRAM switch around that check */
#include "orb_sigstore.h"       /* K1-3: developer mode, the legacy list, the downlog */
#include "orb_version.h"        /* K1-3: the one version order */
#include "orb_confirm.h"        /* K1-3: the knob's ask on a LAN downgrade */
#include "mbedtls/sha256.h"     /* K1-3: the code region's hash, stored in the seal */
#include "app/orb_svc.h"        /* orb_svc_note_refused: a held row says why */
#include "orb_cardenc.h"        /* M1f: a paid app's card file, encrypted to this orb */
#include "orb_licence.h"        /* M1f: the licence rules and their words */
#include "orb_studio.h"         /* v1.9.16 bench round 2: an app-list change is told to the site */
#include "app/orb_app_licence.h" /* M1f: the licence store */
#include "esp_mac.h"            /* M1f: the base MAC the card key derives from */
#include "esp_random.h"         /* M1f: a fresh salt and nonce per encrypted file */
#if __has_include("esp_attr.h")
#include "esp_attr.h"
#endif
#ifndef EXT_RAM_BSS_ATTR
#define EXT_RAM_BSS_ATTR                    /* the host build */
#endif

static const char *TAG = "appinstall";

/* The app upload's scratch name (orb_app_upload_begin's, below), here for the boot sweep too. */
#define APPS_SCRATCH "upload.part"

/* What the last install attempt was on and what it failed with — the two
 * accessors the /apps refresh reads so the page shows the same words the dial
 * would (orb_theme.c's s_try_id/s_try_why rule). */
static char s_try_stem[ORB_SD_NAME_MAX + 1];
static char s_try_why[128];

const char *orb_app_install_try_stem(void) { return s_try_stem; }
const char *orb_app_install_try_why(void)  { return s_try_why; }

static void try_note(const char *stem, const char *why)
{
    snprintf(s_try_stem, sizeof s_try_stem, "%s", stem ? stem : "");
    snprintf(s_try_why, sizeof s_try_why, "%s", why ? why : "");
}

/* i6-1 F7: the machine code word beside the sentence, for the /apps row. */
EXT_RAM_BSS_ATTR static char s_try_code[32];   /* PSRAM (integration-9) */

const char *orb_app_install_try_error(void) { return s_try_code; }

static void try_code_note(const char *code)
{
    snprintf(s_try_code, sizeof s_try_code, "%s", code ? code : "");
}

/* defined with the rendezvous below (the ==ANSWER-BEGIN== block). */
static void ans_refuse(const char *code, int http);

/* The 4 KB stream buffer, INTERNAL because it is the source/sink of the flash
 * driver's own DMA and (on the card side) the SDMMC one — the exact reason
 * orb_theme.c:742 reserves it internal and not in PSRAM. */
static uint8_t *s_chunk;
#define APPS_CHUNK_BYTES 4096            /* the ask */
#define APPS_CHUNK_MIN   1024            /* below this the copy is mostly command overhead */
static uint32_t  s_chunk_bytes;          /* what the heap granted; every clamp site reads THIS */

/* The size is a ladder, not a constant, because the board's real budget does not
 * contain 4 KB contiguous after association: the measured steady state is
 * `internal free=8,139 largest=3,328` (orb_net's own heap line), and this module's
 * flat 4 KB ask refused the install on exactly the wall orb_theme.c records at
 * §16.1. Granting 2 KB costs four extra round trips per 8 KB copied; the SPI clock,
 * not the chunk, is the floor. Below 1 KB the command overhead leads the data, so
 * the ladder stops — the same three rungs and the same reasoning as
 * orb_theme.c's ensure_chunk(). */
static esp_err_t ensure_chunk(void)
{
    if (s_chunk) return ESP_OK;
    for (uint32_t n = APPS_CHUNK_BYTES; n >= APPS_CHUNK_MIN; n /= 2) {
        s_chunk = heap_caps_malloc(n, MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
        if (s_chunk) { s_chunk_bytes = n; return ESP_OK; }
    }
    return ESP_ERR_NO_MEM;
}

/* Give the buffer back. Bench F8 item 3: the first install used to keep up to 4 KB of
 * internal RAM for the rest of the boot (only the boot resolver ever freed it), on a
 * board whose steady state measured 6-8 KB internal free with a 3.3-3.8 KB largest
 * block — half of what lwIP and the K2 gate allocate from. Every card install ends in
 * install_close(), which calls this before it gives the card lock back (every s_chunk
 * user holds that lock, so no reader is mid-chunk); the memory front calls it itself.
 * The next ensure_chunk() climbs the same 4 KB / 2 KB / 1 KB ladder again. */
static void chunk_release(void)
{
    if (s_chunk) heap_caps_free(s_chunk);
    s_chunk = NULL;
    s_chunk_bytes = 0;
}

/* The apps partition found by label — the sibling of art_bank_partition(), but
 * looked up here because this is the only layer that writes the label in
 * partitions.csv (offset 0xF30000 size 0xD0000, §43). NULL means a board whose
 * partition table predates P4: the honest answer is NOT_FOUND, not a crash. */
static const esp_partition_t *apps_partition(void)
{
    return esp_partition_find_first(ESP_PARTITION_TYPE_DATA,
                                    ESP_PARTITION_SUBTYPE_ANY,
                                    APPS_PARTITION_NAME);
}

/* Read n bytes at *io_pos with pread, never read: the installer walks one fd at
 * two cursors (header, then the prefix copy), and a shared offset across them is
 * the bug orb_theme.c:771 documents. */
static ssize_t rd_at(int fd, size_t *io_pos, uint8_t *dst, size_t n)
{
    size_t done = 0;
    while (done < n) {
        const ssize_t got = pread(fd, dst + done, n - done, (off_t)(*io_pos + done));
        if (got < 0) return -1;
        if (got == 0) break;
        done += (size_t)got;
    }
    *io_pos += done;
    return (ssize_t)done;
}

/* ---- the read source: a card fd, or a container already in memory ----------
 *
 * The ladder's gates are the ladder — resolve by walk, full-payload CRC off the
 * sink, erase, copy, read-back CRC, header last (D9). Only the WHERE differs: a
 * card app arrives at <stem>.orbapp and reads through one locked fd; a memory
 * source hands the ladder bytes the caller already holds, read straight from
 * flash-mapped .rodata. One source struct, one ladder, and the two cannot drift
 * apart — which is why the D36 seed ships no in-image apps: the card path is
 * the only shipped caller. A mem-source install takes no card lock and owns no
 * fd; install_close() only closes what the source opened. */
typedef struct {
    int              fd;        /* card path: the open fd; -1 for a memory source */
    const uint8_t   *mem;       /* memory path: the container's byte 0; NULL for the card */
    size_t           mem_len;   /* valid bytes at mem */
    bool             locked;    /* memory sources never own the card lock */
    bool             enc;       /* M1f: the card file is encrypted; reads go through s_enc */
} appsrc_t;

/* ---- M1f: a paid app's card file, encrypted to this orb (m1f-licence-design.md §3) ------
 *
 * One encrypted file is open at a time, and only under the card lock (the walk, the
 * install, the editor doors), so the state is one static in PSRAM, not an allocation: the
 * walk's callback contract forbids allocating. The ladder above never knows: src_read and
 * src_len answer the PLAINTEXT, so the header ladder, K1's check, the payload CRCs, the
 * copy and the seal hash run over exactly the bytes they run over for a free file. */
EXT_RAM_BSS_ATTR static orb_enc_t s_enc;
EXT_RAM_BSS_ATTR static uint8_t   s_enc_ct[ORB_ENC_CHUNK + ORB_ENC_TAG];
EXT_RAM_BSS_ATTR static uint8_t   s_enc_pt[ORB_ENC_CHUNK];
static orb_enc_reader_t           s_enc_rd;
static uint8_t                    s_korb[32];
static bool                       s_korb_ok;

static const uint8_t *card_key(void)
{
    if (!s_korb_ok) {
        uint8_t mac[6];
        if (esp_read_mac(mac, ESP_MAC_BASE) != ESP_OK) return NULL;
        orb_enc_orb_key(mac, s_korb);
        s_korb_ok = true;
    }
    return s_korb;
}

static int enc_fd_read(void *ctx, uint64_t off, void *dst, size_t n)
{
    const appsrc_t *s = (const appsrc_t *)ctx;
    size_t done = 0;
    while (done < n) {
        const ssize_t got = pread(s->fd, (uint8_t *)dst + done, n - done, (off_t)(off + done));
        if (got <= 0) return -1;
        done += (size_t)got;
    }
    return 0;
}

/* Look at a card fd: an encrypted file attaches the decrypting reader (NULL), a plain one
 * leaves the source as it was (NULL), and an encrypted file this orb cannot read says
 * which words (another orb's, or damaged). The card lock is held by the caller. */
static const char *src_card_attach(appsrc_t *s, const char *stem)
{
    uint8_t hdr[ORB_ENC_HDR];
    s->enc = false;
    if (s->fd < 0) return NULL;
    const ssize_t got = pread(s->fd, hdr, sizeof hdr, 0);
    if (got < 8 || !orb_enc_is_sealed(hdr)) return NULL;        /* a plain container */
    struct stat st;
    const uint8_t *k = card_key();
    if (got != (ssize_t)sizeof hdr || fstat(s->fd, &st) != 0 || st.st_size < 0 || !k)
        return orb_lic_word("orb.lic.card-damaged");
    orb_enc_close(&s_enc);
    const orb_enc_result_t r = orb_enc_open(&s_enc, k, stem, hdr, (uint64_t)st.st_size, ORB_APP_UPLOAD_MAX);
    if (r != ORB_ENC_OK) {
        orb_enc_close(&s_enc);
        return orb_lic_word(r == ORB_ENC_OTHER_ORB ? "orb.lic.card-other-orb" : "orb.lic.card-damaged");
    }
    orb_enc_reader_init(&s_enc_rd, &s_enc, enc_fd_read, s, s_enc_ct, s_enc_pt);
    s->enc = true;
    return NULL;
}

static void src_card_detach(appsrc_t *s)
{
    if (s->enc) orb_enc_close(&s_enc);
    s->enc = false;
}


static ssize_t src_read(const appsrc_t *s, size_t pos, uint8_t *dst, size_t n)
{
    if (s->enc) {
        if (pos >= s_enc.plain_len) return 0;
        if (n > s_enc.plain_len - pos) n = s_enc.plain_len - pos;
        s_enc_rd.ctx = (void *)s;                  /* F13: a resumed source reopened its fd */
        return orb_enc_pread(&s_enc_rd, pos, dst, n) == ORB_ENC_OK ? (ssize_t)n : -1;
    }
    if (s->fd >= 0) {
        size_t p = pos;
        return rd_at(s->fd, &p, dst, n);
    }
    if (pos >= s->mem_len) return 0;
    if (pos + n > s->mem_len) n = s->mem_len - pos;
    memcpy(dst, s->mem + pos, n);
    return (ssize_t)n;
}

/* The whole length of a source: the file's size off the open fd (the card lock
 * the copy already holds covers it, docs/specs/k1-3-app-install.md), or the
 * bytes a memory source was handed. The signature checker bounds every offset
 * against this before it reads. */
static size_t src_len(const appsrc_t *s)
{
    if (s->enc) return s_enc.plain_len;
    if (s->fd >= 0) {
        struct stat st;
        if (fstat(s->fd, &st) != 0 || st.st_size < 0) return 0;
        return (size_t)st.st_size;
    }
    return s->mem_len;
}

int orb_app_card_head(int fd, const char *stem, void *hdr, size_t n, uint32_t *plain_size,
                      const char **why)
{
    appsrc_t s = { .fd = fd, .locked = false };   /* the walk owns the lock */
    *plain_size = 0;
    *why = NULL;
    const char *ew = src_card_attach(&s, stem);
    if (ew) { *why = ew; return -1; }
    if (s.enc) *plain_size = s_enc.plain_len;
    const ssize_t got = src_read(&s, 0, (uint8_t *)hdr, n);
    src_card_detach(&s);
    if (got < 0) { *why = orb_lic_word("orb.lic.card-damaged"); return -1; }
    return (int)got;
}

/* The checker's reader over either source: its contract is 0 for a full read,
 * which is src_read's byte count seen through that lens. */
static int sig_src_read(void *ctx, size_t off, void *dst, size_t n)
{
    return src_read((const appsrc_t *)ctx, off, (uint8_t *)dst, n) == (ssize_t)n ? 0 : -1;
}

/* D36 (§0.11): the in-image factory containers are gone. The firmware ships no
 * apps; the hub seeds the clock and the HSB editor onto the card as ordinary
 * .orbapp files, and they arrive through orb_app_install below exactly like
 * every other app. orb_app_install_image stays as the memory-source front the
 * sentinel pins and any future in-image source would use — with no shipped
 * caller, on purpose. */

/* One place to fail: the page shows why, the log shows the same sentence, and
 * the caller gets the esp_err_t that decides whether a reboot is needed
 * (orb_theme.c:1443's install_failed, same shape). */
static esp_err_t install_failed(esp_err_t e, const char *w, char *why, size_t whysz)
{
    if (why && whysz) snprintf(why, whysz, "%s", w ? w : "install failed");
    ESP_LOGW(TAG, "install: %s", w ? w : "install failed");
    return e;
}

/* Read and decode the header block from an already-open, already-locked fd, then
 * run the reader's full ladder — parse (magic/CRC), the semantic check with the
 * filename stem in the identity triple, and the file's own placement rule the
 * copy depends on for geom_off/geom_size. Returns NULL on success or the reader's
 * own sentence. The caller owns the fd. When `raw` is non-NULL it also copies the
 * ORBAPP_HDR_WORDS little-endian words it validated, so the installer writes the
 * slot header VERBATIM — the same bytes whose hdr_crc just passed — rather than
 * re-encoding the decoded struct, which is the field-by-field drift the whole
 * reader/writer/host mirror exists to prevent. */
static const char *read_and_check_header(const appsrc_t *s, orbapp_hdr_t *h, const char *stem,
                                         uint32_t *raw)
{
    uint32_t hdr[ORBAPP_HDR_WORDS];
    if (src_read(s, 0, (uint8_t *)hdr, sizeof hdr) != (ssize_t)sizeof hdr)
        return "the file ends inside its own header block — re-copy it onto the card";

    /* STATIC, like s_try_why above: the return value is the caller's refusal
     * sentence and outlives this frame — the upload door snprintfs it into the
     * 422 body after close() and the unlock have both reused the stack. The P4b
     * bench watched a live D21 refusal arrive as `#\x04\x06` for exactly that
     * reason. One validator per task (install on the worker, upload on httpd,
     * each serialised by its own slot), so one static per validator is safe. */
    static char why[160];
    const char *r = orbapp_parse_header(hdr, h, why, sizeof why);
    if (r) return r;

    /* A card install cross-checks the filename stem against the header (the C11
     * triple); a memory source HAS no filename, and its identity is the slug it
     * declares — which the writer already insisted the stem match at bake time,
     * and the freshness sentinel re-asserts every run. So a NULL stem means
     * "the header's own slug is the stem", the same equality, checked not skipped. */
    char fname[ORBAPP_SLUG_MAX + 16];
    snprintf(fname, sizeof fname, "%s%s", stem ? stem : h->slug, ORB_APP_EXT);
    r = orbapp_check_header(h, 0, false, fname, why, sizeof why);
    if (r) return r;

    /* The placement rule is the one the copy indexes by: geom_off must sit past
     * the header and the settings table, so a file whose parts are misplaced is
     * refused here, before any byte of it reaches a slot. */
    r = orbapp_check_file_layout(h, why, sizeof why);
    if (r) return r;

    if (raw) memcpy(raw, hdr, sizeof hdr);
    return NULL;
}



/* The geometry CRC, checksummed OFF the card, the way the writer emitted it:
 * crc32 starting at 0 the way zlib.crc32 / esp_rom_crc32_le compose them
 * (orbapp.py's order). The ART CRC is not read — D21 (§0.9): the reader has
 * already refused any container that ships art bytes or carries a non-empty art
 * crc before this runs, so there is no second payload left to check. Mirrors the
 * theme door's verify_bundle3() (orb_theme.c) minus the geometry COUNT check — that belongs
 * to the painter and lands with P5's compositor, not the byte-for-byte checksum the
 * copy needs. */
static const char *verify_payload(const appsrc_t *s, const orbapp_hdr_t *h)
{
    if (ensure_chunk() != ESP_OK) return "out of memory for the card read buffer";

    uint32_t crc = 0;
    size_t pos = h->geom_off, left = h->geom_size;
    while (left) {
        const size_t want = left > s_chunk_bytes ? s_chunk_bytes : left;
        if (src_read(s, pos, s_chunk, want) != (ssize_t)want)
            return "the file is shorter than its geometry claims — re-copy it";
        crc = esp_rom_crc32_le(crc, s_chunk, (uint32_t)want);
        pos += want; left -= want;
    }
    if (crc != h->geom_crc)
        return "the geometry does not match its checksum — re-copy the file onto the card";

    /* P7 (D20/D27): the code region is a second payload, copied into the slot by
     * copy_prefix just as the geometry is, so it gets the same OFF-CARD checksum
     * before the erase — a module that would arrive corrupt on the dial must be
     * refused here and never cost a slot. D27's promise is that a module which
     * cannot fit or cannot trust its own bytes "never writes a byte of flash", and
     * the geometry's crc32 is checked exactly this way; the code's is now its twin.
     * A native app has code_size 0 and skips this whole block, so the pre-P7 verify
     * is byte-for-byte what it was. */
    if (h->code_size) {
        crc = 0;
        pos = h->code_off;
        left = h->code_size;
        while (left) {
            const size_t want = left > s_chunk_bytes ? s_chunk_bytes : left;
            if (src_read(s, pos, s_chunk, want) != (ssize_t)want)
                return "the file is shorter than its code claims — re-copy it";
            crc = esp_rom_crc32_le(crc, s_chunk, (uint32_t)want);
            pos += want; left -= want;
        }
        if (crc != h->code_crc)
            return "the code does not match its checksum — re-copy the file onto the card";
    }
    /* D37: the editor region is checksummed here, over the card, and then NOT
     * copied — the one place in the install path that reaches past the installed
     * prefix, and deliberately so (§4.2). This is a store-time verify: the card
     * keeps the bytes, no slot ever holds them, and the sentence below therefore
     * refuses the whole upload rather than degrading one app's face. The reason a
     * corrupt editor must stop the install instead of riding along unnoticed is
     * that the container's own claim is that it ships an editor; a door that
     * accepted a file whose editor could not be read would be reporting a
     * capability the hub would then fail to serve, hours later, with no
     * explanation left to give. A native app with no region skips the whole
     * block, exactly as the code check above does, so no pre-D37 container's
     * install path changes by one byte. */
    if (h->editor_size) {
        crc = 0;
        pos = h->editor_off;
        left = h->editor_size;
        while (left) {
            const size_t want = left > s_chunk_bytes ? s_chunk_bytes : left;
            if (src_read(s, pos, s_chunk, want) != (ssize_t)want)
                return "the file is shorter than its editor claims — re-copy it";
            crc = esp_rom_crc32_le(crc, s_chunk, (uint32_t)want);
            pos += want; left -= want;
        }
        if (crc != h->editor_crc)
            return "the editor does not match its checksum — re-copy the file onto the card";
    }
    return NULL;
}

/* ---- resolve-by-stem, then open-and-re-verify under the lock ----------------
 *
 * Two passes, both required, mirroring card_open_verified_id (orb_theme.c:997):
 * pass one is orb_files_walk's (it owns the card lock and hands the callback an
 * open fd), which proves a file named <stem>.orbapp exists AND survives the
 * header ladder, so a file swapped into its place between listing and install
 * cannot install. Pass two opens the stem's own validated path under a fresh
 * lock and re-runs the header ladder — the bytes this call then reads are the
 * ones that passed, not the ones the laptop may have edited in between. */
typedef struct {
    const char *want;      /* the stem being resolved */
    bool        found;     /* an entry with that stem appeared */
    bool        verified;  /* it survived the header ladder */
} resolve_t;

static bool resolve_entry(void *arg, const orb_file_rec_t *rec, int fd)
{
    resolve_t *r = arg;
    if (strcmp(rec->name, r->want) != 0) return false;   /* keep looking */
    r->found = true;
    appsrc_t s = { .fd = fd, .locked = false };          /* the walk owns the lock */
    orbapp_hdr_t h;
    const char *bad = src_card_attach(&s, r->want);      /* M1f: an encrypted file reads through */
    if (!bad) bad = read_and_check_header(&s, &h, r->want, NULL);
    src_card_detach(&s);
    r->verified = (bad == NULL);
    return false;   /* one match is enough; stop the walk */
}

/* Returns an open fd with the card lock HELD, plus the decoded header and its raw
 * words, or -1 and the reason (the caller owns the fd and the lock together,
 * released by install_close()). Mirrors the pair orb_theme.c's card_open/card_close
 * run. */
static int open_verified_stem(const orbapp_hdr_t **h_out, orbapp_hdr_t *h_storage,
                              uint32_t *raw_out, const char *stem, const char **why)
{
    *why = NULL;
    *h_out = NULL;
    const orb_file_src_t *src = orb_files_src(ORB_APP_SCAN_SLUG, ORB_APP_SCAN_ID);
    if (!src) { ans_refuse("not_found", 404); *why = "no \"apps\" file source declared"; return -1; }
    /* The mount check goes HERE, before the lock, exactly as orb_theme.c:947
     * learns it the hard way: orb_sd_ensure_mounted() takes the same non-recursive
     * mutex the walk and this open then need, so calling it inside the lock dead-
     * locks the one httpd worker with the dial still ticking. */
    if (orb_sd_ensure_mounted() != ESP_OK) { ans_refuse("not_found", 404); *why = orb_sd_why(); return -1; }
    if (!orb_sd_name_ok(stem))            { ans_refuse("not_found", 404); *why = "that is not a usable app name"; return -1; }

    /* Pass one: the walk proves the file exists and passes the header ladder. It
     * takes the lock itself, so it runs OUTSIDE ours. */
    resolve_t r = { .want = stem, .found = false, .verified = false };
    if (orb_files_walk(src, resolve_entry, &r, NULL) < 0) { ans_refuse("not_found", 404); *why = "no card in the socket"; return -1; }
    if (!r.found)    { ans_refuse("not_found", 404); *why = "no such app on the card"; return -1; }
    if (!r.verified) { ans_refuse("bad_file", 422); *why = "that file failed the app reader — see the /apps row"; return -1; }

    /* Pass two: open by the validated path under our own lock and re-run the
     * header ladder, so the bytes the copy reads are the bytes that passed. */
    char path[ORB_SD_PATH_MAX];
    orb_sd_lock();
    if (!orb_files_path(src, stem, path, sizeof path)) {
        orb_sd_unlock(); *why = "that is not a usable app name"; return -1;
    }
    const int fd = open(path, O_RDONLY);
    if (fd < 0) {
        orb_sd_unlock();
        if (errno == ENOENT) ans_refuse("not_found", 404);
        *why = errno == ENOENT ? "no such app on the card" : "cannot open the app file";
        return -1;
    }
    appsrc_t hsrc = { .fd = fd, .locked = true };         /* the fd carries the lock */
    const char *bad = src_card_attach(&hsrc, stem);       /* M1f: an encrypted file reads through */
    if (!bad) bad = read_and_check_header(&hsrc, h_storage, stem, raw_out);
    src_card_detach(&hsrc);
    if (bad) { close(fd); orb_sd_unlock(); ans_refuse("bad_file", 422); *why = bad; return -1; }
    *h_out = h_storage;
    return fd;
}

/* Release both together — the fd and the one card lock — never separately, the
 * way card_close() (orb_theme.c:956) owns both. */
static void install_close(int fd)
{
    if (fd >= 0) close(fd);
    chunk_release();            /* F8: the read buffer is the install's, not the boot's */
    orb_sd_unlock();
}

/* ---- F13: the card comes off for the knob ask ------------------------------
 *
 * A LAN downgrade waits up to a minute on the knob. Holding the card lock through that
 * wait stalled the one httpd task on the first request that needed the card (Bronze,
 * 2026-11-20: every request timed out for the whole ask). So the ladder parks the card
 * before the ask and resumes it after, and the decisive check runs inside the second
 * hold: the same name opens to the same length and the same SHA-256 the first hold
 * hashed, which makes it the very bytes every check above passed. The read buffer
 * (s_chunk) stays allocated across the park: its only users run on this same orb_jobs
 * worker, which is the task waiting on the knob. No heap, no static: a digest and a
 * hash context on this worker's stack, the digest through the existing read buffer. */
static esp_err_t src_digest(const appsrc_t *s, size_t len, uint8_t out[32])
{
    if (ensure_chunk() != ESP_OK) return ESP_ERR_NO_MEM;
    mbedtls_sha256_context sha;
    mbedtls_sha256_init(&sha);
    esp_err_t e = (mbedtls_sha256_starts(&sha, 0) == 0) ? ESP_OK : ESP_FAIL;
    for (size_t off = 0; e == ESP_OK && off < len; ) {
        const size_t want = (len - off > s_chunk_bytes) ? s_chunk_bytes : len - off;
        if (src_read(s, off, s_chunk, want) != (ssize_t)want ||
            mbedtls_sha256_update(&sha, s_chunk, want) != 0)
            e = ESP_FAIL;
        off += want;
    }
    if (e == ESP_OK && mbedtls_sha256_finish(&sha, out) != 0) e = ESP_FAIL;
    mbedtls_sha256_free(&sha);
    return e;
}

/* Give the card back for the ask: the fd closes first (another task may rename an upload
 * over this very file while we wait, and a FATFS handle must not outlive its entry),
 * then the lock. */
static void card_park(appsrc_t *s)
{
    src_card_detach(s);          /* M1f: card_resume attaches the reopened file again */
    close(s->fd);
    s->fd = -1;
    orb_sd_unlock();
}

/* Take the card back and reopen the same name. NULL when it holds the same bytes the
 * first hold hashed (len0, dig0); otherwise what moved. The lock is held on return
 * whatever the answer, so install_close's one unlock stays balanced. */
static const char *card_resume(appsrc_t *s, const char *stem, size_t len0, const uint8_t dig0[32])
{
    orb_sd_lock();
    const orb_file_src_t *fs = orb_files_src(ORB_APP_SCAN_SLUG, ORB_APP_SCAN_ID);
    char path[ORB_SD_PATH_MAX];
    if (!fs || !orb_files_path(fs, stem, path, sizeof path)) return "its name no longer resolves";
    s->fd = open(path, O_RDONLY);
    if (s->fd < 0) return "the file is gone";
    const char *ew = src_card_attach(s, stem);   /* M1f: the same reader as the first hold */
    if (ew) return ew;
    if (src_len(s) != len0) return "its length changed";
    uint8_t dig[32];
    if (src_digest(s, len0, dig) != ESP_OK) return "it could not be read back";
    if (memcmp(dig, dig0, sizeof dig) != 0) return "its bytes changed";
    return NULL;
}

/* ---- the slot ledger read + the flash copy --------------------------------- *
 * Every function here runs with the card lock already held (the caller opened
 * through open_verified_stem), and touches flash — never the card mutex again.
 * esp_partition_read on the header block mirrors card_open_verified_id3 (orb_theme.c):
 * read, not mmap; 148 bytes do not justify an MMU entry and the header is not
 * mapped. The apps slots hold no pixels in P4, so there is no pixels read-back —
 * only the geometry region, CRCed FROM the partition before the header goes live,
 * exactly as card_open_verified_id3 does for its bundle (orb_theme.c).           */

static uint32_t slot_base(int slot) { return (uint32_t)slot * APPS_SLOT_STRIDE; }

/* Read every slot's header under the current lock and build the state install_-
 * decide() prices: which slots are live, their serials, whether this slug already
 * owns one, and the installed tally the B5 cap reads. A slot whose header fails to
 * parse (blank after erase, or a torn copy that never got a header — D9) is simply
 * unused, so the ladder never counts a dead slot as an app. */
static void read_slots(const esp_partition_t *p, const char *slug,
                       orbapp_install_slots_t *sl)
{
    memset(sl, 0, sizeof *sl);
    sl->existing_slot = -1;
    for (int i = 0; i < APPS_N_SLOTS; i++) {
        uint32_t hdr[ORBAPP_HDR_WORDS];
        if (esp_partition_read(p, slot_base(i), hdr, sizeof hdr) != ESP_OK) continue;
        orbapp_hdr_t h;
        char why[64];
        if (orbapp_parse_header(hdr, &h, why, sizeof why)) {
            /* §57's FORMAT 4 left every FORMAT 3 slot unreadable, but not nameless: the
             * magic, the format, the serial and the slug sit where they always did. Such
             * a slot is the app's own for this decision, so installing its FORMAT 4
             * build is an upgrade into the same slot and keeps the owner's settings,
             * grants and secrets, instead of a fresh install that would wipe them. The
             * boot still refuses to run it until it is replaced. */
            if (hdr[ORBAPP_W_MAGIC] != ORBAPP_MAGIC || hdr[ORBAPP_W_FORMAT] != 3u) continue;
            char old[ORBAPP_SLUG_MAX];
            memcpy(old, &hdr[ORBAPP_W_SLUG], sizeof old);
            old[sizeof old - 1] = 0;
            sl->slot_used[i] = true;
            sl->slot_serial[i] = hdr[ORBAPP_W_SERIAL];
            sl->installed_count++;
            if (slug && strcmp(old, slug) == 0) sl->existing_slot = i;
            continue;
        }
        sl->slot_used[i] = true;
        sl->slot_serial[i] = h.serial;
        sl->installed_count++;
        if (slug && strcmp(h.slug, slug) == 0) sl->existing_slot = i;
    }
}

/* Copy the container's manifest+geometry prefix — bytes [0, geom_off+geom_size) —
 * into one slot's blob region, then leave the header sector erased. The header is
 * the caller's to write last. ORDER IS THE WHOLE POINT (orb_theme.c:1304): erase,
 * copy, and only the CALLER makes it live; a power cut anywhere in here leaves the
 * slot headerless and so reading as no app at all, never as a half-installed app. */
static esp_err_t copy_prefix(const esp_partition_t *p, const appsrc_t *s,
                             const orbapp_hdr_t *h, int slot, const char **why)
{
    if (ensure_chunk() != ESP_OK) { *why = "out of memory for the card read buffer"; return ESP_ERR_NO_MEM; }

    const uint32_t base = slot_base(slot);
    /* P7: the copied prefix is the geometry's end OR the code region's end, the
     * same max install_decide priced the slot against. A native app has code_size 0
     * and this stays geom_end — the pre-P7 copy is byte-identical. A module-bearing
     * app gets its code bytes into the slot too, so the header's code triple points
     * at bytes that are actually there (the integrity P7.2's loader will trust). */
    uint32_t blob = h->geom_off + h->geom_size;
    if (h->code_size && (h->code_off + h->code_size) > blob)
        blob = h->code_off + h->code_size;
    const uint32_t blob_align = (blob + APPS_SECTOR - 1) & ~(uint32_t)(APPS_SECTOR - 1);
    if (blob > (uint32_t)APPS_SLOT_GEOM_CAP) { *why = "the app is larger than a slot"; return ESP_ERR_INVALID_SIZE; }

    /* Erase the header sector (clear any prior install, D9's "live" bit) and the
     * blob area, each bounded to what is actually written and sector-aligned so
     * the cache-suspend never spans a partial sector (D6). */
    esp_err_t e = esp_partition_erase_range(p, base, APPS_SLOT_HDR_BYTES);
    if (e != ESP_OK) { *why = "could not clear the slot header"; return e; }
    e = esp_partition_erase_range(p, base + APPS_SLOT_HDR_BYTES, blob_align);
    if (e != ESP_OK) { *why = "flash erase failed"; return e; }

    size_t pos = 0;
    for (uint32_t done = 0; done < blob; ) {
        const uint32_t want = (blob - done > s_chunk_bytes) ? s_chunk_bytes : (blob - done);
        if (src_read(s, pos, s_chunk, want) != (ssize_t)want) {
            *why = "the app file ended before its declared geometry — re-copy it";
            return ESP_ERR_INVALID_SIZE;
        }
        e = esp_partition_write(p, base + APPS_SLOT_HDR_BYTES + done, s_chunk, want);
        if (e != ESP_OK) { *why = "flash write failed on the geometry"; return e; }
        pos += want;
        done += want;
    }
    return ESP_OK;
}

/* CRC the copied geometry back FROM the partition, before the header goes live —
 * the read-back the theme install runs (orb_theme.c:1501). Reading through the
 * chunk buffer, not a mapping, because nothing here maps the apps partition. */
static esp_err_t verify_slot_geom(const esp_partition_t *p, const orbapp_hdr_t *h,
                                  int slot, const char **why)
{
    if (ensure_chunk() != ESP_OK) { *why = "out of memory for the read buffer"; return ESP_ERR_NO_MEM; }
    const uint32_t base = slot_base(slot) + APPS_SLOT_HDR_BYTES;
    uint32_t crc = 0;
    for (uint32_t off = 0; off < h->geom_size; ) {
        const uint32_t want = (h->geom_size - off > s_chunk_bytes) ? s_chunk_bytes
                                                                       : (h->geom_size - off);
        if (esp_partition_read(p, base + h->geom_off + off, s_chunk, want) != ESP_OK) {
            *why = "could not read the geometry back"; return ESP_FAIL;
        }
        crc = esp_rom_crc32_le(crc, s_chunk, want);
        off += want;
    }
    if (crc != h->geom_crc) {
        *why = "the geometry did not read back intact — re-copy the file or try another card";
        return ESP_ERR_INVALID_CRC;
    }
    return ESP_OK;
}

/* Write the slot header last, verbatim — the same ORBAPP_HDR_WORDS whose hdr_crc
 * the reader validated. This single write is what makes the slot live (D9): until
 * it lands the slot reads as no app, and after it the boot ladder finds the app. */
static esp_err_t write_slot_header(const esp_partition_t *p, int slot,
                                   const uint32_t *raw, const char **why)
{
    const esp_err_t e = esp_partition_write(p, slot_base(slot), raw, ORBAPP_HDR_BYTES);
    if (e != ESP_OK) *why = "could not make the new app live";
    return e;
}

/* ==ANSWER-BEGIN== i6-1 F7: the install door's bounded first-decision rendezvous.
 *
 * The door (h_apps_install) posts the job and waits, bounded, for the worker's
 * FIRST decision — the checks stay on the worker in their current order, and the
 * refusal kind is recorded right where the ladder refuses, one line before the
 * existing install_failed/return so every pinned sentence stays byte-identical.
 * State: one PSRAM answer + volatile sequence words (F2: no new internal .bss
 * beyond a few words). The worker publishes fields, then a barrier, then
 * `decided`; the first publication of a job wins and later outcomes live only
 * in try_*. Only the LAN job sets s_ans_job, so the menu's and the image's
 * fronts never write the answer. tools/host_app_install_answer_test.py lifts
 * this block verbatim between the markers. */

EXT_RAM_BSS_ATTR static orb_app_answer_t s_ans;
static volatile uint32_t s_ans_posted;    /* seq carried by the last accepted post */
static volatile uint32_t s_ans_decided;   /* this seq's first decision is published */
static volatile uint32_t s_ans_job;       /* the running LAN job's seq; 0 for other fronts */
EXT_RAM_BSS_ATTR static char s_ans_kind[32];   /* PSRAM; the refusal kind the ladder recorded */
static int  s_ans_http;                   /* its status number */

/* Every record/publish call is a no-op at job seq 0 — orb_app_install() (menu)
 * and orb_app_install_image() behave exactly as they did before this file grew
 * an answer. */
static void ans_refuse(const char *code, int http)
{
    if (!s_ans_job) return;
    strlcpy(s_ans_kind, code, sizeof s_ans_kind);
    s_ans_http = http;
}

/* the kind of a refusal that names the rejected stamp (same_version). */
static void ans_refuse_ver(const char *code, int http, const char *ver)
{
    if (!s_ans_job) return;
    ans_refuse(code, http);
    strlcpy(s_ans.version, ver ? ver : "", sizeof s_ans.version);
}

/* the kind of an outcome AFTER the published decision — try_error's word only. */
static void ans_kind(const char *code)
{
    if (!s_ans_job) return;
    strlcpy(s_ans_kind, code, sizeof s_ans_kind);
}

/* sig_gate calls this right after the check so the ladder's one kind call can
 * tell signature refusals (which carry a verdict word) from the checker's own
 * read/hash failures. Clears first: a stale word must never ride a new verdict. */
static void ans_sig_capture(const orb_sig_verdict_t *v)
{
    if (!s_ans_job) return;
    s_ans.verdict[0] = '\0';
    if (v->result == ORB_SIG_UNSIGNED) strlcpy(s_ans.verdict, "unsigned", sizeof s_ans.verdict);
    else if (v->result == ORB_SIG_DAMAGED) strlcpy(s_ans.verdict, "damaged", sizeof s_ans.verdict);
    else if (v->result == ORB_SIG_TAMPERED) strlcpy(s_ans.verdict, "tampered", sizeof s_ans.verdict);
}

/* the ladder's single kind call after sig_gate refused: the checker ran out of
 * memory, refused on a verdict word, or could not read/hash the file. */
static void ans_kind_sig(const esp_err_t sg)
{
    if (!s_ans_job) return;
    if (sg == ESP_ERR_NO_MEM) { ans_refuse("no_memory", 503); return; }
    if (sg == ESP_ERR_NOT_ALLOWED) { ans_refuse("licence", 403); return; }   /* M1f: a paid app, no licence */
    if (s_ans.verdict[0])     { ans_refuse("signature", 403); return; }
    ans_refuse("bad_file", 422);
}

/* The answer's code word for a job that refused: the ladder's recorded kind, or
 * the shape of the esp_err_t where no kind was recorded (an out-of-memory
 * refusal is no_memory/503, anything else the generic install_failed/500). */
static const char *ans_kind_word(esp_err_t e_hint)
{
    if (s_ans_kind[0]) return s_ans_kind;
    return e_hint == ESP_ERR_NO_MEM ? "no_memory" : "install_failed";
}

/* Publish this job's first decision (fields, barrier, seq). A REFUSED answer
 * fills EVERY rendered field so a copier never reads a stale word: the code
 * defaults to install_failed/500 when the ladder recorded no kind, and the
 * version/verdict extras are kept only for the kinds that render them. */
static void ans_publish(orb_app_ans_state_t st, const char *why_text, esp_err_t e_hint)
{
    if (!s_ans_job || s_ans_decided == s_ans_job) return;   /* first decision wins */
    s_ans.state = st;
    if (st == ORB_APP_ANS_REFUSED) {
        s_ans.code = ans_kind_word(e_hint);
        s_ans.http = s_ans_http ? s_ans_http
                                : (e_hint == ESP_ERR_NO_MEM ? 503 : 500);
        snprintf(s_ans.why, sizeof s_ans.why, "%s", why_text ? why_text : "the install failed");
        if (strcmp(s_ans.code, "signature") != 0)    s_ans.verdict[0] = '\0';
        if (strcmp(s_ans.code, "same_version") != 0) s_ans.version[0] = '\0';
    } else {
        s_ans.code = NULL;
        s_ans.http = 0;
        s_ans.why[0] = '\0';
    }
    __sync_synchronize();
    s_ans_decided = s_ans_job;
}

/* the ladder rung that goes up the knob: the stamps ride the answer. */
static void ans_publish_confirming(const char *from, const char *to)
{
    if (!s_ans_job) return;
    strlcpy(s_ans.from, from ? from : "", sizeof s_ans.from);
    strlcpy(s_ans.version, to ? to : "", sizeof s_ans.version);
    ans_publish(ORB_APP_ANS_CONFIRMING, NULL, ESP_OK);
}

/* The worker's own seq bookkeeping, around install_from_stem in install_job. */
static void ans_job_begin(uint32_t seq)
{
    s_ans_kind[0] = '\0';
    s_ans_http = 0;
    s_ans.verdict[0] = '\0';
    s_ans.version[0] = '\0';
    s_ans.from[0] = '\0';
    s_ans_job = seq;
}

/* ---- the pure renderer (spec §4) ------------------------------------------
 * The escape copies json_put's rule from orb_net.c verbatim: every string here
 * came from a filename or a card header somebody else wrote. */
static void ans_escape(char *dst, size_t dsz, const char *src)
{
    size_t o = 0;
    for (const char *p = src ? src : ""; *p && o + 2 < dsz; p++) {
        const unsigned char c = (unsigned char)*p;
        if (c == '"' || c == '\\')  { dst[o++] = '\\'; dst[o++] = (char)c; }
        else if (c == '\n')         { dst[o++] = '\\'; dst[o++] = 'n'; }
        else if (c == '\r')         { dst[o++] = '\\'; dst[o++] = 'r'; }
        else if (c == '\t')         { dst[o++] = '\\'; dst[o++] = 't'; }
        else if (c < 0x20)          { dst[o++] = '?'; }
        else                        { dst[o++] = (char)c; }
    }
    dst[o] = '\0';
}

static const char *ans_status_line(int http)
{
    switch (http) {
        case 403: return "403 Forbidden";
        case 404: return "404 Not Found";
        case 409: return "409 Conflict";
        case 422: return "422 Unprocessable Entity";
        case 503: return "503 Service Unavailable";
        case 507: return "507 Insufficient Storage";
        case 200: return "200 OK";
        default:  return "500 Internal Server Error";
    }
}

int orb_app_answer_reply(const orb_app_answer_t *a, const char *stem,
                         char *status, size_t statussz, char *body, size_t bodysz)
{
    if (!a || !stem || !status || !body || bodysz < 2) {
        if (status && statussz) strlcpy(status, "500 Internal Server Error", statussz);
        return -1;
    }
    char e_stem[2 * (ORB_SD_NAME_MAX + 1) + 2], e_code[64], e_extra[128], e_why[2 * 128 + 2],
         e_ver[2 * ORBAPP_VERSION_MAX + 2], e_from[2 * ORBAPP_VERSION_MAX + 2];
    ans_escape(e_stem, sizeof e_stem, stem);
    int n;
    if (a->state == ORB_APP_ANS_REFUSED) {
        ans_escape(e_code, sizeof e_code, a->code ? a->code : "install_failed");
        ans_escape(e_why, sizeof e_why, a->why);
        e_extra[0] = '\0';
        if (strcmp(e_code, "same_version") == 0) {
            ans_escape(e_ver, sizeof e_ver, a->version);
            snprintf(e_extra, sizeof e_extra, ",\"version\":\"%s\"", e_ver);
        } else if (strcmp(e_code, "signature") == 0) {
            ans_escape(e_from, sizeof e_from, a->verdict);
            snprintf(e_extra, sizeof e_extra, ",\"verdict\":\"%s\"", e_from);
        }
        strlcpy(status, ans_status_line(a->http ? a->http : 500), statussz);
        n = snprintf(body, bodysz, "{\"error\":\"%s\",\"code\":\"%s\",\"stem\":\"%s\"%s,\"detail\":\"%s\"}",
                     e_code, e_code, e_stem, e_extra, e_why);
    } else if (a->state == ORB_APP_ANS_CONFIRMING) {
        ans_escape(e_from, sizeof e_from, a->from);
        ans_escape(e_ver, sizeof e_ver, a->version);
        strlcpy(status, "200 OK", statussz);
        n = snprintf(body, bodysz, "{\"state\":\"confirming\",\"stem\":\"%s\",\"from\":\"%s\",\"to\":\"%s\"}",
                     e_stem, e_from, e_ver);
    } else {
        strlcpy(status, "200 OK", statussz);
        n = snprintf(body, bodysz, "{\"state\":\"installing\",\"stem\":\"%s\",\"checked\":%s}",
                     e_stem, a->state == ORB_APP_ANS_COPYING ? "true" : "false");
    }
    if (n < 0 || (size_t)n >= bodysz) return -1;
    return n;
}
/* ==ANSWER-END== */

/* ---- K1-3: the install-time signature check, and the seal it earns ---------
 *
 * The contract (docs/specs/k1-3-app-install.md §The check): every source, this
 * one place in the shared ladder, after the header ladder accepted the body and
 * before anything is erased. The verdict becomes this slot's seal; the refusal
 * sentences are the contract's verbatim, so the page, the log and the hub all
 * say the same thing. The code region hashes during this same pass — the seal
 * stores the digest and the boot's load rung compares the module against it.
 * A refusal here erases nothing: it returns before copy_prefix ever runs. */
/* M1f: the last check saw a paid app (worker-serial, like the ladder itself). */
static bool s_last_paid;

static esp_err_t sig_gate(const appsrc_t *src, const orbapp_hdr_t *h, orb_seal_t *seal,
                          char *msg, size_t msgsz)
{
    orb_sig_verdict_t v;
    memset(&v, 0, sizeof v);
    orb_tls_mem_psram_begin();   /* F2: the verify's mbedTLS working set goes to PSRAM; the
                                  * install worker holds no scope outside this call, and a PSRAM
                                  * exhaustion here falls back to internal, as today */
    orb_sig_app_check(sig_src_read, (void *)src, src_len(src), h->slug, h->version,
                      orb_trusted_keys, orb_trusted_keys_n, &v);
    ans_sig_capture(&v);         /* i6-1: which verdict this check earned, for the answer */
    orb_tls_mem_psram_end();     /* every switch below reads the captured verdict only */
    memset(seal, 0, sizeof *seal);
    switch (v.result) {
        case ORB_SIG_OK:
            seal->state = ORB_SEAL_SIGNED;
            seal->role  = (uint32_t)v.role;
            memcpy(seal->key_id, v.key_id, sizeof seal->key_id);
            if (v.paid) {
                /* M1f (design §2.3): a paid app installs only with a licence that is good
                 * for this orb now, for the container's OWN slug; developer mode does not
                 * lift it. The seal says paid, so the boot asks again every time. */
                s_last_paid = true;
                seal->flags = ORB_SEAL_PAID;
                const orb_lic_rule_t lr = orb_lic_store_rule(h->slug);
                if (lr != ORB_LIC_RUN) {
                    snprintf(msg, msgsz, "%s", orb_lic_rule_word(lr, ORB_LIC_FORM_SENTENCE));
                    return ESP_ERR_NOT_ALLOWED;
                }
            }
            break;
        case ORB_SIG_UNSIGNED:
            /* The next-key case arrives here too: a trailer from a key this orb
             * does not trust is indistinguishable from no trusted record, and
             * the rule is the same one the unsigned case pays. */
            if (!orb_sigstore_devmode()) {
                snprintf(msg, msgsz, "this app is not signed by a key this orb trusts; "
                                     "turn on developer mode in Settings to install it");
                return ESP_FAIL;
            }
            seal->state = ORB_SEAL_UNSIGNED_DEV;   /* role 0, key_id zero by contract */
            break;
        case ORB_SIG_DAMAGED:
            snprintf(msg, msgsz, "the app's signature block is damaged: %s", v.why);
            return ESP_FAIL;
        case ORB_SIG_TAMPERED:
            snprintf(msg, msgsz, "the app's signature does not match it: %s", v.why);
            return ESP_FAIL;
        default:
            /* IO and NOMEM: the checker's own read-failure sentence, which is
             * the file's existing one — a source that cannot deliver bytes is
             * refused like every other unreadable source on this ladder. */
            snprintf(msg, msgsz, "%s", v.why[0] ? v.why
                                                : "the app file ended before its declared geometry — re-copy it");
            return ESP_FAIL;
    }

    if (h->code_size) {
        if (ensure_chunk() != ESP_OK) {
            snprintf(msg, msgsz, "out of memory for the card read buffer");
            return ESP_ERR_NO_MEM;
        }
        mbedtls_sha256_context sha;
        mbedtls_sha256_init(&sha);
        esp_err_t e = ESP_FAIL;
        const char *bad = NULL;
        if (mbedtls_sha256_starts(&sha, 0) == 0) {
            e = ESP_OK;
            for (uint32_t off = 0; off < h->code_size; ) {
                const uint32_t want = (h->code_size - off > s_chunk_bytes)
                                          ? s_chunk_bytes : h->code_size - off;
                if (src_read(src, h->code_off + off, s_chunk, want) != (ssize_t)want) {
                    bad = "the app file ended before its declared geometry — re-copy it";
                    e = ESP_ERR_INVALID_SIZE;
                    break;
                }
                if (mbedtls_sha256_update(&sha, s_chunk, want) != 0) {
                    bad = "the app's code could not be hashed";
                    e = ESP_FAIL;
                    break;
                }
                off += want;
            }
            if (e == ESP_OK && mbedtls_sha256_finish(&sha, seal->code_sha256) != 0) {
                bad = "the app's code could not be hashed";
                e = ESP_FAIL;
            }
        }
        mbedtls_sha256_free(&sha);
        if (e != ESP_OK) {
            memset(seal->code_sha256, 0, 32);
            snprintf(msg, msgsz, "%s", bad);
            return e;
        }
    }
    return ESP_OK;
}

/* K1-3's ask card, the same three wordings k1-2's OTA handler paints — with
 * `app` where the firmware's sentence says `firmware`, and OLDER/SAME/unknown
 * split by the same test (a downgrade, a rebuild of one release, no order).
 * Stamps clamped to 20 chars exactly as ota_confirm_words does, so the body
 * fits the card's 160 bytes at the field's worst. */
static void app_confirm_words(const char *from, const char *to, int which,
                              char title[16], char body[161])
{
    char fc[21], tc[21];
    const size_t lf = strlen(from), lt = strlen(to);
    memcpy(fc, from, lf < 20 ? lf : 20); fc[lf < 20 ? lf : 20] = '\0';
    memcpy(tc, to,   lt < 20 ? lt : 20); tc[lt < 20 ? lt : 20] = '\0';
    switch (which) {
        case 0:
            snprintf(title, 16, "%s", "OLDER APP");
            snprintf(body, 161, "Install app %s over %s? Press the knob to allow. Turn it to cancel.",
                     tc, fc);
            break;
        case 1:
            snprintf(title, 16, "%s", "SAME RELEASE");
            snprintf(body, 161, "Install another build of %s over %s? Press the knob to allow. Turn it to cancel.",
                     tc, fc);
            break;
        default:
            snprintf(title, 16, "%s", "APP");
            snprintf(body, 161, "Install app %s? This orb can't tell if it is newer than %s. Press the knob to allow. Turn it to cancel.",
                     tc, fc);
            break;
    }
}

/* esp_rom_crc32_le's length is a uint32_t; the seal API takes the host-
 * friendly size_t shape it is tested under, so the two meet here. */
static uint32_t seal_crc(uint32_t crc, const uint8_t *p, size_t n)
{
    return esp_rom_crc32_le(crc, p, (uint32_t)n);
}

/* Write the seal into the slot's header sector at ORB_SEAL_OFF and read it
 * back before the header goes live — the same read-back discipline the geometry
 * pays, over 92 bytes instead of 100 KB. The seal's hdr_crc is the raw header
 * word this very install validated, which is what binds the two: a slot whose
 * header is replaced under a seal reads HELD_STALE at boot by design. */
static esp_err_t write_slot_seal(const esp_partition_t *p, int slot, const orb_seal_t *seal,
                                 const char **why)
{
    uint8_t buf[ORB_SEAL_BYTES], rb[ORB_SEAL_BYTES];
    orb_seal_pack(seal, buf, seal_crc);
    const esp_err_t e = esp_partition_write(p, slot_base(slot) + ORB_SEAL_OFF, buf, sizeof buf);
    if (e != ESP_OK) { *why = "could not write the app's seal"; return e; }
    if (esp_partition_read(p, slot_base(slot) + ORB_SEAL_OFF, rb, sizeof rb) != ESP_OK ||
        memcmp(rb, buf, sizeof buf) != 0) {
        *why = "the app's seal did not read back intact";
        return ESP_ERR_INVALID_CRC;
    }
    return ESP_OK;
}


/* =========================================================================== *
 * orb_app_install — the ladder, and orb_app_install_post — its worker gate.
 * =========================================================================== */

/* Install /sd/apps/<stem>.orbapp into one apps-partition slot and make it a
 * resident card app. Worker task only (posted, never called on the LVGL or httpd
 * task): the copy holds the one card lock for seconds. Everything before the first
 * erase can fail as often as it likes; the flash is touched only after the whole
 * payload has checksummed off the card, which is why a damaged file costs a
 * sentence and not a slot (card_open_verified_id3's rule, orb_theme.c). */
/* The two sources' shared ladder. Everything from the settings scratch down is
 * identical for a card fd and a memory image - unpack the declared settings,
 * price the pure decision, wipe a dirty slot's stale owner words, erase, copy,
 * read back, write the header LAST (D9), commit the row. `src` is already
 * header-verified by the caller's front half; `stem` labels the log only (a
 * memory install passes NULL and the header's slug carries its identity).
 *
 * The PSRAM scratch note below belongs to orb_jobs's 4096 B worker and the main
 * task's 3584 B boot stack alike: it is why the two tables never sit in a frame
 * of either caller, and the ladder keeps that rule for both sources. */
static bool s_installed_code;            /* the last install carried a wasm module */

static esp_err_t install_ladder(const esp_partition_t *p, appsrc_t *src,
                                const orbapp_hdr_t *h, const uint32_t *raw,
                                const char *stem, bool lan, char *why, size_t whysz)
{
    const int64_t t0 = esp_timer_get_time();
    uint8_t *scratch = heap_caps_malloc(ORBAPP_SETTINGS_MAX * ORBAPP_SETTINGS_WORDS * 4u +
                                        ORBAPP_SETTINGS_MAX * sizeof(orb_setting_desc_t),
                                        MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (!scratch)
        return install_failed(ESP_ERR_NO_MEM, "out of memory for the settings table",
                              why, whysz);
    uint32_t *sw = (uint32_t *)scratch;
    orb_setting_desc_t *settings = (orb_setting_desc_t *)(scratch +
                                        ORBAPP_SETTINGS_MAX * ORBAPP_SETTINGS_WORDS * 4u);
    esp_err_t ret = ESP_OK;
    char *sch = NULL;                     /* §57: the verified schema, for the row */
    orb_seal_t seal;                      /* K1-3: what the check this install earns */
    bool lan_ask = false;                 /* K1-3: a downgrade the knob has not answered yet */
    char installed_v[ORBAPP_VERSION_MAX] = "";
    memset(&seal, 0, sizeof seal);

    /* The WHOLE payload checksums off the card before any erase. Both CRCs, over
     * the full geometry and the full art range, exactly as orb_theme.c verifies a
     * container — the half-copy D9 prices is caught here, on a page that still
     * lists the card, not after a reboot into a slot that will not draw. */
    const char *vv = verify_payload(src, h);
    if (vv) ans_refuse("bad_file", 422);   /* i6-1: the kind of this refusal, beside the return */
    if (vv) { ret = install_failed(ESP_ERR_INVALID_CRC, vv, why, whysz); goto out; }

    /* K1-3: a LAN install naming a slug this dial already runs is ordered
     * against the installed slot's OWN stamp before any signature work — an
     * identical reinstall costs no check, no card read and no erase (the
     * contract's edge case). The menu's reinstall never pays this: the owner
     * holding the card is the authority, and the knob asks for a stranger. */
    if (lan) {
        const orb_app_t *cur = orb_app_find_slug(h->slug);
        if (cur && cur->installed && cur->version && cur->version[0]) {
            strlcpy(installed_v, cur->version, sizeof installed_v);
            const orb_ver_order_t vord = orb_version_order(installed_v, h->version);
            if (vord == ORB_VER_IDENTICAL) {
                char m[112];
                snprintf(m, sizeof m, "%s %s is already installed", h->title, h->version);
                ans_refuse_ver("same_version", 409, h->version);
                ret = install_failed(ESP_ERR_INVALID_STATE, m, why, whysz);
                goto out;
            }
            lan_ask = (vord == ORB_VER_ASK);
        }
    }

    /* K1-3: the signature check, for every source and in this one place — the
     * seal the verdict earns is written with the slot below, and every refusal
     * sentence here is the contract's. Nothing has erased yet: a bad trailer
     * costs a sentence, exactly as a bad geometry CRC does. */
    char bad[160];
    const esp_err_t sg = sig_gate(src, h, &seal, bad, sizeof bad);
    ans_kind_sig(sg);   /* i6-1: signature 403, checker OOM 503, read/hash 422 */
    if (sg != ESP_OK) { ret = install_failed(sg, bad, why, whysz); goto out; }

    /* The knob answers a LAN downgrade AFTER the check (the owner decides with
     * the signature known) and BEFORE the erase (a refusal costs no slot). */
    if (lan_ask) {
        int cmp = 1;
        const bool parses = (orb_version_cmp(installed_v, h->version, &cmp) == 0);
        const int which = !parses ? 2 : (cmp == 0 ? 1 : 0);
        char title[16], body[161];
        app_confirm_words(installed_v, h->version, which, title, body);
        /* F14: the door's reply is this job's first decision, so a card that cannot go up
         * (a pairing or reset card holds the glass, or another ask is out) is refused HERE,
         * 409 confirm_busy as the OTA door answers, before confirming is promised. A card
         * that arrives between this probe and the ask is the BUSY branch below: the reply
         * already said confirming, and try_error still records confirm_busy. */
        if (orb_confirm_would_busy()) {
            ans_refuse("confirm_busy", 409);
            ret = install_failed(ESP_ERR_INVALID_STATE,
                                 "another question is on the orb's glass; try again",
                                 why, whysz);
            goto out;
        }
        /* F13: the identity the second hold must find — hashed here, inside the first. */
        const bool park = src->fd >= 0 && src->locked && stem;
        size_t len0 = 0;
        uint8_t dig0[32];
        if (park) {
            len0 = src_len(src);
            const esp_err_t de = src_digest(src, len0, dig0);
            if (de != ESP_OK) {
                if (de == ESP_ERR_NO_MEM) ans_refuse("no_memory", 503);
                else ans_refuse("bad_file", 422);
                ret = install_failed(de, de == ESP_ERR_NO_MEM
                                             ? "out of memory for the card read buffer"
                                             : "the app file could not be read — re-copy it",
                                     why, whysz);
                goto out;
            }
        }
        ans_publish_confirming(installed_v, h->version);   /* the door answers confirming */
        if (park) card_park(src);                           /* F13: the card is free for the ask */
        const orb_confirm_t ans = orb_confirm_ask(title, body, ORB_CONFIRM_WAIT_MS);
        const char *moved = park ? card_resume(src, stem, len0, dig0) : NULL;
        if (ans == ORB_CONFIRM_YES && !moved) {
            /* the row the order was decided against must still be the one installed */
            const orb_app_t *now = orb_app_find_slug(h->slug);
            if (!now || !now->installed || !now->version || strcmp(now->version, installed_v) != 0)
                moved = "the installed app changed";
        }
        if (ans == ORB_CONFIRM_YES && moved) {
            ESP_LOGW(TAG, "install: \"%s\" changed while the orb was asking (%s); nothing installed",
                     stem, moved);
            ans_kind("changed_while_asking");
            ret = install_failed(ESP_ERR_INVALID_STATE,
                                 "the app changed while the orb was asking; nothing was installed — "
                                 "install it again",
                                 why, whysz);
            goto out;
        }
        if (ans == ORB_CONFIRM_YES) {
            char f[64], t[64];
            snprintf(f, sizeof f, "%s %s", h->slug, installed_v);
            snprintf(t, sizeof t, "%s %s", h->slug, h->version);
            orb_sigstore_downlog("app", f, t);   /* the audit trail before the act, as k1-2's */
        } else if (ans == ORB_CONFIRM_BUSY) {
            ans_kind("confirm_busy");
            ret = install_failed(ESP_ERR_INVALID_STATE,
                                 "another question is on the orb's glass; try again",
                                 why, whysz);
            goto out;
        } else {
            ans_kind("downgrade_not_confirmed");
            ret = install_failed(ESP_ERR_INVALID_STATE,
                                 "the older version was not allowed on the orb",
                                 why, whysz);
            goto out;
        }
    }

    /* Unpack the declared settings — needed twice over: the quota prices them and
     * the resident record carries them (only these ids may reach NVS, §4.2). The
     * tables live in the PSRAM scratch above, never this frame. */
    int n_settings = 0;
    if (h->n_settings > 0) {
        const size_t need = (size_t)h->n_settings * ORBAPP_SETTINGS_WORDS * 4u;
        if (src_read(src, h->setting_off, (uint8_t *)sw, need) != (ssize_t)need) {
            ans_refuse("bad_file", 422);
            ret = install_failed(ESP_ERR_INVALID_SIZE,
                                 "the app file ended inside its settings table — re-copy it",
                                 why, whysz);
            goto out;
        }
        char rwhy[128];
        const char *r = orbapp_unpack_settings(sw,
                                               (size_t)h->n_settings * ORBAPP_SETTINGS_WORDS,
                                               h->n_settings, settings, rwhy, sizeof rwhy);
        if (r) { ans_refuse("bad_file", 422); ret = install_failed(ESP_ERR_INVALID_ARG, r, why, whysz); goto out; }
        n_settings = (int)h->n_settings;
    }
    /* §57: the settings schema checks out before anything is erased, so an app whose
     * schema the boot would skip is never installed in the first place. The checked
     * copy is kept for the registry row below: without it the app's page had no
     * settings until the reboot that follows a code install (Gold, 2026-11-07). */
    if (h->schema_size) {
        sch = heap_caps_malloc(h->schema_size, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
        const bool ok = sch && src_read(src, h->schema_off, (uint8_t *)sch, h->schema_size) ==
                                   (ssize_t)h->schema_size &&
                        esp_rom_crc32_le(0, (const uint8_t *)sch, h->schema_size) == h->schema_crc;
        if (!ok) {
            ans_refuse("bad_file", 422);
            ret = install_failed(ESP_ERR_INVALID_CRC,
                                 "settings schema checksum mismatch — the copy on the card is damaged",
                                 why, whysz);
            goto out;
        }
    }

    /* The slot state, read under the same lock, then the pure decision — cap,
     * quota, slot, serial. A refusal costs a sentence and leaves every slot
     * untouched: nothing here has erased a byte yet. */
    orbapp_install_slots_t sl;
    read_slots(p, h->slug, &sl);
    sl.settings   = (n_settings > 0) ? settings : NULL;
    sl.n_settings = n_settings;

    orbapp_install_verdict_t v;
    if (!install_decide(h, &sl, &v)) {
        ans_refuse("no_room", 507);   /* i6-1: size, wasm bound, quota, cap, slot range */
        ret = install_failed(ESP_FAIL, v.why[0] ? v.why : "the app was refused",
                             why, whysz);
        goto out;
    }

    /* P4a fresh-install wipe: when the chosen slot is not the slug's own, any
     * grant revoke or fault count it carries belongs to a former
     * occupant — an inherited revoke denies an innocent app, an inherited
     * fault count fails one that never crashed, and inherited settings make the
     * confirm's promise lie. An upgrade (same slug, same slot) keeps them all:
     * re-flashing an app does not un-ask its owner's decisions (D19). Nothing
     * has erased yet, so a refusal after this point still costs no slot — it
     * cost a dirty slot its stale words, which it was owed. */
    if (v.slot != sl.existing_slot) {
        if (orb_svc_forget_row(ORB_APP_BASE + v.slot) != ESP_OK)
            ESP_LOGW(TAG, "slot %d's stored owner words could not be cleared — "
                          "check this app's PERMISSIONS ladder after the install", v.slot);
    }

    /* v1.9.8: the build the slug's own slot held, read before the copy overwrites it, so
     * the row below can tell a new build (its fault record cleared) from the same bytes
     * again (kept). A fresh slot's words were forgotten above already. */
    orbapp_build_t was;
    memset(&was, 0, sizeof was);
    if (v.slot == sl.existing_slot) {
        const orb_app_t *old = orb_app_find_slug(h->slug);
        if (old && old->installed) {
            was.known      = true;
            was.geom_crc   = old->geom_crc;
            was.code_crc   = old->code_crc;
            was.code_size  = old->code_size;
            was.editor_crc = old->editor_crc;
            strlcpy(was.version, old->version ? old->version : "", sizeof was.version);
        }
    }

    /* Erase + copy + read-back CRC; the header goes live only once the geometry
     * came back intact (orb_theme.c:1494's ordering — a slot never goes live on
     * bytes nobody read back). The card lock comes off with install_close. */
    const char *fw = NULL;
    ans_publish(ORB_APP_ANS_COPYING, NULL, ESP_OK);   /* the door answers installing checked:true */
    esp_err_t e = copy_prefix(p, src, h, v.slot, &fw);
    if (e == ESP_OK) e = verify_slot_geom(p, h, v.slot, &fw);
    if (e == ESP_OK) {
        /* K1-3: the seal goes between the geometry's read-back and the header —
         * D9 still holds: until write_slot_header lands, the slot reads as no
         * app, seal included. Its hdr_crc is the word of the header about to
         * go live, which is what makes a later swap of either detectable. */
        seal.hdr_crc = raw[ORBAPP_W_HDR_CRC];
        e = write_slot_seal(p, v.slot, &seal, &fw);
    }
    if (e == ESP_OK) e = write_slot_header(p, v.slot, raw, &fw);
    if (e != ESP_OK) { ans_kind("flash"); ret = install_failed(e, fw, why, whysz); goto out; }


    /* Commit to the registry LAST, from the manifest — D19: caps come from the
     * header, never a stored grant word; D21 (§0.9): the container carries no
     * art, so the row lands art-free (art_bytes 0, art_slot -1) and the boot
     * ladder re-derives the same record from the slot header next power.
     * card_upsert copies slug/title/settings into the
     * table's own buffers, so this stack row, h_store and the scratch may all die
     * on return. */
    orb_app_t row;
    memset(&row, 0, sizeof row);
    row.slug       = h->slug;
    row.title      = h->title;
    row.kind       = ORB_APP_KIND_APP;
    row.behaviour_kind = h->behaviour_kind;   /* D1/C6: selects the compiled module */
    row.flash_slot     = v.slot;              /* P4a: the row IS its slot — key stability */
    row.caps       = h->caps;
    row.period_ms  = h->period_ms;
    row.settings   = (n_settings > 0) ? settings : NULL;
    row.n_settings = n_settings;
    row.schema     = sch;                 /* card_fill copies and parses it */
    row.schema_len = sch ? h->schema_size : 0;
    row.art_offset = 0;
    row.art_bytes  = 0;               /* D21: the container carries no art */
    row.art_slot   = -1;
    /* D37: the same six words the duplicate policy above compares, off the same header
     * it was parsed from — so a row's identity is what its flash says, and an install
     * cannot be made to look current by a caller that believed it was. */
    row.geom_crc   = h->geom_crc;
    row.code_crc   = h->code_crc;
    row.code_size  = h->code_size;
    row.serial     = h->serial;
    row.editor_crc = h->editor_crc;
    /* S6 (§4.1): the release stamp rides in as the tuple's seventh word, read from the
     * same header. It is the only member with an order, and the only one an operator
     * reads as words: the hub prints it on the Apps face. */
    row.version    = h->version;
    /* K1-3: the seal this install earned rides onto the row with the slot, so
     * the listing answers its sig words before the next reboot re-reads the
     * seal from flash and agrees. */
    row.sig_state  = (seal.state == ORB_SEAL_SIGNED) ? ORB_APP_SIG_SIGNED
                                                     : ORB_APP_SIG_DEV;
    row.sig_role   = (uint8_t)seal.role;
    if (orb_app_card_upsert(&row) < 0) {
        ans_kind("no_room");
        ret = install_failed(ESP_ERR_NO_MEM,
                             "it reached flash but the app registry is full — uninstall one",
                             why, whysz);
        goto out;
    }

    /* v1.9.8 (Bronze, 2026-11-28): "marked FAILED until reinstall" holds for a new build.
     * The fault words are per slot in NVS and outlive the copy, so a slot that failed twice
     * stayed failed under a new build until the APPS page's clear. Cleared here, once the
     * new module is on flash and its row is in the registry, before the reboot the install
     * ends in reads them; the identical build again keeps its record. */
    if (v.slot == sl.existing_slot && install_new_build(&was, h)) {
        orb_app_t *nr = (orb_app_t *)orb_app_find_slug(h->slug);
        if (nr && orb_svc_clear_faults(nr) == ESP_OK) {
            nr->failed = false;
            nr->fault_count = 0;
        } else {
            ESP_LOGW(TAG, "\"%s\": a new build, but its old fault record would not clear — "
                          "clear it on the APPS page", h->slug);
        }
    }

    ESP_LOGI(TAG, "installed \"%s\" (%s) into app slot %d in %lld ms",
             h->title, stem ? stem : h->slug, v.slot, (long long)((esp_timer_get_time() - t0) / 1000));
    /* §43: a code app's module is read off its slot by the boot rung (apply_code) or
     * nothing else, and this row arrives installed mid-boot, so neither ran for it;
     * the reboot D11 says an install ends in is what puts the new module on the dial,
     * and it is also what re-derives the broker's grant word from the new header. */
    if (h->code_size) s_installed_code = true;
    orb_studio_holds_changed();     /* v1.9.16 bench round 2: an install from the LAN is news too */


out:
    heap_caps_free(scratch);
    heap_caps_free(sch);
    /* The card read buffer is INTERNAL RAM (up to 4 KB) and goes back with the rest.
     * Only the boot resolver ever released it, which was enough while every install
     * ended in a reboot; an install that lands live (§63) kept it for the whole boot,
     * on the board whose Wi-Fi TX starves first when internal RAM runs short
     * (Gold, 2026-11-21: v1.9.0 soak, the 4 KB held 27 minutes after the install). */
    if (s_chunk) { heap_caps_free(s_chunk); s_chunk = NULL; s_chunk_bytes = 0; }
    return ret;
}

/* The card source's shared front: open, re-verify, and walk the ladder. `lan`
 * marks the installs that arrived over the wire — the version order and its
 * knob ask below belong to those alone (docs/specs/k1-3-app-install.md): a hub
 * is a stranger with opinions about versions, the menu is an owner with a card. */
/* M1f (design §3.4): rewrite the plain card file of a paid app encrypted to this orb.
 * <stem>.orbapp.enc is written chunk by chunk, read back whole through the decrypting
 * reader and compared by SHA-256 with what was read, and only then put in place of the
 * plain file (FatFs will not rename over an open or an existing file: the source closes
 * and the plain file goes first). Any failure leaves the plain file and no .enc. The
 * card lock is held throughout; on return src->fd is -1 when the swap happened. */
static void seal_card_file(appsrc_t *src, const char *stem)
{
    const orb_file_src_t *fs = orb_files_src(ORB_APP_SCAN_SLUG, ORB_APP_SCAN_ID);
    char path[ORB_SD_PATH_MAX], encp[ORB_SD_PATH_MAX + 8];
    const uint8_t *k = card_key();
    const size_t len = src_len(src);
    if (!fs || !orb_files_path(fs, stem, path, sizeof path) || !k || len == 0 ||
        len > ORB_APP_UPLOAD_MAX) {
        ESP_LOGW(TAG, "paid app %s: its card file could not be encrypted (no path, key or size)", stem);
        return;
    }
    snprintf(encp, sizeof encp, "%s.enc", path);
    (void)unlink(encp);
    uint8_t salt[16], np[8], hdr[ORB_ENC_HDR], d0[32], d1[32];
    esp_fill_random(salt, sizeof salt);
    esp_fill_random(np, sizeof np);
    bool ok = false;
    const int out = open(encp, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (out >= 0 && orb_enc_begin(&s_enc, k, stem, (uint32_t)len, salt, np, hdr) == ORB_ENC_OK &&
        write(out, hdr, sizeof hdr) == (ssize_t)sizeof hdr) {
        mbedtls_sha256_context sha;
        mbedtls_sha256_init(&sha);
        ok = mbedtls_sha256_starts(&sha, 0) == 0;
        for (uint32_t i = 0; ok && i < s_enc.n_chunks; i++) {
            const uint32_t n = orb_enc_chunk_len(&s_enc, i);
            ok = src_read(src, (size_t)i * ORB_ENC_CHUNK, s_enc_pt, n) == (ssize_t)n &&
                 mbedtls_sha256_update(&sha, s_enc_pt, n) == 0 &&
                 orb_enc_seal_chunk(&s_enc, i, s_enc_pt, s_enc_ct, s_enc_ct + n) == ORB_ENC_OK &&
                 write(out, s_enc_ct, n + ORB_ENC_TAG) == (ssize_t)(n + ORB_ENC_TAG);
        }
        ok = ok && mbedtls_sha256_finish(&sha, d0) == 0 && fsync(out) == 0;
        mbedtls_sha256_free(&sha);
    }
    orb_enc_close(&s_enc);
    if (out >= 0) close(out);
    if (ok) {                                     /* read it back as every later reader will */
        appsrc_t rb = { .fd = open(encp, O_RDONLY), .locked = true };
        ok = rb.fd >= 0 && src_card_attach(&rb, stem) == NULL && rb.enc && src_len(&rb) == len;
        mbedtls_sha256_context sha;
        mbedtls_sha256_init(&sha);
        ok = ok && mbedtls_sha256_starts(&sha, 0) == 0;
        for (size_t off = 0; ok && off < len; off += ORB_ENC_CHUNK) {
            const size_t n = len - off > ORB_ENC_CHUNK ? ORB_ENC_CHUNK : len - off;
            ok = src_read(&rb, off, s_enc_pt, n) == (ssize_t)n && mbedtls_sha256_update(&sha, s_enc_pt, n) == 0;
        }
        ok = ok && mbedtls_sha256_finish(&sha, d1) == 0 && memcmp(d0, d1, sizeof d0) == 0;
        mbedtls_sha256_free(&sha);
        src_card_detach(&rb);
        if (rb.fd >= 0) close(rb.fd);
    }
    if (!ok) {
        (void)unlink(encp);
        ESP_LOGW(TAG, "paid app %s: encrypting its card file failed; the file is left as it was", stem);
        return;
    }
    close(src->fd);
    src->fd = -1;
    if (unlink(path) != 0 || rename(encp, path) != 0) {
        ESP_LOGE(TAG, "paid app %s: the encrypted file could not take the plain one's place (%s)",
                 stem, strerror(errno));
        return;                                   /* the boot sweep removes a stray .enc */
    }
    ESP_LOGI(TAG, "paid app %s: its card file is now encrypted to this orb (%u B)", stem, (unsigned)len);
}

static esp_err_t install_from_stem(const char *stem, bool lan, char *why, size_t whysz)
{
    if (why && whysz) why[0] = '\0';
    const esp_partition_t *p = apps_partition();
    if (!p) {
        ans_refuse("no_app_storage", 503);
        return install_failed(ESP_ERR_NOT_FOUND, "this board has no app storage",
                              why, whysz);
    }
    if (!stem || !stem[0])
        return install_failed(ESP_ERR_INVALID_ARG, "no app was named", why, whysz);

    /* Resolve-by-walk, then open and RE-verify the header inside the lock: this
     * returns the fd with the card lock held and the header already through the
     * reader's full ladder (identity triple, layout). The copy that follows reads
     * those same bytes, so a file edited on a laptop between listing and install
     * cannot be the thing that lands. */
    orbapp_hdr_t h_store;
    uint32_t raw[ORBAPP_HDR_WORDS];
    const orbapp_hdr_t *h = NULL;
    const char *cw = NULL;
    const int fd = open_verified_stem(&h, &h_store, raw, stem, &cw);
    if (fd < 0) return install_failed(ESP_FAIL, cw, why, whysz);

    appsrc_t src = { .fd = fd, .locked = true };   /* F13: the ladder may reopen it */
    const char *ew = src_card_attach(&src, stem);  /* M1f: an encrypted file reads through */
    if (ew) {
        install_close(fd);                         /* nothing reopened it yet: still the one fd */
        return install_failed(ESP_FAIL, ew, why, whysz);
    }
    s_last_paid = false;
    const esp_err_t ret = install_ladder(p, &src, h, raw, stem, lan, why, whysz);
    /* M1f (design §3.4): a paid app's file does not stay plain on the card. It is
     * encrypted at its first install, whatever the install's outcome, here on the
     * worker where K1's check already ran: the upload door (httpd) never verifies. */
    if (s_last_paid && !src.enc && src.fd >= 0) seal_card_file(&src, stem);
    src_card_detach(&src);
    install_close(src.fd);
    return ret;
}

esp_err_t orb_app_install(const char *stem, char *why, size_t whysz)
{
    return install_from_stem(stem, false, why, whysz);
}

/* The memory-source front (kept generic since D36 retired its only shipped
 * caller): install a container the caller already holds through the SAME header
 * ladder, decision, and copy-verify-header-last pipeline a card file pays - one
 * install path, two sources. The source needs no card lock, no mount, and no
 * stem (the header's slug is its own filename). A torn install reads as an
 * ABSENT app exactly as a torn card copy would (D9). */
esp_err_t orb_app_install_image(const uint8_t *img, size_t len, char *why, size_t whysz)
{
    if (why && whysz) why[0] = '\0';
    const esp_partition_t *p = apps_partition();
    if (!p)
        return install_failed(ESP_ERR_NOT_FOUND, "this board has no app storage",
                              why, whysz);

    appsrc_t src = { .fd = -1, .mem = img, .mem_len = len, .locked = false };
    orbapp_hdr_t h;
    uint32_t raw[ORBAPP_HDR_WORDS];
    const char *bad = read_and_check_header(&src, &h, NULL, raw);
    if (bad) return install_failed(ESP_FAIL, bad, why, whysz);
    const esp_err_t ret = install_ladder(p, &src, &h, raw, NULL, false, why, whysz);
    chunk_release();            /* F8: as install_close() does for the card front */
    return ret;
}


/* The worker's request: the stem, nothing else — small enough the queue owns it
 * outright and the httpd caller's stack may vanish on return (orb_theme.c's
 * install_req_t, same shape). */
typedef struct { char stem[ORB_SD_NAME_MAX + 1]; bool defer; uint32_t seq; } install_req_t;

/* The installs that held their reboot back (defer), in install order. Written only on
 * the worker; the /apps listing reads it from httpd, and a stem is complete before
 * the count that publishes it moves. PSRAM: internal RAM is the DMA ring's. */
#define INSTALL_OWED_MAX 16
EXT_RAM_BSS_ATTR static char s_owed[INSTALL_OWED_MAX][ORB_SD_NAME_MAX + 1];
static volatile int s_n_owed;

static void owe(const char *stem)
{
    for (int i = 0; i < s_n_owed; i++)
        if (!strcmp(s_owed[i], stem)) return;
    if (s_n_owed >= INSTALL_OWED_MAX) return;   /* still owed: the list is only a report */
    snprintf(s_owed[s_n_owed], sizeof s_owed[0], "%s", stem);
    s_n_owed = s_n_owed + 1;
}

int orb_app_install_owed(const char **out, int max)
{
    const int n = s_n_owed;
    for (int i = 0; i < n && i < max; i++) out[i] = s_owed[i];
    return n;
}

/* ---- §63: the live landing -------------------------------------------------
 *
 * An app that ARRIVES while the dial runs goes on the dial: the ladder above has
 * written its slot header and upserted its row, so the only steps a reboot used to
 * be needed for are the ones the boot ladder takes anyway — read the module back
 * into the engine, build its face, hand it to the router. They run on the LVGL task,
 * posted the way a landed theme fill is (orb_theme.c:3719): a static slug the worker
 * writes once its card lock is off, and one callback that re-reads the registry,
 * because the row may be gone by the time the LVGL task gets to it.
 *
 * What stays on the reboot ladder is an UPDATE of a row this boot already built:
 * orb_app_card_upsert deliberately leaves a built row alone (Gold, 2026-11-07 — the
 * worker's row carries no iface and the page on the glass may hold the schema it
 * frees), so the new bytes only land at the next boot, and owing a restart for them
 * is the honest report rather than a courtesy. */
#define LAND_WAIT_MS 2000

static char          s_land_slug[ORB_APP_SLUG_MAX];
static volatile bool s_land_busy;      /* the worker sets it, the landing clears it */

static void land_landed(void *arg)                     /* LVGL task */
{
    orb_app_t *row = (orb_app_t *)orb_app_find_slug((const char *)arg);
    s_land_busy = false;
    if (!row) return;                       /* uninstalled between the copy and the glass */
    if (row->init_done) return;             /* already standing: nothing to land (2a) */
    char why[128] = "";
    if (row->behaviour_kind == ORB_BEHAVIOUR_WASM && row->code_size) {
        /* C2's rule is the live landing's rule too: a quarantined module stays cold
         * and pays nothing, whether the ladder reached it at boot or a door reached
         * it now. Refusing HERE is what keeps the refusal cheap, and it is the one
         * state that must not be marked failed below: quarantine is a verdict the
         * owner can lift with /apps/faults, a failed row is a dead one. */
        if (orb_svc_faulted(row)) {
            orb_svc_note_refused(row, "it is quarantined — clear its faults to land it");
            ESP_LOGW(TAG, "live landing \"%s\": quarantined, so its module stays unloaded",
                     row->slug);
            return;
        }
        if (orb_app_install_load_row(row, why, sizeof why) != ESP_OK) {
            /* 2b: the row is marked failed exactly as the boot ladder marks a row whose
             * module it could not read, so the ledger says failed with a reason rather
             * than showing an installed app that quietly is not on the dial. The bytes
             * are on the flash and the row is in the registry, so clearing its faults
             * (orb_app_clear_faults) and reinstalling is the way back. */
            orb_svc_note_refused(row, why[0] ? why : "its module would not load");
            row->failed = true;
            ESP_LOGW(TAG, "live landing \"%s\": %s — installed, not on the dial yet",
                     row->slug, why[0] ? why : "the engine refused its module");
            return;
        }
        orb_svc_note_refused(row, "");                     /* as at boot: a good load clears the note */
    }
    if (orb_app_card_land(row) != ESP_OK) return;      /* 2c/2d: it says why, and marks itself failed */
    input_router_request(row);                         /* 2e: the poll applies it within one tick */
    ESP_LOGI(TAG, "\"%s\" installed live: on the glass", row->slug);   /* 2f */
}

static bool land_post(const char *slug)
{
    int waited = 0;
    while (s_land_busy && waited < LAND_WAIT_MS) {
        vTaskDelay(pdMS_TO_TICKS(20));
        waited += 20;
    }
    if (s_land_busy) return false;      /* the dial is not taking landings: reboot instead */
    strlcpy(s_land_slug, slug, sizeof s_land_slug);
    s_land_busy = true;
    lv_async_call(land_landed, s_land_slug);
    return true;
}

static void install_job(void *arg)
{
    const install_req_t *r = arg;
    char why[128] = "";
    s_installed_code = false;
    /* §63: "new" is decided before the copy, from the registry the ladder reads and
     * writes: a slug already on the dial is an update of a row that is built (or is
     * faulted/quarantined) and belongs to the reboot ladder; a slug that is not is an
     * ARRIVAL and lands live. The stem is the slug by the reader's identity triple
     * (the file is <slug>.orbapp or the ladder refuses it), so one word serves both. */
    const bool arrival = !orb_app_card_has(r->stem);
    /* K1-3: this job is the LAN door's — the only caller of orb_app_install_post.
     * Install it through the card front with the LAN flag set: the version order
     * and its knob ask belong to this path alone. */
    ans_job_begin(r->seq);                              /* i6-1: this seq may publish */
    const esp_err_t e = install_from_stem(r->stem, true, why, sizeof why);
    /* i6-1: the job's first REFUSED, published with the ladder's kind and the
     * same sentence try_note carries; a CONFIRMING/COPYING already published
     * wins and this outcome lands only in try_*. */
    if (e != ESP_OK)
        ans_publish(ORB_APP_ANS_REFUSED, why[0] ? why : "the install failed", e);
    try_note(r->stem, (e == ESP_OK) ? NULL : (why[0] ? why : "the install failed"));
    try_code_note((e == ESP_OK) ? NULL : ans_kind_word(e));
    s_ans_job = 0;
    if (e != ESP_OK) return;
    if (arrival && land_post(r->stem)) {
        /* §63's added row: installed, loaded and on the glass at once. Nothing is owed,
         * so a hub that posted ?defer=1 learns the same thing every other client does —
         * there is no restart left to ask for. The landing itself logs the line the
         * ledger-watcher waits on, from the LVGL task, once the row stands. */
        ESP_LOGI(TAG, "\"%s\" installed; its live landing is posted", r->stem);
    } else if (r->defer) {
        /* every deferred install is listed, code or not: the hub reads the stem
         * here as "copied", and the one restart at the end loads them all */
        owe(r->stem);
        ESP_LOGI(TAG, "\"%s\" installed; its restart waits for the rest (%d owed)", r->stem, s_n_owed);
    } else if (s_installed_code || s_n_owed) {
        (void)orb_jobs_reboot_soon(s_n_owed ? "apps were installed" : "a code app was installed");
    }
}

/* Queue an install onto the worker. The name is validated here, on the caller's
 * task, so a bad stem is refused before it reaches the queue and the /apps page
 * can answer it directly; the worker re-validates against the card anyway.
 * ESP_ERR_INVALID_STATE when one install is already outstanding — orb_jobs keeps
 * the single-job gate — so a double-tap on Load cannot queue two copies. */
esp_err_t orb_app_install_post(const char *stem, bool defer, orb_app_answer_t *ans, uint32_t wait_ms)
{
    if (!stem || !orb_sd_name_ok(stem)) return ESP_ERR_INVALID_ARG;
    install_req_t r;
    memset(&r, 0, sizeof r);
    snprintf(r.stem, sizeof r.stem, "%s", stem);
    r.defer = defer;
    /* i6-1 F7: the job carries the next sequence number; the answer is copied
     * out only under that exact number, so the second install's reply can never
     * carry the first one's answer. */
    r.seq = s_ans_posted + 1;
    /* a fresh attempt clears the last one's sentence, so a poll that lands before
     * the worker starts never reads an earlier failure as this one's */
    try_note(stem, NULL);
    try_code_note(NULL);
    const esp_err_t e = orb_jobs_post(install_job, &r, sizeof r);
    if (e != ESP_OK) return e;   /* ans untouched: the job was never queued */
    s_ans_posted = r.seq;
    if (!ans) return ESP_OK;
    ans->state = ORB_APP_ANS_PENDING;
    ans->code = NULL;
    ans->http = 0;
    if (wait_ms) {
        for (uint32_t waited = 0; waited < wait_ms; waited += 20) {
            if (s_ans_decided == r.seq) break;
            vTaskDelay(pdMS_TO_TICKS(20));
        }
        /* copy out only this job's decision; a PENDING answer says "on the card
         * still", and the outcome will land in try_* as today. */
        if (s_ans_decided == r.seq) {
            __sync_synchronize();   /* pairs with ans_publish's: the fields before the seq */
            *ans = s_ans;
        }
        else ans->state = ORB_APP_ANS_PENDING;
    }
    return ESP_OK;
}

/* Rebuild the card table from the apps partition at boot — the read-half of D9.
 * Each slot's header sector (written last at install) is the sole thing that makes
 * it an app: a slot that never got its header (a copy torn by a power cut) parses
 * as nothing and is skipped, so a half-installed app is an ABSENT app, never a
 * corrupt one. A slot whose header parses but whose geometry no longer CRCs is the
 * flash itself having gone bad under a completed install; it is skipped with its
 * number logged rather than handed to the dial as an app that would fault when
 * drawn. Runs on the boot task before the display is up, so no LVGL and no card
 * lock — only esp_partition_read. Granting is not here: card_upsert fills caps
 * from the header (D19) and orb_svc_init, which reads the table after this, masks
 * the owner's stored word against those caps. */
/* M1f (design §3.4, H19): a power cut can leave the upload scratch (plain bytes of
 * whatever was being uploaded) or a half-swapped encrypted file. At boot, with the card
 * already up, the scratch goes; a <x>.orbapp.enc whose <x>.orbapp is gone is put in its
 * place (the swap was cut between its unlink and its rename), and any other .enc goes.
 * Nothing waits for a card that is not mounted yet: the next upload truncates the scratch
 * and the next encryption removes a stale .enc first. */
static void card_sweep(void)
{
    if (!orb_sd_mounted()) return;
    orb_sd_lock();
    (void)unlink(ORB_APP_DIR "/" APPS_SCRATCH);
    DIR *d = opendir(ORB_APP_DIR);
    if (d) {
        static char enc[ORB_SD_PATH_MAX + 8], plain[ORB_SD_PATH_MAX + 8];   /* boot task: off its stack */
        struct dirent *de;
        while ((de = readdir(d)) != NULL) {
            const size_t n = strlen(de->d_name);
            static const char tail[] = ORB_APP_EXT ".enc";
            if (n <= sizeof tail - 1 || strcmp(de->d_name + n - (sizeof tail - 1), tail) != 0) continue;
            snprintf(enc, sizeof enc, "%s/%s", ORB_APP_DIR, de->d_name);
            snprintf(plain, sizeof plain, "%.*s", (int)(strlen(enc) - 4), enc);
            struct stat st;
            if (stat(plain, &st) != 0 && rename(enc, plain) == 0)
                ESP_LOGW(TAG, "card sweep: %s finished its swap", plain);
            else if (unlink(enc) == 0)
                ESP_LOGW(TAG, "card sweep: removed %s", enc);
        }
        closedir(d);
    }
    orb_sd_unlock();
}

int orb_app_install_resolve_boot(void)
{
    const esp_partition_t *p = apps_partition();
    if (!p) {
        ESP_LOGW(TAG, "no \"" APPS_PARTITION_NAME "\" partition — no installed apps this boot");
        return 0;
    }

    orb_app_card_reset();
    /* The two table buffers this loop needs — the settings wire words and the
     * unpacked descriptors — are ~1 KB each and must NOT sit on the main task's
     * stack: app_main() calls resolve_boot() directly, and CONFIG_ESP_MAIN_TASK_STACK_SIZE
     * is only 3584 B. With sw[]+settings[] on top of hdr[], why[] and the call
     * frames, the resolver overflowed that stack and the guard page (main.c's
     * 0xA5A5A5A5 fill) then tripped the next internal allocant — gpio_install_isr_service
     * at knob-init — into a reboot loop (2026-10-12, orb-A: "***ERROR*** A stack
     * overflow in task main has been detected", caught only with comprehensive heap
     * poisoning). One PSRAM block carries both; hdr[] (~0.5 KB) stays on the stack.
     * No ensure_chunk() here either: the slot CRC reaches verify_slot_geom(), which
     * reserves its own 4 KB internal buffer guarded, mirroring orb_theme_boot. */
    uint8_t *scratch = heap_caps_malloc(ORBAPP_SETTINGS_MAX * ORBAPP_SETTINGS_WORDS * 4u +
                                        ORBAPP_SETTINGS_MAX * sizeof(orb_setting_desc_t) +
                                        ORBAPP_SCHEMA_MAX,
                                        MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    uint32_t *sw = (uint32_t *)scratch;
    orb_setting_desc_t *settings = scratch
        ? (orb_setting_desc_t *)(scratch + ORBAPP_SETTINGS_MAX * ORBAPP_SETTINGS_WORDS * 4u)
        : NULL;
    /* §57: the settings schema, read beside the table and handed to the registry,
     * which copies it into the row's own block */
    char *schema = scratch ? (char *)(settings + ORBAPP_SETTINGS_MAX) : NULL;

    /* K1-3: the boot rule's inputs, read once for the whole walk. Developer
     * mode decides an UNSIGNED_DEV slot's fate; the legacy list is the first
     * boot's photograph of the apps that predate seals. That photograph is
     * taken on this very walk — a seal-less slot whose header parses is the
     * app's own, recorded with its header's word so a later byte of change
     * un-licenses it — and the `legdone` marker makes it a once-ever event:
     * a second boot that finds a new seal-less slot does not add it, exactly
     * as the contract demands (an app appearing after K1-3 is an install,
     * and installs seal). */
    const bool devmode = orb_sigstore_devmode();
    (void)orb_lic_store_init();   /* M1f: the licence mirror the paid rows below are judged by */
    card_sweep();                 /* M1f: no plaintext scratch or half-swapped file survives a boot */
    const bool legacy_new = !orb_sigstore_legacy_done();
    uint8_t  leg_slot[8];
    uint32_t leg_crc[8];
    int      n_leg = legacy_new ? 0 : orb_sigstore_legacy_load(leg_slot, leg_crc);

    int resolved = 0;
    for (int slot = 0; slot < APPS_N_SLOTS; slot++) {
        const uint32_t base = slot_base(slot);
        uint32_t hdr[ORBAPP_HDR_WORDS];
        if (esp_partition_read(p, base, hdr, sizeof hdr) != ESP_OK) continue;
        orbapp_hdr_t h;
        char why[128];
        if (orbapp_parse_header(hdr, &h, why, sizeof why)) continue;   /* headerless slot */

        /* Header intact but is the geometry it points at still there? Re-CRC it
         * from the blob region; a mismatch means the install completed and the
         * flash has since rotted — worse than an absent app, so refuse it too. */
        const char *vw = NULL;
        if (verify_slot_geom(p, &h, slot, &vw) != ESP_OK) {
            ESP_LOGW(TAG, "app slot %d (\"%s\") failed read-back: %s — skipped",
                     slot, h.slug, vw ? vw : "geometry unreadable");
            continue;
        }

        /* Unpack the declared settings from the blob — the same table the install
         * stored there, and the only ids the app may ever write to NVS. Read the
         * wire words straight from the partition at their file-relative offset
         * (the blob starts at the file's byte 0), then hand them to the reader.
         * sw/settings are the PSRAM scratch reserved above, never this frame. */
        int n_settings = 0;
        if (h.n_settings > 0 && h.n_settings <= ORBAPP_SETTINGS_MAX) {
            if (!scratch) {                              /* PSRAM gone: no settings read */
                ESP_LOGW(TAG, "app slot %d (\"%s\"): no PSRAM for the settings scratch — skipped",
                         slot, h.slug);
                continue;
            }
            const size_t need = (size_t)h.n_settings * ORBAPP_SETTINGS_WORDS * 4u;
            if (esp_partition_read(p, base + APPS_SLOT_HDR_BYTES + h.setting_off,
                                   sw, need) != ESP_OK) {
                ESP_LOGW(TAG, "app slot %d (\"%s\"): could not read its settings — skipped",
                         slot, h.slug);
                continue;
            }
            char rwhy[128];
            if (orbapp_unpack_settings(sw, (size_t)h.n_settings * ORBAPP_SETTINGS_WORDS,
                                       h.n_settings, settings, rwhy, sizeof rwhy)) {
                ESP_LOGW(TAG, "app slot %d (\"%s\"): %s — skipped", slot, h.slug, rwhy);
                continue;
            }
            n_settings = (int)h.n_settings;
        }
        /* §57: the schema region sits in the installed prefix beside the table. Its
         * own checksum, because the slot's reaches only the geometry: a schema that
         * rotted under a completed install skips the app as its settings would. */
        uint32_t schema_len = 0;
        if (h.schema_size && schema && h.schema_size <= ORBAPP_SCHEMA_MAX) {
            if (esp_partition_read(p, base + APPS_SLOT_HDR_BYTES + h.schema_off, schema,
                                   h.schema_size) != ESP_OK ||
                esp_rom_crc32_le(0, (const uint8_t *)schema, h.schema_size) != h.schema_crc) {
                ESP_LOGW(TAG, "app slot %d (\"%s\"): its settings schema does not read back — skipped",
                         slot, h.slug);
                continue;
            }
            schema_len = h.schema_size;
        }

        /* K1-3: the seal and the load rule. The slot header this rung already
         * checksummed is the one the seal is bound to, so the rule reads both:
         * state and role from the seal, staleness against the header's own
         * word, developer mode and the legacy photo for the two ways a slot
         * can be licensed without a signature. A held row still registers —
         * the owner must SEE what the dial refused to run and why — but it
         * registers failed, so no walk, no beat, no module load reaches it. */
        uint8_t    sealbuf[ORB_SEAL_BYTES];
        orb_seal_t seal;
        memset(&seal, 0, sizeof seal);
        orb_seal_state_t sst = ORB_SEAL_DAMAGED;   /* an unreadable region is not an absent one */
        if (esp_partition_read(p, base + ORB_SEAL_OFF, sealbuf, sizeof sealbuf) == ESP_OK)
            sst = orb_seal_parse(sealbuf, &seal, seal_crc);
        bool on_legacy = false;
        if (sst == ORB_SEAL_NONE) {
            for (int k = 0; k < n_leg; k++)
                if (leg_slot[k] == (uint8_t)slot && leg_crc[k] == hdr[ORBAPP_W_HDR_CRC])
                    on_legacy = true;
            if (!on_legacy && legacy_new && n_leg < (int)(sizeof leg_slot / sizeof leg_slot[0])) {
                leg_slot[n_leg] = (uint8_t)slot;
                leg_crc[n_leg]  = hdr[ORBAPP_W_HDR_CRC];
                n_leg++;
                on_legacy = true;                  /* the photo licenses this boot's walk too */
            }
        }
        const orb_load_rule_t rule = orb_seal_load_rule(sst, &seal, hdr[ORBAPP_W_HDR_CRC],
                                                        devmode, on_legacy);
        /* M1f (design §2.5): a paid row the seal lets run still needs its licence, now.
         * The boot is the one authority: a licence that changed since the last boot
         * changed nothing until this walk read it. */
        const bool paid = (sst == ORB_SEAL_SIGNED) && (seal.flags & ORB_SEAL_PAID);
        const orb_lic_rule_t lic = (paid && rule == ORB_LOAD_YES) ? orb_lic_store_rule(h.slug) : ORB_LIC_RUN;

        orb_app_t row;
        memset(&row, 0, sizeof row);
        row.slug       = h.slug;
        row.title      = h.title;
        row.kind       = ORB_APP_KIND_APP;
        row.behaviour_kind = h.behaviour_kind;  /* D1/C6: selects the compiled module */
        row.flash_slot     = slot;              /* P4a: the row IS its slot — key stability */
        row.caps       = h.caps;                 /* D19: from the slot header only */
        row.period_ms  = h.period_ms;
        row.settings   = (n_settings > 0) ? settings : NULL;
        row.n_settings = n_settings;
        row.schema     = schema_len ? schema : NULL;
        row.schema_len = schema_len;
        row.art_offset = 0;
        row.art_bytes  = 0;        /* D21: the container carries no art */
        row.art_slot   = -1;
        /* D37: read back off the slot header this rung already checksummed, so the
         * identity the listing reports is the one the flash carries even after a
         * half-completed install or a card swapped between boots — the case where a
         * hub's own idea of what it shipped is worth least. */
        row.geom_crc   = h.geom_crc;
        row.code_crc   = h.code_crc;
        row.code_size  = h.code_size;
        row.serial     = h.serial;
        row.editor_crc = h.editor_crc;
        /* S6 (§4.1): the stamp the card itself carries, read off the header this rung
         * just checksummed — so a swapped card reports its own versions and not the
         * ones the hub remembers shipping. */
        row.version    = h.version;
        /* K1-3: the seal's shadow on the row, so the listing answers "signed",
         * "dev" or "legacy" without opening the slot again; a held row says
         * HELD and keeps its reason in the refused word beside it. */
        row.sig_role   = (sst == ORB_SEAL_SIGNED) ? (uint8_t)seal.role : 0;
        row.paid       = paid;
        const char *held_why = NULL;
        if (rule == ORB_LOAD_YES && lic != ORB_LIC_RUN) {
            row.sig_state = ORB_APP_SIG_HELD;
            row.sig_replaceable = true;            /* a delivery with a good licence replaces it */
            row.held_lic  = (uint8_t)lic;
            row.failed    = true;
            held_why = orb_lic_rule_word(lic, ORB_LIC_FORM_HELD);
        } else if (rule == ORB_LOAD_YES) {
            row.sig_state = (sst == ORB_SEAL_SIGNED)     ? ORB_APP_SIG_SIGNED :
                            (sst == ORB_SEAL_UNSIGNED_DEV) ? ORB_APP_SIG_DEV
                                                           : ORB_APP_SIG_LEGACY;
        } else {
            row.sig_state = ORB_APP_SIG_HELD;
            row.sig_replaceable = orb_seal_held_replaceable(rule);   /* BF8: not the owner's */
            row.failed    = true;                  /* listed, never run: the walk skips it */
            held_why = orb_seal_held_reason(rule);
        }
        if (orb_app_card_upsert(&row) < 0) {
            ESP_LOGW(TAG, "app slot %d: registry refused it", slot);
            continue;
        }
        if (held_why) {
            /* The existing refused-at-boot mechanism, not a parallel one: the
             * page already prints what orb_svc_note_refused recorded, and the
             * owner's clear-faults door stays the single "try it again" path.
             * The row is NOT counted resolved: it is not on the dial. */
            const orb_app_t *held = orb_app_row(ORB_APP_BASE + slot);
            if (held) {
                char hw[64];
                snprintf(hw, sizeof hw, "held: %s", held_why);
                orb_svc_note_refused(held, hw);
            }
            ESP_LOGW(TAG, "app slot %d (\"%s\"): held — %s", slot, h.slug, held_why);
            continue;
        }
        resolved++;
    }

    /* Release the transient buffers this resolver reserved, so it leaves no
     * internal or PSRAM block behind for the display or the knob. A later install
     * reserves the read buffer again through ensure_chunk(). */
    chunk_release();
    if (scratch) heap_caps_free(scratch);

    /* K1-3: the first boot's photograph becomes a fact once the walk is done —
     * recorded (even when it came out empty) and marked done in the same call,
     * so no second boot ever adds another app to it. */
    if (legacy_new)
        orb_sigstore_legacy_capture(leg_slot, leg_crc, n_leg);

    ESP_LOGI(TAG, "resolved %d installed app%s from the \"" APPS_PARTITION_NAME "\" partition",
             resolved, resolved == 1 ? "" : "s");
    return resolved;
}

/* ============================================================================
 *  P4a — the owner's doors: uninstall and the fault clear (plan §8 P4, B4).
 *  There is no enable door: an app is installed or it is not (§43.3).
 * =========================================================================== */


/* ---- P7.4: the code tier's load rung (plan §8 P7, D20/D27) -----------------
 *
 * The boot rung after the broker's words load and before init_all builds
 * screens: every installed WASM-kind row gets its module read back from its slot
 * and handed to the engine. It runs HERE, not inside the wasm module, because
 * only this file knows the slot layout (D9's geometry) — the shim takes bytes,
 * never partition offsets, exactly as it takes settings the caller unpacked.
 *
 * Read-back CRC before the engine sees a byte, mirroring verify_slot_geom: a
 * slot whose module rotted since install is refused at this rung, and init_all
 * then drops the row the same way it drops any app whose init refuses — the
 * dial boots fine without it, which is the whole D27 promise applied to flash
 * rather than to the card. A disabled row is never read at all: an app the
 * owner turned off must not cost 128 KB of PSRAM or a runtime. */
static esp_err_t wasm_row_load(const esp_partition_t *p, orb_app_t *row,
                               char *why, size_t whysz)
{
    const int slot = row->flash_slot;
    /* M1f: a held row never loads, whatever cleared its fault word since the boot held it
     * (a paid app without its licence is held, and the boot is the one that decides). */
    if (row->sig_state == ORB_APP_SIG_HELD) {
        snprintf(why, whysz, "held: it may not run on this orb now");
        return ESP_ERR_NOT_ALLOWED;
    }
    if (orb_wasm_loaded(slot)) return ESP_OK;          /* already resident */
    uint32_t hdr[ORBAPP_HDR_WORDS];
    if (esp_partition_read(p, slot_base(slot), hdr, sizeof hdr) != ESP_OK) {
        snprintf(why, whysz, "the slot header could not be read");
        return ESP_FAIL;
    }
    orbapp_hdr_t h;
    char rwhy[128];
    if (orbapp_parse_header(hdr, &h, rwhy, sizeof rwhy)) {
        snprintf(why, whysz, "its header no longer parses: %.64s", rwhy);
        return ESP_ERR_INVALID_CRC;
    }
    /* Defensive bound on a header whose CRC passes: the region must still fit
     * the slot blob, or no read below is trustworthy. */
    if (h.code_size == 0 || h.code_size > APPS_SLOT_GEOM_CAP ||
        h.code_off > APPS_SLOT_GEOM_CAP - h.code_size) {
        snprintf(why, whysz, "its code region is larger than the slot");
        return ESP_ERR_INVALID_SIZE;
    }
    /* The image lands in PSRAM whole: m3 parses lazily and keeps the pointer
     * only until orb_wasm_load makes its OWN copy (orb_app_wasm.c), so this
     * buffer is freed by us right after — unlike the shim's, which is the
     * runtime's for the module's life. */
    uint8_t *buf = heap_caps_malloc(h.code_size, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (!buf) { snprintf(why, whysz, "no PSRAM for the module"); return ESP_ERR_NO_MEM; }
    const uint32_t base = slot_base(slot) + APPS_SLOT_HDR_BYTES + h.code_off;
    esp_err_t e = ESP_OK;
    for (uint32_t off = 0; off < h.code_size; ) {
        const uint32_t want = (h.code_size - off > 4096u) ? 4096u : h.code_size - off;
        if (esp_partition_read(p, base + off, buf + off, want) != ESP_OK) {
            e = ESP_FAIL;
            break;
        }
        off += want;
    }
    /* K1-3: the seal's other half, BEFORE the read-back CRC and the load. The
     * CRC says the flash never rotted; only the install-time hash says these
     * are the bytes the check signed, so a sealed row verifies both and the
     * engine never sees a module the seal does not vouch for. A slot whose
     * header no longer matches its seal is the torn-upgrade case the seal
     * exists for. Legacy rows (no seal word) load exactly as they always did,
     * CRC first and unchanged. */
    if (e == ESP_OK && (row->sig_state == ORB_APP_SIG_SIGNED ||
                       row->sig_state == ORB_APP_SIG_DEV)) {
        uint8_t    sealbuf[ORB_SEAL_BYTES];
        orb_seal_t seal;
        memset(&seal, 0, sizeof seal);
        const orb_seal_state_t want = (row->sig_state == ORB_APP_SIG_SIGNED)
                                          ? ORB_SEAL_SIGNED : ORB_SEAL_UNSIGNED_DEV;
        const bool sealed =
            esp_partition_read(p, slot_base(slot) + ORB_SEAL_OFF, sealbuf, sizeof sealbuf) == ESP_OK &&
            orb_seal_parse(sealbuf, &seal, seal_crc) == want &&
            seal.hdr_crc == hdr[ORBAPP_W_HDR_CRC];
        if (!sealed) {
            snprintf(why, whysz, "%s", orb_seal_held_reason(ORB_LOAD_HELD_STALE));
            e = ESP_ERR_INVALID_CRC;
        } else {
            bool hashed = false;
            for (int k = 0; k < 32; k++)
                if (seal.code_sha256[k]) { hashed = true; break; }
            if (hashed) {
                static uint8_t code_hash[32];   /* this rung is serial: one boot walk,
                                                 * one worker, one landing at a time */
                mbedtls_sha256(buf, h.code_size, code_hash, 0);
                if (memcmp(code_hash, seal.code_sha256, sizeof code_hash) != 0) {
                    snprintf(why, whysz, "%s",
                             "the app's code on the card changed since it was installed");
                    e = ESP_ERR_INVALID_CRC;
                }
            }
        }
    }
    if (e == ESP_OK && esp_rom_crc32_le(0, buf, h.code_size) != h.code_crc) {
        snprintf(why, whysz, "the module did not read back intact");
        e = ESP_ERR_INVALID_CRC;
    }
    if (e == ESP_OK) {
        e = orb_wasm_load(slot, &h, buf, h.code_size);
        if (e == ESP_OK) orb_wasm_bind_app(slot, row);
        else snprintf(why, whysz, "%s", orb_wasm_load_why()[0] ? orb_wasm_load_why() : "the engine refused the module");
    }
    heap_caps_free(buf);
    return e;
}

/* §63 2b: the load rung opened to the live landing. It is wasm_row_load with the
 * partition the boot ladder uses, so the caller that arrived over a door cannot get a
 * slot read from a partition that is not there, and so the load stays in this one file:
 * the flash layout is this module's secret and the landing callback has no business
 * knowing slot bases and CRCs. LVGL task (the landing) or worker (the ladder) only. */
esp_err_t orb_app_install_load_row(orb_app_t *row, char *why, size_t whysz)
{
    if (!row) return ESP_ERR_INVALID_ARG;
    const esp_partition_t *p = apps_partition();
    if (!p) {
        if (why && whysz) snprintf(why, whysz, "the apps partition is not there");
        return ESP_ERR_NOT_FOUND;
    }
    return wasm_row_load(p, row, why, whysz);
}

void orb_app_install_apply_code(void)
{
    const esp_partition_t *p = apps_partition();
    if (!p) return;                                    /* no partition: no code apps */
    for (size_t i = ORB_APP_BASE; i < orb_app_rows(); i++) {
        const orb_app_t *row = orb_app_row(i);
        if (!row || !row->installed || row->failed) continue;
        if (row->behaviour_kind != ORB_BEHAVIOUR_WASM) continue;
        /* C2 rows stay cold: init_all runs next and quarantines them, and a
         * quarantined app must not cost its memory while it is quarantined. */
        if (orb_svc_faulted(row)) continue;
        char why[128] = "";
        /* F26: the reset record names this row while its code loads, so a load that ends
         * the boot (a crash, or a hang the boot guard turns into one) marks this app
         * failed for the next boot instead of ending every boot after it. */
        orb_svc_boot_stamp(row);
        const esp_err_t le = wasm_row_load(p, (orb_app_t *)row, why, sizeof why);
        orb_svc_boot_stamp(NULL);
        if (le != ESP_OK) {
            ESP_LOGW(TAG, "code app \"%s\" refused at load: %s", row->slug, why);
            orb_svc_note_refused(row, why);    /* the row says why, not only the log */
        } else {
            orb_svc_note_refused(row, "");
        }
            /* No rollback: init_all calls the module's init, gets FAIL
             * for the row that never loaded, and drops it from the carousel —
             * the same refusal path every other app's broken init already walks,
             * so one broken module cannot cost the dial anything but its slot. */
    }
}

/* One refusal sentence for both doors. */
static esp_err_t door_refuse(esp_err_t e, const char *w, char *why, size_t whysz)
{
    if (why && whysz) snprintf(why, whysz, "%s", w);
    ESP_LOGW(TAG, "owner door: %s", w);
    return e;
}

/* Shared front of both doors: a usable name, no card job in the way, and the
 * slug's resident row. Returns NULL and fills why otherwise. Compiled/shell
 * rows answer NOT_SUPPORTED with the same sentence on both doors. */
static const orb_app_t *door_open(const char *slug, char *why, size_t whysz,
                                  esp_err_t *err)
{
    if (!slug || !orb_sd_name_ok(slug)) {
        *err = door_refuse(ESP_ERR_INVALID_ARG, "not a usable app name", why, whysz);
        return NULL;
    }
    /* The gate refuses a door asked for while the card is committed elsewhere.
     * A door already running on the worker — the glass's own uninstall
     * press, posted as this job — meets only its own busy flag, so the gate
     * must not refuse it: that deadlock refused every switch press on the
     * dial. The upload window is a separate, non-worker thing and still refuses. */
    if ((orb_jobs_busy() && !orb_jobs_on_worker()) || orb_app_upload_busy()) {
        *err = door_refuse(ESP_ERR_INVALID_STATE,
                           "a card job is running — try again when it finishes",
                           why, whysz);
        return NULL;
    }
    const orb_app_t *row = orb_app_find_slug(slug);
    if (!row || !row->installed) {
        *err = door_refuse(ESP_ERR_NOT_FOUND,
                           "no app by that name is installed on this dial", why, whysz);
        return NULL;
    }
    if (!orb_app_is_card(row)) {
        *err = door_refuse(ESP_ERR_NOT_SUPPORTED,
                           "the shell menu is part of the dial — it cannot be uninstalled",
                           why, whysz);
        return NULL;
    }
    return row;
}


/* The other owner door: clear one app's fault record (C2's quarantine) — the one
 * way an installed app the OS stopped running comes back, card or compiled tier.
 * A dial whose menu panicked at boot had, before this door, one way back: RESET
 * ALL, which also wipes the owner's WiFi.
 *
 * This door clears only the fault record. It skips both door_open gates on
 * purpose: the app is a built-in (not a card), and a quarantine is exactly the
 * state where installed reads false, so requiring an install would defeat the
 * door's whole point. It validates the name and the no-card-job front the same
 * way, then clears the broker's word and mirrors it into RAM. The screen is NOT
 * rebuilt here: re-running a built-in app's iface->init off the httpd task is
 * the widget race every rule in input_router.c exists to avoid, so the app
 * returns on the next reboot, when init_all finds its fault word gone. */
esp_err_t orb_app_clear_faults(const char *slug, char *why, size_t whysz)
{
    if (why && whysz) why[0] = '\0';
    if (!slug || !orb_sd_name_ok(slug))
        return door_refuse(ESP_ERR_INVALID_ARG, "not a usable app name", why, whysz);
    if (orb_jobs_busy() || orb_app_upload_busy())
        return door_refuse(ESP_ERR_INVALID_STATE,
                           "a card job is running — try again when it finishes",
                           why, whysz);
    const orb_app_t *row = orb_app_find_slug(slug);
    if (!row)
        return door_refuse(ESP_ERR_NOT_FOUND,
                           "no app by that name is known to this dial", why, whysz);
    if (orb_app_index_of(row) < 0)
        return door_refuse(ESP_ERR_NOT_FOUND,
                           "that app has no fault record to clear", why, whysz);

    if (row->sig_state == ORB_APP_SIG_HELD && row->held_lic)   /* M1f: a licence, not a fault */
        return door_refuse(ESP_ERR_NOT_ALLOWED,
                           orb_lic_rule_word((orb_lic_rule_t)row->held_lic, ORB_LIC_FORM_SENTENCE),
                           why, whysz);
    orb_app_t *a = (orb_app_t *)row;
    const esp_err_t e = orb_svc_clear_faults(a);
    if (e != ESP_OK)
        return door_refuse(e, "the fault record would not clear — the app stays failed",
                           why, whysz);
    a->failed = false;
    a->fault_count = 0;
    ESP_LOGI(TAG, "fault record cleared for \"%s\"%s", a->slug,
             orb_app_is_card(a) ? "" : " — a reboot rebuilds it into the carousel");
    return ESP_OK;
}

/* §63: the engine states a door asked the LVGL task to free, one bit per flash slot.
 * A door may not call orb_wasm_evict itself — it runs on the httpd task, and the
 * release it wants frees a runtime the LVGL task may be inside — so it sets a bit and
 * posts one callback that drains the whole mask. Bits set while a callback is in
 * flight are drained by the next post, which is why the post waits (bounded) instead
 * of dropping: an app the owner deleted keeps its memory until a later eviction or a
 * reboot, and the delete itself already succeeded. */
static volatile uint32_t s_evict_mask;
static volatile bool     s_evict_busy;

static void evict_landed(void *arg)                   /* LVGL task */
{
    (void)arg;
    const uint32_t m = s_evict_mask;
    s_evict_mask = 0;
    s_evict_busy = false;
    for (uint32_t bit = 0; bit < 8 * sizeof m; bit++)
        if (m & (1u << bit)) orb_wasm_evict((int)bit);
}

static void evict_post(int slot)
{
    if (slot < 0 || slot >= (int)(8 * sizeof s_evict_mask)) return;
    int waited = 0;
    while (s_evict_busy && waited < UNHOME_WAIT_MS) {
        vTaskDelay(pdMS_TO_TICKS(20));
        waited += 20;
    }
    if (s_evict_busy) {
        ESP_LOGW(TAG, "uninstall slot %d: its engine state waits for a later eviction — "
                      "the app itself is gone", slot);
        return;
    }
    s_evict_mask |= 1u << slot;
    s_evict_busy = true;
    lv_async_call(evict_landed, NULL);
}

/* The registry row is dropped ON THE LVGL TASK, never from this door's own task.
 * The door runs on httpd or the worker, and the LVGL task walks the rows:
 * orb_app_service_all gathers the walkable list, then calls each iface->service. A
 * memset landing between the two read iface NULL and the dial faulted at NULL+0x24,
 * service's offset (Gold, 2026-11-21, v1.8.3+3b107ad: LoadProhibited in task lvgl,
 * orb_app.c:1085). It also freed the schema a settings page on the glass may be
 * reading. orb_app_card_upsert holds the same rule from the other side: it never
 * rewrites a built row off that task. Like the D38 wait, this needs a polling dial,
 * and the door is never called from the LVGL task itself (its callers are the httpd
 * route and the menu's worker jobs), so the wait cannot be waiting on itself. One
 * removal at a time: the door is serialized by the card-job gate, and a removal
 * that never ran keeps s_rm pending, so the next one refuses rather than reuse it. */
static struct {
    char          slug[ORBAPP_SLUG_MAX];
    volatile bool pending;
    volatile bool ok;
} s_rm;

static void remove_landed(void *arg)
{
    (void)arg;
    s_rm.ok = orb_app_card_remove(s_rm.slug);
    s_rm.pending = false;
}

static bool card_remove_on_lvgl(const char *slug)
{
    if (s_rm.pending) return false;
    strlcpy(s_rm.slug, slug, sizeof s_rm.slug);
    s_rm.ok = false;
    s_rm.pending = true;
    lv_async_call(remove_landed, NULL);
    for (int waited = 0; s_rm.pending && waited < UNHOME_WAIT_MS; waited += 20)
        vTaskDelay(pdMS_TO_TICKS(20));
    return !s_rm.pending && s_rm.ok;
}

esp_err_t orb_app_uninstall(const char *slug, char *why, size_t whysz)
{
    if (why && whysz) why[0] = '\0';
    esp_err_t err = ESP_OK;
    const orb_app_t *row = door_open(slug, why, whysz, &err);
    if (!row) return err;
    if (orb_app_current() == row || row->active) {
        /* D38, amended by §63: an app on the glass is uninstallable — the door moves the
         * dial itself. Where it moves it changed: the owner's table says the dial goes to
         * the NEXT app in the carousel order, not to home, because a delete in the middle
         * of a dial is a deletion and not an exit. The rule the refusal protected stands
         * (the registry may not lose the row the knob is holding, orb_app.c:563) and so
         * does the mechanism: input_router_request is task-safe, it records a pointer the
         * LVGL poll applies within one 10 ms tick, and leaving the glass clears the row's
         * active bit (orb_app_activate's old->active=false). So this task asks for the
         * neighbour and waits for the switch to land, bounded: a dial whose poll cannot
         * run is a dial that will not take the erase either, and the honest answer stays
         * a refusal. With no neighbour to name — the deleted app is the only walkable row
         * — home is the one place the knob can go. */
        /* The next APP: the carousel's walk also stands on the Settings shell, and an
         * uninstall that landed there read as the dial leaving the apps (Gold, 2026-11-09). */
        const orb_app_t *next = orb_app_neighbour(row, 1);
        for (int hop = 0; next && next != row && !orb_app_is_card(next) && hop < 16; hop++)
            next = orb_app_neighbour(next, 1);
        /* No other app on the orb: home, which is the Settings shell (D35), always there. */
        if (!next || next == row || !orb_app_is_card(next)) next = orb_app_home();
        if (!next || next == row)
            return door_refuse(ESP_ERR_INVALID_STATE,
                               "it is the only app the dial can show — nowhere to move",
                               why, whysz);
        input_router_request(next);
        int waited_ms = 0;
        while ((orb_app_current() == row || row->active) &&
               waited_ms < UNHOME_WAIT_MS) {
            vTaskDelay(pdMS_TO_TICKS(20));
            waited_ms += 20;
        }
        if (orb_app_current() == row || row->active)
            return door_refuse(ESP_ERR_INVALID_STATE,
                               "the dial would not leave the app — try again",
                               why, whysz);
    }

    const int slot = orb_app_index_of(row);
    const esp_partition_t *p = apps_partition();

    /* Which flash slot carries it? The headers are the truth (read_slots is
     * the installer's own census); a row whose slot cannot be found is the
     * registry disagreeing with flash — finish the removal anyway: the ledger
     * row and the owner words are real state to clear, and the next boot's
     * resolve would drop the row regardless. */
    int fslot = -1;
    if (p) {
        orbapp_install_slots_t sl;
        read_slots(p, slug, &sl);
        fslot = sl.existing_slot;
    }
    if (fslot >= 0) {
        /* Header sector only: from this byte the D9 rule makes the app no app
         * at all — no reboot needed, nothing aliases a headerless slot, and
         * the blob bytes below cost nobody until the slot's next copy erases
         * them (an uninstalled slot reads to every reader exactly as a slot a
         * torn install never completed: absent). */
        const esp_err_t e = esp_partition_erase_range(p, slot_base(fslot),
                                                      APPS_SLOT_HDR_BYTES);
        if (e != ESP_OK)
            return door_refuse(e, "the flash would not erase — the app is still installed",
                               why, whysz);
    } else {
        ESP_LOGW(TAG, "uninstall \"%s\": no flash slot found for it — clearing the "
                      "registry and the owner words only", slug);
    }
    /* K1-3: a legacy licence dies with the slot it licensed — the entry is
     * (slot, header) by construction, so a reinstalled app in the same slot is
     * an install with a seal, not a photograph. A no-op when the list never
     * named this slot, which every non-legacy uninstall is. */
    if (fslot >= 0)
        orb_sigstore_legacy_drop((uint8_t)fslot);

    /* Erase first, then the words, then the row: every power cut between the
     * three leaves the app already dead (D9) and at worst stale words on a
     * dirty slot, which the next fresh install wipes. */
    /* §63: a code app's engine state IS released now — the door's own half of the
     * owner's table ("deleted … its engine is freed"). It cannot be released HERE:
     * this door runs on the httpd task while the LVGL task may be inside the module's
     * service hook, and a slot_release under it is the race every rule here exists to
     * avoid. So the release is posted (evict_post above) and the dial has already left
     * the row, which is what makes posting it safe: the beat timer parks off-glass
     * (orb_app_wasm.c:684) and no registry walk can reach the slot again, so the one
     * frame between this line and the callback holds an idle runtime whose row is
     * memset — the same exposure the state had, for a whole boot, under the rule this
     * replaces. */
    /* §43: the app's secrets are owner words too — an API key must not outlive the
     * app it was entered for. Erased while the row still names what it declared. */
    orb_app_cred_forget(orb_app_find_slug(slug));
    orb_rotation_forget(slug);         /* §68 rule 4: an idle app that was this one: back to Dim */
    orb_photo_forget(slug);            /* §71.6: the photo engine lets go; the app's folder
                                          on the card stays (the delete is the owner's offer) */
    if (orb_svc_forget_row(slot) != ESP_OK)
        ESP_LOGW(TAG, "uninstall \"%s\": some owner words could not be erased — "
                      "reinstalling will wipe them again", slug);
    if (!card_remove_on_lvgl(slug))
        return door_refuse(ESP_ERR_INVALID_STATE,
                           "it came off the flash but the registry still holds it",
                           why, whysz);
    evict_post(fslot);
    ESP_LOGI(TAG, "uninstalled \"%s\" from app slot %d", slug, fslot);
    orb_studio_holds_changed();        /* v1.9.16 bench round 2: the site hears it now, not at
                                        * the next session or check-in */
    return ESP_OK;
}

/* ============================================================================ *
 *  The browser→card upload. Mirror of orb_theme_upload_* (orb_theme.c:1835),
 *  for an .orbapp into the OS-owned /sd/apps drop zone. Bytes land in
 *  upload.part under the one card lock; the container is verified IN FULL —
 *  reader ladder plus both payload CRCs — off the card, and only then rename()d
 *  to the <slug>.orbapp its OWN header names. Half-arrived or damaged bytes are
 *  deleted, never published, so a torn upload can never be listed as an app the
 *  install then selects. The scratch carries no ORB_APP_EXT, so orb_files_walk
 *  (and therefore the install's resolve-by-stem) cannot select it, exactly as the
 *  theme scratch is invisible to orb_theme_scan.                                        *
 * =========================================================================== */

/* The upload in progress. orb_app_upload_busy() is the gate every scan checks
 * first, so at most one exists — which is what lets the scratch keep one fixed
 * name and the card lock stay held across the whole transfer. */
struct orb_app_up {
    int      fd;
    char     tmp[ORB_SD_PATH_MAX];
    uint32_t got;
};
static orb_app_up_t *s_up;

/* Not .orbapp, so the walk never lists it and the install never resolves it. One
 * fixed name (in /sd/apps, where the theme's upload.part lives in /sd/themes), so
 * the two uploads cannot collide and a single scratch cannot race a second. */

/* Validate an open container's header block the way the reader does — parse, then
 * the identity triple against the FILENAME the file will be filed under (derived
 * from the header's own slug, since an upload has no name on disk yet), then the
 * placement rule. Returns the refusal sentence, or NULL. A caller-supplied stem
 * would be the only difference from read_and_check_header, and there is none here:
 * the upload's destination IS whatever this header says it is. */
static const char *app_hdr_validate(int fd, orbapp_hdr_t *h)
{
    uint32_t hdr[ORBAPP_HDR_WORDS];
    size_t pos = 0;
    if (rd_at(fd, &pos, (uint8_t *)hdr, sizeof hdr) != (ssize_t)sizeof hdr)
        return "the file ends inside its own header block — re-send it";

    /* Static for the same reason read_and_check_header's is: the door prints
     * this sentence after the frame that held it is gone. Runs only on the
     * httpd task, one upload at a time (orb_app_upload_begin's gate). */
    static char why[160];
    const char *r = orbapp_parse_header(hdr, h, why, sizeof why);
    if (r) return r;

    char fname[ORBAPP_SLUG_MAX + 16];
    snprintf(fname, sizeof fname, "%s%s", h->slug, ORB_APP_EXT);
    r = orbapp_check_header(h, 0, false, fname, why, sizeof why);
    if (r) return r;
    return orbapp_check_file_layout(h, why, sizeof why);
}

bool orb_app_upload_busy(void) { return s_up != NULL; }

esp_err_t orb_app_upload_begin(orb_app_up_t **out)
{
    *out = NULL;
    if (s_up) return ESP_ERR_INVALID_STATE;                 /* one at a time */
    const orb_file_src_t *src = orb_files_src(ORB_APP_SCAN_SLUG, ORB_APP_SCAN_ID);
    if (!src) return ESP_ERR_NOT_FOUND;
    if (orb_sd_ensure_mounted() != ESP_OK) return ESP_ERR_NOT_FOUND;
    /* /sd/apps may have been deleted from the file manager; the scratch path
     * below cannot be opened without its parent (FR_NO_PATH). */
    orb_sd_ensure_store_dirs();
    /* No card read buffer reserved HERE, and none needed: the upload verifies only
     * the header block (a stack copy), not the payload. The payload CRCs are the
     * INSTALL's job — orb_app_install() runs verify_payload() off the card before
     * the first erase (D9), and orb_app_scan.c:17 states the division outright:
     * only the header is read at the card-facing tiers. Checking the whole payload
     * here would need install.c's internal DMA buffer from the httpd task, where
     * the WiFi/SDMMC scratch already contends for contiguous internal heap — the
     * exact squeeze h_apps_list documents as ESP_ERR_HTTPD_TASK. The install is the
     * right place to pay it: it runs on the worker, off the dial's hot path. */

    orb_app_up_t *u = calloc(1, sizeof *u);
    if (!u) return ESP_ERR_NO_MEM;
    /* The scratch path is built from the OS's own declared apps directory, never
     * from a client string — the destination filename is not even known yet,
     * because it is the slug still inside the bytes still arriving. */
    const int n = snprintf(u->tmp, sizeof u->tmp, "%s/%s", src->dir, APPS_SCRATCH);
    if (n < 0 || (size_t)n >= sizeof u->tmp) { free(u); return ESP_ERR_INVALID_SIZE; }

    /* Ruling 2026-11-18, the theme upload's rule verbatim: the scratch lives open from
     * here to upload_end's close across function returns, so USB disk mode is locked out
     * for the window (orb_sd.h). Refused begin = the door's existing no-card answer
     * (ESP_ERR_NOT_FOUND → 503); the claim ends in upload_end and upload_cancel, every
     * path. */
    if (!orb_sd_write_begin()) { free(u); return ESP_ERR_NOT_FOUND; }

    /* Bench integration-9b F27: the card lock is held per slice, not across the body. The
     * open and each data() write take it and give it back, and end()/cancel() take it for
     * the verify and the filing; between slices the card is free, so a listing another
     * caller asks for while the body crosses waits one slice, not the whole upload. The
     * scratch stays open in between: FatFs is FF_FS_REENTRANT (orb_sd_space's reasoning),
     * and the scratch is no name any walk lists. */
    orb_sd_lock();
    u->fd = open(u->tmp, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (u->fd < 0) {
        const int e = errno;
        orb_sd_unlock(); orb_sd_write_end(); free(u);
        ESP_LOGW(TAG, "app upload: create failed (%s)", strerror(e));
        return ESP_FAIL;
    }
    orb_sd_unlock();
    s_up = u;
    *out = u;
    ESP_LOGI(TAG, "uploading an app to the card");
    return ESP_OK;
}

esp_err_t orb_app_upload_data(orb_app_up_t *u, const void *buf, size_t n)
{
    if (!u || u != s_up) return ESP_ERR_INVALID_STATE;
    if (u->got + n > ORB_APP_UPLOAD_MAX) {
        /* Refused before the write, not after (orb_theme.c:1915). */
        return ESP_ERR_INVALID_SIZE;
    }
    const uint8_t *p = buf;
    /* F27: between slices the card is free, and another caller's mount probe may have found
     * it gone and unmounted it; a write into that is a refusal, not a remount under us. */
    if (orb_sd_ensure_mounted() != ESP_OK) return ESP_FAIL;
    orb_sd_note_write();
    orb_sd_lock();                        /* F27: one slice's hold, given back below */
    while (n) {
        const ssize_t w = write(u->fd, p, n);
        if (w <= 0) {
            const int e = errno;
            orb_sd_unlock();
            ESP_LOGW(TAG, "app upload: card write failed (%s)", strerror(e));
            /* ENOMEM is FatFS's FR_NOT_ENOUGH_CORE: the sdmmc driver could not get
             * its own internal scratch. A capacity verdict, never a size one —
             * §17.6's evidence is a 125 B ask refused by a fragmented pool. */
            if (e == ENOMEM) return ESP_ERR_NO_MEM;
            return ESP_FAIL;              /* ENOSPC and friends: caller reports it */
        }
        p += w; n -= (size_t)w; u->got += (uint32_t)w;
    }
    orb_sd_unlock();
    return ESP_OK;
}

esp_err_t orb_app_upload_head(orb_app_up_t *u, void *buf, size_t n)
{
    if (!u || u != s_up || !buf) return ESP_ERR_INVALID_STATE;
    if (n > u->got) return ESP_ERR_INVALID_SIZE;
    if (orb_sd_ensure_mounted() != ESP_OK) return ESP_FAIL;   /* F27: free between slices */
    esp_err_t r = ESP_FAIL;
    orb_sd_lock();
    /* The sync puts the written length in the directory entry and the scratch's dirty
     * sector on the card; only then does a second handle see the bytes (orb_app_install.h). */
    if (fsync(u->fd) == 0) {
        const int fd = open(u->tmp, O_RDONLY);
        if (fd >= 0) {
            size_t pos = 0;
            if (rd_at(fd, &pos, buf, n) == (ssize_t)n) r = ESP_OK;
            close(fd);
        }
    }
    orb_sd_unlock();
    if (r != ESP_OK) ESP_LOGW(TAG, "app upload: the scratch's first %u B could not be read back", (unsigned)n);
    return r;
}

/* Byte-for-byte compare two card files. Sizes first (stat), then the bytes in
 * chunks. Used only when the header identity tuple already matched, so "identical"
 * here means the two files really are the same bytes — not merely the same stamp.
 * A tuple match cannot see a K1 signature trailer or any byte the region CRCs do
 * not cover (bench F3), and only this comparison may call a re-upload unchanged.
 *
 * Returns true only when the two files are the same length AND every byte agrees.
 * A stat/open/read failure is "different" (never identical — the door fails safe
 * toward replacing or refusing, and a card read that died must not be filed as a
 * quiet re-send). The two 512-byte read buffers live in PSRAM, not the httpd task's
 * 8 KB stack and not internal RAM: this runs under the card lock on the httpd task,
 * and the FatFs chain already spends most of that stack (orb_app_upload_end's own
 * comment). A single heap_caps_malloc backs both halves; freed on every path. */
enum { APP_CMP_CHUNK = 512 };
static bool app_upload_bytes_identical(const char *path_new, const char *path_old)
{
    struct stat sn, so;
    if (stat(path_new, &sn) != 0 || stat(path_old, &so) != 0)
        return false;                              /* unreadable: not identical */
    if (sn.st_size != so.st_size)
        return false;                              /* different sizes are different */

    const int f_new = open(path_new, O_RDONLY);
    if (f_new < 0) return false;
    const int f_old = open(path_old, O_RDONLY);
    if (f_old < 0) { close(f_new); return false; }

    uint8_t *buf = heap_caps_malloc(2 * APP_CMP_CHUNK, MALLOC_CAP_SPIRAM);
    if (!buf) buf = malloc(2 * APP_CMP_CHUNK);     /* only when PSRAM gave none */
    bool same = (buf != NULL);
    size_t npos = 0, opos = 0;
    while (same && npos < (size_t)sn.st_size) {
        size_t want = (size_t)sn.st_size - npos;
        if (want > APP_CMP_CHUNK) want = APP_CMP_CHUNK;
        if (rd_at(f_new, &npos, buf, want) != (ssize_t)want) same = false;
        else if (rd_at(f_old, &opos, buf + APP_CMP_CHUNK, want) != (ssize_t)want) same = false;
        else if (memcmp(buf, buf + APP_CMP_CHUNK, want) != 0) same = false;
    }
    if (buf) heap_caps_free(buf);                   /* plain malloc pairs with this too */
    close(f_new); close(f_old);
    if (!same)
        ESP_LOGI(TAG, "app upload: \"%s\" shares its header but not its bytes", path_old);
    return same;
}

esp_err_t orb_app_upload_end(orb_app_up_t **u, bool overwrite, const char **why)
{
    orb_app_up_t *const up = *u;
    *why = NULL;
    if (!up || up != s_up) { *why = "no upload is in progress"; return ESP_ERR_INVALID_STATE; }

    (void)orb_sd_ensure_mounted();   /* F27: the card was free between slices; a gone one fails the open below */
    orb_sd_lock();                   /* F27: the verify and the filing are one hold */
    close(up->fd);
    s_up = NULL;                     /* the card is locked; released below */

    /* Verify the file that is NOW on the card — not the bytes that passed through
     * this handler. A card that dropped a write, or a client that lied about the
     * length, is caught here rather than by the install three boots later. */
    const int fd = open(up->tmp, O_RDONLY);
    if (fd < 0) {
        *why = "the uploaded file is not on the card";
        unlink(up->tmp); orb_sd_unlock(); orb_sd_write_end(); free(up);
        return ESP_FAIL;
    }
    orbapp_hdr_t h;
    /* Header-only verify, matching the card-facing tier's contract (scan.c:17) and
     * the install's re-verify: app_hdr_validate reads only the header block (a stack
     * copy, ~150 B), so the httpd task never reaches for install.c's internal DMA
     * buffer. The whole payload CRCs are run off the card by orb_app_install()
     * before the first erase (D9), so a container whose art/geometry disagree with
     * its header never reaches a live slot even if it is filed and listed here. */
    const char *r = app_hdr_validate(fd, &h);
    close(fd);

    /* The card filename is the header's own slug, filed by orb_files_path (which
     * appends .orbapp and re-runs orb_sd_name_ok). Nothing the client named this
     * upload — the destination is whatever this decides, from bytes that had to
     * arrive intact. app_hdr_validate already refused a header with no usable slug. */
    char final[ORB_SD_PATH_MAX];
    const orb_file_src_t *src = orb_files_src(ORB_APP_SCAN_SLUG, ORB_APP_SCAN_ID);
    if (!r && (!src || !orb_files_path(src, h.slug, final, sizeof final)))
        r = "the app name is not one the card can hold";

    /* Duplicate policy, the theme's rule verbatim: a file already sits at this
     * path. Byte-identical on the identity tuple is the same app re-sent — accept
     * quietly and leave the file that is there. Different bytes are a real
     * collision: refuse without ?overwrite=1, because silently replacing an app
     * the owner installed is the surprise this whole rule exists to prevent. */
    bool replace = false;
    /* BF8 (bf-v191 firmware §8.4, owner Q8): a held app — unsigned under developer mode off,
     * no recorded check, a stale seal — is not the owner's: it cannot run, so a new container
     * of its slug replaces it without ?overwrite=1, and the old one is kept as .held. The new
     * bytes still face the install's own signature check and the boot's load rule, so a
     * forged or unsigned replacement is held in its turn: it never runs either. */
    const bool held_row = !r && orb_app_card_held(h.slug);
    if (!r) {
        const int efd = open(final, O_RDONLY);
        if (efd >= 0) {
            orbapp_hdr_t oh;
            const char *or_ = app_hdr_validate(efd, &oh);
            close(efd);
            if (!or_ && oh.geom_crc == h.geom_crc && oh.code_crc == h.code_crc &&
                oh.code_size == h.code_size && oh.editor_crc == h.editor_crc &&
                oh.serial == h.serial && strcmp(oh.version, h.version) == 0 &&
                strcmp(oh.slug, h.slug) == 0 && oh.caps == h.caps &&
                oh.period_ms == h.period_ms && oh.n_settings == h.n_settings &&
                oh.behaviour_kind == h.behaviour_kind) {
                /* The gate words joined the tuple on 2026-11-01: the flight
                 * tracker's container gained the location cap and lost two
                 * settings at the same release, and the upload was called
                 * unchanged and dropped, so the card kept a container that
                 * declared less than the new one asks. caps is the owner's
                 * consent (D19); a tuple blind to it keeps the wrong consent. */
                /* geom_crc + the code pair + the editor triple's checksum + serial +
                 * version + slug is the whole identity tuple. D20 made the code region
                 * the app's payload, so two files whose modules differ are two apps
                 * whatever else they share. D37 added the editor region for the
                 * mirror-image reason: a re-build changes it and the dial never
                 * installs it, so a tuple without it called an edited editor an
                 * unchanged upload, kept the old bytes, and named no escape. S6's stamp
                 * joins for the same shape of bug. A release that bumped the version
                 * and nothing else is a mislabelled build, so this word never carries a
                 * decision alone — but a tuple without it would answer such a rebuild
                 * "unchanged" while the hub's library and the card's header disagreed
                 * about which release sat in the slot. The art words on both sides are
                 * zero because
                 * app_hdr_validate just refused any file that carried art (D21). */
                /* A tuple match is only a cheap first test, never the verdict. The
                 * tuple cannot see the K1 trailer the signer appends after every CRC'd
                 * region, nor any byte the header's CRCs leave uncovered — so an
                 * unsigned container and its signed twin of one stamp compared equal
                 * and the signed bytes were dropped while the reply said "stored"
                 * (bench F3, integration-16cdceba). A file is unchanged ONLY when it
                 * is byte-identical; a same-stamp file that differs falls through to
                 * the refuse/replace decision below. */
                if (app_upload_bytes_identical(up->tmp, final)) {
                    unlink(up->tmp); orb_sd_unlock(); orb_sd_write_end(); free(up);
                    ESP_LOGI(TAG, "app upload of \"%s\" is byte-identical — kept as is", h.slug);
                    return ORB_APP_UPLOAD_KEPT;
                }
            }
            if (!overwrite && !held_row) {
                unlink(up->tmp); orb_sd_unlock(); orb_sd_write_end(); free(up);
                *why = "a different app with that name is already on the card";
                ESP_LOGW(TAG, "app upload \"%s\" collides with a different file of that name", h.slug);
                return ORB_APP_UPLOAD_E_DUP;
            }
            replace = true;    /* overwrite=1 and it verified: replace the old bytes */
        }
    }

    if (r) {
        /* Deleted, not left: a rejected upload that survives on the card shows up
         * in the list as an unloadable entry (orb_theme.c:1996). */
        unlink(up->tmp);
        orb_sd_unlock();
        orb_sd_write_end();
        static char whybuf[128];
        strlcpy(whybuf, r, sizeof whybuf);
        free(up);
        *why = whybuf;
        ESP_LOGW(TAG, "app upload rejected: %s", r);
        return ESP_ERR_INVALID_ARG;
    }

    /* f_rename fails on an existing destination, so an overwrite is an unlink plus
     * a rename, not a replace — the theme's reasoning verbatim (orb_theme.c:2008).
     * Nothing is renamed until this point has verified the whole container, so the
     * window between them never exposes a half-written app. */
    bool kept_held = false;
    if (replace && held_row) {
        char held[ORB_SD_PATH_MAX + sizeof ORB_SEAL_HELD_EXT];
        kept_held = orb_seal_keep_held(final, held, sizeof held) == 0;
        if (kept_held) ESP_LOGI(TAG, "app upload: the held \"%s\" is kept as %s", h.slug, held);
        else ESP_LOGW(TAG, "app upload: the held \"%s\" could not be kept; it is replaced", h.slug);
    }
    if (replace && !kept_held) unlink(final);
    const int rr = rename(up->tmp, final);
    const int re = errno;
    orb_sd_unlock();
    orb_sd_write_end();
    free(up);
    if (rr != 0) {
        static char whybuf2[64];
        strlcpy(whybuf2, "could not put the uploaded app in place", sizeof whybuf2);
        *why = whybuf2;
        ESP_LOGE(TAG, "app upload rename: %s", strerror(re));
        return ESP_FAIL;
    }
    ESP_LOGI(TAG, "app \"%s\" uploaded to the card as %s.orbapp%s", h.slug, h.slug,
             replace ? " (overwrote the previous one)" : "");
    return ESP_OK;
}

void orb_app_upload_cancel(orb_app_up_t **u)
{
    orb_app_up_t *const up = *u;
    if (!up) return;
    *u = NULL;
    if (up == s_up) {
        (void)orb_sd_ensure_mounted();   /* F27: free between slices; the cleanup runs either way */
        orb_sd_lock();               /* F27: the data door gave the card back per slice */
        close(up->fd);
        s_up = NULL;
        /* The partial file is always removed: a .part left here is a file with an
         * app's name and none of its bytes, the kind of thing investigated as
         * corruption months later (orb_theme.c:2039). */
        unlink(up->tmp);
        orb_sd_unlock();
        orb_sd_write_end();
    }
    free(up);
}


/* ---- D37: the editor region, read off the card and never installed ---------- *
 * open_verified_stem already does the hard half of this job for the install path:
 * it mounts, validates the name, walks to prove the container passes every header
 * rung, then re-opens it under the one card lock and re-checks. This door reuses
 * it rather than growing a second path to a card file, because a second path is a
 * second set of rules about what a valid container is — the exact shape of bug
 * D26's pre-erase verification exists to prevent.
 *
 * What it does NOT do is install anything. It reads the region's bytes, checks
 * them against the header's own crc32 as they go, and hands them to the caller.
 * No partition, no slot, no registry row: §4.2's card-resident posture, enforced
 * by this function never mentioning esp_partition_t. */
esp_err_t orb_app_editor_read(const char *stem, orb_app_editor_chunk_t chunk, void *ctx,
                              uint32_t *total, const char **why_out)
{
    const char *why = NULL;
    if (total) *total = 0;
    if (why_out) *why_out = NULL;
    if (!stem || !*stem || !chunk) {
        if (why_out) *why_out = "no app named";
        return ESP_ERR_INVALID_ARG;
    }
    /* A store in flight holds the card lock for its whole duration and this door
     * would block the httpd task behind it, so it refuses now instead. Same
     * posture as h_sd_preview's upload_busy gate, and the same `retry:later`. */
    if (orb_app_upload_busy()) {
        if (why_out) *why_out = "an upload holds the card";
        return ESP_ERR_INVALID_STATE;
    }

    orbapp_hdr_t h;
    uint32_t raw[ORBAPP_HDR_WORDS];
    const orbapp_hdr_t *hp = NULL;
    const int fd = open_verified_stem(&hp, &h, raw, stem, &why);
    if (fd < 0) {
        if (why_out) *why_out = why ? why : "no such app on the card";
        return ESP_ERR_NOT_FOUND;
    }
    /* The region's own triple, read off the header that just passed every rung.
     * A container that ships no editor is NOT damage and NOT an error worth a
     * 500: it is the ordinary state of every app written before D37, and the page
     * that asked gets a plain 404 naming it. */
    if (hp->editor_size == 0 || hp->editor_crc == 0) {
        install_close(fd);
        if (why_out) *why_out = "this app ships no editor";
        return ESP_ERR_NOT_FOUND;
    }
    /* The file must actually hold the region. open_verified_stem proved the header
     * and nothing past it, and a container copied to the card by an interrupted
     * transfer is exactly the file that reads a full header and stops early. */
    size_t pos = hp->editor_off;
    appsrc_t es = { .fd = fd, .locked = true };   /* M1f: a paid app's editor is served decrypted (Q6) */
    const char *ew = src_card_attach(&es, stem);
    if (ew) {
        install_close(fd);
        if (why_out) *why_out = ew;
        return ESP_ERR_NOT_FOUND;
    }
    uint8_t *buf = heap_caps_malloc(ORB_APP_EDITOR_CHUNK, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (!buf) {
        src_card_detach(&es);
        install_close(fd);
        if (why_out) *why_out = "no memory for an editor read";
        return ESP_ERR_NO_MEM;
    }
    if (why_out) *why_out = NULL;
    if (total) *total = hp->editor_size;
    const esp_err_t framed = chunk(NULL, hp->editor_size, ctx);
    if (framed != ESP_OK) {                     /* caller hung up before byte one */
        heap_caps_free(buf);
        src_card_detach(&es);
        install_close(fd);
        return framed;
    }

    uint32_t crc = 0;
    uint32_t done = 0;
    esp_err_t r = ESP_OK;
    while (done < hp->editor_size) {
        const size_t want = ((size_t)hp->editor_size - done) > ORB_APP_EDITOR_CHUNK
                          ? ORB_APP_EDITOR_CHUNK : (size_t)hp->editor_size - done;
        const ssize_t got = src_read(&es, pos, buf, want);
        pos += want;
        if (got != (ssize_t)want) {
            why = "the file is shorter than its editor claims — re-copy it";
            r = ESP_FAIL;
            break;
        }
        crc = esp_rom_crc32_le(crc, buf, (uint32_t)want);
        if (chunk(buf, want, ctx) != ESP_OK) {  /* peer gone; a torn read is not damage */
            r = ESP_FAIL;
            why = "the reader stopped mid-region";
            break;
        }
        done += (uint32_t)want;
    }
    /* The checksum is checked only on a COMPLETE read. Half a region streamed to
     * a browser that closed its tab has no checksum to match, and reporting a CRC
     * failure there would blame the card for the client's behavior. */
    if (r == ESP_OK && crc != hp->editor_crc) {
        why = "the editor does not match its checksum — re-copy the file onto the card";
        r = ESP_FAIL;
    }
    heap_caps_free(buf);
    src_card_detach(&es);
    install_close(fd);
    if (why_out) *why_out = why;
    return r;
}

/* G5 (gal5-design §3.3): one bounded piece of an installed build's editor region.
 *
 * This is the card door the page server reads through, and it is deliberately NOT a
 * second orb_app_editor_read: that door streams a WHOLE region and its contract holds
 * the card lock across the caller's sends, which is exactly what a page must not do
 * (gal5-design §0 item on the card, ruling 16). Here the lock covers open, the header
 * ladder, one pread of at most ORB_APP_REGION_PIECE bytes, and close — never a byte of
 * network. The caller (orb_page.c) asks for one piece per lock and sends between them.
 *
 * The path comes from orb_files_path on the validated ("orb","apps") source, the same
 * pass-two shape open_verified_stem uses without its walk: a page request may not run
 * a directory listing while it holds the httpd task, and the slug rule plus
 * orb_sd_name_ok plus the header's own stem cross-check between them say the file this
 * open found IS the app named. Re-running read_and_check_header per piece is the price
 * of that honesty — one 148 B pread and a parse, off the same lock the piece needs.
 * The editor_crc comparison is the one that turns "a file with this name" into "the
 * build that was installed", and every piece pays it. */
esp_err_t orb_app_region_pread(const char *slug, uint32_t editor_crc, uint32_t off, void *dst,
                               uint32_t n, uint32_t *region_size, const char **why)
{
    if (region_size) *region_size = 0;
    if (why) *why = NULL;
    if (!slug || !*slug || editor_crc == 0 || n > ORB_APP_REGION_PIECE || (n > 0 && !dst))
        return ESP_ERR_INVALID_ARG;

    /* The two state gates, in this order and all BEFORE the lock — the shape
     * open_verified_stem puts the mount check in because orb_sd_ensure_mounted takes
     * the same non-recursive mutex the open then needs, and an httpd task that calls
     * it inside the lock dead-locks the one worker with the dial still ticking. The
     * upload refusal rides the same rule as the editor door's: a card held by
     * somebody else answers now instead of queueing the httpd task behind the hold.
     * There is no USB gate (owner ruling 2026-11-19): this caller is the page server,
     * and the card-reader boot it might have named has no page server at all. */
    if (orb_app_upload_busy()) {
        if (why) *why = "an upload holds the card";
        return ESP_ERR_INVALID_STATE;
    }
    if (orb_sd_ensure_mounted() != ESP_OK) {
        if (why) *why = orb_sd_why();
        return ESP_ERR_INVALID_STATE;
    }

    /* A name the SD layer refuses is not an app on this card, and a card answer never
     * blames the asker: NOT_FOUND is what the page turns into its plain 404. */
    if (!orb_sd_name_ok(slug)) {
        if (why) *why = "that is not a usable app name";
        return ESP_ERR_NOT_FOUND;
    }
    const orb_file_src_t *src = orb_files_src(ORB_APP_SCAN_SLUG, ORB_APP_SCAN_ID);
    if (!src) {
        if (why) *why = "no \"apps\" file source declared";
        return ESP_ERR_NOT_FOUND;
    }

    char path[ORB_SD_PATH_MAX];
    orbapp_hdr_t h;
    esp_err_t r;
    orb_sd_lock();
    if (!orb_files_path(src, slug, path, sizeof path)) {
        orb_sd_unlock();
        if (why) *why = "that is not a usable app name";
        return ESP_ERR_NOT_FOUND;
    }
    const int fd = open(path, O_RDONLY);
    if (fd < 0) {
        orb_sd_unlock();
        if (why) *why = errno == ENOENT ? "no such app on the card" : "cannot open the app file";
        return ESP_ERR_NOT_FOUND;
    }
    appsrc_t s = { .fd = fd, .locked = true };         /* the fd carries the lock */
    const char *bad = src_card_attach(&s, slug);       /* M1f: an encrypted file reads through */
    if (!bad) bad = read_and_check_header(&s, &h, slug, NULL);
    if (bad) {
        src_card_detach(&s);
        close(fd);
        orb_sd_unlock();
        if (why) *why = bad;
        return ESP_ERR_NOT_FOUND;                  /* the header ladder refused the file */
    }
    if (region_size) *region_size = h.editor_size; /* the header read: its size is the answer */
    if (h.editor_size == 0) {
        src_card_detach(&s);
        close(fd);
        orb_sd_unlock();
        if (why) *why = "this app ships no editor";
        return ESP_ERR_NOT_FOUND;                  /* an app with no region has no page */
    }
    if (h.editor_crc != editor_crc) {
        src_card_detach(&s);
        close(fd);
        orb_sd_unlock();
        if (why) *why = "the card holds a different build of this app than the one installed";
        return ESP_ERR_INVALID_VERSION;
    }
    /* The bound is checked in 64 bits: off + n is what the pread claims, and a region
     * whose last piece starts one byte before its end is legal. */
    if ((uint64_t)off + (uint64_t)n > (uint64_t)h.editor_size) {
        src_card_detach(&s);
        close(fd);
        orb_sd_unlock();
        if (why) *why = "that read runs past the editor region";
        return ESP_ERR_INVALID_SIZE;
    }
    if (n == 0) {
        src_card_detach(&s);
        close(fd);
        orb_sd_unlock();
        return ESP_OK;                             /* a size report, and nothing else */
    }
    size_t pos = (size_t)h.editor_off + (size_t)off;
    r = (src_read(&s, pos, dst, n) == (ssize_t)n) ? ESP_OK : ESP_FAIL;
    if (r != ESP_OK && why) *why = "the file is shorter than its editor claims — re-copy it";
    src_card_detach(&s);
    close(fd);
    orb_sd_unlock();
    return r;
}
