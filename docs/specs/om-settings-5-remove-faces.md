# om-settings-5: the Location and Wi-Fi faces leave, and the Apps face loses rotation and order

Step 5 of om-settings, the last. Design: `docs/specs/om-settings-design.md` §6.1 and §9's removal
rule. Plain UI removal: no signing, relay, auth or CSP is touched. Base: step 4 (the Orb settings
face is the default; the Pairing face is already gone).

Hub web UI only. **No Go file except tests that pin removed web ids; no C; no page.**

## 1. Files owned

```
tools/orb-manager/web/index.html     the Location, Places/Maps and Wi-Fi cards and their two tab buttons; #mn-apps-rot; one hint line
tools/orb-manager/web/tabs.js        the faces' code with no caller left; renderRotation, sortable, the grip/checkbox in appRow
tools/orb-manager/web/app.js         only Wi-Fi-face code with no caller left (the #j-* handlers), by grep
tools/orb-manager/web/app.css        rules that only the removed markup used (by grep of the class names)
tools/orb-manager/web/words.en.js    hub.apps.order-is-on-the-orb added; words nothing names any more removed
tools/orb-manager/jscheck_test.go    expectations that named removed functions
tools/orb-manager/ui_test.go         ids it pins, if any
tools/orb-manager/README.md          the faces paragraph
```

## 2. The rule for every deletion

The cable setup's join dialog keeps its Wi-Fi and location steps (owner, 2026-11-30). It calls
`homeCityList`, `homeFind` and `buildPlaceMaps` (`app.js` around `joinWhere*` and the journey's
maps step), and through them helpers that the Location face also used. So:

1. Remove the markup first.
2. For each function, id and CSS class the removed markup or face used, run
   `grep -n "<name>" tools/orb-manager/web/*.js tools/orb-manager/web/index.html tools/orb-manager/*.go`.
   Delete it only when nothing outside the removed code names it. Quote each grep in the report.
3. Kept for certain (do not delete even if a grep looks empty; then the grep is wrong): `homeCityList`,
   `homeFind`, `buildPlaceMaps` and every function `buildPlaceMaps` reaches (`mapsTile`,
   `mapsTemplate`, `mapsLevel`, `mapsZooms`, `mapsScale`, `loadMapsKit`, `hubData`, `mapsPlaces`, or
   whatever its body actually calls: read it), `loadCarousel`, `carouselPost` if `app.js` calls it,
   and `updAllRotation` in `app.js`.
4. `#maps-mask` / `#mm-retry` stay if anything left references them.

## 3. Location, Places and Maps face

Remove both `<article class="card tabpane" data-tab="orb">` cards and the `data-tab="orb"` tab
button. In `tabs.js`: the `name === "orb"` branch of `showTab`, `tabOffered`'s fallback to `"orb"`
(already `"settings"`/`"fw"` after step 4), and the face's functions by §2 (`loadHome`, `homeLeaflet`,
`homeMapReady`, `homePin`, `homeShow`, `homeClearPend`, `homePropose`, `homeLine`, `stopHomeWake`,
`loadPlaces`, `placesLine`, `placeSearch`, `placeValue`, `loadMaps`, `mapsPreview`, `autoMaps`,
`mapsCompute`, `mapsListing`, the `#maps-*`, `#home-*`, `#places` handlers, and so on: the list is
whatever §2 proves, not this one).

## 4. Wi-Fi face

Remove `#mn-wificard` and the `data-tab="wifi"` button; `tabOffered`'s `wifi` row; `showTab`'s
`wifi` branch; `wifiOpen`; the `#j-*` handlers in `app.js` (`#j-rescan`, `#j-ssid`, `#j-go`,
`#j-pass-show` in the `[["#sp-pass", "#sp-pass-show"], ["#j-pass", "#j-pass-show"]]` loop: keep the
`#sp-*` pair) and `loadNetworks`/`applyWifiChoice` **only if** the join dialog does not call them
(**unverified**: `loadNetworks` fills `#j-ssid`; read whether `#sp-*` has its own loader).

## 5. Apps face

- Remove `<div id="mn-apps-rot"></div>` and its comment; add under the list
  `<p class="hint" data-w="hub.apps.order-is-on-the-orb"></p>`.
- `tabs.js`: remove `renderRotation`, `sortable`, `carFocus`, and in `appRow` the grip button and the
  rotation checkbox (`opt.sort`, `e.car.rotate`); `renderAppsTab` stops passing `sort`. The list
  keeps the dial's order: `appRows` still sorts by `carData` (read-only).
- Words used only by the removed rotation UI (`hub.apps.rotate-apps`,
  `hub.apps.rotation-on-tick-the-apps-it-stops`, `hub.apps.rotation-off`,
  `hub.apps.drag-to-order-the-apps-rotation`, `hub.apps.drag-to-set-the-order-the-knob-and`,
  `hub.apps.drag-to-move-title-in-the-carousel`, `hub.apps.move-title`,
  `hub.apps.rotation-stops-on-title`, `hub.apps.title-is-in-the-rotation`,
  `hub.apps.title-is-out-of-the-rotation`, `hub.apps.t-is-now-number-indexof-in-the`) go, each after
  its grep.

## 6. Words

Add `"hub.apps.order-is-on-the-orb": { "text": "The order of the apps and the rotation are set in Orb settings." }`.
Remove every key the grep of §2 shows unused. No em dash in the new word.

## 7. Verify

This is the chain's last step, so its verify is the full hub gate plus the host suite:

```
cd tools/orb-manager && go test -count=1 .
make check-hub
make check-host
```

and in the report: `grep -c 'data-tab="orb"\|data-tab="wifi"\|mn-apps-rot' tools/orb-manager/web/index.html`
prints 0; `grep -n 'function homeCityList\|function homeFind\|function buildPlaceMaps' tools/orb-manager/web/tabs.js`
prints three lines.

## 8. Out of scope

The Go door and relay, the Orb settings face, the pair bar, the page. Removing hub control routes
(design Owner question 5).

## 9. Report

Diff stat (expect mostly deletions), the verify tails, every §2 grep, the two report greps.
