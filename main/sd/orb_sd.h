/**
 * orb_sd.h — the microSD socket: 1-bit SPI, FATFS, mounted at /sd.
 *
 * The card is the theme IMPORT path. Theme art is baked on the bench by
 * tools/bake_clock.py and dropped onto the card (or uploaded to it by the
 * config page at /themes); the device installs one into the `assets` partition
 * — see main/art/orb_theme.h. Art is NEVER streamed from here at render time:
 * the bus is 1-bit SPI at ~1.5 MB/s, which caps a 434 KB frame at ~3.4 fps, and
 * docs/history/usb-sd-msc-plan.md §9 already settled that flash is the only place a
 * full frame bank lives. Do not add a per-frame read here.
 *
 * Hardware constraints that shape this API (verified against the Waveshare
 * schematic and orb-os/src/sdcard.cpp; see the pin block in board_config.h):
 *   - Only MOSI/SCK/MISO/CS are wired (GPIO 1/2/3/41). D1, D2 and card-detect
 *     are NOT connected, so there is no 4-bit mode and — more importantly —
 *     no way to notice a card being swapped. Presence is discovered by trying
 *     to talk to the socket, which is why mounting is lazy and retryable
 *     rather than a boot-time assert.
 *   - The LCD owns SPI2_HOST (display.c), so the card must be SDSPI on
 *     SPI3_HOST.
 *   - SPI-mode init is slow to fail: a socket with no card costs a full
 *     command-timeout ladder per attempt. Everything here is therefore
 *     either off the render path or bounded — nothing in this file may be
 *     called from the LVGL task.
 *
 * Nothing in here is fatal. A board shipped without a card must keep showing
 * the time exactly as it did before the socket existed, which is the same rule
 * main/net/orb_net.c follows for a dead radio.
 */
#pragma once

#include <stdbool.h>
#include <stdint.h>

#include "esp_err.h"

/* Forward, not included. IDF defines sdmmc_card_t from an anonymous struct
 * (sd_protocol_types.h:274), so there is no tag to name here, and including
 * sdmmc_cmd.h would put the SD driver's whole type set in front of every file
 * that only asks whether /sd is mounted. The hand-over is therefore opaque: the
 * MSC mode passes it straight to tinyusb_msc_new_storage_sdmmc() and never reads
 * through it. */
typedef void *orb_sd_raw_card_t;

#define ORB_SD_BASE        "/sd"
#define ORB_SD_THEME_DIR   ORB_SD_BASE "/themes"
#define ORB_SD_APPS_DIR    ORB_SD_BASE "/apps"   /* the .orbapp drop zone; must equal ORB_APP_DIR */
/* ORB_SD_NAME_MAX was 31 until per-app theming: a theme stem carries a slug,
 * a legible token, and a 12-hex id, and the volume admits 64
 * (CONFIG_FATFS_MAX_LFN). The host suites lift these #define lines with a
 * one-line regex, so the value line stays single-line and the prose lives
 * above it. */
#define ORB_SD_NAME_MAX    55    /* one FATFS name, sans directory */
#define ORB_SD_PATH_MAX    128   /* ORB_SD_THEME_DIR + name + spare */

/**
 * Mount the card if it is not already mounted. Idempotent, cheap when
 * mounted, and rate-limited after a failure (see ORB_SD_RETRY_S) so a page
 * polling for the theme list cannot spin the SPI bus on an empty socket.
 *
 * Returns ESP_OK when the card is mounted, or the first mount failure that is
 * still being retried. NEVER fatal: every caller must tolerate ESP_FAIL here.
 */
esp_err_t orb_sd_ensure_mounted(void);

/* Re-create the two directories the device owns — /sd/themes and /sd/apps.
 * Called at mount, and again by every door about to write inside one: the file
 * manager may delete either directory, and FATFS refuses a file whose parent is
 * absent (FR_NO_PATH), so an upload into a directory the owner just removed would
 * fail confusingly until the next remount. No-op when the card is not mounted, and
 * a warning rather than an error when the card cannot hold them — the same rule the
 * mount-time create keeps. */
void orb_sd_ensure_store_dirs(void);

/** Boot-time convenience: ensure_mounted(), logging the card identity once. */
esp_err_t orb_sd_init(void);

/** How many times a card has mounted since boot: a reader that kept the last value sees a
 *  card come, or come back (theme-cache-plan ruling 7 reconciles the pool against it). */
uint32_t orb_sd_mount_gen(void);

/** True while the FATFS volume is mounted and /sd resolves. */
bool orb_sd_mounted(void);

/**
 * Unmount + remount — the only recovery from a card being swapped while the
 * device runs, since the socket has no card-detect line. Safe to call from the
 * httpd task; refuses (ESP_ERR_INVALID_STATE) while an install is in progress.
 */
esp_err_t orb_sd_remount(void);

/* ---- the setup erase's card side (docs/specs/sdw-design.md §3, v192 §3) ---------------
 * main/sd/orb_sdw.c's boot step is the only caller of these four: it runs before the jobs
 * worker, the network and USB, so nothing else holds a file on the volume. */
#define ORB_SD_CID_LEN 16

/** Where the erase is: sectors written so far, and sectors the FAT32 geometry says the
 *  format will write. `total` is 0 when the figure cannot be computed for this card, and
 *  a caller must then show the stage line with NO bar — an estimate that is not there is
 *  not a progress figure (v192 §3's "the bar never lies"). Called from the format's own
 *  task, with the card lock held, as often as every few KB: the callee owns its throttle.
 *  The shape is the one the store stages use (orb_inflate_sink_t and kin). */
typedef void (*orb_sd_fmt_pct_t)(void *ctx, uint32_t done, uint32_t total);

/** The mounted card's packed CID; false when nothing is mounted. */
bool orb_sd_card_cid(uint8_t out[ORB_SD_CID_LEN]);
/** Attach an UNMOUNTED card raw, read its CID, and detach it again. */
esp_err_t orb_sd_raw_cid(uint8_t out[ORB_SD_CID_LEN]);
/** Reformat the mounted volume in place (esp_vfs_fat_sdcard_format_cfg: f_mkfs on the
 *  same partition, MBR untouched), then re-create the store directories. `pct` reports the
 *  format's own sector writes (v192 §3); NULL counts nothing, exactly as this call did
 *  until the erase learned to show a bar. */
esp_err_t orb_sd_format_mounted(void (*pct)(void *ctx, uint32_t done, uint32_t total), void *ctx);
/** The one formatting mount (format_if_mount_failed = true): only for a card the erase's
 *  own interrupted format left unreadable, matched by CID first. The format runs inside
 *  esp_vfs_fat_sdspi_mount, whose driver does not exist until the call is running, so this
 *  path has no sector count to report: `pct` is called once with total 0 — the honest
 *  stage-line-only frame — and the caller's own figures stop there. */
esp_err_t orb_sd_format_unreadable(void (*pct)(void *ctx, uint32_t done, uint32_t total), void *ctx);

/** Why no card is mounted, in the owner's words: no card answered, or a card answered
 *  whose format the orb cannot read (FAT32 on an MBR partition is the one it can; GPT
 *  and exFAT are not). "" while mounted. A user's fresh card that would not mount read
 *  only "no card in the socket", which sent them to reseat a card that was in
 *  (2026-11-07). */
const char *orb_sd_why(void);

/** The last mount try, rung by rung: "20000 kHz ESP_ERR_TIMEOUT, 10000 kHz ...". The
 *  status page carries it so a board that will not mount a card can say how. */
const char *orb_sd_tried(void);

/** "SDHC 3.7GB @20000kHz" style identity, or "" when unmounted. */
const char *orb_sd_card_id(void);

/** Volume size + free bytes, 0 when unmounted. Both args may be NULL. */
void orb_sd_space(uint64_t *out_total, uint64_t *out_free);

/**
 * Serialises the card. The bus has one CS line and FATFS has one volume
 * context: an upload and an install touching it at once corrupts the FAT, and
 * nothing below the driver will notice. Every path that opens a file or a
 * directory on /sd takes this for the whole operation, not per read.
 */
void orb_sd_lock(void);
void orb_sd_unlock(void);

/** ms the card lock has been held right now, or 0 when nobody holds it. */
int64_t orb_sd_lock_held_ms(void);

/** F13: the longest card-lock hold in ms since the last call (a hold still running counts
 *  at its age so far), with the holding task's name in `who` ("-" when none); resets the
 *  window. The log door's "# net:" readout — one reader. */
uint32_t orb_sd_lock_max_take(char *who, size_t whosz);

/** ms since any task last held the card lock (0 while held; huge if never).
 *  A decider that must not blink at a chunked writer's between-chunk gap
 *  reads this, not lock_held_ms. */
int64_t orb_sd_lock_idle_ms(void);

/** The card's deferrable users stand aside (radar-plan §7.11). An app fetch waits for
 *  the card to go quiet (orb_app_net.c NET_CARD_QUIET_MS), and an app's own kept bodies
 *  loading under a playing loop never let it: on Gold the radar loaded a parked frame
 *  every ~400 ms and its list fetch was refused for ten hours (2026-11-16). A fetch raises
 *  the hush while it waits and runs; the blob mover holds between pieces while it is up.
 *  Display readers (theme pages, maps) ignore it. It lapses on its own at `until_us`
 *  (esp_timer µs), so a fetch that never lowers it cannot hold the card for good. */
void orb_sd_hush_until(int64_t until_us);
void orb_sd_hush_end(void);
bool orb_sd_hushed(void);

/** Writers mark the card as being written, once a chunk: the file manager, the theme
 *  upload and the app upload. A background reader (the OS's map reads, radar-plan
 *  §2.12) asks how long since the last write and stands aside while one is under way,
 *  because a read loop beside a 3 MB upload made it 2-3x slower (R0, Bronze). */
void    orb_sd_note_write(void);
int64_t orb_sd_write_idle_ms(void);

/* ---- the card's second reader: USB file sharing (D37) ---------------------
 *
 * MTP answers the host with paths inside the mounted volume, so the card has ONE
 * owner here — the FATFS mount the dial and the config page already use — and the
 * host holds file handles through it. Nothing switches hands. What has to be
 * declared is the one thing that ownership does NOT cover: while a host holds
 * handles, the volume must not come down.
 */

/** Hold the volume against unmount for an MTP session (orb_usb_mtp). The card
 *  stays MOUNTED for the whole window — that is the mode's entire point — so this
 *  refuses orb_sd_remount() and nothing else. Held by orb_usb_mtp_start(),
 *  released by orb_usb_mtp_stop(). */
void orb_sd_share_begin(void);
void orb_sd_share_end(void);
bool orb_sd_share_held(void);

/** MSC mode's seam, the inverse of the share claim: the host gets the raw volume
 *  and /sd must NOT be mounted. Claim sets the refusal flag early (the boot ladder
 *  consults it before mounting); hand_to_usb unmounts if needed, attaches the card
 *  raw and hands back the sdmmc_card_t the MSC LUN is built on; hand_back is the
 *  failure path only — the exit gesture is a reboot. */
void orb_sd_usb_claim(void);
bool orb_sd_usb_owned(void);
esp_err_t orb_sd_hand_to_usb(orb_sd_raw_card_t *out_card);
void      orb_sd_hand_back(void);

/** A write that holds a file open across card-lock holds declares itself: begin before the
 *  open, end after the close (or the abort's unlink), on EVERY path. begin answers false —
 *  and the caller must not open — when the card is handed to USB or being handed: the
 *  caller answers as it does for orb_sd_usb_owned() today.
 *
 *  This is the lock-out the owner ruled on 2026-11-18: USB disk mode is refused while data
 *  is being written onto the card. FATFS_FS_LOCK is 0, so an unmount under an open writer
 *  loses the clusters its temp file already took — the host sees lost chains, the writer's
 *  next write answers EBADF, and its cleanup unlink does nothing. The card mutex does not
 *  cover this: these writers open under one hold and write piece by piece under later ones,
 *  and the mutex is free between the pieces. The count and the "being handed" decision are
 *  one atomic section (a portMUX, never the card mutex: writers call begin with or without
 *  it held, and a critical section cannot deadlock against a mutex it may itself be taken
 *  under). The writers that declare: the file manager's door trio below, the theme upload,
 *  the app upload, an app's kept-body park, and the gallery worker's cache writes. */
bool orb_sd_write_begin(void);
void orb_sd_write_end(void);
int  orb_sd_writes_open(void);    /* for /status and the tests */

/**
 * Is `name` safe to use as a single FATFS path segment?
 *
 * Pure, no card needed. FORMAT 2 leaves exactly one browser-supplied string
 * reaching a path — the ?id= of the install and delete endpoints, which is a
 * 12-char lowercase hex theme id — and this is the last thing that looks at it
 * before it becomes a path on /sd. The card's own directory entries are checked
 * with it too (main/sd/orb_files.c), because a file FATFS lists is not a file
 * this device necessarily wrote.
 * Accepted: 1..ORB_SD_NAME_MAX bytes of [A-Za-z0-9._-] with no leading '.'
 * (a leading dot hides the entry from the page and '.'/'..' are the escapes
 * that matter). Everything else — '/', '\', whitespace, control bytes, UTF-8,
 * an embedded ".." that is not the whole name — is refused.
 */
bool orb_sd_name_ok(const char *name);

/**
 * Build "/sd/themes/<name>" into out. Returns false (and writes nothing) if
 * the name fails orb_sd_name_ok() or does not fit. Always NUL-terminates.
 *
 * The theme layer calls this with a theme id, never with a card name: its one
 * caller is theme_file() in main/art/orb_theme.c, which runs after that file
 * matched the id against sha256() of the name read out of the container header.
 * The check stays anyway — a path builder that validates nothing is the exact
 * bug this layer exists to prevent, and the pin costs one strcmp-free loop.
 */
bool orb_sd_theme_path(char *out, size_t outsz, const char *name);

/* ---- the file manager surface (v1.1.18) --------------------------------------
 *
 * The card has always been writable through doors that understand one artifact
 * each — a theme container, an app blob. The file manager is the owner's own
 * view of the volume: browse, upload, mkdir, delete, over ANY file, mirroring
 * what the MTP share already gives a USB host. The safety model is unchanged,
 * only widened to whole paths: every mutation is validated before it resolves,
 * every listed row is deletable, and the one card lock covers
 * an operation the way orb_sd.h has always demanded.
 *
 * A "rel" path is card-root-relative, '/'-separated, with no leading or trailing
 * '/'. The empty rel is the root itself — listable, never mutable.
 */

#define ORB_SD_FM_PATH_MAX   127   /* the rel string, NUL excluded */
#define ORB_SD_FM_SEGS_MAX   8     /* nesting the manager may walk */
#define ORB_SD_FM_LIST_MAX   128   /* entries one list call returns */
#define ORB_SD_FM_RM_MAX     1000  /* entries one recursive rm may take */
#define ORB_SD_FM_WRITE_MAX  (128u * 1024u * 1024u) /* declared-size gate */
/* "The socket is mounted on nothing." esp_err.h has no no-media code, and
 * inventing one in the app range is honest: it never crosses this boundary
 * as anything but a value the door handler maps to its own sentence. */
#define ORB_SD_FM_NO_CARD    ((esp_err_t)0x4101)

typedef struct {
    char name[65];   /* FATFS_MAX_LFN is 64 here; longer MTP-made names are
                        truncated in the LISTING only, and a truncated name is a
                        name the manager cannot hand back to delete that row —
                        the row is shown with the ellipsis the page adds */
    uint32_t size;   /* bytes; 0 for directories, which FATFS does not size */
    bool dir;
} orb_sd_fm_ent_t;

/** Validate `rel` and build the absolute "/sd/..." path into out.
 *  One segment rule covers both directions: every segment must be 1..64 bytes of
 *  printable ASCII with no leading '.' and none of the characters FAT forbids,
 *  so a name the listing can show is a name the manager can delete. No directory
 *  is off-limits — the file manager reaches /sd/apps and /sd/themes like any
 *  other, because a USB host already reaches the whole volume through MTP and a
 *  refusal there would protect nothing the owner does not already hold. The two
 *  store directories are re-created by orb_sd_ensure_store_dirs() before any
 *  door writes inside one, so deleting them costs a rebuild, not the device.
 *  The root rel (empty string) is accepted, and orb_sd_fm_rm refuses it separately.
 *  The stricter orb_sd_name_ok still governs the store doors — what an app may
 *  install and what a theme may wear — which is a smaller question than what the
 *  owner may clean off their own card.
 *  Returns false and writes nothing when the path is refused. */
bool orb_sd_fm_path(char *out, size_t outsz, const char *rel);

/** List one directory. Fills ents up to max, sets *n and *truncated.
 *  ORB_SD_FM_NO_CARD unmounted; ESP_ERR_NOT_FOUND no such directory;
 *  ESP_ERR_INVALID_STATE the USB host owns the card right now. */
esp_err_t orb_sd_fm_list(const char *rel, orb_sd_fm_ent_t *ents, int max,
                        int *n, bool *truncated);

/** Create the directory (and any missing parents). Already existing as a
 *  directory is ESP_OK — mkdir is an intention, not a diff. A file standing on
 *  the way is ESP_ERR_INVALID_STATE. */
esp_err_t orb_sd_fm_mkdir(const char *rel);

/** Delete one file, or one directory tree when recursive. Directories that are
 *  not empty refuse without `recursive` (ESP_ERR_DIR_NOT_EMPTY is not an IDF
 *  code; the answer is ESP_ERR_INVALID_STATE). Caps at ORB_SD_FM_RM_MAX entries
 *  taken, refusing the whole operation, not part of it, when the tree is bigger. */
esp_err_t orb_sd_fm_rm(const char *rel, bool recursive, int *removed_out);

/** Write `rel` from a stream of chunks (the httpd task feeds bytes as they
 *  arrive). open checks the mount, the path, the free space and the overwrite
 *  word; data is a pure append under the lock open took; close(COMMIT=false)
 *  unlinks a partial file — but only if commit was never attempted, because
 *  after close(true) unlinks the target, there is nothing to cancel.
 *  A truncated upload leaves a short file the owner can see and delete; the
 *  card has no journal, and a manager that pretended otherwise would be the
 *  second thing on this device to lie about FATFS. */
esp_err_t orb_sd_fm_write_open(const char *rel, bool overwrite, size_t declared, void **h);
esp_err_t orb_sd_fm_write_data(void *h, const char *buf, size_t len);
esp_err_t orb_sd_fm_write_close(void *h, bool commit);
