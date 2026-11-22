#!/bin/bash
# SH1 step 2's verify (the lead's; a worker does not edit it).
set -uo pipefail
cd "$(dirname "$0")/../.." || exit 1
export GOFLAGS=-buildvcs=false PATH=/usr/local/go/bin:$PATH
VPY=/opt/esp/tools/python_env/idf5.4_py3.13_env/bin/python3
C=tools/release_assets_check.py

python3 tools/host_release_assets_test.py >/tmp/sh1-2-host.log 2>&1; r=$?
tail -15 /tmp/sh1-2-host.log
[ "$r" = 0 ] && ! grep -q '^FAIL' /tmp/sh1-2-host.log || { echo "verify: host suite failed"; exit 1; }

"$VPY" docs/specs/sh1-2-workflow-check.py || exit 1
for f in release.yml release-check.yml notarize.yml; do
  "$VPY" -c "import yaml,sys;yaml.safe_load(open(sys.argv[1]))" ".github/workflows/$f" || { echo "verify: $f is not YAML"; exit 1; }
done

# a local rehearsal of the publish job's two halves of the --dist check
make -C tools/orb-manager runtimes VERSION=v9.9.9 >/tmp/sh1-2-rt.log 2>&1 || { tail -20 /tmp/sh1-2-rt.log; exit 1; }
d=$(mktemp -d); trap 'rm -rf "$d"' EXIT
cp tools/orb-manager/bin/runtimes/orb-runtimes-v9.9.9.zip "$d/"
printf 'linux\n' >"$d/orb-manager-v9.9.9-linux-amd64.tar.gz"
printf 'sdk\n' >"$d/orb-sdk-v9.9.9.tar.gz"
(cd "$d" && sha256sum -- * >sha256sums.txt)
python3 "$C" --dist "$d" --require orb-runtimes-v9.9.9.zip || { echo "verify: a good dist refused"; exit 1; }
rm "$d/orb-sdk-v9.9.9.tar.gz"
out=$(python3 "$C" --dist "$d" 2>&1); r=$?
echo "$out"
[ "$r" = 1 ] && case $out in *'::error::'*orb-sdk-v9.9.9.tar.gz*) true;; *) false;; esac || { echo "verify: a missing file was not named"; exit 1; }

notes=$(bash tools/release_notes.sh "$(cat version.txt)" 2>/dev/null)
case $notes in *orb-runtimes-*) ;; *) echo "verify: release notes lack orb-runtimes"; exit 1;; esac
case $notes in *orb-web-*) echo "verify: release notes still name orb-web"; exit 1;; esac
case $notes in *"orb-firmware-$(cat version.txt).zip"*) ;; *) echo "verify: notes do not name the firmware by OS version"; exit 1;; esac
grep -q 'orb-runtimes-' RELEASING.md && grep -q 'release-check' RELEASING.md && grep -q 'make runtimes' BUILDING.md \
  || { echo "verify: RELEASING.md / BUILDING.md not updated"; exit 1; }

# step 1 still holds
bash docs/specs/sh1-1-verify.sh >/tmp/sh1-2-step1.log 2>&1 || { tail -30 /tmp/sh1-2-step1.log; echo "verify: step 1's verify broke"; exit 1; }
echo "step 1 verify: still green"
