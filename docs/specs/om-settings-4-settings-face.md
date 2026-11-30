# om-settings-4: the Orb settings face, and the pair bar that carries pairing

Step 4 of om-settings. Design: `docs/specs/om-settings-design.md` §6.2, §6.3, §8 rows H7 and H8 (UI
halves), §9's hub words. **Hard**: it adds a cross-origin `message` boundary to the hub page and
moves the hub's own pairing flow, so a mistake either lets a framed page drive the hub UI or leaves
Orb Manager unable to pair. Base: step 3 (the frame route, the relay and the pair header exist).

Hub web UI only (plus the words file). **No Go file except tests that pin web ids; no C; no page.**

## 1. Files owned

```
tools/orb-manager/web/index.html     the settings tab + card; the pair bar's new elements; #mn-paircard and the pair tab removed
tools/orb-manager/web/tabs.js        the face's open/close, the message listener, the pair flow retargeted, the pair card code removed
tools/orb-manager/web/app.js         only where it references the removed pair ids (grep), and the orb switch blanking the frame
tools/orb-manager/web/app.css        the frame's size (fills the card, min-height 70vh), the bar's code row
tools/orb-manager/web/words.en.js    hub.page.orb-settings, -title, hub.settings.opening, -pair-first, -fw-too-old, -unreachable; removal of words only the pair card used
tools/orb-manager/jscheck_test.go    a source assertion on the listener (§5)
tools/orb-manager/ui_test.go         ids it pins, if any, follow the markup
tools/orb-manager/README.md          the faces paragraph
```

The Location and Wi-Fi faces and the Apps rotation are **step 5**, not this step: leave them in place
here, so this step's diff is only the new face and the pairing move.

## 2. Markup (`index.html`)

- In `#orb-tabs`, **first**: `<button class="tab on" data-tab="settings" role="tab"
  data-w="hub.page.orb-settings"></button>`; remove `class="on"` from the Location button; remove the
  `data-tab="pair"` button.
- A card `<article class="card tabpane" data-tab="settings" id="mn-settingscard">` holding
  `<p class="hint" id="mn-settings-state"></p>`, a veil `<div class="edveil" id="mn-settings-veil"
  hidden></div>` (reuse the editor veil's class) and
  `<iframe id="mn-settings-frame" sandbox="allow-scripts allow-same-origin allow-forms allow-modals"
  referrerpolicy="no-referrer" data-w-title="hub.page.orb-settings-title"></iframe>`.
  No `allow-top-navigation`, `allow-popups`, `allow-downloads`.
- `#mn-pairbar` gains, after `#mn-pairbar-go`: `<button id="mn-pairbar-cable" type="button" hidden
  data-w="hub.page.pair-over-the-cable"></button>`, then a row `<div class="row paircode"
  id="mn-pairbar-code" hidden><span id="mn-pairbar-code-what"></span> <span class="hint"
  id="mn-pairbar-code-state"></span></div>` and `<span class="hint" id="mn-pairbar-msg"></span>`.
- Remove `#mn-paircard` entirely.

## 3. The face (`tabs.js`)

- `tabOffered("settings")` is `!!current.ip`. The router's fallback face becomes `"settings"` when
  offered, else `"fw"`; the file's last line `showTab("orb")` becomes `showTab("settings")`.
- `showTab`: `else if (name === "settings") lazyTab("settings", settingsOpen);`.
- `settingsOpen()`:
  1. `const gen = ++settingsGen;` state line empty, veil `hub.settings.opening` shown.
  2. `hubFetch("/api/orb/settings-frame?mac=" + encodeURIComponent(current.mac))`; a refusal: state
     line `W("hub.settings.unreachable", {why: said(j) || ...})`, veil hidden, return.
  3. `gen` stale: return. `paired === false`: `pairBar(true)`, state line `hub.settings.pair-first`,
     frame `src` untouched (stays `about:blank`), veil hidden, return.
  4. `settingsOrigin = j.data.origin`; `frame.src = origin + "/?st=" + encodeURIComponent(token) +
     "&look=" + (look === "dark" ? "dark" : "light") + "#settings"` with `look` from
     `window.OrbUI.theme.get()` as `pageFrameSrc` reads it.
  5. Frame `load`: veil hidden (cross-origin `contentDocument` is null, as `edVeil` reasons).
- `settingsClose()`: `frame.src = "about:blank"`, `settingsOrigin = ""`, `settingsGen++`,
  `tabLoaded.delete("settings")`. Called when the orb view is left or `current` changes (find the
  place `orbTabsReset` runs; call it there), and when a pair-needed message arrives.
- After a pairing lands (`pairLanded` success), if the settings face is showing, `settingsClose()`
  then `showTab("settings")` so it reopens paired.

## 4. The pair bar carries pairing

- `#mn-pairbar-go.onclick = pairStart` (no `showTab("pair")`).
- `#mn-pairbar-cable.onclick = pairCablePress`; it is shown when `current.port` is set, as
  `pairReadList` did for `#pr-cable`.
- `pairStart`, `pairShowCode`, `pairWatch`, `pairPollTick`, `stopPairPoll`, `pairLanded`,
  `pairSeedWiped`, `pairCablePress`: change `#pr-code` to `#mn-pairbar-code`, `#pr-code-what` to
  `#mn-pairbar-code-what`, `#pr-code-state` to `#mn-pairbar-code-state`, `#pr-msg` to
  `#mn-pairbar-msg`, `#pr-pair` to `#mn-pairbar-go`. Logic unchanged. Where they called
  `pairReadList()` to refresh the list, call `pairAuthSeen`'s re-check instead
  (`pairDoor("GET", "/api/orb/paired?ip=" + ...)` then `pairBar(false)`), because the list is gone.
- Remove `pairOpen`, `pairReadList`, `pairRenderList`, `pairAgo`, `pairKeysSeen`, `pairForm`,
  `pairTypeGate`, `pairMint` and their `onclick` bindings, **each only after a grep shows no caller
  left** (`grep -n "<name>" web/*.js`); quote the grep in the report.
- `pairBar`, `pairAuthSeen`, `pairRefusalText`, `pairRefused`, `pairNoticed` stay.

## 5. The message listener

```js
window.addEventListener("message", (ev) => {
  const frame = $("#mn-settings-frame");
  if (!frame || !settingsOrigin) return;
  if (ev.source !== frame.contentWindow || ev.origin !== settingsOrigin) return;
  if (!ev.data || ev.data.orbSettings !== "pair-needed") return;
  settingsClose();
  pairKnownFor = "";
  pairBar(true);
  $("#mn-settings-state").textContent = W("hub.settings.pair-first");
});
```

It reads nothing else from `ev.data`, never evaluates it, never writes it into the DOM. The
`jscheck_test.go` assertion: the listener's source contains both `ev.source !== frame.contentWindow`
and `ev.origin !== settingsOrigin` before any other use of `ev.data`, and `tabs.js` has exactly this
one `"message"` listener. `app.js`'s existing `themeBridge` listener is untouched: it already ignores
any message whose `ev.source` is not `#mn-theme-editor-frame`'s window, so the settings frame cannot
reach the editor bridge; a second `jscheck_test.go` assertion pins that `themeBridge` still checks
`ev.source !== frame.contentWindow` and `ev.origin !== themeEditorOrigin`.

## 6. Words

Add the six `hub.page.orb-settings`, `hub.page.orb-settings-title`, `hub.settings.*` keys of design
§9 (step 2 may already have added some; add only the missing). Remove `hub.page.pairing`,
`hub.page.pairing-loads-with-this-tab`, `hub.page.pair-over-the-lan-the-orb-shows-a`, the key/scope
form's words and any other key that no file names any more (grep each in `web/`, `*.go`; a key named
anywhere stays). Keep `hub.page.pair-over-the-cable` and `hub.page.pair-now`.

## 7. Verify

```
cd tools/orb-manager && go test -run 'TestAppJS|TestIndexHTML|TestJSChecker|TestClient|TestScope|TestUI|TestSettings' -count=1 .
make check-hub
```

and one manual-free check in the report: `grep -c 'data-tab="pair"' tools/orb-manager/web/index.html`
prints 0, `grep -c 'data-tab="settings"'` prints 2 (the button and the card).

## 8. Out of scope

Location, Wi-Fi and Apps rotation removal (step 5). The Go side (steps 2, 3). The hub's
`/api/orb/keys` and `/api/orb/paired/remove` routes stay (design Owner question 5).

## 9. Report

Diff stat, verify tails, the grep proof for each removed function and word, and the two counts.
