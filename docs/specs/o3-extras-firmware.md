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

| Part | Where |
|---|---|
| The seed in the session answer, read as a document of its own; the plan; the resume waits; the Content-Range check; a resume's declared length; the seed report | `main/net/orb_studio_core.c` (`read_seed`, `orb_studio_core_seed_plan`, `_resume_ms`, `_content_range`, `orb_studio_dl_resume`) |
| The name reader (session `orb.name`, work `name`, check-in `orb.name`), the grammar, the precedence | `orb_studio_core.c` (`read_orb`, `orb_studio_core_name_ok`, `_name_due`) |
| The seed run (`run_seed`, `seed_app`, `seed_theme`), the resumed fetch (`seed_fetch`), the 206 sink | `main/net/orb_studio.c` |
| The handover (`handover`, `key_refused`), forgetWifi (`forget_now`), the name write (`site_name`), the radio task's new turns | `orb_studio.c` (`orb_studio_nvs_on_radio`) |
| The handover answer's judgement | `main/net/orb_claim_core.c` `orb_claim_core_handover` |
| The new record on the radio task; the content reset callable from Studio Mode | `main/net/orb_claim.c` `orb_claim_relink_on_radio`, `orb_claim_reset_content` |
| Forget the network; a claim clears the name mark | `main/net/orb_net.c` `orb_net_forget_network_on_radio`, `claim_linked` |
| The reset's places and home | `main/art/orb_theme.c` `reset_all_job` |
| The card's words | `main/net/orb_claim_words.h` |
| The kit's per-orb verdict | `tools/orb-manager/web/runtime/theme@1/send.js` (`orbsVerdict`), `studio@1/words.en.js` (`send.orbs.*`) |

Deviations, each the closest thing to the intent:

1. **The verdict lives in `theme@1/send.js`**, not `session.js` (the task named session.js; the send
   verdict and its words are send.js's and `studio@1/words.en.js`'s).
2. **The seed's report rides `ok:true` with a sentence for the skip** ("this orb already has a clock"),
   so the site clears the seed; a failure always carries its sentence.
3. **A different theme of the seed's name already on the card is kept** (the store door's `E_DUP`): the
   seed reports ok with "a theme with that name is already on this orb" rather than overwrite it.
4. **forgetWifi is honoured** (the O4 design's make-claimable option; O4's firmware half had named it
   out): after the new token's first answer and the content reset, the stored network is erased and
   the orb restarts into setup (a first boot: the cable claim's window is open for the new owner).
5. **The check-in's 401 runs the handover too** (B12 named session and work calls): otherwise a moved
   orb that only checks in would erase the record the handover could have saved.
6. **The name is not taken from the claim's own answer** (O1's reader keeps two strings); the claim
   clears the mark and the dial's first session answer brings the name.

Measured:

- **Flash** (`idf.py size`, the gate's image, sdkconfig.defaults, Layout E): `9706b25d` total image
  **2,738,715 B**; this branch **2,749,511 B — +10,796 B**. The padded `.bin` stays 0x2A0000 in the
  0x380000 slot: **917,504 B (25%) free**, unchanged (920,505 B unpadded). Stack budget green
  (`tools/stack_budget.py`: every frame within 2048 B).
- **RAM**: every new buffer is PSRAM (`EXT_RAM_BSS_ATTR`: the name, the handover's link, the seed
  struct inside the updates struct); the handover's client is made and freed in the call. A seed costs
  the internal pool what a poll does (the client's 1 KiB read buffer on the PSRAM stack, the TLS in
  PSRAM); the 4.7 MB never sits in RAM.
- **Host tests**: `tools/host_studio_test.py` 406 checks, `--mutations` 84 killed (25 new);
  `tools/host_claim_test.py` all checks, `--mutations` 59 killed (7 new); `headless-send.test.js`
  47 checks (12 new); `host_menu_test.py` green.
- **End to end** (orb-os-net `o3-extras` behind a TLS terminator with a test CA, a throwaway Postgres,
  this branch's two cores built on the host, K1's reference checker as the installer's signature
  rung; the lead's `drive.py`): see §10.

## 9. Bench (greg's spare orb, both halves on test.theorb.studio)

Only what the hardware shows. Console: `tools/capf.py <secs> <log> --no-reset` (bounded). The beta
needs `npm run orb-seed -- set <gorb-os>/tools/orb-manager/themes/skeleton.orbtheme` once, and a live
signed clock release.

1. **Seed in low memory, with a break.** Erase the card's apps (or use a fresh card), `/setup` the orb.
   The dial's boot logs `studio mode: on`, `seed: the clock and its theme (4771980 B)`, the pill shows
   `update 1/2` then `2/2`. Halfway through the clock, switch the AP off for ~10 s: the log says
   `broke off at … of 1276836 B; resuming in 2000 ms` and then `GET /api/orb/v1/seed/app: 206`. Read
   each call's `int_free_min` in the `… B in … ms` lines. Then `seed: clock v1.9.0 installed`,
   `"Skeleton" stored for the clock`, and the dial shows the clock wearing Skeleton.
2. **Never over a clock.** Claim an orb that already holds a clock: `seed: this orb already has a clock;
   nothing fetched`, nothing changes on the dial.
3. **The name.** Rename the orb on `/me/orbs` during a session: within 15 s the log says
   `name: the site's name "…" applies`; `curl http://<ip>/api/v1/status | grep name`. Rename it in Orb
   Manager: it stays that way through the next session.
4. **The handover.** Make the orb claimable on `/me/orbs` (reset content on, forget Wi-Fi off), claim it
   as account B on `/claim`. In a session (or at the next one) the log says
   `the site answered 401: asking /api/orb/v1/handover…`, `site link: the handover's new link is
   stored`, `reset content: … place(s) and the home location cleared`, then `studio mode: on` again;
   `/me/orbs` lists it for B. Reboot: `site link: linked` (the new record survived).
5. **forgetWifi.** Repeat 4 with *forget Wi-Fi* on: after the new session answers, the orb restarts into
   setup (hotspot up, the cable claim window open).
6. **The takeover's reset.** Set places and a home on the Orb tab, then take the orb over at `/setup`
   (O4 bench 1): the log's reset line counts the places and the home; the Orb tab shows none.
7. **The editor's verdict.** Send a design from the clock studio to two orbs, one in Studio Mode and one
   not: the editor says `installed on 1 orb · queued for 1 orb until it is in Studio Mode`.

## 10. The end-to-end proof

orb-os-net `o3-extras` 81068f2 (built, `next start`) against a throwaway Postgres 16, behind a Python
TLS terminator with a test CA's certificate for `site.test` / `orbs.test` (`ORB_DEVICE_HOST`); the orb
is this branch's `orb_claim_core.c` and `orb_studio_core.c` compiled on the host by their suites'
`build()`, driven as `orb_claim.c` / `orb_studio.c` drive them; Python is the transport (the test CA the
only anchor, the host name checked), the card, and the installer's K1 rung (`tools/orbsign.py
verify-app` over `tests/fixtures/keys/trusted`). The clock release is the shelf's `clock.orbapp` signed
with `TEST-ONLY-app-a`; the seed theme the shipped `skeleton.orbtheme`, registered by the site's own
`npm run orb-seed -- set`. **45 checks, 0 failed** (`drive.py`, kept with the lead's evidence):

| # | What ran | Result |
|---|---|---|
| 1 | `/setup` claim of a blank orb → the first session | the answer's seed names the live signed clock and the Skeleton by sha256; the plan is clock then theme; the clock broke off at 300,000 B and was resumed once (Range → 206, Content-Range checked by the core), the theme broke twice and was resumed twice; both hashes matched; the clock's K1 signature verified; one seed report (204); the site cleared the seed; the next session offered none |
| 2 | the seed doors | 404 once reported; `bytes=size-1-` a one-byte 206 with its range; `size-`, `-5`, `1-2`, a list, another unit 416 each; no token / a made-up token 401 |
| 3 | the name | the claim's name applied at the first session; a rename on `/me/orbs` → the next poll `200 {name}`, then 204, applied; a local rename stood through a session; the next site rename won |
| 4 | a move by code (reset content on) | the poll's 401 ran the handover once with the old token: a new token stored as the record, the same poll made again and answered; themes, places and home cleared; the site: B's orb, the handover over, nothing pending; the old token replayed at the handover 401, read as unlinked; B's name applied |
| 5 | a move to a handle, then a release before the orb called | the poll's 401, the handover's 401 (after release), not linked |
| 6 | a takeover with the press | resetContent: themes, places, home cleared; the seed pending again; the orb has a clock → no fetch, `ok` "this orb already has a clock"; the site stopped offering |
| 7 | hostile seeds | a clock signed by an untrusted key: hash fine, refused by the installer's rung with its own sentence, nothing installed, counted; a forged file (one byte changed on the site's disk): "the download was damaged"; the third failure gave the seed up; then no offer; a seed report replayed 404 |
| 8 | forgetWifi through the handover | the new token's first call answered, then the network goes and the orb restarts into setup |

Not run on the host: the card and the store door (`orb_theme_upload_*`, the store job), the app door and
the live landing, NVS, the jobs worker's reset job and the radio task — each a bench step in §9.
