#!/usr/bin/env python3
"""Host check for main/net/settings.html, the connected orb's own page
(app-platform-plan §67).

    python3 tools/host_settings_page_test.py

  parse     the page's script parses (one syntax error blanks the whole page on a
            phone, and nothing on the orb can tell)
  calls     every function the script calls is defined, or is a browser built-in
            (esprima cannot see a dropped definition; the phone's dead button can)
  doors     the page reaches every setting through the orb's own /api/v1 doors, and
            each of those doors is registered in orb_net.c's URI table
  open    an app with a page gets an Open button (gal5-design §3.7); without d.page, no
            button. page-auth §3.5: the click opens an empty window with no opener, makes the
            signed POST /api/v1/pages/open and sends the window to the answered session URL;
            /#open=<slug> is read once, cleared, and opens the page (paired) or asks to pair
  served    h_index serves it on a connected orb and the provisioning page in a
            setup boot, and the build embeds it
  gone      no route or link to the pages §67 retired (/timezone, /themes, /apps),
            and no plus-code entry anywhere on it
  hosted    om-settings §7: the orb-hosted marker; HOSTED read once from window.orbHosted; it
            gates exactly ORB_NEEDS, keysSec, homeTip, the paired-you row and pageBox's Open,
            and the phone's signing path does not mention it
"""
import json, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "main", "net", "settings.html")
WORDS = os.path.join(ROOT, "main", "net", "words.en.json")
NET = os.path.join(ROOT, "main", "net", "orb_net.c")
CMAKE = os.path.join(ROOT, "main", "CMakeLists.txt")

BUILTINS = {"fetch", "if", "else", "for", "while", "switch", "return", "typeof", "function", "throw",
            "catch", "parseInt", "isFinite", "isNaN", "setTimeout", "setInterval", "clearTimeout", "clearInterval",
            "encodeURIComponent", "String", "Error", "Math", "JSON"}


sys.path.insert(0, os.path.join(ROOT, "tools"))
import orb_page_words  # noqa: E402  the build's own step: each page as the orb sends it


def main():
    page = orb_page_words.built("settings")
    net = open(NET, encoding="utf-8").read()
    cmake = open(CMAKE, encoding="utf-8").read()
    fails = []
    checks = 0

    def check(ok, why):
        nonlocal checks
        checks += 1
        if not ok:
            fails.append(why)

    m = re.search(r"<script>(.*?)</script>", page, re.S)
    check(m is not None, "the page has no <script>")
    js = m.group(1) if m else ""
    try:
        import esprima
    except ImportError:
        print("SKIP  JS parse (no esprima: pip install esprima)")
    else:
        try:
            esprima.parseScript(js)
            check(True, "")
        except Exception as e:
            check(False, "script does not parse: %s" % e)

    # calls: a bare name followed by "(" that is neither defined here nor a built-in
    code = re.sub(r'"(?:[^"\\\n]|\\.)*"', '""', js)          # strings say nothing about calls
    code = re.sub(r"/(?:[^/\\\n]|\\.)+/[gimsuy]*(?=\.)", "/x/", code)   # nor do regex literals
    code = re.sub(r"(?m)^\s*//.*$", "", code)                             # nor do comments
    defs = set(re.findall(r"function ([A-Za-z_$][\w$]*)\s*\(", code))
    for params in re.findall(r"function\s*[\w$]*\s*\(([^)]*)\)", code):
        defs |= {p.strip() for p in params.split(",") if p.strip()}
    defs |= set(re.findall(r"var ([A-Za-z_$][\w$]*)\s*=", code))
    code = re.sub(r"\bnew\s+[A-Za-z_$][\w$]*\s*\(", "(", code)          # constructors are the browser's
    used = set(re.findall(r"(?<![.\w$])([A-Za-z_$][\w$]*)\s*\(", code))
    undef = sorted(used - defs - BUILTINS)
    check(not undef, "the script calls undefined functions: %s" % undef)

    # one name, one function: a second top-level declaration silently replaces the first in the
    # page's one script scope (2026-11-20: a brightness helper named level() shadowed the map
    # tiler's, and the Display section never loaded)
    tops = re.findall(r"(?m)^function ([A-Za-z_$][\w$]*)\s*\(", code)
    dup = sorted({n for n in tops if tops.count(n) > 1})
    check(not dup, "the script declares these functions twice (the later one wins): %s" % dup)
    # .hidden must beat every display rule: the maps modal's buttons are a .btns row, which
    # showed through a plain .hidden and let the modal be closed mid-build (Gold, 2026-11-21)
    check(re.search(r"\.hidden\{display:none!important\}", page) is not None,
          "the page's .hidden is not display:none!important, so a styled element shows through it")

    # doors: what the page talks to, and that each is a registered route
    doors = sorted(set(re.findall(r'"(/api/v1/[a-z/]+)', js)))
    want = ["/api/v1/apps", "/api/v1/apps/cfg", "/api/v1/apps/settings", "/api/v1/display",
            "/api/v1/factory", "/api/v1/factory/cancel", "/api/v1/factory/wait",
            "/api/v1/home", "/api/v1/name", "/api/v1/pages/open", "/api/v1/places",
            "/api/v1/reprov", "/api/v1/sd",
            "/api/v1/sd/bundle", "/api/v1/sd/preview", "/api/v1/sound", "/api/v1/status",
            "/api/v1/units",
            # v1.9.16 (owner 2026-12-01): what left the dial's menu lives here now
            "/api/v1/studio", "/api/v1/apps/perms"]
    for d in ("/manifest.webmanifest", "/icon.png"):
        check(d in page and '.uri = "%s"' % d in net, "the page's %s is not registered" % d)
    for d in want:
        check(d in doors, "the page no longer uses %s" % d)
    for d in doors:
        check('.uri = "%s"' % d in net, "the page calls %s, which orb_net.c does not register" % d)

    # v1.9.16: the dial's STUDIO MODE switches and per-app permissions, moved here. Each writes
    # its door with exactly the keys the firmware reads, and redraws from the orb's answer.
    ds = js[js.index("function drawStudio(d)"):js.index("function loadStudio()")]
    check('postJSON("/api/v1/studio", { checkin: i })' in ds and 'postJSON("/api/v1/studio", { reach: i })' in ds
          and ds.count(".then(drawStudio,") == 1 and "drawStudio(j);" in ds,
          "the Orb Studio switches do not write POST /api/v1/studio's checkin and reach, or ignore the answer")
    # v1.9.17 (bench 16c F7): after a reach flip the state line went blank until a reload. The
    # line is read again from GET /api/v1/studio at once and once more a few seconds on, and an
    # answer without a known state keeps the line rather than blanking it.
    rf = ds[ds.find('{ reach: i }'):]
    rr = js[js.find("function reachReread()"):js.find("function loadStudio()")]
    check(rf.find("reachReread()") > 0 and "setTimeout(reachReread, 4000)" in rf
          and "loadStudio()" in rr and 'REACH_WORD[d.reach] || ""' not in ds
          and 'if (REACH_WORD[d.reach]) $("streachst").textContent = REACH_WORD[d.reach];' in ds,
          "a reach flip re-reads the state line from the orb and never blanks it")
    # bench 16d F7: the orb's "now" can come a minute after a flip's check-in (n18-net); the line is
    # read again while the fold is open and the page in view, and a matching answer redraws the line alone
    rw = js[js.find("function reachTick()"):js.find('document.addEventListener("visibilitychange", function () { if (!document.hidden) reachTick(); });')]
    rl = js[js.find("function reachLine(d)"):js.find("function reachOpen()")]
    # bench 16e E4: one interval for the page's life; a hidden page, a throw or a not-yet-drawn fold
    # must not end it (the first build's chain of timers did, and the line sat on asleep)
    check("if (reachBusy || !reachOpen()) return;" in rw and "document.hidden" not in rw
          and 'call("/api/v1/studio").then(reachLine, function () { })' in rw
          and "reachIv = setInterval(reachTick, REACH_EVERY);" in js and "clearInterval(reachIv)" in js and "var REACH_EVERY = 15000," in js
          and "reachWatch" not in js and "reachTimer" not in js
          and 'if (REACH_WORD[d.reach]) $("streachst").textContent = REACH_WORD[d.reach];' in rl
          and 'STUDIO_DRAWN !== d.checkin + "/" + d.reach_on) { drawStudio(d); return; }' in rl
          and 'document.addEventListener("visibilitychange", function () { if (!document.hidden) reachTick(); });' in js,
          "F7/E4: the open Studio fold re-reads its reach line every 15 s whatever the page's visibility, the line alone when the switches match")
    # bench 16e E2: a read refused as unpaired shows the pair card at once and nothing flips the view back
    pr = js[js.find("function pairedRun()"):js.find("// The home-screen tip.")]
    check("function pairGone() { return ORB_NEEDS && !CUR; }" in js and pr.count("pairGone()") >= 3
          and "function fail(e) { if (pairGone()) return;" in js,
          "E2: pairedRun keeps going or shows paired after the orb refused the pairing as unpaired")
    words = json.load(open(os.path.join(ROOT, "main", "net", "words.en.json"), encoding="utf-8"))
    check(all('%s: W(%s)' % (k, json.dumps(words["orb.settings.reach-" + w]["text"])) in js
              for k, w in (("now", "now"), ("asleep", "sleep"), ("off", "off"), ("nocover", "nocover"))),
          "the reachable-remotely line does not name all four of the orb's states in the site's words")
    # v1.9.17 (bench 16c F8): the Studio answer goes first in the lane (it came in last, 1.5-3 s
    # late, and pushed the page down), and the Studio and Paired folds keep their place meanwhile
    check("var jobs = [loadStudio, loadDisplay," in js, "the Orb Studio switches are not loaded first in the lane")
    # v1.9.17 (bench 16d F8): foldsEarly still waited for the status answer, so Wi-Fi, Studio and
    # Paired came in 0.2-0.4 s late on a real orb. They are shown in the markup from the first
    # paint; the head's early script leaves out what does not belong before the body is drawn (Wi-Fi
    # hosted, Studio on an orb that said last time it is not linked), and drawStudio keeps that.
    src0 = open(SRC, encoding="utf-8").read()
    early = src0[src0.find("<script data-early>"):src0.find("</script>", src0.find("<script data-early>"))]
    check("function foldsEarly()" not in js and "foldsEarly(" not in js
          and all('<details class="sec" id="%s">' % i in src0 for i in ("wifiSec", "studioSec", "pairedSec")),
          "F8: the Wi-Fi, Orb Studio and Paired devices folds are shown in the markup, not after an answer")
    check('if (window.orbHosted && window.orbHosted.v === 1) document.documentElement.classList.add("hosted");' in early
          and 'if (localStorage.getItem("orbstudio") === "0") document.documentElement.classList.add("nostudio");' in early
          and "html.hosted #wifiSec,html.nostudio #studioSec{display:none}" in src0,
          "F8: the early script and the stylesheet leave out Wi-Fi hosted and Studio on an unlinked orb before the first paint")
    check('document.documentElement.classList.toggle("nostudio", !linked);' in ds
          and 'if (d) { try { localStorage.setItem("orbstudio", linked ? "1" : "0"); } catch (e) { } }' in ds,
          "F8: drawStudio keeps the orb's last answer for the next first paint, and never a failed read's")
    check('id="studioWait">loading…</span>' in page and 'STUDIO_SEEN = true;' in ds and '$("studioWait").textContent = "";' in ds
          and '<div id="paired"><div class="row"><div class="lab sub">loading…</div></div></div>' in page,
          "the early folds say loading until their answers come")
    dp = js[js.index("function drawPerms(app, box, d)"):js.index("function loadPerms(app, box)")]
    # owner ruling 2026-12-02 (bench item 29): permissions are shown, never switched
    check("POST" not in dp and "seg(" not in dp and "call(" not in dp and "postJSON" not in dp
          and 'W(%s)' % json.dumps(words["orb.settings.perm-granted"]["text"]) in dp
          and 'W(%s)' % json.dumps(words["orb.settings.perm-undeclared"]["text"]) in dp,
          "an app's permission rows offer a switch, write to the orb, or do not say granted / undeclared")
    check("apps/perms" in js and not re.search(r"apps/perms[^\n]*POST|POST[^\n]*apps/perms", js),
          "the page still writes apps/perms")
    svc = open(os.path.join(ROOT, "main", "app", "orb_svc.c"), encoding="utf-8").read()
    names = re.search(r'"power", "net", "sd_read", "themes", "sound", "location",\s*"ring", "press", "photos"', svc)
    check(names is not None and all('%s: W(%s)' % (n, json.dumps(words["orb.settings.cap-" + n.replace("_", "-")]["text"])) in js
                                    for n in ("power", "net", "sd_read", "themes", "sound", "location",
                                              "ring", "press", "photos")),
          "the page does not name every owner cap orb_svc.c answers")
    check("return loadPerms(app, perms);" in js, "an app's panel does not load its permissions")

    # k2b-design §5: the pairing belongs to the address the page was opened at. The page
    # offers and probes the IP only: no .local literal, and no orb-<mac> name built anywhere.
    check('".local"' not in page, 'the page carries a ".local" string literal again (k2b §5)')
    check(not re.search(r"orb-.*\.local", page),
          "the page builds an mDNS host again; k2b §5 says the address is the IP")

    # the unit keys are orb_units.c's, so a select can never post a key the orb refuses
    units = open(os.path.join(ROOT, "main", "net", "orb_units.c"), encoding="utf-8").read()
    # a choice's label is the unit's symbol, or its words (W("24-hour")) since words-all
    for key in re.findall(r'\["([a-z0-9]+)", (?:"[^"]*"|W\("[^"]*"\))\]', js.split("var UNITS")[1].split("];")[0]):
        check('"%s"' % key in units, "unit key %r is not one of orb_units.c's" % key)

    # served
    check('foreach(nm settings.html setup.html)' in cmake and 'orb_page_words.py' in cmake
          and '"${CMAKE_CURRENT_BINARY_DIR}/settings.html"' in cmake and 'target_add_binary_data' in cmake
          and 'gzip.compress' in cmake and '"${CMAKE_CURRENT_BINARY_DIR}/setup.html" TEXT' in cmake,
          "the build does not embed main/net/settings.html with its words in, gzipped, and the setup page")
    check("settings_html_gz_start" in net and "s_setup_boot" in net,
          "h_index must serve the provisioning page in a setup boot and this page otherwise")

    # gone
    for gone in ('"/timezone"', '"/themes"', '"/apps",'):
        check(gone not in net.split("static const httpd_uri_t")[1] if "static const httpd_uri_t" in net else True,
              "the retired route %s is registered again" % gone)
    # Leaflet's UMD build assigns window.L and window.leaflet: a page global by either name
    # is overwritten when the map script lands, and every later call to it throws
    check(not re.search(r"(?m)^(?:function|var)\s+(?:leaflet|L)\b", code),
          "the page defines a global named leaflet or L, which Leaflet overwrites")
    # the preview cache is keyed by the theme's serial and bake stamp, and pruned to the
    # card's list, so a changed or removed theme never draws a stale picture
    check('t.serial + ":" + t.baked' in js and "prevPrune(themes)" in js,
          "the preview cache must key on serial:baked and prune to the card's themes")
    # gal5-3 §3.7: the Open row. window.open is known to the calls check as a method of
    # window and as nothing else — a bare open( is not a browser function; the row rides
    # the answer's page field, and it opens the new tab with the noopener feature.
    check(re.search(r"(?<![.\w$])open\s*\(", code) is None and "window.open(" in js,
          "the page must call window.open as a method of window; a bare open() is not a call")
    # gal5-3 §3.7, moved 2026-11-21 (owner): an app's own page opens from its pane in the theme
    # carousel, not from its settings. The URL rides the settings answer's page field, and only
    # an /apps/ one; the box opens it in a new tab with the noopener feature.
    po = js[js.index("function pageOf"):js.index("function loadThemes")] if "function pageOf" in js else ""
    check("d.page" in po and '"/apps/"' in po, "pageOf takes the page from d.page, and only an /apps/ one")
    pb = js[js.index("function pageBox"):js.index("(function ()", js.index("function pageBox"))] \
        if "function pageBox" in js else ""
    check('var w = window.open("", "_blank");' in pb and "if (w) w.opener = null;" in pb
          and "pageOpen(p.slug)" in pb and "w.location.replace(withLook(u))" in pb
          and "window.open(url" not in pb,
          "the page box opens an empty, opener-less window and sends it to the signed open's URL")
    pg = js[js.index("function pageOpen"):js.index("function withLook")] if "function pageOpen" in js else ""
    check('call("/api/v1/pages/open"' in pg and '"POST"' in pg and "JSON.stringify({ slug: slug })" in pg,
          "page-auth §3.5: the open is one signed POST of {slug} through call()")
    check("[0-9a-f]{32}" in pg, "page-auth §3.5: the answer's URL is held to /apps/<slug>/<32 hex>/")
    check("location.replace(withLook(u))" in js and "openAskOf(location.hash)" in js
          and 'history.replaceState(null, "", location.pathname + location.search)' in js,
          "page-auth §3.5: #open= is read once, cleared, and opens the page in this tab")
    check("if (url) pageBox(p, url)" in js, "no page, no box")
    oa = js[js.index("function openApp"):js.index("function loadApps")] \
        if "function openApp" in js and "function loadApps" in js else "?"
    check("window.open" not in oa and "d.page" not in oa, "the app settings no longer open the app's page")

    # 2026-11-21 (owner: "all the settings in a collapsed accordion or on tabs, the themes on a
    # carousel, one app at a time"): two tabs; every settings section a fold, shut at load; the
    # Themes tab one pane an app
    check('id="t-themes"' in page and 'id="t-settings"' in page and 'role="tablist"' in page,
          "the page has its two tabs, Themes and Settings")
    secs = re.findall(r'<details class="sec(?: hidden)?"([^>]*)>\s*<summary><span class="t">([^<]+)</span>', page)
    # K2's Paired devices and API keys close the tab (shown only to a paired phone). Factory reset
    # is no fold of its own since 2026-11-30 (owner): it is a row of the Orb fold, under Restart.
    check([t for _, t in secs] == ["Display", "Units", "Sound", "Locations", "Apps", "Wi-Fi", "Orb Studio",
                                   "Storage", "Orb", "Paired devices", "API keys"],
          "the settings tab's folds are Display, Units, Sound, Locations, Apps, Wi-Fi, Orb Studio, "
          "Storage, Orb, Paired devices, API keys: %r" % [t for _, t in secs])

    # 2026-11-21 (owner): Orb Manager's sound test, restart, theme removal and app install,
    # uninstall and delete, here; every destructive one asks first
    def fn(name):
        i = js.find("function " + name)
        return js[i:js.find("\nfunction ", i + 1)] if i >= 0 else ""
    check('postJSON("/api/v1/sound/test", { sound: "ding" })' in js, "the sound test plays the orb's own chime")
    dq = fn("drawQuiet")
    check('postJSON("/api/v1/sound", { quiet_on: i })' in dq and "quiet_from_m: (a & 1) * 30" in dq
          and "s.quiet_last_from" in dq,
          "quiet hours: on and off, the ends in half hours, and off shows the hours it comes back with")
    rbh = js[js.index('$("rb").onclick'):js.index("// ---- Wi-Fi")] if '$("rb").onclick' in js else ""
    check("ask(" in rbh and rbh.find("ask(") < rbh.find("restartOrb("),
          "Restart asks before it restarts")
    # v1.9.17 (bench 16c, greg: "replace them"): no browser dialog anywhere on the page. Every
    # question is the page's own box: ask() for the eleven that used confirm(), notice() for the one
    # alert(). Esc says no, Enter says yes, Tab stays inside, the page under it is inert, focus
    # goes back to where it was; every word in it is the words file's.
    code = re.sub(r"(?m)//.*$", "", re.sub(r"/\*.*?\*/", "", js, flags=re.S))
    check(not re.search(r"\b(confirm|alert|prompt)\s*\(", code),
          "the page calls the browser's own confirm(), alert() or prompt()")
    # ask( and notice( each counted with their own definition (and notice's call of ask)
    check(len(re.findall(r"\bask\(", code)) == 13 and len(re.findall(r"\bnotice\(", code)) == 2,
          "the eleven questions ask() and the one notice(): %d ask, %d notice"
          % (len(re.findall(r"\bask\(", code)), len(re.findall(r"\bnotice\(", code))))
    ak = fn("ask")
    check('id="askmask" role="alertdialog" aria-modal="true" aria-labelledby="askh" aria-describedby="askb"' in page
          and '<button class="quiet" id="askno" type="button">Cancel</button>' in page
          and '<button class="pri" id="askok" type="button">OK</button>' in page,
          "the question box's markup: a modal alertdialog with Cancel and OK in the page's words")
    check('ev.key === "Escape"' in ak and 'ev.key === "Enter"' in ak and "settle(document.activeElement !== no)" in ak
          and 'ev.key === "Tab"' in ak and ".inert = true" in ak and ".inert = false" in ak
          and "back.focus()" in ak and "ok.focus();" in ak and "if (askLive) return Promise.resolve(false);" in ak,
          "the question box: Esc no, Enter yes, Tab kept inside, the page inert, focus returned, one at a time")
    check("notice(W(\"The orb did not remove it: {why}\", { why: e.message }))" in fn("removeTheme"),
          "a theme the orb did not remove is said in the page's own box")
    # v1.9.17 (bench 16c F13): the Wi-Fi fold names the network the orb is on, from status's ssid
    ls = fn("loadStatus")
    check('Connected to \\"{ssid}\\", {signal} signal ({rssi} dBm)' in ls and "ssid: s.ssid" in ls
          and "Connected, {signal} signal ({rssi} dBm)" in ls,
          "the Wi-Fi line names the orb's network when status says it, and reads as before when it does not")
    rt = fn("removeTheme")
    check("ask(" in rt and rt.find("ask(") < rt.find('"/api/v1/sd/delete?id="') and "if (!yes) return;" in rt,
          "a theme is removed only after it asks")
    un = fn("uninstallRow") + fn("uninstallNow")
    check("ask(" in un and un.find("ask(") < un.find('"/api/v1/apps/uninstall?id="')
          and "if (yes) uninstallNow(" in un and un.count("uninstallNow(") == 2,
          "an app is uninstalled only after it asks")
    # §71.6: an uninstalled photo app's photos are offered for deletion, asked first, for an app
    # that held the photos permission and no other; the door is the OS's, by the app's own slug
    od = fn("offerPhotoDelete") + fn("photosDeleteNow")
    check("ask(" in od and od.find("ask(") < od.find('"/api/v1/images/delete?id="')
          and "if (yes) photosDeleteNow(" in od
          and 'encodeURIComponent(app.slug)' in od,
          "an uninstalled app's photos are deleted only after it asks, by that app's own slug")
    check("var ph = holdsPhotos(app.slug);" in un and "if (gone && ph) { offerPhotoDelete(app, t, msg); return; }" in un
          and un.count("offerPhotoDelete(") == 1 and "/api/v1/images/delete" not in un,
          "only an app that held photos is offered the delete, once its row is gone")
    check('Its photos stay on the card, in images/{slug}."' in un and "slug: app.slug" in un,
          "the uninstall question says where the photos stay")
    check("PHOTOS[a.slug] = String(a.caps || \"\").split(\", \").indexOf(\"photos\") >= 0;" in js
          and "function holdsPhotos(slug) { return PHOTOS[slug] === true; }" in js,
          "a photo app is one whose granted caps hold photos, read from /api/v1/apps")
    check('W("photos deleted")' in od and 'W("photos deleted, {n} files stayed", { n: r.kept })' in od
          and 'W("no photos to delete")' in od and 'W("the orb refused it: {why}", { why: e.message })' in od,
          "the delete's four answers, each in the page's own words")
    check('{ n: W("Photos"), c: "var(--good)", d: ["images"] }' in js,
          "Storage counts the photo trees under images/")
    check('"gallery"' not in page and "'gallery'" not in page,
          "no app is named by slug in the page (§71 ruling 1)")
    pi = fn("pickIdle")
    check("holdsPhotos(a.slug)" in pi and '"gallery"' not in pi,
          "the idle-app default is a photo app when there is one, by permission, not by name")
    ca = fn("drawCardApps")
    check("ask(" in ca and ca.find("ask(") < ca.find('"/api/v1/sd/rm?path="') and "if (!yes) return;" in ca
          and 'encodeURIComponent("apps/" + c.stem + ".orbapp")' in ca,
          "an app's package is deleted from the card only after it asks, and only its own .orbapp")
    cr = fn("clearRow")
    check("ask(" in cr and cr.find("ask(") < cr.find('"/api/v1/apps/clear?id="') and "restartOrb(" in cr
          and "if (!yes) return;" in cr,
          "a failed app's fault is cleared only after it asks, and the orb restarts to build it")
    check('postJSON("/api/v1/home", { clear: true })' in js and '"Forget"' in js,
          "Home can be forgotten (Orb Manager's Forget location), asked first")
    check('postJSON("/api/v1/maps/source", { tilejson: q.value.trim() })' in js and "orbRaw(TILES)" in js
          and "loadTiles().then(loadMaps)" in js,
          "the maps' tile source is the orb's (Orb Manager's Places card), read before any map is made")
    check('$("storage").addEventListener("toggle"' in js and "st.total_mb" in js and '"System/Maps"' in js
          and '"Photos"' in js and '"themes"' in js,
          "Storage: the card's total and free, and what takes it, counted when the fold opens")
    dr = fn("dragRow")
    check('document.addEventListener("pointerup", up)' in dr and "moveApp(slug, to - from)" in dr,
          "a row dragged by its handle is saved on the let-go, heard on the document (moving the row "
          "drops the handle's capture)")
    check("!have[c.slug]" in ca, "Install and Delete are offered for the card's apps that are not installed")
    check('"/api/v1/apps/install?id=" + encodeURIComponent(c.stem)' in fn("installApp"),
          "Install names the card package by its stem")
    check(all("open" not in attrs for attrs, _ in secs), "every settings fold is shut at load")
    check("<section" not in page, "no settings section stands outside a fold")
    check('id="pager"' in page and "scroll-snap-type:x mandatory" in page and ".pane{flex:0 0 100%" in page,
          "the themes are panes a whole width wide, snapped one at a time")
    check("prevQ = p.jobs.concat(prevQ)" in js, "a pane's previews are asked for when it is shown, before the rest")

    # 2026-11-21 (owner): Orb Studio's paper and ink, light and dark; the system's unless the
    # header's switch chose, the choice set before the page draws
    style = page[page.index("<style>"):page.index("</style>")]
    check("--accent:#a65e3f" in style and "--accent:#cba36a" in style and "--paper:#f5f5f4" in style
          and "--paper:#141210" in style, "the page's colours are the Studio's, light and dark")
    check(re.search(r"@media \(prefers-color-scheme:dark\)\{:root:not\(\[data-theme=light\]\)\{", style)
          is not None and ":root[data-theme=dark]{" in style,
          "dark follows the system unless Light was chosen, and Dark can be chosen")
    check(re.search(r"#(?:0f1115|1a1205|17191e|0d0e11|16181d)\b", style) is None,
          "no colour of the old palette is left in the styles")
    early = re.search(r"<script data-early>(.*?)</script>", page, re.S)
    check(early is not None and page.index("<script data-early>") < page.index("<body>")
          and 'setAttribute("data-theme"' in early.group(1),
          "the chosen colours are set in the head, before the page draws")
    # the dial's app order on the page (owner, 2026-11-21: Orb Manager's capability, here too)
    mv = js[js.index("function moveApp"):js.index("function sortApps")] if "function moveApp" in js else ""
    check('postForm("/api/v1/carousel", { order: o.join(",") })' in mv,
          "a move saves the whole order through the carousel door, as Orb Manager does")
    pf = js[js.index("function postForm"):js.index("function idleMode")] if "function postForm" in js else ""
    check('.replace(/%2C/gi, ",")' in pf,
          "a form's commas go as they are: the orb does not read %2C, so a list never matched an app")
    check('id="arr"' in page and 'id="order"' in page and "slugs.sort(byDial)" in js,
          "the Apps fold arranges the order, and the theme panes follow it")
    check('seg([W("System"), W("Light"), W("Dark")]' in js and 'localStorage.removeItem("orblook")' in js,
          "the switch is System, Light, Dark, and System stores nothing")
    lk = js[js.index("var LOOKS"):js.index("function showTab")] if "var LOOKS" in js and "function showTab" in js else ""
    check("if (HOSTED) {" in lk and "box.hidden = true;" in lk and 'm.orbSettings !== "look"' in lk
          and "ev.source !== window.parent" in lk and "lookSet(m.look, true)" in lk,
          "inside Orb Manager the page has no look switch and wears the hub's look, from the parent only (owner 2026-11-30)")
    check("if (!worn) try {" in lk, "a worn look is never stored in the page's origin")
    do = js[js.index("function drawOrder"):js.index("function dragRow")] if "function drawOrder" in js and "function dragRow" in js else ""
    check('id="ordrow"' in page and '$("ordrow").hidden = one;' in do and "o.length < 2" in do,
          "the Order row stays away while the orb holds fewer than two apps (owner 2026-11-30)")
    # bench 16d OM-c: drawOrder ran only after a change, so a page opened on a one-app orb showed
    # Order / Arrange; the row starts away in the markup and the first load draws it
    prun = js[js.index("function pairedRun()"):js.index("function homeTip")]
    check('<div class="row" id="ordrow" hidden>' in page and "sortApps(); drawOrder(); return loadThemes();" in prun,
          "OM-c: the Order row starts away and the first load decides it by the apps the orb holds")
    for s in ("/timezone", "plus code", "?code=", "8559CWXG"):
        check(s not in page, "the page mentions %r, which §67 removed" % s)
    check("/timezone" not in orb_page_words.built("setup"),
          "the provisioning page still links the retired clock page")

    # om-settings-design §7: hosted mode. Orb Manager embeds this page on its own origin and its
    # relay signs as Orb Manager's pairing; the page learns it from window.orbHosted and then
    # stops signing, keeps no orbpair:v1 and hides what only a phone can use. A HOSTED anywhere
    # else is a phone-path change, and a phone that stops signing is refused by the orb.
    head = page[page.find("<head>"):page.find("</head>")]
    marker = '<meta name="orb-hosted" content="1">'
    check(page.count(marker) == 1 and marker in head,
          "om-settings §7: the built page carries the orb-hosted marker exactly once, inside <head>")
    decl = "var HOSTED = !!(window.orbHosted && window.orbHosted.v === 1);"
    check(js.count(decl) == 1, "om-settings §7: HOSTED is declared once, from window.orbHosted.v === 1")
    check("ORB_NEEDS = s.auth === 1 && !HOSTED;" in js and "ORB_NEEDS = s.auth === 1;" not in js,
          "om-settings §7: hosted, status's auth:1 no longer makes the page sign")

    def bodies(src):
        """Every top-level function's text, brace-matched on a same-length copy whose strings,
        regex literals and comments are blanked, so a brace inside one never counts."""
        blank = lambda m: m.group(0)[0] + " " * (len(m.group(0)) - 2) + m.group(0)[-1]
        mask = re.sub(r'"(?:[^"\\\n]|\\.)*"', blank, src)
        mask = re.sub(r"/(?:[^/\\\n]|\\.)+/[gimsuy]*(?=\.)", blank, mask)
        mask = re.sub(r"(?m)//.*$", lambda m: " " * len(m.group(0)), mask)
        out = {}
        for fm in re.finditer(r"(?m)^function ([A-Za-z_$][\w$]*)\s*\(", mask):
            k, depth = mask.find("{", fm.end()), 0
            for j in range(k, len(mask)):
                depth += {"{": 1, "}": -1}.get(mask[j], 0)
                if depth == 0:
                    out[fm.group(1)] = src[fm.start():j + 1]
                    break
        return out
    fns = bodies(js)
    # inviteLink (v1.9.16 bench 9c): hosted, the invite's QR carries the orb's LAN address
    # hostSize (v1.9.17, bench 16d M8): hosted, the page tells Orb Manager its height
    gated = ["authView", "homeTip", "hostSize", "inviteLink", "loadStatus", "pageBox", "pairedDraw"]
    # editor reads it only to pick the map's tile URL (checked below); it gates no feature
    users = sorted(n for n, b in fns.items() if n != "editor" and re.search(r"\bHOSTED\b", b))
    check(all(n in fns for n in gated + ["orbFetch", "orbSign"]),
          "om-settings §7: the gated functions and the signing path are all found as top-level functions")
    check(users == gated, "om-settings §7: HOSTED gates exactly %s; it is read in %s" % (gated, users))
    check(all("HOSTED" not in fns.get(n, "") and "orbHosted" not in fns.get(n, "") for n in ("orbSign", "orbFetch")),
          "om-settings §7: the phone's signing path (orbSign, orbFetch) never mentions hosted mode")
    check(js.count("orbHosted") == 2 and js.count("orbHosted") == decl.count("orbHosted"),
          "om-settings §7: window.orbHosted is read only in HOSTED's declaration")
    pd = fns.get("pairedDraw", "")
    hb = re.search(r"if \(HOSTED && d\.you && c\.id === d\.you\) \{([^}]*)\}", pd)
    check(hb is not None and "loadPaired()" in hb.group(1)
          and "pairForget" not in hb.group(1) and "authView(" not in hb.group(1),
          "om-settings §7: removing Orb Manager's own row reloads the list, never the pair card")
    check(pd.find("if (HOSTED && d.you") < pd.find("pairForget(); authView(\"unpaired\")"),
          "om-settings §7: the hosted branch is taken before the phone's forget-and-pair branch")
    pbh = fns.get("pageBox", "")
    check(re.search(r"if \(HOSTED\) \{[^}]*return;\s*\}", pbh) is not None
          and pbh.find("if (HOSTED)") < pbh.find('el("button"'),
          "om-settings §7: hosted, the page box returns before it makes the Open button")
    check(re.search(r"^function homeTip\(s\) \{\s*if \(HOSTED\) return;", fns.get("homeTip", "")) is not None,
          "om-settings §7: hosted, homeTip returns at once")
    check('$("keysSec").hidden = !paired || !KEYS_ON || HOSTED;' in fns.get("authView", ""),
          "om-settings §7: hosted, no API keys fold")
    # bench 16d M8: hosted, the page says its height to the parent window (and only hosted), takes
    # the band in view from the parent window only, and keeps its tab bar and question boxes to it
    hs = fns.get("hostSize", "")
    check('if (!HOSTED || !window.parent || window.parent === window) return;' in hs
          and 'window.parent.postMessage({ orbSettings: "size", h: h }, "*");' in hs
          and "Math.ceil(document.body.getBoundingClientRect().height)" in fns.get("hostTall", ""),
          "M8: hosted, the page tells Orb Manager its own height")
    check('if (ev.source !== window.parent || !m || m.orbSettings !== "view") return;' in js
          and 'if (!isFinite(top) || !isFinite(tall) || top < 0 || tall < 0) return;' in js
          and "html.fitted{overflow:hidden}" in src0 and "html.fitted .mask{top:var(--vt,0px);bottom:auto;height:var(--vh,100vh)}" in src0
          and "html.fitted .tabs{top:var(--vt,0px)}" in src0,
          "M8: fitted by the parent's band, the page never scrolls itself and its boxes and tab bar keep to the band")
    check("hostAsking();" in fns.get("ask", "") and "if (on) hostAsking();" in fns.get("mapsModal", ""),
          "M8: a question box or the maps box asks Orb Manager for room first")
    # authView is the one script that writes the Wi-Fi fold; before it runs, the head's early
    # script has already left it out hosted (bench round 2: a hosted page never flashes it)
    check('$("wifiSec").hidden = HOSTED;' in fns.get("authView", "")
          and js.count('$("wifiSec").hidden') == 1,
          "wm-design §4.1: the Wi-Fi fold is shown or hidden by authView's one rule alone")
    src = open(SRC, encoding="utf-8").read()
    words = json.load(open(WORDS, encoding="utf-8"))
    for k in ("orb.settings.paired-you-manager", "orb.settings.paired-remove-manager-ask",
              "orb.settings.removed-manager", "orb.settings.page-in-manager"):
        check('W("%s"' % k in src and k in words and "\u2014" not in words[k]["text"],
              "om-settings §7: the word %s is named in the page and in words.en.json, with no em dash" % k)

    # hosted, the map's tiles come through Orb Manager (the settings origin sends no Referer,
    # which OpenStreetMap's tile policy blocks); on a phone the page asks OpenStreetMap itself
    check('L.tileLayer(HOSTED ? "/orb-tiles/{z}/{x}/{y}.png" : '
          '"https://tile.openstreetmap.org/{z}/{x}/{y}.png",' in src
          and src.count("tile.openstreetmap.org") == 1 and src.count("/orb-tiles/") == 1,
          "om-settings: hosted, the map's tiles come from the same-origin /orb-tiles relay; unhosted, from OpenStreetMap")

    if fails:
        for f in fails:
            print("FAIL  " + f)
        print("FAIL %d/%d settings-page checks" % (checks - len(fails), checks))
        return 1
    print("ok %d/%d settings-page checks" % (checks, checks))
    return 0


sys.exit(main())
