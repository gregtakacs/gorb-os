# K2b: the owner's amendments to ruling 55 (factory reset over the LAN, phone rights, IP QR, signed bench tools)

The binding contract for every K2b step (`k2b-1` … `k2b-6`). It amends `docs/specs/k2-design.md`
(K2's contract), which stays binding wherever this file does not change it. Each step spec names
the part it builds; nothing here may be changed by a step. A step that needs a detail this file
does not settle stops and reports it (`blocked`) rather than inventing one.

Source: orb-os-net `docs/design.md` ruling 55, the list "Amended by the owner after K2's review
(2026-11-18)":

1. Factory reset from a paired phone or browser, confirmed by a knob press on the orb (a turn
   cancels), as pairing is. Still never from an API key, and still possible over the cable.
2. Phones get every right Orb Manager has (app installs, firmware, files, debug where the build
   has it). API keys' scopes are unchanged.
3. The QR code and the home-screen icon use the orb's IP address, not `<name>.local`. The page's
   pairing lives in that origin's storage, so a new IP means pairing the phone again.
4. Debug routes in release builds: no change in this slice.
5. The bench tools (`tools/bench`, `tools/fbgrab.py`) sign their requests like any paired caller.

## 1. Rights (amends K2 §6)

`orb_auth_may(caller, class)` (C), `orbauth.Allowed` (Go):

- `manager`, `sdk`, `phone` (the **person callers**): every class but `NEVER`, including the new
  `RESET`. The phone's smaller list (`PHONE_OK` in C, `PhoneOK` in Go) is gone: a phone is a
  person caller like the other two.
- signed key: its scopes, `read`→`READ`, `settings`→`SETTINGS`, `themes`→`THEMES`, `apps`→`APPS`,
  `control`→`CONTROL`. Never anything else, so never `RESET`, `FILES`, `FIRMWARE`, `WIFI`,
  `WIFI_SETUP` (outside a setup boot), `PAIRADMIN` or `DEBUG`. Unchanged.
- bearer key: `CONTROL` only. Unchanged.
- The scopes a person may mint into a key (K2 §5 "each one the creator itself holds") are the
  same for all three kinds: all five. So a phone can now mint an `apps` key. C `person_scopes`,
  Go `PersonScopes`, and the orb page's `KEY_SCOPES` follow.

## 2. Route classes (amends K2 §6's table)

One new class, **`RESET`**, appended **after** `READ` in the C enum (`ORB_AUTH_RESET`) so no
existing value moves; Go `ClassReset Class = "RESET"`.

| Class | Routes |
|---|---|
| `RESET` | POST `/api/v1/factory`, POST `/api/v1/factory/wait`, POST `/api/v1/factory/cancel` |
| `NEVER` | anything not in the table (POST `/api/v1/factory` leaves this row) |

K2 §8 step 4 becomes: `NEVER` → **403** `forbidden` for every path. The `not_over_lan` code, its
sentence and the gate's special case for `/api/v1/factory` are **removed** everywhere (C, Go,
Orb Manager's page, tests). A key (signed or bearer) on any `RESET` route is **403** `forbidden`
(a bearer at step 5, a signed key at step 10).

`RESET` routes are signed like every other write: K2 §4 and §8 steps 6–12 apply unchanged, so an
unsigned request is 401 `unpaired`, a replayed one 401 `replayed`, a stale one 401 `stale_time`
or `stale_boot`, a foreign Host 421 `wrong_host`.

## 3. Factory reset from a paired caller (new)

### 3.1 The routes

All three: `Content-Type: application/json` (else **415** `json_only`), body ≤ 512 bytes (else
**413** `too_large`), well-formed JSON with exactly the keys listed (else **400** `bad_request`).
The caller is the gate's verdict caller (a person; the core refuses a key again with **403**
`forbidden`, a second wall behind the class check).

1. `POST /api/v1/factory` `{"confirm":"ALL"}` (the value is exactly the string `ALL`) →
   **200** `{"state":"confirm","reset":"<16 hex>","expires":120}`. The orb makes a fresh random
   8-byte reset id, remembers the requester's caller **id** (8 bytes, not its list index), name
   and kind, and puts the **reset card** on the glass (§3.3). The query string is ignored (an old
   Orb Manager's `?confirm=ALL` is harmless); the body is what counts.
   - A pairing begun or waiting on the glass (K2 `P_BEGIN` or `P_CONFIRM`), or any reset already
     waiting or confirmed (whoever asked, the same caller included) → **409** `card_busy`.
2. `POST /api/v1/factory/wait` `{"reset":"<16 hex>"}` →
   **200** `{"state":"confirm"}` while the card waits; **200** `{"state":"resetting"}` once the
   knob confirmed it (answered until the orb restarts); **410** `no_reset` when no reset with that
   id is waiting for **this caller** (unknown id, another caller's id, cancelled, expired).
3. `POST /api/v1/factory/cancel` `{"reset":"<16 hex>"}` → **200** `{"state":"cancelled"}` and the
   card comes off; **410** `no_reset` as for wait; **409** `too_late` once confirmed.

A pairing `POST /api/v1/pair/begin` while a reset waits or is confirmed → **409** `card_busy`
(checked where K2 answers `pairing_busy`, before it). `pairing_busy` is unchanged for a pairing
while a pairing is in progress.

### 3.2 The state machine (pure core: C `orb_auth.c`, Go `orbauth`)

States: `NONE`, `WAITING`, `CONFIRMED`. The clock is the monotonic millisecond clock, as for
pairing (K2: "measured, not told").

- `WAITING` ends: a physical **press** at least `ORB_AUTH_RESET_ARM_MS` = **1500** ms after the
  request → `CONFIRMED`; a press before that is **ignored** (neither yes nor no: a hand that was
  already pressing when the card appeared must not erase the orb); a **turn** or a **long press**
  → `NONE` (cancelled); `ORB_AUTH_RESET_TTL_S` = **120** s after the request → `NONE`; the
  requester's cancel → `NONE`; the requester no longer in the paired list (removed on the dial or
  over the LAN) → `NONE`.
- `CONFIRMED` is final for this boot: the answer function reports the confirmation **once** (to
  the press that made it), wait answers `resetting`, cancel answers `too_late`, every new reset
  request and pairing begin answers `card_busy`, and the card shows the erasing copy.
- A factory reset of the core's state (`orb_auth_clear`, Go `Session.FactoryReset`) also drops
  any reset card.

C API (appended to `orb_auth.h`; fields appended to the end of `orb_auth_t`):

```c
#define ORB_AUTH_RESET_TTL_S   120     /* a reset card lives this long */
#define ORB_AUTH_RESET_ARM_MS  1500    /* a press this soon after the request is ignored */
enum { ORB_RESET_NONE = 0, ORB_RESET_WAITING = 1, ORB_RESET_CONFIRMED = 2 };

/* `caller` is the verdict's caller index (s_gate_idx); `now` the monotonic ms clock. */
int  orb_auth_reset_request(orb_auth_t *a, int caller, bool json_ct, const char *body, size_t n,
                            int64_t now, char *out, size_t cap);
int  orb_auth_reset_wait   (orb_auth_t *a, int caller, bool json_ct, const char *body, size_t n,
                            int64_t now, char *out, size_t cap);
int  orb_auth_reset_cancel (orb_auth_t *a, int caller, bool json_ct, const char *body, size_t n,
                            int64_t now, char *out, size_t cap);
/* ORB_RESET_NONE, or WAITING / CONFIRMED with the requester's name and kind filled. */
int  orb_auth_reset_on_glass(orb_auth_t *a, int64_t now, char name[ORB_AUTH_NAME_MAX + 1],
                             uint8_t *kind);
/* The physical knob's answer. True exactly once: for the press that moved WAITING to
 * CONFIRMED. The caller then runs the reset. */
bool orb_auth_reset_answer(orb_auth_t *a, bool yes, int64_t now);
```

Go mirror on `*orbauth.Session`: `ResetRequest(c *Caller) (id string, e *Err)`,
`ResetWait(c *Caller, id string) (state string, e *Err)`, `ResetCancel(c *Caller, id string) *Err`,
`ResetOnGlass() (name, kind, state string, ok bool)` (`state` is `"confirm"` or `"resetting"`),
`ResetKnob(press bool) (confirmed bool)`, with the same rules and the same knob clock the pairing
uses (`SetKnobClock`). The routes answer through the same Answer/Verdict path the pairing routes use.

### 3.3 The reset card on the glass

Forced over any page exactly like K2's pairing card (the same router position, the same "the card
owns the dial" rule, the USB share window still outranks it). It hears **only the physical knob**:
the router's erasure of synthetic events (the debug injection `s_inj_*` and the control channel
`s_ctl_*`) runs while **either** card is on the glass, and the reset gate is given the physical
values (`phys_delta`, `phys_pressed`, `phys_lpress`), never the folded ones.

Copy (verbatim; `%s` the requester's name, then its kind):
- title: `RESET`
- while waiting, the body: `"%s" (%s) asks to erase this orb: Wi-Fi, settings and pairings. Apps stay. Press the knob to erase. Turn it to cancel.`
- while waiting, the one row: `press the knob to erase`
- once confirmed, the body: `Erasing. The orb restarts as a new orb in a moment.` and the row: `erasing…`

### 3.4 What a confirmed reset does (firmware)

Exactly what serial `RESET ALL` does, through the same code: the press sets the RTC-held intent
(`s_reset_all_intent = RESET_ALL_INTENT_MAGIC`), logs `RESET-ACK rebooting unconfigured` and one
`ESP_LOGW` naming the requester, calls `orb_svc_note_clean_reboot()`, and arms a one-shot
`esp_timer` that calls `esp_restart()` **2000 ms** later (so the requester's next wait poll can read
`resetting`). The boot that follows applies the erase at boot-top
(`orb_net_apply_pending_factory_reset`): both NVS partitions, so Wi-Fi, settings, the paired list
and app settings go; installed apps and the card stay. Serial `RESET ALL` is unchanged.

### 3.5 Control routes while a reset card is up

`POST /api/v1/control/show` and `/api/v1/control/knob` answer **409** `reset_on_glass` while a reset
waits or is confirmed (checked where they answer `pairing_on_glass`, after it).

### 3.6 Changes while any question is on the glass (owner ruling 2026-11-21, bench F18)

While **any** question card is on the glass — a reset or pairing card, or K1's confirm ask (OLDER
APP, OLDER FIRMWARE, SAME RELEASE) — every request that changes what the orb runs is refused before
its handler reads a byte: `POST /api/v1/apps/install`, `/apps/uninstall`, `/ota`, `/sd/bundle` (the
theme store) and `/sd/theme` (an upload that stores what it files) answer **409**
`{"error":"confirm_busy","stem":<the ?id= name, or null>,"detail":"another question is on the orb's
glass; try again"}`, F14's install refusal byte for byte. The decision is the gate's (`h_gate`, after
the signature, `orb_auth_glass_gated` and then `orb_confirm_would_busy`), so no door can forget it.
Reads, status, the log and plain card uploads (`/sd/write`, `/sd/app`) stay open; an upload installs
nothing, and an install that later meets a file changed under its ask refuses it
(`changed_while_asking`). The routes that answer the card itself (`factory/*`, `pair/*`,
`control/*`) are not gated. Orb Manager shows the `detail` ("the dial refused …: <detail>").

## 4. New and removed refusal codes (amends K2 §8's table)

| code | status | error |
|---|---|---|
| `card_busy` | 409 | `another request is waiting on the orb's screen` |
| `no_reset` | 410 | `that factory reset is not waiting any more` |
| `too_late` | 409 | `the orb is already erasing itself` |
| `reset_on_glass` | 409 | `a factory reset is waiting on the orb's screen` |
| `confirm_on_glass` | 409 | `a confirmation is waiting on the orb's screen` |

Removed: `not_over_lan`.

The last row joined at the K1 integration (`docs/specs/ki-1-fw-cards.md`): the control routes
answer it while K1's knob confirm card is up, after `reset_on_glass`.

## 5. The orb's address: its IP (amends K2 §9's last sentence)

- **The glass QR** and the address printed under it: `http://<station IP>/`; on a setup boot (the
  orb's own hotspot, no station address) `http://<hotspot IP>/`; nothing while neither exists.
  `orb_net_local_url()` is replaced by `const char *orb_net_page_url(void)` with that rule (the
  disabled-network build answers `""`). The host check (K2 §8 step 1) still accepts the `.local`
  name: nothing that resolves it breaks.
- **The orb page**: the home-screen tip no longer probes or suggests `orb-xxxxxx.local`. It says
  (verbatim): `Add this page to your home screen to open it like an app. Give the orb a fixed address in your router first: the icon and this phone's pairing belong to this address.`
  The unpaired view's hint (`locHint`) no longer suggests the `.local` name; it says (verbatim):
  `This phone pairs once per address. If the orb's address changed, pair again here; the old pairing can be removed on the orb in Settings, PAIRED.`
  An unpaired page (no stored pairing at this origin, or one the orb refused `unpaired`) shows
  **Pair this phone** as usual.

## 6. The orb page's Factory reset (new UI, `main/net/settings.html`)

A section after Wi-Fi, shown only in the paired view (K2's `authView` already hides every section
but `pairSec` when unpaired):

```html
<section id="resetSec">
  <h2>Factory reset</h2>
  <div class="row">
    <div class="lab">Erase this orb<div class="help">Erases Wi-Fi, settings, pairings and app settings. Installed apps and the card stay. The orb asks for a press of its knob before it erases anything.</div></div>
    <button class="act" id="rs" type="button">Factory reset</button>
    <div class="msg" id="rsmsg"></div>
  </div>
</section>
```

Flow (copy verbatim):
1. Press **Factory reset** → `postJSON("/api/v1/factory", {confirm:"ALL"})`. On 200: the message
   `Press the knob on the orb to erase it. Turn the knob to cancel.`, the button's text becomes
   `Cancel`, and the page polls `/api/v1/factory/wait` `{"reset":id}` about once a second.
2. `Cancel` → `postJSON("/api/v1/factory/cancel", {reset:id})`, polling stops, the message
   `Cancelled. Nothing was erased.`, the button back to `Factory reset`.
3. wait → `resetting`: polling stops, the stored pairing is forgotten (`pairForget()`), the button
   disabled, the message
   `The orb is erasing itself and restarting. Set it up again from its own Wi-Fi hotspot, then pair this phone again.`
4. wait → 410 `no_reset`: polling stops, the message `Cancelled on the orb, or no answer in two minutes. Nothing was erased.`,
   the button back.
5. Any refusal on the request (e.g. 409 `card_busy`) shows the orb's own `error` sentence (the
   page's existing `fail`/`say` path) and the button stays `Factory reset`.
6. A network failure while waiting: polling stops and the message
   `The orb stopped answering. If you pressed its knob, it is erasing itself.`

Only one flow at a time (a generation counter, as the pairing flow's `pairFlow`).

## 7. Orb Manager's LAN factory reset (amends K2's Orb Manager)

The Reset dialog's LAN arm, for an orb whose status has `auth` (K2 firmware): no typed `ALL`
(the knob is the confirmation); **Reset** sends the §3.1 request through the hub's signing proxy
(`/orb/<ip>/api/v1/factory`, body `{"confirm":"ALL"}`, `Content-Type: application/json`), then
polls `/orb/<ip>/api/v1/factory/wait`, with `#rt-state` saying the §6 sentences (step 1's while
waiting, step 3's and 4's at the end; step 3's in the form
`The orb is erasing itself and restarting as its own setup hotspot.`); the dialog's **Cancel**
while waiting sends `/api/v1/factory/cancel` before it closes. An orb without `auth` (older
firmware) keeps today's `?confirm=ALL` call with the typed `ALL`. The cable arm (serial `RESET ALL`)
and the firmware erase are unchanged. The hub's proxy allow-list gains POST `/api/v1/factory/wait`
and `/api/v1/factory/cancel`.

## 8. orbfake (Go double)

Enforcing (`-paired`): the three `RESET` routes run the Go state machine; `Knob(press)` answers the
reset card when one waits (as it answers a pairing card); `-autopress` also presses a waiting
reset card, **2 s** after it appears (past the arm delay), and prints
`factory reset card: "<name>" (<kind>)` when it appears and `factory reset confirmed` when pressed.
A confirmed reset is applied 2 s after the press (wait answers `resetting` until then): the paired
list empties (and the `-paired-file` is rewritten empty) and the device state goes back as the
non-enforcing `serveFactory` leaves it. Non-enforcing mode keeps today's `?confirm=ALL` door.

## 9. The bench tools sign (new)

`tools/bench/orbsign.py`: the one signing helper for bench scripts, built on `apps/sdk/orbauth.py`
(`sign`, `Clock`) and the SDK's pairing store (`apps/sdk/orbsdk.py`'s `load_store` /
`store_path` / `_pairing_for`, the store `orbsdk.py pair <host>` writes; `--store PATH` and
`$XDG_CONFIG_HOME` honoured the way orbsdk honours them).

- As a module: `request(host, method, path, body=b"", headers=None, timeout=30)` →
  `(status, body_bytes, headers_dict)`. It reads the open `GET /api/v1/status`; an orb without
  `"auth"` gets the request unsigned (older firmware); `OPEN` paths (`/api/v1/status`,
  `/api/v1/sd/preview`, `/`) go unsigned; everything else is signed with the stored pairing for that
  orb's MAC (or host), re-syncing and retrying once on 401 `stale_time`/`stale_boot`.
- As a command: `python3 tools/bench/orbsign.py headers METHOD URL [BODYFILE]` prints, on one line,
  the curl arguments `-H X-Orb-Caller:<id> -H X-Orb-Boot:<boot> …` (no spaces inside a value) for
  that one request, or nothing for an orb without `auth`. `python3 tools/bench/orbsign.py curl …`
  is not offered: shell scripts call `headers` per request and pass the words to curl.
- Not paired: both forms fail with exit status 2 and the one line on stderr (verbatim, `<host>` as
  given): `<host> is not paired with this computer: run python3 apps/sdk/orbsdk.py pair <host>`.
  Nothing is sent but the status read.

Every bench script and `tools/fbgrab.py` that calls a non-`OPEN` route uses it (Python through
`request`, shell through `headers`). `tools/bench/ap_cp_test.sh` is exempt: it drives the setup
boot's hotspot, where `WIFI_SETUP` is open by design (K2 §6) and nothing can be paired yet.

## 10. Hostile cases (the K2b gate): each is a test with this outcome

| Case | Outcome | Tested in |
|---|---|---|
| a bearer key asks for a factory reset | 403 `forbidden`, no card | C core, Go/orbfake |
| a signed key with every scope asks for a factory reset | 403 `forbidden`, no card | C core, Go/orbfake |
| an unsigned / hostile-page no-cors POST to `/api/v1/factory` | 401 `unpaired` (415 never reached), no card | C core, orbfake |
| a remote knob (`control/knob`) or a debug injection while the reset card is up | `control/*` 409 `reset_on_glass`; the router erases synthetic events while any card is up; the reset gate is fed only physical values; the card stays WAITING | C core (state), gate/router text test, menu test, orbfake |
| a second reset request while a card is up (same caller, another caller) | 409 `card_busy`, the first card unchanged | C core, Go/orbfake |
| a turn (and a long press) on the card | cancelled: wait 410 `no_reset`, nothing erased | C core, menu test, orbfake |
| a press inside 1500 ms of the request | ignored; a press after it confirms | C core, Go |
| a replayed signed reset request (same nonce) | 401 `replayed` | C core, orbfake |
| a stale signed reset request (±301 s) / wrong boot | 401 `stale_time` / `stale_boot` | C core, orbfake |
| a reset request while a pairing card is up (and a pairing begun, not yet revealed) | 409 `card_busy` | C core, Go/orbfake |
| a pairing begin while a reset card is up or confirmed | 409 `card_busy` | C core, Go/orbfake |
| another caller's wait / cancel on my reset id | 410 `no_reset`, my card unchanged | C core, Go |
| cancel after the press | 409 `too_late`; still resetting | C core, Go |
| the requester removed while its card waits | card dropped (wait from anyone 410 / 401) | C core |
| the card expires (120 s) | 410 `no_reset` | C core, Go |
| a phone installs an app / reads the debug log / mints an `apps` key | allowed (200 / passes the gate) | C core, Go/orbfake |

## 11. Named omissions (follow-ups, not this slice)

- The orb page gains no UI for app installs, firmware or the file manager (rights only).
- `orbsdk.py` gets no factory-reset command (an `sdk` caller has the right; no CLI verb yet).
- Debug routes in release builds: unchanged until the owner lists them.

## 12. Decisions the lead made for the owner (listed in the report)

1. **Who may ask:** all three person kinds (`manager`, `phone`, `sdk`), never a key. The ruling
   names phones and browsers; `sdk` and `manager` have had identical rights since K2.
2. **The request body** is `{"confirm":"ALL"}` (the serial verb's word), not an empty body.
3. **Timeout 120 s**, the pairing's. **One card at a time** across pairing and reset (`card_busy`).
4. **A press within 1.5 s of the request is ignored**, so a hand already on the knob when the card
   appears cannot erase the orb by accident. Not in the ruling; cheap insurance.
5. **The requester can cancel** its own card from its screen (`/api/v1/factory/cancel`).
6. **Removing the requester drops its card.**
7. **The confirmed reset is the serial path** (RTC intent, restart in 2 s, erase at boot-top), not
   the pre-K2 LAN door's in-handler erase: one reset code path, and the LVGL task never erases.
8. **`not_over_lan` is retired** (no K2 firmware that sent it was released); keys get `forbidden`.
9. **Orb Manager drops the typed `ALL`** for K2 firmware: the knob press is the confirmation.
10. **Bench tools** share one helper, `tools/bench/orbsign.py`; `ap_cp_test.sh` stays unsigned
    (setup-boot door).
