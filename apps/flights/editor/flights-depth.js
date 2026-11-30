// The flights editor's depth table (v192-ed-design §FE1): for each pane, the fields shown first
// (look, at most five) and the ones behind More (fine); every field not listed is in the Pilot
// drawer, unchanged, so no control is lost. Keys are the fields' words keys, and every pane is a
// step id. Data only: the lint (tools/orb-manager/web/runtime/_selftest/data-lint.js) refuses
// anything but this one statement; the flights suite (headless-arm.test.js) refuses a key no
// field of that step carries. The three names a flights pane wears (Basic / More / Pilot) are
// the app's own, in flights-words.en.js; the kit draws no header over the shallowest group.
(window.OrbData = window.OrbData || {})["depth:flights"] = {
  "scope": { "look": ["flights.scope.ground", "flights.scope.face", "flights.scope.ticks", "flights.scope.figures", "flights.scope.rings"],
             "fine": ["flights.scope.ground-picture", "flights.scope.detail", "flights.scope.ground-grid", "flights.scope.ground-stars",
                      "flights.scope.cross", "flights.scope.ticks-colour", "flights.scope.ticks-style", "flights.scope.bearing-figures-colour", "flights.scope.bearing-figures-typeface",
                      "flights.scope.range-rings-colour", "flights.scope.lubber", "flights.scope.home", "flights.scope.scale", "flights.scope.overlay"] },
  "map": { "look": ["flights.map.map", "flights.map.look", "flights.map.water", "flights.map.roads", "flights.map.airports"],
           "fine": ["flights.map.names", "flights.map.strength", "flights.map.dots", "flights.map.typeface", "flights.map.size", "flights.map.what-is-drawn-towns", "flights.map.what-is-drawn-borders"] },
  "arm": { "look": ["flights.arm.style", "flights.arm.one-turn", "flights.arm.depth", "flights.arm.tail", "flights.arm.hub"],
           "fine": ["flights.arm.length", "flights.arm.colour", "flights.arm.metal", "flights.arm.blade", "flights.arm.line-width", "flights.arm.tail-colour", "flights.arm.tail-strength", "flights.arm.halo", "flights.arm.picture", "flights.arm.size", "flights.arm.cost"] },
  "planes": { "look": ["flights.planes.draw", "flights.planes.family", "flights.planes.size", "flights.planes.heading", "flights.planes.planes-picture"],
              "fine": ["flights.planes.ground", "flights.planes.shadow", "flights.planes.sel-style", "flights.planes.sel-colour", "flights.planes.em-style", "flights.planes.em-colour"] },
  "words": { "look": ["flights.words.face", "flights.words.size"],
             "fine": ["flights.words.body", "flights.words.accent", "flights.words.accent2", "flights.words.quiet", "flights.words.warning"] },
  "frames": { "look": ["flights.frames.style", "flights.frames.frames-picture"],
              "fine": ["flights.frames.fill", "flights.frames.opacity", "flights.frames.edge", "flights.frames.pad", "flights.frames.shadow", "flights.frames.card-width", "flights.frames.card-place", "flights.frames.frames-corners"] }
};
