idf_component_register(
    SRCS
        "main.c"
        "app/orb_app.c"

        # K1 (docs/signing.md): the image-integrity verdict core (orb_sig.c), the
        # semver-lite comparator behind its version rule (orb_version.c), and the
        # generated trusted-key list (orb_trusted_keys.c — regenerate with
        # `make trusted-keys`; committed as an empty list until M0 ships).
        "sign/orb_sig.c"
        "sign/orb_licence.c"
        "sign/orb_cardenc.c"
        "sign/orb_version.c"
        "sign/orb_trusted_keys.c"
        # K1-2: the NVS downgrade log behind the knob confirm card, and the
        # ask itself — the pure state machine (host-tested by
        # tools/host_confirm_test.py) plus its FreeRTOS glue.
        "sign/orb_sigstore.c"
        "app/orb_confirm_core.c"
        "app/orb_confirm.c"

        "app/orb_app_install.c"
        # K1-3: the slot seal — pack/parse and the boot's load rule, pure C so
        # tools/host_app_seal_test.py compiles this exact file on the host.
        "app/orb_app_seal.c"
        "app/orb_app_licence.c"
        "app/orb_app_manifest.c"
        "app/orb_app_scan.c"
        # P7.2: the wasm3 behaviour module. Own TU because it is the only file in the
        # tree that reaches the interpreter; the registry sees it as one iface behind
        # one behaviour_kind, exactly like the picker.
        "app/orb_app_wasm.c"
        # The widget and canvas service a wasm app draws through (§43): per-slot
        # handle tables, so an app names its own objects and never an OS pointer.
        "app/orb_ui.c"
        "app/orb_carousel.c"
        "app/orb_map_credit.c"
        # K1-4: the DEV badge of developer mode - top-layer pill, boot-gated on the
        # sigstore's flag, its box claimed in the keep-out registry.
        "app/orb_dev_badge.c"
        "app/orb_link_badge.c"   # O3: Studio Mode's link mark on the glass
        "app/orb_pill_core.c"    # v1.9.8: that mark laid into the carousel's pushed frames
        "app/orb_empty_core.c"   # v1.9.8: what an orb with nothing to show says
        "app/orb_jobs.c"
        # §43: the HTTPS service a wasm app fetches through (the flight feed's gate
        # and TLS discipline, with no idea what a flight is) and the per-app
        # credential store behind /api/v1/apps/cfg's secrets.
        "app/orb_app_net.c"
        # D51: the streaming JSON tokenizer apps parse through, natively. Pure C,
        # host-tested as shipped by tools/host_json_test.py.
        "app/orb_json.c"
        "app/orb_setui.c"
        # §59: the carousel's owner order and its rotation; pure decisions, host-tested.
        "app/orb_rotation.c"
        "app/orb_svc.c"
        # §64.6: the one-shot wake an app may ask for from its service; a pure decision,
        # host-tested by tools/host_wake_test.py, driven by the thin entry in orb_svc.c.
        "app/orb_wake.c"
        "display/display.c"
        "display/orb_frames_core.c"  # /api/v1/debug/frames, pure (tools/host_frames_test.py)
        "display/orb_frames.c"       # its window: PSRAM samples, the stamp/close handoff
        # C2 (theme-delta plan §6.2): the boot/install overlay — the one painter
        # that runs with LVGL unarmed, on esp_lcd_panel_draw_bitmap alone.
        "display/orb_boot_overlay.c"
        "display/orb_boot_words.c"    # the boot stage sentences + ASCII fold (tools/host_boot_words_test.py)
        # The system edge arc: a copy's progress round the rim, stamped into the DMA tiles.
        "display/orb_edge_arc.c"
        # The OS ring any app may set (§64.1): pure core + the LVGL-task glue, stamped like the arc.
        "display/orb_ring.c"
        # The shell-transition bench (/api/v1/debug/fx): effects painted outside LVGL.
        "display/orb_fx.c"
        "display/orb_strip.c"
        "gfx/orb_gfx.c"
        "gfx/orb_glass.c"
        "gfx/orb_sched.c"
        # D43 §5.4: LVGL's RGB565 image blends with mix_16_16's rounding (the
        # custom-ASM hooks main/lvhook/orb_lv_blend.h declares).
        "gfx/orb_lv_blend.c"
        # P5.5: the app layer table. Its header stays LVGL-free and the suite
        # shims the lvgl.h its .c reaches for, so tools/host_orblayers_test.py
        # compiles the shipped file as-is — the suite is the proof the
        # gate-to-table path is honest.
        "gfx/orb_layers.c"
        "stage/orb_stage.c"
        "stage/orb_live_work.c"
        "stage/orb_label.c"
        "knob/knob.c"
        # radar-plan §2.4: the map's vector renderer. Pure C, host-tested as shipped
        # by tools/host_map_raster_test.py.
        "map/orb_map_raster.c"
        # radar-plan §2.4: the OS maps (views on their own task, the card read under §2.12).
        "map/orb_map.c"
        # radar-plan §2.3: the indexed-PNG reader over the ROM's tinfl, and kept bodies.
        "gfx/orb_png8.c"
        "app/orb_app_blob.c"
        "menu/menu_view.c"
        "menu/knob_edit.c"
        # §43: the Themes page, an OS menu row (it was the clock app's options page).
        "menu/themes_page.c"
        "menu/theme_strip.c"
        "input/input_router.c"
        "input/orb_press.c"        # §64.13: the pure lent-press machine, host-proven by tools/host_press_test.py
        "imu/imu.c"
        # D39: the sound engine (I2S + ES8311 + NS4150B and the mixer) and its codec.
        # docs/history/sound-plan.md §4; the clock schedules, this plays.
        "audio/orb_es8311.c"
        "audio/orb_sound.c"
        "audio/orb_sound_app.c"      # the svc entries' half: an app's theme sounds by slot
        "audio/orb_sound_menu.c"     # the OS's Sound page: level and quiet hours, every app
        "power/idle_dim.c"
        "art/art_bank.c"
        "art/orb_theme.c"
        "art/orb_bundle.c"
        # theme-pool-plan §2: the pool's table and its compaction, every flash access
        # through an io the caller supplies. tools/host_pool_test.py drives this exact
        # file over a simulated flash that loses power at every step.
        "art/orb_pool.c"
        "art/orb_pagemap.c"
        "art/orb_voice.c"
        # P6.5 §25.5(2): the FORMAT 3 clock section's projection. Separate from
        # orb_bundle.c on purpose — that file is the format mirror of
        # tools/orbbundle.py and carries no dialect knowledge; this one is the clock's
        # own reading of it. tools/host_clock3_test.py compiles the shipped file with
        # host gcc, so it stays free of anything but clk_types.h and orb_bundle.h.
        "art/orb_clock3.c"
        # D31's seam, D32's consumer contract: (class, slot, frame) to pixels, for
        # every app that draws from a theme rather than from a baked table. Host
        # coverage is tools/host_orbelems_test.py; the file itself carries no
        # dialect knowledge and no allocator, exactly like the two above it.
        "art/orb_elems.c"
        # §60: a deflated preview, inflated by the ROM's tinfl.
        "art/orb_inflate.c"
        # P5b: the asset registry. Its own directory because it is the one file in
        # the tree that knows what a slot IS, and it compiles without LVGL on
        # purpose — tools/host_orbapp_reader_test.py links it straight into the
        # manifest reader's harness, which no other main/ TU makes possible.
        "assets/orb_assets.c"
        "assets/orb_ui_icons.c"
        # k2-1: SHA-256, HMAC-SHA256, X25519 and the hex/constant-time helpers, as portable C
        # with no ESP-IDF and no mbedTLS in sight — the same file tools/host_crypto_test.py
        # builds on host gcc, so the vectors are run against the code that ships (design §1).
        "net/orb_crypto.c"
        "net/orb_auth.c"
        "net/orb_net.c"
        # OM-F2: the firmware stager — one door, two policies, no second
        # stager (docs/specs/ota-one-door.md). Policy is the pure table.
        "net/orb_ota_stage.c"
        "net/orb_ota_policy.c"
        "net/orb_https.c"
        # O1-claim (docs/specs/o1-claim-design.md): the cable CLAIM, its call and the device
        # token; the core is pure C, compiled verbatim by tools/host_claim_test.py.
        "net/orb_claim_core.c"
        "net/orb_info_core.c"
        "net/orb_loc_core.c"     # v1.9.8: the LOC console verb's operand
        # WL (docs/specs/wl-wifi-link-firmware.md): the Wi-Fi link's decisions, pure C, compiled
        # verbatim by tools/host_link_test.py; its glue is in orb_claim.c.
        "net/orb_link_core.c"
        # BF1 (docs/specs/bf-v191-bench-fixes-firmware.md §2): the Wi-Fi scan's defer, retry and
        # settle decisions. Pure C, no IDF include, so tools/host_scan_test.py compiles it verbatim;
        # the glue stays in orb_net.c, which owns the driver calls and the log line.
        "net/orb_scan_core.c"
    # WM: pure try state machine, host-tested in tools/host_wifi_try_test.py.
    "net/orb_wtry.c"
        "net/orb_claim.c"
        # O3 delivery (docs/specs/o3-delivery-firmware.md): Studio Mode, the work poll, the
        # report, the check-in; the core is pure C, compiled verbatim by tools/host_studio_test.py.
        "net/orb_studio_core.c"
        # SV 2a (orb-os-net docs/specs/services-design.md §5): the wake channel's wait loop and
        # its pure core (request, answer reader, verdicts, bench lines: tools/host_reach_test.py).
        "net/orb_reach.c"
        "net/orb_reach_core.c"
        "net/orb_studio.c"
        # SH (orb-os-net sh-design §10, T5): the face-time meter the check-in's holds.themes
        # carries - the pure rule and table (tools/host_face_time_test.py) and its glue.
        "net/orb_face_time_core.c"
        "net/orb_face_time.c"
        "setup/setup_view.c"
        "net/orb_home.c"
        # radar-plan §2.1: the three places beside home, one OS setting.
        "net/orb_places.c"
        "net/orb_tzrule.c"
        # weather-plan §2.1: the units every app reads (temperature, speed, distance)
        "net/orb_units.c"
        "net/orb_geo.c"
        "net/orb_cities.c"
        "net/orb_tls_mem.c"   # mbedTLS allocator: PSRAM for the task that asks
        "net/orb_mdns.c"      # _orb._tcp advertiser (docs/history/orb-manager-plan.md §5 item 4)
        # gal1-design §2/§4: the gallery's pure half — the key, the sniff, the geometry, the
        # card's formats and the merge. No IDF include in it, so tools/host_photo_test.py compiles
        # it as it stands; nothing calls it until gal1-3 and gal1-4.
        "gallery/orb_photo_fmt.c"
        # §71 ruling 2: the slug-to-folder builder, pure; host_photo_tree_test.py compiles it
        "gallery/orb_photo_tree.c"
        # gal3-design §5: the route parsing — the query, the name and part rules, the body gate,
        # the crop body, the list's row. No IDF include either, so tools/host_photo_http_test.py
        # compiles it as it stands; nothing calls it until gal3-4 and gal3-5's handlers.
        "gallery/orb_photo_req.c"
        "gallery/orb_photo_http.c"   # gal3-design §6: the four GET routes, registered by orb_net.c
        "gallery/orb_photo.c"
        # gal5-design §3.1: the page server's pure half — the URI and gate rules, and the bounded
        # zip reader over the editor region. Neither has an IDF include, so
        # tools/host_page_test.py compiles both as they stand; orb_page.c (gal5-2) is the first
        # caller.
        "page/orb_page_rules.c"
        "page/orb_page_zip.c"
        # gal5-2: the handlers, gate, token, registry, presence cache and owner seam, plus the
        # OS-fact seam they stand behind (orb_page_os.c is the only main/page/ file that
        # includes the OS headers, and the host suite fakes it).
        "page/orb_page.c"
        "page/orb_page_os.c"
        # gal2-3: the two-plane photo viewer — per-slot plane pairs, the swap
        # service, the card-leave rules. Host coverage is tools/host_photos_test.py,
        # which compiles this file verbatim under faked glass/LVGL/card headers.
        "gallery/orb_photos.c"
        "sd/orb_sd.c"
        "sd/orb_sd_dma.c"     # the card's own DMA arena (heap_caps wraps below)
        "sd/orb_files.c"
        "sd/orb_sdw_core.c"   # sdw: the setup erase card + boot plan, pure (tools/host_sdw_test.py)
        "sd/orb_sdw.c"        # sdw: its NVS record, the boot step, the setup-boot glue
        # D38: the MTP file-share mode, in its own file because the SD layer it
        # borrows the card from is not its owner. MSC is out of the tree, not out
        # of the menu — see docs/history/usb-sd-msc-plan.md §13.1.
        "usb/orb_usb_mtp.c"
        "usb/orb_usb_msc.c"
        "usb/orb_msc_class.c" # TinyUSB's MSC class, its buffer lent per window (see the file head)
        # The RAM log ring: /api/v1/log's source, and the only witness that survives
        # the file-share window taking the console (docs/history/usb-sd-msc-plan.md §13.3).
        "util/orb_log.c"
        # The last panic, recorded in RTC memory by a wrap of esp_panic_handler (below)
        # and reported by /api/v1/status after the reset (2026-10-31).
        "util/orb_panic.c"
        "util/orb_bigalloc.c"
        "util/orb_flash_read.c"
        # Why the last software restart happened and the OTA door's last stage, kept in
        # RTC memory across it and printed at boot (bench F8, 2026-11-19).
        "util/orb_restart.c"
        "util/orb_layout_carry.c"
        "util/orb_io_window.c"
    INCLUDE_DIRS
        "."
        "app"
        "sign"
        "display"
        "gfx"
        "stage"
        "knob"
        "map"
        "menu"
        "input"
        "imu"
        "audio"
        "power"
        "art"
        # P5b: main/assets is on the include path because orb_app_manifest.h includes
        # orb_assets.h for the class enum, and the reader must not have to know that
        # the vocabulary lives one directory over from the art it describes.
        "assets"
        "net"
        "setup"
        # gal1-design §2: main/gallery is on the path so the worker's two halves, and gal1-4's
        # boot-ladder call, name each other by header alone.
        "gallery"
        # gal5-design §3.1: main/page is on the path so the page server's two pure halves, and
        # gal5-2/-3's callers, name each other by header alone.
        "page"
        "sd"
        "usb"
        "util"
    REQUIRES
        wasm3                    # P7.2: the vendored interpreter behind the wasm tier
        esp_driver_spi
        esp_driver_gpio
        esp_driver_i2c         # imu: the QMI8658 on the shared I2C bus (GPIO 15/14)
        esp_driver_i2s         # audio: the ES8311's I2S link (D39)
        esp_driver_usb_serial_jtag   # prov_reader_task: install the USJ interrupt driver so select() on stdin fires
        esp_lcd
        esp_timer
        esp_hw_support
        esp_psram
        esp_partition          # art bank: find + mmap the `assets` partition
        esp_mm                 # orb_pagemap: a theme's scattered pages as one window (C7)
        hal                    # "
        spi_flash              # "
        esp_wifi               # config page: STA + first-boot provisioning SoftAP
        esp_netif              # "
        esp_event              # "
        esp_http_server        # plain-HTTP config API (TLS terminated upstream)
        esp_http_client        # orb_https: the outbound client the flight feed polls through
        esp-tls                # orb_claim: esp_tls_errors.h, a refused handshake told from no network
        lwip                   # "
        esp_app_format         # esp_app_get_description() for the status endpoint
        app_update             # OTA: esp_ota_begin/write/end + set_boot_partition + rollback confirm
        bootloader_support     # esp_ota_img_states_t / esp_flash_partitions.h (status "img" field)
        nvs_flash
        mbedtls                  # theme_id(): mbedtls_sha256 over the header name -> the card filename
        fatfs                    # microSD: esp_vfs_fat_sdspi_mount + FATFS volume
        sdmmc                    # "            (sdmmc_card_t, card info)
        esp_driver_sdspi         # "            (SDSPI host on SPI3_HOST)
        lvgl__lvgl
        espressif__esp_lcd_co5300
        espressif__esp_tinyusb  # D38: the MTP gadget behind `orb usb files` (MSC is gone from the tree)
    EMBED_FILES
        "net/icon.png"           # §67: the page's home-screen icon (512 px, 64 colours)
)

# No art is compiled in or flashed: every face is a FORMAT 3 theme the store door
# installs into the `assets` partition, which main/art/art_bank.c maps once at boot.

# orb_panic.c records every panic before ESP-IDF's handler prints and resets: the
# wrap is the only hook that sees faults, abort() and both watchdogs alike.
target_link_libraries(${COMPONENT_LIB} INTERFACE "-Wl,--wrap=esp_panic_handler")
# A flash read into PSRAM in 2 KB pieces (main/util/orb_flash_read.c): IDF's bounce buffer is
# the largest free internal block, which left the radio nothing at a theme read. -u pulls the
# object in for IDF's own callers too.
target_link_libraries(${COMPONENT_LIB} INTERFACE "-Wl,--wrap=esp_partition_read"
                      "-u __wrap_esp_partition_read")
# gallery-plan G0 bench: esp_new_jpeg's "internal first" allocations go to PSRAM (orb_net.c)
target_link_libraries(${COMPONENT_LIB} INTERFACE
    "-Wl,--wrap=jpeg_calloc_inner" "-Wl,--wrap=jpeg_calloc_align_inner")

# The card's own DMA arena (main/sd/orb_sd_dma.c): the SD stack's small internal-DMA
# asks, made by the card lock's holder, come from a private multi_heap instead of the
# shared pool, so the card never borrows the display's tile ring. These are the heap
# entry points the SD stack reaches from outside heap_caps.c (free() and realloc()
# arrive through heap_caps_free and heap_caps_realloc_default).
target_link_libraries(${COMPONENT_LIB} INTERFACE
    "-Wl,--wrap=heap_caps_malloc" "-Wl,--wrap=heap_caps_calloc"
    "-Wl,--wrap=heap_caps_aligned_alloc" "-Wl,--wrap=heap_caps_aligned_calloc"
    "-Wl,--wrap=heap_caps_free" "-Wl,--wrap=heap_caps_realloc"
    "-Wl,--wrap=heap_caps_realloc_default" "-Wl,--wrap=heap_caps_get_allocated_size")

# D43 §5.4: LVGL calls these three blend hooks (main/lvhook/orb_lv_blend.h), but the
# linker scans this component's archive before LVGL's, so nothing would pull
# orb_lv_blend.o in and LVGL's references would go unresolved. -u makes them
# undefined from the start, so the object is extracted on the first pass.
target_link_libraries(${COMPONENT_LIB} INTERFACE "-u orb_lv_rgb565_with_opa"
                      "-u orb_lv_rgb565_with_mask" "-u orb_lv_rgb565_mix_mask_opa")

# words-all (B25/B26): the orb's two pages keep no English of their own. tools/orb_page_words.py
# fills each one's words in from main/net/words.en.json (and refuses a missing key, an unused
# entry, a sentence its W cannot fill) before anything else reads it, so the image carries the
# English bytes it always did and the orb looks nothing up at run time.
set(orb_words "${CMAKE_CURRENT_SOURCE_DIR}/net/words.en.json")
set(orb_page_words "${CMAKE_CURRENT_SOURCE_DIR}/../tools/orb_page_words.py")
foreach(nm settings.html setup.html)
    add_custom_command(OUTPUT "${CMAKE_CURRENT_BINARY_DIR}/${nm}"
                       COMMAND ${python} "${orb_page_words}" inline "${CMAKE_CURRENT_SOURCE_DIR}/net/${nm}"
                               "${orb_words}" "${CMAKE_CURRENT_BINARY_DIR}/${nm}"
                       DEPENDS "${CMAKE_CURRENT_SOURCE_DIR}/net/${nm}" "${orb_words}" "${orb_page_words}" VERBATIM)
endforeach()
# The setup boot's page (§66), sent as it is (TEXT: the symbol ends in a NUL for h_index's strlen).
add_custom_target(words_setup.html DEPENDS "${CMAKE_CURRENT_BINARY_DIR}/setup.html")
add_dependencies(${COMPONENT_LIB} words_setup.html)
target_add_binary_data(${COMPONENT_LIB} "${CMAKE_CURRENT_BINARY_DIR}/setup.html" TEXT)

# §67.10: the settings page (its words in) and the hub's map builder (maps@1/orbmap.js, the one
# source host_orbmap_js_test pins), gzipped at build time and served with Content-Encoding: gzip:
# 46 KB and 42 KB become ~12 KB each on the air. mtime=0 keeps the image reproducible.
foreach(src "${CMAKE_CURRENT_BINARY_DIR}/settings.html"
            "${CMAKE_CURRENT_SOURCE_DIR}/../tools/orb-manager/web/runtime/maps@1/orbmap.js")
    get_filename_component(nm "${src}" NAME)
    set(gz "${CMAKE_CURRENT_BINARY_DIR}/${nm}.gz")
    add_custom_command(OUTPUT "${gz}"
                       COMMAND ${python} -c "import gzip,sys;open(sys.argv[2],'wb').write(gzip.compress(open(sys.argv[1],'rb').read(),9,mtime=0))" "${src}" "${gz}"
                       DEPENDS "${src}" VERBATIM)
    add_custom_target("gz_${nm}" DEPENDS "${gz}")
    add_dependencies(${COMPONENT_LIB} "gz_${nm}")
    target_add_binary_data(${COMPONENT_LIB} "${gz}" BINARY)
endforeach()

# 2026-11-20: every function's stack frame, measured by the compiler (.su next to each .o),
# for tools/stack_budget.py. gal7-2 grew gal_walk_photos' frame to 11,632 B on the photo
# worker's 8 KB stack; it ran into orbserial's stack below and Gold crash-looped at boot.
# Nothing on the host could see it; the compiler always could.
target_compile_options(${COMPONENT_LIB} PRIVATE "-fstack-usage")
