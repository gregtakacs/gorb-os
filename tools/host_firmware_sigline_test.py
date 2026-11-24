#!/usr/bin/env python3
"""host_firmware_sigline_test.py — the firmware tab's signature line, word for word (BF19).

Spec §19: the tab must say whether the firmware it shows is signed with the release key,
in one of four sentences, and say it for every state the hub can answer with. The parser
rules are internal/firmware's Go suite (A19.1, A19.2); what the browser renders is this
file's job (A19.3):

  1 words.en.js carries the four sentences, the release one with {key} as its only
    placeholder, and each sentence is the spec's table with the id replaced by the
    placeholder - so the line a release signature shows is exactly the spec's example
    once the handler's short id is put in.
  2 app.js's sigLine holds a closed table from the handler's four states to those four
    keys: every key in words.en.js, every state firmware.go can answer with, no fifth
    of either, no name shared by two states.
  3 the line is rendered where the build panel is rendered (refreshBuild's firmware
    block), from b.signature, and the text it inserts is escaped - the key id is
    server text, and this page has always refused to paste server text raw.
  4 a state the table does not know renders nothing. A hub too old to answer, or a
    half-deployed one, must not get a sentence guessed at it.
  5 the payload the words depend on exists on the Go side: firmware.go's signature
    object carries state, key and short, short is the id cut to the spec's form
    (8 hex, an ellipsis, 6 hex), and the four states it can send are exactly the four
    sbv2.go defines.

--mutations plants a renamed key, a lost state row, an unescaped line, a guessed
fallback, a placeholder dropped from the sentence and a fifth state in the table; each
must be caught.

Run:  python3 tools/host_firmware_sigline_test.py [--mutations]
"""
import json
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, ".."))
APP = "tools/orb-manager/web/app.js"
WORDS = "tools/orb-manager/web/words.en.js"
HANDLER = "tools/orb-manager/firmware.go"
SBV2 = "tools/orb-manager/internal/firmware/sbv2.go"

# The four states, as the spec's table orders them, with the sentence each shows and
# the word the panel must hold it under.
STATES = [
    ("release", "hub.flash.signed-with-the-release-key",
     "signed with the release key ({key})"),
    ("other-key", "hub.flash.signed-but-not-with-the",
     "signed, but not with the release key: an orb takes it over usb only"),
    ("unsigned", "hub.flash.not-signed-an-orb-takes-it",
     "not signed: an orb takes it over usb only"),
    ("damaged", "hub.flash.its-signature-is-damaged",
     "its signature is damaged"),
]

RESULTS = []


def say(ok, what):
    RESULTS.append((ok, what))
    return ok


def read(path):
    with open(os.path.join(ROOT, path), encoding="utf-8") as f:
        return f.read()


def words_json(src):
    """The words file is one JSON object hung on `window.OrbData["words:hub@en"]`;
    lift the outer braces and parse, which is how api_test reads it too."""
    m = re.search(r'\["words:hub@en"\]\s*=\s*\{', src)
    if not m:
        raise ValueError("no words:hub@en object in the words file")
    start = m.end() - 1
    end = src.rindex("}") + 1
    return json.loads(src[start:end])


def sig_line_body(app):
    m = re.search(r"function sigLine\(sig\) \{[\s\S]*?\n\}", app)
    return m.group(0) if m else ""


def state_table(body):
    """The closed {state: word} table sigLine chooses from, as a list of pairs in
    source order."""
    table = re.search(r"const words = \{([\s\S]*?)\};", body)
    if not table:
        return []
    return re.findall(r'"([a-z-]+)":\s*"(hub\.flash\.[a-z0-9-]+)"', table.group(1))


def go_states(sbv2):
    """The state strings sbv2.go defines, from its const block."""
    return dict(re.findall(r'(Sig\w+)\s*=\s*"([a-z-]+)"', sbv2))


def js_esc(s):
    """The page's esc(), mirrored: each of & < > " becomes its entity."""
    for c, e in (("&", "&amp;"), ("<", "&lt;"), (">", "&gt;"), ('"', "&quot;")):
        s = s.replace(c, e)
    return s


CASES = [
    ("release", "6f4d9937…a513d1"),
    ("other-key", ""),
    ("unsigned", ""),
    ("damaged", ""),
    ("no-such-state", ""),
    ("release", ""),
]


def render_check(files):
    """Run sigLine itself: lift esc and sigLine out of app.js, hand them to node with
    the words file and a W that only substitutes {placeholders}, and read back what
    each state renders. Static checks say the table is right; this says the function
    still does what the table says when it actually runs."""
    app = files[APP]
    esc = re.search(r"function esc\(s\) \{[\s\S]*?\n\}", app)
    body = sig_line_body(app)
    if not say(esc is not None and bool(body), "app.js carries esc() and sigLine() to run"):
        return
    try:
        words = words_json(files[WORDS])
    except Exception as e:  # noqa: BLE001
        say(False, "the render check can load the words file (%s)" % e)
        return
    driver = """
const fs = require("fs");
const WORDS = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
%s
%s
function W(k, vars) {
  let t = WORDS[k].text;
  for (const name in (vars || {})) t = t.split("{" + name + "}").join(vars[name]);
  return t;
}
const cases = [%s];
const out = cases.map(([state, short]) => sigLine({ state, key: "k", short }));
out.push(sigLine({ state: "release", key: "k", short: "<b>x</b>" }));
out.push(sigLine(null));
process.stdout.write(JSON.stringify(out));
""" % (esc.group(0), body,
       ",".join('["%s", "%s"]' % (s, k) for s, k in CASES))
    node = shutil.which("node") or shutil.which("nodejs")
    if not say(node is not None, "node is on PATH to run the render (BUILDING.md: node 20+)"):
        return
    import tempfile
    with tempfile.TemporaryDirectory(prefix="sigline-") as td:
        script = os.path.join(td, "driver.js")
        wordfile = os.path.join(td, "words.json")
        with open(script, "w", encoding="utf-8") as f:
            f.write(driver)
        with open(wordfile, "w", encoding="utf-8") as f:
            json.dump(words, f)
        r = subprocess.run([node, script, wordfile], capture_output=True, text=True, timeout=120)
    if not say(r.returncode == 0, "sigLine runs (%s)" % r.stderr.strip()[:160]):
        return
    lines = json.loads(r.stdout)

    def line_for(state, key=""):
        word = next(k for s, k, _ in STATES if s == state)
        text = words[word]["text"]
        if key:
            text = text.replace("{key}", key)
        return '<br><span class="hint">' + js_esc(text) + "</span>"

    for i, ((state, short), line) in enumerate(zip(CASES, lines[:len(CASES)])):
        if state == "no-such-state":
            say(line == "", "a state the handler does not answer with renders nothing")
        elif state == "release" and not short:
            say(line == "", "a release answer with no id to print renders no line, not a placeholder")
        else:
            say(line == line_for(state, short),
                "the %s line renders as the table's sentence, escaped" % state)
    hostile, nul = lines[len(CASES)], lines[len(CASES) + 1]
    say("<b>" not in hostile and js_esc("<b>x</b>") in hostile,
        "a key id carrying markup is escaped, not pasted")
    say(nul == "", "a payload with no signature object renders no line")


def check(files):
    app, words_src = files[APP], files[WORDS]
    handler, sbv2 = files[HANDLER], files[SBV2]
    try:
        words = words_json(words_src)
    except Exception as e:  # noqa: BLE001 - a words file that will not parse is itself the failure
        say(False, "words.en.js parses (%s)" % e)
        return
    say(True, "words.en.js parses")

    # 1 — the four sentences, word for word.
    for state, key, expected in STATES:
        entry = words.get(key)
        if not say(isinstance(entry, dict) and isinstance(entry.get("text"), str),
                   "%s is an entry with text (state %s)" % (key, state)):
            continue
        text = entry["text"].lower()
        say(text == expected,
            "%s says %r, want the spec's sentence %r" % (key, entry["text"], expected))
        holders = re.findall(r"\{(\w+)\}", entry["text"])
        want = ["key"] if state == "release" else []
        say(holders == want, "%s's placeholders are %s, got %s" % (key, want or "none", holders))

    # 2 — sigLine's closed table.
    body = sig_line_body(app)
    say(bool(body), "app.js defines sigLine(sig)")
    rows = state_table(body)
    got = dict(rows)
    say(len(rows) == len(got), "sigLine's table names no word for two states")
    want = dict((s, k) for s, k, _ in STATES)
    say(got == want, "sigLine's table is the closed state->word map %s, got %s"
        % (sorted(want.items()), sorted(got.items())))
    for state, key in rows:
        say(key in words, "sigLine's %s row points at a word words.en.js holds (%s)" % (state, key))

    # 3 — rendered by the build panel, escaped, and really rendered: run sigLine itself.
    build = re.search(r"async function refreshBuild\(\)[\s\S]*?\n\}", app)
    say(bool(build), "refreshBuild exists")
    if build:
        say("sigLine(b.signature)" in build.group(0),
            "the build panel draws the signature line from b.signature")
    render_check(files)

    # 4 — an unknown state says nothing rather than guessing.
    if body:
        say(re.search(r'if\s*\(!k\)\s*return\s*""\s*;', body) is not None,
            "sigLine returns nothing for a state it does not know")
        say("words[sig.state]" in body,
            "sigLine looks its state up in the table alone - no default sentence")

    # 5 — the payload the words sit on.
    say(re.search(r'"signature":\s*signaturePayload\(', handler) is not None,
        "the firmware payload carries signature via signaturePayload")
    sig_fn = re.search(r"func signaturePayload[\s\S]*?\n\}", handler)
    say(sig_fn is not None, "firmware.go defines signaturePayload")
    if sig_fn:
        for field in ("state", "key", "short"):
            say('"%s":' % field in sig_fn.group(0),
                "the signature object carries %s" % field)
    short_fn = re.search(r"func shortKeyID[\s\S]*?\n\}", handler)
    say(short_fn is not None and 'key[:8] + "…" + key[len(key)-6:]' in short_fn.group(0),
        "shortKeyID cuts the id to the spec's form: 8 hex, an ellipsis, 6 hex")
    states = go_states(sbv2)
    defined = dict((v, k) for k, v in states.items() if k.startswith("Sig") and k != "SigVerdict")
    say(sorted(defined) == sorted(want),
        "sbv2.go defines exactly the four states the table covers, got %s" % sorted(defined))
    say('"state": state' in handler and "state = firmware.SigUnsigned" in handler,
        "the handler sends the state string through unchanged, defaulting a blank to unsigned")


MUTANTS = {
    # name: (file, old, new). Each plants a mistake the checks above exist to catch.
    "a-word-renamed": (APP, '"damaged": "hub.flash.its-signature-is-damaged"',
                       '"damaged": "hub.flash.its-signature-is-broken"'),
    "a-state-line-lost": (APP, '"damaged": "hub.flash.its-signature-is-damaged",\n', ""),
    "an-unescaped-line": (APP, "' + esc(text) + ", "' + text + "),
    "a-guessed-fallback": (APP, 'if (!k) return "";', 'if (!k) k = words.damaged;'),
    "a-placeholder-dropped": (WORDS, "signed with the release key ({key})",
                              "signed with the release key"),
    "a-fifth-state": (APP, '"unsigned": "hub.flash.not-signed-an-orb-takes-it",',
                      '"unsigned": "hub.flash.not-signed-an-orb-takes-it",\n    "suspicious": "hub.flash.not-gorb-os",'),
}


def main():
    files = dict((p, read(p)) for p in (APP, WORDS, HANDLER, SBV2))
    del RESULTS[:]
    check(files)
    fails = [(ok, what) for ok, what in RESULTS if not ok]
    for ok, what in RESULTS:
        if not ok:
            print("FAIL: %s" % what)
    print("%d checks, %d failures" % (len(RESULTS), len(fails)))
    if "--mutations" not in sys.argv:
        return 1 if fails else 0
    if fails:
        sys.exit("the unmutated tree is red")
    rc = 0
    for name, (which, old, new) in MUTANTS.items():
        f2 = dict(files)
        if f2[which].count(old) < 1:
            print("MUT-FAIL stale anchor: %s" % name)
            rc = 1
            continue
        f2[which] = f2[which].replace(old, new, 1)
        del RESULTS[:]
        check(f2)
        mred = [what for ok, what in RESULTS if not ok]
        print("%s %s :: %s" % ("MUT-ESCAPED" if not mred else "MUT-CAUGHT", name,
                               "; ".join(mred)[:160]))
        rc |= 1 if not mred else 0
    return rc


if __name__ == "__main__":
    sys.exit(main())
