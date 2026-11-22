#!/bin/bash
# The integration-6 bench-fix slice (F7, F8)'s full gate (the lead's; a worker does not edit it), in the
# order the slice brief fixes: make check-sandbox rewrites the tracked dependencies.lock
# (pre-existing), so it is restored between the steps that run it and on exit; export.sh is
# sourced only in the IDF subshell. HOME must be writable (Chromium's crashpad writes there).
set -uo pipefail
cd "$(dirname "$0")/../.." || exit 1
export GOFLAGS=-buildvcs=false PATH=/usr/local/go/bin:$PATH
if [ -z "${HOME:-}" ] || ! [ -w "$HOME" ]; then HOME=$(mktemp -d); export HOME; fi
trap 'git checkout -q -- dependencies.lock 2>/dev/null' EXIT
L=$(mktemp -d)
fail() { echo "i6-gate: $*"; exit 1; }
run() { # name, command...: the command's tail on failure, its last line on success
  local n=$1; shift
  if "$@" >"$L/$n.log" 2>&1; then echo "ok   $n: $(tail -1 "$L/$n.log")"
  else tail -40 "$L/$n.log"; fail "$n"; fi
}
# The two steps that run the hub's Go suite without s3-gotest's retry (k1-6-verify through
# k1-gate.sh, and check-sandbox) are re-run ONCE when red: docs/bugs.md B3 says that suite fails
# at random under load and is re-run before it is believed. A second red is a real failure.
run2() {
  local n=$1; shift
  if "$@" >"$L/$n.log" 2>&1 && ! grep -qE '^FAIL|make: \*\*\*' "$L/$n.log"; then echo "ok   $n: $(tail -1 "$L/$n.log")"; return; fi
  echo "note $n: red once ($(grep -E -- '--- FAIL|^FAIL' "$L/$n.log" | head -3 | tr '\n' ' ')); re-running once (B3)"
  git checkout -q -- dependencies.lock
  run "$n" "$@"
}
run k1-5-verify bash docs/specs/k1-5-verify.sh
git checkout -q -- dependencies.lock
run2 k1-6-verify bash docs/specs/k1-6-verify.sh
git checkout -q -- dependencies.lock
run2 check-sandbox make check-sandbox
grep -qE '^FAIL|make: \*\*\*' "$L/check-sandbox.log" && { tail -25 "$L/check-sandbox.log"; fail "check-sandbox reported a failure"; }
git checkout -q -- dependencies.lock
run s3-gotest sh docs/specs/s3-gotest.sh
run host_sig_test python3 tools/host_sig_test.py
run idf-build bash -c '. "$IDF_PATH/export.sh" >/dev/null && idf.py build'
git checkout -q -- dependencies.lock
run check_app_versions python3 tools/check_app_versions.py
run dram-check bash docs/specs/i4-dram-check.sh
git checkout -q -- dependencies.lock
echo "i6-gate: green"
