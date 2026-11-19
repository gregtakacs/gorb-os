/*
 * host_sig_driver.c — host entry point around the orb signature checker.
 *
 * Prints the same one-line verdicts as `tools/orbsign.py verify-*` so the
 * host suite can diff the two implementations:
 *
 *   host_sig_driver --noop
 *   host_sig_driver fw FILE
 *   host_sig_driver app FILE SLUG VERSION
 *   host_sig_driver fwver FILE
 *   host_sig_driver ver INSTALLED INCOMING     (newer|identical|ask CMP)
 *
 * Reads whole files into memory (host side only; the library streams).
 */
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "orb_sig.h"
#include "orb_trusted_keys.h"
#include "orb_version.h"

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
        printf("\n");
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
        fprintf(stderr, "usage: host_sig_driver --noop|fw FILE|app FILE SLUG VERSION|fwver FILE|ver A B\n");
        return 2;
    }
    if (strcmp(argv[1], "--noop") == 0) {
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
    if (strcmp(argv[1], "fw") == 0) {
        if (argc != 3 || read_file(argv[2], (uint8_t **) &mem.data, &mem.len) != 0) {
            return 1;
        }
        orb_sig_fw_check(mem_read_fn, &mem, mem.len, orb_trusted_keys, orb_trusted_keys_n, &v);
    } else if (strcmp(argv[1], "app") == 0) {
        if (argc != 5 || read_file(argv[2], (uint8_t **) &mem.data, &mem.len) != 0) {
            return 1;
        }
        orb_sig_app_check(mem_read_fn, &mem, mem.len, argv[3], argv[4],
                          orb_trusted_keys, orb_trusted_keys_n, &v);
    } else {
        return 2;
    }
    print_verdict(&v);
    free((void *) mem.data);
    if (v.result == ORB_SIG_OK) {
        rc = 0;
    } else if (v.result == ORB_SIG_UNSIGNED) {
        rc = 3;
    }
    return rc;
}
