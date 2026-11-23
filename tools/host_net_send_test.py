#!/usr/bin/env python3
"""tools/host_net_send_test.py — a large download survives the radio's backpressure (Gold bench F34).

What the bench saw: a large original from the gallery (`orig`) failed now and then with
"Failed to fetch" while the orb logged `httpd_sock_err: error in send : 11` and
`uri handler execution failed`; a retry always worked. httpd's send_wait_timeout is 2 s
(§67.10), and net_send (main/net/orb_net.c, every session's send override) treated the
first window that took no byte as a gone peer: the stream ended mid-file. On a busy board
that window is as often the radio's TX buffers or the internal RAM coming back a beat late.
net_send now asks again on the same bytes, up to NET_SEND_STALL_WAITS more windows, while
the socket reports no error; a peer that has really stopped still ends there and its close
still resets it (abort-on-close, §67.10).

This compiles the SHIPPING net_send, lifted out of main/net/orb_net.c, on host gcc under
ASan/UBSan, beside a scripted socket (httpd_default_send, getsockopt and setsockopt shims)
and the two httpd layers above it as esp_http_server has them: httpd_send_all's loop over
one buffer and httpd_resp_send_chunk's chunk framing, driven by the gallery's own stream
shape (32 KB pieces of a 4 MiB file). The receiver re-assembles the chunked body.

  1 stalls-survive       4 MiB through partial writes and five stalled windows (three
                         single, one double): the body arrives whole and byte-identical,
                         abort-on-close never armed, no stall counted
  2 dead-peer            every send after 1 MiB takes nothing: the stream fails, net_send
                         asked exactly 1 + NET_SEND_STALL_WAITS times for the last slice,
                         abort-on-close armed once, one stall counted
  3 socket-error         a window that took nothing on a socket whose SO_ERROR is set:
                         no second ask, abort-on-close armed
  4 hard-fail            a send that fails outright (not a timeout) is returned as it came,
                         no wait, no abort-on-close from this layer

--mutations: no wait (1), unbounded waits (2), SO_ERROR ignored (3).
--root DIR: the pre-fix tree fails case 1.

Run:  python3 tools/host_net_send_test.py [--mutations] [--root DIR]
"""
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
NL = "\n"


def brace_fn(text, sig):
    i = text.index(sig)
    j = text.index("{", i)
    depth, k = 0, j
    while True:
        if text[k] == "{":
            depth += 1
        elif text[k] == "}":
            depth -= 1
            if depth == 0:
                return text[i:k + 1]
        k += 1


HARNESS_PRE = r"""
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>

typedef void *httpd_handle_t;
#define HTTPD_SOCK_ERR_FAIL    -1
#define HTTPD_SOCK_ERR_INVALID -2
#define HTTPD_SOCK_ERR_TIMEOUT -3
static const char *TAG = "orb_net";
#define ESP_LOGW(t, fmt, ...) (void)printf("W %s: " fmt "\n", t, ##__VA_ARGS__)

/* ---- the scripted socket -------------------------------------------------------------- */
enum { EV_TAKE, EV_STALL, EV_FAIL };
typedef struct { int kind; size_t n; } ev_t;
static ev_t   *g_script; static size_t g_nscript, g_at;
static size_t  g_take_default = 1436;       /* one MSS a call, after the script runs out */
static int     g_dead_after = -1;           /* >= 0: every call past this many bytes stalls */
static int     g_soerr;                     /* what SO_ERROR reads */
static int     g_linger_armed;
static size_t  g_calls, g_calls_on_slice;
static const char *g_last_buf; static size_t g_last_len;
static unsigned char *g_wire; static size_t g_wire_len, g_wire_cap;

int httpd_default_send(httpd_handle_t hd, int fd, const char *buf, size_t len, int flags)
{
    (void)hd; (void)fd; (void)flags;
    g_calls++;
    if (buf == g_last_buf && len == g_last_len) g_calls_on_slice++;
    else { g_last_buf = buf; g_last_len = len; g_calls_on_slice = 1; }
    ev_t e = { EV_TAKE, g_take_default };
    if (g_dead_after >= 0 && g_wire_len >= (size_t)g_dead_after) e.kind = EV_STALL;
    else if (g_at < g_nscript) e = g_script[g_at++];
    if (e.kind == EV_STALL) { errno = EAGAIN; return HTTPD_SOCK_ERR_TIMEOUT; }
    if (e.kind == EV_FAIL)  { errno = ECONNRESET; return HTTPD_SOCK_ERR_FAIL; }
    size_t n = e.n < len ? e.n : len;
    if (g_wire_len + n > g_wire_cap) {
        g_wire_cap = (g_wire_len + n) * 2;
        g_wire = realloc(g_wire, g_wire_cap);
    }
    memcpy(g_wire + g_wire_len, buf, n);
    g_wire_len += n;
    return (int)n;
}

static int host_getsockopt(int fd, int level, int name, void *val, socklen_t *len)
{
    (void)fd;
    if (level == SOL_SOCKET && name == SO_ERROR && *len >= sizeof(int)) {
        *(int *)val = g_soerr;
        return 0;
    }
    errno = ENOPROTOOPT;
    return -1;
}
static int host_setsockopt(int fd, int level, int name, const void *val, socklen_t len)
{
    (void)fd; (void)len;
    if (level == SOL_SOCKET && name == SO_LINGER) {
        const struct linger *l = val;
        if (l->l_onoff == 1 && l->l_linger == 0) g_linger_armed++;
    }
    return 0;
}
#define getsockopt host_getsockopt
#define setsockopt host_setsockopt
"""

HARNESS_POST = r"""
#ifndef NET_SEND_STALL_WAITS
#define NET_SEND_STALL_WAITS 0   /* the pre-fix tree: one window and done */
#endif

/* httpd_send_all, as esp_http_server's httpd_txrx.c has it: the send function over one
 * buffer until it is all gone, a negative answer ending it. */
static int send_all(const char *buf, size_t len)
{
    while (len > 0) {
        const int r = net_send(NULL, 7, buf, len, 0);
        if (r < 0) return r;
        buf += r; len -= (size_t)r;
    }
    return 0;
}
/* httpd_resp_send_chunk's framing: size line, data, CRLF. */
static int send_chunk(const char *buf, size_t len)
{
    char line[16];
    const int l = snprintf(line, sizeof line, "%zx\r\n", len);
    if (send_all(line, (size_t)l) < 0) return -1;
    if (len && send_all(buf, len) < 0) return -1;
    return send_all("\r\n", 2) < 0 ? -1 : 0;
}
/* The gallery's gal_stream_file shape: GAL_PIECE pieces, then the terminator. */
#define PIECE 32768
static int stream(const unsigned char *file, size_t size)
{
    for (size_t off = 0; off < size; off += PIECE) {
        const size_t n = size - off < PIECE ? size - off : PIECE;
        if (send_chunk((const char *)file + off, n) < 0) return -1;
    }
    return send_chunk(NULL, 0);
}
/* The receiver: undo the chunking. -1 when the wire is not one whole chunked body. */
static long dechunk(const unsigned char *w, size_t wl, unsigned char *out)
{
    size_t i = 0, o = 0;
    for (;;) {
        char *end;
        if (i >= wl) return -1;
        const unsigned long n = strtoul((const char *)w + i, &end, 16);
        const size_t hl = (size_t)((const unsigned char *)end - (w + i));
        if (hl == 0 || i + hl + 2 > wl || memcmp(w + i + hl, "\r\n", 2)) return -1;
        i += hl + 2;
        if (i + n + 2 > wl || memcmp(w + i + n, "\r\n", 2)) return -1;
        memcpy(out + o, w + i, n); o += n; i += n + 2;
        if (n == 0) return i == wl ? (long)o : -1;
    }
}

static int fails;
#define CHECK(c, id, ...) do { if (c) printf("PASS %s\n", id); \
    else { fails++; printf("FAIL %s: ", id); printf(__VA_ARGS__); printf("\n"); } } while (0)

static void reset(ev_t *script, size_t n)
{
    g_script = script; g_nscript = n; g_at = 0; g_dead_after = -1; g_soerr = 0;
    g_linger_armed = 0; g_calls = 0; g_calls_on_slice = 0; g_last_buf = NULL; g_last_len = 0;
    g_wire_len = 0; s_send_stalls = 0;
}

int main(void)
{
    const size_t SIZE = 4u << 20;
    unsigned char *file = malloc(SIZE), *back = malloc(SIZE + 1);
    uint32_t x = 2463534242u;
    for (size_t i = 0; i < SIZE; i++) { x ^= x << 13; x ^= x >> 17; x ^= x << 5; file[i] = (unsigned char)x; }

    /* 1: partial writes with stalled windows between them, three single and one double */
    static ev_t s1[4096];
    size_t n1 = 0;
    for (int k = 0; k < 600; k++) {
        s1[n1++] = (ev_t){ EV_TAKE, (size_t)(512 + (k * 977) % 5000) };
        if (k == 40 || k == 200 || k == 450) s1[n1++] = (ev_t){ EV_STALL, 0 };
        if (k == 300) { s1[n1++] = (ev_t){ EV_STALL, 0 }; s1[n1++] = (ev_t){ EV_STALL, 0 }; }
    }
    reset(s1, n1);
    int r = stream(file, SIZE);
    long got = r == 0 ? dechunk(g_wire, g_wire_len, back) : -1;
    CHECK(r == 0, "1 stalls-survive: the stream ended", "it failed after %zu wire bytes", g_wire_len);
    CHECK(got == (long)SIZE && memcmp(back, file, SIZE) == 0, "1 stalls-survive: the body arrived whole",
          "got %ld of %zu bytes", got, SIZE);
    CHECK(g_linger_armed == 0 && s_send_stalls == 0, "1 stalls-survive: no reset armed",
          "linger %d, stalls %u", g_linger_armed, (unsigned)s_send_stalls);

    /* 2: a peer that stops taking bytes for good after 1 MiB */
    reset(NULL, 0);
    g_dead_after = 1 << 20;
    r = stream(file, SIZE);
    CHECK(r != 0, "2 dead-peer: the stream fails", "it claimed success");
    CHECK(g_calls_on_slice == 1 + NET_SEND_STALL_WAITS, "2 dead-peer: bounded asks",
          "%zu asks on the last slice, want %d", g_calls_on_slice, 1 + NET_SEND_STALL_WAITS);
    CHECK(g_linger_armed == 1 && s_send_stalls == 1, "2 dead-peer: its close resets it",
          "linger %d, stalls %u", g_linger_armed, (unsigned)s_send_stalls);

    /* 3: a window that took nothing on a socket that has failed */
    static ev_t s3[] = { { EV_TAKE, 4096 }, { EV_STALL, 0 }, { EV_TAKE, 4096 } };
    reset(s3, 3);
    g_soerr = ECONNRESET;
    r = stream(file, 65536);
    CHECK(r != 0 && g_calls == 2, "3 socket-error: no second ask", "rc %d after %zu calls", r, g_calls);
    CHECK(g_linger_armed == 1, "3 socket-error: abort-on-close armed", "linger %d", g_linger_armed);

    /* 4: a hard failure is returned as it came */
    static ev_t s4[] = { { EV_TAKE, 4096 }, { EV_FAIL, 0 }, { EV_TAKE, 4096 } };
    reset(s4, 3);
    r = stream(file, 65536);
    CHECK(r != 0 && g_calls == 2 && g_linger_armed == 0, "4 hard-fail: no wait, no reset from this layer",
          "rc %d calls %zu linger %d", r, g_calls, g_linger_armed);

    free(file); free(back); free(g_wire);
    printf("DONE fails=%d\n", fails);
    return fails ? 1 : 0;
}
"""


def lift(net_c):
    out = []
    m = re.search(r"^#define NET_SEND_STALL_WAITS .*$", net_c, re.M)
    if m:
        out.append(m.group(0) + NL)
    m = re.search(r"^static volatile uint32_t s_send_stalls;.*$", net_c, re.M)
    if not m:
        raise SystemExit("lift: s_send_stalls moved")
    out.append(m.group(0) + NL)
    out.append(brace_fn(net_c, "static int net_send(httpd_handle_t hd, int fd,") + NL)
    return "".join(out)


MUTANTS = {
    "no-wait": ("wait <= NET_SEND_STALL_WAITS; wait++", "wait <= 0; wait++", "FAIL 1 "),
    "unbounded": ("wait <= NET_SEND_STALL_WAITS; wait++", "wait <= 1000; wait++", "FAIL 2 dead-peer: bounded"),
    "so-error-ignored": ("|| soerr != 0)", ")", "FAIL 3 "),
}


def build_run(work, net_text, tag):
    w = tempfile.mkdtemp(dir=work)
    src = os.path.join(w, "send.c")
    open(src, "w").write(HARNESS_PRE + net_text + HARNESS_POST)
    exe = os.path.join(w, "send")
    cmd = ["gcc", "-std=gnu11", "-O1", "-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
           "-Wall", "-Wextra", "-Werror", "-Wno-unused-parameter", "-Wno-unused-function", "-o", exe, src]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if r.returncode:
        return 99, "BUILD FAILED (%s)%s%s" % (tag, NL, r.stderr[-3000:])
    r = subprocess.run([exe], capture_output=True, text=True, timeout=120)
    return r.returncode, r.stdout + r.stderr[-4000:]


def main(argv):
    root, do_mut = os.path.dirname(HERE), False
    rest = list(argv)
    while rest:
        a = rest.pop(0)
        if a == "--root":
            root = os.path.abspath(rest.pop(0))
        elif a == "--mutations":
            do_mut = True
        else:
            raise SystemExit("unknown argument: " + a)
    net = lift(open(os.path.join(root, "main", "net", "orb_net.c"), encoding="utf-8").read())
    failed = []
    with tempfile.TemporaryDirectory(prefix="netsend-") as work:
        rc, out = build_run(work, net, "battery")
        sys.stdout.write("\n".join(ln for ln in out.splitlines() if not ln.startswith("W ")) + NL)
        if rc or "DONE fails=0" not in out:
            failed.append("battery")
        if do_mut:
            for name, (old, new, red) in MUTANTS.items():
                if net.count(old) != 1:
                    print("mutant %-18s anchor found %d times" % (name, net.count(old)))
                    failed.append("mutant:" + name)
                    continue
                rc, out = build_run(work, net.replace(old, new), name)
                caught = red in out
                print("mutant %-18s %s" % (name, "CAUGHT" if caught else "SURVIVED"))
                if not caught:
                    failed.append("mutant:" + name)
    print("host_net_send_test: %s" % ("green" if not failed else "FAILURES: " + ", ".join(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
