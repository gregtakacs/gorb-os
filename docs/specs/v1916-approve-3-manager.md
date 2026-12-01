# v1916-approve-3: every Orb Manager install press shows the capability confirm first

## Goal

Slice v1916-approve, ruling D53 (`docs/app-platform-plan.md` §0.17, read it whole first). Orb
Manager installs apps over the orb's LAN door: a newer app is installed without any glass question
and, today, without the owner ever seeing what the app may do. D53 puts the install confirm, with
the capabilities the container declares, on the page where the install is requested. This step adds
that confirm, in Orb Manager's own modal and words, to every press that installs or updates an app
on an orb, and fixes a firmware bug that would make the confirm lie: the orb's `/api/v1/apps` rows
print the caps into a 40-byte buffer, and an app declaring many caps gets an EMPTY caps string,
which reads as "uses nothing beyond its own screen".

## Read first

- `docs/app-platform-plan.md` §0.17 (D53) and §0.8 (D19).
- `tools/orb-manager/web/tabs.js`: lines 365-410 (`APP_CAP_WORDS`, `CAP_UNKNOWN_PREFIX`,
  `CAP_EMPTY_SENTENCE`, `capWords`, `capSentence` — pinned with the site; do not change them),
  476-500 (`appRows`: a row `e` has `e.installed`, `e.card` (the orb's card row, `caps` a
  comma-space string such as `"power, net"`), `e.lib` (the hub shelf's file, `caps` an array)),
  670-700 (which button a row gets), 715-775 (`installButton`, `installRun`: `fromCard` decides
  which bytes the run sends: the card file when `!force && e.card.ok`, else the shelf file).
- `tools/orb-manager/web/app.js`: `askConfirm` (~5666-5720: title, body, detail, yes, no, safe),
  the two editor presses that install an app (`m.type === "theme.update"` ~4570-4600 and the
  `appMissing` offer ~5095-5120), `streamInstall` (~2323).
- `tools/orb-manager/web/words.en.js` — the `hub.apps.*` and `hub.editor.*` rows; every word the
  page shows lives here (`W(key, {vars})`).
- `tools/orb-manager/cableglass_ui_test.go` and `ui_test.go` `TestThemeDeleteAsksBeforeRemoving`
  — the static style (read `app.js`/`tabs.js`, cut the function, assert order).
- `tools/orb-manager/setupflow_ui_test.go` and `pagelive_test.go` — the live style: the hub's real
  page in headless Chromium against `internal/orbfake` through the hub's proxy; it skips without
  a Chromium. `internal/orbfake/apps.go` (`serveAppInstall`, card apps) for what the fake serves.
- `main/net/orb_net.c` ~8740-8810 (`apps_send_installed`: `caps[40]`) and ~9080-9100 (the card
  rows: `caps[40]`); `main/app/orb_app_manifest.c` `orbapp_caps_names` (~601) and its header.
- `tools/host_orbapp_reader_test.py` (~232-245: the `caps` probes) and
  `tools/host_orbapp_scan_test.py` (~600-740: the apps-row bound arithmetic against `APPS_ROW_MAX`).

## Files owned

- modify: `tools/orb-manager/web/tabs.js` — the confirm in `installRun`, a caps helper
- modify: `tools/orb-manager/web/app.js` — caps on the two editor install confirms
- modify: `tools/orb-manager/web/words.en.js` — the new words
- create: `tools/orb-manager/installconfirm_ui_test.go` — static and live tests
- modify: `main/app/orb_app_manifest.h` — `ORBAPP_CAPS_NAMES_MAX`
- modify: `main/net/orb_net.c` — the two `caps[40]` buffers sized by it
- modify: `tools/host_orbapp_reader_test.py` — all nine caps fit the constant
- modify: `tools/host_orbapp_scan_test.py` — only if its row-bound arithmetic must learn the new size
- modify: `tools/orb-manager/web/runtime/_selftest/hub-text-before.json` — only if `make check-web`'s
  hub-text check requires the new words recorded (it compares texts the page draws at load)

## Contract

### Firmware

`#define ORBAPP_CAPS_NAMES_MAX 72` in `main/app/orb_app_manifest.h`, with a comment: the nine owner
cap names joined by ", " are 65 bytes plus the NUL. Both `caps[40]` buffers in `orb_net.c` become
`caps[ORBAPP_CAPS_NAMES_MAX]`. A host check in `host_orbapp_reader_test.py` calls
`orbapp_caps_names` with every owner cap bit set into a buffer of exactly `ORBAPP_CAPS_NAMES_MAX`
and requires success and the full list; the apps-row bound check must still hold against
`APPS_ROW_MAX` (raise `APPS_ROW_MAX` only if the arithmetic says so, and say why in its comment).

### Orb Manager: the confirm

`installRun(e, btn, txt, name, force)` asks before `fpOpen()` and before any byte leaves:

```js
const caps = runCaps(e, force);            // the caps of the bytes THIS run sends
if (!await askConfirm({
  title: W(force ? "hub.apps.update-confirm-title" : "hub.apps.install-confirm-title", { title }),
  body:  W(force ? "hub.apps.update-confirm-body" : "hub.apps.install-confirm-body", { title, version, orb }),
  detail: caps === null ? W("hub.apps.caps-unknown") : W("hub.apps.caps-confirm", { caps: capSentence(caps) }),
  yes: name, safe: true,
})) { txt.textContent = W("hub.apps.install-not-started", { title }); return false; }
```

- `runCaps(e, force)` (in tabs.js): the run's source is the card file when `!force && e.card &&
  e.card.ok`, else the shelf file `e.lib`. Card: split `e.card.caps` on ", " (an empty string is the
  empty list); a card row with no `caps` key → `null`. Shelf: `e.lib.caps` when it is an array, an
  absent `caps` (the Go side omits an empty list) → `[]`; no `e.lib` → `null`.
- `null` (the hub cannot tell) still lets the owner go on, but the detail says so; never print
  `CAP_EMPTY_SENTENCE` for an unknown list.
- `version` is the version of the bytes the run sends (`e.card.version` or `e.lib.version`); `orb`
  is the orb's name, or its address when it has none.
- Cancel (or Escape, or a click on the scrim) → nothing written, the progress panel never opens,
  the row's note says the install did not start.
- The two editor presses in app.js (`theme.update`, the `appMissing` offer) keep their own titles
  and bodies and gain the same caps `detail` (their run sends the shelf file: caps from the
  `libCache.apps` entry for that slug; no entry → the unknown sentence).
- Automatic installs with no press (the join's and the wiped card's Clock seed) are unchanged.
- The firmware dialog (`#ff-go`) is already a confirm the owner opens and presses; unchanged.

### Words (`tools/orb-manager/web/words.en.js`)

| key | text |
|---|---|
| `hub.apps.install-confirm-title` | `Install {title}?` |
| `hub.apps.update-confirm-title` | `Update {title}?` |
| `hub.apps.install-confirm-body` | `{title} {version} goes onto {orb}. It starts working as soon as it is installed.` |
| `hub.apps.update-confirm-body` | `{orb} gets {title} {version} in place of the copy it has.` |
| `hub.apps.caps-confirm` | `This app {caps}.` |
| `hub.apps.caps-unknown` | `Orb Manager could not read what this app may use. The orb still checks its signature before installing it.` |
| `hub.apps.install-not-started` | `{title} was not installed: the install was not started.` |

(`capSentence` returns phrases like "uses the network, and reads your location", so "This app
{caps}." reads as a sentence. No em dash in any new word.)

## Behaviour and edge cases (tests)

Static (`installconfirm_ui_test.go`, cableglass style):
1. In `installRun`, `askConfirm(` comes before `fpOpen()` and before `streamInstall(`, and its
   detail is built from `capSentence(` of `runCaps(`.
2. Each of the two editor presses passes a `detail` built from `capSentence(` (or the unknown word)
   before its `streamInstall(`.
3. Every new key above exists in words.en.js, and no new user-visible string literal was added to
   tabs.js or app.js (the existing prose checks in jscheck_test.go must stay green).

Live (headless Chromium, orbfake, skipping without a Chromium as the other live tests do):
4. A shelf app declaring `net` and `location`: pressing Install opens the modal whose detail reads
   `This app uses the network, and reads your location.`; Cancel → orbfake saw no install and no
   card write; the progress panel is not open.
5. Pressing Install again and confirming → orbfake records the install; the row re-reads.
6. A card-resident app with caps `""` → the detail is `This app uses nothing beyond its own screen.`
7. An Update press (shelf newer than the dial) → the update title, the caps of the shelf file.
8. Layout: with an app declaring all nine caps, at 360 px and 800 px viewport widths the modal's
   OK and Cancel buttons are inside the viewport and the document has no horizontal scroll
   (`scrollWidth <= clientWidth`).

Firmware (host):
9. All nine owner caps fit `ORBAPP_CAPS_NAMES_MAX`; the apps-row bound still holds.

## Acceptance criteria

1. `cd tools/orb-manager && go test ./... 2>&1 | tail -15` → ok (the live tests run when a
   Chromium is on PATH; say in your report whether they ran or skipped).
2. `python3 tools/host_orbapp_reader_test.py 2>&1 | tail -2` and
   `python3 tools/host_orbapp_scan_test.py 2>&1 | tail -2` → pass.
3. `make web && make check-web` → green.
4. The step's verify (firmware build and the full gate) passes.

While you work, run only this step's own tests; run the verify once at the end of the round, and
again only after a fix.

## Out of scope

- `APP_CAP_WORDS`, `capWords`, `capSentence` and their wording (pinned with the site's caps.ts).
- The LAN downgrade knob question (k1-2's anti-rollback guard), the firmware dialog, the cable
  flash, the automatic Clock seeds, the orb's own hosted settings page, the studio site.
- `main/net/orb_studio*.c`, `main/net/orb_ota_stage.*`.

## Notes

- Look and feel: reuse the existing modal (`askConfirm`) exactly; no new CSS unless the layout
  check (8) fails, and then only wrapping rules, never `overflow-x` hiding.
- Commit your work before the verify runs: `make dev` refuses a dirty tree.
- If you need a tool or library the image lacks, stop and ask under QUESTIONS; never vendor or
  download it at runtime as a workaround.
