#pragma once
/**
 * orb_auth — every decision the orb makes about a LAN request (K2, ruling 55).
 *
 * The host check, the route class, who the caller is, whether its signature, time, boot and
 * nonce hold, whether it may do this, and the pairing state machine behind it, API keys, the
 * paired list, the knob bucket and the control bodies — all of it here, as pure C with no
 * IDF include, so tools/host_auth_test.py drives every hostile case of design §11 against the
 * exact code that ships. orb_net.c is the thin gate that calls orb_auth_check() and answers
 * what the verdict says (k2-3); nothing else decides.
 *
 * docs/specs/k2-design.md §2–§9 is the contract; every status, code and sentence in here is
 * §8's table verbatim. K2b (docs/specs/k2b-design.md) amends two of its lines: a phone is a
 * person with a manager's rights (§1), and the factory reset is a signed route behind a card on
 * the glass rather than a door the LAN never opens (§3, §4). X25519, SHA-256, HMAC, hex and the constant-time compare come from
 * orb_crypto.h (k2-1); body parsing comes from orb_json.h (D51) — a truncated value is a
 * refusal, never a shortened name.
 *
 * Nothing allocates: the caller holds an orb_auth_t (under 10 KB: the nonce store, then the page
 * sessions), so the whole core is testable at a fixed address and the firmware keeps its list in
 * one static (orb_net.c's s_auth, EXT_RAM_BSS_ATTR: PSRAM, not internal RAM).
 */
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "orb_crypto.h"

#if __has_include("sdkconfig.h")
#include "sdkconfig.h"   /* CONFIG_ORB_API_KEYS (absent on the host: the suite sets ORB_AUTH_KEYS) */
#endif

/* v1.9.8 (owner, 2026-11-28): API keys are a feature an owner turns on, off by default. While
 * ORB_AUTH_KEYS is 0 the orb does not answer to keys at all: POST /api/v1/keys and every
 * request a key makes, bearer or signed, is refused with keys_off. Pairing, the paired list and
 * every person caller are unchanged, and the key code and its storage stay as they are, so the
 * switch alone turns keys back on. */
#ifndef ORB_AUTH_KEYS
#if defined(CONFIG_ORB_API_KEYS) && CONFIG_ORB_API_KEYS
#define ORB_AUTH_KEYS 1
#else
#define ORB_AUTH_KEYS 0
#endif
#endif
/* The status frames' "keys" value, a JSON literal pasted into their format strings. */
#if ORB_AUTH_KEYS
#define ORB_AUTH_KEYS_JSON "true"
#else
#define ORB_AUTH_KEYS_JSON "false"
#endif

#ifdef __cplusplus
extern "C" {
#endif

#define ORB_AUTH_MAX_CALLERS   8        /* design §2 */
#define ORB_AUTH_NAME_MAX      32       /* a caller's name, bytes of UTF-8 */
#define ORB_AUTH_WINDOW_S      300      /* §4: |X-Orb-Time - orb clock| */
#define ORB_AUTH_NONCE_SLOTS   32       /* §4: the replay store, PER CALLER (F17) */
#define ORB_AUTH_BODY_MAX      512      /* §3/§7: pair, keys, paired and control bodies */
#define ORB_AUTH_PAIR_TTL_S    120      /* §3: a revealed pairing lives this long */
#define ORB_AUTH_REVEAL_S      30       /* a begin not revealed within this is dropped: a stray
                                        * begin cannot hold the door for two minutes */
#define ORB_AUTH_PAIRED_KEEP_S 30       /* §3 step 4: the answer wait can still get */
#define ORB_AUTH_KNOB_TOKENS   5        /* §7: the control bucket */
#define ORB_AUTH_KNOB_REFILL_MS 250
#define ORB_AUTH_LASTUSE_FLUSH_S 3600   /* §2: last_use hits NVS once an hour per caller */
#define ORB_AUTH_RESET_TTL_S   120      /* a reset card lives this long */
#define ORB_AUTH_RESET_ARM_MS  1500     /* a press this soon after the request is ignored */
/* v2 + count + 8 records of 92 B + the trailing SHA-256 (BF §12: the record's owner epoch). A
 * v1 blob (8 records of 88 B, 738 B) still loads, every caller at epoch 0. */
#define ORB_AUTH_BLOB_MAX      770
#define ORB_AUTH_BLOB_V1_SIZE  738

/* page-auth-design §3.2: the page sessions. A row is (slug, a 128-bit token, the caller's id,
 * the client's address), idle-expiring and capped, in s_auth (PSRAM), never in the blob. */
#define ORB_AUTH_PAGE_SESSIONS 16                       /* rows; the least recently used goes */
#define ORB_AUTH_PAGE_IDLE_MS  (30LL * 60 * 1000)       /* owner Q1: 30 min idle */
#define ORB_AUTH_PAGE_MAX_MS   (12LL * 3600 * 1000)     /* owner Q1: 12 h at most */
#define ORB_AUTH_PAGE_SLUG_MAX 24                       /* == ORB_PAGE_SLUG_MAX, NUL included */

/** Every refusal's JSON fits this, epoch and boot id included. */
#define ORB_AUTH_REFUSAL_MAX   192

/* One class per route group, design §6. */
typedef enum {
    ORB_AUTH_OPEN,       /* the index, status, the preview: anyone on the LAN */
    ORB_AUTH_CAPTIVE,    /* the captive probes: no host check either */
    ORB_AUTH_PAIRING,    /* pair/begin, reveal, wait */
    ORB_AUTH_WIFI_SETUP, /* signed, except during a setup boot (§6) */
    ORB_AUTH_WIFI,
    ORB_AUTH_FIRMWARE,
    ORB_AUTH_NEVER,      /* anything the table does not name (§6): fail closed */
    ORB_AUTH_DEBUG,
    ORB_AUTH_PAIRADMIN,
    ORB_AUTH_CONTROL,
    ORB_AUTH_FILES,
    ORB_AUTH_THEMES,
    ORB_AUTH_APPS,
    ORB_AUTH_SETTINGS,
    ORB_AUTH_READ,
    ORB_AUTH_RESET,      /* K2b §3: the three factory routes, behind a card on the glass */
    ORB_AUTH_PAGE,       /* gal5 under K2: /apps/... and /api/v1/apps/<slug>/...; admitted by
                          * a live page session for the slug from the caller's address
                          * (page-auth-design §3.3, plan §69 rule 2) */
    ORB_AUTH_PAGEOPEN    /* POST /api/v1/pages/open: signed, persons only (page-auth §3.1) */
} orb_auth_class_t;

enum { ORB_AUTH_M_GET = 1, ORB_AUTH_M_POST = 2, ORB_AUTH_M_OTHER = 3 };

enum { ORB_RESET_NONE = 0, ORB_RESET_WAITING = 1, ORB_RESET_CONFIRMED = 2 };

enum { ORB_KIND_MANAGER = 1, ORB_KIND_PHONE, ORB_KIND_SDK, ORB_KIND_KEY };
/* v1.9.8: what a page caller (kind phone) paired from, as the page detected it. UNKNOWN is a
 * pairing made before v1.9.8 — every one of them said "phone", a computer's too, so the record
 * cannot be trusted and says "device" — or a page that could not tell. Kept in the blob's
 * spare bytes, which older firmware writes as zero and never reads. */
enum { ORB_DEV_UNKNOWN = 0, ORB_DEV_PHONE = 1, ORB_DEV_COMPUTER = 2 };
enum { ORB_KEY_SIGNED = 1, ORB_KEY_BEARER = 2 };
enum { ORB_SCOPE_READ = 1, ORB_SCOPE_SETTINGS = 2, ORB_SCOPE_THEMES = 4,
       ORB_SCOPE_APPS = 8, ORB_SCOPE_CONTROL = 16 };

/* §4 (F17): one caller's replay store. Each caller has its own, so one caller's traffic can
 * never refuse another's; inside it a full store evicts its OLDEST entry and raises `floor` to
 * that entry's time, and no request at or below the floor is accepted again — so every nonce
 * the window ever accepted is either still here or below the floor, and a replay is refused
 * either way. `id` is the caller the store belongs to: a slot reused by a new pairing starts
 * clean without every list path having to remember it. */
typedef struct {
    uint8_t  id[8];
    int64_t  floor;
    struct { uint8_t n[16]; int64_t t; } e[ORB_AUTH_NONCE_SLOTS];
} orb_replay_t;

/* One open page (§3.2). The monotonic clock, as the pairing's 30 s and 120 s; keyed by the
 * caller's id, never its slot index, because a slot is reused by the next pairing. */
typedef struct {
    int64_t  born_ms, last_ms;
    uint8_t  used;
    char     slug[ORB_AUTH_PAGE_SLUG_MAX];
    uint8_t  tok[16];                        /* through a->rng (esp_fill_random) */
    uint8_t  caller[8];                      /* the caller's id */
    uint8_t  peer[16];                       /* IPv4 as ::ffff:a.b.c.d (owner Q2) */
} orb_page_sess_t;

typedef struct {
    uint8_t  used, kind, type, scopes;
    uint8_t  id[8], secret[32];
    char     name[ORB_AUTH_NAME_MAX + 1];
    uint32_t created, last_use, last_use_saved;
    uint32_t epoch;                           /* BF §12: the owner epoch it was paired in */
    uint8_t  dev;                             /* v1.9.8: ORB_DEV_*, what a person paired from */
} orb_caller_t;

/**
 * The core's whole state. The fields are here so a caller can hold one statically (and so the
 * host suite can poke them); treat them as private everywhere else.
 */
typedef struct orb_auth {
    orb_caller_t callers[ORB_AUTH_MAX_CALLERS];
    orb_replay_t replay[ORB_AUTH_MAX_CALLERS];  /* §4: one store per caller slot (F17) */
    uint8_t  boot[16];                        /* §4: 16 random bytes, made once per boot */
    uint8_t  ncallers, dirty;
    uint8_t  p_st;                            /* §3: none, begun, confirm, paired, ended */
    uint8_t  p_id[8], p_cid[8], p_commit[32], p_sko[32], p_pko[32], p_pkc[32], p_shared[32];
    char     p_name[ORB_AUTH_NAME_MAX + 1];
    uint8_t  p_kind;
    char     p_code[8];                       /* the 6 digits, as the glass shows them */
    char     p_end[12];                       /* the code a finished pairing answers with */
    int64_t  p_begin, p_answer;
    uint8_t  k_tok;
    int64_t  k_next, k_last;                  /* §7: the knob bucket */
    void   (*rng)(uint8_t *out, size_t n);    /* esp_fill_random on the orb */
    /* K2b §3.2: the one reset card. Never in the blob — a card does not outlive the boot. */
    uint8_t  r_st;                            /* ORB_RESET_* */
    uint8_t  r_id[8];
    uint8_t  r_cid[8];                        /* the requester's id, not its list index */
    char     r_name[ORB_AUTH_NAME_MAX + 1];
    uint8_t  r_kind;
    int64_t  r_begin;                         /* monotonic ms, the arm and the TTL's zero */
    /* Integration (ki-1): another card — K1's confirm ask — holds the glass. An INPUT, set by
     * orb_net under s_auth_mu immediately before orb_auth_pair_begin / orb_auth_reset_request and
     * cleared right after; never in the blob, never set by the core itself. */
    bool     ext_card;
    /* page-auth §3.2: the open pages. RAM only — never in the blob, so a reboot starts with
     * none; wiped with the caller that opened them and with the whole list. */
    orb_page_sess_t pages[ORB_AUTH_PAGE_SESSIONS];
    /* BF §12 (docs/specs/bf-v191-bench-fixes-firmware.md §12): the orb's current owner epoch. An
     * INPUT, set by orb_net under s_auth_mu from the claim module's record (at boot, and the
     * moment an owner change commits); never in this blob. A caller paired in any other epoch
     * is refused 401 paired_before_owner_change, and orb_auth_purge_epoch drops it. */
    uint32_t epoch;
    uint8_t  p_dev;                           /* v1.9.8: the pending pairing's ORB_DEV_* */
    /* wm-design §2: the one live invite. RAM only, never in the blob — so a reboot has none, and
     * a power cut cannot leave behind an invite somebody could still redeem. `i_owner` is the
     * minter's caller id and never its list index (a slot is reused by the next pairing); all
     * zero is the glass's own invite, which no caller's cancel or wait can speak for. */
    uint8_t  i_st;                            /* ORB_INVITE_* */
    bool     i_glass;
    bool     n_up;                            /* the "Paired: <name>" note is waiting */
    uint8_t  i_id[8], i_key[16], i_owner[8];
    int64_t  i_begin, i_used_at;              /* monotonic ms: mint, and the reveal */
    char     i_name[ORB_AUTH_NAME_MAX + 1];   /* who the invite was redeemed for */
    char     n_name[ORB_AUTH_NAME_MAX + 1];
} orb_auth_t;

/* ---- state ---- */

/** An empty list and a fresh boot id from the rng. Also the host suite's reset. */
void orb_auth_init(orb_auth_t *a, void (*rng)(uint8_t *out, size_t n));
void orb_auth_boot_hex(const orb_auth_t *a, char out[33]);
/** Factory reset: list emptied, the pairing and any reset card dropped, dirty so the blob gets
 *  rewritten. */
void orb_auth_clear(orb_auth_t *a);

/** BF §12: drop every caller (phone, manager, SDK, bearer and signed key) paired in an epoch
 *  that is not a->epoch, with its page sessions and its nonce store (a reset card one of them
 *  asked for is dropped by the card's own prune, which finds its caller gone). Dirty when anything went, so the blob gets rewritten. The number dropped. */
int  orb_auth_purge_epoch(orb_auth_t *a);

/* ---- one live pairing invite (wm-design §2) ----
 *
 * There is one invite at a time.  A mint replaces whatever is live, and an invite is not a
 * separate life: it dies with the pairing view it was minted against — timeout, cancel, reject,
 * reset, clear, or the caller that minted it going away — because it is only worth what the
 * window behind it is worth.  The invite itself never appears in an answer or a log line: the
 * caller holds it, so the orb has no reason to speak it.  A reveal that carries `proof` is an
 * invited reveal: the pairing completes without a press on the glass and the invite burns.  A
 * wrong proof burns it too — one guess per invite, not a brute-force target. */
#define ORB_AUTH_INVITE_TTL_S 120
enum { ORB_INVITE_NONE = 0, ORB_INVITE_LIVE = 1, ORB_INVITE_USED = 2 };

/** POST /api/v1/pair/invite, `{}` only, from a paired person of any kind — manager, phone or
 *  sdk (a key caller is 403 forbidden a second time, behind the class).  Mints a fresh invite
 *  against the pending pairing — id, 16 secret bytes — and answers with its id, the invite
 *  wrapped for the minter (keys_create's construction, so the blob is worth nothing to anyone
 *  who cannot read its owner's list) and the TTL.  Any invite, the glass's included, is replaced. */
int  orb_auth_invite_mint  (orb_auth_t *a, int caller, const char *nonce_hex, bool json_ct,
                            const char *body, size_t n, int64_t now, char *out, size_t cap);
/** POST /api/v1/pair/invite/wait: {"state":"waiting"} while this caller's invite is live,
 *  {"state":"used","name":"…"} for ORB_AUTH_PAIRED_KEEP_S after it was redeemed (the "it worked"
 *  answer), 410 no_invite for anything else — unknown, another caller's, cancelled, replaced,
 *  expired or burned. */
int  orb_auth_invite_wait  (orb_auth_t *a, int caller, bool json_ct, const char *body, size_t n,
                            int64_t now, char *out, size_t cap);
/** POST /api/v1/pair/invite/cancel: {"state":"cancelled"} for this caller's live invite, which
 *  dies with the answer; 410 no_invite for anything else, a used invite included. */
int  orb_auth_invite_cancel(orb_auth_t *a, int caller, bool json_ct, const char *body, size_t n,
                            int64_t now, char *out, size_t cap);
/* The glass's own invite (W3): replaces any invite, owner none; the 32 hex chars of the invite
 * into hex. Never leaves the orb but on its glass. False without an rng. */
bool orb_auth_invite_glass(orb_auth_t *a, int64_t now, char hex[33]);
/* True while the glass's invite is live (after pruning). */
bool orb_auth_invite_glass_live(orb_auth_t *a, int64_t now);
/* Drop the glass's invite if it is the live one; anything else is left alone. */
void orb_auth_invite_glass_cancel(orb_auth_t *a);
/* The "Paired: <name>" note: true once per invite pairing, with the name. */
bool orb_auth_paired_note_take(orb_auth_t *a, char name[ORB_AUTH_NAME_MAX + 1]);

/* ---- vocabulary ---- */

const char *orb_auth_kind_name(uint8_t kind);           /* "manager" "phone" "sdk" "key" */
/** v1.9.8: the word a person sees for a caller: its kind name, except a page caller (kind
 *  phone), which is what it paired from — "phone", "computer", or "device" when unknown. */
const char *orb_auth_caller_word(uint8_t kind, uint8_t dev);
/** design §8's sentence for a code, or NULL for an unknown one. */
const char *orb_auth_sentence(const char *code);
/** Its HTTP status — 409 for "full", which pair/wait answers with 410. */
int orb_auth_status_of(const char *code);
/* v1.9.2 §9: true when a refusal's answer closes its connection (a 401: nothing heals by
 * retrying down the same keep-alive, and the httpd's five sessions are the orb's door). */
bool orb_auth_refusal_close(const char *code);

/* ---- the gate's decisions (design §6, §8) ---- */

/** `path` without the query, `len` its length. Any route not in §6's table is NEVER. */
orb_auth_class_t orb_auth_route_class(const char *path, size_t len, int method);
bool orb_auth_may(const orb_caller_t *c, orb_auth_class_t cls);
/** Case-insensitive; one trailing "." and a ":<port>" suffix allowed on the name; an empty
 *  sta_ip/ap_ip/mdns_host never matches. */
bool orb_auth_host_ok(const char *host, const char *sta_ip, const char *ap_ip,
                      const char *mdns_host, unsigned port);
/** F16: the setup hotspot's own page, "http://<ap_ip>/" (":<port>" when not 80), into out.
 *  Its length, or 0 with out empty when there is no hotspot (an empty ap_ip), the port is 0, or
 *  it does not fit. The captive probes' Location and the portal verdict both use this. */
int orb_auth_portal_url(const char *ap_ip, unsigned port, char *out, size_t cap);

/** F18 (owner ruling, 2026-11-21): while any question card is on the glass (a reset or pairing
 *  card, or K1's confirm ask: OLDER APP, OLDER FIRMWARE, SAME RELEASE), every request that would
 *  change what the orb runs is refused 409 confirm_busy — app install and uninstall, a firmware
 *  OTA, a theme store or theme upload. True when `target` (path, query allowed) and `method`
 *  name one of those doors. Reads, status, the log and plain card uploads (sd/write, sd/app) are
 *  never gated; whether a card is up is the caller's question (orb_confirm_would_busy). */
bool orb_auth_glass_gated(const char *target, int method);
/** The 409 body F14's install refusal already answers: {"error":"confirm_busy","stem":<the
 *  request's ?id= when it is a plain name, else null>,"detail":"another question is on the orb's
 *  glass; try again"}. Returns its length, or -1 when cap is too small. */
int orb_auth_glass_busy_json(const char *target, char *out, size_t cap);

typedef struct {
    int method;                          /* ORB_AUTH_M_* */
    const char *method_str;              /* "GET", "POST" … as sent */
    const char *target;                  /* request-target as sent, with ?query */
    const char *host, *caller, *boot, *time, *nonce, *body, *sig, *authorization;  /* NULL = absent */
    size_t content_len;
    bool setup_boot;
    const char *sta_ip, *ap_ip, *mdns_host;   /* "" when that address does not exist */
    unsigned port;
    int64_t now;                         /* the orb's time(NULL) */
    int64_t now_ms;                      /* the monotonic millisecond clock, for §7's bucket
                                          * and the page sessions' clocks */
    const char *page_tok;                /* X-Orb-Page as sent, NULL when absent (page-auth
                                          * §3.3); read on the PAGE class and nowhere else */
    uint8_t peer[16];                    /* the socket's remote address, IPv4 v4-mapped */
    bool peer_ok;                        /* false: the glue could not read it (fail closed) */
} orb_auth_req_t;

typedef struct {
    int status;                 /* 0 = pass to the handler; 302 = "portal" (F16: send the
                                 * caller to orb_auth_portal_url, run no handler); else the
                                 * HTTP status to refuse with */
    const char *code;           /* design §8 code, NULL on pass */
    orb_auth_class_t cls;
    int caller;                 /* index into the list, -1 for none */
    bool bearer;                /* passed on a bearer key */
    bool body_armed;            /* the handler's body reads must hash to body_want */
    uint8_t body_want[32];
    int page;                   /* PAGE class: the admitted session row, -1 for none */
} orb_auth_verdict_t;

/** design §8's steps 1–12, in that order, one early return per step. */
void orb_auth_check(orb_auth_t *a, const orb_auth_req_t *r, orb_auth_verdict_t *v);
/** `{"error":"…","code":"…"}`, plus `,"epoch":N,"boot":"…"` on stale_time and stale_boot.
 *  Answers the length written, or 0 with an empty out when cap is too small — ORB_AUTH_REFUSAL_MAX
 *  always fits. */
int orb_auth_refusal_json(const orb_auth_t *a, const char *code, int64_t now, char *out, size_t cap);

typedef struct { orb_sha256_ctx sha; uint8_t want[32]; size_t left; bool armed, bad; } orb_auth_body_t;
void orb_auth_body_arm(orb_auth_body_t *b, const uint8_t want[32], size_t content_len);
/** Feed what a recv returned. False once the hash is known wrong: at the last declared byte
 *  when it differs, or when more bytes arrive than were declared. */
bool orb_auth_body_feed(orb_auth_body_t *b, const void *p, size_t n);

/* ---- route bodies (§3, §5, §7, §9) ----
 * Each parses the raw body. Content-Type and the buffer are the caller's: json_ct false answers
 * 415 json_only, and the length is checked here against ORB_AUTH_BODY_MAX. The answer goes in
 * out; what comes back is the HTTP status (200, or the refusal's). The `now` these take is the
 * monotonic millisecond clock (esp_timer_ms): the pairing's 30 s and 120 s are measured, not
 * told, so a caller whose wall clock is wrong cannot stretch them. */

int orb_auth_pair_begin (orb_auth_t *a, bool json_ct, const char *body, size_t n,
                         int64_t now, char *out, size_t cap);
int orb_auth_pair_reveal(orb_auth_t *a, bool json_ct, const char *body, size_t n,
                         int64_t now, char *out, size_t cap);
int orb_auth_pair_wait  (orb_auth_t *a, bool json_ct, const char *body, size_t n,
                         int64_t now, char *out, size_t cap);
/** `creator` is the verdict's caller index — a person caller with PAIRADMIN, never a key — and
 *  `nonce_hex` this request's own X-Orb-Nonce: the wrap is good for one request only. */
int orb_auth_keys_create(orb_auth_t *a, int creator, const char *nonce_hex, bool json_ct,
                         const char *body, size_t n, int64_t now, char *out, size_t cap);
/** design §9's list: 200, or 413 when it would not fit in cap. */
int orb_auth_paired_json(const orb_auth_t *a, int you, char *out, size_t cap);
int orb_auth_paired_remove(orb_auth_t *a, bool json_ct, const char *body, size_t n,
                           char *out, size_t cap);

/* ---- page sessions (page-auth-design §3.1-§3.3) ---- */

/** The open route's body, {"slug":"<slug>"}: NULL with slug filled (cap at least
 *  ORB_AUTH_PAGE_SLUG_MAX), else the code — json_only, too_large or bad_request. */
const char *orb_auth_parse_page_open(bool json_ct, const char *body, size_t n, char *slug,
                                     size_t cap);
/** A session for (slug, the caller at index `caller`, peer): the live one this caller already
 *  holds for that slug from that address (its idle clock refreshed), else a new row — a free
 *  one, or the least recently used. 200 and {"url":"/apps/<slug>/<tok>/","idle_s":…,"max_s":…}
 *  in out; else the refusal's status and body: forbidden for no caller or a key, no_address
 *  when the peer could not be read, bad_request for a bad slug. `now_ms` is the monotonic ms
 *  clock. The slug's page existing is the glue's question (orb_page_has), asked first. */
int orb_auth_page_open(orb_auth_t *a, int caller, const char *slug, const uint8_t peer[16],
                       bool peer_ok, int64_t now_ms, char *out, size_t cap);
/** The PAGE class's target, as the core reads it (§3.3): 1 for /apps/<slug>[/<seg>…] with the
 *  slug and the first segment after it (tok "" unless exactly 32 lower-case hex), 2 for
 *  /api/v1/apps/<slug>/<rest> with the slug (tok untouched ""), 0 for anything else or a slug
 *  that fails [a-z0-9_]{1,23}. The query is never read. host_page_test pins it against
 *  orb_page_parse_uri / orb_page_parse_api. */
int orb_auth_page_target(const char *target, char slug[ORB_AUTH_PAGE_SLUG_MAX], char tok[33]);
/** The admitted row's slug and token hex, for the page server's pass; false for a row that is
 *  not in use. */
bool orb_auth_page_row(const orb_auth_t *a, int row, char slug[ORB_AUTH_PAGE_SLUG_MAX],
                       char tok_hex[33]);
/** Live rows (pruned against now_ms first): the suite's and the glue's count. */
int orb_auth_page_count(orb_auth_t *a, int64_t now_ms);

/* ---- the factory reset card (K2b §3) ---- */

/* `caller` is the verdict's caller index (s_gate_idx); `now` the monotonic ms clock. */
int orb_auth_reset_request(orb_auth_t *a, int caller, bool json_ct, const char *body, size_t n,
                           int64_t now, char *out, size_t cap);
int orb_auth_reset_wait   (orb_auth_t *a, int caller, bool json_ct, const char *body, size_t n,
                           int64_t now, char *out, size_t cap);
int orb_auth_reset_cancel (orb_auth_t *a, int caller, bool json_ct, const char *body, size_t n,
                           int64_t now, char *out, size_t cap);
/* ORB_RESET_NONE, or WAITING / CONFIRMED with the requester's name and kind filled. */
int orb_auth_reset_on_glass(orb_auth_t *a, int64_t now, char name[ORB_AUTH_NAME_MAX + 1],
                            uint8_t *kind);
/* The physical knob's answer. True exactly once: for the press that moved WAITING to
 * CONFIRMED. The caller then runs the reset. */
bool orb_auth_reset_answer(orb_auth_t *a, bool yes, int64_t now);
/* Integration (ki-1): true while the pairing card (P_BEGIN or P_CONFIRM) or the reset card
 * (WAITING or CONFIRMED) holds the glass, after pruning both against `now` (monotonic ms) —
 * the question K1's confirm ask asks before it may arm. */
bool orb_auth_card_held(orb_auth_t *a, int64_t now);

/* ---- the glass (LVGL task, through orb_net's lock) ---- */

/** True between a good reveal and the answer or the expiry; fills what the card shows. */
bool orb_auth_pair_on_glass(orb_auth_t *a, int64_t now, char code[7],
                            char name[ORB_AUTH_NAME_MAX + 1], uint8_t *kind);
/** The physical press is yes; a turn or a long press is no. A yes with nothing on the glass
 *  does nothing; a yes past the cap ends the pairing 410 `full` (§3 step 4). */
void orb_auth_pair_answer(orb_auth_t *a, bool yes, int64_t now);
/** The Settings PAIRED page's second press. False for a slot nobody holds. */
bool orb_auth_remove_index(orb_auth_t *a, int i);

/* ---- the cable (§3): NULL and the id/secret hex filled, or the NAK word ---- */
const char *orb_auth_cable_pair(orb_auth_t *a, const char *name, int64_t now,
                                char id_hex[17], char secret_hex[65]);

/* ---- control (§7) ---- */

typedef struct { int32_t turn; bool press, hold; } orb_knob_t;
/** NULL when the body is what /api/v1/control/knob asks for, else the code (§8's table). */
const char *orb_auth_parse_knob(bool json_ct, const char *body, size_t n, orb_knob_t *out);
/** The same for /api/v1/control/show: NULL, and `slug` (cap at least 32) filled. */
const char *orb_auth_parse_show(bool json_ct, const char *body, size_t n, char *slug, size_t cap);
/** The bucket: false when this event is answered 429 slow_down. */
bool orb_auth_knob_take(orb_auth_t *a, int64_t now_ms);

/* ---- persistence (§2): one versioned blob, hash-checked ---- */

size_t orb_auth_blob_write(const orb_auth_t *a, uint8_t *out, size_t cap);
/** False for anything the writer would not have produced; the list is left empty. */
bool   orb_auth_blob_read(orb_auth_t *a, const uint8_t *in, size_t n);
/** The list changed, or some caller's last_use is due a flush. `now` is the wall clock in
 *  seconds, the same clock `created` and `last_use` are kept in. */
bool   orb_auth_dirty(const orb_auth_t *a, int64_t now);
/** After a write: clears dirty and marks every last_use as stored. */
void   orb_auth_saved(orb_auth_t *a);

#ifdef __cplusplus
}
#endif
