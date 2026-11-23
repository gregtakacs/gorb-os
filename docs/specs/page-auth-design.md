# Page auth: only a signed, paired caller opens an app's page (plan §69 rule 2)

Design only. It amends `docs/specs/gal5-design.md` §2/§3.3/§3.4/§3.6 (the page server) and
`docs/specs/k2-design.md` §6/§8 (the gate), which stay binding wherever this file does not change
them. Base: `integration-9` (edd63467). Every step spec names the part it builds; a step that needs
a detail this file does not settle stops and reports it (`blocked`) rather than inventing one.

## 0. The ruling, and the hole it closes

Plan §69 rule 2 (`docs/app-platform-plan.md:8638-8643`): only a signed, paired caller (a paired
phone or Orb Manager) may open `/apps/<slug>/`, which is what issues the page's token; the token is
then scoped to that one app's routes; the K2 gate gets a page class that admits the slug's live
token and nothing else; `orb_page_owner_ok()` becomes that check. Rule 3 (`:8644`) let the merge
ship the token alone until this exists.

**What is true on `integration-9` today.** `orb_auth_route_class` gives `/apps/<anything>` (GET)
and `/api/v1/apps/<slug>/<rest>` (any method) the class `ORB_AUTH_PAGE`
(`main/net/orb_auth.c:329-333`), and step 3 of `orb_auth_check` passes that class unsigned
(`orb_auth.c:683`). The page server then mints one token per slug per boot for **anyone** who asks
(`orb_page_h_page` entry → `tok_need`, `main/page/orb_page.c:565-575`, `:143-170`) and
`orb_page_owner_ok` returns true (`orb_page.c:675-679`). So any device on the Wi-Fi can
`curl -L http://<orb>/apps/gallery/`, read the token out of the redirect, and POST
`/api/v1/apps/gallery/delete-all` with `X-Orb-Page: <token>` and no Origin. Every photo is gone.

**What already holds and is kept.** The host check runs before step 3, so a rebinding name gets
421 on the page class too (`orb_auth.c:676-678`). The page's sandbox (`ORB_PAGE_CSP`,
`main/page/orb_page_rules.h:28`), the Origin rules of `orb_page_h_api` (`orb_page.c:598-600`) and
of `orb_page_os_gate` (`orb_page.c:657-673`), `Referrer-Policy: no-referrer` and `no-store`
(`orb_page.c:56-62`) are untouched.

## 1. The decision in one paragraph

A paired caller asks with a **signed** `POST /api/v1/pages/open {"slug":"gallery"}` and gets back
`{"url":"/apps/gallery/<session>/"}`. `<session>` is a fresh 128-bit **page session**, held in the
auth core's own state in PSRAM, bound to *(slug, the caller's id, the client's IP)*, idle-expiring
and dying with the boot, the pairing and the factory reset. It is the same 32-hex token in the same
two places as today: the path segment (so the page's relative URLs carry it) and `X-Orb-Page` (so
`orb-page.js`'s fetches carry it). The K2 core — not the page server — decides whether a page
request carries a live session for *this* slug from *this* address. The unsigned entry
`GET /apps/<slug>/` mints nothing: it redirects to the orb's own page, `/#open=<slug>`, which (if
this phone is paired) makes the signed open and goes on to the page. OS routes never accept a page
session.

## 2. Why this shape (what was weighed)

1. **A cookie (HttpOnly, on the orb's origin): rejected, it does not work.** The page's document is
   an opaque origin (CSP `sandbox` without `allow-same-origin`). Its file loads and fetches are
   cross-site requests for cookie purposes, so a `SameSite=Lax/Strict` cookie is not sent on them,
   and `SameSite=None` needs `Secure`, which the orb's plain-HTTP origin cannot set. The cookie
   would reach the top-level navigation and nothing after it. And a cookie the orb's origin sends
   on every navigation is a CSRF handle any LAN page could pull. gal5-design §2 rejected cookies
   for the first reason; it still holds.
2. **A one-time ticket (`?t=`) exchanged at navigation: rejected as a state with no gain.** The
   page needs a reusable token in its path anyway (relative URLs, `orb-page.js`), so the exchanged
   session ends up in the URL and in history whatever the ticket did. A ticket adds a second table
   and a second expiry without taking anything off the attacker's list. The signed open returns
   the session's URL directly.
3. **The signature on the navigation itself: impossible** (a browser navigation cannot carry
   K2's headers), which is why rule 2 was not built at the merge.
4. **One token per slug per boot (today's table) cannot be revoked per caller.** Removing one phone
   would have to close every tab of every caller. Sessions are per caller instead.
5. **The check lives in the auth core** (`orb_auth.c`, pure, host-tested, mirrored in Go), not the
   page server: it is the same lock, the same state and the same code paths that remove callers,
   so a removed pairing cannot leave a live page behind, and a page-server bug cannot open a door
   the core shut. The page server keeps its Origin rules and its route registry, and checks the
   core's verdict again (defence in depth).

## 3. The contract

### 3.1 The open route (new)

```
POST /api/v1/pages/open        signed (K2 §4), Content-Type: application/json, body {"slug":"<slug>"}
200 {"url":"/apps/<slug>/<32 hex>/","idle_s":1800,"max_s":43200}
```

- **Class `ORB_AUTH_PAGEOPEN`**, a new exact row in `ROUTES` (`orb_auth.c`, before the prefix
  scans at `:327`) and in Go's `orbauth.Routes` (`internal/orbauth/orbauth.go:711`). Appended to
  the enum after `ORB_AUTH_PAGE` (`main/net/orb_auth.h:71`) and after `ClassPage` in Go
  (`orbauth.go:696`). Rights (`orb_auth_may`, `orb_auth.c:354`): the person callers (`manager`,
  `phone`, `sdk`, K2b §1). No key, signed or bearer (Owner question 3). Not glass-gated
  (`orb_auth_glass_gated`): it changes nothing the orb runs.
- Body: the core's existing JSON rules (`body_pre`/`body_scan`, as `orb_auth_paired_remove` uses
  them, `orb_auth.c:1467-1480`): non-JSON 415 `json_only`, over `ORB_AUTH_BODY_MAX` 413
  `too_large`, missing or non-string `slug`, or a slug failing `[a-z0-9_]{1,23}`, 400
  `bad_request`.
- Glue (`orb_net.c`, a new `h_pages_open` in the route table): `orb_page_has(slug)` 0 → 404
  `no_page`; -1 → 503 `sd_busy` with `Retry-After: 5`; 1 → take `s_auth_mu`,
  `orb_auth_page_open(&s_auth, s_gate_idx, slug, peer, now_ms, tok_out)`, give, answer. On 200 the
  glue calls `orb_page_os_presence(slug, true)` (§68's "the page opened", moved here from the
  entry at `orb_page.c:573`).
- **Same caller, same slug, same address, live session → the same session**, its idle clock
  refreshed. Two tabs from one phone share one row; the table does not churn on reloads.

### 3.2 The session table (core state, PSRAM)

```c
#define ORB_AUTH_PAGE_SESSIONS  16       /* rows; LRU-evicted when full */
#define ORB_AUTH_PAGE_IDLE_MS   (30 * 60 * 1000)     /* Owner question 1 */
#define ORB_AUTH_PAGE_MAX_MS    (12 * 3600 * 1000)
typedef struct {
    uint8_t  used;
    char     slug[24];                   /* ORB_PAGE_SLUG_MAX, NUL included */
    uint8_t  tok[16];                    /* esp_fill_random through a->rng */
    uint8_t  caller[8];                  /* the caller's id, never its slot index */
    uint8_t  peer[16];                   /* IPv4 as ::ffff:a.b.c.d; Owner question 2 */
    int64_t  born_ms, last_ms;           /* the monotonic clock, as the pairing's 30 s/120 s */
} orb_page_sess_t;                       /* 80 B with padding */
```

A member `orb_page_sess_t pages[ORB_AUTH_PAGE_SESSIONS]` of `orb_auth_t` (`orb_auth.h:107`), so it
lives in `s_auth` (`EXT_RAM_BSS_ATTR`, `main/net/orb_net.c:3054`) under `s_auth_mu`. It is **never
in the blob** (`orb_auth_blob_write` is unchanged and a test proves no session byte reaches it), so
a reboot starts with none. Keyed by the caller's **id**, not its index, because an index is reused
by the next pairing.

**Lifecycle.**

| event | sessions |
|---|---|
| open (§3.1), table full | the row with the oldest `last_ms` is replaced; its tab's next request is refused |
| any admitted page request | `last_ms = now` |
| `now - last_ms > IDLE` or `now - born_ms > MAX` | dead at the next look, row freed |
| the caller's id is no longer in the list, by any path | dead at the next look (**the guarantee**) |
| `orb_auth_remove_index` (`orb_auth.c:1286`), `orb_auth_paired_remove` (`:1467`) | that id's rows wiped at once (hygiene: frees rows) |
| `orb_auth_clear` (`orb_auth.c:469`, factory reset and `RESET ALL`) | all rows wiped |
| reboot | gone (RAM only); `a->boot` changes too |

The "next look" rule means every check re-runs `find_id` (`orb_auth.c:176`) on the session's
caller id, so a future removal path that forgets to wipe still cannot leave a page open.

### 3.3 The gate (amends K2 §8 step 3, `orb_auth.c:682-685`)

`orb_auth_req_t` (`orb_auth.h:178`) gains `const char *page_tok` (the `X-Orb-Page` header as sent,
NULL when absent) and `uint8_t peer[16]; bool peer_ok` (the socket's remote address;
`peer_ok == false` when the glue could not read it). The verdict (`orb_auth.h:191`) gains
`int page` (session row admitted, -1 for none).

For `cls == ORB_AUTH_PAGE`, after step 1's host check (which stays first) and step 2, the core
parses the target itself (≈30 lines, no dependency on `main/page/`; an agreement test pins it
against `orb_page_parse_uri`/`orb_page_parse_api` over gal5's URI corpus):

| request | where the token is | no live session for (slug, token, peer) | live session |
|---|---|---|---|
| `GET /apps/<slug>[/…]` | the first segment after the slug | **pass, `page = -1`** (the page server redirects, §3.4; no byte of the app is served) | pass, `page = row` |
| `OPTIONS /api/v1/apps/<slug>/<rest>` | none (browsers send none) | pass, `page = -1` (the preflight says only "this route exists", gal5 §3.4) | — |
| `GET`/`POST /api/v1/apps/<slug>/<rest>` | `X-Orb-Page` | **403 `page_closed`** | pass, `page = row` |

"Live session for (slug, token, peer)": a used row whose slug equals the parsed slug byte for byte,
whose token equals the presented 32 lowercase hex **in constant time** (`orb_ct_eq`, every row
compared so the time does not say which row matched), whose peer equals `r->peer` with
`r->peer_ok`, whose caller id is still listed, and which is not expired. The query string is never
read for a token. K2 headers sent on a page request (the hub's transport signs everything,
`internal/orbnet/sign.go:100`) are ignored on this class, as today: no nonce is spent.

**No other class reads `page_tok`.** An OS route with `X-Orb-Page` and no signature is 401
`unpaired`, exactly as without it.

New codes (K2 §8's table, `orb_auth_sentence` at `orb_auth.c:68`, Go `refusal`):

| code | status | error |
|---|---|---|
| `page_closed` | 403 | `this page has closed: open the page from the orb's settings or from Orb Manager` |
| `no_page` | 404 | `this app has no page on this orb` |
| `sd_busy` | 503 | `the card is busy: try again in a moment` |
| `no_address` | 503 | `the orb could not read this request's address: try again` |

As built (pa-1): the SD card's busy answer is `sd_busy`, not `card_busy` — §8 already names
`card_busy` (409, a card on the glass) and one code cannot carry two statuses; `no_address` is
case 24's fail-closed open when the glue cannot read the peer. Both tables (MSGS[], Go's
`Refusals`) append these four rows in this order, and the Go parity test reads them from here.

`page_closed`'s sentence keeps the phrase "open the page from the orb's settings", the hub's
existing stale marker (`tools/orb-manager/pageproxy.go:82`, matched at `:1013`).

A refused page request that still has a body to come is **aborted, not drained** (gal5's
T-big-body; `gate_answer_refusal`, `orb_net.c:3283`, does not abort): in `h_gate`'s refusal branch
(`orb_net.c:3401-3410`), `v.cls == ORB_AUTH_PAGE && rq.content_len > 0` → answer, then
`orb_page_os_abort(req)` (`main/page/orb_page_os.h:70`) and `ESP_FAIL`.

### 3.4 The page server (amends gal5 §3.2-§3.4)

- `h_gate` hands the pass to the page server before calling a page row (`orb_net.c:3442-3446`):
  `orb_page_set_pass(slug, tok_hex)` with the admitted row's slug and token, or
  `orb_page_set_pass(NULL, NULL)` for `page = -1`. Two `EXT_RAM_BSS_ATTR` statics in `orb_page.c`;
  the httpd is one task (`orb_net.c:3060-3062`), the same posture as `s_gate_idx`.
- **The token table goes.** `s_tok`, `tok_peek`, `tok_need` (`orb_page.c:117-170`) are deleted;
  the page server mints nothing.
- `GET /apps/<slug>` and `/apps/<slug>/` (ENTRY): after the existing 404/503 checks,
  **302 `Location: /#open=<slug>`** (no CORS, as every 302 here). It no longer calls `tok_need` or
  `orb_page_os_presence`.
- DIR/FILE (`orb_page.c:578-588`): `seg_is_tok` becomes "a pass is set, its slug is `u.slug`, and
  its token equals `u.seg`". Otherwise 302 `/apps/<slug>/` as today (which then sends the browser
  to `/#open=<slug>`). `orb-page.js` is generated with the pass's token
  (`orb_page_js`, `orb_page_rules.c:339-344`, text unchanged).
- `orb_page_owner_ok(req)` (`orb_page.c:675`) becomes: a pass is set and its slug equals the slug
  `orb_page_h_api` parsed. `orb_page_gate`'s token compare stays, against the pass's token, so the
  page server refuses on its own what the core already refused. In `orb_page_os_gate` the seam
  stays `true`: the K2 signature already judged every OS route.
- The gal5 Origin rules, the preflight, the registry, CSP, CORS, `Referrer-Policy` and `no-store`
  do not move.

### 3.5 The orb's page (`main/net/settings.html`)

- **The Open button** (`settings.html:1886-1893`): on click, synchronously
  `w = window.open("", "_blank")` (a popup opened after an `await` is blocked on iOS), then
  `w.opener = null`, then the signed `call("/api/v1/pages/open", POST, {"slug"})` through
  `orbFetch` (`settings.html:690`); on 200 `w.location.replace(url + look hash)`; on any refusal
  `w.close()` and the orb's sentence in the row. `noopener` is replaced by the explicit null
  because a `noopener` open returns no handle.
- **`#open=<slug>`** on load (beside `showTab`, `settings.html:2507`): slug checked against
  `[a-z0-9_]{1,23}`; paired → the signed open, then `location.replace(url)` (same tab, no popup);
  unpaired → the pairing screen with one line, "Pair this phone to open <title>'s page." After a
  successful pairing it continues to the page. The hash is cleared with `history.replaceState`
  either way. It is the bookmark path: a saved `/apps/gallery/` keeps working on a paired phone.
- `pageOf` (`settings.html:1753`) still reads `"page"` from `/api/v1/apps/settings` to decide
  whether the button exists; the URL it returns is no longer navigated to.

### 3.6 Orb Manager hosts the page (amends gal7-5 §2)

- `pageDialEntry`'s scrape (`pageproxy.go:228-255`, unsigned follow of `/apps/<slug>/`) is
  replaced by `pageOpen`: `POST /api/v1/pages/open` through the device client, which signs it
  (`orbnet.SetSigner`, `internal/orbnet/sign.go:42`), then `pageTokenFromURL` (`pageproxy.go:207`)
  on the answer's `url`, then the document `GET` of that URL. The memo (`pageTokenTTL`, 5 min,
  `pageproxy.go:66`) stays below the idle expiry.
- A `page_closed` code, or the old sentence (`pageStaleSentence`), means "open again" — the
  existing stale retry (`pageMember`, `pageproxy.go:762`) calls `pageOpen` where it re-scraped.
- The hub's session is bound to the hub's address; the browser never sees it (gal7-5 §3, the hub
  rewrites `orb-page.js` with its own per-app credential — unchanged).
- **Old firmware: no fallback** (owner, 2026-11-22: new firmware comes with a new Orb Manager).
  An open answered 403 `forbidden` (an unknown route is `NEVER` on a K2 orb) or 404 is refused
  like any other refusal: the pane shows `editorRefused` with a sentence saying the orb's OS must
  be updated to open its app pages. The scrape (`pageDialEntry`) is deleted, not kept.
- An unpaired hub (no `Pairing` for that orb) cannot open: the pane shows `editorRefused`
  (`editor.go:607`) with the orb's sentence. It does not fall back to the scrape.

### 3.7 Unpaired and setup boots

No session without a signed open, so an orb with an empty list serves no page at all (Owner
question 6). During a setup boot the F16 portal (`orb_auth.c:660-673`) still runs before
everything, and the entry's 302 to `/#open=` lands on the orb's page, which pairs first.

## 4. Threat model

The asset: an app's data reached through its page routes (the gallery: every photo, upload,
delete, albums) and the page's own capability. The attacker set and what they get **after** this
design:

| attacker | before | after |
|---|---|---|
| any LAN client, unpaired (a guest phone, a compromised IoT box, a script) | reads and writes every page app's data | the entry redirects to `/#open=`; every app route 403 `page_closed` |
| a web page the owner visits (CSRF, no-cors, forms) | as gal5 §3.6: no token, refused | unchanged: no token; `X-Orb-Page` forces a preflight; open needs a signature |
| DNS rebinding | 421 (host check) | 421 |
| app B's sandboxed page | its own app only (gal5 §3.6) | the same, and now it also cannot mint: the open is an OS route (`Origin: null` → 403) and unsigned (401), and the orb's pairing key is in the orb origin's storage, out of an opaque origin's reach |
| app B's page navigates itself to `/#open=A` | — | the user's own paired page opens A in that tab; B's script is gone with the navigation; nothing is gained |
| a removed phone (lost, sold) holding an open tab | kept the token for the boot | its next request is refused |
| a passive sniffer on the Wi-Fi (plain HTTP) reading a session URL | free use of the token | refused from any other address; **residual**: an attacker who also takes over the victim's IP (ARP spoofing) within the idle window — HTTPS on the orb is out of scope |
| someone holding the phone (history holds the tokened URL) | — | works until idle or reboot; that is the owner's phone (accepted) |
| a paired caller flooding opens | — | evicts other tabs (LRU); a paired caller is trusted with far more |
| a guess of a session | 2^128 | 2^128, constant-time compare |

## 5. Hostile cases (acceptance): each is a test with this outcome

C = `tools/host_auth_test.py` (the core), P = `tools/host_page_test.py` (page server on the fake
httpd), G = `tools/host_auth_gate_test.py` (wiring), S = `tools/host_settings_page_test.py` /
`host_page_auth_test.py` (the orb's page under node), Go = `internal/orbauth` and `orbfake`,
H = `pageproxy_test.go`, B = the bench on Gold.

| # | case | outcome | where |
|---|---|---|---|
| 1 | unsigned `GET /apps/gallery/` | 302 `/#open=gallery`; no session row created | C, P, Go, B |
| 2 | unsigned POST `/api/v1/apps/gallery/delete-all`, no token | 403 `page_closed`, handler never runs | C, P, Go, B |
| 3 | the same with v1.9.0's style of token (32 hex never issued) | 403 `page_closed` | C, Go |
| 4 | unsigned `POST /api/v1/pages/open` | 401 `unpaired` | C, Go, B |
| 5 | signed open by a phone, then the page and `list` from the same IP | 200; `orb-page.js` carries the session; files and routes 200 | C, P, Go, S, B |
| 6 | that session's token on another app's route (`/api/v1/apps/pagefix/echo`) and directory | 403 `page_closed`; directory 302 | C, P, Go |
| 7 | that session's token as `X-Orb-Page` on an OS route (`/api/v1/apps/install`, `/api/v1/sd/rm`) | 401 `unpaired` | C, Go |
| 8 | the session URL replayed from another IP | files 302 to entry; routes 403 | C, Go, B |
| 9 | the phone's pairing removed (Settings press, `paired/remove`, a wipe that skips the hook) | next request 403 / 302; rows freed | C, Go, B |
| 10 | factory reset, then the old URL | refused (rows gone, boot changed) | C, B |
| 11 | reboot, then the old URL | refused; open again → a new token | C (boot), B |
| 12 | idle past `IDLE` / born past `MAX` (fake clock) | refused; a request at `IDLE - 1 ms` is admitted and refreshes | C, Go |
| 13 | 17 opens by distinct (caller, slug, IP) | the oldest-used row is replaced; never more than 16 rows | C, Go |
| 14 | re-open by the same caller, slug, IP | the same token, `last_ms` refreshed, one row | C, Go |
| 15 | open with bad slug / missing slug / non-JSON / 600 B body | 400 / 400 / 415 / 413 | C, Go |
| 16 | open for an installed app with no page; card busy | 404 `no_page`; 503 `sd_busy`, `Retry-After: 5` | P (glue), Go |
| 17 | open by a signed API key with every scope; by a bearer key | 403 `forbidden` | C, Go |
| 18 | `Host: evil.example` on `/apps/...` and on open | 421 `wrong_host` | C, Go |
| 19 | `Origin: https://evil.example` with a live token on an app route | 403 (page server, unchanged) | P |
| 20 | `X-Orb-Page` 33 chars / 31 chars / uppercase hex / 200 chars | 403 `page_closed`, no overflow | C, P |
| 21 | token in `?t=` or `?X-Orb-Page=` only | 403 / 302 | C |
| 22 | refused 600 KB POST to `add` | the connection is reset, not drained | G, B |
| 23 | the preflight with no token | 204 for a registered route, 404 otherwise; no data | P |
| 24 | peer address unreadable (`peer_ok = false`) | open 503, page requests refused: fail closed | C, G |
| 25 | `orb_auth_blob_write` after opens | byte-identical to the blob with no opens | C |
| 26 | core's slug/token parse vs `orb_page_parse_uri`/`_api` over gal5's URI corpus | agree on every URI | P |
| 27 | hub: open signed, relay works, `page_closed` → one re-open and resend; old firmware → refused with the update sentence, no scrape | as stated; the orb's token never in a browser byte | H |
| 28 | orb page: Open button → one signed POST, window navigated; refusal → window closed, sentence shown; `#open=` paired → page; unpaired → pairing line | as stated | S |
| 29 | DIRAM of the image | not above edd63467's 223379 B (`idf.py size`) | B |

## 6. Tests to write

- **C core (`host_auth_test.py`)**: a `t_page_sessions` section — cases 1-4, 6-15, 17, 18, 20,
  21, 24, 25 — and mutants that must bite: skip the peer compare, skip the slug compare, skip
  `find_id` at check time, compare the token with early exit (a timing harness is out of reach;
  the mutant is a lint that `orb_ct_eq` is the only compare), keep a session in the blob, never
  expire, evict the newest row, accept the token from the query.
- **Shared cases**: `tests/fixtures/page-auth-cases.json` — a list of
  `{state: [opens…], clock_ms, request: {method, target, page_tok, peer}, want: {status, code, page}}`
  written in step 1 and run by **both** the C suite and Go (`orbauth.TestPageCases`), the way
  `k2-auth-vectors.json` pins the crypto for three languages.
- **Page server (`host_page_test.py`, the httpd half)**: the pass replaces the token table; entry
  302 to `/#open=`; DIR/FILE with a pass for another slug; `owner_ok` refuses a mismatched slug;
  `orb-page.js` carries the pass's token; the lint that `tok_need` and `s_tok` are gone; case 26.
- **Wiring (`host_auth_gate_test.py`)**: `gate_collect` reads `X-Orb-Page` into a PSRAM buffer
  and the peer address; `orb_page_set_pass` runs before every page row and is cleared for
  `page = -1`; the abort on a refused page body; the open route's row and class.
- **Go (`internal/orbauth`)**: `ClassOf("/api/v1/pages/open","POST") == ClassPageOpen`, the
  `Routes` table/enum order mirrors C, `Verifier` sessions and `Gate` (cases via the shared JSON),
  `Allowed` for keys. **`orbfake`**: `/api/v1/pages/open` answered by the same `Verifier`, and its
  page routes (if any are faked) gated by it.
- **Hub (`pageproxy_test.go`)**: the `pageFake` (`pageproxy_test.go:351`) learns the open route
  and refuses unsigned entries the new way; tests for case 27, and that `pageDialEntry`'s unsigned
  follow is used only after an old-firmware answer.
- **Orb page (`host_settings_page_test.py`)**: case 28 under node with a stubbed `fetch` and
  `window.open`.

## 7. Steps (each < ~1500 lines of diff)

| step | owns | size | verify |
|---|---|---|---|
| pa-1 core | `orb_auth.c/.h` (table, parse, check, open verb, wipes, codes, `PAGEOPEN` row), `host_auth_test.py`, `tests/fixtures/page-auth-cases.json` | ~900 | `python3 tools/host_auth_test.py` and `--mutations` |
| pa-2 Go mirror | `internal/orbauth`, `internal/orbfake` | ~800 | `go test ./internal/orbauth/ ./internal/orbfake/` |
| pa-3 firmware glue (**hard**) | `orb_net.c` (collect, `h_pages_open`, pass, abort), `main/page/orb_page.c/.h`, `host_page_test.py`, `host_auth_gate_test.py` | ~700 | `make check-host` (full) + `idf.py build` + DIRAM ≤ baseline |
| pa-4 orb page | `settings.html`, `host_settings_page_test.py`, `host_page_auth_test.py` | ~300 | those two suites |
| pa-5 hub (**hard**, last) | `pageproxy.go`, `pageproxy_test.go`, `README.md` paragraph | ~600 | `go test ./...` in `tools/orb-manager` + `make check-host` |
| bench | Gold: cases 1, 2, 4, 5, 8-11, 22, 29 with `tools/bench/orbsign.py`, a phone and Orb Manager | — | the orchestrator |

pa-3 also updates the comments that say rule 2 is not built (`orb_auth.c:321-327`,
`orb_auth.h:71`, `orb_page.h:63-74`, `orbauth.go:692-695`) and plan §69 rule 3's "until" gets a
dated line naming this design. Nothing in `apps/`, `apps/sdk/` or any `.orbapp` changes.

## 8. Memory

- **Internal RAM: no growth.** The table is in `s_auth` (PSRAM); the `X-Orb-Page` buffer joins
  `gate_collect`'s PSRAM statics (`orb_net.c:3188`, 40 B); the page pass is two
  `EXT_RAM_BSS_ATTR` statics; new sentences are `const` (flash). The request struct grows by
  ~24 B on the httpd task's existing stack. pa-3's gate is `idf.py size` DIRAM ≤ 223379 B
  (edd63467's figure).
- **PSRAM:** +1,280 B (16 × 80) in `s_auth`, −456 B for the deleted `s_tok`
  (8 × (24 + 33)): about +0.8 KB net.

## 9. Migration (apps and pages already installed)

- **Apps:** nothing to reinstall. `.orbapp` files, page members, the registry and `orb-page.js`'s
  text are unchanged; only where the token comes from changes.
- **Bookmarks / home-screen links** to `/apps/<slug>/` now go through `/#open=` and work on a
  paired phone; tokened URLs from before the update are dead anyway (the OTA reboots).
- **The orb's page** ships inside the firmware, so it always matches.
- **Orb Manager:** a pre-pa-5 hub against new firmware gets a 302 to `/#open=` from its scrape and
  shows `editorRefused` ("carries no boot token", `pageproxy.go:252`) until it is updated; a pa-5
  hub against old firmware refuses app pages and says to update the OS (§3.6, no fallback). The hub
  and the OS ship together in one release.
- **Third-party scripts** that scraped the entry (none known; #27 is undesigned) stop working by
  design; a signed caller can open a session and use `X-Orb-Page` with no Origin.

## 10. Named omissions

- HTTPS on the orb (the residual in §4's sniffer row).
- API keys opening pages, and #27's non-browser clients of app routes (Owner question 3).
- A per-page "close" button or a list of open sessions in Settings PAIRED.
- `connect-src` for pages (gal5 §3.6's exfiltration row) is unchanged.

## Owner rulings (greg, 2026-11-22)

- **This blocks the release that ships K2 pairing** (the release after v1.9.0).
- Q1 lifetime: **30 min idle, 12 h max.** Q2 bind to client IP: **yes.** Q3 API keys: **no, persons
  only.** Q4 bare `/apps/<slug>/`: **302 to `/#open=<slug>`.** Q6 no pairings: **closed.** Q7 table:
  **16, LRU.**
- Q5 hub fallback to the scrape: **no.** New firmware comes with a new Orb Manager; the scrape is
  deleted (§3.6, §9).

## Owner questions (as asked; answered above)

1. **How long does an open page live?** Recommended: **30 min idle, 12 h at most**, both on the
   monotonic clock; every request refreshes idle. A photo session rarely idles 30 minutes; a tab
   left open overnight should need a tap to reopen.
2. **Bind a session to the client's IP?** Recommended: **yes.** It turns a sniffed URL from "a key"
   into nothing, costs 16 B a row, and a phone's LAN address does not change mid-visit. The price:
   a phone that changes networks mid-session (Wi-Fi to the orb's hotspot) taps Open again.
3. **May signed API keys open pages?** Recommended: **not in this slice** — persons only (manager,
   phone, sdk). When #27 is designed, a key with an explicit new `pages` scope, not `apps` (which
   means installing).
4. **What does a bare `/apps/<slug>/` do?** Recommended: **302 to `/#open=<slug>`**, so a bookmark
   on a paired phone still works and an unpaired one is led to pairing. The alternative is a
   plain 403 sentence.
5. **Should the hub fall back to the old scrape against pre-rule-2 firmware?** Recommended:
   **yes, until the hub's minimum OS is the one with this change**, then delete the fallback. It
   only ever reaches an orb that is already open to the whole LAN.
6. **An orb with no pairings at all: pages closed?** Recommended: **closed.** Pairing is one press
   on the glass and the orb's page offers it right there; an "open until first pairing" mode is
   exactly the window an unpaired LAN guest would use.
7. **Sixteen open sessions, oldest evicted.** Recommended: **16.** 8 callers × 2 apps open at once
   is beyond the realistic use; eviction only ever closes the least recently used tab, which then
   reopens with a tap.
