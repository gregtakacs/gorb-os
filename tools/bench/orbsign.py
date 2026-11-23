#!/usr/bin/env python3
"""orbsign.py — the bench tools' one signing helper (docs/specs/k2b-design.md §9).

Since K2 the orb refuses every request that is not OPEN unless it carries the §4
signature, so a bench script that dials /api/v1/sd with plain curl or urllib gets a
401 and learns nothing about the board. This is the one place a bench tool gets its
credentials: the SDK's own signing and the SDK's own pairing store, reached by path,
with nothing vendored — so a bench caller signs exactly like the phone does, and one
command makes every tool here work:

    python3 apps/sdk/orbsdk.py pair <ip>          # once per orb, knob press included

Two forms. As a module, for the Python tools:

    import orbsign
    status, body, headers = orbsign.request("192.168.2.32", "GET", "/api/v1/sd")

`request(host, method, path, body=b"", headers=None, timeout=30, store=None)` returns
the status, the body bytes and the response headers; an HTTP refusal comes back as its
status code rather than an exception, because a bench script that expects 409 job_busy
is asking a question, not hitting a wall. A transport failure raises what urllib raises.
`NotPaired` — whose message is the one sentence below — is raised when the orb enforces
K2 and this computer holds no pairing for it; Python tools print that sentence to stderr
and exit 2.

As a command, for the shell tools — one line of curl words for one request, good once
(the nonce is single-use):

    H=$(python3 tools/bench/orbsign.py headers POST "http://$IP/api/v1/sd/bundle?id=x" body.bin) || exit 2
    curl -s -m 30 -X POST --data-binary @body.bin $H "http://$IP/api/v1/sd/bundle?id=x"

The words are unquoted on purpose when handed to curl: no value carries a space. The
body file is the same file curl sends, since the signature covers the body's hash; with
no BODYFILE the empty body is what gets signed. An orb whose status carries no "auth"
(older firmware) prints an empty line, so the same script works against it unsigned.

`/`, `/api/v1/status` and `/api/v1/sd/preview` are OPEN (K2 §6) and go unsigned with no
status read first — a watcher that polls status every second should not cost two
requests. Everything else costs one open status read to learn the orb's mac, clock and
boot id. On 401 `stale_time` or `stale_boot` the clock is re-synced from the refusal and
the request is signed again with a fresh nonce, once (§4's retry rule).

Store: the SDK's own — `orbsdk.load_store(orbsdk.store_path(store))`, so `--store PATH`
and `$XDG_CONFIG_HOME` are honoured the way `orbsdk.py pair` honours them, and the row
is found by the mac status reports, falling back to the host as spelled.

usage: python3 tools/bench/orbsign.py [--store PATH] headers METHOD URL [BODYFILE]
"""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
SDK = os.path.join(ROOT, "apps", "sdk")
if SDK not in sys.path:
    sys.path.insert(0, SDK)

import orbauth        # noqa: E402  the §3-§5 protocol, by path: apps/sdk, nothing vendored
import orbsdk         # noqa: E402  the pairing store (§10): load_store / store_path / lookup


class NotPaired(Exception):
    """This orb enforces K2 and the store holds no caller for it. str() is the §9
    sentence, verbatim, with the host as it was given — the one thing a person reading
    a failed bench run can act on."""

    def __init__(self, host):
        Exception.__init__(
            self, "%s is not paired with this computer: run "
                  "python3 apps/sdk/orbsdk.py pair %s" % (host, host))


# K2 §6's OPEN class, with any query. A preview is a picture of a theme the caller
# could already see; status is what every unpaired tool reads first.
OPEN_PATHS = ("/", "/api/v1/status", "/api/v1/sd/preview")


def is_open(path):
    """True for the routes a K2 orb answers without credentials (K2 §6)."""
    return urllib.parse.urlsplit(path).path in OPEN_PATHS


def _target(path):
    """The request-target the signature covers: path and ?query, exactly as sent."""
    u = urllib.parse.urlsplit(path)
    return u.path + (("?" + u.query) if u.query else "")


def _send(method, host, target, body, headers, timeout):
    """One plain http call, signed or not — the same call either way, so what the orb
    sees from a bench tool is what the SDK sends. body None means send no body at all;
    b"" means the empty body with Content-Length: 0."""
    req = urllib.request.Request("http://%s%s" % (host, target),
                                 data=body, method=method.upper())
    pairs = list(headers.items()) if isinstance(headers, dict) else list(headers or ())
    if body is not None and not any(k.lower() == "content-type" for k, _ in pairs):
        pairs.append(("Content-Type", "application/octet-stream"))
    for k, v in pairs:
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read(), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read(), dict(e.headers)


def status(host, timeout=30):
    """GET /api/v1/status parsed: the auth flag, the mac, the clock and the boot id in
    one open read (K2 §4). {} for anything that is not a JSON object."""
    _st, raw, _h = _send("GET", host, "/api/v1/status", None, (), timeout)
    try:
        obj = json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        obj = {}
    return obj if isinstance(obj, dict) else {}


def pairing(host, store=None, obj=None):
    """The stored caller for this orb: by the mac the orb itself reports, falling back
    to the host as given. The SDK's own lookup, so a row `orbsdk.py pair` wrote is
    found here without a second format. A store that cannot be read is the same dead end
    as no store: NotPaired, never orbsdk's SystemExit — a long-running watch decides."""
    try:
        rec = orbsdk._pairing_for(store, str((obj or {}).get("mac") or ""), host)
    except SystemExit:
        rec = None
    if rec and rec.get("id") and rec.get("secret"):
        return rec
    raise NotPaired(host)


def ensure(host, store=None, timeout=10):
    """The pre-flight a long-running tool does once, before its first dial: a K2 orb this
    computer has no pairing for raises NotPaired here rather than on the hundredth poll,
    and an older orb that needs nothing passes. Nothing but the status read goes out."""
    obj = status(host, timeout)
    if obj.get("auth"):
        pairing(host, store, obj)


def _sign(rec, method, target, body, clock):
    """The six X-Orb-* headers for one request, over a fresh 16-byte nonce (§4). The one
    place a bench nonce is drawn, so a test can count signatures."""
    return orbauth.sign(bytes.fromhex(rec["secret"]), method, target, body or b"",
                        clock.now(), os.urandom(16).hex(), clock.boot, rec["id"])


def _refusal_code(body):
    txt = body.decode("utf-8", "replace") if isinstance(body, bytes) else (body or "")
    return orbsdk._refusal_code(txt)


def _resync(clock, host, body, timeout):
    """Fix the clock after a stale_time or stale_boot: the refusal carries the orb's
    epoch and boot (§4); an orb that answers without them gets a fresh status read. The
    retry is then a new signature at the corrected time, not the same one again."""
    obj = {}
    try:
        obj = json.loads(body.decode("utf-8", "replace") if isinstance(body, bytes)
                         else (body or ""))
    except ValueError:
        obj = {}
    if not isinstance(obj, dict):
        obj = {}
    if obj.get("epoch") is not None or obj.get("boot") is not None:
        clock.sync(obj)
    else:
        clock.sync(status(host, timeout))


def request(host, method, path, body=b"", headers=None, timeout=30, store=None):
    """One request to an orb, signed when that orb requires it (k2b-design §9).

    `host` is ip or ip:port; `path` is the route with its query. Returns
    (status, body_bytes, headers); an HTTP answer the orb gave is never an exception."""
    method = method.upper()
    target = _target(path)
    payload = body.encode("utf-8") if isinstance(body, str) else body
    if is_open(target):
        return _send(method, host, target, payload, headers, timeout)
    obj = status(host, timeout)
    if not obj.get("auth"):
        return _send(method, host, target, payload, headers, timeout)   # older firmware
    rec = pairing(host, store, obj)
    clock = orbauth.Clock()
    clock.sync(obj)
    st, raw, rh = 0, b"", {}
    for attempt in (0, 1):
        hdrs = dict(headers or {})
        hdrs.update(_sign(rec, method, target, payload, clock))
        st, raw, rh = _send(method, host, target, payload, hdrs, timeout)
        if (attempt == 0 and st == 401
                and _refusal_code(raw) in ("stale_time", "stale_boot")):
            _resync(clock, host, raw, timeout)
            continue
        break
    return st, raw, rh


def cmd_headers(method, url, bodyfile, store=None, timeout=10):
    """The curl words for one request (§9's shell form): over exactly the METHOD, the
    URL's path and query, and BODYFILE's bytes (empty when absent). Nothing goes out but
    the status read. Exit status: 0 and one line, 0 and an empty line for an orb without
    `auth`, 2 with the §9 sentence for an unpaired caller."""
    u = urllib.parse.urlsplit(url)
    host = u.netloc
    if not host:
        sys.stderr.write("orbsign: %s is not an orb URL (want http://<ip[:port]>/<route>)\n"
                         % url)
        return 2
    target = (u.path or "/") + (("?" + u.query) if u.query else "")
    if is_open(target):
        print("")
        return 0
    try:
        obj = status(host, timeout)
    except (urllib.error.URLError, OSError) as e:
        sys.stderr.write("orbsign: could not read %s's status: %s\n" % (host, e))
        return 2
    if not obj.get("auth"):
        print("")
        return 0
    try:
        rec = pairing(host, store, obj)
    except NotPaired as e:
        sys.stderr.write("%s\n" % e)
        return 2
    body = b""
    if bodyfile:
        try:
            with open(bodyfile, "rb") as f:
                body = f.read()
        except OSError as e:
            sys.stderr.write("orbsign: cannot read %s: %s\n" % (bodyfile, e))
            return 2
    clock = orbauth.Clock()
    clock.sync(obj)
    print(" ".join("-H %s:%s" % (k, v) for k, v in _sign(rec, method.upper(), target,
                                                        body, clock).items()))
    return 0


def cli(argv):
    """`[--store PATH] headers METHOD URL [BODYFILE]` — the only command, since a shell
    that wants to make the call itself can call `headers` and hand the words to curl."""
    args = list(argv)
    if not args or args[0] in ("-h", "--help", "help"):
        sys.stdout.write(__doc__.rstrip("\n") + "\n")
        return 0
    store = None
    while args and args[0].startswith("--"):
        opt = args.pop(0)
        if opt == "--store":
            if not args:
                sys.stderr.write("orbsign: --store wants a path\n")
                return 2
            store = args.pop(0)
        elif opt in ("-h", "--help"):
            sys.stdout.write(__doc__.rstrip("\n") + "\n")
            return 0
        else:
            sys.stderr.write("orbsign: unknown option %s (--help is the contract)\n" % opt)
            return 2
    if not args or args[0] != "headers":
        sys.stderr.write("orbsign: want `headers METHOD URL [BODYFILE]` "
                         "(--help is the contract)\n")
        return 2
    args.pop(0)
    if len(args) < 2:
        sys.stderr.write("orbsign: headers wants METHOD URL [BODYFILE]\n")
        return 2
    return cmd_headers(args[0], args[1], args[2] if len(args) > 2 else "", store)


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:]))
