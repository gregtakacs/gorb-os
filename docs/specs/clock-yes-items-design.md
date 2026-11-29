# Clock Bench yes items: named versions, glow behind the print, picture adjustments, your colours in every picker (2026-11-22)

**Status: spec for review. Nothing here is built yet.** It follows
`clock-bench-phase1-design.md` (greg's order, 2026-11-21/22: import fidelity → bench prototypes
→ Clock Bench phase 1 and the split plumbing → **these**). Each item below carries its orb cost
and the proof that it adds nothing per frame.

## 0. Rulings that bind

- **The items** (the Clock Bench gaps list, marked yes): named versions (19), glow behind the dial
  print — marks, numbers, ring — baked, reusing the glyph glow work (20), picture adjustments:
  darken, blur, colourise, a two-colour gradient, applied before the bake (21), and the theme-kit
  colours offered in every colour picker (24). **Item 23 (the preview tuned to the orb) is
  dropped** (owner, 2026-11-22): the existing Panel view in the orb's colour depth stays as it is,
  with no sliders.
- **Not here:** ticking from a real clock (the slicer) is **shelved**; glow around the hands is
  **not promised** (bigger hand images turned every frame; `hand-gen-design.md` §3).
- **Meaningful, no cost to the glass, worth having.** Anything that adds per-frame work on the orb
  is out. The proof used throughout: the orb's per-frame work is a function of the baked
  container's row table (each row's class, plane size and drive columns) and of the clock's pace
  model; an item that leaves both unchanged adds nothing per frame.
- **Autosave is a journal** (owner, 2026-11-22; phase-1 spec §3.6): the steps since an entry's last
  explicit save, replayed on that save. It never makes, writes or deletes a version, and every
  version-making action below is an explicit save that clears the journal.
- **Schema 3 stays open until this round is in** (greg, 2026-11-22, `hand-gen-design.md`
  "Schema"): a design field whose absence is the old behaviour lands in schema 3 while it is
  open. Items 20 and 21 add such fields, and land in schema 3 (owner, 2026-11-22, Q15).
- **Kit or clock:** said per item, with why.

## 1. The proofs every item uses

- **Row-table parity.** `bake-parity.js` (Chromium; `make check-editor`) bakes a case with the item
  and the same case without it and compares the row tables read back from both containers
  (`verifyBundle3`, the reader `theme-check.html` already uses): the same rows, in the same order,
  of the same class, plane width and height and drive columns. Pixels may differ; the table may
  not. This is the check `hand-gen-design.md` used for the shadow colour ("no row added and no
  plane resized").
- **Pace parity.** The clock's fit (`clock-host.js:411-420`: rows, cap, want and `_devPace`'s pace)
  is equal with and without the item.
- **Bake untouched** (for an item that is editor-only): the geometry and art regions byte for
  byte, as the phase-1 spec's `--scramble` comparison does.
- **Storage reported.** Where pixels change, the art bank's size with and without, on Sectional and
  Skeleton, goes in the step's commit message, as the bench prototypes reported theirs
  (`clock-bench-prototypes.md`).

## 2. Item 19: named versions (kit)

**Orb cost: nothing.** Versions live on the hub's disk or the site's store; an orb gets a design
only when it is sent.

**Why the kit.** History of a design is every app's need, and the library is already the kit's
(`theme@1/session.js` K9/K10, `host.js`'s start and Render). The clock adds nothing.

**What it is: the site's rule, on the hub too** (owner, 2026-11-22, Q11). A library entry (K10:
one name, one entry) keeps **at most 10 versions in total, pinned ones included**. They hang under
the entry and are never entries themselves, so K10's one-name-one-entry holds and the Themes tab
is unchanged. Two things make a version:

- **An explicit Save to library or a Send** keeps the design as it was then as an unnamed
  version (time, release). **The journal never makes a version** (phase-1 §3.6).
- **Save this version** (under the stage, the prototype's "Versions · Save this version") makes a
  **named** version: the label typed (default "Version n"), **pinned**. It is an explicit save:
  what is on screen is saved to the entry and kept as the version, and the journal is cleared.

When an eleventh would be made, the **oldest unpinned** version is dropped. When all ten are
pinned, Save to library and Send still save and send but make no version (the status says "Every
version is pinned: unpin one to keep more"), and Save this version is refused in those words.

- **Open** a version: what is on screen becomes that version, as one journal step (a
  whole-document patch), so it is undoable and kept like any other unsaved edit until the next
  save; the version itself is never written by it.
- **Rename** (a label; naming an unnamed version pins it), **Unpin**, **Delete** (asks twice, like
  the library's Delete, `studio.js:325`).
- **Save over** a version: replaces its design with the current one, keeping its label (asks).
- **Choose which installs:** "Send this version" opens it as the draft and runs Send (the theme on
  the shelf, and on the orb, is then that version). There is no second "installed" pointer: what
  installs is what was last sent, as today.
- Forgetting the entry (`/api/library/forget?what=all`) deletes its versions too; "Discard
  changes" (`what=draft`) leaves them.

**The hub.** Store: `<library root>/designs/<app>/<stem>.versions/` (beside the entry's draft file,
`designs.go`), one `<n>.orbdesign` per version (art inline, as drafts are, K9) and an
`index.json` of `{n, label, pinned, at, appVersion, by: save|send|named}`. Routes, each
registered on the hub's mux and on the editor origin with the design scope beside
`/api/design/save` (`designs.go:120`, `editororigin.go:595`):

| Route | Does |
|---|---|
| `GET /api/library/versions?app=&name=` | the index, newest first |
| `POST /api/library/version/save?app=&name=&label=` | snapshot the entry's current draft (or its theme's design when it has no draft) as a named, pinned version |
| `GET /api/library/version/get?app=&name=&n=` | one version's design |
| `POST /api/library/version/label?app=&name=&n=&label=&pinned=` | rename, pin, unpin |
| `POST /api/library/version/put?app=&name=&n=` | save over (body: the design) |
| `POST /api/library/version/delete?app=&name=&n=` | delete |

`/api/design/save` (an explicit save: the journal never calls it, it has its own routes) and
`/api/library/keep` (a send) add an unnamed version under the same rule. Numbers are never reused within an entry; the prune and the allocation run under the
store's lock.

**The site must change too** (owner, 2026-11-22: "10 in total, pinned ones included, everywhere
… I don't want possibly unlimited pins"). orb-os-net today keeps the last 10 versions **plus**
every pinned one (`h3-design.md:308`: "the last 10 versions plus every version an undelivered
`InboxItem` points at"; the constant is `src/lib/limits.ts` `VERSIONS_KEPT`, in orb-os-net, as the
coordinator reports it; not read from this repository). The orb-os-net slice this work already
asks for (the journal routes and `jrev`, phase-1 §3.6) therefore **also, as a required part**:

- answers the version routes under `/studio-api` with the hub's names (§2's table): a named version
  is a label plus a pin on one of the site's versions (Q12);
- prunes to **10 in total, pinned ones included**: a new version drops the oldest unpinned one;
  when no unpinned one is left, the new version is refused in words ("Every version is pinned:
  unpin or delete one to keep more") and the save itself still succeeds, as on the hub;
- counts **every** pin among the ten, the owner's and the system's: a version an undelivered inbox
  item points at is pinned while it waits (h3's promise, unchanged) and takes one of the ten; a send
  that would need an eleventh pinned version keeps the design's newest save as the item's version
  (it is one of the ten already, being the newest);
- the journal's anchor needs no pin of its own: it is the last save, always the newest version
  (phase-1 §3.6).

**An existing site design with more than ten versions, pins included,** is left exactly as it is on
upgrade: **nothing is deleted**. From then on, each new version is made only if, after dropping
the oldest unpinned ones, the count is ten or fewer; otherwise it is refused in words until the
owner unpins or deletes down to ten, and the Versions panel says how many are over ("12 versions
kept, 10 allowed: unpin or delete 2 to keep new ones"). The unpinned extras are pruned by the
normal rule as new versions arrive, so only a design whose pins alone pass ten ever sees the
refusal (Owner question 1).

Until the site answers these routes, the Versions panel on the site says "Versions are kept on
orb-studio.net's design page" and offers nothing.

**The session.** `api.versions(name)`, `api.saveVersion(label)`, `api.openVersion(n)`,
`api.labelVersion(n, label)`, `api.putVersion(n)`, `api.deleteVersion(n)`; every open goes through
the same checks and migrations as any open (`session.js`'s envelope refusals), so a version made
by an older editor opens with the "made with" note and one made by a newer schema is refused.
`fake-hub.js` keeps the routes' rules.

**Hostile and edge cases.** A version saved while the store is down (refused, said; the design
stays on screen); a version of an entry with no draft and no design (refused: nothing to keep); a
label with `/`, control characters or 200 characters (cleaned to the library's `NAME_CHARS` rule,
capped at 60); ten pinned versions and an eleventh save (no version made, said; the save itself
succeeds); journaling never adding a version (counted); a version made by a newer schema (listed, refused on open in words); a version
file deleted by hand (`index.json` names it: listed as missing, delete offered); two windows
saving versions at once (numbers allocated under the store's lock, both kept); a version opened
and then the page reloaded (the journal restores the open as its step); forgetting an entry with versions (asks
naming the count).

## 3. Item 20: glow behind the dial print (clock)

**Orb cost: storage only, once.** The glow is pixels of the plate (and of a lifted sub-dial's face
row), planes that exist already at their sizes; the art bank moves only by how those pixels
compress. **Nothing per frame:** row-table parity and pace parity (§1).

**Why the clock.** The print (marks, numbers, rings) is the watch engine's drawing; no other app
has it.

**What it is.** Each hand scale (the print a hand reads: chapters, rings, sub-dial faces,
`watch-engine.js:2147-2200` `drawScales`) gains an optional `glow`, in exactly the shape the words'
glow uses (`wordGlow`, `watch-engine.js:2659`): `{color, blur 0.5–8 px, opacity 0.05–1}`, clamped
the same way. Absent, nothing changes.

**How it is drawn (the glyph work reused).** The word glow is an omnidirectional light-coloured
shadow, zero offset, blurred all round, painted under the ink (clock-text step 4, `17989ad7`). For a
scale: `drawScales` draws that scale's print (`printMain`, `drawPerimeter`, `printSub`, and the
numeral-finish mask `NM` when there is one, `:2161-2175`) onto a layer of its own, then lays the
layer onto the face twice: first with `shadowColor = glow.color`, `shadowBlur = blur`, zero offset,
`globalAlpha = opacity`, then plain. The glow is **clipped to the host's face** (the dial's disc, or
the sub-dial's disc), so no plane grows and a lifted face's row keeps its size. A lume finish keeps
its own fixed glow (`finishMask`, `:2825-2846`, `shadowBlur 5`), and a set glow adds under it.

**The pane.** The hand's Scale section gains Glow (a colour, with None), Softness and Strength,
kit rows (`Co`, `Rg`), in Fine-tune (phase-1 depth table). The hand set's reset and each part's
Reset (phase-1 §3.3) clear it with the rest of the scale.

**Hostile and edge cases.** A glow colour that is not a hex (canon drops the glow, as `wordGlow`
does); blur and opacity outside their ranges (clamped); a glow on a scale whose hand is hidden in
the stage (the print is baked anyway, so is its glow); a mirrored (anticlockwise) print (the glow
follows the mirrored layer); a scale on a transparent sub-dial (drawn on the dial, clipped to the
dial); an opening under the print (the print's own hole-culling runs first, so the glow never
lights a hole); determinism (bake-parity's second, reversed run, `bcdc6d77`).

**Named omission:** a wheel's printed disc (a row of its own) and the words (they have their glow
already). Glow around hands stays out.

## 4. Item 21: picture adjustments (clock)

**Orb cost: nothing extra.** The adjusted picture replaces the picture in the same plate or face
pixels; no row, no plane, no per-frame work (row-table and pace parity, §1). The art bank moves
only by compression.

**Why the clock.** The four art slots are the watch engine's; the kit's picture fitter
(`studio.js:884` `fitPicture`) stays the same for every app. **Dial art only** (owner, 2026-11-22,
Q16): the four slots below; not picture hands, not other apps.

**The one seam.** Every static art slot draws through `artInDial` (`watch-engine.js:440-469`): the
whole dial (`wd`, `:2963`), the painted surface (`sf`, `:3004`, `:3037`), the markings (`mk`,
`:3007`, `:3040`) and the plate backdrop (`bg`, `:5032`, `:5166`). Each slot gains `<p>Adj`:

```
<p>Adj: { darken: 0..1,                      // multiply toward black
          blur: 0..8,                        // px, colour only: the alpha is kept
          tint: { color, amount: 0..1 },     // colourise: luminance carried in the colour
          grad: { from, to, angle, amount: 0..1 } }   // a two-colour wash over the picture (Q17: a wash, not a duotone)
```

**Order, on the slot's own layer** (`artInDial` already draws on a layer when a see-through key is
set, `:445`; with `Adj` it always does): the picture drawn → the see-through key on the
picture's own colours (so a chosen key colour still matches) → blur (`ctx.filter = blur()` on a
copy, then the keyed alpha restored, so edges do not spread and a keyed hole stays a hole) →
darken → colourise (each texel's luminance mixed toward `tint.color` by `amount`) → the gradient
(a linear `from → to` at `angle` across the slot, laid with `source-atop` at `amount`, so it covers
only the picture) → the layer onto the face → the surface finish over it (`finishOver`, as now).

**Editor cost.** The face is rebuilt only when the design changes (its memo), so the adjustments
run once per edit, never per editor frame either; a 466 px slot is about 217,000 texels.

**The pane.** Each art slot's section gains Darken, Blur, Colourise (a colour with None, and its
strength) and Gradient (two colours, the angle, the strength), in Fine-tune.

**Hostile and edge cases.** Every value out of range (clamped by canon); a colourise or gradient
colour that is not a hex (dropped); a picture that has not decoded (the slot reports the gap as it
does today, `artInDial` returns false); a tainted canvas (as for the key, `:452`: drawn, not
adjusted, said); blur at 8 px on a keyed picture (the alpha is the keyed alpha, checked by a pixel
test); determinism (two bakes, the same bytes); an older editor opening an adjusted design while
schema 3 is open (the round's rule: nothing of schema 3 is released before it locks).

**Out, by ruling (Q16):** picture hands (`art` on a hand comp) and other apps' pictures.

## 5. Item 24: your colours in every picker (kit)

**Orb cost: nothing.** The palette and its links are editor data; every colour field still holds a
plain hex, so the bake and the engine see exactly what they see today and resolve nothing (the
bake untouched by the palette, §1).

**Why the kit.** Every app's colour rows are the kit's `Co` (`studio.js:1095-1112`), and "the
theme's own colours offered everywhere" is the same need in flights and weather.

**What it is** (owner, 2026-11-22, Q14). A design may carry up to five named colours, **Your
colours**. The feature is **off by default** and can be switched off entirely.

- **Off** (the default): pickers are today's. Nothing of the palette is drawn.
- **Turning it on** shows "Your colours" first in every colour picker, above Classic/Vivid/Any
  (`studio.js:545-558`), with "Edit your colours…". Turning it on **changes no colour** the design
  already has: no field follows anything until the owner picks it from a slot.
- **Picking a slot** writes that slot's hex into the field **and links the field to the slot**.
  The field is still a plain hex.
- **Changing a slot's colour** updates, in one undo step, every field linked to it, editor-side:
  each linked field is written its new hex through the app's own setter. Fields not linked are
  never touched.
- **Editing a linked field any other way** (another swatch, the hex box, the system picker, a
  part's Reset) unlinks it; it keeps the hex it was given.
- **Turning it off** freezes every field at its current hex and drops the links; turning it back
  on later starts with no links and **never brings old links back** (owner, 2026-11-22), so it
  again changes nothing by itself.
- **Recolouring the whole design is a separate, deliberate action** (below): the only way Your
  colours ever changes a field the owner did not pick from a slot.

**Where it lives.** In the design document's envelope, written by the session beside `format,
schema, app, appVersion, made` (`session.js:757`):

```
palette: { on: true,
           slots: [ { name: "Paper", hex: "#f3efe6" }, … up to five ],
           links: { "<field address>": <slot index>, … } }
```

It is not the app's content, so no app's schema moves and no bake reads it. The host keeps it
**beside** the app's design in its history entries, not inside the app's object, because the
clock rebuilds its own snapshot (`clock-host.js:80-86` `snap`) and would drop a field it does not
know; undo and redo carry the palette with the design.

**Field addresses.** A link needs a field's stable address that does not depend on the pane being
open. Each colour row the app offers declares one (`Co(label, value, onv, …, {addr})`): the clock's
are its design paths by part id (`comp:h2/color`, `dial/dialColor`, `cfg/shColor`, `overlay`); a
host-drawn app's are the paths it already hands `c.upd(path, v)` (`host.js` contract, line 24).
The app implements `A.colourAt(d, addr)` and `A.setColour(d, addr, hex)` (the clock over its
design; the host does it for host-drawn apps through `upd`), so a slot change can update fields
whose panes are closed.

**Seeding.** When turned on with no slots yet, the slots are seeded from the app's suggestion
(optional `A.paletteSeed(d)`; the clock's: the dial colour, the print colour, the hand colour, the
accent `E.overlayOf(D)`, the lume), each slot taking the role it was seeded from, and seeding
links nothing.

**Recolour the design with your colours** (owner, 2026-11-22: "theme your entire design via these
colours even after the design is complete — but it has to be deliberate so nothing the user set
meticulously gets wiped by accident").

- **Roles.** The app declares a role for each colour field it offers (`A.colourRoles(d)` →
  `[{addr, role, label}]`, over the same addresses as the links). The clock's roles: `dial` (the
  dial and sub-dial surfaces), `print` (marks, numbers, rings, words), `hands` (hands and their
  outlines), `accent` (seconds hand, the overlay colour `E.overlayOf`, the accents of flares), `lume`
  (lume fills and glows), `case` (case metal tints, the bezel insert). Each slot names the role it
  colours (the seeded slots their own; the owner can change it in "Edit your colours…"); a role no
  slot names is left alone.
- **The action** is a button in "Edit your colours…", and nowhere else. It is **never** run by
  switching the feature on, by editing a slot's colour, by seeding, or by any other press.
- **It shows, before anything changes:** the design now and the design recoloured side by side
  (the host's `picture(d, px)`, the start's thumbnails' call), and the list of every field it would
  change, grouped by role, each with its current and its new colour and a tick. Whole roles can be
  unticked too.
- **What is ticked at first:** every field of a role a slot names, **except** a field whose colour
  differs from the most common colour of its role on this design: that one is listed as "set on its
  own" and left unticked, because a colour set apart is the likeliest to have been chosen on
  purpose. Fields already linked to the slot that would colour them are listed as "already
  following" and need nothing.
- **It applies only on confirm**, as **one undo step** and so **one journal step** (phase-1 §3.6),
  writing each ticked field's new hex through `setColour` and **linking each changed field to its
  slot**, so later slot edits follow. Cancel changes nothing. Undo puts every field and every link
  back at once.

**Hostile and edge cases.** More than five slots (the first five kept); a non-hex slot (dropped
with its links); a link to an address that no longer resolves (a part deleted: the link is
dropped; undo of the delete brings back the part and the link together, because both are in the
history entry); a link to a slot index that does not exist (dropped); two fields linked to one
slot and one of them edited by hand (that one unlinks, the other follows); a slot change while a
linked field's pane is closed (updated through `setColour`, checked by reading `colourAt`); an older
editor opening a design with a palette (it drops the envelope key, per the session's extras rule
the step pins: the fields keep their hexes, only the links and slots are lost); Reset of a part
(unlinks its fields); a palette in a design opened by an app without `paletteSeed` (shown,
editable); a field that offers None or Auto (those stay first, then Your colours).

## 6. Steps

Every step's gate includes `make check-editor`, and for a step changing a shipped file
`python3 tools/make_factory_apps.py` then `make check-apps`; steps touching hub Go run
`make check-hub`; steps touching the kit's page run `make check-web`.

**Y1a Versions on the hub.** The store and the six routes, the editor-origin scope, an unnamed
version on an explicit save and on a keep (never from the journal's routes), the ten-in-total rule with the
oldest unpinned pruned, the forget cascade. ~800 lines.
- `cd tools/orb-manager && go test -run 'TestVersions' ./...` (new: save, list, get, label, pin,
  unpin, put, delete; numbers never reused; an eleventh version prunes the oldest unpinned; ten
  pinned refuse a named version in words and let a save through with no version; a journal write
  adds none; forget all removes them, Discard changes keeps them; a hand-deleted file listed as
  missing; the editor origin's scope refuses a foreign app)
- `make check-hub`, `make check-editor-origin`

**Y1b Versions in the session and the page.** The session API, `fake-hub.js`'s routes, the
Versions panel under the stage, Send this version, Save this version as an explicit save that
clears the journal. ~900 lines.
- `cd tools/orb-manager/web/runtime/_selftest && node headless-session.test.js` (the API against
  `fake-hub.js`; opening a version is one journal step, undoable, and never writes the version;
  Save this version clears the journal; a newer-schema version refused; mutants: a journal write
  onto a version, a version made by a journal write)
- `node headless-host.test.js` (the panel's states, the site's "kept on orb-studio.net" note)
- `make check-editor`, `make check-web`

**Y2 Glow behind the print.** Canon, `drawScales`' glow layer, the pane rows, a parity case.
~400 lines.
- `cd apps/clock/editor/_selftest && node headless-test.js engine` (canon clamps and drops; the
  glow lies inside the host face's disc: no texel outside it changes)
- `cd apps/clock/editor/_selftest && PY=python3 node bake-parity.js` with the new `print-glow`
  case (Sectional's chapter and Skeleton's small seconds face, glowing): matches the engine's
  render within the suite's tolerances, the row table equal to the case without glow, pace equal,
  the art bank sizes reported
- `make check-editor`, `make check-apps`

As built (Y2): the scale's `glow` is `{color, blur, opacity}` in `wordGlow`'s shape — a colour that
is not a hex drops the glow, softness keeps to 0.5–8 px on half-pixel steps, strength to 0.05–1 at
two decimals, and the defaults (blur 3, strength 0.8) stay off the record, so schema 3 is schema 3.
`drawScales` lifts each glowing scale's print — chapter with its minute track and figure mask, ring
with its perimeter, a sub-dial face with its ticks and band — onto a layer the size of everything it
can reach, at the host plate's own resolution, and lays it back soft (a coloured shadow at the
glow's blur, no offset, under `globalAlpha = opacity`) then plain, all under a clip to the host's
disc; the layer comes down in the deferred pass applied batons already use, so lume and brushed
still weather over both the print and its glow. The pane's three rows sit at the foot of Fine-tune,
reusing the words' glow copy (`clock.glow-colour/softness/strength`) and one new note; a style or
family change keeps the glow (`keep` list), the row's None clears it, and a part's Reset clears it
with the rest of the scale. A new glow starts on the print's own colour when that is a hex and on
the engine's lume ink otherwise — the ink is named once in `watch-engine.js` (`LUME_INK`), where the
lume finish already spelled it six times, so the editor file holds no colour literal.
`bake-parity`'s `print-glow` (Sectional's chapter) and `print-glow-sub` (Skeleton's small seconds
face) print as the engine draws them (0.028 % and 0.018 % of the dial off, the same as their twins),
their row tables are their glow-free twins' row for row, the pace the editor quotes is the twins',
and no bake texel outside the host disc changes at all (11908 and 2593 texels light inside r=221 and
r=78.5, 0 outside either). The bank moves by that one plate's compressed bytes and not more:
Sectional 1153522 → 1153107 B (−0.04 %), Skeleton 3489361 → 3487000 B (−0.07 %) — the halo covers
crisp print with soft light, which compresses smaller. No-glow bakes are byte-identical to before.

**Y3 Picture adjustments.** Canon, `artInDial`'s ordered pipeline, the pane rows, parity cases.
~500 lines.
- `node headless-test.js engine` (each adjustment's pixel effect on a test picture; the keyed
  alpha kept under blur)
- `node bake-parity.js` with `art-adjust` cases (the whole-dial picture case darkened, blurred,
  colourised and washed; the plate backdrop washed): parity, row table equal, pace equal, two bakes
  identical, sizes reported
- `make check-editor`, `make check-apps`

As built (Y3): every static art slot (`wd`, `sf`, `mk`, `bg`) gains `<p>Adj`, canon-clamped in
`stripArt` — darken 0–1 at two decimals, blur 0–8 px on half-pixel steps, strengths 0–1 at two
decimals, the wash's angle rounded mod 360 — with every default left off the record (full strength
and angle 0 are not written; a record of all-defaults is no field; no picture means no adjustments,
so an untouched design still serialises byte-identically). A colourise colour or a wash colour that
is not a hex drops that adjustment, and a half-chosen wash survives as a draft the engine ignores so
the pane can grow its second colour. `artInDial` lays the picture on its own layer whenever an Adj
arrives, and runs the order the spec names on that layer: see-through key, then `adjPicture` — the
keyed alpha restored texel for texel, darken toward black, colourise carrying each texel's luminance
in the tint — then blur as `ctx.filter` on a copy whose keyed alpha is put back after, then
`gradWash` as a linear gradient laid `source-atop` at its strength, then the finish and the layer
onto the face. A canvas whose pixels are refused (a foreign SVG tainting it) skips the pixel passes
and draws the picture unadjusted, under the same promise the key already keeps. The pane grows the
rows at the art section's foot, one `Adj` field per slot, reusing the words' Angle row. The engine
suite pin the clamp set, the defensive re-read, the exact pixels of darken and colourise, and the
keyed alpha (a hole stays a hole, an edge keeps its coverage) under the blur; the forms suite drives
the rows, the draft wash, and None taking the field off. In `bake-parity` the whole-dial picture
with all four at once paints as the engine renders it (0.007 % of the dial off, mean 0.67), its row
table is the plain pictures' row for row, its pace the twin's, its 161143 moved texels all inside
the panel the picture carries (0 outside), and the bank shrinks 1148987 → 1118291 B (−2.7 %) — blur
and wash smooth the plate's noise, which compresses smaller; the Skeleton's washed plate backdrop
likewise moves 14309 texels inside r=221, 0 outside, and the bank 3524033 → 3493432 B (−0.9 %).
No-adjustment bakes are byte-identical to before, and every bake is the same bytes twice.

**Y4a Your colours, live.** The envelope's `palette` (on, slots with their roles, links) kept
beside the app's design in the host's history, `fieldKit({palette})`, `Co`'s first row and its
link, field addresses with `colourAt`/`setColour`, the slot editor, on/off, the clock's seed.
~800 lines.
- `cd tools/orb-manager/web/runtime/_selftest && node headless-session.test.js` (the palette
  round-trips through save, open and undo; an older session's handling of the key, pinned) and
  `node headless-studio.test.js` (off by default draws today's picker; on draws Your colours
  first, None and Auto before it; turning on changes no field; a pick links; a slot change updates
  every linked field and no other in one undo step; a hand edit unlinks; off freezes and drops
  the links; five at most; non-hex dropped)
- `cd apps/clock/editor/_selftest && node headless-test.js forms` (every clock colour row has an
  address; a slot change reaches a hand whose pane is closed; a deleted part's link dropped and
  restored with Undo)
- `node bake-parity.js --scramble` (a design with a palette and links bakes the same geometry and
  art regions as the same hexes without one), `make check-editor`, `make check-apps`

**Y4b Recolour the design.** `A.colourRoles` (the clock's six roles over every colour address),
the action in "Edit your colours…", the before/after pictures, the grouped list with its ticks,
"set on its own" unticked, apply as one undo and journal step with links. ~600 lines.
- `cd tools/orb-manager/web/runtime/_selftest && node headless-studio.test.js` (nothing changes
  until confirm; Cancel changes nothing; switching on, editing a slot or seeding never run it; an
  unticked field or role is untouched; "set on its own" unticked by default; one undo step restores
  every field and link; changed fields linked; a role no slot names untouched)
- `cd apps/clock/editor/_selftest && node headless-test.js forms` (every clock colour address has
  a role; recolouring Sectional with five slots changes exactly the ticked fields, and its
  before/after list matches a field-by-field diff of the two documents)
- `node bake-parity.js` (a recoloured Sectional matches the engine's render; its row table equals
  the unrecoloured one), `make check-editor`, `make check-apps`

**Bench (owner, on Gold).** Y2 and Y3 change plate pixels only, so the bench is a look, not a
measurement: Sectional with its chapter glowing and the whole-dial picture adjusted, sent to Gold,
judged on the round glass; the fps reading the editor shows equal to the same design without them.
Y1 and Y4's palette never reach the orb (a recoloured design bakes its new hexes like any other edit).

## 7. Owner rulings (greg, 2026-11-22)

- **Q11, how many versions (final):** **10 in total, pinned ones included, everywhere**, the hub and
  the site ("I don't want possibly unlimited pins"). On the hub as specced (§2: explicit saves and
  sends make unnamed versions, Save this version a named, pinned one; the oldest unpinned is
  dropped beyond ten). The site's prune (last 10 plus pins today) changes to the same rule, as a
  required part of the orb-os-net slice; an existing design over ten keeps everything and refuses
  new versions in words until it is back to ten (§2).
- **Q12, versions on the site:** as recommended: a named version is a label plus a pin on one of
  the site's versions, answered under the same route names by orb-os-net.
- **Q13, the preview tuned to the orb (item 23): dropped.** The existing Panel view in the orb's
  colour depth stays as it is; no sliders, no stored tuning.
  - **Amended (owner, 2026-11-29): Panel is "As the Orb shows it".** What was dropped is the
    sliders and any stored tuning, not the orb's look. Panel shows the orb's colour depth **and**
    Orb Studio's fixed brighter look from the Clock Bench prototype ("Showing it the Orb's way":
    `saturate(1.28) contrast(1.06) brightness(1.03)`), the same for everyone, applied to the
    Panel pixels after the device blend (`OrbTheme.orbWay`, theme@1/preview.js), so Split's Panel
    half has it too. Display only: the bake and its checks are untouched. The 2026-11-22 write-up
    above lost the fixed look; nothing was built until this amendment.
- **Q14, your colours (changed):** copy the hex, but **live**: a field picked from a slot
  remembers the slot, and a slot's change updates every field that follows it, editor-side, so the
  bake still sees plain hex and the engine resolves nothing. Off by default, and can be switched off
  entirely; turning it on never overwrites a colour already set (only fields explicitly picked from
  a slot follow it); turning it off freezes the fields at their current hex, and turning it on
  again does not bring old links back (§5).
- **Q14, recolouring the whole design (added):** a deliberate "Recolour the design with your
  colours" action: colour roles declared by the app, a before/after preview and the list of fields it
  would change with ticks for fields and roles, applied only on confirm as one undo (and journal)
  step that links the changed fields to their slots; never triggered by switching the feature on or
  by editing a slot; the feature still off by default (§5).
- **Q15, schema:** as recommended: items 20 and 21 land in schema 3 while it is open; schema 4 with
  one pure identity step only if schema 3 locks first.
- **Q16, picture adjustments' reach:** dial art only, the four slots `wd`, `sf`, `mk`, `bg`; not
  picture hands, not other apps.
- **Q17, the gradient:** as recommended: a two-colour wash over the picture at an angle and a
  strength, not a duotone.

- **Recolour's first ticks and the clock's roles:** as recommended: every field of a role a slot
  names is ticked, except a field "set on its own" (its colour differs from its role's most common
  one), which starts unticked; the clock's six roles are dial, print, hands, accent, lume and case
  (Zion may rename them in the words file).

## 8. Owner questions (open)

1. **A site design already over ten versions.** **Recommended:** nothing is deleted on upgrade; the
   unpinned extras fall away by the normal prune as new versions arrive, and a design whose pins
   alone pass ten refuses new versions in words until the owner unpins or deletes down to ten (§2).
   I see no better answer: deleting pinned versions on upgrade would remove what the owner asked to
   keep, and unpinning them silently would do the same a little later.
