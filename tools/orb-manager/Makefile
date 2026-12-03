# orb-manager — build the hub binary, the headless flasher, run checks.
#
# Nothing here needs esptool, a stub loader, nor an ESP-IDF build dir: the hub compiles in
# its firmware bundle, its shelf apps and themes (gitignored build outputs since the
# release flow, docs/specs/release-flow-design.md §4: `make embeds` at the repo root fills
# them, and the release's own CI jobs in a release) and the OS theme runtime every app's
# editor builds with (web/runtime/: the dc-runtime, the theme builder, and the vendored
# React/Babel/fonts). The web UI
# is embedded at compile time (main.go //go:embed web), so editing web/ files and
# rebuilding is all a "web build" means here.
#
# An app's editor itself is not the hub's: it travels in the app's .orbapp (the
# clock's sources are apps/clock/editor/), and the hub serves it out of the
# container at /editor/<ip>/<app>/ against /runtime/<id>/ (D43 §9).

# Find the toolchain. A tarball install into /usr/local/go does not land on a
# default login PATH, so probe PATH first, then the known install locations.
# Override if Go lives elsewhere: make GO=/opt/go/bin/go
GO := $(shell command -v go 2>/dev/null || ls /usr/local/go/bin/go /snap/bin/go $$HOME/go/bin/go 2>/dev/null | head -1)
ifeq ($(GO),)
$(error no go toolchain found on PATH, /usr/local/go/bin, or ~/go/bin — install Go or pass GO=/path/to/go)
endif
BIN_DIR   ?= bin
REPO      ?= $(shell git rev-parse --show-toplevel 2>/dev/null)
BUILD_DIR ?= $(REPO)/build
MODULE    := github.com/gregtakacs/gorb-os/tools/orb-manager

# Tag the binary with the tree's git describe, the same stamp serflash.sh and
# the on-device app_descriptor use, so an orb-manager you picked up off disk
# tells you exactly which tree it was built from.
VERSION ?= $(shell git describe --tags --match 'v[0-9]*' --always --dirty 2>/dev/null || echo dev)
LDFLAGS := -s -w -X main.version=$(VERSION)

.PHONY: all build manager orbflash library test contract vet fmt check run desktop cdp reload flash windows win-test crosscheck clean firmware firmware-release embeds-present vendor-runtime vendor-check release dist web runtimes winres usb-doc-test

all: test build

## build: compile both binaries into ./bin
build: manager orbflash

BUNDLE := internal/firmware/bundle/orb-firmware.zip
MANIFEST := flasher_args.json

## firmware: re-pack the embedded firmware bundle from this clone's build dir.
## Dev convenience (docs/specs/bf-v191-bench-fixes-firmware.md, spec 21): a release
## builds its firmware once in the release workflow and embeds that build, so this
## target exists for the bench and for `make flash`, not to bless a release. It is
## one of the sources `make embeds` takes the bundle from (a current build/ beats the
## reference release's file). The bundle is a gitignored build output, never committed
## (release-flow-design §4), so the A21.2 "committed bundle is stale" gate and its
## `firmware-check` target are retired. The test suite refuses a bundle that disagrees with
## $(BUILD_DIR) when ORB_BUILD_DIR is set, so a stale bundle cannot slip through unnoticed.
## A build stamped -dirty is refused; ALLOW_DIRTY=1 packs it for a bench build that
## is never committed.
##
## -flashjson (docs/specs/o0-design.md) projects the ESPHome layout into the bundle as
## flash.json, so the release asset this target prints is the identical member set the manager
## ships: one pack, both names. The embedded $(BUNDLE) keeps its name, so //go:embed and every
## test beside it is unchanged; the copy under $(BIN_DIR)/firmware is the same bytes, named for
## version.txt verbatim (docs/specs/o0-design.md's owner question: tag or file, with or without
## the v — the file, and the v kept) the way the SDK and web assets are named. Step 2's
## `firmware-release` target and packaging/orb-firmware.sh wrap this for the workflow.
firmware:
	@test -f $(BUILD_DIR)/flasher_args.json || { echo 'no $(BUILD_DIR)/flasher_args.json — run idf.py build first'; exit 1; }
	@mkdir -p $(dir $(BUNDLE))   # a build output now: a fresh checkout has no bundle/ folder
	$(GO) run -tags orbpack ./cmd/orbpack -flashjson -build $(BUILD_DIR) -out $(BUNDLE)$(if $(ALLOW_DIRTY), -force)
	@mkdir -p $(BIN_DIR)/firmware; version=$$(cat $(REPO)/version.txt); \
		cp $(BUNDLE) "$(BIN_DIR)/firmware/orb-firmware-$$version.zip"; \
		echo "orb-firmware-$$version.zip"; \
		printf '%s\n' "$$version" > $(BIN_DIR)/firmware/version.txt
	ORB_BUILD_DIR=$(BUILD_DIR) $(GO) test ./internal/firmware/ -run BuiltInBundle
	@echo "embedded firmware refreshed from $(BUILD_DIR) into $(BUNDLE)"

## firmware-release: the release's own firmware file, into $(BIN_DIR)/firmware, through
## packaging/orb-firmware.sh — the one command the release workflow runs, so a person with
## this clone and a build dir rebuilds the published asset byte for byte (the standing
## assumption behind BUILDING.md and docs/releases/README.md). The version is version.txt
## with a hub-only rebuild's -N removed, not $(VERSION): $(VERSION) is a git describe, and
## a -2 tag ships these same firmware bytes under the same name, so a suffix in the file
## name would advertise a firmware that is not new. This target never runs idf.py —
## ESP-IDF is only on the PATH of the shell that sourced export.sh, and a script that
## sourced it itself is how a half-build gets packed under a release's name.
firmware-release:
	@version=$$(sed 's/-[0-9]*$$//' $(REPO)/version.txt); \
	packaging/orb-firmware.sh "$$version" $(BIN_DIR)/firmware $(BUILD_DIR)

## library: mirror the two shelf kinds beside one built executable, the ladder rung
## library.go:libLadder names "beside the executable". This is the dev layout: a `make
## manager` binary reads the tree's apps/ and themes/ fresh after every build, which is how
## a re-baked app (make_factory_apps.py) reaches the hub. A release ships no such folders:
## the same files are compiled in and seed the user's own library on first run (seed.go),
## so the download is the executable alone.
##
## Merged with `cp -R src/. dst/` rather than wiped, so a rebuild refreshes every shipped
## file and an app the operator imported beside the binary survives it. The source of truth
## stays the tracked apps/ and themes/ in this package: what lands beside the binary is a
## build output, and `clean` removes it.
define LIB_COPY
	@mkdir -p $(1)/apps $(1)/themes
	@cp -R $(CURDIR)/apps/. $(1)/apps/
	@cp -R $(CURDIR)/themes/. $(1)/themes/
	@echo "library: apps/ and themes/ mirrored beside $(1)"
endef

library:
	$(call LIB_COPY,$(BIN_DIR))

## embeds-present: the embed paths are build outputs (docs/specs/release-flow-design.md §4), not
## committed files, and a go build with them empty fails on "pattern ... no matching files found".
## manager, test and release check first and say what fills them.
embeds-present:
	@test -f $(BUNDLE) || { echo 'no $(BUNDLE): run make embeds (from the repo root)'; exit 1; }
	@ls apps/*.orbapp >/dev/null 2>&1 || { echo 'no apps/*.orbapp: run make embeds (from the repo root)'; exit 1; }
	@ls themes/*.orbtheme >/dev/null 2>&1 || { echo 'no themes/*.orbtheme: run make embeds (from the repo root)'; exit 1; }

manager: embeds-present
	@mkdir -p $(BIN_DIR)
	CGO_ENABLED=0 $(GO) build -trimpath -ldflags '$(LDFLAGS)' -o $(BIN_DIR)/orb-manager .
	@echo "built $(BIN_DIR)/orb-manager $(VERSION)"
	$(call LIB_COPY,$(BIN_DIR))

## vendor-runtime: download the runtime's third-party dependencies into
## web/runtime/vendor/ so an app's editor works with no internet at all. support.js
## pulls React, ReactDOM and Babel from unpkg.com, and the clock editor's page links 36
## font families from Google; the hub serves the vendored copies at
## /runtime/react@18.3.1/, /runtime/babel@7.29.0/ and /runtime/fonts@1/. Committed for
## the same reason as the firmware bundle: a plain build must produce an
## offline-capable hub. Idempotent — a re-run whose bytes already match produces no
## diff. Requires network access.
VENDOR_DIR := web/runtime/vendor
EDITOR_SRC := $(REPO)/apps/clock/editor
SUPPORT_JS := web/runtime/support@1/support.js
vendor-runtime:
	@test -f "$(EDITOR_SRC)/_selftest/bank3-drive.html" || { echo "no $(EDITOR_SRC) — run this from the gorb-os clone"; exit 1; }
	$(GO) run ./cmd/orbvendor -out $(VENDOR_DIR) -editor "$(EDITOR_SRC)" -support $(SUPPORT_JS)

## vendor-check: verify the committed vendor tree, fetching nothing. It re-checks every
## file against the sha256 in its own MANIFEST.json and against the SRI the runtime
## demands at load time, and re-reads those pins out of support.js rather than trusting
## the tool's copy — so a hand-edited vendored React fails here, not as a blank editor.
vendor-check:
	@test -f "$(VENDOR_DIR)/MANIFEST.json" || { echo "no $(VENDOR_DIR)/MANIFEST.json — run make vendor-runtime"; exit 1; }
	$(GO) run ./cmd/orbvendor -out $(VENDOR_DIR) -verify

orbflash:
	@mkdir -p $(BIN_DIR)
	CGO_ENABLED=0 $(GO) build -trimpath -ldflags '$(LDFLAGS)' -o $(BIN_DIR)/orbflash ./cmd/orbflash
	@echo "built $(BIN_DIR)/orbflash $(VERSION)"

## test: run the unit tests (SLIP framing, block checksum, SHA256 recalc, MAC decode, FLASH_BEGIN framing)
##
## The bundle staleness guard inside ./internal/firmware skips unless ORB_BUILD_DIR
## names a real build dir, so a committed bundle that disagrees with the tree passed
## the whole suite silently. Arm it here whenever this clone has a build, and skip it
## cleanly where there is none — an end user's machine, and CI on a source checkout.
## The main package runs ~10.5 min since v1.9.16e (two headless-Chromium tests, ~160 s), past
## go test's 10 min default: the limit is 20 min.
test: embeds-present
	@if [ -f "$(BUILD_DIR)/$(MANIFEST)" ]; then \
	  echo "go test ./... — bundle guard armed against $(BUILD_DIR)"; \
	  ORB_BUILD_DIR="$(BUILD_DIR)" $(GO) test -count=1 -timeout 20m ./... ; \
	else \
	  echo "go test ./... — no $(BUILD_DIR)/$(MANIFEST), bundle guard skips"; \
	  $(GO) test -timeout 20m ./... ; \
	fi

vet:
	$(GO) vet ./...

## contract: regenerate contract/editor-api.json, the editor API fixture. The test of the
## same name drives one scripted scenario through the hub's real routes and records every
## request and answer, so the file is the hub's own behaviour written down — and the test
## refuses a committed fixture that no longer matches it. A change to an endpoint the
## editor uses is therefore always a fixture change here first; the site replays the file.
contract:
	ORB_WRITE_CONTRACT=1 $(GO) test -count=1 -run '^TestEditorAPIContract$$' .

## check: the verification ladder in one command — the suite with the bundle guard
## armed, vet, every supported GOOS/GOARCH type-checked including tests, and the
## vendored runtime assets verified against their manifest and SRI pins. Run this
## before every commit that touches the hub.
check: test vet crosscheck vendor-check
	@echo 'check: tests, vet, crosscheck and vendor-check all green'

fmt:
	$(GO) fmt ./...

## run: start the hub on 127.0.0.1:$(HUB_PORT), flashing the built-in firmware.
## Opens the app window by default; pass extra flags with ARGS, e.g.
##   make run ARGS=--no-window        (headless: print the URL, launch nothing)
##   make run ARGS="--browser=/usr/bin/firefox"   (an explicit Chromium-family path)
##
## A second clone runs its own hub by naming a port in its .orb-target:
##   ORB_HUB_PORT=3780
## A port other than 3779 also moves the hub's config dir (hub.lock, state.json, cache,
## library seed, Linux browser profile) to <clone>/.hub-config, because the one-hub lock
## lives there and two hubs sharing it is the second launch refused. ORB_HUB_CONFIG
## names a different dir. A clone with neither runs exactly as before: :3779 and the
## user config dir.
##
## A clone with an ORB_BASE_MAC also runs a development hub for that one orb
## (-only-orb, onlyorb.go): the other clone's board is never listed, dialed or reset.
## HUB_ONLY_ORB= (empty) runs it for every orb, the way a release binary always does.
ORB_TARGET := $(REPO)/.orb-target
orb_target_value = $(shell sed -n 's/^$(1)=//p' $(ORB_TARGET) 2>/dev/null | tail -1 | tr -d '"')
HUB_PORT     ?= $(or $(call orb_target_value,ORB_HUB_PORT),3779)
HUB_CONFIG   ?= $(or $(call orb_target_value,ORB_HUB_CONFIG),$(if $(filter-out 3779,$(HUB_PORT)),$(REPO)/.hub-config))
HUB_ONLY_ORB ?= $(call orb_target_value,ORB_BASE_MAC)
run: manager
	$(if $(HUB_CONFIG),XDG_CONFIG_HOME=$(HUB_CONFIG)) $(BIN_DIR)/orb-manager -addr 127.0.0.1:$(HUB_PORT) $(if $(HUB_ONLY_ORB),-only-orb $(HUB_ONLY_ORB)) $(ARGS)

## desktop: alias for run, spelled for the app-window use case.
desktop: run

## cdp: evaluate JS inside the live app window, as the page. The control token is an
## HttpOnly cookie inlined into the served HTML, so no curl can carry it and a screenshot
## cannot prove a handler ran — this does. Pass EXPR, optionally HUB_PORT (default: this
## clone's, the port `make run` uses).
##   make cdp EXPR="document.title"
##   make cdp EXPR="ORB_TOKEN" HUB_PORT=44671
cdp:
	@test -n "$(EXPR)" || { echo "usage: make cdp EXPR='<js>' [HUB_PORT=3779]"; exit 2; }
	@python3 scripts/orb_cdp.py "$(EXPR)" $(HUB_PORT)

## reload: hard-reload the app window, bypassing the cache — the way to pick up a web/
## edit after `make manager` without touching the mouse (Ctrl+Shift+R in the window does
## the same thing by hand).
reload:
	@python3 scripts/orb_cdp.py reload $(HUB_PORT)

## flash: headless full flash of an explicit port, using the firmware compiled
## into the binary — the same bytes the hub flashes.
##   make flash PORT=/dev/ttyACM0   (or PORT=/dev/serial/by-id/...)
##   make flash PORT=... FW=/path/to/custom.zip   (one specific bundle)
flash: orbflash
	@test -n "$(PORT)" || { echo "usage: make flash PORT=/dev/ttyACM0"; exit 2; }
	$(BIN_DIR)/orbflash -port $(PORT) -mode full $(if $(FW),-firmware $(FW),)

## release: cross-compile the full artifact set for distribution, into
## bin/release/<name>-<os>-<arch>/, plus a sha256sums.txt covering every file.
## CGO_ENABLED=0 throughout, so this needs no Mac and no Windows machine — the Go
## compiler just emits the right binary format. Run it from the package dir like the
## other targets, and never ship a build that did not come from a clean tree: VERSION
## carries `git describe --dirty`, so an uncommitted change is visible in the artifact
## name the hub itself reports at /api/status.
## The Windows hub ships -H windowsgui (PE subsystem 2): a double-click opens the
## app window and nothing else, with the log redirected per log_gui_windows.go;
## The release is the hub alone: orbflash is a bench tool (make orbflash) and does not ship.
## The flag rides in a make variable chosen per platform, never in a shell
## variable inside the quoted arg list: the go tool parses $ as command
## substitution inside -ldflags, so '$$guilf' there silently ate the flags.
## Consumes nothing from the network: the firmware bundle and the OS theme runtime
## (its vendored assets included) are all committed and compiled in.
LDFLAGS_GUI   := $(LDFLAGS) -H windowsgui
RELEASE_DIR       ?= $(BIN_DIR)/release
RELEASE_NAME      ?= orb-manager
RELEASE_PLATFORMS ?= darwin/amd64 darwin/arm64 linux/amd64 windows/amd64
release: embeds-present
	@command -v sha256sum >/dev/null || { echo 'sha256sum is required to sign the release set'; exit 1; }
	@rm -rf $(RELEASE_DIR)
	@for p in $(RELEASE_PLATFORMS); do \
	  os=$${p%/*}; arch=$${p#*/}; \
	  sfx=; ld="$(LDFLAGS)"; [ $$os = windows ] && { sfx=.exe; ld="$(LDFLAGS_GUI)"; }; \
	  d=$(RELEASE_DIR)/$(RELEASE_NAME)-$$os-$$arch; \
	  mkdir -p $$d; \
	  printf 'GOOS=%-8s GOARCH=%-7s' $$os $$arch; \
	  if CGO_ENABLED=0 GOOS=$$os GOARCH=$$arch $(GO) build -trimpath -ldflags "$$ld" -o $$d/$(RELEASE_NAME)$$sfx .; then \
	    echo ' ok'; \
	  else \
	    echo ' FAIL'; rm -rf $(RELEASE_DIR); exit 1; \
	  fi; \
	done
	@# Paths are recorded relative to the release dir and sorted, so `sha256sum -c
	@# sha256sums.txt` passes from inside it and a re-run diffs cleanly.
	@cd $(RELEASE_DIR) && find . -type f ! -name sha256sums.txt | sed 's|^\./||' | sort | xargs sha256sum > sha256sums.txt
	@echo "release $(VERSION):"
	@cat $(RELEASE_DIR)/sha256sums.txt

## dist: the downloadable archives, from a fresh `make release`, into bin/dist/:
## orb-manager-<tag>-linux-amd64.tar.gz and -windows-amd64.zip anywhere, plus
## -macos.dmg ("Orb Manager.app", universal) when run on a Mac, which has the lipo and
## hdiutil the bundle needs. Nothing here signs: CI signs the staged Windows exes and
## Mac app between packaging/dist.sh's stage and pack steps (.github/workflows/release.yml,
## RELEASING.md). A local dist is an unsigned build for trying the packaging out.
DIST_DIR ?= $(BIN_DIR)/dist
DIST_PLATFORMS ?= linux windows $(if $(filter Darwin,$(shell uname -s)),macos,)
dist: release
	@rm -rf $(DIST_DIR)
	@for p in $(DIST_PLATFORMS); do \
	  packaging/dist.sh stage $$p $(RELEASE_DIR) $(VERSION) $(DIST_DIR) && \
	  packaging/dist.sh pack $$p $(VERSION) $(DIST_DIR) || exit 1; \
	done

## web: the release's web file, bin/web/orb-web-<version>.tar.gz (orb-os-net design §6.1): the
## editor runtime as the hub serves it — laid out by this build's own export-runtime, so the
## runtime is the release's — beside the shelf's .orbapp files and the editor API fixture. A
## site unpacks it, unpacks the editors with extract-editors and serves them; the root
## `make check-web` smokes the result in headless Chromium. packaging/orb-web.sh packs it
## reproducibly, so a rebuild of the same tree gives the same sha256.
web: manager
	@rm -f $(BIN_DIR)/web/orb-web-*.tar.gz
	packaging/orb-web.sh $(VERSION) $(BIN_DIR)/web $(BIN_DIR)/orb-manager

## runtimes: the release's runtimes file, bin/runtimes/orb-runtimes-<version>.zip (SH1): every
## runtime id this build serves, the migration runner and the editor API contract, with the
## orb-runtimes.json manifest the site's release pull reads. Reproducible.
runtimes: manager
	@rm -f $(BIN_DIR)/runtimes/orb-runtimes-*.zip
	python3 packaging/orb-runtimes.py $(VERSION) $(BIN_DIR)/runtimes $(BIN_DIR)/orb-manager

## winres: the Windows exe's icon and version resource, as rsrc_windows_amd64.syso in this
## dir, which the next GOOS=windows build of the hub links in. Fetches go-winres, so it is
## a separate, opt-in step: CI runs it before `make release`; a plain build skips it and
## ships an exe with the default icon. WINVER sets the version (x.y.z).
WINRES ?= github.com/tc-hib/go-winres@v0.3.3
winres:
	$(GO) run $(WINRES) simply --arch amd64 --manifest none \
	  --icon packaging/windows/orb-manager.ico --product-name "Orb Manager" \
	  --file-description "Orb Manager" --copyright "Copyright (c) Greg Takacs" \
	  --original-filename orb-manager.exe \
	  $(if $(WINVER),--file-version $(WINVER).0 --product-version $(WINVER).0,)

## windows: cross-compile the Windows binaries from this Linux/WSL host.
## Nothing here needs a Windows machine or a Windows toolchain: the hub is
## CGO_ENABLED=0, so the Go compiler just emits PE files. Copy the result to the
## Windows side to run it there (see README, "Testing on Windows").
WIN_DIR   ?= $(BIN_DIR)/windows-amd64
windows:
	@mkdir -p $(WIN_DIR)
	CGO_ENABLED=0 GOOS=windows GOARCH=amd64 $(GO) build -trimpath -ldflags '$(LDFLAGS)' -o $(WIN_DIR)/orb-manager.exe .
	CGO_ENABLED=0 GOOS=windows GOARCH=amd64 $(GO) build -trimpath -ldflags '$(LDFLAGS)' -o $(WIN_DIR)/orbflash.exe ./cmd/orbflash
	@echo "built $(WIN_DIR)/orb-manager.exe and orbflash.exe $(VERSION)"
	$(call LIB_COPY,$(WIN_DIR))

## windows-gui: the one-window hub, exactly what `release` ships for Windows.
## -H windowsgui makes the exe PE subsystem 2, so a double-click shows only the
## app window and no console; the log redirects to %TEMP%\orb-manager.log when
## no console is attached (log_gui_windows.go). Run from cmd.exe to watch it
## print like the console build — the flag suppresses the allocated window,
## not an inherited console. `make windows` stays console on purpose: it is
## what win-test and the bench flows execute.
WIN_GUI_DIR ?= $(BIN_DIR)/windows-gui
windows-gui:
	@mkdir -p $(WIN_GUI_DIR)
	CGO_ENABLED=0 GOOS=windows GOARCH=amd64 $(GO) build -trimpath -ldflags '$(LDFLAGS_GUI)' -o $(WIN_GUI_DIR)/orb-manager.exe .
	@echo "built $(WIN_GUI_DIR)/orb-manager.exe $(VERSION) (GUI subsystem: window only, no console)"
	$(call LIB_COPY,$(WIN_GUI_DIR))

## crosscheck: prove every supported platform still compiles, sources AND tests.
## This exists because the port lock reached syscall.Flock, which has no Windows
## equivalent, and nothing but a native run ever noticed: a GOOS=windows build
## had simply never been attempted. vet type-checks _test.go files too, so the
## test suite is covered as well. The set is the release set on purpose: an
## artifact nobody ever type-checked is an artifact nobody should ship, and
## darwin/amd64 was exactly that gap once. Override with PLATFORMS="linux/amd64".
PLATFORMS ?= $(RELEASE_PLATFORMS)
crosscheck:
	@for p in $(PLATFORMS); do \
	  os=$${p%/*}; arch=$${p#*/}; \
	  printf 'GOOS=%-8s GOARCH=%-7s' $$os $$arch; \
	  if CGO_ENABLED=0 GOOS=$$os GOARCH=$$arch $(GO) vet ./... >/tmp/crosscheck.log 2>&1; then \
	    echo ' ok'; \
	  else \
	    echo ' FAIL'; cat /tmp/crosscheck.log; exit 1; \
	  fi; \
	done
	@echo 'all platforms compile'

## win-test: run the Windows test suite from this Linux/WSL host.
## WSL executes .exe files natively, so the Windows-only code — the exclusive
## port lock, the %LOCALAPPDATA% profile path, install-root browser discovery —
## is exercised for real instead of being cross-compiled and hoped for. The
## binaries run from this package dir on purpose: the Theme Editor tests locate
## the clone relative to the working directory and skip when it is not the one
## they were built from. Requires WSL interop; on a plain Linux host use
## make crosscheck, which proves the same code compiles without running it.
WIN_TEST_DIR ?= $(BIN_DIR)/windows-tests
win-test:
	@mkdir -p $(WIN_TEST_DIR)
	@rm -f $(WIN_TEST_DIR)/*.test.exe
	CGO_ENABLED=0 GOOS=windows GOARCH=amd64 $(GO) test -c -o $(WIN_TEST_DIR)/orbbind.test.exe ./internal/orbbind/
	CGO_ENABLED=0 GOOS=windows GOARCH=amd64 $(GO) test -c -o $(WIN_TEST_DIR)/esprom.test.exe ./internal/esprom/
	CGO_ENABLED=0 GOOS=windows GOARCH=amd64 $(GO) test -c -o $(WIN_TEST_DIR)/firmware.test.exe ./internal/firmware/
	CGO_ENABLED=0 GOOS=windows GOARCH=amd64 $(GO) test -c -o $(WIN_TEST_DIR)/main.test.exe .
	@echo '--- orbbind (Windows port lock) ---'
	$(WIN_TEST_DIR)/orbbind.test.exe $(TEST_ARGS)
	@echo '--- esprom (plan, partition table, pad4) ---'
	$(WIN_TEST_DIR)/esprom.test.exe $(TEST_ARGS)
	@echo '--- firmware (bundle load, the embedded zip Windows will flash) ---'
	$(WIN_TEST_DIR)/firmware.test.exe $(TEST_ARGS)
	@echo '--- orb-manager (Windows window, profile, API) ---'
	$(WIN_TEST_DIR)/main.test.exe $(TEST_ARGS)

## usb-doc-test: the pins on docs/wsl-usb-reattach.md and scripts/wsl-usb.sh. The
## runbook records behaviour measured once, by hand, so it drifts: a path, a verb or an
## exit code can go stale and nothing else here would notice. These are static checks, so
## they pass with no Windows, no cable and no board. Deliberately not part of test or
## check — those run on a Go toolchain alone, and win-test runs on Windows where python3
## is not guaranteed.
usb-doc-test:
	python3 -m unittest discover -s scripts -p '*_test.py'

clean:
	rm -rf $(BIN_DIR) rsrc_windows_*.syso
