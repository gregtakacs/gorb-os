#!/usr/bin/env python3
"""host_heap_test.py — the internal-RAM return, checked at the source and at the heap.

i4-4 moved the K-era static scratch to PSRAM, wrapped every signature check in
the scoped PSRAM switch, and paced the big pages one segment per write. Two
independent halves keep that honest:

  (a) the auth core soaked under ASan+LSan — the same driver and verbs
      tools/host_auth_test.py drives, built with sanitizers instead of without:
      thousands of signed requests and refusals, pairings, key creations and
      reset cards, and the exit must be leakless. LeakSanitizer's aliveness is
      proved with a deliberate leak first; an environment where the proof fails
      refuses the run rather than reporting a green skip.
  (b) structural checks on the firmware sources — the attribute on every
      buffer the contract names, the three blob routes through send_paced,
      every orb_sig_ call between a psram_begin and its psram_end, and the two
      new /status fields in the format string.

  python3 tools/host_heap_test.py                both halves
  python3 tools/host_heap_test.py --soak N       N signed requests (default 5000)
  python3 tools/host_heap_test.py --mutations    every structural check must
                                                 catch the break it guards
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

CHECKS = [0]
FAILS = []


def check(name, ok, detail=""):
    CHECKS[0] += 1
    if not ok:
        FAILS.append("%s%s" % (name, (": " + detail) if detail else ""))


SAN = ["-fsanitize=address,undefined", "-fno-sanitize-recover=all"]

# ---------------------------------------------------------------- (a) the soak


def leak_proof():
    """A block made unreachable on purpose must come back as a leak, or every
    leakless verdict below is worth nothing. Proves ASan+LSan actually run
    under this toolchain before any soak result is believed."""
    d = tempfile.mkdtemp(prefix="orb-leakproof-")
    c = os.path.join(d, "leak.c")
    with open(c, "w") as f:
        f.write("/* unreachable at exit: the pointer is zeroed through a "
                "volatile before return, so no register or stack slot names it */\n"
                "#include <stdlib.h>\n"
                "int main(void){ void *volatile p = malloc(65536);"
                " void *volatile *q = &p; *q = NULL; return 0; }\n")
    exe = os.path.join(d, "leak")
    r = subprocess.run(["gcc", "-O1"] + SAN + [c, "-o", exe],
                       capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit("host_heap_test: LeakSanitizer is not active here "
                 "(no sanitizer build): " + r.stderr[-300:])
    r = subprocess.run([exe], capture_output=True, text=True)
    blob = r.stdout + r.stderr
    if r.returncode == 0 or "LeakSanitizer" not in blob:
        sys.exit("host_heap_test: LeakSanitizer is not active here "
                 "(deliberate leak exited %d, unreported)" % r.returncode)
    shutil.rmtree(d, ignore_errors=True)
    print("soak: LeakSanitizer reported the deliberate leak (proof holds)")


def auth_soak(rounds_requests):
    """orb_auth.c + orb_crypto.c + orb_json.c under ASan+LSan, through the very
    driver host_auth_test.py uses. The workload is the hub's day: signed polls
    (with the refusals a flaky hub or a replay makes real: unsigned, wrong key,
    stale clock, unknown caller), pairings run to the press, keys created, and
    reset cards asked and cancelled."""
    import host_auth_test as HA
    exe = HA.compile_cc(out="orb_heap_driver",
                        extra=["-std=c99", "-Wall", "-Wextra", "-Werror", "-O1"] + SAN)
    pairs = rounds_requests // 50
    keys_n = rounds_requests // 50
    resets = rounds_requests // 50
    errf = tempfile.TemporaryFile(mode="w+b")
    saved2 = os.dup(2)
    os.dup2(errf.fileno(), 2)          # the child inherits fd 2 at spawn
    rc = 0
    try:
        P = HA.Pipe(exe)
        HA.P = P
        P.v("init")
        HA.clean_list()
        for i in range(rounds_requests):
            pick = i % 6
            if pick == 0:
                HA.gate("GET", "/api/v1/status", cid=HA.MGR_ID, secret=HA.MGR_SEC)
            elif pick == 1:
                HA.gate("GET", "/api/v1/status")                     # unsigned
            elif pick == 2:
                HA.gate("GET", "/api/v1/status", cid=HA.MGR_ID, secret=os.urandom(32))
            elif pick == 3:
                HA.gate("GET", "/api/v1/status", cid=HA.MGR_ID, secret=HA.MGR_SEC,
                        t=HA.EPOCH - 7200)                           # stale clock
            elif pick == 4:
                HA.gate("GET", "/api/v1/status", cid="ffffffffffffffff",
                        secret=HA.MGR_SEC)                           # unknown caller
            else:
                HA.gate("POST", "/api/v1/control/knob", body=b'{"v":4,"dt":1}',
                        cid=HA.MGR_ID, secret=HA.MGR_SEC)            # a signed body
            if i % 50 == 49 and i < pairs * 50:
                HA.clean_list()
                pid, skc, pkc, begin, rev = HA.pair(name="Soak-%d" % i)
                P.v("glass", HA.T0 + 5000)
                P.v("ans", "yes", HA.T0 + 9000)
                P.v("wait", 1, HA.bodj({"pair": pid}))
                n = hashlib.sha256(str(i).encode()).digest()
                P.v("keys", 0, 1, HA.hx(n),
                    HA.bodj({"name": "K%d" % i, "type": "signed", "scopes": ["read"]}))
                HA.clock()
                st, s1 = P.v("rreq", 0, 1, HA.bodj(HA.RESET_ASK))[:2]
                if st == "200":
                    P.v("rcancel", 0, 1, HA.bodj({"reset": json.loads(s1)["reset"]}))
        P.close()
        rc = P.p.returncode if P.p.returncode is not None else -1
    finally:
        os.dup2(saved2, 2)
        os.close(saved2)
        errf.seek(0)
        err = errf.read().decode("utf-8", "replace")
        errf.close()
    bad = [ln for ln in err.splitlines()
           if "Sanitizer" in ln or "runtime error" in ln or "SEGV" in ln]
    check("auth soak %d requests clean (rc=%d)" % (rounds_requests, rc),
          rc == 0 and not bad, "; ".join(bad[:3]) or err[-300:])
    print("soak: %d requests, %d pairs, %d keys, %d resets — %s" %
          (rounds_requests, pairs, keys_n, resets,
           "clean" if rc == 0 and not bad else "DIRTY"))


# ------------------------------------------------------- (b) the structural half

FILES = {
    # OM-F2: the OTA ladder's bodies moved into the stager's one struct; the
    # three js[] statics h_ota_body carried are now s_one's body_static.
    "stage": "main/net/orb_ota_stage.c",
    "net": os.path.join(ROOT, "main", "net", "orb_net.c"),
    "sig": os.path.join(ROOT, "main", "sign", "orb_sig.c"),
    "mem": os.path.join(ROOT, "main", "net", "orb_tls_mem.c"),
    "memh": os.path.join(ROOT, "main", "net", "orb_tls_mem.h"),
    "inst": os.path.join(ROOT, "main", "app", "orb_app_install.c"),
    "menu": os.path.join(ROOT, "main", "menu", "menu_view.c"),
    "drv": os.path.join(ROOT, "tools", "host_sig_driver.c"),
    "hst": os.path.join(ROOT, "tools", "host_sig_test.py"),
}


def load_sources():
    return {k: open(v, encoding="utf-8").read() for k, v in FILES.items()}


# every buffer contract 1 names, by the file and the declaration it must sit on
ATTR_BUFFERS = [
    ("sig", r"static uint8_t s_buf\["), ("sig", r"static uint8_t s_block\["),
    ("sig", r"static uint8_t s_trailer\["), ("sig", r"static uint8_t s_be\["),
    ("sig", r"static uint8_t s_hash\["), ("sig", r"static char\s+s_hex\["),
    # the menu pair sits at file scope with a pre-static attribute so
    # host_menu_test.py's verbatim lift keeps matching; align its column-2 spacing
    ("menu", r"static char\s+s_pair_copy\["), ("menu", r"static char s_reset_copy\["),
    ("net", r"static orb_auth_body_t s_gate_body"),
    ("net", r"static char s_gate_nonce\["),
    ("net", r"static char host\[80\], boot\[40\]"),
    ("net", r"static char target\[CONFIG_HTTPD_MAX_URI_LEN"),
    ("net", r"static char body\[ORB_AUTH_BODY_MAX \+ 1\]", 10),  # sdw: h_setup_sdwipe's; page-auth: h_pages_open's
    # page-auth-design §8: the open's answer and slug, X-Orb-Page, the peer and the pass
    ("net", r"static char out\[ORB_AUTH_REFUSAL_MAX\]"), ("net", r"static char slug\[ORB_AUTH_PAGE_SLUG_MAX\]"),
    ("net", r"static char pagetok\[40\]"), ("net", r"static uint8_t s_gate_peer\[16\]"),
    ("net", r"static char s_gate_pslug\[ORB_AUTH_PAGE_SLUG_MAX\]"),
    ("net", r"static char s_gate_ptok\[33\]"),
    ("net", r"static char out\[1024\]", 2),
    ("net", r"static char out\[2048\]"), ("net", r"static char out\[256\]"),
    # OM-F2: the OTA ladder's js statics live in the stager now: one PSRAM
    # struct (s_one) and the too-large answer's buffer, as they shipped.
    ("stage", r"static struct orb_ota_stage s_one"),
    ("stage", r"static char m\[OTA_TOO_LARGE_BYTES\]"),
    ("net", r"static char pname\[ORB_AUTH_NAME_MAX"),
    ("net", r"static char pid\[17\], psec\[65\]"),
    ("net", r"static char url\[48\]"),
]


def b1_attributes(S):
    for ent in ATTR_BUFFERS:
        fkey, pat, *want = ent
        need = want[0] if want else 1
        marked = sum(1 for ln in S[fkey].splitlines()
                     if "EXT_RAM_BSS_ATTR" in ln and re.search(pat, ln))
        check("b1 EXT_RAM_BSS_ATTR on /%s/ %s" % (fkey, pat.split("[")[0].split()[-1]),
              marked == need, "found %d of %d marked" % (marked, need))
    check("b1 orb_sig.c stays host-compilable",
          "#if defined(ESP_PLATFORM)" in S["sig"]
          and "#define EXT_RAM_BSS_ATTR" in S["sig"],
          "the attribute must empty out on the host build")


def _fn_body(text, header_re):
    """The text of the first function whose header line matches, from the
    header to its column-0 closing brace."""
    lines = text.splitlines()
    for i, ln in enumerate(lines):
        if re.match(header_re, ln):
            for j in range(i + 1, len(lines)):
                if lines[j] == "}":
                    return "\n".join(lines[i:j + 1])
            return "\n".join(lines[i:])
    return None


def b2_blob_routes(S):
    for fn, blob in ((r"static esp_err_t h_index\(", "settings_html_gz_start"),
                     (r"static esp_err_t h_maps_js\(", "orbmap_js_gz_start"),
                     (r"static esp_err_t h_icon\(", "icon_png_start")):
        body = _fn_body(S["net"], fn) or ""
        check("b2 %s paced" % fn.split()[2].split("(")[0],
              "send_blob(" in body and blob in body
              and not re.search(r"httpd_resp_send\(req, \(const char \*\)%s" % blob, body),
              "must go through send_blob, not one whole-body write")
    body = _fn_body(S["net"], r"static esp_err_t send_blob\(") or ""
    check("b2 send_blob paces with send_paced", "send_paced(" in body, body[:80])
    check("b2 send_blob reports a short body",
          "left" in body and "sock_abort_on_close" in body and "ESP_LOGW" in body)
    idx = _fn_body(S["net"], r"static esp_err_t h_index\(") or ""
    check("b2 the landing page keeps its plain path", "HTML_LANDING" in idx)


def b3_scope_wraps(S):
    # OM-F2: the OTA reads moved into the stager; the installer's did not move.
    sites = [("stage", "orb_sig_fw_version("), ("stage", "orb_sig_fw_check("),
             ("inst", "orb_sig_app_check(")]
    for fkey, pat in sites:
        lines = S[fkey].splitlines()
        for i, ln in enumerate(lines):
            if pat not in ln or "extern" in ln:
                continue
            begin = end = None
            for j in range(i - 1, -1, -1):
                if lines[j] == "}":
                    break
                if "orb_tls_mem_psram_begin()" in lines[j]:
                    begin = j
                    break
                if "orb_tls_mem_psram_end()" in lines[j]:
                    break           # an end above: the previous scope closed
            for j in range(i + 1, len(lines)):
                if lines[j] == "}":
                    break           # the function ended; the scope never did
                if "orb_tls_mem_psram_end()" in lines[j]:
                    end = j
                    break
                if "orb_tls_mem_psram_begin()" in lines[j]:
                    break           # a second begin before an end: unmatched
            check("b3 %s line %d between psram_begin and psram_end" % (fkey, i + 1),
                  begin is not None and end is not None,
                  "the signature check must run inside a PSRAM scope")


def b4_status_fields(S):
    f = S["net"]
    check("b4 full status carries tls_live", r"\"tls_live\":%d" in f
          and "orb_tls_mem_internal_live()" in f)
    check("b4 full status carries uptime_s", r"\"uptime_s\":%llu" in f
          and re.search(r"esp_timer_get_time\(\)\s*/\s*1000000", f) is not None)


def b5_scope_api(S):
    check("b5 header declares the scope",
          "orb_tls_mem_psram_begin(void)" in S["memh"]
          and "orb_tls_mem_psram_end(void)" in S["memh"])
    c = S["mem"]
    check("b5 one mutex, a bound of four tasks, a fallback",
          "portMUX_TYPE" in c and "orb_tls_mem_psram_begin" in c
          and "orb_tls_mem_psram_end" in c and " 4" in c,
          "the scope table needs its own mux and a bound of four tasks")
    check("b5 the switch never fails a check",
          "tls_calloc" in c and "MALLOC_CAP_INTERNAL" in c,
          "PSRAM first, internal fallback: there is no third answer")
    check("b5 the call sites include the header",
          '#include "orb_tls_mem.h"' in S["net"]
          and '#include "orb_tls_mem.h"' in S["inst"])


def b6_host_accounting(S):
    check("b6 the driver wraps calloc/free for the heap verbs",
          "__wrap_calloc" in S["drv"] and "__wrap_free" in S["drv"]
          and "heapfw" in S["drv"] and "heapapp" in S["drv"])
    check("b6 the suite links the wraps and asks for the accounting",
          "--wrap=calloc" in S["hst"] and "heapfw" in S["hst"]
          and "--leakproof" in S["hst"])


CHECKS_FN = [b1_attributes, b2_blob_routes, b3_scope_wraps, b4_status_fields,
             b5_scope_api, b6_host_accounting]


def structural(S):
    for fn in CHECKS_FN:
        fn(S)


def fails_count():
    return len(FAILS)


# ------------------------------------------------------------------ mutations

def _drop_attr(text, decl_pat):
    """Take EXT_RAM_BSS_ATTR off the line declaring `decl_pat`."""
    out = []
    rx = re.compile(decl_pat)
    for ln in text.splitlines(True):
        if "EXT_RAM_BSS_ATTR" in ln and rx.search(ln):
            ln = ln.replace("EXT_RAM_BSS_ATTR", "")
        out.append(ln)
    return "".join(out)


MUTATIONS = [
    ("s_buf back in internal .bss",
     lambda S: S.__setitem__("sig", _drop_attr(S["sig"], r"s_buf\["))),
    ("s_gate_body back in internal .bss",
     lambda S: S.__setitem__("net", _drop_attr(S["net"], r"s_gate_body"))),
    ("the settings page sent in one write again",
     lambda S: S.__setitem__("net", S["net"].replace(
         "    return send_blob(req, \"GET / settings\", settings_html_gz_start,\n"
         "                     (size_t)(settings_html_gz_end - settings_html_gz_start));",
         "    return httpd_resp_send(req, (const char *)settings_html_gz_start,\n"
         "                           settings_html_gz_end - settings_html_gz_start);"))),
    ("the OTA verify runs without closing its scope",
     lambda S: S.__setitem__("stage", S["stage"].replace(
         "                     orb_trusted_keys, orb_trusted_keys_n, &sv);\n"
         "    orb_tls_mem_psram_end();",
         "                     orb_trusted_keys, orb_trusted_keys_n, &sv);"))),
    ("tls_live dropped from /status",
     lambda S: S.__setitem__("net", S["net"].replace(
         r"\"tls_live\":%d", r"\"tls_xive\":%d"))),
    ("uptime_s dropped from /status",
     lambda S: S.__setitem__("net", S["net"].replace(
         r"\"uptime_s\":%llu", r"\"uptim_s\":%llu"))),
    ("the installer's app check runs unscooped",
     lambda S: S.__setitem__("inst", S["inst"].replace(
         "    orb_tls_mem_psram_begin();", "    /* scope dropped */"))),
    ("the scope API loses its end()",
     lambda S: S.__setitem__("memh", S["memh"].replace(
         "void orb_tls_mem_psram_end(void);", ""))),
]


def mutations():
    caught = 0
    for name, break_it in MUTATIONS:
        S = load_sources()
        before = fails_count()
        break_it(S)
        structural(S)
        if fails_count() > before:
            del FAILS[before:]
            caught += 1
        else:
            print("  SURVIVED: %s" % name)
    print("mutations: %d/%d caught" % (caught, len(MUTATIONS)))
    return caught == len(MUTATIONS)


# ----------------------------------------------------------------------- main

def main(argv):
    n_req = 5000
    if "--soak" in argv:
        n_req = int(argv[argv.index("--soak") + 1])
    structural(load_sources())
    if "--mutations" in argv:
        ok = mutations()
        for line in FAILS:
            print("FAIL " + line)
        print("host_heap_test: %d checks, %d failed" % (CHECKS[0], fails_count()))
        return 0 if ok and not fails_count() else 1
    leak_proof()
    auth_soak(n_req)
    for line in FAILS:
        print("FAIL " + line)
    print("host_heap_test: %d checks, %d failed" % (CHECKS[0], fails_count()))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
