# WM: moving an orb to another network, and pairing by invite (W1 to W4, v1.9.16)

The binding contract for every WM step (`wm-1` … `wm-6`). It builds the owner's rulings in
`docs/specs/wifi-move-design.md` W1–W4 (W5 is done elsewhere) on top of K2
(`docs/specs/k2-design.md`) and K2b (`docs/specs/k2b-design.md`), which stay binding wherever this
file does not change them. Nothing here may be changed by a step. A step that needs a detail this
file does not settle stops and reports it (`blocked`) rather than inventing one.

## 0. Words and shape

- Every sentence a person reads is an entry of a words file: the orb's pages and the glass in
  `main/net/words.en.json` (`orb.settings.*`, `orb.err.*`, and the new `orb.glass.*`), Orb Manager
  in `tools/orb-manager/web/words.en.js` (`hub.wifi.*`). §7 has every new sentence, verbatim. No
  em dash (U+2014) and no en dash (U+2013) in any new entry.
- Hex on the wire is lower case. Every MAC, proof, secret or invite comparison is constant time.
- Clocks: the try and the invite run on the monotonic millisecond clock (`esp_timer` on the orb),
  never the wall clock.

## 1. W1, the safe switch (firmware)

### 1.1 Doors

**`POST /api/v1/wifi/join`** keeps its class (`WIFI_SETUP`: open during a setup boot, a person
caller's otherwise) and its body (`ssid`, `pass`, `tz`, `name`, ≤ `JOIN_BODY_MAX` = 320 bytes).

- **During a setup boot** (`s_setup_boot`) it behaves exactly as today (`{"state":"joining"}`), with
  one tightening for every boot: a `pass` key that is present but does not fit (`json_str` refuses
  it: over 64 bytes) is **400** `{"error":"password rejected","code":"pass_rejected"}`. Today it is
  silently read as an open network.
- **On a running orb** (not a setup boot) it is a **try** (§1.2). Checks, first failure answers:
  413 `body_too_large`, 400 `ssid_required`, then the creds rule
  `orb_wtry_creds_why` (§1.3) → 400 `pass_rejected` (or `ssid_required`), then today's
  `tz_rejected` / `name_rejected`, then **409**
  `{"error":"the orb is already trying a network; wait for its answer","code":"wifi_trying"}`
  while a try is `trying` or `returning`. Then tz and name are applied as today, the try starts
  (state `trying` at once), and the answer is **200**
  `{"state":"trying","ssid":"<new>","from":"<old>","limit_s":30}` (sent before the radio moves,
  with today's 250 ms flush delay).

**`GET /api/v1/wifi/try`** (new; class **`WIFI`**: a signed person caller, never a key, never open,
not even in a setup boot) → **200**, `Cache-Control: no-store`, one of:

```
{"state":"idle"}
{"state":"trying","ssid":"<new>","from":"<old>","left_s":<0..30>}
{"state":"joined","ssid":"<new>","ip":"<a.b.c.d>"}
{"state":"returning","ssid":"<new>","from":"<old>","why":"<why>"}
{"state":"back","ssid":"<new>","from":"<old>","ip":"<a.b.c.d>","why":"<why>"}
```

`<why>` is the station's reason word (`reason_name()` in `orb_net.c`, e.g. `wrong-key`,
`no-ap-found`, `auth-fail`; `code-<n>` for an unnamed one) for a try the network refused, or
`no-answer` for a try that ran out of time. SSIDs in JSON escape `"` and `\` as `\"` and `\\` and
drop every byte below 0x20 and 0x7f. `joined` and `back` stay readable until the next try (they
are what the caller came back to read).

**`GET /api/v1/wifi/scan`** is unchanged (class `WIFI_SETUP`, so signed on a running orb; it
already scans while connected), except: while a try is `trying` or `returning` it answers **409**
`{"error":"the orb is already trying a network; wait for its answer","code":"wifi_trying"}` and
starts nothing.

**Serial `PROV <hex ssid> <hex pass>`** on a running orb is the same try: busy → it prints
`PROV-NAK trying` (instead of `PROV-ACK`) and starts nothing; otherwise today's `PROV-ACK` and the
try. During a setup boot it is unchanged. **Serial `TRY`** (new, no operand) prints one line
`TRY-STATE <json>` where `<json>` is exactly `GET /api/v1/wifi/try`'s body. Each transition of a
try (§1.2) prints one line `WIFI-TRY <json>` (the state after the transition), through `ESP_LOGI`
like the other serial answers. No password ever reaches a log line.

The hotspot (`POST /api/v1/reprov`, the glass's "Set up again") is unchanged: the last resort.

### 1.2 The try (states)

```
idle ──start──▶ trying ──lease──▶ joined                      (the new pair is committed)
                  │
                  ├─ 2nd refusal by the new network ─┐
                  └─ 30 s without a lease ───────────┴─▶ returning ──old lease──▶ back
```

- `start` (a door above): records `ssid` (new) and `from` (the stored network's SSID, from a RAM
  mirror of `storage`'s `ssid`), `t0 = now`, refusals 0, and answers "apply the new pair". The glue
  then does today's `NET_CMD_JOIN` work (pending pair, `s_joining`, apply, connect). The new pair is
  **not** written anywhere until `joined`.
- A **refusal** is a `WIFI_EVENT_STA_DISCONNECTED` whose reason is not self-inflicted
  (`sta_leave_is_self_inflicted`). The **second** refusal while `trying` → `returning` (why = that
  refusal's reason word).
- `ORB_WTRY_LIMIT_MS` = **30000** after `t0` with no lease while `trying` → `returning`
  (why `no-answer`).
- Entering `returning` owes one "apply the old pair": on the radio task the glue clears the pending
  pair and `s_joining`, sets `s_assoc_fails = 0`, reads the stored `ssid`/`pass` from `storage`
  (unchanged, because nothing was committed) and applies them. The core hands that duty out
  **once** (`orb_wtry_old_due`), so a duplicate tick cannot apply twice.
- A **lease** while `trying`, or while `returning` before the old pair was applied (the new
  network answered just as the limit passed), → `joined`: the core says commit, and the glue
  commits the pending pair through today's `NET_CMD_STORE_CREDS`. A lease while `returning` after
  the old pair was applied → `back` with that address.
- `returning` with no old lease simply stays `returning`: the ordinary ladder keeps retrying the
  stored network, and the rescue (reboot into setup after `CONFIG_ORB_NET_AP_RESCUE_FAILS`
  refusals) applies to it exactly as today. While `trying`, refusals never post the rescue.
- `joined` raises the glass's "moved" flag once (§3).
- A setup boot never uses the try; the try never touches the hotspot.

### 1.3 The core: `main/net/orb_wtry.c` / `.h` (new, pure C, no IDF include)

```c
#define ORB_WTRY_LIMIT_MS  30000   /* a try with no address by then goes back (§1.2) */
#define ORB_WTRY_REFUSALS  2       /* ...or after this many refusals by the new network */
enum { ORB_WTRY_IDLE = 0, ORB_WTRY_TRYING, ORB_WTRY_JOINED, ORB_WTRY_RETURNING, ORB_WTRY_BACK };
enum { ORB_WTRY_DO_NOTHING = 0, ORB_WTRY_DO_APPLY_NEW, ORB_WTRY_DO_COMMIT, ORB_WTRY_DO_APPLY_OLD };

typedef struct {
    uint8_t st, refusals;
    bool    old_owed, old_applied, moved;
    char    ssid[33], from[33], ip[16], why[24];
    int64_t t0;
} orb_wtry_t;

void orb_wtry_init(orb_wtry_t *t);
/* NULL when the pair may be tried, else the code: "ssid_required" (empty, over 32 bytes, or a
 * byte below 0x20 or 0x7f) or "pass_rejected" (not empty and not 8..63 bytes free of bytes below
 * 0x20 and 0x7f, and not exactly 64 hex digits). */
const char *orb_wtry_creds_why(const char *ssid, const char *pass);
bool orb_wtry_busy(const orb_wtry_t *t);                       /* trying or returning */
int  orb_wtry_start(orb_wtry_t *t, const char *ssid, const char *from, int64_t now); /* DO_APPLY_NEW, or -1 busy */
int  orb_wtry_lease(orb_wtry_t *t, const char *ip, int64_t now);          /* DO_COMMIT or DO_NOTHING */
int  orb_wtry_refused(orb_wtry_t *t, const char *why, bool self_inflicted, int64_t now); /* DO_APPLY_OLD or DO_NOTHING */
int  orb_wtry_tick(orb_wtry_t *t, int64_t now);                 /* DO_APPLY_OLD or DO_NOTHING */
bool orb_wtry_old_due(orb_wtry_t *t);    /* true once per entry into returning; marks it applied */
bool orb_wtry_moved_take(orb_wtry_t *t, char ip[16]);          /* true once after joined */
int  orb_wtry_json(const orb_wtry_t *t, int64_t now, char *out, size_t cap); /* §1.1's body; length, or -1 */
```

The glue holds one `orb_wtry_t` behind one mutex; every caller (httpd, the event loop's `on_ip` /
`on_wifi`, the radio task, the glass's accessor) takes it.

## 2. W4, invites (auth core, firmware doors)

### 2.1 Routes (all `Content-Type: application/json` else 415 `json_only`, body ≤ 512 else 413, the
exact keys listed else 400 `bad_request`; class **`PAIRADMIN`**, so a signed person caller only)

1. `POST /api/v1/pair/invite` `{}` → **200**
   `{"id":"<16 hex>","wrapped":"<32 hex>","expires":120}`, and the response header
   `X-Orb-Nonce: <this request's nonce>` (as `/api/v1/keys` does). The orb makes an 8-byte id and a
   **16-byte** invite (`rng`), remembers the minter's caller **id** (8 bytes), and starts the
   120 s life. `wrapped` = invite XOR the first 16 bytes of
   SHA-256("GORB-WRAP-1" ‖ minter's secret ‖ the invite id as its 16 ASCII hex chars ‖ the
   request's `X-Orb-Nonce` as its 32 ASCII hex chars) — K2 §5's mask, cut to 16 bytes. The invite
   itself never crosses the network in the clear.
   - **One live invite at a time.** A mint replaces any invite there is (live or used, whoever
     minted it, the glass's included): the old one is dead from that moment.
   - The core refuses a key caller again with **403** `forbidden` (a second wall behind the class).
2. `POST /api/v1/pair/invite/wait` `{"id":"<16 hex>"}` → **200** `{"state":"waiting"}` while
   live; **200** `{"state":"used","name":"<the new caller's name>"}` once used (answerable for 30 s,
   `ORB_AUTH_PAIRED_KEEP_S`); **410** `no_invite` for an id that is not this caller's live or used
   invite (unknown, another caller's, cancelled, replaced, expired, burned by a wrong proof).
3. `POST /api/v1/pair/invite/cancel` `{"id":"<16 hex>"}` → **200** `{"state":"cancelled"}` for
   this caller's live invite (it dies); **410** `no_invite` otherwise.

### 2.2 Pairing with an invite (amends K2 §3 step 2)

`POST /api/v1/pair/reveal` gains one optional key: `{"pair","pub","proof":"<64 hex>"}`. Without
`proof` it is exactly K2's reveal (the six digits, the knob). With it, in this order:

1. K2's checks as today: unknown or not-begun pairing → 410 `no_pairing`; commitment mismatch →
   400 `bad_commit` (pairing dropped); all-zero shared → 400 `bad_key` (dropped). The invite is
   untouched by these.
2. No live invite (none minted, expired, cancelled, used, burned) → **410** `no_invite`, the
   pairing dropped.
3. 8 callers already → **409** `full`, the pairing dropped, the invite untouched.
4. `proof` compared, constant time, with
   `HMAC-SHA256(key = the 16 invite bytes, msg = "GORB-INVITE-1" ‖ pair id (8 bytes) ‖ pkC (32) ‖
   pkO (32) ‖ the name as begin carried it (its UTF-8 bytes, no terminator))`.
   - Mismatch → **403** `bad_proof`, the pairing dropped **and the invite burned** (one guess per
     invite).
   - Match → the invite is **used** (it can never pair again), the caller is created exactly as a
     knob-confirmed pairing creates it (kind, device, person scopes, `secret` = K2 §3 step 5's
     derivation), the pairing goes to K2's `paired` state, the glass's "paired" note is raised
     with the caller's name (§3.2), and the answer is **200** `{"state":"paired","id":"<16 hex>"}`.
     No card on the glass, no press (owner). A `pair/wait` afterwards answers `paired` as for a
     knob pairing.

### 2.3 The core (`main/net/orb_auth.c` / `.h`)

Fields appended to the end of `orb_auth_t` (RAM only, never in the blob): `i_st`
(`ORB_INVITE_NONE`, `ORB_INVITE_LIVE`, `ORB_INVITE_USED`), `i_id[8]`, `i_key[16]`, `i_owner[8]`
(the minter's id; all zero for the glass), `i_glass` (bool), `i_begin`, `i_used_at` (ms),
`i_name[ORB_AUTH_NAME_MAX + 1]` (the user's name), and the note `n_name[ORB_AUTH_NAME_MAX + 1]`
with `n_up` (bool).

```c
#define ORB_AUTH_INVITE_TTL_S 120
enum { ORB_INVITE_NONE = 0, ORB_INVITE_LIVE = 1, ORB_INVITE_USED = 2 };
int  orb_auth_invite_mint  (orb_auth_t *a, int caller, const char *nonce_hex, bool json_ct,
                            const char *body, size_t n, int64_t now, char *out, size_t cap);
int  orb_auth_invite_wait  (orb_auth_t *a, int caller, bool json_ct, const char *body, size_t n,
                            int64_t now, char *out, size_t cap);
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
```

`now` is the monotonic ms clock. Pruning: a live invite past 120 s, a used one past 30 s, and a
live or used invite whose minter is no longer in the paired list (removed on the dial or the LAN)
→ `NONE`. `orb_auth_clear` and `orb_auth_purge_epoch` (when the minter goes) drop it. The invite
key is wiped (`orb_wipe`) whenever it dies.

### 2.4 New refusal codes (amends K2 §8's table; `MSGS[]` in C, the Go table, `orb.err.*`)

| code | status | error |
|---|---|---|
| `no_invite` | 410 | `that invite is not valid any more` |
| `bad_proof` | 403 | `the invite did not check out; ask for a new one` |

`wifi_trying` (409) and `pass_rejected` (400) are `orb_net.c` door refusals (literal JSON beside
`ssid_required`), with `orb.err.wifi_trying` = `the orb is already trying a network; wait for its
answer` and `orb.err.pass_rejected` = `password rejected`.

### 2.5 Route table (C `ROUTES[]`, Go `orbauth` table, every mirror that pins them)

| Route | Class |
|---|---|
| POST `/api/v1/pair/invite`, `/api/v1/pair/invite/wait`, `/api/v1/pair/invite/cancel` | `PAIRADMIN` |
| GET `/api/v1/wifi/try` | `WIFI` |

## 3. W3, the glass

### 3.1 The moved card (`main/menu/menu_view.c`, `main/input/input_router.c`)

When a try ends `joined` (`orb_net_wifi_moved_take`, true once), the glass mints its own invite
(`orb_net_invite_glass`) and puts up the **moved card**, forced over any page like the reset card
(the same router position, right after the reset gate; the share window, the confirm ask, a pairing
card and a reset card all outrank it). It shows:

- title `orb.glass.moved-title`;
- a QR code (LVGL's `qrcodegen`, ECC medium, version ≤ 6, the ABOUT painter's plane) for
  `http://<new address>/#invite=<32 hex>`;
- under it the address in words: `http://<new address>/`;
- the hint `orb.glass.moved-hint`.

It comes down, and gives the glass back to what was under it, on the first **physical** press or
turn (a long press too), after **120 s**, or when its invite stops being live (used by the phone
that scanned it, or replaced by a mint). Coming down cancels the glass's invite if it is still the
live one. A dimmed glass lights for it (`idle_dim_activity`).

### 3.2 The "paired" note

When `orb_net_paired_note_take` answers a name (an invite pairing, §2.2), the glass shows
`orb.glass.paired-note` with `{name}` filled, through `orb_link_badge_note(text, 4000)`.

### 3.3 Glass words

The glass's words are a C copy table (`orb_wtry_word(key)` in `orb_wtry.c`) of the `orb.glass.*`
entries of `main/net/words.en.json`, pinned both ways by a host test. `tools/orb_page_words.py`
exempts `orb.glass.*` from "an entry no page uses" (as it exempts `orb.boot.*`).

## 4. The orb's page (`main/net/settings.html`)

### 4.1 Change network (W1)

The Wi-Fi fold keeps its status row (`#wifi`) and replaces the "Set up again" row with:

- a row `orb.settings.wifi-change` with help `orb.settings.wifi-change-help` and a button
  `orb.settings.wifi-change` that opens the chooser;
- the chooser: a list of the orb's scan (`GET /api/v1/wifi/scan`, polled every 1.5 s while it says
  `scanning`, at most 20 s; a **Rescan** button sends `?fresh=1`), each row the SSID and a lock
  when not `open`; a password field with Show/Hide (hidden for an open network); **Try** and
  **Cancel**;
- **Try**: the page checks the password locally (§1.3's rule; `orb.settings.wifi-pass-rule`), asks
  `confirm(orb.settings.wifi-move-ask)` (the warning that this device may lose the orb), then
  `POST /api/v1/wifi/join {"ssid","pass"}` (signed). Then it polls `GET /api/v1/wifi/try` every 2 s
  for at most 90 s, network errors included (the orb is off this network during a try):
  - `back` → `orb.settings.wifi-back`; the chooser stays open for another go;
  - `joined` → `orb.settings.wifi-joined` with a link to `http://<ip>/`;
  - `returning` at the end of the 90 s → `orb.settings.wifi-returning`;
  - no answer at the end → `orb.settings.wifi-lost`;
  - a refusal of the join (409 `wifi_trying`, 400s) → the orb's own sentence (`orbSaid`).
- a last-resort row `orb.settings.wifi-hotspot` with help `orb.settings.wifi-hotspot-help` and the
  existing **Set up again** button and its existing confirm and `/api/v1/reprov` call.
- **Hosted** (`HOSTED`, Orb Manager's page): the whole Wi-Fi fold is hidden and none of its code
  runs a request (W2).
- One flow at a time (a generation counter, as `pairFlow`).

### 4.2 Pair new device (W4)

In the Paired devices fold: a row `orb.settings.invite` with help `orb.settings.invite-help` and a
button `orb.settings.invite`.

- Press → `POST /api/v1/pair/invite {}` (signed). The invite is `OA.unwrap16(wrapped, CUR.secret,
  id, orbSign.lastNonce)`; hosted, the relay already answers `{"id","invite","expires"}` (§5.3) and
  the page uses `invite` as given.
- The page draws a QR of `http://<location.host>/#invite=<32 hex>` (the page's own origin) on a
  `<canvas>` with its own encoder (§4.4), shows `orb.settings.invite-scan` and a **Close** button,
  and polls `/api/v1/pair/invite/wait` every 2 s: `used` → `orb.settings.invite-used` and the list
  reloads; 410 → `orb.settings.invite-ended`. **Close** (or leaving the fold, or a second press)
  sends `/api/v1/pair/invite/cancel` and clears the canvas. The invite lives only in a JS variable
  of that flow and the canvas; it is never stored, logged, put in the DOM as text, or sent.

### 4.3 Landing with `#invite=` (W3/W4)

At start, before anything is fetched: when `location.hash` is `#invite=<32 lower hex>`, the page
takes it into a variable and at once `history.replaceState` drops the fragment (any `#invite=` is
dropped, well-formed or not). Then:

- already paired at this origin (a stored `orbpair:v1` the orb accepts) → the invite is forgotten,
  nothing else happens;
- otherwise, on the unpaired view: `orb.settings.invite-pairing`, and the pairing runs with the
  invite: begin (name = the pair card's default name, kind `phone`, `device` as today), reveal with
  `proof` (§2.2), store the pairing on 200 `paired`, continue as a knob pairing does (`pairOk`).
  `no_invite` → `orb.settings.invite-gone`; `bad_proof` → `orb.settings.invite-bad`; both leave the
  ordinary **Pair this phone** card in place. Other refusals → the orb's own sentence.
- **The invite never leaves the page**: it is in no request's path, query, header or body; only
  the proof is sent.

### 4.4 The QR encoder

A port to JS, inside the page between `// ---- qr.js` and `// ---- end qr.js`, of the `qrcodegen`
C library already in the tree as LVGL's copy (`managed_components/lvgl__lvgl/src/libs/qrcode/`,
Project Nayuki, MIT; the glass's encoder): byte mode, ECC medium with boost, versions 1–10,
automatic mask. No new dependency: the same library, the page's copy. Its output is pinned, module
for module, to the C library's (§8).

## 5. Go twins and the hub's doors

### 5.1 `internal/orbauth`

Routes and codes of §2.4/§2.5; `InviteProof(invite, pairID, pkc, pko []byte, name string) []byte`;
`Unwrap16(wrapped, creatorSecret, id, nonceHex []byte) []byte`; on `*Session`: `InviteMint(c
*Caller, nonceHex string) (id string, wrapped []byte, e *Err)`, `InviteWait(c *Caller, id string)
(state, name string, e *Err)`, `InviteCancel(c *Caller, id string) *Err`, `InviteGlass() (hex
string)`, `InviteNoteTake() (name string, ok bool)`, and `PairRevealInvite(id, pubHex, proofHex
string) (callerID string, e *Err)` beside an unchanged `PairReveal`, with §2's rules and the same
knob clock.

### 5.2 `internal/orbfake`

Enforcing mode serves the invite routes and the proof through the Session. The fake's
`/api/v1/wifi/join` on a non-provisioning device is the try: a device field `TryRefuse
map[string]string` (SSID → why) makes a try end `back`; any other SSID ends `joined` at the
device's `TryIP` (default: its own address). `GET /api/v1/wifi/try` answers §1.1's shapes; the fake
moves `trying` to its end on the first read after `TryDelay` (default 0). Scan while trying → 409
`wifi_trying`.

### 5.3 The hub's doors

- `security.go`'s `/orb/` proxy allow-list gains GET `/api/v1/wifi/try`.
- `settingsdoor.go`'s relay (the hosted page): gains POST `/api/v1/pair/invite`,
  `/api/v1/pair/invite/wait`, `/api/v1/pair/invite/cancel`, and **loses** POST `/api/v1/reprov`
  (the hosted page has no Wi-Fi fold). On a 200 from `/api/v1/pair/invite` the relay unwraps with
  the hub's own secret for that orb and the nonce it signed with, and answers the page
  `{"id":"…","invite":"<32 hex>","expires":120}`: `wrapped` never reaches the page, the invite goes
  only to the hub's own page.

## 6. W2, Orb Manager's Wi-Fi panel (Firmware tab)

A block under the firmware rows of `#mn-fwcard`, its code in a new `web/wifi.js`:

- **Network route** (the orb has an address): **Change network** → scan through the hub's proxy
  (`/orb/<ip>/api/v1/wifi/scan`), pick, password, `confirm(hub.wifi.move-ask)`, then
  `/orb/<ip>/api/v1/wifi/join`, then poll `/orb/<ip>/api/v1/wifi/try` every 2 s for at most 90 s
  (§4.1's outcomes, in `hub.wifi.*` words). After `joined`, or no answer, Orb Manager looks for the
  orb by MAC: `/api/orb/where?mac=<mac>` every 3 s for at most 90 s; found at an address → it opens
  that orb (`openOrbByIP`) and says `hub.wifi.found`; not found → `hub.wifi.not-found`.
- **USB route** (the orb is on a cable, `current.port`): **Change network over USB** → the scan is
  `/api/orb/cmd {"port","command":"scan"}` (its `PROVSCAN` lines), the write is
  `/api/orb/cmd {"port","mac","command":"try","ssid","pass"}` (the firmware's `PROV` line, acks
  `PROV-ACK` or `PROV-NAK`), and the outcome is polled with `/api/orb/cmd
  {"port","command":"trystate"}` (`TRY` → `TRY-STATE <json>`) every 3 s for at most 90 s.
- The network route is offered first. The USB button shows only while a cable is attached; the
  plug-in sentence `hub.wifi.plug-in` shows only when the orb has neither an address nor a cable.
- The hotspot: `hub.wifi.hotspot` button → today's `/orb/<ip>/api/v1/reprov` with a confirm.
- `orbcmd.go` gains the two commands; nothing about `prov`, `scan` or `/api/provision` changes.

## 7. Words (verbatim)

`main/net/words.en.json`:

| key | text |
|---|---|
| `orb.settings.wifi-change` | `Change network` |
| `orb.settings.wifi-change-help` | `The orb looks for networks while it stays on this one. It keeps a new network only once it has an address there; if it gets none, it goes back to this one.` |
| `orb.settings.wifi-scanning` | `Looking for networks…` |
| `orb.settings.wifi-none` | `No networks found. Try Rescan.` |
| `orb.settings.wifi-rescan` | `Rescan` |
| `orb.settings.wifi-network` | `Network` |
| `orb.settings.wifi-password` | `Password` |
| `orb.settings.wifi-show` | `Show` |
| `orb.settings.wifi-hide` | `Hide` |
| `orb.settings.wifi-open` | `This network is open: no password.` |
| `orb.settings.wifi-try` | `Try` |
| `orb.settings.wifi-pass-rule` | `A Wi-Fi password is 8 to 63 characters, or 64 hex digits.` |
| `orb.settings.wifi-move-ask` | `Move the orb to "{ssid}"?\n\nA phone or computer that is not on "{ssid}" can no longer reach the orb. The orb's screen shows its new address for two minutes.` |
| `orb.settings.wifi-trying` | `Trying "{ssid}". The orb leaves this network for up to {n} seconds, so this page may stop answering for a while.` |
| `orb.settings.wifi-back` | `The orb could not join "{ssid}" ({why}) and is back on "{from}".` |
| `orb.settings.wifi-joined` | `The orb joined "{ssid}" at {ip}.` |
| `orb.settings.wifi-open-there` | `Open it there` |
| `orb.settings.wifi-returning` | `The orb could not join "{ssid}" ({why}) and is going back to "{from}".` |
| `orb.settings.wifi-lost` | `The orb did not come back to "{from}", so it most likely joined "{ssid}". Its screen shows its new address for two minutes.` |
| `orb.settings.wifi-scan-failed` | `The orb could not look for networks: {why}` |
| `orb.settings.wifi-hotspot` | `No network works?` |
| `orb.settings.wifi-hotspot-help` | `Set the orb up again from its own Wi-Fi hotspot: it restarts and its screen shows a code to join. Use this only when the orb can reach no network.` |
| `orb.settings.invite` | `Pair new device` |
| `orb.settings.invite-help` | `Shows a code another phone or computer scans to pair with this orb, with no press on the knob. The code works once, for two minutes.` |
| `orb.settings.invite-scan` | `Scan this with the new device's camera. It works once, for two minutes.` |
| `orb.settings.invite-close` | `Close` |
| `orb.settings.invite-used` | `Paired: {name}.` |
| `orb.settings.invite-ended` | `The code ran out. Make a new one to pair another device.` |
| `orb.settings.invite-pairing` | `Pairing with the code you scanned…` |
| `orb.settings.invite-gone` | `That code ran out or was already used. Ask for a new one, or pair with the knob below.` |
| `orb.settings.invite-bad` | `That code did not check out. Ask for a new one, or pair with the knob below.` |
| `orb.err.no_invite` | `that invite is not valid any more` |
| `orb.err.bad_proof` | `the invite did not check out; ask for a new one` |
| `orb.err.wifi_trying` | `the orb is already trying a network; wait for its answer` |
| `orb.err.pass_rejected` | `password rejected` |
| `orb.glass.moved-title` | `MOVED` |
| `orb.glass.moved-hint` | `scan to open and pair; press to close` |
| `orb.glass.paired-note` | `Paired: {name}` |

`orb.settings.wifi-help` changes to `The network the orb is on.` (the hotspot is no longer how to
move it). The existing `orb.settings.wifi-setup-again` and `orb.settings.wifi-setup-ask` stay.

`tools/orb-manager/web/words.en.js` (`{ "text": … }` entries):

| key | text |
|---|---|
| `hub.wifi.title` | `Wi-Fi` |
| `hub.wifi.intro` | `Move this orb to another network. It keeps the new one only once it has an address there; if not, it goes back.` |
| `hub.wifi.change` | `Change network` |
| `hub.wifi.change-usb` | `Change network over USB` |
| `hub.wifi.rescan` | `Rescan` |
| `hub.wifi.network` | `Network` |
| `hub.wifi.password` | `Password` |
| `hub.wifi.try` | `Try` |
| `hub.wifi.cancel` | `Cancel` |
| `hub.wifi.scanning` | `Looking for networks…` |
| `hub.wifi.none` | `No networks found. Try Rescan.` |
| `hub.wifi.pass-rule` | `A Wi-Fi password is 8 to 63 characters, or 64 hex digits.` |
| `hub.wifi.move-ask` | `Move this orb to "{ssid}"?\n\nIf this computer is not on "{ssid}", Orb Manager finds the orb again only once it is.` |
| `hub.wifi.trying` | `Trying "{ssid}"…` |
| `hub.wifi.back` | `The orb could not join "{ssid}" ({why}) and is back on "{from}".` |
| `hub.wifi.joined` | `The orb joined "{ssid}" at {ip}.` |
| `hub.wifi.returning` | `The orb could not join "{ssid}" ({why}) and is going back to "{from}".` |
| `hub.wifi.looking` | `Looking for the orb on this computer's network…` |
| `hub.wifi.found` | `Found the orb again at {ip}.` |
| `hub.wifi.not-found` | `The orb left this network. Orb Manager finds it again when this computer is on "{ssid}".` |
| `hub.wifi.busy` | `The orb is already trying a network. Wait for its answer.` |
| `hub.wifi.failed` | `The orb did not take the network: {why}` |
| `hub.wifi.plug-in` | `The orb answers on no network. Plug it into this computer with a USB cable to change its network.` |
| `hub.wifi.hotspot` | `Set up again from the hotspot` |
| `hub.wifi.hotspot-ask` | `Restart the orb as its own Wi-Fi hotspot? Its screen shows a code to join. If nobody sets it up within 10 minutes it goes back to its network.` |

## 8. Hostile cases (the WM gate): each is a test with this outcome

| Case | Outcome | Tested in |
|---|---|---|
| an unpaired (unsigned) caller mints an invite | 401 `unpaired`, nothing minted | C gate (`host_auth_test`), orbfake |
| a signed key (every scope) or a bearer key mints | 403 `forbidden`, nothing minted | C core + gate, Go |
| a replayed signed mint (same nonce) | 401 `replayed` | C core |
| an invite used twice (second phone, same invite) | second reveal 410 `no_invite` | C core, Go |
| an expired invite (121 s) | reveal 410 `no_invite`; wait 410 | C core, Go |
| a proof over another handshake (another pair id, pkO or name) | 403 `bad_proof`, invite burned (a correct proof after it: 410 `no_invite`) | C core, Go |
| a wrong proof | 403 `bad_proof`, burned, pairing dropped | C core, Go |
| two mints (same caller, another caller, the glass) | only the newest is live: the older's wait 410, its proof 410 `no_invite` | C core, Go |
| another caller's wait / cancel on my invite id | 410 `no_invite`, mine still live | C core, Go |
| the minter removed while its invite is live | invite dead (410) | C core |
| a proof with 8 callers | 409 `full`, invite still live | C core |
| an invite in a path, query, header or body | never: the page sends only the proof, drops the fragment before its first request | page (node-driven) |
| the wrapped invite unwraps only with the minter's secret and that request's nonce | Python/JS/Go/C agree on the vector; a wrong nonce gives another value | vectors, all four |
| a try the new network refuses twice | `returning` then `back` on the old network, the old pair re-applied once, nothing committed | `host_wifi_try_test` |
| a try that gets no lease in 30 s | `returning` (`no-answer`) then `back` | `host_wifi_try_test` |
| a lease racing the limit (before the old pair was applied) | `joined`, commit, no old apply | `host_wifi_try_test` |
| a try while a try runs (HTTP and serial) | 409 `wifi_trying` / `PROV-NAK trying`, the first untouched | `host_wifi_try_test` (core), glue text test |
| a scan while a try runs | 409 `wifi_trying`, no scan started | glue text test, orbfake |
| an SSID of 0 or 33 bytes, a password of 7, 65 bytes, 64 non-hex, a control byte | 400 `ssid_required` / `pass_rejected`, no try | `host_wifi_try_test` (core rule), glue text test, orbfake |
| refusals during a try never post the rescue | the rescue is gated on `!orb_wtry_busy` | glue text test |
| the hosted page | no Wi-Fi fold, no request to a Wi-Fi route; the relay refuses `/api/v1/reprov` | page (node), `settingsdoor_test` |
| the hosted page's invite | the relay answers `invite`, never `wrapped`; the unwrap uses the hub's secret and its nonce | `settingsdoor_test` |
| `GET /api/v1/wifi/try` unsigned, or by a key | 401 / 403 | C gate, orbfake |

## 9. Named omissions (not this slice)

- `orbsdk.py` gets no invite verb (an `sdk` caller has the right; no CLI yet).
- No invite from Orb Manager's own pairing flow (it pairs with the knob or the cable, as today).
- The setup boot's join keeps today's semantics (only the overlong-password refusal is added).
- No QR decoder anywhere; the phone camera reading the page's and the glass's codes is a bench
  item.

## 10. Decisions the lead made for the owner (listed in the report)

1. The try is today's `POST /api/v1/wifi/join` on a running orb (and serial `PROV`), not a new
   door; its state is `GET /api/v1/wifi/try`. One code path, every caller gets the safe switch.
2. A try gives up after **30 s** without a lease or on the **second** refusal.
3. **One live invite**; a new mint (any paired caller, or the glass) replaces the old one.
4. The invite is **16 bytes** (128 bits), so `http://<ip>/#invite=<32 hex>` fits a small QR; its
   mint answer is wrapped with K2 §5's mask (the LAN never sees it in the clear).
5. The proof binds the pair id, both keys and the name.
6. A wrong proof burns the invite; a "no invite" or "full" answer does not.
7. The page's QR encoder is a port of the glass's own `qrcodegen` (MIT), no new dependency.
8. A password that does not fit was silently tried as an open network; it is now refused
   (`pass_rejected`), in a setup boot too.
9. The moved card closes on any physical press or turn, and its invite dies with it.
10. The hosted relay loses `/api/v1/reprov`; Orb Manager's hotspot door is the Firmware tab's.
