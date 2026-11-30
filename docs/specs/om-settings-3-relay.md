# om-settings-3: the settings relay

Step 3 of om-settings. Design: `docs/specs/om-settings-design.md` §5 in full, §4.5, §8 rows H1 to
H8 (relay halves), §10's Go rows. **Hard**: this is the door through which a page whose bytes come
from the LAN drives a signed manager. Base: step 2 (`serveSettings`, `settingsOrb`, the credential,
the shim that already reads `X-Orb-Settings-Pair`).

Hub only. **No C file, no `settings.html`, no web/*.js except `words.en.js`.**

## 1. Files owned

```
tools/orb-manager/settingsdoor.go          the /api/v1 row of serveSettings: guard, allow list, re-entry, folds
tools/orb-manager/settingsdoor_test.go     the relay tests
tools/orb-manager/pairing.go               h_orbPairedRemove's own-row block factored into s.forgetOwnPairing
tools/orb-manager/security.go              the reverse grant lookup, only if step 2 did not add it
tools/orb-manager/web/words.en.js          hub.refuse.settings-cross-origin, -route-not-relayed, -unpaired (if step 2 did not add them)
```

`proxy.go` is **not** edited: the relay enters `proxyOrb` as it is (the `editorOrb` rule). If a
change to `proxyOrb` looks necessary, stop and report instead.

## 2. The allow list

```go
// settingsRoutes: om-settings-design §5.2's relayed table, path -> methods. Every row is in
// deviceRoutes (security.go) and in main/net/orb_auth.c's ROUTES[] with the class the design
// names; TestSettingsRoutesMatchOrbAuth pins both.
var settingsRoutes = map[string][]string{ ... }
```

Exactly the 42 (path, method) rows of design §5.2's "Relayed" table, no more. Also a
`settingsRouteClass` map (path+method -> the class name string, e.g. `"ORB_AUTH_SETTINGS"`) used only
by the test.

## 3. The `/api/v1/` row of `serveSettings`

In order, each failure answered with `reject` (JSON envelope) and **no dial**:

1. Method GET or POST, else 405 `Allow: GET, POST` (HEAD and OPTIONS included: `proxyOrb`'s
   `routeAllowed` knows no HEAD; no
   `Access-Control-*` header is ever written by this file).
2. `Sec-Fetch-Site` absent or `same-origin`, else 403 `hub.refuse.settings-cross-origin`.
3. `Origin` absent or exactly `s.settingsOrigin(mac)`, else 403 `hub.refuse.settings-cross-origin`.
4. `settingsScoped(r.Header.Get(settingsTokenHeader), mac)`, else 403
   `hub.refuse.settings-token-missing`. The query `st` does not count for an API call.
5. `r.URL.RawPath == ""` and `settingsRoutes[r.URL.Path]` holds the method,
   else 403 `hub.refuse.settings-route-not-relayed` with `method`, `route`.
6. `settingsOrb(mac)`: not found 503 `hub.refuse.settings-orb-not-found`; not paired 401
   `hub.refuse.settings-unpaired` **with** `X-Orb-Settings-Pair: needed`.
7. For `POST /api/v1/paired/remove` only: read the body under `ORB_AUTH_BODY_MAX` (512) + 1 (over:
   413 `hub.refuse.proxy-body-over-cap`), parse `{"id": ...}`; keep it for §4.
8. Clone: `r2 := r.Clone(ctx)`; `r2.URL.Path = "/orb/" + ip + r.URL.Path`; `r2.URL.RawPath = ""`;
   `r2.Header = http.Header{}` then copy only `Content-Type`; keep `ContentLength` and `Body` (or the
   buffered body from 7). Call `s.proxyOrb(rec, r2)` with `rec` the recorder of §4.

## 4. The response recorder and the folds

`rec` is an `http.ResponseWriter` wrapper around `w`:

- On `WriteHeader(401)`: buffer the body (cap 4096) instead of writing it; at the end parse it; if
  `code == "unpaired"`, or the `error` matches either sentence `tabs.js`'s `pairRefused` reads ("pair
  with this orb first", "has a new owner since this was paired"), set `X-Orb-Settings-Pair: needed`;
  then write status and the buffered body unchanged.
- For the paired/remove of step 7: on 200, if the body's `id` equals the hub's caller id for this MAC
  (`pairEntry`), call `s.forgetOwnPairing(mac, id)` **before** the header is written; on its error,
  answer 500 `hub.refuse.pair-forget-not-written` (the orb has already removed the caller; say so in
  the log). On success set `X-Orb-Settings-Pair: needed`.
- Any other status: pass through untouched (streaming, `proxyOrb`'s caps).

`forgetOwnPairing(mac, id string) error` is `h_orbPairedRemove`'s block that deletes `s.pairOrbs[own]`
and saves, moved into a function both call; `h_orbPairedRemove`'s behaviour and its tests are
unchanged.

## 5. Tests (`settingsdoor_test.go`)

Fake orb: an `httptest.Server` answering each relayed route with a small JSON echo of method, path,
query, received headers and body length, plus programmable answers (status, body, delay, size). The
hub's device client is pointed at it as in `pageproxy_test.go`. Count every request the fake sees.

- `TestSettingsRoutesMatchOrbAuth`: read `../../main/net/orb_auth.c`, extract `ROUTES[]` rows with a
  regex over `{ "<path>", ORB_AUTH_M_<GET|POST>, ORB_AUTH_<CLASS> }`; every `settingsRoutes` row is
  present with the class `settingsRouteClass` names; no row has class `PAIRING`, `PAGEOPEN`, `PAGE`,
  `FIRMWARE`, `DEBUG`, `CONTROL`, `WIFI_SETUP`, `CAPTIVE` or `NEVER`.
- `TestSettingsRoutesSubsetOfDeviceRoutes`: every row passes `routeAllowed`.
- `TestSettingsRoutesCoverThePage`: every `"/api/v1/..."` literal in `../../main/net/settings.html`
  is either in `settingsRoutes` or in a short explicit refused list (`/api/v1/pair/begin`, `reveal`,
  `wait`, `/api/v1/keys`, `/api/v1/pages/open`); a new page door fails here.
- `TestSettingsH1RouteNotRelayed`: the H1 list of design §8 (including `/api/v1/name/`,
  `//api/v1/name`, `/api/v1/%6eame`, `/api/v1/../v1/ota`, `/api/v1/config` GET and POST), each 403
  (or 404 for non-`/api/v1/` shapes), fake count 0.
- `TestSettingsRelayPassesEveryRoute`: one request per allowed row reaches the fake with the same
  method, path and query, and the fake saw no `X-Orb-Settings`, `Cookie`, `Origin`, `Referer`, and
  did see the hub's signing headers (`X-Orb-Caller`, `X-Orb-Sig`) when a pairing row exists.
- `TestSettingsH2RelayHoldsNoSecret`: every answer and refusal of this step, bodies and headers,
  scanned for the pairing secret (hex and raw), the editor key, the control token, an editor token;
  plus a fake answering `/api/v1/pages/open` with a 32-hex token is never reached (refused).
- `TestSettingsH3CrossOrigin`: the H3 rows (evil Origin with and without token, `same-site` from
  `clock.localhost`, no header, OPTIONS 405 with no `Access-Control-*`, A's token on B's Host);
  fake count 0 for each.
- `TestSettingsH4ResetAndUnpair`: `/api/v1/factory`, `/factory/wait`, `/factory/cancel` relay
  (fake count 3); `paired/remove` of another id relays and keeps the hub row; of the hub's own id
  relays, drops the row (pairings.json re-read), and carries `X-Orb-Settings-Pair: needed`; a
  1 KB body is 413 with fake count 0.
- `TestSettingsH5SizeTimeShape`: a 9 MiB answer is cut at 8 MiB; a 9 MiB request body 413; `sd/write`
  without length 400 and over 128 MiB 413; a fake that never answers yields 502
  `proxy-orb-unreachable` within the client's timeout (use the test client's short timeout seam if
  `pageproxy_test.go` has one; **unverified**); a `text/html` answer passes with its type and the
  settings headers (`nosniff`, CSP).
- `TestSettingsH6IPChange`: two requests, the fleet row's IP moved between them: the second dials the
  new fake; the MAC no longer live: 503, no dial; the old IP re-bound to another MAC: refused, the
  other orb's fake count 0.
- `TestSettingsH7TwoOrbs`: two MACs, two fakes; each origin's token reaches only its own fake;
  crossing them is 403 with both counts unchanged.
- `TestSettingsH8Unpaired`: no pairing row: every allowed route 401 with the pair header, fake count 0.
- `TestSettingsPairHeaderOnOrbRefusal`: the fake answers 401 `{"code":"unpaired",...}`: passed
  through unchanged with the pair header; a 401 with another code has no header.

## 6. Verify

```
cd tools/orb-manager && go test -run 'TestSettings|TestPageProxy|TestEditor|TestOrbPaired|TestProxy' -count=1 .
make check-hub
```

(If `TestOrbPaired`/`TestProxy` match nothing, the `-run` still passes; the full suite runs in
`make check-hub`.)

## 7. Out of scope

The web UI (steps 4 and 5). `proxy.go`. The page.

## 8. Report

Diff stat, verify tails, the row count of `settingsRoutes` (must be 42), and the `forgetOwnPairing`
refactor's diff in `pairing.go` quoted.
