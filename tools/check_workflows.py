#!/usr/bin/env python3
"""check_workflows.py — workflow hygiene (docs/specs/release-flow-design.md §2.2).

    python3 tools/check_workflows.py [--root DIR]

Reads every .github/workflows/*.yml under DIR (default: this checkout) and refuses, one line
per finding, naming the file, the job and the step:

  * a `uses:` that is not pinned to a full 40-hex commit SHA (a local ./ path and a
    docker:// image pinned by @sha256 aside), or a pinned one without its `# vX.Y.Z` comment;
  * a job container or service image not pinned by @sha256 digest;
  * ORB_RELEASE_SIGNING_KEY named anywhere but release.yml's `sign-embeds` and
    release-seal.yml's `seal`, or in their job-level env (the key lives in one step's env);
  * in those two signing jobs: an environment other than their own (sign-embeds: release-embeds,
    seal: release-signing), a container not
    pinned by digest, a services block, permissions other than contents: read, a step that
    is neither actions/checkout, actions/download-artifact, actions/upload-artifact nor a
    bash `run:`, a checkout that keeps its credentials, a `run:` command that is not a shell
    builtin, a plain file tool, `sha256sum`, `base64`, `openssl pkey -pubout`, or a python
    running tools/orbsign.py, tools/make_trusted_keys.py, tools/release_bundle_check.py,
    tools/release_assets_check.py, tools/orb-manager/packaging/orb-shelf.py or `-m zipfile`;
    and any pip, apt, npm, curl or wget in their run text at all;
  * `vendored-shelf`, `publish_shelf` or `apps-dry-run` in a step or a job name: the site's byte
    mirror, the shelf's site upload and the dry run that posted it are retired
    (docs/specs/vendored-shelf-design.md §11); a closed build reaches the shelf only through the
    `closed` job of the same run. The design doc's own name, and a comment, are not findings;
  * ORB_SITE_TOKEN in a workflow at all (the site is published from the seal, not the shelf), and
    ORB_APPS_READ outside the two jobs that read closed builds: vendor.yml's `fetch` and
    release.yml's `closed`. In either of them the token belongs in one step's env, never the
    workflow's or the job's, and the job runs in the environment the design names (`vendor` and
    `orb-apps`), with permissions of contents: read and nothing else, no container, no services,
    no called workflow, steps that are only actions/checkout (kept credential-free),
    actions/upload-artifact or a bash `run:` running nothing but a shell builtin, a plain file
    tool, `tar` or `python3 tools/vendor_app.py`, and no pip, apt, npm, curl or wget, and no
    write to GITHUB_ENV or GITHUB_PATH;
  * `secrets.` in ci.yml, which runs a fork's pull request and has nothing to keep from it;
  * a `closed-unsigned` or `signed-embeds` upload without `retention-days: 1` (§11.3: the seal can
    sit hours behind them, waiting on an approval, and these are the two artifacts a closed
    build's bytes sit in).
  * a `${{ }}` expression inside any `run:` (values reach a script through env, never as
    script text);
  * a pull_request_target or workflow_run trigger, and `secrets: inherit`;
  * a job without its own `permissions:`, and write permissions at the workflow level.

Stdlib only: the YAML is read by a small block-style reader scoped to what workflow files
use (mappings, sequences, block scalars, flow sequences, quoted and plain scalars). It
refuses, as a finding, anything it cannot read rather than guess; tools/host_check_workflows_test.py
holds it to PyYAML on the real workflows wherever PyYAML is installed.

Exit 0 clean, 1 on any finding, 2 on a usage error.
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, ".."))

SECRET = "ORB_RELEASE_SIGNING_KEY"
SIGNING_JOBS = {("release.yml", "sign-embeds"), ("release-seal.yml", "seal")}
SIGNING_NAMES = {job for _, job in SIGNING_JOBS}
SIGNING_ACTIONS = {"actions/checkout", "actions/download-artifact", "actions/upload-artifact"}
SIGNING_TOOLS = {
    "tools/orbsign.py", "tools/make_trusted_keys.py", "tools/release_bundle_check.py",
    "tools/release_assets_check.py", "tools/orb-manager/packaging/orb-shelf.py",
}
# The commands a signing job's shell may run: shell keywords and builtins, and file tools
# that neither reach the network nor run code they are handed (no sed, awk, find, xargs).
SHELL_WORDS = {
    "set", "umask", "trap", "printf", "echo", "exit", "test", "[", "[[", "true", "false",
    ":", "shopt", "local", "read", "return", "break", "continue", "if", "then", "else",
    "elif", "fi", "for", "in", "do", "done", "while", "until", "!", "{", "}",
}
FILE_TOOLS = {"cp", "mv", "rm", "mkdir", "cat", "ls", "basename", "dirname", "cut", "head",
              "tail", "wc", "grep", "sort", "tr", "cmp", "sha256sum", "base64", "openssl"}
FORBIDDEN = re.compile(r"\b(pip3?|apt|apt-get|npm|curl|wget)\b")
SHA_PIN = re.compile(r"^[A-Za-z0-9_.\-]+/[A-Za-z0-9_.\-/]+@[0-9a-f]{40}$")
DIGEST = re.compile(r"@sha256:[0-9a-f]{64}$")

# The two jobs allowed to spend a closed-apps read token, and the environment that hands it over
# (design 11.2). The token buys private builds, so the job that holds it is held to the same
# shape a signing job is: nothing in it could take the download somewhere else.
READ_SECRET = "ORB_APPS_READ"
SITE_SECRET = "ORB_SITE_TOKEN"
READ_JOBS = {("vendor.yml", "fetch"), ("release.yml", "closed")}
READ_ENVS = {"fetch": "vendor", "closed": "orb-apps"}
READ_ACTIONS = {"actions/checkout", "actions/upload-artifact"}
READ_TOOLS = {"tools/vendor_app.py"}
# The reader that must run nothing but the vendorer: release.yml's `closed` job, the only one
# that runs unattended as part of a release. vendor.yml's `fetch` job reads the site's own
# version marker over HTTPS first, so curl is the point of it.
READ_STRICT = {"closed"}
# What the reader's shell may run: the signing job's file tools plus the tar it unpacks with
# (still no sed, awk, find or xargs, which could take a file somewhere the reader did not name).
READ_FILE_TOOLS = FILE_TOOLS | {"tar"}
# Artifacts a closed build's bytes sit in (§11.3, and this step's spec): the reader's download and
# the embeds that hold it. The unsigned shelf is open bytes and stays the runner's default: the
# seal needs it after the reader's copy has aged out, to rebuild the same run.
SHORT_LIVED = {"closed-unsigned", "signed-embeds"}
# The names this step's design retires. `vendored-shelf-design` is the design doc's own name.
RETIRED = re.compile(r"vendored-shelf(?!-design)|publish_shelf|apps-dry-run")


class ParseError(Exception):
    pass


# ---- a block-style YAML reader ------------------------------------------------------------

def _strip_comment(s):
    """s without a trailing ` # comment`, quotes respected."""
    q = None
    for i, c in enumerate(s):
        if q:
            if c == q:
                q = None
            elif c == "\\" and q == '"':
                continue
        elif c in "'\"" and (i == 0 or s[i - 1] in " \t[,:"):
            q = c
        elif c == "#" and (i == 0 or s[i - 1] in " \t"):
            return s[:i].rstrip()
    return s.rstrip()


def _scalar(s, where):
    s = s.strip()
    if not s:
        return None
    if s[0] == "'":
        if not s.endswith("'") or len(s) < 2:
            raise ParseError("%s: unterminated single-quoted scalar" % where)
        return s[1:-1].replace("''", "'")
    if s[0] == '"':
        if not s.endswith('"') or len(s) < 2:
            raise ParseError("%s: unterminated double-quoted scalar" % where)
        body, out, i = s[1:-1], [], 0
        while i < len(body):
            c = body[i]
            if c == "\\" and i + 1 < len(body):
                n = body[i + 1]
                out.append({"n": "\n", "t": "\t", '"': '"', "\\": "\\", "/": "/"}.get(n, "\\" + n))
                i += 2
                continue
            out.append(c)
            i += 1
        return "".join(out)
    if s[0] == "[":
        if not s.endswith("]"):
            raise ParseError("%s: a flow sequence that spans lines is not read here" % where)
        inner = s[1:-1].strip()
        if not inner:
            return []
        return [_scalar(x, where) for x in _split_flow(inner)]
    if s[0] == "{":
        if s == "{}":
            return {}
        raise ParseError("%s: a non-empty flow mapping is not read here" % where)
    if s[0] in "&*!":
        raise ParseError("%s: anchors, aliases and tags are not read here" % where)
    return s


def _split_flow(s):
    out, cur, q = [], [], None
    for c in s:
        if q:
            cur.append(c)
            if c == q:
                q = None
        elif c in "'\"":
            q = c
            cur.append(c)
        elif c == ",":
            out.append("".join(cur))
            cur = []
        else:
            cur.append(c)
    out.append("".join(cur))
    return out


KEY = re.compile(r"""^("(?:[^"\\]|\\.)*"|'[^']*'|[^\s"'#\-?:,\[\]{}][^:#]*?|-[^\s:#][^:#]*?)\s*:(?:\s+|$)(.*)$""")


class Reader:
    def __init__(self, text, name):
        if "\t" in text.replace("\t#", ""):
            # tabs are illegal YAML indentation; inside a block scalar they would be text, which
            # no workflow here carries, so any tab is refused rather than guessed about
            for n, line in enumerate(text.split("\n"), 1):
                if "\t" in line:
                    raise ParseError("%s:%d: a tab character" % (name, n))
        self.lines = text.split("\n")
        self.name = name

    def where(self, i):
        return "%s:%d" % (self.name, i + 1)

    def _sig(self, i):
        """Index of the next line at or after i that is neither blank nor only a comment."""
        while i < len(self.lines):
            s = self.lines[i].strip()
            if s and not s.startswith("#"):
                return i
            i += 1
        return i

    @staticmethod
    def _indent(line):
        return len(line) - len(line.lstrip(" "))

    def document(self):
        i = self._sig(0)
        if i < len(self.lines) and self.lines[i].strip() == "---":
            i = self._sig(i + 1)
        if i >= len(self.lines):
            return None
        value, i = self.block(i, self._indent(self.lines[i]))
        i = self._sig(i)
        if i < len(self.lines):
            raise ParseError("%s: unexpected text at indent %d" % (self.where(i), self._indent(self.lines[i])))
        return value

    def block(self, i, indent):
        content = self.lines[i][indent:]
        if content == "-" or content.startswith("- "):
            return self.sequence(i, indent)
        return self.mapping(i, indent)

    def sequence(self, i, indent):
        out = []
        while True:
            i = self._sig(i)
            if i >= len(self.lines):
                return out, i
            line = self.lines[i]
            n = self._indent(line)
            content = line[n:]
            if n != indent or not (content == "-" or content.startswith("- ")):
                if n > indent:
                    raise ParseError("%s: unexpected indent in a sequence" % self.where(i))
                return out, i
            rest = content[1:]
            if not rest.strip() or rest.strip().startswith("#"):
                j = self._sig(i + 1)
                if j < len(self.lines) and self._indent(self.lines[j]) > indent:
                    value, i = self.block(j, self._indent(self.lines[j]))
                else:
                    value, i = None, i + 1
                out.append(value)
                continue
            off = indent + 1 + (len(rest) - len(rest.lstrip(" ")))
            body = line[off:]
            if KEY.match(body):
                # `- key: value`: the item is a mapping whose keys sit at the item's text column
                self.lines[i] = " " * off + body
                value, i = self.mapping(i, off)
            else:
                value, i = self.value_of(i, body, indent)
            out.append(value)

    def mapping(self, i, indent):
        out = {}
        while True:
            i = self._sig(i)
            if i >= len(self.lines):
                return out, i
            line = self.lines[i]
            n = self._indent(line)
            if n < indent:
                return out, i
            content = line[n:]
            if n > indent:
                raise ParseError("%s: unexpected indent in a mapping" % self.where(i))
            if content == "-" or content.startswith("- "):
                return out, i
            m = KEY.match(content)
            if not m:
                raise ParseError("%s: not a `key: value` line" % self.where(i))
            key = _scalar(m.group(1), self.where(i))
            if key in out:
                raise ParseError("%s: duplicate key %r" % (self.where(i), key))
            rest = m.group(2)
            if not _strip_comment(rest):
                j = self._sig(i + 1)
                if j < len(self.lines):
                    jn = self._indent(self.lines[j])
                    jc = self.lines[j][jn:]
                    if jn > indent:
                        out[key], i = self.block(j, jn)
                        continue
                    if jn == indent and (jc == "-" or jc.startswith("- ")):
                        out[key], i = self.sequence(j, jn)
                        continue
                out[key], i = None, i + 1
                continue
            out[key], i = self.value_of(i, rest, indent)

    def value_of(self, i, rest, indent):
        """The value written after `key:` (or `- `) on line i: a block scalar, or a scalar
        that may fold onto more-indented continuation lines."""
        r = _strip_comment(rest)
        if re.match(r"^[|>][+-]?$", r):
            return self.block_scalar(i, r, indent)
        if r[:1] in "&*!":
            raise ParseError("%s: anchors, aliases and tags are not read here" % self.where(i))
        j = i + 1
        more = []
        while True:
            k = self._sig(j)
            if k >= len(self.lines) or self._indent(self.lines[k]) <= indent:
                break
            if r[:1] in "'\"[{":
                raise ParseError("%s: a quoted or flow scalar that spans lines is not read here" % self.where(k))
            if KEY.match(self.lines[k].strip()):
                raise ParseError("%s: a mapping under a scalar value" % self.where(k))
            more.append(_strip_comment(self.lines[k].strip()))
            j = k + 1
        if more:
            return " ".join([r] + more), j
        return _scalar(r, self.where(i)), i + 1

    def block_scalar(self, i, ind, indent):
        style, chomp = ind[0], ind[1:]
        j = i + 1
        raw = []
        while j < len(self.lines):
            line = self.lines[j]
            if line.strip() and self._indent(line) <= indent:
                break
            raw.append(line)
            j += 1
        while raw and not raw[-1].strip():
            raw.pop()
            j -= 1
        if not raw:
            return "", j
        bi = min(self._indent(x) for x in raw if x.strip())
        body = [x[bi:] if x.strip() else "" for x in raw]
        if style == "|":
            text = "\n".join(body)
        else:
            # folding: a break between two plain lines is a space, k empty lines between them
            # are k newlines, and a break next to a more-indented line is kept as it is
            text, last, empties = "", None, 0
            for x in body:
                if not x:
                    empties += 1
                    continue
                if last is None:
                    text = "\n" * empties + x
                elif last.startswith(" ") or x.startswith(" "):
                    text += "\n" * (empties + 1) + x
                else:
                    text += ("\n" * empties if empties else " ") + x
                last, empties = x, 0
        if chomp != "-":
            text += "\n"
        return text, self._sig(j) if j >= len(self.lines) else j


def load(text, name="<yaml>"):
    return Reader(text, name).document()


# ---- a shell reader, for the signing jobs' run: text ---------------------------------------

def shell_commands(text):
    """The simple commands of a bash script, each a list of words (quotes removed from the
    literal parts, expansions kept as text). Command substitutions are commands too."""
    cmds, cur, word = [], [], []
    stack = []          # contexts: 'cmd' (inside $( ... ) or ( ... )), '"' (double quote)
    in_word = False
    i, n = 0, len(text)

    def end_word():
        nonlocal word, in_word
        if in_word:
            cur.append("".join(word))
        word, in_word = [], False

    def end_cmd():
        nonlocal cur
        end_word()
        if cur:
            cmds.append(cur)
        cur = []

    while i < n:
        c = text[i]
        if stack and stack[-1] == '"':
            if c == '"':
                stack.pop()
            elif c == "\\" and i + 1 < n:
                word.append(text[i + 1])
                i += 2
                continue
            elif text.startswith("$(", i):
                saved = cur
                cur = []
                stack.append(("cmd", saved, word))
                word, in_word = [], False
                i += 2
                continue
            else:
                word.append(c)
            i += 1
            continue
        if c == "\\" and i + 1 < n:
            if text[i + 1] == "\n":
                i += 2
                continue
            word.append(text[i + 1])
            in_word = True
            i += 2
            continue
        if c == "'":
            j = text.find("'", i + 1)
            if j < 0:
                raise ParseError("unterminated single quote")
            word.append(text[i + 1:j])
            in_word = True
            i = j + 1
            continue
        if c == '"':
            stack.append('"')
            in_word = True
            i += 1
            continue
        if c == "#" and not in_word:
            j = text.find("\n", i)
            i = n if j < 0 else j
            continue
        if text.startswith("${", i):
            j, depth = i + 2, 1
            while j < n and depth:
                depth += {"{": 1, "}": -1}.get(text[j], 0)
                j += 1
            word.append(text[i:j])
            in_word = True
            i = j
            continue
        if text.startswith("$(", i):
            stack.append(("cmd", cur, word))
            cur, word, in_word = [], [], False
            i += 2
            continue
        if c == "(" and in_word and "".join(word).endswith("="):
            # an array assignment, name=( ... ): its words are data, not a command
            j, depth = i + 1, 1
            while j < n and depth:
                depth += {"(": 1, ")": -1}.get(text[j], 0)
                j += 1
            word.append(text[i:j])
            i = j
            continue
        if c == ")" and stack and isinstance(stack[-1], tuple):
            end_cmd()
            _, saved_cur, saved_word = stack.pop()
            cur, word = saved_cur, saved_word
            word.append("$(...)")    # back in the word (or the double quote) it opened in
            in_word = True
            i += 1
            continue
        if c in " \t":
            end_word()
            i += 1
            continue
        if c in "\n;&|()":
            end_cmd()
            i += 1
            continue
        if c in "<>":
            end_word()
            j = i
            while j < n and text[j] in "<>&0123456789":
                j += 1
            i = j
            # the redirection's target is the next word; read it and drop it
            while i < n and text[i] in " \t":
                i += 1
            if i < n and text[i] == '"':
                k = text.find('"', i + 1)
                i = n if k < 0 else k + 1
            else:
                while i < n and text[i] not in " \t\n;&|()":
                    i += 1
            continue
        word.append(c)
        in_word = True
        i += 1
    if stack:
        raise ParseError("unterminated quote or substitution")
    end_cmd()
    return cmds


ASSIGN = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)(\[[^\]]*\])?\+?=")
PYTHON = re.compile(r"(^|/)python3?$")
# Names whose value decides which program runs, or how: set by a step, they would let a file
# from an artifact stand in for the signer or a file tool.
LOADER_VARS = {"PATH", "LD_PRELOAD", "LD_LIBRARY_PATH", "LD_AUDIT", "PYTHONPATH", "PYTHONHOME",
               "PYTHONSTARTUP", "PYTHONUSERBASE", "PYTHONINSPECT", "BASH_ENV", "ENV", "IFS",
               "IDF_PYTHON_ENV_PATH", "SHELLOPTS", "BASHOPTS", "PROMPT_COMMAND"}


def command_refusal(words):
    """Why one simple command may not run in a signing job, or None."""
    k = 0
    while k < len(words) and ASSIGN.match(words[k]):
        name = ASSIGN.match(words[k]).group(1)
        if name in LOADER_VARS:
            return "sets %s, which decides what runs" % name
        k += 1
    words = words[k:]
    if not words:
        return None
    w = words[0]
    if w == "trap":
        # the trap's command runs later, in this shell: it is held to the same rules
        for arg in words[1:2]:
            try:
                inner = shell_commands(arg)
            except ParseError as e:
                return "a trap whose command cannot be read (%s)" % e
            for c in inner:
                why = command_refusal(c)
                if why:
                    return "a trap that " + why
        return None
    if w in SHELL_WORDS or w == "]]" or w == "]":
        return None
    if w in FILE_TOOLS:
        if w == "openssl" and (words[1:2] != ["pkey"] or "-pubout" not in words):
            return "runs openssl %s; a signing job runs only `openssl pkey ... -pubout`" % " ".join(words[1:2])
        return None
    if w == "$IDF_PYTHON_ENV_PATH/bin/python" or PYTHON.search(w):
        if len(words) < 2:
            return "runs a bare python"
        if words[1] in SIGNING_TOOLS:
            return None
        if words[1:3] == ["-m", "zipfile"]:
            return None
        return "runs python %s; a signing job's python runs only %s or -m zipfile" % (
            words[1], ", ".join(sorted(SIGNING_TOOLS)))
    return "runs `%s`, which a signing job may not run" % w


# ---- the checks ---------------------------------------------------------------------------

def _strings(node):
    if isinstance(node, dict):
        for k, v in node.items():
            yield str(k)
            yield from _strings(v)
    elif isinstance(node, list):
        for v in node:
            yield from _strings(v)
    elif node is not None:
        yield str(node)


def _mentions(node, word):
    return any(word in s for s in _strings(node))


def _image(node):
    if isinstance(node, dict):
        return node.get("image")
    return node


def check_text(name, text, out):
    """Line-level rules, read from the raw text so no `uses:` can hide from the reader."""
    for n, line in enumerate(text.split("\n"), 1):
        if not line.lstrip().startswith("#"):
            m = RETIRED.search(line)
            if m:
                out.append("%s:%d: names %s; the site's byte mirror and the shelf's site upload "
                           "are retired (design 11.1)" % (name, n, m.group(0)))
            if SITE_SECRET in line:
                out.append("%s:%d: names %s; a release run sends nothing to the site (design 11.4)"
                           % (name, n, SITE_SECRET))
        m = re.match(r"^\s*(?:-\s+)?uses:\s*(\S+)\s*(#.*)?$", line)
        if not m:
            continue
        ref, comment = m.group(1).strip("'\""), m.group(2) or ""
        if ref.startswith("./"):
            continue
        if ref.startswith("docker://"):
            if not DIGEST.search(ref):
                out.append("%s:%d: uses %s, not pinned by @sha256 digest" % (name, n, ref))
            continue
        if not SHA_PIN.match(ref):
            out.append("%s:%d: uses %s, not pinned to a 40-hex commit SHA" % (name, n, ref))
        elif not re.match(r"^#\s*v\d+(\.\d+)*\b", comment):
            out.append("%s:%d: uses %s without the `# vX.Y.Z` comment naming its tag" % (name, n, ref))


def check_doc(name, doc, out):
    if not isinstance(doc, dict):
        out.append("%s: not a workflow (no top-level mapping)" % name)
        return
    on = doc.get("on", doc.get(True))
    triggers = list(on.keys()) if isinstance(on, dict) else ([on] if isinstance(on, str) else (on or []))
    for t in triggers:
        if t in ("pull_request_target", "workflow_run"):
            out.append("%s: triggers on %s, which runs a fork's code with this repository's token and secrets" % (name, t))
    perms = doc.get("permissions")
    if perms is None:
        out.append("%s: no workflow-level permissions (set contents: read; jobs ask for more)" % name)
    elif perms == "write-all" or (isinstance(perms, dict) and "write" in perms.values()):
        out.append("%s: write permissions at the workflow level; a job that writes asks for it itself" % name)
    if _mentions(doc.get("env"), SECRET):
        out.append("%s: workflow-level env names %s" % (name, SECRET))
    if _mentions(doc.get("env"), READ_SECRET):
        out.append("%s: workflow-level env names %s; the closed-apps token lives in one step's env"
                   % (name, READ_SECRET))
    if name == "ci.yml" and _mentions(doc.get("env"), "secrets."):
        out.append("ci.yml: workflow-level env reads secrets.; CI runs a fork's pull request, "
                   "which has none to give it (design 11.3)")
    jobs = doc.get("jobs")
    if not isinstance(jobs, dict) or not jobs:
        out.append("%s: no jobs" % name)
        return
    for jid, job in jobs.items():
        where = "%s: job %s" % (name, jid)
        if not isinstance(job, dict):
            out.append("%s: not a mapping" % where)
            continue
        if "permissions" not in job:
            out.append("%s: declares no permissions of its own" % where)
        if job.get("secrets") == "inherit":
            out.append("%s: secrets: inherit hands every secret to the called workflow" % where)
        if name == "ci.yml" and _mentions(job, "secrets."):
            out.append("%s: reads secrets.; ci.yml runs a fork's pull request, which has none to "
                       "give it (design 11.3)" % where)
        if _mentions(job.get("env"), READ_SECRET):
            if (name, jid) not in READ_JOBS:
                out.append("%s: its job env names %s; only vendor.yml's `fetch` and release.yml's "
                           "`closed` may read a closed-apps token" % (where, READ_SECRET))
            else:
                out.append("%s: names %s in the job's env; the token is one step's, so one step "
                           "can spend it" % (where, READ_SECRET))
        img = _image(job.get("container"))
        if img is not None and not DIGEST.search(str(img)):
            out.append("%s: container %s is not pinned by @sha256 digest" % (where, img))
        for sid, svc in (job.get("services") or {}).items():
            simg = _image(svc)
            if simg is not None and not DIGEST.search(str(simg)):
                out.append("%s: service %s image %s is not pinned by @sha256 digest" % (where, sid, simg))
        signing = (name, jid) in SIGNING_JOBS
        if _mentions(job, SECRET) and not signing:
            out.append("%s: names %s; only release.yml's sign-embeds and release-seal.yml's seal may" % (where, SECRET))
        steps = job.get("steps") or []
        if not isinstance(steps, list):
            out.append("%s: steps is not a list" % where)
            continue
        if PUBLISH_FLIP.search(" ".join(st.get("run", "") for st in steps
                                        if isinstance(st, dict) and isinstance(st.get("run"), str))):
            env = job.get("environment")
            if (env.get("name") if isinstance(env, dict) else env) != PUBLISH_ENV:
                out.append("%s: makes a release public outside the %s environment (the owner's one click)"
                           % (where, PUBLISH_ENV))
        for k, step in enumerate(steps, 1):
            if not isinstance(step, dict):
                out.append("%s: step %d is not a mapping" % (where, k))
                continue
            run = step.get("run")
            if isinstance(run, str) and "${{" in run:
                out.append("%s: step %d (%s): a ${{ }} expression inside run:; pass it through env" % (
                    where, k, step.get("name") or "unnamed"))
            if _mentions(step.get("env"), READ_SECRET) and (name, jid) not in READ_JOBS:
                out.append("%s: step %d holds %s; only vendor.yml's `fetch` and release.yml's "
                           "`closed` may read a closed-apps token" % (where, k, READ_SECRET))
            # The secret read anywhere else in a step (its `with:`, its `run:`, its `if:`) hands
            # the token to an action or a script outside the one place the reader's env is: a
            # finding in every job, the two readers included. (The env var's NAME in a script is
            # how the reader spends it, and is fine.)
            if _mentions({kk: vv for kk, vv in step.items() if kk != "env"}, "secrets." + READ_SECRET):
                out.append("%s: step %d reads secrets.%s outside its env; the token reaches a "
                           "step only through that step's env" % (where, k, READ_SECRET))
            uses = step.get("uses")
            if isinstance(uses, str) and uses.split("@", 1)[0] == "actions/upload-artifact":
                w = step.get("with") or {}
                if w.get("name") in SHORT_LIVED and str(w.get("retention-days")) != "1":
                    out.append("%s: step %d (%s): its %s artifact is held for %s days; a job that "
                               "read a closed build keeps it a day (design 11.3)"
                               % (where, k, step.get("name") or "unnamed", w.get("name"),
                                  w.get("retention-days", "90")))
        if signing:
            check_signing(where, job, steps, out)
        if (name, jid) in READ_JOBS:
            check_read(where, job, steps, out)


# Each signing job's environment. sign-embeds signs in `release-embeds` and seal in
# `release-signing`; both hold the key, admit v*/test-v* tags only and have no reviewer.
SIGNING_ENVS = {"sign-embeds": "release-embeds", "seal": "release-signing"}

# The one click (owner 2026-11-30): a release goes public only from a job in the `publish`
# environment, whose reviewer is the owner. Any run: text that flips a draft to published counts.
PUBLISH_ENV = "publish"
PUBLISH_FLIP = re.compile(r"--draft[= ]false\b|-[Ff] +draft=false\b|\"draft\" *: *false")


def check_signing(where, job, steps, out):
    env = job.get("environment")
    env_name = env.get("name") if isinstance(env, dict) else env
    want = SIGNING_ENVS.get(where.rsplit("job ", 1)[-1], "release-signing")
    if env_name != want:
        out.append("%s: a signing job runs in the %s environment, not %r" % (where, want, env_name))
    if job.get("container") is None:
        out.append("%s: a signing job runs in the IDF container pinned by digest" % where)
    if job.get("services"):
        out.append("%s: a signing job runs no services" % where)
    if job.get("permissions") != {"contents": "read"}:
        out.append("%s: a signing job's permissions are contents: read and nothing else" % where)
    if _mentions(job.get("env"), SECRET):
        out.append("%s: names %s in the job's env; the key lives in one step's env" % (where, SECRET))
    for scope, env_map in [("job", job.get("env"))] + [
            ("step %d" % k, st.get("env")) for k, st in enumerate(steps, 1) if isinstance(st, dict)]:
        for var in sorted(set(env_map or {}) & LOADER_VARS):
            if scope == "job" and var == "IDF_PYTHON_ENV_PATH" and \
                    str(env_map[var]).startswith("/opt/esp/python_env/"):
                continue    # the one place the job names its interpreter: the image's IDF venv
            out.append("%s: %s env sets %s, which decides what runs" % (where, scope, var))
    if job.get("uses"):
        out.append("%s: a signing job calls no other workflow" % where)
    for k, step in enumerate(steps, 1):
        if not isinstance(step, dict):
            continue
        sw = "%s: step %d (%s)" % (where, k, step.get("name") or step.get("uses") or "unnamed")
        uses, run = step.get("uses"), step.get("run")
        if (uses is None) == (run is None):
            out.append("%s: a step is either an allowed action or a run:" % sw)
            continue
        if uses is not None:
            action = str(uses).split("@", 1)[0]
            if action not in SIGNING_ACTIONS:
                out.append("%s: uses %s; a signing job uses only %s" % (sw, action, ", ".join(sorted(SIGNING_ACTIONS))))
            if action == "actions/checkout":
                w = step.get("with") or {}
                if str(w.get("persist-credentials")).lower() != "false":
                    out.append("%s: a signing job's checkout sets persist-credentials: false" % sw)
            continue
        if step.get("shell") not in (None, "bash"):
            out.append("%s: shell %s; a signing job's steps are bash" % (sw, step.get("shell")))
        text = str(run)
        for m in FORBIDDEN.finditer(text):
            out.append("%s: `%s` in a signing job" % (sw, m.group(1)))
        for m in re.finditer(r"\bGITHUB_(ENV|PATH)\b", text):
            out.append("%s: writes GITHUB_%s, which changes what the job's later steps run" % (sw, m.group(1)))
        try:
            cmds = shell_commands(text)
        except ParseError as e:
            out.append("%s: its run: text cannot be read (%s)" % (sw, e))
            continue
        for words in cmds:
            why = command_refusal(words)
            if why:
                out.append("%s: %s" % (sw, why))


def read_refusal(words):
    """Why release.yml's `closed` job may not run WORDS, or None if it may."""
    if not words:
        return None
    w = words[0]
    if w in SHELL_WORDS or w in ("]]", "]"):
        return None
    if w in READ_FILE_TOOLS:
        return None
    if w in ("python", "python3"):
        if len(words) > 1 and words[1] in READ_TOOLS:
            return None
        return "runs python %s; the closed-builds reader's python runs only %s" % (
            words[1] if len(words) > 1 else "", ", ".join(sorted(READ_TOOLS)))
    return "runs `%s`, which a job holding %s may not run" % (w, READ_SECRET)


def check_read(where, job, steps, out):
    """The shape of a job that holds a closed-apps read token (design 11.2)."""
    env = job.get("environment")
    env_name = env.get("name") if isinstance(env, dict) else env
    want = READ_ENVS.get(where.rsplit("job ", 1)[-1])
    if env_name != want:
        out.append("%s: a job that reads %s runs in the %s environment, whose reviewers approved "
                   "the token, not %r" % (where, READ_SECRET, want, env_name))
    if job.get("container") is not None:
        out.append("%s: a job that reads %s runs on the runner, in no container: the interpreter "
                   "it runs is the one the checkout chose" % (where, READ_SECRET))
    if job.get("services"):
        out.append("%s: a job that reads %s runs no services" % (where, READ_SECRET))
    if job.get("permissions") != {"contents": "read"}:
        out.append("%s: a job that reads %s has permissions of contents: read and nothing else"
                   % (where, READ_SECRET))
    if job.get("uses"):
        out.append("%s: a job that reads %s calls no other workflow" % (where, READ_SECRET))
    if where.rsplit("job ", 1)[-1] not in READ_STRICT:
        return              # vendor.yml's fetch is the one reader that must reach the network
    for k, step in enumerate(steps, 1):
        if not isinstance(step, dict):
            continue
        sw = "%s: step %d (%s)" % (where, k, step.get("name") or step.get("uses") or "unnamed")
        uses, run = step.get("uses"), step.get("run")
        if (uses is None) == (run is None):
            out.append("%s: a step is either an allowed action or a run:" % sw)
            continue
        if uses is not None:
            action = str(uses).split("@", 1)[0]
            if action not in READ_ACTIONS:
                out.append("%s: uses %s; a job holding %s uses only %s"
                           % (sw, action, READ_SECRET, ", ".join(sorted(READ_ACTIONS))))
            if action == "actions/checkout":
                w = step.get("with") or {}
                if str(w.get("persist-credentials")).lower() != "false":
                    out.append("%s: the reader's checkout sets persist-credentials: false" % sw)
            continue
        if step.get("shell") not in (None, "bash"):
            out.append("%s: shell %s; the reader's steps are bash" % (sw, step.get("shell")))
        text = str(run)
        for m in FORBIDDEN.finditer(text):
            out.append("%s: `%s` in a job holding %s" % (sw, m.group(1), READ_SECRET))
        for m in re.finditer(r"\bGITHUB_(ENV|PATH)\b", text):
            out.append("%s: writes GITHUB_%s, which changes what the job's later steps run"
                       % (sw, m.group(1)))
        try:
            cmds = shell_commands(text)
        except ParseError as e:
            out.append("%s: its run: text cannot be read (%s)" % (sw, e))
            continue
        for words in cmds:
            why = read_refusal(words)
            if why:
                out.append("%s: %s" % (sw, why))


def check_root(root):
    wf = os.path.join(root, ".github", "workflows")
    out = []
    try:
        names = sorted(n for n in os.listdir(wf) if n.endswith((".yml", ".yaml")))
    except OSError as e:
        out.append("%s: cannot list (%s)" % (wf, e.strerror))
        return out, 0
    for name in names:
        with open(os.path.join(wf, name), encoding="utf-8") as f:
            text = f.read()
        check_text(name, text, out)
        try:
            doc = load(text, name)
        except ParseError as e:
            out.append("%s: cannot be read (%s)" % (name, e))
            continue
        check_doc(name, doc, out)
    return out, len(names)


def main(argv):
    root = ROOT
    args = list(argv[1:])
    while args:
        a = args.pop(0)
        if a == "--root" and args:
            root = args.pop(0)
        elif a in ("-h", "--help"):
            print(__doc__.strip())
            return 0
        else:
            sys.stderr.write("usage: check_workflows.py [--root DIR]\n")
            return 2
    out, n = check_root(root)
    for line in out:
        print("check_workflows: %s" % line)
    if out:
        print("check_workflows: %d finding%s in %d workflow file%s" % (
            len(out), "" if len(out) == 1 else "s", n, "" if n == 1 else "s"))
        return 1
    print("check_workflows: %d workflow files clean" % n)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
