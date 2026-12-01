#!/usr/bin/env bash
# v1916-absent-gate.sh: the build that carries no closed apps (docs/specs/v1916-4-private-closed-source.md
# contract item 7, docs/specs/v1916-shelf-design.md §4). The closed embed files are taken out of the
# checkout, which is what `ORB_CLOSED=absent make embeds` leaves behind on a machine that never
# fetched them, and the checks that read them run with the switch set:
#
#   1. make check-apps                the shelf's own verdict (both manifests, the theme battery)
#   2. vendor_app.py --fetch-pinned   the one line, no host contacted, nothing written
#   3. make check-apps, no switch     the same tree is a refusal again: absent is a build mode, not
#                                     a way to hide a hole where a pinned closed app belongs
#   4. make -C tools/orb-manager check  the hub compiles the smaller embed and its tests are green
#   5. tools/host_vendored_shelf_test.py, with the ambient switch set, case by case as written
#
# The files are moved, never deleted, and the EXIT trap puts them back on any exit, including a
# Ctrl-C in the middle of the Go run. Run it from anywhere as `bash docs/specs/v1916-absent-gate.sh`.
set -u

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
cd "$ROOT" || exit 1
WORK=$(mktemp -d)
PART=0
FILES=()
while IFS= read -r line; do
  [ -n "$line" ] && FILES+=("$line")
done < <(python3 - <<'PY'
import json, os
for man, rel, key in (("tools/orb-manager/apps/vendored.json", "tools/orb-manager/apps", "apps"),
                      ("tools/orb-manager/themes/vendored.json", "tools/orb-manager/themes", "themes")):
    try:
        rows = json.load(open(os.path.join(".", man), encoding="utf-8")).get(key, [])
    except (OSError, ValueError):
        continue
    for r in rows:
        print(os.path.join(rel, r["file"]) if key == "themes"
              else os.path.join(rel, r["slug"] + ".orbapp"))
PY
)

slot() { printf '%s' "$1" | tr '/.' '__'; }

restore() {
  local f
  for f in "${FILES[@]}"; do
    if [ -f "$WORK/$(slot "$f")" ]; then
      mkdir -p "$(dirname "$f")"
      mv "$WORK/$(slot "$f")" "$f"
    fi
  done
  echo "absent-gate: closed embed files back in the checkout"
}
trap restore EXIT

MOVED=0
for f in "${FILES[@]}"; do
  if [ -f "$f" ]; then
    mv "$f" "$WORK/$(slot "$f")" || exit 1
    MOVED=$((MOVED + 1))
  fi
done

if [ "$MOVED" -eq 0 ]; then
  echo "absent-gate: REFUSED, the checkout holds no closed embed file to take away (run make embeds first)"
  exit 1
fi
echo "absent-gate: $MOVED closed embed file(s) out of the tree: ${FILES[*]}"

fail=0
run() {                          # run <label> <command...>: it passes
  local label=$1 log rc=0; shift
  log="$WORK/log-$((PART += 1))"
  if "$@" >"$log" 2>&1; then
    echo "absent-gate: ok, $label"
  else
    rc=$?
    echo "absent-gate: FAIL, $label (rc $rc; full output: $log)"
    grep -E "FAIL|AssertionError|Traceback|refused" "$log" | head -12 | sed 's/^/    /'
    echo "    ... $(wc -l < "$log") lines, last 4:"
    tail -4 "$log" | sed 's/^/    /'
    fail=1
  fi
}

says() {                         # says <needle> <label> <command...>: it passes and prints the words
  local needle=$1 label=$2 log rc=0; shift 2
  log="$WORK/log-$((PART += 1))"
  if "$@" >"$log" 2>&1; then rc=0; else rc=$?; fi
  if [ "$rc" -eq 0 ] && grep -qF -- "$needle" "$log"; then
    echo "absent-gate: ok, $label"
  else
    echo "absent-gate: FAIL, $label (rc $rc, wanted '$needle'; full output: $log)"
    tail -6 "$log" | sed 's/^/    /'
    fail=1
  fi
}

refuses() {                      # refuses <needle> <label> <command...>: it fails and prints the words
  local needle=$1 label=$2 log rc=0; shift 2
  log="$WORK/log-$((PART += 1))"
  "$@" >"$log" 2>&1 || rc=$?
  if [ "$rc" -eq 0 ]; then
    echo "absent-gate: FAIL, $label (it exited 0; full output: $log)"
    fail=1
  elif grep -qF -- "$needle" "$log"; then
    echo "absent-gate: ok, $label"
  else
    echo "absent-gate: FAIL, $label (refused, but not with '$needle'; full output: $log)"
    tail -6 "$log" | sed 's/^/    /'
    fail=1
  fi
}

run "ORB_CLOSED=absent make check-apps" env ORB_CLOSED=absent make -s check-apps

says "closed apps: not fetched (ORB_CLOSED=absent; this build carries only the open apps)" \
    "ORB_CLOSED=absent vendor_app.py --fetch-pinned answers the one line, and contacts no host" \
    env -u ORB_VENDOR_MIRROR ORB_CLOSED=absent python3 tools/vendor_app.py --fetch-pinned

refuses "is missing" "make check-apps refuses the same tree with the switch unset" \
    env -u ORB_CLOSED make -s check-apps

run "ORB_CLOSED=absent make -C tools/orb-manager check BUILD_DIR=/nonexistent" \
    env ORB_CLOSED=absent make -C tools/orb-manager check BUILD_DIR=/nonexistent

run "ORB_CLOSED=absent python3 tools/host_vendored_shelf_test.py" \
    env ORB_CLOSED=absent python3 tools/host_vendored_shelf_test.py

if [ "$fail" -eq 0 ]; then
  echo "absent-gate: PASS, a build without the closed apps checks, compiles and tests green"
else
  echo "absent-gate: FAIL, see the lines above (output kept under $WORK)"
fi
exit "$fail"
