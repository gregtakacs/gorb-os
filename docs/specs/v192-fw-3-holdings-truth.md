# Holdings truth: one reader for the check-in, the report, and ORB-INFO

## Goal

BF35/D.5 for v1.9.2: the site and the bench stop seeing `0 apps`/`0 themes` while the orb knows
differently — the daily check-in body carries themes, any holds change re-reports, and the INFO
line counts from the same gatherer (docs/specs/v1.9.2 design §4; rulings 4, 9).

## Read first

- `docs/specs/v192-fw-design.md` §4 — the three wrong reads and the one-reader fix; §1.1 for the
  contract rows this step ships
- `main/net/orb_studio.c` — `holds_of()`, `gather_apps()`/`gather_themes()`, `report()`, the
  check-in call passing `holds_of(&hd, false)`
- `main/net/orb_studio_core.c` — `orb_studio_core_checkin_body` vs `orb_studio_core_session_body`
  and the shared `put_holds`
- `main/net/orb_info_core.c` + `tools/host_info_test.py` — the INFO formatter and its suite
- `tools/host_studio_test.py` — the fake-holds seam (`holds_themes` kv) the new rows ride

## Files owned

- modify: `main/net/orb_studio.c` — check-in passes the full holds; a holds-dirty flag set at
  each mutation point (store done, delivery installed, seed installed, app removed, theme
  removed) and consumed by the daily dial
- modify: `main/net/orb_studio_core.c` — `orb_studio_core_checkin_body` emits `themes` (empty
  array, not absent, when none held) and the existing `holds_truncated` rule applies there too
- modify: `main/net/orb_info_core.c` — `themes=`/`apps=` from the report's gatherer
- modify: `tools/host_studio_test.py`, `tools/host_info_test.py` — the new rows

## Contract

- Check-in body carries `"themes":[...]` and `"apps":[...]` whenever the caller passed holds;
  the word shapes do not change otherwise (the site round parses these and must not be
  reparsed here).
- A dirty flag survives nothing: it is one RAM bool. Loss across a reboot is covered because a
  boot sends a fresh full report anyway.
- INFO keeps its line format `ORB-INFO v=1 wifi=%s link=%s themes=%u apps=%u sd=%s hw=%s`
  byte-for-byte; only the source of the two counts changes.
- The gatherer stays `holds_of()`; no second holdings API is added.

## Behaviour and edge cases

- Unlinked orb: dirty flag recorded, nothing dialed; the next claim session body carries truth.
- Holds change during a session: the flag folds into the session's next report, not a new dial.
- A theme slug with `"`, `\`, or control bytes reaches the body escaped (`put_str` path) — a
  hostile row, not a regression.
- Over-long holdings sets truncate whole entries with `holds_truncated` (session body's rule
  now equally enforced on the check-in body).

## Acceptance criteria

1. `python3 tools/host_studio_test.py` → green with rows: check-in body carries a non-empty
   themes array when a theme is held; `"themes":[]` (present) when none; dirty-flag
   set→report→clear→set round trip; a 40-theme over-cap set truncates whole entries.
2. `python3 tools/host_info_test.py` → green with the same-counts-as-report row.
3. `make check-host` → green.
4. On-bench (as-built note; NOT TESTED from the sandbox): seed-on-claim, then /me/orbs shows
   the clock without opening a session (within one daily dial or one forced check-in from the
   hub's door); INFO's numbers match the card's.

## Out of scope

- The journal/resend (step 4) and store-only reports (step 5) — this step keeps every existing
  report call site, only its contents and one new trigger change.
- Do not modify `main/display/**`, `tools/orb-manager/**`.

## Notes

- BF20's v1.9.1 site-side card is the consumer; nothing on the site changes for this step —
  this is the firmware finally answering the door it already had.
- If you need a tool or library the image lacks, stop and ask under QUESTIONS; never vendor or
  download it at runtime as a workaround.
