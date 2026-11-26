#!/usr/bin/env python3
"""host_check_now_test: the orb answers `POST /api/v1/studio/check` by asking, not installing.

F4 is the one place in the firmware where a Studio request is allowed to go out with no user
confirming anything: the button on the orb's own settings page, behind the password, in front of
the owner's face. What it must NEVER do is install. The same button on the hub's kit page runs
through om_confirm_token and om_install_apply, and there it is the only delivery path the system
has; here it is F1's ask, and anything else would be a second path the design does not have.

So this suite is built around what must not be in the handler: no token handshake and no staged
install call, not even one the early returns would hide. A gate that is opened later by a
different step is still a gate that is open. Then it walks what the answer must be - the two 200
bodies and the one refusal, each ending in the exact words the owner reads - and it reads the
handler as C, not as text: the calls in the order the function reaches them.

The four page sections lint the shipped bodies with the same readers the pages run: the word
table through orb_page_words, the page's own list of replaced ids, and the script in the shape
the inline step leaves it in, with every word call folded to the key it names.

Pass - mutations: every claim above is run a second time against a broken tree, six of them
built with gcc from a stub harness (the same rig host_ota_retry_test.py raises) and five of them
page bodies edited the way a careless edit would leave them, and the suite must fail on each one.
"""
import os
import shutil
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import orb_page_words                                                    # noqa: E402

WORDS = os.path.join(HERE, "..", "main", "net", "words.en.json")
PAGE = os.path.join(HERE, "..", "main", "net", "settings.html")
NET = os.path.join(HERE, "..", "main", "net", "orb_net.c")
AUTH = os.path.join(HERE, "..", "main", "net", "orb_auth.c")

# The handler's whole text, verbatim, as the spec's acceptance names it byte for byte.
ASK_BODY = ('{"state":"asking"}')
ALREADY_BODY = ('{"state":"already_on"}')
NOT_LINKED = '{"error":"not_linked","code":"not_linked"}'
START_CALL = "orb_studio_start(true)"
LINKED_CALL = "orb_studio_linked()"
ON_CALL = "orb_studio_on()"

failures = []


def fail(msg):
    failures.append(msg)
    print("FAIL " + msg)


def ok(label, detail):
    print("ok    %s: %s" % (label, detail))


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


# ---------------------------------------------------------------- the handler as a chunk of C

def brace_body(src, open_at):
    """The balanced {...} that opens at src[open_at], with the braces. Strings and comments are
    skipped, so a brace inside "{\\"state\\":\\"asking\\"}" is not the one that closes anything."""
    depth, i, n = 0, open_at, len(src)
    instr = comment = linewise = None
    while i < n:
        c = src[i]
        if comment == "block":
            if src.startswith("*/", i):
                comment, i = None, i + 2
                continue
        elif linewise == "str":
            if c == "\\":
                i += 2
                continue
            if c == '"':
                linewise = None
        elif instr:
            if c == "\\":
                i += 2
                continue
            if c == instr:
                instr = None
        elif c == "/" and src.startswith("/*", i):
            comment = "block"
            i += 2
            continue
        elif c == "/" and src.startswith("//", i):
            j = src.find("\n", i)
            i = n if j < 0 else j
            continue
        elif c in "\"'":
            linewise = instr = c
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return src[open_at:i + 1]
        i += 1
    return None


def handler_body(src):
    """The text of h_studio_check() - its signature, its braces, its comments, all of it - or None
    if the firmware has no such function. The signature comes with it because a mutant of a
    function body is built as C, and C wants to know what the function is called."""
    at = re.search(r"\bh_studio_check\s*\(", src)
    if not at:
        return None
    start = src.rindex("\n", 0, at.start()) + 1
    body = brace_body(src, src.index("{", at.end()))
    return None if body is None else src[start:start + at.start() - start + (src.index("{", at.end())
                                                                           - at.start()) + len(body)]


def unescape_c(body):
    """The handler's text with the C escaping lifted off its string literals, so the JSON a request
    is answered with can be read as the bytes the promise names. The escaping is the compiler's
    business; the payload is the page's."""
    return body.replace('\\"', '"')


# A function the handler calls in the order it reaches them. Early returns are honoured, so a call
# sitting after a `return` is not something a request can make; a call before one is.
def calls_before(body, name):
    """[(index, name) for every call in the text, in source order - the order a run without a
    loop or a goto reaches them, which is what the handler's shape is."""
    return [(m.start(), m.group(1))
            for m in re.finditer(r"\b([a-z_][a-z0-9_]*)\s*\(", body)
            if re.fullmatch(name, m.group(1))]


def returns(body):
    """The index of each `return` in the text, in order."""
    return [m.start() for m in re.finditer(r"\breturn\b", body)]


# ---------------------------------------------------------------------------- the shipped bodies

def folded_script(raw, words, where):
    """The page as the inline step leaves it, with every word call folded back to the key it names.
    This is the only shape in which a line like
        say(m, W("orb.settings.check-now-asking"));
    can be read for the word it asks for: as the build sends it, the key is gone and only the
    English is left. The inlining is the house's own, so a page that does not inline cleanly - a
    key its table lost, a brace that is not a placeholder - is a failure here rather than a
    surprise at the next build."""
    try:
        page = orb_page_words.inline(raw, words, "settings")
    except orb_page_words.Refused as e:
        fail("the page does not inline (%s): %s" % (where, e))
        return ""
    for key in sorted(words, key=lambda k: len(words[k]["text"]) if isinstance(words[k]["text"], str) else 0,
                      reverse=True):
        text = words[key]["text"]
        if isinstance(text, str) and len(text) > 3:
            page = page.replace("W(" + orb_page_words.js_literal(text), 'W("' + key + '"')
    return page


def script_between(page, start_marker, end_marker):
    """The page's script from the line that starts one section to the line that starts the next."""
    try:
        a = page.index(start_marker)
        b = page.index(end_marker, a)
    except ValueError as e:
        fail("the page's script has no %s (or no end at %s): %s" % (start_marker, end_marker, e))
        return ""
    return page[a:b]


# ----------------------------------------------------------------------------------- the claims

def check(page_src, words, net, auth, where):
    # 1. The route is registered, and registered as a POST.
    row = re.search(r"\{\s*\.uri = \"/api/v1/studio/check\"[^}]*\}", net)
    if not row:
        fail("the route table has no row for /api/v1/studio/check (%s)" % where)
        return
    if "HTTP_POST" not in row.group(0):
        fail("the route row is not a POST")
    if "h_studio_check" not in row.group(0):
        fail("the route row does not name h_studio_check")
    ok("route", "the table serves POST /api/v1/studio/check from h_studio_check")

    # 2. Behind the password. The gate's table, and the gate's own exception list: a POST that
    # is not in ROUTES falls to SETTINGS, and one named in GLASS_GATED is handed to the glass
    # before the password is ever asked for. Neither of those is what this route is.
    gate = re.search(r"\{\s*\"/api/v1/studio/check\",\s*ORB_AUTH_M_POST,\s*ORB_AUTH_SETTINGS\s*\}",
                     auth)
    if not gate:
        fail("orb_auth.c's ROUTES has no POST row asking ORB_AUTH_SETTINGS for /api/v1/studio/check")
    else:
        ok("auth", "the gate asks for settings on it, like every other route a page posts to")
    glass = re.search(r"GLASS_GATED\s*\[\]\s*=\s*\{(.*?)\}\s*;", auth, re.S)
    if glass and "/api/v1/studio/check" in glass.group(1):
        fail("the route is in GLASS_GATED, so the glass could answer it without the password")
    elif glass:
        ok("not glass", "the glass is not consulted for it, so nothing asks a phone")

    # 3. The handler, and what it is allowed to call. Nothing that installs, and nothing that
    # could reach a staged .omfw, is allowed to appear at all - not "appears after a return",
    # which is a gate the next edit can move.
    body = handler_body(net)
    if body is None:
        fail("the firmware has no h_studio_check() %s" % where)
        return
    for banned in ("orb_app_install_post", "orb_ota_stage_begin", "orb_ota_stage_ready",
                   "om_confirm_token", "om_install_apply", "orb_studio_install"):
        if banned in body:
            fail("h_studio_check calls %s, which installs" % banned)
    for wrote in ("esp_flash_write", "nvs_set_str", "OTA_STAGE"):
        if wrote in body:
            fail("h_studio_check contains %s, which is a write" % wrote)
    ok("asks only", "no staged write, install call or confirm token anywhere in it - not one the "
                    "early returns would be hiding")

    # 4. Reading the shape of it: the link test and the start, each reached on its own way in.
    for call in (LINKED_CALL, ON_CALL, START_CALL):
        if call not in body:
            fail("h_studio_check does not call %s" % call)
    lin = calls_before(body, "orb_studio_linked")
    sts = calls_before(body, "orb_studio_start")
    on = calls_before(body, "orb_studio_on")
    rets = returns(body)
    if lin and sts and on:
        # The link test and the session read before the start: reading the session after starting
        # it would report the truth about a session this request did not open.
        if not (lin[0][0] < sts[0][0] and on[0][0] < sts[0][0]):
            fail("h_studio_check starts a session before it has looked at the one it found")
        elif not any(lin[0][0] < r < sts[0][0] for r in rets):
            fail("an unlinked orb falls through to the start")
        elif not any(r > on[-1][0] for r in rets):
            fail("the already_on answer is not returned - the handler runs on past it")
        else:
            ok("linked check first", "a link test, and it returns before the start")
            ok("already_on", "the session is read before the start is asked, so the answer is "
                             "about the one this request found")
            ok("start", "one %s, reached by the paths that get a 200" % START_CALL)
    if body.count(START_CALL) > 1:
        fail("h_studio_check calls %s %d times - both 200 answers go through it once"
             % (START_CALL, body.count(START_CALL)))
    elif body.count(START_CALL) == 1 and lin and sts and on:
        # Every 200 must be able to reach it: it is after both early returns, so the only way a
        # 200 misses it is a branch that answers without starting anything.
        first_ret = min(rets) if rets else len(body)
        if sts[0][0] < first_ret:
            fail("the start sits before a return, so an answer can be given without starting")
        else:
            ok("every 200 starts", "the only start in it is past every return")

    # 4b. The house's err-code rule: a refusal body carries a `code` and the table has that key.
    # tools/host_err_words_test.py walks handlers that hand-write {"error":...} and enforces it; a
    # page-called refusal without a code is uncoded prose, which is what that rule exists to stop.
    # So the body is a superset of the spec's bytes here, and the spec's copy stays in it.
    flat = unescape_c(body)
    codes = re.findall(r'"error":"[a-z_]+","code":"([a-z_]+)"', flat)
    if "not_linked" not in flat:
        fail("the handler does not answer not_linked")
    elif len(codes) != 1:
        fail("the refusal body carries no error code (codes found: %s)" % codes)
    elif not "orb.err." + codes[0] in words:
        fail("the words file has no orb.err.%s, so the code names no text" % codes[0])
    else:
        ok("err code", "the refusal carries \"code\":\"%s\", and orb.err.%s is in the table"
           % (codes[0], codes[0]))

    # 5. The three answers, exactly, in the shape the page reads them: a status for the refusal, and
    # a body of its own for each one. The literals are read with the C escaping taken off, and the
    # one that names an error is read in the text the 409 is answered with, wherever in the handler
    # that text sits: not_linked is the answer no page can talk its way out of.
    for lit, label in ((ASK_BODY, "asking"), (ALREADY_BODY, "already_on"),
                       (NOT_LINKED, "not_linked")):
        if lit not in flat:
            fail("the handler does not answer %s with %s verbatim (%s)" % (label, lit, where))
    set_at, sent_at = flat.find('"409 Conflict"'), flat.find('"error":"not_linked"')
    if set_at < 0:
        fail("the refusal is not answered with 409")
    elif sent_at < 0:
        fail("nothing answers not_linked")
    elif set_at > sent_at:
        fail("the 409 status is set after the refusal body is sent")
    else:
        ok("409", "the refusal is answered in 409, and the status is set on the way to the body")
    if re.search(r'"state":"installing"', flat):
        fail("the handler answers installing, which is the hub's word, not the orb's")
    ok("answers", "the two 200 bodies and the one 409, each a literal of its own")

    # 6. The three answers, ending in the words the owner reads. The fold first: it is a fold of
    # its own in the page's own row markup, with the button and the line the script writes to.
    fold = re.search(r"<details class=\"sec\">\s*\n\s*<summary><span class=\"t\">"
                     r"\{\{orb\.settings\.studio\}\}</span></summary>.*?</details>",
                     page_src, re.S)
    if not fold:
        fail("the page has no fold of its own titled orb.settings.studio (%s)" % where)
        return
    fold = fold.group(0)
    ids = set(re.findall(r'id="([^"]+)"', page_src))
    for i in ("chk", "chkmsg"):
        if i not in ids:
            fail("the house's id list has no %s, so it cannot replace it (%s)" % (i, where))
        if 'id="%s"' % i not in fold:
            fail("%s is not inside the studio fold (%s)" % (i, where))
    for key in ("studio", "check-now-label", "check-now-help", "check-now"):
        if "{{orb.settings.%s}}" % key not in fold:
            fail("the fold does not place orb.settings.%s (%s)" % (key, where))
    for key in ("studio", "check-now-label", "check-now-help", "check-now", "check-now-asking",
                "check-now-already", "check-now-not-linked"):
        if "orb.settings." + key not in words:
            fail("the words file has no orb.settings.%s (%s)" % (key, where))
    ok("fold", "its own fold, titled with the section's word, with the button and the line")

    # The script, in the shape the inline step leaves it and with the words folded back to keys.
    script = folded_script(page_src, words, where)
    if not script:
        return
    sec = script_between(script, '$("chk").onclick', "// ---- Factory reset")
    if 'postJSON("/api/v1/studio/check", {})' not in sec:
        fail("the button does not postJSON an empty object to /api/v1/studio/check")
    for m in re.finditer(r"\bfetch\(|XMLHttpRequest|navigator\.sendBeacon", sec):
        fail("the check-now script reaches the network with %s instead of the page's own postJSON"
             % m.group(0))
    for m in re.finditer(r"innerHTML|insertAdjacentHTML|outerHTML", sec):
        fail("the check-now script puts %s into the page, so a word would be markup" % m.group(0))
    # Each state's word reaches the line through the page's own `say` helper, and the only
    # statement carrying it is one that says it. Statements are split on `;`, which is what ties a
    # ternary's second arm to the `say` that shows it.
    statements = sec.split(";")
    for key in ("check-now-asking", "check-now-already", "check-now-not-linked"):
        hits = [s for s in statements if "orb.settings." + key in s]
        if not hits:
            fail("the script never says the %s word" % key)
        for s in hits:
            if "say(m, " not in s:
                fail("orb.settings.%s reaches the page somewhere other than the line's own say()"
                     % key)
    # The ask is said out loud before the request goes out, and the answers only after it comes
    # back: an owner who pressed a button and sees nothing happening will press it again.
    post_at = sec.find("postJSON(")
    ask_at = sec.find("orb.settings.check-now-asking")
    if not (0 <= ask_at < post_at):
        fail("the page does not tell the owner the ask is on its way before the request goes out")
    for key in ("check-now-already", "check-now-not-linked"):
        at = sec.find("orb.settings." + key)
        if at < 0:
            continue                                   # the loop above already refused it
        if at < post_at:
            fail("orb.settings.%s is said before the request it answers" % key)
        else:
            ok("answer " + key, "said only after the request it answers")
    if 'e.status === 409' not in sec or 'e.orbCode === "not_linked"' not in sec:
        fail("the script does not read the 409 and its code, so it cannot tell the owner the orb "
             "is not linked")
    if 'W("orb.settings.refused"' not in sec:
        fail("an answer the script does not know falls nowhere - the page's refusal word is gone")
    if "setTimeout" not in sec or "10000" not in sec:
        fail("the button is not enabled again ten seconds later, answer or no answer")
    if "b.disabled = true" not in sec or "b.disabled = false" not in sec:
        fail("the button does not go dark on the press and come back on the timer")
    ok("script", "one postJSON, the three words said onto #chkmsg, the page's own refusal for any "
                 "other answer, and a timer that hands the button back")



# -------------------------------------------------------------------------------------- harness

# (label, kind, (which file, old, new)). kind "c" is a C mutant, built and run by run_c_mutants;
# kind "txt" is a read of one of the shipped files with one edit in it.
def chk_section(raw):
    """The check-now script as the page ships it, before the words are folded back. Two mutants of
    the same file that leave this the same are not mutants of this button."""
    try:
        a = raw.index('$("chk").onclick')
    except ValueError:
        return ""
    end = raw.find("// ---- Factory reset", a)
    return raw[a:end]


def fold_region(raw):
    """The page's Orb Studio fold, from its own <details> to the </details> that closes it. A
    mutant of the table that leaves this the same did not mutate the table."""
    try:
        at = raw.index("{{orb.settings.studio}}")
        start = raw.rindex("<details", 0, at)
        end = raw.index("</details>", at)
    except ValueError:
        return ""
    return raw[start:end]


def variant(which, old, new):
    """One of the shipped files, with one edit in it. None when the edit does not apply: a mutant
    of text that is not in the tree is not a mutant of the tree. An edit to one of the page's two
    regions is made inside that region - the page's handlers share their idioms with each other,
    and a mutant of a line the check-now button does not own is not a mutant of this button. A
    pattern that begins `re:` is a regular expression."""
    src = read({"page": PAGE, "fold": PAGE, "net": NET, "auth": AUTH,
                "words": WORDS}[which])
    if which in REGIONS:
        region = REGIONS[which](src)
        if not region:
            return None
        hit = (re.sub(old[3:], new, region, count=1)[0] if old[:3] == "re:"
               else region.replace(old, new, 1))
        if hit == region:
            return None
        return src.replace(region, hit, 1)
    if old not in src:
        return None
    return src.replace(old, new, 1)


MUTANTS = [
    # The C side, read the way the suite reads it.
    ("unlinked asks anyway", "txt", ("net", '    if (!orb_studio_linked()) {\n', "    if (false) {\n")),
    ("install on the ask", "txt", ("net", '    (void)orb_studio_start(true);\n', "    (void)orb_app_install_post(req, 0);\n")),
    ("asks, and does not start", "txt", ("net", '    (void)orb_studio_start(true);\n', "")),
    ("the glass answers it", "txt", ("auth", '    "/api/v1/apps/uninstall",\n',
                                     '    "/api/v1/apps/uninstall",\n    "/api/v1/studio/check",\n')),
    ("route without a row", "txt", ("net", '        { .uri = "/api/v1/studio/check", .method = HTTP_POST, .handler = h_studio_check },\n', "")),
    ("no error code", "txt", ("net", ',\\"code\\":\\"not_linked\\"', "")),
    # The page, in the shape the inline step leaves it, and the table the fold is filled from.
    ("no asking word", "txt", ("page",
        '  setTimeout(function () { b.disabled = false; }, 10000);\n'
        '  say(m, W("orb.settings.check-now-asking"));\n',
        '  setTimeout(function () { b.disabled = false; }, 10000);\n')),
    ("not_linked says already", "txt", ("page", 'W("orb.settings.check-now-not-linked")',
                                        'W("orb.settings.check-now-already")')),
    ("no timer", "txt", ("page",
        '  b.disabled = true;\n  setTimeout(function () { b.disabled = false; }, 10000);\n',
        '  b.disabled = true;\n')),
    ("the button stays live", "txt", ("page",
        '  var b = $("chk"), m = $("chkmsg");\n  b.disabled = true;\n',
        '  var b = $("chk"), m = $("chkmsg");\n')),
    ("fold without the help line", "txt", ("fold",
        '<div class="lab">{{orb.settings.check-now-label}}<div class="help">'
        '{{orb.settings.check-now-help}}</div></div>',
        '<div class="lab">{{orb.settings.check-now-label}}</div>')),
    ("the refusal word is prose", "txt",
     ("page", r're:W\("orb\.settings\.refused", \{ why: e\.message \}\)', '"no help"')),
    ("a body on the request", "txt", ("page", 'postJSON("/api/v1/studio/check", {})',
                                      'postJSON("/api/v1/studio/check", { install: true })')),
    ("the page fetches itself", "txt", ("page", 'postJSON("/api/v1/studio/check", {})',
                                        'fetch("/api/v1/studio/check", { method: "POST" })')),
    ("word dropped", "txt", ("words", '"orb.settings.check-now-not-linked": {',
                              '"orb.settings.check-now-not-linked-x": {')),
]

STUBS = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef int bool;
#define true 1
#define false 0
typedef enum { ESP_OK = 0 } esp_err_t;
typedef struct httpd_req httpd_req_t;
static int starts, installs, linked = 1, on, status = 200;
static const char *sent = "";
static esp_err_t httpd_resp_set_type(httpd_req_t *r, const char *t) { (void) r; (void) t; return ESP_OK; }
static esp_err_t httpd_resp_set_hdr(httpd_req_t *r, const char *k, const char *v)
{ (void) r; (void) k; (void) v; return ESP_OK; }
static esp_err_t httpd_resp_set_status(httpd_req_t *r, const char *s)
{ (void) r; status = atoi(s); return ESP_OK; }
static esp_err_t httpd_resp_sendstr(httpd_req_t *r, const char *b) { (void) r; sent = b; return ESP_OK; }
static bool orb_studio_linked(void) { return linked; }
static bool orb_studio_on(void) { return on; }
static bool orb_studio_start(bool ask) { (void) ask; starts++; return true; }
static esp_err_t orb_app_install_post(httpd_req_t *r, int fd)
{ (void) r; (void) fd; installs++; return ESP_OK; }
"""

# Three ways in, each with the words the promise names: a linked orb that is idle must ask and
# answer asking; one already in a session must answer already_on and still ask; one that is not
# linked must answer not_linked, in 409, and must not ask. A mutant that breaks any of that fails
# the run it belongs to.
MAIN_CALL = r"""
int main(int argc, char **argv)
{
    const char *mode = argc > 1 ? argv[1] : "ask";
    if (!strcmp(mode, "unlinked")) linked = 0;
    if (!strcmp(mode, "on")) on = 1;
    (void) h_studio_check(0);
    if (installs) return 1;                       /* it went at the card, which is the ban */
    if (!strcmp(mode, "unlinked"))
        return !starts && status == 409 &&
               !strcmp(sent, "{\"error\":\"not_linked\",\"code\":\"not_linked\"}") ? 0 : 1;
    if (!strcmp(mode, "on"))
        return starts == 1 && status == 200 && !strcmp(sent, "{\"state\":\"already_on\"}") ? 0 : 1;
    return starts == 1 && status == 200 && !strcmp(sent, "{\"state\":\"asking\"}") ? 0 : 1;
}
"""

# Six edits to the handler's own text, each a way the promise could be broken that only a compiled
# run settles - what the function calls, on which way in, and with which bytes in the answer. They
# are built in a stub harness of the kind host_ota_retry_test.py raises; a mutant that would not
# compile is reported as the survivor it is, because it was never a mutant of this code.
C_MUTANTS = [
    ("unlinked asks anyway", '    if (!orb_studio_linked()) {\n', "    if (false) {\n"),
    ("install on the ask", '    (void)orb_studio_start(true);\n', "    (void)orb_app_install_post(req, 0);\n"),
    ("asks, and does not start", '    (void)orb_studio_start(true);\n', "    (void)0;\n"),
    ("the 409 says 200", '        httpd_resp_set_status(req, "409 Conflict");\n', ""),
    ("already_on is not told", "    const bool already_on = orb_studio_on();\n",
     "    const bool already_on = false;\n"),
    ("the asking body is the installing one", '"{\\"state\\":\\"asking\\"}"',
     '"{\\"state\\":\\"installing\\"}"'),
]


REGIONS = {"page": chk_section, "fold": fold_region}


def run_c_mutants():
    """Every C mutant, built and run three ways in. A build that gets all three right is then read
    by the same `check` the shipped tree goes through, and only a mutant that survives both is one."""
    body = handler_body(read(NET))
    if body is None:
        print("FAIL the firmware has no h_studio_check() to mutate")
        return 1
    tmp = tempfile.mkdtemp(prefix="hcnt.")
    survivors = []
    for label, old, new in C_MUTANTS:
        if old not in body:
            print("FAIL %s: the edit does not apply to the shipped handler" % label)
            survivors.append(label)
            continue
        mutant = body.replace(old, new, 1)
        src = os.path.join(tmp, "m.c")
        with open(src, "w", encoding="utf-8") as fh:
            fh.write(STUBS + mutant + MAIN_CALL)
        exe = os.path.join(tmp, "m.bin")
        built = subprocess.run(["gcc", "-w", "-o", exe, src],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if built.returncode:
            err = [ln for ln in built.stderr.decode().splitlines() if "error:" in ln]
            survivors.append("%s: the mutant would not compile (%s)"
                             % (label, err[0] if err else built.stderr.decode()[:160]))
            continue
        runs = dict((mode, subprocess.run([exe, mode], stdout=subprocess.PIPE,
                                          stderr=subprocess.STDOUT))
                    for mode in ("ask", "on", "unlinked"))
        if all(r.returncode == 0 for r in runs.values()):
            before = len(failures)
            print("-- %s (all three ways in answer right, so the readings must)" % label)
            check(read(PAGE), orb_page_words.load(WORDS),
                  read(NET).replace(body, mutant, 1), read(AUTH), "under this mutant")
            if len(failures) == before:
                survivors.append("%s: neither a run of it nor a reading of it" % label)
            del failures[before:]
        else:
            print("-- %s (the run refuses it: %s)"
                  % (label, " ".join(m for m, r in runs.items() if r.returncode)))
    shutil.rmtree(tmp, ignore_errors=True)
    for s in survivors:
        print("SURVIVOR " + s)
    return len(survivors)


def main():
    page, words = read(PAGE), orb_page_words.load(WORDS)
    net, auth = read(NET), read(AUTH)
    check(page, words, net, auth, "as shipped")
    shipped_regions = {"page": chk_section(page), "fold": fold_region(page)}
    for label, kind, (which, old, new) in MUTANTS:
        body = variant(which, old, new)
        if body is None:
            print("FAIL %s: the edit does not apply to the shipped %s" % (label, which))
            return 1
        if which in REGIONS and shipped_regions[which] == REGIONS[which](body):
            print("FAIL %s: the edit does not reach the %s it names" % (label, which))
            return 1
        print("-- %s" % label)
        before = len(failures)
        if which == "words":
            path = os.path.join(tempfile.gettempdir(), "hcnt-words.json")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(body)
            words = orb_page_words.load(path)
        check(body if which in ("page", "fold") else page, words,
              body if which == "net" else net, body if which == "auth" else auth,
              "under this edit")
        if len(failures) == before:
            print("SURVIVOR %s: the suite passed it" % label)
            return 1
        del failures[before:]
    print("host_check_now_test: PASS, and every mutation of the promise it fails")
    return 0


if __name__ == "__main__":
    if "--mutations" not in sys.argv:
        sys.exit(main())
    sys.exit(run_c_mutants())
