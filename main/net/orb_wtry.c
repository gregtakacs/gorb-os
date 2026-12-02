/* The Wi-Fi try's decisions — contract in orb_wtry.h, design in docs/specs/wm-design.md §1.2 and
 * §1.3. Pure C: tools/host_wifi_try_test.py compiles this file as is, and orb_net.c is the only
 * caller on the device. The clock is always the caller's (esp_timer's milliseconds), never the
 * wall: a try that outlived an NTP step would otherwise go back early or never go back at all. */
#include "orb_wtry.h"

#include <stdio.h>
#include <string.h>

#define WTRY_JSON_MAX 192      /* §1.1's widest shape: back, two full SSIDs at their 2x escape */

static bool printable(unsigned char c)
{
    return c >= 0x20 && c != 0x7f;
}

static bool hex_char(char c)
{
    return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F');
}

/* §1.3's rule, which the orb's own page repeats locally (§4.1) so a phone can say it before a
 * request goes out. The SSID half is NET_SSID_MAX and the driver's own 32-byte field; a control
 * byte is refused because an SSID with one in it cannot be shown to a person, which is the whole
 * point of trying a network by name. The password half is the WPA rule: 8..63 printable bytes, or
 * exactly 64 hex digits (a raw 256-bit key). Anything else is refused rather than tried as an
 * open network — an overlong passphrase used to be read as none, and the join then failed against
 * an AP that was never open (§10's ruling 8). */
const char *orb_wtry_creds_why(const char *ssid, const char *pass)
{
    size_t n = ssid ? strlen(ssid) : 0;
    if (n == 0 || n > 32) return "ssid_required";
    for (size_t i = 0; i < n; i++)
        if (!printable((unsigned char)ssid[i])) return "ssid_required";

    n = pass ? strlen(pass) : 0;
    if (n == 0) return NULL;                      /* an open network is a pair */
    if (n == 64) {
        bool all = true;
        for (size_t i = 0; i < 64; i++)
            if (!hex_char(pass[i])) { all = false; break; }
        if (all) return NULL;
    }
    if (n >= 8 && n <= 63) {
        bool all = true;
        for (size_t i = 0; i < n; i++)
            if (!printable((unsigned char)pass[i])) { all = false; break; }
        if (all) return NULL;
    }
    return "pass_rejected";
}

bool orb_wtry_busy(const orb_wtry_t *t)
{
    return t->st == ORB_WTRY_TRYING || t->st == ORB_WTRY_RETURNING;
}

void orb_wtry_init(orb_wtry_t *t)
{
    memset(t, 0, sizeof *t);
}

/* Cut to 32 bytes and NUL-end: the door has already refused anything longer, and the caller whose
 * buffer is exactly that size cannot tell the difference either way. */
static void copy32(char *dst, const char *src)
{
    if (!src) { dst[0] = '\0'; return; }
    size_t n = strlen(src);
    if (n > 32) n = 32;
    memcpy(dst, src, n);
    dst[n] = '\0';
}

int orb_wtry_start(orb_wtry_t *t, const char *ssid, const char *from, int64_t now)
{
    if (orb_wtry_busy(t)) return -1;      /* §1.1: 409 wifi_trying, the first try untouched */
    t->st = ORB_WTRY_TRYING;
    t->refusals = 0;
    t->old_owed = false;
    t->old_applied = false;
    t->moved = false;
    t->ip[0] = '\0';
    t->why[0] = '\0';
    t->t0 = now;
    copy32(t->ssid, ssid);
    copy32(t->from, from);
    t->gen++;
    return ORB_WTRY_DO_APPLY_NEW;
}

/* The reason word is the driver's own (§1.1): reason_name()'s longest is "handshake-timeout" and
 * an unnamed code prints as `code-<n>`, all of it well under the 23 bytes the field holds. Cut,
 * not refused: the state change is the answer and the word is its footnote. */
static void copy_why(char *dst, size_t cap, const char *src)
{
    if (!src) { dst[0] = '\0'; return; }
    size_t n = strlen(src);
    if (n > cap - 1) n = cap - 1;
    memcpy(dst, src, n);
    dst[n] = '\0';
}

int orb_wtry_refused(orb_wtry_t *t, const char *why, bool self_inflicted, int64_t now)
{
    (void)now;                        /* the refusal's own moment never decides anything */
    if (t->st != ORB_WTRY_TRYING) return ORB_WTRY_DO_NOTHING;
    if (self_inflicted) return ORB_WTRY_DO_NOTHING;   /* our own disconnect, not the network's no */
    t->gen++;                                         /* a counted refusal is a line either way */
    if (++t->refusals < (uint8_t)ORB_WTRY_REFUSALS) return ORB_WTRY_DO_NOTHING;
    t->st = ORB_WTRY_RETURNING;
    copy_why(t->why, sizeof t->why, why);
    t->old_owed = true;
    return ORB_WTRY_DO_APPLY_OLD;
}

int orb_wtry_tick(orb_wtry_t *t, int64_t now)
{
    /* `>=`, not `>`: the glue arms this for exactly the limit, and a check that wanted one more
     * millisecond would leave a try that is already over standing until the next event. */
    if (t->st != ORB_WTRY_TRYING || now - t->t0 < (int64_t)ORB_WTRY_LIMIT_MS)
        return ORB_WTRY_DO_NOTHING;
    t->st = ORB_WTRY_RETURNING;
    t->gen++;
    copy_why(t->why, sizeof t->why, "no-answer");
    t->old_owed = true;
    return ORB_WTRY_DO_APPLY_OLD;
}

bool orb_wtry_old_due(orb_wtry_t *t)
{
    /* The duty is spent here and nowhere else, so a second tick, a duplicate post and a lease
     * that lands mid-apply all find nothing owed. Asked only on the radio task. */
    if (t->st != ORB_WTRY_RETURNING || !t->old_owed) return false;
    t->old_owed = false;
    t->old_applied = true;
    return true;
}

int orb_wtry_lease(orb_wtry_t *t, const char *ip, int64_t now)
{
    (void)now;
    const bool keep = (t->st == ORB_WTRY_TRYING) ||
                      (t->st == ORB_WTRY_RETURNING && !t->old_applied);
    if (keep) {
        /* The network answered: this is the pair to boot with. What else a lease means on a
         * running orb is today's answer, and nothing else in this file writes it. */
        t->st = ORB_WTRY_JOINED;
        t->gen++;
        snprintf(t->ip, sizeof t->ip, "%s", ip ? ip : "");
        t->moved = true;
        t->why[0] = '\0';
        return ORB_WTRY_DO_COMMIT;
    }
    if (t->st == ORB_WTRY_RETURNING) {
        /* The old pair is back in the driver and the orb has an address: that is the old
         * network's, and the try is over with the answer the caller came back for. */
        t->st = ORB_WTRY_BACK;
        t->gen++;
        snprintf(t->ip, sizeof t->ip, "%s", ip ? ip : "");
        return ORB_WTRY_DO_NOTHING;
    }
    return ORB_WTRY_DO_NOTHING;        /* an ordinary reconnect: today's rules apply */
}

/* A finished try (joined, back) and an idle orb owe nothing on the next disconnect: only the
 * transitions above bump `gen`, so the line a beacon timeout used to repeat is simply not due. */
bool orb_wtry_log_owed(const orb_wtry_t *t)
{
    return t->gen != t->logged;
}

bool orb_wtry_log_take(orb_wtry_t *t)
{
    if (t->gen == t->logged) return false;
    t->logged = t->gen;
    return true;
}

bool orb_wtry_moved_take(orb_wtry_t *t, char ip[16])
{
    if (!t->moved || t->st != ORB_WTRY_JOINED) {
        if (ip) ip[0] = '\0';
        return false;
    }
    t->moved = false;
    if (ip) snprintf(ip, 16, "%s", t->ip);
    return true;
}

/* §1.1, byte for byte: `"` and `\` escaped, every byte below 0x20 and 0x7f dropped. A caller whose
 * buffer cannot hold the result gets (size_t)-1 and an empty string, never a half-SSID: a JSON
 * string cut in the middle of an escape is a body that does not parse. */
size_t orb_wtry_esc(char *dst, size_t cap, const char *src)
{
    size_t i = 0;                                    /* bytes written, the NUL excluded */
    for (const char *p = src ? src : ""; *p; p++) {
        const unsigned char c = (unsigned char)*p;
        const size_t need = (c == '"' || c == '\\') ? 2u : 1u;
        if (c < 0x20 || c == 0x7f) continue;
        if (i + need + 1 > cap) {
            if (cap) dst[0] = '\0';
            return (size_t)-1;
        }
        if (need == 2) dst[i++] = '\\';
        dst[i++] = (char)c;
    }
    if (i + 1 > cap) {
        if (cap) dst[0] = '\0';
        return (size_t)-1;
    }
    dst[i] = '\0';
    return i;
}

/* Left of the try's 30 s, in whole seconds, rounded UP: a page counting down from 30 must not say
 * 29 while the orb still holds a full 29.5, and must never say a number the limit does not
 * support. The clamp is for a caller that asks late, with a tick still on the queue. */
static long left_s(const orb_wtry_t *t, int64_t now)
{
    const int64_t left = (int64_t)ORB_WTRY_LIMIT_MS - (now - t->t0);
    if (left <= 0) return 0;
    long s = (long)((left + 999) / 1000);
    if (s > 30) s = 30;
    return s;
}

/* The cap is checked against the whole body at the end rather than piece by piece: §1.1's five
 * shapes are answers, and half of one is a lie about the state. */
int orb_wtry_json(const orb_wtry_t *t, int64_t now, char *out, size_t cap)
{
    if (!out || !cap) return -1;
    char ss[72], ff[72];                              /* 32 bytes, each doubled by the escaper */
    if (orb_wtry_esc(ss, sizeof ss, t->ssid) == (size_t)-1) { ss[0] = '?'; ss[1] = '\0'; }
    if (orb_wtry_esc(ff, sizeof ff, t->from) == (size_t)-1) { ff[0] = '?'; ff[1] = '\0'; }

    char tmp[WTRY_JSON_MAX];
    int n;
    switch (t->st) {
    case ORB_WTRY_TRYING:
        n = snprintf(tmp, sizeof tmp,
                     "{\"state\":\"trying\",\"ssid\":\"%s\",\"from\":\"%s\",\"left_s\":%ld}",
                     ss, ff, left_s(t, now));
        break;
    case ORB_WTRY_JOINED:
        n = snprintf(tmp, sizeof tmp, "{\"state\":\"joined\",\"ssid\":\"%s\",\"ip\":\"%s\"}",
                     ss, t->ip);
        break;
    case ORB_WTRY_RETURNING:
        n = snprintf(tmp, sizeof tmp,
                     "{\"state\":\"returning\",\"ssid\":\"%s\",\"from\":\"%s\",\"why\":\"%s\"}",
                     ss, ff, t->why);
        break;
    case ORB_WTRY_BACK:
        n = snprintf(tmp, sizeof tmp,
                     "{\"state\":\"back\",\"ssid\":\"%s\",\"from\":\"%s\",\"ip\":\"%s\","
                     "\"why\":\"%s\"}", ss, ff, t->ip, t->why);
        break;
    default:
        n = snprintf(tmp, sizeof tmp, "{\"state\":\"idle\"}");
        break;
    }
    if (n < 0 || (size_t)n >= sizeof tmp || (size_t)n + 1 > cap) {
        out[0] = '\0';
        return -1;
    }
    memcpy(out, tmp, (size_t)n + 1);
    return n;
}

/* ---- wm-3 §3.3: the glass's words, compiled in ------------------------------
 *
 * The three sentences the moved card and the paired note are made of, as the C copy of
 * the orb.glass.* rows of main/net/words.en.json. The reason is orb_boot_words.c's, one
 * card later: the code that paints a card cannot also depend on reading a file to say
 * what the card means, and a card that reads "orb.glass.moved-title" is worse than one
 * that reads nothing. The host suite holds the two copies level in both directions —
 * every JSON row is in this table with the same bytes, and every row here is a JSON
 * entry (tools/host_wifi_try_test.py) — so the file stays the thing an owner edits and
 * this table stays what the glass shows.
 *
 * Every byte here is printable ASCII: the moved card's title and hint are painted with
 * the dial's folded text path, whose face has no em dash and no one-glyph ellipsis, and
 * a name that arrived with anything else in it was cleaned where it was stored. */
typedef struct { const char *key, *text; } glass_word_t;
static const glass_word_t GLASS_WORDS[] = {
    { "orb.glass.moved-title", "MOVED" },
    { "orb.glass.moved-hint",  "scan to open and pair; press to close" },
    { "orb.glass.paired-note", "Paired: {name}" },
};
#define GLASS_WORDS_N ((int)(sizeof GLASS_WORDS / sizeof GLASS_WORDS[0]))

const char *orb_wtry_word(const char *key)
{
    if (!key) return NULL;
    for (int i = 0; i < GLASS_WORDS_N; i++)
        if (!strcmp(GLASS_WORDS[i].key, key)) return GLASS_WORDS[i].text;
    return NULL;                              /* no such row: the caller decides what is empty */
}

/* Copy the sentence, with {name} spelled out, into out: at most cap-1 bytes, always
 * terminated, and cut mid-word if that is what fits — a note card that says "Paired: Kit"
 * still names somebody, which is more than a refusal says. A key the table lacks leaves
 * the caller's buffer empty rather than half a template. */
void orb_wtry_word_fill(char *out, size_t cap, const char *key, const char *name)
{
    if (!out || !cap) return;
    out[0] = '\0';
    const char *t = orb_wtry_word(key);
    if (!t) return;
    if (!name) name = "";
    size_t n = 0;
    while (*t && n + 1 < cap) {
        if (!strncmp(t, "{name}", 6)) {
            t += 6;
            for (const char *p = name; *p && n + 1 < cap; p++) out[n++] = *p;
        } else {
            out[n++] = *t++;
        }
    }
    out[n] = '\0';
}
