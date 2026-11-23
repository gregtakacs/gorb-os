# k2b-6: the bench tools sign their requests

## Goal

Slice K2b (orb-os-net ruling 55, amended: "the bench tools sign their requests like any paired
caller"). Since K2 the orb refuses every non-open request without a signature, so the bench scripts
under `tools/bench/` and `tools/fbgrab.py` stopped working against K2 firmware. This step gives them
one signing helper built on the SDK's own signing (`apps/sdk/orbauth.py`) and pairing store
(`orbsdk.py pair`), moves every script onto it, and proves it against the enforcing double
`orbfake -paired` — never a real orb.

## Read first

- `docs/specs/k2b-design.md` §9 — the helper's contract, the not-paired sentence, the exemption.
- `docs/specs/k2-design.md` §4 (the signed headers, `stale_time`/`stale_boot` retry), §6 (which
  routes are `OPEN`).
- `apps/sdk/orbauth.py` — `sign(...)` (returns the header dict), `Clock` (sync from status, `now()`).
- `apps/sdk/orbsdk.py` ~705–860 — `default_store`, `store_path`, `load_store`, `_pairing_for`,
  `_status`, `_signed` (the retry), `_post`/`_get` (the "needs pairing first" rule), and
  `cmd_pair` ~973 (what `orbsdk.py pair <host>` stores).
- `tools/host_orbsdk_pair_test.py` — how a host test builds and starts `orbfake -paired -autopress`
  on a free port, pairs with `orbsdk.py pair` under a temporary `XDG_CONFIG_HOME`, and kills the
  double by its own pid. Imitate it (the Go lookup, the build, the cleanup).
- The tools to move (each: what it calls, how it gets the orb's address — most use `orb_bind`):
  `tools/fbgrab.py` (`/api/v1/fb`), `tools/bench/bench_menu_walk.py` (`/api/v1/screen`),
  `tools/bench/idle_watch.py` (`/api/v1/screen`), `tools/bench/theme_matrix.py` (`/api/v1/sd`,
  `/sd/theme`, `/apps/clear`, `/screen`, `/debug/dial`), `tools/bench/dial_spans.py`
  (`/api/v1/debug/dial`), `tools/bench/orb_watch.py` (`/api/v1/sd`), `tools/bench/turnsession.py`,
  `tools/bench/heap_watch.py` (status only: open), `tools/bench/flights_bench.sh`
  (`/api/v1/debug/flights`), `tools/bench/store_check.sh` (`/sd`, `/sd/theme`, `/sd/bundle`,
  `/apps/clear`), `tools/bench/bench_store.sh` (`/sd/rescan`, `/sd/bundle`, `/sd`),
  `tools/bench/scan_preview_stress.sh` (`/wifi/scan`, `/sd`). `grep -n "/api/v1/" tools/bench/* tools/fbgrab.py`
  is the inventory; `tools/bench/ap_cp_test.sh` is exempt (§9).
- `tools/orb-manager/cmd/orbfake/main.go` and `internal/orbfake/orbfake.go` — which of those routes
  the double serves (`/api/v1/fb`, `/screen`, `/log`, `/sd`, …).

## Files owned

- create: `tools/bench/orbsign.py` — the helper (module + `headers` command)
- create: `tools/host_bench_sign_test.py` — the proof against `orbfake -paired`
- modify: `tools/fbgrab.py`
- modify: `tools/bench/bench_menu_walk.py`, `tools/bench/idle_watch.py`, `tools/bench/theme_matrix.py`, `tools/bench/dial_spans.py`, `tools/bench/orb_watch.py`, `tools/bench/turnsession.py`, `tools/bench/heap_watch.py`
- modify: `tools/bench/flights_bench.sh`, `tools/bench/store_check.sh`, `tools/bench/bench_store.sh`, `tools/bench/scan_preview_stress.sh`

## Contract

`tools/bench/orbsign.py` exactly as k2b-design §9:

- Module: `request(host, method, path, body=b"", headers=None, timeout=30, store=None)` →
  `(status:int, body:bytes, headers:dict)`; raises `NotPaired(host)` (a `SystemExit`-free
  exception whose `str()` is the §9 sentence) when a signature is needed and no pairing exists.
  `host` is `ip` or `ip:port`. HTTP errors are returned as their status, not raised. Unsigned when
  the status has no `"auth"`, and for the `OPEN` paths (`/`, `/api/v1/status`,
  `/api/v1/sd/preview`, any query). Signed with `orbauth.sign(...)` and a fresh 16-byte nonce;
  once only, on 401 `stale_time`/`stale_boot`, re-sync from the refusal (or status) and resend.
  Python scripts catch `NotPaired`, print its sentence to stderr and exit 2.
- Command: `python3 tools/bench/orbsign.py [--store PATH] headers METHOD URL [BODYFILE]` prints one
  line of curl words (`-H X-Orb-Caller:<id> -H X-Orb-Boot:<boot> -H X-Orb-Time:<t> -H X-Orb-Nonce:<n> -H X-Orb-Body:<sha> -H X-Orb-Sig:<sig>`),
  the signature over exactly METHOD, the URL's path and query, and BODYFILE's bytes (empty when
  absent); prints an empty line for an orb without `auth`; on not paired, the §9 sentence on
  stderr and exit 2. `--help` documents both forms and the `orbsdk.py pair` prerequisite.
- The pairing store and its lookup are the SDK's (`orbsdk.load_store(orbsdk.store_path(store))`,
  matched by the status's `mac`, falling back to `host`), so one `python3 apps/sdk/orbsdk.py pair <ip>`
  makes every bench tool work. Import the SDK from `apps/sdk` by path; vendor nothing.
- Shell scripts: per request, `H=$(python3 "$ROOT/tools/bench/orbsign.py" headers POST "http://$IP/…" [file]) || exit 2`
  then `curl … $H …` (unquoted on purpose: the words carry no spaces). The body file passed to the
  signer is the same file curl sends (`--data-binary @file`); a request with no body signs the
  empty body (and sends `Content-Length: 0` as before).
- Python scripts: replace their `urllib` calls to non-open routes with `orbsign.request(...)`.
  Behaviour otherwise unchanged (same output, same timing, same flags).
- No script gains a new flag except an optional `--store PATH` passed through where a script
  already has an argparse (`fbgrab.py`, `dial_spans.py`, `heap_watch.py`); the default is the SDK's.

## Behaviour and edge cases (`tools/host_bench_sign_test.py`)

Build `orbfake` and start `orbfake -paired -autopress` on a free port (as `host_orbsdk_pair_test.py`
does); a temporary `XDG_CONFIG_HOME`; then:
1. Not paired yet: `orbsign.py headers GET http://127.0.0.1:<port>/api/v1/screen` → exit 2, stderr is
   exactly the §9 sentence with `127.0.0.1:<port>`, stdout empty. `python3 tools/fbgrab.py` against
   the double (however it is given an address) → exit 2 with the same sentence, no traceback.
2. `python3 apps/sdk/orbsdk.py pair 127.0.0.1:<port>` (the double autopresses).
3. `curl -s -o /dev/null -w '%{http_code}' $(orbsign.py headers GET <url>/api/v1/screen) <url>/api/v1/screen` → 200
   (and the same without the headers → 401). A POST through the shell form with a body file to a
   write route the double serves (e.g. `/api/v1/sd/mkdir` or `/api/v1/name`) → 200 or the route's
   own non-auth answer, never 401/403; the same words used twice → the second 401 `replayed`.
4. `orbsign.request(...)` GET `/api/v1/sd` → 200; a POST with a body → not 401; `/api/v1/status`
   goes unsigned (assert no `X-Orb-Sig` was sent, e.g. via a monkeypatched opener or by the
   double's transcript).
5. `python3 tools/fbgrab.py` against the double → exit 0 and an output file written (whatever
   `/api/v1/fb` the double serves is fine), and the same with `--store` pointing at an empty store
   → exit 2 with the §9 sentence.
6. A stale clock: monkeypatch the signer's time 400 s ahead → the request still succeeds (one
   `stale_time` re-sync), and exactly two requests were signed.
7. Every file under `tools/bench/` and `tools/fbgrab.py` that names a non-open `/api/v1/` route
   either uses `orbsign` or is `ap_cp_test.sh` (a static check over the files, so a future script
   that dials unsigned fails here).
8. `bash -n` on every modified `.sh`; `python3 -m py_compile` on every modified `.py`.

The test SKIPs (prints `SKIP`, exits 0) only when no Go toolchain is found, as
`host_orbsdk_pair_test.py` does. It kills only the pids it started.

## Acceptance criteria

1. `python3 tools/host_bench_sign_test.py | tail -2` → all passed, and it does not print `SKIP`.
2. `python3 tools/bench/orbsign.py --help` → exit 0, both forms described.
3. `python3 tools/host_orbsdk_pair_test.py | tail -1` → all passed (the SDK is untouched).
4. `make check-sandbox` → green apart from its named skips.

## Out of scope

- `apps/sdk/**` (use it, don't change it), `tools/orb-manager/**`, `main/**`,
  `tools/bench/ap_cp_test.sh`, bench scripts that dial no orb route.
- No serial, flashing or real-orb run: nothing in this step may touch a physical orb; the test talks
  only to the double on 127.0.0.1.

## Notes

- `orb_bind` (the clone's bound orb) stays the way scripts find their orb; the helper takes the
  address it is given.
- The SDK's `fail()` exits the process; the helper must not call it from `request` (raise
  `NotPaired` instead) so a long-running bench script can decide.
