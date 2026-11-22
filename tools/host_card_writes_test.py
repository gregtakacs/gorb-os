#!/usr/bin/env python3
"""Bench check for the open-writes count and the USB disk-mode lock-out (ruling 2026-11-18).

    python3 tools/host_card_writes_test.py
    python3 tools/host_card_writes_test.py --mutations   # every mutant must bite

USB disk mode unmounts /sd to hand the raw volume to a host. With FATFS_FS_LOCK=0 an
unmount under a writer that holds a file open across card-mutex holds loses the clusters
its temp file already took: the host sees lost chains, the writer's next write answers
EBADF, and its cleanup unlink does nothing. The card mutex does not cover that writer —
it is deliberately free between the writer's pieces. The owner's ruling closes the hole
at the door instead: while any write is open, the disk press and the arm press are both
refused with the reason the dial shows ("card busy: copying"), and the owner presses
again when the copy has landed.

Checked here, in that order:

1. THE COUNT AND THE DECISION, compiled from orb_sd.c's real code (host_fm_path_test.py's
   lift-and-compile approach — no helper file moved: the shipped code stays one
   translation unit and the suite lifts the state block, the three API functions, the
   static handover helpers, orb_sd_hand_to_usb/hand_back and the claim line whole).
   begin/end balance; the handover refused while a write is open with NOTHING unmounted
   and the count untouched; the handover allowed at zero with every begin after it false;
   a failed handover undoing the mark so writers resume; the disk BOOT claim still able
   to hand over (the boot path holds no writes); end below zero clamping at 0 and
   ESP_LOGE-ing exactly once. And, lifted from orb_photo.c verbatim (gal7-2): the
   gallery's cache writer and the migration's save — under the hand-over's mark the save
   answers false and the card does not move at all (no temp opened, no write, no rename,
   nothing noted, the v1 file byte for byte as found); at rest it is exactly one rename
   and one note, and it is the same single call whether the pass upgraded the cache or
   re-walked the card — one write, both branches, no second term anywhere.

2. A TEXT LINT over every wired writer: every orb_sd_write_begin() call site has an
   orb_sd_write_end() on each return path of that function (a guarded begin's own refusal
   return exempt; the two upload openers and the file manager's open hand their claim to
   their closers, and every orb_sd_unlock() of a closer must have its end at its heel).
   Plus the handover refusal's structure, the MSC press's shape (refuse on a busy card,
   arm and reboot on an idle one — the window belongs to the claim boot alone, owner
   ruling 2026-11-19), the boot claim's mark and the networkless disk boot, and the
   !CONFIG stubs.

3. MUTATIONS: one per writer deleting an end, plus removing the refusal, the mark, the
   undo, the clamp and the arm guard, and re-opening the live handover at the press, and
   gal7-2's five on the migration's ride through the funnel — the door's ask, the forced
   save, the funnel route, a nested hold, the 17th album recursing — none may survive.

The lifts fail LOUDLY if the code they extract has moved: a lift that silently came back
empty would keep reporting green while testing nothing.
"""
import hashlib, io, os, re, subprocess, sys
from contextlib import redirect_stdout

ROOT = (sys.argv[sys.argv.index("--root") + 1] if "--root" in sys.argv
        else os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
P = lambda *a: os.path.join(ROOT, *a)
SD_C, SD_H = P("main", "sd", "orb_sd.c"), P("main", "sd", "orb_sd.h")
MSC_C = P("main", "usb", "orb_usb_msc.c")
THEME_C = P("main", "art", "orb_theme.c")
INSTALL_C = P("main", "app", "orb_app_install.c")
BLOB_C = P("main", "app", "orb_app_blob.c")
PHOTO_C = P("main", "gallery", "orb_photo.c")
HTTP_C = P("main", "gallery", "orb_photo_http.c")
MAIN_C = P("main", "main.c")
for p in (SD_C, SD_H, MSC_C, THEME_C, INSTALL_C, BLOB_C, PHOTO_C):
    if not os.path.exists(p):
        sys.exit("missing " + p + " — the lifts below have no fallback")


def lift(text, pattern, where):
    m = re.search(pattern, text, re.S)
    if not m:
        sys.exit("could not lift %r from %s — did the code move? Dying here is the "
                 "point: an empty lift would keep this suite green while testing a "
                 "copy that no longer ships." % (pattern[:60], where))
    return m.group(0)


FN = r"[\s\S]*?\n\}"                      # up to the first line-initial closing brace

LIFTS = {
    "STATE": (SD_C, r"static portMUX_TYPE s_wr_mx[\s\S]*?s_wr_underflow_logged;[^\n]*"),
    "BEGIN": (SD_C, r"bool orb_sd_write_begin\(void\)\n\{" + FN),
    "END":   (SD_C, r"void orb_sd_write_end\(void\)\n\{" + FN),
    "WOPEN": (SD_C, r"int orb_sd_writes_open\(void\)\n\{" + FN),
    "BEING": (SD_C, r"static bool wr_being_handed\(void\)\n\{" + FN),
    "DEC":   (SD_C, r"static esp_err_t hand_take_decision\(void\)\n\{" + FN),
    "UNDO":  (SD_C, r"static void hand_undo\(void\)\n\{" + FN),
    "CLAIM": (SD_C, r"void orb_sd_usb_claim\(void\)[^\n]*\n"),
    "HAND":  (SD_C, r"esp_err_t orb_sd_hand_to_usb\(orb_sd_raw_card_t \*out_card\)\n\{" + FN),
    "BACK":  (SD_C, r"\nvoid orb_sd_hand_back\(void\)\n\{" + FN),
    # gal7-2: the gallery's cache writer and the migration's save, lifted from orb_photo.c
    # the same way — the shipped code stays one translation unit. The pair is what the
    # migration rides: refused at the door it writes NOTHING, at rest it costs one rename.
    "GWRITE": (PHOTO_C, r"static bool pb_write\(const char \*path[\s\S]*?\)\n\{" + FN),
    "GSAVE": (PHOTO_C, r"static bool gal_index_save\(void\)\n\{" + FN),
}


def lifts_of(sd_src, photo_src):
    out = {}
    for k, (f, rx) in LIFTS.items():
        out[k] = lift(photo_src if f == PHOTO_C else sd_src, rx, f)
    for k in ("BEGIN", "END", "WOPEN", "DEC", "UNDO", "HAND", "GWRITE", "GSAVE"):
        if len(out[k]) < (200 if k.startswith("G") else 120):
            sys.exit("the lift of %s is %d bytes — too short to be the shipped code"
                     % (k, len(out[k])))
    # The atomic section is a portMUX and never the card mutex: a writer may call begin
    # while holding the mutex, and a critical section that waits on a mutex deadlocks.
    for k in ("STATE", "BEGIN", "END", "WOPEN", "BEING", "DEC", "UNDO"):
        if "orb_sd_lock" in out[k]:
            sys.exit("the lifted %s touches orb_sd_lock — the count's atomic section is a "
                     "portMUX precisely because the card mutex can be the very thing the "
                     "caller holds" % k)
    return out


# --------------------------------------------------------------------------- C harness
HARNESS = r'''
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <unistd.h>
typedef int esp_err_t;
#define ESP_OK 0
#define ESP_FAIL (-1)
#define ESP_ERR_NO_MEM 0x101
#define ESP_ERR_INVALID_ARG 0x102
#define ESP_ERR_INVALID_STATE 0x103
#define ESP_ERR_NOT_FOUND 0x105
#define ESP_ERR_NOT_SUPPORTED 0x106
#define ESP_ERR_TIMEOUT 0x107
typedef int sdspi_dev_handle_t;
typedef struct { struct { unsigned capacity; unsigned short sector_size; } csd;
                 struct { char name[16]; } cid;
                 int is_mmc; unsigned ocr; int max_freq_khz; } sdmmc_card_t;
typedef void *orb_sd_raw_card_t;
#define ORB_SD_BASE "/sd"
#define CONFIG_ORB_SD_SPI_MAX_KHZ 20000
typedef int portMUX_TYPE;
#define portMUX_INITIALIZER_UNLOCKED 0
#define portENTER_CRITICAL(m) ((void)(m))
#define portEXIT_CRITICAL(m) ((void)(m))
static const char *TAG = "orb_sd";
static int g_erc, g_wrc;
#define ESP_LOGE(...) (g_erc++)
#define ESP_LOGW(...) (g_wrc++)
#define ESP_LOGI(...) (void)0
static const char *esp_err_to_name(esp_err_t e) { (void)e; return "fake"; }

static bool s_usb_owns;                     /* the shipped file declares it; so does this */
static int fails;

/* ---- fakes for everything the lifted hand-over reaches ---- */
static int g_lock, g_lock_max, g_lock_viol;
static void orb_sd_lock(void)   { if (++g_lock > g_lock_max) g_lock_max = g_lock;
                                  if (g_lock != 1) g_lock_viol++; }
static void orb_sd_unlock(void) { if (--g_lock < 0) { g_lock = 0; g_lock_viol++; } }
static int g_unm, g_unmount_rc;
static sdmmc_card_t *g_unm_card_last;
static esp_err_t esp_vfs_fat_sdcard_unmount(const char *p, sdmmc_card_t *c)
{ (void)p; g_unm++; g_unm_card_last = c; return (esp_err_t)g_unmount_rc; }
static int g_att, g_attach_rc, g_log_card, g_rmdev, g_hostdeinit;
static sdmmc_card_t fake_card;
static esp_err_t raw_attach_at_khz(uint32_t khz, sdmmc_card_t **out)
{ (void)khz; g_att++; if (g_attach_rc != 0) return (esp_err_t)g_attach_rc;
  *out = &fake_card; return ESP_OK; }
#define log_card(card, verb) do { (void)(card); (void)(verb); g_log_card++; } while (0)
static esp_err_t sdspi_host_remove_device(sdspi_dev_handle_t d) { (void)d; g_rmdev++; return ESP_OK; }
static esp_err_t sdspi_host_deinit(void) { g_hostdeinit++; return ESP_OK; }

/* the shipped state and functions, verbatim: */
@STATE@
static sdmmc_card_t *s_card;
static esp_err_t s_last_err;
static sdmmc_card_t *s_raw_card;
static sdspi_dev_handle_t s_raw_dev = -1;
static bool s_raw_host_inited;
static bool s_mounted;
@BEGIN@
@END@
@WOPEN@
@BEING@
@DEC@
@UNDO@
@CLAIM@
@HAND@
@BACK@

/* ---- gal7-2: the gallery's cache writer and the migration's save, lifted like the
 * rest. The card here is a host directory; the point is the WRITE COUNT and the door:
 * under the hand-over mark the save answers false and touches NOTHING, at rest it is
 * exactly one rename, and the refusal happens before the first file call. ---- */
static char g_idx[256];                          /* the cache's index.bin, on the host disc */
static int g_note;                               /* orb_sd_note_write's calls */
static void orb_sd_note_write(void) { g_note++; }
static int f_exists(const char *p) { struct stat st; return stat(p, &st) == 0; }
static size_t f_size(const char *p) { struct stat st; return stat(p, &st) == 0 ? (size_t)st.st_size : (size_t)-1; }
static void f_plant(const char *p)               /* 64 bytes of 0x5A: the v1 file, as found */
{
    unsigned char b[64];
    memset(b, 0x5A, sizeof b);
    FILE *f = fopen(p, "wb");
    if (!f) { perror(p); exit(2); }
    fwrite(b, 1, sizeof b, f);
    fclose(f);
}
static int f_is_planted(const char *p)
{
    unsigned char b[64];
    FILE *f = fopen(p, "rb");
    if (!f) return 0;
    const size_t n = fread(b, 1, sizeof b, f);
    fclose(f);
    unsigned char e[64];
    memset(e, 0x5A, sizeof e);
    return n == 64 && memcmp(b, e, 64) == 0;
}
static int f_is_saved(const char *p)             /* the pack stub's own 64-byte payload */
{
    unsigned char b[64];
    FILE *f = fopen(p, "rb");
    if (!f) return 0;
    const size_t n = fread(b, 1, sizeof b, f);
    fclose(f);
    if (n != 64 || b[0] != 0xA5) return 0;
    for (size_t i = 1; i < 64; i++)
        if (b[i] != (unsigned char)(0xA5 ^ (int)i)) return 0;
    return 1;
}
typedef struct { uint32_t count, generation, cap; void *rows; } gal_index_t;
static gal_index_t gal_ix;                       /* the stubs below never read past it */
static size_t gal_index_size(const gal_index_t *ix) { (void)ix; return 64; }
static size_t gal_index_pack(const gal_index_t *ix, uint8_t *buf, size_t cap)
{ (void)ix; for (size_t i = 0; i < cap; i++) buf[i] = (uint8_t)(0xA5 ^ (int)i); return cap; }
#define GAL_LEAF_INDEX   "index.bin"
#define GAL_SCRATCH_FLAGS 0
static char *gal_cache_file(char *b, size_t n, const char *leaf)
{ (void)leaf; snprintf(b, n, "%s", g_idx); return b; }
static int ix_depth, ix_viol;                    /* the index lock: nested = violation */
#define ix_lock()   do { if (++ix_depth > 1) ix_viol++; } while (0)
#define ix_unlock() do { if (--ix_depth < 0) ix_viol++; } while (0)
static int g_halloc;
static void *heap_caps_malloc(size_t n, int f) { (void)f; g_halloc++; return malloc(n); }
static void heap_caps_free(void *p) { free(p); }
static unsigned long long g_clock;
static unsigned long long fx_clock(void) { return ++g_clock; }
#define PB_O_RDWR_ALL (O_RDWR | O_CREAT | O_TRUNC)
/* the file calls, counted: the shape of the refusal reads off these. The macro's own
 * `open`/`write`/... tokens are blue-painted to the libc calls they name. */
static int g_opens, g_writes, g_closes, g_unlinks, g_renames;
#define open(P, F, M)    (g_opens++, open(P, F, M))
#define write(FD, B, N)  (g_writes++, write(FD, B, N))
#define close(FD)        (g_closes++, close(FD))
#define unlink(P)        (g_unlinks++, unlink(P))
#define rename(A, B)     (g_renames++, rename(A, B))

@GWRITE@
@GSAVE@

static void rst(void)
{
    s_writes_open = 0; s_being_handed = false; s_wr_underflow_logged = false;
    s_usb_owns = false; s_mounted = false; s_card = NULL;
    s_raw_card = NULL; s_raw_dev = -1; s_raw_host_inited = false;
    g_erc = g_wrc = g_lock = g_lock_max = g_lock_viol = 0;
    g_unm = g_unmount_rc = g_att = g_attach_rc = g_log_card = g_rmdev = g_hostdeinit = 0;
    g_note = g_opens = g_writes = g_closes = g_unlinks = g_renames = 0;
    ix_depth = ix_viol = g_halloc = 0;
}
#define WANT(cond, what) do { if (!(cond)) { fails++; printf("FAIL %s\n", what); } \
                              else puts("ok   " what); } while (0)

int main(void)
{
    mkdir("/tmp/orb_card_writes_scratch", 0777);
    snprintf(g_idx, sizeof g_idx, "%s", "/tmp/orb_card_writes_scratch/index.bin");
    char g_tmp[288];
    snprintf(g_tmp, sizeof g_tmp, "%s.tmp", g_idx);
    puts("== the count's balance, and its underflow clamp ==");
    rst();
    WANT(orb_sd_writes_open() == 0, "quiet boot: nothing open");
    WANT(orb_sd_write_begin(), "begin at rest answers true");
    WANT(orb_sd_writes_open() == 1, "the begin counted");
    orb_sd_write_end();
    WANT(orb_sd_writes_open() == 0, "the end counted back");
    orb_sd_write_end();
    WANT(orb_sd_writes_open() == 0, "an end below zero clamps at 0");
    WANT(g_erc == 1, "and the clamp says it exactly once");
    orb_sd_write_end();
    WANT(g_erc == 1, "a second underflow stays quiet");

    puts("== the handover refused while a write is open ==");
    rst();
    s_mounted = true; s_card = &fake_card;
    orb_sd_write_begin();
    orb_sd_raw_card_t out = NULL;
    WANT(orb_sd_hand_to_usb(&out) == ESP_ERR_INVALID_STATE,
         "the press reads ESP_ERR_INVALID_STATE");
    WANT(g_unm == 0, "nothing was unmounted");
    WANT(g_att == 0 && !s_usb_owns, "nothing was attached, the card stays the dial's");
    WANT(orb_sd_writes_open() == 1, "the refused handover changed no count");
    WANT(orb_sd_write_begin(), "and writers may still begin (nothing was marked)");
    orb_sd_write_end();

    puts("== the decision marks; a second one is refused; the undo frees the card ==");
    rst();
    WANT(hand_take_decision() == ESP_OK, "decision at zero succeeds");
    WANT(!orb_sd_write_begin(), "every begin after the decision is false");
    WANT(hand_take_decision() == ESP_ERR_INVALID_STATE, "a second decision is refused");
    WANT(orb_sd_hand_to_usb(&out) == ESP_ERR_INVALID_STATE, "as is a second handover");
    hand_undo();
    WANT(orb_sd_write_begin(), "the undo lets writers back in");
    orb_sd_write_end();

    puts("== the handover at zero: unmount, claim, and begins stay shut ==");
    rst();
    s_mounted = true; s_card = &fake_card;
    WANT(orb_sd_hand_to_usb(&out) == ESP_OK, "the press lands");
    WANT(g_unm == 1 && g_unm_card_last == &fake_card, "the mounted volume came down");
    WANT(s_card == NULL && !s_mounted, "the mount table says gone");
    WANT(g_att == 1 && out == (orb_sd_raw_card_t)&fake_card, "the raw card reached the caller");
    WANT(g_log_card == 1, "and the hand-over was logged");
    WANT(g_lock == 0 && g_lock_viol == 0, "the card mutex balanced across it");
    WANT(!orb_sd_write_begin(), "no write begins on a handed card");
    WANT(wr_being_handed(), "success keeps the being-handed mark (exit is a reboot)");

    puts("== a failed handover returns the card to the dial ==");
    rst();
    s_mounted = true; s_card = &fake_card; g_unmount_rc = ESP_FAIL;
    WANT(orb_sd_hand_to_usb(&out) == ESP_FAIL, "the unmount's own error comes back");
    WANT(!s_usb_owns, "the claim rolled back");
    WANT(orb_sd_write_begin(), "writers resume after the failed unmount");
    orb_sd_write_end();
    rst();
    s_mounted = true; s_card = &fake_card; g_attach_rc = ESP_ERR_TIMEOUT;
    WANT(orb_sd_hand_to_usb(&out) == ESP_ERR_TIMEOUT, "a socket with no card answers timeout");
    WANT(g_att == 3, "down the whole speed ladder");
    WANT(!s_usb_owns, "and the card was not claimed");
    WANT(orb_sd_write_begin(), "writers resume after a failed attach too");
    orb_sd_write_end();

    puts("== hand_back (the start-failure path) clears claim and mark together ==");
    rst();
    s_mounted = true; s_card = &fake_card;
    WANT(orb_sd_hand_to_usb(&out) == ESP_OK, "a handover to take back");
    s_raw_card = calloc(1, sizeof *s_raw_card);
    s_raw_dev = 3; s_raw_host_inited = true;
    orb_sd_hand_back();
    WANT(s_raw_card == NULL && g_rmdev == 1 && g_hostdeinit == 1, "the raw card was laid down");
    WANT(!s_usb_owns && !wr_being_handed(), "claim and mark are both gone");
    WANT(orb_sd_write_begin(), "writers resume after the failure path");
    orb_sd_write_end();

    puts("== the boot claim hands over with the card never mounted, and refuses begins ==");
    rst();
    orb_sd_usb_claim();
    WANT(!orb_sd_write_begin(), "a claimed card admits no new write");
    WANT(orb_sd_hand_to_usb(&out) == ESP_OK, "and the claimed boot's own hand-over still lands");
    WANT(g_unm == 0 && g_att == 1, "it unmounted nothing (nothing was mounted) and attached");

    puts("== gal7-2: the migration's save at the closed door writes NOTHING ==");
    rst();
    f_plant(g_idx);                              /* the v1 cache, as the mount found it */
    hand_take_decision();                        /* the press decided: every begin is refused */
    WANT(!gal_index_save(), "the save answers false — the migration waits, it did not break");
    WANT(g_opens == 0, "the refusal precedes every file call: no temp was even opened");
    WANT(g_writes == 0 && g_renames == 0 && g_unlinks == 0,
         "not one write, rename or unlink reached the card");
    WANT(f_is_planted(g_idx), "the v1 file stands byte for byte");
    WANT(!f_exists(g_tmp), "and no .tmp was left behind");
    WANT(orb_sd_writes_open() == 0, "the refused begin counted nothing");
    WANT(g_note == 0, "and the idle gate never heard of a mutation that never happened");
    WANT(ix_depth == 0 && ix_viol == 0, "the index lock balanced, and never nested");

    puts("== gal7-2: at rest the same save is ONE declared write, both branches ==");
    rst();
    f_plant(g_idx);
    WANT(gal_index_save(), "at rest the save lands");
    WANT(g_renames == 1, "exactly one rename: index.bin is one write");
    WANT(g_unlinks == 1, "the old file was unlinked once — the rename's own pair");
    WANT(f_is_saved(g_idx), "and the payload is the packer's, whole");
    WANT(!f_exists(g_tmp), "the temp never outlives the rename");
    WANT(orb_sd_writes_open() == 0, "begin and end balanced across the funnel");
    WANT(g_note == 1, "the card notes one mutation");
    WANT(g_halloc == 1, "one PSRAM-sized buffer for the whole file");
    WANT(ix_depth == 0 && ix_viol == 0,
         "the pack's lock lapses before the funnel: no index lock spans card I/O");
    /* an upgrade and a re-walk reach this one call from different branches; one call,
     * one rename — the second save is a second single rename, never a burst. */
    WANT(gal_index_save(), "the other branch's save, the same single call");
    WANT(g_renames == 2 && orb_sd_writes_open() == 0,
         "one write whether it is an upgrade or a re-walk: no second term anywhere");

    return fails != 0;
}
'''


def build_and_run(sd_src, photo_src):
    frag = lifts_of(sd_src, photo_src)
    src = HARNESS
    for k, v in frag.items():
        src = src.replace("@" + k + "@", "\n" + v.strip("\n") + "\n")
    if re.search(r"@[A-Z]+@", src):
        sys.exit("leftover token in the harness:\n"
                 + "\n".join(l for l in src.split("\n") if re.search(r"@[A-Z]+@", l))[:400])
    binroot = "/tmp/orb_card_writes_" + hashlib.md5(
        (sd_src + photo_src).encode()).hexdigest()[:10]
    open(binroot + ".c", "w").write(src)
    cc = subprocess.run(["gcc", "-O1", "-Wall", "-Wextra", "-Wno-unused-function",
                         "-o", binroot + ".out", binroot + ".c"],
                        capture_output=True, text=True)
    if cc.returncode:
        print("FAIL the lifted hand-over does not compile on the host:")
        print(cc.stderr[-3000:])
        return 1, cc.stderr
    r = subprocess.run([binroot + ".out"], capture_output=True)
    return r.returncode, r.stdout.decode("utf-8", "backslashreplace")


# --------------------------------------------------------------------------- text lints
def strip_comments(text):
    t = re.sub(r"/\*[\s\S]*?\*/", lambda m: re.sub(r"[^\n]", " ", m.group(0)), text)
    return re.sub(r"//[^\n]*", "", t)


def _depths(lines):
    depths, d = [], 0
    for ln in lines:
        depths.append(d)
        d += ln.count("{") - ln.count("}")
    return depths


def cbody(text, name):
    """(base line, lines, per-line brace depth) of the function named `name`; None when
    there is no such definition — every caller dies rather than skipping the check."""
    m = re.search(r"(?:^|\n)[A-Za-z_][\w \t\*]*\b" + re.escape(name) + r"\s*\([^;{]*?\)\s*\{",
                  text)
    if m is None:
        return None
    i = text.index("{", m.start())
    depth, j = 0, i
    while j < len(text):
        if text[j] == "{":
            depth += 1
        elif text[j] == "}":
            depth -= 1
            if depth == 0:
                break
        j += 1
    lines = text[i:j + 1].split("\n")
    return text[:i].count("\n"), lines, _depths(lines)


BEGIN_CALL = re.compile(r"\borb_sd_write_begin\s*\(")
END_CALL = re.compile(r"\borb_sd_write_end\s*\(")
RETURN_RE = re.compile(r"\breturn\b")
LOCK_LINE = re.compile(r"\borb_sd_unlock\s*\(")


def lint_writer(where, text, fname, closers, note):
    """The path rule over the writer's begin function: every return after a successful
    begin has an end that dominates it — a call at the return's own brace depth or
    shallower, between. A guarded `if (!orb_sd_write_begin()) return ...` never claimed,
    so the refusal inside the guard's own statement is exempt; the last-step `return
    ESP_OK` of an opener is the hand-off to its closers, checked next."""
    body = cbody(text, fname)
    if body is None:
        return ["no %s definition in %s — this lint has nothing to check, which means it "
                "silently stopped working" % (fname, where)]
    base, lines, depths = body
    begins = [k for k, l in enumerate(lines) if BEGIN_CALL.search(l)]
    if len(begins) != 1:
        return ["%s: %s carries %d orb_sd_write_begin calls; this rule is one claim per "
                "writer (%s)" % (where, fname, len(begins), note)]
    b0 = begins[0]
    guarded = re.search(r"\bif\s*\([^;]*orb_sd_write_begin", lines[b0]) is not None
    guard_close = None
    if guarded:
        if RETURN_RE.search(lines[b0]):
            guard_close = b0
        elif lines[b0].rstrip().endswith("{"):
            guard_close = next((k - 1 for k in range(b0 + 1, len(lines))
                                if depths[k] <= depths[b0]), len(lines) - 1)
    bad = []
    for k in range(b0 + 1, len(lines)):
        if not RETURN_RE.search(lines[k]) or (guard_close is not None and k <= guard_close):
            continue
        covered = any(END_CALL.search(lines[j]) and depths[j] <= depths[k]
                      for j in range(b0 + 1, k))
        if covered or (closers and "ESP_OK" in lines[k]):
            continue
        bad.append("%s:%d: %s: a return path past orb_sd_write_begin() that no "
                   "orb_sd_write_end() covers" % (where, base + k + 1, note))
    return bad


def lint_closer(where, text, fname):
    """The pair rule for a closer (the upload/file-manager function an opener's claim is
    handed to): every orb_sd_unlock() has its orb_sd_write_end() at its heel — within the
    next few lines, with no return cutting in — because the claim must lift exactly where
    the card mutex goes back, never a branch later."""
    body = cbody(text, fname)
    if body is None:
        return ["no %s definition in %s" % (fname, where)]
    base, lines, _d = body
    bad = []
    for k, ln in enumerate(lines):
        if not LOCK_LINE.search(ln):
            continue
        end = ret = None
        for j in range(k, min(k + 7, len(lines))):
            if END_CALL.search(lines[j]):
                end = j
                break
            if j > k and RETURN_RE.search(lines[j]):
                ret = j
                break
        if end is None:
            bad.append("%s:%d: %s gives the card back with no orb_sd_write_end() at its "
                       "heel%s" % (where, base + k + 1, fname,
                                   " (a return cuts in first)" if ret is not None else ""))
    if not any(END_CALL.search(l) for l in lines):
        bad.append("%s: %s never ends the claim its opener began" % (where, fname))
    return bad


# (file, begin function, closer functions or None, human note)
UNITS = [
    ("main/sd/orb_sd.c",           "orb_sd_fm_write_open",  ["orb_sd_fm_write_close"],
     "the file manager's door trio — the claim rides the handle from open to close"),
    ("main/art/orb_theme.c",       "orb_theme_upload_begin",
     ["orb_theme_upload_end", "orb_theme_upload_cancel"], "the theme upload"),
    ("main/app/orb_app_install.c", "orb_app_upload_begin",
     ["orb_app_upload_end", "orb_app_upload_cancel"], "the app upload"),
    ("main/app/orb_app_blob.c",    "run_job",               None,
     "an app's kept-body park"),
    ("main/gallery/orb_photo.c",   "pb_write",              None,
     "the gallery worker's cache writer"),
    ("main/gallery/orb_photo.c",   "gal_crops_change",      None,
     "the gallery's crops.json writer (the crop save and gal8-3's row carries)"),
    ("main/gallery/orb_photo_http.c", "h_gal_add",          None,
     "the gallery's upload route — one declared write for the whole request"),
    ("main/gallery/orb_photo_http.c", "gal_ab_route",       None,
     "gal8-3's album routes — one declared write for each whole request"),
]
FILES = {"main/sd/orb_sd.c": SD_C, "main/art/orb_theme.c": THEME_C,
         "main/app/orb_app_install.c": INSTALL_C, "main/app/orb_app_blob.c": BLOB_C,
         "main/gallery/orb_photo.c": PHOTO_C, "main/gallery/orb_photo_http.c": HTTP_C,
         "main/main.c": MAIN_C}


def lint_writers(texts):
    bad = []
    for path, fn, closers, note in UNITS:
        text = strip_comments(texts[path])
        bad += lint_writer(path, text, fn, closers, note)
        for c in closers or ():
            bad += lint_closer(path, text, c)
    return bad


def lint_msc(text):
    """orb_usb_msc.c is another task's caller but this task's refusal: the dial must say
    the owner's words for the handover's INVALID_STATE, the arm must ask the count
    before it arms, and the press must arm and reboot rather than hand the card over
    live — the window is the claim boot's alone (owner rulings 2026-11-18/19)."""
    t = strip_comments(text)
    bad = []
    start = cbody(t, "orb_usb_msc_start")
    if start is None:
        return ["no orb_usb_msc_start() — the reason mapping has nowhere to live"]
    body = "\n".join(start[1])
    if not re.search(r"ESP_ERR_INVALID_STATE\s*\?\s*\"card busy: copying\"", body):
        bad.append("orb_usb_msc_start no longer maps the handover's ESP_ERR_INVALID_STATE "
                   "to the dial's own words: the press would read as a bare error code")
    if not re.search(r"if\s*\(\s*!s_claimed\s*\)\s*return", body):
        bad.append("orb_usb_msc_start opens the window on any call: only the boot the "
                   "claim woke as a card reader may export the LUN (owner, 2026-11-19)")
    elif body.index("if (!s_claimed)") > body.index("orb_sd_hand_to_usb("):
        bad.append("orb_usb_msc_start checks the claim after it has already reached for "
                   "the card")
    arm = cbody(t, "job_arm")
    if arm is None:
        return bad + ["no job_arm() — arming is not guarded"]
    ab = "\n".join(arm[1])
    iw, ia = ab.find("orb_sd_writes_open() > 0"), ab.find("orb_usb_msc_set_armed(true)")
    if iw < 0 or ia < 0 or iw > ia:
        bad.append("job_arm does not ask orb_sd_writes_open() before arming — arming a disk "
                   "boot kills a write exactly as surely as unmounting does")
    elif "card busy: copying" not in ab[iw:ia] or not re.search(r"return\s*;", ab[iw:ia]):
        bad.append("job_arm refuses without the owner's reason, or notes the refusal and "
                   "arms anyway")
    rs = cbody(t, "orb_usb_msc_request_start")
    if rs is None:
        return bad + ["no orb_usb_msc_request_start() — the press has no refusal"]
    rb = "\n".join(rs[1])
    ic = rb.find("s_claimed")
    iw, iar = rb.find("orb_sd_writes_open() > 0"), rb.find("s_arming = true")
    if ic < 0 or iw < 0 or iar < 0:
        bad.append("the press no longer carries all three moves: refuse on a busy card, "
                   "arm on an idle one, keep the window for the claim branch")
    else:
        if iw > iar:
            bad.append("the press arms (or worse) before it asks orb_sd_writes_open(): a "
                       "refusal found after the promise reboots over the copy in flight")
        elif "card busy: copying" not in rb[iw:iar] or "return ESP_ERR_INVALID_STATE" not in rb[iw:iar]:
            bad.append("the press refuses without the owner's reason, or refuses and arms anyway")
        if ic > rb.find("post(job_start)"):
            bad.append("the press hands the card over live: only the claim branch may "
                       "post job_start, and it must name s_claimed to find that branch")
    st = cbody(t, "orb_usb_msc_state")
    if st is None:
        return bad + ["no orb_usb_msc_state() — the row has nothing to read"]
    sb = "\n".join(st[1])
    ia, ifail = sb.find("s_arming"), sb.find("s_reason[0]")
    if not re.search(r"if\s*\(\s*s_arming\s*\)", sb) or (ifail >= 0 and ia > ifail):
        bad.append("state() does not answer the armed-reboot window (\"restarting\") before "
                   "the failure word: the row would read failed, or off, while a promise "
                   "is on its way")
    bc = cbody(t, "orb_usb_msc_boot_claim")
    if bc is None:
        return bad + ["no orb_usb_msc_boot_claim() — the claim leaves no mark on this file"]
    if "s_claimed = true" not in "\n".join(bc[1]):
        bad.append("boot_claim does not mark the boot it claims: request_start and start() "
                   "judge the window by a flag nobody sets")
    return bad


def lint_boot(text):
    """A disk-mode boot is a card reader, not an orb (owner 2026-11-19): app_main reads the
    claim before the network would start, and that boot starts no network at all — no
    radio, no web server — so nothing can reach the card or the dial until the reboot."""
    t = strip_comments(text)
    main = cbody(t, "app_main")
    if main is None:
        return ["no app_main() in main.c — the boot order has nowhere to be read"]
    b = "\n".join(main[1])
    ic, inet = b.find("orb_usb_msc_boot_claim()"), b.find("orb_net_start()")
    if ic < 0 or inet < 0:
        return ["app_main lost the disk claim or the network start — the card-reader boot "
                "cannot be judged"]
    if ic > inet:
        return ["app_main starts the network before it reads the disk claim: a disk-mode boot "
                "would bring up the radio and the web server"]
    gate = b[ic:inet]
    tail = re.sub(r"#endif\s*$", "", gate[:gate.rfind("if")].rstrip()).rstrip()   # before "if (orb_net_start"
    if not re.search(r"if\s*\(\s*files_boot\s*\)", gate) or not tail.endswith("else"):
        return ["the network start is not skipped in a disk-mode boot (if (files_boot) … else "
                "orb_net_start): the card reader would be an orb on the network"]
    return []


def lint_shape(sd_h, sd_c, photo):
    """The contract's shipped edges: the header declares all three calls, the no-card
    stubs answer begin false / end nothing / count zero, mount_now and orb_sd_remount
    both honour the being-handed mark, the hand-over decides BEFORE the card mutex (an
    upload holds that mutex across its whole transfer: decide after the take and the
    press hangs instead of refusing), and the photo fixture carries the fakes its own
    wired writers call."""
    bad = []
    for rx, what in ((r"bool\s+orb_sd_write_begin\s*\(\s*void\s*\)\s*;", "begin"),
                     (r"void\s+orb_sd_write_end\s*\(\s*void\s*\)\s*;", "end"),
                     (r"int\s+orb_sd_writes_open\s*\(\s*void\s*\)\s*;", "writes_open")):
        if not re.search(rx, sd_h):
            bad.append("orb_sd.h does not declare %s — the contract is the header" % what)
    tail = sd_c[sd_c.rindex("#else"):]
    if not re.search(r"orb_sd_write_begin\s*\(\s*void\s*\)\s*\{\s*return false;\s*\}", tail):
        bad.append("the no-card build's orb_sd_write_begin stub is missing or answers true: "
                   "a caller must always hear 'no card to write to'")
    if not re.search(r"orb_sd_write_end\s*\(\s*void\s*\)\s*\{\s*\}", tail):
        bad.append("the no-card build's orb_sd_write_end stub is missing")
    if not re.search(r"orb_sd_writes_open\s*\(\s*void\s*\)\s*\{\s*return 0;\s*\}", tail):
        bad.append("the no-card build's orb_sd_writes_open stub is missing")
    body = sd_c[:sd_c.rindex("#else")]
    if "if (s_usb_owns || wr_being_handed()) return ESP_ERR_INVALID_STATE;" not in body:
        bad.append("mount_now does not refuse a volume being handed — the rescan back-off "
                   "could raise the mount the press is about to take away")
    if ("if (s_share_held || s_usb_owns || wr_being_handed()) "
            "return ESP_ERR_INVALID_STATE;") not in body:
        bad.append("orb_sd_remount still unmounts a volume whose hand-over is decided")
    m = re.search(r"esp_err_t orb_sd_hand_to_usb\(orb_sd_raw_card_t[\s\S]*?\n\}", body)
    if m is None or "hand_take_decision" not in m.group(0) or \
            m.group(0).index("hand_take_decision") > m.group(0).index("orb_sd_lock("):
        bad.append("orb_sd_hand_to_usb does not decide before taking the card mutex — the "
                   "press hangs behind the upload instead of refusing")
    for fn in ("orb_sd_write_begin", "orb_sd_write_end", "orb_sd_writes_open"):
        if re.search(r"\b%s\s*\(\s*void\s*\)" % fn, photo) is None:
            bad.append("orb_photo.c's fixture build has no fake for %s — the writers lost "
                       "their call, or the host engine no longer links" % fn)
    return bad


def lint_migration(photo_src):
    """gal7-2: the migration rides the declared funnel. The lift above checks the funnel's
    behaviour; this pins the wiring the lift cannot see: the load reports the re-key, the
    pass owes the re-keyed cache its one save, the save reaches the card through pb_write
    and nothing else, and the walk's descent keeps its own-holds-per-step shape with no
    recursion (the card mutex is not recursive; the 17th folder is a tally, not a descent)."""
    t = strip_comments(photo_src)
    bad = []
    # 1. the load reports the upgrade through its out-param
    ld = cbody(t, "gal_index_load")
    if ld is None:
        return ["no gal_index_load() — the migration has no load path"]
    ld_src = "\n".join(ld[1])
    if "upgraded_out" not in ld_src or "*upgraded_out = upgraded" not in ld_src:
        bad.append("gal_index_load no longer reports the v1->v2 re-key to its caller: "
                   "the pass could not know the cache it owes one write to")
    # 2. the pass forces that one write — after every generation re-base, before the save
    run = cbody(t, "gal_pass_run")
    if run is None:
        return bad + ["no gal_pass_run() — the pass's save has no shape to check"]
    rs = "\n".join(run[1])
    i_force = rs.find("if (migrated) moved = true;")
    i_load = rs.find("gal_index_load(&migrated")          # §71 added the epoch argument
    i_save = rs.find("gal_index_save()")
    if i_load < 0 or i_force < 0 or i_save < 0 or not (i_load < i_force < i_save):
        bad.append("gal_pass_run does not force the save for a migrated cache between the "
                   "load and the save line: a quiet v1 card would boot on a v1 file forever "
                   "and every claim about generation is checked on the way, none after")
    if rs.count("gal_index_save()") != 1:
        bad.append("gal_pass_run calls gal_index_save more than once: the post-mount pass "
                   "is one index.bin write whether it upgraded or re-walked")
    # 3. the save's only route to the card is pb_write, and it opens the door first
    gs = cbody(t, "gal_index_save")
    if gs is None:
        return bad + ["no gal_index_save() — the funnel has no caller to check"]
    gss = "\n".join(gs[1])
    if "pb_write(" not in gss:
        bad.append("gal_index_save no longer writes through pb_write: the migration's save "
                   "left the declared funnel, and a half-written index.bin is not a thing")
    for leak in (r"(?<![A-Za-z0-9_])open\(", r"(?<![A-Za-z0-9_])write\(",
                 r"(?<![A-Za-z0-9_])rename\(", r"(?<![A-Za-z0-9_])unlink\("):
        if re.search(leak, gss):
            bad.append("gal_index_save touches the card directly with %s: only the funnel "
                       "declares a write" % leak.replace("?", "").replace("(?<![A-Za-z0-9_])", "\\b"))
    if gss.find("ix_unlock()") > gss.find("pb_write("):
        bad.append("gal_index_save holds the index lock across the funnel: the pack is one "
                   "lap, the card I/O is none of it")
    pw = cbody(t, "pb_write")
    if pw is None:
        return bad + ["no pb_write() — the funnel itself is gone"]
    pws = "\n".join(pw[1])
    i_begin = pws.find("orb_sd_write_begin()")
    m_open = re.search(r"(?<![A-Za-z0-9_])open\(", pws)
    if i_begin < 0 or (m_open is not None and m_open.start() < i_begin):
        bad.append("pb_write reaches the card before it asks the write door: the refusal "
                   "would come after the temp exists, which is the hole the ruling closed")
    # 4. the descent: one level, no recursion, one hold per card step
    for fn in ("gal_walk_photos", "gal_walk_one_folder"):
        wb = cbody(t, fn)
        if wb is None:
            bad.append("no %s() — the walk's descent has nowhere to live" % fn)
            continue
        wbs = "\n".join(wb[1])
        if "%s(" % fn in wbs:
            bad.append("%s calls itself: the descent is one level, not a recursion — "
                       "the 17th folder is a tally, not a deeper call" % fn)
        hold_open = False
        for ln in wb[1]:
            if "card_hold()" in ln:      # `if (!card_hold()) return` TAKES the hold: the
                                         # negation is the failure branch, so every line
                                         # naming it is a lap of the mutex.
                if hold_open:
                    bad.append("%s nests a card hold: the mutex is not recursive and the "
                               "descent's whole shape is one hold per step" % fn)
                    break
                hold_open = True
            if "card_release()" in ln:
                hold_open = False
        if hold_open:
            bad.append("%s ends a path holding the card: every step releases its own hold" % fn)
    return bad


def run_checks(texts, msc_src, sd_h):
    """One full pass: the compiled rules on this snapshot of orb_sd.c, then the text
    lints on the same snapshot."""
    sd_src = texts["main/sd/orb_sd.c"]
    rc, out = build_and_run(sd_src, texts["main/gallery/orb_photo.c"])
    print(out, end="")
    bad = lint_writers(texts) + lint_msc(msc_src) + lint_boot(texts["main/main.c"]) + \
        lint_shape(sd_h, sd_src, texts["main/gallery/orb_photo.c"]) + \
        lint_migration(texts["main/gallery/orb_photo.c"])
    for b in bad:
        print("FAIL " + b)
    if rc == 0 and not bad:
        print("ok    writers balanced, hand-over refused at the door, reasons mapped, "
              "stubs holding")
    return 1 if (rc or bad) else 0


# --------------------------------------------------------------------------- mutations
# Each deletes, inverts or reorders one load-bearing half of the ruling. Behaviour ones
# (orb_sd.c, orb_usb_msc.c) go through the whole pass; lint ones judge the pair/path
# rules. Every one must make the suite go red.
MUTANTS = [
    ("a disk-mode boot starts the network anyway",
     MAIN_C, "    if (files_boot) {\n        ESP_LOGW(TAG, \"disk-mode boot",
     "    if (0) {\n        ESP_LOGW(TAG, \"disk-mode boot"),
    ("the disk claim is read after the network is up",
     MAIN_C, "    const bool files_boot = orb_usb_msc_boot_claim();",
     "    const bool files_boot = false;"),
    ("an album route never ends its declared write (gal8-3)",
     HTTP_C, "    const esp_err_t r = gal_ab_body(req, route);\n    orb_sd_write_end();",
     "    const esp_err_t r = gal_ab_body(req, route);"),
    ("an album route returns from inside its declared write (gal8-3)",
     HTTP_C, "    const esp_err_t r = gal_ab_body(req, route);\n    orb_sd_write_end();\n    return r;",
     "    const esp_err_t r = gal_ab_body(req, route);\n    if (r != ESP_OK) return r;\n    orb_sd_write_end();\n    return r;"),
    ("the gallery upload never ends its declared write",
     HTTP_C, "    const esp_err_t r = gal_add_body(req);\n    orb_sd_write_end();",
     "    const esp_err_t r = gal_add_body(req);"),
    ("the hand-over's refusal removed (a press unmounts under an open writer)",
     SD_C, "if (s_writes_open > 0 || s_being_handed) {", "if (false) {"),
    ("the being-handed mark removed (a writer joins mid-hand-over)",
     SD_C, "} else {\n        s_being_handed = true;", "} else {\n        (void)0;"),
    ("the unmount-failure undo removed (a failed press locks every writer out)",
     SD_C, "        if (ue != ESP_OK) {\n            hand_undo();",
     "        if (ue != ESP_OK) {"),
    ("the underflow clamp removed (an extra end hides a still-open writer)",
     SD_C, "    if (s_writes_open > 0) {\n        s_writes_open--;",
     "    if (1) {\n        s_writes_open--;"),
    ("the arm press not guarded by the count (a reboot kills the copy in flight)",
     MSC_C, "if (orb_sd_writes_open() > 0) {\n        s_arming = false;\n        snprintf(s_reason, sizeof s_reason, \"%s\", \"card busy: copying\");",
     "if (false) {\n        s_arming = false;\n        snprintf(s_reason, sizeof s_reason, \"%s\", \"card busy: copying\");"),
    ("the press not refused before it arms (a busy card's press still promises a reboot)",
     MSC_C, "if (orb_sd_writes_open() > 0) {\n        snprintf(s_reason, sizeof s_reason, \"card busy: copying\");",
     "if (false) {\n        snprintf(s_reason, sizeof s_reason, \"card busy: copying\");"),
    ("the press hands the card over live instead of arming (the boot keeps its card)",
     MSC_C, "    s_arming = true;\n    s_reason[0] = '\\0';\n    const esp_err_t e = post(job_arm);",
     "    const esp_err_t e = (s_state = MSC_PENDING, post(job_start));"),
    ("the press ignores the boot's claim flag (a press is not a claim)",
     MSC_C, "    if (s_claimed) {",
     "    if (false) {"),
    ("the press refuses only after it armed (the promise outranks the refusal)",
     MSC_C, "    if (orb_sd_writes_open() > 0) {\n        snprintf(s_reason, sizeof s_reason, \"card busy: copying\");\n        ESP_LOGW(TAG, \"USB disk refused at the press: %d write(s) open on the card\",\n                 orb_sd_writes_open());\n        return ESP_ERR_INVALID_STATE;\n    }\n    s_arming = true;",
     "    s_arming = true;\n    if (orb_sd_writes_open() > 0) {\n        snprintf(s_reason, sizeof s_reason, \"card busy: copying\");\n        ESP_LOGW(TAG, \"USB disk refused at the press: %d write(s) open on the card\",\n                 orb_sd_writes_open());\n        s_arming = false;\n        return ESP_ERR_INVALID_STATE;\n    }"),
    ("the window opens on a boot the claim never made (live handover has a door again)",
     MSC_C, "    if (!s_claimed) return ESP_ERR_INVALID_STATE;",
     "    if (false && !s_claimed) return ESP_ERR_INVALID_STATE;"),
    ("the armed-reboot word never reaches the row (it reads failed while rebooting)",
     MSC_C, "    if (s_arming)                return \"restarting\";",
     "    if (false && s_arming)         return \"restarting\";"),
    ("the claim leaves no mark on its own file (the claim boot cannot find its branch)",
     MSC_C, "        s_claimed = true;\n        orb_sd_usb_claim();",
     "        orb_sd_usb_claim();"),
    ("the start's dial reason mapped away (the press says a code, not the truth)",
     MSC_C, 'he == ESP_ERR_INVALID_STATE ? "card busy: copying"',
     'he == ESP_ERR_NO_MEM ? "no mem"'),
    ("the file manager's close ends no claim",
     SD_C, "    free(w);\n    orb_sd_write_end();   /* landed", "    free(w);\n    /* landed"),
    ("the theme upload's duplicate refusal gives the card back without ending",
     THEME_C,
     "                orb_sd_unlock();\n                orb_sd_write_end();   /* the scratch is closed",
     "                orb_sd_unlock();\n                /* the scratch is closed"),
    ("the app upload's vanished-file path gives the card back without ending",
     INSTALL_C,
     "unlink(up->tmp); orb_sd_unlock(); orb_sd_write_end(); free(up);\n        return ESP_FAIL;",
     "unlink(up->tmp); orb_sd_unlock(); free(up);\n        return ESP_FAIL;"),
    ("the blob park's end removed (the claim never lifts)",
     BLOB_C, "if (claimed) orb_sd_write_end();", "if (claimed) (void)0;"),
    ("the gallery's pb_write funnel ends nothing",
     PHOTO_C, "    orb_sd_unlock();\n    orb_sd_write_end();\n    *us +=",
     "    orb_sd_unlock();\n    *us +="),
    ("the gallery's crops.json funnel ends nothing",
     PHOTO_C,
     "    orb_sd_write_end();   /* the funnel: no temp is open past here */\n    gal_crops_give();",
     "    gal_crops_give();"),
    ("the gallery's pb_write temp-name refusal leaks the claim",
     PHOTO_C,
     "        orb_sd_write_end();\n        return false;\n    }\n    const int64_t t0",
     "        return false;\n    }\n    const int64_t t0"),
    # ---- gal7-2: the migration rides this funnel; none of the four may survive ----
    ("the funnel stops asking the write door (a save under the hand-over writes anyway)",
     PHOTO_C,
     "    if (!orb_sd_write_begin()) return false;",
     "    if (false) return false;"),
    ("the pass forgets the migrated cache's one save (the card keeps its v1 file forever)",
     PHOTO_C,
     "    if (migrated) moved = true;\n    if (moved && !gal_index_save()) moved = false;",
     "    if (moved && !gal_index_save()) moved = false;"),
    ("index.bin leaves the funnel (a half-written cache becomes a thing that can exist)",
     PHOTO_C,
     "    const bool ok = packed && pb_write(path, NULL, raw, need, &us);",
     "    const bool ok = packed && need;"),
    ("the descent nests its card hold (the mutex is not recursive)",
     PHOTO_C,
     "    if (!card_hold()) { *io_io = true; return 0; }\n    is_dir = stat(fpath, &fst) == 0 && S_ISDIR(fst.st_mode);",
     "    if (!card_hold()) { *io_io = true; return 0; }\n    card_hold();\n    is_dir = stat(fpath, &fst) == 0 && S_ISDIR(fst.st_mode);"),
    ("the 17th album descends anyway (the tally becomes a deeper call)",
     PHOTO_C,
     "    if (id == -2) return 2;                                /* the 17th album */",
     "    if (id == -2) return gal_walk_one_folder(fold, n, ents, cap, cnt_io, bad_io, io_io, trunc_io, albums, album_n);"),
]


def quiet(texts, msc, hdr):
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = run_checks(texts, msc, hdr)
    return rc, buf.getvalue()


def main():
    mode_mut = "--mutations" in sys.argv[1:]
    texts = {p: open(f).read() for p, f in FILES.items()}
    msc0, hdr0 = open(MSC_C).read(), open(SD_H).read()
    if not mode_mut:
        sys.exit(run_checks(texts, msc0, hdr0))
    caught, total = 0, len(MUTANTS)
    for desc, path, old, new in MUTANTS:
        src = open(path).read()
        if src.count(old) != 1:
            print("MISSED  %s (anchor found %d times in %s — suite drift)"
                  % (desc, src.count(old), os.path.basename(path)))
            continue
        mut = src.replace(old, new, 1)
        key = os.path.relpath(path, ROOT)
        t2, m2 = dict(texts), msc0
        if path == MSC_C:
            m2 = mut
        else:
            t2[key] = mut
        rc, out = quiet(t2, m2, hdr0)
        if rc == 0 and "MISSED" not in out:
            print("MISSED  %s" % desc)
        else:
            print("caught  %s" % desc)
            caught += 1
    print("%d/%d mutants bite" % (caught, total))
    sys.exit(0 if caught == total else 1)


if __name__ == "__main__":
    main()
