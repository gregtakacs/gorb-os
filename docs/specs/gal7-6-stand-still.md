# gal7-6: the gallery stands still while a page is in use — one stamp at the doors, one window, one pair of answers

Step 6 of gal7, and the only step of the slice that touches both the OS's page server and its photo
service. Design: `docs/specs/gal7-design.md` §10 in full, §6's ABI and count lines, §8's checks 3, 5,
11 and 12. Base: `gal-int` plus gal7-1 through gal7-5. OS **v1.9.0**, unreleased. App **v1.9.0**,
unchanged. No manifest change, no new setting, no new user-facing state that is not the chip.

## 0. The ruling that binds this step, and the three refusals it runs into

Ruling 28: **while the orb's settings page or the gallery's own page is being served — activity within
a short recent window — the gallery stops: no slideshow advance and no new plane reads, the photo
already up stays up, and it resumes on its own when the page goes quiet.** The reason is in the
ruling: the pages load much slower while the gallery reads the card, and someone using a page is not
looking at the glass.

Three refusals, all standing, none of them loosened:

1. **No new route to the settings page's file.** `h_index` answers `settings.html` today and step 6
   adds nothing to that door. It stamps it (one line in `main/net/orb_net.c`), which means
   `tools/host_settings_page_test.py`'s `doors` lint is untouched and the page's own `call()` helper
   (which parses **JSON** and throws on anything else, `main/net/settings.html:170-181`) is never
   asked to read a status answer. `GET api/v1/status` is an **app** route, registered through
   `orb_page_routes_add("gallery", …)` like its four siblings, and `host_page_test.py`'s lint that
   refuses an app route that re-spells an OS one is untouched (the OS's route is exact
   `/api/v1/status`, `orb_net.c:8927`; the app's full URI is `/api/v1/apps/gallery/api/v1/status`).
2. **`orb_page_owner_ok` stays a true-returning seam**, in `main/page/orb_page.c:592` and in the fake
   every host suite compiles. Nothing in this step files an opinion about auth (`gal7-design §6.2`).
3. **The hub is not an orb.** The page server already answers `/orb/theme.css` to a hosted editor
   (`main/page/orb_page.c:454`, `:486`, `:637`), and a hub that leaves the gallery's pane mounted all
   afternoon must not stop the owner's slideshow. A request whose `Host` is one of the page server's
   own editor origins answers `204 No Content` and is **not stamped** (§6.3). The OS's
   `frame-ancestors 'none'` and the hub's own rewrite (step 5) are untouched.

## 1. Files owned

```
main/page/orb_page_activity.h       new: the stamp, the two answers, held, the window, the slots
main/page/orb_page_activity.c       new: six slots, one clock read, the min, the hot slot
main/page/orb_page.c                the stamp in orb_page_h_api, after the parse and the gate
main/page/orb_page_rules.h          ORB_PAGE_ACTIVITY_WINDOW 12000u — the number, in one file
main/net/orb_net.c                  the stamp in h_index (one line) and h_settings_gate's pass-through
main/gallery/orb_photo.h            orb_photo_page_hit's declaration (written as the stub in step 1)
main/gallery/orb_photo.c            the stub becomes a forward; orb_fx_gate's fifth argument;
                                    gal_gate_open and the hot-row's rule
main/gallery/orb_photos.c           orb_photos_page_ms/slug/id; the service's page branch
main/gallery/orb_photo_http.c       h_gal_status and its row; the one line in h_gal_state; the
                                    refusal at the head of the four readers that read the card
main/gallery/orb_photo_http.h       its first line: ten routes becomes eleven
apps/sdk/orb.h                      orb_photo_page and orb_photo_page_name, under the photos cap
apps/sdk/binds.json                 photo_page "i(ii)" and photo_page_name "i(si)", regenerated
main/app/orb_app_wasm.c             the two thunks and the two s_binds rows
main/CMakeLists.txt                 "page/orb_page_activity.c" after "page/orb_page_os.c" (line 144)
apps/gallery/gallery.h              gal_page_t, GAL_CHIP_PAGE, the priority line, the macros
apps/gallery/gallery.c              the fifth chip source, the held beat, the pause-blocks-page answer
apps/gallery/main.c                 the two reads in period(), the chip's fifth text
apps/gallery/page/gallery.js        the Stand by line, read from the state answer it already fetches
tools/orb-manager/pageproxy.go      data-held + pageMs on the pane's wrapper, and the dot's branch
tools/host_page_test.py             the refuses, the 204 arm, the window's tripwire, the seam's stub
tools/host_settings_page_test.py    the stamp's line, and the doors lint proved unchanged
tools/host_photo_test.py            fxgate's fifth argument, the hot-row's rule, the requeue
tools/host_photos_test.py           the service's page branch, the binds count, the two new rows
tools/host_photo_http_test.py       status's nine rows, the four refusals, the one-line state diff
tools/host_gallery_test.py          the chip's fifth source and the held beat (the 0.x block)
docs/gallery-plan.md                §2.6's one api/v1/status row, §2.7's standing-still paragraph
tools/orb-manager/pageproxy_test.go the attribute, the two arms, the window's number
```

`main/CMakeLists.txt` is the list the new file joins — the sources are spelled there, not globbed
(`page/orb_page.c` at `:143`, `page/orb_page_os.c` at `:144`), which is why a file left out of it
fails `make check-sandbox`'s firmware leg and nothing else. It is the slice's **one file-adding
event**. Nothing else in `main/` moves.
No `apps/*/app.json`, no `version.txt` (design §6.1), no `main/page/orb_page_rules.c` (the generated
`orb-page.js` text is step 5's subject and unchanged here).

## 2. Where the signal comes from

Two doors see every page read in the building, and only two:

| door | what it serves | stamped |
|---|---|---|
| `h_index` (`orb_net.c:5749`, registered `:8904`) | the settings document itself, and the provisioning page | the **document** request only, not the `/api/v1/*` fetches the document then makes — they are the same tab and one stamp per document is enough to cover them all, which is what makes the rule cheap enough to be true |
| `orb_page_h_api` (`orb_page.c:584`) | every app page route: the gallery's list, preview, cropjpg, orig, add, crop, delete, delete-all, state, settings, thumb | each one, after the parse and the gate |
| `orb_page_h_page` (`orb_page.c:637`) | the page **members** — `index.html`, `gallery.js`, the editor's `page.html` | **not** stamped, and the reason is the second reading of "while a page is being served": the ruling's *being served* is the one that costs the card, which is a handler reading a file off it. A tokened member fetch touches no card at all. |

Stamping happens **after** `orb_page_parse_api` and **after** `orb_page_gate` answer, and before the
handler runs (`orb_page.c:607-614` is the seam, one line deep): a probe that guesses token
directories would otherwise hold the gallery still forever, which is a denial of service written by
the fix. `orb_page_owner_ok` still answers at `:592`, unchanged, and a request that reaches the stamp
is one the gate let by.

**No `User-Agent` sniffing.** The hub's device client sets exactly one header today
(`internal/orbnet/client.go:363`, `Content-Type`, on a POST), and `main/` mints no request to itself,
so any "is this the hub" rule built on a header would be a rule about browsers' behaviour rather than
the hub's code. The `Host` arm in §6.3 is a fact about the request line, and the refuse test that
proves it is worth more than the code.

**`h_sd_preview` is not stamped.** The theme page's preview reads the card through an OS route
(`orb_net.c:8993`), and ruling 28's list is the settings page and the gallery's page. The same one
line could cover it and it is **not** written: the theme page's preview reads are one file per click
and the gallery's grid read is forty-eight in a pageful, which is why the grid got a ruling and the
preview did not. Recorded here so the next reader knows the line was drawn and not missed — and
`gal7-design` §12.5 lists it as an amendment to the ruling's text, not a decision.

## 3. The seam: one name, declared in the gallery, written by the page server

`main/gallery/orb_photo.h` declares the seam and nothing else knows it exists:

```c
/* Ruling 28, stamped by the httpd task at the two page doors (orb_page.c's h_api, orb_net.c's
 * h_index). The body lives in main/page/orb_page_activity.c; the declaration lives here because
 * the answer belongs to the gallery and the caller is the page server — the same arrangement as
 * orb_page_os.h, read backwards. NULL slug is the settings page's own document. Never takes a
 * lock, never touches the card, never waits: one clock read and one 32-bit store. */
void orb_photo_page_hit(const char *slug);
```

Step 1 writes the no-op body (`void orb_photo_page_hit(const char *slug) { (void) slug; }`) beside
`orb_photo_start()`, so its tree links, its suites pass and its gate answers quiet forever — the
stub is what makes five steps and this one independently verifiable. This step **moves** that body
into `orb_page_activity.c` and leaves the declaration exactly where it is, which is the only reason
step 1 owns `orb_photo.h` and step 6 owns `orb_photo.c`'s forward.

The two answers the gallery's own callers read are a pair, and one struct's worth of state:

```c
/* orb_photo.h — what the app is allowed to know. ORB_PHOTO_PAGE_QUIET is INT32_MAX. */
int32_t orb_photo_page(int32_t *out_id, int32_t *out_ms);      /* ORB_OK, or ORB_PHOTOS_DENIED */
int32_t orb_photo_page_name(char *out, int32_t cap);           /* bytes, or ORB_ERR_INVALID_SIZE */
```

`out_id` is the hot photo's index **in the served list** — the same numbering `orb_photo_count` and
`orb_photo_ready_row` use, so an app that already knows which photo is on the glass can compare
without building a path — or `-1` when nothing is hot. `out_ms` is the age in ms,
`ORB_PHOTO_PAGE_QUIET` when quiet. `orb_photo_page_name` answers the name to *display*: the bare file
name for a root photo, `<folder>/<name>` for a folder's, cut to `cap - 3` with `..` on the end when it
does not fit (the album chip's own rule, so the two chips cut alike). The OS never prepends
"Gallery" (ruling 25, and `gal7-2` §2's empty name for album 0): the root's photo *is* its file name.

Both refuse with `ORB_PHOTOS_DENIED` through the existing `PHOTO_GATE` (`orb_app_wasm.c`), which is
the answer an app already handles for the six photo imports it calls today. No new status code is
minted anywhere in this step, and `binds.json` grows two rows and no schema.

**The hot row's rule**, in one order, in `orb_photos.c` where the queue already lives:

1. the row an in-flight or pending **plane read** is for — `gal_job`'s `GAL_JOB_PLANE` slot's row,
   the one the worker is about to touch (this is what the ruling is *about*: the card read the page is
   waiting behind);
2. else the row at the head of the **pending conversion** queue, if any — a conversion is a read of a
   photo the page may be listing;
3. else the **first READY row of the selected album in list order** — the photo the page's grid will
   ask for first, and the one its table is standing in;
4. else nothing hot: `-1`. And a hot slot that names the **settings page** (NULL slug) answers `-1`
   too unless (1) or (2) holds — someone renaming the orb on the settings page is not standing in a
   photograph, and the chip must not claim it is.

The rule is a pure function of three things the worker already holds, and the suite drives all four
arms plus the settings-page arm directly.

## 4. The table, the window, and the answers

`main/page/orb_page_activity.h`, in the page server's voice:

```c
#define ORB_PAGE_ACTIVITY_SLOTS 6u   /* slot 0 is the settings page; 1..5 are app slugs, by age */

/* Stamp one page door. slug is the app's, or NULL for the settings document. */
void orb_page_activity_hit(const char *slug);

/* The youngest age over all six slots, or ORB_PAGE_ACTIVITY_QUIET (INT32_MAX) when none has ever
 * been stamped. One clock read, six compares, no lock: the slot's age is one volatile u32. */
int32_t orb_page_activity_ms(void);

/* The hottest slot's slug into out ("" for the settings page), false when quiet. Diagnosis and
 * the chip's root-vs-folder decision — never a rule on its own. */
bool orb_page_activity_hot(char *out, int32_t cap);

static inline bool orb_page_activity_held(void)
{ return orb_page_activity_ms() < (int32_t)ORB_PAGE_ACTIVITY_WINDOW; }
```

`ORB_PAGE_ACTIVITY_WINDOW` is **12000 µs expressed in ms** and lives in
`main/page/orb_page_rules.h`, beside `ORB_PAGE_PIECE` and `ORB_PAGE_REST_MAX`, because it is a page
bound and the pane's JS, the hub's Go and the OS's C all have to agree on it: three tripwires read
the literal out of that header and refuse anyone else's copy (`host_page_test.py`,
`host_gallery_test.py`, `pageproxy_test.go`). It is not a setting: it is the definition of "recent".

Why 12 s, and not 5 or 20 (Owner question 6): the slow thing is the gallery page's **first** read —
`GET list` walks the served index and the crop table, and the grid then fetches forty-eight
thumbnails behind it, which on Gold's measured SPI throughput is a few seconds and on a card with
2000 photos is longer. The page's own reload beat is `busy ? 3000 : 15000`
(`apps/gallery/page/gallery.js:750`) and the hub's discovery upkeep is `45 s`
(`tools/orb-manager/discover.go:76`), so 12 s is **under one page reload** — a tab left open on the
gallery does not hold the glass still forever, it yields between reloads and the slideshow moves
again — and **over one page's first paint**, which is when the owner is actually waiting. 5 s would
stop before the page is done loading; 20 s would let an idle tab own the gallery for two-thirds of
every minute. The number is a `#define` and a tripwire, so an owner who disagrees changes one line.

The table's cost, and the point of the slots: 6 × (one `volatile int32_t` age + one 8-byte slug tag)
= **96 B in PSRAM**, stamped from the httpd task and read from the gallery worker task and the app's
own poll. The `hit` path is one `esp_timer_get_time()` and one store, so the settings page and every
page route pay **0.3 µs** — a request that already costs milliseconds of network. Five app slots is
enough for the eight installed rows an orb can hold because two apps' pages being hot at once is the
rare case and the eviction is by age, not by hash: a stale slot's age simply stops counting.
`host_page_test.py` drives all six slots and the eviction, and a slot that never expires is one of
its mutants.

## 5. The four things that stop, and the one thing that does not

The ruling's two halves are one rule with two consequences and one apparent third that turns out to be
the same thing:

1. **No new plane reads** (`orb_photos.c` + `orb_photo.c`'s gate). `orb_photo_show`,
   `orb_photo_glance` and `orb_photo_swap` answer `ORB_PHOTOS_DENIED` while held — refused at the
   top of the service, in front of the queue, so no `GAL_JOB_PLANE` is ever posted and the worker's
   queue stays empty. The photo **already on the glass stays there**, untouched, and the pair stays
   wherever it was (a half-swap finishes first, gal7-1's `trans_finish()` rule — the hold must never
   strand a plane in the middle). The glance's deferred sharp read (`settle_idx`) is **dropped**, not
   held: a peek already on the glass stays there until the next real read.
2. **No slideshow advance** (`apps/gallery/gallery.c`). The beat is **held, not disarmed**: the
   deadline keeps its arithmetic, the deck does not advance, and the pass that the deadline would have
   caused is asked for when the window lapses. That is the difference between "resumes on its own"
   and "waits for an owner": an app that disarms and re-arms comes back at the *next* interval, so a
   card that was hot for twelve seconds costs the slideshow up to a whole minute of beats; the held
   beat fires inside one `period()` of the lapse (`gal7-3-gallery-app.md` §8's row).
3. **No new conversion, no new walk** (`orb_photo.c`'s pass gate). `orb_fx_gate`'s fifth argument is
   the activity age and its body grows one term — `page_ms < ORB_PAGE_ACTIVITY_WINDOW` closes it — and
   `gal_gate_open` (`orb_photo.c:2357-2374`) passes `orb_page_activity_ms()` into it. The refusal rides
   the worker's **existing** `!passed` branch (`orb_photo.c:2340-2351`): the job goes back on the queue
   and the task parks 3 s, so nothing is lost and no second wait mechanism exists. It is the same
   shape the USB window already uses, which is the reason this half of the ruling is three lines.
4. **A turn while hot is remembered, not refused in silence.** The app's knob path moves its pending
   index and emits **no** show, so the glass does not lie about what it is holding; the chip shows the
   hot photo's name, which is the sentence that explains the missing move; and when the window lapses
   the held beat shows the pending photo. The alternative — the pill's numbers moving while the photo
   stays — is the one state where the app disagrees with the glass, and ruling 19's whole habit is
   that the glass is the truth. `TURN > PAGE` in the priority keeps the numbers visible for the turn
   that is *owed*; the name says why it has not landed.

**What does not stop: deletion.** `POST delete` and `POST delete-all` stay available while held, and
the reason is safety over literalness: `h_gal_delete` already calls `orb_photo_quiesce()` and answers
503 itself while a conversion holds that photo (`orb_photo_http.c:897-915` is the same shape for
`delete-all`), so the card's one writer is already arbitrated. The alternative reading of the ruling —
no card access at all while a page is up — would strand an owner who wants a photo gone, and would be
a *second* refusal in front of the refusal the route already gives. `gal7-design` §12.5 lists the
sentence as an amendment to the ruling's text, and §9's row 33 is the test that deletes while hot.

### 5.5 The chip, the fifth source

One chip, the same label, no new widget (ruling 23, `docs/app-design-rules.md`: a label, not a
control), and the priority becomes `TURN > PAGE > ALBUM > PLAYING > PAUSED`:

- **shown** while `page.id >= 0` and `page.ms < window` and the app's view is on the glass;
- **text**: `orb_photo_page_name`'s answer, cut by the chip's existing 21-character rule with `..`;
- **window**: standing, not timed — like `paused`, it goes when the thing it reports goes;
- **hidden** by: the view leaving the glass (the app's existing hide), `orb_photos_hide()` (the
  service's door, which step 1 already teaches to clear the swap's state — the same two lines clear
  the chip's two fields, and this is the **second** consumer of that rule, which is the argument that
  the rule is right), no card, and a photo being shown by a manual turn;
- **never** shown for a settings-page hit with nothing in flight: the answer is `id == -1` and the
  chip follows the answer, not a guess (`orb_photos.c`'s job, §3's arm 4).

`GAL_CHIP_PAGE`'s copy lives in `gallery.c` beside the other four words because it is a *name from the
card*, not a word the app invents: the app never formats a path (gal7-3 §8's row).

### 5.6 `ORB_PHOTOS_DENIED`, reused

`orb_photo_show`'s refusal while held answers the code the app already handles for the cap —
`ORB_PHOTOS_DENIED` — rather than a new one, and that is a decision with a cost worth stating: a
stranger's app cannot tell "no photos cap" from "the page is busy". It is chosen because a new status
code is an ABI event (design §6.1), and because the *gallery* app — the only app with a slideshow and
the only one this ruling is for — has a better source: `orb_photo_page`'s pair, which says exactly
which photo and how recent. The refusal code is the door's answer; the pair is the reason's answer.

### 5.7 A press while hot

A press while held **pauses; it never resumes**. Writing `paused=0` over a hot page would be a control
that does nothing visible, which is the failure ruling 23 exists to close; the press writes `1` and
the chip says `paused`, and the resume is the next press after the page goes quiet. A press that finds
the app already paused and the page hot answers `ORB_PHOTOS_DENIED` and changes nothing — the app's
own state is already the honest one. The hold does **not** write `paused`: the setting is the owner's
decision and survives a reboot; the hold is neither (design §10.5).

## 6. The routes: one new, four refusals, and the order everything happens in

`GET api/v1/status` is `s_routes`' eleventh row (step 4 took the eight to ten; this one and step 7's take it to twelve — the table's
order is registration order and the suite reads the table, never a typed count):

```json
{"held":true,"ms":1420,"photo":"2019 Road Trip/IMG_1.jpg","album":1,"window_ms":12000,"slots":6}
```

`held` is `orb_page_activity_held()`; `ms` is the age or `INT32_MAX`; `photo` is the name
`orb_photo_page_name` answers for the hot row (`""` when nothing is hot); `album` is the selected
album's index, so a stranger can tell the root's bare name from a folder's qualified one without
guessing; `window_ms` and `slots` are the two compiled numbers, spelled so a page or a hub can be
built against an orb whose build it cannot see. Content type `application/json`, `Cache-Control:
no-store`, `Vary: Origin` on the null-Origin leg — the four siblings' headers, no new ones.

The order inside the handler, and it is the order the suite pins row by row:

1. `gal_http_allowed(req)` — the `Origin`/`X-Orb-Page` door this file has always had, first;
2. **the stamp** (already done by `orb_page_h_api` before this handler runs — listed here because a
   refusal after the stamp is still activity, and a refused burst is a real burst);
3. `gal_card_gate(req)` — **not** called: `status` reads the index in RAM and the activity table,
   never the card, which is why it can answer while the gallery stands still. `gal_serve_cached`'s
   four siblings keep their gate, and §9's row 29 is the witness that this route has none;
4. the answer.

Four refusals, all unchanged and all tested, because the temptation in a step like this is to make the
gate *help*:

| input | answer | why |
|---|---|---|
| a request with a real `Origin` (not `null`) | 403, the page server's own body, from `orb_page_h_api` before the handler | step 4's row, restated for the new route |
| no token, a wrong token, a token from a previous boot | the gate's 403 in its existing words | the gate is not this step's business and does not move |
| `Host: <slug>.localhost:<port+1>` — a hosted document on the **hub's** editor origin, dialled by the hub itself (step 5's `X-Orb-Page` rides it) | **`204 No Content`, and no stamp** | the hub is not an orb. Ruling 27 makes the hub reach the *same data*, not become a person watching a glass; an always-mounted pane would otherwise hold the gallery still indefinitely. The 204 also answers *before* the token check, so the door cannot be probed for a token it will not honour. |
| a pre-`H` request (the OS's own `OPTIONS` 405, and any URI that fails `orb_page_parse_api`) | the existing 405/404, unchanged, and no stamp | §2's rule in one line: only a *parsed, gated* page read is activity |

`h_index`'s stamp is one statement at the top of the handler (`orb_net.c:5749`), before the boot-state
branch — the provisioning page is also a page someone is using, and a cardless boot has no gallery to
hold still anyway. `h_settings_gate`'s Origin rule (`orb_net.c:5863`) is untouched: the settings page
keeps its **exact-URI** rule (`orb_net.c:9006`'s comment is the reason) and the new app route is not
in its list and does not need to be, because `orb_page_h_api` already answers the Origin question for
every app route.

### 6.5 The page's one word

`GET state` grows `held` (one statement in `h_gal_state` — the phone's panel needs no new route and no
new fetch), and `gallery.js` prints `Stand by` in the status line §3's panel already owns whenever
`held` is true, the same place that says `not running` for a `-1` `next_in_ms`. Nothing else on the
panel changes, and no control is disabled: a page whose buttons went grey over a hot gallery would be
a page that cannot be used *because* the gallery stopped for it. A 404 on `state` (an orb older than
step 4) leaves the line empty, which is already the panel's fallback.

## 7. The hub's pane: two lines, and no new surface

`tools/orb-manager/pageproxy.go` is owned by step 5 and by this step. Step 5 mounts the frame; step 6
adds, to the bytes the hub generates for the pane:

- `data-held="0|1"` on the wrapper, and
- the age in ms as `data-page-ms="…"`, both taken from the **document fetch the hub already makes**
  (it dials the orb to get `index.html`; it reads the two fields off the same answer's companion
  `GET api/v1/status` call it makes once per pane refresh — one request, on the existing refresh
  beat, no new loop).

and to the pane's JS: the live dot goes amber with the tooltip "the gallery is standing still for a
page" while `data-held == "1"`, grey otherwise. The hub never computes the window itself — the OS's
`held` is the answer and `12000` is a display detail the pane reads from `window_ms` if it shows the
age at all (`pageproxy.go:767`'s neighbour `device_contract_test.go:502-506` refusal is untouched:
none of this is a control-port route, and `editorGate`'s count does not move).

This is the smallest shape that serves ruling 28's reason — someone using a *page* should be able to
see the glass will not move — without the hub holding a second copy of an orb's state (the memory's
`gorb-os-atomic-apps-and-hub-tables`: a hub fact must be the device's fact, restated, not a new one).
## 8. The import count, in one ladder

`apps/sdk/binds.json` is generated from `main/app/orb_app_wasm.c`'s `s_binds` by `orbsdk.py
firmware_binds` (`apps/sdk/orbsdk.py:275-281`), so the C table is written first and the JSON is its
shadow; `make check-apps` prints the count. The slice's ladder:

| after | + | total | names |
|---|---|---|---|
| gal7-1 | 1 | 108 | `photo_swap` `i(iii)` |
| gal7-2 | 4 | 112 | `album_count` `i()`, `album_name` `i(isi)`, `album_photos` `i(i)`, `album_select` `i(i)` |
| **gal7-6** | **2** | **114** | `photo_page` `i(ii)`, `photo_page_name` `i(ii)` |
| gal7-7, gal7-8 | 0 | 114 | the thumbnail route is a page route, not a bind (design §11.6) |

Both new thunks are the six-line `PHOTO_GATE` shape their six siblings use; `photo_page`'s two out
params go through `m3ApiGetArgMem` exactly as `orb_time_ms`'s do (`main/app/orb_app_wasm.c:588-589`),
and `photo_page_name`'s buffer is the pattern `orb_cfg_get_str` already uses (`:618`, `:657`): an app
pointer is an offset into the app's own memory and a string written without that check is a write into
whatever the offset named.

## 9. Tests

Five suites, because the ruling reaches from a route door to the slideshow's clock, and each one is
driven the way that file is already driven — no new fixture mechanism anywhere, and the whole point of
the split is that the policy is a pure function of two numbers the host can write by hand.

**`tools/host_page_test.py`** (compiles `orb_page.c` verbatim against the faked `orb_page_os.h`):
the refuses (a real Origin, no token, a wrong token, a token from a previous boot, an `OPTIONS` with a
stray header in the list) each prove **no stamp** by asserting the fake's `activity` counter did not
move; a stamped burst then a lapsed clock proves the window; the `Host: gallery.localhost:8802` arm
answers 204, no stamp, and is refused **before** the token check (the counter proves it, and so does
the status); `h_index`'s document stamps and its `/api/v1/*` siblings do not; `orb_page_h_page`'s
tokened member fetches do not; and the tripwire reads `ORB_PAGE_ACTIVITY_WINDOW 12000u` and
`ORB_PAGE_ACTIVITY_SLOTS 6u` out of `orb_page_rules.h` and fails a second definition of either number
anywhere in `main/`.

**`tools/host_photo_test.py`** (`orb_fx_gate`'s seam, the `fxgate` command at `:3600`): five new rows,
of which **34-36** are the ruling's —

- 34 · `fxgate 1 0 0 99999 11999` → open; `… 12000` → closed. **The boundary is a refusal at exactly
  the window**, and `13000` open again: three arms, one `#define`, and an off-by-one cannot hide;
- 35 · a refused pass leaves the row **PENDING** and re-queues the job (`gal_rejob_one`'s existing
  path) — the mutant that "optimises" the refusal by dropping the job dies here;
- 36 · `page_ms == INT32_MAX` (never stamped, the fresh-boot state) answers open: a build that
  mistakes "no page has ever been served" for "a page is being served" produces an orb whose gallery
  never moves, and that is the most expensive bug this step could ship.
- plus the hot-row's rule, four arms: a pending plane read's row wins, then the pending conversion's,
  then the selected album's first READY row, then `-1`; and the settings-page slot answers `-1` in the
  fourth arm but not in the first two.

**`tools/host_photos_test.py`**: the service's page branch — while held, `show`/`glance`/`swap` answer
`ORB_PHOTOS_DENIED` with the **pair unchanged** (a refused swap must not consume the second plane: the
existing `D` dump's `pair` and `plane` fields are the witness, so no new reporting mechanism is
invented) and the queue's depth does not grow; a glance's `settle_idx` is dropped and the `D` line's
`s` marker says so; and the binds surface line prints **114** with the two new rows in `s_binds`.

**`tools/host_gallery_test.py`** (the pure core, driven by scripted answers — the `0.x` block):

| # | scenario | the check |
|---|---|---|
| 0.1 | hot, the hot photo is not on the glass | no show is emitted; the chip is `GAL_CHIP_PAGE` with the name standing |
| 0.2 | hot at 40 periods, then quiet | one show, at the lapse; the chip is gone; **nothing latched** — the same two numbers replayed give the same act |
| 0.3 | hot, and the hot photo **is** the one on the glass | still held: no advance is a card read waiting behind the page |
| 0.4 | held for three intervals | the queue never grows past one pending photo — at most one decode after the lapse |
| 0.5 | a knob notch while hot | the pending index moves, **no** show, the chip is PAGE, and the pill's numbers appear when the turn's window is the reason; the photo lands at the lapse |
| 0.6 | the lapse | lands within one period, **not** one interval (the anti-mutant for the "disarm and re-arm" reading) |
| 0.7 | a press while hot, while playing | `paused=1` is written, the chip says `paused`, the answer is `ORB_PHOTOS_DENIED`, and the deck did not move |
| 0.8 | a press while hot, while already paused | no write at all, `ORB_PHOTOS_DENIED`, the chip still PAGE |
| 0.9 | a press while quiet and paused | resumes, as step 3 already tests — this row is here to prove the hold is not a general press-blocker |
| 0.10 | a pause write while quiet, then the page goes hot | the chip is `paused` (PAUSED beats nothing but itself here: PAGE is outranked by the turn only, and a *paused* slideshow has no beat to hold — the act carries no show either way, so the two are indistinguishable on the glass, which is the point) |
| 0.11 | the chip's text | album 1: `2019 Road Trip/IMG_1.jpg`, cut at 21 chars with `..` when longer; album 0: `IMG_1.jpg` — **never** `Gallery/IMG_1.jpg`, which is ruling 25's assignment of the word |
| 0.12 | view leaves the glass, and the no-card face | the chip is hidden by both, and `orb_photos_hide`'s existing two lines are what clear it (no new clear-path exists to forget) |
| 0.13 | `orb_suspend` then resume | the first period back re-derives from the answers, not from the clock before the suspend |

**`tools/host_photo_http_test.py`** (parts 2 and 5, the fixture with the scripted index and the
recording `cfg_set`): **29** `GET status` answers `held` and `photo` without the card (the card fake
answers *nothing at all*, so an accidental gate is caught as a hang and a refusal); **30** the four
refusals including the hub's `Host` arm, with the stamp counter's witness; **31** `list`/`preview`/
`cropjpg`/`orig` refused with `ORB_PHOTOS_DENIED`'s words while hot — the four readers that read the
card, and the 503 body says why; **32** the two writers (`add`, `crop`) **unchanged**: they keep
`orb_sd_write_begin`'s refusal and their existing answers; **33** `POST delete` while hot: it goes
through, and it is the only row in this file that *stamps* without being held-affected (the ruling's
"no new plane reads" is about planes, and a delete is the one thing an owner must be able to do).
**34** the `D` dump line carries the activity stamp count, so refusals are counted and not hoped for.
**35** `state`'s `held` field, and the diff against step 4's expected answer is **one key**.

**`tools/orb-manager/pageproxy_test.go`**: the two attributes are present and match a stubbed status
answer; `held` absent (a pre-gal7 orb, no `status` route — the stub answers 404) renders the dot grey
and says nothing; the number `12000` appears in exactly one Go file and it is read from the answer,
never typed (the tripwire is the same shape as the CSP's).

`--mutations`: every row above names the mutant that must bite — the stamp before the gate (the probe
row), the stamp on a member fetch (the §2 row), the disarm-instead-of-hold reading (0.6), the latch
(0.2), the press that resumes over a hot page (0.7), the `Gallery/` prefix (0.11), the `state`-route
card gate (29), and the `page_ms` sign bug that reads `INT32_MAX` as hot (36).

## 10. Files, the build, and what it costs

One new file in the build: `main/CMakeLists.txt` gains `"page/orb_page_activity.c"` after
`"page/orb_page_os.c"` (`:144`). Forgetting that line is caught by `make check-sandbox`'s firmware leg
(the `check-sandbox` comment says so in the Makefile's own words), and the new-file lint
(`host_page_test.py`) refuses any `.c` under `main/` that is neither listed nor a header, which is what
catches it on a host where `IDF_PATH` is absent.

Memory, in the ruling-13 idiom the plan's §2.7 asks for: **96 B of PSRAM** for the table, no new task,
no new `lv_timer`, no new `esp_timer`, no new queue, no new NVS key, no new socket, no new
`_Static_assert` about the card's format. The stamp costs one clock read and one store; the read path
costs one clock read and six compares; the app costs two imports per period while its view is live and
**one** when it is not (the name is read only while hot). Every refusal happens in front of the
worker's queue, so the queue's depth is the witness that the hold is not a backlog.

The **cliff** this step must not fall off is the one the plan names: an orb that stops its gallery
whenever *anything* is served would stop it during the hub's upkeep sweep and during a phone's polling
status page, and the owner would experience the slideshow as broken. The three defences are one door
not stamped (`orb_page_h_page`, §2), one slot not stamped (the `/api/v1/*` fetches behind the settings
document), and one client refused outright (the hub's own dial, §6's 204 arm). §9's rows are written so
that each defence has a test that fails if the arm is removed.

## 11. Gate checks a reviewer can run

```bash
make check-sandbox                                             # the slice's gate, always
python3 tools/host_page_test.py --mutations                    # every mutant caught, no MISSED
git diff --stat gal7-5..HEAD -- main/page/                     # two files + two lines, and nothing else
grep -n "activity_hit" main/page/orb_page.c main/net/orb_net.c # exactly two call sites
grep -n "orb_photo_page_hit" main/gallery/orb_photo.h main/page/orb_page_activity.c
                                                               # the declaration and its body, and no third
grep -n "page_touch" -r main/ apps/ tools/                     # nothing: the round-2 name is gone
grep -rn "ORB_PAGE_ACTIVITY_WINDOW" main/ tools/ | wc -l        # 1 in main/, plus the tripwires
git diff gal7-5..HEAD -- apps/gallery/app.json                 # empty: no setting for a state
git diff gal7-5..HEAD -- '**/version.txt'                      # empty: design §6.1
```

and `gal7-design` §8's checks 3 (the route and owner lints unchanged), 5 (the gate, the token and the
CSP byte-for-byte), 11 (the `held` chain) and 12 (the hub is not an orb) re-run on this tree.

## 12. Ship

One commit on `gal7`: `gal7-6: the gallery stands still while a page is in use — one stamp, one
window, one pair of answers (ruling 28)`. `os_min` and both `version.txt` files unchanged (design
§6.1); `docs/gallery-plan.md` §2.6 gains the one `api/v1/status` row and §2.7 the one `held` row, in
this commit, because the plan's route table is the page's contract and this step changes it.
