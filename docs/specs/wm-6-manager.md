# wm-6: Orb Manager's Wi-Fi panel on the Firmware tab (W2)

## Goal

Slice WM (`docs/specs/wm-design.md`) §6, the last step. Orb Manager's Firmware tab gains a Wi-Fi
panel that moves the open orb to another network: over the network first (the orb's own scan and
safe try, through the hub's signing proxy), over USB when the orb is on a cable (the firmware's
serial `PROV` and `TRY`, through the hub's existing serial command door), the hotspot as the last
resort; and after a move it finds the orb again by its MAC and opens it at its new address. The
hosted settings page already has no Wi-Fi fold (wm-5), so this panel is the only Wi-Fi door in
Orb Manager.

## Read first

- `docs/specs/wm-design.md` §1.1 (the doors, the `TRY-STATE` line), §6, §7 (every `hub.wifi.*`
  word).
- `tools/orb-manager/web/index.html` ~148–175 — `#mn-fwcard` (the panel goes after `#mn-fwrow`,
  before `#mn-fwdetails`); ~618–622 the script tags.
- `tools/orb-manager/web/app.js`:
  - ~150–200 `readDeviceJSON`, `hubFetch`; `streamPost` (search it); `W`, `$`, `said`;
  - ~945–1010 `current`, `openOrbByIP`, `loadOrb`; ~620–640 `gateFwButtons`;
  - ~1955–1995 `serialRescan` (the `/api/orb/cmd` scan stream and its `ev.result.networks`).
- `tools/orb-manager/web/tabs.js` — the LAN reset panel (`rtWatch`, `rtGone`, the generation
  counter `rtGen`): the style of a panel that watches an orb leave.
- `tools/orb-manager/orbcmd.go` — `orbCmdRequest`, `serialCmd`, `handleOrbCmd` (the `result` frame
  ~214); `internal/esprom/serialcmd.go` `RunCommand` (ack matching).
- `tools/orb-manager/seedverify.go` ~178–230 `h_orbWhere`, `liveIPforMAC`.
- `tools/orb-manager/resetdone_ui_test.go`, `reset_lan_test.go`, `jscheck_test.go`,
  `words_test.go`, `words_literals_test.go` — how the hub's client is tested and what every new
  script and word must satisfy.

## Files owned

- create: `tools/orb-manager/web/wifi.js` — the panel
- modify: `tools/orb-manager/web/index.html` — the panel's markup and its script tag
- modify: `tools/orb-manager/web/words.en.js` — every `hub.wifi.*` entry of `wm-design.md` §7
- modify: `tools/orb-manager/orbcmd.go` — the `try` and `trystate` commands
- create: `tools/orb-manager/wifi_ui_test.go` — the panel's tests
- create: `tools/orb-manager/orbcmd_wifi_test.go` — the two commands' tests
- modify: `tools/orb-manager/jscheck_test.go`, `tools/orb-manager/webui_test.go` — only to register `wifi.js` where the client's file list is pinned

- modify: `tools/orb-manager/settingsdoor.go`, `tools/orb-manager/settingsdoor_test.go`, `tools/orb-manager/invite_relay_test.go`, `tools/orb-manager/web/runtime/_selftest/orb-page-text-before.json` — the lead's fixes (91186c0e): the hosted relay carries no Wi-Fi route; the page-text snapshot names the new Wi-Fi help

## Contract

### `orbcmd.go`

- `try`: needs `ssid` (else today's `hub.http.cmd-prov-needs-ssid`), line `esprom.ProvLine(ssid,
  pass)`, acks `PROV-ACK,PROV-NAK`. The result frame gains `"nak": "<the word after PROV-NAK>"`
  when the ack was a NAK.
- `trystate`: line `esprom.SerialLine("TRY", "")`, ack `TRY-STATE`. `handleOrbCmd` captures the
  console line holding `TRY-STATE ` and the result frame gains `"try": <the JSON after it,
  decoded>` (an object), or `"try": null` when it does not decode.
- `prov`, `scan`, `name`, `mode`, `reset`, `ping` and `/api/provision` unchanged.

### The panel (markup in `#mn-fwcard`, code in `web/wifi.js`)

```html
<section id="mn-wifi" class="fw-wifi" hidden>
  <h4 data-w="hub.wifi.title"></h4>
  <p class="hint" data-w="hub.wifi.intro"></p>
  <div class="row">
    <button id="wf-lan" class="ghost" type="button" data-w="hub.wifi.change"></button>
    <button id="wf-usb" class="ghost" type="button" data-w="hub.wifi.change-usb" hidden></button>
    <button id="wf-hot" class="ghost" type="button" data-w="hub.wifi.hotspot"></button>
  </div>
  <p class="hint" id="wf-plug" data-w="hub.wifi.plug-in" hidden></p>
  <div id="wf-box" hidden>
    <label data-w="hub.wifi.network"><span data-w-slot="field"><select id="wf-ssid"></select>
      <button id="wf-rescan" class="ghost" type="button" data-w="hub.wifi.rescan"></button></span></label>
    <label data-w="hub.wifi.password"><span data-w-slot="field"><input id="wf-pass" type="password" autocomplete="off"></span></label>
    <div class="row"><button id="wf-try" class="primary" type="button" data-w="hub.wifi.try"></button>
      <button id="wf-cancel" class="ghost" type="button" data-w="hub.wifi.cancel"></button></div>
  </div>
  <p class="hint" id="wf-msg" aria-live="polite"></p>
</section>
```

- `wifiPaint()` (called by `wifi.js` itself when the Firmware tab or a new orb is shown; hook it
  with the least change: one call from `openOrbByIP` in `app.js` is **not** allowed — this file is
  another branch's; use the tab's existing show event or a `MutationObserver` on `#mn-orbname`, and
  say which in the report): `#mn-wifi` shown when an orb is open; `#wf-lan` and `#wf-hot` when
  `current.ip`; `#wf-usb` when `current.port`; `#wf-plug` when neither.
- Network route (`#wf-lan`): scan `GET /orb/<ip>/api/v1/wifi/scan` (polled every 1.5 s, at most
  20 s, `?fresh=1` on Rescan) → the select (SSIDs as option text); Try: the password rule
  (`hub.wifi.pass-rule`, no request), `confirm(W("hub.wifi.move-ask", {ssid}))`, POST
  `/orb/<ip>/api/v1/wifi/join` `{ssid, pass}`; 409 `wifi_trying` → `hub.wifi.busy`; other refusals
  → `hub.wifi.failed` with the orb's sentence; 200 → `hub.wifi.trying` and poll
  `/orb/<ip>/api/v1/wifi/try` every 2 s for at most 90 s (errors = no answer yet): `back` →
  `hub.wifi.back`; `joined` → `hub.wifi.joined` then the MAC search; end with `returning` →
  `hub.wifi.returning`; end with no answer → the MAC search.
- USB route (`#wf-usb`): the same chooser filled from `streamPost("/api/orb/cmd", {port, command:
  "scan"})`'s `result.networks`; Try → `{port, mac, command: "try", ssid, pass}` (a `nak` of
  `trying` → `hub.wifi.busy`, another `nak` → `hub.wifi.failed`), then `{port, command:
  "trystate"}` every 3 s for at most 90 s reading `result.try`, with the network route's outcomes.
- The MAC search: `hub.wifi.looking`; `GET /api/orb/where?mac=<current.mac>` every 3 s for at most
  90 s; an answer with an `ip` (any, the old included, once the try said `joined` or went silent)
  → `openOrbByIP(ip, current.mac, current.row)` and `hub.wifi.found`; none → `hub.wifi.not-found`
  with the new SSID.
- Hotspot (`#wf-hot`): `confirm(W("hub.wifi.hotspot-ask"))` → POST `/orb/<ip>/api/v1/reprov`, the
  answer's sentence or the existing reprov words.
- One flow at a time (`wfGen`); opening another orb ends the flow; the password field is cleared
  when a flow ends; nothing is logged with the password.
- Pure helpers, so they are testable without a DOM: `wifiPassOk(p)`, `wifiOutcome(stateObj)` (→ a
  word key and its vars) and `wifiTryLine(line)` are top-level functions in `wifi.js`.

## Behaviour and edge cases

`orbcmd_wifi_test.go`: `serialCmd` for `try` (line, acks; no SSID refused) and `trystate`; the
result frame's `try` object from a fake console that prints
`I (1) orb_net: TRY-STATE {"state":"back","ssid":"A","from":"B","ip":"10.0.0.3","why":"wrong-key"}`,
and `try: null` for a garbled line; `nak` set for `PROV-NAK trying`.

`wifi_ui_test.go` (the repo's static style, plus node where `jscheck_test.go` already runs it):
- the markup ids exist once; `wifi.js` loads after `app.js`; every `hub.wifi.*` key the panel uses
  is in `words.en.js` and every new entry is used; no new entry has an em or en dash;
- `wifiPassOk`: 7 and 65 characters false, 8, 63 and 64 hex true, 64 non-hex false, "" true (open);
- `wifiOutcome`: each of `back`, `joined`, `returning`, `idle`, null maps to its word;
- the network route's requests are exactly the three `/orb/<ip>/api/v1/wifi/*` paths and
  `/api/orb/where`; the USB route's are `/api/orb/cmd` with `scan`, `try`, `trystate`;
- the MAC search calls `openOrbByIP` with the found ip and `current.mac`;
- the panel never calls `/api/provision` and never edits `app.js` state other than through
  `openOrbByIP`.

## Acceptance criteria

1. `cd tools/orb-manager && go test -run 'Wifi|WiFi|OrbCmd|JS|Words|UI' . 2>&1 | tail -3` → ok.
2. `cd tools/orb-manager && go vet ./...` → clean.
3. `make check-sandbox` → green apart from its named skips.

## Out of scope

- Do not modify: `tools/orb-manager/web/app.js`, `tools/orb-manager/web/tabs.js`,
  `tools/orb-manager/installflow.go`, `tools/orb-manager/seed.go`, `internal/esprom/`, `main/`.
- No change to the setup wizard, the flash modal or the reset dialog.

## Notes

- While you work, run only this step's own tests; run the verify command once at the end of the round, and again only after a fix.
- `current`, `hubFetch`, `streamPost`, `readDeviceJSON`, `W`, `$`, `said` and `openOrbByIP` are
  globals of `app.js` (classic scripts share one global scope); `wifi.js` uses them and declares
  nothing that collides (prefix its own names `wf`/`wifi`).
- If you need a tool or library the image lacks, stop and ask under QUESTIONS; never vendor or
  download it at runtime as a workaround.
