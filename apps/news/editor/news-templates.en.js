// The news template table (v192-ed-design §FE2): the recommended start and every template's name
// and note, in English, the start sheet's copy. Scope and Paper are the looks the app shipped baked
// by hand (owner ruling, 2026-11-28: the two starting looks), reproduced exactly. The bake still
// owns the designs (news-bake.js PRESETS). Data only: the lint (tools/orb-manager/web/runtime/
// _selftest/data-lint.js) refuses anything but this one statement.
(window.OrbData = window.OrbData || {})["templates:news@en"] = {
  "recommend": "scope",
  "names": {
    "scope": { "name": "Scope", "note": "Phosphor green on near-black, two faint range rings, DejaVu Sans" },
    "paper": { "name": "Paper", "note": "Black ink on cream newsprint, a double rule, DejaVu Serif" }
  }
};
