# gal7-5: Orb Manager hosts the gallery's page — one door on the editor origin, and the Themes pane that opens it

Step 5 of gal7, and the step marked **hard**: it moves what the hub will proxy and what a hosted
document may frame. Design: `docs/specs/gal7-design.md` §5 in full, §8's checks 7 and 8, and §0's
ruling-27 row. Base: `gal-int` plus gal7-4 (the routes it proxies must exist). Hub-only: **no C file,
no app file, no SDK file** — the OS is not touched by this step, which is its own gate check.

## 0. The ruling, and the two refusals it runs into

Ruling 27: Orb Manager hosts the gallery's page **in place of a theme editor for this app** (the
gallery has no themes), runs on the same subnet, and has access to the **same data as the phone page**
— the orb's own `/apps/gallery/` page and its routes, **not a copy of it**.

Two refusals are already in the tree and this step does not remove either:

1. `tools/orb-manager/device_contract_test.go:502-506` refuses `/api/v1/apps/*` on the control mux:
   those routes answer an app's sandboxed page through its per-boot token, and the comment says a hub
   relay "could never pass their gate — and must not try". That entry **stays**, its comment extended
   to name the door that exists instead and why it is not a relay of that prefix.
2. The orb's page carries `frame-ancestors 'none'` (`main/page/orb_page_rules.h:28`). Step 5 does not
   ask the OS to name an ancestor: the hub rewrites the header on bytes **it** is serving, and the OS's
   own answer to a phone stays exactly as it was.

The S2 rule the hub's own comments repeat (`editororigin.go:1-20`) is the shape this step follows: an
app's page is third-party bytes with a bridge into a device, so it lives on an origin of its own, one
app per origin, scoped by a credential that opens that app and nothing else. Putting the gallery's page
next to the flasher's cookie would be the bug S2 was written to fix.

## 1. Files owned

```
tools/orb-manager/pageproxy.go            new: the door, the scrape, the two rewrites, the relay
tools/orb-manager/editororigin.go         guard's static/API prefixes + the two mux lines; nothing else
tools/orb-manager/internal/orbnet/themeapps.go   ThemeApp.HasPage / .PageURL, and the theme-aware test
tools/orb-manager/web/app.js              the pane's branch: an iframe where the editor went
tools/orb-manager/pageproxy_test.go       new: the door, the rewrites, the refusals, the scrape
tools/orb-manager/internal/orbnet/themeapps_test.go  the two new fields, three device answers
tools/orb-manager/device_contract_test.go the comment on the standing refusal, and one new row proving
                                          the control mux still refuses what it refused
tools/orb-manager/README.md               the pane's paragraph
```

`editor.go`, `editor_gate_test.go`, `security.go`, the runtime suite set and the control mux's route
list are **not** owned: step 5 adds nothing to the control port, and `gateControlRoutes`' count (its
own comment: "the day a control route is added this table fails loudly") must not move.

## 2. The door

Two patterns on the editor listener's private mux, inside `routesEditorListener`, behind the existing
`editorGuard`:

```go
mux.Handle("/apps/",     editorMethod(http.MethodGet, s.serveOrbPage))
mux.Handle("/pageapi/",  editorMethod(http.MethodGet, editorMethod(http.MethodPost, s.relayOrbPageAPI)))
```

`editorGuard`'s two prefix tests grow one each (`static` gains `/apps/`, `api` gains `/pageapi/`) so
the Host-is-the-scope rule, the credential rule and the "a path may only name the app the Host named"
rule apply to both families unchanged. The credential for a document navigation is the same
`?et=`/`X-Orb-Editor` pair `editorDocCredential` already accepts; a `/pageapi/` call is an API call and
takes `editorAPICredential`, which requires the header — a query token cannot drive the relay.

`GET /apps/gallery/` (and `/apps/gallery/page/gallery.js`, and any member the page asks for):

- dial the orb: `GET http://<ip>/apps/gallery/` with the hub's existing device client, following the
  302 (`orb_page.c:76-86` redirects to `/apps/gallery/<token>/`), and read the token **out of the URL
  the redirect chain ended on** — the scrape is what the settings page's Open button does by hand;
- fetch the named member from the tokened directory, streaming, capped at the page server's own
  `ORB_PAGE_PIECE` 32 KB per file, with one retry on a body that says the token went stale
  (`orb_page_gate_body`'s "open the page from the orb's settings" sentence — a reboot looks like that
  from the hub's chair) and a re-scrape inside that retry;
- serve it `no-store`, `nosniff`, with the hub's own CSP (§3), and the content type the orb answered —
  `orb_page_mime`'s table is the orb's and the hub does not guess a second one.

`GET|POST /pageapi/gallery/<path>`: forward method, query string, body **streamed** (`add` posts a
JPEG, and the hub buffering 600 KB twice for a page that was never going to keep it is how a hub OOMs
at 3 a.m.), `Content-Type` through, and the answer's status, content type and body back verbatim. The
headers the hub sends to the orb are four and no more: `Origin: null`, `X-Orb-Page: <the scraped
token>`, `Content-Type` as received, and `Accept` as received. Everything else — cookies, the control
token, `Referer`, the client's own `X-Orb-Page` — is dropped at the door, and the test that drops them
is worth more than the code that does it.

## 3. The two rewrites, both narrowing

**The CSP.** The hub's answer carries `sandbox allow-scripts allow-forms; frame-ancestors 'self'`:
`sandbox` copied out of the orb's own header rather than retyped, so an orb that later tightens it
tightens the pane too, and `frame-ancestors 'self'` because the frame is the hub's own document. The
one place in the hub's tree where that string exists is `pageproxy.go`, with the test that finds it
there (§5's grep). Everything else the orb answered about the document passes through.

**v1.9.0 (owner 2026-11-22): the fetch floor.** Between the two clauses the hub now always serves
`pageFetchPolicy`, ORB_PAGE_CSP's own directives (gal5-design §3.3 rule 1, pinned to the C header by
`TestPageCSPFloorIsTheOrbs`), whatever the orb answered: on the hub, `'self'` is the app's editor
origin, where the members and `/pageapi/` live, so a hosted page reaches the relay and no other host,
and an orb from before v1.9.0 (a sandbox and nothing else) cannot take that off the pane. A device
directive the floor does not already say rides as a second policy in the same header, which can only
narrow it.

**`orb-page.js`.** The orb generates one line with four holes
(`main/page/orb_page_rules.c:339-344`: the slug three times, the token once) and the suite pins its
whole text. The proxy recognises that exact shape and substitutes two things: the api base becomes
`/pageapi/<slug>/` and the token becomes `s.editorToken(slug)` — the hub's per-app, per-launch
credential, the same one the fetch shim already carries for hosted editors (`editorShim`,
`editororigin.go:196`). The page then signs its own calls with a credential that opens this app's
relayed routes and nothing else, and **the orb's token never enters a byte sent to a browser**. The
device's own page, opened from the settings row, keeps the device's own token and is untouched by all
of this.

An `orb-page.js` that does not match the generated shape is passed through **unmodified**, with one
line in the hub's log. The alternative — refusing to serve a page the hub cannot rewrite — would mean a
future OS that changes that one line breaks the pane while the phone's copy of the page keeps working,
which is the wrong failure: a hosted page that calls a relative `api` base still lands on the hub's
relay, and a page that does not is a page the hub should show and log, not swallow.

The pane's document also gets the hub's `?et=` launch pair injected the way `editorDoc` injects the
editor's shim (`insertEditorShim`, `editororigin.go:242`): the existing `/api/editor/origin?app=` door
grows one field, `hosted: true`, so `app.js` learns to append `?et=` to `PageURL` instead of
`editor_url` and never assembles an origin or a token itself. That one field is the whole hub-side API
change on the control port — no new control route, and `gateControlRoutes`' count stands.

## 4. The pane (`web/app.js`)

`ThemeApps`' row gains the two fields `themeapps.go` fills from the device's own answer — the row
`GET /api/v1/apps/settings?id=<slug>` already carries `"page":"/apps/<slug>/"` for an app whose region
holds `page/index.html` (`main/net/orb_net.c:7639-7646`), and that route is already in the hub's
allowlist (`security.go:481`). `themeapps.go:164`'s theme-aware test grows the fourth case, with a
comment naming ruling 27: an app that ships a page is theme-aware **for its page**, which is what the
pane is now for. The gallery has no `themes` cap, no themes on the card and no editor, and before this
step its row was the reason the pane said nothing useful.

In the pane, where the editor's frame is mounted today (`app.js:4078`'s lazy mount, `app.js:4645`'s
`canEdit`): a row with `has_editor` draws exactly what it draws today; a row with `has_page` and no
editor draws one iframe — `title="Gallery's page"`, `src = origin + page_url + "?et=" + token` — under
the heading "Gallery's page, served by the orb", with the Compose button, the library list and the
theme table absent rather than disabled. The two branches cannot both be true for one app, and the test
that asserts that is cheaper than the bug it prevents. A row with neither keeps today's empty message.

The failure state is the hub's existing one: `editorRefused` (`editor.go:607-631`) already renders a
real page for a frame that could not load, with the sentence, the reason, a Retry anchor, no token and
no-store, and it is reached unchanged by a dial that is rebooting, a card that is still waking, and a
page that this firmware does not have. A pane whose frame refuses must not fall back to painting the
hub's own text into the pane's slot, which is the screen that refusal was written for.

## 5. Tests (`pageproxy_test.go`, and two neighbours)

The fake orb this package already speaks answers `/apps/gallery/` with the 302, the tokened directory,
a generated `orb-page.js` built by the same format string the C uses (the fixture is the C's text,
copied in the test with a comment pointing at `orb_page_rules.c:339` so the two cannot drift quietly),
and `/api/v1/apps/gallery/*` behind the gate's own rule — a body with the token, `Origin: null`, and a
refusal for anything else. The hub side is driven through `s.editorHandler()`, as `editororigin_test.go`
drives the listener today.

| # | scenario | the check |
|---|---|---|
| 1 | `GET /apps/gallery/` | the hub dialled, followed the 302, scraped the token, served the document: `no-store`, `nosniff`, the §3 CSP, and **no** 32-hex orb token anywhere in the body |
| 2 | `GET /apps/gallery/orb-page.js` | the answer is the generated line with the base `/pageapi/gallery/` and the hub's credential in the token's place, and it parses as JS |
| 3 | `POST /pageapi/gallery/settings` from the frame, with a control token and a cookie on the request | the orb sees exactly four headers, one of them the scraped `X-Orb-Page`, `Origin: null`, no cookie, no control token; and the answer's status and body come back verbatim — the refusal test in the same row is the point of the relay |
| 4 | a `/pageapi/` call from a Host that names a different app, or with no `X-Orb-Editor`, or an OPTIONS with a stray header in the list | 421 / 403 / 403 from the guard, in the reject envelope, and the fake orb was **not** dialled — the counter that proves it is `dialCount`, the same witness `editor_gate_test.go` uses |
| 5 | the orb answers the stale-token sentence | one re-scrape, one retry, and the caller sees the second answer; a second stale answer is a 502 with the sentence and no retry loop |
| 6 | the orb is down, or is at a firmware with no page (404 on the entry) | `editorRefused`'s HTML for a document navigation, JSON for a member fetch — the existing split, proved for the new door rather than assumed |
| 7 | `orb-page.js` served by a fixture whose text is not the generated shape | passed through byte-identical, one log line, and the pane still loads |
| 8 | a 40 KB member | refused at the cap with 413, and the fake's body was never buffered twice — the number `ORB_PAGE_PIECE` is the one the C says |
| 9 | control mux | `GET /api/orbs/<ip>/pageapi/…` and `/api/v1/apps/gallery/list` on the **control** port answer exactly as they did before this step (the refusal stands, and the new door is not reachable there) |
| 10 | `themeapps.go` against three devices: gallery (page, no editor), clock (editor), a fictional third (neither) | `has_page`/`page_url` on the first only, `has_editor`/`editor_url` on the second only, the pane's two branches never both true, and the row list still includes an app with neither |

`--mutations` has no form in Go, so the equivalent is that every assertion above names a fact a wrong
implementation would contradict: the CSP assertion fails if the constant is typed twice, the four-header
assertion fails if a header is forwarded, the no-token-in-body assertion fails if the substitution is
dropped, `dialCount` fails if the guard moved below the dial, and test 9 fails if the door leaked onto
the control port. `go vet`, `crosscheck` (windows and the two architectures) and `vendor-check` are part
of `make -C tools/orb-manager check`, and this step's gate is that command plus `make check-sandbox`.

## 6. Gate checks for this step

- `git diff --name-only gal-int -- main/ apps/ tools/host_*.py` answers **nothing** — the OS, the apps
  and the C suites are untouched by a hub step, and `git diff gal-int -- main/page/` is empty across the
  whole slice (design §8's check 7, worth re-running on the final tree).
- `grep -rn "frame-ancestors" tools/orb-manager/` names exactly one site, in `pageproxy.go`, plus the
  test that reads it (§8's check 8).
- `grep -rn "pageapi" tools/orb-manager/` names the mux line, the guard branch, the rewrite and the tests
  — and nothing outside the hub.
- `device_contract_test.go` still refuses `/api/v1/apps/*` on the control port, with the comment that now
  points at the door that exists; `editor_gate_test.go`'s control-route count is unchanged.
- `go test -run 'PageProxy|ThemeApps|EditorOrigin|DeviceContract' ./...` green, then the whole
  `make -C tools/orb-manager check`, then `make check-sandbox`.

## 7. Ship

One commit on `gal7`: `gal7-5: Orb Manager hosts an app's own page — /apps/ and /pageapi/ on the editor
origin, and the Themes pane that opens them (ruling 27)`. This step is `hard`: the orchestrator reads it
line by line and runs the hub's gate on the host. The bench rows that belong to it — a real orb, a real
card with two folders, the pane opened from a laptop, the pause pressed from the pane and seen on the
glass — are the orchestrator's, not a worker's (ruling 19).

## 8. Round-2 amendment (ruling 28)

Step 6 lands in two places in this step's files, both tiny, and this step is written so they are
additions rather than rewrites.

- **`pageproxy.go` is owned by two steps.** Step 6 (gal7-6 §7) adds two lines to `pageDoc`'s answer —
  a `data-held="0|1"` attribute on the frame's wrapper and the `pageMs` age in the `?et=` pair it
  already appends — and one branch to the JS that mounts it: the live dot goes amber and says
  "standing still" while `pageMs < 12000`, grey otherwise. The refresh is the pane's existing one
  (`/api/editor/origin?app=` on the same interval); step 6 adds no route, no polling loop and no hub
  cache of its own.
- **Why the dot is not a hub-side fact.** The hub could know only by asking `GET api/v1/status`, which
  costs a round trip per device per refresh, and would be a *claim* about a board the hub is not
  talking to. Riding the document the hub already dials makes the pane say what the orb said at the
  moment it was fetched, and the `12 s` that decides the colour is the one window the OS answers with
  `ORB_PAGE_ACTIVITY_WINDOW`, named once in `orb_page_activity.h`, so the pane cannot drift from the rule. Ruling 27 says the hub reaches
  the *same data* as the phone page, not that it may hold a second copy of a state.
- Nothing else in this step moves: the guard, the scrape, the CSP rewrite, the refused-prefix refusal
  and the pane's two branches are ruling 27's, and step 6 files nothing against any of them.


## 9. Owner amendment (2026-11-19): one generic engine, not the gallery's

The owner: "I want this to be generic enough that another app can use the same engine later so
don't make it gallery specific … Inside the hub would be ideal though so it is seamless."
Everything above that names `gallery` is now **`<slug>`**, and this section wins where they differ:

1. **Any app with a page is hosted.** An app has a page when the orb says so — the installed row
   or `GET /api/v1/apps/settings?id=<slug>` answering a non-empty `"page"` (the same answer the
   orb's settings page draws its Open button from). No slug is named in Go or JS; `grep -rn
   'gallery' tools/orb-manager/*.go tools/orb-manager/web/app.js` gains **no** match from this step.
2. **The slug is checked, never trusted.** `/apps/<slug>/` and `/pageapi/<slug>/…` on the editor
   origin answer only for a slug that (a) passes the OS's own slug rule (the same characters and
   length `orb_page_slug_ok` accepts — mirror it, with a test pinning both) and (b) is in that
   orb's **installed** list with a page, looked up fresh (or from the row cache the hub already
   keeps, never older than its upkeep). Anything else is 404 before any device call. The origin and
   the credential stay **per app**: `<slug>.localhost`, one token per app per launch, and a token
   for one app never opens another app's page or routes (a test with two page apps proves it).
3. **The pane.** An app with a page shows it in the same place for every app: in place of the
   editor when it has none, and beside the editor (a second tab or button, "Page" / "Editor",
   in the pane's existing control style) when it has both. The heading names the app by its title.
4. **Tests** add a second page app (the fake orb serves `pagefix`, the repo's own fixture, beside
   `gallery`), a third with an editor and a page, and the refusals: a slug not installed, a slug
   that fails the rule (`../x`, upper case, too long, empty), and one app's token on another's door.
5. The step stays `"hard": true`.
