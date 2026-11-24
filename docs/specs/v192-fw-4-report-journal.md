# The owed report: a delivery report that fails to land is journaled and resent

## Goal

D-queued for v1.9.2: a send made while Studio Mode was off lands on the orb but the editor stays
`Queued` forever, because the delivery report is fire-and-forget — one POST, and a failed or
overflowed send drops the outcome (docs/specs/v192-fw-design.md §5; ruling 8). This step makes
the report owed until the site answers `ok`, across session ends and restarts.

## Read first

- `docs/specs/v192-fw-design.md` §5 — journal shape, resend points, drop rule; §1.1 for the
  site's idempotency half
- `main/net/orb_studio.c` — `report()` (:363, its 204/404 answer), `delivered_worn()`
  (:740-757), the `ST_NVS_PARTITION`/`ST_NVS_NAMESPACE` idiom already used for the session token
  (:1532, :1543, :1557)
- `main/net/orb_claim.c` — `move_report_retry()` (:880) and `orb_claim_move_report_kick()`
  (:910): BF §16's owed-report precedent this extends
- `docs/specs/bf-v191-bench-fixes-firmware.md` §16 — the contract wording for owed reports

## Files owned

- modify: `main/net/orb_studio.c` — write the journal before the attempt, clear on ack, the
  three resend points, the drop-after-3 with its one `W` line
- modify: `main/net/orb_studio_core.c`, `main/net/orb_studio_core.h` — the journal's encode/
  decode as pure functions (fixed-size text record, the owner-rec idiom of `orb_claim_core`)
- modify: `main/net/orb_studio.h` — `ORB_STUDIO_REPORT_JOURNAL_*` constants if the record needs
  them in the header
- create: `tools/host_report_journal_test.py` — the record's suite
- modify: `tools/host_studio_test.py` — the resend-point rows through the existing fake seam

## Contract

- One NVS blob, namespace `orb_studio`, key `rpt_pend`, max 192 B, written through
  `nvs_open_from_partition(ST_NVS_PARTITION, …)` exactly as the session token is.
- Record fields, in order, length-prefixed like `orb_owner_rec_write`: `dl_id` (≤
  `ORB_STUDIO_ID_MAX`), outcome (0=ok / 1=fail), sentence (≤ 96 B, the report cap), holds
  counts at journal time (u16 themes, u16 apps — carried for the log line only; the resend
  re-gathers the lists), tries (u8).
- A record that fails to decode in any way is deleted and never posted: a torn tail, an over-
  long id or sentence, a non-NUL sentence, `tries > 3`, a zero-length id.
- Resend points: (a) right after a successful session open, (b) at the daily check-in, (c) once
  on the same session immediately after a failed post. Each attempt increments `tries`; the
  third failed attempt erases the key and logs `W studio: owed report for %s dropped`.
- A site answer of 204 **or** 404 clears the journal (404 already means "this report is known").
  A body-overflow on the resend (holds too big now) clears the outcome but leaves a holds-only
  report owed — the §5 rule that a dropped outcome is the bug.

## Behaviour and edge cases

- Delivery outcome journaled before POST; power loss between write and ack re-sends — the site's
  404 makes that idempotent (§1.1).
- Two deliveries fail in one session: the second journal overwrites the first's record only
  after the first's resend point; at most one owed report exists, and the holds counts it
  resends are fresh, so the site's row can still be reconciled.
- Unlinked orb: nothing journaled (the check-in's gone the same build — §4 keeps the
  linked-only rule).
- The journal must never delay a session's first fetch: it rides after `orb_studio_core_fetch_*`
  housekeeping, before the next poll beat.

## Acceptance criteria

1. `python3 tools/host_report_journal_test.py` → green: encode/decode round trip; each torn/
   hostile record above rejected and deleted; `tries` cap drops exactly once.
2. `python3 tools/host_studio_test.py` → green with new rows: a failed delivery-report post
   leaves the record; a 404 clears it; the three resend points each get a row.
3. `make check-host` → green (hard step: `make check-sandbox` in the chain verify).
4. Bench (as-built note): send while Studio Mode off, Wi-Fi killed for the first dial → the
   chip leaves `Queued` at the next dial; `grep "owed report" build/…/serial.log` empty on the
   clean path.

## Out of scope

- The check-in body's contents (step 3) — the resend calls step 3's builder; store-only words
  (step 5); no site-side change here, the §1.1 contract row is the site round's job.
- Do not modify `main/display/**`, `tools/orb-manager/**`.

## Notes

- The 192 B cap is the v1.9.1 sentence cap plus headroom, not a new number: keep the record
  inside one NVS page's comfort (4 KB) and leave the lists out — fresh beats stale.
- If you need a tool or library the image lacks, stop and ask under QUESTIONS; never vendor or
  download it at runtime as a workaround.
