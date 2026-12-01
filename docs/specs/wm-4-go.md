# wm-4: the Go twins and the hub's doors (orbauth invites, orbfake's try, the relays)

## Goal

Slice WM (`docs/specs/wm-design.md`) §5. Orb Manager's Go copy of the orb (`internal/orbauth`'s
`Session`, served by `internal/orbfake`) learns invites and the invite-proving reveal exactly as
wm-1 built them in C, and the fake's Wi-Fi join on a running orb becomes wm-2's try. The hub's two
doors follow: the `/orb/` proxy may read `GET /api/v1/wifi/try`, and the hosted settings page's
relay carries the three invite routes, hands its page the invite already unwrapped (the page has no
secret: the relay signs), and stops carrying `/api/v1/reprov`.

## Read first

- `docs/specs/wm-design.md` §1.1 (the try's shapes), §2 (invites), §5, §8.
- `tests/fixtures/k2-auth-vectors.json` — the `invite` vector (wm-1) every implementation checks.
- `tools/orb-manager/internal/orbauth/orbauth.go`:
  - ~280–330 `Secret`, `Wrap`, `Unwrap`; ~470–530 `Pairing` (the caller side);
  - ~1027–1150 `Session`, `Caller`, `SetKnobClock`; ~1403–1560 `PairBegin`, `PairReveal`,
    `PairWait`, `PairOnGlass`, `PairKnob` (the caller creation to share);
  - ~1667–1790 the reset card (`ResetRequest`, `ResetWait`, `ResetCancel`: the by-id owner check);
  - the refusal table (~140–200) and the route table (~730–760), which wm-1 and wm-2 extended.
- `tools/orb-manager/internal/orbauth/*_test.go` — the vectors test and the reset tests to imitate.
- `tools/orb-manager/internal/orbfake/auth.go` — how enforcing mode dispatches the protocol routes
  (`k2`, `after`, `/api/v1/pair/reveal`, the reset routes); `orbfake.go` ~340–410 (the route switch);
  `device.go` ~90–140 (device fields), ~347–475 (`serveWifiScan`, `serveWifiJoin`).
- `tools/orb-manager/security.go` ~380–470 — the `/orb/` proxy allow-list.
- `tools/orb-manager/settingsdoor.go` ~440–560 (the relay list, `settingsRouteClass`,
  `settingsRelayed`), ~563–640 (`settingsRelay`), ~660–740 (`settingsRelayWriter`);
  `proxy.go` `proxyOrb` (where the hub signs, and with which nonce); `pairing.go` (`pairEntry`, the
  hub's secret per orb).
- `tools/orb-manager/settingsdoor_test.go` ~987–1040 `TestSettingsRoutesMatchOrbAuth`, and the relay
  tests; `tools/orb-manager/reset_lan_test.go` (driving an enforcing orbfake through the hub).

## Files owned

- modify: `tools/orb-manager/internal/orbauth/orbauth.go` — invites, `InviteProof`, `Unwrap16`, `PairRevealInvite`
- create: `tools/orb-manager/internal/orbauth/invite_test.go` — the Go hostile cases and the vector
- modify: `tools/orb-manager/internal/orbfake/auth.go`, `tools/orb-manager/internal/orbfake/orbfake.go`, `tools/orb-manager/internal/orbfake/device.go` — invite routes, the try
- create: `tools/orb-manager/internal/orbfake/wifitry_test.go`, `tools/orb-manager/internal/orbfake/invite_test.go`
- modify: `tools/orb-manager/security.go` — GET `/api/v1/wifi/try`
- modify: `tools/orb-manager/settingsdoor.go` — the invite routes, the unwrap, `/api/v1/reprov` out
- modify: `tools/orb-manager/settingsdoor_test.go`, `tools/orb-manager/security_test.go` — the doors' tests
- create: `tools/orb-manager/invite_relay_test.go` — the hosted invite end to end
- modify: `tools/orb-manager/web/words.en.js` — the one entry `hub.refuse.settings-invite-unreadable`
- modify: `tools/orb-manager/internal/orbauth/orbauth_test.go`, `tools/orb-manager/internal/orbfake/auth_test.go`, `tools/orb-manager/device_contract_test.go` — only the guards that pin the Go refusal table, the design docs it reads (add `wm-design.md`) and the device route set, for this step's new rows

## Contract

### `internal/orbauth`

```go
const InviteLabel = "GORB-INVITE-1"
const InviteTTL = 120 * time.Second
func InviteProof(invite, pairID, pkc, pko []byte, name string) []byte // HMAC-SHA256, wm-design §2.2
func Unwrap16(wrapped, creatorSecret, id, nonceHex []byte) []byte    // XOR with Wrap's mask[:16]
func (s *Session) InviteMint(c *Caller, nonceHex string) (id string, wrapped []byte, e *Err)
func (s *Session) InviteWait(c *Caller, id string) (state, name string, e *Err)
func (s *Session) InviteCancel(c *Caller, id string) *Err
func (s *Session) InviteGlass() (hex string)       // replaces any invite; owner none
func (s *Session) InviteNoteTake() (name string, ok bool)
func (s *Session) PairRevealInvite(id, pubHex, proofHex string) (callerID string, e *Err)
```
Rules: `wm-design.md` §2.1–§2.3 exactly (one live invite, replace on mint, owner by caller id,
120 s life on the Session's knob clock, used kept 30 s, a wrong proof burns, no invite → 410
`no_invite`, full → 409 `full` with the invite kept, a key minter → 403 `forbidden`). The caller a
proof creates is made by the same code `PairKnob`'s yes uses (share it). `PairReveal` is unchanged.
Constant-time compares (`hmac.Equal`).

### `internal/orbfake` (enforcing mode, `-paired`)

- POST `/api/v1/pair/invite` (echoes `X-Orb-Nonce` like the keys route), `/wait`, `/cancel` through
  the Session; `/api/v1/pair/reveal` with a `proof` key goes to `PairRevealInvite` and answers
  `{"state":"paired","id":…}`; without one, today's path. A used invite prints
  `paired by invite: "<name>"` on stdout (the glass note's stand-in).
- The try: `Device` gains `TryRefuse map[string]string`, `TryIP string`, `TryDelay time.Duration`
  and the try's state. On a device that is not `Provisioning`, `/api/v1/wifi/join` validates as
  §1.1 (`pass_rejected` for a password the §1.3 rule refuses, 409 `wifi_trying` while busy) and
  answers `{"state":"trying","ssid":…,"from":…,"limit_s":30}` (`from` is the device's current
  `Joined.SSID`); the first `GET /api/v1/wifi/try` at least `TryDelay` after the start moves it to
  `back` (why `TryRefuse[ssid]`, ip the device's own) or `joined` (ip `TryIP`, default the device's
  own; `Joined` becomes the new pair). `GET /api/v1/wifi/scan` while busy → 409 `wifi_trying`. A
  provisioning device keeps today's join exactly. Refusal bodies carry `error` and `code` as the
  firmware's.
- `GET /api/v1/wifi/try` is gated like every route (class `WIFI`).

### The hub

- `security.go`: GET `/api/v1/wifi/try` joins the `/orb/` allow-list (nothing else changes).
- `settingsdoor.go`: the relay list gains POST `/api/v1/pair/invite`, `/api/v1/pair/invite/wait`,
  `/api/v1/pair/invite/cancel` (classes from `ROUTES[]`, so `TestSettingsRoutesMatchOrbAuth`
  holds) and loses POST `/api/v1/reprov`. For `/api/v1/pair/invite` with status 200 the relay
  buffers the orb's answer (≤ 512 bytes), unwraps `wrapped` with `Unwrap16(wrapped, the hub's
  secret for this orb, id, the X-Orb-Nonce the hub signed that request with)` and answers the page
  **200** `{"id":"<16 hex>","invite":"<32 hex>","expires":<as sent>}` with no `X-Orb-Nonce` header.
  An answer that does not parse, or a missing nonce, → **502** with the hub's refusal sentence
  `hub.refuse.settings-invite-unreadable`, added to `web/words.en.js` beside the other
  `hub.refuse.settings-*` entries with the text `Orb Manager could not read the orb's answer to the
  invite.` Any other status passes through as today.

## Behaviour and edge cases (Go tests)

- `internal/orbauth/invite_test.go`: the fixture's `invite` vector (proof and `Unwrap16`); every
  §8 row marked Go: key minter, two mints (same caller, another caller, the glass), wrong proof
  burns, proof over another pair id / pkO / name, expiry on the knob clock (119 s alive, 121 s
  dead), used twice, another caller's wait/cancel, full keeps the invite, `InviteNoteTake` once.
- `internal/orbfake/invite_test.go`: over HTTP with signed requests (the test helpers that sign):
  unsigned mint 401, mint → reveal with proof → the new caller's signed `GET /api/v1/paired` 200.
- `internal/orbfake/wifitry_test.go`: a refused SSID ends `back` with its why; another ends
  `joined` at `TryIP`; a second join while busy 409 `wifi_trying`; a scan while busy 409; a 7-byte
  and a 65-byte password 400 `pass_rejected`; a provisioning device still answers `joining`;
  unsigned `GET /api/v1/wifi/try` 401.
- `invite_relay_test.go`: the hosted page's relay against an enforcing orbfake paired with the hub:
  the page's POST `/api/v1/pair/invite` answers `invite` (equal to what the fake minted) and never
  `wrapped`; wait and cancel relay; `/api/v1/reprov` through the relay is refused 403
  (`hub.refuse.settings-route-not-relayed`); a proof built from the relayed invite pairs a new
  caller at the fake.

## Acceptance criteria

1. `cd tools/orb-manager && go test ./internal/orbauth/ ./internal/orbfake/ 2>&1 | tail -3` → ok.
2. `cd tools/orb-manager && go test -run 'Settings|Invite|Security|ResetLan' . 2>&1 | tail -3` → ok.
3. `cd tools/orb-manager && go vet ./...` → clean.
4. `make check-sandbox` → green apart from its named skips.

## Out of scope

- The Firmware tab's panel and `orbcmd.go` (wm-6); the page (wm-5); firmware.
- Do not modify: `tools/orb-manager/web/` (but the one words entry above), `tools/orb-manager/installflow.go`,
  `tools/orb-manager/seed.go`, `main/`.

## Notes

- While you work, run only this step's own tests; run the verify command once at the end of the round, and again only after a fix.
- The relay must never log or keep the invite beyond answering the one request.
- If you need a tool or library the image lacks, stop and ask under QUESTIONS; never vendor or
  download it at runtime as a workaround.
