/**
 * orb.h — the whole surface a gorb-os app may call (docs/app-platform-plan.md D15,
 * D20; the ABI is §43 of that file).
 *
 * An app is one wasm32 module carried in its .orbapp's code region. It links against
 * NOTHING but this header and apps/sdk/orb_rt.c: every OS service arrives as an import
 * from module "orb", bound by main/app/orb_app_wasm.c to the broker table, and every
 * import is gated by the caps the manifest declared — a call the owner did not grant
 * answers a refusal, exactly as it would for any other app. There is no libc, no LVGL,
 * no pointer into the OS: strings cross as NUL-terminated pointers into the app's own
 * linear memory, and the OS copies them.
 *
 * The OS calls the app back through the exports named under "Entry points" below.
 * Every one is optional except orb_init. They all run on the dial's one UI task, so an
 * entry point that loops is a frozen dial: do bounded work and return.
 */
#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include <math.h>        /* apps/sdk/libc: the C an app may use */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define ORB_IMPORT(name) __attribute__((import_module("orb"), import_name(name)))
#define ORB_EXPORT(name) __attribute__((export_name(name)))

/* esp_err_t values the imports answer with (the OS's own numbers). */
#define ORB_OK              0
#define ORB_FAIL           -1
#define ORB_ERR_NO_MEM      0x101
#define ORB_ERR_INVALID_ARG 0x102
#define ORB_ERR_INVALID_STATE 0x103
#define ORB_ERR_INVALID_SIZE 0x104
#define ORB_ERR_NOT_FOUND   0x105
#define ORB_ERR_NOT_SUPPORTED 0x106
#define ORB_ERR_NOT_ALLOWED 0x10A

#define ORB_SCREEN_W 466
#define ORB_SCREEN_H 466

/* ---- time (free) -------------------------------------------------------------- */

/** Wall time: whole seconds into *sec, the fraction in nanoseconds into *frac_ns.
 *  Answers 1 when the clock has synced at least once, 0 while it is still a guess. */
ORB_IMPORT("now")        int32_t orb_now(int64_t *sec, int32_t *frac_ns);
/** Monotonic time since boot. */
ORB_IMPORT("uptime_ms")  uint32_t orb_uptime_ms(void);
ORB_IMPORT("uptime_us")  int64_t  orb_uptime_us(void);

/** Local broken-down time for `t` in the owner's zone. */
typedef struct {
    int32_t sec, min, hour, mday, mon, year, wday, yday, isdst;
} orb_tm_t;
ORB_IMPORT("localtime")  int32_t orb_localtime(int64_t t, orb_tm_t *out);
/** The zone's UTC offset at `t`, in minutes. */
ORB_IMPORT("tz_offset")  int32_t orb_tz_offset(int64_t t);

/* ---- the app's icon (free, §61) ------------------------------------------------- *
 * The picture the app carousel shows for an app with no theme: app.json's "icon" names a
 * square PNG in the app's directory, and orbsdk compiles it in as a deflated disc (232 px).
 * Hand it over from orb_init with ORB_ICON(); the OS keeps a copy. -1 means the OS would
 * not take the bytes. An app that names no icon must not use ORB_ICON (it will not link). */
ORB_IMPORT("icon")       int32_t orb_icon(const void *z, uint32_t n, uint32_t side);
extern const unsigned char orb_app_icon[];
extern const unsigned int  orb_app_icon_n, orb_app_icon_side;
#define ORB_ICON() orb_icon(orb_app_icon, orb_app_icon_n, orb_app_icon_side)

/* ---- logging (free) ----------------------------------------------------------- */

/** One line on the console, prefixed with the app's slug. */
ORB_IMPORT("log")        void orb_log(const char *line);

/* ---- settings (free: only the settings the manifest declared) ----------------- *
 * app.json's "settings" declares each one's type, label, range and choices; the OS
 * draws the dial's page and Orb Manager's from that and stores the values. An int,
 * number (scaled by 10^decimals), enum (the choice's index), multi (a bitmask) or
 * toggle reads with orb_cfg_get; a text or place with orb_cfg_get_str. A secret is
 * never readable: name it as orb_net_request's `cred` and the OS attaches it. */

ORB_IMPORT("cfg_get")     int32_t orb_cfg_get(const char *id, int32_t *out);
ORB_IMPORT("cfg_set")     int32_t orb_cfg_set(const char *id, int32_t v);
ORB_IMPORT("cfg_get_str") int32_t orb_cfg_get_str(const char *id, char *buf, uint32_t cap);
ORB_IMPORT("cfg_set_str") int32_t orb_cfg_set_str(const char *id, const char *v);
/** Moves every time any of this app's settings change, from the dial or the LAN. */
ORB_IMPORT("cfg_gen")     uint32_t orb_cfg_gen(void);

/* ---- the beat (free; the manifest's period_ms is the floor) ------------------- */

/** Ask for orb_tick every `period_ms` while the app is on the glass; 0 stops it. */
ORB_IMPORT("set_beat")   int32_t orb_set_beat(uint32_t period_ms);
/** Ask the OS to keep the dial's frame rate up for `ms` (an animation in flight). */
ORB_IMPORT("burst")      void orb_burst(uint32_t ms);

/* ---- widgets (free) ----------------------------------------------------------- *
 * Each app owns one full-screen page. Objects are handles > 0; parent 0 is the page.
 * A refused call answers 0 (create) or does nothing (set). */

enum { ORB_UI_BOX = 0, ORB_UI_LABEL = 1 };

/* Alignment, numbered as the OS's widget library numbers them. */
enum {
    ORB_AL_TOP_LEFT = 1, ORB_AL_TOP_MID, ORB_AL_TOP_RIGHT,
    ORB_AL_BOTTOM_LEFT, ORB_AL_BOTTOM_MID, ORB_AL_BOTTOM_RIGHT,
    ORB_AL_LEFT_MID, ORB_AL_RIGHT_MID, ORB_AL_CENTER
};

/* Properties for orb_ui_set. Colours are 0xRRGGBB. */
enum {
    ORB_P_X = 0, ORB_P_Y, ORB_P_W, ORB_P_H,
    ORB_P_BG,             /* background colour (also makes the background opaque) */
    ORB_P_BG_OPA,         /* 0..255 */
    ORB_P_RADIUS,         /* px; ORB_RADIUS_CIRCLE for a disc */
    ORB_P_BORDER_W, ORB_P_BORDER_COLOR,
    ORB_P_PAD,
    ORB_P_TEXT_COLOR,
    ORB_P_FONT,           /* ORB_FONT_* */
    ORB_P_TEXT_ALIGN,     /* 0 left, 1 centre, 2 right */
    ORB_P_HIDDEN,         /* 0/1 */
};
#define ORB_RADIUS_CIRCLE 0x7FFF

/* The system fonts (Montserrat, ASCII and LVGL's symbols): an app's text is 18 px, 14 the
 * small print, 28 a headline (OS v1.9.0), 48 the one big figure. OS v1.2.38: the 16 px font
 * became 18 in its slot, so an app built for 16 draws at 18 — and an app built for 28 that runs
 * on an OS without that rung draws at 14, which is why the gallery's os_min is v1.9.0. */
enum { ORB_FONT_14 = 0, ORB_FONT_18 = 1, ORB_FONT_48 = 2, ORB_FONT_28 = 3 };

ORB_IMPORT("ui_create")  int32_t orb_ui_create(int32_t kind, int32_t parent);
ORB_IMPORT("ui_set")     void    orb_ui_set(int32_t h, int32_t prop, int32_t v);
ORB_IMPORT("ui_text")    void    orb_ui_text(int32_t h, const char *s);
ORB_IMPORT("ui_align")   void    orb_ui_align(int32_t h, int32_t align, int32_t x, int32_t y);
/** Repaint the whole page on the next frame. */
ORB_IMPORT("ui_refresh") void    orb_ui_refresh(void);

/* ---- canvas (free): an OS-owned RGB565 surface with OS-drawn primitives -------- *
 * The pixel loops are the OS's (an interpreted pixel is a slow pixel); the app says
 * what to draw. Coordinates are canvas-local. */

ORB_IMPORT("cv_create")  int32_t orb_cv_create(int32_t parent, int32_t w, int32_t h);
ORB_IMPORT("cv_fill")    void orb_cv_fill(int32_t h, uint32_t rgb);
ORB_IMPORT("cv_pixel")   void orb_cv_pixel(int32_t h, int32_t x, int32_t y, uint32_t rgb);
/* h may be ORB_CV_LIVE0/1 for a ring (OS v1.2.33) as for a line (v1.2.32): opaque, onto the layer. */
ORB_IMPORT("cv_ring")    void orb_cv_ring(int32_t h, int32_t cx, int32_t cy, int32_t r, uint32_t rgb);
ORB_IMPORT("cv_disc")    void orb_cv_disc(int32_t h, int32_t cx, int32_t cy, int32_t r, uint32_t rgb);
/* h may be ORB_CV_LIVE0/1 (OS v1.2.32): a 2 px opaque line onto the live layer. */
ORB_IMPORT("cv_line")    void orb_cv_line(int32_t h, int32_t x0, int32_t y0, int32_t x1, int32_t y1,
                                          uint32_t rgb);
/* The words in the box x .. x + w - 1 from y down, left-aligned; font | ORB_CV_CENTER or
 * | ORB_CV_RIGHT (OS v1.2.38) places them centred or flush right in it. The system fonts
 * carry ASCII alone. */
#define ORB_CV_CENTER 0x100
#define ORB_CV_RIGHT  0x200
ORB_IMPORT("cv_text")    void orb_cv_text(int32_t h, int32_t x, int32_t y, int32_t w, int32_t font,
                                          uint32_t rgb, const char *s);
/** Show what was drawn since the last flush. */
ORB_IMPORT("cv_flush")   void orb_cv_flush(int32_t h);

/** Tell the OS the app left (or entered) its armed state on its own — a third push
 *  that hands the knob back, say. The router reads it on its next poll. */
ORB_IMPORT("armed")      void orb_armed(int32_t armed);

/** Take every turn and press while on the glass, from the first click: no arming, and
 *  a hold still leaves the app (plan §51). Turns arrive accelerated, so |delta| > 1
 *  means a fast spin. Call once from orb_init. apps/sdk/orb_dial.h keeps the dial. */
ORB_IMPORT("knob_dial")  void orb_knob_dial(void);

/* ---- sound (cap "sound") ------------------------------------------------------- */

#define ORB_SOUND_LOOP   0x01u
#define ORB_SOUND_SECOND 0x02u
/** A level for one play, 0..100 relative to the orb's own volume, OR'd into flags:
 *  orb_sound_play(slot, ORB_SOUND_VOL(70), 0). 100 is the master volume and lower is quieter,
 *  never louder, on the same law as the Sound page and the clock's levels (half a dB a step).
 *  Without it a sound plays at the master volume (§64.6). */
#define ORB_SOUND_VOL(pct) ((((uint32_t)((pct) > 100 ? 100 : ((pct) < 0 ? 0 : (pct)))) + 1u) << 8)
/** Play one of this app's own theme sounds by slot. Answers a handle > 0, or a
 *  negative error (not granted, slot empty, quiet hours). */
ORB_IMPORT("sound_play")   int32_t orb_sound_play(uint32_t slot, uint32_t flags, uint32_t delay_ms);
ORB_IMPORT("sound_stop")   void    orb_sound_stop(int32_t handle);
ORB_IMPORT("sound_active") int32_t orb_sound_active(int32_t handle);

/* ---- location (cap "location") ------------------------------------------------- */

typedef struct {
    int32_t  lat_e6, lon_e6;
    uint32_t gen;            /* moves on every change: re-read when it does */
    char     place[40];
} orb_home_t;
ORB_IMPORT("home")       int32_t orb_home(orb_home_t *out);
ORB_IMPORT("home_gen")   uint32_t orb_home_gen(void);

/* The owner's three places beside home (radar-plan §2.1), set on the hub's Orb tab: one
 * OS setting, so every app shows the same places. i is 0..2 and a slot keeps its number
 * when another is cleared. Answers ORB_OK, or an error for an empty slot or an i past 2.
 * The record is home's shape; `gen` is orb_places_gen(). Available from OS v1.2.19. */
typedef orb_home_t orb_place_t;
ORB_IMPORT("place")      int32_t orb_place(uint32_t i, orb_place_t *out);
ORB_IMPORT("places_gen") uint32_t orb_places_gen(void);
/* A place's zone at `t` (owner, 2026-11-08): the zone its writer named on the hub, else its
 * nearest city's, and its offset from the zone's own rule, never the orb's zone. The
 * place's local time is t + offset_min * 60. Answers ORB_OK, or an error for an empty
 * slot, one with no zone, or an i past 2. Available from OS v1.2.38. */
typedef struct {
    int32_t offset_min;      /* east of UTC at t */
    int32_t dst;             /* 1 while daylight time is in force */
    char    zone[40];        /* IANA, "Europe/Lisbon" */
} orb_place_zone_t;
ORB_IMPORT("place_zone") int32_t orb_place_zone(uint32_t i, int64_t t, orb_place_zone_t *out);

/* ---- units (free) -------------------------------------------------------------- *
 * The orb's units, one OS setting for every app (weather-plan §2.1): the owner sets
 * them on the dial's UNITS page or from the hub. Work in metric and convert when you
 * draw; re-read when orb_units_gen moves. Available from OS v1.2.10. */

enum { ORB_UNIT_C = 0, ORB_UNIT_F = 1 };                        /* temp  */
enum { ORB_UNIT_KMH = 0, ORB_UNIT_MPH = 1, ORB_UNIT_KN = 2 };   /* speed */
enum { ORB_UNIT_KM = 0, ORB_UNIT_MI = 1, ORB_UNIT_NM = 2 };     /* dist  */
enum { ORB_UNIT_24H = 0, ORB_UNIT_12H = 1 };                    /* time: OS v1.2.16 (0 before) */
typedef struct {
    uint8_t  temp, speed, dist, time;
    uint32_t gen;            /* moves on every change: re-read when it does */
} orb_units_t;
_Static_assert(sizeof(orb_units_t) == 8, "the OS writes this record verbatim");
ORB_IMPORT("units")      int32_t orb_units(orb_units_t *out);
ORB_IMPORT("units_gen")  uint32_t orb_units_gen(void);
/* Pressure's unit (OS v1.2.17): its own import, the record above having no byte to spare.
 * It moves orb_units_gen like the others. */
enum { ORB_UNIT_HPA = 0, ORB_UNIT_INHG = 1, ORB_UNIT_MMHG = 2 };   /* pressure */
ORB_IMPORT("units_pressure") int32_t orb_units_pressure(void);

static inline double orb_temp_from_c(double c, const orb_units_t *u)
{
    return u->temp == ORB_UNIT_F ? c * 9.0 / 5.0 + 32.0 : c;
}
static inline double orb_speed_from_kmh(double kmh, const orb_units_t *u)
{
    return u->speed == ORB_UNIT_MPH ? kmh / 1.609344 : u->speed == ORB_UNIT_KN ? kmh / 1.852 : kmh;
}
static inline double orb_dist_from_km(double km, const orb_units_t *u)
{
    return u->dist == ORB_UNIT_MI ? km / 1.609344 : u->dist == ORB_UNIT_NM ? km / 1.852 : km;
}
static inline const char *orb_speed_label(const orb_units_t *u)
{
    return u->speed == ORB_UNIT_MPH ? "mph" : u->speed == ORB_UNIT_KN ? "kn" : "km/h";
}
/* A pressure in hPa as the owner reads it, into `out` (at least 12 bytes): "1016 hPa",
 * "30.01 inHg" or "762 mmHg". Whole numbers only (no float formatting in a guest). */
static inline void orb_pressure_text(char *out, double hpa, int unit)
{
    char d[12];
    int i = 0, n = 0;
    long v = unit == ORB_UNIT_INHG ? (long)(hpa * 2.9529983 + 0.5)          /* hundredths */
           : unit == ORB_UNIT_MMHG ? (long)(hpa * 0.75006158 + 0.5) : (long)(hpa + 0.5);
    if (v < 0) v = 0;
    do { d[n++] = (char)('0' + v % 10); v /= 10; } while (v && n < 10);
    if (unit == ORB_UNIT_INHG) while (n < 3) d[n++] = '0';
    while (n) { out[i++] = d[--n]; if (unit == ORB_UNIT_INHG && n == 2) out[i++] = '.'; }
    const char *l = unit == ORB_UNIT_INHG ? " inHg" : unit == ORB_UNIT_MMHG ? " mmHg" : " hPa";
    while (*l) out[i++] = *l++;
    out[i] = 0;
}
static inline const char *orb_dist_label(const orb_units_t *u)
{
    return u->dist == ORB_UNIT_MI ? "mi" : u->dist == ORB_UNIT_NM ? "nm" : "km";
}
/* A time of day in the orb's format: "14:05" (24-hour) or "2:05 PM" (12-hour). `out` holds
 * at least 9 bytes. The format is the owner's, set once for the orb (OS v1.2.16). */
static inline void orb_time_text(char *out, int hour, int min, const orb_units_t *u)
{
    int i = 0, h = hour;
    const int twelve = u->time == ORB_UNIT_12H;
    if (twelve) h = hour % 12 ? hour % 12 : 12;
    if (h >= 10 || !twelve) out[i++] = (char)('0' + h / 10);
    out[i++] = (char)('0' + h % 10);
    out[i++] = ':';
    out[i++] = (char)('0' + min / 10);
    out[i++] = (char)('0' + min % 10);
    if (twelve) { out[i++] = ' '; out[i++] = hour < 12 ? 'A' : 'P'; out[i++] = 'M'; }
    out[i] = 0;
}

/* ---- power (cap "power") ------------------------------------------------------- */

ORB_IMPORT("power_request") int32_t orb_power_request(uint32_t timeout_s, int32_t hold);

/** A one-shot wake: light a dimmed glass for a few seconds, from anywhere, without
 *  taking the glass. The pomodoro's "wake the screen" at a phase end — an app whose
 *  timer fires while another app shows can still light the dial for a glance, then
 *  leave it back to whatever was there. Unlike orb_power_request (which only holds
 *  the glass while the app is ON it, revoked the moment it leaves), this is a nudge:
 *  it goes through the idle-dim module's own request path, so idle-dim stays the
 *  policy owner, and it never switches apps, never takes the glass, and never changes
 *  what is drawn on it. Callable from orb_service on or off the glass, under cap
 *  `power`. `seconds` is clamped to 3..15 whatever you ask (a floor a glance needs, a
 *  ceiling on holding a glass you do not own).
 *
 *  Answers ESP_OK when the glass is lit or was already lit; ESP_ERR_NOT_ALLOWED
 *  without the cap, during the OS's quiet hours, or with the display switched off by
 *  its owner; and ESP_ERR_INVALID_STATE when THIS app woke the glass less than 60 s
 *  ago — at most one wake a minute per app, so a chatty timer cannot keep the dial up.
 *  The rate limit is per app and resets when the app leaves the glass. */
ORB_IMPORT("wake") int32_t orb_wake(uint32_t seconds);

/* ---- network (cap "net") ------------------------------------------------------- *
 * The OS's HTTP and HTTPS client (D51): one request at a time per app, run off the UI
 * task behind the network gate. The body (any status's) lands in an OS buffer the app
 * reads in pieces — or tokenizes in place with orb_json_begin(NULL, 0). */

enum { ORB_GET = 0, ORB_POST, ORB_PUT, ORB_DELETE, ORB_HEAD };
enum { ORB_NET_IDLE = 0, ORB_NET_BUSY = 1, ORB_NET_DONE = 2, ORB_NET_FAILED = 3 };
typedef struct {
    int32_t  state;          /* ORB_NET_* */
    int32_t  status;         /* HTTP status, 0 on transport failure */
    uint32_t len;            /* body bytes held */
    uint32_t retry_after_s;  /* the response's Retry-After, 0 = none */
    uint32_t total_ms;
    int32_t  err;            /* the transport's error, ORB_OK when a status arrived */
} orb_net_info_t;

/** Start a request to a full http:// or https:// URL. `headers` is "Name: value" lines
 *  separated by \n (NULL for none; up to 255 B); `body` up to 16 KB (NULL for none).
 *  `cred` names one of the app's declared secret settings for the OS to attach (NULL
 *  for none): the app never sees its value, and the OS refuses the request unless the
 *  URL is https to the one host the manifest declared for it. Refused while a request
 *  is in flight. */
ORB_IMPORT("net_request") int32_t orb_net_request(uint32_t method, const char *url,
                                                  const char *headers, const void *body,
                                                  uint32_t body_len, const char *cred);
ORB_IMPORT("net_info")    int32_t orb_net_info(orb_net_info_t *out);
ORB_IMPORT("net_read")    int32_t orb_net_read(uint32_t off, void *buf, uint32_t cap);
/** One response header's value; answers its full length, or -1 when absent. */
ORB_IMPORT("net_header")  int32_t orb_net_header(const char *name, char *buf, uint32_t cap);
ORB_IMPORT("net_free")    void    orb_net_free(void);
/** 1 when the owner has set the app's secret setting `id`. */
ORB_IMPORT("net_cred")    int32_t orb_net_cred(const char *id);

static inline int32_t orb_net_get(const char *url, const char *cred)
{
    return orb_net_request(ORB_GET, url, NULL, NULL, 0, cred);
}

/* ---- kept bodies (cap "net"; radar-plan §2.3, OS v1.2.20) ------------------------- *
 * A landed response kept as an OS buffer in PSRAM, named by a slot 0-23: an app's own
 * memory cannot hold a radar's frames. 768 KB an app. OS v1.9 (§70): when the app is left (not
 * under the app carousel) the OS parks them all on the card and they wait there, so on its return
 * orb_blob_state answers ORB_BLOB_CARD: load them back (no fetch). With no card they stay in
 * PSRAM and are freed 15 min after it left. */
ORB_IMPORT("net_keep")  int32_t  orb_net_keep(uint32_t slot);   /* the landed body -> slot; ORB_OK */
ORB_IMPORT("blob_len")  uint32_t orb_blob_len(uint32_t slot);   /* 0 = empty or reclaimed; any tier */
ORB_IMPORT("blob_free") void     orb_blob_free(uint32_t slot);
/* OS v1.6.1: a kept body can wait on the card (README "Kept bodies on the card"). Park one
 * the app will not draw soon: its PSRAM goes once the card has it (ORB_ERR_NOT_SUPPORTED with
 * no card: it stays in PSRAM). Load it back before drawing it (ORB_ERR_NO_MEM past the 768 KB:
 * park another first). Both are asynchronous: orb_blob_state says where it is, and
 * orb_cv_png8 answers ORB_ERR_NOT_FOUND for a body not in PSRAM. A park is the card's last
 * priority, so expect it to take seconds when the orb is busy. */
#define ORB_BLOB_EMPTY  0
#define ORB_BLOB_RAM    1               /* in PSRAM: drawable */
#define ORB_BLOB_CARD   2               /* on the card only: load it first */
#define ORB_BLOB_MOVING 3               /* being parked or loaded */
/* OS v1.6.1: the frame period, ms, the app's sweep is paced to now (which 0) and its theme's own
 * (1). The OS slows a sweep's frames while its live layer's steps are costly (a storm's rain);
 * turn the arm in proportion (own / now), and it moves as far a frame as at the theme's pace:
 * smoother, and less to draw (README "Off the glass" neighbours "Pacing"). */
ORB_IMPORT("frame_ms")   uint32_t orb_frame_ms(int32_t which);
ORB_IMPORT("blob_park")  int32_t orb_blob_park(uint32_t slot);
ORB_IMPORT("blob_load")  int32_t orb_blob_load(uint32_t slot);
ORB_IMPORT("blob_state") int32_t orb_blob_state(uint32_t slot);

/* An indexed PNG (colour type 3, 1-8 bits, not interlaced) from a kept body, drawn onto a
 * canvas (or ORB_CV_LIVE0/1) through the app's 256 ARGB words: alpha blends, 0 leaves the
 * canvas. The words are indexed by each pixel's VALUE, the grey its index names in the
 * file's palette, never by the index, which is the encoder's (LibreWXR's raw frames number
 * their greys afresh every frame; pal[v] colours dBZ v/2 - 32). The source window [sx, sy]
 * goes to (dx, dy), w x h glass pixels, each source pixel scale x scale. */
typedef struct {
    uint32_t slot;
    int32_t  sx, sy, dx, dy, w, h, scale;
    const uint32_t *pal;           /* 256 entries, 0xAARRGGBB */
} orb_png_draw_t;
/* scale | ORB_PNG_SMOOTH (OS v1.2.26): magnify by scale (up to 16), each glass pixel
 * sampled at its centre, sx + (x - dx + 0.5) / scale source pixels, from the four around
 * it, their values blended bilinearly before the palette colours them. dx may be negative
 * (the window's first source pixel can start left of the glass) for exact alignment. */
#define ORB_PNG_SMOOTH 0x100
/* scale | ORB_PNG_HATCH (OS v1.2.38): drawn in 45-degree stripes, 5 px on and 3 off, what was
 * under them left as it was (a forecast that never looks observed). */
#define ORB_PNG_HATCH  0x200
ORB_IMPORT("cv_png8") int32_t orb_cv_png8(int32_t cv, const orb_png_draw_t *d);

/* ---- maps (cap "location"; radar-plan §2.4, OS v1.2.20) ---------------------------- *
 * The map of home (place 0) or a place (1-3), made by Orb Manager and drawn on the orb.
 * A view renders once in the background (orb_map_ready says when) into what each pixel
 * IS; orb_map_draw then colours it through the theme's 16 ARGB words every frame, which
 * costs no render. Two views an app: open the next, draw the old one until it is ready,
 * then close the old. Re-open when orb_maps_gen moves. */
enum {
    ORB_MAP_WATER, ORB_MAP_LAND, ORB_MAP_URBAN, ORB_MAP_LAKE, ORB_MAP_RIVER, ORB_MAP_ROAD2,
    ORB_MAP_ROAD1, ORB_MAP_STATE, ORB_MAP_BORDER, ORB_MAP_COAST, ORB_MAP_CITY, ORB_MAP_AIRPORT,
    ORB_MAP_RUNWAY,
    ORB_MAP_ROAD3, ORB_MAP_ROAD4,          /* the roles, 0-14. OS v1.2.26's maps (FORMAT 2): ROAD1
                                            * is motorway and trunk, ROAD2 primary, ROAD3
                                            * secondary, ROAD4 tertiary */
};
enum { ORB_MAP_DASH_SOLID, ORB_MAP_DASH_SHORT, ORB_MAP_DASH_LONG, ORB_MAP_DASH_DOT, ORB_MAP_DASH_DASHDOT };
enum { ORB_MARK_CITY, ORB_MARK_TOWN, ORB_MARK_VILLAGE, ORB_MARK_AIRPORT };
/* OS v1.6.9 (flights-map-plan §0 ruling 5): a bit of mark_on, set with ORB_MARK_AIRPORT's kind bit.
 * An airport mark is drawn even with the AIRPORT role off, provided the RUNWAY role is on and no
 * RUNWAY pixel lies within ORB_MAP_BARE_R (24) glass px of it, so an airport whose runways the map
 * data does not carry keeps its symbol wherever a theme draws runways. An older OS ignores the bit:
 * bit 7 of mark_on is no mark kind (kinds run 0-3), so it draws nothing extra. */
#define ORB_MARK_BARE 0x80
enum { ORB_MAP_ABSENT = -1, ORB_MAP_NOCARD = -2, ORB_MAP_BAD = -3, ORB_MAP_NOMEM = -4,
       ORB_MAP_OFF_GLASS = -5 };   /* OS v1.6.1: map_open from an app off the glass; open it in orb_resume */

typedef struct {
    int32_t  radius_m;             /* centre to the glass's edge */
    int32_t  rot_cdeg;             /* clockwise, hundredths of a degree */
    uint16_t role_on;              /* bit per role */
    uint8_t  mark_on;              /* bit per ORB_MARK_* drawn as a dot or a square */
    uint8_t  clip;                 /* OS v1.2.38: half the radius, px, past which nothing is drawn; 0 none */
    uint8_t  width[16];            /* per line role, 1-4 px; 0 = not drawn */
    uint8_t  dash[16];             /* per line role, ORB_MAP_DASH_* */
} orb_map_view_t;
/* OS v1.2.38 (flights-map-plan §2.1), each 0 for the old draw (older OSes ignore them):
 *  - width[ORB_MAP_CITY], width[ORB_MAP_AIRPORT]: the mark's look, ORB_MAP_LOOK(shape, radius
 *    2-15 px); 0 is the old 5 px dot and square;
 *  - dash[ORB_MAP_CITY], dash[ORB_MAP_AIRPORT]: the rank cap, marks ranked past it not drawn
 *    (an airport with an IATA code ranks 1); 0 draws every rank;
 *  - dash[ORB_MAP_WATER/URBAN/LAKE]: the floor, a piece under 2 x that many px both ways not
 *    drawn (ponds); 0 draws every piece.
 *  - a line role's width, bits 3-7: its floor in 8 px steps, a piece under it both ways not
 *    drawn (the creeks the tiles call rivers); the width itself is bits 0-2. */
enum { ORB_MAP_SHAPE_DOT = 1, ORB_MAP_SHAPE_RING, ORB_MAP_SHAPE_DIAMOND, ORB_MAP_SHAPE_DIAMOND_LINE,
       ORB_MAP_SHAPE_SQUARE, ORB_MAP_SHAPE_SQUARE_LINE, ORB_MAP_SHAPE_TICKED };
#define ORB_MAP_LOOK(shape, r) ((uint8_t)((shape) | (r) << 3))
_Static_assert(sizeof(orb_map_view_t) == 44, "the OS copies this view verbatim");

typedef struct {
    int16_t x, y;                  /* glass pixel; may be off the glass */
    uint8_t kind, rank;            /* ORB_MARK_*; lower rank is more important */
    char    name[24];
} orb_map_mark_t;
_Static_assert(sizeof(orb_map_mark_t) == 30, "the OS writes this mark verbatim");

ORB_IMPORT("map_open")    int32_t  orb_map_open(uint32_t place, const orb_map_view_t *v);  /* a handle, or <0 */
ORB_IMPORT("map_ready")   int32_t  orb_map_ready(int32_t h);      /* 1 ready, 0 rendering, <0 */
ORB_IMPORT("map_draw")    int32_t  orb_map_draw(int32_t cv, int32_t h, const uint32_t pal[16], int32_t dx, int32_t dy);
ORB_IMPORT("map_mark")    int32_t  orb_map_mark(int32_t h, uint32_t i, orb_map_mark_t *out);  /* best rank first */
ORB_IMPORT("map_project") int32_t  orb_map_project(int32_t h, int32_t lat_e6, int32_t lon_e6, int32_t *x, int32_t *y);
ORB_IMPORT("map_close")   void     orb_map_close(int32_t h);
ORB_IMPORT("maps_gen")    uint32_t orb_maps_gen(void);

/* ---- the ring (cap "ring"; ring-design §2, plan §64.1) ------------------------------ *
 * The OS ring, over whatever is on the glass and stamped into the DMA tiles as they
 * leave — never into the mirror, so /fb cannot see it. An app never draws it; it only
 * says what it should be. One ring: the latest caller owns it; a clear or an uninstall
 * surfaces the next most recent. Colours reuse the canvas's 0xAARRGGBB (orb.h's ARGB,
 * the top byte the alpha): alpha 0 draws nothing. The OS clamps the effect and its
 * period (breathe slow only). The layout is the firmware's orb_ring_rec and must not
 * drift; orbsdk refuses a module that imports a size the OS does not copy. */
#define ORB_RING_STEADY   0     /* on while shown; redraws only when the fraction moves */
#define ORB_RING_FLASH    1     /* on/off twice a period: "waiting for you"             */
#define ORB_RING_BREATHE  2     /* slow in/out: "paused"                               */
#define ORB_RING_MATCH    0x01u /* byte-1 ask: arc/track take the live theme's overlay colour (§64.9) */
#define ORB_RING_CCW      0x02u /* byte-1 ask: the arc runs anticlockwise from `start` (rim-design §3) */
#define ORB_RING_BACKED   0x04u /* byte-1 ask: the whole rim band is drawn black with the arc on it at
                                 * full opacity, whatever the alpha byte says (plan §64.12)            */
#define ORB_RING_FLAGS_MASK 0x07u /* the bits the OS knows; ring_clamp drops the rest                    */

typedef struct {
    uint16_t fraction;   /* 0..1000, from twelve in the record's own direction; >1000 clamps to 1000 */
    uint8_t  effect;     /* ORB_RING_STEADY | _FLASH | _BREATHE; other values => STEADY  */
    uint8_t  flags;      /* ORB_RING_MATCH | _CCW | _BACKED; unknown bits are dropped    */
    uint32_t arc;        /* 0xAARRGGBB — arc alpha in bits 31..24 (0 => the arc draws nothing) */
    uint32_t track;      /* 0xAARRGGBB — track alpha in bits 31..24 (0 => a bare arc)   */
    uint16_t period_ms;  /* effect period, clamped by the OS; 0 => the OS default        */
    uint16_t start;      /* degrees clockwise from twelve, 0..359; the OS wraps the rest */
} orb_ring_t;            /* 16 bytes, ILP32 LE — offsets 0, 2, 3, 4, 8, 12, 14 */
_Static_assert(sizeof(orb_ring_t) == 16, "the OS copies this record verbatim");

ORB_IMPORT("ring_set")   int32_t orb_ring_set(const orb_ring_t *r);  /* sig i(i): ESP_OK,
                                                                        ESP_ERR_INVALID_ARG
                                                                        for NULL, or the
                                                                        cap refusal */
ORB_IMPORT("ring_clear") int32_t orb_ring_clear(void);              /* sig i(): the same */

/* ---- the lent press (cap "press"; plan §64.13, docs/specs/alerts-design.md §3) --------- *
 * While a claim stands, a plain press on whatever app is on the glass is queued for the
 * claimant and that app never sees it; the claimant reads the queue from its orb_service(),
 * never woken or raised by the lend (turn and press-and-turn stay with the glass app, and a
 * press that only woke a dimmed face is never lent). Latest caller wins, one claimant at a
 * time; a re-claim by the current owner keeps its unread queue, so a service may re-assert
 * the claim every beat. The queue is bounded at 4 unread presses: a fifth is swallowed,
 * never replayed as a flood when the service wakes. Both answers are 0 for an app that did
 * not declare the cap (the call records the same refusal any gated import does). */
#define ORB_PRESS_MAX_LENT 4   /* unread lent presses an app can hold at once (documented) */

ORB_IMPORT("press_claim") int32_t orb_press_claim(int32_t on);  /* sig i(i): 1 when this app
                                                                  * now holds the claim, 0 when
                                                                  * it does not (or lacks the cap) */
ORB_IMPORT("press_lent")  int32_t orb_press_lent(void);         /* sig i(): how many plain presses
                                                                  * the OS has queued for this app */

/* ---- the gallery's photos (cap "photos"; gal2-design §3, §13) ---------------------- *
 * The card's photos as the OS has them: every READY row of the served index, addressable
 * by number, shown by the OS as a full-screen image on THIS app's page behind its widgets
 * (the pixels are the OS's plane, not the app's canvas: draw words over them, never into
 * them). Nothing here reads the card on the call — count/gen answer from RAM, show queues
 * a read on the card worker and answers at once, ready says what is on the glass. Two
 * planes per app or none (868 KB), so a show can be refused for memory and retried.
 *
 * Who answers each state, and when:
 *   OK       0   show/glance: queued — or already the shown/in-flight index, which answers 0
 *                 and queues nothing (a slideshow re-asking on its beat is not a re-read)
 *   DENIED  -1   every import, cap not declared or revoked on the dial — and the refusal
 *                 takes this app's planes with it, so a revoked gallery leaves nothing up
 *   NOCARD  -2   count always when the card is down, and ready only while the glass has no
 *                 photo: unmounted or the USB window. That is the state behind "the photos
 *                 are on the computer". With a photo on the glass, ready keeps answering its
 *                 index through a card pull (ruling 16) and the card's absence is count's
 *                 to tell; recovery is the app re-showing when count stops answering -2
 *   RANGE   -3   show only: i < 0 or i >= count at the call — count == 0 lands here too;
 *                 nothing changes and nothing queues
 *   NOROOM  -4   show (refused) and ready (standing): the two planes were wanted and PSRAM
 *                 would not give both. A photo waiting behind a conversion is LOADING, not
 *                 this; the next show retries the allocation
 *   NONE    -5   ready only: nothing on the glass and nothing asked — the page's empty state
 *   LOADING -6   ready only: a read is queued or running and the glass is still blank. No
 *                 place to sit: a read is ~0.3 s plus its queue behind at most one
 *                 conversion; a card pulled while loading moves it to NOCARD, a failed
 *                 read to NONE
 *   HIDDEN  -7   show, ready and nudge while this app is off the glass (ruling 17): nothing
 *                 is read, allocated or queued. count and gen still answer off the glass while
 *                 this app's photos are the index. It is also every photo and album call's
 *                 answer (photo_gen answers 0) while the photo index belongs to another photo
 *                 app: this app is off the glass, or for a moment while another photo app's
 *                 page is in use. */
enum { ORB_PHOTOS_OK = 0, ORB_PHOTOS_DENIED = -1, ORB_PHOTOS_NOCARD = -2,
       ORB_PHOTOS_RANGE = -3, ORB_PHOTOS_NOROOM = -4, ORB_PHOTOS_NONE = -5,
       ORB_PHOTOS_LOADING = -6, ORB_PHOTOS_HIDDEN = -7 };

/* show() numbers READY photos in the order count() speaks — the same walk order, judged
 * against the live index at the call, so a row that left READY in between answers RANGE.
 * `photo_glance(i)` numbers them the same way and answers the same six things; what it does
 * differently is queue the 233 px quick look first and the full read itself 300 ms after
 * (ORB_PHOTO_SETTLE_MS, the OS's own timer — the app never re-asks, and a guess at the window
 * is a second read the OS did not order). A photo with no quick look costs the glance nothing:
 * it is a show() whose first answer arrives sooner when the card lets that happen. */
ORB_IMPORT("photo_count") int32_t orb_photo_count(void);      /* sig i(): ready to show, or <0 */
ORB_IMPORT("photo_gen")   int32_t orb_photo_gen(void);        /* sig i(): moves when the list changes */
ORB_IMPORT("photo_show")  int32_t orb_photo_show(int32_t i);  /* sig i(i): queue ready-photo i */
/* The same card, two steps: its quick look at once and its sharp read ORB_PHOTO_SETTLE_MS
 * later, both queued by the OS. The answers are show()'s — 0 when the photo is on the glass
 * already or the quick look is on its way, and DENIED/NOCARD/RANGE/NOROOM/HIDDEN when it is
 * not, with nothing queued. No card with that name is ever refused for lacking a .peek: the
 * sharp read goes anyway, and this call still answers 0. */
ORB_IMPORT("photo_glance") int32_t orb_photo_glance(int32_t i); /* sig i(i): quick look, then sharp */
/* Kinds for orb_photo_swap; the OS's offer. NONE is a cut, and every other kind
 * is a cut if the panel cannot afford the draw, which it always can at 466. */
#define ORB_PHOTO_TRANS_NONE     0
#define ORB_PHOTO_TRANS_BLEND    1
#define ORB_PHOTO_TRANS_SLIDE_L  2
#define ORB_PHOTO_TRANS_SLIDE_R  3
#define ORB_PHOTO_TRANS_ZOOM     4
#define ORB_PHOTO_TRANS_MS_MIN   80
#define ORB_PHOTO_TRANS_MS_MAX   1500
/* show(i)'s gates, show(i)'s answers, and the promotion is animated: kind over
 * ms, from the frame the pixels land on. kind outside 0..4 answers RANGE and queues
 * nothing. ms is clamped into the window; 0 is a cut whatever kind says. The ask
 * records the transition, it does not run one — the animation belongs to the pull,
 * so a newer request replaces it and a read that fails promotes nothing.
 * A swap to the photo already on the glass in focus answers OK and animates
 * nothing (ruling 14's nothing). */
ORB_IMPORT("photo_swap") int32_t orb_photo_swap(int32_t i, int32_t kind, int32_t ms);
ORB_IMPORT("photo_ready") int32_t orb_photo_ready(void);      /* sig i(): the index on the glass, or <0 */
/* Off the glass, `show` and `ready` answer ORB_PHOTOS_HIDDEN and nothing is read (ruling 17);
 * `count` and `gen` still answer. `photo_nudge(dx, dy)` moves the photo up to 2 px from centre
 * each way, for burn-in drift; the offset is kept across photos. */
ORB_IMPORT("photo_nudge") int32_t orb_photo_nudge(int32_t dx, int32_t dy);  /* sig i(ii) */

/* ---- a photo app's albums (same cap "photos"; gal7-design §2.3, ruling 25; §71) ------ *
 * This app's own folder on the card, images/<slug>/, and one level of its subfolders, as
 * the walk found them: album 0 is the root — the photos loose in images/<slug>/ — and its
 * name is the empty string, which the app names as it likes: the OS knows a folder, the app
 * knows an album. The engine's own .cache and .up folders are never albums. An album
 * folder's name is its verbatim folder name, NUL-terminated, every photo rule and cap
 * included. The selection is one per photo index: it belongs to the app whose photos are
 * indexed and resets to album 0 when another photo app takes the index, and it filters the numbering
 * count() and show() speak: with album i selected, count answers that album's READY rows
 * and show(i) numbers them the same way. Default is album 0, so an app that never calls
 * these sees exactly what it sees today. The selection resets to album 0 when the index
 * is rebuilt or the card moves, and photo_gen moves when the selection moves as it moves
 * when the list does — the same change detector, one term richer. */
ORB_IMPORT("album_count")  int32_t orb_album_count(void);   /* sig i(): 1..16, or <0 */
ORB_IMPORT("album_name")   int32_t orb_album_name(int32_t i, char *buf, int32_t cap);
                           /* sig i(iii): album i's folder name into buf ("" for album 0);
                            * the bytes as the card has them, NUL-terminated; answers the
                            * name's byte count, or ORB_PHOTOS_RANGE for a bad index or a
                            * cap under the name+1 — the bytes are refused, never cut */
ORB_IMPORT("album_photos") int32_t orb_album_photos(int32_t i);  /* sig i(i): READY rows in album i */
ORB_IMPORT("album_select") int32_t orb_album_select(int32_t i);
                           /* sig i(i): browse album i — sets the shared selection, moves
                            * photo_gen, and drops this app's in-flight read between pieces;
                            * the glass keeps its frozen frame until the app re-shows. OK or
                            * a <0 state; a bad i answers RANGE and changes nothing, and a
                            * select of the album already selected answers OK and moves
                            * nothing, photo_gen included */

/* ---- JSON (free): the OS's streaming tokenizer (D51) ----------------------------- *
 * Begin over the landed network body (buf NULL) or a buffer of the app's own (copied,
 * up to 16 KB); each orb_json_next answers one event with the member key it sits
 * under ("" inside an array), its depth and its value. orb_json_skip jumps past the
 * container the last OBJ/ARR event opened, natively. */

enum {
    ORB_JSON_END = 0, ORB_JSON_OBJ, ORB_JSON_OBJ_END, ORB_JSON_ARR, ORB_JSON_ARR_END,
    ORB_JSON_STR, ORB_JSON_NUM, ORB_JSON_TRUE, ORB_JSON_FALSE, ORB_JSON_NULL,
    ORB_JSON_ERROR = -1
};
typedef struct {
    int32_t type, depth;
    double  num;
    uint8_t key_trunc, str_trunc;
    char    key[32];
    char    str[96];
} orb_json_tok_t;
_Static_assert(sizeof(orb_json_tok_t) == 152, "the OS copies this token verbatim");

ORB_IMPORT("json_begin") int32_t orb_json_begin(const void *buf, uint32_t len);
ORB_IMPORT("json_next")  int32_t orb_json_next(orb_json_tok_t *t);
ORB_IMPORT("json_skip")  int32_t orb_json_skip(void);

/* ---- logging helper (apps/sdk/orb_rt.c) ------------------------------------- */

/** printf-style orb_log through a 160-byte line. */
void orb_logf(const char *fmt, ...) __attribute__((format(printf, 1, 2)));

/* ---- entry points the OS calls (all optional except orb_init) ------------------ *
 *
 *   int32_t orb_init(void)              build the page; nonzero refuses the app
 *   void    orb_activate(void)          on the glass (after a switch to it)
 *   void    orb_suspend(void)           off the glass
 *   void    orb_resume(void)            back on the glass without a rebuild
 *   void    orb_show(void)              the page was just loaded: re-push state
 *   void    orb_tick(uint32_t now_ms)   the beat, while on the glass
 *   void    orb_service(void)           every service pass, on the glass or not; off the
 *                                       glass, no drawing and no maps (apps/README.md,
 *                                       "Off the glass")
 *   void    orb_input(int32_t delta, int32_t pressed)   the knob, while armed
 *   void    orb_push(int32_t delta)     a press-and-turn: clicks turned with the knob held
 *                                       down (OS v1.2.19; radar-plan §2.10). Exporting it is
 *                                       the opt-in: without it the clicks arrive in orb_input
 *                                       as ordinary turns, and the press they began is spent.
 *                                       From OS v1.2.27, orb_push(0) once the knob is let go
 *                                       (400 ms on, so a slipping switch is not an end): act
 *                                       on the choice then, and let the clicks only show it
 *   int32_t orb_set_armed(int32_t armed) a press arms, a hold disarms; answer the
 *                                       armed state the app actually took
 *
 * An app has no options hooks: its settings page, on the dial and in Orb Manager, is
 * the OS's, drawn from the "settings" the manifest declares (apps/README.md, plan
 * §57). Read them with orb_cfg_get/orb_cfg_get_str, and re-read whenever orb_cfg_gen
 * moves — the owner changes them from either place while the app runs.
 */
