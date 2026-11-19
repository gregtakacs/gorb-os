#!/bin/bash
# i4 step 4's memory budget (the lead's; a worker does not edit it). K1, K2 and K2b added
# 20,050 B of static internal RAM (DIRAM .bss/.data) over v1.8.3 (74384327): 11,317 B in
# orb_net.c (the gate's header copies and the K2 handlers' body/out scratch) and 7,589 B in
# orb_sig.c (its check scratch), measured with `idf.py size` / `idf.py size-files` on
# delegate-worker:gorb3 (2026-11-19): v1.8.3 DIRAM .bss 98,440, integration-3 118,224.
# Every byte of it is boot heap the orb no longer has. This builds the firmware (in its own
# subshell, as the gate does), reads the summary and fails above the ceiling.
set -uo pipefail
cd "$(dirname "$0")/../.." || exit 1
CEIL=${I4_DIRAM_BSS_CEIL:-100000}
L=$(mktemp -d); trap 'rm -rf "$L"; git checkout -q -- dependencies.lock 2>/dev/null' EXIT
if ! ( . "$IDF_PATH/export.sh" >/dev/null 2>&1 && idf.py build >"$L/b.log" 2>&1 && \
       idf.py size >"$L/size.txt" 2>&1 && idf.py size-files >"$L/files.txt" 2>&1 ); then
  tail -30 "$L/b.log" "$L/size.txt" 2>/dev/null; echo "i4-dram-check: build or size failed"; exit 1
fi
python3 - "$L/size.txt" "$L/files.txt" "$CEIL" <<'PY'
import re, sys
size, files, ceil = open(sys.argv[1]).read(), open(sys.argv[2]).read(), int(sys.argv[3])
def row(text, name):
    for l in text.splitlines():
        c = [x.strip() for x in l.strip().strip("│").split("│")]
        if c and c[0] == name:
            return c
    return None
sec, bss = None, None
for l in size.splitlines():
    c = [x.strip() for x in l.strip().strip("│").split("│")]
    if not c or not c[0]:
        continue
    if not c[0].startswith("."):
        sec = c[0]
    elif sec == "DIRAM" and c[0] == ".bss":
        bss = int(c[1])
    elif sec == "DIRAM" and c[0] == ".data":
        print("DIRAM .data", c[1])
diram = row(size, "DIRAM")
print("DIRAM used", diram[1] if diram else "?", "| DIRAM .bss", bss, "| ceiling", ceil)
iram = row(size, "IRAM")
print("IRAM used", iram[1] if iram else "?", "of", iram[4] if iram else "?")
for o in ("orb_net.c.obj", "orb_sig.c.obj", "menu_view.c.obj", "orb_confirm.c.obj", "orb_app_install.c.obj"):
    r = row(files, o)
    print("%-22s DIRAM %s" % (o, r[5] if r else "absent"))
if bss is None:
    sys.exit("i4-dram-check: no DIRAM .bss line in idf.py size")
if bss > ceil:
    sys.exit("i4-dram-check: DIRAM .bss %d is over the %d ceiling" % (bss, ceil))
print("i4-dram-check: ok")
PY
