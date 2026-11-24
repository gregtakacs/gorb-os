# O4: the takeover on the glass (the firmware half of ownership changes)

Source: orb-os-net `docs/specs/o4-ownership-design.md` (branch `o4-ownership`: the contract the
site is built and tested against — §1.3 the takeover, §3 the wire, §5 this half), `docs/design.md`
§14.5 ("The orb asks for a knob press to confirm. The orb then resets its content."), rulings 52,
53, 55 and 56. Built on `o1-claim` 688ef95e (`docs/specs/o1-claim-design.md`): the CLAIM window,
the physical-press rule, the NVS link record, a re-claim revoking the old token. Owner ruling
2026-11-23: O4 ships in v1.9.0 with O1 and O2.

## 0. What this half is

| In | Out (named so nobody reads it as done) |
|---|---|
| the takeover the site offers on the claim call's 409, asked on the glass with K1's knob card | showing a claimable orb's code and QR in Settings (needs O3's session to bring it) |
| the takeover call with the orb's own token as the bearer, only after a physical press | the handover call after a move by code or handle (`/api/orb/v1/handover`: O3's session is its caller) |
| `resetContent` on any claim or takeover 200: every theme removed | forget-Wi-Fi (only the handover carries it) |
| `CLAIM-CONFIRM`, `CLAIM-FAIL not-confirmed` | |

## 1. Why the token, and why the press

> **Amended by BF §3 (v1.9.1, `docs/specs/bf-v191-bench-fixes-firmware.md` §3).** On the cable a
> linked orb now asks before the first call, so the press comes first: when the site then answers
> 409 with `takeover: true`, the core's ask sees that press and the takeover call goes with no
> second card (one claim, one press). The card the Wi-Fi link's road raises after the 409 is as
> below. A setup boot is no longer refused: the setup screen paints the card there, so §2's
> "setup boot: owned" rule is gone. The token still goes only to the record's own origin.

The site cannot see a knob. A hardware id is not a secret, so a takeover allowed on a setup code
and a MAC would let anyone with an account take any orb from anywhere. The one secret the orb
holds is its device token (O1 §5), so the site moves an owned orb only on a call that carries it
(orb-os-net O4 §0). The firmware's half of the rule: **the token is sent only after a physical
press on the takeover card**, and only to the server that issued it.

- The card is K1's `orb_confirm_ask` (`main/app/orb_confirm.h`): the menu paints it over whatever
  the glass shows, the encoder itself answers (a press allows, a turn or a long press refuses),
  and injected input (`/api/v1/control/knob`, the bench door) never reaches it because
  `input_router` latches the physical values before the injection fold. 60 s with no answer, or
  another card holding the glass (a pairing, a factory reset), is a no.
- A setup boot runs no menu, so it cannot show the card: an owned orb there answers `CLAIM-FAIL
  owned`, and the page tells the person to let it reach its dial, open **Settings → Set up over
  USB** (a physical press, O1 §2) and run setup again.
- Not covered (orb-os-net O4 §9): the token is unencrypted in flash (ruling 53) and esptool can
  read flash over the same cable, so a holder can lift it and call without a press. That needs the
  orb in hand, and every takeover mails the owner who lost it.

## 2. The state machine (`orb_claim_core.c`, host-tested)

```
IDLE ─CLAIM─▶ HELD ─lease─▶ CALLING ─409 orb_owned + "takeover":true, may ask─▶ ASKING
                               ▲                                                  │
                               └──────── a physical press: the takeover call ◀───┘
                                          (own 90 s, own retries)     no/timeout/busy: CLAIM-FAIL not-confirmed
```

- **may ask** (`orb_claim_core_ask`): the site offered (`"takeover": true`, top level, JSON true,
  once), this call was not already the takeover, the boot is not a setup boot, and the stored
  record's origin is the held origin. Anything else: `CLAIM-FAIL owned`, as O1.
- **ASKING** answers a repeat of the same CLAIM line `CLAIM-ACK` and a different one `CLAIM-NAK
  busy` (O1's CALLING rule); it holds a setup reboot (`busy()`), and is not dropped as a held code.
- **The takeover call** has a fresh 90 s deadline and O1's retry budget. A 401 (`not_this_orb`)
  reads as `owned`; a 409 `not_owned` as `owned`, `orb_limit` as `limit`; 410 as `used`/`expired`.
- **`resetContent: true`** at the top level of a 200 (claim or takeover) sets `sm->reset`; any
  other value, a nested one or a repeat does not. Unknown keys are still dropped (O1 §4.2).

## 3. The glue (`orb_claim.c`)

```
POST <origin>/api/orb/v1/takeover
authorization: Bearer <the record's token>
content-type: application/json
{"code":…,"hardwareId":…,"board":"esp32s3","firmware":…}      (the claim's own body)
```

1. `CLAIM-FAIL owned` with the offer and `may ask` → `CLAIM-CONFIRM` on the console, then the
   card: **Move this orb?** *It belongs to another account. Press to move it to the account setting
   it up over USB; its themes are removed. Turn to keep it.* (`main/net/orb_claim_words.h`).
2. A press → the record is read **on the radio task** (`NET_CMD_CLAIM_LOAD`; a flash read from the
   claim task's PSRAM stack would assert, O1 §5), and its token is copied out only when the
   record's origin is the one being called. The token becomes `Bearer <token>` in one PSRAM buffer,
   set as the one `Authorization` header of the takeover call, and wiped right after the call (and
   when the read failed). No log or print call names it (host lint).
3. The 200's new record is committed on the radio task before `CLAIM-OK <id>` (O1 §5); the old
   token is overwritten in the same write.
4. If the 200 carried `resetContent`, `orb_theme_post_reset_all()` runs **after** the result line;
   a busy jobs worker is retried every 5 s for a minute.

## 4. The reset (`orb_theme.c`)

`orb_theme_post_reset_all()` posts one job: every theme file on the card is unlinked through
`orb_theme_delete`'s verified walk with no clear posted from inside (this job is the one
outstanding job), then every app with a stored theme or a choice is let go through `clear_job`,
run inline on the same worker, one app at a time. With no file left, each app draws its plain face;
nothing reboots. Apps, places and app settings are not touched (orb-os-net O4 owner question 4).

## 5. Acceptance

`tools/host_claim_test.py` (core cases T1–T8 beside O1's, glue lints, `--mutations`: 52 killed):

| # | Case | Expected |
|---|---|---|
| T1 | 409 `orb_owned` with `takeover:true`; without; `false`/`"true"`/`1`/nested/twice/NUL/trailing bytes; `orb_limit` with the field; past 1 KiB | an offer only for the first |
| T2 | the ask with no record, another server's record, a setup boot, no offer, during the takeover, from IDLE | no ask; only this server's record in a normal boot asks |
| T3 | CLAIM lines while ASKING; the reboot hold; the held-code expiry | ACK / busy; held; not dropped |
| T4 | a no, a press, a second press, a press from IDLE | stays / takeover with its own clock / no change / nothing |
| T5 | the takeover's 401, 409 `not_owned`, 409 `orb_limit`, 410, 200 | owned, owned, limit, used, OK with the held origin |
| T6 | the takeover's 429 at 61 s after the press | retried (its own deadline) |
| T7 | `resetContent` true on a takeover and on a plain claim; absent; `"true"`; `1`; nested; twice; after finish | reset only for true at the top level, once; cleared by finish |
| T8 | the flag reader on true/false/null/absent/array/malformed/after a skipped object/empty | true only for a top-level `true` |
| lints | CLAIM-CONFIRM before the card; the card is `orb_confirm_ask` with the words file's text; only YES goes on and a no returns before the token is read; the bearer only as Authorization from `call_site`, wiped after, never logged; the read on the radio task for the origin called; the reset after the commit and the result line; the setup boot latched; the card's words within K1's limits; the reset one job, files deleted without a clear, apps cleared inline | |

Plus the end-to-end proof against the real site (orb-os-net O4 §8; the lead's evidence).

## 6. Bench (greg's spare orb; two accounts on test.theorb.studio)

1. **The takeover, with the press.** Account A claims the orb at `/setup` (O1 bench 1) and sends
   it a theme. Sign in as B; on the orb open Settings → SET UP OVER USB and press; run `/setup` with
   *Keep its Wi-Fi*. The console shows `CLAIM-CONFIRM`; the page says *this orb
   belongs to another account…*; the glass shows **Move this orb?** Press: `claim call: POST
   …/api/orb/v1/takeover`, `CLAIM-OK <same id>`, `reset content: N theme file(s) removed`; the
   dial shows its plain face; `/me/orbs` lists it for B; A gets the mail and a history line.
2. **A turn keeps it.** Repeat with A's code on B's orb: turn the knob on the card →
   `CLAIM-FAIL not-confirmed`, nothing moved (B's `/me/orbs` unchanged).
3. **No answer keeps it.** Repeat and leave the card 60 s → `CLAIM-FAIL not-confirmed`.
4. **An injection never confirms.** Repeat; while the card is up, `curl -X POST
   "http://<ip>/api/v1/screen?push=1"` (the bench door) and, with a bearer `control` key,
   `POST /api/v1/control/knob {"press":true}` → the card stays; it ends only by the knob or the
   minute.
5. **A setup boot doesn't ask.** On an orb with a link and no Wi-Fi (forget the network in
   Settings), run `/setup` as another account: `CLAIM-FAIL owned`, the page's setup-boot sentence.
6. **The old token is dead.** After step 1, A's token (from a flash dump taken before, `esptool
   read_flash`) on any `/api/orb/v1/*` door answers 401.
7. **Measure.** The takeover card's TLS: the `… B in … ms` line of the second call; the reset's
   time for the themes the orb held.
