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
    "orb.link.firmware-title": "Update firmware?",
    "orb.link.firmware": "Firmware VERSION is offered ({size}). Confirm on the orb.",
    "orb.link.firmware-prompt": "A site offers firmware VERSION. Confirm on the orb.",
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
    fam = ("orb.link.work-", "orb.link.add-app", "orb.link.update-app", "orb.link.firmware")
    extra = sorted(k for k in words_obj if k.startswith(fam) and k not in PIN)
    say(not extra, "words.en.json holds no unpinned word of this flow%s" % ("" if not extra else " (%s)" % ", ".join(extra)))
    for key, text in sorted(PIN.items()):
        say(table.get(key) == text, "the C table says %r for %s" % (text, key))
        say(words_obj.get(key, {}).get("text") == text, "words.en.json says %r for %s" % (text, key))
        e = words_obj.get(key)
        say(isinstance(e, dict) and sorted(e) == ["text"], "%s carries only the text key, house style" % key)

    # the prompt builds its fetchable-firmware line out of the word, and the cable line stays
    pr = core_src[core_src.find("void orb_studio_core_prompt("):]
    pr = pr[:pr.find("\n}\n") + 3]
    say("if (u->fw_cable)" in pr and 'firmware %s needs the cable (/setup). ' in pr,
        "a cable offer still gets the cable line, unchanged")
    say('orb_studio_core_word("orb.link.firmware-prompt")' in pr and "word_fill(" in pr,
        "a fetchable offer gets the orb.link.firmware-prompt word instead")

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
    for sig in ("static bool fetch_firmware(", "static bool work_report(", "static bool run_app_work(",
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
        ("the prompt stops using the word", lambda: (core_src.replace('orb_studio_core_word("orb.link.firmware-prompt")',
                                                                       'orb_studio_core_word("orb.link.firmware-title")', 1), words_txt)),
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
