# The firmware reads the signing headers by the names k2-design §4 gives, and a parity test reads every implementation's names

## Goal

Bench finding F1 (bench report integration-16cdceba on Bronze, 2026-11-19): the firmware's gate
reads `X-Orb-Body-SHA256` and `X-Orb-Signature`, while k2-design §4, Orb Manager's
`internal/orbauth`, orbfake (which uses `orbauth`), the Python SDK `apps/sdk/orbauth.py`, the bench
tools (`tools/bench/orbsign.py`, which signs through the SDK) and the orb's own page
`main/net/settings.html` all send `X-Orb-Body` and `X-Orb-Sig`. Every signed request from a real
client got 401 `bad_signature` from a real orb. The design doc is the contract and every other
implementation follows it, so the FIRMWARE changes. Nothing caught this because every live check
used orbfake (Go), which shares Orb Manager's names; this step adds the test that compares against
the C source.

## Read first

- `docs/specs/k2-design.md` §4 (lines ~105–150): the six headers and the eight-line canonical string.
- `main/net/orb_net.c` `gate_hdr()` and `gate_collect()` (~3050–3112): where the names are read.
- `main/net/orb_auth.c` `sign_of()` (~534–557) and the four `*_LABEL` defines (~100–103); `main/net/orb_auth.h` `orb_auth_req_t` and `orb_auth_check()`.
- `tools/orb-manager/internal/orbauth/orbauth.go`: `Names` (~351), `Canonical` (~325), the gate's header reads (`r.Headers.Get(Names[i])`, ~2040–2080), the label constants (~59–68).
- `tools/orb-manager/internal/orbfake/auth.go` `serveGate` (~331): orbfake reads headers only through `orbauth.RequestOf` / `orbauth.Names`.
- `apps/sdk/orbauth.py`: `sign()` (~135–147), `canonical()` (~119), the label constants (~28–32).
- `main/net/settings.html`: the `OA` object's `canonical` (~349) and the signer (~445–462), `LBL_*` (~240).
- `tools/bench/orbsign.py` (~140–150): it signs through `apps/sdk/orbauth.sign`.
- `tools/host_auth_test.py`: the pattern for building `orb_auth.c` + `orb_crypto.c` + `main/app/orb_json.c` with the host compiler, the rng queue that makes the boot id, caller id and secret known in advance, and `orb_auth_cable_pair` to seed a caller. Imitate it; do not edit it.
- `tools/host_auth_gate_test.py`: the repo's style for lifting code out of `orb_net.c` and for a `--mutations` mode where each named planted fault must be caught.

## Files owned

- modify: `main/net/orb_net.c` — the two names in `gate_collect()`, nothing else in this step
- create: `tools/host_auth_names_test.py` — the parity test and the compiled gate harness
- modify: `docs/specs/k2-design.md` — only if you find a real §4 drift worth a sentence (see Notes); otherwise leave it

## Contract

1. In `gate_collect()`, `rq->body` is read from the header `X-Orb-Body` and `rq->sig` from
   `X-Orb-Sig`. The other four names (`X-Orb-Caller`, `X-Orb-Boot`, `X-Orb-Time`, `X-Orb-Nonce`)
   already match and stay. No compatibility fallback to the old names: the old names were never in
   a release, and a second spelling is a second door.
2. `tools/host_auth_names_test.py`, runnable as `python3 tools/host_auth_names_test.py`, prints one
   line per failed check and ends with `host_auth_names_test: N checks, F failed` (exit 0 only when
   F is 0). It has three parts.

   **A. Static parity.** Extract from the SOURCE TEXT (regexes over the files, never hard-coded
   copies of the expected answer) and compare:
   - The six header names, keyed by role (caller, boot, time, nonce, body, sig), from:
     (1) C: every `rq->FIELD = gate_hdr(req, "NAME", …)` in `gate_collect()`, mapping the
     `orb_auth_req_t` field name to the role; (2) the page: the `headers["NAME"] = …` assignments in
     the signer in `settings.html`; (3) Go: the `Names` slice in `orbauth.go`, in its documented
     order (caller, boot, time, nonce, body, sig), plus a check that the Go gate reads each header
     through `Names[i]` and that neither `orbauth.go` nor `internal/orbfake/*.go` (tests excluded)
     reads an `X-Orb-` request header by a string literal of its own; (4) Python SDK: the keys of the
     dict `sign()` returns in `orbauth.py`; (5) `tools/bench/orbsign.py` builds its headers through
     `orbauth.sign(` and spells no `X-Orb-` request-header literal of its own except in comments and
     docstrings. All four sets must be identical to each other AND to the six names listed in
     `k2-design.md` §4.
   - The canonical string's field order, as a list of roles
     `[label, method, target, body, time, nonce, boot, caller]`, from: C `sign_of()` (the order of
     its `hmac_line` calls after the label update), Go `Canonical`, Python `canonical`, the page's
     `OA.canonical`, and the doc's eight-line block. All must agree.
   - The four labels (`GORB-CODE-1`, `GORB-PAIR-1`, `GORB-WRAP-1`, `GORB-HMAC-1`) and the bearer
     prefix (`orbk_`) as each of C, Go, Python and the page spells them (where the page has no
     bearer prefix, skip that one for the page only). C's `orb_hmac_update(&h, SIG_LABEL, 11)` length
     must equal the label's length.
   Each mismatch line names the role, the file and the two spellings.

   **B. The compiled gate.** Build a host driver from `orb_auth.c`, `orb_crypto.c`, `orb_json.c` and
   `gate_hdr()` + `gate_collect()` LIFTED VERBATIM from `orb_net.c` (by regex, dying by name if the
   function moves or is renamed, like the other lifting suites). Stub only what the lifted code
   needs: an `httpd_req_t` with `method`, `uri`, `content_len` and a header table looked up
   case-insensitively the way esp_http_server does; `httpd_req_get_hdr_value_len` /
   `httpd_req_get_hdr_value_str`; `HTTP_GET`/`HTTP_POST`; `HTTPD_MAX_URI_LEN`; `s_gate_nonce`,
   `s_setup_boot`, `s_ip`, `s_ap_up`, `NET_GATE_AP_IP`, `orb_mdns_hostname()`,
   `CONFIG_ORB_NET_HTTPD_PORT`, `esp_timer_get_time()`, `time()` (a settable clock), `strlcpy` if the
   host libc lacks it. The driver reads requests (method, request-target, header lines, body) and
   answers the `orb_auth_check()` verdict (status and code). Then, with the SDK
   (`apps/sdk/orbauth.py`) doing the signing:
   - a signed GET and a signed POST with a body, with the §4 names → passes the gate (verdict status 0
     / the pass value `orb_auth_check` uses);
   - the same request with `X-Orb-Body`/`X-Orb-Sig` renamed to `X-Orb-Body-SHA256`/`X-Orb-Signature`
     → refused 401;
   - header names sent in a different letter case (`x-orb-sig`) → passes (HTTP names are
     case-insensitive; the stub must model that);
   - a header longer than its buffer → treated as absent → refused, never read partially;
   - one byte of the body changed after signing → refused (`bad_signature` or the body-mismatch
     path the core uses; assert the code you observe and say which in a comment).

   **C. Replay.** `python3 tools/host_auth_names_test.py --replay FILE.json` builds the same driver,
   seeds it, runs every request in the file through `gate_collect()` + `orb_auth_check()`, prints one
   line per request `<method> <target> -> <status> <code>` and exits 0 only if every request passed.
   FILE.json:
   ```json
   {"caller": {"id": "<16 hex>", "secret": "<64 hex>", "name": "Orb Manager on x", "kind": "manager"},
    "boot": "<32 hex>", "now": <epoch seconds>,
    "sta_ip": "127.0.0.1", "port": 80, "mdns_host": "",
    "requests": [{"method": "GET", "target": "/api/v1/home", "headers": {"Host": "…", "X-Orb-Caller": "…"}, "body_hex": ""}]}
   ```
   Seed the boot id, the caller id and the secret through the rng queue (as host_auth_test does) and
   `orb_auth_cable_pair`; `kind` may be ignored if cable pairing fixes it. `port` replaces
   `CONFIG_ORB_NET_HTTPD_PORT` for the host check. A malformed FILE.json (missing key, wrong hex
   length, not JSON) → exit 2 with one line naming the problem, never a traceback.
3. `--root DIR` reads every source this test reads (C, page, Go, Python, doc) from DIR instead of the
   repository, so the lead can run it against an older tree. `--mutations` applies each of these
   planted faults to an in-memory copy and asserts the run then FAILS, printing
   `mutations: K of K caught`: the C name drifts (`X-Orb-Sig` → `X-Orb-Signature` in `gate_collect`),
   the page's name drifts, Go's `Names` drifts, the SDK's `sign()` key drifts, the C canonical order
   swaps `nonce` and `boot`, the Go canonical order swaps `time` and `body`, a label drifts in one
   implementation. Any uncaught mutation fails the run.

## Behaviour and edge cases

- Extraction that finds nothing (a renamed function, a moved dict) is a FAILED check naming what it
  looked for, never a pass over an empty set.
- The test needs only python3, a C compiler and the repo; no Go toolchain, no network, no device.
- Build in a `tempfile.mkdtemp()` directory and remove it; nothing is written into the repo.

## Acceptance criteria

1. `python3 tools/host_auth_names_test.py` → exit 0, last line `host_auth_names_test: N checks, 0 failed` with N ≥ 40.
2. `python3 tools/host_auth_names_test.py --mutations` → exit 0, `mutations: K of K caught`, K ≥ 7.
3. Against the pre-fix tree it FAILS: `T=$(mktemp -d); git archive c2b6649e | tar -x -C "$T"; python3 tools/host_auth_names_test.py --root "$T"` → exit 1, and the output names `X-Orb-Body-SHA256` and `X-Orb-Signature`.
4. `--replay` on a file you write in a temp dir with an SDK-signed request → exit 0; on a file with one wrong secret byte → exit 1; on `{}` → exit 2.
5. `git grep -n 'X-Orb-Body-SHA256\|X-Orb-Signature' -- main apps tools` → only lines in `tools/host_auth_names_test.py` (its mutations and old-name cases).
6. `python3 tools/host_auth_test.py` and `python3 tools/host_auth_gate_test.py` still pass.
7. The full gate: `bash docs/specs/i4-gate.sh` → `i4-gate: green`.

## Out of scope

- Do not modify `tools/host_auth_test.py`, `tools/host_auth_gate_test.py`, `apps/sdk/`, `tools/orb-manager/`, `main/net/settings.html`, `main/net/orb_auth.c`: they already follow §4.
- No other firmware change (memory, cards, uploads are later steps).
- Do not modify `docs/specs/i4-gate.sh` or any other `docs/specs/*.sh`.

## Notes

- The slice brief asks for "a host test that signs a request with the Python SDK and checks it with
  the C core": the C core (`orb_auth_check`) takes the values as struct fields, not headers by name;
  the names live only in `gate_collect()`. Part B is that test with the name mapping included, which
  is the half that broke.
- `tests/fixtures/k2-auth-vectors.json` holds no header names; leave it.
- If you find any other drift while extracting (for example the doc and the code disagreeing on a
  label), do not "fix" both sides: report it in your summary with file:line, and change only the
  firmware side if the doc and the other three agree.
