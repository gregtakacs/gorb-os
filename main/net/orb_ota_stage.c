/* orb_ota_stage.c — om-fw-2 (F2): the ladder of h_ota, moved.
 *
 * What moved and what did not: the whole K1-2 order — buffer, gates, buffered
 * first chunk, version, policy, knob, park, flash, verify, commit — came out of
 * orb_net.c's h_ota_body in one piece; the answers stayed behind. No httpd call
 * happens below: every refusal and the staged answer are recorded and read out
 * through the getters, which is what lets the hub worker (om-fw-3) run this
 * same ladder over a fetch with no request to answer. The io_heavy bracket and
 * the recv loop stay with the caller for the same reason.
 *
 * The log lines keep the file's own tag: the ladder's voice — "ota: staged
 * %d B; boot slot -> %s, reboot to activate" and its siblings — is part of what
 * moved byte-for-byte, and the serial witness is the contract's.
 */
#include <stdio.h>
#include <string.h>
#include <sys/types.h>   /* strlcpy (newlib), as the moved ladder uses it */

#include "esp_app_desc.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_ota_ops.h"     /* esp_ota_begin / _write / _end / _abort / _set_boot_partition */
#include "esp_partition.h"

#include "mbedtls/sha256.h"

#include "orb_ota_stage.h"

#include "orb_auth.h"        /* orb_auth_glass_busy_json: the BUSY answer, F18 */
#include "orb_boot_words.h"  /* the park's stage word */
#include "orb_confirm.h"     /* the knob card behind a downgrade */
#include "orb_restart.h"     /* F8: every restart's reason and the OTA stage, kept in RTC */
#include "orb_sig.h"         /* the version read and the signature gate */
#include "orb_sigstore.h"    /* the downgrade the owner allowed gets logged */
#include "orb_theme.h"       /* the upload park, and its progress */
#include "orb_tls_mem.h"     /* F2: the PSRAM switch around the signature checks */
#include "orb_version.h"     /* the one version order (docs/signing.md §5) */

static const char *TAG = "orb_net";

#define OTA_CHUNK 4096   /* static buffer, not stack — see cfg.stack_size in httpd_start() */

/* Smallest credible app image: 24 B image header + one segment header + the
 * appended SHA-256. Below this it is not an image, and rejecting it here saves
 * erasing a 2 MB slot for garbage. */
#define OTA_MIN_BYTES 96

/* A site refusal's body holds a key and one pinned sentence; 192 fits the
 * longest pair with room the day the sentence grows. */
#define ORB_OTA_WHY_MAX 96
#define ORB_OTA_SITE_BODY_MAX 192

/* -------------------------------------------------------------------------
 * OTA: upload an app image and stage it in the inactive A/B slot.
 *
 * Deliberately NOT esp_https_ota: that pulls in its own HTTP client plus TLS
 * handling, and TLS is terminated upstream by the reverse proxy (see orb_net.h),
 * so the device-side equivalent is a plain POST over esp_ota_ops. It would also
 * require the download to be reachable FROM the device, which a LAN-side page
 * driving a sealed device on someone's laptop is not.
 *
 * Staged, never auto-applied: the ladder writes, validates, and sets the boot
 * partition; the caller then decides when to reboot via /api/v1/reboot. A device
 * showing the time to a whole household should not reboot because a curl
 * finished, and staging first means a bad upload costs nothing — the running
 * image is untouched until that second request.
 * ------------------------------------------------------------------------- */

/* ---- the five sentences the site channel answers with (F-D3.7) --------------------
 *
 * The copy is orb-manager's and this table is its only home: words.en.json
 * holds the same bytes for the glass and the pages, and
 * tools/host_ota_stage_test.py pins this table against that file and against
 * every body these strings land in, so the two copies cannot drift apart
 * silently. They are NOT looked up through orb_net_text(): a refusal that
 * could fail its own lookup would have nothing to answer with. */
enum { ORB_OTA_W_NOT_NEWER = 0, ORB_OTA_W_NOT_OFFERED, ORB_OTA_W_DAMAGED,
       ORB_OTA_W_UNSIGNED, ORB_OTA_W_TOO_LARGE, ORB_OTA_W_COUNT };
static const char *const s_ota_site_why[ORB_OTA_W_COUNT] = {
    [ORB_OTA_W_NOT_NEWER]   = "not newer than the running firmware",
    [ORB_OTA_W_NOT_OFFERED] = "the image is not the version offered",
    [ORB_OTA_W_DAMAGED]     = "the download is damaged",
    [ORB_OTA_W_UNSIGNED]    = "not signed by a release key this orb trusts",
    [ORB_OTA_W_TOO_LARGE]   = "too large for this orb's update slot",
};
static const char *const s_ota_site_key[ORB_OTA_W_COUNT] = {
    [ORB_OTA_W_NOT_NEWER]   = "orb.link.ota-not-newer",
    [ORB_OTA_W_NOT_OFFERED] = "orb.link.ota-not-offered",
    [ORB_OTA_W_DAMAGED]     = "orb.link.ota-damaged",
    [ORB_OTA_W_UNSIGNED]    = "orb.link.ota-unsigned",
    [ORB_OTA_W_TOO_LARGE]   = "orb.link.ota-too-large",
};

struct orb_ota_stage {
    orb_ota_policy_t policy;
    int clen;
    int got;
    int state;              /* enum below; ONE answer, and later paths must not overwrite it */
    char *buf;              /* the OTA_CHUNK buffer the caller recv()es toward, kept between stages */
    size_t bufn;            /* bytes buffered so far, while the gate still needs a first chunk */
    const esp_partition_t *target;
    esp_ota_handle_t h;     /* 0 until the decision is passed */
    bool parked;
    bool wrote;             /* bytes reached the slot: a refusal after this erases its first sector */
    bool committed;         /* finish() set the boot partition: the one written slot abort() keeps */
    char incoming[32];      /* the image's own descriptor stamp, read at the gate */
    char want_version[32];  /* site only, mandatory there */
    char want_sha[65];      /* site only, lowercase hex, mandatory there */
    mbedtls_sha256_context sha;
    bool sha_live;
    const char *why;        /* set only when the answer is one of the five */
    char site_body[ORB_OTA_SITE_BODY_MAX];   /* the answer's body, when it is a why */
    const char *status;     /* NULL until answered */
    const char *body;       /* points at body_static, site_body, or a moved-in copy */
    char body_static[384];  /* the LAN ladder's PSRAM bodies, same sizes as they shipped with */
};

enum { ST_OPEN = 0,      /* accepting bytes, nothing erased */
       ST_WRITING,       /* decided, parked, handle live */
       ST_ANSWERED,      /* the answer in status/body is terminal; abort() is release only */
       ST_DONE };        /* a second terminal call: answer unchanged */

static bool s_ota_busy;   /* one upload at a time; httpd has 3 slots */
/* PSRAM (F2, OM-F2): the stage's bodies sit where the ladder's js[] statics
 * sat; the flag it guards lives in plain .bss because the getters read it on
 * every status poll. */
EXT_RAM_BSS_ATTR static struct orb_ota_stage s_one;

/* ---- the moved helpers (byte-for-byte, lint-pinned in tools) --------------------
 *
 * OTA_TOO_LARGE_BYTES and the pure 413 body are lifted by name by
 * host_confirm_test.py's too-large checks; that lift now reads this file —
 * the body left here with the ladder it answers for. */

/* The 413 an image larger than the spare slot hears, before a byte is staged. `error` and
 * `max` are what every firmware since v1.2 answers (Orb Manager reads them from an older
 * orb); `size` and the sentence are Layout E's (docs/specs/layout-e-design.md §4b): a
 * partition table never arrives over the air, so an orb cabled before v1.9.0 keeps 2.75 MB
 * slots until one cable install gives it 3.5 MB ones. The sentence carries no client bytes.
 * Pure (snprintf only): host_confirm_test.py compiles it on its own and parses the JSON. */
#define OTA_TOO_LARGE_BYTES 384
static void ota_too_large_body(char *out, size_t cap, uint32_t size, uint32_t max)
{
    snprintf(out, cap,
             "{\"error\":\"too large\",\"max\":%u,\"size\":%u,\"detail\":\"this firmware is %u bytes "
             "and this orb's update slot holds %u. An orb set up before v1.9.0 has the smaller "
             "slots: install this firmware once over the USB cable (Orb Manager's cable install, "
             "or the setup page), and its Wi-Fi, pairings, apps and themes stay\"}",
             (unsigned)max, (unsigned)size, (unsigned)size, (unsigned)max);
}

/* A reader on a memory block (the buffered first chunk) for the orb_sig core,
 * which bounds every read by file_len before calling — but the bound is
 * re-checked here, because this reader is the promise itself. */
typedef struct { const uint8_t *b; size_t n; } ota_mem_t;

static int ota_mem_read(void *ctx, size_t off, void *dst, size_t n)
{
    const ota_mem_t *m = (const ota_mem_t *)ctx;
    if (n == 0 || off > m->n || n > m->n - off) return -1;
    memcpy(dst, m->b + off, n);
    return 0;
}

/* A reader on the staged slot for the post-write signature check: the file is
 * exactly the clen bytes written at the slot's start, so a signature sector
 * that claims more than the upload delivered fails as damaged, not as a read
 * past the partition. */
static int ota_part_read(void *ctx, size_t off, void *dst, size_t n)
{
    const esp_partition_t *p = (const esp_partition_t *)ctx;
    if (n == 0 || off > p->size || n > p->size - off) return -1;
    return esp_partition_read(p, off, dst, n) == ESP_OK ? 0 : -1;
}

/* Client-named bytes enter a JSON body only through here. orb_sig_fw_version
 * already refuses non-printables in a version, and the running stamp comes
 * from the image descriptor, but the handler escapes '"' and '\' and dots
 * anything outside printable ASCII anyway — an echo is an echo. */
static void ota_json_esc(char *dst, size_t dstsz, const char *src)
{
    size_t o = 0;
    for (const char *p = src; *p && o + 1 < dstsz; p++) {
        const unsigned char c = (const unsigned char)*p;
        if (c == '"' || c == '\\') {
            if (o + 2 >= dstsz) break;
            dst[o++] = '\\'; dst[o++] = (char)c;
        } else if (c < 0x20 || c > 0x7E) {
            dst[o++] = '.';
        } else {
            dst[o++] = (char)c;
        }
    }
    dst[o] = '\0';
}

/* The card's words. which: 0 = an older install, 1 = a differently-built
 * same release, 2 = no provable order (a stamp that does not parse). Stamps
 * reach the label clamped to 20 chars — the contract's sentences fit the
 * card's 160 bytes against that bound (the longest is 144), and a dropped
 * build-metadata tail hides nothing the owner decides on. */
static void ota_confirm_words(const char *from, const char *to, int which,
                              char title[16], char body[161])
{
    char fc[21], tc[21];
    const size_t lf = strlen(from), lt = strlen(to);
    memcpy(fc, from, lf < 20 ? lf : 20); fc[lf < 20 ? lf : 20] = '\0';
    memcpy(tc, to,   lt < 20 ? lt : 20); tc[lt < 20 ? lt : 20] = '\0';
    switch (which) {
        case 0:
            snprintf(title, 16, "%s", "OLDER FIRMWARE");
            snprintf(body, 161, "Install firmware %s over %s? Press the knob to allow. Turn it to cancel.",
                     tc, fc);
            break;
        case 1:
            snprintf(title, 16, "%s", "SAME RELEASE");
            snprintf(body, 161, "Install another build of %s over %s? Press the knob to allow. Turn it to cancel.",
                     tc, fc);
            break;
        default:
            snprintf(title, 16, "%s", "FIRMWARE");
            snprintf(body, 161, "Install firmware %s? This orb can't tell if it is newer than %s. Press the knob to allow. Turn it to cancel.",
                     tc, fc);
            break;
    }
}

/* ---- the answer machinery ------------------------------------------------------
 *
 * The moved ladder ended every path with ota_reject() or ota_refuse() answering
 * the request. Here the same effects happen in the same order — the refused
 * mark, the flag release, the one log line — and the only thing left out is the
 * send, which is the caller's. st_send() keeps the moved helpers' shapes and
 * names one-for-one, so what left orb_net.c is the httpd calls and nothing
 * else. The bodies live in the stage's own PSRAM buffer (the moved ladder's
 * EXT_RAM_BSS_ATTR statics, sized exactly as they shipped): one stage at a
 * time, so one owner each is the same discipline, and the getter hands the
 * bytes straight to httpd_resp_sendstr(). */

/* The glass goes back exactly once: every path that raises it clears the mark,
 * so the release in abort() never unparks a second time after finish() did. */
static void st_unpark(orb_ota_stage_t *s)
{
    if (!s->parked)
        return;
    orb_theme_upload_unpark();
    s->parked = false;
}

static const char *st_send(orb_ota_stage_t *s, const char *status, const char *body, const char *why)
{
    s->status = status;
    s->body = body;
    s->why = why;
    s->state = ST_ANSWERED;
    return body;
}

/* The shape ota_reject had: abort a live handle, mark refused, release the
 * flag, log the reason, and record `msg` as {"error":"msg"[,"detail":...]} —
 * every msg a string literal, never client data. */
static const char *st_reject(orb_ota_stage_t *s, esp_ota_handle_t *h,
                             const char *status, const char *msg, esp_err_t logged)
{
    if (h && *h) {
        esp_ota_abort(*h);      /* frees the ops entry; slot left uncommitted */
        *h = 0;
    }
    if (s_ota_busy) orb_restart_ota_mark("refused");   /* F8: the door's last stage */
    s_ota_busy = false;
    if (logged != ESP_OK) ESP_LOGE(TAG, "ota: %s (%s)", msg, esp_err_to_name(logged));
    else                  ESP_LOGE(TAG, "ota: %s", msg);
    /* Echo the reason in the body, not just the status line: every msg here is a
     * string literal (never client data, so no escaping hazard), and an upload
     * that fails while the user is staring at a progress bar has to say why
     * without anyone attaching a serial cable to a mounted device. */
    char body[160];
    const int n = (logged != ESP_OK)
        ? snprintf(body, sizeof(body), "{\"error\":\"%s\",\"detail\":\"%s\"}", msg, esp_err_to_name(logged))
        : snprintf(body, sizeof(body), "{\"error\":\"%s\"}", msg);
    if (n < 0 || (size_t)n >= sizeof(body))
        return st_send(s, status, "{\"error\":\"update rejected\"}", NULL);
    return st_send(s, status, memcpy(s->body_static, body, (size_t)n + 1), NULL);
}

/* Refuse before anything is staged and before the glass is parked: release
 * the flag, name the refusal once (an ESP_LOGW line per refusal, the contract's
 * tally), and record the caller-built JSON body. Byte-for-byte ota_refuse's
 * effects, minus the send. */
static const char *st_refuse(orb_ota_stage_t *s, const char *status, const char *json)
{
    orb_restart_ota_mark("refused");   /* F8: every caller holds the door */
    s_ota_busy = false;
    ESP_LOGW(TAG, "ota: refused: %s", json);
    return st_send(s, status, json, NULL);
}

/* A site refusal: one of the five sentences, verbatim, named by its words key.
 * Erases the first sector once any byte has reached the slot — the same
 * promise the signature gate makes: an unbootable slot must not survive as a
 * bootloader mystery, and this is the ladder the offer cannot talk past. */
static const char *st_refuse_site(orb_ota_stage_t *s, const char *status, int why)
{
    if (s->wrote && s->target)
        (void)esp_partition_erase_range(s->target, 0, 4096);
    snprintf(s->site_body, sizeof s->site_body,
             "{\"error\":\"refused\",\"code\":\"%s\",\"message\":\"%s\"}",
             s_ota_site_key[why], s_ota_site_why[why]);
    orb_restart_ota_mark("refused");
    s_ota_busy = false;
    ESP_LOGW(TAG, "ota: refused: %s", s->site_body);
    return st_send(s, status, s->site_body, s_ota_site_why[why]);
}

bool orb_ota_stage_busy(void)
{
    return s_ota_busy;
}

/* A site offer must name itself: the version it claims and the hash its
 * author computed. Without both there is nothing to check the download
 * against, and an unchecked download is the channel this step closes. */
static bool site_pair_ok(const char *want_version, const char *want_sha)
{
    if (!want_version || !want_version[0] || strlen(want_version) >= sizeof s_one.want_version)
        return false;
    if (!want_sha || strlen(want_sha) != 64)
        return false;
    for (int i = 0; i < 64; i++) {
        const char c = want_sha[i];
        if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f')))
            return false;   /* lowercase hex, as the signing tool emits it */
    }
    return true;
}

/* ---- begin: the pre-claim gates, then the claim ---------------------------------
 *
 * Today's order in one: type, buffer (503), Content-Length (411), size floor
 * (400), the busy flag (409), the slot pair (507/507), too-large (413), and
 * only then the claim and the receiving stage. The 413 keeps its position
 * BEFORE the claim — an offer that can never fit must not cost the door, the
 * RTC stage line, or the glass. SITE answers the 413 with its pinned sentence
 * (F-D3.5); LAN hears today's Layout E body with no byte changed. */
esp_err_t orb_ota_stage_begin(orb_ota_stage_t **out, int clen, orb_ota_policy_t p,
                              const char *want_version, const char *want_sha)
{
    if (!out)
        return ESP_ERR_INVALID_ARG;
    *out = NULL;
    if (p == ORB_OTA_SITE && !site_pair_ok(want_version, want_sha))
        return ESP_ERR_INVALID_ARG;

    orb_ota_stage_t *s = &s_one;
    if (s_ota_busy)
        return ESP_ERR_INVALID_STATE;   /* the one door, from whatever it is mid-way through */
    /* A released stage from the last request still carries its answer in the
     * struct; the door is free (the flag is off), so this begin owns it. */
    s->status = NULL;
    s->body = NULL;
    s->why = NULL;
    s->state = ST_OPEN;

    /* Was `static char ota_buf[OTA_CHUNK]` — 4 KB out of internal .bss. The
     * 2026-10-24 boot audit put the ESP_ERR_HTTPD_TASK failure on the last few KB
     * of link-time internal RAM; this buffer is one of the reclaimed blocks.
     * PSRAM is correct here: the OTA stream handler is pure CPU between recv and
     * esp_ota_write (the flash driver bounce-handles the PSRAM source itself),
     * and the block is allocated once, on the first upload, then kept. */
    static char *s_ota_buf;
    if (!s_ota_buf) {
        s_ota_buf = heap_caps_malloc(OTA_CHUNK, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
        if (!s_ota_buf) {
            st_reject(s, NULL, "503 Service Unavailable", "ota buffer alloc failed (psram)", ESP_ERR_NO_MEM);
            *out = s;
            return ESP_ERR_NO_MEM;
        }
    }
    s->policy = p;
    s->clen = clen;
    s->got = 0;
    s->bufn = 0;
    s->state = ST_OPEN;
    s->buf = s_ota_buf;
    s->target = NULL;
    s->h = 0;
    s->parked = false;
    s->wrote = false;
    s->committed = false;
    s->sha_live = false;
    s->incoming[0] = '\0';
    s->want_version[0] = '\0';
    s->want_sha[0] = '\0';
    if (p == ORB_OTA_SITE) {
        strlcpy(s->want_version, want_version, sizeof s->want_version);
        strlcpy(s->want_sha, want_sha, sizeof s->want_sha);
    }

    /* Content-Length is mandatory, not mere strictness. esp_ota_begin() erases
     * align_up(size, sector) when given a size, but the ENTIRE 2 MB slot when
     * handed OTA_SIZE_UNKNOWN (esp_ota_ops.c:147-153) — and flash erase runs with
     * the cache disabled, which stalls the LVGL task and blanks the clock for
     * seconds. Taking the declared length shrinks that stall to the ~1.3 MB
     * actually being written. A chunked upload gets 411, not a blackout. */
    if (clen <= 0) {
        st_reject(s, NULL, "411 Length Required", "Content-Length required", ESP_OK);
        *out = s;
        return ESP_ERR_INVALID_SIZE;
    }
    if (clen < OTA_MIN_BYTES) {
        st_reject(s, NULL, "400 Bad Request", "body too small to be an image", ESP_OK);
        *out = s;
        return ESP_ERR_INVALID_SIZE;
    }
    if (s_ota_busy) {
        st_reject(s, NULL, "409 Conflict", "an update is already in progress", ESP_OK);
        *out = s;
        return ESP_ERR_INVALID_STATE;
    }

    const esp_partition_t *running = esp_ota_get_running_partition();
    const esp_partition_t *target  = esp_ota_get_next_update_partition(NULL);
    if (!target) {
        st_reject(s, NULL, "507 Insufficient Storage", "no spare app slot found", ESP_OK);
        *out = s;
        return ESP_ERR_NOT_FOUND;
    }
    if (running && target->subtype == running->subtype) {
        /* The S3 cannot OTA into the partition it is running from. With only
         * ota_0/ota_1, hitting this means the slot pairing is broken. */
        st_reject(s, NULL, "507 Insufficient Storage", "next update slot is the running one", ESP_OK);
        *out = s;
        return ESP_ERR_NOT_FOUND;
    }
    if ((size_t)clen > target->size) {
        EXT_RAM_BSS_ATTR static char m[OTA_TOO_LARGE_BYTES];   /* PSRAM: internal RAM is the board's cliff */
        ota_too_large_body(m, sizeof m, (uint32_t)clen, (uint32_t)target->size);
        ESP_LOGE(TAG, "ota: %d B refused, the spare slot %s holds %u B",
                 clen, target->label, (unsigned)target->size);
        *out = s;
        s->target = target;
        if (p == ORB_OTA_LAN)
            return st_send(s, "413 Payload Too Large",
                           memcpy(s->body_static, m, sizeof m), NULL) == NULL
                   ? ESP_ERR_INVALID_SIZE : ESP_ERR_INVALID_SIZE;
        st_refuse_site(s, "413 Payload Too Large", ORB_OTA_W_TOO_LARGE);
        return ESP_ERR_INVALID_SIZE;
    }

    s_ota_busy = true;
    orb_restart_ota_stage("receiving", 0, (uint32_t)clen);   /* F8: stages kept in RTC memory */
    ESP_LOGW(TAG, "ota: staging %d B into %s (0x%x)",
             clen, target->label, (unsigned)target->address);
    s->target = target;
    *out = s;
    return ESP_OK;
}

/* ---- writes: the buffered bytes first, then pass-through ------------------------
 *
 * Every byte that reaches the slot also feeds the site offer's running
 * SHA-256: what gets committed is hashed as it lands, so finish compares the
 * bytes that are actually in the flash, not a second read of them. */
static esp_err_t st_write(orb_ota_stage_t *s, const void *bytes, size_t n)
{
    if (n == 0)
        return ESP_OK;
    if (s->sha_live)
        mbedtls_sha256_update(&s->sha, (const unsigned char *)bytes, n);
    const esp_err_t e = esp_ota_write(s->h, bytes, n);
    if (e == ESP_OK)
        s->wrote = true;
    return e;
}

/* The chunk the moved ladder answered a write failure with, parked glass
 * raised first exactly as today. */
static const char *st_write_failed(orb_ota_stage_t *s, esp_err_t e)
{
    st_unpark(s);
    return st_reject(s, &s->h, "500 Internal Server Error", "flash write failed", e);
}

/* The gate the K1-2 order is named for, run once the buffered head says
 * whether this is an image at all: version, then policy, then the knob, then
 * the glass, then the flash. The image header and app descriptor live in the
 * first 80 bytes, so one chunk already tells; a refusal here costs no erase
 * and no parked clock, and the upload's remaining bytes wait in TCP while the
 * owner reads the card (the contract's edge case, stated). */
static void ota_stage_gate(orb_ota_stage_t *s)
{
    ota_mem_t mr = { .b = (const uint8_t *)s->buf, .n = s->bufn };
    char incoming[32];
    orb_tls_mem_psram_begin();   /* F2: whatever the checker's mbedTLS working set wants, PSRAM first */
    const int vrc = orb_sig_fw_version(ota_mem_read, &mr, s->bufn, incoming);
    orb_tls_mem_psram_end();     /* the scope ends at the call: every refusal below costs no mbedTLS */
    if (vrc != 0) {
        /* No descriptor where an app image must have one: garbage, a text
         * file, or a chunk too short. A constant detail — the bytes stay in
         * the buffer, and the answer names only the rule that failed. */
        if (s->policy == ORB_OTA_LAN)
            st_refuse(s, "400 Bad Request",
                      "{\"error\":\"not_an_image\",\"detail\":\"no app descriptor in the first bytes\"}");
        else
            st_refuse_site(s, "400 Bad Request", ORB_OTA_W_DAMAGED);
        return;
    }

    /* The one version order (docs/signing.md §5) against the running stamp.
     * The stamp is kept on the stage: a site offer must name THIS image. */
    strlcpy(s->incoming, incoming, sizeof s->incoming);
    const char *running_v = esp_app_get_description()->version;
    char esc_from[80], esc_to[80];
    ota_json_esc(esc_from, sizeof esc_from, running_v);
    ota_json_esc(esc_to, sizeof esc_to, incoming);

    const int ord = (int)orb_version_order(running_v, incoming);
    switch (orb_ota_policy_decide(s->policy, ord)) {
    case ORB_OTA_REFUSE_SAME:
        if (s->policy == ORB_OTA_SITE) {
            st_refuse_site(s, "409 Conflict", ORB_OTA_W_NOT_NEWER);   /* "not newer" covers same */
            return;
        }
        snprintf(s->body_static, sizeof s->body_static,
                 "{\"error\":\"same_version\",\"version\":\"%s\"}", esc_to);
        st_refuse(s, "409 Conflict", s->body_static);
        return;
    case ORB_OTA_REFUSE_NOT_NEWER:
        st_refuse_site(s, "409 Conflict", ORB_OTA_W_NOT_NEWER);
        return;
    case ORB_OTA_ASK_KNOB:
        break;   /* LAN only — the card below */
    default:     /* ORB_OTA_ALLOW */
        break;
    }

    if (s->policy == ORB_OTA_SITE && ord != 1) {
        /* A site offer whose version this policy will not take: the version it
         * named cannot be the version it sent, and the promise the offer was
         * made on is already broken. Before the erase, before the glass.
         * (For a live policy this arm is the switch's own twice-checked
         * shadow; the LAN door still goes to the knob from here.) */
        st_refuse_site(s, "409 Conflict", ORB_OTA_W_NOT_OFFERED);
        return;
    }

    if (orb_ota_policy_decide(s->policy, ord) == ORB_OTA_ASK_KNOB) {
        /* The card's wording splits three ways: a real downgrade says OLDER;
         * two stamps that parse and sit equal are a rebuild of the same
         * release; a stamp that does not parse cannot be placed at all. */
        int cmp = 1;
        const bool parses = (orb_version_cmp(running_v, incoming, &cmp) == 0);
        const int which = !parses ? 2 : (cmp == 0 ? 1 : 0);
        char title[16], body[161];
        ota_confirm_words(running_v, incoming, which, title, body);
        orb_restart_ota_mark("asking");
        const orb_confirm_t a = orb_confirm_ask(title, body, ORB_CONFIRM_WAIT_MS);
        if (a == ORB_CONFIRM_YES) {
            ESP_LOGW(TAG, "ota: owner allowed %s over the knob: %s -> %s",
                     which == 0 ? "downgrade" : which == 1 ? "same-release rebuild" : "unprovable install",
                     running_v, incoming);
            orb_sigstore_downlog("firmware", running_v, incoming);   /* the audit trail before the act */
        } else if (a == ORB_CONFIRM_BUSY) {
            /* F18: the same body the glass gate answers (the door has no stem) */
            if (orb_auth_glass_busy_json("", s->body_static, sizeof s->body_static) < 0)
                strlcpy(s->body_static, "{\"error\":\"confirm_busy\"}", sizeof s->body_static);
            st_refuse(s, "409 Conflict", s->body_static);
            return;
        } else {   /* NO or TIMEOUT — turned away, or nobody home */
            snprintf(s->body_static, sizeof s->body_static,
                     "{\"error\":\"downgrade_not_confirmed\",\"from\":\"%s\",\"to\":\"%s\"}",
                     esc_from, esc_to);
            st_refuse(s, "409 Conflict", s->body_static);
            return;
        }
    }

    /* ORB_VER_NEWER, or an ask the knob blessed: stage it. */

    /* The same courtesy the card upload pays: the handler owns the one httpd
     * task for the whole body, so the board answers no HTTP at all while this
     * runs, and erase runs the cache disabled even if it did. Without a park
     * the update is a frozen clock for as long as the Wi-Fi takes. Park before
     * esp_ota_begin — that call erases with the cache off and stalls the LVGL
     * task on its own, so the glass must already name the wait when it lands.
     * A park that loses to a raced resume says so once and the staging
     * proceeds anyway: the frames are courtesy, the image is the job. */
    s->parked = orb_theme_upload_park((uint32_t)s->clen, orb_boot_word(ORB_BOOT_UPLOAD_UPDATING));

    orb_restart_ota_stage("erasing", 0, (uint32_t)s->clen);
    esp_err_t e = esp_ota_begin(s->target, (size_t)s->clen, &s->h);
    if (e != ESP_OK) {
        /* ESP_ERR_OTA_ROLLBACK_INVALID_STATE lands here: rollback is compiled in
         * and this boot is still PENDING_VERIFY, i.e. esp_ota_mark_app_valid_cancel_rollback()
         * has not run yet (main.c does it once the dial is confirmed up). Refusing
         * the second upgrade is the point of that check — it stops a still-unproven
         * image from overwriting its own fallback before anyone knows whether it
         * works. */
        st_unpark(s);
        st_reject(s, NULL, "500 Internal Server Error", "ota_begin failed", e);
        return;
    }
    if (s->policy == ORB_OTA_SITE) {
        mbedtls_sha256_init(&s->sha);
        mbedtls_sha256_starts(&s->sha, 0);
        s->sha_live = true;
    }

    /* The first chunk was read off the wire before the erase and goes into the
     * slot first — what the version check saw is exactly what gets written. */
    e = st_write(s, s->buf, s->bufn);
    if (e != ESP_OK) {
        st_write_failed(s, e);
        return;
    }
    s->got = (int)s->bufn;
    s->state = ST_WRITING;
    orb_restart_ota_stage("writing", (uint32_t)s->got, (uint32_t)s->clen);
    if (s->parked) orb_theme_upload_progress((uint32_t)s->got, (uint32_t)s->clen);
}

esp_err_t orb_ota_stage_feed(orb_ota_stage_t *s, const void *buf, size_t n)
{
    if (!s || !buf)
        return ESP_ERR_INVALID_ARG;
    if (s->status)
        return ESP_ERR_INVALID_STATE;   /* the answer is already chosen */
    if (s->state != ST_OPEN && s->state != ST_WRITING)
        return ESP_ERR_INVALID_STATE;
    if (n == 0)
        return ESP_OK;

    if (s->state == ST_OPEN) {
        /* Filling the head the gate reads. No byte has touched flash. A chunk
         * larger than the room left takes only what fills the head; the rest of
         * it is written below, in this same call, once the gate has passed —
         * a caller pushing its own buffer (the site fetch) never loses bytes
         * to where the head happened to end. memmove: the LAN caller recv()s
         * into the window, so buf may already BE s->buf + s->bufn. */
        const size_t room = ((size_t)s->clen < (size_t)OTA_CHUNK) ? (size_t)s->clen : (size_t)OTA_CHUNK;
        const size_t take = (s->bufn + n > room) ? room - s->bufn : n;
        memmove(s->buf + s->bufn, buf, take);
        s->bufn += take;
        if (s->bufn < room)
            return ESP_OK;
        ota_stage_gate(s);       /* may answer; the caller reads the getters either way */
        if (s->state != ST_WRITING || take == n)
            return ESP_OK;
        buf = (const char *)buf + take;
        n -= take;
    }

    const esp_err_t e = st_write(s, buf, n);
    if (e != ESP_OK) {
        st_write_failed(s, e);
        return ESP_FAIL;
    }
    s->got += (int)n;
    orb_restart_ota_stage("writing", (uint32_t)s->got, (uint32_t)s->clen);
    /* The overlay's own 10 Hz throttle keeps this per-chunk call cheap;
     * every 4 KB the glass says how far the flash has actually come, which
     * is the figure the erase-stalled dial could not otherwise show. */
    if (s->parked) orb_theme_upload_progress((uint32_t)s->got, (uint32_t)s->clen);
    return ESP_OK;
}

void orb_ota_stage_write_window(orb_ota_stage_t *s, char **buf, size_t *cap)
{
    const size_t target = (s && (size_t)s->clen < (size_t)OTA_CHUNK) ? (size_t)s->clen : (size_t)OTA_CHUNK;
    if (buf)
        *buf = !s ? NULL : (s->state == ST_OPEN) ? s->buf + s->bufn : s->buf;
    if (cap)
        *cap = !s ? 0 : (s->state == ST_OPEN) ? target - s->bufn : target;

}

/* Lowercase hex of the digest the writes fed. The offer named 64 hex chars;
 * the comparison is byte-for-byte, not parse-then-equal — the hash IS the
 * identity the offer claimed. */
static bool site_sha_matches(orb_ota_stage_t *s)
{
    if (!s->sha_live)
        return false;
    unsigned char digest[32];
    mbedtls_sha256_finish(&s->sha, digest);
    s->sha_live = false;
    mbedtls_sha256_free(&s->sha);
    static const char hexd[16] = "0123456789abcdef";
    char hex[65];
    for (int i = 0; i < 32; i++) {
        hex[i * 2] = hexd[digest[i] >> 4];
        hex[i * 2 + 1] = hexd[digest[i] & 0x0F];
    }
    hex[64] = '\0';
    return memcmp(hex, s->want_sha, 65) == 0;
}

/* ---- finish: end the handle, run the gates, commit ------------------------------
 *
 * The order is the moved ladder's and it is not negotiable: esp_ota_end()
 * CONSUMES the handle — it LIST_REMOVEs + free()s the ops entry and validates
 * via esp_image_verify() — so h must not be aborted after it; the signature
 * check reads the SLOT, not the upload, because the verdict belongs to what
 * would actually boot; and a refusal after any byte has been written erases
 * the first sector so the bootloader's own image check refuses the slot even
 * if otadata were ever pointed at it by hand. */
esp_err_t orb_ota_stage_finish(orb_ota_stage_t *s)
{
    /* No answer yet is the normal case here: a good upload has none until this
     * ladder answers it below. Only an already-answered stage short-circuits. */
    if (!s)
        return ESP_ERR_INVALID_ARG;
    if (s->status || s->state == ST_ANSWERED || s->state == ST_DONE)
        return ESP_OK;                       /* the answer stands; nothing re-runs */
    if (s->state == ST_OPEN) {
        /* The body ended before a chunk could be judged. No erase has happened
         * and no glass is parked: today's short-upload refusal, same words. */
        st_reject(s, NULL, "400 Bad Request", "upload aborted by client", ESP_OK);
        s->state = ST_ANSWERED;
        return ESP_ERR_INVALID_SIZE;
    }

    /* A site offer's bytes must be the bytes the offer named, and in the
     * declared quantity: the hash covers exactly clen. */
    if (s->got != s->clen) {
        /* Client vanished mid-upload. The slot is left uncommitted and the
         * boot partition still points at the working image — this failure
         * mode is the whole reason staging and rebooting are two requests. */
        st_unpark(s);
        st_reject(s, &s->h, "400 Bad Request", "upload aborted by client", ESP_OK);
        return ESP_ERR_INVALID_SIZE;
    }

    orb_restart_ota_mark("verifying");
    esp_err_t e = esp_ota_end(s->h);
    s->h = 0;
    if (e == ESP_ERR_OTA_VALIDATE_FAILED) {
        st_unpark(s);
        if (s->policy == ORB_OTA_SITE) {
            (void)esp_partition_erase_range(s->target, 0, 4096);
            st_refuse_site(s, "400 Bad Request", ORB_OTA_W_DAMAGED);
        } else {
            st_reject(s, NULL, "400 Bad Request",
                      "image failed validation (valid app image for this chip?)", e);
        }
        return e;
    }
    if (e != ESP_OK) {
        st_unpark(s);
        st_reject(s, NULL, "500 Internal Server Error", "ota_end failed", e);
        return e;
    }

    /* K1-2, the gate the whole step exists for: nothing is bootable until a
     * compiled-in release key has signed exactly these clen bytes (docs/
     * signing.md §2). The check reads the SLOT, not the upload — the verdict
     * belongs to what would actually boot. On any non-OK the first sector is
     * erased so the bootloader's own image check refuses the slot even if
     * otadata were ever pointed at it by hand; the running image and otadata
     * are untouched either way, so the orb stands exactly where it stood. */
    orb_sig_verdict_t sv;
    orb_tls_mem_psram_begin();   /* F2: the verify's RSA/ECDSA working set goes to PSRAM; the
                                  * flight feed's sessions already live there per task, and a
                                  * PSRAM exhaustion here falls back to internal, as today */
    orb_sig_fw_check(ota_part_read, (void *)s->target, (size_t)s->clen,
                     orb_trusted_keys, orb_trusted_keys_n, &sv);
    orb_tls_mem_psram_end();
    if (sv.result != ORB_SIG_OK) {
        (void)esp_partition_erase_range(s->target, 0, 4096);
        st_unpark(s);
        /* A build that trusts no release key says so plainly — the owner did
         * nothing wrong and the fix is a cable, not a different file. */
        bool have_release = false;
        for (size_t i = 0; i < orb_trusted_keys_n; i++)
            if (orb_trusted_keys[i].role == ORB_KEY_RELEASE) { have_release = true; break; }
        char esc_why[224];
        ota_json_esc(esc_why, sizeof esc_why, sv.why);
        const char *detail = (!have_release && sv.result == ORB_SIG_UNTRUSTED)
            ? "this build trusts no release key: update it over the USB cable"
            : esc_why;
        ESP_LOGW(TAG, "ota: signature refused the staged image: %s (%s)",
                 orb_sig_result_name(sv.result), detail);
        if (s->policy == ORB_OTA_SITE) {
            st_refuse_site(s, "403 Forbidden", ORB_OTA_W_UNSIGNED);
        } else {
            snprintf(s->body_static, sizeof s->body_static,
                     "{\"error\":\"signature\",\"verdict\":\"%s\",\"detail\":\"%s\"}",
                     orb_sig_result_name(sv.result), detail);
            orb_restart_ota_mark("refused");
            s_ota_busy = false;
            st_send(s, "403 Forbidden", s->body_static, NULL);
        }
        return ESP_FAIL;
    }

    /* The two promises a site offer added beyond the signature, checked on the
     * bytes that verified: the version it named, and the hash it named. Same
     * post-write refusal discipline: first sector erased, glass unparked. */
    if (s->policy == ORB_OTA_SITE) {
        if (strcmp(s->want_version, s->incoming) != 0 ||
            !site_pair_ok(s->want_version, s->want_sha)) {
            /* The offer named a version the delivered bytes do not carry —
             * the sentence says exactly that, whatever else is true of them. */
            st_unpark(s);
            st_refuse_site(s, "409 Conflict", ORB_OTA_W_NOT_OFFERED);
            return ESP_FAIL;
        }
        if (!site_sha_matches(s)) {
            st_unpark(s);
            st_refuse_site(s, "400 Bad Request", ORB_OTA_W_DAMAGED);
            return ESP_FAIL;
        }
    } else if (s->sha_live) {
        mbedtls_sha256_free(&s->sha);
        s->sha_live = false;
    }

    /* Commits the slot as next-to-boot (and re-validates independently). */
    e = esp_ota_set_boot_partition(s->target);
    if (e != ESP_OK) {
        st_unpark(s);
        st_reject(s, NULL, "500 Internal Server Error", "set_boot_partition failed", e);
        return e;
    }

    s->committed = true;
    orb_restart_ota_mark("staged");
    s_ota_busy = false;
    ESP_LOGW(TAG, "ota: staged %d B; boot slot -> %s, reboot to activate", s->clen, s->target->label);

    /* The staging verb's debt is paid: the glass comes back to its owner. The
     * reboot is a separate request and may not come for minutes — a dial
     * parked on "updating" while a board runs a staged-but-unbooted slot would
     * be a lie and a freeze in one. h_reboot parks again on its way out. */
    st_unpark(s);

    char resp[160];
    snprintf(resp, sizeof(resp),
             "{\"state\":\"staged\",\"slot\":\"%s\",\"bytes\":%d,"
             "\"reboot\":\"POST /api/v1/reboot\"}", s->target->label, s->clen);
    st_send(s, "200 OK", memcpy(s->body_static, resp, strlen(resp) + 1), NULL);
    return ESP_OK;
}

/* ---- abort: the one unwind ------------------------------------------------------
 *
 * Today's ota_reject() freed the ops entry the moment a failure landed, and
 * the auth-gate audit reads that promise at the failure site; the same call
 * lives here so the audit has one place to look whatever channel pushed. An
 * erase follows for a refusal that wrote and did not commit — the slot must
 * not hold a half-image the bootloader would trip over by itself. The glass
 * comes off the upload face, the door opens again, and NO restart mark is
 * added here: the caller that abandons a stage says so itself, as h_ota_body
 * always has ("aborted" for a dead connection, "refused" carried by the
 * ladder's own refusal lines). */
/* Abandoning an ANSWERED stage releases it as any terminal answer does;
 * abandoning one that was never answered answers it the way h_ota_body did
 * before OM-F2 — 400 upload aborted by client, the slot unwound. */
void orb_ota_stage_abort(orb_ota_stage_t *s)
{
    if (!s)
        return;
    if ((s->state == ST_WRITING || (s->state == ST_OPEN && s_ota_busy)) && !s->status)
        st_reject(s, &s->h, "400 Bad Request", "upload aborted by client", ESP_OK);
    if (s->h) {
        esp_ota_abort(s->h);      /* frees the ops entry; slot left uncommitted */
        s->h = 0;
    }
    /* written but nothing staged (refused, failed, cut short): the same
     * first-sector erase every post-write refusal pays. Read off `committed`,
     * not the state: the unanswered stage was just answered above, and a LAN
     * refusal in finish() (a short body) answers without erasing itself. */
    if (s->wrote && !s->committed && s->target)
        (void)esp_partition_erase_range(s->target, 0, 4096);
    if (s->parked) {
        orb_theme_upload_unpark();
        s->parked = false;
    }
    if (s->sha_live) {
        mbedtls_sha256_free(&s->sha);
        s->sha_live = false;
    }
    if (s->state == ST_WRITING || (s->state == ST_OPEN && s_ota_busy))
        s_ota_busy = false;
    s->wrote = false;
    s->state = ST_DONE;
}

/* ---- getters ------------------------------------------------------------------
 *
 * The answer is recorded once; every read below is a pointer to the word the
 * ladder already chose. Nothing here allocates, and nothing here changes
 * state: a caller may log, retry, or answer with these in any order. */
bool orb_ota_stage_answered(const orb_ota_stage_t *s)
{
    return s && s->status != NULL;
}

const char *orb_ota_stage_http_status(const orb_ota_stage_t *s)
{
    return s ? s->status : NULL;
}

const char *orb_ota_stage_json(const orb_ota_stage_t *s)
{
    return (s && s->status) ? (s->body ? s->body : "") : NULL;
}

const char *orb_ota_stage_why(const orb_ota_stage_t *s)
{
    return s ? s->why : NULL;
}
