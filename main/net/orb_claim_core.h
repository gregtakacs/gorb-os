#pragma once
/**
 * orb_claim_core — every decision of the cable claim (docs/specs/o1-claim-design.md),
 * with no IDF include and the clock always passed in, so tools/host_claim_test.py
 * compiles this file verbatim and drives each hostile case without a radio.
 *
 *   - the serial door's line guard: an oversize line is dropped whole (§1.1);
 *   - the CLAIM verb: its two fields, the origin's grammar (§1, §4.1). BF §3 (v1.9.1,
 *     docs/specs/bf-v191-bench-fixes-firmware.md): there is no window any more. An orb with
 *     no link record is claimed at once; an orb that holds one asks on the glass first;
 *   - the state machine IDLE -> HELD [-> CONFIRMING -> HELD] -> CALLING -> IDLE, RAM only (§3);
 *   - the claim call's body (§4) and the judgement of each answer, retries included (§4.2, §4.3);
 *   - the one NVS record: origin, orb id and device token (§5);
 *   - O4 (orb-os-net docs/specs/o4-ownership-design.md §5, gorb-os docs/specs/o4-takeover-design.md):
 *     the takeover the site offers on a 409, asked on the glass (ASKING) and, on a physical press,
 *     made as a second call that carries the orb's own token; and the resetContent flag of a 200.
 *
 * The glue (orb_claim.c) owns the task, the HTTPS client, NVS and the log; it holds a
 * mutex around every call that takes an orb_claim_sm_t.
 */
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define ORB_CLAIM_CODE_LEN    32          /* 128 bits as lowercase hex (o2 §5.2)            */
#define ORB_CLAIM_ORIGIN_MAX  63          /* orb_https.c keeps the origin in char[64]       */
#define ORB_CLAIM_ID_MAX      64          /* the site's orb id (a cuid), printed in CLAIM-OK */
#define ORB_CLAIM_TOKEN_LEN   48          /* "orbd." + 43 base64url (o2 src/lib/orbs.ts:41)  */
#define ORB_CLAIM_HELD_US     (10LL * 60 * 1000000)  /* a code lives 10 minutes (o2 §5.2)   */
#define ORB_CLAIM_DEADLINE_US (90LL * 1000000)       /* one call, every retry included      */
#define ORB_CLAIM_RESP_MAX    1024        /* the most of an answer that is read             */
#define ORB_CLAIM_BODY_MAX    192         /* the request body (four short keys)             */
#define ORB_CLAIM_REC_MAX     (1 + 1 + ORB_CLAIM_ORIGIN_MAX + 1 + ORB_CLAIM_ID_MAX + 1 + ORB_CLAIM_TOKEN_LEN)
#define ORB_CLAIM_CONNECT_RETRY_MS 3000   /* a connect that sent nothing: once more after   */
#define ORB_CLAIM_BUSY_RETRIES     2      /* 429: this many more tries                      */
#define ORB_CLAIM_BUSY_CAP_S       30     /* a Retry-After is waited at most this long      */
#define ORB_CLAIM_BUSY_DEFAULT_S   5      /* a 429 that named no Retry-After                */
#define ORB_CLAIM_DECLINED_WAIT_US (30LL * 1000000)  /* BF §3.3 H3.4: a turned card's quiet time */

/* ---- the serial door's line guard (§1.1) ---------------------------------------- */

typedef struct { bool dropping; } orb_serial_guard_t;

/** One fgets() result: buf NUL-terminated, cap the buffer's size. True when buf is a
 *  whole line to dispatch; false when it is part of a line too long for the buffer,
 *  which is dropped whole — every fragment up to and including its newline. *warn is
 *  set true once per dropped line, at its first fragment. */
bool orb_serial_guard_feed(orb_serial_guard_t *g, const char *buf, size_t cap, bool *warn);

/* ---- the state machine (§3) ------------------------------------------------------ */

enum { ORB_CLAIM_IDLE = 0, ORB_CLAIM_HELD, ORB_CLAIM_CALLING, ORB_CLAIM_ASKING, ORB_CLAIM_CONFIRMING };

typedef struct {
    int     state;
    char    code[ORB_CLAIM_CODE_LEN + 1];
    char    origin[ORB_CLAIM_ORIGIN_MAX + 1];
    int64_t held_us;            /* when the code was taken                    */
    int64_t call_us;            /* when the call began                        */
    int     connect_retries;    /* connect retries spent on this call         */
    int     busy_retries;       /* 429 retries spent on this call             */
    bool    offered;            /* O4: the site's 409 orb_owned said takeover:true */
    bool    takeover;           /* O4: this call is the takeover (the bearer goes) */
    bool    reset;              /* O4: the 200 said resetContent:true          */
    bool    pressed;            /* BF §3: a hand at the orb let this code go (CONFIRMING's yes) */
    bool    declined;           /* BF §3.3: a card was turned away at declined_us; kept by finish */
    int64_t declined_us;
    bool    same;               /* BF §12: the 200 said sameOwner:true (a claim, never a takeover) */
} orb_claim_sm_t;

void orb_claim_core_init(orb_claim_sm_t *sm);

/** The CLAIM verb's operand (the text after "CLAIM "), in every boot (BF §3: no window).
 *  Answers the whole reply line: "CLAIM-ACK" or "CLAIM-NAK <word>" — bad-code, bad-origin,
 *  busy (another code is calling, asking or confirming), declined-wait (a card was turned away
 *  less than ORB_CLAIM_DECLINED_WAIT_US ago: a nagging page cannot keep the glass). */
const char *orb_claim_core_line(orb_claim_sm_t *sm, const char *operand, bool allow_http,
                                int64_t now_us);

/** BF §3: HELD on an orb that holds a link record (`linked`) and no press yet: HELD ->
 *  CONFIRMING, and the glue prints CLAIM-CONFIRM and raises the card. True when it did. No
 *  network call is made for a linked orb before this card's press. */
bool orb_claim_core_confirm(orb_claim_sm_t *sm, bool linked);

/** The card answered. yes (a physical press): CONFIRMING -> HELD with `pressed`, true. Anything
 *  else: false, and the glue finishes the claim as CLAIM-FAIL not-confirmed; `turned` (a turn
 *  or a long press, not a timeout or a busy glass) starts the declined quiet time. */
bool orb_claim_core_confirmed(orb_claim_sm_t *sm, bool yes, bool turned, int64_t now_us);

/** HELD and leased, and either no link record or the card's press: the call begins (CALLING).
 *  True when it did. */
bool orb_claim_core_start(orb_claim_sm_t *sm, bool leased, bool linked, int64_t now_us);

/** WL: the Wi-Fi link's setup code for `origin` (docs/specs/wl-wifi-link-firmware.md §3):
 *  IDLE -> CALLING, the code and the origin checked by the cable's grammar. False (nothing
 *  changed) for a bad code or origin, or a claim machine that is not IDLE. */
bool orb_claim_core_take(orb_claim_sm_t *sm, const char *code, const char *origin, bool allow_http,
                         int64_t now_us);

/** HELD for ORB_CLAIM_HELD_US with no call: dropped (IDLE). True when it was, and the
 *  glue prints CLAIM-FAIL expired. */
bool orb_claim_core_expire(orb_claim_sm_t *sm, int64_t now_us);

/** The call ended, however: back to IDLE with the code wiped. */
void orb_claim_core_finish(orb_claim_sm_t *sm);

/** HELD, CONFIRMING, CALLING or ASKING: a setup boot's reboot waits for this to clear. */
bool orb_claim_core_busy(const orb_claim_sm_t *sm);

/* ---- O4: the takeover ------------------------------------------------------------------ */

/** The call ended "owned" with the site's takeover offered: take it over? Only when this was
 *  not already the takeover and the stored record names this same origin — the token belongs
 *  to that server and is never sent to another. linked_origin is the stored record's origin
 *  ("" or NULL when there is none). ORB_CLAIM_ASK_NO: no (the claim ends owned).
 *  ORB_CLAIM_ASK_CARD: CALLING -> ASKING, the glue asks on the glass (the Wi-Fi link's road,
 *  which had no cable card). ORB_CLAIM_ASK_GO (BF §3): the cable's card was already pressed for
 *  this code, so the takeover call goes at once, no second card: CALLING as the takeover with
 *  a fresh deadline and retry budget. A setup boot asks too: its screen paints the card. */
enum { ORB_CLAIM_ASK_NO = 0, ORB_CLAIM_ASK_CARD, ORB_CLAIM_ASK_GO };
int orb_claim_core_ask(orb_claim_sm_t *sm, const char *linked_origin, int64_t now_us);

/** The glass answered. yes (a physical press): ASKING -> CALLING as the takeover, with a
 *  fresh deadline and retry budget; true. Anything else: false, and the glue finishes the
 *  claim as CLAIM-FAIL not-confirmed. */
bool orb_claim_core_answered(orb_claim_sm_t *sm, bool yes, int64_t now_us);

/** A top-level member `key` whose value is JSON true, in one object; false for anything
 *  else (absent, another type, a NUL escape, malformed). */
bool orb_claim_core_flag(const char *body, size_t len, const char *key);

/* ---- BF §14: the home origin (docs/specs/bf-v191-bench-fixes-firmware.md §14) ---------- */

/** The HOME verb's operand: the hex of an origin, CLAIM's own rule (https only unless
 *  allow_http, at most 63 bytes, scheme + host (+ port), no path), lowercased into out (cap at
 *  least ORB_CLAIM_ORIGIN_MAX + 1). NULL when it passed; else "HOME-NAK bad-origin" and out "". */
const char *orb_claim_core_home_line(const char *operand, bool allow_http, char *out, size_t cap);

/** Where LINK TO ACCOUNT calls: the stored link's origin, else the home (the site that
 *  installed or last linked this orb), else the build's default. NULL when the one chosen fails
 *  the grammar (a linked orb never falls through to another server). */
const char *orb_claim_core_link_origin(const char *linked, const char *home, const char *def,
                                       bool allow_http);

/* ---- BF §15: the setup boot's restart after a refused claim ------------------------------ */

/** A claim just ended with `word` (NULL: it linked). True when the setup boot should print
 *  SETUP-RESTART dial and restart into the dial: the site said `owned`, this is a setup boot,
 *  the station holds a lease and the credentials are stored, and this boot has not restarted
 *  for it already. A dial boot never restarts on owned (it asks on the glass). */
bool orb_claim_core_setup_restart(const char *word, bool setup_boot, bool sta_up, bool creds,
                                  bool restarted);

/* ---- grammar ----------------------------------------------------------------------- */

/** §4.1: https://host[:port], at most 63 bytes; http:// only when allow_http. */
bool orb_claim_origin_ok(const char *origin, bool allow_http);

/** The claim body, exactly {code, hardwareId, board, firmware}; its length, or -1 when it
 *  does not fit cap. mac is the base MAC. */
int orb_claim_core_body(char *out, size_t cap, const char *code, const uint8_t mac[6],
                        const char *firmware);

/* ---- one attempt's answer (§4.2, §4.3) --------------------------------------------- */

enum {
    ORB_CLAIM_T_STATUS = 0,     /* a status line arrived                               */
    ORB_CLAIM_T_CONNECT,        /* the connection failed before a byte was sent        */
    ORB_CLAIM_T_TLS,            /* the TLS handshake or the certificate failed         */
    ORB_CLAIM_T_LOST,           /* the request went out and no status came back        */
    ORB_CLAIM_T_NOMEM,          /* the orb could not make the call (memory)            */
};

typedef struct {
    char origin[ORB_CLAIM_ORIGIN_MAX + 1];
    char id[ORB_CLAIM_ID_MAX + 1];
    char token[ORB_CLAIM_TOKEN_LEN + 1];
} orb_claim_link_t;

/** A status and its body, judged alone: NULL for a 200 that passed every rule (link->id
 *  and link->token filled), else the CLAIM-FAIL word. over: the body passed
 *  ORB_CLAIM_RESP_MAX. */
const char *orb_claim_core_answer(int status, const char *body, size_t len, bool over,
                                  orb_claim_link_t *link);

/** B12 (gorb-os docs/specs/o3-extras-firmware.md §3): the handover door's answer (orb-os-net
 *  o4 §3.3). NULL for a 200 that passes the claim's own reader (link->id and link->token
 *  filled; the caller names the origin), with *reset and *forget the answer's top-level
 *  resetContent / forgetWifi (only JSON true); else "unlinked", link zeroed and both flags
 *  false: a 401 (a released orb, a replayed or spent handover), any other status, a body the
 *  reader refuses. Nothing of a refused answer is kept. */
const char *orb_claim_core_handover(int status, const char *body, size_t len, bool over,
                                    orb_claim_link_t *link, bool *reset, bool *forget);

/** One attempt, judged with the call's retry budget. Answers NULL with *retry_ms 0 for a
 *  success (link filled, its origin the held one), NULL with *retry_ms > 0 to try again
 *  after that long, or the CLAIM-FAIL word. */
const char *orb_claim_core_judge(orb_claim_sm_t *sm, int transport, int status,
                                 const char *body, size_t len, bool over,
                                 uint32_t retry_after_s, int64_t now_us,
                                 orb_claim_link_t *link, uint32_t *retry_ms);

/* ---- BF §12: the owner epoch (docs/specs/bf-v191-bench-fixes-firmware.md §12) -------------
 *
 * Every owner change bumps a u32 epoch kept beside the link record (storage / orb.site, key
 * `epoch`), and every paired caller carries the epoch it paired in (orb_auth), so the old owner's
 * phones, Orb Manager and keys lose the orb the moment the change commits. The same record holds
 * the owed marks: work an owner change asked for that a power cut must not lose. */

#define ORB_OWNER_REC_LEN     6            /* version, epoch (big-endian u32), owed bits      */
#define ORB_OWNER_OWED_CONTENT 0x01        /* the content reset (themes, places, home)        */
#define ORB_OWNER_OWED_WIFI    0x02        /* forgetWifi: the network goes after the first call */
#define ORB_OWNER_EPOCH_LOST  0xFFFFFFFFu  /* a record that cannot be read: no caller matches  */

/** Did the call that just linked change the orb's owner? True unless a plain claim's 200 said
 *  sameOwner:true — a takeover is an owner change by definition, and so is a site move (`move`:
 *  the far site cannot vouch for the same person). A missing key means changed: fail safe. */
bool orb_claim_core_owner_changed(const orb_claim_sm_t *sm, bool move);

/** The epoch an owner change moves to: never 0 (the upgrade's epoch) and never the lost mark. */
uint32_t orb_owner_next(uint32_t epoch);

/** The record's bytes (exactly ORB_OWNER_REC_LEN), or 0 for owed bits the reader would refuse. */
size_t orb_owner_rec_write(uint32_t epoch, uint8_t owed, uint8_t *out, size_t cap);

/** A stored record back: false (epoch and owed untouched) for anything the writer would not
 *  have produced — a wrong length or version, unknown owed bits. */
bool orb_owner_rec_read(const uint8_t *buf, size_t n, uint32_t *epoch, uint8_t *owed);

/* ---- the NVS record (§5) ----------------------------------------------------------- */

/** The record's bytes; 0 when a field fails its grammar (nothing is written then). */
size_t orb_claim_rec_write(const orb_claim_link_t *link, uint8_t *out, size_t cap);

/** A stored record back; false (and *link zeroed) for any blob that is not exactly a
 *  version-1 record whose every field passes its grammar. */
bool orb_claim_rec_read(const uint8_t *buf, size_t n, orb_claim_link_t *link);
