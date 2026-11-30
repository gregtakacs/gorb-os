# k2-7: Orb Manager pairs, signs every write, and shows the paired list

## Goal

Slice K2 (ruling 55). Orb Manager pairs with each orb (code on both screens and a knob press, or
over the cable when it holds the orb's port), keeps the secret per orb, and signs every request
it sends to an orb — its own operations and everything its page proxies — re-syncing the orb's
clock and boot as design §4 says. The orb view gets a **Pairing** tab: the orb's paired list with
last use and **Remove**, **Pair** / **Pair over the cable**, and **New API key** (shown once).
After the first firmware that enforces K2 (status says `auth`), an orb Orb Manager has not paired
with shows the switch-over prompt before its next write.

## Read first

- `docs/specs/k2-design.md` — all of it.
- `tools/orb-manager/internal/orbauth/orbauth.go` (k2-6) — `Sign`, `Clock`, `PairOverLAN`,
  `Unwrap`, `BearerHeader`, the code/sentence constants. Use it; add nothing crypto here.
- `tools/orb-manager/internal/orbfake/auth.go` (k2-6) — the enforcing fake the tests run against
  (`Enforce`, `Knob`, `PairOnGlass`, `Paired`, `Shown`, `KnobEvents`).
- `tools/orb-manager/internal/orbnet/client.go` — `newClient` (every hub client's transport is
  built here: wrap it once), `traceRT`, and `deviceapi.go`'s `postOnce`/resend (a body must be
  replayable).
- `tools/orb-manager/proxy.go` — `proxyOrb`, the streaming `/api/v1/sd/write` exception.
- `tools/orb-manager/security.go` ~355–500 — `deviceRoutes` (the proxy's allow-list). It stays as it is: `/api/v1/factory` remains for pre-K2 orbs (a K2 orb refuses it itself), and the new pair/keys/control routes are reached through Orb Manager's own routes below, never the proxy.
- `tools/orb-manager/fleet.go` ~540–610 — how a rename picks the cable (`serialName`, the row's
  live port) or the LAN; `tools/orb-manager/internal/esprom/serialcmd.go` — `SerialLine`,
  `RunCommand`, its ack/nak handling.
- `tools/orb-manager/state.go` ~100–140 — `statePath`, `saveState` (where and how state is written).
- `tools/orb-manager/main.go` ~640–680 (the clients) and ~1230–1400 (routes, `requireControl`).
- `tools/orb-manager/web/index.html` ~148–200 (the orb view, `#orb-tabs`, a `tabpane` card),
  `web/tabs.js` ~2975–3090 (the reset dialog's LAN arm), `web/app.js` (`hubFetch`, how a tab loads),
  `webui_test.go`, `jscheck_test.go` (the page's own checks).

## Files owned

- create: `tools/orb-manager/pairing.go`, `tools/orb-manager/pairing_test.go` — store, routes, signer, cable pairing
- create: `tools/orb-manager/internal/orbnet/sign.go`, `tools/orb-manager/internal/orbnet/sign_test.go` — the signing round tripper
- modify: `tools/orb-manager/internal/orbnet/client.go` — `newClient` wraps its transport with the signer
- modify: `tools/orb-manager/main.go` — the routes, the store's path, `orbnet.SetSigner`
- modify: `tools/orb-manager/proxy.go` — spool the streaming upload so it can be hashed
- modify: `tools/orb-manager/web/index.html`, `tools/orb-manager/web/tabs.js`, `tools/orb-manager/web/app.js`, `tools/orb-manager/web/app.css` — the Pairing tab, the prompt, the reset dialog
- modify: `tools/orb-manager/webui_test.go` — only if an id check needs the new ids listed (do not weaken)
- modify: `tools/orb-manager/proxy_test.go` — only to add the spooled-upload case if it fits there better than in pairing_test.go

## Contract

### The store

`<UserConfigDir>/orb-manager/pairings.json` (beside `state.json`; a `Server.pairPath` field the
tests point at a temp dir), `{"version":1,"orbs":{"<mac lower>":{"id","secret","name","paired_at"}}}`,
written atomically (temp file + rename) with mode 0600. The secret is never logged, never sent to
the page, never put in an error.

### Signing (`internal/orbnet/sign.go`)

```go
type Signer func(host string) (orbauth.Pairing, bool)   // host = the dialed IP (no port)
func SetSigner(f Signer)
```
- `newClient` wraps its transport: `&signRT{base: &traceRT{…}}`. For a request whose host has a
  pairing: body bytes from `GetBody` (or the body read once and replaced), `orbauth.Sign` with
  the per-host `Clock`, then send. The clock: synced from every `/api/v1/status` reply that passes
  through any client (`epoch`, `boot`) and from a 401 `stale_time`/`stale_boot` refusal, after
  which the request is re-signed (new nonce) and sent **once** more. A host with no pairing:
  untouched (old firmware, or not paired yet).
- A request whose body cannot be re-read and is larger than 8 MiB is spooled to a temp file while
  hashing (removed afterwards); `proxyOrb`'s streaming `/api/v1/sd/write` goes through that path.

### Routes (all behind `requireControl`, JSON in and out, errors `{"error":"<sentence>"}`)

- `GET /api/orb/paired?ip=IP` → `{"auth":bool,"paired":bool,"callers":[…the orb's list…],"you":"<id>"}`
  (`callers` only when paired; an orb without `auth` → `{"auth":false}`).
- `POST /api/orb/pair` `{"ip":"…","cable":bool}`:
  - LAN: `orbauth.PairOverLAN` (kind `manager`, name `Orb Manager on <hostname>`, at most 32
    bytes) in the background; the route answers as soon as the code is known:
    `{"state":"confirm","code":"123456"}`; `GET /api/orb/pair/status?ip=IP` → `{"state":"confirm"|"paired"|"ended","error"?}`.
    One pairing per orb at a time (a second POST while one runs → 409).
  - cable: when the fleet row for that orb carries a live port (the rename's test), send
    `PAIR <hex name>` with `esprom.RunCommand`, ack prefix `PAIR-ACK`, parse `<id> <secret>` from
    the ack line, store → `{"state":"paired"}`; `PAIR-NAK <word>` → 409 with the word's sentence;
    no port → 409 `{"error":"this orb is not on a cable Orb Manager holds"}`. The ack line is not
    echoed into the console view or any log.
- ~~`POST /api/orb/paired/remove`~~ and ~~`POST /api/orb/keys`~~: **removed in v1.9.15** (owner,
  2026-11-30; om-settings step 6). Both now answer 404. Pairing management — the paired-devices
  list, removing a caller, and API keys (an Orb Pro feature) — lives on the orb's own settings
  page, which Orb Manager embeds; removing Orb Manager's own id there still forgets the stored
  pairing (the settings relay, `settingsdoor.go`). What follows was the original contract:
  - `POST /api/orb/paired/remove` `{"ip","id"}` → the orb's answer; removing Orb Manager's own id
    also forgets the stored pairing.
  - `POST /api/orb/keys` `{"ip","name","type","scopes"}` → `{"id","type","scopes","bearer":"Bearer orbk_…"}`
    or `{"id","type","scopes","secret":"<hex>"}`, unwrapped with Orb Manager's secret and the nonce
    it signed with. Orb Manager does not keep key secrets.

### The page

- `#orb-tabs` gains `<button class="tab" data-tab="pair" role="tab">Pairing</button>`; an
  `article.card.tabpane` `data-tab="pair"` with: a state line (`Orb Manager is paired with this
  orb.` / `Orb Manager is not paired with this orb.` / `This orb's firmware does not ask for
  pairing.`), **Pair** and (when a cable is held) **Pair over the cable**, the code area
  (`Check the orb shows <b>123 456</b>, then press its knob.`), the list (name, kind word as
  the orb page uses them, `last used …`, `Orb Manager` marked `this hub`, a **Remove** button with
  `Remove <name>? It will have to pair again.`), and **New API key** (name, signed/bearer, scope
  checkboxes `read` `settings` `themes` `apps` `control`; bearer fixed to `control`), whose
  result shows once with `Copy it now: the orb never shows it again.` and a **Done** that clears it.
- **Switch-over:** when the orb view opens on an orb whose status has `auth` and Orb Manager is
  not paired, a bar `#mn-pairbar` at the top of the orb view: `This orb now asks Orb Manager to
  pair before it changes anything.` with a **Pair now** button opening the Pairing tab and
  starting a pairing. Any hub operation refused with the orb's `pair with this orb first` sentence
  shows the same bar.
- Reset dialog: its LAN arm is offered only for an orb without `auth`; for a K2 orb the dialog
  says `a factory reset is done on the orb itself or over the USB cable` and keeps the cable arm.

## Behaviour and edge cases

- Nothing changes for an orb without `auth`, or with the fake not enforcing: every existing test
  stays green unchanged.
- A pairing that ends 410 → state `ended` with the orb's sentence; the page shows it and offers Pair again.
- The signer never signs a request to a host other than the one the pairing belongs to (looked up
  by the fleet's MAC for that IP; an IP whose MAC is unknown gets no signature).

## Tests (`pairing_test.go`, `internal/orbnet/sign_test.go`) against `orbfake` with `Enforce(true)`

1. An unpaired hub's write → refused with `unpaired`; the paired-list route says `auth:true, paired:false`.
2. LAN pairing: start, the fake's `PairOnGlass` code equals the route's code, `Knob(true)` → status
   `paired`, the store file holds the orb (mode 0600) and no secret appears in any route answer.
3. A signed write through a hub client and through `proxyOrb` → 200; the fake saw `X-Orb-Sig`.
4. Replay: the signer's exact request re-sent → `replayed`.
5. Clock: the fake's clock moved 400 s → the first attempt is refused `stale_time`, the retry passes;
   the fake "rebooted" (new boot) → `stale_boot` then pass.
6. The streaming upload (> 8 MiB) is spooled, signed, accepted, and its temp file removed.
7. Remove: removing another caller → gone from the list; removing Orb Manager's own id → the store
   forgets it and the next write is `unpaired`.
8. Keys: a bearer key made through the route → with only its header, `control/show pomodoro`
   then `control/knob press` → 200 and the fake recorded `press pomodoro`; the same header on
   `POST /api/v1/config` → 403 `forbidden`.
9. Cable: a fake port answering `PAIR-ACK <id> <secret>` → stored; `PAIR-NAK full` → 409.
10. A knob burst through a bearer key: the 6th inside a second → 429.

## Acceptance criteria

1. `cd tools/orb-manager && go vet ./... && go test -run 'Pair|Sign|Paired|Key|Proxy|Security|WebUI|PageScript|JS' ./ ./internal/orbnet/` → ok.
2. `sh docs/specs/s3-gotest.sh` → green.
3. `python3 tools/host_orbsdk_pair_test.py` → rc 0.
4. `make check-hub` → green.
5. `make check-sandbox` → green.

## Out of scope

- No firmware change, no orbsdk change. No new dependency in `go.mod`.
- Do not touch `tools/orb-manager/internal/firmware/`, `tools/orb-manager/cmd/orbpack`,
  `tools/orb-manager/packaging`, `.github/workflows/release.yml`, `tools/orb-manager/firmware.go`.
