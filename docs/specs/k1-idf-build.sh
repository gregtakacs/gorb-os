#!/bin/bash
# K1 chain: a clean-config IDF build in its own subshell (never in the shell that runs
# make check-sandbox). sdkconfig is regenerated from sdkconfig.defaults every time, so a retry
# never builds against a stale config. Prints the tail of the log on failure.
set -u
cd "$(dirname "$0")/../.." || exit 1
rm -f sdkconfig
log=/tmp/k1-idf.log
if ! ( . "$IDF_PATH/export.sh" >/dev/null 2>&1 && idf.py build ) >"$log" 2>&1; then
  grep -nE 'error|Error|FAILED' "$log" | head -30; tail -30 "$log"
  echo "k1-idf-build: idf.py build failed"; exit 1
fi
grep -E 'warning:' "$log" | grep -E 'main/sign/|main/net/orb_net.c|main/app/orb_app_install.c|main/app/orb_confirm|main/app/orb_dev' && {
  echo "k1-idf-build: new warnings in K1 sources"; exit 1; }
ls -l build/gorb-os.bin
echo "k1-idf-build: ok"
