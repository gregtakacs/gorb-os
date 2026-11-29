#!/usr/bin/env python3
"""host_reach_test.py: the wake channel's orb half (orb-os-net docs/specs/services-design.md §5.2-
§5.3, slice 2a "FW-W0"), on host gcc.

main/net/orb_reach_core.c is every decision the wait loop makes: the link's origin read, the one
request (no header can be smuggled through a CR or LF), the HTTP/1.1 answer read byte by byte
(Content-Length, chunked, 1xx, 204, a body to the close, Connection and Retry-After), the verdict
on each answer, the back-off and the bench's lines. It is compiled VERBATIM beside
main/app/orb_json.c and driven by the harness below; every answer is also fed one byte at a time,
since TLS hands the reader any split.

The lints then pin what a host build cannot see (main/net/orb_reach.c and its callers):
  - the wait task opts into PSRAM TLS, and its contexts live in PSRAM (EXT_RAM_BSS), never in
    esp_tls_init's internal calloc;
  - the token never reaches a log or a print; the request buffer is wiped after it is sent;
  - one TLS connection at a time: Studio Mode's session, its check-in and its seed order, the
    LAN firmware door, the bulk lane's uploads and every orb_jobs job hold the channel closed;
  - the session and check-in answers' `wait` reach the channel; the owner's switch is a menu row.

Run:  python3 tools/host_reach_test.py              (rc 0 = pass)
      python3 tools/host_reach_test.py --mutations  (also prove the checks bite)
"""
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
NET = os.path.join(ROOT, "main", "net")
CORE = os.path.join(NET, "orb_reach_core.c")
JSON_C = os.path.join(ROOT, "main", "app", "orb_json.c")


def P(*a):
    return os.path.join(ROOT, *a)


HARNESS = r"""
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include "orb_reach_core.h"

static int fails, runs;
#define CK(cond, name) do { runs++; if (!(cond)) { fails++; printf("FAIL %s\n", name); } else printf("ok   %s\n", name); } while (0)

/* Feed s whole, then again one byte at a time: the same verdict both ways. */
static int feed_both(const char *s, orb_reach_resp_t *out, size_t *used_whole)
{
    orb_reach_resp_t a, b;
    orb_reach_resp_init(&a);
    size_t u = 0;
    const int ra = orb_reach_resp_feed(&a, s, strlen(s), &u);
    orb_reach_resp_init(&b);
    int rb = ORB_REACH_P_MORE;
    size_t i = 0, total = 0;
    for (; i < strlen(s) && rb == ORB_REACH_P_MORE; i++) {
        size_t ub = 0;
        rb = orb_reach_resp_feed(&b, s + i, 1, &ub);
        total += ub;
    }
    if (ra != rb || (ra == ORB_REACH_P_DONE && (a.status != b.status || a.body_n != b.body_n ||
        memcmp(a.body, b.body, a.body_n) || a.close != b.close || a.retry_after_s != b.retry_after_s ||
        u != total))) {
        printf("     split mismatch: whole %d (status %d, %zu B) vs bytes %d (status %d, %zu B)\n",
               ra, a.status, a.body_n, rb, b.status, b.body_n);
        return -9;
    }
    if (out) *out = a;
    if (used_whole) *used_whole = u;
    return ra;
}

int main(void)
{
    char host[64];
    int port = 0;
    bool tls = false;
    /* ---- the origin ---- */
    CK(orb_reach_core_origin("https://device.theorb.studio", false, host, sizeof host, &port, &tls) &&
       !strcmp(host, "device.theorb.studio") && port == 443 && tls, "origin: https, default port");
    CK(orb_reach_core_origin("https://test.theorb.studio:8443", false, host, sizeof host, &port, &tls) &&
       port == 8443, "origin: an explicit port");
    CK(orb_reach_core_origin("https://x.example/", false, host, sizeof host, &port, &tls), "origin: a trailing slash alone");
    CK(!orb_reach_core_origin("http://192.168.2.141:3000", false, host, sizeof host, &port, &tls), "origin: http refused unless allowed");
    CK(orb_reach_core_origin("http://192.168.2.141:3000", true, host, sizeof host, &port, &tls) && !tls && port == 3000,
       "origin: http when the development Kconfig allows it");
    const char *bad_origins[] = { "ftp://x", "https://", "https://a b", "https://x/path", "https://x:0",
                                  "https://x:65536", "https://x:12a", "https://user@x", "https://x\r\nHost: y", NULL };
    int bad_ok = 1;
    for (int i = 0; bad_origins[i]; i++) if (orb_reach_core_origin(bad_origins[i], true, host, sizeof host, &port, &tls)) bad_ok = 0;
    CK(bad_ok, "origin: schemes, empty hosts, paths, bad ports, userinfo and CRLF are refused");
    char longh[90] = "https://";
    memset(longh + 8, 'a', 64); longh[72] = 0;
    CK(!orb_reach_core_origin(longh, false, host, sizeof host, &port, &tls), "origin: a host past 63 bytes is refused");

    /* ---- the request ---- */
    char req[768];
    int n = orb_reach_core_request(req, sizeof req, "device.theorb.studio", 443, true, ORB_REACH_PATH,
                                  "Bearer orbd.abc", "gorb-os/v1.9.13 (wake)");
    CK(n > 0 && strstr(req, "GET /api/orb/v1/wait HTTP/1.1\r\nHost: device.theorb.studio\r\n") == req &&
       strstr(req, "\r\nAuthorization: Bearer orbd.abc\r\n") && strstr(req, "\r\nConnection: keep-alive\r\n") &&
       !strcmp(req + n - 4, "\r\n\r\n") && (int)strlen(req) == n, "request: the wait, keep-alive, the token in one header");
    n = orb_reach_core_request(req, sizeof req, "h", 8443, true, ORB_REACH_WORK_PATH, "Bearer t", "ua");
    CK(n > 0 && strstr(req, "GET /api/orb/v1/work HTTP/1.1\r\nHost: h:8443\r\n"), "request: the work fetch, a port in Host");
    CK(orb_reach_core_request(req, sizeof req, "h", 443, true, ORB_REACH_PATH, "Bearer t\r\nX-Evil: 1", "ua") == -1 &&
       orb_reach_core_request(req, sizeof req, "h\nx", 443, true, ORB_REACH_PATH, "Bearer t", "ua") == -1 &&
       orb_reach_core_request(req, sizeof req, "h", 443, true, "/x\r\n", "Bearer t", "ua") == -1 &&
       orb_reach_core_request(req, sizeof req, "h", 443, true, "nopath", "Bearer t", "ua") == -1,
       "request: a CR or LF anywhere, or a path without its slash, is refused");
    char tiny[40];
    memset(tiny, 'x', sizeof tiny);
    int clean = 1;
    CK(orb_reach_core_request(tiny, sizeof tiny, "h", 443, true, ORB_REACH_PATH, "Bearer secret-token", "ua") == -1, "request: one that does not fit is refused");
    for (size_t i = 0; i < sizeof tiny; i++) if (tiny[i]) clean = 0;
    CK(clean, "request: a refused one leaves no half-token in the buffer");

    /* ---- the answer reader ---- */
    orb_reach_resp_t r;
    size_t used = 0;
    CK(feed_both("HTTP/1.1 204 No Content\r\nCache-Control: no-store\r\n\r\n", &r, &used) == ORB_REACH_P_DONE &&
       r.status == 204 && r.body_n == 0 && !r.close, "answer: a 204, no body, kept");
    const char *cl = "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 41\r\n\r\n"
                     "{\"work\":true,\"reason\":\"bench\",\"ms\":12345}";
    CK(feed_both(cl, &r, &used) == ORB_REACH_P_DONE && r.status == 200 && r.body_n == 41 &&
       !strcmp(r.body, "{\"work\":true,\"reason\":\"bench\",\"ms\":12345}"), "answer: a Content-Length body");
    const char *ch = "HTTP/1.1 200 OK\r\ntransfer-encoding: chunked\r\n\r\n"
                     "d\r\n{\"work\":true,\r\n1C;ext=1\r\n\"reason\":\"test\",\"ms\":7}     \r\n0\r\nX-Trailer: y\r\n\r\n";
    CK(feed_both(ch, &r, &used) == ORB_REACH_P_DONE && r.status == 200 &&
       !strcmp(r.body, "{\"work\":true,\"reason\":\"test\",\"ms\":7}     ") && used == strlen(ch), "answer: chunked, an extension, a trailer");
    char two[300];
    snprintf(two, sizeof two, "%s%s", "HTTP/1.1 204 No Content\r\n\r\n", "HTTP/1.1 204 No Content\r\n\r\n");
    orb_reach_resp_init(&r);
    CK(orb_reach_resp_feed(&r, two, strlen(two), &used) == ORB_REACH_P_DONE && used == strlen(two) / 2,
       "answer: the bytes past an answer are left, not eaten");
    CK(feed_both("HTTP/1.1 100 Continue\r\n\r\nHTTP/1.1 204 No Content\r\n\r\n", &r, NULL) == ORB_REACH_P_DONE && r.status == 204,
       "answer: a 1xx is skipped whole");
    CK(feed_both("HTTP/1.1 409 Conflict\r\nRetry-After: 30\r\nContent-Length: 2\r\n\r\n{}", &r, NULL) == ORB_REACH_P_DONE &&
       r.retry_after_s == 30, "answer: Retry-After in seconds");
    CK(feed_both("HTTP/1.1 503 x\r\nRetry-After: Wed, 21 Oct 2015 07:28:00 GMT\r\nContent-Length: 0\r\n\r\n", &r, NULL) == ORB_REACH_P_DONE &&
       r.retry_after_s == 0, "answer: a Retry-After date is no number");
    CK(feed_both("HTTP/1.1 204 x\r\nConnection: close\r\n\r\n", &r, NULL) == ORB_REACH_P_DONE && r.close, "answer: Connection: close");
    CK(feed_both("HTTP/1.0 204 x\r\n\r\n", &r, NULL) == ORB_REACH_P_DONE && r.close, "answer: HTTP/1.0 closes");
    CK(feed_both("HTTP/1.0 204 x\r\nConnection: Keep-Alive\r\n\r\n", &r, NULL) == ORB_REACH_P_DONE && !r.close, "answer: HTTP/1.0 keep-alive");
    orb_reach_resp_init(&r);
    const char *eof = "HTTP/1.1 200 OK\r\n\r\n{\"work\":true}";
    CK(orb_reach_resp_feed(&r, eof, strlen(eof), &used) == ORB_REACH_P_MORE && r.close && orb_reach_resp_eof(&r) &&
       !strcmp(r.body, "{\"work\":true}"), "answer: no length is a body to the close");
    orb_reach_resp_init(&r);
    const char *cut = "HTTP/1.1 200 OK\r\nContent-Length: 10\r\n\r\n{\"wo";
    CK(orb_reach_resp_feed(&r, cut, strlen(cut), &used) == ORB_REACH_P_MORE && !orb_reach_resp_eof(&r), "answer: a cut body is no answer at the close");
    const char *bads[] = {
        "HTTP/2 200 OK\r\n\r\n", "SSH-2.0-x\r\n\r\n", "HTTP/1.1 2000 x\r\n\r\n", "HTTP/1.1 20 x\r\n\r\n",
        "HTTP/1.1 200 OK\r\nContent-Length: 12x\r\n\r\n", "HTTP/1.1 200 OK\r\nContent-Length: 4\r\nContent-Length: 5\r\n\r\n",
        "HTTP/1.1 200 OK\r\nTransfer-Encoding: gzip\r\n\r\n", "HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\nzz\r\n",
        "HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n2\r\nabX\r\n", "HTTP/1.1 200 OK\r\nContent-Length: 99999999999\r\n\r\n",
        "HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\nFFFFFFFF\r\n", NULL };
    int bad_all = 1;
    for (int i = 0; bads[i]; i++) if (feed_both(bads[i], &r, NULL) != ORB_REACH_P_BAD) { bad_all = 0; printf("     not refused: %s\n", bads[i]); }
    CK(bad_all, "answer: not HTTP/1.x, broken or two lengths, other encodings, broken chunks are refused");
    char big[2200];
    int k = snprintf(big, sizeof big, "HTTP/1.1 200 OK\r\nContent-Length: 1500\r\n\r\n");
    memset(big + k, 'a', 1500); big[k + 1500] = 0;
    CK(feed_both(big, &r, NULL) == ORB_REACH_P_DONE && r.body_n == ORB_REACH_BODY_MAX && r.body_over && r.body_total == 1500 &&
       r.body[ORB_REACH_BODY_MAX] == 0, "answer: a long body is read whole, kept to 512 B, said over");
    char longhdr[1200];
    k = snprintf(longhdr, sizeof longhdr, "HTTP/1.1 204 x\r\nX-Long: ");
    memset(longhdr + k, 'b', 900); k += 900;
    snprintf(longhdr + k, sizeof longhdr - (size_t)k, "\r\n\r\n");
    CK(feed_both(longhdr, &r, NULL) == ORB_REACH_P_DONE && r.status == 204, "answer: a header longer than the line is cut, not fatal");

    /* ---- the verdict ---- */
    orb_reach_verdict_t v;
    orb_reach_core_judge(204, "", 0, 0, 0, &v);
    CK(v.act == ORB_REACH_A_AGAIN, "verdict: 204 asks again at once");
    const char *w = "{\"work\":true,\"reason\":\"bench\",\"ms\":812}";
    orb_reach_core_judge(200, w, strlen(w), 0, 0, &v);
    CK(v.act == ORB_REACH_A_WORK && !strcmp(v.reason, "bench") && v.site_ms == 812, "verdict: a wake, its reason, the site's ms");
    w = "{\"work\":true}";
    orb_reach_core_judge(200, w, strlen(w), 0, 0, &v);
    CK(v.act == ORB_REACH_A_WORK && v.reason[0] == 0 && v.site_ms == -1, "verdict: a wake with nothing else");
    w = "{\"work\":true,\"reason\":\"Bad Reason\"}";
    orb_reach_core_judge(200, w, strlen(w), 0, 0, &v);
    CK(v.act == ORB_REACH_A_WORK && v.reason[0] == 0, "verdict: a reason outside the grammar is dropped, the wake stands");
    w = "{\"wait\":false,\"why\":\"switched_off\"}";
    orb_reach_core_judge(200, w, strlen(w), 0, 0, &v);
    CK(v.act == ORB_REACH_A_STOP, "verdict: {wait:false} stops (the 2b answer)");
    const char *bad200[] = { "", "[]", "{\"work\":false}", "{\"work\":\"yes\"}", "{\"work\":true", "nope", "{\"x\":{\"work\":true}}", NULL };
    int b2 = 1;
    for (int i = 0; bad200[i]; i++) { orb_reach_core_judge(200, bad200[i], strlen(bad200[i]), 0, 0, &v); if (v.act != ORB_REACH_A_ERROR) { b2 = 0; printf("     not an error: %s\n", bad200[i]); } }
    CK(b2, "verdict: a 200 that is not a wake is a failure, backed off");
    orb_reach_core_judge(404, "{}", 2, 0, 0, &v);
    CK(v.act == ORB_REACH_A_STOP, "verdict: 404 stops (the door is off, or this orb's switch)");
    orb_reach_core_judge(401, "{}", 2, 0, 0, &v);
    CK(v.act == ORB_REACH_A_UNLINKED, "verdict: 401 stops; the studio task deals with the link");
    orb_reach_core_judge(409, "{}", 2, 30, 0, &v);
    CK(v.act == ORB_REACH_A_LATER && v.wait_ms == 30000, "verdict: 409 waits its Retry-After");
    orb_reach_core_judge(409, "{}", 2, 0, 2000, &v);
    CK(v.act == ORB_REACH_A_LATER && v.wait_ms == 36000, "verdict: 409 without one waits 30 s + up to 20 %");
    orb_reach_core_judge(503, "{}", 2, 120, 0, &v);
    CK(v.act == ORB_REACH_A_LATER && v.wait_ms == 120000, "verdict: 503 (full, busy, maintenance) waits its Retry-After");
    orb_reach_core_judge(429, "{}", 2, 9000, 0, &v);
    CK(v.act == ORB_REACH_A_LATER && v.wait_ms == 300000, "verdict: a Retry-After past 300 s is capped");
    orb_reach_core_judge(429, "{}", 2, 0, 0, &v);
    CK(v.act == ORB_REACH_A_LATER && v.wait_ms == 15000, "verdict: 429 without one waits 15 s");
    int other = 1;
    const int st[] = { 0, 301, 400, 500, 502, 418 };
    for (int i = 0; i < 6; i++) { orb_reach_core_judge(st[i], "", 0, 0, 0, &v); if (v.act != ORB_REACH_A_ERROR) other = 0; }
    CK(other, "verdict: anything else is a failure");
    CK(orb_reach_core_backoff_ms(1, 0) == 30000 && orb_reach_core_backoff_ms(2, 0) == 60000 &&
       orb_reach_core_backoff_ms(50, 0) == 60000 && orb_reach_core_backoff_ms(1, 2000) == 36000 &&
       orb_reach_core_backoff_ms(2, 4000) == 60000 + 12000 * (4000 % 2001) / 2000,
       "back-off: 30 s, then 60 s steady, + 0-20 % jitter");

    /* ---- the bench's lines ---- */
    orb_reach_stats_t s;
    memset(&s, 0, sizeof s);
    s.up_s = 3600; s.on = true; s.site = true; s.reach = true; s.state = "hold"; s.int_free = 10432;
    s.int_min = 3312; s.int_win_min = 9800; s.int_largest = 4096; s.psram_free = 6123456; s.waits = 70;
    s.answers = 69; s.wakes = 6; s.works = 6; s.conns = 2; s.fps_x10 = 298; s.last_site_ms = 12; s.last_work_ms = 340;
    char line[400];
    n = orb_reach_core_line(line, sizeof line, &s);
    CK(n > 0 && !strcmp(line, "WAKE1 up=3600 on=1 site=1 reach=1 st=hold held_by=0 int=10432 int_min=3312 int_win_min=9800 "
                               "largest=4096 psram=6123456 waits=70 rt=69 wakes=6 works=6 conns=2 skips=0 errs=0 closes=0 "
                               "fps=29.8 site_ms=12 work_ms=340"), "line: the minute line, every counter, key=value");
    CK(!strchr(line, '\n'), "line: one line");
    n = orb_reach_core_line(line, 20, &s);
    CK(n == 19 && strlen(line) == 19, "line: cut to the buffer, never past it");
    n = orb_reach_core_event(line, sizeof line, "bench", 12, 340, 204);
    CK(!strcmp(line, "WAKE1 ev=wake reason=bench site_ms=12 work_ms=340 work=204"), "line: one wake's line");
    orb_reach_core_event(line, sizeof line, "", -1, -1, 0);
    CK(!strcmp(line, "WAKE1 ev=wake reason=- site_ms=-1 work_ms=-1 work=0"), "line: a wake with nothing known");
    char js[512];
    n = orb_reach_core_json(js, sizeof js, &s);
    CK(n > 0 && !strncmp(js, "\"wake\":{\"on\":true,", 18) && js[n - 1] == '}' && strstr(js, "\"fpsX10\":298") &&
       strstr(js, "\"intMin\":3312"), "status: the same counters as one object");
    CK(orb_reach_core_json(js, 40, &s) == 0 && js[0] == 0, "status: a buffer too small gives nothing, never half an object");

    printf("%d checks, %d failed\n", runs, fails);
    return fails ? 1 : 0;
}
"""


def build_and_run(core_src):
    with tempfile.TemporaryDirectory() as d:
        core = os.path.join(d, "orb_reach_core.c")
        with open(core, "w") as f:
            f.write(core_src)
        h = os.path.join(d, "harness.c")
        with open(h, "w") as f:
            f.write(HARNESS)
        exe = os.path.join(d, "t")
        cmd = ["gcc", "-std=c11", "-O1", "-g", "-Wall", "-Wextra", "-Werror", "-I", NET,
               "-I", os.path.join(ROOT, "main", "app"), core, JSON_C, h, "-o", exe]
        cc = subprocess.run(cmd, capture_output=True, text=True)
        if cc.returncode:
            return 2, cc.stderr
        r = subprocess.run([exe], capture_output=True, text=True, timeout=60)
        return r.returncode, r.stdout + r.stderr


def code_only(src):
    """The source without comments, so a lint reads what compiles."""
    src = re.sub(r"/\*[\s\S]*?\*/", "", src)
    return re.sub(r"//[^\n]*", "", src)


def fn_body(src, head):
    i = src.find(head + "\n{")
    if i < 0:
        return ""
    j = i + len(head) + 1
    depth = 0
    for k in range(j, len(src)):
        if src[k] == "{":
            depth += 1
        elif src[k] == "}":
            depth -= 1
            if depth == 0:
                return src[j:k + 1]
    return ""


def lints(files):
    out = []

    def ck(name, cond):
        out.append((name, bool(cond)))

    glue = code_only(files["main/net/orb_reach.c"])
    studio = code_only(files["main/net/orb_studio.c"])
    net = code_only(files["main/net/orb_net.c"])
    jobs = code_only(files["main/app/orb_jobs.c"])
    menu = code_only(files["main/menu/menu_view.c"])
    st_task = fn_body(studio, "static void studio_task(void *arg)")
    ck("task: the wait runs in the studio task's idle turn (no task of its own: no TCB in the internal pool)",
       "xTaskCreate" not in glue and "orb_reach_run(" in st_task and
       sum(code_only(t).count("orb_reach_run(") for f, t in files.items() if f != "main/net/orb_reach.c") == 1)
    ck("tls: the studio task opts into PSRAM TLS before its first turn", st_task.find("orb_tls_mem_psram_for_me();") > 0 and
       st_task.find("orb_tls_mem_psram_for_me();") < st_task.find("orb_reach_run("))
    ck("tls: the connection's contexts are PSRAM statics, not esp_tls_init's internal calloc",
       re.search(r"EXT_RAM_BSS_ATTR static conn_t s_c;", glue) and "esp_tls_init" not in glue and
       "esp_http_client_init" not in glue)
    ck("tls: the server's certificate is verified against the bundle",
       "MBEDTLS_SSL_VERIFY_REQUIRED" in glue and "esp_crt_bundle_attach(&s_c.conf)" in glue and
       "mbedtls_ssl_set_hostname(&s_c.ssl, host)" in glue)
    logs = re.findall(r"(?<![a-z])(?:ESP_LOG[EWID]|printf)\s*\(([^;]*)\);", glue)
    ck("token: no log or print names the link, the token, the auth header or the request",
       logs and not any(re.search(r"s_link|token|s_auth|s_req", a) for a in logs))
    ex = fn_body(glue, "static int send_req(const char *path, uint32_t limit_ms)")
    rd = fn_body(glue, "static int read_answer(int64_t until_us, bool yieldable)")
    ck("token: the request buffer is wiped right after it is sent",
       re.search(r"conn_write\(s_req, \(size_t\)rn\);\s*wipe\(s_req, sizeof s_req\);", ex))
    ck("token: closing wipes the link and the header", "wipe(&s_link, sizeof s_link);" in fn_body(glue, "static void conn_close(void)")
       and "wipe(s_auth, sizeof s_auth);" in fn_body(glue, "static void conn_close(void)"))
    ck("one at a time: a held channel ends the wait it is in (checked every tick)",
       "if (!want()) return X_HELD;" in rd and "s_held == 0" in fn_body(glue, "static bool want(void)"))
    hold = fn_body(glue, "void orb_reach_hold(uint32_t who)")
    ck("one at a time: a hold on the studio task itself closes the connection on the spot",
       re.search(r"if \(xTaskGetCurrentTaskHandle\(\) == s_runner\) \{[^}]*close_all\(\);", hold))
    ck("one at a time: a hold returns only once the connection is closed (or after the bound)",
       re.search(r"while \(s_open && now_us\(\) - t0 < WK_HOLD_WAIT_MS", hold))
    ck("one at a time: the connection counts as open from before the handshake",
       fn_body(glue, "static bool conn_open(void)").find("s_open = true;") <
       fn_body(glue, "static bool conn_open(void)").find("mbedtls_net_connect("))
    ck("room: a re-open needs the session's internal room, else a skip and 20 s",
       "bump(&s_st.skips);" in fn_body(glue, "static bool ensure_conn(void)") and "WK_MIN_LARGEST   1536" in files["main/net/orb_reach.c"])
    ck("studio: the session holds the channel before its first step and lets it go when it ends",
       re.search(r"if \(session_on\(\)\) \{\s*open = true;\s*(?:/\*.*?\*/\s*)?orb_reach_hold\(ORB_REACH_BY_STUDIO\);\s*(?:/\*.*?\*/\s*)?session_step\(\);"
                 r"[\s\S]*?if \(open\) \{\s*open = false;\s*session_close\(\);\s*orb_reach_release\(ORB_REACH_BY_STUDIO\);", st_task, re.S))
    ck("studio: a session stopped from the menu lets the channel go once the task sees it off",
       re.search(r"\n        session_close\(\);\s*(?:/\*.*?\*/\s*)?orb_reach_release\(ORB_REACH_BY_STUDIO\);\s*if \(s_checkin_at", st_task, re.S))
    ck("studio: the check-in and the seed order hold it too",
       re.search(r"orb_reach_hold\(ORB_REACH_BY_STUDIO\);\s*checkin\(\);", st_task) and
       re.search(r"orb_reach_hold\(ORB_REACH_BY_STUDIO\);\s*run_order\(\);", st_task))
    ck("studio: the session and check-in answers' wait reach the channel",
       "if (a == ORB_STUDIO_A_WORK) site_wait(s_upd.wait);" in fn_body(studio, "static void session_open(void)") and
       "if (ca == ORB_STUDIO_A_WORK) site_wait(s_cupd.wait);" in fn_body(studio, "static void checkin(void)"))
    ck("studio: the site's word is kept by the radio task, read at boot, handed to the channel's init",
       "nvs_put_u8(ST_KEY_WAKE, s_wake_site ? 1 : 0);" in fn_body(studio, "void orb_studio_nvs_on_radio(void)") and
       "orb_reach_init(s_hooks.leased, kick_task, s_wake_site);" in fn_body(studio, "void orb_studio_init(const orb_studio_hooks_t *hooks, bool setup_boot)"))
    ck("lan: the firmware door holds the channel around its body",
       re.search(r"orb_reach_hold\(ORB_REACH_BY_LAN\);[\s\S]*h_ota_body\(req\);[\s\S]*orb_reach_release\(ORB_REACH_BY_LAN\);",
                 fn_body(net, "static esp_err_t h_ota(httpd_req_t *req)")))
    ck("lan: the bulk lane (theme and app uploads) holds it from claim to release",
       "orb_reach_hold(ORB_REACH_BY_LAN);" in fn_body(net, "static bool bulk_claim(void)") and
       "orb_reach_release(ORB_REACH_BY_LAN);" in fn_body(net, "static void bulk_release(void)"))
    ck("jobs: every orb_jobs job runs with the channel held",
       re.search(r"orb_reach_hold\(ORB_REACH_BY_JOB\);\s*j\.fn\(j\.arglen \? j\.arg : NULL\);\s*orb_reach_release\(ORB_REACH_BY_JOB\);", jobs))
    ck("status: the full frame carries the wake object", "wake_json," in net and "orb_reach_core_json(wake_json" in net)
    ck("menu: the STUDIO MODE page's third row is the owner's switch",
       "orb_reach_set_reachable(!orb_reach_reachable());" in fn_body(menu, "static void act_studio(int row)"))
    return out


FILES = ["main/net/orb_reach.c", "main/net/orb_studio.c", "main/net/orb_net.c", "main/app/orb_jobs.c",
         "main/menu/menu_view.c"]

MUTATIONS = [
    ("core: Content-Length ignored", "core", "        r->left = (uint32_t)r->content_len;\n", "        r->left = 0;\n"),
    ("core: a CR in a header allowed", "core", "    for (; *s; s++) if (*s == '\\r' || *s == '\\n') return false;", "    (void)s;"),
    ("core: a 404 waits instead of stopping", "core", "    case 404: v->act = ORB_REACH_A_STOP; return;", "    case 404: v->act = ORB_REACH_A_AGAIN; return;"),
    ("core: no jitter cap", "core", "rnd % 2001u", "rnd % 9001u"),
    ("glue: the token logged", "main/net/orb_reach.c", 'ESP_LOGW(TAG, "connect to %s: -0x%04x", host, (unsigned)-rc);',
     'ESP_LOGW(TAG, "connect to %s: -0x%04x %s", host, (unsigned)-rc, s_auth);'),
    ("studio: no PSRAM opt-in", "main/net/orb_studio.c", "    orb_tls_mem_psram_for_me();                     /* this task's TLS", "    (void)0;                     /* this task's TLS"),
    ("glue: a hold from the studio task leaves the connection open", "main/net/orb_reach.c",
     "        if (s_open) { bump(&s_st.closes); close_all(); }\n        return;\n    }\n    if (had", "        return;\n    }\n    if (had"),
    ("studio: the check-in without the hold", "main/net/orb_studio.c", "            orb_reach_hold(ORB_REACH_BY_STUDIO);       /* SV 2a: and for the check-in", "            (void)0;       /* SV 2a: and for the check-in"),
    ("studio: a menu stop keeps the channel held", "main/net/orb_studio.c",
     "         * release above, so let the channel go here too (a release is idempotent) */\n        orb_reach_release(ORB_REACH_BY_STUDIO);",
     "         * release above, so let the channel go here too (a release is idempotent) */\n        (void)0;"),
    ("jobs: no hold", "main/app/orb_jobs.c", "        orb_reach_hold(ORB_REACH_BY_JOB);", "        (void)0;"),
]


def minute(up, **kw):
    d = dict(on=1, site=1, reach=1, st="hold", held_by=0, int=10400, int_min=3400, int_win_min=9800,
             largest=4096, psram=6000000, waits=up // 50, rt=up // 50, wakes=0, works=0, conns=1, skips=0,
             errs=0, closes=0, fps="29.8", site_ms=-1, work_ms=-1)
    d.update(kw)
    return "[2026-11-29 10:00:00] WAKE1 up=%d " % up + " ".join("%s=%s" % (k, v) for k, v in d.items())


def bench_checks():
    """tools/wake_bench.py, the owner's parser, over made-up logs: a pass, and each way to fail."""
    sys.path.insert(0, HERE)
    import wake_bench as wb
    out = []
    with tempfile.TemporaryDirectory() as d:
        def run(lines, base_lines=None):
            p = os.path.join(d, "run.log")
            with open(p, "w") as f:
                f.write("\n".join(lines) + "\n")
            args = [p]
            if base_lines is not None:
                b = os.path.join(d, "base.log")
                with open(b, "w") as f:
                    f.write("\n".join(base_lines) + "\n")
                args += ["--baseline", b]
            import io, contextlib
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
                rc = wb.main(args)
            return rc, buf.getvalue()
        base = ["ESP-ROM:esp32s3-20210327"] + [minute(60 * i, reach=0, on=0, st="off") for i in range(1, 30)]
        good = ["ESP-ROM:esp32s3-20210327", "noise I (123) wifi: connected"]
        good += [minute(60 * i) for i in range(1, 30)]
        good += ["WAKE1 ev=wake reason=bench site_ms=%d work_ms=300 work=204" % (20 + i) for i in range(20)]
        rc, txt = run(good, base)
        out.append(("bench parser: a good run passes every threshold", rc == 0 and "FAIL" not in txt and "p95=339" in txt))
        rc, txt = run(good + ["ESP-ROM:esp32s3-20210327"] + [minute(60)], base)
        out.append(("bench parser: a reset fails the run", rc == 1 and "FAIL no resets: 1 reset(s)" in txt))
        rc, txt = run(good[:5] + [minute(210, int_win_min=7000)] + good[5:], base)
        out.append(("bench parser: an idle minute under 8 KB fails", rc == 1 and "FAIL idle internal low" in txt))
        rc, txt = run(good[:5] + [minute(210, int_win_min=6000, held_by=1, st="held", closes=1)] + good[5:], base)
        out.append(("bench parser: a low while the channel is held is not idle", rc == 0))
        rc, txt = run(good[:5] + [minute(210, int_min=3000, held_by=1, st="held")] + good[5:], base)
        out.append(("bench parser: a download low under 3.3 KB fails", rc == 1 and "FAIL download low" in txt))
        rc, txt = run([l.replace("fps=29.8", "fps=27.0") for l in good], base)
        out.append(("bench parser: fps 9 % under the baseline fails", rc == 1 and "FAIL fps within 5 %" in txt))
        rc, txt = run(good)
        out.append(("bench parser: no baseline, no fps verdict", rc == 1 and "no baseline given" in txt))
        rc, txt = run(good + ["WAKE1 ev=wake reason=bench site_ms=10 work_ms=4000 work=200"] * 3, base)
        out.append(("bench parser: slow wakes fail the p95", rc == 1 and "FAIL wake p95" in txt))
        rc, _ = run(["nothing here"])
        out.append(("bench parser: a log with no WAKE1 line is rc 2", rc == 2))
    return out


def main():
    mutations = "--mutations" in sys.argv
    core_src = open(CORE).read()
    rc, out = build_and_run(core_src)
    print(out, end="")
    ok = rc == 0
    files = {f: open(P(f), encoding="utf-8").read() for f in FILES}
    for name, good in lints(files):
        print(("ok   " if good else "FAIL ") + "lint: " + name)
        ok = ok and good
    for name, good in bench_checks():
        print(("ok   " if good else "FAIL ") + name)
        ok = ok and good
    if mutations:
        for name, where, old, new in MUTATIONS:
            if where == "core":
                assert old in core_src, name
                rc2, _ = build_and_run(core_src.replace(old, new, 1))
                bit = rc2 != 0
            else:
                assert old in files[where], name
                mutated = dict(files)
                mutated[where] = files[where].replace(old, new, 1)
                bit = not all(g for _, g in lints(mutated))
            print(("ok   " if bit else "FAIL ") + "mutant caught: " + name)
            ok = ok and bit
    print("host_reach_test: " + ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
