#!/usr/bin/env python3
"""tools/host_app_seal_test.py — the K1 seal and boot rule, checked on the host.

The seal (docs/specs/k1-design.md §"The slot seal") is a fixed 92-byte layout
and one rule for what may load a sealed slot, and both halves are pure: this
compiles main/app/orb_app_seal.c exactly as it ships and runs it here. The
crc32 travels as a function pointer, so the driver supplies its own reflected
CRC-32 — the same esp_rom_crc32_le computes — and every byte is checked against
real crc values, never against the module's own opinion.

  python3 tools/host_app_seal_test.py    # exit 0 when everything holds
"""
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CC = os.environ.get("CC", "cc")
FAILURES = []

DRIVER = r"""
/* host_app_seal_driver.c — compile it with a copy of orb_app_seal.c. */
#include <stdio.h>
#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>
#include <string.h>
#include "orb_app_seal.h"

/* The same reflected CRC-32 esp_rom_crc32_le performs (orb_sig.c reaches the
   ROM for it; here we stand in with the same polynomial). */
static uint32_t tab[256];
static void mktab(void)
{
    for (uint32_t i = 0; i < 256; i++) {
        uint32_t c = i;
        for (int k = 0; k < 8; k++)
            c = (c & 1) ? (0xedb88320u ^ (c >> 1)) : (c >> 1);
        tab[i] = c;
    }
}
static uint32_t mycrc(uint32_t crc, const uint8_t *buf, size_t len)
{
    for (size_t i = 0; i < len; i++)
        crc = tab[(crc ^ buf[i]) & 0xff] ^ (crc >> 8);
    return crc;
}

static int fails = 0;
static void want(int ok, const char *what)
{
    if (!ok) { printf("  FAIL: %s\n", what); fails++; }
}

static void seal_fill(orb_seal_t *s, orb_seal_state_t state, uint32_t role, uint32_t hdr_crc)
{
    memset(s, 0, sizeof(*s));
    s->state = state;
    s->role = role;
    for (int i = 0; i < 32; i++) { s->key_id[i] = (uint8_t)(i + 1); s->code_sha256[i] = (uint8_t)(0xa0 + i); }
    s->hdr_crc = hdr_crc;
}

static uint32_t le32(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

/* Layout, little-endian. The design's byte table and the spec's fixed size
   disagree by four bytes (88 packed fields vs 92 with the crc covering 88): the
   spec's `ORB_SEAL_BYTES 92u` and its struct are binding, and the four bytes
   between hdr_crc and the crc are zero padding, inside the crc cover. */
static void t_layout(void)
{
    orb_seal_t s; seal_fill(&s, ORB_SEAL_SIGNED, 2, 0xdeadbeefu);
    uint8_t raw[ORB_SEAL_BYTES];
    orb_seal_pack(&s, raw, mycrc);
    want(memcmp(raw, "OSEAL1\0\0", 8) == 0, "magic is OSEAL1 then two zero bytes");
    want(le32(raw + 8) == 1, "state u32 at byte 8");
    want(le32(raw + 12) == 2, "role u32 at byte 12");
    want(memcmp(raw + 16, s.key_id, 32) == 0, "key id at bytes 16 through 47");
    want(memcmp(raw + 48, s.code_sha256, 32) == 0, "code sha at bytes 48 through 79");
    want(le32(raw + 80) == 0xdeadbeefu, "hdr_crc u32 at byte 80");
    want(le32(raw + 84) == 0, "the padding at bytes 84 through 87 is zero");
    want(le32(raw + 88) == mycrc(0, raw, 88), "crc covers the 88 bytes before it");
    want(ORB_SEAL_BYTES == 92u, "the seal is 92 bytes");
    want(ORB_SEAL_OFF == 0x800u, "the seal sits at 0x800");
}

/* Round trip, and then a single bit flip in every one of the 92 bytes: every
   one of them, crc field included, must read as damaged. */
static void t_roundtrip_bitflips(void)
{
    orb_seal_t s; seal_fill(&s, ORB_SEAL_SIGNED, 1, 0x12345678u);
    uint8_t raw[ORB_SEAL_BYTES];
    orb_seal_pack(&s, raw, mycrc);
    orb_seal_t back;
    want(orb_seal_parse(raw, &back, mycrc) == ORB_SEAL_SIGNED, "a packed seal parses");
    want(memcmp(&back, &s, sizeof(back)) == 0, "every field comes back equal");
    int bad = 0;
    for (int i = 0; i < (int)ORB_SEAL_BYTES; i++) {
        for (int b = 0; b < 8; b++) {
            uint8_t flip[ORB_SEAL_BYTES];
            memcpy(flip, raw, sizeof(raw));
            flip[i] ^= (uint8_t)(1u << b);
            orb_seal_t d;
            if (orb_seal_parse(flip, &d, mycrc) != ORB_SEAL_DAMAGED) bad++;
        }
    }
    want(bad == 0, "one flipped bit anywhere damages the seal");
}

/* The distinction held reasons hang on: erased is NONE, anything else broken
   is DAMAGED. */
static void t_none_vs_damaged(void)
{
    uint8_t buf[ORB_SEAL_BYTES];
    orb_seal_t s;
    memset(buf, 0xff, sizeof(buf));
    want(orb_seal_parse(buf, &s, mycrc) == ORB_SEAL_NONE, "an all-FF region is no seal");
    want(s.state == ORB_SEAL_NONE && s.role == 0 && s.hdr_crc == 0, "NONE comes back empty");
    memset(buf, 0, sizeof(buf));
    want(orb_seal_parse(buf, &s, mycrc) == ORB_SEAL_DAMAGED, "zeroed bytes are not NONE");
}

/* The state and role rules the design spells out. */
static void t_state_and_role(void)
{
    uint8_t raw[ORB_SEAL_BYTES];
    orb_seal_t s, out;
    seal_fill(&s, (orb_seal_state_t)3, 1, 7);              /* state 3: no such state */
    orb_seal_pack(&s, raw, mycrc);
    want(orb_seal_parse(raw, &out, mycrc) == ORB_SEAL_DAMAGED, "state 3 damages the seal");
    seal_fill(&s, ORB_SEAL_NONE, 0, 7);                    /* NONE never packs */
    orb_seal_pack(&s, raw, mycrc);
    want(orb_seal_parse(raw, &out, mycrc) == ORB_SEAL_DAMAGED, "a packed NONE damages the seal");
    seal_fill(&s, ORB_SEAL_SIGNED, 7, 7);                  /* role 7: no such role */
    orb_seal_pack(&s, raw, mycrc);
    want(orb_seal_parse(raw, &out, mycrc) == ORB_SEAL_DAMAGED, "role 7 damages the seal");
    seal_fill(&s, ORB_SEAL_SIGNED, 0, 7);                  /* signed with no role */
    orb_seal_pack(&s, raw, mycrc);
    want(orb_seal_parse(raw, &out, mycrc) == ORB_SEAL_DAMAGED, "role 0 damages a signed seal");
    seal_fill(&s, ORB_SEAL_UNSIGNED_DEV, 2, 7);            /* dev with a role */
    orb_seal_pack(&s, raw, mycrc);
    want(orb_seal_parse(raw, &out, mycrc) == ORB_SEAL_DAMAGED, "a role damages a dev seal");
    seal_fill(&s, ORB_SEAL_UNSIGNED_DEV, 0, 7);
    orb_seal_pack(&s, raw, mycrc);
    want(orb_seal_parse(raw, &out, mycrc) == ORB_SEAL_UNSIGNED_DEV, "dev role 0 parses");
    memset(&s, 0, sizeof(s));                              /* the dev seal as the writer makes it: key zero */
    s.state = ORB_SEAL_UNSIGNED_DEV;
    s.hdr_crc = 7;
    orb_seal_pack(&s, raw, mycrc);
    want(orb_seal_parse(raw, &out, mycrc) == ORB_SEAL_UNSIGNED_DEV &&
         memcmp(out.key_id, (uint8_t[32]){0}, 32) == 0, "the dev seal carries no key id");
}

/* A seal whose hdr_crc is another header's is held stale, in either state. */
static void t_stale(void)
{
    orb_seal_t s, out;
    uint8_t raw[ORB_SEAL_BYTES];
    seal_fill(&s, ORB_SEAL_SIGNED, 1, 0x11111111u);
    orb_seal_pack(&s, raw, mycrc);
    orb_seal_parse(raw, &out, mycrc);
    want(orb_seal_load_rule(out.state, &out, 0x22222222u, true, false) == ORB_LOAD_HELD_STALE,
         "a signed seal against another header is stale");
    want(orb_seal_load_rule(out.state, &out, 0x22222222u, false, false) == ORB_LOAD_HELD_STALE,
         "stale is stale with developer mode off too");
    want(orb_seal_load_rule(out.state, &out, 0x11111111u, false, false) == ORB_LOAD_YES,
         "a signed seal that matches loads with the mode off");
    seal_fill(&s, ORB_SEAL_UNSIGNED_DEV, 0, 0x11111111u);
    want(orb_seal_load_rule(s.state, &s, 0x22222222u, true, false) == ORB_LOAD_HELD_STALE,
         "a dev seal against another header is stale too");
}

/* The full table: state x hdr_crc x devmode x legacy, as the design reads. */
static orb_seal_t mk(orb_seal_state_t st, uint32_t role, uint32_t hdr)
{
    orb_seal_t s; seal_fill(&s, st, role, hdr); return s;
}
static void t_load_rule_table(void)
{
    orb_seal_t sg = mk(ORB_SEAL_SIGNED, 2, 9), sg_bad = mk(ORB_SEAL_SIGNED, 2, 8);
    orb_seal_t dv = mk(ORB_SEAL_UNSIGNED_DEV, 0, 9), dv_bad = mk(ORB_SEAL_UNSIGNED_DEV, 0, 8);
    orb_seal_t no = {0};
    /* SIGNED */
    want(orb_seal_load_rule(ORB_SEAL_SIGNED, &sg, 9, true,  true)  == ORB_LOAD_YES, "SIGNED dev-on licensed loads");
    want(orb_seal_load_rule(ORB_SEAL_SIGNED, &sg, 9, true,  false) == ORB_LOAD_YES, "SIGNED dev-on loads");
    want(orb_seal_load_rule(ORB_SEAL_SIGNED, &sg, 9, false, true)  == ORB_LOAD_YES, "SIGNED dev-off licensed loads");
    want(orb_seal_load_rule(ORB_SEAL_SIGNED, &sg, 9, false, false) == ORB_LOAD_YES, "SIGNED dev-off loads");
    want(orb_seal_load_rule(ORB_SEAL_SIGNED, &sg_bad, 9, true, true) == ORB_LOAD_HELD_STALE, "stale SIGNED held");
    /* UNSIGNED_DEV */
    want(orb_seal_load_rule(ORB_SEAL_UNSIGNED_DEV, &dv, 9, true,  true)  == ORB_LOAD_YES, "DEV dev-on licensed loads");
    want(orb_seal_load_rule(ORB_SEAL_UNSIGNED_DEV, &dv, 9, true,  false) == ORB_LOAD_YES, "DEV dev-on loads");
    want(orb_seal_load_rule(ORB_SEAL_UNSIGNED_DEV, &dv, 9, false, true)  == ORB_LOAD_HELD_DEV, "DEV dev-off held even if licensed");
    want(orb_seal_load_rule(ORB_SEAL_UNSIGNED_DEV, &dv, 9, false, false) == ORB_LOAD_HELD_DEV, "DEV dev-off held");
    want(orb_seal_load_rule(ORB_SEAL_UNSIGNED_DEV, &dv_bad, 9, true, false) == ORB_LOAD_HELD_STALE, "stale DEV held stale");
    /* NONE */
    want(orb_seal_load_rule(ORB_SEAL_NONE, &no, 9, true,  true)  == ORB_LOAD_YES, "no seal, licensed: loads");
    want(orb_seal_load_rule(ORB_SEAL_NONE, &no, 9, true,  false) == ORB_LOAD_HELD_NOCHECK, "no seal, dev-on, unlicensed: held");
    want(orb_seal_load_rule(ORB_SEAL_NONE, &no, 9, false, true)  == ORB_LOAD_YES, "no seal, licensed, dev-off: loads");
    want(orb_seal_load_rule(ORB_SEAL_NONE, &no, 9, false, false) == ORB_LOAD_HELD_NOCHECK, "no seal, dev-off, unlicensed: held");
    /* DAMAGED */
    want(orb_seal_load_rule(ORB_SEAL_DAMAGED, &no, 9, true,  true)  == ORB_LOAD_HELD_DAMAGED, "damaged held, everything on");
    want(orb_seal_load_rule(ORB_SEAL_DAMAGED, &no, 9, true,  false) == ORB_LOAD_HELD_DAMAGED, "damaged held, dev on");
    want(orb_seal_load_rule(ORB_SEAL_DAMAGED, &no, 9, false, true)  == ORB_LOAD_HELD_DAMAGED, "damaged held, licensed");
    want(orb_seal_load_rule(ORB_SEAL_DAMAGED, &no, 9, false, false) == ORB_LOAD_HELD_DAMAGED, "damaged held");
}

/* The sentences, exactly. */
static void t_reasons(void)
{
    want(strcmp(orb_seal_held_reason(ORB_LOAD_HELD_DEV), "needs developer mode") == 0, "dev reason");
    want(strcmp(orb_seal_held_reason(ORB_LOAD_HELD_NOCHECK), "no recorded signature check") == 0, "nocheck reason");
    want(strcmp(orb_seal_held_reason(ORB_LOAD_HELD_DAMAGED), "damaged seal") == 0, "damaged reason");
    want(strcmp(orb_seal_held_reason(ORB_LOAD_HELD_STALE), "seal does not match the app") == 0, "stale reason");
}

int main(void)
{
    mktab();
    t_layout();
    t_roundtrip_bitflips();
    t_none_vs_damaged();
    t_state_and_role();
    t_stale();
    t_load_rule_table();
    t_reasons();
    if (fails) { printf("%d seal checks failed\n", fails); return 1; }
    printf("seal: layout, round trip, bit flips, states, stale, load rule and reasons all hold\n");
    return 0;
}
"""


def fail(msg):
    FAILURES.append(msg)
    print("  FAIL:", msg)


def run_driver(tmp):
    """Compile the seal as shipped, together with the driver, and run it."""
    src = os.path.join(tmp, "orb_app_seal.c")
    shutil.copy(os.path.join(ROOT, "main", "app", "orb_app_seal.c"), src)
    shutil.copy(os.path.join(ROOT, "main", "app", "orb_app_seal.h"), os.path.join(tmp, "orb_app_seal.h"))
    drv = os.path.join(tmp, "host_app_seal_driver.c")
    with open(drv, "w") as f:
        f.write(DRIVER)
    exe = os.path.join(tmp, "driver")
    r = subprocess.run([CC, "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-I", tmp, drv, src,
                        "-o", exe], capture_output=True, text=True)
    if r.returncode != 0:
        fail("the seal does not compile on the host:\n" + r.stderr)
        return
    out = subprocess.run([exe], capture_output=True, text=True)
    sys.stdout.write(out.stdout)
    if out.returncode != 0:
        fail("the seal checks did not pass")


def lint_repo():
    """The parts that are not the pure module: the install path places the seal by
    constant, never by a literal offset."""
    install = open(os.path.join(ROOT, "main", "app", "orb_app_install.c"), encoding="utf-8").read()
    if "ORB_SEAL_OFF" not in install:
        fail("the install path must place the seal by ORB_SEAL_OFF")
    for lit in ("0x800 +", "+ 0x800", "0x800)"):
        if lit in install:
            fail("the install path carries a literal 0x800 where ORB_SEAL_OFF belongs")
    if "orb_app_seal" not in open(os.path.join(ROOT, "main", "CMakeLists.txt"), encoding="utf-8").read():
        fail("main/CMakeLists.txt does not build orb_app_seal.c")


def main():
    tmp = tempfile.mkdtemp(prefix="orbseal_")
    try:
        run_driver(tmp)
        lint_repo()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if FAILURES:
        print(f"\n{len(FAILURES)} seal check(s) failed")
        return 1
    print("seal: everything the host can check, checked")
    return 0


if __name__ == "__main__":
    sys.exit(main())
