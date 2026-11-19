# ki-2: one card on the glass in orbauth and orbfake, and a confirm card that really waits

## Goal

The Go mirror of `docs/specs/ki-1-fw-cards.md`. K1 (version order, the knob confirm card) and
K2/K2b (pairing, factory reset behind the knob) are merged on branch `integration`; the firmware
gets "one card on the glass at a time across pairing, reset and the K1 confirm card" in ki-1.
This step gives `orbauth.Session` the same rule, and makes orbfake model all three cards: the K1
confirm card becomes a real card that is **up for a while** (held by the OTA request until a knob
answer or a timeout), so a test — and a person running `orbfake -paired -autopress` with the SDK —
can see a pair/begin or a factory reset refused `card_busy` while it is up, and an OTA refused
`confirm_busy` while a pairing or reset card is up. These are hostile cases; the rules are exact.

## Read first

- `docs/specs/ki-1-fw-cards.md` — the rule, the firmware's refusal order, the `confirm_on_glass` code.
- `docs/specs/k2b-design.md` §3.1–§3.5, §8 — `card_busy`, the reset card, orbfake's reset card and `-autopress`.
- `tools/orb-manager/internal/orbauth/orbauth.go` — `Session` (fields `p`, `reset`, `mu`),
  `PairBegin` (the `card_busy` check before `pairing_busy`), `ResetRequest` (its `card_busy`
  condition), `PairOnGlass`, `ResetOnGlass`, `FactoryReset`, the refusal table (rows `card_busy`,
  `reset_on_glass`, `pairing_on_glass`), and `(*Verifier).control` (the two control routes).
- `tools/orb-manager/internal/orbauth/orbauth_test.go` — the style, and the vocabulary table test
  (the list holding `"reset_on_glass"`).
- `tools/orb-manager/internal/orbfake/device.go` — `serveOTA` (the `firmware.OrderAsk` arm and
  `KnobAnswer`), `SetKnobAnswer`; `internal/orbfake/apps.go` — `installGateLocked` (the app ask);
  `internal/orbfake/auth.go` — `Enforce`, `SetAutoPress`, `Knob`, `(*k2).after` (the reset card
  printer and its 2 s autopress), `ResetOnGlass`.
- `tools/orb-manager/cmd/orbfake/main.go` — the flags and the usage comment at the top.
- `tools/orb-manager/internal/orbfake/auth_test.go` — how tests pair, sign and drive the
  enforcing fake (copy its helpers' use; do not invent a second signer).
- `main/net/orb_net.c` `ota_confirm_words` — the firmware's card copy, which the fake reuses.

## Files owned

- modify: `tools/orb-manager/internal/orbauth/orbauth.go`, `tools/orb-manager/internal/orbauth/orbauth_test.go` — the confirm slot, the cross refusals, `confirm_on_glass`
- modify: `tools/orb-manager/internal/orbfake/device.go`, `tools/orb-manager/internal/orbfake/apps.go`, `tools/orb-manager/internal/orbfake/auth.go`, `tools/orb-manager/internal/orbfake/orbfake.go` — the held confirm card
- create: `tools/orb-manager/internal/orbfake/cards_test.go` — the cross-card tests
- modify: `tools/orb-manager/internal/orbfake/auth_test.go`, `tools/orb-manager/internal/orbfake/orbfake_test.go` — only if an existing test must follow a changed behaviour (say which)
- modify: `tools/orb-manager/cmd/orbfake/main.go` — the binary holds confirm cards

## Contract

### orbauth (`orbauth.go`)

1. `Session` gains the confirm slot, under the same `s.mu`:
   ```go
   confirm *confirmState // integration (ki-2): K1's knob confirm card, RAM-only; nil = none
   ```
   `type confirmState struct{ title, body string }`.
2. ```go
   // ConfirmBegin puts K1's confirm card on the glass. False — the caller answers confirm_busy —
   // while any card holds the glass: a pairing begun or on the glass (pBegin, pConfirm), a reset
   // card waiting or confirmed, or another confirm card. Both prunes run first.
   func (s *Session) ConfirmBegin(title, body string) bool
   // ConfirmEnd takes the confirm card down; a no-op when none is up.
   func (s *Session) ConfirmEnd()
   // ConfirmOnGlass is the card's words while it is up.
   func (s *Session) ConfirmOnGlass() (title, body string, ok bool)
   ```
   If `Verifier` already forwards `PairOnGlass`/`ResetOnGlass` to `S`, add `ConfirmOnGlass` the same way.
3. `PairBegin`: `s.confirm != nil` → `card_busy`, checked together with the existing
   `s.reset != nil` check (after the `full` check, before `pairing_busy`).
4. `ResetRequest`: `s.confirm != nil` → `card_busy`, in the existing busy condition (after the
   `forbidden` check for a key, exactly as today).
5. Refusal table row beside `reset_on_glass`: `{409, "confirm_on_glass", "a confirmation is waiting on the orb's screen"}`.
6. `(*Verifier).control`, both routes: after the `reset_on_glass` check,
   `if _, _, ok := v.S.ConfirmOnGlass(); ok { return jsonError("confirm_on_glass") }`.
7. `FactoryReset` does not touch the confirm slot (the firmware's `orb_auth_clear` doesn't either;
   the card belongs to the request that raised it, which takes it down).

### orbfake

8. One confirm slot per device, used by both askers (the OTA order ask and the app install ask),
   with o.mu held by the caller:
   - `confirmBeginLocked(title, body string) bool`: enforcing (`o.k2 != nil`) →
     `o.k2.v.S.ConfirmBegin(title, body)`; not enforcing → the fake's own slot (a field on `Orb`;
     no pairing or reset card exists in that mode, so only another confirm card makes it busy).
   - `confirmEndLocked()`, and exported `func (o *Orb) ConfirmOnGlass() (title, body string, ok bool)`.
   - Lock order: `o.mu`, then `Session.mu`. Nothing may take `o.mu` while holding `Session.mu`
     (check `orbGlass` and every callback the Verifier makes; the race detector run below is part
     of the gate).
9. The card's words are the firmware's (`ota_confirm_words`): title `OLDER FIRMWARE` /
   `SAME RELEASE` / `FIRMWARE` by the order's reason, body e.g.
   `Install firmware <to> over <from>? Press the knob to allow. Turn it to cancel.` If
   `firmware.Order` does not tell the three reasons apart, use `OLDER FIRMWARE` when the incoming
   version compares older and `FIRMWARE` otherwise, and say so.
10. `KnobAnswer` gains one value, `"hold"`, and keeps every existing one:
    - `"busy"` → 409 `{"error":"confirm_busy"}` at once (a card already on the glass, as today);
    - otherwise `confirmBeginLocked` first: false → 409 `{"error":"confirm_busy"}`, nothing staged
      (app install: refusal `another question is on the orb's glass; try again`);
    - `"press"` → allowed (the downlog line as today), card down; `"turn"`, `"none"`, `""` →
      card down, refused as today (`downgrade_not_confirmed` / `the older version was not allowed
      on the orb`). These answer immediately: existing hub tests keep their timing;
    - `"hold"` (OTA only) → the card **stays up**: `serveOTA` releases `o.mu` and waits for the
      first of: `Knob(true)` (allow), `Knob(false)` (cancel), the confirm wait passing (timeout),
      or the request's context ending (client gone). Then it re-locks, takes the card down, and
      answers: allow → continue to the signature check and staging exactly as the `"press"` path;
      cancel or timeout → 409 `downgrade_not_confirmed` with `from`/`to`; client gone → nothing
      staged, no answer needed. Re-take the device pointer (`o.deviceLocked()`) after re-locking;
      do not re-run the order check (the firmware does not either, and no second OTA can stage
      while the card is up — it is refused `confirm_busy`).
    - `"hold"` on the app install path → answered like `"none"` (the install runs under `o.mu`
      and must not wait there): named omission, write it in the `installGateLocked` comment.
11. `func (o *Orb) SetConfirmWait(d time.Duration)` — the hold's timeout; default 60 s
    (`ORB_CONFIRM_WAIT_MS`). Tests set it short.
12. `Knob(press bool)`: a held confirm card first — `press` true allows, false cancels — then the
    pairing card, then the reset card, then the app arming, as today. It must work with the gate
    down too (today it returns early when `o.k2 == nil`; the confirm card comes before that return).
13. `-autopress` (`o.autoPress`) and a held confirm card: when the card goes up, print
    `confirm card: "<title>" <body>` (one line, stdout, `fmt.Printf("confirm card: %q %s\n", ...)`),
    and 2 s later press it (`Knob(true)`) and print `confirm card pressed` if that press was the
    answer that landed. Without autopress the line is still printed and the card waits for
    `Knob` or the timeout. Autopress applies whether or not the gate is up.
14. `cmd/orbfake/main.go`: the binary holds confirm cards — call `f.SetKnobAnswer("hold")` at
    start — and the usage comment and the `-autopress` flag text say that `-autopress` also
    presses a confirm card (an OTA the version order cannot decide alone) two seconds after it
    appears, and that without it such an OTA waits up to 60 s and is refused.

## Behaviour and edge cases (each one is a test)

orbauth (`orbauth_test.go`):
- `ConfirmBegin` false while a pairing is begun (not revealed), while one is on the glass, while a
  reset waits, after a reset is confirmed, while another confirm card is up; true once each of
  those has ended (pairing expired or finished, reset cancelled, `ConfirmEnd`).
- With a confirm card up: `PairBegin` → `card_busy` (not `pairing_busy`), no pairing state;
  `ResetRequest` from a person → `card_busy`, no reset card; from a key → `forbidden` still.
- Control show and knob with a confirm card up → 409 `confirm_on_glass`; the vocabulary test
  lists `confirm_on_glass` with 409 and its sentence.

orbfake (`cards_test.go`, against the enforcing fake over HTTP with signed requests, the way
`auth_test.go` does; `SetKnobAnswer("hold")`, `SetConfirmWait` a few seconds):
- An older-version `POST /api/v1/ota` started in a goroutine raises the card (`ConfirmOnGlass`
  ok, poll for it). While it is up: a signed `pair/begin` → 409 `card_busy`; a signed
  `POST /api/v1/factory {"confirm":"ALL"}` → 409 `card_busy` and `ResetOnGlass` stays false;
  `control/knob` and `control/show` → 409 `confirm_on_glass`; a second older OTA → 409
  `confirm_busy`. Then `Knob(true)` → the first OTA answers 200 staged, the downlog has the line,
  and a pair/begin now succeeds.
- `Knob(false)` on a held card → 409 `downgrade_not_confirmed`, nothing staged, card down.
- The wait passing → 409 `downgrade_not_confirmed`, card down.
- The client cancelling its request while the card is up → card down, nothing staged.
- A reset card up (requested by a paired caller) → an older OTA → 409 `confirm_busy`, nothing
  staged, the reset card unchanged; a pairing begun but not revealed → 409 `confirm_busy`; a
  pairing on the glass → 409 `confirm_busy`. The same three for an older app install → the busy
  sentence, the app not installed.
- The identical version → 409 `same_version`, no card ever up; a newer version → staged, no card.
- Autopress with a held card → staged without any `Knob` call from the test, after about 2 s.
- Gate down (`Enforce(false)`) with `"hold"`: the card goes up and `Knob(true)` answers it.
- `go test -race` over `internal/orbauth` and `internal/orbfake` passes.

## Acceptance criteria

1. `cd tools/orb-manager && go vet ./... && go test ./internal/orbauth/ ./internal/orbfake/` → ok.
2. `cd tools/orb-manager && go test -race ./internal/orbauth/ ./internal/orbfake/` → ok.
3. `sh docs/specs/s3-gotest.sh` → `go test: all green` (or only the named flaky test re-run green).
4. `python3 tools/host_orbsdk_pair_test.py` passes without SKIP.
5. `make check-sandbox` passes.

## Out of scope

- Firmware (`main/**`) — ki-1. Orb Manager's own code and web UI (`tools/orb-manager/*.go` at the
  package root, `tools/orb-manager/web/**`) — unchanged; its tests use the immediate answers.
- No new routes, no change to existing refusal words.
- Do not modify: `main/`, `tools/orb-manager/web/`, `apps/`, `tools/bench/`, `tests/fixtures/`.

## Notes

- The orbfake binary is used live with `apps/sdk/orbsdk.py pair`, `tools/bench/orbsign.py` and the
  real Orb Manager; after this step `orbfake -paired -autopress` must still pair (1 s press), still
  confirm a factory reset (2 s press), and now also confirm an older OTA (2 s press).
- Never hold `o.mu` while waiting for the knob; never sleep in a test where a poll with a deadline
  works.
