# The `photos` cap, appended through every pin

## Goal

Slice gal2 step 1 of `docs/specs/gal2-design.md` §2: a fifth-to-tenth owner cap — `photos`,
`CAP_PHOTOS = 12` — declared in `app.json`, gated at install, marked on the dial's
Permissions page, refused in the broker's voice, and spoken by every tool, list and pin
that names caps. All pins move in this one commit (design §2: the suites compare lists, not
counts). No behaviour yet: the imports land in gal2-4; this step is the consent gate
existing.

## Read first

- `docs/specs/gal2-design.md` §2 — the pin table, verbatim; and the plan's correction note.
- `docs/gallery-plan.md` §2.3 (the cap), §0.2 ruling 19 (host suites are the proof).
- `main/app/orb_svc.h` l.62-87 — the enum, the "appended entries take the next number"
  comment, `CAP_FREE_MASK`; `main/app/orb_svc.c` `orb_svc_cap_name` (l.877) — the unsized
  table pinned by its `_Static_assert`.
- `main/menu/menu_view.c` l.283-286 — `OWNER_CAPS[]` and its `_Static_assert`; the cap rows
  draw from the declared mask, so a row appears only for a declaring app.
- `main/net/orb_net.c` l.2549-2552 — the `/status` ledger's `OC[]` twin list.
- `main/app/orb_app_manifest.c` l.348-357 (the D19 refusal sentence) and l.600-603
  (`orbapp_caps_names`' `NAMES[CAP_N - CAP_POWER]`).
- `tools/orbapp.py` l.194-196 (`CAP_FREE`, `CAP_OWNER`, `CAP_BITS` derived) — the writer's
  vocabulary; `apps/sdk/orbsdk.py` l.139 checks `app.json` caps against it, unchanged.
- `tools/host_orbapp_test.py` l.97-108 (the lifted-enum compare) and its MUTATIONS list;
  `tools/host_orbapp_reader_test.py` l.1080-1096 (the reader needles). Run
  `python3 tools/host_orbapp_test.py --mutations` first: **two entries are already stale at
  this base** (the cap-order one, and the CRC-word-placement one) — this step re-aims both.
- `tools/orb-manager/internal/orbnet/appcontainer.go` — l.134-165's constants and
  `AppCapNames`, and the refusal sentence at l.333; `appcontainer_test.go` l.185-194 is the
  pin that reads `1<<12` as "at CAP_N" and must move to `1<<13`.
- The precedent for appending a cap, end to end: `git log --oneline` for the ring
  (`§64.1`) or press (`§64.13`) cap commits — press is the fresher twin of every one of
  these pins, including the hub's.

## Files owned

- modify: `main/app/orb_svc.h` — `CAP_PHOTOS = 12` appended; `CAP_N` comment 12 → 13.
- modify: `main/app/orb_svc.c` — `"photos"` appended to `orb_svc_cap_name`'s table.
- modify: `main/menu/menu_view.c` — `CAP_PHOTOS` appended to `OWNER_CAPS[]`.
- modify: `main/net/orb_net.c` — `CAP_PHOTOS` appended to the ledger's `OC[]`.
- modify: `main/app/orb_app_manifest.c` — the D19 refusal sentence names `photos`;
  `"photos"` appended to `orbapp_caps_names`' `NAMES`.
- modify: `tools/orbapp.py` — `"photos"` appended to `CAP_OWNER` (comment tail: "photos:
  gallery-plan §2.3; appended").
- modify: `tools/host_orbapp_test.py` — re-aim the two stale mutation targets (the
  cap-order entry now bites the 13-tuple: delete `"photos"` from its replacement; the CRC
  entry quotes `W_HDR_CRC    = W_SCHEMA_CRC    + 1`); add one mutation for the new entry
  (dropping `"photos"` from the tuple, if the re-aimed entry is not already it).
- modify: `tools/host_orbapp_reader_test.py` — the hand-written-list needle, the tuple
  assert, and `CAP_BITS == 13`.
- modify: `tools/orb-manager/internal/orbnet/appcontainer.go` — `AppCapPhotos = 1 << 12`,
  the `appCapOwnerAll` mask, the `AppCapNames` row, and the refusal sentence (keep it
  word-for-word the firmware's).
- modify: `tools/orb-manager/internal/orbfake/apps.go` — `capNames` `[8]string` → `[9]string`
  (indexed `4+i`, so the entry appends).
- modify: `tools/orb-manager/internal/orbnet/appcontainer_test.go` — l.192's pin: the
  refused bit moves `1<<12` → `1<<13`, and a photos-declared accept case joins the ring and
  press neighbours.

## Contract

- `CAP_PHOTOS = 12`, `CAP_N = 13`; `CAP_FREE_MASK` untouched; the NVS grant word and the
  header caps word gain bit 12 by definition. The dial's row label is `orb_svc_cap_name`'s
  `"photos"`. The manifest refusal sentence keeps its shape and now enumerates the nine
  owner caps: `power, net, sd_read, themes, sound, location, ring, press, photos` — the
  firmware list, the hub sentence, `orbapp.py`'s tuple and the reader needles must agree
  exactly in order.
- Nothing else changes: no grant defaults (a fresh install grants nothing above the free
  mask, as today), no menu layout code (the rows iterate the array), no NVS key changes.

## Behaviour and edge cases

- `orbapp.py check_caps(1 << 12)` accepts; `check_caps(1 << 13)` refuses as "at or above
  CAP_N"; `orbsdk.py` accepts `"caps": ["photos"]` in an `app.json` and refuses an unknown
  name with the tuple in the message (all pre-existing code paths, now carrying 13).
- The menu: an app that declares `photos` shows one more Permissions row; the pack encodes
  `(cap << 1)` like the others (no menu code change — covered by the existing pack tests
  running against the widened array).
- Revoke writes NVS through the existing path; the photos-specific drop lands in gal2-4.

## Acceptance criteria

1. `python3 tools/host_orbapp_test.py` → exit 0, "0 failed".
2. `python3 tools/host_orbapp_test.py --mutations` → exit 0, no line matching `MISSED|SURVIVED|stale`.
3. `python3 tools/host_orbapp_reader_test.py && python3 tools/host_orbapp_reader_test.py --mutations`
   → both exit 0 (the reader's mutation line reads `0 escaped`).
4. `python3 tools/host_menu_test.py && python3 tools/host_svc_test.py` → exit 0.
5. `export GOFLAGS=-buildvcs=false; cd tools/orb-manager && go vet ./... && go test ./...` → exit 0.
6. The design's gate, in order: `. /opt/esp/esp-idf/export.sh`, `mkdir -p /tmp/idf-tools &&
   for f in /opt/esp/tools/*; do ln -sfn "$f" /tmp/idf-tools/; done`, `export
   IDF_TOOLS_PATH=/tmp/idf-tools`, `idf.py build` → "Project build complete";
   `make check-host PYTHON=/usr/bin/python3` → green;
   `idf.py -B /tmp/gal2-build -D SDKCONFIG=/tmp/gal2-build/sdkconfig -D SDKCONFIG_DEFAULTS=sdkconfig.defaults build`
   → "Project build complete"; `git checkout -- dependencies.lock` if touched, then
   `test -z "$(git status --porcelain -- dependencies.lock)"`.

## Out of scope

- No imports, no `orb_photos` module, no `s_binds` row (later steps). Do not modify:
  `main/app/orb_app_wasm.c`, `main/gallery/*`, `apps/sdk/*`, `docs/gallery-plan.md`.
- Do not re-order, renumber or rename any existing cap; do not touch `CAP_FREE_MASK`.
- No hub UI: **do not add a `web/tabs.js` row**. `APP_CAP_WORDS` carries six lines pinned
  verbatim by `appstore_test.go` and shared with the site, and `ring`/`press` are not in it
  — a new cap reading through `CAP_UNKNOWN_PREFIX` is the designed path (design §2).

## Notes

The `_Static_assert`s are the tripwires: `orb_svc.c`'s name table and both `OWNER_CAPS`/
`OC[]` asserts fail the build while a pin is missing, and the reader needles fail the suite
while a sentence is behind — do not weaken either to pass, finish the list. The hub's Go
sentence and the firmware's must be edit-identical (a live-verified contract, the comment
at the reader-test needles says); diff them by eye before committing.
