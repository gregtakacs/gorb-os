# Editor save flow (the editor half)

Owner, 2026-11-28, approving the mockup (`editor-save.html`, "the mock-up is solid"):

> Your changes are a private draft until you press Save; Save is what other people and your orbs get.

The site half is orb-os-net `docs/specs/editor-save-site.md`. This file is the editor runtime's
half: `tools/orb-manager/web/runtime/` (theme@1 `session.js`, host@1 `host.js`, studio@1
`studio.js`, `studio.css` and `words.en.js`), which every app's editor (clock, flights, news,
pomodoro and the vendored ones) stands in.

## 1. What was wrong (as of v1.9.11)

- **Edit** opened the editor; every step went to the journal (the autosave, kept on the site or
  the hub), which the top bar called "Unsaved changes kept", with a hover "Save now". That is a
  safety net, not a save, and the bar did not say so.
- A Versions box under the stage carried **Save this version** (a named, pinned save), Save over,
  Rename, Pin, Send this version and Delete. The ordinary Save lived on the Render step.
- The name field changed the design's name; the next Save renamed the design in place. There was
  no way to get "Scope 2" from "Scope" without the Render step's Save as a copy.
- A locked shared design (the site's share lock) opened and took edits as any other; only Save
  was refused, with "locked, unlock before save" pointing at another page.

## 2. The flow

### 2.1 The top bar

One status chip and one Save, beside a **Versions** button:

| state | chip |
|---|---|
| the design differs from its last save | **Draft, not saved yet** · saved to this browser 2 s ago |
| the draft came from an older version (Use as draft) | **Draft from version 3, not saved yet** |
| nothing to save | **Saved** · version 4 |

- "Saved to this browser Ns ago" is the journal's last landed write (its age ticks). The journal
  is in fact kept by the site or the hub, never the browser; the words are the approved mockup's
  and are kept (decision D2). While the journal is failing or stopped, its own sentence (the
  ones `journalStatus` has always said) takes that half of the chip, in the warning colour.
- **Save** (and Ctrl+S / Cmd+S anywhere on the page, text boxes included) makes a new version:
  the version orbs and savers get. It is off while there is nothing to save. A design never saved
  (a template, a blank) is always a draft and Save asks nothing more than the save door does.
- Save's line: "Saved version 5", or "Saved version 5 (from version 3); older versions are kept".
- The arrow beside Save opens a menu:
  - **Save as new design…** "A new private design; this one isn't touched". A sheet asks the
    name (suggested "Scope 2" when the name is unchanged, else the typed name) and saves the
    draft as a new private design. The page then holds the new design. The original keeps its
    last save; its journal (the draft just moved) is cleared (D4).
  - **Discard unsaved changes** "Go back to the last saved version". Off when there is nothing
    to discard or no saved version. The journal is cleared and the saved version opened again.
- The journal's autosave stays as it is: every step, debounced, anchored to the last save,
  replayed after a reload. It is the invisible safety net and never a save.
- Gone: the "Unsaved changes kept" pill and its Save now; the Versions box under the stage and
  its Save this version; the Render step's Save to library and Save as a copy. Send (and the
  site's Download) stay where they were; a Send saves first, as it always has.

### 2.2 The name

The name field is one more pending change: typing a name makes a draft and the chip says so. Save
applies it (the site renames the design, its id and versions kept, as since v1.9.7); Save as new
design… is how a second design is made. Nothing is renamed until a Save.

### 2.3 Versions

The **Versions** button opens a dialog, "Versions of “Scope”":

- one row per version, newest first: its name (its label, else "Version N"), a pin mark, when, and
  "(current)" on the version the design is now;
- **Rename** (inline: Enter keeps, Escape leaves it), a **Pin** / **Unpin** toggle (a pinned
  version never rolls off), and **Use as draft** on every row but the current one;
- the line "N of 9 pins used"; with nine pinned, Pin is off and the dialog says "Unpin a version
  first: one place is kept for your next save."; a design that already has every place pinned
  (made before the nine-pin rule) says "All places are pinned: unpin one so your saves keep their
  versions" (its saves are then not versions, as the site's `versioned:false` has always said);
- the footnote: "Using a version makes it your draft. Nothing changes for anyone until you press
  Save, which adds it as the newest version. Older versions are always kept."

Use as draft puts that version on screen as one undo step (the journal records it), the chip says
"Draft from version N, not saved yet", and Save adds it as the newest version. History is never
rewritten from the editor: Save over, Delete and Send this version are gone from it (D6); their
site and hub doors stay for released editors.

The pin rule (owner, 2026-11-28): at most `cap - 1` (nine of ten) versions may be pinned, so the
next save always has a place and the oldest unpinned version rolls off. The site enforces it
(orb-os-net §3); the editor also keeps Pin off at nine, which is how the hub (whose Go library
still allows ten) gets the same rule from this editor (D7).

### 2.4 A locked design

Under a site, the editor asks the site at open (`GET /studio-api/design/info`, site §2.1) whether
the design is the owner's, locked, and who has it. A locked one shows, under the top bar, at once:

> **Scope is shared and locked.** 14 people saved it and it is on 9 orbs. To change it, edit a
> copy, or unlock it.   [Edit a copy] [Unlock and edit…] ×

and a "Locked" mark beside the name.

- **Edit a copy** saves the design on screen as a new private design named "Scope 2" (the first
  free name) and the editor switches to it: "You're editing “Scope 2”, your private copy".
- **Unlock and edit…** asks in the editor: "Unlock “Scope”?" "14 people saved this design and it
  is on 9 orbs. Changes you save will reach them." "You can lock it again any time." [Cancel]
  [Unlock and edit]. Yes calls the site's studio lock door (site §2.2): "Unlocked. Save now
  updates Scope for everyone".
- **×** closes the banner. Tinkering stays allowed (the journal keeps it, as for any design), and
  Save becomes **Save as new design…**.
- The save door's 409 `design_locked` stays the backstop: a design locked since it was opened
  (another tab) is refused there; the editor then reads the lock again and shows the banner.

On a hub, and on a site that does not answer the info door (an older site), no design is locked.

### 2.5 Coming back

Opening a design whose journal holds steps anchored to its last save asks:

> **You have unsaved changes** Changes to “Scope” from 3:12 PM aren’t saved yet: 4 changes, renamed
> to “Scope night”.   [Discard them] [Keep editing them]

Keep editing them replays the steps (the undo stack, as before); Discard them clears the journal
and the saved design stays. The mockup's per-change summary ("new hand colour, brighter dial")
is app knowledge the runtime does not have; the editor says the number of changes, and the new
name when the name is one of them (D9). The rarer offers (a journal anchored to another save, a
damaged one, a newer schema) keep their own words. The old "Not now" is gone from this question:
the two answers are the mockup's. The same question, worded for "your new design", is asked of the
unsaved new design's steps (`?unsaved=1`).

### 2.6 How the site opens it

The site's design cards and design page already open `/studio/<ver>/<app>/?theme=<id>`; the editor
reads the lock itself after the open, so no launch URL changes. The lock and the current version
are read beside the journal's own reads, not before them, so the journal anchors to the open as
soon as it did before (a first edit made while the reads are out stays a step).

## 3. The runtime's seams

- theme@1 `session.js` adds: `api.saveState()` ({dirty, from, version, keptAt, warn}),
  `api.saveNow(entry)`, `api.saveAsNew(entry, {name, prompt})`, `api.discard()`, `api.lock` with
  `api.readLock()` / `api.unlock()`, `api.useVersion(nm, v)` (openVersion plus the "from"
  marker), `api.pinCap(vs)`. The journal's coming-back offer takes the new words. Every existing
  method stays (the migration runner and the selftests use them).
- host@1 `host.js`: the top bar's new props, the Versions dialog (`H.VersionsDialog`), the lock
  banner, Ctrl/Cmd+S; the Versions box, the pill and the Render step's two saves go.
- studio@1 `studio.js`: `S.TopBar` takes `state` (the chip), `save` ({label, title, on, off,
  menu}) and `versions`; `S.LockBanner`. `saved` and `primary` keep working for an editor that
  passes them (radar, and any app that draws its own bar).

## 4. Decisions

- **D1** The flow is the runtime's, so it is the same under the hub and the site; the lock is
  the site's alone.
- **D2** "Saved to this browser" kept from the approved mockup, although the journal is held by
  the site or hub (K9). Flagged to the owner.
- **D3** A draft is "the journal holds steps": undoing back to the last save is Saved again.
- **D4** Save as new design is the site's `design/save?saveAs=1` (no new door). After it the
  original's journal is cleared: the draft moved to the new design, and coming back to the
  original must not offer it again.
- **D5** Edit a copy is Save as new design with the first free name and no sheet.
- **D6** The editor's Versions dialog is rename, pin and Use as draft only.
- **D7** Nine pins: the site refuses the tenth (`pins_full`); the editor keeps Pin off at
  `cap - 1` under any host.
- **D8** The lock reaches the editor through two new studio doors (info, lock); the main site's
  `/api/designs/<id>/lock` and the save door's refusal are unchanged.
- **D9** The coming-back question counts changes instead of describing them.
- **D10** Ctrl/Cmd+S is the editor's everywhere on the page, a text box included.
- **D11** At 1280 px the clock's bar cannot hold every button and the whole chip: the chip keeps
  its first half ("Draft, not saved yet") and its tooltip holds the whole line; the name field
  narrows first. At phone width the chip takes its own row.
- **D12** On a site, Save's line ("Saved version 5") is followed by the background bake's own
  lines (BF9), as every save's line was; the chip keeps saying "Saved · version 5".
- **D13** Discard unsaved changes is the journal cleared (`library/journal/clear`) and the last
  save opened again; it is off for a design never saved.

## 5. Checks

- `headless-studio.test.js`: the chip, the split Save and its menu, the banner, the dialog rows.
- `headless-gorbhost.test.js` §9c (the session against the fake site with versions and the lock
  doors): saveState, Save and its line, Use as draft, nine pins, the lock read at open, Save as new
  design on a locked design, Unlock, the 409 backstop, Edit a copy (the original's journal
  cleared), an older site with no info door.
- `headless-host.test.js`: the editor end to end in the hooks stand-in: the chip, Save off and on,
  Ctrl+S, the menu, Save as new design… (the original's journal cleared), Discard, the Versions
  dialog's rows, pins and acts, the locked design's banner, Edit a copy, Unlock and edit…, the
  backstop. `headless-journal.test.js` (kit and clock): the coming-back question's words.
- `editor-save-live.js` (`make check-editor-save-live`): the real clock editor in Chromium over a
  stand-in site, the three scenarios end to end, screenshots light, dark and phone.
- The text snapshots (`kit-text-before.json`, `clock-text-before.json`) lose the texts the flow
  removes on purpose (the pill, the Render step's two saves, the old save lines).
- The hub live gates (`rename-live.js`, `journal-live.js`, `editor-origin-live.js`) and
  `library-live.js` press the top bar's Save; rename-live makes a draft first (Save saves a draft).
