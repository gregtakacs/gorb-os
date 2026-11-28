# v1.9.8: Undo replace, the site's half (orb-os-net)

Owner, 2026-11-28: the site keeps ONE unsaved-design slot per account and app (`design_journal`,
`slot` ""). Starting a new design after "Replace it" overwrote it, and greg lost a 41-step design
that way. The kit (gorb-os `tools/orb-manager/web/runtime/theme@1/session.js`, v1.9.8) now asks the
store to keep the replaced slot for 24 hours, offers **Undo replace** on the line it says right
after, and offers **Bring back the design you replaced (N steps, time)** on the start screen while
the slot is kept. Orb Manager's own store does the same (`tools/orb-manager/journal_previous.go`);
this is the site's part, in the shape the hub already answers. Until the site has it, the kit
behaves as v1.9.7 (see "Older site" below).

## Storage

- A second row per account and app in `design_journal`: `slot = "~previous"` (a slot value no
  entry can have: entries use their design id), `designId` null, and a new nullable column
  `expiresAt DateTime?` (migration: `ALTER TABLE design_journal ADD COLUMN "expiresAt" TIMESTAMP(3)`;
  null on every existing row). `@@unique([ownerId, app, slot])` already allows exactly one.
- It holds the replaced unsaved journal exactly as it was stored: `body`, `steps`, `bytes`, and its
  own `jrev` (the one it had when it was set aside). No art is copied: a site journal names only
  hashes the account's library holds (ruling 42), and the library keeps them.
- Expiry is 24 hours from the set-aside (or from a bring-back's swap). An expired row is treated as
  absent by every door below and deleted when a door meets it (and by any periodic sweep the site
  already runs; none is required). Deleting the account or the app's library deletes it (the
  `ownerId` cascade already does).
- The `~previous` row is not a journal anyone writes: `put` and `clear` with `name=~previous` (or
  any name the design-name rule refuses) stay refused as today; the slot is reachable only through
  the three doors below.

## Doors (studio origin, beside `library/journal`, same auth and rate limits as `journal/put`)

All three take `?app=` and refuse `name` (400 `bad`, words entry `journal.previous-unsaved-only`).
Each runs in one transaction under the same lock the journal doors take (`withLock`), so a put
racing them lands before (and is moved) or after (and meets the new `jrev`: 409 as today).

1. `POST /studio-api/library/journal/set-aside?app=`
   - If the unsaved slot has no steps (no row, `body` null or 0 steps): change nothing and answer
     `{ jrev: <unsaved jrev>, previous: <the kept slot's head or null> }`.
   - Else: the unsaved slot's `body`, `steps`, `bytes`, `jrev` move into the `~previous` row
     (replacing any kept one), `expiresAt = now + 24 h`; the unsaved slot ends as `clear` ends it
     (`body` null, `steps` 0, `jrev + 1`). Answer `{ jrev: <the unsaved slot's new jrev>,
     previous: { steps, at, expires, from } }`, where `at` is the journal's `at`, `expires` is
     `expiresAt` in unix ms and `from` the journal's `anchor.from` (`blank` or `template:<key>`).
2. `POST /studio-api/library/journal/bring-back?app=`
   - No live `~previous` row: 404 `{ code: "no-previous" }`, words entry `journal.no-previous`
     ("the design you replaced is not kept any more").
   - Else, a swap: the kept journal becomes the unsaved slot with `jrev = <unsaved jrev> + 1` (its
     `body`'s own `jrev` member rewritten to it, as `put` stamps it); if the unsaved slot had steps,
     they become the `~previous` row with a fresh `expiresAt = now + 24 h`, else the `~previous` row
     is deleted. Answer `{ jrev, steps, at, previous: <the new kept head or null> }`.
3. `GET /studio-api/library/journal?app=&previous=1[&head=1]`
   - The kept slot in the unsaved slot's answer shape plus two members: `slot: "previous"` and
     `expires` (unix ms). With `head=1` the journal is left out. No live row: `steps: 0`,
     `expires: null`, `journal: null` (still `slot: "previous"`).

`previous` and the answer of door 3 never carry the journal's patches beyond the head.

## Words (the site's refusals are kit words, as today)

The kit's `studio@1/words.en.js` already carries the three entries the doors answer with:
`journal.no-previous`, `journal.previous-not-moved` ("the design you replaced could not be kept:
{why}") and `journal.previous-unsaved-only`.

## Older site (what the kit does until this ships)

- `set-aside` answers 404 (no route): the kit goes on as v1.9.7 (the new design's first write
  replaces the slot) and offers no Undo.
- `GET ...&previous=1` is answered as the unsaved slot without `slot: "previous"`: the kit treats
  that as no kept design, so the start screen offers nothing.

## Tests the site should add (mirroring gorb-os `journal_previous_test.go`)

- set-aside of an empty slot changes nothing; of a 41-step slot keeps it 24 h and ends the slot
  (its `jrev` moves on, a put at the old `jrev` is 409).
- bring-back swaps: the 41 steps are the unsaved slot again (replayable: body, steps and anchor
  intact, `jrev` moved on, a put at the pre-bring-back `jrev` is 409), and the new design's steps
  are the kept one.
- 24 hours on: GET previous answers none, bring-back is 404 `no-previous`.
- `name` on any of the three doors is 400; GET on set-aside/bring-back is 405; another account's
  kept slot is never answered.
