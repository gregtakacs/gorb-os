#!/usr/bin/env python3
"""host_check_workflows_test.py — the workflow hygiene gate refuses what it is for (release flow S1).

Run:  python3 tools/host_check_workflows_test.py
Exit 0 = every case ok. Stdlib only (PyYAML, when installed, is the reference reader for the
parser cases and is skipped, said out loud, when it is not).

`tools/check_workflows.py` is what keeps the signing key in the two jobs that run nothing but
the signer, and every action pinned to a commit (docs/specs/release-flow-design.md §2.2, §10).
A gate like that is only worth its refusals, so each case here copies the repository's real
workflows into a temp root, plants one relapse with a text edit, runs the program on it in a
subprocess and asserts the exit code and the phrase that names the file, the job and the
step. The unmutated copy must pass: a gate that refuses everything proves nothing either.
"""
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, ".."))
TOOL = os.path.join(HERE, "check_workflows.py")
WF = os.path.join(ROOT, ".github", "workflows")

sys.path.insert(0, HERE)
import check_workflows as cw  # noqa: E402

CHECKOUT = "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1"


class Suite:
    def __init__(self):
        self.fails = 0
        self.tmp = tempfile.mkdtemp(prefix="check-workflows-")

    def ok(self, case):
        print("ok   %s" % case)

    def fail(self, case, why):
        self.fails += 1
        print("FAIL %s: %s" % (case, why))

    def close(self):
        shutil.rmtree(self.tmp, ignore_errors=True)
        print("%s" % ("all cases ok" if not self.fails else "%d case(s) failed" % self.fails))
        return 1 if self.fails else 0


def call(args):
    r = subprocess.run([sys.executable, TOOL] + args, capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def tree(suite, name, edits=(), extra=None):
    """A temp root holding the real workflows, with each (file, old, new) edit applied once."""
    root = os.path.join(suite.tmp, name)
    dst = os.path.join(root, ".github", "workflows")
    shutil.copytree(WF, dst)
    for fname, old, new in edits:
        p = os.path.join(dst, fname)
        with open(p, encoding="utf-8") as f:
            text = f.read()
        if old not in text:
            raise SystemExit("stale anchor in case %s: %r not in %s" % (name, old[:60], fname))
        with open(p, "w", encoding="utf-8") as f:
            f.write(text.replace(old, new, 1))
    for fname, text in (extra or {}).items():
        with open(os.path.join(dst, fname), "w", encoding="utf-8") as f:
            f.write(text)
    return root


def refused(suite, case, edits, phrase, extra=None):
    root = tree(suite, case.replace(" ", "-"), edits, extra)
    rc, out = call(["--root", root])
    if rc != 1:
        suite.fail(case, "exit %d, want 1\n%s" % (rc, out))
    elif phrase not in out:
        suite.fail(case, "no %r in:\n%s" % (phrase, out))
    else:
        suite.ok(case)


# ---- the real tree, and the command line ----------------------------------------------------

def case_real_tree(s):
    rc, out = call([])
    if rc == 0 and "workflow files clean" in out:
        s.ok("the repository's own workflows pass")
    else:
        s.fail("the repository's own workflows pass", "exit %d\n%s" % (rc, out))
    rc, out = call(["--root", tree(s, "copy")])
    if rc == 0:
        s.ok("an unmutated copy passes (the fixtures start green)")
    else:
        s.fail("an unmutated copy passes", out)


def case_usage(s):
    rc, out = call(["--bogus"])
    if rc == 2 and "usage:" in out:
        s.ok("an unknown flag is a usage error (exit 2)")
    else:
        s.fail("an unknown flag is a usage error", "exit %d %s" % (rc, out))
    rc, out = call(["--root", os.path.join(s.tmp, "nowhere")])
    if rc == 1 and "cannot list" in out:
        s.ok("a root with no workflows is refused in words")
    else:
        s.fail("a root with no workflows is refused", "exit %d %s" % (rc, out))


# ---- pins -----------------------------------------------------------------------------------

def case_pins(s):
    refused(s, "an action pinned by tag is refused",
            [("ci.yml", CHECKOUT, "actions/checkout@v7")],
            "ci.yml:")
    refused(s, "an action pinned by tag names the line and the ref",
            [("ci.yml", CHECKOUT, "actions/checkout@v7")],
            "uses actions/checkout@v7, not pinned to a 40-hex commit SHA")
    refused(s, "a short SHA is refused",
            [("vendor.yml", CHECKOUT, "actions/checkout@3d3c42e # v7.0.1")],
            "not pinned to a 40-hex commit SHA")
    refused(s, "a pin without its tag comment is refused",
            [("release-check.yml", CHECKOUT, "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1")],
            "without the `# vX.Y.Z` comment")
    refused(s, "a container by tag is refused",
            [("ci.yml", "espressif/idf:v5.5.6@sha256:bf72fe7a15c22849a9a94147301165a545fb8905d97c176cf748e3e4614cac84",
              "espressif/idf:v5.5.6")],
            "ci.yml: job fw-build: container espressif/idf:v5.5.6 is not pinned by @sha256 digest")
    refused(s, "a docker:// action without a digest is refused",
            [("ci.yml", "      - run: python3 tools/check_workflows.py\n",
              "      - run: python3 tools/check_workflows.py\n      - uses: docker://alpine:3.20\n")],
            "uses docker://alpine:3.20, not pinned by @sha256 digest")


# ---- the key --------------------------------------------------------------------------------

def case_key(s):
    refused(s, "the key named in a third job is refused",
            [("release-seal.yml", "      - name: The sums signature verifies\n        run: |\n",
              "      - name: The sums signature verifies\n        env:\n"
              "          KEY: ${{ secrets.ORB_RELEASE_SIGNING_KEY }}\n        run: |\n")],
            "release-seal.yml: job attach: names ORB_RELEASE_SIGNING_KEY")
    refused(s, "the key in the build job is refused",
            [("release.yml", "      REUSED: ${{ needs.preflight.outputs.base != '' }}\n    defaults:",
              "      REUSED: ${{ needs.preflight.outputs.base != '' }}\n      KEY: ${{ secrets.ORB_RELEASE_SIGNING_KEY }}\n    defaults:")],
            "release.yml: job build: names ORB_RELEASE_SIGNING_KEY")
    refused(s, "the key in another workflow's job called seal is refused",
            [("vendor.yml", "      HAVE: ${{ secrets.ORB_APPS_READ != '' }}",
              "      HAVE: ${{ secrets.ORB_RELEASE_SIGNING_KEY != '' }}")],
            "vendor.yml: job fetch: names ORB_RELEASE_SIGNING_KEY")
    refused(s, "the key at the workflow level is refused",
            [("release.yml", "\njobs:\n",
              "\nenv:\n  K: ${{ secrets.ORB_RELEASE_SIGNING_KEY }}\n\njobs:\n")],
            "release.yml: workflow-level env names ORB_RELEASE_SIGNING_KEY")
    refused(s, "the key in a signing job's job-level env is refused",
            [("release.yml", "      MODE: ${{ needs.preflight.outputs.mode }}\n      REUSED",
              "      MODE: ${{ needs.preflight.outputs.mode }}\n      KEY: ${{ secrets.ORB_RELEASE_SIGNING_KEY }}\n      REUSED")],
            "release.yml: job sign-embeds: names ORB_RELEASE_SIGNING_KEY in the job's env")
    refused(s, "sign-embeds outside release-embeds is refused (it is not the reviewed seal's environment)",
            [("release.yml", "    environment: release-embeds\n", "    environment: release-signing\n")],
            "release.yml: job sign-embeds: a signing job runs in the release-embeds environment, not 'release-signing'")
    refused(s, "a signing job outside release-signing is refused",
            [("release-seal.yml", "    environment: release-signing\n", "    environment: release\n")],
            "release-seal.yml: job seal: a signing job runs in the release-signing environment, not 'release'")
    # The one click (owner 2026-11-30): only the `publish` job, in the `publish` environment, flips a draft.
    refused(s, "the publish job outside the publish environment is refused",
            [("release-seal.yml", "    environment: publish\n", "")],
            "release-seal.yml: job publish: makes a release public outside the publish environment")
    refused(s, "a draft flipped from attach (no click) is refused",
            [("release-seal.yml",
              '          gh release upload "$TAG" sums/sha256sums.txt sums/sha256sums.txt.sig --clobber\n',
              '          gh release upload "$TAG" sums/sha256sums.txt sums/sha256sums.txt.sig --clobber\n'
              '          gh release edit "$TAG" --draft=false\n')],
            "release-seal.yml: job attach: makes a release public outside the publish environment")
    refused(s, "a draft flipped through the API from release.yml's draft job is refused",
            [("release.yml", 'gh workflow run release-seal.yml --ref "$TAG" -f tag="$TAG"',
              'gh api -X PATCH "repos/$GITHUB_REPOSITORY/releases/1" -F draft=false')],
            "release.yml: job draft: makes a release public outside the publish environment")
    refused(s, "a signing job without the digest-pinned container is refused",
            [("release-seal.yml",
              "    container: espressif/idf:v5.5.6@sha256:bf72fe7a15c22849a9a94147301165a545fb8905d97c176cf748e3e4614cac84 # v5.5.6\n    env:\n      # The image's IDF venv; set",
              "    env:\n      # The image's IDF venv; set")],
            "release-seal.yml: job seal: a signing job runs in the IDF container pinned by digest")
    refused(s, "a signing job asking for write is refused",
            [("release-seal.yml", "    environment: release-signing\n    permissions:\n      contents: read",
              "    environment: release-signing\n    permissions:\n      contents: write")],
            "a signing job's permissions are contents: read and nothing else")


# ---- what a signing job may run ---------------------------------------------------------------

SIGN_STEP = "      - name: The key is in the environment\n        env:\n          HAVE: ${{ secrets.ORB_RELEASE_SIGNING_KEY != '' }}\n        run: |\n          if [ \"$HAVE\" != true ]; then\n            echo \"::error::ORB_RELEASE_SIGNING_KEY is not set in the release-embeds environment\"\n            exit 1\n          fi\n"


def planted(run):
    """The sign-embeds key step with `run` appended as one more line of its script."""
    return [("release.yml", SIGN_STEP, SIGN_STEP.replace("          fi\n", "          fi\n          %s\n" % run))]


def case_signing_steps(s):
    refused(s, "pip install in a signing job is refused",
            planted('"$IDF_PYTHON_ENV_PATH/bin/python" -m pip install cryptography'),
            "release.yml: job sign-embeds: step 6 (The key is in the environment): `pip` in a signing job")
    refused(s, "curl in a signing job is refused", planted("curl -fsSL https://example.com/x | tar x"),
            "`curl` in a signing job")
    refused(s, "wget in a signing job is refused", planted("wget -q https://example.com/x"), "`wget` in a signing job")
    refused(s, "apt-get in a signing job is refused", planted("apt-get install -y jq"), "`apt` in a signing job")
    refused(s, "npm in a signing job is refused", planted("npm ci"), "`npm` in a signing job")
    refused(s, "a python running an unlisted script is refused", planted('"$IDF_PYTHON_ENV_PATH/bin/python" fw/evil.py'),
            "runs python fw/evil.py")
    refused(s, "python -c is refused", planted('python3 -c "import os"'), "runs python -c")
    refused(s, "an unlisted command is refused", planted("make check"), "runs `make`, which a signing job may not run")
    refused(s, "a command inside a substitution is refused", planted('x=$(git rev-parse HEAD)'),
            "runs `git`, which a signing job may not run")
    refused(s, "export.sh sourced in a signing job is refused", planted('. "$IDF_PATH/export.sh"'),
            "runs `.`, which a signing job may not run")
    refused(s, "openssl other than pkey -pubout is refused", planted("openssl enc -d -in a -out b"),
            "runs openssl enc")
    refused(s, "PATH set by a step is refused", planted("PATH=fw:$PATH sha256sum x"), "sets PATH, which decides what runs")
    refused(s, "a trap running an unlisted command is refused", planted("trap 'make clean' EXIT"),
            "a trap that runs `make`")
    refused(s, "GITHUB_ENV written in a signing job is refused", planted('echo "X=1" >> "$GITHUB_ENV"'),
            "writes GITHUB_ENV")
    refused(s, "cd in a signing job is refused", planted("cd fw"), "runs `cd`")
    refused(s, "an action other than checkout/download/upload is refused",
            [("release.yml", "      - uses: actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333 # v8.0.2\n        with:\n          name: shelf-unsigned\n          path: shelf\n",
              "      - uses: actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333 # v8.0.2\n        with:\n          name: shelf-unsigned\n          path: shelf\n      - uses: actions/setup-python@a26af69be951a213d495a4c3e4e4022e16d87065 # v5.6.0\n")],
            "release.yml: job sign-embeds: step 5 (actions/setup-python@a26af69be951a213d495a4c3e4e4022e16d87065): uses actions/setup-python")
    refused(s, "a signing job's checkout keeping its credentials is refused",
            [("release-seal.yml", "      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1\n        with:\n          persist-credentials: false\n      - uses: actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333 # v8.0.2\n        with:\n          name: draft-assets",
              "      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1\n      - uses: actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333 # v8.0.2\n        with:\n          name: draft-assets")],
            "release-seal.yml: job seal: step 1 (actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1): a signing job's checkout sets persist-credentials: false")
    refused(s, "a non-bash shell in a signing job is refused",
            [("release.yml", SIGN_STEP, SIGN_STEP.replace("        run: |\n", "        shell: python\n        run: |\n"))],
            "shell python; a signing job's steps are bash")


# ---- everywhere ------------------------------------------------------------------------------

def case_everywhere(s):
    refused(s, "an expression inside run: is refused",
            [("vendor.yml", 'echo "orb-apps releases: ${list[*]}"', 'echo "orb-apps releases: ${{ inputs.tags }}"')],
            "vendor.yml: job input: step 1 (The input is one to eight orb-apps release tags, one per app): a ${{ }} expression inside run:")
    refused(s, "pull_request_target is refused",
            [("ci.yml", "on:\n  pull_request:\n", "on:\n  pull_request_target:\n")],
            "ci.yml: triggers on pull_request_target")
    refused(s, "secrets: inherit is refused",
            [("release.yml", "  closed:\n",
              "  seal-called:\n    permissions:\n      contents: read\n    uses: ./.github/workflows/release-seal.yml\n"
              "    secrets: inherit\n    with:\n      tag: x\n\n  closed:\n")],
            "release.yml: job seal-called: secrets: inherit")
    refused(s, "a job without its own permissions is refused",
            [("ci.yml", "    name: apps and SDK\n    needs: [shelf]\n    runs-on: ubuntu-24.04\n    permissions:\n      contents: read\n",
              "    name: apps and SDK\n    needs: [shelf]\n    runs-on: ubuntu-24.04\n")],
            "ci.yml: job apps: declares no permissions of its own")
    refused(s, "write permissions at the workflow level are refused",
            [("vendor.yml", "permissions:\n  contents: read\n\n# One run at a time",
              "permissions:\n  contents: write\n\n# One run at a time")],
            "vendor.yml: write permissions at the workflow level")
    refused(s, "a file the reader cannot read is refused, not passed",
            [], "bad.yml: cannot be read", extra={"bad.yml": "name: x\non: push\njobs:\n  a: &anchor\n    runs-on: x\n"})


# ---- the closed-builds reader (design 11.2), and the mirror the shelf no longer posts (§11.1) ---

# Three regions of release.yml's `closed` job, planted apart from one another.
CLOSED_FETCH = '        run: python3 tools/vendor_app.py --fetch-pinned --dest-root "$RUNNER_TEMP/closed"\n'
CLOSED_HEAD = "    environment: orb-apps\n    permissions:\n      contents: read\n    steps:\n"
CLOSED_CHECKOUT = ("      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1\n"
                   "        with:\n"
                   "          fetch-depth: 0          # the pins it reads are the tree's\n"
                   "          persist-credentials: false\n")
CLOSED_UPLOAD = ("          name: closed-unsigned\n"
                 "          path: ${{ runner.temp }}/closed/tools/orb-manager\n"
                 "          if-no-files-found: error\n"
                 "          retention-days: 1\n")
DOWNLOAD = ("      - uses: actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333 # v8.0.2\n"
            "        with:\n          name: sums\n")
EMBEDS_UPLOAD = ("          name: signed-embeds\n          path: out\n          if-no-files-found: error\n"
                 "          # one day: this artifact carries the signed closed builds (§11), the only place after\n"
                 "          # the closed job's own upload that they sit on a run page\n"
                 "          retention-days: 1\n")


def case_closed_reader(s):
    # The names this design retires (11.1): the site's byte mirror and the shelf's site upload.
    refused(s, "the mirror's name on an artifact is refused",
            [("release.yml", "          name: closed-unsigned\n", "          name: vendored-shelf\n")],
            "names vendored-shelf; the site's byte mirror")
    refused(s, "the site uploader back in the reader is refused",
            [("release.yml", CLOSED_FETCH,
              '        run: python3 tools/publish_shelf.py --shelf "$RUNNER_TEMP/closed"\n')],
            "names publish_shelf")
    refused(s, "the retired apps dry run coming back is refused",
            [("release.yml", "  closed:\n",
              "  apps-dry-run:\n    permissions:\n      contents: read\n    runs-on: ubuntu-24.04\n"
              "    steps:\n      - run: ':'\n\n  closed:\n")],
            "names apps-dry-run")
    refused(s, "a site token in the release run is refused",
            [("release.yml", "          ORB_APPS_READ: ${{ secrets.ORB_APPS_READ }}\n",
              "          ORB_APPS_READ: ${{ secrets.ORB_APPS_READ }}\n"
              "          ORB_SITE_TOKEN: ${{ secrets.ORB_SITE_TOKEN }}\n")],
            "names ORB_SITE_TOKEN")

    # The token's owner (11.2): two named jobs, each in its own step's env, nowhere else.
    refused(s, "the closed-apps token at CI's workflow level is refused",
            [("ci.yml", "env:\n  ORB_CLOSED: absent\n",
              "env:\n  ORB_CLOSED: absent\n  ORB_APPS_READ: ${{ secrets.ORB_APPS_READ }}\n")],
            "ci.yml: workflow-level env names ORB_APPS_READ")
    refused(s, "the closed-apps token in a CI job's env is refused",
            [("ci.yml", "    name: workflow hygiene\n    runs-on: ubuntu-24.04\n",
              "    name: workflow hygiene\n    env:\n      READ: ${{ secrets.ORB_APPS_READ }}\n"
              "    runs-on: ubuntu-24.04\n")],
            "ci.yml: job workflows: its job env names ORB_APPS_READ")
    refused(s, "the closed-apps token on the reader's job env is refused",
            [("release.yml", CLOSED_HEAD,
              CLOSED_HEAD.replace("    steps:\n",
                                  "    env:\n      ORB_APPS_READ: ${{ secrets.ORB_APPS_READ }}\n    steps:\n"))],
            "release.yml: job closed: names ORB_APPS_READ in the job's env")
    refused(s, "the closed-apps token handed to an action's with: is refused",
            [("release.yml", "        run: python3 tools/vendor_app.py --fetch-pinned --dest-root \"$RUNNER_TEMP/closed\"\n",
              "        run: python3 tools/vendor_app.py --fetch-pinned --dest-root \"$RUNNER_TEMP/closed\"\n"
              "      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1\n"
              "        with:\n          token: ${{ secrets.ORB_APPS_READ }}\n          persist-credentials: false\n")],
            "reads secrets.ORB_APPS_READ outside its env")
    refused(s, "any secret in ci.yml is refused",
            [("ci.yml", "      - run: python3 tools/check_workflows.py\n",
              "      - name: A token CI cannot have\n        env:\n          KEY: ${{ secrets.A_KEY }}\n"
              "        run: ':'\n      - run: python3 tools/check_workflows.py\n")],
            "ci.yml: job workflows: reads secrets.")

    # The reader's shape (11.2), held to the same narrowness a signing job is.
    refused(s, "the reader outside the orb-apps environment is refused",
            [("release.yml", "    environment: orb-apps\n", "    environment: vendor\n")],
            "release.yml: job closed: a job that reads ORB_APPS_READ runs in the orb-apps "
            "environment, whose reviewers approved the token, not 'vendor'")
    refused(s, "the reader asking for write is refused",
            [("release.yml", CLOSED_HEAD, CLOSED_HEAD.replace("      contents: read", "      contents: write"))],
            "a job that reads ORB_APPS_READ has permissions of contents: read and nothing else")
    refused(s, "the reader in a container is refused",
            [("release.yml", "    environment: orb-apps\n",
              "    environment: orb-apps\n    container: python:3.12\n")],
            "runs on the runner, in no container")
    refused(s, "curl in the closed-builds reader is refused",
            [("release.yml", CLOSED_FETCH,
              '        run: |\n          curl -sfL https://theorb.studio/api/apps -o "$RUNNER_TEMP/x"\n'
              + CLOSED_FETCH.replace("        run: ", "          "))],
            "`curl` in a job holding ORB_APPS_READ")
    refused(s, "an unlisted command in the closed-builds reader is refused",
            [("release.yml", CLOSED_FETCH,
              '        run: |\n          make embeds\n' + CLOSED_FETCH.replace("        run: ", "          "))],
            "runs `make`, which a job holding ORB_APPS_READ may not run")
    refused(s, "the reader's python running another script is refused",
            [("release.yml", CLOSED_FETCH, "        run: python3 tools/release_assets_check.py --tag x\n")],
            "the closed-builds reader's python runs only tools/vendor_app.py")
    refused(s, "the reader's checkout keeping its credentials is refused",
            [("release.yml", CLOSED_CHECKOUT, CLOSED_CHECKOUT.replace(
                "          persist-credentials: false\n", ""))],
            "the reader's checkout sets persist-credentials: false")
    refused(s, "the reader downloading an artifact is refused",
            [("release.yml", CLOSED_CHECKOUT, CLOSED_CHECKOUT + DOWNLOAD)],
            "uses actions/download-artifact; a job holding ORB_APPS_READ uses only")

    # One day, not 90 (11.3): an approval can leave the seal hours behind these two.
    refused(s, "the reader's artifact without its one-day retention is refused",
            [("release.yml", CLOSED_UPLOAD, CLOSED_UPLOAD.replace("          retention-days: 1\n", ""))],
            "its closed-unsigned artifact is held for 90 days")
    refused(s, "the signed embeds without their one-day retention are refused",
            [("release.yml", EMBEDS_UPLOAD, EMBEDS_UPLOAD.replace("          retention-days: 1\n", ""))],
            "its signed-embeds artifact is held for 90 days")


# ---- the reader -----------------------------------------------------------------------------

def case_reader(s):
    try:
        import yaml
    except ImportError:
        print("SKIP the reader against PyYAML: PyYAML is not installed here")
        return

    def norm(x):
        if isinstance(x, bool):
            return str(x).lower()
        if isinstance(x, (int, float)):
            return str(x)
        if isinstance(x, dict):
            return {("on" if k is True else str(k)): norm(v) for k, v in x.items()}
        if isinstance(x, list):
            return [norm(v) for v in x]
        return x

    files = sorted(os.path.join(WF, n) for n in os.listdir(WF) if n.endswith(".yml"))
    for p in files:
        with open(p, encoding="utf-8") as f:
            text = f.read()
        case = "the reader reads %s as PyYAML does" % os.path.basename(p)
        if cw.load(text, p) == norm(yaml.safe_load(text)):
            s.ok(case)
        else:
            s.fail(case, "the two readers disagree")
    snippets = {
        "folded with a more-indented line": "a: >-\n  x\n  y\n\n  z\n    w\n  v\n",
        "literal, kept and stripped": "a: |\n  x\n\n  y\nb: |-\n  q\n",
        "flow sequence and quotes": "a: [x, 'y z', \"w\"]\nb: 'it''s'\nc: \"q\\\"r\"\n",
        "sequence of mappings at the key's indent": "a:\n- b: 1\n  c: 2\n- d\n",
        "comments and empty mapping": "a: {}   # none\nb: x # c\nc: 'x # not a comment'\n",
        "plain scalar folded over lines": "a: one\n  two\n  three\nb: 1\n",
    }
    for what, text in snippets.items():
        case = "the reader: %s" % what
        if cw.load(text) == norm(yaml.safe_load(text)):
            s.ok(case)
        else:
            s.fail(case, "%r vs %r" % (cw.load(text), norm(yaml.safe_load(text))))


def case_shell(s):
    got = cw.shell_commands('a=$(x "$(y z)") && b; "c d" e | f\n# g\nh=(i j) k \\\n  l > m')
    want = [["y", "z"], ["x", "$(...)"], ["a=$(...)"], ["b"], ["c d", "e"], ["f"], ["h=(i j)", "k", "l"]]
    if got == want:
        s.ok("the shell reader splits commands, substitutions, arrays and redirections")
    else:
        s.fail("the shell reader splits commands", "%r" % got)


def main():
    s = Suite()
    for fn in (case_real_tree, case_usage, case_pins, case_key, case_signing_steps, case_everywhere,
               case_closed_reader, case_reader, case_shell):
        fn(s)
    return s.close()


if __name__ == "__main__":
    sys.exit(main())
