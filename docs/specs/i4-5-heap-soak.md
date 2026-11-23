# A bench script that samples the orb's heap idle and under signed requests

## Goal

Bench finding F2's second half: the host can prove what the build costs, but only the bench can
show what a running orb does with what is left. The owner will compare a fresh boot with the v1.8.0
clock against one with the v1.8.2 clock, each sampled every minute for 10 minutes with no requests,
then for 10 minutes with signed requests every 10 s (the bench report's own suggestion). This step
writes that tool, `tools/bench/heap_soak.py`, and its host test. It touches no firmware.

## Read first

- `tools/bench/orbsign.py` — the ONLY way a bench tool signs (`orbsign.request(host, method, path, …)`,
  `orbsign.NotPaired`, the `--store` convention). The open routes go unsigned by themselves.
- `tools/bench/heap_watch.py` — an older heap watcher (serial + polls): the column names and the
  TSV style to imitate. Do not modify it.
- `tools/host_bench_sign_test.py` — how a bench tool is tested against `orbfake -paired -autopress`
  on 127.0.0.1 with a temporary `XDG_CONFIG_HOME` and `orbsdk.py pair`; and its static sweep (item 7)
  that every tools/bench file naming a non-OPEN route signs through orbsign. The new script must pass
  that sweep as it stands.
- The full status body's heap fields (`main/net/orb_net.c` `h_status`, or
  `tools/orb-manager/internal/orbfake` for what the double serves): `heap_internal`,
  `heap_internal_largest`, `heap_psram`, `internal.{min_free,free_blocks,dma_free,dma_largest,dma_min_free,tls_live}`,
  `psram.{largest,min_free}`, `uptime_s`, `rst_name`, `fw`, `apps` (each app's slug and version).

## Files owned

- create: `tools/bench/heap_soak.py` — the tool
- create: `tools/host_heap_soak_test.py` — its host test

## Contract

`python3 tools/bench/heap_soak.py [--store PATH] HOST run [--label TEXT] [--idle-min 10] [--busy-min 10] [--every 60] [--req-every 10] [--out DIR]`

- Phase `idle`: one reading of `GET /api/v1/status?full=1` (open, unsigned) every `--every` seconds
  for `--idle-min` minutes, starting with one at t=0. No other request.
- Phase `busy`: for `--busy-min` minutes, every `--req-every` seconds one round of signed requests
  through `orbsign.request`: `GET /api/v1/apps`, `GET /api/v1/paired`, `GET /api/v1/status?full=1`;
  plus every `--every` seconds a heap reading (as in idle) and one `GET /` page fetch that records
  whether the whole body arrived (bytes received, and for a `Content-Length` reply whether it
  matched; a chunked reply that ends early, a reset or a timeout is `page_ok=0`).
- Every request has a 15 s timeout; a timeout or reset is recorded and the run goes on.
- Output directory (default `./heap-soak-<label>-<YYYYmmdd-HHMMSS>`): `heap.tsv` with a header line
  and one row per reading: `t_s phase uptime_s fw heap_internal heap_internal_largest min_free dma_free
  dma_largest dma_min_free psram_free psram_largest tls_live rst_name req_ok req_fail page_ok page_bytes`
  (`-` for a field the orb does not report, so older firmware still works; `req_ok/req_fail` count
  the signed requests since the previous row); `meta.json` with the label, host, start time, the
  first reading's `fw` and app slugs+versions; `summary.txt` with, per phase, the min / max / last
  of `heap_internal`, `heap_internal_largest`, `min_free`, `dma_min_free`, and the request and page
  success counts, plus one line if `uptime_s` went DOWN between readings (the orb rebooted) or
  `rst_name` changed.
- Progress: one line per reading on stdout (`t=… phase free=… largest=… min=… dma_min=… req=ok/fail`).
- `python3 tools/bench/heap_soak.py compare DIR_A DIR_B` prints the two summaries side by side
  (label, fw, the clock app's version from meta.json, then the per-phase rows), for the v1.8.0 vs
  v1.8.2 clock comparison.
- Exit codes: 0 run finished (whatever the orb did); 2 not paired (`orbsign.NotPaired`: print its
  sentence to stderr, as the other tools do) or the orb unreachable at the first reading; 1 bad
  arguments (argparse's own usage on stderr). Ctrl-C ends the run early with the files written and
  exit 0.
- stdlib only (plus orbsign/the SDK by path). The fractional minutes/seconds flags take floats, so
  the test can run a full idle+busy cycle in seconds.

## Behaviour and edge cases

- The orb answers 401 on a signed route (pairing gone after a factory reset) → that request counts
  as a failure and the row's `req_fail` says so; the run does not stop.
- A JSON body that is not an object, a field that is a string where a number is expected, or a
  number that is huge or negative → that field is `-`, never a crash.
- `--out` that exists and is not empty → refuse with exit 1 (never overwrite a previous run).

## Acceptance criteria

1. `python3 tools/host_heap_soak_test.py` → exit 0. It builds orbfake (SKIP only when there is no
   Go toolchain, the way host_bench_sign_test does), runs it `-paired -autopress` on a free
   127.0.0.1 port, pairs with `apps/sdk/orbsdk.py pair` into a temporary `XDG_CONFIG_HOME`, and runs
   `heap_soak.py run --idle-min 0.05 --busy-min 0.05 --every 1 --req-every 0.5` against it: exit 0;
   `heap.tsv` has a header and ≥ 4 rows; busy rows have `req_ok` > 0 and `req_fail` 0; `summary.txt`
   names both phases; then `compare` of that directory with itself → exit 0 and both labels shown.
   Also: unpaired store → exit 2 with orbsign's sentence on stderr; `--out` non-empty → exit 1; a
   tiny local HTTP stub whose status body has strings/negatives/huge numbers in heap fields → the
   run finishes and the TSV carries `-` there.
2. `python3 tools/host_bench_sign_test.py` → passes (its static sweep includes the new script).
3. `python3 -m py_compile tools/bench/heap_soak.py tools/host_heap_soak_test.py` → ok.
4. The full gate: `bash docs/specs/i4-gate.sh` → `i4-gate: green`.

## Out of scope

- No serial port, no flashing, no device: the tool speaks HTTP only.
- Do not modify `tools/bench/orbsign.py`, `tools/bench/heap_watch.py`, `tools/host_bench_sign_test.py`, the SDK or orbfake.
- The bench procedure document is the lead's, not this step's.
