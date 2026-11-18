#!/bin/sh
# K1 chain: the shared gate every step ends with. make check-sandbox (in its own shell, never
# after sourcing $IDF_PATH/export.sh here: the IDF venv's python has no tzdata), the trusted-key
# list against keys/, then the Go suite.
set -u
cd "$(dirname "$0")/../.." || exit 1
log=/tmp/k1-gate.log
make check-sandbox >"$log" 2>&1
rc=$?
tail -25 "$log"
if [ "$rc" != 0 ] || grep -qE '^FAIL|make: \*\*\*' "$log"; then
  echo "k1-gate: make check-sandbox failed (rc=$rc)"; exit 1
fi
python3 tools/make_trusted_keys.py --check || { echo "k1-gate: main/sign/orb_trusted_keys.c is stale"; exit 1; }
sh docs/specs/s3-gotest.sh || { echo "k1-gate: go suite failed"; exit 1; }
echo "k1-gate: green"
