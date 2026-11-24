# SM: Site move and turn-away — the firmware half

Source: owner ruling (greg, 2026-11-23): an orb already linked to a theorb.studio account can be
**moved to another site** by that site's owner, with no cable and no second press; and a link card
the owner turns away is **told to the site** at once. The contract is orb-os-net
`docs/specs/sm-site-move-design.md`; this note is the firmware's half of it, as built. Built on
`release/v1.9.0-full` df5b3d81: O1's claim (`o1-claim-design.md`: the press rule, the claim call,
the one NVS record), WL's Wi-Fi link (`wl-wifi-link-firmware.md`: this road's machine) and O3's
session.

## 0. What this half is

| In | Out (named so nobody reads it as done) |
|---|---|
| site A's authenticated answers ordering the move (`move:"https://B"`), read on the session, the work-poll and the check-in | any part of the site: the order, the confirmation page, the moveTo expiry, the `move/code`/`move/done`/`link/decline` handlers — all orb-os-net |
| WL's link machine run against B with **no press and no card** | a second way to refuse a move: the move answer *is* the owner's yes, so the card is off this road |
| the two reports owed to A: `move/code` (how the owner learns where the orb went) and one `move/done` (the close) | reporting anything about a **stopped** move: a stopped order is not a refused one; A's `moveTo` expires on A's clock |
| A's token in RAM only, for those two reports, and nothing else | A's token ever reaching B, a blob, or the RAM copy of the record |
| the claim at B through O1's own machine: one call, the record before CLAIM-OK, O3's session | a takeover card during a move's claim: it would send A's token to B (§3.6) |
| a knob **turn** on the link card reported to the site (`link/decline`) | reporting a timeout or a busy glass as a refusal: only an explicit turn declines |

## 1. Where the order is read (`orb_studio_core.c`, `orb_studio.c`)

`move` is an answer key like `name`: the same string on the session answer, the work answer and
the check-in answer, read once (a second key breaks the answer whole, as every other bounded key
does). Its grammar is **O1's own, https-only** — `orb_studio_core_move_ok` is
`orb_claim_origin_ok(s, false)` — so an order that names a cleartext host, a host with a path, or
anything the claim machine could not store is simply **left out**: `has_move` stays false and the
answer goes on being the answer it was. A broken order never costs the session its firmware list
or its prompt. `ORB_STUDIO_MOVE_MAX` is `ORB_CLAIM_ORIGIN_MAX` (63), asserted at compile time.

`orb_studio.c` hands each read order to `take_move`, after every one of the three parse sites. It
logs B's host (the same public information the LINK row already shows — never a token, never a
code), calls `orb_claim_link_move(to)`, and if the link is no longer idle — the order **took** —
ends this session at once (`stop_for(ORB_STUDIO_END_SITE)`): it is A's session, and A's token is on
its way out. The next session is B's, when the studio's own schedule opens one.

## 2. The move's machine (`orb_link_core.c`) — WL's states, one new door

Move mode is a flag inside `orb_link_sm_t` (`move`, `move_origin`, `report_retried`), not a second
machine: the same start body, the same clamped pace, the same deadline, the same three-failure
bound, the same `expired`/`declined`/`server` words. Six entry points:

- **`orb_link_core_move_begin(sm, origin, now)`** — IDLE only (a pressed link, a running claim, a
  SHOWING code: refused), and the origin must pass `orb_claim_origin_ok(origin, false)`. IDLE →
  STARTING with `move` and `move_origin` set. It `orb_link_core_init`s first, so a begin can never
  inherit a previous link's codes.
- **`ORB_LINK_GO_MOVE`** — what `orb_link_core_polled` returns on an approved answer while `move`
  is set, instead of `ORB_LINK_GO_ASK`, with the state at CLAIMING. Nothing about the poll's
  judgement changed: same `parse_approved`, so the setup code lands in `sm->code` exactly as a
  pressed link's does, and the account in `sm->account`.
- **`orb_link_core_move_code_body(sm, out, cap, now)`** — `{"userCode":"BCDF-GHJK","expiresIn":570}`
  while SHOWING with a live code; `-1` outside that, so a report can never carry a stale or
  expired code. `expiresIn` is the **seconds left** at `now`, not the site's original figure.
- **`orb_link_core_move_reported(sm, transport, status, ra, retry_ms)`** — A's answer to that
  report, judged as the start is (a connect failure once more after 3 s, a `429` once more within
  Retry-After capped at 30 s, `200`/`204` nothing-to-say, `400/413/415` `refused`, `503` `busy`, a
  TLS failure `tls`, a lost request never re-sent, anything else `server`). Its retry budget is its
  own (`report_retried`), so a start that already spent a `429` retry does not cost the report its.
- **`orb_link_core_move_done_body(sm, out, cap, failed)`** — while the move is live, the close that
  goes to A: `{"origin":"https://B"}` when it went, `{"failed":"<word>"}` when it didn't. A
  caller's `failed` **always wins**: a move that had already read a `moveTo` and was then refused
  still FAILED, and A must hear that. A word over 31 bytes or outside printable ASCII is refused,
  and the body is escaped (`put_str`) — the claim's own failure-word grammar.
- **`orb_link_core_move_header(sm, fmt, out, cap)`** — the glass header, `Moving to b.example`,
  filled by the core from a words-file format while STARTING or SHOWING. The card rule (never a
  printf format) is not needed here: `orb_claim_origin_ok` admits no `%`, so the host cannot itself
  be a format.

## 3. The road (`orb_claim.c`): `move_run`

`link_run` begins by asking whether the machine is in move mode; if it is, `move_run` runs A's
order instead of the press's road. In order, with the reasons:

1. Both reports go to **site A**, and every call names its own origin: `attempt()` grew an
   explicit `origin` argument, so no call on this road depends on which origin happens to be
   cached. A's address comes from the stored record (`link_origin`), B's from `move_origin`; a
   `to` that no longer passes the grammar, or names A itself, ends the move unread.
2. **`load_bearer()`** — A's token, from the record, into RAM (`s_bearer`). The load's own origin
   check is what admits it: a record that is not A's yields nothing, and the move ends before any
   call to B.
3. **The link start at B**, with `allow_http = false` whatever this build's dev site is: a move
   across the open internet carries a claim. The start's answer gives the code, which goes on the
   glass at once — the header above it names B's host, so the orb says out loud where it is going.
4. **`move/code` to A**, `Authorization: Bearer <A>`, before the first poll: without it A cannot
   tell the owner where the orb went, and the confirmation has nothing to be given against.
5. **The poll at B**, B's pace, the glass held. No card is ever offered: `ORB_LINK_GO_MOVE` is the
   claim's go. `expired`, three failures in a row, a TLS failure — the same words as the pressed
   road, and each ends the move.
6. **The claim at B** through O1's machine: `orb_claim_core_take(&s_sm, s_lk.code, to, false, …)`,
   then `run_call()` — the one call, the record down before CLAIM-OK, O3's session. Around it
   `s_link_via` and a new `s_move_via` are set, and **`takeover()` returns the word untouched while
   `s_move_via` is set**: its card would ask this orb's owner to press, and its call would carry
   this orb's token — A's — to B. `owned` on a move's road ends the move owned, and §3.7 reports
   that word.
7. **`move/done` to A**, best-effort: one call, its answer unread (a move already is what it did).
   Then `s_bearer` is wiped — whatever the report's answer — and the link ends with the move's
   word. On a failure `s_origin` comes home to A, whose record the orb still holds; on the success
   path it stays at B, where the new record points. A move that got this far is the record's, not
   a flag's.
8. A move **stopped** by a press, the page or the menu (`orb_claim_link_press`,
   `orb_claim_link_leave`) runs none of §3.7: no report at all, only the token wipe
   (`move_abandon`). The order is A's to expire. A **401 unlink** (O3's, on the radio task) wipes
   `s_bearer` along with the record it erases, so an in-flight move's report goes out blank or not
   at all: R3 over convenience.

R3's shape — one NVS blob, and A's token in RAM only — needed no new storage: §3.6 *is* the
cable's claim, so B's record replaces A's in the one `claim/link` blob, committed before CLAIM-OK,
and `s_bearer` is a PSRAM buffer that reaches the two reports' `Authorization` and the wipe and
nowhere else. Nothing about a move is written to flash. Power loss anywhere before §3.6's commit
leaves the old A record whole (the move is A's to expire); after it, the B record is the orb's
whole story.

## 4. The glass (`menu_view.c`, `orb_claim_words.h`)

The LINK row and page are WL's. The one change is the page's **header**: while a moved link runs,
`title_link` shows `orb_claim_link_moving()`'s text — `Moving to b.example` — before the code and
the id. `ORB_LINK_W_MOVE_TO` is the words file's only new sentence (R5), and the core fills it.
The code line, the QR, the typed address and the row are WL's, unchanged: the code's `id` tail
reads the same because the device code is the same shape. A move that ends shows WL's result line
for its word; `ORB_LINK_W_R_OWNED` words a move refused for `owned`. No new page, no new state.

## 5. The turn-away (`link/decline`)

On the **pressed** road only, where a card exists: `orb_link_core_answered(&s_lk, false)` and the
answer was `ORB_CONFIRM_NO` — a knob turn, and nothing else. The road POSTs `LINK_DECLINE_PATH` to
the site that issued the code (`s_origin`), with exactly the poll's body (`orb_link_core_poll_body`:
the device code and the hardware id) and **no `Authorization`**: the device code is this link's
whole identity, which is also why the site can throttle it per code and why a replay is inert.
`ORB_CONFIRM_TIMEOUT` and `ORB_CONFIRM_BUSY` decline nothing: a minute passing or a second glass
refused no order. The answer is not read; the outcome stays WL's `not-confirmed`, and the device
code is WL's, already bound to the code, so a decline can be neither forged nor replayed into a
different link. A move has no card, so this branch is unreachable on the move's road — which is
the point: there, the answer's absence is the refusal, and A already knows it.

## 6. Rules, as built

| | Built as |
|---|---|
| R1 | the order is read only in the three authenticated answer readers; a same-origin or malformed `move` is left out before anything sees it, and `orb_claim_link_move` refuses unless idle, linked, and not home (`s_linked_origin`) |
| R2 | no `orb_confirm_ask` call anywhere on the move's road: the card's function is not even reached (`link_run` dispatches away first), and the core hands over on `ORB_LINK_GO_MOVE` |
| R3 | §3: the claim is O1's own, so the record is one blob and A's token lives in `s_bearer` between §3.2 and §3.7 and in nothing else — no blob, no `s_cur`, no log |
| R4 | §5: turn → one `link/decline`, tokenless; timeout and busy say nothing |
| R5 | `ORB_LINK_W_MOVE_TO` in `orb_claim_words.h` is the only new user-facing words; `Moving to` never appears in a `.c` |
| R6 | the site's `expiresIn` bounds the code's life; the report's own `expiresIn` is the **seconds left**; the deadline still ends the move `expired` (site A's `moveTo` expiry — and the 410 that answers a late poll — is orb-os-net's) |

## 7. How it is tested (`tools/host_link_test.py`, `host_studio_test.py`, `host_claim_test.py`)

No ESP-IDF here: the same three host suites as WL's. The link core's five entry points are driven
through five new harness ops (`MB`/`CB`/`MR`/`DB`/`MH`), the answer readers through one (`m`).
Rows worth naming, each with a mutant of its own:

- the move's start, pace, deadline and failure bounds are the pressed link's (same `S`/`P` ops;
  `SM the deadline expires like a pressed link's`, `SM slow_down paces like the press's road`);
- every target form refused before a call: cleartext, a path, a trailing dot, userinfo, port `0`,
  64 bytes and up, and (glue) A itself; every form accepted: a port, a 63-byte host, a hyphen
  label — and a second begin while a link runs;
- the approved answer claims with no card, and the card's ops (`A`, the `K` card) never see a
  move's state; the code's body outlives nothing (`SM the code body outlives the show`);
- the `move/done` body: the origin shape, the failed shape, a verdict beating a stale `moveTo`,
  a long or empty word refused, and nothing at all after the machine is idle;
- the user code appears in no log, ever (WL's F2 lints scan the move's lines too), the order's log
  names the host alone, and A's token reaches no blob or RAM record;
- the road's shape as lints over the glue: `move_run`'s order (the code report before the first
  poll, the token's load before any call, the wipe after the report, `run_call` before
  `move_end`, the two flags around the claim), `attempt()`'s explicit origin, the takeover barred
  while `s_move_via`, the decline on `ORB_CONFIRM_NO` alone and once, and the studio reading all
  three answers for the key with the same grammar.
