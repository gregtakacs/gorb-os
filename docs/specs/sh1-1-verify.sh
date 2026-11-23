#!/bin/bash
# SH1 step 1's verify (the lead's; a worker does not edit it).
set -uo pipefail
cd "$(dirname "$0")/../.." || exit 1
export GOFLAGS=-buildvcs=false PATH=/usr/local/go/bin:$PATH
P=tools/orb-manager/packaging/orb-runtimes.py
Z=tools/orb-manager/bin/runtimes/orb-runtimes-v9.9.9.zip

python3 tools/host_runtimes_zip_test.py >/tmp/sh1-1-host.log 2>&1; r=$?
tail -15 /tmp/sh1-1-host.log
[ "$r" = 0 ] && ! grep -q '^FAIL' /tmp/sh1-1-host.log || { echo "verify: host suite failed"; exit 1; }

last=$(python3 "$P" --self-test 2>&1 | tail -1)
echo "$last"
echo "$last" | grep -qE '^self-test: 1 accepted, (2[5-9]|[3-9][0-9]|[1-9][0-9]{2,}) refused as built$' \
  || { echo "verify: self-test line wrong"; exit 1; }

make -C tools/orb-manager runtimes VERSION=v9.9.9 >/tmp/sh1-1-a.log 2>&1 || { tail -20 /tmp/sh1-1-a.log; exit 1; }
cp "$Z" /tmp/sh1-1-a.zip
make -C tools/orb-manager runtimes VERSION=v9.9.9 >/tmp/sh1-1-b.log 2>&1 || { tail -20 /tmp/sh1-1-b.log; exit 1; }
cmp /tmp/sh1-1-a.zip "$Z" || { echo "verify: two builds differ"; exit 1; }
sha256sum /tmp/sh1-1-a.zip "$Z"
python3 "$P" --check "$Z" || exit 1
python3 - "$Z" <<'PY' || exit 1
import json, sys, zipfile
z = zipfile.ZipFile(sys.argv[1])
d = json.loads(z.read("orb-runtimes.json"))
ids = [r["id"] for r in d["runtimes"]]
print(d["version"], d["hub"], ids)
assert d["format"] == 1 and d["version"] == "v9.9.9" and d["hub"] == "v9.9.9"
assert {"theme@1", "studio@1", "baker@1"} <= set(ids)
n = z.namelist()
assert n[0] == "orb-runtimes.json" and n[-1] == "contract/editor-api.json", n[:2]
assert "runner/migrate.js" in n and "runtime/runtime.json" not in n
assert not any(x.endswith("/") for x in n)
assert all(i.date_time == (1980, 1, 1, 0, 0, 0) for i in z.infolist())
listed = {"orb-runtimes.json", "contract/editor-api.json"}
listed |= {"runtime/%s/%s" % (r["id"], f["name"]) for r in d["runtimes"] for f in r["files"]}
listed |= {"runner/" + f["name"] for f in d["runner"]}
assert listed == set(n), sorted(set(n) ^ listed)[:5]
print("layout ok:", len(n), "members")
PY
# a bad tag writes nothing
rm -rf /tmp/sh1-1-bad
out=$(python3 "$P" ../x /tmp/sh1-1-bad tools/orb-manager/bin/orb-manager 2>&1); r=$?
[ "$r" = 1 ] && case $out in *'not a release tag'*) true;; *) false;; esac || { echo "verify: bad tag not refused ($r: $out)"; exit 1; }
[ ! -e /tmp/sh1-1-bad ] || { echo "verify: bad tag created the out dir"; exit 1; }

sh docs/specs/sh1-gate.sh
