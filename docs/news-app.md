# News: a feed reader on the orb

Status: **v1 built 2026-11-28** on `feat/news-app`, tested off the device (host suite and the
module run under node with a fake orb); the hardware bench is still to come (§10).

## 0. The owner's rules (greg, 2026-11-27)

1. **The orb does everything itself.** Each orb reads the publishers' public RSS or Atom feeds
   directly over HTTPS. No Orb Studio server is involved: no proxy, no cache, no aggregation, no
   site setting. The app keeps its own settings.
2. **No new OS capability** unless truly unavoidable. v1 uses only what the SDK offers (§9).
3. The app may carry its own fonts and art, within its memory.
4. **A feed reader, not an aggregator:** every story names its publisher, stories are not
   rewritten beyond fitting their text to the glass, and feeds are read politely.

## 1. What it is

`apps/news` (slug `news`, title News, cap `net` only) is a shelf app beside the clock and
flights. The owner picks publishers and topics from a built-in catalogue; the orb reads every
matching feed in turn and shows the newest stories first: a headline, then
`BBC, 12 min ago`. A press opens the story's summary; turning there moves to the next or previous story's summary, and a press returns to the list. Zion's old
Orb (Ziplock78/orb-os, read for behaviour only, none of its code used) showed the same thing
through his server; here the orb asks the publishers itself.

| File | What |
|---|---|
| `catalog.h` | the built-in feeds (§2) |
| `feed.c` | the streaming RSS / Atom scanner (§3) |
| `text.c` | UTF-8 folded to ASCII, words fitted to the round glass, ages (§4) |
| `engine.c` | the fetch scheduler and the story pool (§5) |
| `layout.c` | where each word stands, for the app's face and a theme's (§6) |
| `editor/` | the theme editor: its words, templates, depth table, bake and preview (§7) |
| `art/make_art.py` | the editor's art and DejaVu cut to ASCII (§7) |
| `main.c` | the SDK glue: settings, the dial, drawing |
| `words.h` | every word on the glass |
| `faces.h` | the system faces' widths (LVGL's Montserrat 14, 18, 28) |

## 2. The feeds, measured

Every URL in Zion's catalogue (`zion-orb-studio app/src/server.ts`, read-only) was fetched
once from a home connection on **2026-11-28 02:40 UTC**: `curl -m 20`, one request per feed,
a user agent naming the project, no `Accept-Encoding` (the orb's client sends none, so the
sizes are what the orb would download). Three more requests sent a feed's ETag back to see
which answer 304, and two more measured the Guardian's other top-stories feeds. No feed body
is kept in the repo: the fixtures in `tests/fixtures/news/` are hand-made imitations of each
publisher's structure.

| Topic | Publisher | URL (https://) | KB | Fits | Items | Title med/max | Summary med/max | ETag | Last-Mod | Cache-Control |
|---|---|---|---:|---|---:|---|---|---|---|---|
| general | BBC | `feeds.bbci.co.uk/news/rss.xml` | 24 | yes | 32 | 70 / 110 | 107 / 142 | - | - | public, max-age=4 |
| general | Guardian | `www.theguardian.com/international/rss` | 358 | **no** | 109 | 81 / 156 | 664 / 1983 | yes | - | max-age=60 |
| general | NPR | `feeds.npr.org/1001/rss.xml` | 14 | yes | 10 | 75 / 92 | 195 / 244 | - | - | max-age=250 |
| general | CBC | `www.cbc.ca/webfeed/rss/rss-topstories` | 24 | yes | 20 | 84 / 109 | 199 / 357 | - | - | public, max-age=120 |
| general | ABC AU | `www.abc.net.au/news/feed/51120/rss.xml` | 84 | yes | 25 | 66 / 79 | 150 / 215 | yes | - | public, max-age=31 |
| world | BBC | `feeds.bbci.co.uk/news/world/rss.xml` | 17 | yes | 22 | 73 / 110 | 123 / 159 | - | - | public, max-age=2 |
| world | Guardian | `www.theguardian.com/world/rss` | 145 | yes | 45 | 82 / 114 | 616 / 1102 | yes | - | max-age=60 |
| world | NPR | `feeds.npr.org/1004/rss.xml` | 14 | yes | 10 | 83 / 86 | 178 / 198 | - | - | max-age=155 |
| world | CBC | `www.cbc.ca/webfeed/rss/rss-world` | 27 | yes | 20 | 83 / 95 | 225 / 357 | - | - | public, max-age=120 |
| sports | BBC | `feeds.bbci.co.uk/sport/rss.xml` | 50 | yes | 64 | 56 / 82 | 142 / 246 | - | - | public, max-age=3 |
| sports | Guardian | `www.theguardian.com/uk/sport/rss` | 162 | yes | 49 | 78 / 116 | 768 / 2396 | yes | - | max-age=60 |
| sports | NPR | `feeds.npr.org/1055/rss.xml` | 12 | yes | 10 | 70 / 89 | 182 / 206 | - | - | max-age=595 |
| sports | CBC | `www.cbc.ca/webfeed/rss/rss-sports` | 26 | yes | 20 | 82 / 98 | 202 / 294 | - | - | public, max-age=120 |
| sports | ABC AU | `www.abc.net.au/news/feed/45924/rss.xml` | 83 | yes | 25 | 60 / 79 | 159 / 212 | yes | - | public, max-age=11 |
| science | BBC | `feeds.bbci.co.uk/news/science_and_environment/rss.xml` | 30 | yes | 42 | 65 / 89 | 102 / 156 | - | - | public, max-age=5 |
| science | Guardian | `www.theguardian.com/science/rss` | 90 | yes | 29 | 79 / 138 | 569 / 1300 | yes | - | max-age=60 |
| science | NPR | `feeds.npr.org/1007/rss.xml` | 13 | yes | 10 | 77 / 89 | 178 / 193 | - | - | max-age=214 |
| tech | BBC | `feeds.bbci.co.uk/news/technology/rss.xml` | 15 | yes | 21 | 52 / 83 | 88 / 132 | - | - | public, max-age=4 |
| tech | Guardian | `www.theguardian.com/uk/technology/rss` | 109 | yes | 32 | 80 / 113 | 674 / 1772 | yes | - | max-age=60 |
| tech | NPR | `feeds.npr.org/1019/rss.xml` | 14 | yes | 10 | 60 / 99 | 188 / 214 | - | - | max-age=204 |
| tech (and science) | CBC | `www.cbc.ca/webfeed/rss/rss-technology` | 23 | yes | 19 | 77 / 102 | 193 / 278 | - | - | public, max-age=120 |
| business | BBC | `feeds.bbci.co.uk/news/business/rss.xml` | 38 | yes | 53 | 52 / 91 | 96 / 152 | - | - | public, max-age=2 |
| business | Guardian | `www.theguardian.com/uk/business/rss` | 141 | yes | 40 | 80 / 129 | 610 / 1448 | yes | - | max-age=60 |
| business | NPR | `feeds.npr.org/1006/rss.xml` | 13 | yes | 10 | 61 / 74 | 165 / 201 | - | - | max-age=522 |
| business | CBC | `www.cbc.ca/webfeed/rss/rss-business` | 25 | yes | 20 | 84 / 108 | 208 / 401 | - | - | public, max-age=120 |
| space | NASA | `www.nasa.gov/news-release/feed/` | 187 | yes | 10 | 46 / 69 | 355 / 423 | yes | yes | max-age=300, must-revalidate |
| space | NPR | `feeds.npr.org/1026/rss.xml` | 12 | yes | 10 | 72 / 85 | 171 / 196 | - | - | max-age=135 |

Lengths are characters, summaries with their HTML taken out. What the table settles:

- **Every feed answered 200 at the URL given, with no redirect**, and every one is **RSS 2.0**
  (none is Atom; the scanner reads Atom and RSS 1.0 anyway). The SDK's client does not follow a
  redirect (`main/net/orb_https.c` opens, reads the headers and the body itself; only
  `esp_http_client_perform` would follow), so the catalogue holds final URLs and a 3xx is
  reported as "feed has moved".
- **One feed does not fit the orb's 256 KB body**: The Guardian's top stories
  (`/international` 358 KB; `/uk` 460 KB and `/us` 401 KB, measured too). It is left out, so
  The Guardian has no Top stories. Its section feeds fit (90 to 162 KB), and NASA's (187 KB,
  the long `content:encoded` of 10 items) fits with the least room; a feed that outgrows the
  limit says "too big to read" and rests six hours (§5).
- **Validators are rare.** The Guardian, ABC and NASA send an ETag, NASA a Last-Modified too.
  Sent back, only **NASA answered 304**; the Guardian's and ABC's ETags change with every
  answer. The app sends them anyway (it costs a header) and keeps nothing a feed did not send.
  The orb copies at most 768 B of a response's headers; in every measured answer the ETag and
  Last-Modified stood inside that copy (the Guardian sends about 2 KB of headers, its ETag
  second).
- **Content types** are `text/xml`, `application/xml` and `application/rss+xml`; the app judges
  a body by its root element, not its type, so a captive portal's HTML page reads as "not a news
  feed" whatever it is labelled.
- **Text.** Titles run to 156 characters, so a headline gets up to three lines on the glass.
  Summaries are plain text (BBC, NPR, ABC), escaped HTML (the Guardian), HTML in CDATA (CBC,
  NASA); CBC's is often only an image, so its stories show a headline with no summary. Curly
  quotes, dashes, accented names and `&#8230;` are common; all fold to ASCII (§4).

The catalogue (`catalog.h`) is the 26 feeds marked yes, in Zion's topics. CBC files science
under technology, so its technology feed also answers Science (read once when both are
picked). The publishers' terms for reuse are still to be reviewed (§11).

## 3. The scanner (`feed.c`)

A byte-at-a-time state machine over the body as `orb_net_read` hands it over (1 KB at a time):
text, entity, tag name, attributes (a quoted value may hold `>`), comments, `<?...?>`,
`<!DOCTYPE ...[ ]>`, CDATA. It counts element depth and never recurses or builds a tree, so
its memory is one fixed `nf_scan_t` (about 3 KB) whatever the feed. Inside an `<item>` or
`<entry>` it collects the first `title`, a `description` or `summary` (or `content` /
`content:encoded` when there is neither), and the first `pubDate` / `dc:date` / `published` /
`updated`, each into a bounded buffer (title 480 B, summary 2400 B, date 48 B); the rest of an
item, however long, passes through without being kept. A finished item's summary has its tags
stripped (quote-aware), then its entities decoded (the XML five, numeric references, the
common HTML names), and both are folded to ASCII. The scan stops after 20 stories, so most of a
large feed is never scanned. Its root decides what it is: `rss`, `feed` or `rdf:RDF` is a feed,
anything else is not.

## 4. Words on the glass (`text.c`, `layout.c`)

- **Folding.** Accented Latin letters to their base (Latin-1 and Latin Extended-A by table),
  curly quotes, dashes, ellipsis, spaces and currency signs to ASCII. Dropped outright:
  controls, C1, the bidi embeddings, overrides and isolates, zero-width characters, soft hyphens,
  variation selectors, tags, combining marks and emoji. Any other letter (Cyrillic, CJK) reads
  `?`. Invalid UTF-8 (stray continuation bytes, overlong forms, surrogates, past U+10FFFF) is
  dropped byte by byte. White space collapses. A story's title keeps 159 characters and its
  summary 419, cut on a word with `...`.
- **Fitting.** Every line is centred on the glass and cut to the chord the round glass leaves
  at its height (10 px clear of the rim, never wider than 400 px), measured with the face's own
  advance table; words wrap, a word wider than a line breaks, and the last allowed line ends
  `...` when words are left over. Nothing else in a story is changed.
- **The age** reads `just now`, `12 min ago`, `3 h ago`, `2 d ago`, from the item's date and
  the orb's clock; with no date, or before the clock has synced, only the publisher shows.

## 5. Fetching (`engine.c`)

- **One request at a time**, at least 2 s after the last one ended, to the most overdue feed:
  a rotation through the owner's feeds. Each feed is due again one poll interval after it was
  read (10, 15 (default), 30 or 60 minutes; never under 10 whatever is stored).
- **Conditional GET**: an ETag and a Last-Modified the feed sent are sent back as
  `If-None-Match` / `If-Modified-Since` (with `Accept: application/rss+xml, ...`, all inside
  the SDK's 255 B of request headers; a validator too long for that, or holding a line
  break, is not kept). A 304 keeps the feed's stories and costs no body.
- **Failures** back that feed off: 5, 10, 20, 40, then 60 minutes, or longer when the server's
  `Retry-After` asks (up to a day). A feed over 256 KB (the SDK fails the request with
  `ORB_ERR_INVALID_SIZE`, never a truncated body), one that moved (3xx) or one that is gone
  (404, 410) rests **six hours** and says so. A request the SDK refuses (busy) waits a minute.
- **The pool** holds the newest 60 stories across all feeds, newest first, undated last; at most
  20 come from one feed; the same headline from two feeds shows once. A feed read anew replaces
  its own stories; a failed feed keeps its last ones. A feed the owner drops loses its stories
  at once, and its request in flight is abandoned.
- **Off the glass** the engine keeps reading on the same schedule (`orb_service`), so the list
  is current when the owner comes back; nothing is drawn off the glass.
- **Bounded work.** The OS gives every entry call 250 ms of wall time
  (`main/app/orb_app_wasm.c` `ORB_WASM_CALL_BUDGET_MS`; `orb_init` 1000) and marks an app FAILED
  after two overruns. The first v1 build scanned a whole feed and put its 20 stories into the
  pool in one `orb_service` call (the pool sorted by moving 600-byte stories with the SDK's
  byte-at-a-time `memcpy`), and Bronze marked it FAILED on BBC's first 25 KB. Now nothing
  proportional to a feed runs in one call: `ne_step` does one bounded step (start a request;
  take a landed one; scan up to 512 bytes, stopping as soon as a story is finished, so one
  story's cleaning is the most a step adds; or put 2 scanned stories into the pool, which is
  slots plus a 60-byte order, so a story is copied once and never moved). `orb_service` takes
  steps until 25 ms have passed (a tenth of the budget, read from `orb_uptime_us`) and draws
  nothing: drawing is `orb_tick`'s (the 1 s beat, or a theme's every frame) and the knob's, so
  no call both reads a feed and draws. A theme's labels hold 191 bytes each (`orb_stage.c`
  `LABEL_TEXT_MAX`), so a card's summary rides its own label and the headline labels the card
  does not use, a few whole lines each.

## 6. The screen

The app's own face (no theme bound) draws with the system faces on one canvas: the masthead
`News` (28 px) with a rule under it, the list, and the footer. On a theme its labels draw the
same blocks in the theme's fonts (§7).

- **The list**: 3 (default), 5 or 10 stories on the glass (setting). With 3 a headline may take
  three lines, with 5 two, with 10 one line in the 14 px face. Under each headline, its
  publisher and age in the small face. The selected story is drawn in the accent colour with a
  dot by its first line. The list is centred in the room between the masthead and the footer.
- **The dial**: home is the newest story; anticlockwise is older (as the orb's own menus, owner 2026-11-28). The list scrolls only as far as
  it must to keep the selection on the glass. When a feed lands and the list re-sorts, the
  selection stays on the same story (by its title's hash). Idle 20 s: home, summary closed.
- **The press** opens the summary card: the headline whole (up to four lines, accent), the
  publisher and age, a rule, the summary in as many 18 px lines as fit (12 at most), and `5 of 60` at the
  foot. Clockwise moves to the next (older) story's summary and anticlockwise to the previous one; a press returns to the list (owner 2026-11-28).
- **The footer**: `Updated 14:05` (the orb's time format), or in the warning colour
  `14:05, 1 feed not read` when a feed is failing.
- **States**: `Fetching the news...` before the first answer; `No feeds picked` and `No feed for
  these picks` with where to fix it (the app's settings); `Can't reach the news` (every feed
  failed at the network) with `Check the orb's Wi-Fi. Trying again soon.`; `The feeds did not
  answer` with the first trouble, as `The Guardian World: too big to read`; `No stories in these
  feeds yet`.

## 7. Looks and the editor

Every app's face is a theme (app-design-rules "Looks"). The news app's theme editor
(`apps/news/editor/`, a hosted editor on host@1 like flights': `editor.json`, the words, the
templates, the depth table) opens from Orb Studio and Orb Manager; its two starting looks are the
ones the app first shipped baked by hand (owner ruling, 2026-11-28), reproduced exactly, and a
plain one is the blank start.

| Look | Typeface | Colours | Plate |
|---|---|---|---|
| **Scope** (`news-scope.orbtheme`, the shelf default) | DejaVu Sans, a bold masthead | pale ink, phosphor-green accent and masthead, amber warning | near-black, lighter in the middle, two faint range rings; a short green rule under the masthead |
| **Paper** | DejaVu Serif, a bold serif masthead | black ink, deep red accent, brown quiet, orange warning | cream newsprint shading to the rim; a newspaper's double rule under the masthead |

- **What a person changes** (six steps, each a part of what `layout.c` draws): the background
  (shaded from the middle, one colour, or a picture from the computer or the library, cut to the
  glass; the range rings and their colour); the masthead (its word, up to 24 printable ASCII
  bytes, its face, weight, size, colour and the colour it fades to, the rule under it); the
  headlines (face, weight, the size for 3 and 5 on the glass and the size for 10, colour, and the
  accent the selection wears: its headline, source line and dot); the source lines (face,
  weight, size, colour, warning colour); the summary card (face, weight, size, colour, the rule);
  the footer (face, weight, size, colour, warning colour). Faces are DejaVu Sans and Serif (cut
  to ASCII in `news-fonts.js`), the runtime's library (fonts@1), and the owner's own fonts (up to
  4, 2 MB each, sniffed and loaded as bytes, as the clock editor takes them).
- **The stage** draws the glass as the orb would with the selected look: `news-layout.js` ports
  `layout.c` and `text.c` (the wrap, the chords, the ladders), `main.c`'s label posing and
  `orb_label_compose`, over twelve bundled stories (`news.sample.*` in the words file), at true
  size; the views are the list (3, 5 or 10 on the glass, any story selected, the footer read or
  in trouble), a story's card, and a message.
- **The bake** (`news-bake.js`, baker@1 `stage3`): a font for every (face, size, colour) a label
  tone names, deduplicated in the order Scope and Paper always had them (headline and accent,
  the small face and accent, quiet, warning, masthead, then any the design adds); a label for
  every block `layout.h` numbers (slots 0 to 27); the dot (28), the card's rule (29) and the
  masthead's (30); the values. Where a design uses the hand-baked looks' faces at their sizes it
  bakes from `news-art.js`, which `apps/news/art/make_art.py` drew with Pillow as the hand bake
  did (the glyph sheets, the plate's disc map, the dot), shrunk with a copy of Pillow's LANCZOS:
  so Scope and Paper bake every row and frame of the hand-baked files
  (`editor/_selftest/hand-baked.json`, taken before `art/bake_theme.py` retired). Anything else
  the browser draws, measured exactly as the OS measures it.
- **Values**: layout 1 (578 B) carries the labels' padding and, for each of the six faces, its
  line height and the 95 ASCII advances (`orb_font_measure`); layout 2 is the same followed by
  the masthead's own word (1 to 24 bytes), when it is not the app's `News`. A theme whose summary
  has a face or colour of its own (not the headlines') carries four more labels in that font at
  31 to 34, and `main.c` carries the summary on those instead of the headline labels.
- **What the bake refuses**: a picture background with no picture; a list too tall for its ladder
  (layout.c would leave a story off: the Headlines and Source lines steps say so as it happens).
- **Shipping**: Scope is the shelf default, `tools/orb-manager/themes/news-scope.orbtheme`,
  re-baked by the editor through `rebake_shelf.py` like the clock's and flights'
  (`editor/_selftest/bake_check.py` bakes in Chrome and gates each theme); Paper and the blank
  reach owners from the editor's start sheet.
- With no theme bound the app draws its own face (§6): the system faces in its own colours (dark,
  amber accent).
- **Memory**: a theme file is about 545 KB (Scope) and 580 KB (Paper). While the app shows, the
  stage holds a PSRAM plane for each label: 1249 KB for Scope, 1252 KB for Paper (the card's
  summary box is 300 KB of it); the app then makes no canvas. An own summary face adds its four
  labels (Scope with only the summary's colour changed: 1467 KB); the largest sizes that still fit
  the list come to about 1.7 MB. Every step reads the design's figure (Label memory).

## 8. Tests

`tools/host_news_wasm_test.py` (part of `make check-host`) runs the module shipped in
`tools/orb-manager/apps/news.orbapp` in wasm3 itself (`components/wasm3`, built for the host
with every executed op counted; `tools/host_news_wasm_runner.c` is the fake orb), with the orb's
clock modelled from the work done: 1 us per wasm3 op (1 M ops a second, a floor under the
ESP32-S3) plus a fixed charge for each import that draws (a canvas fill 4 ms, a line of text
1.5 ms, a flush 2 ms). Each call traps past the firmware's budget exactly as `m3_Yield` does on
the orb, and the suite fails if any entry's worst call takes over half its budget, or any
label's string is longer than the OS keeps. It serves 15 feeds in the publishers' shapes (made
in the test, no publisher's words) at 4 to 254 KB and one of 305 KB the OS refuses, turns the
knob through the list and the card, changes the settings, leaves and comes back, on the app's own
face and on Scope. The first v1 build traps there on its first feed, as on Bronze. Worst calls
now (model ms, own face / Scope): `orb_service` 46 / 46, `orb_input` 92 / 50, `orb_tick` 78 /
44, `orb_init` 132 / 133 (budget 1000).

`tools/host_news_test.py` (part of `make check-host`): the four C files under gcc with ASan and
UBSan, about 13 800 checks, every fixture fed whole, byte by byte and in odd pieces with the same
stories out, 21 hostile inputs (a million nested elements, a 300 KB item, unclosed tags, CDATA
and comments, `>` in a quoted attribute, 5000 items, NULs and escape codes, bidi overrides,
invalid UTF-8, a 5000-byte element name, out-of-range character references, a nested item,
random bytes), the fold of every code point to printable ASCII, every line of every screen
inside the glass, the scheduler against a fake network, and faces.h against LVGL's sources.
The shelf's Scope (and any look baked into `apps/news/build/themes/`) is checked too: each face's
values equal what the shipped `main/stage/orb_label.c` measures of the font its labels name, and
every screen fits the glass in them. The wasm run covers a third theme, the editor's own
(`editor/_selftest/bake_variant.js`): the masthead's own word (values layout 2) and the summary on
its own labels.

The editor: `editor/_selftest/news-editor.test.js` (node, in `make check-editor`): Scope and Paper
bake every row and frame of the hand-baked looks, every control changes the bake and binds as
`main.c` reads it, hostile designs (a 100 000-byte or non-ASCII masthead, unknown faces, sizes
that are not numbers, a missing or scripted picture, colours that are not colours) clamp or are
refused for their reason, the orb's words equal `words.h`, the depth table names only fields its
steps draw, and the layout port keeps every line inside the glass. `bake_check.py` (Chrome) bakes
the browser's cases (the library's faces, every size and weight alone, an own font, a picture,
a hostile font file) and runs each through `orb_clock3.c` and `check_theme`. `news-live.js`
drives the editor in Chromium over an extracted release tree (every step and view, a library face,
the masthead's word, the keyboard, 390 px) and shoots each state. `--mutations` proves nine of the checks bite. `host_orbelems_test.py`
(in `rebake_shelf.py --check`) binds news-scope through the dial's reader: 31 rows, 28 labels,
0 refused.

## 9. Memory and the SDK

- **Linear memory 128 KB** (`memory_kb`): the story pool 36 KB, a feed's staged stories 12 KB,
  the scanner 3 KB, the feeds' state 6 KB, the screen 7 KB; with data and the 8 KB stack the
  module's static end is 90 KB (`__stack_pointer` 92352), 36 KB left.
- **PSRAM (the OS's)**: the landed body, up to 256 KB (the largest catalogue feed is 187 KB),
  freed after each feed; with no theme the canvas, 466 x 466 x 2 = 424 KB, while the app shows;
  with a theme, its label planes instead (§7).
- **Module**: 48 KB of wasm, a 69 KB container with the icon (the slot holds 100 KB).
- **Imports**: 27, all SDK v1.9.0 calls (`os_min` v1.9.0 for the 28 px face). No OS change.

What the SDK does not do, and how v1 lives with it (none needs an OS change):

| Gap | v1 |
|---|---|
| redirects are not followed | the catalogue holds final URLs; a 3xx says "feed has moved" |
| no `Accept-Encoding` / gzip | feeds come uncompressed; the 256 KB cap is measured on that |
| bodies over 256 KB fail | the Guardian's top stories are left out of the catalogue |
| response headers copied to 768 B | ETag and Last-Modified measured inside it for every feed |
| `orb_cv_text` draws ASCII | folding to ASCII; a theme's fonts could carry the Latin marks |

## 10. The bench (hardware, not done here)

1. Install `news.orbapp` from the hub's shelf build on an orb with Wi-Fi; defaults (BBC, Top
   stories, 3 on the glass, every 15 min): `Fetching the news...`, then BBC stories within a few
   seconds. The log shows `news: BBC Top stories: HTTP 200, 20 stories in all`.
2. Pick every publisher and every topic: 26 feeds read one after another, 2 s apart, the list
   filling as they land; watch `wasm_stack_peak` and the frame rate while the Guardian's and
   NASA's large feeds are scanned (a pass should stay near 30 ms), and the internal heap during
   their TLS handshakes.
3. The knob: turn through 60 stories (ends stop, fast spin stops on home, 20 s idle goes home),
   press for a summary, press and turn to close it; 5 and 10 on the glass.
4. Pull the network: `Can't reach the news` on a fresh start, the footer's warning with stories
   already shown; plug it back, and the feeds return within the backoff.
5. NASA alone at 10 min: the second read is a 304 (log `HTTP 304`).
6. Leave the app for 20 minutes and come back: the list is current, nothing was drawn off the
   glass.
7. The looks: with Scope (the shelf default) bound, the log says `the theme's labels`; read
   PSRAM free with the list and the card on the glass (about 1.25 MB of label planes). From the
   editor, send Paper, then a look with its own masthead word and a summary in another face (the
   card's summary on labels 31 to 34), and check every screen's words stand inside the glass;
   with no theme the app's own face draws.

## 11. Next steps (not in v1)

- Importing old Orb Studio news settings: orb-os-net's converter drops headline screens today.
- Publisher-terms review of each feed's reuse terms (greg).
- The hardware bench (§10).
