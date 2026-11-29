/* orb_licence.c — paid-app licences, the pure half (M1f). See orb_licence.h. */
#include "orb_licence.h"

#include <stdio.h>
#include <string.h>

#include "mbedtls/sha256.h"
#include "orb_sig.h"

static int b64v(char c)
{
    if (c >= 'A' && c <= 'Z') return c - 'A';
    if (c >= 'a' && c <= 'z') return c - 'a' + 26;
    if (c >= '0' && c <= '9') return c - '0' + 52;
    if (c == '-') return 62;
    if (c == '_') return 63;
    return -1;
}

bool orb_lic_b64url_decode(const char *text, size_t n, uint8_t *out, size_t cap, size_t *outlen)
{
    uint32_t acc = 0;
    int bits = 0;
    size_t o = 0;
    if (text == NULL || out == NULL || outlen == NULL || n % 4 == 1) return false;
    for (size_t i = 0; i < n; i++) {
        const int v = b64v(text[i]);
        if (v < 0) return false;
        acc = (acc << 6) | (uint32_t) v;
        bits += 6;
        if (bits >= 8) {
            bits -= 8;
            if (o >= cap) return false;
            out[o++] = (uint8_t) (acc >> bits);
            acc &= (1u << bits) - 1u;
        }
    }
    if (acc != 0) return false;   /* unused bits must be zero: one text per byte string */
    *outlen = o;
    return true;
}

bool orb_lic_slug_ok(const char *s, size_t n)
{
    if (s == NULL || n < 1 || n > ORB_LIC_SLUG_MAX) return false;
    for (size_t i = 0; i < n; i++) {
        const char c = s[i];
        if (!((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '_' || c == '-')) return false;
    }
    return true;
}

static int hexv(char c)
{
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    return -1;
}

bool orb_lic_holder_hex(const char *s, size_t n, uint8_t out[ORB_LIC_HOLDER])
{
    if (s == NULL || n != 2 * ORB_LIC_HOLDER) return false;
    for (size_t i = 0; i < ORB_LIC_HOLDER; i++) {
        const int a = hexv(s[2 * i]), b = hexv(s[2 * i + 1]);
        if (a < 0 || b < 0) return false;
        out[i] = (uint8_t) (a << 4 | b);
    }
    return true;
}

orb_lic_result_t orb_lic_parse(const uint8_t *raw, size_t n, orb_licence_t *l)
{
    if (raw == NULL || l == NULL) return ORB_LIC_MALFORMED;
    memset(l, 0, sizeof *l);
    if (n < ORB_LIC_BYTES_MIN || n > ORB_LIC_BYTES_MAX) return ORB_LIC_MALFORMED;
    if (raw[0] != 1 || raw[1] != 1) return ORB_LIC_UNKNOWN;
    const size_t slen = raw[22];
    if (n != ORB_LIC_FIXED + slen) return ORB_LIC_MALFORMED;
    if (!orb_lic_slug_ok((const char *) raw + 23, slen)) return ORB_LIC_MALFORMED;
    l->issued = (uint32_t) raw[2] | (uint32_t) raw[3] << 8 | (uint32_t) raw[4] << 16 |
                (uint32_t) raw[5] << 24;
    memcpy(l->holder, raw + 6, ORB_LIC_HOLDER);
    memcpy(l->slug, raw + 23, slen);
    l->slug[slen] = '\0';
    memcpy(l->key_id, raw + 23 + slen, 32);
    return ORB_LIC_OK;
}

orb_lic_result_t orb_lic_verify(const uint8_t *raw, size_t n, orb_licence_t *l,
                                const orb_trusted_key_t *keys, size_t nkeys)
{
    /* "orbapp-licence-v1\n" slug "\n" 32 hex "\n" up to 10 digits "\n" */
    static const char pre[] = "orbapp-licence-v1\n";
    static const char hx[] = "0123456789abcdef";
    uint8_t msg[sizeof pre + ORB_LIC_SLUG_MAX + 1 + 32 + 1 + 10 + 1];
    size_t m = 0;
    orb_lic_result_t r = orb_lic_parse(raw, n, l);
    if (r != ORB_LIC_OK) return r;
    const size_t slen = strlen(l->slug);
    memcpy(msg, pre, sizeof pre - 1);
    m = sizeof pre - 1;
    memcpy(msg + m, l->slug, slen);
    m += slen;
    msg[m++] = '\n';
    for (size_t i = 0; i < ORB_LIC_HOLDER; i++) {
        msg[m++] = (uint8_t) hx[l->holder[i] >> 4];
        msg[m++] = (uint8_t) hx[l->holder[i] & 15];
    }
    msg[m++] = '\n';
    {
        char d[10];
        int k = 0;
        uint32_t v = l->issued;
        do { d[k++] = (char) ('0' + v % 10); v /= 10; } while (v);
        while (k) msg[m++] = (uint8_t) d[--k];
    }
    msg[m++] = '\n';
    switch (orb_sig_p256_check(2, l->key_id, msg, m, raw + 55 + slen, keys, nkeys)) {
        case ORB_SIG_OK:        return ORB_LIC_OK;
        case ORB_SIG_UNTRUSTED: return ORB_LIC_UNTRUSTED;
        case ORB_SIG_TAMPERED:  return ORB_LIC_TAMPERED;
        default:                return ORB_LIC_NOMEM;
    }
}

const char *orb_lic_result_name(orb_lic_result_t r)
{
    switch (r) {
        case ORB_LIC_OK:        return "ok";
        case ORB_LIC_MALFORMED: return "malformed";
        case ORB_LIC_UNKNOWN:   return "unknown";
        case ORB_LIC_UNTRUSTED: return "untrusted";
        case ORB_LIC_TAMPERED:  return "tampered";
        default:                return "nomem";
    }
}

orb_lic_rule_t orb_lic_rule(const char *slug, const orb_lic_state_t *st)
{
    if (st == NULL || !st->have_holder) return ORB_LIC_NO_LINK;
    if (!st->have_lic) return ORB_LIC_NONE;
    if (st->verdict != ORB_LIC_OK || slug == NULL || strcmp(st->lic.slug, slug) != 0) return ORB_LIC_BAD;
    if (memcmp(st->lic.holder, st->holder, ORB_LIC_HOLDER) != 0) return ORB_LIC_OTHER;
    if (st->have_mark && st->lic.issued <= st->mark) return ORB_LIC_WITHDRAWN;
    return ORB_LIC_RUN;
}

orb_lic_put_t orb_lic_put_decide(const orb_licence_t *fresh, const orb_lic_state_t *st,
                                 orb_lic_rule_t *why)
{
    orb_lic_rule_t w = ORB_LIC_RUN;
    orb_lic_put_t r = ORB_LIC_PUT_STORE;
    if (fresh == NULL || st == NULL || !st->have_holder) {
        w = ORB_LIC_NO_LINK;
        r = ORB_LIC_PUT_REFUSE;
    } else if (memcmp(fresh->holder, st->holder, ORB_LIC_HOLDER) != 0) {
        w = ORB_LIC_OTHER;
        r = ORB_LIC_PUT_REFUSE;
    } else if (st->have_mark && fresh->issued <= st->mark) {
        w = ORB_LIC_WITHDRAWN;
        r = ORB_LIC_PUT_REFUSE;
    } else if (st->have_lic && st->verdict == ORB_LIC_OK &&
               memcmp(st->lic.holder, st->holder, ORB_LIC_HOLDER) == 0 &&
               strcmp(st->lic.slug, fresh->slug) == 0 && st->lic.issued >= fresh->issued) {
        r = ORB_LIC_PUT_KEEP;
    }
    if (why) *why = w;
    return r;
}

uint32_t orb_lic_withdraw_mark(bool have_mark, uint32_t mark, bool have_lic, uint32_t issued,
                               bool *out_have)
{
    uint32_t w = 0;
    bool have = false;
    if (have_mark) { w = mark; have = true; }
    if (have_lic && (!have || issued > w)) { w = issued; have = true; }
    if (out_have) *out_have = have;
    return w;
}

void orb_lic_nvs_key(char prefix, const char *slug, char out[16])
{
    static const char hx[] = "0123456789abcdef";
    uint8_t d[32];
    mbedtls_sha256((const unsigned char *) slug, slug ? strlen(slug) : 0, d, 0);
    out[0] = prefix;
    for (int i = 0; i < 7; i++) {
        out[1 + 2 * i] = hx[d[i] >> 4];
        out[2 + 2 * i] = hx[d[i] & 15];
    }
    out[15] = '\0';
}

/* ---- the words (main/net/words.en.json's orb.lic.* rows, byte for byte; host_licence_test.py
 * pins both directions). A caller reads only this C copy. */
static const struct { const char *key; const char *text; } s_lic_words[] = {
    { "orb.lic.held-no-link", "needs this orb linked to Orb Studio" },
    { "orb.lic.held-none", "waiting for its licence from Orb Studio" },
    { "orb.lic.held-bad", "its licence did not check out" },
    { "orb.lic.held-other", "bought on another Orb Studio account" },
    { "orb.lic.held-withdrawn", "no longer owned on this orb's account" },
    { "orb.lic.no-link", "Paid apps run only on an orb linked to the Orb Studio account that bought them." },
    { "orb.lic.none", "This orb has no licence for this app yet. Send it again from Orb Studio." },
    { "orb.lic.bad", "The licence for this app did not check out. Send it again from Orb Studio." },
    { "orb.lic.other-account", "This app was bought on another Orb Studio account." },
    { "orb.lic.withdrawn", "This app is no longer owned on this orb's account." },
    { "orb.lic.card-other-orb", "This app's file on the card was made for another orb. Send it again from Orb Studio." },
    { "orb.lic.card-damaged", "This app's file on the card is damaged. Send it again from Orb Studio." },
    { "orb.lic.glass-no-link", "can't start: this orb isn't linked to the Orb Studio account that bought it." },
    { "orb.lic.glass-none", "can't start: its licence hasn't come from Orb Studio yet." },
    { "orb.lic.glass-bad", "can't start: its licence did not check out. Send it again from Orb Studio." },
    { "orb.lic.glass-other", "can't start: it was bought on another Orb Studio account." },
    { "orb.lic.glass-withdrawn", "can't start: it is no longer owned on this orb's account." },
};

const char *orb_lic_word(const char *key)
{
    if (!key) return NULL;
    for (unsigned i = 0; i < sizeof s_lic_words / sizeof s_lic_words[0]; i++)
        if (!strcmp(s_lic_words[i].key, key)) return s_lic_words[i].text;
    return NULL;
}

static const char *const RULE_STEM[] = { NULL, "no-link", "none", "bad", "other", "withdrawn" };

const char *orb_lic_rule_word(orb_lic_rule_t r, int form)
{
    if (r <= ORB_LIC_RUN || r > ORB_LIC_WITHDRAWN) return NULL;
    char key[40];
    const char *stem = RULE_STEM[r];
    if (form == ORB_LIC_FORM_SENTENCE && r == ORB_LIC_OTHER) stem = "other-account";
    snprintf(key, sizeof key, "orb.lic.%s%s",
             form == ORB_LIC_FORM_HELD ? "held-" : form == ORB_LIC_FORM_GLASS ? "glass-" : "", stem);
    return orb_lic_word(key);
}
