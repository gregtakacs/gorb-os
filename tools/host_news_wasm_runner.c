/* host_news_wasm_runner.c: the shipped news module, run in the orb's own interpreter (wasm3,
 * components/wasm3) on the host, against a fake orb, with every entry call held to a time
 * budget modelled on the firmware's (tools/host_news_wasm_test.py drives it).
 *
 * The model: wasm3 is built with op profiling on and every executed wasm3 op counted; the orb's
 * clock (uptime_us, now) advances one microsecond per op (US_PER_OP), plus a fixed cost for each
 * import that does real work on the device (a canvas fill, a line of text, a label composed).
 * The budget is the firmware's: an entry call traps once it has run past BUDGET_US, checked in
 * m3_Yield as main/app/orb_app_wasm.c checks it, and the runner reports each entry's worst call.
 *
 *   runner <news.wasm> <feeds.tsv> [<theme-rows.tsv> <theme-values.bin> [<values layout>]]
 *
 * feeds.tsv: url \t status \t err \t body-file \t etag   (one line per feed the fake serves)
 * Output: "LOG <line>", "CALL <entry> <calls> <worst us>", "TRAP <entry> <us>", "REQ <url>". */
#include <inttypes.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "wasm3.h"

#define US_PER_OP      1           /* 1 M wasm3 ops a second: a floor for the ESP32-S3 */
#define CALL_BUDGET_US 250000      /* ORB_WASM_CALL_BUDGET_MS */
#define INIT_BUDGET_US 1000000     /* ORB_WASM_INIT_BUDGET_MS */
/* what the device spends inside the imports that draw (estimates, generous) */
#define COST_CV_FILL   4000
#define COST_CV_TEXT   1500
#define COST_CV_FLUSH  2000
#define COST_CV_SHAPE  200
#define COST_LABEL     100         /* stage_text copies the string; the frame composes it (orb_stage.c) */
#define LABEL_TEXT_MAX 192         /* orb_stage.c: a label's string, NUL included; the rest is cut */
#define COST_IMPORT    20

uint64_t g_ops;                    /* counted by the patched ProfileHit */
static uint64_t g_extra_us, g_wall_us, g_call_start, g_budget;
static bool g_over;
static int traps;                  /* budget overruns, and labels cut by the OS */

static uint64_t now_us(void) { return g_wall_us + g_ops * US_PER_OP + g_extra_us; }

M3Result m3_Yield(void)
{
    if (now_us() - g_call_start > g_budget) { g_over = true; return "[trap] the app ran past its time budget"; }
    return m3Err_none;
}

/* ---- the fake orb -------------------------------------------------------------------- */

typedef struct { char url[256]; int status, err; char path[512]; char etag[64]; } feed_t;
static feed_t F[64];
static int nF;
static struct { bool busy, live; int polls; int status, err; uint8_t *body; uint32_t len; const feed_t *f; } N;
static int32_t cfg_pubs = 0x3F, cfg_topics = 0x47, cfg_lines = 0, cfg_every = 0;
static uint32_t cfg_gen = 1;
static bool g_themed;
typedef struct { int tag, shape, x, y, w, h, px, py; } row_t;
static row_t R[64];
static int nR;
static uint8_t V[4096];
static uint32_t nV, vVer = 1;   /* the values' layout version, 1 unless the runner is told */
static char g_text[64][800];
static int g_tone[64];

static const char *gstr(void *mem, uint32_t off)
{
    if (!off) return NULL;
    const char *s = (const char *)mem + off;
    return memchr(s, 0, (size_t)(m3_GetMemorySizeAt(mem) - off)) ? s : "";
}

#define CHARGE(us) (g_extra_us += (us))

m3ApiRawFunction(f_now)
{
    m3ApiReturnType(int32_t);
    m3ApiGetArgMem(int64_t *, sec);
    m3ApiGetArgMem(int32_t *, frac);
    CHARGE(COST_IMPORT);
    *sec = 1795833600 + (int64_t)(now_us() / 1000000);
    *frac = 0;
    m3ApiReturn(1);
}
m3ApiRawFunction(f_uptime_us) { m3ApiReturnType(int64_t); CHARGE(COST_IMPORT); m3ApiReturn((int64_t)now_us()); }
m3ApiRawFunction(f_localtime)
{
    m3ApiReturnType(int32_t);
    m3ApiGetArg(int64_t, t);
    m3ApiGetArgMem(int32_t *, o);
    CHARGE(COST_IMPORT);
    const int64_t d = t % 86400;
    const int32_t v[9] = { (int32_t)(d % 60), (int32_t)(d / 60 % 60), (int32_t)(d / 3600), 28, 10, 126, 6, 331, 0 };
    memcpy(o, v, sizeof v);
    m3ApiReturn(0);
}
m3ApiRawFunction(f_log) { m3ApiGetArg(uint32_t, p); CHARGE(COST_IMPORT); printf("LOG %s\n", gstr(_mem, p)); m3ApiSuccess(); }
m3ApiRawFunction(f_icon) { m3ApiReturnType(int32_t); m3ApiGetArg(uint32_t, a); m3ApiGetArg(uint32_t, b); m3ApiGetArg(uint32_t, c); m3ApiReturn(0); }
m3ApiRawFunction(f_void) { m3ApiSuccess(); }
m3ApiRawFunction(f_set_beat) { m3ApiReturnType(int32_t); m3ApiGetArg(uint32_t, ms); m3ApiReturn(0); }
m3ApiRawFunction(f_units) { m3ApiReturnType(int32_t); m3ApiGetArgMem(uint8_t *, o); memset(o, 0, 8); m3ApiReturn(0); }
m3ApiRawFunction(f_zero) { m3ApiReturnType(int32_t); m3ApiReturn(0); }
m3ApiRawFunction(f_cfg_gen) { m3ApiReturnType(uint32_t); m3ApiReturn(cfg_gen); }
m3ApiRawFunction(f_cfg_get)
{
    m3ApiReturnType(int32_t);
    m3ApiGetArg(uint32_t, idp);
    m3ApiGetArgMem(int32_t *, out);
    const char *id = gstr(_mem, idp);
    if (!strcmp(id, "pubs")) *out = cfg_pubs;
    else if (!strcmp(id, "topics")) *out = cfg_topics;
    else if (!strcmp(id, "lines")) *out = cfg_lines;
    else if (!strcmp(id, "every")) *out = cfg_every;
    else m3ApiReturn(0x105);
    m3ApiReturn(0);
}
m3ApiRawFunction(f_cv_create) { m3ApiReturnType(int32_t); m3ApiGetArg(int32_t, p); m3ApiGetArg(int32_t, w); m3ApiGetArg(int32_t, h); m3ApiReturn(1); }
m3ApiRawFunction(f_cv_fill) { m3ApiGetArg(int32_t, h); m3ApiGetArg(uint32_t, c); CHARGE(COST_CV_FILL); m3ApiSuccess(); }
m3ApiRawFunction(f_cv_text)
{
    m3ApiGetArg(int32_t, h); m3ApiGetArg(int32_t, x); m3ApiGetArg(int32_t, y); m3ApiGetArg(int32_t, w);
    m3ApiGetArg(int32_t, f); m3ApiGetArg(uint32_t, c); m3ApiGetArg(uint32_t, s);
    CHARGE(COST_CV_TEXT);
    m3ApiSuccess();
}
m3ApiRawFunction(f_cv_line)
{
    m3ApiGetArg(int32_t, h); m3ApiGetArg(int32_t, a); m3ApiGetArg(int32_t, b); m3ApiGetArg(int32_t, c);
    m3ApiGetArg(int32_t, d); m3ApiGetArg(uint32_t, e);
    CHARGE(COST_CV_SHAPE);
    m3ApiSuccess();
}
m3ApiRawFunction(f_cv_disc)
{
    m3ApiGetArg(int32_t, h); m3ApiGetArg(int32_t, a); m3ApiGetArg(int32_t, b); m3ApiGetArg(int32_t, c); m3ApiGetArg(uint32_t, e);
    CHARGE(COST_CV_SHAPE);
    m3ApiSuccess();
}
m3ApiRawFunction(f_cv_flush) { m3ApiGetArg(int32_t, h); CHARGE(COST_CV_FLUSH); m3ApiSuccess(); }

m3ApiRawFunction(f_stage_open)
{
    m3ApiReturnType(int32_t);
    m3ApiGetArgMem(uint8_t *, o);
    if (!g_themed) m3ApiReturn(0x105);
    memset(o, 0, 16);
    o[0] = (uint8_t)nR;
    m3ApiReturn(0);
}
m3ApiRawFunction(f_stage_row)
{
    m3ApiReturnType(int32_t);
    m3ApiGetArg(int32_t, i);
    m3ApiGetArgMem(uint8_t *, o);
    if (!g_themed || i < 0 || i >= nR) m3ApiReturn(0x105);
    const row_t *r = &R[i];
    memset(o, 0, 64);
    uint16_t w = (uint16_t)r->w, h = (uint16_t)r->h, tag = (uint16_t)r->tag;
    int16_t px = (int16_t)r->px, py = (int16_t)r->py, cx = (int16_t)(r->x + r->px), cy = (int16_t)(r->y + r->py);
    memcpy(o, &w, 2); memcpy(o + 2, &h, 2); memcpy(o + 8, &px, 2); memcpy(o + 10, &py, 2);
    memcpy(o + 12, &cx, 2); memcpy(o + 14, &cy, 2); memcpy(o + 32, &tag, 2); o[35] = (uint8_t)r->shape;
    m3ApiReturn(0);
}
m3ApiRawFunction(f_stage_values)
{
    m3ApiReturnType(uint32_t);
    m3ApiGetArgMem(uint8_t *, buf);
    m3ApiGetArg(uint32_t, cap);
    m3ApiGetArgMem(uint32_t *, ver);
    if (!g_themed) m3ApiReturn(0);
    memcpy(buf, V, nV < cap ? nV : cap);
    *ver = vVer;
    m3ApiReturn(nV);
}
m3ApiRawFunction(f_stage_text)
{
    m3ApiReturnType(int32_t);
    m3ApiGetArg(int32_t, i);
    m3ApiGetArg(uint32_t, sp);
    m3ApiGetArg(int32_t, tone);
    const char *s = gstr(_mem, sp);
    if (s && strlen(s) >= LABEL_TEXT_MAX) { printf("TRUNC label %d: %zu bytes\n", i, strlen(s)); traps++; }
    if (i >= 0 && i < 64 && (strcmp(g_text[i], s) || g_tone[i] != tone)) {   /* the OS recomposes on a change */
        snprintf(g_text[i], sizeof g_text[i], "%s", s);
        g_tone[i] = tone;
        CHARGE(COST_LABEL);
    }
    m3ApiReturn(1);
}
m3ApiRawFunction(f_stage_pose) { m3ApiGetArg(int32_t, i); m3ApiGetArg(int32_t, a); m3ApiGetArg(int32_t, x); m3ApiGetArg(int32_t, y); CHARGE(COST_IMPORT); m3ApiSuccess(); }

static const feed_t *find_feed(const char *url)
{
    for (int i = 0; i < nF; i++) if (!strcmp(F[i].url, url)) return &F[i];
    return NULL;
}
m3ApiRawFunction(f_net_request)
{
    m3ApiReturnType(int32_t);
    m3ApiGetArg(uint32_t, m); m3ApiGetArg(uint32_t, up); m3ApiGetArg(uint32_t, hp);
    m3ApiGetArg(uint32_t, b); m3ApiGetArg(uint32_t, bl); m3ApiGetArg(uint32_t, c);
    if (N.busy) m3ApiReturn(0x103);
    const char *url = gstr(_mem, up);
    printf("REQ %s\n", url);
    free(N.body);
    memset(&N, 0, sizeof N);
    N.busy = N.live = true;
    N.polls = 2;
    N.f = find_feed(url);
    if (!N.f) { N.status = 404; m3ApiReturn(0); }
    N.status = N.f->status;
    N.err = N.f->err;
    if (N.f->path[0] && N.f->path[0] != '-') {
        FILE *fp = fopen(N.f->path, "rb");
        if (fp) {
            fseek(fp, 0, SEEK_END);
            N.len = (uint32_t)ftell(fp);
            fseek(fp, 0, SEEK_SET);
            N.body = malloc(N.len + 1);
            if (fread(N.body, 1, N.len, fp) != N.len) N.len = 0;
            fclose(fp);
        }
    }
    if (N.len > 256u * 1024u) { N.err = 0x104; free(N.body); N.body = NULL; N.len = 0; }   /* the OS refuses past 256 KB */
    m3ApiReturn(0);
}
m3ApiRawFunction(f_net_info)
{
    m3ApiReturnType(int32_t);
    m3ApiGetArgMem(int32_t *, o);
    memset(o, 0, 24);
    if (!N.live) m3ApiReturn(0);
    if (N.polls-- > 0) { o[0] = 1; m3ApiReturn(0); }
    o[0] = N.err ? 3 : 2;
    o[1] = N.status;
    o[2] = (int32_t)N.len;
    o[5] = N.err;
    m3ApiReturn(0);
}
m3ApiRawFunction(f_net_read)
{
    m3ApiReturnType(int32_t);
    m3ApiGetArg(uint32_t, off);
    m3ApiGetArgMem(uint8_t *, buf);
    m3ApiGetArg(uint32_t, cap);
    CHARGE(COST_IMPORT);
    if (!N.body || off >= N.len) m3ApiReturn(0);
    const uint32_t n = N.len - off < cap ? N.len - off : cap;
    memcpy(buf, N.body + off, n);
    m3ApiReturn((int32_t)n);
}
m3ApiRawFunction(f_net_header)
{
    m3ApiReturnType(int32_t);
    m3ApiGetArg(uint32_t, np);
    m3ApiGetArgMem(char *, buf);
    m3ApiGetArg(uint32_t, cap);
    const char *name = gstr(_mem, np);
    if (!N.f || strcmp(name, "ETag") || !N.f->etag[0] || N.f->etag[0] == '-') m3ApiReturn(-1);
    snprintf(buf, cap, "%s", N.f->etag);
    m3ApiReturn((int32_t)strlen(N.f->etag));
}
m3ApiRawFunction(f_net_free) { free(N.body); memset(&N, 0, sizeof N); m3ApiSuccess(); }

static const struct { const char *name, *sig; M3RawCall fn; } LINKS[] = {
    {"now", "i(ii)", f_now}, {"uptime_us", "I()", f_uptime_us}, {"localtime", "i(Ii)", f_localtime},
    {"log", "v(i)", f_log}, {"icon", "i(iii)", f_icon}, {"knob_dial", "v()", f_void},
    {"set_beat", "i(i)", f_set_beat}, {"units", "i(i)", f_units}, {"units_gen", "i()", f_zero},
    {"cfg_gen", "i()", f_cfg_gen}, {"cfg_get", "i(ii)", f_cfg_get},
    {"cv_create", "i(iii)", f_cv_create}, {"cv_fill", "v(ii)", f_cv_fill}, {"cv_text", "v(iiiiiii)", f_cv_text},
    {"cv_line", "v(iiiiii)", f_cv_line}, {"cv_disc", "v(iiiii)", f_cv_disc}, {"cv_flush", "v(i)", f_cv_flush},
    {"stage_open", "i(i)", f_stage_open}, {"stage_row", "i(ii)", f_stage_row},
    {"stage_values", "i(iii)", f_stage_values}, {"stage_text", "i(iii)", f_stage_text},
    {"stage_pose", "v(iiii)", f_stage_pose},
    {"net_request", "i(iiiiii)", f_net_request}, {"net_info", "i(i)", f_net_info},
    {"net_read", "i(iii)", f_net_read}, {"net_header", "i(iii)", f_net_header}, {"net_free", "v()", f_net_free},
};

/* ---- entry calls, each under the budget ---------------------------------------------- */

static IM3Runtime RT;
enum { E_INIT, E_ACTIVATE, E_SERVICE, E_TICK, E_INPUT, E_SUSPEND, E_RESUME, E_ARMED, E_N };
static const char *const ENAME[E_N] = { "orb_init", "orb_activate", "orb_service", "orb_tick", "orb_input",
                                        "orb_suspend", "orb_resume", "orb_set_armed" };
static IM3Function FN[E_N];
static uint64_t worst[E_N], calls[E_N], worst_ops[E_N];

static void call(int e, int argc, const char *a0, const char *a1)
{
    if (!FN[e]) return;
    g_call_start = now_us();
    const uint64_t ops0 = g_ops;
    g_budget = e == E_INIT ? INIT_BUDGET_US : CALL_BUDGET_US;
    g_over = false;
    const char *argv[2] = { a0, a1 };
    M3Result r = m3_CallArgv(FN[e], (uint32_t)argc, argv);
    const uint64_t took = now_us() - g_call_start;
    calls[e]++;
    if (took > worst[e]) { worst[e] = took; worst_ops[e] = g_ops - ops0; }
    if (took > CALL_BUDGET_US / 4 && e != E_INIT)        /* a slow call, and where it fell */
        printf("SLOW %s %" PRIu64 " us %" PRIu64 " ops at %.1f s\n", ENAME[e], took, g_ops - ops0, g_wall_us / 1e6);
    if (r || g_over) { printf("TRAP %s %" PRIu64 " %s\n", ENAME[e], took, r ? r : ""); traps++; }
}

static void run_for(uint64_t us)
{
    const uint64_t end = now_us() + us;
    int k = 0;
    while (now_us() < end) {
        g_wall_us += 100000;                      /* the OS's service pass, every 100 ms */
        call(E_SERVICE, 0, NULL, NULL);
        if (++k % 2 == 0) call(E_TICK, 1, "0", NULL);
        if (traps > 4) return;
    }
}

int main(int argc, char **argv)
{
    if (argc < 3) return 2;
    FILE *fp = fopen(argv[2], "r");
    char line[1200];
    while (fp && fgets(line, sizeof line, fp) && nF < 64) {
        feed_t *f = &F[nF];
        if (sscanf(line, "%255[^\t]\t%d\t%d\t%511[^\t]\t%63[^\t\n]", f->url, &f->status, &f->err, f->path, f->etag) == 5) nF++;
    }
    if (fp) fclose(fp);
    if (argc >= 5) {
        g_themed = true;
        fp = fopen(argv[3], "r");
        while (fp && fgets(line, sizeof line, fp) && nR < 64) {
            row_t *r = &R[nR];
            if (sscanf(line, "%d %d %d %d %d %d %d %d", &r->tag, &r->shape, &r->x, &r->y, &r->w, &r->h, &r->px, &r->py) == 8) nR++;
        }
        if (fp) fclose(fp);
        fp = fopen(argv[4], "rb");
        if (fp) { nV = (uint32_t)fread(V, 1, sizeof V, fp); fclose(fp); }
        if (argc >= 6) vVer = (uint32_t)atoi(argv[5]);
    }
    fp = fopen(argv[1], "rb");
    if (!fp) return 2;
    static uint8_t wasm[256 * 1024];
    const size_t wn = fread(wasm, 1, sizeof wasm, fp);
    fclose(fp);

    IM3Environment env = m3_NewEnvironment();
    RT = m3_NewRuntime(env, 64 * 1024, NULL);
    IM3Module mod;
    M3Result r = m3_ParseModule(env, &mod, wasm, (uint32_t)wn);
    if (!r) r = m3_LoadModule(RT, mod);
    if (r) { printf("FAIL load %s\n", r); return 1; }
    for (size_t i = 0; i < sizeof LINKS / sizeof LINKS[0]; i++) {
        r = m3_LinkRawFunction(mod, "orb", LINKS[i].name, LINKS[i].sig, LINKS[i].fn);
        if (r && r != m3Err_functionLookupFailed) { printf("FAIL link %s: %s\n", LINKS[i].name, r); return 1; }
    }
    for (int e = 0; e < E_N; e++) if (m3_FindFunction(&FN[e], RT, ENAME[e])) FN[e] = NULL;

    call(E_INIT, 0, NULL, NULL);
    call(E_ACTIVATE, 0, NULL, NULL);
    run_for(300ull * 1000000);                    /* five minutes: every feed read once */
    for (int i = 0; i < 70; i++) call(E_INPUT, 2, "1", "0");          /* down the whole list */
    call(E_INPUT, 2, "0", "1");                                         /* a summary */
    call(E_INPUT, 2, "4", "0");                                         /* a fast turn closes it */
    call(E_INPUT, 2, "-100", "0");                                      /* home */
    run_for(2000000);
    cfg_lines = 1; cfg_gen++; run_for(1000000);
    cfg_lines = 2; cfg_gen++; run_for(1000000);
    for (int i = 0; i < 12; i++) call(E_INPUT, 2, "1", "0");
    call(E_INPUT, 2, "0", "1");
    call(E_SUSPEND, 0, NULL, NULL);
    run_for(16ull * 60 * 1000000);                /* off the glass: every feed read again */
    call(E_RESUME, 0, NULL, NULL);
    run_for(2000000);
    cfg_pubs = 0x01; cfg_gen++; run_for(5000000);  /* most feeds dropped at once */
    cfg_pubs = 0x3F; cfg_gen++; run_for(120ull * 1000000);
    call(E_ARMED, 1, "0", NULL);
    for (int e = 0; e < E_N; e++) if (FN[e]) printf("CALL %s %" PRIu64 " %" PRIu64 " %" PRIu64 "\n", ENAME[e], calls[e], worst[e], worst_ops[e]);
    printf("OPS %" PRIu64 "\n", g_ops);
    return traps ? 1 : 0;
}
