/*
 * host_sig_driver.c — host entry point around the orb signature checker.
 *
 * Prints the same one-line verdicts as `tools/orbsign.py verify-*` so the
 * suite can diff the two implementations:
 *
 *   host_sig_driver --noop
 *   host_sig_driver fw FILE
 *   host_sig_driver app FILE SLUG VERSION
 *   host_sig_driver fwver FILE
 *   host_sig_driver ver INSTALLED INCOMING     (newer|identical|ask CMP)
 *   host_sig_driver heapfw FILE                fw, plus a heap: accounting line
 *   host_sig_driver heapapp FILE SLUG VERSION  app, plus a heap: accounting line
 *   host_sig_driver --leakproof                leaks on purpose (LSan self-test)
 *
 * heapfw/heapapp count every calloc the check performs — the whole mbedTLS
 * working set is a calloc/malloc-and-free pair, so counting those two is
 * counting it (docs/specs: the PSRAM switch must leave nothing live). They
 * link with -Wl,--wrap=calloc -Wl,--wrap=free (host_sig_test.py --heap builds
 * that); without the link flags the verbs are not offered.
 *
 * Reads whole files into memory (host side only; the library streams).
 */
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "orb_sig.h"
#include "orb_trusted_keys.h"
#include "orb_version.h"

/* A fixed table of live calloc/malloc blocks. The window opens after the file
 * buffer exists (so the buffer's own free is a mismatch and mismatches are
 * ignored) and closes when the verdict is in: peak is the high water of live
 * bytes, allocs the calls, live_after what is still held. A few hundred live
 * blocks per check, so a plain scan beats any hash and its deletion bugs. */
#define HEAP_TBL 1024u
static struct { const void *p; size_t n; } s_heap[HEAP_TBL];
static size_t s_heap_live, s_heap_peak, s_heap_allocs;
static int s_heap_on;

static void heap_note(const void *p, size_t n)
{
    unsigned i;
    for (i = 0; i < HEAP_TBL; i++) {
        if (s_heap[i].p == NULL) {
            break;
        }
    }
    if (i == HEAP_TBL) {
        fprintf(stderr, "host_sig_driver: heap table full\n");
        exit(4);
    }
    s_heap[i].p = p;
    s_heap[i].n = n;
    s_heap_live += n;
    s_heap_allocs++;
    if (s_heap_live > s_heap_peak) {
        s_heap_peak = s_heap_live;
    }
}

static void heap_drop(const void *p)
{
    unsigned i;
    for (i = 0; i < HEAP_TBL; i++) {
        if (s_heap[i].p == p) {
            s_heap_live -= s_heap[i].n;
            s_heap[i].p = NULL;
            return;
        }
    }
    /* not ours: a malloc the C runtime made, or the file buffer read in
     * before the window opened. free it and say nothing. */
}

static void heap_reset(void)
{
    memset(s_heap, 0, sizeof s_heap);
    s_heap_live = s_heap_peak = s_heap_allocs = 0;
    s_heap_on = 1;
}

void __wrap_free(void *p)
{
    extern void __real_free(void *);
    if (p == NULL) {
        return;
    }
    if (s_heap_on) {
        heap_drop(p);
    }
    __real_free(p);
}

void *__wrap_calloc(size_t nm, size_t size)
{
    extern void *__real_calloc(size_t, size_t);
    void *p = __real_calloc(nm, size);
    if (p != NULL && s_heap_on) {
        heap_note(p, nm * size);
    }
    return p;
}

static void print_verdict(const orb_sig_verdict_t *v);

static void print_heap(const orb_sig_verdict_t *v)
{
    print_verdict(v);
    printf("heap: peak=%zu allocs=%zu live_after=%zu\n",
           s_heap_peak, s_heap_allocs, s_heap_live);
    s_heap_on = 0;
}

static int read_file(const char *path, uint8_t **out, size_t *len)
{
    FILE *f = fopen(path, "rb");
    long n;
    uint8_t *buf;
    if (f == NULL) {
        fprintf(stderr, "host_sig_driver: %s: %s\n", path, strerror(errno));
        return -1;
    }
    if (fseek(f, 0, SEEK_END) != 0 || (n = ftell(f)) < 0) {
        fclose(f);
        return -1;
    }
    rewind(f);
    buf = malloc((size_t) n + 1);
    if (buf == NULL || fread(buf, 1, (size_t) n, f) != (size_t) n) {
        free(buf);
        fclose(f);
        return -1;
    }
    fclose(f);
    *out = buf;
    *len = (size_t) n;
    return 0;
}

/* reader context: whole file in memory */
typedef struct {
    const uint8_t *data;
    size_t len;
} mem_t;

static int mem_read_fn(void *ctx, size_t off, void *dst, size_t n)
{
    mem_t *m = (mem_t *) ctx;
    if (off > m->len || n > m->len - off) {
        return -1;
    }
    memcpy(dst, m->data + off, n);
    return 0;
}

static void print_verdict(const orb_sig_verdict_t *v)
{
    if (v->result == ORB_SIG_OK) {
        int i;
        printf("ok %s ", v->role == 1 ? "release" : (v->role == 2 ? "app" : "fleet"));
        for (i = 0; i < 32; i++) {
            printf("%02x", v->key_id[i]);
        }
        printf("%s\n", v->paid ? " paid" : "");   /* M1f: as orbsign.fmt_verdict */
        return;
    }
    if (v->result == ORB_SIG_UNSIGNED || v->result == ORB_SIG_UNTRUSTED) {
        printf("%s\n", orb_sig_result_name(v->result)); /* Python prints bare words */
        return;
    }
    if (v->why[0] == '\0') {
        printf("%s\n", orb_sig_result_name(v->result));
    } else {
        printf("%s: %s\n", orb_sig_result_name(v->result), v->why);
    }
}

int main(int argc, char **argv)
{
    orb_sig_verdict_t v;
    mem_t mem;
    int rc = 1;

    if (argc < 2) {
        fprintf(stderr, "usage: host_sig_driver --noop|--leakproof|fw FILE|app FILE SLUG VERSION"
                        "|fwver FILE|ver A B|heapfw FILE|heapapp FILE SLUG VERSION\n");
        return 2;
    }
    if (strcmp(argv[1], "--noop") == 0) {
        return 0;
    }
    if (strcmp(argv[1], "--leakproof") == 0) {
        /* host_heap_test/host_sig_test --soak call this: a block made
         * unreachable on purpose. ASan+LSan must report it; an environment
         * where they do not gets no soak at all, and says so. */
        void *volatile p = malloc(65536);
        void *volatile *q = &p;
        *q = NULL;
        return 0;
    }
    if (strcmp(argv[1], "ver") == 0) {
        int cmp = 0;
        orb_ver_order_t o;
        const char *word;
        if (argc != 4) {
            return 2;
        }
        o = orb_version_order(argv[2], argv[3]);
        word = o == ORB_VER_NEWER ? "newer" : (o == ORB_VER_IDENTICAL ? "identical" : "ask");
        if (orb_version_cmp(argv[2], argv[3], &cmp) != 0) {
            cmp = -99;
        }
        printf("%s %d\n", word, cmp);
        return 0;
    }
    if (strcmp(argv[1], "fwver") == 0) {
        char ver[32];
        int rc2;
        if (argc != 3 || read_file(argv[2], (uint8_t **) &mem.data, &mem.len) != 0) {
            return 1;
        }
        rc2 = orb_sig_fw_version(mem_read_fn, &mem, mem.len, ver) != 0;
        if (rc2) {
            printf("malformed: no app version\n");
        } else {
            printf("%s\n", ver);
        }
        free((void *) mem.data);
        return rc2;
    }
    if (strcmp(argv[1], "fw") == 0 || strcmp(argv[1], "heapfw") == 0 ||
        strcmp(argv[1], "app") == 0 || strcmp(argv[1], "heapapp") == 0) {
        int heap = argv[1][0] == 'h';
        int is_app = strcmp(argv[1], "app") == 0 || strcmp(argv[1], "heapapp") == 0;
        if (read_file(argv[2], (uint8_t **) &mem.data, &mem.len) != 0) {
            return 1;
        }
        heap_reset();   /* the window: what read_file malloced stays out of it,
                         * and its free at the end is an ignored mismatch */
        if (is_app) {
            if (argc != 5) {
                return 2;
            }
            orb_sig_app_check(mem_read_fn, &mem, mem.len, argv[3], argv[4],
                              orb_trusted_keys, orb_trusted_keys_n, &v);
        } else {
            if (argc != 3) {
                return 2;
            }
            orb_sig_fw_check(mem_read_fn, &mem, mem.len, orb_trusted_keys,
                             orb_trusted_keys_n, &v);
        }
        if (heap) {
            print_heap(&v);
        } else {
            print_verdict(&v);
        }
        free((void *) mem.data);
        if (v.result == ORB_SIG_OK) {
            rc = 0;
        } else if (v.result == ORB_SIG_UNSIGNED) {
            rc = 3;
        }
        return rc;
    }
    return 2;
}
