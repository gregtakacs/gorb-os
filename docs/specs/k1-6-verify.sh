#!/bin/bash
# K1 step 6's verify (the lead's; a worker does not edit it): the hub's version order is the
# orb's — the shared table through Go's Order and through the orb's C driver — then the gate.
set -uo pipefail
cd "$(dirname "$0")/../.." || exit 1
export GOFLAGS=-buildvcs=false PATH=/usr/local/go/bin:$PATH
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
fail() { echo "k1-6-verify: $*"; exit 1; }

test -f tests/fixtures/k1/version-order.json || fail "no tests/fixtures/k1/version-order.json"
(cd tools/orb-manager && go vet ./... && go test -count=1 -run 'Order' ./internal/firmware/) >"$T/g.log" 2>&1 || { tail -30 "$T/g.log"; fail "go Order tests"; }
python3 tools/host_sig_test.py --cli "$T/sig" --keys-dir tests/fixtures/keys/trusted >/dev/null || fail "build the C driver"
python3 - "$T/sig" <<'PY' || exit 1
import json, subprocess, sys
cases = json.load(open("tests/fixtures/k1/version-order.json"))["cases"]
assert len(cases) >= 15, len(cases)
bad = 0
for c in cases:
    out = subprocess.run([sys.argv[1], "ver", c["installed"], c["incoming"]], capture_output=True, text=True).stdout.split()
    got = out[0] if out else "?"
    if got != c["want"]:
        bad += 1
        print("C driver disagrees:", c, "->", got)
print(f"version-order: {len(cases)} cases through the C driver, {bad} disagree")
sys.exit(1 if bad else 0)
PY
bash docs/specs/k1-gate.sh || fail "gate"
echo "k1-6-verify: ok"
