// The clock editor's depth table (clock-bench-phase1-design §4.3): for each inspector pane, the
// fields shown first (look, at most five) and the ones behind Fine-tune (fine); every field not
// listed is in the Watchmaker drawer, unchanged. Keys are the fields' words keys. Zion's file.
// Data only: the lint (tools/orb-manager/web/runtime/_selftest/data-lint.js) refuses anything
// but this one statement; the clock's walk (headless-words.test.js) refuses a key no field has.
(window.OrbData = window.OrbData || {})["depth:clock"] = {
  "hand": { "look": ["clock.style", "clock.finish", "clock.colour", "clock.casts-a-shadow", "clock.copy-look-hands"],
            "fine": ["clock.length", "clock.width", "clock.moves", "clock.lume", "clock.shading", "clock.shadow-distance", "clock.shadow-softness", "clock.shadow-opacity", "clock.shadow-tint",
                     "clock.shows", "clock.aligned-to", "clock.angle", "clock.distance", "clock.fit", "clock.calibrate", "clock.name"] },
  "dial": { "look": ["clock.classic", "clock.vivid", "clock.custom", "clock.finish", "clock.scales"],
            "fine": ["clock.texture", "clock.direction", "clock.skeleton", "clock.quick-set"] },
  "timing": { "look": ["clock.frame-rate"],
              "fine": ["clock.pace", "clock.plan", "clock.balance-beats"] },
  "geartrain": { "look": ["clock.metal"],
                 "fine": ["clock.rear-wheels", "clock.spokes", "clock.train-angle"] },
  "movement": { "look": ["clock.plate"],
                "fine": ["clock.image"] },
  "light": { "look": ["clock.mood"],
             "fine": ["clock.strength", "clock.temperature", "clock.shadow-direction"] },
  "case": { "look": ["clock.metal"] },
  "outer": { "look": ["clock.strength", "clock.temperature", "clock.from"],
             "fine": ["clock.hue", "clock.colour-tint"] },
  "glass": { "look": ["clock.glass-overlay", "clock.your-own-overlay", "clock.screen-lines", "clock.on-the-orb"],
             "fine": ["clock.overlay-blend", "clock.overlay-strength", "clock.overlay-size", "clock.overlay-rotate", "clock.overlay-across", "clock.overlay-up",
                      "clock.line-strength", "clock.line-spacing", "clock.line-weight"] },
  "sound": { "look": ["clock.voice", "clock.pattern", "clock.chime-hour"],
             "fine": ["clock.beat", "clock.chime-q1", "clock.chime-half", "clock.chime-q3"] },
  "subdial": { "look": ["clock.style", "clock.colour", "clock.radius", "clock.drop-shadow", "clock.drop-distance"],
               "fine": ["clock.drop-softness", "clock.drop-opacity", "clock.vivid", "clock.custom", "clock.rim", "clock.angle", "clock.distance", "clock.name"] },
  "window": { "look": ["clock.format", "clock.time-as-digits", "clock.style", "clock.typeface", "clock.text-colour"],
              "fine": ["clock.own-font-row", "clock.tokens", "clock.time-tokens", "clock.text-size", "clock.case", "clock.background", "clock.angle", "clock.distance", "clock.name"] },
  "moon": { "look": ["clock.style", "clock.moon-colour", "clock.radius"],
            "fine": ["clock.background", "clock.ring-colour", "clock.angle", "clock.distance", "clock.name"] },
  "flare": { "look": ["clock.kind", "clock.text", "clock.typeface", "clock.foreground", "clock.size"],
             "fine": ["clock.own-font-row", "clock.format", "clock.time-as-digits", "clock.tokens", "clock.time-tokens", "clock.weight", "clock.style", "clock.letter-spacing", "clock.angle", "clock.distance", "clock.name"] },
  "opening": { "look": ["clock.shape", "clock.style", "clock.radius"],
               "fine": ["clock.frame-colour", "clock.through-it", "clock.angle", "clock.distance", "clock.name"] },
  "wheel": { "look": ["clock.shows", "clock.form", "clock.typeface", "clock.disc-colour", "clock.figures"],
             "fine": ["clock.own-font-row", "clock.figure-size", "clock.outer-diameter", "clock.inner-diameter", "clock.direction", "clock.name"] },
  "cutout": { "look": ["clock.wheel", "clock.shape", "clock.frame"],
              "fine": ["clock.width", "clock.height", "clock.move-across", "clock.move-down", "clock.magnifier", "clock.name"] },
  "index": { "look": ["clock.style"],
             "fine": ["clock.wheel", "clock.colour", "clock.width", "clock.glow", "clock.name"] }
};
