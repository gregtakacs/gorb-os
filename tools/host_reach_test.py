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
  - the session and check-in answers' `wait` reach the channel; the owner's switch is a phone page row (v1.9.16; a menu row before).

Wake 2b, firmware step 1 (wake2b-design §2.1, §2.2): main/net/orb_studio_core.c, compiled verbatim
beside orb_claim_core.c, writes "reach":<true|false> after freeKb in the session and check-in bodies and the
check-in's "wake":"<reason>" echo (each read back by json.loads, under the site's 4096-byte cap at
every offset of the themes' cut); the 404's code word is read into the verdict; and the glue's
refusal word and echo (lifted verbatim from orb_reach.c) are kept, written and cleared as §2.2 says.

Run:  python3 tools/host_reach_test.py              (rc 0 = pass)
      python3 tools/host_reach_test.py --mutations  (also prove the checks bite)
"""
import json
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
STUDIO_CORE = os.path.join(NET, "orb_studio_core.c")
CLAIM_C = os.path.join(NET, "orb_claim_core.c")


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

    /* ---- wake 2b: the 404's word ---- */
    w = "{\"error\":\"not_covered\",\"message\":\"The plan does not cover this.\"}";
    orb_reach_core_judge(404, w, strlen(w), 0, 0, &v);
    CK(v.act == ORB_REACH_A_STOP && !strcmp(v.code, "not_covered"), "code: a 404 {error:not_covered} stops, code not_covered");
    w = "{\"code\":\"switched_off\"}";
    orb_reach_core_judge(404, w, strlen(w), 0, 0, &v);
    CK(v.act == ORB_REACH_A_STOP && !strcmp(v.code, "switched_off"), "code: a 404 {code:switched_off}");
    w = "{\"error\":\"not_found\",\"code\":\"paused\",\"x\":{\"code\":\"switched_off\"}}";
    orb_reach_core_judge(404, w, strlen(w), 0, 0, &v);
    CK(v.act == ORB_REACH_A_STOP && !strcmp(v.code, "paused"), "code: code wins over error, a nested code is not the refusal's");
    static char four_k[4097];
    memset(four_k, 'a', 4096); four_k[4096] = 0;
    orb_reach_core_judge(404, four_k, 4096, 0, 0, &v);
    CK(v.act == ORB_REACH_A_STOP && !strcmp(v.code, "not_found"), "code: 4 kB of a -> not_found");
    w = "{\"code\":null}";
    orb_reach_core_judge(404, w, strlen(w), 0, 0, &v);
    CK(v.act == ORB_REACH_A_STOP && !strcmp(v.code, "not_found"), "code: {code:null} -> not_found");
    w = "{\"code\":\"../../etc/passwd\"}";
    orb_reach_core_judge(404, w, strlen(w), 0, 0, &v);
    CK(v.act == ORB_REACH_A_STOP && !strcmp(v.code, "not_found"), "code: {code:../../etc/passwd} is outside the grammar -> not_found");
    orb_reach_core_judge(404, NULL, 0, 0, 0, &v);
    CK(v.act == ORB_REACH_A_STOP && !strcmp(v.code, "not_found"), "code: no body at all -> not_found");
    orb_reach_core_judge(404, "", 0, 0, 0, &v);
    CK(v.act == ORB_REACH_A_STOP && !strcmp(v.code, "not_found"), "code: an empty body -> not_found");
    w = "{\"code\":\"paused\",\"pad\":\"aaaa";
    orb_reach_core_judge(404, w, strlen(w), 0, 0, &v);
    CK(v.act == ORB_REACH_A_STOP && !strcmp(v.code, "not_found"), "code: a body cut short (too big, kept to 512 B) -> not_found");
    w = "{\"code\":\"\",\"error\":7}";
    orb_reach_core_judge(404, w, strlen(w), 0, 0, &v);
    CK(v.act == ORB_REACH_A_STOP && !strcmp(v.code, "not_found"), "code: an empty code, a number error -> not_found");
    w = "[\"not_covered\"]";
    orb_reach_core_judge(404, w, strlen(w), 0, 0, &v);
    CK(v.act == ORB_REACH_A_STOP && !strcmp(v.code, "not_found"), "code: not an object -> not_found");
    {
        char body[400];
        int k2 = snprintf(body, sizeof body, "{\"code\":\"");
        memset(body + k2, 'x', 300); k2 += 300;
        snprintf(body + k2, sizeof body - (size_t)k2, "\",\"error\":\"paused\"}");
        orb_reach_verdict_t vv;
        memset(&vv, 0x5a, sizeof vv);
        orb_reach_core_judge(404, body, strlen(body), 0, 0, &vv);
        int xs = 1;
        for (int i = 0; i < ORB_REACH_CODE_MAX; i++) if (vv.code[i] != 'x') xs = 0;
        CK(vv.act == ORB_REACH_A_STOP && xs && vv.code[ORB_REACH_CODE_MAX] == 0 && strlen(vv.code) == 23 &&
           vv.reason[0] == 0 && vv.site_ms == -1 && vv.wait_ms == 0,
           "code: a 300-char code fills to 23 chars and a NUL, the verdict's other fields untouched");
        k2 = snprintf(body, sizeof body, "{\"code\":\"");
        memset(body + k2, '.', 300); k2 += 300;   /* as long, and outside the grammar */
        snprintf(body + k2, sizeof body - (size_t)k2, "\",\"n\":{\"a\":[1]},\"error\":\"paused\"}");
        orb_reach_core_judge(404, body, strlen(body), 0, 0, &vv);
        CK(vv.act == ORB_REACH_A_STOP && !strcmp(vv.code, "paused"),
           "code: the fields after a 300-char code still parse (the error after it is read)");
    }
    orb_reach_core_judge(204, "{\"code\":\"paused\"}", 17, 0, 0, &v);
    CK(v.act == ORB_REACH_A_AGAIN && v.code[0] == 0, "code: only a 404 carries one (a 204 has none)");
    w = "{\"wait\":false,\"code\":\"paused\"}";
    orb_reach_core_judge(200, w, strlen(w), 0, 0, &v);
    CK(v.act == ORB_REACH_A_STOP && v.code[0] == 0, "code: a 200 {wait:false} stops without one");
    char cw[ORB_REACH_CODE_MAX + 1];
    CK(orb_reach_core_code("paused", 6, cw) && !strcmp(cw, "paused") && !orb_reach_core_code("Paused", 6, cw) && cw[0] == 0 &&
       !orb_reach_core_code("", 0, cw) && !orb_reach_core_code(NULL, 4, cw) && !orb_reach_core_code("a b", 3, cw) &&
       orb_reach_core_code("ab\0zz", 5, cw) && !strcmp(cw, "ab"), "code: the stored word's grammar (a-z 0-9 - _, cut at a NUL)");
    CK(orb_reach_core_why("switched_off") == ORB_REACH_WHY_SWITCHED_OFF && orb_reach_core_why("not_covered") == ORB_REACH_WHY_NOT_COVERED &&
       orb_reach_core_why("paused") == ORB_REACH_WHY_PAUSED && orb_reach_core_why("not_found") == ORB_REACH_WHY_NOT_FOUND &&
       orb_reach_core_why("gone_fishing") == ORB_REACH_WHY_OTHER && orb_reach_core_why("") == ORB_REACH_WHY_NONE &&
       orb_reach_core_why(NULL) == ORB_REACH_WHY_NONE, "code: the four words, another, and none");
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
    orb_reach_core_stop_event(line, sizeof line, "not_covered");
    CK(!strcmp(line, "WAKE1 ev=stop code=not_covered"), "line: a stop's line, WAKE1 ev=stop code=not_covered");
    orb_reach_core_stop_event(line, sizeof line, "");
    CK(!strcmp(line, "WAKE1 ev=stop code=not_found"), "line: a stop with no word says not_found");
    orb_reach_core_stop_event(line, sizeof line, "a b\nWAKE1 up=0");
    CK(!strcmp(line, "WAKE1 ev=stop code=not_found"), "line: a word outside the grammar never reaches the log");
    char js[512];
    n = orb_reach_core_json(js, sizeof js, &s);
    CK(n > 0 && !strncmp(js, "\"wake\":{\"on\":true,", 18) && js[n - 1] == '}' && strstr(js, "\"fpsX10\":298") &&
       strstr(js, "\"intMin\":3312"), "status: the same counters as one object");
    CK(orb_reach_core_json(js, 40, &s) == 0 && js[0] == 0, "status: a buffer too small gives nothing, never half an object");

    printf("%d checks, %d failed\n", runs, fails);
    return fails ? 1 : 0;
}
"""


# Wake 2b (wake2b-design §2.1, §2.2): the two delivery bodies (main/net/orb_studio_core.c, compiled
# verbatim beside main/net/orb_claim_core.c) carry the switch and the wake echo; the glue's refusal
# word and echo (lifted verbatim from main/net/orb_reach.c at @LIFTED@) keep and clear them. Every
# BODY line is read back by json.loads below.
GLUE_HARNESS = r"""
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "orb_reach.h"          /* the glue's own prototypes: plain C, no IDF include */
#include "orb_studio_core.h"

static int fails, runs;
#define CK(cond, name) do { runs++; if (!(cond)) { fails++; printf("FAIL %s\n", name); } else printf("ok   %s\n", name); } while (0)

static int s_mu = 1;
static void lock(void) {}
static void unlock(void) {}
static int posts;
static bool post(void) { posts++; return true; }
static bool (*s_post_nvs)(void) = post;
static char s_why[ORB_REACH_CODE_MAX + 1];
static volatile bool s_pend_why;
static char s_echo[ORB_REACH_REASON_MAX + 1];
/* wake 2b §2.4: the switch, the answer stamp and the clock the lifted display reads;
 * the reachable() one-liner is the module's own storage read, restated as it ships. */
static volatile bool s_reach = true;
static volatile int64_t s_ans_ms;
static volatile int64_t s_wait_ms;               /* W9: the wait in flight's send stamp */
#define WK_HELD_PROOF_MS @HELD_PROOF@
static volatile int64_t s_now_us = 600000000;   /* uptime: 10 min, in us */
static int64_t now_us(void) { return s_now_us; }
bool orb_reach_reachable(void) { return s_reach; }
static volatile bool g_claim_busy;                /* orb_claim_busy's answer, per check */
bool orb_claim_busy(void) { return g_claim_busy; } /* the seam: orb_claim.c is device-only */
@LIFTED@

static char out[8192];

static void body(const char *tag, int n)
{
    printf("BODY %s %d %s\n", tag, n, n < 0 ? "-" : out);
}

int main(void)
{
    (void)s_mu;
    static orb_studio_app_t apps[32];
    static char slug[32][40], ver[32][20];
    for (int i = 0; i < 32; i++) {
        snprintf(slug[i], sizeof slug[i], "app-%02d-%s", i, "abcdefghijklmnopqrstuvwxy");   /* 32 */
        snprintf(ver[i], sizeof ver[i], "v%d.%d.%d", 1000 + i, 9999, 9999);
        apps[i].slug = slug[i]; apps[i].version = ver[i]; apps[i].held = true;
    }
    static orb_studio_theme_t th[64];
    static char ids[64][70];
    static int32_t face[64];
    for (int i = 0; i < 64; i++) {
        snprintf(ids[i], sizeof ids[i], "clock-%s-%012d", "a-long-theme-name-to-fill-the-sixty-four-byte", i);   /* 64 */
        th[i].id = ids[i]; th[i].serial = 4294967295u; th[i].baked_s = 1700000000u + (uint32_t)i;
        face[i] = 86400;
    }
    orb_studio_holds_t h;
    memset(&h, 0, sizeof h);
    h.firmware = "v1.9.14+0a1b2c3"; h.apps = apps; h.n_apps = 32; h.themes = th; h.n_themes = 64;
    h.free_kb = 0xffffffffu; h.lan_ip = "192.168.100.200"; h.fetch = true;
    const orb_studio_telemetry_t t = { true, 4294967295u, 9999, "brownout", 999999 };

    /* ---- the bodies at the site's cap ---- */
    h.reach = ORB_STUDIO_REACH_ON;
    body("session-on-max", orb_studio_core_session_body(out, 4096, &h, true));
    h.reach = ORB_STUDIO_REACH_OFF;
    body("session-off-max", orb_studio_core_session_body(out, 4096, &h, false));
    h.wake = "send_theme";
    body("session-wake-max", orb_studio_core_session_body(out, 4096, &h, false));
    h.reach = ORB_STUDIO_REACH_ON;
    h.wake = "abcdefghijklmnopqrstuvwxyz012345";       /* 32: the longest reason */
    body("checkin-on-max", orb_studio_core_checkin_body(out, 4096, &h, &t));
    h.face_s = face;
    body("checkin-face-on-max", orb_studio_core_checkin_body(out, 4096, &h, &t));
    h.reach = ORB_STUDIO_REACH_OFF;
    body("checkin-face-off-max", orb_studio_core_checkin_body(out, 4096, &h, &t));
    h.face_s = NULL;
    body("checkin-off-max", orb_studio_core_checkin_body(out, 4096, &h, &t));
    /* The same three bodies with the firmware string 0-99 bytes longer: the last theme that fits
     * lands at every offset, so the room the themes leave for the tail is tested at its tightest. */
    static char fw[160];
    for (int k = 0; k < 100; k++) {
        char tag[40];
        snprintf(fw, sizeof fw, "v1.9.14+%.*s", k, "0123456789012345678901234567890123456789012345678901234567890123456789012345678901234567890123456789");
        h.firmware = fw;
        h.reach = ORB_STUDIO_REACH_ON;
        h.face_s = NULL;
        snprintf(tag, sizeof tag, "sweep-session-%d", k);
        body(tag, orb_studio_core_session_body(out, 4096, &h, true));
        snprintf(tag, sizeof tag, "sweep-checkin-%d", k);
        body(tag, orb_studio_core_checkin_body(out, 4096, &h, &t));
        h.face_s = face;
        snprintf(tag, sizeof tag, "sweep-face-%d", k);
        body(tag, orb_studio_core_checkin_body(out, 4096, &h, &t));
        /* v1.9.16: "reach":false is the longest the switch writes (14 bytes with its comma) */
        h.reach = ORB_STUDIO_REACH_OFF;
        h.face_s = NULL;
        snprintf(tag, sizeof tag, "sweep-soff-%d", k);
        body(tag, orb_studio_core_session_body(out, 4096, &h, false));
        snprintf(tag, sizeof tag, "sweep-coff-%d", k);
        body(tag, orb_studio_core_checkin_body(out, 4096, &h, &t));
        h.face_s = face;
        snprintf(tag, sizeof tag, "sweep-foff-%d", k);
        body(tag, orb_studio_core_checkin_body(out, 4096, &h, &t));
    }
    h.face_s = NULL;

    /* ---- small bodies: the keys in order ---- */
    orb_studio_holds_t s1;
    memset(&s1, 0, sizeof s1);
    s1.firmware = "v1.9.14"; s1.apps = apps; s1.n_apps = 1; s1.n_themes = -1; s1.free_kb = 2048;
    body("session-unsaid", orb_studio_core_session_body(out, sizeof out, &s1, false));
    s1.reach = ORB_STUDIO_REACH_ON;
    body("session-on", orb_studio_core_session_body(out, sizeof out, &s1, false));
    s1.reach = ORB_STUDIO_REACH_OFF;
    body("session-off", orb_studio_core_session_body(out, sizeof out, &s1, false));
    s1.reach = 7;
    body("session-bad-reach", orb_studio_core_session_body(out, sizeof out, &s1, false));
    const orb_studio_telemetry_t off = { false, 0, 0, NULL, 0 };
    s1.reach = ORB_STUDIO_REACH_OFF;
    body("checkin-off", orb_studio_core_checkin_body(out, sizeof out, &s1, &off));
    s1.reach = ORB_STUDIO_REACH_ON;
    const char *bad_wakes[] = { "", "Send_Theme", "send theme", "abcdefghijklmnopqrstuvwxyz0123456", "a\"b", NULL };
    for (int i = 0; bad_wakes[i]; i++) {
        char tag[32];
        snprintf(tag, sizeof tag, "checkin-bad-wake-%d", i);
        s1.wake = bad_wakes[i];
        body(tag, orb_studio_core_checkin_body(out, sizeof out, &s1, &off));
    }
    s1.wake = NULL;

    /* ---- the echo: once, then never again ---- */
    char echo[ORB_REACH_REASON_MAX + 1];
    s1.wake = orb_reach_wake_echo(echo, sizeof echo) ? echo : NULL;
    body("echo-none", orb_studio_core_checkin_body(out, sizeof out, &s1, &off));
    snprintf(s_echo, sizeof s_echo, "%s", "send_theme");   /* take_wake: a wake obeyed */
    s1.wake = orb_reach_wake_echo(echo, sizeof echo) ? echo : NULL;
    body("echo-session", orb_studio_core_session_body(out, sizeof out, &s1, false));
    body("echo-first", orb_studio_core_checkin_body(out, sizeof out, &s1, &off));
    orb_reach_wake_echo_sent(s1.wake);                     /* the check-in's answer read it */
    s1.wake = orb_reach_wake_echo(echo, sizeof echo) ? echo : NULL;
    body("echo-after", orb_studio_core_checkin_body(out, sizeof out, &s1, &off));
    snprintf(s_echo, sizeof s_echo, "%s", "send_work");
    s1.wake = orb_reach_wake_echo(echo, sizeof echo) ? echo : NULL;
    snprintf(s_echo, sizeof s_echo, "%s", "manual");        /* a newer wake while that one rode */
    orb_reach_wake_echo_sent(s1.wake);
    CK(orb_reach_wake_echo(echo, sizeof echo) && !strcmp(echo, "manual"), "echo: a newer wake is not cleared by the older one's check-in");
    orb_reach_wake_echo_sent(NULL);
    CK(orb_reach_wake_echo(echo, sizeof echo), "echo: a check-in that carried none clears nothing");

    /* ---- the refusal word: kept, written once, cleared by a 204 or a wake ---- */
    orb_reach_verdict_t v;
    char word[ORB_REACH_CODE_MAX + 1];
    CK(orb_reach_reported() == ORB_REACH_WHY_NONE && !orb_reach_reported_word(word, sizeof word) && word[0] == 0,
       "reported: none on a first boot with nothing stored");
    const char *nc = "{\"error\":\"not_covered\",\"message\":\"...\"}";
    orb_reach_core_judge(404, nc, strlen(nc), 0, 0, &v);
    set_why(v.code);
    CK(orb_reach_reported() == ORB_REACH_WHY_NOT_COVERED && orb_reach_reported_word(word, sizeof word) &&
       !strcmp(word, "not_covered") && s_pend_why && posts == 1, "reported: a 404's not_covered, owed to NVS once");
    s_pend_why = false;
    set_why(v.code);
    CK(!s_pend_why && posts == 1, "reported: the same word again writes nothing");
    char small[4];
    CK(orb_reach_reported_word(small, sizeof small) && !strcmp(small, "not"), "reported: a short buffer is cut, never overrun");
    orb_reach_core_judge(204, "", 0, 0, 0, &v);
    set_why("");
    CK(orb_reach_reported() == ORB_REACH_WHY_NONE && s_pend_why && posts == 2, "reported: a 204 clears the code (and the clear is written)");
    orb_reach_core_judge(404, NULL, 0, 0, 0, &v);
    set_why(v.code);
    CK(orb_reach_reported() == ORB_REACH_WHY_NOT_FOUND, "reported: a 404 with no body is not_found");

    /* ---- wake 2b §2.4: the word on the row, the whole table on passed-in values ---- */
    const int64_t T = 600000;   /* now, ms: the fake clock's 10 min */
    CK(orb_reach_display(true, ORB_REACH_WHY_NOT_COVERED, T - 1000, true, T) == ORB_REACH_DISPLAY_NOCOVER,
       "display: notcovered outranks a fresh poll and a pending claim");
    CK(orb_reach_display(false, ORB_REACH_WHY_NOT_COVERED, 0, false, T) == ORB_REACH_DISPLAY_NOCOVER,
       "display: notcovered stands even with the dial's switch off (it is the site's standing word)");
    CK(orb_reach_display(false, ORB_REACH_WHY_NONE, T - 1000, true, T) == ORB_REACH_DISPLAY_OFF,
       "display: the switch off says off, fresh poll and pending claim be damned");
    CK(orb_reach_display(false, ORB_REACH_WHY_SWITCHED_OFF, 0, false, T) == ORB_REACH_DISPLAY_OFF,
       "display: the site's switched_off says off");
    CK(orb_reach_display(true, ORB_REACH_WHY_SWITCHED_OFF, T - 1000, false, T) == ORB_REACH_DISPLAY_OFF,
       "display: a site that still hears off shows off, not the fresh poll");
    CK(orb_reach_display(true, ORB_REACH_WHY_PAUSED, T - 1000, true, T) == ORB_REACH_DISPLAY_ASLEEP,
       "display: paused is asleep even beside a fresh poll and a pending claim");
    CK(orb_reach_display(true, ORB_REACH_WHY_NOT_FOUND, T - 1000, false, T) == ORB_REACH_DISPLAY_ASLEEP,
       "display: a 404 with no word is asleep");
    CK(orb_reach_display(true, ORB_REACH_WHY_OTHER, T - 1000, false, T) == ORB_REACH_DISPLAY_ASLEEP,
       "display: a word this dial doesn't know is asleep");
    CK(orb_reach_display(true, ORB_REACH_WHY_NONE, 0, true, T) == ORB_REACH_DISPLAY_NOW,
       "display: a pending claim answers now, never-polled or not");
    CK(orb_reach_display(true, ORB_REACH_WHY_NONE, T - 120000, false, T) == ORB_REACH_DISPLAY_NOW,
       "display: an answer 120 s old is fresh to the boundary");
    CK(orb_reach_display(true, ORB_REACH_WHY_NONE, T - 120001, false, T) == ORB_REACH_DISPLAY_ASLEEP,
       "display: one ms past the window, asleep");
    CK(orb_reach_display(true, ORB_REACH_WHY_NONE, 0, false, T) == ORB_REACH_DISPLAY_ASLEEP,
       "display: an orb that never heard an answer says asleep");
    /* The wiring: the same table through the module's own state. */
    s_reach = true; set_why(""); s_ans_ms = 0;
    CK(orb_reach_display_state() == ORB_REACH_DISPLAY_ASLEEP,
       "display: the factory orb (switch on, never polled, empty code) sleeps on the row");
    s_ans_ms = T - 60000;
    CK(orb_reach_display_state() == ORB_REACH_DISPLAY_NOW, "display: a wait answer a minute old reads now");
    s_ans_ms = T - 121000;
    g_claim_busy = true;
    CK(orb_reach_display_state() == ORB_REACH_DISPLAY_NOW, "display: a pending claim answers now through the wiring too");
    g_claim_busy = false;
    CK(orb_reach_display_state() == ORB_REACH_DISPLAY_ASLEEP, "display: two missed cycles and the row sleeps");
    /* v1.9.16d W9/F7 (contract 3): only a held or answered wait is "now" */
    CK(answer_stamp(ORB_REACH_A_AGAIN, T) == T && answer_stamp(ORB_REACH_A_WORK, T) == T,
       "W9: a 204 ask-again and a wake stamp the row fresh");
    CK(answer_stamp(ORB_REACH_A_LATER, T) == 0 && answer_stamp(ORB_REACH_A_STOP, T) == 0 &&
       answer_stamp(ORB_REACH_A_UNLINKED, T) == 0 && answer_stamp(ORB_REACH_A_ERROR, T) == 0,
       "W9: a 503/429/409 later, a stop, a 401 and a broken answer clear the stamp");
    s_ans_ms = answer_stamp(ORB_REACH_A_LATER, T);
    CK(orb_reach_display_state() == ORB_REACH_DISPLAY_ASLEEP,
       "W9: the site refusing every wait (st=later) reads asleep, not reachable now");
    s_wait_ms = T - 1000;
    CK(orb_reach_display_state() == ORB_REACH_DISPLAY_ASLEEP,
       "W9: a wait sent a second ago is not yet held (a refusal comes back at once)");
    s_wait_ms = T - WK_HELD_PROOF_MS;
    CK(orb_reach_display_state() == ORB_REACH_DISPLAY_NOW,
       "W9: a wait the site has held for the proof time reads now, before any answer");
    s_reach = false;
    CK(orb_reach_display_state() == ORB_REACH_DISPLAY_OFF, "W9: a held wait with the switch off still says off");
    s_reach = true; s_wait_ms = 0; s_ans_ms = 0;
    s_ans_ms = 0; set_why("not_covered");
    CK(orb_reach_display_state() == ORB_REACH_DISPLAY_NOCOVER, "display: the stored not_covered wears the nocover word");
    set_why("switched_off"); s_reach = false;
    CK(orb_reach_display_state() == ORB_REACH_DISPLAY_OFF, "display: the switch and the site in accord: off");
    set_why("paused"); s_reach = true;
    CK(orb_reach_display_state() == ORB_REACH_DISPLAY_ASLEEP, "display: a site that paused the channel sleeps the row");
    set_why("");

    printf("%d checks, %d failed\n", runs, fails);
    return fails ? 1 : 0;
}
"""

GLUE_LIFT = ["static void set_why(const char *code)", "int orb_reach_reported(void)",
             "bool orb_reach_reported_word(char *out, size_t cap)", "bool orb_reach_wake_echo(char *out, size_t cap)",
             "void orb_reach_wake_echo_sent(const char *word)",
             "orb_reach_display_t orb_reach_display(bool switch_on, int why, int64_t last_answer_ms,\n                                      bool claim_pending, int64_t now_ms)",
             "orb_reach_display_t orb_reach_display_state(void)",
             "static int64_t answer_stamp(int act, int64_t now_ms)"]


def glue_lift(glue_src):
    parts = []
    for head in GLUE_LIFT:
        b = fn_body(glue_src, head)
        if not b:
            return None, head
        parts.append(head + "\n" + b)
    return "\n\n".join(parts), None


def build_and_run_glue(core_src, studio_src, glue_src):
    lifted, missing = glue_lift(glue_src)
    if lifted is None:
        return 2, "the lift lost %s\n" % missing
    with tempfile.TemporaryDirectory() as d:
        core = os.path.join(d, "orb_reach_core.c")
        studio = os.path.join(d, "orb_studio_core.c")
        with open(core, "w") as f:
            f.write(core_src)
        with open(studio, "w") as f:
            f.write(studio_src)
        h = os.path.join(d, "glue.c")
        with open(h, "w") as f:
            hp = re.search(r"#define WK_HELD_PROOF_MS\s+(\d+)", glue_src)
            f.write(GLUE_HARNESS.replace("@LIFTED@", lifted).replace("@HELD_PROOF@", hp.group(1) if hp else "0"))
        exe = os.path.join(d, "g")
        cmd = ["gcc", "-std=c11", "-O1", "-g", "-Wall", "-Wextra", "-Werror", "-I", NET,
               "-I", os.path.join(ROOT, "main", "app"), core, studio, CLAIM_C, JSON_C, h, "-o", exe]
        cc = subprocess.run(cmd, capture_output=True, text=True)
        if cc.returncode:
            return 2, cc.stderr
        r = subprocess.run([exe], capture_output=True, text=True, timeout=60)
        return r.returncode, r.stdout + r.stderr


SITE_MAX = 4096   # the site's MAX_ORB_BODY_BYTES


def body_checks(out):
    """The BODY lines of GLUE_HARNESS, read back as the site reads them."""
    bodies = {}
    for ln in out.splitlines():
        if ln.startswith("BODY "):
            _, tag, n, txt = ln.split(" ", 3)
            bodies[tag] = (int(n), txt)
    res = []

    def ck(name, cond):
        res.append((name, bool(cond)))

    def j(tag):
        n, txt = bodies.get(tag, (-1, "-"))
        if n < 0 or n != len(txt.encode()):
            return None
        try:
            return json.loads(txt)
        except ValueError:
            return None

    for tag, reach in (("session-on-max", True), ("session-off-max", False), ("checkin-on-max", True),
                       ("checkin-face-on-max", True), ("checkin-face-off-max", False), ("checkin-off-max", False)):
        b = j(tag)
        n = bodies.get(tag, (-1, ""))[0]
        ck("bodies: %s is valid JSON under the site's %d-byte cap, \"reach\":%s after freeKb" % (tag, SITE_MAX, json.dumps(reach)),
           b is not None and 0 < n < SITE_MAX and b.get("reach") is reach and
           list(b).index("reach") == list(b).index("freeKb") + 1 and
           n > SITE_MAX - 200 and   # the themes were cut to fit: the cap itself was tested
           (len(b.get("themes", [])) >= 1 or len(b.get("holds", {}).get("themes", [])) >= 1))
    for tag in ("checkin-on-max", "checkin-face-on-max", "checkin-face-off-max", "checkin-off-max"):
        b = j(tag)
        ck("bodies: %s carries the longest wake word and its telemetry whole" % tag,
           b is not None and b.get("wake") == "abcdefghijklmnopqrstuvwxyz012345" and
           list(b)[-3:] == ["reach", "wake", "telemetry"] and b["telemetry"].get("heapMinKb") == 65535)
    sweep = [(k, kind) for k in range(100) for kind in ("session", "checkin", "face")]
    bad_sweep = []
    for k, kind in sweep:
        b = j("sweep-%s-%d" % (kind, k))
        n = bodies.get("sweep-%s-%d" % (kind, k), (-1, ""))[0]
        good = b is not None and 0 < n < SITE_MAX and b.get("reach") is True and (
            kind == "session" and list(b)[-2:] == ["reach", "ask"] or
            kind != "session" and b.get("wake") == "abcdefghijklmnopqrstuvwxyz012345" and list(b)[-1] == "telemetry")
        if not good:
            bad_sweep.append("%s-%d" % (kind, k))
    ck("bodies: at every offset of the themes' cut (300 bodies) both writers stay whole JSON under %d B with reach and wake"
       % SITE_MAX + ("" if not bad_sweep else "  (broke: %s)" % ", ".join(bad_sweep[:6])), not bad_sweep)
    bad_off = []
    for k in range(100):
        for kind in ("soff", "coff", "foff"):
            tag = "sweep-%s-%d" % (kind, k)
            b = j(tag)
            n = bodies.get(tag, (-1, ""))[0]
            if not (b is not None and 0 < n < SITE_MAX and b.get("reach") is False):
                bad_off.append(tag)
    ck("bodies: the same 300 offsets with the switch off (\"reach\":false, the longest it writes) stay whole"
       + ("" if not bad_off else "  (broke: %s)" % ", ".join(bad_off[:6])), not bad_off)
    b = j("session-wake-max")
    ck("bodies: the session never carries the wake echo", b is not None and "wake" not in b and b.get("reach") is False)
    b = j("session-unsaid")
    ck("bodies: a caller that says nothing sends no reach (the 2a body)", b is not None and
       list(b) == ["firmware", "apps", "freeKb", "ask"])
    b = j("session-on")
    ck("bodies: the session with the switch on: \"reach\":true (a JSON boolean, the site's contract)", b is not None and
       list(b) == ["firmware", "apps", "freeKb", "reach", "ask"] and b["reach"] is True)
    b = j("session-off")
    ck("bodies: the session with the switch off: \"reach\":false", b is not None and
       list(b) == ["firmware", "apps", "freeKb", "reach", "ask"] and b["reach"] is False)
    b = j("session-bad-reach")
    ck("bodies: a reach value that is neither says nothing", b is not None and "reach" not in b)
    b = j("checkin-off")
    ck("bodies: the check-in with the switch off: \"reach\":false, no wake", b is not None and
       list(b) == ["firmware", "apps", "freeKb", "reach", "telemetry"] and b["reach"] is False)
    bad = [j("checkin-bad-wake-%d" % i) for i in range(5)]
    ck("bodies: a wake word that is empty, upper, spaced, 33 long or quoted is left out",
       all(x is not None and "wake" not in x and x.get("reach") is True for x in bad))
    ck("echo: no wake obeyed, no wake key", j("echo-none") is not None and "wake" not in j("echo-none"))
    b = j("echo-first")
    ck("echo: the check-in after a wake carries it once", b is not None and b.get("wake") == "send_theme" and
       list(b) == ["firmware", "apps", "freeKb", "reach", "wake", "telemetry"])
    ck("echo: the session beside it does not carry it (nor clear it)",
       j("echo-session") is not None and "wake" not in j("echo-session"))
    ck("echo: the check-in after that has no wake key at all", j("echo-after") is not None and "wake" not in j("echo-after"))
    return res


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
       re.search(r"\n        session_close\(\);\s*(?:/\*.*?\*/\s*)?orb_reach_release\(ORB_REACH_BY_STUDIO\);\s*"
                 r"(?:licence_restart_due\(\);\s*(?:/\*.*?\*/\s*)?)?if \(s_checkin_at", st_task, re.S))  # M1f's restart may sit between
    ck("studio: the check-in and the seed order hold it too",
       re.search(r"orb_reach_hold\(ORB_REACH_BY_STUDIO\);\s*checkin\(\);", st_task) and
       re.search(r"orb_reach_hold\(ORB_REACH_BY_STUDIO\);\s*run_order\(\);", st_task))
    ck("studio: the session and check-in answers' wait reach the channel",
       "if (a == ORB_STUDIO_A_WORK) site_wait(s_upd.wait);" in fn_body(studio, "static void session_open(void)") and
       "if (ca == ORB_STUDIO_A_WORK) site_wait(s_cupd.wait);" in fn_body(studio, "static void checkin(void)"))
    ck("studio: the site's word is kept by the radio task, read at boot, handed to the channel's init",
       "nvs_put_u8(ST_KEY_WAKE, s_wake_site ? 1 : 0);" in fn_body(studio, "void orb_studio_nvs_on_radio(void)") and
       "orb_reach_init(s_hooks.leased, kick_task, s_wake_site, s_hooks.post_nvs);" in fn_body(studio, "void orb_studio_init(const orb_studio_hooks_t *hooks, bool setup_boot)"))
    ck("lan: the firmware door holds the channel around its body",
       re.search(r"orb_reach_hold\(ORB_REACH_BY_LAN\);[\s\S]*h_ota_body\(req\);[\s\S]*orb_reach_release\(ORB_REACH_BY_LAN\);",
                 fn_body(net, "static esp_err_t h_ota(httpd_req_t *req)")))
    ck("lan: the bulk lane (theme and app uploads) holds it from claim to release",
       "orb_reach_hold(ORB_REACH_BY_LAN);" in fn_body(net, "static bool bulk_claim(void)") and
       "orb_reach_release(ORB_REACH_BY_LAN);" in fn_body(net, "static void bulk_release(void)"))
    ck("jobs: every orb_jobs job runs with the channel held",
       re.search(r"orb_reach_hold\(ORB_REACH_BY_JOB\);\s*j\.fn\(j\.arglen \? j\.arg : NULL\);\s*orb_reach_release\(ORB_REACH_BY_JOB\);", jobs))
    ck("status: the full frame carries the wake object", "wake_json," in net and "orb_reach_core_json(wake_json" in net)
    # v1.9.16 (owner 2026-12-01): the owner's switch left the dial's STUDIO MODE page for the
    # phone page's Orb Studio section, through POST /api/v1/studio's "reach".
    ck("page: the owner's switch is the studio door's reach key",
       "orb_reach_set_reachable(rc == 1);" in fn_body(net, "static esp_err_t h_studio_post(httpd_req_t *req)")
       and "if (has_rc) {" in fn_body(net, "static esp_err_t h_studio_post(httpd_req_t *req)")
       and "orb_reach" not in menu)
    ck("wake 2b: the door wears the module's one decision, and every whole answer restamps the freshness",
       "studio_reach_word(orb_reach_display_state())" in fn_body(net, "static esp_err_t studio_reply(httpd_req_t *req)") and
       "s_ans_ms = answer_stamp(v.act, now_us() / 1000);" in fn_body(glue, "static void on_answer(void)"))
    # v1.9.16d W9/F7 (contract 3): "now" only while a wait is held or was answered within 120 s.
    # The bench read "on - reachable now" while the site 503'd every wait: any answer stamped it.
    ck("W9: a sent wait is marked, every close and answer unmarks it",
       "s_wait_ms = now_us() / 1000;" in fn_body(glue, "void orb_reach_run(uint32_t max_ms)") and
       "s_wait_ms = 0;" in fn_body(glue, "static void close_all(void)") and
       "s_wait_ms = 0;" in fn_body(glue, "static void on_answer(void)"))
    ck("W9: a failure, the site's do-not-wait and the switch going off clear the stamp",
       "s_ans_ms = 0;" in fn_body(glue, "static void fail_once(const char *what)") and
       "else s_ans_ms = 0;" in fn_body(glue, "void orb_reach_site_says(bool wait)") and
       "if (!on) s_ans_ms = 0;" in fn_body(glue, "void orb_reach_set_reachable(bool on)"))

    # ---- wake 2b (wake2b-design §2.1, §2.2) ----
    for name in ("main/net/orb_reach_core.c", "main/net/orb_studio_core.c"):
        c = code_only(files[name])
        ck("pure: %s stays free of ESP, FreeRTOS and NVS (the switch arrives as an argument)" % name,
           not re.search(r"\besp_|\bnvs_|freertos|xTask|orb_reach_reachable", c))
    ck("budget: the answer kept stays ORB_REACH_BODY_MAX 512, the code 23 + NUL",
       re.search(r"#define ORB_REACH_BODY_MAX\s+512\b", files["main/net/orb_reach_core.h"]) and
       re.search(r"#define ORB_REACH_CODE_MAX\s+23\b", files["main/net/orb_reach_core.h"]))
    ck("budget: no new task for wake 2b", "xTaskCreate" not in glue)
    ck("switch: the owner's switch still defaults to on (SV37)",
       "static volatile bool s_reach = true;" in glue and "uint8_t v = 1;" in fn_body(glue, "void orb_reach_init(bool (*leased)(void), void (*kick)(void), bool site_wait, bool (*post_nvs)(void))"))
    ans = fn_body(glue, "static void on_answer(void)")
    ck("reported: a 204 and a wake clear the site's word",
       re.search(r"case ORB_REACH_A_AGAIN:\s*set_why\(\"\"\);", ans) and re.search(r"case ORB_REACH_A_WORK:\s*set_why\(\"\"\);\s*take_wake", ans))
    ck("reported: a 404's stop keeps its word and says WAKE1 ev=stop on the serial log",
       re.search(r"case ORB_REACH_A_STOP:\s*if \(s_resp\.status == 404\) \{\s*set_why\(v\.code\);\s*"
                 r"orb_reach_core_stop_event\(s_line, sizeof s_line, v\.code\);\s*printf\(\"%s\\n\", s_line\);", ans) and
       re.search(r"s_stopped = true;", ans))
    init = fn_body(glue, "void orb_reach_init(bool (*leased)(void), void (*kick)(void), bool site_wait, bool (*post_nvs)(void))")
    radio = fn_body(glue, "void orb_reach_nvs_on_radio(void)")
    ck("reported: the word is kept in NVS beside the switch (reachwhy), read back through the grammar at boot",
       '#define WK_KEY_WHY       "reachwhy"' in files["main/net/orb_reach.c"] and
       "nvs_get_str(h, WK_KEY_WHY, why, &len)" in init and "orb_reach_core_code(why, sizeof why, s_why)" in init and
       "s_post_nvs = post_nvs;" in init)
    ck("reported: the radio task writes it (internal stack), from a copy on its own stack, and erases it when cleared",
       "nvs_set_str(h, WK_KEY_WHY, w)" in radio and "nvs_erase_key(h, WK_KEY_WHY)" in radio and
       "orb_reach_nvs_on_radio();" in fn_body(studio, "void orb_studio_nvs_on_radio(void)") and
       "nvs_" not in fn_body(glue, "static void set_why(const char *code)"))
    wk = fn_body(glue, "static void take_wake(const orb_reach_verdict_t *v)")
    ck("echo: only a wake the orb obeyed (its work fetch answered) is echoed",
       -1 < wk.find('if (x != X_DONE) { fail_once("the work fetch after a wake failed"); return; }') <
       wk.find("if (v->reason[0]) {"))
    # The radio task writes the echo and the studio task reads and clears it: all three under s_mu.
    ck("echo: written, read and cleared under the module's lock (two tasks share it)",
       "lock();\n        snprintf(s_echo, sizeof s_echo, \"%s\", v->reason);\n        unlock();" in wk and
       all("lock();" in fn_body(glue, sig) and "unlock();" in fn_body(glue, sig) for sig in (
           "bool orb_reach_wake_echo(char *out, size_t cap)",
           "void orb_reach_wake_echo_sent(const char *word)")))
    hof = fn_body(studio, "static void holds_of(orb_studio_holds_t *h, bool themes)")
    ci = fn_body(studio, "static void checkin(void)")
    ck("studio: both bodies get the switch's real value (holds_of, which the session and the check-in gather with)",
       re.search(r"memset\(h, 0, sizeof \*h\);[\s\S]*h->reach = orb_reach_reachable\(\) \? ORB_STUDIO_REACH_ON : ORB_STUDIO_REACH_OFF;", hof) and
       re.search(r"holds_of\(&h, true\);[\s\S]{0,120}orb_studio_core_session_body\(s_body", studio) and
       -1 < ci.find("holds_of(&hd, true);") < ci.find("orb_studio_core_checkin_body("))
    ck("studio: the check-in carries the pending echo, and an answer the site read clears it (a session never does)",
       -1 < ci.find("if (orb_reach_wake_echo(echo, sizeof echo)) hd.wake = echo;") < ci.find("orb_studio_core_checkin_body(") <
       ci.find("if (v == ORB_STUDIO_V_ANSWER && hd.wake) orb_reach_wake_echo_sent(hd.wake);") and
       "orb_reach_wake_echo" not in fn_body(studio, "static void session_open(void)") and
       sum(code_only(t).count("orb_reach_wake_echo_sent(") for f, t in files.items() if f != "main/net/orb_reach.c") == 1)
    return out


FILES = ["main/net/orb_reach.c", "main/net/orb_studio.c", "main/net/orb_net.c", "main/app/orb_jobs.c",
         "main/menu/menu_view.c", "main/net/orb_reach_core.c", "main/net/orb_reach_core.h",
         "main/net/orb_studio_core.c"]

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
    # wake 2b: the reach field
    ("studio core: the switch off still says reach 1", "main/net/orb_studio_core.c",
     'else if (h->reach == ORB_STUDIO_REACH_OFF) put(w, ",\\"reach\\":false");', 'else if (h->reach == ORB_STUDIO_REACH_OFF) put(w, ",\\"reach\\":true");'),
    ("studio core: the reach cost of the old number (false is 14 bytes)", "main/net/orb_studio_core.c",
     "ORB_STUDIO_REACH_OFF) ? 14 : 0;", "ORB_STUDIO_REACH_OFF) ? 10 : 0;"),
    # v1.9.16 bench: the number the site refuses (400) instead of its boolean
    ("studio core: reach sent as a number again", "main/net/orb_studio_core.c",
     'if (h->reach == ORB_STUDIO_REACH_ON) put(w, ",\\"reach\\":true");', 'if (h->reach == ORB_STUDIO_REACH_ON) put(w, ",\\"reach\\":1");'),
    ("studio core: the session without reach", "main/net/orb_studio_core.c", "    put_reach(&w, h, false);", "    (void)0;"),
    ("studio core: the session carries the wake echo", "main/net/orb_studio_core.c", "    put_reach(&w, h, false);", "    put_reach(&w, h, true);"),
    ("studio core: the check-in without reach and wake", "main/net/orb_studio_core.c", "    put_reach(&w, h, true);", "    (void)0;"),
    ("studio core: the themes leave no room for reach and wake", "main/net/orb_studio_core.c",
     "put_themes(&w, h, 110 + reach_cost(h, true));", "put_themes(&w, h, 110);"),
    ("studio core: the session's themes leave no room for reach", "main/net/orb_studio_core.c",
     "put_themes(&w, h, 31 + reach_cost(h, false));", "put_themes(&w, h, 31);"),
    ("studio core: the face arm leaves no room for reach and wake", "main/net/orb_studio_core.c",
     "put_checkin_holds(&w, held, 112 + reach_cost(held, true));", "put_checkin_holds(&w, held, 112);"),
    ("studio core: any wake word goes", "main/net/orb_studio_core.c",
     "            !((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '-' || c == '_')) return false;", "            false) return false;"),
    ("studio: the switch not passed", "main/net/orb_studio.c",
     "    h->reach = orb_reach_reachable() ? ORB_STUDIO_REACH_ON : ORB_STUDIO_REACH_OFF;", "    h->reach = ORB_STUDIO_REACH_ON;"),
    ("glue: the switch defaults off", "main/net/orb_reach.c", "static volatile bool s_reach = true;", "static volatile bool s_reach = false;"),
    # wake 2b §2.4: the row's word
    ("glue: the display's precedence inverted (off before notcovered)", "main/net/orb_reach.c",
     "    if (why == ORB_REACH_WHY_NOT_COVERED) return ORB_REACH_DISPLAY_NOCOVER;\n    if (!switch_on || why == ORB_REACH_WHY_SWITCHED_OFF) return ORB_REACH_DISPLAY_OFF;",
     "    if (!switch_on || why == ORB_REACH_WHY_SWITCHED_OFF) return ORB_REACH_DISPLAY_OFF;\n    if (why == ORB_REACH_WHY_NOT_COVERED) return ORB_REACH_DISPLAY_NOCOVER;"),
    # v1.9.16d W9/F7: the row's "now" is a held or answered wait only
    ("glue: W9 any answer stamps the row fresh again", "main/net/orb_reach.c",
     "    return (act == ORB_REACH_A_AGAIN || act == ORB_REACH_A_WORK) ? now_ms : 0;", "    (void)act; return now_ms;"),
    ("glue: W9 a wait just sent reads held", "main/net/orb_reach.c",
     "now - sent >= WK_HELD_PROOF_MS", "now - sent >= 0"),
    ("glue: W9 a held wait never reads now", "main/net/orb_reach.c",
     "(sent > 0 && now - sent >= WK_HELD_PROOF_MS) ? now : s_ans_ms", "s_ans_ms"),
    ("glue: the display's fresh window stretched to an hour", "main/net/orb_reach.c",
     "now_ms - last_answer_ms <= 120000", "now_ms - last_answer_ms <= 3600000"),
    # wake 2b: the code read
    ("core: the 404's code not read", "core", "    if (status == 404) read_404(body, n, v);", "    (void)0;"),
    ("core: a code outside the grammar kept", "core",
     "        if (!((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '-' || c == '_')) {", "        if (0) {"),
    ("core: a long code not cut at 23", "core", "        if (k < ORB_REACH_CODE_MAX) out[k++] = c;",
     "        if (k < ORB_REACH_CODE_MAX + 1) out[k++] = c;"),
    ("core: a cut body's code believed", "core",
     "        if (r == ORB_JSON_ERROR || r == ORB_JSON_END) return;\n        if (r == ORB_JSON_OBJ_END && t.depth == 0) break;\n        if (r == ORB_JSON_OBJ || r == ORB_JSON_ARR) {\n            if (orb_json_skip(&j) == ORB_JSON_ERROR) return;\n            continue;\n        }\n        if (t.key_trunc || r != ORB_JSON_STR) continue;",
     "        if (r == ORB_JSON_ERROR || r == ORB_JSON_END) break;\n        if (r == ORB_JSON_OBJ_END && t.depth == 0) break;\n        if (r == ORB_JSON_OBJ || r == ORB_JSON_ARR) {\n            if (orb_json_skip(&j) == ORB_JSON_ERROR) return;\n            continue;\n        }\n        if (t.key_trunc || r != ORB_JSON_STR) continue;"),
    ("core: error wins over code", "core", "    if (code[0]) memcpy(v->code, code, sizeof v->code);\n    else if (err[0])",
     "    if (err[0]) memcpy(v->code, err, sizeof v->code);\n    else if (code[0]) memcpy(v->code, code, sizeof v->code);\n    else if (0)"),
    ("core: no default word", "core", '    snprintf(v->code, sizeof v->code, "%s", ORB_REACH_CODE_DEFAULT);\n    if (!body', "    if (!body"),
    ("core: the stop line prints a bad word", "core",
     '    if (!code || !orb_reach_core_code(code, strlen(code), w)) snprintf(w, sizeof w, "%s", ORB_REACH_CODE_DEFAULT);',
     '    snprintf(w, sizeof w, "%s", code && code[0] ? code : ORB_REACH_CODE_DEFAULT);'),
    ("glue: a 204 keeps the code", "main/net/orb_reach.c",
     '        set_why("");                                 /* wake 2b: the site holds this orb again */', "        (void)0;"),
    ("glue: a 404 forgets its code", "main/net/orb_reach.c", "            set_why(v.code);\n", "            (void)0;\n"),
    ("glue: the word written twice for nothing", "main/net/orb_reach.c",
     "    const bool changed = strcmp(s_why, code) != 0;", "    const bool changed = true;"),
    ("glue: the word not kept across a reboot", "main/net/orb_reach.c",
     "            (void)orb_reach_core_code(why, sizeof why, s_why);", "            (void)why;"),
    ("glue: the echo never cleared", "main/net/orb_reach.c",
     "    if (word && !strcmp(word, s_echo)) s_echo[0] = '\\0';", "    (void)word;"),
    ("glue: a newer echo cleared by an older check-in", "main/net/orb_reach.c",
     "    if (word && !strcmp(word, s_echo)) s_echo[0] = '\\0';", "    if (word) s_echo[0] = '\\0';"),
    ("glue: a failed wake echoed", "main/net/orb_reach.c",
     '    if (x != X_DONE) { fail_once("the work fetch after a wake failed"); return; }\n    if (v->reason[0]) snprintf(s_echo, sizeof s_echo, "%s", v->reason);   /* wake 2b: obeyed, echoed */',
     '    if (v->reason[0]) snprintf(s_echo, sizeof s_echo, "%s", v->reason);   /* wake 2b: obeyed, echoed */\n    if (x != X_DONE) { fail_once("the work fetch after a wake failed"); return; }'),
    ("studio: the echo kept after the check-in", "main/net/orb_studio.c",
     "    if (v == ORB_STUDIO_V_ANSWER && hd.wake) orb_reach_wake_echo_sent(hd.wake);", "    (void)0;"),
    ("studio: the word never written", "main/net/orb_studio.c", "    orb_reach_nvs_on_radio();", "    (void)0;"),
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


def suite(core_src, files, show):
    """The two C harnesses, the bodies read back and the lints: True when all of it is green."""
    rc, out = build_and_run(core_src)
    if show:
        print(out, end="")
    ok = rc == 0
    rc2, out2 = build_and_run_glue(core_src, files["main/net/orb_studio_core.c"], files["main/net/orb_reach.c"])
    if show:
        print("".join(l + "\n" for l in out2.splitlines() if not l.startswith("BODY ")), end="")
    ok = ok and rc2 == 0
    for name, good in body_checks(out2) + [("lint: " + n, g) for n, g in lints(files)]:
        if show:
            print(("ok   " if good else "FAIL ") + name)
        ok = ok and good
    return ok


def main():
    mutations = "--mutations" in sys.argv
    core_src = open(CORE).read()
    files = {f: open(P(f), encoding="utf-8").read() for f in FILES}
    ok = suite(core_src, files, True)
    for name, good in bench_checks():
        print(("ok   " if good else "FAIL ") + name)
        ok = ok and good
    if mutations:
        for name, where, old, new in MUTATIONS:
            if where == "core":
                assert old in core_src, name
                bit = not suite(core_src.replace(old, new, 1), files, False)
            else:
                assert old in files[where], name
                mutated = dict(files)
                mutated[where] = files[where].replace(old, new, 1)
                bit = not suite(core_src, mutated, False)
            print(("ok   " if bit else "FAIL ") + "mutant caught: " + name)
            ok = ok and bit
    print("host_reach_test: " + ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
