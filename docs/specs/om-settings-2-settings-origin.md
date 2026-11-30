# om-settings-2: the settings origin, its credential and the document door

Step 2 of om-settings. Design: `docs/specs/om-settings-design.md` §2, §4 (all of it), §8 rows H2
(document half), H3 (credential half), H8 (document half), H9, H10, §9's `hub.*` words used here,
§10's Go rows. **Hard**: a new origin family on the editor listener, a new credential, a CSP, and a
new control route. Base: step 1 (the marker this door checks).

Hub only. **No C file and no `settings.html` change** in this step. The relay of `/api/v1/*` is
step 3: in this step every `/api/v1/` path on a settings Host answers 404.

## 1. Files owned

```
tools/orb-manager/settingsdoor.go          new: host parse, credential, headers, document, statics, shim
tools/orb-manager/settingsdoor_test.go     new
tools/orb-manager/settingslive_test.go     new: real Chromium, skipped when none (pagelive_test.go's gate)
tools/orb-manager/editororigin.go          editorHandler's dispatch line, and nothing else
tools/orb-manager/editor.go                the one control route registration beside /api/editor/origin
tools/orb-manager/security.go              requireControl refuses X-Orb-Settings / ?st=
tools/orb-manager/editor_gate_test.go      gateControlRoutes grows by the one route
tools/orb-manager/web/words.en.js          the hub.refuse.settings-* and hub.settings.* words this step uses
```

## 2. Host and dispatch

```go
const settingsHostSuffix = ".orb-settings.localhost"

// settingsHostOf: "<12 lowercase hex>.orb-settings.localhost:<port>" -> mac, true.
func settingsHostOf(host string, port int) (string, bool)
```

Lower-case the Host, require the exact suffix `".orb-settings.localhost:" + strconv.Itoa(port)`, and
require what is left to be exactly 12 characters of `[0-9a-f]`. Anything else is not a settings Host.

In `editorHandler`'s returned func, **first statement**:

```go
if mac, ok := settingsHostOf(r.Host, s.editorPort); ok {
    s.serveSettings(w, r, mac)
    return
}
```

so the editor CSP, `editorGuard` and the editor mux never see a settings Host, and `editorGuard`
(which refuses a dotted label with 421) still answers every other Host exactly as before.

`s.settingsOrigin(mac)` = `"http://" + mac + settingsHostSuffix + ":" + strconv.Itoa(s.editorPort)`.

## 3. Credential

```go
const (
    settingsTokenHeader = "X-Orb-Settings"
    settingsTokenQuery  = "st"
    settingsMacSalt     = "orb-settings\x00"
)
func (s *Server) settingsToken(mac string) string   // mac + "." + hex(HMAC(s.editorKey, salt+mac))[:32]
func (s *Server) settingsScoped(tok, mac string) bool // constant-time against settingsToken(mac)
```

`settingsScoped` is false when `len(s.editorKey) == 0`, when `tok` is empty, or when the MAC part of
`tok` is not the Host's MAC (compare the whole token; no parse that could be confused by a dot).

`requireControl` (`security.go`): beside the editor-token refusal, refuse a request carrying
`X-Orb-Settings` or `?st=` with 403 `hub.refuse.settings-token-is-not-control`.

## 4. The control route

`GET /api/orb/settings-frame?mac=<mac>`, registered in `editor.go` beside `/api/editor/origin` and
wrapped in `requireControl`. GET only (else 405 `hub.http.get-only`). `mac` through `macBare`, then
exactly 12 hex, else `jsonErrOf` `hub.refuse.settings-mac`. Answer through `s.jsonOK`:

```json
{"origin": "http://<mac>.orb-settings.localhost:<ep>", "token": "<mac>.<32 hex>", "paired": true}
```

`paired` is design §4.5's resolution (`settingsOrb`) succeeding for that MAC. Write `settingsOrb` in
this step (it is needed by the document door), including the reverse grant lookup if `ipGrants` has
none (design §4.5; **unverified**, read `security.go`'s `ipGrants` first).

## 5. The door (`serveSettings`)

Headers first, on every response (design §4.4), via `settingsHeaders(w)`:
`Content-Security-Policy` = `settingsCSP(s.controlPort)` (the exact string in design §4.4, ending in
`editorFrameAncestors(controlPort)`), `Referrer-Policy: no-referrer`, `X-Content-Type-Options:
nosniff`, `Cross-Origin-Resource-Policy: same-origin`, `Cache-Control: no-store`. Never a cookie.

Then, by path:

| Path | Method | Credential | Answer |
|---|---|---|---|
| `/` | GET, HEAD | `?st=` valid for the Host's MAC | the document (§6) |
| `/maps.js`, `/icon.png`, `/manifest.webmanifest` | GET, HEAD | `st`/header valid, or `Sec-Fetch-Site: same-origin`, or no fetch metadata and a `Referer` from the settings origin (the `editorDocCredential` rule) | relayed from the orb, ≤ `settingsStaticCap` (4 MiB), its `Content-Type` |
| `/api/v1/...` | any | | 404 in this step (step 3 replaces this row) |
| anything else | any | | 404, no dial |

A missing or wrong credential: 403 `hub.refuse.settings-token-missing` with `header` =
`settingsTokenHeader`. Other methods on the document and statics: 405 with `Allow: GET, HEAD`.
Refusals answer the `{"ok":false,"error",...,"code","vars"}` envelope (`reject`), except the
document's, which is the small hub page below.

## 6. The document

1. `settingsOrb(mac)`. Not paired: the hub page with `hub.settings.pair-first`, status 409. No live
   IP: the hub page with `hub.refuse.settings-orb-not-found`, 503. Neither dials.
2. GET `http://<ip>:<port>/` through `s.device.HTTP()` with the request's context; read under
   `settingsDocCap` (1 MiB) + 1. Over: hub page `hub.refuse.settings-doc-too-big`, 502. Transport
   error: hub page `hub.settings.unreachable` with `why`, 502. Status not 200 or `Content-Type` not
   `text/html...`: same 502 page with the status as `why`.
3. `bytes.Contains(body, []byte(`<meta name="orb-hosted" content="1">`))` false: hub page
   `hub.settings.fw-too-old`, 200.
4. `insertEditorShim(body, settingsShim(tok, look))` where `tok` is the request's `st` and `look` is
   `?look=` when it is exactly `light` or `dark`, else "".
5. 200, `Content-Type: text/html; charset=utf-8`.

The hub page: a minimal HTML document with one `<p>` holding the sentence (`hubSay(code, vars...)`,
HTML-escaped), no script, served under the same headers.

## 7. The shim (`settingsShim(tok, look string) []byte`)

Built like `pageDocShim` (JSON-marshal every literal into the script). It must:

- define `window.orbHosted = Object.freeze({v:1, by:"orb-manager"})`;
- wrap `window.fetch` (via `new Request(i, o)`) and `XMLHttpRequest.prototype.open/send` so that a
  request whose URL's origin equals `location.origin` carries `X-Orb-Settings: <tok>`;
- when `look` is non-empty: `document.documentElement.setAttribute("data-theme", look)` and
  `try { localStorage.setItem("orblook", look) } catch (e) {}`;
- after a wrapped `fetch` resolves, if `resp.headers.get("X-Orb-Settings-Pair") === "needed"`,
  `parent.postMessage({orbSettings: "pair-needed"}, "*")` (step 3 sets the header; the shim is
  complete now so step 3 touches no JS).

## 8. Tests (`settingsdoor_test.go`)

`httptest` orb and a `Server` built as `pageproxy_test.go` builds them (grants learned with the MAC,
a pairing row in a temp `pairings.json` via `s.pairPath`). Name each test after its design row.

- `TestSettingsHostOf`: good host; upper-case folded; wrong port; 11/13 hex; non-hex; extra label;
  an app host `clock.localhost:<ep>`; the control host.
- `TestSettingsDispatchBeforeEditorGuard`: a settings Host never reaches an editor route
  (`/editor/...`, `/api/library/entries` answer 404); an app Host is unchanged (a known editor
  request still answers as before).
- `TestSettingsTokenScopes`: token for MAC A fails on MAC B; editor token for any slug fails as a
  settings token; settings token fails as an editor token on an app Host (`editorScoped`); empty key.
- `TestSettingsControlRefusesItsToken` (in `editor_gate_test.go` or here): header and query.
- `TestSettingsFrameRoute`: shape, `paired` true/false, bad MAC, POST 405, no control token 403.
- `TestSettingsDocument`: marker present → shim inserted first in `<head>`, headers exact, CSP
  string pinned; marker absent → fw-too-old page; over cap → 502 page; orb down → 502; unpaired →
  409 with **zero dials** (count the fake's requests); no `st` → 403; wrong `st` → 403.
- `TestSettingsStatics`: same-origin fetch metadata admitted; cross-site refused; over cap refused;
  `/api/v1/status` 404 (this step); `/foo` 404, zero dials.
- `TestSettingsH2DocumentHoldsNoSecret`: scan the document, statics and every refusal body and header
  for the pairing secret (hex and raw bytes), the editor key, the control token and an editor token:
  absent; the settings token appears only inside the shim.
- `TestSettingsShimLook`: `light`, `dark`, and a hostile `look` value (quotes, `</script>`) is dropped.

`settingslive_test.go` (build tags and Chromium discovery as `pagelive_test.go`): serve a fake orb
page carrying the marker and a small script that reports, from inside the frame, `location.host`,
whether `window.orbHosted.v === 1`, whether a same-origin `fetch("/icon.png")` succeeded, the count
of `securitypolicyviolation` events, and whether `top.location = "about:blank"` threw or was blocked
(H10). The control-side test page frames it with the sandbox attribute of design §6.2. Assert: the
two-label host resolved and rendered, `orbHosted` present, zero violations, the top navigation did not
happen. If Chromium cannot resolve the two-label host, the test fails with a sentence saying so: do
**not** switch to a single label (design §11 risk 2); stop and report.

## 9. Verify

```
cd tools/orb-manager && go test -run 'TestSettings|TestHostedPageLive|TestEditor|TestControlHostGuard|TestPageProxy' -count=1 .
make check-hub
```

## 10. Out of scope

The `/api/v1` relay (step 3), any web/*.js or index.html change except the words file, the page.
`pageproxy.go` is not edited.

## 11. Report

Diff stat, the verify tails, whether the live test ran or skipped (and why), and the reverse-grant
lookup decision (existing helper used, or added).
