# An app may draw at 28 px: the `ORB_FONT_28` rung

## Goal

The gallery's on-glass words are two centred lines, line 1 at 28 px and line 2 at 18 px
(gal4-design §4.2 and §13, the orchestrator's look ruling, Q1 option (a)). An app's font ladder
today is `ORB_FONT_14 = 0`, `ORB_FONT_18 = 1`, `ORB_FONT_48 = 2` (`apps/sdk/orb.h`), and
`main/app/orb_ui.c`'s `font_of()` maps those to LVGL's Montserrat. Montserrat 28 is already
compiled into the firmware (`sdkconfig.defaults`: `CONFIG_LV_FONT_MONTSERRAT_28=y`). Add the rung.

## Read first

- `main/app/orb_ui.c`: `font_of()` and every caller of it.
- `apps/sdk/orb.h`: the font enum and the comment above it (lines around `ORB_FONT_14`).
- `apps/sdk/template/main.c` (does it list the fonts?), `apps/README.md` (the font sentence, if any).
- Any host suite that pins the font list or the enum: `grep -rn 'ORB_FONT_\|montserrat_' tools/`.

## Files owned

`main/app/orb_ui.c`, `apps/sdk/orb.h`, `apps/README.md` (only a font sentence, if it has one), and a
host suite that pins the fonts if one does (name it; add the new rung to its expectations).

## Contract

1. `apps/sdk/orb.h`: `enum { ORB_FONT_14 = 0, ORB_FONT_18 = 1, ORB_FONT_48 = 2, ORB_FONT_28 = 3 };`
   — appended, so every built app's numbers keep their meaning. The comment above it says: 18 is an
   app's text, 14 the small print, 28 a headline (OS v1.9.0), 48 the one big figure.
2. `main/app/orb_ui.c` `font_of()`: `case 3: return &lv_font_montserrat_28;`. An unknown value keeps
   today's default (14). An app built for 28 that runs on an OS without the rung draws at 14 — that
   is why the gallery's `os_min` is v1.9.0; say so in the orb.h comment in one clause.
3. Nothing else changes: no new import, no binds change, no new font compiled in.

## Acceptance criteria

- `grep -n 'ORB_FONT_28 = 3' apps/sdk/orb.h` and `grep -n 'case 3:  *return &lv_font_montserrat_28;' main/app/orb_ui.c`
  (or the file's own spacing) each find one line.
- A host check that proves the mapping: if a suite already compiles `orb_ui.c`'s font table, add the
  rung's row there; otherwise a text lint in the suite that owns `orb_ui.c`'s other lints. Name which.
- `make check-sandbox` passes; the firmware builds from `sdkconfig.defaults`.

## Out of scope

The gallery app (later steps), any other font, the menu's or the carousel's own fonts.
