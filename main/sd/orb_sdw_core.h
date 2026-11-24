/* orb_sdw_core.h — erasing the SD card during setup, the pure part (docs/specs/sdw-design.md).
 *
 * Two machines, both plain C99 with the clock handed in, so tools/host_sdw_test.py compiles
 * this file verbatim on gcc:
 *
 *  1. The CARD on the setup screen (§4.1). A request (the captive page's button or the serial
 *     SDWIPE verb) only raises it; the orb's own knob answers it. A press in the first
 *     ORB_SDW_ARM_MS is neither a yes nor a no, a turn or a hold is a no, and an unanswered
 *     card lapses after ORB_SDW_TTL_MS. The door and serial answers are decided here too, so
 *     the setup-boot-only rule and the confirm word are tested without a radio.
 *
 *  2. The BOOT PLAN (§3.1). The press stores a record; the next normal boot reads it, looks
 *     at the card, and this decides what to do: format, format a card our own interrupted
 *     erase left unreadable, or drop the request. The record goes back to flash BEFORE the
 *     format starts, so a power cut lands on a resumable STARTED, and a resume needs the
 *     same card (CID).
 */
#ifndef ORB_SDW_CORE_H
#define ORB_SDW_CORE_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define ORB_SDW_TTL_MS     120000   /* a card lives this long (K2b's ORB_AUTH_RESET_TTL_S) */
#define ORB_SDW_ARM_MS     1500     /* a press this soon after the request is ignored */
#define ORB_SDW_RETRY_MAX  2        /* resume boots a STARTED record gets before it is dropped */
#define ORB_SDW_CID_LEN    16
#define ORB_SDW_CONFIRM    "ERASE"  /* the door's body: {"confirm":"ERASE"} */

/* ---- 1. the card ---------------------------------------------------------------------- */

enum { ORB_SDW_NONE = 0, ORB_SDW_WAITING = 1, ORB_SDW_CONFIRMED = 2 };
enum { ORB_SDW_END_NONE = 0, ORB_SDW_END_DECLINED = 1, ORB_SDW_END_EXPIRED = 2, ORB_SDW_END_FAILED = 3 };

typedef struct {
    uint8_t st;          /* ORB_SDW_NONE / WAITING / CONFIRMED (final for the boot) */
    uint8_t end;         /* how the last card ended, for the page: declined / expired */
    int64_t begin_ms;    /* monotonic ms the WAITING card was raised */
} orb_sdw_card_t;

void orb_sdw_card_init(orb_sdw_card_t *c);
/* 0 raised, 1 already confirmed (nothing changes), -1 busy (a card is already up). */
int  orb_sdw_card_request(orb_sdw_card_t *c, int64_t now_ms);
/* The state after pruning a lapsed card. */
int  orb_sdw_card_state(orb_sdw_card_t *c, int64_t now_ms);
/* The knob answered: true only for the press that confirmed. A press inside the arm window
 * changes nothing; a no drops the card. Nothing pending: ignored. */
bool orb_sdw_card_answer(orb_sdw_card_t *c, bool yes, int64_t now_ms);
/* The yes could not be stored: the card ends "failed", never "confirmed", so nothing on the
 * page or in status claims an erase that will not happen. A new ask may follow. */
void orb_sdw_card_store_failed(orb_sdw_card_t *c);
/* "none" "waiting" "confirmed" "declined" "expired" "failed" — /api/v1/status's sd.wipe_card. */
const char *orb_sdw_card_word(orb_sdw_card_t *c, int64_t now_ms);

/* POST /api/v1/setup/sdwipe, decided whole: the HTTP status, with the JSON answer in *ans
 * (a constant: the glue calls this inside a spinlock, so it formats nothing).
 * Refuses outside a setup boot (409 not_setup), a body that is not JSON (415 json_only) or
 * lacks {"confirm":"ERASE"} (400 confirm), and a second card while one is up (409 busy). */
int  orb_sdw_door(orb_sdw_card_t *c, bool setup_boot, bool json_ct, const char *body, size_t n,
                  int64_t now_ms, const char **ans);
/* The serial SDWIPE verb's answer line: "SDWIPE-WAIT", "SDWIPE-ACK confirmed",
 * "SDWIPE-NAK busy" or "SDWIPE-NAK not-setup". */
const char *orb_sdw_serial(orb_sdw_card_t *c, bool setup_boot, int64_t now_ms);

/* ---- 1b. the clean slate (owner ruling R6, 2026-11-24) ----------------------------------
 *
 * `SDWIPE fresh` is the site's clean-slate install asking for the card's erase with no press.
 * It is honoured only in the setup boot that runs right after the chip was fully erased over
 * the cable: the glue reads the default `nvs` partition's page headers before anything formats
 * it, and only a full chip erase leaves every one blank (a factory reset erases `storage`, an
 * update or OTA keeps `nvs`, and no serial verb writes it). Anywhere else `fresh` is the plain
 * ask: the card goes up and the knob decides. */
#define ORB_SDW_NVS_PAGE    4096    /* the default nvs partition's page size */
#define ORB_SDW_NVS_HDR     32      /* the page header read from each page */

/* True when every byte is 0xFF: a page no boot has ever formatted. n == 0 is never blank. */
bool orb_sdw_blank(const uint8_t *b, size_t n);
/* The serial SDWIPE verb with its operand (NULL or "" = the plain ask). Returns 1 when the
 * card was confirmed with no press (fresh, in a setup boot, nothing raised): the glue must
 * store the record, and *line is the ACK to print once it is stored. Else 0 and *line is the
 * answer: the plain ask's, "SDWIPE-NAK bad" for any other operand. */
int orb_sdw_serial_op(orb_sdw_card_t *c, bool setup_boot, bool fresh_chip, const char *operand,
                      int64_t now_ms, const char **line);

/* ---- 2. the boot plan ----------------------------------------------------------------- */

enum { ORB_SDW_REC_NONE = 0, ORB_SDW_REC_REQUESTED = 1, ORB_SDW_REC_STARTED = 2 };

typedef struct {          /* the NVS blob, `storage` / namespace "sdw" / key "rec" */
    uint8_t st;           /* ORB_SDW_REC_* */
    uint8_t tries;        /* resume boots used by a STARTED record */
    uint8_t cid[ORB_SDW_CID_LEN];   /* the card a STARTED record is erasing */
} orb_sdw_rec_t;

enum { ORB_SDW_MOUNT_OK = 0, ORB_SDW_MOUNT_NOCARD = 1, ORB_SDW_MOUNT_UNREADABLE = 2 };
enum { ORB_SDW_ACT_NONE = 0, ORB_SDW_ACT_CLEAR, ORB_SDW_ACT_FORMAT, ORB_SDW_ACT_FORMAT_RAW };

/* What a confirmed press stores. */
void orb_sdw_rec_requested(orb_sdw_rec_t *r);
/* A blob of the wrong size or with an impossible state is not a request. */
bool orb_sdw_rec_ok(const void *blob, size_t len);
/* Decide this boot's action from the record, the mount result and the card's CID (NULL when
 * it could not be read). Rewrites *rec to what must be stored before acting: STARTED with
 * the CID for a format (store it, then format), NONE for a clear. *result is the word for
 * /api/v1/status sd.wipe ("" for ACT_NONE). */
int  orb_sdw_boot_plan(orb_sdw_rec_t *rec, int mount, const uint8_t *cid, const char **result);
/* After the format: the record is cleared either way; *result says how it went. */
void orb_sdw_boot_done(orb_sdw_rec_t *rec, bool ok, const char **result);

#ifdef __cplusplus
}
#endif

#endif /* ORB_SDW_CORE_H */
