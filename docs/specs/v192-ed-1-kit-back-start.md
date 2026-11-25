# v1.9.2 editor — Step 1: the back arrow tells the truth, and Start again is on the spine

Design: `docs/specs/v192-ed-design.md` §"ED1 — the back arrow returns to where the editor was opened from"
and the CE1 part of §"The clock editor" (the start sheet exists; the way back to it does not).
Depends on: nothing. Land first — steps 2, 3 and 4 touch the same bar row.

## Goal

1. The back arrow goes **where you came from** and says so in its tooltip. Today the destination is a
   property of the editor's *theme*: `theme.close` carries nothing (`host.js:1077`) and the hub closes
   the iframe and re-renders the current screen's own grid (`app.js:4306` -> `closeThemeEditor()` at
   `:4239`). Open a clock design out of the **app** row's designs list and the arrow puts you on
   **clocks**.
2. **Start again** sits on the spine as a text button. It is not invented here: `openStartOver()`
   (`host.js:892`) and the `startOver` object (`:993-996`) exist, and today the only way to reach it is
   the bar's `extra` overflow (`:1088`), which needs the Done panel open first.

## Files owned (yours only)

`tools/orb-manager/web/runtime/host@1/host.js`, `tools/orb-manager/web/runtime/studio@1/studio.js`
(§Do it 5, `S.Layers`' head row), `tools/orb-manager/web/runtime/studio@1/studio.css` (§Do it 6, the
existing narrow-screen rule), `tools/orb-manager/web/runtime/studio@1/words.en.js` (the kit's words
file — it holds the `host.*` keys too; there is no `host@1/words.en.js`), `tools/orb-manager/web/app.js`,
`tools/orb-manager/runtime.go`, `tools/orb-manager/web/runtime/_selftest/headless-host.test.js`.

Do not touch `apps/clock/editor/clock-logic.js` or `watch-engine.js` — another step owns them.

## You have

- The bar is `h(S.TopBar, {…})` at `host.js:1075-1090`. Its back control is drawn by `S.TopBar`
  (`studio@1/studio.js:104-108`): `p.back ? h('button', { className: 'ui-ghost', onClick: p.back,
  title: p.backTip || W('studio.back') }, '←')`. The host today passes
  `back: function () { try { root.parent.postMessage({ type: 'theme.close' }, '*'); } catch (e) {} }`
  (`:1077`) and `backTip: W('host.back-to-the-themes-page')` (`:1078`; `studio@1/words.en.js:98`).
  There is no `host-dom.js` and no component list: `host@1/` holds `host.js` and `page.html` only.
- Step state is read from the URL once, beside the other session state at `host.js:452-464`
  (`stepS`, `startPick`, `chosen` all use the same `q(...)` helper). Add `from` there.
- `W()` is `Host.i18n.w` (`host@1/words.en.js:37-39`). Words are data files: the kit's are
  `words:kit@en` (`studio@1/words.en.js:4`, keys already namespaced `studio.*` / `host.*`), the
  clock's are `words:clock@en` (`apps/clock/editor/clock-words.en.js:4`), flights' are
  `words:flights@en` (`apps/flights/editor/flights-words.en.js:5`). A key lives in exactly one of
  them, and `data-lint.js` refuses anything but the one-statement shape.
- The hub opens an editor in exactly **one** place: `openThemeEditor`'s caller builds a `path` and calls
  `editorFrameSrc(row.slug, path)` at `app.js:4070`. `editorFrameSrc` (`:3980`-`3988`) is the only
  composer of a frame URL for an editor — it appends `et=<token>` and `uiThemeParam()` (`:3993`).
  `pageFrameSrc` (`:4109`) is the app **page** frame's neighbour and is not part of this.
- `theme.close` lands twice in the hub (`:4306` for the framed editor, `:4312` for the top-level
  listener) and both call `closeThemeEditor()` (`:4239`); the operator's Close button is wired to the
  same function (`:5564`, `#mn-theme-editor-close` in `index.html:431`).
- `runtime.go:263-264` builds its **own** back button for the refused-editor page
  (`button class="back"`, posts the same `{type:'theme.close'}`, labelled `hub.http.editor-back-to-themes`)
  and the comment at `:253` says the refusal page "carries its own way back". It needs no destination —
  it closes a frame that never opened an editor — so leave it, and say why in the PR body.
- Suite style: mount the host's editor against a made-up app and assert on the tree it renders — the
  start-sheet group (`tools/orb-manager/web/runtime/_selftest/headless-host.test.js:219`-`293`) is the
  model: it presses a card with the `press()` helper (`:102`) and then asserts the sheet came back
  (`:274`). The pointer test at `:421`-`424` is the precedent for spying that one callback ran.
- `S.Layers` starts with a head row — `h('div', { className: 'st-ph' }, h('span', { className:
  'ui-label' }, p.title …), cap…)` (`studio.js:1529-1533`, styled `justify-content: space-between` at
  `studio.css:65`) — and the host builds that left pane for **every** app at `host.js:945`-`954`. That
  head row is the spine (§Do it 5). The bar compacts at `studio.css:205` (`@media (max-width:1360px)`).
- Start again already exists twice: `openStartOver()` (`host.js:892`) and the `startOver` object
  (`:993-996`, its `on` resets through the session), rendered only as the first `extra` item
  (`:1088`) — so it is reachable today only once the Done panel is open.

## Do it

1. **Token.** `from` is one **opaque** string, whatever the launcher's own router understands. The
   hub's values are its view ids and the two answers it already keeps: `orb` (the board's Themes pane,
   `themeEditorFrom = "orb"` at `:4064`), `page` (`:4153`), plus `manage` (the home view's Theme
   library, `index.html:31`). The site's are `design`, `app`, `library`, `me` — the same message,
   interpreted by whoever receives it. Anything unrecognised is absent, and absent means today's
   behaviour exactly. One validator per side; the hub's refuses anything that is not one of **its**
   four, so a forged `from=anything` cannot move the hub anywhere it would not otherwise go.
2. **Read it** where the session reads its URL state (`host.js:452-464`, the `q(...)` helper that
   `stepS`/`startPick`/`chS` use): `var from = q('from')`. Keep it in the host's state and do **not**
   re-read `location.search` from the pane code (Risky #3 in the design).
3. **Send it.** In the `back:` closure the host passes to `S.TopBar` (`host.js:1077`), post
   `{ type: 'theme.close', from: from || null }`. Keep the message type — the hub (`app.js:4306`,
   `:4312`) and the site's bridge both already listen for `theme.close`, and adding a field is what
   lets the site fix its own arrow without a new message.
4. **Say it.** Same call site: `backTip` becomes a per-token line. `W('host.back.' + from)` for a
   token the kit knows, falling back to today's `W('host.back-to-the-themes-page')` (`:1078`;
   `studio@1/words.en.js:98`) for anything else — including every token the site invents for its own
   routes, so an unknown `from` never leaves the arrow with no tooltip. Add `host.back.orb`,
   `host.back.page`, `host.back.manage`, `host.back.library`, `host.back.design`, `host.back.app`,
   `host.back.me` beside `:98`, each naming the place in the words the hub already uses for it
   (`hub.http.editor-back-to-themes`, `hub.page.orbs-2`). Keep the `←` glyph and `.ui-ghost` as
   `S.TopBar` draws it (`studio.js:108`) — do not restyle the arrow.
5. **Put Start again on the spine.** Give `S.Layers`' head row one more optional control, the way the
   cap text is optional today (`studio.js:1533`): `p.start ? h('button', { className: 'ui-ghost st-sm',
   … }, p.start.label) : null`, and pass it from the host (`:945`) wired to the **same** handler the
   Done panel's `extra` item uses (`:1088` -> `startOver.on`) rather than a second copy of the reset.
   Reuse `.ui-ghost st-sm` — no new button style, no icon. Do not change the head row's padding.
   Placeholder until the owner chooses: **the row's exact contents and order.** Ship it as
   back-arrow-in-the-bar plus Start-again-at-the-top-of-the-list and say so in the PR body.
6. **Make room for it.** Extend the existing narrow-screen rule at `studio.css:205` so the head row's
   new button is the first thing to lose its label (or gains a `title` and shortens) — do not add a
   second media query and do not touch the clock host for this.
7. **The arrow keeps a working fallback.** `S.TopBar` draws `p.backTip || W('studio.back')` and the
   clock's Parts back chip is the same shape; leave both fallbacks in place. Do not make `backTip`
   required.
8. **Hub honours it.** Add `&from=` to the `path` the hub hands `editorFrameSrc` (`:4058-4062` — the
   one place the query is built), naming the view the press came from, and change the two `theme.close`
   handlers (`:4306`, `:4312`) to pass `m.from` to `closeThemeEditor(from)`. In `closeThemeEditor()`
   (`:4239`), after the pane is hidden and **before** the `loadThemes(themeIP)` re-read at `:4262`, call
   `show(from)` when `from` is one of the hub's own four and `show()` accepts it (`:173-181` returns
   false for anything that is not a real view — that return value is the guard, use it). Today's
   `themeEditorFrom` (`:4226`) stays what it is: it says *whose* editor the frame holds, which is not
   the same question as *where to return*. The existing re-reads stay: `show("manage")` already
   re-reads the library (`:180`).
9. **The fallback.** The finding's "falling back to /me" is a route the **site** owns. In the hub the
   fallback is today's behaviour: close, and stay where the frame stood. Do not invent a hub route for
   it. The site's half is named in the design doc as cross-repo work and is **not** in this step.
10. **The Go page keeps working**: `openThemePage` (`:4141`) sets `themeEditorFrom = "page"` and passes
    `from=page`; the refused-editor page built in `runtime.go:263-264` needs no change — it never
    opened an editor, and its own back button only closes the pane (say this in the PR body).
11. **Tests** in `headless-host.test.js`, existing style: back with no `from` posts `from: null`
    (assert the captured postMessage); `from=manage` posts `"manage"` and sets the tooltip from
    `host.back.manage`; `from=nonsense` behaves as absent; exactly one Start again control on the
    spine, and clicking it leaves the editor on the start step with the sheet drawn again — the same
    visible result the sheet group asserts at `:274`; the Done panel's `extra` item reaches the same
    handler (spy one flag the way `:421`-`424` does and assert both paths set it); a component-less
    app still renders a usable bar.

## Acceptance

- `node tools/orb-manager/web/runtime/_selftest/headless-host.test.js` — green, new checks included.
- `make check-editor` — green.
- `grep -n "theme.close" tools/orb-manager/web/runtime/host@1/host.js` shows the `from` field.
- Manual: hub -> app row -> a clock design -> arrow reads the apps copy and lands on the app row's
  designs list.

## Hard rules

- `host@1` serves four apps. Anything you render must render for a **component-less** app (flights)
  too: guard on `S.components.length`.
- Do not change what the arrow does when `from` is absent — same close, same grid.
- No new locale file; keys go in `words.en.js` only.
- Do not change `openStartOver`'s confirmation copy or its menu items (`:1000-1030`).
- If you need a tool the image lacks, stop and ask under QUESTIONS; never vendor or download at
  runtime as a workaround.
