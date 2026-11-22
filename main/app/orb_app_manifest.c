/*
 * main/app/orb_app_manifest.c — the .orbapp reader; see the header for the
 * three-way mirror rule and why refusals are the writer's own sentences.
 *
 * Structured like orb_bundle3_hdr_parse() in main/art/orb_bundle.c: cheap fixed-layout
 * refusals first, checksum before anything streamed, semantics last — a
 * header whose numbers do not add up is refused before one payload byte is
 * looked at. The one place this file is STRICTER than the writer's reader
 * (tools/orbapp.py's parse_header/check_header/unpack_settings) is marked
 * STRICTER below and pinned as such in tools/host_orbapp_reader_test.py's
 * vector table; nowhere is it looser.
 */
#include "orb_app_manifest.h"

#include <stdarg.h>
#include <stdio.h>
#include <string.h>

#include "esp_rom_crc.h"
#include "mbedtls/sha256.h"

/* Fill the caller's reason buffer printf-style and hand it back; every
 * refusal path ends in `return refuse(...)`. */
static const char *refuse(char *dst, size_t cap, const char *fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(dst, cap, fmt, ap);
    va_end(ap);
    return dst;
}

/* ^[a-z0-9_]{1,23}$ — the writer's SLUG_RE, and the same charset its
 * check_slug names in the refusal. One charset, three consumers (NVS
 * namespace, ?to= route, filename stem), so this predicate is the whole
 * identity rule and not an ad-hoc copy of it. */
static bool slug_ok(const char *s)
{
    size_t n = 0;
    for (; s[n]; n++) {
        const char c = s[n];
        if (!((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '_'))
            return false;
        if (n + 1 >= ORBAPP_SLUG_MAX)   /* over 23 chars */
            return false;
    }
    return n >= 1;
}

/* app_id = first four bytes of sha256(UTF-8 slug), big-endian — the writer's
 * app_id_of byte for byte, and the same derivation the theme path runs at
 * orb_theme.c:342. The host suite pins the hash INPUT (bytes, length, is224
 * must stay 0) exactly as tools/host_sd_test.py's hook pins theme_id's. */
static uint32_t orbapp_app_id_of(const char *slug)
{
    unsigned char d[32];
    mbedtls_sha256((const unsigned char *)slug, strlen(slug), d, /*is224=*/0);
    return ((uint32_t)d[0] << 24) | ((uint32_t)d[1] << 16) |
           ((uint32_t)d[2] << 8)  | (uint32_t)d[3];
}

/* Copy a word-packed string, requiring its NUL INSIDE the field. The writer
 * zero-pads every field and its validators cap the text one byte short, so a
 * field with no NUL is header damage, not overflow — and it is damage inside
 * the hdr_crc-covered block, which is why "damaged" is the true word for it
 * and the same sentence the checksum refusal uses. */
static const char *get_field(const uint32_t *w, unsigned base, unsigned nbytes,
                             char *dst, size_t dst_cap, const char *damaged)
{
    for (unsigned i = 0; i < nbytes; i++) {
        const char c = (char)((w[base + i / 4] >> (8 * (i % 4))) & 0xFF);
        if (!c) {
            if (i >= dst_cap) return damaged;   /* no room for the NUL at all */
            dst[i] = '\0';
            return NULL;
        }
        if (i + 1 >= dst_cap) return damaged;   /* no room left to terminate */
        dst[i] = c;
    }
    return damaged;   /* ran the whole field with no NUL */
}

/* S6: the version stamp's grammar — tools/orbapp.py's VERSION_RE in the device's own
 * words, and the same rule orb_version.sh holds an image to. v<MAJOR>.<MINOR>.<PATCH>,
 * each number 1 or 2 digits with no leading zero, then an optional -prerelease and an
 * optional +build tail. The two-digit cap is what makes the worst legal stamp land on
 * exactly the field's 31 usable characters, so the width check and this one can never
 * disagree about what fits.
 *
 * Empty is not a refusal and never reaches here: an unstamped container is the
 * ordinary case, exactly as an empty editor region is. */
static bool version_grammar_ok(const char *v)
{
    if (*v++ != 'v') return false;
    for (int part = 0; part < 3; part++) {
        if (part) { if (*v++ != '.') return false; }
        if (*v < '0' || *v > '9') return false;
        if (*v == '0') { v++; if (*v >= '0' && *v <= '9') return false; }
        else {
            v++;
            if (*v >= '0' && *v <= '9') v++;
        }
    }
    if (*v == '\0') return true;
    /* The tail, held to orbapp.VERSION_RE's shape exactly: an optional '-' tail then an
     * optional '+' tail, each a non-empty run of [0-9A-Za-z.-]. No reader is stricter
     * than the writer — three readers with three grammars is the drift this mirror
     * exists to prevent — and no reader is looser, since '+' appearing twice is a stamp
     * the writer would not emit. */
    if (*v == '-') {
        v++;
        const char *start = v;
        while (*v && (*v == '-' || *v == '.' ||
                      (*v >= '0' && *v <= '9') ||
                      (*v >= 'a' && *v <= 'z') ||
                      (*v >= 'A' && *v <= 'Z')))
            v++;
        if (v == start) return false;      /* an empty tail: "v1.2.3-" */
    }
    if (*v == '+') {
        v++;
        const char *start = v;
        while (*v && (*v == '-' || *v == '.' ||
                      (*v >= '0' && *v <= '9') ||
                      (*v >= 'a' && *v <= 'z') ||
                      (*v >= 'A' && *v <= 'Z')))
            v++;
        if (v == start) return false;
    }
    return *v == '\0';
}

/* ---- the fixed-layout refusals (the writer's parse_header) ----------------- */

const char *orbapp_parse_header(const uint32_t *w, orbapp_hdr_t *h,
                                char *reason, size_t cap)
{
    static const char DAMAGED[] =
        "container header checksum mismatch — re-copy the file onto the card";
    if (w[ORBAPP_W_MAGIC] != ORBAPP_MAGIC) {
        /* Named separately on purpose (the .clinerules:453 confusion the two
         * extensions exist to prevent): "that is a theme" is a truer reason
         * than "that is not a container" when the owner handed over an
         * .orbtheme. */
        if (w[ORBAPP_W_MAGIC] == ORBAPP_THEME_MAGIC)
            return refuse(reason, cap,
                          "not an .orbapp file (that is an .orbtheme: themes live"
                          " in /sd/themes and the OS package manager installs"
                          " them alone)");
        return refuse(reason, cap, "not an .orbapp file");
    }
    if (w[ORBAPP_W_FORMAT] != ORBAPP_FORMAT)
        return refuse(reason, cap, "app format %u; this build reads format %u",
                      w[ORBAPP_W_FORMAT], (unsigned)ORBAPP_FORMAT);
    if (w[ORBAPP_W_HDR_SIZE] != ORBAPP_HDR_BYTES)
        return refuse(reason, cap, "header claims %u B; this format is %u B",
                      w[ORBAPP_W_HDR_SIZE], (unsigned)ORBAPP_HDR_BYTES);

    /* Self-checksum before any size field downstream is trusted: it covers
     * HDR_BYTES, so a torn header that claims a 4 MB payload dies here and
     * not after the payload is streamed (orb_theme.c's rule, followed to the
     * letter). */
    uint32_t zeroed[ORBAPP_HDR_WORDS];
    memcpy(zeroed, w, sizeof(zeroed));
    zeroed[ORBAPP_W_HDR_CRC] = 0;
    if (w[ORBAPP_W_HDR_CRC] !=
        esp_rom_crc32_le(0, (const uint8_t *)zeroed, sizeof(zeroed)))
        return refuse(reason, cap, "%s", DAMAGED);

    if (w[ORBAPP_W_SIG] != 0)
        return refuse(reason, cap,
                      "sig is non-zero and this build verifies no signatures"
                      " (C3): refusing to install bytes nobody vouched for");

    h->fmt            = w[ORBAPP_W_FORMAT];
    h->abi            = w[ORBAPP_W_GEOM_ABI];
    h->hdr_size       = w[ORBAPP_W_HDR_SIZE];
    h->serial         = w[ORBAPP_W_SERIAL];
    h->baked_ms       = w[ORBAPP_W_BAKED_MS];
    h->abi_min        = w[ORBAPP_W_ABI_MIN];
    h->abi_max        = w[ORBAPP_W_ABI_MAX];
    h->sig            = w[ORBAPP_W_SIG];
    h->app_id         = w[ORBAPP_W_APP_ID];
    h->behaviour_kind = w[ORBAPP_W_BEHAVIOUR];
    h->art_req        = w[ORBAPP_W_ART_REQ];
    h->n_layer        = w[ORBAPP_W_N_LAYER];
    h->n_comp         = w[ORBAPP_W_N_COMP];
    h->n_aux          = w[ORBAPP_W_N_AUX];
    h->n_bank         = w[ORBAPP_W_N_BANK];
    h->period_ms      = w[ORBAPP_W_PERIOD_MS];
    h->caps           = w[ORBAPP_W_CAPS];
    h->n_settings     = w[ORBAPP_W_N_SETTINGS];
    h->setting_off    = w[ORBAPP_W_SET_OFF];
    h->geom_off       = w[ORBAPP_W_GEOM_OFF];
    h->geom_size      = w[ORBAPP_W_GEOM_SIZE];
    h->geom_crc       = w[ORBAPP_W_GEOM_CRC];
    h->art_off        = w[ORBAPP_W_ART_OFF];
    h->art_size       = w[ORBAPP_W_ART_SIZE];
    h->art_crc        = w[ORBAPP_W_ART_CRC];
    h->code_off       = w[ORBAPP_W_CODE_OFF];
    h->code_size      = w[ORBAPP_W_CODE_SIZE];
    h->code_crc       = w[ORBAPP_W_CODE_CRC];
    h->wasm_mem_max   = w[ORBAPP_W_WASM_MEM];
    h->editor_off     = w[ORBAPP_W_EDITOR_OFF];
    h->editor_size    = w[ORBAPP_W_EDITOR_SIZE];
    h->editor_crc     = w[ORBAPP_W_EDITOR_CRC];
    h->schema_off     = w[ORBAPP_W_SCHEMA_OFF];
    h->schema_size    = w[ORBAPP_W_SCHEMA_SIZE];
    h->schema_crc     = w[ORBAPP_W_SCHEMA_CRC];
    h->asset_off      = w[ORBAPP_W_ASSET_OFF];
    h->n_assets       = w[ORBAPP_W_N_ASSETS];
    /* The two header words P5b did not take stay reserved, and a writer that put
     * something in them means something this reader cannot honour. Checked rather
     * than ignored, which is the rule a comp record's own reserve word already
     * gets (orb_theme.c:528): an ignored word is a word nobody will ever remove. */
    if (w[ORBAPP_HDR_WORDS - 1] != 0)
        return refuse(reason, cap, "header uses a reserved word this reader does"
                      " not define: the container is newer than this build and"
                      " must be read by one that speaks it");

    /* The writer always NUL-pads inside the field, so an unterminated field
     * is the same class of damage the CRC above answers for — and unlike a
     * raw _getstr, stopping at the buffer edge is the one bug a device reader
     * may not have: these two fields are the NVS namespace and the label
     * under the carousel row. */
    const char *e = get_field(w, ORBAPP_W_SLUG, ORBAPP_SLUG_MAX,
                              h->slug, sizeof h->slug, DAMAGED);
    if (!e)
        e = get_field(w, ORBAPP_W_TITLE, ORBAPP_TITLE_MAX,
                      h->title, sizeof h->title, DAMAGED);
    if (!e)
        e = get_field(w, ORBAPP_W_VERSION, ORBAPP_VERSION_MAX,
                      h->version, sizeof h->version, DAMAGED);
    if (e)
        return refuse(reason, cap, "%s", e);
    /* S6: an unstamped container answers "" and passes, the way a zero editor_size
     * does. A stamp that is there has to parse — the hub prints this field as the
     * app's version, so a value it cannot read as one is refused and not shown. */
    if (h->version[0] && !version_grammar_ok(h->version))
        return refuse(reason, cap, "version '%s' is not a release stamp: the form is "
                      "v<MAJOR>.<MINOR>.<PATCH> with each part 1 or 2 digits and no "
                      "leading zero — re-package it", h->version);
    return NULL;
}

/* ---- the semantic refusals (the writer's check_header) --------------------- */

/* The filename's side of the identity triple — the writer's
 * filed_as_its_own_slug. Case-insensitive on the extension, exact on the
 * stem, and refusing a .orbtheme or .orbapp.part by NAME and not by magic
 * alone: the two containers share a card, a page and an owner, and "that is
 * a theme" is a truer reason than "that is not a container". */
static bool ends_ic(const char *s, size_t n, const char *suf)
{
    size_t m = strlen(suf);
    if (n < m)
        return false;
    for (size_t i = 0; i < m; i++) {
        char a = s[n - m + i];
        char b = suf[i];
        if (a >= 'A' && a <= 'Z') a += (char)('a' - 'A');
        if (a != b)
            return false;
    }
    return true;
}

static const char *check_stem(const char *name, const orbapp_hdr_t *h,
                              char *reason, size_t cap)
{
    const size_t n = strlen(name);
    const char *ext = NULL;
    if (ends_ic(name, n, ".orbtheme"))
        return refuse(reason, cap, "%s is a theme, not an app: themes live in"
                      " /sd/themes and the OS package manager alone installs"
                      " them", name);
    if (ends_ic(name, n, ".orbapp.part"))
        return refuse(reason, cap, "%s is a staging name: a .part file is"
                      " invisible to the scan by design and nothing is ever"
                      " committed under it", name);
    if (ends_ic(name, n, ".orbapp"))
        ext = ".orbapp";
    else
        return refuse(reason, cap, "%s does not end in .orbapp", name);

    char stem[ORBAPP_SLUG_MAX];
    const size_t k = n - strlen(ext);
    if (k >= sizeof stem)
        return refuse(reason, cap,
                      "app id '%s' is not lowercase a-z 0-9 _ of 1..%u chars:"
                      " it is the NVS namespace, the ?to= route and the"
                      " filename stem at once, and a character any of those"
                      " three treats specially installs an app that cannot be"
                      " found again", name, (unsigned)ORBAPP_SLUG_MAX - 1);
    memcpy(stem, name, k);
    stem[k] = '\0';
    if (!slug_ok(stem))
        return refuse(reason, cap,
                      "app id '%s' is not lowercase a-z 0-9 _ of 1..%u chars:"
                      " it is the NVS namespace, the ?to= route and the"
                      " filename stem at once, and a character any of those"
                      " three treats specially installs an app that cannot be"
                      " found again", stem, (unsigned)ORBAPP_SLUG_MAX - 1);
    if (strcmp(stem, h->slug) != 0)
        return refuse(reason, cap, "filename stem '%s' is not the header's"
                      " slug '%s': the app would install where nothing looks"
                      " for it", stem, h->slug);
    /* The writer's last leg — app_id_of(stem) against the header's app_id —
     * is unreachable here: slug already equals the stem and the caller has
     * checked app_id against slug. */
    return NULL;
}

const char *orbapp_check_header(const orbapp_hdr_t *h, uint32_t expect_app_id,
                                bool have_expect, const char *stem,
                                char *reason, size_t cap)
{
    /* The C4 ABI range, checked against THIS build's dialect. The writer's
     * reader checks the header's own abi against its own declared range —
     * sound for a file the writer just stamped — and a reader that only
     * copied that would install an app whose geometry words it reads wrong.
     * So: the declared range must cover this build's number, and the stamped
     * abi must be it. STRICTER side of the mirror, pinned as such in
     * tools/host_orbapp_reader_test.py. */
    if (h->abi != ORBAPP_GEOM_ABI ||
        !(h->abi_min <= ORBAPP_GEOM_ABI && ORBAPP_GEOM_ABI <= h->abi_max))
        return refuse(reason, cap,
                      "app needs geometry ABI %u..%u; this build speaks %u —"
                      " re-package it (C4)", h->abi_min, h->abi_max,
                      (unsigned)ORBAPP_GEOM_ABI);

    if (!h->slug[0])
        return refuse(reason, cap,
                      "app declares no slug in its header — re-package it");
    if (!slug_ok(h->slug))
        return refuse(reason, cap,
                      "app id '%s' is not lowercase a-z 0-9 _ of 1..%u chars:"
                      " it is the NVS namespace, the ?to= route and the"
                      " filename stem at once, and a character any of those"
                      " three treats specially installs an app that cannot be"
                      " found again", h->slug, (unsigned)ORBAPP_SLUG_MAX - 1);
    if (!h->title[0])
        return refuse(reason, cap,
                      "app declares no title: the install confirm and the"
                      " carousel row both read this field, and an empty one"
                      " is an unlabeled permission request");

    /* The D19 consent check, not a range check: an over-declared cap is a
     * permission the owner never read. Bits come from orb_svc.h's enum —
     * CAP_N and CAP_FREE_MASK — so the word map has one source per side and
     * the sentinel lint is the pin that the two sides still agree. */
    const uint32_t owner_mask = ((1u << CAP_N) - 1u) & ~CAP_FREE_MASK;
    if ((h->caps >> CAP_N) || (h->caps & ~owner_mask))
        return refuse(reason, cap,
                      "header caps 0x%X are not a legal declaration — owner"
                      " caps only (power, net, sd_read, themes, sound, location, ring, press, photos), and nothing"
                      " at or above CAP_N", h->caps);

    const uint32_t want = orbapp_app_id_of(h->slug);
    if (h->app_id != want)
        return refuse(reason, cap,
                      "header app_id 0x%08x is not the slug '%s' it claims"
                      " (that slug is 0x%08x)", h->app_id, h->slug, want);
    if (have_expect && h->app_id != expect_app_id)
        return refuse(reason, cap,
                      "header app_id 0x%08x is not the 0x%08x its caller"
                      " expects", h->app_id, expect_app_id);
    if (stem) {
        const char *e = check_stem(stem, h, reason, cap);
        if (e)
            return e;
    }

    if (h->n_settings > ORBAPP_SETTINGS_MAX)
        return refuse(reason, cap, "%u settings declared; the loader's table"
                      " holds %u", h->n_settings, (unsigned)ORBAPP_SETTINGS_MAX);
    /* P5b (D23): the count and the offset are checked HERE and the rows are not,
     * because the rows live in the payload region this function never sees.
     * orbapp_unpack_assets is where a row dies, and the install path calls both:
     * a count that fits a table while its rows do not fit the slot is exactly the
     * half-check that made the old art_size bound a lie. */
    if (h->n_assets > ORBAPP_ASSETS_MAX)
        return refuse(reason, cap, "%u assets declared; the loader's table holds %u",
                      h->n_assets, (unsigned)ORBAPP_ASSETS_MAX);
    if ((h->asset_off & 3) || h->asset_off > ORBAPP_GEOM_BYTES_MAX)
        return refuse(reason, cap, "asset table offset %u is not word-aligned or is"
                      " past the %u B a slot's payload region can hold",
                      h->asset_off, (unsigned)ORBAPP_GEOM_BYTES_MAX);
    /* No "empty table means offset 0" rule here, on either side of the wire: the
     * offset is derived from the settings' size, so a container with settings and
     * no declared slot points at the byte its geometry starts on and is fine. The
     * damage that rule was reaching for is a table claiming room the geometry also
     * claims, and orbapp_check_layout's own equality owns that. */
    /* D21 (§0.9): no container carries art. The payload words are a shape to
     * refuse, not a size to price — a file shipping bytes at art_off predates
     * the ruling and must be re-baked. art_req alone survives: it is D18's
     * request-as-declaration, answered by the theme and asset registries, and
     * no container byte depends on it, so the old slot cap bounds it for
     * plausibility only. The writer's check_header mirrors these two refusals
     * in the same words. */
    if (h->art_size != 0 || h->art_crc != 0)
        return refuse(reason, cap, "carries a %u B art payload: no container "
                      "ships art (D21) — re-package it", h->art_size);
    if (h->art_req > ORBAPP_ART_BYTES_MAX)
        return refuse(reason, cap, "declares an art need of %u B past the %u B "
                      "ever budgeted — a demand that size is a miscount",
                      h->art_req, (unsigned)ORBAPP_ART_BYTES_MAX);
    if (h->geom_size > ORBAPP_GEOM_BYTES_MAX || (h->geom_size % 4))
        return refuse(reason, cap, "geometry blob is %u B: past the cap, or"
                      " not a whole number of words", h->geom_size);

    /* The counts decide the blob's length, so a header whose numbers do not
     * add up is refused before one byte of payload is streamed — the sums
     * run in 64 bits because four u32s can overflow where Python's ints
     * cannot; the refusal below then reads as the same rule. */
    const uint64_t need = ((uint64_t)h->n_layer + h->n_comp + h->n_aux +
                           h->n_bank) * 4;
    if ((uint64_t)h->geom_size < need)
        return refuse(reason, cap, "geometry blob is %u B but its counts need"
                      " %llu", h->geom_size,
                      (unsigned long long)(need > 0xFFFFFFFFull
                                           ? 0xFFFFFFFFull : need));

    /* D21 inverted the pair that lived here: art_req with no payload USED to be
     * the refusal (a reservation nothing mapped starved the bank budget). With
     * no payload to map the word can only be a declaration, and a declaration
     * needs no backing store — this is now the container's expected shape, and
     * any art_size is already gone refused above. */

    /* P7 (D20/D27): the code region and its memory bound, mirrored in the same
     * words the writer refuses them in (orbapp.py's _code_size/_wasm_mem and the
     * check_header tail). These are the device's own refusals: a hand-edited card
     * is refused on the dial with the sentence the owner can act on, and the D27
     * gate reaches the install ladder before one byte is copied. A native app —
     * every app that ever shipped — carries a zero code triple and passes all of
     * these untouched. */
    if (h->code_size > ORBAPP_CODE_BYTES_MAX)
        return refuse(reason, cap, "code region is %u B, past the %u B a slot's "
                      "payload can hold: the module cannot fit the flash it would "
                      "write", h->code_size, (unsigned)ORBAPP_CODE_BYTES_MAX);
    if (h->code_size == 0 && (h->code_crc != 0 || h->wasm_mem_max != 0))
        return refuse(reason, cap, "ships no code but a %u B memory bound and "
                      "code_crc 0x%08X: the code triple with no region is a "
                      "miscount — re-package it", h->wasm_mem_max,
                      (unsigned)h->code_crc);
    if (h->code_size != 0 && h->wasm_mem_max == 0)
        return refuse(reason, cap, "ships a %u B wasm module with a zero memory "
                      "bound: D27 gates the module's linear memory at install, and "
                      "a zero ceiling is no bound at all", h->code_size);
    if (h->wasm_mem_max > ORBAPP_WASM_MEM_MAX)
        return refuse(reason, cap, "wasm_mem_max %u B is past the %u B ceiling this "
                      "build gates at (D27): the module could not be allocated on "
                      "the dial, so it must not install", h->wasm_mem_max,
                      (unsigned)ORBAPP_WASM_MEM_MAX);
    /* D37: the editor region's cap, and the ONLY reason it exists. This region
     * never installs — no slot holds it, no flash is priced for it, the firmware
     * copies nothing and executes nothing (§4.2) — so the cap is not a
     * fit-the-boundary rule like the two above. It stops one container filling
     * the card every theme, log and photo shares, which is a real harm and the
     * one the owner put a number on: 2 MiB. Note what is NOT here: no companion
     * check that a non-empty region's crc is non-zero. crc32(b"") is zero, so a
     * region whose stored CRC reads zero is consistent with bytes that hash to
     * zero, and the verify below catches any actual mismatch. */
    if (h->editor_size > ORBAPP_EDITOR_MAX)
        return refuse(reason, cap, "editor region is %u B, past the %u B this build "
                      "allows an app to ship: it stays on the card and installs "
                      "nothing, so the cap guards the card, not a slot",
                      h->editor_size, (unsigned)ORBAPP_EDITOR_MAX);

    /* D16's floor, and only the floor: the writer refuses a too-low beat at
     * pack time and its own reader re-checks it on cards; the too-high end
     * dies at the writer alone, so a crafted period above a day is the
     * scheduler's clamp to answer, not a card-reading refusal. */
    if (h->period_ms != 0 && h->period_ms < ORBAPP_BEAT_MIN_MS)
        return refuse(reason, cap, "period_ms %u is below the %u ms the OS can"
                      " commit (D16)", h->period_ms,
                      (unsigned)ORBAPP_BEAT_MIN_MS);
    /* §57: the schema names every setting, so a table with settings carries one and
     * a table without carries none; the region is bounded like every other. */
    if (h->schema_size > ORBAPP_SCHEMA_MAX)
        return refuse(reason, cap, "the settings schema is %u B, past the %u B a "
                      "container may carry", h->schema_size, (unsigned)ORBAPP_SCHEMA_MAX);
    if ((h->schema_size != 0) != (h->n_settings != 0))
        return refuse(reason, cap, "%u settings with a %u B schema: each names the "
                      "other — re-package it", h->n_settings, h->schema_size);
    if (!h->schema_size && h->schema_crc)
        return refuse(reason, cap,
                      "an empty settings schema carries a checksum — re-package it");
    return NULL;
}

/* ---- the file-layout rule and the settings table --------------------------- */

const char *orbapp_check_file_layout(const orbapp_hdr_t *h, char *reason,
                                     size_t cap)
{
    if (h->setting_off != ORBAPP_HDR_BYTES)
        return refuse(reason, cap,
                      "the settings table is not where this format puts it");
    /* P5b: the asset table sits between the settings and the geometry, so its own
     * offset is arithmetic on the settings' size and the geometry's is arithmetic
     * on both. Checked as equalities and not as ranges, because the damage is an
     * overlap and an overlap is two fields claiming one byte — the theme
     * container's FORMAT-1 scar, where a hand-placed pair of name ranges let a
     * long slug overwrite the head of the title and nothing noticed. */
    if (h->asset_off != (uint64_t)ORBAPP_HDR_BYTES +
                        (uint64_t)h->n_settings * ORBAPP_SETTINGS_WORDS * 4)
        return refuse(reason, cap,
                      "the asset table does not follow the settings table");
    if (h->schema_off != (uint64_t)h->asset_off +
                         (uint64_t)h->n_assets * ORBAPP_ASSET_WORDS * 4)
        return refuse(reason, cap,
                      "the settings schema does not follow the asset table");
    if (h->geom_off != (uint64_t)h->schema_off + (((uint64_t)h->schema_size + 3) & ~(uint64_t)3))
        return refuse(reason, cap,
                      "the geometry blob does not follow the settings schema");
    const uint64_t art = ((uint64_t)h->geom_off + h->geom_size + 4095) &
                         ~(uint64_t)4095;      /* SECTOR, orbapp.py:499 */
    if ((uint64_t)h->art_off != art)
        return refuse(reason, cap,
                      "the payload is not sector-aligned off the geometry blob");
    /* P7: the code region takes the sector-aligned slot art's payload vacated, so
     * it starts on the same derived boundary the geometry ends on. Checked as an
     * equality, not a range — a code region that could sit anywhere could sit on
     * top of the geometry and read the CRC on the overlap (orbapp.py's writer rule,
     * mirrored). A native app's code_off equals art_off and code_size is zero, and
     * this equality holds for it as it does for a module-bearing one. */
    if ((uint64_t)h->code_off != art)
        return refuse(reason, cap,
                      "the code region is not sector-aligned off the geometry blob");
    /* D37: the editor region takes the sector-aligned slot the code region's end
     * vacates, so its offset is derived from the code triple exactly as the code
     * triple is derived from the geometry — an equality and not a range, for the
     * same reason every other placement here is one. A region that could sit
     * anywhere is a region that could sit on top of the code it follows, and the
     * two CRCs would pass on the overlap while pointing at different bytes.
     * Checked for every container, empty region included: a writer that left the
     * triple at three zeros describes an editor at the boundary this file would
     * have put it at, which is the truth, and a non-zero offset with a zero size
     * is a pointer to nothing — refused rather than ignored. */
    const uint64_t ed = ((uint64_t)h->code_off + h->code_size + 4095) &
                        ~(uint64_t)4095;             /* SECTOR, orbapp.py:105 */
    /* Three zero words is "ships no editor", and it is the answer every container
     * written before D37 gives. It is checked as a triple rather than waved
     * through: an offset with no size behind it is a pointer at nothing, and a
     * checksum over zero bytes is the empty-payload case this format already
     * refuses for the geometry. So the empty region sits at zero offset — NOT at
     * the derived boundary — because a container that ships no bytes should not
     * claim a placement for them, and the ABI-2 readers this file must still
     * refuse are refused by abi_min/abi_max and not by a placement rule. */
    if (h->editor_size == 0) {
        if (h->editor_off != 0)
            return refuse(reason, cap, "an empty editor region names a placement —"
                          " re-package it");
        if (h->editor_crc != 0)
            return refuse(reason, cap, "an empty editor region carries a checksum —"
                          " re-package it");
    } else if ((uint64_t)h->editor_off != ed) {
        return refuse(reason, cap,
                      "the editor region is not sector-aligned off the code region");
    }
    return NULL;
}

const char *orbapp_unpack_settings(const uint32_t *words, size_t nwords,
                                   uint32_t n, orb_setting_desc_t out[],
                                   char *reason, size_t cap)
{
    if (n > ORBAPP_SETTINGS_MAX)
        return refuse(reason, cap, "%u settings; the loader's table holds %u",
                      n, (unsigned)ORBAPP_SETTINGS_MAX);
    const size_t need = (size_t)n * ORBAPP_SETTINGS_WORDS;
    if (nwords < need)
        return refuse(reason, cap, "settings blob is %u B, short of the %u B"
                      " its count claims", (unsigned)(nwords * 4),
                      (unsigned)(need * 4));
    static const char DAMAGED[] =
        "container header checksum mismatch — re-copy the file onto the card";
    for (uint32_t i = 0; i < n; i++) {
        const uint32_t *b = words + (size_t)i * ORBAPP_SETTINGS_WORDS;
        memset(&out[i], 0, sizeof out[i]);
        const uint32_t t = b[ORBAPP_S_TYPE];
        if (t > (uint32_t)ORB_SET_SECRET)      /* C9's four + §43's secret, frozen */
            return refuse(reason, cap, "setting %u has type word %u, outside"
                          " C9's frozen 5", i, t);
        out[i].type = (orb_set_type_t)t;
        const char *e = get_field(b, ORBAPP_S_ID, ORBAPP_ID_MAX, out[i].id,
                                  sizeof out[i].id, DAMAGED);
        if (!e)
            e = get_field(b, ORBAPP_S_STR, ORBAPP_DEFSTR_MAX, out[i].def_str,
                          sizeof out[i].def_str, DAMAGED);
        if (e)
            return refuse(reason, cap, "%s", e);
        out[i].min = (int32_t)b[ORBAPP_S_MIN]; /* the wire's u32, the struct's */
        out[i].max = (int32_t)b[ORBAPP_S_MAX]; /* int32_t — the writer's _s32 */
        out[i].def = (int32_t)b[ORBAPP_S_DEF]; /* agrees by being a bit-copy  */
    }
    return NULL;
}

int orbapp_caps_names(uint32_t caps, char *dst, size_t cap)
{
    static const char *const NAMES[CAP_N - CAP_POWER] = { "power", "net", "sd_read", "themes", "sound", "location", "ring", "press", "photos" };
    size_t len = 0;
    if (cap == 0)
        return -1;
    dst[0] = '\0';
    for (unsigned i = 0; i < CAP_N - CAP_POWER; i++) {
        if (!(caps & (1u << (CAP_POWER + i))))
            continue;
        const size_t n = strlen(NAMES[i]);
        if (len + (len ? 2 : 0) + n + 1 > cap)
            return -1;                          /* caller refuses, never truncates */
        if (len) { dst[len++] = ','; dst[len++] = ' '; }
        memcpy(dst + len, NAMES[i], n);
        len += n;
    }
    dst[len] = '\0';
    return (int)len;
}

/* ---- the asset table (D23, D31; P5b) -------------------------------------
 * One row is six words: the class/selector/namespace triple, three name words, and
 * the box. The refusals are ordered the way the install page needs them: first the
 * bytes that cannot mean anything (a class the frozen enum does not carry, a
 * namespace that is not one of the two, a reserved word that is not zero), then the
 * name, then the box, then the owner. A row that dies at the class byte and a row
 * that dies at the owner cross-check get different sentences, and that difference
 * is the difference between "re-bake this app" and "that is not your slot".
 */
const char *orbapp_unpack_assets(const uint32_t *words, size_t nwords,
                                 uint32_t n, const char *slug,
                                 orb_asset_decl_t out[],
                                 char *reason, size_t reason_cap)
{
    if (n > ORBAPP_ASSETS_MAX)
        return refuse(reason, reason_cap, "%u assets; the loader's table holds %u",
                      n, (unsigned)ORBAPP_ASSETS_MAX);
    const size_t need = (size_t)n * ORBAPP_ASSET_WORDS;
    if (nwords < need)
        return refuse(reason, reason_cap, "asset table is %u B, short of the %u B its"
                      " count claims", (unsigned)(nwords * 4),
                      (unsigned)(need * 4));

    for (uint32_t i = 0; i < n; i++) {
        const uint32_t *b = words + (size_t)i * ORBAPP_ASSET_WORDS;
        const uint32_t cls = b[ORBAPP_A_CLASS] & 0xFFu;
        const uint32_t req = (b[ORBAPP_A_CLASS] >> 8) & 0xFFu;
        const uint32_t ns  = (b[ORBAPP_A_CLASS] >> 16) & 0xFFu;

        if (!orb_asset_class_known(cls))
            return refuse(reason, reason_cap, "asset %u declares class %u, which this"
                          " build's vocabulary does not carry: the app needs an ABI"
                          " this dial does not speak", i, cls);
        if (req > 1u)
            return refuse(reason, reason_cap, "asset %u's required byte is %u: D31's"
                          " selector is one bit, and a value that is neither 0 nor 1"
                          " is a writer that guessed", i, req);
        if (ns > 1u)
            return refuse(reason, reason_cap, "asset %u's namespace byte is %u: there"
                          " are two namespaces and no third (D23)", i, ns);
        /* The row's fourth byte is reserved and zero-checked for the same reason
         * the header's reserved block is: a word that reads as nothing today is a
         * word that reads as something wrong tomorrow, and the row has no room for
         * a field this reader would not know the name of. Checked here, before the
         * row is written out, so a refused row never leaves a half-filled record
         * behind it — the same reason the name is decoded into a local and only
         * then copied. */
        if ((b[ORBAPP_A_CLASS] >> 24) != 0)
            return refuse(reason, reason_cap, "asset %u's fourth byte is not zero:"
                          " the row has no fourth field, and a writer that filled one"
                          " means something this reader cannot honour", i);

        memset(&out[i], 0, sizeof out[i]);
        out[i].cls      = (uint8_t)cls;
        out[i].required = (uint8_t)req;

        /* The name field carries no prefix, so the reference is assembled HERE and
         * nowhere else: `global/` for ns 1, the caller's slug plus '/' for ns 0. A
         * row's stored name is checked with the registry's own predicate before the
         * row is accepted, because install that approved a reference the resolver
         * would later refuse has shipped a lie on the ledger. */
        char name[ORBAPP_ASSET_NAME_MAX];
        const char *e = get_field(b, ORBAPP_A_NAME, ORBAPP_ASSET_NAME_MAX, name,
                                  sizeof name, "asset table damaged — re-copy the"
                                  " file onto the card");
        if (e)
            return refuse(reason, reason_cap, "%s", e);
        if (!name[0])
            return refuse(reason, reason_cap, "asset %u has an empty name: a slot"
                          " nobody can name cannot be resolved and cannot be refused"
                          " by name, so it can only be refused here", i);

        int written;
        if (ns)
            written = snprintf(out[i].ref, sizeof out[i].ref,
                               ORB_ASSET_NS_GLOBAL "%s", name);
        else if (slug && *slug)
            written = snprintf(out[i].ref, sizeof out[i].ref, "%s/%s", slug, name);
        else
            written = snprintf(out[i].ref, sizeof out[i].ref, "%s", name);
        if (written < 0 || (size_t)written >= sizeof out[i].ref)
            return refuse(reason, reason_cap, "asset %u's reference does not fit the"
                          " registry's field: %s", i, out[i].ref);
        if (!orb_asset_ref_ok(out[i].ref))
            return refuse(reason, reason_cap, "asset %u names \"%s\", which is not a"
                          " reference: lowercase a-z 0-9 _ up to %u chars, global/ as"
                          " the only prefix", i, out[i].ref,
                          (unsigned)ORB_ASSET_NAME_MAX - 1u);

        const uint32_t xy = b[ORBAPP_A_XY];
        const uint32_t wh = b[ORBAPP_A_WH];
        out[i].at.x = (int16_t)(xy & 0xFFFFu);
        out[i].at.y = (int16_t)((xy >> 16) & 0xFFFFu);
        out[i].at.w = (uint16_t)(wh & 0xFFFFu);
        out[i].at.h = (uint16_t)((wh >> 16) & 0xFFFFu);
        /* A box the panel cannot hold is refused and not clipped: a clipped slot
         * draws a cropped plate and the owner sees a wrong dial, where a refusal
         * names the row that is wrong. Zero is legal — the two classes the
         * compositor draws carry no box — and coordinates off the top or left edge
         * are not, because a slot at -8 is a bake that lost a sign. */
        if (out[i].at.x < 0 || out[i].at.y < 0 ||
            (int32_t)out[i].at.x + (int32_t)out[i].at.w > (int32_t)CLK_SCR_W ||
            (int32_t)out[i].at.y + (int32_t)out[i].at.h > (int32_t)CLK_SCR_H)
            return refuse(reason, reason_cap, "asset %u (\"%s\") is a %ux%u box at"
                          " %d,%d, which is not inside the %ux%u panel", i, out[i].ref,
                          out[i].at.w, out[i].at.h, out[i].at.x, out[i].at.y,
                          (unsigned)CLK_SCR_W, (unsigned)CLK_SCR_H);
    }
    return NULL;
}

/* D26's door, and the reason it is a call rather than a loop in the installer: the
 * precedence lives in one file or it is not a precedence. Which slot wins, for whom,
 * is orb_asset_resolve_all's; this function only carries the registry's answer into
 * the install page's sentence. */
orb_asset_ans_t orbapp_check_assets(const orb_asset_decl_t *decls, int n,
                                   const char *slug, char *why, size_t cap)
{
    int at = -1;
    const orb_asset_ans_t a = orb_asset_resolve_all(decls, n, slug, why, cap, &at);
    if (a == ORB_ASSET_OK || !why || !cap)
        return a;
    const int cls = (at >= 0 && at < n) ? decls[at].cls : -1;
    const char *cn = (cls >= 0 && cls < ORB_ASSET_CLASS_N)
                   ? orb_asset_class_name[cls] : "?";
    /* The class is appended because `bg` is a name two apps may both use for two
     * different things, and a row naming only the reference cannot be acted on. The
     * sentence is capped rather than cut: a page that truncates a reason has the
     * bug it would have had by not naming the reason at all. */
    char tail[48];
    snprintf(tail, sizeof tail, " (class %s)", cn);
    const size_t used = strlen(why), tl = strlen(tail);
    if (used && used + tl < cap)
        memcpy(why + used, tail, tl + 1);
    return a;
}

