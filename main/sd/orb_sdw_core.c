/* orb_sdw_core.c — erasing the SD card during setup, the pure part. See orb_sdw_core.h and
 * docs/specs/sdw-design.md §3.1 and §4. No ESP-IDF include: tools/host_sdw_test.py compiles
 * this file verbatim. */
#include "orb_sdw_core.h"

#include <string.h>

/* ---- 1. the card ---------------------------------------------------------------------- */

void orb_sdw_card_init(orb_sdw_card_t *c)
{
    memset(c, 0, sizeof *c);
}

/* A WAITING card dies when its time runs out. CONFIRMED is final for the boot: the press
 * is stored, and nothing on this boot can take it back. */
static void prune(orb_sdw_card_t *c, int64_t now)
{
    if (c->st == ORB_SDW_WAITING && now - c->begin_ms > (int64_t)ORB_SDW_TTL_MS) {
        c->st = ORB_SDW_NONE;
        c->end = ORB_SDW_END_EXPIRED;
    }
}

int orb_sdw_card_request(orb_sdw_card_t *c, int64_t now)
{
    prune(c, now);
    if (c->st == ORB_SDW_CONFIRMED) return 1;
    if (c->st == ORB_SDW_WAITING) return -1;
    c->st = ORB_SDW_WAITING;
    c->end = ORB_SDW_END_NONE;
    c->begin_ms = now;
    return 0;
}

int orb_sdw_card_state(orb_sdw_card_t *c, int64_t now)
{
    prune(c, now);
    return c->st;
}

bool orb_sdw_card_answer(orb_sdw_card_t *c, bool yes, int64_t now)
{
    prune(c, now);
    if (c->st != ORB_SDW_WAITING) return false;          /* none, or already decided */
    if (yes && now - c->begin_ms < (int64_t)ORB_SDW_ARM_MS)
        return false;                                     /* too soon: neither yes nor no */
    if (!yes) {
        c->st = ORB_SDW_NONE;
        c->end = ORB_SDW_END_DECLINED;
        return false;
    }
    c->st = ORB_SDW_CONFIRMED;
    return true;
}

void orb_sdw_card_store_failed(orb_sdw_card_t *c)
{
    c->st = ORB_SDW_NONE;
    c->end = ORB_SDW_END_FAILED;
}

const char *orb_sdw_card_word(orb_sdw_card_t *c, int64_t now)
{
    switch (orb_sdw_card_state(c, now)) {
    case ORB_SDW_WAITING:   return "waiting";
    case ORB_SDW_CONFIRMED: return "confirmed";
    default:
        return c->end == ORB_SDW_END_DECLINED ? "declined"
             : c->end == ORB_SDW_END_EXPIRED  ? "expired"
             : c->end == ORB_SDW_END_FAILED   ? "failed" : "none";
    }
}

/* {"confirm":"ERASE"} somewhere in the object: the key quoted whole, then the value. A
 * body that merely mentions the word, or names it under another key, is not the ask. */
static bool confirm_ok(const char *b, size_t n)
{
    static const char key[] = "\"confirm\"";
    static const char val[] = "\"" ORB_SDW_CONFIRM "\"";
    const size_t kl = sizeof key - 1, vl = sizeof val - 1;
    if (!b) return false;
    for (size_t i = 0; i + kl <= n; i++) {
        if (memcmp(b + i, key, kl) != 0) continue;
        size_t j = i + kl;
        while (j < n && (b[j] == ' ' || b[j] == '\t' || b[j] == '\r' || b[j] == '\n')) j++;
        if (j >= n || b[j] != ':') continue;
        j++;
        while (j < n && (b[j] == ' ' || b[j] == '\t' || b[j] == '\r' || b[j] == '\n')) j++;
        if (j + vl <= n && memcmp(b + j, val, vl) == 0) return true;
    }
    return false;
}

int orb_sdw_door(orb_sdw_card_t *c, bool setup_boot, bool json_ct, const char *body, size_t n,
                 int64_t now, const char **out)
{
    int st;
    const char *ans;
    if (!setup_boot)                 { st = 409; ans = "{\"error\":\"not_setup\",\"code\":\"sdw_not_setup\"}"; }
    else if (!json_ct)               { st = 415; ans = "{\"error\":\"json_only\",\"code\":\"sdw_json_only\"}"; }
    else if (!confirm_ok(body, n))   { st = 400; ans = "{\"error\":\"confirm\",\"code\":\"sdw_confirm\"}"; }
    else {
        const int r = orb_sdw_card_request(c, now);
        if (r < 0)       { st = 409; ans = "{\"error\":\"busy\",\"code\":\"setup_busy\"}"; }
        else if (r == 1) { st = 200; ans = "{\"state\":\"confirmed\"}"; }
        else             { st = 200; ans = "{\"state\":\"waiting\"}"; }
    }
    if (out) *out = ans;
    return st;
}

const char *orb_sdw_serial(orb_sdw_card_t *c, bool setup_boot, int64_t now)
{
    if (!setup_boot) return "SDWIPE-NAK not-setup";
    const int r = orb_sdw_card_request(c, now);
    return r < 0 ? "SDWIPE-NAK busy" : r == 1 ? "SDWIPE-ACK confirmed" : "SDWIPE-WAIT";
}

/* ---- 1b. the clean slate (R6) ---------------------------------------------------------- */

bool orb_sdw_blank(const uint8_t *b, size_t n)
{
    if (!b || n == 0) return false;
    for (size_t i = 0; i < n; i++)
        if (b[i] != 0xFF) return false;
    return true;
}

int orb_sdw_serial_op(orb_sdw_card_t *c, bool setup_boot, bool fresh_chip, const char *operand,
                      int64_t now, const char **line)
{
    if (!operand || !operand[0]) { *line = orb_sdw_serial(c, setup_boot, now); return 0; }
    if (strcmp(operand, "fresh") != 0) { *line = "SDWIPE-NAK bad"; return 0; }
    if (!setup_boot) { *line = "SDWIPE-NAK not-setup"; return 0; }
    /* Not the boot after a full erase: the cable alone is not enough (sdw ruling 6). */
    if (!fresh_chip) { *line = orb_sdw_serial(c, setup_boot, now); return 0; }
    prune(c, now);
    if (c->st == ORB_SDW_CONFIRMED) { *line = "SDWIPE-ACK confirmed"; return 0; }
    if (c->st == ORB_SDW_WAITING)   { *line = "SDWIPE-NAK busy"; return 0; }
    c->st = ORB_SDW_CONFIRMED;
    c->end = ORB_SDW_END_NONE;
    *line = "SDWIPE-ACK confirmed";
    return 1;
}

/* ---- 2. the boot plan ----------------------------------------------------------------- */

void orb_sdw_rec_requested(orb_sdw_rec_t *r)
{
    memset(r, 0, sizeof *r);
    r->st = ORB_SDW_REC_REQUESTED;
}

bool orb_sdw_rec_ok(const void *blob, size_t len)
{
    if (!blob || len != sizeof(orb_sdw_rec_t)) return false;
    const orb_sdw_rec_t *r = (const orb_sdw_rec_t *)blob;
    if (r->st == ORB_SDW_REC_REQUESTED) return r->tries == 0;
    if (r->st == ORB_SDW_REC_STARTED)   return r->tries <= ORB_SDW_RETRY_MAX;
    return false;
}

static int clear(orb_sdw_rec_t *rec, const char *why, const char **result)
{
    memset(rec, 0, sizeof *rec);
    *result = why;
    return ORB_SDW_ACT_CLEAR;
}

int orb_sdw_boot_plan(orb_sdw_rec_t *rec, int mount, const uint8_t *cid, const char **result)
{
    *result = "";
    if (rec->st == ORB_SDW_REC_REQUESTED) {
        /* The request belongs to this boot: no card now means no erase, ever — a card put
         * in later was never the one the owner looked at. */
        if (mount == ORB_SDW_MOUNT_NOCARD)     return clear(rec, "no_card", result);
        if (mount == ORB_SDW_MOUNT_UNREADABLE) return clear(rec, "unreadable", result);
        if (mount != ORB_SDW_MOUNT_OK || !cid) return clear(rec, "failed", result);
        rec->st = ORB_SDW_REC_STARTED;
        rec->tries = 0;
        memcpy(rec->cid, cid, ORB_SDW_CID_LEN);
        *result = "erased";
        return ORB_SDW_ACT_FORMAT;
    }
    if (rec->st == ORB_SDW_REC_STARTED) {
        /* A boot that came back to a STARTED record: the last erase never said it ended. */
        if (rec->tries >= ORB_SDW_RETRY_MAX)   return clear(rec, "failed", result);
        if (mount == ORB_SDW_MOUNT_NOCARD || !cid) return clear(rec, "no_card", result);
        if (memcmp(rec->cid, cid, ORB_SDW_CID_LEN) != 0)
            return clear(rec, "other_card", result);
        rec->tries++;
        *result = "erased";
        return mount == ORB_SDW_MOUNT_OK ? ORB_SDW_ACT_FORMAT : ORB_SDW_ACT_FORMAT_RAW;
    }
    if (rec->st != ORB_SDW_REC_NONE) return clear(rec, "failed", result);
    return ORB_SDW_ACT_NONE;
}

void orb_sdw_boot_done(orb_sdw_rec_t *rec, bool ok, const char **result)
{
    memset(rec, 0, sizeof *rec);
    *result = ok ? "erased" : "failed";
}
