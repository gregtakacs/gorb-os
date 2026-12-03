/**
 * The boot overlay's words (BF29, docs/specs/v192-fw-design.md §2): the
 * orb.boot.* sentences as a compiled-in table, and the ASCII fold that makes
 * them paintable by the 5x7 font whatever the word file carries.
 *
 * Why a table and not a run-time lookup of the word file: the boot is the one
 * moment the flash may not answer (the overlay's own §6.2 rule — no file the
 * boot could fail to read is on its path). The word file stays the ruled
 * source of the English, and tools/host_boot_words_test.py holds this table
 * and main/net/words.en.json byte for byte in both directions, so the copy in
 * here cannot drift out of the build. The idiom is the one the error strings
 * already use (tools/host_err_words_test.py's MSGS/ERR_WHY rows).
 *
 * The fold is applied on the word path, never inside orb_boot_overlay(): the
 * overlay's mirror suite (tools/host_boot_overlay_test.py) links that file as
 * its own translation unit, unedited by this step, and pins band_text's
 * direct-caller '?' rule. See the fold contract in the header.
 */
#include "orb_boot_words.h"
#include "orb_boot_overlay.h"   /* orb_boot_overlay(), the one painter */

#include <string.h>

/* One row per orb.boot.* key, in enum order: id, the key's slug under
 * "orb.boot.", and the sentence exactly as words.en.json writes it — raw
 * UTF-8 included, because the fold, not the table, owns the ASCII story. */
static const struct {
    const char *slug;
    const char *text;
} k_words[] = {
    /* clang-format off */
    [ORB_BOOT_STARTING]         = { "starting",       "starting" },
    [ORB_BOOT_MAPPING]          = { "mapping",        "mapping" },
    [ORB_BOOT_READY]            = { "ready",          "ready" },
    [ORB_BOOT_ERASING_SD_CARD]  = { "erasing-sd-card", "Erasing the SD card…" },
    [ORB_BOOT_UPDATING_USB]     = { "updating-usb",   "Updating over USB…" },
    [ORB_BOOT_STORING]          = { "storing",        "storing" },
    [ORB_BOOT_STORE_FAILED]     = { "store-failed",   "store failed" },
    [ORB_BOOT_UPLOAD_COPYING]   = { "upload.copying",  "copying" },
    [ORB_BOOT_UPLOAD_UPDATING]  = { "upload.updating", "Updating the firmware" },
    [ORB_BOOT_UPLOAD_REBOOTING] = { "upload.rebooting", "rebooting" },
    [ORB_BOOT_UPLOAD_REMOVING]  = { "upload.removing", "removing" },
    [ORB_BOOT_UPLOAD_FAILED]    = { "upload.failed",   "Update failed" },
    /* clang-format on */
};

#define ORB_BOOT_WORD_COUNT (sizeof k_words / sizeof k_words[0])

const char *orb_boot_word(orb_boot_word_id_t id)
{
    /* Designated initializers leave a hole as a {NULL, NULL} row if the enum
     * ever outruns the table; treat a hole like an out-of-range id. */
    if ((unsigned)id >= (unsigned)ORB_BOOT_WORD_COUNT) return "";
    const char *t = k_words[(unsigned)id].text;
    return t ? t : "";
}

/* The one foldable character at *p, if p names one: its codepoint and the
 * byte count of the sequence that carries it. A continuation byte reached
 * without a lead, and any lead whose continuation bytes are missing or wrong,
 * is malformed and returns 0 bytes so the caller folds that single byte — the
 * scan walks by one, never past the NUL, so malformed UTF-8 cannot read the
 * buffer's tail. */
static unsigned fold_char(const unsigned char *p, size_t left, unsigned *cp)
{
    const unsigned char c = *p;
    if (c < 0x80) {
        *cp = c;
        return 1;
    }
    unsigned want;   /* continuation bytes the lead promises */
    unsigned acc;    /* the lead's own payload bits */
    if ((c & 0xE0) == 0xC0) { want = 1; acc = c & 0x1Fu; }
    else if ((c & 0xF0) == 0xE0) { want = 2; acc = c & 0x0Fu; }
    else if ((c & 0xF8) == 0xF0) { want = 3; acc = c & 0x07u; }
    else return 0;   /* a stray continuation byte or an illegal lead */
    if (left < (size_t)want + 1) return 0;   /* truncated at the terminator */
    for (unsigned i = 1; i <= want; i++) {
        if ((p[i] & 0xC0) != 0x80) return 0;
        acc = (acc << 6) | (unsigned)(p[i] & 0x3Fu);
    }
    /* Overlong forms and surrogates are malformed too; fold them byte-wise. */
    if (want == 1 && acc < 0x80u) return 0;
    if (want == 2 && acc < 0x800u) return 0;
    if (want == 3 && (acc < 0x10000u || acc > 0x10FFFFu)) return 0;
    if (acc >= 0xD800u && acc <= 0xDFFFu) return 0;
    *cp = acc;
    return want + 1;
}

/* The replacement for a known codepoint, or NULL when the character has no
 * typographic match in the font and every byte of it becomes '?'. */
static const char *fold_known(unsigned cp)
{
    switch (cp) {
    case 0x2026: return "...";                                     /* … */
    case 0x2013: case 0x2014: return "-";                          /* en and em dash */
    case 0x2018: case 0x2019: return "'";                          /* curly apostrophes */
    case 0x201C: case 0x201D: return "\"";                         /* curly quotes */
    default: return NULL;
    }
}

size_t orb_boot_fold_ascii(char *s)
{
    if (!s) return 0;
    size_t r = 0;   /* write cursor */
    size_t i = 0;   /* read cursor  */
    const size_t n = strlen(s);
    while (i < n) {
        unsigned cp = 0;
        const unsigned char *p = (const unsigned char *)s + i;
        const unsigned len = fold_char(p, n - i, &cp);
        const char *sub = len ? fold_known(cp) : NULL;
        if (sub) {
            const size_t sl = strlen(sub);
            if (r + sl > ORB_BOOT_STAGE_MAX) break;   /* cut between characters */
            for (size_t k = 0; k < sl; k++) s[r + k] = sub[k];
            r += sl;
            i += len;
            continue;
        }
        if (len == 1 && p[0] >= 0x20 && p[0] <= 0x7E) {   /* printable ASCII */
            if (r + 1 > ORB_BOOT_STAGE_MAX) break;
            s[r++] = (char)p[0];
            i++;
            continue;
        }
        /* Unpainted (malformed or out-of-set) or a control byte: one '?' per
         * byte of the sequence, which is what band_text shows today. */
        unsigned bad = len ? len : 1;
        if (r + bad > ORB_BOOT_STAGE_MAX) bad = (unsigned)(ORB_BOOT_STAGE_MAX - r);
        for (unsigned k = 0; k < bad; k++) s[r++] = '?';
        i += len ? len : 1;
    }
    s[r] = '\0';
    return r;
}

const char *orb_boot_fold_into(const char *src, char *dst, size_t dstsz)
{
    if (!src || !dst || dstsz == 0) return src ? src : "";
    /* The fast path the header promises: pure printable ASCII within the
     * budget passes byte-identically, one strlen plus one scan and no copy. */
    const size_t n = strlen(src);
    if (n <= ORB_BOOT_STAGE_MAX) {
        int ascii = 1;
        for (size_t i = 0; i < n; i++) {
            const unsigned char c = (const unsigned char)src[i];
            if (c < 0x20 || c > 0x7E) { ascii = 0; break; }
        }
        if (ascii) return src;
    }
    /* Slow path: fold into the caller's buffer, truncated to its capacity. */
    char tmp[ORB_BOOT_STAGE_MAX + 1];
    memcpy(tmp, src, n + 1 <= sizeof tmp ? n + 1 : sizeof tmp);
    tmp[sizeof tmp - 1] = '\0';
    orb_boot_fold_ascii(tmp);
    size_t keep = strlen(tmp);
    if (keep > dstsz - 1) keep = dstsz - 1;
    memcpy(dst, tmp, keep);
    dst[keep] = '\0';
    return dst;
}

/* The word-id frame (v192 §2): fetch, fold into a local copy, delegate. The
 * fold lives on this word path, not inside orb_boot_overlay(): the overlay's
 * band_text keeps its documented '?' rule for direct callers (that is what
 * tools/host_boot_overlay_test.py mirrors, unedited), and every ruled
 * sentence arrives here already ASCII-paintable. The throttle, the NNs tail
 * and the bar rules below are orb_boot_overlay's own. An id the table does
 * not know answers "", and orb_boot_overlay refuses an empty stage line
 * rather than paint holes. It lives here, not in the overlay, for the same
 * link rule that puts the fold in the header: the overlay's host suite links
 * that file alone, and this entry point needs the table. */
void orb_boot_overlay_word(orb_boot_word_id_t id, uint32_t done, uint32_t total, uint32_t secs)
{
    const char *word = orb_boot_word(id);
    char folded[ORB_BOOT_STAGE_MAX + 1];
    orb_boot_overlay(orb_boot_fold_into(word, folded, sizeof folded), done, total, secs);
}
