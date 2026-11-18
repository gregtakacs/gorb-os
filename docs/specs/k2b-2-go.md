# k2b-2: the Go mirror and orbfake — phones are person callers, factory reset over the LAN

## Goal

Slice K2b (orb-os-net ruling 55, amended). k2b-1 changed the orb's C core and gate
(`main/net/orb_auth.c`, `main/net/orb_net.c`). This step makes the Go mirror
(`tools/orb-manager/internal/orbauth`) and the double built on it (`internal/orbfake`,
`cmd/orbfake`) say exactly the same: a phone has every right a manager has, the `RESET` class and
its three routes, the factory-reset state machine with its card and knob, the new refusal codes,
and `not_over_lan` gone. Orb Manager's UI is k2b-5's; this step does not touch it.

## Read first

- `docs/specs/k2b-design.md` — all of it; §1–§4, §8 and §10 are this step's contract.
- `main/net/orb_auth.c` / `orb_auth.h` as k2b-1 left them — the reference implementation the Go
  must equal: `ROUTES[]`, the refusal table, `orb_auth_may`, `person_scopes`, and the reset state
  machine (`orb_auth_reset_*`, `reset_prune`, the arm delay, `card_busy` in `orb_auth_pair_begin`).
- `tools/orb-manager/internal/orbauth/orbauth.go`:
  - ~85–135 `PersonScopes`, the refusal table (`not_over_lan` row ~119);
  - ~667–800 `Class`, the route table (`/api/v1/factory` → `ClassNever` ~721), `ClassOf`;
  - ~795–850 `PhoneOK`, `ClassScope`, `Allowed`;
  - ~1280–1460 the pairing state machine on `*Session` (`PairBegin`, `PairWait`, `PairOnGlass`,
    `PairKnob`, `prune`, `drop`), `SetKnobClock`; ~1531 `FactoryReset`;
  - ~1740–1800 the gate (step 4's `factory`/`not_over_lan` special case ~1765);
  - ~1939–2110 `Answer` and the route switch (`case "/api/v1/pair/begin":` ~2009, `"/api/v1/keys"`).
- `tools/orb-manager/internal/orbauth/orbauth_test.go` — how the Go side tests rights and pairing.
- `tools/orb-manager/internal/orbfake/auth.go` — `k2`, `Enforce`, `SetAutoPress` and the autopress
  loop, `Knob(press)` (~201), `FactoryReset` (~239), `serveGate`, `save`.
- `tools/orb-manager/internal/orbfake/fm.go` ~98 `serveFactory` (the non-enforcing door and what a
  reset does to the fake's device state); `internal/orbfake/orbfake.go` ~340–370 the route switch.
- `tools/orb-manager/internal/orbfake/auth_test.go` — its tests, including `firmwareRoutes` (~732),
  which reads `orb_auth.c`'s `ROUTES[]` and demands the Go table agree, and the refusal-sentence
  comparison (~1526).
- `tools/orb-manager/cmd/orbfake/main.go` — the `-paired`, `-autopress` flags and their help.
- `tools/orb-manager/device_contract_test.go` — it parses `orb_net.c`'s URI table; keep it green.

## Files owned

- modify: `tools/orb-manager/internal/orbauth/orbauth.go`, `tools/orb-manager/internal/orbauth/orbauth_test.go`
- modify: `tools/orb-manager/internal/orbfake/auth.go`, `tools/orb-manager/internal/orbfake/auth_test.go`
- modify: `tools/orb-manager/internal/orbfake/orbfake.go`, `tools/orb-manager/internal/orbfake/fm.go` — only for the routing of the three routes
- modify: `tools/orb-manager/cmd/orbfake/main.go` — the `-autopress` help text
- modify: `tools/orb-manager/device_contract_test.go`, `tools/orb-manager/internal/orbfake/orbfake_test.go`, `tools/orb-manager/internal/orbfake/door_bodies_test.go` — only where they pin the old factory door or phone limits
- modify: `tools/orb-manager/internal/orbnet/sign_test.go`, `tools/orb-manager/pairing_test.go` — only where they pin the old phone limits or `not_over_lan`

## Contract

### `orbauth` (equal to the C core)

- `ClassReset Class = "RESET"`; route rows POST `/api/v1/factory`, `/api/v1/factory/wait`,
  `/api/v1/factory/cancel` → `ClassReset`.
- `Allowed`: `manager`, `sdk`, `phone` → true for every class but `ClassNever`; keys unchanged
  (`ClassScope(ClassReset)` = 0). `PhoneOK` deleted. `PersonScopes(kind)` = all five for every
  person kind (comment updated).
- Refusals: `not_over_lan` removed; `card_busy` 409, `no_reset` 410, `too_late` 409,
  `reset_on_glass` 409 with the sentences of k2b-design §4 verbatim. Gate step 4: `ClassNever` →
  403 `forbidden`.
- `*Session` gains, with k2b-design §3.2's rules exactly (the knob clock for the 1500 ms arm
  delay and the 120 s expiry, the requester bound by id, prune on every entry, requester removal
  drops the card, `FactoryReset` drops it):
  `ResetRequest(c *Caller) (id string, e *Err)`, `ResetWait(c *Caller, id string) (state string, e *Err)`,
  `ResetCancel(c *Caller, id string) *Err`, `ResetOnGlass() (name, kind, state string, ok bool)`
  (`state` `"confirm"` or `"resetting"`), `ResetKnob(press bool) (confirmed bool)`.
- `PairBegin`: a reset waiting or confirmed → 409 `card_busy`, before `pairing_busy`.
- The route switch answers the three routes with k2b-design §3.1's bodies and checks
  (`application/json` 415, ≤ 512 bytes 413, exactly the listed keys 400, `confirm` exactly `"ALL"`,
  `reset` 16 lowercase hex), a key caller → 403 `forbidden`.
- The `control/show` and `control/knob` answers: `reset_on_glass` while a reset card is up
  (after the `pairing_on_glass` check).

### orbfake (k2b-design §8)

- Enforcing: the three routes go through the gate and the Session like every K2 route.
- `(*Orb).Knob(press)` answers a waiting reset card when one is up (as it answers a pairing card;
  a pairing card first if somehow both). New `(*Orb).ResetOnGlass() (name, kind, state string, ok bool)`.
- `-autopress` also presses a waiting reset card **2 s** after it appears; on stdout
  `factory reset card: "<name>" (<kind>)` when it appears and `factory reset confirmed` on the press.
- A confirmed reset is applied **2 s** after the press (`time.AfterFunc` or the existing loop):
  the Session's `FactoryReset()` (list empty), `save(true)` (the `-paired-file` rewritten empty),
  and the device state `serveFactory` leaves (`Name = "The Orb"`, `TZ = ""`). Until then wait
  answers `resetting`. After it, the requester's next signed request is 401 `unpaired`.
- Non-enforcing: `/api/v1/factory?confirm=ALL` stays as today; `/factory/wait` and `/cancel` are
  404 there (no such door on an older orb).
- `cmd/orbfake/main.go`: `-autopress` help says it answers pairing **and factory-reset** cards.

## Behaviour and edge cases (Go tests)

In `orbauth_test.go` (Session-level, a controllable knob clock) — k2b-design §10's rows:
1. Rights: a phone is `Allowed` on every class but `ClassNever`; a bearer and an all-scopes
   signed key are not `Allowed` on `ClassReset`; `PersonScopes("phone")` includes `ScopeApps`;
   a phone mints an `apps` key.
2. Request → id; second request (same caller, other caller) → `card_busy`; request during a
   begun and during a revealed pairing → `card_busy`; `PairBegin` during a waiting and a
   confirmed reset → `card_busy`.
3. `ResetKnob(true)` at +1499 ms → false and still waiting; at +1500 ms → true; later → false;
   wait → `resetting`; cancel → `too_late`.
4. `ResetKnob(false)` → gone, wait → `no_reset`. Another caller's wait/cancel → `no_reset`, card
   intact. Cancel by the requester → ok, then wait `no_reset`. Expiry at 120 s → `no_reset`.
   Requester removed → card gone. `FactoryReset` → card gone.
5. Bodies: `{}`, `{"confirm":"all"}`, extra key, wrong type, not JSON, `text/plain`, 513 bytes →
   400/415/413 as the C core answers.

In `orbfake/auth_test.go` (over HTTP against an enforcing fake, real signatures):
6. Unsigned POST `/api/v1/factory` (`text/plain`, no headers) → 401 `unpaired`; bearer key → 403
   `forbidden`; signed key with every scope → 403 `forbidden`.
7. A paired phone requests → 200 `confirm`; a replay of the same signed request → 401 `replayed`;
   a stale one (±301 s) → 401 `stale_time`.
8. While the card is up: `control/knob` with a bearer key → 409 `reset_on_glass` and the card is
   still waiting; a second request → 409 `card_busy`; `pair/begin` → 409 `card_busy`.
9. `Knob(false)` → wait 410 `no_reset`; a new request → `Knob(true)` after the arm delay → wait
   `resetting` → after the apply, `Paired()` is empty and the phone's next signed request is 401
   `unpaired`; with a paired file, the file holds no callers.
10. A paired phone passes the gate on `/api/v1/apps/install`, `/api/v1/ota`, `/api/v1/log`
    (no 403 `forbidden`; whatever the fake's handler answers after the gate is fine).
11. `firmwareRoutes` and the refusal-sentence comparison against `orb_auth.c` pass unchanged in
    their logic (they compare against k2b-1's C).

## Acceptance criteria

1. `export PATH=/usr/local/go/bin:$PATH GOFLAGS=-buildvcs=false; cd tools/orb-manager && go vet ./... && go test ./internal/orbauth/ ./internal/orbfake/` → ok.
2. `sh docs/specs/s3-gotest.sh` → `go test: all green` (or only the known flaky test, re-run green).
3. `python3 tools/host_orbsdk_pair_test.py | tail -2` → all passed, no SKIP.
4. `! grep -rn not_over_lan tools/orb-manager/internal tools/orb-manager/cmd`.
5. `make check-sandbox` → green apart from its named skips.

## Out of scope

- `tools/orb-manager/web/**`, `tools/orb-manager/security.go`, `tools/orb-manager/*.go` other than
  the tests named above (Orb Manager's UI and proxy are k2b-5's), `main/**`, `apps/**`,
  `tools/bench/**`.
- No change to pairing crypto, signing, nonces, bearer rules, key scopes.

## Notes

- Where a Go test pinned the old phone limit (a phone refused on APPS/FIRMWARE/DEBUG, a phone's
  `apps` key refused) invert it to the new rule; never delete a hostile case, only re-aim it.
- If `tools/orb-manager/web/tabs.js` or `fm_proxy_test.go` fail because they still mention
  `not_over_lan` or the old factory door, and the failure is only that, leave them (k2b-5 owns
  them) and say so in the report. `make check-sandbox` must still be green; if one of those makes it
  red, report `blocked` with the failing test.
