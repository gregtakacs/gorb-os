#!/usr/bin/env python3
"""host_news_wasm_test.py: the shipped news module under the orb's own interpreter, every call
held to the firmware's time budget (docs/news-app.md §8).

    python3 tools/host_news_wasm_test.py

The orb gives each entry call 250 ms of wall time (main/app/orb_app_wasm.c
ORB_WASM_CALL_BUDGET_MS; orb_init 1000) and marks an app FAILED after two overruns. v1's first
build parsed a whole feed's stories in one orb_service call and was marked FAILED on Bronze. This
suite runs the news module taken from the shelf container (tools/orb-manager/apps/news.orbapp)
in wasm3 itself (components/wasm3, built for the host with every executed op counted) beside a
fake orb (tools/host_news_wasm_runner.c), and models the orb's clock from the work done:

  - one microsecond per wasm3 op: 1 M ops a second, a floor under the ESP32-S3's speed, so the
    model's calls take longer than the orb's;
  - a fixed charge for each import that does real work on the device (a canvas fill, a line of
    text, a label composed), in the runner's COST_* defines.

The fake serves generated feeds in the measured publishers' shapes and sizes (docs/news-app.md
§2), up to 255 KB, and one past 256 KB that the OS refuses. Fifteen feeds are read, the knob turns
through the list and the summary, the settings change, the app leaves the glass and comes back,
once on its own face and once on the shelf's Scope theme. A call that runs past the budget traps,
as on the orb, and fails the suite; so does any entry call whose worst case is over HALF the
budget, the margin kept for an orb slower than the model or busy elsewhere.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
WASM3 = os.path.join(ROOT, "components", "wasm3", "source")
RUNNER = os.path.join(HERE, "host_news_wasm_runner.c")
SHELF_APP = os.path.join(ROOT, "tools", "orb-manager", "apps", "news.orbapp")
SHELF_THEME = os.path.join(ROOT, "tools", "orb-manager", "themes", "news-scope.orbtheme")
BUDGET_US = 250000           # ORB_WASM_CALL_BUDGET_MS
INIT_BUDGET_US = 1000000     # ORB_WASM_INIT_BUDGET_MS

# ---- feeds in the publishers' shapes (made here, no publisher's words) -------------------------

LOREM = ("The council met on Tuesday to discuss the plan for the harbour, and residents said "
         "they wanted more time to read the proposals before any vote was taken. ")


def item_cdata(i):           # BBC-like: CDATA title and a one-sentence description
    return ("<item><title><![CDATA[Harbour story number %d reopens after repairs]]></title>"
            "<description><![CDATA[%s]]></description><link>https://news.example/a/%d</link>"
            "<guid isPermaLink=\"false\">https://news.example/a/%d#0</guid>"
            "<pubDate>Sat, 28 Nov 2026 0%d:%02d:00 GMT</pubDate>"
            "<media:thumbnail width=\"240\" height=\"135\" url=\"https://news.example/i/%d.jpg\"/></item>\n"
            % (i, LOREM[:120], i, i, i % 10, i % 60, i))


def item_html(i, pad):       # Guardian-like: escaped HTML, categories and media blocks to `pad` bytes
    desc = "&lt;p&gt;" + ("What started as one artist’s answer " + LOREM) * 3 + "&lt;/p&gt; &lt;a href=\"https://paper.example/x\"&gt;Continue reading...&lt;/a&gt;"
    media = "".join("<media:content width=\"%d\" url=\"https://img.example/%d.jpg?width=%d&amp;q=85\">"
                    "<media:credit scheme=\"urn:ebu\">Photograph: A. Person/Example</media:credit></media:content>"
                    % (w, i, w) for w in (140, 460))
    body = ("<item><title>Movement %d that started in a garage spreads across the country</title>"
            "<link>https://paper.example/world/%d</link><description>%s</description>"
            "<category domain=\"https://paper.example/world\">World news</category>"
            "<pubDate>Fri, 27 Nov 2026 %02d:00:56 GMT</pubDate><guid>https://paper.example/world/%d</guid>%s"
            % (i, i, desc, i % 24, i, media))
    fill = max(0, pad - len(body.encode()) - 8)
    return body + "<!-- " + "x" * fill + " -->" + "</item>\n"


def item_content(i, pad):    # NASA-like: description in CDATA and a long content:encoded
    enc = "<div class=\"media\"><figure><img src=\"https://agency.example/big.jpg\"/></figure></div>" + ("<p>" + LOREM + "</p>") * (pad // 180)
    return ("<item><title>Astronaut %d visits the assembly building</title><link>https://agency.example/%d/</link>"
            "<dc:creator><![CDATA[Web Team]]></dc:creator><pubDate>Fri, 27 Nov 2026 15:0%d:00 +0000</pubDate>"
            "<description><![CDATA[%s [&#8230;]]]></description><content:encoded><![CDATA[%s]]></content:encoded></item>\n"
            % (i, i, i % 10, LOREM[:300], enc))


def feed(items):
    return ("<?xml version=\"1.0\" encoding=\"UTF-8\"?><rss version=\"2.0\" xmlns:media=\"http://search.yahoo.com/mrss/\" "
            "xmlns:content=\"http://purl.org/rss/1.0/modules/content/\" xmlns:dc=\"http://purl.org/dc/elements/1.1/\">"
            "<channel><title>Example</title>\n" + "".join(items) + "</channel></rss>\n").encode()


def sized(make, target):
    items, n = [], 0
    while len(feed(items)) < target:
        items.append(make(n))
        n += 1
    return feed(items)


BODIES = {
    "small": lambda: feed([item_cdata(i) for i in range(10)]),                       # NPR, ~5 KB
    "bbc50": lambda: sized(item_cdata, 50 * 1024),                                    # BBC Sport
    "abc85": lambda: sized(lambda i: item_html(i, 3000), 85 * 1024),                 # ABC
    "gdn166": lambda: sized(lambda i: item_html(i, 5900), 166 * 1024),               # Guardian sport
    "nasa191": lambda: sized(lambda i: item_content(i, 19000), 191 * 1024),          # NASA
    "max255": lambda: sized(lambda i: item_html(i, 6000), 255 * 1024)[:255 * 1024 - 20] + b"</channel></rss>\n",
    "over": lambda: sized(lambda i: item_html(i, 6000), 300 * 1024),                 # refused by the OS
}
# The feeds read with every publisher and Top stories, World, Sport and Space picked (the runner's
# settings), and the body each is served.
SERVE = {
    "https://feeds.bbci.co.uk/news/rss.xml": "bbc50",
    "https://feeds.npr.org/1001/rss.xml": "small",
    "https://www.cbc.ca/webfeed/rss/rss-topstories": "small",
    "https://www.abc.net.au/news/feed/51120/rss.xml": "abc85",
    "https://feeds.bbci.co.uk/news/world/rss.xml": "bbc50",
    "https://www.theguardian.com/world/rss": "max255",
    "https://feeds.npr.org/1004/rss.xml": "small",
    "https://www.cbc.ca/webfeed/rss/rss-world": "over",
    "https://feeds.bbci.co.uk/sport/rss.xml": "bbc50",
    "https://www.theguardian.com/uk/sport/rss": "gdn166",
    "https://feeds.npr.org/1055/rss.xml": "small",
    "https://www.cbc.ca/webfeed/rss/rss-sports": "small",
    "https://www.abc.net.au/news/feed/45924/rss.xml": "abc85",
    "https://www.nasa.gov/news-release/feed/": "nasa191",
    "https://feeds.npr.org/1026/rss.xml": "small",
}


def build(tmp):
    src = os.path.join(tmp, "wasm3")
    shutil.copytree(WASM3, src)
    info = os.path.join(src, "m3_info.c")
    text = open(info).read()
    anchor = "void ProfileHit (cstr_t i_operationName)\n{"
    if text.count(anchor) != 1:
        sys.exit("FAIL wasm3's ProfileHit moved: the op counter cannot be patched in")
    open(info, "w").write(text.replace(anchor, anchor + "\n    extern uint64_t g_ops; g_ops++; return;", 1))
    exe = os.path.join(tmp, "runner")
    cmd = ["gcc", "-O2", "-w", "-Dd_m3EnableOpProfiling=1", "-Dd_m3ProfilerSlotMask=0xFFFFF", "-I", src,
           RUNNER] + sorted(os.path.join(src, f) for f in os.listdir(src) if f.endswith(".c")) + ["-lm", "-o", exe]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        print("COMPILE FAILED\n" + r.stderr[-3000:])
        return None
    return exe


def module(tmp):
    import orbapp
    raw = open(SHELF_APP, "rb").read()
    h = orbapp.parse_header(raw)
    p = os.path.join(tmp, "news.wasm")
    open(p, "wb").write(raw[h["code_off"]:h["code_off"] + h["code_size"]])
    return p


def theme_files(tmp, path=SHELF_THEME, tag="shelf"):
    import orbbundle as ob
    import theme_schema as ts
    _h, secs = ob.read_bundle(path)
    els, spr, art = secs[0]["blob"]["elements"], secs[0]["blob"]["sprites"], secs[0]["art"]
    rows, vals, ver = [], None, 1
    for e in els:
        c = int(e["class"])
        if c == ts.CLASS_AUX:
            rows.append("%d %d %d %d %d %d %d %d" % tuple(int(e[k]) for k in ("slot", "kind", "x", "y", "w", "h", "pivot_x", "pivot_y")))
        if c == 11:
            sp = spr[int(e["frame0"])]
            vals = bytes(art[sp["off"]:sp["off"] + sp["size"]])
            ver = int(e["src"])
    rp, vp = os.path.join(tmp, tag + "-rows.txt"), os.path.join(tmp, tag + "-values.bin")
    open(rp, "w").write("\n".join(rows) + "\n")
    open(vp, "wb").write(vals)
    return rp, vp, str(ver)


def editor_theme(tmp):
    """A theme the news editor bakes that the shelf's does not exercise: the masthead's own word
    (values layout 2) and the summary in a face of its own (labels 31..34 carry it). Baked by the
    editor's own news-bake.js under node; None where there is no node."""
    node = shutil.which("node")
    if not node:
        return None
    out = os.path.join(tmp, "editor-own.orbtheme")
    r = subprocess.run([node, os.path.join(ROOT, "apps", "news", "editor", "_selftest", "bake_variant.js"), out,
                        '{"masthead": {"text": "The Daily Orb"}, "card": {"face": "DejaVu Serif"}}'],
                       capture_output=True, text=True, timeout=600)
    if r.returncode or not os.path.exists(out):
        print("FAIL the editor's variant did not bake: " + (r.stdout + r.stderr)[-800:])
        return False
    return out


def check_links():
    """The runner binds each import with the signature apps/sdk/binds.json says the OS binds."""
    import json
    binds = json.load(open(os.path.join(ROOT, "apps", "sdk", "binds.json")))["binds"]
    bad = 0
    for name, sig in re.findall(r'\{"([a-z_0-9]+)", "([^"]+)", f_', open(RUNNER).read()):
        if binds.get(name) != sig:
            print("FAIL the runner binds %s as %s, the OS as %s" % (name, sig, binds.get(name)))
            bad += 1
    return bad


def run(exe, wasm, feeds, theme, what, themed=False):
    args = [exe, wasm, feeds] + (list(theme) if theme else [])
    r = subprocess.run(args, capture_output=True, text=True, timeout=1800)
    out = r.stdout
    fails = 0
    traps = [ln for ln in out.splitlines() if ln.startswith(("TRAP", "TRUNC"))]
    for ln in traps:
        print("FAIL %s: %s" % (what, ln))
    fails += bool(traps) or r.returncode != 0
    worst = {}
    for ln in out.splitlines():
        if ln.startswith("CALL "):
            _, name, calls, us, _ops = ln.split()
            worst[name] = (int(calls), int(us))
            budget = INIT_BUDGET_US if name == "orb_init" else BUDGET_US
            if int(us) > budget // 2:
                print("FAIL %s: %s's worst call took %.1f ms in the model, over half the %d ms budget"
                      % (what, name, int(us) / 1000, budget // 1000))
                fails += 1
    logs = [ln[4:] for ln in out.splitlines() if ln.startswith("LOG ")]
    reqs = [ln[4:] for ln in out.splitlines() if ln.startswith("REQ ")]
    read = {m.group(1) for ln in logs for m in [re.search(r"news: (.+?): HTTP 200, \d+ stories", ln)] if m}
    if len(read) < 14:
        print("FAIL %s: %d feeds read, want the 14 that fit: %s" % (what, len(read), sorted(read)))
        fails += 1
    if not any("too big to read" in ln for ln in logs):
        print("FAIL %s: the feed past 256 KB was not reported too big" % what)
        fails += 1
    if themed and not any("the theme's labels" in ln for ln in logs):
        print("FAIL %s: the app did not bind the theme: %s" % (what, [ln for ln in logs if "theme" in ln][:3]))
        fails += 1
    if not worst.get("orb_service") or worst["orb_service"][0] < 1000:
        print("FAIL %s: the scenario did not run (%r)" % (what, worst))
        fails += 1
    print("%s %s: %d requests, %d feeds read; worst call (ms, model): %s" % (
        "ok  " if not fails else "FAIL", what, len(reqs), len(read),
        ", ".join("%s %.1f" % (k, v[1] / 1000) for k, v in sorted(worst.items(), key=lambda kv: -kv[1][1]))))
    if fails:
        print("\n".join(out.splitlines()[-30:]))
    return fails


def main():
    fails = check_links()
    with tempfile.TemporaryDirectory(prefix="news-wasm.") as tmp:
        exe = build(tmp)
        if not exe:
            return 1
        wasm = module(tmp)
        paths = {}
        for k, make in BODIES.items():
            p = os.path.join(tmp, k + ".xml")
            open(p, "wb").write(make())
            paths[k] = p
        print("bodies: " + ", ".join("%s %d KB" % (k, os.path.getsize(p) // 1024) for k, p in paths.items()))
        feeds = os.path.join(tmp, "feeds.tsv")
        with open(feeds, "w") as f:
            for url, k in SERVE.items():
                f.write("%s\t200\t0\t%s\t%s\n" % (url, paths[k], '"n1"' if "nasa" in url else "-"))
        fails += run(exe, wasm, feeds, None, "own face")
        fails += run(exe, wasm, feeds, theme_files(tmp), "Scope theme", themed=True)
        own = editor_theme(tmp)
        if own is False:
            fails += 1
        elif own:
            fails += run(exe, wasm, feeds, theme_files(tmp, own, "own"), "an editor theme (its own masthead, the summary's own labels)", themed=True)
        else:
            print("skip an editor theme: no node here to bake one")
    print("host_news_wasm_test: %s" % ("FAILED" if fails else "all passed"))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
