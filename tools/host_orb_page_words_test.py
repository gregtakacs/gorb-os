#!/usr/bin/env python3
"""words-all: tools/orb_page_words.py, the build step that gives the orb's two pages their words.

    python3 tools/host_orb_page_words_test.py

  real      both pages build against main/net/words.en.json, --check passes, and the built
            pages carry no key, no note and no table marker; the CMake step runs the tool
            on both pages before the gzip and the TEXT embed
  fill      {{key}} in a text and in a double-quoted attribute, W("key") and W("key", vars)
            in a script, a plural, the orb.err table, a {{# note }} gone
  escape    English that would break the page stays text: & < > in markup, " in an attribute,
            </script> and <!-- and U+2028 inside a script literal, and the result parses back
            to the same English
  refuse    a hostile words file or page, each for its own reason, and nothing written: a key
            with no entry, another page's key, a brace that is no placeholder, an uppercase
            placeholder, a plural without other, a plural or a placeholder in markup, a key in a
            single-quoted or bare attribute, a key twice in the words file, an entry with more
            than text, an unknown key prefix, a {{ the build does not know, an unused entry
"""
import json
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import orb_page_words as opw  # noqa: E402

TOOL = os.path.join(ROOT, "tools", "orb_page_words.py")
fails = []
npass = 0


def ok(cond, name):
    global npass
    print(("ok    " if cond else "FAIL  ") + name)
    if cond:
        npass += 1
    else:
        fails.append(name)


def refused(fn, want):
    try:
        fn()
    except opw.Refused as e:
        return re.search(want, str(e)) is not None, str(e)
    return False, "not refused"


def real():
    words, used = opw.check()
    ok(len(used["settings"]) > 300 and len(used["setup"]) > 50,
       "--check: every key of both pages has an entry and every entry a page (%d, %d)"
       % (len(used["settings"]), len(used["setup"])))
    for name in ("settings", "setup"):
        page = opw.built(name)
        left = re.findall(r"\{\{|W\(\s*[\"']orb\.|/\*orb\.err\*/", page)
        ok(not left, "the built %s page carries no key, note or marker (%s)" % (name, left[:3]))
        table = re.search(r"var ORB_ERR\s*=\s*(\{.*?\});", page)
        ok(table is not None and json.loads(table.group(1)).get("unpaired") == words["orb.err.unpaired"]["text"],
           "the built %s page's orb.err table holds the firmware's codes in their words" % name)
    cm = open(os.path.join(ROOT, "main", "CMakeLists.txt"), encoding="utf-8").read()
    inl, gz = cm.find("orb_page_words}\" inline"), cm.find("gzip.compress")
    ok(0 <= inl < gz and '"${CMAKE_CURRENT_BINARY_DIR}/setup.html" TEXT' in cm
       and 'DEPENDS "${CMAKE_CURRENT_SOURCE_DIR}/net/${nm}" "${orb_words}" "${orb_page_words}"' in cm,
       "the build fills both pages' words in (rebuilt on a page, a word or the tool) before the gzip and the TEXT embed")
    rc = subprocess.run([sys.executable, TOOL, "--check"], capture_output=True, text=True)
    ok(rc.returncode == 0 and rc.stdout.startswith("PASS"), "the CLI's --check passes: " + rc.stdout.strip()[:100])


WORDS = {
    "orb.page.hi": {"text": "Hello & <welcome>"},
    "orb.settings.q": {"text": 'Say "yes"'},
    "orb.settings.js": {"text": "a </script><!--   \"x\" \\ end"},
    "orb.settings.who": {"text": "Pair {name}'s phone"},
    "orb.settings.days": {"text": {"one": "{n} day", "other": "{n} days"}},
    "orb.err.unpaired": {"text": "pair with this orb first"},
}
PAGE = ("<title>{{orb.page.hi}}</title>\n{{# a note, never sent }}\n<input placeholder=\"{{orb.settings.q}}\">"
        "<p>x{{# inline note }}y</p><script>var a = W(\"orb.settings.js\"), b = W('orb.settings.who', { name: n }),"
        " c = W(\"orb.settings.days\", { n: 2 }), E = /*orb.err*/{};</script>")


def fill():
    out = opw.inline(PAGE, WORDS, "settings")
    ok(out.startswith("<title>Hello &amp; &lt;welcome&gt;</title>\n<input"), "a text's English, & < > escaped, and a note's whole line gone")
    ok('placeholder="Say &quot;yes&quot;"' in out, 'an attribute\'s English, its " escaped')
    ok("<p>xy</p>" in out, "an inline note leaves nothing")
    js = re.search(r"<script>(.*)</script>", out, re.S).group(1)
    ok("</script" not in js and "<!--" not in js and " " not in js, "a literal cannot end the script or open a comment")
    node = subprocess.run(["node", "-e", "var n = 'Ann', W = function (s) { return s; };" + js +
                           "; process.stdout.write(JSON.stringify([a, b, c, E]))"], capture_output=True, text=True) \
        if subprocess.run(["sh", "-c", "command -v node"], capture_output=True).returncode == 0 else None
    if node is None:
        print("SKIP  the built literals' round trip (no node)")
    else:
        got = json.loads(node.stdout or "null")
        ok(got == [WORDS["orb.settings.js"]["text"], "Pair {name}'s phone", {"one": "{n} day", "other": "{n} days"},
                   {"unpaired": "pair with this orb first"}],
           "the built literals read back as the words file's English (both quote styles of key, a plural, the table)")


def refuse():
    def inl(page, words=None, name="settings"):
        return lambda: opw.inline(page, WORDS if words is None else words, name)
    cases = [
        ("a key with no entry", inl("<p>{{orb.settings.gone}}</p>"), r"no entry orb\.settings\.gone"),
        ("another page's key", inl("<p>{{orb.setup.x}}</p>", {"orb.setup.x": {"text": "X"}}), r"another page's entry"),
        ("a plural in markup", inl("<p>{{orb.settings.days}}</p>"), r"no plural and no placeholder"),
        ("a placeholder in markup", inl("<p>{{orb.settings.who}}</p>"), r"no plural and no placeholder"),
        ("a key in a single-quoted attribute", inl("<b title='{{orb.page.hi}}'>"), r"single-quoted"),
        ("a key in a bare attribute", inl("<b title={{orb.page.hi}}>"), r"bare"),
        ("a {{ the build does not know", inl("<p>{{orb.settings.Bad}}</p>"), r"not a key"),
        ("a script key it did not replace", inl("<script>W(\"orb.settings.Bad\")</script>"), r"did not replace"),
    ]
    for name, fn, want in cases:
        hit, why = refused(fn, want)
        ok(hit, "refused: %s (%s)" % (name, why[:90]))
    entries = [
        ("a brace that is no placeholder", {"orb.settings.a": {"text": "a {b c}"}}, r"brace"),
        ("an uppercase placeholder", {"orb.settings.a": {"text": "a {Name}"}}, r"brace"),
        ("a lone brace", {"orb.settings.a": {"text": "a } b"}}, r"brace"),
        ("a plural without other", {"orb.settings.a": {"text": {"one": "x"}}}, r"plural"),
        ("an entry with more than text", {"orb.settings.a": {"text": "x", "hint": "y"}}, r"nothing else"),
        ("an empty text", {"orb.settings.a": {"text": "  "}}, r"empty"),
        ("an unknown prefix", {"orb.kit.a": {"text": "x"}}, r"not a key"),
    ]
    with tempfile.TemporaryDirectory() as d:
        for name, words, want in entries:
            p = os.path.join(d, "w.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump(words, f)
            hit, why = refused(lambda: opw.load(p), want)
            ok(hit, "refused words: %s (%s)" % (name, why[:90]))
        p = os.path.join(d, "dup.json")
        with open(p, "w", encoding="utf-8") as f:
            f.write('{"orb.settings.a": {"text": "x"}, "orb.settings.a": {"text": "y"}}')
        hit, why = refused(lambda: opw.load(p), r"twice")
        ok(hit, "refused words: a key twice (%s)" % why[:90])
        # an entry no page names: --check over a pair of pages that leave one out
        for nm, body in (("settings", "<p>{{orb.page.hi}}</p>"), ("setup", "<p>x</p>")):
            with open(os.path.join(d, nm + ".html"), "w", encoding="utf-8") as f:
                f.write(body)
        wp = os.path.join(d, "words.json")
        with open(wp, "w", encoding="utf-8") as f:
            json.dump({"orb.page.hi": {"text": "Hi"}, "orb.setup.idle": {"text": "never said"},
                       "orb.err.x": {"text": "a code's words"}}, f)
        pages = {n: os.path.join(d, n + ".html") for n in ("settings", "setup")}
        hit, why = refused(lambda: opw.check(wp, pages), r"no page uses: orb\.setup\.idle$")
        ok(hit, "refused: an entry no page uses, an orb.err entry excepted (%s)" % why[:90])
        # and the CLI writes nothing for a page it refuses
        out = os.path.join(d, "out.html")
        rc = subprocess.run([sys.executable, TOOL, "inline", os.path.join(d, "settings.html"),
                             os.path.join(d, "dup.json"), out], capture_output=True, text=True)
        ok(rc.returncode == 1 and rc.stdout.startswith("FAIL") and not os.path.exists(out),
           "the CLI refuses with one FAIL line and writes nothing (%s)" % rc.stdout.strip()[:80])


real()
fill()
refuse()
if fails:
    print("FAIL %d of %d orb page words checks" % (len(fails), npass + len(fails)))
    sys.exit(1)
print("ok %d/%d orb page words checks" % (npass, npass))
