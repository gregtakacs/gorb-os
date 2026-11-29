/* orb_app_licence.c — the licence store (M1f). See orb_app_licence.h; every rule is
 * main/sign/orb_licence.c's. */
#include "orb_app_licence.h"

#include <string.h>

#include "esp_attr.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "nvs.h"
#include "nvs_flash.h"
#include "orb_trusted_keys.h"   /* orb_lic_store_put verifies at receipt */

static const char *TAG = "orb_lic";

#define LIC_PART "storage"
#define LIC_NS   "orb.lic"
#define LIC_HOLDER_KEY "holder"

typedef struct {
    bool             used;
    uint8_t          n;
    uint8_t          raw[ORB_LIC_BYTES_MAX];
    orb_licence_t    lic;          /* parsed; meaningful when verdict is OK */
    orb_lic_result_t verdict;
} lic_ent_t;

typedef struct {
    bool     used;
    char     slug[ORB_LIC_SLUG_MAX + 1];
    uint32_t mark;
} mark_ent_t;

/* The mirror lives in PSRAM; every reader and writer holds s_mu. */
EXT_RAM_BSS_ATTR static struct {
    bool       have_holder;
    uint8_t    holder[ORB_LIC_HOLDER];
    lic_ent_t  lic[ORB_LIC_STORE_MAX];
    mark_ent_t mark[ORB_LIC_STORE_MAX];
} s_ls;

static SemaphoreHandle_t s_mu;
static StaticSemaphore_t s_mu_buf;
static bool              s_loaded;
static volatile bool     s_dirty;
static volatile uint32_t s_gen;

static void lk(void)
{
    if (!s_mu) s_mu = xSemaphoreCreateMutexStatic(&s_mu_buf);
    xSemaphoreTake(s_mu, portMAX_DELAY);
}
static void ulk(void) { xSemaphoreGive(s_mu); }

static lic_ent_t *lic_find(const char *slug)
{
    for (int i = 0; i < ORB_LIC_STORE_MAX; i++)
        if (s_ls.lic[i].used && strcmp(s_ls.lic[i].lic.slug, slug) == 0) return &s_ls.lic[i];
    return NULL;
}

static mark_ent_t *mark_find(const char *slug)
{
    for (int i = 0; i < ORB_LIC_STORE_MAX; i++)
        if (s_ls.mark[i].used && strcmp(s_ls.mark[i].slug, slug) == 0) return &s_ls.mark[i];
    return NULL;
}

/* The pure state the rules read, for one slug. Caller holds s_mu. */
static void state_of(const char *slug, orb_lic_state_t *st)
{
    memset(st, 0, sizeof *st);
    st->have_holder = s_ls.have_holder;
    memcpy(st->holder, s_ls.holder, ORB_LIC_HOLDER);
    const lic_ent_t *l = lic_find(slug);
    if (l) {
        st->have_lic = true;
        st->verdict = l->verdict;
        st->lic = l->lic;
    }
    const mark_ent_t *m = mark_find(slug);
    if (m) {
        st->have_mark = true;
        st->mark = m->mark;
    }
}

static void changed(void)
{
    s_dirty = true;
    s_gen++;
}

esp_err_t orb_lic_store_init(void)
{
    lk();
    if (s_loaded) { ulk(); return ESP_OK; }
    memset(&s_ls, 0, sizeof s_ls);
    s_loaded = true;
    nvs_handle_t h;
    if (nvs_flash_init_partition(LIC_PART) != ESP_OK ||
        nvs_open_from_partition(LIC_PART, LIC_NS, NVS_READONLY, &h) != ESP_OK) {
        ulk();
        return ESP_OK;                          /* no namespace yet: no holder, nothing held */
    }
    size_t hn = ORB_LIC_HOLDER;
    s_ls.have_holder = nvs_get_blob(h, LIC_HOLDER_KEY, s_ls.holder, &hn) == ESP_OK && hn == ORB_LIC_HOLDER;
    nvs_iterator_t it = NULL;
    int nl = 0, nm = 0;
    for (esp_err_t e = nvs_entry_find(LIC_PART, LIC_NS, NVS_TYPE_BLOB, &it); e == ESP_OK;
         e = nvs_entry_next(&it)) {
        nvs_entry_info_t info;
        if (nvs_entry_info(it, &info) != ESP_OK) continue;
        uint8_t buf[ORB_LIC_BYTES_MAX];
        size_t n = sizeof buf;
        if (nvs_get_blob(h, info.key, buf, &n) != ESP_OK) continue;
        if (info.key[0] == 'l' && nl < ORB_LIC_STORE_MAX) {
            lic_ent_t *l = &s_ls.lic[nl];
            /* Structure only: a licence is stored only after its signature verified
             * (orb_lic_store_put), and the boot runs on the main task's small stack, so
             * no ECDSA here (design §6 R6). Editing NVS by hand is past casual. */
            l->verdict = orb_lic_parse(buf, n, &l->lic);
            if (l->verdict != ORB_LIC_OK) continue;
            memcpy(l->raw, buf, n);
            l->n = (uint8_t)n;
            l->used = true;
            nl++;
        } else if (info.key[0] == 'w' && nm < ORB_LIC_STORE_MAX && n >= 6 && buf[0] >= 1 &&
                   buf[0] <= ORB_LIC_SLUG_MAX && n == (size_t)buf[0] + 5u &&
                   orb_lic_slug_ok((const char *)buf + 1, buf[0])) {
            mark_ent_t *m = &s_ls.mark[nm++];
            memcpy(m->slug, buf + 1, buf[0]);
            m->slug[buf[0]] = '\0';
            const uint8_t *p = buf + 1 + buf[0];
            m->mark = (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
            m->used = true;
        }
    }
    nvs_release_iterator(it);
    nvs_close(h);
    ESP_LOGI(TAG, "licences: holder %s, %d licence%s, %d watermark%s", s_ls.have_holder ? "set" : "none",
             nl, nl == 1 ? "" : "s", nm, nm == 1 ? "" : "s");
    ulk();
    return ESP_OK;
}

orb_lic_rule_t orb_lic_store_rule(const char *slug)
{
    orb_lic_state_t st;
    lk();
    state_of(slug ? slug : "", &st);
    ulk();
    return orb_lic_rule(slug, &st);
}

bool orb_lic_store_holder(uint8_t out[ORB_LIC_HOLDER])
{
    lk();
    const bool have = s_ls.have_holder;
    if (have && out) memcpy(out, s_ls.holder, ORB_LIC_HOLDER);
    ulk();
    return have;
}

bool orb_lic_store_set_holder(const uint8_t holder[ORB_LIC_HOLDER])
{
    lk();
    const bool same = s_ls.have_holder && memcmp(s_ls.holder, holder, ORB_LIC_HOLDER) == 0;
    if (!same) {
        memset(&s_ls, 0, sizeof s_ls);          /* another account's licences go with it */
        s_ls.have_holder = true;
        memcpy(s_ls.holder, holder, ORB_LIC_HOLDER);
        changed();
        ESP_LOGI(TAG, "the site named a new holder: licences start again");
    }
    ulk();
    return !same;
}

void orb_lic_store_clear(void)
{
    lk();
    bool any = s_ls.have_holder;
    for (int i = 0; i < ORB_LIC_STORE_MAX && !any; i++) any = s_ls.lic[i].used || s_ls.mark[i].used;
    if (any) {
        memset(&s_ls, 0, sizeof s_ls);
        changed();
        ESP_LOGI(TAG, "the link went: no holder, no licences");
    }
    ulk();
}

orb_lic_result_t orb_lic_store_put(const char *text, size_t n, char slug_out[ORB_LIC_SLUG_MAX + 1],
                                   orb_lic_rule_t *why)
{
    uint8_t raw[ORB_LIC_BYTES_MAX];
    size_t rn = 0;
    orb_licence_t fresh;
    if (slug_out) slug_out[0] = '\0';
    if (why) *why = ORB_LIC_BAD;
    if (!text || n > ORB_LIC_TEXT_MAX || !orb_lic_b64url_decode(text, n, raw, sizeof raw, &rn))
        return ORB_LIC_MALFORMED;
    const orb_lic_result_t v = orb_lic_verify(raw, rn, &fresh, orb_trusted_keys, orb_trusted_keys_n);
    if (v != ORB_LIC_OK) return v;
    if (slug_out) memcpy(slug_out, fresh.slug, sizeof fresh.slug);
    orb_lic_state_t st;
    orb_lic_rule_t w;
    lk();
    state_of(fresh.slug, &st);
    const orb_lic_put_t put = orb_lic_put_decide(&fresh, &st, &w);
    orb_lic_result_t ret = ORB_LIC_OK;
    if (put == ORB_LIC_PUT_STORE) {
        lic_ent_t *l = lic_find(fresh.slug);
        for (int i = 0; !l && i < ORB_LIC_STORE_MAX; i++)
            if (!s_ls.lic[i].used) l = &s_ls.lic[i];
        if (!l) {
            ESP_LOGW(TAG, "licence for %s not kept: the store holds %d already", fresh.slug, ORB_LIC_STORE_MAX);
            ret = ORB_LIC_NOMEM;
        } else {
            memcpy(l->raw, raw, rn);
            l->n = (uint8_t)rn;
            l->lic = fresh;
            l->verdict = ORB_LIC_OK;
            l->used = true;
            changed();
        }
    }
    ulk();
    if (why) *why = w;
    return ret;
}

void orb_lic_store_withdraw(const char *slug)
{
    if (!slug || !orb_lic_slug_ok(slug, strlen(slug))) return;
    lk();
    lic_ent_t *l = lic_find(slug);
    mark_ent_t *m = mark_find(slug);
    bool have = false;
    const uint32_t w = orb_lic_withdraw_mark(m != NULL, m ? m->mark : 0, l && l->verdict == ORB_LIC_OK,
                                             l ? l->lic.issued : 0, &have);
    if (l) {
        memset(l, 0, sizeof *l);
        changed();
    }
    if (have && (!m || m->mark != w)) {
        for (int i = 0; !m && i < ORB_LIC_STORE_MAX; i++)
            if (!s_ls.mark[i].used) m = &s_ls.mark[i];
        if (m) {
            m->used = true;
            strlcpy(m->slug, slug, sizeof m->slug);
            m->mark = w;
            changed();
        } else {
            ESP_LOGW(TAG, "watermark for %s not kept: the store holds %d already", slug, ORB_LIC_STORE_MAX);
        }
    }
    if (l || have) ESP_LOGI(TAG, "licence for %s withdrawn", slug);
    ulk();
}

uint32_t orb_lic_store_gen(void) { return s_gen; }
bool     orb_lic_store_dirty(void) { return s_dirty; }

void orb_lic_store_flush(void)
{
    if (!s_dirty) return;
    nvs_handle_t h;
    if (nvs_flash_init_partition(LIC_PART) != ESP_OK ||
        nvs_open_from_partition(LIC_PART, LIC_NS, NVS_READWRITE, &h) != ESP_OK) {
        ESP_LOGW(TAG, "licences: the store would not open for writing");
        return;
    }
    lk();
    s_dirty = false;
    esp_err_t e = nvs_erase_all(h);
    /* watermarks, then licences, then the holder: a cut write leaves no holder */
    for (int i = 0; e == ESP_OK && i < ORB_LIC_STORE_MAX; i++) {
        const mark_ent_t *m = &s_ls.mark[i];
        if (!m->used) continue;
        uint8_t buf[ORB_LIC_SLUG_MAX + 5];
        const size_t sl = strlen(m->slug);
        buf[0] = (uint8_t)sl;
        memcpy(buf + 1, m->slug, sl);
        buf[1 + sl] = (uint8_t)m->mark;
        buf[2 + sl] = (uint8_t)(m->mark >> 8);
        buf[3 + sl] = (uint8_t)(m->mark >> 16);
        buf[4 + sl] = (uint8_t)(m->mark >> 24);
        char key[16];
        orb_lic_nvs_key('w', m->slug, key);
        e = nvs_set_blob(h, key, buf, sl + 5);
    }
    for (int i = 0; e == ESP_OK && i < ORB_LIC_STORE_MAX; i++) {
        const lic_ent_t *l = &s_ls.lic[i];
        if (!l->used) continue;
        uint8_t buf[ORB_LIC_BYTES_MAX];        /* the source is PSRAM: the write takes it from here */
        memcpy(buf, l->raw, l->n);
        char key[16];
        orb_lic_nvs_key('l', l->lic.slug, key);
        e = nvs_set_blob(h, key, buf, l->n);
    }
    if (e == ESP_OK && s_ls.have_holder) {
        uint8_t hb[ORB_LIC_HOLDER];
        memcpy(hb, s_ls.holder, sizeof hb);
        e = nvs_set_blob(h, LIC_HOLDER_KEY, hb, sizeof hb);
    }
    if (e == ESP_OK) e = nvs_commit(h);
    if (e != ESP_OK) {
        s_dirty = true;                        /* the next flush tries again */
        ESP_LOGW(TAG, "licences: the store write failed (%s)", esp_err_to_name(e));
    }
    ulk();
    nvs_close(h);
}
