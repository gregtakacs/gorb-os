# om-settings-1: the orb page's hosted mode

Step 1 of om-settings. Design: `docs/specs/om-settings-design.md` §3 and §7 in full, §9's
`main/net/words.en.json` table, §10's host-test rows. **Hard**: it touches the page's signing gate
(`ORB_NEEDS`, `orbFetch`), so a mistake here either breaks every phone's signed calls or makes a
phone send unsigned ones.

Firmware page only. **No C file, no Go file, no hub web file** changes in this step.

## 1. Files owned

```
main/net/settings.html              the marker, HOSTED, the seven gates of design §7
main/net/words.en.json              four new orb.settings.* words
tools/host_settings_page_test.py    new "hosted" block
```

`tools/host_page_auth_test.py` and `tools/host_orb_page_words_test.py` are run, not edited (if the
words test needs no edit to see the new keys, it must not be edited).

## 2. The change, point by point

All of it in `settings.html`. Keep each edit next to the code it gates, with a one-line comment
naming `om-settings-design §7`.

1. **Marker.** `<meta name="orb-hosted" content="1">` in `<head>`, after the viewport meta. Exactly
   this text: the hub matches it byte for byte (design §4.2).
2. **Flag.** In the "pairing and signing" block, beside `var STORE = "orbpair:v1";`:
   `var HOSTED = !!(window.orbHosted && window.orbHosted.v === 1);`
   The flag is read once, at load. Nothing else in the page writes `window.orbHosted`.
3. **`loadStatus`.** Replace `ORB_NEEDS = s.auth === 1;` with `ORB_NEEDS = s.auth === 1 && !HOSTED;`.
   With `HOSTED` the existing `if (!ORB_NEEDS) return pairedRun();` line then runs, so `pairRecall`
   is never called and `CUR` stays null: a hub-origin page never reads or writes `orbpair:v1`.
   `clockSync(s)` stays (harmless, and `useText` reads `nowO()`).
4. **`authView`.** `$("keysSec").hidden = !paired || !KEYS_ON || HOSTED;`
5. **`homeTip`.** First line: `if (HOSTED) return;`
6. **`pairedDraw`.** For the row with `d.you && c.id === d.you`:
   - when `HOSTED`, the suffix is `W("orb.settings.paired-you-manager")` instead of the `devW(...)`
     triple;
   - its Remove's `confirm` asks `W("orb.settings.paired-remove-manager-ask")` when `HOSTED`;
   - on success, when `HOSTED`: `say(msg, W("orb.settings.removed-manager")); loadPaired();` and
     return. It must **not** call `pairForget()` or `authView("unpaired")` (that would show the pair
     card inside Orb Manager). The phone's branch is unchanged.
7. **`pageBox`.** When `HOSTED`: do not create the Open button; the help line is
   `W("orb.settings.page-in-manager", { app: title })`. The photos variant's help line is replaced
   the same way.

Nothing else changes. In particular `orbFetch`, `orbSign`, `call`, `postJSON`, the pairing flow, the
factory reset flow and `restartOrb` are untouched: with `ORB_NEEDS` false they already take the
unsigned path, which the hub relay signs.

## 3. Words (`main/net/words.en.json`)

Add, in the file's existing `{"text": ...}` shape, near the neighbouring `orb.settings.paired-*`
keys:

```
"orb.settings.paired-you-manager": {"text": " · Orb Manager, showing this page"},
"orb.settings.paired-remove-manager-ask": {"text": "Unpair Orb Manager from this orb? It will ask to pair again before it can change anything."},
"orb.settings.removed-manager": {"text": "Orb Manager is no longer paired with this orb."},
"orb.settings.page-in-manager": {"text": "Open {app}'s page from the Themes tab in Orb Manager."}
```

No em dash. `{app}` is the placeholder form `orb.settings.page-own-help` already uses.

## 4. Tests (`tools/host_settings_page_test.py`)

Add a block documented in the module docstring as:

```
  hosted    om-settings §7: the orb-hosted marker; HOSTED read once from window.orbHosted; it
            gates exactly ORB_NEEDS, keysSec, homeTip, the paired-you row and pageBox's Open,
            and the phone's signing path does not mention it
```

Checks (each a `check(...)` with a sentence):

- the built page (`orb_page_words.built("settings")`) contains `<meta name="orb-hosted" content="1">`
  exactly once, inside `<head>`;
- `var HOSTED = !!(window.orbHosted && window.orbHosted.v === 1);` appears exactly once;
- `ORB_NEEDS = s.auth === 1 && !HOSTED;` appears, and `ORB_NEEDS = s.auth === 1;` does not;
- `HOSTED` is referenced inside `authView`, `homeTip`, `pairedDraw`, `pageBox` and `loadStatus` and
  in no other function (extract function bodies by the existing regex approach);
- `orbSign` and `orbFetch` bodies do not mention `HOSTED` or `orbHosted`;
- `orbHosted` appears only in the `HOSTED` declaration;
- inside `pairedDraw`, the hosted success branch contains neither `pairForget` nor `authView(`;
- the four new words are named in the page and exist in `words.en.json`, and none contains U+2014.

Then a node-free behavioural check: run the script under esprima only (as the file already does);
no new dependency.

## 5. Verify

```
python3 tools/host_settings_page_test.py
python3 tools/host_page_auth_test.py
python3 tools/host_orb_page_words_test.py
make check-host
make check-hub
```

`make check-host` runs every `tools/host_*_test.py`; it is the firmware-side gate. `make check-hub`
is run because the hub's later tests read `settings.html` and it must stay green now. Do not run
`idf.py build` into the repo's `build/` folder.

## 6. Out of scope

The hub (steps 2 to 5). `orb_net.c` (`h_index` serves the page as before). The phone's behaviour: if
any phone-path line changes, the step has failed.

## 7. Report

The diff stat, the five verify outputs' last lines, and the seven gate points with the line each
landed on.
