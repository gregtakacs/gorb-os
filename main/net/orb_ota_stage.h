/* orb_ota_stage.h — om-fw-2 (F2): the OTA staging ladder as a push API.
 *
 * The K1-2 signed-only order lives here now, moved byte-for-byte out of
 * h_ota_body (docs/specs/om-fw-design.md §4 F-D3): it is the only thing that
 * can stage firmware, and both channels push through it. The ladder itself
 * never calls httpd: the caller owns the request — reading it, answering it,
 * and the io_heavy bracket around it — and reads every answer back out of
 * here through orb_ota_stage_http_status() and orb_ota_stage_json(). That is
 * what lets the hub worker (om-fw-3) drive the identical ladder from a fetch
 * with no request at all, and why no httpd type crosses this header.
 *
 * The accept/refuse decision is not made here: it is orb_ota_policy_decide(),
 * which this ladder consults once it can read the incoming version. What this
 * file adds around that decision is the I/O the decision needs: the buffered
 * first chunk, the glass park, the flash, and the answers.
 *
 * One stage at a time (the flag moved in with the ladder). Every terminal
 * path releases that flag; only finish() commits a slot, and no path reboots.
 */
#ifndef ORB_OTA_STAGE_H
#define ORB_OTA_STAGE_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "esp_err.h"
#include "orb_ota_policy.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef struct orb_ota_stage orb_ota_stage_t;

/* Open a stage for a clen-byte image offered under policy `p`.
 *
 * ORB_OTA_SITE must say WHICH image was offered: want_version and want_sha
 * (lowercase hex, 64 chars) are both mandatory, and their absence or
 * emptiness is ESP_ERR_INVALID_ARG with no stage created — an offer that
 * cannot name itself is not an offer.
 *
 * Returns ESP_ERR_INVALID_STATE when a stage is already open (the caller
 * must still answer the request: http_status()/json() name the 409 the
 * previous ladder answered), and ESP_ERR_NO_MEM when the staging buffer
 * cannot be allocated (same answer-the-request contract, 503). Every other
 * refusal — size against the slot, no spare slot, the running slot — leaves
 * an open stage whose answer the caller sends back. ESP_OK means the ladder
 * is accepting bytes.
 */
esp_err_t orb_ota_stage_begin(orb_ota_stage_t **out, int clen, orb_ota_policy_t p,
                              const char *want_version, const char *want_sha);

/* Push body bytes at the ladder. Until the first chunk is buffered (the
 * buffer is OTA_CHUNK-sized, as today; recv may land short chunks) these
 * only fill the buffer, because erasing on an image that will be refused
 * for its version is the exact waste the K1-2 order forbids. Once the
 * version can be read the ladder decides, parks the glass, opens the slot,
 * writes what it buffered, and writes everything after — pass-through.
 * A refusal inside feed is not its return: check answered()/json(). */
esp_err_t orb_ota_stage_feed(orb_ota_stage_t *s, const void *buf, size_t n);

/* Where the caller's next httpd_req_recv should land: the ladder's buffer at
 * the point it is still filling (pre-decision), or its buffer head (bytes
 * written straight to flash). cap is what the ladder will accept at that
 * point; feed() must be given exactly what was received there. */
void orb_ota_stage_write_window(orb_ota_stage_t *s, char **buf, size_t *cap);

/* The body is complete: end the OTA handle, run the signature gate (plus,
 * for a site offer, the version and hash it named), and commit the slot.
 * The answer — success or refusal — is the caller's to send, as always. */
esp_err_t orb_ota_stage_finish(orb_ota_stage_t *s);

/* Abandon the stage: the request died, the caller gave up, or the answer is
 * already sent and this is the release. Aborts the flash handle if one is
 * live, unparks the glass if this stage parked it, and releases the busy
 * flag. It never restarts the orb and never reboots. Idempotent, and safe
 * from every state, including after finish. */
void orb_ota_stage_abort(orb_ota_stage_t *s);

/* Take back a staged-but-unbooted firmware (D53: the owner turned the knob during the
 * approved item's restart notice). When the next boot is not the running image, point
 * it back: esp_ota_set_boot_partition(running); when that call fails, erase the first
 * sector of the boot partition the stage still names, so the bootloader cannot boot it
 * and falls back to the running image — the same guard every refusal pays. Nothing
 * staged (boot == running) is ESP_OK with no flash call at all; a partition lookup
 * that returns NULL is ESP_ERR_INVALID_STATE, as is a stage open on the ladder. The
 * success path marks the restart record's stage word "unstaged". Runs flash
 * operations: callers off the jobs worker's internal stack reach it only through
 * orb_studio.c's flash hop, never directly. */
esp_err_t orb_ota_stage_unstage(void);

/* True once the ladder has its answer, however it landed: feed() may refuse
 * mid-chunk, and the caller must stop recv-ing and send. */
bool orb_ota_stage_answered(const orb_ota_stage_t *s);

/* The HTTP status line the ladder chose, e.g. "409 Conflict" — NULL while
 * no answer has been reached. */
const char *orb_ota_stage_http_status(const orb_ota_stage_t *s);

/* The exact body to send with it. A constant string: the caller sends it
 * and keeps nothing. */
const char *orb_ota_stage_json(const orb_ota_stage_t *s);

/* The pinned refusal sentence, verbatim, when the answer IS one of the five
 * site sentences (docs/signing.md §2, the copy orb-manager reads), NULL for
 * every other answer — those bodies already carry their own detail. */
const char *orb_ota_stage_why(const orb_ota_stage_t *s);

/* True while some stage holds the door — the same flag /status's ota_busy
 * row answers from, now owned here. */
bool orb_ota_stage_busy(void);

/* The bench's one line per stage (docs/bench/ota-memory.md): what the stage cost the
 * internal pool and how fast it ran, logged once when the stage is released (abort, which
 * every caller ends with). The formatter is pure, so the host suite runs it without a board. */
typedef struct {
    bool        site;         /* the Studio download (SITE policy), else the LAN door          */
    const char *res;          /* "staged", "refused", "aborted" or "unstaged" (D53)         */
    int         status;       /* the answer's HTTP status, 0 when none was chosen             */
    uint32_t    bytes;        /* body bytes that reached the slot                             */
    uint32_t    ms;           /* begin to release                                             */
    uint32_t    body_ms;      /* first body byte to last (the bytes/s figure's clock)         */
    uint32_t    erase_ms;     /* esp_ota_begin: the slot's erase                              */
    uint32_t    write_ms;     /* every esp_ota_write, summed                                  */
    uint32_t    write_max_ms; /* the longest single st_write (one caller chunk)               */
    uint32_t    int_start;    /* internal free at begin                                       */
    int32_t     int_low;      /* the heap's own low over the stage (its monitor), -1 = none   */
    uint32_t    int_low_seen; /* the lowest internal free this stage sampled itself           */
    uint32_t    largest_min;  /* the smallest largest-free internal block it sampled          */
    uint32_t    ring;         /* display tile-ring bytes lent for the park, 0 = none          */
    uint32_t    frames;       /* dial frames flushed during the stage (display_frames)        */
    uint32_t    card;         /* "updating" card frames painted (orb_boot_overlay_frames)     */
} orb_ota_stage_stats_t;

/* "OTA1 src=site res=staged status=200 bytes=… bps=… …": one line, no newline. Bytes
 * written, cut to cap; -1 for a NULL argument. */
int orb_ota_stage_line(char *out, size_t cap, const orb_ota_stage_stats_t *st);

#ifdef __cplusplus
}
#endif
#endif /* ORB_OTA_STAGE_H */
