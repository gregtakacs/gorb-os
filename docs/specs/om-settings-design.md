# om-settings: Orb Manager hosts the orb's own settings page

Design for the slice that narrows Orb Manager (the hub) to uploads, updates and the theme editors,
and moves every other per-orb setting onto the orb's own settings page, **embedded** in Orb
Manager's window. Owner ask: greg, 2026-11-30 (binding). Steps: `om-settings-1` to `om-settings-5`,
chain `docs/specs/om-settings-chain.json`.

Base: local `main` at 22f853b5. Everything named below was read from that tree; anything assumed is
marked **unverified**.

## 0. The ask, and what it forces

| Owner line | What it means here |
|---|---|
| Orb Manager keeps theme, app and firmware uploads/updates and the theme editors | Firmware, Apps (install/update/remove), Themes faces stay. |
| Location, Wi-Fi (for a set-up orb) and Pairing tabs go | `data-tab="orb"`, `"wifi"`, `"pair"` and their panes leave `web/index.html`; their tab-only code leaves `web/tabs.js`/`web/app.js`. |
| Apps tab loses rotation/order | `#mn-apps-rot`, `renderRotation`, `sortable` and the grip/rotation checkbox in `appRow` go. The orb page already has both (`orb.settings.order`, `orb.settings.rotation-apps`). |
| Rename on the orb's page | The page's header `#nm` field (`POST /api/v1/name`). The hub keeps folding the device's answer (`proxyOrb`'s `answerFoldedName`) so its own header follows. |
| The page is EMBEDDED, a tab, not a link out | New face `data-tab="settings"`, "Orb settings": an iframe on an origin of its own (§2). |
| Orb Manager keeps its own pairing | The `#mn-pairbar` "Pair now" bar stays and carries the whole pairing flow (six digits, knob, cable) now that the Pairing card is gone (§6.3). |
| Paired list and pairing of other devices live on the orb's page | The page's `#pairedSec` (`/api/v1/paired`, `/api/v1/paired/remove`); a phone pairs itself by opening the page. |
| Cable setup keeps Wi-Fi and location | The join dialog (`app.js` `joinPair`, `#sp-*`) is not touched; `homeCityList`, `homeFind`, `buildPlaceMaps` and their helpers stay because the dialog calls them. |

## 1. What exists, and the two shapes this slice reuses

1. **`proxyOrb` (`tools/orb-manager/proxy.go`)**: `/orb/<ipv4>/api/v1/...` on the control origin. It
   owns the grant gate (`mayDialSaid`), the route allow list (`deviceRoutes`/`routeAllowed` in
   `security.go`), the lane (`demandLane`, `orbnet.WithPreempt`), the byte caps (`proxyRequestCap`
   8 MiB, `proxyResponseCap` 8 MiB, `fmUploadCap` 128 MiB streamed for `/api/v1/sd/write`), the JSON
   error envelope (`proxyError`), the name and status folds, and it dials through `s.device.HTTP()`,
   the orb-tuned client **that signs every request with this hub's pairing** (`orbnet.SetSigner`
   consulting `pairingFor`, `pairing.go`). The browser never sees a signature or the secret.
2. **`editorOrb` (`editororigin.go`)**: the pattern of a narrow door entered in front of the shared
   proxy "rather than copied into a second shape that could drift from it". The settings relay is a
   third door of that kind.
3. **`pageproxy.go` (gal7-5, ruling 27)**: how the hub hosts an orb-served document on the editor
   listener: rewrites the framing clause on bytes the hub serves, injects a fetch shim carrying a
   per-scope credential (`pageDocShim`), and never lets the orb's per-boot token reach the browser.
   What it does **not** fit: an app page is CSP-sandboxed and reaches `/api/v1/apps/<slug>/*` through
   a page session; the settings page is not sandboxed on the phone, uses `confirm()` and
   `localStorage`, and calls the OS doors (`/api/v1/*`) at absolute paths. So the settings page gets
   its own origin family, not a `/apps/` member.

The orb page (`main/net/settings.html`) today: `loadStatus` reads `/api/v1/status`; `auth: 1` means
"this firmware signs everything" (`ORB_NEEDS`); the phone's pairing lives in
`localStorage["orbpair:v1"]` (`pairStore`, `pairRecall`, keyed to the status MAC); `orbFetch` signs
every request with HMAC-SHA256 over `OA.canonical(...)` using `CUR.secret` and headers
`X-Orb-Caller/Boot/Time/Nonce/Body/Sig` (`orbSign`); the crypto is the page's own `orbauth.js` block
(no WebCrypto: plain http has no `crypto.subtle`). When `ORB_NEEDS` is false, `orbFetch` sends the
request unsigned (`orbRaw`) and `pairedRun` draws everything, Paired devices included.

## 2. The origin: one per orb, keyed by MAC

The settings page is served at

    http://<mac12>.orb-settings.localhost:<editorPort>/

on the **editor listener** (loopback, `s.editorPort`), where `<mac12>` is the orb's MAC as `macBare`
spells it (12 lowercase hex). Why this shape:

- **Not the control origin.** The page's bytes come from whatever answers at the orb's address. On the
  control origin they would ride the `orb_token` SameSite cookie and could flash or erase any board:
  the exact bug S2 (ruling 33) moved editors off the control port to fix.
- **Not an app label.** `editorHostLabelOf` accepts one DNS label of `[a-z0-9-]` and refuses a dot,
  so no app origin (`<label>.localhost`) can ever equal a two-label settings host. A single label such
  as `orb-settings-<mac>` was rejected: `handleEditorOrigin` admits any `orbnet.AppStemOK` stem (up to
  55 characters, hyphens allowed), so an app could be named into the same origin as the settings page.
- **Per MAC, not per IP.** The MAC is the board and the address is a lease (the rule `pairings.json`
  already keys by). An IP change mid-session (§8 H6) does not move the origin, its storage, or its
  credential; two orbs open at once are two origins (§8 H7).
- **Unverified:** that Chromium resolves a two-label `*.localhost` name to loopback (RFC 6761 says it
  must; Chromium's `net::IsLocalhost` treats any `.localhost` suffix as loopback). Step 2's live test
  (`settingslive_test.go`, skipped with no Chromium, the `pagelive_test.go` pattern) is the proof.

Dispatch: `editorHandler` checks `settingsHostOf(r.Host, s.editorPort)` **before** it sets the
editor CSP or calls `editorGuard`; a match goes to `s.settingsHandler()` and nothing of the editor
mux is reachable from that Host. A settings Host is never answered by an editor route, and an app
Host is never answered by a settings route.

## 3. The signing choice

**Pick: the hub relay signs (as Orb Manager's existing pairing) and the page runs in a "hosted" mode
in which it does not sign at all.**

How it works: the page's every `/api/v1/*` call is same-origin to the settings origin; the relay
re-issues it to the orb through `proxyOrb`, which dials with `s.device.HTTP()`, which signs with the
pairing `pairingFor` finds for that IP (kind `manager`). The page never holds a pairing secret, the
browser never sees `X-Orb-Sig`, and the hub's secret never leaves the Go process.

The page learns it is hosted from a hub-injected script (`window.orbHosted`, §4.3) and then:

- sets `ORB_NEEDS = false` even when status says `auth: 1`, so `orbFetch` sends plain requests to the
  relay and `pairedRun` draws the full page (the path pre-K2 firmware already takes);
- hides the pair card, the home-screen tip, the API keys fold and the app-page Open button;
- draws the hub's own row in Paired devices as Orb Manager.

Rejected alternatives:

| Option | Why not |
|---|---|
| The page signs with a hub-issued per-session credential | The orb only verifies HMACs from callers in its own list (`orb_auth.c`, `ORB_AUTH_MAX_CALLERS` 8, blob v2). A credential the orb accepts is either the hub's own secret (forbidden: it would reach the browser) or a new delegated caller kind, which is a change to the K2 core, its blob and `tools/host_auth_test.py`. Far larger and riskier than a page flag. |
| The page pairs as a "phone" inside the frame | Puts a second long-lived secret for the same person in `localStorage` of a hub-side origin, burns an orb caller slot per hub install, and asks the user to pair twice. |
| No page change: the relay rewrites `/api/v1/status` to `auth: 0` | Zero firmware, but the relay would be lying about a device fact the page uses for trust; the page then keeps a Remove-yourself path that lands on a pair card, a key mint that dereferences `CUR.secret` (null) in `keyShowOnce`, the home-screen tip, and an Open button whose door the relay must refuse. Kept as the fallback in Owner question 2, not the design. |

Old firmware (a page without the hosted marker, §4.2) is not embedded: the tab says to update the
firmware (§6.2). No orb page from before this slice is ever run in the frame.

## 4. The settings door (hub, Go)

New file `tools/orb-manager/settingsdoor.go` (steps 2 and 3), plus one control route.

### 4.1 Credential

- `settingsToken(mac)` = `mac + "." + hex(HMAC-SHA256(s.editorKey, "orb-settings\x00" + mac))[:32]`,
  under the editor key the process already mints (`newEditorKey`), with a salt of its own so an
  editor token can never verify as a settings token or the reverse (`editorMacSalt` is
  `"orb-editor\x00"`). Per launch (the key dies with the process), per MAC.
- Header `X-Orb-Settings` (API calls), query `st` (the document load only: an iframe `src` cannot carry
  a header). `requireControl` refuses a request carrying either, as it already refuses the editor
  token (`hub.refuse.settings-token-is-not-control`).
- `settingsScoped(tok, mac)`: constant-time compare against `settingsToken(mac)`; the MAC is the
  Host's, so a token for orb A presented on orb B's Host fails.

### 4.2 The document and the three static members

`GET /` on a settings Host, with `?st=` valid for the Host's MAC:

1. Resolve the orb (§4.5). Unpaired hub: serve the hub's own one-paragraph page
   (`hub.settings.pair-first`), status 409, no dial.
2. `GET http://<ip>:<port>/` through `s.device.HTTP()` (the orb's `h_index`), capped at
   `settingsDocCap` = 1 MiB inflated (the page is 138 688 bytes before words today), `Content-Type`
   must start `text/html`.
3. The page must carry the marker `<meta name="orb-hosted" content="1">` (added by step 1). Without
   it: the hub's page with `hub.settings.fw-too-old`, status 200 (the frame shows the sentence, the
   tab says the same).
4. Insert the shim (§4.3) with `insertEditorShim` (`editororigin.go`), first thing in `<head>`.
5. Serve with the settings headers (§4.4).

`GET /maps.js`, `GET /icon.png`, `GET /manifest.webmanifest` (all `ORB_AUTH_OPEN`): relayed from the
orb under `settingsStaticCap` = 4 MiB, admitted without the header credential only when
`Sec-Fetch-Site: same-origin` (a `<script src>` and `<link rel=icon>` cannot carry a header), the
`editorDocCredential` rule. Every other non-`/api/v1/` path: 404, no dial.

### 4.3 The shim

One inline `<script>`, the shape of `pageDocShim`:

- `window.orbHosted = Object.freeze({ v: 1, by: "orb-manager" })`;
- wraps `window.fetch` and `XMLHttpRequest` so a same-origin request carries `X-Orb-Settings: <tok>`
  (the settings page uses `fetch` only today; the XHR wrap is defence for a future edit);
- sets `document.documentElement` `data-theme` from `?look=light|dark` (anything else: not set), and
  stores it in this origin's `localStorage["orblook"]` inside `try`, so the page's early script and
  its look switch agree with Orb Manager's;
- after each relayed answer that carries `X-Orb-Settings-Pair: needed` (§5.3), posts
  `{ orbSettings: "pair-needed" }` to `parent` with target `"*"`; the message holds no secret and the
  receiver checks `event.source` and `event.origin` (§6.2).

The shim holds the settings token and nothing else. It never holds the orb's token (there is none
for this page), the pairing secret, the control token or the editor key.

### 4.4 Headers on every response from a settings Host

Set before any route runs, so refusals wear them too:

    Content-Security-Policy: default-src 'self'; script-src 'self' 'unsafe-inline' https://unpkg.com;
      style-src 'self' 'unsafe-inline' https://unpkg.com; img-src 'self' data: blob:
      https://tile.openstreetmap.org https://unpkg.com; font-src 'self' data:; connect-src 'self' https:;
      worker-src 'self' blob:; frame-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none';
      frame-ancestors 'self' http://127.0.0.1:<cp> http://localhost:<cp>
    Referrer-Policy: no-referrer
    X-Content-Type-Options: nosniff
    Cross-Origin-Resource-Policy: same-origin
    Cache-Control: no-store

The framing clause is `editorFrameAncestors(s.controlPort)`. The fetch clauses are what the page needs
on a phone: Leaflet from `https://unpkg.com/leaflet@1.9.4/dist/leaflet.{js,css}`, OSM raster tiles
for the location picker, OpenFreeMap vector tiles and a user-set TileJSON source for Make maps
(`/api/v1/maps/source`, any https host), hence `connect-src 'self' https:`. **Unverified:** that the
list is complete (Leaflet's CSS may pull marker images from unpkg; covered by `img-src`); step 2's
live run asserts zero CSP violations while the Locations fold opens a map. The credential in the page
is worth nothing off this machine: it only opens loopback requests that also pass §5.1.

### 4.5 Resolving the orb

`s.settingsOrb(mac) (ip string, ok bool, why *hubRefusal)`, called on **every** request:

1. `s.fleet.ByMAC(mac)` (live row) gives the IP; else the grant whose `bound` MAC is `mac` (a
   reverse lookup over `ipGrants`; **unverified** that one exists, step 3 adds it if not).
2. `s.mayDialSaid(ip)` (grants, `-only-orb`, fleet claims), unchanged.
3. `own, row, paired := s.pairEntry(ip)`: `paired` must be true **and** `own == mac`. A pairing for a
   different MAC at that IP is a refusal, never a signature for the wrong orb.

No live IP: 503 `hub.refuse.settings-orb-not-found`. Not paired: 401 `hub.refuse.settings-unpaired`
with `X-Orb-Settings-Pair: needed`. Neither dials.

### 4.6 The control route

`GET /api/orb/settings-frame?mac=<mac>` on the control mux, `requireControl` like
`/api/editor/origin`. Answer `{origin, token, paired}`; `paired` is `pairEntry`'s answer for the MAC's
current IP. `editor_gate_test.go`'s `gateControlRoutes` grows by exactly this route (its count is
meant to fail loudly when a route is added; the step updates it on purpose). app.js builds
`origin + "/?st=" + token + "&look=" + look + "#settings"` (the page opens its Settings panel on
exactly `#settings`, `settings.html` `showTab`).

## 5. The relay

`GET|POST /api/v1/<route>` on a settings Host. Every other method: 405 (`OPTIONS` included: no
preflight is ever answered, so a cross-origin caller that needs one never gets past it).

### 5.1 Guard, in order

1. Host is a settings Host (dispatch, §2).
2. `Sec-Fetch-Site` is absent or `same-origin`; anything else 403 `hub.refuse.settings-cross-origin`.
3. `Origin`, when present, equals the settings origin exactly; else 403 (same sentence).
4. `X-Orb-Settings` verifies for the Host's MAC; else 403 `hub.refuse.settings-token-missing`.
5. `r.URL.RawPath == ""` and `r.URL.Path` is **exactly** a key of `settingsRoutes` with this method
   (no trailing slash, no `//`, no percent-encoding, no `..`); else 403
   `hub.refuse.settings-route-not-relayed`, no dial.
6. §4.5 resolution.
7. Re-enter `proxyOrb` with a cloned request whose path is `/orb/<ip><route>`, the same query,
   `Content-Type` and body, and **no other header** from the browser (proxyOrb builds a fresh request
   and copies only `Content-Type`; the test asserts the orb sees no `X-Orb-Settings`, `Cookie`,
   `Origin` or `Referer`). `proxyOrb`'s own `routeAllowed` then runs a second time:
   `settingsRoutes` must be a subset of `deviceRoutes` (pinned by test).

### 5.2 The allow list

Class = `orb_auth_route_class` for that path and method in `main/net/orb_auth.c` `ROUTES[]`. The
hub is kind `manager`, so `orb_auth_may` grants it every class except `NEVER`: this list is the only
narrowing, which is why it is written out and pinned against the C table by
`TestSettingsRoutesMatchOrbAuth` (parses `ROUTES[]` out of the C source, the way `pageproxy_test.go`
reads `orb_page_rules.c`).

**Relayed** (the page's own doors, every one read from `settings.html`):

| Method | Route | orb_auth class | Page feature |
|---|---|---|---|
| GET | `/api/v1/status` | OPEN | header, clock, auth flag |
| GET | `/api/v1/sd/preview` | OPEN | theme thumbnails |
| GET | `/api/v1/home` | READ | location (also `?q=`, `?lat=&lon=` previews) |
| GET | `/api/v1/places` | READ | places |
| GET | `/api/v1/maps/source` | READ | map tiles source |
| GET | `/api/v1/sound` | READ | sound |
| GET | `/api/v1/units` | READ | units |
| GET | `/api/v1/display` | READ | display |
| GET | `/api/v1/apps` | READ | apps list |
| GET | `/api/v1/apps/cfg` | READ | app settings values |
| GET | `/api/v1/apps/settings` | READ | app settings schema |
| GET | `/api/v1/carousel` | READ | order, rotation, idle app |
| GET | `/api/v1/sd` | READ | storage, card themes |
| GET | `/api/v1/sd/ls` | READ | maps folder, card apps |
| POST | `/api/v1/name` | SETTINGS | rename (hub folds the echo) |
| POST | `/api/v1/home` | SETTINGS | set/clear location |
| POST | `/api/v1/places` | SETTINGS | set/clear a place |
| POST | `/api/v1/places/maps` | SETTINGS | maps written |
| POST | `/api/v1/maps/source` | SETTINGS | change tiles |
| POST | `/api/v1/sound` | SETTINGS | volume, quiet hours |
| POST | `/api/v1/sound/test` | SETTINGS | test ding |
| POST | `/api/v1/units` | SETTINGS | units |
| POST | `/api/v1/display` | SETTINGS | brightness, dim, timeout |
| POST | `/api/v1/carousel` | SETTINGS | order, rotation, idle |
| POST | `/api/v1/apps/cfg` | SETTINGS | app setting write |
| POST | `/api/v1/reboot` | SETTINGS | restart |
| POST | `/api/v1/studio/check` | SETTINGS | check for updates |
| POST | `/api/v1/sd/bundle` | THEMES | wear a card theme |
| POST | `/api/v1/sd/delete` | THEMES | delete a card theme |
| POST | `/api/v1/apps/install` | APPS | install a card app |
| POST | `/api/v1/apps/uninstall` | APPS | uninstall |
| POST | `/api/v1/apps/clear` | APPS | clear a fault |
| POST | `/api/v1/sd/mkdir` | FILES | maps folder |
| POST | `/api/v1/sd/rm` | FILES | old maps, card app file |
| POST | `/api/v1/sd/write` | FILES | map files (streamed, `fmUploadCap`) |
| POST | `/api/v1/images/delete` | FILES | uninstalled photo app's photos |
| POST | `/api/v1/reprov` | WIFI | Wi-Fi: set up again |
| POST | `/api/v1/factory` | RESET | factory reset (knob card, §8 H4) |
| POST | `/api/v1/factory/wait` | RESET | its answer |
| POST | `/api/v1/factory/cancel` | RESET | its cancel |
| GET | `/api/v1/paired` | PAIRADMIN | paired devices |
| POST | `/api/v1/paired/remove` | PAIRADMIN | remove a caller (self: §5.3) |

**Refused** (403 `hub.refuse.settings-route-not-relayed`, no dial), with the reason:

| Route(s) | Class | Why refused |
|---|---|---|
| `/api/v1/pair/begin`, `/reveal`, `/wait` | PAIRING | The hub pairs itself through its own bar; a frame that paired would mint a second caller under a hub origin. |
| POST `/api/v1/keys` | PAIRADMIN | The orb wraps the new key under the requester's secret and nonce (`keyShowOnce` unwraps with `CUR.secret`, `orbSign.lastNonce`); through the relay the requester is the hub, so the page could not unwrap and the hub would have to hand a secret out. Hosted mode hides the fold (Owner question 3). |
| POST `/api/v1/pages/open` | PAGEOPEN | Its answer is `/apps/<slug>/<token>/`, an orb page token; the hub's Themes face already hosts app pages (gal7-5). |
| `/apps/*`, `/api/v1/apps/<slug>/*` | PAGE | App page sessions; gal7-5's door, never this one. |
| POST `/api/v1/ota` | FIRMWARE | Firmware stays in Orb Manager's Firmware face. |
| `/api/v1/wifi/scan`, `/join`, `/ap`, `/api/v1/setup/sdwipe` | WIFI_SETUP | Setup boot only; the page does not call them. |
| POST `/api/v1/wifi/mode` | WIFI | Not called by the page. |
| `/api/v1/control/show`, `/knob` | CONTROL | Not called by the page. |
| `/api/v1/config` (GET, POST), `/api/v1/sd/theme`, `/sd/rescan`, `/sd/design`, `/sd/app`, `/api/v1/apps/editor`, `/apps/face`, `/api/v1/theme_cache` | READ/SETTINGS/THEMES/APPS | In `deviceRoutes` for other faces, not called by this page: least privilege. |
| `/api/v1/screen`, `/fb`, `/log`, `/api/v1/debug/*` | DEBUG | Never through a page. |
| captive probes, anything else | CAPTIVE/NEVER | Not a door of this page. |

A test asserts every `/api/v1/...` literal in `settings.html` (minus the refused rows) is in
`settingsRoutes`, so a new page door fails a hub test until this table is decided.

### 5.3 Folds the relay adds

- **Pair needed.** An answer the relay refused for no pairing, or an orb answer with status 401 and
  `code` `unpaired`, or the orb's "has a new owner since this was paired" sentence (the two sentences
  `pairRefused` in `tabs.js` already recognises), goes out with `X-Orb-Settings-Pair: needed`. The
  relay buffers a 401 body (cap 4 KiB, `ORB_AUTH_REFUSAL_MAX` is 192) to read the code and passes it
  on unchanged.
- **Removing Orb Manager itself.** For `POST /api/v1/paired/remove`, the relay reads the body (cap
  `ORB_AUTH_BODY_MAX` 512 B; larger: 413) and, when its `id` is the hub's own caller id for this MAC
  and the orb answered 200, drops the hub's row exactly as `h_orbPairedRemove` does (that block is
  factored into `s.forgetOwnPairing(mac, id)` and both call it) and adds
  `X-Orb-Settings-Pair: needed`. A save failure answers 500 `hub.refuse.pair-forget-not-written`.

### 5.4 Size, time, shape

All inherited from `proxyOrb`, unchanged: request body ≤ `proxyRequestCap` (else 413), `sd/write` by
declared length ≤ `fmUploadCap` (no length: 400), response copied under `proxyResponseCap` (over: the
copy stops and is logged, a truncated JSON that the page reports as `orb.settings.answer-unreadable`),
device timeouts are `orbnet`'s client values (`respTimeout`, `firstByte`, unchanged, values not
restated here), lane contention 503 `hub.refuse.proxy-orb-busy`, unreachable 502
`hub.refuse.proxy-orb-unreachable`. The relay retries nothing itself (a POST is not idempotent);
`orbnet`'s signer keeps its one stale_time/stale_boot re-sync. A non-JSON answer keeps its
`Content-Type` and is only ever read by `fetch` (a navigation to `/api/v1/...` has no header
credential and is refused), under `nosniff` and the §4.4 CSP.

## 6. Orb Manager's window

### 6.1 Faces

Before: Location (`orb`, default), Wi-Fi, Firmware, Apps, Themes, Pairing.
After: **Orb settings** (`settings`, default), Apps, Themes, Firmware.

- `settings` is offered only to a board with an address (`tabOffered`: `!!current.ip`), as Wi-Fi was;
  a cable-only board falls back to Firmware.
- Removed panes: `#mn-wificard`, both `data-tab="orb"` cards (Location; Places and Maps),
  `#mn-paircard`. Removed code: every function that, after the markup goes, has no caller left;
  the step proves each deletion with a grep. Kept on purpose (the join dialog calls them):
  `homeCityList`, `homeFind`, `buildPlaceMaps` and what it calls, `#maps-mask`/`#mm-retry` if
  `buildPlaceMaps` uses them, `loadNetworks` if the join dialog uses it (**unverified**: step 5
  decides by grep).
- Apps face: `#mn-apps-rot` and `renderRotation`, `sortable`, the grip and rotation checkbox in
  `appRow` (`opt.sort`) go. The list keeps the dial's order read-only (`loadCarousel` stays for that
  and for `updAllRotation`'s pause around installs in `app.js`). One hint line under the list:
  `hub.apps.order-is-on-the-orb`.

### 6.2 The Orb settings face

Markup: one card `data-tab="settings"` holding a state line, a veil, and

    <iframe id="mn-settings-frame" sandbox="allow-scripts allow-same-origin allow-forms allow-modals"
            referrerpolicy="no-referrer"></iframe>

No `allow-top-navigation`, `allow-popups` or `allow-downloads` (hosted mode needs none; the frame
cannot navigate Orb Manager away). `allow-same-origin` keeps the frame's own origin (it is already
cross-origin to the hub), which its `localStorage` and `confirm()` need.

Open (lazy, first time the face shows, like every face): `GET /api/orb/settings-frame?mac=`.
`paired: false`: no `src` is set, the state line says `hub.settings.pair-first`, the pair bar shows.
Otherwise `src` as in §4.6, the veil says `hub.settings.opening` until `load`. Switching orbs or
leaving the orb view sets `src = "about:blank"` (the page's lane and its theme previews stop).

`message` listener: acts only when `event.source === frame.contentWindow` and `event.origin ===` the
answered origin and `event.data.orbSettings === "pair-needed"`; then `pairBar(true)`, `src =
"about:blank"`, state line `hub.settings.pair-first`. After a successful pairing the face reopens.

### 6.3 The pair bar carries pairing

`#mn-pairbar-go` today does `showTab("pair"); pairStart()`, and the six digits, the state line and
the cable button live in the Pairing card. The card goes, so the bar gains `#mn-pairbar-code`
(the digits and `pairShowCode`'s sentence), `#mn-pairbar-state`, and `#mn-pairbar-cable` (shown when
`#pr-cable` was: a board on a lead). `pairStart`, `pairWatch`, `pairPollTick`, `pairLanded`,
`pairCablePress` keep their logic and change only their element ids. `pairReadList`,
`pairRenderList`, `pairForm`, `pairMint`, `pairTypeGate`, `pairKeysSeen` and the `#pr-*`/`#pk-*`
markup go (the list and keys are the orb page's). The hub's `/api/orb/paired`, `/api/orb/pair`,
`/api/orb/keys`, `/api/orb/paired/remove` routes stay (the bar and `pairAuthSeen` use the first two;
the others are not removed in this slice, Owner question 5; they were removed in v1.9.15, step 6).

## 7. The orb page's hosted mode (firmware: `main/net/settings.html`)

The smallest page change that makes the frame correct. All in `settings.html` and `words.en.json`;
no C file changes (the page is embedded as before; `h_index` unchanged).

1. `<meta name="orb-hosted" content="1">` in `<head>` (the hub's marker, §4.2).
2. `var HOSTED = !!(window.orbHosted && window.orbHosted.v === 1);` beside `STORE`.
3. `loadStatus`: `ORB_NEEDS = s.auth === 1 && !HOSTED;` and, when `HOSTED`, `CUR` stays null and
   `pairRecall` is not called (a hub-origin page never reads or writes `orbpair:v1`).
4. `authView`: `keysSec` hidden when `HOSTED`.
5. `homeTip`: returns at once when `HOSTED`.
6. `pairedDraw`: the row whose id is `d.you` is labelled `orb.settings.paired-you-manager` when
   `HOSTED`; its Remove asks `orb.settings.paired-remove-manager-ask` and, on success, says
   `orb.settings.removed-manager` and does **not** call `pairForget`/`authView("unpaired")` (the hub's
   bar takes over through §5.3).
7. `pageBox`: when `HOSTED`, no Open button; the help line is `orb.settings.page-in-manager`.
8. Nothing else: the phone's path (`HOSTED` false) is byte-for-byte the same behaviour, which
   `tools/host_page_auth_test.py` and `tools/host_settings_page_test.py` keep proving.

## 8. Hostile cases (acceptance)

Each has a test named in the step that owns it. "No dial" is asserted with the fake orb's request
count (`internal/orbfake` or an `httptest` orb, the `pageproxy_test.go` pattern).

| # | Case | Expected |
|---|---|---|
| H1 | A route outside the allow list: `POST /api/v1/ota`, `/api/v1/pair/begin`, `/api/v1/keys`, `/api/v1/pages/open`, `GET /api/v1/log`, `/api/v1/config`, `GET /apps/gallery/`, `POST /api/v1/apps/gallery/x`, and shape tricks `/api/v1/name/`, `//api/v1/name`, `/api/v1/%6eame`, `/api/v1/../v1/ota` | 403 `settings-route-not-relayed` (404 for non-`/api/v1/` paths), zero dials. |
| H2 | Secret bytes reaching the browser | A test serves the document, the three statics, one answer from every allowed route, every refusal and the unpaired page, and scans all bytes and headers for: the hub's pairing secret (hex and raw), the editor key, the control token, any editor token, and a 32-hex orb page token the fake orb would answer to `/pages/open`. None appears. The settings token appears only in the document's shim. The request the orb receives carries no `X-Orb-Settings`, `Cookie`, `Origin`, `Referer`. |
| H3 | Cross-origin drive (CSRF) | `Origin: http://evil.example` / `Sec-Fetch-Site: cross-site` POST `/api/v1/factory`, with and without a valid token: 403. From an app editor origin (`Sec-Fetch-Site: same-site`, `Origin: http://clock.localhost:<ep>`): 403. A no-cors `text/plain` POST without the header: 403. `OPTIONS`: 405, no `Access-Control-*` header ever. Host `evil.example:<ep>` (rebinding): 421 as today. Token for MAC A on MAC B's Host: 403. Settings token on an app Host and editor token on a settings Host: 403. Settings token or `st` on the control mux: `requireControl` 403 `settings-token-is-not-control`. A message the frame posts to the hub page acts only through the new listener (source, origin and one exact value checked); `app.js`'s `themeBridge` ignores it (it requires `ev.source` to be the editor frame). |
| H4 | Factory reset and unpair through the relay | **Allowed.** `/api/v1/factory*` relays; the orb puts its card on the glass and only its physical knob confirms (k2b-design §6), which is a stronger confirmation than any hub dialog, and the hub could already reach the same door through its Firmware face's reset. No hub-side confirm is added. After the knob, the next call answers `unpaired` and the bar shows. `paired/remove` of another caller relays; of the hub's own id relays, drops the hub's row (§5.3) and the bar shows. |
| H5 | Huge, slow, not JSON | Response over 8 MiB: truncated copy, logged, page says `answer-unreadable`. Request over 8 MiB: 413. `sd/write` over 128 MiB: 413; no length: 400. Document over 1 MiB: the hub's error page, 502. No first byte within `orbnet`'s `firstByte`: 502 `proxy-orb-unreachable`. Lane held: 503 `proxy-orb-busy`. `text/html` answer to an API route: passed with its type under `nosniff`; a frame navigation to that URL: 403 (no header). |
| H6 | The orb changes IP mid-session | The next call resolves MAC to the new IP and dials it; the frame does not reload. No live IP: 503 `settings-orb-not-found`. The old IP now announced by another MAC: refusal from `mayDialSaid` or the `own == mac` check; never a request signed for the other orb. |
| H7 | Two orbs open at once (two Orb Manager windows) | Two origins, two tokens. A fetch from A's origin to B's relay is cross-origin: refused by §5.1 steps 2 to 4. Neither frame can read the other's DOM or storage. |
| H8 | Unpaired hub | `settings-frame` answers `paired: false`; no `src`; bar shows. A direct `GET /?st=` answers the 409 pair-first page with zero dials. Every relay call answers 401 `settings-unpaired` with `X-Orb-Settings-Pair: needed`, zero dials. |
| H9 | Old firmware (no marker) | The hub's `fw-too-old` page in the frame; the page's own script never runs on the hub origin. |
| H10 | The page tries to leave | `top.location = ...`, `window.open`, a form post off-origin: blocked by the iframe sandbox and `form-action 'none'` (live test). |

## 9. Words

No em dash in any new word. Placeholders use the files' existing `{name}` form.

`tools/orb-manager/web/words.en.js` (new):

| Key | Text |
|---|---|
| `hub.page.orb-settings` | Orb settings |
| `hub.page.orb-settings-title` | This orb's settings, served by the orb |
| `hub.settings.opening` | Opening this orb's settings… |
| `hub.settings.pair-first` | Pair Orb Manager with this orb to see its settings here. |
| `hub.settings.fw-too-old` | This orb's firmware cannot show its settings inside Orb Manager. Update it in the Firmware tab. |
| `hub.settings.unreachable` | Orb Manager cannot open this orb's settings: {why} |
| `hub.apps.order-is-on-the-orb` | The order of the apps and the rotation are set in Orb settings. |
| `hub.refuse.settings-token-missing` | the orb settings relay needs this page's own credential in {header} |
| `hub.refuse.settings-cross-origin` | refused: only this orb's own settings page may use its relay |
| `hub.refuse.settings-route-not-relayed` | {method} {route} is not something the orb settings page may ask for through Orb Manager |
| `hub.refuse.settings-unpaired` | Orb Manager is not paired with this orb yet. Use Pair now in Orb Manager. |
| `hub.refuse.settings-orb-not-found` | Orb Manager cannot find this orb on the network right now |
| `hub.refuse.settings-token-is-not-control` | an orb settings credential is not a control credential |
| `hub.refuse.settings-mac` | expected a MAC address: 12 hex digits |
| `hub.refuse.settings-doc-too-big` | the orb's settings page is larger than Orb Manager will serve |

Removed with their markup and code (step 4, step 5): the `hub.page.*`, `hub.pair.*`, `hub.apps.*`
keys only the removed faces used, each proven unused by grep; a key still used anywhere stays.

`main/net/words.en.json` (new):

| Key | Text |
|---|---|
| `orb.settings.paired-you-manager` | ` · Orb Manager, showing this page` |
| `orb.settings.paired-remove-manager-ask` | Unpair Orb Manager from this orb? It will ask to pair again before it can change anything. |
| `orb.settings.removed-manager` | Orb Manager is no longer paired with this orb. |
| `orb.settings.page-in-manager` | Open {app}'s page from the Themes tab in Orb Manager. |

`tools/host_orb_page_words_test.py` already checks every `orb.*` key the page names exists.

## 10. Tests

| Where | Style | Covers |
|---|---|---|
| `tools/orb-manager/settingsdoor_test.go` (new, steps 2 and 3) | `pageproxy_test.go`: `httptest` orb, `Server` built in the test, table rows | §4 and §5, H1 to H9 by name (`TestSettingsH1RouteNotRelayed` ...), `TestSettingsRoutesMatchOrbAuth` (parses `main/net/orb_auth.c`), `TestSettingsRoutesSubsetOfDeviceRoutes`, `TestSettingsRoutesCoverThePage` (parses `main/net/settings.html`), the CSP string pinned. |
| `tools/orb-manager/settingslive_test.go` (new, step 2) | `pagelive_test.go`: real Chromium, skipped when none | the two-label host resolves; the frame renders inside the control page; zero CSP violations with Locations open; H10. |
| `tools/orb-manager/editor_gate_test.go` | existing table | the one new control route; `requireControl` refuses the settings token. |
| `tools/orb-manager/jscheck_test.go`, `ui_test.go` | existing | app.js/tabs.js still balance and declare; removed ids are not referenced; the frame listener checks `event.source` and `event.origin` (a source-text assertion in the `TestClientReadsTheOrbVerdictAndNothingElse` style). |
| `tools/host_settings_page_test.py` | existing checks + new block `hosted` | the marker is present; `HOSTED` gates exactly the seven points of §7; with `HOSTED` false the signing path is untouched. |
| `tools/host_page_auth_test.py` | node, existing | unchanged and still green (proves the phone path). |
| `tools/host_orb_page_words_test.py` | existing | the four new `orb.*` words. |

Firmware C tests are not needed: no C file changes.

## 11. Risks

1. **The relay is a signed manager on the LAN behind a page whose bytes come from the network.** A
   device impersonating the orb at its IP could serve a page that uses the relay. It can only reach
   the allow list, only for the MAC whose origin it was served on, and `pairEntry`'s MAC binding means
   the hub signs only for the board it paired with. This is the riskiest part, and the reason steps 2
   and 3 are `hard`.
2. **Two-label `*.localhost` resolution** in the browser Orb Manager runs in (§2, unverified, proven by
   step 2's live test; if it fails, stop and ask, do not fall back to a single label).
3. **CSP completeness** for Leaflet and Make maps (§4.4, unverified until the live run).
4. **Deleting shared code** in the UI removal (step 5): the join dialog's location and Wi-Fi steps
   share helpers with the removed faces; every deletion needs a grep proof in the step's report.

## 12. Steps

| Step | What | Hard | Worker |
|---|---|---|---|
| `om-settings-1-hosted-page` | §7 page hosted mode + marker + words + host tests | yes (the page's signing gate) | opus |
| `om-settings-2-settings-origin` | §2, §4: host dispatch, credential, control route, document door, shim, CSP, statics, live test | yes | opus |
| `om-settings-3-relay` | §5: relay, allow list pinned to `orb_auth.c`, folds, H1 to H8 | yes | opus |
| `om-settings-4-settings-face` | §6.2, §6.3: the face, the frame, the message listener, the pair bar, Pairing face out | yes (pairing UI, message boundary) | opus |
| `om-settings-5-remove-faces` | §6.1: Location and Wi-Fi faces out, Apps rotation/order out | no | auto |

## Owner questions

1. **Default face when an orb opens.** Pick: **Orb settings** first and default; then Apps, Themes,
   Firmware. (Alternative: Firmware default, so opening an orb does not start the orb page's loads.)
2. **Orbs whose firmware predates the hosted marker.** Pick: **no embedding**, the face says to update
   the firmware (Firmware face stays). Alternative: the zero-firmware status rewrite of §3 as a
   fallback, with its listed rough edges.
3. **API keys.** Pick: **not in Orb Manager**; the orb page hides the API keys fold when hosted, and
   keys are minted from a phone's page (keys are off by default since v1.9.8). Alternative: the relay
   unwraps the key server-side as `h_orbKeys` does and hands the page the secret once.
4. **Removing Orb Manager from the orb's Paired devices inside Orb Manager.** Pick: **allowed**, the
   hub drops its own row and shows Pair now. Alternative: refused, unpair from a phone or the dial.
5. **The now-unused control routes** (`/api/orb/keys`, `/api/orb/paired/remove`, the hub's location
   and Wi-Fi helpers). Pick: **left in place this slice**, removed in a follow-up once nothing
   calls them (agents and tests may), so this slice deletes UI only. **Owner, 2026-11-30: removed in
   v1.9.15** (step 6): `POST /api/orb/keys` and `POST /api/orb/paired/remove` now answer 404;
   pairing management lives on the orb's settings page.
6. **Apps face order.** Pick: the list stays in the dial's order, read-only, with one hint line
   pointing at Orb settings. Alternative: alphabetical.
7. **Factory reset in the frame.** Pick: **allowed** behind the orb's knob card (H4). Alternative:
   refused in the relay, leaving reset to the Firmware face's existing dialog.
