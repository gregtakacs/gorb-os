# orb-manager

A single static Go binary that onboards, themes, and manages gorb-os orbs on
the LAN. It drives the flasher itself — no esptool, no Python, no stub loader.
The serial library is compiled in, the UI is embedded, and the firmware is
bundled inside. Users install nothing, need no ESP-IDF, and hold no build
directory: one file flashes an orb. The hub opens in its own window rather than
a browser tab.

It lives at `tools/orb-manager/` inside the gorb-os clone and drives the same
native flasher as the bash/Python bench tools (`tools/serflash.sh`), but it
deliberately drops their shared-bench discipline: no `.orb-target` device
binding, no `orb_bind` MAC/IP gate, no ARP table and no subnet sweep. A user owns the
orb on the cable they picked; the hub reaches it over USB, over an address they
give it, or over the address the orb announced itself.

## Why no esptool

esptool is a Python program. Shipping it means shipping an interpreter, a
pip environment, and the USB-permission dance for `idf.py`/`esptool`, which is
exactly the setup burden a "portable single binary" exists to remove. This
flasher talks the ROM bootloader protocol directly (`internal/esprom/`): SLIP
framing, the command codec, `USB_JTAG_SERIAL` download-mode entry, and the
`FLASH_BEGIN`/`FLASH_DATA` writes. The ROM-only path is deliberate — it drops
the version-2 plugin-stub loader, the largest chunk of protocol and the biggest
risk surface, and the USB-CDC link is the throughput floor anyway, so the stub's
baud tricks buy nothing here.

## Safety model

This is a production tool: it flashes and provisions **whatever orb you point it
at**. Pick a port from the picker and it acts on that port. It never refuses a
device for "not being the bound orb" — that was a dev-bench idea (one operator,
two orbs on one desk) and it has no business in front of a user who owns the one
orb on their own cable. What stands between the UI and the wire are safeguards
that protect the *operation*, not the operator's identity:

1. **One writer per port.** An exclusive lock per physical port
   (`LockPort` in `internal/orbbind/`, keyed to the canonical device path so a
   `/dev/ttyACMx` and its `/dev/serial/by-id/...` link can't each sneak past the
   other). A second flash or provision on the same cable is refused instead of
   corrupting the write mid-stream. In-process, the operation registry
   (`GET /api/ops`, `POST /api/flash/cancel`) makes the same claim per port and
   carries the cancel handle; it replaced a process-wide `flashing` flag that
   could not tell two cables apart, so an idle orb used to queue behind an
   unrelated one. The registry holds its entry for the whole operation, not for a
   flag update, and releases it even when the handler returns early.

2. **The local HTTP surface is authenticated, and the proxy is a gate, not a
   tunnel.** Binding to `127.0.0.1` is not a defence by itself: any page the browser
   visits can POST to `127.0.0.1:3779` without a CORS grant, because a cross-origin
   POST only needs permission to be *sent*. So every route that changes something —
   flash, cancel, provision, identify, firmware pick/reset, watch, and the whole
   `/orb/` device proxy, half of which writes to the orb — requires two things:

   - **This launch's token**, in the `X-Orb-Token` header or the `orb_token` cookie.
     `main()` mints 16 random bytes once per process; `handleIndex` writes it into
     the page it serves and sets the cookie `HttpOnly; SameSite=Strict`. A page that
     never loaded from this hub cannot produce it, and a form POST from another origin
     cannot carry the cookie.
   - **A same-origin check.** `Sec-Fetch-Site` must report the request as coming from this
     hub's own origin, or from this same host on another port, and
     any `Origin` or `Referer` presented must match the host asked for. A client that
     sends neither (curl, an agent) is not exempt from the token: that is the scripted
     path, and it passes `-H "X-Orb-Token: …"` after fetching `/` once.

   A refusal answers in the `{ok:false,error}` envelope every caller already parses,
   and names the reason. `/api/flash` and the rest are refused **before** the port
   claim, so a rejected request never reserves a cable.

   `/orb/<ip>/…` carries four further gates, because it is the hub's only route off
   the box: the address must be an **IP literal this hub learned** over USB or was
   handed by `POST /api/orb/allow` when the operator committed to it in the Manage
   card; the **fleet must not contradict that** — see below; the path and method must
   be in the **device route allowlist**, which mirrors the URI table in
   `main/net/orb_net.c` and `main/theme_app.c`; and the exchange is **byte-capped**
   (8 MiB down, 4 MiB up). The device's own `/api/v1/ota` is
   deliberately **not** in that allowlist: the hub's rule is that firmware comes from
   a validated bundle and the whole manifest is always written, so the bare-app path
   is left out of the browser's reach. The port is never taken from the URL, which is
   what keeps a learned address from becoming a port-scanning target.

   The fleet gate is the one item 6 added, and it can only ever **refuse** a dial the
   grant set allowed. The hub keeps an ADDRESS BOOK of `{mac, ip, port, name}`, keyed on the
   chip and never on the lease, because an address is something an orb has at a moment
   and a MAC is something an orb is. The name in the book is a cache, not an authority:
   the board owns the word, the hub stores the last one it read off the board, and the
   next read corrects it. So a grant may name the board it was committed
   for, and before dialing the hub asks the fleet who announces that address today:

   - one board, the same board the grant named: dial.
   - one board, a **different** MAC than the grant named: refuse **and revoke**, so the
     next attempt is a fresh decision by a person rather than a retry of an old one.
   - **two** live boards claim it: refuse. A DHCP handover and an impersonation look
     identical in that instant, so the hub declines to pick a winner and keeps the
     commitment until the contention ages out. If the board the grant named is not
     among the claimants at all, that is not a handover and the grant goes.
   - **nobody** announces it: dial on the operator's word alone. That is the typed
     address and the wired-bench case; refusing it would make the hub unusable on a LAN
     it cannot browse, and the card labels such a grant `unverified` instead of
     pretending the hub checked it.

   Liveness comes from announcements: the browse tick renews a grant whose board is
   still announcing, so an orb in daily use is never cut off mid-afternoon. Only the
   tick may renew — `GET /api/orbs`, `GET /api/fleet` and the pushed
   `GET /api/orbs/stream` cannot, or any same-origin page
   could hold a dial open by polling. A grant that went quiet past `ipGrantTTL` is gone
   and **no announcement brings it back**: an mDNS MAC is broadcast unsigned, so
   repeating one must not resurrect a permission a person already let expire. A separate
   `grantCeiling` (30 days from the first commitment) bounds even a continuously
   renewed grant, so a permanent dial still needs a human now and then.

3. **Binding off loopback is a decision someone has to type.** `-addr` accepting a
   LAN address used to be enough on its own; now `-allow-remote` is also required,
   and the exposure is logged. The token still guards the mutating routes either way.

The hub never sweeps a subnet. It never reads the ARP/neighbour table, never
shells out to `arp`/`arping`, and never dials a range hoping one address answers.
An orb's address comes from one of three places: what the hub already read over
its USB console — the lease the provisioning door captured, or the association
banner the flash logged — an IP the operator types, or the orb's own mDNS
announcement, which `internal/orbmdns` listens for on `_orb._tcp.local`. The
announcement fills the Find card's list and nothing else. A listed address is not
reachable: the proxy dials only addresses the operator committed to, and the card
says so per row (`dialable` reads the allowlist, it does not request an entry).
Every network call the hub makes is a dial to one address it was handed, through
the same-origin proxy.

For an operator who wants an extra identity check before a headless flash,
`orbflash -mac aa:bb:...` reads the chip's eFuse MAC and refuses on mismatch.
The web tool does not impose it; you act on the port you picked.


## Editors run on their own origin

An app's editor runs third-party bytes, so it does not run next to the flasher. The hub
listens twice: controls on `-addr` (`127.0.0.1:3779`) and editors on `-editor-addr`, default
control port + 1, both loopback binds, one origin per app — `http://<app>.localhost:3780`.
Each app gets a per-launch token (`X-Orb-Editor`, or `?et=` for a document load) minted from a
signing key the control token never sees and handed out by the control route
`GET /api/editor/origin?app=<app>`, the only door through which an editor token leaves the hub.
The editor port's whole route list: `/editor/`, `/editor/hub/`, `/runtime/`,
`/apps/`, `/pageapi/`,
`/api/library/{entries,design,keep,forget}`, `/api/design/save`, `/api/theme/{design,stem}`,
`/api/editor/source`, the send door `/api/theme/{upload,commit,upload-status}` and
`/api/orb/known`, the map tool's two reads, and
three allowlisted device reads (`/orb/…/api/v1/{home,places,units}`) through the proxy's own
grant gate. Nothing else is mounted there: no flash, no erase, no device command, no library
install. Every one of those calls is scoped to the app its Host and token named — a `?app=`
or a body naming another app is a 403 that says whose editor the request was signed in
as — so clock's editor holds clock's library and nothing else (`editororigin.go`,
`editor_gate_test.go`). The control side refuses the editor's credential outright, and stopped
treating a request the browser labels as coming from this same host on another port as its own
origin: a site is a host minus port, and
`clock.localhost` counts as a neighbour of `127.0.0.1`. It also answers only loopback Host
names (`421` otherwise, off under `-allow-remote`) and serves its page with
`frame-ancestors 'self'` and `X-Frame-Options: SAMEORIGIN`, so an app cannot frame the hub and
size a Flash button under its own click. Editors need a browser that resolves `*.localhost`
itself — Chromium, Edge, Firefox; the app window is Chromium.

Since gal7-5 the same port hosts an app's own page: `/apps/<orb-ip>/<app>/` serves the
device's page directory (the session opened with a signed `POST /api/v1/pages/open`, members
fetched through it, the session never in a body that leaves this machine), and `/pageapi/<orb-ip>/<app>/…`
relays the page's own `fetch()` calls to the device's app route with exactly four upstream
headers. The gate is the device's answer — the `page` key of its
`GET /api/v1/apps/settings?id=<app>` row, the same read the orb's own settings screen draws
its Open button from — so nothing here is per-app: an app is hostable when its board says
so (`pageproxy.go`, `pageproxy_test.go`). The document keeps the device's sandbox CSP and
fetch floor with one edit, the editor's own `frame-ancestors` (the hub page on the control
port), because it is that page that frames it; the hub's rewrite of the generated
`orb-page.js` points its two API holes at `/pageapi/` and swaps the boot token for the
launch's own. A sandboxed document is opaque-origin, so Chromium sends its loads as
`Sec-Fetch-Site: cross-site` with no Referer: the pane's `?et=` entry redirects into
`/apps/<orb-ip>/<app>/<credential>/`, the way the orb's own page lives under its session, so
every relative member load carries its proof in the path, and `/pageapi/` answers the CORS
preflight the page's relay calls cost (`Origin: null`, GET or POST, the page's own three
headers, nothing else). Relayed answers stream, bounded by idleness rather than a total
budget, so a gallery original of any size the orb serves arrives whole or visibly fails.
The pane passes this page's light or dark in the fragment, `#look=light|dark`. That is how the
orb's own page opens a hosted page and how a hosted page reads its look. It is not the editors'
`?ui=`, which no hosted page reads. The fragment is never sent to a server, and it survives
the redirect (`pageFrameURL` in `web/app.js`).
`pagelive_test.go` proves the whole path in a headless Chromium. With `$GALLERY_PAGE` pointing
at orb-apps' `apps/gallery/page`, it also checks that the real Gallery wears the pane's look,
both ways round, over the opposite system scheme. `GET /api/editor/origin` answers `hosted` beside the origin and
token when the call names an `ip`, and that is the whole control-side change.

Since page-auth (docs/specs/page-auth-design.md §3.6) only a signed, paired caller opens a
page: the hub asks `POST /api/v1/pages/open {"slug":…}` through its signed device client and
reads the session out of the answered `/apps/<app>/<session>/`; the orb binds that session to
this hub and its address and closes it after 30 idle minutes, a reboot or the hub's removal,
and a `page_closed` answer costs one re-open and one resend. An unpaired hub shows the orb's
"pair with this orb first". There is no fallback to the old unsigned scrape of the entry: an
orb that answers the open `403 forbidden` or `404` runs an OS from before the change, and the
pane says the orb's OS must be updated (the hub and the OS ship together).

### The orb view's faces

An orb opens on **Orb settings**, then Firmware, Apps and Themes. Each
face is dormant until its tab is pressed. Orb settings is the orb's own settings page,
served by the orb and framed on an origin of its own (`<mac>.orb-settings.localhost`,
docs/specs/om-settings-design.md §6.2). `GET /api/orb/settings-frame?mac=` answers the
origin and the page's token. The page's calls go through the hub's relay, which signs
them, so the hub's pairing secret never reaches the frame. The frame's sandbox allows
scripts, its own origin, forms and modals, and nothing that navigates or opens windows over
Orb Manager. The frame is blanked when the orb view is left or another orb opens. The hub
page hears one message from it: `{orbSettings: "pair-needed"}`, accepted only from that
frame's window on the origin the hub answered. That message closes the face and raises the
pair bar. Pairing lives on that bar: **Pair now** runs the LAN handshake and shows its six
digits there, and **Pair over the cable** appears for a board on this hub's lead. After a
pairing lands, the face reopens paired. The orb's list of paired callers and its API keys
are on the orb's own page, under Orb settings.

## Run it

```
make build                       # -> bin/orb-manager, bin/orbflash
./bin/orb-manager                # opens the hub in its own app window
```

That is the whole procedure. The firmware is compiled into the binary, so the
hub needs no ESP-IDF, no `build/` directory, no `git`, and no clone to flash an
orb. It reads one file: the firmware bundle it ships with.

To flash a different firmware — a downgrade, or a build newer than this binary —
open **Flash firmware** on an orb's card and choose **A file from this computer** (the same bar both flash
doors read from) and pick either shape the hub takes: a `*.zip` release bundle, or a
`*.bin` whole-flash image. **Restore built-in firmware** returns to the shipped one.
`--firmware <file>` starts on one from the command line and takes either shape too.

The hub dispatches on the file's first bytes, never on its name: `PK` is a bundle,
`0xE9` is an image. Renaming a bundle to `.bin` does not make it one, and the refusal
says which magic it found.

A bundle is a zip of `flasher_args.json` plus the images it names, under
`images/`. A picked file comes from wherever the operator's browser was last
pointing, so `firmware.Load` treats it as untrusted input and refuses it before
anything reaches a port:

- **Size, in two places.** The compressed archive is capped at 32 MB, and the
  DECOMPRESSED total at 48 MB. The second number is the one a zip bomb is built
  out of: capping each entry at the archive limit was not equivalent, because the
  entries are summed into a map, so an archive of many high-ratio members expanded
  to entries x limit and the hub held all of it.
- **Member count**, capped at 32. A release is the manifest plus four images.
- **Project identity.** The `esp_app_desc_t` inside the app image announces its
  project, and a bundle announcing anything but `gorb-os` is refused — the usual
  cause being a stray ESP-IDF build picked out of a Downloads folder. An image with
  no descriptor at all is still accepted, and the card says "unknown firmware"
  rather than inventing a version. The refusal is overridable: see
  [Flashing firmware that is not gorb-os](#flashing-firmware-that-is-not-gorb-os).
- **Descriptor hygiene.** `project`, `version`, `idf` and the build stamp are bytes
  the file controls and they are rendered in the browser, so non-printable
  characters are dropped where they are parsed. The client escapes them again:
  `refreshBuild` renders every server string through `esc()`, and
  `TestFirmwarePanelEscapesEveryServerString` walks the template and fails on any
  interpolation of a server-supplied field that skips it — because the original bug
  was exactly one field (`who`, built from project and version) interpolated raw
  while its neighbours were escaped.

A whole-flash image is one `0xE9` blob, the output of `esptool merge_bin` over those
same files: bootloader at 0x0, then partition table, otadata, app and art bank, each
padded to its manifest offset with `0xFF`. It carries no manifest, so it makes the
hub's promises differently:

- **One write, and it is the whole device as far as the file reaches.** The plan is
  a single image at 0x0, so the ROM's `FLASH_BEGIN` erases and replaces everything
  from the bootloader to the end of the blob — nvs, otadata and phy_init included,
  and both app slots with them. The shipped bundle merges to 5,498,939 bytes ending
  at 0x53E83B, partway through the art bank: `www`, `storage` and `apps` sit past it
  and survive, which is how WiFi credentials can outlive the write while a blob made
  with `--omit-partition storage` erases nothing there either. The panel says the
  cost out loud rather than leaving `1 image(s)` to be read as a small update.
- **Size, both ways.** Under 0x9000 is a bootloader extract, not a device. Over the
  16 MB flash cannot be written.
- **Project identity is mandatory, and overridable once named.** A bundle with no
  descriptor is accepted as "unknown" because its manifest is a second claim about
  what the file is; a blob has no manifest, so it must prove its own provenance or be
  refused. `scanDescriptors` weighs every `esp_app_desc_t` in the blob and takes the
  one that says `gorb-os` — the first magic match is not the app, since a headerless
  segment can carry those four bytes by chance. A blob that names a project which is
  not `gorb-os` is refused with the name it read, and that name is what makes the
  refusal answerable; a blob naming nothing stays refused whatever is asked, because
  there is no name for a confirmation to repeat back.
- **The partition table is read structurally.** With no manifest naming it, it comes
  from the 0x8000 the layout dictates, walked row by row. The walk accepts the `0xEBEB`
  MD5 row as well as the `0xAA50` entries, and stops at the first all-`0xFF` row. A
  table `esprom.NvsRegions` cannot resolve is refused at pick time, so the factory
  reset cannot fail later on a file the hub already accepted. Under
  `--allow-foreign` this one gate is dropped rather than enforced: the layout belongs
  to somebody else, the write is verbatim, and the wipe refuses itself with a reason
  when it has no table to aim with.
- **The write is verbatim.** `esprom.Image.Verbatim` skips the offset-0 flash
  parameter rewrite. That rewrite locates an appended SHA256 at the END of the bytes
  it holds, which is right for a lone bootloader and wrong for a merged blob: it would
  digest the whole device and overwrite the last 32 bytes of the art bank.
  `TestVerbatimImageSurvivesTheOffsetZeroRewrite` pins those bytes.
- **No app slot, so no wireless update.** `AppImage()` returns nil and `AppPlan()`
  refuses, because slicing an OTA image out by guessing at the layout is worse than
  an honest refusal. `Bundle.Ready()` is what `--firmware` and the upload handler
  both run, and it asks a bundle for its app slot and a merged image for its layout —
  deliberately different proofs, because the two shapes make different promises. The
  same distinction already governs `orbpack`: a zip is rejected at pack time for
  exactly the app-slot test `Ready` applies to a bundle.

`make firmware` produces one from a build dir on the machine that has
the toolchain:

```
idf.py build && make firmware    # repacks internal/firmware/bundle/orb-firmware.zip
```

It is committed, which is what lets a plain `make build` work without ESP-IDF.
Run it whenever the firmware changes. `TestBuiltInBundleMatchesBuildDirWhenPresent`
fails if the committed bundle has gone stale against `ORB_BUILD_DIR`, and
`make test` sets that variable itself whenever `build/flasher_args.json` is
present — so a stale bundle now fails the ordinary suite instead of skipping.

Offsets are still never hardcoded: the manifest travels inside the bundle beside
the exact bytes it describes, so a plan cannot mix one build's offsets with
another build's images.

### No Orb Studio site

Orb Manager has no account, no sign-in and no door onto the design site, Orb Studio: it never
contacts the site, under any host it has had, for themes, apps, firmware or anything else, and
it checks nothing against it (`nosite_test.go` fails on any of those hosts in the hub's own
source).
Ruling 58 took that machinery out of the binary rather than defaulting it off, the `-site`
switch with it — that flag is unknown now, and the doors it opened answer 404.

Content from the site comes in by hand, like any other file. A design you downloaded there is
an `.orbtheme` file: open an orb, its **Themes** tab, and press **Import a theme**, or use
**Import a file** in the app's editor to put it in the Theme library without an orb. An app
is its signed `.orbapp` file: press **Import an app** on the Apps tab, then **Install**. The
apps that ship with Orb Manager are already on its shelf. An Orb Manager that once linked to
the site may still hold `site-link.json` and a `site-inbox` folder in its config directory;
nothing reads them now, and you may delete them.

Everything else is an ordinary program's network. Building a place's maps (the New Orb
flow does it on the journey to Connect) fetches OpenMapTiles tiles from the source the
hub's state file names — OpenFreeMap's planet by default — through your own browser. The
hub forwards the tile bytes a page asks for, as `gorb-os/<version>`, to the one source the
row names and the hosts that source's TileJSON lists; it is not an open proxy.

### Flashing firmware that is not gorb-os

The project gate refuses a foreign image by default, and that is the right default:
the ordinary reason a `.bin` that is not ours reaches the picker is that somebody
grabbed the wrong file out of a Downloads folder. It is wrong as an absolute. DFRobot
ships a factory demo for this exact panel, and putting it back — to prove the
hardware, or to hand a board on — is a thing a person holding the board has a real
reason to want. So the gate takes an explicit yes rather than being loosened.

**Flash firmware** is the one door, on an orb's own card. The button carries an
amber **update available** badge when the hub's comparison says so — the hub's verdict
from the pushed row, never a version comparison run in the page, so a badge can never
promise an update the flash gate would refuse. The modal it opens lists only the
sources the connection supports:

| Connection | Offered |
|---|---|
| Cable | this hub's firmware, or a file from disk, in any direction |
| Wi-Fi only | this hub's firmware, pushed to the spare slot |
| Neither | nothing; the modal says the board is unreachable and stops |

A file from disk is a cable-only choice. Picking it hands the bytes to
`POST /api/firmware` with `probe=1`, which validates and reports without adopting:
the file row then names what the hub read — `esp32-s3-touch-amoled-brookesia, not
gorb-os` — before anything changes. Pressing **Flash** re-sends the same file without
the probe flag to adopt it, and flashes over the cable. The hub is still the thing
that decides; the page never inspects the bytes or the suffix.

The cable branch asks no separate permission for a foreign image, because
`planFor` always writes the full manifest: bootloader, partition table, otadata and
both app slots are rewritten whatever the board ran before. A cable flash is therefore
correct from any starting version in any direction, and a version comparison on that
path would be a gate with nothing behind it. Deliberately picking a file and pressing
Flash is the confirmation.

The Wi-Fi branch is where a version verdict is acted on, and a downgrade is offered
rather than refused. `CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE=y` means the bootloader
reverts an image that never marks itself valid, so the hardware holds the safety the
page cannot infer from a stamp. The hub answers a downgrade with `overridable: true`
and `verdict: "downgrade"`, the button relabels to **Flash anyway**, and the retry
sends `force: true`.

What stays refused on every path, because these decide whether a write is survivable
rather than whose it is: the 16 MB flash ceiling and the 0x9000 floor, the `0xE9`
header, the chip ID, and the zip-bomb caps. A file whose descriptors name no project
is refused with no label and no second press offered, on the cable path too — a
confirmation with no name to quote back asks for trust instead of attention.

On the command line the same decision is one flag, for the door where naming the file
already was the deliberate act:

```
orb-manager --firmware FactoryOnly.bin --allow-foreign
orbflash -mode full -port /dev/ttyACM0 -firmware FactoryOnly.bin -allow-foreign
```

While foreign firmware is loaded, the hub's firmware-derived doors are closed: the
Wi-Fi update (a whole-flash image has no app slot to push), the bench app-only
reflash, themes and the lonely door. The cable flash itself is unaffected — that is
the point.

By default the hub opens in a **chromeless Chromium window** (`window.go`) — no
tabs, no address bar, taskbar entry named "Orb Manager" — instead of a browser
tab. It finds an installed Chrome, Chromium, Edge, or Brave and launches it with
`--app`; under WSL it also accepts the Windows-side `chrome.exe` and converts the
profile path through the Windows shell, so the window lands on your desktop. The
browser is never bundled: gorb-os ships a static binary you install nothing to
run, and it stays `CGO_ENABLED=0` because Chromium does the rendering. Closing
the window shuts the hub down, so no listener is left behind. That shutdown
follows the real window, not the process we launched: Chrome is single-instance
per profile and hands the URL to an already-running browser — the usual outcome
for `chrome.exe` under WSL — so the hub watches its own page in that browser's
DevTools target list and exits when the page goes. A first probe that finds no page is
normal rather than final — `chrome.exe` under WSL writes its endpoint late, and the
window can appear after the launcher is already gone — so the watcher keeps asking for
the life of the hub and says "still looking" once instead of giving up. A hub that gave
up there kept serving a window it could never see close, and closing that window cost
the operator a Ctrl-C and a lost prompt (bench, 2026-10-15). It still never shuts down
on a guess about a window it has not seen.

The browser's own chatter stays out of your terminal. A `chrome.exe` started from
WSL prints dozens of unrelated named-pipe and GCM errors at startup. They go to
`orb-manager-chrome.log` in the temp dir, and the hub's startup line names that
path.

Three switches cover the exceptions:

| Flag | Effect |
|---|---|
| `--no-window` | serve only and print the URL — the bench, SSH, and CI path |
| `--browser=browser` | old behaviour: a normal tab in the default browser |
| `--browser=/path/to/chrome` | name the binary instead of autodetecting |
| `--firmware=<file>` | flash a firmware bundle (`.zip`) or whole-flash image (`.bin`) instead of the one built into the binary |
| `--allow-foreign` | accept a firmware whose descriptor names a project other than gorb-os; with `--firmware` it applies to that file. The browser's flash modal always sends the flag, because its disk branch is cable-only |
| `--repo=<clone root>` | serve the Theme Editor from the live clone instead of the copy built in |
| `--addr=host:port` | bind somewhere other than `127.0.0.1:3779`; needs `--allow-remote` |
| `--allow-remote` | permit `--addr` to name a non-loopback host, which the hub otherwise refuses at startup |
| `--probe-cables=false` | never identify wired boards by itself, and never open a serial port unasked: no reset probe, no console `PING`, no serial re-read after a Wi-Fi update. Only a press reaches a lead (flash, console command, name, cable pair). On by default: the hub resets every board on an attributable USB lead and reads its bootloader, at start, on every re-plug, when a cached answer expires, and when a wired board stops answering its HTTP door. This is the only identification trigger there is — no card offers a button to force one — so turning it off means a board on a lead you cannot name. Replaces the button that was removed on 2026-10-19; `orbprobe -port=...` is the explicit path left. Asks the board's own `/api/v1/status` door first, so a wired board that answers on the LAN costs nothing; one reboot goes to each that does not |


Chromium only, deliberately: the Theme Editor is a Blink canvas app whose file
dialogs and `localStorage` asset store are exercised in Chrome, so the hub is
hosted in the same engine and an app's editor opens inside that window. No Chromium
on the host, or an unreadable profile directory, falls back to the default
browser and the hub still works as a plain web app.

The page opens on the fleet and nowhere else. One card per orb the hub has met:
the name it answers to, the address the hub remembers, the MAC underneath both,
the firmware it runs, and one status word — `connected`, `disconnected`, `asking`,
or `on cable (<tty>)` — the hub's own answer to "can I reach it right now". The
tile says nothing about WHICH reader taught the hub a fact: announce, status dial,
console banner and USB descriptor are the hub's accounting, and a card that
recited its provenance was the tile auditing itself instead of answering the
question. `fw` and `state` are folded from every answer that carries them — the
60 s announce, the ten-second liveness dial's status body, the free serial `PING`
(`cableproof.go`), a paid probe, and Adopt — and a remembered row wears the
last stamp the file holds at first paint, so no field waits out a channel nobody
uses. A board that loses power reads `disconnected` within one sweep: the dead
verdict outranks the cached announce, the row keeps its address as where it was
last seen, and the LAN claim returns when something answers again. A chip on a
lead is asked
what it is before it is judged: the hub sends one free `PING` down the cable,
and only a board that stays silent is no orb. A silent cable is
not a card — it is the **New Orb** button, which appears only while an
Espressif chip the hub cannot yet prove was ever an orb sits on some tty, and
asks for exactly two things: which cable, and a name. Both verdicts are the
hub's: each `/api/orbs` row carries `orb`, each `/api/ports` entry `orbSeen`,
and they are the same fact computed the same way, so a board is visible through
exactly one door. A row written by a cable sighting alone is not proof — the
roster creates it the moment a chip is attributed — so treating the row's
existence as the gate hid every board that had ever been plugged in, and a wiped
orb showed up nowhere at all. A board the page should not offer to Forget shows
no Forget; that verdict is the hub's, not the card's guess.

- **New Orb** — flash the built-in firmware onto a blank ESP32-S3 and name it.
  The hub always writes the whole `flasher_args.json` manifest and clears the
  NVS the way a board leaving the factory does: which halves to write is bench
  knowledge, and the app-only reflash lives on in `orbflash -mode app`. A
  successful flash runs the post-flash onboarding probe; the boot verdict the
  flash captured picks the branch (AP card vs. connected panel), and a finished
  board opens straight in its manage state. Progress is a bar; the raw ROM
  traffic sits collapsed one click below it. The bar is ONE bar for the WHOLE
  flash: the hub weights the plan by the image sizes it already knows and sends
  the running percentage (`pct`, of `bytes`), so a 4 MB app moves the bar and a
  12 kB otadata does not, and the line beside it reads `58% · 2/5`. The memory
  depth behind a percentage is in the bar's title rather than in a log line,
  because the panel is anchored to the bottom of the screen and every appended
  progress line pushed the bar itself upward. The panel's two status lines are
  separate elements (`*-op` for the percentage, `*-liveop` for the hub's
  seconds-elapsed report) and `ui_test.go` pins both ids: sharing one slot made
  the two writers alternate twice a second. The flash converges on the **join
  dialog**, which opens locked — a spinner and a sentence while the orb reboots,
  opens its AP, and runs its first scan — because an empty network picker before
  that phase was the dead form this replaced; Later is live the whole wait. The
  network list is the orb's own scan read over the cable, **Rescan** re-drives
  the firmware's serial `SCAN` verb at any point (the boot window can close
  before a slow scan finishes, and radios change), **Where is this orb?** takes a
  city from `web/cities.json`, typed coordinates, or the browser's location (there
  is no zone picker: the home location sets the zone), and every passphrase field
  carries a show/hide. Connect refuses without a location. Once the orb answers on
  the LAN, the page posts that point to `/api/v1/home` (`setJoinHome`) before the
  seed, so the seed's reboot brings the clock up on its own zone.

- **Add by IP…** — for the orb whose broadcasts the network swallows. The dialog
  dials the typed address once; only an orb answering `/api/v1/status` earns a
  fleet row and a bound grant, and a wrong typing costs one sentence inside the
  dialog. Cancel does nothing at all.

- **Update firmware** — on an orb's card, lit only when the hub's own compare
  says the bundle it carries is newer than that board's stamp (the same verdict
  colors the card on the fleet list). Over the LAN the hub POSTs its app image
  to the device's staging slot and reboots only after the device has validated
  it — a refused upload never touches the running image. On a cable the same
  bundle goes through the ROM instead, with a factory-reset box that stays
  unchecked.

- **Reset this orb → Firmware** — the full end of orb life this page offers. It is
  one checkbox inside the reset modal, beside **Settings**, and the modal is offered
  only when the orb is on a cable. Checking Firmware forces Settings along with it,
  because the base image re-provisions the board either way; the two boxes are not
  four states. The button press is the confirmation; the page asks for no typed word,
  though the hub's HTTP door still requires the payload word `LONELY`. The Forget
  dialog offers the same two acts under the same two names. The internal door is
  `/api/lonely` and the embedded base image is `lonely.bin`, neither of which the
  page shows. It writes the base image: the
  loaded firmware bundle's bootloader, partition table and initial otadata at
  their usual offsets, a small embedded app in the ota_0 slot, and — in the
  same ROM session, after the images land — a region erase of the NVS and
  storage partitions the bundle's own partition table declares, so the time
  zone, the name and every Wi-Fi credential go with the orb life. The app
  boots, wipes any owner settings it can still find at every start (so a board
  that lost its orb life by any door keeps nothing), shows a placeholder
  message and 8-ball on the panel, and holds its USB enumeration instead of
  boot-looping. The panel is
  repainted whole every 125 ms: 59 even bands, each composited black-plus-message-
  plus-ball and flushed once, never erased-then-drawn, the burst opened on the
  panel's TE pulse, and four band buffers in flight so a band costs the larger of
  wire and compose rather than their sum. Speed is declared in pixels per second —
  message 28/22, ball 62/46, giving a 3.5x2.8 px and a 7.8x5.8 px hop — half the
  per-tick velocities the first TE-locked build shipped with, which covered too
  much glass per refresh to read as a float. Six CO5300 rules hold that scheme, and
  dropping any of them shows on the glass rather than at compile time: pixels go
  out in wire order (the panel reads each one big-endian, so an unswapped 0x2104
  ball body arrives as 0x0421 green); every flush window is even on both axes and
  full width, because the panel clocks two pixels per cycle and programs
  CASET/RASET verbatim (odd windows shear the rows and leave a sprite's old pixels
  outside the window that meant to erase them); no band buffer is resubmitted
  before its trans-done ISR hands it back, and never more than four are outstanding;
  the whole panel is painted once while the display is still dark, so the GRAM a
  board powers on with never shows; the sweep opens on TE, because the panel scans
  GRAM on its own clock and a mid-scan write shows the message moved and the ball
  not yet, which is the flicker; and every refresh pays for the whole panel and
  advances motion by one fixed step, because a repaint-only-what-moved frame cost 2
  to 15 bands depending on where the sprites landed, and the hop rate varied with
  it. Measured on the panel 2026-10-15: TE toggles on GPIO13, and a refresh costs
  32 to 48 ms of the 125 ms interval, against 60 to 79 ms when one band buffer
  serialized every band behind its own 22 ms of wire. `lonely/test/run.sh` runs the
  shipped drawing code against a fake panel with a modelled ring and fails on the
  first violation, including a refresh that flushes other than 59 bands or a hop
  other than the fixed step. It speaks no orb protocol and announces nothing. On success the hub
  forgets the board completely (fleet row, name, address grant, port identity,
  on-disk state) and **marks the chip lonely**, because the cable sweep will
  re-read the same eFuse MAC off the lonely app's descriptor a moment later:
  while the mark stands the board shows no fleet row, the New Orb door reads it
  as a blank Espressif chip to adopt, and the port list labels it
  `left lonely`. The mark is cleared by evidence of orb life, never by
  time — an orb flash, a serial ack, an announcement. This is also the recovery
  path from a wiped board's flap — it needs no BOOT-button press, because
  entering download mode is the same auto-reset dance a flash uses. Rebuild the
  image with `lonely/build.sh` (ESP-IDF v5.4, run with bash). Rebuilding alone changes
  no running hub: `go:embed` freezes `lonely.bin` into the hub binary, so a fix needs a
  rebuilt `orb-manager` and a hub restart both. Measured on the bench 2026-10-15 — a
  lonely write from a hub older than the fix wrote the broken image and the same green
  ball came back up. `app_init: Compile time` on the board's own console is the one
  read that says which image actually landed.
- **No whole-chip erase on this hub.** The page and the HTTP surface offer
  lonely and nothing more destructive: a blank S3 retries its nonexistent
  image every boot, re-enumerating its USB port every few seconds, which reads
  as a bad cable and needs a BOOT-button press to stop. The ROM erase itself
  survives only in the headless CLI (`orbflash -mode wipe`, verified blank and
  all) for a bench script that means it.


### A reflashed board, and why the hub asks again at launch

A board that stopped running gorb-os keeps its identity cable. The serial a USB
descriptor offers *is* the eFuse base MAC, so it reads the same with gorb-os, with a
vendor demo, and with nothing on it, and the product id is whatever USB function the
running image exposes — which a stock Espressif CDC sample matches by accident. So the
host's claim that an orb sits on a lead survives any reflash, and every door that reads
that claim as fact keeps insisting: the row says `on cable`, Forget refuses, and the New
Orb picker refuses to offer the board.

Only a paid answer contradicts it, and the hub files one in exactly two places: a probe
the sweep runs, and a flash the hub itself completed. A free cable proof never does. The free read is a `PING` through an orb-console door, and that goes
unanswered by an orb that is provisioned-but-asleep, busy with an OTA, or wedged, so an
answer-free console is not evidence of anything.

A paid answer used to live only in memory, which made the fix feel broken: an explicit
probe correctly dropped the board off its cable, and restarting the hub brought the cable
badge back, because the only fact still on file was a MAC. The hub now refuses to
reason from that at all. At launch, before any door is allowed to trust a descriptor, it
asks every board on an attributable lead what it is running and files the answer
(`launchprobe.go`). The question is the reboot only when the cheaper one fails: a board
whose own `/api/v1/status` door answers as the MAC the host read off that lead is filed
from the payload, unrebooted, and the reset goes only to the boards that cannot answer
that way — see "A reboot is the last question" below.
A not-an-orb verdict is re-paid inside its own expiry window rather
than left to age out of `identityTTL` and silently hand the lead back to the guess, so
the same board cannot reappear on a cable half an hour after it stopped being one. It
never touches a lead it cannot attribute, a lead a flash holds, or a board it left alone
on purpose; pass `--probe-cables=false` to skip the whole sweep, the free console `PING`
with it, and nothing identifies a board any more except the CLI.

**Re-plugging always asks again.** Pulling a cable and putting it back voids whatever the
hub believed about that lead, including the TTL-exempt not-an-orb verdict, and the board is
re-identified within one sweep tick of going back in (five seconds). What the re-ask now
costs depends on the board: a wired orb that answers its `/api/v1/status` door as that MAC
is re-identified by the door, and only a board that answers nothing is re-identified by a
reset. The serial gate cannot
do this instead: it compares the chip on the lead against the chip a verdict was filed
about, so it fires when a *different* board arrives and quietly restores the old answer when
the *same* board returns. A departure is the operator saying "look again", and the board may
have been reflashed while it sat off the bench, which no cache and no MAC can reveal.
`portsGone` keys on the port and is computed only from a sweep that actually enumerated, so
a host whose sysfs read blips does not fake an unplug and throw a paid verdict away, and the
first sweep lays a baseline rather than reporting an empty bench as a departure.

**What does not count as an answer.** Three things the hub notices are not verdicts, and
each was a way for a healthy orb to lose its cable badge:

- a probe that never reached a chip — lock held elsewhere, budget expired, console wedged.
  Filed as `probe-failed` so the card can say why the port is unknown, and refused as
  evidence. It also may not overwrite a verdict an earlier success already earned;
- a cable proof, which is an overheard `PING`. It proves the board answers to an orb and is
  the evidence most likely to survive a botched reflash, so it never excuses the paid
  question;
- a negative verdict naming no MAC, which describes nobody.

A board reflashed outside the hub is corrected at the next re-plug, the next hub start, the
next sweep tick after its cached answer expires, or the next liveness dial that fails on a
board the hub can see sitting on a lead — whichever comes first. That last trigger is what
covers a reflash that never disturbs the cable: gorb-os owns `/api/v1/status`, firmware that
is not gorb-os does not answer it, and a wired board that stops answering is worth one
reboot to ask properly. Silence alone buys no claim, only the question; a board that was
merely blipping comes back as an orb and the flag is spent, so a loose network lead cannot
reboot a board on the dial clock. The
two verdicts expire differently, on purpose: a not-an-orb answer is trusted for
`contradictedReprobe` (ten minutes) and then re-asked, because nothing else in the hub would
ever give it up; an orb answer expires with `identityTTL` (thirty minutes) and is then
re-asked, since an answer too old to print is not an answer. What the hub will not do is
re-pay a *fresh* positive on a timer, which would reset a healthy orb for a version string
the free facts already corroborate.

### Identifying an orb

There is no button for this, and there has not been one since 2026-10-19. The hub asks on
its own: at launch, on every plug-in and re-plug, when a cached answer expires, and the
moment a board on a lead stops answering the HTTP door it used to answer. The card shows
what the last answer said and when it was paid for.

What the answer is, and why the read is worth a reboot: the ESP32-S3 ROM refuses `MEM_READ`
and `SPI_READ` with the `[1,5]` no-stub failure, so flash bytes — and the running app's
`esp_app_desc_t` with them — cannot be read over the lead at all. The 2nd-stage bootloader
prints that same descriptor on the console roughly 0.7 s after a cold boot, which is where
the version comes from. The hub has to restart the board to find out what it runs.

```
/dev/ttyACM1: gorb-os 8eb4bf0-dirty
  mac        44:bd:8d:78:26:18
  built      Oct 12 2026 01:58:41
  elf sha256 d5fd8bb9d
  idf        v5.4
  lan        192.168.2.34
```

**Why the button was deleted rather than kept for the odd case.** It was never a fallback
for the odd case; it was a way to step around the gate that protects the bench. The probe
pulses DTR/RTS to enter download mode, so an explicit port override resets whatever sits on
that wire, and the same reasoning that stops the sweep from touching an unattributable port
stops applying the moment a click or a POST can name one. The failure mode of the gate is a
board you cannot name; the failure mode of the button was rebooting a stranger's Arduino.

- A re-plug does the job the button used to do, and better. Unplugging and replugging is
  exactly the fresh-plug-in event the sweep re-probes, and a board cannot be reflashed and
  put back without being unplugged.
- A port the host cannot attribute is refused, not offered. If the host will not say the
  device behind a port is an Espressif chip — VID `0x303A`, read from the USB device path on
  Linux, Windows and macOS alike — then it is not an orb, the hub never claims it, and no
  door should pulse it. Attribution reads the hardware ID, not a driver's friendly name, so
  a Windows host is not blind here.
- **`--probe-cables=false`** means not wanting unattended resets. The hub then identifies
  nothing on its own and still offers no button, because that flag is a statement about
  unattended resets, not a request for a manual one.
- The explicit path that remains is `cmd/orbprobe`. It takes the port as an argument,
  prints the same verdict, and files nothing: naming a device on a command line is the
  operator taking responsibility for its reset, which is a heavier act than a button press
  and a better record of it.

A probe that reaches no chip is filed as a failure with its cause and shown on the card,
never as a not-an-orb verdict, so a stuck lock or a wedged board cannot cost an orb its
cable badge.

Two design facts worth knowing, both measured against live hardware rather than
assumed:

- **The ROM will not give up the version.** `MEM_READ` and `SPI_READ` (op
  `0x10`) both answer `[1,5]` on an ESP32-S3 without a RAM stub, so flash bytes —
  and therefore the running app's `esp_app_desc_t` — cannot be read over the
  ROM. The 2nd-stage bootloader prints that same descriptor on the console
  roughly 0.7 s after a cold boot, which is where the answer comes from.
- **So a probe costs a reboot.** The orb restarts, its screen blanks for a second
  or two, and it re-joins Wi-Fi. The hub probes one port at a time, caches the answer,
  and takes the same per-port lock a flash does, so a sweep can never share a wire with
  a write in progress. One thing
  IS automatic and is not a probe: an attributed orb peripheral whose board nothing
  else proves gets one `PING` down its own lead (`cableproof.go`). It opens no
  download mode, resets nothing, and is answered only by the app, so a blank chip and
  this hub's own lonely image stay silent; an answer files `isOrb` and the chip's
  state token, and never a firmware stamp. The port entry says so — `probed` stays
  false and `cableProof` is the true one — and the row is `consoleOrb`, which is
  enough for the fleet card and not enough to confirm a MAC. A chip that says nothing is
  re-asked after 20 s, three times — a board plugged seconds ago answers only once its app
  has started — and after five minutes once those are spent; a lead that empties loses its
  clock, so the next board to take it is asked rather than charged its predecessor's
  silence. A chip that answers is asked again about every ten minutes.
  The identity is invalidated by a flash of that port, so a
  re-probe reports the new firmware rather than repeating the old.
- **A reboot is the last question, not the first.** Before the sweep pulses a lead it asks
  the same question over the network: one `GET /api/v1/status` at the address the fleet
  already holds for the MAC the host read off that lead (`lanProof`). Only gorb-os serves
  that door, and the payload quotes the chip's own eFuse MAC, so a reply naming this
  board's MAC is the fact the reboot was going to buy, filed as `provenLan` at the price
  of one GET and with the display never blanking. It is filed unpaid, so the port entry
  keeps `probed` false and sets `lanProof`; the version, the address and the state token
  come from the payload, and `project`, `compileTime` and `elfSha256` stay absent because
  a door cannot quote them. Four cases still pay: a chip no row names, an address on the
  firmware's own unroutable `192.168.4.x`, a door that answers nothing, and a door that
  answers as somebody else's chip. The hub restarted against two wired, Wi-Fi-visible
  orbs on 2026-10-26 and reset neither.
  The cache is keyed on the **cable**, not the tty name: an answer records the USB
  serial the host could see behind the port when the probe ran, and it is only
  handed back while that serial is still what is in the socket. Unplug orb A from
  `/dev/ttyACM0`, plug in orb B, and the picker says "not identified" instead of
  going on asserting A's version — which matters because that label is a claim
  about the firmware an operator is about to overwrite. An answer also expires
  (`identityTTL`) and is dropped when its port disappears from the enumeration, so
  an orb that OTA'd or was reflashed elsewhere is not described forever by a reboot
  this hub paid hours ago. Boot verdicts are keyed by MAC for the same reason: two
  orbs flashed in a row each keep their own, where a single slot lost the first.

The MAC beside an *unprobed* port is free, by contrast: it comes from the USB
serial-number descriptor via sysfs (Linux) or SetupAPI (Windows), which for this
peripheral is the chip MAC. No port is opened and no control line is touched.

Only devices the host can attribute to the Espressif USB-JTAG peripheral
(`303a:1001`) may be probed. `EnterDownloadMode` toggles DTR/RTS, which would
reset an Arduino or an FTDI breakout sharing the bench, so a port whose device the
OS cannot name is refused with an explanation rather than reset on a guess.

### Newer or older

The card compares the firmware ready to flash against what the orb runs and says
`upgrade`, `downgrade`, `same`, or `same-version`, colouring a downgrade so it
cannot be mistaken for an upgrade. The order has three tiers. The **ELF digest**
decides first: identical bytes are `same` whatever either side claims. A parsed
**declared version** decides next — `v1.1.0` is an upgrade over `v1.0.0` and
`v1.0.0` is a downgrade from `v1.1.0` even when the older build carries the later
clock, which is the clock-skew decision the version scheme exists to kill. The
**build timestamp** is the fallback, used only when a side predates the scheme and
has no triple to order by: a git describe like `8eb4bf0` carries no ordering, so the
timestamp is the only fact left. Commit metadata and `-dirty` never decide order —
one release built at two commits or with a modified tree reports `same-version`, a
rebuild and not a release. Anything missing a usable stamp reports that it cannot
tell, rather than pushing a user to replace a working orb on no evidence. Uploading a
different bundle re-runs the comparison against every cached identity without probing
again. `firmware.ParseVersion` is the parser, in `internal/firmware/version.go`, and
it refuses anything that is not `v<MAJOR>.<MINOR>.<PATCH>[-<pre>]+<7 hex>[-dirty]` —
the legacy forms are refused, not half-parsed, so an unversioned orb stays legacy
rather than becoming a bogus 0.0.0 that orders below every release.
`/api/v1/firmware` and the identity rows carry the parsed form as a `semver` object
beside the raw string, so no front end parses semver.
`cmd/orbpack` refuses to ship a bundle whose stamp does not parse; `-force` overrides
that for a bench build, and a hand-loaded `.zip` is still accepted whatever it says,
so a deliberate downgrade stays possible.
- **Theme Editor** — an app's editor, served out of the app's own container at
  `/editor/<orb-ip>/<app>/` (D37), from the hub's library copy when its version stamp
  equals the installed one and from the orb's card otherwise. `/editor/hub/<app>/` is the
  same editor with no orb at all: the region inside the `.orbapp` the hub's own app library
  holds, the file this listing shows and `orb-manager extract-editors` unpacks, so a design
  downloaded from anywhere bakes a theme without waiting for a board that runs the app. The clock's
  editor is the watch composer, whose sources live in `apps/clock/editor/`. Since D43 the
  pieces every editor builds with are the hub's **OS theme runtime**, compiled in under
  `web/runtime/` and served at `/runtime/<name>@<version>/`: the dc-runtime
  (`support@1`), the theme builder (`baker@1`), React and ReactDOM (`react@18.3.1`),
  Babel (`babel@7.29.0`) and the font faces (`fonts@1`). An editor's `editor.json`
  names the ids it needs; the hub refuses, by name, an editor naming one it does not
  carry (an unversioned entry is an editor from before the runtime existed). The old
  hub-hosted `/composer/` is retired.
  The libraries normally come from `unpkg.com` and `fonts.googleapis.com`.
  `make vendor-runtime` commits local copies under `web/runtime/vendor/`, and an
  editor's own document points `support.js` at them through the `window.__resources`
  URL→local map it was built with (the clock region sets it at bake time), so the
  editor opens with no network at all. `support.js` itself is never edited.
  Each vendored file carries a sha256 and the SRI `support.js` demands, recorded in
  `MANIFEST.json`; `make vendor-check` re-verifies both and runs as part of
  `make check`, so a hand-edited React fails the build instead of blanking the page.
- **Manage** — the card a fleet tile opens: the tile is the door, so a press anywhere on
  it opens this, and only the tile's own Forget takes a press for itself.
  It dials that board's single address
  through the same-origin proxy for status, and the actions on the card — Update
  firmware (OTA, staged-then-verified), the cable flash when the board is on a
  lead, name, Wi-Fi join, and time zone — go through the hub's own routes or
  that same proxy. No subnet scan, no ARP table, and no address box: the page
  dials what it has learned, and the **Add by IP…** dialog is the one door for an
  address the hub has not heard announced.
  - **Theme card.** List the orb's SD themes, `Use` one, restore the built-in
    face, `Refresh from Orb`, remove one from the card (it asks first, in the
    hub's own modal — the firmware's delete is a plain unlink and there is no
    undo from here), `Compose new theme` in the app's own editor, and `Import a
    theme` to send a `.orbtheme` to the orb with a copy kept on the hub's shelf.
    A shelf theme that is not on this card reaches it through that row's
    `Install`, the same device door the import uses. Every one of these is a call
    to `internal/orbnet/themes.go`, the single module that dials the device theme
    API. A theme's identity is the `name` baked inside its container; the orb
    files it under `theme_id(name)` = `sha256(name)[:12]`, and that 12-hex `id`
    is the only handle `install` and `delete` accept, because the device has no
    route that takes a name. The card shows the name and sends the id. There is
    no name box on an upload: the name is already in the file, and the hub reads
    it out of the header to tell you where the theme will land.
  - **USB console (read-only).** Opens the port, forwards what the running app
    prints for a bounded window, closes. Nothing is written to the wire and the
    orb is not reset — this is `tools/cap.py` for someone with no Python and no
    clone. It registers as a port operation, so it refuses to share a cable with
    a flash, appears in `/api/ops`, and is cancellable.
  - **Remembered fleet.** The store is an address book with name tags: `{mac, ip, port,
    name}`. It exists so a launch can show and dial boards it already knows without
    waiting out a full announce interval (up to 60 s) for each to think of announcing,
    and so a remembered row reads "Hall" at first paint instead of a MAC the operator
    cannot pronounce. The board still owns its name, and the hub page now shows it
    instead of editing it: a tile's title is the name, the tile carries no field for
    it, and the rename doors
    are the orb's own network page (`POST /api/v1/name`) and the serial `NAME` verb
    over the cable — the flash-time naming inside New Orb still writes through,
    because a board is born needing a word. The hub
    stores the word it read back as a cache, and every status read corrects or clears
    the copy; a board the hub just factory-reset reads **The Orb** on the card until
    its next owner renames it. There is no room or location field: a word the hub kept about where a
    board sits could disagree with the board, so the book stores the address it was last
    reachable at and the name the board last reported, plus the last fw stamp and
    state token any answer carried — the remembered row wears them at first paint.
    The manage card's headline follows the same rule and arrives late: a board opened
    straight from a flash has no remembered row to read a name off, so the headline
    wears its MAC until the first `/api/v1/status` answers, and that reply repaints
    it (`paintOrbHead` in `web/app.js`, the only writer of the line). Opening one
    after a flash-and-join passes the name the join was given, so the wait is one
    paint rather than one round trip.
    A restored address reads `asking` on the tile until the startup dial answers,
    and becomes clickable once that dial or a real announce says it
    answers. A board the hub knows only from a cable is not remembered at all: an entry
    with no address cannot be dialed, so the row lives on the cable tier while the lead
    is in and disappears from the list on the sweep after it is not — and its address is
    re-dialed the instant a departed cable leaves the bench, because the unplug alone
    does not say the board left the LAN. Every board the hub can see is already in the
    list — a browse reply, an announcement, a cable enumeration or a restored address —
    so there is no **Remember** button and nothing to press to add one. Two live boards
    may not answer to one name — the hub refuses the second and says which MAC already
    holds it — because an orb the operator cannot name apart is an orb a later credential
    would be pointed at the wrong device for. The instance name is derived from the low
    three bytes of the MAC, so two boards really can derive the same one; such rows are
    marked `shared` rather than left to look identical. **Forget** is the only removal,
    and it is armed the minute a board is gone: the hub gates it on the board being
    unreachable by every route it checks — not on a cable the current sweep attributes to
    that MAC, not announcing inside the last minute (the clock is the time the browser
    last HEARD a packet, never the time a card rebuild re-folded its cache — a clock the
    hub winds itself is a gate that never opens), and no fresh verdict of alive at the
    address the row still holds. The first clause reads the USB descriptor, and the
    descriptor lies in exactly one case: a board reflashed with firmware that is not
    gorb-os keeps its eFuse MAC and often its product id, so it still presents as an orb
    on a lead forever. A paid verdict to the contrary — an Identify that read a foreign
    bootloader banner, or a flash that wrote an image the hub marked foreign — therefore
    overrides the sighting: the row keeps its name, its address and its card, loses the
    cable badge, and the plain Forget arms. The port and its MAC stay on the Onboard
    picker, labelled with the project that is actually on the chip, so the same lead that
    got it out of gorb-os is the lead that puts it back. A PING that got no answer is NOT
    such a verdict, because silence is also what an asleep, boot-looping or
    downloader-resident orb produces, and reading it as "not an orb" would strip the
    cable off a healthy board.
    That verdict is re-priced by a bounded concurrent sweep
    every ten seconds over every remembered address, once at launch and again the second
    a cable goes quiet — so a board unplugged everywhere has an armed button at 60 s,
    not at the browser's expiry plus a grace. A row whose address has no verdict yet is
    refused with "the hub is asking": a render never dials, the door re-asks the gate
    synchronously when pressed, and a page that ignores the disabled button still gets a
    refusal. A board the hub can reach re-creates its own row, so a Forget on one is a
    button that appears to do nothing, and a dead button prints its reason on the row
    rather than hiding it in a tooltip. The page enables the button only on a literal
    `forgettable: true`: an absent field is a hub that did not answer, and is read as a
    refusal. Dropping a board revokes the address it held, unless another live board
    still claims that address. A live board the gate refuses is not left with a dead
    button: the same annotation carries `liveForget: true` plus `livePort` — the lead
    the hub can act on — and the button opens the **forget dialog** with the two real
    endings, offered in this order. *Reset settings* sends the serial `RESET ALL`
    (the same `/api/orb/cmd` door): the
    firmware stays, the owner data goes, the board reboots as its own open provisioning
    AP so you can reconfigure its Wi-Fi, time zone and name, and the hub renames its
    card **The Orb** on the ack
    — a store-side default only, until the next owner's word replaces it. *Erase
    flash completely* writes the base image over that lead (the same
    internal `/api/lonely` door and payload word): the board stops being an orb, every
    setting on it goes, and the row ends with the internal lonely mark keeping it off
    the fleet. A live board
    with no lead shows the refusal instead of dead buttons: the hub commands cables,
    not the air. The gate lives in `liveness.go`.
  - **Remembered orb.** The address the hub last had an orb at — learned over
    USB or typed in — comes back on the next launch with the MAC it was committed for
    and the last name read off the board, so the address is typed once rather than every
    session and the remembered row reads by name before anything is dialed. It lives in
    `state.json` under the OS config dir (mode 0600, beside the app-window profile) and
    holds **addresses, MAC bindings and cached names** — the address book and the
    grants, nothing else: no launch token, no Wi-Fi passphrase, no SSID, because the orb
    owns the passphrase (`orb_net.c` keeps it in NVS) and a second copy in a config dir
    is a second place it leaks. A corrupt file reads as "nothing remembered", never as a
    dial list; only IPv4 literals are accepted into it and entries with no address are
    dropped at load, so a hostname cannot make the hub resolve something and a cable-only
    board never resurfaces as a phantom row; a version 1 or 2 file still loads (its name
    re-enters as the cache, its rooms, sockets and cable claims are read and dropped, its
    grants come back unbound, and the next save rewrites the smaller shape). SA1 took out the
    one word G3 had added, the installation id: the hub has no account to name itself to and no
    call to send it on, so the file holds addresses, bindings and names as it always mostly did.
    An older hub wrote the key, and removal rewrites nobody's config dir — a file that still
    carries it loads with the key ignored and the rest of the file intact, and the next save the
    hub drives drops it for good.

## Headless flasher

`orbflash` drives the identical `esprom.Session` without the web UI, for scripted
bench use. It flashes the same embedded bundle, so it needs no build dir either:

```
make orbflash
./bin/orbflash -mode full -port /dev/ttyACM0                    # whole manifest
./bin/orbflash -mode app  -port /dev/ttyACM0 -mac 44:bd:8d:60:80:88
./bin/orbflash -mode full -port /dev/ttyACM0 -firmware ./some-bundle.zip
./bin/orbflash -mode wipe -port /dev/ttyACM0   # erase the whole chip to blank, then verify the digest
./bin/orbflash -mode md5  -port /dev/ttyACM0   # read-only: the digest the flash holds now
```

`-mode wipe` is the same `esprom.Wipe` the hub used to serve at `/api/wipe`
(before the page settled on lonely as its only end of orb life): it
writes nothing, so it needs no bundle and works on a bench with no firmware
loaded. It ends by asking the ROM to hash the whole chip and refuses to report
success unless the digest is the one an erased flash must have. Takes a couple of
minutes with nothing printed during it, so on this bench it must run detached.
`-mode md5` answers the same question without touching anything — the way to tell
a blank board from a running one over the cable, with no mDNS or HTTP involved.

The default `-mode probe` only enters download mode, syncs, reads the chip id and
eFuse MAC, then hard-resets back to the app. `-mac` applies the eFuse gate even
headless; a mismatch aborts before erasing.

## Headless commands

Two commands the release pull runs (design §6.1, ruling 15), so the shelf is unpacked with
the hub's own readers instead of a second implementation of the container
format in TypeScript. Both run before any flag is parsed, before the log file, the instance
lock and the port, so they work while a hub is serving on the same machine.

```
orb-manager extract-editors <dir of .orbapp files | file.orbapp> <out dir>
orb-manager export-runtime <out dir>
```

`extract-editors` writes `<out>/<slug>/` for every container whose editor this hub would
serve, plus `<out>/editors.json` (`format`, `hub`, `runtime`, `apps`): one row per input
file, each with status `ok` / `skipped` / `no-editor` / `unreadable`, a reason for anything
but `ok`, and the file list — name, bytes, sha256 — a site publishes beside them.
`export-runtime` writes `<out>/<id>/` for every runtime id this binary carries, with the
same bytes and cache rules the dial gets, plus `<out>/runtime.json` (`format`, `hub`,
`ids`). Both write into a fresh `<out>` only (files 0o644, folders 0o755, one app's tree
renamed into place when complete) and every write is confined to it, so a member named
`../x` costs a row and not a file elsewhere. Exit 0 is a completed run (rows may still be
skipped), 1 an input or output problem, 2 wrong usage; stdout is one line per app or id and
everything else goes to stderr prefixed `orb-manager: `.

`make web` (here) or `make web` (root) packs both outputs into the release's web file,
`bin/web/orb-web-<version>.tar.gz`: `runtime/` from `export-runtime`, `apps/` with every
shelf `.orbapp`, `contract/` with the editor API fixtures, and `version.txt` — reproducible,
so the sha256 names the file and not the minute it was packed (`packaging/orb-web.sh`).
`make check-web` unpacks it, runs `extract-editors` over it and opens every editor it finds
in headless Chromium against a stub hub (`web/runtime/_selftest/editors-smoke.js`): no
throw, no 404, the host the runtime was told to see, and no hub route reached from a web
host. It needs a browser, so it is not part of `make check`.

## Endpoints

| Route | Purpose |
|---|---|
| `GET  /api/status` | platform, hub stamp, firmware version and source |
| `GET  /api/ports`  | ports as `{"ports":[{port,attributed,hint,usbMac?,probed,cableProof?,orbState?,...}],"count":N}`, with each cached identity inlined. `probed` means a reboot was paid for; `cableProof` means the chip answered the hub's own free `PING` and nothing else is known about it |
| `POST /api/ports/probe` | identify one named port — reboots the orb; explicit, never implicit. The answer carries `name` when the board announced one on its boot banner, and the hub folds it into the row (the only name read available to a board with no address) |
| `GET  /api/build`  | the active firmware: source, version, sha256, its resolved image list, and `merged` — whether it is one whole-flash image with no app slot to push |
| `POST /api/firmware` | upload a firmware (multipart field `firmware`) — a `.zip` bundle or a `.bin` whole-flash image; validates it, then makes it active. Add `allow_foreign=1` to accept a file whose descriptor names another project — the modal always sends it, since its disk branch is cable-only, and the flag is what a scripted caller must set. Add `probe=1` to validate and report without adopting. A refusal that a flag could answer carries `overridable: true`, plus `foreign_project` or `verdict` |
| `POST /api/firmware/reset` | return to the firmware compiled into the binary |
| `POST /api/flash`  | flash the selected port, streamed as newline-delimited JSON events. A `name` in the request goes to the chip over the serial `NAME` door **and** into the fleet row on the ack — a name that reached only the chip left the row nameless, and a nameless cable-only row is no evidence of orb life, so the port stayed offered to New Orb after the board had been set up |
| `POST /api/lonely` | `{"port","confirm":"LONELY"}` — write the lonely image (the bundle's bootloader, partition table and initial otadata, plus the embedded app at `0x20000`) and **erase the NVS and storage regions** the bundle's partition table declares, NDJSON like `/api/flash`. The board stops being an orb, boots, wipes its own settings at every start, and waits. `confirm` must be exactly `LONELY`. On success the hub drops every trace of the board — port identity, boot verdict, chip gate, fleet row with its name, address grant unless another live board claims it — and marks the chip lonely so the cable descriptor cannot rebuild the row. Marks are keyed on the store's canonical MAC digits inside the set, whatever spelling a caller arrives with — the flash reports the eFuse read colon-separated, exactly as the USB descriptor prints it, and a set keyed on the caller's spelling suppressed nothing while the port list still called the chip lonely. The mark clears on orb evidence of any origin: this hub's flash, a serial ack, an announcement, a console probe that answered as an orb, or a status poll that returned the board's own name; persisted in the state file, and an older file's colon spelling still restores as the same mark. There is no `/api/wipe`: a whole-chip erase is not offered by this hub, in the page or in the surface — it lives only in `orbflash -mode wipe`. Since v1.9.2 this door is the hub's **only** erase door by ruling, not by absence: `erase_guards_test.go` walks the route table and fails any future `wipe`/`erase`/`blank` path that is not this one, and it pins the embedded `lonely.bin` to its staged sha256 — a stale pin is the staleness tripwire (rebuild with `lonely/build.sh` and move the pin in the same commit) |
| `POST /api/flash/cancel` | `{"port"}` — ask the flash on that port to stop. It ends at the next 1 KB block boundary, never mid-block, and leaves the orb in its bootloader rather than running a partial image |
| `GET  /api/ops`    | the port operations live now: `{"ops":[{port,asked,kind,started,seconds}]}`, where kind is `flash`, `wipe`, `lonely`, `console`, `provision` or `identify` |
| `POST /api/watch`  | post-flash onboarding probe: boot verdict, then confirm the USB-learned IP, NDJSON |
| `POST /api/provision` | wired (serial) provisioning round-trip: boot scan + one PROV line + PROV-ACK, NDJSON |
| `POST /api/orb/cmd` | one always-on serial console verb over a port (`ping` `name` `scan` `prov` `mode` `reset`), NDJSON; `name` is written to the board and the card re-reads it; the store keeps no copy. A `ping` ack is evidence and is filed as such: it clears the lonely mark, records the sighting, and files the cable identity the fleet row reads (`consoleOrb`) |
| `GET/POST /orb/<ip>/api/v1/...` | same-origin proxy to an orb's device API, gated on a learned address and the device route allowlist |
| `POST /api/orb/allow` | `{"ip", "mac"?}` — register the address the operator just committed to, which is what lets `/orb/` dial it; the optional MAC is the board the grant is then cross-locked to |
| `POST /api/orb/add` | `{"ip"}` — the Add-by-IP dialog's door: dial one address, and only an orb answering its own status adopts it (bound grant plus fleet row); a no-answer gets a refusal and changes nothing; token-guarded |
| `POST /api/orb/update` | `{"ip"}` — the OTA door: the hub's app image into the device's staging slot, then the reboot, gated on a decided upgrade; replies `{from, to, verdict, rebooting}`; token-guarded |
| `GET  /api/fleet` | the address book — each row's `{mac, ip, port}` and cached name, plus this frame's device-reported instance, firmware and shared/contended flags, and the learned addresses with whether each is bound |
| `POST /api/fleet/set` | `{"mac", "name"}` — name a board the hub has actually met by writing to the board itself; the read-back word is cached in the store on success; token-guarded, and refuses a second live claim on a taken name |
| `POST /api/fleet/forget` | `{"mac"}` — drop a board and revoke the address it held; token-guarded, and refused with a reason when the hub can still reach the board (on a cable now, announcing within the announce grace, or answering at its remembered address) |
| `POST /api/orb/forget` | `{"ip"}` — drop an address from the dialable set without restarting the hub |
| `GET  /api/orb/known` | the remembered address, the learned set, and where the state file lives |
| `POST /api/theme/list` | `{"ip"}` — the orb's SD themes plus card state, mount, active face, and the last refused install. Each row carries the `name` and the `id` the orb derived from it |
| `POST /api/theme/install` | `{"ip","id"}` — queue an install by the 12-hex id `list` returned; the device reboots itself when the copy verifies |
| `POST /api/theme/default` | `{"ip"}` — restore the built-in face |
| `POST /api/theme/delete` | `{"ip","id"}` — remove a theme from the card by id (the UI confirms first) |
| `POST /api/theme/rescan` | `{"ip"}` — re-read the card without rebooting |
| `POST /api/theme/upload` | `?ip[&overwrite=1]`, body = the raw `.orbtheme` — push a theme; never written to the hub's disk. No name: the orb files it under the name inside the container, and `overwrite` is the answer to the 409 it raises when a different theme already holds that name |
| `POST /api/console` | `{"port","secs"}` — NDJSON of what the running app prints; read-only, and a port operation |

Every route above that CHANGES something (`/api/flash`, `/api/flash/cancel`,
`/api/provision`, `/api/watch`, `/api/ports/probe`, `/api/firmware`,
`/api/firmware/reset`, `/api/orb/allow`, and all of `/orb/`) also demands this
launch's token and a same-origin presentation; see Safety model. The read routes
(`/api/status`, `/api/ports`, `/api/build`, `/api/ops`) stay open, because the page
polls them and a GET cannot change an orb.

Every route wraps its payload in `{ok,data}`. The port list sits under
`data.ports`, not as a bare array, because `app.js` destructures that field. The
firmware panel reads `data.present`, `data.images`, `data.source`, `data.version`,
`data.project` and `data.sha256` — `images` as `[{offset,name,bytes}]`, empty
rather than null when the manifest lists nothing, because the UI takes `.length`
on it. A rejected upload answers `{ok:false,error}` and leaves the built-in
firmware active: picking the wrong file cannot disable the Flash button. Two tests in `api_test.go` read
those field names off `app.js` and fail if a handler stops sending them, which is
how the port picker's blank dropdown got through once.

`/api/flash` streams `{"log":...}`, `{"progress":{...}}`, `{"mac":"..."}`
(eFuse MAC, emitted as soon as the ROM answers), `{"done":...}`, and
`{"error":...}` lines; the UI's `streamFlash` parses them into the log and bar.
While a flash runs, the card shows what `/api/ops` says is live on that cable and
reveals a Cancel button that posts `/api/flash/cancel`.

**Nothing here is uncancellable, and no cancellation corrupts a flash.** Every
flash, provision and identify runs under a context seeded from its own HTTP
request, so closing the panel is a cancellation, and `esprom` checks that context
in the packet-read loop and between flash blocks. It never checks *inside* a
block: the ROM takes a whole 1 KB block or rejects it, so stopping at a boundary
leaves a flash the next full flash overwrites cleanly, while stopping mid-block
would leave the ROM waiting for data that never arrives. A cancelled session does
not reset the chip — it stays in the bootloader, and the stream says so instead of
reporting a timeout. Quitting is the same story, split by what the wire carries:
closing the app window or pressing Ctrl-C cancels live reads and round-trips
(identify, cmd, console, theme) at once — none can half-write a board — and gives a
wedged one only `quietQuitBudget` (10 s) to walk out before the hub quits over it.
Only kinds that write flash (flash, lonely, wipe, provision) are sheltered, and for
up to `opQuitBudget`, because `http.Server.Shutdown` waits only 3 s and main
returning then ends the process mid-write, which is exactly how an orb is left
half-flashed. (The first hub sheltered every kind for the full five minutes, and a
stalled PING that ignores its context — the serial driver stuck below it — made the
hub look unquittable; bench, 2026-10-26.) A
second Ctrl-C cancels the live operations and quits. Two cables may be busy at
once: the operation registry is keyed by canonical port path, replacing the
process-wide `flashing` flag that used to make an idle orb wait for an unrelated
one. `POST /api/flash/cancel` and `GET /api/ops` are that registry's face.
When the flash holds the port across its own reset it also streams the boot
console as `{"log":"console: ..."}` lines and records a boot verdict keyed by
that MAC: the firmware's one-shot `no stored network — provisioning AP
"orb-XXXX"` banner, or its association banner. This is the only reliable capture
point — USB-Serial-JTAG has no EN wire, so a running app ignores a later RTS
pulse, and IDF drops console output whenever no host holds the port.
`/api/watch` takes the same `{"port","mac"}` pair back and consumes that verdict:
it ends with one `{"result":...}` line — `mode:"ap"` naming the open provisioning
AP a never-provisioned orb raised (and, as `networks`, the boot-scan list the
flash read off the console), `mode:"lan"` with the IP the orb announced on its own
console, or `mode:"no_ip"` when the orb joined but never printed an address the
hub could read. The LAN case dials exactly the one address it learned over USB (or
was handed as `{"ip":...}` after a serial provision) and confirms it answers on
`/api/v1/status`; it never consults the neighbour table or sweeps a range. Pass
`"skip_ap":true` to jump straight to that confirm — used after a serial provision,
where the AP verdict is already spent and the orb is joining. Pass nothing falsy and
explicitly, never a value that happens to be truthy: on 2026-10-15 the New Orb flash
path passed the orb's NAME into that positional slot, so every fresh flash skipped
Phase A, answered `mode:"no_ip"`, and showed an empty picker — "the scan produced
nothing, it came up with nothing". `TestJoinDialogIsNeverOpenedWithANameInTheSkipFlag`
in `ui_test.go` pins the call sites. Phase B also streams `{"log":...}` progress lines
while it polls, because it can hold a spinner-only dialog for the whole budget; a wait
that says nothing is indistinguishable from a hang.

## Provisioning: two doors

An unprovisioned orb (empty `storage` NVS) opens an open provisioning SoftAP and
waits. Two independent ways lead in; both end in the same firmware
persist-then-join path, and neither erases the shared `storage` partition, so the
`orb.settings` (theme) and `orb.idle` (dim) namespaces survive either door.

1. **The AP/HTTP door (phone).** Join the orb's `orb-XXXX` AP from a phone or a
   laptop on that network and use the on-device config page. The hub can drive
   the same pair — `GET /api/v1/wifi/scan` + `POST /api/v1/wifi/join` — through
   the proxy when it can reach the AP.
2. **The serial door (wired, `/api/provision`).** For a hub that is *only* cabled
   to the orb and has no route to `192.168.4.1`. On first boot the firmware runs
   a scan and logs each result as a `PROVSCAN` console line (surfaced through the
   boot verdict → `/api/watch` → the UI's picker), then blocks on the
   USB-Serial-JTAG console's stdin for one line:
   `PROV <hex-ssid> <hex-pass>` (`-` = empty; fields are hex so an SSID with
   spaces or punctuation can never be truncated; a third field is refused with
   `PROV-NAK fields`, because the zone follows the home location). The line MUST end in
   CRLF, not a bare `\n` — the USB-Serial-JTAG console's cooked-mode `fgets` only
   returns a line on a CR, which is why a terminal's Enter works but an
   LF-only writer silently never gets a `PROV-ACK`. The firmware decodes
   it and writes its **own** `ssid`/`pass` NVS keys once a lease proves them, then joins — so the
   flasher and the ROM are never involved in the credential write. The UI's
   "Provision over USB" button calls `POST /api/provision {"port","ssid","pass"}`,
   which reboots the orb into its app on the held port, reads the scan, writes the
   PROV line, and confirms the firmware's `PROV-ACK`. It then keeps the console
   open for a few more seconds to catch the firmware's post-DHCP banner
   (`associated: config page at http://<IP>/`), so the orb's LAN address comes
   back over the same USB lead — `/api/provision` returns it as `result.ip` and
   `/api/watch` dials that one address to confirm it, with no ARP or sweep.

Caveat, stated plainly: the serial door sends the passphrase over the wire in hex
— obfuscated, not encrypted. That is acceptable only because it runs over the
user's own USB lead to a physically-adjacent device. It is not
a path for a remote or shared link; use the AP/HTTP door there.

The serial door is no longer limited to an unprovisioned orb. `orb_net.c` runs the
console reader for the whole life of the app, on every boot and in every state, and
accepts six verbs, each replying with an `-ACK`/`-NAK` line the hub can key on:

| verb | what it does |
|---|---|
| `PROV <hex-ssid> <hex-pass>` | join a network — the first-boot credential line, and now also the reconfigure line for a station orb (refused while AP-isolated) |
| `NAME <hex-name>` | set the orb's own name, through the same validating door `POST /api/v1/name` uses |
| `SCAN` | arm a scan and mirror the results to the console as `PROVSCAN` lines — the network list, without joining the orb's AP. It posts the firmware's **armed** scan (`NET_CMD_SCAN_BOOT`), not the bare one: `scan_collect()` frees the driver's AP list and prints nothing unless the state is `SCAN_SCANNING`, and `scan_begin()` does not set that state — it expects its caller to have armed it. A `SCAN` that posted the bare command therefore ran a real radio scan, discarded every result at the done event, and never printed the `PROVSCAN-END` the hub waits for; the hub re-pushed for its whole budget and reported no ack. `scancmd_test.go` pins the post, because the wrong call reads as the tidier one |
| `MODE <hex-ap\|hex-sta>` | switch the persistent reachability mode and reboot: `ap` = isolated (own AP + page only, never associates), `sta` = rejoin Wi-Fi. `POST /api/v1/wifi/mode {"mode":"ap\|"sta"}` is the same door over HTTP, and the page's only exit from an isolation the page can also enter — an isolated orb is reachable at exactly one address, its own `192.168.4.1`, so a one-way mode would be a trap |
| `RESET ALL` | factory-reset, the whole device: erase **both** NVS partitions and reboot as if freshly flashed. The literal `ALL` guard is required and it is the scope — credentials, tz, name and mode go, and so do the theme choice, the app grants and enables, every per-app setting, the fault ledger and the idle-dim timeout, plus esp_wifi's own copy of the passphrase in `nvs.net80211` (a reset that left the driver's copy behind would leave a passphrase on a board that is changing hands). Same two partitions the flash-time `wipe` target (`nvs` + `storage`) — the runtime door and the wired-flash door now mean the same thing. Answers `RESET-ACK`. Since 2026-10-27 the serial door does not run the erase itself: the verb lands on the radio task, whose 3 KB stack cannot hold a double `nvs_flash_erase`, so it sets an RTC-held intent, acks, and reboots, and `orb_net_apply_pending_factory_reset()` runs the wipe at the top of that boot, where an 8 KB stack is cheap. The ack is therefore a promise the next boot is equipped to keep; an incomplete wipe is reported there, on the console, rather than as `RESET-PART` on this door. On a **clean** wipe the reset writes the default name **The Orb** into the fresh `storage` NVS (`net_factory_reset`), so the board comes back introduced rather than silent — status, the page, the serial read and the hub's next poll all carry that one word until the next owner's `NAME` replaces it or clears it; the hub's ack write-back puts the same word on the card immediately, before the board can answer a poll. Not erased: installed app *blobs* (they resolve from the `apps` partition headers, so they come back present but unarmed and defaulted) and the firmware itself. The HTTP twin is `POST /api/v1/factory?confirm=ALL`, which runs the same `net_factory_reset()` inline on the httpd task; `POST /api/v1/reset` is a different thing — it reboots into provisioning and keeps the config |
| `PING` | report the orb's own state and running version: `ORB-PING b fw=v1.2.3+abc` — state `b` (unconfigured), `c-ap` or `c-sta`, and the same `esp_app_desc_t` version `/api/v1/status` carries. A board on firmware older than the stamp answers with the bare state token and the hub folds that as no news about the version rather than as no version |

A board boots with one `GorbOS-STATE <b|c-ap|c-sta>` line so the hub can classify it
without a reboot-probe. State (a) — a bare ESP32-S3 with no gorb-os — is the absence of
that line on a chip that answers the ROM, which is what `ProbeOrb` already reports as
"an ESP32-S3 at …, but no gorb-os firmware booted".

Silence between a pushed verb and its ack used to be the whole verdict — and silence is
a lie when the board answered by crashing. Since the 2026-10-27 bench (every `PROV` with
a timezone rebooted the board on an NVS write from a PSRAM-stack task, and both the hub
and `serprov` could only say "no ack" while the console streamed the abort), the serial
drivers watch the stream for IDF's own panic voices — `assert failed:`, `Guru Meditation`,
`abort() was called`, `Kernel panic`, and the ROM's `rst:0x` boot banner after the push —
and report the first such line as `crash` on the result (and in the error text of a
failed command). A crash ends the re-push cycle early: a board that died on the command
is not waiting for it to be repeated, and one fewer push is one fewer blip on the bench.
`provision.go` turns a crashed provisioning into a sentence that names the firmware as
the suspect instead of the passphrase. Markers seen after an ack are the commanded
reboot doing its job (`MODE`, `RESET`) and never read as a crash.

A *named* board follows it with one `GorbOS-NAME <name>` line, and that line is the
door's read half. `NAME` writes a name and no verb reads one back, so a station board
on a lead with no lease was unreadable: the hub could not dial it, and a hub that had
never seen it online showed a blank card for a board somebody had already named. The
name rides raw to end of line, the way `PROVSCAN` prints an SSID, because a name may
contain a space. An unnamed board prints nothing at all, which the hub reads as *no
news* rather than as a cleared name — guessing cleared would wipe the cached name of
every board still running firmware that prints no such line. `/api/ports/probe` folds
the word into the row, as does a flash whose boot window caught the line and whose
dialog typed no name of its own; `esprom.ParseOrbName` is the parse and `foldBootName`
the write, which updates a row the hub already holds and never creates one. The pair is
pinned from both ends by `bootname_test.go`, which renders the firmware's own format
string and feeds the result to the parse.

`POST /api/orb/cmd {"port","command","operand"|"ssid/pass/tz"}` drives one such verb
over a port, streaming the console as NDJSON like `/api/provision` does, and lands a
name that the orb acknowledged into the fleet store. `handleFleetSet` now uses it too:
naming a cable-only board goes down that cable instead of being refused.

The proxy only forwards the `/api/v1/` namespace to a bare IPv4 literal, so it
cannot become an open proxy or a path-traversal foothold.

## Layout

```
main.go              flag parsing, embeds web/, routes, app-window wiring, run log
window.go            app-window mode: Chromium discovery, --app launch, window-lifetime shutdown
scripts/orb_cdp.py   the DevTools client behind `make cdp` / `make reload`: reach the live window as the page
window_devtools.go   DevTools page-target watch: shutdown follows the window through Chrome's single-instance hand-off
api.go               the /api/* JSON handlers (status, ports)
firmware.go          the active firmware bundle, its upload/reset handlers, and the firmware panel payload
identity.go          port identity: the probe cache, /api/ports and /api/ports/probe, the newer/older verdict
flash.go             POST /api/flash: port lock + NDJSON stream + boot verdict (with USB lease)
watch.go             POST /api/watch: boot verdict + confirm the USB-learned orb IP
provision.go         POST /api/provision: wired (serial) provisioning round-trip
theme.go             POST /api/theme/*: the Manage card's theme surface, gated on a learned address and a legal theme id
console.go           POST /api/console: read-only USB console, registered as a port operation
state.go             remembered orbs (state.json under the OS config dir: addresses, MAC bindings, cached names, and the lonely set; an address is the whole qualification for a row)
fleet.go             the fleet surface: mayDial's cross-lock, the browse fold, GET /api/fleet, POST /api/fleet/{set,forget}
adopt.go             the typed-address door and the OTA door: POST /api/orb/{add,update} — verify-by-dial before any row, stage-then-reboot before any swap
wipe.go              the forget-everywhere a firmware-ending leaves behind (identity, verdict, chip read, row, grants, state) — the erase door itself is CLI-only now
lonely.go            POST /api/lonely: the lonely image write, its NVS-region erase, and the mark that keeps the ended board off the fleet
lonelyset.go         the lonely marks: evidence-cleared, state-persisted, the reason a lonely board reads as a blank to adopt
roster.go            the one-list merge: TTL-cached USB sweep behind a seam, MAC-joined LAN+cable rows, plug-change digest
cableproof.go        the free cable read: one PING per unproven attributed port, on the sweep's tick, filed as a cable identity and never as a probe
liveness.go          the Forget gate: cached per-address liveness verdicts, the background sweeper that fills them,
                     and the one rule the card and the forget door both call
ops.go               the per-port operation registry, /api/ops and /api/flash/cancel
security.go          the launch token, the origin check, the learned-address set, the device route allowlist
proxy.go             same-origin /orb/<ip>/api/v1/... device-API proxy
discover.go          the mDNS listener: candidate list, GET /api/orbs (merged by roster.go),
                     the pushed GET /api/orbs/stream, and the upkeep tick.
                     It listens and lists; a listing never dials and never grants, and
                     internal/orbmdns cannot import an HTTP client to make it otherwise
runtime.go           the OS theme runtime at /runtime/<id>/ (dc-runtime, theme builder,
                     vendored React/Babel/fonts) and the editor-runtime check (D43 §9)
library.go           the app and theme library (S6): the directory ladder, GET /api/library,
                     import, and POST /api/library/restore
seed.go              the compiled-in shelf: seeds the user library on first run, with a
                     ledger so a deleted file never respawns and an edited one is never touched
installflow.go       the library install: shelf apps and the default theme pushed onto a dial
editor.go            an app's editor, out of its container or the hub's library copy (D37 §5.3)
editororigin.go      the second listener: one <app>.localhost origin per app, its token, its
                     route list, and the per-app scope every editor API call is weighed against
seedverify.go        the end of a provisioning run: did the join land, did the seed install
cleanslate.go        the first-flash clean slate (factory NVS)
diskcache.go         bytes an orb already paid to send (previews), kept on disk
instance.go          one hub per operator: a second launch hands off to the first
launchprobe.go       telling an orb from a board that used to be one, at launch
orbcmd.go            one serial-command round trip, budgeted
log_gui_windows.go   the windowsgui build's log redirect to %TEMP%\orb-manager.log
packaging/           per-OS release packaging: dist.sh stage/pack, the .app bundle, the Linux
                     installer and udev rule, per-OS README.txt, THIRD_PARTY_NOTICES (notices.py)
cmd/orbflash/        headless face of the same flasher
cmd/orbvendor/       one-time fetcher: CDN scripts + font subsets -> web/runtime/vendor/
                     with a sha256/SRI MANIFEST; -verify checks the committed tree
cmd/serprov/         headless wired-provisioning round-trip tester (bench gate)
internal/esprom/     the native ROM flasher (serial, SLIP, commands, plan, session, boot console, serial-provision)
                     identity.go: ProbeOrb and the boot-log parser; usbclass_*.go: per-OS device attribution
internal/firmware/   the bundle: pack, load, verify, and the embedded orb-firmware.zip it ships with
cmd/orbpack/         release-time packer: build dir + manifest -> the committed bundle
cmd/orbprobe/        headless "what is on this cable", same probe the Identify button runs
internal/orbbind/    per-port exclusive lock (LockPort): flock on Unix, an
                     unshared CreateFile handle on Windows
internal/orbnet/     single-orb status client (no sweep, no ARP), and the device theme API
internal/orbfleet/   who the hub believes is behind the addresses it will dial: the MAC-keyed store, the one-name-one-board cross-lock, cable sightings outranking announcements, and liveness by announcement rather than by wall clock
internal/orbmdns/    the hub's side of the browse: a strict RFC 1035/6762 decoder, one
                     multicast socket per eligible interface, and the identity checks a
                     candidate must pass before it is listed. It imports no HTTP client,
                     no orbnet and no orbfake — imports_test.go parses its own import
                     declarations to keep that true, because a browser that could dial
                     turns a listing into an SSRF pivot. Its socket is built with raw
                     setsockopt, not net.ListenMulticastUDP: the stdlib sets no
                     SO_REUSEADDR before bind (so avahi and systemd-resolved cost it the
                     port) and forces IP_MULTICAST_LOOP off (so a same-host browse can
                     never be answered). It also keeps its own copy of the 12-hex id and
                     instance-derivation rules rather than importing orbnet's.
internal/orbfake/    the theme/console/mDNS device double: the HTTP and SSE half is
                     written from main/net/orb_net.c and the advertiser from
                     main/net/orb_mdns.c, each against that file's bytes rather than
                     against this repo's reader. Both the Go suite and cmd/orbfake run
                     this one copy. Keep it that way: the
                     first double was transcribed from the hub's own client, so it answered
                     ?name=, agreed with the bug, and stayed green while every real orb
                     400-ed an install. It keeps its own copy of the 12-hex id rule and the
                     container read for exactly that reason — drift between the two copies
                     is a failing test, not a shared assumption.
cmd/orbfake/         runs that double as a listening server for a human driving a real hub,
                     and as an orb on the LAN with -advertise: announce, answer queries on
                     udp/5353, goodbye on stop. Its log line splits what it read from what it
                     answered, and separates our own defect from a neighbour's traffic —
                     `read=22 answered=2 broken=0 neighbours=20` is a healthy run on a live
                     LAN, while a non-zero `broken` is a bug here. Judge it from outside with
                     tools/bench/browse_mdns.py, which browses with python-zeroconf rather
                     than with this repo's listener: see "Listening for an orb" under Development.
web/                 the embedded hub UI (index.html, app.css, app.js)
lonely/              the standalone ESP-IDF "I used to be an Orb" app, its build.sh,
                     the staged lonely.bin the hub embeds and writes at 0x20000, and
                     test/run.sh — a host check that runs the app's own drawing code
                     against a fake CO5300 and holds it to the four panel rules
```

## The shelf: apps/, themes/, and the shipped default

The hub keeps the files it installs in two directories, `apps/` and `themes/`, and resolves
them once at startup through a ladder (`library.go:libLadder`) whose first hit wins: an
explicit `-library-apps`/`-library-themes`, then the root `-library` names, then **beside the
executable**, then the OS config dir where an import files what the operator chose to keep,
then the `tools/orb-manager/` tree of a reachable clone. `GET /api/library` answers both
resolved paths and says which rung won, in `appsSource`/`themesSource`.

A downloaded hub carries no folders: the shelf is compiled in (`seed.go`) and seeds the
user config dir rung on first run, so that is the rung a release stands on. The exe-dir
rung is the dev layout: `make manager`, `windows`, `windows-gui` and `make library` mirror
both directories beside the binary they produce, so a re-baked app reaches the hub with
no reinstall. The copy merges (`cp -R src/. dst/`) rather than
wipes, so a rebuild refreshes every shipped file and an app you imported beside the binary
survives it. What lands there is build output: `clean` removes it, and the tracked `apps/`
and `themes/` in this package are the source of truth. Before this, only `release` copied
them, which is why a `bin/orb-manager` run inside the clone looked fine (the clone rung
rescued it) and the same binary run with no clone in its ancestry answered an empty shelf.

The shelf ships two apps and one theme. `installTheme` sends the first `.orbtheme` the
resolved directory holds onto a board that has no face, so that single file **is** the
default theme, and it is `themes/skeleton.orbtheme` — the Composer's `Skeleton` preset,
baked through the real export path at FORMAT 3. It carries a class 9 preview plane, which
is the ID photo the Themes card and the dial's own picker paint. The Aviator seed it replaced
was repacked out of `assets/orb_default.img`, a slot image with no preview plane to lift, so
the one theme every fresh board was guaranteed to own answered `/api/v1/sd/preview` with a
404 and drew an empty frame beside its own name. Bake a new default with
`_selftest/bank3-drive.html?dial=skeleton` on real Chrome (the plane is composed pixels;
`bake_clock.py` refuses class 9), then install it with
`python3 tools/make_default_theme.py <bake>` — that tool is the gate, and `--check` re-verifies
the committed copy without a browser.


## Development

```
make test       # go test ./... — SLIP framing, block checksum, SHA256 recalc,
                # MAC decode, FLASH_BEGIN 5-word framing. Arms the bundle
                # staleness guard automatically when build/flasher_args.json
                # exists, so a committed bundle that has drifted from the tree
                # fails here instead of skipping.
make check      # the whole ladder: test (guard armed) + vet + crosscheck + vendor-check
make vet        # go vet ./...
make fmt        # go fmt ./...
make firmware   # re-pack the embedded firmware bundle from this clone's build dir
make vendor-runtime   # fetch React/Babel + font subsets into web/runtime/vendor/
                # (needs internet; idempotent, so a re-run produces no diff)
make vendor-check     # verify that committed tree against its manifest and SRI pins
make run        # rebuild + open the app window against 127.0.0.1:3779
                # add --no-window to serve without a window (SSH, CI, bench)
make reload     # hard-reload that window from the CLI — how to pick up a web/ edit
                # without reaching for the mouse (Ctrl+Shift+R by hand)
make cdp EXPR="document.title"   # evaluate JS INSIDE the window, as the page. The
                # control token is an HttpOnly cookie inlined into the served HTML, so no
                # curl can carry it and a screenshot cannot prove a handler ran; this can.
                # scripts/orb_cdp.py underneath, no pip install; HUB_PORT=… names the hub
                # when more than one listens (ORB_DEVTOOLS_PORT_FILE overrides the profile)
make flash PORT=/dev/ttyACM0   # headless full flash of that port
make windows    # cross-compile bin/windows-amd64/{orb-manager,orbflash}.exe (console: prints to the terminal)
make windows-gui # the one-window hub exe (PE subsystem 2: double-click shows only the app window)
make win-test   # run the Windows test binaries natively, through WSL interop
make crosscheck # go vet every supported GOOS/GOARCH, tests included
make release    # cross-compile the darwin/linux/windows hub into
                # bin/release/<name>-<os>-<arch>/ + sha256sums.txt, no network needed;
                # the Windows hub is the windows-gui build. orbflash does not ship
make dist       # the downloadable archives (unsigned) from that, into bin/dist/
```

### What the client cannot be checked with here

`web/app.js` has no JavaScript parser available on the machine this suite runs on —
no node, deno, bun, or d8 — so it is never handed to a real grammar. The suite does
what it can without one, in `jscheck_test.go` and `ui_test.go`:

- grouping characters must balance once comments, string literals, template literals
  and regex literals are stripped;
- the checker itself is tested against seven fragments (a dropped brace, a dropped
  paren, an unclosed template, a regex holding a quote, a comment holding braces, a
  division that is not a regex) so it cannot silently pass everything;
- every `$("#id")` the client uses must exist in `index.html`, which is the failure
  mode that makes a button do nothing with no error anywhere;
- the functions and endpoints each card depends on must still be present by name.

That is a smoke check, not a parser, and it will not catch a semantic JS error. If a
JavaScript engine is available to you, add `node --check web/app.js` to `check` and
delete this paragraph.

`make crosscheck` is not decoration. The port lock was written against
`syscall.Flock`, which has no Windows counterpart, and the hub simply had never
been compiled for Windows — so a binary that could not exist looked exactly like
a platform that was fine. Vet type-checks `_test.go` files too, so this covers
the suite as well as the shipped code.

### Listening for an orb, with no orb and no new dependency

Discovery adds no third-party library: `internal/orbmdns` and the advertiser in
`internal/orbfake` are stdlib `net` plus `syscall` setsockopt, so `make vendor-check`
and `go.mod` stay exactly as they were. Two options the stdlib does not offer decide
whether discovery works at all, which is why the sockets are built by hand in
`mcastsock_unix.go`, `mcastsock_windows.go` and `mdnssock_unix.go`:

- `SO_REUSEADDR` **before** bind. Without it the group port belongs to whoever got
  there first, and on a desktop that is avahi and systemd-resolved, not the hub.
- `IP_MULTICAST_LOOP` on. The stdlib's `ListenMulticastUDP` turns it off, so the
  advertiser's own announce never reaches the browser in the same process group and
  every test of the loop has to be done across two machines.
- `SO_REUSEPORT` deliberately not set: it load-balances a multiply-bound port, and
  the hub's own per-interface sockets would each get a slice of one orb's four records.
- The bind address is the wildcard `0.0.0.0`, not the group. A group-bound socket is
  delivered only datagrams destined for `224.0.0.251`, which is what
  `net.ListenMulticastUDP` gives you on Windows. The hub binds the wildcard so it also
  hears anything addressed to its own LAN IP, and so one socket shape works on every
  platform the file is mirrored across.

Run the loop on one host — the fake as the orb, a stranger's stack as the judge:

```
make manager                                        # bin/orb-manager
go build -o /tmp/orbfake ./cmd/orbfake
/tmp/orbfake -advertise                             # announces, answers, goodbyes on stop
../bench/browse_mdns.py --iface 192.168.2.48 \
    --expect-ip 192.0.2.34 --expect-mac 02cafe00fa4e   # python-zeroconf, not our browser
curl -s localhost:3779/api/orbs                     # the hub's own card, tokenless read
curl -sN localhost:3779/api/orbs/stream             # the same card, pushed; one frame on open
```

`browse_mdns.py` exits non-zero unless PTR, SRV `port=80`, the TXT `mac=` and the A
record all agree with the values esptool reported for that board, and it is the
independent reader the item is judged by — our browser agreeing with our advertiser
would prove nothing. The fake's stop line is the other half of the evidence:
`read=22 answered=2 broken=0 neighbours=20`. `broken` is a packet that should have
been answered and was not, so a live LAN at `broken=0` is the healthy result;
`neighbours` is avahi, CUPS and printers talking to themselves, which is expected
traffic and not a defect of ours. A non-zero `answered` with zero `broken` is what an
outside browser querying the fake looks like.

The hub is a listener only. It sends no query: an orb re-announces itself every 60 s
(`MDNS_ADV_REFRESH_S` in `main/net/orb_mdns.c`, pinned against the hub's copy by
`TestCheckinCadenceMatchesFirmware`), so a hub that starts after an orb's join waits
at most one interval, and a hub on a box that cannot originate multicast loses nothing
at all — receive is the whole job. `TestBrowserNeverSends` fails the package if a write
path reappears inside `internal/orbmdns`.

The Orbs card follows that rhythm instead of sampling it. The browser holds
`GET /api/orbs/stream` open; the browser package fires `OnChange` when its cache moves,
the cable watch fires the same wake when its plug digest moves,
and the stream re-answers when the *card* would read differently — so a check-in that
changed nothing pushes nothing, an orb that arrives or a board that gets plugged in pushes
one frame, and the ages on
screen move on the 25 s heartbeat. A frame body is byte for byte what `GET /api/orbs`
answers, so the page has one renderer (`applyFound`) and patches rows in place by MAC
rather than rebuilding a tile under someone reading it. There is no Refresh button: it
re-read a cache the hub was already about to push, and with the hub originating nothing
it could not speed the LAN up. What it cannot do is renew a grant by being read — the
stream calls the same `orbCard` the poll does, and neither reaches `reconcileFleet`.

`GET /api/orbs` is one merged list, not two doors the operator has to reconcile by
hand. The LAN half is the browse; the cable half is a TTL-cached sweep of this
machine's USB ports, and the join key is the canonical base MAC — the descriptor
serial the host reads free, never an address. A board on both carries `via:
["lan","usb"]`, its tty in `ports`, and stays dialable on its LAN address; a board on
a cable only sits on the list undialable, `ip` empty, refusal naming its port.
`connected` is the tile's status word and the digest's: one derived verdict per
row, true on a lead into this hub, an address whose dial answered inside the
staleness window, or an announce still inside its TTL, and false when the
ten-second sweep has answered that address dead. The dead verdict outranks the
cached announce — the tile that kept claiming on-LAN after a board lost power
was the card believing its own cache over the wire — while the remembered address
stays on the row as where the board was last seen, and the claim re-earns itself
on the next packet or dial that answers.
`identity` says who vouches for the mac: `confirmed` (a hub read it off the chip —
stickiest), `descriptor` (the host cable saw it), `claimed` (the
packet says so), `unknown` (an unattributed port, listed under its tty path so two
unknowns cannot collide). The remembering rule: every board the hub can see is
remembered by MAC from the moment it is seen, so `state.json` gains a row from a
browse reply, a multicast announcement, a cable enumeration, a probe, a flash, or a
console verdict, with nothing to press. What a descriptor-only sighting does NOT get is
an address, so it shows while plugged and stays dialable-free after the plug.
Persistence is narrower than remembering: an address is the whole qualification. Only a
row with something to dial is ever written out, because a board the hub cannot reach is a
board it cannot manage, and one on a lead re-discovers itself the moment it returns
(the operator's rule, bench 2026-10-15). The retired `remembered` exception — persist
whatever this hub flashed or named — is what left an unplugged board and a just-ended
lonely one on the card. The mark survives in memory for the port list's question, and a
file an older hub wrote is cleaned at load rather than migrated.
`Forget` and a lonely mark take the row; nothing else clears the mark.
`cable` (chip-confirmed,
sticky) and `onCable` (in this sweep) stay distinct fields — an orb you flashed
yesterday is not tethered today. A failed enumeration keeps the last good bench and
reports `cableError` instead of showing an empty list. `/api/ports` stays raw: the
New Orb picker needs the non-orb ports too.

Requires Go 1.27 (see `go.mod`). The only external dependency is
`go.bug.st/serial`, a pure-Go serial library vendored into the binary. App-window
mode adds none: it drives a Chromium the host already has, so the binary stays
`CGO_ENABLED=0` and cross-compilable.

## Testing on Windows

The hub is one static, `CGO_ENABLED=0` binary, so the Windows build comes from
this same WSL shell — no Windows SDK, no second machine to compile. Run it there
to test the paths WSL cannot reach: native COM enumeration, the Windows profile
dir, and a Chrome started without the interop launcher in between.

```
make windows                          # -> bin/windows-amd64/orb-manager.exe (console)
make windows-gui                      # -> bin/windows-gui/orb-manager.exe (one window, no console)
cp bin/windows-gui/orb-manager.exe /mnt/c/Users/<you>/Downloads/
```

The release and `windows-gui` exes are PE subsystem 2 (`-H windowsgui`), so a
double-click opens the app window and nothing else: no black terminal beside it.
Closing that window shuts the hub down the same way Ctrl-C does — a live flash
finishes first. A subsystem-2 exe launched with no console has nowhere to print,
so its log, stdout and stderr append to `%TEMP%\orb-manager.log`, beside the
browser log; the first lines of that file name its own path. Run from `cmd.exe`
or Windows Terminal and it prints to the terminal like the console build — the
flag suppresses the allocated window, not an inherited console. `make windows`
stays console on purpose: `win-test` and the bench flows execute it and read its
stdout.

Copy it to `C:` rather than running it from `\\wsl.localhost`: Windows marks
files fetched from another host, and SmartScreen questions an unsigned `.exe`
once. `Unblock-File .\orb-manager.exe` in PowerShell clears that.
Discovery on Windows needs one firewall allowance. The hub joins the mDNS group and
*listens* on UDP 5353; a fresh unsigned `.exe` doing that is blocked inbound, so the
Orbs card stays empty and a live orb never appears until you open the port. Answer **Allow
access** to the first-run prompt, or add the rule up front (elevated PowerShell), scoped
to this one program on Private networks:

```powershell
New-NetFirewallRule -DisplayName 'orb-manager mDNS' -Direction Inbound -Action Allow `
  -Protocol UDP -LocalPort 5353 -Program 'C:\Users\<you>\Downloads\orb-manager.exe'
```

With the port open and the wildcard-bind socket in `mcastsock_windows.go`, an orb's
check-in lands and keeps landing — the firmware re-announces every 60 s, so no reboot
and no IP box is involved; the row appears within a minute of the hub starting and
sustains itself. This is the same behaviour Linux and macOS have. If a live orb still
does not appear after this, the next suspect is the access point converting or
dropping multicast over Wi-Fi, which is on the network, not the hub.

### Ship path for a non-technical Windows user

The release is one `windowsgui` `.exe` in a zip, signed with Azure Artifact Signing when
the secrets are set (`.github/workflows/release.yml`, `RELEASING.md`). Double-clicking it
opens one app window, with no console.

- **Firewall.** Inbound UDP 5353 is unavoidable, because the orb's self-refresh announce
  is unsolicited inbound. The first `bind(5353)` pops Windows' "Allow access" dialog,
  which creates the right rule for the current profile. The manual `New-NetFirewallRule`
  above is a bench shortcut. On a Public profile the dialog does not appear, and the
  user must allow the program by hand.
- **SmartScreen.** A signed exe clears the "unknown publisher" warning. A new signing
  identity still trips SmartScreen's reputation check until downloads accrue, and an
  unsigned build always does: the release notes then tell the user to choose More info,
  then Run anyway.
- **No installer.** An Inno Setup or WiX installer could add the firewall rule as a
  SYSTEM custom action and a Start Menu shortcut. It is not built. The loose exe is the
  whole program.

Give Windows the cable first. A port attached to WSL is invisible to Windows, and the
picker has nothing to list — it says `(no serial ports found)`, correctly. Release it
from inside WSL, then check Device Manager shows the `USB JTAG/serial debug unit` as a
COM port:

```
tools/orb-manager/scripts/wsl-usb.sh unwatch   # only if a watcher is running
tools/orb-manager/scripts/wsl-usb.sh detach
```

A bare `usbipd detach --busid <busid>` is not enough once an auto-attach watcher is
registered: the watcher re-dials the port within seconds. The script stops the watcher,
detaches, and waits to confirm the node stayed gone. `docs/wsl-usb-reattach.md` is the
full runbook — what survives a reboot, the board table, and the failure modes.

No `-build`, no clone, no git on `PATH`: the firmware is inside the `.exe`. Start
headless and check the two things the browser cannot tell you:

```powershell
cd C:\Users\<you>\Downloads
.\orb-manager.exe -no-window
Invoke-RestMethod http://127.0.0.1:3779/api/status   # platform : windows
Invoke-RestMethod http://127.0.0.1:3779/api/build    # source   : built-in
Invoke-RestMethod http://127.0.0.1:3779/api/ports    # ports    : COM5 ...
```

Those three are reads and need nothing. A scripted POST does: fetch `/` once to
receive this launch's token, then present it. The value changes every time the hub
starts, so it cannot be baked into a script.

```bash
TOKEN=$(curl -s http://127.0.0.1:3779/ | sed -n 's/.*window\.__ORB_TOKEN__ = "\(.*\)".*/\1/p')
curl -s -X POST http://127.0.0.1:3779/api/flash/cancel \
  -H "Content-Type: application/json" -H "X-Orb-Token: $TOKEN" \
  -d '{"port":"/dev/ttyACM0"}'
```

`/api/build` enumerates the four images from the embedded bundle and reports the
firmware's own version and sha256 — from the binary, not from a directory.
`/api/ports` answers `{"ports":[]}` on a machine with no COM ports at all; an
empty list is a real answer, not a failure. `/api/status` reporting something
other than `windows` means you are looking at a WSL hub still holding the port.

Then the window:

```powershell
.\orb-manager.exe
```

Chrome is not on `PATH`, so discovery reads the standard install roots
(`%ProgramFiles%`, `%ProgramFiles(x86)%`, `%LocalAppData%`) after the image-name
lookup. If the hub says `app window unavailable` and opens a tab instead, name
the binary: `-browser "C:\Program Files\Google\Chrome\Application\chrome.exe"`.
The startup line names the browser log — `orb-manager-chrome.log` in `%TEMP%` —
where Chrome's own named-pipe and GCM complaints go instead of your terminal.
Closing the window must end the process: `Get-Process orb-manager` should find
nothing.

Nothing needs the clone. The firmware is compiled in, and so is the OS theme runtime,
so a bare `.\orb-manager.exe` serves every card from `C:\Users\<you>\Downloads`
with `repoDir` empty and `git` absent from `PATH`. Add `-repo` to read the library
(the `.orbapp` and `.orbtheme` shelves) from a clone instead of beside the binary. Quote the
UNC path: the shell collapses an unquoted `\\` to `\`, and the hub reports the
mangled path it tried. Go reads the WSL filesystem over UNC fine:

```powershell
.\orb-manager.exe -repo '\\wsl.localhost\Ubuntu\home\<you>\Projects\gorb-os'
```

To flash a firmware that is not the one built in, open **Flash firmware** and choose **A file from this computer**
and pick a bundle zip or a whole-flash `.bin`. It is validated before it becomes
active, and the card
names the file, the version read out of the image, and its sha256, so you can see
what will actually land on the orb. **Use built-in firmware** undoes it.

To run the unit tests on Windows, install Go there and use PowerShell inside
`tools\orb-manager`: `go test ./...`. Eight tests skip: they drive a `#!/bin/sh`
stub browser, which `CreateProcess` cannot exec. The Windows-only halves have
their own coverage that does run — the exclusive port lock, `COM5` versus
`\\.\COM5` collapsing to one lock, lock filenames free of characters Windows
rejects, `%LOCALAPPDATA%` through the real shell, and the install-root browser
discovery above.

From WSL you can also exercise the Windows binary without leaving the keyboard,
because WSL runs `.exe` files natively:

```
make win-test                     # build and run the Windows test binaries
make win-test TEST_ARGS=-test.v   # name-by-name
```

Run it from this package directory, not the repo root and not `/tmp`: the Theme
Editor tests resolve the clone relative to the working directory and skip when it
is not the package dir. `make` locates the Go toolchain itself, so the command
works in a shell where bare `go` is not on `PATH`.

## Caveats

- An editor's only external dependencies are React 18, ReactDOM, and Babel from
  `unpkg.com` (pulled by `support.js`) and the Google Fonts faces. With the vendor tree
  compiled in — the committed default — the runtime serves all of them and the editor
  needs no network at all. A build made without it (a tree where `web/runtime/vendor/`
  was deleted) does not carry `react@18.3.1`, `babel@7.29.0` or `fonts@1`, and the hub
  refuses an editor that names them, by name, rather than serving a blank page.
  `make vendor-runtime` produces the tree; `make vendor-check` proves it still
  matches its manifest and `support.js`'s SRI pins.
- USB-Serial/JTAG does not tick the RTC/SWD watchdogs, so a long erase trips
  them and resets the chip mid-write. `Session` disables both before flashing
  (esptool's `disable_watchdogs()` equivalent).
- The ESP32-S3 ROM does not implement `FLASH_END`; session teardown is a physical
  hard reset via RTS, matching the no-stub path.
- Serial flashing needs permission on `/dev/ttyACM*` (add the user to `dialout`).
  Port enumeration is tested on Linux; the Windows/macOS enumeration code paths
  are present but untested on hardware.
- The macOS port classifier (`internal/esprom/usbclass_darwin.go`) asks `ioreg -p
  IOUSB -l -x` and reads `IOCalloutDevice` off the serial client, then the
  `idVendor`/`idProduct`/`USB Serial Number` of the device above it. It is
  compile-checked for both darwin arches and its parser is unit-tested on Linux
  (`usbclass_ioreg_test.go`), but no Mac was available to capture a real `ioreg`
  dump from: the property names come from IOKit as pyserial reads them, and the
  fixtures are hand-authored to Apple's plist DTD. So the negative cases are the
  trusted ones. Until someone runs the hub beside an orb, treat the positive branch
  as unconfirmed — the cost of it being wrong is a refused probe with the message
  "this host cannot identify the device behind the port", never a reset of the wrong
  device. Confirming it takes one `ioreg -p IOUSB -l -x > dump.xml` beside an orb and
  one read of `GET /api/ports`, which must show `"attributed": true` and a `usbMac`.
- Maintainers: `support.js` pulls its scripts from a fixed list of CDN URLs, and
  `TestRuntimeScriptsReachOnlyVendoredURLs` fails if that list ever grows to a
  fourth script. That failure is the alarm, not a bug — add the new URL to
  `cmd/orbvendor` and the runtime catalog and re-run `make vendor-runtime`, or the editor silently goes
  back to needing internet for it.