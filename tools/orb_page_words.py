#!/usr/bin/env python3
"""orb_page_words.py — the orb's own pages get their words at build time (words-all, B25/B26).

    orb_page_words.py inline <page.html> <words.en.json> <out.html>   one page, its words filled in
    orb_page_words.py --check [<words.en.json>]                       both pages against the words

The orb's two pages (main/net/settings.html, the connected orb's; main/net/setup.html, the setup
boot's) keep no English of their own: every sentence is an entry of main/net/words.en.json, and the
source names its key. The build fills the English in before the page is gzipped and embedded, so
the image carries the same English bytes it always did, with no lookup at run time and no words
file on the orb. Three forms in a page's source:

  {{orb.settings.key}}     in markup (a text, a double-quoted attribute's value): the entry's English,
                           HTML-escaped (& < >, and " in an attribute), so a text reads byte for byte
  W("orb.settings.key")    in a script: the key literal becomes the entry's English as a JS string
  W("orb.settings.key", {name: v})   literal (a plural entry, a {one, other} object); the page's own
                           small W(s, vars) fills {name} from vars and picks a plural by vars.n
  /*orb.err*/{}            in a script: an object {code: English} of every orb.err.<code> entry, the
                           firmware's coded refusals, which the page's orbSaid(j) draws by j.code
  {{# a note }}            a build-time comment: removed, never sent (the setup page's notes)

A page draws only its own entries and the shared ones: settings.html orb.settings.* and orb.page.*,
setup.html orb.setup.* and orb.page.*. --check refuses a key no entry has, an entry no page uses
(orb.err.* excepted: the table carries them all), an entry whose text is not a sentence the page's W
can fill (a brace that is not a {lowercase} placeholder, a plural without one/other), a key the
build did not replace, and a words file that is not strict JSON (a key twice included). A refusal
is one line naming the page, the key and the reason, and nothing is written.
"""
import html
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
NET = os.path.join(ROOT, "main", "net")
WORDS = os.path.join(NET, "words.en.json")
PAGES = {"settings": os.path.join(NET, "settings.html"), "setup": os.path.join(NET, "setup.html")}

KEY = r"orb\.(?:settings|setup|page|boot|link|lic|glass|err)\.[a-z0-9]+(?:[._-][a-z0-9]+)*"
KEY_RE = re.compile(r"^" + KEY + r"$")
MARK_RE = re.compile(r"\{\{(" + KEY + r")\}\}")
W_RE = re.compile(r"\bW\(\s*([\"'])(" + KEY + r")\1")
ERR_MARK = "/*orb.err*/{}"
NOTE_LINE_RE = re.compile(r"^[ \t]*\{\{#.*?\}\}[ \t]*(?:\n|\Z)", re.S | re.M)   # a note on lines of its own
NOTE_RE = re.compile(r"\{\{#.*?\}\}", re.S)
SCRIPT_RE = re.compile(r"(<script\b[^>]*>)(.*?)(</script>)", re.S | re.I)
HOLE_RE = re.compile(r"\{([a-z]+)\}")


class Refused(Exception):
    pass


def _pairs(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise Refused("the words file names %r twice" % k)
        out[k] = v
    return out


def holes(text):
    """The {placeholders} of one form, refusing a brace that is not one."""
    bare = HOLE_RE.sub("", text)
    # a quoted JSON shape the sentence quotes ({"tilejson":URL}) is text W leaves alone; a brace
    # pair with no quote inside reads as a placeholder mistyped ({Name}, {first_name}), and an
    # unpaired brace as a broken one
    if re.search(r'\{[^{}"]*\}', bare) or bare.count("{") != bare.count("}"):
        raise Refused("a brace that is not a {lowercase} placeholder")
    return set(HOLE_RE.findall(text))


def check_entry(key, ent):
    if not KEY_RE.match(key):
        raise Refused("%s: not a key of the orb's pages (orb.settings|setup|page|err.<slug>)" % key)
    if not isinstance(ent, dict) or set(ent) != {"text"}:
        raise Refused("%s: an entry is {\"text\": ...} and nothing else" % key)
    t = ent["text"]
    forms = [t] if isinstance(t, str) else None
    if isinstance(t, dict):
        if set(t) != {"one", "other"} or not all(isinstance(v, str) for v in t.values()):
            raise Refused("%s: a plural is {\"one\": ..., \"other\": ...}" % key)
        forms = [t["one"], t["other"]]
    if forms is None or not all(f.strip() for f in forms):
        raise Refused("%s: the text is empty or not a string" % key)
    try:
        for f in forms:
            holes(f)
    except Refused as e:
        raise Refused("%s: %s" % (key, e))


def load(path=WORDS):
    try:
        with open(path, encoding="utf-8") as f:
            words = json.load(f, object_pairs_hook=_pairs)
    except ValueError as e:
        raise Refused("%s is not JSON: %s" % (os.path.relpath(path, ROOT), e))
    if not isinstance(words, dict):
        raise Refused("the words file is one object of entries")
    for k, v in words.items():
        check_entry(k, v)
    return words


def js_literal(v):
    """The English as a JS literal that cannot end the <script> it sits in."""
    s = json.dumps(v, ensure_ascii=False, separators=(",", ":"))
    return s.replace("</", "<\\/").replace("<!--", "<\\!--").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def mine(page, key):
    return key.startswith("orb.page.") or key.startswith("orb.%s." % page)


def inline(src, words, page, used=None):
    """The page with its words in. used (a set) gathers the keys it named."""
    used = set() if used is None else used
    text = NOTE_RE.sub("", NOTE_LINE_RE.sub("", src))

    def entry(key):
        if key not in words:
            raise Refused("%s: no entry %s in the words file" % (page, key))
        if not key.startswith("orb.err.") and not mine(page, key):
            raise Refused("%s: %s is another page's entry" % (page, key))
        used.add(key)
        return words[key]["text"]

    def markup(part):
        def one(m):
            t = entry(m.group(1))
            if not isinstance(t, str) or holes(t):
                raise Refused("%s: %s fills markup, so it can have no plural and no placeholder" % (page, m.group(1)))
            where = place(part, m.start())
            if where == "text":                      # a text node: the English as it always read
                return html.escape(t, quote=False)
            if where == '"':                          # a double-quoted attribute value
                return html.escape(t, quote=False).replace('"', "&quot;")
            raise Refused("%s: %s sits in a %s attribute value; a key's attribute is written in double quotes"
                          % (page, m.group(1), "single-quoted" if where == "'" else "bare"))
        out = MARK_RE.sub(one, part)
        if "{{" in out:
            raise Refused("%s: a {{ in the markup that is not a key: %r" % (page, out[out.index("{{"):][:60]))
        return out

    def script(part):
        out = W_RE.sub(lambda m: "W(" + js_literal(entry(m.group(2))), part)
        if ERR_MARK in out:
            table = {k[len("orb.err."):]: v["text"] for k, v in sorted(words.items()) if k.startswith("orb.err.")}
            used.update("orb.err." + c for c in table)
            out = out.replace(ERR_MARK, js_literal(table))
        left = re.search(r"\bW\(\s*[\"']orb\.|\{\{|/\*orb\.err\*/", out)
        if left:
            raise Refused("%s: a key the build did not replace: %r" % (page, out[left.start():][:60]))
        return out

    parts, at = [], 0
    for m in SCRIPT_RE.finditer(text):
        parts.append(markup(text[at:m.start()]))
        parts.append(m.group(1) + script(m.group(2)) + m.group(3))
        at = m.end()
    parts.append(markup(text[at:]))
    return "".join(parts)


def place(part, at):
    """Where offset at of a markup run sits: "text", or inside a tag in a '"' / "'" value, or "bare"."""
    lt = part.rfind("<", 0, at)
    if lt < 0 or part.rfind(">", 0, at) > lt:
        return "text"
    q = None
    for i in range(lt, at):
        c = part[i]
        if q:
            if c == q:
                q = None
        elif c in "\"'":
            q = c
    return q or "bare"


def page_name(path):
    n = os.path.splitext(os.path.basename(path))[0]
    if n not in PAGES:
        raise Refused("%s: not one of the orb's pages (%s)" % (path, ", ".join(sorted(PAGES))))
    return n


def built(name, words_path=WORDS):
    """One page as the build sends it: what the host tests read where they check its words."""
    with open(PAGES[name], encoding="utf-8") as f:
        return inline(f.read(), load(words_path), name)


def check(words_path=WORDS, pages=PAGES):
    words = load(words_path)
    used = {}
    for name, path in sorted(pages.items()):
        with open(path, encoding="utf-8") as f:
            u = set()
            inline(f.read(), words, name, u)
            used[name] = u
    every = set().union(*used.values())
    # orb.boot.* are the dial's stage sentences (v192 §2), orb.link.* the link/Studio Mode notes
    # (v192 §6) and orb.lic.* the paid-app licence words (M1f): the firmware reads them, pages do not.
    # orb.glass.* are the same case one slice later (wm-design §3.3): the moved card and the paired
    # note are drawn by the firmware, which keeps a compiled-in C copy of them (orb_wtry.c).
    idle = sorted(k for k in words if k not in every and not k.startswith("orb.err.")
                  and not k.startswith("orb.boot.") and not k.startswith("orb.link.")
                  and not k.startswith("orb.lic.") and not k.startswith("orb.glass."))
    if idle:
        raise Refused("entries no page uses: %s" % ", ".join(idle[:12]))
    return words, used


def main(argv):
    try:
        if argv[:1] == ["inline"] and len(argv) == 4:
            src, wpath, out = argv[1:]
            with open(src, encoding="utf-8") as f:
                page = inline(f.read(), load(wpath), page_name(src))
            tmp = out + ".tmp"
            with open(tmp, "w", encoding="utf-8", newline="") as f:
                f.write(page)
            os.replace(tmp, out)
            return 0
        if argv[:1] == ["--check"] and len(argv) <= 2:
            words, used = check(argv[1] if len(argv) == 2 else WORDS)
            n = {p: len([k for k in u if not k.startswith("orb.err.")]) for p, u in used.items()}
            print("PASS orb page words: %d entries (%d orb.err), %s" % (
                len(words), len([k for k in words if k.startswith("orb.err.")]),
                ", ".join("%s.html names %d" % (p, n[p]) for p in sorted(n))))
            return 0
    except (Refused, OSError) as e:
        print("FAIL %s" % e)
        return 1
    print(__doc__.split("\n\n")[1], file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
