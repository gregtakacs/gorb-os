#!/bin/sh
# SH1 chain: the shared gate every step ends with. make check-sandbox (in its own shell, never
# after sourcing $IDF_PATH/export.sh here: the IDF venv's python has no tzdata), then the Go suite.
set -u
cd "$(dirname "$0")/../.." || exit 1
log=/tmp/sh1-gate.log
make check-sandbox >"$log" 2>&1
rc=$?
tail -25 "$log"
if [ "$rc" != 0 ] || grep -qE '^FAIL|make: \*\*\*' "$log"; then
  echo "sh1-gate: make check-sandbox failed (rc=$rc)"; exit 1
fi
sh docs/specs/s3-gotest.sh || { echo "sh1-gate: go suite failed"; exit 1; }
echo "sh1-gate: green"
