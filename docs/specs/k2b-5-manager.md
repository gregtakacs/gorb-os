# k2b-5: Orb Manager — the LAN factory reset asks the orb, the knob answers

## Goal

Slice K2b (orb-os-net ruling 55, amended). Orb Manager's Reset dialog refuses a LAN reset for a K2
orb today (`a factory reset is done on the orb itself or over the USB cable`). With k2b-1/k2b-2 a
paired manager may ask: the orb puts a reset card on its glass and only the physical knob confirms.
This step makes the dialog's LAN arm use that flow through the hub's signing proxy, lets the proxy
forward the two new routes, and proves it in Go against the enforcing orbfake.

## Read first

- `docs/specs/k2b-design.md` §3.1 (routes and answers), §6 (the sentences), §7 (this step's
  contract), §10.
- `tools/orb-manager/web/tabs.js` ~2986–3100 — the reset dialog: `tabFwAtLeast`, `rtAllowed`,
  `rtLanSettings`, `rtGate`, `$("#mn-resetbtn").onclick` (the `authOn` branch with the refusal
  sentence), `$("#rt-go").onclick` (the LAN arm `?confirm=ALL`), and `hubFetch`.
- `tools/orb-manager/web/index.html` ~695–720 — `#rt-mask`, `#rt-sub`, `#rt-choices`, `#rt-wordrow`,
  `#rt-state`, `#rt-go`, `#rt-cancel`.
- `tools/orb-manager/web/app.js` ~1424 (`#rt-cancel`'s dismissal), ~905 and ~6960 (`current.auth`).
- `tools/orb-manager/security.go` ~470–500 — the proxy's route allow-list and the `/api/v1/factory`
  comment.
- `tools/orb-manager/proxy.go` (`proxyOrb`) and `tools/orb-manager/pairing.go` ~540–620
  (`orbnet.SignRequest`: the proxy signs every dial with the hub's manager pairing).
- `tools/orb-manager/webui_test.go` ~170–260 (the `#rt-go` pins) and ~410–416 (the pinned sentence
  this step replaces); `tools/orb-manager/fm_proxy_test.go` ~215–235 (the non-enforcing factory
  door through the proxy); `tools/orb-manager/pairing_test.go` — how a test stands up an enforcing
  orbfake, pairs the hub with it and dials through the proxy.
- `tools/orb-manager/internal/orbfake/auth.go` — k2b-2's `Knob`, `ResetOnGlass`, the knob clock.

## Files owned

- modify: `tools/orb-manager/web/tabs.js`, `tools/orb-manager/web/index.html`, `tools/orb-manager/web/app.js` — the dialog's LAN arm (app.js only if the Cancel hook must live there)
- modify: `tools/orb-manager/security.go` — the allow-list rows and the comment
- modify: `tools/orb-manager/webui_test.go`, `tools/orb-manager/fm_proxy_test.go` — pins follow the new flow
- create: `tools/orb-manager/reset_lan_test.go` — the flow end to end through the proxy and an enforcing orbfake

## Contract

- `security.go`: POST `/api/v1/factory/wait` and POST `/api/v1/factory/cancel` join the allow-list
  beside `/api/v1/factory`; the comment says a K2 orb answers `/factory` with a card on its glass
  and only its knob confirms (no typed word for those), an older orb takes `?confirm=ALL`.
- The dialog, for `current.auth === true` and an orb with an IP (no cable port):
  - `#rt-sub`: `over the LAN at <ip> — settings only; the orb asks for a press of its knob` (the
    em dash as the existing strings write it, `—`); `#rt-choices` shown; the firmware box
    disabled (cable only, as today); `#rt-wordrow` hidden (no typed `ALL`); `#rt-go` enabled.
  - `#rt-go` → `hubFetch("/orb/" + encodeURIComponent(ip) + "/api/v1/factory", {method:"POST", headers:{"Content-Type":"application/json"}, body:'{"confirm":"ALL"}'})`.
    200 → `#rt-state` `Press the knob on the orb to erase it. Turn the knob to cancel.`, `#rt-go`
    disabled, then poll `/orb/<ip>/api/v1/factory/wait` with `{"reset":id}` about once a second.
    - `resetting` → `The orb is erasing itself and restarting as its own setup hotspot.`, polling
      stops, `pullFound()` as the old arm did.
    - 410 → `Cancelled on the orb, or no answer in two minutes. Nothing was erased.`, `#rt-go`
      enabled again.
    - a refusal on the request (e.g. 409 `card_busy`) → its `error` sentence in `#rt-state`.
    - a network failure while waiting → `The orb stopped answering. If you pressed its knob, it is erasing itself.`
  - `#rt-cancel` while a card waits: POST `/orb/<ip>/api/v1/factory/cancel` `{"reset":id}`
    (best effort), polling stops, then the dialog closes as today. Closing the dialog any other way
    stops the polling too. One flow at a time (a generation counter).
- `current.auth !== true` (older firmware): exactly today's LAN arm (`?confirm=ALL`, typed `ALL`).
- The cable arm (serial `RESET ALL`) and the firmware erase: unchanged.
- No string `not_over_lan` and no sentence `a factory reset is done on the orb itself or over the
  USB cable` remain in `tools/orb-manager/`.

## Behaviour and edge cases (tests)

`reset_lan_test.go` (a real hub `Server` and an enforcing orbfake, the hub paired as a manager the
way `pairing_test.go` pairs it, requests through `proxyOrb`, the fake's knob clock controlled):
1. POST `/orb/<ip>/api/v1/factory` `{"confirm":"ALL"}` → 200 `{"state":"confirm","reset":…}`; the
   fake's `ResetOnGlass()` shows the hub's pairing name and kind `manager`.
2. POST `/orb/<ip>/api/v1/factory/wait` → 200 `confirm`; a second `/factory` → 409 `card_busy`
   forwarded with its sentence.
3. `Knob(true)` past the arm delay → wait answers `resetting`; after the fake applies the reset,
   the hub's next proxied signed request is 401 `unpaired` (forwarded).
4. A fresh card, POST `/factory/cancel` → 200 `cancelled`; wait → 410 `no_reset`.
5. The proxy forwards `/factory/wait` and `/factory/cancel` (POST) and refuses GET on them as it
   refuses any method the allow-list doesn't name.

`webui_test.go`: replace the pinned refusal sentence with pins on the new flow: tabs.js contains
`/api/v1/factory/wait`, `/api/v1/factory/cancel`, the §7 sentences, and the `current.auth` branch
does not show `#rt-wordrow`; keep the `#rt-go` single-handler pins. `fm_proxy_test.go`: the
non-enforcing `?confirm=ALL` test stays as it is (older firmware).

## Acceptance criteria

1. `export PATH=/usr/local/go/bin:$PATH GOFLAGS=-buildvcs=false; cd tools/orb-manager && go vet ./... && go test -run 'Reset|WebUI|PageScript|JS|Proxy|Security|Pair' ./` → ok.
2. `sh docs/specs/s3-gotest.sh` → green.
3. `make check-hub` → green (vet, every release platform, the vendored runtime).
4. `! grep -rn "not_over_lan\|done on the orb itself or over the USB cable" tools/orb-manager/`.
5. `make check-sandbox` → green apart from its named skips.

## Out of scope

- `main/**`, `apps/**`, `tools/bench/**`, `internal/orbauth`, `internal/orbfake` (k2b-2's; if a
  real defect in them blocks this step, report it `blocked` with the failing test).
- The cable reset, the lonely/firmware erase, the Pairing tab, the switch-over bar.

## Notes

- `hubFetch` already carries the hub's own token; the proxy signs for the orb. Don't sign in JS.
- The dialog is a modal people use rarely and under stress: the sentences above are the whole UI;
  keep the buttons and layout as they are.
