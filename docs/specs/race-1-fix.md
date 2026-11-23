# Fix the two -race failures in the Orb Manager root package

## Goal

`go test -race` on `tools/orb-manager` (the root package) fails `TestSignSpoolsBigBody` and
`TestResetLanKnobConfirmErasesAndEndsThePair`. The lead has diagnosed both; neither race is in
Orb Manager's own signing proxy or reset flow. One is in a test's polling goroutine, the other in
the fake orb (`internal/orbfake`), which saves its paired list from two goroutines at once. Fix
both where they are, without weakening any assertion. (The root package under `-race` takes about
six minutes, so it is not added to the gate; the new orbfake test is fast and runs in the normal
`go test ./...`.)

## Read first

- `tools/orb-manager/pairing_test.go` lines 635-705: `TestSignSpoolsBigBody`.
- `tools/orb-manager/internal/orbfake/auth.go` lines 28-47 (`type k2 struct`), 215-315 (`Knob`,
  `FactoryReset`, `applyReset`), 335-405 (`serveGate`, `after`), 620-675 (`load`, `save`).
- `docs/specs/s3-gotest.sh`: the Go gate (run it, do not change it).

## Files owned

- modify: `tools/orb-manager/pairing_test.go` — race 1, the poller's shutdown
- modify: `tools/orb-manager/internal/orbfake/auth.go` — race 2, the save lock
- create: `tools/orb-manager/internal/orbfake/auth_race_test.go` —: race 2's regression test

## Race 1 (test only): `TestSignSpoolsBigBody`

Race report: read at `pairing_test.go:688` (`if !spooled`) by the test goroutine; previous
write at `pairing_test.go:653` (`spooled = true`) in the polling goroutine started at :665.
`close(done)` tells the poller to stop but does not wait for it, so the poller can still be inside
`spoolSeen()` when the test reads `spooled`.

Fix: the poller signals when it has returned (`stopped := make(chan struct{})`, `defer
close(stopped)` at the top of the goroutine), and the test does `close(done); <-stopped` before it
reads `spooled` (immediately after `s.orb.HTTP().Do(req)` returns, where `close(done)` is now).
Keep everything else: the 2 ms poll interval, every assertion, every message, the glob. Do not use
an atomic in place of the join (the join also makes the "spool file outlived the response" glob
run after the poller is gone, which is the point).

## Race 2 (fake orb): `TestResetLanKnobConfirmErasesAndEndsThePair`

Race report: write at `internal/orbfake/auth.go:671` (`k.sum = sum` in `save`), from
`applyReset` (:313) run by the 2 s `time.AfterFunc` in `Knob` (:265); previous read at
`auth.go:649` (`if sum == k.sum && !force` in `save`), from `after` (:400) in an HTTP handler
goroutine. `save` reads and writes `k.sum` and writes the shared `k.file + ".tmp"` with no lock,
and it runs from the HTTP handlers, from `applyReset`'s timer and from `FactoryReset`. Two saves at
once also interleave writes to the same `.tmp` file, so this is a real bug in the fake (its
`-paired-file` can end up with the wrong list), not only a detector complaint.

Fix: add a field `saveMu sync.Mutex // one save at a time: k.sum and the .tmp file are shared`
to `k2` (next to `sum`), and hold it for the whole body of `save` (lock at the top, after the
`k.file == ""` check is fine; `defer` unlock). Holding it across the snapshot
(`k.v.Boot()`, `k.v.S.Save()`) is intended: the list written last is then the newest one. Do NOT
take `o.mu` in `save` (callers such as `applyReset` take `o.mu` after `save`; nothing calls
`save` with `o.mu` held today, keep it that way). `load` writes `k.sum` only during construction,
before any goroutine exists; leave it.

Regression test, new file `internal/orbfake/auth_race_test.go` (package `orbfake`, the internal
test package so it can reach `k2`): `TestSaveIsSerialised` builds the double the way
`auth_test.go:1304` does (`enforced(t, func(o *Orb) { o.SetPairedFile(path) })`, `path` under
`t.TempDir()`), takes `k := f.k2` under `f.mu`, then starts 8 goroutines that each call
`k.save(true)` 50 times, waits for them with a `sync.WaitGroup`, and then asserts that the file
exists, parses as `pairedFile`, and that no `.tmp` file is left behind. Under `-race` before the
fix this test must report a data race; after it, it must pass. No sleeps.

## Acceptance criteria

Run from `tools/orb-manager` with `PATH=/usr/local/go/bin:$PATH GOFLAGS=-buildvcs=false`:

1. `go test -race -run 'TestSignSpoolsBigBody|TestResetLanKnobConfirmErasesAndEndsThePair' -count=5 .` → `ok`
2. `go test -race -run TestSaveIsSerialised -count=3 ./internal/orbfake/` → `ok`
3. `go vet ./...` → clean
4. `sh ../../docs/specs/s3-gotest.sh` → `go test: all green` (or the known flaky test's re-run passing)

## Out of scope

- Any other file, `docs/specs/s3-gotest.sh` included. In particular Orb Manager's `-site`/online features (another branch is removing
  them), the signing proxy, `internal/orbauth`, and every other test.
- Do not change any assertion, message, timeout or sleep in the existing tests. No `t.Skip`.
- Do not "fix" other unsynchronised fields in orbfake (`armed`, `Verifier.Hosts/Port`); the lead
  decides those separately.
