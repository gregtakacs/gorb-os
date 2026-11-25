// The flights template table (v192-ed-design §FE2): the recommended start and every preset's
// name and note, in English — the start sheet's copy, so it is words, not engine strings. The
// engine still owns the designs; a preset this file leaves out keeps its engine's own title and
// its ground-and-arm note (flights-editor.js's templates getter). The gallery's order is random,
// so this table orders nothing. `recommend` is the key the sheet's one card names — the same
// preset `start` opens, so the two cannot disagree. Data only: the lint (tools/orb-manager/web/
// runtime/_selftest/data-lint.js) refuses anything but this one statement.
(window.OrbData = window.OrbData || {})["templates:flights@en"] = {
  "recommend": "modern",
  "names": {
    "modern": { "name": "Scope", "note": "Phosphor graticule · wedge arm · the home map under the traffic" },
    "paper": { "name": "Paper", "note": "Aviation chart · needle arm · tens round the rose" },
    "brass": { "name": "Brass", "note": "Brass instrument · pointer arm · compass figures" },
    "blueprint": { "name": "Blueprint", "note": "Blueprint · drafting line · degrees round the rose" },
    "station": { "name": "Station", "note": "Flat colour · plain line arm · a clear bezel, no figures" },
    "celestial": { "name": "Celestial", "note": "Galaxy ground · line arm · N E S W at the rose" },
    "silver": { "name": "Silver", "note": "Brass ground, silver frames · needle arm · compass figures" },
    "sectional": { "name": "Sectional", "note": "Sectional chart · line arm · degrees round the rose" }
  }
};
