#!/bin/bash
# K1 step 5's verify (the lead's; a worker does not edit it). The real firmware build, packed
# by orb-firmware.sh, signed with a TEST key, then checked by the firmware's own C checker
# compiled for the host; the built-in bundle signed and the hub's bundle tests run against it;
# the workflow wiring; the assets check's .sig rule; then the K1 gate.
set -uo pipefail
cd "$(dirname "$0")/../.." || exit 1
ROOT=$PWD
export GOFLAGS=-buildvcs=false PATH=/usr/local/go/bin:$PATH
VPY=/opt/esp/tools/python_env/idf5.4_py3.13_env/bin/python3
[ -x "$VPY" ] || VPY=$(ls /opt/esp/tools/python_env/*/bin/python3 2>/dev/null | head -1)
K=tests/fixtures/keys
T=$(mktemp -d)
BUNDLE=tools/orb-manager/internal/firmware/bundle/orb-firmware.zip
trap 'git checkout -q -- "$BUNDLE" 2>/dev/null; rm -rf "$T"' EXIT
fail() { echo "k1-5-verify: $*"; exit 1; }
v() { "$@" 2>&1 || true; }   # a checker's verdict line, whatever its exit status

python3 tools/host_orbsign_bundle_test.py >"$T/b.log" 2>&1 || { tail -30 "$T/b.log"; fail "host_orbsign_bundle_test"; }
tail -2 "$T/b.log"
python3 tools/host_release_assets_test.py >"$T/a.log" 2>&1 || { tail -30 "$T/a.log"; fail "host_release_assets_test"; }
tail -2 "$T/a.log"

"$VPY" docs/specs/k1-5-workflow-check.py || fail "workflow check"
for f in release.yml release-check.yml notarize.yml; do
  "$VPY" -c "import yaml,sys;yaml.safe_load(open(sys.argv[1]))" ".github/workflows/$f" || fail "$f is not YAML"
done

# The real build, packed as the release packs it.
bash docs/specs/k1-idf-build.sh || fail "idf build"
os=$(sed 's/-[0-9]*$//' version.txt)
(cd tools/orb-manager && packaging/orb-firmware.sh "$os" "$T/unsigned" >/dev/null) || fail "orb-firmware.sh pack"
zip_u=$(ls "$T"/unsigned/orb-firmware-*.zip) || fail "no packed zip"
python3 tools/orbsign.py sign-bundle --key $K/private/TEST-ONLY-release-a.pem "$zip_u" "$T/signed.zip" || fail "sign-bundle"
python3 tools/orbsign.py sign-bundle --key $K/private/TEST-ONLY-release-a.pem "$T/signed.zip" "$T/twice.zip" 2>/dev/null && fail "a signed bundle was signed again"
python3 tools/orbsign.py sign-bundle --key $K/private/TEST-ONLY-untrusted-release.pem "$zip_u" "$T/untrusted.zip" || fail "sign-bundle (untrusted)"
python3 tools/orbsign.py sign-bundle --key $K/private/TEST-ONLY-release-b.pem "$zip_u" "$T/next.zip" || fail "sign-bundle (next)"
(cd tools/orb-manager && packaging/orb-firmware.sh --check "$T/signed.zip") || fail "orb-firmware.sh --check refused the signed file"
python3 tools/orbsign.py verify-bundle --keys-dir $K/trusted "$T/signed.zip" | grep -q '^ok release ' || fail "verify-bundle (python) refused the signed file"

app() { python3 - "$1" "$2" <<'PY'
import json, sys, zipfile
z = zipfile.ZipFile(sys.argv[1])
plan = json.loads(z.read("flash.json"))["plans"]["full"]["images"]
app = [i for i in plan if int(i["offset"], 16) == 0x20000]
assert len(app) == 1, app
open(sys.argv[2], "wb").write(z.read(app[0]["file"]))
PY
}
app "$T/signed.zip" "$T/signed.bin" || fail "extract signed app"
app "$zip_u" "$T/unsigned.bin" || fail "extract unsigned app"
app "$T/untrusted.zip" "$T/untrusted.bin" || fail "extract untrusted app"
app "$T/next.zip" "$T/next.bin" || fail "extract next app"
python3 tools/host_sig_test.py --cli "$T/sig-ab" --keys-dir $K/trusted >/dev/null || fail "build the C checker (a+b)"
python3 tools/host_sig_test.py --cli "$T/sig-a" --keys-dir $K/a-only >/dev/null || fail "build the C checker (a only)"
v "$T/sig-ab" fw "$T/signed.bin" | tee "$T/v1" | grep -q '^ok release ' || { cat "$T/v1"; fail "the C checker refused the signed release image"; }
v "$T/sig-ab" fw "$T/unsigned.bin" | grep -q '^ok' && fail "the C checker accepted an unsigned image"
v "$T/sig-ab" fw "$T/untrusted.bin" | grep -q '^untrusted' || fail "an untrusted key was not refused as untrusted"
v "$T/sig-ab" fw "$T/next.bin" | grep -q '^ok release ' || fail "the next key (trusted) was refused"
v "$T/sig-a" fw "$T/next.bin" | grep -q '^untrusted' || fail "the next key was accepted before it was trusted"
cp "$T/signed.bin" "$T/flip.bin"; python3 - "$T/flip.bin" <<'PY'
import sys; p=sys.argv[1]; b=bytearray(open(p,'rb').read()); b[4096]^=1; open(p,'wb').write(bytes(b))
PY
v "$T/sig-ab" fw "$T/flip.bin" | grep -q '^tampered' || fail "a flipped image byte was not tampered"
"$T/sig-ab" fwver "$T/signed.bin" | grep -qF "$(sed "s/-[0-9]*$//" version.txt)" || fail "fwver does not read the build's version"
# espsecure agrees (IDF's own verifier)
"$VPY" -m espsecure --help >/dev/null 2>&1 && {
  openssl pkey -in $K/private/TEST-ONLY-release-a.pem -pubout -out "$T/pub.pem" 2>/dev/null ||
    "$VPY" -c "import sys;from cryptography.hazmat.primitives import serialization as s;k=s.load_pem_private_key(open(sys.argv[1],'rb').read(),None);open(sys.argv[2],'wb').write(k.public_key().public_bytes(s.Encoding.PEM,s.PublicFormat.SubjectPublicKeyInfo))" $K/private/TEST-ONLY-release-a.pem "$T/pub.pem"
  "$VPY" -m espsecure verify_signature --version 2 --keyfile "$T/pub.pem" "$T/signed.bin" >"$T/esp.log" 2>&1 || { tail -5 "$T/esp.log"; fail "espsecure refused orbsign's signature"; }
  echo "espsecure: agrees"
}

# The built-in bundle through the hub's own tests. A release tree (v1.9.0 on) commits the bundle
# already signed with the pinned release key, and the hub's tests require exactly that
# (TestShippedBundleIsSignedWithTheReleaseKey): verify it against the real keys/ and test it as
# committed. A tree whose bundle is not yet release-signed is signed here with the test key, as
# before, so the signing path itself is still exercised.
if python3 tools/orbsign.py verify-bundle "$BUNDLE" --keys-dir keys >"$T/release-verify.log" 2>&1; then
  echo "built-in bundle: release-signed ($(cat "$T/release-verify.log")), tested as committed"
  (cd tools/orb-manager && packaging/orb-firmware.sh --check "$ROOT/$BUNDLE" >"$T/signed-check.log" 2>&1) || true
  (cd tools/orb-manager && go test -count=1 ./internal/firmware/ >"$T/go.log" 2>&1) || { tail -30 "$T/go.log"; fail "internal/firmware tests on the release-signed built-in bundle"; }
else
  python3 tools/orbsign.py sign-bundle --key $K/private/TEST-ONLY-release-a.pem "$BUNDLE" "$T/builtin.zip" || fail "sign the built-in bundle"
  cp "$T/builtin.zip" "$BUNDLE"
  (cd tools/orb-manager && packaging/orb-firmware.sh --check "$ROOT/$BUNDLE" >"$T/signed-check.log" 2>&1) || true
  (cd tools/orb-manager && go test -count=1 ./internal/firmware/ >"$T/go.log" 2>&1) || { tail -30 "$T/go.log"; fail "internal/firmware tests on the signed built-in bundle"; }
  git checkout -q -- "$BUNDLE"
fi
(cd tools/orb-manager && packaging/orb-firmware.sh --check "$ROOT/$BUNDLE" >"$T/plain-check.log" 2>&1) || true
# The built-in bundle carries no flash.json (TestReleasePlanBuiltInBundleHasNoFile below
# keeps it that way), so the checker refuses it and must keep refusing it for exactly that
# reason: signing replaces the app image's bytes and never adds the member the checker wants.
cmp -s "$T/plain-check.log" "$T/signed-check.log" ||
  fail "signing the built-in bundle changed orb-firmware.sh --check's answer: $(cat "$T/signed-check.log")"
grep -q 'holds no flash.json' "$T/plain-check.log" ||
  fail "the committed built-in bundle is no longer the planless file this line is written for: $(cat "$T/plain-check.log")"

# The .sig rule in the assets check.
d="$T/dist"; mkdir "$d"; printf 'x\n' >"$d/orb-sdk-v9.9.9.tar.gz"
(cd "$d" && sha256sum -- * >sha256sums.txt)
python3 tools/orbsign.py sign-sums --key $K/private/TEST-ONLY-release-a.pem --tag v9.9.9 "$d/sha256sums.txt" "$d/sha256sums.txt.sig" || fail "sign-sums"
python3 tools/orbsign.py verify-sums --keys-dir $K/trusted --tag v9.9.9 "$d/sha256sums.txt" "$d/sha256sums.txt.sig" | grep -q '^ok release ' || fail "verify-sums"
v python3 tools/orbsign.py verify-sums --keys-dir $K/trusted --tag v9.9.8 "$d/sha256sums.txt" "$d/sha256sums.txt.sig" | grep -q '^ok' && fail "a sums signature moved to another tag"
python3 tools/release_assets_check.py --dist "$d" --require-sig >/dev/null || fail "a dist with its .sig refused"
mv "$d/sha256sums.txt.sig" "$T/"
python3 tools/release_assets_check.py --dist "$d" --require-sig >/dev/null 2>&1 && fail "a dist without its .sig passed --require-sig"
python3 tools/release_assets_check.py --dist "$d" >/dev/null || fail "a dist without .sig refused without --require-sig"
printf 'y\n' >"$d/stray.txt"
python3 tools/release_assets_check.py --dist "$d" >/dev/null 2>&1 && fail "a stray unlisted file passed"

bash docs/specs/k1-gate.sh || fail "gate"
test -z "$(git status --porcelain -- "$BUNDLE")" || fail "the committed built-in bundle changed"
echo "k1-5-verify: ok"
