#!/usr/bin/env bash
# make_kit.sh -- build the bench kit described in docs/specs/kit-layout.md.
#
#   bash tools/bench/make_kit.sh <out_dir>
#
# One reproducible command, run from the repo root with ESP-IDF v5.5.6 on PATH
# (source /opt/esp/esp-idf/export.sh first, or the script sources it when
# IDF_PATH is set). It builds every artifact the kit table lists into a FRESH
# <out_dir> (which must not exist yet) from a throwaway clone of HEAD -- your
# checkout is never modified, and the signed test keys in keys/ are never
# copied or regenerated anywhere.
#
# What happens, in order:
#   1. Refuse up front if the pinned IDF (dependencies.lock) is not what is
#      installed, or if keys/ would be disturbed.
#   2. Clone this checkout's HEAD into a throwaway dir under $TMPDIR.
#   3. Inside the clone, rebuild the GORB_OTA_APP firmware once per pass
#      (v1.8.4/v1.8.5/v1.8.6 with the trusted a+b key table; v1.8.4 with the
#      a-only table), packing each build with
#      tools/orb-manager/packaging/orb-firmware.sh.
#   4. Put the v1.8.6 build through the three bad paths: a release-b signature,
#      a signature from a key no orb trusts, and the pack as packed, before
#      sign-bundle ever ran.
#   5. Sign the release zips with tools/orbsign.py sign-bundle using the TEST
#      private keys, and extract the app member as the .bin beside it.
#   6. Re-version and pack the clock demo app (SDK apps/ SDK v1.2.1) with
#      apps/sdk/orbsdk.py, sign the release-a copies with orbsign.py sign-app;
#      ship the prebuilt tools/orb-manager/apps/clock.orbapp verbatim as the
#      unsigned one.
#   7. Build the Orb Manager release with its own `make release` (VERSION
#      bench-<short-sha>) after embedding the signed v1.8.5 release-a bundle.
#   8. Assemble <out_dir> exactly as docs/specs/kit-layout.md lays it out,
#      write sha256sums.txt and BUILD.txt, and run the kit's in-script checks.
#      elf/ keeps every firmware pass's ELF (and the cable images' maps), so a
#      bench backtrace decodes against the exact image it came from (F26: the
#      9b kit had none, and a local rebuild decoded to an impossible chain).
#
# The in-script checks are part of the build: the command fails if a kit
# artifact is not what the table says it is (verify-image/bundle/app verdicts,
# the X-Orb-Sig header rename, version stamps vs filenames, and that your
# checkout -- including keys/ -- is untouched afterwards).

set -euo pipefail

die() { echo "$*" >&2; exit 1; }

usage() {
  echo "usage: bash tools/bench/make_kit.sh <out_dir>  (fresh dir, must not exist)" >&2
  exit 1
}

[ "$#" -eq 1 ] || usage
OUT_DIR=$(realpath -m -- "$1")
case "$OUT_DIR" in
  "$PWD"|"$PWD"/*) die "refusing to build the kit inside the checkout: $OUT_DIR" ;;
esac
[ ! -e "$OUT_DIR" ] || die "refusing: $OUT_DIR already exists (the kit must be built fresh)"

command -v git >/dev/null || die "git is required"
command -v go >/dev/null || die "go is required"
command -v python3 >/dev/null || die "python3 is required"

REPO=$(git rev-parse --show-toplevel 2>/dev/null) || die "run from inside the repo"
cd "$REPO"
git rev-parse --verify HEAD >/dev/null
COMMIT=$(git rev-parse HEAD)

# The tracked contents of your checkout must be committed: the kit documents
# the exact commit it was built from, and a throwaway clone of HEAD is taken
# (untracked files are not cloned and never enter the kit).
[ -z "$(git status --porcelain --untracked-files=no)" ] || die "tracked files are modified - commit first, the kit builds from HEAD"
STATUS_BEFORE=$(git status --porcelain)

# --- pinned toolchain -------------------------------------------------------
# The kit pins ESP-IDF from dependencies.lock. A mismatch is refused with ONE
# clear line instead of building a kit from a firmware we cannot certify.
PINNED_IDF=$(awk '
  /^  idf:/ {f=1; next}
  f && /^    version:/ {v=$2; gsub(sprintf("%c",39),"",v); print v; exit}
  f && /^  [^ ]/ {exit}
' dependencies.lock)
[ -n "$PINNED_IDF" ] || die "could not read the idf version pin from dependencies.lock"

if ! command -v idf.py >/dev/null 2>&1 && [ -n "${IDF_PATH:-}" ] && [ -f "$IDF_PATH/export.sh" ]; then
  # shellcheck disable=SC1091
  . "$IDF_PATH/export.sh" >/dev/null
fi
command -v idf.py >/dev/null || die "idf.py not on PATH - source the ESP-IDF export script first (e.g. . /opt/esp/esp-idf/export.sh)"

HAVE_IDF=$(idf.py --version 2>/dev/null | tail -n1 | awk '{print $NF}')
case "$HAVE_IDF" in
  v"$PINNED_IDF"*) : ;;
  *) echo "make_kit.sh: need ESP-IDF v$PINNED_IDF (pinned in dependencies.lock), found '$HAVE_IDF' - source the pinned toolchain, e.g: . \${IDF_PATH:-/opt/esp/esp-idf}/export.sh" >&2; exit 1 ;;
esac

# --- keys -------------------------------------------------------------------
# Trusted-key sources for the firmware passes are regenerated ONLY into
# throwaway dirs under $TMPDIR; the repo's keys/ and main/sign/orb_trusted_keys.c
# are never written. Key digests are snapshotted and re-checked at the end.
KEYS_DIGEST_BEFORE=$(find keys -type f -print0 | sort -z | xargs -0 sha256sum | sha256sum | cut -d' ' -f1)

WORK=$(mktemp -d "${TMPDIR:-/tmp}/make-kit.XXXXXX") || die "could not create a scratch dir"
trap 'rm -rf "$WORK"' EXIT
CLONE="$WORK/clone"
SHELF="$WORK/shelf"          # packed/published artifacts, staged here first
mkdir -p "$CLONE" "$SHELF"

echo "==> cloning HEAD ${COMMIT:0:12} into $CLONE"
git clone --quiet --no-hardlinks --no-checkout "$REPO" "$CLONE"
git -C "$CLONE" checkout --quiet --detach "$COMMIT"
if [ -n "$(git -C "$REPO" status --porcelain --ignored=matching)" ]; then
  echo "note: your ignored build state was not cloned; the kit builds from tracked HEAD only"
fi

SHORT_SHA=$(git -C "$CLONE" rev-parse --short=7 HEAD)
# The kit's Orb Manager VERSION is a bench build of this exact commit.
OM_VERSION="bench-$SHORT_SHA"

# --- helpers ----------------------------------------------------------------
# pass <dir> <version> <keyset> : regenerate trusted keys (in dir), stamp
# version.txt, commit inside the clone so orbpack's anti-dirty guard passes,
# then idf.py build. $SHELF/passes/<dir> keeps each build for the cable dir.
pass() {
  local dir=$1 version=$2 keyset=$3
  echo "==> firmware pass $dir: $version ($keyset keys)"
  python3 tools/make_trusted_keys.py --keys-dir "tests/fixtures/keys/$keyset" \
    --out "$CLONE/main/sign/orb_trusted_keys.c" >/dev/null
  echo "$version" > "$CLONE/version.txt"
  git -C "$CLONE" add -A
  GIT_AUTHOR_NAME=make-kit GIT_AUTHOR_EMAIL=make-kit@localhost \
  GIT_COMMITTER_NAME=make-kit GIT_COMMITTER_EMAIL=make-kit@localhost \
    git -C "$CLONE" commit -q -m "kit pass $dir: $version ($keyset)"
  ( cd "$CLONE" && idf.py reconfigure && idf.py build ) > "$WORK/build-$dir.log" 2>&1 \
    || { echo "build failed, tail of $WORK/build-$dir.log:" >&2; tail -30 "$WORK/build-$dir.log" >&2; exit 1; }
  mkdir -p "$SHELF/passes/$dir"
  cp -a "$CLONE/build" "$SHELF/passes/$dir/build"
}

# pack <pass-dir> <zip-name> : pack that pass's build into a release zip.
pack() {
  local dir=$1 name=$2
  mkdir -p "$SHELF/zips/$dir"
  bash "$CLONE/tools/orb-manager/packaging/orb-firmware.sh" \
    "$name" "$SHELF/zips/$dir" "$SHELF/passes/$dir/build" >/dev/null
  mv "$SHELF/zips/$dir/orb-firmware-$name.zip" "$SHELF/zips/$dir/$name.zip"
}

# sign_bundle <priv-pem-name> <in> <out> / sign_app: release/app-sign with a
# TEST private key from tests/fixtures/keys/private/ (never keys/).
sign_bundle() {
  python3 tools/orbsign.py sign-bundle --key "tests/fixtures/keys/private/$1" "$2" "$3" >/dev/null
}
sign_app() {
  python3 tools/orbsign.py sign-app --key "tests/fixtures/keys/private/$1" "$2" "$3" >/dev/null
}

# appbin <zip> : print the app partition member (the 0x20000 image) named by
# the pack's own flash.json -- the .bin beside a .zip IS that member, so a
# signature over the zip covers the flashed image byte for byte.
appbin() {
  python3 - "$1" <<'PY'
import json, sys, zipfile
with zipfile.ZipFile(sys.argv[1]) as zf:
    plan = json.loads(zf.read("flash.json"))
    img = [i for i in plan["plans"]["full"]["images"] if int(i["offset"], 16) == 0x20000]
    if len(img) != 1:
        sys.exit("no single 0x20000 image in flash.json")
    sys.stdout.buffer.write(zf.read(img[0]["file"]))
PY
}

# clock <version> <src-clock-dir> <out-dir> <name> : re-version a clock source
# tree, pack it with the repo's apps/sdk, and put it in the shelf under
# <name>. The source version.txt is not touched.
clock() {
  local version=$1 src=$2 out=$3 name=$4
  local tmp=$WORK/clock-$name
  mkdir -p "$tmp"
  cp -a "$src/." "$tmp/"
  echo "$version" > "$tmp/version.txt"
  python3 "$CLONE/apps/sdk/orbsdk.py" pack "$tmp" -o "$out" >/dev/null
  local packed
  packed=$(ls -t "$out"/*.orbapp | head -1)
  mv "$packed" "$out/$name.orbapp"
}

# --- firmware passes --------------------------------------------------------
# The versions are the table's (v-prefixed, orb_version.sh composes the full
# vX.Y.Z+<sha> stamp at configure); the signing role of each wifi row is
# decided by the key, not by the version.
pass p184a v1.8.4 trusted
pass p185a v1.8.5 trusted
pass p186a v1.8.6 trusted
pass p184b v1.8.4 a-only

pack p184a v1.8.4
pack p185a v1.8.5
pack p186a v1.8.6

# The known-unsigned zip is what the packer leaves before orbsign ever runs:
# orb-firmware.sh packs, sign-bundle signs. Shipping the packed v1.8.6 zip
# unchanged is exactly what a never-signed release asset looks like.
echo "==> staging the known-unsigned v1.8.6 zip"
cp "$SHELF/zips/p186a/v1.8.6.zip" "$SHELF/unsigned.zip"

# --- signed release zips, staged in the shelf -------------------------------
# Three trusted verdicts (release-a, release-a, release-b) and one key no orb
# trusts, all over the v1.8.6 trusted-key build.
sign_bundle TEST-ONLY-release-a.pem          "$SHELF/zips/p184a/v1.8.4.zip" "$SHELF/wifi-older-v1.8.4-release-a.zip"
sign_bundle TEST-ONLY-release-a.pem          "$SHELF/zips/p185a/v1.8.5.zip" "$SHELF/wifi-v1.8.5-release-a.zip"
sign_bundle TEST-ONLY-release-b.pem          "$SHELF/zips/p186a/v1.8.6.zip" "$SHELF/wifi-v1.8.6-release-b.zip"
sign_bundle TEST-ONLY-untrusted-release.pem  "$SHELF/zips/p186a/v1.8.6.zip" "$SHELF/wifi-v1.8.6-untrusted-release.zip"

# --- clock demo app (SDK apps/ = SDK v1.2.1) --------------------------------
echo "==> clock apps"
mkdir -p "$SHELF/clocks"
clocksrc=$WORK/clocksrc
mkdir -p "$clocksrc"
git -C "$CLONE" archive HEAD apps/clock | tar -x -C "$clocksrc"
clock v1.8.3 "$clocksrc/apps/clock" "$SHELF/clocks" clock-v1.8.3-app-a
clock v1.8.1 "$clocksrc/apps/clock" "$SHELF/clocks" clock-v1.8.1-app-a
# v1.8.0 ships from the tag's own tree, packed with the tag's own SDK; its
# version.txt already says v1.8.0.
tagsrc=$WORK/tagsrc
mkdir -p "$tagsrc"
git -C "$CLONE" archive v1.8.0 apps/clock apps/sdk tools/orbapp.py | tar -x -C "$tagsrc"
python3 "$tagsrc/apps/sdk/orbsdk.py" pack "$tagsrc/apps/clock" -o "$SHELF/clocks" >/dev/null
packed=$(ls -t "$SHELF/clocks"/*.orbapp | head -1)
mv "$packed" "$SHELF/clocks/clock-v1.8.0-app-a.orbapp"
for n in clock-v1.8.3-app-a clock-v1.8.1-app-a clock-v1.8.0-app-a; do
  sign_app TEST-ONLY-app-a.pem "$SHELF/clocks/$n.orbapp" "$SHELF/clocks/$n.orbapp.signed"
  mv "$SHELF/clocks/$n.orbapp.signed" "$SHELF/clocks/$n.orbapp"
done
# The known-unsigned app is the prebuilt app the repo ships today, named for the version it
# really carries (apps/clock/version.txt), so the stamp-vs-filename check holds whatever it is.
SHIPPED_CLOCK=$(tr -d '[:space:]' < "$CLONE/apps/clock/version.txt")
cp "$CLONE/tools/orb-manager/apps/clock.orbapp" "$SHELF/clocks/clock-$SHIPPED_CLOCK-unsigned.orbapp"

# --- kit assembly: firmware + wifi + apps -----------------------------------
echo "==> assembling $OUT_DIR"
# The cable dir is pass 1: v1.8.4 trusting a+b.
mkdir -p "$OUT_DIR/orb-manager"
# put_cable <pass> <kit dir>: the files idf.py flash writes, at the paths flash_args names
# (bootloader/ and partition_table/ subfolders), so `write_flash @flash_args` finds them.
put_cable() {
  local b="$SHELF/passes/$1/build" d="$OUT_DIR/$2"
  mkdir -p "$d/bootloader" "$d/partition_table"
  cp -a "$b/bootloader/bootloader.bin" "$d/bootloader/"
  cp -a "$b/partition_table/partition-table.bin" "$d/partition_table/"
  cp -a "$b/ota_data_initial.bin" "$b/gorb-os.bin" "$b/flash_args" "$b/flasher_args.json" "$d/"
}
put_cable p184a firmware-cable          # pass 1: v1.8.4 trusting a+b
put_cable p184b firmware-cable-a-only   # pass 4: the same v1.8.4 trusting only release-a / app-a

# put_elf <pass> <name> [map]: the pass's ELF (and its linker map) under elf/, named for the
# image it decodes. Pass 1's ELF also decodes wifi/older-v1.8.4-release-a (the same build).
mkdir -p "$OUT_DIR/elf"
put_elf() {
  local b="$SHELF/passes/$1/build"
  cp -a "$b/gorb-os.elf" "$OUT_DIR/elf/$2.elf"
  if [ "${3:-}" = map ]; then cp -a "$b/gorb-os.map" "$OUT_DIR/elf/$2.map"; fi
}
put_elf p184a firmware-cable map
put_elf p184b firmware-cable-a-only map
put_elf p185a v1.8.5     # wifi/v1.8.5-release-a and Orb Manager's embedded bundle
put_elf p186a v1.8.6     # the three v1.8.6 wifi rows

mkdir -p "$OUT_DIR/wifi"
put_wifi() {  # <shelf-zip> <kit basename>
  cp "$1" "$OUT_DIR/wifi/$2.zip"
  appbin "$OUT_DIR/wifi/$2.zip" > "$OUT_DIR/wifi/$2.bin"
}
put_wifi "$SHELF/wifi-older-v1.8.4-release-a.zip"   older-v1.8.4-release-a
put_wifi "$SHELF/wifi-v1.8.5-release-a.zip"         v1.8.5-release-a
put_wifi "$SHELF/wifi-v1.8.6-release-b.zip"         v1.8.6-release-b
put_wifi "$SHELF/wifi-v1.8.6-untrusted-release.zip" v1.8.6-untrusted-release
put_wifi "$SHELF/unsigned.zip"                      v1.8.6-unsigned

mkdir -p "$OUT_DIR/apps"
cp "$SHELF/clocks/"*.orbapp "$OUT_DIR/apps/"

# --- Orb Manager release ------------------------------------------------------
# Embed the signed v1.8.5 release-a bundle, sign the shipped demo apps with the
# TEST app key (never a production key), then build the cross-compiled release
# with the project's own `make release`. This happens inside the throwaway
# clone; the checkout's embedded bundle and apps/ dir are untouched.
echo "==> orb-manager release (version $OM_VERSION)"
cp "$OUT_DIR/wifi/v1.8.5-release-a.zip" \
   "$CLONE/tools/orb-manager/internal/firmware/bundle/orb-firmware.zip"
for app in "$CLONE"/tools/orb-manager/apps/*.orbapp; do
  sign_app TEST-ONLY-app-a.pem "$app" "$app.kit"
  mv "$app.kit" "$app"
done
( cd "$CLONE/tools/orb-manager" \
  && make release "VERSION=$OM_VERSION" "RELEASE_DIR=$OUT_DIR/orb-manager" \
       "LDFLAGS=-s -w -X main.version=$OM_VERSION" >/dev/null )

# --- Orb Manager's library ----------------------------------------------------
# Bench integration-9b F29: the embedded shelf above is TEST-signed, but the bench ran Orb
# Manager with -library on a copy of a checkout's tools/orb-manager/{apps,themes}, which is the
# UNSIGNED shelf, and the hub's own seed never replaces a same-version library copy it did not
# place (seed.go). The Pair seed then sent an unsigned clock to a TEST-key orb with developer
# mode off. The kit now carries the library to point -library at: the same signed apps the
# release embeds, and the shelf's themes. (After `make release`, which empties its own dir.)
echo "==> orb-manager library (TEST app-a signed shelf)"
mkdir -p "$OUT_DIR/orb-manager-library/apps" "$OUT_DIR/orb-manager-library/themes"
cp "$CLONE"/tools/orb-manager/apps/*.orbapp "$OUT_DIR/orb-manager-library/apps/"
cp "$CLONE"/tools/orb-manager/themes/*.orbtheme "$OUT_DIR/orb-manager-library/themes/"

# --- manifests ----------------------------------------------------------------
echo "==> sha256sums.txt"
( cd "$OUT_DIR" && find . -type f ! -name sha256sums.txt ! -name BUILD.txt -print0 \
    | sort -z | xargs -0 sha256sum > sha256sums.txt )

echo "==> BUILD.txt"
{
  echo "orb bench kit"
  echo "built:   $(date -u '+%Y-%m-%dT%H:%M:%SZ')"
  echo "commit:  $COMMIT"
  echo "idf:     $HAVE_IDF"
  echo "om:      orb-manager $OM_VERSION"
  echo ""
  echo "firmware stamps (image-version):"
  for f in "$OUT_DIR"/firmware-cable/gorb-os.bin "$OUT_DIR"/firmware-cable-a-only/gorb-os.bin "$OUT_DIR"/wifi/*.bin; do
    printf '  %-46s %s\n' "$(basename "$f")" \
      "$(python3 tools/orbsign.py image-version "$f")"
  done
  echo ""
  echo "elf (sha256, the 'ELF file SHA256' an orb prints at boot):"
  for f in "$OUT_DIR"/elf/*.elf; do
    printf '  %-46s %s\n' "elf/$(basename "$f")" "$(sha256sum "$f" | cut -c1-64)"
  done
  echo ""
  echo "apps:"
  for f in "$OUT_DIR"/apps/*.orbapp; do
    printf '  %-46s %s\n' "$(basename "$f")" \
      "$(python3 -c 'import sys; sys.path.insert(0, "tools"); import orbapp; print(orbapp.parse_header(open(sys.argv[1], "rb").read())["version"])' "$f")"
  done
} > "$OUT_DIR/BUILD.txt"

# --- in-script checks: the kit is what the table says it is --------------------
echo "==> checking the kit against docs/specs/kit-layout.md"

expect() {  # expect <want-exit> <want-substr> <cmd...>
  local want=$1 sub=$2 out rc=0
  shift 2
  out=$("$@" 2>&1) || rc=$?
  [ "$rc" -eq "$want" ] || { echo "CHECK FAILED (exit $rc, want $want): $*"; echo "$out"; exit 1; }
  case "$out" in *"$sub"*) : ;; *) echo "CHECK FAILED (no '$sub'): $*"; echo "$out"; exit 1 ;; esac
  echo "  ok  ${out%%$'\n'*}"
}
TD=tests/fixtures/keys/trusted
TA=tests/fixtures/keys/a-only
KEY_A=$(python3 tools/orbsign.py key-id "$TD/release/TEST-ONLY-release-a.pem")
KEY_B=$(python3 tools/orbsign.py key-id "$TD/release/TEST-ONLY-release-b.pem")
KEY_APP=$(python3 tools/orbsign.py key-id "$TD/app/TEST-ONLY-app-a.pem")

# The five wifi rows, each checked over .bin and .zip where a bundle exists,
# and the a-only rotation view of the release-b row.
for row in older-v1.8.4-release-a v1.8.5-release-a; do
  expect 0 "ok release $KEY_A" python3 tools/orbsign.py verify-image "$OUT_DIR/wifi/$row.bin" --keys-dir "$TD"
  expect 0 "ok release $KEY_A" python3 tools/orbsign.py verify-bundle "$OUT_DIR/wifi/$row.zip" --keys-dir "$TD"
done
expect 0 "ok release $KEY_B" python3 tools/orbsign.py verify-image "$OUT_DIR/wifi/v1.8.6-release-b.bin" --keys-dir "$TD"
expect 0 "ok release $KEY_B" python3 tools/orbsign.py verify-bundle "$OUT_DIR/wifi/v1.8.6-release-b.zip" --keys-dir "$TD"
expect 1 "untrusted" python3 tools/orbsign.py verify-image "$OUT_DIR/wifi/v1.8.6-release-b.bin" --keys-dir "$TA"
expect 1 "untrusted" python3 tools/orbsign.py verify-image "$OUT_DIR/wifi/v1.8.6-untrusted-release.bin" --keys-dir "$TD"
expect 1 "untrusted" python3 tools/orbsign.py verify-bundle "$OUT_DIR/wifi/v1.8.6-untrusted-release.zip" --keys-dir "$TD"
expect 3 "unsigned" python3 tools/orbsign.py verify-image "$OUT_DIR/wifi/v1.8.6-unsigned.bin" --keys-dir "$TD"
expect 3 "unsigned" python3 tools/orbsign.py verify-bundle "$OUT_DIR/wifi/v1.8.6-unsigned.zip" --keys-dir "$TD"

for n in clock-v1.8.3-app-a clock-v1.8.1-app-a clock-v1.8.0-app-a; do
  expect 0 "ok app $KEY_APP" python3 tools/orbsign.py verify-app "$OUT_DIR/apps/$n.orbapp" --keys-dir "$TD"
done
expect 3 "unsigned" python3 tools/orbsign.py verify-app \
  "$OUT_DIR/apps/clock-$SHIPPED_CLOCK-unsigned.orbapp" --keys-dir "$TD"
# The library -library points at: every app TEST-signed (F29), the clock among them, and
# the shelf's Skeleton beside it for the Pair seed.
[ -f "$OUT_DIR/orb-manager-library/apps/clock.orbapp" ] \
  || { echo "CHECK FAILED: orb-manager-library/apps/clock.orbapp missing"; exit 1; }
[ -f "$OUT_DIR/orb-manager-library/themes/skeleton.orbtheme" ] \
  || { echo "CHECK FAILED: orb-manager-library/themes/skeleton.orbtheme missing"; exit 1; }
for f in "$OUT_DIR"/orb-manager-library/apps/*.orbapp; do
  expect 0 "ok app $KEY_APP" python3 tools/orbsign.py verify-app "$f" --keys-dir "$TD"
done

for f in "$OUT_DIR"/wifi/*.bin; do
  n=$(LC_ALL=C grep -a -c 'X-Orb-Sig' "$f" || true)
  [ "$n" -ge 1 ] || { echo "CHECK FAILED: $(basename "$f") carries no X-Orb-Sig header"; exit 1; }
  n=$(LC_ALL=C grep -a -c 'X-Orb-Signature' "$f" || true)
  [ "$n" = "0" ] || { echo "CHECK FAILED: $(basename "$f") still carries X-Orb-Signature"; exit 1; }
done
echo "  ok  every kit image carries X-Orb-Sig and no X-Orb-Signature"

# The vX.Y.Z a row names must be the vX.Y.Z+<sha> stamp its image carries.
for f in "$OUT_DIR"/wifi/*.bin; do
  base=$(basename "$f" .bin)
  want=$(printf '%s\n' "$base" | sed -nE 's/.*v([0-9]+\.[0-9]+\.[0-9]+).*/v\1/p')
  stamp=$(python3 tools/orbsign.py image-version "$f")
  case "$stamp" in
    *"$want"*) : ;;
    *) echo "CHECK FAILED: $(basename "$f") stamp '$stamp' does not match the filename ('$want')"; exit 1 ;;
  esac
done
for f in "$OUT_DIR"/apps/*.orbapp; do
  ver=$(basename "$f" .orbapp); ver=${ver#clock-}; ver=${ver%-app-a}; ver=${ver%-unsigned}
  want=$(python3 - "$f" "$REPO" <<'PY'
import sys
sys.path.insert(0, sys.argv[2])
from tools import orbapp
print(orbapp.parse_header(open(sys.argv[1], "rb").read())["version"])
PY
)
  case "$want" in
    "$ver"+*) : ;;
    *) echo "CHECK FAILED: $(basename "$f") descriptor version '$want' != filename '$ver'"; exit 1 ;;
  esac
done
echo "  ok  every artifact's version stamp matches its filename"

for d in firmware-cable firmware-cable-a-only; do   # write_flash @flash_args must find every file
  for f in $(grep -oE '^0x[0-9a-f]+ [^ ]+' "$OUT_DIR/$d/flash_args" | cut -d' ' -f2); do
    [ -f "$OUT_DIR/$d/$f" ] || { echo "CHECK FAILED: $d/flash_args names $f, which is not in the kit"; exit 1; }
  done
done
echo "  ok  every file flash_args names is in both cable folders"

# Every image in the kit names the ELF it was linked from (esp_app_desc_t.app_elf_sha256, the
# "ELF file SHA256" an orb prints at boot); that ELF must be in elf/, byte for byte.
elf_of() {  # <image.bin>: the app_elf_sha256 its app description carries
  python3 - "$1" <<'PY'
import struct, sys
d = open(sys.argv[1], "rb").read(0x100)
# esp_image_header_t (24 B) + the first segment header (8 B), then esp_app_desc_t:
# magic, secure_version, reserv1[2], version[32], project_name[32], time[16], date[16],
# idf_ver[32] (0x90 B), then app_elf_sha256[32].
if struct.unpack_from("<I", d, 0x20)[0] != 0xABCD5432:
    sys.exit("no esp_app_desc_t at 0x20 in " + sys.argv[1])
print(d[0x20 + 0x90:0x20 + 0x90 + 32].hex())
PY
}
elf_shas=$(for e in "$OUT_DIR"/elf/*.elf; do sha256sum "$e" | cut -c1-64; done)
for f in "$OUT_DIR"/firmware-cable/gorb-os.bin "$OUT_DIR"/firmware-cable-a-only/gorb-os.bin "$OUT_DIR"/wifi/*.bin; do
  want=$(elf_of "$f") || { echo "CHECK FAILED: $f has no app description"; exit 1; }
  case "$elf_shas" in
    *"$want"*) : ;;
    *) echo "CHECK FAILED: ${f#"$OUT_DIR"/} was linked from ELF $want, which is not in elf/"; exit 1 ;;
  esac
done
for d in firmware-cable firmware-cable-a-only; do
  [ -s "$OUT_DIR/elf/$d.map" ] || { echo "CHECK FAILED: elf/$d.map missing"; exit 1; }
done
echo "  ok  every kit image's ELF is in elf/ (sha256 = its app_elf_sha256), the cable maps beside them"

[ -s "$OUT_DIR/sha256sums.txt" ] || { echo "CHECK FAILED: sha256sums.txt missing"; exit 1; }
[ -s "$OUT_DIR/BUILD.txt" ] || { echo "CHECK FAILED: BUILD.txt missing"; exit 1; }
for os in darwin-amd64 darwin-arm64 linux-amd64 windows-amd64; do
  exe=orb-manager
  case "$os" in windows-*) exe=orb-manager.exe ;; esac
  [ -s "$OUT_DIR/orb-manager/orb-manager-$os/$exe" ] \
    || { echo "CHECK FAILED: orb-manager/orb-manager-$os/$exe missing"; exit 1; }
done
[ -s "$OUT_DIR/orb-manager/sha256sums.txt" ] \
  || { echo "CHECK FAILED: orb-manager/sha256sums.txt missing"; exit 1; }
( cd "$OUT_DIR" && sha256sum -c --quiet sha256sums.txt ) \
  || { echo "CHECK FAILED: sha256sums.txt does not verify"; exit 1; }
echo "  ok  orb-manager release and manifests present and consistent"

[ "$(git status --porcelain)" = "$STATUS_BEFORE" ] \
  || { echo "CHECK FAILED: your checkout changed during the build"; git status --short; exit 1; }
KEYS_DIGEST_AFTER=$(find keys -type f -print0 | sort -z | xargs -0 sha256sum | sha256sum | cut -d' ' -f1)
[ "$KEYS_DIGEST_BEFORE" = "$KEYS_DIGEST_AFTER" ] \
  || { echo "CHECK FAILED: keys/ changed during the build"; exit 1; }
echo "  ok  checkout clean, keys/ untouched"

echo "==> kit built: $OUT_DIR"

