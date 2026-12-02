#pragma once
/**
 * orb_wtry — the safe switch: the whole state machine of a Wi-Fi try
 * (docs/specs/wm-design.md §1.2, §1.3), with no IDF include and the clock always passed in, so
 * tools/host_wifi_try_test.py compiles this file verbatim and runs the ladder with no radio.
 *
 * The finding this answers: a `POST /api/v1/wifi/join` on a RUNNING orb that the new network
 * refuses used to keep the station hunting that network until the rescue rebooted the orb into its
 * hotspot. The owner's ruling (wm-design §10 ruling 1) is that the same door becomes a TRY: the
 * new pair is applied and held pending, and it is kept only once the orb has an address on it.
 * Otherwise the orb puts its stored network back — within about 30 seconds, through the door the
 * caller is already standing on, instead of through the hotspot.
 *
 * So the core owns every decision a try makes and the glue (`orb_net.c`) owns the radio, the NVS
 * and the answers:
 *   - `trying` gives up on the second refusal by the new network, or on `ORB_WTRY_LIMIT_MS`
 *     without a lease (§1.2). A self-inflicted leave (our own disconnect, the lease watchdog's
 *     drop) is never a refusal.
 *   - Entering `returning` owes exactly one "apply the old pair", handed out by orb_wtry_old_due()
 *     so a duplicate tick cannot apply twice and cannot apply after the answer was already given.
 *   - A lease commits: `trying` (or `returning` before the old pair went back in, the new network
 *     having answered just as the limit passed) → `joined` and DO_COMMIT, and the glue writes the
 *     pending pair through today's NET_CMD_STORE_CREDS. A lease while `returning` with the old
 *     pair applied → `back` with that address. Nothing is written to NVS on any other path.
 *   - `returning` with no old lease stays `returning`: the ordinary ladder keeps retrying the
 *     stored network and the rescue applies to it exactly as today. While a try runs, the glue
 *     never posts the rescue (wm-design §8's row) and never starts a scan.
 *   - `joined` raises the glass's "moved" flag once, for wm-3, and `orb_wtry_moved_take` spends it.
 *
 * One struct, held by `orb_net.c` behind one mutex; httpd, the default event loop's on_ip()/
 * on_wifi(), the radio task and the glass's accessor all take that lock. The struct is public so
 * the host suite can watch the words it answers with, exactly as orb_scan_core_t is.
 */
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define ORB_WTRY_LIMIT_MS  30000   /* a try with no address by then goes back (§1.2) */
#define ORB_WTRY_REFUSALS  2       /* ...or after this many refusals by the new network */
#define ORB_WTRY_JSON_CAP  224     /* widest §1.1 body, NUL included, at every field's maximum */

/* idle → trying → joined, or trying → returning → back. `joined` and `back` are final: they stay
 * readable until the next try, because they are what a caller that lost the orb came back for. */
enum { ORB_WTRY_IDLE = 0, ORB_WTRY_TRYING, ORB_WTRY_JOINED, ORB_WTRY_RETURNING, ORB_WTRY_BACK };

/* What the glue must do now. APPLY_NEW: run today's NET_CMD_JOIN work with the pair the door
 * just parsed — and write nothing. COMMIT: the lease vouched for the pending pair. APPLY_OLD:
 * the try is over and the duty is this caller's (§1.2's one owed apply). */
enum { ORB_WTRY_DO_NOTHING = 0, ORB_WTRY_DO_APPLY_NEW, ORB_WTRY_DO_COMMIT, ORB_WTRY_DO_APPLY_OLD };

typedef struct {
    uint8_t st, refusals;
    uint8_t gen, logged;   /* v1.9.16 bench: every change bumps gen; the WIFI-TRY line is owed while they differ */
    bool    old_owed, old_applied, moved;
    char    ssid[33], from[33], ip[16], why[24];
    int64_t t0;
} orb_wtry_t;

void orb_wtry_init(orb_wtry_t *t);

/** NULL when the pair may be tried, else the code: "ssid_required" (empty, over 32 bytes, or a
 *  byte below 0x20 or 0x7f) or "pass_rejected" (not empty and not 8..63 bytes free of bytes below
 *  0x20 and 0x7f, and not exactly 64 hex digits). Pure, and the rule §4.1's page checks locally
 *  too, so it lives here rather than in either caller. NULL pointers count as empty. */
const char *orb_wtry_creds_why(const char *ssid, const char *pass);

/** True while a try runs: a second join, and any scan, is refused while it says so (§1.1). */
bool orb_wtry_busy(const orb_wtry_t *t);

/** A door asked for this try: -1 when one is already running (the caller answers 409 /
 *  `PROV-NAK trying` and starts nothing), else DO_APPLY_NEW. `from` is the SSID the orb is on
 *  now, from the glue's RAM mirror of `storage`'s `ssid`. */
int orb_wtry_start(orb_wtry_t *t, const char *ssid, const char *from, int64_t now);

/** IP_EVENT_STA_GOT_IP: DO_COMMIT when this lease is the answer that keeps the new pair (and
 *  only then); DO_NOTHING for an ordinary reconnect, which commits what it always committed. */
int orb_wtry_lease(orb_wtry_t *t, const char *ip, int64_t now);

/** WIFI_EVENT_STA_DISCONNECTED: DO_APPLY_OLD when this refusal ends the try. `why` is the
 *  reason word (`reason_name()`, or `code-<n>`); `self_inflicted` is sta_leave_is_self_inflicted(). */
int orb_wtry_refused(orb_wtry_t *t, const char *why, bool self_inflicted, int64_t now);

/** The one-shot at ORB_WTRY_LIMIT_MS: DO_APPLY_OLD when a `trying` try ran out of time. */
int orb_wtry_tick(orb_wtry_t *t, int64_t now);

/** True once, to the first caller after entering `returning` — and false in every other state, so
 *  a late lease, a second tick and a duplicate post all find nothing owed. */
bool orb_wtry_old_due(orb_wtry_t *t);

/** v1.9.16 bench (CRASH 1/2: a stack overflow in sys_evt). The WIFI-TRY line is owed once per
 *  change of the try (a start, a counted refusal, the limit, a lease that answers it), and never
 *  for an event that changed nothing: a later disconnect or reconnect of a finished try is not
 *  news. The event handlers only ask `owed` (no JSON, no log, on the default event loop's small
 *  stack) and post the net task, which `take`s it and prints. `take` is true once per change. */
bool orb_wtry_log_owed(const orb_wtry_t *t);
bool orb_wtry_log_take(orb_wtry_t *t);

/** True once, after a `joined` try, with the address the orb reached: wm-3's moved card. */
bool orb_wtry_moved_take(orb_wtry_t *t, char ip[16]);

/** §1.1's body for whoever is asking (GET /api/v1/wifi/try, serial `TRY`, the WIFI-TRY log line).
 *  The length written, or -1 when `cap` cannot hold it. Never a password. */
int orb_wtry_json(const orb_wtry_t *t, int64_t now, char *out, size_t cap);

/** One SSID into JSON: `"` and `\` escaped, every byte below 0x20 and 0x7f dropped (§1.1). The
 *  length written, or -1 when `cap` cannot hold it (NUL included). orb_wtry_json's SSIDs and the
 *  join door's 200 answer both come through here: one escaper, one rule. */
size_t orb_wtry_esc(char *dst, size_t cap, const char *src);

/** wm-3 (§3.3): the glass's own words, as a compiled-in copy of the `orb.glass.*` entries of
 *  main/net/words.en.json — the same reason orb_boot_words.c has its table: the sentence that
 *  explains the card is drawn by the code that may not be able to read a file, and it is the
 *  card. NULL for a key the table does not hold (a caller shows its own empty fallback rather
 *  than a half-built sentence). tools/host_wifi_try_test.py pins the two copies both ways. */
const char *orb_wtry_word(const char *key);

/** The same sentence with `{name}` replaced — "Paired: Kitchen phone" — cut to fit `cap` and
 *  always NUL-terminated, and emptied for a key the table lacks. The name is the caller's
 *  already-cleaned text (an invite pairing's, at most ORB_AUTH_NAME_MAX bytes): nothing here
 *  escapes or validates it. */
void orb_wtry_word_fill(char *out, size_t cap, const char *key, const char *name);
