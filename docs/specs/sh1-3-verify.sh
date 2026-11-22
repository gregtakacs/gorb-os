#!/bin/bash
# SH1 step 3's verify (the lead's; a worker does not edit it).
set -uo pipefail
cd "$(dirname "$0")/../.." || exit 1
export GOFLAGS=-buildvcs=false PATH=/usr/local/go/bin:$PATH
VPY=/opt/esp/tools/python_env/idf5.4_py3.13_env/bin/python3

python3 tools/host_publish_shelf_test.py >/tmp/sh1-3-host.log 2>&1; r=$?
tail -20 /tmp/sh1-3-host.log
[ "$r" = 0 ] && ! grep -q '^FAIL' /tmp/sh1-3-host.log || { echo "verify: host suite failed"; exit 1; }

"$VPY" docs/specs/sh1-3-workflow-check.py || exit 1
"$VPY" docs/specs/sh1-2-workflow-check.py || exit 1

out=$(env -u ORB_SITE_TOKEN python3 tools/publish_shelf.py --site orb.takacsfamily.com --tag v1.8.3-2 --dry-run 2>&1); r=$?
echo "$out"
[ "$r" = 0 ] || { echo "verify: dry run exit $r"; exit 1; }
echo "$out" | head -1 | grep -q 'against v1.8.3$' || { echo "verify: reference is not v1.8.3"; exit 1; }
for a in 'clock v1.8.2' 'flights v1.8.2' 'pomodoro v1.8.3' 'weather v1.8.2'; do
  echo "$out" | grep -q "^$a: would publish to orb.takacsfamily.com$" || { echo "verify: $a not would-publish"; exit 1; }
done
for a in 'color_picker v1.8.0' 'radar v1.8.2'; do
  echo "$out" | grep -q "^$a: not published: .*unchanged since v1.8.3" || { echo "verify: $a not unchanged"; exit 1; }
done
grep -q 'ORB_SITE_TOKEN' RELEASING.md && grep -q 'orb.takacsfamily.com' RELEASING.md && grep -q '/dev' apps/README.md \
  || { echo "verify: docs not updated"; exit 1; }

sh docs/specs/sh1-gate.sh
