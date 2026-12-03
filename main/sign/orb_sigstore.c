/* orb_sigstore.c — the downgrade log in NVS (K1 step 2).
 *
 * Blob "downlog" in namespace `orb.sig` on the `storage` partition: a versioned
 * fixed-layout list, newest first, at most four entries. The layout is written
 * out byte by byte below so a future orb (and the cable-side tools) can read it
 * without this file:
 *
 *   off  0: u8 version (=1)
 *   off  1: u8 count   (0..4)
 *   off  2: entries[count], each 80 bytes, newest first:
 *            +0  char kind[12]   NUL-padded ("firmware" / "app")
 *            +12 char from[32]   the installed stamp, NUL-terminated
 *            +44 char to[32]     the incoming stamp, NUL-terminated
 *            +76 u32 uptime_s    monotonic seconds at the moment of the allow
 *
 * A blob that does not validate (wrong version, over-full count, a field that
 * is not printable ASCII inside its declared bytes) is ignored and rewritten —
 * the log is an audit trail, not a config, and a corrupt one starts fresh
 * rather than pinning the door shut. Same boot-own-the-partition idiom as
 * main/power/idle_dim.c: init the partition, then open the namespace.
 */
#include "orb_sigstore.h"
#include "orb_version.h"     /* F9: a same-release rebuild is named as one, not as a downgrade */

#include <stdio.h>
#include <string.h>

#include "esp_log.h"
#include "esp_timer.h"
#include "nvs.h"
#include "nvs_flash.h"

#define SIG_NVS_PARTITION "storage"
#define SIG_NVS_NAMESPACE "orb.sig"
#define SIG_NVS_KEY       "downlog"

#define DL_VERSION   1
#define DL_MAX       4                    /* entries kept                   */
#define DL_KIND_LEN  12
#define DL_VER_LEN   32                   /* both stamps fit esp_app_desc_t */
#define DL_ENT_SZ    (DL_KIND_LEN + DL_VER_LEN + DL_VER_LEN + 4)
#define DL_BLOB_SZ   (2 + DL_MAX * DL_ENT_SZ)

static const char *TAG = "sigstore";

typedef struct {
    char kind[DL_KIND_LEN];
    char from[DL_VER_LEN];
    char to[DL_VER_LEN];
    uint32_t uptime_s;
} dl_ent_t;

/* The band the core's ask words keep: control bytes and UTF-8 cannot name a
 * version or a kind, and a blob holding them means the blob is not ours. */
static bool dl_printable(const char *s, size_t n)
{
    for (size_t i = 0; i < n; i++) {
        const unsigned char c = (unsigned char)s[i];
        if (c == '\0') return true;                     /* NUL-padded tail */
        if (c < 0x20 || c > 0x7E) return false;
    }
    return true;
}

static size_t dl_parse(const uint8_t *blob, size_t len, dl_ent_t *out, size_t out_cap)
{
    if (len != DL_BLOB_SZ || blob[0] != DL_VERSION) return 0;
    const size_t n = blob[1];
    if (n == 0 || n > DL_MAX) return 0;
    size_t kept = 0;
    for (size_t i = 0; i < n && kept < out_cap; i++) {
        const uint8_t *e = blob + 2 + i * DL_ENT_SZ;
        char kind[DL_KIND_LEN], from[DL_VER_LEN], to[DL_VER_LEN];
        memcpy(kind, e,                  sizeof kind);
        memcpy(from, e + DL_KIND_LEN,    sizeof from);
        memcpy(to,   e + DL_KIND_LEN + DL_VER_LEN, sizeof to);
        if (!dl_printable(kind, sizeof kind) || kind[0] == '\0' ||
            !dl_printable(from, sizeof from) || from[0] == '\0' ||
            !dl_printable(to, sizeof to)   || to[0] == '\0')
            return 0;                                   /* one bad entry: whole blob is junk */
        memcpy(out[kept].kind, kind, sizeof kind);
        memcpy(out[kept].from, from, sizeof from);
        memcpy(out[kept].to,   to,   sizeof to);
        memcpy(&out[kept].uptime_s, e + DL_KIND_LEN + 2 * DL_VER_LEN, 4);
        kept++;
    }
    return kept;
}

static void dl_serialize(const dl_ent_t *ents, size_t n, uint8_t *blob)
{
    memset(blob, 0, DL_BLOB_SZ);
    blob[0] = DL_VERSION;
    blob[1] = (uint8_t)n;
    for (size_t i = 0; i < n; i++) {
        uint8_t *e = blob + 2 + i * DL_ENT_SZ;
        memcpy(e, ents[i].kind, DL_KIND_LEN);
        memcpy(e + DL_KIND_LEN, ents[i].from, DL_VER_LEN);
        memcpy(e + DL_KIND_LEN + DL_VER_LEN, ents[i].to, DL_VER_LEN);
        memcpy(e + DL_KIND_LEN + 2 * DL_VER_LEN, &ents[i].uptime_s, 4);
    }
}

/* Trim to what the fields can carry: a kind is a word, the stamps are versions.
 * Longer input is truncated, never refused — the fact to keep is the downgrade,
 * and dropping a tail byte beats dropping the entry. */
static void dl_fix(char *dst, size_t dstsz, const char *src)
{
    size_t i = 0;
    for (; src && src[i]; i++) {
        unsigned char c = (unsigned char)src[i];
        if (c < 0x20 || c > 0x7E) c = '?';
        if (i + 1 >= dstsz) break;
        dst[i] = (char)c;
    }
    dst[i < dstsz ? i : dstsz - 1] = '\0';
}

/* F9 (v1.9.16c bench): what an allowed entry was, in words. The log keeps every allow the
 * knob blessed, and they are not all downgrades: two stamps of the same release with a
 * different build ("v1.9.16+11cfd01 -> v1.9.16+c7e2df0") are a same-release rebuild, and a
 * stamp that does not parse cannot be placed at all — the same three-way split the OTA card's
 * own words make. Read from the stored fields (bounded: a field may fill its width with no
 * NUL), using the last word of each so an app entry's "clock v1.8.2" compares its version. */
static void dl_last_word(char *dst, size_t dstsz, const char *field, size_t width)
{
    size_t n = 0;
    while (n < width && field[n]) n++;
    size_t b = n;
    while (b > 0 && field[b - 1] != ' ') b--;
    size_t k = n - b;
    if (k >= dstsz) k = dstsz - 1;
    memcpy(dst, field + b, k);
    dst[k] = '\0';
}

static const char *dl_what(const char *from, const char *to)
{
    char f[DL_VER_LEN + 1], t[DL_VER_LEN + 1];
    dl_last_word(f, sizeof f, from, DL_VER_LEN);
    dl_last_word(t, sizeof t, to, DL_VER_LEN);
    int cmp = 0;
    if (orb_version_cmp(f, t, &cmp) != 0) return "unprovable install";
    return cmp == 0 ? "same-release rebuild" : "downgrade";
}

void orb_sigstore_downlog(const char *kind, const char *from, const char *to)
{
    char k[DL_KIND_LEN], f[DL_VER_LEN], t[DL_VER_LEN];
    memset(k, 0, sizeof k); memset(f, 0, sizeof f); memset(t, 0, sizeof t);
    dl_fix(k, sizeof k, kind);
    dl_fix(f, sizeof f, from);
    dl_fix(t, sizeof t, to);
    ESP_LOGW(TAG, "%s allowed: %s %s -> %s", dl_what(f, t), k, f, t);

    if (nvs_flash_init_partition(SIG_NVS_PARTITION) != ESP_OK) {
        ESP_LOGE(TAG, "storage not mountable: downgrade not logged");
        return;
    }
    nvs_handle_t h;
    if (nvs_open_from_partition(SIG_NVS_PARTITION, SIG_NVS_NAMESPACE,
                                NVS_READWRITE, &h) != ESP_OK) {
        ESP_LOGE(TAG, "orb.sig closed: downgrade not logged");
        return;
    }

    /* Read what is kept, shift it down, and put the new fact at the head. */
    dl_ent_t old[DL_MAX];
    size_t n_old = 0;
    uint8_t blob[DL_BLOB_SZ];
    size_t len = sizeof blob;
    if (nvs_get_blob(h, SIG_NVS_KEY, blob, &len) == ESP_OK)
        n_old = dl_parse(blob, len, old, DL_MAX);        /* junk reads as empty */

    dl_ent_t ents[DL_MAX];
    size_t n = 0;
    memcpy(ents[n].kind, k, sizeof k);                   /* this one first */
    memset(ents[n].kind + strlen(k) + 1, 0, sizeof k - strlen(k) - 1);
    memcpy(ents[n].from, f, sizeof f);
    memcpy(ents[n].to,   t, sizeof t);
    ents[n].uptime_s = (uint32_t)(esp_timer_get_time() / 1000000);
    n++;
    for (size_t i = 0; i < n_old && n < DL_MAX; i++) ents[n++] = old[i];

    dl_serialize(ents, n, blob);
    const esp_err_t e = nvs_set_blob(h, SIG_NVS_KEY, blob, sizeof blob);
    if (e == ESP_OK) nvs_commit(h);
    else ESP_LOGE(TAG, "downlog write failed (%s)", esp_err_to_name(e));
    nvs_close(h);
}

void orb_sigstore_print_downlog(void)
{
    if (nvs_flash_init_partition(SIG_NVS_PARTITION) != ESP_OK)
        return;                                          /* no storage yet: nothing to say */
    nvs_handle_t h;
    if (nvs_open_from_partition(SIG_NVS_PARTITION, SIG_NVS_NAMESPACE,
                                NVS_READONLY, &h) != ESP_OK)
        return;                                          /* no namespace yet: no downgrades */
    uint8_t blob[DL_BLOB_SZ];
    size_t len = sizeof blob;
    if (nvs_get_blob(h, SIG_NVS_KEY, blob, &len) != ESP_OK) {
        nvs_close(h);
        return;
    }
    nvs_close(h);

    dl_ent_t ents[DL_MAX];
    const size_t n = dl_parse(blob, len, ents, DL_MAX);
    if (!n) {
        ESP_LOGI(TAG, "downlog present but not readable: starting fresh");
        return;
    }
    for (size_t i = 0; i < n; i++)
        ESP_LOGI(TAG, "%s #%u (up +%lus): %s %s -> %s",
                 dl_what(ents[i].from, ents[i].to), (unsigned)(i + 1), (unsigned long)ents[i].uptime_s,
                 ents[i].kind, ents[i].from, ents[i].to);
}

size_t orb_sigstore_downlog_text(char *out, size_t cap)
{
    if (!out || !cap) return 0;
    out[0] = '\0';
    if (nvs_flash_init_partition(SIG_NVS_PARTITION) != ESP_OK)
        return 0;                                        /* no storage: no downgrades */
    nvs_handle_t h;
    if (nvs_open_from_partition(SIG_NVS_PARTITION, SIG_NVS_NAMESPACE,
                                NVS_READONLY, &h) != ESP_OK)
        return 0;                                        /* no namespace yet */
    uint8_t blob[DL_BLOB_SZ];
    size_t len = sizeof blob;
    const esp_err_t e = nvs_get_blob(h, SIG_NVS_KEY, blob, &len);
    nvs_close(h);
    if (e != ESP_OK) return 0;

    dl_ent_t ents[DL_MAX];
    const size_t n = dl_parse(blob, len, ents, DL_MAX);  /* junk reads as none */
    size_t o = 0;
    for (size_t i = 0; i < n; i++) {
        /* Bounded by the field widths: dl_parse accepts a field that is printable to its
         * last byte with no NUL, and a plain %s would read on into the next field. */
        const int w = snprintf(out + o, cap - o, "# %s #%u (up +%lus): %.*s %.*s -> %.*s\n",
                               dl_what(ents[i].from, ents[i].to),
                               (unsigned)(i + 1), (unsigned long)ents[i].uptime_s,
                               DL_KIND_LEN, ents[i].kind, DL_VER_LEN, ents[i].from,
                               DL_VER_LEN, ents[i].to);
        if (w < 0 || (size_t)w >= cap - o) {
            out[o] = '\0';                               /* the partial line is dropped whole */
            break;
        }
        o += (size_t)w;
    }
    return o;
}

/* ── Developer mode and the legacy list (K1 step 3) ───────────────────────
 *
 * Three more keys in the same namespace. `devmode` is a u8 the Settings
 * toggle owns; the boot rule only reads it. `legacy` is the first boot's
 * photo of what was already installed: version byte, then entries of slot u8
 * plus hdr_crc u32, little-endian — a slot leaves the list only by being
 * uninstalled, and the marker beside it (`legdone`) makes the photo once.
 */

#define SIG_KEY_DEVMODE "devmode"
#define SIG_KEY_LEGACY  "legacy"
#define SIG_KEY_LEGDONE "legdone"

#define LG_VERSION   1
#define LG_MAX       8                       /* the eight app slots          */
#define LG_ENT_SZ    5                       /* slot u8 + hdr_crc u32        */
#define LG_BLOB_SZ   (1 + LG_MAX * LG_ENT_SZ)

bool orb_sigstore_devmode(void)
{
    if (nvs_flash_init_partition(SIG_NVS_PARTITION) != ESP_OK)
        return false;
    nvs_handle_t h;
    if (nvs_open_from_partition(SIG_NVS_PARTITION, SIG_NVS_NAMESPACE,
                                NVS_READONLY, &h) != ESP_OK)
        return false;                                        /* no namespace yet: off */
    uint8_t v = 0;
    if (nvs_get_u8(h, SIG_KEY_DEVMODE, &v) != ESP_OK)
        v = 0;
    nvs_close(h);
    return v != 0;
}

/* The namespace open every key below pays, once. `write` picks the mode the
 * same way the downlog's helpers above pick theirs. */
static bool nvs_open_sig(nvs_handle_t *h, bool write)
{
    if (nvs_flash_init_partition(SIG_NVS_PARTITION) != ESP_OK) return false;
    return nvs_open_from_partition(SIG_NVS_PARTITION, SIG_NVS_NAMESPACE,
                                   write ? NVS_READWRITE : NVS_READONLY, h) == ESP_OK;
}

/* The one write of the developer-mode flag, and the only one anyone may make: the
 * same key, the same namespace, the same partition — which is also why a factory
 * reset (`nvs_flash_erase_partition("storage")`, orb_net.c) puts the orb back to
 * off. A store that will not open refuses: no promise the verifier cannot read. */
esp_err_t orb_sigstore_set_devmode(bool on)
{
    nvs_handle_t h;
    if (!nvs_open_sig(&h, true)) return ESP_ERR_NOT_FOUND;
    esp_err_t e = nvs_set_u8(h, SIG_KEY_DEVMODE, (uint8_t)(on ? 1 : 0));
    if (e == ESP_OK) {
        e = nvs_commit(h);
        if (e == ESP_OK)
            ESP_LOGW(TAG, "developer mode %s (knob)", on ? "on" : "off");
    }
    nvs_close(h);
    return e;
}

/* The blob is the photo exactly as the caller composed it, so it only has to
 * be well-formed here: right version, whole entries, sane length. Anything
 * else reads as no list at all — an orb that holds nothing licensed loads
 * nothing, which is the direction the rule always errs. */
int orb_sigstore_legacy_load(uint8_t slots[8], uint32_t crcs[8])
{
    nvs_handle_t h;
    if (!nvs_open_sig(&h, false)) return 0;
    uint8_t blob[LG_BLOB_SZ];
    size_t len = sizeof blob;
    const esp_err_t e = nvs_get_blob(h, SIG_KEY_LEGACY, blob, &len);
    nvs_close(h);
    if (e != ESP_OK || len < 1 || blob[0] != LG_VERSION || (len - 1) % LG_ENT_SZ != 0)
        return 0;
    const int n = (int)((len - 1) / LG_ENT_SZ);
    if (n > LG_MAX) return 0;
    for (int i = 0; i < n; i++) {
        const uint8_t *en = blob + 1 + i * LG_ENT_SZ;
        slots[i] = en[0];
        crcs[i] = (uint32_t)en[1] | ((uint32_t)en[2] << 8) |
                  ((uint32_t)en[3] << 16) | ((uint32_t)en[4] << 24);
    }
    return n;
}

esp_err_t orb_sigstore_legacy_capture(const uint8_t *slots, const uint32_t *crcs, int n)
{
    if (n < 0 || n > LG_MAX || (n > 0 && (!slots || !crcs))) return ESP_ERR_INVALID_ARG;
    nvs_handle_t h;
    if (!nvs_open_sig(&h, true)) return ESP_FAIL;
    uint8_t blob[LG_BLOB_SZ];
    blob[0] = LG_VERSION;
    for (int i = 0; i < n; i++) {
        uint8_t *en = blob + 1 + i * LG_ENT_SZ;
        en[0] = slots[i];
        en[1] = (uint8_t)crcs[i];
        en[2] = (uint8_t)(crcs[i] >> 8);
        en[3] = (uint8_t)(crcs[i] >> 16);
        en[4] = (uint8_t)(crcs[i] >> 24);
    }
    esp_err_t e = nvs_set_blob(h, SIG_KEY_LEGACY, blob, (size_t)(1 + n * LG_ENT_SZ));
    if (e == ESP_OK) e = nvs_set_u8(h, SIG_KEY_LEGDONE, 1);   /* even an empty photo is taken */
    if (e == ESP_OK) nvs_commit(h);
    nvs_close(h);
    if (e != ESP_OK) ESP_LOGE(TAG, "legacy capture failed (%s)", esp_err_to_name(e));
    return e;
}

bool orb_sigstore_legacy_done(void)
{
    nvs_handle_t h;
    if (!nvs_open_sig(&h, false)) return false;
    uint8_t v = 0;
    if (nvs_get_u8(h, SIG_KEY_LEGDONE, &v) != ESP_OK)
        v = 0;
    nvs_close(h);
    return v != 0;
}

esp_err_t orb_sigstore_legacy_drop(uint8_t slot)
{
    nvs_handle_t h;
    if (!nvs_open_sig(&h, true)) return ESP_FAIL;
    uint8_t blob[LG_BLOB_SZ];
    size_t len = sizeof blob;
    esp_err_t e = nvs_get_blob(h, SIG_KEY_LEGACY, blob, &len);
    if (e != ESP_OK || len < 1 || blob[0] != LG_VERSION ||
        (len - 1) % LG_ENT_SZ != 0 || len > LG_BLOB_SZ) {
        nvs_close(h);
        return e == ESP_ERR_NVS_NOT_FOUND ? ESP_OK : ESP_FAIL;  /* nothing to drop */
    }
    const int n = (int)((len - 1) / LG_ENT_SZ);
    int kept = 0;
    for (int i = 0; i < n; i++)
        if (blob[1 + i * LG_ENT_SZ] != slot) {
            if (kept != i) memcpy(blob + 1 + kept * LG_ENT_SZ, blob + 1 + i * LG_ENT_SZ, LG_ENT_SZ);
            kept++;
        }
    if (kept == n) { nvs_close(h); return ESP_OK; }            /* never on the list */
    e = nvs_set_blob(h, SIG_KEY_LEGACY, blob, (size_t)(1 + kept * LG_ENT_SZ));
    if (e == ESP_OK) nvs_commit(h);
    nvs_close(h);
    return e;
}
