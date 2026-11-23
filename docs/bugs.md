# Bug ledger

Known bugs that aren't fixed yet. Add new ones at the bottom with the next id. When a bug is
fixed, set its status to `fixed`, add the commit or release, and leave the entry in place.

| Status | Meaning |
|---|---|
| `open` | reported, not yet looked at |
| `investigating` | someone is on it; the cause isn't known yet |
| `fixed` | fixed; the entry says where (commit or release) |
| `wontfix` | deliberately left as is; the entry says why |

---

## B1. Audio files larger than about 800 KB won't load or save

- **Status:** open
- **Reported:** 2026-11-10 by greg
- **Area:** audio in themes and editors. The cause isn't known yet: it could be a size cap in
  the editor, the bake or the hub upload, or the on-orb theme slot.
- **Symptom:** an audio file over about 800 KB fails to load, and fails to save.
- **Repro:** not written down yet. Add one: which app's editor, which file and size, and
  whether it fails in the editor, on Download/bake, on send to an orb, or on the orb itself.
- **Notes:** —

## B2. Import a file (.orbtheme) on the site posts to the hub's URL

- **Status:** fixed (the commit that adds this entry, "theme@1: Import a file on the site keeps through hostUrl")
- **Reported:** 2026-11-10, found during H1b's review
- **Area:** theme@1 `importFile`
- **Symptom:** on orb-studio.net's studio, importing an `.orbtheme` file posted to `/api/library/keep`,
  which the site does not serve; the hub was unaffected.
- **Fix:** the keep call goes through `OrbTheme.hostUrl`, like every other library call.

## B3. TestThePassParksForADemandAndResumesItsOwnQueue is flaky

- **Status:** fixed (2026-11-20)
- **Reported:** 2026-11-10, found while checking G3
- **Area:** Orb Manager's Go tests (`make check-hub`)
- **Symptom:** the test fails now and then with no code change. It failed 2 of 10 runs
  (`go test -count=10 -run '^TestThePassParksForADemandAndResumesItsOwnQueue$' .`) on `main` at
  ea04c30, inside `delegate-worker:gorb2`, and once in a full `check-hub` run on the G3 branch. It looks
  like timing-dependent queue parking rather than a real fault.
- **Repro:** the `-count=10` command above, from `tools/orb-manager`. Stressing it
  (`-count=200 -cpu 4` under CPU load) fails it 27 of 200 on the pre-fix code.
- **Cause:** a real race in the dial gate, not in the test. When a background holder released the
  lane to a ticket already queued behind it, the handoff left the dead holder's socket filed against
  the lane; the new holder's first `noteConn` read that stale filing as a double registration and
  closed the fresh socket. The warm pass then saw a bare `use of closed network connection` with no
  cut stamp to read, charged it as a plane strike, and — the popped row never being re-queued —
  finished its pass one dial short. A second hole fed the same wound: a preempt cut landing while
  the holder was still dialing was dropped entirely (no cut, no stamp). Under `-cpu 4` with load,
  the resume path hits the handoff window about one run in eight.
- **Fix:** the handoff now clears the outgoing generation's socket filing, a cut is stamped as an
  intent even with no socket yet (and delivered when the socket opens), and the warm pass's `fetchAt`
  re-reads the stamp when a dial dies with the transport's closed-socket words, so the cut never
  reads as the card's silence. Regression tests: `TestHandoffRegistersTheNextBackgroundHoldersSocket`
  and `TestInterruptStampsACutWhileTheHolderIsStillDialing` (both red pre-fix, race-clean post-fix).
- **Notes:** with the cause closed, the retry shim `i4-gate.sh` grew for this suite (commit 35a4dd8e)
  is now belt-and-braces only.

## B4. The editor's header fps can disagree with the flights Arm step

- **Status:** open (known limitation; owner ruling B23, 2026-11-23: later, documented)
- **Reported:** 2026-11-22, found while building F1 (custom arms for flights)
- **Area:** the editor host's frame-rate verdict (`theme@1/measure.js` `OrbTheme.pace`, asked in
  `host@1/host.js`), against flights' own arm model (`FlightsBake.armCost`)
- **Symptom:** for a smoothed picture arm, the header promises a faster rate than the Arm step.
  For the picture gear hand (100 × 300, hub, shadow, 8 s turn), the header reads *Fits · 15 fps*
  and the Arm step's *On the orb* row reads *about 12 fps*.
- **Cause:** the header diffs preview frames and prices them with estimate4's fit
  (`0.744 · restored + 0.507 · walk + 7.2` ms), which has no term for bilinear smoothing.
  `armCost` adds 1.277 ms per walked kpx on smoothed rows, so the gear hand costs 42.3 ms a
  frame and holds 12 fps. The Arm step's number is the one to trust. Drawn arms are not
  smoothed, so the term the header leaves out is zero for them. Nothing is refused on either
  number.
- **Repro:** in the flights editor, choose a picture arm with the gear hand from §6 of
  `docs/specs/f1-arms-design.md`, then compare the top bar with the Arm step's *On the orb* row.
- **Follow-up:** let an app's own model stand in for the sampled pace. Today the host's sampled
  rate replaces any `pace` the app's `fit(d, view)` returns. This change reaches every app, so
  it is its own slice, with tests in the measure and host suites and a check that the gear hand
  reads 12 in both places. Not in v1.9.0.
- **Notes:** `docs/specs/f1-arms-design.md` §6.1 and `docs/theme-editor-kit-plan.md` §8.9.
