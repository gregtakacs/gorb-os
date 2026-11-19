# k2-6: the protocol in Go, an orbfake that enforces it, and orbsdk.py pairing and signing

## Goal

Slice K2 (ruling 55). A Go package `internal/orbauth` carries the protocol for both sides
(client: pair, sign, unwrap; server: verify), `internal/orbfake` gains an **enforcing mode**
that answers K2 exactly as design §3–§9 say (so Orb Manager's tests in k2-7, and anyone's live
check, can run a full pair → signed write → replay round trip with no orb), and `orbsdk.py`
pairs with an orb and signs every request it sends. A cross-language test drives the real
`orbsdk.py` against the real `orbfake` binary.

## Read first

- `docs/specs/k2-design.md` — all of it (orbfake mirrors §3–§9 and every hostile row of §11).
- `apps/sdk/orbauth.py`, `tests/fixtures/k2-auth-vectors.json` (k2-1).
- `main/net/orb_auth.c` (k2-2) — the C side's decisions; orbfake must answer identically
  (status, `code`, `error` sentence) for every case.
- `tools/orb-manager/internal/orbfake/orbfake.go` (`New`, `ServeHTTP`'s switch, `writeJSON`,
  `serveStatus`), `device.go` (the device record, `SetAddress`), `apps.go` (installed rows, how a
  slug is known), and `orbfake_test.go` for test style.
- `tools/orb-manager/cmd/orbfake/main.go` — its flags.
- `apps/sdk/orbsdk.py` — `_post`, `install`, `main()`'s subcommands, `fail`.
- `tools/host_sdk_editor_test.py` — how a host suite drives `orbsdk.py`.

## Files owned

- create: `tools/orb-manager/internal/orbauth/orbauth.go`, `tools/orb-manager/internal/orbauth/orbauth_test.go`
- create: `tools/orb-manager/internal/orbfake/auth.go`, `tools/orb-manager/internal/orbfake/auth_test.go`
- modify: `tools/orb-manager/internal/orbfake/orbfake.go` — the enforcing gate in front of `ServeHTTP`'s switch, and status's `auth`/`boot` when enforcing
- modify: `tools/orb-manager/cmd/orbfake/main.go` — flags `-paired`, `-autopress`
- modify: `apps/sdk/orbsdk.py` — `pair`, `paired`, `unpair` subcommands; signing in `_post` and a `_get`
- create: `tools/host_orbsdk_pair_test.py` — orbsdk against the orbfake binary

## Contract

### `internal/orbauth` (stdlib only: `crypto/ecdh`, `crypto/sha256`, `crypto/hmac`, `crypto/rand`, `crypto/subtle`)

```go
type Pairing struct{ ID string; Secret []byte }          // hex id, 32-byte secret
type Clock struct{ Offset int64; Boot string }           // learned from status / a refusal
func (c *Clock) Sync(epoch int64, boot string)
func (c *Clock) Now() int64
func Commit(pub []byte) string
func Code(pkC, pkO []byte) string
func Secret(shared, pkC, pkO []byte) ([]byte, error)    // error on all-zero shared
func Canonical(method, target, bodySHA string, t int64, nonce, boot, caller string) string
func Sign(p Pairing, c *Clock, method, target string, body []byte) http.Header // the six X-Orb-* headers
func Unwrap(wrappedHex string, creatorSecret []byte, keyID, nonce string) ([]byte, error)
func BearerHeader(keyID string, secret []byte) string
// client side of design §3: Begin/Reveal/Wait over an http.Client, polling until paired,
// cancelled (410) or ctx done; onCode is called once with the 6 digits after a good reveal.
func PairOverLAN(ctx context.Context, h *http.Client, base, name, kind string, onCode func(string)) (Pairing, error)
// server side, for orbfake: the design §8 checks 1 and 5–11 over an *http.Request whose body
// has been read; answers (status, code) with 0 on pass.
type Verifier struct{ /* callers, nonce store, boot, now func */ }
```
`orbauth_test.go` reproduces every vector in `tests/fixtures/k2-auth-vectors.json` (path from
the test file: `../../../../tests/fixtures/k2-auth-vectors.json`), and a Sign → Verifier round
trip including replay, ±301 s, wrong boot, one flipped signature byte.

### orbfake's enforcing mode

- `(*Orb).Enforce(on bool)`; off by default, so every existing test is untouched. When on:
  status adds `"auth":1,"boot":"<32 hex>"`; every request goes through a gate implementing
  design §8 in order (host check against the listener's own host:port, the configured `-ip`
  (with or without the port) and `orb-<last 6 of mac>.local`; classes per design §6, copied as a
  Go table with a test that it equals the C table — the test parses
  `main/net/orb_auth.c`'s route table textually or runs `tools/host_auth_gate_test.py`'s
  extractor, your choice, but it must fail when they differ); pairing (§3) with a test hook
  `(*Orb).PairOnGlass() (code, name string, ok bool)` and `(*Orb).Knob(press bool)` (press
  answers yes, otherwise no); `(*Orb).Paired() []PairedCaller`; keys (§5); the paired list and
  remove (§9); `control/show` and `control/knob` (§7) recording what they did
  (`(*Orb).Shown() []string`, `(*Orb).KnobEvents() []string`, e.g. `"press pomodoro"`) with
  walkable = an installed app row, `menu` and `settings` not walkable, unknown → 404; the knob
  bucket and bounds; 413/415/400 as §8; `/api/v1/factory` → 403 `not_over_lan`;
  `(*Orb).FactoryReset()` empties the list (the cable's `RESET ALL`).
- Body integrity: orbfake reads the whole body and compares its SHA-256 with `X-Orb-Body`
  before the route runs.
- Answers carry design §8's sentence and code verbatim (share the table with the Go client as
  exported constants in `orbauth`).

### `cmd/orbfake`

- `-paired`: `Enforce(true)`.
- `-autopress`: after a good reveal, print `orbfake: pairing code 123456 for "<name>"` and press
  1 s later (for unattended runs). Without it, the code is printed and `-autopress` is the only
  way to answer (the fake has no knob): document that in the flag's help.
- `-paired-file PATH` (optional): load/save the paired list as JSON so a restarted fake keeps it.

### `orbsdk.py`

- `orbsdk.py pair <host> [--name NAME]` → design §3 as kind `sdk`, prints the code
  (`Check the orb shows 123 456, then press its knob.`) and waits; stores
  `{"<mac>": {"id","secret","host","name"}}` in `$XDG_CONFIG_HOME/gorb/pairings.json` (default
  `~/.config/gorb/pairings.json`), created 0600, directory 0700; `--store PATH` overrides (tests).
- `orbsdk.py paired <host>` prints the orb's paired list; `orbsdk.py unpair <host> <id>` removes one.
- `_post` (and a new `_get`) sign when the orb's status says `auth` and a pairing for its `mac`
  is stored, using `orbauth.Clock` from status, re-syncing and retrying once on
  `stale_time`/`stale_boot`. An `auth` orb with no stored pairing → `fail("<host> needs pairing
  first: orbsdk.py pair <host>")` before sending a write.
- `install` keeps working unchanged against an orb without `auth`.
- The SDK tarball (`cmd_dist`) carries `orbauth.py` beside `orbsdk.py` (it already walks
  `apps/sdk/`; prove it in the test).

## `tools/host_orbsdk_pair_test.py`

Builds `cmd/orbfake` (`go build -o <tmp>/orbfake ./cmd/orbfake` in `tools/orb-manager`, with
`GOFLAGS=-buildvcs=false`; SKIP with rc 0 only when `go` is absent), starts it on a free
127.0.0.1 port with `-paired -autopress` (kill it by its PID at the end, also on failure), and
with a temp `--store`:
1. `install`-style unsigned write before pairing → orbsdk fails with the "needs pairing first" line;
   a raw unsigned POST (urllib) → 401 `unpaired`.
2. `orbsdk.py pair` → stored, file mode 0600.
3. a signed write through orbsdk's `_post` (e.g. POST `/api/v1/config`) → 200.
4. the same signed request re-sent byte for byte (the test captures the headers) → 401 `replayed`.
5. Host header `evil.example` → 421; a `text/plain` POST to `/api/v1/pair/begin` → 415.
6. `unpair` itself → its next write 401 `unpaired`.
Prints `host_orbsdk_pair_test: N/N passed`.

## Acceptance criteria

1. `cd tools/orb-manager && go vet ./... && go test ./internal/orbauth/ ./internal/orbfake/` → ok.
2. `python3 tools/host_orbsdk_pair_test.py` → all passed, rc 0.
3. `sh docs/specs/s3-gotest.sh` → green (the whole Go suite; orbfake's default mode unchanged).
4. `python3 tools/host_crypto_test.py && python3 tools/host_auth_test.py` → rc 0.
5. `make check-sandbox` → green.

## Out of scope

- Orb Manager's server and UI (k2-7). No firmware change.
- Do not touch `tools/orb-manager/internal/firmware/`, `tools/orb-manager/cmd/orbpack`,
  `tools/orb-manager/packaging`, `.github/workflows/release.yml`.
- orbsdk cable pairing (design §12).
