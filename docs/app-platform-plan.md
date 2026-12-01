# gorb-os app platform — OS/app split, storage model, measurement protocol

Status: **P1–P3 landed 2026-10-12; P4 and P6 landed through 2026-10-20; P6b landed
2026-10-20 (§28) — the broker (`main/app/orb_svc.c/h`) is the app surface, the grant table
is live, the app platform is on card, and the theme platform is FORMAT 3-only end to end
(P6 CLOSED 2026-10-20, §27). The orb-manager hub speaks the FORMAT 3 store door (§28).
**§31 RULED and SLICED 2026-10-20: the animated-plate contract is the owner's ("sounds
good, start on the baker and the projection") and slices 1-2 are landed — rules 1-6 as
the plate-bank contract, `CLK_BG_MAX 16`, projection, pair mirror, baker, and suites
(§31.1 below); the split, the glass bench, and the composer export landed the same
day (§31.2): 9 of 15 presets bake animated, the bank measured 5–8 delivered fps on
orb-B. Open: the hub send-to-orb round, the comp-table bake, the abi check.** The
phase table below carries the evidence per row.** Written 2026-10-11 at commit
`a911468`; the owner ruled on
every open point the same day (§0.1). P4 may start. Two of the three bench
re-checks on the P3 row passed on orb-A 2026-10-12. The third — the PERMISSIONS
ladder under a real ask — was closed by ruling D19 (§0.8) rather than by the
bench: declare-at-install replaced the ask-prompt, so no shipped caller can
produce one.

Working copy: **`/home/greg/docker/Projects/gorb-os-2`, branch `main`** (owner's
call, 2026-10-11; reconciled onto `main` 2026-10-20, §28). The sibling `../gorb-os`
clone is on the same `main` at the same commit; the two divergent lines — this tree's
FORMAT 2 rip and the sibling's orb-manager hub work — merged clean (file-disjoint) and
`origin/main` was fast-forwarded over both, so every firmware and hub line citation in
this file resolves the same in both trees. The old `dev2` branch, whose five ahead-commits
were already in `origin/main` by patch-id, is deleted (§28). `/tmp/serflash.sh` now
builds from this tree's `build/`.

It answers the three questions the owner asked:

1. Which part of the current clock implementation is the OS, and which is the clock app?
2. Can every installed app's art sit in one shared store so the knob carousel stays lively?
3. What does running apps "not natively" cost in frames?

On question 2 the ruling is sharper than the original framing. Rotating between
**installed apps whose art is already resident** must not reboot: that is a pointer
swap. **Loading new art** — a theme, an install — does reboot, and the owner accepts
that as the cost of a commit (C1, D9).

Every number is read off a file or a build artifact in this tree, and the source is named with it. Two numbers cannot be given yet; they are marked MEASURE, and producing them is what P1 exists for.

---

## 0. Decision record

| # | Decision | Choice | Why |
|---|---|---|---|
| D1 | App execution model | Declarative packages, interpreted by compiled-in behaviour modules | The pixel path is priced in hardware (section 5): an interpreter there is fatal, an interpreter over decisions is free |
| D2 | Apps ship code | No. The card carries data; a new behaviour kind is a firmware build | `theme_schema.py:23` states the rule already: adding a kind the device does not know is one skipped row in a log line, not a corrupt dial |
| D3 | Escape hatch for app-authored logic | Deferred wasm3 (about 60-100 KB, apps written in C) against the same `orb_svc_t` table — **committed rather than deferred by D20 (§0.9): `.orbapp` carries the wasm3 module, so P7 is required work, not optional** | ESP-IDF 5.4 ships no user-space ELF loader; MicroPython (about 1.5-2 MB) does not fit a 2 MB slot with the image at 1,476,128 B |
| D4 | Native loadable code | Rejected for now | No loader anywhere in `~/esp/esp-idf/components`; it needs relocatable objects, a hand-rolled PIC loader, a pinned ABI, and the S3 gives no isolation for PSRAM data. Its one unique payoff is app-authored per-pixel painting, and D1's painter registry covers that cheaper |
| D5 | Switching an app | No reboot to rotate between resident apps. Reboot stays on the commit path: loading new art, i.e. install | section 2 |
| D6 | Where packages live durably | New `apps` data partition for catalog, manifests and geometry; art banks in three re-sliced `assets` slots; sector-granular, written off the visible path — **the art half is superseded by D20/D21 (§0.9): the partition keeps catalog, manifests, settings and the code module, and the three-slot re-slice is retired** | An erase suspends the cache. `main.c:62-71` exists precisely so nothing erases under a live dial |
| D7 | Where art lives while running | **Mechanism A (map many)** is the default now the page maths works for two flagships; M2/M3 confirm on the board | Both flagships plus the image's own segments cost 142 of 256 DROM pages (`orb_theme.h:48-55`, `build/gorb-os.map`); PSRAM was never the only option, it was the unmapped one |
| D8 | Working copy | `gorb-os-2`, branch `dev2`, at `a911468` | Owner's call. `/tmp/serflash.sh` repointed at this tree so a flash here cannot silently re-send the sibling's image |
| D9 | App installs keep A/B? | **No.** One slot, write, read back and CRC, then write the header, then reboot — **D21 (§0.9) narrows this: the payload that verifies before the first erase is now code, never art, so the half-copy this rule priced is a half-written module** | Owner ruling C1. A/B survives a torn write by keeping the *other* side bootable; the owner accepts that a torn app install costs that app and a re-copy of the card file instead, and section 2 keeps the header-last rule that makes a torn bank read as absent rather than corrupt |

### 0.1 Owner's rulings, 2026-10-11

These are decided. An implementer who disagrees edits this table, not the code.

| Ref | Decision | Ruling |
|---|---|---|
| B1 | Faces per app | **One face per app.** Options are exposed through OS hooks into the app's options menu |
| B2 | Who owns the theme picker | The **clock app** supplies it via the same options-menu hooks; the OS renders, the app decides |
| B3 | Where grants are approved | **On the dial.** The PWA approval screen comes later. Superseded in part by D19 (§0.8): the dial is the revocation surface, and approval moved to install-time disclosure |
| B4 | Where uninstall lives | The **OS options menu**, not inside the app |
| B5 | How many apps | **Cap 8 installed**, hard, no repartition |
| C1 | Art residency, A/B, capacity | **No A/B for apps.** Reboot on load is expected and committed. Provision **two flagship apps**, revisit the rest once those two exist |
| C2 | Fault handling | NVS fault counter; boot into the clock; mark the app `failed` with a reason shown in APPS — **amended 2026-10-21 by D35 (§0.10): "the clock" becomes "the home row", which is the shell menu; the clock quarantines like every other app now that it is one** |
| C3 | Provenance | Trust the card. Reserve a `sig` word at a fixed header offset so signing later does not move `GEOM_ABI` |
| C4 | Compatibility gate | `abi_min`/`abi_max` instead of `min_os_build`; out-of-range refuses with a named reason |
| C5 | Carousel identity | **Text only.** No art tile |
| C6 | Behaviour-kind registry | Compiled into the OS, one table, append-only IDs, never renumbered |
| C7 | Suspended apps | `service()` yes, `tick()` no; refresh on reveal |
| C8 | Uninstall the clock | Not offered. The clock is the permanent homing screen the long-press returns to, replacing the hardcoded `INPUT_SCREEN_CLOCK` — **SUPERSEDED 2026-10-21 by D35 (§0.10): the clock is a factory row and uninstalls like any app. The invariant survives as: long press returns to the shell's menu row, which is `is_home` and is chrome.** |
| C9 | Setting types | `int`, `enum`, `toggle` **and `string`**, frozen now |
| C10 | Card writes | No `sd_write`. Apps persist through NVS inside their quota |
| C11 | Tooling | `tools/orbapp.py` writes the container; upload lands `/sd/apps/<slug>.orbapp.part` then renames, exactly the theme path |
| C12 | Arena exhaustion | Evict least-recently-visible, log it |
| C13 | Vocabulary freeze | **Ratified 2026-10-11.** The whole vocabulary is OS-frozen, none of it is app-extensible: all 4 `KINDS` (window, strip, ring, flare), all 9 `FLAGS` bits, and the 17 `SOURCES` are OS-owned names resolved through one internal table fed by the `time` and `config` capabilities. An app declares which frozen names it uses; it cannot add one. Only `text` needs a config grant (it reads an app's own NVS keys). `battery` and `power_reserve` stay reserved and unimplemented — no power source is wired, so the bake tool must refuse them. The 12 calendar sources plus `none`/`value` are OS-internal to the clock's own theme schema and need no per-app grant at all |

### 0.2 Owner's ruling, 2026-10-12 — the clock app's bundled default art

| Ref | Decision | Ruling |
|---|---|---|
| D10 | Whose art boots the clock | **The OS ships no art.** The clock app carries its own bundled default artwork, ingested from the SD card. **The committed-source half of this ruling is revoked as of 2026-10-12:** the Design ID `WCD5-W1sic2…` (full string preserved in git history at `assets/sources/clock-app-default/DESIGN_ID`), its compiled container `clock_app_default.orbtheme`, and the Watch Composer layer kit `skeleton_theme.zip` the ID refers to are no longer in the tree. Restore them with `git log --diff-filter=D -- assets/sources/clock-app-default/` and verify against sha256 `95aa5d3a4b646d9e80c63e75a118778d548cb7a46d0fab7e90b482a6c5614d38` (kit) / `4559e0f525bf69f49acf7e4ea8cfb5df893e48ffd05897ee80063ef5f2e2bdc0` (container); the copies on the owner's Windows Downloads folder are *different files* and are not substitutes. Until P4/P6 ship the `.orbapp` container and the `apps`-partition ingest, this art is **recorded, not wired**: it does not touch the boot path, and the compiled-in `assets/clock_assets.{bin,h}` pair — source kit committed at `tests/fixtures/av-kit/` — stays the sole card-less boot fallback (section 1.1). |

This container was validated when it was written, and it is still byte-intact, but it is a FORMAT 1 file and no current reader will open it. `tools/orbtheme.py read_container` now refuses it at its format gate (`theme format 1; this build reads format 2`) before it reaches the checksums; recomputing them directly on 2026-10-12 still matches (header `86092E66`, art `DB5CC981`), so nothing is corrupt — the file simply predates FORMAT 2, which has no legacy path. The geometry below (`unpack_geom` on the blob it carries) was read while that call still accepted the container, and is recorded rather than re-verifiable today: hands `show=[1,1,0,1,0]`, 8 GIF frames at `tick_rate 4`, 128 delta rects, 0 tourbillon, and 2 rotating-second `aux` records (the c2 enamel subdial's seconds hand). Art is 2,650,159 B = 41 pages, inside the `SLOT_CAP` (0x400000) and the 234-page budget `tools/host_art_residency_test.py` pins. `skeleton_theme.zip` was byte-identical to the owner's source (sha256 `95aa5d3a4b646d9e80c63e75a118778d548cb7a46d0fab7e90b482a6c5614d38`) and its `manifest.json` carried the same `WCD5-…` ID; it is no longer committed. The Design ID holds a *reference* to the art, never the bytes (composer help, `Watch Composer.dc.html`); the layer kit holds the bytes, so the kit in history is the only remaining copy of those pixels.

Three facts for whoever wires this at P6. The container's slug and title are `skeleton`, which collides with the theme already installed under that slug on orb-A's card — it cannot go on a card as-is under that name. The committed container has never rendered on hardware: routine `serflash.sh` reflashes push only the app, never the `assets` partition, and the slot headers validate before the fallback is reached. And no tool converts a finished container back into the compiled-in `clock_assets.{bin,h}` pair — `bake_clock.py` regenerates that pair only from an Arduino-style `clock_style.json`/`theme.json` folder, and the composer's `orbtheme-baker.js` emits only the container. Building that reverse path, or the `.orbapp` packaging, is P4/P6 work, not this ruling.

### 0.3 Owner's rulings, 2026-10-12 (second round) — closing P2's item 1

The `opt_*` shell rendering is accepted as designed — the shell really does render
what the clock answers (`menu_view.c` `PG_TOP`/`PG_APP`, §7 item 2 done, `PG_THEME`
gone); §12.6's "NULL everywhere" row was stale and is corrected there. Three rulings
close the item; the work order is §13.

| Ref | Decision | Ruling |
|---|---|---|
| D11 | The theme picker's commit path | **A theme pick installs and reboots, unconditionally.** The stage-then-ask flow is rejected: no pending NVS key, no "reboot now" / "keep this dial" rows, no boot-time card install. Press on a theme copies the container into the alternate slot on the worker task, verifies it from flash, marks that slot live, and asks the OS for the reboot — the pick IS the confirmation. Failure stays honest: the row answers with its reason and the device does not reboot. |
| D12 | App option pages may nest | **Sub-menus, one level deep** (owner chose this ABI shape from the four offered). An app's option list can carry header rows that open one nested list; items live inside it, never inside each other. One ABI hook added (§1.4): `opt_kind` — `OPT_ROW` / `OPT_GROUP` / `OPT_ITEM`, contiguous-section convention, NULL hook = today's flat page. |
| D13 | The default theme's slot | **The factory default is never an install target, and stays pickable.** Today the flashed bank at `assets` partition offset 0 sits inside slot A's region and `target_slot()` installs into A whenever slot B holds an install: the second pick erases the default AND the `use_baked_in()` card-less fallback, which reads pixels from that same region. The model the owner ratified: **A = the default, B = the card install** — a swap flips which is live, it never copies over A. **D21/D24 (§0.9) keep the rule and change what fills it: the slot holds a whole multi-app FORMAT-3 bundle rather than one clock dial's bank, so A stays the shipped default bundle and the flip is the bundle swap.** **RETIRED 2026-10-19 by §26.** The premise it protects — that a board must boot to a theme it was flashed with — was dropped instead of amended: a fresh flash has **no theme**, and the dial renders each app's base form from OS primitives. No factory pixels means offset 0 stops being sacred, `assets` becomes two honest slots, and ping-pong unblocks without a home for the default being found at all. §24.1's four rejected homes are moot. The clause bound until then, and D30 shipped its refill, its `staged` word and its light on the single target slot under it.** |

### 0.4 Owner's ruling, 2026-10-12 (third round) — the M3 overflow-mechanism choice

The owner ratified the §14.1 ruling as proposed. Numbers, method and the
refusal-hunt finding stand there unchanged.

| Ref | Decision | Ruling |
|---|---|---|
| D14 | Which mechanism serves the overflow bank | **A (flash re-map) is the mechanism — for the overflow bank as for the primary.** The measured 3.6 ms of switch and 5% of read cost an arena saves do not pay its 471 ms boot fill and 3.86 MB of PSRAM (of 7.95 free), and steady rotation is identical at the reporting resolution. **B (PSRAM arena) ships dark** (`ORB_ART_MECH_B 0`) as P4's escape hatch — the only way a third flagship can boot when the page budget says no — with its gate measured and its ABI promise host-pinned. Flipping B on is one byte (`art_bank.h:98`); if it ever ships lit, its carried-bank rule applies (§14.1: the release-for-free variant re-fills at 471 ms, so an arena app carries its parked bank — the §6/M-carrier decision is mandatory for B, not optional). **D30 (2026-10-15, §20) lights B for the installed-theme runtime path only; A stays boot's mechanism and this row's overflow ruling stands. Implementation trap: `tools/host_art_residency_test.py:72` pins `#define ORB_ART_MECH_B 0`, so flipping the byte lands together with an update to that pin.** |

### 0.5 Owner's ruling, 2026-10-12 (fourth round) — the behaviour vocabulary, closing P0
The owner answered §9.2's question — which `CLK_KIND_*`/`CLK_SRC_*` become
OS-registered behaviours — with **"I didn't think we were going to expose
any of it, only time"**, and answered the paper's one open question (does
`now()` hand out the OS-converted `struct tm`) with **"raw time_t only —
apps convert themselves; the OS just guarantees the seconds."** The full
paper is `docs/history/behaviour-vocabulary.md`.

| Ref | Decision | Ruling |
|---|---|---|
| D15 | The behaviour vocabulary the OS registers | **None — the OS exposes only time.** `orb_svc_t` (§4.3) is the entire registered surface and its time entry freezes exactly as the plan already spelled it: `now(app, sec, frac, synced)` + `tz_label`, handing the **raw `time_t`** — no `struct tm` and no source name crosses the broker. The OS guarantees the wall second (the `compose_now` extraction: two time sources, `CLOCK_EPOCH`, the trust rule, the drift re-anchor), the scheduler's sub-second fraction (the sweep contract), and the synced flag. Conversion and every calendar derivation (`SOURCES` incl. `week`/`moon_age`/`quarter`) are app-side code — the clock's `comp_value` moves with the app per §1.2, and an app that disagrees about what Saturday is owns that bug. `SOURCES`/`KINDS`/`FLAGS`/`HOSTS`/aux-drive enums freeze as the **bake-to-app wire interface** under the append-only rule (`theme_schema.py:52-53`, static-pinned `orb_theme.h:122`); the OS never inspects them (§4.1 geometry is opaque). §4.1's `behaviour_kind` ships reserved 0, the `sig` discipline. **P0 is closed; P3's broker implements §4.3 verbatim.** |

### 0.6 Owner's ruling, 2026-10-12 (fifth round) — the app beat is set at runtime (D16)

Surfaced while presenting D15's full exposed surface: §4.3's prose promised
"a scheduler an app registers with (`period_ms`, `cb`, `budget_us`)", but
the frozen `orb_svc_t` carries no scheduler entry, and today's beat is
decided at activation inside the app (`clock_view.c:1935-1939` picks
`start_period` from GIF mode and `orb_bg_every_p()`; the shipped dial
disables the whole beat at zero — §13.7). The owner's ruling: the clock app
runs at 15/12/8/4 fps, so **the beat must be settable at runtime**.

| Ref | Decision | Ruling |
|---|---|---|
| D16 | How an app gets its frame beat | **The `tick()` hook stays the only callback; the beat is a runtime `set_beat` entry on `orb_svc_t`, bounded by the manifest.** The app never hands the OS a function pointer: delivery runs through the registry's `tick(app, now_ms)`, visible apps only (§1.4). The manifest's `period_ms` (§4.1) becomes the **ask** — what the app wants right now, adjustable at runtime through `set_beat` as before — and the manifest additionally carries an **explicit set** of acceptable rates (D32, R7). The OS picks the highest rung it can achieve that is no faster than the ask, and falls back to the set's floor when the ask is not achievable at all, so the owner sees the whole reachable range at install and an app can neither grab a rate the set forbids nor invent one. `BEAT_MIN_MS` applies to the floor. Budget policing stays as written: the OS measures each app's tick time against its declared budget and refuses/parks an overrun (§4.3, C2 discipline). **Since D32 there is no shared per-app beat:** the OS owns one flush cadence, and each live stack advances frames on top of it at its own picked rung. The flush still runs at the fastest live requirement, so a thin watch under a thick one costs the thick one's rate until the swap settles, and the §6 cadence-collapse guard measures that before it ships. *Amended by D32 (§23.4): the manifest table is an offer, the theme names what is present, and the beat is the OS's pick from a declared set.* |

### 0.7 Owner's rulings, 2026-10-12 (sixth round) — the tz offset and theme install join the surface (D17, D18)

Surfaced when the owner reviewed D15's full exposed surface: "I think I need
the TZ offset too. And I need to be able to copy my theme files into flash,
no?" Both are true gaps in the frozen paper. D15's raw-`time_t` ruling does
not work for the P6 clock app without the offset — the app converts by
itself, but the zone is owner config, not app config. And the theme picker
is app UI (B2) while install is the OS package manager (§1.1): today the
compiled-in clock calls `orb_theme_scan()`/`orb_theme_post_install()`
directly (`clock_themes.c:87,159`); on the card those calls must go through
the broker, and the invariant the incidents enforce is that **no app ever
opens the assets partition** — the OS copies, verifies, commits, reboots.

| Ref | Decision | Ruling |
|---|---|---|
| D17 | The tz offset on the broker | **Yes — `tz_offset(app, when, &offset_min)` joins the free `time` surface.** It returns the offset in minutes of the OWNER's configured zone (`orb_net`'s `s_tz` table, the `net_tz_set()` single door, `orb_net.h:77-97`) at any instant, DST included — the existing `tz_offset_min()` computation (`orb_net.c:369`, localtime-minus-gmtime) re-exported as the broker's fourth door. D15 stands untouched: still no `struct tm`, still no source name — the OS guarantees seconds AND the owner's zone, because a process-global `TZ` silently shared by twelve apps is exactly the split clock-authority D15 was drawn to avoid. `localtime_r` with `gmtime_r` plus this offset reproduces the dial's local time exactly. |
| D18 | An app installing a theme | **Yes — as requests, never as bytes: the `themes` capability (owner-granted).** `orb_svc_t` gains `theme_count` / `theme_id` / `theme_active` / `theme_changed` / `theme_note` / `theme_install(id)`. `theme_install` is D11 verbatim through the OS package manager — copy into the target slot, verify from flash, mark live, ask the reboot — gated by `orb_theme_id_ok()`, taking a scan-validated id and never a path. ~~An app's own art arrives in its `.orbapp` payload and is banked by the installer at install time (P4)~~ — **void under D20/D21 (§0.9): no container carries art, so the installer banks nothing and an app's pixels arrive only in a theme bundle. The six `theme_*` entries and the request-not-bytes rule all stand, and runtime flash writes still do not exist for apps, because §14.4 is the cheapest teacher of why.** The browser-upload trio (`/upload`) stays the owner's direct door, unchanged. |

---

### 0.8 Owner's ruling, 2026-10-13 (seventh round) — the permissions model (D19)

B3's prompt shipped (`da0ecd7`) and cost more than it bought. An ask could only
ever be exercised by an app the gate had already refused. Every app in the tree
today is compiled in and gate-free, so the ceremony had no subject, and the
PERMISSIONS bench item could not be closed by anyone holding the rotary. The
owner chose **Option B: declare-at-install is the grant**.

| Ref | Decision | Ruling |
|---|---|---|
| D19 | Where a capability is consented to | **At install, once, by the manifest's declared set — not by a prompt at first use.** `orb_app_t` carries `caps`, and the `.orbapp` manifest fills it (P4). A declared owner cap is live the moment the app installs. The dial's PERMISSIONS ladder stays, and its one power is **revocation**: a toggle closes a declared cap and reopens it. It can never open a cap the app never asked for. `orb_svc_set_grant()` refuses an ON outside the declared set (`ESP_ERR_INVALID_ARG`). `orb_svc_init()` masks every undeclared bit out of a stored word. A stale, restored or hand-rolled `orb.grants` can therefore only ever under-grant. **Absent is not zero.** A slot with no stored word was never decided, so its declared set stands. A slot whose stored word reads 0 is the owner's last word and stays closed. A partition wipe now costs the owner their revocations and never costs an app its consent — the direction B3's default-off had backwards. A refusal is evidence, not a request. The gate counts it, sets its bit in an ever-refused mask nothing but a reboot clears, and logs once per (app, cap) per boot. The ladder marks such a row `*`; the status ledger carries the names and the mask. `PG_CONFIRM` and the ask latch are gone: the cap row is the decision, one press. Compiled-in OS-tier apps carry `caps = 0` and are gate-free by tier, not by grant; their mask proves any call that walked past it. **Consequence for P4:** install-time disclosure is the UI that carries the consent — the manifest's capability list prints on the install confirm. A "real ask" can never again be owed on the bench, because nothing ships that can be asked for. The first P4 card app exercises a denial. |

*Amended by D53 (§0.17, 2026-12-01): the install confirm that carries this consent is shown where the install is requested (the studio site's page, or Orb Manager), and the yes travels with the request; the glass confirm stays only for a request that carries no approval.*

### 0.9 Owner's rulings, 2026-10-13 (eighth round) — containers carry code, art is theme-only, and assets resolve through a registry

The upload bench proved the install ladder works on hardware. The design review that
followed changed what the ladder installs. The owner ruled on eight questions. The
decisions reverse D18's art transport, retire the three-slot art re-slice, and promote
wasm3 from an optional tier to a committed one. D3's "escape hatch" wording and §5's
"only when a real app demands it" recommendation are superseded by D20.

| Ref | Decision | Ruling |
|---|---|---|
| D20 | What `.orbapp` carries | **Manifest, settings, asset declarations, and executable code. Never art.** The code is a wasm3 module (60-100 KB runtime, apps stay C, existing toolchain survives) run over the same frozen `orb_svc_t`. P7 stops being optional. Raw native machine code loading stays refused: ESP-IDF 5.4 ships no user-space loader, and §5 prices what unaudited pixel code costs the 123 ms commit. |
| D21 | Where an app's art lives | **Nowhere in the app.** `.orbapp` never ships a byte of art. Art arrives only in a theme bundle. An app that cannot find an asset either substitutes an OS global or refuses to run, and the app decides which. D18's "an app's own art arrives in its `.orbapp` payload and is banked by the installer" is void. |
| D22 | The fallback tier | **The OS ships renderers, not pixels.** The tier is five generated primitives: solid rect, rounded rect, stroked ring, rotated bar, and text in the compiled-in font. No fallback bitmap ships, so D10 ("the OS ships no art") stands: a filled rectangle the compositor draws is not artwork, a shipped fallback file is. Where a fallback would look wrong the layer is simply absent, which is D21's "the app decides" arriving by another route. The global-asset tier and the fallback tier are the same five routines. |
| D23 | The asset registry | **Two halves with different growth rules.** The *class vocabulary* (text, sprite, hand, plate, ring, bank, layer, status) is a frozen C enum, versioned by the `abi_min`/`abi_max` the header already carries. The *named slots* live in the manifest's asset table, owner-scoped as `<slug>/<name>`, with `global/<name>` for the frozen set, and that table is the app's **offer**: what it *can* paint. Since D32 the theme's per-app element table is the **declaration**: what is present, in what order, with what pixels. Offer and declaration are checked against each other at install in both directions, and every slot the theme does not name stays silent on the app's own default (D31). Resolution picks between those two namespaces and nothing else, so one app's `bg` can never shadow another's. A PR promotes a **class**, never bytes: two apps wanting the same pixels is coincidence, two apps wanting the same kind of slot is a shared abstraction. *Amended by D32 (§23.4): the manifest table is an offer, the theme names what is present, and the beat is the OS's pick from a declared set.* |
| D24 | Format compatibility | **FORMAT 3 only, no backward path.** `orbtheme.py` refuses FORMAT 2 at the format gate exactly as it already refuses FORMAT 1. The shipped kits get re-baked. No dual reader. |
| D25 | Launch apps | **The two shipped apps run bare.** Clock and HSB use globals only and declare no app-specific art. The app-namespaced half of the registry ships dark. `global/` carries the first release. |
| D26 | A missing required asset | **Refuse at install, in both directions.** Content an app declares required and no theme supplies is a refusal, and so, since D32, is a theme whose element table names a class or element the installed app cannot paint: an app cannot promise to draw a thing it was given no instruction for. The owner learns both on the page that already lists refusal reasons, not after an activation that shows nothing. A theme section naming an app that is **not installed** is neither — it installs, and the intersection resolves (§23.8). *Amended by D32 (§23.4): the manifest table is an offer, the theme names what is present, and the beat is the OS's pick from a declared set.* |
| D27 | The wasm3 memory bound | **Declared in the manifest and gated at install**, in the same shape as `caps` and `period_ms`: the owner sees the cost before consenting, and a module that cannot fit never writes a byte of flash. A trapping module bills a C2 fault, so two strikes mark the app failed and the dial boots to the clock. |
| D28 | Who defines the format | **The firmware's resolver is the source of truth.** The theme editor adheres to it, never the reverse. |
| D29 | The theme budget | **`ORB_THEME_SLOT_CAP`, 0x3F0000 (4,128,768 B) per bundle**, policed by the editor at build time and again by the installer at verify time. It is a 63-page ceiling at the measured 64 KB MMU page. **The row read "(4,128,764 B)" from §0.9 until 2026-10-15; `orb_theme.h:372` says 0x3F0000 and 0x3F0000 is 4,128,768.** |
| D30 | Flipping among several card themes | **RULED 2026-10-15 (owner): the PSRAM hybrid, default-first — lazy, no reboot, no size gate.** Two worker stages per flip. (1) Select the baked-in default: a selection change, zero PSRAM, and it frees the previous theme's arena. (2) ONE fused card pass streams the bundle into both the PSRAM arena and the other flash slot (ping-pong) while P6's flip page paints a progress bar; verify the arena by streaming CRC, swap the live bank at a tick boundary, then write the slot header LAST (D9's order; the ledger reads `staged` until commit). One theme is resident at a time, so every bundle ≤ D29's ceiling flips lazy — the two-arena /2 arithmetic and the per-size split are retired. Boot refills the arena from the committed slot: no card on the boot path, +≈0.15 s at av-kit and ≈0.5 s at cap (D14's fill arithmetic, moved onto flash). A torn flip leaves glass and boot on the default, which the owner accepted; the previous theme stays one press away in its slot. Arm A (copy+reboot) survives only as the fallback when the arena cannot allocate at flip time. Measurements §19.2; the ruling's full text, its consequences, and its outstanding bench gate are §20. **P6.3 as shipped (2026-10-19, §24): the fused boot refill, the lit mechanism B and the `staged` word landed; the ping-pong half did not, because D13's amendment was declined and the default has no home that does not consume a slot (§24.1). The flip is single-slot-B until it does. **P6.4 (2026-10-19, §24.8) built the flip page's store half: /api/v1/sd/bundle is the ingest's first live caller, /api/v1/sd/theme stores a verified bundle, and the page's store button warns the owner that a cut mid-copy returns the factory clock — the sentence §24.5(2) assigned to this slice. The glass half (progress bar, arena swap at a tick boundary, ping-pong) waits on the default's new home and on P6.5's reader. **§26 settled the first half of that on 2026-10-19: the reader landed (§25.7) and the default's new home is that it has none, so the glass half is unblocked — with this ruling's "a torn flip lands on the default" restated as "lands on the base render, with the last good theme still in the other slot", which is the same promise and a version-matched floor under it.** |
| D31 | Content when a theme carries none | **The app supplies its own default.** Theme content wins wherever the bundle carries it. Where it does not, the app renders a default rather than showing nothing, and D21's two choices ("substitute an OS global or refuse to run") gain the third it left open. The default is code, not bytes: D22's five primitives draw it, so D21's "`.orbapp` never ships a byte of art" stands and D10's "the OS ships no art" stands. The selector is §4.1's `assets` flag, which that row already named "D21's fallback contract": `required` keeps D26's install refusal, `optional` means the app has a default to draw. App-carried *layout* for a silent theme reads from the container's own `geometry` region (§4.1: opaque to the OS, already size- and CRC-checked at `orb_app_manifest.c:319`) — the only reading those counts exist for. §9 item 3 is closed for the clock. |
| D32 | Who declares a displayed element, and who sets the pace | **Ruled by the owner 2026-10-15.** The **theme** declares, per app, the elements it displays — identity, class, pixels, animation frames, opacity mask, and the **depth order** of the stack — in one legible schema the OS can read. The **app** says how and where each element it was given is painted, and when it needs repainting. Every element is bound to its theme, so a different theme re-composes the same app. The **OS** composites in the declared order and picks, per live app stack, the **highest frame rate it can afford** out of a declared acceptable set (a watch ladder like 4/8/12/15 fps; another app 1 fps to as-fast-as-possible), asks that app to repaint at that pace, and adjusts the pick dynamically. Recorded as heard in §23. It re-opens **D23**, **D26** and **D16**, with those amendments applied to §0 on 2026-10-15 (§23.4, wording at §23.9), and voids §22.2's opaque per-section geometry (§23.3). Split as ruled: the element table is **P6**, the scheduler is **P8** — numbered P8 because P7 is the ratified wasm3 tier (§23.5). R6 and R7 are ruled (§23.6, consequences at §23.7); R2 is ruled with D26; R3, R4 and R5 are open (§23.8). |
| D33 | Where the product logic runs | **The browser holds it. Go is a thin same-origin shim.** RULED by the owner 2026-10-20, ahead of P6b's editor work. The next orb-manager release is served from a server and flashes over Web Serial, the browser ESP Writer flow ESPHome Web uses, so no Go process may hold product logic. Every FORMAT 3 rule (the writer, the two budget sums, the element table, the preview, the release pack) lives in browser JS and must run with no hub present. Go keeps three jobs: serve the page, forward device calls same origin, and the serial plus fleet machinery the desktop build still needs. `orbnet.ContainerName` stays a pre-gate and never becomes the authority on a bundle. No new Go format package enters the tree. The derivation, the three verified facts behind it, and the P6b decisions it changes are §29. |

**What this retires.** The three-slot art re-slice of §3.2 (`art0`/`art1`/`art2`) is
withdrawn: with no art in any container there is no per-app bank to place, and
`partitions.csv` stays exactly as pushed on 2026-10-12. `orb_art_reserve()`'s per-app
bank claim and D18's art-banking installer path are shelved rather than deleted,
D30's ruling (2026-10-15, §20) wants no per-theme reserve — one theme is resident at a time — so the shelf stands as dead code. `CAP_ART`'s meaning moves
from "its own bank" to "the theme slot the registry resolved for this app".
D13's A/B survives with changed content: A is the shipped default bundle, B is the
installed bundle, and a pick flips which is live. **§20 (D30, 2026-10-15) supersedes
that pairing for themes: both slots become ping-pong install targets, and the card-less
fallback moves from slot A's pixels to the baked-in `clock_assets` mmap, which is why
"A is never an install target" is no longer load-bearing. Verify the mmap fallback
covers the card-less boot before erasing A — bench item §20.5(2).**

**The capacity question D21 does not answer.** A theme covers every installed app at
once, so a bundle carries N flagship banks against one 4 MB ceiling. The clock's
shipped av-kit bank is 1,173,563 B (18 pages) and the kit3 stress bank measured
3,858,874 B (59 pages), so one kit3-sized app nearly fills a slot by itself. The
owner's ruling is that this is a theme-editor budget decision rather than a firmware
one, and D29 polices it. Two launch apps drawing on globals fit with room to spare.

### 0.10 Owner's rulings, 2026-10-21 (ninth round) — the clock and the HSB editor become factory apps (D35)

P9's design review ended with the owner rejecting the "system app" concept outright.
The two compiled entries are not a tier; they are two apps that happened to ship in
the image, and the platform's own rules say what that makes them.

| Ref | Decision | Ruling |
|---|---|---|
| D35 | Clock and HSB as regular apps | **The compiled tier keeps one row: the shell menu.** The clock and the color picker ship inside the firmware as real `.orbapp` containers (authored by `tools/make_factory_apps.py` from `tools/orbapp.py`, transcribed to `main/app/orb_app_factory_blobs.c`), and a boot rung — `orb_app_install_provision_clean()`, right after `resolve_boot` — runs them through the SAME installer a card file pays: identity ladder, slot state, `install_decide`, erase-copy-verify-header-last, `card_upsert`. They occupy ordinary slots (clock 0, picker 1), take ordinary `g<slot>`/`c<slot>`/`x<slot>` keys, uninstall through the same door, and are quarantined by C2 with no exemption — because C2's home exemption now lands on the menu, which is chrome and cannot fault. `ORB_BEHAVIOUR_CLOCK = 3` registers the dial face beside the picker's kind 1 (C6 append-only: kind 3 is claimed by this ruling and never reused). **C8 is amended, not retired**: the invariant "long press returns to a row that always exists" survives by moving `is_home` to the shell menu row — uninstalling the clock cannot strand the dial, and the dial boots to the shell (the boot screen is the first walkable entry; the C2 rule now says boot into the home row, and the home row is chrome). **Factory-reset rule**: the clean-slate rung keys on the ledger, not a marker — zero live slots means the box is fresh or wiped and gets the pair; a board whose owner uninstalled the clock has a non-empty ledger and the uninstall is permanent until they press the Restore button (`POST /api/v1/apps/factory`), which re-seeds only what is absent and never walks back a serial (`RESET ALL` calls the same rearm path). **Settings move**: the picker's three numbers become declared settings (`hue` 0..359 def 210, `sat`/`bri` 0..100 def 80/90) stored under the row's own namespace through the broker's `cfg_*` with the disarm edge as the commit point; the clock's theme selection stays theme-system state in `orb.settings`, not app config. **Zero-RAM note**: the clock's art bank is theme-owned (D21) — its row carries `art_bytes 0` exactly like every other card row, so the move costs no internal RAM; it retires static `.bss` table bytes and costs ~8 KB of image for the two containers. **SUPERSEDED 2026-10-26 by D36 (§0.11) in arrival mechanism only**: the rows, their identities, the menu's home, the settings move and the key model all stand; shipping them inside the image, provisioning them at boot, and the `/api/v1/apps/factory` restore door are replaced by hub-seeded installs through the ordinary doors.** 

### 0.11 Owner's ruling, 2026-10-26 (tenth round) — the factory apps ship as seed artifacts, not flashed rows (D36)

D35 put the containers in the image and the installer calls in the boot path. The owner rejected the shape: a factory row is an install that happens to be seeded, and the platform already has one install path — the card/file ladder behind `/api/v1/sd/app` and `/api/v1/apps/install`. Provisioning at boot forks a second writer of slots, the card, and the ledger into the boot path, and every gate the ladder owns (owner words, header-last, serial ladder) gets a second caller that a bench test can never make identical. The restore door was the same fork wearing a hat: the same code, a different trigger, and a UI button only firmware could press. One path, one writer.

| Ref | Decision | Ruling |
|---|---|---|
| D36 | How the starter rows arrive | **The image ships no app rows and no starter theme; the hub seeds them through the same doors an owner uses.** The firmware keeps the two behaviour implementations and the shell menu — the menu is chrome, `is_home`, and the long-press target, exactly as D35 ruled — and sheds everything else D35 bolted on: `orb_app_factory_blobs.c` and the image front go, the boot provisioning rung and the rearm-after-RESET-ALL path go, `POST /api/v1/apps/factory` goes, the page's Restore button goes, and the CMake rule that stitched `assets/orb_default.img` into the flash manifest goes, so a bare flash yields a board whose card answers zero rows and whose theme system holds nothing. The seed artifacts are generated once, at release, by `tools/make_factory_apps.py` and `tools/make_seed_theme.py` into `tools/orb-manager/seed/`: the two `.orbapp` containers keep their D35 identities (kinds 1 and 3, serial 0, the picker's declared settings) and the default theme keeps the `orb-default` slug, because a hub-sent row is a card row and must read like one. The hub's `POST /api/orb/seed` drives the device's own doors end to end: card mount through the existing mount door, art file through `/api/v1/sd/app`, theme through `/api/v1/theme/install`, rows through `/api/v1/apps/install`, active theme through the settings door. The step list is decided from device state before any write — `seedNeeded` answers what is missing from the menu rows, the installed-apps list and the theme list — so a re-press is free and a half-seed resumes without touching a completed step; every write happens only behind the no-running-app gate the fleet apply already honours, and progress streams as NDJSON like every other fleet route. A brand-new board is one hub press from usable, and the board stays owner-modifiable the moment seeding ends: uninstall the clock and it stays uninstalled until the owner sends it again — the hub's seed is idempotent on device state, not enforcement, and it never walks back a serial or resurrects a row its own uninstall door removed. **Consequences:** C2's home exemption and C8's amended invariant are untouched — the shell menu still cannot fault and still owns the long-press; the clock's and picker's `g<slot>`/`c<slot>`/`x<slot>` keying, settings namespaces and zero-RAM position are properties of the ladder, not of who feeds it, and survive verbatim. The D35 section's blob-pinning suite retires with the blobs; the host sentinel retargets to the generators; the fake orb grows the same doors so `seed_test.go` can drive fresh, idempotent and gated passes without glass. **D35 stands as the ruling on what the rows are; this ruling replaces only how they arrive.** |

### 0.12 Owner's ruling, 2026-10-29 (eleventh round) — the shipped default theme is a Composer bake (D37)

| Ref | Decision | Ruling |
|---|---|---|
| D37 | Which theme a fresh board gets | **The hub's default theme is `Skeleton`, baked by the Composer, and it is the only theme the shelf ships.** D36 left the default theme's bytes to `tools/make_seed_theme.py`, which lifted them out of `assets/orb_default.img` — a FORMAT 3 slot image, and a slot image carries no preview plane. The consequence was a product defect rather than a smaller default: `installTheme` sends the first `.orbtheme` the resolved `themes/` dir holds, so the one theme a wiped board is guaranteed to own answered `GET /api/v1/sd/preview` with a 404, and the hub's Themes card and the dial's own picker both picture a theme from that class 9 plane. A default that cannot picture itself reads as a broken export. `bake_clock.py` cannot close the gap — it refuses class 9 by design ("the compiled pair has no field for a thumbnail") — and repacking the same pixels cannot invent a plane that was never composed, so the only tool that can produce a default is the one that draws the dial: `bakeClock3` through `exportTheme3`, which attaches `previewPlane3()` to every bake. The default therefore ships as the Composer's `Skeleton` preset (FORMAT 3, abi 4, one `clock` section, eight art rows and a 232x232 RGB565 preview at the bank's running end, 2,732,236 B, art 32.8% of the one-slot ceiling), and `assets/orb_default.img` stays in the tree as the provenance of the compiled-in bank alone. `tools/make_seed_theme.py` and `themes/aviator.orbtheme` are deleted; D36's mechanism stands untouched and only its source of bytes changes. **Consequences:** the default theme is no longer reproducible from committed text — the bake needs real Chrome pixels — so it is a committed artifact under the same rule as the firmware bundle and the vendored composer, and the browser-free gate on it is `tools/make_default_theme.py --check`, which walks the container's own element table and refuses a missing preview row, an abi the firmware will not read, banks past the slot, and a shelf filename that disagrees with the name inside (the device files a theme under a stem derived from the NAME and ignores the filename, so those two must match or the Themes face can never line the row up). `tools/host_orbapp_install_test.py`'s seed leg retargets to that check. A dial already holding the old `aviator` row keeps it as its own row: the derived id moved with the name, and the hub's install stays idempotent on device state, so this is visible only as a second theme until the board is wiped — which is where seeding runs. |

### 0.13 Owner's ruling, 2026-10-28 (twelfth round) — clock sound is theme content (D39)

The owner wants the clock to tick and chime, with synthesized defaults and an owner upload for every event. The full design, the hardware facts, the prototype's measurements and the slices are `docs/history/sound-plan.md`. This row is the pointer, not the text.

| Ref | Decision | Ruling |
|---|---|---|
| D39 | Where clock sound lives, who plays it, who decides when | **Sound takes the pixel split line for line.** The PCM is **theme content** in the clock's FORMAT 3 section, under a new `ORB_ASSET_SOUND` class appended at 10 (the AUX/PREVIEW append, no ABI move), with one slot per event (`tick_loop`, `chime_q1`, `chime_half`, `chime_q3`, `chime_hour`, `strike_hour`); D21 holds, so no installed byte of the `.orbapp` carries sound. The **OS** owns the clock-agnostic engine (ES8311 over I2S, the amp on GPIO 46, a compiled mixer, loops anchored to wall time) behind a new `sound` capability declared at install (D19). The **clock app** owns the schedule (the loop, the quarters, the hour strikes, quiet hours). The **defaults ship as a generator** inside the clock's D37 editor region rather than as WAV bytes, and owners set every slot in a new **Sound** tab of the clock's editor, generated, uploaded or silent, delivered over the existing theme upload and install path. **Not built.** The `orb_svc_t` signatures, the payload header, extra encodings, sweep-hand anchoring, volume ownership and the DMA ring size are open in `docs/history/sound-plan.md` §8, and the ring size waits on bench measurement M-S1. |

### 0.14 Owner's rulings, 2026-10-30 and 2026-10-31 (thirteenth round) — every hand, pointer and ring is a driven row (D41), and D39 amended

The owner wants every hand and pointer general: a retrograde hour or second hand, an hour disc turning behind a window, a jumping minute, a dragging date, the station's waiting second hand. The cadence-only ruling of 2026-10-30 was widened on 2026-10-31, after this branch was rebased onto the merged `main`. The model, the encoding, today's code it replaces and the slices are `docs/history/hand-motion-plan.md`. The same round amended D39 (`docs/history/sound-plan.md`, the amendment table under its status line). D40 is not used for this: `docs/history/bugfix-batch-2026-10-29.md` already cites a D40.

| Ref | Decision | Ruling |
|---|---|---|
| D41 | How hands, pointers and rings move | **Every element that shows a value is a driven row with four independent axes:** a **source** (`SOURCES`), a **path** (D34's `rotate` / `retrograde` / `slide-x` / `slide-y`, with `indexed` kept only as an old spelling of rotate plus jump), a **cadence** (`sweep`, `step` *N*, `jump` = step 1, `stop-to-go`, `drag`, with an `ease` that is a settle on a step and a flyback on a retrograde), and a **placement** (pivot, C4's `parent`, and depth). It covers all six HAND slots (the dial slot can turn, as a wandering or jump hour), AUX pointers, and BANK rings. It is theme content in the three-way mirror, read by the clock app; **no OS change**. **Encoding:** a v5 clock stamp appends three element columns (`cadence`, `cad_arg`, `ease`; stride 25 → 28, the C4 precedent). HAND rows may carry the drive columns AUX rows already have, AUX rows honour `order` as a depth bucket, and `ORB_BUNDLE_SCALARS_N` stays 26. A row that names nothing keeps today's behaviour exactly. Meaningless combinations are refused at the door (D26). `hand_angles` and the AUX path become one drive function before any format change (slice G1). |
| D39 (amended) | Rates, patterns, jumps, defaults | The tick loop beats at the second hand's step rate, or at the balance's beat under a sweep, and every voice renders at 1/2/4/8. The hour patterns are `count`, `ships_bells`, `morse`, and `repeater` (trigger open). Jumps get event slots (`jump_minute`, `jump_hour`, `jump_date`). Every catalog sound is available for any slot of its kind, and each of the 15 presets has a default mapping. Sweep-hand anchoring (open item 4) is ruled. |

### 0.15 Owner's rulings, 2026-11-01 (fourteenth round) — sound becomes an OS service (D39 amended again)

With the plane tracker about to want sound, the owner moved it from the clock's private call to the app platform. `docs/history/sound-plan.md` §8 has the detail.

| Ref | Decision | Ruling |
|---|---|---|
| D39 (amended) | Sound as a platform service | **`CAP_SOUND` is owner cap 8** (`sound` in a manifest, revocable on the dial). **`orb_svc_t` gains three entries** (26): `sound_play(app, slot, flags, delay_ms)`, `sound_stop`, `sound_active` — an app plays its OWN theme's sounds by slot, never a pointer, and its voices die when it is suspended (C7). **Level and quiet hours are the OS's**, applied by the engine to every app, set on the dial's new **Sound** page or over `/api/v1/sound`. The clock declares `sound`. The repeater sounds on a **knob press on the dial**. Silence during a theme install is accepted. Compressed encodings are shelved (ADPCM likely the default when they return). The Python sound prototypes retire; the JS generator is the only one. |

### 0.16 Owner's rulings, 2026-11-01 (fifteenth round) — one app per theme, themes picked in the OS, a generic stage, JSON in the OS, installed-or-not (D48–D52)

*Renumbered 2026-11-02 at the merge into `main`: these five were D43–D47 on `feat/wasm-apps`, and `main` already used D43 for the composer stack (docs/composer-stack-plan.md). D43→D48, D44→D49, D45→D50, D46→D51, D47→D52, here and in the code; commit messages on the branch keep the old numbers.*

Taken after §43 landed. §43's move of the clock's theme picker into an OS page was right in place and wrong in shape; these rows fix the shape.

| Ref | Decision | Ruling |
|---|---|---|
| D48 | What a `.orbtheme` holds | **One app's theme, full stop.** Each app bakes and delivers its own theme. FORMAT 3's N-sections-addressed-by-slug shape is reverted: it was never used and never will be. The writer (`tools/orbbundle.py`), the reader (`main/art/orb_bundle.c`) and the parity suite move together (three-way rule). Supersedes the multi-app half of D21's capacity note and of §22.2. |
| D49 | Where themes are picked | **In the OS menu under Themes.** One layer per theme-aware app beneath it (Clock, Flights, …); when only one installed app is theme-aware, Themes opens straight onto that app's themes. An app's own menu entry carries its settings only (range, boost, …), never theme choice. Theme-awareness is a manifest declaration. |
| D50 | The dial stage | **Generic, not clock-shaped.** The §43 stage is renamed and opens the calling app's own theme by slug, so any theme-aware app poses rows, sets complications and plays its own sound slots through it. |
| D52 | App states | **Installed or not, full stop** (2026-11-01). An app can be on the SD card and installed from there; that is all. There is no third state, no toggle and no door for one. Uninstall releases the app (engine and page) and erases its grants, faults, settings and secrets; installing it again is a fresh provisioning. C2's fault quarantine stays: an installed app the OS refuses to run until `/api/v1/apps/clear` (or the dial's retry) lifts it. §43.3 records the removal. |
| D51 | JSON | **An OS service.** A streaming pull tokenizer (events with nesting depth), run natively over an OS-held network body or a small app buffer; apps keep only their key-to-field mapping. Rides with the HTTP generalization (http and https, methods, request body, headers both ways). |


### 0.17 Owner's ruling, 2026-12-01 — approval is given where the request is made (D53)

Replaces the glass confirm of orb-os-net `docs/specs/om-design.md` D7 for requests that carry an
approval, and moves D19's install-time disclosure off the glass for them. Code: `main/net/orb_studio.c`
"OM F3" (F-D1, F-D2), `main/net/orb_studio_core.c` (the work reader, the session body's `fetch`),
Orb Manager `tools/orb-manager/web/tabs.js` and `app.js` (the install presses).

| Ref | Decision | Ruling |
|---|---|---|
| D53 | Where an app install, an app update or a firmware update is approved | **On the page where it is asked for, tied to that request.** When the owner presses Add, Update now or Update firmware on the studio site, or Install or Update in Orb Manager, that page shows the confirm (for an app: the capabilities the container declares, the list the glass showed until now) and the yes is recorded on the request. **The wire:** the firmware adds `"approved"` to the `fetch` list its session body already sends (the mechanism `"licence"` uses), and a work item the owner approved carries `"approved": true`. The site sends the key only to an orb that advertised it, so an older firmware never sees it. **On the orb the key is untrusted input:** only the literal JSON `true` counts; a string, a number, `null`, an object, an array or a second `approved` key is no approval and the item is kept (it is asked on the glass as before); on a theme item it means nothing. It never skips a check: the version order, the free slot, the room, the licence, the size and sha256 of the download, the staged header's slug and version, and the signature at install all run exactly as for a glass yes. **An approved app** installs without a glass question. **An approved firmware** is fetched and staged under the same SITE policy, then the glass shows "Restarting to update in 10 s. Turn to cancel." for 10 s: a turn declines it (the staged slot is un-set, the orb stays on the firmware it runs, the item reports declined); no turn, or a press, restarts into it. A glass already busy with another question when the item arrives means the firmware is not fetched and is asked again at the next session; a glass that becomes busy before the notice means the staged slot is un-set and the item is asked again at the next session. **No approval, no change:** an item without it (queued before this ruling, or from a site that does not send it) keeps today's glass question, and so does the session's own update offer, which no one requested. **What binds the yes to the bytes:** the item's `sha256` is checked over every downloaded byte, and the capabilities are inside those bytes (the signed container header), so an orb that downloads the item's file installs exactly the capabilities of the release that sha names. The site must therefore show the confirm from the same release whose `sha256` it puts on the item, and a release published between the confirm and the queue needs a new confirm; the orb adds no second capability check. **After a restart mid-item** (staged firmware booted, or an app installed before its report went out), an item whose target already runs at that exact version reports ok instead of "not newer". **Orb Manager:** its LAN installs of a newer app or firmware never asked the glass; each Install and Update press now shows the capability confirm in Orb Manager before the first byte leaves, and the firmware dialog is its own confirm. A LAN downgrade, a same-version rebuild or an unprovable stamp keeps the knob question (k1-2's anti-rollback guard, which is not install consent). **Order of release:** the site must accept `"approved"` in `fetch` before any orb runs this firmware against it (the site's reader refuses an unknown fetch kind). |

---

## 1. The line, drawn at today's files

Today the OS reaches into the clock by name. `input_router.c` hardcodes `INPUT_SCREEN_CLOCK` and calls `clock_view_screen()`; `orb_net.c:2261` hardcodes `to=clock|menu|hue`; `main.c:93-95` calls three `*_init()` in a fixed order. That is the coupling this split removes.

### 1.1 Stays in the OS (never ships on the card)

| Area | Code to keep | Why it cannot be app data |
|---|---|---|
| Boot ladder | `main.c` whole, incl. the pre-`display_init()` install order | an install must not race a paint |
| Panel and flush | `display/display.c`, `co5300.c`, `display_mark_rows*`, `display_commit_row`, `display_fb_mirror`, the bench counters | hardware, TE timing, DMA |
| Compositor | from `clock_view.c`: `fill_sprite_dsc`, `fill_plate_dsc`, `make_layer`, `layer_spr`, `sprite_bytes`, `sprite_drawable`, `paint_ctx_init`, `paint_row_ctx`, `paint_row`, `blend_px`, `mix_16_16`, `trigo_sin`, `rot_sin_cos`, `swept_rect_box`, `swept_box`, `area_union`, `mark_rows`, `l4_active`, `request_commit`, `mark_all_layers`, `clock_layer_commit`, `map_blend`, the `s_row_snap` flush gate | the measured 0.22 ms/row and 185-232 ns/px live here (section 5) |
| Delta-bank playback | `s_canvas`, `gif_apply_frame`, `build_bg_dscs`, `show_plate_frame`, `bg_frame_now`, `bg_rate`, `gif_tick_ms`, `gif_mode` | keyframe-plus-rect playback is not clock-specific |
| Frame scheduler | `tick_timer_cb`, `tick_base_ms`, `hand_beat_ticks`, the deadline ladder, `report_fps_if_due`, and today's `clock_view_set_bounce` (rename: suspend/resume) | the LVGL task is the one animation clock and the only widget context |
| Art bank and mmap | `art/art_bank.c` whole | the MMU budget is device-global (section 3) |
| Package manager | `orb_theme.c`: header parse, `slot_verify_pixels`, `copy_into`, `adopt`, `orb_theme_boot/stage_load/unstage/scan/delete`, the upload trio; plus `orb_sd.c` mount/lock/`orb_sd_name_ok`/path builders | verify-then-commit, the card lock, the A/B discipline **for themes** (apps drop A/B per D9 and P6 reconciles the paths) |
| Input | `knob/knob.c`, `input/input_router.c` rewritten as a registry | the one knob, the two-level gate, `knob_row_step` |
| Power and motion | `power/idle_dim.c`, `imu/imu.c` | policy owner; apps request, never write (section 4) |
| Time service | `orb_net.c` SNTP, the tz table, `orb_net_time_synced()` | one clock authority; exposed as `orb_time_now()` (section 4) |
| Radios, HTTP, OTA | `orb_net.c` STA/SoftAP/httpd/OTA/rollback | no app may own the radio or the boot slot |
| Menu shell | `menu/menu_view.c` row pool, cursor clamp, `orb_menu` worker, service/reap path | the OS's own UI (section 7) |
| Fallback | the compiled-in `assets/clock_assets.{bin,h}` pair, `orb_theme_geo.h` macro indirection | a board with a dead card still tells the time |

### 1.2 Becomes the clock app (`apps/clock/`)

| Area | Code to move |
|---|---|
| Dial art | the whole pixel bank: `assets/clock_assets.bin`, every `clk_sprite_t`. The clock app's own bundled default (ruling D10) was the Design-ID-sourced container committed at `assets/sources/clock-app-default/` (§0.2) — no longer committed, recoverable from git history — recorded now, wired by P6 once `.orbapp`/`apps`-partition ingest exists |
| Scene and geometry schema | `clk_theme_t`, `clk_bg_rect_t`, `clk_comp_t`, `clk_aux_t`; the `THEME_FIELDS`/`COMP_FIELDS`/`AUX_FIELDS` wire lists; `theme_schema.py` SOURCES/KINDS/FLAGS; `GEOM_ABI` |
| Time to hand math | `hand_angles` (hour/min/sec mapping, sweep phase, railway, `second_sweep`/`tick_rate` policy), `s_bt_ctr`, `s_bt_frac` |
| Tourbillon | `tourbillon_advance`, `tourb_chords`, `tourb_stamp_pose`, `tourbillon_ink_mark`, `tourb_mark`, frame-bank selection |
| Complications | `comp_value`, `comp_frame_index`, `comp_strip_positions`, `comp_strip_digits`, `comp_slot_show/hide`, `comps_update`, `comp_create_slots`, `comp_bucket`, `complications_create_bucket`, `comp_touch_box`, `comp_add_jobs`, and the calendar/astronomy constants (`MOON_SYNODIC_S`, `MOON_NEW_MOON_S`, `comp_iso_week`, `comp_year_leap`) |
| Sub-dial hands | `aux_create`, `aux_update`, `aux_value_1000`, `aux_angle_10`, `aux_insert_at`, `aux_add_jobs` |
| Layer ordering policy | the z-stack discipline of `clock_layer_commit` (982-1051), submitted as a layer list rather than coded into the compositor |
| Its own settings | tick rate and sweep, the `--matte` bake policy, `CLOCK_L4_MARK_STATIC_BOXES` |
| Its own UI | the THEME menu page and the `/themes` PWA: that is the clock app's installer |
| Toolchain | `bake_clock.py`, `prep_watch_kit.py`, `kit_check.py`, `theme_schema.py`, `orbtheme.py`, `tools/watch-composer/` |

### 1.2a The compiled renderers, named against the class enum (the P5b naming pass)

§1.2 lists the clock's derivations by function name. This pass puts each one against the frozen `orb_asset_class_t` (D25, `main/assets/orb_assets.h`) and the six primitives it maps to, and records which is OS-generic and which stays clock policy. It settles nothing new: it reads §1.1, §1.2, the D25 freeze and the per-commit cost table of §5 together. The test for each row is one question — *does a weather app need this exact code?*

| Area (§1.2 row) | Function | Feeds | Verdict |
|---|---|---|---|
| Time to hand math | `hand_angles` (275) | `hand` | **Clock policy.** The mapping is watchmaking; the payload is not. It emits an angle, which is the whole `hand` contract, and `ang[0..4]` never leaves the file. OS takes the number, never the formula. |
| Sub-dial hands | `aux_angle_10` (1584) | `hand` | **Generic.** `zero`/`span`/`value_max` to tenths of a degree is integer-only and mentions no watch. A fuel gauge needs it. Move it to `main/gfx/` with the `hand` job builder. |
| Sub-dial hands | `aux_value_1000` (1554) | `hand` | **Clock policy.** It knows what a power reserve is. |
| Complications | `comp_value` (1180), `comp_iso_week`, `comp_year_leap`, the moon constants | `bank` / `text` | **Clock policy, and it must stay.** D15: no `CLK_SRC_*` name crosses the broker. The app converts seconds to local time and owns the calendar bug. |
| Complications | `comp_frame_index` (1093) | `bank` | **Generic.** Signed round-to-nearest at `scale x16`, clamp below zero, *wrap* (never clamp) at `count`. It is `theme_schema.frame_index()` verbatim, so the wire contract already fixes it; the OS owns both ends. Move it to `main/gfx/` as the `bank` selector. |
| Complications | `comp_strip_positions` (1108), `comp_strip_digits` (1121) | `text` | **Split.** The glyph-index reduction is `theme_schema.strip_indices()` verbatim and generic; formatting an integer as the date drum's digits is clock policy. The OS draws glyph indices from a box and a `glyph_step`; the app chooses the digits. |
| Complications | `comp_slot_show/hide`, `comp_add_jobs` (1442) | `bank` / `layer` | **Clock policy.** It is a job list. §5 prices interpreting it as free; the app builds the list, the OS paints it. |
| Tourbillon | `tourbillon_advance`, frame-bank selection | `bank` | **Clock policy** — one rotating frame per beat is an escapement, not a library. |
| Tourbillon | `tourb_chords` (472), `tourb_stamp_pose` (516) | `bank` | **Generic.** The alpha-chord row extent and its rotated stamp are how *any* rotated art marks rows tightly instead of taking the swept box. Only the tourbillon calls it today. Move both to `main/gfx/` and keep the `/1024`-times-64 scale contract intact — breaking it puts stamped rows outside restored rows, and the artifact is invisible to the fps line. |
| Layer ordering | `clock_layer_commit` (982-1051) | `layer` | **Both, and that is the split.** The z-stack *discipline* is policy the app submits as a list; the commit that walks the list is `gfx_commit()`, already in `main/gfx/`. |
| Its own settings | `second_sweep`/`second_railway`/`tick_rate`, the `hand_beat_ticks` phase counter (`s_bt_ctr`/`s_bt_frac`) | — | **Clock policy.** Cadence is the app's own feel. The OS keeps the one timer (§1.1) and hands back beats. |
| Pixel path | `blend_px` (238) / `gfx_blend_px` (456), `gfx_paint_row_ctx` (321), `mix_16_16` (224), the in-place flush gate inside `gfx_commit` | all six | **Already in `main/gfx/`**, byte-identical maths since P1. Per-pixel, so interpreter cost lands per-pixel — the one row that can never move behind the broker. `s_row_snap` and `paint_layer` in the §1.1 list are the pre-P1 names: the snapshot buffer is gone (the gate compares the staged band against the PSRAM mirror in place, `orb_gfx.c:384-392`) and `paint_layer` is inlined into `gfx_paint_row_ctx`; `l4_active`/`request_commit` now live in `orb_sched.c`. §10 records the P1 renames. |

Two constraints the pass leaves standing, both already written down:

1. **The `text` class has two answers, and the clock uses the baked one.** The dial's only text render is the banked glyph strip (`comp_strip_digits` + the bake's glyph bank); its LVGL digital label is long gone, repurposed as the bounce gate at `clock_view.c:1967`. The OS's own answer to the same class is the *generated* fallback, gated by `orb_asset_text_ready()` (`orb_assets.c:260`) and taken when an app ships no font (`orb_assets.c:404`). So a `text` slot resolves two different ways depending on whether art is present, which the resolver already encodes and D25's one-name-per-thing freezes the naming of. An app that declares `text` and ships no art still gets readable glyphs — that is P5b's second pass line, and it is the cheap path an app like `hsb_color` takes.
2. **`orb_gfx.h` still includes `clock_assets.h`** for `clk_sprite_t` and `CLK_SCR_W/H`, and takes an art-bank `base` per call. The header names P6 as the owner of that debt. Until it is paid the rows above move into `main/gfx/` but cannot be *called* from outside the clock, which is why P5.5 sits between this pass and the first non-clock app.

### 1.2b P5.5 design constraints, read off the tree (2026-10-13)

A first implementation pass was written, found to rest on three wrong assumptions, and reverted. These are the corrections, each verified against a file rather than reasoned from the plan. They decide the shape of P5.5 and cost nothing to state now.

1. **`gfx_prim_ctx_init()` does not exist.** `orb_assets.h:266-268` describes it as the compositor-side entry that bakes a primitive into a caller's plane and fills a `gfx_paint_ctx_t`, so a fallback rides the same path and the same role counters. Nothing in `main/gfx/` defines it. Writing the promise and not the function is the exact drift the D25 freeze is meant to prevent, and building it is the first commit of P5.5.
2. **A fallback cannot bake into the app's art bank.** `art_bank_extra_ptr()` returns `const uint8_t *` (`art_bank.h:238`) — the bank is a mapped, read-only region. A generated plate has to be written somewhere, so a fallback's pixels are heap memory the row owns, freed on del and on wipe. The precedent is already in the tree: `tourb_chords()` allocates PSRAM per row (`clock_view.c:481-485`), and `orb_assets.h` already routes its one LVGL dependency through an installed function pointer rather than an include, for the identical host-suite reason.
3. **The registry already hands out compositor-compatible records.** `orb_asset_prim_bake()` writes a `clk_sprite_t` (`orb_assets.h:300`), the type `gfx_paint_ctx_init()` consumes, with `color_off = PRIM_LEAD` (4) — plane-relative, and non-zero precisely to satisfy `gfx_sprite_drawable()`. So the adapter P5.5 needs is small. The catch is that each baked row points into its *own* plane while each tier-1 row points into the theme payload, so the table stores a base per row and `orb_gfx.h`'s single-`base` assumption does not survive contact with two tiers.
4. **`orb_asset_t` carries geometry, not styling — by design.** It has no colour, alpha, corner radius, bar width or string, and adding them would put a theme's palette in a registry record. So the styling belongs on the layer descriptor, which is the app's own claim. `orb_layer_desc_t` must carry `color`/`alpha`/`r`/`thick`/`text` and a generator override, appended after the frozen `art` field and never reordered.
5. **The frozen ABI's signatures settle two questions.** `layer_add` takes `(app, desc)` and returns one int (`§4.3`): no plane argument, so the plane is the module's to own (point 2); no z argument, so paint order IS table order, and reordering a layer means del and re-add. Both readings are forced, not chosen, which is worth writing down before someone rediscovers it as a limitation.
6. **One trap the table must not reintroduce.** A `gen_prim` field left at 0 reads as `ORB_PRIM_RECT`. For a `HAND` slot that is a silent lie — the app asked for a hand and gets a rectangle. The descriptor's unset value must map to "whatever the class says", with `SPRITE`/`PLATE` the only classes that genuinely mean `RECT`.

**Landed 2026-10-13 against all six.** Two of the constraints moved shape under implementation, and both moves are worth recording before the code is read as if the notes described it. Point 1: `gfx_prim_ctx_init()` lives in `orb_layers.c`, not `orb_gfx.c` as `orb_assets.h` originally said (the header's comment now says so too). The seam it is — bake output into paint input — needs no LVGL at all, and living in the LVGL-free TU is what lets `host_orblayers_test.py` drive it with vectors instead of leaving the promise build-checked only. Point 5's forced readings stand; a sixth forced reading surfaced in `orb_svc.c`: `CAP_UI` is a free cap (`orb_svc.h:79-83`), so the "revoke wipes the glass" door this section sketched cannot exist — `orb_svc_set_grant` refuses a free cap's toggle above the layer code. The wipe lives at the two doors a free cap actually has: `orb_svc_app_suspended` and `orb_svc_forget_row`. The commit is the layer table itself (`main/gfx/orb_layers.{h,c}`, ~600 lines with the comments the design cost), the four wired entries plus the live/refused ledger pair in `orb_svc.c`, the forward typedefs in `orb_svc.h` (a complete type there would drag `clock_assets.h` and `esp_err.h` across the app boundary — the P5b lesson applied), and `tools/host_orblayers_test.py`: 73 host vectors over the shipped table and the shipped registry, 10 source-rewrite mutants all caught, plus mirror lints pinning the harness's two copies of compositor maths (`gfx_paint_ctx_init`'s gate, the swept-box formula) against `orb_gfx.c`'s own text. The job list it builds (`orb_layers_jobs`) has no caller yet — the clock routes its own layers and stays that way until P6 — which is exactly the pass line the table row promised: reachable through the gate, refused for the documented reason, counted either way, on the host, before a single pixel of it is benched. **D30's ruling (§20) lands on this seam for P6: the flip page owns the glass while one fused card pass fills both the PSRAM arena and the ping-pong slot, and boots refill that arena from flash — the card never re-enters the boot path.**

### 1.3 Also an app, and the cheaper proof the ABI works

`color/color_picker.c` is a screen with an armed state and knob input and no OS tether beyond the router. It is the second registered app and the first non-clock one. `orb_net.c:2261`'s `to=clock|menu|hue` becomes a slug lookup and `INPUT_SCREEN_COUNT` disappears.

### 1.4 New OS code that does not exist yet

| Module | Owns |
|---|---|
| `main/app/orb_app.c/h` | manifest reader, the `apps`-partition catalog, per-app state (installed / active / order / `failed`), install with reboot, uninstall from the OS page, the residency arena owner, the C2 fault counter |
| `main/app/orb_svc.c/h` | the `orb_svc_t` table, the grant check, the per-app call counter, the NVS quota check |
| `main/gfx/` | the compositor, delta bank and frame scheduler extracted from `clock_view.c`; P5 gives the `layer_*`/`bank`/`status` broker stubs their bodies |
| `main/assets/orb_assets.c/h` | **new (D23, P5b):** the asset registry — the frozen class enum, `<slug>/<name>` vs `global/<name>` resolution and its two fixed orders, and the five generated fallback primitives (D22). Owns the answer `orb_theme_slot_bytes()` returns today, generalized from one clock bank per theme to a named slot per class, and `main/art/orb_theme.c` shrinks by its offset arithmetic. `main/app/orb_app_manifest.c` and `tools/orbapp.py` gain the manifest's asset table together, so resolver and writer cannot drift. **Since D32 the manifest's asset table is the app's offer and the theme's per-app element table is the declaration; the compositor reads the declaration.** |
| `apps/clock/` | the clock app, built as one package plus a compiled-in fallback; under D25 it ships bare (globals only) and its art arrives in a FORMAT 3 theme bundle (D24, P6) |

The ABI is a small struct of function pointers, all called on the LVGL task, which is what lets the wasm3 tier arrive later without touching apps:

    typedef struct orb_app orb_app_t;
    struct orb_app_iface {                 /* every call runs on the LVGL task */
      esp_err_t (*activate)(orb_app_t *, const orb_svc_t *);
      void      (*suspend)(orb_app_t *);   /* park the tick; service() still runs (C7) */
      void      (*resume)(orb_app_t *);    /* clean repaint + restart the tick (C7) */
      void      (*tick)(orb_app_t *, uint32_t now_ms);      /* visible apps only */
      bool      (*armed)(orb_app_t *);
      void      (*set_armed)(orb_app_t *, bool);
      void      (*input)(orb_app_t *, int32_t delta, bool pressed);
      void      (*service)(orb_app_t *);   /* reap its own worker jobs, even parked */
      /* Options, one face per app (B1). The OS renders the page; the app answers
       * the rows. This is also how the clock app supplies its theme picker (B2):
       * the OS owns the list, the app owns what the list means. Single-level
       * nesting per D12 (§0.3): a GROUP row opens the run of ITEMs beneath it,
       * the shell hides those ITEMs until the group is open, and a NULL opt_kind
       * is the whole pre-D12 flat page. The shell validates the convention. */
      int       (*opt_count)(orb_app_t *);
      orb_opt_kind_t (*opt_kind)(orb_app_t *, int idx);  /* ROW | GROUP | ITEM (D12) */
      const char *(*opt_label)(orb_app_t *, int idx);
      const char *(*opt_value)(orb_app_t *, int idx);   /* rendered after the label */
      void      (*opt_inc)(orb_app_t *, int idx, int32_t steps);
      void      (*opt_sel)(orb_app_t *, int idx);       /* the press, if it acts */
      void      (*opt_arm)(orb_app_t *, bool armed);    /* gate the knob like a screen */
      const orb_menu_page_t *(*menu)(orb_app_t *);      /* NULL = no page, common */
    };

`suspend` keeps `service()` alive and stops `tick()` (C7), so a weather app parked
behind the dial can still finish an HTTP refresh it posted, but cannot repaint or be
counted against the frame budget. Nothing may repaint from `service()` — the OS drops
those marks and logs it, because a hidden app committing rows is precisely the
cadence collapse the fps findings measured.

Fault handling is the OS's, not the app's (C2): an abort inside any hook above is
caught at the panic handler, the fault counter for that app id goes up in NVS, and
the next boot comes up on the **clock** with the app marked `failed` and its reason
shown in the APPS page. Two consecutive faults mark it failed permanently until the
owner reinstalls. Because the S3 gives no MPU protection for PSRAM data, this is a
reboot boundary, not a recoverable error, and the ABI deliberately has no
`on_crash` hook an app could be trusted to run.

---

## 2. Reboot on commit, no reboot on rotate

Two operations were conflated until ruling C1. Loading **new** art is an erase-and-rewrite of the region the dial reads pixels from, and it ends in a reboot — `main.c:62-71`'s install-before-`display_init()` ordering is exactly that, and the owner accepts the dark screen it costs. Rotating between **already-resident** apps is a widget and descriptor rebuild, and must not reboot.

`art_bank.h:20-22` deliberately never unmaps, because the LVGL image descriptors built in `clock_view.c` cache raw pointers into the mapping. Those descriptors are already rebuilt on every activation (`build_bg_dscs`, `fill_sprite_dsc`, `comp_create_slots`, `aux_create`), so an app swap is a pointer and widget rebuild, not a flash operation. With both flagship banks resident at once (section 3.3) the swap needs no flash I/O at all.

| Operation | Touches flash? | Reboots? | Allowed on | Target |
|---|---|---|---|---|
| activate / switch (resident) | no | **no** | LVGL task, in the router's poll | one full-page commit, about 150 ms |
| activate / switch (evicted) | read only, re-mmap | no | worker, then swap | under 400 ms, never blocks the knob |
| install from card | yes, erase and write | **yes** | boot time, before `display_init()`, like a staged theme | refuse over budget, name the reason |
| uninstall, from the OS options menu | yes, erase | no, once nothing resident aliases it | worker task | confirm first, like `orb_theme_delete()` |
| firmware OTA | yes | yes | unchanged: boot slot + rollback | unchanged |

Why activation still cannot be allowed to write, priced: a 3.9 MB install is about 960 sectors, and an erase suspends the cache while the SPI bus is busy, which stalls every flash-resident read including LVGL's rendering code. Un-probed builds of the shipped dial measure 133.6-138.2 ms mean flush, and the accepted carriage recipe 123.3 ms at 7.41 median fps (`docs/history/fps-budget-findings-2026-10-10.md:23-24,107,114`); a 4 KB sector erase is in that same order. A live install turns a 7 fps dial into a stuttering one for seconds, which is the failure the pre-`display_init()` install order was written to prevent.

**What dropping A/B for apps gives up (D9), and what bounds the damage.** The theme path's two slots exist so an interrupted install leaves the *other* side intact and the dial still boots something recognisable (`orb_theme.h:24-28`; bench-proven at `.clinerules:444-458`, including the pending-theme ladder that gives up after 3 attempts and falls back to the baked-in bank). One slot has no such spare, so an install torn by a power cut or a pulled card leaves a bank with nothing to fall back to *inside that slot*. Three rules recover most of it without a second slot, all already written in `orb_theme.c`:

1. write payload and geometry first, read them back and CRC them **before** the header is written;
2. the header carries `serial` and is the only thing that makes a bank live, so a torn install has no header and its slot reads as **absent**, never as corrupt art;
3. a boot that resolves to no valid bank falls back to the compiled-in `assets/clock_assets.{bin,h}` pair, and the app is marked `failed` with its reason (C2) rather than retried forever.

So the accepted failure is bounded: a bad install costs the owner that one app and a re-copy of the card file, not the dial, and it can never show half of one theme and half of another because a half-written bank has no header and so never becomes the live one. Themes keep their A/B path as shipped; this ruling covers the app container, and P6 reconciles the two install paths rather than running both indefinitely.

## 3. Storage: the new partition, the theme bundle slots, and where art lives

### 3.1 Measured facts

| Item | Value | Source |
|---|---|---|
| MMU page size | 64 KB | `build/config/sdkconfig.h:854` (`CONFIG_MMU_PAGE_SIZE=0x10000`) |
| MMU pages per region / regions | 256 / 2 | `soc/esp32s3/include/soc/mmu.h:18` |
| DROM address window | `0x3C000000..0x3E000000` | `soc/esp32s3/include/soc/soc.h:168-169` |
| App `.flash.rodata` (the shared claim on that window) | 298 KB = 4a7c8 | `build/gorb-os.map` |
| App `.flash.text` | 1.00 MB = 10054c | `build/gorb-os.map` |
| App image in a 2 MB slot | 1,476,128 B | `build/gorb-os.bin` |
| Shipped compiled-in bank (av-kit) | 1,173,563 B = **18 pages** of 64 KB | `assets/clock_assets.bin`, `stat`; `CLK_BLOB_BYTES`, `LAT_BYTES_PRIMARY` in `main/art/art_bank.c:640`; source kit at `tests/fixtures/av-kit/` |
| Flagship bench theme (kit3) | 3,858,874 B = 59 pages of 64 KB | measured 2026-10-12 from `assets/sources/watch-orbital-kit3.zip` (sha256 `c910be26dde63eb4…`), which is no longer committed: restore it from git history to re-run this bake. **Not** `assets/clock_assets.bin`, which holds av-kit — an earlier revision of this row cited that file and so read as if the shipped bank were kit3 |
| `assets` partition | 8 MB at 0x420000, two A/B slots at 0x0/0x400000, cap 4,128,768 B (0x3F0000) each | `partitions.csv`, `orb_theme.h:48-55,296` |
| `www` partition | 1.25 MB at 0xC20000 | `partitions.csv` |
| `storage` (NVS) | 24 KB at 0xD60000, shared with the WiFi credentials | `partitions.csv` |
| Unallocated flash tail | 2.60 MB (0x29a000, ends 0xD66000 of 16 MB) | `partitions.csv` comment, verified by arithmetic |

| Per-app art footprint, flagship | 3,924,410 B (3,858,874 art + a 64 KB header block) = **60 pages** | arithmetic on the flagship row above |
| Two flagships mapped together | 120 pages + the image's own **22** (`.text` 17 + `.rodata`/`.appdesc` 5, per `idf.py size` 2026-10-11) = **142 of 256** | arithmetic; 114 pages of headroom. An earlier revision of this row counted only `.rodata`'s 5 and said 125 |
| Measured flagship, for calibration | `perpetual-calendar` = 2,503,747 B = **39 pages** on the board (§10); two of *these* plus `.rodata` = 83 of 256 | boot line `39 MMU pages`, `art_pages` in `/api/v1/status` |
| Two flagships in `assets` | 7,848,820 B of 8,388,608, **539,788 B spare** | arithmetic; the partition is the binding limit, not the MMU |
| Two *maximum*-size banks | 128+128+22 = **278 of 256 — overflows** | arithmetic; why `orb_art_reserve()` caps the running sum, not each request |

The DROM window is shared with the app's own `.rodata`, which is why `art_bank_init()` maps only `need_bytes` (`art_bank.h:37-41`). With `.rodata` at 298 KB the window is not the binding limit: the 8 MB `assets` partition is, at two flagship banks. That is exactly the capacity ruling C1 asks for, which is why mechanism A stops being a coin flip.

### 3.2 Agreed layout

```
/sd/apps/<slug>.orbapp              the drop zone (card; hand-copied or uploaded)
/sd/themes/<name>.orbtheme          FORMAT 3 theme bundles, several may coexist
assets 0x420000 + 8 MB              TWO A/B slots unchanged (D13 as re-scoped by
                                    D21/D24): 0x0 and 0x400000, cap 0x3F0000 each,
                                    each holding ONE whole theme bundle.
                                    The three-slot art re-slice of this section's
                                    earlier draft is RETIRED by D20/D21: no app
                                    carries art, so no per-app flagship bank
                                    exists to place. The `apps` partition holds
                                    containers (header + settings + code), not
                                    pixels.
apps, data, 0xD80000, 0x280000      2.5 MB: catalog + manifests + settings +
                                    the wasm3 module of each installed app
PSRAM arena (cap from M2)            overflow only: banks past the resident budget
NVS "orb.apps"                       installed / active / order /
                                    grants / settings / fault counters
```

**Correction to §3.2's original (2026-10-12), superseded by D20/D21 (2026-10-13).**
This section formerly sliced `assets` into `art0`/`art1`/`art2` for one flagship bank
per installed app. D20/D21 moved every pixel out of the container and into the theme
bundle, so the re-slice has no purpose and the partition stays as landed in
`e166897` (two 0x3F0000 A/B slots at 0x0/0x400000, cap `ORB_THEME_SLOT_CAP`).
The `apps` partition and every other row are unchanged from the table the owner
approved and the board pushed.

The new `apps` partition fits exactly in the unused tail: `0xD80000 + 0x280000 = 0x1000000`. It moves no existing row, so the `nvs` retention invariant at the top of `partitions.csv` holds and the WiFi credentials survive the change.

**Landed 2026-10-12** (owner approval, `e166897`, its own commit per the bench rule). The table went onto orb-A once at `0x8000` and reads back byte-identical to `build/partition_table/partition-table.bin`; the nine parsed rows end at exactly `0x1000000`. Lookups are label-only tree-wide, so no offset constant anywhere needed moving. Post-push: `ota_0` valid, art bank 18 pages / 1,173,563 B mmap'd, credentials and tz intact, D19 ladder 34 checks 0 failed.

**Capacity arithmetic against the cap of 8 (B5), re-run under D20/D21.** With no art in
any container, an installed app is header + settings + asset declarations + one wasm3
module. The slot stride is `APPS_SLOT_STRIDE` (0x41000, 260 KB) and the geometry ceiling
is `APPS_SLOT_GEOM_CAP` (256 KB), so the per-app budget is now the code budget, and a
real wasm app costs tens of KB. Every one of the 8 slots fits with orders of magnitude
to spare, and the flagship question moves off the `apps` partition entirely: it becomes
how much art one 0x3F0000 theme bundle can carry for all installed apps at once (D29),
which is a theme-editor budget decision and not a firmware one. The former
*two flagship + several small* mix in this paragraph is obsolete: nothing is
flagship-sized on the app side any more.

Do not shrink the two app slots to buy room: 1,476,128 B used of 2 MB, and `partitions.csv` already warns that a slot smaller than the image turns every upgrade into `ESP_ERR_OTA_VALIDATE_FAILED`.

`storage` at 24 KB is the other real constraint, and C9's `string` settings make it tighter: an 8-app grant-and-config table with free-text values needs a per-app byte quota and a size check at install, before any app gets `config`.

### 3.3 Residency: A is the default, B is the overflow valve

| | A: map many (**default**) | B: copy to PSRAM (overflow) |
|---|---|---|
| Art lives | mmap'd flash, one slot per installed app | packed PSRAM arena, filled from the card at boot |
| Cost per switch | one full-page commit, no flash I/O | copy on the worker, then one full-page commit |
| Hard limit | 256 DROM pages, shared with the image's own 22: two flagships cost 142, so A is not what caps us | PSRAM free bytes after `s_canvas` (434 KB), `s_fb` (434 KB), the tile ring and the tourbillon chord buffers |
| Risk | none at two flagships; a third would be measured before it shipped | OPI bandwidth is already being paid for by the flush path and the canvas restore; sprite reads there can steal the very ms the fps model measures |
| Precedent in this tree | exactly what `art_bank.c` does today, one bank at a time (`art_bank.h:37-41`) | the tourbillon chord caches (`clock_view.c:864`) and the GIF canvas already do this |

A becomes the default because the page maths is no longer in doubt at two flagships: 142 of 256, using the image's measured 22 pages rather than `.rodata` alone. What ships unchanged is the *single-bank* mapping of today; M2 now proves the two-bank case on the board rather than discovering it, and M3 checks A against B for the overflow path only. The ABI hides the choice behind `orb_art_reserve()` either way, so an app never learns which mechanism served its pixels — which is what keeps B viable if a third flagship is ever wanted. **M3 measured that check 2026-10-12 (§14) and the owner ratified A for the overflow bank as D14 (§0.4); B ships dark as P4's escape hatch.**

## 4. Apps, capabilities, and gated configuration

### 4.1 The package

One file per app, mirroring the `.orbtheme` discipline in `tools/orbtheme.py`: all little-endian u32 words, every field widened so no padding rule differs between the bake and the reader, header CRC32 and payload CRC32, verified whole before a byte is committed.

    header    magic 'GRA', FORMAT, GEOM_ABI, hdr_size, serial, baked_ms,
              abi_min, abi_max,                       <- C4: refuse out of range,
              sig,                                    <- C3: reserved, 0 today,
                                                        signing later moves nothing
              slug[24], title[32], hdr_crc            <- whole words, disjoint ranges
    manifest  app_id, behaviour_kind,
              layer/comp/aux/bank counts,
              period_ms (the app's ASK under D32 — D16: set_beat may only move
              within the declared rate set, which P8 adds, D16),
              capability bitmask,
              wasm_mem_max,                           <- D27: refuse at install if the
                                                        module cannot fit the bound
              n_settings, setting_off,
              n_assets, asset_off,                    <- D23: the legible asset table
              geom_off/geom_size/geom_crc, code_off/code_size/code_crc
    settings  per descriptor: id[16], type, min, max, default, def_str[32]
              type in {INT, ENUM, TOGGLE, STRING}     <- C9, frozen now
    assets    per declaration: class id, owner-scoped name, required/optional flag
              <- D23's named slots and D21's fallback contract; the ONE legible
                 surface of an app's drawing, and the preview's only source (D28).
                 The flag is D31's selector: `required` keeps D26's install refusal,
                 `optional` says the app draws its own default for that slot.
    geometry  the app's own records, opaque to the OS  <- D31: this is also the
                 app's DEFAULT layout, the content it draws when a theme carries
                 none for it. The counts above decide its size (C3, item 3).
    code      the wasm3 module (D20). FORMAT 2's `payload`/art words retire.

`min_os_build` is gone (C4): a package carries `abi_min`/`abi_max` and the OS refuses one outside its `GEOM_ABI` with the numbers in the reason, the way `theme_schema.py` refuses an unknown kind. There is no icon or tile field anywhere in the container (C5) — the carousel is text, so a title is the app's whole visual identity. Under D21 the art rule stops being a validation and becomes an absence: **a FORMAT 3 container has no art field to misuse**, so a writer that emits one is refused by the layout itself, not by a check.

The container must keep the three-way mirror rule from `theme_schema.py`: the Python writer, the C reader, and the sentinel test move together, or the test fails rather than shipping a dial with the hands' pivots in the overlay's slots.

Two rules are load-bearing, both copied from the theme path:

- the header's `app_id` must equal the filename stem, checked through one helper reached by upload, scan, boot and stage (`filed_as_its_own_slug()`'s shape), or a mis-filed app reads as a broken installer;
- nothing is committed before the whole payload verifies, and a half-uploaded file stays invisible under a `.part` name that the scan does not glob;
- `tools/orbapp.py` is the only sanctioned writer of the container (C11), standing beside `tools/orbtheme.py`, and browser upload lands at `/sd/apps/<slug>.orbapp.part` then renames through the same `orb_sd` validators. The `/apps` PWA is **deferred** (B3): grants, uninstall and the catalog all have to work from the dial alone first.

### 4.2 Capabilities

The manifest declares what it needs, and the declaration is the consent: the
owner gave it when the app installed (D19, §0.8). Nothing is implicit, and
nothing is asked for at first use — the ask-prompt B3 shipped is gone. The dial
owns the other direction: the PERMISSIONS ladder lists what each app declared
against what still runs, and every row is a revocation the owner can take back.
A cap the manifest never declared cannot be granted at all, from the dial or
from flash. Install-time disclosure — printing the declared list on the install
confirm — is P4's job, and it is the only place consent is now given.

| Capability | Grants | Gate |
|---|---|---|
| `time` | `orb_time_now()`, tz label, tz offset (D17) | free, always on: no app is useful without the clock |
| `config` | its own NVS keys under `orb.apps`, within the manifest's declared settings | always on, bounded to its own namespace, its declared types and the per-app byte quota |
| `power` | a request to change the dim timeout or hold the dial awake | declared at install (D19), revocable on the dial; clamped by `idle_dim`, auto-revoked when the app is not visible |
| `net` | a bounded HTTP client through the OS, allowlisted hosts, rate-limited | declared at install (D19), revocable on the dial; an app that declared nothing never opens a socket |
| `sd_read` | read inside its own `/sd/apps/<id>/` only | declared at install (D19), revocable on the dial; path built by `orb_sd` validators |
| `ui` | the compositor primitives and an OS-rendered options page | free |
| `themes` | enumerate the card's theme entries and request an install by validated id (D18) — never a path, never bytes; the OS package manager owns the assets partition | declared at install (D19), revocable on the dial; the install itself ends in the D11 reboot |
| `art` | its own bank, plus reserve from the arena | free for its own bank |

There is no `sd_write` (C10): an app that needs to persist uses `config` inside its quota, and a card it cannot write to is the same boundary the theme path already enforces from the other side.

`power` and `net` are the two that answer the owner's config-override requirement. The mechanism is a **request, not a write**: the app calls `orb_power_request(timeout_s, hold)`, and `idle_dim` stays the policy owner, applies the Kconfig and NVS ceiling, and lifts the hold when the app is suspended or the owner turns the dim back on. That keeps `idle_dim.h:64-70`'s ownership rule intact: the Kconfig values are the boot defaults, the owner's choice is the truth, and an app is a third input that can only ask.

Enforcement is a single check per entry in `orb_svc_t`, taken from a per-app
word that is the stored revocations ANDed with the declared set, so an
undeclared cap is unreachable from every direction and a VM tier later cannot
bypass it (D19):

    #define SVC(a, cap)  do { if (!orb_grant_ok((a)->id, CAP_##cap)) \n                                  return ESP_ERR_NOT_ALLOWED; } while (0)

### 4.3 The OS service table apps see

    typedef struct {
      /* time */
      void      (*now)(orb_app_t *, time_t *sec, double *frac, bool *synced);
      const char *(*tz_label)(orb_app_t *);
      /* the OWNER's zone, DST-aware, at any instant (D17, §0.7) — minutes
       * east of UTC. The app converts; the zone stays owner config. */
      esp_err_t (*tz_offset)(orb_app_t *, time_t when, int32_t *offset_min);
      /* power: a request only, idle_dim owns the decision */
      esp_err_t (*power_request)(orb_app_t *, uint32_t timeout_s, bool hold);
      /* config: bounded to this app's declared settings, int32 and string (C9) */
      esp_err_t (*cfg_get)(orb_app_t *, const char *id, int32_t *out);
      esp_err_t (*cfg_set)(orb_app_t *, const char *id, int32_t v);
      esp_err_t (*cfg_get_str)(orb_app_t *, const char *id, char *buf, size_t cap);
      esp_err_t (*cfg_set_str)(orb_app_t *, const char *id, const char *v);
      /* net: OS-owned, allowlisted, rate-limited, off the LVGL task */
      esp_err_t (*http_get)(orb_app_t *, const char *url, orb_buf_t *out);
      /* art and compositor */
      const uint8_t *(*bank)(orb_app_t *);
      int  (*layer_add)(orb_app_t *, const orb_layer_desc_t *);
      void (*layer_set)(orb_app_t *, int h, const orb_layer_desc_t *);
      void (*layer_touch)(orb_app_t *, int h, const lv_area_t *);
      void (*layer_del)(orb_app_t *, int h);
      /* worker: never block the LVGL task, same rule as the menu's orb_menu */
      esp_err_t (*job_post)(orb_app_t *, orb_job_fn, void *arg, size_t arglen);
      /* beat: the only callback stays the iface's tick(); this SETS its rate
       * (D16, §0.6). Under D32 this is the ASK, not the ceiling: the OS picks
       * the rung. period_ms >= the declared floor, or 0 = stop ticking until
       * the next resume. A rate outside the declared set is refused
       * with the number in the reason — the install is the cadence budget. */
      esp_err_t (*set_beat)(orb_app_t *, uint32_t period_ms);
      /* themes: enumerate and request (D18, §0.7). id-keyed through
       * orb_theme_id_ok(), never a path; install = D11 through the OS
       * package manager, ending in the reboot ask. cap: themes. */
      int       (*theme_count)(orb_app_t *);
      esp_err_t (*theme_id)(orb_app_t *, int idx, char *buf, size_t cap);
      bool      (*theme_active)(orb_app_t *, int idx);
      bool      (*theme_changed)(orb_app_t *, int idx);
      const char *(*theme_note)(orb_app_t *, int idx); /* damage/trial reason, or NULL */
      esp_err_t (*theme_install)(orb_app_t *, const char *id);
      /* ui: the shell's list primitives for the app's settings page */
      void (*status)(orb_app_t *, const char *fmt, ...);
    } orb_svc_t;

`orb_time_now()` is an extraction, not new logic: `compose_now()` (`clock_view.c:1711-1769`) already resolves the two time sources, the `CLOCK_EPOCH` baseline, the `orb_net_time_synced()` trust rule and the drift re-anchor. That belongs to the OS, every app needs it, and the clock should read it like any other app.

The OS must also hand out the tick instead of letting each app own one. `tick_timer_cb`, `tick_base_ms`, `bg_rate` and the deadline ladder become one OS scheduler whose rate each app sets at runtime — **ruling D16 (§0.6): the iface's `tick()` stays the only callback (no app function pointer enters the scheduler), the manifest's `period_ms` is the app's fastest beat, and `orb_svc_t.set_beat()` may only slow from it or stop; the OS keeps the fastest active beat, measures each tick against the app's declared budget, and parks an app that overruns, logging it.** The shared beat is the fastest active `set_beat`, so two apps on the glass at once during a swap cost the faster one's cadence until the settle — measured under §6's cadence-collapse guard (`docs/history/fps-budget-findings-2026-10-10.md`) before it ships, because the alternative is two apps asking for 25 fps each reproducing that finding exactly.

---

## 5. What "not running natively" costs

The rule falls out of the measured model:

    flush_ms = 55 fixed + 218 us/row x full-width rows + (185..232 ns/px) x blended px
    (docs/history/fps-budget-findings-2026-10-10.md, single-variable contrasts; the shipped
     kit3 dial sits at 133..138 ms mean flush, or 123.3 ms on the carriage recipe)

**Interpreted decisions are free. Interpreted pixels are fatal.**

| Path | Frequency | Cost of interpretation | Verdict |
|---|---|---|---|
| Compositor pixel blending (`blend_px`, `paint_row_ctx`, `gif_apply_frame`) | per pixel, ~200k/tick | 20-100x the 185 ns/px native price, so a 450-row carriage tick goes from 123 ms to minutes | must stay compiled C, forever |
| Layer job list assembly (`clock_layer_commit`, `comp_add_jobs`, `aux_add_jobs`) | once per commit, `CLK_JOB_MAX` entries | fetch a record and branch: tens of cycles against a 123 ms commit | free. This is where the declarative interpreter belongs |
| Value derivation (`comp_value`, `aux_value_1000`, `hand_angles`) | once per moving element per tick, integer maths | a table lookup plus a switch instead of a switch: single-digit us on ~30 elements | free |
| App logic beyond the vocabulary (fetch, decide, animate a curve) | once per tick | Lua-class VM: a few hundred ns to a few us per op, so 1-10 ms for real work | acceptable **off** the LVGL task, on its own task with a budget and a deadline; fatal if it can delay a commit |
| App logic per frame on the LVGL task | every tick at 15 fps (67 ms) | 1-10 ms is 1.5-15 % of the beat | measure per app; the OS must refuse an app that cannot make its budget |
| App-authored pixel code | — | no sandbox, no bounds, the same 123 ms pipeline, one wild pointer away from a Guru meditation on a device in a sealed case | only via wasm3 (memory-bounded) or a registered native painter in the OS; never raw uploaded machine code |

Runtime footprints against the 1,476,128 B image in a 2 MB slot:

| Runtime | Code size | Fits? |
|---|---|---|
| Lua 5.4 | about 200-260 KB | yes, leaves about 300 KB of headroom |
| QuickJS | about 400-900 KB | yes, but eats most of the headroom |
| wasm3 | about 60-100 KB | yes, and apps stay C, so the existing toolchain survives |
| MicroPython | about 1.5-2 MB + heap | no, not without repartitioning the slots |

Recommendation: build the declarative interpreter and the broker now (no VM cost, no ABI risk, and it covers the clock plus every watch-style app expressible in the vocabulary). ~~Add wasm3 in P7 only when a real app demands logic the vocabulary cannot carry.~~ — **superseded by D20/D3 (§0.9): wasm3 is committed, P7 is required work, and the container's `code` range exists to carry it.** Do not add native code loading: ESP-IDF 5.4 has no user-space loader, so it means hand-rolling PIC plus a manifest verifier plus a crash-recovery story, and the owner's low-risk tolerance does not change what a bad app costs the dial's frame budget.

## 6. Measurement protocol (the answers this plan refuses to guess)

All three ran on the board with the kit3 art that was compiled in when they were
recorded (§10's `lat: kit3 59 pages` boot lines), before any app code existed,
because a change that regresses the shipped dial invalidates everything above it.
The shipped bank is av-kit (18 pages) since `fb15a96`, so re-run all three against
it before citing these numbers as the shipped dial's — the `ORB_ART_LAT_PROBE` bench
in `main/art/art_bank.c:739-741` measures avkit, d10 and kit3 side by side, which is
what keeps the two sets comparable. Only avkit is re-measurable today: the other two
rows take their byte counts from compile-time constants, and the kits behind them
(kit3, the d10 default) left the tree on 2026-10-12, so restoring them from git
history is the first step of any re-run.

### M1 — switch latency and carousel liveness

Instrument `orb_app_activate()` with `esp_timer_get_time()` at entry and after the first commit, plus `display_bench_snapshot()` deltas and `display_bench_phases_us()`.

    app: switch "steam" -> "orbital": build 4 ms, first commit 142 ms
         (mirror 41, hook 88, te 9, dma 4 ms) rows 452 blends 214k

Pass: full activate under 250 ms; a second switch under 60 ms (objects survive, only the model re-pushes); no new watchdog; the boot dial still reads its baked tempo (8 fps on the flagship bank measured in §10, whose art asks for 16 frames @ 125 ms).

### M2 — residency budget: prove two banks map at once

Mechanism A is the default on arithmetic (section 3.1: 125 of 256 pages), and arithmetic is not a boot. Map, read-back-CRC and keep resident **two** flagship banks, then a third, and record the first count that fails plus the free PSRAM at that instant (`heap_caps_get_free_size(MALLOC_CAP_SPIRAM)`).

    art_bank: 2 banks resident = 125 pages of 256, ok; crc verified through the mapping
    art_bank: 3rd bank refused: need 60 more, have 131-free-but-reserved, psram 6.1 MB
    psram: free at that instant, printed next to it, as the M2 arena cap input

Two results, both wanted. The pass line is that both flagships stay resident with their CRCs verified through the mapping and the dial still hits 6-7 fps, which is what makes a no-reboot carousel real. The second is the PSRAM number, which is the arena cap for mechanism B and for C12's eviction headroom. Both become compile-time caps the installer refuses against with a named reason, the way `ORB_THEME_SLOT_CAP` already works.

### M3 — the overflow path: A versus B for a bank with no slot

With A the default inside the flash slots, M3's question narrows to the bank that has no slot — the third flagship, or an app whose art spilled to the arena. Same art, two builds: A re-maps on switch (one full-page commit and a fresh mmap); B copies into the PSRAM arena on the worker at boot. Compare M1's activate cost and the steady-state fps of the two most demanding apps while rotating. B steals PSRAM bandwidth from the flush path and A costs an mmap call per switch; only the board says which bill is cheaper, and the answer is allowed to differ per bank size. `art_bank_bytes()` plus `display_bench_phases_us()` print the difference.

### M5 — the theme flip: install-and-reboot (D11) versus card-resident lazy load

D30 leaves the multi-bundle flip undecided, and only the board can settle it. Two arms,
same bundles on the card. **Arm A (today's rule):** a pick copies the bundle into the
inactive slot, verifies from flash, marks it live, reboots. Cost is the copy plus a boot;
`orb_theme_post_install` already owns the path and D11 ratified the reboot. **Arm B
(lazy):** the bundle stays on the card and activation maps it in place, or arena-copies
it on the worker, with no reboot. Price what B actually costs: card-read throughput over
SD at 20 MHz, a copy of up to 0x3F0000 on the worker against the flush path, and the
`display_commit_row` stall while the LVGL task waits for pixels that are not resident.
`display_bench_phases_us()` and `art_bank_bytes()` print both sides, and M1's activation
cost is the comparison. The card is the suspect: `.clinerules:153` says the bench has no
WiFi radio and the antenna already cost this session its HTTP timeouts at rssi −62.
**The decision is owed before P6 ships the flip UI, and either answer is allowed to be
per-bundle-size.**

**CLOSED 2026-10-15: §20 rules a third arm, not A or B as drafted here — lazy flip into
the PSRAM arena via a default-first route, flash kept as the cross-reboot cache. The
per-bundle-size allowance goes unused: one arena resident covers every bundle ≤ D29's
cap.**

### M4 — the existing bench limits, from `.clinerules`

- The bench has no WiFi radio (`.clinerules:153`), so an install over the browser is proven only by `tools/host_sd_test.py`-style lifts of the shipped functions (`.clinerules:333-345`), and the card path itself only by the measured table at `.clinerules:444-458`. Any claim about a live install of an app must name which of the two it rests on.
- Long work runs detached (`setsid /tmp/foo.sh </dev/null >/dev/null 2>&1 & disown`, poll the log): `idf.py build` after a Kconfig change, serial flash, and any OTA.
- `/tmp/serflash.sh` pointed at `B=.../Projects/gorb-os/build`, the sibling clone, until this session repointed it at `.../gorb-os-2/build` (filed in `docs/theme-naming-todo.md:123` — a file deleted at §13.8, so the checkbox no longer exists; verify the line yourself). Verify that line before the first flash of an app build: a stale `B=` re-flashes the old image and every measurement becomes a lie.
- Read the IP from the serial log, never from memory (`.clinerules:461`).

## 7. Menu system work

The shell's discipline is right and stays: the armed/unarmed two-level gate, the clamping non-wrapping cursor, the one long-press escape, the worker task for anything that can block, and "show the damaged row with its reason".

| # | Change | Why |
|---|---|---|
| 1 | One registered `menu_page_t` table (title, hint, rows, label, select, back target) replaces the four coupled switches in `menu_view.c`: `page_rows`, `row_text`, `activate`, `go_back` — **landed 2026-10-13 as P5.2.** The row shape grew past the sketch: `rows/label/title/hint/act/open/ordinal/enter/leave/back_to/back_cur`, because two pages whose parent list moves need a function where the sketch wanted an int, and the app page needs an entry hook a generic dispatcher cannot fake. The top level is the sketch's dynamic list minus APPS/ABOUT (P5.3), spelled as a `menu_row_t` sub-table the count reads by `sizeof`. `activate()` turned out liftable once the table absorbed the switch arms — the press half the suite could never test now runs, and six new lints read the table's shape. Costs 720 B: `0x17a140` to `0x17a410`; rendered strings, row order and back cursors are what the suite re-pinned unchanged. The bench frame-diff closed the same day: `tools/bench_menu_walk.py` walked `e74d500` and `185af12` on orb-A, 221 cursor records and 49 checks on each side, 0 failed, and the only diff line between the two logs is the boot's own image stamp | they must agree today and nothing enforces it; `go_back` already hardcodes each page by hand (289-303) |
| 2 | Top level becomes dynamic: AP, TZ, DISPLAY, APPS, ABOUT, then one entry per active app that declares options through the `opt_*` hooks | `top_item_t`/`IT_TOP_N` cannot grow without editing the shell; this is B1/B2's rendering side, and the clock app's theme picker becomes one of these entries rather than a hardcoded PG_THEME. **Landed in full 2026-10-13 as P5.3:** APPS and ABOUT joined `s_top` after PERMISSIONS, so every existing `back_cur` literal stayed valid and the dynamic run plus exit shifted down two by arithmetic nobody edited |
| 3 | `job_t` carries a function pointer plus payload instead of `job_kind_t` | an app posts its own blocking work while the shell still owns the task, the queue, `s_busy`, the mutex and the stack high-water log (`menu_view.c:245-249`) |
| 4 | APPS page: catalog of installed apps, states (`on the dial`, `installed`, `failed: <why>`), actions activate / retry / **uninstall** | B4 puts uninstall in this OS page, not in the app; B5's cap of 8 and the slot arithmetic are enforced here, refusal reason on the row; reuses `orb_theme_scan`'s shown-with-reason rule verbatim. **Landed 2026-10-13 as P5.3.** `PG_APPS` lists the registry's installed tier in the plan's words (`on the dial` / `installed` / `failed: <reason>` verbatim from `orb_svc_fault_reason`), with a `N of 8 slots used` row. One press cannot carry three doors, so an app row opens `PG_APPACT`: activate through `orb_app_activate()`, retry through `orb_app_clear_faults()`, uninstall through `orb_app_uninstall()` — the same three entries the /apps page calls, reached from the dial for the first time, and each refusal prints the door's own sentence rather than the menu's paraphrase. Uninstall is the one irreversible row on the dial and takes two presses on the same row; any cursor move clears the arm, and since 2026-10-24 clears the armed prompt with it — the bench caught a detent that dropped the arm and left `press uninstall again to confirm` on the status row, so the cancel is one helper (`unarm_uninstall`) that takes both, and it blanks the line only while that line still carries the arm's own words. `PG_ABOUT` is the inert five-fact list. Costs 2,392 B: `0x17a410` to `0x17ad80`. Suite: 169 checks, 67 mutants all caught |
| 5 | ~~Grant prompt: a two-row confirm when an app asks for a capability, persisted per app id, re-answerable from the app's options page~~ — **replaced by D19 (§0.8) 2026-10-13.** The ladder is app → cap, one press per toggle, no confirm page: the consent was given at install, so the row only ever revokes. What remains of this item is the P4 half — the install confirm that prints the manifest's declared list, which is where the consent is actually given | The ask latch and `PG_CONFIRM` shipped as `da0ecd7` and are removed by D19; the persisted per-app word stays, and an absent word now means as-declared rather than all-off, so a wiped partition cannot silently un-consent an installed app |
| 6 | Position readout on long lists (`3/62`), not only the current-row `*` — **landed 2026-10-13 as P5.4.** One composer, `title_line()`, and the gate is the window's own condition (`rows > ROW_MAX`) rather than a flag a page can forget: a page that draws every row says no digits, a page that scrolls cannot avoid them. Costs 112 B: `0x17ad80` to `0x17adf0`. The denominator is `page_rows()`, so the zone picker reads `/63` and not the `/62` this row sketched — the page has 63 rows, the cursor fits on the back row, and a header that could print `63/62` is the worse answer. Suite: 179 checks, 73 mutants all caught, and `repaint_lint` grew a witness that the armed branch paints the composed header, because a `title_line()` nothing calls would pass every pure check. Bench: re-walked on the committed image (49 checks, 0 failed, 229 cursor records) and the log is byte-identical to P5.3's once the boot stamp is normalized — zero diff lines. It cannot see the digits: the log line carries the bare title by design, and its `row N/M` is the same `s_cur`/`page_rows()` pair the header composes. The bench has no framebuffer readback, so the ink itself is host-pinned | TZ is 62 rows and the picker cannot answer "how far am I from the end" |
| 7 | Fix the debt this touches: `h_sd()`'s 2,300 B JSON buffer whose overflow check runs **after** the loop (`docs/theme-naming-todo.md` 88-102), the 23/24/31 name-cap disagreement app ids will hit identically, and gate `/api/v1/screen` behind `CONFIG_ORB_DEBUG_HTTP` — **all three landed 2026-10-12 as P5.1.** The bound check moved inside the row loop with a `too_big` flag and the tail write guarded, so a long volume label can no longer wrap `sizeof json - off` into a huge `size_t`. `stem` is now `ORB_FILES_MAX_NAME + 1` with two `_Static_assert`s pinning the reader cap plus extension inside the volume's name cap and that against the walk buffer; the sentinel derives the width from the header instead of matching a literal. `/api/v1/screen` sits behind `ORB_DEBUG_HTTP` (`depends on ORB_NET_ENABLE`, `default y`) in the handler and the uri table together, and `sdkconfig.defaults` carries the symbol — a new `default y` does not materialize into an existing `sdkconfig` — and the build proved the gate by presence: `CONFIG_ORB_DEBUG_HTTP 1` in `build/config/sdkconfig.h` and `/api/v1/screen` in the image. The whole closure costs 16 B: `0x17a130` to `0x17a140`. | an `off >= sizeof json` break inside the loop closes a real buffer overrun; `host_tz_test.py` +2 lints +3 mutants and `host_orbapp_scan_test.py`'s header battery (3 mutants) are the witnesses |

## 8. Phases

| Phase | Deliverable | Passes when |
|---|---|---|
| P0 | this file agreed and **agreed 2026-10-11 (§0.1)**; freeze the ABI on paper (`orb_app.h`, `orb_svc.h`, `.orbapp` manifest words, `theme_schema.py`'s vocabulary split OS/app) and name the first registered behaviour kinds (section 9.2 — **closed by ruling D15 (§0.5), 2026-10-12: the OS registers none, "only time"; paper at `docs/history/behaviour-vocabulary.md`**) | the owner signs the vocabulary subset; no code before this line closes — **CLOSED 2026-10-12: D15 signed, the frozen subset is the §4.3 `orb_svc_t` surface alone** |
| P1 | extract `main/gfx/` compositor, delta bank and scheduler out of `clock_view.c`, zero behaviour change; add `orb_art_reserve()`; run M1 and M2 | boot dial byte-identical behaviour, 6-7 fps, `host_comp_math_test.py` and `host_menu_test.py` green, mutations still red — **DONE. Compositor + commit pass + delta bank + frame scheduler all landed and proven identical (`836a0c2`); `orb_art_reserve()` landed; fps bar met at 8 fps on the flagship bank and 15 fps on the aviator stress bank; M1 measured, M2's two numbers taken (§10). `clock_view.c` is down to 1,957 lines of dial policy.** |
| P2 | `orb_app` registry and a dynamic text carousel (C5); clock as app #0, `color_picker` as app #1; `?to=` becomes a slug; the `opt_*` hooks render through the shell (B1/B2); run M3 — **art loader landed 2026-10-11: `art_bank.c` maps and unmaps resident secondary banks behind the page budget, M2 measured (§11); registry, `color_picker` as app #1 and the slug route landed 2026-10-11 (§12); carousel landed 2026-10-11, hardware-verified 2026-10-12 (§12.8), and its settle window replaced by the hand-measured two-window rule 2026-10-12 (§12.9); M1 re-run on hardware (§12.7) — the `opt_*` shell rendering landed and was accepted 2026-10-12 under rulings D11-D13 (§0.3), executed as §13; M3 measured on hardware 2026-10-12 (§14) — **P2 complete** | knob walks both apps **(§12.8: 63-83 ms per activation)**; long-press still homes to the clock (C8) **(§12.8: lands on `clock`, 315 ms)** |
| P3 | broker and grants: `time`, `config` (int/enum/toggle/string), `power` first; on-dial grant prompts (B3); `compose_now`'s anchoring becomes `orb_time_now()`; the dim-timeout request path; the C2 fault counter and boot-into-clock rule — **landed 2026-10-12 as seven commits (`f10b054` broker+gate+config+quota, `b26f1c7` `orb_time_now`+`tz_offset`, `a241463` power request, `3e8ddf2` C2, `d2839ae` status ledger, `bf1272e` D18 themes, `da0ecd7` B3 prompt): `main/app/orb_svc.c/h` beside `tools/host_svc_test.py` (all entries verbatim-compiled and pinned, gates and stubs separately observable); the anchor pair now lives in exactly one file and `clock_view.c` calls it like any app would; grants persist in `orb.grants`, config in per-slot `orb.app<slot>` namespaces under the chosen 2048 B quota (§9.4.4, decided); the D16 beat POLICY (manifest floor, slow-only, stop) ships in the broker — its DELIVERY (the shared tick owning cadence, budget parking) waits for P4's first card app, per D16's own measure-before-shipping rule; the C2 mechanism is a `.noinit` reset record, not a panic hook — IDF 5.4 ships none; the ARM/RUN/disarm protocol bills a live record only when `esp_reset_reason()` blames the code, because the bench's own RTS pulses leave a live record too** | `/api/v1/status` shows per-app grants, call counts and fault count — **landed, ledger `apps[]`**; a denied app degrades visibly — **pinned on host (denial counts, ever-refused mask, `*` mark on the ladder row and in the status ledger; D19 removed the pending latch and the `(ASKED)` badge the earlier flash of this row pinned)**; a faulting app cannot wedge the boot — **pinned on host (two strikes, HOME exempt)**; **bench 2026-10-12, orb-A on `28d9aea`: the dial after the `compose_now` move — booted, `synced true`, epoch advanced across two boots, 15 fps with the usual phase breakdown; the status body measured **1041 B** with three apps on the ledger, inside the 1536 B frame the P3.5 commit reserved (960 B would not have held it); the PERMISSIONS ladder under a real ask — **closed by design under D19 (§0.8), not by the bench: nothing that ships can be asked for, because the declaration at install is the grant. What the bench still owes narrows accordingly — the ladder's rows, strings and toggles are host-pinned and have never been walked on the board under a live owner toggle, and the denial half waits for P4's first card app, which will be the first caller that can be refused at all.** That flash also caught C2's first false accusation: esptool's RTS pulse ends a boot with the reset record live, and the record alone cannot say who ended it, so two flashes marked the OS's own clock FAILED. Fixed in `28d9aea`: the chip's `esp_reset_reason()` decides (PANIC, the watchdog family, lockup, and an unrouted SW bill; UNKNOWN/POWERON/EXT/USB and the supply-side causes do not), an unbilled reset breaks the consecutive chain and heals a mark the chain set from a reset alone, and a fault with a recorded reason keeps its ban. Proven both ways on the board: reason 11 (USB) billed nobody, and a scratch `__builtin_trap` build billed slot 0 every cycle while HOME kept booting.** |
| P4 | the `apps` partition, `/sd/apps` scan, verify-then-header install with reboot (D9), uninstall from the OS APPS page (B4), boot resolve; ~~the three `assets` art slots~~ (retired by D21 (§0.9): no container carries art, so P4b deletes the claim instead of filling a slot); the 8-app cap and slot arithmetic (B5); `net` with an allowlisted client; **and, new under D19 (§0.8): the manifest's `capability bitmask` fills `orb_app_t.caps` at install, the install confirm prints that declared list as the disclosure that carries the consent, and the first card app is the first caller the gate can actually refuse** | the `.clinerules:444-458` install ladder re-run with real apps; refusal reasons reach the dial, not only serial; a power cut mid-install leaves the dial bootable and the app marked failed *(superseded §19.3: it reads ABSENT — D9's ruling, and the mark half is retired)*; **an install that declared nothing shows a `*` on the ladder the first time it calls past its declaration. **Partial, 2026-10-13:** the container is settled and host-pinned — `tools/orbapp.py` is the only sanctioned writer (C11) and `tools/host_orbapp_test.py` holds it with 143 checks and 24 mutants, all caught. That fixes the word map, the caps validation, the identity triple and the disclosure text. **Landed since, 2026-10-12:** the owner approved the §3.2 layout — the `apps` row (`data, 0xD80000, 0x280000`, ending at exactly 16 MB) is in `partitions.csv`, the board's table was pushed once at `0x8000` and reads back byte-identical to the built binary on orb-A, every pre-existing row kept its offset, and the D19 ladder re-ran 34 checks 0 failed on the repartitioned dial. The C reader shipped as `main/app/orb_app_manifest.c` with its sentinel `tools/host_orbapp_reader_test.py` (48 vectors, 7/7 mutants caught): device refusals and writer refusals are now pinned to each other in the same words. **The `/sd/apps` scan shipped the same day as `main/app/orb_app_scan.c` with its sentinel `tools/host_orbapp_scan_test.py` (16 vectors, 7/7 mutants caught): `row_decide()` is lifted verbatim and compiled against the shipping reader, the two card facts with no writer twin (header-block truncation, file short of claimed art) are pinned in both directions including the tolerate-longer and accept-boundary rulings, and the shown-with-reason rule is inherited from `orb_theme_scan` whole. It stopped being inert on 2026-10-13: `orb_app_scan_init()` registers the drop zone on the boot ladder beside `orb_sd_init`, and `orb_net.c` serves `GET /api/v1/apps` (rows streamed, the per-row bound recomputed by the sentinel from the shipped headers) and `GET /apps` (the card listing; the disclosure line is `orbapp_caps_names()`’s answer and nothing else — a second list is one of six caller-side mutants). Sentinel: 16 vectors, 13/13 mutants caught. The board caught what no host vector could: the row array as an internal static cost the httpd task its 8 kB stack (ESP_ERR_HTTPD_TASK on orb-A), so the array now heap_caps_mallocs from PSRAM and the sentinel pins the residency the same way the residency suite pins the art banks.**Landed 2026-10-13 (`aecc258`, `d2174f2`): the install POST with its card button, the boot-time resolve from the slot, and the browser→card upload route — `POST /api/v1/sd/app`, the theme upload's mirror (§15). D19's `orb_svc_grants` loading needed no new code: `orb_svc_init` already masked every stored word against whatever `caps` the table held, so filling `caps` from the header at both upsert sites made the gate card-aware on contact — the bench's installed row reports `declared: []`, and `orb_svc_declared()` answers the header's zero, not a stored word. **Landed 2026-10-13 (P4a): uninstall (B4).** Card rows key on their FLASH slot by construction (`orb_app_t.flash_slot`; the card table places every row at its slot's index and `orb_app_rows()`/`row()` went POSITIONAL — a free slot answers a NULL hole), so uninstalling one app never renumbers another's grant or fault words and no migration exists to get wrong. `POST /api/v1/apps/uninstall` answers synchronously — one 4 KB header sector, no worker needed where the install's multi-second card copy was — and the `/apps` page grew its "On the dial" tier (Uninstall, on-glass warning) streamed on every response path, card or no card. Uninstall is erase-header → `orb_svc_forget_row()` → free the entry: D9 makes the erased slot an absent app at that byte, no reboot, blob bytes stay until the slot's next copy erases them (B5 counts live headers), and the owner's card file is untouched. A fresh install into a REUSED slot wipes its stale owner words; an upgrade of the same slug keeps them (D19). A card row whose behaviour module is already built reuses that screen instead of re-running `init()` (C6 modules are singletons; `color_picker_init` is not idempotent). Sentinel: six new lint rules and six new mutants (16/16 caught), and the svc suite gained the forget-the-row battery. Still open after P4a: the dial's own APPS-page mirror of the door (P5's table-driven menu), a clear-failures door for reviving a failed app, and the bench pass lines below; P4b's art-claim deletion LANDED the same day (`e66c0f0` + `e74d500`, the P4b row); the three `assets` art slots are **withdrawn, not owed** (D21 (§0.9): installs carry no art, `art_size` stays 0 and `art_slot` stays -1 — deleted at P4b), and the D16 beat delivery (§9.5, unblocked the day a card app is walkable). P4a's sentinel claim needs its correction noted here too: the six P4a mutants were authored OUTSIDE the runner's list and never executed — P4b folded them in (install now runs 25, all caught). **Two P4 pass lines stood unbenched; the power-cut half closed 2026-10-15 (§19.3): the cut landed, the app read ABSENT exactly as D9 promises, the dial booted, recovery re-installed in 40 ms — and the pass line's `failed`-mark wording is RETIRED, because D9's write order leaves no row to mark; only C2's counter and `init()` refusal can mark, both still blocked on a second behaviour kind.** The `*`-on-the-ladder line remains unbenched for that same blocker — the C6 picker module makes no `orb_svc` call, so a `caps=0` picker app can never accrue a denial. |
| P4b | the container sheds its art claim for good: `art_size`/`art_req`/`art_crc` stop being read by the installer, `art_req` with no payload inverts from refusal (`orb_app_manifest.c:317`) to a valid D21 declaration, and the gate-2 refusal text changes | no container can offer art to an installer that will not take it; the sentinel pins the inverted gate and the writer drops the field. **Landed 2026-10-13 (`e66c0f0`, fix `e74d500`). The refusal lives once, in the reader: `orbapp_check_header` refuses any container with `art_size` or `art_crc` non-zero ("carries a %u B art payload: no container ships art (D21) — re-package it"), mirrored in the same words in `orbapp.py`; `art_req` survives as D18's request-as-declaration, bounded only by the old slot cap as a mis-count guard, and `art_req>0, art_size==0` is now the ACCEPT vector (the inversion the pass line named). The installer lost gate 2 entirely (gates renumbered), the art CRC loop in `verify_payload`, the `h->art_size` fill into the registry row, the `art_crc` term from the upload dedup tuple, and `APPS_ART_SMALL_MAX` with the art term in `ORB_APP_UPLOAD_MAX` (now geometry + 128 KB slack: the largest legal file cannot carry pixels). Scan's truncation fact moved to the copied prefix (`geom_off+geom_size`) — the art claim can no longer extend it because no file the reader admits has one. Writer: `write_container`/`pack_header` have no art argument, `disclosure()` has no art line — the owner consents to no pixels because there are none. Sentinels: writer 147 checks / 24 mutants, reader 50 vectors / 9 mutants (two new: the D21 gate dropped, the bound doubled), install 25/25, scan 17 vectors / 13 mutants — all caught. The fold also righted two lies the P4a close had told itself: install's six "new" P4a mutants were dead tuples sitting OUTSIDE the `MUTATIONS` list (the count that read 16/16 never ran them — folded in, plus the stride mutant re-anchored to the uninstall site where the first-occurrence `_m` actually hits the install copy), and scan's caps mutant and terminator mutant lost their uniqueness to P4a's second caps emitter and the three shared handler closes — re-anchored, with the word-check and the terminator assert now scoped per-body, both green. Bench: §15 P4b record — the live D21 422 arrived verbatim, and it caught a third thing: both header validators had been returning their refusal from a frame-local buffer, so the door printed garbage where the sentence should be (the `#\x04\x06` the fix commit is named for) — `static char why[160]` in both, pinned by a new lint rule and its own mutant.** |
| P5 | table-driven menu pages, generic worker jobs, the position readout, the 3 debt fixes, **and the `layer_*`/`bank`/`status` broker stubs get bodies** (§1.4 reserved them and `orb_svc.h:115` named P5 as their blocker) — **decomposed 2026-10-12 into five separable commits, and P5.1 is in.** **P5.1 (landed, `df87abc`): the three debt fixes of §7 item 7.** **P5.2 (landed, and benched 2026-10-13): the `menu_page_t` table** replaces `page_rows`/`row_text`/`activate`/`go_back` (§7 item 1; item 2's AP/TZ/DISPLAY/PERMISSIONS/apps/exit half — APPS and ABOUT join as `s_top` entries in P5.3). `host_menu_test.py` was rebuilt around the table: 131 checks including a press block that drives the lifted dispatcher the stub used to fake, 48 mutants all caught, six structural lints over the table's text. The lifted labels/titles/hints are the shipped ones, so identical rendered text is pinned by the suite rather than by eye. **P5.3 (landed 2026-10-13): APPS + ABOUT rows** (§7 items 2 and 4). Three pages — `PG_APPS`, its one-app `PG_APPACT`, and the inert `PG_ABOUT` — reusing `orb_app_uninstall()`/`orb_app_activate()` as a second caller rather than new business logic. Bench: walked on the flashed P5.3 build — 49 checks, 0 failed, and the top page's app row derived as 6 where it had been 4, the two new OS rows accounted for exactly. The re-walk landed afterwards: the P5.4 image carries P5.3's pages and its walk log matched this one, so the pending line is closed. APPS/ABOUT's own rows are host-pinned until the walk grows checks for them. **P5.4 (landed 2026-10-13): the position readout** (§7 item 6). `title_line()` composes the armed header and gates on the window's own `rows > ROW_MAX`, so a page that scrolls counts itself and a page that fits says nothing — no per-page flag to forget. 10 new checks pin the exact text at the boundary in both directions, 6 new mutants, 73 of 73 caught, suite 179 checks. Costs 112 B: `0x17ad80` to `0x17adf0`. Bench: re-walked on the committed image — 49 checks, 0 failed, 229 cursor records, and the log is byte-identical to P5.3's once the boot stamp is normalized. The digits are host-pinned: the cursor log line keeps the bare title so the walk's `row N/M` stays the pair the header composes, and the bench has no framebuffer readback. **P5.5 (landed 2026-10-13): the `layer_*` bodies** (§1.4, shaped by §1.2b). The per-app table lives in `main/gfx/orb_layers.{h,c}` with generation-tagged handles, row-owned PSRAM planes behind an installed allocator hook, and a job builder that keeps table order as paint order; `orb_svc.c` grew the four gated bodies, the suspend/uninstall wipes, and the live/refused ledger pair the status endpoint now prints per row. `gfx_prim_ctx_init()` — the entry `orb_assets.h` had promised since P5b — is real, and it lives in `orb_layers.c` so the suite can drive it (see §1.2b's closing note). `tools/host_orblayers_test.py`: 73 vectors over the shipped table and registry with the shipped bake, 10 source-rewrite mutants all caught, mirror lints pinning the two stubbed compositor maths against `orb_gfx.c`'s text. Firmware builds clean: +2,944 B flash. **Bench-corrected 2026-10-14 (§16): the embedded tables died on the board — 14,720 B of .bss answered `httpd_start: ESP_ERR_HTTPD_TASK` and the config server stopped. `fix(svc)` moved each row's table to a lazy PSRAM calloc (16 x 920 B returned to the heap, +256 B flash), freed at row-forget, kept across suspend, with a per-row refusal word so the ledger counts refusals made before a table exists; 5 new host vectors pin the paths the embedded shape did not have.** No commit-hook caller yet — that is P6, as recorded. Bench state on `fix(svc)`'s image: heap region back to 136 KiB, `config server listening`, boot-to-dial 1.98 s; the status-body read of the `layers` pair awaits the radio fix in §16's checklist. No commit-hook caller yet — that is P6, as recorded. Item 3 needed no P5 work: `orb_jobs_post(fn, arg, arglen)` is already the generic payload carrier, and `menu_view.c` has called it that way since before P5 opened | `host_menu_test.py` rewritten for the table, all mutations red; the compositor primitives reachable through the gate and counted by the ledger |
| P5b | **new (D22/D23):** the asset registry. The frozen class enum (`text`/`sprite`/`hand`/`plate`/`ring`/`bank`/`layer`/`status`) versioned through `abi_min`/`abi_max`; `<slug>/<name>` vs `global/<name>` resolution and its two fixed orders; the manifest's legible asset table; the five **generated** fallback primitives (no shipped pixels, D22); `orb_app_manifest.h/.c` and `tools/orbapp.py` gain the table together | a declared-optional asset resolves global-then-fallback and a declared-required one refuses at install (D26), all on the host; a card app draws a ring and a hand with zero theme bytes present. **D31 names the owner of that second clause:** the app supplies the default content and theme content wins wherever a bundle carries it. P5.5's `layer_*` bodies sit behind this row, because the descriptor's art reference is a registry handle and nothing else is legal |
| P6 | **rewritten (D21/D24/D29):** `.orbtheme` FORMAT 3, the theme as a multi-app bundle. The app-to-slot binding map, the 0x3F0000 budget gate at both bake and install, several bundles listed on the card, the flip-on-orb over them (D30 ruled §20: default-first lazy copy into the PSRAM arena and the ping-pong slot in one fused card pass, progress bar on the glass, no reboot, Arm A kept only as the arena-full fallback), and the retirement of the clock's FORMAT 2 dialect. The compiled-in `clock_assets` pair stays the card-less fallback, and `bake_clock.py` gains the reverse path §0.2 still owes. **Design draft in §22, rewritten in part by D32 (§23): the per-app section carries a legible ELEMENT TABLE, not an opaque blob. R1–R7 are all ruled or consumed (§23.6, §24). P6.1–P6.3 landed: the format and the gate at both doors, the refill with its timing figure, the `staged` word, and the streaming ingest under a parity family (§24.6). P6.4 landed and benched 2026-10-19 (§24.8, §24.9) — the flip door, its worker, the scan's bundle row, and the store half of the page, with M6(1)'s streaming rate (4398 ms at av-kit size) and M6(3)'s bundle-half cut proven on orb-A. **P6.5 CLOSED 2026-10-20: all four owed items are PAID — §25.5(1) the bundle→pair reverse path, §25.5(2) the FORMAT 3 device reader, §25.5(3) the FORMAT 2 retirement (`7c0fd4b`, §27), §25.5(4) `mut_rebake.py`. The FORMAT 2 dialect is out of the firmware reader and writer; the door is FORMAT 3-only. P6 is DONE.** The rate ladder and the picker sit in P8 (§23.5)** | the shipped av-kit source kit re-bakes to a FORMAT 3 bundle that boots, a FORMAT 2 file is refused at the format gate with no fallback reader, and a card-less board still tells the time |
| P6b | **new (D28):** orb-manager's theme and app manager. Bundle editor over the firmware resolver's format, preview rendered from the manifest's asset table at real scale, the budget meter, upload of app files and bundles, and release packaging of the cross-product | an editor-built bundle installs on the first try, and the preview's pixels match the dial's at the same coordinates |
| P7 | **promoted from optional (D20/D3):** the wasm3 tier over the same `orb_svc_t`, the module carried in the container's `code` range, and `wasm_mem_max` gated at install (D27) | a wasm app that traps twice is marked failed and the dial boots to the clock, exactly as C2 already specifies for a faulting compiled app. **P7.1 (container + gate) LANDED 2026-10-21.** `FORMAT` bumped 1→2 (D21 sanctions it: nothing shipped under 1): the header grew `code_off/code_size/code_crc` and `wasm_mem_max` INSIDE the CRC span (D27 gates the bound "in the same shape as caps and period_ms" — a gate word outside `hdr_crc` could be rewritten on the card unseen). The code region rides the sector-aligned payload slot art's withdrawn bytes vacated; `code_off` is derived, not caller-placed, on the theme container's overlap rule. Writer `tools/orbapp.py`, reader `main/app/orb_app_manifest.c` and installer `main/app/orb_app_install.c` move together: install_decide prices the copied prefix to `max(geom_end, code_end)` and refuses a bound past the 128 KB D27 ceiling, and `copy_prefix`/`verify_payload` copy and off-card-CRC the module like the geometry (D27: "a module that cannot fit never writes a byte of flash"). A native app carries a zero code triple and is byte-identical to the pre-P7 shape. Sentinel: writer 186 checks (+8), reader 74 vectors (+6, 28/28 mutants caught incl 6 D27/code), install 17+4 vectors (+3 code, 28/29 mutants caught incl the D27 gate + two device-half lints). **P7.2 (shim + engine) LANDED 2026-10-21:** the wasm3 engine (v28ecb9a, canonical `wasm3/wasm3`, upstream ESP-IDF platform verified) is vendored at `components/wasm3/` (see `PROVENANCE.md`), and `main/app/orb_app_wasm.c/h` is the one compiled iface every code-bearing `.orbapp` resolves through (`ORB_BEHAVIOUR_WASM → &orb_wasm_iface`, one `wasm_slot_t` per flash slot). The pure load gate `orb_wasm_plan()` and the `s_entries` export table are pinned by the new `tools/host_orbapp_wasm_test.py` (10 plan vectors, 6 table rows, 4 device-half load-order lints, 7/7 mutants caught) — the sentinel cannot run the engine, so the m3 call ORDER is linted and the D27 memory ceiling is armed before `m3_LoadModule`, links attach AFTER Load (`m3_bind.c:134` refuses to link an unloaded module; the pre-load bind was a P7.2 ordering bug, caught installing the first real module on the bench 2026-10-21 — the load refused honestly and the row stayed off; the lint now pins the corrected order and a mutant reproduces the old shape), and the PSRAM image copy precedes Parse. **P7.3 (trap→C2) LANDED 2026-10-21 in the same file:** the trap site in `wasm_call` builds its reason (`"wasm trapped in orb_tick"`, inside the broker's 48-byte field), logs it with the slug, and bills `orb_svc_note_fault(s->app, why)` — the broker's own two-strike rule then marks the row, `orb_app_init_all`'s existing C2 gate boots the dial without it (into the clock, C2's home exemption), and the shim releases the engine state at the second strike so a trapping module cannot bill an NVS write per beat. Sentinel: 7 lint rules (three new: the bill at the report, the faulted gate before the release, note_fault present) and 10/10 mutants caught, incl the three lint mutants. **P7.4 (the load seam) LANDED 2026-10-21:** `orb_wasm_load` gained its only callers — `orb_app_install_apply_code()`, a boot rung between the broker and `init_all` that reads each installed wasm-kind row's module back from its slot, CRCs it against the installer's word (a rotted slot is refused exactly as `verify_slot_geom` refuses rotted geometry, and `init_all` then drops the row like any app whose init refuses), loads, and binds. Quarantined code apps never pay their D27 memory. Sentinel: 6 seam lints (CRC guards the load, bind after load, quarantined rows skipped, stale slot released, and the rung ordered between the broker and init in `main.c`), suite now 13 lints and 16/16 mutants caught; full IDF build clean at 1,688,752 B (0x19c2b0, 19% app free). **P7 bench pass 2026-10-21 (orb-B, three clang-built modules):** load, load refusal, boot rung for installed rows, skip for quarantined rows, two-strike C2 billing with the engine released at the second (trap in orb_activate, dial stayed on the clock throughout), and the /apps/clear recovery reboot all verified on the board. The bench caught three shipped-state bugs, each now pinned by a lint plus a reproducing mutant: links attached BEFORE m3_LoadModule (m3_bind.c:134 refuses the unloaded module — the very first load refused), the orb.now sig used the module-dump underscore form (SignatureToFuncType throws return-count-overflow; corrected to v(iii)), and the upload identity tuple ignored the code region, so a code-only re-upload read as unchanged and silently kept the old module (bench workaround: bump serial; fix: the tuple gained code_crc and code_size). Sentinel now 15 lint rules, 19/19 mutants caught. |
| P8 | **new (D32, split ruled 2026-10-15; numbered P8 because P7 is the wasm3 tier):** the OS schedules the repaint. The manifest carries an explicit rate SET (R7) and the app names a runtime ask; the OS picks the highest achievable rung not faster than the ask, else the set's floor, re-picks dynamically under a hysteresis rule, and drives per-element repaints through `layer_touch`'s damage rects. R6's advance mode becomes a compositor behaviour. **Its first commit is D16's beat delivery** — the machinery §0.6 deferred for want of a consumer, which D32 finally supplies. **P8.1 landed (§33); Migration 2 (the clock onto the layer table) lands its first consumer: Commit 4, §39 — the dial's rows, posed by its tick and welded by the scheduler's flush hook, replace the private renderer.** | a two-app board where each stack holds its rung while the other is parked, a measured rung-vs-rows table replacing §10's single 8 fps ceiling, no flicker across a rung boundary over a 60 s sample, and the dial's own hands unaffected while a second app is scheduled |
| Shelve | the three-slot `assets` re-slice, the per-app bank claim, D18's art-banking installer path, `apps/clock/` directory split | void under D20/D21 — do not build these |

## 9. Resolved, and what is still genuinely open

Rulings B1–B5 and C1–C12 are in section 0.1 and are not open questions. What remains is only what the board can answer or what a second app will force:

1. **M2's two numbers. — answered 2026-10-11, §11.** Five banks (the live dial's,
   both installed payloads, two 59-page stress banks — 206 art pages) stayed resident
   with CRCs verified through the mapping while the dial held its 15 fps baseline, and
   free PSRAM at the refusal was 7.9 MB. The plan's pass line held; what stays open is
   the MMU's true refusal point (the probe never reached it — §11's third finding),
   which M3 measures with a second partition. **— answered 2026-10-12, §14.2: the hunt
   mapped all 212 distinct pages the table can offer (assets, www, both app slots) with
   ~99 pages already resident and refused zero times; below flash capacity the allocator
   does not refuse at all, so budget 234 stands as contract, not ceiling.**
2. **The behaviour vocabulary's first cut.** **— answered and signed by the owner 2026-10-12 as ruling D15 (§0.5): none. The OS exposes only time.** `orb_svc_t`'s §4.3 surface is the whole registered ABI — `now(app, sec, frac, synced)` handing the raw `time_t`, `tz_label`, config, the power request, the compositor primitives — and no `CLK_SRC_*` name crosses the broker: apps convert seconds to local time themselves and own any calendar bug. The SOURCES/KINDS/FLAGS/HOSTS/aux enums freeze as the bake-to-app wire interface. The signable paper, its reference-derivation table and findings G1-G5 are `docs/history/behaviour-vocabulary.md`.
3. **Whether the compiled-in fallback is one app or several.** **Answered for every app by D31 (2026-10-13):** the default is each app's own code, so a second flagship adds no baked-in pair and no image growth against the 1,476,128 B figure in section 3.1. Today `assets/clock_assets.h` guarantees a card-less board tells the time (section 1.1) and stays that board's fallback, which is what `use_baked_in()` reports as `from_container == false`. Ruling D10 (§0.2) settled the clock's own default art: the OS ships none, and the clock app's bundled default is the Design-ID-sourced container at `assets/sources/clock-app-default/`, recorded now and wired by P6.
4. **NVS quota per app** against the 24 KB `storage` partition with `string` settings enabled (C9) and 8 apps allowed (B5): the byte budget is a number to be chosen at P3 with the real key shapes in hand, then enforced at install. **— decided at P3, 2026-10-12: 2048 B per app (`ORB_CFG_QUOTA_BYTES`, `orb_svc.h`). The real key shapes came first: NVS's 15-char key limit ruled out slug-keyed anything, so config lives in one namespace per registry slot (`orb.app<slot>`, keys are the setting ids themselves) and the quota is charged on write with refund on overwrite, persisted beside the values at `"_used"`. Worst case 8 x 2 KB plus the OS namespaces' ~1 KB fits the partition's 6 sectors with NVS's sector-granularity waste absorbed. P4's installer enforces it at install against the manifest's declared strings, and refuses the package, not the write.**
5. **The D16 beat delivery, owed to P4's first card app.** The broker ships the beat POLICY today (`set_beat` may only slow from the manifest's `period_ms`, or stop; the floor is `orb_app_t.period_ms`), but the cadence DELIVERY is still the P1 scheduler driven by the clock's policy struct — one app, one tick. The shared-beat change (the OS scheduler taking the fastest active `set_beat`, measuring every tick against its declared budget and parking overrunners) lands when there is a second app to police, measured under the §6 cadence-collapse guard before it ships, exactly as ruling D16 (§0.6) itself demands. Until then the compiled-in clock keeps its ladder and no app can move the shared beat, which is the safe direction: the policy already refuses a fast ask that the delivery would not honour. **— still owed. P4a removed the walkability blocker: an installed card app is walkable and policed. What remains is a second BEAT — the bench `hsb_color` declares `period_ms 0`, so the shared-beat delivery waits for an installed app with a declared tick.**
6. **The theme-class promotion procedure (D23).** A class enters the frozen enum by PR, and `abi_min`/`abi_max` carry the version, but the review bar is unwritten. Open until a second app actually asks to share a class: who decides a use case is legitimate, and what a rejected class costs the requester.
7. **Which compiled renderers generalize (D22's real list).** §1.1 already puts the compositor, the delta bank and the layer commit on the OS side, and `orb_gfx.h` already exposes `gfx_trigo_sin`, `gfx_rot_sin_cos`, `gfx_fill_sprite_dsc`. What stays clock policy is the derivation side: `comp_value`, `hand_angles`, the tourbillon, strip composition. The open work is P5b's enum naming pass over that line, not a fight over whether the line exists. **— done at P5b, 2026-10-13, as §1.2a.** The line exists and holds; four functions move to `main/gfx/` (`aux_angle_10`, `comp_frame_index`, `tourb_chords`, `tourb_stamp_pose`) because each is a class *selector* the wire already fixes, and everything else named stays app policy. The pass also corrected two stale symbols the §1.1/§1.2 rows cited: `clock_layer_commit` is at 982-1051, not 1636-1700, and `s_row_snap`/`paint_layer` no longer exist (§10 records the P1 renames).
8. **The asset-ownership record for self-deletion.** D21 removes app-carried art, so "an app deletes its own themes" needs a persisted answer to which bundle an app installed, and `orb.app<slot>` has room for it. Deferred with the deletion ruling (prior round's item 5), and it does not block P4a, P5 or P5b.

---

## 10. P1 result — what landed 2026-10-11

**Landed.** `main/gfx/orb_gfx.h` (165 lines) and `main/gfx/orb_gfx.c` (568) are the OS
compositor, carved out of `clock_view.c`, which fell from 2,974 to 2,441 lines. gfx owns the
rotation and blend maths (`gfx_trigo_sin`, `gfx_rot_sin_cos`, the private `blend_px`/`mix_16_16`,
`gfx_paint_ctx_t`, `gfx_paint_ctx_init`, `gfx_paint_row_ctx`), the swept-box geometry
(`gfx_swept_box`, `gfx_swept_rect_box`, `gfx_area_union`, and `SWEPT_PAD` — which the header now
owns, because the tourbillon's orbit chords must pad by the same value the compositor's box
carries), the sprite-record helpers, the row mark set (`gfx_mark_rows` plus a `gfx_rows_t` read
view), the staging band, and the whole commit pass: `gfx_commit()` restores each marked row from
the canvas, paints the job list, byte-compares against the mirror, and DMAs only what came out
different. `clock_view.c` keeps the policy — which layers exist, at what angles, in what order,
plus the complication and sub-dial job lists — and ends `clock_layer_commit()` with one call into
gfx. That call is the whole app-side surface today.

`blend_px`/`mix_16_16` stayed file-static inside gfx on purpose: they are the measured
185-232 ns/px loop, and keeping `gfx_commit()` in the same TU preserves the inlining they had
when the hook lived in the clock. `gfx_blend_px` exists only so the DISPLAY_BENCH synthetic ink
can still reach the paint window, now through `gfx_set_band_hook()` instead of a call from the
hook that moved.

`art_bank` gained the residency accounting P1 promised: `orb_art_reserve()` (accounts, never
maps — mapping secondary banks is P2's job), `art_bank_pages_for()`, `art_bank_mmu_pages()`,
`orb_art_resident_count()` and `orb_art_reserved_bytes()`. A request that is not a multiple of
the 64 KB MMU page is refused, since a ragged span wastes a page at each end of the mapping.
`/api/v1/status` answers `art_pages` and `art_banks` beside the existing `art_ready`/`art_bytes`,
and the boot line now prints the page cost — measured on the bench:
`bank "assets" @0x830000, 1978973 B mapped of 8388608 B (theme blob 1978973 B), 31 MMU pages`.
Section 3.3's page arithmetic is now a number the board printed, not one the plan asserted. Free
PSRAM was already reported as `heap_psram`, so it was not duplicated under a second name.

**Landed same day, second commit (`836a0c2`).** `main/gfx/orb_sched.h` (149 lines) and
`main/gfx/orb_sched.c` (589) are the delta bank and the frame scheduler, carved out of
`clock_view.c`, which fell from 2,441 to 1,957 lines. The bank owns the GIF-mode PSRAM canvas
(`s_canvas`, `s_canvas_dsc`), the classic plate-frame bank (`s_bg_dsc`, `build_bg_dscs`,
`bg_frame_now`, `show_plate_frame`), the frame cycling and the push (`gif_apply_frame`), and the
three pacing predicates (`gif_mode`, `gif_tick_ms`, `bg_live`); the scheduler owns the `lv_timer`
with its deadline ladder (`tick_timer_cb`), `tick_base_ms`, `bg_rate`, the commit nudge
(`request_commit`), `l4_active`, and the per-second throughput report (`report_fps_if_due`).
`gfx_commit()` already took the canvas as a parameter, so the bank moved without touching the
paint path again.

The seam is `orb_sched_policy_t`, installed at `orb_sched_start()`: the tick calls the app's
`compose_now()`+`tourbillon_advance()` pair through `.tick`, and the L4 full-box re-mark and the
bench plan through `.mark_all`/`.bench`. This TU includes no clock header, so the dependency
stays app → gfx and never inverts — the same shape as `gfx_set_band_hook()`. Three things stayed
in the app deliberately. `s_bt_ctr/sec/frac` stayed with `hand_angles()`, its only reader: the
plan's original P1 line listed `hand_beat_ticks` under the scheduler, but the code graph shows
the tick never touches it — it is sampled where the angles are made, so moving it would have
meant inventing an accessor for one caller. `mark_all_layers()` stayed because it walks the
app's own layer and shadow arrays. `l4_active()`'s eleven mark-site callers are policy-side; the
predicate itself moved and is exported.

**Zero-behaviour-change proof, mechanical.** `tools/gfx_parity_test.py` lifts each moved
function out of the pre-extraction `clock_view.c` (the paint path pinned at `786efcd`, the last
revision whose clock still held it whole; the bank and the tick pinned at `3116942`, two
revisions later, because `orb_gfx.c`'s own move had already rewritten `request_commit` and the
fps report's per-role loop — comparing those against `786efcd` would read someone else's change
as this one's) and out of `orb_gfx.c` / `orb_sched.c`, canonicalises the renames, the row-state
consolidation and the policy callbacks, and compares token streams. 13 paint routines and 14
bank/tick routines, all identical. It fails on anything but the accepted delta, and it was
checked to fail four ways: shifting one bit in `gfx_rot_sin_cos` (`>> 5` to `>> 4`) returns rc 1
naming the function, and so does `s_gif_due += d;` becoming `s_gif_due = d;`, the deadline
ladder's `- 8` becoming `- 9`, and the `gif_tick_ms()` floor's `d < 20` becoming `d < 21`. The
last three are pure scheduler, invisible to any dial-pixel test.
Of the 28 comparisons, 26 are identical, including the entire commit band loop. The two that
differ are `gfx_fill_sprite_dsc` and `gfx_paint_ctx_init`, and both differ only by the injected
`const uint8_t *base` parameter: the bank base is threaded in per call so gfx never learns about
art_bank. That is the intended delta and the only one.

**Verified on the bench, not just on the host.** The aviator 15 fps bank was the stress case,
since it is the only theme whose tick is over-subscribed. Pre- and post-extraction builds were
flashed back to back over the same serial link, same theme, same 62 s capture: fps median 15
both, p10 12 both, mean 14.41 vs 14.33; flush median 60 ms and p90 77 ms both; px/s median
1,212,532 vs 1,231,172; chunks/s median 167 vs 165. The boot dial prints the identical lines:
`bg gif delta bank: 15 frames @ 67 ms (14.9 fps), tick 67 ms` and `composite: baked static
matte`. All eight host suites are green (`gfx_parity`, `host_tz`, `host_sd`, `host_comp_math`
at 5933 vectors, `host_bake_comp`, `host_idle_dim`, `host_knob`, `host_menu`), and the app builds
clean under `-Werror`.

**Gates.** `idf.py build` clean, zero warnings under `-Wall -Wextra -Werror=all`.
`host_comp_math_test.py` green at 5,933 vectors with all 14 mutants caught; `host_menu_test.py`
green with its 3 mutations caught. Both suites lift complication and sub-dial maths — app code
that did not move — so the extraction left the benches' lift anchors alone, which is what the
context note about `host_comp_math_test.py` breaking at P6 will have to revisit.

**On the bench.** Flashed app-only to ota_0 through `/tmp/serflash.sh` (EXIT=0), boot log captured
over an RTS reset with `/tmp/p1/cap.py`. Clean: no `E (`, no Guru, no abort. The dial runs the L4
path — `hook 435 (rest 23 paint 390 cmp 17) ms/s` and `blend/s by layer: hr 16054/31 min 17468/220
sec 4105/8 ... glass 198085/246` — so the moved code is doing the real compositing and the
per-role counters cross the TU boundary correctly.

**fps: the bar is met, measured on a flagship bank 2026-10-11.** An earlier version of this
section declined the claim because the bench held only the `skeleton` theme
(`8 frames @ 250 ms (4.0 fps)`, which it held exactly). The owner has since loaded
`perpetual-calendar`, and the same build now reads:

    art_bank: bank "assets" @0x430000, 2503747 B mapped of 8388608 B (theme blob 2503747 B), 39 MMU pages
    orb_theme: theme "perpetual-calendar" from slot-A, 2503747 B of pixels
    clock: 3 hand(s), shadow on(0,0), sweep on(sweep, every tick), bg gif delta bank: 16 frames @ 125 ms (8.0 fps)

Steady state over 13 one-second samples past the warm-up: **8 fps** (min 8, peak 9 — it
reaches the tempo the art asks for, so the plan's 6-7 fps bar is exceeded, not just met),
947,844 px/s, flush avg 78 ms of the 125 ms tick — 62% spent, 38% of the tick unspent.
The breakdown says where the remaining budget goes, and it is not the bus: of the
compositor's 467 ms/s, `paint` is 415 (89%), `cmp` 19, `rest` 25, while DMA is 108 ms/s
(13.5 ms per flush) and TE 61 ms/s (7.6 ms). Row-major paid for itself, and the next
percent of frames is in the blend loop, not in the SPI path. Per layer: `glass` 440,334 px/s
at 146 ns/px and `dial` 424,250 at 114 ns/px are the two costs; the three hands together are
133,000.

**M1: measured — 2026-10-11, three clock-to-menu-to-clock round trips.** Taken over
`GET /api/v1/screen?to=…` on the connected bench (`sta ip 192.168.2.32`, rssi -56). An
earlier note here said the route was unreachable because "the bench has no radio"; that
misread `.clinerules:136-166`, which says the *host* has no radio and so cannot play the
phone joining the AP. The orb's own station joins the LAN and its routes answer curl, and
`.clinerules:161` lists exactly that. A switch between two already-resident views costs:

| theme / direction | synchronous | request to glass | the commit it provoked |
|---|---|---|---|
| skeleton, clock -> menu | 0 ms | 75, 75, 91 ms | 1, avg 68-80 ms |
| skeleton, menu -> clock | 0-1 ms | 256, 262, 266, 273 ms | 1, avg 239-255 ms |
| perpetual-calendar, boot -> clock | 1 ms | 464 ms | 1, avg 446 ms |

No reboot is involved in either direction, so D5's rule ("no reboot to rotate between
resident apps") is satisfied by the only switch the firmware has today. Two things the
numbers say, which the first version of the probe hid by sampling its counters inside the
switch (a 1 ms window at a 250 ms tempo holds no commit, so it printed `frames 0` and
printed display's all-time flush maximum as if the switch had caused it):

1. **The app's half is free.** 0-1 ms for the pointer swap plus the widget rebuild. An
   app host can spend the whole budget on locating a view and none on drawing it.
2. **The asymmetry is the compositor's, and it is a full-damage commit.** Entering the
   clock repaints every marked row (~250 ms), while the menu's first commit is ~70 ms.
   The steady-state commit at this theme's 250 ms tick costs 74-84 ms, so the switch
   costs ~3x a normal tick of the same compositor work: event-only row marking keeps
   steady frames small, and a switch loses that advantage because nothing has a valid
   delta bank yet. The flagship row scales that effect with the art — a cold first commit
   is 446 ms at 8 fps against 256 ms at 4 — so M3's two-app rotation must be judged against
   the ~273 ms figure at 4 fps and the ~450 ms one at 8, and P2's bank swap must not add to
   either. Warming a delta bank instead of discarding it is the lever.

**M2: the two numbers are measured; the residency test itself is P2's.** With the flagship
resident and the dial running its own 8 fps tempo, `/api/v1/status` reads
`heap_psram 7,471,404` free and `heap_internal 26,111` (largest block 9,216). So the
mechanism-B arena cap and C12's eviction headroom have a real budget to be cut against
instead of an estimate. The page arithmetic is now checkable against a measured bank rather
than a guessed one: at 64 KB per page, this 2,503,747 B bank is 39 pages, so two flagships
cost 78 of the **234 pages art actually gets** — 256 less the 22 the image's own `.text`
(17) and `.rodata`/`.appdesc` (5) occupy, per `idf.py size`. §3.1's original "125 of 256"
understated the fixed cost by 17 pages by counting `.rodata` alone; corrected there, and the
conclusion (A is not what caps us) holds with more room than claimed. Where the cap bites is
the slot, not the theme: two *maximum* 8 MB banks cost 128+128+22 = 278 of 256, so
`orb_art_reserve()` refuses on the running total — implemented and its decisions replayed.
Whether two mapped banks *actually* hold 8 fps under animation is still unmeasured: the
loader cannot map a second bank until P2, and no number is claimed for it here. That the
page figures above are size-report arithmetic rather than a reading of the live MMU table is
exactly what M2 has to confirm.

---

## 11. P2's art loader, and the M2 residency result — 2026-10-11

**Landed.** `art_bank.c` is no longer single-bank. The static mapping is joined by a
resident table — `art_bank_map_extra(offset, bytes, &slot)`, `art_bank_extra_ptr/bytes`,
`art_bank_extra_count`, `art_bank_unmap_extra` — capped at `ART_BANK_EXTRA_MAX` = 8
(one bank per installed app, ruling B5; the page budget, not the table, is what
runs out for flagship art). A re-request of a live offset returns or grows that entry
rather than billing a second region — same-app-asking-again, not a second copy. The
reservations are a per-bank table now, and a map of the same page-rounded size
consumes its booking, so reserve-then-map charges the window once;
`art_bank_mmu_pages()` sums each live map and each outstanding booking separately,
because each is its own virtual region. The primary's contract is untouched: still
`art_bank_init()`, still never unmapped, so every cached LVGL descriptor in
`clock_view.c` keeps working and the dial's boot path is byte-identical to P1's.
An app hands its bank to the compositor through the seam P1 already cut: whatever
pointer the app passes to `orb_bg_init()` is just `art_bank_extra_ptr(slot)` instead
of `blob()`, and gfx still never learns `art_bank.h` exists. `/api/v1/status` needed
no change — its `art_pages`/`art_banks`/`art_refusals` read the same accessors, and
they now describe a real multi-bank window.

**M2: measured on the bench, probe compiled out afterwards.**
`ORB_ART_M2_PROBE` (art_bank.h, the `DISPLAY_BENCH` one-line switch) maps the primary
plus the two installed payloads still on flash — slot A's perpetual-calendar at
0x10000 (2,503,747 B, 39 pages) and slot B's at 0x410000 (1,978,973 B, 31 pages) —
books both sizes through `orb_art_reserve()` first to prove the consumption rule,
CRCs every bank through the mapping against chunked `esp_partition_read` ground
truth, then pushes 59-page stress banks until the budget itself refuses. Boot log,
verbatim (`/tmp/p2/boot.txt`, fw `6e91c47-dirty`):

    I (716) art_bank: bank "assets" @0x420000, 1173563 B mapped ... 18 MMU pages
    I (716) art_bank: m2: start — primary 1173563 B (18 pages, resident); budget 234 of 256 pages, image claims 22
    I (717) art_bank: m2: booked A 2555904 B: ESP_OK
    I (717) art_bank: m2: booked B 2031616 B: ESP_OK
    I (1177) art_bank: m2: bank A — 3 banks resident = 110 pages of 256, ok; crc verified through the mapping
    I (1541) art_bank: m2: bank B — 3 banks resident = 110 pages of 256, ok; crc verified through the mapping
    I (2249) art_bank: m2: stress bank — 4 banks resident = 169 pages of 256, ok; crc verified through the mapping
    I (2958) art_bank: m2: stress bank — 5 banks resident = 228 pages of 256, ok; crc verified through the mapping
    E (2958) art_bank: m2: stress bank 3 refused (ESP_ERR_NO_MEM): need 59 more, art holds 206 of 234 budgeted; psram 7.9 MB

Both of the plan's numbers, and both wanted results. (1) Two flagship-sized banks
plus the live dial's own — five banks, 206 art pages — stayed mapped, CRC-verified
through the mapping, and the dial ran at its requested tempo under them: the same
boot's `clock N fps` lines read 15 for nine consecutive seconds and 12-16 after
(60 lines sampled), matching the P1 aviator A/B baseline of median 15, with no
watchdog and no reboot. The no-reboot carousel is real on this board. (2) Free
PSRAM at the refusing instant: 7.9 MB — mechanism B's arena cap and C12's eviction
headroom input, measured before the canvas, `s_fb` and the tile ring claim theirs,
which is the same basis §10's `heap_psram` figure uses and the same caveat applies.
`/api/v1/status` after boot read `art_pages: 206, art_banks: 5, art_refusals: 1` —
the budget's decision, the residency it granted, and the refusal are all visible
from the LAN without the serial cable.

**And one finding the plan did not ask for.** The probe's second loop maps every
distinct 64 KB page of the 8 MB partition, unaccounted, looking for the flash MMU's
own refusal point — and never found one: all 128 requests succeeded, 127 of them to
fresh pointers, one folded (page 0 returned the primary's own base, which is the
mmap layer deduping an identical physical request; it is also why the first version
of this loop, hammering one offset 256 times, "succeeded" without measuring
anything). Together with the 22 pages the image claims and the 206 of art already
resident, the window accepted 356 region-pages' worth of mappings without a single
ESP_ERR_NO_MEM from the allocator itself. Those numbers are region sums and the
spans overlap, so this bounds requests-accepted, not entries-consumed — but it is
already past §3.1's 256-page figure, which is therefore a `soc/mmu.h` region-count
reading, not the capacity this allocator refuses at. It was never the binding limit;
the 8 MB partition was, and still is. `ORB_ART_PAGE_BUDGET` 234 stays as the enforced
contract — it is what the installer's refusal reasons are cut against, and a
conservative budget that refuses early is a bug report, not a liability. The true
refusal point is unmeasured: the partition ran out before the MMU did. M3 should
find it with a second mmap-able region (the www partition is at hand) — that number
decides whether the budget can rise, and it belongs there, not in the loader.

**Verified.** `idf.py build` clean under `-Werror` with the probe at 0 and at 1;
all eight host suites green after the change (the reserve semantics — per-bank
entries, consumption on map — are not host-liftable, so the boot log's page
arithmetic stands as their check: 57 → 88 → 88, no double-billing, across
book+map); shipping-image boot re-captured after the flip-back — no `m2:` lines,
same primary map line, same dial ramp. The aviator swap in `assets/` remains
uncommitted and unrelated, as filed under P1.

**Reclaim latency: measured on the bench, probe compiled out afterwards (2026-10-12, `0623239-dirty`).**
The Step-5 owner question — release an app's `art_bank_map_extra` reservation on
suspend (release) or carry it while parked (carry) — turned on an unmeasured number:
what does the re-claim actually cost? `ORB_ART_LAT_PROBE` (art_bank.h, the same
one-line switch as `ORB_ART_M2_PROBE`) times `art_bank_map_extra()` (the reclaim a
resume runs) and `art_bank_unmap_extra()` (the release a suspend runs) over 31
map/unmap pairs per bank, at page-aligned offsets clear of the primary, fully
unmapped between samples so every timing is a cold re-claim. Boot log, verbatim:

    I (955)  art_bank: lat: start — primary 1855055 B (29 pages, resident); budget 234 of 256 pages; 31 iters/bank
    I (974)  art_bank: lat: kit3    59 pages  3768 KB | RECLAIM map_extra   min    305 median    316 max    403 us  (~5 us/page median)
    I (975)  art_bank: lat: kit3    59 pages  3768 KB | RELEASE unmap_extra min    250 median    265 max    326 us  (mean 266 us)
    I (975)  art_bank: lat: kit3   one switch (reclaim+release pair): ~581 us median
    I (994)  art_bank: lat: d10     41 pages  2588 KB | RECLAIM map_extra   min    302 median    318 max    409 us  (~7 us/page median)
    I (995)  art_bank: lat: d10     41 pages  2588 KB | RELEASE unmap_extra min    249 median    269 max    335 us  (mean 270 us)
    I (995)  art_bank: lat: d10    one switch (reclaim+release pair): ~587 us median
    I (1019) art_bank: lat: avkit   18 pages  1146 KB | RECLAIM map_extra   min    458 median    508 max    555 us  (~28 us/page median)
    I (1019) art_bank: lat: avkit   18 pages  1146 KB | RELEASE unmap_extra min    213 median    241 max    268 us  (mean 237 us)
    I (1020) art_bank: lat: avkit  one switch (reclaim+release pair): ~749 us median
    I (1020) art_bank: lat: done — 1 banks accounted (29 art pages; every lat bank unmapped, primary intact)

The answer to the owner question is unambiguous on the latency axis: **every op is
sub-millisecond** — worst observed single op 555 µs, worst reclaim+release *pair*
(one suspend, one resume) ~749 µs. The cost is dominated by the fixed
cache-invalidate/MMU-walk, not the page count: `esp_partition_mmap` installs the
bank's page-table entries and copies nothing (no CRC in this path), so a 59-page
reclaim (316 µs) is *faster* than an 18-page one (508 µs) — the small bank mapped
last, into a more-churned MMU free-list, and absolute µs tracks allocator state, not
size. Read against §12.7's M1 figures this is noise: an app already activates in
63-87 ms and the dial's own return is 411-476 ms, so the ~0.3 ms the release choice
adds on suspend and ~0.3 ms on resume are ~0.4% of an app-switch and ~0.07% of a
dial-return. **Reclaim latency is not a reason to carry.** The real cost of release
is therefore not µs-on-the-glass; it is the budget-pressure failure mode (§12.4: a
re-claim that returns NULL under pressure paints garbage) and the headroom carry
would consume (§12, the 234-page budget that M2 watched refuse at 206). The
`lat: done` line proves the probe is self-cleaning — every bank it mapped it
unmapped, MMU back to primary-only (29 pages) — and the same boot's `clock 12 fps`
lines after it confirm the dial runs at tempo untouched. `idf.py build` clean under
`-Werror` at the probe both 0 and 1; shipping-image boot re-captured after the
flip-back — no `lat:` lines, same primary map, same dial ramp.

---

## 12. P2's first half — the app registry lands (2026-10-11)

`main/app/orb_app.{h,c}`, ~500 lines of registry plus a 43-check host suite. §1's
three hardcoded couplings are gone: `main.c` builds whatever the table lists, the
router walks the table, and `?to=` resolves through it.

### 12.1 What actually changed

| Was | Now |
|---|---|
| `main.c` called `clock_view_init()`, `color_picker_init()`, `menu_view_init()` in a fixed order | `orb_app_init_all()` walks `s_apps[]` in order; table order IS boot order, so the clock's worker still comes first and the invariant moved into the table instead of being deleted |
| `input_screen_t {MENU, COLOR, CLOCK}` + five switch statements in the router | `orb_app_neighbour()`, `orb_app_current_armed()`, `orb_app_input()`, `orb_app_disarm_all()`, `orb_app_home()` |
| `orb_net.c` tested three literals against an enum | `orb_app_find_slug()`, exact slug before alias |
| long-press hardcoded `INPUT_SCREEN_CLOCK` | `orb_app_home()` reads the `is_home` flag (C8, as §1.4 anticipated) |

An entry whose `init()` fails is dropped from the carousel with its reason
logged; the boot continues. `ESP_ERROR_CHECK` on an app init would turn a broken
app into a bricked device on a board in a sealed case.

The table's three entries: **clock** (`is_home`, primary bank), **color_picker**
(app #1, `alias="hue"`, vector-only), **menu** (`ORB_APP_KIND_SHELL` — OS chrome
that walks in the carousel, not an app). Tagging the shell page rather than
faking it into apphood is what keeps B5's cap and the uninstall page honest:
only `ORB_APP_KIND_APP` rows are uninstallable.

### 12.2 The one deliberate behaviour change

The knob cycle was menu→picker→dial. It is now dial→picker→menu, because the P2
pass line asks for "knob walks both apps (clock → color_picker → clock)".
Everything else — the two-level gate, one step per poll, the direction coming
from `knob_col_step`, long--home — is unchanged, and `tools/host_menu_test.py`
still pins each of those.

`?to=clock|menu|hue` all still work: two are slugs, `hue` is the picker's
registered alias, so `/tmp/p2/cap.sh`, `tools/idle_watch.py` and the bench table
in `.clinerules` did not need editing to keep functioning.

### 12.3 The ABI moved from §1.4's paper list, by three hooks

`activate`/`suspend`/`resume`/`input`/`armed`/`set_armed`/`service`/`opt_*` are
§1.4's, with the same meanings. Three additions, all because these entries are
compiled in rather than shipped on the card:

- **`init`** — §1.4 has `activate` build the widgets, which is right for a VM app
  handed a container. A compiled app's widgets are built by its own `*_init()` on
  the boot ladder, where `main.c` can order the clock's worker task before the
  LVGL task exists. `activate` is therefore the *pre-load* half: claim art,
  restart the tick.
- **`screen`** — §1.4's "activation returns its owning obj", spelled for the tier
  that already has one.
- **`show`** — the post-load model re-push. It cannot fold into `activate`: LVGL
  invalidates on `lv_screen_load()`, and the order that has always run is
  park-outgoing → restart-incoming tick → load → re-push. The picker's chosen
  colour surviving a trip to the dial depends on that order specifically.

Nothing in the scheduler, the arming gate or the residency path reads `init` or
`screen`, so a VM-tier app that never supplies them is still ABI-complete.



### 12.4 The refusal paths, found by writing the test

The registry's art-claim failure paths were where the real bugs were, and the
host suite caught one on first run: a refused activation suspended the outgoing
app and then restored it via `resume`, which the clock did not implement — so
the dial stayed on the glass with its tick parked. A refused switch would have
left a frozen clock, caused by an app that never appeared.

Three refusals now share one `app_restore()`: art claim refused, `activate`
refused, no screen to load. Each re-claims the outgoing bank, restarts what its
`suspend` parked, and returns the code. The re-claim can itself fail (the budget
that refused the incoming bank is the same budget), which is logged as the
emergency it is: an app on the glass with no bank reads `NULL` from
`art_bank_extra_ptr()` and paints the silent garbage the loader's header has
been fencing off since it was written. `activate` returning non-NULL is not
enough; an unimplemented `resume` had to be caught by something other than the
glass.

**The release-vs-carry question (the residual on this step), now closed with a
measured number and a test.** The suspend path releases a banked app's secondary
(`app_art_release`, `orb_app.c`); the alternative was to carry it while parked,
sidestepping the re-claim that can fail above. Measured on the bench (§6,
`ORB_ART_LAT_PROBE`), re-claiming a flagship is ~320 µs and a full suspend+resume
pair ~580-750 µs — sub-millisecond, ~0.4% of an app switch's 63-87 ms, so latency
is not a reason to carry. **Owner ruling 2026-10-12: keep release-on-suspend.** The
parked app holds no MMU pages (so a banked app is never refused because a parked
one is squatting the window), and the cost is the NULL-reclaim branch below, which
is now pinned on the host by `tools/host_app_registry_test.py` — the app left ON the
glass ends with `art_slot == -1` after a switch whose rollback also fails, the
`art_bank_extra_ptr(-1)` garbage paint `art_bank.h` fences off, asserted rather than
only logged. It stays dead code for the shipping path until P4's first banked app
(§12.5), but the registry's handling of it is now covered.

### 12.5 Two findings this step settled

**`art_bank_extra_ptr()` has no shipping consumer yet, and will not get one from
P2.** `color_picker` is vector-only (LVGL draws the whole editor; 327 lines, no
bank), and ruling C5 makes the carousel text-only, so nothing P2 introduces owns
a secondary bank. The dial's own bank is the PRIMARY mapping, taken by
`art_bank_init()` before `display_init()` and never unmapped, because
`clock_view.c`'s descriptors cache raw pointers into it. `orb_app_t.art_bytes`
is therefore zero for all three entries today: the claim/release pairing is
implemented and host-tested, but its first real caller is P4's first banked app,
not the carousel. An earlier reading of this step ("wire the dial's bank
through `art_bank_map_extra`") would have moved a mapping the compositor cannot
survive losing, so it is recorded here as not happening.

**The residency arithmetic has no host suite.** `orb_art_reserve`,
`art_bank_map_extra` and the page-budget checks in `art_bank.c` are exercised on
the bench by the M2 probe's log and nowhere else; no `tools/` file referenced
them before this step. My registry suite drives the *registry's* pairing through
stubs, which is not the same claim. The loader's own arithmetic — page rounding,
the 234-page budget, reservation consumption, refusal counting — is untested on
a host, and `art_bank.c`'s behaviour after a bulk flash is not a rebuildable
fact. Flagged, not fixed here: it belongs with P3/P4, where a second banked app
makes it observable.

### 12.6 What P2 still owes

| Item | Note |
|---|---|
| Text carousel (C5) | **DONE on hardware 2026-10-12 (§12.8), ratified and re-specified by the owner's hand the same day (§12.9)**: a burst inside the settle window costs ONE activation and ONE full-page commit, detents spaced beyond the READ window cost one each, and a press commits a named peek instantly. The single 400 ms window of §12.8 is gone — measured read-pauses (510-1936 ms) made it commit under the reader. Its first real caller of `art_bank_unmap_extra()`/`map_extra()` in the shipping path is still P4 — see 12.5 |
| `opt_*` through the shell (B1/B2) | **Shell rendering DONE and accepted 2026-10-12 (§0.3 D11-D13).** This row's earlier claim — "NULL everywhere; tiles painted by the clock's own view code" — was stale when written: the clock implements all six hooks (`clock_themes.c:184-263`), the shell renders them (`menu_view.c` `PG_TOP`/`PG_APP`, §7 item 2 done, `PG_THEME` gone from the enum, menu list and knob walk share one table order), and `host_menu_test.py` exercises the path. What closed the item were the owner's three follow-up rulings — unconditional install-and-reboot on pick (D11), one-level sub-menus (D12), default-theme slot protection (D13) — which shipped as §13 |
| APPS page (B3/B4) | Needs the manifest and catalog (P4) to have anything to list |
| **M1 re-run** | **DONE on hardware 2026-10-11 (§12.7)**: apps activate in 63-87 ms, second switch flat, zero watchdog, and an md5-matched A/B shows the dial's tempo unchanged at 7 fps median either side. The dial's own return costs 411-476 ms, which is its full-page commit, not the switch |
| **Clock app bundled default (P2 clock theme-options E2E)** | **Owner ruling D10 (§0.2), 2026-10-12; committed-source clause revoked 2026-10-12.** The OS ships no art; the clock app carries its own bundled default, ingested from the SD card. Its source of truth was Design ID `WCD5-W1sic2…`, the compiled `clock_app_default.orbtheme` (a FORMAT 1 file: `read_container` refuses it at its format gate, though its stored header and art CRCs still match when recomputed directly), and the `skeleton_theme.zip` layer kit the ID referred to; those three files sat in `assets/sources/clock-app-default/` and now exist only in git history, verified by the sha256 in §0.2. It is **recorded, not wired**: booting it as the clock's art needs the P4/P6 `.orbapp` container, the `apps`-partition ingest, and a container→`clock_assets.{bin,h}` reverse tool that do not exist yet. Its archived container is FORMAT 1, so no current orb can read it at all. Under FORMAT 2 it would also collide: the name field of that container holds `skeleton`, which is the name of a theme already on orb-A's card, and FORMAT 2 files both under the same `theme_id("skeleton")`, so the device refuses the second one as a duplicate name until the operator sends `?overwrite=1`. The compiled-in `assets/clock_assets.{bin,h}` pair (av-kit, source kit committed at `tests/fixtures/av-kit/`) stays the card-less boot fallback and has never itself rendered on hardware — slot headers validate first |

M1 is captured (§12.7) and the carousel is captured (§12.8), so the registry is
host-proven and hardware-proven, and C5's deferral is hardware-proven. The `opt_*`
item is **accepted** (D11-D13, §0.3; work order §13). What keeps
P2 open is M3.

### 12.7 M1 re-run against the registry — captured 2026-10-11, `8535154`

Kit3 (`3,858,874 B`, `8 frames @ 125 ms`), ota_0, serial flash, wall-powered,
`sta ip 192.168.2.32`, **rssi -73**. Screens driven over `GET /api/v1/screen`,
which is the same `set_screen()` the knob reaches.

| Switch | sync | on glass | commits |
|---|---|---|---|
| → color_picker (first ever) | 0 ms | +76 ms | 1, avg 65 ms |
| → menu | 0 ms | +87 ms | 1, avg 76 ms |
| → color_picker (2nd) | 0 ms | +70 ms | 1, avg 63 ms |
| → color_picker (3rd, via `hue`) | 0 ms | +63 ms | 1, avg 57 ms |
| → clock (return to the dial) | 1 ms | +411 / +476 ms | 1, avg 394-462 ms |

**Verdict against the four pass lines.**

1. **Full activate under 250 ms — passes for an app** (63-87 ms), and the clock's
   return is the one case that does not: 411-476 ms. That number is not switch
   cost. `clock_view_set_bounce(true)` forces a clean repaint, which is one
   full-page commit, and kit3's full commit is 403 ms in `.clinerules`' own
   measurement; §10 measured the same shape at 256-273 ms on the skeleton bank
   and 464 ms on perpetual-calendar. The switch adds roughly 8-70 ms on top of a
   commit the dial was always going to pay. The bar is met by apps and missed by
   the dial's own reveal, for a reason owned by the dial.
2. **Second switch under 60 ms — passes where it means anything.** Sync is 0 ms
   every time, and the to-glass cost is flat across first/second/third entry into
   the picker (76/70/63 ms), which is the proof that objects survive and only the
   model re-pushes. The glass figure cannot go below ~60 ms at all: it is one
   commit of a 466-wide band, and the average commit measured 57-65 ms.
3. **No new watchdog — passes.** Zero `guru`/`abort`/`watchdog`/`stack overflow`
   in both boot captures; clean `boot: Loaded app from partition at offset
   0x20000`.
4. **Boot dial at baked tempo — passes on the only comparison that is valid.**
   The A/B, same bank (md5-identical `aba381f3…`), same rig, same session:

   | image | stamp | one-second samples | fps median | flush avg median |
   |---|---|---|---|---|
   | pre-registry | `24fc3c2` | 44 | 7 | 133 ms |
   | registry | `8535154` | 45 | 7 | 132 ms |

   Zero delta, so the registry costs the dial nothing. The absolute 7 fps sits
   below kit3's documented 8.32 (`1999911`'s table), and the honest reading is
   rig state, not code: rssi is -73 tonight against -56/-61 in those runs, and
   this rig's established rssi sensitivity says the flush cost roughly doubles by
   -84. Named rather than explained away — the number to reproduce after the next
   antenna-side change is 8.32 with rssi above -60.

Also proven on hardware: `?to=color_picker` and the `hue` alias both switch, and
`?to=bogus` answers `{"error":"unknown app","known":[…]}` with a 400 without
echoing the caller's value. The registry costs **2,256 B** of app image
(1,478,240 against 1,475,984 for the same tree one commit earlier).

**Bench caveats worth repeating.** DHCP did not complete on the first retry boot
(no `sta ip` line at all), so the run needs a reachability poll rather than a
fixed sleep. The dial auto-dims at 60 s on this build, so the usable lit window
is t≈12-58 s; every figure above is from that window, and `frames` in each fps
line is a one-second count, not the cumulative total.

---

### 12.8 C5's carousel on hardware — captured 2026-10-12, `71947dd`

The ruling-C5 promise is that a flick costs one full-page commit instead of one
per detent. `host_carousel_test.py` proved it against a synthetic clock and
stubbed leaves; this proves it on the board, driving the shipping build through
`tools/bench/carousel_bench.py`. Detents are fired as separate
`GET /api/v1/screen?turn=+1` requests, which reach the router through
`input_router_inject()` — the same fold the encoder's own detent uses
(`input_router.c:202`) — so from the fold down the path is the shipping one: real
LVGL task, real registry, real display, and the commit count read from the
router's own M1 probe line (`input: switch X -> glass +N ms: N commit(s)`).

Run: orb-A (`44:bd:8d:60:80:88`, ARP-confirmed by the tool's own gate), `fw
71947dd`, slot ota_0, `art_banks 1`, `art_refusals 0`, rssi -56 to -69 across
three passes. The tool reads the two constants under test **from the device's
boot log** (`chip ready (settle 400 ms)`, `router running (poll 10 ms, 3 walkable
app(s))`), so if `ORB_CAROUSEL_SETTLE_MS` changes the control case moves with it
instead of silently testing a window the board does not use. Exit 0, all cases
held.

| Case | Detents | Device-side gap | Activations | Commits | Glass |
|---|---|---|---|---|---|
| coalesce-2 | 2 | 97-206 ms | **1** | **1** | 73-80 ms |
| coalesce-w+1 | 4 | 148-247 ms | **1** | 1 | 74-80 ms |
| wrap-w | 3 (= walkable) | 105-209 ms | **0** | — | — |
| control-2 | 2, spaced beyond window | 635-720 ms | **2** | 1 / 1 | 67-77 ms |
| control-3x600 | 3, spaced beyond window | 726 ms | **3** | 1 / 1 / 1 | 64 / 70 / 294 ms |
| hold-c8 | long-press from `color_picker` | — | lands on **`clock`** | 1 | 315 ms |

The differential is the whole result. Two detents inside the window: one
activation, one commit. The same two detents spaced past the window: two
activations, two commits. Without the control, an infinite window (never
switches) and a zero window (switches every detent, i.e. the pre-carousel
behaviour) would both pass the coalesce row. Five tight detents also cost one
activation, after one mid-burst wrap-cancel.

**Falsification checked, not assumed.** Forcing the control's spacing inside the
window (300 ms) must break the suite, and it did: `control-2 ... acts=1 want 2 |
FAIL`, exit 1. A second guard proved itself unprompted — one pass returned `VOID
(HTTP jitter pushed detents to 446 ms)` rather than claiming a coalesce it had not
tested. That matters because HTTP round-trip at bench rssi is the noise floor: a
requested 25 ms spacing arrives as 92-446 ms apart, so the x-axis is the device's
own `synthetic turn` timestamps and a drifted burst is voided, never passed.

**Bracketing the window.** Coalesced at gaps up to 326 ms observed; split at 510 ms
and above. Both straddle the coded 400 ms, so the constant behaves as written. The
bracket is ~180 ms wide because of the HTTP jitter above, which is why this
**cannot** ratify the number — see the limit below.

**Two findings the pass produced.**

1. **A full-circle flick does nothing, by design.** With three walkable entries
   (`clock → color_picker → menu`), a burst of exactly three names its way back
   onto the entry already on the glass, and `orb_carousel.c:164` cancels rather
   than commit a phantom switch — `wrap-w` prints 0 activations and one
   `cancelled on … — no switch`, and the hops counter resets. The host suite already
   pinned the no-phantom rule; what is new is the ergonomic consequence the table
   makes visible: on a three-app carousel, a three-detent flick returns the user
   exactly where they started. Correct, but worth knowing before a fourth app is
   not in the table.
2. **Switch cost reproduced, dial return still the outlier.** Picker and menu
   activate in 63-83 ms against §12.7's 63-87 ms, so the carousel added nothing to
   the switch. The clock's own return is the expensive one again: 294-315 ms here,
   411-476 ms in §12.7 — the dial's full-page commit, not the switch.

**What this run cannot say, stated by evidence.** Synthetic turns bypass the
encoder: `/api/v1/status` reads `raw 0, det 0, spd10 0, vhits 0, shits 0` after the
31 injected turns of the first pass, while the walk visibly happens. Injection
enters at `input_router_inject()`, downstream of `knob.c`'s valley/bounce logic, so
**the gap distribution of a real hand is not measurable this way**, and the 400 ms
window is therefore still un-ratified against fingers. It is derived from
`KNOB_SETTLE_MS` (30 ms, `knob.c:82`) and the picker's `VEL_IDLE_US` (220 ms), not
measured — `orb_carousel.c:40-47`'s own note, flagged "not owner-ratified" when the
module landed. Ratifying it needs a hand on the knob while the encoder telemetry is
read, which is a two-minute ask rather than an engineering task.

**That two-minute ask was made the same day, and it killed the single window.**
The hand measurement, its verdict, and the two-window replacement that stands in
the shipped code today are §12.9. Nothing in this section's bench record is
withdrawn — every case it lists still passes — but "still un-ratified" in the
paragraph above is now history: the number was ratified, found wrong at human
speed, and replaced.

Health: zero `Guru`/`abort()`/watchdog, zero `no display commit within` (the
parked beat was never leaked — the commit handover and the cancel-unpark both held
across 46 fired detents), and the dial resumed its 10-15 fps baseline after the
run. The device was re-flashed to `71947dd` first: it had come up on
`8eb4bf0-dirty` (branch `main` plus uncommitted edits), which the `serflash.sh`
audit caught as a stamp mismatch before anything was written.

### 12.9 The settle window, measured on a hand — 2026-10-12, ruling A+B

§12.8 closed with one debt: 400 ms was arithmetic, not a feeling. The owner turned
the knob on orb-A while `tools/orb_watch_ser.py` captured the carousel's own
`peek`/`settle`/`cancelled` lines — the timestamps are the device's, so the
numbers below carry no host-side clock — across two passes, with encoder
telemetry confirming a real hand each time (`det -16, spd10 42, shits 0`;
injection would show zeros, §12.8's proof). Logs: `/tmp/hand_flicks_20261012.log`,
`/tmp/hand_flicks_20261012b.log`.

**The measurement.** Pass 1 was free-style: 12 detents, every inter-detent gap
510-1266 ms, every one committed alone — coalescing never once engaged at human
speed, and the feature was a no-op for exactly the use it exists for. Pass 2
split the two regimes deliberately: 3 fast flicks of 3 detents each, and a slow
walk of single detents with a read-and-decide stop at each.

| Regime | Gaps observed (ms) | Against the old single 400 |
|---|---|---|
| Fast flick, detent-to-detent | 33-157 (n=9) | coalesces, 2.5x headroom |
| Slow read-stop, detent-to-detent | 510-1936, median ~1000 (n=24 both passes) | every one committed early, under the reader |
| peek -> commit latency | 400-408, all 19 commits | the timer itself is faithful |

The medians of the two regimes sit 15x apart, and the closest pair (157 vs 510)
still bracket 3x. **No single number can serve both**: any window above the
longest read-pause taxes every clean flick by ~2 s (past the ~1 s
feels-dropped line, and past the host suite's own `<= 800` ceiling); any window
below it dumps the reader onto an entry mid-decision — which is what the hand
experienced at 400. An earlier 800 ms compromise from this thread is withdrawn:
it coalesced the pass-1 gaps only by treating the reader's pauses as bursts, and
still committed early on the 1266-1936 ms tail.

**Owner ruling A+B.** (A) two windows, chosen per detent by the gap that
precedes it; (B) press-to-commit, so nobody waits on a timer they have already
beaten. B turned out to be already shipped — `input_router.c`'s "that one, now"
branch has committed a named peek on press since P2 — but no bench had ever
exercised it; it is now (press-1 below). The owner's same-day follow-up turned
the press from commit into **enter**: rotate to name, press once, and you are
inside the named app — the commit path calls `arm_current()` on the switched
entry, so the HSB editor or menu list opens with the same press (the state a
press on an already-showing screen produces; the dial stays inert because it
has no armed view). The auto-commit at window expiry deliberately does NOT
arm — an expiry that entered would make every settled switch a room the user
cannot turn the knob out of, so the bench asserts the absence of `armed` on
the coalesce/control cases and its presence, name-matched to the activation,
on press-1. Arming happens only when the switch landed: a refused
`set_screen` leaves the old view unarmed, because arming it would arm a
screen the user never named.

**The shipped rule** (`main/app/orb_carousel.c`):

| Constant | Value | Protects against |
|---|---|---|
| `ORB_CAROUSEL_SETTLE_MS` | 400 | in-burst commit delay; floors: encoder 30 ms recovery, picker 220 ms velocity-idle, 2.5x widest flick |
| `ORB_CAROUSEL_BURST_GAP_MS` | 300 | the classifier, cut between the two regimes (157 < 300 < 510), strictly-under comparison |
| `ORB_CAROUSEL_READ_MS` | 2000 | the hold for a detent that landed after a pause — or alone, a pause the shell never saw end; covers the 1936 ms observed max |

A lone first detent is deliberately a read, not a burst: the walk-away case pays
2 s for a switch nobody is waiting on, and the reader who has finished presses.
`cancel()`/`commit()` reset the classification, so the first detent of the next
gesture is a new gesture — pinned by a host case, because a predicate placed
after the pending assignment silently makes every detent look in-burst.

**Tests.** `host_carousel_test.py` gained the two-regime re-arm (fast window
counted from the in-burst detent itself), the read-window walk (1000 ms pause:
not due at 2999, due at 3000, walk continues from the named entry), the exact
`BURST_GAP` boundary direction, the post-cancel new-gesture rule, and bounds
tying all three constants to the measured regimes (`157 < GAP < 510`,
`READ >= 1936`, `READ <= 2500`). All 11 host suites green.

**Bench re-pin and the pass run.** The board now publishes all three windows in
one boot line (`chip ready (settle 400 ms, read 2000 ms, burst gap 300 ms)`),
and the bench takes its case spacing from the device, never from this file. The
control moved beyond the READ window (detents spaced between the two windows
coalesce legitimately now — a control that coalesces is not a control), the
tight-burst VOID re-pinned to the burst gap, the control gained its own VOID
for jitter that failed to clear READ, and `press-1` landed: one detent, a press
0.6 s later, the activation TIMED to prove the press pre-empted the auto-commit
(a count alone cannot tell them apart). 2026-10-12, `6188cd1-dirty`, orb-A,
rssi -58: coalesce-2 `seen 215, 1 act, hops 2, glass 87 ms`; coalesce-w+1
`seen 165, 1 act`; wrap-w `0 acts, 1 cancel`; control-2 `seen 2494, 2 acts,
71/83 ms`; hold-c8 lands clock; press-1 ok. All assertions held. With
rotate-press-enter the same seven pass on `e2926c2-dirty` (rssi -61): press-1
`1 act, armed color_picker`, control-2 `2 acts, no armed line` (the negative
arm pin), coalesce-w+1 `peeks+canc == 4 steps`. The tight-burst VOID earned
its keep in between: one run delivered only 3 of coalesce-w+1's 4 requests —
two HTTP arrivals clustered into one poll lose the extra step to the
one-step-per-poll rule — and was reported VOID, not passed and not failed.

**Precondition fixed on the way: the association wedge.** Three bench boots in
a row went network-dead for minutes at ~7.4 s, recovered only by pulsing EN.
The capture named the mechanism exactly: the self-inflicted reason-3 leave at
boot arms a 5 s retry; the association then reaches `run`; the uncancelled
timer fires `esp_wifi_connect()` into the live-but-unleased station, gets
`ESP_OK`, and destroys the association with no event left to re-arm the ladder
— both old guards (`s_sta_up`, `s_provisioning`) are false in that window by
definition. The fix (`main/net/orb_net.c`): a new `WIFI_EVENT_STA_CONNECTED`
handler cancels a pending retry at the association (not at the lease — the
unleased window is where the wedge lived) and arms a 15 s lease watchdog;
`NET_CMD_CONNECT` grew `s_associated` to its guard via the pure
`connect_attempt_is_moot()`; a stalled association is dropped the honest way
(`lease_watch_should_drop()` + `esp_wifi_disconnect()`) so the existing,
host-tested ladder retries from a real DISCONNECTED. Both predicates are
truth-tabled in `host_tz_test.py` alongside the ladder they complete. The pass
run above completed its own port-open boot with no wedge and no EN pulse.

**Caveats before this is called final.** n=1 person, one device, three walkable
entries — the 510 ms floor of the read regime especially needs a second hand
before sign-off (a fast reader could classify their own pauses as bursts and
get the 400; the press path caps the damage either way). The beat parks for up
to READ_MS after the last detent, so a deliberate slow walk keeps the clock
frozen ~2 s after the final stop; the idle-dim and every knob event bound it as
before. §12.8's ergonomic finding stands under the new windows: a three-detent
flick still wraps and cancels on a three-app table — correct, and now visibly
named three times before it does.

## 13. Work order — closing P2's item 1 under D11/D12/D13 (2026-10-12)

Owner-ratified scope; the rulings are §0.3, the ABI shape is §1.4. Three
deliverables, one or more commits, all before P2's `opt_*` item is called done.
Nothing here opens a question the owner has not already answered; the only
implementation latitude named below is flagged as such.

### 13.1 The defect being fixed (found by the owner's hand, confirmed in code)

`orb_theme.c` keeps two art slots, A at partition offset 0 and B at 0x400000,
each 4 MB (`SLOT_CAP`). `idf.py flash` writes the factory default bank at
offset 0 — inside slot A — and `use_baked_in()` draws the card-less fallback's
pixels from that same region. `target_slot()` protects the default only in the
never-installed state (both-invalid picks B): once slot B holds the first card
install, slot A reads invalid (a raw bank has no slot header), and the
`a->valid ? B : A` line aims the next install at A. The second pick therefore
erases the default and the fallback together; the "both live: replace the
older" branch that would honor the function's own comment never runs. The
pending NVS key makes it worse than one loss: a staged install survives into
whichever boot applies it, and the two ask-rows put the recovery decision on
the glass.

### 13.2 D13 — slots become what the owner said they were

**A is the default's permanent home; B is the only install target; the NVS
key records a choice, not a pending operation.** Concretely:

- `target_slot()` is deleted. `copy_into()` always receives `SLOT_B_HDR`.
  The erase-before-header discipline (the old header stays valid until the
  new one is ready) and the read-back verification stay exactly as they are —
  they are the reason a failed copy costs a row message and not a brick.
- Replace `THEME_NVS_PENDING` ("install this at next boot") with
  `THEME_NVS_LIVE` = `"default" | "card"`: which slot the dial draws. No
  install is ever deferred to boot — if the NVS says `card` but slot B fails
  verification at boot, boot falls back to the default with its damage row
  shown, because B's bytes were verified when written and anything else is
  corruption, not a pending state. The `THEME_MAX_FAILS` ladder and the
  boot-time card-open/copy path in `orb_theme_boot()` are deleted with it:
  the boot path resolves, it never installs from the card again.
- Picking the default is `live=default` + reboot: no card access, no copy.
  The picker must list a **Factory default** row (first row, title from the
  compiled pair, value `on the dial` when live) even when the card holds
  nothing — until D10's `.orbapp` wiring ships, its source is the flashed
  bank at offset 0, not the SD container.
- Pin in `host_tz_test.py` (next to the ladder's existing tables): the
  boot-resolve predicate, live-key x B-valid/B-corrupt x fallback, and
  `install_target() == SLOT_B_HDR` unconditionally.
- The debug HTTP surface must stop offering the old path: `h_theme_stage`
  (`POST /api/v1/sd/load?name=`) calls the same worker entry the picker
  posts, and `/api/v1/sd/unstage` disappears with the pending concept; the
  PWA's "staged … installs at the next reboot / Cancel" banner shows the
  live choice, not a pending one. Keep one code path; the endpoint and the
  knob must not be able to disagree about what a theme change is.

### 13.3 D11 — a pick is an install, an install ends in a reboot

`clock_themes_pick()` stops posting `J_STAGE`: it posts the install job (the
worker task — multi-second SD-to-flash copy, never the LVGL task). The job
runs the existing verify-first ladder (`card_check` → `verify_container` →
identity → `copy_into` → partition read-back → header commit); on success it
sets `live=card` and calls `orb_jobs_reboot_soon("theme <slug>")`. On any
failure it returns the reason to the row's value (the `not loadable`/`why`
rule is unchanged) and the device stays up. There is no second press to
have faith in: the rows "reboot now" and "keep this dial", the `staged`
field, and the `+2` in `clock_opt_count` are deleted — the count is the row
list again, plus the Factory default row from 13.2. While the job runs the
shell's existing busy treatment holds the page (no ghost press; the C8
lesson: a press the firmware swallows is a press the user must be told
about). Reboot timing stays the OS's — `orb_jobs_reboot_soon` is already
the only door, and the delay that lets the last frame reach the panel is
its whole point.

### 13.4 D12 — one level of app-owned nesting, validated by the shell

ABI: add `orb_opt_kind_t (*opt_kind)(orb_app_t *, int idx)` to the iface
(`orb_app.h`; §1.4's paper list is its frozen text: `OPT_ROW`, `OPT_GROUP`,
`OPT_ITEM`). A NULL hook means every row is `OPT_ROW` — the entire pre-D12
ABI, and every existing answer; the registry wrapper defaults it like
`orb_app_opt_label` guards. Contiguous-section convention: an `ITEM` belongs
to the nearest preceding `GROUP`; `GROUP`s are top-level only. The shell
(menu `PG_APP`) hides `ITEM`s while their group is closed, and validates the
shape at entry — a leading `ITEM`, or an `ITEM` with no group, renders as
`ROW` and logs once, because a silently invisible row is the "knob appears
not to work" failure in list form. Inside an open group the cursor clamps
over that group's items only; a press on a `GROUP` opens or closes it (its
value column carries the state: `open`, or `1 of 4` naming the chosen item);
long-press inside an open group closes it and stays on the page — homing to
the dial remains C8's, at the router. `color_picker` passes NULL (flat page
unchanged — the pin that the NULL default is real); the clock's rows become
`ROW "Factory default"`, then one `GROUP "From the card"` whose `ITEM`s are
the scanned themes: the dogfood that proves the feature.
`host_menu_test.py` carries the shape table: group open/close, hidden-row
renumbering across the whole page, cursor clamps on both sides, the two
malformed-shape rows, NULL-hook regression — and the suite's mutation rule
applies: break the validator, at least one test goes red.

### 13.5 What "done" means

Build clean; every host suite green; `carousel_bench.py` green (unrelated to
themes, but the iface literal changes every registered app's table); then
on orb-A, the owner's hand: MENU → the clock's options, enter the theme
sub-menu, pick a card theme — the board installs, reboots itself, and
returns on the new dial with no row ever asking; pick Factory default and it
returns without touching the card. After both trips, the flashed bytes at
slot A's region still hash to `assets/clock_assets.bin` (the D13 invariant
proven on hardware, not asserted). Record the run here as §13.6 and the
§0.3 rows are signed off. If the pick-to-reboot sequence should also ask the
PWA for a confirm, that is a new owner question, not an implementation
choice.

### 13.6 The sign-off run, 2026-10-12, orb-A

**Superseded on the theme routes by §13.8 below.** This run predates FORMAT 2, so the
`?name=` verbs, the `try_slug`/`damage_slug` fields and the `name is missing or not a
theme name` 400 are what the device said that day and are kept as the bench record it
is. A FORMAT 2 orb takes `?id=` with exactly 12 chars of `[0-9a-f]`, reports `try_id` and
`damage_id`, and refuses with `id is missing or not a theme id`. Copy routes from §13.8,
not from here.


Image: the tree these three commits record, stamped `c0a224b-dirty`, audited by
`tools/serflash.sh` (`AUDIT OK: the image's own stamp matches the working tree`)
before the write at `0x20000`. Card: `SD16G SDHC 29.4GB @20000kHz`, four containers:
`skeleton`, `diver`, `perpetual-calendar`, `neon`.

**The owner's walk, MENU → Clock → the card sub-menu → a theme.**
`menu: cursor MENU row 3/4: Clock`, press, then
`menu: cursor Clock row 1/2: From the card  (1 of 4: diver)`. The items are absent from
that page while the group is shut, and the header answers with what is on the wall. Press:
`menu: group row 1 open: From the card`, and the page becomes rows `2/6` to `5/6`, each
label indented, the live one carrying `(on the dial)`. Press again:
`menu: group row 1 closed: From the card`. Both toggles are the shell's, and the app never
heard about either.

**The cursor clamps inside the group.** Five downward detents from the header stop at
`5/6:   neon`, never at the back row. Eight upward detents stop at `2/6:   Skeleton`, never
onto the header. A hold gives `menu: hold closes group row 1: From the card`, and the hold
after it gives `menu: menu idle` plus `input: switch clock`: C8's escape hatch intact for
every screen with nothing to collapse.

**D11, the pick is the confirmation.** A press on `  Skeleton` and nothing else:
`orb_theme: installed "skeleton" into slot-B in 8850 ms — the dial reboots to draw it`,
`jobs: rebooting in 750 ms: theme install`. The board returned on the new dial:
`orb_theme: theme "skeleton" from slot-B (chosen), 1978973 B of pixels`,
`art_bank: bank "assets" @0x830000, 1978973 B mapped`,
`clock: art bank mapped: 1978973 B (theme needs 1978973 B) from slot-B`. No row asked
"reboot now" or "keep this dial" at any point, before or after.

**D13, the default is a choice rather than a file.** `POST /api/v1/sd/default` gives
`jobs: rebooting in 750 ms: theme: the factory default`, and the boot after it says
`orb_theme: slot-B holds "skeleton" but the dial is on the factory default` beside
`art_bank: bank "assets" @0x420000, 1173563 B mapped … from baked-in`. `/api/v1/sd` answers
`live:"default"`, `source:"baked-in"`. The card stayed shut for that trip.

**A refused install says why and changes nothing.** `POST /api/v1/sd/install?name=neon`
carries intact checksums and one complication record with no size. That install left the dial
where it was and answered on its own row: `/api/v1/sd` returned `try_slug:"neon"` with
`try_why:"comp is shown but has no size"`, while `live`, `source` and `active` kept their
previous values and no reboot was asked for. An unknown name logs
`orb_theme: install: no such theme on the card`. A missing or traversal `name` is a 400
before the worker hears about it: `name is missing or not a theme name`. The page confirms
first, on both paths: `if(!confirm('Install '+n+' and …` and
`if(!confirm('Go back to the facto…`.

**The interrupted-install invariant, forced by hand.** `erase_region 0x820000 0x1000` with
`live:"card"` (B's header gone): boot answers
`orb_theme: no installed theme — drawing the baked-in bank` and
`art_bank … @0x420000 … from baked-in`, and the watch still tells the time. No damage record
is set, because an absent slot is not a damaged one. Erasing the pixels beneath a live header
(`erase_region 0x830000 0x40000`) does set one: `source:"baked-in"`, `damage_slug:"diver"`,
`damage_why:"the installed copy did not verify — re-install it"`, `live` still `"card"`. One
press of Install repaired it: `source:"slot-B"`, `active:"skeleton"`, both reason fields empty.

**Slot A, measured rather than asserted.** After two installs, one headerless boot, one
corrupt-pixel boot and five reboots, the 1,173,563 B read from `0x420000` hashes to
`f6e21a315489851461d04930752b50151a826d0a0f20e13f82dc80d389f7d0d6`, byte-identical to
`assets/clock_assets.bin`.

**Endpoints.** `POST /api/v1/sd/load` and `POST /api/v1/sd/unstage` → 404 `Nothing matches
the given URI`. `POST /api/v1/sd/install?name=X` → 200 `{"state":"installing",…,"reboot":"automatic"}`.
`POST /api/v1/sd/default` → 200 `{"state":"default","live":"default","reboot":"automatic"}`.

**Host side.** `idf.py build` clean. `host_sd_test`, `host_tz_test`, `host_menu_test` and
`host_app_registry_test` green, each with its `--mutations` battery reporting zero survivors,
and `carousel_bench.py` reporting all assertions held.

**Two notes for the next person at the bench.** `/api/v1/screen?turn=N` moves exactly one row
per request, and its sign comes from `knob_row_step`, so a scripted walk sends one request per
detent and turns negative to go down the list. The first attempt here pressed `IT_AP` three
times believing it had reached the clock page, and the `menu: cursor …` line is what named the
mistake. The three commits land as menu, theme, net: checked out alone, the theme commit does
not link, because it deletes `orb_theme_stage_load()`, `orb_theme_unstage()` and
`orb_theme_pending_slug()` while the previous commit's page and picker still call them. The API
deletion and its consumers are one atomic change. Squash the three if a buildable `git bisect`
matters more than the three rulings read separately.

§0.3: D11, D12 and D13 signed off against this run.

### 13.7 The dial that would not wake, 2026-10-12, orb-A

**Report.** The owner: the dial no longer wakes from the dimmed state. Intermittent — both wake
sources answered when tested at the bench minutes later.

**Ruled out on the bench, with the log as the witness.** The dim lands: `idle_dim: armed: dim to
20% after 60 s (knob + motion)`, then `co5300_spi: set brightness to 20% (hardware value: 51)` at
61 s of quiet. A knob event that reaches the router restores the glass in 32 ms:
`touch (http): 2 stamps since boot` at 300641 ms, `set brightness to 100% (hardware value: 255)`
at 300680 ms. So the poll timer runs in the dark, the decision is right and the write lands when
the panel is answering. One bench trap cost an hour: the orb's DHCP lease moved to
`192.168.2.32`, and every request to the old `192.168.1.177` hung until its timeout and looked
like a wedged device. Resolve the port and IP through `tools/orb_bind`, never from memory.

**The defect.** `idle_task` committed `s_dimmed = want` *before* asking the panel. The brightness
level is one QSPI write to the CO5300's `0x51`, `apply_level()` returned `void`, and a refused
write only logged. One refusal and the flag says lit while the glass says 20%: no later tick
disagrees with the flag, so the transition is never attempted again, and `per` — chosen from that
same flag — drops to the 1 Hz lit tick, taking the 20 Hz dark accelerometer poll, and the second
wake source, with it. `apply_level` is the file's only brightness writer and `s_dimmed` its only
assignment, which is why this one latch is the whole story inside the module.

**Fix.** `apply_level()` reports whether the panel took the write. The commit goes through
`idle_dim_level_apply_decide(want, dimmed, wrote)` — `want` if it landed, `dimmed` if not — so the
next tick asks again at the rate of the state the panel is actually in: a lost wake retries every
50 ms, a lost dim every second. No new timer, no new task. The dim-only side effects (the `0x51`
stamp the wake log measures from, the motion re-seed and run reset) now happen on a dim that
landed. The failure line is rate-capped once per second the way the touch line is, because a dead
panel is refused at 20 Hz.

**Made measurable.** `/api/v1/status` gains `idle.writes_failed`, the refused writes since boot,
and `tools/idle_watch.py` prints it as `wfail` and names the diagnosis when `dimmed` is stuck true
under a climbing `stamps`. Before this, a dial that woke on the third try and a dial that never
woke produced the same evidence.

**Pins.** `tools/host_idle_dim_test.py` gains 7 commit vectors (both refused directions, both
accepted, both no-ops, and the refused-then-accepted retry — the pair no single call can
distinguish), 4 predicate mutants and 3 mutants of the call site, checked by a lint on
`idle_task`'s own text: the only assignment to `s_dimmed` may be the one that asks the predicate.
Without the lint, `s_dimmed = want;` beside a correct predicate passes every vector and returns the
dark dial. 29 mutants, 0 survivors. All 11 host suites green, `idf.py build` clean, and the
dim-compiled-out variant (`build_vdim`) links.

**On hardware.** Flashed to orb-A (`AUDIT OK`), dim at 61 s, wake to `lit_pct=100%`, a second dim
after it, `wfail=0` throughout — the panel is answering now, so the retry did not have to.

**Limit, stated plainly.** The owner's episode was not reproduced. The CO5300's `0x51` has no
readback, so a write the driver *reports* as taken and the panel never applies stays invisible to
this fix; it covers the refused write, which is the failure the module could turn permanent. The
next report reads `idle.writes_failed` before it reads the glass.

### 13.8 Theme identity FORMAT 2 — outcome, hardware-verified 2026-10-12 (closes `docs/theme-naming-todo.md`)

FORMAT 2 replaces the slug+title pair with one `name` field; the card filename is
`sha256(name)[:12] + ".orbtheme"` and carries no identity of its own. The full design and the
green/blocked inventory live in `docs/history/theme-identity-plan.md`; that file's §7.4 promised this
outcome record before `docs/theme-naming-todo.md` was deleted, and the deletion is in this commit.

**Verified on orb-A at `73a5acf`, over the wire and on the glass.** FORMAT 1 containers refuse at
the format gate with an honest reason string, on the card list and at boot, and the dial degrades
to the baked-in bank instead of drawing garbage. Upload lands the card copy under the header's own
id — the request carries no name. Identical re-send is a no-op; same name with different bytes
answers 409 plus `overwrite:false`, and one deliberate `?overwrite=1` replaces. Install by id
mirrors into slot B, reboots, and boots logging `theme "skeleton" from slot-B (chosen)`; the row's
`changed` hint lights when the card file drifts from the installed mirror. Delete resolves by id
only: `id=skeleton` and uppercase hex are 400s. Worst-case `GET /api/v1/sd` measures 1395 B against
the 6144 B buffer with the list at its eight-entry cap and three 55-byte UTF-8 names.

**One defect fell out of the verification.** bake_clock.py truncated an over-55-byte `--theme-name`
silently — a 55-CHARACTER slice before the id hash and a 55-BYTE slice in orbtheme.py's header
write, disagreeing for multibyte names: the printed card id hashed a different string than the one
the header stored. Both layers now refuse with the byte count, matching the studio page's nameOk
rule, before any file is written. The device reader stays tolerant of a ≤56-byte stored name by
design: its id is the hash of the stored bytes, so any such file is self-consistent.

**Still open.** The node-gated `_selftest` suites (headless-orbtheme, export-test) have never been
executed — no node or Chrome on this machine. `diver`, `perpetual-calendar` and `neon` need their
owner's layer kits to re-bake. The archived `clock_app_default.orbtheme` is no longer committed
(revoked D10 source, §0.2), and was never regeneratable in any case: the kit bake renders
`show=[1,1,0,0,0]` against the archived `[1,1,0,1,0]`, so the original bake flags are unknown.
Restore it from git history against its sha256 rather than re-baking it.



---

## 14. M3 — the overflow bank: re-map (A) vs PSRAM arena (B) — captured 2026-10-12, orb-A

The last open item of P2 (§8's M3, §6's M3 text, §11's handed-over refusal
question). Same art, two builds, one variable: `ORB_ART_MECH_B` at 0 and at 1.
Everything else was held identical — same tree (`d7de71f` + this session's
bench code, stamp `d7de71f-dirty`, audited by `tools/serflash.sh` on every
push), same board (orb-A, `44:bd:8d:60:80:88`, wall-powered, ota_0, rssi −55),
same bench bank, same 31 iterations, same capture (`tools/capf.py`).

**The bank is real kit3, not a size.** The M2/LAT probes bill address ranges;
M3 reads pixels, so it measures on flashed bytes: `/tmp/m3-kit3.bin`,
3,858,874 B, md5 `aba381f34903574babf25320fd83ae22`, crc32_le `0x59801b57`,
baked from the committed `assets/sources/watch-orbital-kit3.zip` (prep_watch_kit
→ bake_clock, kit_check gate green) and written behind the clone's MAC gate.
The first campaign placed it at `assets+0x100000` (flash `0x520000`) on the
strength of an old comment claiming the baked bank ended at `0x11E000`; it
actually ends at `0x11E83B`, so the bench write ate the live bank's last
~122 KB and orb-A ran a corrupt dial (§14.4). The bench home is now slot B's
art, `M3_BANK_OFF = assets+0x410000` (flash `0x830000`) — under an erased,
never-installed slot header and clear of both slots' live bytes. The probe
refuses erased flash, verifies map-vs-read consistency, and now also compares
the whole plane against the flashed file's crc32_le before printing a number;
`/tmp/m3_bankwrite.sh` keeps the write reproducible.

**The probe** (`ORB_ART_M3_PROBE`, ships 0, same family as M2/LAT) prices one
app switch per arm: release → reclaim → first full-page commit (60 blocks of
60×60 through the shipping `gfx_blend_px` at alpha 128, sources striped one
per page band so every one of the bank's 59 pages is touched each pass). The
bench ladder (`DISPLAY_BENCH 1`, `PX 72`, `ALPHA 128` — 255 prices the wrong
op) then runs the dial at tempo reading the same bank through the arm's own
plane, and the per-second `clock N fps | ink px/s` lines are the rotation
steady state. `ORB_ART_MECH_B` is compile-time on purpose: a runtime switch
would be a second residency table the host mirror cannot pin.

### 14.1 The numbers (medians of 31, µs; the two arms' distributions do not overlap)

| | A (re-map) | B (PSRAM arena) |
|---|---|---|
| release (suspend) | 280 | 0 (carrying host) |
| reclaim (resume) | 318 | 1 (covered-entry lookup) |
| first full-page commit | 63,019 | 59,986 |
| **switch total (matched samples)** | **63,067** | **59,473** |
| boot cost (once) | — | **471,117** (arena fill, ≈ 8.2 MB/s) |
| holds | 59 MMU pages | 3,858,874 B PSRAM (free 7,947,908 → 4,081,280) |
| steady rotation | 6 fps med (83 lines), ink 1,555,200 px/s, hook 924 ms/s | 6 fps med (79 lines), ink 1,555,200 px/s, hook 921 ms/s |
| status LAN corroboration | `art_pages 77, art_banks 2` | `art_pages 18, art_banks 2` — the arena bills the window NOTHING |

A's switch reproduced within 0.15% across four boots (63,018/63,021/63,067/63,085).
Read against §12.7: an app switch through a cold re-map costs what an app
switch already cost (M1's 63–87 ms) — the µs-scale MMU op is noise under the
first composite, and the 5% the arena saves on reads (3.0 ms) is inside that
figure's spread. The release-for-free variant of B — an arena app whose
parked bank is NOT carried — costs a 251 µs free plus a **471 ms re-fill**:
for the arena, the carry decision of §6/M-carrier is not optional, it is the
mechanism's survival condition.

**Ruling — ratified by the owner 2026-10-12 as D14 (§0.4).** A stays the
mechanism for the overflow bank too: 3.6 ms of switch and 5% of read cost do
not pay 471 ms of boot and half the PSRAM (3.86 of 7.95 MB free), and steady
rotation is identical at the reporting resolution. B ships dark
(`ORB_ART_MECH_B 0`) as P4's escape hatch — it is the only way a third
flagship can ever boot, its gate (free minus bank minus 2 MB margin, refusal
counted with the byte figure in the log) is measured, and the ABI promise of
§3.3 is now code, host-pinned (`host_art_residency_test.py`: 16 checks, 11
mutations). If B's 3.6 ms is ever wanted badly enough to pay the PSRAM, the
define is one byte (`art_bank.h:98`).

### 14.2 The refusal hunt — §11's third finding, answered

The hunt maps every distinct 64 KB-aligned page of every partition the table
exposes — assets (128), www (20), ota_0 (32), ota_1 (32) — counts distinct
virtual bases against fold-backs (M2's dedup lesson: an overlapping-stride
version of this loop "ran" 1,165 folded requests and measured nothing),
and unmaps everything before the dial starts. **Result: 212 attempts, 211
fresh, 1 folded, zero refusals, 170 KB internal free at the end** — with the
image's 22 pages, the primary's 18 and the bank's 59 already resident, the
allocator accepted ≥ 310 region-pages. The §3.1 "256-page window" is
confirmed a `soc/mmu.h` region-count reading, not the capacity anyone refuses
at; below the size of the flash itself the allocator does not refuse at all.
`ORB_ART_PAGE_BUDGET` 234 therefore stays exactly what §11 called it — an
enforced contract, deliberately conservative, refusing early with a named
reason — and there is no measured ceiling to raise it toward. Two flagships
plus the image cost 142 of it; that is the real constraint's whole shape.

### 14.3 One incident worth a standing rule

The first M3 builds died their network boot: `httpd_start:
ESP_ERR_HTTPD_TASK` at the same millisecond every time — the probe's two 4 KB
flash-staging statics and its hunt arrays had eaten the last contiguous
internal block the httpd task's 8 KB stack needed (this heap's largest block
measures 7,168 B with a healthy boot). Fixed by moving every probe buffer to
PSRAM (`m2_stage_buf`, heap-allocated handle arrays). Standing rule for this
probe family: **boot-probe scratch earns no internal `.bss`** — a bench
instrument must not change what the board does after the instrument finishes,
which is the same reason the probes ship 0 in the first place.

### 14.4 The corrupt-dial incident — a bench fixture is flash content too

The bench bank's first home (`assets+0x100000`) was chosen from the LAT
header's claim that the baked bank ends "near 0x11E000". It ends at `0x11E83B`
— the bake output answers that in one line, and the probe's gate now quotes
it. The bench write therefore replaced the live bank's last 124,987 bytes with
kit3's head, orb-A rendered a corrupt dial, and `art_ready` stayed `true` all
the way through: the ship path verifies header geometry at load and runs no
whole-bank CRC (§11.2's "no CRC runs in the shipping path"), and the probe's
erase/CRC gates compare the mapping against the read path over the same bytes
— both said "consistent" about content nothing had cross-checked against the
baked file. The A/B numbers are unaffected: esptool verified the kit3 hash
after the write, and the probe reads only the bench range, which held genuine
kit3 — every measured byte was a byte of the bank it claims to price.
Recovery: re-flash the committed `assets/clock_assets.bin` at `assets+0`
behind the MAC gate, then read back and compare head and full tail —
byte-exact, `art_refusals 0`, dial restored. Two rules come out of it:
**a bench fixture earns no flash offset without checking the live bank's
exact end in the bake output**, and a probe that measures content gates on the
content's own hash, not just on self-consistency — hence the `crc32_le`
ground-truth gate, the relocated `M3_BANK_OFF`, and the retired-offset lint
pin in `host_art_residency_test.py`.



---

## 15. The install ladder gets its bytes onto the card — P4's upload route, orb-A, 2026-10-13 (`d2174f2`)

The `.clinerules` install ladder had been benched only against a container placed
on the card by hand. `POST /api/v1/sd/app` closes that gap: it is
`h_theme_upload`'s mirror for `.orbapp`, raw body, mandatory `Content-Length`, one
upload under the one card lock, bytes into `/sd/apps/upload.part`, and a
`rename()` to `<slug>.orbapp` only once the container passes the reader's header
ladder. The destination is the header's own slug, never a client string — a
nameable upload would choose what the next walk lists. The payload CRCs stay the
install's D9 job: the card-facing tier reads only the header (`orb_app_scan.c:17`),
and running the payload check from the httpd task needs install.c's internal DMA
buffer, which is the same `.bss` squeeze that costs httpd its 8 kB stack. Sentinel:
16 vectors, **16/16 mutants** caught, the four new ones pinned to rename-before-
validate, the payload check out of the upload tier, the scratch's extension, and a
client-named destination.

**The board found two bugs no host vector could.** Both are the same class as the
`/api/v1/apps` row-array finding two commits earlier, and the plan's standing rule
about hardware holds again: the ladder's ORDER is provable on a host, its BYTES are
not.

1. **`/sd/apps` had never existed.** The mount made `/sd/themes` and nothing else,
   so the scratch `open()` failed `FR_NO_PATH` and every upload answered 500. The
   scan's own comment had reasoned correctly that the walk must not see a `.part`
   file and had registered the directory anyway — registering a reader of a
   directory nobody creates. Fixed by mirroring the theme dir-create at mount, with
   `ORB_SD_APPS_DIR` in `orb_sd.h` beside `ORB_SD_THEMES_DIR` so the two can no
   longer drift apart.
2. **`orb_app_install()` overflowed the worker's stack.** `orb_jobs` runs on a
   hard-measured 4096 B — `orb_jobs.c:65` says a task that needs more "is a crash
   rather than a log line" — and the installer carried `settings[16]` and `sw[]` as
   frame locals, ~1 KB each, on top of `h_store`, `raw`, the verdict's `why[128]`
   and the read/decide/copy chain. Serial said `***ERROR*** A stack overflow in
   task orb_jobs`. This is exactly the bug `boot_resolve()` already documents for
   the 3584 B main task, one function over; the install path had simply never run on
   hardware to find its own copy. Fixed the same way — one PSRAM block for both
   tables, a single `out:` label that closes the fd and frees it on every exit.
   Because no host test can see a stack, `host_orbapp_install_test.py` now pins the
   *shape* instead (lint rule 3c): the install's scratch must come from
   `heap_caps_malloc(MALLOC_CAP_SPIRAM)`, must be freed at the `out:`, and
   `settings[]`/`sw[]` must never reappear as frame locals. The mutant that puts
   them back is caught.

**The run, orb-A, `fw aecc258-dirty`, `hsb_color.orbapp` (4096 B, behaviour_kind 1,
art_size 0, caps 0):** upload → `{"state":"stored","bytes":4096}`; `GET
/api/v1/apps` → listed `ok:true`, `app_id 0x17ba1a0a`, filed under the header's
slug; install → `{"state":"installing"}`; `/api/v1/status` → the row is resident
with `failed:false`. The next boot's serial carries the two lines that make the
milestone: `appinstall: resolved 1 installed app from the "apps" partition` (the
header-last write held, and the table rebuilt from flash with the card irrelevant)
and `app: 3 app(s) built, 3 walkable` (the installed app is resident).

**Uninstall landed at P4a.** `POST /api/v1/apps/uninstall` (B4) erases the slot
header, forgets every owner word through `orb_svc_forget_row()`, and frees the table
entry — no reboot, because D9 already un-made the app at the erase; the `/apps` page's
"On the dial" tier is the handle. The D16 beat delivery's precondition, "a second app
to police", is met from this commit: an installed card row is walkable and schedulable.
What it still lacks is a second BEAT — the bench `hsb_color` declares `period_ms 0`,
so the shared-beat delivery waits for an installed app that asks for a tick.

**The P4a bench, orb-A, `fw 36f21a4`, rssi -62 (marginal: two HTTP timeouts mid-run,
none lost a state transition — every refusal was re-probed before the ladder moved).**
The full lifecycle ran with the card file untouched in `/sd/apps` throughout. A cold
boot carries `app: hsb_color: reuses its behaviour module's built screen — walkable`
and `4 walkable` — the C6 iface-reuse guard proven on silicon.
Uninstall → `{"state":"uninstalled"}`, the ledger drops to three rows, `installed:[]`
streams, and no reboot follows; the next cold boot reads `resolved 0 installed apps`
and `3 walkable` — the single-sector erase made the slot absent exactly as D9 promises.
Reinstall from the same card file lands the row back in slot 0 with no owner word
carried over: `orb_svc_forget_row` erased them and the fresh install refused to
resurrect anything through flash residue. The bench
also caught one stale string no host vector could: `h_screen`'s 400 body still listed
`["clock","color_picker","hue","menu"]` by hand while the registry had grown a card
slug the same endpoint happily resolves — fixed in the same commit to stream slugs and
aliases from the table (the array was also malformed JSON: a stray quote made `known`
a string, not a list).

**The P4b bench, orb-A, `fw e74d500`, rssi -62 (the radio kept its P4a temperament:
the decisive POST landed in the first live window; GETs stalled after it and the card
followed them down).** Three containers, all made by the post-P4b writer: the bench
`hsb_color.orbapp` (4096 B, behaviour_kind 1, `art_req 65536`, `art_size 0` — the
declaration on hardware for the first time), a FORGED `art_carrier.orbapp` (the same
bytes with the art words patched back to 4096 and the header CRC re-summed — the
writer refuses to emit it, which is the pass line, so a stranger's pre-D21 card is
exactly what this vector is), and the pre-existing hsb_color on the card. Upload of
the art-carrier answered 422 with the reader's sentence VERBATIM in `detail`:
`carries a 4096 B art payload: no container ships art (D21) — re-package it`, and
nothing was filed. The first attempt at that sentence arrived as `#\x04\x06` — both
header validators returned their refusal from a frame-local buffer, and the door
printed the corpse of a stack frame after close() and the unlock had reused it. P4b
is the first phase with a real reason to print, so P4b found it: `static char
why[160]` in both validators (`e74d500`), pinned by lint 10b and a mutant that puts
the frame-local back. The declaration upload landed (`overwrote the previous one` on
serial), and the cold boot re-resolved it: `resolved 1 installed app from the "apps"
partition`, `3 app(s) built, 3 walkable` (installed, off, as promised) — the inverted
gate holds from header to registry on silicon. The run then lost the card:
`sdmmc_write_blocks failed (0x101)` mid-ladder and the next boot `no usable card on
/sd (tried 20000/10/4 kHz)` — the same internal-DMA squeeze this project keeps
billing (the mount retry's `esp_dma_capable_malloc(125): Not enough heap memory`
under the marginal radio's buffers), not a P4b byte (P4b REMOVED code paths from the
card). Owed to the next healthy window, neither one P4b's pass line: the re-send of
unchanged bytes for the dedup tuple WITHOUT the art term, and the `/api/v1/apps`
listing read of the declared row (the scan refuses nothing here — the row is legal).


---

## 16. P5.5's first flash catches the embedded tables; M5 blocked at the card and the radio — orb-A, 2026-10-14

The session's mandate was two items in one bench visit: put P5.5 (`b1acae1`) on
orb-A and read the status ledger, and run M5's two arms so D30 can be settled.
The first half produced a real finding and its fix. The second half could not be
run at all, and the reason is recorded rather than worked around.

**The state before the flash was not the state the plan assumed.** The board ran
`20c7a38` (P5.4) — P4b, P5b and P5.5 had never been benched. The boot was already
sick on the bench's own terms: `esp-aes: Failed to allocate memory` during the first
WPA3-SAE attempt, one `auth-fail (reason 202)` retry, and — caught only by the
patient curl — HTTP answers the *headers* of every route and never the *body*
(`code=200 size=0` at 8 s, then at 20 s, on `/api/v1/status`, `/api/v1/sd`, and
`/`). The dial itself was fine at 15 fps. §15's tail had already billed "the same
internal-DMA squeeze this project keeps billing" when a card write died mid-ladder
with `esp_dma_capable_malloc(125)`; tonight that squeeze stopped being survivable.
The fw stamp read `20c7a38` truthfully, and the `fw`-is-the-hash audit could not
see any of this, because the audit checks bytes and the failure is a budget.

**The P5.5 embedded tables failed the boot exactly as the numbers predicted, and
only the boot could say so.** Pre-computed before the flash: `ORB_SVC_ROWS` 16 ×
sizeof `orb_layer_tab_t` 920 B = 14,720 B of `.bss`; the flashed image's heap region
1 began at `0x3FCC7508` with 136 KiB. Post-flash: `heap_init: At 3FCCA898 len
0001EE78 (123 KiB)` — the design's cost, to the byte. Then the verdict line:
`httpd_start: ESP_ERR_HTTPD_TASK (check LWIP_MAX_SOCKETS >= max_open_sockets+3)`,
`orb_net_start(4837): httpd`, `networking down — clock running without config
page`. The cause is not LWIP_MAX_SOCKETS (the hint lies); post-wifi_start internal
free was 14,675 with largest block 7,168, and httpd's worker stack does not fit.
The dial kept drawing at 15 fps and no watchdog fired — the failure shape §4.2's
clause describes for an app, demonstrated by the OS's own web server. Compile, link
and all 18 host suites had passed; `idf.py build` EXIT=0 had "passed"; only the
serial line saw it.

**The fix the finding forces.** The layer table moves out of `.bss` into PSRAM,
allocated lazily at the first `layer_add` and freed at row-forget, via
`heap_caps_calloc` beside the plane hook. A refusal now costs a layer, never a
config server. `set`/`touch`/`del` on a row that never added anything refuse
*above* the table and count in a new per-row `layer_refuses` word, so the ledger
pair never hides a refusal made before a table existed. The suspend wipe keeps the
table (generations must survive a sleep); forget wipes then frees. The four new
`host_svc_test.py` vectors pin exactly the paths that did not exist while the table
was embedded: post-forget refusal without the stub hearing anything, refusal with
live==0, PSRAM-OOM-at-add refusal, and a re-add that succeeds after the fail-once
arm. The orblayers suite needed no edit (the table module never moved): 73 vectors,
10/10 mutants, unchanged. The firmware grows **256 B of flash and returns 13 KB of
internal RAM**.

**Verified on the board, serial-captured (`/tmp/m5_boot_fix.txt`).** `heap_init: At
3FCC7598 len 00022178 (136 KiB)` — parity restored. `config server listening on
port 80` — httpd back. `post-httpd_start internal free=9,759 | dma_free=2,255`. Boot
to first dial frame 1.94 s (embedded build) vs 1.98 s (fixed build): the table's
home costs nothing in boot time. The dial held 13-16 fps through both. **The
status-body read of the new `layers` field did not happen**: headers-only survived
the fix unchanged — it is the radio-path defect below, not a P5.5 byte.

**M5 not run. Two physical blockers, both bench-side.**

1. **No card.** `sdmmc_init_cid: send_cid returned 0x101` at all three ladder rungs
   (20/10/4 MHz) — the slot is empty; the SD16G that produced §14's residency table
   and §15's upload ladder is out of the board. M5's same-bundles-on-the-card
   precondition cannot be met, and Arm A's copy cost has no source.
2. **HTTP payloads stall at every size** (headers 0.14-0.24 s, body 0 B at 12-25 s
   on three routes, both images). Every M5 trigger is a POST (`/api/v1/sd/install`,
   `/api/v1/sd/rescan`) and every M5 read is a GET body. Boot logs
   `esp-aes: Failed to allocate memory` and three BSSIDs in two boots
   (`3a:98:b5:f3:e2:2d`, `3a:98:b5:fc:e6:5e`) with rssi swinging −55..−70: band
   steering plus SAE re-authentication is eating the ~2 KB DMA pool the TX path
   needs. This predates tonight's fix — the same shape is in §15's tail from
   2026-10-13 — and is now named where the audit loop can see it.

**The D30 gate stands as written**: unrationalised, pending M5. Nothing here
licenses the lazy arm or the reboot arm; the session adds only the constant: an
install-reboot costs the owner ≈2.0 s of dial plus the boot's own ~3.3 s of
association before the page answers again.

**The re-run checklist, in order.** (1) Seat a FAT32 card with ≥2 bundles in
`/sd/themes` (the av-kit re-bake plus kit3, both FORMAT 2 as shipped; P6's FORMAT 3
will change the arms' payload, not the method). (2) Pin the orb to one AP BSSID
(`/api/v1/wifi/join`) or move it next to the router; require a *transferred body*
(`curl -o file -w %{size_download}` > 0) before trusting any HTTP measurement — a
200 header is not a response. (3) Arm A: time `POST /api/v1/sd/install?id=B` from
request to the first serial `slot-B` line after `reboot; app` (`/tmp/m5_armA.sh` idiom
below); read the serial for `install of "B" from the card: ok` and the post-reboot
`art bank mapped: N B`. (4) Arm B's two halves without shipping B: boot cost =
the same file's PSRAM-calloc timed against free-PSRAM before/after; flush
interference = an `orb_jobs_post` arena copy of the av-kit bank (1,173,563 B)
running while `display_bench_phases_us()` samples the hook/dma/te phases before,
during, after. (5) Only then does D30 get a ruling, and §1.2b's seam is where its
consequences land. *(Done 2026-10-15: M5 ran (§19), and §20 holds the ruling.)*

### 16.1 Correction, same night: the card is in; the wall is one 4 KB allocation

The owner's bench note — the orb has its SD card — is right, and §16's blocker 1
was an inference from boot lines that a later witness contradicts. The
`send_cid 0x101` triple is not an empty slot: it is the boot's DMA squeeze —
`post-httpd_start dma_free=1883` cannot give the sdmmc driver even its 125-byte
command buffer, and the retry throttle makes the boot attempt a single pass. The
same board at uptime 20 s answers `POST /api/v1/sd/rescan` with a *transferred*
53-byte body: `{"mounted":true,"card":"SD16G SDHC 29.4GB @20000kHz"}`. Seated,
FAT32, mounting at the top clock rate as soon as the boot squeeze has passed.

What actually stops M5 is one measured number, not two physical conditions:

- The upload route's `orb_theme_upload_begin` → `ensure_chunk` needs a 4,096 B
  **internal** buffer — SPI-SD is its source and sink, PSRAM cannot serve it — and
  the verify path reserves it again before any copy. Card-install and upload share
  the allocation, so every install door is gated on it.
- The board's steady state after association: `sta-connected internal free=8,139
  largest=3,328` (orb_net's own heap line). 3,328 < 4,096. The upload answered
  `507 out of memory for the card read buffer` — clean, logged, config server
  alive. The queue-200 family appeared a third time en route: an install for an
  absent id returned `200 {"state":"installing"}` and the serial said
  `install: no such theme on the card`, `job done, 864 B stack never used`.

§16's blocker 2 shrinks with the same evidence: the body stall has a size
threshold. Bodies of 50, 53 and 63 B transferred in 0.1–2.8 s all evening; the
~1 KB status body stalled at 25 s. "Every size" was wrong, and the arms care:
Arm A's trigger and response are readable today; only the list/status reads are
not, and the arm's timings can come off serial anyway. The card's own content
got one line of the truth on the way: the scan keeps **0 of 4** `*.orbtheme` —
four files present, all refused by the validator — and the per-file reasons ride
the `/api/v1/sd` body that stalls, so tonight they stay unknown.

**Checklist steps 1–2, superseded.** The wall is not seating or pinning. The
next session: (1) give `ensure_chunk` a granted-size fallback — 4,096, else
2,048, else 1,024, into a new `s_chunk_bytes` the eight clamp sites read instead
of the `CHUNK_BYTES` constant (measured: lines 745/820/832/1076/1182/1183/1205/
1334/1345 of `orb_theme.c`; the file alone changes, the copy loops already treat
the chunk size as a variable); (2) rebuild, re-flash, re-run the boot audit;
(3) upload `/tmp/m5_avkit.orbtheme` — built from the committed av-kit source
this session, FORMAT 2, 1,177,659 B, host-verified, id `5eb1ed3ae931` — and re-bake
a second bundle for the flip's two-file precondition; (4) require a transferred
status body before reading the `layers` field; (5) run `/tmp/m5_run.sh`, which
now does lease→rescan→upload→install with the serial epoch as the clock, so a
stalled response body cannot lie about any step. D30 stays unrationalised; its
blocker is now named in bytes, and the honest fix is one fallback allocation in
the theme module's own file.

## 17. The radio moved off the DMA pool; the config server paid for it — orb-A, 2026-10-14, `9fec1b9`

§16.1 named the wall in bytes. This session applied its prescribed relief: the four
knobs below, chosen so the radio stops holding the internal DMA pool the SD driver
asks 125 B at a time from. Committed as `9fec1b9`, flashed over serial, stamp
audited `want=9fec1b9 have=9fec1b9`.

    CONFIG_SPIRAM_TRY_ALLOCATE_WIFI_LWIP=y
    CONFIG_ESP_WIFI_TX_BUFFER_TYPE=0        (choice: ESP_WIFI_STATIC_TX_BUFFER=y)
    CONFIG_ESP_WIFI_STATIC_TX_BUFFER_NUM=8
    CONFIG_ESP_WIFI_AMPDU_RX_ENABLED=n

All four materialized. `build/config/sdkconfig.h` carries
`SPIRAM_TRY_ALLOCATE_WIFI_LWIP 1`, `ESP_WIFI_STATIC_TX_BUFFER 1`,
`ESP_WIFI_TX_BUFFER_TYPE 0`, `ESP_WIFI_STATIC_TX_BUFFER_NUM 8`, and no
`ESP_WIFI_AMPDU_RX_ENABLED` line at all. `ESP_WIFI_RX_BA_WIN` disappeared with it,
as the dependency intends. The materialization trap named in `.clinerules` did not
fire.

### 17.1 The relief worked, on the radio's own terms

Two boots captured (`/tmp/hd_boot.txt`, `/tmp/hd_boot2.txt`).

| Line | Before (`e3733a5`) | After (`9fec1b9`) |
|---|---|---|
| `heap_init` RAM region 1 | 136 KiB @ 3FCC7598 | 136 KiB @ 3FCC7698 |
| post-wifi_start internal / dma | — | 22,651 / 15,147 |
| post-httpd_start internal / dma | 9,759 / 2,255 | **no line — see 17.2** |
| sta-connected internal / largest / dma | 8,139 / 3,328 / — | 19,111 / 7,936 / 11,607 |
| `esp-aes: Failed to allocate memory` | present at first SAE attempt | **absent, both boots** |
| Association | band-steer retries, several BSSIDs | single attempt, lease in 2.3 s |
| Dial | 13–16 fps | 12–17 fps, mode 15 |
| Card at boot | `send_cid 0x101` triple | mounted clean, `SD16G SDHC 29.4GB @20000kHz` |

The squeeze §16.1 measured is gone. Largest internal block at sta-connected went
3,328 → 7,936, which clears `ensure_chunk`'s 4,096 B ask with 3.8 KB to spare — the
exact number that blocked the upload. The card mounted at boot with no `send_cid`
triple for the first time in three sessions. `esp-aes` stopped failing. The dial did
not regress.

### 17.2 The cost: httpd's worker task no longer spawns

Both boots ended with `httpd_start: ESP_ERR_HTTPD_TASK`, `orb_net_start(4837):
httpd`, `networking down — clock running without config page`. Identical, twice.
The `.clinerules` stop rule applies: report, do not improvise a third boot.

`httpd_start` reached `httpd_os_thread_create` (`httpd_main.c:532`) and lost. The
task wants `cfg.stack_size = 8192` with `task_caps = MALLOC_CAP_INTERNAL |
MALLOC_CAP_8BIT` (`orb_net.c:4545`, `esp_http_server.h:57`) — 8 KB of contiguous
internal DRAM. The `largest` column answers directly:

    boot 1  post-wifi_start  internal free=22,651  largest=14,848
    boot 2  post-wifi_start  internal free=18,683  largest= 8,704

Boot 2 is the plain failure: 8,192 B of stack does not fit an 8,704 B block once
its TCB and TLSF bookkeeping are charged. Boot 1 had 14,848 B and still failed —
httpd takes its 4 KB header scratch, 1 KB URI scratch and socket set from the same
block before the task is created. Total internal free is the highest this board has
reported. The failure is contiguous-block shape, and `ESP_ERR_HTTPD_TASK` reports
it as a task error rather than an allocation one.

**Why it got worse while memory got better.** `CONFIG_SPIRAM_TRY_ALLOCATE_WIFI_LWIP`
allocates the radio's buffers PSRAM-first. Those buffers no longer consolidate into
one internal region, so what remains internal is many medium blocks instead of a few
large ones. The mechanism that freed 11 KB of dma_free also removed the single
contiguous 8 KB the config server needs. §16's fix (moving 14.7 KB of `.bss` out)
and this one fight the same budget from opposite ends: every session that enlarges
the total must re-check the shape.

**This is not the SPIRAM line alone.** The three wifi knobs are what reallocate the
driver's buffers. The handoff's fallback (drop `SPIRAM_TRY_ALLOCATE_WIFI_LWIP`, keep
the two buffer-shape knobs) was scoped to a dial regression. The dial did not
regress, so that clause does not authorize the run. It is recorded as the next
experiment, not performed here.

### 17.3 M5 Arm A: not run

Steps 3 and 4 are HTTP-dependent. With no config server there is no
`/api/v1/sd/rescan`, no upload route and no install route: `curl
http://192.168.2.32/api/v1/status` returns `code=000` (connection refused) while
ping answers at 7–22 ms. The bundle is intact and host-verified — `5eb1ed3ae931
'M5 AvKit' 466x466 geom 1888 B art 1173563 B`. No install timings, no upload
verdict and no flip numbers exist for this session, and none are invented here.

Rollback stays armed and named: `/tmp/orb-previous-orb-A.bin` is stamped `e3733a5`,
so `tools/serflash.sh --rollback` returns the board to a boot with a working config
server. The board is left on `9fec1b9` deliberately, so the failure is the state on
the bench rather than a claim about it.

### 17.4 What the next session owes

1. The shape, not the total, is the constraint. Print the largest internal block
   *after* httpd is configured, and give the config server a smaller `stack_size`
   retry before declaring the page dead. A server that will not spawn on a board
   with 22 KB free is the same failure shape §4.2 exists to survive.
2. Run the handoff's named fallback: revert only `CONFIG_SPIRAM_TRY_ALLOCATE_WIFI_LWIP`
   and keep static TX plus AMPDU RX off. It separates the PSRAM-first line from the
   buffer-shape lines. Its risk is what this section measured — the two wifi knobs
   alone may not clear a 4 KB largest block.
3. The upload has never been proven on this board with a healthy DMA pool. §16.1's
   granted-size fallback in `ensure_chunk` stays unwritten, and the mis-map that
   reports `esp_dma_capable_malloc` failure as 413 is still open.
4. D30 stays unrationalised. Its price is still unpaid, and the owner rules it.
### 17.5 Correction, same night: the radio knobs were the wrong lever

§17 stopped at two identical refusals. The owner's reply reframed the requirement:
the upload is rare, the dial may stall for its duration, and the only hard rule is
that the radio and the card are both alive at the same moment. That makes the
config server a non-negotiable, and it makes §17's own conclusion — "the two wifi
knobs may not clear 4 KB of largest" — the wrong thing to chase.

Two more boots were run to settle which knob killed httpd, and both refused the
config server again:

| Image | Knobs | post-wifi_start largest | post-wifi_start dma_free | `config server listening` |
|---|---|---|---|---|
| `9fec1b9` boot 1 | static TX 8 + AMPDU RX off + PSRAM radio | 14,848 | 15,147 | absent |
| `9fec1b9` boot 2 | same | 8,704 | 11,179 | absent |
| `164d667` | static TX **8** + AMPDU RX off, PSRAM line gone | **7,168** | 5,583 | absent |
| `164d667`+TX4 | static TX **4** + AMPDU RX off | **11,264** | 12,507 | absent |
| `4367e7a` | all reverted (dynamic TX 32, AMPDU RX on) | — | — | **present** |

The last line is the point: `TX_BUFFER_NUM=4` restored `largest=11,264` — comfortably
over the 8,192 B worker stack — and `httpd_start` **still** refused. The stack-size
theory in §17.2 was wrong about the trigger, and so was the premise underneath it.

**Why the whole direction was wrong.** Between the `post-wifi_start` probe and
`httpd_start`, `orb_net.c:4835` runs `net_post_join()`, which starts the association.
Association is what allocates the WPA3/SAE and mgmt-frame state, and `esp-aes` takes
its buffer from that pool during the handshake — the very allocation that §16 saw
*failing* on a starved boot. Removing the radio's own DMA pressure simply moved
those allocations from "fails" to "succeeds", and they land in the same large block
httpd's stack wants. The radio knobs changed the total and the first-fit order;
they could not change the fact that association and httpd's worker stack are
allocated back to back and compete for the same remaining region. No combination of
these four symbols fixes that, because the shortage is not in the radio's own
buffers. It is in what sits above them: `CONFIG_LV_MEM_SIZE=24576` as a static
internal array, and the display's tile ring.

**The lever the owner's license actually points at.** `display.c:721` allocates the
tile ring with `heap_caps_malloc(18640, MALLOC_CAP_INTERNAL | MALLOC_CAP_DMA)` —
2 tiles, **37,280 B**, the largest single internal-DMA consumer on the board, and
one of only two places the SD driver's asks can come from. It is already reclaimed
and re-acquired cleanly elsewhere in the same file (`s_scratch` is freed at
`display.c:718` precisely to fund the ring, and the ring itself degrades to
PSRAM-direct submit when it cannot get 2 tiles). "The clock may stop for the
duration of the upload" therefore converts directly into a code change: park the
### 17.6 Upload reproduction on the restored image — the answer to "can I upload?"

Run on `4367e7a` (radio config identical to `e3733a5`), via `tools/m5_armA.sh` with
the serial epoch as the clock, `/tmp/m5_armA2_ser.txt`:

| Step | Result |
|---|---|
| `POST /api/v1/sd/rescan` | `code=200` **body transferred, 53 B**: `{"mounted":true,"card":"SD16G SDHC 29.4GB @20000kHz"}` |
| `POST /api/v1/sd/theme` | `code=000 size=0 t=120.0` — client timed out with no response at all |
| Serial at 31.34 s | `dma_utils: esp_dma_capable_malloc(125): Not enough heap memory` |
| Serial, same instant | `orb_theme: upload: create failed (I/O error)` |
| Heap at 29.45 s (`sta-connected`) | internal free=7,719 largest=3,328 **dma_free=4,315** |
| `POST /api/v1/sd/install` | refused: `install: no card in the socket`, `job done` |

So: **no, the upload does not work today, on any image this session produced.** The
restored config-server build reproduces the handoff's original failure to the byte —
the card mounts, and the first write dies because the sdmmc driver cannot get **125
bytes** of contiguous internal DMA RAM out of a pool reporting 4,315 B free. The
pool is fragmented below a 125 B ask. That is the whole bug.

`dma_free=4,315` next to a refused 125 B allocation is the number to hold onto: this
is not a shortage of DMA memory, it is a shortage of DMA memory **in one piece**, and
the piece that is missing is smaller than anything the four Kconfig symbols move.

Two bench-hygiene notes, both caught mid-run and both capable of producing a false
green: `/tmp/m5_up.json` and `/tmp/m5_inst.json` are reused by the script and were
45 minutes stale — the "out of memory for the card read buffer" body that
`m5_armA.sh` printed at 01:49 is the **previous session's** refusal at 00:52, not this
boot's (the real result is `code=000 size=0`). And a `/tmp/st4.json` that appeared to
show orb-B's identity at orb-A's address was likewise an Oct 13 15:48 file. Read the
serial line and the file's mtime before believing any HTTP body on this bench.

**The fix this evidence selects.** Free the display's tile ring for the duration of a
card write. `display.c:721` holds `2 x 18,640 B` = 37,280 B of
`MALLOC_CAP_INTERNAL | MALLOC_CAP_DMA` — the board's largest single internal-DMA
consumer, and it is already heap-allocated, already freed wholesale on the
`!s_tiles_ok` path, and already survived by a documented PSRAM-direct degradation.
Reclaiming it around the upload handler gives the sdmmc driver ~37 KB instead of a
fragmented 4,315 B, restores the config server's own 8 KB untouched, and costs the
dial exactly what the owner licensed: a stall for the length of the copy. It needs a
release/restore pair in `display.c` and a call in the upload/install paths — code, not
`sdkconfig`. **No Kconfig change is required, and §17's and §17.5's rejections of the
radio knobs stand.**

dial, free the ring, hand ~37 KB of internal DMA back to the sdmmc driver for the
length of the copy, restore the ring and redraw. That is a handler-scoped pause in
`orb_theme.c`/`orb_net.c` plus one release/restore pair in `display.c` — not a
boot-time budget renegotiation, and not a Kconfig search.

The board is flashed with `4367e7a` (both config commits reverted, tracked defaults
back at their `e3733a5` state, audit `want=4367e7a have=4367e7a`) so the orb is
usable and the named failure is on the bench rather than papered over.

**Open, unchanged by this section:** the upload has still never been proven on a
boot with a healthy DMA pool; the 413 mis-map on `esp_dma_capable_malloc` failure is
still open; and D30 stays unrationalised, still owed its two timings.

---

## 18. §17.4's two owed code fixes land; the upload proof runs against the owner's flash — 2026-10-15

§17.4 item 3 named the last two code debts of the upload path, and §17.5/§17.6
selected the fix (free the tile ring for the length of the copy) but left it
undocumented between `99f1fc3` and this section. The loan itself shipped the night
of Oct 14 (`829d8ca`, corrected by `f7481db` after the first boot proved the loan
and died on the two-buffer refund); what follows records the rest.

**The 413 mis-map is closed.** `h_app_upload` and `h_theme_upload` answered
`413 Payload Too Large` for ANY failure of `orb_*_upload_data()`, which made the
DMA starvation §17.6 measured — 125 B refused with 4,315 B free, a capacity
failure — report itself as a size verdict. Both handlers now branch on the
returned `esp_err_t`: `ESP_ERR_INVALID_SIZE` → 413 (the body outgrew the declared
cap, and that is the ONLY thing 413 now means on this device),
`ESP_ERR_INVALID_STATE` → 409, `ESP_ERR_NO_MEM` → 507, everything else → 500
"the card refused the write". Both `orb_*_upload_data()`s read `errno` at the
failed `write()` and map `ENOMEM` (FatFS's `FR_NOT_ENOUGH_CORE`) to
`ESP_ERR_NO_MEM` instead of the flat `ESP_FAIL`, and log the errno — §17.6's own
diagnosis was "the same internal-DMA squeeze this project keeps billing," and the
serial line that names it now always accompanies the refusal.

**The installer's chunk buffer got the ladder.** `orb_theme.c:751` has granted the
read buffer in three rungs (4096→2048→1024) since `e3733a5`; `orb_app_install.c`
kept asking a flat 4 KB on the same board §16.1 measured at `largest=3,328`. P4's
install copies card→flash through that buffer on the worker, so a post-association
boot with a fragmented pool could never install an app while it could install a
theme. The module now mirrors the theme ladder verbatim (`s_chunk_bytes`, every
clamp site reads the grant, `APPS_CHUNK_MIN 1024` stops where the command overhead
leads the data), and the theme file's remaining `CHUNK_BYTES` reads at
`slot_parse_geom`/`card_check_geom` were checked by hand: they clamp into their own
`geom_size` blob allocation, never into `s_chunk`, so they stay constants.

**Host suites:** `host_sd_test.py` green, `--mutations` all caught (`EXIT=0`
14:07); `host_orbapp_install_test.py` green. Neither pinned the old 413 block or
the flat ask. `idf.py reconfigure && idf.py build` clean; the bundle re-packed via
`make firmware` at `v1.1.0+11076ca-dirty` (5 images, 1,330,907 B), and the
`BuiltInBundle` disagreement test passes against `build/`.

**The bench run is owed to this session's flash — by the owner, through the hub.**
`tools/m5_upload_proof.sh` is the ladder: writer-regenerated `hsb_color` fixture,
open-reset serial capture, lease→rescan→upload→list→install→reboot, with
the 413-still-alive check and the loan witnesses (`tile ring borrowed`,
`esp_dma_capable_malloc`) read off the capture. Run it detached (its own header
carries the command). The pass lines this leaves open after a green run: the
theme-side upload (same handlers, needs a re-baked FORMAT 2 file — §16.1's
`m5_avkit.orbtheme` is gone from /tmp), M5's two timings, D30's two numbers, and
the power-cut-mid-install pass line (§8's still-unbenched half).


**Addendum, 2026-11-08 (Gold, OS v1.2.38): the app door was still exposed.** The tile ring is
lent to the card now ("tile ring borrowed by the card: 18640 B internal DMA RAM free"), and the
theme and OTA doors park the dial for their copies, but `h_app_upload` wrote under a running
dial: a clock.orbapp update failed twice in three with `appinstall: app upload: card write
failed (I/O error)`, Wi-Fi receiving and the clock flushing at full rate beside the copy. The app
door now parks the dial the same way (`orb_theme_upload_park`, progress on the overlay, unparked
on every way out), and the hub holds rotation off around every app install; three uploads in a
row then stored with the clock on the glass (theme-editor-kit-plan §8.14).

### 18.1 The upload is proven — orb-A, 2026-10-15, `fw v1.1.0+11076ca-dirty`, UPLOAD_PROOF PASS

The owner flashed this session's bundle over the hub, and the ladder ran green on
`/tmp/m5p_ser.txt` (verdict line at 14:17:19). §17.4 item 3's first clause —
"the upload has never been proven on this board with a healthy DMA pool" — is
closed for the app path, and the honest-error fix stood in the only witness that
matters: a live upload answering `code=200` and no 413 anywhere.

| Step | Result |
|---|---|
| Boot with the loan build | lease at uptime 6.9 s; `tile ring: 2 x 18,640 B` normal fund |
| Heap at association (first boot of the session, same image) | `internal free=41,179 largest=14,336 dma_free=33,675` — the healthy pool §17.6 never had |
| `POST /api/v1/sd/rescan` | 200, 53 B transferred: `SD32G SDHC 29.1GB @20000kHz` |
| `POST /api/v1/sd/app` (4,096 B fixture, fresh from `orbapp.write_container`) | **`{"state":"stored","bytes":4096}` first try, t=2.3 s** |
| Serial at the write | `tile ring borrowed by the card: 37280 B internal DMA RAM free (largest block 21,504 B)`, then `uploading an app to the card`, `app "hsb_color" uploaded to the card as hsb_color.orbapp` — 102 ms between begin and rename |
| `esp_dma_capable_malloc` in the capture | absent, all 90 s |
| `GET /api/v1/apps` | card tier lists `hsb_color` `ok:true`; installed tier empty at that instant |
| `POST /api/v1/apps/install?id=hsb_color` | 200 `installing`; worker: `installed "HSB Colour" (hsb_color) into app slot 0 in 28 ms`, `job done, 540 B stack never used` |
| Ledger after install | `installed:[{slot:0, walkable:true}]` — the installer's chunk ladder took the copy on a live boot, D9's no-reboot install confirmed live by design |
| Dial through the whole ladder | held 12–15 fps (the stall the owner licensed was under one frame) |

**Two script corrections found by the first run, both landed:** the lease window
went 60→150 s (the radio re-associated at 85 s on that boot and the §15 "two HTTP
timeouts" temperament is real — the retry booted in 6.9 s), and the install step's
witness changed from an `rst:0x` reboot boundary to the worker's
`into app slot` line plus the ledger read: **a card-app install is live by design**
(`orb_app_install.c` contains no `esp_restart`; the reboot belongs to the theme
path under D11). The first run burned its 120 s reboot wait against a promise the
design never made, and still PASSed.

**What item 1's closure does NOT cover:** the theme-side upload shares the now-honest
handlers but has not re-run since `e3733a5` (needs a re-baked FORMAT 2 file), M5's
flip timings are still unmeasured, D30 still owes its two numbers, and
power-cut-mid-install still needs a reachable `failed` mark. §8's P4 pass lines
keep their two unbenched halves.
*(Every item in that sentence is now closed by §19, on the same board state.)*

## 19 — Theme upload proven, M5's two timings paid, the power cut lands — orb-A, 2026-10-15, firmware unchanged since §18.1

One session, three owed lines, all at the board with the §18.1 image. The fixtures
were rebuilt first, so nothing here rests on a /tmp file that predates the session.
**Bench state after this section: the dial draws av-kit from slot-B (first real theme
install on this card), `hsb_color` is installed in app slot 0, and the card
holds av-kit, av-kit-b, and the canonical 4 KB app fixture — the M5 precondition stays
met for a re-measure without any re-bake.**

### 19.1 The theme-side upload — `tools/m5_flip.sh`, M5_FLIP PASS

`tests/fixtures/av-kit/README.md` is the re-bake recipe; it ran clean on a rebuilt
`/tmp/bakevenv` (pillow 12.3.0, numpy 2.5.4 — unpinned, as that README says). The
container came back at exactly §16.1's byte counts — FORMAT 2, 1,177,659 B, 1,173,563 B
of pixels — named `av-kit` (card id `c38cd33b1c35`). The second bundle the flip needs
came from the sanctioned writer on the container's own bytes: `read_container` then
`write_container` under `av-kit-b` (id `7f41c37febbe`), pixel blob verified identical,
so the two bundles differ in name alone. The bake's default `--bin`/`--header` overwrite
of `assets/clock_assets.bin` (the 59-byte fringe the README predicts) was caught by
`git status` and reverted with `git checkout --`; pass `--bin`/`--header` out of tree
if a re-bake ever needs the pair too.

Both uploads ran on the associated boot: `POST /api/v1/sd/theme` answered
**`{"state":"stored","bytes":1177659}`, t=16.5 s (≈71 KB/s at rssi −62), first try**,
no 413, no `esp_dma_capable_malloc` anywhere in the capture, and `GET /api/v1/sd`
came back `card_count:2` with both ids. The theme path and the app path now share a

### 19.2 M5 Arm A timed both directions; Arm B's halves read off the same run

Same two bundles on the card, one live boot, every wait judged by a transferred body.
`tools/m5_flip.sh` does the pair and prints its own table:

| | to `av-kit-b` | back to `av-kit` |
|---|---|---|
| copy+verify, from the board's line | `into slot-B in 3835 ms` | `in 5423 ms` (slot re-erase) |
| POST → first dial after `rst:0xc` | **7.04 s** | **9.04 s** |
| POST → config page answers | 8.05 s | 10.05 s |
| min dial fps inside the copy window | 4 | 4 |
| implied copy throughput | ≈307 KB/s | ≈217 KB/s |

The boundary witness each time: `installed "X" (id) into slot-B — the dial reboots to
draw it`, `rst:0xc (RTC_SW_CPU_RST)`, then `art bank mapped: 1173563 B ... from slot-B`.
Both directions copied into slot-B — with only one theme slot ever populated, the
inactive-slot choice degenerates, and the second copy paid the re-erase (3835 → 5423 ms).
§16.1's constant (≈2.0 s dial + 3.3 s association) now has its full-ladder form: a
clicked flip is **7–9 s to a live dial**.

Arm B, without shipping it, §16's checklist step 4. PSRAM half: `heap_psram` read
7,463,488 before the two installs and 7,463,408 after — the whole flip ladder costs
80 B, so a lazy bundle's residency is the payload's own 1.17 MB of the 7.46 MB free,
exactly the bill D14 already refused at boot (471 ms to fill per 3.86 MB). Flush half:
**the dial fell to 4 fps during Arm A's own worker copy** — and Arm A hides that stall
behind a reboot. A lazy arm would show it on the glass, every flip. D30's two numbers
are paid: Arm A costs 7.0–9.0 s all-in (copy 3.8–5.4 s, boot-to-mapped 0.9 s, the rest
association); Arm B's honest floor is the copy alone with a visibly starving dial during
it. Per-bundle-size stays allowed: at 1.17 MB the arms differ by ≈2× and share the same
card-read bill — the reboot buys isolation, not speed. **The owner ruled the same day:
neither arm as drafted — see §20.**

### 19.3 The power cut mid-install — `tools/m5_powercut.sh`, M5_POWERCUT PASS, trial 1

The cut was real and remote: `POST /api/v1/reboot` arms a fixed 750 ms esp_timer that
does not drain `orb_jobs` (`orb_net.c:3688`) — the polite door is blunt enough. It
needs a window wide enough to die in, and the 4 KB fixture has none (its whole ladder
measured 28 ms in §18.1). The lever is `orbapp.write_container`'s geometry argument at
the DEVICE's slot ceiling: 0x3FE00 of opaque bytes puts the blob at exactly
`APPS_SLOT_GEOM_CAP` (the accepted boundary, `orb_app_install.c:61`), which stretches
erase→header to a 906–1346 ms measured window. Trial 1 — install queued at 14:40:06,
fuse lit 50 ms later — landed inside it.

The chain, all four claims:
1. **Torn:** ledger read `"installed":[]`, no `into app slot` line after the arm, and
   the boot after the `rst:0xc` logged `resolved 0 installed apps from the "apps" partition`.
2. **Dial boots:** the same boot mapped `art bank mapped: 1173563 B from slot-B` and
   the `clock:` fps lines resumed.
3. **Never half:** the card row stayed listed `ok:true` at 262,144 B; the app read as
   absent, exactly as D9 promises (orb_app_install.c:687-691).
4. **Recoverable:** re-upload of the canonical 4 KB fixture, re-install —
   `installed "HSB Colour" (hsb_color) into app slot 0 in 40 ms` (the slot was already
   erased) — and the ledger returned green.

**The `failed`-mark half of P4's pass line is therefore retired, not passed.** A torn
install leaves no row to mark: D9's written-order rule makes the app ABSENT, and the
board's only reachable `failed` marks stay C2's fault counter and `init()` refusal —
both blocked on a second behaviour kind, the same blocker as the `*`-on-the-ladder line.
The bench also caught a sentinel gap on the way: `orbapp.write_container` accepts
`geometry` at the full 0x40000 ceiling, but the device computes
`geom_off + geom_size` (the 176 B manifest header counts), so that boundary container
is refused pre-erase with an honest why. The writer should clamp geometry to
`CEILING − geom_off`; owed as a one-liner in `orbapp.write_container` with its
sentinel boundary updated in the same pass **(PAID 2026-10-15: §21)**. (§19.4's recovery
commands belong beside
the verbs in `docs/wsl-usb-reattach.md` when that doc is next touched — its
doc-test pins wording, so it was not edited blind).

### 19.4 Bench lessons, this session

- Five power-cut trials strand the usbip cdc-acm link (RTS ioctl: Errno 62, the device
  stays HTTP-alive). Recovery without touching the wire:
  `sudo modprobe -r cdc_acm && modprobe cdc_acm`, then toggle
  `/sys/bus/usb/devices/1-1/authorized` 0→1 if the by-id node vanished. The
  `m5_powercut` loop judges by the LEDGER over HTTP for this reason; serial is
  witness, not verdict.
- Never run a tracked script from its tracked path while editing it — bash re-reads by
  byte offset and a mid-run edit corrupts the live interpreter. Run a frozen `/tmp` copy.
- The bake's default output pair lands on the committed `assets/` files. Check
  `git status` after every re-bake.

## 20 — D30 is ruled: the PSRAM hybrid, default-first (owner, 2026-10-15)

### 20.1 The question, the corrected arithmetic, and how it resolved

Two of the owner's questions settled the arm choice.

*Must the old and new themes occupy PSRAM at once?* No — the default theme costs zero
PSRAM (the baked-in mmap is already resident), so a flip routes through the default and
every bundle fits with ONE arena resident. The /2 double-arena arithmetic and its
per-bundle-size split die with that answer.

*Does a card-resident theme run as fast as a flashed one during normal ticking?* No, on
this bus. A dial reads art every tick: av-kit's 1,173,563 B bank over 15 base frames
averages ≈78 KB per frame, which is ≈1.17 MB/s at 15 fps against a card ceiling of
1.31 MB/s measured on the bench (`.clinerules:730` — the whole 3,867,066 B kit3 container
read and CRC'd in 2952 ms, with the HTTP routes answering during the pass). That is 89 %
of the ceiling on a single SPI bus whose mutex the menu scan and any upload also hold;
worst case (a full 466×466 RGB565 frame, 434 KB) wants 6.5 MB/s, five times the ceiling.
So map-in-place streaming off the card is struck: it cannot tick, and it would make
every menu and upload wait behind the dial.

One correction to §19.2's reading of its own table: its ≈217–307 KB/s is the
read+erase+write+verify *ladder*, so the copy window is **flash-write-bound, not
card-bound**. That works for the hybrid — the fused dual-sink pass pays one card read
(≈0.9 s of the measured 3.8–5.4 s window) plus one slot write plus a nearly-free arena
memcpy, so writing both sinks costs the same window as writing one.

The ruled design is therefore Arm B's arena lit by D30 with Arm A demoted to fallback:
lazy flip, flash as the cross-reboot cache, card touched exactly once per flip and never
on the boot path.

### 20.2 The ruled rule

**Flip** (menu-driven; the clock does not paint during it, so the §19.2 flush
interference is moot by context — a status page owns the glass):
1. Select the baked-in default bank. Instant, free; it frees the live theme's arena.
   The page now shows the default dial plus a progress row.
2. Stream the new bundle once from the card, fanning each chunk to BOTH sinks: the PSRAM
   arena and the inactive flash slot. CRC-verify both while reading (the streaming
   verify already proven at §18). One window of ≈4 s at av-kit size — write-bound per
   §20.1, and uncontended now that the clock stopped competing for the bus (unproven;
   §20.5).
3. Swap the live bank pointer at a tick boundary. The new dial draws.
4. Mark `staged` in the ledger until the slot header lands; the header write is the
   commit, last, unchanged from D9's order.

**Boot:** read the slot header; if committed, refill the PSRAM arena from it, fused
with the CRC verify — one pass, the same code as the flip's flash sink in read-only
shape. Cost: D14's fill arithmetic on flash, 471 ms per 3.86 MB ⇒ ≈150 ms at av-kit
(1.17 MB), ≈470 ms at the 4,128,768 B cap. No card dependency. An empty or corrupt slot
follows today's ladder (other slot, baked-in fallback).

**Failure story:** power loss between arena-swap and header-commit ⇒ glass showed the
new theme; on reboot the flash holds the OLD commit and the boot draws it — flip
rolls back, `/themes` says so with the `staged` word. The owner accepted a coarser
version of this (rollback to default, not to the original, if the flip staged from
default); the implementation should still offer the exact committed theme's flip-back
when the arena allows, which costs nothing extra given step 2 already wrote the other
slot.

**Arm A fallback:** if the arena cannot allocate the new bundle at flip time
(fragmented PSRAM, or a bundle larger than free), the picker says so and installs with
the shipped copy+reboot path instead. No silent degrade.

### 20.3 What this retires

The /2 double-arena rule (only the default is live during a flip). The per-bundle-size
split D30 pre-authorized — lazy now covers every bundle ≤ D29's cap. Arm A as the
primary flip. Card-resident map-in-place (B2) — dead on arrival by §20.1's throughput
math. D30's `Unrationalised pending measurement` label and its two-arms-in-flight
wording, both superseded by this section and the amended row.

### 20.4 Consequences at the seam (§1.2b) and the D13 amendment owed

- **Mech B lit.** `ORB_ART_MECH_B` flips 0→1 (`art_bank.h:98`); D14's "ships dark"
  note gets the D30 rider — B is now the runtime mechanism for installed themes, and
  A is boot's mapping and Arm A's fallback. `tools/host_art_residency_test.py:72`
  pins the `0`, so the byte and that pin move in the same commit.
- **D13 amended, ping-pong.** The ratified "A = default, B = install" pairing is
  superseded for themes: both slots become install targets in ping-pong (same model
  apps already run), and the baked-in `assets/clock_assets` mmap becomes the sole
  card-less fallback — the "A is never an install target" clause existed to protect
  slot-A pixels the fallback read; the mmap fallback needs no such protection. The
  flip is the selection, and the arena makes it instant (§1.2b's own table already
  priced an mmap↔arena switch at 150–400 ms).
- **D14's rejection stands, its target moved.** What D14 refused was *card-at-boot*
  refill; D30 pays card reads once per flip instead and re-fills from flash at boot.
- **D29's cap is now the arena's bill too**: one resident bundle ≤ 4,128,768 B of
  ~7.4 MB PSRAM, permanent while installed.
- **Ledger word:** `staged` joins the status row between arena-swap and header-commit
  (§18's field-shape precedent).

### 20.5 The bench gate before P6 ships it (M6)

Four measurements, same rig as §19, before the flip UI relies on any of it:
1. The uncontended fused-copy rate — clock dark, menu page up, worker streaming
   av-kit to both sinks; the §19.2 copy numbers (3.8–5.4 s) are the contention-paid
   comparison.
2. Boot arena-refill from slot, at av-kit size and at cap — the predicted 150/470 ms
   must be measured, not assumed, and it lands as a line in the boot log.
3. A power cut inside the commit window (the `m5_powercut.sh` idiom, retargeted at the
   header write): must roll back to the committed theme with the `staged` word set and
   the dial alive. **PAID 2026-10-20 on orb-A — `tools/bench_storecut.sh`, BENCH_STORECUT
   PASS**; the torn copy also cannot theme the dial: the flip onto it fails safe at boot's
   adopt with one sentence. §26's tail carries the witnesses.
4. The fallback refusal path: pin PSRAM so the arena cannot allocate a cap-sized
   bundle, and confirm the picker names the reason and offers Arm A.
Arm B2 (map-in-place off the card) stays unbenched on purpose — §20.1 killed it on
arithmetic, and re-opening it requires new numbers, not hope.

## 21 — The writer clamp: the slot boundary is a sum — orb-A host, 2026-10-15

§19.3's owed one-liner is paid. `orbapp.write_container` now refuses a container whose
`geom_off + geom_size` passes `GEOM_BYTES_MAX` (0x40000), in the device's own words —
`its manifest and geometry are 262320 B: a slot holds 262144 B — re-bake the app
smaller` — the sentence `install_decide`'s gate 1 (`orb_app_install.c:62-68`) prints
pre-erase. A writer that emits what the dial refuses spends an upload and an erase to
teach the owner what the host already knew, which is the rule D26 states for refusals.
Host-only change: no firmware touched, no rebuild, no reflash.

**The correction to §19.3's wording:** the boundary is not `CEILING − 176`. `geom_off`
is derived from the header plus the settings table plus the asset table, so it moves —
measured on the writer: **0xB0 bare, 0xF0 with one setting, 0xC8 with one asset row**
(`SETTINGS_WORDS` is 16 words = 64 B; an asset row is 24 B). A hard-coded
`CEILING − HDR_BYTES` would repeat the bug one row larger, so the clamp reads
`hdr[W_GEOM_OFF] + hdr[W_GEOM_SIZE]` after both are derived. `== cap` stays ACCEPTED,
matching the device's "the last word before the header sector" rule.

**Sentinels** (`tools/host_orbapp_test.py`): four vectors — the sum refusal pinned by
`wants="a slot holds"` so the blob-only cap next door cannot pass for it; the exact
boundary accepted at `== cap` (file lands on 262,144 B); the same blob refused once one
setting moves `geom_off` 64 B; and the moved boundary accepted to the byte. One mutant
("the slot-sum gate is gone") is caught by the first. Suite: **178 checks, 0 failed;
25 mutants, all caught.** `tools/m5_powercut.sh`'s fixture comment is corrected the same
pass — its 0x3FE00 pad is still admissible (blob `0x3FEB0`), so the bench lever survives
the clamp.

**The same class of gap found on the theme side, and deliberately left:**
`orbtheme.write_container` imposes NO geometry bound — `pack_header` takes
`len(geom_bytes)` and writes it. The device refuses `geom_size > SLOT_GEOM_CAP`
(60 KB) at `orb_theme.c:287` and again pre-erase at `:1337`, so a bake with an oversized
geometry blob uploads and dies on the dial. It is not patched here: theme geometry sits
at a fixed `SLOT_GEOM_OFF` (no sum term), the FORMAT 2 dialect retires at P6, and D29's
budget gate already owns the bake-time bound for FORMAT 3. P6's budget-gate pass takes
this with it. **PAID at P6.2 (2026-10-15, §23.6): `write_container` now refuses both
device sums, in `copy_into`'s verbatim sentences.**

## 22 — P6 design draft: FORMAT 3, the gate, the flip, the reverse path (DRAFT)

Written 2026-10-15 off the ratified rows. **Nothing here is ruled except what §22.6 puts
in front of the owner.** Facts the draft rests on carry a file:line at §22.8, so the
proposal can be argued against the tree rather than against prose.

### 22.1 What P6 owes

From the rows: **D21** (a container ships no art; art arrives only in a theme bundle),
**D22** (the fallback tier is five generated primitives, no shipped bitmap), **D23**
(frozen class enum plus the owner-scoped named-slot table), **D24** (FORMAT 3 only, no
backward path, the shipped kits get re-baked), **D29** (4,128,768 B per bundle), **D31**
(`required` refuses at install, `optional` draws the app's own default, and an app's
default layout rides its own `geometry` region), **D30/§20** (the flip mechanism), and
the P6 pass line: av-kit re-bakes to a FORMAT 3 bundle that boots, a FORMAT 2 file dies
at the format gate with no fallback reader, and a card-less board still tells the time.
Two inherited debts ride with it: the theme writer's missing geometry bound (§21), and
retiring the clock's FORMAT 2 dialect.

### 22.2 FORMAT 3 layout (proposed)

FORMAT 2 holds ONE app's bank (the clock's) behind fixed offsets. FORMAT 3's whole job
is N of those in one file, addressed by app slug — the index shape the app manifest
already uses for asset rows (`n_assets`/`asset_off`).

    header   FORMAT=3; the word-3 hdr_size the format already carries, so a wider
             header needs no new rule; n_sections; index_off; the scr_w/scr_h
             scalars MOVE into the section (a bundle may re-layout one app and
             leave the others alone)
    index    n_sections ≤ 8 records (the app cap, B5), each:
                 slug[24], abi_min, abi_max,       <- per-section dialect, C4's
                                                      ladder, not the file's
                 geom_off/geom_size/geom_crc,
                 art_off/art_size/art_crc
    section  per app, in index order: that app's geometry blob (opaque, D15), pad
             to 4096, that app's art bank

In-slot placement keeps today's rule (geom at `+0x1000`, art at `+0x10000`,
`orb_theme.c:90-95`): the index plus the geometry blobs share the 60 KB
`SLOT_GEOM_CAP`, and the banks share everything above `SLOT_ART_OFF`. A section whose
bank is absent is a D31 question at resolve time, not a corrupt file.

> **Superseded in part (2026-10-15):** D32 (§23) rules the theme's per-app content a
> **legible element table** — identity, class, pixels, frames, mask, depth order — so the
> `geometry blob (opaque, D15)` line above does not stand for theme sections. The index
> shape, the ≤ 8 sections, the 4096 padding rule and the in-slot placement all survive.

### 22.3 The budget gate, both ends (D29, D26)

- **Bake end** (`bake_clock.py --orbtheme`, and the composer's `orbtheme-baker.js`):
  refuse over 4,128,768 B, over the 60 KB geometry region, over 8 sections, and over the
  per-slot art bound — each refusal in the sentence the device prints, which is D26's
  rule that the owner learns a cost where they already see refusals. This is also where
  §21's unbounded `orbtheme.write_container` gets its bound.
- **Install end**, before the erase and matching `orb_theme.c:1337-1338`'s existing
  shape: the sum of the sections against `ORB_THEME_SLOT_CAP`, `== cap` accepted, and
  the per-section streaming CRC §18 already proved.
- Both ends are pinned by one new host suite (`tools/host_theme_format3_test.py`) under
  §4.1's three-way mirror rule: writer, C reader and sentinel move in one commit.

### 22.4 The flip UI and worker, per §20

A THEMES page lists the card's readable bundles with each one's size and the slugs its
index names — a pick that changes three dials says so before it is pressed. The pick
posts one job: select default → fused card pass into the arena and the inactive slot,
with a byte-count progress row → per-section CRC verify → swap at the tick boundary →
header last. The status word runs `staged` → `live`, and the page keeps a `staged` row
honest. Every refusal prints a reason instead of spinning forever: the arena cannot
allocate (offer Arm A), the card vanished mid-copy (roll back, clear `staged`), a section
speaks a class ABI this build does not (the `abi_min`/`abi_max` ladder, D23). M6
(§20.5) gates the commit that ships it.

### 22.5 The reverse path

`bake_clock.py` gains the inverse of `--orbtheme`: read a FORMAT 3 bundle, take one
section by slug, and emit the `assets/clock_assets.{bin,h}` pair exactly as the kit path
does — so the shipped av-kit pair is reproducible from a bundle and not only from its
source kit, which is the clause §0.2 still owes. The pair rule stands (one bake, both
files, never hand-edited, `.clinerules:447-450`). The composer stays write-only: D28
makes the firmware resolver the truth, so a browser-side reader is not part of this path.

### 22.6 Rulings P6 needs before its first commit

- **R1 — RULED 2026-10-15, and reframed: see §23.** The theme carries arrangement, in one
  shared legible schema — not the app's private dialect. §22.2's per-section opaque
  geometry blob is superseded by §23.3's first bullet.
- **R2 — a section naming an app that is not installed.** Refuse the bundle at install
  (D26's shape), or install it and let it go live when that app appears later?
- **R3 — is a subset bundle legal?** D31 reads as yes (uncovered apps fall to their own
  defaults); the answer decides whether the installer checks coverage at all.
- **R4 — identity rule unchanged?** Keep `theme_id = hex(sha256(name))[:12]` as the card
  stem with the header name as the identity (the owner's rule,
  `theme-identity-plan.md` §1). The draft assumes keep.
- **R5 — the flip's entry point.** THEMES beside APPS on the top page, or under
  SETTINGS. Cosmetic, and the walk suite pins page order, so it is a commit-time choice.

### 22.7 Sequencing, on P5's decomposition pattern

1. **P6.1** FORMAT 3 writer, reader, sentinel suite. Host-only; refuses FORMAT 2 in the
   tools; no device ingest.
2. **P6.2** the budget gate at both ends, plus §21's deferred theme-writer bound.
3. **P6.3** device ingest: ping-pong slots (the D13 amendment), mech B lit for themes
   with `host_art_residency_test.py:72`'s pin moved in the same commit, the boot arena
   refill, the `staged` word. Bench item §20.5(2) lands here.
4. **P6.4** the flip page and worker, with M6's four measurements as the pass line.
   **LANDED and BENCHED 2026-10-19 (§24.8, §24.9):** the device's door owns the
   format check; `/api/v1/sd/theme` now stores a verified FORMAT 3 bundle; the scan lists it
   (`fmt`, `sects`); `POST /api/v1/sd/bundle` is the first live caller of
   `orb_theme_install_bundle()`; the page's Store button carries the power-cut sentence
   §24.5(2) assigned here. M6(1) over HTTP: 4398 ms at av-kit size. M6(3)'s bundle half:
   the cut landed, the witness and recovery are proven. The progress-bar-on-glass flip and
   cap-size refill remain behind P6.5 (they need the default's new home and the reader).
5. **P6.5** the reverse path, av-kit re-baked to FORMAT 3, and the FORMAT 2 dialect
   deleted from the firmware.

**Bench prerequisite ahead of M6:** fresh FORMAT 3 fixtures for av-kit and av-kit-b. The
§19 fixtures are FORMAT 2, and P6.5 refuses them, so M6 cannot be run against them.

### 22.8 Facts verified while writing this draft

- `ORB_THEME_SLOT_CAP` is `0x3F0000` = **4,128,768 B** (`orb_theme.h:372`). The plan said
  4,128,764 in four places until this commit.
- Slot placement and bounds: `orb_theme.c:90-95` (`SLOT_GEOM_OFF` 0x1000, `SLOT_ART_OFF`
  0x10000, `SLOT_GEOM_CAP` 60 KB, `SLOT_CAP` 4 MB), checked at `:287` (geometry size),
  `:289` (art size), `:1337-1338` (the pre-erase sums).
- `theme_id` is lowercase `hex(sha256(name))[:12]` over the name bytes
  (`orb_theme.c:329-342`), mirrored in `orbtheme.py`; the filename carries no identity.
- FORMAT 2's file layout is header (32 words), geometry, pad-4096, art
  (`orbtheme.py:333-337`), and its word 3 already carries `hdr_size`, so a wider FORMAT 3
  header breaks no existing assumption.
- The registry answers three tiers today (`orb_assets.h:23-29`); FORMAT 3 changes what
  tier 1 is made of and nothing about the ladder.
- Doc rot found while citing: line 668 cites `docs/theme-naming-todo.md:123`, a file
  deleted at §13.8.

## 23 — D32, as heard: the theme declares the elements, the OS schedules the rate

Ruled by the owner 2026-10-15, in answer to §22.6 R1, and bigger than it: the answer to
"does a section carry geometry" is that the theme carries a **legible element
declaration** instead of the app's private dialect. Recorded here as heard, with the fit
measured against the tree. The four ratified rows it re-opens are listed at §23.4 with
the amendment proposed, and **none of them is edited in §0 until the owner confirms the
wording** — this section is the mulling, not the amendment.

### 23.1 The ruling, as heard

1. The **theme** carries, per app: which elements (sprites, complications, backgrounds)
   the app displays, each one's pixels, its animation frames, its opacity mask, and the
   **depth order** of the stack.
2. The **app** tells the OS how and where to paint each element it was given, and when it
   needs repainting. Placement stays the app's: "the app tells the OS where and when".
3. Every element is **bound to the theme** — its identity is (theme, app, element), so a
   different theme re-composes the same app.
4. The **OS** composites in the declared depth order, and for each live app's stack picks
   the **highest frame rate it can afford** out of a declared acceptable set — a watch
   ladder like 4/8/12/15 fps, another app 1 fps up to as-fast-as-possible — then asks
   that app to repaint at that pace. The choice is adjusted dynamically.

### 23.2 The fit: most of it exists, in clock shape

| The ruling needs | The tree already has | What generalizing costs |
|---|---|---|
| A theme-carried named element set, joined to an app | `orb_asset_decl_t` (cls, required, `slug/name`) and the answer `orb_asset_t` (cls, tier, x/y/w/h, pivot, prim, off, bytes) — `orb_assets.h:165-196` | the table moves from the manifest into the theme's section. **The answer struct already carries placement, so it survives unchanged.** |
| Sprites, backgrounds, opacity masks | classes SPRITE/HAND/PLATE/RING/BANK/TEXT/LAYER/STATUS; `orb_asset_slot_bytes` prices pixel classes as colour `w*h*2` **plus alpha `w*h`** | nothing new: the mask already IS the alpha plane. Blend modes exist (`orb_layer_desc_t.blend`: normal/multiply/screen). |
| Animation frames carried by the theme | the `bank` class (indexed run of plates), `gif_delays`, `bg_frames`/`bg_fps`/`bg_loop`/`bg_every`, `tourbillon_fps` — all FORMAT 2 geometry fields | move them from clock scalars to per-element columns. No new byte class. |
| A depth map the OS paints in order | the theme's `order0..4`+`order_n` scalars, the LAYER class, and 8 layer rows per app (`orb_layers.h:48-74`, `ORB_LAYER_MAX 8`) | one order column per element row, replacing a 5-slot scalar. |
| The app saying where and when | `layer_add`/`layer_set`/`layer_touch`/`layer_del` (`orb_svc.h:146-149`), with `ang_10`, `show`, `blend` and fallback styling in the descriptor | **unchanged** — this half is already the app's, and is the half the ruling leaves alone. |
| Per-element invalidation, so a rate ladder can be cheap | `layer_touch(app, h, area)` takes a damage rect | already there. A ladder is mechanically feasible on day one. |
| The cost model the pick reads | the measured `flush_ms = -33.2 + 215.1 µs/row + 648 ns/real-layer-blend + 95 ns/synthetic-blend`, plus per-role blend counts (`CLK_PAINT_ROLES 8`) | reused as the pick's input. Rows are the driver — §5 proved it — so the pick must count rows, not elements. |

**Genuinely new, after that table:** the declared rate *set* (today's manifest carries one
`period_ms`, the fastest beat), and the OS re-picking it dynamically. Everything else the
ruling asks for is already in the tree wearing clock clothes.

### 23.3 What it retires, and what it forces

- **§22.2's per-section opaque geometry is void.** A theme's element table cannot be
  opaque: an OS that composites in declared order and schedules per-element repaints has
  to read it. So the dialect is **one schema for every app** — `tools/theme_schema.py`
  grows it — and D15's opacity survives only where it was always bound: the app's own
  default layout, inside the container, for a silent theme.
- **D16's deferred beat delivery dies of its own blocker.** §0.6 deferred the scheduler
  "for want of a second tick-declaring app". This ruling makes the OS the one who asks
  for repaints, so the delivery machinery is no longer optional. That is the first
  forcing function the deferral ever had.
- **A flip can now change what an app draws**, not only what it looks like. D26's
  two-way refusal has to run at flip time, not only at install, and a flip that would
  leave a live app unable to paint its given elements must fall back with a reason on
  the glass. §20.5's M6 gate grows a fifth measurement for it.
- **The dynamic pick needs a hysteresis rule.** A measured cost that drifts across a rung
  boundary would make the dial flicker between 8 and 12 fps; D9's "never starve the rest"
  already bans letting one app's ladder eat another's frames.

### 23.4 Ratified rows this re-opens — amendments APPLIED 2026-10-15

D32's row (§0.10) carries the pointer, so the table cannot be read without meeting it.
**The paste-ready wording for all four edits is at §23.9, pending the owner's blessing.**
The in-row pointer clauses on D23/D26/D16 ship **with** the confirmed amendment, not
before it, so a row is never half-edited.

- **D23** says "the *named slots* live in the manifest's asset table". Proposed: the
  manifest declares what the app **can** paint — its offer, names and classes only — and
  the theme declares which of them are present, with what pixels, frames, mask and depth.
  The join stays owner-scoped (`<slug>/<name>`), so D23's shadowing rule is untouched.
- **D26** refuses an app that requires an absent slot, at install. Proposed second
  direction: a theme that names an element the app cannot paint is refused **too**, not
  silently dropped — the same commit already forbids silent substitution.
- **D31** survives whole. `required`/`optional` stays the app's claim about its own
  defaults; a theme that omits an `optional` element still falls to D22's five
  primitives.
- **D16** is the row with real work attached. One `period_ms` (the fastest beat, floor
  3000 ms) becomes a declared **set** of acceptable rates. The 3000 ms floor was priced
  against a *whole-dial* commit pass measured at 185 ms; a ladder that repaints one
  element's damage rect is a different measurement, so the floor gets **re-measured, not
  re-argued** — D9's lesson that the model is not the measurement. §10's 8 fps ceiling
  for the current carriage is the honest starting number: 12 and 15 fps are only
  affordable on stacks thin enough to touch fewer rows.
- **§1.2b's asset-table seam** moves with D23. The sentence §23.4 first quoted as "the
  manifest's asset table is that selector" was my paraphrase, not a verbatim line; the
  sentence actually amended is §1.2b's `main/assets/orb_assets.c/h` row ("…gain the
  manifest's asset table together, so resolver and writer cannot drift"), and it now carries
  the offer/declaration clause. §4.1's `period_ms` listing and §5's `set_beat` comment gained
  the same pointer so they cannot be read as the old ceiling rule.

### 23.5 Where it goes in the sequence — RULED 2026-10-15: split

The owner ruled the split. **Numbering corrected on the same pass: "P7" in the first draft
of this section collided with the ratified wasm3 tier at §8's table, so the scheduler is
P8.**

- **P6 — FORMAT 3 carries the element table.** Multi-app bundle, the legible element
  schema (identity, class, pixels, frames + loop, opacity mask, depth order, advance mode),
  the D29 gate at both ends, the flip under §20. The app still drives its own tick on
  today's single `period_ms`, so nothing here waits on the scheduler. R1 is answered inside
  this: the theme carries arrangement, in one shared schema, never the app's private
  dialect.
- **P8 (new) — the OS schedules the repaint.** The rate set in the manifest, the app's
  runtime ask, the measured pick and its hysteresis, the `adv` behaviour on the tick, and
  D16's beat delivery as its first commit. P8 owns the parts of D32 that need the delivery
  machinery the plan has deferred for want of a second tick-declaring app.

**Why R6 and R7 forced the split rather than merely recommending it.** Both rulings landed
on the scheduler side of the line: R7's set is a `.orbapp` manifest field touching
`orbapp.py`, `orb_app_manifest.c`, `disclosure()`'s priced number and the `BEAT_MIN_MS`
floor, and R6's advance mode is a compositor behaviour on the tick. Neither is a bundle
format question, and P6 has enough of those. **Neither freezes a row shape either:** the
manifest rides `abi_min`/`abi_max`, and an element table gains columns the way the class
enum gains entries — append-only — so P8 can add what it needs without a format bump.

### 23.6 Where every open question landed, and what P6.1 still owes

- **R2 — RULED with D26's amendment** (§23.9): a bundle whose index names an uninstalled app
  installs, and the picker prints the intersection. **R3, R4, R5 — RULED 2026-10-15 with the standing recommendation** (§23.8): subset
  bundles are legal, the identity rule stands, and the flip lives in a sixth top-level row
  named THEMES. All eight questions D32 raised are answered.
- **P6.1 first commit LANDED 2026-10-15:** the element schema itself — `ELEMENT_FIELDS` with
  its class/flag/bound vocabulary now lives in `theme_schema.py`, checked by
  `tools/host_theme_elem_test.py` (46 checks, 14 mutants caught, class enum linted against
  `orb_assets.h`). 17 fixed-width columns, so a later schema appends past `scale16` without
  a format bump.
- **P6.1 second commit LANDED 2026-10-15 (`76bd1cd`):** the FORMAT 3 bundle writer and its
  host reader — `tools/orbbundle.py`. FORMAT 2's 128-byte header with FORMAT/ABI stamps
  swapped and nothing widened; a slug-sorted index of 13-field records and one
  self-describing legible blob per app in the geometry region; sector-aligned banks
  byte-identical to FORMAT 2 payloads, offsets derived by walk and never stored. D29's
  gate opens here (region under 60 KB, file under 4 MB, refusals in the sentences the
  installer will repeat). `tools/host_theme_format3_test.py`: 43 checks, 15 sentinels,
  the two inner guards pinned by re-stamped-region rows; mutation harness catches 12/12.
- **P6.1 third commit LANDED 2026-10-15:** the firmware's parse mirror. `main/art/orb_bundle.c`
  checks header, region, index, blobs, banks and sortedness in `read_bundle()`'s order, its
  refusal sentences byte-identical except the two labeled header-wording pairs the suite
  pins. The u16 count cap and the check_slug rule now bind at read time on both sides;
  equal neighbouring slugs die like a shuffle does. `orb_theme.c`'s format gate names a
  FORMAT 3 bundle for what it is — a valid header gets the bundle sentence, a broken one
  the bundle reader's own reason, and the 128-byte torn-header check stays one rule for
  both formats. `tools/host_orb_bundle_c_test.py` compiles the shipped C file with host
  gcc against the writer's own bytes: 147 checks, 29 vectors, 21/21 mutants caught, the
  host_orbapp_reader_test.py discipline. What P6.1 still owes is P6.3's streaming install
  (banks verified as they arrive, the same `bank_check` rule), and the door itself flips
  with THEMES (P6.4).
- **P6.2 LANDED 2026-10-15:** the budget gate at both ends, plus §21's deferred bound.
  `orbbundle.check_budget()` states the two INSTALL sums once — region against `GEOM_CAP`
  (61,440 B, the tables between slot `+0x1000` and `+0x10000`) and pixel payload against
  `SLOT_ART_CAP` (4,128,768 B, `ORB_THEME_SLOT_CAP`) — `== cap` accepted, refusals ending
  in `copy_into`'s own sentences. It replaces the writer's two file-shape checks: the old
  geometry line refused a legal `== cap` region by the 128-byte header's worth, and the
  old file-sum line accepted a bundle whose installed art overran — the §21 bug, caught on
  themes before it could ship. `parse_header3` and `orb_bundle3_hdr_parse` call the pair
  at the header, before the name or a streamed byte, so forged sizes meet the same words
  on both readers. `orbtheme.write_container` and the composer's `writeContainer` take the
  FORMAT 2 bound (§21, paid), and `host_sd_test.py` gained the bundle-reader link stub its
  lifted door has needed since P6.1. Suites: format3 **52 checks, 22 refusals, 0 failed**;
  parity **167 checks, 37 vectors, 24/24 mutants**; `mut_bundle.py` **16/16**; the C u16
  mutant retired — the gate speaks first now, and vector 5 pins that order. av-kit
  untouched; bench items owed by P6.3 unchanged.
- **R6 — RULED 2026-10-15.** An animation carries its frames and **no rate**: no fps, no
  per-frame delay. Playback rate IS the rate the OS picks for that stack, so one tick
  advances one frame. Consequences at §23.7.
- **R7 — RULED 2026-10-15.** The manifest carries an **explicit set** of acceptable rates.
  The OS attempts the highest rung it can achieve that is no greater than what the app
  asks for; if the ask cannot be fulfilled at all, it runs at the set's nominal minimum.
  Consequences at §23.7.
- **R8 — RULED 2026-10-15: split.** P6 is the bundle and element table; the ladder and the
  picker are **P8** (the draft's "P7" collided with the wasm3 tier). Recorded at §23.5.

### 23.7 The consequences of R6 and R7, as ruled

**R6 retires every rate field the kit carries today.** `gif_delays` (the per-frame delay
table), `bg_fps`, `bg_every`, `tourbillon_fps` and the sweep/`tick_rate` pair that
`orbtheme.py`'s `THEME_FIELDS` carries all stop meaning anything: frames are data, and the
stack's picked rate is the only clock. The element row keeps `n_frames` and the loop rule;
it loses the delays. av-kit re-baked to FORMAT 3 therefore loses its per-element timing,
which is the sharpest thing this ruling costs, and it shows up as a question at P6's
re-bake: a watch whose hands want 1 Hz and whose seconds carriage wants 8 fps cannot get
both, because one app stack gets one rate. A theme wanting both needs either two apps or a
rate exception, and the advance-mode field below is where an exception would be recorded if
the owner ever wants one.

**R7 needs two manifest numbers, not one.** The declared **set** bounds the rungs the OS
may pick (`{4,8,12,15}` is four u32s or one bitmask), and the app's **ask** — the runtime
request `set_beat` already carries — names what it wants right now. The pick rule is then
mechanical: highest rung that is achievable and not faster than the ask, else the set's
lowest rung. D16's install-time price reads off the set's top, so the ladder the owner
consents to is the whole reachable range and not one number.

**The set's floor and D16's floor disagree, and that is a measurement P8 takes.** D16's
3000 ms floor was priced against a whole-dial commit pass at 185 ms; a 12 fps rung is
83 ms, which the shipped carriage cannot flush at all (§5: mean flush 138 ms, and the
carriage alone force-marks ~255 rows). So 12 and 15 fps are reachable only on thin stacks
or on repaints that stay inside a damage rect — and the row-counting pick at §23.2 is what
decides, on the bench, which stacks qualify.

**`bank` is not an animation.** It is indexed "one plate per value" (`orb_assets.h:75`), so
its frame is app state, and R6's OS-advance rule would march a date wheel on a clock the
app wanted to own. The element row therefore carries an advance mode — OS-advanced or
app-chosen — and R6's ruling is what forces the field to exist.

### 23.8 A correction to R5, and the recommendation on R2-R4

**R5 as drafted named a page that does not exist.** It offered "THEMES beside APPS, or
under SETTINGS". `menu_view.c:512-525` gives the top page five fixed rows — TZ, DISPLAY,
PERMISSIONS, APPS, ABOUT — and no SETTINGS among them; `PG_DISPLAY` holds the two idle-dim
settings, and `PG_N` stops at `PG_ABOUT` (`menu_view.c:70-81`). The real choice is a
**sixth fixed row** or a sub-page hung off DISPLAY. The recommendation is the row: D30 makes
a flip a daily action, and a daily action two taps deep under display settings is a feature
that stops being used. A sixth row costs one knob detent and one walk case.

**R2/R3/R4, recommended together.** A bundle is a SET of per-app arrangements, each
independently absent. An index naming an app that is not installed is not damage — it is a
theme covering more than the board has, and `NO_SLOT` already describes that state without
an error. So install it, resolve the intersection, and print "covers 3 apps, 2 installed"
on the picker so the owner knows what the flip changes. Subset bundles are legal for the
same reason: D31 lets a silent app fall to its own default, so a clock-only theme over
three installed apps is a complete design, not a partial one. Keep the identity rule:
`theme_id = hex(sha256(name))[:12]` (`orb_theme.c:329-342`) addresses the bundle, and the
index addresses the app inside it, so no second identifier is needed.

**What all eight answers point at.** A theme is a set of per-app arrangements, each
independently absent, each with a declared advance mode, and the OS owns the one clock. That
retires the last of the clock's privileges from the theme format, and it makes
`theme_schema.py` the file that defines what a theme IS: one schema, every app, no dialect.

### 23.9 The amendment wording, as applied

The text below is what went into §0 on 2026-10-15, kept here so the diff is reviewable
against the reasoning. The owner approved all four edits as written, **including the D26
sentence that rules R2**: a theme section naming an uninstalled app installs, and the
intersection resolves. **R3, R4 and R5 remain recommendations awaiting a word** (§23.8).

**D23 — replace only the second sentence, "The *named slots* live in the manifest's asset
table, owner-scoped as `<slug>/<name>`, with `global/<name>` for the frozen set.", with:**

> The *named slots* live in the manifest's asset table, owner-scoped as `<slug>/<name>`,
> with `global/<name>` for the frozen set, and that table is the app's **offer**: what it
> *can* paint. Since D32 the theme's per-app element table is the **declaration**: what is
> present, in what order, with what pixels. Offer and declaration are checked against each
> other at install in both directions, and every slot the theme does not name stays silent
> on the app's own default (D31).

*D23's rest survives untouched, including "A PR promotes a class, never bytes" — and the
append-only rule now covers element columns as well as class enum entries.*

**D26 — replace the whole cell with:**

> **Refuse at install, in both directions.** Content an app declares required and no theme
> supplies is a refusal, and so, since D32, is a theme whose element table names a class or
> element the installed app cannot paint: an app cannot promise to draw a thing it was given
> no instruction for. The owner learns both on the page that already lists refusal reasons,
> not after an activation that shows nothing. A theme section naming an app that is **not
> installed** is neither — it installs, and the intersection resolves (§23.8, pending R2).

**D16 — replace the cell's third sentence, "The manifest's `period_ms` (§4.1) is the
**fastest** beat the app may ever run; `set_beat(period_ms)` may only slow from there (and
off: `0` = no ticks until the next `resume`), never below it, so the owner sees the real
cadence cost at install and an app cannot grab the shared beat the §6 cadence findings
price.", with:**

> The manifest's `period_ms` (§4.1) becomes the **ask** — what the app wants right now,
> adjustable at runtime through `set_beat` as before — and the manifest additionally carries
> an **explicit set** of acceptable rates (D32, R7). The OS picks the highest rung it can
> achieve that is no faster than the ask, and falls back to the set's floor when the ask is
> not achievable at all, so the owner sees the whole reachable range at install and an app
> can neither grab a rate the set forbids nor invent one. `BEAT_MIN_MS` applies to the floor.

**And D16's carousel paragraph is now wrong, and this is the one substantive correction.**
It reads "the shared beat runs at the fastest active `set_beat` — a 4 fps theme and a 15 fps
theme on the glass at once (carousel transition) cost 15 fps until the swap settles". Under
D32 there is no per-app beat to share: the OS owns one flush cadence, and each stack gets its
own frame *advance* on top of it. The cost the paragraph priced survives in a different form
— the flush still runs at the fastest live requirement, so the §6 cadence-collapse guard
still measures exactly what it was written to measure — but the mechanism it describes is
gone, and the row must say so or the next reader will look for a shared per-app beat that
will never exist.

**§1.2b, and the three in-row pointers.** The seam sentence gains "…the manifest's asset
table is the offer; since D32 the theme's element table is the declaration, and the
compositor reads the declaration." D16, D23 and D26 each gain a trailing clause: *"Amended by
D32 (§23.4): the manifest table is an offer, the theme names what is present, and the beat is
the OS's pick from a declared set."*

### 23.10 The element-table rulings, as given 2026-10-20 — A through H, all closed

D31's seam (`orb_elems.c/h`, 981a8ad) made the resolver real; the eight open questions about
what it answers were put to the owner and all eight came back. Recorded here as the authority
the following commits implement.

- **R-A (kind/src columns): ruled append.** The element row grows `kind` and `src` after
  `scale16` — 19 words, one u32 per column, exactly the append §23.5's header comment
  promises. Both belong to a BANK row; `check_element` refuses a non-zero one on any other
  class, in the same shape as the radius-on-a-text-row rule.
- **R-B (the frame-to-value map): ruled as the source's domain, not a carried figure.** No
  `value_min` column: `theme_schema.CLOCK_WINDOW_DOMAIN` names each fixed calendar source's
  (min, count), a window row driven by one must carry exactly that many plates, and the
  device re-checks the same table at adopt (`orb_clock3.c` mirrors it, suite-pinned). The
  §25.6 refusal to trust a carried minimum stands: a month window is twelve plates because
  a year has twelve months.
- **R-C (carriage and second hand): ruled two objects, both drawn.** The owner's model: the
  tourbillon is a second hand with a per-second rotational delta, a start orientation and a
  pivot; the escapement inside is the frame animation. A theme may carry `hand/2` and
  `hand/5` at once; the carriage's own row geometry (`x/y/pivot/degrees`) places it, and
  its frames animate at the carried `tourbillon_fps`. The capacity refusal stands: more
  frames than `CLK_TOURB_MAX` names a bank the dial holds no room for, and names it in words.
- **R-D (order for complications): ruled a z-bucket, the window's `first` semantics.**
  0–4, lower paints first — the row's `order` lands in the existing bucket, not a free sort.
- **R-E (scope): ruled everything in scope.** The dial draws every class it offers; the
  offered set is the app's manifest, so what a given app cannot draw is its own refusal,
  not a hole in the schema.
- **R-F (the failure strategy): ruled refuse-whole.** Any element that cannot be drawn —
  a missing asset, a refused class, a contradicted table — refuses the whole flip, and the
  app draws its default: for the clock, the digits. A half-drawn theme is wrong pixels,
  which is what D26's direction exists to refuse.
- **R-G (the tourbillon tempo): ruled to keep the wall sampler.** The frame swap rides the
  OS beat the carriage already had; the row's `degrees` is the start orientation. No new
  column, no new timer.
- **R-H (verification): ruled bench-verified.** A host suite proves the logic; the proof of
  the drawing is a boot log on orb-B (heap delta quoted, the §16 rule) and the owner's eye
  on the glass. The bench theme is hand-built with `tools/orbbundle.py` — the seam is not
  allowed to pass only on synthetic goldens.

The one consequence the rulings do not state but force: §23.5's append-with-no-format-bump
promise only holds if the reader learns the row stride from the blob itself, so `blob_check`
(orbbundle.py, orb_bundle.c, the JS baker's reader leg) now derives the element row width
from the blob's own length equality. A stride of 17 — every bundle baked before this commit —
reads with `kind` and `src` as the zeros those columns were written after; a stride below the
dialect's floor refuses as the torn file it is; the GEOM_ABI word stays 3, as §23.5 said it
should, because the length equality is the guard the format word no longer has to be.

### 23.11 Slice 2: the drawing projection — carriage, windows, and the two doors' shared words

The rulings A–H above are now code on every leg. `orb_clock3.c` stops refusing hand slot 5 and
class bank and projects both: a carriage row fans out into the theme's `tourbillon[]` (one
record per plane, the ROW's geometry shared, so any frame rotates about one pivot and dirties
one box), and a BANK row on a fixed calendar domain projects into a `clk_comp_t` whose count
and `value_min` come from the C mirror of `CLOCK_WINDOW_DOMAIN`, never from the row. R-D lands
as written: the row's `order` IS the window's z bucket, refused past the dial's five layers.
R-G keeps the wall sampler; the row's `degrees` rides a new final field on `clk_theme_t`,
`tourbillon_start`, appended last so every positional `.h` initializer ever printed still
lands field for field. `clk_comp_t`/`clk_aux_t` and the `CLK_*` vocabularies moved from
`orb_theme.h` to `clk_types.h` — the projection fills them and must compile on a host.
`main/CMakeLists.txt` registers the seam, `art/orb_elems.c`.

The ruling's runtime consequence: R-C's two drawn objects replaced the tourbillon's
pixel-swap of the second-hand layer. `clock_view.c` gives the bank its own image object
(`s_car`), created under the complications, turned by the seconds angle plus the start
orientation; the chord model keeps its own case (carriage alone) and degrades to the box
union whenever a needle or shadow shares the angle. A FORMAT 2 tourbillon kit would read
differently (its .h's comment said the swap) — no shipped or installed theme carries one:
the av-kit pair is `tourbillon_n 0`, and the kit3 carriage source was never flashed.

The two doors keep their shared sentences and gain one honest split: `--from-bundle` rebuilds
a carriage into the .h it can carry and refuses a non-zero `degrees` and any BANK row in words
that name the PAIR's limits, not the theme's; the device projects both. The suite battery for
it forges the pair bundle plus three carriage planes and twelve month plates and pins the
projected record field for field; the mutation battery grows three guards (slot bound,
capacity, scalar-pair) and the domain mirror is pinned against `theme_schema.py` itself.

Refusals this slice adds at the device door: hand slot 6 and beyond; carriage scalar and row
disagreeing; more frames than `CLK_TOURB_MAX`; a frame window running off the catalogue; kind
other than window ("the element row carries plates and a box"); src the dial cannot drive
(battery, reserve, text, value — R-F refuses the flip rather than ship a comp that draws
nothing); a static window naming more than one plate; a domain count lie; an order past the
buckets; a caller with no comp table; more comps than the table holds. `CLK_FLAG_UNDER_DIAL`
stays 0 by construction: the bank gate costs every plane past the plate at w*h*3, so a FORMAT
3 tile is always the runtime-composited kind. R-B's other edge: `comp_value` now gives
`CLK_SRC_NONE` the value zero — a static window is one plate at frame 0 — where it once refused
the source; `host_comp_math_test.py` pins both halves of that move. The loader prints the
projection it installed ("projected into a dial: N complication rows, tourbillon_n N @ N fps
start N"), the line the bench reads off the boot capture. `tools/bench_d32_bundle.py` builds
R-H's bench theme — av-kit's own art plus an eight-frame openwork carriage at 45 degrees and a
twelve-plate month window at bucket 0 — and the shipped projection parses it field for field on
the host before the radio carries it. `host_clock3_test.py` 239 checks + 3 new mutants,
`bake_clock.py` refusal vectors 18, `host_comp_math_test.py` 5933 vectors, orbelems 560,
orb_bundle parity 333, the schema's own selftest, and the firmware build all green on this
commit. The bench ran R-H on orb-B (`tools/bench_d32.sh`, 2026-10-20): the store door took
the bundle and answered `reboot:none`; the flip landed it — press to reboot boundary 1 s —
and the boot log printed the projection verbatim, `bundle "d32-bench" projected into a dial:
1 complication row, tourbillon_n 8 @ 12 fps start 4500`, over a 304 ms refill of the same
1,961,984 B the lazy arena had just checksummed. PSRAM free moved 7,915,084 → 5,501,436
across the flip: the refill the flip is supposed to make, plus the face's LVGL objects —
the store before it moved nothing. The dial ticked a minimum 6 fps for 30 s on the carriage
face (flush-bound, as the base av-kit face is: the 12 fps frame swaps drop frames, they do
not stall), and `sd/default` put the board back. The month window and the carriage turned on
the glass; `sd/flip` refused a never-stored id in its own words when the first bench draft
skipped the store press, which is the refusal the script now asserts.

## 24 — P6.3 as ruled option A: the refill, the light, the word, the stream — 2026-10-19

The owner's ruling closed §20.4's blocking question before a line of ping-pong was
written. **Option A: keep the default where the flash puts it, defer the ping-pong, and
land the rest of P6.3.** What follows is what that bought, what it cost, and what it left
owed.

### 24.1 Why the ruling was needed: the hole §20.4's own sentence papers over

§20.4 line 2569 asserts "the mmap fallback needs no such protection" and leaves the
mechanism out. `orb_theme.c`'s `use_baked_in()` names it: the card-less default reads
geometry from the compiled `clock_assets.h` and **pixels from partition offset 0**.
`CMakeLists.txt:76-101` flashes `clock_assets.bin` at that same offset 0, and
`SLOT_A_HDR` is 0x0 — offset 0 is inside slot A's region. Making both slots ping-pong
install targets erases the only copy of the factory pixels the board holds, and the
card-less fallback dies in the commit that enables the second install.
`tools/host_tz_test.py:1164` pins D13's sentence and `install_target()`'s hardcode today
precisely because the bench found the first version of this bug for real.

The four homes considered, with numbers measured on 2026-10-19 rather than argued:

| Home | Verdict | The number that decides it |
|---|---|---|
| App image DROM, compressed | Fits; declined | `gorb-os.bin` 1,565,728 B in a 2,097,152 B slot = 531,424 B free. The default bank is 1,173,563 B raw and **250,968 B at DEFLATE-9 (21.4%)**. Price: 280 KB of OTA headroom and a decoder IDF v5.4 does not ship (no `esp_zip`, `zlib` or `miniz` among its 106 components). |
| `assets`, as a permanent region | Does not fit | Default plus two 4 MB slots is 9,175,040 B against an 8,388,608 B partition. Shrinking the slots drags D29's cap through writer, reader, `orbbundle.py` and this ledger. |
| `apps`, as an app container | Refused twice | P4's format rejects art bytes (`orb_app_install.c:291`), and `APPS_SLOT_STRIDE` is 266,240 B — 4.4× too small. |
| The card | Circular | A card-resident default cannot guard a card-less boot. D14 refused card-at-boot; §20.1 measured the card path at 217–307 KB/s against the 6.5 MB/s a frame at tempo needs. |

So the default stays at offset 0, the ping-pong waits for a home for the default that
does not steal a slot, and §20.4's sentence is corrected rather than left standing.

### 24.2 What landed

- **Mechanism B lit.** `art_bank.h`'s `ORB_ART_MECH_B` is 1, and §20.4's rule that the
  define and `tools/host_art_residency_test.py`'s pin move together held: the pin moved
  in this commit, and the mirror gained a REFILL family that could not exist while the
  define was dark.
- **The boot refill, fused.** `art_bank_fill(offset, bytes, verify, expect_crc, &ms)`
  gates on free PSRAM, allocates, and reads, copies and CRCs in one loop. A corrupt slot
  returns `ESP_ERR_INVALID_CRC` with the arena freed, so damage cannot reach the paint
  path. `adopt()` calls it, and `slot_verify_pixels()` left the boot path: the pre-D30
  boot passed over the slot twice, once to prove it and once through the map to draw it.
- **The primary bank has two forms.** `art_bank_ptr()` hands out either base, which is
  §3.3's one-accessor promise extended to the dial's own pixels. An arena primary bills
  the DROM window nothing (`art_pages_accounted()` gates on `s_map`), and
  `orb_art_resident_count()` still counts it. The card-less default calls
  `art_bank_map_at_0()`, which ignores the define on purpose — that is D13 as ruled.
- **The `staged` word.** NVS key `theme_staged`, marked before the first erase and
  cleared when the header lands, on both install paths. Boot clears it the first time it
  finds the header the marker was waiting for, by hashing the committed slot's own name
  back to the id it holds. `/api/v1/sd` answers `staged_id`/`staged_why` beside the
  damage pair, with the refill figures as `refill_ms`/`refill_bytes`. It is a witness and
  never a pending operation — the distinction that lets it exist under D13's own
  reasoning about the key D13 deleted.
- **Streaming FORMAT 3 ingest.** `orb_theme_install_bundle(id, why, whysz)` reads the
  128-byte header, then the region alone (≤60 KB, PSRAM), validates it through
  `orb_bundle_parse_region()`, moves the banks with `orb_bundle_rebase()`, and streams
  each bank chunk-to-partition with its CRC accumulated on the wire and settled against
  `orb_bundle_bank_rule()` before the next section starts. Installed pixels are read back
  and checksummed from the partition, and that figure is the header's. Header last, slot A
  never named, `install_target()` untouched.
- **It stores, and does not choose.** The ingest never calls `orb_theme_set_live()`,
  because no compositor can draw a bundle yet. Boot answers `an app bundle this dial
  cannot draw yet` on the bundle's row instead of calling installed bytes missing (D26).
  `host_sd_test.py`'s `install_lint()` pins both halves.

### 24.3 The byte-layout ruling the ingest had to make

`tools/orbbundle.py` puts the region at file offset 128 and the banks at
`align4096(128 + geom_size)` — a base that moves with the table size, which is why the
writer's "+0x10000 + art_off" line is prose and not a formula. The slot puts both at
fixed offsets, so a record's `art_off` is an address that must be edited rather than a
length that can be re-based at read time. `orb_bundle_rebase()` shifts every record by
one delta, recomputes the region CRC over the edited bytes, and returns the file's old
base so the stream can seek by it. After the rebase the slot is self-describing: every
offset inside it reads slot-relative, which is what §22.1's third rule needs before
`--inspect` can answer with installed bytes.

### 24.4 Verification, and what it did not cover

`idf.py build` clean with no new warnings; `host_art_residency_test.py` green with the
moved pin and 16 of 16 mutations caught. `host_sd_test.py` green with its new lifecycle
pins, `host_tz_test.py` green (D13's table unchanged, as option A requires), and
`host_orb_bundle_c_test.py` green.

Corrected 2026-10-19 after §24.6's work: this paragraph said the P6.3 image was
1,569,936 B, 4,208 B over P6.2. That figure does not reproduce. `build/gorb-os.bin`
measures 1,568,912 B (0x17f090, 25% of the app slot free) on the P6.3 commit AND on this
tree with the two-pass rebase in it, so the restructure costs zero bytes and the earlier
number was taken off some other state of the tree. The claim worth keeping is the one
measured twice, not the one recorded once.

The gap that §24 first named is closed: `orb_bundle_parse_region()`,
`orb_bundle_bank_rule()` and `orb_bundle_rebase()` now have a parity family of their own
in `host_orb_bundle_c_test.py` — cases 70-85, 320 checks, 32 of 32 mutants caught — which
injects a container and asks the shipped reader for the installer's own calls in the
installer's own order. The suite no longer feeds it whole buffers only, so the streaming
door is pinned by shared refusal sentences and not by `install_lint()`'s call order alone.
Writing the family cost a rewrite of `orb_bundle_rebase()` into two passes: its comment
claimed a refused move leaves nothing half-moved, and the merged check-and-write loop did
not deliver that (§24.6).
`orb_theme_install_bundle()` had no route at this writing; P6.4 posted it (§24.8).

### 24.5 Owed, with the bench status that makes each one owed

The bench came up on **board 1 at 192.168.2.34** (`/dev/ttyACM0`, `44:BD:8D:78:26:18`);
board 2 was not reattached. The four `tools/m5_*.sh` runners read `ORB=${ORB:-
http://192.168.2.34}` as of this commit, where they had `192.168.2.32` hardcoded since
§19; the leases are static and the address moved anyway, so the override is the fix and
the new default is this bench.

1. **§20.5(2) refill timing — PAID 2026-10-19, on orb-A with the card in it: 182 ms.**
   `adopt()` printed `theme "av-kit" from slot-B (chosen): 1173563 B refilled to the
   arena in 182 ms`, and its neighbour line carries the same pass's own accounting:
   `1173563 B refilled to the PSRAM arena in 182 ms, checksum verified (7206536 B free
   after, 0 of 234 art pages)`. `/api/v1/sd` mirrors it exactly — `refill_ms: 182`,
   `refill_bytes: 1173563`, `source: "slot-B"`, `active: "av-kit"`. The figure lands
   inside §20.5(2)'s predicted 150–250 ms band rather than at its bottom edge, so the
   prediction is confirmed as a band and not retrofitted to the measurement. The fused
   pass is what the number is for: verify-and-draw in one read of the slot, and `0 of 234
   art pages` says the MMU path stayed untouched to get there.
2. **§20.5(3) power cut mid-flip — RUN 2026-10-19: the word is proven, and the pass
   line's second half is wrong about the design it is testing.** The cut was a real one:
   `/api/v1/reboot`'s 750 ms one-shot armed, and `POST /api/v1/sd/install?id=c38cd33b1c35`
   answered `{"state":"installing"}` 350 ms later, so rst landed inside the copy. The boot
   that followed answered `staged_id: "c38cd33b1c35"`,
   `staged_why: "pixels staged, never committed — the dial shows the previous theme"`,
   `damage_id: ""` — the witness is there, it is readable over the same route as the list,
   and it is not the damage word. **What it does not do is show the previous theme.**
   `source` read `"baked-in"`, `active` read `""`, `refill_ms` read 0, and the boot line
   was `no installed theme — drawing the baked-in bank`. The why's own sentence is
   therefore inaccurate on this firmware, and the reason is D13's single slot, not a bug in
   the staging word: `orb_theme_install()` erases slot-B to write the new commit into it,
   so an interrupted flip destroys the commit it was supposed to fall back to. Half of
   §20.4's amendment is now measured rather than argued — D30's flip is not a ping-pong, and
   the cost is that an interrupted flip is a fall-back-to-default rather than a
   keep-the-old-dial. P6.4's flip page owns that sentence: it must warn the owner that the
   dial can come back showing the factory clock, and `staged_why`'s text should say so.
   Recovery is proven in the same run: a clean re-install took 4406 ms, the automatic reboot
   crossed, and the next boot read `source: "slot-B"`, `active: "av-kit"`,
   `refill_ms: 182`, `staged_id: ""`.
   Scope note: this door is the FORMAT 2 `orb_theme_install()`, because it is the only theme
   install with a route. `orb_theme_install_bundle()` marks the same word at its own
   `staged_mark()` and remains uncut-able until P6.4 posts it, so the bundle half of this
   item stays owed. The FORMAT 2 dialect itself installed and drew fine on the P6.3 build —
   the strict bundle gate is at the bundle door, and P6.5 is still what retires the old one.
3. **§20.5(4) arena pin and refusal — the pin half needs board 2.** The refusal arm is
   host-covered (REFILL at bank+margin−1). Measured here against the live figure: av-kit
   at 1,173,563 B leaves 6,324,893 B free after the copy and the 2 MB margin.
4. **The ping-pong, and with it the amendment §20.4 asked for.** D13 stands as written.
   D30's flip is single-slot-B until the default has a home that does not consume one of
   the two slots, and §24.1's table says that home is not `assets`, not `apps`, and not
   the card. If it ever is the app image, the compressed bake is the shape and the OTA
   headroom is the price.
5. **The flashing that gates all four — PAID 2026-10-19, and it moved the blocker
   rather than clearing it.** The owner's call came: the attached board is the bench
   board, so `.orb-target` re-binds to it. The clone is now `orb-B`
   (`44:BD:8D:78:26:18`, `/dev/serial/by-id/…78:26:18-if00`, `192.168.2.34`); orb-A's old
   binding is saved at `/tmp/orb-target.orb-A.bak` for whoever drives that board. The
   gates ran in order and said so: `orb-B confirmed as orb-B (MAC 44:bd:8d:78:26:18)`,
   then `AUDIT OK`, after `--check` had first refused the stale image (`have=
   v1.1.0+bbaa036 want=v1.1.0+9e1fc27`) exactly as §18's note about configure-time stamps
   predicts. The image the audit accepted is 1,568,912 B, so §24.4's corrected figure is
   now the stamp-audited number and not merely a `build/` listing. `EXIT=0` at 16:50:07,
   and the boot log on the new firmware says `no installed theme — drawing the baked-in
   bank`, `art bank mapped: 1173563 B … from baked-in`, `art_refusals: 0`,
   `heap_psram 7,498,456`. Item 3's live half is paid by that pair: 1,173,563 resident
   inside 7,498,456 free is the sum §24.5(3) quoted.
   **Amended the same afternoon, twice.** First correction: this paragraph said the gate
   that remained was a card, not a MAC, and that held for about an hour. The owner attached
   the second board — Windows busid 1-8, COM4, `usbipd attach --wsl` — and it resolved to
   the bound MAC `44:BD:8D:60:80:88`: that is orb-A, and the SD card was already in its
   socket. The clone is bound to orb-A again (`/dev/ttyACM1`), and orb-A carries the audited
   image as `v1.1.0+3bb3799`. orb-B's stamp is `v1.1.0+9e1fc27`. The two app images are
   byte-identical — every commit between those stamps is docs-only — but the boards do not
   carry the same stamp, and a bench note must say which board said what. Second
   correction: orb-B's socket is no longer empty either. It now mounts the same SD32G part
   blank (`card_count: 0`, 29,807 of 29,808 MB free, rescan answers at the full 20 MHz), so
   the bench has two card sockets, and orb-B is the writable one for a bundle door that has
   no door yet.

### 24.6 The streaming door, under test — 2026-10-19

The door landed in §24.2 with no vector of its own. It has one now, and the first thing
the vectors found was a comment that overstated its function.

**What the family is.** `host_orb_bundle_c_test.py` gained `F_STREAM` and a probe
language, so a vector names the installer's calls in the installer's order: `region`
(the geometry region on its own, with the container's real length), `rebase[:<base>:<cap>]`
(the move to Slot B, with the capacity spelled when a vector is about the boundary),
`secdump` (what the records hold now), `recheck` (the edited buffer, through the door a
second time), and `bank:<n>:<mode>` (one bank across a wire, chunked, with the running
count and crc settled by `orb_bundle_bank_rule()`). Each mode breaks exactly one thing the
wire can get wrong: `FULL` honest, `SHORT` one byte fewer, `BAD` a corrupted running crc,
`LYE` a caller reporting a corrupt crc at a short count, `LYEC` the dangerous one — a
caller reporting the record's OWN crc over one byte short of it, which is what the count
clause in `bank_rule` exists for and nothing else watches. Expectations come from
`orbbundle.py`'s own parse of the same bytes, never from the C's output: a shared refusal
sentence is the claim, so the two sides may not grade each other.

**The two-pass fix.** `orb_bundle_rebase()` had one loop that bounds-checked a section and
then wrote its record. A bundle whose third section does not fit therefore left its first
two moved and its header untouched — the half-state the header-last rule exists to make
impossible, in the one buffer the installer still holds when it prints the refusal. The
function now checks every section, then writes every section, then recomputes the region
crc. Cases 84 and 85 pin it with a `secdump` after a refused move: the offsets on the
far side of a refusal are the offsets the container was baked with, unchanged.

**What the vectors say.** The claim is one rule and every case tests a corner of it:
everything the whole-buffer reader checks before a bank's bytes says the same sentence
through the region door, and the bank check itself moves onto the wire.

| Case | Bytes | The claim |
|---|---|---|
| 70-71 | the golden bundle; a single-section one | the region door accepts what the writer's reader accepts, and says what it says |
| 72 | clean, probes out of order | a bank settled with no region parsed is refused as out of order — `copy_bundle3()`'s sequence is law and not habit |
| 73-76 | clean, five wire faults | one broken parameter refuses a bank, in the writer's own sentence |
| 77-78 | one bank byte flipped (single-, then two-section) | the pairing: the region door ACCEPTS these bytes, the wire refuses, and 78 shows the first bank close clean before the second is refused |
| 79-81 | region crc, a lying art offset, a short file | checks that need no bank bytes still bite, in the same order, in the same words |
| 82 | the device's own move, `0x10000` | the rebased offsets, the recomputed region crc, the recheck that accepts, and a slot image the writer's own reader reads back |
| 83-84 | the cap at the byte and one under | the boundary is `art_off + art_size <= cap`, in both directions |
| 85 | a move that does not fit a two-section bundle | a refusal moves no record and re-checksums nothing |

**What it cost to get there.** The suite went from 167 checks and 24 mutants to 320 and 32.
Of the eight new mutants, six break a streaming guard alone — the forced `geom_off`, the
`banks_present` skip, the count clause, the whole bank rule, the slot bound, the region
crc — and two break the order of the rebase's work (the wrong record edited; the bank moved
before its bounds are known). The last one is the mutant the single-pass loop could not be
caught by, which is the plainest way to say why the loop changed.

**Still owed.** Real traffic on a board. `install_bundle` has no route until P6.4 posts
it, so the door has never run on flash: the 60 KB PSRAM region buffer's failure path, the
chunk loop against a real card's read speed, and the `staged` witness that a cut power is
supposed to leave behind are all §24.5's, unchanged.

### 24.7 The bundle door's refusal, on hardware — orb-B, 2026-10-19

The bench work §24.5(5) unblocked turned out to be smaller than the paragraph above
promised, and the ledger needs that said plainly. Three things I had offered as available
are not:

- **No route posts `orb_theme_install_bundle()`.** Grep is unambiguous: the function has no
  caller outside its own definition, and `orb_bundle3_hdr_parse()` has exactly four call
  sites, all inside `orb_theme.c` — `hdr_parse()` (the upload door's refusal, measured
  below), `card_check3()` and the serial read inside `orb_theme_install_bundle()` itself,
  and `orb_theme_boot()`'s "installed but not drawable" detection. The streaming ingest
  cannot run on flash until P6.4, card or no card.
- **No FORMAT 3 fixture exists, and inventing one is P6.5's job.** `write_bundle()` has no
  production caller — `bake_clock.py` calls `orbtheme.write_container()`, and the only
  Python that calls `write_bundle()` is the two host suites and `mut_bundle.py`. av-kit's
  facts are all present in the FORMAT 2 blob (3 hands with pivots and radii, 5 tourbillon
  entries, 15 bg frames, 2 complications, 185 bank rects, the sweep scalars), but the class
  assignment, the bank-span arithmetic and the tourbillon fan-out are the reverse path's
  design decisions, ruled as **P6.5**. A hand-written fixture would be an undocumented
  convention inside a ruled slice, so the right output here is the open decision, not a file.
- **No MSC path.** `docs/history/usb-sd-msc-plan.md` is a plan and `main/` has one comment
  mentioning it, so the card is not reachable from a host except through the upload door —
  which refuses FORMAT 3. The two blockers are the same door, which is why item 1 below
  replaces the streaming run rather than preceding it.

**What the door does answer, measured.** Four files at `POST /api/v1/sd/theme` on orb-B
(`v1.1.0+9e1fc27`, blank card), each refusal read twice for reproducibility:

| File | Body | HTTP | The sentence |
|---|---|---|---|
| `orbbundle.write_bundle()` output, untouched | 8,192 B | 422 | "that is a FORMAT 3 app bundle; this firmware installs single-app themes only — update the dial to load it" |
| same, one byte torn inside the geometry region | 8,192 B | 422 | the same named sentence — the header is what the door reads, so region damage is invisible to it |
| same, one byte torn inside the 128-byte header | 8,192 B | 422 | "theme format this firmware cannot read" |
| `orbtheme.write_container()` output, a real FORMAT 2 file | 1,177,659 B | 200 | stored — the dialect is not retired until P6.5 |
| `assets/clock_assets.bin`, a headerless bank blob | 1,173,563 B | 422 | "not an .orbtheme file" |

Three things worth keeping from that table. The card is **unchanged after every refusal**
(`card_count`, `free_mb`, `uploading` identical before and after; the scratch file is
deleted). The refusal is honest in D26's sense — the owner's next action is in the sentence,
in all three arms. And a refusal costs **the transfer and nothing else**: the door's own read
is 128 bytes, so the 8 KB probes came back in 0.09–0.22 s, and the 1,173,563 B headerless
bank took 8.5 s — the whole radio time, and not one byte of install work. httpd has received
the body before the door looks at it, so a page that could know the format first should say
so; that is P6.4's question in the open decision below.

**A comment that said the opposite, now corrected.** `orb_theme.c`'s gate carried "a damaged
one must hear the bundle reader's own reason, not the generic line". Row 3 above is the
refutation: `orb_bundle3_hdr_parse()`'s reason is computed and discarded, so a torn bundle
header gets the generic sentence. This is the second comment in three days that overstated
what its code does (§24.6's was `orb_bundle_rebase()`'s). The comment now states the measured
behavior and the reason it is the safe direction: the named sentence promises "update the
dial to load it", and that promise must not be made about bytes whose checksum failed. **No
code changed.** The rebuild is the same 1,568,912 B, and the only differing bytes are the two
places a rebuild always moves — the descriptor's build timestamp (`0xb0`–`0xcf`) and the
trailing image hash (`0x17f06f`–`0x17f08f`), 65 bytes in all. My first draft of this paragraph
said "byte-identical", which the `cmp` refuted; the claim that survives is the one measured.

**The open decision this leaves, for P6.4 to answer.** §24.6's claim is that the install door
refuses a bad bundle *before erasing slot B* — the `try_id`/`try_why` path, D11's way of
keeping a refusal honest — and that claim still has no vector on either side of the wire,
because there is no door to post it through and no FORMAT 3 file to send once there is. It
splits into two, and both belong to whoever builds P6.4's page: does the page read the format
word before uploading, and does the upload door's refusal path leave an install-shaped `try`
witness at all? The second half is already answerable on the host (the refusal path never
calls `try_note()` — that lives on the install side), and if a page relies on the sentence
appearing on the row it presses, that is wrong today. P6.4 must decide which door owns the
format check, not inherit this one by silence.

**Bench state after this run, so the next entry starts from facts.** orb-A: bound, flashed,
`v1.1.0+3bb3799`, card mounted with FORMAT 2 av-kit and av-kit-b chosen (`source: "slot-B"`,
2,976 pages). orb-B: `/dev/ttyACM0`, `v1.1.0+9e1fc27`, card mounted with one FORMAT 2 theme
(av-kit, stored by this run's accepted upload; **nothing chosen** — `live: default`, slot B
unwritten, so it stays the clean board for a first real flip). RSSI −78, and its WiFi OTA
reaches `final 100%` with no reboot while orb-A's reboots; orb-B is on the older stamp, which
is the one difference between them that could explain it. Note the asymmetry before anyone
blames the radio: the OTA that would fix orb-B's stamp cannot be trusted on orb-B, and the
board the radio can be trusted on already has the stamp. Serial is the way.

**Still owed by §24.5, restated.** Item 3's pin half is owed because it needs board 2 on
*internal* heap with no arena — orb-B now has a card, so it is no longer that board, and
neither attached board is uncarded any more. That leaves: the streaming ingest's real
traffic (P6.4), the cut through `install_bundle()` (P6.4), and the fixtures (P6.5).
Nothing left in §24.5 is bench-available. (P6.4 landed the same day, §24.8: the route and
the door exist now; the traffic and the cut became flash-available, not code-blocked.)

### 24.8 P6.4 lands: the flip door, its worker, and the sentence §24.5(2) owed — 2026-10-19

The open decision §24.7 left — which door owns the FORMAT 3 check — is answered in code,
not in prose: **the device's door owns it, and the page reads no container bytes.** The
rule lands on R4's own technique. `hdr_parse()`'s FORMAT 3 refusal is now one named
constant, `THEME3_REFUSAL`, and the doors that can store a bundle compare it by POINTER.
A caller that cannot install bundles (the picker, the boot slot reader, the FORMAT 2
install door) receives the sentence as text and behaves as it did. A caller that can —
the scan's list pass, the upload door — sees the sentinel pointer and dispatches to
`card_check3()`, the install door's own rule, so the same container meets the same
sentences through either door and no rule is written twice.

**What changed, per surface:**

- `GET /api/v1/sd` rows carry `fmt` (2/3, 0 unreadable) and `sects`, and the base carries
  `bundle_ms`/`bundle_bytes` — the last streaming store's figures, timed like `refill_ms`,
  so M6(1)'s copy rate is reachable without a serial cable. That closes the lesson
  §24.6(5) learned about what gates a bench. The handler's bound comment is recomputed:
  ~362 B a row, ~940 B base, worst case ~5.6 kB inside the 6,144 B static.
- `POST /api/v1/sd/theme` stores a well-formed FORMAT 3 bundle. Before the scratch is
  filed under the hash of its header name: the header through `card_check3()`, the
  region through the shipped `orb_bundle_parse_region()`, and the art streamed and
  checksummed against the header's figure — `verify_bundle3()`, the twin shape of
  `verify_container()`, `ensure_chunk()` reserved inside it (the measured bench bug the
  P6.3 comment records applies to any bare-open reader, FORMAT 3 included). The
  duplicate check compares the identity tuple with `fmt` included: a FORMAT 2 and a
  FORMAT 3 under one name are different themes, refused without `?overwrite`. Per-bank
  rules stay the install's debt: the door checks the region and the art sum, the same
  split `read_bundle()` writes against.
- A torn FORMAT 3 header keeps the generic line, exactly as §24.7 measured. The reader's
  reason propagates only after its self-checksum has settled, so the format word a
  refusal names is always a verified word. The new `host_sd_test.py` rows pin that order
  from both directions — §24.7's table row 3 is a pinned vector now, not prose.
- `POST /api/v1/sd/bundle?id=X` calls `orb_theme_post_bundle()`: the same queue as the
  FORMAT 2 install, the same `try_note` before the queue and on the refusal, and no
  reboot — a stored bundle changes nothing the dial draws, so rebooting would show the
  owner the same clock and bill them a boot. The response says `"reboot":"none"`. This is
  the first live caller of `orb_theme_install_bundle()`, five commits after it shipped.
- `scan_entry()` lists a verified bundle `ok:true` with its header name and hashed id,
  never `active`: nothing draws a bundle until P6.5's reader. The page marks such a row
  `app bundle of N apps`. A misnamed bundle keeps the filename stem as its address and is
  refused, the same rule FORMAT 2 rows follow.
- `orb_theme_delete()` falls through to `card_open_verified_id3()`: what can be listed
  and installed must be deletable from the page, or the owner needs a card reader — and
  this host has none (`lsblk`: four devices, none an SD reader; the card is device-only
  media, which is also why the upload door had to open for the bench to run at all).
- The `/themes` page gained the Store button and §24.5(2)'s owed sentence on both confirm
  doors, install and store alike — a power cut during the copy brings back the factory
  clock, and re-doing it recovers. `STAGED_WHY` itself changed from *shows the previous
  theme* to *shows the factory clock*: §24.5(2)'s cut measured the boot that followed, and
  the old text described a fall-back the single-slot design does not have. install_lint
  pins the new substring so it cannot rot back.
- `slot_read()` gained the explicit belt `hdr_parse(...) || s->h.fmt != THEME_FORMAT`:
  boot's bundle-detection branch depends on `b.valid` staying false for a FORMAT 3 slot,
  and that one read decides it. A mutant deleting the guard reddens the lint.

**The suite paid for the stub's retirement on its own terms.** `BUNDLE_STUB`'s comment
said to replace it if any lifted caller ever fed the reader FORMAT 3 headers; that caller
now exists, so the harness compiles the REAL `orb_bundle3_hdr_parse()` lifted from
`orb_bundle.c` (with `b32` and `reject` and the real `orb_bundle3_hdr_t`). The word-index
enum is not duplicated — `orb_bundle.c` declares the identical anonymous enum, and C
forbids one enumerator twice in a TU — so `caps_lint` compares the two enum blocks as
text every run: drift would silently read FORMAT from the wrong word and green through a
dead gate, and it cannot any more. New rows: the writer's own header returns the sentinel
and `r3ptr` pins the POINTER itself (a copied literal reddens it); torn-header, format-4,
wrong-abi and over-budget headers all answer the generic line at the FORMAT 2 gate while
`r3why` rows pin the reader's own refusals directly — the two-sided pin §24.7 asked for;
`r3fields` pins every shared tuple field against the values `pack_header3()` wrote,
because the duplicate check compares exactly those words. Suite: **157 ok rows, 0
failures; 12 new mutants, 76 of 76 caught.** Two of the new mutants survived their first
draft — bare words survive in comments and argument lists when the wiring is deleted —
and the checks now pin the route-table line and the JSON format string verbatim, so both
bite. The lift fix that took two tries is recorded here because both failures were mine:
a `+ ";"` on a typedef whose regex already ends in one, and a multi-line comment cut
mid-stream by a line-based lift regex, each landing as a compiler wall rather than a
silent hole, which is the point of lifting loudly.

**`tools/mk_bundle_fix.py` — a bench driver, labelled as one.** §24.7's blocker "no
FORMAT 3 fixture exists, and inventing one is P6.5's job" stays true for the PRODUCT
re-bake; the bench no longer waits on it. The tool turns the real FORMAT 2 av-kit into a
FORMAT 3 bundle whose art bank is the source's art bytes verbatim — measured run:
1,173,563 B source art, 1,173,755 B of bundle art across two sections, 1,181,755 B file —
so M6(1) and the M6(3) bundle cut move av-kit's own pixels at av-kit's size. The element
tables are synthetic (a plate, a hand, one tiny sprite); the class assignment and
bank-span arithmetic remain P6.5's ruled decisions, and the docstring says so where a
future reader who trusts the file as a product bake will find it. `--probe` regenerates
the §24.7 five-file sentence set, retargeted at the door that now opens: `valid` is
stored where it used to refuse; `region` is now REFUSED where §24.7 row 2 saw it through
("the door's own read is 128 bytes, so region damage is invisible to it" stopped being
true the day the door verifies the region — the answer is `geometry checksum mismatch —
the copy on the card is damaged`, the reader's own words, before the rename); `header`
still answers the generic line, and `format2` and `blob` are unchanged.

**Not on hardware yet — said plainly, as §24.7 insisted it be.** Both attached boards run
pre-P6.4 firmware (.34's `/api/v1/sd` carries no `fmt` field as of this writing), so the
route, the door, the rows and the timing pair are host-verified and build-clean only. The
M6 bundle-half measurements ride the next flash: swap `.orb-target` to the board that
answers serial (orb-B's real MAC-verified values sit in `/tmp/orb-target.orb-B.bak`; the
audit stays honest — no forged binding, no unswitched write), `tools/serflash.sh`, then
upload the fixture, read the bundle row's `fmt`/`sects`, press store, read
`bundle_ms`/`bundle_bytes` off `/api/v1/sd` over the radio, run §24.5(3) through the new
door with the armed-reboot idiom, confirm the boot's damage pair answers `an app bundle
this dial cannot draw yet`, and re-install FORMAT 2 av-kit to prove the dialects coexist.
Restore orb-A's binding and re-flash board 1 afterwards, or §24.6's `A061615644e5` stamp
claim goes stale without saying so. The page's upload label and the door's FORMAT 3
sentences are worth a second hardware table with this build's stamp; §24.7's table stays
the record of the build it measured, and row 1's answer changed on purpose with this
commit — the refusal that table pinned was true of the firmware that gave it.

### 24.9 The flip door benched on orb-A: the rate, the cut, and the words the doors speak — 2026-10-19

§24.8 closed saying the bench rode the next flash. The flash happened the same day,
twice: the first pass of the battery caught a real bug (`26fc3c2`'s message carries it —
`verify_bundle3` hashed the art region including the writer's inter-bank sector pads,
so a two-section bundle could never upload), and every number below is from the audited
clean build `v1.1.0+26fc3c2` on orb-A (`.32`, MAC 44:BD:8D:60:80:88, RSSI −52, the card
as §24.7 left it — one FORMAT 2 av-kit, which is also the correction to §24.7's bench
note: `av-kit-b` is not on this card and was not seen by any probe here).

**The upload door, §24.7's battery redone on the firmware that opens it:**

| File | Body | HTTP | The sentence |
|---|---|---|---|
| `b3_blob.orbtheme`, headerless | 8,192 B | 422 | "not an .orbtheme file" |
| `b3_header.orbtheme`, FORMAT 3 header torn | 16,384 B | 422 | "theme format this firmware cannot read" |
| `b3_region.orbtheme`, region torn past the header | 16,384 B | 422 | "geometry checksum mismatch — the copy on the card is damaged" |
| `b3_valid.orbtheme`, two real sections | 16,384 B | 200 | stored |
| `b3_valid` again, byte-identical | — | 200 | stored quietly (the §6 tuple, `fmt` included, held) |
| `b3_format2.orbtheme` (the real av-kit) | 1,177,659 B | 200 | stored — the dialect coexists |
| `m5_avkit.b3.orbtheme`, the real pixels as FORMAT 3 | 1,181,755 B | 200 | stored in 10.8 s of radio |

Row 3 is §24.7 row 2's premise dying: the door used to be blind past its 128 bytes, and
region damage is now named at the door in the reader's own words, before the rename.
Row 1's old answer is row 1's history. The scan then listed both bundles
(`13620ad69497` FORMAT 3, 2 sections, 1,177,659 B — the name `av-kit (bench)` hashing to
its id like every R4 file).

**M6(1)'s streaming-door figure, over HTTP with no serial cable:** `POST
/api/v1/sd/bundle?id=13620ad69497` → `{"state":"storing","reboot":"none"}` → 6 s later
`/api/v1/sd` carried `bundle_ms: 4398`, `bundle_bytes: 1177659`. Against §19.2's FORMAT 2
comparison (4406 ms installing the same 1,177,659 B container) the fused streaming pass
is **the same cost to the millisecond — 4398 vs 4406 — for a bundle carrying a second
section, a rebase, and the wire verification the FORMAT 2 door does not do**. The second
store of the same bundle measured 3099 ms; both figures are recorded because the
difference is cache warmth on a 29 GB card, not a rate, and the ledger quotes the first.

**The words the doors speak — the reason `26fc3c2` exists.** Pressed at the wrong door,
each dialect now names itself and the right button, through the walk resolver's carried
reason rather than R4's identity line (which is a lie about a file whose name matches
its id perfectly): the FORMAT 2 door on the bundle answered
`that is a FORMAT 3 app bundle — press Store, not Load` (53 bytes — sized to survive the
try witness's 56-byte buffer, `_Static_assert`-pinned), and the bundle door on av-kit
answered `theme format this firmware cannot read` — the reader's own format line, which
propagates only because `resolve3_entry` now carries it. The first cross-probe run
showed one stale witness pair (a 2 s read racing the worker, and a refusal inherited
from a file deleted under an old build); the clean re-press at 4 s is what the table
above records. Nothing invisible was allowed to stand as a pass.

**M6(3)'s bundle half — the cut, through the streaming door.** Armed with the same
idiom §24.5(2) used (`/api/v1/reboot`'s 750 ms one-shot, store posted 350 ms after the
arm): `staged_id: 13620ad69497`, `staged_why: "pixels staged, never committed — the dial
shows the factory clock"` (the corrected text, on hardware, in the boot that followed a
cut this firmware caused), `damage` empty, `source: baked-in`, `refill_ms: 0`, and the
dial alive. The slot held av-kit's commit before the press and the copy erases the
header sector first — so the cut destroyed the FORMAT 2 install exactly as §24.5(2)
proved for the FORMAT 2 door, and the new sentence is the honest one that says so.
Recovery, same run: a clean re-store landed (`bundle_ms: 3099`, staged cleared by the
install itself), and re-installing av-kit through the FORMAT 2 door returned the dial to
`source: slot-B, active: av-kit, refill_ms: 182` — the §24.5(1) figure to the millisecond
across the whole session's abuse.

**The boot promise §20.6 wrote, observed the first time it could be.** Before the cut
even ran, the re-flash's own reboot put the earlier small-bundle store in the slot and
the next boot answered the pair `damage_id: d3910a0e16eb` / `an app bundle this dial
cannot draw yet` — installed bytes named as installed bytes, the dial on the factory
clock, the choice key left written so P6.5's reader can honour it. That branch had
never run on any board; it ran twice here and cleared both times.

**Bench state after this session, and the owed list it settles.** orb-A runs
`v1.1.0+26fc3c2` — the code on the silicon is HEAD's code, and the tree has moved past
that hash by docs-only commits; the re-flash of this tree's image re-syncs the label,
and whatever hash the board then reports over `/api/v1/status`, the code under it is
`26fc3c2`'s. The trap hit for real and is worth naming precisely, because I first
mis-named it: `idf.py reconfigure` DOES re-bake the app descriptor for a docs-only
commit — what bit me was ORDER. A build whose configure ran before the commit carries
`-dirty` or the previous hash, `touch CMakeLists` and deleting the cached descriptor
object do not help (the version rides `compile_commands.json` definitions), and the
audit refuses every stale variant exactly as serflash.sh's header promises. The rule
the flasher enforces: commit FIRST, reconfigure SECOND, flash THIRD.
`serflash.sh --check` between two and three costs seconds and catches all of it.
§24.6's `A061615644e5` claim is superseded by this sentence. The card carries av-kit
(installed, chosen) plus the two bench bundles, deletable from the page. orb-B was not
touched (§24.7's state stands). Of §24.5: item 1 stands paid; item 2 is now paid **on
both doors**; item 3's pin half stays owed (no uncarded board exists); item 4
(ping-pong) unchanged. What M6 still owes is the two halves that are not the door's:
the progress-bar-on-glass flip (behind the default's new home and P6.5) and the
cap-size refill (P6.5's reader, or the bundle path once the swap exists). The streaming
door's M6 half is closed.




## 25 — P6.5a: the re-bake mapping ruled, and `rebake_bundle.py` — 2026-10-19

### 25.1 What this half decides

P6.5's pass line (§22.7 step 5) is av-kit re-baked to a FORMAT 3 bundle, the reverse
path proven, and the FORMAT 2 dialect retired. The blocking decision was inherited the
moment R1 made the theme's content an element table: every §19/§24 FORMAT 2 fixture and
every shipped `.orbtheme` speaks the geometry-blob dialect, and nothing could produce a
REAL bundle until someone ruled the mapping. This section rules it and ships the tool
that applies it — `tools/rebake_bundle.py` — the first product FORMAT 3 bundle:
av-kit's own art, verbatim, under a legible 8-row clock table. §24.8's owed product
re-bake is paid; `mk_bundle_fix.py`'s synthetic element rows retire with the FORMAT 2
suite once the reader lands.

### 25.2 The mapping, as ruled

Source: a FORMAT 2 container read by `orbtheme.read_container` (both checksums, or the
tool refuses at the door). The clock section it emits:

- **scalars** — all 26 clock-dialect fields ride verbatim (D31: the app's own dialect,
  opaque to every other app). `scr_w`/`scr_h` move into the index record, §22.2's
  "the scalars MOVE into the section" honored for the one shipped file that has them.
- **plate** (scalar `plate_off`, `scr_w×scr_h×2`, colour-only) → class `plate`, slot 0,
  `order 0`, frame 0.
- **hands 0..4** (`show`-filtered) → class `hand`, slot = the FORMAT 2 array index —
  the offer's own vocabulary, so (class, slot) identity needs no new namespace.
  `order = 2·order_N + 1`, `x, y = offx, offy` (the drawn top-left),
  `pivot_x, pivot_y = centerx − offx, centery − offy`. The rule that makes six columns
  out of FORMAT 2's placement five: **element pivot is the rotation center relative to
  the draw point**, and every shipped sprite satisfies
  `draw point = center − crop pivot`, so `center` and `pivot` both rebuild and the
  `.h`'s `pivotx/pivoty` (crop-relative) is recoverable as `center − off`. The hand's
  own crop pivot and the shadow's (which differ by the light offset the source baked)
  rebuild from the same pair — no column invented, nothing lost for the kits that exist.
- **shadows 0..4** → class `sprite`, slot = index, `order = 2·order_N`, same placement
  rule — each shadow lands exactly one rung under its hand.
- **overlay** → class `plate`, slot 1 (the crystal is a second plate),
  `order 63` — the table states what `clock_view.c` already draws: last, over all.
- **show=0 hands carry NO row** — the offer's slot exists and the theme says nothing
  draws there; D31's default is the honest answer. An `EF_HIDDEN` row would claim a
  bank range the art does not hold, which `check_element` rightly refuses. The flag
  belongs to a theme that HIDES an element the bank carries, not to one that never
  had it.

The sprite catalogue (the blob's `sprites`) carries the planes in byte order —
`plate, overlay, hand0, shadow0, hand1, shadow1, hand2, shadow2` for av-kit — and
every row's `frame0` indexes that list, which is FORMAT 3's frame window doing its
named job.

### 25.3 What refuses, and why each refusal is the honest one

The tool exits with the sentence, never a partial table:

- a **tourbillon** the source shows: the fan-out mapping is not ruled, and av-kit
  carries none — guessing what a fan would draw is exactly the wrongly-painted
  element D26's direction refuses.
- a **gif bank with real delta rects** (`rects[i].off` nonzero, or a plate-frame
  table): the extra frames ride rect planes whose byte sizes this cut cannot prove
  contiguous. A source that merely NAMES gif frames (av-kit: `gif_frames: 15` under
  `--no-bg`) is not a bank — the bank itself is the guard, and the scalars ride as
  the source truth they are.
- **complication/aux/bank tables**: the text and bank rows ride the complication
  mapping, which lands with the kit that carries them.
- **any plane the catalogue cannot account for byte-for-byte**: `sum(plane sizes)
  == art_size` and contiguity from offset 0 are the mapping's own checksum — a bank
  this catalogue does not explain whole is a bank this mapping does not understand.

### 25.4 Verification

`rebake_bundle.py` verifies its own output on every run (the mapping's contract is
round-trip, and a tool that only writes cannot tell you it lost something):
`read_bundle` the file, assert the art byte-identical, the catalogue against the byte
walk, every element field — including each row's `frame0` seat in the byte-ordered
rect list, both pivot identities, and the crop-pivot-equals-center-minus-off claim
itself — against the source geometry, all 26 scalars verbatim, the name identity, and
the screen pair in the record. av-kit's re-bake: **0 failures, 1,177,659 B, 8 elements,
art 1,173,563 B identical**. The shipped C reader — `main/art/orb_bundle.c`, compiled
by the P6.1 harness's own `compile_reader` — parsed the same bytes and dumped
`ok sec 0 clock … 8 8 4096 1173563 466 466`: the device's reader, not the writer's
mirror, accepted the product bundle. `tools/mut_rebake.py` runs 17 mutants — 13
mapping breaks (swapped placement, crop-pivot-as-pivot, lost rung, overlay demoted,
class/slot/frame0 broken, wrong plane sizes, unsorted planes, dropped scalars, screen
pair and name identity lost) and 4 §25.3 guards tripped by forged-geometry drivers
(tourbillon, real delta rects, comp table, moved plate): **17/17 caught**. The harness
earned its keep writing itself: the first draft's verify lacked frame0 checks, the
name check compared against its own mutated value, and the refusal-exit mapping read
inverted — every one a mutant exposed. Suites re-run green unchanged: format3 52/0,
C parity 320/0, element suite 46/0. Firmware untouched.

### 25.5 What the rest of P6.5 owes

1. **PAID 2026-10-19** — the bundle→pair half. `bake_clock.py --from-bundle`; the
   proof is §25.6.
2. **PAID 2026-10-19** — the device reader: `main/art/orb_clock3.{h,c}`, the boot adopt
   that draws it, and the `active` answer for bundle rows. §25.7.
3. **PAID 2026-10-20** — the retirement: FORMAT 2's dialect out of the firmware's reader.
   `orb_theme.c`'s FORMAT 2 reader island is deleted (`hdr_parse`, `card_check`,
   `geom_validate_blob`, `slot_read`, the install/upload FORMAT 2 branch); the door is
   `card_check3`/`card_open_verified_id3`/`verify_bundle3`, and `orb_theme_install` /
   `orb_theme_post_install` / `POST /api/v1/sd/install` are gone. The FORMAT 3-only picker
   offers Store, never Load. `host_sd_test.py` retargets to the surviving door and pins the
   FORMAT 2 refusal at the format gate with a real-av-kit-derived vector (the P6 pass line:
   a FORMAT 2 file refused, no fallback reader); `mk_bundle_fix.py`'s FORMAT 2 arm is now the
   door's refusal probe, not a store. The compiled-in FORMAT 2 default pair stays the
   card-less fallback (D21, §26 Option B) — the dialect is out of the *reader and writer*,
   the fallback pixels stay in flash. Firmware builds clean, all eight host suites green,
   every mutation battery caught with zero survivors. Commit `7c0fd4b`.
4. **PAID 2026-10-19** — `tools/mut_rebake.py`, 17/17 (see §25.4).

### 25.7 §25.5(2) PAID 2026-10-19 — the FORMAT 3 device reader

The M6 root blocker is gone: a bundle in a slot is now a picture, not a sentence about
a picture. `main/art/orb_clock3.c` is the projection, `orb_theme.c`'s `adopt_bundle3()`
is the door, and `tools/host_clock3_test.py` is the proof. §25.2 and §25.6 own the
mapping; what follows is only the reader's side of it.

**A new TU, on purpose.** `orb_bundle.c` is the format mirror of `orbbundle.py` and
carries no dialect knowledge. The clock's reading of a table *is* dialect, so it lives
beside it, and it stays pure the way `orb_theme_geom_parse` is pure: no allocator, no
card, no partition, caller-owned tables with caller-declared caps. That is also what
lets the suite compile the shipped file with host gcc — the same reason §22.6's harness
exists.

**Four rulings, none of which invents a column.**

- **Placement is §25.2's identity run backwards.** `centre = (x + pivot_x, y + pivot_y)`;
  for a hand and the overlay the crop pivot *is* `(pivot_x, pivot_y)`. A shadow's crop
  pivot is its **hand's centre minus its own draw point** — the light offset, recoverable
  and never carried — so a shadow row with no hand at its slot refuses rather than draws
  with the wrong pivot. `show = 0` when `EF_HIDDEN`; `blend = 0`, the dialect carrying no
  blend column.
- **An absent row is a blank layer at the plate's centre, `show = 0`** — the record a kit
  bake writes for an unused slot, so the pair and the picture stay one definition rather
  than two. The tourbillon array is all-blank because a non-zero `tourbillon_n` names a
  bank the art cannot hold: a contradiction between the scalars and the table.
- **The bank is proved before any offset is trusted**: contiguous from 0, each plane's
  size equal to its own extent (colour-only for the plate row, colour + alpha for the
  rest), the sum equal to the record's `art_size`. §25.3's last bullet from the device
  end. Every row's `frame0` must seat in the catalogue and match it on size, because a
  table and a catalogue describing different layers draw a torn sprite.
- **The blob base is the section's, not the region's.** `orb_theme_geo_t` gains
  `blob_off`: 0 for FORMAT 2 and the compiled pair, whose payload starts at the region's
  first byte; for a bundle, wherever its record's bank sits. `clock_view.c` adds one line
  and its 85 read sites do not move.

**Boot, and one fused pass.** `adopt_bundle3()` reads the region first — a bundle's art
lives at addresses only its records name — computes the installed span to the last bank's
sector-rounded end, and hands `art_bank_fill()` that span with the slot header's own art
figure. One pass verifies and lands the pixels, FORMAT 2's D30 rule untouched; it is not
§24.9's bug because the slot really does hold that span, pads and all, exactly as
`copy_bundle3` wrote and read it back. A refusal leaves the default drawn and puts its
sentence on the bundle's row, with one distinction: **a bundle with no `clock` section is
`ESP_ERR_NOT_FOUND`, not damage** — those bytes are whole and honest, they simply are not
a clock, and "re-install it" would send the owner to fix nothing.

**The row's identity needed a word.** `orb_bundle_rebase()` restamps the region checksum
when it moves banks, so a slot's `geom_crc` can never equal a card file's, and an
`active`/`changed` rule built on it would call every stored bundle `changed` forever.
`build_slot_hdr3` now keeps the **container's** checksum in header word 10 — FORMAT 2's
bake-duration word, always 0 for a bundle — and the scan answers a bundle row through the
same `theme_state` the FORMAT 2 rows use. §24.9's flag-lies-by-omission note is closed.

**Proof, third leg.** `tools/host_clock3_test.py` builds the shipped C with the shipped
bundle reader and drives it with the writer's own bytes. The oracle is the pair the
firmware compiles with: **231 checks, 0 failures** — every scalar, all five hands, all
five shadows, the overlay, sixteen blanks, the derived gif block, and the bank's bytes —
run against **two independently written tables**: one forged from the shipped pair (so
byte-identity is construction, not lineage) and §25.4's product bundle. Nine forgeries
draw the same sentence at both ends of the mapping, C and `--from-bundle` — the pair
§25.6's suite pinned from the other side. `--mutations` is **14/14**, each guard asked
about the lie only it refuses: a clean golden table satisfies every guard, so breaking
one and re-running the golden proves nothing, which is §25.4's lesson about a name check
that compared itself, applied here before it could bite. Two guards turned out to be
backstops rather than doors — `theme_schema.check_table` refuses an unknown class and a
repeated `(class, slot)` at the writer's door, so no bundle exists that carries either,
and they are driven as post-write byte tampers with all three checksums restamped.

**Two findings the battery cost, both worth the price.** The suite's first cut compared
the forged bundle against `clock_assets.bin` while reading `sec` from the *other*
fixture's loop binding — a green-looking run reporting a lineage failure that was really
a stale variable; and §25.4's product bundle is a re-bake of a FORMAT 2 container whose
plate differs from the shipped `.bin` by 59 bytes in its flat border, which is the kit
bake's own history and not the reader's claim. Hence the pair-forged golden: it makes the
byte check something the suite controls.

**Bench, orb-A, `v1.1.0+6b9f970` — and the board corrected the commit twice.** The
first flash reported the reader working; the boot log said otherwise (`source:
baked-in`, empty damage word), because `boot_resolve()` had one input and a chosen
bundle was not in its vocabulary. The second flash drew the bundle and the ledger
contradicted itself: `active: avkit-b31` beside a row saying `changed=True`, because
the slot header's art word is the INSTALLED span's checksum with the inter-bank pads
included and no card file has ever carried that number. Both are fixed, with the
board's wording in each commit message. What stands after them:

- `bundle "avkit-b31" from slot-B (chosen): 1175552 B refilled to the arena in 182 ms`
  — the §20.5(2) line through the FORMAT 3 door. The span is 1989 B larger than
  FORMAT 2's identical-theme figure because it is the sector-rounded installed region,
  and the refill costs the same **182 ms**: D30's budget holds on the new path, which
  is §24.5(2)'s answer, and the glass ran the clock at 12 fps off it.
- `source: slot-B`, `active: avkit-b31`, and that bundle's row alone
  `active=True changed=False`. §24.9's flag-lies-by-omission note is closed on
  hardware, not in a comment.
- **Clause 2 of the pass line, refused at the wrong door:** `POST /sd/install` with a
  bundle id answered `that is a FORMAT 3 app bundle — press Store, not Load`, left the
  drawn theme and its 182 ms refill untouched, and claimed no damage. No fallback read
  happened, so there was nothing for the retirement's guard to be there for yet.
- A stored-and-not-chosen bundle boots quietly (`slot-B holds bundle "avkit-b31" —
  stored, and not chosen`), which is D30's resting state holding for the new format.
- The device was returned to FORMAT 2 av-kit through its own door and reads
  `active: av-kit`, 182 ms, clean ledger.

**Step 2's artefacts, built — and two assumptions the bench corrected.**

`mk_bundle_fix.py --pad-to N` yields the cap fixture: av-kit's real bytes, one declared
plane on the end, **4,128,731 B of the 4,128,768 B cap — 37 B under**. Exact sizing is
impossible, not merely inconvenient: the reader requires the catalogue to account for the
bank byte-for-byte and every plane to equal its own `w*h*3`, and that product does not
divide an arbitrary remainder. So the flag names a ceiling and reports the largest legal
bank under it. The padded build carries ONE section, because the writer's budget gate sums
banks rather than spans — a cap clock plus a second section is over budget by construction,
and that refusal is the gate being right. The first fixture failed at both ends of the
mapping with the same sentence (`a plate at extent (0,0,464,464)`), which is the mirror
doing its job: the old synthetic table guessed a 464 panel, and the reader refuses a plate
that is not the panel.

`ORB_ART_ARENA_MARGIN_KB` is §20.5(4)'s pin, and it must exist because the gate as shipped
is not a lever: free PSRAM measured **7,206,536 B after** a 1,173,563 B refill, so a cap
bank needs 6,176,704 + 2,097,152 = 8,273,856 B against roughly 9.3 MB gross. **At cap the
arena cannot hold bank and margin on this board, so §20.5(2)'s predicted at-cap 470 ms is
not measurable here today** — the refusal happens first, honestly, naming both byte counts
and handing off to Arm A. Raised to the option's ceiling of 6144 KiB the pin left the
av-kit refill inside the gate by 21 KB, which is how close this board comes to a forced
refusal at the size that matters, and exactly the size-dependent flakiness that made a
compile-time knob necessary rather than optional. The `range 0 6144` clamped a 6400 ask
back to the default on reconfigure, so the bound holds and a typo cannot widen the
experiment by accident. Shipping stays 2048, now pinned from `main/Kconfig`'s default by
`host_art_residency_test.py`: a Kconfig default is the value a build that never mentions
the option gets, so pinning it keeps the guarantee the old literal gave instead of turning
the check into a tautology.

Two bench notes that will bite the next person. `serflash.sh`'s stamp guard compares the
COMMIT, so a 6144-KiB image and a shipping image carry the same `v1.1.0+<sha>` and only the
log line tells them apart — a pinned build is a different measurement wearing the same
label. And `pkill -f orb_watch_ser.py` matches the shell that runs it; the tools' own
refusal to double-open the port is the safer guard.

**Still owed to M6.** The glass's own visual comparison against the kit-rendered reference,
and the press that CHOOSES a stored bundle: Store deliberately does not choose and Load is
FORMAT 2's door, so a bundle reaches the dial today only via a reboot after a Store into a
slot already chosen. That lever is §24.5(4)'s flip press, blocked on the owner's ruling
about the default's home — not on this reader, which is now the thing the flip will press
onto. The at-cap refill needs a board with more free PSRAM than orb-A has, or §20.5(2)'s
cap figure is not merely unmeasured but unmeasurable on this rig.

### 25.6 §25.5(1) PAID 2026-10-19 — the bundle→pair reverse path

`bake_clock.py --from-bundle <bundle> [--bundle-section clock]` rebuilds
`clock_assets.{bin,h}` from a FORMAT 3 section with no kit, no PIL and no card in the
loop. §0.2's last clause is paid: a finished container now converts back into the
compiled-in pair.

**One format definition.** `_finish()` grew one parameter, `prov`, and prints the
provenance comment from it; every line below `#pragma once` is the same code both
paths run. A second `.h` writer would have been the drift, so there is none. Provenance
is the pair's only deliberate difference, and it names the container plus a hash of the
art — the rule `.clinerules` already uses to compare a kit re-bake.

**Every field is carried or refused.** Scalars ride verbatim (D31). Hands, shadows and
the overlay come from the element rows through §25.2's identity, and the shipped pair
reproduces exactly, including the three shadow crop pivots — a shadow's pivot is
`hand_centre − shadow_xy`, so the light offset is recoverable from the hand it hangs
under and the earlier worry about it was answered by measurement, not assertion. The
gif tables are rebuilt as one keyframe with zero delta rects, which is the only bank
shape FORMAT 3 can hold; `clk_gif_delays` is regenerated at
`round(1000 / tick_rate)` — R6's own ruling that the OS beat is the rate, and for
av-kit's 15 fps that is the shipped `67` byte-for-byte. What cannot be rebuilt refuses
by sentence: a tourbillon, a real delta bank, an extent the catalogue does not account
for, a plate that is not the panel, a shadow with no hand, and any bundle with no
`clock` section.

**Proof.** `tools/host_from_bundle_test.py` parses the shipped `.h`, forges the faithful
bundle through `orbbundle`/`orbtheme` with `assets/clock_assets.bin` as its art, and
requires the rebuilt pair to match: **76 checks, 18 refusal vectors, 0 failures.** The
rebuilt `.h` is byte-identical to `assets/clock_assets.h` from `#pragma once` down, and
the rebuilt `.bin` md5s to the shipped art. `tools/mut_from_bundle.py` is
**11/11 caught** — including the shadow-pivot recovery, the delay regeneration and the
`EF_HIDDEN` row, which was a real gap the first battery exposed. Against the same
bake's own container the `.bin` is byte-identical (`cmp` clean); against the shipped
`.bin` the delta is the 59-byte antialiasing fringe `.clinerules` documents for any
fresh bake of this kit, so the byte-exact claim is made against a container built from
the committed art and the fringe is measured, not assumed.

Firmware, the committed pair and every other suite are untouched: format3 52/0,
element 46/0, `mut_rebake.py` still 17/17, and the kit-bake path re-emits the shipped
`.h` and `.bin` unchanged after the refactor. §25.5(2) and (3) are still owed.




---

## 26 — No default theme: the fifth home for the default (RULED 2026-10-19, owner)

§24.1's dead end was real and it was not an arithmetic problem. It was a premise: that a
board must boot to a theme it was flashed with. Drop that and the knot unties, so the
owner dropped it. **A freshly-flashed orb has no theme at all.** Themes arrive from the
card, and only from the card. With none chosen and none installed, the dial renders the
**base version** of each app: what the OS can draw from its own primitives — LVGL's
compiled-in font, rectangles, lines, the STATUS line — with no art bank behind it.

**Partition arithmetic, checked before writing this.** `partitions.csv` puts `assets` at
**0x420000, 0x800000** (8 MB), and `CMakeLists.txt:62` flashes `assets/clock_assets.bin`
at that same 0x420000. `orb_theme.c`'s slot map is SLOT_A_HDR 0 / SLOT_B_HDR 0x400000
*within* that partition, so the flashed default lands exactly on slot A and runs through
its art region — D13's claim, verified rather than trusted. Stop flashing it and the whole
8 MB is two honest slots, which is what ping-pong needs: **the default's home is not found,
it is vacated.** `assets` keeps its offset and size, so the retention invariant at the head
of the CSV is untouched and the table does not move.

**What this retires, by name.** Not amends — retires, and the doc should say so rather than
keep clauses that no longer bind:
- **D13's clause.** It exists because the card-less fallback read pixels from offset 0 and
  offset 0 was inside slot A. No fallback pixels, no constraint. §24.1's four rejected homes
  are moot: this is option five, and it is the only one that costs a slot nothing.
- **`use_baked_in()` and `art_bank_map_at_0()`** (`orb_theme.c:744`, `art_bank.c:350`), and
  with them D13's "the default ALWAYS maps, whatever ORB_ART_MECH_B says".
- **The `s_source == "baked-in"` state**, the `built-in` row in `clock_themes.c`'s list, and
  the four sentences that promise `"— the default is drawn"` / `"the dial shows the factory
  clock"`. Each needs a true replacement, not a deletion: with no default, a refused refill
  leaves the base renderer, and the sentence must say that.
- **`target_slot()`'s asymmetry.** Slot A becomes a legal install target for the first time.
  The `host_tz_test.py` D13 table that pins "an install aimed at offset 0 erases the default
  and the fallback together" changes its meaning: it can now erase the *previous theme*, which
  is the point of ping-pong, and the table must be rewritten to test the new rule rather than
  deleted.
- **D30's safety property, restated not weakened.** "A torn flip leaves glass and boot on the
  default" becomes "a torn flip leaves glass and boot on the base render, and the last good
  theme in the other slot." That is at least as good a story: the base render is deterministic
  and version-matched to the firmware, where the old default was a snapshot of one kit baked
  at one date.

**M6's own pass line changes, and keeps its teeth.** Clause 3 read "a card-less board still
tells the time". Under this ruling it must read **"a card-less board still tells the time,
from the base render"** — the requirement survives, the mechanism is new. Do not let it be
closed by the sentence "there is no default, so nothing to check": that is how a board ships
that shows a black rectangle until someone finds a card.

**The cost, stated before the code, because it is the largest item in P6 and it is new.**
There is no renderer that draws an app from its declared elements today. `clock_view.c` is
85 hand-written read sites over one `clk_theme_t`, and `host_orblayers_test.py` pins the
fact in its own words: *the shipped analog clock is still a special view, not a table
renderer, and no element can reach the draw-list gate yet.* So the base render is not a
fallback flag — it is the §23 table-driven draw path, arriving early and with a harder
contract, because a special-cased clock cannot render an app that has no art. Two halves
that were planned separately turn out to be the same work:
1. **A primitive draw path** for at least TEXT, HAND, PLATE and STATUS: draw-list built from
   an element table, geometry from the rows, no `color_off` dereferenced when a section
   carries no bank. The §25.7 reader already hands back `n_spr` and a plane list, so "a clock
   section with no art" is expressible today and nothing draws it.
2. **`clock_view.c` made safe without a bank.** It currently returns an error when the bank
   is short (`clock_view.c:1766`), so with no default a fresh board would fail
   `display_init()` and the clock would never come up at all. That gate becomes a branch to
   the base renderer, and `orb_bg_classic_init()`'s plate read needs the same audit: a null
   blob today is a crash, not a fallback.

**Slices, in the order that keeps a working board at every step.** Each is flashable and
each leaves the dial telling the time.

1. **Base render, additive.** Draw the base clock when `orb_theme` reports no resident theme.
   The flashed default is still there and still preferred, so nothing regresses if this is
   abandoned halfway. Bench: run it by choosing nothing on a board that has a default, which
   needs a temporary override — say so in the commit rather than pretending the state occurred
   naturally.
2. **No-default boot.** Drop the `clock_assets.bin` flash line and the CMake guard beside it;
   retarget `use_baked_in()`'s two call sites at the base render; rewrite the four sentences
   and `s_source`; rewrite the D13 table in `host_tz_test.py`. A board that OTA'd from an older
   build keeps its slot-B theme and never sees the base render, so migration is free.
3. **Ping-pong.** Now unblocked with nothing left to protect: `target_slot()` alternates,
   §20.5(3)'s progress bar and arena swap land, `staged` keeps its meaning, and §24.5(4)'s press
   gets its two-stage form.
4. **FORMAT 2 retirement (§25.5(3)).** Ordering constraint GONE. There is no boot path left to
   brick — the reason the deletion had to wait was the default, and the default no longer
   exists. This can run any time after slice 2, including in parallel with 3.

**Slice 1 PAID 2026-10-19** (`6e1c6c9`), with the owner's face chosen: **digital** — large
`HH:MM` in montserrat_48, date beneath at 14, one status line reading `waiting to sync`
until the clock is synced and nothing after. Additive as planned: the flashed default is
still preferred, so shipping behaviour is byte-for-byte what it was and the new path is
reachable only through `ORB_BASE_RENDER_FORCE`, which slice 2 deletes. On orb-A the branch
ran once, boot completed, the clock came to the foreground, and **zero** sprite-commit or
blend lines appeared across 8 s — the themed path demonstrably did not build behind the
`return`. What was NOT verified then is the pixels, and the sentence under this one (added at
`ab13a13`) said no pixel path exists on this bench. It does now (`5e8655e`), because the gap
was worth closing rather than working around: `/api/v1/fb` serves the PSRAM panel mirror — the
same buffer the QSPI bands DMA out, and the only full-frame record there is, since the CO5300's
GRAM is write-only — copied on the LVGL task inside the commit window, after the clock has
composited and before the bands read. `tools/fbgrab.py` fetches it, checks received length
against the device's own `X-Orb-FB` header, and reports ink fraction, mean luma, a luminance
thumbnail and a `--diff` between two grabs. Measured on orb-A: PIL parses the BMP at the exact
geometry and agrees with the bench decoder within one luma unit at 25 points spread over the
frame; bmp and raw565 of one screen put ink at 97.48% and 97.45%; `--diff` reads 3.67% for two
frames of the same clock and 97.45% for clock against menu, so the metric separates drift from
content; a dark frame fails `--min-ink` with exit 1; and the capture costs the frame carrying it
19.5 ms (434,312 B staged, off the device log). Three of the four defects this first exercised —
a `?direct=1` path that could never run, a BMP header shifted four bytes, and rows 1402 bytes
wide where BMP wants 1400 — were invisible until something decoded the file, which is the
standing objection to log-line evidence in one measurement. What the capture has NOT yet seen is
**the base face**: orb-A boots av-kit, so slice 1's branch still has never produced a visible
frame. Slice 2's first act is to make it one and grab it.

Two facts slice 1 settled that §26's plan assumed rather than knew. The base face does
**not** want the dial's scheduler: `orb_sched`'s policy is a sprite view's contract (pose
hands, step a frame bank, mark layer boxes), so a text face owns a plain 1 s `lv_timer`
instead — installing the real policy here would tick at 12 fps to redraw a string that
changes once a minute. And the no-theme check is `!from_container` plus the override, not
`theme == NULL`: `use_baked_in()` today points `theme` at the compiled pair, so a NULL test
would never fire until slice 2 removes that function, and slice 1 would ship untestable.

**Slice 2 is next and it is the one with the teeth**: stop flashing the default, delete
`use_baked_in()`, `art_bank_map_at_0()` and the override, retarget `s_source` and the four
sentences that promise a default, rewrite the D13 rows in `host_tz_test.py`, and move the
partition-table write into the flash path so a board learns the two-slot layout. Slice 2 is
where M6's clause 3 becomes a real test rather than a sentence. **Working doc for whoever
picks this up: `docs/slice2-handoff.md`** — it re-verifies every anchor below, corrects three
in the outgoing summary, and records the one structural problem: the art gate at
`clock_view.c:1774` runs ahead of the base branch at 1811, so slice 2 is a reorder first and a
deletion second. Delete that file when the slice lands. Slice 2 no longer needs a
person holding the dial to check its face: it builds, flashes, and `tools/fbgrab.py` says
what the glass holds — ink fraction, mean luma and a thumbnail, plus `--diff` against a
capture taken before the change. That is what slice 1 could not do and why its status above
reads "runs, unseen".

**Slice 2 landed (owner decision 2026-10-20, Option B): the base face is the fallback, not
the default.** The plan's original teeth — "stop flashing the default, delete `use_baked_in()`
and `art_bank_map_at_0()`" — are NOT what shipped, because the owner kept the flashed default
preferred (a board with no theme installed should show the good baked-in dial, not a bare
digital face). What shipped instead, in three commits: (1) `refactor(clock)` decides art
residency and creates the screen **before** the art gate, so the gate and the themed leg read
one flag instead of recomputing it — behaviour-neutral, orb-A's dial moves only the digits
(6.82% pixels, mean delta 5.7 vs the pre-slice capture); (2) `feat(clock)` keys the base render
on `!art_resident` (Option B: default preferred, base is the no-resident-art fallback) and
deletes `ORB_BASE_RENDER_FORCE` and every reference to it; (3) `docs(clock_base)` restates the
header premise to match. The base face is now proven with pixels, not a log line. Grabbed on
orb-A, mean luma and ink: base face **0.99% ink / luma 1.9** (seq 2, commit-fresh), menu
reference **1.12% / 2.3**; the base face differs from the dial by **97.4%** (mean delta 55),
base-vs-menu by **2.1%** — two near-black faces that are each ~97% off the ~97%-ink dial, which
rules out a stale frame. All four host suites (tz, art-residency, sd, mdns) pass under
`--mutations`.

**One empirical premise this slice disproved.** The capture plan said to erase the assets
partition to force the base face. It does not work, and the reason is load-bearing:
`esp_partition_mmap` validates only that the requested range lies inside the partition, not the
bytes there, so it succeeds on erased `0xFF` flash; `art_bank_ready()` keys on that map pointer,
so residency stays true after an erase and the board takes the *themed* leg and draws garbage —
never `clock_base_show()`. A card-less board boots the flashed default by design (that is
Option B), so no reversible on-bench state (erase, `sd/default`, ledger fallback) reaches the
base face while an assets partition exists in the table. The capture above was therefore taken
with a throwaway forced-base build, reverted before commit; the shipped code has no bench
override. **Consequence, open:** under Option B the base face is a software fallback reachable
only when `esp_partition_mmap` genuinely fails — a board with no assets partition in its table,
a blob larger than the partition, or an exhausted DROM window. Whether a shipping SKU should
carry such a table is a §26 decision still on the table, not something this slice assumed.

**RULED 2026-10-20 (owner): ship WITH the default; the open item above is closed.** `idf.py
flash` keeps writing `assets/orb_default.img` (the FORMAT 3 av-kit image), so a fresh board
boots to the dial, and the base face stays exactly what Option B made it: the no-resident-art
fallback, never a factory state. The no-default-SKU option is rejected. This ruling also fixes
the reading of the same day's earlier close-out sentence, "displays the themeless default with
the digital clock": the shelf state is the slot-A dial; the digital face is what a REFUSED
slot A shows, and that sentence described the fallback leg, not the factory state. One
operational
consequence of the ruling: `serflash.sh` deliberately does not resend the assets partition, so
a bench board whose flashed blob predates FORMAT 3 lives in the refused-fallback state until
someone writes the bank back (`idf.py flash`, or `esptool write_flash 0x420000
assets/orb_default.img`).

**And the "erase never reaches the base face" premise above is FALSE for the shipped code —
re-measured 2026-10-20 on orb-B, no overrides.** The default leg now reads slot A's header
before it maps anything: `adopt_default_bundle()` (orb_theme.c:1140) flash-reads the header
and returns `ESP_ERR_NOT_FOUND` on erased or FORMAT 2 bytes, so `esp_partition_mmap` is never
reached, nothing maps, `art_bank_ready()` stays false, and the residency gate takes the base
leg. The always-map finding above belonged to the boot path it preceded. Measured on the
shipped build, all three no-default-adjacent states, each a `fbgrab` of the live glass:

| state | boot log | ink / mean luma |
|---|---|---|
| slot A stale (pre-FORMAT 3 blob) | `default slot-A refused: ESP_ERR_NOT_FOUND` | 0.87% / 1.7 |
| slot A erased (`erase_region 0x420000 0x800000`) | same refusal + `no resident art — base digital face (§26)` | 0.89% / 1.8 |
| default rewritten (restored) | `default bundle "av-kit" from slot-A: mapped` | 97.26% / 54.7 |

The two base captures differ by 0.65% of pixels (same face, digits moved); erased vs dial by
97.24%, which rules a stale frame in or out. With them M6's clause 3 — "a card-less board
still tells the time, from the base render" — is bench-testable on shipped code in a state a
board actually reaches: erase, grab, `--min-ink 0.3` passes at ~0.9% (the face is three
labels, not a black rectangle), write the bank back. No forced builds were needed; this closes
slice 1's "the base face has never produced a visible frame" gap from shipped firmware. In the
same commit: `art_bank_map_at_0()` deleted (no caller since the verified door landed; its
comment still asserted the retired always-map rule), and the two header comments that named
`use_baked_in()` as live corrected to the base-face truth.


**Two things this section will not guess.** Both are visible to a person holding the device,
and a wrong answer looks like a broken product rather than a wrong field. **The base clock's
face is ANSWERED** (owner, 2026-10-19): digital — large time, date beneath, one status line —
as the cheapest legible thing and the base form that asks least of a theme it has not been
given; slice 1 below is that answer. **What the glass and the flip page show before the first
theme ever arrives**, the state a board is in on a shelf — RULED 2026-10-20, twice: the first
close-out record below ruled the shelf state, and the same-day ruling above fixed its wording
(ship WITH the flashed default: shelf glass is the slot-A dial, the base face is the refusal
fallback, now measured in pixels on both paths). There is precedent
for the second — the unconfigured-network case already has an on-screen ask — and the answer
probably reuses it, but it is a decision and not an inference. Recorded here so whoever writes
slice 2 decides it deliberately rather than discovering it in the pixels.

**Slice 3 landed 2026-10-20 as the flip/choose door — two commits, ping-pong first.** The
plan's slice 3 read "Ping-pong… §20.5(3)'s progress bar and arena swap land"; what shipped
keeps the ping-pong and the choose halves and defers the progress bar and lazy arena swap to
their own slices (§24's bar, §29's ledger — the flip door is the seam that unblocks both).
(1) `target_slot()` derives the store target from which slot the dial draws, so the second
store overwrites slot A's flashed pixels — the owner's sanctioned cost, reflash or re-store
the recovery. (2) The flip: `boot_resolve` reads a slot designator (`"default"`, `"slot-A"`,
`"slot-B"`); the legacy `"card"` word is DELETED outright, not aliased — owner ruling
2026-10-20, new infra owes no backwards compatibility — so a board whose NVS still holds it
boots the default leg like any other unknown word until one press rewrites it (orb-A's
NVS is exactly such a board: the post-flash expectation there is the default leg plus
re-store, and that is the whole migration story), the boot block probes BOTH slots through one `slot_probe3` helper, and the `staged`
witness expires against either header so a store-then-flip order cannot strand the word. A
chosen slot that cannot honour the choice gets its own damage sentence naming the slot and
re-store as the recovery, asked before any unchosen-slot branch. `POST /api/v1/sd/flip?id=X`
is the door: the worker resolves the id against the slot headers (slot B preferred when both
hold it — B is the newer copy on a both-holds board), writes the choice, and arms the reboot;
`reboot:"automatic"` answers, and an id nowhere stored refuses on the row rather than booting
to a dial that would not load. The scan carries a live slot probe, so a row's
**"Put it on the dial"** appears for stored-not-live bundles with no card in the socket — the
slots outlive the card, and the door re-verifies the headers itself, so the scan only ever
over-suggests. The clock's `pick_default` and its active-row label treat slot A as the
default leg. `host_tz_test.py` (23 batteries) pins the slot vocabulary and the chosen-A
failure order; `host_sd_test.py` (22 batteries) pins the route, the flip worker's
choice-before-reboot order, and the JS anchors. **Bench PAID 2026-10-20 on orb-B
(`.34`, fw `7d57f2f`): M5_FLIP PASS — two stores answered reboot:none with no boundary
and a 4.48 s ingest into slot-B (the ping-pong target from the default leg), PSRAM
unchanged; the flip answered reboot:automatic, the worker logged its own sentence,
`rst:0xc` followed 1.1 s later, and the re-leased board reported live slot-B with the
av-kit row active; sd/default put the choice back.** The bench fix the run demanded is
itself a finding: with the base face printing no fps line (this board's flashed default
predates FORMAT 3, and the new reader correctly calls it `source none`), the m5 idiom of
anchoring windows on the last clock line reads the capture's own open-reset as a flip;
m5_flip.sh now anchors on the press's host wall time with a -2 s grace — a +3 s one
swallowed a real boundary that landed +0.86 s after the ack.

**§26 CLOSED 2026-10-20 — the first-boot ruling, and the flip benched on orb-A.** The
owner ruled the last open §26 question: an orb with no theme ever arriving displays the
themeless default with the digital clock — the shelf state stands; no code change, because
that is exactly the default leg slice 3 ships (draw slot A; the flashed bank carries the
av-kit re-bake as the fifth home; `clock_themes` draws the dial over it either way). The
`"card"` migration question died obsolescent with the alias deletion (`7f30bbb`): orb-A's
NVS was read on the bench and already says `"default"` — the §24.9 restore wrote it back —
so no board on this bench holds the word, and the host table's two dead-word vectors plus
the revived-word mutation are the whole remaining proof. **Bench PAID on orb-A (`.32`, fw
`v1.1.0+1dbad79`): `bench_flip.sh` M5_FLIP PASS** — boot ledger `live:"default"` drawing
`source:"slot-A"` (the ruled first-boot state observed live), two stores `reboot:none`
with no boundary (bundle_ms 4587/4787, PSRAM unchanged), the flip logged `flipped to
"av-kit" (slot-B)`, `rst:0xc` 1 s after the ack, re-lease reported `live:"slot-B"` with
the av-kit row active, `sd/default` restored `live:"default"`. The bench scripts that run
this gate are now clone-bound and renamed (`1dbad79`): `tools/m5_*.sh` → `tools/bench_*.sh`,
`ORB` defaults from `.orb-target`'s `ORB_IP` with a loud refuse on any override naming
another host, and `bench_store.sh` carries the same wall-time anchor fix `bench_flip.sh`
demanded — its clock-line anchor read empty on the base face and the empty anchor turned
the capture's own open-reset into a false flip FAIL.
**2026-10-20 — the §20.5(3) store-cut gate is paid, and §26's closure holds under a power
cut.** `tools/bench_storecut.sh` cuts the FORMAT 3 **store** window. The fuse is bench_powercut's
own idiom: POST /api/v1/reboot arms the board's 750 ms one-shot and does not drain `orb_jobs`,
so the tear lands where a pulled plug would. It is a new script, not a flag on
`bench_powercut.sh`, because the pass lines differ: that bench asserts a torn **app** is absent;
this one asserts a torn **copy** rolls back and that a flip onto it fails safe. The fuse fires
50 ms after the store press; trial 1 landed `rst:0x` inside the art copy (≈4.6 s, header not
yet written) on both runs. The ledger rolled back: `staged_id` names av-kit-b, `staged_why`
speaks, `live:"default"`, `source:"slot-A"`, the clock ticking at 16–17 fps. The torn copy
cannot theme the glass: slot B's OLD header still advertises av-kit and the flip door reads
headers only (by design), so the press took and boot's adopt refused — `damage_why:"the
installed copy did not verify — re-store it"`, serial `would not load (ESP_ERR_INVALID_CRC)`,
board back on slot-A. Failing safe with a sentence on the row is §20.5(3)'s gate, and it held.
Recovery re-stored clean (bundle_ms 4013, `staged` cleared), the flip onto the fresh copy
themed the dial (`source:"slot-B"`), `sd/default` put the board back where it started. The
first run's FAIL was the script, not the board: the recovery wait broke on stale stamps (a
press seconds after the flip's boot, with the `(e-2)` margin) and the `staged` guard tested an
inverted empty-expansion; both fixed in the same commit, and the re-run printed
**BENCH_STORECUT PASS**.


## 27 — P6.5(3) lands: the FORMAT 2 ingest door is gone, and P6 closes — 2026-10-20, `7c0fd4b`

**What shipped.** The FORMAT 2 write and read paths are deleted from the firmware. One
door admits one format. `orb_theme.c` loses its FORMAT 2 reader island (`hdr_parse`,
`card_check`, `geom_validate_blob`, `slot_read`, the FORMAT 2 install/upload branch);
`orb_theme_install`, `orb_theme_post_install`, and `POST /api/v1/sd/install` are gone; the
embedded `/themes` picker offers a single Store button and no Load, and the queue is
`orb_theme_post_bundle`. The FORMAT 3 store door is `card_check3` (scan),
`card_open_verified_id3` (identity), and `verify_bundle3` (install), each lifted verbatim
and host-pinned.

**What stays, and why it is not a contradiction.** The compiled-in `clock_assets` FORMAT 2
pair remains the card-less boot fallback (D21, §26 Option B). The retirement removes the
FORMAT 2 *dialect* — the container parser, the install door, the upload branch — not the
fallback pixels living in flash. A board with no theme installed still shows the baked dial.

**The pass line, proven this time.** §24.5 flagged that `_H3_FMT_SENT` had a mutation but no
positive vector, so "a FORMAT 2 file is refused at the format gate with no fallback reader"
was an unenforced claim. `host_sd_test.py` now builds a real FORMAT 2 container header
(`_H3_FMT2`: same magic, same shape, honestly checksummed — differing only in the format
word) and asserts the reader returns the format sentence. The format check runs before the
self-checksum, so a well-formed FORMAT 2 file hears "theme format this firmware cannot read"
and never reaches a fallback parse. `mk_bundle_fix.py`'s FORMAT 2 arm becomes the door's
refusal probe; `rebake_bundle.py` and `orbtheme.write_container`/`read_container` stay as the
re-bake *source* readers (§25.5(1)), not ingest paths.

**Verification.** Firmware builds clean (`EXIT=0`). All eight host suites pass.
`host_sd --mutations` catches 19/19; `host_tz` and `host_menu` mutation batteries report zero
survivors. The stale cross-references to the deleted theme reader in `orb_bundle.c`,
`orb_app_install.c` (×2), `orb_app_manifest.c`, `orbapp.py`, and `orbtheme.py` are retargeted
to `orb_bundle3_hdr_parse` / `verify_bundle3` / `card_open_verified_id3`.

**Consequence for the plan.** P6 is DONE. The theme platform is FORMAT 3-only end to end.
What remains on the roadmap is unrelated to the theme dialect: P6b (orb-manager's
editor/preview), P7 (the wasm3 code tier), P8 (OS-scheduled repaint), and the one open §26
decision — what the glass shows before a first theme ever lands.

## 28 — P6b lands: the hub speaks the FORMAT 3 store door; both clones trued to `origin/main` — 2026-10-20, `f3e31d7`

**Why this existed.** §27 retired the FORMAT 2 ingest door in the firmware. The
orb-manager hub lives in a sibling clone that branched ~20 firmware commits earlier,
so its device client still dialed the now-deleted `POST /api/v1/sd/install` and pinned
`h_theme_install`. The two `main` lines had diverged (firmware/this tree vs
`tools/orb-manager/**` + `.clinerules`/the sibling), and merging them made three
firmware-reading contract tests go red — the hub was describing a firmware it no longer
sat on top of.

**The merge.** The sibling's three orb-manager commits (hub auto-probe, the merged `.bin`
bench verdict, the esprom probe-doc fix) merged into this tree clean and file-disjoint
(`ee94eae`): no firmware, host-suite, or tool file outside `tools/orb-manager/` and
`.clinerules` moved, so every §27 host-suite result still holds byte-for-byte.

**The P6b hub change (`f3e31d7`).** The broken install client is gone; the hub now speaks
FORMAT 3:
- `security.go`: dropped the dead `/api/v1/sd/install` allowlist entry; added the missing
  `GET /api/v1/fb` (`h_fb`, the frame-capture read that reached firmware while the hub was
  behind — same gate as `/api/v1/screen`).
- `internal/orbnet/themes.go`: renamed the device verb `ThemeInstall` → `ThemeStore` so the
  method name matches FORMAT 3 truth — it dials `POST /api/v1/sd/bundle?id=`
  (`h_bundle_install` → `orb_theme_post_bundle`) and answers `reboot:none` with no dial flip
  until the P6.5 compositor.
- `theme.go`: the server route `/api/theme/install` and the flip-page button keep their
  names; only the device wire the handler dials moved to the store door.
- `internal/orbfake/`: dropped the FORMAT 2 `serveInstall`, added `serveFb`, corrected the
  `serveBundle` docs to the sole-store-door contract.
- Contract and behavior tests repointed to `h_bundle_install` / `ThemeStore`, and the
  live-double store test now asserts the FORMAT 3 promise (ack `storing`/`reboot:none`,
  dial unchanged) rather than the old install-flips-active claim.

**Verification.** `go test ./...` green in both clones. The three previously-failing
contract tests (`TestDeviceRouteAllowlistMatchesTheFirmwaresUriTable`,
`TestEveryFirmwareDeviceRouteIsAllowedAndFakeable`, `TestFirmwareAddressesThemeVerbsByID`)
pass. All eight firmware host suites still pass — firmware sources are identical to the
§27-closed tree. `go vet ./...` clean.

**The two clones, trued.** `origin/main` fast-forwarded `9c92162 → f3e31d7` (no force: this
tree was a linear descendant; the sibling's commits arrived via the merge). The sibling
`../gorb-os` fast-forwarded `--ff-only` onto the same `f3e31d7`. Both clones now sit at one
identical `main`, clean, `0/0` against `origin/main`. The stale `dev2` branch (its five
ahead-commits already in `origin/main` by patch-id) is deleted locally and on `origin`.

**Consequence for the plan.** P6b's client half is DONE. The roadmap's remaining P6b item —
the hub-side theme **editor/preview** §27 named — and the larger FORMAT 3 threads (P6.5's
glass/flip, P7 wasm3 code tier, P8 OS-scheduled repaint) are still open and unrelated to the
ingest dialect; the §26 first-boot decision named there closed the same day (RULED: ship WITH
the flashed default — see the §26 ruling records).

## 29 — D33: the web release decides P6b's shape (RULED 2026-10-20, owner)

**The requirement, as heard.** The next orb-manager release is served from a server and
flashes over the browser's ESP Writer plugin — the Web Serial flow the ESPHome website
uses. The Go module must stay lightweight, must exist only to replace the one thing a
browser cannot do, and the rest of the code must be portable without it. D33 drives the
P6b editor decisions rather than following them.

**Three facts measured on this tree, which set what "lightweight" can mean.**

1. **The device answers no CORS header.** `main/` sets `Cache-Control` and
   `Content-Type` and never `Access-Control-Allow-*`, and the hub strips that header on
   the way back (`proxy.go:182`, pinned by `proxy_test.go:213`). A page hosted on a
   server cannot read an orb's API cross-origin, so the same-origin forwarder at
   `/orb/<ip>/api/v1/...` is not a convenience — it is what lets a web release reach a
   dial at all. The firmware's own provisioning page escapes this only because the orb
   serves that page and its single write runs `mode:'no-cors'` (`orb_net.c:4981`).
2. **The forwarder already carries a full-size theme.** `proxyRequestCap` is `4 << 20`
   (`security.go:383`). The largest legal FORMAT 3 bundle is its `art_off` at cap plus
   `ORB_THEME_SLOT_CAP`: the 128 B header and a region at `ORB_BUNDLE_GEOM_CAP` (0xF000)
   pushed to the 4 KiB sector line make 65,536, plus 4,128,768 — **exactly 4,194,304 B**.
   A theme that fills a slot fits the generic forwarder with no headroom and no Go
   assembly step.
3. **`orbnet.ContainerName` refused FORMAT 3 until this slice.** `themecontainer.go` required
   `f == themeFormat2` and `internal/orbfake` agreed with it. Since `7c0fd4b` the
   firmware refuses FORMAT 2. The hub rejected every file its devices accepted and
   forwarded every file they rejected. **Fixed 2026-10-20:** the reader now admits FORMAT 3
   at `ORB_BUNDLE3_ABI`, verifies the header's own CRC and both D29 install sums, walks the
   40-byte index records for the slug list, and refuses FORMAT 1 and 2 in the firmware's
   words; the double writes and gates FORMAT 3 on its own copy of the layout. The four
   readers are pinned against one committed file —
   `tests/fixtures/format3-pair.orbtheme`, a 603,392-byte two-section bundle written by
   `tools/make_bundle_fixture.py` with an animated sprite and a four-plate bank, beside a
   `.json` of the authority's own read-back. `--verify-c` re-runs the shipped C reader over
   it; `internal/orbnet/themecontainer_test.go` re-runs the hub's. The JS writer matches the
   same file, which is what makes the D33 parity claim checkable instead of asserted. That
   file pins the **container** dialect only: its `clock` section carries colour-only sprite
   rows, which `orb_clock3.c` refuses ("catalogue row 1 claims 16000 B of a 40x200 plane;
   that extent is 24000 B"), because a hand's plane needs an alpha stride. The projection
   leg therefore runs on the browser's own bake (§29 next bullet), and the compiled clock's
   golden stays `host_clock3_test.py`'s av-kit pair forge.


**What D33 decides for P6b.**

- **The browser owns the FORMAT 3 writer AND the FORMAT 3 read-back check.** D28 makes
  the firmware resolver the truth; D33 makes the browser the place the product has to
  reach. A Go writer leaves the web build unable to bake, and a Go-only verifier leaves it
  unable to gate. `tools/watch-composer/orbtheme-baker.js` (its FORMAT 3 section, copied
  into the hub's `web/composer/` by `make composer`) mirrors `tools/orbbundle.py`
  (`pack_blob` → `packBlob3`, `pack_index` → `packIndex3`, `pack_header3` → `packHeader3`,
  `write_bundle` → `writeBundle3`, `check_budget` → `checkBudget3`, plus `theme_schema`'s
  `check_element`/`check_table` as `checkElement`/`checkTable`) and mirrors
  `orb_bundle3_hdr_parse`'s refusal order in `verifyBundle3` when it re-reads what it wrote.
  The proof is the mirror test `_selftest/headless-bundle3.test.js`:
  `python3 tools/make_bundle_fixture.py --vectors <dir>` emits the reference bundle and its
  input model with the Python that defines the format, and the suite requires the browser's
  bytes to match the committed `tests/fixtures/format3-pair.orbtheme` byte for byte, then
  hands those bytes back to `read_bundle` so the authority vouches for them rather than the
  fixture vouching for itself. It needs no pillow and no numpy for the writer leg: the
  writer takes encoded pixels.
- **The bake path is in the browser too, and its gate is the projection, not the door.**
  `bank3(planes)` encodes RGBA planes the way `theme_schema.bank_bytes` costs them (RGB565
  colour then an A8 stride, so a masked plane is `w*h*3` and a colour-only bank `w*h*2`),
  and `bakeClock3({plate, hands, shadows, plates})` assembles a `clock` section under
  `orb_clock3.c`'s own rules: plate slot 0 full-panel and one keyframe, hand slots 0-4, a
  sprite row only as a shadow beneath a hand of the same slot, overlay at plate slot 1, and
  `tourbillon_n`/`bg_frames` refused outright because the delta and carriage planes a FORMAT
  3 clock section cannot carry. The pass line is deliberately the harder one — `orb_bundle.c`
  opening a bundle proves nothing about whether the dial can draw it — so
  `tools/verify_js_bake.py` compiles the shipped `orb_clock3.c` with the shipped
  `orb_bundle.c` behind it and projects the browser's bytes: the plate seats at colour_off 0,
  the first hand at 434,312 (= 466·466·2), and the catalogue accounts for the bank to the
  byte. `budget3(bytes)` answers to that bullet's promise, reading both D29 install sums back
  off finished bytes rather than estimating them from the model.
- **A browser bake from real Chrome pixels projects, and zero of the fifteen shipped presets
  qualify for it today.** _Superseded 2026-10-20 by §31.2: the animated-plate contract
  landed the same day, the motion table was measured, and 9 of 15 bake animated with zero
  refusals. Read §31.2 as the current number._ `_selftest/bake3-test.html` mounts the composer's own component,
  composes each preset's plate twice — frame 0 and the last frame of its loop — and calls the
  plate animated if any pixel moved. All fifteen fail. The least motion is `neon` at 40 px over
  a 15-frame loop and the most `kitetour` at 72,571 px over 8, and 14 of the 15 also carry
  complications a clock section has no field for — `aviator` alone has none, and still
  animates. This is not the bake failing; it is §25.3's
  rule measured against the product. `orb_clock3.c` gives a FORMAT 3 clock one static plate
  keyframe — it forces `bg_frames` to 0 and derives a one-frame gif block from the keyframe
  copy — so an animated geartrain has nowhere to ride until the complication mapping lands.
  The page therefore bakes a still of whichever preset qualifies first (today: none, so the
  skeleton still it uses is labelled a still), and the shipped projection accepts that bake:
  483,936 bytes, plate colour-only at `colour_off` 0, hands seated at (213,95) and (217,33),
  bank 479,840 B accounted to the byte. **The `.orbtheme` button must not be pointed at
  `bakeClock3` yet**: it would refuse every dial the gallery ships. What it owes instead is
  this sentence, in its own note, before an owner presses it. _Superseded the same day by
  §31.2's motion table and `exportTheme3` in the click path: the guard-measure-split-bake
  walk refuses by name, not by preset count._
- **No new Go format package enters the tree.** §22.3's install-end gate closes on the
  device, where it already landed (`orb_bundle.c:171-180`). Go's theme work shrinks to
  retargeting the identity read's dialect (fact 3) and forwarding bytes.
- **The budget meter is browser-side, and it is D29's authoring gate.** Both install sums
  shown before the bake and after, `== cap` accepted, refusal in the writer's own
  sentences.
- **The preview reads the element table, in JS.** D32's table is its only source. Pass
  line (b) is host-pinned: each preview row's rect and rotation centre equal the shipped
  pair's `clk_sprite_t` fields in `tests/fixtures/avkit-pair.h` — the same reference
  `tools/host_clock3_test.py` holds the C projection to. On-glass parity stays owed to
  P6.5's compositor, read back through `GET /api/v1/fb`.
- **The animated sprite is the animation carrier, and only four of the eight classes may
  carry one.** The sprite catalogue row is `{off, size, w, h}` and an element's `frame0`
  indexes it, so a bank of separately-stored keyframes is a FORMAT 3 fact today
  (`orb_bundle.h:184-193`, `ORB_BUNDLE_SPR_WORDS 4`, `ELEM_FRAMES_MAX 360` — av-kit's
  busiest bank uses 208). What the clock adapter refuses is the GIF **delta** mechanism
  specifically: `orb_clock3.c:238` rejects `plate.n_frames > 1` because FORMAT 2 stored
  the next frame's delta rects in the sprite row's `diffx/diffy/diffw/diffh`, four fields
  FORMAT 3's four-word catalogue row does not carry. `theme_schema.check_element` then
  narrows the choice further, and the editor has to honour it rather than discover it at
  bake time: **`sprite` and `hand` carry `n_frames` planes the OS advances** (`EF_OS_ADV`
  allowed); **`text` and `bank` carry `n_frames` planes the app advances** and refuse
  `EF_OS_ADV` outright ("holds app state, so the OS must not advance its frames"); **`layer`
  and `status` refuse `n_frames > 1`** ("is composited, not animated — it carries one
  frame, not N"), and `status` refuses the advance flag as well. `plate` and `ring` take
  both at the schema, and the compiled clock then refuses an animated plate in its own
  words. So an editor region that animates on the OS clock bakes to **one `sprite` row with
  `n_frames` planes**,
  size-gated by the 4,128,768 B cap — D29's measurement, not a guess. The plate behind it
  stays one keyframe. Animate anything on a compiled-dial clock section and the refusal is
  `orb_clock3.c`'s: that adapter maps `plate` slots 0-1, `hand` slots 0-4 and `sprite`
  slots 0-4 (its shadows) and names no field for a multi-frame sprite — it is the shipped
  compiled clock's reader, not the platform's compositor, and §25.3 rules that shape in
  "when a kit that needs them is on the bench". Pass line (a), installs and lists `OK:
  true`, is reachable today; pass line (b), it moves on glass, is P6.5's.
- **The app-offer reader moves to JS.** The bake-time intersection (Decision D) reads the
  `.orbapp` offer from the file the operator picks, so it needs a JS reader for
  `orbapp.py`'s manifest rather than a new Go client. D26's install-time refusal on the
  device stays the authority.
- **The cross-product release pack is a browser artifact.** `Watch Composer.dc.html:1584`
  already writes a STORE-method zip in JS. A theme×apps set is that zip with a manifest
  and the FORMAT 3 bundle inside, and installing one is the existing forwarder carrying
  the members in order through doors already allowlisted (`sd/app`, `apps/install`,
  `sd/theme`, `sd/bundle`). No `cmd/orbset`, and no firmware-adjacent Go.

**What stays in Go, and why each piece is irreducible:** the page host, the same-origin
forwarder with its route allowlist and address grant, the fleet store and serial console
the desktop build uses, and the embedded firmware bundle. Flashing moves to the browser
plugin. The desktop binary keeps its own flasher, because a person on a cable with no
server still needs one.

## 30 — The sibling fork is merged: the hub's FORMAT 2 gate was a real bug; both clones trued again — 2026-10-20, `8ecc8d3`

**Why this existed.** §28 trued both clones at `f3e31d7`. The sibling `../gorb-os`
then drifted again: 4 new commits, 7 behind. Two threads, different verdicts.

**The hub commit (`0aaaabc`, KEPT as `e891544`).** §28's `f3e31d7` renamed the device
verb and fixed the allowlist, but it left `themecontainer.go` gating `format == 2` —
this tree's hub rejected every FORMAT 3 bundle the firmware accepted since `7c0fd4b`.
The sibling found and fixed that real bug, not a duplicate of §28's work: FORMAT 3 at
ABI v3, the firmware's own refusal words, header-CRC re-check, both D29 install sums,
the 40-byte index walk, one fixture (`tests/fixtures/format3-pair.orbtheme`) pinning
all four readers, and `orbfake` gating FORMAT 3 from its own layout copy so a test
cannot read its fixture through the implementation under test. Dropping it would have
restored the broken gate.

**The composer thread (3 commits, KEPT as `e7d0c8e`/`568f018`/`8ecc8d3`).** The
browser FORMAT 3 baker: `orbtheme-baker.js` `writeBundle3`, the mirror suite
`headless-bundle3.test.js`, `bake3-test.html`, the fixture generator and
`verify_js_bake.py`, and the §29 ruling they carry. Genuinely new work on §25's
re-bake thread; nothing in this tree duplicated it.

**The merge.** `git rebase origin/main` onto `7f30bbb` replayed all four clean —
zero conflicts, because the two orbfake changes (the sibling's FORMAT 3 gate, our
`serveFlip` from `7d57f2f`) touch disjoint regions, and the docs additions land in
disjoint file sections. Pre-rebase state tagged `sibling-backup-56dffd3`.

**Verification.** `go vet` clean and 10/10 hub packages pass on BOTH clones — the
contract battery runs against this tree's flip-door firmware. `host_sd_test` and
`host_tz_test` green. `make_bundle_fixture.py --verify-c` reads the fixture as the
authority wrote it (2 sections, 832 B region, 599,296 B art). The node mirror suite:
RESULT PASS, 72 checks, including the shipped `orb_clock3.c` projecting the browser
bake — the byte-identical-to-authority claim §25 ruled holds across the merge.
`main/` is untouched by all four commits (`git diff origin/main..HEAD -- main/`
empty), so every firmware result on this tree still stands.

**The two clones, trued.** `origin/main` fast-forwarded `7f30bbb → 8ecc8d3` (no
force). `../gorb-os` pushed from; this tree `--ff-only` onto the same `8ecc8d3`.
Both clean, `0/0` against `origin/main` — §28's invariant restored.

## 31 — Animated plate: the FORMAT 3 contract for keyframe background banks — RULED and SLICED 2026-10-20

**Why now.** The owner asked the editor for a FORMAT 3 export and a send-to-orb, and
found neither (§29's measurement explains the first: all fifteen presets animate their
plate, and the compiled clock refuses a plate that names more than one keyframe). Ruled
direction: design the plate-multi-frame extension first, so animated presets ship whole
rather than stilled. This section is that design.

**The finding that sets the shape: no format bump is needed.** Every byte an animated
background would carry is already legal FORMAT 3. The clock blob's 26-word dialect
(`orb_bundle.h:47`, gate `orb_bundle.c:249`) already names `bg_frames` (w9), `bg_fps`
(w10), `bg_loop` (w11), `bg_every` (w12), `bg_mode` (w21) and `gif_frames` (w23); the
element row already carries `frame0`/`n_frames` with `ELEM_FRAMES_MAX 360`; the schema
already lets a `plate` take frames and `EF_OS_ADV` (§29's own words: "plate and ring take
both at the schema, and the compiled clock then refuses an animated plate in its own
words"). The two refusals that stand between a preset and the glass are projection
behaviour, not format: `orb_clock3.c:277` rejects `bg_frames != 0` and `:303` rejects
`plate.n_frames != 1`. The planes need no new machinery — this is the carriage mechanism
(D32): contiguous keyframe planes in the catalogue, OS-advanced at a named fps. FORMAT
2's delta-GIF needs the rects/delays subtables a bundle blob has no room for
(`BLOB_COUNT_WORDS` is n_elem/n_spr/n_scalars/slug_len — there is no rects count);
keyframes do not.

**The contract, stated as acceptance rules.** A clock section MAY carry an animated
background iff, and the projection refuses the whole dial otherwise (refuse-whole, D32's
policy):

1. The animation rides **the plate row itself**: class `plate`, slot 0, full-panel
   (existing rule), `n_frames = N`, `frame0 = k`. Slot 1 (glass) and every other class
   keep `n_frames == 1`.
2. `scalars.bg_mode == 0` (keyframes). Mode 1 (delta bank) keeps §25.3's refusal, in
   those words — a delta bank is still unruled, not merely unimplemented.
   **Superseded 2026-10-30** by `docs/history/unified-render-path-design-2026-10-30.md`
   (`fc3028e`/`4cd3107` … `6f818e0`): every moving plate, a caged one included, bakes as
   the v4 delta bank the reader already admits, and the keyframe plate is read only for
   installed themes.
3. `scalars.bg_frames == N − 1` — FORMAT 2's own semantics ("distinct extra plate
   frames"), mirroring the carriage's scalar/row cross-check (`:264`): the scalars and
   the row must name one animation.
4. The N plate planes are contiguous in catalogue order at `frame0`, each exactly
   `scr_w·scr_h·2` B (colour-only, `PLATE_BYTES_T`). The §25.3 byte-for-byte accounting
   already proves the bank inside the art region; this pins its shape.
5. `2 ≤ N ≤ CLK_BG_MAX 16` when `bg_frames > 0`; `bg_fps` obeys the same free-u16 rule
   tourbillon_fps got (D32 ruling C): projection validates the shape, runtime picks the
   rung. `bg_loop`/`bg_every` ride as authored.
6. `gif_frames == 0` (no delta vocabulary is honoured by this shape; av-kit's
   source-truth `gif_frames 15` under a still plate stays legal exactly as §25.3 ruled,
   because nothing is claimed of it).

**Cost is the real constraint, and it is arithmetic, not opinion.** A full-panel keyframe
is 434,312 B (466², RGB565, colour-only). Against D29's 4,128,768 B bundle cap: a body the
size of av-kit's art (1,173,563 B) leaves **6 plate frames**; a bare plate-plus-hands kit
reaches 9. `ELEM_FRAMES_MAX` never binds here; the cap does. `theme_schema` gains the
authoring check — `N·scr_w·scr_h·2 + Σ other planes ≤ slot cap` — so the editor refuses in
the writer's own sentence at design time, not the installer at store time.

**Consumer and the rate question.** The bank lands in `clk_theme_t` as plane records: a
new `clk_sprite_t bg[CLK_BG_MAX]` plus a count. The FORMAT 2 fields at `clk_types.h:45-58`
describe a rects world this shape does not use; the record carries planes, not offsets.
`clock_view` grows a third standalone object beside the carriage (`s_car`, §23.11): one
LVGL image, full-panel, behind everything, `src` swapped per advance, loop per
`bg_loop`/`bg_every`. Its flush cost is the panel's worst case — every advance
invalidates all 466 rows. The nearest measured figure is the D32 bench: a carriage face
min'd at **6 fps flush-bound**, and that animated a 146² region plus the hands. Until P8
puts a real rung ladder on the dial, the honest policy is: request `bg_fps`, expect the
flush floor, and let P8's measured table set the ceiling. §23.11's bench idiom repeats:
the shipped bake carries the fps the bench measured, not the fps the preset loops at.

**Which presets survive is a measurement, not a claim.** §29's motion numbers were
first-vs-last frame; a loop's true motion is the union of consecutive-frame diffs (the
bake3-test idiom, widened). A preset whose motion is local bakes better as a **static
plate plus a masked sprite row** at the motion's bounding box — §29's ruled animation
carrier, and 15 frames of a 120² region costs 648 KB, not 6.5 MB. A preset with
whole-panel motion (kitetour's 72,571 px per loop is the signature) must fit N keyframes
under the cap or reduce frames. The bake tells the truth per preset; no preset is
promised an export before its motion union has been measured.

**The editor slice, in order.** (1) `orbtheme-baker.js`: `bakeClock3` stops forcing
`bg_frames` to 0 and accepts plate keyframes under rules 1-6; the composer's export
computes each preset's motion union and picks plate-bank or sprite-region by the cap
arithmetic; the `.orbtheme` note (line 364) is rewritten from FORMAT 2's
`/orbtheme/<sha256>` world to the FORMAT 3 store/flip story, carrying §29's refusal
sentence for whatever the split cannot. (2) Firmware: `orb_clock3.c` replaces the two
refusals with the cross-checks above; `clk_types.h` grows `CLK_BG_MAX` and the plane
array; `clock_view.c` grows the bg consumer beside the carriage's. (3) Proof:
`host_clock3_test.py` goldens the animated projection; `verify_js_bake.py` projects a
browser-baked animated bundle through the shipped C; `mut_rebake.py` gains mutants
(bg_frames/row disagreement, non-contiguous plate bank, animated glass, over-cap N);
`headless-bundle3.test.js` re-pins the mirror; the bench runs the `bench_d32.sh` idiom on
an animated bundle and `fbgrab` settles glass-versus-requested-fps.

**One hardening asked alongside.** The index's per-section `abi_min`/`abi_max`
(`orb_bundle.c:391-392`) are parsed and enforced by nobody. This extension deliberately
needs no bump — which makes it exactly the day those fields were promised for. Wiring one
check (`abi_min > ORB_BUNDLE3_ABI` refuses the section with the firmware-too-old sentence)
costs four lines and makes the next dialect change negotiable per section instead of
bundle-wide.

**What this deliberately does not buy.** Send-to-orb from the composer page: the boards
serve no CORS headers, so the push rides the hub's `/api/theme/upload` — already FORMAT
3-correct and demonstrated live on orb-B with store, flip and delete. (That push landed
in §31.3: the composer's Device-theme button still downloads, and a hub-served page now
also offers a Send-to-orb button on that same door.) Delta-GIF backgrounds: unruled, per rule 2. Glass
animation: refused by rule 1 — the crystal composites, it does not loop.

**Ruling asked of the owner.** Accept rules 1-6 as the plate-bank contract (keyframes
only, delta still refused); accept `CLK_BG_MAX 16` with the cap arithmetic as the binding
limit; accept motion-split bake policy (plate bank vs sprite region, chosen by the
authoring check); accept or defer the per-section abi enforcement.

### 31.1 — The ruling and the landed slices (2026-10-20)

**Ruled.** The owner accepted the contract and set the first cut: rules 1-6 stand as the
plate-bank contract, `CLK_BG_MAX 16` is the bound with the D29 cap as the real limit, and
"start on the baker and the projection" opened slices 1-2 the same day. The per-section
abi check stays on the shelf — deferred, not refused; four lines when the next dialect
change needs it.

**Slice: projection + pair mirror.** `orb_clock3.c` replaced its two refusals with the
cross-checks: the delta-vocabulary and capacity guards sit with the scalars, the
row/scalar one-length, gif-disagreement and one-shot-tempo guards sit with the plate, and
the plate-off seating guard sits after the row bounds are proved. The catalogue's
colour-only rule generalized from "row 0" to "the plate's plane range" — keyframes cost
`w*h*2` like the plate, and the walk accounts them at that. On success the projection now
fills the plate-frame table with one offset per extra plane (`io->bg_frames[0..N-2]`);
a still plate keeps the single keyframe row it always wrote. The glass rule (no animated
overlay) fires in the table walk itself, before any offset is trusted. `bake_clock.py
--from-bundle` says the same sentences in the same order, and its rebuilt `.h` carries
the bank in the `clk_bg_frames` array the pair has always had — `baked_frames` now fills
from the catalogue, so a rebuilt pair and a kit pair remain one definition. `CLK_BG_MAX`
moved from `orb_sched.c`'s private 8 into `clk_types.h` as the shared 16; `orb_theme.c`'s
dead `BG_FRAMES_MAX` comment-pointer died with the move.

**The consumer needed no new object.** §31's step (2) had `clock_view.c` growing a bg
consumer "beside the carriage's"; the walk of the shipped code found the consumer already
live: `orb_sched.c`'s classic bgAnim path (`orb_bg_bg_live`, `build_bg_dscs`,
`orb_bg_frame_now`, `orb_bg_show_plate_frame`) is FORMAT 2's whole-plane flipper, it
reads exactly the theme scalars and the `clk_bg_frames` table the projection now fills,
and the install path already wires them (`s_geo.bg_frames = s_b3_bgf`). What FORMAT 3
never did was feed it. An installed animated theme therefore flips at `orb_sched_bg_rate`
— the dialect's own ladder, the same one the kit path drove — with no new runtime code.
The flush floor (§23.11's ~6 fps for full-panel invalidations) still binds until P8's
rung table; the ladder is requested tempo, not delivered glass.

**Slice: baker.** `bakeClock3` takes `plate.frames`, an array of two or more whole-panel
planes: they enter contiguous and colour-only under one row, the scalars cross-set
(`bg_frames = N-1`, `bg_mode` 0, `gif_frames` 0), a bank with no stated tempo means a
loop at `every: 1` (what every FORMAT 2 bgAnim kit was), and an explicit one-shot without
an fps is refused rather than frozen. The D29 sum is checked against the assembled bank
before the write, in a sentence that names the keyframe cost so an owner can trade
frames. `rowFrames()` is the one new writer helper; every existing refusal keeps its
sentence.

**Proof.** `host_clock3_test.py` grew four mirrored REFUSALS vectors and a §31 battery: a
three-keyframe bank forged from the shipped pair projects at both ends, its plate-frame
table lands at the keyframes' own offsets, its rebuilt `.h` carries `clk_bg_frames[2]`,
and five bank-only lies (scalar disagreement, delta-mode claim, off-plate start, masked
keyframe, shuffled bank) draw the projection's own sentence at both ends. The mutant
anchors moved with the guards they pin — the zero-frame backstop now drives the plate
floor, and the catalogue-seat mutant moved to a hand row because the generalized walk
catches a plate-row lie first. 303 checks, 0 failures, with `--mutations` across 17
guards. `headless-bundle3.test.js` grew §31's accept side (row, catalogue costs, scalar
cross-set, art sum) and five authoring refusals, and its projection-parity step now runs
both bakes through the shipped C — `plate bank: 2 extra keyframes at 434312, 868624`
printed from `verify_js_bake.py`, which learned to report the table. 82 JS checks, all
six suites green, all 24 host suites green, `idf.py build` clean.

### 31.2 — the split landed, the glass said yes (2026-10-20, same day as the ruling)

**The bench passed on orb-B (`v1.1.0+acc917e`).** `tools/bench_d31.sh` with its fixture
`tools/bench_d31_bundle.py`: the shipped av-kit dial with its still plate replaced by a
four-frame keyframe bank of a turning medallion (colour-only planes at the catalogue
head, `bg_frames 3, bg_fps 8, bg_loop 1`), host-projected through the shipped C and
mirrored by `--from-bundle` before a board is touched. The device agreed with the host
to the byte: the boot line — a line §31 added to the loader for exactly this grep —
reads `plate bank: 4 keyframes @ 8 fps, loop`; the flip landed it live (`live=slot-B`,
`active=d31-anim`, press-to-boundary 1 s, refill 384 ms / 2,478,080 B). Two `fbgrab`s
0.16 s apart across one bank stride diffed **80.41%** and **4.65%** of pixels (loop
phase decides which frame pair lands; hands alone account for under 1% — the plate is
moving on the glass). The heap question the ruling reserved for the bench: `heap_psram`
7,472,728 → 4,982,352 across the flip, the bundle's own 2.48 MB footprint, no surprise.

**The tempo question §31.1 left open, answered (§31.1 step 5):** requested `bg_fps 8`
lands the ladder at `every=2` per ≈ 62 ms, and the steady clock on the animated face
measured **min 5 / median 7 / max 8** over the bench's 30 s window, first settling
second excluded. No ladder clamp is needed at 8: the flush floor for a whole-panel bank
is ~5 fps on this board, every shipped tourbillon loop runs at 4, and 4 sits inside the
floor with margin. The first bench run's FAIL was the bench's own gate counting the
flip's settle second as the floor — the window now starts 3 s past the boundary, which
is the difference between measuring the flush floor and measuring the reboot.

**The motion table, measured as §31 ordered it (step 3).**
`tools/watch-composer/_selftest/motion-test.html` mounts every shipped preset through
the component (with its real train, cfg and case — the live pick's state, which
bake3-test's design-only mount left classic: the caged presets' unions differ by half
between the two mounts), composes the plate at every frame including the wrap, and
feeds the consecutive-frame union and its bbox to **`GorbBake.splitPolicy3`** — one
policy function for sweep, composer, and suite alike (still under a 0.1%-panel shimmer
band; carriage bank first when the box is local AND the train is caged — superseded for
orbital dials by the 2026-10-22 correction, which prices the row on the carriage's own
box and refuses rather than bank an orbital carriage; plate keyframe
bank next, thinned by frame step before it ever refuses; the refusal sentence names the
byte it tripped on). Fifteen presets, fifteen honest verdicts, zero refusals:

| carrier | presets | figures |
|---|---|---|
| bank at native tempo | skeleton, orbital, opentour, kitetour | 8 keyframes @ 4 fps, 3,474,496 B |
| bank, thinned | calendar, regulator (÷2), modern (÷3), sector, diver (÷2) | 7–8 keyframes, 3.0–3.5 MB |
| still (shimmer) | aviator, station, luna, neon, phase, perpetual | union 47–65 px — AA jitter RGB565 swallows |
| carriage (sprite) | none today | every local box measured un-caged; every caged train measured whole-panel. **Voided by the 2026-10-22 correction below: the row was the gate, not the presets. Orbital and kite carriage take the row today, and an orbital carriage that will not fit refuses instead of banking.** |

§29's "0 of 15 qualify" is superseded: 9 of 15 bake animated today, 6 bake as the
stills they already are. The carriage carrier (`bakeClock3`'s `carriage` row — hand
slot 5, masked contiguous planes, `tourbillon_n/fps` cross-set, four refusals mirroring
the projection, C-parity proved) ships idle on this table and ready for the first
custom dial whose motion measures local on a caged train.

**The still-dial hand-AA ruling (2026-10-30).** The table's shimmer row priced AA
jitter on a still dial's re-composite union — 47–65 px, which RGB565 swallows at
nearest. The straight bar hands themselves read jaggy at certain angles, and the Oct
10 findings' 40 ms/frame AA ban applies to hands re-posed OVER an animated carrier,
not to a still plate. The dial now decides per layer, from the words this table's
split already wrote into every bake: `clock_view.c`'s `hand_aa_for()` gives LVGL's
4-tap rotation to the slow hands of a still dial (no delta bank, no plate frames, no
carriage) and keeps nearest for the layer whose beat is the hot tick — a sweeping
seconds hand, so a sweeping Station's per-tick flush is untouched and no rung can
demote from this change. No new bit: an appended scalar would refuse every installed
bundle (`orb_bundle.c` enforces the 26-word dialect exactly), and the carrier class
is already carried. The wedge marking needs no pad change — `SWEPT_PAD=3` exists
precisely for the transform's fringe. Boot reports the verdict on one line
(`hand AA: …`); `tools/host_hand_aa_test.py` mirrors and mutates the rule; the
composer's `assetFits` up-resample refusal stands, since banked dials and the
sweeping seconds keep paying nearest.

**Bench verdict on that ruling (2026-10-30, orb-A, Station, v1.1.37).** The rule is
live and the grant is real, but the granted hands do not read smoother to the eye, and
the operator's report of "no visible AA" is correct rather than a flash failure. Measured
off the panel mirror (`tools/fbgrab.py`), angle-invariant edge statistics, so a moving
dial is comparable frame to frame: hard-step edge pixels 2086 with the filter forced off
everywhere, ~1980 with the shipped hour/minute grant, 1823 with the filter also on the
sweeping seconds hand. Frame-to-frame repeat of that count is 0.25%, so the ~5% shift the
grant produces is real and small. Two reasons, both properties of the art and the ruling
rather than of the plumbing: Station sweeps, so the one hand whose motion puts an edge
under scrutiny is the layer the ruling holds at nearest; and the baked A8 already carries
its own edge ramp, so 4-tap resampling of an already-soft edge adds little — the same fact
the retired `make_layer` comment asserted. Forcing the filter onto the sweep buys the 12.6%
hard-edge reduction and costs 11.4% of the tick rate (7.43 -> 6.58 fps, mean flush
119 -> 142 ms) on the hot tick, which is the regression the ruling exists to prevent, so the
sweep stays at nearest. A dial that needs visibly smooth hands gets it from a bake whose art
is hard-edged before rotation, not from this sampler.

**The composer slice (step 4).** The Device-theme button runs `exportTheme3`: guard,
measure, split, bake, download — the walk in the click path, the status line naming
the carrier and the art meter, the note stating the comp-table refusal BEFORE the press
for the six comp presets (the clock's comp mapping remains the open §31-adjacent slice).
The note div now tells the FORMAT 3 store/flip contract the watch actually implements.
`headless-ui.test.js` follows the new note text; `headless-bundle3.test.js` grew the
carriage section and nine `splitPolicy3` checks (96 JS checks, all six suites green,
all 24 host suites green, `idf.py build` clean).

**Correction, same evening — the guard lied and the note disagreed with it.** The
export refused any design with any comp row and quoted the raw count: Skeleton, the
composer's default dial, pressed to "shows 2 live complications" while its own button
note had promised the bake — an opening is a hole in the baked plate and a decorative
flare is engraving, both shipped untouched by FORMAT 3. The refusal and the note now
count through one predicate the baker exports (`GorbBake.liveComps3`): live is a window
showing calendar text, a moon, any subdial (its hand is not a baked slot), and a
date-printing flare; an unknown type counts live, so the safe direction stays a refusal
the author can see. Four bundle3 checks pin it. The shipped bake set narrows from the
sweep table's motion verdict to what the button actually carries today: **sector,
orbital, kitetour bake as banks; aviator, station bake as stills; the other ten
presets refuse** with an honest live count, until the comp-table bake lands.

**§31's last slice landed the same day: the comp-table bake.** `GorbBake.compPlan3`
turns the design's live comps into window rows the dial drives from its own calendar
(D32 rulings A/B): calendar windows take `date`/31, `weekday`/7, `month`/12; a moon
takes `moon_age`/30; a subdial takes its scale's domain (`second`/60, `date`/31,
`weekday`/7, `month`/12, `hour12`/12) — its pointer is 60 whole dials, snapping to
whole values where a FORMAT 2 aux row interpolated. Live means data-driven, so the
predicate grew one more static exemption: a subdial with no scale has no hand and
rides inside the plate. A hosted row orders before its host, because the runtime
paints its bottom bucket in record order and a host tile carries a punched aperture.
`bakeClock3` takes `o.comps` and refuses every shape `orb_clock3.c` would refuse —
slot, source, count against domain, box on the panel, rung, one extent — in the dial's
own words; `splitPolicy3` takes `m.compB` and thins the bank for the tile bill before
it refuses, naming the cost. The composer's `compPass3` renders each row at every
domain value through a new `compOnly` filter in the engine (it narrows the comp layers
AND the hand pass, so centre hands never bake into tiles and a hosted tile stands on
its subdial's plate with no frozen hand in it), crops to the footprint the pixels
actually moved against the plate beneath, masks every texel the value did not change
(diff-alpha, so the bank keeps painting through the tile and an open-centre subdial
stays open over a moving train — correctness, not compression: the stride is raw),
and punches the hosted apertures on host tiles. Plate frames now measure with live
comps hidden: a subdial hand is the row's motion, not the bank's. No ABI bump: the
bundle route stamps `GEOM_ABI3` at the header and both index ends, and the 19-word
rows are that dialect's own D32 columns.

**Proof and the shipped set.** `headless-bundle3.test.js` grew 26 checks (122 total):
plan mapping and hosted ordering on the calendar/regulator/phase shapes, six refusal
sentences, the bank walk (rows, contiguous masked catalogue, stride sums), the ABI
declaration, and the two policy cases where comp bytes thin or defeat the bank.
`verify_js_bake.py` prints the projected comp rows and the suite pins the shipped
`orb_clock3.c` seating `date` over 31 plates from value 1 and `second` over 60. All
six JS suites, `host_clock3_test` (269 checks) and the comp-math family stay green;
`bake3-test.html` reports every preset's plan and bakes the mounted dial's real tiles
through the component's own `compPass3`. All fifteen presets plan a comp table or
need none, and 15 of 15 take the sweep's verdict; the carrier choice and the D29
budget still decide each bake — Skeleton's 78.5 px small-seconds costs 3.8 MB in 60
plates and the guard refuses it by that number, so the author shrinks the dial.
Datetext flares and the text/value sources stay refused: the element row carries no
glyph fields, and the FORMAT 2 strip path remains the route for those.

**Still open on this contract:** P8 consolidating the delivered-fps ladder across
bank sizes. The hub's send-to-orb round is now closed by §31.3.

#### §31.3 The send-to-orb round: the composer pushes on the hub's existing door

**Landed (2026-10-21), the slice §31.1 named as its one held item.** A composed dial
reaches the orb without a manual download-then-reupload. The hub's `/api/theme/upload`
was already the FORMAT 3 receiver (§31.2, proven live); the missing half was the *push*
from the composer frame. It is now there, and it is deliberately small.

**What the composer does, and does not, do.** The `Watch Composer.dc.html` owns its side
alone (`tools/watch-composer`, embedded by `make composer`). No board route, no
`orb_net.c` change. The hub's Go side changed by one line: `serveComposer` now calls
`setLaunchToken` when it serves the entry document, so the Send button's same-origin POST
authenticates on the `orb_token` cookie even when the operator deep-linked straight to
`/composer/` without loading the hub's own front page first — the case where the button
would otherwise 403 "reload the page" on a page already reloaded.

**Hub mode is the whole gate.** `exportTheme3({send})` runs the *identical* walk — guard,
`compPlan3`/`pointerPlan3` refusal, motion measure, re-settle check, split, bake — and only
the last step branches: `send` calls `postTheme3ToOrb` instead of `download`. So a sent
dial is byte-for-byte the dial a downloaded one ships. The Send button renders only under
a hub (`hubSend3`: `location.protocol` is http/https); opened from the filesystem the
composer has no door to dial and no orb address, so `sendNote` reads `no hub` and the
button hides, leaving the download as the one export. The orb address is never typed
here: `hubOrbIp` reads `/api/orb/known` at press time (cached once) and pushes to the
address the hub learned over the cable or was handed, so a board on a new DHCP lease
cannot leave the button dialing a stale IP.

**The store/flip contract is honored, not glossed.** The status names the send a *store*
into the slot the glass is not drawing — "the orb verifies it, files it, and nothing
flips or reboots on its own" — the same wording discipline the hub's own store reply uses
("stored <name> in slot <n> — press Put it on the dial", `web/app.js`). A store never
moves the dial: the flip is a separate press that reboots the orb onto the new face
(D13 deleted the pending-reboot key; the firmware's store door answers `reboot:none`).
The one device decision an
upload carries, `?overwrite=1`, is asked for only after the firmware refused a different
theme under the same name, mirroring `web/app.js` verbatim, so a composer press and a
Manage-card upload behave as one tool.

**The contract, pinned both ways.** `headless-ui.test.js` runs the send path with no
network: it proves `isHub`/`sendToOrb`/`sendNote` are bound, that no `location` means
`no hub` (button hidden, never thrown on), that an http location turns the note to the
push door, and that a hub with no loaded orb refuses with an actionable sentence that
leaves the download as the exit. On the Go side `TestComposerEntryCarriesLaunchToken`
pins the cookie onto the entry document and OFF the byte-exact sibling scripts, so the
one hardening cannot silently widen to serving the token on every asset.





### Re-recorded after a working-tree revert: D32 and D33

The plan file lost this session's P6.1–P6.3 records during a stash/pop cycle in the
middle of D34's work, and git never held a commit with them. They are re-recorded here in
condensed form, because D34's ruling cites them. The code, the tests and the commit
messages are the authority; this section is the memory.

- **D32 (P6.1, landed): an element row carries three appended columns — `order u8`,
  `kind u8`, `src u8` — and the class decides which vocabulary `src` is read in.** The
  append was made safe by the stride rule §23.10 already established: the reader derives
  the row width from the blob's own length equality, so a missing column reads zero,
  `ELEMENT_WORDS_MIN` stays at 17, and the shipped av kit reads unchanged. `kind` is
  `CLK_KIND_{WINDOW,FLARE,SECTOR,HAND}` re-used from the complications, and `src` is the
  `ELEM_SRC_*` family. Ruling: the class owns the reading. A BANK row's `src` names a
  plate sequence; a WINDOW row's names the value that picks one. An appended class is the
  only way a new kind of thing may enter, and a class never renumbers — a renumber is what
  an ABI bump is FOR.
- **D33 (P6.3, landed): one carrier for one motion, and the motion is what the author
  named.** §31 closed with the bank, the carrier the author pre-renders. The sweep table's
  motion verdict and the guard's live-count are the same number seen from two ends, and
  the table's two corrections matter: **sector and orbital bake as banks** (their motion is
  a value changing which plate shows, and an author who wants it smooth gets plates), and
  a **sub-dial hand is not a motion an author chose** — it is the indication, so it must
  not arrive as sixty whole dials. That second correction is the sentence that made D34
  this slice's subject rather than a later one. A date window is `src window / domain
  date(31) / kind window`, and the refusal names the author's own design rather than a
  budget: the author knows which comp they placed and cannot compute a projection.

### §34 and §35, corrected

§34's line previously claimed the guard's ratio "does its work inside a carrier the author
chose". It did not: the ratio priced a carrier the author was handed. An author with a
seconds-hand sub-dial had no carrier to choose between, and D34 gives them the second one.
§35's sweep table previously said `sector / orbital / skeleton / regulator — data-driven
complication: the carrier IS the bank`. That row was never true of any dial: `compPlan3`
maps a live comp to one WINDOW row, so every live comp on every dial baked as one plate;
Skeleton's live `second`/`sunrise`/`sunset` are calendar text a window shows; Regulator's
subdials are whole dials; Kite Tourbillon's seconds are an `IDX6` index a hand rotates
through and the guard's own words call a keyframe bank in disguise — and it had no
carriage row, so its tourbillon never turned. The table now reads **banks** for sector,
orbital, kitetour and regulator, **stills** for aviator and station, and **refused** for
the other ten.

### D34: a theme-named pointer is a row, and the theme writes its own drive

**Slice.** P6.3's fourth consumer. `docs/orb-clock3-complications.md` §6.2 and §8.1 name
it: *"the right shape for a 78.5 px sub-dial seconds hand is one small sprite that moves,
not sixty whole dials — and the class to carry it is a HAND or a newly-named pointer
slot, not a BANK."* This is the pointer row.

**Why the platform needed it.** The guard already ruled that an animation conveying a
state rather than motion must be data-driven — `orb_compcalc.c`'s words, next to the
sentence quoting Skeleton's 78.5 px small seconds at 3.8 MB and the rule that a bank over
20 % of the art slot is "the wrong tool". So the platform had already refused the keyframe
bank for a sub-dial hand, had built `CLK_KIND_FLARE` ("one sprite picked by value") for
exactly that indication, and had shipped **no path to it**: `compPlan3` maps a live comp
to one window row, names one alternative, and that alternative is the bank the guard
calls the wrong tool. An author wanting a running seconds sub-dial either paid the number
the guard quotes or pre-rendered the hand into the plate and lost the motion the
indication is made of. The gap was not a missing nicety; it was the guard pointing at a
tool the toolchain had not built.

**A. An appended class, carrying its own drive.** `ORB_ASSET_AUX` / `CLASS_AUX` is **8**,
appended at the top, and the only place a class may enter. A BANK row addressing comp 8
in the 560×16 model would claim a slot no vocabulary names; an appended class names nine,
and the ninth is a different kind of thing. Four columns arrive past D32's pair —
`span i16`, `zero i16`, `value_min u16`, `value_max u16` — so the row is **23 words**
where D32 wrote 19. D32 proved the append-only trick works (the shipped av kit's 17-word
rows still read, because the stride is derived from the blob's geometry length and a
column past the row's width reads zero) and D34 reuses it verbatim: `ELEMENT_WORDS_MIN`
stays at 17, the stride gate becomes `[17, scalars + n_elem*23]`, and every bundle written
before the carriage, the complications and the pointer still installs. 16 bytes a row is
the honest price, against the 3.8 MB the guard quoted.

**B. The motion IS the unit; no column claims the unit separately.**
`CLK_MOTION_ROTATE 0 / RETROGRADE 1 / INDEXED 2` keep the ids `clk_aux_t.kind` always
carried; `SLIDE_X 3 / SLIDE_Y 4` are the append that lets a pointer travel in pixels,
which is what a power-reserve bar and a linear date scale need and no rotation of a
sprite can imitate. On the three angles `span`/`zero` are tenths of a degree; on the two
slides, pixels along the named axis. A separate unit column would be a second source of
truth about the same byte, and the contradicting pair it would allow — an angle's span on
a row whose unit says pixels — would arrive as a dial whose hands move at a fifth of
their designed travel. One vocabulary, so a row cannot state a motion and a unit that
disagree.

**C. One arithmetic, read two ways.** `aux_travel()` holds
`zero + value*span/value_max` **once**; `aux_angle_10()` adds the retrograde clamp and the
turn wrap, `aux_offset_px()` adds neither. That is the entire difference between a
rotation and a slide, and it is why a slide reuses every mark a rotation pays for: a slide
enters the compositor as its sprite with `centerx`/`centery` displaced and `ang_10 = 0`,
which takes `gfx_paint_ctx_init()`'s **static** path (its `rot` is false at a whole turn),
so `gfx_swept_box`, the row marks and the per-role blend accounting are the ones every
layer already uses and `main/gfx/` grows no mode. `host_comp_math_test` lifts both
readings and scores 6353 vectors with 16/16 mutants caught — including two retrograde
records whose zero already sits past their own span, the only shape that exercises the
clamp. `--mutations` proved that: the clamp survived as dead code until those vectors
existed. Clamping rather than bouncing is deliberate — `tm_mday` returns to 1 without ever
passing 31, so clamping at the span *is* the mechanical reach-and-jump-home, with no state
to carry.

**D. What a row may not carry, and where each refusal lives.** One slot, one plate
(`n_frames != 1` is a bank wearing an AUX label). Not `none` (a row that never moves is
plate art written as a row), nor `text`/`value` (D32's refusals, inherited). `vmax` may
not be 0: the bake divides by the domain, and a row whose domain cannot divide is not a
pointer parked at its zero but a bug wearing a legal row. A rotation's pivot lies inside
its own plate, the HAND rule inherited for the HAND reason. An angle's span stays inside
one turn — **±3600, not the ±36000 a first draft wrote**: one turn is 3600 tenths and the
column is an `i16`, so a 36000 bound is an arm that can never catch a limb, which
`-Wtype-limits` said out loud on the first build. A slide's span and zero stay inside the
panel. All of it is mirrored rule-for-rule in `theme_schema.check_element`, the baker's
`checkElement`, and `orb_clock3.c`'s AUX projection, in the dial's own sentences.

**E. No flag borrows a meaning the theme never wrote.** The projection sets
`clk_aux_t.flags = 0`. `CLK_FLAG_JUMP/WRAP/24H` are a comp's flags and `scale16` is the
comp maths' x16 fraction; reading either as a snap flag gives a row a behaviour no column
claims. A pointer interpolates, and the flag rides the next ABI append when a theme asks
for the stutter. Same discipline behind `aux_mark_box()` taking `a->kind`: inferring a
slide from a zero pivot would silently reclassify every rotation that authors its plate
with a corner pivot.

**F. `ptr0..ptr7`, and not `subdial_seconds`.** The dial does not know what a pointer
indicates, only that one row turns it; a name claiming the role would be a second source
of truth about the art. `CLOCK_SLOT_DECLS` grows to 37, all 37 drawn.

**G. The pair mirror refuses what the device accepts, and says which half is short.**
`--from-bundle` refuses a pointer row: the compiled `.h` carries no pointer table, because
the pair's aux array was FORMAT 2's and §26 retired the pair that filled it. The refusal
names that asymmetry rather than borrow the BANK sentence and imply a pointer is a
complication the mirror cannot map. `host_clock3_test` pins it *as a refusal with its own
sentence*, so the slice that gives the pair a pointer table fails there and has to change
the line on purpose.

**H. The append moves NO ABI word.** `ORB_ASSET_CLASS_ABI` stays 2, FORMAT stays 3. An
appended class is one a reader that predates it refuses at its own bound
(`ORB_ASSET_CLASS_N` was 8, so class 8 is "not a class this build knows") and D26 makes
that a refusal at the door rather than a silent skip. Bumping the ABI would have made
every manifest already on every card uninstallable in order to draw a hand — the ratio
D24's no-backward-path rule exists for. The word moves when a class is RENUMBERED or a
column reappears with a new meaning, and not before.

**Measured.** One masked plate: 5376 B for a 28×64 sub-dial seconds hand against the
288000 B sixty 40×40 tiles would cost — over fifty times under on that geometry, and
Skeleton's real 78.5 px small seconds measured 3.8 MB. The drive is 8 bytes of row.
`host_clock3_test` 281, `host_comp_math_test` 6353 vectors / 16 mutants, `host_orb_bundle_c_test`
333, `headless-bundle3` 145, `host_orbelems_test` 561, `theme_schema` self-test, firmware
builds with no warning on a touched file. All six JS suites and every host suite green.

**The fixture the gate caught, and why the green claim had been hollow.** `verify_js_bake`
walks the committed pair fixture through the SHIPPED `orb_clock3.c` projection — the one
check that holds the golden file against the door it must pass. It had been refusing for two
commits: D32 slice 2's catalogue gate keeps only the plate row's own key frames opaque, and
the fixture's hand plane was colour-only, then named twelve frames against a three-row
catalogue, then the glass shared the plate's un-alpha'd plane. Each lie the new gate named,
the fixture now tells the truth about: one masked hand plane, and the overlay glass a masked
466×466 plane of its own. The suites stayed green through all of it — nothing but that one
tool fed the committed bytes to the projection, so a hole opened the day the gate landed and
closed only when this slice happened to reroute the tool. The suite battery's own rule
rephrased: a fixture every reader walks but no projection does pins nothing.

**Found by this slice's own sentinels.** Three checks had hard-coded the old row width or
class count — the first-id-past-the-vocabulary vector, `orb_elems.c`'s `CLS_NAME` bound,
and the two stride vectors in `host_orb_bundle_c_test`. Two of them were **passing for the
wrong reason within hours of the append**: the boundary vector landed on the new legal
class 8 and reported a catch it had not made. All three now derive the number from the
schema or the enum. A boundary test pinned to a literal stops testing the boundary the day
the boundary moves.

**The composer's Drive control landed with the seam it writes through.** A seconds or hours
subdial now carries a Drive field — `plates` (D33's window row, one baked dial per tick) or
`pointer` (one masked hand plate the dial turns). The panel offers the field only on the
scales whose hand closes its own turn, because the row's drive is one linear sweep: a date
ring that stops 1/31 short of closing keeps the plates row and reads the refusal in the
export note, in `pointerPlan3`'s words, not the panel's. `compPlan3` skips a
pointer-driven subdial, so one comp never claims two rows. The bake path's `auxPass3`
measures each plate the way the slice measures everything else: the dial is rendered twice
at the zero pose, hand shown and hand hidden, and the diff of the two renders IS the hand —
shadow, anti-aliasing and all — so the plate is the pixels the value moves and not a box
invented around it. The pivot is the engine's own layout centre for the subdial
(`face().outline`), the exact point its hand turns about, and the box grows to include it
because the device refuses a rotation whose pivot lies off its plate. Hosted live comps
punch their apertures into the hand, so the pointer sweeps UNDER a date window the way a
host tile in the plate table already punches under its row. `splitPolicy3` bills the
pointer plates against the bank budget before a single keyframe is promised — three
whole-panel plates take three keyframes away, and the suite pins exactly that. Engine
seam: `compose`/`drawHands` grew a `noHands` id list so the pointer's hand never bakes
into another row's tile. The plate walk needed nothing: it renders with the hand pass
already off.

**Glass findings, first dial ever baked through the JS export (orb-B, 2026-10-21).** The
seconds pointer animated live (two grabs one minute apart: subdial hand at 19 s then 57 s),
and the pre-D34 firmware refused the same bundle whole — blank dial, not a half-drawn one —
which proves the append-only ABI from the other side of the glass. Two defects came back
with it, both mine, both invisible to every suite:

1. **The order table's `+1` lost the hour hand.** The export wrote `order: slot + 1` —
   FORMAT 2's show-table dialect — while `clock_view` draws `order[i]` verbatim as the hand
   slot id, exactly as `bake_clock.py` has always written it. The watch drew minute (hour+1
   aliases onto it), skipped the empty slot, and never painted hour. `bake3-test` agreed
   with the export because it computed the expectation the same wrong way: the shared
   misreading the av-kit bench rule warns about, one more time, one door short of glass.
   The fix is the raw slot id, and the lie now dies at both doors: `bakeClock3` refuses a
   seated hand its order table omits, and `orb_clock3_parse` refuses the same dial at the
   projection — the pair to §25's shadow-without-its-hand. The committed fixture seat a
   hand with `order_n 0`: projection-illegal while wire-legal, so it now names its hand.
2. **A bake pressed while the movement was rebuilding shipped a silent still.**
   `buildMovement` sets `gt.length = B` when frame 0 lands and fills the rest across
   awaited ticks; the settle guard checked the length, not the holes. The walk read
   frames `undefined` as canvases, saw zero diff, and the policy's shimmer band said
   `still` — the file downloaded with `bg_frames 0` and the status line's one quiet
   sentence. The preview loop (line 901) had been dodging this exact race for a month.
   The guard now demands: not rendering, `B === this.B`, and no hole in `gt`. Measured
   after the fix, the same Skeleton dials into `bank — 8 of 8 frames at 4 fps,
   3 474 496 B`: union 48 770 px, two hundred times the band, by the browser's own pixels.
3. **A hub theme upload died at eight seconds, and the card never saw the file.**
   `handleThemeUpload` rode `s.device`, the management client whose whole budget is
   `deviceTimeout = 8 s` — right for a JSON status call, wrong for a 490 KB body the
   device writes to FAT in 4 KB chunks. Go cancelled the POST mid-body, the device hit
   its `upload aborted by client` path, deleted the `.part`, and the operator watched a
   card that never changed. The dial's own page was the control: its XHR allows 900 s,
   which is how the first D34 file landed. Theme upload now rides `s.ota`, the
   upload-tuned client the app image already uses, and `theme_test.go` wires the same
   client so a future swap to the short one fails the suite instead of the bench.
   `orbnet/client.go`'s PostImage comment claiming OTA was the one raw-body endpoint
   was the belief that hid this; it names two now.
4. **The Drive chip's default is Pointer, and the bake reads the same rule.**
   `Cx` defaults never write into the design, so a display-only switch would have shown
   Pointer while baking Plates — the drift class again. `GorbBake.pointerDefault3` is the
   one predicate both the chip and `pointerPlan3`/`compPlan3` consult: an unset carrier
   on the bare seconds or hours ring is the pointer's; an explicit `plates`, a foreign
   scale, or a subdial HOSTING another comp stays on the bank, because the punch belongs
   to the host tile and a pointer row carries nothing to punch — an explicit
   `carrier:'pointer'` on a hosted subdial now refuses in that sentence rather than
   painting a hand across its window. The Regulator preset bakes unchanged by this rule.
5. **The sub-dial second hand carried its shadow as an opaque smear, worst at the tip.**
   `auxPass3` diffed the dial with the pointer shown against the dial with it hidden —
   and the shown render included the engine's canvas drop shadow, so the plate baked the
   shadow as OPAQUE pixels carrying the sub-dial background from under the bake pose. As
   the pointer swept, those stale texels rode along the sprite and landed on plate that
   no longer matched: a gray trail under the shadow, longest where the tip travels. The
   centred hands had already been given the §25.2 twin; the pointer now takes the same
   contract. Engine seam: `drawHands`/`compose`/`frameCanvas` grew `noSh`, which renders
   the hands with every cast-shadow alpha zeroed, and `auxPass3` bakes the ink-only plate
   from it plus a second row — a padded black blur, draw point at hand origin + light,
   pivot column landing the rotation centre on hand centre + light, screen-fixed while
   the pointer turns, punched to the hosted windows' apertures like the hand. Baker seam:
   FORMAT 3's flag column is a u8, so the twin rides bit 4 (`AUX_F_SHADOW3` /
   `theme_schema.EF_AUX_SHADOW`, refused on any other class) and `orb_clock3.c` maps it
   onto `CLK_FLAG_AUX_SHADOW`, refusing a twin with no hand before it and a twin under a
   twin in the pairing's own words; physical aux slots are renumbered at the write, since
   the twin takes the slot directly after its hand and the cap is eight rows. The device
   had a matching bug of its own: `aux_add_jobs` appended the twin AFTER its hand, so the
   L4 compositor painted the shadow over the pointer the classic path stacks under it —
   the pair now joins twin-first, one order on both paths. Mirrored in the dump, the
   verify print, the C battery (flag maps, centre identity holds, both lies refuse), and
   twelve new headless checks at the bake seam.


---

## 32 — The P6 debts, triaged against the tree — 2026-10-21

The ask was "complete the missing P6 items". §29 lists three: the commit-hook caller
P5.5 handed forward, D30's progress bar with the lazy arena swap, and the two open M6
numbers. Two of the three are not finishable as written, and the reason is in the tree
rather than in the schedule. One is finished, and it is the one §29 called a measurement.

**1. The commit-hook caller: re-assigned to P8, and the reason is a consumer count.**
`orb_layers_jobs()` still has no production caller. The header blamed P6's rewrite; the
tree says more than that. `grep layer_add` across `main/`, excluding the broker's own
gated bodies, returns **zero**: no built-in app uses the layer table, and
`orb_carousel.c` paints its peek as an LVGL chip on `lv_layer_top()` rather than through
`layer_*`. The first caller is the wasm tier, which is P7. A commit hook that appends a
list no app ever fills is the machinery-without-a-consumer D16 refuses, and it is not
benchable either: with nothing in the table the pass line is "the dial did not change",
which the dial's own suites already say. `orb_layers.h`'s header now records the
re-assignment and the count behind it. P8 takes it, because the hook is where per-element
repaint arrives and `layer_touch` is where its damage rects come from — the two halves
§23.5 already says P8 owes.

**2. A promise the header made and the body did not keep.** §1.2b's own rule is that
writing a promise and not the function is the drift the D25 freeze exists to prevent.
`orb_layers.h` said rows dropped by `jmax` were "skipped and counted". The loop condition
`n < jmax` ends the walk before it can count, and `t->refuses` never moves — so the
comment was the defective half, not the code. Billing the app would be wrong on the
merits too: the counter answers "what did this app ask for that the OS refused", and a
full `jc[]` is the compositor's capacity beside the dial's own hands and complications.
An app inside `ORB_LAYER_MAX` must never move an owner-facing ledger row for a reason the
owner controls. The comment now states the rule, and `host_orblayers_test.py` grew two
vectors that pin it, one of which the old comment would have failed
(`jmax 0 builds nothing, still uncounted`). Suite: **75 vectors, rc=0, 0 lint failures**
(was 73).

**3. D30's progress bar and lazy swap: real P6 work, and it is not a mechanical finish.**
`h_bundle_flip` still answers `reboot:"automatic"`, so the shipped flip is the §24.8
copy-and-reboot path and D30's "no reboot" remains unmet. Landing it needs a progress
channel from the worker to a page that can paint while the worker holds the card, and an
arena swap that cannot race the render task — the same task whose brightness write froze
the dial until `14ea0f0` fixed it. The write path, the swap point and the page's ownership of the glass
are three decisions, not an implementation detail, and §20.5(3) defers them by name. Left
open deliberately rather than half-built on the one board with no rollback slot.

**4. M6(2) at cap: unmeasurable on this rig, and the arithmetic is the finding.** A
cap-sized bank needs `cap + margin` = 6,176,720 + 2,097,152 = **8,273,872 B** contiguous
PSRAM. §20.5(4) measured 7,206,536 free after av-kit's refill, and §31.2 measured
4,982,352 free after a 2.48 MB flip on orb-B. The gate therefore refuses before the arena
can ever be that big: the number M6(2) asks for does not exist on this silicon at these
settings. Lowering the margin to admit a cap bank would measure a configuration the
project refuses to ship, so it would not be the missing measurement either. The refusal
arm of that same gate is already PAID — it names both byte counts and hands off to Arm A.


**5. M6/on-glass preview parity: PAID, and the attempt falsified its own second gate.**
§28's pass line (b) was host-pinned against `tests/fixtures/avkit-pair.h` and explicitly
left the glass unmeasured; §29 named `GET /api/v1/fb` as the door. The door and
`tools/fbgrab.py` already exist, so the gap was a script.
`tools/bench_preview_parity.py` closes it: it reads the shipped pair *text* rather than a
re-imagination of the struct, captures raw565 frames across one full seconds revolution
(a window under 62 s is refused outright, because an arc cannot certify a circle), and
asserts that every pixel which changed between consecutive frames falls inside the outer
bound of some shown row's crop — that row's farthest corner from its declared pivot, both
numbers read from the bake rather than from the picture.

Measured on orb-A (`192.168.2.32`), which is where av-kit is live — 19 frames over 80 s,
exit 0:

```
  moving px      : 17995 (8.29% of panel)
  containment    : 100.00% inside a declared outer bound (0 unexplained)
```

**That is the parity claim, and it holds exactly.** Every one of 17,995 pixels of real
motion lands inside an annulus the bake printed (`centerx/centery` 233,233; seconds-hand
farthest corner 203.4 px; the shadow twin at 238,238, which is the bake's light offset
and not a mistake). The dial puts the element table's rows where the table says, now
proven on pixels instead of on the host.

The run also killed two gates I had written, and the fault was the gates' rather than the
glass's. First, a centroid gate over all moving ink measured **49.9 px off** with 3,700 px
in one 30° sector and zero in another: the hour and minute hands are movers too, and they
move at a *fixed bearing*, so their frame-to-frame ink is lopsided by construction.
Second, an inner radial bound (a row displaced along its own radius should break it) left
**773 px** unexplained in the shipped run, 695 in the first — the hub, where the
complication glyphs and the hands' own hub caps
live and which the tool does not model as a mover. A third test, a band only the seconds
rows could ink, was written, measured, and deleted: the minute hand's shadow reaches
r 204.2 against the seconds shadow's 211.0, so on a multi-hand dial that band is ~7 px wide
and the gate can never fire. A gate that cannot fail is the machinery-without-a-consumer
this plan already refuses under item 1, so it is gone rather than kept as decoration. The
hard gates are now containment and motion sufficiency; the centroid, the ring histogram
and the inner-bound count print as diagnostics with their confounds named in the source.

The limit is stated rather than papered over: proving placement *row by row* needs ink
charged to one element, which is what the D31 `damage` route does and what P8 builds.
Through `/api/v1/fb`, the union of movers is the honest ceiling.

**6. §29's stale sentences are marked superseded.** "Zero of the fifteen shipped presets
qualify" was written hours before §31.2 measured nine, and it is what produced a wrong
claim about FORMAT 3 animation support earlier this session. Both §29 lines now carry a
dated pointer to §31.2, so an agent that reads §29 first meets the correction before it
meets the number.

**Not done, and why:** the flip's glass half (item 3) needs the three rulings named there;
the at-cap refill (item 4) does not exist to measure at these settings; the commit-hook
caller (item 1) has no consumer until P7 puts one there, and P8 is where the hook itself
changes.


**Not done, and why:** the flip's glass half (item 3) needs the three rulings named there;
the at-cap refill (item 4) does not exist to measure at these settings; the commit-hook
caller (item 1) has no consumer until P7 puts one there, and P8 is where the hook itself
changes.


## 33 — P8.1: the harmonic rung pick, measured against the flush floor — 2026-10-21

§8's P8 row promised "a measured rung-vs-rows table replacing §10's single 8 fps ceiling."
That table is here. It measures delivered fps across animated plate-bank sizes on orb-B,
lands the per-stack selector `orb_sched_pick_rung()`, and states the requested-vs-delivered
gap per rung. §13.4 was a wrong pointer in §8 and three §23 lines; it is D12 menu nesting.
The 8 fps figure lives in §10, and the flush cost model in §5. All four pointers corrected.

### 33.1 The pick rule, and why LCM not max-min

`orb_sched_pick_rung(asks, n, floor_fps)` is pure and lives in `main/gfx/orb_sched.c`. It
reads the constrained per-element asks (fps); a `0` entry is a free/max element that imposes
no divisor. The rule is the highest clean multiple of every constrained ask that fits at or
under the measured flush floor.

It is LCM-based, not max-min. Two elements asking 4 fps and 6 fps force a flush at their LCM,
12, or a multiple: 12, 24, 36. A flush at 15 aliases both — the 4 fps hand advances 3.75 ticks
per frame, the 6 fps hand advances 2.5. So a 4 fps ask at floor 15 picks 12, not 15. The floor
is the panel's commit ceiling; the ask is what the art wants; the pick is the rung between them.

Three gates, each pinned by a vector and a mutant in `tools/host_sched_rung_test.py` (19
vectors, lint clean, 6/6 mutants caught):
- Free elements only (`asks` all zero): run at the floor. The panel is the only limit.
- LCM exceeds the floor: run at the set's own floor (the slowest ask), because no even rung
  exists and the set aliases at any rate the panel commits.
- LCM overflows the 1..1000 range: same fallback. The cap is an overflow guard, not a policy.

### 33.2 Delivered-fps table (orb-B, rssi ≈ -75, serial `clock N fps` line)

| rung (keyframes) | bank art | ask (bg_fps) | delivered min/med/max | flush | motion | source |
|---|---|---|---|---|---|---|
| N=1 (still) | — | — | refused at bake | — | — | projection bound 2..16 |
| N=2 (full panel) | 1,607,875 B | 16 | **5 / 5 / 5** | panel-bound | glass-diff 3.78% | `bench_rung_table.sh` sweep |
| N=4 (full panel) | 2,476,499 B | 16 | **3 / 5 / 5** | 227 ms / 500% page | confirmed | boot `plate bank: 4 keyframes @ 16 fps, loop` |
| N=4 (d31-anim, on-card) | resident | 8 | **7 / 8 / 8** | — | confirmed | §8 validate loop (already installed) |
| N=8 | 4,213,747 B | 16 | **REFUSED** | — | — | +84,979 B past D29's 4,128,768 B cap |
| N=16 | 7,688,243 B | 16 | **REFUSED** | — | — | +3,559,475 B past cap, and §32's contiguous-free limit |

The requested-vs-delivered gap is the finding. At ask 16 the glass delivers 5. The `clock N
fps` line is a composite stack cadence, not a per-element count; per-element attribution needs
the D31 damage route (a later P8 commit).

### 33.3 Why bank size does not move the floor

The full-panel plate invalidates all 466 rows on every keyframe advance, so the flush floor is
panel-bound, not bank-size-bound. N=2 (1.61 MB) and N=4 (2.48 MB) both deliver 5 at ask 16, and
the rung-04 boot line reads `flush avg 227 ms ... 500% page`. Resident bytes change; the flush
ms/row cost does not. A larger bank buys more distinct frames, not a faster beat. Only a
thinner element set (fewer marked rows) or a repaint inside a damage rect lifts the floor toward
the 12/15 fps §23.7 prices — and that is per-element damage, which is what the pick aims to
schedule next.

**The carriage row, before and after (unified render path slice 4, `c5b1a6c`, orb-A).** Kite
tourbillon, a carriage over a moving plate: keyframe bank through LVGL at v1.1.37 flushed
**273 ms** avg (`render path` absent, 4.0 fps); the same dial baked as a delta bank on the
painter flushes **170.5 ms** (`render path: l4=yes src=psram rows=7 refused=0`, 4.6 fps mean)
and its blob shrinks 6,236,326 → 3,876,352 B. The rate stays at rung 4 because the bake's own
asks (4 fps bank, 4 fps carriage, 4 bps sweep) pick 4; the flush, not the rung, is what moved.

### 33.4 Build and refusal accounting

`orb_sched_pick_rung()` compiled into its object at `-O2`; the xtensa `nm` shows `T
orb_sched_pick_rung` in `orb_sched.c.obj`. No production caller wires it yet (the commit-hook
consumer is P7's, per §32 item 1), so `--gc-sections` drops it from the linked image: the
shipped binary holds at **`0x184ac0`, delta 0 against baseline**. The rule is reachable through
`host_sched_rung_test.py`'s mirror today and through the scheduler tick when P8.2 installs the
caller.

N=8 and N=16 are refusals, not measurements. The generator (`tools/bench_rung_table.py`)
computes the bank ask and refuses before a byte is written, the §32 idiom. N=8 trips D29's art
region by 84,979 B; N=16 by 3,559,475 B and §32's contiguous-PSRAM-free limit. Neither is
measurable on current silicon at these settings.

### 33.5 What this retires and what it hands off

§10's single 8 fps ceiling is superseded for animated banks by this table: the ceiling is a
function of marked rows and the flush ms/row constant (§5), not a magic number. `disclosure()`
(`tools/orbapp.py:275`) and `bake_clock.py`'s bake-time `@ F fps` already state an ask, and the
disclosure already says the beat "may only slow from here" — both agree with delivered ≤ ask, so
neither needed a code change. The open items P8 owes next: the commit-hook caller that gives the
pick a consumer, and the D31 per-element damage route that lets the table attribute fps to one
element rather than to the composite stack.

## 34 — Bench pass: the config door came back, and the message stopped rolling off — 2026-10-21

The P7 bench run left two symptoms that blocked P8 testing. Both are now fixed and verified on
orb-B (`v1.1.0+a9916a9-dirty`).

### 34.1 The dead config door: three wasm value stacks starved `httpd_start`

With all three wasm test apps installed (`wtick`, `wnow`, `wtrap`), the boot ran the code-app ladder
before networking, and `httpd_start` failed: `ESP_ERR_HTTPD_TASK`, then `main: networking down —
clock running without config page`. The dial kept ticking (that is the point of starting the network
last), but every remote path was gone, so a stuck "a card job is already running" message — itself a
symptom of an earlier boot where the door *was* up — could not be cleared or re-read.

The heap ladder named the exact cost. At `httpd_start` the largest internal block had fallen to
**9,216 B**, and the httpd task stack was refused. Cause: `CONFIG_SPIRAM_MALLOC_ALWAYSINTERNAL`
(16,384) pins every sub-16 KB `malloc` to internal RAM, so each `m3_NewRuntime` value stack
(8,192 B, `ORB_WASM_STACK_BYTES`) landed internal. Three of them drained ~42 KB before the network
started. `sdkconfig.defaults:202` documents this same trap for the LVGL pool; the fix there — lower
`ALWAYSINTERNAL` globally — is wrong here because it would drag the render pool onto PSRAM and slow
the dial.

The fix is scoped to the wasm tier at its one allocation seam. `components/wasm3/source/m3_core.c`
`m3_Malloc_Impl`/`m3_Free_Impl`/`m3_Realloc_Impl` gained an `ESP_PLATFORM` branch using
`heap_caps_*` with `MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT`. The guest's linear memory already lives in
PSRAM (a 64 KB `m3_Realloc` clears the same threshold), so the value stack joining it is consistent,
not a new exposure. The host branch is untouched: sentinel and POSIX builds stay on `calloc`. No
ladder reorder — `init_all` right behind the load is what makes the order load-bearing.

Measured after the fix, all three runtimes resident at boot:

| boot rung | internal free / largest, before | after |
|---|---|---|
| `pre-netif` | 70,143 / 31,744 | 112,827 / 31,744 |
| `post-wifi_start` | 17,079 / **9,216** | 59,743 / **29,696** |
| `post-httpd_start` | (refused) | 42,503 / 21,504 — `config server listening on port 80` |

PSRAM moved ~42 KB of its 8 MB pool. Door answers over HTTP with the full apps list. The sentinel is
green (15 lints). A transient `invalid segment length 0xffffffff` boot loop on the second write was
USB-CDC contention from a concurrent capture, not a firmware fault: a clean re-flash with the port to
itself booted one time, no loop.

### 34.2 The message that rolled off the card

On the card sub-pages (`/apps`, `/themes`, the SD page) a press on a row far down a long list wrote
its result into `#msg` near the top of the document — off the current scroll position, so the outcome
of the button you just pressed scrolled away unreadable. All three share one `#msg` rule; it is now
`position:sticky;top:0` so the message pins to the viewport top for the whole list. Ships in the live
`/apps` page (verified).

### 34.3 Open display-fidelity question (for the owner, not patched blind)

Both `/api/v1/apps` and `/api/v1/status` emit `faults` and `reason` from the live NVS ledger
(`orb_svc_fault_count`/`_reason`), but emit `failed` from `a->failed` — a RAM mirror `init_all` sets
once at boot. So a fault billed while the dial runs can read `faults:2, failed:false` until reboot.
The naive fix — paint `failed` as `orb_svc_faulted(a)` — is wrong for two reasons: `a->failed` also
carries init-failure (`orb_app.c:678/728`), which is not a C2 strike; and an intentionally-kept
faulting HOME entry boots with `failed=false` by design. Displaying the live ledger honestly needs
`failed = a->failed || (orb_svc_faulted(a) && !is_home)`, a new accessor, or acceptance of
boot-time-only truth. `wtrap` reads `faults:0` this boot because any pre-fix strikes were billed under
the identity tuple that `a9916a9` widened (now `code_crc`/`code_size`), so the old rows are orphaned.
Owner's call on which of the three. P8.1 beat delivery proceeds regardless — it does not depend on
this field. *Ruled 2026-11-07, "make the app status fail live data": the first of the three,
`orb_app_failed_live` (§56).*

---

## 35 — P9 as landed: the factory apps, one ladder, no tiers — 2026-10-21

**SUPERSEDED 2026-10-26 by D36 (§0.11) in how the rows arrive**: the image front, the blobs, the boot rung, the rearm path and the restore door named below are removed; the shared `install_ladder()` and the card front it serves are what the hub's seed now feeds. This section stands as the record of what was landed on 2026-10-21.

D35 (§0.10) shipped as ruled. This section records what landed against the tree, so
the next reader sees the ruling's shape in code rather than in intent.

**One installer, two sources.** `main/app/orb_app_install.c` grew an `appsrc_t` —
either an open card fd or a byte range in the image — and every ladder gate
(`read_and_check_header`, `verify_payload`, `copy_prefix`) reads through
`src_read()`. The half of `orb_app_install()` that starts at the settings scratch
moved whole into `install_ladder()`, so the card front (`open_verified_stem` +
lock) and the image front (`orb_app_install_image`, a straight call) cannot drift:
same identity ladder, same pure `install_decide` the host suite already pinned, same
P4a fresh-slot owner-word wipe, same D9 header-last ordering, same `card_upsert`
commit. `tools/host_orbapp_install_test.py`'s structural lint was retargeted at
`install_ladder()` and gained a D35 block: every front must call the shared ladder,
the clean-slate rule must key on `installed_count`, and the two blob symbols must be referenced.

**The containers.** `tools/make_factory_apps.py` authors `clock.orbapp` (kind 3,
caps `sd_read|themes`) and `color_picker.orbapp` (kind 1, caps none, settings
`hue`/`sat`/`bri` with the picker's own defaults) through `orbapp.write_container`
and transcribes the bytes to `main/app/orb_app_factory_blobs.c`. The generator is
pinned fresh by the install suite (`--check` mode, the `bake_clock.py` rule), and
the suite parses both blobs with the reader's Python mirror: slug, kind, caps
word, serial, and the settings table are all checked against this ruling, so a
re-bake that quietly changes a declaration fails the battery.

**The boot rung.** `orb_app_install_provision_clean()` in main.c's ladder, after
`orb_app_install_resolve_boot()` and before `orb_svc_init()`: zero live slots →
install both through the same door; anything else → stand aside.
`RESET ALL` calls `orb_app_install_factory_rearm()` (a posted worker job for rows
the wipe found absent). The page's
`Restore the factory apps` button — shown when `/api/v1/apps` answers
`"factory_missing":true` — posts `POST /api/v1/apps/factory`, which runs the same
install function on the worker.

**The registry.** `s_apps[]` is one row: the shell, `is_home = true`. Kind 3
registers the dial face beside the picker's kind 1. The card tier's build loop
consults `orb_svc_faulted()` uniformly — D35 closed the gap where a native-kind
card app's quarantine relied on wasm's load-failure accident — and the clock now
quarantines, uninstalls, and revokes like a card file. The ledger span
is the KEY space: `orb_app_rows() == ORB_APP_BASE + ORB_APP_CAP` with indices 1
and 2 retired and never reused (the registry suite caught this one as a real bug;
main.c's `orb_app_row()` answers NULL for the holes).

**Gates that answer.** The clock's manifest declares `sd_read|themes`; the two
revocable edges are `clock_opt_arm` (the card walk) and `clock_opt_sel` (the D11
install), and both now check `orb_grant_ok()` and answer a revoked ladder with a
status row — "card permission revoked" / "theme permission revoked" — instead of
posting work the ledger has already counted as denied. `themes` and `sd_read` are
the only two caps the clock imports through the broker, and the ledger's
revoked count for each moves with the ladder's position. The picker declares
nothing and has nothing to check — its three settings ride `CAP_CONFIG`, which is
free by §4.2 and merely counted. A first boot therefore shows `declared: []` for
the picker and `declared: ["sd_read","themes"]` for the clock, which is the
honest mirror of what each one imports.

**The settings move.** `color_picker.c` binds its row (`color_picker_bind_app`,
from `picker_init`) and reads `hue`/`sat`/`bri` through the broker's `cfg_get` —
whose absent-key answer IS the declared default, so the pre-D35 statics (210/80/90)
and the container's defaults are the same numbers and there is no legacy key to
move: the compiled picker never persisted anything across a reboot. Commits ride
the disarm edge (`set_armed(false)`, which `disarm_all()` fires on every leave),
not the turn — a detent is a gesture, and a gesture must not write NVS. The
clock's theme selection stays where it already was — the D11 slot word in the
bundle, theme-system state, not app config — and `orb.settings` keys the OS owns
(idle timeout, wifi, net) stay OS chrome state, untouched by the row's identity.

**Ledger fidelity.** `?to=hue` still routes: the alias field died with the
compiled row, and `orb_net.c`'s screen handler translates `hue` to
`color_picker` before `orb_app_find_slug()` — the route layer shimming its own
historical name, the registry staying alias-free. The `?to=` 400 body streams
the live registry, so `clock` and `color_picker` answer as the slugs they are.
The installed tier labels the pair `factory, slot N`; uninstall, clear-fault
and re-grant buttons render for them because the page keys off
`orb_app_is_card()`, which they now pass.

**Suites, all green on host.** 26/26. The registry suite grew
`seed_factory()` — the upsert pair the clean-slate rung leaves behind — and
its pins now read: boot trace `menu_init|clock_init|picker_init|picker_bind`, home
is the menu, a faulted clock quarantines and a faulted menu still boots, the
retired `hue` alias answers NULL in the registry, and the ring is shell-first with
the factory dial leading the card tier. The scan suite's stream-closer pin follows
the computed `closer` buffer (the object gained `factory_missing`).

**RAM arithmetic, as predicted at the ruling.** Image +8 KB (two 4 KB containers;
bin 1,661,296 → 1,672,528 B, 19 % partition free). The static table loses two
entries (~150 B .bss). No new internal heap asks: the memory source streams
through the same 4 KB-clamped `s_chunk`, and the settings scratch stays one PSRAM
block freed at the single `out:`.

**Bench, to run on orb-B (the §15 ladder for this slice):** (1) flash blank or
wipe → first boot lands on the menu; the ring is menu, clock, HSB; (2) `/apps`
shows both rows with Uninstall live and no refusal sentence; (3) long
press lands on the menu from every screen including the clock; (4) uninstall the
clock → it vanishes, long press still lands on the menu, reboot does NOT resurrect
it (ledger non-empty), `Restore the factory apps` brings it back slot-hung;
(5) `RESET ALL` → post-wipe boot shows the dial again (the rearm path);
(6) with the clock's `themes` and `sd_read` revoked from the PERMISSIONS ladder,
the theme page answers the revoked sentence and the dial still tells the time;
(7) edit the HSB color, reboot, the color comes back (the settings move);
(8) fault-bill the clock (two `reset` posts with it on the glass via the
worker's disarm + panic path): it quarantines, the ledger shows FAILED with its
reason, the dial boots to the menu, Clear-fault revives it. Items (1)-(7) are the
owner-visible diff; (8) is the proof the ruling's core sentence — no exemptions —
is true in code.

**Bench, run 2026-10-21 on orb-B (`v1.1.0+94d7f1f`, stamp-audited serial flash).**
The board carried the P7 test trio, so the ledger was non-empty and the clean-slate
rung correctly skipped it (item 1's negative form: `resolved 3 installed apps`, no
seed). `POST /api/v1/apps/factory` seeded clock→slot 3 and color_picker→slot 4,
both walkable at the next boot, and `factory_missing` went false; `?to=hue` answered
`accepted` on the shim and `?to=clock` on the row's own slug; the 400 body streams
the live slugs with no hand-kept list. Uninstalling the clock erased its slot, the
reboot after it showed `resolved 4` with no resurrection and `factory_missing:true`
again, and the second Restore brought it back. The status ledger grew to all six
rows only after the PSRAM move — the 1024 B internal static dropped the seventh row
on the first bench pass, and that regression is fix `94d7f1f`, pinned as item (9).
The synthetic long-press (`hold=1`) from the clock's own screen landed on
`screen -> menu` in the boot log — item (3), C8 as amended, on hardware. The knob's
physical feel (items 2's confirm prose, 6's page text, 7's color surviving a
reboot) stays the owner's fingers; the code paths behind all three are the ones the
suites pin.

## 36 — P9 bench report from the owner's fingers: three closes — 2026-10-21

The owner's tactile pass over §35's flow reported three defects, each confirmed on
orb-B and each closed the same night. The frame grabs and cursor logs are the
evidence; the commits carry the fixes.

**(1) The amber line and the hint ran off the circle.** Both labels were
unbounded, and a refusal sentence with the title prefix runs ~60 characters —
over the chord the panel offers at their height (~325 px at the status line,
~244 at the hint). The owner saw the middle of a message and could not read the
error. Both labels are now width-bounded (300/230 px) and `LV_LABEL_LONG_WRAP`;
the frame grab of the doors page shows the hint folding to two lines fully
inside the glass. Bench: `5bf2dfd`.

**(2) Every switch press on the glass refused itself.** The menu runs the
uninstall door as its own `orb_jobs` job, and `door_open` checked
`orb_jobs_busy()` — the flag the press itself had just set. "a card job is
running" answered every dial press; the browser's httpd task is not the worker,
which is why the P9 bench missed it.
`orb_jobs` now answers `orb_jobs_on_worker()` by task identity and the gate
refuses only a caller that is not the worker; the upload window still refuses.
Bench-verified end to end: a press on HSB's door row ran on the worker
and answered on the glass. Pinned by the install suite.
Bench: `50b9477`.

**(3) Show-on-the-dial refused an app added after boot until reboot.** The boot
gather builds only rows present at boot; a row added after it (the Restore
button's re-provision) had no widgets, so
its `screen()` answered NULL and activate returned `ESP_ERR_NOT_FOUND`.
`orb_app_activate` now builds once behind a new `init_done` row flag — on the
LVGL task, which is where both its callers stand. Bench: restored the picker
mid-boot, `screen?to=color_picker` walked the glass in the same boot, the long
press still landed on the menu. Bench: `667b3a2`.

**And one honest sentence, not a fix:** a wasm row's press hit the same
NOT_FOUND for a different reason — the code tier has no screen by design until
P8 wires the layer table to the compositor — and "wtick will not go on the
dial" blamed the app for the platform's own phase gap. The doors page now says
"code apps draw layers the dial cannot paint yet" for that code alone. The
wasm test trio's show-on-dial row stays refused until P8 lands, correctly.
The boot banner's gesture note (stale since C8's homing moved to the menu)
went with it.

All 26 host suites pass (the menu and install suites grew pins for (2) and the
sentence); firmware green; device left clean: glass on the menu, six rows
installed, `factory_missing` false. One incident worth recording: a
synthetic press aimed at a cursor the log never confirmed landed uninstalled
`wtrap` — the two-press guard worked exactly as specified, an unconfirmed
inject was the operator error. The row re-provisioned through the Restore
button. (A later deliberate wtrap activate then trapped twice in
`orb_activate` and C2 quarantined it — visible on the APPS row as designed,
cleared through `/api/v1/apps/clear`.)

---

## 37 — The b3 loop: validity is the projection's answer, asked at every door — 2026-10-22

Bronze took the theme the owner stored, rebooted into a `LoadProhibited` panic
loop at `clock_view_init`, and needed its `assets` partition re-flashed by hand
to come back. The stored bundle — "b3 valid", a FORMAT 3 container for a 240x240
panel — was always unloadable on this 466x466 orb. Nothing said so until the
boot that died. Two independent defects made a wrong theme a bricked dial, and
both are now closed on the device, verified by re-running the exact press:

1. **The residency gate trusted the mapping, not the projection.**
   `adopt_bundle3` mapped the slot's pixels and only then ran
   `orb_clock3_parse`. A refused parse zeroed the geometry (`use_no_art`) but
   left the mapping resident, so `art_bank_ready()` answered true, the
   `clock_view_init` gate computed `art_bank_bytes() >= 0 + 0`, and the themed
   leg painted over pixels that are not a bank. Fix: the projection runs before
   any map/fill, so a refusal never maps at all, and the clock's gate gained
   `orb_theme_resident()` — the theme's own adopted-and-drawable verdict — as a
   middle term. Mapping and adoption are two facts and the gate needs both.

2. **The store door verified the container and never asked if it would draw.**
   `orb_theme_install_bundle` checked identity, region and banks — all true of
   b3 — wrote the one slot, and rebooted onto the refusal. `orb_theme_scan`
   marked such a row loadable, so the hub's row read "valid" and Store-on-dial
   stayed armed. Fix: one helper, `clock3_verdict`, runs the shipped projection
   over scratch tables (the live theme's rows must not be rewritten by a
   refusal) and guards them with a mutex (a scan and a store can ask at once);
   it answers at the upload door, the store door, and the list. The store
   refuses before the first erase, with the projection's sentence as `why`;
   the row's `ok` carries the same sentence, which is what the hub's Store
   button gates on.

Responsibility, restated: **validity is the target orb's answer, never the
file's self-report or the hub's**. A container can be internally flawless and
undrawable on a given panel — geometry compatibility is not a property of the
bundle alone. The firmware that will paint the dial is the only thing allowed
to say "loadable", and it now says it before it commits, at the door, on the
row, and in the boot's log. The hub's only fix was cosmetic: the theme card
re-reads its rows after a store refusal, so the greyed button and the reason
tag that produced the refusal are on screen without an extra press.

Bench proof, same press, new firmware: the scan lists `b3 valid` as
`ok:false — a format-3 clock section made for a different panel`; the Store
POST still acks the queue, the worker then refuses it, `try_why` carries the
projection's sentence, the slot keeps drawing `av-kit`, and uptime never
reset. The stale bench bundle that b3's 2026-10-21 pass had missed is caught
by the same seam (`av-kit (bench)` now lists with its own refusal).

## 38 — The boot ghost: the commit hook paints only for the glass it is on — 2026-10-22

After every cold boot the menu's landing card carried the clock's first frame:
the av-kit dial ghosted under "MENU / push to open" until a trip to the clock
and back wiped it. D35 moved homing to the shell and nobody re-asked who owns
the mirror's rows at boot. The chain: `clock_view_init` composes the dial once
(model re-sync), whose L4 path marks the dial's rows dirty; the router then
homes to the MENU shell; the landing's first commit fires `clock_layer_commit`,
the hook restores the marked rows from the clock's GIF canvas and repaints every
layer over them - into the menu's frame, one writer per row and it was writing
for a view nobody could see. A round trip cured it because bounce's full
invalidate consumed the stale marks behind a running scheduler.

The hook's only gate had been the mode (`orb_sched_l4_active`). It gained the
glass gate next to it: `if (!orb_sched_running()) return;` - the same flag
`clock_view_set_bounce` already maintains, set true BEFORE the load on every
activation path, so the clock's own first paint is untouched and the marks made
off-glass simply ride to the next commit, where either the bands flush them as
the menu's own pixels or the first activation's bounce repaints them whole.
Bench proof: the cold-boot landing captured through `/api/v1/fb?fmt=raw565`
measures 1.12% non-black, 0.77% white (the title glyphs), and 0.00% chromatic
over the whole dial region - the ghost's art is gone. Parity, rung, residency
and the lifecycle suites (carousel, idle-dim, knob, menu) hold.

## 39 — Migration 2 Commit 4: the dial commits through its table — 2026-10-22

The clock's private L4 renderer is gone. `clock_layer_commit`,
`comp_add_jobs`, `aux_add_jobs`, `mark_all_layers`, the `CLK_*_JOBS` ceiling
defines, `layer_spr`, `CLOCK_L4_MARK_STATIC_BOXES` and the
`display_set_commit_hook(clock_layer_commit)` registration — `clock_view.c`
sheds 18.6 KB of text and the policy struct sheds its `mark_all` member.
In their place:

- `clock_layers_refresh()` runs at the end of the tick's policy callback (and
  once per activation, before resume). Every row's pose is DERIVED from the
  state the tick already settles — `s_ang_10[]` for hands and shadows, the
  seconds angle plus the start orientation at the tourbillon_advance frame for
  the carriage, `s_comp_frame[][0]` for window rows, `s_aux_ang_10[]` and the
  slide's `s_aux_pose[]` displacement for pointer rows — diffed against the
  row's last-pushed descriptor, and only an actual change pays a
  `layer_set`. The wake transition (hidden to visible) adds one `layer_touch`:
  the box no mark site could have marked. A row that never moves costs one
  memcmp.
- The weld point is `sched_flush_commit()` in `orb_sched.c`, registered by
  `orb_sched_start()`. Commit 2's interim tick-side call is removed: one
  commit consumes the whole mark set, and the flush is the one place every
  repaint — tick-caused or LVGL-caused — must pass. §38's ghost fence travels
  with it whole: the hook carries `if (!orb_sched_running()) return;` beside
  the mode test, so an off-glass dial still welds nothing and its marks still
  ride to a flush that wants them.
- The gates mirror the retired list exactly (widget existence, angles ever
  posed, comp frames ever selected, the theme's `shadow_on` word), which is
  what makes the fbgrab diff the proof it is: the table draws this dial's nine
  rows because the bake names them, the projection proves them, and the
  retired hook drew the same nine.
- `blob()` stays, and the record says why: the classic LVGL fallback for
  non-GIF themes still fills its widget descriptors through it
  (`make_layer`, `comp_slot_show`, `tourb_chords`). The L4 path resolved
  against the payload through Commit 2's fold since the row existed, and P9's
  in-image bundles delete the fallback and the accessor together.

`tools/gfx_parity_test.py` keeps its 3116942 pin and gains two documented
strip rules for the retired mark seam; `tools/host_orblayers_test.py`'s
section 14 now pins the hook (name, gate, registration, and the tick body
WITHOUT a commit call) where it pinned the tick call. The full `host_*.py`
suite, the Go suites, and `idf.py build` land the host gate.

### Correction (2026-10-22): the locality gate refused every orbital carriage, and the bake shipped its orbit frozen

**Reported on glass.** Orbital arrow, installed into the slot on orb-B, animates its
escapement and never turns. The projection line says why:

```
bundle "Orbital arrow" projected into a dial: 0 complication rows, 0 pointer rows, tourbillon_n 0 @ 0 fps start 0
plate bank: 8 keyframes @ 4 fps, loop
```

`tourbillon_n 0` is no carriage layer, and only a carriage layer turns: `apply_angles`
poses hand slot 5 from the seconds angle, and this doc's own carriage rule is "the
device applies the carriage's rotation from `seconds/60 * 360 + zeroRotationDeg`;
never bake it in." A keyframe bank is blitted unrotated. The 8 frames still step, so
the escapement lives; the orbit is frozen at the instant the walk sampled it, because
`compose()` draws the cage at `TURN.second(date)` and one `date` serves the whole walk.

**The cause was one precondition.** `splitPolicy3` offered the carriage carrier only
when the measured motion box was local: `area <= panel / 3`, 72,385 px. It measured
that box off the PLATE frames, and the plate frames contained the carriage. An orbital
arrow with `tip: 194` sweeps a circle near the dial's rim, so its motion box measures
about 402 x 359 = 144,318 px — every orbital dial fails that gate by construction. The
motion that proves the carriage turns is the motion that disqualified it. The bake fell
through to the plate bank and composed the frozen arrow into all 8 frames.

**The plan already knew, twice, and filed it as a table row.** §35's sweep table records
`carriage (sprite) | none today | every caged train measured whole-panel`, and the
correction above it says of kitetour: "it had no carriage row, so its tourbillon never
turned." Both read as observations about the presets. They were the defect, and no
orbital dial could escape them.


**The fix, in three parts.**

- `compose()` honours `hidden.cage`, so the bake captures the plate WITHOUT the
  carriage. FORMAT 2 already did this through `exportKit`'s `noCage` copy; FORMAT 3's
  walk composes for real and needed the flag. Without it the shipped plate keeps a ghost
  arrow beneath the live one.
- `splitPolicy3` answers two decisions in one shape: the plate's carrier at the top
  level, the carriage row under `.carriage`. The row is priced on its own measured box
  (`carriageW/H` — the cycle-wide ink crop the baker takes anyway) and billed FIRST, so
  the bank thins against the room the row left instead of competing with it.
- The row is mandatory for EVERY caged dial, not just orbital ones. Because the plate
  now bakes without the carriage, a caged dial that ships no row loses its tourbillon
  outright — so when the row will not fit, the bake refuses and names the byte, in D34's
  discipline. A plate bank cannot turn a carriage, so falling back to one is not a
  degraded bake: it is a dial that looks installed and cannot do the one thing its
  design names.

**The arithmetic, off the recovered kit3 manifest** (ink box 245 x 306 = 74,970 px,
`per` 224,910 B, 8 frames at 4 fps, 59,070 B of hands and glass): the carriage answers
8 frames at 4 fps for 1,799,280 B, and the plate thins to 4 keyframes at 2 fps for
1,737,248 B. Both carriers sit inside the 4,128,768 B the slot leaves. The same dial
could answer only `bank` before this.

**What this corrects above.** The `carriage (sprite) — none today` row was a property of
the gate, not of the presets. Orbital and kite carriage now take the row.
`headless-bundle3.test.js` grows the section to eight new checks (170, up from 162, and 178
after the rect correction below): the
carriage over a still plate, the bank and the row together, the row billing the bank's
budget before the thin, the refusal when a carriage will not fit, and the refusal when
the carriage box was never measured — and at the device's own door, the compiled
`orb_clock3.c` projecting one section that carries BOTH a plate bank and a carriage row.
That last pair is the invariant the strip demands: once the plate bakes without the
carriage, a caged dial that ships no row ships no tourbillon, so every caged dial refuses
rather than lose art it was handed. Pricing a swept carriage off the plate box is also
gone — it under-prices, the direction this suite refuses to be wrong in.

**Second miss, same bake, same day.** The re-bake then refused at the slot door with
`the bake's art bank is 7,064,426 B against the 4,128,768 B the slot leaves for banks`. The
plate's 4 keyframes priced correctly, at 1,737,248 B. The row did not, for two reasons. The
composer measured the carriage box at `alpha >= 8` and added no pad, while `alphaBbox` crops
at `alpha > 0` and `bakeTourbillon` pads by 2. And FORMAT 3 never cropped at all: it shipped
each cage canvas at its declared extent. A 402x359 arrow billed 3,463,632 B and shipped
5,211,744 B. `carriageRect3` now owns that rect alone: the baker crops the FORMAT 3 row to it
and moves the draw point and pivot with it, the composer bills the same call, and the rect
widens to hold the pivot the row turns about. `bakeTourbillon` passes no pivot, so the FORMAT
2 crop stays byte-identical and `gfx_parity_test.py` still holds at the `3116942` pin.
`headless-bundle3.test.js` reaches 178 checks: priced bytes equal shipped bytes to the byte
on three row shapes, one alpha-3 texel moves the rect, and the compiled dial seats a cropped
row at (198,198) rather than at the canvas it was cut from. Off the reported figures — 8
frames at 4 fps, 115,434 B of hands and glass — the dial now fits every way its art can
measure: 4,086,818 B with the plate riding the still at a 406x363 row, or 3,589,930 B thinned
to 2 keyframes and a 4-frame row if the art truly covers the panel.

**Bench obligation, UNJUDGED.** The bake runs in a browser, so the figures above are
computed from the kit's committed geometry, not baked on glass. The proof is a re-bake
of Orbital arrow answering `tourbillon_n 8 @ 4 fps` in its projection line, then the
fbgrab check this session could not finish: two committed frames a minute apart, and the
centroid of the changed pixels must travel about 6 deg/s around the dial. Until that
prints, this correction is landed and not passed.

---

## 40 — D36 as landed: the image ships chrome, the hub seeds the rest — 2026-10-26

D36 (§0.11) shipped as ruled. What the tree looks like after the cut:

**Firmware.** `CMakeLists.txt` no longer builds or stages `assets/orb_default.img`; the flash manifest is the four device images. `orb_app_install.c` lost the image front (`orb_app_install_image`, `provision_clean`, `provision_pair`, `factory_restore`, `factory_rearm`, the `appsrc_t`/`src_read` read abstraction) — the ladder keeps exactly the callers it had before P9 added a second source. `orb_app_factory_blobs.c` is deleted. `main.c` lost the provisioning rung and the RESET-ALL rearm call. `orb_net.c` lost `POST /api/v1/apps/factory`, the factory labels in the page JS, and the restore include. The shell menu, its `is_home` row, the long-press binding, both behaviour implementations and the kind registry are untouched — a bare flash now boots to the menu with zero app rows and zero themes, which is the state D13 first imagined and D30 first built for.

**Generators.** `tools/make_factory_apps.py` now writes the containers to `tools/orb-manager/seed/` instead of transcribing C arrays, and stamps serial 0 so the first card send installs instead of refusing an out-of-range id. `tools/make_seed_theme.py` bakes `seed/orb-default.orbtheme` from the same `assets/orb_default.img` pixels the old flash rule carried (FORMAT 3, `--check` idempotent). The three seed files are committed artifacts: the hub's embed keeps a downloaded release running without a source tree, and the device never sees a container the card path would refuse.
<!-- SUPERSEDED 2026-10-29 by D37 (§0.12) on the theme leg only: make_seed_theme.py and the
shelf file it emitted (themes/aviator.orbtheme, renamed from orb-default) are deleted, and
the default theme is now the Composer bake themes/skeleton.orbtheme, gated by
tools/make_default_theme.py --check. The generator's own contract — a bundle that round-trips
byte-identical to the slot image — was the thing that made the gap permanent: a slot image has
no preview plane to lift, so no repack of it could ever picture itself. The .orbapp leg of this
paragraph stands as landed. -->

**Hub.** `seed.go` adds `POST /api/orb/seed` (single-device and multi-IP, same gate as `orbApply`: no cardless row, no running app, token-gated). `seedNeeded` reads menu rows, installed apps and themes and answers the missing step list before any write; `seedRun` mounts the card, PUTs the art, installs the theme, POSTs both apps, PUTs the settings (active theme first), and streams an NDJSON line per step — `done` for a step already satisfied, `wait` for an in-flight install. `web/tabs.js` shows one "Load the starter apps" row per device, disabled with the honest reason when the device is unseedable, and `web/app.js` fires the same route right after join when a device announces zero themes, so a brand-new board needs no press at all. The UI test pins the shape; `seed_test.go` drives fresh, idempotent and gated passes against a fake grown to answer the seed doors, and the fake's `/api/v1/apps` now reads the menu exactly as `orb_net.c` reads it (chrome row first, live slots in order).

**Tests retargeted.** `tools/host_orbapp_install_test.py`'s D35 sentinel asserted the removed functions; it now asserts their absence in the firmware and the presence of the seed contract — the generators write the three committed artifacts, and the hub's `seedRun` walks the device doors. The whole Go suite passes with the bundle guard armed against the rebuilt tree, and the rebuilt committed bundle carries four images at v1.1.20 — the art bank is gone from the flash set, and the staleness pin (`TestBuiltInBundleMatchesBuildDirWhenPresent`) proves it.

## 41 — The preview stall: a stream's unsent tail pinned the radio, and §17's PSRAM line returns — 2026-10-31

**Symptom.** After a few minutes of normal hub use, orb-A's internal heap sat at ~4 KB free with a 1.5 KB largest block; card reads took 16 s and every theme preview came back torn. It read as a leak that only a reboot cleared.

**Mechanism** (`tools/bench/heap_watch.py` capture plus the hub's `-trace-orb` request log, 11:28). TX buffers were dynamic and internal (`CONFIG_SPIRAM_TRY_ALLOCATE_WIFI_LWIP` off). A preview streamed while the radio was busy — here, a fresh scan that `h_wifi_scan` answers with "scanning" and then keeps sweeping, which the hub's one-request lane cannot see. The stream filled its 5,760 B TCP send buffer, and those unsent bytes held the internal RAM a 1.6 KB TX frame needed to drain them. `h_sd_preview` gave up at 44,392 B (`error in send : 11`) while the hub had received 38,664 B; the ~5.7 KB difference stayed queued in lwIP for ~110 s after the handler returned, and every preview in that window walked into the same wall. The heap came back by itself at 11:30:28 with no reboot.

**Fixes.**

1. `h_sd_preview` and `h_app_editor` answer `503 the radio is scanning` while a scan the door armed is on the air (`scan_on_air`). The hub waits a 503 out (three waits of 1.5 s), and treats a dial that cannot connect the same way, because that is the radio off-channel.
2. A big-body door that tears arms `SO_LINGER {1,0}` (`sock_abort_on_close`, `CONFIG_LWIP_SO_LINGER=y`): httpd's close becomes an RST and lwIP frees the queued tail at once. The hub retries a mid-body read error once.
3. The hub closes every orb connection with an RST (`orbnet.abortOnClose`), so a stream it abandons cannot leave a half-closed pcb holding data on the orb.
4. `CONFIG_SPIRAM_TRY_ALLOCATE_WIFI_LWIP=y` returns, with `CONFIG_SPIRAM_IGNORE_NOTFOUND=y`. §17.2's failure — httpd's worker stack no longer fitting — has been answered since 2026-10-26 by the stack shield, and httpd came up on every boot today. The failure that remained is a Kconfig trap: the dynamic TX choice depends on `!(SPIRAM_TRY_ALLOCATE_WIFI_LWIP && !SPIRAM_IGNORE_NOTFOUND)`, so turning the PSRAM line on alone silently selects 16 static TX buffers, and `esp_wifi_init` dies (`alloc eb fail(1)`, `ESP_ERR_NO_MEM`). That flip persisted in the local `sdkconfig` after the line was reverted, and three builds of otherwise good source failed Wi-Fi before the `sdkconfig.h` diff showed it. §17.5's ruling — that the radio knobs are the wrong lever for the boot-time budget — is not contradicted: this is a different failure, the steady-state drain, and the boot budget improved rather than moved.

**Measured, orb-A, same scan/preview stress (`tools/bench/scan_preview_stress.sh`: fresh scan, preview straight behind it, card list, heap).**

| | v1.1.40 `e7cfc22` | fixes 1–4 |
|---|---|---|
| `post-wifi_start` internal free / largest | 2,223 / 2,048 | 11,507 / 7,168 |
| `sta-connected` internal free | 15,639 | 26,147 |
| previews torn mid-stream | 4 of 9 | 0 of 12 (3 whole, 9 refused 503) |
| worst largest block over the run | 992 | 8,704 |
| slowest `/api/v1/sd` | 30 s timeout | 3.4 s |
| stranding | caught at ~2 min | none in 9 min |

Through the hub, seven previews each requested behind a fresh scan all arrived whole (2.4–10.3 s); the orb ended at 21,231 B free, 12,288 B largest.

### 41.1 v1.1.42: fix 4 comes back out, and a panic now explains itself — 2026-10-31

An owner's theme send on v1.1.41 ended `rst_name: panic` mid-slot-write, with the slot headerless (`last store did not finish`). Five captured stores on v1.1.41 did not reproduce it: quiet, under 200 ms status polling, a hub-style upload with the card copy unchanged and then with it deleted first, and with previews streaming. None panicked. What the captures did show was fix 4's cost at the radio:

| | without `SPIRAM_TRY_ALLOCATE_WIFI_LWIP` | with it |
|---|---|---|
| boots with "no lease 15 s after associating" | 0 of 10 | 4 of 12 |
| association | 3.9–9.1 s | 3.7–29.8 s, one boot not in 32 s |
| harsh hub stress (cold previews beside back-to-back fresh scans) | 9–10 of 12 previews whole, dips recover in ~10 s | 12 of 12 |

Software AES (`CONFIG_MBEDTLS_HARDWARE_AES=n`) removed `esp-aes` failures but moved the same bounce failure to `esp-sha`, and did not cure the missing leases. An orb that sometimes takes half a minute to get online, plus one unexplained panic in the slot write, outweighs the stress headroom; fixes 1–3 already keep a stall from stranding. v1.1.42 ships the stock radio config. `sdkconfig.defaults` records the Kconfig trap for whoever retries it.

**The panic recorder.** `main/util/orb_panic.c` wraps `esp_panic_handler` (`-Wl,--wrap`), so faults, `abort()` and both watchdogs land there before IDF prints and resets. It keeps kind, IDF's reason string, core, PC, EXCCAUSE/EXCVADDR and up to 12 backtrace PCs in RTC no-init memory behind a magic and a checksum, and `/api/v1/status` reports them as `panic` with `boots_ago`. Decode with `xtensa-esp32s3-elf-addr2line -pfiaC -e build/gorb-os.elf <bt>` against the image the orb runs. Proven with `POST /api/v1/debug/panic?kind=abort|fault&confirm=CRASH` (debug-gated): `abort` recorded as `IllegalInstruction` with `panic_abort -> abort -> h_debug_panic`, `fault` as `StoreProhibited` at `h_debug_panic`. `/status` measured 1,472 B with a record.

**The near-miss, for the next hand that touches boot memory.** The first recorder build kept its JSON buffer in `.bss` (320 B) and the hook in IRAM (~200 B). That was enough to crash-loop the board: `prov_reader_task` aborted in newlib's `lock_init_generic` taking the USB-serial VFS lock right after `esp_wifi_start()`, where internal free is ~2 KB. Arming that driver earlier only moved the shortfall, and the reader's TCB then failed instead ("serial command door is disabled"). The shipped recorder costs zero internal RAM: the buffer is PSRAM, and the hook lives in flash, because both IDF panic entry points (`panicHandler`, `xt_unhandled_exception`) re-enable the cache before calling `esp_panic_handler`. DIRAM is 246,715 B, identical to v1.1.40. The single `esp-aes`/`esp-sha` allocation failure per boot with Skeleton active is pre-existing: v1.1.40 logs the same with that theme.

**Store check.** `tools/bench/store_check.sh quiet|status|previews|upload` runs a captured slot write while the radio is busy, and is now part of shipping firmware. v1.1.42 candidate: quiet 9.6 s, previews streaming 16.5 s, fresh upload plus auto-store 15.5 s, no panic, no staged flag.

### 41.2 The store read its card unlocked — the theme-load failure's root cause — 2026-10-31

`store_check.sh previews`, run on the v1.1.42 candidate as the release gate, emptied the slot: `esp_dma_capable_malloc(125): Not enough heap memory`, `sdmmc_read_blocks failed (0x101)`, `install: bundle ended before its declared pixels`, and the reboot drew the base face. The mode streams previews of every card theme, including the one being stored. That is what a hub send does: `handleThemeUpload` drops the theme cache, and the read-ahead pass fetches planes while the orb is still storing.

`card_open_verified_slug3` walked the directory (`orb_files_walk` locks and unlocks itself), then called `card_open_locked3`, whose contract is that the caller holds the card. Nothing took the lock, so every install and every preview read ran without it, and without the tile-ring loan that travels with it (orb_sd.c: "held for one mount, one upload, one install"). Listings on the httpd task borrowed and re-funded the ring in the middle of a store, and the SD driver's 125 B bounce found nothing. The shape predates `a9a5c82`'s slug generalisation; `card_close` has been releasing a lock it never took.

Fixed by taking the lock between the walk and the open. The scan refuses during any card job, as it already did during uploads, except on the job worker itself. `h_sd_preview` and `h_app_editor` answer 503 during a job instead of waiting on the one httpd task. The hub's theme-seed gate reads `uploading` or `job_busy` as "card not read", never as `card_count: 0`. All four `store_check` modes then passed (quiet 9.6 s, status 7.9 s, previews 15.0 s, upload 15.0 s), and a send through the hub with its read-ahead running stored and rebooted clean. The owner's "theme load failed" on v1.1.41 had this shape. Its panic may be a second face of the same DMA wall; the recorder will say if it recurs.

### 41.3 "Headers, then nothing": the tile ring took its memory back at the network's worst moment — 2026-10-31

After a hub start the zone table (`/api/v1/config`, a 4,554 B one-shot reply) intermittently answered its headers and then nothing until the client gave up. `/`, `/themes` and every other multi-segment one-shot reply did the same; small replies and the one-segment preview stream got through. Host-side `tcpdump` (`host 192.168.2.32 and port 80`) ruled out the air: the orb's TCP acknowledged the request in 19 ms, and the httpd task did not answer it for 10.5 s. It reproduces on demand by cutting a preview or editor stream mid-body and requesting the zone table right after: v1.1.40 stalled 2 of 6, v1.1.42 1 of 6. The defect predates fixes 1–3. The old hub's read-ahead, which kept starting large transfers and cutting them, made it frequent.

The serial log had it all day. Every card read lends the display's 18,640 B tile ring to the SD driver, and `display_dma_return()` took it back **synchronously** in `orb_sd_unlock()`, on the task that had just released the card. That is the httpd task, about to send the reply the read was for. The refund left `largest internal DMA block 1536 B`: one Wi-Fi frame fits, a multi-segment reply does not, and the send blocked until `send_wait_timeout`, holding the one httpd task for every request behind it.

Fix (`display.c`): the return leaves the ring parked with the loan closed, and the flush path (LVGL task) takes it back once `ring_refund_due()` says so. That is immediately if the pool can fund the ring and still leave 8 KB contiguous, otherwise after a 1.5 s network window, so the dial always comes back. Never PSRAM-direct meanwhile; that would pile bounce copies into the very pool being protected.

Measured on orb-A: cut-then-zone-table 0 stalls in 12 (from 1–2 in 6). With 30 s of continuous preview streaming the dial held 10–17 fps throughout, the ring came back 16 times, none were left unreclaimed, and 33 of 33 previews arrived whole. `store_check` previews 10.0 s and upload 15.5 s, clean. The hub startup replay: zone table 0.70 s, scans 0.02–0.05 s. DIRAM unchanged at 246,715 B. All 31 host suites pass.

## 42 — The home location, the `location` cap, and kind 4 — 2026-11-01

The flight tracker (docs/flight-tracker-design.md) brought three platform changes, recorded here because this file is the ledger.

- **Behaviour kind 4 (`flights`)** joins picker=1, wasm=2, clock=3: a compiled behaviour module (`main/flights/flights_view.c`) over the OS feed service `orb_flights`, like the picker.
- **`POST /api/v1/apps/cfg?id=&key=&value=`** writes one declared setting through the broker's `cfg_set`/`cfg_set_str` gate, so a hub can configure an app without the dial. The hub allows it; no hub page uses it yet.
- **CAP_LOCATION = 8** (`CAP_N` 9), the fifth owner cap: the OS home location through `orb_svc_t.home`, appended after `status` so every earlier entry keeps its place. D19 unchanged: declared at install is the grant, and PERMISSIONS shows a fifth row to take it back. `orbapp.CAP_OWNER`, the hub's `AppCapNames`, the fake's `capNames` and the manifest's refusal sentence all name it; a bit at 9 or above is still refused.
- **The home location replaces the dial's zone choice (owner rulings 2026-11-01).** `main/net/orb_home.c` stores lat/lon (1e-6°), a place name and the zone it set (blob `home` in `storage`/`orb.home`, so a factory reset's partition erase takes it). Setting a home sets the zone: the caller's when it sends one, else the nearest big city's (the hub sends none since its two-step card, 2026-11-01: the location drives the zone) from `main/net/orb_cities.c` (GeoNames 500k+ plus 185 zone-correction rows, ~23 KB, generated by `tools/make_cities.py`). The one door is `GET/POST /api/v1/home` (`?lat=&lon=` or `?code=` previews without storing, and answers with the point), driven by the hub's Orb tab. The dial has no zone or home page any more: a HOME page with a character-per-press editor was built and then removed by a second ruling the same day, together with the TZ page it replaced (top page: AP, DISPLAY, PERMISSIONS, APPS, ABOUT; the menu's saved position moved to NVS key `pg2` because the page ids shifted). `orb_net_tz_select()` went with its only caller. A third ruling the same day removed AP (a stub that never worked: a push-input cannot type a passphrase) and gave its row to ABOUT, so the top page is ABOUT, DISPLAY, PERMISSIONS, APPS. ABOUT opens on its address row, where the list gives way to a QR code for `http://<ip>/`, the orb's own page, which is where settings are to be developed from now on; turning shows the other facts. The code is LVGL's qrcodegen (`CONFIG_LV_USE_QRCODE`, +7.8 KB flash) drawn into a 3.3 KB PSRAM plane and shown through the menu's preview image, so the LVGL pool pays nothing. Bench on orb-A: the frame decodes (OpenCV) to `http://192.168.2.32/`. Flash headroom after this: 29.6 KB. Host suite: `tools/host_geo_test.py` (1,545 checks, 14/14 mutants).
- **The upload identity tuple now includes the gate words** (`caps`, `period_ms`, `n_settings`, `behaviour_kind`). Before, a container that changed its declared caps at the same release was filed "unchanged" and dropped, leaving the card's old consent in place (found on orb-A when the tracker gained `location`). A settings-table edit that keeps the same count is still invisible to the tuple: the table sits outside `hdr_crc` and nothing checksums it.
- **Install still needs a reboot** before a re-installed row's new caps take effect: the broker loads grant words once at boot. Seen on orb-A: declared `net, location`, granted `net` until the reboot.

## 43 — Apps carry their code: the clock, the HSB editor and the flight tracker are wasm, and Layout C — 2026-11-01

Owner's request (2026-11-01): make the apps legitimate apps, their code inside the `.orbapp` and not just their ledger, self-reliant on OS methods only; then shrink the app partition to what an app actually takes and give the space to the OS. The menu stays OS. Asked and answered the same day: **the code tier is wasm3, per D20** (the native-ELF alternative was offered and declined). Benched end to end on orb-A.

**What an app is now.** One wasm32 module in the container's code region, built from `apps/<slug>/*.c` by `tools/build_apps.py` against `apps/sdk/` and nothing else — no libc (`apps/sdk/orb_rt.c` is the runtime: mem/str, a bounded `snprintf` with `%f`, `strtod`, rounding; `apps/sdk/libc/` the headers), no OS header, no LVGL. The whole OS surface is the `orb` import module in `apps/sdk/orb.h` (+ `orb_dial.h` for the dial). The build refuses an import outside `orb`, a name the shim does not bind, and a signature that differs from the shim's bind table (the 2026-10-21 underscore-signature class of bug, caught at build instead of at load). `make_factory_apps.py` packs the module as `behaviour_kind` 2 with `wasm_mem_max` = the module's one 64 KB page. Kinds 1, 3 and 4 are retired and unregistered (C6: never reused).

| App | wasm code | ledger slot | imports |
|---|---|---|---|
| clock | 16,967 B | 28 KB (its 756 KB Composer editor stays on the card) | 26 |
| color_picker | 9,263 B | 20 KB | 9 |
| flights | 28,768 B | 40 KB | 33 |

**The OS side** (`main/app/`): `orb_app_wasm.c` binds ~60 imports — time and local time, log, settings, beat and burst, widgets (`orb_ui.c`: per-slot handle tables, box/label/props, and a PSRAM canvas whose fill/pixel/ring/disc/line/text loops are compiled C, §5's rule), option pages (the guest answers `orb_opt_label/value` through `orb.reply`), sound, home, power, the network (`orb_app_net.c`: one HTTPS GET per app on one PSRAM-stacked task behind the flight feed's old gate, the body in PSRAM read in slices; per-app credentials the app asks to have attached and never reads — `/api/v1/flights/key` is now this store's door for slug `flights`, NVS location unchanged), maths, and the dial. Exports: `orb_init` required; activate/suspend/resume/show/tick/service/input/set_armed and the opt family optional. The beat is the shim's own `lv_timer`, armed only on the glass. A press an app hands back on its own reports through `orb.armed`.

**Two hardware facts that shaped it.**
1. *wasm3 cannot tail-call on this toolchain.* The Xtensa windowed ABI makes every executed op a native frame until its block returns. The picker's `orb_init` ran the LVGL task's 8 KB stack into the heap (LoadProhibited inside `heap_caps_malloc` under m3's lazy compile). Every guest call now runs on one shared 64 KB **PSRAM** stack via `esp_execute_shared_stack_function`; measured peaks: picker 0.7 KB, clock 15.3 KB, flights 18.5 KB (`wasm_stack_peak` in `/api/v1/status`).
2. *No flash operation may start on a PSRAM stack* (`spi_flash_disable_interrupts_caches_and_other_cpu` asserts `esp_ptr_in_dram(sp)`). So settings reads answer from a per-app RAM mirror loaded before each call on the task's own stack, writes are validated against the descriptor and persisted by the jobs worker, the grant word is warmed before every call (`orb_svc_grants_warm`), credentials are cached at bind, and the dial stage is built and run/parked by the shim's hooks, never from inside a guest.

**The dial stage.** `main/clock/clock_view.c` keeps everything that is pixels and frames — plate and delta bank, row widgets and the L4 painter's rows, tourbillon frame bank and chord marks, complication windows/strips, damage marks, the delta-bank beat-hold of the second fraction — and lost everything that decides what the dial says. `apps/clock/main.c` carries that policy verbatim (lifted, only the OS calls respelled): D41's drive (source, path, cadence, ease, parent, twin), complication values and blink, D39's sound schedule and the minute repeater, and §26's base face (D31: the app's default, three labels). Each frame the stage calls `orb_tick`; the guest reads `dial_now`, posts `dial_pose`/`dial_comp_set`, plays its own theme sounds with `dial_snd_*` (absolute instants, anchored loops, owner settings); the stage leases the voices per frame. Records cross verbatim (`apps/sdk/clk_types.h` is a byte copy the build keeps identical). Only the app whose slug owns the `clock` section (D23) may open it. On the bench the themed dial poses correctly against local time at the same 4–5 fps the compiled clock delivered.

**The Themes page is the OS's** (`main/menu/themes_page.c`, a settings-only row beside USB Drive and Sound; `orb_app_service_all` now services those rows). A theme covers every app, and a wasm clock cannot walk the card or install into `assets`; the clock's `sd_read`/`themes` caps are gone from its manifest.

**Layout C** (`partitions.csv`; image 2,063,056 B):

| Partition | Offset | Size | Was |
|---|---|---|---|
| ota_0 / ota_1 | 0x020000 / 0x3A0000 | 3.5 MB each | 2 MB each (0.7% free before this work) |
| assets | 0x720000 | 8 MB | unchanged size |
| storage | 0xF20000 | 24 KB | moved from 0xD60000 |
| apps | 0xF30000 | 832 KB (8 × 104 KB: 4 KB header + 100 KB payload) | 2.5 MB (8 × 260 KB) |
| www | — | — | 1.25 MB, read by nothing ("Phase 4" never built): removed |

`APPS_SLOT_GEOM_CAP` is now its own 100 KB, decoupled from `ORBAPP_GEOM_BYTES_MAX`. The image has 1.6 MB (44%) of slot headroom. orb-A crossed with its credentials intact by reading the 24 KB `storage` at the old offset and writing it at the new one in the same esptool session as the table (`0x8000`), otadata, and the app; `assets` and `apps` came up empty and were refilled from the card through the ordinary doors.

**Smaller rulings taken on the way, each recorded where it bites:**
- D16's floor, `ORBAPP_BEAT_MIN_MS`, 3000 → **1000 ms** (writer, reader, suites): a wasm beat redraws its own page, and flights ran at 1 Hz.
- **An install of a code row ends in a reboot** (`orb_jobs_reboot_soon`): the module loads only at boot (D11's "an install ends in a reboot", now literal for code apps).
- `CONFIG_ESP_MAIN_TASK_STACK_SIZE` 3584 → **6144**: `init_all` runs code apps' settings/grant reads on the main task ("stack overflow in task main" on the first boot with two code apps). `app_main` returns, so it is boot-time only.

**Owed.**
1. ~~`tools/host_app_registry_test.py` drives the retired native kinds~~ — **done §43.4**: a tracing `orb_wasm_iface` stub, wasm starter rows.
2. ~~`host_orbapp_reader_test.py --mutations` stops at `asset_abi_bumped_alone`~~ — **done §43.4** (the anchor follows `ORB_ASSET_CLASS_ABI 3u`; 28 mutants, 0 escaped).
3. A new flights key no longer forgives adsb.lol's rest at once (the rest is the app's state now); it waits out its rest.
4. An upgrade keeps the slot's owner words (grants, faults, settings). Superseded in part by §43.3: there is no on/off word any more to carry.
5. ~~The dial stage still lives under `main/clock/`~~ — done §43.1 (`main/stage/orb_stage.*`). The stage still reads the clock's record dialect; that waits on the hub merge with D49.
6. Sound on a themed dial was exercised only as far as "this theme carries no strokes" (Skeleton has no sound slots); a sound-bearing theme should be benched. **Done (§43.5):** the tick loop and the hour chime both play through the stage.
7. ~~The PSRAM redistribution~~ — **done §43.5**: LVGL's pool grows into PSRAM, with telemetry in `/api/v1/status`.

### 43.1 — D50 and D51 land: the generic stage, the HTTP client, the JSON tokenizer — 2026-11-01

- **D50, the stage.** `main/clock/clock_view.*` is `main/stage/orb_stage.*`; `clock_view_*`/`dial_*` are `stage_*`, and the guest imports are `stage_open`/`stage_row`/`stage_comp`/`stage_sound`/`stage_now`/`stage_pose`/`stage_comp_set`/`stage_snd_*` (`apps/sdk/orb_stage.h`). The theme store takes a bundle's sole section (D48) and remembers its slug (`orb_theme_live_slug()`); the stage belongs to that app, and any other app's `stage_open` answers `base = 1` so it draws its own face. Sound slots are numbered; the clock's slot names and hour patterns moved into `apps/clock/main.c`. The store's existing one-section refusal now says D48. Benched on orb-A: the clock drives its live theme through the renamed stage at 4–5 fps, 0 denials, 0 faults.
- **D51, HTTP.** `orb_https_request()` takes a method (GET/POST/PUT/DELETE/HEAD) and a body, accepts `http://` origins, hands every status's body to the sink, and keeps the response headers. `orb_app_net_request()` takes a full URL, per-request header lines (set, sent, removed — never carried into the next request on a kept connection), and a body up to 16 KB; the credential flag attaches over TLS only. Guest imports: `net_request`, `net_header`, plus `orb_net_get()` as an inline over it.
- **D51, JSON.** `main/app/orb_json.c`: a pull tokenizer with key, depth, unescaped string or double per event, `skip` for whole containers, sticky errors, a 16-deep stack. Guest imports `json_begin` (landed body or a ≤16 KB app buffer), `json_next`, `json_skip`; the 152-byte token crosses verbatim (size asserted both sides). `tools/host_json_test.py` checks event streams against Python's `json` over 14 valid and 16 malformed documents under ASan/UBSan, 8/8 mutants caught. Flights' `readsb.c` is now the schema only (a token consumer, 27,467 B app from 28,768); `tools/host_readsb_test.py` feeds it the host-compiled tokenizer's events, 24 checks, 6/6 mutants.
- **Still owed from §43:** the Themes page's per-app layer (D49) and the assets slot holding one theme per theme-aware app (one app per bundle means several resident at once). (The route parser moved onto the tokenizer below; the registry suite is §43.4.)
- **Two bench catches, fixed (orb-A, same day).** (1) The registry's C6 singleton rule — a second row naming an already-built iface rides the first row's screen — built only the first wasm app once all three shared `orb_wasm_iface`, leaving the picker and flights a black page; the wasm iface is exempt (one iface, N instances). (2) The loader now refuses a module that imports a function the OS does not bind, by name, before any of its code runs: an old flights module still importing the retired `net_get` crashed (InstructionFetchError) and took two C2 strikes. The check is `m3_FirstUnlinkedImport()`, a recorded addition to the vendored wasm3 (`components/wasm3/PROVENANCE.md`) — walking `M3Function` from `main` read a different layout than the component's PRIVATE flags define, and refused everything.
- **Measured after the move:** a 45 KB adsb.fi body (40 nm, 85 aircraft) goes from landed to parsed picture in ~340 ms of wall time at 400 events per service pass — twice the bytes of the pre-D51 23 KB measurement in about the same time.
- **Route lookups on the OS reader (D51).** `model.c`'s adsbdb scanner is replaced by a token consumer (`fm_route_begin`/`fm_route_take`/`fm_route_end`, same acceptance rules); the app reads the landed body through `json_begin(NULL)` and no longer copies it (flights 26,017 B). Host suite: same vectors through the host-compiled tokenizer, 57 checks, 29/29 mutants. Benched: ENY4173 DFW–CRP and AAL590 PHL–MCO parsed ~14 ms after landing.
- **Owner ruling on the theme area (2026-11-01).** The 8 MB `assets` area stays one shared pool, deliberately: an animated clock needs megabytes and a photo gallery almost nothing. Several apps' themes live in it at once, each taking what it needs, packed — never fixed equal slices. The Themes layer (D49) and its packing table are the next piece of theme work.

### 43.2 — App secrets: an option the app declares and can never read — 2026-11-01

Owner's question: an API key is an app option the hub must serve, and it must also reach the request. Answered with a fifth settings type, device side built and benched on orb-A (the hub side waits on the owner's hub work).

- **`ORB_SET_SECRET` = 4** (`orb_svc.h`; writer `SET_TYPES`, reader gate "outside C9's frozen 5", parity suites moved together). A secret's descriptor carries the **one host** its value may go to in its string field (`{"id":"key","type":"secret","host":"api.adsb.lol"}`); no default, no quota charge (it is not in the app's NVS namespace). The flight tracker's `key` is now a secret bound to `api.adsb.lol`.
- **Storage.** The credential store (`orb_app_net.c`) is keyed by (app, secret id); flights/`key` keeps its old NVS location, so orb-A's stored key carried over. Requests answer from a RAM copy filled at bind and on every write (no NVS on a PSRAM stack). **Uninstall erases the app's secrets** with its other owner words.
- **The app never reads it.** `cfg_get_str` and the settings mirror refuse a secret. The app learns only whether it is set — `orb_net_cred("key")`, re-asked when its cfg generation moves (a secret write moves it) — and names it on a request: `orb_net_request(..., cred "key")`.
- **The OS checks before it attaches**: the app declared that secret, the URL is `https://`, and its host is exactly the declared one. Anything else is refused outright (`ESP_ERR_NOT_ALLOWED`), never sent without it. Benched with a throwaway probe app: attached to its declared `https://example.com` (200), refused for `https://api.adsbdb.com` and for `http://example.com`.
- **The hub's contract** (for when it moves off `/api/v1/flights/key`): render a `secret` setting from the manifest as a write-only field; `GET /api/v1/apps/cfg?id=<slug>&key=<id>` answers `{"type":"secret","host":…,"set":…,"header":…,"tail":"<last 4>"}` and never the value; `POST /api/v1/apps/cfg?id=<slug>&key=<id>` with a JSON body `{"value":"…","header":"…"}` (header optional, default `x-api-key`; empty value clears). The same GET answers ints and strings too (`"value"`), so the hub's options page needs one read door. `/api/v1/flights/key` stays as an alias for flights/`key` until the hub switches, then goes.

### 43.3 — D52: an app is installed or it is not; the secret sweep — 2026-11-01

- **The on/off state is gone from the firmware.** The registry's `enabled` field and `orb_app_set_enabled`, the broker's stored per-row word and its two entries, the installer's door and its boot rung, `POST /api/v1/apps/enable`, the `enabled` field in `GET /api/v1/apps`, and the device page's Turn on/off buttons are deleted. A row whose init refuses is `failed` (shown with its reason, off the carousel) rather than hidden. The dial's doors page offers show / uninstall / remove-from-card, and **retry** on a faulted row, which posts C2's fault clear (`orb_app_clear_faults`) — the one way an installed app the OS stopped comes back.
- **Uninstall is a full forget.** `orb_svc_forget_row` already erased the grant word, the fault record and the app's `orb.app<slot>` settings; uninstall now also erases its secrets (`orb_app_cred_forget`, before the words, pinned by a lint and a reproducing mutant). Installing the app again provisions it fresh.
- **The secret sweep.** Boot rung `orb_app_cred_sweep()`, after `orb_svc_init()` and before the code rung: every stored secret no installed app declares is erased (including flights' old location when no installed flights declares `key`). Benched: the first boot erased the two values the bench probe left behind; the owner's flights key (ends `fvKA`) stayed.
- **Suites.** svc, menu, carousel, install and wasm suites moved off the retired state (the menu's retry vectors and the "retry clears another app" mutant are new; the wasm ladder lint now orders the code rung after the broker; the install ladder lint orders svc_init → sweep → code → init_all). The install suite's `verify_payload(fd, h)` mutation anchor was stale at `edabd47` and is repaired; further stale anchors in that battery (`scratch = heap_caps_malloc(...)`) and ten in the menu battery (eight still) predate this work and are owed separately. The registry suite stays held for the owner's hub work.
- **Documents.** `architecture.md`, `hub-app-library-plan.md`, `app-theme-editor-plan.md` and `.clinerules` describe the present and no longer carry the retired state. The dated records (this file's §0–§42 history and `bugfix-batch-2026-10-29.md`) had the on/off narrative cut on the owner's word: bench logs and rulings keep their install, uninstall, fault and seed facts, and the toggle steps are gone from them.

### 43.4 — The time budget, the storage carry, v1.2.0, and the hub off the retired doors — 2026-11-02

- **Runaway guests are stopped.** wasm3 yields once per loop iteration (a recorded addition to `op_Loop` in the vendored `m3_exec.h`), and `orb_app_wasm.c`'s strong `m3_Yield` traps once an esp_timer deadline passes: 1000 ms for `orb_init` (`ORB_WASM_INIT_BUDGET_MS`), 250 ms for every other entry (`ORB_WASM_CALL_BUDGET_MS`; the shipped apps use under 40). Two overruns are C2's two strikes. Benched on orb-A with a spinning probe: it trapped, was quarantined, and the dial kept running. The wasm suite catches 20/20 mutants. `/api/v1/status`'s JSON buffer moved to 6 KB in PSRAM (it overflowed at 2048 B with five apps).
- **The storage carry.** `main/util/orb_layout_carry.c` runs before anything opens `storage`. When `storage` (0xF20000) holds no NVS and Layout B's offset (0xD60000, inside `assets` now) does, it copies the 24 KB across, verifies it, then erases the old copy, so a later RESET ALL cannot resurrect wiped credentials. A board carried by hand only has its stale copy erased. "Is NVS" means: at least one ACTIVE/FULL/FREEING page whose header CRC checks, and every other page blank or dead (CORRUPT/INVALID). This replaces the hub-side carry first proposed: the hub's ROM client has no flash read, and the firmware covers serial and hub flashes alike. `tools/host_layout_carry_test.py` checks it against real NVS pages from IDF's `nvs_partition_gen.py` in a 16 MB in-memory flash: 11 cases, 8/8 mutants.
- **v1.2.0.** `version.txt`, the starter containers (clock 780,461 B including its editor, HSB 13,359 B; serial 10200) and the hub's embedded bundle (Layout C table, image 2,068,640 B) move together.
- **Secrets on the hub.** `GET /api/v1/apps` names each installed row's secret ids (`"secrets":["key"]`). The hub's Orb tab draws an App keys field per id through `GET`/`POST /api/v1/apps/cfg`, replacing the flight-only panel; the proxy allows the GET. `/api/v1/flights/key` is gone from the firmware, the hub and the fake orb.
- **The hub off the retired state.** `installflow.go` no longer posts the enable door after an install or a skip. The owner-shelf gate treats a row as hollow when it needs card bytes and has none. `seedverify.go` lost its switched-off refusal. `orbnet` dropped `AppEnable` and the `enabled` field. The fake orb dropped the door. Its uninstall now homes an on-glass row (D38) instead of refusing it, and the pinned refusal sentences follow the firmware's current text: the built-in row "cannot be uninstalled", and the no-module sentence belongs to the face door. Go suite green, including a secret round trip and a pin that the firmware carries no on/off state.
- **Suites repaired.** Stale mutation anchors: install 28/28, the menu battery (8 re-pointed, plus one retired because one-row-per-event input can never reach the open-group clamp), reader 28/28. The registry suite drives wasm rows over a tracing `orb_wasm_iface`. Hand mutants confirm its cases bite: dropping the singleton exemption and dropping the suspend both fail it.
- **`apps/README.md`** is the app author's page: layout, build, package, install, the ABI table, secrets, network and JSON, and the rules the OS enforces.

### 43.5 — PSRAM redistribution: the LVGL pool, measured — 2026-11-02

- **The measurement that decided it.** `/api/v1/status` now reports `lv_mem` (`total`, `free`, `biggest`, `peak`), sampled about once a second on the LVGL task (`display_lv_mem`). On orb-A's first v1.2.0 boot, with the menu, clock, HSB and flights pages all built from LVGL's 24 KB internal array, the pool peaked at **21,032 of 21,964 usable bytes**, 932 B from the edge. In steady state it held 4.8 KB free on every page. A pool that runs dry fails silently (`lv_obj_create` answers NULL and the widget never appears), and a fourth wasm app or a fuller flights page would have crossed it. `CONFIG_LV_MEM_SIZE` stays at 24 KB: the internal array is sized so httpd's stack fits on a provisioning boot.
- **The move.** `display_panel_early()` adds three PSRAM pools of `CONFIG_LV_MEM_SIZE` each beside the internal array (`lv_mem_add_pool`). LVGL sizes TLSF's index for `LV_MEM_SIZE`, so one larger pool is refused. After the move: 95,656 B total, 78,452 free, peak 21,172 at boot, and all four rows healthy.
- **Cost.** The clock held 4–5 fps at 85–94 ms per flush across twenty samples, the same band as before the move. The pools take 72 KB of PSRAM; 6.10 MB stays free.
- **Where the rest of the wasm tier already sits.** The 64 KB shared native stack, each module's linear memory and its code copy are in PSRAM, and so is the 6 KB status buffer. Internal heap on orb-A, steady state: 44,939 B free at v1.1.44 and 45–54 KB at v1.2.0, largest block 27,648 B both times. Static internal RAM (DIRAM) is 206,335 of 341,760 B.
- **The sound bench (owed 6), staged.** Skeleton plus three tones above 350 Hz (a 2 kHz 15 ms tick in an 8 s loop, a 700 Hz 90 ms minute jump, an 880/1320 Hz 600 ms hour chime) was built with `tools/orbsound.py add` and renamed "Skeleton Sound". Installing it on orb-A was held: it was 00:35 local, inside the owner's 22:00–07:00 quiet hours. The bench is to install it in daytime and read `/api/v1/sound`'s `stats` (`started`, `voices`, `blocks`) as the minute turns.
- **The sound bench, run (2026-11-02, quiet hours lifted for the test at the owner's word, then restored to 22–07).** "Skeleton Sound" stored and rebooted onto the dial (the upload held the hub's press lock). The wasm clock's `sound_policy` started the anchored tick loop through `stage_snd_play`: amp on, 1 voice, ~87 blocks/s. At 01:00:00 `started` went 1 → 2 (the hour chime) and the voice count fell back to 1 after its 600 ms. No minute-jump played, which is correct: Skeleton's minute hand sweeps, and only a stepping hand jumps. Restoring quiet hours stopped the loop within seconds (voices 0, amp off). Two things to look at: the loop anchor took ~18 `nudges`/s throughout, with `loop_err` touching −1/−2; and during the 3 MB upload one flights `orb_service` call overran its 250 ms budget (one C2 strike). The budget is wall time, so preemption by the upload counts against the guest.

### 43.6 — The time budget slips for large I/O; the tick loop's nudges explained — 2026-11-02

- **The gate.** `main/util/orb_io_window.{c,h}` is a nesting "a large transfer is running" bracket with a generation counter. `orb_sd_lock()`/`orb_sd_unlock()` open and close it, so it covers every card upload, theme store, app install and card read. The OTA door brackets itself too. When a guest's deadline fires while a bracket is open, or after one opened during the call, `budget_fire` re-arms for another slice instead of trapping, up to `ORB_WASM_IO_SLIP_MS` (2000 ms) of extra time per call. Each slice needs I/O of its own, so a transfer that came and went buys one slice, not the cap. A guest that really spins still traps once the slip is spent. `/api/v1/status` reports `wasm_slips`, counted in RTC memory so it survives the store's reboot. `tools/host_wasm_budget_test.py` lifts the shipped block into gcc: 6 vectors, 5/5 mutants. The wasm suite's arm lint now names the call-site arm (20/20).
- **Benched on orb-A.** An 8 MB raw card write (`/api/v1/sd/write`, 46 s) needed no slip and cost no strike: the card stream alone does not starve a guest. A 3 MB theme store did starve one. The flash copy into `assets` stalls every task that touches flash or PSRAM. That store read `wasm_slips: 3` after its reboot, with every app at 0 faults. Last night, without the gate, the same store cost flights a strike.
- **The tick loop's nudges are timestamp jitter, not drift.** A nudge is the mixer moving an anchored loop by one sample (45 µs), and only inside a block quiet enough to hide it. The mixer re-measures each block's sounding time from the I2S "sent" interrupt's `esp_timer` timestamp, and that interrupt's latency moves by tens of µs, which is one sample give or take. So the wanted phase flickers ±1 sample and the loop follows it: ~18 nudges/s against 86 blocks/s, steady for ten minutes. Real drift is zero. IDF divides PLL_F160M exactly to 256 × 22,050 Hz (28 + 152/441), and the I2S clock and `esp_timer` share one crystal. The loop held within ±2 samples (90 µs) of the wall second, with one snap in ten minutes, at the loop's start. Inaudible: the moves land in silence below −35 dBFS. If it ever matters (a dense loop with no quiet blocks cannot nudge, though zero-mean jitter does not accumulate either), a ±1-sample deadband or a smoothed block clock would stop the hunting.

## 44 — The overnight freeze: the LCD bus lock lost its hand-off across cores — 2026-11-02

*(Written as §43 on `main` in c280009; renumbered at the `feat/wasm-apps` merge, whose §43 is the wasm apps.)*

Orb-B (Gold, v1.1.45) froze overnight twice. It answered ping, and TCP connections opened, but httpd never replied and the glass stood still. It was a deadlock, not a panic. The board was still frozen in the morning, so its state was read over USB-JTAG (OpenOCD `esp32s3-builtin.cfg`, `adapter serial 44:BD:8D:78:26:18`). One trap: with memory protection on, the stock `gdb-attach` event runs `reset halt`, which reset both CPUs. RAM survived, because the ROM had not yet run, so the task stacks were still readable. Pass `-c init -c 'esp32s3.cpuN configure -event gdb-attach {}'` to attach without that reset.

- **lvgl** was in the flush path (`dma_dirty_bands_locked` → `esp_lcd_panel_draw_bitmap` → `panel_io_spi_tx_param` → `spi_device_acquire_bus(portMAX_DELAY)`), holding `s_ring_mux`.
- **httpd** was serving `/api/v1/sd` (`orb_theme_scan` → `orb_sd_lock` → `display_dma_borrow`) and was blocked on `s_ring_mux` behind lvgl.
- **Both CPUs** were idle. The SPI2 bus lock read `status = LOCK(dev0)` with no REQ or PEND bits, `acquiring_dev = NULL` and `in_isr = false`. The trans queue was empty, and the last color transaction sat finished in the return queue. The bus was free, and lvgl was queued for it, but nobody handed it over.

Cause: the SPI2 trans-done ISR was registered on CPU0 (`isr_cpu_id` AUTO, from app_main), and the lvgl task was created unpinned. Espressif's LCD application note says the bus lock "has concurrency race in multi-core scenarios" and prescribes running the SPI interrupt and the LVGL task on one core. A hand-off lost in that window leaves the acquirer waiting forever. A night of frames, with the hub's theme-list polls queuing behind it, met that window twice.

Fix (`display.h` `DISPLAY_LCD_CORE = 1`):
- The bus is initialised with `isr_cpu_id = ESP_INTR_CPU_AFFINITY_1`.
- lvgl is created with `xTaskCreatePinnedToCore(..., DISPLAY_LCD_CORE)`.
- The overlay's `display_band_commit` is the only panel writer outside lvgl: the boot overlay on app_main (CPU0) and the store's progress frames on unpinned tasks. It now hands every band to `lcd_band`, a helper task pinned to core 1 with its stack and TCB in PSRAM, and blocks until the helper answers.
- The request is a pointer passed in a task notification, so the hop adds no queue. The helper uses `ulTaskNotifyTake`, which is already linked, rather than `xTaskNotifyWait`, which measured +236 B of kernel IRAM.
- DIRAM is unchanged at 206,683 B against the build without the helper.

Core 1 keeps the panel off the radio's core (Wi-Fi is pinned to 0). The proof is a night without a freeze on orb-B. *(Never recorded; closed by ruling in §46, 2026-11-03. Revisit if orb-B freezes again.)*

## 45 — Apps carry their own version — 2026-11-02

Owner ruling: every app carries its own version; apps are atomic and independent from the
OS, modular and self-contained, version included, so an app's theme editor is bound to the
app and not to the hub or the firmware.

- Each app's stamp is `apps/<slug>/version.txt` (clock, color_picker and flights all start at
  v1.2.2, the last shared stamp). `tools/make_factory_apps.py` reads it per app for the header
  version and serial; the root `version.txt` stamps the firmware image only. §4.1/S6's
  "the release they belong to IS the release of the tree" is superseded: an app's release is
  its own.
- One stamp names one set of bytes, per app (D43 ruling 9): the tool refuses, by name, a
  container whose bytes differ from the one committed at HEAD under the same stamp. Proved by
  hand: an editor-only edit with no bump is refused in both write and `--check`; after
  bumping the clock alone, only the clock's container moves.
- Nothing on the device or the hub changed: install ordering, the Apps face's update offer,
  the editor's same-stamp shelf gate and the "orb's app is older" page already compare one
  app's version with that app's version. `host_orbapp_install_test.py` recomputes each
  starter's version and serial from its own file.
- *Superseded in part by §47 (2026-11-03): the stamp now carries the container's content
  hash, so the HEAD refusal above is gone; one stamp still names one set of bytes.*


## 46 — The owed list, closed by ruling — 2026-11-03

Owner ruling, on reading the open items gathered from this file, `composer-stack-plan.md`
and `flight-tracker-design.md`: none of them is pressing. Each one is closed as done, not
important, or *revisit if it comes up again*. Nothing here is owed until one recurs.
Closed by ruling, not by evidence: no item below gained a bench result or a test.

- **§44's freeze proof.** No night without a freeze on orb-B (Gold) was ever recorded. The
  core-1 fix stands as the fix. Revisit if Gold freezes again (JTAG procedure in §44).
- **Composer P5b and P5c owner tests, the P5c pointer bench bake, and P5d.4's angled and
  lifted fan/slider on glass** (`composer-stack-plan.md` §10): closed. P5d.4 stays shelved.
- **D49, the Themes page's per-app layer and the `assets` packing table** (§43.1), and with it
  the stage's clock-record dialect (§43 owed 5): not started. Revisit when a second
  theme-aware app needs a resident theme.
- **The registry suite held for the hub work** (§43.3): released, not owed.
- **Flights**: a new key waits out adsb.lol's rest (§43 owed 3) and stays that way; the
  secret's wire check (`flight-tracker-design.md` §6) stays unseen. Never probe adsb.lol by
  hand for it. The flights themes and editor (§7 there) and the unreproduced degraded stress
  run are revisit items.
- **§32's held debts**: D30's progress bar and lazy swap (item 3), the commit-hook caller
  (item 1), and M6(2)'s at-cap refill (item 4). Also §31's P8 fps-ladder consolidation.
  Revisit if one becomes needed.
- **§43.6's tick-loop nudges** and `composer-stack-plan.md` §5.5's light-dial contouring:
  inaudible and invisible as measured. Revisit on a report.

## 47 — An app's stamp names its bytes: the content hash — 2026-11-03

Owner ruling: app versions move once per push, not per commit, and an app carries a hash
the way the firmware does (`v1.2.7+238c503`), so every build is unique.

- **The stamp.** `orbsdk.container` writes `version.txt` plus `+` and the first 7 hex of
  sha256 of the same container under the bare stamp (`clock v1.2.16+9ec5595`). It is a
  content hash, not a git SHA: the container is committed in the commit it would have to
  name. Same sources give the same bytes and the same stamp; any byte change gives a new
  one. The serial still comes from `version.txt`, so install order is unchanged, and the
  C reader, the writer and the hub already accepted a `+build` tail (S6's grammar).
- **The HEAD gate is gone.** `make_factory_apps.py`'s refusal of changed bytes under an
  unmoved stamp (§45) is now true by construction, so it and CI's `fetch-depth: 2` are
  removed. The freshness gate (`--check`) stays.
- **`+build` never orders (semver).** `orbnet.AppVersionCompare` and the Apps face's
  `verCompare` strip it before ordering. One build equals itself; two builds of one
  release are not equal and not ordered (`false` / `null`). That keeps the editor shelf
  gate exact (an orb on another build reads its own region), and seed and restore never
  replace one build with another. `AppSameRelease` / `sameRelease` name the pair, and
  the Apps face offers **Update** for it ("the hub library has another build"), which
  is how a rebuild between releases reaches a dial. The clock editor's newer-design
  check reads past the hash.
- **Suites.** `host_orbapp_install_test.py` recomputes each starter's hash by writing the
  bare stamp back into the header (a mutant hashing the code alone fails both starters);
  orbnet pins equal, prerelease-under-release, release-over-hash, two-builds-refuse and
  `AppSameRelease`; `ui_test.go` pins Update for another build ahead of the ordering
  refusals; `headless-design` orders hashed stamps by release.

## 48 — Shell transitions: the bench before the design — 2026-11-04

*Closed by the owner, 2026-11-07: the carousel (§54) replaced it.*

**Direction (owner, 2026-11-04).** The menu leaves the knob's walk. A turn rolls from one
app to the next through an animation drawn from the theme preview, never from the app
itself, and the real view replaces the preview once it is built. The user picks the
animation. **The menu opens on a long-press.** A rapid back-and-forth rock of the knob was
proposed and declined in favour of the long-press, so there is no rock or jiggle detector.

**The bench.** `GET /api/v1/debug/fx?fx=slide|iris|fade|disc|drum&id=<theme stem>[&ms=][&hold=][&te=][&dir=]`
(CONFIG_ORB_DEBUG_HTTP, `main/display/orb_fx.c`). On the LVGL task, it animates from the panel mirror
(the glass as it stands, full resolution) into the theme's 232x232 preview plane, holds,
then pushes the mirror back verbatim. Every frame goes through `display_fx_frame()`, which
composes each 20-row slab straight into the tile ring while the previous slab is on the
wire. LVGL renders nothing. The mirror is never written, so the restore is exact.

**Measured, Gold (orb-B), v1.2.8+045e662-dirty, 350 ms runs, ring depth 2:**

| fx | te | fps | frame avg | compose avg / max |
|---|---|---|---|---|
| slide | on | 29.2 | 34.2 ms | 7.9 / 8.1 ms |
| iris | on | 29.2 | 34.2 ms | 8.0 / 8.3 ms |
| fade | on | 22.9 | 43.7 ms | 23.6 / 36.6 ms |
| disc (scaled gathers) | on | 29.4 | 34.0 ms | 9.7 / 15.0 ms |
| drum (row remap) | on | 29.3 | 34.1 ms | 10.8 / 11.7 ms |
| slide | off | 40.4 | 24.7 ms | 7.9 ms |
| fade | off | 31.1 | 32.2 ms | 22.0 / 36.3 ms |
| disc | off | 40.6 | 24.6 ms | 9.6 / 15.0 ms |

- **The wire is the floor: 24.7 ms per full page** (the restore frame, a plain mirror copy,
  reads 24.7-25.0 ms every run). Composing overlaps it whenever the compose takes less than
  the wire, so every effect except fade costs exactly one page of wire time.
- **With TE on, a frame lands on every second blanking edge (about 33 ms, so 30 fps).** A
  24.7 ms push misses the next edge by about 8 ms. Sending fewer rows, as the iris could,
  is the only way to reach 60.
- **Fade is the one compute-bound effect.** The per-pixel blend plus its lookups costs
  22-24 ms on average (36 ms at peak), so it runs at 23 fps. The 2026-10-10 blend price
  (185-232 ns/px) predicted this.
- **Scaling is cheap at these sizes.** The disc's nearest-neighbour gathers out of the PSRAM
  mirror peak at 15 ms, inside the wire time.
- **A preview read costs 168-180 ms from the card** (`read_ms`). One read per detent would
  stall the walk. The shell has to hold every walkable app's plane in PSRAM before the
  knob needs it (about 108 KB each).
- **Tearing has not been judged yet.** The push (24.7 ms) is slower than the panel's scan
  (16.7 ms). If it starts on the TE edge, the first scan after the edge reads only rows
  not yet written (the old frame, whole) and the second scan reads the new frame, whole.
  That predicts no tear, at the cost of one scan of latency. Only the owner's eye on the
  glass can confirm it.
- **Flash is not the limit on how many animations ship.** The app partition has 0x17fe50 B
  (43%) free, and each painter is a few hundred bytes of code with no assets.

## 49 — Ink spans instead of swept boxes: the bench — 2026-11-04

**Question (owner).** Work out which pixels a move really changes and recompute only
those. Does that pay on a dial with an animated background (Skeleton's gears) as well
as on a static one?

**What L4 already did.** For a GIF dial, the compositor (`gfx_commit`) restores marked
rows from the background canvas and repaints the layers over those rows only. Two kinds of
waste were left. A rotated hand is marked by its swept BOX, for both poses. Then every
pixel of that box is inverse-mapped and tested, and most land on transparent texels.

**The bench** (`GET /api/v1/debug/dial`, CONFIG_ORB_DEBUG_HTTP; `tools/bench/dial_spans.py`).
`spans=1` replaces the box with the layer's ink per screen row. Each 8-row strip of the
sprite's alpha plane is reduced to its ink extent once per sprite. At each pose that strip
is forward-mapped to a quad, and the quad is cut into one padded `[x0, x1]` per screen row.
The marks use these spans, and so does the paint of every rotated job (`orb_gfx.c`,
`gfx_spans_of`/`gfx_mark_spans`/`paint_spanned`). `spans=2` also paints the clipped-away
pixels and counts every blend there as an escape. Other knobs: `spin`/`rate` force a 30 fps
sweep of the minute hand and its shadow, `freeze` stops the GIF (a static plate on the
same compositor), and `glass=0` drops the glass job (an upper bound on folding the glass
into baked background frames). Off by default, and the shipped path is byte-identical with
every knob at 0.

**Correctness: 0 escapes** over every spans=2 and spans=1 commit measured: both sweep
directions, gears live and frozen, over 200 commits in all. The spans are conservative.
Building them costs 0.7-1.9 ms per commit, after two fixes: per-edge slopes instead of a
divide per row (the S3's FPU has no divide), and inline min/max instead of `fminf`/`fmaxf`
calls, which had cost 37 ms and then 12 ms.

**Measured, Gold (orb-B), Skeleton, 6 s per arm (commits per second; ms per commit):**

| arm | box fps | spans fps | hook box → spans | rotated px walked box → spans |
|---|---|---|---|---|
| gears, shipped beat (4 fps tempo) | 4.00 | 4.00 | 116 → 87 ms | 120k → 25k |
| gears, 30 fps sweep | 6.17 | **9.50** | 119 → 60 ms | 78k → 23k |
| gears, sweep, no glass | 8.17 | 12.50 | 79 → 40 ms | 65k → 22k |
| frozen, 30 fps sweep | 8.33 | **14.17** | 87 → 37 ms | 41k → 20k |
| frozen, sweep, no glass | 9.17 | 14.67 | 76 → 32 ms | 38k → 19k |

- **Skeleton's 4 fps is its own tempo, not a ceiling.** The gear bank's frames are
  `delay 250`. At that beat, spans cut the commit by 25% (116 → 87 ms) with the frame
  rate unchanged.
- **With gears plus a sweeping hand, spans are worth +54% (6.2 → 9.5 fps). On a static
  plate they are worth +70% (8.3 → 14.2 fps).** Restored pixels fall with the marks
  (gears 80k → 47k, frozen 46k → 13k), so the glass re-blend over them falls too.
- **The gears set a floor that spans cannot touch.** Each GIF frame restores its changed
  rects (~88k px here) and re-blends the full-coverage glass over them (~33 ms). Dropping
  the glass is worth 9.5 → 12.5 fps under the sweep. Folding the glass into the baked
  gear frames could reach that bound only where no hand overlaps.
- **Shadows are now the largest line item:** 19-27 ms per commit for ~8k blends, because
  they sample bilinear (EF_SMOOTH). Next bench: nearest sampling for shadows, which
  are blurred by design.

### 49.1 — Nearest shadows, and a fast hand over slow gears — 2026-11-04

The owner keeps the glass (ruling, 2026-11-04): the `glass=0` arm stays a measurement only.
Both runs below have spans on (`tools/bench/dial_spans.py --matrix shadow|multirate`).

**Shadows sampled nearest instead of bilinear** (`shadow=nearest`, role 3 jobs only):

| arm | fps baked → nearest | shadow ms/commit | dearest commit |
|---|---|---|---|
| gears, 30 fps minute sweep | 9.67 → 12.17 | 22.7 → 8.0 | 95 → 79 ms |
| frozen, 30 fps minute sweep | 13.33 → 16.83 | 20.0 → 6.8 | 48 → 27 ms |

How the nearest shadow looks has not been judged yet. That is the owner's call, on the glass.

**Different parts of the dial at different rates already work.** The compositor redraws
only what a tick marked, so the gear bank keeps its own `delay 250` while the beat runs
faster. `sweep=1` makes Skeleton's seconds row (and its shadow) sweep truly between the
app's steps, at the fraction of the wall second. The gears stay live. Per 8 s:

| arm | fps | commits <10 / 40-60 / 60-90 / ≥90 ms | tick gaps ≤1.25x / 2-3x / >3x period |
|---|---|---|---|
| seconds sweep, beat 8 | 8.00 | 32 / 0 / 24 / 8 | 64 / 0 / 0 |
| seconds sweep, beat 15 | 15.00 | 83 / 5 / 26 / 5 | 90 / 24 / 0 |
| seconds sweep, beat 30 | 16.25 | 94 / 4 / 27 / 5 | 86 / 4 / 32 |
| seconds sweep, beat 15, nearest | 14.88 | 83 / 4 / 32 / 0 | 86 / 5 / 0 |
| seconds sweep, beat 30, nearest | 18.50 | 111 / 5 / 31 / 0 | 99 / 2 / 32 |

- **A tick that only moves the seconds hand costs under 10 ms** of compositing. **A gear
  frame costs 60-95 ms** (its changed rects, plus the glass re-blended over them, plus the
  hands and shadows under them).
- **Beat 8 is clean.** All 64 ticks landed within 1.25x of their period, because a gear
  frame (≤95 ms) fits inside one 125 ms beat. A sweep at 8 fps over 4 fps gears holds
  today with spans on.
- **Above 8, every gear frame is a hitch in the sweep.** The tick after a gear frame
  arrives 2-3x late (beat 15) or more than 3x late (beat 30), four times a second.
  Removing that hitch means making a gear frame cheaper (nearest shadows took the dearest
  from 91-95 to 76-78 ms), or spreading one gear frame's rects over several beats.
- **An escapement faster than the gear train** needs its own animated row. Skeleton's
  escapement is painted into the gear bank, which has one tempo. The element model
  carries exactly one animated row with its own frame bank and frame time: the
  carriage/tourbillon slot (`car_row`, `delay_ms`). An escapement split out into that
  slot would cost a tick about its own rect plus the glass over it. That is estimated
  from the under-10 ms hand-only ticks, not measured: no Skeleton bake carries the split.

**Clock note for §48-§49.1.** Every figure in §48-§49.1 was measured at the shipped
40 MHz QSPI clock (`LCD_SPI_CLOCK_HZ`, board_config.h:87). The gorb-os clone is bench-testing
80 MHz (owner, 2026-11-04), alongside a fix for two apps lowering each other's minimum
frame rate. At 80 MHz, the wire-bound §48 figures (24.7 ms per page) and the dial's
dma/te share have to be re-measured. The compositing figures in §49 are CPU time, so the
clock change does not move them.

### 49.2 — 80 MHz, and what can run faster than the gears — 2026-11-04

**Ported from the gorb-os clone** (owner's instruction, same base 045e662, applied as a
patch over the §48-49 bench):
- `LCD_SPI_CLOCK_HZ` set to 80 MHz (still marked BENCH TEST; `board_config.h` records that
  80 MHz once sheared and smeared green, so the glass has to be watched).
- The frame-rate fix: `stage_run` re-seeds the rung for every dial, not only GIF ones, so
  one app no longer leaves another on its demoted rung.
- The guest-call fix: `xstack_run` switches to the wasm stack without the 64 KB 0xa5 refill
  on every call.
- That clone's report instrumentation: the wire and scan witness, the loop and guest
  splits, and render billing that no longer counts the idle between frames.

The transition bench now waits out the ring loan from its preview read (one untimed mirror
frame) before its clock starts.

**Transitions at 80 MHz** (350 ms runs): a mirror copy frame takes 13.9 ms, down from 24.7.
With TE on, slide, iris, drum and disc hold **56-58 fps** (they were 29), with frames at
about 17.3 ms. Fade holds 31 fps (compose 20-38 ms). With TE off: slide 72, iris 72, drum
68, disc 69, fade 38. The clock's own wire witness reads a worst write of 10.4-11.1 ms
against a 16.95 ms scan, with 0 frames over-scanned.

**Speed matrix** (`--matrix speed`, spans on, 8 s per arm; *gears* = GIF frames applied/s,
*frames* = commits/s; late = ticks arriving more than 1.5x their period late):

| arm | baked shadows | nearest shadows |
|---|---|---|
| gears 4 (shipped) | 4.00 / 4.00, gear frame 88-94 ms | 4.00 / 4.00, gear frame 72-78 ms |
| gears asked 8 | 7.50 | **8.00, 0 late of 64** |
| gears asked 12 | 7.88 | 8.88 |
| gears asked 16 | 7.75 | 9.00 |
| gears 4 + seconds sweep @8 | 8.00, 0 late | 8.00, 0 late |
| gears 4 + seconds sweep @15 | 15.13, 32 late (24 at 1.5-2x, 8 at 2-3x) | **15.13, 32 late, all 1.5-2x** |
| gears 4 + seconds sweep @30 | 18.75 | 21.00, 32 more than 3x late |
| gears 4 + escapement proxy @15 | 11.63 | **14.88, 32 late, all 1.5-2x** |
| gears 4 + escapement proxy @30 | 12.75 | 14.88 |
| gears 8 + sweep + escapement @16 | 7.63 | 9.00 (gears 8.00) |

- **The gear frame governs everything: ~72 ms with nearest shadows, ~88 ms baked.** 80 MHz
  took its dma share from ~16 to ~9.5 ms. The rest is compositing (restoring the GIF rects,
  the glass over them, the hands and shadows under them), and the clock does not change
  that. In round numbers the second budgets as gear fps x 72 ms + other ticks x their cost.
- **Gears can go to 8 fps cleanly with nearest shadows** (64 of 64 ticks on time). Asking
  more saturates the task at about 9.
- **Hands and an escapement can go faster than 4 fps gears.** A tick that moves only the
  seconds hand costs under 10 ms. The escapement proxy (the hour hand and its shadow, 40x181
  and 58x199, rocking +-10 degrees at 2.5 Hz) costs 10-20 ms nearest and 20-40 ms baked. Both
  hold about 15 fps over 4 fps gears. The only cost is a 1.5-2x late tick after each gear
  frame: four small stutters a second.
- **8 fps gears plus anything else is saturated** (gear frames alone take ~580 ms/s).
- **What would let the gears go faster** (not benched yet): a cheaper glass blend over the
  gear rects (static, sequential rows, ~30 ms of each gear frame; the S3's PIE SIMD fits it),
  and smaller gear deltas from the bake.

### 49.3 — Transitions shelved until the render work lands — 2026-11-04

**Owner ruling, 2026-11-04.** The shell-transition feature (§48: the menu off the walk, a
long-press to open it, animated previews between apps) is **shelved** until the dial
render improvements are worked out and in. Its bench (`/api/v1/debug/fx`) and its figures
(56-58 fps at 80 MHz, §49.2) stand as the starting point when it resumes. Next: bench every
clock template the editor ships (some have prominent gears, some have almost none), baked
here from the templates, and use the results to choose the render settings and the
editor's fps estimation maths.

### 49.4 — Every template, measured — 2026-11-05

`tools/bench/bake_presets.py` bakes all 18 editor PRESETS through the real `exportTheme3`
in headless Chrome. `tools/bench/theme_matrix.py` stores each one on Gold (80 MHz) and runs
five arms, recording estimate3's inputs beside each. Raw figures are kept in the bench
JSON. Per commit, hook = compositing ms; capacity = commits/s at a forced 30 fps beat with
the seconds sweeping truly.

| template | kind | hook box → spans+nearest (shipped beat) | capacity box → spans+nearest | estimate3 flush vs measured box (hook+dma+te) |
|---|---|---|---|---|
| station | still | 95 → 24 | 9.3 → 18.5 | 129 vs 107 |
| aviator | still | 70 → 24 | 11.4 → 18.6 | 125 vs 81 |
| luna | still | 76 → 20 | 11.6 → 19.4 | 101 vs 86 |
| neon | still | 87 → 19 | 12.1 → 19.9 | 93 vs 99 |
| phase | still | 65 → 21 | 13.1 → 19.8 | 96 vs 77 |
| perpetual | still | 104 → 29 | 9.8 → 18.5 | 122 vs 118 |
| speedster | still, drums | 47 → 26 | 16.6 → 19.3 | 113 vs 59 |
| flux | still, 1 bps | 6 → 5 | (1 bps beat) | 42 vs 14 |
| sector | 15 fps plate bank | 89 → 22 | 8.5 → 18.6 | 103 vs 105 |
| diver | 15 fps plate bank | 99 → 24 | 8.3 → 19.0 | 105 vs 115 |
| skeleton | gears, 4 fps bank | 118 → 71 | 13.5 → 20.9 | 115 vs 138 |
| calendar | open heart, 4 fps bank | 109 → 29 | 8.6 → 19.4 | 115 vs 124 |
| modern | escapement window, 12 fps bank | 103 → 39 | 8.1 → 15.0 | 122 vs 120 |
| regulator | open seconds, 8 fps bank | 65 → 47 | 10.1 → 17.5 | 87 vs 87 |
| opentour | tourbillon | 136 → 84 | 6.4 → 8.6 | 162 vs 155 |
| kitetour | kite carriage | 196 → 119 | 4.1 → 5.4 | 186 vs 211 |
| orbital | arrow carriage | 191 → 180 | 4.4 → 4.5 | 219 vs 209 |
| orbit | three rings, whole page | 272 → 234 | 3.3 → 3.9 | 318 vs 298 |

- **Still dials (and the plate-bank dials) fall 3-4x per commit** and reach ~19 fps of
  capacity. Their cost is now mostly the fixed dma+te and the movers' spans.
- **Gear dials:** the gear frame is the floor (Skeleton 71 ms, regulator 47, modern 39 at
  12 fps). Capacity with the seconds sweeping is 15-21 fps, carried by the cheap hand-only
  ticks between gear frames.
- **Carriage and ring dials are the worst case.** orbit restores the whole page
  (217k px) every commit: 190-270 ms, so about 4 fps flat out. orbital (160-194 ms) is not
  helped by spans: its restored area rose 136k → 163k, an anomaly still to explain, since
  carriage rows chord-mark and should not be touched by the span marks. kitetour and
  opentour drop 30-40%.
- **estimate3 tracks today's box path within about ±20%** (largest misses: aviator,
  speedster and flux overpriced) and knows nothing of spans or nearest shadows. It has to
  be refit on the spans+nearest figures above, at whichever QSPI clock ships. **80 MHz is
  outside the CO5300's QSPI spec** (write cycle ≥20 ns, so 50 MHz max), so the refit should
  wait on that decision.

### 49.5 — 50 MHz is not a rate this SPI can run; 80 stays — 2026-11-05

Synced to origin/main `c722ad0` (0b80582 keeps 80 MHz on purpose: at 40 a tall dirty region
falls behind the scan-out and a sweep tears; it also lets a demoted rung probe back up and
raises the animated ceiling to 20). The §48-49 bench rides on top, uncommitted.

A 50 MHz build (`LCD_SPI_CLOCK_HZ` 50e6, the CO5300's documented write limit) measured
exactly the 40 MHz figures. The full-page copy frame took 24.8 ms (24.7 at 40). The
transitions ran 29-30 fps with TE (40 without). The tear witness on Skeleton read a worst
write of 18.2 ms against a 16.9 ms scan, 1 frame in 4 over-scanned, and 48 of 69 tiles landing
behind the scan by up to 4.4 ms. The S3's GPSPI clock is its 80 MHz source divided by a
whole number, so a 50 MHz ask runs at 40 and the real choices are 80, 40, 26.7 and so on.
The dial's compositing does not move with the clock (Skeleton's gear frame is 71 ms at both).
Only dma and the hand-only ticks feel it: sweep @30 capacity 19.75 at 40 against 21.0 at 80.

**Decision: 80 MHz stays.** It is above the datasheet's 20 ns write cycle, but it is the
only rate that keeps a full-height write ahead of the scan (10.4 ms against 16.9 ms, 0
over-scans, tile lag ≤0.26 ms). The shear and green-edge faults once blamed on the clock
were fixed in 26a7c8c. Gold is back on 80. The risk outside spec is the bench's to watch: a
long soak per board, temperature included.

### 49.7 — The 60 Hz grid: paced presentation, measured — 2026-11-05

The panel scans every 16.94 ms (59 Hz), and a frame stays up a whole number of scans. A
rate that divides 60 (1 2 3 4 5 6 10 12 15 20) holds every frame alike; 8 cannot (7.5
scans). `pace` (tenths of a scan) presents each frame exactly k scans after the last
(`present_wait`, display.c). `gif_every` lands a gear frame on every Nth frame. The
presentation log reports holds in scans (`tools/bench/grid_matrix.py`; spans, nearest
shadows, seconds sweeping).

- **8 fps:** the shipped next-edge present at a forced 8 wobbles by ±13 ms (calendar, modern),
  ±19 (regulator), ±35 (opentour) and ±77 (skeleton: gear frames bunch two ticks
  together). Paced at 7.5 it is 7/8 alternating on every template, ±8.5 ms, with gear
  frames exactly 15 scans apart. **Paced 7/8 is the 8 fps to ship.**
- **Clean (every frame on its count, ±0 ms):** calendar and modern at 4-on-12, 6-on-12 and
  3-on-15; regulator at 4-on-12 and 6-on-12; skeleton and opentour only at 3-on-6 and
  4-on-4. At 20 fps calendar and modern hold 3 scans on ~80% of frames; the rest hold 4,
  on gear frames.
- **The misses are gear frames that do not fit the frame period** (skeleton ~76 ms against
  85 at 12; regulator 55 against 51 at 20). Carriage dials pay their carriage on every
  tick, so they top out at 6 fps.

### 49.8 — Pre-paint, first cut — 2026-11-05

`prep=1`: PF (every slow job over the background, glass included) and PB (the jobs below
the fast seconds pair) stand in for the canvas. A tick copies PF and repaints live only
inside the fast spans. A gear frame's rows are built ahead, from its rects, in the slack
the paced present waits out, then swapped in when it lands. `prep=2` also composites every
row the shipped way and counts differences: **0 mismatched pixels in ~10 M checked**
(skeleton, opentour).

Skeleton: 5-on-15 went from 12.6 to 13.5 fps (holds 102x4 against 66x4 + 32x6), and
4-on-20 from 16.4 to 17.1 fps (107x3). Two limits remain:
1. **About once a second a slow job's key changes** and its whole box is rebuilt
   synchronously (~200 ms), giving the rare 10-12 scan holds. Next: rebuild only the old
   and new spans, and build ahead there too.
2. **Pre-paint does not pay for opentour** (a carriage every tick, no slack) **or for
   10-on-20** (a gear frame every second tick). It should be enabled per theme, only
   where a bank exists and the slow layers really are slow, and never for flights
   (moving planes are slow jobs that change on every poll).

### 49.9 — Pre-paint without stalls: a slow move goes stale, not synchronous — 2026-11-05

The once-a-second hitch in §49.8 was the minute hand and its shadow re-posing (the 0.2°
gate, about every 2 s on Skeleton). Each move rebuilt both of their whole boxes on the spot.
Now a slow job's move marks its old and new spans **stale**. A stale row segment is
composited the shipped way (canvas + every job) until the present's slack rebuilds it,
ahead of any gear build. Rows of a gear frame built ahead before the move stay stale after
the swap.

Skeleton, spans + nearest shadows, seconds sweeping, 12 s per arm:

| grid | without pre-paint | pre-paint |
|---|---|---|
| 4 on 12 | 10.9 fps, 86x5 37x6 7x7 | **11.75 fps, 139x5 1x7, ±2.9 ms**; gears every 15 scans 45/46 |
| 5 on 15 | 12.5 fps, 100x4 43x6 | **14.25 fps, 161x4** 3x5 1x6 5x7 |
| 4 on 20 | 16.1 fps, 154x3 31x6 | **18.2 fps, 173x3** 37x4 |

0 mismatched pixels in 11 M checked (`prep=2`). About 14 slow moves per arm, none of them
a stall now. At 20 fps about one frame in six still holds 4 scans: the gear tick lands one
scan late. That is the next thing to look at.

### 49.10 — The calculator: estimate4 — 2026-11-05

`GorbBake.estimate4(section)` (baker@1, beside estimate3) prices a clock bake on the ink-span
compositor and the 60 Hz grid from the bytes alone. Each AUX row's alpha is reduced to
8-row strip extents and forward-mapped to its spans at a pose (orb_gfx.c's geometry). A tick
restores the movers' old∪new spans plus the landing bank rect, and every turning row walks
its spans there. Then:

    tick_ms = 0.734 restored_kpx + 0.323 walk_kpx + 0.676 restored_kpx (carriage) + 12.15

These constants were fitted on the estimator's own figures over 18 templates x 2 arms at 80
MHz (median error 9%, p90 20%; `tools/bench/estimate_spans.js` is the bench twin). A rate H
fits when its tick cost + 19 ms ≤ (60/H) scans x 16.94 ms (the margin is bracketed
16.8-21.0 by 32 grid runs). Gears ride their bank's own tempo on the grid (14.93 → 15;
8 → 7.5 paced) and must land on every Nth frame. A gear tick that does not fit is
pre-painted when the hand ticks' slack covers its build and the swap fits; carriage dials
are never pre-painted. Output: the plan at the theme's own ask, the fastest that fits, every
grid option with its reason, and a sentence ("est 4 fps on the 60 Hz grid (15 scans a frame,
gears 4 fps; …); a sweep could run 20 (pre-painted)").

Against the bench: Skeleton 4-on-12 and 4-on-20 fit pre-painted (measured 140/140 and
224/229); calendar 4-on-20 fits pre-painted (measured 227x3 6x4); modern holds 12 with its
12 fps gears (measured clean); regulator holds paced 7.5; the carriage dials stay at 4.
`runtime/_selftest/headless-estimate4.test.js` pins Skeleton to the bench, 14 checks, each
constant with a mutant that breaks its pin.

### 49.11 — Pre-paint lands in place — 2026-11-05

The pre-painted gear tick used to copy the built-ahead rect rows from the back planes into
the front planes (~88k px x 2 planes on Skeleton), and that copy sat on the tick. Now the
landing tick reads those rows straight from the back planes (`s_bk0/s_bk1`, `pp_row_src`),
and the copy runs in the slack before any stale rebuild or the next build-ahead. Skeleton:
**4 on 20 at 19.2 fps, 224x3 3x5 2x7**, gears exactly 15 scans apart 40 of 45; **4 on 12
140x5, ±0.0 ms**, the dearest tick 46 ms. Still 0 mismatched pixels in 11 M checked.
estimate4's swap constant follows: 0.1 us per rect px.

### 49.12 — The gear policy — 2026-11-05

**Owner, 2026-11-05:** with a stepping seconds hand, run the gears as fast as they fit: 8 fps
(7.5) under 1/8-second hands, 12 under 1/4 or slower. With a sweep, the gears stay at 4
and the sweep takes the fastest of 4 on 20, 5 on 15 or 4 on 12 that fits.

A beat and a gear frame each land evenly only on a frame rate they divide. So 1/2 and 1/4
hands cannot carry 8 fps gears (that needs a 15 fps frame grid, which 2 and 4 do not divide);
1/1 can (7.5 on 15). The candidates, in order:
1/8: 7.5/7.5, 3.75 on 7.5. 1/4, 1/2: 12/12, 6/12, 4/12, 4/4.
1/1: 12/12, 7.5 on 15, 6/12, 4/12, 4/4. sweep: 4/20, 5/15, 4/12, 4/4.
`estimate4(sec, {hands: 8|4|2|1|'sweep'})` answers `policy` (every candidate with its
reason) and `policy_pick`. A stepping hand is priced only on its beat's frames.

| template | 1/8 | 1/4, 1/2, 1/1 | sweep |
|---|---|---|---|
| skeleton | 7.5/7.5 | 4 on 12, pre-painted (12/12: a 79 ms gear frame on every frame does not fit 84.7) | 4 on 20, pre-painted |
| calendar | 7.5/7.5 | 12/12 | 4 on 20, pre-painted |
| modern | 7.5/7.5 | 12/12 | 5 on 15 |
| regulator | 7.5/7.5 | 12/12 | 4 on 20, pre-painted |
| opentour | 7.5/7.5 | 4/4 | 4/4 |
| kitetour, orbital | none (the carriage costs 130-165 ms a frame) | 4/4 | 4/4 |

**Two caveats.**
1. These price today's bank rects. A bank baked at a higher tempo changes less per frame, so
   its rects and its gear ticks shrink. The figures are conservative until the re-bake.
2. **More gear frames need art the slot has, and the bake's budget rule does not see it.**
   Skeleton uses 5.1 of the 8 MB slot. A delta frame stores ~172 KB, so 16 frames (8 fps)
   add ~1.4 MB and 24 frames (12 fps) add ~2.8 MB, which just fits. But `splitPolicy3` prices
   every bank frame as a full 434 KB keyframe. That is why calendar's 16 frames were
   thinned to 8, and it would thin a 12 fps Skeleton too. It has to price the deltas.

### 49.13 — The general estimator, and fps x cutout as the one currency — 2026-11-05

**Owner, 2026-11-05:** the maths has to hold for any size of visible gear train and any hands
on the dial, several seconds hands included, ticking or sweeping in one mix. A bank holds
**one second**: 8 frames for 8 fps (no doubling to 16), 12 for 12, 15 for 15, 20 for 20.
The faster cutouts are meant to be small, so a 20 fps small cutout bakes to about the size of
a 4 fps big one. That is the whole maths.

estimate4 now prices every row by its own cadence. Every frame: sweeping and stop-to-go
seconds, carriages, drums. On their beat's frames: ticking seconds. Shadows follow their
row; minute and hour rows are priced once as the occasional frame they cost; the bank rects
land on the gear frames. For a grid rate it walks one second of frames, prices each distinct
mix of movers once, and requires every beat and the gears to divide the rate.
**Storage** is the keyframe + G x cutout px x 2.06 B (the measured delta cost) against the
slot left by everything else. So **fps x cutout area is the currency**: the slot pays it in
bytes, the compositor in time per second.

Skeleton's cutout is 86 kpx: a one-second bank needs 1.1 / 1.7 / 2.4 / 3.0 / 3.8 MB at
4 / 8 / 12 / 15 / 20 fps against 4.7 MB free. Calendar's 13 kpx needs 0.9 MB even at 20.
The policy picks are unchanged by the general walk. The suite adds a ticking 1/4 hand
beside Skeleton's sweep (4 on 20 holds, 5 on 15 refused for the beat) and the byte cost:
19 checks.

### 49.14 — A loop is never under 8 frames; the balance keeps its pace — 2026-11-05

**Owner, 2026-11-05:** a full gear loop is always at least 8 frames. At 4 fps that is a
two-second loop, which keeps the movement's detail (fewer frames is too jerky). Every faster
tempo holds exactly one second: 8 at 8 (7.5 on the glass), 12 at 12, 15 at 15, 20 at 20.
The balance wheel's ticks have to be sped up at 4 fps so they still look right.

- **Banks** (`dial-renderer.js` BANKS): `{4: 8, 5: 8, 8: 8, 12: 12, 15: 15, 20: 20}`,
  `bankFrames = max(8, fps)`. The 8 fps bank went from 16 frames to 8. K = 7 teeth per loop
  stays coprime with every depth; `loopcheck.py`'s gear-teeth section passes at all five
  (the index tooth engages at 4, 8 and 12, where a tick steps past half a tooth).
- **The balance swings BEATS times a second, not per loop** (`balanceSwings`). The renderer
  is told the tempo (`tempo: this.F` beside `frames: this.B`, so 4 and 8 fps, both 8 frames,
  are different movements). A bank too shallow for the swing is capped at a tick-tock,
  phased onto the extremes so no frame lands the wheel dead centre. At 4 fps, one swing a
  second is two per loop and four a second is a tick-tock. `_selftest/headless-balance.test.js`,
  16 checks, including the mutant (no phase: the tick-tock freezes at centre).
- **The composer's gear tempo follows the policy (§49.12):** sweep → 4, 8 ticks/s → 8,
  1/2/4/12 ticks/s → 12, then down the ladder the measured rows allow. `loopcheck.py`'s
  mirror follows it; its sweep cases now pin 4, and its ladder cases moved to a ticking hand.
  Only the two date/moon seal cases that already fail on HEAD remain.
- **estimate4:** a bank is the keyframe + max(8, G) rect deltas. A bank over the device's 16
  frames (CLK_BG_MAX) is refused by name, so a 20 fps bank waits on that cap.
- **Re-baked:** calendar now 8 frames at 8 fps (was 8 of 16 thinned to 4); regulator 8 at 8
  (was 16 at 8); skeleton and the carriage dials 8 at 4 (two seconds); modern, sector and
  diver keep their 12 and 15 fps one-second banks.

Still open on the bake side: `splitPolicy3` prices every bank frame as a full keyframe
(434 KB), not the ~2 B/px delta it stores. The editor's status line still shows estimate3.

**Correction (§49.15):** the editor suites and the re-bakes above ran on a stale
`_selftest/component.js` (the HEAD extract), not the edited composer — the node suites and
`bank3-drive.html` read the extract, and it was never regenerated. The composer's §49.14 tempo
rule therefore first reached a bake in §49.15. The renderer, baker and loopcheck results stand.

### 49.15 — Plans, not a policy table: fps x cutout, the Favour, and the glass — 2026-11-05

**Owner, 2026-11-05:** a small cutout must be able to run its gears faster than 8 — the
§49.12 table capped them at 12 (4 to 5 under a sweep). And when two plans both fit (6/12,
4/20, 5/15), the user chooses. Then: smoothing is a must (every seconds row, disc and ring
included; the seconds shadow on its own *Smooth seconds shadow* switch, hour and minute
always smoothed), and no RAM-hungry tricks — internal RAM is tight and more apps are coming.

- **The search** (`estimate4`): every gear rate on GEARS4 `[20, 15, 12, 10, 7.5, 6, 5, 4]` on
  every hand grid it lands on, against the frame time, the slot, the plate bank cap (20) and
  the carriage cap (16). What fits is cut to its frontier — no plan beaten on both hands and
  gears. A sweep may not go under 4; a beat with no gears may rest on its own beat (Orbit's
  tick is a 1 fps grid). A ticking dial's one plan is the fastest gears on the slowest grid
  that carries them.
- **Favour** (`picks`, `pickPlan4`): *sweep* — the fastest grid, then the fastest gears on it;
  *gears* — the fastest gears, then the grid; *balanced* — the largest smaller share of the
  frontier's best grid and best gears, ties to the evener plan.
- **The editor:** Hands → Second hand shows *Favour* and *Plan* (by favour, or an exact plan).
  The price is live (`livePlan4`): the plate's frames are walked as the export walks them,
  diffed into rects, and `estimate4` runs on a blank-plate bake with those rects (250 ms
  debounce). A plan counts only once verified on a bank drawn at its own tempo — chasing one
  estimate's pick flipped Sector 7.5/15 <-> 15/15 forever. The bake ships the settled plan.
- **The bank:** `CLK_BG_MAX` 16 → 20 (main and SDK `clk_types.h`, `bake_clock.py`,
  `BG3_FRAMES_MAX`). `splitPolicy3` prices a frame past the keyframe as its delta rect. The
  carriage is baked at the gears' tempo, so a plan moves both.

**The price.** A frame is its movers' spans (gapped: a ring keeps its hollow, two segments a
row, firmware and `estimate4` alike — fully smoothed Orbit ticks in 207 ms, was 618), shadow
twins posed at their parent's angle (they had been posed at 0° and never priced), the gear
frame on the bank's largest rect, the carriage repainting every frame:

    frame_ms = 0.744 restored_kpx + 0.507 walk_kpx + 1.277 smoothed_kpx
             + 0.548 restored_kpx (carriage) + 7.2

fitted by least squares on 31 direct plans held a minute each with the shadows as shipped,
rms 2.6 ms. A frame fits when **its price x 1.15 + 20 ms** is under its shortest period: the
jitter grows with the frame (a 140 ms carriage frame misses with 32 ms to spare, a 41 ms
frame holds with 27). A gear frame that does not fit is pre-painted when the frames between
leave **1.3x its build** past a 26 ms idle each, and its landing fits; a carriage is not
pre-painted. `tools/bench/plan_replay.js` re-judges any run offline under any constants.

**The glass (Gold, 80 MHz, `tools/bench/plan_matrix.py`, `BENCH_MS=60000`).** Held = 95% of
frames up exactly 60/H refreshes and the gears at 90% of G, for a full minute (the seconds
hand crosses the whole dial; 8 s windows read Station 80% one run and 100% the next). The
first 2-hour run measured every shadow nearest (`shadow=nearest`) while the hour and minute
twins ship smoothed, so it validated a cheaper dial than ships — Skeleton's 4/12 held 100%
there and 93.5% as shipped. Re-run with the bake's own flags, the frame terms refit (AA 0.665
→ 1.277: the 73-arm refit had been measured nearest too), and every new frontier plan held
in its own pass:

| | plans | result |
|---|---|---|
| frontier, direct | 0/15 luna, neon, phase, perpetual, speedster, wave · 0/12 station, aviator · 15/15 diver · 12/12 sector, calendar · 10/10 modern · 7.5/7.5 regulator · 6/6 skeleton · 5/5 opentour · 4/4 kitetour, orbital · 0/1 rink, orbit, flux | all held, 95.9–100% |
| frontier, pre-painted | 5/15 sector, calendar, regulator · 6/12, 4/20 regulator · 6/12 modern (the editor's bake, after the zone fix below) | all held, 95.1–100% |
| next up | 0/20 every sweep dial · 0/15 station · 15/15 calendar, sector · 12/12 modern, regulator · 7.5/15 regulator · 5/15 modern · 7.5/7.5 skeleton · 4/12, 4/20 skeleton · 10/20 regulator · 5/10 kitetour · 4/12 orbital | all missed, 0–94.4% |

Every plan the calculator offers held; every plan one step past it missed. Of 34 plans in the
shipped-shadow run it agrees on 30 and refuses four the glass held, none by much: Aviator 0/15
(95.5%), Calendar 7.5/15 (96.0%), Regulator 5/20 (96.6%, the build factor) and Regulator 10/10
(its largest-rect gear price); the 13-plan frontier pass agrees on all 13.

**Two seconds hands, and the pre-paint cut (firmware).** Modern's pre-painted plans priced to
fit and missed (4/12 82.2%, 6/12 83.1%). With its sub-dial seconds hidden (EF_HIDDEN, same
bytes otherwise) 4/12 held 99.9% and the mean frame fell 41.7 → 18.3 ms: an 8x65 hand costing
23 ms. Pre-paint keeps PB (every slow layer under the seconds) and PF (every slow layer), and
paints the seconds live over PB. The cut sat at the *lowest* fast job anywhere, and Modern's
sub-dial seconds paints at order 2, under the hour (3) and minute (4) — so PB lost both hands
and their smoothed shadows over the whole dial, and every frame repainted them live wherever
the centre seconds crossed. Now (`orb_gfx.c`): each fast job has a zone (the disc its ink
sweeps: pivot + farthest corner + 3 px), the planes cut at the lowest fast job whose zone
covers the pixel, and each fast span paints on its own instead of one union per row. Exact
on the glass (pre-paint's check mode: 0 mismatched px of 1.5–2.7 M on Modern, Regulator,
Calendar, Sector); Modern 4/12 95.7 → 97.3%, 6/12 96.4%, mean frame 23.6 ms. The zone tables
sit in PSRAM (`EXT_RAM_BSS_ATTR`, ~1.9 KB kept out of internal RAM). No other pre-painted plan
moved off its hold.

**The plan plays (OS v1.2.9).** Until now the device played every theme on the rung ladder
`{12, 8, 4, 2, 1}`; the plans were what the bench's paced grid held. The scheduler now reads
the theme's own plan — the gear rate G from the bank's frame time (8 is 7.5) and the hand grid
H from the sweeping seconds row's rate — and where both land on the 60 Hz grid paces the beat
to H, lands a gear frame every H/G beats, and pre-paints when that is 2 or more and no
carriage turns. Only while the dial is on the glass: the menu, Flights and transitions are
not paced. Ink spans are the default compositor; the bench's reset returns to the theme's
plan. The baker had dropped the plan on the way: a seconds hand whose design names "sweep"
took that cadence with no rate, so the device fell back to the plate's tempo and Skeleton's
4/12 shipped as 4/4 — a sweeping seconds row that names no rate now carries the priced beat
(`secBeat`). Unaided on Gold: the shelf Skeleton plays 6/6 (176 of 176 frames on time), the
editor's Modern 6/12 pre-painted (95.7%). The clock (v1.2.24) needs v1.2.9: `os_min` rides
the editor region's new `orb-app.js` stamp, which the hub's install gate reads. A theme with a
17–20 frame bank is refused by older firmware.

**Shipped.** The shelf Skeleton is re-baked on the final calculator: one plan, 6/6 (gears and
hands at 6; its 4/12 sweep holds 93.5–94.4% as shipped, under the line). Rink (three ring
sub-dials, victory green, forged carbon outside and woven inside) ticks 1/s with every ring
smoothed and joins the presets for iteration. Background apps cost ~5 ms a second (Flights'
longest call 0.5 ms).

## 50 — The editor's parts: free hands, one kind of pane, names — 2026-11-06

**Owner, 2026-11-05/06.** A hand or a wheel can stand anywhere. A sub-dial is a drawn face (its
texture, and the masking and layering of what lies under it); it is never the bound of an
element. A part may be aligned to a sub-dial, which lends it that centre and that layer, and
nothing more. How a sub-dial's hand ships (one turning plate or a frame per value) is the
engine's call, not the author's. The elements are uniform: one kind of pane, one tree. Every part
has a default name that is editable. Readings stay visible; explanations ride the hover. Timing
lives in one place. Sections fold, all but the last used. The hand-style previews survive.

- **Free hands.** A hand has its own angle and distance about the centre it is aligned to
  (the dial's, or a sub-dial's), exactly as a wheel is placed; its zero, direction, path and look
  are its own (`watch-engine.js` buildHands). Every path is every hand's: rotate, retrograde
  (sweeps an arc and flies back), slide (along a straight track at any angle), turning disc.
  `slide-x`/`slide-y` became the slide at 0 and 90. A design from before (`hv` < 2) is migrated
  once in `canonDesign` (`freeHands`, through `faceFit`): each hand on a sub-dial takes the
  face's tilt into its zero, its print direction, its fan as a retrograde path or its slot as a
  slide path and place, and its `hstyle`/`hfinish`; the face keeps its form as print. All 57
  hands of the 20 presets pose identically to the old engine at three times of day (arbour,
  angle, sprite). A hand added on a face starts fitted to it, and *Fit to the face* refits it:
  copies the hand then owns. A plain drag moves a hand; Alt-drag moves an uploaded hand's pivot.
  The bake seats only the three centred, clockwise, unslid main hands; every other hand is a
  pointer row pivoting about its own place.
- **The drive.** The sub-dial's *Drive* (plates/pointer) is gone; `pointerDefault3` decides,
  and an old `carrier` is ignored.
- **One pane.** A hand's inspector is the kit's rows (`studio@1` Fields), sections *Reading,
  Placement, Motion, Look, Artwork*; the hand-written template is gone. The kit gained a canvas
  row (the pivot thumbnail), readings (`Rd`), folding section heads, a value column only where
  a slider needs none, pills that wrap, and a dropdown past three choices.
- **Hand set and Timing.** The Dial step's tabs are *Dial, Hand set, Timing*. The Hand set
  holds the style previews, the look defaults and the drop shadow; Timing holds the seconds
  beat, Favour and Plan, each seconds hand's rhythm, the balance beats and the frame-rate
  reading (moved off Movement). A sub-dial's *Hands on it* is gone.
- **Names.** `stack.js partName`: the author's name, else a default unique on the dial (the
  centre's hands counted first). Every picker, the Layers tree and the inspector title use it;
  the `#n` numbers are gone.

### 50.1 — Scales are the hands', sizes are px, indicators are styles — 2026-11-06

**Owner, 2026-11-06.** The readings belong to the hands, not the dials. Every hand draws its own
scale, at its own distance, in its own style and font, or draws none, so scales stack. The
dial's chapter ring and numerals move onto the hand that reads them, and so does a sub-dial's
printed scale. The dial and a sub-dial are plain sheets. A hand's alignment sets only where its
zero and distances are counted from. Every hand is sized in px. A dot, jewel, star or flare is a
hand style; its length is how far from the arbour it sits.

Two further rulings followed. First, style and units are separate: the hand supplies the units
and the old prints supply the look. There is one list of looks, sized from the hand. There is
no Runs or Turn control, and no dial typeface. Second, a breaking change is fine and no decoder
is kept for older designs. The new renders must still look like the originals.

- **The scale** (`hand.scale`). It names one `style` from one list (`SCALE_STYLES`):
  - the twelve chapter prints: Roman, Breguet arabic, Regulator, Modern sans, Railway, Sector,
    Applied batons, Minimal batons, Station bars, Pilot, Lume plots, Bracket track;
  - the seven sub-dial displays: Classic, Fine railway, Dots, Fine ticks, Bold figures,
    Figures only, Quadrant;
  - the calendar ring.

  Its size comes from the hand's tip by default (`gap` px past it). With `at: 'fixed'` it uses a
  `radius` instead. The remaining fields are typeface (each named outright; unset means the
  look's own), colour, figure size, orientation and figures. A chapter look adds its finish, the
  12 and quarter faces, colours and sizes, and the plot rim. A display look adds its weight. The
  ring adds whether labels sit on or between the lines. The direction is the hand's.
- **Units from the hand.** Each look is the code that drew it before (`printMain`, `applied`,
  `printSub`/`subDisplay`, `printTrack`, `drawPerimeter`). Only the fixed counts were turned into
  the hand's units:
  - hour: twelve figures, sixty ticks;
  - minute or seconds: twelve figures of 5…60;
  - date: 31;
  - day: 7;
  - month: 12;
  - 24-hour: 24.

  The quarters, the half (Pilot's 6) and the Sector's minute ring follow from the count.

  `drawScales` draws each look in the hand's own frame: about its arbour, from its zero, mirrored
  when it runs anticlockwise.
  - A chapter look scales by radius/216.
  - A display look is drawn as a face of that radius.
  - The ring keeps its px ticks at that radius.

  On an arc (retrograde) or a slide, the look is drawn along the hand's own path, from its own
  start, span or travel. The top figure prints at the end (Speedster's 60). A chapter look there
  takes its nearest display (`TRACK_OF`).
- **Legibility.** A chapter drawn smaller than full size floors its figures at LEGIBLE_PX in the
  scaled frame. If floored figures would collide, it thins them to every k-th, as a small face
  always did. At full size nothing is held or thinned. The audit covers every look in every unit
  on every path: on the dial, on a 40 px face, on an arc and on a slide (567 cases).
- **Presets** are written in this form in source. The editor templates have no converter and
  older designs are not decoded. A pixel diff of every preset compared the dial, the sealed dial,
  each face, and every hand sprite and pose against the engine before the change. All are
  identical, the Speedster's fan scale and its 60 included.
- **The bake.** A face's measure and path are read from the first hand aligned to it, not from
  the face's own fields. A face with no hand is plate art, and a hand on an arc or a slot makes
  the face pointer-driven. Every preset's comp, plate-pointer and hand-pointer plan is the same as
  the committed engine's. The one exception is Flux's minute arc, whose pointer row now reads the
  minute instead of the seconds the face had named. An interim form (design version 3) had made
  every face plate art, which shipped Calendar's and Perpetual's dates, days and months as hand
  pointer rows (1.2 and 1.75 MB smaller). That form is gone, and those faces bake as banks again,
  as they did before 2026-11-06.
- **The editor.** A hand's pane has *Scale*: one Look list, then Size from (the hand's tip or a
  set radius) with its gap or radius in px, then the look's own rows. *Look* sets Length, Width
  and Cap in px, and the indicators are in its style list. The Dial tab keeps Direction (the way
  hands and their scales run unless a hand is set otherwise) and says how many scales the hands
  print. A sub-dial's pane is its face only: form, slot, rim, texture and colour. A new face comes
  with a seconds hand printing Classic, and a hand added on a face prints Classic just past its
  tip. A flare's or window's typeface defaults to "Default", because there is no dial typeface
  to follow.
- **The rate the editor quotes** (owner, 2026-11-06). Once a plan is priced, the badge and the
  labels quote that plan: the hands' rate, with the gears beside it ("15 fps · gears 5").
  Before, they quoted the bank tempo (the gears), and then `_devPace`'s crossed-plate model
  lowered it a second time. That model was fitted to two panel points in October, before ink
  spans, and it billed a crossing estimate4 already prices. Triple calendar read a yellow 4 fps
  even though its 15/5 pre-painted plan held on the glass. The model is now only a stand-in
  until the plan lands. The preview's timer and an export's fallback tick rate keep its number,
  so nothing shipped changes.

## 51 — The knob: no arming; one dial per app, centred on its home — 2026-11-06

**Owner, 2026-11-06.** Press to arm, turn, press again, turn again is clunky: a turn means
"next app" until a press, then "inside this app", and neither the hand nor the glass says
which. The armed mode goes. Every app's knob is the same three gestures:

- **Turn moves along the app's one dial**, from the first click, with nothing to arm. The
  dial is centred on the app's home view: one kind of thing lies clockwise, another
  anticlockwise, so what is wanted most is a few clicks either side of home, never at the
  far end of a line.
- **Press is the app's one action**, always the same one (a place, a range).
- **Hold leaves the app.** It opens one screen listing the apps first and the system pages
  below them; turn picks, press opens. This is the nicer carousel §48 was designing, and it
  keeps §48's ruling that the menu opens on a long-press.

Three rules make the dial quick at both ends:

1. **Home is sticky.** Slow clicks cross it like any other; a fast spin always stops on it,
   so one flick back from anywhere on the dial lands home.
2. **Acceleration.** A fast spin moves several steps per click; slow clicks stay one step.
   The OS does this in the input layer, so every app gets it. The thresholds are a bench
   question.
3. **Idle returns home**, after about 20 s, so a glance shows the home view.

Each end of a dial stops; it does not wrap, so an overshoot never jumps to the other side.

**The clock** has no dial of its own: a turn on the clock opens the app list, so the most
common move (from the clock to another app and back) stays a turn and a press. Inside any
other app a turn can never leave it by accident.

**Double press: no.** It would delay every single press by the time it waits for a second.

**Press-and-turn: yes** (owner, 2026-11-07, felt on Bronze). Turning while the knob is held
down is a third gesture that delays nothing; it is the radar's zoom. The rules are
radar-plan.md §2.10 (OS v1.2.18 built the knob half).

**Touch: never required** (owner undecided on enabling it). Everything works from the knob;
if touch comes, tap = press and tap-a-target (an aircraft) are the candidates, and swipes
are not.

**How the apps map** (the weather plan §2.4, now in orb-apps (private); flight-tracker-design.md "Knob"):

| app | anticlockwise of home | home | clockwise of home | press |
|---|---|---|---|---|
| Weather | the five days, tomorrow first | Now | the 24 hours, the next first, on the ring | next place, keeping the position |
| Flights | the aircraft, farthest first | the plain scope | the aircraft, nearest first, each with its card | next place (press-and-turn is the range, clockwise closer as radar's zoom, owner 2026-11-11) |

**Precondition: the hourly step is fast.** The owner finds one click on Weather's hourly ring
frustratingly slow today, and a design built on turning fails if a click is slow. A click
re-sets four labels (each recomposed in the theme's fonts) and the opacity of all twelve
rotated hour bars; twelve bars and the other rotated rows overflowed the 12-entry pose cache
that `e81a1ee` raised to 40, so v1.2.10 may already be quicker. Owed: time one click on the
bench orb on v1.2.10 and split it between the labels, the bars and the input path before the
dial is built.

**Owed, in order:** the click timing above; the input layer (no arming, hold opens the app
list, acceleration, sticky home, idle return), with the router suites moved off the armed
state; Weather and Flights on their dials; the app list screen, picking up §48's bench.

### 51.1 — Built and benched on Gold — 2026-11-06

**The slow click was the beat, not the drawing.** Weather's Scope bakes `beat step 1/s`
(nothing on it moves), and the stage ran at 1-2 fps while Weather showed. A click re-posed
the rows at once (`weather.input` 3-7 ms) but waited up to a second for the next frame to
paint them (flush 20-60 ms). `orb_sched_kick(ms)` now brings the tick forward and bursts
at the panel's ceiling for 300 ms after any knob event a staged app on the glass takes:
the tick runs 9-17 ms after the click (8 clicks, Gold, `v1.2.11+f8f0bcf-dirty`), so a
click reaches the glass in about 40-50 ms, and the stage is back to 1 fps when the turning
stops. One trap on the way: the router hands an armed app every 10 ms poll, event or not,
and a kick per empty poll ran Weather's stage at 100 ticks a second. `wasm_input` now calls
the guest only for a real detent or press.

**The pieces.**

- `orb_knob_dial()` (new import, OS v1.2.11): the app is armed whenever it shows, so every
  turn and press is its own from the first click; a hold still leaves.
- Acceleration (`main/knob/knob_accel.h`): a detent within 90 ms of the last in the same
  direction counts 2, within 45 ms 4; a reversal starts over. A dial app sees |delta| > 1
  only on a fast spin. The gaps are a first cut, still to be tuned by hand.
- `apps/sdk/orb_dial.h` (header-only, so an app without a dial pays nothing): the ends
  stop, a fast step that reaches or crosses home stops on it and the rest of that spin
  (detents under 250 ms apart, same direction) is swallowed, a pause or a reversal lets
  go, and 20 s idle returns home. `tools/host_dial_test.py`: 30 checks, 9 of 9 mutants.
- **The app list** is a menu page, OPEN: every app in walk order, then "settings", which
  opens the menu's top page as before. A hold anywhere opens it on the app it came from; a
  turn on a face with no dial (the clock, an app that still arms) opens it one row along,
  in the list's own direction (`knob_row_step`), so the turn that opens it moves the
  cursor the way the next turn will. The carousel walk and its peek are retired; the
  router reaches the list through the registry's new `switcher` hook, so it still names no
  view. The system pages are one row deeper than §51's sentence put them (under
  "settings"), which keeps the list short and the menu's rows where its suite pins them.
  On this knob clockwise moves a list up and the clock is the list's first row, so a
  clockwise turn on the clock opens the list on Clock and an anticlockwise one on Flights.
- **Weather v1.1.0**: Now at home; the hours clockwise, the cursor on the next hour first;
  the five days after today anticlockwise, tomorrow first (the fetch asks six days, today
  being Now's high and low); a press steps the place and keeps the position.
- **Flights v1.3.0**: the plain scope at home; the drawn aircraft clockwise nearest first
  and anticlockwise farthest first, each with its card; the dial stops at the aircraft the
  theme draws (planes then dots), so a card never describes one the glass does not show;
  a card whose aircraft leaves closes and the dial goes home; a press steps the range
  (wrapping) and the header names it for 2 s.

Seen on Gold's glass (`fbgrab.py --direct`): every step of both dials, the hold onto the
list, a press there opening settings, a turn on the clock, and a hold back out.

**Owed:** the acceleration's two gaps and the spin gap, by hand on the knob; whether the
clock should sit last in the list so a clockwise turn on it lands on the next app; the
list's look (a text page today; §48's previews are the obvious next step).

## 52 — Themes that fit: compressed sound, coverage fonts, disc plates — 2026-11-06

**Owner, 2026-11-06.** The 8 MB `assets` pool held the three shelf themes with nothing to
spare: Skeleton 5.07 MB, Scope 1.61, Modern 1.34 (7.99 MB). Almost everything was stored
raw. The owner ruled all three cuts in, breaking older themes allowed.

1. **Sound: blocked IMA ADPCM** (`main/audio/orb_adpcm.h`, a sound row's `src` 1). 256
   samples a block, each decoding from its own 4-byte header, so the mixer reaches any
   sample (an anchored loop's phase) by decoding one block into a per-voice cache. 132 B
   per 256 samples against PCM16's 512. The bakers store a clip compressed only when the
   round trip keeps 20 dB SNR (`ADPCM_MIN_SNR_DB`): Skeleton's chimes and strokes land
   near 33 dB and compress; its sharp tick, which 4-bit ADPCM smears for its first few
   samples (13 dB, and 15 at best with a look-ahead encoder and a per-block step search),
   stays PCM16. PCM16 (`src` 0) stays legal.
2. **Fonts: coverage alone, coloured live** (`orb_label.c`). A glyph is one byte a pixel;
   the font row's `vmin`/`vmax` carry its top and foot colours (RGB565), so a fill is flat
   or a vertical two-colour gradient. Fonts of one face and size share their glyph frames
   (`stage3.font` finds the match), so Modern's four tone fonts are two glyph sets. The
   only colour any editor put inside a glyph was Flights' two-colour accent gradient,
   which the live gradient reproduces. RGB565A8 glyphs stay legal; a font is one form.
3. **Plates: the panel's disc** (`main/art/orb_disc.h`). A still plate, or a delta bank's
   keyframe, keeps only the pixels whose centres lie within 234 px of the panel's centre,
   row spans derived from one integer rule by the bakers and the device alike (none
   stored): 343,736 B against 434,312. The device expands it once per bind into a square
   in PSRAM (424 KB), so every reader still addresses a square. Keyframe banks stay
   square past their first frame.
4. **The glass and the previews too** (owner, the same day: "I honestly never really liked
   the gold surrounding around them"). The masked glass overlay is its colour disc then
   its alpha disc, expanded at bind into a 651 KB RGB565A8 square (corners clear) that the
   LVGL layer and the L4 glass row both read. A preview is the disc of its own side (radius
   side/2 + 1), expanded in place by `orb_theme_preview_read`, so the dial's picker and
   `/api/v1/sd/preview` hand out the square they always did, now round with black corners;
   the hub's Go reader (`orbnet.discExpand`) does the same for library files, and its
   thumbnails are round. The picker no longer shows a square of bezel around the face.

**Measured** (the shelf re-baked, the same designs): Skeleton 3.35 MB, Scope 1.19, Modern
0.94, **5.48 MB together, 2.51 MB freed (31%)**. On Gold (`v1.2.12+38e2b34-dirty`): all
three render as before; Flights holds 21 fps on its 20 fps arm and Skeleton its 6; free
PSRAM 5.27 MB; at the 15:00 strike the engine started the tick loop (PCM16) and the
compressed chime and strokes, 3,433 mixer blocks without a snap.

**Suites:** `host_adpcm_test.py` (the device decoder, the schema and the baker held to the
same samples and bytes; the per-clip choice; 5 of 5 mutants), `host_disc_test.py` (spans,
bytes and expansion three ways, a 232 px preview expanded in place, the masked glass;
8 of 8), `host_label_test.py` (coverage fonts, flat and
gradient; 16 of 16), and `host_clock3_test.py` (a compressed chime, a short ADPCM plane, a
coverage font and its colour twin, two forms in one font, a disc plate and one a pixel
short).

**OS v1.2.12; clock v1.2.26, flights v1.3.1 and weather v1.1.1 name it as their floor.**
Seen on Gold: Skeleton's glass draws as before, and the Themes page shows each preview
round.

## 53 — Sixty-four rows a theme — 2026-11-06

**Owner, 2026-11-06.** Weather's themes use all 32 rows a theme could carry, and the
clock, animated icons and a particle overlay the owner wants all need rows. Raise it.

**What a row costs** (measured from the firmware's symbols and struct sizes). The tables
are sized by the ceiling, so an empty row costs what a used one does; a row that draws adds
an LVGL widget, a label plane if it is a label, and its paint time every frame.

| Where | Per row |
|---|---|
| internal RAM | the commit's paint job 100 B, pre-paint's key 44 B, the pose, frame and opacity slots and the drum/pick tables ~16 B |
| PSRAM | row state 120 B, the layer table 110 B, a label's text 202 B, the theme's row record 64 B |
| PSRAM, sized to a commit's jobs | the ink-span pose cache, 3.7 KB an entry |

Internal RAM is what this board runs short of (Gold had 19.9 KB free, 7.4 KB the largest
block; a past commit records 320 B of .bss crash-looping it), so the two big per-row
tables moved first: `s_lay_jc` (orb_sched.c) and `s_pp_key`/`s_pp_fast` (orb_gfx.c) are
`EXT_RAM_BSS_ATTR`. Then `CLK_ROW_MAX` 64 (both `clk_types.h`), `ORB_LAYER_MAX` and
`PP_JOBS` 64, the commit's span pointers sized by `PP_JOBS` (three literal 32s), the pose
cache 40 to 72 entries, and the schema and baker: `CLK_ROW_MAX` 64, `ELEM_MAX` 64 to 128
(the device's own table bound is 111).

**Measured on Gold** (Skeleton by `debug/dial`, 15 s; Flights by its per-second line, live
traffic):

| | internal free | Skeleton | Flights |
|---|---|---|---|
| before | 19.9 KB | 5.87 fps, 88 ms a commit | 20-21 fps |
| job tables in PSRAM | 26.1 KB | 5.87 fps, 92-93 ms | 20 fps |
| 64 rows | 25.6 KB | 5.87-5.93 fps, 90-91 ms | 20-21 fps |

PSRAM free 5.2 MB. Nothing that ships uses more than 32 rows yet; the host suites carry
the new edges (a row at slot 63 projects, one at 64 refuses, in the reader, the schema and
the baker alike). OS v1.2.14; clock v1.2.27 (its wasm sizes tables by the ceiling).

**Found on the way.**

- The disc glass (§52) had turned L4 off on Skeleton: its layer row carried colour offset
  0, the layer table's "unset" signature, so the table refused it and the dial fell to
  the LVGL path. The square now sits 16 B into its buffer, as a label's plane does
  (`OVERLAY_SQ_OFF`): 7 rows, none refused, L4 on.
- Weather's hour ring left a bar's outer end lit or unlit after paging to the next twelve
  (the owner's report). A row whose opacity changes now marks its whole box rather than
  its ink spans; why the spans under-cover a picked row after a frame change is not yet
  found. Marking the box on a frame change too was tried and cost Flights 3-4 fps (17
  against 20-21 on the same traffic), so only the opacity change takes it.
  v1.2.16 found why (weather-plan §2.7): the incoming pose was marked with the outgoing
  frame's spans (the new frame was taken after both marks), and a row picked back to
  frame 0 kept its last frame's art on the band path. Both are fixed; the opacity box mark
  stays until the bars are seen paging clean without it. v1.2.17 removed it: with the box
  mark off, Gold's ring paged out to the next twelve and back to the same pixels (a grab
  before and after, identical to the byte).


## 54 — The carousel: previews, a disc zoom in and out — 2026-11-07

**Owner, 2026-11-07.** The app list §51.1 built as a text page becomes the carousel §48
was designing, now that the render work (§49.3's precondition) is in. Watched on Bronze's
glass (`debug/fx` into Flights' Modern preview, 450 ms, TE on, v1.2.13 test build):
slide 58, iris 58-59, drum 58-59, disc 56-57, fade 29-30 fps. The owner picked **disc**;
**fade stays** at 30 fps. No tear was reported on any of them.

- **Look.** The selected app's theme preview large in the centre (its native 232 px, so
  unscaled) with its name under it; the previous and next apps peek in small (~110 px,
  nearest-sampled) at the left and right edges. **Settings** is the last item, a gear in
  the same disc.
- **In.** A long press (or a turn on the clock, §51) zooms the glass down into the centre
  slot — the app becomes its own preview — and the peeks slide in. The chosen effect
  carries this; disc is the default and the zoom described here.
- **Turning.** One click slides the strip one place: the centre shrinks to a peek as it
  moves aside and the next grows into the centre. This motion is the carousel's own, the
  same whichever effect is chosen. **The strip wraps**: past Settings comes the first app
  again, both ways. Fast spins step several (§51's acceleration).
- **Out.** A press, or **3 s** without a turn, zooms the centre preview up to the full
  glass (disc) or runs the chosen effect; the live app replaces it once built.
- **No choice (owner, 2026-11-07, after using it).** The disc zoom in and out, with the
  fade below, is the carousel's one motion; there is no effect setting. The other
  effects stay in the `debug/fx` bench only.
- **Built on the band path** (§48): frames composed straight into the tile ring through
  `display_fx_frame()`, never on LVGL screens. Every walkable app's preview plane is held
  in PSRAM (about 108 KB each) before the carousel needs it, because a card read costs
  ~175 ms; names are rendered once into small planes when the carousel opens.

### 54.1 — Built and felt on Bronze — 2026-11-07

`main/display/orb_strip.c`. A hold, or a turn on a face with no dial, opens it through the
router's `open_switcher`; the §51.1 text list stays the answer while the previews are not
in (no card, the first seconds of a boot).

- **The glass hold** (`display_glass_hold`): while the carousel is up, LVGL frames (and
  the stage's commit hook inside them) land in the mirror and stop there; the carousel's
  frames go straight to the tile ring (`display_fx_frame_try`). The release re-sends
  every row.
- **Previews** are read off the card once, 8 s after boot, on the jobs worker
  (`orb_theme_pool_stem` names each app's theme), into PSRAM. A store reboots, so they
  cannot go stale. The app the carousel opens on wears the glass as it stood (a copy of
  the mirror) until the strip moves off it, so the zoom down starts from exactly what was
  showing. Names are drawn once per open by LVGL into an off-screen canvas (Montserrat 28).
- **Out, then a fade.** The zoom out ends on the full-glass preview; the app is switched
  in under the still-held glass, draws into the mirror (two frames and 120 ms, or one
  frame and 150 ms for a still page, at most 900 ms), and the preview fades into it over
  260 ms. Then the glass is released: the panel already shows the mirror, so the release
  is invisible. A knob event during the settle or fade ends it and goes to the app.
- **Two fixes on the way, from the owner's hand on the knob.** A frame waited up to 3 s
  for a tile ring the card had borrowed (the hub reads the card), holding the router's
  poll and the knob with it; the carousel's frames now skip and catch up instead. And a
  hold was decided only at the release, so holding on Flights and waiting looked like an
  OS that never heard the knob; it now fires at 700 ms with the knob still down (the
  release after it is spent).
- **Measured** (Bronze, a hold and three turns): 18 ms a frame, about 55 fps (compose
  7 ms), with motion frames drawn back to back and the knob read between them; the
  longest gap between knob reads 11 ms. One frame a poll had cost 28.5 ms a frame. A step
  is 140 ms, the zoom 320 ms.

**Owed:** a host test for the strip's motion and wrap; whether the knob direction on the
strip is the one the hand expects. *Closed by the owner, 2026-11-07: "the carousel works
great in real life, you can close it."*

## 55 — Alerts: an app asks for the glass, the OS decides — 2026-11-07

**Owner, 2026-11-07.** Apps should be able to bring themselves forward when something
happens: rain starting can blip Weather onto the glass and then go back where the owner
was; an emergency aircraft can take the glass and keep it; the clock's quarter hours can
wake a dimmed orb. Which triggers exist and how long they last are not decided here. This
section rules how a trigger travels and who decides what it does.

### The split

- **The app decides what is worth asking about.** Only Weather knows what "rain starting"
  means and only Flights knows an interesting flyby. Thresholds stay the app's own
  settings (its `settings.json`, on Orb Manager's App settings page, as today): "a change
  of N degrees", "within N miles", "which marks of the hour". The app evaluates them in its
  background service and, when one trips, calls the OS with a **reason**, never a
  decision: `orb_attention("rain")`.
- **The OS decides what happens.** The app cannot choose how loud a reason is; the owner
  does, per app and per reason, and the OS enforces it the way it enforces caps. A reason
  set to off is dropped without the app knowing.

### Reasons are declared

An app lists its reasons in `app.json`, with defaults:

```json
"alerts": [
  { "id": "rain",   "label": "Rain starting",          "kind": "blip",   "seconds": 8, "wake": true },
  { "id": "temp",   "label": "Big temperature change", "kind": "nudge",  "wake": false },
  { "id": "squawk", "label": "Emergency aircraft",     "kind": "switch", "wake": true, "night": true }
]
```

The declaration is what lets Orb Manager draw the same **Alerts** table for every app,
including one written outside this repo with the SDK. Per reason the owner sets:

- **kind:** off, nudge, blip, or switch;
- **seconds:** how long a blip holds the glass;
- **wake:** whether it may bring the orb out of dim;
- **night:** whether it may break quiet hours.

The owner's choices live in the OS (NVS, keyed by app and reason), not in the app.
Uninstalling an app clears them with its settings (the no-disabled-apps ruling).

### The kinds

- **Nudge:** does not take the glass. It may wake the orb (the existing app power request,
  `idle_dim_app_request`) and marks the app's preview in the carousel with a dot until the
  owner visits it.
- **Blip:** takes the glass for its seconds, then goes back to where the owner was.
- **Switch:** takes the glass and keeps it until the owner turns, presses or holds.

### The OS's rules, system-wide

1. **Never interrupt the owner.** No blip or switch within about 20 s of a knob event, and
   never during the carousel, the system pages, a theme store, or USB disk mode. A request
   that lands then is dropped (not queued): a stale alert is worse than none.
2. **Cooldown per app,** so a reading that flickers across a threshold cannot blip again
   and again. The figure is a bench and taste question.
3. **One alert at a time, by priority:** a switch outranks a blip, which outranks a nudge;
   a lower request arriving during a higher one is dropped.
4. **Quiet hours** reuse the sound settings' quiet hours (Orb tab): nothing takes the glass
   or wakes the orb inside them, unless the owner set that reason's night switch.
5. **A touch adopts it.** A turn or press during a blip turns it into a normal switch: the
   glass does not fade away from under the owner's hand.
6. **The app opens on the reason.** The OS hands the reason id to the app as it takes the
   glass, so Weather shows the hour the rain starts and Flights the aircraft's card, not
   their home views.

### The motion

A blip or switch **dissolves** from the app on the glass to the asking app: a snapshot of
the glass, the app switched in under the held glass (§54.1's `display_glass_hold`), a
settle, then a fade from the snapshot into it. The way back is the same move reversed.
Not the carousel's disc zoom, which has come to mean "you went somewhere"; a dissolve
reads as "the orb is showing you something".

### Open questions

- Whether an app may attach a short line ("Rain in 10 min") the OS shows over the
  dissolve, or whether opening on the reason's view is enough (the lean: enough).
- The cooldown, the knob-touch guard and default blip length, by hand on the orb.
- **Background data costs.** A trigger means the app keeps fetching while it is off the
  glass. Flights must stay polite to its feed (the adsb.lol ban of 2026-11-01): its
  background poll belongs slower than its on-glass one.
- **Panel life and power.** Frequent wakes keep the panel lit; the cooldowns and quiet
  hours are the control.

**Owed when this is built:** the `orb_attention` import and its SDK header; the `alerts`
block in `app.json`, the schema and the SDK packer; the OS arbiter and its NVS; the
dissolve; the carousel's dot; the hub's Alerts table; then each app's reasons, chosen by
the owner.

## 56 — OS v1.2.17: fonts that carry only their glyphs, and units that follow the first home — 2026-11-07

**Sparse fonts (owner: "make it general so it's any kind of glyph subset rather than just
digits only").** A font still names all its charset frames (printable ASCII whole, and up to
the five extras), but a frame may be empty (0x0, 0 B): a glyph the font does not carry. So a
font keeps exactly the glyphs its labels draw, whichever they are.

- **The reader** (`orb_clock3.c`): a font carries at least one glyph, all one form
  (coverage or RGB565A8, the row's cell), its form read off the first glyph it carries; an
  empty frame is exempt from the row-and-plane size rule. Older readers refuse such a
  font (glyph 0 empty), so an app that bakes one names `os_min` v1.2.17.
- **The label** (`orb_label.c`): the stage ranks the glyphs a font carries at first use;
  a glyph it lacks draws as '?' when it carries that, else as a space. A font that carries
  everything is addressed as before.
- **The baker** (`baker@1` `font()`): a null or empty plane is a glyph the font lacks; one
  font at least must carry a glyph. The two fonts' dedupe compares the gaps too.
- **Weather v1.3.0** keeps `0123456789-°` in its temperature fonts: Scope 1,277,141 to
  1,213,173 B; every size at its most 2,201,629 to 1,963,325 B. (Fonts have been coverage,
  one byte a pixel, since v1.2.12, so the saving is a quarter of §52's estimate.)
- Suites: `host_clock3_test` (a sparse digits font accepted; one with no glyph and one of
  two forms refused; both guards' mutants), `host_label_test` (rank, the '?' and the space,
  three mutants), the weather bake check through the shipped reader.

**Units follow the first home (owner: "unit default should follow home location when
first set up").** When the orb gets its first home and no units were ever stored, it takes
the nearest city's country's (`orb_units_for_country`): °F, mph and miles in the US and its
territories (and °F for the remaining holdouts, miles in Liberia and Myanmar), mph and miles
with °C in the UK, the 12-hour clock where it is the everyday one, metric and 24-hour
elsewhere. The cities table now carries each city's country (`make_cities.py`). A later move
changes nothing, and neither does a home set after the owner has picked units.
`host_units_test`: the rule for the US, the UK, Hungary, Canada, no country and a pair
matched across two codes, three mutants.

**The opacity box mark is gone** (§53's workaround; see the note there).

**Pressure, the fifth unit** (owner, 2026-11-07: "add the pressure to that line"). hPa, inHg or
mmHg, on the UNITS page, the hub's Units row and `POST /api/v1/units` (`"pressure"`), stored as
the record's next byte (a shorter record reads hPa). The `units` import's 8-byte record has no
byte to spare and every app reads it verbatim, so pressure is its own import,
`units_pressure` (`orb.h` `orb_units_pressure`, with `orb_pressure_text` for "1016 hPa",
"30.01 inHg", "762 mmHg" in whole numbers); it moves `units_gen` like the rest. The first home
picks inHg in the US and its territories, mmHg in Russia and Belarus. Weather shows the pressure
and its next three hours' way (an arrow: a hectopascal or more up or down, else steady) on Now's
high and low line, from the hourly `pressure_msl` it now asks for.

**The status's `failed` is live** (§34.3, ruled 2026-11-07). `/api/v1/status` and both
`/api/v1/apps` lists print `orb_app_failed_live`: failed at boot, or struck twice by C2 since,
the home entry exempt as it is at boot. Before, an app the broker had stopped showing read
`failed: false` until the next boot (seen on Gold the day before: "lazy init refused" while the
status said false).

**The HTTP client's tx buffer is 768** (`orb_https.c`). esp_http_client writes the request line
and then each header into it, and a header that does not fit what is left leaves the request
unsent. At 512, weather's request with pressure (a 442 B path) left 55 B for the User-Agent and
failed in 4 ms; an app's path may run to 480. 256 B of internal RAM while a client lives; Gold read
38 KB internal free after the fetch.

**The bench's units door**, `POST /api/v1/debug/units_forget?confirm=FORGET`
(CONFIG_ORB_DEBUG_HTTP; the hub never relays it): the orb forgets its stored units, as a fresh
one has none. Seen on Gold: units forgotten, home cleared and set near Fort Worth, and the units
read °F, mph, miles, 12-hour, inHg; a move to Budapest left them so. Gold's own metric units were
put back after.

## 57 — One settings schema: the app declares, the OS and the hub render — 2026-11-07

**Owner, 2026-11-07.** "Apps define what settings they have, the setting's type (digit, text,
dropdown, multi-select, etc.), then the OS renders them, and also exposes it via an API so the
hub can render them." There are no apps beyond the shelf's to carry along.

### 57.1 What there was

- **Storage was already the OS's.** `app.json` declared each setting's id, a C9 type (`int`,
  `enum`, `toggle`, `string`, `secret`) and its min, max and default; the OS stored and
  range-checked values per app and served them a key at a time (`/api/v1/apps/cfg`).
- **Rendering was three ways.** The dial drew whatever each app's hand-written `orb_opt_*`
  exports answered (Flights' five rows and a Home line, Weather's Clock row). The manifest named
  nothing: no labels, no option names (Flights' `source` was "0 to 1"; "adsb.fi" lived in C).
  The hub showed only secrets and the strings an app's separate `editor/settings.json` gave a
  `kind`, with labels and help from that file; ints, enums and toggles never reached it.
- **No endpoint described an app's settings**, and nothing could hide one (Weather's bench
  `force` was hidden only because no one rendered it). No multi-select, no decimals, no units.

### 57.2 The schema (app.json `settings`, each entry)

| field | for | meaning |
|---|---|---|
| `id` | all | the NVS key, as before (a-z 0-9 _, ≤ 15) |
| `type` | all | `int`, `number`, `enum`, `multi`, `toggle`, `text`, `place`, `secret`, `color` |
| `label` | all | what the dial and the hub call it (≤ 23 bytes); required |
| `help` | all | a sentence or two for the hub (≤ 480 bytes) |
| `links` | all | `[{href, text}]` for the hub, at most 3 |
| `show` | all | `both`, `dial`, `hub` or `none`; default `both`, and `hub` for text, place and secret (nobody types on a knob) |
| `min`, `max`, `default` | int, number | the range and first value, in the setting's own units |
| `step`, `unit` | int, number | the knob's step (default 1) and a suffix ("°", "%", " s") |
| `decimals` | number | 1..3: stored as an integer times 10^d, shown with that many decimals |
| `choices` | enum, multi, toggle | the option labels, in value order; a label may instead be `{"km", "mi", "nm"}`, picked by the orb's distance unit (Flights' ranges). A toggle's two are its off and on (default "off", "on") |
| `specials` | color | at most 4 names (≤ 23 bytes each) offered before the palette, stored −1, −2, …; the app decides what each means |
| `default` | enum | an index; multi: a list of indices; toggle: 0 or 1; text, place: a string; color: required, 0..0xFFFFFF or one of its specials as a negative |
| `host`, `header` | secret | the one host the OS may send it to, and the header it rides (default `x-api-key`) |

The binary gate is unchanged: `number` and `multi` store as C9 `int` (a scaled integer; a
bitmask of at most 16 choices), `text` and `place` as `string`, and the C9 types stay frozen.
`color` (§64.2) stores as `int` too — `0xRRGGBB`, or a negative when the owner picked one of the
app's named specials — so it costs the same four NVS bytes and the gate's `min..max` path already
range-checks it (`min` is `-len(specials)`, `max` is `0xFFFFFF`). The dial steps the 12-colour
palette in `orb_setui.c` rather than editing hex; the hub's picker is not palette-restricted.

### 57.3 The container: FORMAT 4

The schema travels as a region of its own: the normalized entries as compact JSON (≤ 6 KB),
written by `orbapp.py` from `app.json`, its offset, size and CRC32 inside `hdr_crc`'s span. A
FORMAT 3 container (no schema) is refused by name. The C reader checks the CRC and that the
schema's ids, types and count are the binary table's; the scan copies it into the row (PSRAM) and
parses it once into the dial's compact rows.

### 57.4 The dial

A wasm app's options page is the OS's, drawn from its schema; the `orb_opt_*` exports are gone
from the SDK (native entries, the OS's own pages, keep the hooks; the clock is a wasm app with no
settings, so it has no page — see 57.7). Rows are the
settings shown on the dial, in manifest order: `label:  value`. A press on an int, number, enum
or toggle row edits it by knob, as the UNITS page does (enum and toggle wrap); a multi is a group
whose items are its choices, each a press to turn on or off. When any setting is hub-only, a last
row reads "More on Orb Manager". The app hears a change as it always has: `orb_cfg_gen` moves.

### 57.5 The API and the hub

`GET /api/v1/apps/settings?id=<slug>` answers `{"slug", "title", "dist", "settings": [the schema],
"values": {id: number | string | {"set", "tail", "host", "header"}}}` (a secret's value never
leaves the orb). Writes stay `POST /api/v1/apps/cfg`. Orb Manager's App settings page renders every
setting shown on the hub from that answer alone, in manifest order, with its label, help and links:
a number field and slider, a dropdown, checkboxes, an on/off switch, a line of text, the place
picker, the secret row. `editor/settings.json` is retired.

### 57.6 Slices

1. The schema in `orbsdk.py`/`orbapp.py` (validation, the region, FORMAT 4) and the C reader and
   scan, with the Python and C suites and the hub's Go container reader moving together.
2. The OS: the dial renderer behind the wasm iface's `opt_*`, the API route, the scan's copy.
3. The hub's generic page; `settings.json` read nowhere.
4. The three apps on the schema, their `orb_opt_*` code and `settings.json` deleted; versions
   bumped, `os_min` v1.2.19.
5. The SDK's `orb.h`, `apps/README.md`, the template, the user guide.

### 57.7 As built — OS v1.2.19, 2026-11-07

All five slices landed together. Clock v1.2.28, HSB v1.3.0, Flights v1.4.0, Weather v1.4.0, all
FORMAT 4 with `os_min` v1.2.19; Orb Manager's install floor is v1.2.19.

- **The parser** is `main/app/orb_setui.c` (not `orb_ui.c`, which is the widget service), pure C
  over `orb_json`, host-tested as shipped by `tools/host_setui_test.py` (7 of 7 mutants). The
  container suites moved with the format: the reader suite at 78 vectors and 32 mutants, the
  writer at 194 checks. `help` is capped at 480 bytes, not 240: Flights' key help needs ~300.
- **A page needs a schema.** Every wasm app shares one iface, so its hooks alone made
  `orb_app_has_options` true for every app, and the settings-free clock showed an empty page on
  the bench. A card app now offers a page only when its manifest carries a schema; native entries
  keep the declared-hooks rule and the late-rows reasoning behind it. The registry suite pins
  both sides, and dropping the rule fails it.
- **`orb_reply` is gone** with the hooks: it answered only `orb_opt_label`/`orb_opt_value`, and
  nothing set its buffer once they went. `binds.json` lost it (69 imports); no shipped app
  imported it.
- **Upgrades keep settings.** A FORMAT 4 reader refuses a FORMAT 3 slot, but the installer's
  census reads such a slot's magic, format, serial and slug from the fixed words, so installing an
  app's FORMAT 4 build over its FORMAT 3 slot is a reinstall into the same slot and its settings
  namespace (`orb.app<slot>`), grants and secrets survive. Proved on Gold: v1.2.17 with FORMAT 3
  Weather and Flights and settings set under it (two places, Clock hidden, Flights' range on its second choice), then
  this build, then the FORMAT 4 apps — every value came through. A bench trap on the way: flashing
  v1.2.17 over FORMAT 4 slots lets the old installer, blind to them, put a second copy of an app
  in another slot, and the census then takes the last match. Only a downgrade makes that state;
  uninstalling the extra copy clears it.
- **The dial, on Gold:** Weather's page is "Clock (shown)" and "More on Orb Manager" (the places
  are hub-only, `force` is `none`); Flights shows range in the orb's distance unit ("80 km"),
  source, background, boost, ground, and the hub row for its key; HSB shows hue, saturation and
  brightness with units. A knob edit of a toggle and of an int (two detents = two steps of 5)
  saved and read back through `/api/v1/apps/settings`.

## 58 — One place per app on the dial — 2026-11-07

**Owner, 2026-11-07.** "I have 3 different places now where apps show up on the orb:
permissions, apps, each app's own setting pane. Can we consolidate? This is way too
disjointed." Asked for the layout, the owner chose one flat page per app.

### 58.1 The ruling

- **The top menu** is ABOUT, DISPLAY, UNITS, APPS, then the service pages (Themes, USB
  Drive, Sound) and exit. PERMISSIONS and the per-app settings rows are gone.
- **APPS** lists every installed app, then the card files not installed, then the slot
  count. A refused app (D19) carries `*` on its row and on APPS itself.
- **An installed app's page** is flat, in this order: its settings shown on the dial
  (§57, the same knob edits), "More on Orb Manager" when some are hub-only, one row per
  owner cap it declared or reached for and was refused (`net:  allowed`, one press
  toggles, `*` on the refused one), then show on the dial (retry when faulted),
  uninstall, remove from card, back. Back lands on the app's row of APPS.
- **A card file** keeps its own doors page: install, remove from card.

### 58.2 As built (OS v1.2.19)

- `PG_APP` is the page: an installed app's rows are its option rows plus `own_rows()`
  (caps and the doors, by APPACT's door ids); a service page owns none of them.
  `PG_APPACT` is card files only. `PG_PERMS` and `PG_CAPS` keep their enum numbers so a
  stored menu position keeps its meaning, and a stored one opens the top page.
- **The page follows its app across a tier change.** An install from the card lands on the
  app's own page; an uninstall from that page lands on the card file's doors. Both used to
  leave "? APP" over a lone back row, which read as a hung dial.
- **A status line takes the fifth row's place.** It was drawn over the bottom row on any
  page that filled the glass; the list now windows four rows while a line is up.
- `tools/host_menu_test.py` moved with it: the D19 checks drive an app's page, the option-row
  checks run on a service page (same `PG_APP`, no caps or doors), and the follow-throughs
  and the four-row window are new. 91 mutants, all caught.

### 58.3 Three bugs found on the way (Gold, 2026-11-07)

- **Uninstall from the dial always panicked.** `job_uninstall` formatted its status line from
  the row it had just freed (NULL slug, `LoadProhibited` in `strlen`); the reboot made the
  uninstall look done. It copies the name first now, and so does the door's own log line.
- **An install from the card left the app's page without its settings** until the reboot a
  code install ends in: the ladder verified the schema and dropped it. The row carries it now.
- **A still page did not redraw after a card read.** The display lends its DMA ring to the
  card and drops frames meanwhile; the full repaint it then owes went out only on the next
  flush, and a menu page that changed nothing never flushed, so the glass kept its old picture
  until a turn. `display_dma_service()` (LVGL task, every pass) takes the ring back once the
  loan closes and the network's window passes, and invalidates the screen if frames were
  dropped. `/api/v1/fb` reads the mirror, which is always whole, so the bench capture cannot
  see this one; it wants a look at the glass.

### 58.4 Themes on the app's page, and the hub row's box — 2026-11-07

**Owner, the same day:** "I forgot the themes, they should also move into the app's setting
menu", and "the 'more on the hub' should pop up a message box to let the user know that
additional settings are only accessible via the hub."

- **Themes is no longer a menu row.** `orb_app.c` appends the theme provider's rows (the old
  Themes page, `themes_page.c`) to every card app's page, after the app's own: one Themes group
  whose items are the card's themes whose stem names that app (`e->app`), with the preview
  plane and the D11 install-on-press as before. Every option dispatcher routes an index through
  one door (`opt_route`), so neither half counts the other's rows; arming the page arms both,
  which is what walks the card. The provider row is initialised and serviced beside the service
  tier and listed nowhere. A group that lands with the walk after the page opened opens as it
  would have at entry. The top menu is ABOUT, DISPLAY, UNITS, APPS, USB Drive, Sound, exit.
- **The hub row opens a box.** A new optional hook, `opt_note`, answers a sentence for a row
  that is not an action; the shell shows it in a box over the list (the rows blank behind it),
  and a press, turn or hold closes it and does nothing else. The wasm page answers it for "More
  on Orb Manager" with the hub-only settings by label: "Place 1, Place 2 and Place 3 are set in
  Orb Manager, on this orb's App settings page."
- **"show on the dial" was a leftover** of the enable-switch era: it called `orb_app_activate`
  from the menu, which swapped the glass without the router. Removed (58.5).

### 58.5 Themes and Permissions as sub-menus — 2026-11-07

**Owner, the same day:** "remove the show on the dial thing. I'd like to move themes and
permissions into their own sub-menus ... it's too confusing the way it is."

- **An installed app's page** is its dial settings, "More on Orb Manager" when some are
  hub-only, **Themes  (Scope)** (the one on the dial, else how many; absent when the card holds
  none of the app's), **Permissions  (2 of 2)** (granted of declared, `*` when refused; absent
  when it declares and reached for none), then retry (faulted apps only), uninstall, remove from
  card, back. Weather's is seven rows.
- **Themes** is the provider row's page aimed at the app (`themes_page_for`), headed "Weather
  THEMES": the group of that app's themes, previews and install-on-press as before. The registry
  splice of 58.4 is reverted: `orb_app_opt_*` answer an app's own rows only, and the provider row
  is menu-only and listed nowhere. The menu's APPS walk also walks the themes
  (`themes_page_walk`, on the worker), so an app's page has its Themes row when it opens.
- **Permissions** is `PG_CAPS` again, one app's caps, headed "Weather PERMISSIONS", a press
  toggles. Back from either sub-menu lands on the app's page at the row that opened it.
- **The doors** lost "show on the dial": the app list and the carousel open apps.
- Suites: the menu suite drives both sub-menus, their back routes, the row summaries and the
  APPS walk; 101 mutants, all caught. The registry suite pins that an app's page carries no
  theme rows and that the provider is menu-only. Benched on Gold.

## 59 — Clock sounds per chime, two clock levels, the carousel's order and rotation — 2026-11-07

**Owner, 2026-11-07.** (1) "load unique sound for every chime type ... part of every single
sound type. Warn the user if their sounds are turning excessive size wise. There has to be a
way to ... remove the custom sound from a theme and revert it back to the built-in." (2) "change
volumes independent of each other for ticks and bells ... make it a clock app option. Master
volume is still on the OS level." (3) "order the apps on the carousel (may be fine if it's hub
level only)" and "auto swap/rotate apps on the dial at a time interval with selecting which
apps participate". (4) "the build a watch's lighting to default to the as designed setting."

### 59.1 As built — OS v1.2.20, clock v1.2.29

- **Every sound takes its own file** in the Theme Editor's Sound tab: each row (the tick, the
  four chimes, the pattern's strokes, the three jumps) has **Your own** and, when it holds the
  author's file, **↺ Back to built-in**: the preset's own choice for that sound, or the first
  built-in that fits it when the preset leaves it silent. **Remove all your own sounds** does
  every one. The bytes leave the design, so the next Send carries none. The single upload with
  a "For" dropdown is gone; the low cut is one switch for every file.
- **The budget is what the bake stores** (`GorbBake.soundEncode`: ADPCM where it holds, PCM16
  where it would not), against the slot it shares with the art: past 512 KB "getting large",
  past 2 MB "excessive" with how much of it is the author's own; a sound over 10 s is "long"
  on its own row.
- **Two clock levels.** The clock declares `tick_vol` (default 70) and `chime_vol` (default 100)
  in its schema, so they are on the dial and in Orb Manager. Ticks are the tick loop and the
  three jump clicks; chimes are everything else. A new import, `stage_snd_play_v(i, flags, at,
  anchor, vol)`, plays a theme sound at a level on the OS volume's own law: half a dB a step down
  from full, 0 silent (`stage_snd_gain`), with the OS volume still on top in the codec. The old
  import stays and plays at full. A changed tick level restarts the loop, which re-enters on its
  second.
- **The carousel's order** (`orb_rotation.c`): a slug list the registry's one walk gather ranks
  the installed apps by, so the carousel, the app list and the knob agree; an app the list does
  not name stands after the named ones in slot order, and the shell still leads. Set from Orb
  Manager only: by dragging the Apps list itself since §62 (it was a second list with ▲ ▼).
- **The rotation**: on or off, 10 s to a day, and the apps that take part. The router asks
  `orb_rotation_pick` on every poll with no knob event and the carousel shut; it moves only from
  an app that takes part, once the knob and the glass have been quiet a whole interval (a touch
  or any screen switch restarts it), to the next app taking part in the carousel's order,
  wrapping. Set from the hub (above the Apps list since §62: a switch, the interval, and a box
  per app while it is on) or
  the dial (APPS > Rotate apps, knob-edited off to an hour; each app's page grows an **In
  rotation** row while it is on).
- **`/api/v1/carousel`**: GET answers the installed apps in walk order with `rotate` each, and
  `{on, every_s}`; POST takes a form body (`order`, `rotate`, `every_s`, `apps`; an empty `apps=`
  is "none") and answers the same. Allowlisted in the hub and modelled in `orbfake`.
- **From scratch** starts with its light As designed (the engine defaults), not No light.
- **Found on the way:** a reinstall over the app on the glass faulted the dial (v1.2.19,
  `LoadProhibited` in `orb_app_current_armed`): `card_fill` rewrote the live row from the worker,
  and the row it copies in carries no iface. `orb_app_card_upsert` now leaves a row this boot
  already built as it is; the reboot every app install ends in rebuilds it from its slot.
- Suites: `host_rotation_test.py` (19 checks, 7 of 7 mutants), the registry suite (the order in
  the walk, the live re-install), the menu suite (the Rotate row, the jobs, In rotation; 105
  mutants), the editor's UI suite (per-row files, back to built-in, remove all, both warnings)
  and flow suite (From scratch's light), `orbfake`'s carousel route. Benched on Gold: the clock's
  two levels on its page and from `/api/v1/apps/settings`, the Rotate row, and a 10 s rotation
  over Weather and Flights alternating on the glass.

### 59.2 Weather's preview at 232 — weather v1.4.1

**Owner, 2026-11-07:** Weather's preview was "really pixelated and overall looks illegible", and
could previews be stored at full resolution, compressed? Measured on Gold first: Weather baked its
preview at **128 px** (since v1.0.2, with no recorded reason; nothing showed a preview larger
than a thumbnail then, and nothing checks the size), Clock and Flights at 232, the carousel
centre's own size, so Weather's was stretched ~1.8x there; and the bake shrank 466 to 128 in one
drawImage, which drops most of the rows a hairline word sits on. Full resolution would work:
lossless deflate of real 466x466 frames is 83 KB (Weather), 94 KB (Flights), 208 KB (Clock), and
the ROM's tinfl inflates them in 55, 55 and 83 ms (state in internal RAM; PSRAM +6 ms), against a
card read of ~0.4 MB/s through the theme reader (today's 107 KB previews take 260-290 ms). It
would only show in the zoom into an app and the Themes sub-menu, though: the carousel's centre is
232. **Owner's choice: 232 first, then decide.** Weather now bakes 232, shrunk by halves with
high-quality smoothing (`shrink`); the full-res deflate format stays on the table with these
numbers if the zoom and the Themes sub-menu still read soft.

## 60 — Previews at full resolution, deflated — 2026-11-07

**Owner, 2026-11-07,** having seen Weather at 232 (59.2) and the rest: "we should go lossless
compress instead and have them full res", and the themes already on the card are to be re-baked.

### 60.1 As built — OS v1.2.20, clock v1.2.29, flights v1.4.1, weather v1.4.1

- **The bake.** Every editor's preview is the whole glass, 466x466: the clock's
  `previewPlane3` (no more nearest-halving), flights' and weather's `picture(.., 466)`. The baker
  (`GorbBake.zlibFixed`) stores it as its disc (OS v1.2.12) deflated: a zlib wrapper round one
  fixed-Huffman block, matches by a 64-deep hash chain, deterministic in any browser and in node,
  ~30 ms. It keeps the raw disc when deflate would not be smaller. The half-glass refusal became
  a whole-glass one. Measured: Skeleton 224 KB, Scope ~110 KB, Modern ~114 KB (fixed codes are
  ~15% over zlib's dynamic ones; a dynamic-Huffman encoder is the knob if the bytes ever matter).
- **The orb.** `orb_elems.c` and `orb_clock3.c` accept a square preview whose size is under its
  raw disc's (the baker's own rule); `orb_theme.c` reads those bytes into PSRAM, checks the zlib
  header, inflates with the ROM's tinfl (`main/art/orb_inflate.c`, its ~11 KB state on the heap,
  internal RAM first) to exactly the disc, and expands it like a raw disc. Measured inflate on
  Gold: 55 ms (Weather, Flights), 83 ms (Clock). Callers get the 466 square as before.
- **The carousel** keeps its cache at 232 (box-averaged from the full plane at boot, ~0.4 MB of
  PSRAM for five apps) and prefetches ONE full plane, the centre app's, on its own task once a
  turn settles; the zoom into an app draws from it when it has landed (before then, from the 232).
  The Themes sub-menu shows a full plane 1:1 (its scale is the glass over the plane).
- **The hub** asks `/api/v1/sd/preview?enc=z` and gets a deflated preview as it lies,
  `[w][h | 0x8000][zlib]` (~100-240 KB on the air instead of 434 KB), and inflates it
  (`orbnet.ExpandZPreview`); a library file's preview inflates the same way (`planeInBlob`).
  Without `enc=z` the orb answers the plain plane, so an older hub still reads it.
- **Floor:** a theme from these editors needs OS v1.2.20 (an older reader refuses the size), so
  all three apps carry `os_min` v1.2.20 and the shelf was re-baked.
- Suites: the bundle suite (the stored preview is the disc deflated and inflates to it, the raw
  fallback on noise, the whole-glass refusal), the dither and stage suites, the component suite
  (466, every pixel the frame's own), `host_orbelems` (its stale mutant re-pinned), the hub's
  `ExpandZPreview` (round trip, bad checksum, truncation) and the shipped default at 466.

### 60.2 No card while the knob turns — 2026-11-07

**Owner, 2026-11-07:** "the carousel feels slow ... jerky. Is that SD card to flash load? Or is
that how slow flash to display is?", and the Themes page should load ahead and "let them rotate
through items without having to load each of them".

- **Measured on Gold:** the panel was never the limit. A carousel frame is the whole glass,
  ~35 ms (compose ~11 ms, the rest the QSPI send and its tearing wait), ~29 fps in motion. Every
  dropped frame (6,856 of 6,856 skips in one run, a counter that now tells the card's share apart)
  was the display's DMA ring out to the SD card: `orb_sd_lock` lends it for the whole card hold,
  and 60.1's full-preview prefetch read the card for ~0.6 s after every settled turn.
- **The carousel no longer reads the card after boot.** The boot load keeps each app's stored
  preview bytes (`orb_theme_preview_zcopy`, ~430 KB for the three themed apps) and derives the 232
  cache from them; the centre's full plane is inflated from those bytes (`orb_preview_inflate`,
  97-115 ms, no card). Same run after: 0 skips, 57 frames against 46.
- **The Themes page caches ahead.** While the cursor rests (350 ms), its own task fetches the
  stored previews nearest the cursor (here, +1, -1, +2, -2) one at a time into a bounded cache
  (900 KB, eight entries, the farthest from the cursor evicted first; twenty Clock previews are
  ~3.7 MB and would not fit). A landing on a cached theme inflates from memory; a turn never
  starts a card read. The cache is freed when the page is left.
- **Its own task, not the jobs worker:** the shell drops every turn while `orb_jobs_busy()`, so a
  prefetch on the worker swallowed turns (three detents, two landed, one ~0.85 s late). On
  `theme_pv` all three land at their own pace (436 ms apart for 400 ms sends).
- A theme not yet cached still reads the card when the cursor rests on it, and the glass is still
  for that read: the card and the display share the one DMA ring.

- **"working..." that never left (owner, 2026-11-07).** After a fast scroll, and again after a
  theme pick's reboot, the Themes page sat on "working..." with nothing loading. The job had
  finished; the hint was stale. The shell paints "working..." while the card walk runs, and the
  walk lands through the themes provider without changing the row count, so none of the menu's
  three repaint triggers fired and the hint stayed until the next detent. The menu now remembers
  the busy state its last paint drew (`s_painted_busy`) and repaints when `orb_jobs_busy()`
  disagrees. Gold: the page clears on its own after entry and after a pick's reboot. Previews land
  after erratic fast-scroll rounds (2-10 detents at 0-80 ms, three-detent bursts 400 ms apart).

### 60.3 The Themes list reads in short holds and runs ahead — 2026-11-07

Owner, after v1.2.20 was tagged: turning through Clock's Themes list still felt fragile. The
cursor seemed stuck on a row, a move took a long time to show, and a preview sometimes never
came when the knob turned while another was loading. Measured on Gold with a log of every
card hold:

- **One uncached preview cost ~540 ms of card time in five or six holds**, and the glass
  draws nothing while the card holds the display's DMA ring. Two ~120 ms folder walks to
  find a file whose path the stem already names, a probe and a read that each opened the
  file and read its region, and the plane itself at ~600 KB/s: a read into PSRAM goes to
  the card driver one 512 B sector per command, since it cannot DMA there.
- **The prefetch ran ~1.5 s apart** because it waited for the ring to come home, and the
  ring comes home on a flush that a still page never makes.
- **The cache thrashed while the cursor rested.** Five neighbours (~1 MB) did not fit 900 KB,
  so a fetch evicted a nearer theme, the prefetch fetched it straight back, and so on.

Now (OS, `orb_theme.c` and `themes_page.c`):

- Previews open their file by path (`card_open_preview3`, the same identity checks on the
  opened header), and `orb_theme_preview_zcopy` finds and reads the plane in one open.
- `rd_at` reads into memory the card cannot DMA through a 4–16 KB internal buffer taken
  inside the call. That buffer is memory the ring's loan freed, so nothing outlives the
  loan. Whole sectors from a sector boundary give FatFs multi-block reads: ~190 KB in
  ~150 ms, against ~300 ms.
- **Segmented reads:** `orb_theme_preview_zcopy_ex` reads 32 KB at a time and gives the card
  (and the ring) back for 20 ms between segments. Every hold on the page is now 70 ms or
  less, mostly 25–50 ms.
- **Abandoned reads:** before each segment it asks whether the cursor is still where the read
  was posted (`s_moves`), and drops the read if not. The theme turned to starts at once.
- An uncached landing is fetched as stored bytes, inflated with the card free, and filed in
  the cache. A cached landing settles in 40 ms rather than 120.
- **Prefetch:** it no longer waits for the ring. It runs ahead in the direction of turning
  (here, +1, +2, -1, +3) within 1.1 MB. It evicts only what is farther from the cursor than
  the newcomer, and stops until the next move once nothing nearer fits.

Gold, single steps 1 s apart through eight themes: every landing came from the cache. Down,
down, up, two up, and fast bursts of six or seven detents all land with their preview; a
burst that ends on an uncached theme loads it in one segmented read.

## 61. The theme carousel — 2026-11-07

Owner, after §60.3: much better, but a full-glass preview hides the list, so you cannot
see the name of the theme you are turning onto; you want to spin through the whole list
and stop where you like; and getting out of the list is hard (its back row sits after
every theme). On the owner's prompt, the ruling is **a vertical carousel like the app
carousel, in place of the text list: lazy load with names, populate as you go, nothing
kept once it closes** (a pick reboots the orb anyway).

As built (`main/menu/theme_strip.c`, OS):

- **Opening:** an app page's **Themes** row opens it in place of the text sub-menu. The text
  sub-menu remains the fallback when the carousel cannot run (no memory, no themes listed).
  The page stays as it was under the held glass (`display_glass_hold`), and Back returns
  there.
- **Layout:** the theme under the cursor is a 300 px disc in the centre. The ones above and
  below peek in at 150 px, 228 px away. A **Back** card is at the top. The centre theme's
  name runs across the disc's foot on a darkened band, in amber for the theme the dial
  wears. The name follows the cursor through a spin, so every theme turned past is named.
- **Knob:** a turn moves one theme a detent (`knob_row_step`, so the list turns the way the
  menu does) and clamps at the ends; a spin retargets mid-motion as the app carousel does.
  A press installs the centre theme (`themes_page_pick_id`, the list's own door) and closes
  with the "storing …" status, after which the store reboots the orb. A press on Back or
  on the theme already worn goes back or stays. A hold goes back.
- **Lazy load:** a disc is a plain card until its picture is read. The loader (task
  `theme_ts`, one job at a time) reads only while the strip rests (150 ms after motion
  stops), never while it moves. It reads the centre first, making its 300 px sharp plane
  and its 160 px thumbnail. It then reads the nearest unread theme, ahead of the last turn
  first, until every theme has a thumbnail. Each read is §60.3's segmented
  `orb_theme_preview_zcopy_ex`, abandoned when the strip moves. Raw previews from before
  v1.2.20 are read whole.
- **The ring:** while the carousel is up, `display_ring_urgent` takes the display's DMA ring
  back from the card at once, not after the network's 1.5 s window
  (`RING_NET_WINDOW_US`); otherwise every short read would still the strip that long.
- **Memory:** everything is freed on close. A late load is reaped and freed by
  `theme_strip_service` (`s_session`). Gold, all 20 Clock themes filled: ~1.7 MB of PSRAM in
  use at the peak, back on close. Three visits leave the same free figure, within 16 KB.

Gold, 2026-11-07:
- Clock opens on the theme worn, named in amber, with its neighbours' pictures in place.
- An eight-detent burst lands on its theme with the picture.
- Spinning to Back and pressing returns to the Clock page; a hold does the same.
- A press on Skeleton stored it and rebooted onto it.
- Weather's Themes row opens its themes the same way.

`host_menu_test` checks the Themes row opens the carousel on its app and leaves the page,
with a mutation.

### 61.1 No grey cards, and drawn ones — 2026-11-08

Owner, first use: some themes stayed a grey card, and the Back card, HSB's card and Settings
were weak. They asked for real drawn buttons.

**The grey cards were memory, then a loop.**
- Inflating a full-glass preview took one contiguous 434 KB block of PSRAM. The clock face's
  ~2 MB of art stays loaded behind the menu, and the thumbnails cut the rest up, so the
  block stopped being there. The loader then called that theme pictureless for the visit.
- A strip that could not open fell back to the text list, whose prefetch retried an empty
  fetch at once and read the card in a loop with PSRAM gone.

Now:
- `orb_inflate_stream` inflates through a 32 KB window and hands over each run as it comes.
  The carousel assembles disc rows and boxes each row straight into its 150 px thumbnail
  and, for the centre, the 300 px sharp plane. No preview is ever inflated whole.
- Thumbnails are kept 6 places either side of the cursor; farther ones go and come back on
  the way past.
- A load short of memory is retried, up to three times; only "no preview there" stays a
  plain card.
- The text list's prefetch rests after an empty fetch.

Gold, with the clock face loaded: about 1.1 MB of PSRAM free when the carousel opens,
about 0.5 MB with it filled. A slow walk through all 20 Clock themes, with spins mixed in,
ends with no grey card.

**Drawn cards** (`tools/ui_icons/draw.py`, regenerated by `tools/ui_icons/make.py`):
- **Settings:** a machined steel gear with a ruby jewel.
- **Back:** a raised return arrow with a cool halo.
- **HSB:** a hue ring around a saturation wheel, with the picker's selector.

Each is drawn 3× supersampled from height maps with a bevelled rim, deterministic (seeded).

- **Settings and Back are in the firmware.** The owner lifted D22 for the OS's own controls
  (2026-11-08). `main/assets/orb_ui_icons.c` holds them as deflated RGB565 discs: Settings
  at 466 px (68 KB), since the app carousel zooms it to the full glass, and Back at 300 px
  (26 KB). Back streams into its thumbnail at open, and into the centre's plane while it is
  the centre.
- **HSB's icon ships in its own module** (apps are atomic):
  - app.json `"icon": "icon.png"` (232 px). orbsdk reads the PNG itself, without Pillow,
    disc-packs and deflates it, and compiles it into the module.
  - The app hands it over from `orb_init` with `ORB_ICON()`, i.e. `orb.icon(z, n, side)`,
    `i(iii)`. The OS checks the bytes and keeps a copy in the app's wasm slot.
  - The app carousel shows an app's icon when it has no theme preview.
  - On older firmware HSB v1.3.1 is refused at load with "needs orb.icon, which this
    firmware lacks: update the firmware". The container format is unchanged.

### 61.2 Settings is Settings, and a boot opens an app — 2026-11-08

Owner:
- The carousel's Settings card showed the black MENU landing instead of the gear.
- It should be called Settings.
- The orb should never land there unless it has no app to load.
- A reboot should always open the carousel's first app.

- **The card:** the carousel's opening card wears a snapshot of the glass until the strip
  moves. Settings has no app to swap its picture back from, so it kept the snapshot.
  Settings now never takes the snapshot (`orb_strip_open`).
- **The name:** the shell's landing card and its top list read SETTINGS.
- **Boot (supersedes D36's "boot where the glass last stood"):** `boot_first` opens the
  first app of the carousel, in the owner's order, that starts, and Settings only when none
  will. The menu's exit with nothing remembered goes to that first app too (`first_app`).
  The USB share card, the uninstall door and the theme store still use home, the shell,
  which they need.

`host_menu_test` pins both router rules.

### 61.3 The clock gives its pre-paint planes back — 2026-11-08

Owner: from the Clock's own page the theme carousel loaded five pictures and no more; from
Weather it loaded them all. "The clock is holding onto its memory."
- **Cause:** the clock's pre-paint (§49.15) keeps four full-glass planes (`s_pf`, `s_pb`,
  `s_pfn`, `s_pbn`, ~1.74 MB of PSRAM). `orb_sched_pause` turned pre-paint off when the dial
  left the glass, but `gfx_prep_mode(0)` left the planes allocated, for the rest of the boot.
- **Fix:** `gfx_prep_mode(0)` frees them, and the dial's resume takes them again. A
  half-taken set is released whole, not leaked.

Gold:

| Screen | PSRAM free |
|---|---|
| Clock face on the glass | 2.04 MB |
| Settings | 3.81 MB |
| Clock carousel open | 2.80 MB |
| Clock carousel filled | 2.72 MB |
| Back on the clock | still pre-painted, no refusal |

Every theme near the cursor read; none came back grey.

### 61.4 The progress ring — 2026-11-08

Owner: could a card show a spinner while the card reads its preview? It can't animate
during a card hold: the card has the display's DMA ring. It could step between the 32 KB
segments, but every frame is a full composed glass and would slow the read. The owner
chose a **progress ring** instead: it only draws when there is progress to show.

- **Where:** a plain card being read wears a ring just inside its edge, a bright arc
  (#66d9ff) over a dim track, clockwise from twelve.
- **What it measures:** reading the card is the first 70%. `orb_theme_preview_zcopy_ex`'s
  keep callback now takes `(arg, done, total)` between segments. Streaming the picture down
  is the rest, counted by disc rows.
- **Redraws:** the strip redraws only when the arc has grown by 2.5% or more, and only for a
  card within two places of the centre. The ring goes the moment the load is reaped.

Gold: the ring shows on a neighbour mid-read, then the card fills.

**§61.5, 2026-11-08 (owner):** a press on the theme the app already wears goes back to the app
itself (`input_router_show`), not to its page. A hold stays the way back to the page. Gold:
pressing the worn Triple calendar closed the carousel onto the clock face.

## 62. Orb Manager: the app list is the carousel, Update everything, a stale firmware gate — 2026-11-08

**Owner, 2026-11-08.** (1) "When the orb firmware is updated, the app tab does not refresh its
constraints and still complains about out of date firmware." (2) "an option with proper
progress bar to update everything all at once with a single push, including apps and
firmware." (3) "We have an app list and right under it we have another app list ... I want the
app list itself to be draggable orderable, then select the ones with a checkbox that we want
in the auto rotation (if the auto rotation is enabled) and set the duration of the cycles ...
none of this arrows up/down."

### 62.1 As built — hub only, no firmware change

- **The stale gate.** The Apps face's "needs firmware vX" chips and its disabled Install were
  drawn against the stamp of the status read that opened the orb. The page's 15 s status poll
  read the new stamp after an update and only printed it. Now a poll whose `fw` differs from
  the page's re-reads the orb as a return (`loadOrb(true)`, which re-arms every face) and asks
  for the fleet again. The Firmware face's verdict (`fwUpdateDue`) also checks the stamp the orb
  last answered with, because the fleet row follows the orb's announcements and still speaks
  for the old image for a beat after an update.
- **One list.** The Apps face draws the dial's apps first, in `/api/v1/carousel`'s order, then
  everything only on the card or in the library under "Not on this orb". A dial row has a grip
  (a button): dragged with pointer events on the window, so mouse, pen and touch behave alike
  (the row's own pointer capture is lost when it moves in the document), the others sliding
  aside, the row held inside the sortable span; or moved with the arrow keys. A drop that
  changed the order posts `order=` once and redraws from the answer; a refusal redraws the
  order the orb kept. Above the list: **Rotate apps** (a switch) and **every** (15 s to an
  hour); while rotation is on, each dial row has a checkbox (`apps=`). The second list
  (`#mn-carousel`, ▲ ▼) is gone. On a board older than v1.2.20 the list is a plain list with
  the reason above it.
- **Update everything.** A strip above the tabs, shown while the hub's fleet row says firmware
  (`fwUpdateDue`) or the Apps ledger shows app updates (`updateGate`): what is behind, and one
  press. The run opens the install panel with one plan: the firmware's bytes (the hub's own
  `/api/orb/update`, its byte counter polled into the bar), the restart (waiting for the orb to
  answer on the new release, up to 4 minutes), then one step per app with an update. Each
  app's own install run (`streamInstall`, forced) splices its stages in where its placeholder
  stood, prefixed with the slug so two apps' `check` and `restart` stay apart; its finish closes
  only its own stages. The ledger is read again after the firmware lands, because the new
  firmware is what lifts the apps' floors. An app no longer behind by then is skipped.
- **orbfake** takes `-ota-fw`: the stamp a Wi-Fi update reboots into (`SetOTANextFW`).
- **Benched** in headless Chrome against a bench hub and `orbfake`: a mouse drag of Weather from
  last to first posts `order=` and the fake answers it; rotation on, two boxes and 5 minutes
  land in the fake's carousel. With the fake on v1.2.30 and `-ota-fw v1.2.32`: Radar's row read
  "needs firmware v1.2.32"; Update everything ran 18 steps (firmware, restart, Clock with its
  theme stages, Flights, HSB) to "Done" in 49 s, and Radar's row then offered a plain Install.
  On Gold (read only): the list follows its order (Weather, Flights, Clock, HSB, Radar), and the
  strip stays hidden on a level orb. That read found the strip's `display:flex` beating
  `[hidden]`.
- **Correction, same day (owner: "the ordering does not work and neither does the
  checkboxes").** The fake bench above proved nothing about the form: the page posted with
  `URLSearchParams`, which writes the commas as `%2C`, and `orbfake` decoded them
  (`url.ParseQuery`) where the device's `httpd_query_key_value` decodes nothing. On Gold
  `order=a%2Cb` is one unknown slug: the owner's order falls back to slot order with no error,
  so a drop snapped back; `apps=a%2Cb` puts nobody in the rotation, so only a first box (no
  comma) ever held. The ▲ ▼ list before §62 posted the same way and was as broken. The page
  now spells the body by hand (slugs and digits need no escaping), `orbfake` reads forms raw
  (`rawForm`), and its carousel test posts encoded commas and expects the device's answer.
  Benched on Gold through the page with real mouse events: Radar dragged from last to first,
  and Gold answered radar first; three boxes clicked, Gold answered those three in the
  rotation; one unticked, Gold answered two. Gold's carousel was then put back as it was.


### 62.2 Users stuck on FORMAT 3 apps after v1.2.32 — 2026-11-08

**Owner, 2026-11-08:** users report the apps are "wrong format". The v1.2.32 release's apps are
the tree's, byte for byte (the released hub's seed compared with `cmp`), and FORMAT 4 as the
firmware reads. The fault was the hub's upgrade of its own library:

- `seed.go`'s `appIsNewer` read the library's old copy with today's parser, which refuses
  FORMAT 3, so "is newer" answered no and every v1.2.16 shelf app stayed. Replayed with the
  released binaries: v1.2.16 seeds four FORMAT 3 apps, v1.2.32 keeps them and adds only Radar.
  Those rows had no Install or Update, only "Remove from card". Now an older FORMAT
  (`orbnet.AppFormatOlder`: right magic, older format word) is superseded by the shipped copy,
  whether the hub placed it or it predates the ledger; a file that is not an app stays.
- A re-flashed orb's setup died on "writing clock to the card: rejected: app format 3; this build
  reads format 4": the library still held the old clock. An install run now sends the copy
  compiled into the hub when the library's is an older FORMAT, and says so.
- A card copy the dial refuses only for its FORMAT ("app format N; this build reads format M")
  no longer stops a plain Install: the library's bytes go over it. Any other refusal still does.
  The Apps face shows such a copy amber, "for older firmware · Update replaces it".
- The floor's refusal no longer names FORMAT 3: "this orb runs firmware X, and these apps need
  v1.2.30 or newer: update its firmware first".
- Recovery on a released v1.2.32 hub: Restore bundled apps (checked on the released binary from
  the broken state: all four refiled as FORMAT 4), reopen the orb so its stamp is fresh, then
  Update on each app.
- Tests: `TestSeedReplacesAnOlderFormat`, `TestAnOlderFormatCardCopyIsReplaced`,
  `TestAnOlderFormatLibraryCopyIsNotSent`; each fails with its fix removed.

## 63. Apps and themes land live: every add and remove, no reboot — 2026-11-09

The owner's rulings, the whole table (2026-11-09). Each case happens on the dial at once,
with no reboot of the orb.

**Apps**

| case | what happens |
|---|---|
| added | it is installed, loaded and lands on the glass at once |
| deleted, not on the glass | it leaves the carousel and its engine is freed |
| deleted, on the glass | the dial moves to the next app in the carousel order, then as above |

A delete is the uninstall: the `.orbapp` stays on the card for a reinstall, and "Remove
from card" stays its own press.

**Themes**

| case | what happens |
|---|---|
| added, its app installed | chosen and worn; on the glass the app's look changes now; its carousel preview refreshes |
| added, its app not installed | filed on the card (and chosen for later); the hub says the app is not on this orb and offers to install it, which runs the app install |
| removed, worn, app on the glass | gone; the app wears its next theme now; the dial and its carousel preview refresh |
| removed, worn, app off the glass | gone; the app is given its next theme; its carousel preview refreshes |
| removed, not worn | deleted, nothing else |
| removed, its app not installed | deleted (its choice with it) |

**The next theme** (owner): the app's shelf default theme if it is on the card; otherwise the
theme for that app most recently added to the card; with none left, its plain face.

**How** (built on §6.x of theme-cache-plan and the in-place restart, `orb_wasm_restart`):
an app decides at `orb_init` what its theme gives it, so every theme landing restarts the
app's engine in place, and every app install loads its module live instead of rebooting.

## 64. The ring, a pomodoro, and the eight looks everywhere — 2026-11-11

Issue #11 (a pomodoro timer, "ideally … an overlay ring"). The owner's rulings, 2026-11-11.
`docs/app-design-rules.md` is the standing rule book these join; this section is the ledger.

### 64.1 The ring is the OS's, and any app may set it

- **Drawn by the OS over whatever is on the glass**, the way the copy arc is
  (`main/display/orb_edge_arc.c`, theme-cache-plan "Edge arc"): stamped into each DMA tile as
  it leaves, never in the mirror, so `/fb` cannot see it. An app never draws it; it only
  says what the ring should be. That keeps "nothing off the glass" (theme-cache-plan, "Nothing of an app's display runs off
  the glass"):
  an app off the glass sets the ring from `orb_service`, which draws nothing itself.
- **Generic, not the pomodoro's.** One import for every app: a fraction (0..1000, clockwise
  from twelve), an **arc** colour and opacity, a **track** colour and opacity (opacity 0 = a
  bare arc), and an **effect**: steady, flash, or breathe, with a period. A clear takes it
  away. Opacity is a real blend over the glass, not an overwrite.
- **Breathe is slow only** (owner). Its cost is a band of rows re-sent each step over a live
  app, so the OS caps it: a long period and a few steps a second, whatever the app asks.
  Flash changes the ring twice a period and is bounded the same way.
- **One ring on the glass; the latest caller owns it** (owner). The OS keeps each app's last
  ring (one small record per installed app) and shows the most recent; when that app clears
  or is uninstalled, the next most recent shows again.
- **A cap, `ring`**, declared in app.json like the others: declaring it is the consent (D19),
  and the owner revokes it per app in the app's Permissions sub-menu (§58.5). A revoked or
  undeclared app's calls answer a refusal and its ring goes.
- **The copy arc wins.** While a card copy runs (the dial is frozen, theme-cache-plan "Edge
  arc"), the copy's progress is the rim; the app's ring returns when it ends.
- Not on the untiled fallback, like the copy arc. `/status` names the ring's owner and state,
  since `/fb` cannot show it.

### 64.2 A colour setting

Settings gain a `color` type (§57.2): stored as `0xRRGGBB` in a C9 int; the hub shows a
colour picker, the dial steps a fixed palette of named colours (and shows a hub-set colour
outside the palette as "custom"). Opacity needs no new type: an `int` 0..100 with unit "%".

### 64.3 The pomodoro app (`apps/pomodoro`)

- **Phases:** focus, short break, focus, … for N focuses (default 4), then a long break, then
  again. Settings: focus length (default 25 min), short break (5), long break (15), focuses
  before the long break (4), start the next phase on its own or wait for a press, a chime at
  each change (cap `sound`), the ring on or off, its opacity, and a colour for each state.
- **The knob** (owner): **press** starts, pauses and resumes (and, with a phase over and
  waiting, starts the next). **Turn** changes the current phase's remaining time, a minute a
  click (a fast spin, more); it is a value dial (app-design-rules "Two kinds of dial"), so the
  change stays and nothing returns on idle. **Press-and-turn** moves between phases:
  clockwise to the next, anticlockwise back to the start of this one (or, at its start, the
  one before); like radar's zoom it lands on the let-go. **Hold** is the OS's.
- **The ring** shows the phase draining over any app: a colour per state (focus, short break,
  long break), paused breathes, a phase over and waiting flashes. Off, it clears.
- **It runs off the glass**: the countdown lives in `orb_service` against the wall clock, the
  ring and the chime come from there, and the phase and its end time survive a reboot or an
  in-place restart (§63).
- **Its face is a theme** like every app's, with an editor that starts from the eight looks
  (64.4) and a shelf default (Scope), per the kit (theme-editor-kit-plan).

### 64.4 The eight looks, with nothing borrowed

Weather, radar and flights already start from the same eight looks under one name each
(flights-map-plan §6 "One look set", radar-plan "all eight looks in every app"). The owner wants the
gaps closed too, not just the names:

- Weather's Silver and Sectional get **their own icon packs**; today they borrow Brass's
  (engraved) and Station's (pictogram), against weather-plan ruling 6 ("packs are never
  shared").
- Flights gets **Station and Sectional plane families**; it has six families today.
- The stale old names go (weather Scope's match note "Flights · Modern", rebake_shelf's
  docstring "Modern"/"Radarscope").
- The pomodoro starts from all eight.

### 64.5 Flights' zoom turns like radar's

Press-and-turn in Flights now runs clockwise closer, anticlockwise wider, as radar's zoom
does (owner, 2026-11-11); it ran the other way because the two ladders are ordered from
opposite ends. The rule for every app is in app-design-rules: clockwise is closer, more, later.

### 64.6 The pomodoro's owner answers — 2026-11-11

On the pomodoro design's owner questions (the pomodoro design, now in orb-apps (private)):

- **A chime volume, as a share of the master.** A setting `0..100 %` of the OS volume: the
  chime can only be quieter than the master, never louder.
- **No chime without a theme**, as the design chose.
- **Waking the glass is a setting.** "Wake the screen at each change", the owner's choice.
  The OS has no way for an app off the glass to wake a dimmed glass today: `orb_power_request`
  only holds the glass awake while the app is on it (`svc_power_request`, revoked on leave).
  So the pomodoro needs the smallest OS addition: a one-shot wake an app may ask for from
  `orb_service` under cap `power`. It lights the glass for a few seconds, takes nothing from
  the app on the glass, and respects the OS's quiet hours. It is §55's "wake" without the
  rest of §55.
- **The digits keep the theme's ink**, as the design chose.
- **No kitchen-timer mode**, as the design chose (`focuses = 1` is closest).
- **Every look has a header row**, New included. The press-and-turn choice is always shown
  there, with no fallback.

### 64.7 Colours are the theme's; the ring gains a direction and a start — 2026-11-11

- **Ring colours are theme bakes, not settings** (owner). The pomodoro's per-phase ring colours
  are baked by its editor into the theme's values (`orb_stage_values`, radar-plan §2.11), like
  every other colour an app draws. So §64.2's `color` setting type has no user and is
  withdrawn: it is not built.
- **The ring takes a direction and a start** (owner): clockwise or anticlockwise, and the angle
  on the rim where the arc begins (default twelve o'clock, clockwise). They ride the ring
  record's reserved bytes, so the API keeps one call.
- **The pomodoro's looks are redesigned by Claude, not the worker** (owner): each look is a
  timer from its world, not a clock; no scale that names minutes the ring does not keep; digits
  of one width, so the time never shifts; furniture kept inside the rim, so the OS ring stands
  alone at the edge.
- **Design and audiovisual work stays with Claude** unless the owner asks for it to be
  delegated (looks, art, icons, colour, type, sound). The local worker builds the plumbing.

### 64.8 The pomodoro's chimes: generated, and the owner's own — 2026-11-11

- **Ring opacity stays a setting** (owner).
- **Several chimes, each made by a sound generator**, the way the clock's editor makes its
  voices (`apps/clock/editor/sound-engine.js`: synthesized in code, so the editor carries the
  recipe rather than WAVs). The first batch is generated. Each look has its own chime, and an
  author can pick any of them.
- **An owner's upload is a choice too**: a short sound file the editor converts to the theme's
  format (ADPCM, §52), as the clock's upload already does.
- **Both ride in the theme**, as every theme sound does (cap `sound`). They play at the chime
  volume, a share of the master (§64.6), and stay above 350 Hz, because the speaker is a 2 W
  micro speaker.
- Apps are atomic, so the pomodoro does not borrow the clock's engine. **The generator and the
  upload live in the shared editor kit** (owner), like the colour picker: one sound pane in the
  kit that any app's editor can offer, with the generated voices and the owner's upload. The
  pomodoro is its first user. The clock keeps its own engine until it is moved onto the kit as
  a separate job.
- **The ring's direction and start are pomodoro settings** (owner): `ring_dir`, an enum
  (clockwise, anticlockwise; default clockwise), and `ring_start`, an enum (top, right, bottom,
  left, i.e. twelve, three, six and nine o'clock; default top). With ring on/off and opacity,
  the visible settings number 12, and the hidden state fits in the remaining 4 of the loader's 16.

### 64.9 The owner overrides the ring colour; every theme gets an overlay colour — 2026-11-11

- **The ring colour can be overridden** (owner), separately on the pomodoro's own glass and
  over other apps. That makes two pomodoro settings of the `color` type with named specials
  (§64.7's withdrawal is reversed: the type is built, with specials):
  - `ring_col_here`: From the look (default), or a colour;
  - `ring_col_away`: From the look (default), Match the app, or a colour.
  
  A chosen colour is one colour for every phase; the effect (steady, breathe, flash) still
  tells the state.
- **Every theme carries an overlay colour** (owner): the colour the OS draws its overlays in
  over that app. Each app's editor sets it with the kit's colour picker, and each look's default
  is its own accent. The OS reads it from the theme the app on the glass wears. "Match the app"
  draws the ring in it, and the copy arc and later §55's blips may use it too. **Every themed
  app**: the clock, radar, weather, flights and the pomodoro. A theme without one (baked before
  this) falls back to the overlay's own colour.
- **Visuals are decided, so implementation is delegated** (owner).
  The pomodoro's looks spec and its working sketch (both now in orb-apps (private))
  (the furniture drawn in canvas, the chime recipes in WebAudio) are the reference the editor and
  the kit sound pane are built to.

### 64.10 The pomodoro's turn, found on Bronze — 2026-11-11

- **A running phase's turn keeps the seconds; a stopped one's drops them first** (owner).
  Running, a click adds or takes a minute (12:34 → 13:34). Stopped, paused or waiting, the
  seconds go first, then the minute moves (12:34 → 13:00, or 11:00): a time being set reads in
  whole minutes.
- **While press-and-turn moves, the face shows the phase the let-go would land on**: its time,
  name and dots, not only the header (owner). The ring stays on the live state until the let-go.

### 64.11 Rim lanes: the ring sends only itself — 2026-11-11

- **The owner found the slow breathe poor** (steppy at the 2 Hz grid, slow at the 4 s floor).
  The cost was never the ring's 10k pixels but the rows they sit in: the flush keeps one dirty
  span per row, and a ring has a sliver at both ends of nearly every row, so a ring step re-sent
  ~216k pixels.
- **Ruling: rim lanes.** A ring-only refresh sends the band itself as narrow windows (left and
  right slabs, short spans across the top and bottom), blended from the mirror, aligned to the
  CO5300's even-column rule, timed into a blanking window. Breathe, flash and the draining arc
  then step at up to ~25 Hz. "Slow breathe only" (§64.1) is relaxed accordingly: the period floor
  becomes a design number of the slice, measured on Bronze.
- **The ring's direction and start** (§64.8) ride in the same slice. The overlay slice left the
  record's `match` byte and `_r1` as they were (its amendment 1 was not built), so `flags`
  (MATCH 0x01, CCW 0x02) and `start` land with the lanes' new stamp geometry.

### 64.12 The ring's alerts are opaque on black — 2026-11-11

- **The owner, on Bronze:** a breathing or flashing ring blended over a busy app at the ring's
  opacity "is lost". An alert must be seen.
- **Ruling: a backed ring.** A ring record may ask for a black track (`flags` BACKED 0x04): the
  whole rim band is drawn black, and the arc on it at full opacity, whatever the opacity byte
  says. Breathe then fades the colour toward black and back (never into the app beneath), and
  flash switches between the colour and black. The lanes already cover the whole band, so a
  backed ring costs no extra pixels.
- **The pomodoro backs its alerts only:** flash (a phase ended, waiting for a press) and breathe
  (paused). The running drain keeps the owner's `ring_op`, so it stays quiet over other apps.
- **Measured before the change (Bronze, v1.7.0+3bddfb6):** radar 16 fps with no ring, 17-18 fps
  with the ring flashing (+0.7 M px/s); the clock's own face draws at 6 fps with or without it,
  the same on the pre-lanes firmware.

### 64.13 A press anywhere can go to the timer — 2026-11-11

- **The owner:** leaving an app to reach the pomodoro just to start the next phase is a chore;
  let the press reach the timer from any app, as an option.
- **Ruling: the OS lends the press.** An app may claim the knob press while it is off the glass
  (`orb_press_claim(on)`, under a new cap `press`, declared in app.json and shown on the
  Permissions page like any other). While a claim stands, a press on whatever app is on the glass
  goes to the claimant instead, read by its `orb_service` (services take no events today, so
  the slice designs the delivery, e.g. a polled `orb_press_lent()` count), and that app never
  sees it. Turn and press-and-turn stay with the app on the glass, and hold stays the OS's. One
  claimant at a time, latest caller wins, as with the ring (§64.1); a claimant uninstalled or
  faulted loses its claim. The OS confirms a lent press with a short pulse of the claimant's
  ring, so the press is seen to have gone somewhere.
- **The pomodoro's setting `press_any`** (Off / When it's calling / Whenever it runs, default
  Whenever it runs, by the owner's ruling of 2026-11-12 after using it on Bronze; first ruled
  When it's calling): calling = a phase has ended and the ring flashes for a press, which then
  starts the next phase; whenever it runs = also while a phase runs or is paused, where the
  press pauses and resumes. The pomodoro claims and drops the press as its state moves; on its
  own glass it handles the press as it always has.
- **This bends the knob rule that the press is the app's** (app-design-rules.md § The knob): the
  rule now names the one exception, an app the owner has let borrow it.

### 64.14 A turn never passes the setting — 2026-11-11

- **The owner, on Bronze:** with a 5:00 short break, a turn reached 30:00 (the setting's own
  maximum), and the ring rescaled oddly past 5:00; paused, a turn to 30:00 "messes up the ring";
  running at 1:48 a turn down stopped at 1:00 where 0:48 was meant.
- **Ruling (as amended the same day): a turn can always bring the time left back to the
  phase's setting, however much has run, and never past it.** The ring is left over the setting,
  so its full circle is always the setting and it never rescales. Running, a turn keeps the
  seconds (1:45 -> 0:45). Stopped, paused or over, it snaps to the whole minute in the turn's
  direction (1:48 -> 1:00 or 2:00; 12:34 -> 12:00 or 13:00). **Down runs to 0:00 and stops there,
  paused** (1:45 -> 0:45 -> 0:00), and can be turned back up from there. A press at 0:00 starts
  the next phase at once, with no chime and no wait: the owner is driving it. A paused 0:00
  survives a restart. A clamp never moves the time against the knob. A phase that is over,
  turned up, has that time again and waits paused for the press. (Withdrawn the same day: spent +
  left never past the setting, and a minute's floor.)
- This replaces §64.10's turn ceiling (the setting's maximum).

### 64.15 The ring holder keeps its theme; the ladder's end is Reset — 2026-11-11

- **The owner:** a running pomodoro should not let its theme be evicted; and there seemed to be no
  way to turn the pomodoro off, its ring always showing.
- **Ruling: the app holding the OS ring keeps its display art**, as the app on the glass does
  (any ring holder, not only the pomodoro): the pool's display reservations pass it as `keep`.
  Voice banks were never evicted, so chimes were never at risk.
- **The off switch already existed and is now named:** press-and-turn anticlockwise to the end of
  the ladder reads **Reset**; letting go lands the cycle's first focus, stopped, and a stopped
  phase clears the ring.

### 64.16 The looks hold as families across the apps — 2026-11-12

- **A cross-app review** (every look baked in clock, weather, radar, flights and the pomodoro,
  side by side) found the eight looks mostly coherent, with four breaks. The owner's rulings:
- **The clock's Sectional is the chart**, as the other apps wear it: a new `chart` dial surface
  (the 46 px blue grid, the dashed magenta line, the magenta edge band), no case and no glass.
  The clock otherwise keeps its own watch designs; only Station and Sectional share the eight
  names, and Station already matched.
- **A plane's colour is its altitude**, so each look carries its own seven bands inside its
  palette (flights `LOOK_BANDS`), low bands warm and high ones cool in every look, never bland.
- **Radar's rain is toned to every look**, not only the dark ones: Paper's inks, Station's
  toned broadcast ramp, Sectional's chart tints and magenta, Silver's steel to white with a
  warm core; the light-to-heavy order always reads.
- **Small lettering is capitals** in every look (radar Paper and Brass, weather Paper).
- **The pomodoro may differ from the pack at its rim**: the ring is an OS overlay there.

### 64.17 The lent press is a double press — 2026-11-12

- **The owner, after using press anywhere on Bronze:** borrowing the single press takes a
  gesture away from every app while the timer runs. Map the ring's action to a double press
  instead, so the three gestures apps claim (press, turn, press-and-turn) never change; the
  single press arriving a little later while the pomodoro runs is an accepted trade.
- **Ruling:** while a claim stands and its claimant is not on the glass, a bare press is held
  for `ORB_TAP_WINDOW_MS` (450 ms; first 300 ms, too short for a hand on this switch). A second press inside the window goes to the claimant (the
  ring pulses); no second press and the held press reaches the app as its ordinary single
  press. A turn or press-and-turn first delivers a held press, then itself; a hold, a carousel
  or an app switch drops it. With no claim, nothing is delayed. On the claimant's own glass its
  presses are immediate. The machine is pure C in `orb_press.c` (`orb_tap_*`), host-tested
  with mutants, the counter's wrap included.
- The knob rule's exception (app-design-rules.md) now names the double press.


## 65. Internal RAM under the network stack — 2026-11-16 (Gold, OS v1.8.2)

### 65.1 What was asked, and the comparison that answered it

The IDF move to v5.5.6 (for the CMD59 retry, radar-plan §7.11's bundle) looked like it cost
internal RAM: static D/IRAM +6,792 B over v5.4.0 (`idf.py size`, same tree), and one Gold
reading of 1,224 B internal low-water against v5.4.0's 6,947 B. Tuning v5.5.6's new
`*_IN_IRAM` options recovered 728 B at most (`I2C_MASTER_ISR_HANDLER_IN_IRAM`; the RTC and
REGI2C ones are re-selected by other options, the rest need `SPI_FLASH_AUTO_SUSPEND`).

The 6,947 B was a short run that caught no fetch. The same tree built three ways, 15 minutes
each on Gold with radar on the glass:

| IDF | static D/IRAM | internal low | DMA low |
|---|---|---|---|
| v5.4.0 | 211,831 B | 2,315 B | 1,227 B |
| v5.4.4 | 215,167 B | 1,831 B | 459 B |
| v5.5.6 | 218,607 B | 1,224 B | 620 B |

The low is not the IDF's: every version runs near empty once fetches start, and v5.5.6 costs
~1 KB of it, not 6.8. v5.5.6 stays.

### 65.2 Who sets the low

A heap hook (`CONFIG_HEAP_USE_HOOKS`, scratch build only, since removed) recorded every
internal allocation that set a new all-time low, with task and backtrace. All of them were
the network stack: 1.7 KB Wi-Fi RX buffers (`wDev_ProcessRxSucData → esf_buf_alloc_dynamic`)
and lwIP's references to them, TCP send segments (`tcp_write → tcp_pbuf_prealloc`, 1.5 KB),
and hardware AES-GCM bouncing a PSRAM TLS record through 1.6 KB of internal DMA RAM. One run
went to 792 B. Two mechanisms make it so with `SPIRAM_TRY_ALLOCATE_WIFI_LWIP` off (a ruling
kept, sdkconfig.defaults): lwIP holds a received Wi-Fi buffer by reference until the socket
is read, so a connection pins up to its TCP window; and everything sent is copied into
internal segments until acked, up to the send buffer.

### 65.3 What changed

- **TCP window and send buffer 5,760 → 2,880** (2 segments). OTA upload 27.3 → 29.9 s; the
  owner ruled slower firmware and theme uploads acceptable, everyday operation never moves
  bulk.
- **Wi-Fi static RX buffers 6 → 4.** The only Wi-Fi count that reserves memory (1.6 KB each,
  internal DMA, held from `esp_wifi_init`); the dynamic RX/TX caps return nothing at idle
  and the hook saw bursts of 3 under their 12. The old comment's history was backwards
  (bafcd4e trimmed, fa5e955c dropped the trim as an LVGL misdiagnosis, 3d114422 restored it
  unmeasured); sdkconfig.defaults now records it.

15-minute radar runs on v5.5.6: 4-segment window 792 / 2,504 / 1,360 B internal low (three
runs); 2-segment 4,368 B (172 B DMA), but 1,772 B (912 B DMA) after ~40 minutes; 2-segment
with 4 static RX 6,736 B (744 B DMA), ping loss 0.8 % of 250, OTA 31.8 s, no missed poll.

### 65.4 `/api/v1/status` is the hub's, `?full=1` the bench's

The status body was 3,133 B, 59 % the apps ledger, and the hub decodes 16 fields of it
(`orbnet.Status`); every byte sent is copied into internal segments. The plain read is now
those fields plus `epoch`, the Wi-Fi reason pair and the reset pair (~360 B); `?full=1` is
the old body unchanged. The fake mirrors the split, `TestSlimStatusCarriesWhatTheHubReads`
pins it against `h_status`, and the bench scripts that read debug fields ask for `?full=1`
(`heap_watch.py`, `idle_watch.py`, `orb_watch.py`, `scan_preview_stress.sh`,
`store_check.sh`).

### 65.5 The radio task overflowed on a requested AP

Testing the static RX trim found `POST /api/v1/wifi/ap` on a connected orb overflowing the
3 KB `orb_net` stack inside the promotion to APSTA ("stack overflow in task orb_net", panic,
reboot, no AP). Not the trim and not v5.5.6: v5.5.6 at 4 and 6 static RX, v5.4.0, and
**v1.8.1 as shipped** all did it. Nothing in the hub or the config page sends that open (the
page only closes), which is why it went unseen; the rescue open after 8 refused
associations runs the same call on the same task and likely overflowed too (not
reproduced). The task now has 4 KB, paid by §65.3's static RX return; headroom after a
connected AP open measures 748 B (the open needs ~3.35 KB). Verified: connected open and
close 3/3; a forced provisioning boot (`/api/v1/reprov`); and a blank boot, both NVS
partitions erased (full RF calibration), the 2026-10-27 case where +1 KB here once starved
the SoftAP — AP up, AP → APSTA, boot scan of 5 networks, no `alloc eb`. Gold's two
partitions were backed up twice (identical) before the erase and written back after,
verified byte for byte.

### 65.6 Owner ruling: the hotspot is a setup mode

The SoftAP exists only for provisioning (no stored network) and rescue (stored network
refused). In that mode nothing else needs to run: the apps, the clock and their memory can
be down and freed, and the glass shows a QR code to join the hotspot. Built in v1.8.2, §66.

### 65.7 Still open

- A long run (overnight, hub up) of §65.3; one 15-minute run per setting is thin, and the
  2-segment number already drifted from 4.4 to 1.8 KB over 40 minutes before the RX trim.
- Gold's quiet spells: HTTP unanswered for seconds to minutes with no reset, seen under the
  lowest lows. Not proved to be refused buffers.

## 66. The setup boot: the hotspot is a setup mode — 2026-11-16 (Gold, OS v1.8.2)

`docs/history/provisioning-first-plan.md` (2026-10-29) designed this and was never built;
§65.6's ruling revived it. The owner chose its P1 and P3 for v1.8.2, phone-only (P2, a
knob keyboard for the passphrase, is not built), rescue by reboot, and the manual open
removed.

### 66.1 Rulings

- **The AP exists only in a setup boot**: no stored network (provisioning), or a requested
  or rescue session (`/api/v1/reprov`, or §66.3). Nothing opens it beside a running dial.
- **A setup boot starts nothing of the dial.** `app_main` asks `orb_net_setup_boot()` (the
  RTC intent word, peeked, and the stored SSID) right after the panel comes up; a setup boot
  runs the panel, the knob, the radio and `main/setup/setup_view.c`, and returns. No theme,
  no apps, no services, no carousel, no card, no sound, no idle dim, and its own LVGL loop.
- **One door out: a lease.** The provisioning page's Done (or the lease hold timer) closes
  the AP, and closing it in a setup boot reboots into the normal branch.
- **The persistent AP-only mode is deleted** (`CONFIG_ORB_NET_AP_ISOLATED`, `MODE ap`, the
  `c-ap` state). A board that stored `mode=ap` has it cleared once at boot, logged.
  `POST /api/v1/wifi/mode` stays as an answer: `ap` 409 "the orb is a network device; the
  AP-only mode is gone", `sta` a no-op 200.
- **`POST /api/v1/wifi/ap` closes only.** An open is 409 "the setup hotspot opens only when
  the orb has no working network". `CONFIG_ORB_NET_AP_MANUAL_S` is gone.

### 66.2 The screen

Black glass; the AP's SSID at 28 px above, a QR of `WIFI:T:nopass;S:orb-XXXX;;` (the ZXing
Wi-Fi code; the AP is open, nothing secret in it) at whole-pixel modules within 224 px,
"Scan to set up this orb" and "hold for http://192.168.4.1/" below. Holding the knob swaps
the code to the page's address and back. Two minutes untouched blanks the glass (AMOLED
black is off); any turn or press wakes it, and the first event only wakes. The captive
page's DHCP option 114 is set by the setup boot (it used to live in the runtime open).

### 66.3 Rescue

Eight consecutive refused associations (`CONFIG_ORB_NET_AP_RESCUE_FAILS`) in a normal boot
arm the RTC intent and reboot into a recovery setup boot, which keeps the stored network as
its fallback; its sojourn (`CONFIG_ORB_NET_PROV_SOJOURN_S`, 600 s) reboots back into the
normal boot without the intent. An outage therefore alternates a normal boot that retries
with a setup boot that offers the phone door; neither can loop into itself.

### 66.4 Bench (Gold)

- Normal boot (stored network): unchanged, dial and radar.
- Forced setup boot (`/api/v1/reprov`): setup screen 1.29 s after reset, AP with option
  114 at 1.40 s, AP → APSTA and the boot scan at 4.2 s; no theme, app, carousel or clock
  line in the log. Glass blanked at 121 s. The sojourn rebooted it into the dial at 600 s.
  (The first build waited 6 s for the dial's frame counter before starting the radio;
  a setup boot now starts the radio first.)
- `wifi/ap` open → 409, `wifi/mode` `ap` → 409, `sta` → 200, the station untouched.
- End to end by the owner with a phone (2026-11-16): the camera read the glass's code first
  time and offered the join, the setup page opened by itself after joining, the network
  and passphrase were entered there, and Done took Gold straight to the dial on its stored
  name and zone. Nothing on the glass was hard to read.
- Not yet: the rescue path from real refusals (it needs a router that refuses the orb).

## 67. The orb's own page is its settings — 2026-11-16 (Gold, OS v1.8.2)

### 67.1 Rulings

- **`/` on a connected orb is the settings page** (owner: the old page was "deeply out of
  date"; serve "the options menu of the Orb including the app options"). A setup boot (§66)
  still serves the provisioning page at `/`; one handler picks by `s_setup_boot`.
- **The old pages are retired**: `/timezone` (the zone follows the home location since
  2026-11-01), `/themes` and `/apps` (Orb Manager's). Their routes, HTML and the hub's
  allowlist entries are gone; the provisioning page's success screen links the settings.
- **Plus codes are gone** (owner: "there is no way users will enter those"):
  `orb_geo_olc_decode`, `/api/v1/home?code=`, `{"code":…}` on POST, and the hub's search
  boxes. A location is a city, coordinates, a map pin or the browser's position.

### 67.2 The page

`main/net/settings.html`, embedded by the build (`EMBED_TXTFILES`), ~20 KB, no cache, no
browser storage. In order: the orb's name (editable, `/api/v1/name`), firmware and address;
**Display** (dim after idle, timeout; the new `GET/POST /api/v1/display`, the dial's
DISPLAY page); **Units** (`/api/v1/units`, orb_units.c's keys); **Sound** (volume,
`/api/v1/sound`); **Location** (read-only: the place and zone, set on Orb Manager's map);
**Apps** (each installed app's declared settings shown off the dial, `show` hub or both,
drawn from `/api/v1/apps/settings` and written through `/api/v1/apps/cfg`: int, enum,
toggle, multi, colour with specials, text, secret; a place is read-only); **Wi-Fi** (signal,
and "Set up again", which is `/api/v1/reprov`, a setup boot). Themes, installing apps and the
map stay Orb Manager's. The URI table is at 70 of its 72.

### 67.3 Bench (Gold)

`tools/host_settings_page_test.py` parses the script, finds calls to undefined functions,
and pins every door against the URI table (its two mutations bite). In real Chrome driven
over CDP at a 390 px phone viewport: no horizontal scroll with the page or an app open; the
name, display, units and location read back right; Dim off/on, speed to knots and back, and
Pomodoro's chime toggle both ways each landed on the orb and were checked on the API; every
app's settings drew (Pomodoro's 15 shown, Flights' secret row). The hub's suite carries
`/api/v1/display` in its allowlist and fake.

### 67.4 Locations from the phone (owner, 2026-11-16)

Home and places 1-3 are set on the page too. Each editor proposes a point from a city in the
orb's own table (new: `GET /api/v1/home?q=`, `orb_geo_city_search`, names or a later word
starting with the query, 8 at most; host_geo_test pins it, 12 mutants), typed coordinates,
or a click on a map; the orb names it and finds its zone (`?lat=&lon=`, stores nothing), and
Set stores it (`POST /api/v1/home`, `/api/v1/places`). The map is Leaflet 1.9.4 over
OpenStreetMap, as on the hub's Home card, loaded from the internet when an editor opens.
**Maps for radar and flights stay Orb Manager's** (owner agreed): the hub builds them in its
browser from vector tiles it fetches as gorb-os through its own proxy, from the Map tiles
source set there, with a 42 KB builder; the page says to open Orb Manager after a change.
A page function named `leaflet` was overwritten by Leaflet's UMD global and hung every map
after the first in a visit; renamed, and the host test refuses a global named leaflet or L.

### 67.5 Themes from the phone (owner, 2026-11-16)

A swipeable carousel per app of the themes on the card (`/api/v1/sd`), the worn one ringed
and first; a tap wears one (`POST /api/v1/sd/bundle?id=`, polled until `chosen`). Previews
come from `GET /api/v1/sd/preview?thumb=4` (new: the plane box-averaged to 116 px, 27 KB,
0.55 s, where the whole deflated disc took 12 s), are fetched only once the section is on
screen, and are kept in localStorage as JPEGs keyed by the theme id with `serial:baked`, so
a re-baked or re-stored theme misses and one gone from the card is pruned (the Cache API is
not offered to a plain-http page). Making themes stays Orb Manager's.

### 67.6 One request at a time

The first build fired eight requests at once and streamed previews behind them; Gold's
internal low fell to 500 B (§65's network buffers, one connection's worth each). Every page
request now waits for the one before it; the low held at 10.9-12.4 KB through the runs.

### 67.7 Bench (Gold, real Chrome at 390 px over CDP)

First visit: 9 of 9 previews in 7.2 s; reload: all from the cache in 1.2 s; a stale entry
refetched and restamped; a theme no longer on the card pruned. Place 1 set to London from
the city search (on the orb with its zone), then removed; Home's map opened a second time
in the visit and a map click was placed ("near Dallas"), Cancel left home untouched;
Pomodoro wore Scope from the carousel and went back to Station. Locations and themes were
restored after.

### 67.8 Maps made on the phone (owner, 2026-11-17)

The settings page makes a location's maps itself: the hub's builder (`maps@1/orbmap.js`,
embedded from the hub's own file and served at `/maps.js`, so the two cannot drift) runs in
the browser, the vector tiles come straight from OpenFreeMap (its TileJSON and tiles answer
`Access-Control-Allow-Origin: *`, checked), each of the six levels is built as the hub
builds it, and the files go onto the card through `/api/v1/sd/write`; maps no location names
are removed and the OS is told (`/api/v1/places/maps`). The page always uses OpenFreeMap: a
different source set in Orb Manager lives in the hub. Bench, Gold, real Chrome: East
Lansing, Lisbon and Budapest, 18 levels from 232 tiles, made and sent in 32 s; Radar and
Flights drew them at once (Győr in its own letters); the internal low held at 11.7 KB.

Beside it, every map app now shows **no map** for a location whose maps are not on the card,
never the last one it drew (owner: "if a location has no map loaded yet, remove the home
location's map"). Radar kept its home view open and drew it under "No map yet"; Weather left
home's map on its layer after a failed render; Flights cleared on a failed render but not on
a refused open. Radar, Flights and Weather v1.8.1; checked on the glass at two places with
no maps and at home.

### 67.9 A Phone card in the carousel (owner, 2026-11-17)

To find the orb from a phone without knowing its address, the carousel carries a Phone card
beside Settings (apps…, Phone, Settings), drawn by `tools/ui_icons` like the gear: a steel
phone with amber QR finders on its screen. It is a strip item with no registry row, as the
gear is, so no app index moves. Choosing it opens the menu's `PG_PHONE` (appended to the
page enum: stored page numbers keep their meaning; not restorable): the settings page's QR,
the address under it, "scan with a phone on this Wi-Fi", and one row whose press leaves for
the app it came from. The router reaches it through `orb_app_open_phone()` (the registry
names the views, host_menu_test). Bench, Gold: hold, turn to Phone, open: "strip: opened
phone", the page drew, a press returned to Radar.

### 67.10 A stalled phone must not pin the orb's RAM (owner, 2026-11-17, Gold)

The settings page open on two phones and a laptop at once, with refreshes and theme wears,
left Gold unable to send: replies of one small segment (the slim status) went out, anything
larger sent its header and stopped, 1400 B pings were lost while 56 B ones passed, and the
page spun. Weather stopped painting its forecast and sunrise in the same state; after a
reset everything drew.

Reproduced on the bench: six connections that ask for a large reply and never read (a phone
that locked mid-load) took 1400 B pings to 100 % loss and the web task off the air, and
releasing them brought both back at once. Each stalled connection holds what was queued for
it, up to the send buffer (2,880 B), in internal RAM; six held ~17 KB of the ~22 KB free.
A phone that leaves Wi-Fi never closes, so lwIP retried it for minutes (12 retransmissions,
the RTO doubling). Forty plain reloads and twelve theme wears in a row did not reproduce it:
it needs peers that stop acking, which phones do when they lock.

- **A stalled send aborts its socket on close.** Every httpd session gets a send override
  (`net_sock_open`, `net_send`): a send that times out arms `SO_LINGER {1, 0}`, so the close
  httpd makes next resets the peer and frees the data at once. A normal close is untouched,
  so a `Connection: close` client still gets the end of its reply.
- **httpd's send wait 5 s -> 2 s**, so the one web task gives a stalled peer up sooner.
- **`LWIP_TCP_MAXRTX` 12 -> 6**, so an orphaned connection is dropped in under a minute.
- **The page and the map kit are served gzipped** (built with `mtime=0`): 46 KB -> 14.9 KB and
  42 KB -> 13.7 KB, a third of the segments a stalled peer can pin. The page loads in 0.08 s.

After: the same six stalled connections held for 30 s, 1400 B pings 0 % lost throughout, the
status door back within ~12 s (six stalls at 2 s each) and answering from then on.

### 67.11 Two tabs, one app at a time (owner, 2026-11-21)

The owner: "all the settings in a collapsed accordion or on tabs, and the themes on a carousel,
one app at a time. Otherwise things are just stupid busy" — and the gallery's page "under the
same theme section, outside of the settings area, since managing the photos is kind of its theme".

- **Two tabs under the orb's name: Themes and Settings.** Themes opens first; the open one rides
  the address (`#settings`), so nothing new is kept in the browser.
- **Themes is a carousel of apps, one pane an app**, swiped on a phone, stepped with the arrows,
  the dots or the arrow keys, opening on the app on the dial. A pane is the app's themes as a
  grid of discs (tap to wear, as before), its title saying what it wears and whether it is on
  the dial. Its previews are asked for when its pane is shown, ahead of the rest.
- **An app's own page opens from its pane**, not from its settings: an app with no theme on the
  card has a pane only for its page. The gallery's says its photos are its look, with Manage
  photos; the Settings tab's app folds keep only settings.
- **Settings is one accordion, every fold shut at load:** Display, Units, Sound, Locations, Apps
  (each app a fold inside, as before), Wi-Fi.

Bench (headless Chromium, 390 px and 1100 px, against Gold): the page 845 px tall where it was
3,626, no sideways scroll, no console errors; swipe, arrows and keys move the pane and the dots,
a redraw keeps the pane in view, the gallery's pane opens its page. host_settings_page_test pins
the tabs, the shut folds, the panes and the page box (77 checks, each new one seen to fail).

Later the same day (owner):

- **Orb Studio's colours, light and dark** (the Clock Bench tokens: paper `#f5f5f4`, ink
  `#2a2622`, terracotta `#a65e3f`; dark paper `#141210`, ink `#f2ede3`, brass `#cba36a`), its
  3 px controls and soft shadow. **The page follows the system**; a System / Light / Dark switch
  in the header overrides it for this browser (stored only when not System, set in the head so
  the page never draws in the other scheme first).
- **The dial's app order is on the page** (Orb Manager's drag list, §59): Settings, Apps, Order,
  Arrange, a step up or down at a tap, saved at each step. The app folds and the theme panes
  follow the dial's order.
- **A form's commas go as they are.** The page spelled `order=` and the rotation's `apps=` lists
  with `%2C`, which the orb's form reader does not decode, so neither list ever matched an app
  from this page (the rotation's apps since §68). `postForm` now sends commas whole.
- **No "use my location"**: a browser gives a position only to a secure page, and the orb's is
  plain http on the LAN (on a PC too: refused, "Only secure origins are allowed"). Orb Manager can
  because it is localhost. Search and the map stand for it (owner: "map and city address will
  suffice").
- **The gallery's page wears the same colours** (owner: "the gallery app's page also match the
  same look"). Sandboxed, it has no storage of its own, so it follows the system unless the orb's
  page opened it with its choice (`#look=light|dark`, added by the page box's Manage photos).
- **Orb Manager's orb controls move here** (owner: "migrate into the PWA"): a sound test (the
  orb's own chime) in Sound; Restart in a new Orb fold; Remove a theme in each app's pane; in
  Apps, Uninstall in each installed app's fold and an "On the card, not installed" list with
  Install and Delete. Restart, Remove, Uninstall and Delete ask first. Uninstall and Install
  watch the apps list until the orb has done it (the uninstall's answer comes as the dial moves
  off the app, the row goes a moment later). Delete erases `apps/<stem>.orbapp` and only for an
  app that is not installed.
- **The parity audit** (owner: "check the parity between what you migrated and what you
  haven't"), every control of Orb Manager's orb view against this page, 2026-11-21:

  | Orb Manager | Here | |
  |---|---|---|
  | Name | header | moved |
  | Sound: volume, quiet hours (on/off, from, until) | Sound | moved (quiet hours were missed at first) |
  | Units (five) | Units | moved |
  | Location: find a city or coordinates, set | Locations, Home: Change | moved |
  | Location: use this browser's location | — | cannot (an http page gets no position) |
  | Location: forget | Locations, Home: Forget | moved |
  | Places: set, name, clear | Locations, Place n | moved |
  | Maps: made, Try again | Locations, Maps (by itself) | moved |
  | Maps: preview a place at a radius | — | not moved (a bench view) |
  | Maps: tile source URL | — | not moved: this page uses OpenFreeMap |
  | App settings | Apps, each app | moved |
  | Apps: order, rotation's apps and interval, idle app | Apps: Order; Display | moved |
  | Apps: Uninstall; Clear fault | Apps, each app | moved |
  | Apps: Install from the card; Remove from card | Apps, On the card | moved |
  | Apps: Install or Update from the hub library, Add to card, Remove from hub library, Import an app, Restore bundled apps, Open page | — | the hub's library (stays) |
  | Themes: wear | Themes | moved |
  | Themes: remove | Themes, Remove a theme | moved |
  | Themes: import, edit, rebake, track, refresh from orb | — | the hub's library and editor (stays) |
  | Wi-Fi: scan, join | Wi-Fi: Set up again | different route; owner to decide |
  | Files: browse, new folder, upload, delete | — | owner to decide |
  | Firmware: flash, update, update everything, reset this orb, technical details | — | needs the cable or the hub (stays) |
  | USB console | — | needs the cable (stays) |
  | Orbs: find, add by address, identify, forget an orb | — | the hub's own (stays) |
  | — | Display: brightness, idle modes, dim, levels | this page's own |
  | — | Sound test, Restart | from the hub's bench and update runs |

## 68. When idle: dim, rotate, or one idle app — 2026-11-20 (owner, Gold)

The owner, 2026-11-20: "have the clock/radar whatever we want on then swap to gallery when idle
and swap back to the other app immediately when moved … make this an OS level setting for idle
app choice … combine this with the app rotation. You either rotate apps, or you have a single
idle app … settable/adjustable from the PWA page, all of it." The rulings:

1. **One setting, three modes: Dim, Rotate apps, Show an app.** Dim is today's behaviour (the
   glass dims after the idle timeout). Rotate apps is §59.1's rotation, unchanged in how it picks
   and when it moves. Show an app names one installed app. The modes exclude each other: an idle
   app and the rotation are never both on.
2. **The idle app comes up when the orb has been idle the idle timeout** (the same timeout the
   dimming uses), from whatever app was up. **The dim stays the owner's switch in every mode**
   (owner, 2026-11-20, amending the first reading that an idle app is never dimmed): with it on,
   the idle app shows a whole idle period from its arrival and then dims; with it off, it stays
   lit. A touch or a pick-up goes back from either.
   *Amended 2026-11-21 (owner: "idle app should come up at the idle brightness, swapping to it
   should not constitute an action"):* the swap is not a touch. With the dim on, the idle app
   comes up once the glass has dimmed, at the idle level, and stays there; with it off, it comes
   up lit. A stored theme is a touch (it brings its app up and restarts the idle clock), so the
   idle app does not take the glass back from it.
3. **The knob or moving the orb switches back** to the app that was up before (a turn, a press,
   or the IMU's motion detector — the one that already wakes a dimmed orb). **That touch only
   switches back**; it does not also act in the app it returns to.
4. **An idle app that is uninstalled leaves the setting at Dim.** Nothing names a missing app.
5. **Opening an app's phone page puts that app on the glass** (gallery first; any app with a
   page), and the rotation and the idle switch hold off while the page is in use — until about
   a minute after its last request. **A closed page leaves the glass where it is**; the normal
   rules resume from there.
6. **The orb's own settings page carries all of it**: the mode, the idle app, the rotation's
   interval and its apps, beside the idle timeout. The dial menu's Rotate apps rows and Orb
   Manager's carousel keep working on the same store.

## 69. App pages under the paired auth, still sandboxed — 2026-11-20 (owner)

Ruled ahead of the security merge (docker-boy's integration-6: the K2 gate, pairing, signed
apps). The owner: "this is the same situation we ran into on orb-studio.net where we ended up
sandboxing every app's theme editor to their own slug.orb-studio.net domain for the very same
reason. So sandboxing and no cache is probably the way to go while retaining the paired phone
auth to the app as well."

1. **An app's page stays sandboxed, for every app, signed or not.** Its script runs in an
   opaque origin, never the orb's own, so it can never reach the pairing keys the orb's
   settings page holds or sign anything as the owner. The trust is in the isolation, not in
   who signed the app — the orb-studio.net rule (each app's editor on its own
   `<slug>.orb-studio.net`), applied on the orb. The browser cannot cache an opaque origin's
   files, and that is accepted; speed comes from the orb (the gallery's thumbnails in one
   file), not from a cache.
2. **The page sits under the paired auth.** Only a signed, paired caller (a paired phone or
   Orb Manager) may open `/apps/<slug>/`, which is what issues the page's token; an unpaired
   caller is refused at the entry. The token is then a key scoped to that one app's routes
   (`/api/v1/apps/<slug>/…`): the K2 gate gets a page class that admits a request carrying the
   slug's live token and nothing else, and `orb_page_owner_ok()` (gal5-design §3.6, true until
   now) becomes that check. A token never reaches another app's routes or any OS route.
3. **Until the merge,** the gallery's routes keep the token alone, as released in v1.9.0.
   2026-11-22: rule 2 is built (docs/specs/page-auth-design.md, steps pa-1 to pa-5): a page
   opens only through a signed `POST /api/v1/pages/open`, the session is the K2 core's and is
   bound to the caller and the client's address, and the bare entry redirects to `/#open=<slug>`.

## 70. Memory that does not fragment — 2026-11-21 (owner, Gold)

The owner, after the radar lost its map and its zoom pill to a carved-up heap ("we really need
way better app memory management and allocation that defragments or does not let the memory
fragment over time"), and then the ruling (2026-11-21): "any PSRAM an app needs while in the
background should be stashed to SD card and loaded in when the app comes to the front. The
performance hit of being in SD card while off-screen is a non-issue for radar and such. This
means when the radar comes back or when the carousel is displayed it's a quick-ish read back
from SD card and not re-fetch the whole thing from the internet."

What was measured (step 1: main/util/orb_bigalloc.c, GET /api/v1/debug/heap, an hour's soak on
Gold with home moved into rain): the general PSRAM heap is shared by everything — Wi-Fi, every
app's runtime, downloads, fallbacks — with lifetimes from milliseconds to the whole boot, and
the big short-lived blocks freed between long-lived small ones carve it up until a 222 KB map no
longer fits (526 KB free, largest 217 KB). Named so far: the app carousel kept a 105 KB picture
per app icon (735 KB) for the rest of the boot from its first open, and cycled 100-180 KB preview
blocks through the heap on every open; the glass region fell back into the general heap when it
was full (five times in one boot).

The rulings:

1. **Background is the card's.** Whatever an app holds in PSRAM while it is off the glass — its
   kept bodies (radar's frames), its rendered maps, anything it would otherwise download or
   compute again — is written to the card when it leaves the glass and freed, and read back when
   it returns. Nothing is fetched from the internet again because the owner looked at another
   app. Without a card, today's rules stand (free and fetch again).
2. **The carousel reads the card.** Its pictures (previews, app icons, the gear and phone cards)
   live on the card in their drawn form and are read when the carousel opens and freed when it
   closes; nothing of the carousel stays in PSRAM between opens.
3. **No big short-lived block in the general heap.** Screen-lifetime buffers live in the glass
   region; background jobs' working sets in a work area set aside once at boot and emptied after
   each job; a large block from the general heap is a bug the build check and a runtime counter
   both report.
4. **It is watched.** /api/v1/debug/heap keeps the general heap's worst moment and every big
   block's owner; a soak on the bench guards a floor for its largest free block.
5. **Leaving is the moment; the carousel is not leaving** (owner, 2026-11-21). An app under the
   app carousel keeps its kept bodies in PSRAM (only the glass region running short parks them);
   a switch to another app or into Settings sends them to the card at once, with no wait. Its
   ready map views stay under the carousel too, raster and all (owner: "fix the maps while in
   carousel too"); one still rendering goes, so nothing reads the card under the carousel, and
   radar, weather and flights keep a view that still answers ready on their return. Radar, back after a long absence, shows nothing old: frames a fresh list no
   longer carries go, the rest wait unshown, and the rain returns with the new list.

## 71. Photos by permission, one tree per app — 2026-11-21 (owner)

The photo engine (main/gallery: decoding, the disc/thumbnail/preview/peek caches, albums, the
upload and listing routes, the `photo_*`/`album_*` binds) is the OS's, but until now it served
one app by name: its routes were registered under the slug `"gallery"`, it looked the app up as
`orb_app_find_slug("gallery")`, and it kept its files in `/sd/Photos` and `/sd/apps/gallery/`.
Only an app whose slug was literally `gallery` could use it. The owner (2026-11-21): "we need to
use one directory and one structure here to handle it all ... images/<app>/* so we can handle
them together but separate them so apps only act on their own images."

The rulings:

1. **The `photos` permission is the key, not a slug.** Any installed app that declares the
   `photos` permission gets the engine. Nothing in the OS names a particular app.
2. **One tree, one folder per app.** On the card:
   ```
   /sd/images/<slug>/          the app's originals; each subfolder is an album (the USB drop target)
   /sd/images/<slug>/.cache/   what the engine derives: disc, thumbnail, preview jpg, peek
   /sd/images/<slug>/.up/      upload staging
   ```
   The album walk treats the two dot folders as the engine's own, never as albums.
3. **An app acts on its own images only.** Every bind (`photo_*`, `album_*`) works on the
   calling app's folder, and every route works on the folder of the app whose page token it
   carries. The folder is built from the app's slug as the OS registered it, never from a name,
   path or slug in a request, so nothing a page or an app sends can reach another app's tree.
   Caches are per app (the leak a shared cache would allow is gone, at the price of storing a
   photo twice if two apps hold the same one).
4. **Routes stay under each app's own slug** (`/apps/<slug>/...`, §69's slug-scoped token), for
   every app holding the permission; an app without it has no photo routes at all.
5. **The engine works for the app on the glass** (nothing off the glass, 2026-11-09). One photo
   index in RAM, belonging to the photo app that holds the glass; when another photo app comes
   on, the index is rebuilt from that app's folder.
6. **Uninstall keeps `/sd/images/<slug>/`** and offers to delete it, as the gallery's photos
   were kept before.
7. **The names stay `photo`.** The binds, the `photos` permission and `ORB_PHOTO_SWAP_*` keep
   their names: "image" already means firmware images and theme art in this codebase.
8. **No migration in the firmware.** The owner moves Gold's `/sd/Photos` and the old cache by
   hand, once. The firmware does not look at `/sd/Photos` or `/sd/apps/gallery/` again.
9. **Before v1.9.0 is tagged**, so the SDK publishes this shape.

### 71.1 Built — 2026-11-22

Steps 1-5 of the `photos-perm` slice (specs `docs/specs/photos-perm-{1..5}-*.md`) carry the nine
rulings. Two calls were made in the building, beyond the specs' words:

- **The delete of an uninstalled app's photos declares itself as a card writer**
  (`orb_sd_write_begin`/`_end` around `orb_photo_tree_delete`), because the walk takes and gives
  back the card lock between entries, like the chunked writer the 2026-11-18 ruling names: the
  USB hand-over waits for it, and a card the host holds answers `503 no card`.
- **The delete uses `lstat` on the host and `stat` on the device.** FAT has no links and the IDF
  VFS implements no `lstat` (newlib only declares it); the host suite plants real links, a file
  and a folder, and proves neither is followed.

A review of step 3 by independent implementations (the step-3 benchmark, 2026-11-22) found five
gaps in the first build, all closed before step 4: a forget of the claimed app switched the tree
inside the route's window (now held to the unclaim); a plane read under a switch answered OK and
could mark a same-named row of the new tree (now re-checked after the read); the walk's tallies
and the album edit's save were not epoch-checked; the re-walk timer posted a pass with no owner.

## 72. The starter shelf on a new orb — 2026-11-30 (owner) — *outstanding*

Ruled and not built; target v1.9.16.

- **A new orb gets Clock, News and Flights, each with two themes**, from Orb Manager's automatic
  install on a fresh orb, as well as from the site's seed (orb-os-net `docs/specs/m1-money-design.md`
  D18). Each app wears the first of its pair; the second waits on the card. This widens D36's
  automatic arm from the clock alone to these three. The reason it was narrowed still holds: the arm
  runs only on a fresh orb, so it never refills an orb its owner emptied.
- **The six themes:** each app already ships one on the shelf (Clock: Skeleton, D37; News:
  `news-scope`; Flights: `flights-scope`, as in `orb-shelf-v1.9.15.zip`), and each gains one more.
  Claude designs and bakes the three new themes. Themes live on the SD card and the flash pool caches
  only the worn one per app, so six fit.
- **Orb Manager's shelf** is Clock, News, Flights, Pomodoro, Radar, Weather and HSB, all free.
  **Gallery leaves Orb Manager** (it is sold on the site, D15); it is already absent from the
  v1.9.15 shelf, so this only makes sure it stays out.
- **Free copies stay free** (D17): an app installed free through Orb Manager keeps running for as
  long as the owner holds it, and Orb Manager is the only way it is updated.
- Removing Gallery bumps no other app's version (versions move only when an app's bytes change,
  ruling 39).
- **The six themes are accepted** (owner 2026-11-30): Clock Skeleton and Phase, Flights Scope and
  Paper, News Scope and Paper (branch v1916-themes). Each app wears the first; the worn theme is the
  designated default, never the first by file name.

## 73. Flights and News editors work like the Clock's — 2026-11-30 (owner) — *outstanding*

Owner: the Flights and News theme editors "give up the top bar and reduce to the left and right
with 3 levels of complexity (maybe 2 if 3 is too deep) and also have the same preview capability
that clock has with the playback and the dial vivid preview. I thought those were also part of the
library and not app specific."

- **Layout:** no part tabs in the top bar; the parts list on the left and the chosen part's
  settings on the right, as the Clock's editor does.
- **Complexity:** the same levels as the Clock's (three; two only if three proves too deep for
  these apps).
- **Preview:** the same preview as the Clock's: playback (play and pause of the dial's motion) and
  the vivid "as the orb shows it" view.
- **Views are shared too** (owner, same day): some apps show more than one page or view (News: the
  list and one opened story; Flights: the map and a flight's preview pane; Weather: Now, Places,
  Hourly, 5 days). The kit carries the idea of an editor's views: an app declares them, the shared
  preview switches between them, and the Clock is an editor with one view. The motion recorder
  plays a scene as a sequence of views and holds through the same thing, so every app's motion
  preview is recorded the same way, with no per-app rendering code.
- **Shared, not copied:** whatever the Clock does that these need moves into the shared kit
  (`tools/orb-manager/web/runtime/studio@1`, `theme@1`) where it is not already there, and the three
  editors use it from there; the closed editors (Weather, Radar, Pomodoro) can then adopt it too.
- Target v1.9.16. Visual work: designed and verified by Claude (screenshots at several widths;
  nothing hidden, no sideways scroll).
