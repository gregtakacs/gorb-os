#pragma once
/**
 * The boot overlay's words (BF29, docs/specs/v192-fw-design.md §2) — every
 * stage sentence the glass shows during a boot, an erase or a store, by id,
 * plus the ASCII fold that makes whatever the word file carries paintable by
 * the compiled-in 5x7 font.
 *
 * The English is ruled content of main/net/words.en.json (the `orb.boot.*`
 * keys; rulings 1-2 of the design), and this module carries the same text as
 * a table indexed by the ids below: no run-time lookup and no file the boot
 * could fail to read, the overlay's own §6.2 rule. tools/host_boot_words_test.py
 * holds table and word file byte for byte in both directions — the idiom of
 * tools/host_err_words_test.py's MSGS/ERR_WHY drift check.
 */
#include <stddef.h>
#include <stdint.h>
#include <string.h>

#ifdef __cplusplus
extern "C" {
#endif

/* One id per orb.boot.* key. The upload family (the stages orb_theme.c parks
 * the glass on) shares the slug family orb.boot.upload.<stage>; the last two
 * names bracket that range for callers and tests that walk it. UPLOAD_FAILED
 * (F5) is the one line a firmware update that did not stage leaves on the glass. */
typedef enum {
    ORB_BOOT_STARTING,
    ORB_BOOT_MAPPING,
    ORB_BOOT_READY,
    ORB_BOOT_ERASING_SD_CARD,
    ORB_BOOT_UPDATING_USB,
    ORB_BOOT_STORING,
    ORB_BOOT_STORE_FAILED,
    ORB_BOOT_UPLOAD_COPYING,
    ORB_BOOT_UPLOAD_UPDATING,
    ORB_BOOT_UPLOAD_REBOOTING,
    ORB_BOOT_UPLOAD_REMOVING,
    ORB_BOOT_UPLOAD_FAILED,
    ORB_BOOT_UPLOAD_STAGE_FIRST = ORB_BOOT_UPLOAD_COPYING,
    ORB_BOOT_UPLOAD_STAGE_LAST = ORB_BOOT_UPLOAD_FAILED
} orb_boot_word_id_t;

/* The stage line's budget: the overlay's s_last_stage is 48 bytes, so a stage
 * is at most 47 bytes plus its terminator, and a fold never writes more. The
 * band's right-edge clip (§32.3) still clips a word wider than the glass —
 * the head always reads. */
#define ORB_BOOT_STAGE_MAX 47

/* The sentence an id names, exactly as words.en.json says it — UTF-8 in, to
 * be painted through the fold (orb_boot_overlay_word() does that for you).
 * Never NULL: an id outside the enum answers "" and the
 * overlay refuses to paint an empty stage rather than paint holes. */
const char *orb_boot_word(orb_boot_word_id_t id);

/* The ASCII fold, in place: the word file's typographic set becomes the
 * nearest glyph the font covers — U+2026 … to "...", U+2013/U+2014 dashes to
 * '-', U+2018/U+2019 apostrophes to ''', U+201C/U+201D quotes to '"'. Every
 * other byte outside 0x20..0x7E (including malformed UTF-8, which is never
 * read past the terminator) becomes one '?' per byte of its sequence, exactly
 * the rule band_text already applies. The result never exceeds
 * ORB_BOOT_STAGE_MAX bytes: a fold that would not fit whole is not written,
 * so an overflow is cut between characters, never inside one, and the head
 * always reads. `s` must be writable and hold its own string; the fold only
 * ever writes at or behind the byte it is reading, so it is safe in place.
 * Returns the folded length.
 *
 * The fold runs on the word path — orb_boot_overlay_word() folds its fetched
 * word, orb_theme_upload_park() folds before it copies its stage — and not
 * inside orb_boot_overlay(): the overlay's mirror suite, which this step may
 * not edit, links that file as its own translation unit and pins band_text's
 * direct-caller '?' rule, and folding before the call keeps both contracts
 * true — every ruled sentence arrives paintable, and bytes handed to the
 * overlay directly still land as '?' exactly as documented. */
size_t orb_boot_fold_ascii(char *s);

/* The same fold with a destination, for a caller's local copy: folds src
 * into dst (capacity dstsz, its NUL included; output still capped at
 * ORB_BOOT_STAGE_MAX bytes) and returns dst — except when src is already
 * pure printable ASCII within the budget, which is returned unchanged and
 * uncopied: that is the fast path, one scan and no second copy. dst is
 * NUL-terminated whenever dstsz > 0. */
const char *orb_boot_fold_into(const char *src, char *dst, size_t dstsz);

/* Paint the overlay frame for a word id — fetch, fold, delegate (v192 §2).
 * Implemented by orb_boot_words.c, which owns the table: the word is folded
 * into a local copy before orb_boot_overlay() is called, so the glass never
 * paints holes for a ruled sentence, and the throttle, the NNs tail and the
 * bar rules are exactly the ones orb_boot_overlay documents. */
void orb_boot_overlay_word(orb_boot_word_id_t id, uint32_t done, uint32_t total, uint32_t secs);

#ifdef __cplusplus
}
#endif
