# SA1 step 4: Orb Manager dials only the local network

## Goal

Slice SA1 (orb-os-net design ruling 58): "Orb Manager is a standalone product and never talks to
the internet." Steps 1–3 removed every site feature. This step makes "no outbound connection
beyond the LAN" a property of the code rather than of what happens to be left:

1. One dialer for every outbound TCP connection the hub makes, which refuses any address that is
   not loopback, private or link-local, **before** a socket connects.
2. The two remaining internet dials are taken out: the map tool's OpenFreeMap default (the
   forwarder now only fetches a source on the owner's own network) and the home location card's
   OpenStreetMap map (the browser fetched its tiles from tile.openstreetmap.org).
3. Orb addresses typed by the owner must be local.
4. The app window's Chromium is started with its background networking off.
5. A static test that fails if any code linked into the hub opens a connection any other way.

## Read first

- `tools/orb-manager/internal/orbnet/client.go` 130–175 and `internal/orbnet/lane.go` 435–470
  (`newClient`, `gatedDialer`: every orb client's one dialer).
- `tools/orb-manager/internal/orbauth/orbauth.go` 545–595 (`NewClient`, `client()`: falls back to
  `http.DefaultClient`).
- `tools/orb-manager/maps.go` (whole file, 230 lines), `state.go` 60–70 and 220–230 (`MapTiles`).
- `tools/orb-manager/window_devtools.go` 40–70 and `window.go` 180–210 (browser args).
- `tools/orb-manager/adopt.go` 40–75 (`/api/orb/add` address checks), `security.go` 580–600
  (`/api/orb/allow`).
- `tools/orb-manager/web/tabs.js` 360–600 (home card and its Leaflet map), 760–770, 1040–1075 and
  1195–1210 (Map tiles row), 1490–1515; `web/index.html` 370–435; `web/app.css` 350.
- `tools/orb-manager/maps_test.go`, `window_test.go`, `adopt_test.go` for test style.
- `tools/orb-manager/jscheck_test.go` `TestJSCheckerCatchesBrokenCode` — the "the checker catches
  a planted fault" pattern the new static test imitates.

## Files owned

- create: `tools/orb-manager/internal/lanonly/lanonly.go`, `tools/orb-manager/internal/lanonly/lanonly_test.go`
- create: `tools/orb-manager/nointernet_test.go` — the static check
- modify: `tools/orb-manager/internal/orbnet/lane.go`, `tools/orb-manager/internal/orbnet/client.go`, `tools/orb-manager/internal/orbauth/orbauth.go`
- modify: `tools/orb-manager/maps.go`, `tools/orb-manager/maps_test.go`, `tools/orb-manager/state.go`, `tools/orb-manager/state_test.go`
- modify: `tools/orb-manager/window.go`, `tools/orb-manager/window_devtools.go`, `tools/orb-manager/window_test.go`
- modify: `tools/orb-manager/adopt.go`, `tools/orb-manager/adopt_test.go`, `tools/orb-manager/security.go`, `tools/orb-manager/security_test.go`
- modify: `tools/orb-manager/web/tabs.js`, `tools/orb-manager/web/index.html`, `tools/orb-manager/web/app.css`
- modify: `tools/orb-manager/webui_test.go`, `tools/orb-manager/ui_test.go`
- delete: `tools/orb-manager/web/vendor/leaflet/**`
- modify: `tools/orb-manager/README.md`
- modify: `tools/orb-manager/*_test.go` (only tests that pin the OpenFreeMap default, the Leaflet map, or a public orb address)

## Contract

### `internal/lanonly` (new package, standard library only, no imports from this module)

```go
// IsLAN reports whether ip is an address on this computer or its local network:
// loopback (127.0.0.0/8, ::1), private (10/8, 172.16/12, 192.168/16, fc00::/7) or
// link-local unicast (169.254/16, fe80::/10). An IPv4-mapped IPv6 address is judged
// as its IPv4 address. Everything else is false: public addresses, 0.0.0.0 and ::,
// multicast, 255.255.255.255, 100.64.0.0/10 (carrier-grade NAT), nil.
func IsLAN(ip net.IP) bool

// Refused is the error a refused dial returns.
type Refused struct{ Addr string }
func (e *Refused) Error() string
// → "refused to connect to <Addr>: not a local-network address (Orb Manager never contacts the internet)"

// Control is a net.Dialer Control func: it splits address with net.SplitHostPort, parses the
// host as an IP literal (the dialer has already resolved names by then), and returns *Refused
// when the host is not an IP literal or IsLAN says false. It runs before connect(2).
func Control(network, address string, _ syscall.RawConn) error

// Dialer is a net.Dialer with Timeout set and Control = Control.
func Dialer(timeout time.Duration) *net.Dialer

// Transport is an *http.Transport whose DialContext is Dialer(dialTimeout).DialContext,
// with Proxy nil (an HTTP_PROXY in the environment is never used), no HTTP/2 attempt and
// no TLS dial hook of its own.
func Transport(dialTimeout time.Duration) *http.Transport

// Client is &http.Client{Timeout: timeout, Transport: Transport(3 * time.Second)}.
func Client(timeout time.Duration) *http.Client
```

`lanonly_test.go`: a table test of `IsLAN` and `Control` covering at least: `127.0.0.1`,
`127.8.9.10`, `10.0.0.1`, `172.16.0.1`, `172.31.255.254`, `192.168.4.1`, `169.254.1.1`, `::1`,
`fe80::1`, `fd00::1` → allowed; `172.15.0.1`, `172.32.0.1`, `8.8.8.8`, `1.1.1.1`, `100.64.0.1`,
`0.0.0.0`, `::`, `224.0.0.251`, `255.255.255.255`, `2606:4700::1111`, `::ffff:8.8.8.8` →
refused; `Control` with `"example.com:80"` (not an IP literal) and with a malformed address →
refused. Plus one live check: `Client(2*time.Second).Get` of an `httptest.Server` URL succeeds,
and a `Get("http://8.8.8.8:80/")` returns an error that `errors.As` to `*Refused` within
100 ms (proof no connect was attempted: a real connect would block or fail differently).

### Every outbound client uses it

- `orbnet.gatedDialer`'s base dialer is `lanonly.Dialer(3 * time.Second).DialContext`; the
  transport in `newClient` keeps its own settings and has no `Proxy`.
- `orbauth.NewClient` and `(*Client).client()` use `lanonly.Client(0)` instead of
  `http.DefaultClient`.
- `maps.go`'s client is `lanonly.Client(mapsTimeout)`; `window_devtools.go`'s is
  `lanonly.Client(2 * time.Second)`.
- No other `http.Client`, `http.Transport` or `net.Dialer` exists in code linked into the hub.

### The map tool's source is local

- `defaultMapTiles` is gone. With no source stored, `GET /api/maps/source` answers
  `{"ok":true,"data":{"tilejson":"","userAgent":…}}` (no `default` key) and
  `GET /api/maps/fetch` answers **409** `no Map tiles source is set: give the Map tiles row an OpenMapTiles TileJSON served on your own network`.
- `mapsURL` accepts only `http` or `https` URLs whose host is `localhost` or an IP literal that
  `lanonly.IsLAN` accepts; anything else is the error
  `the Map tiles source must be on your own network: an http(s) URL whose host is a local address, like http://192.168.1.20:8080/planet`.
  A POST with such a URL is refused with that sentence (as today, via `jsonErr`); a POST of `""`
  clears the source.
- The TileJSON's tile templates are learned only for hosts that pass the same rule; a tile URL
  on any other host is refused 403 as today.
- A `state.json` whose `mapTiles` is not a local URL (for example an older hub's explicit
  `https://tiles.openfreemap.org/planet`) loads with no source set; the next save writes none.
  Add `TestAnInternetMapSourceFromAnOlderHubIsDropped` in `state_test.go`.
- `web/tabs.js`: the Map tiles row shows an empty field with the placeholder
  `http://192.168.1.20:8080/planet`; after Save its message is `saved; Make maps uses it`, or
  `no source: Make maps needs one on your network` when cleared. **Make maps** with no source set
  stops before any fetch with `Set a Map tiles source on your network first: Orb Manager does not fetch maps from the internet.`
- `web/index.html`: the hint under the row becomes (verbatim)
  `Map data &copy; OpenStreetMap contributors, through OpenMapTiles. The Map tiles row takes an OpenMapTiles TileJSON served on your own network, such as a planet you host yourself. Orb Manager never fetches maps from the internet. The hub fetches as gorb-os, at most four tiles at a time.`
  and the comment above "Maps" says the tiles come from the owner's own tile server.

### The home location card has no internet map

- Remove `#home-map`, `homeLeaflet`, `homeMapReady`, the marker code (`homeMark` and the map
  clicks), the `.homemap` CSS rule and `web/vendor/leaflet/` (nothing else uses Leaflet). Every
  code path that drew the marker or recentred the map is removed with it; the proposal, Set
  location, Forget location, the city search, coordinates typed in the box and **Use this
  browser's location** all stay and work as before.
- Copy that named the map changes: `"— open the hub at http://localhost, or search or pin the map instead"` →
  `"— open the hub at http://localhost, or search for a city or type its coordinates instead"`;
  `"… — search or pin the map instead"` → `"… — search for a city or type its coordinates instead"`;
  `"no city by that name in the orb's list — try a bigger one nearby, or pin the map"` →
  `"no city by that name in the orb's list — try a bigger one nearby, or type its coordinates"`.
  Comments that describe a map click are updated.

### Orb addresses are local

- `/api/orb/add` and `/api/orb/allow`: an IPv4 that `lanonly.IsLAN` refuses is answered with
  `jsonErr` `<ip> is not on your local network: Orb Manager only talks to orbs on the LAN`,
  checked after the existing IPv4 syntax check and before any dial. Loopback stays accepted (the
  bench fake orb).

### The app window's browser

- `window.go` adds to the Chromium arguments: `--disable-background-networking`,
  `--disable-component-update`, `--disable-domain-reliability`,
  `--disable-client-side-phishing-detection`, `--no-pings`. A `window_test.go` test pins all five.
  The "browser" (plain tab) mode is the user's own browser and is unchanged.

### `nointernet_test.go` (the static check)

`TestNothingInTheHubDialsOutsideTheLAN`: parse (with `go/parser`, no `go` subprocess) every
non-test `.go` file of package main in `tools/orb-manager` and, transitively, of every package
under `github.com/gregtakacs/gorb-os/tools/orb-manager/internal/` that those files import
(follow imports to a fixed point; `internal/lanonly` is included and is the one exempt file for
the `net.Dialer` rule). Fail, naming `file:line` and the rule, for:

1. a selector `http.DefaultClient`, `http.DefaultTransport`, `http.Get`, `http.Head`,
   `http.Post`, `http.PostForm`, `net.Dial`, `net.DialTimeout`, `net.DialTCP`, `net.DialIP`,
   `net.DialUnix`, `tls.Dial`, `tls.DialWithDialer`, `net.LookupHost`, `net.LookupIP`,
   `net.LookupAddr`, `net.LookupCNAME`, `net.LookupMX`, `net.LookupNS`, `net.LookupSRV`,
   `net.LookupTXT`, `net.LookupPort`, `net.DefaultResolver`;
2. a composite literal of `net.Dialer`, `net.Resolver` or `http.Transport` outside
   `internal/lanonly/lanonly.go`;
3. a composite literal of `http.Client` that does not set `Transport`;
4. `new(http.Client)`, `new(http.Transport)`, `new(net.Dialer)`.

(Import aliases must be resolved: a file that imports `net/http` as `h` is checked as `http`.)
`TestTheDialCheckCatchesAPlantedDial`: the same checker run over in-memory sources that each
commit one of the four faults (and one aliased import) reports each one, and over a clean source
reports nothing. `cmd/` tools (`orbvendor` etc.) and `internal/orbfake` are not linked into the
hub binary unless main imports them; the import walk decides, not a hard-coded list.

### README

In `tools/orb-manager/README.md`: the map tool's description says the source must be on the
owner's network and that there is no default; the home location card's description loses the
map; the **No internet** section (step 3) gains one sentence: `Every connection it opens goes
through one dialer that refuses any address that is not on this computer or your local network
(loopback, 10/8, 172.16/12, 192.168/16, link-local), so an orb address or map source elsewhere
is refused before anything is sent.` Remove any OpenFreeMap / tile.openstreetmap.org mention.

## Behaviour and edge cases

- An orb reached by a hostname is not a case: the hub dials orbs by IPv4 literal. A name that
  reaches `lanonly.Control` is refused (`Control` never resolves).
- mDNS (multicast UDP listen and send on 224.0.0.251) is not a dial and is unchanged.
- Tests pinning the OpenFreeMap default, the Leaflet map or a public test address for an orb
  are updated to a LAN/loopback address or deleted if they pin only the removed behaviour; say
  which. No test may be weakened to pass: an existing test that used a public IP for an orb and
  expected a dial now expects the refusal sentence.
- The existing maps tests (source, fetch, allowed hosts, in-flight cap) keep their coverage
  against an `httptest` (loopback) source.

## Acceptance criteria

1. `cd tools/orb-manager && go test -count=1 ./internal/lanonly/ -v 2>&1 | tail -5` → `ok`
2. `cd tools/orb-manager && go test -count=1 -run 'TestNothingInTheHubDialsOutsideTheLAN|TestTheDialCheckCatchesAPlantedDial|TestAnInternetMapSourceFromAnOlderHubIsDropped|Maps|Window|Adopt|OrbAdd|Allow' -v . 2>&1 | grep -E '^(--- FAIL|FAIL|ok)'` → only `ok`
3. `! grep -rnE 'openfreemap|openstreetmap.org/\{|tile\.openstreetmap|leaflet|homeMap|home-map' tools/orb-manager/*.go tools/orb-manager/web/index.html tools/orb-manager/web/app.js tools/orb-manager/web/tabs.js tools/orb-manager/web/app.css tools/orb-manager/README.md` → no match (the `OpenStreetMap contributors` attribution text stays)
4. `test ! -e tools/orb-manager/web/vendor/leaflet` → exit 0
5. `node --check tools/orb-manager/web/tabs.js` → exit 0
6. `make -C tools/orb-manager check BUILD_DIR=/nonexistent 2>&1 | tail -3` → ends with `check: tests, vet, crosscheck and vendor-check all green` (crosscheck proves `syscall.RawConn` builds on every platform)
7. `sh docs/specs/s3-gotest.sh` → `go test: all green`

## Out of scope

- Do not touch `tools/orb-manager/web/runtime/**` (the site serves the same runtime), `apps/**`,
  `cmd/**` other tools, `internal/orbfake/**`, `docs/**`, `.github/**`, `main/**`.
- No new settings, no allowlist of extra ranges, no proxy support.
- Do not add a library-level theme import button (content moves through the existing doors).

## Notes

- Run Go tests as a non-root user if you can; two unrelated tests fail as root.
- `net.Dialer.Control` receives the resolved `ip:port`, so it is the right place: a name that
  resolved to a public address is refused too. Keep `Control` cheap; it runs on every dial.
