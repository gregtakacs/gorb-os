#!/usr/bin/env python3
"""host_om_words_test.py — the OM F3 glass words, pinned byte for byte (docs/specs/om-fw-design.md §2).

Every word the fetch-and-confirm flow shows on the glass lives in main/net/words.en.json as an
orb.link.* entry, with a C copy in the pure table inside main/net/orb_studio_core.c. This pins
the two to each other IN BOTH DIRECTIONS (the idiom of host_link_pill_test.py and the five
sentences section of host_ota_stage_test.py): the table's keys are exactly the pinned set, every
C text is exactly the json text, and every json text is exactly the pinned word — so a drift
either way, or an extra or missing key either way, fails here.

Run with --mutations to check the checks: each mutant breaks one promise in a copy of the
sources held in memory (no file is touched) and the battery must go red for it.

    python3 tools/host_om_words_test.py [--mutations]
"""
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CORE = os.path.join(ROOT, "main", "net", "orb_studio_core.c")
WORDS = os.path.join(ROOT, "main", "net", "words.en.json")
MUTATE = "--mutations" in sys.argv

# The pinned set, spelled out a third time so neither file can drift this test alone: the glass
# words, then (review F6) the work reports' sentences, which reach the site and stay its bytes.
PIN = {
    "orb.link.add-app-title": "Add app?",
    "orb.link.add-app": "A site wants to add APPNAME (VERSION). Caps: {caps}. Confirm on the orb.",
    "orb.link.add-app-nothing": "The site's app file could not be read. Nothing was changed.",
    "orb.link.update-app-title": "Update app?",
    "orb.link.update-app": "A site wants to update APPNAME to VERSION. Caps: {caps}. Confirm on the orb.",
    "orb.link.firmware-title": "New firmware?",
    "orb.link.firmware": "Firmware VERSION is offered ({size}). Confirm on the orb.",
    "orb.link.work-not-newer": "That is not newer than the firmware already here.",
    "orb.link.work-not-now": "The update was not confirmed. Nothing was changed.",
    "orb.link.work-no-slot": "The orb has no free app slot. Nothing was changed.",
    "orb.link.work-no-room": "The card has no room for that. Nothing was changed.",
    "orb.link.work-gone": "The site no longer offers that.",
    "orb.link.work-app-not-newer": "That is not newer than the app already here.",
    "orb.link.work-broke-off": "the download broke off",
    "orb.link.work-site-refused": "the site refused the download",
    "orb.link.work-damaged": "the download was damaged",
    "orb.link.work-no-memory": "the orb is short on memory",
    "orb.link.work-ota-busy": "the orb is already taking an update",
    "orb.link.work-install-busy": "the orb is busy with another install",
    "orb.link.work-not-app": "not a valid app file",
    "orb.link.work-refused": "the orb refused",
    "orb.link.work-other-app": "That file is another app, not this one. Nothing was changed.",
    # v1.9.10 (bench v1.9.9 B2): the one update question, the pill's counter, the busy site
    "orb.link.updates-title": "UPDATES",
    "orb.link.updates-apps-fw": "Update APPS and firmware VERSION? The orb restarts once.",
    "orb.link.updates-apps": "Update APPS? The orb may restart once.",
    "orb.link.updates-fw": "Update the firmware to VERSION? The orb restarts once.",
    "orb.link.updates-fw-cable": "Firmware VERSION needs the cable (/setup).",
    "orb.link.updates-count": "COUNT apps",
    "orb.link.pill-step": "update {x}/{n}",
    "orb.link.pill-fw-step": "firmware {x}/{n}",
    "orb.link.work-site-busy": "the site was busy; the orb asks again later",
    # v1916 (app-platform-plan §72): what a kept app says, and a theme file for another app
    "orb.link.seed-has-app": "this orb already has APPNAME",
    "orb.link.seed-removed": "APPNAME was removed from this orb, so the seed left it off",
    "orb.link.seed-newer": "this orb has a newer APPNAME than the seed",
    "orb.link.seed-theme-other-app": "that theme file is for another app; nothing was worn",
    # D53 (app-platform-plan §0.17): the approved firmware's restart notice and its cancel report
    "orb.link.fw-notice-title": "Firmware update",
    "orb.link.fw-notice": "Restarting to update in 10 s. Turn to cancel.",
    "orb.link.work-cancelled": "The restart was cancelled on the orb. Nothing was changed.",
}

# Review F6: the sentences a work report (or a firmware fetch) sends the site, moved out of
# orb_studio.c into the table. The lower-case ones keep the exact bytes the site already saw.
REPORT_WORDS = dict((k, PIN[k]) for k in (
    "orb.link.work-app-not-newer", "orb.link.work-broke-off", "orb.link.work-site-refused",
    "orb.link.work-damaged", "orb.link.work-no-memory", "orb.link.work-ota-busy",
    "orb.link.work-install-busy", "orb.link.work-not-app", "orb.link.work-refused",
    "orb.link.work-other-app"))

FAILS = []
RAN = [0]


def say(cond, msg):
    RAN[0] += 1
    if not cond:
        FAILS.append(msg)
        print("  FAIL  %s" % msg)


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def word_table(core_src):
    """{json key: text} out of the pure s_link_words table in the core, in source order."""
    m = re.search(r"s_link_words\[\]\s*=\s*\{(.*?)\};", core_src, re.S)
    if not m:
        return {}
    return dict((k, v) for k, v in re.findall(r'\{\s*"(orb\.link\.[a-z0-9-]+)",\s*"((?:[^"\\]|\\.)*)"\s*\}', m.group(1)))


def all_checks(core_src, words_obj, glue_src):
    table = word_table(core_src)
    say(bool(table), "the core holds the s_link_words table")
    say(sorted(table) == sorted(PIN),
        "the C table is exactly the pinned %d, nothing extra or missing (%d)" % (len(PIN), len(table)))
    # the other direction for the json: every word of this flow's families is a pinned one
    # (the ota-*, row-* and studio-* entries are other tests' pins)
    fam = ("orb.link.work-", "orb.link.add-app", "orb.link.update-app", "orb.link.firmware",
           "orb.link.updates-", "orb.link.pill-", "orb.link.seed-", "orb.link.fw-")
    extra = sorted(k for k in words_obj if k.startswith(fam) and k not in PIN)
    say(not extra, "words.en.json holds no unpinned word of this flow%s" % ("" if not extra else " (%s)" % ", ".join(extra)))
    for key, text in sorted(PIN.items()):
        say(table.get(key) == text, "the C table says %r for %s" % (text, key))
        say(words_obj.get(key, {}).get("text") == text, "words.en.json says %r for %s" % (text, key))
        e = words_obj.get(key)
        say(isinstance(e, dict) and sorted(e) == ["text"], "%s carries only the text key, house style" % key)

    # v1.9.10: the prompt is the updates-* words, every one read by key, and no knob words of
    # its own (the card's hint line says press and turn)
    pr = core_src[core_src.find("void orb_studio_core_prompt("):]
    pr = pr[:pr.find("\n}\n") + 3]
    for k in ("orb.link.updates-apps-fw", "orb.link.updates-apps", "orb.link.updates-fw",
              "orb.link.updates-fw-cable", "orb.link.updates-count"):
        say('"%s"' % k in pr, "the prompt reads the %s word by key" % k)
    say("push: update now" not in pr and "needs the cable" not in pr,
        "the prompt holds no hard-coded sentence of its own")

    # v1.9.9 bench B2: "Update firmware?" is 16 characters, one over the card's title cap, so the
    # confirm refused the ask at once and the studio read that as the owner's no. Every title
    # word of this flow must fit ORB_CONFIRM_TITLE_MAX, read from the header.
    hdr = read(os.path.join(ROOT, "main", "app", "orb_confirm.h"))
    m = re.search(r"#define ORB_CONFIRM_TITLE_MAX\s+(\d+)", hdr)
    cap = int(m.group(1)) if m else 0
    bm = re.search(r"#define ORB_CONFIRM_BODY_MAX\s+(\d+)", hdr)
    main_files = {}
    for dp, _dn, fns in os.walk(os.path.join(ROOT, "main")):
        for fn_ in fns:
            if fn_.endswith((".c", ".h")):
                pth = os.path.join(dp, fn_)
                main_files[os.path.relpath(pth, ROOT)] = read(pth)
    main_files["main/net/orb_studio.c"] = glue_src        # the mutants' copy
    main_files["main/net/orb_studio_core.c"] = core_src
    confirm_calls_checks(table, main_files, cap, int(bm.group(1)) if bm else 0)
    titles = dict((k, v) for k, v in PIN.items() if k.endswith("-title"))
    say(cap > 0 and len(titles) >= 4, "the title cap is read from orb_confirm.h (%d)" % cap)
    for k in sorted(set(titles) | set(t for t in table if t.endswith("-title"))):
        t = table.get(k, titles.get(k, ""))
        say(0 < len(t) <= cap and all(32 <= ord(c) < 127 for c in t),
            "the %s word %r fits the confirm card's title (%d of %d)" % (k, t, len(t), cap))

    # the only site-influenced text on the glass passes through the same printable filter the
    # session prompt already uses: word_fill copies the caller's fill, the caller passes the
    # reader-checked slug/version — and the caps line names the staged file, never the site.
    appw = glue_src[glue_src.find("static bool run_app_work("):]
    appw = appw[:appw.find("\n}\n") + 3]
    say("staged_caps(" in appw and '"{caps}", caps' in appw,
        "the caps on the confirm card come from the staged container, not from the site")
    say('"orb.link.add-app"' in appw and '"orb.link.update-app"' in appw,
        "the add and update bodies are read by key, so only this table's words can show")

    # review F6: the work reports' sentences are words too. The functions that send them to
    # the site hold no sentence of their own, and the app's not-newer is the app's word.
    def body(sig):
        t = glue_src[glue_src.find(sig):]
        return t[:t.find("\n}\n") + 3] if sig in glue_src else ""
    for sig in ("static int fetch_firmware(", "static bool work_report(", "static bool run_app_work(",
                "static bool update_app("):
        b = body(sig)
        lit = [t for t in REPORT_WORDS.values() if '"%s"' % t in b]
        say(bool(b) and not lit, "%s sends no hard-coded report sentence%s"
            % (sig.split("(")[0].split()[-1], "" if not lit else " (%r)" % lit))
    say('orb_studio_core_word("orb.link.work-app-not-newer")' in appw
        and '"orb.link.work-not-newer"' not in appw,
        "an app that is not newer is refused with the app's word, not the firmware's")
    fww = body("static bool run_fw_work(")
    say('orb_studio_core_word("orb.link.work-not-newer")' in fww and "work-app-not-newer" not in fww,
        "the firmware's not-newer word stays the firmware's")
    dash = sorted(k for k, v in words_obj.items() if k.startswith("orb.link.") and "\u2014" in v.get("text", ""))
    say(not dash and not any("\u2014" in v for v in table.values()),
        "no orb.link.* word carries an em dash%s" % ("" if not dash else " (%s)" % ", ".join(dash)))


def _args(src, i):
    """The comma-split top-level arguments of the call whose '(' is at src[i]."""
    depth, j, cur, out, q = 0, i, "", [], False
    while j < len(src):
        ch = src[j]
        if q:
            cur += ch
            if ch == "\\":
                cur += src[j + 1]; j += 1
            elif ch == '"':
                q = False
        elif ch == '"':
            q = True; cur += ch
        elif ch == "(":
            depth += 1
            if depth > 1: cur += ch
        elif ch == ")":
            depth -= 1
            if depth == 0:
                out.append(cur.strip()); return out
            cur += ch
        elif ch == "," and depth == 1:
            out.append(cur.strip()); cur = ""
        else:
            cur += ch
        j += 1
    return out


def _fn_around(src, i):
    """The text of the function holding offset i (from the last top-level '{' line above it)."""
    a = src.rfind("\n{\n", 0, i)
    a = src.rfind("\n", 0, a) if a > 0 else 0
    b = src.find("\n}\n", i)
    return src[a:b if b > 0 else len(src)]


def confirm_calls_checks(table, main_files, title_cap, body_cap):
    """v1.9.9 bench B2 (coordinator's (b)): EVERY title and body handed to orb_confirm_ask or
    orb_confirm_notice anywhere in main/ fits the card. A literal or a #define is measured; a
    word is read out of the studio table (every key the expression names, a ternary's both
    arms); a buffer must be the card's own size, so a fill cannot outgrow it."""
    defs = {}
    for txt in main_files.values():
        # a define whose value is string literals only, continuation lines included
        for m in re.finditer(r'^#define\s+(ORB_[A-Z0-9_]+)[ \t]+((?:[^\n]*\\\n)*[^\n]*)$', txt, re.M):
            val = m.group(2).replace("\\\n", " ")
            lits = re.findall(r'"((?:[^"\\]|\\.)*)"', val)
            if lits and not re.sub(r'"(?:[^"\\]|\\.)*"|\s', "", val):
                defs[m.group(1)] = "".join(lits)
    n_calls = 0
    for rel, txt in sorted(main_files.items()):
        if rel.endswith("app/orb_confirm.c"):
            continue
        code = re.sub(r"/\*[\s\S]*?\*/", lambda m: " " * len(m.group(0)), txt)
        for m in re.finditer(r"\borb_confirm_(?:ask|notice)\s*\(", code):
            if re.match(r"\s*(const )?char\b|orb_confirm_t\s+orb_confirm", code[code.rfind("\n", 0, m.start()) + 1:m.start()]):
                continue
            a = _args(code, m.end() - 1)
            if len(a) < 2 or a[0].startswith("const char"):
                continue
            n_calls += 1
            fn = _fn_around(code, m.start())
            for which, expr, cap in (("title", a[0], title_cap), ("body", a[1], body_cap)):
                texts, ok = [], True
                for wm in re.finditer(r"orb_studio_core_word\(([^()]*)\)", expr):
                    for key in re.findall(r'"([^"]+)"', wm.group(1)):
                        texts.append(table.get(key, "<missing word %s>" % key))
                rest = re.sub(r"orb_studio_core_word\([^()]*\)", " ", expr)
                texts += re.findall(r'"((?:[^"\\]|\\.)*)"', rest)
                rest = re.sub(r'"(?:[^"\\]|\\.)*"', " ", rest)
                for ident in re.findall(r"\b[A-Za-z_][A-Za-z0-9_]*\b", rest):
                    if ident in ("s_upd", "n", "NULL") or ident.startswith("s_upd"):
                        continue
                    if ident in defs:
                        texts.append(defs[ident]); continue
                    # a variable: a word assigned to it, or a buffer the card's size
                    keys = re.findall(r"\b%s\s*=\s*orb_studio_core_word\(([^()]*)\)" % ident, fn)
                    for kk in keys:
                        texts += [table.get(k, "<missing word %s>" % k) for k in re.findall(r'"([^"]+)"', kk)]
                    sized = re.search(r"\b%s\[(\d+|ORB_CONFIRM_(?:TITLE|BODY)_MAX \+ 1)\]" % ident, fn + txt)
                    if keys:
                        continue
                    if sized:
                        dim = sized.group(1)
                        size = int(dim) if dim.isdigit() else (title_cap if "TITLE" in dim else body_cap) + 1
                        say(size <= cap + 1, "%s: the %s buffer %s[%s] fits the card's %d" % (rel, which, ident, dim, cap))
                        continue
                    ok = False
                    say(False, "%s: the confirm %s %r could not be measured" % (rel, which, ident))
                for t in texts:
                    say(0 < len(t) <= cap and all(32 <= ord(c) < 127 for c in t),
                        "%s: the confirm %s %r fits the card (%d of %d)" % (rel, which, t, len(t), cap))
                del ok
    say(n_calls >= 8, "every orb_confirm_ask/notice caller in main/ was measured (%d calls)" % n_calls)


def mutate_all(core_src, words_txt, glue_src):
    print()

    def jdump(d):
        return json.dumps(d, indent=2)

    mutants = [
        ("a C text drifts", lambda: (core_src.replace('"Add app?"', '"Add app?. "', 1), words_txt)),
        ("a C key disappears", lambda: (re.sub(r'\n[^\n]*"orb\.link\.firmware-title"[^\n]*', "", core_src, count=1), words_txt)),
        ("an extra key joins the C table", lambda: (core_src.replace('{ "orb.link.work-gone",',
                                                                      '{ "orb.link.work-extra", "x" },\n    { "orb.link.work-gone",', 1), words_txt)),
        ("a json text drifts", lambda: (core_src, words_txt.replace("The update was not confirmed.", "The update was declined.", 1))),
        ("a json key disappears", lambda: (core_src, re.sub(r'\n[^\n]*"orb\.link\.work-gone"[^\n]*', "", words_txt, count=1))),
        ("the json grows a fourteenth", lambda: (core_src, words_txt.replace('  "orb.link.work-gone":',
                                                                             '  "orb.link.work-extra": {"text": "x"},\n  "orb.link.work-gone":', 1))),
        ("the prompt stops using the word", lambda: (core_src.replace('"orb.link.updates-apps-fw"',
                                                                       '"orb.link.firmware-title"', 1), words_txt)),
        ("B2 a title over the card's cap", lambda: (core_src.replace('"New firmware?"', '"Update firmware?"', 1),
                                                   words_txt.replace('"New firmware?"', '"Update firmware?"', 1))),
        ("the confirm card takes the site's caps", lambda: (core_src, words_txt, "no staged_caps here")),
        ("F6 a report sentence is hard-coded again", lambda: (core_src, words_txt, glue_src.replace(
            'be == ESP_ERR_NO_MEM ? orb_studio_core_word("orb.link.work-no-memory")',
            'be == ESP_ERR_NO_MEM ? "the orb is short on memory"', 1))),
        ("F6 the app's not-newer says firmware", lambda: (core_src, words_txt, glue_src.replace(
            'orb_studio_core_word("orb.link.work-app-not-newer")', 'orb_studio_core_word("orb.link.work-not-newer")', 1))),
        ("F6 an em dash in a new word", lambda: (core_src.replace('"the orb refused"', '"the orb refused \u2014 sorry"', 1),
                                                words_txt.replace('"the orb refused"', '"the orb refused \\u2014 sorry"', 1))),
    ]
    for m in mutants:
        name = m[0]
        before = len(FAILS)
        res = m[1]()
        core_m, words_m = res[0], res[1]
        glue_m = res[2] if len(res) == 3 else glue_src
        all_checks(core_m, json.loads(words_m), glue_m)
        caught = len(FAILS) > before
        del FAILS[before:]            # the mutant's own reds do not count against the build...
        say(caught, "mutant caught: %s" % name)   # ...but a mutant that got through does


def main():
    core_src = read(CORE)
    words_txt = read(WORDS)
    glue_src = read(os.path.join(ROOT, "main", "net", "orb_studio.c"))
    all_checks(core_src, json.loads(words_txt), glue_src)
    if MUTATE:
        mutate_all(core_src, words_txt, glue_src)
    print()
    if FAILS:
        print("host_om_words_test: %d of %d FAILED" % (len(FAILS), RAN[0]))
        return 1
    print("host_om_words_test: PASS (%d checks%s)" % (RAN[0], ", mutants checked" if MUTATE else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
