# The glass drawn in code: the site's half

Owner, 2026-11-28: "I would 'really' like to eliminate all non-generative assets from the app."
From clock design schema 6 the clock no longer ships Orb Studio's three glass photos. Each has a
look drawn in code in its place (watch-engine.js `GLASS_GEN`), and a design names the look instead
of a picture:

    design.glare = { gen: 'room' | 'cracked' | 'cracked-top', seed?, mode, opacity, scale, rotate?, x?, y?, edge? }

`seed` is a whole number from 1 to 999999. A missing seed means 1. Every other number means
exactly what it meant for the photo: a look is laid the way its photo was. A design that wears its
own uploaded picture keeps `art` as before.

gorb-os has done its half (branch `feat/glass-code`). The editor offers the three looks. Its
5 -> 6 step (clock-logic.js `migrateGlassDrawn`, run by the clock's own session and by clock-host.js)
turns a glare that wears a stock photo into its look. The runtime `stock@1` (glass.json and the three
PNGs) is gone from Orb Manager. This page is what orb-os-net needs to do.

## The photos and their looks

| Stock id | Look | sha-256 of the bytes | `pixels` (sha-256 of the stock form's RGBA) |
|---|---|---|---|
| glare | `room` | 70420dec7c552cb01d21476e07dcd83324818b80d1338d4b4912a7190c58ded4 | 250eb1452126e7e5d64f52caae7fd89b6600abec681b5fcd6c5d3bfee9066d55 |
| cracked-1 | `cracked` | c71123dbf6771ab7e5699bac7189107f35bd8f3aeb4d8a011b2b600ea1b9e544 | 61593baee6fe2ad2940107a579d7c0d7d6f8481d6a8a690979eb1f616983a659 |
| cracked-2 | `cracked-top` | b2efe1283c653b2e4e4b5bd26fa8ea282f4c067319e69aefe84b4bd1a1573e7c | db3a814fdf8e0ea9958915b0041884efe769f905d222a7cbaa1af7fa1130d1b1 |

The `pixels` digest is the one the importer already compares: decode, drop every texel with alpha
1 to 5, zero the colour under alpha 0, then take the sha-256 of the RGBA rows.

## What the site does, in order

1. **The Orb Studio importer writes the look.** When it meets an Orb Studio glass photo whose
   `pixels` digest is in the table, it writes `{ gen: <look>, mode, opacity, scale, rotate, x, y,
   edge }` with Orb Studio's own numbers, in place of `{ art: <stock asset>, ... }`. Glare is laid as
   `light`; the cracked photos are laid `asis`, as before. It writes no seed. It adds no asset and no
   `orb-asset:` ref for the photo. A photo that is not in the table stays a picture of the owner's,
   exactly as today. The design is stamped `schema: 6`.
2. **`scripts/orb-studio-stock.ts` stops registering kind `glass`.** No new `stock_asset` row of
   kind glass is written. The library stops listing stock glass (`stock: true, glass: true`); the
   schema-6 editor no longer asks for it.
3. **One batch re-save of the stored designs.** For every stored clock design at schema 5 or older,
   run the clock's own migration chain (the 5 -> 6 step included). Use the migration runner the site
   already uses for bakes (`_runner/migrate.js`), or load clock-logic.js and walk
   `DESIGN_MIGRATE`. Then store the result at schema 6. The step knows a photo by any of these:
   - the sha-256 of inline bytes;
   - an `orb-asset:<sha256>` ref;
   - an asset record's `sha256`;
   - with no asset record at all, by the stock pick's id ending in `-<first 8 of the sha-256>`.

   It drops the photo from the design's `assets` when nothing else in the design names it.

   On the site, refs resolve from the library: a design whose glare ref is one of the three
   sha-256s converts without its bytes. A design whose photo bytes were re-encoded (same pixels,
   other bytes) is not matched by the step. For those, the batch decodes the picture and compares
   the `pixels` digest above, then writes the look the same way.

   Report the counts: converted, left as the owner's own picture, failed.

   Baked `.orbtheme` files need nothing: their glass is already pixels in the crystal layer.
4. **Then delete the `stock_asset` rows of kind glass, and their stored bytes.** Do this only when
   the batch reports no design still naming one of the three sha-256s, by `art` id, `orb-asset:`
   ref or library pin. Until then keep the rows read-only, so an unconverted design still opens.
5. **Serve `/runtime/stock@1/glass.json` empty.** The schema-6 clock's editor.json no longer lists
   stock@1, but a clock editor of v1.9.5 to v1.9.8 still asks for it. Orb Manager keeps the id
   with an empty list (`{"format": 1, "glass": []}`), so those editors open and offer no stock
   photo. The site should do the same rather than 404 it.

## Tests the site should hold

- The importer, for each of the three photos (by `pixels`): writes `gen` with the numbers it read,
  and writes no `art` and no asset.
- The importer, for a photo of the owner's own: unchanged, `art` and asset as today.
- The batch: a schema-5 design wearing each photo comes back `gen` at schema 6 with every number
  kept. A second run changes nothing. A design wearing its own picture is untouched.
- Stock registration: no kind-`glass` row is written.
- After step 4: no `stock_asset` row of kind glass remains, and every stored design still opens.

## What is not the site's

The looks themselves, the editor's picker and the 5 -> 6 step are gorb-os's. A schema-6 design
opened in an editor older than schema 6 is refused by that editor's newer-schema check: "update the
app". It is never silently stripped.
