# Orb app SDK reference

This is the reference for developers who write apps for the orb. It lists what the OS
gives an app, what each capability (cap) unlocks, and what an app can and cannot do.
To build and publish a first app, start with [GETTING-STARTED.md](GETTING-STARTED.md). For
the manifest keys, the theme editor and the install rules, see [README.md](README.md).
The knob rules are in [docs/app-design-rules.md](../docs/app-design-rules.md), and the
design record is [docs/app-platform-plan.md](../docs/app-platform-plan.md).

Every call below is declared in `orb.h` (and `orb_stage.h` for the stage). The list of
every import the OS binds, with its signature, is `binds.json`. The build refuses an
import that is not in that list, so if a call is not here and not in `binds.json`, an app
cannot use it.

## 1. What an app is

- One WebAssembly module (wasm32, no proposals) written in C, run by the OS's interpreter
  on the orb's one UI task. It has no operating system under it: no files, no threads, no
  sockets, no pointer into the OS. Every service is an import from module `orb`.
- The screen is round, 466 by 466 pixels (`ORB_SCREEN_W`, `ORB_SCREEN_H`). The input is
  one knob that turns and presses.
- Strings cross the boundary as NUL-terminated pointers into the app's own memory. The OS
  copies them and never hands the app a pointer into its own memory.
- The C you get is `apps/sdk/libc`: `string.h` (`memset`, `memcpy`, `memmove`, `memcmp`,
  `memchr`, `strlen`, `strcmp`, `strncmp`, `strchr`), `stdio.h` (`snprintf`, `vsnprintf`),
  `stdlib.h` (`strtod`, `strtol`, `atoi`, `abs`) and `math.h` (`sin`, `cos`, `asin`,
  `acos`, `atan2`, `fmod`, which call the OS, plus `sqrt`, `fabs`, `floor`, `ceil`,
  `round`, `lround`, `fmin`, `fmax` and their float forms). There is no `malloc` and no
  `printf`. Keep your data in static arrays. There is no float formatting in `snprintf`, so
  print numbers as whole numbers.

## 2. The lifecycle

The OS calls the app through exports. Every one is optional except `orb_init`. All of them
run on the UI task, so an entry point that loops is a frozen dial: do a bounded amount of
work and return.

| Entry point | When it is called | Notes |
|---|---|---|
| `orb_init` | once, when the app loads | Build your page. Return `ORB_OK` (0). A nonzero return refuses the app. Gets 1000 ms. |
| `orb_show` | the page was just loaded | Push your state to the screen again. |
| `orb_activate` | the app comes onto the glass | Go home (see the knob below). |
| `orb_resume` | back on the glass without a rebuild | For example, after the app carousel closes. Redraw what changed. |
| `orb_suspend` | the app leaves the glass | Another app, the menu or the carousel is showing. Keep your state. |
| `orb_tick` | the beat, while on the glass only | Needs a beat (below). Gets `now_ms`. |
| `orb_service` | every service pass, on or off the glass | Off the glass you may not draw and may not open maps. Network, sound and the ring still work. |
| `orb_input` | the knob: `(delta, pressed)` | `delta > 0` is clockwise. |
| `orb_push` | press-and-turn clicks | Exporting it is the opt-in. `orb_push(0)` is the let-go. |
| `orb_set_armed` | the app is left (`0`) or armed | An app that calls `orb_knob_dial` goes home on `0`. |

Every entry point except `orb_init` has a 250 ms budget (the shipped apps use under 40 ms).
An app that runs over traps, two traps quarantine it, and the dial shows it as failed with a
retry door. A deadline that falls during a large transfer (a card upload, a theme store, an
update) is extended by up to 2 s.

### The beat

`orb_tick` only runs if the app asks for a beat. `app.json`'s `period_ms` is the fastest the
app may ask for (at least 1000; leave it out and the app never ticks). Inside that floor,
`orb_set_beat(period_ms)` sets the rate and `orb_set_beat(0)` stops it. `orb_tick` runs only
while the app is on the glass. Anything that must happen whatever the owner is looking at (a
chime, a timer, a poll for an alert) belongs in `orb_service`.

### Off the glass

An app is off the glass from `orb_suspend` until `orb_activate` or `orb_resume`. Off the
glass, draw nothing (no `orb_cv_*`, `orb_ui_*` or `orb_stage_*`), open no maps (`orb_map_open`
answers `ORB_MAP_OFF_GLASS`), and fetch only what a background job needs. Keep a visible flag,
mark what changed, and draw it in `orb_resume`. The README's "Off the glass" section has the
full list of habits the shipped apps follow.

## 3. Input: the knob

There is one input, so every app uses it the same way.

| Gesture | Means | Who handles it |
|---|---|---|
| Turn | move along the app's one dial | the app, in `orb_input` |
| Press | the app's one action | the app, in `orb_input` (`pressed`) |
| Press-and-turn | the app's second axis, if it has one | the app, in `orb_push`, if exported |
| Hold | leave the app for the app list | the OS, always. An app never sees it |
| Double press | nothing in an app | reserved: see below |

- Call `orb_knob_dial()` once from `orb_init`. From then on the app owns every turn and press
  while it shows, with no arming step. Without it, an older model applies: a press arms the
  app and only then does `orb_input` hear the knob.
- Turns arrive accelerated: a slow click is `+1` or `-1`, a quick spin is `+2` or `+4` a click.
- Design the app as one dial centred on a home view. `orb_dial.h` (header only, no imports)
  keeps the stops, the sticky home and the return home after 20 s of no turns.
- Redraw in `orb_input`. The OS draws a frame straight after every knob event.
- The hold is the way out of every app and always works. Do not try to take it.
- There is no double press in an app. The one exception is the OS's own: while an app holds
  the `press` claim, a double press on any other app goes to the claimant, which is how the
  pomodoro pauses from anywhere. An app that does not hold the claim never sees a double press.
- Touch is never required.

| Call | Signature | Cap | Purpose |
|---|---|---|---|
| `orb_knob_dial` | `void orb_knob_dial(void)` | free | Take every turn and press from the first click. Call once in `orb_init` |
| `orb_armed` | `void orb_armed(int32_t armed)` | free | Tell the OS the app left or entered its armed state on its own |
| `orb_dial_turn` | `bool orb_dial_turn(orb_dial_t *d, int32_t delta, int64_t now_ms)` | free | `orb_dial.h`: move the dial by one knob event |
| `orb_dial_idle` | `bool orb_dial_idle(orb_dial_t *d, int64_t now_ms)` | free | `orb_dial.h`: go home after `idle_ms` with no turn |
| `orb_dial_range` | `void orb_dial_range(orb_dial_t *d, int32_t lo, int32_t hi)` | free | `orb_dial.h`: new ends when the data changed |
| `orb_dial_home` | `void orb_dial_home(orb_dial_t *d)` | free | `orb_dial.h`: set the position to home |

## 4. Drawing

An app owns one full-screen page. There are three ways to draw on it, and they mix.

1. **Widgets**: boxes and labels the OS draws. The simplest way to show text and shapes.
2. **A canvas**: an OS-owned RGB565 surface. The app says what to draw (fill, pixel, line,
   ring, disc, text) and the OS runs the pixel loops, because an interpreted pixel is a slow
   pixel. Indexed PNG frames and maps also draw onto a canvas.
3. **The stage**: the OS's themed-element renderer, for an app that ships a theme (section 9).

All three are free (no cap). Colours are `0xRRGGBB`, except live layers, rings and map
palettes, which use `0xAARRGGBB` (the top byte is the alpha).

The system fonts are Montserrat, ASCII only: `ORB_FONT_14` (small print), `ORB_FONT_18`
(body text), `ORB_FONT_28` (a headline, OS v1.9.0 and later) and `ORB_FONT_48` (the one big
figure). An app built for 28 that runs on an older OS draws at 14, so set `os_min` to
`v1.9.0` in `app.json` if you use it. Non-ASCII text does not render.

| Call | Signature | Cap | Purpose |
|---|---|---|---|
| `orb_ui_create` | `int32_t orb_ui_create(int32_t kind, int32_t parent)` | free | Make a box (`ORB_UI_BOX`) or label (`ORB_UI_LABEL`). Parent 0 is the page. Answers a handle above 0, or 0 if refused |
| `orb_ui_set` | `void orb_ui_set(int32_t h, int32_t prop, int32_t v)` | free | Set a property (`ORB_P_X`, `_Y`, `_W`, `_H`, `_BG`, `_BG_OPA`, `_RADIUS`, `_BORDER_W`, `_BORDER_COLOR`, `_PAD`, `_TEXT_COLOR`, `_FONT`, `_TEXT_ALIGN`, `_HIDDEN`) |
| `orb_ui_text` | `void orb_ui_text(int32_t h, const char *s)` | free | Set a label's text |
| `orb_ui_align` | `void orb_ui_align(int32_t h, int32_t align, int32_t x, int32_t y)` | free | Place an object (`ORB_AL_TOP_LEFT` ... `ORB_AL_CENTER`) with an offset |
| `orb_ui_refresh` | `void orb_ui_refresh(void)` | free | Repaint the whole page on the next frame |
| `orb_cv_create` | `int32_t orb_cv_create(int32_t parent, int32_t w, int32_t h)` | free | Make a canvas. Answers a handle, or 0 if refused |
| `orb_cv_fill` | `void orb_cv_fill(int32_t h, uint32_t rgb)` | free | Fill the canvas |
| `orb_cv_pixel` | `void orb_cv_pixel(int32_t h, int32_t x, int32_t y, uint32_t rgb)` | free | One pixel |
| `orb_cv_line` | `void orb_cv_line(int32_t h, int32_t x0, int32_t y0, int32_t x1, int32_t y1, uint32_t rgb)` | free | A line. On a live layer it is 2 px and opaque |
| `orb_cv_ring` | `void orb_cv_ring(int32_t h, int32_t cx, int32_t cy, int32_t r, uint32_t rgb)` | free | A ring outline |
| `orb_cv_disc` | `void orb_cv_disc(int32_t h, int32_t cx, int32_t cy, int32_t r, uint32_t rgb)` | free | A filled disc |
| `orb_cv_text` | `void orb_cv_text(int32_t h, int32_t x, int32_t y, int32_t w, int32_t font, uint32_t rgb, const char *s)` | free | Text in the box from `x` to `x + w - 1`. OR `ORB_CV_CENTER` or `ORB_CV_RIGHT` into `font` to align |
| `orb_cv_flush` | `void orb_cv_flush(int32_t h)` | free | Show what was drawn since the last flush |
| `orb_cv_png8` | `int32_t orb_cv_png8(int32_t cv, const orb_png_draw_t *d)` | free | Draw an indexed PNG from a kept body through a 256-colour palette (radar frames). Answers `ORB_ERR_NOT_FOUND` for a body not in memory |
| `orb_icon` | `int32_t orb_icon(const void *z, uint32_t n, uint32_t side)` | free | Hand over the app's carousel icon. Use the `ORB_ICON()` macro from `orb_init`, and only if `app.json` names an `icon` |
| `orb_burst` | `void orb_burst(uint32_t ms)` | free | Ask the OS to keep the frame rate up for `ms` (clamped to 5000) while an animation runs |
| `orb_frame_ms` | `uint32_t orb_frame_ms(int32_t which)` | free | The frame period now (`0`) or the theme's own (`1`), to pace a sweep |

A refused widget or canvas call answers 0 for a create and does nothing for a set.

## 5. Settings and storage

### Settings

An app has no settings screen of its own. It declares `settings` in `app.json` (up to 18; each
with an `id`, a `type`, a `label` and optional help, range and choices), and the OS stores
the values and draws the page on the dial and in Orb Manager. The full list of types and
fields is in the README's [Settings](README.md#settings) section. The types are `int`,
`number`, `enum`, `multi`, `toggle`, `text`, `place`, `secret` and `color`.

- Reading a setting is free, but only for a setting the manifest declared. An undeclared id
  is refused.
- `int`, `enum` (the choice's index), `toggle` (0 or 1), `color` (`0xRRGGBB`, or a negative
  for a declared special), `number` (scaled by 10 to the power of `decimals`) and `multi`
  (a bitmask) read with `orb_cfg_get`. `text` and `place` read with `orb_cfg_get_str`, at most
  31 characters. A `place` is stored as `Name|lat,lon`.
- A `secret` (an API key) is never readable. Name its id as the `cred` of `orb_net_request`
  and the OS attaches it (section 7). `orb_cfg_get_str` refuses a secret.
- The owner can change a setting from the dial or from the hub while the app runs. When
  `orb_cfg_gen` moves, re-read your settings.
- `orb_cfg_set` updates the value at once, but the write to flash is deferred to the OS's
  worker. Commit on a natural edge, not on every click.
- All of an app's settings share a quota of 2048 bytes.

### Storage

An app has no file API. It cannot read or write files, and it keeps no data across an
uninstall: uninstalling wipes the app's settings and secrets. What an app can keep:

- **Its settings.** Small values only (the 2048 byte quota). Use `orb_cfg_set` and
  `orb_cfg_set_str` for state the app wants to survive a reboot, such as a last-used choice.
  The setting must be declared in the manifest, so declare it with `"show": "none"` if the
  owner should never see it.
- **Kept bodies.** A downloaded response can be kept in one of 24 OS-owned slots (768 KB in
  all) and drawn from there. They are a cache, not storage: they go at uninstall and at every
  boot. When the app is left, the OS parks them on the SD card so the next app has the memory
  (section 7).
- **Its own memory.** 64 KB (the default) or 128 KB, fixed at build time (`memory_kb`). It
  does not survive a reboot.

The caps `sd_read` and `themes` exist in the vocabulary, but no import of the current SDK
needs them (section 11). The card is not open to an app.

| Call | Signature | Cap | Purpose |
|---|---|---|---|
| `orb_cfg_get` | `int32_t orb_cfg_get(const char *id, int32_t *out)` | free | Read an int, number, enum, multi, toggle or color setting |
| `orb_cfg_set` | `int32_t orb_cfg_set(const char *id, int32_t v)` | free | Write one (declared settings only) |
| `orb_cfg_get_str` | `int32_t orb_cfg_get_str(const char *id, char *buf, uint32_t cap)` | free | Read a text or place setting. A secret is refused |
| `orb_cfg_set_str` | `int32_t orb_cfg_set_str(const char *id, const char *v)` | free | Write a text or place setting |
| `orb_cfg_gen` | `uint32_t orb_cfg_gen(void)` | free | A counter that moves whenever any of the app's settings change |
| `orb_set_beat` | `int32_t orb_set_beat(uint32_t period_ms)` | free | Ask for `orb_tick` every `period_ms` while on the glass. 0 stops it |

## 6. Time, place and units

### Time

Time calls are always free. `orb_now` answers 1 once the clock has synced at least once and 0
while the time is still a guess, so check it before you trust a date.

| Call | Signature | Cap | Purpose |
|---|---|---|---|
| `orb_now` | `int32_t orb_now(int64_t *sec, int32_t *frac_ns)` | free | Wall time: seconds and nanoseconds. Answers 1 when synced |
| `orb_uptime_ms` | `uint32_t orb_uptime_ms(void)` | free | Monotonic time since boot, in milliseconds |
| `orb_uptime_us` | `int64_t orb_uptime_us(void)` | free | The same in microseconds |
| `orb_localtime` | `int32_t orb_localtime(int64_t t, orb_tm_t *out)` | free | Broken-down time for `t` in the owner's zone |
| `orb_tz_offset` | `int32_t orb_tz_offset(int64_t t)` | free | The zone's UTC offset at `t`, in minutes |

### Location (cap `location`)

The owner sets one home and three more places on the hub's Orb tab. It is one OS setting, so
every app shows the same places. An app never asks for a location and has no GPS. A slot keeps
its number when another is cleared, so an empty slot answers an error.

| Call | Signature | Cap | Purpose |
|---|---|---|---|
| `orb_home` | `int32_t orb_home(orb_home_t *out)` | `location` | Home's latitude and longitude (times 10 to the 6th), a name and a change counter |
| `orb_home_gen` | `uint32_t orb_home_gen(void)` | `location` | Moves when home changes |
| `orb_place` | `int32_t orb_place(uint32_t i, orb_place_t *out)` | `location` | Place `i` (0 to 2), in home's record shape. OS v1.2.19 |
| `orb_places_gen` | `uint32_t orb_places_gen(void)` | `location` | Moves when any place changes |
| `orb_place_zone` | `int32_t orb_place_zone(uint32_t i, int64_t t, orb_place_zone_t *out)` | `location` | The place's zone offset, daylight flag and IANA name at `t`. OS v1.2.38 |

### Units (free)

The owner sets temperature, speed, distance, pressure and 12 or 24 hour time once, for the
whole orb. Work in metric and convert when you draw, and re-read when `orb_units_gen` moves.
`orb.h` has helpers that do the conversions and the text: `orb_temp_from_c`,
`orb_speed_from_kmh`, `orb_dist_from_km`, `orb_speed_label`, `orb_dist_label`,
`orb_pressure_text` and `orb_time_text`.

| Call | Signature | Cap | Purpose |
|---|---|---|---|
| `orb_units` | `int32_t orb_units(orb_units_t *out)` | free | The owner's units (temp, speed, dist, time) and a change counter |
| `orb_units_gen` | `uint32_t orb_units_gen(void)` | free | Moves when any unit changes |
| `orb_units_pressure` | `int32_t orb_units_pressure(void)` | free | The pressure unit: `ORB_UNIT_HPA`, `_INHG` or `_MMHG` |

### Maps (cap `location`)

Orb Manager makes the map of home or a place, and the orb draws it. A view renders once in the
background, then you colour it through the theme's 16 palette words every frame, which costs no
render. Open the next view, keep drawing the old one until the new one is ready, then close
the old one. Re-open when `orb_maps_gen` moves. A map needs the SD card, so a card that is
missing answers `ORB_MAP_NOCARD`. Two views at a time is the practical limit.

| Call | Signature | Cap | Purpose |
|---|---|---|---|
| `orb_map_open` | `int32_t orb_map_open(uint32_t place, const orb_map_view_t *v)` | `location` | Start rendering a view of home (0) or a place (1 to 3). Answers a handle, or a negative `ORB_MAP_*` |
| `orb_map_ready` | `int32_t orb_map_ready(int32_t h)` | `location` | 1 ready, 0 still rendering, negative on error |
| `orb_map_draw` | `int32_t orb_map_draw(int32_t cv, int32_t h, const uint32_t pal[16], int32_t dx, int32_t dy)` | `location` | Draw the view onto a canvas or live layer through a 16 word palette |
| `orb_map_mark` | `int32_t orb_map_mark(int32_t h, uint32_t i, orb_map_mark_t *out)` | `location` | The i-th place name on the view, best rank first |
| `orb_map_project` | `int32_t orb_map_project(int32_t h, int32_t lat_e6, int32_t lon_e6, int32_t *x, int32_t *y)` | `location` | Turn a latitude and longitude into a glass pixel |
| `orb_map_close` | `void orb_map_close(int32_t h)` | `location` | Free a view |
| `orb_maps_gen` | `uint32_t orb_maps_gen(void)` | `location` | Moves when the maps change |

## 7. Network

The cap is `net`. The OS's HTTP and HTTPS client runs off the UI task, one request at a time
per app. A new request is refused while one is in flight. The flow:

1. `orb_net_request(...)` (or the `orb_net_get(url, cred)` helper) starts it and answers at once.
2. Poll `orb_net_info` from `orb_tick` or `orb_service` until `state` is `ORB_NET_DONE` or
   `ORB_NET_FAILED`. `status` is the HTTP status (0 on a transport failure) and `retry_after_s`
   is the response's `Retry-After`.
3. Read the body in pieces with `orb_net_read`, or walk it in place with `orb_json_begin(NULL, 0)`
   and `orb_json_next`. The body of any status stays in an OS buffer.
4. Call `orb_net_free` when you are done.

The URL must be a full `http://` or `https://` address. Headers are `Name: value` lines
separated by `\n` (up to 255 bytes), and the request body is up to 16 KB. A response body
over 256 KB fails and is never truncated.

A secret setting is how an app uses an API key without ever seeing it. Pass the secret's id as
`cred`. The OS attaches the key as a header (default `x-api-key`) and refuses the request unless
the URL is `https://` and its host is exactly the host the manifest declared for the secret.
`orb_net_cred(id)` says whether the owner has set it.

### JSON (free)

`orb_json_begin` starts a streaming tokenizer, either over the landed network body (buffer
`NULL`) or over a buffer of the app's own (copied, up to 16 KB). Each `orb_json_next` answers
one event with its key, depth and value. A key is cut at 31 bytes and a string at 95. Longer
text is cut, and `key_trunc` and `str_trunc` say so. `orb_json_skip` jumps past the container
the last event opened. For a long document, process some events per call and carry on next tick.

### Kept bodies

`orb_net_keep(slot)` moves a landed body into one of 24 OS slots (0 to 23), in PSRAM, 768 KB an
app. Use it for what the app's own memory cannot hold (a radar's frames) and draw from it with
`orb_cv_png8`. `orb_blob_park` hands a body to the SD card, `orb_blob_load` brings it back
(`ORB_ERR_NO_MEM` past 768 KB), and `orb_blob_state` says where it is: `ORB_BLOB_EMPTY`,
`_RAM`, `_CARD` or `_MOVING`. Only `_RAM` can be drawn. With no usable card, park answers
`ORB_ERR_NOT_SUPPORTED` and the body stays in memory. When the app is left, the OS parks every
body at once; on return they answer `_CARD`, so load them back with no new fetch.

| Call | Signature | Cap | Purpose |
|---|---|---|---|
| `orb_net_request` | `int32_t orb_net_request(uint32_t method, const char *url, const char *headers, const void *body, uint32_t body_len, const char *cred)` | `net` | Start a request (`ORB_GET`, `_POST`, `_PUT`, `_DELETE`, `_HEAD`) |
| `orb_net_get` | `int32_t orb_net_get(const char *url, const char *cred)` | `net` | A header helper: a GET with no headers or body |
| `orb_net_info` | `int32_t orb_net_info(orb_net_info_t *out)` | `net` | State, HTTP status, body length, `Retry-After`, time taken and error |
| `orb_net_read` | `int32_t orb_net_read(uint32_t off, void *buf, uint32_t cap)` | `net` | Copy a piece of the body at `off` |
| `orb_net_header` | `int32_t orb_net_header(const char *name, char *buf, uint32_t cap)` | `net` | One response header's value. Answers its full length, or -1 when absent |
| `orb_net_free` | `void orb_net_free(void)` | free | Release the response buffer |
| `orb_net_cred` | `int32_t orb_net_cred(const char *id)` | free | 1 when the owner has set that secret setting |
| `orb_net_keep` | `int32_t orb_net_keep(uint32_t slot)` | `net` | Keep the landed body in slot 0 to 23 |
| `orb_blob_len` | `uint32_t orb_blob_len(uint32_t slot)` | free | A kept body's length. 0 when empty. Works in every state |
| `orb_blob_state` | `int32_t orb_blob_state(uint32_t slot)` | free | `ORB_BLOB_EMPTY`, `_RAM`, `_CARD` or `_MOVING` |
| `orb_blob_park` | `int32_t orb_blob_park(uint32_t slot)` | free | Move a body to the card. Asynchronous and slow |
| `orb_blob_load` | `int32_t orb_blob_load(uint32_t slot)` | free | Bring a body back into memory. Asynchronous |
| `orb_blob_free` | `void orb_blob_free(uint32_t slot)` | free | Drop a body |
| `orb_json_begin` | `int32_t orb_json_begin(const void *buf, uint32_t len)` | free | Start the tokenizer over the body (`NULL, 0`) or a buffer |
| `orb_json_next` | `int32_t orb_json_next(orb_json_tok_t *t)` | free | The next JSON event |
| `orb_json_skip` | `int32_t orb_json_skip(void)` | free | Skip the container the last event opened |

## 8. Sound, the ring, power and the lent press

### Sound (cap `sound`)

An app's sounds are the sounds in its own theme, numbered slots whose meaning is the app's
(the clock calls slot 5 its hour stroke). PCM is 16-bit mono at 22050 Hz. An app cannot play
arbitrary audio and cannot record. A play refuses (answers a negative number) when the cap is
missing, when the slot is empty, or during the owner's quiet hours. Every voice stops when the
dial parks, and an app sounds at most four voices at once. The level argument runs 0 to 100 as
a fraction of the owner's own volume: it can be quieter, never louder.

| Call | Signature | Cap | Purpose |
|---|---|---|---|
| `orb_sound_play` | `int32_t orb_sound_play(uint32_t slot, uint32_t flags, uint32_t delay_ms)` | `sound` | Play a theme sound by slot. Flags: `ORB_SOUND_LOOP`, `ORB_SOUND_SECOND`, `ORB_SOUND_VOL(pct)`. Answers a handle above 0 or a negative error |
| `orb_sound_stop` | `void orb_sound_stop(int32_t handle)` | `sound` | Stop one voice |
| `orb_sound_active` | `int32_t orb_sound_active(int32_t handle)` | `sound` | Whether a voice is still playing |

The stage has its own sound calls for a themed app that keeps time to a clock, listed in
section 9.

### The ring (cap `ring`)

The OS draws one thin progress arc around the rim of the glass, over whatever is showing. The
app never draws it: it sends a record (fraction 0 to 1000, effect `ORB_RING_STEADY`, `_FLASH`
or `_BREATHE`, arc and track colours as `0xAARRGGBB`, a period, a start angle and flags
`ORB_RING_MATCH`, `_CCW`, `_BACKED`). The ring works from `orb_service`, so an app off the glass
can show its state. One ring exists at a time and the latest caller owns it. A clear (or an
uninstall) surfaces the next most recent. A call without the cap drops the app's record.

| Call | Signature | Cap | Purpose |
|---|---|---|---|
| `orb_ring_set` | `int32_t orb_ring_set(const orb_ring_t *r)` | `ring` | Set the ring. `ORB_OK`, `ORB_ERR_INVALID_ARG` for NULL, or the cap refusal |
| `orb_ring_clear` | `int32_t orb_ring_clear(void)` | `ring` | Give the rim back |

### Power (cap `power`)

| Call | Signature | Cap | Purpose |
|---|---|---|---|
| `orb_power_request` | `int32_t orb_power_request(uint32_t timeout_s, int32_t hold)` | `power` | Ask for a longer dim timeout, or hold the glass awake. Holds only while the app is on the glass |
| `orb_wake` | `int32_t orb_wake(uint32_t seconds)` | `power` | A one-shot wake: light a dimmed glass for 3 to 15 seconds (clamped) from anywhere, without taking the glass |

`orb_wake` answers `ORB_ERR_NOT_ALLOWED` without the cap, during the OS's quiet hours, or with
the display switched off by its owner. It answers `ORB_ERR_INVALID_STATE` when the same app
woke the glass less than 60 seconds ago: at most one wake a minute per app.

### The lent press (cap `press`)

While one app holds the claim, the OS lends it a double press that happens on any other app,
and queues it for the claimant, who reads the queue from `orb_service`. A turn, a
press-and-turn and a hold stay where they were, and a press that only woke a dimmed glass is
never lent. One claimant at a time, last writer wins; re-claiming keeps the unread queue. The
queue holds `ORB_PRESS_MAX_LENT` (4) presses and a fifth is swallowed. The OS pulses the
claimant's own ring to confirm a lent press (if it has the `ring` cap). The claim is dropped on
a fault or an uninstall.

| Call | Signature | Cap | Purpose |
|---|---|---|---|
| `orb_press_claim` | `int32_t orb_press_claim(int32_t on)` | `press` | 1 when this app now holds the claim, 0 when it does not (or lacks the cap) |
| `orb_press_lent` | `int32_t orb_press_lent(void)` | `press` | How many presses are queued for this app |

## 9. Themes and the stage

A theme is the look of an app's face, made in the app's own editor and shipped as a separate
file, so the code and the look are separate things. **The code is the app and nothing else.**
Apps know nothing of each other: an app cannot read, pose or open another app's theme.

An app that ships a theme draws it with the stage (`orb_stage.h`). The stage is free (no cap).
It draws the live theme for the app that theme belongs to: the plate, every hand and pointer
as a rotated sprite, the complication windows and the glass, at the frame rate the OS picks.
What the face shows is the app's. Each frame the stage calls the app's `orb_tick`. The app
reads the frame's time, poses every row, sets every complication and returns.

- `orb_stage_open` tells the app what the theme holds (`orb_stage_info_t`: row count,
  complication count, sound count, the pattern word, and so on). If `base` is 1, no theme of
  this app's is bound: nothing is drawn, every other stage call answers as if there were no
  rows, and the app should draw its own default face on its page.
- A themed face is read through `orb_stage_row`, `orb_stage_comp` and `orb_stage_sound`, which
  hand back the records in the layouts of `clk_types.h` (and `clk_sound_t` in `orb_stage.h`).
- `orb_stage_values` returns one blob the app's editor baked (colours, widths, ramps), whose
  layout is the app's own, stamped with a layout version from 1 to 255. It answers 0 when the
  theme carries none, so keep your own defaults.
- Two live layers (`orb_stage_live`) are full-screen planes whose pixels are the app's, stacked
  among the theme's rows. Draw into them with `orb_cv_png8` and `orb_map_draw`, passing
  `ORB_CV_LIVE0` or `ORB_CV_LIVE1`. Each takes about 651 KB of PSRAM. The stage can also draw a
  layer's next picture off the frame (`orb_stage_live_back` and `orb_stage_live_present`).
- The owner picks the theme in the OS Themes menu. The app does not choose it and cannot install
  one (section 11).

| Call | Signature | Cap | Purpose |
|---|---|---|---|
| `orb_stage_open` | `int32_t orb_stage_open(orb_stage_info_t *out)` | free | Open the stage on this app's page. `base = 1` means no theme |
| `orb_stage_values` | `uint32_t orb_stage_values(void *buf, uint32_t cap, uint32_t *ver)` | free | The theme's baked values blob. Answers its full length, 0 if none |
| `orb_stage_row` | `int32_t orb_stage_row(int32_t i, clk_row_t *out)` | free | Read row `i` of the theme |
| `orb_stage_comp` | `int32_t orb_stage_comp(int32_t i, clk_comp_t *out)` | free | Read complication `i` |
| `orb_stage_sound` | `int32_t orb_stage_sound(int32_t i, clk_sound_t *out)` | free | Read sound `i`'s record |
| `orb_stage_now` | `void orb_stage_now(int64_t *t, int32_t *frac_ns, int32_t *wall_ns)` | free | This frame's time (the fraction the rows should read, and the true wall fraction) |
| `orb_stage_pose` | `void orb_stage_pose(int32_t i, int32_t ang_10, int32_t ox, int32_t oy)` | free | Point a row (angle in tenths of a degree, plus an offset). `ORB_STAGE_HIDDEN` draws nothing |
| `orb_stage_frame` | `int32_t orb_stage_frame(int32_t i, int32_t f)` | free | Pick the frame a row shows. Answers the frame count. A negative `f` only asks |
| `orb_stage_opacity` | `void orb_stage_opacity(int32_t i, int32_t opa)` | free | A row's opacity, 0 to 255 |
| `orb_stage_text` | `int32_t orb_stage_text(int32_t i, const char *s, int32_t tone)` | free | A text row's string, in a tone (`ORB_TONE_NORMAL`, `_ACCENT`, `_WARNING`, `_QUIET`) |
| `orb_stage_comp_set` | `void orb_stage_comp_set(int32_t i, int32_t value, int32_t live)` | free | Set a complication's value |
| `orb_stage_live` | `int32_t orb_stage_live(int32_t layer, int32_t order, uint32_t argb)` | free | Fill live layer 0 or 1 at a depth. Order -1 frees it |
| `orb_stage_live_merge` | `int32_t orb_stage_live_merge(int32_t on)` | free | Merge the two layers into one covering layer |
| `orb_stage_live_format` | `int32_t orb_stage_live_format(int32_t layer, int32_t fmt)` | free | A layer's pixel format (`ORB_LIVE_RGBA`, `_OPAQUE`, `_INDEXED`) |
| `orb_stage_live_copy` | `int32_t orb_stage_live_copy(int32_t dst, int32_t src)` | free | Copy one layer onto the other |
| `orb_stage_live_back` | `int32_t orb_stage_live_back(int32_t layer, int32_t src, uint32_t argb)` | free | Start a layer's next picture off the frame |
| `orb_stage_live_present` | `int32_t orb_stage_live_present(int32_t layer)` | free | Swap the finished picture in. 1 done, 0 ask again next tick |
| `orb_stage_snd_ready` | `int32_t orb_stage_snd_ready(void)` | `sound` | 1 when the app's theme sounds can play |
| `orb_stage_snd_cfg` | `void orb_stage_snd_cfg(orb_stage_sound_cfg_t *out)` | free | The owner's sound settings (volume, quiet hours, pattern) |
| `orb_stage_snd_quiet` | `int32_t orb_stage_snd_quiet(int32_t hour)` | free | Whether `hour` falls in the owner's quiet hours |
| `orb_stage_snd_play` | `int32_t orb_stage_snd_play(int32_t i, uint32_t flags, int64_t at_us, int64_t anchor_us)` | `sound` | Play theme sound `i` at an instant on `orb_uptime_us`'s clock |
| `orb_stage_snd_play_v` | `int32_t orb_stage_snd_play_v(int32_t i, uint32_t flags, int64_t at_us, int64_t anchor_us, int32_t vol)` | `sound` | The same at a level 0 to 100 |
| `orb_stage_snd_stop` | `void orb_stage_snd_stop(int32_t h)` | `sound` | Stop a stage voice |
| `orb_stage_snd_active` | `int32_t orb_stage_snd_active(int32_t h)` | `sound` | Whether a stage voice is playing |
| `orb_stage_snd_reanchor` | `void orb_stage_snd_reanchor(int32_t h, int64_t anchor_us)` | `sound` | Re-anchor a looping voice to a new phase |

## 10. Photos (cap `photos`)

The card's photos, shown by the OS as a full-screen image on the app's own page, behind its
widgets. The pixels are the OS's plane, not the app's canvas: draw words over them, never into
them. An app never reads a file. Photos are numbered in the order `orb_photo_count` speaks, and
only photos the gallery has finished converting are addressable. The plane needs 868 KB, so a
show can be refused for memory (`ORB_PHOTOS_NOROOM`) and retried on the next beat. With no card
`orb_photo_count` answers `ORB_PHOTOS_NOCARD`: draw "the photos are on the computer". Off the
glass, `show` and `ready` answer `ORB_PHOTOS_HIDDEN` and read nothing. Without the cap, every
call answers `ORB_PHOTOS_DENIED` (-1) and the refusal takes the app's planes with it.

Albums are the app's own folder `images/<slug>/` on the card plus one level of subfolders, up to
16. Album 0 is the root and its name is the empty string, which the app names as it likes.

| Call | Signature | Cap | Purpose |
|---|---|---|---|
| `orb_photo_count` | `int32_t orb_photo_count(void)` | `photos` | How many photos are ready, or a negative state |
| `orb_photo_gen` | `int32_t orb_photo_gen(void)` | `photos` | Moves when the list or the selected album changes |
| `orb_photo_show` | `int32_t orb_photo_show(int32_t i)` | `photos` | Queue ready photo `i` onto the glass |
| `orb_photo_glance` | `int32_t orb_photo_glance(int32_t i)` | `photos` | Quick look at once, the sharp read behind it. For a slideshow |
| `orb_photo_swap` | `int32_t orb_photo_swap(int32_t i, int32_t kind, int32_t ms)` | `photos` | A `show` that animates in (`ORB_PHOTO_TRANS_BLEND`, `_SLIDE_L`, `_SLIDE_R`, `_ZOOM`, `_NONE`) over 80 to 1500 ms |
| `orb_photo_ready` | `int32_t orb_photo_ready(void)` | `photos` | The index on the glass, or a negative state |
| `orb_photo_nudge` | `int32_t orb_photo_nudge(int32_t dx, int32_t dy)` | `photos` | Move the photo up to 2 px from centre, against burn-in |
| `orb_album_count` | `int32_t orb_album_count(void)` | `photos` | How many albums (1 to 16) |
| `orb_album_name` | `int32_t orb_album_name(int32_t i, char *buf, int32_t cap)` | `photos` | An album's folder name (empty for album 0) |
| `orb_album_photos` | `int32_t orb_album_photos(int32_t i)` | `photos` | How many ready photos an album holds |
| `orb_album_select` | `int32_t orb_album_select(int32_t i)` | `photos` | Browse album `i`. Counts and numbering then speak that album |

## 11. Capabilities (caps)

A cap is a permission an app declares in `app.json`'s `caps` list. The model (D19) is simple:

- **The declaration is the consent.** The owner sees the list when they install the app, and
  what the app declares is what it gets. Nothing is asked at first use.
- **An import the app did not declare is refused.** The OS answers the same refusal, counts the
  call, and logs it once. A refused call never prompts the owner.
- **The OS enforces it on every call.** An app cannot open a cap it did not declare.
- **A new cap always waits for review.** On the Orb Studio site, a version that asks for a cap
  the last live version did not have is held for review, even from a trusted developer.
- **No revocation in the current OS.** Until OS v1.9.16 the dial had a per-app switch to close a
  declared cap. The owner ruled it out on 2026-12-02 (a revoked cap made an app useless rather
  than limited), and v1.9.16 clears any stored revocation. An owner who does not want an app to
  hold a cap does not install it, or uninstalls it.

Four caps are free and always on. They are not declared and never refused: `time`, `config`
(the app's own declared settings), `ui` (widgets, canvas and stage) and `art` (the theme the OS
resolved for it). Everything that is not in a cap row below is free.

### How the owner sees a cap

The site's store pages and Orb Manager print each declared cap in plain words (the same table in
`src/lib/caps.ts` on the site and `APP_CAP_WORDS` in the hub). The owner never sees the bare
token. A cap with no entry reads as its token behind the prefix `uses `. An app that declares
nothing reads "uses nothing beyond its own screen".

| Cap | What it unlocks | Calls that refuse without it | How the owner sees it |
|---|---|---|---|
| `net` | The OS HTTP and HTTPS client, and keeping response bodies | `orb_net_request`, `orb_net_get`, `orb_net_info`, `orb_net_read`, `orb_net_header`, `orb_net_keep` | "uses the network" |
| `location` | The owner's home and three places, their zones, and the maps of them | `orb_home`, `orb_home_gen`, `orb_place`, `orb_places_gen`, `orb_place_zone`, `orb_map_open`, `orb_map_ready`, `orb_map_draw`, `orb_map_mark`, `orb_map_project`, `orb_map_close`, `orb_maps_gen` | "reads your location" |
| `sound` | Playing the app's own theme sounds | `orb_sound_play`, `orb_sound_stop`, `orb_sound_active`, `orb_stage_snd_ready`, `orb_stage_snd_play`, `orb_stage_snd_play_v`, `orb_stage_snd_stop`, `orb_stage_snd_active`, `orb_stage_snd_reanchor` | "plays sounds" |
| `power` | Asking the orb to stay awake, and waking a dimmed glass | `orb_power_request`, `orb_wake` | "can ask the orb to stay awake or sleep" |
| `sd_read` | Reserved: reading the app's own folder `/sd/apps/<slug>/` on the card | none in the current SDK | "reads files on the orb's card" |
| `themes` | Reserved: listing and installing themes | none in the current SDK | "uses your themes" |
| `ring` | Setting the OS ring around the rim | `orb_ring_set`, `orb_ring_clear` | "uses ring" (no entry in the table yet) |
| `press` | Claiming a lent double press | `orb_press_claim`, `orb_press_lent` | "uses press" (no entry in the table yet) |
| `photos` | Showing the card's photos, and albums | `orb_photo_*`, `orb_album_*` | "uses photos" (no entry in the table yet) |

The cap names above are the firmware's own table: `power`, `net`, `sd_read`, `themes`, `sound`,
`location`, `ring`, `press`, `photos` (`main/app/orb_app_manifest.c`).

What the refusals look like:

| Cap | The refusal |
|---|---|
| `net` | requests and `orb_net_info` and `orb_net_keep`: `ORB_ERR_NOT_ALLOWED`; `orb_net_header`: -1; `orb_net_read`: 0 |
| `location` | home and places: `ORB_ERR_NOT_ALLOWED`; maps: `ORB_MAP_ABSENT` (-1) |
| `sound` | a negative number (the negated `ORB_ERR_NOT_ALLOWED`) |
| `power` | `ORB_ERR_NOT_ALLOWED` |
| `ring` | `ORB_ERR_NOT_ALLOWED`, and the app's record is dropped |
| `press` | 0 |
| `photos` | `ORB_PHOTOS_DENIED` (-1), and the app's planes are dropped |

Ask for the fewest caps you can. The `sd_read` and `themes` caps are accepted in a manifest but
give a code app nothing to call, so do not declare them.

## 12. Logging

`orb_log(line)` writes one line on the OS console, prefixed with the app's slug. `orb_logf(fmt,
...)` is the printf-style helper from `orb_rt.c`, through a 160 byte line. Both are free. Use
whole numbers, because there is no float formatting. Log sparingly: it is a debugging aid, not a
feature.

| Call | Signature | Cap | Purpose |
|---|---|---|---|
| `orb_log` | `void orb_log(const char *line)` | free | One line on the console |
| `orb_logf` | `void orb_logf(const char *fmt, ...)` | free | printf-style `orb_log` |

## 13. Limits

| What | The limit |
|---|---|
| `orb_init` time | 1000 ms |
| Every other entry point, per call | 250 ms. Over it, the app traps. Two traps quarantine it |
| Fastest beat | `period_ms` in the manifest, at least 1000 |
| App memory | 64 KB (default) or 128 KB (`memory_kb`), fixed at build time |
| Wasm shadow stack | 8 KB. Avoid large locals and deep recursion |
| Native stack | a shared 64 KB, per call |
| Settings | at most 18; ids up to 15 characters; labels up to 23 bytes; help up to 480 bytes; text up to 31 characters; 2048 bytes in all |
| Slug | lowercase a to z, digits and `_`, at most 23 characters |
| Network | one request at a time; headers up to 255 bytes; request body up to 16 KB; response body up to 256 KB |
| JSON | an own buffer up to 16 KB; keys cut at 31 bytes, strings at 95 |
| Kept bodies | 24 slots, 768 KB in all, gone at uninstall and boot |
| Live layers | two, about 651 KB of PSRAM each |
| Photos | the plane pair is 868 KB; 16 albums |
| Ring | one on the glass, latest caller wins |
| Lent presses | 4 queued |
| Wake | 3 to 15 seconds, one a minute per app |
| Burst | clamped to 5000 ms |
| Publishing | every upload is checked for size and format limits by the site (GETTING-STARTED, "Review") |

## 14. What an app cannot do

- Read or write files, or touch the SD card (apart from parking its own kept bodies, and photos
  through the OS).
- Read another app's settings, theme, photos or data, or call another app.
- Open a socket, listen for connections, or reach anything but an HTTP or HTTPS URL, one request
  at a time.
- Read a secret setting. It can only name it as `cred` to the one host the manifest declared.
- Get a location other than the owner's home and three places, and never a live one.
- Record audio, play audio that is not in its own theme, or play during the owner's quiet hours.
- Use the hold. It is the OS's, always, and the app never sees it.
- See a double press, unless it holds the `press` claim and the press is on another app.
- Draw outside its own page, draw over the OS ring, or draw while off the glass.
- Draw non-ASCII text with the system fonts.
- Choose, install or change a theme. The owner picks it in the OS Themes menu.
- Run a thread, run past its time budget, or allocate beyond its fixed memory.
- Show a settings screen of its own. Settings are declared and the OS draws them.
- Raise an alert or pull the owner's attention except through the ring, a sound or a wake, and
  those only under their caps.
- Use a cap it did not declare. The OS refuses the call and the owner's status page records it.
- Keep anything after it is uninstalled. Uninstalling wipes its settings and secrets.
- Call a function that is not in `binds.json`. The build refuses it, and a module with an import
  the running OS does not bind is refused at install. Moving `sdk.txt` forward is how an app
  picks up new calls, and `os_min` in `app.json` names the oldest OS an app needs.
