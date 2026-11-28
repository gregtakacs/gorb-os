// The news editor's depth table (v192-ed-design §FE1): for each step, the fields shown first (look,
// at most five) and the ones behind Fine-tune (fine); every field not listed is in the Typesetter
// drawer, unchanged, so no control is lost. Keys are the fields' words keys, and every pane is a
// step id. Data only: the lint (tools/orb-manager/web/runtime/_selftest/data-lint.js) refuses
// anything but this one statement; the news suite refuses a key no field of that step carries.
(window.OrbData = window.OrbData || {})["depth:news"] = {
  "plate": { "look": ["news.plate.kind", "news.plate.centre", "news.plate.rim", "news.plate.colour", "news.plate.picture"],
             "fine": ["news.plate.rings", "news.plate.ring", "news.plate.under", "news.read.memory", "news.read.fonts"] },
  "masthead": { "look": ["news.mast.text", "news.mast.face", "news.mast.top"],
                "fine": ["news.mast.size", "news.mast.bold", "news.mast.foot", "news.mast.rule", "news.mast.rule-colour", "news.read.memory", "news.read.fonts"] },
  "headlines": { "look": ["news.head.face", "news.head.ink", "news.head.accent"],
                 "fine": ["news.head.size", "news.head.small", "news.head.bold", "news.read.memory", "news.read.fonts"] },
  "sources": { "look": ["news.meta.face", "news.meta.colour"],
               "fine": ["news.meta.size", "news.meta.bold", "news.meta.warning", "news.read.memory", "news.read.fonts"] },
  "card": { "look": ["news.card.face", "news.card.ink", "news.read.memory"],
            "fine": ["news.card.size", "news.card.bold", "news.card.rule", "news.card.rule-colour", "news.read.fonts"] },
  "footer": { "look": ["news.foot.face", "news.foot.colour"],
              "fine": ["news.foot.size", "news.foot.bold", "news.foot.warning", "news.read.memory", "news.read.fonts"] }
};
