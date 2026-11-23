# O3 extras: the seed, the name, the handover, the wider reset, the send verdict (firmware half)

Source: owner rulings B8, B11, B12, B15, B28 (greg, 2026-11-23, `~/orb-bench/night-log-2026-11-22.md`),
O1 §9 (seeding was blocked; option A: a token-authenticated site door serving the live release-signed
clock and Skeleton by sha256, installed through the store door's road with K1's signature check),
O3 (`docs/specs/o3-delivery-firmware.md`), O4 (`docs/specs/o4-takeover-design.md`). The site half and
the wire it is built and tested against: orb-os-net `docs/specs/o3-extras-design.md` (branch `o3-extras`).
Built on `release/v1.9.0-full` 9706b25d.

| Ruling | In this slice |
|---|---|
| B8 seed clock + Skeleton on O3's doors | the session answer's `seed`; two fetches that stream and resume; K1's check for the app, the hash for the theme |
| B11 the orb's name from the site | the session, work and check-in answers' name, applied only when the site's name changed |
| B12 the handover after a move | a 401 with a pending handover trades the old token for the new one once, then goes on |
| B15 the takeover's reset clears places and home | the one reset job also empties the three places and the home location |
| B28 the editor's verdict per orb | `theme@1/send.js` + `studio@1/words.en.js`: installed / queued / arriving / refused, when the host says so |

## 1. The seed (B8)

### 1.1 What the site offers

The session answer (`POST /api/orb/v1/session`) may carry

```json
"seed": {"app":   {"slug":"clock","version":"v1.9.0","size":1276716,"sha256":"<64 hex>"},
         "theme": {"name":"Skeleton","size":3495144,"sha256":"<64 hex>"}}
```

while the site holds the orb's seed as pending: every claim and takeover 200 sets it, a `seed` report
with `ok:true` clears it, and three failed reports give it up. `app` is required (its `slug` must be
`clock`); `theme` is optional (the site may have no seed theme registered). Each object is read with
O3's rules: one object, every field once, unknown keys skipped, sizes 1..the door's ceiling
(`ORB_APP_UPLOAD_MAX`, `ORB_THEME_UPLOAD_MAX`), 64 lowercase hex. A broken `seed` drops the seed
alone (the rest of the answer stands), so a site bug can never stop the update prompt.

### 1.2 When the orb takes it

`orb_studio_core_seed_plan(has_clock, seed_state)`: the seed runs only when

- the orb has **no clock** (no registry row named `clock`, installed or on the card), or
- its own NVS mark (`storage`/`orb.site`/`seed` = 1) says **the seed itself** installed that clock in
  an earlier try and the theme half is still owed.

A clock that is the owner's own is never touched: the orb reports `seed {ok:true, sentence:"this
orb already has a clock"}` and the site stops offering. The seed runs before the update prompt,
inside the session, with the idle timer paused and the glass's pill reading `update 1/2`, `2/2`.

### 1.3 The two fetches (stream, resume)

`GET /api/orb/v1/seed/app`, then `GET /api/orb/v1/seed/theme`. Each streams into its door's own
scratch (the app door's `orb_app_upload_*`, the store door's `orb_theme_upload_*`) with a running
sha256, exactly O3's delivery road, so nothing is ever held in RAM beyond the client's 1 KiB read
buffer and the TLS session in PSRAM: the 4.7 MB of a seed costs the internal pool what one poll does.

A fetch that breaks mid-body is **resumed**, not restarted: the scratch, the hash context and the
byte count are kept, and the same door is asked again with `Range: bytes=<got>-` on a fresh
connection. The answer must be `206` with `Content-Range: bytes <got>-<size-1>/<size>`
(`orb_studio_core_content_range`); a `200` (the site ignored the range) starts the file again from
byte 0 in a new scratch. Up to 6 resumes per file (`ORB_STUDIO_SEED_RESUMES`), waiting 2, 4, 8, 16,
30, 30 s (`orb_studio_core_resume_ms`); 429/503 wait their `Retry-After` and do not spend a resume.
The bulk lane and the copy arc are held across a resume (at most ~90 s) and given back at once on
any end. A resume after a reboot is not attempted: the scratch does not outlive a boot, and the next
session's seed starts the owed half again (§1.2), so the worst case is one file fetched twice.

After the whole file came and its hash matched, and only then:

- **the app**: `orb_app_upload_end(overwrite)`, `orb_app_install_post("clock", defer)` — the
  installer's ladder, K1-3's signature check (the site serves the release-signed container) and
  ruling 56's order untouched. A clock arriving on a dial with no clock lands live and goes on the
  glass (install §63). The NVS mark becomes 1 (on the radio task).
- **the theme**: `orb_theme_upload_end(overwrite)` + `orb_theme_post_bundle` — the hub send's road;
  the store job files it as the clock's theme, so the dial shows clock + Skeleton.

Then one report: `{"seed":{"ok":true}}` (the mark goes back to 0), or `{"seed":{"ok":false,
"sentence":"…"}}` with the first failure's sentence (the mark stays as it is). Free card space is
checked against both sizes + 64 KiB before the first byte; no card, or too little room, is reported
without a fetch. A deferred code install owes one restart, as an update run does (§1.4 of O3).

### 1.4 Hostile cases (tests)

| # | Case | Expected |
|---|---|---|
| S1 | `seed` not an object; `app` missing; `app.slug` not `clock`; a field twice; size 0 / over the door / fractional; bad sha; `theme` broken | the seed dropped, the session answer otherwise read |
| S2 | the orb has a clock (and no mark) | no fetch; `seed ok` with "already has a clock" |
| S3 | a forged seed: bytes whose sha256 is not the answer's | scratch deleted, nothing installed, `seed failed` "the download was damaged" |
| S4 | a wrong signature (a container not signed by a trusted app key) | the installer's K1 refusal is the sentence; nothing lands |
| S5 | oversize: more bytes than `size`, a declared length that is not `size`, a 206 whose range or total disagrees | scratch deleted, `failed` |
| S6 | a break mid-body | resumed with `Range` from the byte count; the whole file hashed once |
| S7 | 7 breaks | `failed` after the sixth resume |
| S8 | a 200 to a range request | the file starts again from 0 |
| S9 | the session ends during a fetch | scratch deleted, lane and arc given back, no report |

## 2. The name (B11)

The site's name rides the session answer (`orb.name`), the work answer (`name`, now also on a 200
with nothing to deliver when the owner renamed the orb on `/me/orbs`) and the check-in answer
(`orb.name`). The orb reads it with the site's own grammar (`[A-Za-z0-9 ._-]`, 1–32, no leading or
trailing space/period/underscore, no double space or `..`), a subset of what the orb itself accepts.

**Precedence:** the site's name applies when it is not the last site name this orb applied (NVS
`storage`/`orb.site`/`sitename`); that mark is cleared by every claim, takeover and handover. So the
site's name lands at the claim and on every rename on the site, and a name the owner gives the orb
locally (Orb Manager, `POST /api/v1/name`) stands until the site's name next changes. The write is
`orb_net_name_set` on the radio task (the studio task's stack is PSRAM). A name the orb refuses is
logged once and marked applied, so it is not retried every poll.

## 3. The handover (B12)

A `401` on any call that carries the token (session, work, a fetch, a report, the check-in) runs the
handover **once** before the record is erased:

1. `POST <origin>/api/orb/v1/handover` with `Authorization: Bearer <the old token>`, no body, on a
   client of its own (not kept), 10 s.
2. A `200` is judged by the claim's own reader (`orb_claim_core_answer`: 1 KiB, one object, `orb.id`
   and `token` checked, unknown keys dropped) plus `resetContent` / `forgetWifi` (`orb_claim_core_flag`:
   only a top-level `true`). The new record replaces the old one on the radio task as one NVS blob,
   one commit (`orb_claim_relink_on_radio`), and the RAM copy with it. The old token is wiped.
3. `resetContent` → the content reset (§4) is posted. The name mark is cleared (§2).
4. The session opens again with the new token (the session answer's first call ends the handover on
   the site). `forgetWifi` → after that call answered, the stored network is erased (on the radio task)
   and the orb restarts into setup: its new owner sets the network at `/setup` or the hotspot.
5. Anything else — a 401 (`not_linked`: a released orb, a replayed or spent handover), any other
   status, a body that fails the reader, a record that will not save — is O3's 401: the record is
   erased and the row reads `not linked to <host>`. The handover is tried at most once per link
   (a 401 on the new token erases at once).

The token never reaches a log or a LAN answer (lint).

## 4. The reset clears places and home (B15)

`orb_theme_post_reset_all()` stays one job on the jobs worker (an internal stack: NVS is safe there).
After every theme file and every app's stored theme go (O4 §4), the same job empties the three places
(`orb_places_clear(0..2)`) and the home location (`orb_home_clear()`). Units and the time zone stay
(they are the orb's settings, not a location). The log line counts all of it. The takeover card says
so: *its themes, places and home are removed*. The reset runs from a claim's or takeover's
`resetContent` and from the handover's.

## 5. The editor's verdict (B28)

`theme@1/send.js` reads a host's upload answer `data.orbs` when it is there (the site's
`/studio-api/theme/upload`): `{installed, queued, arriving, refused, refusals:[{orb, sentence}]}`.
The verdict line then says what happened per orb, e.g. *installed on 2 orbs · queued for 1 until
it is in Studio Mode · refused by 1 (Kitchen: a different theme with that name is already on this
orb)*. Without `orbs` (Orb Manager's hub) the verdict keeps its meaning: it **is** stored on the card.
Outcome: any refusal with nothing installed is `fail`; a refusal beside an install, or anything
queued or arriving, is `warn`; all installed is `ok`. The words are in `studio@1/words.en.js`.

## 6. Flash, RAM

Measured at the end (§8). Every new buffer is PSRAM (`EXT_RAM_BSS_ATTR`); the handover's client is
made and freed inside the call.

## 7. Acceptance

`tools/host_studio_test.py` (the core verbatim: S1, S5–S8 judgement, the content range, the resume
waits, the seed plan, the name reader, the handover flags, the seed report body; lints: seed fetched
only after the session answer, filed only after the hash, the app through the installer, the clock
check before any fetch, the handover once with the old token only to the link's origin, the new record
on the radio task, the name write on the radio task; `--mutations`), `tools/host_claim_test.py`
(the reset job's places and home lint and the card's words). The end-to-end proof drives the real site.

## 8. As built

(filled in when built)

## 9. Bench (greg's spare orb, both halves on test.theorb.studio)

(filled in when built)
