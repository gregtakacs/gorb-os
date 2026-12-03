#!/usr/bin/env python3
"""host_sdw_test.py — erasing the SD card during setup (docs/specs/sdw-design.md), on host gcc.

main/sd/orb_sdw_core.c is compiled VERBATIM beside a C harness that drives every guard the
design names: the 120 s card, the 1.5 s arm window (a press inside it is neither a yes nor a
no), a turn or hold as the no, the busy second ask, the door's setup-boot-only rule and its
confirm word, the serial verb's answers, and every row of the boot plan (§3.1) — no card at
the boot after the press drops the request, a different card (CID) is never erased, and a
STARTED record gets at most ORB_SDW_RETRY_MAX resume boots.

--mutations plants the regressions the design is afraid of and proves each one fails here.

Run:  python3 tools/host_sdw_test.py              (rc 0 = pass)
      python3 tools/host_sdw_test.py --mutations  (also prove the checks bite)
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = (sys.argv[sys.argv.index("--root") + 1] if "--root" in sys.argv
        else os.path.dirname(HERE))
SD = os.path.join(ROOT, "main", "sd")
CORE = os.path.join(SD, "orb_sdw_core.c")
HDR = os.path.join(SD, "orb_sdw_core.h")

HARNESS = r"""
#include <stdio.h>
#include <string.h>
#include "orb_sdw_core.h"

static int fails;
#define CHECK(c, msg) do { if (!(c)) { printf("FAIL %s\n", msg); fails++; } } while (0)

static int door(orb_sdw_card_t *c, int setup, int json, const char *body, long long now, char *o)
{
    const char *a = "";
    const int st = orb_sdw_door(c, setup, json, body, body ? strlen(body) : 0, now, &a);
    snprintf(o, 64, "%s", a);
    return st;
}

int main(void)
{
    orb_sdw_card_t c;
    char o[64];
    const char *res;
    static const uint8_t CID_A[ORB_SDW_CID_LEN] = { 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16 };
    static const uint8_t CID_B[ORB_SDW_CID_LEN] = { 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 99 };

    /* ---- the card ---- */
    orb_sdw_card_init(&c);
    CHECK(strcmp(orb_sdw_card_word(&c, 0), "none") == 0, "a fresh card reads none");
    CHECK(orb_sdw_card_answer(&c, true, 5000) == false, "a press with no card pending confirms nothing");
    CHECK(orb_sdw_card_state(&c, 5000) == ORB_SDW_NONE, "a press with no card pending raises nothing");

    CHECK(orb_sdw_card_request(&c, 1000) == 0, "the first ask raises a card");
    CHECK(strcmp(orb_sdw_card_word(&c, 1000), "waiting") == 0, "a raised card reads waiting");
    CHECK(orb_sdw_card_request(&c, 1200) == -1, "a second ask while one is up is busy");
    CHECK(orb_sdw_card_answer(&c, true, 1000 + 1499) == false, "press at 1499 ms: inside the arm window, not a yes");
    CHECK(orb_sdw_card_state(&c, 2499) == ORB_SDW_WAITING, "press inside the arm window is not a no either");
    CHECK(orb_sdw_card_answer(&c, true, 1000 + 1500) == true, "press at 1500 ms confirms");
    CHECK(orb_sdw_card_state(&c, 2500) == ORB_SDW_CONFIRMED, "a confirmed card stays confirmed");
    CHECK(orb_sdw_card_answer(&c, false, 3000) == false && orb_sdw_card_state(&c, 3000) == ORB_SDW_CONFIRMED,
          "a turn after the yes cannot take it back");
    CHECK(orb_sdw_card_request(&c, 4000) == 1, "an ask after the yes answers confirmed");
    CHECK(orb_sdw_card_state(&c, 4000 + 10 * ORB_SDW_TTL_MS) == ORB_SDW_CONFIRMED, "confirmed never lapses");

    orb_sdw_card_init(&c);
    orb_sdw_card_request(&c, 0);
    CHECK(orb_sdw_card_answer(&c, false, 100) == false, "a turn is not a yes");
    CHECK(strcmp(orb_sdw_card_word(&c, 100), "declined") == 0, "a turn (or hold) declines, even inside the arm window");
    CHECK(orb_sdw_card_answer(&c, true, 5000) == false, "a press after the decline confirms nothing");
    CHECK(orb_sdw_card_request(&c, 6000) == 0, "a declined card can be asked again");

    orb_sdw_card_init(&c);
    orb_sdw_card_request(&c, 0);
    CHECK(orb_sdw_card_state(&c, ORB_SDW_TTL_MS) == ORB_SDW_WAITING, "the card is still up at exactly the TTL");
    CHECK(strcmp(orb_sdw_card_word(&c, ORB_SDW_TTL_MS + 1), "expired") == 0, "the card lapses after the TTL");
    CHECK(orb_sdw_card_answer(&c, true, ORB_SDW_TTL_MS + 2) == false, "a press after the lapse confirms nothing");

    orb_sdw_card_init(&c);
    orb_sdw_card_request(&c, 0);
    orb_sdw_card_answer(&c, true, ORB_SDW_ARM_MS);
    orb_sdw_card_store_failed(&c);
    CHECK(orb_sdw_card_state(&c, ORB_SDW_ARM_MS) == ORB_SDW_NONE, "a yes that could not be stored is not confirmed");
    CHECK(strcmp(orb_sdw_card_word(&c, ORB_SDW_ARM_MS), "failed") == 0, "a yes that could not be stored reads failed");
    CHECK(orb_sdw_card_request(&c, 9000) == 0, "after a failed store the owner can ask again");

    /* ---- the door ---- */
    orb_sdw_card_init(&c);
    CHECK(door(&c, 0, 1, "{\"confirm\":\"ERASE\"}", 0, o) == 409 && strstr(o, "not_setup"),
          "outside a setup boot the door refuses 409 not_setup");
    CHECK(orb_sdw_card_state(&c, 0) == ORB_SDW_NONE, "the not-setup refusal raised no card");
    CHECK(door(&c, 1, 0, "{\"confirm\":\"ERASE\"}", 0, o) == 415 && strstr(o, "json_only"),
          "a body that is not JSON is refused 415");
    CHECK(door(&c, 1, 1, "{}", 0, o) == 400 && strstr(o, "confirm"), "a body without the confirm word is refused 400");
    CHECK(door(&c, 1, 1, "{\"confirm\":\"erase\"}", 0, o) == 400, "the confirm word is case-exact");
    CHECK(door(&c, 1, 1, "{\"confirmX\":\"ERASE\"}", 0, o) == 400, "the word under another key is not the ask");
    CHECK(door(&c, 1, 1, "{\"x\":\"ERASE\"}", 0, o) == 400, "the word alone is not the ask");
    CHECK(door(&c, 1, 1, NULL, 0, o) == 400, "an empty body is refused 400");
    CHECK(orb_sdw_card_state(&c, 0) == ORB_SDW_NONE, "no refusal raised a card");
    CHECK(door(&c, 1, 1, "{ \"confirm\" : \"ERASE\" }", 10, o) == 200 && strstr(o, "waiting"),
          "the ask raises a card: 200 waiting");
    CHECK(door(&c, 1, 1, "{\"confirm\":\"ERASE\"}", 20, o) == 409 && strstr(o, "busy"), "a second ask is 409 busy");
    orb_sdw_card_answer(&c, true, 10 + ORB_SDW_ARM_MS);
    CHECK(door(&c, 1, 1, "{\"confirm\":\"ERASE\"}", 9000, o) == 200 && strstr(o, "confirmed"),
          "an ask after the yes is 200 confirmed");

    /* ---- the serial verb ---- */
    orb_sdw_card_init(&c);
    CHECK(strcmp(orb_sdw_serial(&c, 0, 0), "SDWIPE-NAK not-setup") == 0, "serial outside a setup boot: NAK not-setup");
    CHECK(orb_sdw_card_state(&c, 0) == ORB_SDW_NONE, "serial not-setup raised no card");
    CHECK(strcmp(orb_sdw_serial(&c, 1, 0), "SDWIPE-WAIT") == 0, "serial in a setup boot raises the card");
    CHECK(strcmp(orb_sdw_serial(&c, 1, 5), "SDWIPE-NAK busy") == 0, "serial twice: busy");
    orb_sdw_card_answer(&c, true, ORB_SDW_ARM_MS);
    CHECK(strcmp(orb_sdw_serial(&c, 1, 9000), "SDWIPE-ACK confirmed") == 0, "serial after the yes: ACK confirmed");

    /* ---- R6: SDWIPE fresh, the clean slate's erase with no press ---- */
    {
        const char *ln = NULL;
        uint8_t blank[32], used[32];
        memset(blank, 0xFF, sizeof blank);
        memset(used, 0xFF, sizeof used);
        used[31] = 0xFE;
        CHECK(orb_sdw_blank(blank, sizeof blank), "R6 an all-0xFF page header is blank");
        CHECK(!orb_sdw_blank(used, sizeof used), "R6 one formatted byte is not blank");
        CHECK(!orb_sdw_blank(blank, 0) && !orb_sdw_blank(NULL, 4), "R6 nothing read is never blank");
        orb_sdw_card_init(&c);
        CHECK(orb_sdw_serial_op(&c, 1, 1, "fresh", 0, &ln) == 1 && strcmp(ln, "SDWIPE-ACK confirmed") == 0 &&
              orb_sdw_card_state(&c, 0) == ORB_SDW_CONFIRMED, "R6 fresh, setup boot, first boot after a full erase: confirmed with no press");
        CHECK(orb_sdw_serial_op(&c, 1, 1, "fresh", 5, &ln) == 0 && strcmp(ln, "SDWIPE-ACK confirmed") == 0,
              "R6 fresh again: already confirmed, nothing stored twice");
        orb_sdw_card_init(&c);
        CHECK(orb_sdw_serial_op(&c, 1, 0, "fresh", 0, &ln) == 0 && strcmp(ln, "SDWIPE-WAIT") == 0 &&
              orb_sdw_card_state(&c, 0) == ORB_SDW_WAITING, "R6 hostile: a forged fresh on a chip that was not just erased only raises the card");
        CHECK(!orb_sdw_card_answer(&c, true, 10) && orb_sdw_card_state(&c, 10) == ORB_SDW_WAITING,
              "R6 hostile: ... and the knob's arm rule still holds for it");
        orb_sdw_card_init(&c);
        CHECK(orb_sdw_serial_op(&c, 0, 1, "fresh", 0, &ln) == 0 && strcmp(ln, "SDWIPE-NAK not-setup") == 0 &&
              orb_sdw_card_state(&c, 0) == ORB_SDW_NONE, "R6 hostile: fresh on a running (non-setup) boot is refused, even on a blank nvs");
        CHECK(orb_sdw_serial_op(&c, 0, 0, "fresh", 0, &ln) == 0 && strcmp(ln, "SDWIPE-NAK not-setup") == 0,
              "R6 hostile: fresh on an updated, running orb is refused");
        orb_sdw_card_init(&c);
        CHECK(orb_sdw_serial(&c, 1, 0) && orb_sdw_serial_op(&c, 1, 1, "fresh", 10, &ln) == 0 && strcmp(ln, "SDWIPE-NAK busy") == 0 &&
              orb_sdw_card_state(&c, 10) == ORB_SDW_WAITING, "R6 a card already up is not confirmed by fresh");
        orb_sdw_card_init(&c);
        CHECK(orb_sdw_serial_op(&c, 1, 1, "FRESH", 0, &ln) == 0 && strcmp(ln, "SDWIPE-NAK bad") == 0 &&
              orb_sdw_card_state(&c, 0) == ORB_SDW_NONE, "R6 hostile: any other operand is bad and raises nothing");
        CHECK(orb_sdw_serial_op(&c, 1, 1, "fresh x", 0, &ln) == 0 && strcmp(ln, "SDWIPE-NAK bad") == 0, "R6 hostile: fresh with a tail is bad");
        CHECK(orb_sdw_serial_op(&c, 1, 1, NULL, 0, &ln) == 0 && strcmp(ln, "SDWIPE-WAIT") == 0,
              "R6 the plain ask on a fresh chip still raises the card (only the clean slate skips the press)");
    }

    /* ---- the stored record ---- */
    orb_sdw_rec_t r, z;
    memset(&z, 0, sizeof z);
    orb_sdw_rec_requested(&r);
    CHECK(orb_sdw_rec_ok(&r, sizeof r), "a requested record is a record");
    CHECK(!orb_sdw_rec_ok(&r, sizeof r - 1), "a short blob is not a record");
    CHECK(!orb_sdw_rec_ok(&z, sizeof z), "an empty record is not a request");
    r.st = 7;
    CHECK(!orb_sdw_rec_ok(&r, sizeof r), "an impossible state is not a request");
    r.st = ORB_SDW_REC_STARTED; r.tries = ORB_SDW_RETRY_MAX + 1;
    CHECK(!orb_sdw_rec_ok(&r, sizeof r), "a STARTED record past the retry cap is not a request");

    /* ---- the boot plan (§3.1's table, row by row) ---- */
    memset(&r, 0, sizeof r);
    CHECK(orb_sdw_boot_plan(&r, ORB_SDW_MOUNT_OK, CID_A, &res) == ORB_SDW_ACT_NONE && !res[0],
          "no record: nothing to do, whatever the card");

    orb_sdw_rec_requested(&r);
    CHECK(orb_sdw_boot_plan(&r, ORB_SDW_MOUNT_OK, CID_A, &res) == ORB_SDW_ACT_FORMAT,
          "requested + mounted: format");
    CHECK(r.st == ORB_SDW_REC_STARTED && r.tries == 0 && memcmp(r.cid, CID_A, ORB_SDW_CID_LEN) == 0,
          "requested + mounted: the record to store first is STARTED with the card's CID");
    orb_sdw_boot_done(&r, true, &res);
    CHECK(r.st == ORB_SDW_REC_NONE && strcmp(res, "erased") == 0, "a format that ended clears the record: erased");

    orb_sdw_rec_requested(&r);
    CHECK(orb_sdw_boot_plan(&r, ORB_SDW_MOUNT_OK, NULL, &res) == ORB_SDW_ACT_CLEAR, "mounted but no CID: no erase");

    orb_sdw_rec_requested(&r);
    CHECK(orb_sdw_boot_plan(&r, ORB_SDW_MOUNT_NOCARD, NULL, &res) == ORB_SDW_ACT_CLEAR &&
          r.st == ORB_SDW_REC_NONE && strcmp(res, "no_card") == 0,
          "requested + no card at that boot: the request is dropped (no_card)");
    CHECK(orb_sdw_boot_plan(&r, ORB_SDW_MOUNT_OK, CID_A, &res) == ORB_SDW_ACT_NONE,
          "a card put in after the dropped request is never erased");

    orb_sdw_rec_requested(&r);
    CHECK(orb_sdw_boot_plan(&r, ORB_SDW_MOUNT_UNREADABLE, CID_A, &res) == ORB_SDW_ACT_CLEAR &&
          strcmp(res, "unreadable") == 0, "requested + unreadable card: not formatted (ruling 2)");

    orb_sdw_rec_requested(&r);
    orb_sdw_boot_plan(&r, ORB_SDW_MOUNT_OK, CID_A, &res);   /* stored STARTED, then power was cut */
    CHECK(orb_sdw_boot_plan(&r, ORB_SDW_MOUNT_OK, CID_A, &res) == ORB_SDW_ACT_FORMAT && r.tries == 1,
          "started + same card mounted: format again (resume 1)");
    CHECK(orb_sdw_boot_plan(&r, ORB_SDW_MOUNT_UNREADABLE, CID_A, &res) == ORB_SDW_ACT_FORMAT_RAW && r.tries == 2,
          "started + same card left unreadable: format the raw card (resume 2)");
    CHECK(orb_sdw_boot_plan(&r, ORB_SDW_MOUNT_OK, CID_A, &res) == ORB_SDW_ACT_CLEAR &&
          strcmp(res, "failed") == 0 && r.st == ORB_SDW_REC_NONE,
          "the retry cap: a third resume boot drops the record as failed");

    orb_sdw_rec_requested(&r);
    orb_sdw_boot_plan(&r, ORB_SDW_MOUNT_OK, CID_A, &res);
    CHECK(orb_sdw_boot_plan(&r, ORB_SDW_MOUNT_OK, CID_B, &res) == ORB_SDW_ACT_CLEAR &&
          strcmp(res, "other_card") == 0, "started + a different card mounted (CID mismatch): no erase");
    orb_sdw_rec_requested(&r);
    orb_sdw_boot_plan(&r, ORB_SDW_MOUNT_OK, CID_A, &res);
    CHECK(orb_sdw_boot_plan(&r, ORB_SDW_MOUNT_UNREADABLE, CID_B, &res) == ORB_SDW_ACT_CLEAR &&
          strcmp(res, "other_card") == 0, "started + a different unreadable card: no raw format");
    orb_sdw_rec_requested(&r);
    orb_sdw_boot_plan(&r, ORB_SDW_MOUNT_OK, CID_A, &res);
    CHECK(orb_sdw_boot_plan(&r, ORB_SDW_MOUNT_NOCARD, NULL, &res) == ORB_SDW_ACT_CLEAR &&
          strcmp(res, "no_card") == 0, "started + no card: dropped");
    orb_sdw_rec_requested(&r);
    orb_sdw_boot_plan(&r, ORB_SDW_MOUNT_OK, CID_A, &res);
    CHECK(orb_sdw_boot_plan(&r, ORB_SDW_MOUNT_UNREADABLE, NULL, &res) == ORB_SDW_ACT_CLEAR,
          "started + unreadable card whose CID could not be read: no raw format");

    orb_sdw_rec_requested(&r);
    orb_sdw_boot_plan(&r, ORB_SDW_MOUNT_OK, CID_A, &res);
    orb_sdw_boot_done(&r, false, &res);
    CHECK(r.st == ORB_SDW_REC_NONE && strcmp(res, "failed") == 0, "a format that failed clears the record: failed");

    printf("%s %d failure(s)\n", fails ? "FAILED" : "ok", fails);
    return fails ? 1 : 0;
}
"""

# orb_sdw.c's orb_sdw_glass_answer, lifted verbatim and compiled against stubs with the real
# core: the confirming press with a store that FAILS must leave the card not-confirmed.
GLUE_HARNESS = r"""
#include <stdio.h>
#include <string.h>
#include "orb_sdw_core.h"
typedef int esp_err_t;
#define ESP_OK 0
#define ESP_FAIL -1
#define TAG "sdw"
#define ESP_LOGE(...) ((void)0)
#define ESP_LOGW(...) ((void)0)
#define ESP_LOGI(...) ((void)0)
#define taskENTER_CRITICAL(m) ((void)(m))
#define taskEXIT_CRITICAL(m) ((void)(m))
static const char *esp_err_to_name(esp_err_t e) { (void)e; return "E"; }
static int s_mux;
static orb_sdw_card_t s_card;
static int s_glass_last;
static long long s_now;
static int s_store_rc, s_stores;
static long long now_ms(void) { return s_now; }
static esp_err_t rec_store(const orb_sdw_rec_t *rec) { (void)rec; s_stores++; return s_store_rc; }
/*GLASS*/
static int fails;
#define CHECK(c, msg) do { if (!(c)) { printf("FAIL %s\n", msg); fails++; } } while (0)
int main(void)
{
    orb_sdw_card_init(&s_card);
    orb_sdw_card_request(&s_card, 0);
    s_now = ORB_SDW_ARM_MS; s_store_rc = ESP_FAIL;
    CHECK(orb_sdw_glass_answer(true) == false, "glue: a yes whose store failed answers false");
    CHECK(s_stores == 1, "glue: the yes tried to store once");
    CHECK(orb_sdw_card_state(&s_card, s_now) != ORB_SDW_CONFIRMED, "glue: a failed store leaves the card not-confirmed");
    CHECK(strcmp(orb_sdw_card_word(&s_card, s_now), "failed") == 0, "glue: status reads failed after a failed store");
    orb_sdw_card_init(&s_card);
    orb_sdw_card_request(&s_card, 10000);
    s_now = 10000 + ORB_SDW_ARM_MS; s_store_rc = ESP_OK;
    CHECK(orb_sdw_glass_answer(true) == true, "glue: a stored yes answers true");
    CHECK(orb_sdw_card_state(&s_card, s_now) == ORB_SDW_CONFIRMED, "glue: a stored yes is confirmed");
    s_stores = 0;
    orb_sdw_card_init(&s_card);
    orb_sdw_card_request(&s_card, 20000);
    s_now = 20000 + ORB_SDW_ARM_MS;
    CHECK(orb_sdw_glass_answer(false) == false && s_stores == 0, "glue: a turn stores nothing");
    printf("%s %d glue failure(s)\n", fails ? "FAILED" : "ok", fails);
    return fails ? 1 : 0;
}
"""


def run_glue(sdw_src, core_src, strict=True):
    """orb_sdw_glass_answer under stubs. 2 = it did not build."""
    cc = find_cc()
    if not cc:
        print("SKIP  no C compiler on PATH")
        return 0
    body = fn_body(sdw_src, "bool orb_sdw_glass_answer(bool yes)")
    if not body:
        print("FAIL orb_sdw.c: bool orb_sdw_glass_answer(bool yes) not found — the glue check is stale")
        return 1
    tmp = tempfile.mkdtemp()
    try:
        shutil.copy(HDR, tmp)
        open(os.path.join(tmp, "orb_sdw_core.c"), "w").write(core_src)
        open(os.path.join(tmp, "g.c"), "w").write(
            GLUE_HARNESS.replace("/*GLASS*/", "static bool orb_sdw_glass_answer(bool yes)\n" + body))
        exe = os.path.join(tmp, "g")
        flags = ["-Wall", "-Wextra", "-Werror", "-Wno-unused-function"] if strict else ["-w"]
        b = subprocess.run([cc, "-std=c99"] + flags + ["-I", tmp, os.path.join(tmp, "g.c"),
                            os.path.join(tmp, "orb_sdw_core.c"), "-o", exe], capture_output=True, text=True)
        if b.returncode != 0:
            print("FAIL COMPILE orb_sdw_glass_answer + stubs:\n" + b.stderr[-2000:])
            return 2
        r = subprocess.run([exe], capture_output=True, text=True)
        sys.stdout.write(r.stdout)
        return r.returncode
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# (name, file, old, new): each must turn this suite red.
MUTATIONS = [
    ("press inside the arm window counts", "core",
     "    if (yes && now - c->begin_ms < (int64_t)ORB_SDW_ARM_MS)\n        return false;",
     "    if (0)\n        return false;"),
    ("a turn is ignored instead of declining", "core",
     "    if (!yes) {\n        c->st = ORB_SDW_NONE;", "    if (!yes) {\n        return false;\n        c->st = ORB_SDW_NONE;"),
    ("the card never lapses", "core",
     "if (c->st == ORB_SDW_WAITING && now - c->begin_ms > (int64_t)ORB_SDW_TTL_MS)",
     "if (0)"),
    ("the door forgets the setup-boot rule", "core",
     "    if (!setup_boot)                 {", "    if (0)                 {"),
    ("the door forgets the confirm word", "core",
     "    else if (!confirm_ok(body, n))", "    else if (0)"),
    ("the serial verb forgets the setup-boot rule", "core",
     "    if (!setup_boot) return \"SDWIPE-NAK not-setup\";", ""),
    ("a second ask replaces the waiting card", "core",
     "    if (c->st == ORB_SDW_WAITING) return -1;", ""),
    ("no card at the boot keeps the request", "core",
     "        if (mount == ORB_SDW_MOUNT_NOCARD)     return clear(rec, \"no_card\", result);",
     "        if (mount == ORB_SDW_MOUNT_NOCARD)     return ORB_SDW_ACT_NONE;"),
    ("the CID compare is dropped", "core",
     "        if (memcmp(rec->cid, cid, ORB_SDW_CID_LEN) != 0)\n            return clear(rec, \"other_card\", result);",
     ""),
    ("the retry cap is dropped", "core",
     "        if (rec->tries >= ORB_SDW_RETRY_MAX)   return clear(rec, \"failed\", result);", ""),
    ("an unreadable card is formatted on request", "core",
     "        if (mount == ORB_SDW_MOUNT_UNREADABLE) return clear(rec, \"unreadable\", result);", ""),
    ("the CID is not stored before the format", "core",
     "        memcpy(rec->cid, cid, ORB_SDW_CID_LEN);", ""),
    ("every unreadable card is formatted", "sd",
     "static esp_err_t mount_now(void) { return mount_ladder(false); }",
     "static esp_err_t mount_now(void) { return mount_ladder(true); }"),
    ("the format starts before STARTED is stored", "sdw",
     "    const esp_err_t se = rec_store(&rec);\n    if (se != ESP_OK) {",
     "    const esp_err_t se = ESP_OK;\n    if (se != ESP_OK) {"),
    ("an unreadable card's CID is read for a fresh request", "sdw",
     "have = rec.st == ORB_SDW_REC_STARTED && orb_sd_raw_cid(cid) == ESP_OK;",
     "have = orb_sd_raw_cid(cid) == ESP_OK;"),
    ("the erase runs after the network is up", "main",
     "    orb_sdw_boot();\n#endif\n    orb_boot_overlay(\"ready\", 0, 0, 0);",
     "#endif\n    orb_boot_overlay(\"ready\", 0, 0, 0);"),
    ("the door is told it is always a setup boot", "net",
     "orb_sdw_door_answer(s_setup_boot, gate_is_json(req), body, n, &ans)",
     "orb_sdw_door_answer(true, gate_is_json(req), body, n, &ans)"),
    ("the serial verb is told it is always a setup boot", "net",
     'orb_sdw_serial_answer(s_setup_boot, vlen',
     'orb_sdw_serial_answer(true, vlen'),
    ("R6 fresh skips the press on any boot", "core",
     "    if (!fresh_chip) { *line = orb_sdw_serial(c, setup_boot, now); return 0; }\n", ""),
    ("R6 fresh skips the press outside a setup boot", "core",
     '    if (!setup_boot) { *line = "SDWIPE-NAK not-setup"; return 0; }\n    /* Not the boot', "    /* Not the boot"),
    ("R6 any operand is fresh", "core",
     '    if (strcmp(operand, "fresh") != 0) { *line = "SDWIPE-NAK bad"; return 0; }\n', ""),
    ("R6 fresh overrides a card that is up", "core",
     '    if (c->st == ORB_SDW_WAITING)   { *line = "SDWIPE-NAK busy"; return 0; }\n', ""),
    ("R6 a formatted header reads blank", "core",
     "        if (b[i] != 0xFF) return false;", "        if (b[i] == 0x00) return false;"),
    ("R6 a failed store leaves the clean slate confirmed", "sdw",
     "        orb_sdw_card_store_failed(&s_card);   /* R6: nothing stored, so nothing confirmed */\n", "\n"),
    ("R6 only page 0 is looked at", "sdw",
     "off += ORB_SDW_NVS_PAGE)", "off += p->size)"),
    ("R6 the verb is always told fresh", "sdw",
     "orb_sdw_serial_op(&s_card, setup_boot, s_fresh_chip, operand, t, &a)", "orb_sdw_serial_op(&s_card, setup_boot, true, operand, t, &a)"),
    ("R6 the bit is read after nvs is formatted", "main",
     "    orb_sdw_note_boot_flash();\n    esp_err_t ret = nvs_flash_init();", "    esp_err_t ret = nvs_flash_init();\n    orb_sdw_note_boot_flash();"),
    ("the erase door opens to everyone", "auth",
     '{ "/api/v1/setup/sdwipe",      ORB_AUTH_M_POST, ORB_AUTH_WIFI_SETUP }',
     '{ "/api/v1/setup/sdwipe",      ORB_AUTH_M_POST, ORB_AUTH_OPEN }'),
    ("the press stores before the core confirms", "sdw",
     "    if (!confirmed) return false;\n", "\n"),
    ("the setup screen reads injected presses", "view",
     "    const bool    press = knob_take_press();",
     "    const bool    press = knob_take_press() || input_router_take_press();"),
    ("a failed store leaves the card confirmed", "sdw-glue",
     "        orb_sdw_card_store_failed(&s_card);\n", "\n"),
    ("a failed store still answers yes", "sdw-glue",
     "        ESP_LOGI(TAG, \"SDWIPE-NAK store\");\n        return false;",
     "        ESP_LOGI(TAG, \"SDWIPE-NAK store\");\n        return true;"),
    ("store_failed does not end the card", "core",
     "    c->st = ORB_SDW_NONE;\n    c->end = ORB_SDW_END_FAILED;", "    c->end = ORB_SDW_END_FAILED;"),
    ("the PSRAM pin is dropped", "dfl",
     "\nCONFIG_FATFS_ALLOC_PREFER_EXTRAM=y\n", "\n"),
]


def find_cc():
    for cc in ("gcc", "cc", "clang"):
        if shutil.which(cc):
            return cc
    return None


def run_core(core_src, strict=True):
    """2 = the source did not build (a mutant that does not build proves nothing)."""
    cc = find_cc()
    if not cc:
        print("SKIP  no C compiler on PATH")
        return 0
    tmp = tempfile.mkdtemp()
    try:
        shutil.copy(HDR, tmp)
        open(os.path.join(tmp, "orb_sdw_core.c"), "w").write(core_src)
        open(os.path.join(tmp, "h.c"), "w").write(HARNESS)
        exe = os.path.join(tmp, "h")
        flags = ["-Wall", "-Wextra", "-Werror"] if strict else ["-w"]
        b = subprocess.run([cc, "-std=c99"] + flags + ["-I", tmp,
                            os.path.join(tmp, "h.c"), os.path.join(tmp, "orb_sdw_core.c"), "-o", exe],
                           capture_output=True, text=True)
        if b.returncode != 0:
            print("FAIL COMPILE orb_sdw_core.c + harness:\n" + b.stderr[-2000:])
            return 2
        r = subprocess.run([exe], capture_output=True, text=True)
        sys.stdout.write(r.stdout)
        return r.returncode
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


FILES = {
    "core": CORE,
    "sd": os.path.join(SD, "orb_sd.c"),
    "sdw": os.path.join(SD, "orb_sdw.c"),
    "main": os.path.join(ROOT, "main", "main.c"),
    "cmake": os.path.join(ROOT, "main", "CMakeLists.txt"),
    "dfl": os.path.join(ROOT, "sdkconfig.defaults"),
    "net": os.path.join(ROOT, "main", "net", "orb_net.c"),
    "auth": os.path.join(ROOT, "main", "net", "orb_auth.c"),
    "view": os.path.join(ROOT, "main", "setup", "setup_view.c"),
}


def texts():
    return {k: open(v).read() for k, v in FILES.items()}


def fn_body(src, sig):
    """The body of the function whose definition starts with `sig`, braces matched."""
    i = src.find(sig)
    if i < 0:
        return None
    j = src.index("{", i)
    depth = 0
    for k in range(j, len(src)):
        if src[k] == "{":
            depth += 1
        elif src[k] == "}":
            depth -= 1
            if depth == 0:
                return src[j:k + 1]
    return None


def main_tree_calls(name):
    """Files under main/ (other than orb_sd.c/.h, where they are defined) that call `name`."""
    out = []
    for dp, _, fs in os.walk(os.path.join(ROOT, "main")):
        for f in fs:
            if not f.endswith((".c", ".h")) or f in ("orb_sd.c", "orb_sd.h"):
                continue
            if re.search(r"\b" + name + r"\s*\(", open(os.path.join(dp, f), errors="replace").read()):
                out.append(f)
    return sorted(out)


def lints(t=None):
    """What a host build cannot see: the sources are registered, the pin is in the defaults,
    the core includes no ESP-IDF header (the harness compiles it verbatim), the formatting
    mount has one caller, the record is stored before the format, and the boot step runs on
    the normal boot before anything else can hold the card."""
    t = t or texts()
    rc = 0
    core = t["core"]
    if re.search(r'#include\s*[<"](esp_|freertos/|nvs)', core):
        print("FAIL orb_sdw_core.c includes an ESP-IDF header — it must stay host-compilable"); rc = 1
    cm = t["cmake"]
    for f in ("sd/orb_sdw_core.c", "sd/orb_sdw.c"):
        if '"%s"' % f not in cm:
            print("FAIL main/CMakeLists.txt does not build " + f); rc = 1
    dfl = t["dfl"]
    if not re.search(r"^CONFIG_FATFS_ALLOC_PREFER_EXTRAM=y$", dfl, re.M):
        print("FAIL sdkconfig.defaults does not pin CONFIG_FATFS_ALLOC_PREFER_EXTRAM=y — the "
              "format's 4 KB work buffer would land in internal RAM (ALWAYSINTERNAL=16384)"); rc = 1

    # -- the formatting mount: false on every mount, true in exactly one place --
    sd = t["sd"]
    if ".format_if_mount_failed = format_unreadable," not in sd:
        print("FAIL orb_sd.c: the mount config no longer takes format_if_mount_failed from "
              "the ladder's argument"); rc = 1
    if re.search(r"format_if_mount_failed\s*=\s*true", sd):
        print("FAIL orb_sd.c: a literal format_if_mount_failed = true formats every unreadable card"); rc = 1
    if "static esp_err_t mount_now(void) { return mount_ladder(false); }" not in sd:
        print("FAIL orb_sd.c: mount_now() must be mount_ladder(false) — an ordinary mount never formats"); rc = 1
    trues = re.findall(r"mount_ladder\(\s*true\s*\)", sd)
    unread = fn_body(sd, "esp_err_t orb_sd_format_unreadable(orb_sd_fmt_pct_t pct, void *ctx)") or ""
    if len(trues) != 1 or "mount_ladder(true)" not in unread:
        print("FAIL orb_sd.c: mount_ladder(true) must appear once, inside orb_sd_format_unreadable "
              "(found %d)" % len(trues)); rc = 1
    if "esp_vfs_fat_sdcard_format" in sd.replace(
            fn_body(sd, "esp_err_t orb_sd_format_mounted(orb_sd_fmt_pct_t pct, void *ctx)") or "", ""):
        print("FAIL orb_sd.c: esp_vfs_fat_sdcard_format* outside orb_sd_format_mounted"); rc = 1
    for name in ("orb_sd_format_mounted", "orb_sd_format_unreadable", "orb_sd_raw_cid"):
        who = main_tree_calls(name)
        if who != ["orb_sdw.c"]:
            print("FAIL %s is called from %s — the setup erase's boot step (orb_sdw.c) is its only "
                  "caller" % (name, who or "nowhere")); rc = 1

    # -- the boot step: STARTED is stored before the format; an unreadable card's CID is
    #    read only for a STARTED record --
    boot = fn_body(t["sdw"], "bool orb_sdw_boot(void)") or ""
    i_store = boot.find("const esp_err_t se = rec_store(&rec);")
    i_fmt = boot.find("orb_sd_format_mounted(erase_pct")
    i_bail = boot.find("if (se != ESP_OK) {")
    if min(i_store, i_fmt, i_bail) < 0 or not (i_store < i_bail < i_fmt):
        print("FAIL orb_sdw_boot: the STARTED record must be stored, and a failed store must bail, "
              "before the format starts"); rc = 1
    if "have = rec.st == ORB_SDW_REC_STARTED && orb_sd_raw_cid(cid) == ESP_OK;" not in boot:
        print("FAIL orb_sdw_boot: an unreadable card's CID is read only for a STARTED record"); rc = 1

    # -- main.c: the normal boot runs the step before display_init and before the jobs worker,
    #    the network and USB; the setup boot never does --
    mn = t["main"]
    setup = fn_body(mn, "static void setup_boot(void)") or ""
    app = re.sub(r"/\*.*?\*/|//[^\n]*", "", fn_body(mn, "void app_main(void)") or "", flags=re.S)
    if "orb_sdw_boot" in setup:
        print("FAIL main.c: the setup boot must not touch the card (sdw-design §4.3)"); rc = 1
    # v1.9.16 bench round 2 (R11): the setup branch runs a pending erase on the reset's own boot,
    # and a boot that touched the card restarts before the setup screen, so the setup boot that
    # serves the hotspot still never holds a mount (§4.3)
    sb = re.search(r"if \(orb_net_setup_boot\(\)\) \{([\s\S]*?)setup_boot\(\);", app)
    if not sb or not re.search(r"if \(orb_sdw_boot\(\)\) \{\s*orb_restart_note\([^;]*\);\s*esp_restart\(\);",
                                sb.group(1)):
        print("FAIL main.c: the setup branch must erase a pending card and restart clean before "
              "setup_boot()"); rc = 1
    app = app.replace(sb.group(1), "") if sb else app      # the normal boot's order below
    k = app.find("orb_sdw_boot();")
    order = [app.find(x) for x in ("orb_net_setup_boot()", "orb_sdw_boot();", "display_init()",
                                    "orb_jobs_start()", "orb_net_start()", "orb_sd_init()")]
    if k < 0 or min(order) < 0 or order != sorted(order):
        print("FAIL main.c: orb_sdw_boot() must run after the setup-boot branch and before "
              "display_init, orb_jobs_start, orb_net_start and orb_sd_init"); rc = 1

    # -- the doors (sdw-design §2, §4): both hand the real setup-boot flag to the core, the
    #    route is in both tables with the WIFI_SETUP class, and only the physical knob on the
    #    setup screen can store a request --
    net = t["net"]
    door = fn_body(net, "static esp_err_t h_setup_sdwipe(httpd_req_t *req)") or ""
    if "orb_sdw_door_answer(s_setup_boot, gate_is_json(req), body, n, &ans)" not in door:
        print("FAIL h_setup_sdwipe must hand orb_sdw_door_answer the real s_setup_boot and Content-Type"); rc = 1
    if 'ESP_LOGI(TAG, "%s", orb_sdw_serial_answer(s_setup_boot, vlen < strlen(line) ? operand : NULL));' not in net:
        print("FAIL the SDWIPE verb must hand orb_sdw_serial_answer the real s_setup_boot and its operand"); rc = 1
    # -- R6: the fresh-chip bit is read once, from the default nvs partition's page headers,
    #    before app_main formats it; nothing else sets it --
    sdw_code = re.sub(r"/\*.*?\*/", "", t["sdw"], flags=re.S)
    nb = fn_body(t["sdw"], "void orb_sdw_note_boot_flash(void)") or ""
    if sdw_code.count("s_fresh_chip =") != 1 or "s_fresh_chip = blank;" not in nb or \
            'esp_partition_find_first(ESP_PARTITION_TYPE_DATA, ESP_PARTITION_SUBTYPE_DATA_NVS, "nvs")' not in nb or \
            "off += ORB_SDW_NVS_PAGE" not in nb or "orb_sdw_blank(hdr, sizeof hdr)" not in nb:
        print("FAIL R6: s_fresh_chip must be set only by orb_sdw_note_boot_flash, from every page header of `nvs`"); rc = 1
    # F9 (v1.9.16c bench): a blank `nvs` after a factory reset's boot is not a chip erase, and
    # the line says so: the restart note (setup erase / factory reset) picks the words.
    if 'strstr(last, "factory reset")' not in nb or "after a factory reset (not a chip erase)" not in nb or \
            nb.find("const char *last = orb_restart_last();") < 0:
        print("FAIL F9: orb_sdw_note_boot_flash must not call a factory reset's blank nvs a full chip erase"); rc = 1
    ia, ib = app.find("orb_sdw_note_boot_flash();"), app.find("nvs_flash_init()")
    if ia < 0 or ib < 0 or ia > ib or main_tree_calls("orb_sdw_note_boot_flash") != ["main.c", "orb_sdw.c", "orb_sdw.h"]:
        print("FAIL R6: orb_sdw_note_boot_flash() must run once, in app_main, before nvs_flash_init()"); rc = 1
    if '{ .uri = "/api/v1/setup/sdwipe", .method = HTTP_POST, .handler = h_setup_sdwipe },' not in net:
        print("FAIL orb_net.c does not register POST /api/v1/setup/sdwipe"); rc = 1
    if not re.search(r'\{\s*"/api/v1/setup/sdwipe",\s*ORB_AUTH_M_POST,\s*ORB_AUTH_WIFI_SETUP\s*\}', t["auth"]):
        print("FAIL orb_auth.c ROUTES[]: /api/v1/setup/sdwipe must be POST WIFI_SETUP"); rc = 1
    view = t["view"]
    if "input_router" in view or "knob_take_press()" not in view:
        print("FAIL setup_view.c must read the knob driver itself, never input_router (an injected "
              "press must not answer the erase card)"); rc = 1
    if [f for f in main_tree_calls("orb_sdw_glass_answer") if f not in ("orb_sdw.c", "orb_sdw.h")] != ["setup_view.c"]:
        print("FAIL orb_sdw_glass_answer is called from %s — the setup screen's knob is its one caller"
              % main_tree_calls("orb_sdw_glass_answer")); rc = 1
    sa = fn_body(t["sdw"], "const char *orb_sdw_serial_answer(bool setup_boot, const char *operand)") or ""
    if main_tree_calls("orb_sdw_rec_requested") != ["orb_sdw.c", "orb_sdw_core.c", "orb_sdw_core.h"] or \
            t["sdw"].count("orb_sdw_rec_requested(") != 3 or \
            "orb_sdw_rec_requested(&rec);" not in (fn_body(t["sdw"], "esp_err_t orb_sdw_request(bool from_reset)") or "") or \
            main_tree_calls("orb_sdw_request") != ["orb_net.c", "orb_sdw.c", "orb_sdw.h"] or \
            "orb_sdw_request(true)" not in (fn_body(net, "static void reset_wipe_owned(void)") or "") or \
            "orb_sdw_rec_requested(&rec);" not in (fn_body(t["sdw"], "bool orb_sdw_glass_answer(bool yes)") or "") or \
            not (-1 < sa.find("if (!store) return a;") < sa.find("orb_sdw_rec_requested(&rec);")):
        print("FAIL a request may be stored only by the confirmed press, R6's confirmed clean slate, or the "
              "deferred factory reset (v1.9.16, owner: a reset orb is a new orb)"); rc = 1
    if not (-1 < sa.find("if (e != ESP_OK) {") < sa.find("orb_sdw_card_store_failed(&s_card);   /* R6") < sa.find('return "SDWIPE-NAK store";')):
        print("FAIL R6: a clean-slate yes that could not be stored must end the card failed and say NAK store"); rc = 1
    if "s_fresh_chip, operand" not in sa:
        print("FAIL R6: the serial answer must hand the core this boot's fresh-chip bit"); rc = 1
    ga = fn_body(t["sdw"], "bool orb_sdw_glass_answer(bool yes)") or ""
    if ga.find("if (!confirmed) return false;") < 0 or ga.find("if (!confirmed) return false;") > ga.find("orb_sdw_rec_requested(&rec);"):
        print("FAIL orb_sdw_glass_answer stores a request before (or without) the core's confirm"); rc = 1
    if not rc:
        print("ok    lints: core is host-pure and built, the PSRAM pin is in sdkconfig.defaults, "
              "the formatting mount has one caller, STARTED is stored first, the step runs first, the doors pass the real setup flag and only the physical knob stores a request")
    return rc


def run_all():
    rc = run_core(open(CORE).read())
    if rc == 0:
        t = texts()
        rc = run_glue(t["sdw"], t["core"])
    if rc == 0:
        rc = lints()
    return rc


def mutations():
    rc = 0
    base = texts()
    for name, which, old, new in MUTATIONS:
        key = "sdw" if which == "sdw-glue" else which
        src = base[key]
        if src.count(old) != 1:
            print("FAIL mutation %r: stale anchor (found %dx, want 1)" % (name, src.count(old)))
            rc = 1
            continue
        with open(os.devnull, "w") as dn:
            saved = sys.stdout
            sys.stdout = dn
            try:
                t = dict(base)
                t[key] = src.replace(old, new, 1)
                if which == "core":
                    r = run_core(t["core"], strict=False)
                elif which == "sdw-glue":
                    r = run_glue(t["sdw"], t["core"], strict=False)
                else:
                    r = lints(t)
            finally:
                sys.stdout = saved
        if r == 2:
            print("FAIL mutation %r does not build — it proves nothing" % name)
            rc = 1
        elif r == 0:
            print("FAIL mutation %r SURVIVED" % name)
            rc = 1
        else:
            print("ok    mutation %r caught" % name)
    print("mutations: %d planted, %s" % (len(MUTATIONS), "all caught" if rc == 0 else "SOME ESCAPED"))
    return rc


if __name__ == "__main__":
    if "--mutations" in sys.argv:
        sys.exit(mutations())
    sys.exit(run_all())
