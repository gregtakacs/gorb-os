# k2-2: the orb's pairing, signature and permission core, pure and host-tested

## Goal

Slice K2 (ruling 55). Every decision the orb makes about a LAN request — host check, route
class, who the caller is, whether its signature, time, boot and nonce hold, whether it may do
this, and the pairing state machine, API keys, the paired list, the knob bucket and the control
bodies — goes into one pure C module, `main/net/orb_auth.c`, with no IDF include, so the host
suite can drive every hostile case of design §11 against the exact code that ships. k2-3 wires it
into `orb_net.c`; this step adds no route and changes no behaviour on the orb.

## Read first

- `docs/specs/k2-design.md` — all of it; this step implements §2–§9 as pure functions. Every
  status, code and sentence comes from §8's table verbatim.
- `main/net/orb_crypto.h` (k2-1) — use it; do not re-implement any primitive.
- `apps/sdk/orbauth.py` (k2-1) — the test's reference for signing, pairing and unwrapping.
- `tests/fixtures/k2-auth-vectors.json` — the sign/wrap/pairing vectors the C must reproduce.
- `main/app/orb_json.h` and `main/app/orb_json.c` — the pull tokenizer every body parse here
  uses (pure C; `tools/host_json_test.py` compiles it as is). Note `ORB_JSON_STR_MAX` 95 and
  the `str_trunc`/`key_trunc` flags: a truncated value is a refusal.
- `main/net/orb_net.c` lines 8790–8892 — the route table `orb_auth_route_class` must classify
  (design §6); copy the paths, do not edit the file.
- `tools/host_crypto_test.py` (k2-1) and `tools/host_places_test.py` — host-suite pattern,
  `--mutations`.

## Files owned

- create: `main/net/orb_auth.h`, `main/net/orb_auth.c` — the core
- create: `tools/host_auth_test.py` — the host suite (with its C driver inline, as the other suites keep their harness)
- modify: `main/CMakeLists.txt` — add `"net/orb_auth.c"` beside `"net/orb_crypto.c"`

## Contract (`main/net/orb_auth.h`)

Constants: `ORB_AUTH_MAX_CALLERS 8`, `ORB_AUTH_NAME_MAX 32`, `ORB_AUTH_WINDOW_S 300`,
`ORB_AUTH_NONCE_SLOTS 96`, `ORB_AUTH_BODY_MAX 512` (pair/keys/paired/control bodies),
`ORB_AUTH_PAIR_TTL_S 120`, `ORB_AUTH_REVEAL_S 30` (a begin not revealed within 30 s is dropped,
so a stray begin cannot hold the door for two minutes), `ORB_AUTH_PAIRED_KEEP_S 30`,
`ORB_AUTH_KNOB_TOKENS 5`, `ORB_AUTH_KNOB_REFILL_MS 250`, `ORB_AUTH_LASTUSE_FLUSH_S 3600`,
`ORB_AUTH_BLOB_MAX` (whatever the serialized list needs, ≤ 1024).

```c
typedef enum { ORB_AUTH_OPEN, ORB_AUTH_CAPTIVE, ORB_AUTH_PAIRING, ORB_AUTH_WIFI_SETUP,
               ORB_AUTH_WIFI, ORB_AUTH_FIRMWARE, ORB_AUTH_NEVER, ORB_AUTH_DEBUG,
               ORB_AUTH_PAIRADMIN, ORB_AUTH_CONTROL, ORB_AUTH_FILES, ORB_AUTH_THEMES,
               ORB_AUTH_APPS, ORB_AUTH_SETTINGS, ORB_AUTH_READ } orb_auth_class_t;
enum { ORB_AUTH_M_GET = 1, ORB_AUTH_M_POST = 2, ORB_AUTH_M_OTHER = 3 };
enum { ORB_KIND_MANAGER = 1, ORB_KIND_PHONE, ORB_KIND_SDK, ORB_KIND_KEY };
enum { ORB_KEY_SIGNED = 1, ORB_KEY_BEARER = 2 };
enum { ORB_SCOPE_READ = 1, ORB_SCOPE_SETTINGS = 2, ORB_SCOPE_THEMES = 4,
       ORB_SCOPE_APPS = 8, ORB_SCOPE_CONTROL = 16 };

typedef struct {
    uint8_t  used, kind, type, scopes;
    uint8_t  id[8], secret[32];
    char     name[ORB_AUTH_NAME_MAX + 1];
    uint32_t created, last_use, last_use_saved;
} orb_caller_t;

typedef struct orb_auth orb_auth_t;   /* defined in the header so callers can hold it statically;
                                       * fields: callers, nonce store, boot id, pairing state,
                                       * knob bucket, rng, dirty flag */

void orb_auth_init(orb_auth_t *a, void (*rng)(uint8_t *out, size_t n)); /* empty list, new boot id */
void orb_auth_boot_hex(const orb_auth_t *a, char out[33]);
void orb_auth_clear(orb_auth_t *a);            /* factory reset: list emptied, pairing dropped, dirty */
const char *orb_auth_kind_name(uint8_t kind);  /* "manager" "phone" "sdk" "key" */
const char *orb_auth_sentence(const char *code);   /* design §8 table; NULL for unknown */
int  orb_auth_status_of(const char *code);         /* its HTTP status (409 for "full") */

orb_auth_class_t orb_auth_route_class(const char *path, size_t len, int method); /* path w/o query */
bool orb_auth_may(const orb_caller_t *c, orb_auth_class_t cls);
bool orb_auth_host_ok(const char *host, const char *sta_ip, const char *ap_ip,
                      const char *mdns_host, unsigned port);

typedef struct {
    int method; const char *method_str;        /* "GET", "POST" … as sent */
    const char *target;                        /* request-target as sent, with ?query */
    const char *host, *caller, *boot, *time, *nonce, *body, *sig, *authorization; /* NULL = absent */
    size_t content_len;
    bool setup_boot;
    const char *sta_ip, *ap_ip, *mdns_host;    /* "" when that address does not exist */
    unsigned port;
    int64_t now;                               /* the orb's time(NULL) */
} orb_auth_req_t;

typedef struct {
    int status;                 /* 0 = pass to the handler; else the HTTP status to answer */
    const char *code;           /* design §8 code, NULL on pass */
    orb_auth_class_t cls;
    int caller;                 /* index into the list, -1 for none (open routes, refusals) */
    bool bearer;                /* passed on a bearer key */
    bool body_armed;            /* the handler's body reads must hash to body_want */
    uint8_t body_want[32];
} orb_auth_verdict_t;

void orb_auth_check(orb_auth_t *a, const orb_auth_req_t *r, orb_auth_verdict_t *v);
/* {"error":"<sentence>","code":"<code>"} plus ,"epoch":N,"boot":"…" for stale_time/stale_boot. */
int  orb_auth_refusal_json(const orb_auth_t *a, const char *code, int64_t now, char *out, size_t cap);

typedef struct { orb_sha256_ctx sha; uint8_t want[32]; size_t left; bool armed, bad; } orb_auth_body_t;
void orb_auth_body_arm(orb_auth_body_t *b, const uint8_t want[32], size_t content_len);
/* Feed what a recv returned. False once the hash is known wrong: at the last declared byte when
 * it differs, or when more bytes arrive than were declared. */
bool orb_auth_body_feed(orb_auth_body_t *b, const void *p, size_t n);

/* Route bodies. Each parses the raw body (Content-Type and size are the caller's: pass
 * json_ct=false to get 415 json_only, the length check happens here against ORB_AUTH_BODY_MAX),
 * writes the JSON answer into out, and returns the HTTP status (200 or the refusal's). */
int orb_auth_pair_begin (orb_auth_t *a, bool json_ct, const char *body, size_t n, int64_t now, char *out, size_t cap);
int orb_auth_pair_reveal(orb_auth_t *a, bool json_ct, const char *body, size_t n, int64_t now, char *out, size_t cap);
int orb_auth_pair_wait  (orb_auth_t *a, bool json_ct, const char *body, size_t n, int64_t now, char *out, size_t cap);
int orb_auth_keys_create(orb_auth_t *a, int creator, const char *nonce_hex, bool json_ct,
                         const char *body, size_t n, int64_t now, char *out, size_t cap);
int orb_auth_paired_json(const orb_auth_t *a, int you, char *out, size_t cap);
int orb_auth_paired_remove(orb_auth_t *a, bool json_ct, const char *body, size_t n, char *out, size_t cap);

/* The glass (LVGL task, through orb_net's lock). */
bool orb_auth_pair_on_glass(orb_auth_t *a, int64_t now, char code[7], char name[ORB_AUTH_NAME_MAX + 1], uint8_t *kind);
void orb_auth_pair_answer(orb_auth_t *a, bool yes, int64_t now);   /* physical press = yes; turn/hold = no */
bool orb_auth_remove_index(orb_auth_t *a, int i);

/* The cable: NULL and id/secret hex filled, or the NAK word ("full", "bad-name"). */
const char *orb_auth_cable_pair(orb_auth_t *a, const char *name, int64_t now, char id_hex[17], char secret_hex[65]);

/* control */
typedef struct { int32_t turn; bool press, hold; } orb_knob_t;
const char *orb_auth_parse_knob(bool json_ct, const char *body, size_t n, orb_knob_t *out); /* NULL or a code */
const char *orb_auth_parse_show(bool json_ct, const char *body, size_t n, char *slug, size_t cap);
bool orb_auth_knob_take(orb_auth_t *a, int64_t now_ms);   /* the bucket */

/* persistence */
size_t orb_auth_blob_write(const orb_auth_t *a, uint8_t *out, size_t cap);
bool   orb_auth_blob_read(orb_auth_t *a, const uint8_t *in, size_t n);  /* false: list left empty */
bool   orb_auth_dirty(const orb_auth_t *a, int64_t now); /* list changed, or a last_use is due a flush */
void   orb_auth_saved(orb_auth_t *a);                    /* clears dirty, marks last_use_saved */
```

## Behaviour and edge cases

- `orb_auth_check` follows design §8's order exactly, steps 1–12; a pass sets `caller`,
  `body_armed` and `body_want` (from `X-Orb-Body`), records the nonce and sets `last_use = now`.
- Headers parse strictly: `X-Orb-Time` 1–12 ASCII digits; hex fields exact length, lower case.
  `Authorization` must be exactly `Bearer orbk_<16 hex>_<64 hex>`; anything else after
  `Bearer ` is 401 `unpaired`. An `Authorization` header that does not start with `Bearer ` is
  ignored (signature path).
- Host check: case-insensitive, one trailing `.` on the name allowed, an optional `:<port>`
  suffix equal to `port`; an empty `sta_ip`/`ap_ip`/`mdns_host` never matches an empty host.
  `Host: 192.168.2.34.evil.example`, `Host: orb-782618.local.evil`, `Host: ` all fail.
- `orb_auth_route_class`: design §6's table; `/api/v1/debug/` prefix → `DEBUG`; method
  mismatches (e.g. GET `/api/v1/factory`) → `NEVER`.
- Names: 1–32 bytes, printable UTF-8 (valid sequences only), no `"`, `\`, control bytes.
- Pairing: only one pairing exists at a time (begun, revealed, or paired-and-keeping). The
  caller record is created only by `orb_auth_pair_answer(yes)` with fewer than 8 stored; the
  orb's ephemeral private key, the shared value and the commitment are wiped as soon as they
  are no longer needed; answering `yes` with nothing on the glass does nothing.
  `orb_auth_pair_on_glass` is true only between a good reveal and the answer/expiry.
- Keys: design §5. The creator must be a person caller (`manager`/`phone`/`sdk`) with
  `PAIRADMIN`; each requested scope must map to a class the creator `may`. The JSON answer
  carries `wrapped` and never the secret.
- `orb_auth_paired_json`: design §9; JSON-escape nothing (names are already restricted).
- Knob body: design §7 (exactly one key; `turn` integral, finite, 1 ≤ |n| ≤ 10; `press`/`hold`
  must be `true`). Show body: `slug` 1–31 chars of `[a-z0-9_]`.
- Blob: a version byte, a count, fixed records, and a trailing SHA-256 of the rest; a wrong
  version, count > 8, a bad hash, a bad name, or an unknown kind → `false` and an empty list.
- Nothing here allocates; `orb_auth_t` is under 8 KB.

## The host suite (`tools/host_auth_test.py`)

Compile `orb_crypto.c`, `orb_auth.c` and `main/app/orb_json.c` with a C driver (gcc `-std=c99
-Wall -Wextra -Werror`, `-fsanitize=undefined` when accepted, never ASan) that reads one command
per line on stdin and answers one line on stdout; values that may hold spaces or bytes travel
hex-encoded. You design the verbs (init with a seed, set now, check a request, each route body,
the glass calls, cable pair, blob round trip, clear, knob take). The driver's rng is a
deterministic SHA-256 counter stream from the seed. Python drives it, signing with
`apps/sdk/orbauth.py`, and asserts every row of design §11 that names "C core", plus:

- the vectors file's `sign.sig` and `wrap.wrapped` are reproduced through the C module;
- a full pairing driven from Python (orbauth keypair/commit/code/secret) ends with the C side
  holding the same secret (proved by a signed request that passes), and the code Python computes
  equals the code `orb_auth_pair_on_glass` shows;
- a captured pairing: from the transcript (begin body and answer, reveal body and answer, wait
  answers, the caller id) the test tries as secrets every 32-byte field, SHA-256 of every field
  and of their concatenations in order, and the commit — each signs a request that is refused
  `bad_signature`; neither the secret's hex nor its raw bytes appear anywhere in the transcript;
- reveal with the wrong key → `bad_commit`; with u = 0 → `bad_key`; begin when 8 stored → `full`;
  begin while one waits → `pairing_busy`; a begin unrevealed for 31 s is gone; answer no → wait 410;
- every rights cell of design §6 (each kind × each class), bearer on each non-control class → 403;
- a signed GET and POST pass; body swap (`orb_auth_body_feed` with other bytes) → false;
  content_len 0 with a non-empty hash → `bad_signature`; one byte more than declared → false;
- ±300 s pass, ±301 s `stale_time` with epoch+boot in the refusal JSON; wrong boot `stale_boot`;
- nonce: replay → `replayed`; 96 live nonces → the 97th `busy`; 301 s later the slots are free;
- knob bucket: 5 pass at t, the 6th refused, one more after 250 ms; every bad `turn` of design §11;
- oversized body (513 bytes) → 413 on every body route; malformed JSON, duplicate key, extra key → 400;
- removal: a removed caller's next signed request → `unpaired`; `orb_auth_clear` empties the
  list and the next blob read gives zero callers;
- blob: round trip keeps every field; one flipped byte → `false` and an empty list;
- host check rows of the behaviour list above.

Prints `host_auth_test: N/N passed`; `--mutations` applies at least 12 mutations to
`orb_auth.c` (the window `> 300` → `> 3000`, the nonce-replay test, the boot compare, the
signature compare, the rights table for `phone` × `APPS`, bearer-only-control, the host check's
suffix test, the 8-caller cap, the commit compare, the knob |n| bound, the bucket refill, the
blob hash check) and prints `mutations: K/K caught`.

## Acceptance criteria

1. `python3 tools/host_auth_test.py` → `host_auth_test: N/N passed`, rc 0.
2. `python3 tools/host_auth_test.py --mutations` → `mutations: K/K caught`, K ≥ 12, rc 0.
3. `python3 tools/host_crypto_test.py` → rc 0.
4. `grep -E '#include *[<"](esp_|freertos|nvs)' main/net/orb_auth.c main/net/orb_auth.h` → no output (no IDF include in the core).
5. `make check-sandbox` → green.

## Out of scope

- No change to `orb_net.c`, `input_router.c`, the menu, the page, any Go or `orbsdk.py` (k2-3 onward).
- Do not modify `main/net/orb_crypto.c` except to fix a bug you can show with a failing test (say so).
- Do not touch `tools/orb-manager/internal/firmware/`, `tools/orb-manager/cmd/orbpack`,
  `tools/orb-manager/packaging`, `.github/workflows/release.yml`.

## Notes

- `int64_t now` everywhere; the window test is `now - t > 300 || t - now > 300` on int64 so a
  12-digit time cannot overflow.
- The refusal for `stale_time`/`stale_boot` is the only one that says anything about the orb
  (its epoch, already public in status, and its boot id, also public).
- Keep `orb_auth_check` a straight line in the design's order with one early return per step;
  the mutations rely on each check being one recognisable condition.
