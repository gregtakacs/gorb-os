# SDW: erase the SD card during setup

Owner's request (2026-11-21): "I also think the firmware needs to have an option to full
reset/wipe the SD card during setup. Otherwise things already on there may interfere with
our stuff."

Status: approved by greg 2026-11-21 (all seven owner questions ruled as recommended). Citations are to branch `i8-cleanup` at a85cd62e.

**The short version.** The setup page (and the serial setup door) gets an **Erase SD card**
action. Asking for it puts a card on the orb's setup screen: press the knob to erase, or turn
it to keep the card. The press is stored. The erase runs at the top of the next normal boot,
which is the one that follows the setup boot's reboot once Wi-Fi is joined. That boot
**reformats the card's existing FAT volume in place**. The erase sets nothing aside for
installed apps. They run from the `apps` flash partition, so they keep working. The hub's
seed and the site's first face write the files they need back.

---

## 1. What gorb-os keeps on the card today

### 1.1 Mount

- 1-bit SDSPI on SPI3, FATFS at `/sd` (`main/sd/orb_sd.h:1-28`, `:45`). The card is mounted
  lazily and can be retried, because no card-detect line is wired (`orb_sd.h:14-18`).
- `format_if_mount_failed = false`, on purpose: "A card we cannot read is reported, not
  erased" (`main/sd/orb_sd.c:126-132`). Mount settings are `max_files 10` and
  `allocation_unit_size 16 KB` (`orb_sd.c:142-143`).
- Normal boot: `orb_sd_init()` runs at `main/main.c:440`, after `orb_jobs_start()` (`:317`)
  and `orb_net_start()` (`:411`). Either of those can mount the card earlier through
  `orb_sd_ensure_mounted()`.
- **A setup boot never mounts the card.** It runs "no theme, no apps, no services, ... no
  card" (`main.c:128-131`). Internal RAM is tightest in that boot (`orb_sd_dma.c:50-53`).
- On every mount the orb re-creates `/sd/themes` and `/sd/apps` (`orb_sd.c:227`, `:231-245`).

### 1.2 What lives on the card

| Path | What | Who writes / reads | Lost on wipe means |
|---|---|---|---|
| `/sd/themes/*.orbtheme` | every app's themes | theme doors, walk via `orb_files` (`orb_theme.c:4418-4441`) | the pool's reconcile drops a worn theme's choice and copies when its file is gone (`orb_theme.c:3985-4005`) |
| `/sd/apps/*.orbapp`, `upload.part` | app containers, the install drop zone | `orb_app_scan.c:160-172`, installer | nothing that is running: installs copy into the `apps` flash partition (`orb_app_install.h:14-21`) |
| `/sd/System/Maps/*.orbmap` | home and place maps (z6-z11) | hub's `POST /api/v1/places/maps`; `orb_map.c:163` | maps read ABSENT until the hub writes them again |
| `/sd/System/blobs/` | apps' parked kept bodies | `orb_app_blob.c:40`; **already wiped on every boot** (`:341-359`) | nothing |
| `/sd/radar-bench/` | bench door scratch | `orb_net.c:6675-6680` | nothing |

Logs are not kept on the card. The log ring is in RAM (`main/util/orb_log.c`), and nothing
under `main/util` names `/sd`.

The clock and picker are ordinary card apps that the hub seeds (D36,
`docs/app-platform-plan.md:235`; `orb_app.c:4-12`). The seed is "idempotent on device
state". It works out what is missing from the installed-apps list and the theme list, so it
puts back anything a wipe took.

### 1.3 A card that still holds The Orb OS's files

What we know of the old layout comes from Zion's site code, not his firmware, which we don't
have. Themes are folders, `/themes/<slug>/`, holding `.bin` fonts, `.png` images and `.pcm`
sound files, with an `_installed` sentinel written last
(`zion-orb-studio/app/src/lib/orb-link.ts:498-501`, `theme-forge.ts:6118-6175`,
`:6496-6499`). Road tiles are also kept on the card (`server.ts:966-968`), at a path we don't
know.

**Nothing in gorb-os misreads these files.** The checks:

- `/sd/themes` is the same directory name. The theme walk only takes `*.orbtheme` names that
  pass `orb_sd_name_ok` (`orb_files.c:236-246`), so the Orb OS folders are skipped. A foreign
  `*.orbtheme` would still fail the container check (`orb_sd.h:196-201`).
- Maps are opened only by exact name and checked (`ORB_MAP_BAD`, `orb_map.h:40`). Kept bodies
  live in our own directory, and that directory is emptied at boot.
- No other code walks the card root. Only the file manager, MTP and MSC do, and those exist so
  the owner can look at the whole card.

**The interference is real but mundane:**

1. **Space.** Old themes and tiles use space. Uploads check free space
   (`orb_sd_fm_write_open`, `orb_sd.h:270-279`), so a small card that is nearly full refuses
   theme, app and map writes.
2. **It's hard to clean by hand.** One recursive delete in the file manager takes at most
   1000 entries (`ORB_SD_FM_RM_MAX`, `orb_sd.h:221`). Names over 64 characters are truncated
   and can't be deleted (`orb_sd.h:229-232`), and leading-dot names are refused
   (`orb_sd.h:238-240`). Only MTP, which needs a USB Files boot, can reach those.
3. **Clutter.** The owner's file manager and MTP view show a second OS's tree beside ours,
   with a `themes` folder that holds both kinds.
4. **Unknown damage.** If a card was pulled in the middle of an Orb OS write, its FAT may be
   inconsistent. gorb-os has no repair tool, and a format clears it.

So the feature is housekeeping and support load, not a correctness fix. That is still worth
doing, because every migrated orb carries one of these cards.

## 2. Where the option lives

**Recommended: setup boot only, two doors, one card on the glass.**

- **Captive page** (`HTML_LANDING`, `orb_net.c:9503`; served only in a setup boot,
  `orb_net.c:9696`). Add a section above the network list:
  *"Erase SD card: removes everything on the card, including files from other firmware.
  Apps you've installed stay."* It has one button, **Erase SD card**. The button is disabled
  once **Connect** is pressed, because the lease reboot ends the session.
- **Serial verb `SDWIPE`** is for the site's `/setup` and Orb Manager path 2. Those flows
  never open the captive page. They set Wi-Fi with `PROV` over the cable
  (`orb-os-net/docs/design.md` §14.1 step 3), and that cable path is the main migration
  path. The verb is accepted only in a setup boot, like `PROV`. Its replies are
  `SDWIPE-WAIT`, `SDWIPE-ACK`, and `SDWIPE-NAK <declined|expired|busy|not-setup>`. Changing
  the site and Orb Manager is orb-os-net work and is out of this slice.
- **Not on the factory-reset paths** (serial `RESET ALL`, the LAN K2b card, Orb Manager
  reset). After a factory reset the orb has no credentials, so it boots straight into a setup
  boot (`orb_net.c:10295-10314`), and the option is right there. Adding it to the reset
  paths would break the reset's "keeps apps" promise. It would also change the K2b copy that
  `tools/host_page_reset_test.py` pins word for word, and it would add a second confirm
  design for no gain.

## 3. What "wipe" means

**Recommended: reformat the existing FAT volume in place.** This is
`esp_vfs_fat_sdcard_format_cfg()` (IDF 5.5.6 `vfs_fat_sdmmc.c:470-534`). It unmounts the
volume, runs `f_mkfs` on the same partition and mounts it again. The MBR is not rewritten.

Why not the alternatives:

| Option | Verdict |
|---|---|
| Reformat in place | **Chosen.** It is complete, because it reaches what the file manager can't (§1.3 item 2). It takes a bounded time, roughly the FAT size divided by the SPI write rate, so about 10-20 s on a 32 GB card; the bench measures it. It also clears FAT damage. The code is IDF's and already tested. |
| Delete every file | The time grows with the file count: a tile tree of thousands at tens of ms per unlink is minutes. It also misses the names described above, needs a chmod for read-only files, and leaves FAT damage in place. |
| Delete only non-gorb-os files | The owner said "full". Keeping gorb-os files is the factory reset's job, and on a freshly migrated orb there are no gorb-os files yet. |

- **Format:** `FM_ANY`, as IDF uses with 16 KB clusters. Any card of 4 GB or more comes out as
  FAT32. A card under about 1 GB may come out as FAT16, which FatFs and computers both read.
  That case is noted, and nothing is done about it.
- **After the format:** `orb_sd_ensure_store_dirs()` re-creates `/sd/themes` and `/sd/apps`.
- **Installed apps** keep running from the `apps` partition. Their worn themes go. After a
  wipe on a configured orb, the pool's reconcile drops those choices on its next run
  (`orb_theme.c:3994-4005`). The hub's seed, or the site's first face, sends the theme and
  any missing rows again. On an orb just migrated from The Orb OS, the full flash erase
  already emptied `apps` and `assets`, so the wipe costs nothing extra.

### 3.1 When it runs, and the stored word

- The knob press writes **`sdw` = REQUESTED** to NVS. It goes in the `storage` partition
  (`NET_NVS_PARTITION`, `orb_net.c:156`), in its own namespace `sdw`. A later `RESET ALL`
  erases `storage`, and that also cancels a wipe that hasn't run yet, which is the safe side.
- In the next **normal** boot, a new step `orb_sdw_boot()` runs in `app_main`, just before
  `orb_boot_overlay("ready")` (`main.c:292`). Nothing else can hold the card at that point:
  jobs, network, USB and LVGL all start later. The overlay shows "erasing SD card". If the
  word is absent, the step costs one NVS read.
- That boot follows this decision table. The table is a pure function and is host-tested.

| Stored | Mount result | Action | Result word (`/api/v1/status` `sd.wipe`) |
|---|---|---|---|
| REQUESTED | mounted | save the card's CID, set STARTED, format, re-create dirs, clear the word | `erased` |
| REQUESTED | timeout (no card) | clear | `no_card` |
| REQUESTED | `ESP_FAIL` (exFAT, GPT, damaged) | clear | `unreadable` (Owner question 2) |
| STARTED | mounted, same CID | format again, clear | `erased` |
| STARTED | unreadable, same CID (read raw, reusing `raw_attach_at_khz`, `orb_sd.c:380`) | one mount with `format_if_mount_failed=true` (`vfs_fat_sdmmc.c:128`), clear | `erased` |
| STARTED | different CID or no card | clear | `other_card` / `no_card` |
| any | the format fails (write-protected or worn card) | clear | `failed` plus the error name |

- **No card at that boot means the request is dropped.** A card inserted later is never
  erased. The request belongs to the boot right after it was confirmed.
- **Read-only cards:** SDSPI has no write-protect line (`SDSPI_SLOT_NO_WP`, `orb_sd.c:125`),
  and microSD has no lock switch. A card that refuses writes fails its first `f_mkfs` write,
  so nothing is lost, and the result is `failed`.
- **Power loss during the erase:** STARTED stays stored, so the next boot formats again. The
  CID check stops it from formatting a different card that was swapped in during the outage.
  The fix doesn't depend on the order in which `f_mkfs` writes its sectors.
- STARTED retries at most **2 boots**, counted in the same word. After that the word is
  cleared and the result is `failed`, so a dead card can't hold every boot for 20 s.

## 4. Safety

### 4.1 Confirmed by a press on the orb (the K2b pattern)

This follows the K2b factory-reset card: `orb_auth_reset_*` with TTL 120 s and arm 1500 ms
(`orb_auth.h:44-45`, `orb_auth.c:425-440`, `:1196-1205`), and its glass gate
`menu_view.c:2405-2425`. A request only **raises a card**. Only the orb's own knob can
confirm it.

- A pure core, `main/sd/orb_sdw_core.c`, holds the states NONE, WAITING (with the time it
  began) and CONFIRMED. A card lasts **120 s**. **A press within 1500 ms of the request
  counts as neither a yes nor a no.** A turn or a hold means no. A second request while one
  is WAITING gets `409 busy`. A request after CONFIRMED gets `200 confirmed` and changes
  nothing.
- **The setup screen paints the card** (`main/setup/setup_view.c`), because the menu doesn't
  run in a setup boot. It reuses `s_title`/`s_hint` and hides the QR, so it adds no new LVGL
  objects. A request also wakes a blanked glass. While the glass is blanked, a press only
  wakes it (`setup_view.c:121-124`), so the first press after waking never counts.
  The card reads: **Erase SD card?** *"Press to erase everything on the card. Turn to keep it."*
  After a yes it reads: *"The card will be erased when the orb restarts."*
- **A hand, never a request.** `setup_view` reads `knob_take_press()` straight from the knob
  driver (`setup_view.c:114-118`). The LAN's `/api/v1/control/knob` injects into
  `input_router` (`orb_net.c:6121-6138`), which a setup boot never starts (`main.c:133-146`).
- The serial verb raises the **same** card. Unlike `RESET ALL`, the cable alone is not
  enough here (`orb_net.c:4600-4611`). Owner question 6 covers this.

### 4.2 Foreign Host and rebinding

- New route `POST /api/v1/setup/sdwipe` with class `ORB_AUTH_WIFI_SETUP`. That class is open
  in a setup boot and needs a signature otherwise (`orb_auth.c:609-610`,
  `orb_auth.h:57`). The handler also refuses with `409 not_setup` outside a setup boot, so a
  signed manager on the LAN can't use it either.
- A POST under any Host that isn't ours gets **421** (`orb_auth.c:602-605`). The F16 portal
  exception redirects only **GET** requests and never runs a handler (`orb_auth.c:587-600`).
  A GET to this route is the wrong method, so the table answers NEVER (403).
- The body must be `application/json` (`gate_is_json`, `orb_net.c:3341`) with
  `{"confirm":"ERASE"}`. That blocks a simple form POST.
- Residual risk: the hotspot is open (`WIFI_AUTH_OPEN`, `orb_net.c:1346`), so anyone in range
  can raise a card. The worst they can do is put a card up for 120 s, which a turn dismisses.
  The press on the orb is the only gate, and that is by design.

### 4.3 Memory: no new internal RAM or DMA pressure

- **Setup boot:** no card mount. The rule at `main.c:128-131` stays. The core state (about
  24 B) and the request body are `EXT_RAM_BSS_ATTR`, which is PSRAM, as in `h_factory`
  (`orb_net.c:5876`). There are no new LVGL objects.
- **Wipe boot:** the `f_mkfs` work buffer is 4096 B from `ff_memalloc`. With
  `CONFIG_FATFS_ALLOC_PREFER_EXTRAM=y` it comes from **PSRAM**. That setting is the IDF
  default with SPIRAM and is in the built `sdkconfig`, but it isn't pinned in
  `sdkconfig.defaults` yet. Step 1 pins it, because `SPIRAM_MALLOC_ALWAYSINTERNAL=16384`
  would otherwise send it to internal RAM. The SD stack's DMA bounces come from the card's
  existing 3 KB arena (`orb_sd_dma.c:1-33`), which every boot with a card already funds. The
  mount happens earlier than usual, but only on a wipe boot, and internal heap is richer at
  that point than at `main.c:440`.
- **Expected cost: DIRAM .bss +0 B. Steady-state internal RAM +0 B. PSRAM about 40 B of
  statics, plus 4 KB for the length of the format.** Each step runs
  `docs/specs/i4-dram-check.sh` to confirm.
- The format holds `app_main`, which is on CPU0, for about 20 s. The task watchdog warns and
  doesn't panic (`CONFIG_ESP_TASK_WDT_PANIC` is not set). The bench checks that no warning
  appears, and if one does, `orb_sdw_boot` subscribes `app_main` and resets the watchdog
  between the unmount, format and mount steps.

## 5. Tests

These are host suites in the existing style: lift the C, compile it against stubs, and run
hostile cases, with a `--mutations` run where a suite has one. They join the gate
(`scratchpad/gorb-gate.sh` → `inner.sh`) the same way the other host suites do.

- **`tools/host_sdw_test.py` (new):** compiles `orb_sdw_core.c`. It covers the TTL, arm
  1500 ms, press, turn and hold, busy, idempotent confirmed, and every row of the §3.1 table
  including the retry cap. Mutants: drop the arm check, drop the CID compare, clear the word
  before formatting, and format when there is no card. Each must be caught.
- **`tools/host_auth_test.py`:** the new route's class, a foreign Host POST giving 421, a
  foreign Host GET giving 302 with no handler, a GET to the route giving 403, and
  outside-setup behaviour. Mirror the route into Go `orbauth` (`orbauth.go:722` area) so
  `device_contract_test.go` keeps the tables equal, and give `orbfake` the door.
- **`tools/host_sd_test.py` lint:** `esp_vfs_fat_sdcard_format_cfg` and
  `format_if_mount_failed = true` may appear only in the new `orb_sd` format entry points,
  and those may be called only from `orb_sdw_boot`. Line 132's `false` stays.
- **Page test (new, `tools/host_setup_page_test.py`, modelled on `host_page_reset_test.py`):**
  runs `HTML_LANDING`'s script under node with a stub DOM. It checks the exact copy, that the
  button sends JSON plus the confirm word, the waiting, confirmed, declined and expired
  states, and that the button is disabled after Connect.
- **Serial verb:** extend the existing serial-door suite with `SDWIPE` in setup and
  non-setup boots, and check the reply tokens.

### 5.1 Bronze bench (by hand, card in a reader on the bench PC)

1. Build an Orb OS-style card: `/themes/a/` with 30 files and `_installed`, a 2000-file
   tile folder, a 70-character filename, a read-only file, a dot-file, and one gorb-os
   `.orbtheme`.
2. `RESET ALL`, then a setup boot. Press **Erase SD card**. Check that a press within 1.5 s
   is ignored, that a turn declines, and that a fresh request followed by a press confirms.
3. Join Wi-Fi, which reboots the orb. The log and overlay show "erasing SD card". Time it. On
   the PC the card holds only `themes/` and `apps/`, and nothing else.
4. Pull power about 3 s into a second erase, then boot again. It finishes with the result
   `erased`, and the card mounts.
5. Swap in a different card during step 4's outage. The result is `other_card` and that card
   is untouched.
6. Confirm a wipe, remove the card, then boot. The result is `no_card`. Insert the card and
   remount: the files are still there.
7. Use an exFAT card. The result is `unreadable` and the card is untouched.
8. After step 3, run the hub seed. The clock, picker and default theme come back.
9. Read heap lines and `dram check` before and after. Internal largest/free at the
   `orb_sd_init` log line must be within noise of the same boot without a wipe. There must be
   no task-watchdog line.

## 6. Steps

Each step is under about 1500 lines and passes the full gate.

| Step | Scope | Approx. lines |
|---|---|---|
| sdw-1 core | `orb_sdw_core.c/.h` (card state and the boot decision), `host_sdw_test.py`, pin `CONFIG_FATFS_ALLOC_PREFER_EXTRAM=y` | 500 |
| sdw-2 erase | `orb_sd.c` format entry points (mounted, and resume by CID), `orb_sdw.c` boot step plus NVS word, the `main.c` hook, `sd.wipe` in `/api/v1/status` (`orb_net.c:2757`), the `host_sd_test` lint | 600 |
| sdw-3 doors | the route in `orb_auth.c` plus Go `orbauth`/`orbfake`, the handler, the `SDWIPE` verb, the `setup_view` card, the auth and serial tests | 900 |
| sdw-4 page and bench | the `HTML_LANDING` section, `host_setup_page_test.py`, the §5.1 bench run on Bronze, user-guide line | 600 |

## Owner questions

**Ruled by greg 2026-11-21: as recommended**, all seven. The recommended answer below is the ruling.

1. **Reformat, or delete files one by one?** *Recommend: reformat in place (§3).* It's
   complete and fast. Deleting one by one misses long, dot and read-only names, and is slow
   on tile trees.
2. **Should it also format a card the orb can't read (exFAT, GPT)?** *Recommend: no in v1.*
   The result says `unreadable` and the copy says "format it FAT32 on a computer". Formatting
   a card we can't read is the line `orb_sd.c:126-131` refuses to cross. The only exception is
   finishing our own interrupted erase, which needs a CID match.
3. **Offer it on the factory-reset paths too?** *Recommend: no.* A reset lands in a setup
   boot, where the option already is, and the reset keeps its "keeps apps" promise.
4. **Add the `SDWIPE` serial verb so the site's `/setup` and Orb Manager can offer it?**
   *Recommend: yes.* USB is the main migration path, and nobody there sees the captive page.
   The site's UI work goes in orb-os-net.
5. **Offer it in every setup boot, including recovery sessions on a configured orb?**
   *Recommend: yes.* The copy names what goes (themes, maps and card copies of apps) and
   that installed apps stay.
6. **Knob press for the serial door too, even though `RESET ALL` needs only the cable?**
   *Recommend: yes.* It erases the owner's own files, and orb-os-net design.md §14.1 (line 1697) already says a cable alone
   isn't enough for setup-sensitive acts.
7. **Should the site's `/setup` pre-select the erase for an orb it recognises as The Orb
   OS?** *Recommend: yes, pre-selected for The Orb OS and off for everything else.* The knob
   press still decides.

## Implementation notes (sdw-1..4, 2026-11-21)

- The lints §5 put in `host_sd_test.py` live in `tools/host_sdw_test.py` instead, beside the
  core they guard; its `--mutations` run covers core, boot step, doors and the PSRAM pin.
- `orb_sdw_door` returns its answer as a constant string, so the glue can call it inside the
  card's spinlock. A `busy` answer on the page reads as the waiting card and polls.
- The confirmed press writes the NVS record from the LVGL task (the setup screen is a still QR).
- The hub's allowlist leaves `/api/v1/setup/sdwipe` out: its setup path is the serial verb.
- Built with `idf.py size`: DIRAM .bss and DIRAM used are unchanged from `i8-cleanup`
  (99,256 / 219,831); the statics are PSRAM.
- A yes whose NVS write fails ends the card `failed` (never `confirmed`): the console prints
  `SDWIPE-NAK store`, the screen gives the QR back, and the page says "Couldn't save the
  erase: nothing will be erased." with the button back.
