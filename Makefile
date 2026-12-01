# gorb-os — the one entry point for building and checking the tree.
#
# The firmware itself is an ESP-IDF project (idf.py drives CMakeLists.txt); this file only
# names the steps so a contributor, CI and a release all run the same commands. Every
# target runs from the repo root. See BUILDING.md for what each needs installed.
#
#   make check          every check that needs no board: host suites, apps, hub, editor
#   make firmware       idf.py build (needs ESP-IDF v5.4 sourced: . ~/esp/esp-idf/export.sh)
#   make apps           re-bake the shelf apps into tools/orb-manager/apps/
#   make embeds         fill the hub's gitignored embed paths: firmware, shelf apps, themes (EMBED_FROM=DIR)
#   make dev            a dev build into dist/dev/: firmware and shelf apps (APP=slug, SIGN_KEY=path outside the repo)
#   make hub            build tools/orb-manager/bin/orb-manager for this machine
#   make sdk            write build/orb-sdk-<version>.tar.gz, the standalone app SDK
#   make dist           the hub's release archives (unsigned), into tools/orb-manager/bin/dist/
#   make web            the release's web file, into tools/orb-manager/bin/web/ (design §6.1)
#   make runtimes       the release's runtimes file, into tools/orb-manager/bin/runtimes/ (SH1)
#   make check-web      open the shipped editors in headless Chromium: needs Go, Chromium, minutes
#   make check-pictures the studio kit's picture fitter in headless Chromium: needs Node, Chromium
#   make check-svg-live  the SVG rules' live gate, in headless Chromium: needs Node, Chromium
#   make check-rename-live  fu2-4's rename prompt, live in the clock editor in headless Chromium: needs Go, Node, Chromium
#   make check-journal-live the autosave journal, live in the clock editor in headless Chromium: needs Go, Node, Chromium
#   make check-editor-save-live the save flow's three scenarios, live in the clock editor (SHOTS=<dir> keeps screenshots): needs Go, Node, Chromium
#   make check-journal-mutants the journal's rules mutated, kit and hub: every mutant caught (needs Node, Go)
#   make check-runner   the migration runner against a scratch editor: needs Chromium
#   make check-migrations  each app's schema fixtures, opened in its packed editor: needs Node and Chromium
#   make rebake         re-bake stale shelf defaults with this machine's browser (tools/rebake_shelf.py)
#   make bake-image     build tools/bake's pinned baker image — the only env a shelf bake should be made in
#   make rebake-shelf   re-bake the shelf defaults inside that image (APPS=..., owner's uid)
#   make rebake-shelf-check   the shelf gate (--check) inside that image, offline
#   make hooks          enable tools/git-hooks in this clone (pre-push: the closed-path guard)

PYTHON ?= python3
NODE   ?= $(shell command -v node 2>/dev/null || ls $$HOME/.local/share/nodeenv-gorb/bin/node 2>/dev/null)

# The baker image's tag is a hash of everything that shapes its bytes — the Dockerfile and
# its pins list — so rebuilding after a pin bump lands under a new tag and the old one is
# left for the checkout that still names it. See tools/bake/README.md. CI's bake-drift job
# recomputes this same hash (cat both files, sha256, first twelve).
BAKE_HASH := $(shell { sha256sum tools/bake/Dockerfile tools/bake/pins.txt 2>/dev/null || shasum -a 256 tools/bake/Dockerfile tools/bake/pins.txt; } | sha256sum 2>/dev/null | cut -c1-12)
BAKE_TAG  := gorb-os-bake:$(BAKE_HASH)
# The bake runs mounted into its own checkout as the checkout's owner, so the .orbtheme
# files land writable by the person who will commit them. /tmp is a private tmpfs per run,
# sticky-writable like a real /tmp (mode=1777 under any -u) and EXECUTABLE: docker mounts
# --tmpfs noexec by default, and the bakes compile C there and run it (flights' bake_check
# projects through a host_clock3 build under /tmp/clock3.*, and --check's label battery
# runs its gcc output) — the noexec default hits those with EACCES. TMPDIR is pinned to it
# so every stage of a run shares this one writable dir under the host's uid.
BAKE_RUN := docker run --rm -v $(CURDIR):/work -w /work -u $(shell id -u):$(shell id -g) -e HOME=/tmp -e TMPDIR=/tmp -e ORB_CLOSED --tmpfs /tmp:rw,nosuid,nodev,exec,mode=1777

.PHONY: embeds dev check check-sandbox check-host check-apps check-closed hooks check-hub check-editor check-editor-clock check-editor-hub check-editor-parity check-editor-text check-editor-rest check-web check-editor-save-live check-pictures check-runner check-editor-origin check-rename-live check-journal-live check-journal-mutants check-migrations trusted-keys trusted-keys-check vectors rebake bake-image rebake-shelf rebake-shelf-check firmware apps hub sdk dist web runtimes

## check fills the embeds first (build outputs since the release flow: make embeds), then runs
## every gate over them; CI's jobs call the same gates on the shelf/firmware jobs' artifacts.
check:
	@$(MAKE) --no-print-directory embeds || { echo 'check: the embeds could not be filled (the refusals above say why); fix that and rerun, or run make embeds alone'; exit 1; }
	@$(MAKE) --no-print-directory check-host check-apps check-hub check-editor
	@echo 'check: host suites, apps, hub and editor all green'

## check-sandbox: the gate a delegate worker runs, in .delegate/Dockerfile's image.
## Everything `check` runs, with the firmware built first when ESP-IDF is there (a .c file left
## out of main/CMakeLists.txt then fails here, not on the bench), minus only the suites named in
## SANDBOX_SKIP, each printed as SKIP with its reason. `make check`, the full gate, is what the
## orchestrator runs on the host before landing and what CI runs: nothing is skipped there.
## A worker never edits a suite to make this pass; a failure it cannot fix in its slice it reports.
SANDBOX_SKIP := host_boot_overlay_test.py host_json_test.py host_mdns_test.py
SANDBOX_WHY_host_boot_overlay_test.py := the shipped code calls strlcpy, which glibc has only from 2.38; the worker image is Debian bookworm (2.36)
SANDBOX_WHY_host_json_test.py := -fsanitize=address dies intermittently under WSL2's kernel (libasan's runtime, not the code under test)
SANDBOX_WHY_host_mdns_test.py := -fsanitize=address dies intermittently under WSL2's kernel (libasan's runtime, not the code under test)
SANDBOX_LOG := /tmp/gorb-sandbox.log
check-sandbox:
	@if [ -n "$$IDF_PATH" ] && [ -f "$$IDF_PATH/export.sh" ]; then \
	  echo "firmware: idf.py build"; \
	  if . "$$IDF_PATH/export.sh" >/dev/null 2>&1 && idf.py build >$(SANDBOX_LOG) 2>&1; then echo "ok   firmware builds"; \
	  else grep -E 'error:|undefined reference|ninja: build stopped' $(SANDBOX_LOG) | head -30; exit 1; fi; \
	  $(PYTHON) tools/stack_budget.py build || exit 1; \
	else echo "SKIP firmware build: no ESP-IDF (IDF_PATH unset)"; fi
	@# the hub's embeds are build outputs (release-flow-design §4): fill them before a suite reads one
	@$(MAKE) --no-print-directory embeds || { echo 'check-sandbox: the embeds could not be filled (the refusals above say why); fix that and rerun, or run make embeds alone'; exit 1; }
	@fail=0; for t in tools/host_*_test.py; do b=$${t#tools/}; \
	  case " $(SANDBOX_SKIP) " in *" $$b "*) echo "SKIP $$t: $$($(MAKE) -s --no-print-directory sandbox-why-$$b)"; continue;; esac; \
	  if $(PYTHON) $$t >$(SANDBOX_LOG) 2>&1; then echo "ok   $$t"; \
	  else echo "FAIL $$t"; grep -E 'FAIL|FAILED|COMPILE|rror' $(SANDBOX_LOG) | head -40; \
	    tail -5 $(SANDBOX_LOG); fail=1; fi; \
	done; exit $$fail
	tools/orb_version.sh --self-test
	@# the hub's bundle guard compares the embedded firmware bundle with build/; a slice that
	@# changes main/ always differs until the ship step repacks it, so the guard is off here only
	@echo "SKIP hub bundle guard: a slice that changes main/ differs from the embedded bundle until its ship step runs make -C tools/orb-manager firmware; make check arms it"
	$(MAKE) --no-print-directory check-apps check-editor
	$(MAKE) --no-print-directory -C tools/orb-manager check BUILD_DIR=/nonexistent
	@echo 'check-sandbox: green apart from the named skips; the host runs `make check` in full'

sandbox-why-%:
	$(info $(SANDBOX_WHY_$*))
	@:

## check-host: every tools/host_*_test.py suite (the C readers and pure functions, on gcc)
check-host:
	@fail=0; for t in tools/host_*_test.py; do \
	  if $(PYTHON) $$t >/tmp/gorb-host-$$$$.log 2>&1; then echo "ok   $$t"; \
	  else echo "FAIL $$t"; grep -E 'FAIL|FAILED|COMPILE|rror' /tmp/gorb-host-$$$$.log | head -40; \
	    tail -5 /tmp/gorb-host-$$$$.log; fail=1; fi; \
	done; rm -f /tmp/gorb-host-$$$$.log; exit $$fail
	tools/orb_version.sh --self-test

## trusted-keys: regenerate main/sign/orb_trusted_keys.c from the public halves of the
## PEMs in keys/trusted/ (the firmware list and the hub's bundle must stay one file —
## tools/host_sig_test.py fails on drift)
trusted-keys:
	$(PYTHON) tools/make_trusted_keys.py

## trusted-keys-check: fail if the generated table is stale or keys/ is malformed
trusted-keys-check:
	$(PYTHON) tools/make_trusted_keys.py --check

## vectors: regenerate the host_sig_test vectors under tests/fixtures/k1/
vectors:
	$(PYTHON) tools/host_sig_test.py --gen-vectors

## check-apps: the SDK matches the firmware, every app builds, the shelf is fresh, and no
## closed app's source is in the tree
check-apps: check-closed
	$(PYTHON) apps/sdk/orbsdk.py binds
	$(PYTHON) tools/make_factory_apps.py --check
	$(PYTHON) tools/make_default_theme.py --check
	$(PYTHON) tools/rebake_shelf.py --check
	$(PYTHON) tools/check_app_versions.py

## check-closed: no source of a vendored (closed) app in the working tree (apps-split-design
## §4.4), and no built binary in a tracked path (tools/check_no_binaries.py, release-flow-design
## §5). CI also runs them over every commit of a push or pull request (--range), and
## `make hooks` runs that before a push leaves this clone.
check-closed:
	$(PYTHON) tools/check_closed_paths.py
	$(PYTHON) tools/check_no_binaries.py

## hooks: enable this repository's git hooks in this clone (tools/git-hooks/pre-push runs the
## closed-path and no-binaries guards over every commit a push sends)
hooks:
	git config core.hooksPath tools/git-hooks
	@echo 'hooks: core.hooksPath is tools/git-hooks (pre-push runs tools/check_closed_paths.py and tools/check_no_binaries.py)'

## check-hub: the hub's Go suite, vet, every release platform, the vendored runtime
check-hub:
	$(MAKE) -C tools/orb-manager check

## check-editor: the clock editor's and the OS theme runtime's node suites
check-editor: check-editor-clock check-editor-hub check-editor-parity check-editor-text check-editor-rest

## check-editor-clock / -hub / -parity / -text / -rest: check-editor's five parts, which CI runs as parallel jobs (CI timings 2026-11-30: parity ~9.5 min, the runtime suite in rest ~4.5 min, the text snapshots 3+ min)
check-editor-clock:
	@test -n "$(NODE)" || { echo 'no node on PATH (see BUILDING.md: the editor suites need node 20+)'; exit 1; }
	cd apps/clock/editor/_selftest && $(NODE) headless-test.js

check-editor-hub:
	@test -n "$(NODE)" || { echo 'no node on PATH (see BUILDING.md: the editor suites need node 20+)'; exit 1; }
	@# the same clock suite under an explicit host description: kind "hub" must change nothing
	cd apps/clock/editor/_selftest && GORB_HOST='{"kind":"hub"}' NODE_OPTIONS="--require=$(CURDIR)/tools/orb-manager/web/runtime/_selftest/gorb-host-preload.js" $(NODE) headless-test.js

check-editor-parity:
	@test -n "$(NODE)" || { echo 'no node on PATH (see BUILDING.md: the editor suites need node 20+)'; exit 1; }
	@# the bake as the orb shows it, against the editor's own picture: the hosted editor bakes
	@# through the migration runner, and the theme painted as the orb paints it must match the
	@# engine's render at 10:10:30 (whole-dial and hand pictures, drawn hands, the shelf's Skeleton)
	cd apps/clock/editor/_selftest && PY=$${PY:-$$(command -v $(PYTHON))} $(NODE) bake-parity.js --scramble

check-editor-text:
	@test -n "$(NODE)" || { echo 'no node on PATH (see BUILDING.md: the editor suites need node 20+)'; exit 1; }
	@# the words moved into files without changing a word: every text the kit's and the clock's
	@# suites drew before the move (the kit list: captured at this line's pre-words merge, 259dc1b1) is drawn identically now
	cd tools/orb-manager/web/runtime/_selftest && PY=$${PY:-$$(command -v $(PYTHON))} $(NODE) text-snapshot.js --check kit-text-before.json
	cd tools/orb-manager/web/runtime/_selftest && PY=$${PY:-$$(command -v $(PYTHON))} $(NODE) text-snapshot.js --check $(CURDIR)/apps/clock/editor/_selftest/clock-text-before.json
	@# and the orb's own two pages (words-all): every text settings.html and setup.html could show
	@# before their words moved into main/net/words.en.json, shown by the pages the build makes
	cd tools/orb-manager/web/runtime/_selftest && PY=$${PY:-$$(command -v $(PYTHON))} $(NODE) orb-page-text.js --check orb-page-text-before.json

check-editor-rest:
	@test -n "$(NODE)" || { echo 'no node on PATH (see BUILDING.md: the editor suites need node 20+)'; exit 1; }
	@# the glass drawn in code (room, cracked, cracked-top): same seed same pixels, inside the round
	@# screen, opacity in proportion, drawn within its bound and reused
	cd apps/clock/editor/_selftest && $(NODE) glass-gen.js
	@# E4: every case tile, as the round tile shows it, measurably apart from every other
	cd apps/clock/editor/_selftest && $(PYTHON) case_distinguishability.py
	@# the flights arm (f1-arms-design §8): schema 3's migration, the arm every schema-2 design drew,
	@# the picture's fit and pivot, the frame-cost estimate, and the Arm step's words
	cd apps/flights/editor/_selftest && $(NODE) headless-arm.test.js
	@# the news editor (docs/news-app.md §7): Scope and Paper bake every row and frame of the looks
	@# once baked by hand, every control changes the bake and binds as main.c reads it, hostile
	@# designs, the words (the orb's as words.h has them), and the layout port; its art as make_art.py
	@# draws it (the browser's half, the library's faces and an own font, is bake_check.py's)
	cd apps/news/editor/_selftest && $(NODE) news-editor.test.js
	$(PYTHON) apps/news/art/make_art.py --check
	@# the clock's formatter written down: the vectors tools/host_clock_text_test.py holds the app to
	cd apps/clock/editor/_selftest && $(NODE) make_text_vectors.js --check
	@# the orb bench steps' designs (docs/specs/clock-text-design.md, clock-bench-prototypes.md)
	cd apps/clock/editor/_selftest && $(NODE) make_bench_designs.js --check
	@# the .orbtheme suite runs the Python baker as its reference: any python3 with pillow + numpy
	cd tools/orb-manager/web/runtime/_selftest && PY=$${PY:-$$(command -v $(PYTHON))} $(NODE) headless-test.js
	@# the browser baker's moving-row rules against theme_schema's and the shipped orb_clock3.c (32 rows, picked frames)
	$(PYTHON) tools/verify_js_bake.py --rows
	@# OS v1.2.12's sound and disc rules, the baker's half included (the host job has no node)
	$(PYTHON) tools/host_adpcm_test.py
	$(PYTHON) tools/host_disc_test.py
	@# the hub's map tool (maps@1) against tools/orbmap.py's bytes and orb_map_raster.c's pixels
	$(PYTHON) tools/host_orbmap_js_test.py
	@# the data files (words, templates, depth) are data: the strict shape, the keys, the limits,
	@# and every hostile fixture refused for its reason (clock-bench-phase1-design §4.5)
	$(NODE) tools/orb-manager/web/runtime/_selftest/data-lint.js
	@# the bake's fonts (v1.9.2-ed step 5): every dial face the engine or flights names is in the
	@# repo's own sheet, every src is a relative file that exists, and no selftest page links the CDN
	$(NODE) tools/check_vendor_fonts.js
	@# and the code held to them: no words a person reads left as a literal in the clock editor, the kit
	@# or Orb Manager's page (nor the orb's own two pages: {{key}} / W("key")) but the ones
	@# words-literals-held.json names with their reason
	$(NODE) tools/orb-manager/web/runtime/_selftest/words-literals.js
	@# the token set's lint (Clock Bench §4.5): both themes whole, colours that parse, text at 4.5:1
	cd tools/orb-manager/web/runtime/_selftest && $(NODE) tokens-lint.js
	@# the studio kit's own suite, node alone: the SVG rules' byte half, since node has no XML parser
	cd tools/orb-manager/web/runtime/_selftest && $(NODE) headless-studio.test.js
	@# and the same rules' full answer sheet, the shared vectors file, in a headless Chromium
	cd tools/orb-manager/web/runtime/_selftest && $(NODE) svg-vectors.js

## check-svg-live: no SVG the rules accept ever asks the network, proven in a headless Chromium
## over the shared vectors file, in each of the three ways a picked picture reaches a browser.
## Deliberately NOT part of `check`, like check-pictures: it needs Node and Chromium.
check-svg-live:
	@test -n "$(NODE)" || { echo 'no node on PATH (see BUILDING.md: the editor suites need node 20+)'; exit 1; }
	$(NODE) tools/orb-manager/web/runtime/_selftest/svg-fetch-live.js

## check-rename-live: fu2-4's rename prompt, live: a hub from this tree, three seeded clock
## designs, and the owner's flow in headless Chromium — the sheet, its suggestion, the cancel,
## the accept, and the old entry still listing, opening and forgetting. Deliberately NOT part
## of `check`, like check-svg-live: it needs Go, Node and Chromium, and it takes minutes.
check-rename-live:
	@test -n "$(NODE)" || { echo 'no node on PATH (see BUILDING.md: the editor suites need node 20+)'; exit 1; }
	$(NODE) tools/orb-manager/web/runtime/_selftest/rename-live.js

## check-journal-live: the autosave journal live (clock-bench-phase1 §3.6): a hub from this tree,
## a seeded clock design, two windows in headless Chromium — edit, reload, Restore, Undo, a save
## from the second window, the anchor check. Like check-rename-live it needs Go, Node and Chromium.
check-journal-live:
	@test -n "$(NODE)" || { echo 'no node on PATH (see BUILDING.md: the editor suites need node 20+)'; exit 1; }
	$(NODE) tools/orb-manager/web/runtime/_selftest/journal-live.js

## check-journal-mutants: the journal's rules taken out one at a time, the kit's (session.js, in
## the node suite) and the hub's (journal.go and designs.go, in a copy of the package): every
## mutant must be caught. Needs Node and Go; it builds the hub once per Go mutant.
check-journal-mutants:
	@test -n "$(NODE)" || { echo 'no node on PATH (see BUILDING.md: the editor suites need node 20+)'; exit 1; }
	cd tools/orb-manager/web/runtime/_selftest && $(NODE) headless-journal.test.js --mutations
	$(PYTHON) tools/orb-manager/journal_mutants.py

## check-pictures: the studio kit's two fitters, run in a headless Chromium: a picked
## picture is scaled to fit 1024 x 1024 and an SVG rasterised before an editor stores it,
## and a picked sound becomes the orb's own 22,050 Hz file (L1, l1-design §3.2).
## Deliberately NOT part of `check`, like check-web: it needs Node and Chromium.
check-pictures:
	@test -n "$(NODE)" || { echo 'no node on PATH (see BUILDING.md: the editor suites need node 20+)'; exit 1; }
	$(NODE) tools/orb-manager/web/runtime/_selftest/picture-fit.js
	$(NODE) tools/orb-manager/web/runtime/_selftest/sound-fit.js

## check-web: the release's own web file, opened as a site would open it — unpack the
## archive, extract-editors the shelf out of it, and smoke every editor it unpacked in
## headless Chromium (no GorbHost, hub host, web host), and hold every editor's top bar to
## no overlap, nothing cut or out of view at 1650, 1366, 1024 and 800 px (topbar-fit.js). Then the L1 gate on the same trees:
## library-live.js drives the studio's library pickers under the site's GorbHost, on a
## stand-in site that answers /studio-api/assets the way orb-os-net does. Deliberately NOT
## part of `check`: it needs the Go toolchain, a Chromium on PATH and a few minutes, none of
## which the board-free `make check` ladder asks of a contributor.
check-web: web
	$(MAKE) check-pictures
	@test -n "$(NODE)" || { echo 'no node on PATH (see BUILDING.md: the editor suites need node 20+)'; exit 1; }
	@# Orb Manager's own words moved into web/words.en.js without changing a word: every text the
	@# hub's page drew live before the move (captured at 8ce86ca9's code) is drawn identically now
	$(NODE) tools/orb-manager/web/runtime/_selftest/hub-text-live.js --check tools/orb-manager/web/runtime/_selftest/hub-text-before.json
	@tmp=$$(mktemp -d); \
	  tar -xzf "$$(ls tools/orb-manager/bin/web/orb-web-*.tar.gz | head -1)" -C "$$tmp"; \
	  root=$$(find "$$tmp" -mindepth 1 -maxdepth 1 -type d | head -1); \
	  tools/orb-manager/bin/orb-manager extract-editors "$$root/apps" "$$tmp/editors" && \
	    $(NODE) tools/orb-manager/web/runtime/_selftest/editors-smoke.js --runtime "$$root/runtime" --editors "$$tmp/editors" && \
	    $(NODE) tools/orb-manager/web/runtime/_selftest/topbar-fit.js --runtime "$$root/runtime" --editors "$$tmp/editors" && \
	    $(NODE) tools/orb-manager/web/runtime/_selftest/library-live.js --runtime "$$root/runtime" --editors "$$tmp/editors"; \
	  rc=$$?; rm -rf "$$tmp"; exit $$rc

## check-editor-save-live: the editor save flow (docs/specs/editor-save-design.md), live: the
## release's clock editor over a stand-in site, the owner's three scenarios in headless Chromium,
## light, dark and phone; SHOTS=<dir> keeps a screenshot of each. Like check-web it needs Go,
## Node and Chromium, so it is not part of `check`.
check-editor-save-live: web
	@test -n "$(NODE)" || { echo 'no node on PATH (see BUILDING.md: the editor suites need node 20+)'; exit 1; }
	@tmp=$$(mktemp -d); \
	  tar -xzf "$$(ls tools/orb-manager/bin/web/orb-web-*.tar.gz | head -1)" -C "$$tmp"; \
	  root=$$(find "$$tmp" -mindepth 1 -maxdepth 1 -type d | head -1); \
	  tools/orb-manager/bin/orb-manager extract-editors "$$root/apps" "$$tmp/editors" && \
	    $(NODE) tools/orb-manager/web/runtime/_selftest/editor-save-live.js --runtime "$$root/runtime" --editors "$$tmp/editors" $${SHOTS:+--shots "$$SHOTS"}; \
	  rc=$$?; rm -rf "$$tmp"; exit $$rc

## check-runner: the migration runner, checked against a scratch editor in headless Chromium.
## Deliberately NOT part of `check`, like check-web: it needs a Chromium on PATH.
check-runner:
	@test -n "$(NODE)" || { echo 'no node on PATH (see BUILDING.md: the editor suites need node 20+)'; exit 1; }
	$(NODE) tools/orb-manager/web/runtime/_selftest/runner-check.js

## check-editor-origin: the S2 live gate, end to end. A real headless Chromium drives a real
## hub (built here from this tree) against cmd/orbfake and a stand-in Orb Studio site, and the
## eight claims of the editor-origin story are checked in the browser: edit on the app's own
## origin, Rebake all, Send to orb, import by link, no cookie on the editor port, no CSP
## violation in any flow, and a hostile third-party app refused into a wall that moves
## nothing. Deliberately NOT part of `check`, like check-web: it needs Go, Chromium and
## minutes. --json, --keep, --only and --timeout pass through under ARGS=…
check-editor-origin:
	@test -n "$(NODE)" || { echo 'no node on PATH (see BUILDING.md: the live gate needs node 20+)'; exit 1; }
	$(NODE) tools/orb-manager/web/runtime/_selftest/editor-origin-live.js $(ARGS)

## check-migrations: every app's schema fixtures (editor/_fixtures/), opened in that app's
## packed editor by the migration runner (design §6.5 point 4). Deliberately NOT part of
## `check`, like check-web: it needs Node and Chromium. Apps with no editor, and editors
## with no design schema, say so and pass.
check-migrations:
	$(PYTHON) apps/sdk/orbsdk.py check-migrations $(sort $(dir $(wildcard apps/*/app.json)))

## rebake: re-bake every stale shelf default with its app's own editor, in a headless
## Chrome/Chromium (Linux, macOS, Windows or WSL; set ORB_CHROME to pick one). Deliberately
## NOT part of `check`: it needs a browser and a few minutes, and `check-apps` only --checks
## the shelf (make_default_theme.py's / rebake_shelf.py's gates), never re-runs the bakes.
rebake:
	$(PYTHON) tools/rebake_shelf.py

## bake-image: build tools/bake's baker image — the pinned environment shelf bakes are made
## in, so DOCKER-BOY, a laptop and CI bake the same bytes (tools/bake/README.md). The tag
## is the hash of the Dockerfile and its pins, so a pin change cannot silently reuse a tag.
bake-image:
	@if [ -z "$(BAKE_HASH)" ]; then echo "bake-image: no sha256sum or shasum on PATH"; exit 1; fi
	docker build -t $(BAKE_TAG) tools/bake

## rebake-shelf: re-bake the shelf defaults (APPS ?= both, forced) inside the baker,
## as this checkout's owner. Every app bakes under --network none: since v1.9.2-ed the clock's
## bake page loads the repo's own sheet (vendor/fonts.css, staged above the page by
## deploy_test_folder.py and asked for as ?fonts=../fonts.css) instead of Google's CDN, so the clock
## bakes reproducibly like the rest, and bank3-drive.html's __bakeFonts line refuses a bake whose
## faces did not load.
APPS ?= clock flights news
rebake-shelf: bake-image
	@for app in $(APPS); do \
	  net=none; \
	  echo "rebaking $$app in $(BAKE_TAG) (--network $$net)"; \
	  $(BAKE_RUN) --network $$net $(BAKE_TAG) $(PYTHON) tools/rebake_shelf.py $$app || exit 1; \
	done

## rebake-shelf-check: the shelf gate (--check: stamps, vendored rows, the BF11 label
## battery) run inside the baker image, offline. It proves this image can check the shelf;
## the byte-level proof that it can *make* it is CI's bake-drift job (and tools/bake/
## README.md's by-hand pair): copy the shelf, force rebake-shelf, run tools/bake/bake_drift.py.
rebake-shelf-check: bake-image
	$(BAKE_RUN) --network none $(BAKE_TAG) $(PYTHON) tools/rebake_shelf.py --check

firmware:
	idf.py build

apps:
	$(PYTHON) tools/make_factory_apps.py

## embeds: fill Orb Manager's embed paths (tools/make_embeds.py; release-flow-design §11.4) — the
## firmware bundle, the in-tree shelf apps (make apps), the vendored apps and themes by their pins
## (vendor_app.py --fetch-pinned, which reads them from the private gregtakacs/orb-apps release with
## a read-only token: ORB_APPS_READ, GH_TOKEN or `gh auth token`; ORB_VENDOR_MIRROR points it at an
## https base or a directory instead, and ORB_CLOSED=absent leaves the closed apps out of the build
## altogether), and the in-tree themes (make rebake-shelf where Docker is, else the reference
## release's). They are gitignored build outputs, never committed. EMBED_FROM=DIR takes DIR's
## firmware/, apps/ and themes/ files first (make dev writes dist/dev).
EMBED_FROM ?=
embeds:
	$(PYTHON) tools/make_embeds.py $(if $(EMBED_FROM),--from "$(EMBED_FROM)")

## dev: a development build, never committed (tools/make_dev.py; release-flow-design §11): idf.py
## build + pack when ESP-IDF is exported, and the in-tree shelf apps, into the gitignored dist/dev/,
## every name carrying -dev-<git describe>. APP=slug builds that one app and no firmware.
## SIGN_KEY=path signs every output with tools/orbsign.py (ruled: the release key, so a test build
## installs without developer mode); a key path inside the repository, and a key whose id is not one
## of KEYS_DIR/release/*.pem's (keys/ by default), are refused before anything is built.
APP ?=
SIGN_KEY ?=
KEYS_DIR ?=
dev:
	$(PYTHON) tools/make_dev.py $(if $(APP),--app "$(APP)") $(if $(SIGN_KEY),--sign-key "$(SIGN_KEY)") $(if $(KEYS_DIR),--keys-dir "$(KEYS_DIR)")

hub:
	$(MAKE) -C tools/orb-manager manager

sdk:
	$(PYTHON) apps/sdk/orbsdk.py dist

dist:
	$(MAKE) -C tools/orb-manager dist

web:
	$(MAKE) -C tools/orb-manager web

runtimes:
	$(MAKE) -C tools/orb-manager runtimes
