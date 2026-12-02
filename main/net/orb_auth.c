/* orb_auth — the orb's pairing, signature and permission core (K2, ruling 55).
 *
 * Pure C, no ESP-IDF: the same bytes the firmware links and tools/host_auth_test.py drives,
 * which is the whole point of the slice — design §11's hostile cases are run against the code
 * that ships, not against a port of it. The contract is orb_auth.h; the decisions are
 * docs/specs/k2-design.md §2–§9. */
#include "orb_auth.h"

#include <string.h>

#include "orb_json.h"

/* The blob's own layout, and the record inside it: kind, type, scopes, name length, name,
 * id, secret, and the three epochs, big-endian. Fixed size, so a count and an offset are a
 * whole parser. */
#define BLOB_V1     1
#define REC_BYTES   88
#define REC_KIND     0
#define REC_TYPE     1
#define REC_SCOPES   2
#define REC_NLEN     3
#define REC_NAME     4              /* 32 bytes, NUL-padded */
#define REC_ID      36              /* 8 */
#define REC_SECRET  44              /* 32 */
#define REC_CREATED 76              /* 4 */
#define REC_LASTUSE 80              /* 4 */
#define REC_SAVED   84              /* 4 */

/* ---- §8's refusals, verbatim: code, status, sentence ------------------------------- */

typedef struct {
    const char *code;
    uint16_t    status;
    const char *text;
} orb_msg_t;

static const orb_msg_t MSGS[] = {
    { "wrong_host",        421, "this orb answers only to its own address" },
    { "unpaired",          401, "pair with this orb first" },
    { "stale_boot",        401, "the orb restarted since this was signed" },
    { "stale_time",        401, "the request's time is more than five minutes from the orb's clock" },
    { "bad_signature",     401, "the request's signature did not check out" },
    { "replayed",          401, "this request was already used" },
    { "forbidden",         403, "this caller is not allowed to do that" },
    { "card_busy",         409, "another request is waiting on the orb's screen" },
    { "no_reset",          410, "that factory reset is not waiting any more" },
    { "too_late",          409, "the orb is already erasing itself" },
    { "reset_on_glass",    409, "a factory reset is waiting on the orb's screen" },
    { "confirm_on_glass",  409, "a confirmation is waiting on the orb's screen" },
    { "busy",              429, "too many signed requests at once; try again in a minute" },
    { "slow_down",         429, "too many knob events; slow down" },
    { "too_large",         413, "the request body is too large" },
    { "bad_request",       400, "the request is not valid" },
    { "json_only",         415, "send this as application/json" },
    { "full",              409, "this orb already has 8 paired callers; remove one first" },
    { "pairing_busy",      409, "another pairing is waiting on the orb's screen" },
    { "no_pairing",        410, "that pairing is not waiting any more" },
    { "bad_commit",        400, "the key does not match its commitment" },
    { "bad_key",           400, "that key cannot be used" },
    { "no_such_caller",    404, "no paired caller with that id" },
    { "no_such_app",       404, "no installed app by that name" },
    { "not_walkable",      409, "that app can't be put on the display" },
    { "pairing_on_glass",  409, "a pairing is waiting on the orb's screen" },
    { "not_app_on_glass",  409, "knob input goes to an app; show one first" },
    { "not_armed",         409, "a turn goes to an app that owns the knob; press first" },
    /* page-auth-design §3.3. card_busy is §8's glass-card code above, so the SD card's 503 is
     * sd_busy; no_address is the open's fail-closed answer when the peer cannot be read. */
    { "page_closed",       403, "this page has closed: open the page from the orb's settings or from Orb Manager" },
    { "no_page",           404, "this app has no page on this orb" },
    { "sd_busy",           503, "the card is busy: try again in a moment" },
    { "no_address",        503, "the orb could not read this request's address: try again" },
    /* BF §12 (docs/specs/bf-v191-bench-fixes-firmware.md §12.1): the orb changed owner since
     * this caller paired, so it holds nothing here any more. */
    { "paired_before_owner_change", 401, "this orb has a new owner since this was paired: pair again" },
    /* v1.9.8: ORB_AUTH_KEYS off (orb_auth.h) — a key, its creation and every request it makes */
    { "keys_off",          403, "API keys are not available on this orb" },
    /* wm-design §2.4 (W4's invites), appended in the table's order as K2b's, page-auth's and
     * BF §12's rows were: the two answers an invite gives when it is not the one you meant. */
    { "no_invite",         410, "that invite is not valid any more" },
    { "bad_proof",         403, "the invite did not check out; ask for a new one" },
};

const char *orb_auth_sentence(const char *code)
{
    size_t i;
    if (!code) return NULL;
    for (i = 0; i < sizeof MSGS / sizeof MSGS[0]; i++)
        if (strcmp(MSGS[i].code, code) == 0) return MSGS[i].text;
    return NULL;
}

int orb_auth_status_of(const char *code)
{
    size_t i;
    if (!code) return 0;
    for (i = 0; i < sizeof MSGS / sizeof MSGS[0]; i++)
        if (strcmp(MSGS[i].code, code) == 0) return MSGS[i].status;
    return 0;
}

/* v1.9.2 (docs/specs/v192-fw-design.md §9, ruling 10): the connection posture a refusal asks
 * for, which is the core's decision and not the socket layer's.
 *
 * A 401 out of this core is a pairing refusal: the caller is not one of ours, or its signature,
 * clock or boot id does not check, or (the row the bench hit) the orb has a new owner since this
 * caller paired. Nothing about any of that heals by sending again down the same keep-alive
 * connection, and holding it is what actually costs: the httpd here runs five sessions, so one
 * refused caller that parks on its connection is a fifth of the orb's door shut — which is the
 * shape the bench read as the `5 of 5 sessions open` line while a hub retried a refusal on its
 * ladder. So a 401's answer closes its connection and gives the session back.
 *
 * Every other refusal keeps today's keep-alive, exactly as the design's contract row says: a
 * 409 `full`, `card_busy` or a glass card is retryable by design, and a 403 says only that this
 * caller may not do THAT — its next request may be fine, and the orb has nothing to reclaim from
 * its connection either way.
 *
 * The response writer asks this where it writes the answer — gate_refuse() and
 * gate_answer_refusal() in main/net/orb_net.c, the two places any refusal's headers are written,
 * beside the Retry-After they already set on slow_down:
 *     if (orb_auth_refusal_close(code)) httpd_resp_set_hdr(req, "Connection", "close");
 * Declared in orb_auth.h; both writers send the header (the orchestrator wired them, v1.9.2). */
bool orb_auth_refusal_close(const char *code)
{
    return orb_auth_status_of(code) == 401;
}

const char *orb_auth_kind_name(uint8_t kind)
{
    switch (kind) {
    case ORB_KIND_MANAGER: return "manager";
    case ORB_KIND_PHONE:   return "phone";
    case ORB_KIND_SDK:     return "sdk";
    case ORB_KIND_KEY:     return "key";
    default:               return NULL;
    }
}

const char *orb_auth_caller_word(uint8_t kind, uint8_t dev)
{
    if (kind != ORB_KIND_PHONE) return orb_auth_kind_name(kind);
    return dev == ORB_DEV_PHONE ? "phone" : dev == ORB_DEV_COMPUTER ? "computer" : "device";
}

/* ---- small helpers ---------------------------------------------------------------- */

/* The labels of design §3 and §5: ASCII, no terminator. */
#define CODE_LABEL "GORB-CODE-1"
#define PAIR_LABEL "GORB-PAIR-1"
/* wm-design §2.2: the invited reveal's label, 13 ASCII bytes, no terminator — the same shape as
 * the two above, and an SDK that computes a proof with any other label is not pairing. */
#define INVITE_LABEL "GORB-INVITE-1"
#define WRAP_LABEL "GORB-WRAP-1"
#define SIG_LABEL  "GORB-HMAC-1"

/* Exactly nbytes of lower-case hex, and nothing else (§1: a reader refuses upper case). */
static bool hex_n(const char *s, size_t n, uint8_t *out, size_t nbytes)
{
    return s && n == nbytes * 2 && orb_hex_decode(s, n, out, nbytes) == (int)nbytes;
}

static bool hex_field(const char *s, uint8_t *out, size_t nbytes)
{
    return s && hex_n(s, strlen(s), out, nbytes);
}

static bool str_eq(const char *a, const char *b) { return a && b && strcmp(a, b) == 0; }

static int cmp_nocase(const char *a, size_t an, const char *b, size_t bn)
{
    size_t i;
    if (an != bn) return 1;
    for (i = 0; i < an; i++) {
        char x = a[i], y = b[i];
        if (x >= 'A' && x <= 'Z') x = (char)(x + 32);
        if (y >= 'A' && y <= 'Z') y = (char)(y + 32);
        if (x != y) return 1;
    }
    return 0;
}

/* §2/§3: 1–32 bytes of printable UTF-8 — no byte under 0x20, no 0x7f, no '"' or '\', and the
 * multi-byte sequences must be real: no continuation lead, no overlong, no surrogate. */
static bool name_ok(const char *s, size_t n)
{
    const unsigned char *u = (const unsigned char *)s;
    size_t i;
    if (n < 1 || n > ORB_AUTH_NAME_MAX) return false;
    for (i = 0; i < n; ) {
        unsigned c = u[i];
        int k, j;
        unsigned cp;
        if (c < 0x20 || c == 0x7f || c == '"' || c == '\\') return false;
        if (c < 0x80) { i++; continue; }
        if (c >= 0xC2 && c <= 0xDF)      { k = 1; cp = c & 0x1Fu; }
        else if (c >= 0xE0 && c <= 0xEF) { k = 2; cp = c & 0x0Fu; }
        else if (c >= 0xF0 && c <= 0xF4) { k = 3; cp = c & 0x07u; }
        else return false;
        if (i + (size_t)k >= n) return false;
        for (j = 1; j <= k; j++) {
            if ((u[i + (size_t)j] & 0xC0u) != 0x80u) return false;
            cp = (cp << 6) | (unsigned)(u[i + (size_t)j] & 0x3F);
        }
        if (k == 2 && cp < 0x800u) return false;
        if (k == 3 && (cp < 0x10000u || cp > 0x10FFFFu)) return false;
        if (cp >= 0xD800u && cp <= 0xDFFFu) return false;
        i += (size_t)k + 1;
    }
    return true;
}

static uint32_t clamp_u32(int64_t v)
{
    if (v <= 0) return 0;
    if (v > 0xFFFFFFFFLL) return 0xFFFFFFFFu;
    return (uint32_t)v;
}

static uint8_t count_callers(const orb_auth_t *a)
{
    size_t i;
    uint8_t n = 0;
    for (i = 0; i < ORB_AUTH_MAX_CALLERS; i++) if (a->callers[i].used) n++;
    return n;
}

static int find_id(const orb_auth_t *a, const uint8_t id[8])
{
    size_t i;
    for (i = 0; i < ORB_AUTH_MAX_CALLERS; i++)
        if (a->callers[i].used && memcmp(a->callers[i].id, id, 8) == 0) return (int)i;
    return -1;
}

static int free_slot(const orb_auth_t *a)
{
    size_t i;
    for (i = 0; i < ORB_AUTH_MAX_CALLERS; i++) if (!a->callers[i].used) return (int)i;
    return -1;
}

/* The one place a record is made, so no path can forget a field or skip the dirty flag. A
 * pairing brings its own secret; every other caller gets 32 fresh bytes. The caller must have
 * checked that a slot is free and that the name passes name_ok(). */
static int new_caller(orb_auth_t *a, uint8_t kind, uint8_t type, uint8_t scopes,
                      const char *name, size_t nn, int64_t now, const uint8_t secret[32])
{
    int slot = free_slot(a);
    orb_caller_t *c;
    if (slot < 0 || !a->rng) return -1;
    c = &a->callers[slot];
    memset(c, 0, sizeof *c);
    c->used = 1;
    c->kind = kind;
    c->type = type;
    c->scopes = scopes;
    a->rng(c->id, 8);
    if (secret) memcpy(c->secret, secret, 32);
    else        a->rng(c->secret, 32);
    memcpy(c->name, name, nn);
    c->created = clamp_u32(now);
    c->last_use = 0;
    c->last_use_saved = 0;
    c->epoch = a->epoch;              /* BF §12: paired under the owner the orb has right now */
    a->ncallers = count_callers(a);
    a->dirty = 1;
    return slot;
}

/* ---- §6: one class for every route the orb answers --------------------------------- */

typedef struct {
    const char      *path;
    uint8_t          method;      /* ORB_AUTH_M_GET or ORB_AUTH_M_POST */
    orb_auth_class_t cls;
} orb_route_t;

/* Copied from orb_net.c's table (k2-3 registers the K2 routes beside them). A route the table
 * does not name, or names with another method, is NEVER: fail closed. */
static const orb_route_t ROUTES[] = {
    { "/",                         ORB_AUTH_M_GET,  ORB_AUTH_OPEN },
    { "/manifest.webmanifest",     ORB_AUTH_M_GET,  ORB_AUTH_OPEN },
    { "/icon.png",                 ORB_AUTH_M_GET,  ORB_AUTH_OPEN },
    { "/maps.js",                  ORB_AUTH_M_GET,  ORB_AUTH_OPEN },
    { "/api/v1/status",            ORB_AUTH_M_GET,  ORB_AUTH_OPEN },
    { "/api/v1/sd/preview",        ORB_AUTH_M_GET,  ORB_AUTH_READ },   /* v1.9.15 (owner 2026-11-30): was OPEN */
    { "/generate_204",             ORB_AUTH_M_GET,  ORB_AUTH_CAPTIVE },
    { "/hotspot-detect.html",      ORB_AUTH_M_GET,  ORB_AUTH_CAPTIVE },
    { "/favicon.ico",              ORB_AUTH_M_GET,  ORB_AUTH_CAPTIVE },
    { "/gen_204",                  ORB_AUTH_M_GET,  ORB_AUTH_CAPTIVE },
    { "/connect/test.php",         ORB_AUTH_M_GET,  ORB_AUTH_CAPTIVE },
    { "/connecttest.txt",          ORB_AUTH_M_GET,  ORB_AUTH_CAPTIVE },
    { "/redirect",                 ORB_AUTH_M_GET,  ORB_AUTH_CAPTIVE },
    { "/api/v1/pair/begin",        ORB_AUTH_M_POST, ORB_AUTH_PAIRING },
    { "/api/v1/pair/reveal",       ORB_AUTH_M_POST, ORB_AUTH_PAIRING },
    { "/api/v1/pair/wait",         ORB_AUTH_M_POST, ORB_AUTH_PAIRING },
    /* wm-design §2.5 (W4): the invite's three doors, PAIRADMIN because only a paired person can
     * hand one out. They ride beside the pair rows because that is what they are for. */
    { "/api/v1/pair/invite",       ORB_AUTH_M_POST, ORB_AUTH_PAIRADMIN },
    { "/api/v1/pair/invite/wait",  ORB_AUTH_M_POST, ORB_AUTH_PAIRADMIN },
    { "/api/v1/pair/invite/cancel", ORB_AUTH_M_POST, ORB_AUTH_PAIRADMIN },
    { "/api/v1/wifi/scan",         ORB_AUTH_M_GET,  ORB_AUTH_WIFI_SETUP },
    { "/api/v1/wifi/join",         ORB_AUTH_M_POST, ORB_AUTH_WIFI_SETUP },
    /* wm-design §2.5: the try's answer door — a signed person caller, never a key, never
     * open: it names networks, which is the same disclosure class as wifi/mode's old answers. */
    { "/api/v1/wifi/try",          ORB_AUTH_M_GET,  ORB_AUTH_WIFI },
    { "/api/v1/wifi/ap",           ORB_AUTH_M_POST, ORB_AUTH_WIFI_SETUP },
    { "/api/v1/setup/sdwipe",      ORB_AUTH_M_POST, ORB_AUTH_WIFI_SETUP },   /* sdw-design §4.2 */
    { "/api/v1/wifi/mode",         ORB_AUTH_M_POST, ORB_AUTH_WIFI },
    { "/api/v1/reprov",            ORB_AUTH_M_POST, ORB_AUTH_WIFI },
    { "/api/v1/ota",               ORB_AUTH_M_POST, ORB_AUTH_FIRMWARE },
    { "/api/v1/factory",           ORB_AUTH_M_POST, ORB_AUTH_RESET },
    { "/api/v1/factory/wait",      ORB_AUTH_M_POST, ORB_AUTH_RESET },
    { "/api/v1/factory/cancel",    ORB_AUTH_M_POST, ORB_AUTH_RESET },
    { "/api/v1/paired",            ORB_AUTH_M_GET,  ORB_AUTH_PAIRADMIN },
    { "/api/v1/paired/remove",     ORB_AUTH_M_POST, ORB_AUTH_PAIRADMIN },
    { "/api/v1/keys",              ORB_AUTH_M_POST, ORB_AUTH_PAIRADMIN },
    { "/api/v1/control/show",      ORB_AUTH_M_POST, ORB_AUTH_CONTROL },
    { "/api/v1/control/knob",      ORB_AUTH_M_POST, ORB_AUTH_CONTROL },
    { "/api/v1/sd/mkdir",          ORB_AUTH_M_POST, ORB_AUTH_FILES },
    { "/api/v1/sd/rm",             ORB_AUTH_M_POST, ORB_AUTH_FILES },
    { "/api/v1/sd/write",          ORB_AUTH_M_POST, ORB_AUTH_FILES },
    { "/api/v1/images/delete",     ORB_AUTH_M_POST, ORB_AUTH_FILES },     /* §71.6, v1.9.0 */
    { "/api/v1/sd/theme",          ORB_AUTH_M_POST, ORB_AUTH_THEMES },
    { "/api/v1/sd/bundle",         ORB_AUTH_M_POST, ORB_AUTH_THEMES },
    { "/api/v1/sd/delete",         ORB_AUTH_M_POST, ORB_AUTH_THEMES },
    { "/api/v1/sd/rescan",         ORB_AUTH_M_POST, ORB_AUTH_THEMES },
    { "/api/v1/pages/open",        ORB_AUTH_M_POST, ORB_AUTH_PAGEOPEN },   /* page-auth §3.1 */
    { "/api/v1/apps/install",      ORB_AUTH_M_POST, ORB_AUTH_APPS },
    { "/api/v1/apps/face",         ORB_AUTH_M_POST, ORB_AUTH_APPS },
    { "/api/v1/apps/uninstall",    ORB_AUTH_M_POST, ORB_AUTH_APPS },
    { "/api/v1/apps/clear",        ORB_AUTH_M_POST, ORB_AUTH_APPS },
    /* v1.9.16: an app's permissions, off the dial. APPS like install: the install's consent moved. */
    { "/api/v1/apps/perms",        ORB_AUTH_M_POST, ORB_AUTH_APPS },
    { "/api/v1/sd/app",            ORB_AUTH_M_POST, ORB_AUTH_APPS },
    { "/api/v1/config",            ORB_AUTH_M_POST, ORB_AUTH_SETTINGS },
    { "/api/v1/name",              ORB_AUTH_M_POST, ORB_AUTH_SETTINGS },
    { "/api/v1/home",              ORB_AUTH_M_POST, ORB_AUTH_SETTINGS },
    { "/api/v1/places",            ORB_AUTH_M_POST, ORB_AUTH_SETTINGS },
    { "/api/v1/places/maps",       ORB_AUTH_M_POST, ORB_AUTH_SETTINGS },
    { "/api/v1/maps/source",       ORB_AUTH_M_POST, ORB_AUTH_SETTINGS },   /* §67.11 */
    { "/api/v1/sound",             ORB_AUTH_M_POST, ORB_AUTH_SETTINGS },
    { "/api/v1/sound/test",        ORB_AUTH_M_POST, ORB_AUTH_SETTINGS },
    { "/api/v1/units",             ORB_AUTH_M_POST, ORB_AUTH_SETTINGS },
    { "/api/v1/display",           ORB_AUTH_M_POST, ORB_AUTH_SETTINGS },
    { "/api/v1/carousel",          ORB_AUTH_M_POST, ORB_AUTH_SETTINGS },
    { "/api/v1/apps/cfg",          ORB_AUTH_M_POST, ORB_AUTH_SETTINGS },
    { "/api/v1/reboot",            ORB_AUTH_M_POST, ORB_AUTH_SETTINGS },
    /* om-fw F4 (§2 OM-R2, §5 F8): the settings page's Check for updates now — the same right a
     * restart or a display change carries, and §6's SETTINGS row is the rule that says so: this
     * is every other POST in orb_net.c's table. */
    { "/api/v1/studio/check",      ORB_AUTH_M_POST, ORB_AUTH_SETTINGS },
    /* v1.9.16: the check-in and reachable-remotely switches, off the dial's STUDIO MODE page;
     * studio/check's class, the same owner's settings. */
    { "/api/v1/studio",            ORB_AUTH_M_POST, ORB_AUTH_SETTINGS },
    { "/api/v1/config",            ORB_AUTH_M_GET,  ORB_AUTH_READ },
    { "/api/v1/home",              ORB_AUTH_M_GET,  ORB_AUTH_READ },
    { "/api/v1/places",            ORB_AUTH_M_GET,  ORB_AUTH_READ },
    { "/api/v1/maps/source",       ORB_AUTH_M_GET,  ORB_AUTH_READ },       /* §67.11 */
    { "/api/v1/sound",             ORB_AUTH_M_GET,  ORB_AUTH_READ },
    { "/api/v1/units",             ORB_AUTH_M_GET,  ORB_AUTH_READ },
    { "/api/v1/display",           ORB_AUTH_M_GET,  ORB_AUTH_READ },
    { "/api/v1/apps",              ORB_AUTH_M_GET,  ORB_AUTH_READ },
    { "/api/v1/apps/editor",       ORB_AUTH_M_GET,  ORB_AUTH_READ },
    { "/api/v1/apps/cfg",          ORB_AUTH_M_GET,  ORB_AUTH_READ },
    { "/api/v1/apps/settings",     ORB_AUTH_M_GET,  ORB_AUTH_READ },
    { "/api/v1/apps/perms",        ORB_AUTH_M_GET,  ORB_AUTH_READ },
    { "/api/v1/studio",            ORB_AUTH_M_GET,  ORB_AUTH_READ },
    { "/api/v1/carousel",          ORB_AUTH_M_GET,  ORB_AUTH_READ },
    { "/api/v1/sd",                ORB_AUTH_M_GET,  ORB_AUTH_READ },
    { "/api/v1/sd/ls",             ORB_AUTH_M_GET,  ORB_AUTH_READ },
    { "/api/v1/sd/design",         ORB_AUTH_M_GET,  ORB_AUTH_READ },
    { "/api/v1/theme_cache",       ORB_AUTH_M_GET,  ORB_AUTH_READ },
    /* CONFIG_ORB_DEBUG_HTTP's three named doors; the /api/v1/debug/ prefix is the whole
     * family whatever method a bench script tries, and those three are GET-only by the table. */
    { "/api/v1/screen",            ORB_AUTH_M_GET,  ORB_AUTH_DEBUG },
    { "/api/v1/fb",                ORB_AUTH_M_GET,  ORB_AUTH_DEBUG },
    { "/api/v1/log",               ORB_AUTH_M_GET,  ORB_AUTH_DEBUG },
};

orb_auth_class_t orb_auth_route_class(const char *path, size_t len, int method)
{
    size_t i;
    if (!path) return ORB_AUTH_NEVER;
    /* The table holds one row per (path, method), and a path may appear twice with different
     * rights — `/api/v1/config` is READ for GET and SETTINGS for POST. A row whose method is not
     * this one's is therefore not an answer: the scan goes on, and NEVER is only what is left
     * when no row matched at all. */
    for (i = 0; i < sizeof ROUTES / sizeof ROUTES[0]; i++) {
        const size_t n = strlen(ROUTES[i].path);
        if (n == len && memcmp(path, ROUTES[i].path, n) == 0 &&
            ROUTES[i].method == (uint8_t)method)
            return ROUTES[i].cls;
    }
    if (len >= 14 && memcmp(path, "/api/v1/debug/", 14) == 0) return ORB_AUTH_DEBUG;
    /* gal5 (the integration-9 merge): the page server's prefix routes, after every exact row
     * so an OS door under /api/v1/apps/ keeps its own class. /apps/<anything> is a GET only
     * (the entry, the redirects and the page's files), and an app's own route is
     * /api/v1/apps/<slug>/<rest> with any method (GET, POST, and the preflight's OPTIONS) —
     * the slash after the slug is what tells it from an OS door, whose word has none. Plan
     * §69 rule 2 (page-auth-design §3.3): the class admits a live page session for the slug
     * from the caller's address and nothing else; orb_auth_check's page_gate decides. */
    if (len > 6 && memcmp(path, "/apps/", 6) == 0)
        return method == ORB_AUTH_M_GET ? ORB_AUTH_PAGE : ORB_AUTH_NEVER;
    if (len > 13 && memcmp(path, "/api/v1/apps/", 13) == 0 &&
        memchr(path + 13, '/', len - 13) != NULL && path[13] != '/')
        return ORB_AUTH_PAGE;
    return ORB_AUTH_NEVER;
}

/* ---- §6's rights ------------------------------------------------------------------ */

/* K2b §1: a phone is a person with all of a manager's rights, so there is no phone list any
 * more — the only kind the network still turns away over rights is a key, and that is the
 * scope check at the bottom of orb_auth_may. */
static uint8_t scope_of_class(orb_auth_class_t cls)
{
    switch (cls) {
    case ORB_AUTH_READ:     return ORB_SCOPE_READ;
    case ORB_AUTH_SETTINGS: return ORB_SCOPE_SETTINGS;
    case ORB_AUTH_THEMES:   return ORB_SCOPE_THEMES;
    case ORB_AUTH_APPS:     return ORB_SCOPE_APPS;
    case ORB_AUTH_CONTROL:  return ORB_SCOPE_CONTROL;
    default:                return 0;   /* reset and debug are not scopes: no key gets them */
    }
}

bool orb_auth_may(const orb_caller_t *c, orb_auth_class_t cls)
{
    uint8_t want;
    if (!c || !c->used || cls == ORB_AUTH_NEVER) return false;
    if (c->kind == ORB_KIND_MANAGER || c->kind == ORB_KIND_PHONE ||
        c->kind == ORB_KIND_SDK)
        return true;                               /* a person: a phone is a manager (§1) */
    if (c->kind != ORB_KIND_KEY) return false;     /* an unknown kind: fail closed */
    if (c->type == ORB_KEY_BEARER) return cls == ORB_AUTH_CONTROL;   /* §5: control only */
    if (c->type != ORB_KEY_SIGNED) return false;
    want = scope_of_class(cls);                    /* a key: its scopes and nothing else */
    return want != 0 && (unsigned)(c->scopes & want) == want;
}

/* ---- §8 step 1: the host check, the thing a rebinding cannot get past -------------- */

/* The name lower-cased, one trailing dot and one ":<port>" suffix gone, into out. False for
 * anything that cannot be ours: empty, too long, a second dot, or a port that is not the one. */
static bool host_name(const char *host, char *out, size_t cap, unsigned port)
{
    size_t n, i;
    const char *colon;
    if (!host || !*host) return false;
    n = strlen(host);
    if (n == 0 || n >= cap) return false;
    for (i = 0; i < n; i++)
        out[i] = (host[i] >= 'A' && host[i] <= 'Z') ? (char)(host[i] + 32) : host[i];
    out[n] = 0;
    if (out[n - 1] == '.') {
        out[--n] = 0;
        if (n == 0 || out[n - 1] == '.') return false;
    }
    colon = memchr(out, ':', n);
    if (!colon) return true;
    {
        const size_t pn = n - (size_t)(colon - out) - 1;
        uint32_t v = 0;
        if (pn == 0 || pn > 5) return false;
        for (i = 0; i < pn; i++) {
            if (colon[1 + i] < '0' || colon[1 + i] > '9') return false;
            v = v * 10u + (uint32_t)(colon[1 + i] - '0');
        }
        if (v != port || colon == out) return false;
    }
    out[colon - out] = 0;
    return true;
}

bool orb_auth_host_ok(const char *host, const char *sta_ip, const char *ap_ip,
                      const char *mdns_host, unsigned port)
{
    char want[80];
    const char *mine[3];
    size_t i;
    if (!host_name(host, want, sizeof want, port)) return false;
    mine[0] = sta_ip;
    mine[1] = ap_ip;
    mine[2] = mdns_host;
    for (i = 0; i < 3; i++)
        if (mine[i] && *mine[i] &&
            cmp_nocase(want, strlen(want), mine[i], strlen(mine[i])) == 0) return true;
    return false;
}

/* ---- state ------------------------------------------------------------------------ */

static void pair_drop(orb_auth_t *a)
{
    orb_wipe(a->p_sko, 32);
    orb_wipe(a->p_shared, 32);
    orb_wipe(a->p_commit, 32);
    orb_wipe(a->p_pko, 32);
    orb_wipe(a->p_pkc, 32);
    memset(a->p_name, 0, sizeof a->p_name);
    memset(a->p_code, 0, sizeof a->p_code);
    memset(a->p_end, 0, sizeof a->p_end);
    memset(a->p_id, 0, sizeof a->p_id);
    a->p_kind = 0;
    a->p_dev = ORB_DEV_UNKNOWN;
    a->p_st = 0;
}

/* K2b §3.2. The card is not in the blob, so the two drops below are the whole of its life. */
static void reset_drop(orb_auth_t *a)
{
    memset(a->r_id, 0, sizeof a->r_id);
    memset(a->r_cid, 0, sizeof a->r_cid);
    memset(a->r_name, 0, sizeof a->r_name);
    a->r_kind = 0;
    a->r_begin = 0;
    a->r_st = ORB_RESET_NONE;
}

/* WAITING dies before the knob ever moves: the TTL runs out, or the requester is gone from the
 * list (removed on the dial or over the LAN). CONFIRMED is final for this boot: the card stays
 * up and every `now` is ignored. */
static void reset_prune(orb_auth_t *a, int64_t now)
{
    if (a->r_st != ORB_RESET_WAITING) return;
    if (now - a->r_begin > (int64_t)ORB_AUTH_RESET_TTL_S * 1000) { reset_drop(a); return; }
    if (find_id(a, a->r_cid) < 0) reset_drop(a);
}

/* wm-design §2.3: the invite's death, and the only place it dies on its own terms. The key is
 * wiped rather than forgotten: it is the secret a reveal is checked against, and once the invite
 * is gone nothing may be proved against it again. */
static void invite_drop(orb_auth_t *a)
{
    orb_wipe(a->i_key, sizeof a->i_key);
    memset(a->i_id, 0, sizeof a->i_id);
    memset(a->i_owner, 0, sizeof a->i_owner);
    memset(a->i_name, 0, sizeof a->i_name);
    a->i_glass = false;
    a->i_begin = 0;
    a->i_used_at = 0;
    a->i_st = ORB_INVITE_NONE;
}

/* §2.3's three deaths, on the same monotonic clock the pairing's 30 s and 120 s are measured on:
 * past 120 s live, past 30 s used (that is the "it worked" answer's window), and gone with the
 * caller that minted it — an invite is worth exactly what the view behind it is worth, so a
 * minter removed on the dial or over the LAN takes its invite with it. The glass's own invite has
 * no minter to outlive it, which is what its zeroed owner id means. */
static void invite_prune(orb_auth_t *a, int64_t now)
{
    if (a->i_st == ORB_INVITE_NONE) return;
    if (a->i_st == ORB_INVITE_LIVE &&
        now - a->i_begin > (int64_t)ORB_AUTH_INVITE_TTL_S * 1000) { invite_drop(a); return; }
    if (a->i_st == ORB_INVITE_USED &&
        now - a->i_used_at > (int64_t)ORB_AUTH_PAIRED_KEEP_S * 1000) { invite_drop(a); return; }
    if (!a->i_glass && find_id(a, a->i_owner) < 0) invite_drop(a);
}

/* §2.3's third death, at the three doors a caller can leave by. The prune above would get there on
 * the next read anyway — which is not a reason to leave a live invite sitting in RAM after the
 * person who minted it has been wiped, since RAM is the one place the blob does not have to be
 * told about. The glass's own invite has no minter, so no removal takes it. */
static void invite_kill_for(orb_auth_t *a, const uint8_t id[8])
{
    if (a->i_st != ORB_INVITE_NONE && !a->i_glass &&
        memcmp(a->i_owner, id, sizeof a->i_owner) == 0) invite_drop(a);
}

void orb_auth_init(orb_auth_t *a, void (*rng)(uint8_t *out, size_t n))
{
    memset(a, 0, sizeof *a);
    a->rng = rng;
    a->k_tok = ORB_AUTH_KNOB_TOKENS;
    if (rng) rng(a->boot, 16);
}

void orb_auth_boot_hex(const orb_auth_t *a, char out[33])
{
    orb_hex_encode(a->boot, 16, out);
}

void orb_auth_clear(orb_auth_t *a)
{
    size_t i;
    for (i = 0; i < ORB_AUTH_MAX_CALLERS; i++) orb_wipe(&a->callers[i], sizeof a->callers[i]);
    a->ncallers = 0;
    orb_wipe(a->pages, sizeof a->pages);   /* page-auth §3.2: every open page with the list */
    pair_drop(a);
    reset_drop(a);                /* K2b §3.2: the card goes with the list */
    a->dirty = 1;             /* the blob has to be rewritten empty, or it comes back */
    invite_drop(a);               /* wm-design §2.3: and every invite with it, below the dirty line
                                   * only because the two lines above it are mutation anchors. */
    a->n_up = false;              /* §3.2: and a note nobody has read goes with it */
    memset(a->n_name, 0, sizeof a->n_name);
}

/* ---- §4: the body hash, checked as the handler reads ------------------------------ */

void orb_auth_body_arm(orb_auth_body_t *b, const uint8_t want[32], size_t content_len)
{
    memset(b, 0, sizeof *b);
    memcpy(b->want, want, 32);
    b->left = content_len;
    b->armed = true;
    orb_sha256_init(&b->sha);
}

bool orb_auth_body_feed(orb_auth_body_t *b, const void *p, size_t n)
{
    if (!b->armed) return !b->bad;
    if (n > b->left) {                     /* more than the request declared */
        b->bad = true;
        b->armed = false;
        return false;
    }
    orb_sha256_update(&b->sha, p, n);
    b->left -= n;
    if (b->left == 0) {
        uint8_t got[32];
        b->armed = false;
        orb_sha256_final(&b->sha, got);
        if (!orb_ct_eq(got, b->want, 32)) b->bad = true;
        orb_wipe(got, 32);
    }
    return !b->bad;
}

/* ---- §8 steps 1–12: the gate, one early return per step --------------------------- */

/* FIPS 180-4's own first case: the hash of no bytes, which is what X-Orb-Body carries when
 * there is no body. A request that declares no body and names another hash is refused: that is
 * a signature taken off a request that had one. */
static const uint8_t SHA256_EMPTY[32] = {
    0xe3, 0xb0, 0xc4, 0x42, 0x98, 0xfc, 0x1c, 0x14, 0x9a, 0xfb, 0xf4, 0xc8, 0x99, 0x6f, 0xb9, 0x24,
    0x27, 0xae, 0x41, 0xe4, 0x64, 0x9b, 0x93, 0x4c, 0xa4, 0x95, 0x99, 0x1b, 0x78, 0x52, 0xb8, 0x55
};

/* §4's X-Orb-Time: 1–12 ASCII digits, no sign. Twelve digits cannot overflow an int64. */
static bool time_field(const char *s, int64_t *out)
{
    int64_t v = 0;
    size_t i, n;
    if (!s) return false;
    n = strlen(s);
    if (n < 1 || n > 12) return false;
    for (i = 0; i < n; i++) {
        if (s[i] < '0' || s[i] > '9') return false;
        v = v * 10 + (int64_t)(s[i] - '0');
    }
    *out = v;
    return true;
}

/* An entry is live while its time is above its caller's floor and within the window of now
 * (§4); t 0 is a free slot. */
static bool nonce_live(const orb_replay_t *rp, size_t k, int64_t now)
{
    const int64_t t = rp->e[k].t;
    const int64_t d = t > now ? t - now : now - t;
    return t != 0 && t > rp->floor && d <= (int64_t)ORB_AUTH_WINDOW_S;
}

/* §4 and §8 step 11, F17's store. Bench integration-7: one table of 96 nonces for the whole
 * orb, each live for the 300 s window, filled in ~2.5 min under ordinary polling (an apps read
 * every 2 s, the log every 10 s, Orb Manager's own polls), and from then on EVERY signed caller
 * got 429 busy — the hub locked out by a bench script. Two changes, and the window stays exact:
 *
 *  - one store per caller (orb_replay_t, ORB_AUTH_NONCE_SLOTS each), so a caller can only ever
 *    spend its own entries: a flood from one cannot refuse another (the other stores are only
 *    read, for an exact nonce match);
 *  - a full store evicts its oldest entry instead of refusing, and raises the caller's `floor`
 *    to that entry's time; a request whose X-Orb-Time is at or below the floor is refused as
 *    `replayed`. Every nonce accepted inside the window is therefore either still in the store
 *    or at or below the floor, so a replay is refused exactly as before; what a busy caller
 *    gives up is only reordering — its acceptance window shrinks from 300 s to the span of its
 *    last ORB_AUTH_NONCE_SLOTS requests (32 s at 1 request a second; clients sign the moment
 *    they send, and httpd's few sockets cannot reorder 32 deep).
 *
 * `busy` is left for one case: a caller that sends more than ORB_AUTH_NONCE_SLOTS requests
 * with ONE X-Orb-Time (a second), where evicting would put the floor at the request's own
 * time. That caller alone waits a second (Orb Manager's busiest second on the bench was 13).
 * The cost is PSRAM only: 8 x (8 + 8 + 32 x 24) B = 6,272 B in s_auth against the old
 * 96 x 40 B = 3,840 B. Returns NULL when the nonce was recorded, else the refusal's code. */
static const char *nonce_take(orb_auth_t *a, int i, const uint8_t nce[16], int64_t t,
                              int64_t now)
{
    orb_replay_t *rp = &a->replay[i];
    size_t j, k, slot = ORB_AUTH_NONCE_SLOTS, old = 0;
    if (memcmp(rp->id, a->callers[i].id, 8) != 0) {     /* a new caller in this slot */
        memset(rp, 0, sizeof *rp);
        memcpy(rp->id, a->callers[i].id, 8);
    }
    if (t <= rp->floor) return "replayed";              /* its nonce may have been evicted */
    for (k = 0; k < ORB_AUTH_NONCE_SLOTS; k++)
        if (nonce_live(rp, k, now) && memcmp(rp->e[k].n, nce, 16) == 0) return "replayed";
    /* §4 still means "a nonce is one request", whoever sent it: a nonce another caller has
     * live is spent for this one too (orbfake's ReplayOfAnotherCaller). Only an exact match
     * refuses, so it costs a busy caller nothing; it is not what makes replays fail (the
     * signature binds the caller id), so an entry another caller evicted is not looked for. */
    for (j = 0; j < ORB_AUTH_MAX_CALLERS; j++) {
        const orb_replay_t *o = &a->replay[j];
        if (o == rp || !a->callers[j].used || memcmp(o->id, a->callers[j].id, 8) != 0) continue;
        for (k = 0; k < ORB_AUTH_NONCE_SLOTS; k++)
            if (nonce_live(o, k, now) && memcmp(o->e[k].n, nce, 16) == 0) return "replayed";
    }
    for (k = 0; k < ORB_AUTH_NONCE_SLOTS; k++) {
        if (!nonce_live(rp, k, now)) { slot = k; break; }
        if (rp->e[k].t < rp->e[old].t) old = k;
    }
    if (slot == ORB_AUTH_NONCE_SLOTS) {                 /* full: the oldest goes under the floor */
        if (rp->e[old].t >= t) return "busy";
        rp->floor = rp->e[old].t;
        slot = old;
    }
    memcpy(rp->e[slot].n, nce, 16);
    rp->e[slot].t = t;
    return NULL;
}

static void hmac_line(orb_hmac_ctx *h, const char *s, size_t n)
{
    orb_hmac_update(h, "\n", 1);
    orb_hmac_update(h, s, n);
}

/* §4's canonical string, HMAC'd with the caller's secret — streamed, so nothing has to hold a
 * request-target of whatever length a client sends. Values go in exactly as sent, which is why
 * every one of them was checked to be lower-case hex or digits first. */
static void sign_of(const uint8_t secret[32], const char *method, const char *target,
                    const char *body, const char *time_s, const char *nonce,
                    const char *boot, const char *caller, uint8_t out[32])
{
    orb_hmac_ctx h;
    char up[16];
    size_t i;
    orb_hmac_init(&h, secret, 32);
    orb_hmac_update(&h, SIG_LABEL, 11);
    for (i = 0; i + 1 < sizeof up && method[i]; i++)
        up[i] = (method[i] >= 'a' && method[i] <= 'z') ? (char)(method[i] - 32) : method[i];
    up[i] = 0;
    hmac_line(&h, up, i);
    hmac_line(&h, target, strlen(target));
    hmac_line(&h, body, strlen(body));
    hmac_line(&h, time_s, strlen(time_s));
    hmac_line(&h, nonce, strlen(nonce));
    hmac_line(&h, boot, strlen(boot));
    hmac_line(&h, caller, strlen(caller));
    orb_hmac_final(&h, out);
}

static void refuse(orb_auth_verdict_t *v, int status, const char *code)
{
    v->status = status;
    v->code = code;
    v->caller = -1;
    v->bearer = false;
    v->body_armed = false;
    memset(v->body_want, 0, sizeof v->body_want);
    v->page = -1;
}

/* ---- page-auth-design §3.2/§3.3: the page sessions -------------------------------- */

/* ^[a-z0-9_]{1,23}$, the manifest's slug rule (orb_page_slug_ok), on n bytes. */
static bool page_slug_ok(const char *s, size_t n)
{
    size_t i;
    if (n < 1 || n >= ORB_AUTH_PAGE_SLUG_MAX) return false;
    for (i = 0; i < n; i++) {
        const char c = s[i];
        if (!((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '_')) return false;
    }
    return true;
}

static void sess_drop(orb_page_sess_t *s) { orb_wipe(s, sizeof *s); }

/* Live: in use, its caller still on the list (the guarantee: whatever path removed the caller,
 * and whether or not it wiped the rows), not idle past IDLE, not born past MAX, and a clock that
 * has not run backwards from either stamp (a monotonic clock never does; fail closed if so). */
static bool sess_live(const orb_auth_t *a, const orb_page_sess_t *s, int64_t now)
{
    const int i = s->used ? find_id(a, s->caller) : -1;
    if (i < 0 || a->callers[i].epoch != a->epoch) return false;   /* BF §12: an old owner's page */
    if (now < s->last_ms || now < s->born_ms) return false;
    return now - s->last_ms <= ORB_AUTH_PAGE_IDLE_MS && now - s->born_ms <= ORB_AUTH_PAGE_MAX_MS;
}

static void sess_prune(orb_auth_t *a, int64_t now)
{
    size_t k;
    for (k = 0; k < ORB_AUTH_PAGE_SESSIONS; k++)
        if (a->pages[k].used && !sess_live(a, &a->pages[k], now)) sess_drop(&a->pages[k]);
}

/* The removal paths' hygiene (§3.2's table): every row this caller id opened, at once. */
static void sess_wipe_caller(orb_auth_t *a, const uint8_t id[8])
{
    size_t k;
    for (k = 0; k < ORB_AUTH_PAGE_SESSIONS; k++)
        if (a->pages[k].used && memcmp(a->pages[k].caller, id, 8) == 0) sess_drop(&a->pages[k]);
}

int orb_auth_page_target(const char *target, char slug[ORB_AUTH_PAGE_SLUG_MAX], char tok[33])
{
    size_t len, i, j, k;
    if (slug) slug[0] = '\0';
    if (tok) tok[0] = '\0';
    if (!target || !slug || !tok) return 0;
    len = strcspn(target, "?");                       /* the query is never read (§3.3) */
    if (len > 6 && memcmp(target, "/apps/", 6) == 0) {
        for (i = 6; i < len && target[i] != '/'; i++) {}
        if (!page_slug_ok(target + 6, i - 6)) return 0;
        memcpy(slug, target + 6, i - 6);
        slug[i - 6] = '\0';
        if (i < len) {                                /* the segment after the slug */
            for (j = ++i; j < len && target[j] != '/'; j++) {}
            if (j - i == 32) {
                for (k = i; k < j; k++)
                    if (!((target[k] >= '0' && target[k] <= '9') ||
                          (target[k] >= 'a' && target[k] <= 'f'))) break;
                if (k == j) { memcpy(tok, target + i, 32); tok[32] = '\0'; }
            }
        }
        return 1;
    }
    if (len > 13 && memcmp(target, "/api/v1/apps/", 13) == 0) {
        for (i = 13; i < len && target[i] != '/'; i++) {}
        if (i == len || !page_slug_ok(target + 13, i - 13)) return 0;   /* no slash: an OS door */
        memcpy(slug, target + 13, i - 13);
        slug[i - 13] = '\0';
        return 2;
    }
    return 0;
}

/* The row holding (slug, tok, peer), live, or -1. Every row's token is compared, in constant
 * time, whatever matched before it, so the time taken does not say which row (or whether a
 * row) holds the token; slug and peer are not secrets. A dead row that matched is freed. */
static int sess_find(orb_auth_t *a, const char *slug, const char *tok, const uint8_t peer[16],
                     bool peer_ok, int64_t now)
{
    uint8_t t[16];
    int hit = -1;
    size_t k;
    if (!tok || !peer_ok || !hex_field(tok, t, sizeof t)) return -1;
    for (k = 0; k < ORB_AUTH_PAGE_SESSIONS; k++) {
        const orb_page_sess_t *s = &a->pages[k];
        const bool m = orb_ct_eq(s->tok, t, sizeof t);
        if (m && s->used && strcmp(s->slug, slug) == 0 && memcmp(s->peer, peer, 16) == 0)
            hit = (int)k;
    }
    orb_wipe(t, sizeof t);
    if (hit < 0) return -1;
    if (!sess_live(a, &a->pages[hit], now)) { sess_drop(&a->pages[hit]); return -1; }
    return hit;
}

/* §3.3's table. /apps/<slug>[/…] (GET only, by the class): a live session in the first segment
 * is the row; none passes as -1 and the page server sends the browser to /#open=<slug>, serving
 * no byte of the app. /api/v1/apps/<slug>/<rest>: the preflight (no token, browsers send none)
 * passes as -1 and says only that the route exists; GET and POST need X-Orb-Page to be a live
 * session, else 403 page_closed. An admitted request refreshes the row's idle clock. */
static void page_gate(orb_auth_t *a, const orb_auth_req_t *r, const char *target,
                      orb_auth_verdict_t *v)
{
    char slug[ORB_AUTH_PAGE_SLUG_MAX], seg[33];
    const int kind = orb_auth_page_target(target, slug, seg);
    const bool api = strncmp(target, "/api/v1/apps/", 13) == 0;
    const int64_t now = r->now_ms;
    int row = -1;

    v->page = -1;
    if (api && r->method != ORB_AUTH_M_GET && r->method != ORB_AUTH_M_POST) {
        v->status = 0;                                /* the preflight: no data, no token */
        return;
    }
    if (kind == 1 && !api) row = sess_find(a, slug, seg[0] ? seg : NULL, r->peer, r->peer_ok, now);
    if (kind == 2 && api) row = sess_find(a, slug, r->page_tok, r->peer, r->peer_ok, now);
    if (row >= 0) {
        a->pages[row].last_ms = now;
        v->status = 0;
        v->page = row;
        return;
    }
    if (api) return refuse(v, 403, "page_closed");
    v->status = 0;                                    /* the entry's redirect, no byte served */
}

void orb_auth_check(orb_auth_t *a, const orb_auth_req_t *r, orb_auth_verdict_t *v)
{
    const char *target = r->target ? r->target : "";
    const char *q = strchr(target, '?');
    const size_t plen = q ? (size_t)(q - target) : strlen(target);
    bool knob = false;                                    /* the one bucketed route (§7) */
    const int64_t kms = r->now_ms ? r->now_ms : r->now * 1000;
    uint8_t boot[16], id[8], nce[16], want[32], sig[32], got[32];
    int64_t t = 0;
    int i = -1;

    memset(v, 0, sizeof *v);
    v->caller = -1;
    v->page = -1;
    v->cls = orb_auth_route_class(target, plen, r->method);
    knob = v->cls == ORB_AUTH_CONTROL && plen == 20 &&
           memcmp(target, "/api/v1/control/knob", 20) == 0;

    /* 1a. F16, the setup hotspot's captive page. The captive DNS answers every name with the
     * hotspot, so a phone's sign-in browser asks under the probe's own name (Host:
     * connectivitycheck.gstatic.com) — and a 421 there is a dead end on the one screen set-up
     * has. During a setup boot, with the hotspot up, a GET under a Host that is not ours is
     * pointed at http://<hotspot>/ instead: no handler runs, nothing of the orb's is in the
     * answer, and the page then loads under our own name, where step 1 holds as always. Only a
     * GET, only a Host that was sent: every other method still gets step 1's 421, and outside a
     * setup boot nothing here applies. */
    if (r->setup_boot && r->method == ORB_AUTH_M_GET && v->cls != ORB_AUTH_CAPTIVE &&
        r->ap_ip && r->ap_ip[0] && r->host && r->host[0] &&
        !orb_auth_host_ok(r->host, r->sta_ip, r->ap_ip, r->mdns_host, r->port)) {
        v->status = 302;
        v->code = "portal";
        return;
    }
    /* 1. the host check — what a rebound page still gets wrong (CAPTIVE cannot send ours) */
    if (v->cls != ORB_AUTH_CAPTIVE &&
        !orb_auth_host_ok(r->host, r->sta_ip, r->ap_ip, r->mdns_host, r->port))
        return refuse(v, 421, "wrong_host");
    /* 2. a request-target that is not a path is not ours to answer */
    if (target[0] != '/') return refuse(v, 400, "bad_request");
    /* 3. the open doors, and set-up's Wi-Fi while the hotspot is the only way in */
    if (v->cls == ORB_AUTH_OPEN || v->cls == ORB_AUTH_CAPTIVE || v->cls == ORB_AUTH_PAIRING ||
        (v->cls == ORB_AUTH_WIFI_SETUP && r->setup_boot)) { v->status = 0; return; }
    /* 3b. an app's page: a live page session and nothing else (page-auth §3.3). K2 headers
     * on this class are ignored, as they always were: no nonce is spent. */
    if (v->cls == ORB_AUTH_PAGE) return page_gate(a, r, target, v);
    /* 4. the doors the network does not answer at all — and since K2b, the factory reset is
     * not one of them: it is a route with a card behind it (§3.1). */
    if (v->cls == ORB_AUTH_NEVER)
        return refuse(v, 403, "forbidden");
    /* 5. a bearer key: replayable by anyone who watches the LAN, so control only (§5) */
    if (r->authorization && strncmp(r->authorization, "Bearer ", 7) == 0) {
        if (!ORB_AUTH_KEYS) return refuse(v, 403, "keys_off");   /* v1.9.8: no key is read */
        const char *tok = r->authorization + 7;
        const size_t tl = strlen(tok);
        uint8_t bid[8], bsec[32];
        if (tl != 86 || memcmp(tok, "orbk_", 5) != 0 || tok[21] != '_' ||
            !hex_n(tok + 5, 16, bid, 8) || !hex_n(tok + 22, 64, bsec, 32))
            return refuse(v, 401, "unpaired");   /* §8 step 5: not one of ours */
        i = find_id(a, bid);
        if (i < 0 || a->callers[i].kind != ORB_KIND_KEY || a->callers[i].type != ORB_KEY_BEARER ||
            !orb_ct_eq(a->callers[i].secret, bsec, 32)) return refuse(v, 401, "unpaired");
        /* BF §12: a key minted under the orb's last owner opens nothing, from the commit on */
        if (a->callers[i].epoch != a->epoch) return refuse(v, 401, "paired_before_owner_change");
        if (v->cls != ORB_AUTH_CONTROL) return refuse(v, 403, "forbidden");
        if (knob && !orb_auth_knob_take(a, kms)) return refuse(v, 429, "slow_down");
        a->callers[i].last_use = clamp_u32(r->now);
        v->status = 0;
        v->bearer = true;
        v->caller = i;
        return;
    }
    /* 6. who is signing: a stored caller, and never a bearer key */
    if (!hex_field(r->caller, id, 8)) return refuse(v, 401, "unpaired");
    i = find_id(a, id);
    if (i < 0 || (a->callers[i].kind == ORB_KIND_KEY && a->callers[i].type == ORB_KEY_BEARER))
        return refuse(v, 401, "unpaired");
    if (!ORB_AUTH_KEYS && a->callers[i].kind == ORB_KIND_KEY)   /* v1.9.8: keys are off */
        return refuse(v, 403, "keys_off");
    /* 7. one boot only: the nonce store dies with the boot, so must the signature */
    if (!hex_field(r->boot, boot, 16) || !orb_ct_eq(boot, a->boot, 16))
        return refuse(v, 401, "stale_boot");
    /* 8. the orb's own clock, whatever it says it is (§4's decision) */
    /* time 0 is refused: step 11's store marks an empty slot with t == 0, so a nonce kept at
     * time 0 would be replayable while an unset clock (0 at boot) is within the window of it */
    if (!time_field(r->time, &t) || t == 0) return refuse(v, 401, "stale_time");
    {
        const int64_t d = t > r->now ? t - r->now : r->now - t;
        if (d > (int64_t)ORB_AUTH_WINDOW_S) return refuse(v, 401, "stale_time");
    }
    /* 9. the three hex fields, and the HMAC over the canonical string */
    if (!hex_field(r->nonce, nce, 16) || !hex_field(r->body, want, 32) ||
        !hex_field(r->sig, sig, 32)) return refuse(v, 401, "bad_signature");
    if (r->content_len == 0 && !orb_ct_eq(want, SHA256_EMPTY, 32))
        return refuse(v, 401, "bad_signature");
    sign_of(a->callers[i].secret, r->method_str ? r->method_str : "", target, r->body, r->time,
            r->nonce, r->boot, r->caller, got);
    if (!orb_ct_eq(got, sig, 32)) return refuse(v, 401, "bad_signature");
    /* 9b. BF §12: paired under the owner the orb has now. Checked after the signature, so only
     * the record's own holder learns why, and before the nonce, so a refused request spends none. */
    if (a->callers[i].epoch != a->epoch) return refuse(v, 401, "paired_before_owner_change");
    /* 10. may this caller do this thing (§6's rights) */
    if (!orb_auth_may(&a->callers[i], v->cls)) return refuse(v, 403, "forbidden");
    /* 10b. the knob's one global bucket, in front of everything it could cost (§7) */
    if (knob && !orb_auth_knob_take(a, kms)) return refuse(v, 429, "slow_down");
    /* 11. once, and only once: recorded after the signature held, so garbage cannot
     * fill the store — and in this caller's own store (F17, nonce_take) */
    {
        const char *no = nonce_take(a, i, nce, t, r->now);
        if (no) return refuse(v, orb_auth_status_of(no), no);
    }
    /* 12. the body is the handler's problem now, and the hash is the handler's guard */
    v->status = 0;
    v->caller = i;
    a->callers[i].last_use = clamp_u32(r->now);
    if (r->content_len > 0) {
        v->body_armed = true;
        memcpy(v->body_want, want, sizeof want);
    }
}

/* ---- §8's refusal body, and the little JSON writer every answer here uses ---------- */

typedef struct {
    char  *p;
    size_t n, cap;
    bool   over;
} sb_t;

static void sb_text(sb_t *b, const char *s, size_t n)
{
    if (b->over || b->n + n >= b->cap) { b->over = true; return; }
    memcpy(b->p + b->n, s, n);
    b->n += n;
}

static void sb_str(sb_t *b, const char *s) { sb_text(b, s, strlen(s)); }

static void sb_ch(sb_t *b, char c) { sb_text(b, &c, 1); }

static void sb_hex(sb_t *b, const uint8_t *in, size_t n)
{
    static const char HEX[] = "0123456789abcdef";
    size_t i;
    for (i = 0; i < n; i++) {
        sb_ch(b, HEX[in[i] >> 4]);
        sb_ch(b, HEX[in[i] & 15u]);
    }
}

/* Decimal, no printf dialect to lean on: the epochs are the only numbers these answers
 * carry and they never exceed a uint32, but a caller's X-Orb-Time can. */
static void sb_num(sb_t *b, int64_t v)
{
    char d[24];
    int i = 0;
    if (v < 0) { sb_ch(b, '-'); v = -v; }
    do {
        d[i++] = (char)('0' + (int)(v % 10));
        v /= 10;
    } while (i < (int)sizeof d && v);
    while (i > 0) sb_ch(b, d[--i]);
}

static int sb_done(sb_t *b)
{
    if (b->over) { b->p[0] = 0; return 0; }
    b->p[b->n] = 0;
    return (int)b->n;
}

/* F16: where the setup hotspot's page lives. Built here rather than in orb_net so the host suite
 * pins the exact bytes the captive probes and the portal verdict send. */
int orb_auth_portal_url(const char *ap_ip, unsigned port, char *out, size_t cap)
{
    sb_t b;
    if (!out || cap == 0) return 0;
    out[0] = 0;
    if (!ap_ip || !*ap_ip || port == 0) return 0;
    b.p = out;
    b.n = 0;
    b.cap = cap;
    b.over = false;
    sb_str(&b, "http://");
    sb_str(&b, ap_ip);
    if (port != 80) { sb_ch(&b, ':'); sb_num(&b, (int64_t)port); }
    sb_ch(&b, '/');
    return sb_done(&b);
}

int orb_auth_refusal_json(const orb_auth_t *a, const char *code, int64_t now, char *out, size_t cap)
{
    const char *text = orb_auth_sentence(code);
    sb_t b;
    if (!out || cap == 0 || !text) { if (out && cap) out[0] = 0; return 0; }
    b.p = out;
    b.n = 0;
    b.cap = cap;
    b.over = false;
    sb_str(&b, "{\"error\":\"");
    sb_str(&b, text);
    sb_str(&b, "\",\"code\":\"");
    sb_str(&b, code);
    sb_str(&b, "\"");
    /* The two refusals that say anything about the orb say it on purpose: the epoch is already
     * public in status, and so is the boot id (§4's re-sync). */
    if (strcmp(code, "stale_time") == 0 || strcmp(code, "stale_boot") == 0) {
        char boot[33];
        sb_str(&b, ",\"epoch\":");
        sb_num(&b, now);
        sb_str(&b, ",\"boot\":\"");
        orb_hex_encode(a->boot, 16, boot);
        sb_str(&b, boot);
        sb_ch(&b, '"');
    }
    sb_ch(&b, '}');
    return sb_done(&b);
}

/* A route's refusal, in the same shape, at the status the code's row gives. */
static int deny(const orb_auth_t *a, int64_t now, const char *code, char *out, size_t cap)
{
    orb_auth_refusal_json(a, code, now, out, cap);
    return orb_auth_status_of(code);
}

/* A body route's front door: JSON or nothing, and never more than a control body's worth. */
static const char *body_pre(bool json_ct, size_t n)
{
    if (!json_ct) return "json_only";
    if (n > ORB_AUTH_BODY_MAX) return "too_large";
    if (n == 0) return "bad_request";
    return NULL;
}

/* Eight callers, and not one more: the same answer at either door (§2). */
static int cap_hit(orb_auth_t *a, int64_t now, char *out, size_t cap)
{
    if (count_callers(a) >= ORB_AUTH_MAX_CALLERS) return deny(a, now, "full", out, cap);
    return 0;
}

/* ---- the body parsers: one flat object, exactly the keys the route names ----------- */

#define FLD_MAX   4
#define ARR_MAX   6
#define ARR_EL   16       /* a scope name fits; anything longer is refused by the compare */

typedef struct {
    uint8_t type;                                  /* the ORB_JSON_* event, 0 = the key was absent */
    uint8_t trunc;                                 /* its key or its value was cut: a refusal */
    uint8_t na;                                    /* ARR: the number of string elements */
    double  num;
    char    s[ORB_JSON_STR_MAX + 1];
    char    a[ARR_MAX][ARR_EL];                    /* ARR: the elements */
} fld_t;

/* Pulls one flat object whose members are exactly `keys` — each once, no extras, nothing
 * nested the route did not ask for. False is the route's 400 bad_request. A truncated key or
 * value counts as malformed rather than as a shorter one (orb_json.h). */
/* body_scan with the first nreq keys required and the rest optional (absent: type 0). */
static bool body_scan_opt(const char *body, size_t n, const char *const *keys, int nk, int nreq,
                          fld_t *f)
{
    orb_json_t j;
    orb_json_tok_t t;
    int i;

    for (i = 0; i < nk; i++) memset(&f[i], 0, sizeof f[i]);
    orb_json_begin(&j, body, n);
    if (orb_json_next(&j, &t) != ORB_JSON_OBJ || t.depth != 0) return false;
    for (;;) {
        const int32_t r = orb_json_next(&j, &t);
        int idx = -1;
        if (r == ORB_JSON_OBJ_END) break;
        if (r == ORB_JSON_ERROR || r == ORB_JSON_ARR_END || r == ORB_JSON_END) return false;
        for (i = 0; i < nk; i++) if (strcmp(t.key, keys[i]) == 0) { idx = i; break; }
        if (idx < 0 || f[idx].type != 0) return false;      /* unknown, or the same key twice */
        f[idx].type = (uint8_t)r;
        f[idx].trunc = (uint8_t)(t.key_trunc | t.str_trunc);
        f[idx].num = t.num;
        if (r == ORB_JSON_STR) memcpy(f[idx].s, t.str, sizeof f[idx].s);
        if (r == ORB_JSON_OBJ) {
            if (orb_json_skip(&j) == ORB_JSON_ERROR) return false;
        }
        if (r == ORB_JSON_ARR) {
            for (;;) {
                const int32_t e = orb_json_next(&j, &t);
                if (e == ORB_JSON_ARR_END) break;
                if (e != ORB_JSON_STR || f[idx].na >= ARR_MAX) return false;
                if (t.str_trunc || strlen(t.str) >= ARR_EL) f[idx].trunc = 1;
                memcpy(f[idx].a[f[idx].na], t.str, ARR_EL - 1);
                f[idx].a[f[idx].na][ARR_EL - 1] = 0;
                f[idx].na++;
            }
        }
    }
    if (orb_json_next(&j, &t) != ORB_JSON_END) return false;         /* anything after the } */
    for (i = 0; i < nreq; i++) if (f[i].type == 0) return false;     /* a key nobody sent */
    return true;
}

static bool body_scan(const char *body, size_t n, const char *const *keys, int nk, fld_t *f)
{
    return body_scan_opt(body, n, keys, nk, nk, f);
}

/* An object with nothing in it, which is what /api/v1/pair/invite's body has to be (§2.1): no
 * keys, no extras, nothing after the braces. Read straight rather than through body_scan because
 * the route names no key, and a scan with an empty key list is how a parser starts lying. */
static bool body_is_empty_obj(const char *body, size_t n)
{
    orb_json_t j;
    orb_json_tok_t t;

    orb_json_begin(&j, body, n);
    if (orb_json_next(&j, &t) != ORB_JSON_OBJ || t.depth != 0) return false;
    if (orb_json_next(&j, &t) != ORB_JSON_OBJ_END) return false;
    if (orb_json_next(&j, &t) != ORB_JSON_END) return false;
    return true;
}

/* A fixed answer, in the caller's buffer: 200, or 413 when it does not fit. */
static int say(const char *s, char *out, size_t cap)
{
    const size_t n = strlen(s);
    if (n + 1 > cap) { out[0] = 0; return 413; }
    memcpy(out, s, n + 1);
    return 200;
}

/* ---- §3: the pairing state machine, one at a time --------------------------------- */

enum { P_NONE = 0, P_BEGIN = 1, P_CONFIRM = 2, P_PAIRED = 3, P_ENDED = 4 };

/* §3 step 5 in one place, because §2.2's invited reveal has to make exactly the record the
 * knob's yes makes. Defined below, beside the derivation it uses. */
static int pair_make_caller(orb_auth_t *a, int64_t now);

static void pair_prune(orb_auth_t *a, int64_t now)
{
    bool dead = false;
    /* Every `now` in this section is the monotonic millisecond clock, which is what the caller
     * has to hand out; §8's X-Orb-Time is the wall clock in seconds and never comes here. */
    switch (a->p_st) {
    case P_BEGIN:
        dead = now - a->p_begin > (int64_t)ORB_AUTH_REVEAL_S * 1000;
        break;
    case P_CONFIRM:
        dead = now - a->p_begin > (int64_t)ORB_AUTH_PAIR_TTL_S * 1000;
        break;
    case P_PAIRED:
    case P_ENDED:
        dead = now - a->p_answer > (int64_t)ORB_AUTH_PAIRED_KEEP_S * 1000;
        break;
    default: break;
    }
    if (dead) pair_drop(a);
}

static int kind_of_name(const char *s)
{
    if (strcmp(s, "manager") == 0) return ORB_KIND_MANAGER;
    if (strcmp(s, "phone") == 0)   return ORB_KIND_PHONE;
    if (strcmp(s, "sdk") == 0)     return ORB_KIND_SDK;
    if (strcmp(s, "key") == 0)     return ORB_KIND_KEY;
    return 0;
}

/* The six digits both screens show (§3 step 3): the first four bytes of
 * SHA-256(label || pkC || pkO) as a big-endian uint32, mod 1 000 000. */
static void code_of(const uint8_t pkc[32], const uint8_t pko[32], char out[7])
{
    uint8_t h[32];
    orb_sha256_ctx c;
    uint32_t v;
    int i;
    orb_sha256_init(&c);
    orb_sha256_update(&c, CODE_LABEL, 11);
    orb_sha256_update(&c, pkc, 32);
    orb_sha256_update(&c, pko, 32);
    orb_sha256_final(&c, h);
    v = (((uint32_t)h[0] << 24) | ((uint32_t)h[1] << 16) | ((uint32_t)h[2] << 8) | (uint32_t)h[3])
        % 1000000u;
    for (i = 5; i >= 0; i--) { out[i] = (char)('0' + (int)(v % 10u)); v /= 10u; }
    out[6] = 0;
}

int orb_auth_pair_begin(orb_auth_t *a, bool json_ct, const char *body, size_t n,
                        int64_t now, char *out, size_t cap)
{
    /* v1.9.8: "device" is optional — "phone", "computer" or "device" (unknown), and only for
     * kind phone, the page's own pairing; anything else is a bad request, like any field. */
    static const char *const KEYS[] = { "name", "kind", "commit", "device" };
    fld_t f[4];
    const char *bad = body_pre(json_ct, n);
    int kind, rc;
    uint8_t dev = ORB_DEV_UNKNOWN;
    uint8_t commit[32];
    sb_t b;

    if (!out || cap == 0) return 500;
    if (bad) return deny(a, now, bad, out, cap);
    if (!body_scan_opt(body, n, KEYS, 4, 3, f)) return deny(a, now, "bad_request", out, cap);
    if (f[0].type != ORB_JSON_STR || f[0].trunc || !name_ok(f[0].s, strlen(f[0].s)))
        return deny(a, now, "bad_request", out, cap);
    kind = (f[1].type == ORB_JSON_STR && !f[1].trunc) ? kind_of_name(f[1].s) : 0;
    if (kind == 0 || kind == ORB_KIND_KEY) return deny(a, now, "bad_request", out, cap);
    if (f[3].type != 0) {
        if (kind != ORB_KIND_PHONE || f[3].type != ORB_JSON_STR || f[3].trunc)
            return deny(a, now, "bad_request", out, cap);
        if (strcmp(f[3].s, "phone") == 0)         dev = ORB_DEV_PHONE;
        else if (strcmp(f[3].s, "computer") == 0) dev = ORB_DEV_COMPUTER;
        else if (strcmp(f[3].s, "device") != 0)   return deny(a, now, "bad_request", out, cap);
    }
    if (f[2].type != ORB_JSON_STR || !hex_field(f[2].s, commit, sizeof commit))
        return deny(a, now, "bad_request", out, cap);
    pair_prune(a, now);
    rc = cap_hit(a, now, out, cap);                       /* §2's eight, and a spent orb */
    if (rc) return rc;
    reset_prune(a, now);                                  /* K2b §3.1: one card at a time */
    if (a->r_st != ORB_RESET_NONE) return deny(a, now, "card_busy", out, cap);
    if (a->ext_card) return deny(a, now, "card_busy", out, cap);   /* ki-1: K1's confirm card */
    if (a->p_st != P_NONE) return deny(a, now, "pairing_busy", out, cap);
    if (!a->rng) return deny(a, now, "bad_request", out, cap);
    a->rng(a->p_id, 8);
    a->rng(a->p_sko, 32);                     /* this pairing's own key, and no other's */
    orb_x25519_base(a->p_pko, a->p_sko);
    memcpy(a->p_commit, commit, 32);
    memcpy(a->p_name, f[0].s, strlen(f[0].s));
    a->p_kind = (uint8_t)kind;
    a->p_dev = dev;
    a->p_begin = now;
    a->p_st = P_BEGIN;
    b.p = out; b.n = 0; b.cap = cap; b.over = false;
    sb_str(&b, "{\"pair\":\"");
    sb_hex(&b, a->p_id, 8);
    sb_str(&b, "\",\"orb_pub\":\"");
    sb_hex(&b, a->p_pko, 32);
    sb_str(&b, "\",\"expires\":");
    sb_num(&b, ORB_AUTH_PAIR_TTL_S);
    sb_ch(&b, '}');
    if (sb_done(&b) == 0) return 413;
    return 200;
}

int orb_auth_pair_reveal(orb_auth_t *a, bool json_ct, const char *body, size_t n,
                         int64_t now, char *out, size_t cap)
{
    static const char *const KEYS[] = { "pair", "pub", "proof" };
    static const char LABEL_INVITE[] = INVITE_LABEL;
    fld_t f[3];
    const char *bad = body_pre(json_ct, n);
    uint8_t pid[8], pkc[32], h[32], proof[32], want[32];
    orb_hmac_ctx hm;
    sb_t b;

    if (!out || cap == 0) return 500;
    if (bad) return deny(a, now, bad, out, cap);
    /* wm-design §2.2: `proof` is optional, and it is the only change to K2's reveal. A field that
     * is there and malformed is this route's bad request, before any of the state is read. */
    if (!body_scan_opt(body, n, KEYS, 3, 2, f)) return deny(a, now, "bad_request", out, cap);
    if (f[0].type != ORB_JSON_STR || !hex_field(f[0].s, pid, 8))
        return deny(a, now, "bad_request", out, cap);
    if (f[1].type != ORB_JSON_STR || !hex_field(f[1].s, pkc, sizeof pkc))
        return deny(a, now, "bad_request", out, cap);
    if (f[2].type != 0 && (f[2].type != ORB_JSON_STR || f[2].trunc ||
                           !hex_field(f[2].s, proof, sizeof proof)))
        return deny(a, now, "bad_request", out, cap);
    pair_prune(a, now);
    if (a->p_st != P_BEGIN || memcmp(a->p_id, pid, 8) != 0)
        return deny(a, now, "no_pairing", out, cap);
    orb_sha256(pkc, sizeof pkc, h);
    if (!orb_ct_eq(h, a->p_commit, sizeof h)) {           /* the key is not the one committed */
        pair_drop(a);
        return deny(a, now, "bad_commit", out, cap);
    }
    orb_wipe(a->p_commit, sizeof a->p_commit);            /* spent: it has just been checked */
    orb_x25519(a->p_shared, a->p_sko, pkc);
    orb_wipe(a->p_sko, sizeof a->p_sko);                  /* the private key never outlives this */
    if (orb_is_zero32(a->p_shared)) {                     /* a low-order key (§1) */
        pair_drop(a);
        return deny(a, now, "bad_key", out, cap);
    }
    memcpy(a->p_pkc, pkc, sizeof pkc);
    if (f[2].type == 0) {                                 /* K2's own reveal, exactly as before */
        code_of(pkc, a->p_pko, a->p_code);
        a->p_st = P_CONFIRM;
        return say("{\"state\":\"confirm\"}", out, cap);  /* never the code: it is on the glass */
    }

    /* ---- the invited reveal, in §2.2's order: the pairing's own answers first, then the
     * invite's, then the one thing the invite is for. Nothing here touches the glass: the proof
     * IS the confirmation (§1's owner ruling). ---- */
    invite_prune(a, now);
    if (a->i_st != ORB_INVITE_LIVE) {                     /* none, expired, cancelled, replaced,
                                                          * used, or burned: all the same answer,
                                                          * and the pairing goes with it */
        pair_drop(a);
        return deny(a, now, "no_invite", out, cap);
    }
    if (count_callers(a) >= ORB_AUTH_MAX_CALLERS) {       /* §8: the list is full, which is not the
                                                          * invite's doing: it stays live */
        pair_drop(a);
        return deny(a, now, "full", out, cap);
    }
    /* The proof is over everything that matters and nothing else: the invite, this pairing's id,
     * both public keys, and the name as begin carried it — the name is in it because the name is
     * what a human is being asked to trust. */
    orb_hmac_init(&hm, a->i_key, sizeof a->i_key);
    orb_hmac_update(&hm, LABEL_INVITE, sizeof LABEL_INVITE - 1);
    orb_hmac_update(&hm, a->p_id, 8);
    orb_hmac_update(&hm, a->p_pkc, 32);
    orb_hmac_update(&hm, a->p_pko, 32);
    orb_hmac_update(&hm, a->p_name, strlen(a->p_name));
    orb_hmac_final(&hm, want);
    if (!orb_ct_eq(want, proof, sizeof want)) {
        orb_wipe(want, sizeof want);
        invite_drop(a);                 /* one guess per invite, §2.2: gone, and a correct proof
                                         * after this is the branch above, 410 */
        pair_drop(a);
        return deny(a, now, "bad_proof", out, cap);
    }
    orb_wipe(want, sizeof want);
    if (pair_make_caller(a, now) < 0) {       /* the cap race after the check above, or no rng */
        pair_drop(a);
        return deny(a, now, "full", out, cap);
    }
    /* Whole fields, both: neither of these is wiped before the next one overwrites
     * it, and a strlen copy would leave the previous name's tail in the new one. */
    memcpy(a->i_name, a->p_name, sizeof a->i_name);       /* wait gets the name it is waiting for */
    a->i_st = ORB_INVITE_USED;
    a->i_used_at = now;
    orb_wipe(a->i_key, sizeof a->i_key);
    memcpy(a->n_name, a->p_name, sizeof a->n_name);
    a->n_up = true;                                       /* §3.2: the glass's one-line note */
    b.p = out; b.n = 0; b.cap = cap; b.over = false;
    sb_str(&b, "{\"state\":\"paired\",\"id\":\"");
    sb_hex(&b, a->p_cid, 8);
    sb_str(&b, "\"}");
    if (sb_done(&b) == 0) return 413;
    return 200;
}

int orb_auth_pair_wait(orb_auth_t *a, bool json_ct, const char *body, size_t n,
                       int64_t now, char *out, size_t cap)
{
    static const char *const KEYS[] = { "pair" };
    fld_t f[1];
    const char *bad = body_pre(json_ct, n);
    uint8_t pid[8];
    sb_t b;

    if (!out || cap == 0) return 500;
    if (bad) return deny(a, now, bad, out, cap);
    if (!body_scan(body, n, KEYS, 1, f)) return deny(a, now, "bad_request", out, cap);
    if (f[0].type != ORB_JSON_STR || !hex_field(f[0].s, pid, 8))
        return deny(a, now, "bad_request", out, cap);
    pair_prune(a, now);
    if (a->p_st == P_NONE || memcmp(a->p_id, pid, 8) != 0)
        return deny(a, now, "no_pairing", out, cap);
    if (a->p_st == P_BEGIN)                               /* revealed is when the glass lights up */
        return deny(a, now, "no_pairing", out, cap);
    if (a->p_st == P_ENDED) {                             /* the race of §3 step 4: 410 full */
        orb_auth_refusal_json(a, a->p_end[0] ? a->p_end : "no_pairing", now, out, cap);
        return 410;
    }
    if (a->p_st == P_PAIRED) {
        b.p = out; b.n = 0; b.cap = cap; b.over = false;
        sb_str(&b, "{\"state\":\"paired\",\"id\":\"");
        sb_hex(&b, a->p_cid, 8);
        sb_str(&b, "\"}");
        if (sb_done(&b) == 0) return 413;
        return 200;
    }
    return say("{\"state\":\"confirm\"}", out, cap);
}

/* §2/§6: what a paired caller may ask for. A person's rights come from its kind, so the scope
 * bits only ever gate a key — but they are set to what that kind could mint, so §5's subset
 * rule has something to bite on: since K2b a person is a person, `apps` included. */
static uint8_t person_scopes(uint8_t kind)
{
    (void)kind;
    return (uint8_t)(ORB_SCOPE_READ | ORB_SCOPE_SETTINGS | ORB_SCOPE_THEMES |
                     ORB_SCOPE_APPS | ORB_SCOPE_CONTROL);
}

/* §3 step 5's derivation, in one place so the pairing and the suite cannot drift apart. */
static void pair_secret(const uint8_t shared[32], const uint8_t pkc[32], const uint8_t pko[32],
                        uint8_t out[32])
{
    orb_sha256_ctx c;
    orb_sha256_init(&c);
    orb_sha256_update(&c, PAIR_LABEL, 11);
    orb_sha256_update(&c, shared, 32);
    orb_sha256_update(&c, pkc, 32);
    orb_sha256_update(&c, pko, 32);
    orb_sha256_final(&c, out);
}

/* §3 step 5, the one place a pairing becomes a caller record — kind, device, person scopes, the
 * derived secret, the epoch it was paired under — so that an invited pairing (§2.2) can never
 * make a different caller from the one a press on the glass makes. -1 when the list had no room,
 * or when there is no rng to give the record an id: the caller answers that with its own full. */
static int pair_make_caller(orb_auth_t *a, int64_t now)
{
    uint8_t sec[32];
    int slot;

    pair_secret(a->p_shared, a->p_pkc, a->p_pko, sec);
    slot = new_caller(a, a->p_kind, 0, person_scopes(a->p_kind), a->p_name,
                      strlen(a->p_name), now, sec);
    orb_wipe(sec, sizeof sec);
    if (slot < 0) return -1;
    a->callers[slot].dev = a->p_dev;          /* new_caller has set dirty: saved with it */
    memcpy(a->p_cid, a->callers[slot].id, 8);
    a->p_st = P_PAIRED;
    a->p_answer = now;
    orb_wipe(a->p_shared, 32);
    orb_wipe(a->p_pkc, 32);
    orb_wipe(a->p_pko, 32);
    return slot;
}

bool orb_auth_pair_on_glass(orb_auth_t *a, int64_t now, char code[7],
                            char name[ORB_AUTH_NAME_MAX + 1], uint8_t *kind)
{
    pair_prune(a, now);
    if (a->p_st != P_CONFIRM) return false;
    memcpy(code, a->p_code, 7);
    memcpy(name, a->p_name, sizeof a->p_name);
    if (kind) *kind = a->p_kind;
    return true;
}

void orb_auth_pair_answer(orb_auth_t *a, bool yes, int64_t now)
{
    pair_prune(a, now);
    if (a->p_st != P_CONFIRM) return;                  /* nothing on the glass: nothing to do */
    if (!yes) { pair_drop(a); return; }                /* a turn or a long press cancels (§3) */
    if (count_callers(a) >= ORB_AUTH_MAX_CALLERS) {    /* §3 step 4's race: it ends 410 full */
        a->p_st = P_ENDED;
        a->p_answer = now;
        memcpy(a->p_end, "full\0", 5);                  /* p_id stays: the poll must see the why */
        return;
    }
    if (pair_make_caller(a, now) < 0) pair_drop(a);    /* the same race, one floor down */
}

/* ---- wm-design §2: the one live invite, minted by a paired person ------------------
 *
 * The invite is 16 bytes the orb makes and never says out loud: it hands out the id and the
 * secret wrapped for the caller that asked, and it checks a reveal's proof against the plain
 * bytes. One is live at a time; a mint replaces whatever is there; it dies with the pairing view
 * behind it, with the clock, or with the caller that minted it. */

/* §2.1's mask, cut to what an invite is: SHA-256(label ‖ the minter's secret ‖ the invite id's
 * 16 ASCII hex ‖ this request's 32 ASCII hex nonce)'s first 16 bytes, XORed with the invite. The
 * same construction as keys_create for the same reason: one request, one caller, and a blob
 * captured off the wire is nothing without its owner's list. */
static void invite_wrap(orb_auth_t *a, int caller, const char *nonce_hex,
                        const uint8_t invite[16], uint8_t out[16])
{
    static const char LABEL_WRAP[] = WRAP_LABEL;
    orb_sha256_ctx c;
    uint8_t ks[32];
    char idhex[17];
    int i;

    orb_hex_encode(a->i_id, 8, idhex);
    orb_sha256_init(&c);
    orb_sha256_update(&c, LABEL_WRAP, 11);
    orb_sha256_update(&c, a->callers[caller].secret, 32);
    orb_sha256_update(&c, idhex, 16);
    orb_sha256_update(&c, (const uint8_t *)nonce_hex, 32);
    orb_sha256_final(&c, ks);
    for (i = 0; i < 16; i++) out[i] = (uint8_t)(invite[i] ^ ks[i]);
    orb_wipe(ks, sizeof ks);
    orb_wipe(idhex, sizeof idhex);
}

int orb_auth_invite_mint(orb_auth_t *a, int caller, const char *nonce_hex, bool json_ct,
                         const char *body, size_t n, int64_t now, char *out, size_t cap)
{
    const char *bad = body_pre(json_ct, n);
    uint8_t nonce[16], inv[16], wrapped[16];
    sb_t b;

    if (!out || cap == 0) return 500;
    if (bad) return deny(a, now, bad, out, cap);
    /* The nonce is the wrap's second ingredient, so a malformed one is a bad request before
     * anything is looked at — keys_create's rule, for the same reason. */
    if (!hex_field(nonce_hex, nonce, sizeof nonce)) return deny(a, now, "bad_request", out, cap);
    /* §2.1: any paired person — manager, phone or sdk — and not a rotating key. Orb Manager's
     * hosted page mints through the hub's own pairing, which is a manager, so the settings page's
     * own manager is a minter like any other. The class has already said this at the door;
     * saying it here too is what makes the answer true whichever way it came. */
    if (caller < 0 || caller >= ORB_AUTH_MAX_CALLERS || !a->callers[caller].used ||
        a->callers[caller].kind == ORB_KIND_KEY) return deny(a, now, "forbidden", out, cap);
    if (!body_is_empty_obj(body, n)) return deny(a, now, "bad_request", out, cap);
    if (!a->rng) return deny(a, now, "bad_request", out, cap);
    invite_prune(a, now);
    invite_drop(a);                             /* §2.1: one at a time, so what was live — the
                                                 * glass's included — is dead from this moment */
    a->rng(a->i_id, 8);
    a->rng(inv, 16);
    memcpy(a->i_key, inv, sizeof a->i_key);
    memcpy(a->i_owner, a->callers[caller].id, sizeof a->i_owner);
    a->i_glass = false;
    a->i_begin = now;
    a->i_st = ORB_INVITE_LIVE;                  /* never dirty: an invite is not in the blob */
    invite_wrap(a, caller, nonce_hex, inv, wrapped);
    orb_wipe(inv, sizeof inv);

    b.p = out; b.n = 0; b.cap = cap; b.over = false;
    sb_str(&b, "{\"id\":\"");
    sb_hex(&b, a->i_id, 8);
    sb_str(&b, "\",\"wrapped\":\"");
    sb_hex(&b, wrapped, 16);
    sb_str(&b, "\",\"expires\":");
    sb_num(&b, ORB_AUTH_INVITE_TTL_S);
    sb_ch(&b, '}');
    orb_wipe(wrapped, sizeof wrapped);
    if (sb_done(&b) == 0) {                     /* it was never said: nobody can redeem it */
        invite_drop(a);
        return 413;
    }
    return 200;
}

/* The id the caller asks about, against the invite's own id and its minter's — by id, never by
 * list index, because a slot is reused by the next pairing and an id is not (§2.1). Anything that
 * is not this caller's invite is one answer from the outside: unknown, replaced, someone else's,
 * the glass's, and whatever the clock took are indistinguishable from a cancel, which is how it
 * should be. */
static int invite_own(orb_auth_t *a, int caller, const uint8_t id[8])
{
    if (memcmp(a->i_id, id, sizeof a->i_id) != 0) return 0;
    if (memcmp(a->i_owner, a->callers[caller].id, sizeof a->i_owner) != 0) return 0;
    return 1;
}

static void json_name(sb_t *b, const char *s);           /* §9's escaper, defined with the list */

int orb_auth_invite_wait(orb_auth_t *a, int caller, bool json_ct, const char *body, size_t n,
                         int64_t now, char *out, size_t cap)
{
    static const char *const KEYS[] = { "id" };
    fld_t f[1];
    const char *bad = body_pre(json_ct, n);
    uint8_t id[8];
    sb_t b;

    if (!out || cap == 0) return 500;
    if (bad) return deny(a, now, bad, out, cap);
    if (caller < 0 || caller >= ORB_AUTH_MAX_CALLERS || !a->callers[caller].used ||
        a->callers[caller].kind == ORB_KIND_KEY) return deny(a, now, "forbidden", out, cap);
    if (!body_scan(body, n, KEYS, 1, f)) return deny(a, now, "bad_request", out, cap);
    if (f[0].type != ORB_JSON_STR || f[0].trunc || strlen(f[0].s) != 16 ||
        !hex_field(f[0].s, id, sizeof id)) return deny(a, now, "bad_request", out, cap);
    invite_prune(a, now);
    if (a->i_st == ORB_INVITE_NONE || !invite_own(a, caller, id))
        return deny(a, now, "no_invite", out, cap);
    if (a->i_st == ORB_INVITE_USED) {           /* it worked, and here is who it worked for */
        b.p = out; b.n = 0; b.cap = cap; b.over = false;
        sb_str(&b, "{\"state\":\"used\",\"name\":\"");
        json_name(&b, a->i_name);
        sb_str(&b, "\"}");
        if (sb_done(&b) == 0) return 413;
        return 200;
    }
    return say("{\"state\":\"waiting\"}", out, cap);
}

int orb_auth_invite_cancel(orb_auth_t *a, int caller, bool json_ct, const char *body, size_t n,
                           int64_t now, char *out, size_t cap)
{
    static const char *const KEYS[] = { "id" };
    fld_t f[1];
    const char *bad = body_pre(json_ct, n);
    uint8_t id[8];

    if (!out || cap == 0) return 500;
    if (bad) return deny(a, now, bad, out, cap);
    if (caller < 0 || caller >= ORB_AUTH_MAX_CALLERS || !a->callers[caller].used ||
        a->callers[caller].kind == ORB_KIND_KEY) return deny(a, now, "forbidden", out, cap);
    if (!body_scan(body, n, KEYS, 1, f)) return deny(a, now, "bad_request", out, cap);
    if (f[0].type != ORB_JSON_STR || f[0].trunc || strlen(f[0].s) != 16 ||
        !hex_field(f[0].s, id, sizeof id)) return deny(a, now, "bad_request", out, cap);
    invite_prune(a, now);
    /* Only a live one, and only this caller's. A used invite is not a thing to take back: the
     * pairing it let happen happened. */
    if (a->i_st != ORB_INVITE_LIVE || !invite_own(a, caller, id))
        return deny(a, now, "no_invite", out, cap);
    invite_drop(a);
    return say("{\"state\":\"cancelled\"}", out, cap);
}

bool orb_auth_invite_glass(orb_auth_t *a, int64_t now, char hex[33])
{
    uint8_t inv[16];

    if (!hex || !a->rng) return false;
    invite_prune(a, now);
    invite_drop(a);                             /* one at a time, whoever minted it (§2.3) */
    a->rng(a->i_id, 8);
    a->rng(inv, 16);
    memcpy(a->i_key, inv, sizeof a->i_key);
    memset(a->i_owner, 0, sizeof a->i_owner);   /* nobody's: no caller may wait or cancel this one */
    a->i_glass = true;
    a->i_begin = now;
    a->i_st = ORB_INVITE_LIVE;
    orb_hex_encode(inv, 16, hex);               /* on the glass, into its QR, and nowhere else */
    orb_wipe(inv, sizeof inv);
    return true;
}

bool orb_auth_invite_glass_live(orb_auth_t *a, int64_t now)
{
    invite_prune(a, now);
    return a->i_st == ORB_INVITE_LIVE && a->i_glass;
}

void orb_auth_invite_glass_cancel(orb_auth_t *a)
{
    if (a->i_glass) invite_drop(a);             /* a caller's invite is that caller's business */
}

bool orb_auth_paired_note_take(orb_auth_t *a, char name[ORB_AUTH_NAME_MAX + 1])
{
    if (!a->n_up) return false;
    memcpy(name, a->n_name, sizeof a->n_name);
    a->n_up = false;
    memset(a->n_name, 0, sizeof a->n_name);
    return true;
}

/* ---- K2b §3.2: the factory reset card, one at a time ----------------------------- */

static int reset_id_body(orb_auth_t *a, int caller, bool json_ct, const char *body, size_t n,
                         int64_t now, char *out, size_t cap, uint8_t id[8])
{
    static const char *const KEYS[] = { "reset" };
    fld_t f[1];
    const char *bad = body_pre(json_ct, n);

    if (!out || cap == 0) return 500;
    if (bad) return deny(a, now, bad, out, cap);
    if (caller < 0 || caller >= ORB_AUTH_MAX_CALLERS || !a->callers[caller].used)
        return deny(a, now, "forbidden", out, cap);
    if (a->callers[caller].kind == ORB_KIND_KEY) return deny(a, now, "forbidden", out, cap);
    if (!body_scan(body, n, KEYS, 1, f)) return deny(a, now, "bad_request", out, cap);
    if (f[0].type != ORB_JSON_STR || f[0].trunc || strlen(f[0].s) != 16 ||
        !hex_field(f[0].s, id, 8)) return deny(a, now, "bad_request", out, cap);
    reset_prune(a, now);
    if (a->r_st == ORB_RESET_NONE || memcmp(a->r_cid, a->callers[caller].id, 8) != 0 ||
        !orb_ct_eq(a->r_id, id, 8)) return deny(a, now, "no_reset", out, cap);
    return 0;
}

int orb_auth_reset_request(orb_auth_t *a, int caller, bool json_ct, const char *body, size_t n,
                           int64_t now, char *out, size_t cap)
{
    static const char *const KEYS[] = { "confirm" };
    fld_t f[1];
    const char *bad = body_pre(json_ct, n);
    orb_caller_t *c;
    sb_t b;

    if (!out || cap == 0) return 500;
    if (bad) return deny(a, now, bad, out, cap);
    if (caller < 0 || caller >= ORB_AUTH_MAX_CALLERS || !a->callers[caller].used)
        return deny(a, now, "forbidden", out, cap);
    c = &a->callers[caller];
    if (c->kind == ORB_KIND_KEY) return deny(a, now, "forbidden", out, cap);
    if (!body_scan(body, n, KEYS, 1, f)) return deny(a, now, "bad_request", out, cap);
    if (f[0].type != ORB_JSON_STR || f[0].trunc || strcmp(f[0].s, "ALL") != 0)
        return deny(a, now, "bad_request", out, cap);
    reset_prune(a, now);
    pair_prune(a, now);
    if (a->r_st != ORB_RESET_NONE || a->p_st == P_BEGIN || a->p_st == P_CONFIRM || a->ext_card)
        return deny(a, now, "card_busy", out, cap);
    if (!a->rng) return deny(a, now, "bad_request", out, cap);
    a->rng(a->r_id, 8);
    memcpy(a->r_cid, c->id, 8);                   /* the person, not the slot they sit in */
    memcpy(a->r_name, c->name, sizeof a->r_name);
    a->r_kind = c->kind;
    a->r_begin = now;
    a->r_st = ORB_RESET_WAITING;
    b.p = out; b.n = 0; b.cap = cap; b.over = false;
    sb_str(&b, "{\"state\":\"confirm\",\"reset\":\"");
    sb_hex(&b, a->r_id, 8);
    sb_str(&b, "\",\"expires\":");
    sb_num(&b, ORB_AUTH_RESET_TTL_S);
    sb_ch(&b, '}');
    if (sb_done(&b) == 0) { reset_drop(a); return 413; }
    return 200;
}

int orb_auth_reset_wait(orb_auth_t *a, int caller, bool json_ct, const char *body, size_t n,
                        int64_t now, char *out, size_t cap)
{
    uint8_t id[8];
    const int rc = reset_id_body(a, caller, json_ct, body, n, now, out, cap, id);

    if (rc != 0) return rc;
    if (a->r_st == ORB_RESET_CONFIRMED) return say("{\"state\":\"resetting\"}", out, cap);
    return say("{\"state\":\"confirm\"}", out, cap);
}

int orb_auth_reset_cancel(orb_auth_t *a, int caller, bool json_ct, const char *body, size_t n,
                          int64_t now, char *out, size_t cap)
{
    uint8_t id[8];
    const int rc = reset_id_body(a, caller, json_ct, body, n, now, out, cap, id);

    if (rc != 0) return rc;
    if (a->r_st == ORB_RESET_CONFIRMED) return deny(a, now, "too_late", out, cap);
    reset_drop(a);
    return say("{\"state\":\"cancelled\"}", out, cap);
}

int orb_auth_reset_on_glass(orb_auth_t *a, int64_t now, char name[ORB_AUTH_NAME_MAX + 1],
                            uint8_t *kind)
{
    reset_prune(a, now);
    if (a->r_st == ORB_RESET_NONE) return ORB_RESET_NONE;
    memcpy(name, a->r_name, sizeof a->r_name);
    if (kind) *kind = a->r_kind;
    return (int)a->r_st;
}

bool orb_auth_reset_answer(orb_auth_t *a, bool yes, int64_t now)
{
    reset_prune(a, now);
    if (a->r_st != ORB_RESET_WAITING) return false;      /* none, or already decided */
    if (yes && now - a->r_begin < (int64_t)ORB_AUTH_RESET_ARM_MS)
        return false;                        /* too soon: neither yes nor no (§3.2) */
    if (!yes) { reset_drop(a); return false; }
    a->r_st = ORB_RESET_CONFIRMED;           /* final: the poll answers resetting from here */
    return true;
}

bool orb_auth_card_held(orb_auth_t *a, int64_t now)
{
    if (!a) return false;
    pair_prune(a, now);                     /* the same pruning the two request functions do, */
    reset_prune(a, now);                    /* so an expired card is not held by a stale clock */
    return a->r_st != ORB_RESET_NONE || a->p_st == P_BEGIN || a->p_st == P_CONFIRM;
}

/* The Settings PAIRED page's second press (§9): the record goes, RAM and NVS at once. */
int orb_auth_purge_epoch(orb_auth_t *a)
{
    size_t i;
    int gone = 0;
    if (!a) return 0;
    for (i = 0; i < ORB_AUTH_MAX_CALLERS; i++) {
        orb_caller_t *c = &a->callers[i];
        if (!c->used || c->epoch == a->epoch) continue;
        sess_wipe_caller(a, c->id);                /* its open pages */
        invite_kill_for(a, c->id);                 /* wm-design §2.3: and its invite */
        orb_wipe(&a->replay[i], sizeof a->replay[i]);   /* its nonce store */
        orb_wipe(c, sizeof *c);                    /* id, secret, name: nothing of it is kept */
        gone++;
    }
    if (gone) {
        a->ncallers = count_callers(a);
        a->dirty = 1;
    }
    return gone;
}

bool orb_auth_remove_index(orb_auth_t *a, int i)
{
    if (i < 0 || i >= ORB_AUTH_MAX_CALLERS || !a->callers[i].used) return false;
    sess_wipe_caller(a, a->callers[i].id);          /* page-auth §3.2: its pages go too */
    invite_kill_for(a, a->callers[i].id);           /* wm-design §2.3: and its invite */
    memset(&a->callers[i], 0, sizeof a->callers[i]);
    a->ncallers = count_callers(a);
    a->dirty = 1;
    return true;
}

/* The serial `PAIR <hex name>` of ruling 53: the cable is the proof, so no knob press and no
 * code. The caller hex-decodes the operand, so `bad-hex` is the serial layer's; what is left to
 * refuse here is a name that cannot be stored. Returns NULL and fills both hex strings, or the
 * NAK word. */
const char *orb_auth_cable_pair(orb_auth_t *a, const char *name, int64_t now,
                                char id_hex[17], char secret_hex[65])
{
    int slot;

    if (count_callers(a) >= ORB_AUTH_MAX_CALLERS) return "full";
    if (!name || !name_ok(name, strlen(name))) return "bad-name";
    slot = new_caller(a, ORB_KIND_MANAGER, 0, person_scopes(ORB_KIND_MANAGER), name,
                      strlen(name), now, NULL);
    if (slot < 0) return "full";
    orb_hex_encode(a->callers[slot].id, 8, id_hex);
    orb_hex_encode(a->callers[slot].secret, 32, secret_hex);
    return NULL;
}

/* ---- §5: API keys ----------------------------------------------------------------- */

static const char *const KEY_TYPES[2] = { "signed", "bearer" };
static const char *const SCOPE_NAMES[5] = { "read", "settings", "themes", "apps", "control" };
static const uint8_t SCOPE_BITS[5] = { ORB_SCOPE_READ, ORB_SCOPE_SETTINGS, ORB_SCOPE_THEMES,
                                       ORB_SCOPE_APPS, ORB_SCOPE_CONTROL };

/* A scope list, in §5's order, in a key's answer and in the paired list alike. */
static void json_scopes(sb_t *b, unsigned got)
{
    int i, first = 1;
    for (i = 0; i < 5; i++) {
        if ((got & (unsigned)SCOPE_BITS[i]) == 0u) continue;
        if (!first) sb_ch(b, ',');
        first = 0;
        sb_ch(b, '"');
        sb_str(b, SCOPE_NAMES[i]);
        sb_ch(b, '"');
    }
}

int orb_auth_keys_create(orb_auth_t *a, int creator, const char *nonce_hex, bool json_ct,
                         const char *body, size_t n, int64_t now, char *out, size_t cap)
{
    static const char *const KEYS[] = { "name", "type", "scopes" };
    static const char LABEL_WRAP[] = WRAP_LABEL;
    fld_t f[3];
    const char *bad = body_pre(json_ct, n);
    uint8_t nonce[16], ks[32], wrapped[32], idhex[16];
    unsigned got = 0;
    int type = 0, i, j, slot, rc;
    sb_t b;

    if (!out || cap == 0) return 500;
    if (!ORB_AUTH_KEYS) return deny(a, now, "keys_off", out, cap);   /* v1.9.8: nothing minted */
    if (bad) return deny(a, now, bad, out, cap);
    /* The nonce is the wrap's second ingredient, so a malformed one is a bad request before
     * anything is looked at. */
    if (!hex_field(nonce_hex, nonce, sizeof nonce)) return deny(a, now, "bad_request", out, cap);
    if (creator < 0 || creator >= ORB_AUTH_MAX_CALLERS || !a->callers[creator].used ||
        a->callers[creator].kind == ORB_KIND_KEY) return deny(a, now, "forbidden", out, cap);
    if (!body_scan(body, n, KEYS, 3, f)) return deny(a, now, "bad_request", out, cap);
    if (f[0].type != ORB_JSON_STR || f[0].trunc || !name_ok(f[0].s, strlen(f[0].s)))
        return deny(a, now, "bad_request", out, cap);
    if (f[1].type != ORB_JSON_STR || f[1].trunc) return deny(a, now, "bad_request", out, cap);
    for (i = 0; i < 2; i++) if (str_eq(f[1].s, KEY_TYPES[i])) type = i + 1;
    if (type == 0) return deny(a, now, "bad_request", out, cap);
    if (f[2].type != ORB_JSON_ARR || f[2].na == 0 || f[2].trunc)
        return deny(a, now, "bad_request", out, cap);
    for (i = 0; i < f[2].na; i++) {
        int bit = 0;
        for (j = 0; j < 5; j++) if (strcmp(f[2].a[i], SCOPE_NAMES[j]) == 0) bit = SCOPE_BITS[j];
        if (bit == 0 || (got & (unsigned)bit) != 0)              /* unknown, or a duplicate */
            return deny(a, now, "bad_request", out, cap);
        if ((unsigned)(a->callers[creator].scopes & bit) != (unsigned)bit)
            return deny(a, now, "bad_request", out, cap);        /* §5: never more than the creator */
        got |= (unsigned)bit;
    }
    if (type == ORB_KEY_BEARER && got != ORB_SCOPE_CONTROL)      /* §5: exactly ["control"] */
        return deny(a, now, "bad_request", out, cap);
    rc = cap_hit(a, now, out, cap);
    if (rc) return rc;
    if (!a->rng) return deny(a, now, "bad_request", out, cap);
    slot = new_caller(a, ORB_KIND_KEY, (uint8_t)type, (uint8_t)got, f[0].s, strlen(f[0].s),
                      now, NULL);
    if (slot < 0) return deny(a, now, "full", out, cap);

    /* wrapped = secret XOR SHA-256(label ‖ creator's secret ‖ the new id's 16 ASCII hex ‖
     * this request's 32 ASCII hex nonce): one request, one creator, never re-sent (§5). */
    orb_hex_encode(a->callers[slot].id, 8, (char *)idhex);
    {
        orb_sha256_ctx c;
        orb_sha256_init(&c);
        orb_sha256_update(&c, LABEL_WRAP, 11);
        orb_sha256_update(&c, a->callers[creator].secret, 32);
        orb_sha256_update(&c, idhex, 16);
        orb_sha256_update(&c, (const uint8_t *)nonce_hex, 32);
        orb_sha256_final(&c, ks);
    }
    for (i = 0; i < 32; i++)
        wrapped[i] = (uint8_t)(a->callers[slot].secret[i] ^ ks[i]);
    orb_wipe(ks, sizeof ks);

    b.p = out; b.n = 0; b.cap = cap; b.over = false;
    sb_str(&b, "{\"id\":\"");
    sb_hex(&b, a->callers[slot].id, 8);
    sb_str(&b, "\",\"type\":\"");
    sb_str(&b, KEY_TYPES[type - 1]);
    sb_str(&b, "\",\"scopes\":[");
    json_scopes(&b, got);
    sb_str(&b, "],\"wrapped\":\"");
    sb_hex(&b, wrapped, 32);
    sb_ch(&b, '"');
    sb_ch(&b, '}');
    orb_wipe(wrapped, sizeof wrapped);
    orb_wipe(idhex, sizeof idhex);
    if (sb_done(&b) == 0) return 413;
    return 200;
}

/* ---- §9: the paired list, and taking a name off it --------------------------------- */

static void json_name(sb_t *b, const char *s)
{
    const unsigned char *u = (const unsigned char *)s;
    for (; *u; u++) {
        if (*u == '"' || *u == '\\') sb_ch(b, '\\');
        sb_ch(b, (char)*u);
    }
}

int orb_auth_paired_json(const orb_auth_t *a, int you, char *out, size_t cap)
{
    sb_t b;
    int i, first = 1;

    if (!out || cap == 0) return 500;
    b.p = out; b.n = 0; b.cap = cap; b.over = false;
    sb_str(&b, "{\"max\":");
    sb_num(&b, ORB_AUTH_MAX_CALLERS);
    sb_str(&b, ",\"you\":\"");
    if (you >= 0 && you < ORB_AUTH_MAX_CALLERS && a->callers[you].used)
        sb_hex(&b, a->callers[you].id, 8);
    sb_str(&b, "\",\"callers\":[");
    for (i = 0; i < ORB_AUTH_MAX_CALLERS; i++) {
        const orb_caller_t *c = &a->callers[i];
        if (!c->used) continue;
        if (!first) sb_ch(&b, ',');
        first = 0;
        sb_str(&b, "{\"id\":\"");
        sb_hex(&b, c->id, 8);
        sb_str(&b, "\",\"name\":\"");
        json_name(&b, c->name);
        sb_str(&b, "\",\"kind\":\"");
        sb_str(&b, orb_auth_kind_name(c->kind));
        sb_ch(&b, '"');
        if (c->kind == ORB_KIND_PHONE) {          /* v1.9.8: what it paired from, or "device" */
            sb_str(&b, ",\"device\":\"");
            sb_str(&b, orb_auth_caller_word(c->kind, c->dev));
            sb_ch(&b, '"');
        }
        if (c->kind == ORB_KIND_KEY) {
            sb_str(&b, ",\"type\":\"");
            sb_str(&b, c->type >= 1 && c->type <= 2 ? KEY_TYPES[c->type - 1] : "");
            sb_str(&b, "\",\"scopes\":[");
            json_scopes(&b, c->scopes);
            sb_ch(&b, ']');
        }
        sb_str(&b, ",\"created\":");
        sb_num(&b, (int64_t)c->created);
        sb_str(&b, ",\"last_use\":");
        sb_num(&b, (int64_t)c->last_use);
        sb_ch(&b, '}');
    }
    sb_str(&b, "]}");
    if (sb_done(&b) == 0) return 413;
    return 200;
}

int orb_auth_paired_remove(orb_auth_t *a, bool json_ct, const char *body, size_t n,
                           char *out, size_t cap)
{
    static const char *const KEYS[] = { "id" };
    const int64_t now = 0;              /* none of these refusals says anything about the clock */
    fld_t f[1];
    const char *bad = body_pre(json_ct, n);
    uint8_t id[8];
    int i;
    sb_t b;

    if (!out || cap == 0) return 500;
    if (bad) return deny(a, now, bad, out, cap);
    if (!body_scan(body, n, KEYS, 1, f)) return deny(a, now, "bad_request", out, cap);
    if (f[0].type != ORB_JSON_STR || !hex_field(f[0].s, id, sizeof id))
        return deny(a, now, "bad_request", out, cap);
    i = find_id(a, id);
    if (i < 0) return deny(a, now, "no_such_caller", out, cap);
    sess_wipe_caller(a, id);                        /* page-auth §3.2: its pages go too */
    invite_kill_for(a, id);                         /* wm-design §2.3: and its invite */
    memset(&a->callers[i], 0, sizeof a->callers[i]);
    a->ncallers = count_callers(a);
    a->dirty = 1;
    b.p = out; b.n = 0; b.cap = cap; b.over = false;
    sb_str(&b, "{\"removed\":\"");
    sb_hex(&b, id, 8);
    sb_str(&b, "\"}");
    if (sb_done(&b) == 0) return 413;
    return 200;
}

/* ---- §7: the control bodies, and the one token bucket in front of them ------------ */

/* Exactly one of the three keys, so each is scanned on its own: body_scan's answer to an object
 * with any other member in it is false, which is precisely §7's "two keys" refusal. */
static const char *const K_TURN[]  = { "turn" };
static const char *const K_PRESS[] = { "press" };
static const char *const K_HOLD[]  = { "hold" };

const char *orb_auth_parse_knob(bool json_ct, const char *body, size_t n, orb_knob_t *out)
{
    const char *bad = body_pre(json_ct, n);
    fld_t f;
    int hits = 0;

    if (bad) return bad;
    if (!out) return "bad_request";
    memset(out, 0, sizeof *out);
    if (body_scan(body, n, K_TURN, 1, &f)) {
        const double v = f.num;
        hits = 1;
        if (f.type != ORB_JSON_NUM || f.trunc) return "bad_request";
        /* The bound is what stops one signed request spinning the carousel to the end of the
         * SD list; the range test before it is also what rejects NaN and the infinities. */
        if (!(v >= -10.0 && v <= 10.0) || v == 0.0 || v != (double)(int32_t)v)
            return "bad_request";
        out->turn = (int32_t)v;
    } else if (body_scan(body, n, K_PRESS, 1, &f)) {
        hits = 1;
        if (f.type != ORB_JSON_TRUE) return "bad_request";     /* only `true` presses */
        out->press = true;
    } else if (body_scan(body, n, K_HOLD, 1, &f)) {
        hits = 1;
        if (f.type != ORB_JSON_TRUE) return "bad_request";
        out->hold = true;
    }
    return hits == 1 ? NULL : "bad_request";
}

/* An app slug: the same characters a manifest's id may hold, 1 to 31 of them. Which slugs exist
 * is the router's question (§7), not this parser's. */
const char *orb_auth_parse_show(bool json_ct, const char *body, size_t n, char *slug, size_t cap)
{
    static const char *const KEYS[] = { "slug" };
    const char *bad = body_pre(json_ct, n);
    fld_t f;
    size_t l, i;

    if (bad) return bad;
    if (!slug || cap < 32) return "bad_request";
    if (!body_scan(body, n, KEYS, 1, &f)) return "bad_request";
    if (f.type != ORB_JSON_STR || f.trunc) return "bad_request";
    l = strlen(f.s);
    if (l < 1 || l > 31 || l >= cap) return "bad_request";
    for (i = 0; i < l; i++) {
        const char c = f.s[i];
        if (!((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '_')) return "bad_request";
    }
    memcpy(slug, f.s, l + 1);
    return NULL;
}

/* ---- page-auth §3.1: the open route ------------------------------------------------ */

const char *orb_auth_parse_page_open(bool json_ct, const char *body, size_t n, char *slug,
                                     size_t cap)
{
    static const char *const KEYS[] = { "slug" };
    const char *bad = body_pre(json_ct, n);
    fld_t f;
    size_t l;

    if (bad) return bad;
    if (!slug || cap < ORB_AUTH_PAGE_SLUG_MAX) return "bad_request";
    slug[0] = '\0';
    if (!body_scan(body, n, KEYS, 1, &f)) return "bad_request";
    if (f.type != ORB_JSON_STR || f.trunc) return "bad_request";
    l = strlen(f.s);
    if (!page_slug_ok(f.s, l)) return "bad_request";
    memcpy(slug, f.s, l + 1);
    return NULL;
}

int orb_auth_page_open(orb_auth_t *a, int caller, const char *slug, const uint8_t peer[16],
                       bool peer_ok, int64_t now_ms, char *out, size_t cap)
{
    const int64_t now = 0;              /* none of these refusals says anything about the clock */
    const orb_caller_t *c;
    orb_page_sess_t *s = NULL;
    size_t k, l;
    sb_t b;

    if (!out || cap == 0) return 500;
    if (caller < 0 || caller >= ORB_AUTH_MAX_CALLERS || !a->callers[caller].used)
        return deny(a, now, "forbidden", out, cap);
    c = &a->callers[caller];
    if (c->kind == ORB_KIND_KEY)                      /* owner Q3: persons only */
        return deny(a, now, "forbidden", out, cap);
    l = slug ? strlen(slug) : 0;
    if (!page_slug_ok(slug ? slug : "", l)) return deny(a, now, "bad_request", out, cap);
    if (!peer || !peer_ok) return deny(a, now, "no_address", out, cap);       /* fail closed */
    if (!a->rng) return deny(a, now, "bad_request", out, cap);
    sess_prune(a, now_ms);
    for (k = 0; k < ORB_AUTH_PAGE_SESSIONS; k++) {   /* this caller's tab, again: the same row */
        orb_page_sess_t *x = &a->pages[k];
        if (x->used && strcmp(x->slug, slug) == 0 && memcmp(x->caller, c->id, 8) == 0 &&
            memcmp(x->peer, peer, 16) == 0) { s = x; break; }
    }
    if (s) {
        s->last_ms = now_ms;
    } else {
        for (k = 0; k < ORB_AUTH_PAGE_SESSIONS && !s; k++)
            if (!a->pages[k].used) s = &a->pages[k];
        if (!s) {                                        /* full: the least recently used goes */
            s = &a->pages[0];
            for (k = 1; k < ORB_AUTH_PAGE_SESSIONS; k++)
                if (a->pages[k].last_ms < s->last_ms) s = &a->pages[k];
        }
        sess_drop(s);
        s->used = 1;
        memcpy(s->slug, slug, l + 1);
        memcpy(s->caller, c->id, 8);
        memcpy(s->peer, peer, 16);
        a->rng(s->tok, sizeof s->tok);
        s->born_ms = s->last_ms = now_ms;
    }
    b.p = out; b.n = 0; b.cap = cap; b.over = false;
    sb_str(&b, "{\"url\":\"/apps/");
    sb_str(&b, s->slug);
    sb_ch(&b, '/');
    sb_hex(&b, s->tok, sizeof s->tok);
    sb_str(&b, "/\",\"idle_s\":");
    sb_num(&b, ORB_AUTH_PAGE_IDLE_MS / 1000);
    sb_str(&b, ",\"max_s\":");
    sb_num(&b, ORB_AUTH_PAGE_MAX_MS / 1000);
    sb_ch(&b, '}');
    if (sb_done(&b) == 0) return 413;
    return 200;
}

bool orb_auth_page_row(const orb_auth_t *a, int row, char slug[ORB_AUTH_PAGE_SLUG_MAX],
                       char tok_hex[33])
{
    if (slug) slug[0] = '\0';
    if (tok_hex) tok_hex[0] = '\0';
    if (!a || !slug || !tok_hex || row < 0 || row >= ORB_AUTH_PAGE_SESSIONS ||
        !a->pages[row].used) return false;
    memcpy(slug, a->pages[row].slug, ORB_AUTH_PAGE_SLUG_MAX);
    slug[ORB_AUTH_PAGE_SLUG_MAX - 1] = '\0';
    orb_hex_encode(a->pages[row].tok, sizeof a->pages[row].tok, tok_hex);
    return true;
}

int orb_auth_page_count(orb_auth_t *a, int64_t now_ms)
{
    size_t k;
    int n = 0;
    if (!a) return 0;
    sess_prune(a, now_ms);
    for (k = 0; k < ORB_AUTH_PAGE_SESSIONS; k++) if (a->pages[k].used) n++;
    return n;
}

/* Five tokens, one back every 250 ms: the burst of a hand turning the knob stays fluid and the
 * sustained rate cannot flood the glass. The clock may jump (an SNTP answer lands), so a time
 * before the last one seen restarts the interval rather than minting a hundred tokens. */
bool orb_auth_knob_take(orb_auth_t *a, int64_t now_ms)
{
    if (now_ms < a->k_last) a->k_next = now_ms + ORB_AUTH_KNOB_REFILL_MS;
    a->k_last = now_ms;
    while (a->k_tok < ORB_AUTH_KNOB_TOKENS && now_ms >= a->k_next) {
        a->k_tok++;
        a->k_next += ORB_AUTH_KNOB_REFILL_MS;
    }
    if (a->k_tok == 0) return false;
    a->k_tok--;
    if (a->k_tok == ORB_AUTH_KNOB_TOKENS - 1u) a->k_next = now_ms + ORB_AUTH_KNOB_REFILL_MS;
    return true;
}

/* ---- §2: one versioned blob, hash-checked, that NVS holds ------------------------ */

/* version, count, then eight fixed records — id 8, secret 32, kind/type/scopes/used 4, created
 * and last_use as big-endian 32, name 33, three bytes left zero — and the SHA-256 of all of it.
 * Fixed and flat so a reader cannot be talked into a shorter name or a bigger count, and so an
 * erased page (all 0xff) fails at once. */
#define BLOB_REC       92          /* v2: + the owner epoch (BF §12), big-endian */
#define BLOB_REC_V1    88
#define BLOB_VERSION    2
#define BLOB_EPOCH     88
#define BLOB_ID         0
#define BLOB_SECRET     8
#define BLOB_FLAGS     40
#define BLOB_CREATED   44
#define BLOB_USE       48
#define BLOB_NAME      52
#define BLOB_DEV       85          /* v1.9.8: a person's ORB_DEV_*, the first of the three spare
                                    * bytes after the name: older firmware wrote them zero (and so
                                    * reads as unknown here) and never reads them back */

static void put32(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)(v >> 24);
    p[1] = (uint8_t)(v >> 16);
    p[2] = (uint8_t)(v >> 8);
    p[3] = (uint8_t)v;
}

static uint32_t get32(const uint8_t *p)
{
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) | ((uint32_t)p[2] << 8) | (uint32_t)p[3];
}

static size_t blob_size_of(size_t rec)
{
    return 2u + (size_t)ORB_AUTH_MAX_CALLERS * rec + 32u;
}

static size_t blob_size(void) { return blob_size_of(BLOB_REC); }

size_t orb_auth_blob_write(const orb_auth_t *a, uint8_t *out, size_t cap)
{
    const size_t n = blob_size();
    size_t i;

    if (!out || cap < n || n != (size_t)ORB_AUTH_BLOB_MAX) return 0;   /* §2's size, checked once */
    memset(out, 0, n);
    out[0] = BLOB_VERSION;
    out[1] = count_callers(a);
    for (i = 0; i < ORB_AUTH_MAX_CALLERS; i++) {
        const orb_caller_t *c = &a->callers[i];
        uint8_t *r = out + 2 + i * BLOB_REC;
        if (!c->used) continue;
        memcpy(r + BLOB_ID, c->id, 8);
        memcpy(r + BLOB_SECRET, c->secret, 32);
        r[BLOB_FLAGS] = c->kind;
        r[BLOB_FLAGS + 1] = c->type;
        r[BLOB_FLAGS + 2] = c->scopes;
        r[BLOB_FLAGS + 3] = c->used;
        put32(r + BLOB_CREATED, c->created);
        put32(r + BLOB_USE, c->last_use);
        memcpy(r + BLOB_NAME, c->name, sizeof c->name);
        if (c->kind == ORB_KIND_PHONE) r[BLOB_DEV] = c->dev;
        put32(r + BLOB_EPOCH, c->epoch);
    }
    orb_sha256(out, n - 32, out + n - 32);
    return n;
}

/* strnlen is not C99, and a name field with no NUL inside it is a forgery anyway: this counts to
 * ORB_AUTH_NAME_MAX and answers 0, which name_ok refuses. */
static size_t blob_name_len(const uint8_t *r)
{
    size_t i;
    for (i = 0; i < ORB_AUTH_NAME_MAX; i++) if (r[BLOB_NAME + i] == 0) return i;
    return 0;
}

/* The writer's own shape and nothing looser: a bad hash, a wrong version, a count that does not
 * match the records, a duplicate id, a name that could not have been stored, a kind or a type
 * outside the enums, or a key with no scopes, each loads as an empty list (§2) and nothing else. */
bool orb_auth_blob_read(orb_auth_t *a, const uint8_t *in, size_t n)
{
    /* BF §12: a v1 blob (the v1.9.0 list, no epochs) reads as every caller at epoch 0 */
    const size_t rec = in && n >= 1 && in[0] == 1 ? BLOB_REC_V1 : BLOB_REC;
    const size_t want = blob_size_of(rec);
    uint8_t dig[32], seen[ORB_AUTH_MAX_CALLERS][8];
    size_t i, used = 0;

    if (!a || !in || n != want || (in[0] != BLOB_VERSION && in[0] != 1)) goto bad;
    orb_sha256(in, n - 32, dig);
    if (!orb_ct_eq(dig, in + n - 32, 32)) goto bad;
    if (orb_is_zero32(in + n - 32)) goto bad;            /* an erased page, hash and all */
    for (i = 0; i < ORB_AUTH_MAX_CALLERS; i++) {
        const uint8_t *r = in + 2 + i * rec;
        if (r[BLOB_FLAGS + 3] == 0) continue;
        if (r[BLOB_FLAGS + 3] != 1) goto bad;
        memcpy(seen[used++], r + BLOB_ID, 8);
    }
    if (used != in[1]) goto bad;
    for (i = 0; i < used; i++)
        for (size_t j = i + 1; j < used; j++)
            if (memcmp(seen[i], seen[j], 8) == 0) goto bad;
    for (i = 0; i < ORB_AUTH_MAX_CALLERS; i++) {
        const uint8_t *r = in + 2 + i * rec;
        const uint8_t kind = r[BLOB_FLAGS], type = r[BLOB_FLAGS + 1], scopes = r[BLOB_FLAGS + 2];
        if (r[BLOB_FLAGS + 3] == 0) continue;
        if (kind < ORB_KIND_MANAGER || kind > ORB_KIND_KEY) goto bad;
        if (kind == ORB_KIND_KEY) {
            if (type != ORB_KEY_SIGNED && type != ORB_KEY_BEARER) goto bad;
            if (scopes == 0 || (scopes & (uint8_t)~0x1Fu) != 0) goto bad;
            if (type == ORB_KEY_BEARER && scopes != ORB_SCOPE_CONTROL) goto bad;
        } else if (type != 0) goto bad;
        if (!name_ok((const char *)r + BLOB_NAME, blob_name_len(r))) goto bad;
    }
    memset(a->callers, 0, sizeof a->callers);
    for (i = 0; i < ORB_AUTH_MAX_CALLERS; i++) {
        const uint8_t *r = in + 2 + i * rec;
        orb_caller_t *c = &a->callers[i];
        if (r[BLOB_FLAGS + 3] == 0) continue;
        memcpy(c->id, r + BLOB_ID, 8);
        memcpy(c->secret, r + BLOB_SECRET, 32);
        c->used = 1;
        c->kind = r[BLOB_FLAGS];
        c->type = r[BLOB_FLAGS + 1];
        c->scopes = r[BLOB_FLAGS + 2];
        c->created = get32(r + BLOB_CREATED);
        c->last_use = get32(r + BLOB_USE);
        memcpy(c->name, r + BLOB_NAME, ORB_AUTH_NAME_MAX);
        c->epoch = rec == BLOB_REC ? get32(r + BLOB_EPOCH) : 0;
        /* v1.9.8: a value this firmware does not know reads as unknown, never as a refusal of
         * the list: these bytes were never checked, so a later firmware may use them too */
        c->dev = c->kind == ORB_KIND_PHONE && (r[BLOB_DEV] == ORB_DEV_PHONE ||
                                               r[BLOB_DEV] == ORB_DEV_COMPUTER)
                 ? r[BLOB_DEV] : ORB_DEV_UNKNOWN;
    }
    a->ncallers = (uint8_t)used;
    orb_auth_saved(a);
    return true;
bad:
    memset(a->callers, 0, sizeof a->callers);
    a->ncallers = 0;
    return false;
}

/* The list is written the moment it changes; a caller's last_use rides along at most once an
 * hour, which is why the question needs the clock. A caller that has never been used has nothing
 * to flush: 0 is already what is stored. */
bool orb_auth_dirty(const orb_auth_t *a, int64_t now)
{
    size_t i;
    if (a->dirty) return true;
    for (i = 0; i < ORB_AUTH_MAX_CALLERS; i++) {
        const orb_caller_t *c = &a->callers[i];
        if (c->used && c->last_use != 0 && c->last_use != c->last_use_saved &&
            now - (int64_t)c->last_use_saved >= (int64_t)ORB_AUTH_LASTUSE_FLUSH_S) return true;
    }
    return false;
}

void orb_auth_saved(orb_auth_t *a)
{
    size_t i;
    a->dirty = 0;
    for (i = 0; i < ORB_AUTH_MAX_CALLERS; i++)
        if (a->callers[i].used) a->callers[i].last_use_saved = a->callers[i].last_use;
}

/* ---- F18: the doors a question on the glass closes --------------------------------
 * bench integration-7 F18 (a10-f14-om-hold, xc-2, xc-3): an install that needed no knob and a
 * newer OTA both went through under an armed RESET card, and the OTA under an OLDER APP card —
 * only the requests that raise their own ask met F14's refusal. The owner's ruling: while any
 * question is on the glass, nothing that changes what the orb runs goes through. Reads and plain
 * card uploads still do (an upload installs nothing; the A13 changed-while-asking check is what
 * stands behind an upload that lands under an ask). */
static const char *const GLASS_GATED[] = {
    "/api/v1/apps/install",      /* F14's own door: refused before the job is even queued */
    "/api/v1/apps/uninstall",
    "/api/v1/ota",               /* firmware over Wi-Fi: refused before a byte is staged */
    "/api/v1/sd/bundle",         /* the theme store, which IS the theme change */
    "/api/v1/sd/theme",          /* a theme upload stores (applies) what it files */
};

bool orb_auth_glass_gated(const char *target, int method)
{
    size_t i, plen;
    if (!target || method != ORB_AUTH_M_POST) return false;
    plen = strcspn(target, "?");
    for (i = 0; i < sizeof GLASS_GATED / sizeof GLASS_GATED[0]; i++)
        if (strlen(GLASS_GATED[i]) == plen && memcmp(GLASS_GATED[i], target, plen) == 0)
            return true;
    return false;
}

int orb_auth_glass_busy_json(const char *target, char *out, size_t cap)
{
    const char *q = target ? strchr(target, '?') : NULL;
    char stem[65] = "";
    sb_t b;
    int n;
    /* the ?id= value, only when it is a plain name (what every gated door's id is): anything
     * else is not echoed, so the body never needs an escaper */
    while (q && *q) {
        q++;
        if (strncmp(q, "id=", 3) == 0) {
            size_t k = 0;
            const char *v = q + 3;
            while (v[k] && v[k] != '&' && k < sizeof stem - 1) {
                const char c = v[k];
                if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') ||
                      c == '-' || c == '_' || c == '.')) { k = 0; break; }
                stem[k] = c;
                k++;
            }
            if (v[k] && v[k] != '&') k = 0;               /* too long, or a byte refused above */
            stem[k] = '\0';
            break;
        }
        q = strchr(q, '&');
    }
    if (!out || cap == 0) return -1;
    b.p = out;
    b.n = 0;
    b.cap = cap;
    b.over = false;
    sb_str(&b, "{\"error\":\"confirm_busy\",\"code\":\"confirm_busy\",\"stem\":");
    if (stem[0]) { sb_ch(&b, '"'); sb_str(&b, stem); sb_ch(&b, '"'); }
    else sb_str(&b, "null");
    sb_str(&b, ",\"detail\":\"another question is on the orb's glass; try again\"}");
    n = sb_done(&b);
    return n > 0 ? n : -1;
}
