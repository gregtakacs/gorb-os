# orbfake, Orb Manager and the docs follow the install door's new reply

## Goal

Step i6-1 made `POST /api/v1/apps/install` answer with its first decision (bench finding F7):
refusals that are decided before the copy come back as `403/404/409/422/503/507` with a code
and the ladder's sentence; the knob ask answers `200 {"state":"confirming",…}`; an accepted
install answers `200 {"state":"installing",…,"checked":true|false}`; and the apps list carries
`try_error` beside `try_stem`/`try_why`. This step makes the device double (orbfake) mirror that
reply exactly, makes Orb Manager report a refusal from the reply in the same words it used to
read out of the ledger, pins the codes to the firmware source with a contract test, and documents
the door.

## Read first

- `docs/specs/i6-1-install-answer.md` — the contract, especially §2 (codes) and §4 (bodies).
  The firmware is ground truth: `main/app/orb_app_install.c` (`orb_app_answer_reply` and the
  code words) and `main/net/orb_net.c` (`h_apps_install`, the apps list's `try_error`).
- `tools/orb-manager/internal/orbfake/apps.go`: `serveAppInstall` (~620–690), `installGateLocked`
  (~697–790), the apps list body (~400–430, `try_stem`/`try_why`).
- `tools/orb-manager/internal/orbfake/k1_test.go` (`k1Install`, `TestK1OrbRefusesAppInstallsTheWayOrbAppInstallDoes`,
  `TestK1OrbDevsAreRefusedHeldAndSealedAsTheRulesSay`), `apps_test.go` (~150–170), `cards_test.go` (~410–425).
- `tools/orb-manager/internal/orbnet/apps.go` (`AppList`, `AppInstallCard*` ~150–290),
  `internal/orbnet/deviceapi.go` (`DeviceError`, `CardJobBusy`, `deviceError`).
- `tools/orb-manager/installflow.go` (~1000–1240: the install request, the busy wait, the
  `try_*` poll and its sentence `the dial refused %s: %s`; `deviceSentence`, `plainDeviceErr`
  ~2009–2104) and `installflow_test.go` (its fake devices, e.g. ~460–480, ~610–625, ~1150–1180).
- `tools/orb-manager/firmware_contract_test.go`: how the hub pins itself to the C source.
- `tools/orb-manager/adopt.go` `deviceReason` (~440–500): how the OTA codes got sentences.
- `apps/README.md` ~240–270: the install door as documented for app developers.

## Files owned

- modify: `tools/orb-manager/internal/orbfake/apps.go` — the reply and `try_error`
- modify: `tools/orb-manager/internal/orbfake/k1_test.go`, `tools/orb-manager/internal/orbfake/apps_test.go` — tests of the reply
- modify: `tools/orb-manager/internal/orbnet/apps.go` — `AppList.TryError`, the parsed install answer
- modify: `tools/orb-manager/internal/orbnet/deviceapi.go` — `(*DeviceError).AppRefusal`
- create: `tools/orb-manager/internal/orbnet/install_answer_test.go` — client parsing tests
- modify: `tools/orb-manager/installflow.go`, `tools/orb-manager/installflow_test.go` — use the reply
- modify: `tools/orb-manager/firmware_contract_test.go` — the install codes pinned to the C source
- modify: `apps/README.md` — the install door's replies

## Contract

1. **orbfake `serveAppInstall`** answers exactly as `h_apps_install` + the ladder do (§4 of i6-1):
   - unchanged: 400 for a bad id, 409 `{"error":"a card job is already running"}` while busy.
   - no such stem on the fake's card → `404 {"error":"not_found","stem":"…","detail":"no such app on the card"}`.
   - identical version → `409 {"error":"same_version","stem":"…","version":"<incoming>","detail":"<Title> <v> is already installed"}`.
   - signature: `RefuseSignature` "unsigned" / "untrusted" / any other word with developer mode
     off → `403` verdict `unsigned` and the firmware's unsigned sentence; "damaged" → verdict
     `damaged`; "tampered" → `tampered` (the fake's existing sentences).
   - knob ask → `200 {"state":"confirming","stem":"…","from":"<installed>","to":"<incoming>"}`,
     and the knob's outcome (the fake answers it at once, as today) goes to `try_*` with the code
     `downgrade_not_confirmed`, or installs. F14: another card on the glass (or the `busy` knob
     fixture) is refused before the card is promised: `409 {"error":"confirm_busy",…,"detail":
     "another question is on the orb's glass; try again"}`, try_* set alike.
   - accepted → `200 {"state":"installing","stem":"…","checked":true}`.
   - every refusal, sync or async, also sets `try_stem`/`try_why` and the new `try_error`; a post
     clears them first; a success leaves them empty. The listing writes `"try_error"` right after
     `"try_why"`.
   - The fake's sentences stay what they are (the hub tests quote them).
2. **orbnet**: `AppList` gains `TryError string \`json:"try_error,omitempty"\``.
   `AppInstallCard` / `AppInstallCardDeferred` keep their signatures. Add
   `type InstallAnswer struct { State, Stem, From, To string; Checked *bool }` and
   `func ParseInstallAnswer(raw json.RawMessage) (InstallAnswer, error)`. Add
   `func (e *DeviceError) AppRefusal() (code, detail string, ok bool)`: ok when the status is one
   of 403/404/409/422/503/507/500 and the body is `{"error":<one of the i6-1 codes>,"detail":…}`.
   `CardJobBusy` must stay false for every one of them (none says `card job`).
3. **installflow** (the library install's per-app step):
   - the post's error: when `AppRefusal` is ok → return `fmt.Errorf("the dial refused %s: %s", slug, detail)`
     immediately — the same sentence the `try_*` poll produces today, with no ledger poll and no
     busy wait. A 409 `same_version` is never retried as busy.
   - a 200 `confirming` answer → `send(installStep{Step: slug, Action: "installing", Note: "the orb asks for a knob press to install " + to + " over " + from})`
     unless the forced-downgrade branch already sent its note; then the poll runs as today (it
     reports the knob's outcome from `try_*`).
   - a 200 `installing` answer (either `checked`) and a firmware that sends no body → as today.
4. **Contract test** (`firmware_contract_test.go`, skips when the C source is absent, as its
   siblings do): read every code word i6-1 renders (from `orb_app_install.c`) and assert the set
   equals the set orbfake can answer and the set `AppRefusal` accepts; assert the reply's key
   names (`state`, `stem`, `checked`, `from`, `to`, `error`, `detail`, `version`, `verdict`) and
   the list's `try_error` appear in the C source.
5. **apps/README.md**: in the install section, a short table of the replies (the 200 states, each
   refusal code with its status and what it means) and one sentence that knob outcomes and
   anything after the copy starts are read from the apps list's `try_stem`/`try_why`/`try_error`.

## Behaviour and edge cases

- An unsigned install through the hub: the run ends with "the dial refused clock: this app is not
  signed by a key this orb trusts; …" without waiting a poll interval.
- A forced older install: one note for the knob, then the knob's outcome from the ledger.
- An orb on older firmware (always 200 installing, no `try_error`): the run is unchanged.
- The SDK (`apps/sdk/orbsdk.py install`) already fails on any non-200 with the body; leave it.

## Acceptance criteria

1. `cd tools/orb-manager && go vet ./... && go test ./internal/orbfake/ ./internal/orbnet/ -count=1` → ok.
2. `cd tools/orb-manager && go test . -count=1 -run 'Install|Contract|K1' ` → ok, including new tests:
   a 403 signature reply ends the run with the dial's sentence and no AppsList call after the post;
   a 409 same_version is not retried; a 200 confirming sends the knob note and then reports the
   ledger's refusal.
3. `cd tools/orb-manager && go test ./internal/orbfake/ -count=1 -v -run 'K1|Install'` → the new
   orbfake tests assert status, code and detail for: identical, unsigned (dev off), damaged,
   tampered, missing stem, confirming + refused, confirming + pressed, accepted; and `try_error`.
4. `bash docs/specs/i6-gate.sh` → `i6-gate: green`.

## Out of scope

- Firmware (`main/`): done in i6-1; do not touch it.
- The cable/serial code (`roster.go`, `cableproof.go`, `launchprobe.go`, `pairing.go`, `fleet.go`,
  `onlyorb.go`, `main.go`) and the theme upload path: other slices own them.
- The web page (`tools/orb-manager/web/`): the run's steps already carry the sentence.
- Do not modify: `docs/specs/i6-gate.sh`, `docs/specs/i4-dram-check.sh`, `tools/host_*.py`.
