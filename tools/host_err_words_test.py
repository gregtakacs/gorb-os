#!/usr/bin/env python3
"""host_err_words_test.py — the firmware's refusal codes and the orb pages' words (words-all-err).

Owner, 2026-11-23 (B25/B26): every English sentence a person reads moves into the words files, the
orb's own pages included. Those pages (main/net/settings.html, and HTML_LANDING in orb_net.c) say
the `error` of a refused call; they now draw it from its code instead, as orb.err.<code> in
main/net/words.en.json filled from the answer's `vars`, and say `error` as sent only for a code the
words lack. So the firmware's half is: every JSON refusal of a door those pages call carries a
code, and every code is one entry whose filled text is that answer's English, byte for byte (the
hub, the tools and the tests still read `error`).

The check reads the C as text, joining adjacent string literals the way the compiler does:
  1 every literal {"error":...} in the scanned files carries a code, or sits in a function this
    file names as out of scope (doors only the hub, a tool or a bench calls) or holds by reason
  2 a coded literal's entry exists, and the entry, its {placeholders} put back as the site's %s,
    is the site's error; the vars the site sends are the entry's placeholders, in order
  3 orb_auth.c's MSGS rows (sent by orb_auth_refusal_json), orb_net.c's ERR_WHY rows (the reason
    sentences sent through "%s"), and the install answer's kinds (its error IS its code) are
    entries with the same text
  4 one code, one sentence: no code names two texts and no text is said by two codes, apart from
    the gate's two fallbacks that keep the forbidden code they always carried
  5 every reason the named reason functions can return is an ERR_WHY row (else it would go out
    uncoded without anyone noticing), apart from the held ones
  6 every orb.err entry is sent somewhere; every key is orb.err.<snake>, every entry {"text": str},
    every placeholder lowercase letters
--mutations plants a changed sentence, a lost entry, an unsent entry, an uncoded new site, a new
reason with no row, a renamed placeholder and a second code for one sentence; each must fail.

Run:  python3 tools/host_err_words_test.py [--mutations]
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, ".."))
WORDS = "main/net/words.en.json"
NET, AUTH, SDW, INSTALL = ("main/net/orb_net.c", "main/net/orb_auth.c", "main/sd/orb_sdw_core.c",
                           "main/app/orb_app_install.c")
# OM-F2: the OTA door's answers moved from orb_net.c into the stager; the scan follows them.
STAGE = "main/net/orb_ota_stage.c"
SCANNED = (NET, STAGE, AUTH, SDW, INSTALL)

# Doors no orb page calls, by handler (and the helpers only they use). Their refusals are the
# hub's, a tool's or a bench's to read; they keep their English and no code.
OUT_OF_SCOPE = {
    "h_config_get": "GET/POST /api/v1/config: the hub's and the tools' door (the pages use home/units/...)",
    "h_config_post": "GET/POST /api/v1/config: the hub's and the tools' door",
    "h_wifi_mode": "POST /api/v1/wifi/mode: a tool's door",
    "ota_too_large_body": "POST /api/v1/ota: Orb Manager's and the SDK's door",
    "h_ota_body": "POST /api/v1/ota",
    # OM-F2: the stager is the same door, behind h_ota_body. Same exemption, new home.
    "st_reject": "POST /api/v1/ota: the stager",
    "st_refuse": "POST /api/v1/ota: the stager",
    "st_refuse_site": "POST /api/v1/ota: the stager",
    "ota_stage_gate": "POST /api/v1/ota: the stager",
    "orb_ota_stage_begin": "POST /api/v1/ota: the stager",
    "orb_ota_stage_finish": "POST /api/v1/ota: the stager",
    "h_screen": "GET /api/v1/screen: a bench door",
    "h_fb": "GET /api/v1/fb: a bench door",
    "h_debug_panic": "/api/v1/debug/*: bench doors",
    "h_theme_cache": "GET /api/v1/theme_cache: a bench door",
    "h_debug_heap": "/api/v1/debug/*",
    "jb_door": "/api/v1/debug/png_bench",
    "h_debug_png_bench": "/api/v1/debug/png_bench",
    "map_bench_bg": "/api/v1/debug/map_bench",
    "h_debug_card_bench": "/api/v1/debug/card_bench",
    "h_debug_frames": "/api/v1/debug/frames",
    "h_debug_map_bench": "/api/v1/debug/map_bench",
    "h_debug_units_forget": "/api/v1/debug/units_forget",
    "h_debug_fx": "/api/v1/debug/fx",
    "h_debug_fill": "/api/v1/debug/fill",
    "h_sd_design": "GET /api/v1/sd/design: the hub's door",
    "h_app_editor": "GET /api/v1/apps/editor: the hub's door",
    "h_app_face": "POST /api/v1/apps/face: the hub's door",
    "app_upload_body": "POST /api/v1/sd/app: the hub's and the SDK's upload door",
    "theme_upload_body": "POST /api/v1/sd/theme: the hub's upload door",
    "h_app_upload": "POST /api/v1/sd/app",
    "h_theme_upload": "POST /api/v1/sd/theme",
}

# Literals in scope that are not refusals, kept by name.
HELD = {
    ("h_status", "ledger too large"): "a row of status's apps array, not an answer: the 200 carries it",
    ("h_status", "ledger unavailable"): "a row of status's apps array, not an answer",
}

# The functions that build a refusal from parts, and where their codes come from.
BUILDERS = {
    "orb_auth_refusal_json": "MSGS",
    "err_why_json": "ERR_WHY",
    "sound_refuse": "ERR_WHY",
    "orb_app_answer_reply": "INSTALL",
}

# (file, function): the reason sentences these return reach an answer through "%s".
REASON_SOURCES = [
    (NET, "tiles_body_value"), (NET, "h_home_post"), (NET, "h_places_post"),
    (NET, "h_carousel_post"), (NET, "h_display_post"), (NET, "h_sound_post"),
    (NET, "h_sound_test"), (NET, "h_units_post"), (NET, "h_sd_preview"),
    (NET, "tz_reject_reason"), (NET, "net_tz_set"), (NET, "orb_net_tz_set_str"),
    ("main/net/orb_geo.c", "orb_geo_parse_coords"),
    ("main/net/orb_home.c", "orb_home_set"), ("main/net/orb_home.c", "orb_home_clear"),
    ("main/net/orb_home.c", "store"),
    ("main/net/orb_places.c", "orb_places_set"), ("main/net/orb_places.c", "orb_places_clear"),
    ("main/net/orb_places.c", "orb_places_check"), ("main/net/orb_places.c", "store"),
    ("main/audio/orb_sound.c", "orb_sound_cfg_set"), ("main/audio/orb_sound.c", "orb_sound_test"),
    ("main/net/orb_units.c", "orb_units_set"),
    ("main/app/orb_rotation.c", "orb_rotation_set_order"), ("main/app/orb_rotation.c", "orb_rotation_set"),
    ("main/app/orb_app_net.c", "orb_app_cred_set"),
    (INSTALL, "door_open"), (INSTALL, "orb_app_clear_faults"), (INSTALL, "orb_app_uninstall"),
]
REASON_PATTERNS = [r'\breturn\s+"', r'\?[^;:"]*:\s*"', r'\bwhy\s*=\s*"',
                   r'door_refuse\([^,]+,\s*"', r'sound_refuse\(req,\s*"', r'strlcpy\(why,\s*"']

# The gate's two fallbacks: "refused" under the forbidden code they always carried (the core gave
# no body, or the gate never initialised). The code is kept as it was; the page draws its sentence.
SHARED_CODE_OK = {("forbidden", "refused")}


def c_unescape(s):
    out, i = [], 0
    while i < len(s):
        ch = s[i]
        if ch == "\\" and i + 1 < len(s):
            n = s[i + 1]
            out.append({"n": "\n", "t": "\t", "r": "\r", "0": "\0"}.get(n, n))
            i += 2
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def functions(src):
    """line number (1-based) -> the top-level function it sits in, by the house's layout."""
    fn, out = None, {}
    for i, l in enumerate(src.split("\n"), 1):
        m = re.match(r"^(?:static |const |EXT_RAM_BSS_ATTR )*[A-Za-z_][\w \*]*?\b(\w+)\(", l)
        if m and not l.rstrip().endswith(";") and not l.startswith((" ", "\t", "#")):
            fn = m.group(1)
        out[i] = fn
    return out


def literals(src):
    """[(line, raw)]: each run of adjacent string literals, joined, still C-escaped."""
    runs, i, n, line = [], 0, len(src), 1
    cur, cur_line, last_end = None, 0, 0
    while i < n:
        c = src[i]
        if src.startswith("//", i):
            j = src.find("\n", i)
            i = n if j < 0 else j
            continue
        if src.startswith("/*", i):
            j = src.find("*/", i + 2)
            j = n if j < 0 else j + 2
            line += src.count("\n", i, j)
            i = j
            continue
        if c == "'":
            j = i + 1
            while j < n and src[j] != "'":
                j += 2 if src[j] == "\\" else 1
            i = j + 1
            continue
        if c == '"':
            j = i + 1
            while j < n and src[j] != '"':
                j += 2 if src[j] == "\\" else 1
            if cur is not None and src[last_end:i].strip() == "":
                cur += src[i + 1:j]
            else:
                if cur is not None:
                    runs.append((cur_line, cur))
                cur, cur_line = src[i + 1:j], line
            last_end = j + 1
            i = j + 1
            continue
        if c == "\n":
            line += 1
        elif cur is not None and not c.isspace():
            runs.append((cur_line, cur))
            cur = None
        i += 1
    if cur is not None:
        runs.append((cur_line, cur))
    return runs


# On a literal's C-unescaped bytes, i.e. the JSON the orb sends (a "%s" still in it).
ERR_RE = re.compile(r'\{"error":"(?P<t>(?:[^"\\]|\\.)*)"(?P<rest>[^{}]*(?:\{[^{}]*\}[^{}]*)?)')
CODE_RE = re.compile(r'^,\s*"code":"(?P<c>[a-z0-9_]+)"(?:,\s*"vars":\{(?P<v>[^{}]*)\})?')


def json_text(raw):
    """a JSON string's body as the reader gets it."""
    return json.loads('"' + raw + '"')


def sites(path, src):
    fns = functions(src)
    out = []
    for line, raw in literals(src):
        for m in ERR_RE.finditer(c_unescape(raw)):
            fn = fns.get(line)
            cm = CODE_RE.match(m.group("rest"))
            names = re.findall(r'"([a-z]+)":"%s"', cm.group("v") or "") if cm else []
            out.append({"path": path, "line": line, "fn": fn, "raw": m.group("t"),
                        "code": cm.group("c") if cm else None, "vars": names})
    return out


def msgs(auth):
    block = re.search(r"static const orb_msg_t MSGS\[\] = \{(.*?)\n\};", auth, re.S)
    return [(c, c_unescape(t)) for c, t in re.findall(
        r'\{ "([a-z_]+)",\s*\d+,\s*"((?:[^"\\]|\\.)*)" \}', block.group(1) if block else "")]


def err_why(net):
    block = re.search(r"\} ERR_WHY\[\] = \{(.*?)\n\};", net, re.S)
    return [(c, c_unescape(t)) for c, t in re.findall(
        r'\{ "([a-z0-9_]+)",\s*"((?:[^"\\]|\\.)*)" \}', block.group(1) if block else "")]


def install_codes(install, net):
    codes = set(re.findall(r'\bans_(?:refuse|refuse_ver|kind)\("([a-z_]+)"', install))
    codes |= set(re.findall(r'"([a-z_]+)"', body_of(install, "ans_kind_word")))
    codes |= set(re.findall(r'a->code \? a->code : "([a-z_]+)"', install))
    codes |= set(re.findall(r's_ans_door\.code = "([a-z_]+)"', net))
    return codes


def body_of(src, fn):
    """every top-level definition of fn (two files define a static store)."""
    out = []
    for m in re.finditer(r"^[A-Za-z][^\n;]*\b%s\([^;{]*\)\s*\{" % re.escape(fn), src, re.M):
        depth, i = 0, m.end() - 1
        while i < len(src):
            if src[i] == "{":
                depth += 1
            elif src[i] == "}":
                depth -= 1
                if depth == 0:
                    break
            i += 1
        out.append(src[m.start():i + 1])
    return "\n".join(out)


def reasons(text):
    out = set()
    text = re.sub(r"\bESP_LOG[EWID]\([^;]*\);", "", text)      # a log line's words are the console's
    for pat in REASON_PATTERNS:
        for m in re.finditer(pat + r'((?:[^"\\]|\\.)*)"', text):
            out.add(c_unescape(m.group(1)))
    return out


def check(files, words):
    out, ok = [], True

    def say(cond, what):
        nonlocal ok
        ok = ok and cond
        if not cond or "--verbose" in sys.argv:
            out.append("%s %s" % ("PASS" if cond else "FAIL", what))
        return cond

    entries = {}
    say(isinstance(words, dict), "%s is one object" % WORDS)
    for k, v in (words if isinstance(words, dict) else {}).items():
        if not k.startswith("orb.err."):
            continue  # the pages' own entries (orb.settings.*, orb.setup.*, orb.page.*) share the file
        if not say(re.fullmatch(r"orb\.err\.[a-z0-9_]+", k) is not None, "key %r is orb.err.<snake>" % k):
            continue
        if not say(isinstance(v, dict) and list(v) == ["text"] and isinstance(v["text"], str),
                   "%s is {\"text\": string}" % k):
            continue
        for ph in re.findall(r"\{([^{}\"]*)\}", v["text"]):
            say(re.fullmatch(r"[a-z]+", ph) is not None, "%s's placeholder {%s} is lowercase letters" % (k, ph))
        entries[k[len("orb.err."):]] = v["text"]

    said = {}          # code -> {texts}
    by_text = {}       # text -> {codes}

    def sends(code, text, where):
        said.setdefault(code, set()).add(text)
        by_text.setdefault(text, set()).add(code)
        if say(code in entries, "%s: code %s has an entry" % (where, code)) and (code, text) not in SHARED_CODE_OK:
            say(entries[code] == text, "%s: orb.err.%s says %r, the answer says %r" % (where, code, entries[code], text))

    for fn in sorted(OUT_OF_SCOPE):
        where = (re.search(r"^static [^\n;]*\b%s\(" % fn, files[NET], re.M) is not None
                 or re.search(r"^[^\n;]*\b%s\(" % fn, files.get(STAGE, ""), re.M) is not None)
        say(where, "out-of-scope %s is a function of orb_net.c or the stager" % fn)
    n_lit = 0
    for path in SCANNED:
        for s in sites(path, files[path]):
            where = "%s:%d %s" % (path, s["line"], s["fn"])
            text = s["raw"]
            if s["fn"] in OUT_OF_SCOPE and s["code"] is None:
                continue
            if s["fn"] in BUILDERS and s["code"] is None and text in ("", "%s"):
                continue                                   # the builder's code comes from its table
            if (s["fn"], json_text(text) if "%" not in text else text) in HELD and s["code"] is None:
                continue
            if not say(s["code"] is not None, "%s: {\"error\":\"%s\"} carries a code" % (where, text)):
                continue
            n_lit += 1
            english = json_text(text)
            if s["vars"] or "%" in english:
                entry = entries.get(s["code"], "")
                names = re.findall(r"\{([a-z]+)\}", entry)
                say(names == s["vars"], "%s: vars %s are orb.err.%s's placeholders %s" % (where, s["vars"], s["code"], names))
                said.setdefault(s["code"], set()).add(english)
                by_text.setdefault(english, set()).add(s["code"])
                if say(s["code"] in entries, "%s: code %s has an entry" % (where, s["code"])):
                    say(re.sub(r"\{[a-z]+\}", "%s", entry) == english,
                        "%s: orb.err.%s filled is the answer %r" % (where, s["code"], english))
            else:
                sends(s["code"], english, where)

    m = msgs(files[AUTH])
    say(len(m) >= 30, "MSGS read out of orb_auth.c (%d rows)" % len(m))
    for code, text in m:
        sends(code, text, "orb_auth.c MSGS")
    w = err_why(files[NET])
    say(len(w) >= 40, "ERR_WHY read out of orb_net.c (%d rows)" % len(w))
    for code, text in w:
        sends(code, text, "orb_net.c ERR_WHY")
    ic = install_codes(files[INSTALL], files[NET])
    say({"install_failed", "same_version", "signature", "confirm_busy"} <= ic,
        "the install answer's kinds read out (%s)" % sorted(ic))
    for code in sorted(ic):
        sends(code, code, "the install answer")

    for code, texts in sorted(said.items()):
        say(len({t for t in texts if (code, t) not in SHARED_CODE_OK}) <= 1,
            "orb.err.%s names one sentence (%s)" % (code, sorted(texts)))
    for text, codes in sorted(by_text.items()):
        say(len({c for c in codes if (c, text) not in SHARED_CODE_OK}) <= 1,
            "%r is said by one code (%s)" % (text, sorted(codes)))

    rows, n_why = {t for _, t in w}, 0
    for path, fn in REASON_SOURCES:
        body = body_of(files[path], fn)
        if not say(bool(body), "%s defines %s" % (path, fn)):
            continue
        for r in sorted(reasons(body)):
            n_why += 1
            say(r in rows, "%s %s's reason %r is an ERR_WHY row" % (path, fn, r))

    for code in sorted(entries):
        say(code in said, "orb.err.%s is sent by some answer" % code)
    say(n_why >= 80, "the reason functions' sentences read out (%d)" % n_why)
    out.append("%d coded literal sites, %d MSGS rows, %d ERR_WHY rows (%d reasons behind them), "
               "%d install kinds, %d entries" % (n_lit, len(m), len(w), n_why, len(ic), len(entries)))
    return ok, out


def read_all():
    files = {}
    for p in set(SCANNED) | {p for p, _ in REASON_SOURCES}:
        with open(os.path.join(ROOT, p), encoding="utf-8") as f:
            files[p] = f.read()
    with open(os.path.join(ROOT, WORDS), encoding="utf-8") as f:
        words = json.load(f)
    return files, words


MUTANTS = {
    "a-sentence-changed": (NET, '{\\"error\\":\\"no lease — the AP', '{\\"error\\":\\"no lease - the AP'),
    "an-entry-lost": ("words", "card_filled_up", None),
    "an-entry-unsent": ("words", "never_sent_anywhere", "a sentence no answer says"),
    "a-site-uncoded": (NET, '{\\"error\\":\\"the card filled up\\",\\"code\\":\\"card_filled_up\\"}',
                       '{\\"error\\":\\"the card filled up\\"}'),
    "a-reason-with-no-row": ("main/net/orb_geo.c", 'return "put a comma between the two";',
                             'return "put a semicolon between the two";'),
    "a-placeholder-renamed": ("words", "job_refused", "job refused: {error}"),
    "two-codes-one-sentence": (NET, '\\"code\\":\\"body_too_large\\"}");\n    }\n    int got = 0;\n    while (got < clen) {\n        const int r = httpd_req_recv(req, body + got, (size_t)(clen - got));\n        if (r <= 0) {\n            httpd_resp_set_status(req, "400 Bad Request");\n            return httpd_resp_sendstr(req, "{\\"error\\":\\"body read failed\\"',
                               '\\"code\\":\\"body_too_big\\"}");\n    }\n    int got = 0;\n    while (got < clen) {\n        const int r = httpd_req_recv(req, body + got, (size_t)(clen - got));\n        if (r <= 0) {\n            httpd_resp_set_status(req, "400 Bad Request");\n            return httpd_resp_sendstr(req, "{\\"error\\":\\"body read failed\\"'),
}


def main():
    files, words = read_all()
    ok, out = check(files, words)
    if "--mutations" in sys.argv:
        if not ok:
            print("\n".join(out))
            sys.exit("the unmutated tree is red")
        rc = 0
        for name, (which, old, new) in MUTANTS.items():
            f2, w2 = dict(files), dict(words)
            if which == "words":
                k = "orb.err." + old
                if new is None:
                    if k not in w2:
                        print("MUT-FAIL stale anchor: %s" % name); rc = 1; continue
                    del w2[k]
                else:
                    w2[k] = {"text": new}
            else:
                if f2[which].count(old) < 1:
                    print("MUT-FAIL stale anchor: %s" % name); rc = 1; continue
                f2[which] = f2[which].replace(old, new, 1)
            mok, mout = check(f2, w2)
            red = [ln for ln in mout if ln.startswith("FAIL")]
            print("%s %s :: %s" % ("MUT-ESCAPED" if mok else "MUT-CAUGHT", name, "; ".join(red)[:160]))
            rc |= 1 if mok else 0
        return rc
    print("\n".join(out))
    print("host_err_words_test: %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
