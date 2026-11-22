# k1-6: Orb Manager keeps the one version order in its server; `force` no longer skips it

## Goal

Slice K1, step 6 of 6 (ruling 56 on the hub's side). Orb Manager's server applies the orb's
version order (`docs/signing.md` §5) to firmware pushed over Wi-Fi and to app installs:
the identical version is refused **even with `force`**; anything not strictly newer is pushed
only with `force`, is logged as a downgrade, and tells the owner the orb will ask for a knob
press. The orb's new refusals (k1-2, k1-3) reach the page in plain words. The fake orb behaves
like a K1 orb so all of this is tested without hardware.

## Read first

- `docs/signing.md` §5; `docs/specs/k1-design.md` decisions 7 and 8.
- `docs/specs/k1-2-ota.md` "POST /api/v1/ota" (the orb's answers: `409 same_version`,
  `409 downgrade_not_confirmed`, `409 confirm_busy`, `403 signature` with `verdict`/`detail`,
  `400 not_an_image`) and `docs/specs/k1-3-app-install.md` (the install refusal sentences, the
  apps-list `version`, `sig`, `sig_role`, `held` fields).
- `tools/orb-manager/adopt.go` `handleOrbUpdate` (~127–330) and `deviceReason` (~428).
- `tools/orb-manager/installflow.go` `installRun` (~649) and `installOneApp` (~976): `force`
  (D38) and the "row stands but the card copy is gone" path.
- `tools/orb-manager/internal/firmware/version.go` (`ParseVersion`, `Version.Compare`) and
  `firmware.go` `Compare`/`Verdict` (~870–960).
- `tools/orb-manager/internal/orbnet/apps.go` (`AppInstalledRow`, `ParseApp` in
  `appcontainer.go` for the blob's version).
- `tools/orb-manager/internal/orbfake/orbfake.go` (`/api/v1/ota` ~332, `/api/v1/apps/install`
  ~381) and `device.go` (its state, `OTAState`).
- `tools/orb-manager/web/app.js` `wifiUpdate` (~1019–1100) — the overridable second press.
- The existing tests that pin today's behaviour and must change with it: grep
  `-rn "overridable\|same-version\|Force\|force=1" tools/orb-manager/*_test.go`.

## Files owned

- create: `tools/orb-manager/internal/firmware/order.go`, `order_test.go` — `Order`
- modify: `tools/orb-manager/adopt.go`, `tools/orb-manager/adopt_test.go`
- modify: `tools/orb-manager/installflow.go`, `tools/orb-manager/installflow_test.go`
- modify: `tools/orb-manager/internal/orbnet/apps.go` — `Version`, `Sig`, `SigRole`, `Held` on installed rows
- modify: `tools/orb-manager/internal/orbfake/orbfake.go`, `tools/orb-manager/internal/orbfake/device.go` — K1 behaviour
- create: `tools/orb-manager/internal/orbfake/k1_test.go`
- modify: `tools/orb-manager/web/app.js` — the downgrade press's words; identical has no second press
- modify: `tools/orb-manager/device_contract_test.go`, `tools/orb-manager/webui_test.go` — only where they pin the changed words or fields
- create: `tests/fixtures/k1/version-order.json` — the shared order table

## Contract

### `firmware.Order`

```go
type OrderVerdict string
const (
    OrderNewer     OrderVerdict = "newer"
    OrderIdentical OrderVerdict = "identical"
    OrderAsk       OrderVerdict = "ask"
)
// Order is docs/signing.md §5, the same function as the orb's orb_version_order:
// identical = byte-equal and non-empty; newer = both parse (ParseVersion) and incoming > installed;
// everything else asks.
func Order(installed, incoming string) OrderVerdict
```
`tests/fixtures/k1/version-order.json`: `{"format":1,"cases":[{"installed","incoming","want"}]}`
with at least the 15 version cases k1-1's suite uses; `order_test.go` runs every case. (The
lead's check runs the same file through the orb's C driver.)

### Firmware over Wi-Fi (`handleOrbUpdate`)

- `Order(st.FW, b.Version)`:
  - `identical` → refused with `"<ip> already runs this firmware (<v>)"`, fields
    `{"verdict":"identical","overridable":false}` — **with or without `force`**.
  - `newer` → pushed as today.
  - `ask`, no `force` → refused with fields `{"verdict":"downgrade"|"same-version"|"unknown","overridable":true,"from","to"}`
    (the old `Compare` verdict word where it names the case, `unknown` otherwise) and the sentence
    ending `; pushing it needs a knob press on the orb`.
  - `ask`, `force` → `log.Printf("orb-manager: downgrade over Wi-Fi %s: %s -> %s (forced; the orb asks for a knob press)", ...)`,
    progress state `"confirm on the orb"` before the upload starts, then pushed.
- The orb's answers, by `error` field: `same_version` → `"the orb already runs <version>"`;
  `downgrade_not_confirmed` → `"nobody pressed the knob on the orb within a minute; nothing changed"`;
  `confirm_busy` → `"the orb is already asking something on its glass; try again"`;
  `signature` → `"the orb refused the firmware's signature (<verdict>): <detail>. Over Wi-Fi an orb takes only a release signed with the release key; the USB cable can flash anything."`;
  `not_an_image` → `"the orb says this is not a firmware image: <detail>"`. Unknown errors keep
  `deviceReason`'s generic form. All of them say nothing was changed on the orb.

### App installs (`installOneApp`)

For a slug the orb already lists in `installed` with a `version`:
`Order(row.Version, blobVersion)` where `blobVersion` is the blob's header version (`ParseApp`):
- `identical`: never installed, `force` or not. If the card copy is missing (the existing
  `needsCardBytes && !cardHolds` case) the bytes are uploaded to the card and the step reports
  `restored the card copy; <v> is already installed` without an install request; otherwise the
  step is `skipped` with `already runs <v>`.
- `ask`, no `force`: unchanged (the row stands → `skipped`, `already on the dial`).
- `ask`, `force`: `log.Printf("orb-manager: app downgrade %s on %s: %s -> %s (forced; the orb asks for a knob press)", ...)`,
  a step note `the orb asks for a knob press to install <v> over <installed>`, then the install.
- `newer`: unchanged.
A row with no `version` field (a pre-K1 orb) keeps today's behaviour exactly.
The orb's install refusals (k1-3's sentences) reach the step's error verbatim.

### The fake orb

Configurable on the fake device (fields with setters the tests use): `KnobAnswer`
(`"press"`, `"turn"`, `"none"`; default `"none"`), `RefuseSignature` (`""` or a verdict word),
`DevMode bool`. `/api/v1/ota` reads the uploaded image's version (`firmware.findAppDesc` or the
exported equivalent) and answers exactly as k1-2 says: identical → 409 `same_version`; `ask` →
press: stage + `downlog` entry recorded on the fake, turn/none → 409 `downgrade_not_confirmed`;
`RefuseSignature` set → 403 `signature`. `/api/v1/apps/install` applies the same order with the
same knob answer and k1-3's sentences; installed rows carry `version`, `sig`, `sig_role`/`held`;
`/api/v1/status` carries `dev_mode`.

### The page (`app.js`)

The overridable second press reads `Push it anyway (press the knob on the orb when it asks)`
and the state line says the orb will ask; an `identical` refusal shows the sentence with no
second press. No other page change.

## Behaviour and edge cases (tests)

- Firmware: identical + force → refused, nothing posted to the fake; older without force →
  refused overridable; older + force with `KnobAnswer: press` → staged, downgrade logged;
  with `turn` → the knob sentence, nothing staged; `RefuseSignature: "untrusted"` → the
  signature sentence; same release other build + force → pushed (ask); unparseable orb version
  + force → pushed (ask).
- Apps: identical + force → no install request reaches the fake; identical with the card copy
  missing → upload only; older + force + press → installed, logged; older + force + turn → the
  orb's sentence; a pre-K1 row (no version) → today's behaviour.
- `Order` over `version-order.json`.

## Acceptance criteria

1. `bash docs/specs/k1-6-verify.sh` → `k1-6-verify: ok` (go vet, the whole Go suite, the shared
   order table through Go and through the orb's C driver, the gate).
2. `cd tools/orb-manager && go test -count=1 -run 'Order|K1|OrbUpdate|InstallOneApp' ./...` → ok.

## Out of scope

- Signature checking inside Orb Manager (the orb checks; the hub only reports), developer mode
  controls (knob-only), pairing (K2), any firmware or workflow file.
