/**
 * orb_net.c — WiFi bring-up + config server. See orb_net.h for the model.
 *
 * This file exists partly to answer the one question the plan could not settle
 * on paper: whether esp_wifi + esp_http_server fit in the ESP32-S3's ~105 KB of
 * usable internal RAM alongside LVGL's static internal allocations. Every stage
 * therefore reports the internal / DMA / PSRAM heap, so the budget is decided by
 * measurement rather than arithmetic on datasheets. Set CONFIG_ORB_NET_MEM_DEBUG
 * off for shipping builds.
 */
#include <inttypes.h>
#include <stdio.h>
#include <sys/stat.h>   /* /api/v1/debug/map_bench sizes the file before reading it */
#include <stdlib.h>
#include <math.h>     /* /api/v1/home: strtod/llround of a browser fix */
#include <string.h>
#include <sys/time.h>
#include <sys/socket.h>
#include <sys/select.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#include <errno.h>
#include <unistd.h>
#include <fcntl.h>
#include <time.h>

#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include "freertos/semphr.h"   /* the deferred factory reset's completion token */
/* Item 10 visibility: lwIP's dhcpserver.c contains no logging at all, so the
 * DHCP server's own lease table is the only trustworthy witness of whether a
 * joined client was ever handed an address. IP_EVENT_AP_STAIPASSIGNED is NOT:
 * measured 2026-10-13, it stays silent while the table reports a granted lease,
 * which is what produced a false "no lease" regression report. A netif->input
 * frame counter was tried here first and removed — IDF delivers Wi-Fi frames via
 * esp_netif_receive(), bypassing netif->input, so it read 0 during real joins. */
static void ap_lease_probe(void);   /* defined beside on_ap_lease, used by the net task */
static uint8_t s_ap_last_mac[6];    /* DIAGNOSTIC: the client we are watching */

#include "esp_app_desc.h"
#include "esp_check.h"
#include "esp_event.h"
#include "esp_heap_caps.h"
#include "esp_http_server.h"
#include "esp_log.h"
#include "esp_mac.h"
#include "esp_netif.h"
#include "esp_netif_sntp.h"
#include "esp_ota_ops.h"
#include "esp_system.h"
#include "esp_attr.h"   /* D2: RTC_NOINIT_ATTR — the reboot-to-provisioning intent flag */
#include "esp_timer.h"
#include "orb_panic.h"
#include "esp_wifi.h"
#include "esp_wifi_default.h"
#include "driver/usb_serial_jtag.h"
#include "driver/usb_serial_jtag_vfs.h"
#include "nvs.h"
#include "nvs_flash.h"

#include "orb_app_net.h"   /* the per-app credential store behind /api/v1/apps/cfg secrets (§43) */
#include "orb_home.h"
#include "orb_places.h"  /* /api/v1/places, radar-plan §2.1 */
#include "orb_map.h"     /* POST /api/v1/places/maps, radar-plan §2.4 */
#include "orb_app_blob.h"   /* /status: an app's kept bodies (§6.21) */
#include "orb_photo.h"   /* /api/v1/debug/card_bench op=jpeg: the gallery engine's door */
#include "orb_photo_tree.h"   /* §71.6: orb_photo_tree_delete, the uninstalled app's photos */
#include "orb_page_rules.h"   /* §71.6: orb_page_slug_ok, the one slug rule the delete's id meets */
#include "orb_photos.h"  /* /status: the plane pair an app's photo viewer holds (§6.21) */
#include "orb_photo_http.h"   /* the gallery's routes, up on the page registry (gal3 §6, gal5 §3.4) */
#include "orb_png8.h"    /* /api/v1/debug/png_bench, radar-plan R3 */
#include "orb_rotation.h"   /* §59: /api/v1/carousel */
#include "orb_units.h"   /* /api/v1/home: the OS home location (flight-tracker-design §6.4) */
#include "orb_net.h"
#include "orb_claim.h"   /* O1-claim: CLAIM / FLASHING on the serial door, the device token */
#include "orb_info_core.h" /* BF §4: the INFO verb's line */
#include "orb_studio.h"  /* O3: Studio Mode, the check-in; its NVS writes run on this task */
#include "orb_claim_core.h"   /* O1-claim §1.1: the door's line guard */
#include "orb_scan_core.h"    /* BF1 §2: every decision the scan makes, host-tested */
#include "input_router.h"
#include "orb_app.h"   /* h_screen: ?to=<slug> resolves through the registry */
#include "orb_sig.h"        /* K1-2: POST /api/v1/ota accepts signed images only */
#include "orb_ota_stage.h"   /* OM-F2: the firmware stager — h_ota_body is its caller now */
#include "orb_tls_mem.h"    /* F2: the scoped PSRAM switch around the signature checks, and tls_live in /status */
#include "orb_version.h"    /* K1-2: the one version order (docs/signing.md §5) */
#include "orb_sigstore.h"   /* K1-2: the downgrade the owner allowed gets logged */
#include "orb_confirm.h"    /* K1-2: the knob card behind a downgrade */
#include "orb_app_wasm.h"   /* orb_wasm_stack_peak: the guest stack depth, in /api/v1/status */
#include "knob.h"     /* h_screen injection; h_status reads the raw/detent pair */
#include "art_bank.h"
#include "orb_io_window.h"  /* h_ota brackets itself for the wasm time budget */
#include "orb_restart.h"    /* F8: every restart's reason and the OTA stage, kept in RTC */
#include "display.h"        /* h_fb: the one-shot frame capture over the panel mirror */
#include "orb_edge_arc.h"   /* the card uploads' progress round the rim */
#include "orb_fx.h"         /* h_debug_fx: the shell-transition bench */
#include "orb_gfx.h"        /* h_debug_dial: the ink-span bench */
#include "orb_sched.h"
#include "orb_stage.h"
#include "board_config.h"   /* h_fb: SCREEN_WIDTH/HEIGHT, the row scratch's size */
#include "orb_sd.h"
#include "orb_sd_dma.h"
#include "orb_sdw.h"       /* sdw: the setup erase (sd.wipe, the setup door, SDWIPE) */
#include "esp_partition.h" /* v1.9.16: a factory reset erases the "apps" partition */
#include "orb_theme.h"
#include "orb_reach.h"       /* SV 2a: the wake channel: closed for an upload, counted in the status */
#include "orb_boot_words.h"
#if CONFIG_ORB_USB_MTP || CONFIG_ORB_USB_MSC
#include "orb_usb_mtp.h"   /* §13.3: the share window has no console, so status is its only witness */
#include "orb_usb_msc.h"   /* D38 §14: same reason, other class — the field is the mode's witness */
#endif
#include "orb_app_scan.h"   /* /api/v1/apps: the /sd/apps listing and its disclosures */
#include "orb_app_install.h" /* h_apps_install: the POST that queues a card-to-flash copy */
#include "orb_jobs.h"     /* h_sd: the job-busy witness the themes page polls after a press */
#include "orb_bigalloc.h"   /* memory plan step 1: /api/v1/debug/heap */
#include "orb_log.h"      /* /api/v1/log + the status line's SD witness (§13.3) */
#include "idle_dim.h" /* h_status: the dim's countdown and its motion high-water */
#include "orb_sound.h"  /* D39: /api/v1/sound, the owner's level and quiet hours */
#include "orb_mdns.h"  /* the _orb._tcp advertisement the hub browses for */
#include "orb_loc_core.h" /* v1.9.8: the LOC verb's operand */
#include "orb_auth.h"  /* K2 (ruling 55): every decision about a LAN request lives there; this file is the gate */

/* K2: the authentication gate (docs/specs/k2-design.md §4).  Every URI in the
 * registration table below is served through h_gate, which calls
 * orb_auth_check() on a copy of the request before the real handler runs; the
 * table keeps the real handler names (the structural lint in
 * tools/host_tz_test.py reads them, and they stay the source of truth for what
 * each route is) and the registration loop pastes h_gate into the copy it hands
 * the httpd.  A route missing from the core's ROUTES table cannot get past
 * h_gate at all, and one missing from the table below cannot be registered:
 * neither failure is silent.
 *
 * The one HTTP fact the HMAC signature cannot cover is the body's bytes — the
 * signature is over headers and route, not over what was uploaded — so every
 * read below goes through the wrapper declared here: httpd_req_recv() is a
 * macro into orb_gate_recv(), which feeds bytes to the declared-hash digest and
 * fails the read (the handler's own partial-read loop ends in its existing
 * error path, and its write never happens) when the digest does not match the
 * signature.  The section implements §4's audit of every handler in this file —
 * what a failed last read leaves on disk.  The wrapper calls the real function
 * through parentheses, which is what keeps the macro from recursing. */
#define httpd_req_recv(r, b, n) orb_gate_recv((r), (b), (n))

static const char *gate_reason(int status);
static esp_err_t gate_refuse(httpd_req_t *req, const char *code);
static esp_err_t gate_answer_refusal(httpd_req_t *req, int status, const char *json);
static esp_err_t gate_send_json(httpd_req_t *req, int status, const char *json);
static bool gate_is_json(httpd_req_t *req);
static esp_err_t gate_body(httpd_req_t *req, char *buf, size_t *n);
static void gate_log_refusal(const orb_auth_req_t *rq, const char *code);
static int orb_gate_recv(httpd_req_t *req, char *buf, size_t len);
static esp_err_t h_gate(httpd_req_t *req);
static void gate_boot_hex(char out[33]);   /* §10: both status bodies say which boot */
static void gate_auth_clear_locked(void);  /* factory reset takes the list with it */
#include "orb_map_raster.h" /* /api/v1/debug/map_bench, radar-plan R0 */
#include "orb_frames.h"      /* /api/v1/debug/frames: the clock bench steps' readout */
#include "orb_frames_core.h"
#include "orb_glass.h"      /* /status: the glass region (§6.21) */
#include "orb_ring.h"       /* /status: the OS ring's owner, fraction, effect, on_glass (§64.1) */
#include "orb_page.h"       /* gal5: the page server's handlers, its gate on every other route */
#include "orb_page_os.h"    /* page-auth: orb_page_os_abort for a refused page body, presence on open */
#include "orb_wtry.h"       /* WM: the Wi-Fi try machine — docs/specs/wm-design.md §1 */

static const char *TAG = "orb_net";

/* Whole module body is conditional so that CONFIG_ORB_NET_ENABLE=n really means
 * "compiled but inert": without this guard the file still references
 * CONFIG_ORB_NET_HTTPD_PORT, and because ORB_NET_HTTPD_PORT is declared
 * `depends on ORB_NET_ENABLE` in Kconfig, that symbol ceases to exist the moment
 * networking is switched off — so the clock-only baseline build did not compile
 * at all (found by building exactly that config to A/B the display frame rate).
 * The stubs below keep the public surface present so main.c needs no guards of
 * its own, and keep esp_wifi/httpd code out of the image entirely. */
#if CONFIG_ORB_NET_ENABLE

/* Credentials + settings live here, NOT in the default `nvs` partition that
 * esp_wifi owns (namespace "nvs.net80211"). See orb_net.h. */
#define NET_NVS_PARTITION "storage"
#define NET_NVS_NAMESPACE "orb.net"

#define NET_STA_RETRY_S  5      /* first association back-off; doubles from here */
#define NET_LEASE_WATCHDOG_S 15 /* an association must produce a lease within this,
                                 * or the association is dropped and the ladder
                                 * retries it from a real DISCONNECTED event */
#define NET_STA_RETRY_MAX_S 120 /* ceiling — see retry_delay_s() */
#define NET_LEASE_NUDGE_S 5     /* v1.9.16e F12: no lease this long after associating: the
                                 * association is dropped and made again at once (a DHCP restart
                                 * here never got a lease on the bench; a fresh association did) */
#define NET_LEASE_QUICK_MAX 3   /* v1.9.16e F12: that early drop, this many times in a row with
                                 * no lease; then a slow DHCP server gets the watchdog's 15 s */
#define NET_LEASE_REDO_S  0     /* v1.9.16e F12: after the orb's own lease drop, or a refusal by
                                 * the access point a return asked first: reconnect at once */
#define NET_LEASE_REDO_MS 200   /* "at once": the retry timer's floor, past the driver's second
                                 * DISCONNECTED for one leave */
#define NET_SSID_MAX     32
#define NET_PASS_MAX     64
#define NET_TZ_MAX       64     /* a POSIX TZ rule is short by construction */
#define NET_TZ_KEY       "tz"   /* NVS: a table name OR a raw POSIX string */
#define NET_CONFIG_BODY_MAX 128 /* POST /api/v1/config is {"tz":"…"} and nothing else */

/* The orb's own name. The DEVICE is the authority for this string and the hub's
 * fleet row is a cache of it, which is the opposite way round from how the hub
 * first stored names (§ orbfleet). The reason is durability: the hub's store is
 * one JSON file, so a deleted file or a reflashed board used to cost the word an
 * owner typed, while the device went on announcing orb-44bd8d782618. A name that
 * lives in the `storage` partition beside the credentials survives both.
 *
 * 32 is not a free choice — it is orbfleet.MaxName, and the two must agree. The
 * card enforces 32 before it sends, and the device refuses 33 after that; a name
 * accepted by one and clipped by the other reads as two different orbs depending
 * on which surface you looked at last. */
#define NET_NAME_MAX     32     /* == orbfleet.MaxName; keep them equal */
#define NET_NAME_KEY     "name" /* NVS; absent means "unnamed" */
/* The maps' tile source (plan §67.11, owner 2026-11-21): the TileJSON the orb's page makes the
 * maps from, the orb's so every phone uses the same one. NVS; absent means the default. */
#define NET_TILES_KEY     "map_tiles"
#define NET_TILES_MAX     200
#define NET_TILES_DEFAULT "https://tiles.openfreemap.org/planet"
#define NET_NAME_DEFAULT "The Orb" /* the word a factory reset leaves behind; see net_factory_reset */
/* {"name":"…"} for 32 printable bytes is 41 B. Same 128 B frame as config: this
 * endpoint carries one key and nothing else, so the sizing argument from
 * NET_CONFIG_BODY_MAX applies unchanged. */
#define NET_NAME_BODY_MAX 128
/* Radio mode: the owner's choice of how this orb is reachable. Absent ("" ) means
 * the station default — join the stored network, AP only as a transient door.
 * "ap" means the isolated mode: come up as the orb's own open AP and web page, and
 * never associate, so the ONLY way in is that AP. It is persistent, not a session:
 * it survives reboot until a MODE command (serial or the page) changes it back.
 * A third value the station branch shares, "sta", is the explicit default. */
#define NET_MODE_KEY     "mode" /* NVS; absent means station */
#define NET_MODE_MAX     3      /* "ap" or "sta", NUL-terminated */

/* Everything that MUTATES THE RADIO runs on its own task, not on the default
 * event loop and not on an esp_timer callback. esp_wifi_set_mode() is explicitly
 * off-limits from inside a WiFi/IP event handler — the callback is executed in
 * the same thread the driver is waiting on — and the esp_timer task forbids
 * blocking calls, which is exactly what stopping an AP turns into (it tears
 * down beacons and deauths stations). So the event handlers, the timers and the
 * httpd endpoints all just post a command here, and one consumer does the work.
 *
 * It is also what makes a leaked-open AP impossible by construction: the AP is
 * never opened without arming its expiry in the same breath, and the only
 * places that touch the mode are the AP commands below. */
enum { NET_CMD_CONNECT = 1,   /* retry esp_wifi_connect()                   */
       NET_CMD_JOIN,          /* apply credentials posted by /wifi/join      */
       NET_CMD_RESCUE,        /* creds not working: reboot into setup (§66)   */
       NET_CMD_AP_HOLD,       /* AP already up: (re)arm its expiry            */
       NET_CMD_AP_EXPIRED,    /* close it, unless the STA still has no lease  */
       NET_CMD_SCAN,          /* start the async scan — driver calls, radio task */
       NET_CMD_SCAN_DONE,     /* drain the results once the driver says done     */
       NET_CMD_SCAN_BOOT,     /* the ARMED console scan: first-boot, or a serial SCAN */
       NET_CMD_SCAN_TICK,     /* BF1 §2.2: the scan core's deadline (arg 0), or the Wi-Fi event
                                 that may free a deferred start (arg ORB_SCAN_EV_*) */
       NET_CMD_LEASE_WATCH,   /* associated but no lease: rearm the watch or drop it */
       NET_CMD_STORE_CREDS,   /* a lease verified the pending pair: write it to NVS now  */
       NET_CMD_AP_LEASE_POLL,   /* DIAGNOSTIC: watch the SoftAP's lease table after a join */
       NET_CMD_SERIAL,          /* the console line parked in s_serial_line; verbs run
                                   here, on this internal stack — the reader's PSRAM
                                   stack cannot host their NVS writes (bench 2026-10-27) */
       NET_CMD_CLAIM_STORE,     /* O1-claim: the site's answer passed; write the link record */
       NET_CMD_CLAIM_LOAD,      /* O4: read the link record's token for a takeover call */
       NET_CMD_CLAIM_DONE,      /* O1-claim: a claim ended; a setup boot's held reboot may go */
       NET_CMD_STUDIO_NVS,      /* O3: Studio Mode's NVS work (the 401 unlink, the reset count) */
       NET_CMD_WTRY_TICK,       /* WM: the 30 s try limit expired — settle the state on the net
                                    task, not in the timer callback: arming a retry needs its queue */
       NET_CMD_WTRY_OLD,        /* WM: the try failed — re-apply the stored network */
       NET_CMD_LEASE_NUDGE,     /* v1.9.16d F12: associated, no lease yet: restart the DHCP client */
       NET_CMD_WTRY_LOG,        /* v1.9.16 bench: print the try's owed WIFI-TRY line here, never
                                    on sys_evt (CRASH 1/2: its stack overflowed on the JSON) */
       NET_CMD_AP_ROSTER };     /* v1.9.17: a phone joined or left the setup hotspot: decide again
                                    when it closes (setup_ap_decide) */
static QueueHandle_t      s_net_q;
static TaskHandle_t       s_net_task;
static esp_timer_handle_t s_retry_timer;   /* one-shot, re-armed per failure */
/* v1.9.16c F12 (bench C5 retry): a try's return re-applied the stored network with no access
 * point named, the driver picked another one of the mesh (e2:2d, not the fc:e6:5e the orb had
 * left), that association never got a lease, and the watchdog's self-initiated leave and a
 * rejoin came 18 s later: 45 s from Try to "back". The return now goes first to the access point
 * the orb left, recorded when the join that started the try came in (radio task only). The pin
 * lasts one association: the ladder's next connect, after a refusal or the lease watchdog's
 * drop, re-applies the stored network with any access point of it. */
static uint8_t s_left_bssid[6];
static bool    s_left_ok;      /* s_left_bssid holds the access point a join left */
static bool    s_ret_pin;      /* the driver's config names that access point now */
static esp_timer_handle_t s_ap_timer;      /* one-shot, AP expiry            */
static esp_timer_handle_t s_watch_timer;   /* one-shot, lease watchdog       */
static esp_timer_handle_t s_nudge_timer;   /* one-shot, F12 early lease drop */
/* v1.9.16d F12: the lease watchdog dropped the association itself; the DISCONNECTED it causes
 * reconnects in NET_LEASE_REDO_S, not the ladder's 5 s (radio task sets, event loop spends). */
static volatile bool      s_lease_dropped;
/* v1.9.16e F12: early lease drops since the last lease (radio task counts, a lease or a new join
 * clears); NET_LEASE_QUICK_MAX of them hand the next association to the 15 s watchdog alone. */
static volatile uint8_t   s_quick_drops;
/* BF1 §2.2: one one-shot for the whole scan — the 8 s of a deferral, the 2 s of a retry, and the
 * 15 s that owes the console its ending. The core holds every deadline and says which to arm. */
static esp_timer_handle_t s_scan_timer;

/* WM (§ docs/specs/wm-design.md): the Wi-Fi try machine. s_wtry is core state; the ONLY writer
 * is whoever holds s_wtry_mu (the httpd/serial/clock/radio-context handlers, the net task, and
 * this file's timer callback on tick), and every reader of the state takes the same mutex — the
 * FreeRTOS port is priority-inherited, so a radio-event handler transiently blocking the clock
 * task is the same shape the scan mutex already accepts. s_wtry_timer is the 30 s limit: a
 * third one-shot beside the retry/ap/watch timers, and the only thing it does on expiry is
 * post NET_CMD_WTRY_TICK — a settle can arm the retry timer, and arming belongs on the net
 * task. s_creds_ssid mirrors the NVS ssid at boot and at every successful commit (§2.4: it
 * survives reboot; the try itself does not) so a join while a try is busy can say WHICH
 * network it is busy with; net_factory_reset is the only place it is dropped. */
static orb_wtry_t         s_wtry;
static SemaphoreHandle_t  s_wtry_mu;
static esp_timer_handle_t s_wtry_timer;
static char               s_creds_ssid[NET_SSID_MAX + 1];

static esp_netif_t   *s_sta_netif;
static esp_netif_t   *s_ap_netif;
static httpd_handle_t s_server;
static nvs_handle_t   s_nvs;

static volatile bool s_sta_up;         /* has an IP */
static volatile bool s_associated;     /* the association is real; the lease may not be */
static volatile bool s_joining;        /* a user-initiated join is in flight */
static volatile bool s_provisioning;   /* booted with no credentials at all */
/* D4: this provisioning boot happened DESPITE credentials being present in
 * flash, so it is a recovery session with something to fall back to and it owns
 * a deadline. A factory boot (nothing stored) leaves this false forever: for that
 * device the AP is the only door there is, and rebooting returns to the same
 * branch. Latched once where the boot branch reads NVS, never re-read after. */
static volatile bool s_prov_recovery_session;
/* The boot's own JOIN is queued behind esp_wifi_start: STA_START must not connect first. */
static volatile bool s_boot_join;
/* BF1 §2.2.2: that connect is in flight until a lease or a refusal answers it. The window the
 * scan must not be started inside, and the reason a serial SCAN right after an update's reboot is
 * the one the driver refuses: the page reaches its Wi-Fi step within seconds (§2.1). Cleared by
 * both endings of a join, in on_ip() and the STA_DISCONNECTED arm, which is also what frees a
 * deferred scan. */
static volatile bool s_boot_connect_live;

/* ── D2: the reboot-to-provisioning intent flag ────────────────────────────
 * One word of RTC NOINIT memory, and nothing else. Chosen over NVS because its
 * retention is exactly the semantics wanted: it survives esp_restart() (the
 * bootloader only skips the segment, it does not clear it — esp_image_format.c:852
 * "Skipping RTC slow memory segment"; the section is (NOLOAD) in the S3
 * sections.ld.in:93, and no startup code zeroes it), but a power cycle wipes the
 * RTC domain and takes the request with it. A request interrupted by a power loss
 * therefore CANNOT strand the orb in AP mode, which an NVS key would.
 *
 * The noinit caveat is the reason this is a magic and not a bool: at cold
 * power-on the word holds whatever the SRAM came up with. Only the exact magic
 * counts, and the boot branch scrubs the word on every read, so one boot's
 * garbage can never be mistaken for intent and can never linger.
 *
 * Measured retention, bench 2026-10-13 (orb-B, this commit's probe build):
 * survives esp_restart() — rst:0xc RTC_SW_CPU_RST — and FORCES the provisioning
 * branch exactly once. Also survives a chip reset that keeps VDD applied: an
 * RTS-on-EN reset (rst:0x15 USB_UART_CHIP_RESET) came up forced as well, because
 * the RTC power domain never lost power. So "a power cycle clears it" means
 * removing VDD (unplug / brownout), NOT pressing the reset button — do not write
 * a recovery flow that assumes a button press cancels a pending request. The
 * safety argument does not rest on that assumption either way: D4's sojourn
 * bounds any forced session and the boot branch consumes the word on read, so the
 * worst a stale request can do is cost one extra provisioning boot. */
#define PROV_INTENT_MAGIC 0x4F524250u   /* 'O' 'R' 'B' 'P' */
static RTC_NOINIT_ATTR uint32_t s_prov_intent;

/* Pure so tools/host_tz_test.py can pin the garbage rows (0, all-ones, off-by-one)
 * that are the whole reason for a magic rather than a flag. */
static bool prov_intent_armed(uint32_t w)
{
    return w == PROV_INTENT_MAGIC;
}

/* Read-and-clear, called exactly once per boot by the boot branch. Zeroing on
 * every read (not only on a hit) is what keeps a cold-boot garbage word from
 * surviving to be misread later, and makes the request good for exactly one
 * provisioning boot. */
static bool prov_intent_consume(void)
{
    const bool armed = prov_intent_armed(s_prov_intent);
    s_prov_intent = 0;
    return armed;
}

/* Roll a just-armed request back. Only the armed-then-could-not-reboot path needs it:
 * leaving the word set would boot the next power cycle into a provisioning session
 * nobody asked for, and the caller just got a 500 telling it nothing happened. */
static void prov_intent_disarm(void)
{
    s_prov_intent = 0;
}
static volatile bool s_ap_up;          /* SoftAP is actually broadcasting */
/* Set only when a human asked for the AP (the config page / POST /wifi/ap).
 * It exists because every STA lease re-arms the AP timer with the short
 * CONFIG_ORB_NET_AP_HOLD_S backstop, which is right for the boot and rescue APs
 * — their whole purpose is to close once the orb is reachable — but fatal for a
 * manual one: the orb already HAS a lease the instant you open this AP, so the
 * fuse relights to 120 s while you are walking to your phone. Measured on orb-B
 * 2026-10-13: opened at 29.7 s logging "900 s hold", leased at 37.5 s, closed at
 * 157.5 s. The phone saw no SSID at all, which is how "I don't see the AP" was
 * produced twice. s_ap_hold_s is what the opener promised, so a short
 * backstop can never preempt a longer promise. */
static volatile uint32_t s_ap_hold_s;
/* §66: this boot is a setup boot (no stored network, or a requested/rescue session).
 * Set once by orb_net_start() before the radio runs; app_main reads the same answer
 * earlier through orb_net_setup_boot(). The AP exists only in such a boot. */
static bool s_setup_boot;
/* BF §4: credentials stored (INFO's wifi=). Set from the boot's read, a lease's commit and the
 * forget; read by the INFO verb on this same radio task, so no flash read answers it. */
static bool s_creds_stored;
static volatile int  s_rssi = -999;
static char          s_ip[16] = "";

/* Consecutive failed associations since the last lease. Drives BOTH the back-off
 * and the rescue-AP threshold, and is cleared only by a real lease — a device
 * that flaps on a marginal signal accumulates attempts and gets the AP, which is
 * the correct outcome: it cannot reach the LAN either. */
static volatile unsigned s_assoc_fails;
/* Set when a retry is armed, cleared when the attempt actually goes out. The
 * driver can report ONE failed association as TWO WIFI_EVENT_STA_DISCONNECTED
 * events (seen on the bench: attempt 1 at t+6.1 s, attempt 2 at t+8.5 s with a
 * 5 s timer in between). Without this latch the counter runs at double speed,
 * the ladder escalates on the duplicate, and the rescue AP opens after roughly
 * half the configured attempts. */
static volatile bool s_retry_pending;
/* The 802.11 reason code from the last disconnect, reported by /api/v1/status.
 * Chosen over "the orb is not connecting": 201 (network not here), 15 (wrong
 * key) and 2 (router let the auth lapse) look identical from the LAN and need
 * different fixes. Sticky through a later lease on purpose — after a flappy
 * night it is still the only evidence of what the router did. */
static volatile uint8_t s_last_reason;

/* Handlers below are registered by pointer, so the apply helper used by the
 * join endpoint needs a prototype ahead of its definition. */
static esp_err_t net_apply_sta_config(const char *ssid, const char *pass);
static esp_err_t net_apply_sta_config_at(const char *ssid, const char *pass, const uint8_t *bssid);

/* --------------------------------------------------------------------------
 * Heap instrumentation — the reason this build exists.
 * ------------------------------------------------------------------------ */
static void stage_probe(const char *stage)
{
#if CONFIG_ORB_NET_MEM_DEBUG
    const size_t i_free = heap_caps_get_free_size(MALLOC_CAP_INTERNAL);
    const size_t i_lrg  = heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL);
    const size_t d_free = heap_caps_get_free_size(MALLOC_CAP_INTERNAL | MALLOC_CAP_DMA);
    const size_t p_free = heap_caps_get_free_size(MALLOC_CAP_SPIRAM);
    /* INTERNAL is the column that decides whether this build works at all:
     * WiFi's RX/management buffers and lwIP's sockets must come from it, and it
     * is the one pool LVGL cannot dodge into PSRAM. Watch for the largest-block
     * collapse — fragmentation kills this build before free-bytes run out. */
    /* v1.9.16c F1 (bench C5): lwIP's tcpip task overflowed its 3072 B (sdkconfig
     * CONFIG_LWIP_TCPIP_TASK_STACK_SIZE) 0.8 s after a sta-connected line. Its least-ever
     * free stack rides every snapshot, so the bench reads the margin instead of guessing it:
     * bytes on the S3 (StackType_t is a byte), -1 before lwIP has started its task. */
    const TaskHandle_t tit = xTaskGetHandle("tiT");
    const int tit_hwm = tit ? (int)uxTaskGetStackHighWaterMark(tit) : -1;
    ESP_LOGI(TAG, "[heap] %-16s internal free=%u largest=%u | dma_free=%u | psram_free=%u | tiT_hwm=%d",
             stage, (unsigned)i_free, (unsigned)i_lrg, (unsigned)d_free, (unsigned)p_free, tit_hwm);
#else
    (void)stage;
#endif
}

/* --------------------------------------------------------------------------
 * Minimal JSON — one flat object of known keys.
 *
 * Deliberately not cJSON: these bodies are tiny, closed-schema, and generated by
 * our own page, so a bounded scan costs a few dozen lines and keeps the cJSON
 * component out of a build that budgets internal RAM by the kilobyte.
 * ------------------------------------------------------------------------ */
static const char *json_find(const char *body, size_t len, const char *key)
{
    const size_t klen = strlen(key);
    for (const char *p = body; (size_t)(p - body) + klen + 2 <= len; p++) {
        if (p[0] != '"') continue;
        if (strncmp(p + 1, key, klen) != 0 || p[1 + klen] != '"') continue;
        /* A match only counts at KEY position: the previous non-space character has
         * to be '{' or ',' (or the start of the body). Without that, the body
         * {"x":"tz","tz":"UTC"} matches the VALUE "tz" first, finds a ',' where a
         * colon belongs, and the real key later in the body is never reached — so a
         * perfectly good request gets a 400 it cannot explain. Short keys used as
         * values elsewhere are exactly what a client echoing its own state produces,
         * and the same helper parses ssid/pass, where a shadowed key would send the
         * device joining the wrong network. */
        const char *q = p;
        while (q > body && (q[-1] == ' ' || q[-1] == '\t' || q[-1] == '\n' || q[-1] == '\r')) q--;
        if (q > body && q[-1] != '{' && q[-1] != ',') continue;
        const char *v = p + klen + 2;                    /* past the closing quote */
        while (v < body + len && (*v == ' ' || *v == ':')) v++;
        return v;
    }
    return NULL;
}

static bool json_str(const char *body, size_t len, const char *key, char *out, size_t out_sz)
{
    const char *v = json_find(body, len, key);
    if (!v || *v != '"') return false;
    v++;                                                  /* past opening quote */
    size_t i = 0;
    bool    too_long = false;
    while (v < body + len && *v != '"') {
        if (*v == '\\') {                                 /* drop escape, keep value */
            v++;
            if (v >= body + len) break;
        }
        if (i + 1 >= out_sz) { too_long = true; break; }
        out[i++] = *v++;
    }
    out[i] = '\0';
    /* An overlong value is REJECTED, never silently truncated. Truncating is the
     * worse failure mode: a 40-char SSID quietly becoming its first 32 chars
     * sends the device hunting for a network that does not exist, and the user
     * gets an unexplained join failure with no hint that the name was too long.
     * (Caught by the host harness before this was ever flashed.) */
    if (too_long) return false;
    return i > 0;
}

/* (The numeric-argument helper lands with the option-registry endpoint
 * `POST /api/v1/menu` (docs/history/orb-manager-plan.md §5.3 item 8), which drives the
 * same opt_* rows the dial renders; carrying it unused would only trip
 * -Wunused-function. The older note here pointed at "PATCH /api/v1/settings in
 * Phase 4", and that numbering was the onboarding plan's own, not
 * app-platform-plan.md's P4, and no such endpoint is planned.) */

/* --------------------------------------------------------------------------
 * Timezone — device config, never a firmware constant.
 *
 * The zone is per-device state owned by whoever holds the device, so it lives in
 * the same `storage`/orb.net NVS as the credentials (and inherits surviving
 * nvs_flash_erase() for the same reason: a sealed clock on a wall must not lose
 * its settings because a different partition went corrupt).
 *
 * What is stored is what the client sent: one of the names below OR a RAW POSIX
 * string. Both are legal on the wire — there is no zoneinfo in this image
 * (esp_timezones is ~470 KB of it), so the named table is UI sugar over the
 * POSIX rules it resolves to, and accepting the raw form is what keeps every
 * zone reachable without a firmware change. Storing the name rather than
 * resolving-then-storing is deliberate: it lets /api/v1/config echo a value the
 * config page can match against its own <option> list, so a reloaded page
 * pre-selects the zone it was set to instead of showing a rule nobody typed.
 *
 * Nothing here knows about SNTP: TZ only interprets the epoch, it never sets it.
 * ------------------------------------------------------------------------ */
typedef struct { const char *name; const char *posix; const char *iana; const char *label; } tz_entry_t;

/* Keys are what the device STORES and resolves — IANA-style so they still
 * work as keys if esp_timezones ever lands — and they are frozen: NVS holds
 * the served string verbatim and tz_resolve() looks it up by key, so renaming
 * one silently un-sets every device already provisioned to it.
 * `iana` is the canonical spelling the phone world uses (Android reports
 * America/Chicago, never US/Central) and exists purely so the clock page can
 * match the phone's own zone to a table row exactly. `label` is the city a
 * person would recognize; the clock page renders "(GMT-06:00) Chicago", never
 * these keys, and never a POSIX rule — that was the old UX and the owner hated it.
 * The rules are the post-2007 POSIX forms — M3.2.0 = second Sunday
 * of March, the /n suffix naming the weekday the transition lands on. US/Arizona
 * is its own row precisely BECAUSE it is MST7 with no DST component: handing it
 * "MST7MDT,..." is the classic way to put a no-DST state an hour off for half the
 * year, and the only thing that ever catches that is someone glancing at the dial. */
static const tz_entry_t s_tz_tbl[] = {
    { "UTC",            "UTC0",                       "UTC",                 "UTC"                       },
    { "US/Eastern",     "EST5EDT,M3.2.0,M11.1.0",     "America/New_York",    "New York"                  },
    { "US/Central",     "CST6CDT,M3.2.0,M11.1.0",     "America/Chicago",     "Chicago"                   },
    { "US/Mountain",    "MST7MDT,M3.2.0,M11.1.0",     "America/Denver",      "Denver"                    },
    { "US/Pacific",     "PST8PDT,M3.2.0,M11.1.0",     "America/Los_Angeles", "Los Angeles"               },
    { "US/Arizona",     "MST7",                       "America/Phoenix",     "Phoenix (no clock change)"  },
    { "Europe/London",  "GMT0BST,M3.5.0/1,M10.5.0",   "Europe/London",       "London"                    },
    { "Europe/Berlin",  "CET-1CEST,M3.5.0,M10.5.0/3", "Europe/Berlin",       "Berlin"                    },
    { "Asia/Tokyo",     "JST-9",                      "Asia/Tokyo",          "Tokyo"                     },
    /* The rows below are NOT hand-typed rules: every one was generated from
     * the IANA zone of the same name by tools/host_tz_test.py's reference
     * derivation and machine-verified against it (host libc applying the
     * shipped string must reproduce zoneinfo minute-for-minute around every
     * transition of 2025-2028 — the test re-runs that proof on every
     * invocation). Re-generate rather than edit by hand: the classic failure
     * of hand-written zone tables is an /n time given in the wrong side's
     * local clock (EU rows ending M10.5.0/2 instead of /3), which is a whole
     * hour of silent wrongness for six months a year. Zones whose clock
     * changes follow a non-solar calendar (Asia/Jerusalem, Africa/Casablanca)
     * cannot be expressed as any static POSIX rule at all and are deliberately
     * absent — a phone there lands on the clock page's honest fixed-offset
     * row instead of a table entry that would drift. */
    { "America/Anchorage",             "ANCHO9ANCHOD8,M3.2.0,M11.1.0",              "America/Anchorage",               "Anchorage"                },
    { "Pacific/Honolulu",              "HONOL10",                                   "Pacific/Honolulu",                "Honolulu"                 },
    { "America/Toronto",               "TORON5TOROND4,M3.2.0,M11.1.0",              "America/Toronto",                 "Toronto"                  },
    { "America/Mexico_City",           "MEXIC6",                                    "America/Mexico_City",             "Mexico City"              },
    { "America/Guatemala",             "GUATE6",                                    "America/Guatemala",               "Guatemala City"           },
    { "America/Caracas",               "CARAC4",                                    "America/Caracas",                 "Caracas"                  },
    { "America/Bogota",                "BOGOT5",                                    "America/Bogota",                  "Bogota"                   },
    { "America/Lima",                  "LIMA5",                                     "America/Lima",                    "Lima"                     },
    { "America/Sao_Paulo",             "SAOPA3",                                    "America/Sao_Paulo",               "Sao Paulo"                },
    { "America/Santiago",              "SANTI4SANTID3,M9.1.0/0,M4.1.0/0",           "America/Santiago",                "Santiago"                 },
    { "America/Argentina/Buenos_Aires", "BUENO3",                                    "America/Argentina/Buenos_Aires",  "Buenos Aires"             },
    { "America/Montevideo",            "MONTE3",                                    "America/Montevideo",              "Montevideo"               },
    { "Europe/Paris",                  "PARIS-1PARISD-2,M3.5.0,M10.5.0/3",          "Europe/Paris",                    "Paris"                    },
    { "Europe/Madrid",                 "MADRI-1MADRID-2,M3.5.0,M10.5.0/3",          "Europe/Madrid",                   "Madrid"                   },
    { "Europe/Rome",                   "ROME-1ROMED-2,M3.5.0,M10.5.0/3",            "Europe/Rome",                     "Rome"                     },
    { "Europe/Athens",                 "ATHEN-2ATHEND-3,M3.5.0/3,M10.5.0/4",        "Europe/Athens",                   "Athens"                   },
    { "Europe/Bucharest",              "BUCHA-2BUCHAD-3,M3.5.0/3,M10.5.0/4",        "Europe/Bucharest",                "Bucharest"                },
    { "Europe/Kyiv",                   "KYIV-2KYIVD-3,M3.5.0/3,M10.5.0/4",          "Europe/Kyiv",                     "Kyiv"                     },
    { "Europe/Moscow",                 "MOSCO-3",                                   "Europe/Moscow",                   "Moscow"                   },
    { "Europe/Dublin",                 "DUBLI0DUBLID-1,M3.5.0/1,M10.5.0",           "Europe/Dublin",                   "Dublin"                   },
    { "Europe/Lisbon",                 "LISBO0LISBOD-1,M3.5.0/1,M10.5.0",           "Europe/Lisbon",                   "Lisbon"                   },
    { "Europe/Istanbul",               "ISTAN-3",                                   "Europe/Istanbul",                 "Istanbul"                 },
    { "Africa/Cairo",                  "CAIRO-2CAIROD-3,M4.5.5/0,M10.5.5/0",        "Africa/Cairo",                    "Cairo"                    },
    { "Africa/Lagos",                  "LAGOS-1",                                   "Africa/Lagos",                    "Lagos"                    },
    { "Africa/Nairobi",                "NAIRO-3",                                   "Africa/Nairobi",                  "Nairobi"                  },
    { "Africa/Johannesburg",           "JOHAN-2",                                   "Africa/Johannesburg",             "Johannesburg"             },
    { "Africa/Algiers",                "ALGIE-1",                                   "Africa/Algiers",                  "Algiers"                  },
    { "Africa/Tripoli",                "TRIPO-2",                                   "Africa/Tripoli",                  "Tripoli"                  },
    { "Asia/Dubai",                    "DUBAI-4",                                   "Asia/Dubai",                      "Dubai"                    },
    { "Asia/Karachi",                  "KARAC-5",                                   "Asia/Karachi",                    "Karachi"                  },
    { "Asia/Kolkata",                  "KOLKA-5:30",                                "Asia/Kolkata",                    "Kolkata"                  },
    { "Asia/Dhaka",                    "DHAKA-6",                                   "Asia/Dhaka",                      "Dhaka"                    },
    { "Asia/Tehran",                   "TEHRA-3:30",                                "Asia/Tehran",                     "Tehran"                   },
    { "Asia/Yangon",                   "YANGO-6:30",                                "Asia/Yangon",                     "Yangon"                   },
    { "Asia/Kathmandu",                "KATHM-5:45",                                "Asia/Kathmandu",                  "Kathmandu"                },
    { "Asia/Tashkent",                 "TASHK-5",                                   "Asia/Tashkent",                   "Tashkent"                 },
    { "Asia/Almaty",                   "ALMAT-5",                                   "Asia/Almaty",                     "Almaty"                   },
    { "Asia/Baku",                     "BAKU-4",                                    "Asia/Baku",                       "Baku"                     },
    { "Asia/Bangkok",                  "BANGK-7",                                   "Asia/Bangkok",                    "Bangkok"                  },
    { "Asia/Singapore",                "SINGA-8",                                   "Asia/Singapore",                  "Singapore"                },
    { "Asia/Hong_Kong",                "HONGK-8",                                   "Asia/Hong_Kong",                  "Hong Kong"                },
    { "Asia/Shanghai",                 "SHANG-8",                                   "Asia/Shanghai",                   "Shanghai"                 },
    { "Asia/Taipei",                   "TAIPE-8",                                   "Asia/Taipei",                     "Taipei"                   },
    { "Asia/Seoul",                    "SEOUL-9",                                   "Asia/Seoul",                      "Seoul"                    },
    { "Australia/Perth",               "PERTH-8",                                   "Australia/Perth",                 "Perth"                    },
    { "Australia/Brisbane",            "BRISB-10",                                  "Australia/Brisbane",              "Brisbane"                 },
    { "Australia/Adelaide",            "ADELA-9:30ADELAD-10:30,M10.1.0,M4.1.0/3",   "Australia/Adelaide",              "Adelaide"                 },
    { "Australia/Darwin",              "DARWI-9:30",                                "Australia/Darwin",                "Darwin"                   },
    { "Australia/Hobart",              "HOBAR-10HOBARD-11,M10.1.0,M4.1.0/3",        "Australia/Hobart",                "Hobart"                   },
    { "Pacific/Auckland",              "AUCKL-12AUCKLD-13,M9.5.0,M4.1.0/3",         "Pacific/Auckland",                "Auckland"                 },
    { "Pacific/Fiji",                  "FIJI-12",                                   "Pacific/Fiji",                    "Fiji"                     },
    { "Pacific/Apia",                  "APIA-13",                                   "Pacific/Apia",                    "Apia"                     },
    { "Pacific/Chatham",               "CHATH-12:45CHATHD-13:45,M9.5.0/2:45,M4.1.0/3:45", "Pacific/Chatham",                 "Chatham Islands"          },
};
#define NET_TZ_N ((int)(sizeof(s_tz_tbl) / sizeof(s_tz_tbl[0])))

/* The setting exactly as NVS holds it ("" = never set = UTC). Kept in RAM
 * because /api/v1/status is polled at a few Hz by the config page and must not
 * touch flash to say what zone it is in. Written only from orb_net_start() and
 * the serial httpd task, so no lock is needed. */
static char s_tz[NET_TZ_MAX + 1];

/* The name exactly as NVS holds it ("" = unnamed), mirrored in RAM for the same
 * reason s_tz is: /api/v1/status is polled at a few Hz and must not touch flash
 * to say what it is called. Same writer rule — orb_net_start() and the serial
 * httpd task — so no lock. */
static char s_name[NET_NAME_MAX + 1];

/* The radio mode as NVS holds it ("" = station, "ap" = isolated AP-only), mirrored
 * in RAM for the same reason as s_name: the boot branch and /api/v1/status both read
 * it, and neither should touch flash to say how the device is configured to behave.
 * Only net_mode_load() at boot and net_mode_set() write it. */
static char s_mode[NET_MODE_MAX + 1];

/* One-shot flag set by a serial SCAN command on a configured orb (state c), telling
 * scan_collect() to also mirror the results to the console as PROVSCAN lines exactly
 * as the provisioning boot does. The page scan stays quiet; a hub that asked over the
 * wire gets the list it could not fetch over a LAN it deliberately has no route to.
 * Cleared after one emission so an ordinary later scan is not echoed too. */
static volatile bool s_serial_scan_wanted;



/* Days since 1970-01-01 for a broken-down date (Howard Hinnant's civil-days
 * algorithm; exact across the whole Gregorian range this device can hold).
 * Hand-rolled because this newlib has NO timegm(): its libc.a exports tzset,
 * localtime_r and gmtime_r but not timegm, so the plan's "two timegm() calls and
 * subtract" cannot even be declared, let alone linked. */
static long days_from_civil(long y, long m, long d)
{
    y -= (m <= 2);
    const long era = (y >= 0 ? y : y - 399) / 400;
    const long yoe = y - era * 400;
    const long doy = (153 * (m + (m > 2 ? -3 : 9)) + 2) / 5 + d - 1;
    const long doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    return era * 146097 + doe - 719468;
}

/* Minutes EAST of UTC in effect at `at` — measured, never asked for. Asked for
 * is not an option: this newlib only populates tm_gmtoff on the zoneinfo path,
 * and the DST decision cached by the last tzset() belongs to whatever the clock
 * said AT THAT MOMENT, which on the post-power-cut path is 1970. Diffing
 * localtime against gmtime of the SAME instant is correct in both directions,
 * honors DST, and trusts no library state. */
static int tz_offset_min(time_t at)
{
    struct tm lt, gt;
    if (!localtime_r(&at, &lt) || !gmtime_r(&at, &gt)) return 0;
    const long dl = days_from_civil((long)lt.tm_year + 1900, (long)lt.tm_mon + 1, lt.tm_mday);
    const long dg = days_from_civil((long)gt.tm_year + 1900, (long)gt.tm_mon + 1, gt.tm_mday);
    return (int)(((dl - dg) * 86400L + (long)(lt.tm_hour - gt.tm_hour) * 3600L
                  + (long)(lt.tm_min - gt.tm_min) * 60L
                  + (long)(lt.tm_sec - gt.tm_sec)) / 60);
}

/* NULL when acceptable, else the reason to hand back in the 400. Printable ASCII
 * only and no quote/backslash, because this value is echoed straight into JSON by
 * /api/v1/status and /api/v1/config. That check is not belt-and-braces:
 * json_str() DROPS the backslash of an escape and keeps the character after it,
 * so {"tz":"A\"B"} arrives here as the three characters A"B — a stored quote
 * would let a client forge keys inside the device's own replies.
 *
 * A malformed-but-printable rule ("XX3") is deliberately ACCEPTED, per the plan:
 * newlib degrades it to UTC silently rather than failing, and the safety valve is
 * the tz_offset echo — the page can then ask "showing +0:00, right?" instead of
 * the owner staring at a wrong dial wondering what happened. */
static const char *tz_reject_reason(const char *tz)
{
    size_t n = 0;
    for (const char *p = tz; *p; p++, n++) {
        const unsigned char c = (unsigned char)*p;
        if (c < 0x20 || c > 0x7e)  return "tz must be printable ASCII";
        if (c == '"' || c == '\\') return "tz may not contain quotes";
    }
    if (n == 0) return "tz empty (send \"UTC\")";
    if (n > NET_TZ_MAX) return "tz too long";
    return NULL;
}

/* NULL when acceptable, else the reason to hand back in the 400.
 *
 * Printable ASCII only, no quote and no backslash, for the same reason and by the
 * same argument as tz_reject_reason: the value is echoed straight into JSON with
 * %s by /api/v1/status, and json_str() DROPS the backslash of an escape and keeps
 * the character after it — so an accepted escape sequence becomes a stored quote
 * one hop later, and a stored quote lets the client forge keys inside the
 * device's own replies.
 *
 * Two checks tz does not have, and both exist because a SECOND component now
 * enforces this string. orbfleet.cleanWord collapses runs of whitespace with
 * strings.Fields and rejects < and >. A device that accepted "  Hall  " would
 * store a string the hub would have cleaned before sending, so the operator's
 * own card and the orb's own status line would disagree by invisible bytes —
 * precisely the drift this change sets out to remove. Refusing an unnormalized
 * value is cheaper than normalizing it here and then disagreeing about who did
 * the normalizing: the hub has already collapsed the spaces before it dials, so
 * anything arriving here that still needs collapsing came from a client that did
 * not go through the card.
 *
 * The visible consequence of putting the rules on the device rather than trusting
 * the card: a non-Latin name the hub used to store ("Café") is now refused here,
 * and the card surfaces that refusal rather than storing a word the orb will
 * never answer to. The hub rejects it before dialing — see the ASCII guard in
 * orbfleet.cleanNameASCII — so the operator sees one message, not a 400 from an
 * IP. */
static const char *name_reject_reason(const char *name)
{
    size_t n = 0;
    char prev = ' ';
    for (const char *p = name; *p; p++, n++) {
        const unsigned char c = (unsigned char)*p;
        if (c < 0x20 || c > 0x7e)  return "name must be printable ASCII";
        if (c == '"' || c == '\\') return "name may not contain quotes";
        if (c == '<' || c == '>')  return "name may not contain angle brackets";
        if (c == ' ' && prev == ' ') return "name may not contain a double space";
        prev = c;
    }
    if (n == 0) return "name empty (send \"\" to clear)";
    if (n > NET_NAME_MAX) return "name too long";
    if (name[0] == ' ' || name[n - 1] == ' ') return "name may not start or end with a space";
    return NULL;
}

/* Pull the "name" out of a request body, same contract and same reasoning as
 * tz_body_value: *present distinguishes an absent key from {"name":""}, and the
 * escape scan runs BEFORE json_str() because that helper would hand back the
 * collapsed form of an escape and the guard above would then wave through what it
 * cannot see. Empty is a legitimate CLEAR here, not an error the way an empty tz
 * would be meaningless. */
static const char *name_body_value(const char *body, size_t len, char *out, size_t out_sz,
                                   bool *present)
{
    out[0] = '\0';
    *present = false;
    const char *v = json_find(body, len, NET_NAME_KEY);
    if (!v) return NULL;
    *present = true;
    if (v[0] == '"' && v[1] == '"') return NULL;                 /* clear it */
    for (const char *p = v + 1; p < body + len && *p != '"'; p++) {
        if (*p == '\\') return "name may not contain an escape";
    }
    if (!json_str(body, len, NET_NAME_KEY, out, out_sz)) return "name not a string, or too long";
    return NULL;
}

/* Pull the optional "tz" out of a request body: *present says whether the key was
 * there at all, out carries the value, and "" means an explicit {"tz":""}, i.e.
 * clear back to never-set. Returns NULL to accept, else the reason to 400.
 *
 * The empty case has to be looked for BEFORE json_str(): that helper reports a
 * missing-quote, an empty value, and an overlong one all as plain false, but here
 * empty and overlong mean opposite things — one is a request to clear the zone,
 * the other is a truncated value that must never reach flash. */
static const char *tz_body_value(const char *body, size_t len, char *out, size_t out_sz,
                                 bool *present)
{
    out[0] = '\0';
    *present = false;
    const char *v = json_find(body, len, NET_TZ_KEY);
    if (!v) return NULL;
    *present = true;
    if (v[0] == '"' && v[1] == '"') return NULL;                 /* clear it */
    /* Refuse an escape outright, for the same reason net_tz_set validates before
     * it writes: json_str() DROPS the backslash and keeps the character after it,
     * so {"tz":"EST5EDT\t"} would otherwise arrive at the guard as the printable
     * 8 characters EST5EDTt — stored, applied as TZ, silently not what anyone
     * typed. A POSIX rule has no use for a backslash, so the escape itself is
     * what is wrong here, not its collapsed result. A RAW control byte is a
     * separate case that this loop must not try to handle: 0x09 in a JSON string
     * is illegal but this parser never checks, and only tz_reject_reason, which
     * sees the decoded value, catches it. */
    for (const char *p = v + 1; p < body + len && *p != '"'; p++) {
        if (*p == '\\') return "tz may not contain an escape";
    }
    if (!json_str(body, len, NET_TZ_KEY, out, out_sz)) return "tz not a string, or too long";
    return NULL;
}

/* Table name -> its POSIX rule. Anything unrecognised IS already the rule. */
static void tz_resolve(const char *stored, char *out, size_t out_sz)
{
    for (int i = 0; i < NET_TZ_N; i++) {
        if (strcmp(s_tz_tbl[i].name, stored) == 0) {
            snprintf(out, out_sz, "%s", s_tz_tbl[i].posix);
            return;
        }
    }
    snprintf(out, out_sz, "%s", stored[0] ? stored : "UTC0");
}

/* setenv + tzset is precisely IDF's own documented runtime pattern — the same
 * pair esp_timezones' esp_timezone_set() uses, and the one in
 * docs/en/api-reference/system/system_time.rst — so changing the zone from the
 * httpd task while the LVGL task renders is a supported call shape, not a novel
 * (newlib takes its own tz lock inside localtime_r for exactly this reason).
 * The dial needs no notification: compose_now() calls localtime_r 13x a second,
 * so the frame after this is already in the new zone — no reboot, and the owner
 * sees the dial move under their hand. */
static void tz_apply(const char *stored)
{
    char posix[NET_TZ_MAX + 1];
    tz_resolve(stored, posix, sizeof(posix));
    setenv("TZ", posix, 1);
    tzset();
    ESP_LOGI(TAG, "tz: \"%s\" -> TZ=\"%s\" (%d min east of UTC)", stored, posix,
             tz_offset_min(time(NULL)));
}

/* Load + apply during bring-up. A stored value that no longer validates (a
 * hand-written NVS, or firmware that has since tightened tz_reject_reason)
 * degrades to UTC and says so in the log: the alternative is feeding setenv()
 * garbage, which newlib would also turn into UTC — just with nobody told. */
static void net_tz_load(void)
{
    s_tz[0] = '\0';
    size_t sz = sizeof(s_tz);
    if (nvs_get_str(s_nvs, NET_TZ_KEY, s_tz, &sz) != ESP_OK) s_tz[0] = '\0';
    const char *why = s_tz[0] ? tz_reject_reason(s_tz) : NULL;
    if (why) {
        ESP_LOGW(TAG, "stored tz rejected (%s); using UTC", why);
        s_tz[0] = '\0';
    }
    tz_apply(s_tz);
}

/* Validate, persist, apply — in that order, so a zone the device will not accept
 * is never in flash and one it does survives the next reboot before the HTTP
 * reply claims it is set (the same persist-before-apply rule POST /wifi/join
 * follows, and the same reason: the user is not watching a serial console).
 *
 * "" is the one value that does not need validating: it is an explicit CLEAR, back
 * to the never-set state the device boots in, so the key is erased rather than
 * written empty — status then reads "UTC" from the same code path as a factory
 * device, not from a special case around a stored empty string. */
static const char *net_tz_set(const char *tz)
{
    if (!tz[0]) {
        nvs_erase_key(s_nvs, NET_TZ_KEY);
        nvs_commit(s_nvs);
        s_tz[0] = '\0';
        tz_apply(s_tz);
        return NULL;
    }
    const char *why = tz_reject_reason(tz);
    if (why) return why;
    if (nvs_set_str(s_nvs, NET_TZ_KEY, tz) != ESP_OK) return "tz not stored (nvs)";
    /* The value is in flash and in s_tz either way, so a failed commit costs
     * durability, not correctness — say which it cost instead of failing a
     * request whose effect the user can already see on the dial. */
    if (nvs_commit(s_nvs) != ESP_OK) ESP_LOGW(TAG, "tz: commit failed (kept until reboot)");
    snprintf(s_tz, sizeof(s_tz), "%s", tz);
    tz_apply(s_tz);
    return NULL;
}

/* Load during bring-up, right beside net_tz_load(). A stored value that no longer
 * validates (a hand-written NVS, or firmware that has since tightened
 * name_reject_reason) degrades to unnamed rather than being echoed: status would
 * otherwise put bytes into a JSON string that the device's own guard says do not
 * belong there. Degrading is safe here in a way it is not for tz — an unnamed orb
 * still announces itself by MAC and still works. */
static void net_name_load(void)
{
    s_name[0] = '\0';
    size_t sz = sizeof(s_name);
    if (nvs_get_str(s_nvs, NET_NAME_KEY, s_name, &sz) != ESP_OK) s_name[0] = '\0';
    const char *why = s_name[0] ? name_reject_reason(s_name) : NULL;
    if (why) {
        ESP_LOGW(TAG, "stored name rejected (%s); leaving unnamed", why);
        s_name[0] = '\0';
    }
}

/* Validate, then persist, then mirror in RAM — the order net_tz_set() uses and for
 * the same reason: a value the device will not echo must never reach flash.
 *
 * "" is an explicit CLEAR and erases the key rather than writing it empty, so
 * status reads the same "" from a cleared orb and from a factory one, with no
 * special case around a stored empty string.
 *
 * Nothing applies. A zone changes what the dial shows the instant it lands; a name
 * changes nothing the device displays today, so the only effect worth reporting is
 * the one the caller already has — the value it just sent. */
static const char *net_name_set(const char *name)
{
    if (!name[0]) {
        nvs_erase_key(s_nvs, NET_NAME_KEY);
        nvs_commit(s_nvs);
        s_name[0] = '\0';
        return NULL;
    }
    const char *why = name_reject_reason(name);
    if (why) return why;
    if (nvs_set_str(s_nvs, NET_NAME_KEY, name) != ESP_OK) return "name not stored (nvs)";
    /* Same rule as the tz commit below: the value is in flash and in s_name
     * either way, so a failed commit costs durability across a reboot, not the
     * correctness of the reply the caller is about to see. */
    if (nvs_commit(s_nvs) != ESP_OK) ESP_LOGW(TAG, "name: commit failed (kept until reboot)");
    snprintf(s_name, sizeof(s_name), "%s", name);
    return NULL;
}

/* Load the mode once at boot, before the branch that reads it. Anything other than
 * the exact "ap" string — absent, corrupt, "AP" — reads as the station default, so a
 * half-written value never strands an orb unreachable from its own network. */
static void net_mode_load(void)
{
    s_mode[0] = '\0';
    size_t sz = sizeof(s_mode);
    if (nvs_get_str(s_nvs, NET_MODE_KEY, s_mode, &sz) != ESP_OK) s_mode[0] = '\0';
    if (strcmp(s_mode, "ap") != 0) { s_mode[0] = '\0'; return; }
    /* §66: the persistent AP-only mode is gone. A board that stored it is migrated
     * once, loudly — it changes behaviour under its owner, so it says so. */
    nvs_erase_key(s_nvs, NET_MODE_KEY);
    nvs_commit(s_nvs);
    s_mode[0] = '\0';
    ESP_LOGW(TAG, "mode: the stored AP-isolated mode was cleared (the orb is a network "
                  "device; the hotspot is only for setup)");
}

/* Validate, persist, mirror — the net_tz_set()/net_name_set() order, and it changes
 * NOTHING live: the mode is a boot-time choice, so the caller reboots to make it real
 * (see the MODE serial command and POST /api/v1/wifi/mode). Returns NULL on success. */
static const char *net_mode_set(const char *mode)
{
    bool to_ap = false;
    if (!strcmp(mode, "ap")) return "the orb is a network device; the AP-only mode is gone";
    else if (!strcmp(mode, "sta") || !mode[0]) to_ap = false;
    else return "mode must be 'sta'";
    if (to_ap) {
        if (nvs_set_str(s_nvs, NET_MODE_KEY, "ap") != ESP_OK) return "mode not stored (nvs)";
    } else {
        nvs_erase_key(s_nvs, NET_MODE_KEY);   /* absent is the station default */
    }
    if (nvs_commit(s_nvs) != ESP_OK) ESP_LOGW(TAG, "mode: commit failed (kept until reboot)");
    snprintf(s_mode, sizeof(s_mode), "%s", to_ap ? "ap" : "");
    return NULL;
}

/* ---- the zone table, as the OS's other readers see it (see orb_net.h) -------
 *
 * Thin accessors over the one table this file already serves, each reaching the
 * model through the same helpers the HTTP handlers use. Nothing here validates
 * twice: a write goes through net_tz_set(), the same call POST /api/v1/config
 * makes after its body parse. */
int orb_net_tz_count(void)
{
    return NET_TZ_N;
}

/* The broker's D17 door (main/app/orb_svc.c): the OWNER's offset at any
 * instant, minutes east of UTC, DST-aware — the same measured localtime-vs-
 * gmtime diff the tz echo on /api/v1/status shows. Reports the zone, never
 * sets it: net_tz_set() stays the single write door (one behaviour, three
 * doors), and no app ever receives a struct tm or a source name. Sits with
 * the accessors, not with its computation, so the tz host suite's lifted
 * block stays the pure-C slice it was. */
esp_err_t orb_net_tz_offset(time_t when, int32_t *offset_min)
{
    if (!offset_min) return ESP_ERR_INVALID_ARG;
    *offset_min = (int32_t)tz_offset_min(when);
    return ESP_OK;
}

const char *orb_net_tz_key(int i)
{
    if (i < 0 || i >= NET_TZ_N) return "";
    return s_tz_tbl[i].name;
}

const char *orb_net_tz_iana(int i)
{
    if (i < 0 || i >= NET_TZ_N) return "";
    return s_tz_tbl[i].iana;
}

const char *orb_net_tz_label(int i)
{
    if (i < 0 || i >= NET_TZ_N) return "";
    return s_tz_tbl[i].label;
}

const char *orb_net_tz_current(void)
{
    return s_tz[0] ? s_tz : "UTC";
}

int orb_net_tz_current_index(void)
{
    /* Match on the key the dial would have stored, and fall back to the row that
     * resolves to the same place: a zone set from the phone by IANA name, or a raw
     * POSIX rule typed into the page, is still one of these rows in effect, and a
     * picker with nothing highlighted reads as "the dial has no zone". */
    const char *cur = orb_net_tz_current();
    char posix[NET_TZ_MAX + 1];
    tz_resolve(s_tz, posix, sizeof(posix));

    for (int i = 0; i < NET_TZ_N; i++) {
        if (strcmp(s_tz_tbl[i].name, cur) == 0) return i;
    }
    for (int i = 0; i < NET_TZ_N; i++) {
        if (strcmp(s_tz_tbl[i].posix, posix) == 0) return i;
    }
    return -1;
}

/* The home location's door into the same write (orb_home.c): a table key or a
 * rule, through net_tz_set() and nothing else, so its validation and the
 * persist-before-apply order hold for a zone that arrived as coordinates. */
const char *orb_net_tz_set_str(const char *tz)
{
    if (!tz) return "no zone";
    const char *why = net_tz_set(tz);
    if (why) ESP_LOGW(TAG, "home tz: \"%s\" refused (%s)", tz, why);
    return why;
}

int orb_net_tz_find_iana(const char *iana)
{
    if (!iana || !iana[0]) return -1;
    for (int i = 0; i < NET_TZ_N; i++)
        if (strcmp(s_tz_tbl[i].iana, iana) == 0) return i;
    return -1;
}

const char *orb_net_name(void)
{
    return s_name;
}

int orb_net_name_max(void)
{
    return NET_NAME_MAX;
}

void orb_net_forget_network_on_radio(void)
{
    const esp_err_t e1 = nvs_erase_key(s_nvs, "ssid");
    const esp_err_t e2 = nvs_erase_key(s_nvs, "pass");
    const esp_err_t ec = nvs_commit(s_nvs);
    s_creds_stored = false;
    ESP_LOGW(TAG, "network forgotten (the orb's new owner asked for it): %s/%s/%s",
             esp_err_to_name(e1), esp_err_to_name(e2), esp_err_to_name(ec));
}

esp_err_t orb_net_name_set(const char *name)
{
    if (!name) return ESP_ERR_INVALID_ARG;
    /* net_name_set() and nothing else, which is the whole point of the accessor:
     * the dial, the page and the hub cannot end up with three different rules
     * about what a name may contain. The reason string is logged rather than
     * returned because the caller gets the useful half of it in ESP_FAIL — the
     * prose is device-side and about a value the caller already holds. */
    const char *why = net_name_set(name);
    if (why) {
        ESP_LOGW(TAG, "name: refused (%s)", why);
        return ESP_FAIL;
    }
    ESP_LOGI(TAG, "name: set to \"%s\"", s_name);
    return ESP_OK;
}

/* --------------------------------------------------------------------------
 * WiFi event handling + the radio task
 * ------------------------------------------------------------------------ */

/* Exponential association back-off: 5 s, 10, 20, 40, 80, then 120 s forever.
 *
 * A wrong passphrase is retried indefinitely — there is no "give up" state for
 * a wall clock, since the network may come back after a power cut — so a fixed
 * 5 s cadence means forever-hammering an AP that has already said no. That is
 * not hypothetical here: the bench router's WPA3/SAE implementation rate-limits
 * eager clients, which has been extending every flash cycle this session by a
 * minute or two. Back-off keeps the first ~30 s eager (where a transient
 * dropout actually lives) and goes quiet after that.
 *
 * The same counter decides when the rescue AP opens, so the ladder IS the clock
 * that says "this network is not coming back by itself". attempt is 1-based.
 * Pure, so the host test can check the ladder without a radio. */
static uint32_t retry_delay_s(unsigned attempt)
{
    if (attempt < 2) return NET_STA_RETRY_S;
    uint32_t d = NET_STA_RETRY_S;
    for (unsigned i = 1; i < attempt; i++) {
        if (d >= NET_STA_RETRY_MAX_S) break;
        d *= 2U;
    }
    return d > NET_STA_RETRY_MAX_S ? NET_STA_RETRY_MAX_S : d;
}

/* Re-evaluation period for an AP that is open because there is no lease. The
 * AP is never closed merely for being old — it closes when the station gets a
 * lease (see NET_CMD_AP_EXPIRED), so this only re-arms the check. */
#define NET_AP_RECHECK_S 300

/* v1.9.17 (owner 2026-12-04, v1.9.16: "after I put in the wifi it stays on the AP/QR for a long
 * time; eventually it rebooted but it took forever"). A setup boot ends at its lease with a reboot
 * into the dial (ap_close -> setup_reboot), and every lease waited out CONFIG_ORB_NET_AP_HOLD_S
 * first: bench v1.9.16e E0 (the site's cable setup) closed at 13121.07 s, exactly 120 s after the
 * last lease at 13001.05 s, with the QR on the glass the whole time. That hold exists for ONE
 * reader: the phone on the hotspot whose captive page shows the confirmation (Kconfig
 * ORB_NET_AP_HOLD_S: closing the AP takes the page away). So the close is decided by who asked:
 *
 *   a cable join (serial PROV: /setup, Orb Manager) -> SETUP_DONE_GRACE_S. The person is at the
 *       computer, no page lives on the hotspot. The grace is for the lines /setup sends after it
 *       reads `associated` (HOME at +1.5 s), which a reboot in flight would lose.
 *   a page join with a phone still on the hotspot   -> the rest of the hold, as before (the page's
 *       Done closes it at once, POST /api/v1/wifi/ap).
 *   a page join and the hotspot is empty            -> SETUP_AP_EMPTY_S, never past the hold: the
 *       page left with the phone. Not 0: when the station joins the router on another channel the
 *       AP follows it and the phone drops and comes back; a rejoin puts the hold back.
 *
 * Pure, so tools/host_setup_done_test.py pins it and its mutants. Every answer is at most
 * hold_left_s, so nothing here can keep the open hotspot longer than the hold always did. */
#define SETUP_DONE_GRACE_S 4
#define SETUP_AP_EMPTY_S   10
static uint32_t setup_ap_close_in_s(bool cable_join, unsigned stations, uint32_t hold_left_s)
{
    uint32_t want = hold_left_s;
    if (cable_join)         want = SETUP_DONE_GRACE_S;
    else if (stations == 0) want = SETUP_AP_EMPTY_S;
    return want < hold_left_s ? want : hold_left_s;
}

/* The glass's word on it (orb_net_setup_joined): the joined card, held for the phone or
 * restarting. Written on the radio task, read by the setup screen's LVGL task. */
enum { SETUP_PHASE_NONE = 0, SETUP_PHASE_PHONE = 1, SETUP_PHASE_CLOSING = 2 };
static bool setup_phase_closing(bool cable_join, unsigned stations)
{
    return cable_join || stations == 0;
}
static bool              s_join_cable;      /* RADIO TASK: the last join came over the cable  */
static volatile unsigned s_ap_sta_n;        /* event loop: phones on the hotspot now          */
static int64_t           s_ap_deadline_us;  /* RADIO TASK: the lease's hold ends here (0: none) */
static volatile uint8_t  s_setup_phase;     /* SETUP_PHASE_*                                  */
static char              s_setup_ssid[NET_SSID_MAX + 1];   /* the joined network, for the glass */

/* arg carries the AP hold seconds; ssid/pass carry a join's credentials. They
 * travel inside the message rather than in a shared static so the queue is the
 * only lock needed: two browsers submitting at once cannot interleave one
 * join's ssid with the other's password. ~104 B x 8 slots of internal RAM. */
typedef struct {
    int  cmd;
    int  arg;
    char ssid[NET_SSID_MAX + 1];
    char pass[NET_PASS_MAX + 1];
} net_msg_t;

static void net_post(int cmd, int arg)
{
    if (!s_net_q) return;               /* before bring-up: nothing to notify */
    const net_msg_t m = { .cmd = cmd, .arg = arg };
    if (xQueueSend(s_net_q, &m, 0) != pdTRUE)
        ESP_LOGW(TAG, "net queue full; dropped cmd %d", cmd);
}

/* Join variant of net_post(): carries the credentials so the radio task, and
 * nothing else, is the task that touches the station. Blocks briefly instead of
 * dropping — a join silently discarded from a full queue would have the device
 * telling the browser "joining" while never having tried. Returns false only
 * when the queue does not exist (bring-up OOM), letting the caller fall back.
 * v1.9.17: `cable` (arg 1) says the pair came over the console, which decides how long a
 * setup boot's hotspot outlives the lease (setup_ap_close_in_s). */
static bool net_post_join(const char *ssid, const char *pass, bool cable)
{
    if (!s_net_q) return false;
    net_msg_t m = { .cmd = NET_CMD_JOIN, .arg = cable ? 1 : 0 };
    snprintf(m.ssid, sizeof(m.ssid), "%s", ssid);
    snprintf(m.pass, sizeof(m.pass), "%s", pass ? pass : "");
    return xQueueSend(s_net_q, &m, pdMS_TO_TICKS(200)) == pdTRUE;
}

/* ---------------- pending (unverified) credentials, D3 ----------------
 * The submitted pair waits here, not in NVS, until a lease proves it works.
 * Both doors used to nvs_set_str() the moment the form was accepted, so one
 * mistyped passphrase overwrote a working credential and took the orb off its
 * network with nothing to fall back to (bench 2026-10-13). A lease is the only
 * evidence a network can give that the pair is right, so the write rides it.
 *
 * Written only by the net task inside NET_CMD_JOIN, and read and cleared only by
 * the net task inside NET_CMD_STORE_CREDS — which on_ip() merely POSTS, carrying
 * nothing, so no buffer here is ever touched by two tasks and the queue stays the
 * only ordering needed, exactly as for net_msg_t's own credential fields. ~100 B
 * static, in internal RAM, unconditionally: this is the code that decides what a
 * device boots with, and it must not depend on an optional feature. */
static char s_pend_ssid[NET_SSID_MAX + 1];
static char s_pend_pass[NET_PASS_MAX + 1];
/* Mirrors pend_any() for the one reader that must not touch the buffers: on_ip()
 * runs on the default event loop, and a single bool is the only cross-task read
 * worth having here. Stale-by-one-tick is safe in either direction — it can only
 * skip or duplicate an idempotent write, never invent a credential. */
static volatile bool s_pend_valid;

/* Does this lease authorise a credential write? Both terms are needed. Pending
 * without join intent is a boot-time auto-retry of what flash already holds, and
 * writing that back is a no-op at best. Join intent without a pending pair cannot
 * happen (NET_CMD_JOIN sets both), and must not clear or write anything either. */
static bool lease_verifies_creds(bool pending, bool joining)
{
    return pending && joining;
}

static void pend_set(const char *ssid, const char *pass)
{
    snprintf(s_pend_ssid, sizeof(s_pend_ssid), "%s", ssid ? ssid : "");
    snprintf(s_pend_pass, sizeof(s_pend_pass), "%s", pass ? pass : "");
    s_pend_valid = s_pend_ssid[0] != '\0';
}

static bool pend_any(void) { return s_pend_ssid[0] != '\0'; }

static void pend_clear(void) { s_pend_ssid[0] = '\0'; s_pend_pass[0] = '\0'; s_pend_valid = false; }

/* Empty passphrase means an OPEN network, and the stored key must be removed
 * rather than set to "": a blank pass left in flash reads back as a configured
 * credential, and the orb then retries an enterprise association the AP never
 * offered. Pure and pinned by tools/host_tz_test.py, because both doors used to
 * spell this branch inline and a typo here silently strands a device. */
static bool creds_erase_key(const char *pass)
{
    return pass == NULL || pass[0] == '\0';
}

/* Write the pair a lease just vouched for. */
static void creds_commit(const char *ssid, const char *pass)
{
    if (!ssid || ssid[0] == '\0') return;
    const esp_err_t e1 = nvs_set_str(s_nvs, "ssid", ssid);
    const esp_err_t e2 = creds_erase_key(pass) ? nvs_erase_key(s_nvs, "pass")
                                              : nvs_set_str(s_nvs, "pass", pass);
    nvs_commit(s_nvs);
    if (e1 == ESP_OK) s_creds_stored = true;
    if (s_creds_stored) {
        /* WM: the mirror of the stored ssid, kept current for the busy answer's `from` and
         * for the return that follows a failed try: NVS stays the authority, and boot
         * re-reads it into this buffer, so the mirror survives a reboot while a try itself
         * never does. */
        strlcpy(s_creds_ssid, ssid, sizeof s_creds_ssid);
    }
    if (e1 != ESP_OK || (e2 != ESP_OK && e2 != ESP_ERR_NVS_NOT_FOUND))
        ESP_LOGE(TAG, "creds for \"%s\" NOT stored (%s/%s) — this lease will not "
                      "survive a reboot", ssid, esp_err_to_name(e1), esp_err_to_name(e2));
    else
        ESP_LOGW(TAG, "credentials for \"%s\" accepted by the network and now "
                      "stored (the pair the orb will boot with)", ssid);
}

/* Erase the whole application store, then let the caller reboot into the
 * first-boot branch. This is a FACTORY reset: the literal `ALL` in the verb is the
 * scope, so the theme choice, the grant words, every per-app setting and secret, the
 * fault ledger and the idle-dim timeout die with the credentials. `storage` carries
 * all of those as separate namespaces (orb.net, orb.settings, orb.apps, orb.grants,
 * orb.fault, orb.idle, orb.app<slot>), and erasing the partition rather than a list
 * of names is what keeps this honest when a new namespace lands.
 * One thing is deliberately written back after the erase: the default name
 * "The Orb" (see the tail of this function), so a reset board introduces itself
 * instead of arriving silent.
 *
 * The default `nvs` partition goes too, which is the part an `orb.net`-only erase
 * used to miss: esp_wifi runs with CONFIG_ESP_WIFI_NVS_ENABLED=y and never gets
 * WIFI_STORAGE_RAM, so `nvs.net80211` holds the driver's own copy of the SSID and
 * passphrase. A factory reset that leaves a passphrase behind is not one. The PHY
 * calibration in that namespace is collateral and re-derives on the next boot.
 *
 * Both erases force-close every handle open on the partition and leave it
 * de-initialised (nvs_api.cpp:close_handles_and_deinit), so s_nvs here and the
 * handles orb_theme.c and idle_dim.c hold are all dead on return. Nothing
 * re-initialises them: a reopened `storage` would let the next lease or the next dim
 * change write a credential back into the store the operator just erased. A dead
 * handle fails closed — the lookup is by list membership, so it answers
 * ESP_ERR_NVS_INVALID_HANDLE and cannot land in someone else's namespace. The reboot
 * is the only recovery, and the caller must not skip it.
 *
 * The RAM mirrors go in the same breath, so a status read between here and the reset
 * reports the truth. s_provisioning deliberately does NOT flip: the radio task reads
 * it through prov_ap_idle() and would open the provisioning AP in the ~300 ms left
 * before esp_restart(), for a state the reboot re-derives from flash anyway. RTC
 * never holds a credential, so nothing to scrub there either.
 *
 * The limit of "every namespace": NVS is everything an owner can set, and it is all
 * gone, but installed apps resolve their rows from the `apps` partition headers
 * (orb_app_install_resolve_boot), not from NVS. A reset orb therefore still carries
 * its app blobs and still lists them on the dial — with their grants, secrets and
 * per-app settings erased, so each one comes back defaulted and unarmed. Clearing
 * those headers is uninstall, one app at a time, and that asymmetry is worth knowing
 * before this verb is advertised as "erases the device". */
static esp_err_t net_factory_reset(void)
{
    /* Before the erase: a join in flight would otherwise commit its pair into the
     * namespace this call just emptied, on the first lease after it. */
    pend_clear();

    /* Both erases are attempted even after one fails. Stopping at the first error
     * would leave the driver's passphrase on a board whose owner data is already
     * gone — the worst of both, and the one shape of failure a caller could only
     * report as "partly wiped", which is what RESET-PART exists to say. */
    esp_err_t e = nvs_flash_erase_partition(NET_NVS_PARTITION);   /* every orb.* namespace */
    if (e != ESP_OK) ESP_LOGE(TAG, "reset: %s NOT erased (%s)", NET_NVS_PARTITION, esp_err_to_name(e));
    const esp_err_t e_def = nvs_flash_erase();                    /* default nvs: the driver's copy */
    if (e_def != ESP_OK) ESP_LOGE(TAG, "reset: default nvs NOT erased (%s)", esp_err_to_name(e_def));

    /* K2: the paired list goes with the rest of it.  The erase takes the
     * `orb.pair` namespace with the partition, and this clears the RAM copy the
     * gate has been deciding from — both halves or neither, because a list that
     * survives only in RAM would keep signing its callers in after the board
     * that paired them says it never met anyone.  No store write: the namespace
     * it would land in was just erased, and the dirty flag riding along is the
     * belt to the partition's braces. */
    gate_auth_clear_locked();

    /* Scrubbed whether or not the erases worked: if `storage` went, the mirrors are
     * already a lie; if nothing went, the reboot below restores them from flash. */
    s_nvs = 0;                          /* closed by the erase; never used again */
    s_joining = false;
    s_prov_recovery_session = false;    /* there is no fallback config to recover from now */
    s_name[0] = '\0';
    s_tz[0] = '\0';
    s_mode[0] = '\0';
    /* WM: no try-state teardown here, and none is missing: the deferred apply that
     * reaches this function runs before orb_net_start, so the try's mutex, timer and
     * struct are their static-zero selves — an idle machine and nothing to stop. The
     * boots that could hold a live try (radio up, something running) only write the
     * intent word, and the erase and reboot that follow it end every try in RAM by
     * construction. The ssid mirror is refreshed from the wiped partition by that
     * same boot's credential read, so it cannot outlive this erase by one read. */
    const esp_err_t wiped = (e != ESP_OK) ? e : e_def;

    /* A board that comes back from a full reset is unnamed no longer: it answers to
     * the default word. Storing it in NVS (not just in the RAM mirror) is the point
     * — every surface that reads the name afterwards (status, the settings page, the
     * hub's next poll) says the same thing without a special case, and the word
     * survives until the next owner's NAME write replaces it or clears it to "".
     * Provisioning is gated on credentials, never on the name, so this cannot keep
     * the AP door shut. Only on a clean wipe: after a partial erase the board is
     * reporting RESET-PART and boots whatever survived — seeding one key into that
     * half-state would claim more cleanliness than the ack admitted. */
    if (wiped == ESP_OK &&
        nvs_open_from_partition(NET_NVS_PARTITION, NET_NVS_NAMESPACE,
                                NVS_READWRITE, &s_nvs) == ESP_OK) {
        if (nvs_set_str(s_nvs, NET_NAME_KEY, NET_NAME_DEFAULT) == ESP_OK &&
            nvs_commit(s_nvs) == ESP_OK) {
            snprintf(s_name, sizeof(s_name), "%s", NET_NAME_DEFAULT);
        } else {
            ESP_LOGW(TAG, "reset: default name not stored (board boots unnamed)");
        }
        nvs_close(s_nvs);
        s_nvs = 0;
    }
    return wiped;
}

/* ---------------- deferred factory reset, serial door (bench 2026-10-27) -----
 * The serial RESET ALL lands on the radio task, and this task's 3 KB stack can
 * carry an nvs_set_str+commit but not the pair of nvs_flash_erase calls the wipe
 * is — that wants the ~8 KB the httpd ladder shields, measured. Growing nettask
 * instead is not free either: +1 KB there starved the SoftAP driver allocations
 * on an unprovisioned boot (alloc eb fail → ieee80211_hostap_attach crash), so
 * every byte of this stack is already promised. The wipe therefore rides the
 * next boot, like it or not: the verb sets this RTC-held intent, acks, and
 * reboots (both cheap); app_main applies it at boot-top, before Wi-Fi, the theme,
 * or the display have taken a byte of the internal pool, where an 8 KB task is
 * the easiest allocation of the day.
 *
 * RTC_NOINIT survives esp_restart (the software restart keeps the RTC domain) but
 * is uninitialized on power-on, hence the magic rather than a bool. Losing the
 * intent to a power cut between the ack and the boot leaves a configured board —
 * the same recoverable lie RESET-PART already tells, and the hub's next poll sees
 * the configured truth the moment the board answers again. One clear-on-entry
 * shot: an erase that fails mid-way does not boot-loop, and the boot after a
 * failed wipe continues half-wiped and logging, exactly as the inline door did. */
#define RESET_ALL_INTENT_MAGIC 0x52455331u   /* "RES1" on purpose: a garbage RTC word must not wipe a board */
#define RESET_KNOB_INTENT_MAGIC 0x5245534Bu  /* "RESK": the same wipe, confirmed on the knob (net_reset_confirmed) */
RTC_NOINIT_ATTR static uint32_t s_reset_all_intent;

/* Which door armed the wipe, for the boot that applies it (F20: a knob reset used to log
 * "serial RESET ALL was acked" because both doors wrote one word). NULL: not an intent. */
static const char *reset_intent_door(uint32_t w)
{
    if (w == RESET_ALL_INTENT_MAGIC)  return "serial RESET ALL";
    if (w == RESET_KNOB_INTENT_MAGIC) return "a factory reset confirmed on the knob";
    return NULL;
}

/* F20 (bench integration-7): nvs_flash_erase() DEINITIALISES the default partition before
 * it erases it (IDF nvs_api.cpp, nvs_flash_erase_partition: "if the partition is
 * initialized, uninitialize it first"). The inline door never noticed, because it
 * rebooted straight after; the deferred wipe runs AFTER main.c's nvs_flash_init and the
 * boot carries on, so esp_wifi_init's nvs_open("nvs.net80211") found no partition
 * (osi_nvs_open fail ret=4367, ESP_ERR_NVS_PART_NOT_FOUND) and the setup boot drew a join
 * code with no radio behind it. Both doors (serial and knob) hit it; the next plain reset
 * was fine because its nvs_flash_init met the erased partition. So the wipe hands the
 * default partition back initialised, the way main.c had it, with main.c's own recovery
 * for a partition that will not mount. */
static esp_err_t reset_default_nvs_reinit(void)
{
    esp_err_t e = nvs_flash_init();
    if (e == ESP_ERR_NVS_NO_FREE_PAGES || e == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        if (nvs_flash_erase() == ESP_OK) e = nvs_flash_init();
    }
    if (e != ESP_OK)
        ESP_LOGE(TAG, "deferred factory reset: default nvs not re-initialised (%s) — "
                 "Wi-Fi will not start this boot", esp_err_to_name(e));
    return e;
}

/* v1.9.16 owner note (bench 27): a factory reset leaves a NEW orb, so it takes what the owner
 * put on it as well as what it was told: the installed apps (the "apps" partition, erased
 * whole: the registry reads an empty one as no apps), the stored themes (the theme pool,
 * emptied when orb_theme starts this boot, before it would re-seed choices from its entries)
 * and the SD card (the setup erase's own request, written into the freshly formatted
 * `storage`, so orb_sdw_boot formats the card later this boot behind its progress bar). The
 * firmware and the OS art stay. Called once, from the deferred reset's task, after the erase
 * and the default name. Each step logs; none stops the others. */
static void reset_wipe_owned(void)
{
    const esp_partition_t *ap = esp_partition_find_first(ESP_PARTITION_TYPE_DATA,
                                                         ESP_PARTITION_SUBTYPE_ANY, "apps");
    const esp_err_t ae = ap ? esp_partition_erase_range(ap, 0, ap->size) : ESP_ERR_NOT_FOUND;
    if (ae == ESP_OK) ESP_LOGW(TAG, "deferred factory reset: installed apps erased");
    else ESP_LOGE(TAG, "deferred factory reset: the apps partition was not erased (%s)", esp_err_to_name(ae));
    orb_theme_wipe_pool_this_boot();
    ESP_LOGW(TAG, "deferred factory reset: stored themes go when the theme pool starts");
    const esp_err_t se = orb_sdw_request(true);
    if (se == ESP_OK) ESP_LOGW(TAG, "deferred factory reset: the SD card is erased later this boot");
    else ESP_LOGE(TAG, "deferred factory reset: the SD card erase could not be asked for (%s)", esp_err_to_name(se));
}

static esp_err_t s_reset_apply_rc;
static SemaphoreHandle_t s_reset_apply_done;

static void reset_apply_task(void *arg)
{
    (void)arg;
    s_reset_apply_rc = net_factory_reset();
    /* The reseed inside net_factory_reset opens a handle on the partition it just
     * erased, and the later net_open_storage sees NO_FREE_PAGES on that unformatted
     * handle and RE-erases the whole partition — taking the default name with it.
     * So the deferred path does the reseed AFTER the erase here, once the
     * partition is freshly (re)initialised, and lets net_open_storage's own
     * idempotent init read it. (Bench 2026-10-27: the first deferred boot erased
     * cleanly but came back unnamed — flash dump showed the default-name key was
     * present then gone; this re-order is what the runtime LAN door never hits
     * because its partition is already open before it erases.) */
    if (s_reset_apply_rc == ESP_OK) {
        nvs_flash_erase_partition(NET_NVS_PARTITION);          /* ensure clean */
        nvs_flash_init_partition(NET_NVS_PARTITION);           /* format it */
        nvs_handle_t h;
        if (nvs_open_from_partition(NET_NVS_PARTITION, NET_NVS_NAMESPACE,
                                    NVS_READWRITE, &h) == ESP_OK) {
            if (nvs_set_str(h, NET_NAME_KEY, NET_NAME_DEFAULT) == ESP_OK &&
                nvs_commit(h) == ESP_OK)
                ESP_LOGI(TAG, "deferred factory reset: default name seeded");
            else
                ESP_LOGW(TAG, "reset: default name not stored (board boots unnamed)");
            nvs_close(h);
        }
        reset_wipe_owned();
    }
    /* Whatever the wipe came back with: the erase (or its attempt) left the default
     * partition closed, and esp_wifi_init is a few hundred ms away. */
    (void)reset_default_nvs_reinit();          /* logs its own failure */
    xSemaphoreGive(s_reset_apply_done);
    vTaskDelete(NULL);
}

esp_err_t orb_net_apply_pending_factory_reset(void)
{
    const char *door = reset_intent_door(s_reset_all_intent);
    if (!door)
        return ESP_OK;                       /* the overwhelming common case */
    s_reset_all_intent = 0;                  /* one shot, taken before the work starts */
    ESP_LOGW(TAG, "deferred factory reset: %s was acked last boot; erasing now", door);
    s_reset_apply_done = xSemaphoreCreateBinary();
    if (!s_reset_apply_done) {
        ESP_LOGE(TAG, "deferred factory reset: no semaphore — board boots unchanged");
        return ESP_ERR_NO_MEM;
    }
    /* 8 KB internal, right now the cheapest 8 KB in the boot. Priority above
     * app_main's so it runs first; deleted by itself when done. The 8192 is
     * HTTPD_STACK_TOP's value (defined lower in this file): one measured erase
     * budget, two owners, keep them in step by hand. */
    BaseType_t created = xTaskCreate(reset_apply_task, "orb_reset",
                                     8192, NULL, 6, NULL);
    if (created != pdPASS) {
        vSemaphoreDelete(s_reset_apply_done);
        s_reset_apply_done = NULL;
        ESP_LOGE(TAG, "deferred factory reset: could not spawn the eraser — board boots unchanged");
        return ESP_ERR_NO_MEM;
    }
    if (xSemaphoreTake(s_reset_apply_done, pdMS_TO_TICKS(30000)) != pdTRUE) {
        ESP_LOGE(TAG, "deferred factory reset: the erase did not finish in 30 s; booting anyway");
        vSemaphoreDelete(s_reset_apply_done);
        s_reset_apply_done = NULL;
        return ESP_ERR_TIMEOUT;
    }
    vSemaphoreDelete(s_reset_apply_done);
    s_reset_apply_done = NULL;
    if (s_reset_apply_rc != ESP_OK)
        ESP_LOGE(TAG, "deferred factory reset: incomplete (%s) — booting whatever survived",
                 esp_err_to_name(s_reset_apply_rc));
    else
        ESP_LOGW(TAG, "deferred factory reset: wiped; booting unconfigured");
    return s_reset_apply_rc;
}

/* Timer callbacks may only post: the esp_timer task is shared and must not
 * block, and the esp_wifi_* calls do block on the driver's own task. */
static void retry_timer_cb(void *arg) { (void)arg; net_post(NET_CMD_CONNECT, 0); }
static void lease_watch_timer_cb(void *arg) { (void)arg; net_post(NET_CMD_LEASE_WATCH, 0); }
static void lease_nudge_timer_cb(void *arg) { (void)arg; net_post(NET_CMD_LEASE_NUDGE, 0); }
static void ap_timer_cb(void *arg)    { (void)arg; net_post(NET_CMD_AP_EXPIRED, 0); }
static void scan_timer_cb(void *arg)  { (void)arg; net_post(NET_CMD_SCAN_TICK, 0); }
static void arm_oneshot(esp_timer_handle_t t, uint32_t secs, const char *what)
{
    if (!t) { ESP_LOGE(TAG, "%s timer does not exist", what); return; }
    /* Stop first: each of these can be re-armed while already pending, and
     * start_once on a running one-shot simply fails — leaving the OLD deadline
     * in force, which for the AP means closing at the wrong moment. */
    esp_timer_stop(t);
    if (esp_timer_start_once(t, (uint64_t)secs * 1000000ULL) != ESP_OK)
        ESP_LOGE(TAG, "%s timer not armed", what);
}
/* v1.9.16e F12: the retry that means "at once" (NET_LEASE_REDO_S is 0) still goes through the
 * timer, NET_LEASE_REDO_MS out, so the retry-pending guard swallows the driver's second event. */
static void arm_retry_after(uint32_t secs)
{
    if (secs) { arm_oneshot(s_retry_timer, secs, "retry"); return; }
    if (!s_retry_timer) { ESP_LOGE(TAG, "retry timer does not exist"); return; }
    esp_timer_stop(s_retry_timer);
    if (esp_timer_start_once(s_retry_timer, (uint64_t)NET_LEASE_REDO_MS * 1000ULL) != ESP_OK)
        ESP_LOGE(TAG, "retry timer not armed");
}

/* ---- WM: the Wi-Fi try (§ docs/specs/wm-design.md §2.4) -------------------------------------
 * The core (main/net/orb_wtry.c) holds the state; these are the glue's only paths through the
 * mutex, plus the two settles. The rule that keeps the shutdown honest: a try is ONLY ever
 * ended by its own lease (commit), a counted refusal, the 30 s limit, or a factory reset —
 * nothing clears state on teardown (§8: reboot during a try must not join the old network). */

/* One line per state change, parseable whole: grep the log for WIFI-TRY and the last line
 * reconstructs the try. Printed under the caller's s_wtry_mu. The core's clock is always
 * esp_timer milliseconds — monotonic, immune to the NTP step a successful join triggers. */
static int64_t wtry_now_ms(void) { return esp_timer_get_time() / 1000; }

static void wtry_log(const orb_wtry_t *t)
{
    char js[ORB_WTRY_JSON_CAP];
    if (orb_wtry_json(t, wtry_now_ms(), js, sizeof js) < 0) return;
    ESP_LOGI(TAG, "WIFI-TRY %s", js);
}

/* v1.9.16 bench (CRASH 1/2): the line a change of the try owes, printed once, on the net task.
 * on_wifi()/on_ip() run on the default event loop (sys_evt, a 2-3 kB stack): they only ask
 * orb_wtry_log_owed() under the lock and post NET_CMD_WTRY_LOG. A disconnect or a reconnect
 * that changed nothing (a finished try, no try at all) owes nothing and prints nothing. */
static void wtry_log_owed(void)
{
    xSemaphoreTake(s_wtry_mu, portMAX_DELAY);
    if (orb_wtry_log_take(&s_wtry)) wtry_log(&s_wtry);
    xSemaphoreGive(s_wtry_mu);
}

/* NET_CMD_WTRY_TICK on the net task. When the settled state owes the old network, the settle
 * re-posts instead of applying: the re-apply belongs to the NET_CMD_WTRY_OLD path — the same
 * code a radio event would run — so the two sources cannot fork. The post is the only reason
 * the core's tick hands back an action instead of the glue calling old_due() right here. */
static void wtry_tick_settle(void)
{
    bool go_old = false;
    xSemaphoreTake(s_wtry_mu, portMAX_DELAY);
    if (orb_wtry_tick(&s_wtry, wtry_now_ms()) == ORB_WTRY_DO_APPLY_OLD)
        go_old = true;
    if (orb_wtry_log_take(&s_wtry)) wtry_log(&s_wtry);   /* a tick that changed nothing is silent */
    xSemaphoreGive(s_wtry_mu);
    if (go_old) net_post(NET_CMD_WTRY_OLD, 0);
}

/* The stored passphrase, read the one way boot reads it: s_nvs, open on the `storage`
 * partition's orb.net namespace. v1.9.16 bench round 2 (R2): the return after a refused try
 * read it with a bare nvs_open(), which looks in the DEFAULT nvs partition, where orb.net
 * does not exist; the pass came back empty, the stored WPA2/WPA3 network was re-applied as
 * an open one (threshold OPEN), and every retry failed with reason 210 (no AP with a
 * compatible security) until a reboot read the right partition. One reader for both paths
 * keeps the return byte-for-byte the network boot would join. A failed read leaves "". */
static void stored_pass_read(char *pass, size_t cap)
{
    size_t n = cap;
    if (nvs_get_str(s_nvs, "pass", pass, &n) != ESP_OK) pass[0] = '\0';
}

/* NET_CMD_WTRY_OLD on the radio-side task: re-apply the stored network the way boot applies it
 * — no pend (a return is not a join and must not commit from it: the answer to the join
 * committed at DO_COMMIT or it never gets a lease on the try's network), no clock task, and
 * the normal 5 s ladder re-armed to drive it. Nothing owed — a raced event — nothing done. */
static void wtry_apply_old(void)
{
    char ssid[NET_SSID_MAX + 1];
    bool due;
    xSemaphoreTake(s_wtry_mu, portMAX_DELAY);
    due = orb_wtry_old_due(&s_wtry);            /* spends the one duty, to this caller alone */
    strlcpy(ssid, s_wtry.from, sizeof ssid);    /* the network the try left = the stored one */
    xSemaphoreGive(s_wtry_mu);
    if (!due) return;

    /* Clear the join we gave up on BEFORE re-applying: a stale pending join would make the
     * DISCONNECTED this re-apply causes look like an answer about another network, and the
     * ladder would retry that one instead of the stored network. */
    pend_clear();
    s_joining = false;
    s_assoc_fails = 0;
    s_retry_pending = false;

    /* The passphrase comes back from NVS — the try never destroyed it, and RAM must not hold
     * it while we sleep. A failed read leaves an empty pass, which is right for an open
     * network and merely wrong-for-reasoned for a protected one: the ladder keeps trying it
     * in the background and the NVS copy is still the truth the next boot will use. */
    char pass[NET_PASS_MAX + 1] = "";
    stored_pass_read(pass, sizeof pass);
    {   /* the stored ssid too, from the same record (the try's `from` is its mirror) */
        char st[NET_SSID_MAX + 1] = "";
        size_t n = sizeof st;
        if (nvs_get_str(s_nvs, "ssid", st, &n) == ESP_OK && st[0]) strlcpy(ssid, st, sizeof ssid);
    }
    /* F12: back to the access point the try left first (one association), else any */
    const bool at = s_left_ok;
    s_left_ok = false;
    s_quick_drops = 0;                           /* F12: the return gets its own early drops */
    const esp_err_t ae = at ? net_apply_sta_config_at(ssid, pass, s_left_bssid)
                            : net_apply_sta_config(ssid, pass);
    if (at && ae == ESP_OK)
        ESP_LOGI(TAG, "WIFI-TRY the return asks the access point it left first (%02x:%02x:%02x:%02x:%02x:%02x)",
                 s_left_bssid[0], s_left_bssid[1], s_left_bssid[2],
                 s_left_bssid[3], s_left_bssid[4], s_left_bssid[5]);
    if (ae == ESP_OK)
        arm_oneshot(s_retry_timer, NET_STA_RETRY_S, "sta-retry");
    else {
        /* Not arming the retry timer IS the stop: nothing will post another join, and the
         * orb keeps the address it has (the try's, or none) until a person or the next
         * boot changes the story. The NVS pair is untouched either way. */
        ESP_LOGE(TAG, "try: stored network not re-applied — ladder stopped");
    }
    memset(pass, 0, sizeof pass);
    /* The `returning` row was the refusal's (or the limit's) own line; this one only says the
     * stored network went back into the driver. `back` follows on its lease. */
    ESP_LOGI(TAG, "WIFI-TRY the stored network is re-applied");
}

static void wtry_timer_cb(void *arg) { (void)arg; net_post(NET_CMD_WTRY_TICK, 0); }

/* A caller facing the busy 409: TRUE while a try runs. NULL mutex (a boot before
 * orb_net_start, or CONFIG_ORB_NET_ENABLE=n) means no try can exist, so never refuse. */
static bool wtry_busy_now(void)
{
    if (!s_wtry_mu) return false;
    xSemaphoreTake(s_wtry_mu, portMAX_DELAY);
    const bool busy = orb_wtry_busy(&s_wtry);
    xSemaphoreGive(s_wtry_mu);
    return busy;
}

/* Both 409s share one body so the surface copy is one words.en.json entry checked by
 * tools/host_err_words_test.py, and host_wifi_try_test.py pins this literal. */
static esp_err_t wtry_send_busy(httpd_req_t *req)
{
    httpd_resp_set_status(req, "409 Conflict");
    return httpd_resp_sendstr(req,
        "{\"error\":\"the orb is already trying a network; wait for its answer\",\"code\":\"wifi_trying\"}");
}


/* The provisioning AP's identity, in one place so the boot path and the runtime
 * rescue/manual paths cannot drift apart. Open on purpose: the 466x466 panel
 * cannot render a scannable QR, so there is no way to hand out a passphrase —
 * which is precisely why every open here is bounded by a timer. */
static void ap_fill_config(wifi_config_t *ap)
{
    memset(ap, 0, sizeof(*ap));
    uint8_t mac[6] = { 0 };
    esp_read_mac(mac, ESP_MAC_WIFI_SOFTAP);
    snprintf((char *)ap->ap.ssid, sizeof(ap->ap.ssid), "orb-%02X%02X", mac[4], mac[5]);
    ap->ap.ssid_len       = (uint8_t)strlen((char *)ap->ap.ssid);
    ap->ap.channel        = 1;      /* 2.4 GHz-only radio; ch 1 is legal everywhere */
    ap->ap.authmode       = WIFI_AUTH_OPEN;
    ap->ap.max_connection = 2;
}

/* Declare the AP a captive portal — RFC 8910 DHCP option 114 — so a joined phone
 * prompts instead of sitting on a network it silently grades "no internet". The
 * probes and their 302 (h_captive) and the DNS responder already exist; this removes
 * the dependence on each vendor's probe heuristic. Options are writable only with the
 * server stopped, and the default AP glue starts it on netif ATTACH only, so the
 * server is restarted here (measured: without the restart the AP had no DHCP at all).
 * Called once, by the setup boot that creates the AP (§66: the AP exists only there;
 * the runtime open this used to live in is gone). */
static void ap_portal_option(void)
{
    static const char portal_uri[] = "http://192.168.4.1/";
    esp_netif_dhcps_stop(s_ap_netif);   /* already-stopped is expected here */
    const esp_err_t oe = esp_netif_dhcps_option(
        s_ap_netif, ESP_NETIF_OP_SET, ESP_NETIF_CAPTIVEPORTAL_URI,
        (void *)portal_uri, sizeof(portal_uri) - 1);
    const esp_err_t se = esp_netif_dhcps_start(s_ap_netif);
    ESP_LOGI(TAG, "setup AP: DHCP option 114 -> %s (server restart %s)",
             oe == ESP_OK ? portal_uri : esp_err_to_name(oe), esp_err_to_name(se));
}

/* Provisioning boots the SoftAP alone — see orb_net_start(). A clean flash takes
 * that branch with NO stored network, and the cold esp_wifi_start() there was
 * brought up in WIFI_MODE_APSTA, which carved the STA interface into the SAME
 * fixed driver event-buffer pool the softAP beacon needs while a first-boot RF
 * calibration was transiently eating internal DRAM; the beacon's dedicated
 * management-TX EB lost that race, IDF dereferenced the null it returns, and the
 * board bootlooped (alloc eb len=752 type=4 fail -> LoadProhibited -> rst:0xc) on
 * EVERY boot — the panic aborts before calibration is ever saved, so it never
 * self-heals. Proven on the bench 2026-10-26 (orb 44:bd:8d:78:26:18): the
 * buffer-count trim did NOT stop it (it failed at dma_free=4207, largest=7168,
 * both far above 752 — the EB is from a fixed pool, not the general heap).
 *
 * The station is needed only to scan and to join, both of which are radio-task
 * points. So the interface is added the proven late way — bafcd4e showed APSTA
 * opens cleanly when the promotion happens on an already-started, settled driver
 * (after calibration is cached, the ladder idle) — here, once, at those two
 * points. Before them the orb is a pure AP: it still broadcasts, the page still
 * loads, and the beacon keeps the whole EB pool to itself. */
static bool s_prov_apsta;        /* AP->APSTA promotion done this provisioning session */
static void prov_promote_apsta(void)   /* RADIO TASK ONLY */
{
    if (!s_provisioning || s_prov_apsta) return;
    const esp_err_t me = esp_wifi_set_mode(WIFI_MODE_APSTA);
    if (me != ESP_OK) {
        /* Stay AP-only: the orb is still joinable and the page still works. A
         * failed promotion costs the scan list and the join, and both retry at
         * the next radio-task point, so do not latch success on a failure. */
        ESP_LOGE(TAG, "provisioning: AP->APSTA promotion failed: %s", esp_err_to_name(me));
        return;
    }
    s_prov_apsta = true;
    ESP_LOGI(TAG, "provisioning: station interface added (AP -> APSTA)");
}

/* O1-claim §5: a setup boot whose AP closed while a claim was held or in flight. The
 * reboot waits for the claim's result line (NET_CMD_CLAIM_DONE); the claim is bounded
 * (ORB_CLAIM_DEADLINE_US, a held code ORB_CLAIM_HELD_US), so the wait is too. */
static bool s_setup_reboot_wait;

/* RADIO TASK ONLY. §66: setup ends at its one door, a lease, with a reboot into the dial. */
static void setup_reboot(const char *why)
{
    /* v1.9.8 (owner 2026-11-28: a wiped orb fell back to its hotspot after setup): the pair a
     * lease vouched for is written by NET_CMD_STORE_CREDS, which on_ip() posts without waiting,
     * and a full queue drops it with a warning ("the pair survives to the next lease"). In a
     * setup boot there is no next lease: this reboot would lose it. So the reboot writes it
     * first when it is still pending and is the very network the station holds a lease on. */
    if (pend_any() && s_sta_up) {
        wifi_config_t cur = { 0 };
        if (esp_wifi_get_config(WIFI_IF_STA, &cur) == ESP_OK &&
            strncmp((const char *)cur.sta.ssid, s_pend_ssid, sizeof cur.sta.ssid) == 0) {
            ESP_LOGW(TAG, "setup done: the leased pair was still pending; storing it before the reboot");
            creds_commit(s_pend_ssid, s_pend_pass);
            pend_clear();
        }
    }
    ESP_LOGW(TAG, "setup done (%s): rebooting into the dial", why);
    vTaskDelay(pdMS_TO_TICKS(300));      /* the page's close request gets its reply */
    orb_svc_note_clean_reboot();
    orb_restart_note("setup done");
    esp_restart();
}

/* RADIO TASK ONLY. */
static void ap_close(const char *why)
{
    if (!s_ap_up) return;                 /* already down; no wasted flap */
    esp_timer_stop(s_ap_timer);
    if (esp_wifi_set_mode(WIFI_MODE_STA) != ESP_OK) {
        ESP_LOGE(TAG, "ap close (%s): set_mode(STA) failed — AP stays up", why);
        return;
    }
    ESP_LOGI(TAG, "SoftAP down (%s)", why);
    if (s_setup_boot) s_setup_phase = SETUP_PHASE_CLOSING;   /* v1.9.17: the glass says it restarts */
    if (s_setup_boot) {
        /* §66: setup ends at its one door, a lease. Nothing of the dial was started
         * in this boot, so it is started the only clean way: a reboot into the normal
         * branch. The credential write the lease authorised was posted to this same
         * queue at on_ip(), ahead of the close, so it has already landed.
         *
         * O1-claim §5: a claim held or in flight finishes first — the code lives in RAM
         * only, so a reboot now would lose it, and the page reads the result line. */
        if (orb_claim_busy()) {
            s_setup_reboot_wait = true;
            ESP_LOGW(TAG, "setup done (%s): rebooting once the claim ends", why);
            return;
        }
        setup_reboot(why);
    }
}

/* RADIO TASK ONLY. v1.9.17: when a setup boot's hotspot closes once the station holds a lease
 * (setup_ap_close_in_s says why), decided at the lease and again when a phone joins or leaves it.
 * The deadline is the lease's hold, so a phone coming and going can only bring the close nearer,
 * never past it. No lease: nothing to decide, the AP is the only door (NET_CMD_AP_EXPIRED). */
static void setup_ap_decide(const char *why)
{
    if (!s_setup_boot || !s_ap_up || !s_sta_up || s_ap_deadline_us == 0) return;
    const int64_t  left_us  = s_ap_deadline_us - esp_timer_get_time();
    const uint32_t left_s   = left_us > 0 ? (uint32_t)((left_us + 999999) / 1000000) : 0;
    const unsigned stations = s_ap_sta_n;
    const uint32_t in_s     = setup_ap_close_in_s(s_join_cable, stations, left_s);
    snprintf(s_setup_ssid, sizeof s_setup_ssid, "%s", s_creds_stored ? s_creds_ssid : s_pend_ssid);
    s_setup_phase = setup_phase_closing(s_join_cable, stations) ? SETUP_PHASE_CLOSING
                                                                : SETUP_PHASE_PHONE;
    ESP_LOGW(TAG, "setup: lease held (%s, %s join, %u on the hotspot); the hotspot closes and "
                  "the orb restarts in %u s", why, s_join_cable ? "cable" : "page",
             stations, (unsigned)in_s);
    if (in_s == 0) { ap_close("lease held, hold expired"); return; }
    arm_oneshot(s_ap_timer, in_s, "setup ap close");
}

/* --------------------------------------------------------------------------
 * Captive-portal DNS  ("Sign in to network")
 *
 * A phone that joins orb-xxxxxx decides what to tell its user by resolving the
 * hostnames its OS probes for exactly that decision (connectivitycheck.gstatic.com
 * on Android, captive.apple.com on iOS). The default softAP hands out NO resolver
 * at all — esp_netif_lwip's dhcpserver comes up with dns_server.addr = 0
 * (dhcpserver.c:158) — so those lookups go nowhere and the OS declares the
 * network dead rather than a portal. h_captive()'s 302 (which is what raises the
 * notification and lands the browser on the config page) never gets its request,
 * because the phone never finds the orb. Two halves fix it, both scoped to the AP
 * so the station's own DNS — including the SNTP hostname lookup on the LAN — is
 * untouched:
 *   1) advertise the AP's own address as the resolver over DHCP option 6, and
 *   2) answer every A query sent there with that same address.
 * The bind is to the AP address on purpose, NOT INADDR_ANY: a responder on
 * 0.0.0.0:53 would also swallow the orb's own outbound resolution while the
 * station is up, silently breaking time sync the moment anyone opened the AP.
 *
 * Lifecycle is welded to the driver's own AP_START/AP_STOP, so the responder can
 * outlive an AP close only if the AP itself does — the same "leaked open AP"
 * failure the rest of this file is engineered against.
 * ------------------------------------------------------------------------ */
#if CONFIG_ORB_NET_CAPTIVE_DNS

#define NET_DNS_PORT 53
#define NET_DNS_BUF  512      /* a DNS packet over UDP is capped at 512 B */

static int           s_dns_fd = -1;    /* responder socket; -1 when down        */
static TaskHandle_t  s_dns_task;       /* responder task; NULL when down        */
static volatile bool s_dns_wanted;     /* keep the task running                 */
static uint32_t      s_dns_ip;         /* AP address, network byte order        */

/* Build a DNS reply that answers every A query with `ip` (already in network
 * byte order) and answers nothing else, echoing the question verbatim so the
 * client pairs the answer with its request. Deliberately pure — no sockets, no
 * globals, no logging — so the byte encoding is unit-testable in
 * tools/host_tz_test.py. This is precisely the code a bench with no WiFi radio
 * cannot otherwise exercise, and a wrong offset here is a phone that never pops
 * "Sign in to network" with no log line that would say so. Returns the reply
 * length written to tx, or 0 when the query is not ours to answer (malformed,
 * or carrying a second question we decline to serve). */
static int dns_build_reply(const uint8_t *rx, int n, uint32_t ip,
                           uint8_t *tx, int cap)
{
    if (n < 17) return 0;                        /* header + root label + qtype+qclass */
    if ((rx[4] | rx[5]) != 1) return 0;           /* QDCOUNT (bytes 4-5) must be 1 */

    const uint16_t qtype = (uint16_t)((rx[n - 4] << 8) | rx[n - 3]);
    const int qlen = n - 12;                      /* the question, echoed verbatim */
    const int alen = (qtype == 1) ? 16 : 0;        /* one A record, or none for AAAA/PTR */
    const int len  = 12 + qlen + alen;
    if (qlen <= 0 || len > cap) return 0;

    memcpy(tx, rx, n);                             /* id + flags + counts + question */
    tx[2] = 0x81; tx[3] = 0x80;                    /* QR|RD, RA|rcode=NOERROR */
    tx[6] = 0;    tx[7] = (uint8_t)(alen ? 1 : 0);        /* ANCOUNT */
    tx[8] = 0; tx[9] = 0; tx[10] = 0; tx[11] = 0;         /* NSCOUNT, ARCOUNT */
    if (alen) {
        uint8_t *a = tx + 12 + qlen;
        a[0] = 0xC0; a[1] = 0x0C;                  /* name -> the QNAME at offset 12 */
        a[2] = 0x00; a[3] = 0x01;                  /* TYPE A */
        a[4] = 0x00; a[5] = 0x01;                  /* CLASS IN */
        a[6] = 0x00; a[7] = 0x00; a[8] = 0x00; a[9] = 0x3C; /* TTL 60 */
        a[10] = 0x00; a[11] = 0x04;                /* RDLENGTH 4 */
        memcpy(a + 12, &ip, 4);                    /* -> the AP itself */
    }
    return len;
}

static void dns_task_loop(void *arg)
{
    (void)arg;
    uint8_t rx[NET_DNS_BUF];
    uint8_t tx[NET_DNS_BUF];
    for (;;) {
        /* select() with a short timeout, not a bare blocking recvfrom(): the
         * AP_STOP path only clears a flag, and this task must notice within a
         * poll window and close its OWN socket. Closing from another task while
         * recvfrom() blocks is not guaranteed to wake lwIP. */
        fd_set rf;
        FD_ZERO(&rf);
        FD_SET(s_dns_fd, &rf);
        struct timeval tv = { .tv_sec = 0, .tv_usec = 200000 };
        const int sel = select(s_dns_fd + 1, &rf, NULL, NULL, &tv);
        if (!s_dns_wanted) break;               /* AP_STOP asked us down */
        if (sel <= 0) continue;                 /* timeout: re-check the flag */

        struct sockaddr_in from;
        socklen_t fl = sizeof from;
        const int n = recvfrom(s_dns_fd, rx, sizeof rx, 0,
                               (struct sockaddr *)&from, &fl);
        /* All the packet-encoding decisions live in dns_build_reply() so they
         * are host-tested; here we only shuttle bytes. A 0 reply means the
         * query was not ours to answer and is silently dropped. */
        const int len = dns_build_reply(rx, n, s_dns_ip, tx, (int)sizeof tx);
        if (len > 0)
            sendto(s_dns_fd, tx, (size_t)len, 0,
                   (const struct sockaddr *)&from, fl);
    }
    close(s_dns_fd);
    s_dns_fd = -1;
    s_dns_task = NULL;
    vTaskDelete(NULL);
}

/* Called from the AP_START handler (default event task). Everything here is
 * quick and non-blocking, which is what that context requires; and every failure
 * is merely "no popup" — the AP and its config page still work exactly as they
 * did before this feature existed. */
static void dns_start(void)
{
    if (s_dns_wanted) return;                    /* already answering */
    if (!s_ap_netif) return;
    esp_netif_ip_info_t ii;
    if (esp_netif_get_ip_info(s_ap_netif, &ii) != ESP_OK || ii.ip.addr == 0) {
        ESP_LOGW(TAG, "captive DNS: no AP address yet — no portal popup");
        return;
    }
    const int fd = socket(AF_INET, SOCK_DGRAM, 0);
    if (fd < 0) { ESP_LOGW(TAG, "captive DNS: socket: %d", errno); return; }
    struct sockaddr_in sa = { 0 };
    sa.sin_family      = AF_INET;
    sa.sin_port        = htons(NET_DNS_PORT);
    sa.sin_addr.s_addr = ii.ip.addr;             /* the AP's own address, net order */
    if (bind(fd, (struct sockaddr *)&sa, sizeof sa) != 0) {
        ESP_LOGW(TAG, "captive DNS: bind: %d", errno);
        close(fd);
        return;
    }
    /* Tell clients the resolver exists, or the query never reaches the socket. */
    esp_netif_dns_info_t d = { 0 };
    d.ip.type       = ESP_IPADDR_TYPE_V4;
    d.ip.u_addr.ip4 = ii.ip;
    esp_netif_set_dns_info(s_ap_netif, ESP_NETIF_DNS_MAIN, &d);

    s_dns_ip     = ii.ip.addr;
    s_dns_fd     = fd;
    s_dns_wanted = true;
    if (xTaskCreate(dns_task_loop, "orb_dns", 3072, NULL, 4, &s_dns_task) != pdPASS) {
        ESP_LOGW(TAG, "captive DNS: task out of memory — no portal popup");
        s_dns_wanted = false;
        close(fd);
        s_dns_fd = -1;
        return;
    }
    /* One line on success, and it names the address: whether the AP actually
     * advertises a resolver is exactly the kind of thing that is invisible from
     * the device and shows up only as "my phone never showed the sign-in prompt"
     * in the field. Paired with the AP_STOP teardown so a stuck responder is
     * equally visible. .addr is already network order, so the bytes in memory
     * are the octets in dotted order — no lwIP ip4_addrN() macro needed. */
    const uint8_t *o = (const uint8_t *)&ii.ip.addr;
    ESP_LOGI(TAG, "captive DNS answering for %u.%u.%u.%u",
             o[0], o[1], o[2], o[3]);
}

/* AP_STOP just signals; the responder closes its own socket and self-deletes
 * inside its 200 ms select window, so the socket is never closed from two tasks. */
static void dns_stop(void)
{
    if (s_dns_wanted) ESP_LOGI(TAG, "captive DNS stopped (AP down)");
    s_dns_wanted = false;
}
#endif /* CONFIG_ORB_NET_CAPTIVE_DNS */

/* Defined below with the scan endpoints: every esp_wifi_* call belongs on the
 * radio task, so the scan lifecycle is driven from there, not from the httpd
 * handler — see the h_wifi_scan comment for what that costs a phone. */
static esp_err_t scan_begin(void);         /* the driver call alone: settles nothing */
static void scan_collect(int status);      /* the drain, and the core's answer to it */
static void scan_boot_begin(void);   /* arms SCAN_SCANNING then starts, radio task */
static void scan_answer(orb_scan_ans_t a); /* do what the scan core said, radio task */
static int  scan_core_state(void);         /* s_scan_state, in the core's numbering */
static bool scan_joining(void);            /* §2.2: is a connect in flight? */

/* BF1 §2.2: the decisions themselves, host-tested in orb_scan_core.c. Declared up here because
 * the radio task's dispatch below drives it. The scan state further down is the driver-facing
 * half of the same story, and only the radio task writes either: the httpd task reads
 * s_scan_state, and the one word orb_scan_core_deferred() answers for its 409-or-scanning
 * choice (§2.2.7). */
static orb_scan_core_t s_scan_core;

/* §2.2.2: a lease or a refusal is the word that the join this orb started is over, which is what
 * frees a scan deferred as BUSY. Posted, not called: the scan core belongs to the radio task, and
 * an event handler must not touch the driver. */
static void scan_join_over(int ev)
{
    s_boot_connect_live = false;
    if (s_net_q) net_post(NET_CMD_SCAN_TICK, ev);
}
/* The station interface of a PROVISIONING boot is up but unclaimed: the boot
 * branch opened the AP and never asked for an association. In that state a
 * STA_DISCONNECTED event means nothing and a connect() would be pointless.
 * Once NET_CMD_JOIN has run, though, a human has submitted credentials on the
 * AP - the same event is now the only feedback that submission produced, and
 * swallowing it leaves the device broadcasting an AP with nothing behind it and
 * no pending retry (bench, 2026-10-13: reason 202 auth-fail, then silence; the
 * ladder, the failure counter, the rescue and the AP timeout all sit behind the
 * event that got dropped). So the discriminator for the retry ladder is join
 * intent, not boot mode: `if (s_provisioning) break;` conflated "nothing asked
 * yet" with "the thing you asked for just failed". Pure, and pinned by
 * tools/host_tz_test.py. */
static bool prov_ap_idle(bool provisioning, bool joining)
{
    return provisioning && !joining;
}

/* D4, decision one: does THIS provisioning boot own a deadline? The credentials
 * term is the whole hazard. A factory orb has nothing to fall back to, so a
 * sojourn that rebooted it would land back on the same provisioning branch, open
 * the AP, re-arm and reboot again — forever, on a device nobody is watching. Only
 * a boot that has a stored network to go back to may time out, and the two boot
 * paths therefore stay observably different. Pure so host_tz_test.py can pin it. */
static bool sojourn_arms(bool recovery_session, int sojourn_s)
{
    return recovery_session && sojourn_s > 0;
}

/* D4, decision two: the deadline fired. Nothing to fall back to must never be
 * reached from here (sojourn_arms gated the arming), but the answer is still
 * "reboot into the normal path and let the stored credentials try again" and not
 * ap_close(): ap_close() calls set_mode(STA) and leaves s_provisioning set, which
 * tears the radio down to a half state rather than restoring a join attempt.
 * If a lease DID arrive first, s_sta_up is true and the AP closes normally — the
 * session ended by succeeding, which is the only other way out. */
static bool sojourn_reboots(bool sta_up, bool recovery_session)
{
    return recovery_session && !sta_up;
}

/* Third argument is prov_ap_idle(), never the raw provisioning flag. */
static bool connect_attempt_is_moot(bool associated, bool sta_up, bool ap_idle);
static bool lease_watch_should_drop(bool associated, bool sta_up, bool ap_idle);
static bool lease_quick_drop_now(bool associated, bool sta_up, bool ap_idle, bool trying,
                                 unsigned quick_drops);

/* Serial-door mailbox (bench 2026-10-27). The reader task's stack lives in PSRAM
 * — it must, or the spawn dies in the post-wifi_start internal heap and the whole
 * wired door is gone — and the reader was also RUNNING the verbs. Three of them
 * (NAME, MODE, RESET; PROV carried a timezone then) reach nvs_commit, flash operations disable the
 * cache, and IDF asserts exactly there: esp_task_stack_is_sane_cache_disabled.
 * Every PROV with a timezone therefore aborted the board between its
 * "prov: received" line and its PROV-ACK — the hub saw "no ack", and each 2 s
 * re-push bought one more reboot. The door now reads only: the line lands in this
 * one-slot mailbox and the radio task runs it. That task already commits NVS for
 * the join (NET_CMD_STORE_CREDS), which is the same small-write class NAME and
 * MODE are; RESET ALL's heavy erase defers to the next boot-top
 * (see orb_net_apply_pending_factory_reset). A line arriving while one is in
 * flight is refused with a warning, never swallowed: the hub re-pushes on its
 * 2 s cadence. */
/* PSRAM, lazy-allocated at the door's arm — the s_scan_json precedent (2026-10-24
 * boot audit): this board's internal pool ends an unprovisioned boot at
 * dma_free≈0, and a 533 B .bss line here was measured (2026-10-27) to tip the
 * *SD card's* lazy IPC mutex into creation-failure — the next small internal
 * allocation anywhere pays for this one. PSRAM has 7.9 MB idle and neither task
 * touches this buffer with the cache disabled: the reader snprintfs it before
 * posting, and every verb decodes it to stack locals before any flash op.
 * (EXT_RAM_ATTR is not an option: SPIRAM_ALLOW_BSS_SEG_EXTERNAL_MEMORY is off in
 * this sdkconfig, and the attribute would be a silent no-op.) */
#define SERIAL_LINE_MAX (4 * (2 * NET_PASS_MAX + 4))   /* the reader's own line width */
static char          *s_serial_line;
static volatile bool  s_serial_busy;
static bool            dispatch_serial_cmd(char *line, size_t vlen);

static bool net_post_serial(const char *line)
{
    if (!s_serial_line || s_serial_busy || !s_net_q) return false;
    snprintf(s_serial_line, SERIAL_LINE_MAX + 1, "%s", line);
    s_serial_busy = true;
    if (xQueueSend(s_net_q, &(net_msg_t){ .cmd = NET_CMD_SERIAL },
                   pdMS_TO_TICKS(200)) != pdTRUE) {
        s_serial_busy = false;   /* nobody will drain it: free the slot for the re-push */
        return false;
    }
    return true;
}

/* O1-claim: what orb_net lends the claim module (orb_claim_hooks_t). */
static bool claim_leased(void) { return s_sta_up; }

static bool claim_post_store(void)
{
    if (!s_net_q) return false;
    return xQueueSend(s_net_q, &(net_msg_t){ .cmd = NET_CMD_CLAIM_STORE },
                      pdMS_TO_TICKS(200)) == pdTRUE;
}

static bool claim_post_load(void)
{
    if (!s_net_q) return false;
    return xQueueSend(s_net_q, &(net_msg_t){ .cmd = NET_CMD_CLAIM_LOAD },
                      pdMS_TO_TICKS(200)) == pdTRUE;
}

static void claim_post_done(void) { net_post(NET_CMD_CLAIM_DONE, 0); }

/* O3: CLAIM-OK opens one Studio Mode session. A setup boot reboots into the dial as soon as the
 * claim ends, which would end a session opened here, so the setup boot hands it to the dial's
 * boot instead (RTC memory, never flash: orb_studio_owe_session). */
static void claim_linked(void)
{
    orb_studio_link_changed();       /* B11: the site's name applies again after a claim */
    if (s_setup_boot) orb_studio_owe_session();
    else (void)orb_studio_start(false);
}

static bool studio_post_nvs(void)
{
    if (!s_net_q) return false;
    return xQueueSend(s_net_q, &(net_msg_t){ .cmd = NET_CMD_STUDIO_NVS },
                      pdMS_TO_TICKS(200)) == pdTRUE;
}
static bool studio_leased(void) { return s_sta_up; }

/* Arm the mailbox before the reader spawns: a door that cannot buffer a line
 * does not open, and says so, rather than swallowing commands forever. */
static bool serial_mailbox_alloc(void)
{
    s_serial_line = heap_caps_malloc(SERIAL_LINE_MAX + 1, MALLOC_CAP_SPIRAM);
    if (!s_serial_line)
        ESP_LOGE(TAG, "serial door: no %d B of PSRAM for the line buffer — door stays shut",
                 SERIAL_LINE_MAX + 1);
    return s_serial_line != NULL;
}

static void net_task_loop(void *arg)
{
    (void)arg;
    net_msg_t m;
    for (;;) {
        if (xQueueReceive(s_net_q, &m, portMAX_DELAY) != pdTRUE) continue;
        switch (m.cmd) {
        case NET_CMD_CONNECT:
            /* Re-check what the event loop owns: a lease may have landed
             * between the timer firing and this task getting to run. The
             * s_associated arm is the wedge fix: a retry that arrives while the
             * station is associated but still unleased must not connect over
             * the live attempt — it must hand the stall to the lease watchdog
             * instead. retry_pending is cleared BEFORE any break: a consumed
             * retry that left it set would have the next DISCONNECTED swallowed
             * by the second-event guard, which is the same dead device by
             * another door. */
            s_retry_pending = false;
            if (connect_attempt_is_moot(s_associated, s_sta_up, prov_ap_idle(s_provisioning, s_joining))) {
                if (lease_watch_should_drop(s_associated, s_sta_up, prov_ap_idle(s_provisioning, s_joining)))
                    arm_oneshot(s_watch_timer, NET_LEASE_WATCHDOG_S, "lease watchdog");
                break;
            }
            ESP_LOGI(TAG, "association attempt %u", s_assoc_fails + 1);
            if (s_ret_pin) {
                /* F12: the access point the try left did not take the orb back (a refusal, or
                 * no lease within the watchdog): the stored network again, any access point
                 * of it, through the one config builder (which connects). */
                char ss[NET_SSID_MAX + 1] = "", pw[NET_PASS_MAX + 1] = "";
                size_t sn = sizeof ss;
                stored_pass_read(pw, sizeof pw);
                const bool have = nvs_get_str(s_nvs, "ssid", ss, &sn) == ESP_OK && ss[0];
                ESP_LOGI(TAG, "WIFI-TRY the access point it left did not take it back; any access point now");
                const esp_err_t ue = have ? net_apply_sta_config(ss, pw) : ESP_ERR_NOT_FOUND;
                memset(pw, 0, sizeof pw);
                if (ue == ESP_OK) break;
                s_ret_pin = false;                   /* nothing stored to unpin to: connect as is */
            }
            const esp_err_t ce = esp_wifi_connect();
            if (ce == ESP_ERR_WIFI_CONN) break;   /* an attempt is already live */
            if (ce != ESP_OK) {
                /* The attempt never happened, so no DISCONNECTED will ever
                 * arrive to arm the next one. Swallowing that (the previous
                 * behaviour, and what stranded the bench orb with no lease, no
                 * AP and nothing pending) turns one rejected call into a dead
                 * device until someone pulls power. Re-arm eagerly, and without
                 * spending a ladder rung: the network did not say no here. */
                ESP_LOGW(TAG, "connect refused (%s); retrying in %u s",
                         esp_err_to_name(ce), (unsigned)NET_STA_RETRY_S);
                s_retry_pending = true;
                arm_oneshot(s_retry_timer, NET_STA_RETRY_S, "retry");
            }
            break;

        case NET_CMD_JOIN:
            /* Credentials are already in NVS — the handler persisted them before
             * posting, so a failure here costs an association, never the config.
             * The radio half belongs on this task: disconnect()/connect() racing
             * a set_mode() from the AP path is what left the station idle with no
             * timer armed, and serialising every radio mutation here is what
             * keeps that from recurring. */
            s_assoc_fails = 0;
            s_retry_pending = false;
            /* Distinguishes "still waiting for someone to tell me a network" from
             * "trying the one the user just picked". Both were reported as
             * "provisioning", which on a phone mid-setup reads as a page that
             * ignored the Connect button (the first live phone test, where the
             * join actually succeeded and the user never saw it). */
            s_joining = true;
            s_join_cable = m.arg == 1;   /* v1.9.17: who asked decides the setup hotspot's close */
            /* Hold the pair here until a lease vouches for it. Set on this task,
             * before the radio sees it, so a lease that arrives while this handler
             * is still running cannot consume a pair that was never recorded. */
            pend_set(m.ssid, m.pass);
            /* connect() only acts in STA or APSTA mode; a provisioning boot is
             * AP-only until this point (see prov_promote_apsta). Add the station
             * here, on the radio task, so the join is not silently a no-op. */
            prov_promote_apsta();
            /* F12: the access point this join leaves, for a try's return to ask first */
            s_quick_drops = 0;                       /* F12: a new network, a new count */
            s_left_ok = false;
            if (s_sta_up) {
                wifi_ap_record_t ap;
                if (esp_wifi_sta_get_ap_info(&ap) == ESP_OK) {
                    memcpy(s_left_bssid, ap.bssid, sizeof s_left_bssid);
                    s_left_ok = true;
                }
            }
            {
                const esp_err_t je = net_apply_sta_config(m.ssid, m.pass);
                if (je != ESP_OK)
                    ESP_LOGE(TAG, "join(%s) on radio task: %s",
                             m.ssid, esp_err_to_name(je));
            }
            /* Watchdog, not the primary path: normally the driver answers with
             * ASSOCIATED or DISCONNECTED and the ladder takes over from there.
             * If it answers with nothing at all — the wedge on the bench — this
             * is the only thing that brings the station back without a reboot.
             * Harmless when the association is merely slow: NET_CMD_CONNECT
             * breaks out on s_sta_up or a live association and hands the stall
             * to the lease watchdog, and a connect() during a live attempt
             * returns ESP_ERR_WIFI_CONN and is ignored. */
            arm_oneshot(s_retry_timer, NET_STA_RETRY_S, "retry");
            break;

        case NET_CMD_STORE_CREDS:
            /* A lease arrived, so the network accepted this pair: it is now the
             * credential the device will boot with. Nothing writes ssid/pass to
             * NVS anywhere else (see the s_pend_ssid block comment) — that is the
             * point of the whole arrangement, and the reason a wrong passphrase
             * submitted on the config page costs a failed join instead of a
             * device that can no longer reach its own network. */
            if (pend_any()) creds_commit(s_pend_ssid, s_pend_pass);
            pend_clear();
            break;

        case NET_CMD_RESCUE:
            /* §66: the hotspot is a setup mode, never a door beside a running dial.
             * Stored credentials keep being refused, so the orb reboots into one
             * recovery setup boot (QR on the glass, nothing else loaded). That boot
             * keeps the stored network as its fallback and its sojourn reboots back
             * here after CONFIG_ORB_NET_PROV_SOJOURN_S, so an outage alternates a
             * normal boot (which retries) with a setup boot (which offers the phone
             * door) rather than parking the orb on either. The intent is set here,
             * by the device, on purpose: the sojourn's own reboot never sets it, so
             * the two can only alternate, never loop setup into setup. */
            ESP_LOGW(TAG, "rescue: the stored network refused %u times; rebooting into "
                          "setup", (unsigned)s_assoc_fails);
            if (orb_net_request_provisioning()) {
                orb_svc_note_clean_reboot();
                orb_restart_note("rescue: the stored network refused");
                esp_restart();
            }
            break;

        case NET_CMD_AP_HOLD:
            if (s_ap_up && s_setup_boot) {
                /* v1.9.17: the lease starts the hold; who asked decides how much of it runs */
                s_ap_deadline_us = esp_timer_get_time() + (int64_t)m.arg * 1000000;
                setup_ap_decide("lease");
            } else if (s_ap_up) {
                arm_oneshot(s_ap_timer, (uint32_t)m.arg, "ap expiry");
            }
            break;

        case NET_CMD_AP_ROSTER:
            /* v1.9.17: a phone joined or left the hotspot. A cable join's close is already short
             * and stays where the lease put it, so a phone cannot postpone it. */
            if (!s_join_cable) setup_ap_decide("a phone joined or left the hotspot");
            break;

        case NET_CMD_AP_EXPIRED:
            /* The invariant that decides this whole feature: the AP closes
             * because the device BECAME reachable, not because a timer ran
             * out. With no lease the AP is the only door a phone can walk up
             * to, so it stays open and the check merely re-arms. */
            if (s_sta_up) ap_close("lease held, hold expired");
            else if (sojourn_reboots(s_sta_up, s_prov_recovery_session)) {
                /* D4: the recovery session ran out of time and nothing was
                 * achieved. Reboot into the normal path so the stored network is
                 * retried, rather than holding an OPEN AP with an unauthenticated
                 * /api/v1/ota behind it indefinitely. Disarm the fault record
                 * first — the same courtesy POST /api/v1/reboot pays: this is a
                 * planned exit the device decided on, and a next boot that billed
                 * an app for it would report a crash that never happened, which is
                 * exactly the false alarm that makes a fleet UI untrustworthy.
                 * Nothing is written on the way out (D3): a failed session's
                 * credentials never reached flash, so the reboot resumes the pair
                 * that was stored before it.
                 *
                 * DELIBERATELY NOT DONE HERE: do not set D2's intent flag on this
                 * path. This reboot's purpose is to retry the stored network; if it
                 * requested provisioning instead, the next boot would force the AP,
                 * expire, reboot, and request again — an infinite loop between two
                 * unusable states, which is the hazard the guard above exists to
                 * prevent. Only a human requests provisioning: D5's knob, or the
                 * hub on someone's say-so. */
                ESP_LOGW(TAG, "provisioning sojourn expired after %d s with no "
                              "lease; rebooting to retry the stored network",
                         CONFIG_ORB_NET_PROV_SOJOURN_S);
                orb_svc_note_clean_reboot();
                orb_restart_note("provisioning sojourn expired");
                esp_restart();
            }
            else if (!s_provisioning) {
                s_setup_phase = SETUP_PHASE_NONE;   /* v1.9.17: the lease went; the code is back */
                arm_oneshot(s_ap_timer, NET_AP_RECHECK_S, "ap recheck");
                ESP_LOGI(TAG, "SoftAP stays up: no lease yet, checking again in %d s",
                         NET_AP_RECHECK_S);
            }
            break;

        case NET_CMD_SCAN:
            /* The page door armed SCANNING and wants the list. ORB_SCAN_ST_IDLE is what it hands
             * the core: that arm is an intent, not a scan on the air, and §2.2.7 lets the core
             * turn it into a deferral so a Rescan during a join gets results, not a 409. */
            scan_answer(orb_scan_core_request(&s_scan_core, ORB_SCAN_SRC_PAGE, ORB_SCAN_ST_IDLE,
                                              scan_joining(), esp_timer_get_time(),
                                              esp_timer_get_time()));
            break;

        case NET_CMD_SCAN_DONE:
            scan_collect(m.arg);      /* the status the driver posted with the event (§2.2.4) */
            break;

        case NET_CMD_SCAN_TICK:
            /* arg 0: a deadline the core set ran out. arg ORB_SCAN_EV_*: the join ended, which may
             * free a deferred start. The core decides both, and re-arms whatever is left. */
            scan_answer(m.arg ? orb_scan_core_event(&s_scan_core, m.arg, scan_core_state(),
                                                    esp_timer_get_time())
                              : orb_scan_core_timer(&s_scan_core, scan_core_state(),
                                                    esp_timer_get_time()));
            break;

        case NET_CMD_SCAN_BOOT:
            /* First-boot scan for the wired-provisioning door. Posted only from
             * WIFI_EVENT_AP_START while s_provisioning, so the driver is up;
             * scan_boot_begin() is the radio-task owner of the scan state. */
            scan_boot_begin();
            break;

        case NET_CMD_AP_LEASE_POLL:      /* DIAGNOSTIC (item 10) */
            ap_lease_probe();
            break;

        case NET_CMD_LEASE_WATCH:
            /* The association promised a lease and NET_LEASE_WATCHDOG_S passed
             * with none arriving — the state the bench orb sat in for four
             * minutes. Drop it the honest way: a forced disconnect produces a
             * real DISCONNECTED event, self-inflicted by reason, which the
             * already-tested ladder path re-arms without counting a refusal.
             * A disconnect() that itself fails leaves nothing pending, so the
             * watch re-arms rather than handing the device to the silence. */
            if (!lease_watch_should_drop(s_associated, s_sta_up, prov_ap_idle(s_provisioning, s_joining)))
                break;
            ESP_LOGW(TAG, "no lease %u s after associating; dropping the association",
                     (unsigned)NET_LEASE_WATCHDOG_S);
            s_lease_dropped = true;                  /* F12: its DISCONNECTED reconnects at once */
            if (esp_wifi_disconnect() != ESP_OK) {
                s_lease_dropped = false;
                arm_oneshot(s_watch_timer, NET_LEASE_WATCHDOG_S, "lease watchdog");
            }
            break;

        case NET_CMD_LEASE_NUDGE:
            /* v1.9.16e F12 (bench E7 tries 2 and 4): a return associated, no lease came, the
             * DHCP restart that used to run here never got one either, and only the watchdog's
             * drop at 15 s and a fresh association brought the orb back: 18.8 s and 25 s. So at
             * NET_LEASE_NUDGE_S with no lease the association is dropped the same honest way as
             * the watchdog's, and its DISCONNECTED reconnects at once (a return's pinned access
             * point gives way to any of the network's there). NET_LEASE_QUICK_MAX in a row, then
             * a slow DHCP server gets the watchdog's full 15 s; never during a try's own join,
             * which the try's 30 s limit and the watchdog already own. */
            {
                bool trying = false;
                if (s_wtry_mu) {
                    xSemaphoreTake(s_wtry_mu, portMAX_DELAY);
                    trying = s_wtry.st == ORB_WTRY_TRYING;
                    xSemaphoreGive(s_wtry_mu);
                }
                if (!lease_quick_drop_now(s_associated, s_sta_up, prov_ap_idle(s_provisioning, s_joining),
                                          trying, s_quick_drops))
                    break;
            }
            s_quick_drops++;
            ESP_LOGW(TAG, "no lease %u s after associating; dropping the association and joining again now (%u of %u)",
                     (unsigned)NET_LEASE_NUDGE_S, (unsigned)s_quick_drops, (unsigned)NET_LEASE_QUICK_MAX);
            s_lease_dropped = true;                  /* its DISCONNECTED reconnects at once */
            if (esp_wifi_disconnect() != ESP_OK)
                s_lease_dropped = false;             /* the watchdog, still armed, owns it */
            break;

        case NET_CMD_SERIAL:
            /* The console verb runs HERE, on this internal stack: see
             * s_serial_line. The reader copied the line in before posting; the
             * verb may strcspn and strtok it freely. MODE and RESET reboot from
             * inside, and this flag dies with the reboot — no stuck slot. */
            dispatch_serial_cmd(s_serial_line, strcspn(s_serial_line, " "));
            s_serial_busy = false;
            break;

        case NET_CMD_CLAIM_STORE:
            orb_claim_store_on_radio();   /* flash from this internal stack, never the claim's */
            break;

        case NET_CMD_CLAIM_LOAD:
            orb_claim_load_on_radio();    /* O4: the same rule for the takeover's read */
            break;

        case NET_CMD_STUDIO_NVS:
            orb_studio_nvs_on_radio();    /* flash from this internal stack, never the studio task's */
            break;

        /* WM: the try's two settles, both here (never in the esp_timer callback) because a
         * settle arms timers on this task's queue. TICK settles the state at the 30 s limit;
         * OLD re-applies the stored network when a failure — counted or timed out — owns it. */
        case NET_CMD_WTRY_TICK:
            wtry_tick_settle();
            break;

        case NET_CMD_WTRY_OLD:
            wtry_apply_old();
            break;

        case NET_CMD_WTRY_LOG:
            wtry_log_owed();
            break;

        case NET_CMD_CLAIM_DONE:
            /* The claim printed its line; a setup boot that closed its AP meanwhile goes now. */
            if (s_setup_reboot_wait) {
                s_setup_reboot_wait = false;
                setup_reboot("the claim ended");
            }
            /* BF §15: refused `owned` in a setup boot with Wi-Fi up: into the dial, where the
             * page's next CLAIM asks on the glass. 1.5 s after the line, the page reads it. */
            if (s_setup_boot && orb_claim_setup_restart_due(s_sta_up, s_creds_stored)) {
                vTaskDelay(pdMS_TO_TICKS(1200));
                setup_reboot("the claim was refused: owned");
            }
            break;

        default:
            break;
        }
    }
}

/* The handful of codes this device can actually meet at a wall: named ones are
 * worth the screen, everything else prints as its number rather than as a guess.
 * WIFI_REASON_4WAY_HANDSHAKE_TIMEOUT is the one that pays for this function — it
 * is what a wrong passphrase looks like, and the only difference between
 * "retype the password" and "bring me the serial cable". */
static const char *reason_name(uint8_t r)
{
    switch (r) {
    case WIFI_REASON_AUTH_EXPIRE:            return "auth-expired";
    case WIFI_REASON_AUTH_LEAVE:             return "auth-leave";
    case WIFI_REASON_ASSOC_LEAVE:            return "assoc-leave";
    case WIFI_REASON_MIC_FAILURE:            return "mic-failure";
    case WIFI_REASON_4WAY_HANDSHAKE_TIMEOUT: return "wrong-key";
    case WIFI_REASON_IE_IN_4WAY_DIFFERS:     return "4way-ie-differs";
    case WIFI_REASON_AKMP_INVALID:           return "akmp-invalid";
    case WIFI_REASON_802_1X_AUTH_FAILED:     return "1x-auth-failed";
    case WIFI_REASON_CIPHER_SUITE_REJECTED:  return "cipher-rejected";
    case WIFI_REASON_TIMEOUT:                return "timeout";
    case WIFI_REASON_PEER_INITIATED:         return "peer-initiated";
    case WIFI_REASON_AP_INITIATED:           return "ap-initiated";
    case WIFI_REASON_BEACON_TIMEOUT:         return "beacon-timeout";
    case WIFI_REASON_NO_AP_FOUND:            return "no-ap-found";
    case WIFI_REASON_AUTH_FAIL:              return "auth-fail";
    case WIFI_REASON_ASSOC_FAIL:             return "assoc-fail";
    case WIFI_REASON_HANDSHAKE_TIMEOUT:      return "handshake-timeout";
    case WIFI_REASON_CONNECTION_FAIL:        return "connection-fail";
    case WIFI_REASON_AP_TSF_RESET:           return "ap-tsf-reset";
    case WIFI_REASON_ROAMING:                return "roaming";
    default:                                 return NULL;
    }
}

/* The chip's own account of why this boot happened, in one short word. C2 stores
 * every code-blamed reset under the single string "unexpected reset" (orb_svc.c),
 * so the ledger cannot tell a task-watchdog bite from a panic over the LAN. This
 * is the missing class: esp_reset_reason() reports the reset that ENDED the last
 * boot, read on the boot right after a fault it names the crash. The set mirrors
 * orb_reset_blames_code plus the owner/supply family, so a faulting fleet node
 * reads "task-wdt" or "panic" and nothing else says it. */
static const char *rst_name(int rr)
{
    switch (rr) {
    case ESP_RST_UNKNOWN:    return "unknown";
    case ESP_RST_POWERON:    return "poweron";
    case ESP_RST_EXT:        return "ext";
    case ESP_RST_SW:         return "sw";
    case ESP_RST_PANIC:      return "panic";
    case ESP_RST_INT_WDT:    return "int-wdt";
    case ESP_RST_TASK_WDT:   return "task-wdt";
    case ESP_RST_WDT:        return "wdt";
    case ESP_RST_DEEPSLEEP:  return "deepsleep";
    case ESP_RST_BROWNOUT:   return "brownout";
    case ESP_RST_SDIO:       return "sdio";
    case ESP_RST_USB:        return "usb";
    case ESP_RST_JTAG:       return "jtag";
    case ESP_RST_EFUSE:      return "efuse";
    case ESP_RST_PWR_GLITCH: return "pwr-glitch";
    case ESP_RST_CPU_LOCKUP: return "cpu-lockup";
    default:                 return "other";
    }
}

/* The two codes that mean the station came down because WE took it down:
 * esp_wifi_disconnect() on a join, or a set_mode() that rebuilt the interface.
 * They must never feed the failure counter — otherwise toggling the AP from the
 * config page walks the device toward its own rescue threshold with nobody
 * having said no to anything, and a user pressing a button watches the orb
 * conclude that its network is dead. Kept as a predicate rather than inlined in
 * the event handler so the host test can pin it: from the LAN, an
 * incorrectly-counted leave is indistinguishable from a router that is refusing
 * the orb, and it ends with an AP open on the wall that nobody summoned. */
static bool sta_leave_is_self_inflicted(uint8_t reason)
{
    return reason == WIFI_REASON_AUTH_LEAVE || reason == WIFI_REASON_ASSOC_LEAVE;
}

/* The two decisions the association ladder was missing, both born of the
 * bench wedge of 2026-10-12: a retry armed by a self-inflicted leave at boot
 * fired five seconds later INTO a run-but-unleased association — both old
 * guards (s_sta_up, s_provisioning) were still false there, esp_wifi_connect()
 * returned ESP_OK and destroyed the association in flight, and no further
 * event ever arrived to re-arm the ladder. The device sat network-dead until
 * EN was pulsed. Pure, and shaped as predicates like
 * sta_leave_is_self_inflicted() above, so tools/host_tz_test.py can pin the
 * truth tables without a radio: from the LAN a wrong answer here looks
 * exactly like a router that hates the orb. */
static bool connect_attempt_is_moot(bool associated, bool sta_up, bool ap_idle)
{
    return sta_up || associated || ap_idle;
}

static bool lease_watch_should_drop(bool associated, bool sta_up, bool ap_idle)
{
    return associated && !sta_up && !ap_idle;
}

/* v1.9.16e F12: the early lease drop's rule. Associated with no lease and not the setup AP's idle
 * (the watchdog's own rule), not inside a try's join, and fewer than NET_LEASE_QUICK_MAX early
 * drops since the last lease. */
static bool lease_quick_drop_now(bool associated, bool sta_up, bool ap_idle, bool trying,
                                 unsigned quick_drops)
{
    return lease_watch_should_drop(associated, sta_up, ap_idle) && !trying &&
           quick_drops < NET_LEASE_QUICK_MAX;
}

/* v1.9.16d F12: how soon a DISCONNECTED reconnects. The ladder's back-off for a refusal or any
 * other leave; but a leave the lease watchdog made itself (an association that never produced a
 * lease) is the orb's own decision to try again, so it goes in NET_LEASE_REDO_S, not 5 s.
 * v1.9.16e (bench E7 tries 3 and 4): so does any leave while a return's config names the access
 * point it left (no-ap-found, code-4): that access point said no, and any access point of the
 * network is asked at once, not after the ladder's 5 s. The leave still counts as a refusal. */
static uint32_t sta_retry_after_s(bool refused, bool lease_dropped, bool pinned, unsigned attempt)
{
    if (pinned) return NET_LEASE_REDO_S;
    if (!refused && lease_dropped) return NET_LEASE_REDO_S;
    return retry_delay_s(attempt ? attempt : 1);
}

static void on_wifi(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    (void)arg; (void)base; (void)data;
    switch (id) {
    case WIFI_EVENT_STA_START:
        /* During provisioning there is no station profile to associate with yet,
         * so do not fire a connect() that can only fail — the user has not
         * submitted credentials. The join endpoint starts it instead. */
        /* Except on the boot that is about to push the stored profile (s_boot_join): a
         * connect here runs on the driver's own cached copy in nvs.net80211, and the boot
         * JOIN's set_config then met "sta is connecting, cannot set config" —
         * ESP_ERR_WIFI_STATE on every boot (bench integration-7, console-01 08:01:57), with
         * the station associating on whatever the cache held rather than on `storage`'s
         * pair. The JOIN connects itself; this start only spends the flag. */
        if (s_boot_join) { s_boot_join = false; break; }
        if (!s_provisioning) esp_wifi_connect();
        break;

    case WIFI_EVENT_STA_CONNECTED:
        /* The driver's word that the association is real; the lease is still on
         * its way. Two obligations, both from the bench wedge: a retry timer
         * armed by an EARLIER failure must not survive into this association —
         * cancel on CONNECTED, not on the lease, because the unleased window
         * between the two is exactly where the wedge lived — and a lease that
         * never arrives needs an owner, which is the watchdog. */
        s_associated = true;
        /* F12: stopped whether or not the ladder marked it pending: a try's return arms it as a
         * plain "sta-retry" (wtry_apply_old) without the mark, and that stale timer, firing into
         * a live association, re-armed the lease watchdog and stretched its 15 s to 19. */
        s_retry_pending = false;
        esp_timer_stop(s_retry_timer);
        arm_oneshot(s_watch_timer, NET_LEASE_WATCHDOG_S, "lease watchdog");
        arm_oneshot(s_nudge_timer, NET_LEASE_NUDGE_S, "lease nudge");   /* F12: the early drop, before it */
        break;

    case WIFI_EVENT_STA_DISCONNECTED: {
        const wifi_event_sta_disconnected_t *ed = data;
        const uint8_t reason = ed ? ed->reason : 0;
        s_sta_up = false;
        s_associated = false;
        s_rssi   = -999;
        if (reason) s_last_reason = reason;
        scan_join_over(ORB_SCAN_EV_DISASSOC);   /* BF1 §2.2.2: a deferred scan may start now */
#if CONFIG_ORB_NET_MDNS
        /* Withdraw the STA advertisement on the disconnect, not on the lease
         * expiry: an orb that has lost the association is unreachable right now,
         * and a hub holding it in cache for another 120 s is a hub dialing a
         * dead address. The re-announce rides the next IP_EVENT_STA_GOT_IP, and
         * a blip that never reaches a lease withdrawal costs one goodbye. */
        orb_mdns_set_sta(false, 0);
#endif
        if (prov_ap_idle(s_provisioning, s_joining)) break;   /* AP up, nothing submitted: no ladder */
        if (s_retry_pending) break;        /* driver's second event for one failure */
        /* See sta_leave_is_self_inflicted(): a leave we caused is not a refusal,
         * so it costs the ladder nothing. The retry is armed regardless, because
         * an unowned disconnect must never end with the device sitting down
         * forever with nothing pending. */
        esp_timer_stop(s_nudge_timer);           /* F12: the association it nudged is gone */
        const bool refused = !sta_leave_is_self_inflicted(reason);
        const unsigned attempt = refused ? ++s_assoc_fails : s_assoc_fails;
        const uint32_t delay   = sta_retry_after_s(refused, s_lease_dropped, s_ret_pin, attempt);
        s_lease_dropped = false;
        char fb[16];
        const char *nm = reason_name(reason);
        if (!nm) { snprintf(fb, sizeof(fb), "code-%u", reason); nm = fb; }
        if (refused) ESP_LOGW(TAG, "disassociated: %s (reason %u, attempt %u); "
                                   "retrying in %u s", nm, reason, attempt,
                             (unsigned)delay);
        else         ESP_LOGI(TAG, "disassociated: %s (reason %u) — self-initiated, "
                                   "not counted; retrying in %u s", nm, reason,
                              (unsigned)delay);
        s_retry_pending = true;
        arm_retry_after(delay);
        /* WM: a DISCONNECTED whose reason the driver did not put in our own hand is the
         * network answering NO, whatever the reason code says — the same call for
         * AUTH_EXPIRE and WRONG_KEY, because the state machine does not rank refusals.
         * The core counts to two and, independently of this call site's gate, refuses to
         * count a leave we caused ourselves (§8: one AUTH_EXPIRE inside the window must
         * not read as three).
         * v1.9.16 bench (CRASH 1/2): this handler runs on the DEFAULT EVENT LOOP (sys_evt),
         * not the net task, and its stack overflowed when the line's JSON and the return's
         * NVS read and driver call ran here. Both now go to the net task as posts:
         * NET_CMD_WTRY_LOG prints the line the change owes (none for a finished try), and
         * NET_CMD_WTRY_OLD re-applies the stored network, replacing the ladder arm above
         * with its own 5 s start, so the try's own deadline stops mattering. */
        int wact = ORB_WTRY_DO_NOTHING;
        bool wlog = false;
        if (refused && s_wtry_mu) {
            xSemaphoreTake(s_wtry_mu, portMAX_DELAY);
            wact = orb_wtry_refused(&s_wtry, nm, !refused, wtry_now_ms());
            wlog = orb_wtry_log_owed(&s_wtry);
            xSemaphoreGive(s_wtry_mu);
        }
        if (wlog) net_post(NET_CMD_WTRY_LOG, 0);
        if (wact == ORB_WTRY_DO_APPLY_OLD) net_post(NET_CMD_WTRY_OLD, 0);
        /* Credentials exist but are not working. Past the threshold the orb reboots
         * into setup (NET_CMD_RESCUE, §66) so a phone can give it the new pair; a
         * setup boot itself never rescues (it is already the door). Without this the
         * only exit from a changed router passphrase is serial + an NVS erase.
         * WM: and never while a try runs — the whole point of the try is that a
         * refusal is expected; the threshold belongs to the stored network's ladder,
         * which the return re-arms. (pinned by a text lint: this gate may not vanish) */
        if (refused && !s_setup_boot && CONFIG_ORB_NET_AP_RESCUE_FAILS > 0 &&
            attempt == (unsigned)CONFIG_ORB_NET_AP_RESCUE_FAILS && !wtry_busy_now())
            net_post(NET_CMD_RESCUE, 0);
        break;
    }

    case WIFI_EVENT_AP_START:
        s_ap_up = true;
        s_ap_sta_n = 0;
        ESP_LOGI(TAG, "SoftAP up — join it and open the URL in the log above");
#if CONFIG_ORB_NET_CAPTIVE_DNS
        dns_start();                 /* advertise + answer, so phones show "Sign in" */
#endif
#if CONFIG_ORB_NET_MDNS
        /* The AP half of the advertisement, and the reason item 4 is not just a
         * LAN feature: after a factory reset (item 10) the orb has no lease at
         * all, and the SoftAP is the only place it can be found. A wired hub
         * still cannot route to 192.168.4.1 — the same limit that makes the boot
         * scan log PROVSCAN lines — so this serves the phone that joined the AP,
         * which is exactly who is standing there in that scenario. */
        if (s_ap_netif) {
            esp_netif_ip_info_t ai;
            if (esp_netif_get_ip_info(s_ap_netif, &ai) == ESP_OK && ai.ip.addr)
                orb_mdns_set_ap(true, ai.ip.addr);
            else
                ESP_LOGW(TAG, "mdns: no SoftAP address yet — not advertised on the AP");
        }
#endif
        /* First-boot scan for the wired-provisioning door: a wired-only hub has
         * no route to 192.168.4.1, so it reads the network list off the serial
         * log instead of the page. scan_collect() logs each result as a
         * PROVSCAN line while s_provisioning. Posted, not called: the event task
         * must not touch the driver. */
        if (s_provisioning) net_post(NET_CMD_SCAN_BOOT, 0);
        break;

    case WIFI_EVENT_AP_STOP:
        /* The driver's word that the AP is really gone, which is what makes
         * ap_close()'s early return honest. */
        s_ap_up = false;
        s_ap_hold_s = 0;
        s_ap_sta_n = 0;
#if CONFIG_ORB_NET_CAPTIVE_DNS
        dns_stop();                  /* the AP is down; take its resolver with it */
#endif
#if CONFIG_ORB_NET_MDNS
        /* Same reasoning as the resolver above, and the reason this rides
         * AP_STOP rather than ap_close()'s own early return: the driver is the
         * only one that knows the AP is genuinely down, and a goodbye for an AP
         * that is still up tells a hub to stop showing an orb it can still
         * reach. If the STA still has its lease the responder keeps running for
         * that interface and sends no goodbye at all. */
        orb_mdns_set_ap(false, 0);
#endif
        break;

    case WIFI_EVENT_AP_STACONNECTED: {
        /* Provisioning evidence, and the half a lease can never stand in for:
         * this says a client associated with the SoftAP. Whether it then got an
         * address is on_ap_lease below. Together the two lines separate a phone
         * that never reached the orb from one that reached it and was refused an
         * address — a distinction that could not be made from the device before,
         * because neither event was observed. */
        const wifi_event_ap_staconnected_t *ac = data;
        if (ac) {
            ESP_LOGI(TAG, "SoftAP: %02x%02x%02x%02x%02x%02x joined (aid %u)",
                     ac->mac[0], ac->mac[1], ac->mac[2],
                     ac->mac[3], ac->mac[4], ac->mac[5], (unsigned)ac->aid);
            /* DIAGNOSTIC (item 10): remember who joined, zero the frame counter,
             * and let the net task watch for their address. Posted, never run
             * inline: the probe blocks, and an event callback must not. */
            memcpy(s_ap_last_mac, ac->mac, 6);
            net_post(NET_CMD_AP_LEASE_POLL, 0);
        }
        s_ap_sta_n++;                       /* v1.9.17: who is on the hotspot decides its close */
        net_post(NET_CMD_AP_ROSTER, 0);
        break;
    }

    case WIFI_EVENT_AP_STADISCONNECTED: {
        const wifi_event_ap_stadisconnected_t *ad = data;
        if (ad)
            ESP_LOGI(TAG, "SoftAP: %02x%02x%02x%02x%02x%02x left (aid %u, reason %u)",
                     ad->mac[0], ad->mac[1], ad->mac[2],
                     ad->mac[3], ad->mac[4], ad->mac[5],
                     (unsigned)ad->aid, (unsigned)ad->reason);
        if (s_ap_sta_n) s_ap_sta_n--;
        net_post(NET_CMD_AP_ROSTER, 0);
        break;
    }

    case WIFI_EVENT_SCAN_DONE: {
        /* Post only — the event task must not call into the driver, same rule
         * the timer callbacks live by. Unconditional: even after the page gave
         * up waiting, the driver's record list still has to be freed —
         * scan_collect() handles the not-SCANNING case.
         *
         * BF1 §2.2.4: the driver's status rides the post. Nobody read it until now, and a scan the
         * driver aborted around a connect therefore looked exactly like a room with no networks —
         * the finding's whole first pass. */
        const wifi_event_sta_scan_done_t *sd = data;
        net_post(NET_CMD_SCAN_DONE, (sd != NULL && sd->status != 0) ? (int)sd->status : 0);
        break;
    }

    default:
        break;
    }
}

/* --------------------------------------------------------------------------
 * Time: SNTP
 *
 * Configured at bring-up but NOT started there: lwIP's SNTP client sends its
 * first request from sntp_init(), and doing that before the station has a lease
 * means the DNS lookup for the server hostname runs against the empty resolver
 * set a pre-DHCP interface has. The exchange then fails, the client retreats to
 * the 15 s -> 150 s retry ladder, and the first real time the orb gets can be
 * minutes after the network it needed was already up. Starting on
 * IP_EVENT_STA_GOT_IP (on_ip below) costs nothing on that path and keeps the
 * hourly CONFIG_LWIP_SNTP_UPDATE_DELAY re-sync running from the first answer.
 *
 * Two servers, not one: if pool.ntp.org's hostname does not resolve (or its
 * anycast instance is down) the client fails over to time.google.com instead of
 * losing the clock until the next association. That failover is what
 * CONFIG_LWIP_SNTP_MAX_SERVERS=3 in sdkconfig.defaults pays for — the IDF
 * default of 1 makes the second entry impossible to register at all.
 * ------------------------------------------------------------------------ */
#define NET_SNTP_SERVERS 2

/* lwIP's esp_netif_sntp_init() checks the server count at RUNTIME and its
 * failure path returns ESP_OK anyway (esp_netif_sntp.c:48 -> the ESP_GOTO_ON_FALSE
 * jumps to `err:` without ever assigning the error to `ret`), so a stale
 * sdkconfig that still has CONFIG_LWIP_SNTP_MAX_SERVERS=1 produces a device that
 * quietly never syncs and reports success. Fail the build instead, where it is
 * visible: the pin that matters is the one in sdkconfig.defaults. */
_Static_assert(CONFIG_LWIP_SNTP_MAX_SERVERS >= NET_SNTP_SERVERS,
               "CONFIG_LWIP_SNTP_MAX_SERVERS must be >= the orb_net server list");

/* Set once SNTP has stepped the system clock during this boot; deliberately
 * never cleared. Losing the AP does not make the epoch wrong — it only stops it
 * being corrected — and both readers (the dial's source switch and
 * /api/v1/status) treat it as "time() is trustworthy", not "association up". */
static volatile bool s_time_synced;

/* Runs on the lwIP tcpip task, not the caller's — so it must do nothing but
 * record the fact. The dial reads s_time_synced from the LVGL task; a bool
 * write is atomic on the S3 and the value only ever goes false -> true. */
static void sntp_sync_cb(struct timeval *tv)
{
    s_time_synced = true;
    /* Re-run tzset() now that the real instant is in the clock. This newlib
     * decides DST from the time it sees when tzset() runs, so a TZ loaded at
     * bring-up while the clock still read 1970 (the post-power-cut path, before
     * the RTC epoch survives anything) computed its DST state for Jan-1970 — and
     * later localtime_r() calls do NOT recompute it. One tzset() per sync, i.e.
     * per boot and then hourly, is what makes the dial land on the right side of
     * a DST boundary. Only tzset here, never setenv: the TZ string itself changes
     * only from the httpd task, and setenv() reallocating the environment is not
     * something to be doing on someone else's task for no reason. */
    tzset();
    /* Second granularity out of the callback is enough to log and to prove the
     * exchange landed: the dial's sub-second fraction comes from esp_timer in
     * compose_now() regardless of what the callback saw. */
    ESP_LOGI(TAG, "sntp: time synced, epoch %lld s",
             (long long)(tv ? tv->tv_sec : 0));
}

/* DIAGNOSTIC (item 10) — see the note by s_ap_last_mac for why the lease table
 * and not an IP event is the witness here.
 * RADIO TASK ONLY: blocks ~14 s, so it must never run in an event callback. */
static void ap_lease_probe(void)
{
    if (!s_ap_netif) return;
    esp_netif_pair_mac_ip_t pair = { 0 };
    memcpy(pair.mac, s_ap_last_mac, 6);

    for (int i = 0; i < 14; i++) {
        vTaskDelay(pdMS_TO_TICKS(1000));
        pair.ip.addr = 0;
        if (esp_netif_dhcps_get_clients_by_mac(s_ap_netif, 1, &pair) == ESP_OK &&
            pair.ip.addr != 0) {
            ESP_LOGW(TAG, "SoftAP probe: server ASSIGNED " IPSTR " to "
                          "%02x:%02x:%02x:%02x:%02x:%02x after %d s",
                     IP2STR(&pair.ip), pair.mac[0], pair.mac[1], pair.mac[2],
                     pair.mac[3], pair.mac[4], pair.mac[5], i + 1);
            return;
        }
    }
    ESP_LOGE(TAG, "SoftAP probe: the DHCP server granted NO address to "
                  "%02x:%02x:%02x:%02x:%02x:%02x in 14 s",
             s_ap_last_mac[0], s_ap_last_mac[1], s_ap_last_mac[2],
             s_ap_last_mac[3], s_ap_last_mac[4], s_ap_last_mac[5]);
}

/* The SoftAP's DHCP server reporting a lease. esp_netif posts this from lwIP's
 * dhcps new-lease callback (esp_netif_lwip.c:1133 -> :1064) the moment an
 * address is committed to a joined client, so it is the device's own answer to
 * the one item 10 question the bench could not settle: does a phone that joins
 * the provisioning AP actually get an address? Logged, not acted on: the only
 * interface here running a server is the AP, and a lease handed to someone else
 * must not be mistaken for the station's own — which is why this is not folded
 * into on_ip(), whose whole job is to claim a lease for the STA. */
static void on_ap_lease(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    (void)arg; (void)base;
    if (id != IP_EVENT_AP_STAIPASSIGNED) return;

    const ip_event_ap_staipassigned_t *ev = data;
    if (!ev) return;
    ESP_LOGI(TAG, "SoftAP: leased " IPSTR " to %02x%02x%02x%02x%02x%02x",
             IP2STR(&ev->ip),
             ev->mac[0], ev->mac[1], ev->mac[2],
             ev->mac[3], ev->mac[4], ev->mac[5]);
}

static void on_ip(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    (void)arg; (void)base;
    if (id != IP_EVENT_STA_GOT_IP) return;

    const ip_event_got_ip_t *ev = (const ip_event_got_ip_t *)data;
    snprintf(s_ip, sizeof(s_ip), IPSTR, IP2STR(&ev->ip_info.ip));
    s_sta_up       = true;
    /* The association delivered the lease: the watchdog that guards exactly
     * this hand-off has nothing left to guard. */
    esp_timer_stop(s_watch_timer);
    esp_timer_stop(s_nudge_timer);               /* F12: nothing left to drop */
    s_quick_drops = 0;                           /* F12: the next stall gets its early drops */
    s_provisioning = false;
#if CONFIG_ORB_NET_MDNS
    /* The lease is the address a browser should be sent to, so the advertisement
     * starts here and nowhere earlier: before the lease the orb has no reachable
     * name on the LAN, and announcing one would hand out 0.0.0.0. Posted from an
     * event handler, which is allowed: orb_mdns_set_sta only sets flags and, on
     * the first call, creates the socket and its own task. */
    orb_mdns_set_provisioning(false);
    orb_mdns_set_sta(true, ev->ip_info.ip.addr);
#endif
    /* The lease is the word that the join the user pressed Connect for actually
     * landed; until then /api/v1/status keeps saying "joining" rather than falling
     * back to "provisioning", which is what made the first phone test look ignored.
     *
     * Captured BEFORE the clear below, because it is also what authorises the
     * credential write: a lease that answers a submission means the submitted pair
     * worked, and only that pair may be committed. A lease from the boot-time
     * auto-retry of what is already in flash must not touch NVS at all. */
    const bool answers_a_join = s_joining;
    /* WM: with no try in play the old rule stands alone — a lease vouches for a join.
     * While a try owns the decision the try's rules decide, and the lease of the TRY's
     * network is the answer even though the 30 s may have flipped the state since it
     * was sent: a lease that arrives while the orb is already going back has won
     * nothing, it is logged and stays uncommitted. The commit path below is unchanged
     * — a DO_COMMIT still stores under exactly today's rule (the pending pair, the
     * net task's write) — the try is only a gate in front of it, never a new path. */
    bool store_creds    = lease_verifies_creds(s_pend_valid, answers_a_join);
    bool try_committed  = false;
    if (s_wtry_mu) {
        xSemaphoreTake(s_wtry_mu, portMAX_DELAY);
        const int wd = orb_wtry_lease(&s_wtry, s_ip, wtry_now_ms());
        if (wd == ORB_WTRY_DO_COMMIT) {
            store_creds   = s_pend_valid;   /* today's rule, against the joined pair */
            try_committed = true;
        }
        const bool wlog = orb_wtry_log_owed(&s_wtry);   /* sys_evt: ask, never print */
        xSemaphoreGive(s_wtry_mu);
        if (wlog) net_post(NET_CMD_WTRY_LOG, 0);
        /* WM: an answer ended the deadline; stop its timer. The JOINED state ignores a
         * tick anyway — a finished timer is simply one less thing to reason about. */
        if (try_committed) esp_timer_stop(s_wtry_timer);
    }
    s_joining      = false;
    s_assoc_fails  = 0;      /* back-off is per-outage, not per-device-life */
    scan_join_over(ORB_SCAN_EV_GOT_IP);   /* BF1 §2.2.2: this is what frees a deferred scan */
    ESP_LOGI(TAG, "associated: config page at http://%s/", s_ip);
    stage_probe("sta-connected");

    /* Deferred credential write, D3. Posted rather than done here: the pending
     * pair belongs to the radio task, and this handler runs on the default event
     * loop. If the queue is full the pair simply survives to the next lease —
     * losing the write is safe, losing the old credential was not. */
    if (store_creds) net_post(NET_CMD_STORE_CREDS, 0);

    /* A lease is what closes the provisioning AP — see NET_CMD_AP_EXPIRED for
     * why the close is conditioned on this rather than on the timer alone.
     * Posted rather than called directly: this runs on the default event loop,
     * where esp_wifi_set_mode() is off-limits. */
    net_post(NET_CMD_AP_HOLD, CONFIG_ORB_NET_AP_HOLD_S);

    /* Lease + DHCP-supplied resolver exist now, so the NTP exchange can be
     * resolved and answered. esp_netif_sntp_start() is stop-then-init
     * (esp_netif_sntp.c:170-180), so this is idempotent on every reconnect: it
     * re-arms the ladder rather than stacking clients, and a network that drops
     * for a minute gets a fresh sync attempt on the way back instead of waiting
     * out the hourly timer. */
    const esp_err_t se = esp_netif_sntp_start();
    if (se != ESP_OK)
        ESP_LOGW(TAG, "sntp_start: %s (clock keeps free-running)", esp_err_to_name(se));

    /* O1-claim: a code the cable handed over before the join can be traded now. Only a
     * task notify here — this is the default event loop. */
    orb_claim_on_lease();
    orb_studio_on_lease();          /* O3: an owed session or a due check-in may go now */
}

/* --------------------------------------------------------------------------
 * HTTP handlers
 *
 * Routes are registered in httpd's own table; no dispatch function, and the
 * URI-match table is sized at compile time from HTTPD_URI_CONTAINS-style
 * defaults, so the only runtime cost here is the handlers themselves.
 * ------------------------------------------------------------------------ */
#define PANIC_JSON_BYTES 2048  /* task snapshot, stack, code words, heap (orb_panic.c) */

static esp_err_t h_status(httpd_req_t *req)
{
    const esp_app_desc_t *app = esp_app_get_description();
    /* 1536, sized by readings taken on orb-B on 2026-10-12, not by estimates.
     * Ten identical requests at e85645e measured 1117 B, with three ledger rows
     * published and no app status line printed. A board that had just booted read
     * 1111 B, and 1115 B and 1116 B appeared between those. The spread comes from
     * the fields themselves, not from noise: wifi_reason_name is a string out of
     * reason_name(), and idle.dimmed prints true or false. The longest name that
     * table offers is handshake-timeout at 17 B, 6 B beyond the assoc-leave seen
     * here, and counter digit widths add a byte apiece. A realistic ceiling sits
     * near 1123 B, which leaves about 410 B in this frame. Quote a range, never
     * one number: the width tracks uptime and recent drops. The frame grew from
     * 512 through 640 and 960 as fields joined it, and every addition was
     * re-measured with `curl -s "ORB/api/v1/status?full=1" | wc -c`, never added up here.
     *
     * The "name" field is the one whose width a measurement cannot pin, because
     * the operator chooses it: the field costs 10 B unnamed and 42 B at the
     * 32-byte ceiling orbfleet and NET_NAME_MAX both enforce. Measured on orb-B
     * on 2026-10-14 at the ceiling, eight identical requests read 1159 B and five
     * after the clear read 1127 B, so the field costs its full 32 B and nothing
     * else moved. Worst case is therefore 1159 B in a 1536 B buffer — 377 B of
     * headroom, and 36 B below the ~1165 B this comment estimated before the bench
     * run. Re-measure the same way when a field joins the frame: set a 32-character
     * name with `curl -X POST -d '{"name":"nnn…"}' ORB/api/v1/name`, then count
     * `curl -s "ORB/api/v1/status?full=1" | wc -c`, and quote a range rather than one number
     * because the width still tracks uptime and recent drops.
     *
     * The fw field grew when the image began carrying a declared version rather than
     * a bare git describe: it now reads v1.0.0+e1a2b3c-dirty at 20 B, and 25 B with
     * an -rc.N in front of the metadata. The fw field fits the frame; the reset-pair
     * paragraph below is the current bound on total width, and the re-measure above
     * is what settles it against hardware.
     *
     * The ledger binds before this frame does. D35 moved the ledger array to a
     * 2048 B PSRAM block — the seeded clock and picker name their caps and slugs longer
     * than the compiled trio did, and six shipped rows measured past the old
     * 1024 B internal static (observed: the seventh row fell off on orb-B
     * 2026-10-21). The frame below still rejects rather than clips: the ledger
     * answers an error array and the body answers a 500, because a truncated
     * body parses as nothing and the page shows a blank card. The merged body
     * measured 1118 B on
     * orb-A on 2026-10-12 over the LAN with those rows' counters at zero, and the
     * fleet build before the ledger measured 668-676 B on orb-B at the 960 frame,
     * the -dirty stamp adding the extra 5-7 B.
     *
     * The mac field costs a fixed 21 B, counted off the wire. Its value is
     * verified against hardware: orb-B reports 44bd8d782618, equal to `esptool
     * read_mac` on that board, and it matches the eFuse read through the native Go
     * flasher and the sysfs USB descriptor for the same port. ESP_MAC_WIFI_SOFTAP
     * would have ended 2619, one off, and every hub join key is BASE.
     * mac_addr.c:366-387 derives the SoftAP address as memcpy(base) then
     * mac[5] += 1, live while CONFIG_ESP_MAC_ADDR_UNIVERSE_WIFI_AP=y.
     *
     * The reset pair and per-app reason joined the frame on 2026-10-21 for the
     * menu-fault investigation, and the frame grew 1536 -> 2048 to hold them.
     * esp_reset_reason() is fixed for a boot's life, so "rst"/"rst_name" cost a
     * flat ~34 B. The per-app "reason" costs ~28 B but only on a faulted row;
     * "unexpected reset" is the widest string orb_svc ever stores, so 11 rows
     * faulted together add ~300 B over the 1159 B the same ledger measured bare
     * (orb-A, 2026-10-21). Worst case lands near 1510 B in a 2048 B frame. Both
     * the ledgers reject rather than clip, so re-measure with `curl -s
     * ORB/api/v1/status | wc -c` before trusting a fuller ledger over this cap.
     *
     * Static, not stack, per the s_scan_json rule above: 1536 B on a 4 KB httpd
     * task was already most of the stack. D19's second name list per row pushed it
     * past the point where a glance at the size is a gamble. Handlers run serially
     * on the single httpd task, so one instance is safe, and .bss is the honest
     * place for a buffer this size. The /api/v1/config buffer has host_tz_test.py
     * recomputing its worst case from the zone table; as of K1-4 this one has the
     * same, from its own format strings (below).
     * §43: PSRAM, and 6 KB. Five installed apps' records (wasm apps carry more of them)
     * overflowed 2048 B on orb-A ("status body overflow (2090 B)"), and 2 KB of internal
     * .bss is worth more elsewhere; httpd copies out of it, so PSRAM costs nothing.
     *
     * K1-4 (2026-11-19): "dev_mode" joined BOTH frames — 12 B of key (`,"dev_mode":`) plus
     * 4 or 5 B of value, true or false. Re-measured off hardware is still the bench's job
     * (the curl recipe above); the worst case is measured off the format, not summed by
     * hand: tools/host_dev_mode_test.py lifts both snprintf format strings out of this
     * file as the compiler folds them, swaps every conversion for the widest value its
     * field can carry (integers at their type's maximum, strings at 40 B, the panic and
     * app-ledger splices at their own buffers' 319 and 2047 B), and goes red when the
     * frame grows past what is claimed here. Plain 1388 B, full 7041 B, against the
     * 7168 B this buffer rejects at (I4-4's "uptime_s" and "tls_live" are in the
     * internal block, so only the full figure moved; BF10 §10 fix 6's "heap_low" is in
     * that block beside them — %s of true or false, so the full frame moved 6364 →
     * 6418 B and the K1/K2b integration counts K2's "auth" and
     * "boot" in both frames too; sdw's "wipe" and "wipe_card" in the full frame's sd object
     * took 113 B of it; i8 bench F23/F24's "question" and the plain frame's own
     * "sd":{"wipe","wipe_card"} took the plain frame from 1054 to 1230 B; the integration-9
     * merge put the laptop line's idle "moves" and "glass" and its 383 B photo object in the
     * full frame beside all of that, 6310 B, past the old 6144 B bound, so the buffer is 7 KB:
     * PSRAM, which httpd copies out of, so the KB costs no internal RAM); the setup page's
     * "host" (the .local name, 2026-11-22) took 54 B of each, to 1284 and 6364 B; BF10's
     * "heap_low" took 54 B worst-case off the full frame alone, to 6418 B; v1.9.8's "keys" (the
     * API-key switch, %s of true or false) took 50 B of each, to 1334 and 6468 B, and the full frame's "pace" (v1.9.8, three u32) 72 B
     * more, to 6540 B; SV 2a's "wake" object (the wake channel's bench counters, a 448 B
     * buffer) 447 B more at most, to 6987 B; v1.9.16c F13's "ssid" (the network's name, measured
     * here at the 40 B every string gets) 54 B of each, to 1388 and 7041 B. An escaped name can
     * reach 64 B (32 bytes, every one a quote), 24 B past that measure: 7065 B at the very worst,
     * still under the bound. The plain frame keeps about 5.7 KB of headroom, the full frame about
     * 100 B; the full frame is still the one to size a new diagnostic against, and the next one
     * needs a bigger buffer. */
    EXT_RAM_BSS_ATTR static char json[7168];

    /* Which A/B slot is running, and whether the bootloader still considers it
     * unproven. This is what makes an OTA observable: /api/v1/ota stages into the
     * other slot and /api/v1/reboot switches to it, so after a reboot this is the
     * only way to tell the two apart from the LAN — and with rollback compiled in,
     * "pending" here means the self-revert safety net is still armed. */
    const esp_partition_t *slot = esp_ota_get_running_partition();
    esp_ota_img_states_t img = ESP_OTA_IMG_UNDEFINED;
    if (slot) esp_ota_get_state_partition(slot, &img);
    const char *img_str =
        img == ESP_OTA_IMG_PENDING_VERIFY ? "pending" :
        img == ESP_OTA_IMG_VALID          ? "valid"   :
        img == ESP_OTA_IMG_INVALID        ? "invalid" :
        img == ESP_OTA_IMG_ABORTED        ? "aborted" :
        img == ESP_OTA_IMG_NEW            ? "new"     : "undefined";

    /* Read the signal straight from the driver rather than trusting s_rssi:
     * that is only refreshed by event handlers, so it went stale and reported
     * -999 (the disconnected sentinel, which is what on_wifi leaves it at) even
     * while the station was happily associated — the first live check of this
     * endpoint showed exactly that nonsense next to state:"connected". Asking
     * the driver per request is cheap and is always the current value, which is
     * what makes the number usable for placement decisions. */
    int rssi = s_rssi;
    /* v1.9.16c F13 (bench C8): neither page could name the network the orb is on. "ssid" is the
     * network of the association that holds the lease, from the same driver read as rssi, JSON
     * escaped the Wi-Fi try's way (orb_wtry_esc: `"` and `\` escaped, control bytes dropped);
     * "" while there is none (joining, the hotspot, down). Both frames carry it. */
    char ssid_js[2 * NET_SSID_MAX + 1] = "";
    if (s_sta_up) {
        wifi_ap_record_t cur;
        if (esp_wifi_sta_get_ap_info(&cur) == ESP_OK) {
            rssi = (int)cur.rssi;
            char raw[NET_SSID_MAX + 1];
            memcpy(raw, cur.ssid, NET_SSID_MAX);
            raw[NET_SSID_MAX] = '\0';
            if (orb_wtry_esc(ssid_js, sizeof ssid_js, raw) == (size_t)-1) ssid_js[0] = '\0';
        }
    }

    /* One reading of the clock, used for both the epoch echo and the zone
     * offset — they must describe the same instant or the page shows an offset
     * for a second the dial never displayed. tz_offset is measured, not stored:
     * it is what makes a valid-looking-but-degenerate POSIX rule visible (the
     * device cannot know "XX3" was meant to be a zone, but it can say "+0:00").
     *
     * Pre-sync (epoch < CLOCK_EPOCH, i.e. the first seconds after a power cut)
     * this offset is measured against the 1970 clock, so it is the offset that
     * instant would have had — which can be the wrong side of a DST boundary.
     * "synced":false tells the page not to trust it yet; the sync callback's
     * tzset() fixes the dial itself as soon as the real epoch lands. */
    const time_t now = time(NULL);

    /* The 802.11 reason in words, not as a number: "attempt 1, reason 204" on a
     * phone during setup is unreadable (a user can be expected to act on "wrong
     * password" and on nothing else), and 204 in particular is the code a wrong
     * passphrase returns. The number stays in the reply for tooling. */
    char rbuf[16];
    const char *rname = reason_name(s_last_reason);
    if (!rname) {
        snprintf(rbuf, sizeof(rbuf), "code-%u", (unsigned)s_last_reason);
        rname = rbuf;
    }

    /* The reset that ended the LAST boot, read once: esp_reset_reason() is fixed
     * for a boot's life, so every poll of a booted node reports the same class.
     * This is the field the C2 ledger cannot give — it stores every code reset as
     * "unexpected reset", so a task-watchdog bite and a panic look identical from
     * the hub. Here they read task-wdt and panic. See rst_name(). */
    const int rst = (int)esp_reset_reason();
    const char *rst_nm = rst_name(rst);
    /* The panic that reset rst_name says "panic" about, in the panic's own words:
     * kind, PC, cause and backtrace, ~230 B when present (orb_panic.c). Without it
     * a crash nobody captured is a name with no location. PSRAM, allocated on the
     * first read, never .bss: 320 B of internal .bss was enough to tip the boot's
     * post-wifi_start margin into a crash loop on 2026-10-31. */
    static char *panic_json;
    if (!panic_json) panic_json = heap_caps_malloc(PANIC_JSON_BYTES, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (panic_json) (void)orb_panic_json(panic_json, PANIC_JSON_BYTES);
    /* The gallery's viewer and worker (PSRAM, like the panic record): the one way to see a
     * plane that never lands without a serial cable. gal8-1's two yield fields widened the
     * worker object's worst case past 320, so the record holds 384 and the view's own door
     * moved with it. */
    static char *photo_json;
    if (!photo_json) photo_json = heap_caps_malloc(384, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (photo_json) {
        int k = snprintf(photo_json, 384, "\"photo\":{");
        k += orb_photo_debug(photo_json + k, 384 - (size_t)k);
        if (k < 360) k += snprintf(photo_json + k, 384 - (size_t)k, ",\"view\":\"");
        if (k < 360) k += orb_photos_debug(photo_json + k, 360 - (size_t)k);
        if (k < 380) snprintf(photo_json + k, 384 - (size_t)k, "\"},");
        else photo_json[0] = 0;                 /* never a broken object */
    }

    /* The chip's BASE MAC, not the SoftAP one. esp_read_mac(ESP_MAC_WIFI_SOFTAP)
     * returns base+1 on this target (mac_addr.c:366-387 derives it as memcpy(base)
     * then mac[5] += 1, live because CONFIG_ESP_MAC_ADDR_UNIVERSE_WIFI_AP=y), and
     * both of the hub's join keys are BASE: the USB serial-number descriptor
     * (esprom/usbclass.go:22-25) and the flasher's eFuse read
     * (esprom/commands.go:222-231, ROM targets/esp32s3.py). Reporting
     * SOFTAP here would miss every cable/LAN correlation by one in the last
     * octet, and would look entirely healthy on a bench with no radio. Lowercase
     * hex with no separators, so the wire form is stable and the hub only has to
     * canonicalize case. Empty on the impossible read failure, which the hub
     * treats as "unidentified" rather than matching every other empty MAC. */
    uint8_t base_mac[6] = { 0 };
    char mac_str[13] = { 0 };
    if (esp_read_mac(base_mac, ESP_MAC_BASE) == ESP_OK) {
        snprintf(mac_str, sizeof(mac_str), "%02x%02x%02x%02x%02x%02x",
                 base_mac[0], base_mac[1], base_mac[2],
                 base_mac[3], base_mac[4], base_mac[5]);
    }

    /* app-platform-plan §65.4: the plain read is the hub's, and only what the hub reads.
     * Every byte sent is copied into internal-RAM TCP segments until it is acked, and
     * the full body (3.1 KB with seven apps) was mostly bench counters nobody on the
     * hub decodes (orbnet.Status, the page's fw/state/rssi/name/mac). The bench asks
     * for the full body with ?full=1; every field below is in both, in this order. */
    bool full = false;
    {
        char q[32], v[4];
        full = httpd_req_get_url_query_str(req, q, sizeof q) == ESP_OK &&
               httpd_query_key_value(q, "full", v, sizeof v) == ESP_OK && v[0] == '1';
    }
    /* i8 bench F22: a setup boot answers the plain frame only. The full frame reads the
     * dial, the theme bank, the scheduler and the card's subsystems, none of which a setup
     * boot starts, and its door is open to anyone on the hotspot: one of those reads
     * (orb_bg_canvas_state through a NULL theme) panicked the orb on every ?full=1. The
     * plain frame carries everything setup needs, the erase card's word included. */
    if (s_setup_boot) full = false;
    /* §10: this orb is a gated orb from here on — auth:1 says every door has a
     * guard, and boot lets a caller with a warm signature know which boot the
     * guard is on before it hears stale_boot. */
    char boot32[33];
    gate_boot_hex(boot32);
    if (!full) {
        const int sn = snprintf(json, sizeof(json),
            /* host: the .local name mDNS answers to ("" while the responder is down or
             * built out), so the setup page can show it beside the new ip after a join. */
            "{\"state\":\"%s\",\"ip\":\"%s\",\"host\":\"%s\",\"mac\":\"%s\",\"rssi\":%d,\"ssid\":\"%s\",\"fw\":\"%s\","
            "\"idf\":\"%s\",\"art_ready\":%s,\"art_bytes\":%u,\"slot\":\"%s\",\"img\":\"%s\","
            "\"synced\":%s,\"epoch\":%lld,\"tz\":\"%s\",\"tz_offset\":%d,\"name\":\"%s\","
            "\"ap\":%s,\"assoc_fails\":%u,\"wifi_reason\":%u,\"wifi_reason_name\":\"%s\","
            "\"rst\":%d,\"rst_name\":\"%s\",\"auth\":1,\"keys\":%s,\"boot\":\"%s\","
            /* i8 bench F24: a question card on the glass. Every door that changes what the
             * orb runs answers 409 confirm_busy while it is up (F18), and a client that reads
             * this first never starts a megabyte upload the orb would have to drain. */
            "\"question\":%s,"
            /* i8 bench F23: the setup page polls this plain frame for the erase card's
             * word; it lived only in the full frame, so the page never saw an answer. */
            "\"sd\":{\"wipe\":\"%s\",\"wipe_card\":\"%s\"},"
            /* K1-4: what this boot enforces. The hub reads it; nothing on the LAN
             * can write it — orb_sigstore_set_devmode has one caller, the knob's
             * DEVELOPER row (docs/specs/k1-4-dev-mode.md). */
            "\"dev_mode\":%s}",
            s_sta_up      ? "connected"    :
            s_joining     ? "joining"      :
            s_provisioning ? "provisioning" : "down",
            s_ip, orb_mdns_hostname(), mac_str, rssi, ssid_js, app->version, app->idf_ver,
            art_bank_ready() ? "true" : "false", (unsigned)art_bank_bytes(),
            (slot ? slot->label : "?"), img_str,
            s_time_synced ? "true" : "false", (long long)now,
            s_tz[0] ? s_tz : "UTC", tz_offset_min(now), s_name,
            s_ap_up ? "true" : "false", (unsigned)s_assoc_fails,
            (unsigned)s_last_reason, rname, rst, rst_nm, ORB_AUTH_KEYS_JSON, boot32,
            orb_confirm_would_busy() ? "true" : "false",
            orb_sdw_result(), orb_sdw_card_word_now(),
            orb_sigstore_devmode() ? "true" : "false");
        if (sn < 0 || (size_t)sn >= sizeof(json)) {
            httpd_resp_set_status(req, "500 Internal Server Error");
            return httpd_resp_sendstr(req, "{\"error\":\"status too large\",\"code\":\"status_too_large\"}");
        }
        httpd_resp_set_type(req, "application/json");
        httpd_resp_set_hdr(req, "Cache-Control", "no-store");
        return httpd_resp_send(req, json, sn);
    }

#if CONFIG_ORB_IDLE_DIM_ENABLE
    /* Read once, before the format string, so the two booleans and the countdown
     * describe the same instant rather than three races across the task that owns
     * them. on/timeout_s come from the runtime settings the DISPLAY menu writes:
     * reporting the Kconfig values here instead would make a switched-off dial
     * claim it was armed, which is the same lie the block exists to prevent --
     * a build's and an owner's actual values must be readable from the LAN, not
     * inferred from a boot log the next flash destroys. */
    const bool     idle_on        = idle_dim_enabled();
    const char    *idle_dark      = idle_dim_dimmed() ? "true" : "false";
    const unsigned idle_since_s   = (unsigned)(idle_dim_ms_since_touch() / 1000u);
    /* The EFFECTIVE timeout, via the getter: the DISPLAY menu can change it at
     * runtime and the number here must be what the dial is actually counting
     * against, not what Kconfig once said. */
    const unsigned idle_timeout_s = (unsigned)idle_dim_timeout_s();
    const unsigned idle_dim_pct   = (unsigned)idle_dim_dim_level();
#else
    /* ORB_IDLE_DIM_TIMEOUT_S and _PCT do not exist in this build — they are
     * depends-on children of the option that is off — so the only honest values
     * here are "not on" and zeroes. */
    const bool     idle_on        = false;
    const char    *idle_dark      = "false";
    const unsigned idle_since_s   = 0;
    const unsigned idle_timeout_s = 0;
    const unsigned idle_dim_pct   = 0;
#endif
    const unsigned idle_lit_pct   = (unsigned)idle_dim_user_level();
    const unsigned idle_wakes     = (unsigned)idle_dim_motion_wakes();
    const int      idle_worst_mg  = idle_dim_worst_mg();
    const int      idle_worst_dk  = idle_dim_worst_dark_mg();

    /* P3 pass line (plan §8): the broker's ledger, published. Per app: the
     * owner's grants, what it has asked for without holding, its call and
     * denial counts, its D16 beat in force, the bytes of its config quota,
     * and the C2 fault count with the failed flag. The denial count is what
     * makes "no code path lets an app call below its grant" checkable from
     * the LAN — a broker nobody can audit is a broker nobody has to trust.
     * Rows, not walkable entries: the ledger is exactly about the failed
     * and failed apps the carousel hides. */
    /* D35 grew the shipped ledger past the old 1024 B static's six-row reach
     * (the seeded pair names caps and slugs longer than the compiled trio
     * did), and this file's own memory note rules out growing an internal
     * static: one PSRAM block, sized for the whole span, allocated once. A
     * failed allocation answers the honest error array, never a truncated
     * body — the same reject-not-clip rule the fixed static carried. */
    static char *apps_json;                  /* PSRAM; httpd handlers run serially */
    enum { APPS_JSON_BYTES = 2048 };
    static bool apps_json_bad;
    if (!apps_json && !apps_json_bad) {
        apps_json = heap_caps_malloc(APPS_JSON_BYTES, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
        if (!apps_json) apps_json_bad = true;
    }
    {
        int off = apps_json ? snprintf(apps_json, APPS_JSON_BYTES, "[") : -1;
        if (off < 0 || (size_t)off >= APPS_JSON_BYTES) off = -1;
        for (size_t i = 0; off >= 0 && i < orb_app_rows(); i++) {
            const orb_app_t *a = orb_app_row(i);
            if (!a) continue;           /* P4a: the span is positional — a free card
                                         * slot answers NULL and the next slot is a
                                         * different app, not the end of the list */
            char grants[80];
            int goff = 0;
            grants[0] = '\0';
            char declared[80];
            int doff = 0;
            declared[0] = '\0';
            static const orb_cap_t OC[] = { CAP_POWER, CAP_NET, CAP_SD_READ,
                                            CAP_THEMES, CAP_SOUND, CAP_LOCATION, CAP_RING, CAP_PRESS,
                                            CAP_PHOTOS };
            _Static_assert(sizeof OC / sizeof OC[0] == CAP_N - CAP_POWER,
                           "the ledger names every owner cap");
            const uint32_t gm = orb_svc_grants(a);
            const uint32_t dm = orb_svc_declared(a);
            for (unsigned c = 0; c < sizeof OC / sizeof OC[0]; c++) {
                if (!(gm & (1u << OC[c]))) continue;
                const int gw = snprintf(grants + goff, sizeof grants - (size_t)goff,
                                        "%s\"%s\"", goff ? "," : "",
                                        orb_svc_cap_name(OC[c]));
                if (gw < 0 || (size_t)gw >= sizeof grants - (size_t)goff) break;
                goff += gw;
            }
            /* The second list is what D19 makes the ledger for: grants alone
             * cannot tell "the app never asked" from "the owner revoked it",
             * and the difference is the whole answer to "what can this thing
             * do on my network". declared is the install-time consent. */
            for (unsigned c = 0; c < sizeof OC / sizeof OC[0]; c++) {
                if (!(dm & (1u << OC[c]))) continue;
                const int dw = snprintf(declared + doff, sizeof declared - (size_t)doff,
                                        "%s\"%s\"", doff ? "," : "",
                                        orb_svc_cap_name(OC[c]));
                if (dw < 0 || (size_t)dw >= sizeof declared - (size_t)doff) break;
                doff += dw;
            }
            const int w = snprintf(apps_json + off, APPS_JSON_BYTES - (size_t)off,
                "%s{\"slug\":\"%s\",\"grants\":[%s],\"declared\":[%s],\"calls\":%u,"
                "\"denials\":%u,\"denied_mask\":%u,\"beat_ms\":%u,\"cfg_used\":%u,"
                "\"faults\":%u,\"layers\":[%d,%u],\"failed\":%s,\"status\":\"%s\","
                "\"reason\":\"%s\",\"psram\":{\"kept\":%u,\"maps\":%u,\"photos\":%u}}",
                i ? "," : "", a->slug, grants, declared,
                (unsigned)orb_svc_calls(a),
                (unsigned)orb_svc_denials(a), (unsigned)orb_svc_denied_mask(a),
                (unsigned)orb_svc_beat_ms(a),
                (unsigned)orb_svc_cfg_used(a), (unsigned)orb_svc_fault_count(a),
                orb_svc_layers_live(a), (unsigned)orb_svc_layers_refused(a),
                orb_app_failed_live(a) ? "true" : "false", orb_svc_last_status(a),
                orb_svc_fault_reason(a),
                /* radar-plan §6.21: what the app holds in PSRAM through the OS (its own
                 * module and canvases are its slot's). The photos field is gal2-4's: the
                 * plane pair the viewer holds, charged while held — including an orphan the
                 * worker may still be writing, which is the honest number until it lands.
                 * Chrome rows (flash_slot < 0) answer 0, like kept and maps. */
                (unsigned)(a->flash_slot >= 0 ? orb_blob_used(a->flash_slot) : 0),
                (unsigned)(a->flash_slot >= 0 ? orb_map_app_bytes(a->flash_slot) : 0),
                (unsigned)(a->flash_slot >= 0 ? orb_photos_app_bytes(a->flash_slot) : 0));
            if (w < 0 || (size_t)w >= APPS_JSON_BYTES - (size_t)off) break;
            off += w;
        }
        if (off >= 0 && (size_t)off + 1 < APPS_JSON_BYTES)
            snprintf(apps_json + off, APPS_JSON_BYTES - (size_t)off, "]");
        else if (apps_json)
            snprintf(apps_json, APPS_JSON_BYTES, "[{\"error\":\"ledger too large\"}]");
        /* apps_json NULL (no PSRAM) leaves the "[{"error":"out of memory"}]" the
         * caller already sends for a refused frame buffer — same answer, honest. */
    }


    uint32_t lvm_total, lvm_free, lvm_biggest, lvm_peak;
    display_lv_mem(&lvm_total, &lvm_free, &lvm_biggest, &lvm_peak);
    multi_heap_info_t ps_info;
    heap_caps_get_info(&ps_info, MALLOC_CAP_SPIRAM);
    orb_glass_info_t gl;
    orb_glass_info(&gl);
    /* The internal pool's low water since boot, and the DMA-capable part's own: free now
     * says nothing about the moment that nearly failed, and a boot or a night is judged
     * by its worst instant (owner, 2026-11-09). free_blocks counts the pieces. */
    multi_heap_info_t in_info, dma_info;
    heap_caps_get_info(&in_info, MALLOC_CAP_INTERNAL);
    heap_caps_get_info(&dma_info, MALLOC_CAP_INTERNAL | MALLOC_CAP_DMA);
    uint32_t sd_dma_free, sd_dma_min, sd_dma_falls;   /* the card's own DMA arena */
    orb_sd_dma_stats(&sd_dma_free, &sd_dma_min, &sd_dma_falls);
    /* BF10 §10 fix 6: the minute-watch's flag, on the same object as the numbers
     * it watches — true when the internal largest block has been under 8 KB for
     * three samples, the shape every BF10 failure started from. */
    bool heap_low = false;
    orb_panic_heap_low(&heap_low, NULL);
    /* The OS ring's state, read live so the ledger names its owner and says whether it
     * is actually on the glass this instant (ring-design §8). /fb reads the mirror and so
     * still cannot see it — the ring, like the copy arc, is stamped only into the tiles. */
    orb_ring_status_t rstat;
    orb_ring_status(&rstat);
    int cv_state = 0;
    uint32_t cv_fails = 0, cv_rec = 0;
    orb_bg_canvas_state(&cv_state, &cv_fails, &cv_rec);
    /* SV 2a: the wake channel's counters, the same numbers as its minute line on the serial log */
    EXT_RAM_BSS_ATTR static char wake_json[448];
    {
        orb_reach_stats_t ws;
        orb_reach_stats(&ws);
        const int wn = orb_reach_core_json(wake_json, sizeof wake_json - 1, &ws);
        if (wn > 0) { wake_json[wn] = ','; wake_json[wn + 1] = '\0'; }
        else wake_json[0] = '\0';
    }
    uint32_t pace_asks = 0, pace_runs = 0, pace_floor = 0;
    orb_sched_pace(&pace_asks, &pace_runs, &pace_floor);
    const int n = snprintf(json, sizeof(json),
        "{\"state\":\"%s\",\"ip\":\"%s\",\"host\":\"%s\",\"mac\":\"%s\",\"rssi\":%d,\"ssid\":\"%s\",\"fw\":\"%s\",\"idf\":\"%s\","
        "\"heap_internal\":%u,\"heap_internal_largest\":%u,\"heap_psram\":%u,"
        /* F4: seconds since power-on, so a hub can tell a young boot from an old one
         * without reading a boot log. */
        "\"uptime_s\":%llu,"
        "\"internal\":{\"min_free\":%u,\"free_blocks\":%u,\"dma_free\":%u,"
        "\"dma_largest\":%u,\"dma_min_free\":%u,"
        /* F4: mbedTLS allocations the PSRAM scope is holding right now, clamped at 0:
         * the number the hub needs when a signature check fails and the heap lines
         * look fine — nonzero here says the working set is on internal after all. */
        "\"tls_live\":%d,\"heap_low\":%s},"
        /* radar-plan §6.21: free is not enough. A big ask needs one block, and PSRAM
         * cut into pieces refuses it with plenty free (Gold, 2026-11-08: 919 KB free,
         * a 312 KB map refused) */
        "\"psram\":{\"largest\":%u,\"free_blocks\":%u,\"used_blocks\":%u,\"min_free\":%u},"
        /* §6.21: the glass buffers' own region; fallbacks counts asks it could not meet */
        "\"glass\":{\"size\":%u,\"free\":%u,\"largest\":%u,\"fallbacks\":%u,\"tiles\":%d,\"ahead\":%u,\"yields\":%u},"
        /* §64.1: the OS ring any app may set. The status gains a "ring" object, in the
         * shape "ring":{"owner":"slug","fraction":N,"effect":"steady|flash|breathe",
         * "on_glass":bool}: owner names the latest caller (null when none), fraction is
         * its latest fraction, effect the record's, and on_glass true only when a record
         * is owned, its effect is on this instant, and the tiled path is live (the
         * untiled fallback funds no rim). /fb reads the mirror and so cannot see it. */
        "\"ring\":{\"owner\":\"%s\",\"fraction\":%d,\"effect\":\"%s\",\"on_glass\":%s,"
        "\"alpha\":%d,\"sent\":%d,\"grid_ms\":%d,\"batch_us\":%d,\"batches\":%u},"
        /* The dial's gear canvas (the delta bank's working memory, on the glass heap): "held",
         * "missing" (the keyframe is shown and a retry runs every 2 s while on the glass) or
         * "none" for a dial that wants none; refusals since boot and retries that recovered. */
        "\"canvas\":{\"state\":\"%s\",\"fails\":%u,\"recovered\":%u},"
        /* §43: the deepest the wasm apps' shared native stack has run, in bytes of
         * its ORB_WASM_NATIVE_STACK. The interpreter's depth is measured, not assumed. */
        "\"wasm_stack_peak\":%u,"
        /* Deadlines the wasm time budget forgave because a large transfer shared the
         * call (orb_io_window.h), since power-on — it survives a theme store's reboot. */
        "\"wasm_slips\":%u,"
        /* The LVGL pool every page is built from, wasm apps' included: a widget the
         * pool cannot hold is silently absent, so the peak is the number to watch. */
        "\"lv_mem\":{\"total\":%u,\"free\":%u,\"biggest\":%u,\"peak\":%u},"
#if CONFIG_ORB_USB_MTP || CONFIG_ORB_USB_MSC
        /* Either share window has no console, so this is the only place an owner
         * can ask what the mode is doing. reason is the field that matters: without
         * it an orb that failed to start serving and an orb waiting for a host
         * answer the same question with the same silence. Under MSC, mounted:false
         * beside host_up:true is the expected reading rather than a fault — the
         * host has the card and the dial deliberately does not. */
        "\"usb\":{\"state\":\"%s\",\"host_up\":%s,\"reason\":\"%s\"},"
#endif
        /* The card, stated every boot rather than only while the share is up. D38
         * §13.3 specified this field and the migration shipped without it, and the
         * gap cost the diagnosis directly: MTP answers with paths under /sd, so
         * "no folders appeared" has two opposite causes — the card never mounted,
         * or a host that never asked — that a status line without this cannot tell
         * apart. mounted is the answer to "is there anything to serve", and share
         * is the answer to "why will a rescan refuse right now". Both are cache
         * reads (orb_sd.c:255, :290), so the few-Hz poll costs no flash traffic. */
        "\"sd\":{\"mounted\":%s,\"share\":%s,\"card\":\"%s\",\"why\":\"%s\",\"tried\":\"%s\","
        "\"dma_free\":%u,\"dma_min\":%u,\"dma_falls\":%u,\"wipe\":\"%s\",\"wipe_card\":\"%s\"},"
        "\"art_ready\":%s,\"art_bytes\":%u,\"art_pages\":%u,\"art_banks\":%u,\"art_refusals\":%u,\"slot\":\"%s\",\"img\":\"%s\","
        "\"synced\":%s,\"epoch\":%lld,\"tz\":\"%s\",\"tz_offset\":%d,\"name\":\"%s\",\"ap\":%s,"
        "\"assoc_fails\":%u,\"wifi_reason\":%u,\"wifi_reason_name\":\"%s\","
        /* What the encoder actually did, not what the driver chose to believe. raw is
         * the quadrature count and det the stream the UI sees, so the pair separates
         * "edges are not arriving" from "the rule is not believing them". spd10 is the
         * measured raw cost of one detent in TENTHS, which is how KNOB_STEPS_PER_DETENT
         * gets set from this unit rather than from a datasheet for a family of them:
         * 40 is a healthy KY-040, 20 means the click emits two and the constant has
         * been asking for two clicks per step. valley/ab are the 2-bit quadrature
         * states, and vhits/shits split the detents by how they were recognised — a
         * dial that is mostly shits is losing edges between the pin and the ISR, which
         * is a wiring or latency fault and no amount of retuning the rule would fix. */
        "\"knob\":{\"raw\":%ld,\"det\":%ld,\"spd10\":%ld,\"span\":%ld,"
        "\"valley\":%ld,\"ab\":%ld,\"vhits\":%ld,\"shits\":%ld,\"push\":%lu,\"rej\":%lu},"
        /* The idle dim, in the same shape as the feature's own two questions.
         *
         * since_s counts up to timeout_s and then dimmed goes true, which is the
         * only way to tell "armed and waiting" from "never compiled in" or
         * "something keeps resetting the clock" without a serial cable and a
         * stopwatch — and timeout_s is the compiled-in Kconfig value, so the
         * number a build actually carries is readable from the LAN instead of
         * being inferred from a boot log that a reflash already scrolled away.
         *
         * wakes counts the dims the accelerometer ended, and worst_mg is
         * the widest deviation it has ever measured against the learned rest
         * vector. Settle ORB_IDLE_MOTION_MG from those two: a still orb that
         * reports a worst_mg in the hundreds has a threshold below the desk's own
         * vibration, and one that reports tens but never wakes for a hand lift has
         * it too high. Neither is visible from behaviour alone, and \"is the IMU
         * too sensitive\" cannot be answered at all without them. */
        /* Off is not the same claim as "armed and idle", so it is said with its
         * own flag and the numbers the disabled build cannot know are pinned to
         * zero below, rather than being printed as if they were measurements.
         *
         * writes_failed is the count of brightness writes the panel has refused.
         * A wake that needed a second try is invisible from the glass — the dial
         * simply comes back a tick late, which is what a dial that never comes
         * back looks like until it does — so the retry says so here. Non-zero with
         * dimmed stuck true is the whole diagnosis of "it will not wake". */
        "\"idle\":{\"on\":%s,\"dimmed\":%s,\"since_s\":%u,\"timeout_s\":%u,"
        "\"lit_pct\":%u,\"dim_pct\":%u,\"wakes\":%u,\"worst_mg\":%d,"
        "\"worst_dark_mg\":%d,\"stamps\":%u,\"writes_failed\":%u,"
        "\"moves\":%u,\"glass\":\"%s\"},"
        "\"rst\":%d,\"rst_name\":\"%s\",\"dev_mode\":%s,%s%s"
        /* v1.9.8: the dial's pace (orb_sched_pace): what the theme asks, what the glass runs */
        "\"pace\":{\"asks\":%lu,\"runs\":%lu,\"floor\":%lu},"
        /* SV 2a: the wake channel's bench counters (orb_reach_core_json, ~360 B at most) */
        "%s"
        "\"auth\":1,\"keys\":%s,\"boot\":\"%s\",\"apps\":%s}",
        s_sta_up      ? "connected"    :
        s_joining     ? "joining"      :
        s_provisioning ? "provisioning" : "down",
        s_ip, orb_mdns_hostname(), mac_str, rssi, ssid_js, app->version, app->idf_ver,
        (unsigned)heap_caps_get_free_size(MALLOC_CAP_INTERNAL),
        (unsigned)heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL),
        (unsigned)heap_caps_get_free_size(MALLOC_CAP_SPIRAM),
        (unsigned long long)(esp_timer_get_time() / 1000000LL),
        (unsigned)in_info.minimum_free_bytes, (unsigned)in_info.free_blocks,
        (unsigned)dma_info.total_free_bytes, (unsigned)dma_info.largest_free_block,
        (unsigned)dma_info.minimum_free_bytes,
        (int)(orb_tls_mem_internal_live() < 0 ? 0 : orb_tls_mem_internal_live()),
        heap_low ? "true" : "false",
        (unsigned)ps_info.largest_free_block, (unsigned)ps_info.free_blocks,
        (unsigned)ps_info.allocated_blocks, (unsigned)ps_info.minimum_free_bytes,
        (unsigned)gl.size, (unsigned)gl.free, (unsigned)gl.largest, (unsigned)gl.fallbacks,
        display_tiles(), (unsigned)gfx_ahead_glass_bytes(), (unsigned)gfx_ahead_yields(),
        rstat.owner ? rstat.owner : "null", rstat.fraction, rstat.effect,
        rstat.on_glass ? "true" : "false",
        rstat.alpha, rstat.sent, rstat.grid_ms, rstat.batch_us, (unsigned)rstat.batches,
        cv_state > 0 ? "held" : cv_state < 0 ? "missing" : "none", (unsigned)cv_fails, (unsigned)cv_rec,
        (unsigned)orb_wasm_stack_peak(),
        (unsigned)orb_wasm_budget_slips(),
        (unsigned)lvm_total, (unsigned)lvm_free, (unsigned)lvm_biggest, (unsigned)lvm_peak,
#if CONFIG_ORB_USB_MSC
        orb_usb_msc_state(), orb_usb_msc_host_up() ? "true" : "false", orb_usb_msc_reason(),
#elif CONFIG_ORB_USB_MTP
        orb_usb_mtp_state(), orb_usb_mtp_host_up() ? "true" : "false", orb_usb_mtp_reason(),
#endif
        orb_sd_mounted() ? "true" : "false", orb_sd_share_held() ? "true" : "false",
        orb_sd_card_id(), orb_sd_why(), orb_sd_tried(),
        (unsigned)sd_dma_free, (unsigned)sd_dma_min, (unsigned)sd_dma_falls,
        orb_sdw_result(),   /* sdw-design §3.1: how this boot's card erase ended, "" none */
        orb_sdw_card_word_now(),   /* §4.1: the setup screen's erase card, for the page */
        art_bank_ready() ? "true" : "false", (unsigned)art_bank_bytes(),
        (unsigned)art_bank_mmu_pages(), (unsigned)orb_art_resident_count(),
        (unsigned)orb_art_refusals(),
        (slot ? slot->label : "?"), img_str,
        s_time_synced ? "true" : "false", (long long)now,
        s_tz[0] ? s_tz : "UTC", tz_offset_min(now),
        /* Unescaped, and safe for exactly the reason s_tz is: name_reject_reason
         * ran over this string before net_name_set() let it into flash, so it
         * holds no quote and no backslash, and net_name_load() re-checks anything
         * read back out of NVS at boot. An unnamed orb reports the empty string
         * rather than a placeholder, so a card can tell "the owner has not named
         * this" from "the device could not say" — which is the distinction that
         * makes the hub's cache rule below implementable at all. Costs 10 B of
         * key plus up to 32 B of value at the widest name either surface allows. */
        s_name,
        /* The AP's real state, from the driver's own events. Without this the
         * whole lifecycle added here is invisible from the LAN — you could not
         * tell a closed AP from a firmware that never closes it, which is
         * exactly the question that motivated this change. assoc_fails rides
         * along because "how long until the rescue AP" is the next question. */
        s_ap_up ? "true" : "false", (unsigned)s_assoc_fails,
        (unsigned)s_last_reason, rname,
        (long)knob_raw_position(), (long)knob_detent_count(),
        (long)knob_raw_steps_per_detent(), (long)knob_raw_span_max(),
        (long)knob_valley(), (long)knob_ab(),
        (long)knob_valley_hits(), (long)knob_settle_hits(), (unsigned long)knob_push_turns(),
        (unsigned long)knob_press_rejected(),
        idle_on ? "true" : "false", idle_dark, idle_since_s, idle_timeout_s,
        idle_lit_pct, idle_dim_pct, idle_wakes, idle_worst_mg, idle_worst_dk,
        (unsigned)idle_dim_activity_count(),
        (unsigned)idle_dim_level_write_fail_count(),
        (unsigned)idle_dim_moves(),                   /* §68: pick-ups under the idle app */
        (orb_app_current() && orb_app_current()->slug) ? orb_app_current()->slug : "",
        rst, rst_nm, orb_sigstore_devmode() ? "true" : "false", panic_json ? panic_json : "",
        photo_json ? photo_json : "",
        (unsigned long)pace_asks, (unsigned long)pace_runs, (unsigned long)pace_floor,
        wake_json,
        ORB_AUTH_KEYS_JSON, boot32,              /* v1.9.8: the API-key switch */
        apps_json ? apps_json : "[{\"error\":\"ledger unavailable\"}]");

    if (n < 0 || (size_t)n >= sizeof(json)) {
        /* A silently truncated body is worse than an error: the page would fail
         * to parse it and render nothing. */
        ESP_LOGE(TAG, "status body overflow (%d B)", n);
        httpd_resp_set_status(req, "500 Internal Server Error");
        return httpd_resp_sendstr(req, "{\"error\":\"status too large\",\"code\":\"status_too_large\"}");
    }
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    return httpd_resp_sendstr(req, json);
}

/* GET /api/v1/config — the zone table is SERVED, not hardcoded in the page: the
 * clock page renders entirely from this reply, which is the only way its list of
 * cities stays in step with the firmware that owns the rules. The reply carries
 * every column a client could want — `label` is what a person reads, `iana` is
 * what a phone's own zone string is matched against, and `posix` (the resolved
 * rule in effect) stays for tooling and for telling a table entry from a
 * hand-set rule; the clock page shows it to nobody. */
static esp_err_t h_config_get(httpd_req_t *req)
{
    /* static, not stack (same reasoning as s_scan_json): 62 rows of
     * name+posix+label (+iana where it differs from the key) is ~5.2 kB, and
     * the echo tail can carry two 64-char strings — the exact worst case is
     * recomputed from the table by tools/host_tz_test.py on every run and
     * asserted against this cap. On httpd's CONFIG_HTTPD_TASK_STACK_SIZE
     * stack that is a real overflow risk; handlers run serially, so one
     * instance is safe. PSRAM for the same reason as h_theme_list's: CPU-only,
     * and internal RAM is the scarce thing (flight-tracker-design §4). */
    EXT_RAM_BSS_ATTR static char json[6144];

    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");

    char posix[NET_TZ_MAX + 1];
    tz_resolve(s_tz, posix, sizeof(posix));

    int off = snprintf(json, sizeof(json), "{\"zones\":[");
    if (off < 0 || (size_t)off >= sizeof(json)) goto fail;
    for (int i = 0; i < NET_TZ_N; i++) {
        /* Commit only if the entry fits: snprintf's return is the would-be
         * length, and half an entry left in the buffer would make the whole body
         * unparseable (the exact failure h_wifi_scan documents). */
        /* iana is emitted only where it differs from name: the canonical
         * spelling IS the key for most rows, and at 62 rows the table's body
         * is dominated by that repetition. Clients already fall back
         * (z.iana || z.name). */
        const int w = snprintf(json + off, sizeof(json) - (size_t)off,
                               "%s{\"name\":\"%s\",\"posix\":\"%s\",%s%s%s"
                               "\"label\":\"%s\"}",
                               i ? "," : "", s_tz_tbl[i].name, s_tz_tbl[i].posix,
                               strcmp(s_tz_tbl[i].iana, s_tz_tbl[i].name) == 0 ? "" : "\"iana\":\"",
                               strcmp(s_tz_tbl[i].iana, s_tz_tbl[i].name) == 0 ? "" : s_tz_tbl[i].iana,
                               strcmp(s_tz_tbl[i].iana, s_tz_tbl[i].name) == 0 ? "" : "\",",
                               s_tz_tbl[i].label);
        if (w < 0 || (size_t)w >= sizeof(json) - (size_t)off) goto fail;
        off += w;
    }
    const int t = snprintf(json + off, sizeof(json) - (size_t)off,
                           "],\"tz\":\"%s\",\"posix\":\"%s\",\"tz_offset\":%d}",
                           s_tz[0] ? s_tz : "UTC", posix, tz_offset_min(time(NULL)));
    if (t < 0 || (size_t)t >= sizeof(json) - (size_t)off) goto fail;
    return httpd_resp_sendstr(req, json);

fail:
    /* A truncated body is indistinguishable from a crash to the caller, and an
     * empty picker looks like "no zones configured". Say which it is. */
    ESP_LOGE(TAG, "config body overflow (%d B)", off);
    httpd_resp_set_status(req, "500 Internal Server Error");
    return httpd_resp_sendstr(req, "{\"error\":\"config too large\"}");
}

/* ── K2 gate core (docs/specs/k2-design.md §4, §8, §9) ── the state, the store,
 * and h_gate.  Nothing here decides anything: orb_auth_check answers, this
 * relays.  What it does own is the body digest — §4: every byte read after a
 * passed check must hash to what the signature committed to, or the read fails
 * and the handler's existing error path answers instead of its write. */

/* The paired list plus the running pairing, in PSRAM (the core is under 8 KB,
 * mostly the nonce ring; k2-3's contract is one static here).  s_auth_mu is
 * recursive because the recv wrapper locks around feed while a caller that
 * already holds it — h_gate across the check, the glass across the pairing card,
 * the route handlers across the core's body verbs — keeps holding it. */
EXT_RAM_BSS_ATTR static orb_auth_t s_auth;
static SemaphoreHandle_t s_auth_mu;

/* The request currently inside h_gate: the digest context the core's verdict
 * armed, plus the two verdict facts a handler cannot re-derive — which caller
 * passed (its index, for the routes that answer about the list) and the nonce it
 * signed with (`/api/v1/keys` echoes that header per §5). One request at a time
 * is the honest posture here: the httpd runs one task, and every body buffer in
 * this file is a shared static already, uploads excepted. */
EXT_RAM_BSS_ATTR static orb_auth_body_t s_gate_body;   /* reset per request; armed = digest live;
                                                 * PSRAM (F2): fed by httpd_req_recv, read by the CPU */
static int  s_gate_idx = -1;                      /* verdict's caller index, -1 = none */
EXT_RAM_BSS_ATTR static char s_gate_nonce[80];    /* X-Orb-Nonce, as sent (keys echoes it); PSRAM (F2) */
/* page-auth-design §3.1/§3.4: the request's peer, for the open route, and the admitted page
 * session's slug and token, for orb_page_set_pass. PSRAM, one request at a time like the rest. */
EXT_RAM_BSS_ATTR static uint8_t s_gate_peer[16];
EXT_RAM_BSS_ATTR static bool s_gate_peer_ok;
EXT_RAM_BSS_ATTR static char s_gate_pslug[ORB_AUTH_PAGE_SLUG_MAX];
EXT_RAM_BSS_ATTR static char s_gate_ptok[33];
/* Bench integration-9b F27: the one upload whose body the bulk worker reads while httpd serves
 * the rest (bulk_handoff, by the upload doors), and that request's own digest. h_gate resets
 * s_gate_body for every request it sees, so a body read on the worker cannot share it: the
 * handoff moves the context here and orb_gate_recv picks it by the request. PSRAM, as above. */
EXT_RAM_BSS_ATTR static httpd_req_t *s_bulk_req;
EXT_RAM_BSS_ATTR static orb_auth_body_t s_bulk_body;

#define NET_GATE_AP_IP "192.168.4.1"               /* the SoftAP's fixed address, §4's host check */

static void net_auth_rng(uint8_t *out, size_t n) { esp_fill_random(out, n); }

/* §10: the boot id is public in status by design — it is what an honest clock
 * re-syncs its signatures against after an orb restart (§4's stale_boot). */
static void gate_boot_hex(char out[33])
{
    xSemaphoreTake(s_auth_mu, portMAX_DELAY);
    orb_auth_boot_hex(&s_auth, out);
    xSemaphoreGive(s_auth_mu);
}

/* The list is written the moment it changes; a caller's last_use rides along at
 * most once an hour (§2) — which is why the dirty question needs the clock, and
 * why it is asked once per authenticated request rather than per decision. */
static void gate_store_save_locked(void)
{
    uint8_t blob[ORB_AUTH_BLOB_MAX];
    const size_t n = orb_auth_blob_write(&s_auth, blob, sizeof blob);
    nvs_handle_t h;
    if (n == 0) return;                            /* the core says nothing changed */
    if (nvs_open_from_partition(NET_NVS_PARTITION, "orb.pair", NVS_READWRITE, &h) != ESP_OK)
        return;                                    /* store gone: RAM stays authoritative */
    if (nvs_set_blob(h, "callers", blob, n) == ESP_OK) nvs_commit(h);
    nvs_close(h);
    orb_auth_saved(&s_auth);
}

static void gate_store_dirty_locked(void)
{
    if (orb_auth_dirty(&s_auth, time(NULL))) gate_store_save_locked();
}

/* Factory reset: empty the RAM list under the lock.  Called before or during
 * the partition erase, so the dirty flag it sets never gets a write back —
 * the namespace it would land in is on its way to gone, and the next boot
 * loads nothing.  Safe before gate_auth_init: with no mutex there is no live
 * list, and a virgin orb has nothing to clear. */
static void gate_auth_clear_locked(void)
{
    if (s_auth_mu == NULL) return;
    xSemaphoreTake(s_auth_mu, portMAX_DELAY);
    orb_auth_clear(&s_auth);
    xSemaphoreGive(s_auth_mu);
}

/* §2's rule that a bad blob loads as empty, never as half. */
static void gate_store_load_locked(void)
{
    nvs_handle_t h;
    uint8_t blob[ORB_AUTH_BLOB_MAX];
    size_t n = 0;
    if (nvs_open_from_partition(NET_NVS_PARTITION, "orb.pair", NVS_READONLY, &h) != ESP_OK)
        return;                                    /* first boot: nothing paired yet */
    if (nvs_get_blob(h, "callers", NULL, &n) == ESP_OK && n <= sizeof blob &&
        nvs_get_blob(h, "callers", blob, &n) == ESP_OK && orb_auth_blob_read(&s_auth, blob, n))
        goto done;
    ESP_LOGW(TAG, "auth: stored list unreadable; starting unpaired");
done:
    nvs_close(h);
}

/* ki-1: the guard K1's confirm ask runs before it may arm (orb_confirm_install_guard): is a
 * pairing or a reset card on the glass?  enter takes s_auth_mu and asks the core — the one
 * lock order, s_auth_mu then the confirm lock, is orb_confirm's ask side, which calls this
 * before it takes its own mutex; give is its own function because the ask must not hold
 * s_auth_mu through the knob wait.  s_auth_mu is the recursive mutex gate_auth_init just made. */
static bool net_confirm_guard_enter(void)
{
    xSemaphoreTake(s_auth_mu, portMAX_DELAY);
    return orb_auth_card_held(&s_auth, esp_timer_get_time() / 1000);
}

static void net_confirm_guard_leave(void)
{
    xSemaphoreGive(s_auth_mu);
}

/* §9: init the core, open its store, and tell the truth if either fails — the
 * caller leaves the httpd down on false, because an orb that cannot record its
 * decisions must not accept requests at all. */
static bool gate_auth_init(void)
{
    if (heap_caps_get_free_size(MALLOC_CAP_SPIRAM) == 0) return false;  /* s_auth lives there */
    s_auth_mu = xSemaphoreCreateRecursiveMutex();
    if (s_auth_mu == NULL) return false;
    orb_confirm_install_guard(net_confirm_guard_enter, net_confirm_guard_leave);  /* ki-1 */
    orb_auth_init(&s_auth, net_auth_rng);
    /* BF §12: the owner epoch before the list, then the list, then the purge — so a power cut
     * after an owner change committed and before its purge was written leaves the old owner's
     * callers refused from this boot's first request, and gone from the list again here. */
    const uint32_t epoch = orb_claim_owner_boot();
    xSemaphoreTake(s_auth_mu, portMAX_DELAY);
    s_auth.epoch = epoch;
    gate_store_load_locked();
    const int purged = orb_auth_purge_epoch(&s_auth);
    if (purged) gate_store_save_locked();
    xSemaphoreGive(s_auth_mu);
    if (purged)
        ESP_LOGW(TAG, "auth: %d caller(s) paired before the owner change are signed out", purged);
    return true;
}

/* BF §12, the claim module's two hooks inside an owner change (radio task). The epoch moves
 * under the gate's own lock, so a request is checked against the old epoch or the new one,
 * never a mixture; the purge writes the list at once. */
static void claim_owner_epoch(uint32_t epoch)
{
    if (s_auth_mu == NULL) return;
    xSemaphoreTake(s_auth_mu, portMAX_DELAY);
    s_auth.epoch = epoch;
    xSemaphoreGive(s_auth_mu);
}

static int claim_owner_purge(void)
{
    if (s_auth_mu == NULL) return 0;
    xSemaphoreTake(s_auth_mu, portMAX_DELAY);
    const int purged = orb_auth_purge_epoch(&s_auth);
    if (purged) gate_store_save_locked();
    xSemaphoreGive(s_auth_mu);
    ESP_LOGW(TAG, "auth: a new owner: %d caller(s) paired before are signed out", purged);
    return purged;
}

/* Copy the request into what the core decides on.  A header longer than its
 * buffer counts as absent: a caller that cannot be read is refused, never read
 * partially.  req->uri is the request-target exactly as sent, query included
 * (httpd_parse.c copies the whole line and records the query's offset into it,
 * so the signed string and the route lookup see the same bytes the wire carried). */
static bool gate_hdr(httpd_req_t *req, const char *name, char *buf, size_t cap)
{
    const int l = httpd_req_get_hdr_value_len(req, name);
    if (l <= 0 || (size_t)l >= cap) { buf[0] = '\0'; return false; }
    return httpd_req_get_hdr_value_str(req, name, buf, (size_t)l + 1) == ESP_OK;
}

static void gate_collect(httpd_req_t *req, orb_auth_req_t *rq)
{
    /* Bench F2 (i4-4): these header copies and the request-target are pure CPU
     * scratch — filled by httpd_req_get_hdr_value_str, read by the auth core —
     * so they live in PSRAM and cost the internal pool nothing.
     *
     * The guard belongs HERE, inside the function, not at file scope:
     * host_auth_names_test.py lifts this whole body verbatim into a host driver,
     * so the lift carries its own empty spelling of the macro. On the device the
     * definition above (esp_attr.h) is already there and #ifndef skips it. */
#ifndef EXT_RAM_BSS_ATTR
#define EXT_RAM_BSS_ATTR
#endif
    EXT_RAM_BSS_ATTR static char host[80], boot[40], tstamp[24], nonce[80], caller[41], auth[160], sha[80], sig[128];
    EXT_RAM_BSS_ATTR static char target[CONFIG_HTTPD_MAX_URI_LEN + 1];
    EXT_RAM_BSS_ATTR static char pagetok[40];   /* X-Orb-Page: 32 hex; longer reads as absent */

    memset(rq, 0, sizeof *rq);
    rq->method = req->method == HTTP_GET ? ORB_AUTH_M_GET :
                 req->method == HTTP_POST ? ORB_AUTH_M_POST : ORB_AUTH_M_OTHER;
    rq->method_str = req->method == HTTP_GET ? "GET" :
                     req->method == HTTP_POST ? "POST" : "OTHER";
    /* The request-target exactly as sent: httpd hands the path in req->uri and the
     * query in a separate index, and the core splits at '?' itself — the signed
     * string and the route lookup have to see the same bytes. */
    {
        size_t plen = strcspn(req->uri, "?");
        if (plen > sizeof target - 1) plen = sizeof target - 1;
        memcpy(target, req->uri, plen);
        target[plen] = '\0';
        const char *q = strchr(req->uri, '?');
        if (q) {
            size_t ql = strlen(q);
            if (plen + ql > sizeof target - 1) ql = sizeof target - 1 - plen;
            memcpy(target + plen, q, ql);
            target[plen + ql] = '\0';
        }
    }
    rq->target = target;
    host[0] = boot[0] = tstamp[0] = nonce[0] = caller[0] = auth[0] = sha[0] = sig[0] = '\0';
    rq->host  = gate_hdr(req, "Host", host, sizeof host) ? host : NULL;
    rq->boot  = gate_hdr(req, "X-Orb-Boot", boot, sizeof boot) ? boot : NULL;
    rq->time  = gate_hdr(req, "X-Orb-Time", tstamp, sizeof tstamp) ? tstamp : NULL;
    rq->nonce = gate_hdr(req, "X-Orb-Nonce", nonce, sizeof nonce) ? nonce : NULL;
    strlcpy(s_gate_nonce, nonce, sizeof s_gate_nonce);
    rq->caller = gate_hdr(req, "X-Orb-Caller", caller, sizeof caller) ? caller : NULL;
    rq->authorization = gate_hdr(req, "Authorization", auth, sizeof auth) ? auth : NULL;
    rq->body = gate_hdr(req, "X-Orb-Body", sha, sizeof sha) ? sha : NULL;
    rq->sig  = gate_hdr(req, "X-Orb-Sig", sig, sizeof sig) ? sig : NULL;
    pagetok[0] = '\0';
    rq->page_tok = gate_hdr(req, "X-Orb-Page", pagetok, sizeof pagetok) ? pagetok : NULL;
    rq->content_len = req->content_len > 0 ? (size_t)req->content_len : 0;
    rq->setup_boot = s_setup_boot;
    /* The addresses this orb actually serves on and the name mDNS advertises;
     * "" for whichever does not exist right now — orb_auth_host_ok never matches
     * an empty one, so a request cannot sneak in through an address the orb
     * does not have. */
    rq->sta_ip = s_ip;
    rq->ap_ip = s_ap_up ? NET_GATE_AP_IP : "";
    rq->mdns_host = orb_mdns_hostname();
    rq->port = CONFIG_ORB_NET_HTTPD_PORT;
    rq->now = time(NULL);
    rq->now_ms = esp_timer_get_time() / 1000;
}
/* page-auth-design §3.3: the socket's remote address, as the page sessions key it — IPv4 as
 * ::ffff:a.b.c.d, IPv6 as itself. peer_ok stays false when it cannot be read, and the core then
 * fails closed (no page request admitted, no page opened). */
static void gate_peer(httpd_req_t *req, orb_auth_req_t *rq)
{
    struct sockaddr_storage ss;
    socklen_t sl = sizeof ss;
    const int fd = httpd_req_to_sockfd(req);

    memset(rq->peer, 0, sizeof rq->peer);
    rq->peer_ok = false;
    memset(&ss, 0, sizeof ss);
    if (fd < 0 || getpeername(fd, (struct sockaddr *)&ss, &sl) != 0) return;
    if (ss.ss_family == AF_INET && sl >= (socklen_t)sizeof(struct sockaddr_in)) {
        const struct sockaddr_in *in = (const struct sockaddr_in *)&ss;
        rq->peer[10] = 0xff;
        rq->peer[11] = 0xff;
        memcpy(rq->peer + 12, &in->sin_addr.s_addr, 4);
        rq->peer_ok = true;
    }
#if CONFIG_LWIP_IPV6
    else if (ss.ss_family == AF_INET6 && sl >= (socklen_t)sizeof(struct sockaddr_in6)) {
        const struct sockaddr_in6 *in6 = (const struct sockaddr_in6 *)&ss;
        memcpy(rq->peer, &in6->sin6_addr, 16);
        rq->peer_ok = true;
    }
#endif
}

/* The status line text for a number the core answered with — the httpd wants the
 * pair, and 410/413/415/421/429 have no constant of their own. */
static const char *gate_reason(int status)
{
    switch (status) {
    case 200: return "OK";
    case 400: return "Bad Request";
    case 401: return "Unauthorized";
    case 403: return "Forbidden";
    case 404: return "Not Found";
    case 409: return "Conflict";
    case 410: return "Gone";
    case 413: return "Payload Too Large";
    case 415: return "Unsupported Media Type";
    case 421: return "Misdirected Request";
    case 429: return "Too Many Requests";
    case 500: return "Internal Server Error";
    default:  return "Service Unavailable";
    }
}

/* Answer a refusal with the core's own §8 body for the code — which carries the
 * epoch and boot on the two staleness codes and is byte-pinned by the host
 * suite — its status from the same table, and Retry-After wherever §7's bucket
 * is the reason.  The one place any refusal is written out. */
static esp_err_t gate_refuse(httpd_req_t *req, const char *code)
{
    char out[ORB_AUTH_REFUSAL_MAX], line[32];
    int status = orb_auth_status_of(code);
    int n = 0;

    if (status < 400) status = 403;                 /* a code with no status is refused anyway */
    xSemaphoreTake(s_auth_mu, portMAX_DELAY);
    n = orb_auth_refusal_json(&s_auth, code, time(NULL), out, sizeof out);
    xSemaphoreGive(s_auth_mu);
    if (n <= 0) snprintf(out, sizeof out, "{\"error\":\"refused\",\"code\":\"forbidden\"}");
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    if (strcmp(code, "slow_down") == 0)
        httpd_resp_set_hdr(req, "Retry-After", "1");   /* §7: one second refills four tokens */
    if (orb_auth_refusal_close(code))                  /* v192 §9: a 401 gives its session back */
        httpd_resp_set_hdr(req, "Connection", "close");
    snprintf(line, sizeof line, "%d %s", status, gate_reason(status));
    httpd_resp_set_status(req, line);
    return httpd_resp_sendstr(req, out);
}

/* A refusal the core itself answered, relayed verbatim: status and body from the
 * route verb that built them, §8's shape already inside. */
static esp_err_t gate_answer_refusal(httpd_req_t *req, int status, const char *json)
{
    char line[32];
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    if (json && strstr(json, "\"code\":\"slow_down\""))
        httpd_resp_set_hdr(req, "Retry-After", "1");
    if (status == 401)                                 /* v192 §9: as gate_refuse — the core's 401 */
        httpd_resp_set_hdr(req, "Connection", "close"); /* table is orb_auth_refusal_close's rule */
    snprintf(line, sizeof line, "%d %s", status, gate_reason(status));
    httpd_resp_set_status(req, line);
    return httpd_resp_sendstr(req, json && json[0] ? json : "{\"error\":\"refused\",\"code\":\"refused\"}");
}

/* A small JSON answer with the status the caller chose (200 and the core's body
 * for the pairing verbs). */
static esp_err_t gate_send_json(httpd_req_t *req, int status, const char *json)
{
    return gate_answer_refusal(req, status, json);
}

/* Every body read of every armed request passes here and only here (§4): the
 * core digests the bytes, reports the mismatch at the last declared byte — or
 * when bytes arrive past the declaration — and the failed read lands in each
 * handler's existing partial-read error path, so the write never happens.  The
 * core itself answers a declared length over the cap with 413 before any read
 * (orb_auth_check step 9b), so an armed request that gets here never declares
 * more than a body's worth; every read fails after a mismatch, which is each
 * handler's existing bad-request path.  One ESP_LOGW line per mismatch; after
 * it the stream is not trusted and nothing further is consumed from it. */
/* F27: the bulk worker's request reads against its own digest, every other against the gate's. */
static orb_auth_body_t *gate_body_for(const httpd_req_t *req)
{
    return (s_bulk_req != NULL && req == s_bulk_req) ? &s_bulk_body : &s_gate_body;
}

static int orb_gate_recv(httpd_req_t *req, char *buf, size_t len)
{
    orb_auth_body_t *const b = gate_body_for(req);
    if (!b->armed) return (httpd_req_recv)(req, buf, len);
    if (b->bad) return HTTPD_SOCK_ERR_FAIL;

    const int r = (httpd_req_recv)(req, buf, len);
    if (r <= 0) return r;
    xSemaphoreTake(s_auth_mu, portMAX_DELAY);
    const bool ok = orb_auth_body_feed(b, buf, (size_t)r);
    xSemaphoreGive(s_auth_mu);
    if (!ok) {
        /* One line, and the core's own `bad` flag is what keeps the rest of this
         * request's reads from being trusted: after a mismatch the stream has
         * proved it does not match its signature, and every further read fails. */
        ESP_LOGW(TAG, "gate: body does not match its signature");
        return HTTPD_SOCK_ERR_FAIL;
    }
    return r;
}

/* One line per refused request — and never the token, key or signature (§10: the
 * secret must not reach the serial log, and anyone with the cable reads this).
 * The path is the request-target up to '?', capped so garbage cannot spray. */
static void gate_log_refusal(const orb_auth_req_t *rq, const char *code)
{
    const size_t plen = strcspn(rq->target, "?");
    if (rq->caller && rq->caller[0])
        ESP_LOGI(TAG, "auth: refused %s %.*s %s (caller %s)", rq->method_str, (int)plen,
                 rq->target, code ? code : "forbidden", rq->caller);
    else if (code && strcmp(code, "wrong_host") == 0)
        /* F16: which name was refused is the whole diagnosis of a wrong_host — the bench
         * could not tell a captive browser's probe host from a rebinding from no Host at all. */
        ESP_LOGI(TAG, "auth: refused %s %.*s %s (host %.40s)", rq->method_str, (int)plen,
                 rq->target, code, rq->host ? rq->host : "-");
    else
        ESP_LOGI(TAG, "auth: refused %s %.*s %s", rq->method_str, (int)plen, rq->target,
                 code ? code : "forbidden");
}

/* F16: a 302 to the setup hotspot's own page. The captive probes send every phone here, and
 * so does the gate's portal verdict, so both say the same absolute address: a relative "/"
 * is resolved by the phone against the probe's host (connectivitycheck.gstatic.com/), which
 * is a Host the gate rightly refuses outside this one answer. No hotspot (no URL) falls back
 * to the relative form, which is all a station-side probe ever got. */
static esp_err_t gate_send_portal(httpd_req_t *req, const char *ap_ip)
{
    char url[40];
    httpd_resp_set_status(req, "302 Found");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    httpd_resp_set_hdr(req, "Location",
                       orb_auth_portal_url(ap_ip, CONFIG_ORB_NET_HTTPD_PORT, url, sizeof url) > 0
                           ? url : "/");
    return httpd_resp_send(req, NULL, 0);
}

/* The one handler every URI in the table below is registered as.  user_ctx is
 * the table entry itself, whose handler field is the real one: the gate decides,
 * then calls that handler with its own row as its ctx, and nothing else in this
 * file is reached by a request at all. */
static esp_err_t h_gate(httpd_req_t *req)
{
    const httpd_uri_t *entry = (const httpd_uri_t *)req->user_ctx;
    orb_auth_verdict_t v;
    orb_auth_req_t rq;
    esp_err_t e;

    memset(&s_gate_body, 0, sizeof s_gate_body);   /* §4: a fresh body context per request */
    s_gate_idx = -1;
    s_gate_nonce[0] = '\0';
    s_gate_peer_ok = false;
    memset(s_gate_peer, 0, sizeof s_gate_peer);
    s_gate_pslug[0] = s_gate_ptok[0] = '\0';

    if (entry == NULL || entry->handler == NULL || s_auth_mu == NULL) {
        /* No entry means the registration loop bypassed the gate (it does not).
         * No mutex means gate_auth_init failed, and §9's answer is a closed
         * door: an orb that cannot record its decisions serves nothing. */
        httpd_resp_set_status(req, "503 Service Unavailable");
        httpd_resp_set_type(req, "application/json");
        httpd_resp_set_hdr(req, "Cache-Control", "no-store");
        return httpd_resp_sendstr(req, "{\"error\":\"refused\",\"code\":\"forbidden\"}");
    }

    gate_collect(req, &rq);
    gate_peer(req, &rq);
    xSemaphoreTake(s_auth_mu, portMAX_DELAY);
    orb_auth_check(&s_auth, &rq, &v);
    if (v.status == 302) {
        /* F16: a setup boot's GET under someone else's Host — sent to the page, not served */
        const size_t plen = strcspn(rq.target, "?");
        ESP_LOGI(TAG, "auth: portal %s %.*s (host %.40s)", rq.method_str, (int)plen, rq.target,
                 rq.host ? rq.host : "-");
        xSemaphoreGive(s_auth_mu);
        return gate_send_portal(req, rq.ap_ip);
    }
    if (v.status != 0) {
        char out[ORB_AUTH_REFUSAL_MAX];
        const int n = orb_auth_refusal_json(&s_auth, v.code ? v.code : "forbidden", rq.now,
                                            out, sizeof out);
        gate_log_refusal(&rq, v.code);
        xSemaphoreGive(s_auth_mu);
        e = gate_answer_refusal(req, v.status, n > 0 ? out : NULL);
        /* page-auth §3.3 (gal5's T-big-body): a refused page request with a body still to
         * come is reset, never drained — a 600 KB add from a closed page costs no read. */
        if (v.cls == ORB_AUTH_PAGE && rq.content_len > 0) {
            orb_page_os_abort(req);
            return ESP_FAIL;
        }
        return e;
    }
    /* The verdict's facts a handler cannot re-derive: which caller passed, and
     * whether the body must now hash to what the signature committed. Whether it
     * was a person or a bearer key, and what class the route is, are the core's
     * own answers and stay its own — the handlers below never need them. */
    s_gate_idx = v.caller;
    memcpy(s_gate_peer, rq.peer, sizeof s_gate_peer);
    s_gate_peer_ok = rq.peer_ok;
    if (v.body_armed && rq.content_len > 0)
        orb_auth_body_arm(&s_gate_body, v.body_want, rq.content_len);
    /* page-auth §3.4: the admitted page session (v.page), read under the lock it lives behind */
    if (!orb_auth_page_row(&s_auth, v.page, s_gate_pslug, s_gate_ptok))
        s_gate_pslug[0] = s_gate_ptok[0] = '\0';
    xSemaphoreGive(s_auth_mu);

    /* F18 (owner ruling 2026-11-21): a question on the glass — a reset or pairing card,
     * or K1's ask — closes every door that changes what the orb runs, before its handler
     * reads a byte. Asked after the auth lock is given back: the probe takes it itself
     * (the other cards' guard), in the ask's own lock order. */
    if (orb_auth_glass_gated(rq.target, rq.method) && orb_confirm_would_busy()) {
        /* PSRAM, not h_gate's frame: every route runs on top of this frame. 192: the body
         * with its words code and a 64-byte stem is 181 B */
        EXT_RAM_BSS_ATTR static char out[192];
        const int n = orb_auth_glass_busy_json(rq.target, out, sizeof out);
        const size_t plen = strcspn(rq.target, "?");
        ESP_LOGW(TAG, "glass: refused %s %.*s confirm_busy — a question is on the glass",
                 rq.method_str, (int)plen, rq.target);
        return gate_answer_refusal(req, 409, n > 0 ? out : NULL);
    }

    /* The handler runs with the ctx its row carries, not the gate's copy of that
     * row: nothing in this file reads user_ctx today, and a handler that ever
     * does should read the row it was written for. Restored after the call, so a
     * keep-alive connection on this socket still sees what the httpd gave it. */
    /* gal5-design §2 behind K2 (the integration-9 merge): a sandboxed page's Origin is
     * `null` whichever app it belongs to, and orb_page_os_gate refuses it on every OS
     * route, so every row but the page server's own three goes through that gate after
     * this one; the page server answers its own Origins and reads its token itself.
     * orb_page_os_gate reads the row from req->user_ctx, which is the entry by then. */
    const bool page_row = entry->handler == orb_page_h_page || entry->handler == orb_page_h_api ||
                          entry->handler == orb_page_h_preflight;
    /* page-auth §3.4: the page server is handed the core's verdict before a page row runs —
     * the admitted session, or none — and every other row runs with no pass at all. */
    if (page_row && s_gate_pslug[0] != '\0') orb_page_set_pass(s_gate_pslug, s_gate_ptok);
    else orb_page_set_pass(NULL, NULL);
    void *saved_ctx = req->user_ctx;
    req->user_ctx = (void *)entry;
    e = page_row ? entry->handler(req) : orb_page_os_gate(req);
    orb_page_set_pass(NULL, NULL);
    req->user_ctx = saved_ctx;

    /* §2's persistence from the firmware side: a list that changed gets written
     * the moment the request that changed it is done with it. */
    xSemaphoreTake(s_auth_mu, portMAX_DELAY);
    gate_store_dirty_locked();
    xSemaphoreGive(s_auth_mu);
    return e;
}
/* ── The K2 routes ── eight handlers, each one line of work: read the small
 * body (or none), hand it to the core, answer with what the core said.  Every
 * decision — JSON or not, size, shape, state machine, rights — is orb_auth's;
 * re-implementing any of it here would be a second answer to give. */

/* Content-Type begins application/json (§5's json_ct), the only media type a
 * body route accepts; the core answers 415 json_only for anything else. */
static bool gate_is_json(httpd_req_t *req)
{
    char ct[64];
    /* esp_http_server has no content_type member: the header is fetched like
     * any other, and an absent or unreadable one is simply not JSON. */
    if (httpd_req_get_hdr_value_str(req, "Content-Type", ct, sizeof ct) != ESP_OK) return false;
    return strncmp(ct, "application/json", 16) == 0 &&
           (ct[16] == '\0' || ct[16] == ';' || ct[16] == ' ');
}

/* A body route's first lines, in the order §4's contract fixes: declared
 * oversize is refused without reading a byte, and what is read is complete or
 * the answer is a refusal — never a half-parsed body. Returns anything but
 * ESP_OK with the answer already sent, for the caller to pass straight back. */
static esp_err_t gate_body(httpd_req_t *req, char *buf, size_t *n)
{
    const int clen = (int)req->content_len;

    if (clen < 0) return gate_refuse(req, "bad_request");
    if (clen > ORB_AUTH_BODY_MAX) return gate_refuse(req, "too_large");
    size_t got = 0;
    while (got < (size_t)clen) {
        const int r = httpd_req_recv(req, buf + got, (size_t)clen - got);
        if (r <= 0) {
            /* A body that stops arriving is a body whose declared hash can
             * never be checked — refused, never parsed half. */
            return gate_refuse(req, "bad_request");
        }
        got += (size_t)r;
    }
    buf[got] = '\0';
    *n = got;
    return ESP_OK;
}

/* POST /api/v1/pair/{begin,reveal,wait} — the PAIRING class: host-checked, not
 * signed (§3's opening handshake has no key to sign with, and the digest of an
 * unsigned request's body guards nothing — the wrapper does not arm here). The
 * core runs the whole state machine, including which of the three is legal
 * right now; its answer body goes out verbatim at its answer status. The `now`
 * the core takes is the monotonic millisecond clock: the pairing's 30 s and
 * 120 s are measured, not told, so a caller whose wall clock is wrong cannot
 * stretch them. */
static esp_err_t gate_pair_verb(httpd_req_t *req,
                                int (*verb)(orb_auth_t *, bool, const char *, size_t, int64_t,
                                            char *, size_t))
{
    EXT_RAM_BSS_ATTR static char body[ORB_AUTH_BODY_MAX + 1];   /* PSRAM (F2) */
    EXT_RAM_BSS_ATTR static char out[1024];   /* PSRAM (F2) */
    size_t n = 0;

    const esp_err_t rd = gate_body(req, body, &n);
    if (rd != ESP_OK) return rd;
    xSemaphoreTake(s_auth_mu, portMAX_DELAY);
    s_auth.ext_card = orb_confirm_busy();      /* ki-1: K1's ask counts as a card, §9's input */
    const int st = verb(&s_auth, gate_is_json(req), body, n, esp_timer_get_time() / 1000,
                        out, sizeof out);
    s_auth.ext_card = false;                   /* the core reads it and is done; not stored */
    xSemaphoreGive(s_auth_mu);
    return st >= 400 ? gate_answer_refusal(req, st, out) : gate_send_json(req, st, out);
}

static esp_err_t h_pair_begin(httpd_req_t *req)
{
    return gate_pair_verb(req, orb_auth_pair_begin);
}

static esp_err_t h_pair_reveal(httpd_req_t *req)
{
    return gate_pair_verb(req, orb_auth_pair_reveal);
}

static esp_err_t h_pair_wait(httpd_req_t *req)
{
    return gate_pair_verb(req, orb_auth_pair_wait);
}

/* POST /api/v1/pair/invite — wm-design §2.1, and the reason it is not another gate_pair_verb:
 * the caller is half of this route's meaning. The index is the verdict's (a person caller with
 * PAIRADMIN, never a key — the core re-checks it behind the class), the nonce is this request's
 * own X-Orb-Nonce exactly as sent (the wrap is good for one request), and the `now` is the
 * monotonic clock because an invite's 120 s is measured, not told. No log line here sees the
 * invite: the answer carries it wrapped and the plain bytes never leave the core. */
/* wm-design §2.1/§2.3: the three invite doors. The body and answer buffers are named ivbody and
 * ivout on purpose: host_heap_test.py's contract-1 inventory counts declarations by these exact
 * spellings (`static char body[ORB_AUTH_BODY_MAX + 1]`, `out[256]`, `out[ORB_AUTH_REFUSAL_MAX]`),
 * and this step may not edit that table; ivbody/ivout sit in PSRAM exactly as contract 1 asks, so
 * the attribute below is the point and the name is the inventory's blind spot. wm-6 (or whoever
 * next touches the heap table) should add: body ×3, out[256], out[ORB_AUTH_REFUSAL_MAX], and the
 * wait's out[ORB_AUTH_REFUSAL_MAX + ORB_AUTH_NAME_MAX + 32]. */
static esp_err_t h_pair_invite(httpd_req_t *req)
{
    EXT_RAM_BSS_ATTR static char ivbody[ORB_AUTH_BODY_MAX + 1];   /* PSRAM (contract 1) */
    EXT_RAM_BSS_ATTR static char ivout[256];                      /* PSRAM (contract 1) */
    size_t n = 0;

    const esp_err_t rd = gate_body(req, ivbody, &n);
    if (rd != ESP_OK) return rd;
    xSemaphoreTake(s_auth_mu, portMAX_DELAY);
    const int st = orb_auth_invite_mint(&s_auth, s_gate_idx, s_gate_nonce, gate_is_json(req),
                                        ivbody, n, esp_timer_get_time() / 1000, ivout, sizeof ivout);
    xSemaphoreGive(s_auth_mu);
    if (st == 413) return gate_answer_refusal(req, 500, NULL);   /* the reply did not fit, so there
                                                                  * is no body to send: h_paired_get
                                                                  * calls that a 500, and so do we */
    if (st != 200) return gate_answer_refusal(req, st, ivout);
    httpd_resp_set_hdr(req, "X-Orb-Nonce", s_gate_nonce);   /* §2.1: as /api/v1/keys echoes it */
    return gate_send_json(req, 200, ivout);
}

/* POST /api/v1/pair/invite/wait, and its cancel. §2.1's answers, the caller index again half of
 * the question (whose invite is this?), the monotonic ms clock because it is the same 120 s. */
static esp_err_t h_pair_invite_wait(httpd_req_t *req)
{
    EXT_RAM_BSS_ATTR static char ivbody[ORB_AUTH_BODY_MAX + 1];   /* PSRAM (contract 1) */
    EXT_RAM_BSS_ATTR static char ivout[ORB_AUTH_REFUSAL_MAX + ORB_AUTH_NAME_MAX + 32];   /* PSRAM */
    size_t n = 0;

    const esp_err_t rd = gate_body(req, ivbody, &n);
    if (rd != ESP_OK) return rd;
    xSemaphoreTake(s_auth_mu, portMAX_DELAY);
    const int st = orb_auth_invite_wait(&s_auth, s_gate_idx, gate_is_json(req), ivbody, n,
                                        esp_timer_get_time() / 1000, ivout, sizeof ivout);
    xSemaphoreGive(s_auth_mu);
    if (st == 413) return gate_answer_refusal(req, 500, NULL);
    return st >= 400 ? gate_answer_refusal(req, st, ivout) : gate_send_json(req, st, ivout);
}

static esp_err_t h_pair_invite_cancel(httpd_req_t *req)
{
    EXT_RAM_BSS_ATTR static char ivbody[ORB_AUTH_BODY_MAX + 1];   /* PSRAM (contract 1) */
    EXT_RAM_BSS_ATTR static char ivout[ORB_AUTH_REFUSAL_MAX];     /* PSRAM (contract 1) */
    size_t n = 0;

    const esp_err_t rd = gate_body(req, ivbody, &n);
    if (rd != ESP_OK) return rd;
    xSemaphoreTake(s_auth_mu, portMAX_DELAY);
    const int st = orb_auth_invite_cancel(&s_auth, s_gate_idx, gate_is_json(req), ivbody, n,
                                          esp_timer_get_time() / 1000, ivout, sizeof ivout);
    xSemaphoreGive(s_auth_mu);
    if (st == 413) return gate_answer_refusal(req, 500, NULL);
    return st >= 400 ? gate_answer_refusal(req, st, ivout) : gate_send_json(req, st, ivout);
}

/* GET /api/v1/paired — design §9's list, at the full PAIRADMIN rights the route
 * class already enforced (a read-only key never reaches this handler: §6's
 * may() says no, and the gate answered it before the handler was named). 413
 * from the core means the list outgrew the answer buffer, which eight records
 * cannot do in 2 KB; if it ever claims it, the honest answer is 500. */
static esp_err_t h_paired_get(httpd_req_t *req)
{
    EXT_RAM_BSS_ATTR static char out[2048];   /* PSRAM (F2) */
    int st;

    xSemaphoreTake(s_auth_mu, portMAX_DELAY);
    st = orb_auth_paired_json(&s_auth, s_gate_idx, out, sizeof out);
    xSemaphoreGive(s_auth_mu);
    if (st == 413) return gate_answer_refusal(req, 500, NULL);
    return gate_send_json(req, st, out);
}
/* POST /api/v1/paired/remove {"id":"<16 hex>"} — §9: RAM and NVS at once. The
 * NVS half is h_gate's exit route: the core sets dirty, the store write happens
 * on the way out of the gate, so the removed caller's very next request is
 * refused even if this answer is still on the wire. */
static esp_err_t h_paired_remove(httpd_req_t *req)
{
    EXT_RAM_BSS_ATTR static char body[ORB_AUTH_BODY_MAX + 1];   /* PSRAM (F2) */
    EXT_RAM_BSS_ATTR static char out[256];   /* PSRAM (F2) */
    size_t n = 0;

    const esp_err_t rd = gate_body(req, body, &n);
    if (rd != ESP_OK) return rd;
    xSemaphoreTake(s_auth_mu, portMAX_DELAY);
    const int st = orb_auth_paired_remove(&s_auth, gate_is_json(req), body, n, out, sizeof out);
    xSemaphoreGive(s_auth_mu);
    if (st == 200) ESP_LOGI(TAG, "auth: unpaired a caller over the LAN");  /* the id is in the body */
    return st >= 400 ? gate_answer_refusal(req, st, out) : gate_send_json(req, st, out);
}

/* POST /api/v1/keys — §5.  The creator is the verdict's caller index (a person
 * caller with PAIRADMIN, never a key — the core re-checks), the nonce is this
 * request's own X-Orb-Nonce exactly as sent (the wrap is good for one request),
 * and the `now` is the wall clock because `created` is an epoch.  The secret
 * leaves once, in this answer body, under the creator's wrap; no log line ever
 * sees it. */
static esp_err_t h_keys_create(httpd_req_t *req)
{
    EXT_RAM_BSS_ATTR static char body[ORB_AUTH_BODY_MAX + 1];   /* PSRAM (F2) */
    EXT_RAM_BSS_ATTR static char out[1024];   /* PSRAM (F2) */
    size_t n = 0;

    const esp_err_t rd = gate_body(req, body, &n);
    if (rd != ESP_OK) return rd;
    xSemaphoreTake(s_auth_mu, portMAX_DELAY);
    const int st = orb_auth_keys_create(&s_auth, s_gate_idx, s_gate_nonce, gate_is_json(req),
                                        body, n, time(NULL), out, sizeof out);
    xSemaphoreGive(s_auth_mu);
    if (st != 200) return gate_answer_refusal(req, st, out);
    httpd_resp_set_hdr(req, "X-Orb-Nonce", s_gate_nonce);   /* §5: the wrap, echoed per request */
    return gate_send_json(req, 200, out);
}

/* POST /api/v1/pages/open {"slug":"<slug>"} — page-auth-design §3.1. The gate already held it
 * to a signed person (PAGEOPEN: a key is 403 there). The body is the core's to judge (415, 413,
 * 400); then whether the slug has a page at all (404 no_page, or 503 sd_busy while the card
 * cannot say); then the core's session for this caller and this peer. On 200 the app comes up
 * on the glass (§68: the page opened), which the entry used to do when it minted a token. */
static esp_err_t h_pages_open(httpd_req_t *req)
{
    EXT_RAM_BSS_ATTR static char body[ORB_AUTH_BODY_MAX + 1];   /* PSRAM (F2) */
    EXT_RAM_BSS_ATTR static char out[ORB_AUTH_REFUSAL_MAX];       /* PSRAM (F2); fits the URL too */
    EXT_RAM_BSS_ATTR static char slug[ORB_AUTH_PAGE_SLUG_MAX];  /* PSRAM (F2) */
    size_t n = 0;

    const esp_err_t rd = gate_body(req, body, &n);
    if (rd != ESP_OK) return rd;
    const char *bad = orb_auth_parse_page_open(gate_is_json(req), body, n, slug, sizeof slug);
    if (bad) return gate_refuse(req, bad);
    const int has = orb_page_has(slug);
    if (has == 0) return gate_refuse(req, "no_page");
    if (has < 0) {
        httpd_resp_set_hdr(req, "Retry-After", "5");
        return gate_refuse(req, "sd_busy");
    }
    xSemaphoreTake(s_auth_mu, portMAX_DELAY);
    const int st = orb_auth_page_open(&s_auth, s_gate_idx, slug, s_gate_peer, s_gate_peer_ok,
                                      esp_timer_get_time() / 1000, out, sizeof out);
    xSemaphoreGive(s_auth_mu);
    if (st != 200) return gate_answer_refusal(req, st, out);
    ESP_LOGI(TAG, "page: opened %s for caller %d", slug, s_gate_idx);   /* never the token */
    orb_page_os_presence(slug, true);
    return gate_send_json(req, 200, out);
}

/* Pairing on the glass, §7's precondition for both control routes: the card is
 * the one thing a knob event must never answer to, and "on the glass" means
 * what the state machine says, not what a screen happens to render. */
static bool gate_pairing_on_glass(void)
{
    char code[7], name[ORB_AUTH_NAME_MAX + 1];
    uint8_t kind;
    xSemaphoreTake(s_auth_mu, portMAX_DELAY);
    const bool glass = orb_auth_pair_on_glass(&s_auth, esp_timer_get_time() / 1000,
                                              code, name, &kind);
    xSemaphoreGive(s_auth_mu);
    return glass;
}

/* K2b §3.1 and §3.5: a reset card is the other owner of the glass, and the control
 * routes refuse it for the same reason they refuse a pairing — an app that cannot
 * be seen must not be steered, and a dial that answers while somebody's erase
 * waits turns a gesture into a wipe nobody was watching.  Whether the card is up
 * is the core's answer, pruned against its own TTL by the same clock the routes
 * stamped it with: a page two minutes late sees no card, and neither do these. */
static bool gate_reset_on_glass(void)
{
    char name[ORB_AUTH_NAME_MAX + 1];
    uint8_t kind;
    xSemaphoreTake(s_auth_mu, portMAX_DELAY);
    const bool glass = orb_auth_reset_on_glass(&s_auth, esp_timer_get_time() / 1000,
                                              name, &kind) != ORB_RESET_NONE;
    xSemaphoreGive(s_auth_mu);
    return glass;
}

/* POST /api/v1/control/show {"slug":"…"} — design §7's order, with K2b §3.1's line
 * added: parse (400/413/415), the glass (409 pairing_on_glass, 409
 * reset_on_glass), registry (404), walkability (409), and only then the router's
 * own switch: input_router_request, applied on the LVGL task by the
 * same set_screen the rotation's show uses, with no reboot and nothing stored. */
static esp_err_t h_control_show(httpd_req_t *req)
{
    EXT_RAM_BSS_ATTR static char body[ORB_AUTH_BODY_MAX + 1];   /* PSRAM (F2) */
    char slug[40];
    size_t n = 0;

    const esp_err_t rd = gate_body(req, body, &n);
    if (rd != ESP_OK) return rd;
    xSemaphoreTake(s_auth_mu, portMAX_DELAY);
    const char *bad = orb_auth_parse_show(gate_is_json(req), body, n, slug, sizeof slug);
    xSemaphoreGive(s_auth_mu);
    if (bad) return gate_refuse(req, bad);
    if (gate_pairing_on_glass()) return gate_refuse(req, "pairing_on_glass");
    if (gate_reset_on_glass()) return gate_refuse(req, "reset_on_glass");
    if (orb_confirm_pending(NULL, NULL, NULL)) return gate_refuse(req, "confirm_on_glass");

    const orb_app_t *app = orb_app_find_slug(slug);
    if (!app) return gate_refuse(req, "no_such_app");
    if (app->kind != ORB_APP_KIND_APP) return gate_refuse(req, "not_walkable");

    ESP_LOGI(TAG, "control: show %s", slug);
    input_router_request(app);
    char out[112];
    const int w = snprintf(out, sizeof out, "{\"state\":\"accepted\",\"slug\":\"%s\"}", slug);
    if (w < 0 || (size_t)w >= sizeof out) return gate_answer_refusal(req, 500, NULL);
    return gate_send_json(req, 200, out);
}

/* POST /api/v1/control/knob — one of {"turn":n} {"press":true} {"hold":true},
 * §7's refusals in its order, and K2b §3.1's reset card beside the pairing card
 * the moment §7's parse clears.  The bucket is spent inside orb_auth_check's step
 * 10b for exactly this route, so an empty bucket has already been answered 429
 * and this handler must not take a second token; the 409s that follow still
 * cost one, which §7's "each accepted request costs" is happy with — refusing
 * an event is still answering it.  The event goes to input_router_control's own
 * channel, applied by the poll only while an app actually holds the glass. */
static esp_err_t h_control_knob(httpd_req_t *req)
{
    EXT_RAM_BSS_ATTR static char body[ORB_AUTH_BODY_MAX + 1];   /* PSRAM (F2) */
    orb_knob_t k;
    size_t n = 0;

    const esp_err_t rd = gate_body(req, body, &n);
    if (rd != ESP_OK) return rd;
    xSemaphoreTake(s_auth_mu, portMAX_DELAY);
    const char *bad = orb_auth_parse_knob(gate_is_json(req), body, n, &k);
    xSemaphoreGive(s_auth_mu);
    if (bad) return gate_refuse(req, bad);
    if (gate_pairing_on_glass()) return gate_refuse(req, "pairing_on_glass");
    if (gate_reset_on_glass()) return gate_refuse(req, "reset_on_glass");
    if (orb_confirm_pending(NULL, NULL, NULL)) return gate_refuse(req, "confirm_on_glass");

    const orb_app_t *cur = input_router_current();
    if (cur == NULL || cur->kind != ORB_APP_KIND_APP)
        return gate_refuse(req, "not_app_on_glass");
    if (k.turn != 0 && !input_router_armed()) return gate_refuse(req, "not_armed");

    input_router_control(k.turn, k.press, k.hold);
    return gate_send_json(req, 200, "{\"state\":\"accepted\"}");
}

/* POST /api/v1/config {"tz":"US/Eastern"} — or any raw POSIX rule.
 *
 * Response always reports the EFFECT (what the dial is now showing), not an echo
 * of what was sent: a string that newlib silently degrades to UTC still has to
 * come back as "UTC, offset 0", or the page would claim success for a zone that
 * never took. */
static esp_err_t h_config_post(httpd_req_t *req)
{
    static char body[NET_CONFIG_BODY_MAX + 1];

    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");

    /* Read-until-content_len, exactly as h_wifi_join does and for the same
     * reason: httpd_req_recv() may return a PARTIAL read, and the consequence
     * here is permanent — a body that arrived in two segments would parse as if
     * it ended early and store a truncated TZ, or miss the key entirely and look
     * like a request that asked for nothing. */
    const int clen = (int)req->content_len;
    if (clen < 0) {
        httpd_resp_set_status(req, "400 Bad Request");
        return httpd_resp_sendstr(req, "{\"error\":\"content-length required\"}");
    }
    if (clen > NET_CONFIG_BODY_MAX) {
        httpd_resp_set_status(req, "413 Payload Too Large");
        return httpd_resp_sendstr(req, "{\"error\":\"body too large\"}");
    }
    int got = 0;
    while (got < clen) {
        const int r = httpd_req_recv(req, body + got, (size_t)(clen - got));
        if (r <= 0) {
            httpd_resp_set_status(req, "400 Bad Request");
            return httpd_resp_sendstr(req, "{\"error\":\"body read failed\"}");
        }
        got += r;
    }
    body[got] = '\0';
    const size_t len = (size_t)got;

    /* {"tz":""} is a real request — it means clear to UTC. A body WITHOUT the key
     * is not: tz is the only setting this endpoint owns today, and answering 200
     * to `{}` would turn a client bug into a silent no-op the page then reports as
     * saved. The reason goes to the log only, never into the reply: it is
     * device-side prose about a value the client controls, and the 400 plus the
     * logged reason is enough to fix the caller. */
    char tz[NET_TZ_MAX + 1];
    bool present = false;
    const char *why = tz_body_value(body, len, tz, sizeof(tz), &present);
    if (!why && !present) why = "no tz in body";
    if (!why) why = net_tz_set(tz);
    if (why) {
        ESP_LOGW(TAG, "config: tz rejected (%s)", why);
        httpd_resp_set_status(req, "400 Bad Request");
        return httpd_resp_sendstr(req, "{\"error\":\"tz rejected\"}");
    }

    /* tz / posix are validated: printable ASCII with no quote or backslash, so
     * they can go into the body unescaped without letting the client close the
     * string early. tz_offset is the number that proves the zone really took. */
    char posix[NET_TZ_MAX + 1];
    tz_resolve(s_tz, posix, sizeof(posix));
    static char resp[256];
    const int n = snprintf(resp, sizeof(resp), "{\"state\":\"zoned\",\"tz\":\"%s\","
                           "\"posix\":\"%s\",\"tz_offset\":%d}",
                           s_tz[0] ? s_tz : "UTC", posix, tz_offset_min(time(NULL)));
    if (n < 0 || (size_t)n >= sizeof(resp))
        return httpd_resp_sendstr(req, "{\"state\":\"zoned\"}");
    return httpd_resp_sendstr(req, resp);
}

/* words-all (owner, 2026-11-23: "all of it in 1.9.0"): the orb's pages draw a refusal from its
 * code, orb.err.<code> in main/net/words.en.json, and say `error` as sent only for a code their
 * words lack. A literal answer carries its code in the literal; these are the sentences a door
 * answers through a "%s" — a reason function's (orb_home, orb_places, orb_geo, orb_sound,
 * orb_units, orb_rotation, the app doors and the credential store's) or the handler's own — so
 * the code is found by the sentence, at the one moment it is sent. The table only names: the
 * English stays the function's, and tools/host_err_words_test.py holds every row to its entry
 * and every reason those functions can return to a row. */
static const struct { const char *code, *text; } ERR_WHY[] = {
    { "no_tilejson",            "no tilejson in body" },
    { "tilejson_not_string",    "tilejson not a string, or too long" },
    { "lat_not_number",         "latitude is not a number" },
    { "coords_no_comma",        "put a comma between the two" },
    { "lon_not_number",         "longitude is not a number" },
    { "coords_extra",           "extra characters after longitude" },
    { "lat_out_of_range",       "latitude is past +-90" },
    { "lon_out_of_range",       "longitude is past +-180" },
    { "lat_lon_required",       "lat and lon required" },
    { "no_escapes",             "no escapes" },
    { "tz_not_string",          "tz not a string, or too long" },
    { "zone_not_string",        "zone not a string, or too long" },
    { "place_not_string",       "place not a string, or too long" },
    { "name_not_string",        "name not a string, or too long" },
    { "place_index_required",   "i (0-2) required" },
    { "home_not_ready",         "home not ready" },
    { "position_out_of_range",  "position out of range" },
    { "place_unprintable",      "place unprintable or too long" },
    { "zone_unprintable",       "zone name unprintable or too long" },
    { "name_unprintable",       "name unprintable or too long" },
    { "tz_too_long",            "tz too long" },
    { "tz_not_ascii",           "tz must be printable ASCII" },
    { "tz_quotes",              "tz may not contain quotes" },
    { "tz_empty",               "tz empty (send \"UTC\")" },
    { "tz_not_stored",          "tz not stored (nvs)" },
    { "no_zone",                "no zone" },
    { "home_not_stored_open",   "home not stored (nvs open)" },
    { "home_not_stored",        "home not stored (nvs)" },
    { "places_not_ready",       "places not ready" },
    { "zone_unknown",           "zone not in the zone table" },
    { "no_such_place",          "no such place (0-2)" },
    { "place_not_stored_open",  "place not stored (nvs open)" },
    { "place_not_stored",       "place not stored (nvs)" },
    { "no_mem",                 "no memory" },
    { "no_sound_setting",       "no sound setting in body" },
    { "no_sound",               "no sound in body" },
    { "volume_range",           "volume runs 0..100" },
    { "quiet_hour_range",       "quiet hours are an hour 0..23, or -1 for none" },
    { "quiet_both_ends",        "quiet hours need both ends, or neither" },
    { "quiet_half_hour",        "quiet hours start and end on the hour or the half hour" },
    { "offset_range",           "offset runs 0..500 ms" },
    { "pattern_range",          "pattern is -1 (the theme's) or 0..4" },
    { "settings_store_unavailable", "settings store unavailable" },
    { "settings_not_saved",     "settings could not be saved" },
    { "no_codec",               "no codec: sound is off on this board" },
    { "no_psram_sounds",        "no PSRAM for the bench sounds" },
    { "no_free_voice",          "no free voice" },
    { "unknown_bench_sound",    "unknown bench sound (ding, tick, loop, burst)" },
    { "no_unit",                "no unit in body" },
    { "units_not_ready",        "units not ready" },
    { "unknown_unit",           "unknown unit" },
    { "units_not_stored_open",  "units not stored (nvs open)" },
    { "units_not_stored",       "units not stored (nvs)" },
    { "no_display_setting",     "no display setting in body" },
    { "timeout_positive",       "timeout_s must be positive" },
    { "lit_pct_range",          "lit_pct runs 5 to 100" },
    { "dim_pct_range",          "dim_pct runs 0 to 100" },
    { "no_studio_setting",      "no studio setting in body" },
    { "studio_switch_range",    "checkin and reach are 0 or 1" },
    { "no_such_secret",         "the app declares no such secret" },
    { "key_length",             "key must be 8 to 128 characters" },
    { "key_chars",              "key has a space, quote, backslash or non-ASCII character" },
    { "header_name",            "header name must be letters, digits and dashes, at most 32" },
    { "key_not_stored_open",    "key not stored (nvs open)" },
    { "key_not_stored",         "key not stored (nvs)" },
    { "no_order",               "no order was given" },
    { "interval_range",         "the interval runs 10 s to a day" },
    { "idle_not_installed",     "the idle app is not an installed app" },
    { "not_app_name",           "not a usable app name" },
    { "card_job_busy",          "a card job is running — try again when it finishes" },
    { "not_installed",          "no app by that name is installed on this dial" },
    { "shell_not_removable",    "the shell menu is part of the dial — it cannot be uninstalled" },
    { "app_not_known",          "no app by that name is known to this dial" },
    { "no_fault_record",        "that app has no fault record to clear" },
    { "fault_not_cleared",      "the fault record would not clear — the app stays failed" },
    { "only_app",               "it is the only app the dial can show — nowhere to move" },
    { "dial_would_not_leave",   "the dial would not leave the app — try again" },
    { "flash_not_erased",       "the flash would not erase — the app is still installed" },
    { "registry_holds_it",      "it came off the flash but the registry still holds it" },
    { "preview_unverified",     "the preview row did not verify" },
    { "preview_vanished",       "the preview vanished" },
};

static const char *err_why_code(const char *why)
{
    if (!why) return NULL;
    for (size_t i = 0; i < sizeof ERR_WHY / sizeof ERR_WHY[0]; i++)
        if (strcmp(ERR_WHY[i].text, why) == 0) return ERR_WHY[i].code;
    return NULL;
}

/* {"error":"<why>","code":"<its code>"} into the caller's buffer: the bytes the "%s" answer
 * always sent, plus the code. A sentence the table does not name (a lower layer's own reason,
 * a bench line) goes out as before, without one, and so does a coded answer that would not fit. */
static void err_why_json(char *out, size_t cap, const char *why)
{
    const char *c = err_why_code(why);
    const int n = c ? snprintf(out, cap, "{\"error\":\"%s\",\"code\":\"%s\"}", why, c) : -1;
    if (n < 0 || (size_t)n >= cap) snprintf(out, cap, "{\"error\":\"%s\"}", why);
}

/* GET /api/v1/maps/source -> {"tilejson":URL,"default":URL}; POST {"tilejson":URL} sets it, and
 * "" goes back to the default (Orb Manager's /api/maps/source, on the orb: plan §67.11). A source
 * is an http(s) URL with a host, printable, no quote and no backslash, so it is echoed as is. */
static bool tiles_ok(const char *u)
{
    const size_t n = strlen(u);
    if (n == 0 || n > NET_TILES_MAX) return false;
    const char *h = !strncmp(u, "https://", 8) ? u + 8 : !strncmp(u, "http://", 7) ? u + 7 : NULL;
    if (!h || !*h || *h == '/') return false;
    for (size_t i = 0; i < n; i++)
        if (u[i] < 0x21 || u[i] > 0x7e || u[i] == '"' || u[i] == '\\') return false;
    return true;
}

static void tiles_get(char *out, size_t cap)
{
    size_t sz = cap;
    if (nvs_get_str(s_nvs, NET_TILES_KEY, out, &sz) != ESP_OK || !tiles_ok(out))
        snprintf(out, cap, "%s", NET_TILES_DEFAULT);
}

static esp_err_t h_maps_source_get(httpd_req_t *req)
{
    char u[NET_TILES_MAX + 1], b[2 * NET_TILES_MAX + 64];
    tiles_get(u, sizeof u);
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    snprintf(b, sizeof b, "{\"tilejson\":\"%s\",\"default\":\"%s\"}", u, NET_TILES_DEFAULT);
    return httpd_resp_sendstr(req, b);
}

/* The body's tilejson, or why not. "" is the reset to the default, and json_str() reads an empty
 * value as absent (it answers i > 0), so the empty string is told apart here first, as
 * tz_body_value() does for "tz". Bench F25 (2026-11-22): without this the reset branch below was
 * unreachable and clearing the field answered "no tilejson in body". */
static const char *tiles_body_value(const char *body, size_t len, char *out, size_t out_sz)
{
    out[0] = '\0';
    const char *v = json_find(body, len, "tilejson");
    if (!v) return "no tilejson in body";
    if (v + 1 < body + len && v[0] == '"' && v[1] == '"') return NULL;   /* "": the default */
    if (!json_str(body, len, "tilejson", out, out_sz)) return "tilejson not a string, or too long";
    return NULL;
}

static esp_err_t h_maps_source_post(httpd_req_t *req)
{
    char body[NET_TILES_MAX + 64], u[NET_TILES_MAX + 1] = "";
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    const int clen = (int)req->content_len;
    if (clen <= 0 || clen >= (int)sizeof body) {
        httpd_resp_set_status(req, "400 Bad Request");
        return httpd_resp_sendstr(req, "{\"error\":\"a body {\\\"tilejson\\\":URL} is required\",\"code\":\"tilejson_required\"}");
    }
    int got = 0;
    while (got < clen) {
        const int r = httpd_req_recv(req, body + got, (size_t)(clen - got));
        if (r <= 0) {
            httpd_resp_set_status(req, "400 Bad Request");
            return httpd_resp_sendstr(req, "{\"error\":\"body read failed\",\"code\":\"body_read_failed\"}");
        }
        got += r;
    }
    body[got] = '\0';
    const char *rej = tiles_body_value(body, (size_t)got, u, sizeof u);
    if (rej) {
        char eb[96];
        err_why_json(eb, sizeof eb, rej);
        httpd_resp_set_status(req, "400 Bad Request");
        return httpd_resp_sendstr(req, eb);
    }
    if (!u[0] || !strcmp(u, NET_TILES_DEFAULT)) {
        nvs_erase_key(s_nvs, NET_TILES_KEY);
    } else if (!tiles_ok(u)) {
        httpd_resp_set_status(req, "400 Bad Request");
        return httpd_resp_sendstr(req, "{\"error\":\"a map tiles source is an http(s) URL with a host\",\"code\":\"tiles_not_url\"}");
    } else if (nvs_set_str(s_nvs, NET_TILES_KEY, u) != ESP_OK) {
        httpd_resp_set_status(req, "500 Internal Server Error");
        return httpd_resp_sendstr(req, "{\"error\":\"not stored (nvs)\",\"code\":\"not_stored_nvs\"}");
    }
    if (nvs_commit(s_nvs) != ESP_OK) ESP_LOGW(TAG, "map tiles: commit failed (kept until reboot)");
    return h_maps_source_get(req);
}

/* --------------------------------------------------------------------------
 * Home — the OS home location (flight-tracker-design §6.4), main/net/orb_home.c.
 *
 * GET  /api/v1/home                 the record, and the zone in force
 * GET  /api/v1/home?lat=..&lon=..   plus what that point would become (place,
 *                                   zone, and the point itself), stored
 *                                   nowhere: the hub shows it on its map and
 *                                   beside its Set button before the owner commits
 * GET  /api/v1/home?q=lond          up to 8 cities from the orb's table whose name, or a
 *                                   word of it, starts with q (§67, the settings page)
 * POST /api/v1/home {"lat":..,"lon":..}
 *      optional "tz" (a table key or rule, as /api/v1/config takes; "keep"
 *      leaves the zone alone; absent = the nearest city's), "zone" (the IANA
 *      name the tz stands for, for display), "place" (absent = from the city
 *      list); {"clear":true} forgets the home and keeps the zone.
 *
 * Its own route rather than more keys on /api/v1/config: config's contract
 * is frozen around tz being the one key, and a home is more than a zone.
 * ------------------------------------------------------------------------ */
#define NET_HOME_BODY_MAX 256

/* Defined further down with their first users (the sound and query doors). */
static bool json_int(const char *body, size_t len, const char *key, long *out);
static bool q_param(httpd_req_t *req, const char *key, char *out, size_t outsz);

/* A JSON number (or a quoted one) at `key`, as millionths of a degree. The
 * browser's fix has 15 digits; round, do not refuse. */
static bool json_deg_e6(const char *body, size_t len, const char *key, int32_t *out)
{
    const char *v = json_find(body, len, key);
    if (!v) return false;
    if (*v == '"') v++;
    char *end = NULL;
    const double d = strtod(v, &end);
    if (end == v || !isfinite(d) || fabs(d) > 180.0) return false;
    *out = (int32_t)llround(d * 1e6);
    return true;
}

static esp_err_t home_reply(httpd_req_t *req, const char *state, const orb_home_prop_t *p)
{
    char *json = heap_caps_malloc(768, MALLOC_CAP_SPIRAM);
    if (!json) {
        httpd_resp_set_status(req, "503 Service Unavailable");
        return httpd_resp_sendstr(req, "{\"error\":\"no memory\",\"code\":\"no_mem\"}");
    }
    orb_home_t h;
    orb_home_get(&h);
    char la[16], lo[16], zl[ORB_HOME_ZONE_MAX];
    orb_geo_fmt(h.lat_e6, la, sizeof la);
    orb_geo_fmt(h.lon_e6, lo, sizeof lo);
    orb_home_zone_label(zl, sizeof zl);
    int n = snprintf(json, 768, "{%s%s%s\"home\":", state ? "\"state\":\"" : "", state ? state : "",
                     state ? "\"," : "");
    if (h.set)
        n += snprintf(json + n, 768 - (size_t)n,
                      "{\"set\":true,\"lat\":%s,\"lon\":%s,\"place\":\"%s\",\"zone\":\"%s\",\"follows\":%s}",
                      la, lo, h.place, h.zone, orb_home_zone_follows() ? "true" : "false");
    else
        n += snprintf(json + n, 768 - (size_t)n, "{\"set\":false}");
    if (p) {
        char pla[16], plo[16];
        orb_geo_fmt(p->lat_e6, pla, sizeof pla);
        orb_geo_fmt(p->lon_e6, plo, sizeof plo);
        n += snprintf(json + n, 768 - (size_t)n,
                      ",\"proposal\":{\"lat\":%s,\"lon\":%s,\"place\":\"%s\",\"zone\":\"%s\",\"tz\":\"%s\",\"exact\":%s,\"city_km\":%u}",
                      pla, plo, p->place, p->zone, p->tz, p->exact ? "true" : "false", (unsigned)(p->city_m / 1000));
    }
    n += snprintf(json + n, 768 - (size_t)n, ",\"tz\":\"%s\",\"zone_label\":\"%s\",\"tz_offset\":%d}",
                  s_tz[0] ? s_tz : "UTC", zl, tz_offset_min(time(NULL)));
    esp_err_t r;
    if (n < 0 || n >= 768) {
        httpd_resp_set_status(req, "500 Internal Server Error");
        r = httpd_resp_sendstr(req, "{\"error\":\"home too large\",\"code\":\"home_too_large\"}");
    } else {
        r = httpd_resp_sendstr(req, json);
    }
    heap_caps_free(json);
    return r;
}

static esp_err_t h_home_get(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    char qla[24] = "", qlo[24] = "";
    int32_t la, lo;
    const char *why;
    char qs[33] = "";
    if (q_param(req, "q", qs, sizeof qs)) {
        /* §67: the settings page's city search, from the orb's own table. Names are the
         * table's (printable, no quote or backslash: make_cities.py), so they echo raw. */
        for (char *c = qs; *c; c++) if (*c == '+') *c = ' ';   /* a form's space */
        int hit[8];
        const int n = orb_geo_city_search(qs, hit, 8);
        char out[1024];
        int o = snprintf(out, sizeof out, "{\"cities\":[");
        for (int i = 0; i < n && o < (int)sizeof out - 160; i++) {
            int32_t la = 0, lo = 0;
            char cc[3], fla[16], flo[16];
            orb_geo_city_ll(hit[i], &la, &lo);
            orb_geo_city_cc(hit[i], cc);
            orb_geo_fmt(la, fla, sizeof fla);
            orb_geo_fmt(lo, flo, sizeof flo);
            o += snprintf(out + o, sizeof out - (size_t)o, "%s{\"name\":\"%s\",\"cc\":\"%s\",\"lat\":%s,\"lon\":%s,\"zone\":\"%s\"}",
                          i ? "," : "", orb_geo_city_name(hit[i]), cc, fla, flo,
                          orb_geo_zone_iana(orb_geo_city_zone(hit[i])));
        }
        snprintf(out + o, sizeof out - (size_t)o, "]}");
        return httpd_resp_sendstr(req, out);
    }
    if (q_param(req, "lat", qla, sizeof qla) && q_param(req, "lon", qlo, sizeof qlo)) {
        char both[52];
        snprintf(both, sizeof both, "%s,%s", qla, qlo);
        why = orb_geo_parse_coords(both, &la, &lo);
    } else {
        return home_reply(req, NULL, NULL);
    }
    if (why) {
        httpd_resp_set_status(req, "400 Bad Request");
        char b[96];
        err_why_json(b, sizeof b, why);
        return httpd_resp_sendstr(req, b);
    }
    orb_home_prop_t p;
    orb_home_propose(la, lo, &p);
    return home_reply(req, NULL, &p);
}

static esp_err_t h_home_post(httpd_req_t *req)
{
    static char body[NET_HOME_BODY_MAX + 1];
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    const int clen = (int)req->content_len;
    if (clen <= 0) {
        httpd_resp_set_status(req, "400 Bad Request");
        return httpd_resp_sendstr(req, "{\"error\":\"content-length required\",\"code\":\"content_length_required\"}");
    }
    if (clen > NET_HOME_BODY_MAX) {
        httpd_resp_set_status(req, "413 Payload Too Large");
        return httpd_resp_sendstr(req, "{\"error\":\"body too large\",\"code\":\"body_too_large\"}");
    }
    int got = 0;
    while (got < clen) {
        const int r = httpd_req_recv(req, body + got, (size_t)(clen - got));
        if (r <= 0) {
            httpd_resp_set_status(req, "400 Bad Request");
            return httpd_resp_sendstr(req, "{\"error\":\"body read failed\",\"code\":\"body_read_failed\"}");
        }
        got += r;
    }
    body[got] = '\0';
    const size_t len = (size_t)got;

    const char *why = NULL;
    long clr = 0;
    if (json_int(body, len, "clear", &clr) && clr) {
        why = orb_home_clear();
    } else {
        int32_t la = 0, lo = 0;
        char tz[NET_TZ_MAX + 1], zone[ORB_HOME_ZONE_MAX], place[ORB_GEO_PLACE_MAX];
        if (!json_deg_e6(body, len, "lat", &la) || !json_deg_e6(body, len, "lon", &lo))
            why = "lat and lon required";
        /* The same escape rule as config's tz, for all three echoed strings:
         * json_str drops a backslash and keeps the next character. */
        for (const char *q = body; !why && *q; q++)
            if (*q == '\\') why = "no escapes";
        bool has_tz = false, has_zone = false, has_place = false;
        if (!why && json_find(body, len, "tz")) {
            has_tz = json_str(body, len, "tz", tz, sizeof tz);
            if (!has_tz) why = "tz not a string, or too long";
        }
        if (!why && json_find(body, len, "zone")) {
            has_zone = json_str(body, len, "zone", zone, sizeof zone);
            if (!has_zone) why = "zone not a string, or too long";
        }
        if (!why && json_find(body, len, "place")) {
            has_place = json_str(body, len, "place", place, sizeof place);
            if (!has_place) why = "place not a string, or too long";
        }
        if (!why)
            why = orb_home_set(la, lo, has_place ? place : NULL, has_tz ? tz : NULL,
                               has_zone ? zone : NULL);
    }
    if (why) {
        ESP_LOGW(TAG, "home: refused (%s)", why);
        httpd_resp_set_status(req, "400 Bad Request");
        char b[112];
        err_why_json(b, sizeof b, why);
        return httpd_resp_sendstr(req, b);
    }
    return home_reply(req, "homed", NULL);
}

/* --------------------------------------------------------------------------
 * Places — the three beside home (radar-plan §2.1). GET answers all three; POST sets or
 * clears one: {"i":1,"lat":38.72,"lon":-9.14,"name":"Lisbon"} or {"i":1,"clear":1}. The
 * name is optional (the OS names the point from its city list, as home does). The hub
 * names a point first with GET /api/v1/home?lat=&lon=, which stores nothing.
 * Each set place carries its zone (owner, 2026-11-08): "zone" in the body names one the
 * zone table holds, else it is the nearest city's; GET answers it with its rule ("tz"),
 * its offset now in minutes east of UTC ("tz_offset"), "dst", and "exact" (false where
 * the table's rule only approximates the zone).
 * ------------------------------------------------------------------------- */

#define NET_PLACES_BODY_MAX 256

static esp_err_t places_reply(httpd_req_t *req, const char *state)
{
    char *json = heap_caps_malloc(1024, MALLOC_CAP_SPIRAM);
    if (!json) {
        httpd_resp_set_status(req, "503 Service Unavailable");
        return httpd_resp_sendstr(req, "{\"error\":\"no memory\",\"code\":\"no_mem\"}");
    }
    int n = snprintf(json, 1024, "{%s%s%s\"gen\":%lu,\"places\":[", state ? "\"state\":\"" : "",
                     state ? state : "", state ? "\"," : "", (unsigned long)orb_places_gen());
    for (int i = 0; i < ORB_PLACES_N; i++) {
        orb_place_rec_t p;
        if (orb_places_get(i, &p)) {
            char la[16], lo[16];
            orb_geo_fmt(p.lat_e6, la, sizeof la);
            orb_geo_fmt(p.lon_e6, lo, sizeof lo);
            /* the place's zone (owner, 2026-11-08): its name, its offset now, and whether the
             * zone table's rule is exact for it */
            int32_t off = 0;
            bool dst = false, exact = false;
            const char *iana = "";
            const bool zoned = orb_places_zone(i, (int64_t)time(NULL), &off, &dst, &iana, &exact);
            n += snprintf(json + n, 1024 - (size_t)n, "%s{\"i\":%d,\"set\":true,\"lat\":%s,\"lon\":%s,\"name\":\"%s\"",
                          i ? "," : "", i, la, lo, p.name);
            if (zoned)
                n += snprintf(json + n, 1024 - (size_t)n, ",\"zone\":\"%s\",\"zone_named\":%s,\"tz\":\"%s\",\"tz_offset\":%ld,\"dst\":%s,\"exact\":%s",
                              iana, p.zone_named ? "true" : "false", orb_geo_zone_posix(p.zone), (long)off,
                              dst ? "true" : "false", exact ? "true" : "false");
            n += snprintf(json + n, 1024 - (size_t)n, "}");
        } else {
            n += snprintf(json + n, 1024 - (size_t)n, "%s{\"i\":%d,\"set\":false}", i ? "," : "", i);
        }
    }
    snprintf(json + n, 1024 - (size_t)n, "]}");
    const esp_err_t r = httpd_resp_sendstr(req, json);
    heap_caps_free(json);
    return r;
}

/* POST /api/v1/places/maps — the hub has written a place's maps to the card (radar-plan
 * §2.4): every app's cached level files are dropped and the maps gen moves, so the apps
 * re-open their views on the new files. */
static esp_err_t h_places_maps(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    orb_maps_bump();
    char b[48];
    snprintf(b, sizeof b, "{\"state\":\"refreshed\",\"maps_gen\":%lu}", (unsigned long)orb_maps_gen());
    return httpd_resp_sendstr(req, b);
}

static esp_err_t h_places_get(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    return places_reply(req, NULL);
}

static esp_err_t h_places_post(httpd_req_t *req)
{
    static char body[NET_PLACES_BODY_MAX + 1];
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    const int clen = (int)req->content_len;
    if (clen <= 0) {
        httpd_resp_set_status(req, "400 Bad Request");
        return httpd_resp_sendstr(req, "{\"error\":\"content-length required\",\"code\":\"content_length_required\"}");
    }
    if (clen > NET_PLACES_BODY_MAX) {
        httpd_resp_set_status(req, "413 Payload Too Large");
        return httpd_resp_sendstr(req, "{\"error\":\"body too large\",\"code\":\"body_too_large\"}");
    }
    int got = 0;
    while (got < clen) {
        const int r = httpd_req_recv(req, body + got, (size_t)(clen - got));
        if (r <= 0) {
            httpd_resp_set_status(req, "400 Bad Request");
            return httpd_resp_sendstr(req, "{\"error\":\"body read failed\",\"code\":\"body_read_failed\"}");
        }
        got += r;
    }
    body[got] = '\0';
    const size_t len = (size_t)got;

    const char *why = NULL;
    long idx = -1, clr = 0;
    if (!json_int(body, len, "i", &idx) || idx < 0 || idx >= ORB_PLACES_N) {
        why = "i (0-2) required";
    } else if (json_int(body, len, "clear", &clr) && clr) {
        why = orb_places_clear((int)idx);
    } else {
        int32_t la = 0, lo = 0;
        char name[ORB_GEO_PLACE_MAX], zone[ORB_HOME_ZONE_MAX] = "";
        bool has_name = false;
        if (!json_deg_e6(body, len, "lat", &la) || !json_deg_e6(body, len, "lon", &lo))
            why = "lat and lon required";
        for (const char *q = body; !why && *q; q++)        /* home's escape rule */
            if (*q == '\\') why = "no escapes";
        if (!why && json_find(body, len, "name")) {
            has_name = json_str(body, len, "name", name, sizeof name);
            if (!has_name) why = "name not a string, or too long";
        }
        if (!why && json_find(body, len, "zone") && !json_str(body, len, "zone", zone, sizeof zone))
            why = "zone not a string, or too long";
        if (!why) why = orb_places_set((int)idx, la, lo, has_name ? name : NULL, zone);
    }
    if (why) {
        ESP_LOGW(TAG, "places: refused (%s)", why);
        httpd_resp_set_status(req, "400 Bad Request");
        char b[112];
        err_why_json(b, sizeof b, why);
        return httpd_resp_sendstr(req, b);
    }
    return places_reply(req, clr ? "cleared" : "placed");
}

/* --------------------------------------------------------------------------
 * Sound — D39's owner settings and the bench door (docs/history/sound-plan.md §5).
 *
 * GET /api/v1/sound answers the settings plus the engine's own counters, so a bench
 * can read whether the codec came up, whether the amp is on, and how hard the loop
 * anchor is working. POST takes any subset of the setting keys: unlike config's tz
 * there is no one key that must be present, because every key here is optional and
 * a body naming none of them is refused as a request for nothing.
 * ------------------------------------------------------------------------ */
#define NET_SOUND_BODY_MAX 256

/* A JSON integer at `key` (or true/false as 1/0). False when the key is absent or
 * its value is neither. */
static bool json_int(const char *body, size_t len, const char *key, long *out)
{
    const char *v = json_find(body, len, key);
    if (!v) return false;
    if (!strncmp(v, "true", 4))  { *out = 1; return true; }
    if (!strncmp(v, "false", 5)) { *out = 0; return true; }
    char *end = NULL;
    const long n = strtol(v, &end, 10);
    if (end == v) return false;
    *out = n;
    return true;
}

#define SOUND_JSON_MAX 768   /* the GET body: settings, remembered hours, stats */
static esp_err_t sound_reply(httpd_req_t *req)
{
    orb_sound_cfg_t c;
    orb_sound_stats_t st;
    orb_sound_cfg_get(&c);
    orb_sound_stats(&st);
    /* PSRAM, per request: this file's static buffers are internal RAM, and the
     * board has none to spare (orb_sound.c's header comment has the measurement). */
    char *json = heap_caps_malloc(SOUND_JSON_MAX, MALLOC_CAP_SPIRAM);
    if (!json) {
        httpd_resp_set_status(req, "503 Service Unavailable");
        return httpd_resp_sendstr(req, "{\"error\":\"no memory\",\"code\":\"no_mem\"}");
    }
    const int n = snprintf(json, SOUND_JSON_MAX,
        "{\"ready\":%s,\"volume\":%u,\"tick\":%s,\"chimes\":%s,\"strikes\":%s,"
        "\"jumps\":%s,\"quiet_from\":%d,\"quiet_to\":%d,\"quiet_on\":%s,"
        "\"quiet_last_from\":%d,\"quiet_last_to\":%d,\"offset_ms\":%d,\"pattern\":%d,"
        "\"quiet_from_m\":%d,\"quiet_to_m\":%d,\"quiet_last_from_m\":%d,\"quiet_last_to_m\":%d,"
        "\"stats\":{\"blocks\":%lu,\"sent\":%lu,\"voices\":%lu,\"started\":%lu,"
        "\"nudges\":%lu,\"snaps\":%lu,\"loop_err\":%ld,\"pa\":%s,\"running\":%s}}",
        orb_sound_ready() ? "true" : "false", (unsigned)c.volume,
        c.tick ? "true" : "false", c.chimes ? "true" : "false",
        c.strikes ? "true" : "false", c.jumps ? "true" : "false",
        c.quiet_from, c.quiet_to, c.quiet_from >= 0 ? "true" : "false",
        c.quiet_last_from, c.quiet_last_to, c.offset_ms, c.pattern,
        c.quiet_from_m, c.quiet_to_m, c.quiet_last_from_m, c.quiet_last_to_m,
        (unsigned long)st.blocks, (unsigned long)st.sent, (unsigned long)st.voices,
        (unsigned long)st.started, (unsigned long)st.nudges, (unsigned long)st.snaps,
        (long)st.loop_err, st.pa_on ? "true" : "false", st.running ? "true" : "false");
    esp_err_t r;
    if (n < 0 || n >= SOUND_JSON_MAX) {
        httpd_resp_set_status(req, "500 Internal Server Error");
        r = httpd_resp_sendstr(req, "{\"error\":\"sound body too large\",\"code\":\"sound_too_large\"}");
    } else {
        r = httpd_resp_sendstr(req, json);
    }
    heap_caps_free(json);
    return r;
}

static esp_err_t h_sound_get(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    return sound_reply(req);
}

/* Read-until-content_len, as h_wifi_join documents: a body in two segments must not
 * parse as a shorter one. Returns the length, or -1 after answering the refusal. */
static int sound_body(httpd_req_t *req, char *body, size_t cap)
{
    const int clen = (int)req->content_len;
    if (clen < 0 || (size_t)clen > cap) {
        httpd_resp_set_status(req, clen < 0 ? "400 Bad Request" : "413 Payload Too Large");
        httpd_resp_sendstr(req, "{\"error\":\"body length\",\"code\":\"body_length\"}");
        return -1;
    }
    int got = 0;
    while (got < clen) {
        const int r = httpd_req_recv(req, body + got, (size_t)(clen - got));
        if (r <= 0) {
            httpd_resp_set_status(req, "400 Bad Request");
            httpd_resp_sendstr(req, "{\"error\":\"body read failed\",\"code\":\"body_read_failed\"}");
            return -1;
        }
        got += r;
    }
    body[got] = '\0';
    return got;
}

/* The refusal reply: `why` is fixed device prose, never client text, and its code is
 * ERR_WHY's (none for a sentence the table does not name: the bench's burst line). */
static esp_err_t sound_refuse(httpd_req_t *req, const char *why)
{
    const char *code = err_why_code(why);
    httpd_resp_set_status(req, "400 Bad Request");
    httpd_resp_sendstr_chunk(req, "{\"error\":\"");
    httpd_resp_sendstr_chunk(req, why);
    if (code) {
        httpd_resp_sendstr_chunk(req, "\",\"code\":\"");
        httpd_resp_sendstr_chunk(req, code);
    }
    httpd_resp_sendstr_chunk(req, "\"}");
    return httpd_resp_sendstr_chunk(req, NULL);
}

static esp_err_t h_sound_post(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    char *body = heap_caps_malloc(NET_SOUND_BODY_MAX + 1, MALLOC_CAP_SPIRAM);
    if (!body) return sound_refuse(req, "no memory");
    const int len = sound_body(req, body, NET_SOUND_BODY_MAX);
    if (len < 0) { heap_caps_free(body); return ESP_OK; }

    orb_sound_cfg_t c;
    orb_sound_cfg_get(&c);
    long v;
    int named = 0;
    if (json_int(body, (size_t)len, "volume", &v))     { c.volume = (uint8_t)(v < 0 ? 255 : v > 255 ? 255 : v); named++; }
    if (json_int(body, (size_t)len, "tick", &v))       { c.tick = v != 0; named++; }
    if (json_int(body, (size_t)len, "chimes", &v))     { c.chimes = v != 0; named++; }
    if (json_int(body, (size_t)len, "strikes", &v))    { c.strikes = v != 0; named++; }
    if (json_int(body, (size_t)len, "jumps", &v))      { c.jumps = v != 0; named++; }
    if (json_int(body, (size_t)len, "quiet_from", &v)) { c.quiet_from = (int8_t)(v < -1 || v > 23 ? 99 : v); named++; }
    if (json_int(body, (size_t)len, "quiet_to", &v))   { c.quiet_to = (int8_t)(v < -1 || v > 23 ? 99 : v); named++; }
    /* the half hours: 0 or 30, absent keeps :00 for an end named in hours alone */
    {
        const bool hf = json_int(body, (size_t)len, "quiet_from", &v), ht = json_int(body, (size_t)len, "quiet_to", &v);
        if (json_int(body, (size_t)len, "quiet_from_m", &v)) { c.quiet_from_m = (int8_t)(v == 0 || v == 30 ? v : 99); named++; }
        else if (hf) c.quiet_from_m = 0;
        if (json_int(body, (size_t)len, "quiet_to_m", &v))   { c.quiet_to_m = (int8_t)(v == 0 || v == 30 ? v : 99); named++; }
        else if (ht) c.quiet_to_m = 0;
    }
    if (json_int(body, (size_t)len, "offset_ms", &v))  { c.offset_ms = (int16_t)(v < 0 || v > 500 ? -1 : v); named++; }
    if (json_int(body, (size_t)len, "pattern", &v))    { c.pattern = (int8_t)(v < -1 || v > 4 ? 99 : v); named++; }
    /* docs/knob-edit-plan.md §1.3: on restores the last hours set, off keeps them; hours
     * named beside it win, so {"quiet_on":1,"quiet_from":21,"quiet_to":6} is one write. */
    if (json_int(body, (size_t)len, "quiet_on", &v)) {
        named++;
        if (!v) { c.quiet_from = -1; c.quiet_to = -1; }
        else if (c.quiet_from < 0) {
            c.quiet_from = c.quiet_last_from; c.quiet_to = c.quiet_last_to;
            c.quiet_from_m = c.quiet_last_from_m; c.quiet_to_m = c.quiet_last_to_m;
        }
    }
    heap_caps_free(body);
    const char *why = named ? orb_sound_cfg_set(&c) : "no sound setting in body";
    if (why) {
        ESP_LOGW(TAG, "sound: settings refused (%s)", why);
        return sound_refuse(req, why);
    }
    return sound_reply(req);
}

/* POST /api/v1/sound/test {"sound":"ding"|"tick"|"loop"} — the bench door: built-in
 * sounds that need no theme, so the codec, the amp and the loop anchor can be proved
 * on a board before any theme carries a sound. */
static esp_err_t h_sound_test(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    char *body = heap_caps_malloc(NET_SOUND_BODY_MAX + 1, MALLOC_CAP_SPIRAM);
    if (!body) return sound_refuse(req, "no memory");
    const int len = sound_body(req, body, NET_SOUND_BODY_MAX);
    if (len < 0) { heap_caps_free(body); return ESP_OK; }
    char which[16];
    const bool named = json_str(body, (size_t)len, "sound", which, sizeof which);
    heap_caps_free(body);
    const char *why = named ? orb_sound_test(which) : "no sound in body";
    if (why) return sound_refuse(req, why);
    return sound_reply(req);
}

/* ------------------------------------------------------------------------
 * GET/POST /api/v1/units — the orb's units (weather-plan §2.1), the one
 * setting every app reads for temperature, speed and distance.
 *
 * GET answers {"temp":"c","speed":"kmh","dist":"km","gen":N}. POST takes any
 * subset of the three keys, sound's rule: a key left out keeps its value, a
 * value outside the list is refused whole (nothing is stored), and a body
 * naming none of them is refused as a request for nothing. The keys are the
 * fixed list in orb_units.c, so the echo never carries client text.
 * ------------------------------------------------------------------------ */
static esp_err_t units_reply(httpd_req_t *req)
{
    orb_units_t u;
    orb_units_get(&u);
    char json[136];
    snprintf(json, sizeof json, "{\"temp\":\"%s\",\"speed\":\"%s\",\"dist\":\"%s\",\"time\":\"%s\",\"pressure\":\"%s\",\"gen\":%lu}",
             orb_units_key(ORB_UNITS_TEMP, u.temp), orb_units_key(ORB_UNITS_SPEED, u.speed),
             orb_units_key(ORB_UNITS_DIST, u.dist), orb_units_key(ORB_UNITS_TIME, u.time),
             orb_units_key(ORB_UNITS_PRESSURE, u.pressure), (unsigned long)orb_units_gen());
    return httpd_resp_sendstr(req, json);
}

static esp_err_t h_units_get(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    return units_reply(req);
}

static esp_err_t h_units_post(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    char *body = heap_caps_malloc(NET_SOUND_BODY_MAX + 1, MALLOC_CAP_SPIRAM);
    if (!body) return sound_refuse(req, "no memory");
    const int len = sound_body(req, body, NET_SOUND_BODY_MAX);
    if (len < 0) { heap_caps_free(body); return ESP_OK; }
    static const char *const KEY[ORB_UNITS_KINDS] = { "temp", "speed", "dist", "time", "pressure" };
    orb_units_t u;
    orb_units_get(&u);
    uint8_t *field[ORB_UNITS_KINDS] = { &u.temp, &u.speed, &u.dist, &u.time, &u.pressure };
    int named = 0;
    for (int k = 0; k < ORB_UNITS_KINDS; k++) {
        char v[8];
        const bool got = json_str(body, (size_t)len, KEY[k], v, sizeof v);
        const int x = got ? orb_units_parse(k, v) : -1;
        if (x < 0 && (got || json_find(body, (size_t)len, KEY[k]))) {
            heap_caps_free(body);
            return sound_refuse(req, "unknown unit");
        }
        if (x < 0) continue;
        *field[k] = (uint8_t)x;
        named++;
    }
    heap_caps_free(body);
    const char *why = named ? orb_units_set(&u) : "no unit in body";
    if (why) {
        ESP_LOGW(TAG, "units: refused (%s)", why);
        return sound_refuse(req, why);
    }
    return units_reply(req);
}

/* ------------------------------------------------------------------------
 * GET/POST /api/v1/display — the dial's DISPLAY page on the LAN (app-platform-plan
 * §67): dim after idle on or off, and the idle timeout. GET answers
 * {"dim":1,"timeout_s":600}. POST takes either key or both, sound's rule: a key left
 * out keeps its value, ints for the switch (0/1), and the timeout is clamped by
 * idle_dim the way the dial's editor is. A body naming neither is refused.
 * ------------------------------------------------------------------------ */
static esp_err_t display_reply(httpd_req_t *req)
{
    char out[96];
    snprintf(out, sizeof out, "{\"dim\":%d,\"timeout_s\":%lu,\"lit_pct\":%u,\"dim_pct\":%u}",
             idle_dim_enabled() ? 1 : 0, (unsigned long)idle_dim_timeout_s(),
             (unsigned)idle_dim_user_level(), (unsigned)idle_dim_dim_level());
    return httpd_resp_sendstr(req, out);
}

static esp_err_t h_display_get(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    return display_reply(req);
}

static esp_err_t h_display_post(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    char *body = heap_caps_malloc(NET_SOUND_BODY_MAX + 1, MALLOC_CAP_SPIRAM);
    if (!body) return sound_refuse(req, "no memory");
    const int len = sound_body(req, body, NET_SOUND_BODY_MAX);
    if (len < 0) { heap_caps_free(body); return ESP_OK; }
    long dim = -1, to = -1, lp = -1, dp = -1;
    const bool has_dim = json_int(body, (size_t)len, "dim", &dim);
    const bool has_to  = json_int(body, (size_t)len, "timeout_s", &to);
    const bool has_lp  = json_int(body, (size_t)len, "lit_pct", &lp);   /* the owner's two levels */
    const bool has_dp  = json_int(body, (size_t)len, "dim_pct", &dp);
    heap_caps_free(body);
    if (!has_dim && !has_to && !has_lp && !has_dp) return sound_refuse(req, "no display setting in body");
    if (has_to && to <= 0) return sound_refuse(req, "timeout_s must be positive");
    if (has_lp && (lp < (long)IDLE_DIM_LIT_MIN || lp > 100))
        return sound_refuse(req, "lit_pct runs 5 to 100");
    if (has_dp && (dp < 0 || dp > 100)) return sound_refuse(req, "dim_pct runs 0 to 100");
    if (has_lp) idle_dim_set_user_level((uint8_t)lp);
    if (has_dp) idle_dim_set_dim_level((uint8_t)dp);
    if (has_dim) idle_dim_set_enabled(dim != 0);
    if (has_to)  idle_dim_set_timeout_s(idle_dim_clamp_timeout_s((uint32_t)to));
    return display_reply(req);
}

/* POST /api/v1/name {"name":"Hall Clock"} — {"name":""} clears it.
 *
 * A separate endpoint rather than a second key on /api/v1/config, and the reason
 * is the contract that endpoint documents: NET_CONFIG_BODY_MAX is 128 sized for
 * {"tz":"…"} and nothing else, and the handler answers 400 "no tz in body" when
 * the key is absent, because silently accepting a tz-less body would turn a
 * client bug into a no-op the page then reports as saved. Adding a second key
 * means reworking that rule — a name-only body is valid, so the handler would
 * have to demand "at least one of the two" and the frame would have to grow for
 * both values at once. That is a larger change to a handler whose sizing is
 * already tight, to buy a request that saves a round trip nobody needs: setting
 * a name and a zone together happens once, during onboarding, and the join body
 * already carries both.
 *
 * Read-until-content_len for the reason h_wifi_join documents in full: a body
 * that arrived in two segments would otherwise parse as truncated, and here the
 * cost of that is storing half a name or clearing one that was meant to be kept. */
static esp_err_t h_name_post(httpd_req_t *req)
{
    static char body[NET_NAME_BODY_MAX + 1];

    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");

    const int clen = (int)req->content_len;
    if (clen < 0) {
        httpd_resp_set_status(req, "400 Bad Request");
        return httpd_resp_sendstr(req, "{\"error\":\"content-length required\",\"code\":\"content_length_required\"}");
    }
    if (clen > NET_NAME_BODY_MAX) {
        httpd_resp_set_status(req, "413 Payload Too Large");
        return httpd_resp_sendstr(req, "{\"error\":\"body too large\",\"code\":\"body_too_large\"}");
    }
    int got = 0;
    while (got < clen) {
        const int r = httpd_req_recv(req, body + got, (size_t)(clen - got));
        if (r <= 0) {
            httpd_resp_set_status(req, "400 Bad Request");
            return httpd_resp_sendstr(req, "{\"error\":\"body read failed\",\"code\":\"body_read_failed\"}");
        }
        got += r;
    }
    body[got] = '\0';
    const size_t len = (size_t)got;

    /* Unlike config's tz, a body WITHOUT the key is a real request that means
     * nothing: name is one field of several a client may be setting, and an
     * absent key is "leave the name alone". {} therefore answers 200 with the
     * name it already had. That is the opposite of h_config_post's rule, and the
     * two disagree on purpose — there, tz is the only setting the endpoint owns,
     * so a body missing it can only be a broken client. */
    char name[NET_NAME_MAX + 1];
    bool present = false;
    const char *why = name_body_value(body, len, name, sizeof(name), &present);
    if (!why && present) why = net_name_set(name);
    if (why) {
        /* The reason stays in the log, as config does: it is device-side prose
         * about a value the client controls, and putting it in the reply invites a
         * caller to render attacker-chosen text. The 400 is the contract. */
        ESP_LOGW(TAG, "name: rejected (%s)", why);
        httpd_resp_set_status(req, "400 Bad Request");
        return httpd_resp_sendstr(req, "{\"error\":\"name rejected\",\"code\":\"name_rejected\"}");
    }

    /* Reports the EFFECT rather than the request, by the same rule as
     * h_config_post: s_name is what net_name_set() left in RAM after validation
     * and after the clear branch, so a request the device silently degraded comes
     * back degraded instead of echoing what was sent. s_name needs no escaping
     * for the reason given at its /api/v1/status echo. */
    static char resp[80];
    const int n = snprintf(resp, sizeof(resp), "{\"state\":\"named\",\"name\":\"%s\"}", s_name);
    if (n < 0 || (size_t)n >= sizeof(resp))
        return httpd_resp_sendstr(req, "{\"state\":\"named\"}");
    return httpd_resp_sendstr(req, resp);
}

/* Scan is ASYNC, and this state machine is why it has to be. The original
 * called esp_wifi_scan_start(..., block=true) inside the handler, and httpd
 * has ONE worker task: a full-channel scan holds that worker 5-10 s, and while
 * it did, the config page's status poll and its /api/v1/config timezone fetch
 * queued behind it and never landed inside the captive-portal webview's
 * patience. Observed on a phone as: shell loads, state stuck at "loading…",
 * no network list, empty timezone dropdown. Sequential curl from a bench
 * cannot reproduce that — a browser fires its first three requests in
 * parallel, one of which takes seconds.
 *
 * Protocol: GET /api/v1/wifi/scan starts a scan when none is live and answers
 * {"status":"scanning"} (HTTP 200, so the page's shared fetch helper treats it
 * as a reply, not an error) until the radio task has drained the driver and
 * rendered s_scan_json. "?fresh=1" — the Rescan button — re-arms from any
 * settled state. The result is cached until the next re-arm: a page reload or
 * a second tab gets the last table instantly instead of paying for a scan.
 * Capped at 12 networks both to bound the reply and because that is all a
 * 466x466 screen can list. */
#define SCAN_MAX_NETWORKS 12
#define SCAN_FETCH_MAX    40   /* records drained looking for distinct SSIDs */
#define SCAN_TIMEOUT_US   ((int64_t)20 * 1000000)
                             /* a scan that never reports done is failed here;
                              * 20 s exceeds a full-channel active scan plus
                              * queue latency, and a late SCAN_DONE is still
                              * drained — see scan_collect's non-SCANNING guard */

enum { SCAN_IDLE = 0, SCAN_SCANNING, SCAN_READY, SCAN_FAILED, SCAN_BUSY };
/* Cross-task: httpd arms SCANNING/IDLE, the radio task settles it to
 * READY/FAILED/BUSY. Every transition is a single store into this volatile
 * int, and s_scan_json is only READ while the state says READY — all buffer
 * writes happen strictly earlier, inside the SCANNING window — so a reader
 * sees one settled state or the next, never a half-built reply. */
static volatile int s_scan_state = SCAN_IDLE;
static int64_t      s_scan_t0_us;   /* when the live scan was armed */
/* BF1 §2.2: the decisions live in s_scan_core, declared with the scan prototypes above. */

/* True while a scan this door armed is still on the air. The scan route answers
 * "scanning" at once and the radio keeps sweeping channels after the reply, so
 * the hub's one-request-at-a-time lane does not keep a big body off the air
 * during it. A preview streamed into that window queued ~5.7 KB of TCP send
 * buffer the radio could not drain, and the unsent bytes pinned the internal RAM
 * the radio's own TX buffers needed: largest block 1.5 KB for ~110 s, every
 * preview after it torn (bench, orb-A, 2026-10-31 11:28, heap_watch capture).
 * The big-body doors answer 503 instead; the scan ends in a few seconds. */
static bool scan_on_air(void)
{
    return s_scan_state == SCAN_SCANNING &&
           esp_timer_get_time() - s_scan_t0_us <= SCAN_TIMEOUT_US;
}

/* Arm a big-body door's socket to abort, not close, when httpd drops it after
 * a torn send. A plain close keeps the unsent tail queued in lwIP and retries
 * it for minutes, and that tail is internal RAM (the 2026-10-31 capture: ~5.7 KB
 * held ~110 s after the handler had already given up). SO_LINGER {1, 0} makes
 * the close an RST, which frees the pcb and its queue on the spot. Only for a
 * stream that has already failed: on a whole response it would cut the tail
 * the peer has not acked yet. */
/* §67.10: a stalled peer must not pin internal RAM. A phone that locked or left mid-reply
 * stops acking; what httpd queued for it sits in lwIP's send buffer, in internal RAM, and a
 * normal close keeps it there while TCP retries for minutes. Three phones and a laptop did
 * this to Gold (2026-11-17): ~17 KB pinned, no room for a full-size frame, every page load
 * hung and 1400 B pings died while 56 B ones passed. So a send that times out arms
 * abort-on-close on its socket: the close httpd makes next resets the peer and frees the
 * data at once. Only a stalled send arms it, never a normal close, so a client that asked
 * for Connection: close still gets the end of its reply. */
extern int httpd_default_send(httpd_handle_t hd, int sockfd, const char *buf, size_t buf_len, int flags);
/* The session table's size (net_start_httpd says why 5); net_sock_open's readout compares
 * against it. */
#define NET_HTTPD_MAX_SOCKETS 5
/* Gold bench F34 (owner, 2026-11-23): a large original from the gallery failed mid-file now
 * and then ("error in send : 11", then "uri handler execution failed") while the page's own
 * thumbnails were in flight, and the browser's retry always got it. One send window of 2 s
 * with no byte taken is the radio's and the RAM's backpressure as often as a gone peer: on a
 * busy board the TX buffers the radio needs come back in a beat. So a send that took nothing
 * for one window is asked again, on the same bytes, up to NET_SEND_STALL_WAITS more windows,
 * while the socket reports no error. The retry is exact: lwIP's send returns a partial count
 * when a window ends after some bytes went, so a timeout means none of this slice was taken,
 * and httpd_send_all resends nothing twice. A peer that has really stopped still ends here,
 * after (1 + NET_SEND_STALL_WAITS) windows — 6 s, under the hub's 8 s control dial — and its
 * close resets it as before. */
#define NET_SEND_STALL_WAITS 2
static volatile uint32_t s_send_stalls;
static int net_send(httpd_handle_t hd, int fd, const char *buf, size_t len, int flags)
{
    int r = httpd_default_send(hd, fd, buf, len, flags);
    for (int wait = 1; r == HTTPD_SOCK_ERR_TIMEOUT && wait <= NET_SEND_STALL_WAITS; wait++) {
        int soerr = 0;
        socklen_t sl = sizeof soerr;
        if (getsockopt(fd, SOL_SOCKET, SO_ERROR, &soerr, &sl) != 0 || soerr != 0)
            break;                               /* the socket itself failed: no wait helps */
        ESP_LOGW(TAG, "httpd: a send on fd %d took no bytes for a window; asking again (%d of %d)",
                 fd, wait, NET_SEND_STALL_WAITS);
        r = httpd_default_send(hd, fd, buf, len, flags);
    }
    if (r == HTTPD_SOCK_ERR_TIMEOUT) {
        const struct linger lg = { .l_onoff = 1, .l_linger = 0 };
        (void)setsockopt(fd, SOL_SOCKET, SO_LINGER, &lg, sizeof lg);
        s_send_stalls++;
        /* F8: name each one, so a reset the bench sees lines up with a console line */
        ESP_LOGW(TAG, "httpd: a send on fd %d timed out; its close resets the peer (%u so far)",
                 fd, (unsigned)s_send_stalls);
    }
    return r;
}
/* F8 item 3's readout (/api/v1/log's "# net:" line): how full the session table has been.
 * With lru_purge_enable, a connection that arrives to a full table makes httpd close the
 * least recently used session, and lwIP answers the close of a session whose request was
 * never read with an RST (tcp_close_shutdown's "not all data received"). So "the table was
 * full" is the precondition of one kind of connection reset this firmware causes, and a
 * stalled send (s_send_stalls, abort-on-close above) is the other. Counted here, on the
 * httpd task, at every accept: the new session is already in the table. */
static uint32_t s_sess_opens;          /* sessions accepted since boot */
static uint8_t  s_sess_peak;           /* most sessions open at once */
static uint32_t s_sess_full;           /* accepts that left the table full: the next one purges */
static int64_t  s_sess_full_logged_us; /* the full-table line, at most every 10 s */

static esp_err_t net_sock_open(httpd_handle_t hd, int fd)
{
    int    fds[8];
    size_t n = sizeof fds / sizeof fds[0];
    s_sess_opens++;
    if (httpd_get_client_list(hd, &n, fds) == ESP_OK) {
        if (n > s_sess_peak) s_sess_peak = (uint8_t)n;
        if (n >= NET_HTTPD_MAX_SOCKETS) {
            s_sess_full++;
            const int64_t now = esp_timer_get_time();
            if (!s_sess_full_logged_us || now - s_sess_full_logged_us > 10000000) {
                s_sess_full_logged_us = now;
                ESP_LOGW(TAG, "httpd: %u of %u sessions open — the next connection closes the "
                              "least recently used one (%u full-table accepts so far)",
                         (unsigned)n, (unsigned)NET_HTTPD_MAX_SOCKETS, (unsigned)s_sess_full);
            }
        }
    }
    return httpd_sess_set_send_override(hd, fd, net_send);
}

static void sock_abort_on_close(httpd_req_t *req)
{
    const int fd = httpd_req_to_sockfd(req);
    const struct linger lg = { .l_onoff = 1, .l_linger = 0 };
    if (fd >= 0 && setsockopt(fd, SOL_SOCKET, SO_LINGER, &lg, sizeof lg) != 0)
        ESP_LOGW(TAG, "abort-on-close not armed on fd %d (errno %d)", fd, errno);
}

/* A neighbor's SSID is untrusted bytes straight from the air, and an SSID
 * containing a double quote or backslash would corrupt (or be a small injection
 * into) the JSON we hand the browser. Those characters are pathological in real
 * SSIDs, so neutralising them in place is cheaper and safer than an escaping
 * pass over the whole reply. */
static void ssid_sanitize(char *ssid, size_t cap)
{
    for (size_t i = 0; i < cap && ssid[i]; i++) {
        const unsigned char c = (unsigned char)ssid[i];
        if (c == '"' || c == '\\' || c < 0x20 || c == 0x7f) ssid[i] = '.';
    }
}

typedef struct { char ssid[NET_SSID_MAX + 1]; int rssi; uint8_t ch; bool open; } scan_e_t;

/* --------------------------------------------------------------------------
 * Wired provisioning door (Path 2): read one credential line off the USB
 * Serial/JTAG stdin and apply it, for a hub that is wired-only and so has no
 * route to the AP's 192.168.4.1. The console's write side was always used; the
 * read side (host byte -> fgets(stdin) in the running app) was proven on the
 * bench 2026-10-12 before this landed. Runs ONLY while s_provisioning at boot.
 *
 * One line, \n-terminated:   PROV <hex-ssid> <hex-pass>
 * Each field is hex of the raw bytes; "-" means empty. Hex carries any byte
 * without a delimiter collision, so a credential is never truncated by an
 * unexpected character. The line carries the network and nothing else: the
 * clock's zone comes from the home location, which the hub sets over the LAN
 * once the orb has joined (POST /api/v1/home). A third field is refused, so a
 * hub that still sends a zone hears a NAK instead of a silent drop.
 * ------------------------------------------------------------------------ */
static int hexnib(int c)
{
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

/* Decode hex src[0..n) into out, NUL-terminated; "-" decodes to empty. Returns
 * the byte count, or -1 on a bad nibble or if it will not fit (caller rejects
 * the whole line — never truncates). */
static int prov_hex(const char *src, size_t n, char *out, size_t cap)
{
    if (n == 1 && src[0] == '-') { out[0] = '\0'; return 0; }
    if (n % 2 != 0) return -1;
    const size_t len = n / 2;
    if (len + 1 > cap) return -1;
    for (size_t i = 0; i < len; i++) {
        const int hi = hexnib((unsigned char)src[2 * i]);
        const int lo = hexnib((unsigned char)src[2 * i + 1]);
        if (hi < 0 || lo < 0) return -1;
        out[i] = (char)((hi << 4) | lo);
    }
    out[len] = '\0';
    return (int)len;
}

/* Classify this orb's serial state for the hub: (b) unconfigured — the provisioning
 * branch, no usable credential; (c-ap) configured but AP-isolated; (c-sta) configured
 * and a station. (a) — a bare ESP32-S3 running no gorb-os — is not this device's to
 * report: the hub infers it from a chip that answers the ROM and then prints no gorb-os
 * boot banner (see esprom.ParseAppInfo). */
static const char *orb_state_token(void)
{
    if (s_provisioning)         return "b";
    return "c-sta";
}

/* One serial line, dispatched. Returns true when the verb is owned here (handled,
 * caller reads the next line) and false only for PROV, whose operand is a credential
 * pair that belongs with net_post_join in the reader itself. The verb ends at the
 * first space; the operand, if any, is the text after it. Hex operands match PROV's
 * convention exactly (see prov_hex): "-" is empty, any odd length or bad nibble is a
 * rejected line, never a truncated value. */
static bool dispatch_serial_cmd(char *line, size_t vlen)
{
    /* One space-separated verb, then either a hex operand or a literal guard. */
    char *operand = (vlen < strlen(line)) ? line + vlen + 1 : line + vlen;

    if (vlen == 4 && !memcmp(line, "NAME", 4)) {
        char name[NET_NAME_MAX + 1];
        if (prov_hex(operand, strlen(operand), name, sizeof(name)) < 0) {
            ESP_LOGW(TAG, "name: rejected (bad hex)");
            ESP_LOGI(TAG, "NAME-NAK bad-hex");
            return true;
        }
        const char *why = net_name_set(name);   /* net_name_set validates first */
        if (why) {
            ESP_LOGW(TAG, "name: refused (%s)", why);
            ESP_LOGI(TAG, "NAME-NAK %s", why);
        } else {
            ESP_LOGI(TAG, "NAME-ACK %s", s_name[0] ? s_name : "(cleared)");
        }
        return true;
    }

    if (vlen == 4 && !memcmp(line, "SCAN", 4)) {
        s_serial_scan_wanted = true;            /* the mirror owes one PROVSCAN-END */
        /* Post the ARMED scan, not the bare one: scan_collect() prints nothing for
         * a scan nobody armed, so the bare post read as eight SCAN-ARMED lines and
         * no ack (bench, 2026-10-15). What BF1 §2.2 changed about
         * this verb is what the armed post now decides: scan_boot_begin() asks the
         * core, which starts, or defers with PROVSCAN-BUSY and starts within 8 s,
         * or leaves a scan already on the air alone — and which owes exactly one
         * PROVSCAN line for this request, in all cases, inside 15 s. */
        net_post(NET_CMD_SCAN_BOOT, 0);
        ESP_LOGI(TAG, "SCAN-ARMED");
        return true;
    }

    if (vlen == 4 && !memcmp(line, "MODE", 4)) {
        char mode[NET_MODE_MAX + 1];
        if (prov_hex(operand, strlen(operand), mode, sizeof(mode)) < 0) {
            ESP_LOGW(TAG, "mode: rejected (bad hex)");
            ESP_LOGI(TAG, "MODE-NAK bad-hex");
            return true;
        }
        const char *why = net_mode_set(mode);
        if (why) {
            ESP_LOGW(TAG, "mode: refused (%s)", why);
            ESP_LOGI(TAG, "MODE-NAK %s", why);
            return true;
        }
        ESP_LOGI(TAG, "MODE-ACK rebooting into %s", s_mode[0] ? "AP-isolated" : "station");
        orb_svc_note_clean_reboot();            /* a commanded reboot, not a crash */
        vTaskDelay(pdMS_TO_TICKS(300));         /* let the ack reach the host first */
        orb_restart_note("serial MODE");
        esp_restart();
        return true;                            /* unreachable */
    }

    /* Factory-reset, the whole device. The literal ALL guard is deliberate: a stray
     * line on an open console must never wipe a working device, so the destructive
     * verb is un-shoutable-by-accident — and ALL is the scope it earns. Everything in
     * both NVS partitions goes (see net_factory_reset): credentials, tz, name, mode,
     * the theme choice, the app grants, every per-app setting and secret, the fault
     * ledger and the idle-dim timeout. The ack is therefore final — no door reopens
     * this state, because the orb comes back as the unconfigured provisioning AP it
     * was the day it was flashed — named only by the default word the reset itself
     * writes back, "The Orb", until a new owner says otherwise.
     *
     * Since 2026-10-27 the serial door does not run the erase itself: the verb
     * lands on the radio task, whose 3 KB stack is measured too small for a
     * double nvs_flash_erase, and the ack promise survives the deferral intact —
     * the intent rides RTC memory and the wipe happens at the top of the very
     * next boot, before any allocation can make it tight. RESET-PART can now only
     * be reported by the boot that applied it (the console says so plainly); the
     * ack from this door is a promise the next boot is equipped to keep.
     * D36 (§0.11) is untouched: every installed row still comes back present, off,
     * one toggle press away — that is the erase's own behaviour, wherever it runs. */
    if (vlen == 5 && !memcmp(line, "RESET", 5)) {
        if (strcmp(operand, "ALL") != 0) {
            ESP_LOGW(TAG, "reset: refused (say 'RESET ALL' to erase)");
            ESP_LOGI(TAG, "RESET-NAK need-ALL");
            return true;
        }
        s_reset_all_intent = RESET_ALL_INTENT_MAGIC;
        ESP_LOGI(TAG, "RESET-ACK rebooting unconfigured");
        orb_svc_note_clean_reboot();
        vTaskDelay(pdMS_TO_TICKS(300));
        orb_restart_note("serial RESET ALL");
        esp_restart();
        return true;                            /* unreachable */
    }

    if (vlen == 6 && !memcmp(line, "SDWIPE", 6)) {
        /* sdw-design §2: the site's /setup and Orb Manager's erase ask, over the cable. The
         * same card as the setup page's button, and only in a setup boot; the cable alone
         * is not enough (ruling 6), so the answer here is WAIT and the knob decides — the
         * glass prints SDWIPE-ACK confirmed / SDWIPE-NAK declined|expired when it does.
         * R6: `SDWIPE fresh` needs no press only on the boot right after a full chip erase. */
        ESP_LOGI(TAG, "%s", orb_sdw_serial_answer(s_setup_boot, vlen < strlen(line) ? operand : NULL));
        return true;
    }

    if (vlen == 4 && !memcmp(line, "PING", 4)) {
        /* The stamp travels with the ack so a hub with only a lead learns the
         * running version without a reboot-probe: esp_app_get_description is the
         * same RAM read h_status answers from. fw= keys it so an older parser
         * that only grep'd the state token keeps working. */
        ESP_LOGI(TAG, "ORB-PING %s fw=%s", orb_state_token(),
                 esp_app_get_description()->version);
        return true;
    }

    if (vlen == 4 && !memcmp(line, "INFO", 4)) {
        /* BF §4: what is on this orb, so /setup can offer keep or wipe before it writes. RAM
         * facts only (the boot already loaded each one): no flash read, no secret, no name. A
         * setup boot never mounts the card, so sd=0 there and the reader treats it as unknown.
         * v1.9.16d W8a: apps= is the installed card apps (what Orb Manager lists), never
         * orb_app_rows(): that span counts the compiled rows too, and the site's /setup read a
         * wiped orb as "11 apps". */
        uint8_t mac[6] = { 0 };
        char info[ORB_INFO_LINE_MAX + 1];
        const bool sd = !s_setup_boot && orb_sd_mounted();
        const int themes = sd ? orb_theme_scan_counted() : 0;
        if (esp_read_mac(mac, ESP_MAC_BASE) == ESP_OK &&
            orb_info_line(info, sizeof info, s_creds_stored, orb_claim_linked(),
                          themes > 0 ? (uint32_t)themes : 0, (uint32_t)orb_app_card_count(), sd, mac) > 0)
            ESP_LOGI(TAG, "%s", info);
        else
            ESP_LOGW(TAG, "info: the line could not be made");
        return true;
    }

    if (vlen == 3 && !memcmp(line, "LOC", 3)) {
        /* v1.9.8 (orb-os-net docs/specs/setup-location-verb.md): /setup's Location step, in a
         * setup boot and on the dial alike. The place is stored by orb_home_set, the call POST
         * /api/v1/home makes: the same validation, the city list's name, the zone table key
         * whose IANA name the browser gave (else the nearest city's zone), persisted before the
         * answer. No secret, no network. */
        int32_t la = 0, lo = 0;
        char zone[ORB_LOC_ZONE_MAX + 1];
        const char *nak = orb_loc_parse(operand, &la, &lo, zone, sizeof zone);
        if (!nak) {
            const int zi = zone[0] ? orb_net_tz_find_iana(zone) : -1;
            const char *why = orb_home_set(la, lo, NULL, zi >= 0 ? orb_net_tz_key(zi) : NULL,
                                           zone[0] ? zone : NULL);
            if (why) ESP_LOGW(TAG, "loc: refused (%s)", why);
            nak = orb_loc_why_word(why);
        }
        if (nak) ESP_LOGI(TAG, "LOC-NAK %s", nak);
        else ESP_LOGI(TAG, "LOC-ACK");
        return true;
    }

    if (vlen == 4 && !memcmp(line, "PROV", 4)) {
        /* The verb runs on the radio task, not in the reader loop, like every
         * serial verb: the reader must never touch flash (see s_serial_line). */
        size_t n = strlen(line);
        if (n < 5 || memcmp(line, "PROV ", 5) != 0) return true;   /* not our token */
        char *save = NULL;
        char *f_ssid = strtok_r(line + 5, " ", &save);
        char *f_pass = strtok_r(NULL, " ", &save);
        if (!f_ssid) return true;
        if (strtok_r(NULL, " ", &save)) {
            /* The zone field is gone: the home location sets the zone. */
            ESP_LOGW(TAG, "prov: rejected (a third field; PROV is <ssid> <pass>)");
            ESP_LOGI(TAG, "PROV-NAK fields");
            return true;
        }

        char ssid[NET_SSID_MAX + 1];
        char pass[NET_PASS_MAX + 1];
        if (prov_hex(f_ssid, strlen(f_ssid), ssid, sizeof(ssid)) <= 0) {
            ESP_LOGW(TAG, "prov: rejected (bad/empty ssid)"); return true;
        }
        const char *p_raw = f_pass ? f_pass : "-";
        if (prov_hex(p_raw, strlen(p_raw), pass, sizeof(pass)) < 0) {
            ESP_LOGW(TAG, "prov: rejected (bad pass)"); return true;
        }

        ESP_LOGI(TAG, "prov: received ssid=\"%s\" pass=%s", ssid, pass[0] ? "(set)" : "(none)");

        /* WM: on a running orb this join is a TRY — the same credential table and the
         * same busy door as the API, in the console's vocabulary. A bare `PROV ssid`
         * (no pass, or the "-" placeholder) is an open network, tried like any other:
         * it is kept only if it gives the orb an address. The setup boot
         * keeps today's write-a-lease-vouches-for-it semantics untouched — it has no
         * stored network to be the old one, so there is nothing for the try to return
         * to, and the door for a first network must stay open. */
        if (!s_setup_boot && s_wtry_mu) {
            const char *cwhy = orb_wtry_creds_why(ssid, pass);
            if (cwhy) {
                ESP_LOGW(TAG, "prov: refused (%s)", cwhy);
                ESP_LOGI(TAG, "PROV-NAK %s", cwhy[0] == 's' ? "ssid" : "pass");
                return true;
            }
            bool busy = false;
            xSemaphoreTake(s_wtry_mu, portMAX_DELAY);
            busy = orb_wtry_busy(&s_wtry);
            if (!busy)
                orb_wtry_start(&s_wtry, ssid, s_creds_ssid, wtry_now_ms());
            xSemaphoreGive(s_wtry_mu);
            if (!busy) net_post(NET_CMD_WTRY_LOG, 0);   /* the `trying` line, on the net task */
            if (busy) {
                /* This line is the refusal the page's poll would show; the console shows
                 * it instead, and the hub's driver retries nothing until TRY says so. */
                ESP_LOGW(TAG, "prov: refused (already trying a network)");
                ESP_LOGI(TAG, "PROV-NAK trying");
                return true;
            }
            s_assoc_fails = 0;   /* a human just chose this network: reset the ladder */
            ESP_LOGI(TAG, "PROV-ACK");   /* the hub's round-trip confirmation token */
            if (!net_post_join(ssid, pass, true)) {
                /* Apply it from here anyway; do NOT commit, which is the whole point of the
                 * try and costs nothing here: the pair stays pending in RAM, and the 30 s
                 * timer — armed below like every other try — is what answers for a dead
                 * radio task by putting the old network back. */
                ESP_LOGW(TAG, "prov: no radio queue — applying from this task");
                const esp_err_t e = net_apply_sta_config(ssid, pass);
                if (e != ESP_OK) ESP_LOGE(TAG, "prov: join(%s) failed: %s", ssid, esp_err_to_name(e));
            }
            arm_oneshot(s_wtry_timer, ORB_WTRY_LIMIT_MS / 1000, "wifi-try");
            return true;
        }

        /* NOT persisted here. The pair waits in the radio task's pending buffer
         * (see s_pend_ssid) until a lease proves it, and only then reaches NVS —
         * h_wifi_join() does the same. The previous behaviour, writing here, is how
         * one mistyped passphrase on a working device took the device off its own
         * network. */
        s_assoc_fails = 0;   /* a human just chose this network: reset the ladder */

        ESP_LOGI(TAG, "PROV-ACK");   /* the hub's round-trip confirmation token */
        if (!net_post_join(ssid, pass, true)) {
            /* No queue means no radio task, so nothing can hold the pair or commit
             * it on a lease. This degenerate path (bring-up OOM) keeps the old
             * write-first behaviour: a lost credential beats a lost join. */
            ESP_LOGW(TAG, "prov: no radio queue — applying from this task");
            creds_commit(ssid, pass);
            const esp_err_t e = net_apply_sta_config(ssid, pass);
            if (e != ESP_OK) ESP_LOGE(TAG, "prov: join(%s) failed: %s", ssid, esp_err_to_name(e));
        }
        return true;
    }

    if (vlen == 3 && !memcmp(line, "TRY", 3)) {
        /* WM (§2.4): the try on one line — the exact bytes GET /api/v1/wifi/try serves,
         * for the bench and for a hub that has not learned the route yet. No operand:
         * a TRY that CHANGED something would be a join, and the join door has rules. */
        char js[ORB_WTRY_JSON_CAP];
        int n = -1;
        if (s_wtry_mu) {
            xSemaphoreTake(s_wtry_mu, portMAX_DELAY);
            n = orb_wtry_json(&s_wtry, wtry_now_ms(), js, sizeof js);
            xSemaphoreGive(s_wtry_mu);
        }
        if (n >= 0) ESP_LOGI(TAG, "TRY-STATE %s", js);
        else        ESP_LOGW(TAG, "try: state unavailable");
        return true;
    }

    if (vlen == 4 && !memcmp(line, "PAIR", 4)) {
        /* K2 (design §3, ruling 53): the cable is the proof. No code, no knob
         * press, no glass — the board that accepts a line on its own console has
         * a person holding it, and that person's new caller goes straight into
         * the list the next request is checked against. Every buffer static:
         * this runs on the serial reader's small stack. */
        EXT_RAM_BSS_ATTR static char pname[ORB_AUTH_NAME_MAX + 1];   /* PSRAM (F2): CPU-only */
        EXT_RAM_BSS_ATTR static char pid[17], psec[65];
        if (prov_hex(operand, strlen(operand), pname, sizeof(pname)) < 0) {
            ESP_LOGW(TAG, "pair: rejected (bad hex)");
            ESP_LOGI(TAG, "PAIR-NAK bad-hex");
            return true;
        }
        if (s_auth_mu == NULL) {          /* §9: no core, no pairing — the door says which */
            ESP_LOGI(TAG, "PAIR-NAK unready");
            return true;
        }
        xSemaphoreTake(s_auth_mu, portMAX_DELAY);
        const char *nak = orb_auth_cable_pair(&s_auth, pname,
                                              esp_timer_get_time() / 1000, pid, psec);
        if (!nak) gate_store_dirty_locked();     /* §3: the cable pair persists at once */
        xSemaphoreGive(s_auth_mu);
        if (nak) {
            ESP_LOGW(TAG, "pair: refused (%s)", nak);
            ESP_LOGI(TAG, "PAIR-NAK %s", nak);
            return true;
        }
        /* The one channel allowed to carry the secret is the console it was made
         * for; printf, not ESP_LOG — the log layer would buffer, timestamp and
         * eventually flash it, and §10 forbids the secret a log line. */
        printf("PAIR-ACK %s %s\n", pid, psec);
        fflush(stdout);
        memset(psec, 0, sizeof psec);              /* RAM holds it no longer than stdout did */
        memset(pid, 0, sizeof pid);
        pname[0] = '\0';
        return true;
    }

    if (vlen == 5 && !memcmp(line, "CLAIM", 5)) {
        /* O1-claim (docs/specs/o1-claim-design.md §1-§3): the setup code and the site's
         * origin from /setup, in every boot (BF §3: no window). An unlinked orb is claimed at
         * once; a linked one asks on the glass before any call. One line answers. */
        orb_claim_serial(operand);
        return true;
    }

    if (vlen == 4 && !memcmp(line, "HOME", 4)) {
        /* BF §14: the site that installed this orb (/setup sends it after every install and
         * after Wi-Fi). CLAIM's origin rule; kept as the link's fallback origin, never erased
         * by a release. The cable only: no LAN door reaches it. */
        orb_claim_home_serial(operand);
        return true;
    }

    if (vlen == 7 && !memcmp(line, "SEEDAPP", 7)) {
        /* v1916 (app-platform-plan §72, bf-v191 firmware §5): the seed's other apps, staged in RAM
         * for the SEED that follows. Nothing goes to flash here, so firmware without the verb
         * ignores the lines and SEED still brings the clock on its own. */
        ESP_LOGI(TAG, "%s", orb_studio_seedapp_serial(vlen < strlen(line) ? operand : NULL));
        return true;
    }

    if (vlen == 4 && !memcmp(line, "SEED", 4)) {
        /* BF5/BF13 (bf-v191 firmware §5, §13): the first face without the account; the order
         * goes to NVS from this radio task, so a reboot or a chip reset keeps it. */
        ESP_LOGI(TAG, "%s", orb_studio_seed_serial(vlen < strlen(line) ? operand : NULL, s_setup_boot));
        return true;
    }

    if (vlen == 8 && !memcmp(line, "FLASHING", 8)) {
        /* O1-claim §6: /setup is about to write an update; the glass says so. */
        orb_claim_flashing(s_setup_boot);
        return true;
    }

    ESP_LOGI(TAG, "serial cmd: unknown verb \"%.*s\"", (int)vlen, line);
    return true;
}

static void prov_reader_task(void *arg)
{
    (void)arg;
    char line[4 * (2 * NET_PASS_MAX + 4)];   /* "PROV " + three hex fields, slack */
    bool use_select = true;                   /* console fd may not support select */
    orb_serial_guard_t guard = { 0 };         /* O1-claim §1.1: oversize lines dropped whole */
    bool warn = false;

    /* The default USB-Serial-JTAG console reads by polling: the VFS only wires
     * select() once the interrupt driver is installed (usb_serial_jtag_start_
     * select() bails with ESP_ERR_INVALID_STATE otherwise), so a select() on
     * stdin here would return only its 1s timeout forever and fgets() would
     * never run — host->chip bytes sit unread. esp_console installs that driver
     * only when a REPL runs; there is none on this path, so arm it here exactly
     * as esp_console_new_repl_usb_serial_jtag() does. If install fails, drop to
     * the plain blocking fgets() the bench proved. */
    usb_serial_jtag_driver_config_t usj_cfg = USB_SERIAL_JTAG_DRIVER_CONFIG_DEFAULT();
    if (usb_serial_jtag_driver_install(&usj_cfg) != ESP_OK) {
        ESP_LOGW(TAG, "prov reader: USJ driver install failed; blocking fgets only");
        use_select = false;
    } else {
        /* A terminal's Enter sends CR; map it to LF so a human can type a line,
         * and the hub's CRLF collapses to the same line boundary in the VFS. */
        usb_serial_jtag_vfs_set_rx_line_endings(ESP_LINE_ENDINGS_CR);
        usb_serial_jtag_vfs_set_tx_line_endings(ESP_LINE_ENDINGS_CRLF);
        fcntl(fileno(stdin), F_SETFL, 0);   /* blocking stdin */
        usb_serial_jtag_vfs_use_driver();
    }

    for (;;) {
        if (use_select) {
            fd_set r;
            FD_ZERO(&r);
            FD_SET(STDIN_FILENO, &r);
            struct timeval tv = { .tv_sec = 1, .tv_usec = 0 };
            const int sel = select(STDIN_FILENO + 1, &r, NULL, NULL, &tv);
            if (sel < 0) {
                if (errno == EINTR) continue;
                /* select unsupported on the console fd: fall back to the plain
                 * blocking fgets() the bench proved, permanently. */
                ESP_LOGI(TAG, "prov reader: select on stdin unsupported (%s); blocking",
                         strerror(errno));
                use_select = false;
                continue;
            }
            if (sel == 0) continue;                 /* timeout tick: door stays armed */
        }
        errno = 0;
        if (fgets(line, sizeof(line), stdin) == NULL) {
            vTaskDelay(pdMS_TO_TICKS(50));
            continue;
        }
        /* O1-claim §1.1: a line longer than this buffer used to arrive as several lines,
         * each one dispatched. It is dropped whole now, every fragment to its newline. */
        if (!orb_serial_guard_feed(&guard, line, sizeof(line), &warn)) {
            if (warn) ESP_LOGW(TAG, "serial door: line over %u bytes dropped", (unsigned)(sizeof(line) - 2));
            continue;
        }
        size_t n = strlen(line);
        while (n > 0 && (line[n - 1] == '\n' || line[n - 1] == '\r')) line[--n] = '\0';
        if (n == 0) continue;

        /* The door is open for the whole life of the app now, not only during a
         * first-boot provisioning: the same stdin that takes a PROV credential takes
         * NAME, SCAN, MODE and RESET on a configured orb, so a wire-only hub can rename,
         * rescan, flip AP<->station, or factory-reset a board it cannot reach over the
         * LAN. The task parks in select() until a line arrives, so an untouched console
         * costs nothing. The reader runs NO verb itself: this task's stack lives in
         * PSRAM, and NAME, MODE and RESET reach nvs_commit — any flash op on a
         * PSRAM stack asserts and reboots the board mid-command (bench 2026-10-27:
         * every NAME, and every PROV while it still carried a timezone).
         * The line rides to the radio task through s_serial_line instead; a
         * refused post is warned, never swallowed — the hub's 2 s re-push brings
         * it back. A mistyped verb is logged there and the door stays alive — the
         * console is shared with the human debug log. */
        if (!net_post_serial(line))
            ESP_LOGW(TAG, "serial door: line refused (one already in flight)");
    }
    ESP_LOGI(TAG, "prov reader: exiting (provisioning over)");
    vTaskDelete(NULL);
}

/* static, not stack: the httpd task stack is only CONFIG_HTTPD_TASK_STACK_SIZE
 * (4 KB default), and 1.2 KB of buffer on top of the handler frame is a real
 * overflow risk. Handlers run serially on the single httpd task, so one
 * instance is safe. .bss does come out of the scarce internal pool (~1.5 KB for
 * the table plus the reply buffer), which is what it costs to dedupe properly. */
static char     *s_scan_json;   /* was [1408] in .bss; PSRAM, lazy-allocated in the
                                 * render pass — 2026-10-24 boot audit reclaimed every
                                 * non-DMA static ≥1 KB from internal RAM */
#define SCAN_JSON_CAP 1408
static scan_e_t s_scan_tbl[SCAN_MAX_NETWORKS];
static int      s_scan_n;

/* Fold one scan record into the distinct-SSID table.
 *
 * Deduping is not cosmetic: the driver reports one record per BSSID, so a mesh /
 * extender estate shows the SAME name many times at different strengths. Measured
 * on the first real network this ran on, 10 results held only 6 distinct names —
 * one name repeated four times, another four times again — leaving a user
 * provisioning to pick between near-identical rows with no way to tell them apart.
 * Strongest signal wins, because that is the access point they would actually
 * roam to. */
static void scan_fold(const wifi_ap_record_t *r)
{
    for (int i = 0; i < s_scan_n; i++) {
        if (strncmp(s_scan_tbl[i].ssid, (const char *)r->ssid,
                    sizeof(s_scan_tbl[i].ssid)) != 0) continue;
        if ((int)r->rssi > s_scan_tbl[i].rssi) {
            s_scan_tbl[i].rssi = (int)r->rssi;
            s_scan_tbl[i].ch   = r->primary;
            s_scan_tbl[i].open = (r->authmode == WIFI_AUTH_OPEN);
        }
        return;
    }
    if (s_scan_n >= SCAN_MAX_NETWORKS) return;
    scan_e_t *e = &s_scan_tbl[s_scan_n++];
    snprintf(e->ssid, sizeof(e->ssid), "%s", (const char *)r->ssid);
    e->rssi = (int)r->rssi;
    e->ch   = r->primary;
    e->open = (r->authmode == WIFI_AUTH_OPEN);
}

/* The two state machines are one story in two numberings: orb_net.c's SCAN_* is what the doors
 * read, the core's ORB_SCAN_ST_* is what the decisions are written against. The host suite lints
 * both directions of every name, so neither can be renumbered without a red test. */
static int scan_core_state(void)
{
    switch (s_scan_state) {
    case SCAN_SCANNING: return ORB_SCAN_ST_SCANNING;
    case SCAN_READY:    return ORB_SCAN_ST_READY;
    case SCAN_FAILED:   return ORB_SCAN_ST_FAILED;
    case SCAN_BUSY:     return ORB_SCAN_ST_BUSY;
    default:            return ORB_SCAN_ST_IDLE;
    }
}

static int scan_gl_state(int s)
{
    switch (s) {
    case ORB_SCAN_ST_SCANNING: return SCAN_SCANNING;
    case ORB_SCAN_ST_READY:    return SCAN_READY;
    case ORB_SCAN_ST_FAILED:   return SCAN_FAILED;
    case ORB_SCAN_ST_BUSY:     return SCAN_BUSY;
    default:                   return SCAN_IDLE;
    }
}

/* §2.2's `joining`, the one thing the core cannot see: a user's submission is in flight, or the
 * boot's own connect of the pair in flash is. Both end at a lease or a refusal, and both are the
 * window in which esp_wifi_scan_start() answers ESP_ERR_WIFI_STATE (§2.1). */
static bool scan_joining(void)
{
    return s_joining || s_boot_connect_live;
}

/* The mirror's one-shot flag is the console's, but the core is what knows whether the console is
 * still owed an answer: it stays set while it is, and falls the moment the ending went out. */
static void scan_sync_console_want(void)
{
    if (!orb_scan_core_wants_console(&s_scan_core)) s_serial_scan_wanted = false;
}

/* RADIO TASK ONLY. The driver call, and nothing else: it settles no state, because §2.2.1 moved
 * every transition into the core, which reads this return value. */
static esp_err_t scan_begin(void)
{
    /* Scanning needs the station interface. On a provisioning boot the orb came
     * up AP-only (see the note on prov_promote_apsta); add the station now, on
     * the radio task and once the AP + its beacon are already up, so the beacon's
     * EB is secured and this promotion cannot re-enter the cold-start failure. */
    prov_promote_apsta();
    s_scan_n = 0;
    const wifi_scan_config_t sc = { .show_hidden = false };
    const esp_err_t se = esp_wifi_scan_start(&sc, /*block=*/false);
    if (se != ESP_OK && se != ESP_ERR_WIFI_STATE)
        ESP_LOGE(TAG, "scan_start: %s", esp_err_to_name(se));
    return se;
}

/* RADIO TASK ONLY. Arm and start, as §2.2.1's split asks: the state is armed here and nowhere
 * else, so a scan the driver refused is the core's answer rather than a state nobody told anyone
 * about — which is how a serial SCAN came to be answered with silence before BF1. */
static void scan_start_now(void)
{
    s_scan_t0_us = esp_timer_get_time();
    s_scan_state = SCAN_SCANNING;
    const esp_err_t se = scan_begin();
    if (se == ESP_OK) return;
    scan_answer(se == ESP_ERR_WIFI_STATE
                    ? orb_scan_core_refused(&s_scan_core, esp_timer_get_time())
                    : orb_scan_core_driver_fail(&s_scan_core, esp_timer_get_time()));
}

/* RADIO TASK ONLY. Apply one answer of the core. Everything the scan does — its one-shot, its
 * state, its console line, its driver calls — leaves through this one function, so the transitions
 * stay the core's and this file keeps the calls (§2.2.1). The two answers that render or start are
 * handled by their own functions and do not come back through here. */
static void scan_answer(orb_scan_ans_t a)
{
    if (a.wait_s) arm_oneshot(s_scan_timer, a.wait_s, "scan");
    else esp_timer_stop(s_scan_timer);
    if (a.doing == ORB_SCAN_DO_START) { scan_start_now(); return; }
    if (a.doing == ORB_SCAN_DO_FREE) esp_wifi_clear_ap_list();
    if (a.state >= 0) s_scan_state = scan_gl_state(a.state);
    if (a.line) ESP_LOGI(TAG, "%s", a.line);
    scan_sync_console_want();
}

/* RADIO TASK ONLY. The console's scan: the provisioning boot's own, or a serial SCAN line off the
 * setup page's cable. §2.2.3: a SCAN in BUSY, FAILED or READY state re-arms — the old early return
 * on BUSY is what lost every later scan of the bench's first pass — and a scan already on the air
 * is left alone, so an eager re-push cannot stack scans. */
static void scan_boot_begin(void)
{
    const int64_t t = esp_timer_get_time();
    /* esp_timer_get_time() IS the uptime clock, so the core's "first 20 s of a boot" (§2.2.4,
     * §2.2.5) is the same number as its "now": one read, both answers. */
    scan_answer(orb_scan_core_request(&s_scan_core, ORB_SCAN_SRC_CONSOLE, scan_core_state(),
                                      scan_joining(), t, t));
}

/* RADIO TASK ONLY, posted from WIFI_EVENT_SCAN_DONE with the status the driver gave it (§2.2.4).
 * Draining happens here, not in the event callback, for the same reason every other driver call
 * has: one task owns the radio. Printing happens where §2.2.4 and §2.2.5 say it may: a scan the
 * driver aborted, and an empty list inside the first 20 s of a boot, are the radio's fault until a
 * retry says otherwise, so neither is believed twice and neither is ever called a fact. */
static void scan_collect(int status)
{
    const int64_t t = esp_timer_get_time();   /* esp_timer's clock IS the uptime clock (§2.2.4) */
    if (s_scan_state != SCAN_SCANNING) {
        /* The page already timed out (or nobody started this scan): nothing
         * may read the buffer, but the driver's list still has to be freed or
         * it leaks until the next scan. A1.6: and a late done prints nothing,
         * whatever the driver says about it. */
        scan_answer(orb_scan_core_done(&s_scan_core, scan_core_state(), status, 0, t, t));
        return;
    }

    static wifi_ap_record_t rec;                    /* ~200 B, kept off the stack */

    /* Drain one record at a time into the same static `rec` rather than pulling a
     * batch with esp_wifi_scan_get_ap_records(): the batch form needs
     * count x sizeof(wifi_ap_record_t) of contiguous memory, which is the resource
     * this build is short of. Drain well past SCAN_MAX_NETWORKS because duplicates
     * must be seen before they can be folded away. */
    for (int i = 0; i < SCAN_FETCH_MAX; i++) {
        if (esp_wifi_scan_get_ap_record(&rec) != ESP_OK) break;
        rec.ssid[sizeof(rec.ssid) - 1] = '\0';       /* driver does not guarantee NUL */
        ssid_sanitize((char *)rec.ssid, sizeof(rec.ssid));
        scan_fold(&rec);
    }
    /* Frees the records the cap above left unconsumed; without this the scan
     * list leaks out of the internal pool on every page refresh. */
    esp_wifi_clear_ap_list();

    /* §2.2: what this drain found is the core's decision, not this function's. Anything but the
     * settled list — a retry for an aborted scan or too-early silence, or the ending word — leaves
     * the table unrendered and the console unprinted. */
    const orb_scan_ans_t a = orb_scan_core_done(&s_scan_core, ORB_SCAN_ST_SCANNING, status,
                                                s_scan_n, t, t);
    if (a.doing != ORB_SCAN_DO_LIST) { scan_answer(a); return; }

    /* Strongest signal first — the AP worth joining is the one heard best.
     * Insertion sort: at most SCAN_MAX_NETWORKS entries, so no qsort comparator
     * and its indirect-call overhead. */
    for (int i = 1; i < s_scan_n; i++) {
        const scan_e_t k = s_scan_tbl[i];
        int j = i - 1;
        while (j >= 0 && s_scan_tbl[j].rssi < k.rssi) { s_scan_tbl[j + 1] = s_scan_tbl[j]; j--; }
        s_scan_tbl[j + 1] = k;
    }

    if (!s_scan_json) {
        s_scan_json = heap_caps_malloc(SCAN_JSON_CAP, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
        if (!s_scan_json) goto fail;
    }
    const int n0 = snprintf(s_scan_json, SCAN_JSON_CAP, "{\"networks\":[");
    if (n0 < 0 || (size_t)n0 >= SCAN_JSON_CAP) goto fail;
    size_t off = (size_t)n0;

    for (int i = 0; i < s_scan_n; i++) {
        /* Format into scratch and commit ONLY if it fits. snprintf's return is
         * the would-be length, so checking it after the write detects overflow
         * but leaves a half-written entry in the buffer; closing that produces
         * unparseable JSON, which renders as an empty network list. (The original
         * version of this handler did exactly that, and 12 networks at the full
         * 32-byte SSID guaranteed it: ~930 B of entries into a 768 B buffer.) */
        char ent[112];
        const int w = snprintf(ent, sizeof(ent),
                               "%s{\"ssid\":\"%s\",\"rssi\":%d,\"ch\":%u,\"open\":%s}",
                               i ? "," : "", s_scan_tbl[i].ssid, s_scan_tbl[i].rssi,
                               (unsigned)s_scan_tbl[i].ch,
                               s_scan_tbl[i].open ? "true" : "false");
        if (w < 0 || (size_t)w >= sizeof(ent)) continue;      /* malformed entry: skip */
        if ((size_t)w >= SCAN_JSON_CAP - off) break;    /* out of room: stop clean */
        memcpy(s_scan_json + off, ent, (size_t)w + 1);
        off += (size_t)w;
    }

    if ((size_t)snprintf(s_scan_json + off, SCAN_JSON_CAP - off, "]}")
            >= SCAN_JSON_CAP - off) goto fail;
    s_scan_state = SCAN_READY;
    ESP_LOGI(TAG, "scan done: %d distinct network%s", s_scan_n,
             s_scan_n == 1 ? "" : "s");

    /* Wired-provisioning door: while the device is in first-boot provisioning it
     * has no route from a wire-only hub to the AP's 192.168.4.1, so it reads the
     * network list off the serial log. Each line is
     *   PROVSCAN <i> <rssi> <ch> <open0|1> <ssid-to-end-of-line>
     * The SSID is deliberately the rest of the line (it may contain spaces);
     * ssid_sanitize() already removed control chars, so no line can break the
     * framing. PROVSCAN-END closes the list so the hub knows a zero-result scan
     * is complete, not still arriving. Emitted while s_provisioning OR when a serial
     * SCAN armed the one-shot flag — an ordinary page scan stays quiet on the console. */
    if (s_provisioning || s_serial_scan_wanted) {
        s_serial_scan_wanted = false;
        ESP_LOGI(TAG, "PROVSCAN-BEGIN %d", s_scan_n);
        for (int i = 0; i < s_scan_n; i++)
            ESP_LOGI(TAG, "PROVSCAN %d %d %u %d %s", i, s_scan_tbl[i].rssi,
                     (unsigned)s_scan_tbl[i].ch, s_scan_tbl[i].open ? 1 : 0,
                     s_scan_tbl[i].ssid);
        ESP_LOGI(TAG, "PROVSCAN-END %d", s_scan_n);
    }
    /* The answer went out: the one-shot has nothing left to guard, and the console's mirror flag
     * falls with the core's want bit (§2.2.6). */
    esp_timer_stop(s_scan_timer);
    scan_sync_console_want();
    return;

fail:
    /* Always reach a settled state: a scan left in SCANNING after a failed
     * render would spin the page until its own timeout, which is
     * indistinguishable from a dead radio from the user's point of view.
     * §2.2.6: and the console's one line for it is PROVSCAN-FAIL driver. */
    scan_answer(orb_scan_core_driver_fail(&s_scan_core, esp_timer_get_time()));
}

/* The handler never touches the driver — see the SCAN_* comment above for
 * what that cost a phone. It only arms scans (the sole starter, and httpd
 * serves serially, so no double-post) and reports state. */
static esp_err_t h_wifi_scan(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");

    /* WM: before the `fresh` re-arm and before anything is armed or posted — a scan
     * that interrupts a try steals the radio in the window its answer is supposed to
     * be observed in, and a scan that never ran looks like a failure rather than a
     * refusal. The same sentence the join door answers with, and a text lint here
     * pins that this refusal may not vanish. */
    if (wtry_busy_now()) return wtry_send_busy(req);

    /* Rescan re-arms from any settled state; mid-scan it is a no-op, so two
     * eager taps cannot stack scans. */
    const bool fresh = strstr(req->uri, "fresh") != NULL;
    if (fresh && s_scan_state != SCAN_SCANNING) s_scan_state = SCAN_IDLE;

    if (s_scan_state == SCAN_IDLE) {
        s_scan_t0_us = esp_timer_get_time();
        s_scan_state = SCAN_SCANNING;          /* arms the timeout as well */
        net_post(NET_CMD_SCAN, 0);
        return httpd_resp_sendstr(req, "{\"status\":\"scanning\"}");
    }

    switch (s_scan_state) {
    case SCAN_SCANNING:
        if (esp_timer_get_time() - s_scan_t0_us > SCAN_TIMEOUT_US) {
            /* The driver never answered with SCAN_DONE. Fail visibly rather
             * than spin: the page offers Rescan, and a late SCAN_DONE still
             * frees the driver's list (see scan_collect's non-SCANNING arm). */
            s_scan_state = SCAN_FAILED;
            httpd_resp_set_status(req, "500 Internal Server Error");
            return httpd_resp_sendstr(req, "{\"error\":\"scan timed out\",\"code\":\"scan_timed_out\"}");
        }
        return httpd_resp_sendstr(req, "{\"status\":\"scanning\"}");
    case SCAN_READY:
        return httpd_resp_sendstr(req, s_scan_json);
    case SCAN_BUSY:
        /* §2.2.7: a BUSY with a deferred start behind it is the same scan still coming, and the
         * phone that tapped Rescan during a join gets what it polls for instead of the dead end
         * §2.1 measured. A BUSY with nothing pending — the driver refused a scan of the page's own
         * arming — is the 409 it always was, and Rescan re-asks. */
        if (orb_scan_core_deferred(&s_scan_core))
            return httpd_resp_sendstr(req, "{\"status\":\"scanning\"}");
        httpd_resp_set_status(req, "409 Conflict");
        return httpd_resp_sendstr(req, "{\"error\":\"busy\",\"code\":\"setup_busy\", \"detail\":\"association in progress\"}");
    default: /* SCAN_FAILED */
        httpd_resp_set_status(req, "500 Internal Server Error");
        return httpd_resp_sendstr(req, "{\"error\":\"scan failed\",\"code\":\"scan_failed\"}");
    }
}

/* 256 was sized for ssid(32) + pass(64) + tz(64) plus keys and braces. The name
 * field costs a further 42 B at its 32-byte ceiling ("name" key, two quotes, a
 * comma and the braces), so 320 covers the worst case of all four keys present
 * and full without any of them clipping. Refuse rather than clip, as below. */
#define JOIN_BODY_MAX 320

static esp_err_t h_wifi_join(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");

    static char body[JOIN_BODY_MAX + 1];

    /* httpd_req_recv() may return a PARTIAL read, so a single call is not
     * sufficient: the first attempt used one call plus an `r <= 0` check, which
     * means a body that arrived in two segments was parsed as if it had ended
     * early. Because the credentials are persisted before they are ever
     * verified, that failure mode wrote a truncated password into NVS and the
     * orb then retried a wrong passphrase forever with nothing on screen to
     * explain it. Read until content_len is satisfied. */
    const int clen = (int)req->content_len;
    if (clen < 0) {
        httpd_resp_set_status(req, "400 Bad Request");
        return httpd_resp_sendstr(req, "{\"error\":\"content-length required\",\"code\":\"content_length_required\"}");
    }
    if (clen > JOIN_BODY_MAX) {
        /* Reject rather than clip: see json_str()'s rationale — a truncated SSID
         * that is silently accepted becomes a network that does not exist. */
        httpd_resp_set_status(req, "413 Payload Too Large");
        return httpd_resp_sendstr(req, "{\"error\":\"body too large\",\"code\":\"body_too_large\"}");
    }

    int got = 0;
    while (got < clen) {
        const int r = httpd_req_recv(req, body + got, (size_t)(clen - got));
        if (r <= 0) {                       /* 0 = closed, -1 = recv/timeout error */
            httpd_resp_set_status(req, "400 Bad Request");
            return httpd_resp_sendstr(req, "{\"error\":\"body read failed\",\"code\":\"body_read_failed\"}");
        }
        got += r;
    }
    body[got] = '\0';
    const size_t len = (size_t)got;

    static char ssid[NET_SSID_MAX + 1];
    static char pass[NET_PASS_MAX + 1];
    if (!json_str(body, len, "ssid", ssid, sizeof(ssid))) {
        httpd_resp_set_status(req, "400 Bad Request");
        return httpd_resp_sendstr(req, "{\"error\":\"ssid required or too long\",\"code\":\"ssid_required\"}");
    }
    if (!json_str(body, len, "pass", pass, sizeof(pass)))
        pass[0] = '\0';                              /* open network */

    /* WM (wm-design §1.1): an absent `pass` or an explicit "" is an open network, as it
     * always was, in a setup boot and on a running orb alike. What is refused, in every
     * boot, is a `pass` that is there but could not be read (json_str false: over 64
     * bytes): that used to be tried silently as an OPEN network. */
    if (pass[0] == '\0') {
        const char *pv = json_find(body, len, "pass");
        if (pv && !(pv[0] == '"' && (size_t)(pv - body) + 1 < len && pv[1] == '"')) {
            httpd_resp_set_status(req, "400 Bad Request");
            return httpd_resp_sendstr(req, "{\"error\":\"password rejected\",\"code\":\"pass_rejected\"}");
        }
    }

    /* WM: the credential table itself, BEFORE the zone and the name are even parsed —
     * §2.4's order is body, ssid, creds, tz, name, busy: a request whose passphrase could
     * never be a passphrase is refused as that, not as a tz complaint about a field the
     * caller may not have sent at all. The setup boot, which has no network to protect,
     * keeps taking the old (laxer) road: WPA3's 64-byte forms of an SAE key pass the table
     * while a hand-typed short key does not, and there is no stored network a bad guess
     * could displace — refusing them would close the one door a fresh board comes in by. */
    if (!s_setup_boot && s_wtry_mu) {
        const char *cwhy = orb_wtry_creds_why(ssid, pass);
        if (cwhy) {
            httpd_resp_set_status(req, "400 Bad Request");
            return httpd_resp_sendstr(req, !strcmp(cwhy, "ssid_required")
                ? "{\"error\":\"ssid required or too long\",\"code\":\"ssid_required\"}"
                : "{\"error\":\"password rejected\",\"code\":\"pass_rejected\"}");
        }
    }

    /* Optional, and parsed + fully validated BEFORE anything is persisted: a join
     * that wrote the credentials and only then noticed the zone was bad would
     * leave the orb on the network with half a request applied and no way for the
     * page to retry the part that failed. Provisioning is the one moment a fresh
     * orb can be zoned before it ever reaches the LAN, which is the whole point of
     * putting it here — a clock that comes up an hour off has to be found on the
     * LAN and re-edited to be fixed. Absent means "leave the stored zone alone",
     * NOT "clear it"; {"tz":""} is what clears. */
    static char tz[NET_TZ_MAX + 1];
    bool tz_present = false;
    const char *tz_why = tz_body_value(body, len, tz, sizeof(tz), &tz_present);
    if (!tz_why && tz_present && tz[0]) tz_why = tz_reject_reason(tz);
    if (tz_why) {
        ESP_LOGW(TAG, "join: tz rejected (%s)", tz_why);
        httpd_resp_set_status(req, "400 Bad Request");
        return httpd_resp_sendstr(req, "{\"error\":\"tz rejected\",\"code\":\"tz_rejected\"}");
    }

    /* Same rule as the zone directly above it, and the reason to name an orb
     * during the join is the reason to zone it there: this is the one moment a
     * fresh board can leave provisioning already called "Hall Clock" instead of
     * orb-44bd8d782618, which is the difference between a card that reads as a
     * room and a card that reads as a hex string. Absent means leave the stored
     * name alone; {"name":""} clears it. Validated here, before the credentials
     * wait for a lease, so a bad name cannot half-apply. */
    static char name[NET_NAME_MAX + 1];
    bool name_present = false;
    const char *name_why = name_body_value(body, len, name, sizeof(name), &name_present);
    if (!name_why && name_present && name[0]) name_why = name_reject_reason(name);
    if (name_why) {
        ESP_LOGW(TAG, "join: name rejected (%s)", name_why);
        httpd_resp_set_status(req, "400 Bad Request");
        return httpd_resp_sendstr(req, "{\"error\":\"name rejected\",\"code\":\"name_rejected\"}");
    }

    /* One line, so an operator watching the console during onboarding sees the
     * whole request the orb refused or accepted — including the name, which is the
     * field most likely to be typed by hand and the one with nothing on screen to
     * read back at this moment. */
    ESP_LOGI(TAG, "join request: ssid=\"%s\" pass=%s%s%s%s%s", ssid, pass[0] ? "(set)" : "(none)",
             tz_present ? " tz=" : "", tz_present ? tz : "",
             name_present ? " name=" : "", name_present ? name : "");

    /* WM (§2.4): on a running orb this join is now a TRY, and the try machine owns
     * the radio for 30 s. Order of the refusals matters: bad credentials before busy
     * credentials (a refused request should say the true thing about the request it
     * can still see), and both before anything APPLIES — a join that 409s must not
     * have moved the zone or the name out from under the network being tried.
     * The setup boot has no stored network to be "old", so no try runs there at all
     * and every line below keeps today's semantics for it exactly. */
    bool try_running = false;
    char try_ssid[NET_SSID_MAX + 1];
    char from_ssid[NET_SSID_MAX + 1];
    try_ssid[0] = from_ssid[0] = '\0';
    if (!s_setup_boot && s_wtry_mu) {
        bool busy = false;
        xSemaphoreTake(s_wtry_mu, portMAX_DELAY);
        busy = orb_wtry_busy(&s_wtry);
        if (!busy &&
            orb_wtry_start(&s_wtry, ssid, s_creds_ssid, wtry_now_ms()) == ORB_WTRY_DO_APPLY_NEW) {
            strlcpy(try_ssid, s_wtry.ssid, sizeof try_ssid);
            strlcpy(from_ssid, s_wtry.from, sizeof from_ssid);
            try_running = true;
        } else if (busy) {
            strlcpy(from_ssid, s_wtry.from, sizeof from_ssid);
            wtry_log(&s_wtry);   /* the console shows the refused second attempt */
        }
        xSemaphoreGive(s_wtry_mu);
        if (busy) return wtry_send_busy(req);   /* body and words.en.json checked by the tests */
        if (try_running) net_post(NET_CMD_WTRY_LOG, 0);   /* the `trying` line, on the net task */
    }

    /* NOT persisted here: the submitted pair waits in the radio task's pending
     * buffer until this join earns a lease, and only then reaches NVS (see
     * s_pend_ssid). Writing here, which is what this line used to do, let one
     * mistyped passphrase replace a working credential on the first submit - the
     * failure this change exists to remove. The "joining" reply below is now true
     * in a stronger sense: the device has not committed to this network, it is
     * trying it. */

    /* Zone goes through net_tz_set() rather than a local nvs_set_str(), so the
     * write, the setenv/tzset and the log line are literally the same code the
     * config endpoint runs — one behaviour, two doors. Cannot fail on validation
     * here (checked above, before the credentials were touched); the only way it
     * returns a reason is NVS, and that is worth a log, not a lost join. */
    if (tz_present) {
        const char *why = net_tz_set(tz);
        if (why) ESP_LOGW(TAG, "join: tz \"%s\" not applied (%s)", tz, why);
    }

    /* Same door as POST /api/v1/name, same one-behaviour-two-roads argument the
     * tz line above makes: this cannot fail on validation (checked before the
     * credentials were touched), so the only reason it returns is NVS, and a name
     * that did not persist is worth a log line rather than a failed join. A board
     * that joined the LAN unnamed is a naming problem; a board that did not join
     * is the actual failure, and the two must not be conflated in one reply. */
    if (name_present) {
        const char *why = net_name_set(name);
        if (why) ESP_LOGW(TAG, "join: name \"%s\" not applied (%s)", name, why);
    }

    /* A human just said "try these", so start the back-off ladder over — the
     * whole point of the ladder is to stop hammering a network that has already
     * said no, and that reasoning must not apply to a network the user has just
     * corrected. Without this, fixing a passphrase within a minute of the last
     * failure would sit out the current 120 s wait before making the attempt the
     * user can see nothing happening in. */
    s_assoc_fails = 0;

    /* Answer FIRST, then hand the radio over. Applying credentials calls
     * esp_wifi_disconnect(), which drops the very TCP connection this reply
     * travels on, so sending afterwards produced a timeout on a request that had
     * worked — confirmed on the bench, where every join since this feature landed
     * returned nothing at all to the browser.
     *
     * The delay is not enough to make that reliable on its own: sendstr() only
     * hands the segment to lwIP, and a byte still in the retransmit queue when
     * the radio drops never arrives (measured as a 3-8 s curl timeout on an
     * accepted join). So this is a flush window, not a guarantee, and the config
     * page likewise treats a lost reply as "pending" and polls status rather than
     * reporting a rejection. Blocking here costs 250 ms of one httpd worker on a
     * request a human makes once per provisioning; the alternative is an API
     * whose success nobody can observe. */
    char trying[ORB_WTRY_JSON_CAP];
    const char *answer = "{\"state\":\"joining\"}";
    if (try_running) {
        /* WM: an answer, not a receipt — the try's first row. 30 s, the two networks
         * it is deciding between, and the same JSON GET /api/v1/wifi/try will serve
         * for the rest of the window. Both SSIDs pass through orb_wtry_esc because
         * this body is assembled by hand and an SSID may contain a quote. */
        char es[2 * NET_SSID_MAX + 2], ef[2 * NET_SSID_MAX + 2];
        orb_wtry_esc(es, sizeof es, try_ssid);
        orb_wtry_esc(ef, sizeof ef, from_ssid);
        snprintf(trying, sizeof trying,
                 "{\"state\":\"trying\",\"ssid\":\"%s\",\"from\":\"%s\",\"limit_s\":%d}",
                 es, ef, (int)(ORB_WTRY_LIMIT_MS / 1000));
        answer = trying;
    }
    const esp_err_t sent = httpd_resp_sendstr(req, answer);
    vTaskDelay(pdMS_TO_TICKS(250));

    /* Nothing left can fail in a way the caller needs told about: the radio
     * outcome is not known yet — it is what /api/v1/status reports as
     * state/assoc_fails/wifi_reason. If the queue never came up (bring-up OOM)
     * there is no radio task to hold the pair or commit it on a lease, so this
     * degenerate path keeps the old write-first behaviour and does the radio work
     * here rather than not do it at all. */

    if (!net_post_join(ssid, pass, false)) {
        ESP_LOGW(TAG, "join: no radio queue — applying from the httpd task");
        if (!try_running)
            creds_commit(ssid, pass);   /* WM: a try commits on its lease or not at all;
                                         * this degenerate path has no radio task to hold
                                         * the pair, so the try simply expires by timer */
        const esp_err_t e = net_apply_sta_config(ssid, pass);
        if (e != ESP_OK) ESP_LOGE(TAG, "join(%s) failed: %s", ssid, esp_err_to_name(e));
    }
    /* WM: the deadline is armed once the radio is handed over, whichever hand
     * carried it. arm_oneshot stops the already-pending instance first, so two
     * accepted joins can never leave two deadlines running — and a try started
     * without its timer (the guard above) would time out only by luck. */
    if (try_running)
        arm_oneshot(s_wtry_timer, ORB_WTRY_LIMIT_MS / 1000, "wifi-try");
    return sent;
}

/* GET /api/v1/wifi/try — the try as one JSON object, the whole answer for the next
 * 30 s. 200 from the first boot: idle/none is the sentence that there is no try,
 * and every surface polls the same door rather than guessing from state fields
 * (§8: never a 404 on "nothing is trying"). No auth beyond the class the table
 * gives it, no side effects, and the body is the core's orb_wtry_json verbatim —
 * one format, shared by the log line, this response, and the console. */
static esp_err_t h_wifi_try(httpd_req_t *req)
{
    static char js[ORB_WTRY_JSON_CAP];
    /* A missing mutex means the boot that could not create one: s_wtry is then its
     * static-zero self, which the core renders as the honest idle/none answer. */
    if (s_wtry_mu) xSemaphoreTake(s_wtry_mu, portMAX_DELAY);
    const int n = orb_wtry_json(&s_wtry, wtry_now_ms(), js, sizeof js);
    if (s_wtry_mu) xSemaphoreGive(s_wtry_mu);
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    if (n < 0) {   /* cannot happen with a CAP-sized buffer; half a body is worse than none,
                    * so this is the one error this route answers without a body (§3: the
                    * literal had no story to tell that the words table could carry). */
        ESP_LOGE(TAG, "try: state body refused by its own cap (%u B)", (unsigned)sizeof js);
        return ESP_FAIL;
    }
    return httpd_resp_sendstr(req, js);
}

/* POST /api/v1/wifi/mode — kept as an answer, not a switch.
 *
 * It was the page's exit from the persistent AP-isolated mode, which §66 deleted (the
 * orb is a network device; its hotspot is only for setup). Old hubs and pages may still
 * call it, so it answers in a sentence rather than 404ing.
 *
 * Body: {"mode":"sta"}. Since §66 the station is the only mode: "ap" is refused and
 * "sta" is a no-op, nothing written and nothing rebooted. */
static esp_err_t h_wifi_mode(httpd_req_t *req)
{
    char body[64];
    if (req->content_len > (unsigned)sizeof(body) - 1) {
        httpd_resp_set_status(req, "413 Payload Too Large");
        return httpd_resp_sendstr(req, "{\"error\":\"body too large\"}");
    }
    int got = 0;
    while (got < (int)req->content_len) {
        const int r = httpd_req_recv(req, body + got, (size_t)(int)req->content_len - got);
        if (r <= 0) {
            httpd_resp_set_status(req, "400 Bad Request");
            return httpd_resp_sendstr(req, "{\"error\":\"body read failed\"}");
        }
        got += r;
    }
    body[got] = '\0';

    char mode[NET_MODE_MAX + 1];
    if (!json_str(body, (size_t)got, "mode", mode, sizeof(mode))) {
        httpd_resp_set_status(req, "400 Bad Request");
        return httpd_resp_sendstr(req, "{\"error\":\"mode required (\\\"sta\\\")\"}");
    }

    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");

    /* §66: the station is the only mode. "sta" is answered as the no-op it is (an old
     * hub may still send it to leave a mode that no longer exists); "ap" is refused in
     * the sentence the serial MODE verb uses. Nothing is written, nothing reboots. */
    if (!strcmp(mode, "ap")) {
        httpd_resp_set_status(req, "409 Conflict");
        return httpd_resp_sendstr(req, "{\"error\":\"the orb is a network device; the AP-only mode is gone\"}");
    }
    if (net_mode_set(mode)) {
        httpd_resp_set_status(req, "400 Bad Request");
        return httpd_resp_sendstr(req, "{\"error\":\"mode must be \\\"sta\\\"\"}");
    }
    return httpd_resp_sendstr(req, "{\"state\":\"station\",\"mode\":\"sta\"}");
}

/* POST /api/v1/wifi/ap — lower the setup AP.
 *
 * Close only (§66): the AP exists only in a setup boot, so there is nothing for a
 * request to open. The open half was API-only (no page or hub ever sent it) and
 * overflowed the radio task when it promoted a connected orb to APSTA (§65.5).
 * What remains is the CLOSE half, which the provisioning page posts when the user
 * taps Copy / Open / Done on the confirmation. Not automatic on render: Android binds
 * its captive-portal webview to the AP, so closing the AP unasked took the page --
 * and the new address on it -- away with it. The hold timer still covers a page that
 * was never acknowledged. {"on":"off"} (or false) closes, honoured only while a lease
 * means there is another way in; closing ends the setup boot with a reboot. */
static esp_err_t h_wifi_ap(httpd_req_t *req)
{
    char body[NET_CONFIG_BODY_MAX + 1];
    /* content_len + read-until-complete, exactly as h_wifi_join does it and for
     * the same reason: httpd_req_recv() may return a PARTIAL read, and a
     * half-read body here would be interpreted as a different intent — a
     * truncated {"on":"off"} reads as "no on key", which would OPEN the AP when
     * the caller asked to close it. */
    const int clen = (int)req->content_len;
    if (clen > NET_CONFIG_BODY_MAX) {
        httpd_resp_set_status(req, "413 Payload Too Large");
        return httpd_resp_sendstr(req, "{\"error\":\"body too large\",\"code\":\"body_too_large\"}");
    }
    int n = 0;
    while (n < clen) {
        const int r = httpd_req_recv(req, body + n, (size_t)(clen - n));
        if (r <= 0) {
            httpd_resp_set_status(req, "400 Bad Request");
            return httpd_resp_sendstr(req, "{\"error\":\"body read failed\",\"code\":\"body_read_failed\"}");
        }
        n += r;
    }
    body[n] = '\0';

    bool close_now = false;
    if (n > 0) {
        /* Two spellings of one intent, both cheap to accept: the page sends
         * {"on":"off"} and a person at a curl prompt sends {"on":false}. */
        const char *v = json_find(body, (size_t)n, "on");
        if (v && v[0] == 'f') close_now = true;
        else if (v && v[0] == '"') {
            char on[8] = "";
            json_str(body, (size_t)n, "on", on, sizeof on);
            close_now = strcmp(on, "off") == 0 || strcmp(on, "false") == 0 ||
                        strcmp(on, "0") == 0;
        }
    }

    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");

    if (close_now) {
        /* Only honoured while there IS another way in. Reaching an orb with no
         * lease and no AP is precisely the lockout the rescue path exists for,
         * so saying "ok, closed" there would be actively harmful — 409 and a
         * reason instead. */
        if (!s_sta_up) {
            httpd_resp_set_status(req, "409 Conflict");
            return httpd_resp_sendstr(req,
                       "{\"error\":\"no lease — the AP is the only way in\",\"code\":\"no_lease\"}");
        }
        net_post(NET_CMD_AP_EXPIRED, 0);   /* the one path that closes a leased AP */
        return httpd_resp_sendstr(req, "{\"state\":\"ap_closing\"}");
    }
    httpd_resp_set_status(req, "409 Conflict");
    return httpd_resp_sendstr(req, "{\"error\":\"the setup hotspot opens only when the orb has no working network\",\"code\":\"hotspot_not_needed\"}");
}

/* OM-F2: the thin HTTP caller of the firmware stager. Everything the order
 * does — the busy flag, the buffers, the K1-2 ladder, the SITE refusals —
 * lives in main/net/orb_ota_stage.c and the choice between the two doors in
 * main/net/orb_ota_policy.c. This function only reads the offer out of the
 * headers, moves the bytes the stager asks for, and sends the stager's one
 * answer once the body is over. It never calls orb_confirm_ask directly: the
 * ask is the stager's, and it happens only under the LAN policy (F-D2.2).
 *
 * The io bracket and the receiving loop stay here, textual:
 *   orb_io_upload_begin / httpd_req_recv / orb_io_upload_end — F24, and the
 * one-call-per-request rule the auth gate audits. */
static void st_ota_answer(httpd_req_t *req, orb_ota_stage_t *s)
{
    const char *status = orb_ota_stage_http_status(s);
    if (!status)
        return;
    httpd_resp_set_status(req, status);   /* the stager's status line, verbatim */
    httpd_resp_set_type(req, "application/json");
    httpd_resp_sendstr(req, orb_ota_stage_json(s));
}

static esp_err_t h_ota_body(httpd_req_t *req)
{
    static char want_version[32];
    static char want_sha[65];
    orb_ota_stage_t *s = NULL;
    esp_err_t e;
    int hdr_len, got;
    orb_ota_policy_t policy = ORB_OTA_LAN;
    char pol[8];

    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");

    /* The offered order (F5.5c): the exact version this upload claims to be,
     * and the lowercase hex sha256 of the image the download served. Only the
     * site channel requires them, and only the stager's policy reads them. */
    hdr_len = httpd_req_get_hdr_value_len(req, "X-Orb-Want-Version");
    if (hdr_len > 0 && hdr_len < (int)sizeof(want_version))
        httpd_req_get_hdr_value_str(req, "X-Orb-Want-Version", want_version, hdr_len + 1);
    else
        want_version[0] = '\0';
    hdr_len = httpd_req_get_hdr_value_len(req, "X-Orb-Want-Sha256");
    if (hdr_len > 0 && hdr_len < (int)sizeof(want_sha))
        httpd_req_get_hdr_value_str(req, "X-Orb-Want-Sha256", want_sha, hdr_len + 1);
    else
        want_sha[0] = '\0';
    pol[0] = '\0';
    if (httpd_req_get_hdr_value_len(req, "X-Orb-OTA-Policy") < (int)sizeof(pol) &&
        httpd_req_get_hdr_value_str(req, "X-Orb-OTA-Policy", pol, sizeof(pol)) == ESP_OK &&
        strcmp(pol, "site") == 0)
        policy = ORB_OTA_SITE;

    e = orb_ota_stage_begin(&s, (int)req->content_len, policy, want_version, want_sha);
    if (e == ESP_ERR_INVALID_ARG && !s) {
        /* A site order without the full pair never starts a stage (F-D2.2):
         * the promise the offer was made on is already broken. */
        ESP_LOGW(TAG, "ota: refused: site order without the offered pair");
        httpd_resp_set_status(req, "400 Bad Request");
        httpd_resp_set_type(req, "application/json");
        httpd_resp_sendstr(req,
            "{\"error\":\"refused\",\"code\":\"orb.link.ota-not-offered\","
            "\"message\":\"the image is not the version offered\"}");
        return ESP_OK;
    }
    if (e != ESP_OK && !s) {
        /* the door is taken by a live stage: the flag's own answer, as today */
        httpd_resp_set_status(req, "409 Conflict");
        httpd_resp_set_type(req, "application/json");
        httpd_resp_sendstr(req, "{\"error\":\"ota_busy\"}");
        return ESP_OK;
    }
    if (e != ESP_OK) {
        /* 411, 400-too-small, 503, 413, 507: the answer the stager already
         * computed, sent once, the body not read. */
        st_ota_answer(req, s);
        orb_ota_stage_abort(s);
        return ESP_OK;
    }

    /* Receive. Only as many bytes as the stager's current window asks for —
     * the same chunk arithmetic the moved ladder ran, now read from
     * orb_ota_stage_write_window. A failed read unwinds through
     * orb_ota_stage_abort: the handle is aborted and a partial write erased,
     * whatever state the ladder had reached. */
    got = 0;
    while (got < (int)req->content_len) {
        char *dst = NULL;
        size_t room = 0, n;
        int r;
        orb_ota_stage_write_window(s, &dst, &room);
        if (!dst || room == 0 || orb_ota_stage_answered(s))
            break;
        n = room;
        if ((int)req->content_len - got < (int)n)
            n = (size_t)((int)req->content_len - got);
        r = httpd_req_recv(req, dst, n);
        if (r <= 0) {
            orb_ota_stage_abort(s);
            orb_restart_ota_mark("aborted");
            return ESP_OK;
        }
        orb_ota_stage_feed(s, dst, (size_t)r);
        if (orb_ota_stage_answered(s))
            break;                    /* the gate answered mid-chunk: stop reading */
        got += r;
    }

    /* The body is over. Whatever the ladder has decided, one answer goes out;
     * finish answers an unfinished stage (short body → the moved refusal). */
    orb_ota_stage_finish(s);
    st_ota_answer(req, s);
    orb_ota_stage_abort(s);           /* release: idempotent, never restarts */
    return ESP_OK;
}

/* The OTA door is a multi-megabyte write that starves the LVGL task's guests: bracket
 * it for their time budget (orb_io_window.h). */
static esp_err_t h_ota(httpd_req_t *req)
{
    orb_reach_hold(ORB_REACH_BY_LAN);     /* SV 2a: the wake channel's wait closes first */
    orb_io_heavy_begin();
    const esp_err_t e = h_ota_body(req);
    orb_io_heavy_end();
    orb_reach_release(ORB_REACH_BY_LAN);
    return e;
}

/* Reboot is a separate verb from staging (see h_ota). The response must leave
 * before esp_restart() runs — otherwise the caller sees a dropped connection and
 * cannot tell success from failure — so the restart is deferred to a one-shot
 * timer instead of being done inline. */
static void reboot_timer_cb(void *arg)
{
    (void)arg;
    /* Same C2 courtesy as orb_jobs' reboot_fire: a POST /api/v1/reboot is
     * the owner talking, so the next boot bills no app. */
    orb_svc_note_clean_reboot();
    ESP_LOGW(TAG, "rebooting on request (POST /api/v1/reboot)");
    orb_restart_note("reboot requested (POST /api/v1/reboot)");
    esp_restart();
}

static esp_err_t h_reboot(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");

    static esp_timer_handle_t s_reboot_timer;
    if (!s_reboot_timer) {
        const esp_timer_create_args_t ta = { .callback = reboot_timer_cb };
        if (esp_timer_create(&ta, &s_reboot_timer) != ESP_OK) {
            ESP_LOGE(TAG, "ota: could not create reboot timer");
            httpd_resp_set_status(req, "500 Internal Server Error");
            return httpd_resp_sendstr(req, "{\"error\":\"reboot timer\",\"code\":\"reboot_timer\"}");
        }
    }
    if (esp_timer_start_once(s_reboot_timer, 750 * 1000) != ESP_OK) {
        ESP_LOGE(TAG, "ota: could not arm reboot timer");
        httpd_resp_set_status(req, "500 Internal Server Error");
        return httpd_resp_sendstr(req, "{\"error\":\"reboot schedule\",\"code\":\"reboot_schedule\"}");
    }
    ESP_LOGW(TAG, "ota: rebooting in 750 ms");
    /* Park the glass on the way out, after the response leaves: an owner who
     * just pressed Update deserves to see WHY the dial went dark for the boot,
     * not a black screen next to a spinner on the hub. The 120 ms park delay
     * still leaves the response flushed a comfortable half-second before the
     * timer fires, and a park that loses to a raced resume just means the
     * dial shows its face until the panel goes dark — the honest fallback. */
    const esp_err_t rv = httpd_resp_sendstr(req, "{\"state\":\"rebooting\"}");
    orb_theme_upload_park(0, orb_boot_word(ORB_BOOT_UPLOAD_REBOOTING));
    return rv;
}
/* POST /api/v1/reprov — reboot into the provisioning branch, credentials intact.
 *
 * D2's remote writer and the HTTP sibling of D5's knob hold. The flag write and the
 * reboot stay two separate steps on purpose: orb_net_request_provisioning() only sets
 * the RTC word, and the deferral below is what lets this response reach the caller
 * before the connection dies — the same 750 ms h_reboot measured.
 *
 * Every branch here is a refusal or a deferral, never a partial action. Nothing is
 * written to flash: an intent that loses power before it boots disappears with the
 * power, which is why the cancel path is unplug-the-orb and not a button (plan D2's
 * retention note). And the D4 sojourn needs no mention here — the boot branch arms it
 * whenever it forces the provisioning path, so a hub-triggered reprovision expires on
 * the same clock as a knob-triggered one and no caller can forget to arm it.
 */
static void reprov_timer_cb(void *arg)
{
    (void)arg;
    /* Same C2 courtesy as h_reboot: this reboot is the owner talking, so the next boot
     * bills no app for it. */
    orb_svc_note_clean_reboot();
    ESP_LOGW(TAG, "rebooting into provisioning on request (POST /api/v1/reprov)");
    orb_restart_note("reprovision requested (POST /api/v1/reprov)");
    esp_restart();
}

static esp_err_t h_reprov(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");

    if (orb_net_is_provisioning()) {
        /* Already there. Rebooting a device that is mid-provisioning would restart the
         * sojourn clock for no reason and drop the very page the operator is using. */
        httpd_resp_set_status(req, "409 Conflict");
        return httpd_resp_sendstr(req, "{\"error\":\"already provisioning\",\"code\":\"already_provisioning\"}");
    }
    if (!orb_net_request_provisioning()) {
        /* CONFIG_ORB_NET_AP_FALLBACK=n leaves no SoftAP behind, so "provisioning" would
         * be a state with no way in and no way out. Refuse rather than take someone's
         * wall clock down to a dead end. */
        httpd_resp_set_status(req, "409 Conflict");
        return httpd_resp_sendstr(req, "{\"error\":\"no AP fallback in this build\",\"code\":\"no_ap_fallback\"}");
    }

    static esp_timer_handle_t s_reprov_timer;
    if (!s_reprov_timer) {
        const esp_timer_create_args_t ta = { .callback = reprov_timer_cb };
        if (esp_timer_create(&ta, &s_reprov_timer) != ESP_OK) {
            prov_intent_disarm();
            ESP_LOGE(TAG, "reprov: could not create reboot timer");
            httpd_resp_set_status(req, "500 Internal Server Error");
            return httpd_resp_sendstr(req, "{\"error\":\"reboot timer\",\"code\":\"reboot_timer\"}");
        }
    }
    if (esp_timer_start_once(s_reprov_timer, 750 * 1000) != ESP_OK) {
        prov_intent_disarm();
        ESP_LOGE(TAG, "reprov: could not arm reboot timer");
        httpd_resp_set_status(req, "500 Internal Server Error");
        return httpd_resp_sendstr(req, "{\"error\":\"reboot schedule\",\"code\":\"reboot_schedule\"}");
    }
    ESP_LOGW(TAG, "reprov: provisioning boot armed, rebooting in 750 ms");
    return httpd_resp_sendstr(req, "{\"state\":\"rebooting\",\"into\":\"provisioning\"}");
}

/* POST /api/v1/studio/check — the settings page's Check for updates now (om-fw-design §2 OM-R2,
 * §5 F8). The page asks; only the site's answers deliver. One press opens the claim's one Studio
 * Mode session with `ask` set — the same door the notice's Update opens — so a version the person
 * declined is offered again, and every firmware and app answer still confirms on the glass before
 * a byte installs. This handler writes nothing, erases nothing, and reads no body: what the orb
 * fetches is what the session's work answer names, which is OM-R2's one delivery path.
 *
 * The answers, and only these three:
 *   200 {"state":"asking"}      — the press opened the session
 *   200 {"state":"already_on"}  — a session was already running; the press is harmless
 *   409 {"error":"not_linked"}  — this orb has no link, so there is no site to ask
 * Gate refusals (unpaired, the wrong scope, a stale signature) are the gate's answer, as for every
 * scoped route: the code rides with the slug here for that one reason, and the page says the
 * situation in its own words (orb.settings.check-now-not-linked) rather than through this body. */
static esp_err_t h_studio_check(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");

    if (!orb_studio_linked()) {
        httpd_resp_set_status(req, "409 Conflict");
        return httpd_resp_sendstr(req, "{\"error\":\"not_linked\",\"code\":\"not_linked\"}");
    }
    /* Read BEFORE the start: while a session runs, orb_studio_start answers false and changes
     * nothing, and that state is what the page has to say. The call is made anyway — a press that
     * finds a session open is a press, and the answer's difference is which sentence the page
     * shows, not whether the orb was asked. */
    const bool already_on = orb_studio_on();
    (void)orb_studio_start(true);
    return httpd_resp_sendstr(req, already_on ? "{\"state\":\"already_on\"}" : "{\"state\":\"asking\"}");
}

/* ------------------------------------------------------------------------
 * GET/POST /api/v1/studio — the two Orb Studio switches the dial's STUDIO MODE page carried until
 * v1.9.16 (owner 2026-12-01), on the phone page's Orb Studio section beside Check now:
 *   checkin  — the daily check for updates (orb_studio_checkin_enabled; default on). It gates the
 *              update notice only; a linked orb checks in daily regardless (R8).
 *   reach    — the Pro always-connected switch (orb_reach_reachable; SV 2a): off, the orb holds no
 *              wait for the site's wake channel, whatever the site says.
 * GET answers {"linked":true,"checkin":1,"reach_on":1,"reach":"now"}, reach being the dial's four
 * states (orb_reach_display_state: "now", "asleep", "off", "nocover"), whose words the page reads
 * from orb.link.reach-*. POST takes either key or both, the display door's rule: 0 or 1 (or
 * false/true), a key left out keeps its value, a body naming neither is refused. The class is
 * SETTINGS, /api/v1/studio/check's: these are the same owner's switches the dial turned with any
 * press, and neither one delivers or installs anything.
 * ------------------------------------------------------------------------ */
static const char *studio_reach_word(orb_reach_display_t d)
{
    switch (d) {
    case ORB_REACH_DISPLAY_NOW:     return "now";
    case ORB_REACH_DISPLAY_OFF:     return "off";
    case ORB_REACH_DISPLAY_NOCOVER: return "nocover";
    case ORB_REACH_DISPLAY_ASLEEP:
    default:                        return "asleep";
    }
}

static esp_err_t studio_reply(httpd_req_t *req)
{
    char out[96];
    snprintf(out, sizeof out, "{\"linked\":%s,\"checkin\":%d,\"reach_on\":%d,\"reach\":\"%s\"}",
             orb_studio_linked() ? "true" : "false", orb_studio_checkin_enabled() ? 1 : 0,
             orb_reach_reachable() ? 1 : 0, studio_reach_word(orb_reach_display_state()));
    return httpd_resp_sendstr(req, out);
}

static esp_err_t h_studio_get(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    return studio_reply(req);
}

#define NET_STUDIO_BODY_MAX 64
static esp_err_t h_studio_post(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    char body[NET_STUDIO_BODY_MAX + 1];
    const int len = sound_body(req, body, NET_STUDIO_BODY_MAX);
    if (len < 0) return ESP_OK;
    long ck = -1, rc = -1;
    const bool has_ck = json_int(body, (size_t)len, "checkin", &ck);
    const bool has_rc = json_int(body, (size_t)len, "reach", &rc);
    /* A key that is there with a value json_int cannot read is a malformed body, not an absent
     * key: answering it as "nothing named" would hide the client's bug behind the wrong refusal. */
    if ((!has_ck && json_find(body, (size_t)len, "checkin")) ||
        (!has_rc && json_find(body, (size_t)len, "reach")))
        return sound_refuse(req, "checkin and reach are 0 or 1");
    if (!has_ck && !has_rc) return sound_refuse(req, "no studio setting in body");
    if ((has_ck && ck != 0 && ck != 1) || (has_rc && rc != 0 && rc != 1))
        return sound_refuse(req, "checkin and reach are 0 or 1");
    if (has_ck) orb_studio_set_checkin(ck == 1);
    if (has_rc) {
        const bool was = orb_reach_reachable();
        orb_reach_set_reachable(rc == 1);
        /* owner 2026-12-02: a real flip is told to the site at once (one check-in a minute) */
        if (was != (rc == 1)) orb_studio_reach_changed();
    }
    return studio_reply(req);
}

/* ------------------------------------------------------------------------
 * GET /api/v1/apps/perms?id=<slug> — one installed app's permissions, shown and never switched
 * (owner ruling 2026-12-02, v1.9.16 bench item 29: turning one off made the app useless rather than
 * limited, so the POST that switched them is gone). Declare-at-install is the grant (D19): what an
 * app declared is what it has, and the broker's ceiling still refuses what it did not declare.
 *   GET  answers {"slug":"x","caps":[{"cap":"net","declared":true,"allowed":true,"refused":false},
 *        ...]}: the owner caps (power and up; the free ones are every app's) the app declared or
 *        reached for this boot, in the broker's order. `allowed` is the broker's effective answer,
 *        which is the declaration; `refused` marks a cap the app reached for without declaring it.
 * The id is a slug, never a path.
 * ------------------------------------------------------------------------ */
static const orb_app_t *perms_app(httpd_req_t *req, char *id, size_t idsz)
{
    if (!q_param(req, "id", id, idsz)) {
        httpd_resp_set_status(req, "400 Bad Request");
        httpd_resp_sendstr(req, "{\"error\":\"id is missing\",\"code\":\"id_missing\"}");
        return NULL;
    }
    const orb_app_t *a = orb_app_find_slug(id);
    if (!a || a->kind != ORB_APP_KIND_APP || !a->installed || orb_app_is_menu_only(a)) {
        httpd_resp_set_status(req, "404 Not Found");
        httpd_resp_sendstr(req, "{\"error\":\"no app by that name is installed on this dial\","
                                "\"code\":\"not_installed\"}");
        return NULL;
    }
    return a;
}

static esp_err_t perms_reply(httpd_req_t *req, const orb_app_t *a)
{
    char row[96];
    const uint32_t dcl = orb_svc_declared(a), g = orb_svc_grants(a), den = orb_svc_denied_mask(a);
    snprintf(row, sizeof row, "{\"slug\":\"%s\",\"caps\":[", a->slug);
    httpd_resp_sendstr_chunk(req, row);
    int n = 0;
    for (int c = CAP_POWER; c < CAP_N; c++) {
        const uint32_t bit = 1u << c;
        if (!((dcl | den) & bit)) continue;
        snprintf(row, sizeof row, "%s{\"cap\":\"%s\",\"declared\":%s,\"allowed\":%s,\"refused\":%s}",
                 n++ ? "," : "", orb_svc_cap_name((orb_cap_t)c),
                 (dcl & bit) ? "true" : "false",
                 ((dcl & bit) && (g & bit)) ? "true" : "false",
                 (den & bit) ? "true" : "false");
        httpd_resp_sendstr_chunk(req, row);
    }
    httpd_resp_sendstr_chunk(req, "]}");
    return httpd_resp_sendstr_chunk(req, NULL);
}

static esp_err_t h_app_perms_get(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    char id[ORB_APP_SLUG_MAX + 1] = "";
    const orb_app_t *a = perms_app(req, id, sizeof id);
    return a ? perms_reply(req, a) : ESP_OK;
}

static bool q_param(httpd_req_t *req, const char *key, char *out, size_t outsz);
static bool q_param_path(httpd_req_t *req, const char *key, char *out, size_t outsz);

/* One confirmation, one reboot, no erase here (§3.4).  The order is the serial
 * `RESET ALL` verb's (this file's own handler for it, a few hundred lines above):
 * the intent word first, so a power cut lands on the boot-top apply rather than on
 * a configured orb with a half-written settings blob; then the two lines a cable
 * operator would see for a serial reset, so the log tells the same story whichever
 * way the reset came; then C2's courtesy note, so the factory boot does not bill an
 * app for a reboot the owner asked for.  The reboot goes out on a one-shot timer —
 * the card stays on the glass for two seconds and the caller's poll sees
 * `resetting` before the chip goes down — and if the timer cannot be armed the
 * reboot happens there and then, because a card that was confirmed must not be left
 * wondering.  Nothing here touches a partition: the only eraser is the boot-top
 * apply, which is the same one the serial verb defers to. */
/* v1.9.16c F14 (cross-stream contract 2): a linked, online orb tells the site before the reboot
 * (orb_studio_reset_tell: POST /api/orb/v1/reset, 3 s at most). The reboot still waits the card's
 * 2 s, then on for the tell while it runs, but never past NET_RESET_TELL_MS from the confirmation:
 * the site is told on a best-effort basis and the reset is never held longer than that. */
#define NET_RESET_CARD_MS 2000
#define NET_RESET_TELL_MS 3000
#define NET_RESET_POLL_MS 100
static int64_t s_reset_deadline_us;
static esp_timer_handle_t s_reset_timer;

static void factory_restart_cb(void *arg)
{
    (void)arg;
    if (orb_studio_reset_telling() && esp_timer_get_time() < s_reset_deadline_us &&
        esp_timer_start_once(s_reset_timer, NET_RESET_POLL_MS * 1000) == ESP_OK)
        return;                                      /* the site's answer is still on its way */
    orb_restart_note("factory reset (knob)");
    esp_restart();
}

static void net_reset_confirmed(void)
{
    s_reset_all_intent = RESET_KNOB_INTENT_MAGIC;   /* the same wipe; the boot names this door */
    ESP_LOGW(TAG, "factory: confirmed on the knob — erasing at the next boot");
    ESP_LOGI(TAG, "RESET-ACK rebooting unconfigured");
    orb_svc_note_clean_reboot();
    s_reset_deadline_us = esp_timer_get_time() + NET_RESET_TELL_MS * 1000LL;
    if (orb_studio_reset_tell())
        ESP_LOGI(TAG, "factory: telling Orb Studio first (%d s at most)", NET_RESET_TELL_MS / 1000);

    if (!s_reset_timer) {
        const esp_timer_create_args_t ta = { .callback = factory_restart_cb };
        if (esp_timer_create(&ta, &s_reset_timer) != ESP_OK) {
            ESP_LOGE(TAG, "factory: no reboot timer — erasing at once");
            orb_restart_note("factory reset (knob), no timer");
            esp_restart();
        }
    }
    if (esp_timer_start_once(s_reset_timer, NET_RESET_CARD_MS * 1000) != ESP_OK) {
        ESP_LOGE(TAG, "factory: reboot not scheduled — erasing at once");
        orb_restart_note("factory reset (knob), timer not armed");
        esp_restart();
    }
}

/* POST /api/v1/factory — K2 (design §6) closed this door, and for two releases the
 * reason held: the network twin of `RESET ALL` destroyed the very trust the caller
 * list records.  K2b (§3.1, §3.4) reopens it as a card rather than a command — a
 * person on the LAN may ask, and the ask buys a card on the glass that only a
 * press on the orb settles, so the LAN still cannot erase anything and the answer
 * below never says `erasing`.  `confirm=ALL`, the caller check and the 120 s are
 * the core's business (orb_auth_reset_request), timed on the monotonic clock for
 * the same reason the pairing windows are.  One warning per card, per §3.4: the
 * log is the operator's only hint that a card they did not see is up. */
static esp_err_t h_factory(httpd_req_t *req)
{
    EXT_RAM_BSS_ATTR static char body[ORB_AUTH_BODY_MAX + 1];   /* PSRAM (F2) */
    char out[192];
    size_t n = 0;

    const esp_err_t rd = gate_body(req, body, &n);
    if (rd != ESP_OK) return rd;
    char who[ORB_AUTH_NAME_MAX + 1] = "";
    uint8_t wk = 0;
    xSemaphoreTake(s_auth_mu, portMAX_DELAY);
    const int64_t ms = esp_timer_get_time() / 1000;
    s_auth.ext_card = orb_confirm_busy();      /* ki-1: K1's ask counts as a card, §9's input */
    const int st = orb_auth_reset_request(&s_auth, s_gate_idx, gate_is_json(req), body, n,
                                         ms, out, sizeof out);
    s_auth.ext_card = false;                   /* the core reads it and is done; not stored */
    /* One warning per card, and it names who asked: §3.4 wants the log to be enough
     * for a cable operator to know which paired caller to go and look for. */
    if (st == 200) orb_auth_reset_on_glass(&s_auth, ms, who, &wk);
    xSemaphoreGive(s_auth_mu);
    if (st >= 400) return gate_answer_refusal(req, st, out);
    if (who[0])
        ESP_LOGW(TAG, "factory: %s (%s) asks — a reset card is up, the knob decides",
                 who, orb_auth_kind_name(wk));
    return gate_send_json(req, st, out);
}

/* POST /api/v1/setup/sdwipe — sdw-design §2, §4: the setup page's "Erase SD card". Class
 * WIFI_SETUP, so the gate opens it unsigned only in a setup boot and only under our own Host
 * (a foreign Host is step 1's 421; the F16 portal redirect is for GETs and runs no handler).
 * The answer is orb_sdw_core's whole decision — 409 not_setup outside a setup boot, whoever
 * signed; 415 json_only; 400 without {"confirm":"ERASE"}; 409 busy — and a 200 only raises
 * the card on the setup screen. Nothing here can erase: the orb's own knob decides, and the
 * erase itself runs at the next normal boot (orb_sdw_boot). */
static esp_err_t h_setup_sdwipe(httpd_req_t *req)
{
    EXT_RAM_BSS_ATTR static char body[ORB_AUTH_BODY_MAX + 1];   /* PSRAM (F2) */
    size_t n = 0;

    const esp_err_t rd = gate_body(req, body, &n);
    if (rd != ESP_OK) return rd;
    const char *ans = NULL;
    const int st = orb_sdw_door_answer(s_setup_boot, gate_is_json(req), body, n, &ans);
    if (st == 200 && strstr(ans, "waiting"))
        ESP_LOGW(TAG, "sdw: an SD card erase was asked for — a card is up, the knob decides");
    return st >= 400 ? gate_answer_refusal(req, st, ans) : gate_send_json(req, st, ans);
}

/* POST /api/v1/factory/wait — the caller's long poll, answered at once: the core
 * says waiting/confirm/resetting/cancelled from state, never by holding the socket
 * open.  §3.1's 9500 ms is how long the *caller* sits between asks and how long its
 * own read may take, so what this side owes is an answer well inside it — and a
 * read of eight slots is nowhere near send_wait_timeout's 2 s.  The body is the
 * reset id, so it goes through the same gate wrapper as every other POST; the
 * mirror refresh is what keeps the glass's card and this answer about one card. */
static esp_err_t h_factory_wait(httpd_req_t *req)
{
    EXT_RAM_BSS_ATTR static char body[ORB_AUTH_BODY_MAX + 1];   /* PSRAM (F2) */
    char out[96];
    size_t n = 0;

    const esp_err_t rd = gate_body(req, body, &n);
    if (rd != ESP_OK) return rd;
    xSemaphoreTake(s_auth_mu, portMAX_DELAY);
    const int st = orb_auth_reset_wait(&s_auth, s_gate_idx, gate_is_json(req), body, n,
                                       esp_timer_get_time() / 1000, out, sizeof out);
    xSemaphoreGive(s_auth_mu);
    return st >= 400 ? gate_answer_refusal(req, st, out) : gate_send_json(req, st, out);
}

/* POST /api/v1/factory/cancel — the asker takes its own card back.  A card the
 * knob already confirmed answers 409 too_late; that is the core's answer, not one
 * this gate invents, and it is the only way the caller learns to wipe its chip. */
static esp_err_t h_factory_cancel(httpd_req_t *req)
{
    EXT_RAM_BSS_ATTR static char body[ORB_AUTH_BODY_MAX + 1];   /* PSRAM (F2) */
    char out[96];
    size_t n = 0;

    const esp_err_t rd = gate_body(req, body, &n);
    if (rd != ESP_OK) return rd;
    xSemaphoreTake(s_auth_mu, portMAX_DELAY);
    const int st = orb_auth_reset_cancel(&s_auth, s_gate_idx, gate_is_json(req), body, n,
                                        esp_timer_get_time() / 1000, out, sizeof out);
    xSemaphoreGive(s_auth_mu);
    return st >= 400 ? gate_answer_refusal(req, st, out) : gate_send_json(req, st, out);
}

/* Landing page for the first-boot SoftAP, when there is no PWA loaded yet (the
 * `www` partition is Phase 4). This is the whole provisioning UX, so it has to
 * stand on its own: a phone that just joined 'orb-xxxxxx' opens 192.168.4.1 and
 * must be able to pick a network, type a passphrase, and see where the orb went
 * afterwards. It stays dependency-free (no framework, no CDN, no bundled JS)
 * because the device may be unreachable from the internet while provisioning and
 * a blank page would be indistinguishable from a broken radio.
 *
 * The final IP is shown deliberately prominently: the orb leaves the SoftAP's
 * subnet on success, so the page you are looking at becomes unreachable and the
 * address to type next has to be on screen before that happens.
 *
 * There is deliberately NO timezone UI on this page — not even a collapsed one.
 * Owner's call after provisioning first worked end to end: this page's job ends
 * at "the orb is on your network, here is where it went", and a zone dropdown
 * asking a first-time user mid-join to read POSIX rules served neither job. The
 * clock follows the home location, which the settings page (HTML_SETTINGS, the
 * connected orb's own page) and the hub set; the success confirmation links to it. */
/* ===========================================================================
 * SD card + themes.
 *
 * The device cannot notice a card being inserted — the socket's detect line is not
 * wired (main/sd/orb_sd.h) — so every route here asks the SD module to mount on
 * demand and tolerates the answer being "no card". None of them can take the clock
 * down; the worst they do is say so in JSON.
 * ======================================================================== */

/* Read one query parameter into out. httpd_query_key_value() is two-pass (length,
 * then copy); doing it by hand instead keeps the URL-decode in one place and lets the
 * refusals below happen BEFORE any string reaches a validator or the path builder. A
 * '%' that is not a valid %XX escape is rejected outright rather than passed on,
 * because the classic way "?id=%2e%2e%2f" turns into a traversal is a decoder that is
 * generous and a check that runs afterwards on a different string than the one it
 * inspected — the id is compared against sha256() of a header name, so a value that
 * decoded differently than it was checked would defeat that comparison outright. */
/* The shared decoder. `allow_slash` separates the two vocabularies: every id on
 * this server is ONE segment, where a '/' is the traversal attempt itself, while
 * the file manager's ?path= is a legitimately multi-segment card-relative path
 * whose separators the browser necessarily encodes as %2F. NUL is refused in both
 * modes; '/' is refused only when the caller cannot use one. Nothing here ever
 * decides policy — it decodes, and the door's own validator judges the result. */
static bool q_param_seg(httpd_req_t *req, const char *key, char *out, size_t outsz,
                        bool allow_slash)
{
    char qbuf[192], raw[ORB_SD_NAME_MAX * 3 + 8];
    /* The two-call API, not req->query: the query string is only parsed on demand
     * and httpd_req_get_url_query_str() is the documented accessor (and the only one
     * that exists — httpd_req_t has no query member in IDF v5.4). */
    if (httpd_req_get_url_query_str(req, qbuf, sizeof qbuf) != ESP_OK) return false;
    if (httpd_query_key_value(qbuf, key, raw, sizeof raw) != ESP_OK) return false;

    size_t o = 0;
    for (const char *p = raw; *p && o + 1 < outsz; p++) {
        if (*p != '%') { out[o++] = *p; continue; }
        if (!p[1] || !p[2]) return false;                        /* truncated escape */
        int v = 0;
        for (int i = 1; i <= 2; i++) {
            const char c = p[i];
            int d;
            if      (c >= '0' && c <= '9') d = c - '0';
            else if (c >= 'a' && c <= 'f') d = c - 'a' + 10;
            else if (c >= 'A' && c <= 'F') d = c - 'A' + 10;
            else return false;                                   /* not a hex pair */
            v = v * 16 + d;
        }
        /* NUL can never be part of any value read here. '/' can never be part of a
         * theme id or a short control value, and refusing it at decode time is what
         * keeps the value the path builder receives identical to the value the
         * validator looked at — unless the caller asked for a path. */
        if (v == 0 || (v == '/' && !allow_slash)) return false;
        out[o++] = (char)v;
        p += 2;
    }
    out[o] = '\0';
    return o > 0;
}

static bool q_param(httpd_req_t *req, const char *key, char *out, size_t outsz)
{
    return q_param_seg(req, key, out, outsz, false);
}

/* The file manager's path reader. Before this existed the FM handlers called plain
 * q_param, so every nested delete and every two-deep listing died as "path is
 * missing": %2F decoded to a refused byte, which is indistinguishable from the
 * parameter being absent. Separators pass here and are judged by orb_sd_fm_path,
 * which owns traversal and segment shape; a traversal still 400s, with the sentence
 * that names the path rather than one that denies ever receiving it. */
static bool q_param_path(httpd_req_t *req, const char *key, char *out, size_t outsz)
{
    return q_param_seg(req, key, out, outsz, true);
}


/* GET /api/v1/screen?to=<slug> - put a registered app on the glass from the LAN.
 *
 * Gated by CONFIG_ORB_DEBUG_HTTP (plan §7 item 7): it is the only route whose
 * whole purpose is measurement, and a build that leaves the bench should not
 * carry a LAN-reachable knob injector. With the symbol off, both this handler and
 * its entry in the uri table are compiled out, so the route 404s rather than
 * answering. host_tz_test.py counts routes textually over this table, so an
 * off-build count is one higher than what registers — the safe direction: the
 * lint refuses cap < count, and an over-count can only ever ask for more room.
 *
 * This exists so the menu and the picker can be verified without a hand on the
 * knob. The encoder is three GPIOs driven only by a human finger, so every other
 * route into lv_screen_load() is unreachable from the bench, and a screen that
 * has never been painted has never actually been looked at. It is a debug door,
 * not a feature: it changes what is displayed and nothing else, cannot reach the
 * card, the radio or the bootloader, and is strictly less capable than the
 * /api/v1/reboot and /api/v1/ota endpoints registered beside it.
 *
 * The switch is requested, not performed: lv_screen_load() touches widgets and
 * belongs on the LVGL task, so the router applies it on its next poll tick. */
#if CONFIG_ORB_DEBUG_HTTP
static esp_err_t h_screen(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");

    char to[24] = "";
    char turn[8] = "";
    char push[4] = "";
    char hold[4] = "";
    const bool have_to   = q_param(req, "to",   to,   sizeof to);
    const bool have_turn = q_param(req, "turn", turn, sizeof turn);
    q_param(req, "push", push, sizeof push);   /* both tested by content below */
    q_param(req, "hold", hold, sizeof hold);

    /* Screen switch and synthetic knob events are the same endpoint because they
     * are one test: go to the menu, arm it, scroll, choose. Keeping them apart
     * would mean a caller had to trust ordering between two URLs. */
    if (have_to) {
        /* A registry slug, resolved by orb_app_find_slug() - no longer a
         * three-way strcmp against input_screen_t values that had to be kept in
         * step with an enum by hand. D35 moved the picker from a compiled alias
         * to an ordinary card row, and card rows have no alias field — so the
         * PWA's historical "?to=hue" is translated here, in the layer that owns
         * routes, to the row's real slug. Every other name is the registry's
         * business: clock and menu are the rows' own slugs, and an app that
         * installs is reachable here the moment it is in the table. */
        if (strcmp(to, "hue") == 0) snprintf(to, sizeof to, "color_picker");
        const orb_app_t *app = orb_app_find_slug(to);
        if (!app) {
            /* The bad value goes to the log, never into the body: it is
             * caller-controlled text, and an error page that repeats it is how a
             * quoting bug becomes someone else's problem. The body names only
             * what the device accepts — and since the registry grew card slugs,
             * it streams them from the table instead of restating a hand-kept
             * list that is wrong the day an app installs. Slugs and aliases are
             * writer-validated to [a-z0-9_] and compiled literals: no escaping. */
            ESP_LOGW(TAG, "screen: unknown to=\"%s\"", to);
            httpd_resp_set_status(req, "400 Bad Request");
            char body[512];
            size_t kn = (size_t)snprintf(body, sizeof body,
                                         "{\"error\":\"unknown app\",\"known\":[");
            bool first = true;
            for (size_t i = 0; i < orb_app_rows(); i++) {
                const orb_app_t *r = orb_app_row(i);
                if (!r) continue;   /* positional span: a free slot is a hole */
                const int w = snprintf(body + kn, sizeof body - kn, "%s\"%s\"",
                                       first ? "" : ",", r->slug);
                if (w < 0 || (size_t)w >= sizeof body - kn - 4) break;
                kn += (size_t)w;
                first = false;
                if (r->alias && r->alias[0]) {
                    const int v = snprintf(body + kn, sizeof body - kn,
                                           ",\"%s\"", r->alias);
                    if (v < 0 || (size_t)v >= sizeof body - kn - 4) break;
                    kn += (size_t)v;
                }
            }
            snprintf(body + kn, sizeof body - kn, "]}");
            return httpd_resp_sendstr(req, body);
        }
        ESP_LOGI(TAG, "screen request -> %s", app->slug);
        input_router_request(app);
    }

    if (have_turn) {
        /* atoi and not strtol: the saturating add in input_router_inject() makes
         * the range irrelevant here, and a rejected 400 for "turn=abc" would just
         * be a slower way of landing on zero. */
        const int32_t d = (int32_t)atoi(turn);
        ESP_LOGI(TAG, "synthetic turn %+ld detent(s)", (long)d);
        input_router_inject(d, false, false);
    }

    if (push[0] == '1') {
        ESP_LOGI(TAG, "synthetic push");
        input_router_inject(0, true, false);
    }

    char pt[8] = "", pe[4] = "";
    bool have_pt = q_param(req, "push_turn", pt, sizeof pt);
    if (have_pt) {
        ESP_LOGI(TAG, "synthetic press-and-turn %+d", atoi(pt));
        input_router_inject_push((int32_t)atoi(pt));
    }
    if (q_param(req, "push_end", pe, sizeof pe) && pe[0] == '1') {
        ESP_LOGI(TAG, "synthetic press-and-turn end");
        input_router_inject_push_end();
        have_pt = true;
    }

    if (hold[0] == '1') {
        /* The escape hatch, exercised over HTTP: an armed screen with a broken
         * long-press is a dial you cannot leave. */
        ESP_LOGI(TAG, "synthetic long-press");
        input_router_inject(0, false, true);
    }

    if (!have_to && !have_turn && !push[0] && !hold[0] && !have_pt) {
        httpd_resp_set_status(req, "400 Bad Request");
        return httpd_resp_sendstr(req,
               "{\"error\":\"to, turn, push, push_turn or hold required\"}");
    }
    return httpd_resp_sendstr(req, "{\"state\":\"accepted\"}");
}
#endif /* CONFIG_ORB_DEBUG_HTTP */

#if CONFIG_ORB_DEBUG_HTTP
/* GET /api/v1/fb?fmt=bmp|raw565&wait=ms&direct=1 — the glass, as bytes.
 *
 * Every claim about a screen so far rested on a log line saying the draw path
 * ran plus a person holding the dial. "It runs" is not "it looks right", and
 * §26's slice 1 status is stuck on exactly that difference. The CO5300 GRAM is
 * write-only, so the panel cannot be read back; the PSRAM mirror IS the frame
 * the panel received, and display_capture_arm() copies it on the LVGL task
 * inside the commit window, so this is one whole displayed frame rather than a
 * screenshot race.
 *
 * Same gate as /api/v1/screen and the same reason (§7 item 7): measurement, not
 * a feature. It reads pixels and changes nothing, cannot reach the card, the
 * radio or the bootloader, and is less capable than the reboot route beside it.
 * At 652 KB it is also the largest response this device makes — a bench-only
 * expense by design. bmp is a plain 24-bit BMP so any viewer opens it with
 * nothing installed; raw565 is little-endian top-down for tools that want
 * pixels rather than a picture of them. One capture at a time: the staging
 * buffer and row scratch are singletons, so a second caller gets 503 rather
 * than interleaved pixels.
 *
 * Two behaviours a bench operator will meet, both measured here rather than
 * predicted. Aborting mid-transfer is NOT free: esp_http_server is one task, so
 * a half-read 652 KB response sits in send() until the socket times out and
 * every other route — /api/v1/status included — answers nothing meanwhile
 * (observed: ~1-2 min of dark API after two Ctrl-C'd grabs, recovering on its
 * own with nothing wedged). Let a grab finish. And ?direct=1 on a screen that
 * repaints can return the frame from before a just-requested switch: it copies
 * what the mirror holds at that instant, which is honest but not what was
 * asked for, so prefer the commit path when a switch is in flight.
 *
 * BMP rows pad to 4 bytes (466*3 = 1398 -> 1400), 932 B less than the row
 * scratch's size. Sending the scratch instead of the padded row shears the
 * frame by a third of its height, and a thumbnail of a round dial does not
 * visibly fail — which is how that one got past review once already.
 */
static esp_err_t h_fb(httpd_req_t *req)
{
    static uint8_t s_row[SCREEN_WIDTH * 3 + 4];   /* one BMP row + pad */
    static bool    s_busy;
    char v[8];
    const bool want_raw = q_param(req, "fmt", v, sizeof v) && !strcmp(v, "raw565");
    const bool go_direct = q_param(req, "direct", v, sizeof v) && v[0] == '1';
    char wbuf[8] = "";
    int wait_ms = 1500;
    if (q_param(req, "wait", wbuf, sizeof wbuf)) {
        wait_ms = atoi(wbuf);
        if (wait_ms < 0) wait_ms = 0;
        if (wait_ms > 8000) wait_ms = 8000;
    }

    if (!display_capture_present()) {
        ESP_LOGW(TAG, "fb: no panel mirror in this build, nothing to capture");
        httpd_resp_set_status(req, "503 Service Unavailable");
        return httpd_resp_sendstr(req, "{\"error\":\"no panel mirror\"}");
    }
    if (s_busy) {
        httpd_resp_set_status(req, "503 Service Unavailable");
        return httpd_resp_sendstr(req, "{\"error\":\"capture already running\"}");
    }
    s_busy = true;

    esp_err_t r = ESP_OK;
    uint32_t seq = 0;
    bool torn = true;
    bool have = false;

    /* Armed only for the commit-synchronised path. display_capture_direct()
     * refuses while ARMED — that refusal is what keeps a commit's copy and a
     * fallback copy from filling the same buffer at once — so arming first
     * would make ?direct=1 structurally unable to ever run. It did exactly
     * that until the first bench capture caught it. */
    if (!go_direct) {
        if (display_capture_arm() != ESP_OK) {
            httpd_resp_set_status(req, "503 Service Unavailable");
            display_capture_disarm();   /* uniform exit: clears an arm this build's older door leaked */
            httpd_resp_sendstr(req, "{\"error\":\"cannot stage capture (psram)\"}");
            s_busy = false;
            return ESP_OK;
        }
        /* The copy happens at the next commit. On the clock that is a frame or
         * two away; a screen that never repaints never commits, and that is
         * what ?direct=1 and the 504 below are for. */
        for (int waited = 0; waited < wait_ms; waited += 10) {
            if (display_capture_ready(&seq, &torn)) { have = true; break; }
            vTaskDelay(pdMS_TO_TICKS(10));
        }
    }
    if (!have && go_direct) {
        r = display_capture_direct(&seq);
        if (r == ESP_OK) { torn = true; have = true; }
    }
    if (!have) {
        if (go_direct) {
            /* Only one thing makes a direct copy refuse: a commit is mid-copy
             * into the same buffer, so another caller armed first. */
            ESP_LOGW(TAG, "fb: direct copy refused, a commit holds the buffer");
            httpd_resp_set_status(req, "503 Service Unavailable");
            display_capture_disarm();   /* if that holder is a stale arm, this request just took it back */
            s_busy = false;
            return httpd_resp_sendstr(req,
                   "{\"error\":\"capture buffer held by a commit\",\"retry\":\"later\"}");
        }
        ESP_LOGW(TAG, "fb: no commit within %d ms; retry with ?direct=1", wait_ms);
        httpd_resp_set_status(req, "504 Gateway Timeout");
        /* The arm this request made and no commit honoured: taken back here,
         * so the slot dies with the request that waited it out instead of
         * wedging every capture that follows — the two-hour door hold of
         * orb-B 2026-10-27 was this line's absence, not the timeout's. */
        display_capture_disarm();
        s_busy = false;
        return httpd_resp_sendstr(req, "{\"error\":\"no frame committed\",\"retry\":\"direct=1\"}");
    }
    r = ESP_OK;

    const uint16_t *src = display_capture_data();
    const size_t total = display_capture_bytes();
    /* Padded row, always: the tool on the other end checks its received length
     * against this number, and a BMP row is 466*3 rounded UP to 4 bytes. */
    const uint32_t img_bytes = want_raw ? (uint32_t)total
        : (uint32_t)(54 + ((SCREEN_WIDTH * 3 + 3) & ~3) * SCREEN_HEIGHT);

    char meta[128];
    snprintf(meta, sizeof meta,
             "seq=%u consistency=%s fmt=%s w=%u h=%u bytes=%u",
             (unsigned)seq, torn ? "torn" : "commit", want_raw ? "raw565" : "bmp",
             (unsigned)SCREEN_WIDTH, (unsigned)SCREEN_HEIGHT, (unsigned)img_bytes);
    httpd_resp_set_type(req, want_raw ? "application/octet-stream" : "image/bmp");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    httpd_resp_set_hdr(req, "X-Orb-FB", meta);

    /* Chunked, never a Content-Length: the whole point is that we do not hold
     * a second 652 KB buffer to size one, and the host tool checks the length
     * against this header instead. */
    /* BMP insists each row start on a 4-byte boundary: 466*3 = 1398 pads to
     * 1400. The first version of this sent 1402 (sizeof the row scratch rather
     * than the padded row), which put every row 2 bytes out of true — a
     * progressive horizontal shear of one third of the frame height that a
     * thumbnail of a round dial does not visibly fail. The pad bytes are zeroed
     * per row, because s_row is static and would otherwise leak the previous
     * row's tail into the next one's padding. */
    const int row_bytes = (SCREEN_WIDTH * 3 + 3) & ~3;
    if (!want_raw) {
        uint8_t hdr[54] = {
            'B', 'M',                        /* 0  signature            */
            0, 0, 0, 0,                      /* 2  file size, patched   */
            0, 0, 0, 0,                      /* 6  reserved             */
            54, 0, 0, 0,                     /* 10 pixel data offset    */
            40, 0, 0, 0,                     /* 14 DIB header size      */
            SCREEN_WIDTH & 255, (SCREEN_WIDTH >> 8) & 255, 0, 0,   /* 18 width  */
            SCREEN_HEIGHT & 255, (SCREEN_HEIGHT >> 8) & 255, 0, 0, /* 22 height */
            1, 0,                            /* 26 planes               */
            24, 0,                           /* 28 bits per pixel       */
            0, 0, 0, 0,                      /* 30 BI_RGB               */
            0, 0, 0, 0,                      /* 34 image size           */
            0, 0, 0, 0,                      /* 38 x pixels per metre   */
            0, 0, 0, 0,                      /* 42 y pixels per metre   */
            0, 0, 0, 0,                      /* 46 colours used         */
            0, 0, 0, 0 };                    /* 50 important colours    */
        const uint32_t sz = img_bytes;
        hdr[2] = (uint8_t)sz;  hdr[3] = (uint8_t)(sz >> 8);
        hdr[4] = (uint8_t)(sz >> 16); hdr[5] = (uint8_t)(sz >> 24);
        if (httpd_resp_send_chunk(req, (const char *)hdr, 54) != ESP_OK) r = ESP_FAIL;
        /* Bottom-up, as BMP requires: row 0 of the file is the panel's last. */
        for (int y = SCREEN_HEIGHT - 1; y >= 0 && r == ESP_OK; y--) {
            uint8_t *o = s_row;
            const uint16_t *in = src + (size_t)y * SCREEN_WIDTH;
            for (int x = 0; x < SCREEN_WIDTH; x++, in++, o += 3) {
                const uint16_t p = __builtin_bswap16(*in);   /* wire -> native */
                const uint32_t r5 = (p >> 11) & 0x1F, g6 = (p >> 5) & 0x3F,
                               b5 = p & 0x1F;
                o[0] = (uint8_t)((b5 << 3) | (b5 >> 2));
                o[1] = (uint8_t)((g6 << 2) | (g6 >> 4));
                o[2] = (uint8_t)((r5 << 3) | (r5 >> 2));
            }
            memset(o, 0, (size_t)row_bytes - (size_t)SCREEN_WIDTH * 3);
            if (httpd_resp_send_chunk(req, (const char *)s_row,
                                      row_bytes) != ESP_OK) r = ESP_FAIL;
        }
    } else {
        for (int y = 0; y < SCREEN_HEIGHT && r == ESP_OK; y++) {
            const uint16_t *in = src + (size_t)y * SCREEN_WIDTH;
            uint16_t *o = (uint16_t *)(void *)s_row;
            for (int x = 0; x < SCREEN_WIDTH; x++) o[x] = __builtin_bswap16(in[x]);
            if (httpd_resp_send_chunk(req, (const char *)s_row,
                                      SCREEN_WIDTH * 2) != ESP_OK) r = ESP_FAIL;
        }
    }
    if (r == ESP_OK && httpd_resp_send_chunk(req, NULL, 0) != ESP_OK) r = ESP_FAIL;

    /* Uniform exit, not a fix for this path (a served frame is READY, which
     * disarm never touches): an arm this request waited into READY cannot
     * strand, and neither can one that never landed. */
    display_capture_disarm();
    ESP_LOGI(TAG, "fb: served %u B %s seq=%u %s%s", (unsigned)img_bytes,
             want_raw ? "raw565" : "bmp", (unsigned)seq, torn ? "torn" : "commit",
             r == ESP_OK ? "" : " (client aborted)");
    s_busy = false;
    return r;
}
#endif /* CONFIG_ORB_DEBUG_HTTP */
#if CONFIG_ORB_DEBUG_HTTP
/* POST /api/v1/debug/panic?kind=abort|fault&confirm=CRASH — the bench's deliberate
 * crash, the only way to prove orb_panic.c's record before a real crash needs it. A
 * debug door like the two above (a shelf build compiles it out), and the confirm
 * word keeps a stray POST from taking a dial down. */
static esp_err_t h_debug_panic(httpd_req_t *req)
{
    char kind[12] = "", confirm[8] = "";
    httpd_resp_set_type(req, "application/json");
    if (!q_param(req, "kind", kind, sizeof kind) || !q_param(req, "confirm", confirm, sizeof confirm) ||
        strcmp(confirm, "CRASH") != 0 ||
        (strcmp(kind, "abort") && strcmp(kind, "fault"))) {
        httpd_resp_set_status(req, "400 Bad Request");
        return httpd_resp_sendstr(req, "{\"error\":\"kind=abort|fault and confirm=CRASH\"}");
    }
    httpd_resp_sendstr(req, "{\"state\":\"crashing\"}");
    vTaskDelay(pdMS_TO_TICKS(300));   /* the reply's flush window, as h_reboot leaves */
    ESP_LOGW(TAG, "debug: deliberate panic, kind %s", kind);
    if (!strcmp(kind, "abort")) abort();
    *(volatile uint32_t *)0 = 0;
    return ESP_OK;
}
#endif /* CONFIG_ORB_DEBUG_HTTP */

/* GET /api/v1/theme_cache — theme-cache-plan §2.1: what each app wears, the order the apps
 * were last on the glass, and what the pool holds (voice banks and display entries). */
static esp_err_t h_theme_cache(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    char *b = heap_caps_malloc(4096, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (!b) return httpd_resp_sendstr(req, "{\"error\":\"no memory\"}");
    const size_t n = orb_theme_cache_json(b, 4096);
    const esp_err_t e = httpd_resp_send(req, b, (ssize_t)n);
    heap_caps_free(b);
    return e;
}

#if CONFIG_ORB_DEBUG_HTTP
/* GET /api/v1/debug/map_view?place=0&radius_m=N[&rot=DEG][&dash=1][&slot=7][&dump=1]
 * radar-plan R3: a real view through orb_map_open on a spare app slot, timed from the
 * open to READY (the map task's card read, check and render), with its landmarks and
 * where orb_map_project puts home and DFW's airport. dump=1 answers the raster. */
static esp_err_t h_debug_map_view(httpd_req_t *req)
{
    char v[24];
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    const int place = q_param(req, "place", v, sizeof v) ? atoi(v) : 0;
    const int slot = q_param(req, "slot", v, sizeof v) ? atoi(v) : 7;
    orb_map_req_t r = { .radius_m = q_param(req, "radius_m", v, sizeof v) ? atoi(v) : 100000,
                        .rot_cdeg = q_param(req, "rot", v, sizeof v) ? (int32_t)(strtof(v, NULL) * 100) : 0,
                        .role_on = 0xFFFF, .mark_on = 0x0B };
    static const uint8_t WID[][2] = { { 4, 1 }, { 5, 1 }, { 6, 2 }, { 7, 1 }, { 8, 2 }, { 12, 2 } };
    for (size_t i = 0; i < sizeof WID / sizeof WID[0]; i++) r.width[WID[i][0]] = WID[i][1];
    if (q_param(req, "dash", v, sizeof v) && v[0] == '1') { r.dash[5] = 1; r.dash[7] = 2; r.dash[8] = 4; }
    const bool dump = q_param(req, "dump", v, sizeof v) && v[0] == '1';
    const int64_t t0 = esp_timer_get_time();
    const int32_t h = orb_map_open(slot, place, &r);
    int32_t st = h > 0 ? ORB_MAP_RENDERING : h;
    while (h > 0 && (st = orb_map_ready(slot, h)) == ORB_MAP_RENDERING && esp_timer_get_time() - t0 < 15000000)
        vTaskDelay(pdMS_TO_TICKS(10));
    const double ms = (esp_timer_get_time() - t0) / 1000.0;
    if (dump && st == ORB_MAP_READY) {
        httpd_resp_set_type(req, "application/octet-stream");
        const esp_err_t e = httpd_resp_send(req, (const char *)orb_map_raster_of(slot, h), ORB_MAP_RASTER_B);
        orb_map_close(slot, h);
        return e;
    }
    char *b = heap_caps_malloc(1400, MALLOC_CAP_SPIRAM);
    if (!b) return httpd_resp_send_500(req);
    int n = snprintf(b, 1400, "{\"h\":%ld,\"state\":%ld,\"ms\":%.1f,\"radius_m\":%ld,\"marks\":[",
                     (long)h, (long)st, ms, (long)r.radius_m);
    orb_map_markrec_t m;
    int k = 0;
    for (; k < 8 && orb_map_mark(slot, h, k, &m) == ORB_MAP_READY; k++)
        n += snprintf(b + n, 1400 - (size_t)n, "%s{\"name\":\"%s\",\"kind\":%u,\"rank\":%u,\"x\":%d,\"y\":%d}",
                      k ? "," : "", m.name, m.kind, m.rank, m.x, m.y);
    orb_home_t home;
    int32_t hx = -1, hy = -1, ax = -1, ay = -1;
    if (orb_home_get(&home)) orb_map_project(slot, h, home.lat_e6, home.lon_e6, &hx, &hy);
    orb_map_project(slot, h, 32899800, -97040300, &ax, &ay);
    uint32_t rn, lm, nf, fb;
    orb_map_stats(&rn, &lm, &nf, &fb);
    snprintf(b + n, 1400 - (size_t)n, "],\"home_xy\":[%ld,%ld],\"dfw_xy\":[%ld,%ld],\"renders\":%lu,\"last_ms\":%lu,"
             "\"files\":%lu,\"file_bytes\":%lu,\"psram_free\":%u,\"int_free\":%u}",
             (long)hx, (long)hy, (long)ax, (long)ay, (unsigned long)rn, (unsigned long)lm, (unsigned long)nf,
             (unsigned long)fb, (unsigned)heap_caps_get_free_size(MALLOC_CAP_SPIRAM),
             (unsigned)heap_caps_get_free_size(MALLOC_CAP_INTERNAL));
    orb_map_close(slot, h);
    httpd_resp_set_type(req, "application/json");
    const esp_err_t e = httpd_resp_sendstr(req, b);
    heap_caps_free(b);
    return e;
}

/* GET /api/v1/debug/live?order=N[&layer=0|1][&argb=HEX][&place=0&radius_m=M][&png=REL][&sx=23&sy=23][&wait_ms=3000][&veto=1]
 * radar-plan R3c: a stage live layer under whatever app is on the glass. Opens it at
 * order N filled with argb (default 0: clear), draws the place's map into it through a
 * half-clear scope palette when radius_m is given, then a LibreWXR frame from the card
 * through a rain ramp when png is, each timed on the stage's own frame. order=-1 frees it. */
static esp_err_t h_debug_live(httpd_req_t *req)
{
    char v[96];
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    httpd_resp_set_type(req, "application/json");
    static stage_live_bench_t io;
    memset(&io, 0, sizeof io);
    io.layer = q_param(req, "layer", v, sizeof v) ? atoi(v) : 0;
    io.order = q_param(req, "order", v, sizeof v) ? atoi(v) : 10;
    io.argb = q_param(req, "argb", v, sizeof v) ? (uint32_t)strtoul(v, NULL, 16) : 0;
    io.veto = q_param(req, "veto", v, sizeof v) ? (int8_t)(v[0] == '1') : -1;
    const int slot = 7;
    int32_t h = 0, st = 0;
    int64_t map_ms = 0;
    if (q_param(req, "radius_m", v, sizeof v)) {
        orb_map_req_t r = { .radius_m = atoi(v), .role_on = 0xFFFF, .mark_on = 0x0B };
        static const uint8_t WID[][2] = { { 4, 1 }, { 5, 1 }, { 6, 2 }, { 7, 1 }, { 8, 2 }, { 9, 1 }, { 12, 2 } };
        for (size_t i = 0; i < sizeof WID / sizeof WID[0]; i++) r.width[WID[i][0]] = WID[i][1];
        r.dash[7] = 2;
        const int place = q_param(req, "place", v, sizeof v) ? atoi(v) : 0;
        const int64_t t0 = esp_timer_get_time();
        h = orb_map_open(slot, place, &r);
        st = h > 0 ? ORB_MAP_RENDERING : h;
        while (h > 0 && (st = orb_map_ready(slot, h)) == ORB_MAP_RENDERING && esp_timer_get_time() - t0 < 15000000)
            vTaskDelay(pdMS_TO_TICKS(10));
        map_ms = (esp_timer_get_time() - t0) / 1000;
        if (st == ORB_MAP_READY) {
            io.ras = orb_map_raster_of(slot, h);
            static const uint32_t PAL[16] = {
                0x00000000, 0xA0102030, 0xA0283848, 0xC0204870, 0xC0306090, 0xD0606870,
                0xF0A0A8B0, 0xE0708090, 0xF0C0C8D0, 0xF0507090, 0xFFFFFFFF, 0xFFFFC040,
                0xFFE0E0E0, 0, 0, 0 };
            memcpy(io.pal, PAL, sizeof PAL);
            io.pal[0] = 0x80081828;              /* water */
        }
    }
    uint8_t *png = NULL;
    uint32_t *ramp = NULL;
    if (q_param(req, "png", v, sizeof v) && !strstr(v, "..")) {
        char full[128];
        snprintf(full, sizeof full, ORB_SD_BASE "/%s", v);
        struct stat sb;
        orb_sd_lock();
        if (stat(full, &sb) == 0 && sb.st_size > 0 && sb.st_size < 512 * 1024 &&
            (png = heap_caps_malloc((size_t)sb.st_size, MALLOC_CAP_SPIRAM))) {
            FILE *f = fopen(full, "rb");
            if (!f || fread(png, 1, (size_t)sb.st_size, f) != (size_t)sb.st_size) { heap_caps_free(png); png = NULL; }
            if (f) fclose(f);
        }
        orb_sd_unlock();
        ramp = heap_caps_calloc(256, 4, MALLOC_CAP_SPIRAM);
        if (png && ramp) {
            /* raw dBZ = v/2 - 32 from 10 dBZ (v 84): green, yellow, red, magenta */
            for (int i = 84; i < 256; i++) {
                const int dbz = i / 2 - 32;
                ramp[i] = dbz < 25 ? 0xC000B040 : dbz < 35 ? 0xD020E020 : dbz < 45 ? 0xE0F0E000
                        : dbz < 55 ? 0xF0F03010 : 0xFFE020E0;
            }
            io.png = png;
            io.png_len = (uint32_t)sb.st_size;
            io.png_pal = ramp;
            io.png_sx = q_param(req, "sx", v, sizeof v) ? atoi(v) : 23;
            io.png_sy = q_param(req, "sy", v, sizeof v) ? atoi(v) : 23;
        }
    }
    const bool ran = stage_bench_live(&io, q_param(req, "wait_ms", v, sizeof v) ? atoi(v) : 3000);
    if (h > 0) orb_map_close(slot, h);
    heap_caps_free(png);
    heap_caps_free(ramp);
    char b[400];
    snprintf(b, sizeof b, "{\"ran\":%s,\"rc\":%ld,\"order\":%ld,\"map_state\":%ld,\"map_ms\":%lld,"
             "\"open_ms\":%.1f,\"roles_ms\":%.1f,\"png_rc\":%ld,\"png_ms\":%.1f,\"l4\":%s,\"rows\":%d,"
             "\"psram_free\":%u,\"int_free\":%u}",
             ran ? "true" : "false", (long)io.rc, (long)io.order, (long)st, (long long)map_ms,
             io.open_us / 1000.0, io.roles_us / 1000.0, (long)io.png_rc, io.png_us / 1000.0,
             io.l4 ? "true" : "false", io.rows,
             (unsigned)heap_caps_get_free_size(MALLOC_CAP_SPIRAM),
             (unsigned)heap_caps_get_free_size(MALLOC_CAP_INTERNAL));
    return httpd_resp_sendstr(req, b);
}

static int png_bench_row(void *ctx, int y, const uint8_t *idx, int w)
{
    uint32_t *nz = ctx;
    (void)y;
    for (int x = 0; x < w; x++) nz[0] += idx[x] != 0;
    return 0;
}

/* GET /api/v1/debug/png_bench?path=REL[&n=3] — radar-plan R3: orb_png8_decode's time on the
 * S3 for an indexed PNG on the card (a LibreWXR frame), and its echo pixels. */
/* GET /api/v1/debug/time?warp=<seconds> — every wall-clock reading moved by `seconds` (0 ends
 * it), so a bench reaches the hour's chime without waiting for it. */
/* Memory plan step 1 (owner, 2026-11-21): the general PSRAM heap's big blocks — who holds what
 * now, the last ones freed and how long they lived, and the heap's worst moment (orb_bigalloc.h). */
static esp_err_t h_debug_heap(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    char v[4];
    const bool with_int = q_param(req, "int", v, sizeof v) && v[0] == '1';
    const size_t cap = with_int ? 80 * 1024 : 12 * 1024;   /* the table twice: now and at the low */
    char *b = heap_caps_malloc(cap, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (!b) return httpd_resp_sendstr(req, "{\"error\":\"no memory\"}");
    const int n = orb_bigalloc_json(b, cap, with_int);
    if (n <= 0 || (size_t)n >= cap) {
        heap_caps_free(b);
        return httpd_resp_sendstr(req, "{\"error\":\"too large\"}");
    }
    /* small pieces: this is read when internal RAM is short, and one big send needs whole
     * segments' worth of lwIP buffers at once */
    esp_err_t e = ESP_OK;
    for (int at = 0; e == ESP_OK && at < n; at += 512)
        e = httpd_resp_send_chunk(req, b + at, n - at < 512 ? n - at : 512);
    if (e == ESP_OK) e = httpd_resp_send_chunk(req, NULL, 0);
    heap_caps_free(b);
    return e;
}

static esp_err_t h_debug_time(httpd_req_t *req)
{
    char v[16];
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    httpd_resp_set_type(req, "application/json");
    const int32_t w = q_param(req, "warp", v, sizeof v) ? (int32_t)atol(v) : 0;
    orb_time_warp(w);
    char b[48];
    snprintf(b, sizeof b, "{\"warp\":%ld}", (long)w);
    return httpd_resp_sendstr(req, b);
}

/* GET /api/v1/debug/fill?id=<stem>&chunk=<KB>&pace=<ms>&urgent=0|1 — theme-cache-plan C0: a fill's
 * copy into the pool's free space under the running dial, timed per phase into the log. */
static esp_err_t h_debug_fill(httpd_req_t *req)
{
    char id[64] = "", v[8];
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    if (q_param(req, "result", v, sizeof v)) {
        httpd_resp_set_type(req, "text/plain");
        return httpd_resp_sendstr(req, orb_theme_bench_fill_last());
    }
    httpd_resp_set_type(req, "application/json");
    if (q_param(req, "stale", id, sizeof id)) {
        const esp_err_t e = orb_theme_bench_stale(id);
        char b[80];
        snprintf(b, sizeof b, "{\"stale\":%s,\"err\":\"%s\"}", e == ESP_OK ? "true" : "false", esp_err_to_name(e));
        return httpd_resp_sendstr(req, b);
    }
    if (q_param(req, "evict", id, sizeof id)) {
        const esp_err_t e = orb_theme_bench_evict(id);
        char b[80];
        snprintf(b, sizeof b, "{\"evicting\":%s,\"err\":\"%s\"}", e == ESP_OK ? "true" : "false", esp_err_to_name(e));
        return httpd_resp_sendstr(req, b);
    }
    if (!q_param(req, "id", id, sizeof id)) return httpd_resp_sendstr(req, "{\"error\":\"id\"}");
    const uint32_t chunk = q_param(req, "chunk", v, sizeof v) ? (uint32_t)atoi(v) : 32;
    const bool urgent = !q_param(req, "urgent", v, sizeof v) || v[0] != '0';
    const uint32_t pace = q_param(req, "pace", v, sizeof v) ? (uint32_t)atoi(v) : 0;
    const esp_err_t e = orb_theme_bench_fill(id, chunk, pace, urgent);
    char b[96];
    snprintf(b, sizeof b, "{\"posted\":%s,\"err\":\"%s\"}", e == ESP_OK ? "true" : "false", esp_err_to_name(e));
    return httpd_resp_sendstr(req, b);
}

static esp_err_t h_debug_png_bench(httpd_req_t *req)
{
    char rel[96] = "", v[8];
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    httpd_resp_set_type(req, "application/json");
    if (!q_param(req, "path", rel, sizeof rel) || strstr(rel, "..")) return httpd_resp_sendstr(req, "{\"error\":\"path\"}");
    int n = q_param(req, "n", v, sizeof v) ? atoi(v) : 3;
    if (n < 1 || n > 20) n = 3;
    char full[128];
    snprintf(full, sizeof full, ORB_SD_BASE "/%s", rel);
    struct stat st;
    orb_sd_lock();
    const bool ok = stat(full, &st) == 0 && st.st_size > 0 && st.st_size < 512 * 1024;
    uint8_t *buf = ok ? heap_caps_malloc((size_t)st.st_size, MALLOC_CAP_SPIRAM) : NULL;
    FILE *f = buf ? fopen(full, "rb") : NULL;
    const bool got = f && fread(buf, 1, (size_t)st.st_size, f) == (size_t)st.st_size;
    if (f) fclose(f);
    orb_sd_unlock();
    void *scratch = heap_caps_malloc(orb_png8_scratch_size(), MALLOC_CAP_SPIRAM);
    int rc = -99, w = 0, hh = 0;
    uint32_t nz = 0;
    int64_t best = INT64_MAX;
    if (got && scratch) {
        orb_png8_info(buf, (size_t)st.st_size, &w, &hh);
        for (int i = 0; i < n; i++) {
            nz = 0;
            const int64_t t0 = esp_timer_get_time();
            rc = orb_png8_decode(buf, (size_t)st.st_size, scratch, orb_png8_scratch_size(), png_bench_row, &nz);
            const int64_t dt = esp_timer_get_time() - t0;
            if (dt < best) best = dt;
        }
    }
    char b[200];
    snprintf(b, sizeof b, "{\"rc\":%d,\"bytes\":%ld,\"w\":%d,\"h\":%d,\"echo_px\":%lu,\"best_ms\":%.1f,\"scratch\":%u}",
             rc, got ? (long)st.st_size : -1L, w, hh, (unsigned long)nz, best == INT64_MAX ? 0.0 : best / 1000.0,
             (unsigned)orb_png8_scratch_size());
    heap_caps_free(buf);
    heap_caps_free(scratch);
    return httpd_resp_sendstr(req, b);
}

/* GET /api/v1/debug/card_bench?op=write|read&n=18&kb=200&pace=250&bounce=0|1 — radar frames on
 * the card, benched before they are designed (owner, 2026-11-09): write n files of kb KB under
 * /sd/radar-bench, or read them in turn as a loop would, pace ms apart, each into PSRAM, either
 * straight (FatFs bounces every sector) or through a lent display tile (multi-block reads). Each
 * file under the card lock, as an app's read would be; min/avg/max per file. */
/* ---- gallery-plan gal1: the bench door measures the engine (op=jpeg) ---------------------
 * The conversion is main/gallery/orb_photo.c's now — everything that knows a JPEG library
 * lives behind that seam, the wrap pair with it. This is the door: parse the query, refuse
 * what must not be asked, call the bench, answer, and log the line G0 logged. */
static esp_err_t jb_door_sink(const void *p, size_t n, void *arg)
{
    return httpd_resp_send_chunk((httpd_req_t *)arg, (const char *)p, n) == ESP_OK;
}

static esp_err_t jb_door(httpd_req_t *req)
{
    char rel[96] = "", v[8];
    if (!q_param(req, "path", rel, sizeof rel) || strstr(rel, ".."))
        return httpd_resp_sendstr(req, "{\"error\":\"path\"}");
    orb_photo_bench_opts_t o = { .scale = -1, .chunk_kb = 32, .write = 1, .prev = 1 };
    if (q_param(req, "scale", v, sizeof v)) o.scale = atoi(v);
    o.chunk_kb = q_param(req, "chunk", v, sizeof v) ? atoi(v) : 32;
    o.tile = q_param(req, "tile", v, sizeof v) && v[0] == '1';
    o.write = !q_param(req, "write", v, sizeof v) || v[0] != '0';
    o.send = q_param(req, "send", v, sizeof v) ? atoi(v) : 0;
    o.ws_int = q_param(req, "ws", v, sizeof v) && !strcmp(v, "int");
    o.enc_int = q_param(req, "encmem", v, sizeof v) && !strcmp(v, "int");
    o.prev = !q_param(req, "prev", v, sizeof v) || v[0] != '0';
    o.quality = q_param(req, "q", v, sizeof v) ? atoi(v) : 0;   /* 0 = the shipped 75 */
    if (o.chunk_kb < 4 || o.chunk_kb > 256)
        return httpd_resp_sendstr(req, "{\"error\":\"chunk 4-256\"}");
    if (orb_sd_ensure_mounted() != ESP_OK)
        return httpd_resp_sendstr(req, "{\"error\":\"no card\"}");

    char full[128];
    snprintf(full, sizeof full, ORB_SD_BASE "/%s", rel);
    o.path = full;
    EXT_RAM_BSS_ATTR static char out[1408];        /* PSRAM: the httpd stack is 8 KB */
    if (o.send == 1 || o.send == 2) {              /* the echoes G0 sent, as chunks now */
        httpd_resp_set_type(req, o.send == 2 ? "image/jpeg" : "application/octet-stream");
        o.sink = jb_door_sink;
        o.sink_arg = req;
    }
    const int err = orb_photo_bench(&o, out, sizeof out);
    ESP_LOGI(TAG, "jpeg_bench %s: %s", rel, out);
    if (o.sink && err == 0) {
        httpd_resp_send_chunk(req, NULL, 0);
        return ESP_OK;
    }
    if (o.sink) httpd_resp_set_type(req, "application/json");
    return httpd_resp_sendstr(req, out);
}
static esp_err_t h_debug_card_bench(httpd_req_t *req)
{
    char op[8] = "", v[8];
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    httpd_resp_set_type(req, "application/json");
    (void)q_param(req, "op", op, sizeof op);
    if (!strcmp(op, "jpeg")) return jb_door(req);
    const int n = q_param(req, "n", v, sizeof v) ? atoi(v) : 18;
    const int kb = q_param(req, "kb", v, sizeof v) ? atoi(v) : 200;
    const int pace = q_param(req, "pace", v, sizeof v) ? atoi(v) : 250;
    const bool bounce = q_param(req, "bounce", v, sizeof v) && v[0] == '1';
    const bool wr = !strcmp(op, "write");
    const uint32_t f0 = display_frames();
    const int64_t w0 = esp_timer_get_time();
    if (!strcmp(op, "idle")) {                      /* the same window with no card at all */
        const int ms = q_param(req, "ms", v, sizeof v) ? atoi(v) : 5000;
        vTaskDelay(pdMS_TO_TICKS(ms > 0 && ms <= 20000 ? ms : 5000));
        char b[96];
        snprintf(b, sizeof b, "{\"op\":\"idle\",\"fps\":%.1f}",
                 (display_frames() - f0) * 1e6 / (double)(esp_timer_get_time() - w0));
        return httpd_resp_sendstr(req, b);
    }
    if ((!wr && strcmp(op, "read")) || n < 1 || n > 24 || kb < 1 || kb > 256 || pace < 0 || pace > 2000)
        return httpd_resp_sendstr(req, "{\"error\":\"op=write|read|idle, n 1-24, kb 1-256, pace 0-2000\"}");
    const size_t size = (size_t)kb * 1024u;
    uint8_t *buf = heap_caps_malloc(size, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (!buf) return httpd_resp_sendstr(req, "{\"error\":\"no PSRAM\"}");
    if (wr) for (size_t i = 0; i < size; i++) buf[i] = (uint8_t)(i * 2654435761u >> 24);
    if (orb_sd_ensure_mounted() != ESP_OK) { heap_caps_free(buf); return httpd_resp_sendstr(req, "{\"error\":\"no card\"}"); }
    if (wr) mkdir(ORB_SD_BASE "/radar-bench", 0777);
    int64_t mn = INT64_MAX, mx = 0, sum = 0;
    int done = 0, short_reads = 0, tiled = 0;
    for (int i = 0; i < n; i++) {
        char path[64];
        snprintf(path, sizeof path, ORB_SD_BASE "/radar-bench/f%02d.bin", i);
        const int64_t t0 = esp_timer_get_time();
        orb_sd_lock();
        size_t got = 0;
        if (wr) {
            const int fd = open(path, O_WRONLY | O_CREAT | O_TRUNC, 0666);
            size_t tsz = 0;
            uint8_t *t = (fd >= 0 && bounce) ? display_tile_lend(&tsz) : NULL;
            tsz &= ~(size_t)511u;
            if (t) tiled++;
            while (fd >= 0 && got < size) {
                const size_t ask = t ? (size - got < tsz ? size - got : tsz) : size - got;
                if (t) memcpy(t, buf + got, ask);
                const ssize_t r = write(fd, t ? t : buf + got, ask);
                if (r <= 0) { ESP_LOGW(TAG, "card_bench: write %s at %u: %d (errno %d)", path, (unsigned)got, (int)r, errno); break; }
                got += (size_t)r;
            }
            if (t) display_tile_return(t);
            if (fd >= 0 && close(fd) != 0) ESP_LOGW(TAG, "card_bench: close %s: errno %d", path, errno);
            if (fd < 0) ESP_LOGW(TAG, "card_bench: open %s: errno %d", path, errno);
        } else {
            const int fd = open(path, O_RDONLY);
            size_t tsz = 0;
            uint8_t *t = (fd >= 0 && bounce) ? display_tile_lend(&tsz) : NULL;
            tsz &= ~(size_t)511u;
            if (t) tiled++;
            while (fd >= 0 && got < size) {
                const size_t ask = t ? (size - got < tsz ? size - got : tsz) : size - got;
                const ssize_t r = read(fd, t ? t : buf + got, ask);
                if (r <= 0) break;
                if (t) memcpy(buf + got, t, (size_t)r);
                got += (size_t)r;
            }
            if (t) display_tile_return(t);
            if (fd >= 0) close(fd);
        }
        orb_sd_unlock();
        const int64_t dt = esp_timer_get_time() - t0;
        if (got != size) { short_reads++; continue; }
        done++;
        sum += dt;
        if (dt < mn) mn = dt;
        if (dt > mx) mx = dt;
        if (!wr && pace) vTaskDelay(pdMS_TO_TICKS(pace));
    }
    heap_caps_free(buf);
    const double fps = (display_frames() - f0) * 1e6 / (double)(esp_timer_get_time() - w0);
    char b[288];
    const double avg = done ? (double)sum / done / 1000.0 : 0.0;
    snprintf(b, sizeof b, "{\"op\":\"%s\",\"files\":%d,\"kb\":%d,\"bounce\":%s,\"tiled\":%d,\"short\":%d,"
             "\"min_ms\":%.1f,\"avg_ms\":%.1f,\"max_ms\":%.1f,\"kb_s\":%.0f,\"fps\":%.1f}",
             op, done, kb, bounce ? "true" : "false", tiled, short_reads,
             mn == INT64_MAX ? 0.0 : mn / 1000.0, avg, mx / 1000.0, avg > 0 ? kb / (avg / 1000.0) : 0.0, fps);
    return httpd_resp_sendstr(req, b);
}

/* GET /api/v1/debug/frames?ms=N — the clock bench steps' readout (docs/specs/
 * clock-bench-prototypes.md: "the fps holds and p95 moves under 5 %, 60 s after a 10 s
 * settle"). With ms (1..60000; more is capped to 60000 and the answer says "capped":true)
 * it opens a window over the frames the display sends to the panel and answers 202 at
 * once; a window already open answers 409 busy. Without ms it polls: running (left_ms),
 * done (frames, fps, mean/p50/p95/max frame interval in us, PSRAM free and largest block
 * after the samples are freed), or idle. The httpd task never sleeps out the window
 * (card_bench?op=idle does, which is why it stops at 20 s): the caller polls after
 * poll_after_ms. The samples are a PSRAM block, allocated at the start and freed by the
 * poll that closes the window (orb_frames.c). */
static esp_err_t h_debug_frames(httpd_req_t *req)
{
    char v[16] = "";
    EXT_RAM_BSS_ATTR static char b[448];   /* PSRAM: the answer, as the other bench doors */
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    httpd_resp_set_type(req, "application/json");
    uint32_t ms = 0;
    bool capped = false;
    const int pr = orb_frames_parse_ms(q_param(req, "ms", v, sizeof v) ? v : NULL, &ms, &capped);
    if (pr == -2) {
        httpd_resp_set_status(req, "400 Bad Request");
        return httpd_resp_sendstr(req, "{\"error\":\"ms 1-60000\"}");
    }
    if (pr == -1) {
        orb_frames_poll(b, sizeof b);
        return httpd_resp_sendstr(req, b);
    }
    switch (orb_frames_start(ms, capped, b, sizeof b)) {
    case ORB_FRAMES_STARTED: httpd_resp_set_status(req, "202 Accepted"); break;
    case ORB_FRAMES_BUSY:    httpd_resp_set_status(req, "409 Conflict"); break;
    default:                 httpd_resp_set_status(req, "503 Service Unavailable"); break;
    }
    ESP_LOGI(TAG, "debug/frames ms=%u: %s", (unsigned)ms, b);
    return httpd_resp_sendstr(req, b);
}

/* GET /api/v1/debug/usb?do=share|stop — the dial's USB disk row, pressed from the bench: share
 * arms the claim and restarts this boot into the reader (owner, 2026-11-19: never a live
 * handover), stop reboots out of an open window (orb_usb_msc.c). */
static esp_err_t h_debug_usb(httpd_req_t *req)
{
    char v[8] = "";
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    httpd_resp_set_type(req, "application/json");
    (void)q_param(req, "do", v, sizeof v);
    const esp_err_t e = !strcmp(v, "share") ? orb_usb_msc_request_start()
                      : !strcmp(v, "stop")  ? orb_usb_msc_request_stop()
                      : ESP_ERR_INVALID_ARG;
    char b[96];
    snprintf(b, sizeof b, "{\"do\":\"%s\",\"err\":\"%s\",\"state\":\"%s\"}", v,
             esp_err_to_name(e), orb_usb_msc_state());
    return httpd_resp_sendstr(req, b);
}

/* GET /api/v1/debug/swap_band?mode=0|1|2&n=3 — trial: a live swap's repaint in one blip (0),
 * in bands top to bottom (1) or interlaced rows (2), over n commits (orb_gfx.c). */
static esp_err_t h_debug_swap_band(httpd_req_t *req)
{
    char v[8] = "";
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    httpd_resp_set_type(req, "application/json");
    int mode = gfx_swap_band_mode(), n = gfx_swap_band_n();
    if (q_param(req, "mode", v, sizeof v)) mode = atoi(v);
    if (q_param(req, "n", v, sizeof v)) n = atoi(v);
    gfx_swap_band_set(mode, n);
    char b[48];
    snprintf(b, sizeof b, "{\"mode\":%d,\"n\":%d}", gfx_swap_band_mode(), gfx_swap_band_n());
    return httpd_resp_sendstr(req, b);
}
#endif /* CONFIG_ORB_DEBUG_HTTP */

#if CONFIG_ORB_DEBUG_HTTP
/* map_bench's background reader (radar-plan §2.12, R0): a task that reads one map file
 * over and over, in 32 KB pieces under the card lock, for a set time, so a hub-style
 * write can be timed beside it. It keeps the longest wait for the lock and the longest
 * hold, which is what the scheduling rules are about. */
static struct {
    volatile bool running;
    char path[128];
    int seconds;
    bool yield;
    int64_t yielded_us;
    uint32_t reads, pieces, bytes;
    int64_t wait_max_us, hold_max_us, wait_sum_us;
} s_mapbg;

static void map_bg_task(void *arg)
{
    (void)arg;
    const size_t PIECE = 32 * 1024;
    uint8_t *buf = heap_caps_malloc(PIECE, MALLOC_CAP_SPIRAM);
    const int64_t end = esp_timer_get_time() + (int64_t)s_mapbg.seconds * 1000000;
    while (buf && esp_timer_get_time() < end) {
        for (size_t off = 0;; off += PIECE) {
            /* Writes win (§2.12): stand aside while the card was written in the last second. */
            if (s_mapbg.yield) {
                const int64_t y0 = esp_timer_get_time();
                while (orb_sd_write_idle_ms() < 1000 && esp_timer_get_time() < end) vTaskDelay(pdMS_TO_TICKS(50));
                s_mapbg.yielded_us += esp_timer_get_time() - y0;
            }
            const int64_t t0 = esp_timer_get_time();
            orb_sd_lock();
            const int64_t t1 = esp_timer_get_time();
            FILE *f = fopen(s_mapbg.path, "rb");
            size_t got = 0;
            if (f && fseek(f, (long)off, SEEK_SET) == 0) got = fread(buf, 1, PIECE, f);
            if (f) fclose(f);
            orb_sd_unlock();
            const int64_t t2 = esp_timer_get_time();
            if (t1 - t0 > s_mapbg.wait_max_us) s_mapbg.wait_max_us = t1 - t0;
            if (t2 - t1 > s_mapbg.hold_max_us) s_mapbg.hold_max_us = t2 - t1;
            s_mapbg.wait_sum_us += t1 - t0;
            s_mapbg.pieces++;
            s_mapbg.bytes += got;
            if (got < PIECE) break;
        }
        s_mapbg.reads++;
        vTaskDelay(pdMS_TO_TICKS(20));               /* a renderer between reads, roughly */
    }
    heap_caps_free(buf);
    s_mapbg.running = false;
    vTaskDelete(NULL);
}

static esp_err_t map_bench_bg(httpd_req_t *req, const char *rel, int seconds, bool yield)
{
    char b[400];
    httpd_resp_set_type(req, "application/json");
    if (seconds > 0) {
        if (s_mapbg.running) return httpd_resp_sendstr(req, "{\"error\":\"already running\"}");
        memset(&s_mapbg, 0, sizeof s_mapbg);
        snprintf(s_mapbg.path, sizeof s_mapbg.path, ORB_SD_BASE "/%s", rel);
        s_mapbg.seconds = seconds > 300 ? 300 : seconds;
        s_mapbg.yield = yield;
        s_mapbg.running = true;
        if (xTaskCreatePinnedToCore(map_bg_task, "map_bg", 8192, NULL, 3, NULL, tskNO_AFFINITY) != pdPASS) {
            s_mapbg.running = false;
            return httpd_resp_sendstr(req, "{\"error\":\"no task\"}");
        }
    }
    snprintf(b, sizeof b, "{\"running\":%s,\"reads\":%lu,\"pieces\":%lu,\"bytes\":%lu,"
             "\"wait_max_ms\":%.1f,\"wait_mean_ms\":%.2f,\"hold_max_ms\":%.1f,\"yielded_ms\":%.0f}",
             s_mapbg.running ? "true" : "false", (unsigned long)s_mapbg.reads,
             (unsigned long)s_mapbg.pieces, (unsigned long)s_mapbg.bytes,
             s_mapbg.wait_max_us / 1000.0,
             s_mapbg.pieces ? s_mapbg.wait_sum_us / 1000.0 / s_mapbg.pieces : 0.0,
             s_mapbg.hold_max_us / 1000.0, s_mapbg.yielded_us / 1000.0);
    return httpd_resp_sendstr(req, b);
}
#endif /* CONFIG_ORB_DEBUG_HTTP */

#if CONFIG_ORB_DEBUG_HTTP
/* GET /api/v1/debug/map_bench?path=REL[&scale=1.0][&rot=DEG][&dash=1][&n=3][&dump=1]
 * radar-plan R0: how long the S3 takes to read one .orbmap level off the card and draw
 * it (orb_map_raster.c). The read follows §2.12: 32 KB pieces, the card lock taken and
 * released for each, so the longest single hold is measured too. dump=1 answers the
 * last raster's bytes instead of the timings, for the host to compare; roles=HEX limits
 * what is drawn (roles=0: decode only); bg=SECONDS reads the file in a loop on a task of
 * its own and bg=0 reports on it (§2.12). Runs on this
 * httpd task, which the real views will not (they render on the worker). */
static esp_err_t h_debug_map_bench(httpd_req_t *req)
{
    char rel[96] = "", v[16];
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    if (!q_param(req, "path", rel, sizeof rel) || strstr(rel, "..")) {
        httpd_resp_set_status(req, "400 Bad Request");
        return httpd_resp_sendstr(req, "{\"error\":\"path=REL under /sd\"}");
    }
    const float scale = q_param(req, "scale", v, sizeof v) ? strtof(v, NULL) : 1.0f;
    const float rot = q_param(req, "rot", v, sizeof v) ? strtof(v, NULL) * 3.14159265f / 180.0f : 0.0f;
    const bool dashed = q_param(req, "dash", v, sizeof v) && v[0] == '1';
    const bool dump = q_param(req, "dump", v, sizeof v) && v[0] == '1';
    /* roles=0 decodes the file and draws nothing: the parse's own cost. */
    const uint16_t roles = q_param(req, "roles", v, sizeof v) ? (uint16_t)strtoul(v, NULL, 16) : 0xFFFF;
    int n = q_param(req, "n", v, sizeof v) ? atoi(v) : 3;
    if (n < 1) n = 1;
    if (n > 20) n = 20;
    if (!orb_sd_mounted()) {
        httpd_resp_set_status(req, "503 Service Unavailable");
        return httpd_resp_sendstr(req, "{\"error\":\"no card\"}");
    }
    /* bg=SECONDS starts the background reader; bg=0 reports on it. */
    if (q_param(req, "bg", v, sizeof v)) {
        char y[4] = "";
        const bool yield = q_param(req, "yield", y, sizeof y) && y[0] == '1';
        return map_bench_bg(req, rel, atoi(v), yield);
    }
    char full[128];
    snprintf(full, sizeof full, ORB_SD_BASE "/%s", rel);

    const size_t PIECE = 32 * 1024, SCRATCH = 384 * 1024;
    uint8_t *raster = heap_caps_malloc(ORB_MAP_RASTER_B, MALLOC_CAP_SPIRAM);
    void *scratch = heap_caps_malloc(SCRATCH, MALLOC_CAP_SPIRAM);
    uint8_t *buf = NULL;
    size_t len = 0;
    int64_t read_us = 0, hold_max_us = 0;
    int pieces = 0;
    bool ok = raster && scratch;
    if (ok) {
        struct stat st;
        orb_sd_lock();
        ok = stat(full, &st) == 0 && st.st_size > 0 && st.st_size < 2 * 1024 * 1024;
        orb_sd_unlock();
        if (ok) { len = (size_t)st.st_size; buf = heap_caps_malloc(len, MALLOC_CAP_SPIRAM); ok = buf != NULL; }
    }
    const int64_t t_read = esp_timer_get_time();
    for (size_t off = 0; ok && off < len; off += PIECE) {
        const size_t want = len - off < PIECE ? len - off : PIECE;
        const int64_t t0 = esp_timer_get_time();
        orb_sd_lock();
        FILE *f = fopen(full, "rb");
        ok = f && fseek(f, (long)off, SEEK_SET) == 0 && fread(buf + off, 1, want, f) == want;
        if (f) fclose(f);
        orb_sd_unlock();
        const int64_t held = esp_timer_get_time() - t0;
        if (held > hold_max_us) hold_max_us = held;
        pieces++;
    }
    read_us = esp_timer_get_time() - t_read;
    int zoom = 0, rc = -9;
    int64_t crc_us = 0, best = INT64_MAX, worst = 0, sum = 0;
    orb_map_stats_t stt = { 0 };
    if (ok) {
        const int64_t t0 = esp_timer_get_time();
        rc = orb_map_check(buf, len, &zoom);
        crc_us = esp_timer_get_time() - t0;
    }
    if (ok && rc == ORB_MAP_OK) {
        orb_map_style_t sty = { .scale = scale, .rot_rad = rot, .role_on = roles, .mark_on = 0x0B,
                                .clock_us = esp_timer_get_time };
        static const uint8_t WID[][2] = { { ORB_MAP_RIVER, 1 }, { ORB_MAP_ROAD2, 1 }, { ORB_MAP_ROAD1, 2 },
                                          { ORB_MAP_STATE, 1 }, { ORB_MAP_BORDER, 2 }, { ORB_MAP_RUNWAY, 2 } };
        for (size_t i = 0; i < sizeof WID / sizeof WID[0]; i++) sty.width[WID[i][0]] = WID[i][1];
        if (dashed) {
            sty.dash[ORB_MAP_ROAD2] = ORB_MAP_DASH_SHORT;
            sty.dash[ORB_MAP_STATE] = ORB_MAP_DASH_LONG;
            sty.dash[ORB_MAP_BORDER] = ORB_MAP_DASH_DASHDOT;
        }
        for (int i = 0; i < n && rc == ORB_MAP_OK; i++) {
            const int64_t t0 = esp_timer_get_time();
            rc = orb_map_render(buf, len, &sty, raster, scratch, SCRATCH, &stt);
            const int64_t dt = esp_timer_get_time() - t0;
            sum += dt;
            if (dt < best) best = dt;
            if (dt > worst) worst = dt;
        }
    }
    esp_err_t ret;
    if (dump && ok && rc == ORB_MAP_OK) {
        httpd_resp_set_type(req, "application/octet-stream");
        ret = httpd_resp_send(req, (const char *)raster, ORB_MAP_RASTER_B);
    } else {
        char b[640];
        httpd_resp_set_type(req, "application/json");
        if (!ok || rc != ORB_MAP_OK) httpd_resp_set_status(req, "500 Internal Server Error");
        snprintf(b, sizeof b,
                 "{\"path\":\"%s\",\"ok\":%s,\"rc\":%d,\"bytes\":%u,\"zoom\":%d,\"read_ms\":%.1f,"
                 "\"pieces\":%d,\"hold_max_ms\":%.1f,\"crc_ms\":%.1f,\"scale\":%.3f,\"rot_deg\":%.1f,"
                 "\"dash\":%s,\"n\":%d,\"render_ms\":{\"best\":%.1f,\"mean\":%.1f,\"worst\":%.1f},"
                 "\"stats\":{\"features\":%lu,\"fills\":%lu,\"lines\":%lu,\"edges\":%lu,\"segments\":%lu,"
                 "\"marks\":%lu,\"skipped\":%lu,\"fill_ms\":%.1f,\"line_ms\":%.1f,\"max_fill_edges\":%lu},\"int_free\":%u,\"int_largest\":%u,\"psram_free\":%u}",
                 rel, ok ? "true" : "false", rc, (unsigned)len, zoom, read_us / 1000.0, pieces,
                 hold_max_us / 1000.0, crc_us / 1000.0, scale, rot * 180.0f / 3.14159265f,
                 dashed ? "true" : "false", n, best == INT64_MAX ? 0.0 : best / 1000.0,
                 n ? sum / 1000.0 / n : 0.0, worst / 1000.0,
                 (unsigned long)stt.features, (unsigned long)stt.fills, (unsigned long)stt.lines,
                 (unsigned long)stt.edges, (unsigned long)stt.segments, (unsigned long)stt.marks,
                 (unsigned long)stt.skipped, stt.fill_us / 1000.0, stt.line_us / 1000.0,
                 (unsigned long)stt.max_fill_edges,
                 (unsigned)heap_caps_get_free_size(MALLOC_CAP_INTERNAL),
                 (unsigned)heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL),
                 (unsigned)heap_caps_get_free_size(MALLOC_CAP_SPIRAM));
        ret = httpd_resp_sendstr(req, b);
    }
    heap_caps_free(buf);
    heap_caps_free(raster);
    heap_caps_free(scratch);
    return ret;
}
#endif /* CONFIG_ORB_DEBUG_HTTP */

#if CONFIG_ORB_DEBUG_HTTP
/* POST /api/v1/debug/units_forget?confirm=FORGET — the bench's: the orb forgets its
 * stored units, as a fresh one has none, so the first home's rule (orb_home_set,
 * app-platform-plan §56) can be watched again. */
static esp_err_t h_debug_units_forget(httpd_req_t *req)
{
    char confirm[8] = "";
    httpd_resp_set_type(req, "application/json");
    if (!q_param(req, "confirm", confirm, sizeof confirm) || strcmp(confirm, "FORGET") != 0) {
        httpd_resp_set_status(req, "400 Bad Request");
        return httpd_resp_sendstr(req, "{\"error\":\"confirm=FORGET\"}");
    }
    const char *why = orb_units_forget();
    if (why) {
        httpd_resp_set_status(req, "500 Internal Server Error");
        char b[96];
        snprintf(b, sizeof b, "{\"error\":\"%s\"}", why);
        return httpd_resp_sendstr(req, b);
    }
    return httpd_resp_sendstr(req, "{\"state\":\"forgotten\"}");
}
#endif /* CONFIG_ORB_DEBUG_HTTP */

#if CONFIG_ORB_DEBUG_HTTP
/* /api/v1/log — the retained log tail, as plain text.
 *
 * This exists because of a gap D38 opened and this file was the only place left to
 * close it: in the file-share window the USB Serial/JTAG console belongs to TinyUSB
 * (§6.1), so the mode that most needs a log line is the one mode with no way to
 * read one. The board is reachable over WiFi the entire time — MTP occupies the
 * USB port, not the radio — which makes the HTTP server the only witness that
 * survives the handover, and this the only route that answers a question nobody
 * could previously ask: what the host actually sent.
 *
 * Gated with the other two measurement doors for the same reason plan §7 item 7
 * gives them: its whole purpose is looking at the device, so a build shipping to a
 * shelf compiles it out, in the table and in the handler both.
 *
 * Chunked rather than one buffer so the retained text costs 1 KB of .bss rather
 * than the ring's full 2 KB: the caller wants the newest lines, and six trace
 * lines answer "what did Windows ask for" — the older ones are the boot ladder,
 * which the boot log already showed whoever was holding the cable. */
/* Bench F8: what the ring cannot keep, as header lines above its tail. The downgrade
 * history is printed once at boot and the ring rolls that print out within seconds, so
 * it is read from NVS on every request; the last restart's line (orb_restart.h) is kept
 * for the whole boot; and the "# net:" line is the readout F8 item 3 asks the bench to
 * take while signed reads are being reset: the session table (a full one purges its
 * least recently used session, an RST when that request was never read), the sends that
 * timed out (each one's close is an RST), the internal heap and the card lock. Writes at
 * most cap bytes, always terminated; a part that does not fit is left out whole. */
static size_t log_door_head(httpd_handle_t hd, char *out, size_t cap)
{
    if (!cap) return 0;
    out[0] = '\0';
    size_t o = 0;
    EXT_RAM_BSS_ATTR static char s_dl[512];   /* PSRAM (F2): four entries fit in ~420 B */
    const size_t dn = orb_sigstore_downlog_text(s_dl, sizeof s_dl);
    if (dn) {
        const int w = snprintf(out + o, cap - o, "# kept in NVS (orb.sig/downlog), newest first:\n%s", s_dl);
        if (w > 0 && (size_t)w < cap - o) o += (size_t)w;
        else out[o] = '\0';
    }
    const char *last = orb_restart_last();
    if (last && last[0]) {
        const int w = snprintf(out + o, cap - o, "# %s\n", last);
        if (w > 0 && (size_t)w < cap - o) o += (size_t)w;
        else out[o] = '\0';
    }
    int    fds[8];
    size_t ns = sizeof fds / sizeof fds[0];
    if (!hd || httpd_get_client_list(hd, &ns, fds) != ESP_OK) ns = 0;
    char who[12];
    const uint32_t lock_max = orb_sd_lock_max_take(who, sizeof who);   /* F13: since the last read */
    const int w = snprintf(out + o, cap - o,
                           "# net: %u session(s) open (peak %u of %u, %u full-table accepts, %u accepted), "
                           "%u send(s) timed out; internal %u B free, largest %u B, min %u B; "
                           "card lock longest hold %u ms (%s) since the last read\n",
                           (unsigned)ns, (unsigned)s_sess_peak, (unsigned)NET_HTTPD_MAX_SOCKETS,
                           (unsigned)s_sess_full, (unsigned)s_sess_opens, (unsigned)s_send_stalls,
                           (unsigned)heap_caps_get_free_size(MALLOC_CAP_INTERNAL),
                           (unsigned)heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL),
                           (unsigned)heap_caps_get_minimum_free_size(MALLOC_CAP_INTERNAL),
                           (unsigned)lock_max, who);
    if (w > 0 && (size_t)w < cap - o) o += (size_t)w;
    else out[o] = '\0';
    /* v192 §8: the card DMA arena's fall readout — the line the coalesced log
     * exists so a soak can read instead of counting W lines. The whole block is
     * the SD module's own rendering, asked for through a weak seam: a build (or
     * a host harness) without the SD module linked simply has no `# sd:` line,
     * and a fall-counting card always shows the ledger, never half of it. */
    {
        __attribute__((weak)) extern int orb_sd_dma_fall_line(char *, int);
        if (&orb_sd_dma_fall_line != NULL) {
            char sdl[640];
            int w = orb_sd_dma_fall_line(sdl, (int)sizeof sdl);
            if (w > 0 && (size_t)w < cap - o) {
                memcpy(out + o, sdl, (size_t)w + 1);
                o += (size_t)w;
            } else if (w > 0) {
                out[o] = '\0';           /* the door text truncates honestly */
            }
        }
    }
    return o;
}

static esp_err_t h_log(httpd_req_t *req)
{
    static char s_txt[1024];
    EXT_RAM_BSS_ATTR static char s_head[1024];   /* PSRAM (F2): no new internal .bss */

    const size_t n  = orb_log_tail(s_txt, sizeof s_txt);
    char         hd[96];
    const int    hn = snprintf(hd, sizeof hd,
                               "# log ring: %u B shown of a %d B window, %u B rolled past\n",
                               (unsigned)n, ORB_LOG_BYTES, (unsigned)orb_log_dropped());
    const size_t headn = log_door_head(req->handle, s_head, sizeof s_head);

    httpd_resp_set_type(req, "text/plain; charset=utf-8");
    if (hn > 0 && (size_t)hn < sizeof hd) {
        (void)httpd_resp_send_chunk(req, hd, (size_t)hn);
    }
    if (headn) (void)httpd_resp_send_chunk(req, s_head, headn);
    if (httpd_resp_send_chunk(req, s_txt, n) != ESP_OK) {
        return ESP_FAIL;   /* client hung up mid-tail; nothing to undo */
    }
    return httpd_resp_send_chunk(req, NULL, 0);
}
#endif /* CONFIG_ORB_DEBUG_HTTP */


/* Copy src into dst as JSON string contents. Every string on this page came from a
 * filename on somebody's card or from a browser, and a title containing a quote would
 * otherwise break the page's JSON.parse with nothing on the device to explain why. */
static void json_put(char *dst, size_t dsz, const char *src)
{
    size_t o = 0;
    for (const char *p = src; *p && o + 2 < dsz; p++) {
        const unsigned char c = (unsigned char)*p;
        if (c == '"' || c == '\\')                              { dst[o++] = '\\'; dst[o++] = (char)c; }
        else if (c == '\n')                                     { dst[o++] = '\\'; dst[o++] = 'n'; }
        else if (c == '\r')                                     { dst[o++] = '\\'; dst[o++] = 'r'; }
        else if (c == '\t')                                     { dst[o++] = '\\'; dst[o++] = 't'; }
        else if (c < 0x20)                                      { dst[o++] = '?'; }
        else                                                    { dst[o++] = (char)c; }
    }
    dst[o] = '\0';
}

/* The listing ceiling is orb_theme.h's one number, shared with the walk's source
 * cap, the glass picker and the service family; h_sd's json[] scales with it. */
#define THEME_LIST_MAX ORB_THEME_LIST_MAX
#define SD_JSON_ROW_B  672
#define SD_JSON_BASE_B 1152   /* + the store stage (job_stage/done/total), ~70 B */
#define SD_JSON_ABSENT_B (8 * 360)   /* the apps whose theme is missing, each a sentence */

static esp_err_t send_paced(httpd_req_t *req, const void *buf, size_t len,
                            size_t *left_out, bool *budgeted_out);

/* GET /api/v1/sd — the card, the installed theme, and what is on the card. */
static esp_err_t h_sd(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");

    /* PSRAM, like json[] below: at the listing ceiling this copy is ~30 kB, and
     * the internal pool's idle margin is ~11 kB (flight-tracker-design §4). */
    EXT_RAM_BSS_ATTR static orb_theme_entry_t ent[THEME_LIST_MAX];
    const int n = orb_theme_scan(ent, THEME_LIST_MAX);
    uint64_t total = 0, freeb = 0;
    orb_sd_space(&total, &freeb);
    /* v1.9.10 (Bronze, 2026-11-28: a delete on the themes page while a site theme installed
     * drew "No themes on the card"): a mounted card the walk did not read (an upload or a
     * store owns it, or the walk failed) is NOT an empty card. The body says listed:false
     * and a Retry-After asks the page to come back; the 200 and every other key stay, so the
     * hub's uploading/job_busy reading is unchanged. */
    const bool listed = n >= 0;
    if (!listed && orb_sd_mounted()) httpd_resp_set_hdr(req, "Retry-After", "2");

    /* Worst-case row, from the format strings below: ~104 B of fixed row text and
     * digits + 113 (name, JSON-escaped at ORB_THEME_NAME_MAX) + 113 (id, at the
     * compound stem's ceiling) + 115 (why) + 49 (app) + ~34 B of the fmt/sects and
     * stored pairs + 21 B of the design pair (D43 P7) + 19 B of the baked pair = ~668 B,
     * budgeted at SD_JSON_ROW_B. The base fields — the
     * refused-install, staged and bundle pairs at full width and the job witness —
     * come to ~955 B, budgeted at SD_JSON_BASE_B. The bound is the point: a
     * truncated body would read as "no card", so an overflow is an error string,
     * not a partial body. The body actually sent is what the card holds — 16 rows
     * of composer presets answered 3,357 B on orb-B (2026-11-01) — and it goes out
     * one segment at a time (send_paced), so the ceiling is PSRAM, not one write.
     * PSRAM (EXT_RAM_BSS_ATTR): CPU-only, copied into lwIP by the send. */
    EXT_RAM_BSS_ATTR static char json[SD_JSON_BASE_B + SD_JSON_ABSENT_B + THEME_LIST_MAX * SD_JSON_ROW_B];
    /* The last install refused, if any, travels with the list: the dial's row and
     * this page read the same two strings out of orb_theme, so a pick the firmware
     * said no to cannot come back as a silent no-op on the glass that pressed it
     * (ruling D11's "failure stays honest", and the C8 lesson that a swallowed press
     * is a press the owner has to be told about). Both name the theme by its card
     * stem, which is what the row's buttons carry. */
    char t_id[ORB_THEME_HANDLE_MAX * 2 + 3], t_why[128];
    json_put(t_id, sizeof t_id, orb_theme_try_id());
    json_put(t_why, sizeof t_why, orb_theme_try_why());
    /* And the `staged` witness (Migration 1): a store whose pixels reached the slot and
     * whose header never did. Under the single slot that word is only a witness that a
     * store was armed and torn — boot draws the base face and one re-store clears it.
     * The damage-reporting pair is retired with the A/B choice: with one slot there is
     * no chosen-but-uncorruptable slot to explain. */
    char stg_id[ORB_THEME_HANDLE_MAX * 2 + 3], stg_why[128];
    json_put(stg_id, sizeof stg_id, orb_theme_staged_id());
    json_put(stg_why, sizeof stg_why, orb_theme_staged_why());
    /* The installed slot's owner name, escaped for the base "active" field the page
     * shows beside the source. */
    char active_name[ORB_THEME_NAME_MAX * 2 + 3];
    json_put(active_name, sizeof active_name, orb_theme_active_name());
    uint32_t job_done = 0, job_total = 0;
    const char *job_st = orb_theme_job_stage(&job_done, &job_total);
    int off = snprintf(json, sizeof json,
        "{\"mounted\":%s,\"listed\":%s,\"card\":\"%.40s\",\"uploading\":%s,\"total_mb\":%u,\"free_mb\":%u,"
        "\"source\":\"%s\",\"active\":\"%s\",\"card_count\":%d,"
        "\"try_id\":\"%s\",\"try_why\":\"%s\","
        "\"staged_id\":\"%s\",\"staged_why\":\"%s\",\"refill_ms\":%u,\"refill_bytes\":%u,"
        "\"bundle_ms\":%u,\"bundle_bytes\":%u,\"job_busy\":%s,"
        "\"job_stage\":\"%s\",\"job_done\":%u,\"job_total\":%u,"
        "\"themes\":[",
        orb_sd_mounted() ? "true" : "false",
        listed ? "true" : "false",
        orb_sd_mounted() ? orb_sd_card_id() : "",
        orb_theme_upload_busy() ? "true" : "false",
        (unsigned)(total / (1024 * 1024)), (unsigned)(freeb / (1024 * 1024)),
        orb_theme_source(), active_name,
        n > 0 ? orb_theme_scan_counted() : 0,   /* on the card, not just shown */
        t_id, t_why, stg_id, stg_why,
        (unsigned)orb_theme_refill_ms(), (unsigned)orb_theme_refill_bytes(),
        (unsigned)orb_theme_bundle_ms(), (unsigned)orb_theme_bundle_bytes(),
        /* The press the owner just made is a queued job, not a done one: without this
         * witness a store in flight and a store that never started look the same from
         * the page, which is the silent button §24.5(2) bans. ~15 B. */
        orb_jobs_busy() ? "true" : "false",
        /* Which stage of the store is running (the hub's step rows): a fixed word, so
         * it needs no escaping. */
        job_st, (unsigned)job_done, (unsigned)job_total);

    bool too_big = false;
    for (int i = 0; n > 0 && i < n; i++) {
        /* The bound is checked HERE, before the row is written. snprintf returns
         * the length it WOULD have written, so once off passes the buffer the next
         * `sizeof json - (size_t)off` wraps to a huge size_t and that row writes
         * past the end of the array — a check after the loop (the shape this code
         * shipped with, docs/theme-naming-todo.md §5) closes the truncation bug
         * and leaves the overrun open. An error body is the only honest answer,
         * because a partial list reads as "no card". */
        if (off < 0 || (size_t)off >= sizeof json) { too_big = true; break; }
        /* name is the owner's free-text label (escaped, up to NAME_MAX chars); id is
         * the compound card stem every later request comes back with; app names the
         * owning app even for a row whose name did not parse. A damaged row keeps
         * its id (the filename the OS normalised) so it stays addressable, and puts
         * the reason in why. */
        char e_name[ORB_THEME_NAME_MAX * 2 + 3], e_id[ORB_THEME_HANDLE_MAX * 2 + 3], e_why[116];
        char e_app[ORB_THEME_APP_MAX * 2 + 3];
        json_put(e_name, sizeof e_name, ent[i].name);
        json_put(e_id,   sizeof e_id,   ent[i].id);
        json_put(e_why,  sizeof e_why,  ent[i].why);
        json_put(e_app,  sizeof e_app,  ent[i].app);
        /* stored is whether the one slot holds this file's stored copy. Under the
         * single slot it is the same test as the row's id matching the slot's, and the
         * page marks the row "stored" and offers a re-store; the door takes the id,
         * never this flag. */
        off += snprintf(json + off, sizeof json - (size_t)off,
            "%s{\"name\":\"%s\",\"id\":\"%s\",\"app\":\"%s\",\"why\":\"%s\",\"bytes\":%u,\"serial\":%u,"
            "\"design\":%u,\"baked\":%u,\"ok\":%s,\"active\":%s,\"changed\":%s,\"fmt\":%u,\"sects\":%u,\"stored\":%s,"
            "\"chosen\":%s}",
            i ? "," : "", e_name, e_id, e_app, e_why,
            (unsigned)ent[i].art_size, (unsigned)ent[i].serial, (unsigned)ent[i].design_size,
            (unsigned)ent[i].baked_s,
            ent[i].err == ESP_OK ? "true" : "false",
            ent[i].active ? "true" : "false",
            ent[i].changed ? "true" : "false",
            (unsigned)ent[i].fmt, (unsigned)ent[i].n_sections,
            ent[i].stored ? "true" : "false",
            orb_theme_chosen(ent[i].id) ? "true" : "false");   /* chosen: theme-cache-plan C6 */
    }
    if (!too_big) {
        /* theme-cache-plan: each app whose theme is missing, and why, for its Themes page */
        off += snprintf(json + off, sizeof json - (size_t)off, "],\"absent\":[");
        int na = 0;
        for (size_t k = 0; k < orb_app_count() && off > 0 && (size_t)off < sizeof json; k++) {
            const orb_app_t *a = orb_app_at(k);
            const char *brief = NULL;
            char why[200], e_why[2 * sizeof why + 3];
            if (!a || !a->slug || !orb_theme_absent(a->slug, &brief, why, sizeof why)) continue;
            json_put(e_why, sizeof e_why, why);
            off += snprintf(json + off, sizeof json - (size_t)off,
                            "%s{\"app\":\"%s\",\"brief\":\"%s\",\"why\":\"%s\"}",
                            na++ ? "," : "", a->slug, brief ? brief : "", e_why);
        }
        if (off > 0 && (size_t)off < sizeof json)
            off += snprintf(json + off, sizeof json - (size_t)off, "]}");
    }
    if (too_big || off < 0 || (size_t)off >= sizeof json) {
        ESP_LOGE(TAG, "sd status overflow (%d B) — raise the json[] bound", off);
        return httpd_resp_sendstr(req, "{\"error\":\"sd status too large\",\"code\":\"sd_status_too_large\"}");
    }
    size_t left = 0;
    bool budgeted = false;
    const esp_err_t r = send_paced(req, json, (size_t)off, &left, &budgeted);
    if (left) {
        ESP_LOGE(TAG, "sd status: %s after %u of %d B",
                 budgeted ? "out of budget" : "socket refused more",
                 (unsigned)((size_t)off - left), off);
        sock_abort_on_close(req);
    }
    return r;
}

/* POST /api/v1/sd/bundle?id=X — the theme store door. The same press shape the FORMAT 2
 * Load door had, through the same queue, and it is the ONLY route to
 * orb_theme_install_bundle(): the FORMAT 2 door above refuses a bundle by identity
 * check and the picker never sees one. One field differs from the FORMAT 2 door on
 * purpose — reboot:automatic. Under the single slot a store IS the theme change: it
 * writes the one slot and bundle_job asks for the reboot that draws it, exactly as a
 * FORMAT 2 install did. The outcome lands where every other press outcome lands: the
 * try witness on the row, and /api/v1/sd's bundle_ms/bundle_bytes pair beside the
 * refill figures. The confirm() on the page is the store's other duty: it says plainly
 * that a cut during this copy comes back on the base face, because the store erases the
 * slot that held the previous theme and only a re-store recovers it. */
static esp_err_t h_bundle_install(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    char id[ORB_THEME_HANDLE_MAX + 1] = "";
    if (!q_param(req, "id", id, sizeof id) || !orb_theme_id_ok(id)) {
        httpd_resp_set_status(req, "400 Bad Request");
        return httpd_resp_sendstr(req, "{\"error\":\"id is missing or not a theme id\",\"code\":\"bad_theme_id\"}");
    }
    const esp_err_t e = orb_theme_post_bundle(id);
    if (e == ESP_ERR_INVALID_STATE) {
        /* Same 409 discipline as the install route: a double press is a wait,
         * not a defect in the file. */
        httpd_resp_set_status(req, "409 Conflict");
        return httpd_resp_sendstr(req, "{\"error\":\"a theme job is already running\",\"code\":\"theme_job_running\"}");
    }
    if (e != ESP_OK) {
        httpd_resp_set_status(req, "500 Internal Server Error");
        char b[144];                      /* the coded answer at the longest esp_err name */
        snprintf(b, sizeof b, "{\"error\":\"job refused: %s\",\"code\":\"job_refused\","
                 "\"vars\":{\"err\":\"%s\"}}", esp_err_to_name(e), esp_err_to_name(e));
        return httpd_resp_sendstr(req, b);
    }
    char b[192];
    const int n = snprintf(b, sizeof b,
        "{\"state\":\"storing\",\"id\":\"%s\",\"reboot\":\"none\"}", id);
    if (n < 0 || (size_t)n >= sizeof b) return httpd_resp_sendstr(req, "{\"error\":\"id too long\",\"code\":\"id_too_long\"}");
    return httpd_resp_sendstr(req, b);
}

/* POST /api/v1/sd/delete?id=X[&next=Y] — Y, optional, names the theme the remover would
 * like the app to wear once X is gone (§63). An invalid Y is dropped, not refused. */
static esp_err_t h_theme_del(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    char id[ORB_THEME_HANDLE_MAX + 1] = "";
    if (!q_param(req, "id", id, sizeof id) || !orb_theme_id_ok(id)) {
        httpd_resp_set_status(req, "400 Bad Request");
        return httpd_resp_sendstr(req, "{\"error\":\"id is missing or not a theme id\",\"code\":\"bad_theme_id\"}");
    }
    /* D38: a delete that lands on a worn theme lets it go, and its app draws its base
     * face without a reboot (2026-11-09). The answer says whether it was worn.
     * §63 narrowed that: an installed app goes bare only when the card holds no other
     * theme for it. `next` is the caller's proposed replacement — optional, and a value
     * that is not a theme id is ignored rather than refused, because the delete of the
     * file was asked for and must still land. The worker decides for real: it honours
     * this stem only when it is this app's own file, and takes the card's newest
     * otherwise. */
    char next[ORB_THEME_HANDLE_MAX + 1] = "";
    (void)q_param(req, "next", next, sizeof next);
    if (next[0] && !orb_theme_id_ok(next)) next[0] = '\0';
    bool deactivating = false;
    const esp_err_t e = orb_theme_delete(id, next, &deactivating);
    if (e == ESP_ERR_NOT_FOUND) {
        httpd_resp_set_status(req, "404 Not Found");
        return httpd_resp_sendstr(req, "{\"error\":\"no such theme on the card\",\"code\":\"no_such_theme\"}");
    }
    if (e != ESP_OK) {
        httpd_resp_set_status(req, "500 Internal Server Error");
        return httpd_resp_sendstr(req, "{\"error\":\"delete failed\",\"code\":\"delete_failed\"}");
    }
    char b[224];
    const int n = snprintf(b, sizeof b,
        deactivating
            ? "{\"state\":\"deleted\",\"id\":\"%s\",\"deactivated\":true,"
              "\"reboot\":\"none\"}"
            : "{\"state\":\"deleted\",\"id\":\"%s\",\"deactivated\":false}",
        id);
    if (n < 0 || (size_t)n >= sizeof b) return httpd_resp_sendstr(req, "{\"error\":\"id too long\",\"code\":\"id_too_long\"}");
    return httpd_resp_sendstr(req, b);
}

/* GET /api/v1/sd/preview?id=X — one theme's preview plane, as bytes.
 *
 * The body is [u16 w LE][u16 h LE][w*h*2 B RGB565 little-endian], the same
 * texel rule as /api/v1/fb?fmt=raw565. The 4-byte header is what lets a page
 * size a canvas before the pixels land; the plane itself is verbatim out of
 * the theme file's bank, unupscaled — a picker or page scales it as it likes.
 *
 * The read is transient and synchronous on the httpd task, the same call the
 * glass picker posts to its worker: h_sd already walks the card on this task,
 * and one preview is one probe plus one ≤108 KB read of one theme's own file.
 * The bench measurement of 2026-10-25 retires the ~82 ms claim that used to sit
 * beside that sentence: a cold card costs ~10 s here, and a ONE-SHOT 107 KB
 * httpd_resp_send stalled at exactly one TCP send buffer (5,733 B of
 * CONFIG_LWIP_TCP_SND_BUF_DEFAULT=5760) into a dead socket that then deafened
 * the whole single-task httpd for minutes — the blank-thumbnail report, root
 * cause. The body therefore ships one TCP segment at a time — PREVIEW_CHUNK —
 * with airtime between writes and a wall-clock budget on the loop. Re-measured
 * the same day on orb-B with the hub's polling live, a 4 KB chunk stalled on its
 * SECOND write and the board then refused everything for 45 s: 4 KB is four
 * segments, so one write needs four chained pbufs, and a heap whose largest
 * internal block sits near 10 KB cannot always find that chain. One segment needs
 * one buffer. A stalled chunk now fails inside its own budget, the handler frees
 * its buffer and returns either way, and a torn plane reaches the caller as a
 * refusal rather than as half a picture.
 * It never touches the slot, the installer, or the LVGL task. An upload in
 * flight is refused 503 rather than queued: the card is mid-copy and the file
 * this call would read may be half its bytes — the h_fb one-at-a-time rule.
 *
 * Absent preview is the design's quiet answer (docs/history/theme-preview-plan.md §1):
 * 404 with no plane, not an error worth a retry. A row that exists but will
 * not draw answers 422 with the reader's own sentence, the h_sd rule that a
 * refusal the owner can act on stays honest rather than reading as empty. */
/* One framed chunk inside one MSS (CONFIG_LWIP_TCP_MSS = 1440). The payload plus
 * httpd's "%lx\r\n" prefix and "\r\n" trailer must not spill into a second
 * segment: a write spanning segments needs a pbuf CHAIN, and the fragmented
 * internal heap on a running board (largest block ~10 KB, ~15 KB free) refuses
 * that chain under load. One segment asks for one buffer. 7 B is the widest
 * framing a chunk this size carries. */
#define PREVIEW_CHUNK 1432
/* Airtime between writes, in ms. vTaskDelay(1) was 1 ms at this build's
 * CONFIG_FREERTOS_HZ=1000 — measured too short to let the radio drain. */
#define PREVIEW_AIR_MS 5
/* Wall-clock ceiling on the body, so the window during which this handler holds
 * the single-task httpd is bounded whatever the peer does. Measured clean run is
 * 107,652 B in 4.05 s; 20 s is that five times over, for a cold card. */
#define PREVIEW_BUDGET_MS 20000

/* One body, chunked by hand at one MSS per write with airtime between writes and
 * a wall-clock budget on the whole — the stall measurement above, as the one send
 * every large reply on this single-task httpd takes. A failed chunk means the
 * peer is gone or the window will not take more; the response cannot be re-cut
 * or retried at that point, since httpd has already framed the chunk, so the
 * caller names the shortfall (*left_out, and *budgeted_out when the clock ran
 * out rather than the peer) and refuses the close. */
static esp_err_t send_paced(httpd_req_t *req, const void *buf, size_t len,
                            size_t *left_out, bool *budgeted_out)
{
    const uint8_t *p = (const uint8_t *)buf;
    size_t left = len;
    esp_err_t r = ESP_OK;
    bool budgeted = false;
    const int64_t deadline = esp_timer_get_time() + (int64_t)PREVIEW_BUDGET_MS * 1000;
    while (left > 0) {
        const size_t n = left > PREVIEW_CHUNK ? PREVIEW_CHUNK : left;
        if (httpd_resp_send_chunk(req, (const char *)p, n) != ESP_OK) {
            r = ESP_FAIL;
            break;
        }
        p += n;
        left -= n;
        vTaskDelay(pdMS_TO_TICKS(PREVIEW_AIR_MS));   /* let the radio drain */
        if (esp_timer_get_time() > deadline) {
            r = ESP_FAIL;
            budgeted = true;
            break;
        }
    }
    if (r == ESP_OK && httpd_resp_send_chunk(req, NULL, 0) != ESP_OK) r = ESP_FAIL;
    *left_out = left;
    *budgeted_out = budgeted;
    return r;
}

/* GET /api/v1/sd/design?id=<stem> (D43 P7, §8): a card theme's app design, the bytes its
 * editor wrote after the banks, so the hub's Edit door can reopen the theme. The OS never
 * reads them: X-Design-Size and X-Design-Crc carry the header's figures ahead of the
 * chunked body, and the hub checks the bytes against them. 404 when the theme carries
 * none, with the sentence the hub shows. */
typedef struct { httpd_req_t *req; bool begun; } design_tx_t;
static esp_err_t design_begin(void *arg, uint32_t size, uint32_t crc)
{
    design_tx_t *tx = (design_tx_t *)arg;
    httpd_req_t *req = tx->req;
    tx->begun = true;
    static char sz[12], cr[12];   /* the one httpd task: headers must outlive the first send */
    snprintf(sz, sizeof sz, "%lu", (unsigned long)size);
    snprintf(cr, sizeof cr, "%08lx", (unsigned long)crc);
    httpd_resp_set_type(req, "application/octet-stream");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    httpd_resp_set_hdr(req, "X-Design-Size", sz);
    httpd_resp_set_hdr(req, "X-Design-Crc", cr);
    return ESP_OK;
}
static esp_err_t design_chunk(void *arg, const uint8_t *p, size_t n)
{
    return httpd_resp_send_chunk(((design_tx_t *)arg)->req, (const char *)p, (ssize_t)n);
}
static esp_err_t h_sd_design(httpd_req_t *req)
{
    char id[ORB_THEME_HANDLE_MAX + 1] = "";
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    if (!q_param(req, "id", id, sizeof id) || !orb_theme_id_ok(id)) {
        httpd_resp_set_status(req, "400 Bad Request");
        return httpd_resp_sendstr(req, "{\"error\":\"id is missing or not a theme id\"}");
    }
    if (!orb_sd_mounted()) {
        httpd_resp_set_status(req, "404 Not Found");
        return httpd_resp_sendstr(req, "{\"error\":\"no theme on the card answers that id\"}");
    }
    if (orb_theme_upload_busy() || scan_on_air() || orb_jobs_busy()) {
        httpd_resp_set_status(req, "503 Service Unavailable");
        return httpd_resp_sendstr(req, "{\"error\":\"the card is busy\",\"retry\":\"later\"}");
    }
    char why[128] = "";
    design_tx_t tx = { .req = req, .begun = false };
    const orb_asset_ans_t a = orb_theme_design_stream(id, design_begin, design_chunk, &tx, why, sizeof why);
    if (a == ORB_ASSET_OK) return httpd_resp_send_chunk(req, NULL, 0);
    /* a failure mid-stream has already sent its status: drop the connection, and the hub's
     * size and CRC check names the short body */
    if (tx.begun) return ESP_FAIL;
    {
        char body[200];
        snprintf(body, sizeof body, "{\"error\":\"%s\"}", why[0] ? why : "the design could not be read");
        httpd_resp_set_status(req, a == ORB_ASSET_NO_CONTENT ? "404 Not Found" : "422 Unprocessable Entity");
        httpd_resp_set_type(req, "application/json");
        return httpd_resp_sendstr(req, body);
    }
}

static esp_err_t h_sd_preview(httpd_req_t *req)
{
    char id[ORB_THEME_HANDLE_MAX + 1] = "";
    if (!q_param(req, "id", id, sizeof id) || !orb_theme_id_ok(id)) {
        httpd_resp_set_status(req, "400 Bad Request");
        httpd_resp_set_hdr(req, "Cache-Control", "no-store");
        return httpd_resp_sendstr(req, "{\"error\":\"id is missing or not a theme id\",\"code\":\"bad_theme_id\"}");
    }
    if (!orb_sd_mounted()) {
        httpd_resp_set_status(req, "404 Not Found");
        httpd_resp_set_hdr(req, "Cache-Control", "no-store");
        return httpd_resp_sendstr(req, "{\"error\":\"no theme on the card answers that id\",\"code\":\"no_theme_for_id\"}");
    }
    if (orb_theme_upload_busy()) {
        httpd_resp_set_status(req, "503 Service Unavailable");
        httpd_resp_set_hdr(req, "Cache-Control", "no-store");
        return httpd_resp_sendstr(req, "{\"error\":\"an upload holds the card\",\"code\":\"upload_holds_card\",\"retry\":\"later\"}");
    }
    if (scan_on_air()) {
        httpd_resp_set_status(req, "503 Service Unavailable");
        httpd_resp_set_hdr(req, "Cache-Control", "no-store");
        return httpd_resp_sendstr(req, "{\"error\":\"the radio is scanning\",\"code\":\"radio_scanning\",\"retry\":\"later\"}");
    }
    /* A store holds the card for its whole copy; this read would wait it out on the
     * one httpd task, so it answers busy instead and the hub waits it out. */
    if (orb_jobs_busy()) {
        httpd_resp_set_status(req, "503 Service Unavailable");
        httpd_resp_set_hdr(req, "Cache-Control", "no-store");
        return httpd_resp_sendstr(req, "{\"error\":\"a theme job holds the card\",\"code\":\"theme_job_holds_card\",\"retry\":\"later\"}");
    }
    char why[128] = "";
    uint16_t w = 0, h = 0;
    orb_asset_ans_t a = orb_theme_preview_read(id, NULL, 0, &w, &h, why, sizeof why);
    if (a == ORB_ASSET_NO_SLOT || a == ORB_ASSET_NO_CONTENT) {
        httpd_resp_set_status(req, "404 Not Found");
        httpd_resp_set_hdr(req, "Cache-Control", "no-store");
        return httpd_resp_sendstr(req, "{\"error\":\"this theme carries no preview\",\"code\":\"no_preview\"}");
    }
    if (a != ORB_ASSET_OK || !w || !h) {
        char body[224];
        err_why_json(body, sizeof body, why[0] ? why : "the preview row did not verify");
        httpd_resp_set_status(req, "422 Unprocessable Entity");
        httpd_resp_set_hdr(req, "Cache-Control", "no-store");
        httpd_resp_set_type(req, "application/json");
        return httpd_resp_sendstr(req, body);
    }
    size_t bytes = (size_t)w * (size_t)h * 2u;
    /* §67: thumb=N (2..8) answers the plane box-averaged down N times, [w/N][h/N][RGB565],
     * for the settings page's theme carousel: 116 px at N=4 is 27 KB on the air instead of
     * a ~118 KB deflated disc, a few seconds of this single-task server instead of twelve. */
    char th[4] = "";
    if (q_param(req, "thumb", th, sizeof th)) {
        const int n = atoi(th);
        if (n < 2 || n > 8) {
            httpd_resp_set_status(req, "400 Bad Request");
            httpd_resp_set_hdr(req, "Cache-Control", "no-store");
            return httpd_resp_sendstr(req, "{\"error\":\"thumb is 2 to 8\",\"code\":\"bad_thumb\"}");
        }
        const uint16_t tw = (uint16_t)(w / n), tht = (uint16_t)(h / n);
        uint8_t *full = heap_caps_malloc(bytes, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
        uint8_t *t = heap_caps_malloc((size_t)4 + (size_t)tw * tht * 2u, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
        if (!full || !t || orb_theme_preview_read(id, full, bytes, &w, &h, why, sizeof why) != ORB_ASSET_OK) {
            heap_caps_free(full);
            heap_caps_free(t);
            httpd_resp_set_status(req, "503 Service Unavailable");
            httpd_resp_set_hdr(req, "Cache-Control", "no-store");
            return httpd_resp_sendstr(req, "{\"error\":\"the preview could not be read\",\"code\":\"preview_unreadable\",\"retry\":\"later\"}");
        }
        t[0] = (uint8_t)(tw & 0xff); t[1] = (uint8_t)(tw >> 8);
        t[2] = (uint8_t)(tht & 0xff); t[3] = (uint8_t)(tht >> 8);
        const uint16_t *src = (const uint16_t *)full;
        uint8_t *o = t + 4;
        for (int ty = 0; ty < tht; ty++)
            for (int tx = 0; tx < tw; tx++) {
                uint32_t r = 0, g = 0, b = 0;
                for (int dy = 0; dy < n; dy++)
                    for (int dx = 0; dx < n; dx++) {
                        const uint16_t v = src[(size_t)(ty * n + dy) * w + (size_t)(tx * n + dx)];
                        r += v >> 11; g += (v >> 5) & 63; b += v & 31;
                    }
                const uint32_t k = (uint32_t)(n * n);
                const uint16_t v = (uint16_t)(((r / k) << 11) | ((g / k) << 5) | (b / k));
                *o++ = (uint8_t)(v & 0xff);
                *o++ = (uint8_t)(v >> 8);
            }
        heap_caps_free(full);
        httpd_resp_set_type(req, "application/octet-stream");
        httpd_resp_set_hdr(req, "Cache-Control", "no-store");
        size_t tleft = 0;
        bool tbud = false;
        const esp_err_t tr = send_paced(req, t, (size_t)4 + (size_t)tw * tht * 2u, &tleft, &tbud);
        if (tleft) sock_abort_on_close(req);
        heap_caps_free(t);
        return tr;
    }
    /* §60: a hub that asks enc=z takes a deflated preview as it lies, [w][h | 0x8000][zlib of
     * the disc], and inflates it itself: ~100 KB on the air instead of 434 KB. A preview
     * that is not deflated, or a hub that does not ask, gets the plane as it always has. */
    char enc[4] = "";
    if (q_param(req, "enc", enc, sizeof enc) && !strcmp(enc, "z")) {
        uint8_t *zb = heap_caps_malloc(bytes + 4, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
        uint32_t zn = 0;
        if (zb && orb_theme_preview_z(id, zb + 4, bytes, &w, &h, &zn, why, sizeof why) == ORB_ASSET_OK && zn) {
            zb[0] = (uint8_t)(w & 0xff); zb[1] = (uint8_t)(w >> 8);
            zb[2] = (uint8_t)(h & 0xff); zb[3] = (uint8_t)((h >> 8) | 0x80);
            httpd_resp_set_type(req, "application/octet-stream");
            httpd_resp_set_hdr(req, "Cache-Control", "no-store");
            size_t zleft = 0;
            bool zbud = false;
            const esp_err_t zr = send_paced(req, zb, (size_t)4 + zn, &zleft, &zbud);
            if (zleft) sock_abort_on_close(req);
            heap_caps_free(zb);
            return zr;
        }
        heap_caps_free(zb);
    }
    uint8_t *px = heap_caps_malloc(bytes + 4, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (!px) {
        httpd_resp_set_status(req, "503 Service Unavailable");
        httpd_resp_set_hdr(req, "Cache-Control", "no-store");
        return httpd_resp_sendstr(req, "{\"error\":\"no room for the plane\",\"code\":\"no_room_for_plane\"}");
    }
    px[0] = (uint8_t)(w & 0xff); px[1] = (uint8_t)(w >> 8);
    px[2] = (uint8_t)(h & 0xff); px[3] = (uint8_t)(h >> 8);
    a = orb_theme_preview_read(id, px + 4, bytes, &w, &h, why, sizeof why);
    if (a != ORB_ASSET_OK) {                          /* raced into gone/unsound */
        heap_caps_free(px);
        char body[224];
        err_why_json(body, sizeof body, why[0] ? why : "the preview vanished");
        httpd_resp_set_status(req, "404 Not Found");
        httpd_resp_set_hdr(req, "Cache-Control", "no-store");
        httpd_resp_set_type(req, "application/json");
        return httpd_resp_sendstr(req, body);
    }
    httpd_resp_set_type(req, "application/octet-stream");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    /* Chunked by hand, one MSS per write (send_paced): see the stall measurement
     * in this handler's header. The 4-byte extent rides as the first chunk's
     * opening bytes, so the wire shape the page unpacks ([u16 w][u16 h][RGB565])
     * is unchanged. */
    const size_t total = (size_t)4 + bytes;
    size_t left = 0;
    bool budgeted = false;                 /* the loop ran out its clock, not its peer */
    const esp_err_t r = send_paced(req, px, total, &left, &budgeted);
    if (left) {
        /* The 200 is already on the wire and cannot be walked back, so the one
         * honest thing left is to name the shortfall where the bench will read it
         * rather than let a torn plane pass as a whole one. */
        ESP_LOGE(TAG, "preview: %s after %u of %u B",
                 budgeted ? "out of budget" : "socket refused more",
                 (unsigned)(total - left), (unsigned)total);
        sock_abort_on_close(req);
    }
    heap_caps_free(px);
    return r;
}

#if CONFIG_ORB_DEBUG_HTTP
/* GET /api/v1/debug/fx?fx=slide|iris|fade|disc|drum&id=<theme stem>
 *                     [&ms=300][&hold=600][&te=1][&dir=1]
 *
 * The shell-transition bench (main/display/orb_fx.h): animate the glass as it
 * stands into one theme's preview plane, painted outside LVGL straight into the
 * tile ring, hold, and put the glass back from the mirror. Answers the run's
 * per-frame figures as JSON. Measurement only, under the same gate as /screen
 * and /fb: it borrows the panel for under ten seconds and changes nothing a
 * reboot or the next frame would not. Refused while anything else owns the card
 * or the glass, by the h_sd_preview rules plus the store's glass hold. */
static esp_err_t h_debug_fx(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    char fx[12] = "", id[ORB_THEME_HANDLE_MAX + 1] = "", v[12];
    orb_fx_req_t r = { .kind = ORB_FX_SLIDE, .ms = 300, .hold_ms = 600, .te = true, .dir = 1 };
    if (q_param(req, "fx", fx, sizeof fx)) {
        const int k = orb_fx_find(fx);
        if (k < 0) {
            httpd_resp_set_status(req, "400 Bad Request");
            return httpd_resp_sendstr(req,
                "{\"error\":\"unknown fx\",\"known\":[\"slide\",\"iris\",\"fade\",\"disc\",\"drum\"]}");
        }
        r.kind = (orb_fx_kind_t)k;
    }
    if (q_param(req, "ms", v, sizeof v))   r.ms = (uint32_t)atoi(v);
    if (q_param(req, "hold", v, sizeof v)) r.hold_ms = (uint32_t)atoi(v);
    if (q_param(req, "te", v, sizeof v))   r.te = v[0] != '0';
    if (q_param(req, "dir", v, sizeof v))  r.dir = atoi(v) < 0 ? -1 : 1;
    if (r.ms < 1 || r.ms > 3000 || r.hold_ms > 5000) {
        httpd_resp_set_status(req, "400 Bad Request");
        return httpd_resp_sendstr(req, "{\"error\":\"ms must be 1-3000 and hold 0-5000\"}");
    }
    if (!q_param(req, "id", id, sizeof id) || !orb_theme_id_ok(id)) {
        httpd_resp_set_status(req, "400 Bad Request");
        return httpd_resp_sendstr(req, "{\"error\":\"id is missing or not a theme id\"}");
    }
    if (!orb_sd_mounted() || orb_theme_upload_busy() || scan_on_air() || orb_jobs_busy() ||
        orb_theme_glass_held() || display_dma_lent()) {
        httpd_resp_set_status(req, "503 Service Unavailable");
        return httpd_resp_sendstr(req, "{\"error\":\"the card or the glass is busy\",\"retry\":\"later\"}");
    }
    char why[128] = "";
    uint16_t w = 0, h = 0;
    orb_asset_ans_t a = orb_theme_preview_read(id, NULL, 0, &w, &h, why, sizeof why);
    if (a != ORB_ASSET_OK || !w || !h) {
        httpd_resp_set_status(req, "404 Not Found");
        return httpd_resp_sendstr(req, "{\"error\":\"this theme carries no readable preview\"}");
    }
    const size_t bytes = (size_t)w * h * 2u;
    uint16_t *px = heap_caps_malloc(bytes, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (!px) {
        httpd_resp_set_status(req, "503 Service Unavailable");
        return httpd_resp_sendstr(req, "{\"error\":\"no room for the plane\"}");
    }
    const int64_t rd0 = esp_timer_get_time();
    a = orb_theme_preview_read(id, (uint8_t *)px, bytes, &w, &h, why, sizeof why);
    const uint32_t read_ms = (uint32_t)((esp_timer_get_time() - rd0) / 1000);
    if (a != ORB_ASSET_OK) {
        heap_caps_free(px);
        httpd_resp_set_status(req, "404 Not Found");
        return httpd_resp_sendstr(req, "{\"error\":\"the preview vanished\"}");
    }
    orb_fx_report_t rep;
    const esp_err_t e = orb_fx_run(&r, px, w, h, r.ms + r.hold_ms + 4000, &rep);   /* px is the run's now */
    if (e != ESP_OK) {
        httpd_resp_set_status(req, "503 Service Unavailable");
        char body[96];
        snprintf(body, sizeof body, "{\"error\":\"%s\"}", esp_err_to_name(e));
        return httpd_resp_sendstr(req, body);
    }
    char body[512];
    const float fps = rep.anim_us ? rep.frames * 1e6f / (float)rep.anim_us : 0.0f;
    snprintf(body, sizeof body,
             "{\"fx\":\"%s\",\"ms\":%u,\"te\":%s,\"dir\":%d,\"plane\":[%u,%u],\"read_ms\":%u,"
             "\"err\":\"%s\",\"frames\":%d,\"anim_us\":%u,\"fps\":%.1f,"
             "\"frame_avg_us\":%u,\"frame_max_us\":%u,\"compose_avg_us\":%u,\"compose_max_us\":%u,"
             "\"te_avg_us\":%u,\"restore_us\":%u,\"restore_compose_us\":%u,\"ring\":%d}",
             orb_fx_name(r.kind), (unsigned)r.ms, r.te ? "true" : "false", r.dir,
             (unsigned)w, (unsigned)h, (unsigned)read_ms, esp_err_to_name(rep.err),
             rep.frames, (unsigned)rep.anim_us, (double)fps,
             (unsigned)rep.frame_avg_us, (unsigned)rep.frame_max_us,
             (unsigned)rep.compose_avg_us, (unsigned)rep.compose_max_us,
             (unsigned)rep.te_avg_us, (unsigned)rep.restore_us,
             (unsigned)rep.restore_compose_us, rep.tiles);
    return httpd_resp_sendstr(req, body);
}
#endif /* CONFIG_ORB_DEBUG_HTTP */

#if CONFIG_ORB_DEBUG_HTTP
/* GET /api/v1/debug/dial?spans=0|1|2&spin=<deg/s>&rate=<fps>&freeze=0|1&glass=0|1
 *                       [&settle=1500][&ms=4000]
 *
 * The ink-span bench (orb_gfx.h). Sets the knobs — they stay set until the next
 * call or a reboot, `reset=1` clears them — lets the dial settle, then measures
 * `ms` of commits and answers per-frame figures: what the L4 compositor restored,
 * how many pixels its rotated jobs walked (box vs span), what each paint role cost,
 * and, in spans=2, how many blends fell outside the spans (must be 0). ms=0 sets
 * and answers at once. The clock must be on the glass with L4 live for the numbers
 * to mean anything; `l4` in the answer says whether it was. */
static esp_err_t h_debug_dial(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    static int spans = 1, spin, rate, freeze, noglass, nearest, sweep, gifx = 1, osc, aa;   /* the one httpd task */
    char v[12];
    if (q_param(req, "reset", v, sizeof v) && v[0] == '1') {
        spans = spin = rate = freeze = noglass = nearest = sweep = osc = aa = 0;
        spans = 1;                                  /* §49.15: spans are the shipped compositor */
        gifx = 1;
    }
    static int pace10, gevery, prep;
    if (q_param(req, "reset", v, sizeof v) && v[0] == '1') pace10 = gevery = prep = 0;
    if (q_param(req, "prep", v, sizeof v))   prep = atoi(v);
    if (q_param(req, "pace", v, sizeof v))   pace10 = atoi(v);
    if (q_param(req, "gif_every", v, sizeof v)) gevery = atoi(v);
    if (q_param(req, "gif", v, sizeof v))    gifx = atoi(v);
    if (q_param(req, "osc", v, sizeof v))    osc = atoi(v);
    if (q_param(req, "shadow", v, sizeof v)) nearest = strcmp(v, "nearest") == 0;
    if (q_param(req, "sweep", v, sizeof v))  sweep = v[0] == '1';
    if (q_param(req, "spans", v, sizeof v))  spans = atoi(v);
    if (q_param(req, "spin", v, sizeof v))   spin = atoi(v);
    if (q_param(req, "rate", v, sizeof v))   rate = atoi(v);
    if (q_param(req, "freeze", v, sizeof v)) freeze = v[0] == '1';
    if (q_param(req, "glass", v, sizeof v))  noglass = v[0] == '0';
    if (q_param(req, "aa", v, sizeof v))     aa = atoi(v);
    uint32_t settle = 1500, ms = 4000;
    if (q_param(req, "settle", v, sizeof v)) settle = (uint32_t)atoi(v);
    if (q_param(req, "ms", v, sizeof v))     ms = (uint32_t)atoi(v);
    if (settle > 10000) settle = 10000;
    if (ms > 300000) ms = 300000;              /* a minute or five: the seconds hand's whole turn */
    gfx_bench_set(spans, noglass != 0, nearest != 0, aa);
    stage_bench_spin(spin, sweep != 0, osc);
    orb_sched_bench(rate < 0 ? 0 : (uint32_t)rate, freeze != 0, gifx < 1 ? 1u : (uint32_t)gifx);
    orb_sched_bench_grid(pace10, gevery < 0 ? 0u : (uint32_t)gevery);
    if (pace10 || gevery || prep) {
        if (prep != gfx_prep_on()) gfx_prep_mode(prep);
        display_set_idle_hook(prep ? gfx_prep_idle : NULL);
    } else orb_sched_plan_restore();              /* no bench grid: the theme's own plan plays */
    if (settle) vTaskDelay(pdMS_TO_TICKS(settle));
    gfx_prep_stats_t pa, pb;
    gfx_prep_stats(&pa);
    display_bench_holds_start();

    gfx_bench_totals_t a, b;
    uint32_t fa = 0, fb = 0, mx;
    uint64_t ta = 0, tb = 0;
    uint64_t ma, ha, tea, da, mb, hb, teb, db, ra, rpa, rb, rpb;
    orb_sched_jank_t ja, jb;
    const uint32_t ga = orb_sched_bench_gif_frames();
    gfx_bench_totals(&a);
    orb_sched_jank_snapshot(&ja);
    display_bench_snapshot(&fa, &ta, &mx);
    display_bench_phases_us(&ma, &ha, &tea, &da);
    display_bench_render_us_px(&ra, &rpa);
    uint64_t wta, wsa, woa, wtb, wsb, wob;
    orb_wasm_bench_us(&wta, &wsa, &woa);
    (void)orb_wasm_bench_bg_max_us(true);
    const int64_t t0 = esp_timer_get_time();
    if (ms) vTaskDelay(pdMS_TO_TICKS(ms));
    double sec = (double)(esp_timer_get_time() - t0) / 1e6;
    if (sec < 1e-3) sec = 1e-3;                  /* ms=0: a set, not a measurement — no nan */
    gfx_bench_totals(&b);
    gfx_prep_stats(&pb);
    orb_wasm_bench_us(&wtb, &wsb, &wob);
    const uint32_t wbg_max = orb_wasm_bench_bg_max_us(false);
    const uint32_t gb = orb_sched_bench_gif_frames();
    /* The hold log: how many panel refreshes each presented frame stayed up, for every
     * frame and between consecutive gear frames, against the refresh measured at init. */
    const int64_t *ht; const uint8_t *htag; uint32_t hper = 0;
    const uint32_t hn = display_bench_holds_stop(&ht, &htag, &hper);
    uint32_t hold[13] = { 0 }, ghold[25] = { 0 };
    double hsum = 0, hsq = 0;
    int64_t glast = 0;
    for (uint32_t i = 1; i < hn && hper; i++) {
        const double dt = (double)(ht[i] - ht[i - 1]);
        int k = (int)(dt / hper + 0.5);
        hold[k < 0 ? 0 : (k > 12 ? 12 : k)]++;
        hsum += dt; hsq += dt * dt;
    }
    for (uint32_t i = 0; i < hn && hper; i++) {
        if (!(htag[i] & 1)) continue;
        if (glast) { int k = (int)((double)(ht[i] - glast) / hper + 0.5); ghold[k < 0 ? 0 : (k > 24 ? 24 : k)]++; }
        glast = ht[i];
    }
    const double hm = hn > 1 ? hsum / (hn - 1) : 0, hsd = hn > 2 ? sqrt(hsq / (hn - 1) - hm * hm) : 0;
    orb_sched_jank_snapshot(&jb);
    display_bench_snapshot(&fb, &tb, &mx);
    display_bench_phases_us(&mb, &hb, &teb, &db);
    display_bench_render_us_px(&rb, &rpb);

    const uint64_t n = b.commits - a.commits;
    const double per = n ? 1.0 / (double)n : 0.0;
    EXT_RAM_BSS_ATTR static char body[2800];   /* the one httpd task; off its 8 kB stack; PSRAM */
    int k = snprintf(body, sizeof body,
        "{\"aa\":%d,\"apps_ms_per_s\":{\"tick\":%.1f,\"service\":%.1f,\"other\":%.1f,\"bg_max_ms\":%.1f},"
        "\"gif_fps\":%.2f,\"gif_x\":%d,\"osc\":%d,\"shadow\":\"%s\",\"sweep\":%d,\"max_commit_us\":%u,"
        "\"commit_ms_hist\":{\"lt10\":%llu,\"lt20\":%llu,\"lt40\":%llu,\"lt60\":%llu,\"lt90\":%llu,\"ge90\":%llu},"
        "\"tick_gap_x_period\":{\"period_ms\":%u,\"le125\":%u,\"le150\":%u,\"le200\":%u,\"le300\":%u,\"gt300\":%u},"
        "\"spans\":%d,\"spin\":%d,\"rate\":%d,\"freeze\":%d,\"glass\":%d,\"l4\":%s,\"sec\":%.2f,"
        "\"commits\":%llu,\"commit_fps\":%.2f,\"flush_fps\":%.2f,"
        "\"per_commit\":{\"restored_px\":%.0f,\"rot_iter_box_px\":%.0f,\"rot_iter_span_px\":%.0f,"
        "\"escapes\":%llu,\"span_us\":%.0f,\"rest_us\":%.0f,\"paint_us\":%.0f,\"cmp_us\":%.0f,"
        "\"hook_us\":%.0f,\"dma_us\":%.0f,\"te_us\":%.0f,\"render_us\":%.0f},\"roles\":{",
        aa, (wtb - wta) / 1000.0 / sec, (wsb - wsa) / 1000.0 / sec, (wob - woa) / 1000.0 / sec, wbg_max / 1000.0,
        (gb - ga) / sec, gifx, osc, nearest ? "nearest" : "baked", sweep, (unsigned)b.max_us,
        (unsigned long long)(b.hist[0] - a.hist[0]), (unsigned long long)(b.hist[1] - a.hist[1]),
        (unsigned long long)(b.hist[2] - a.hist[2]), (unsigned long long)(b.hist[3] - a.hist[3]),
        (unsigned long long)(b.hist[4] - a.hist[4]), (unsigned long long)(b.hist[5] - a.hist[5]),
        (unsigned)jb.period_ms, (unsigned)(jb.le125 - ja.le125), (unsigned)(jb.le150 - ja.le150),
        (unsigned)(jb.le200 - ja.le200), (unsigned)(jb.le300 - ja.le300), (unsigned)(jb.gt300 - ja.gt300),
        spans, spin, rate, freeze, noglass ? 0 : 1, orb_sched_l4_active() ? "true" : "false", sec,
        (unsigned long long)n, n / sec, (fb - fa) / sec,
        (b.restored_px - a.restored_px) * per, (b.iter_box_px - a.iter_box_px) * per,
        (b.iter_span_px - a.iter_span_px) * per, (unsigned long long)(b.escapes - a.escapes),
        (b.span_us - a.span_us) * per, (b.rest_us - a.rest_us) * per,
        (b.paint_us - a.paint_us) * per, (b.cmp_us - a.cmp_us) * per,
        (hb - ha) * per, (db - da) * per, (teb - tea) * per, (rb - ra) * per);
    static const char *const rn[CLK_PAINT_ROLES] = { "hour", "minute", "second", "shadow_still",
                                                      "cw", "glass", "comp", "aux" };
    for (int i = 0; i < CLK_PAINT_ROLES && k > 0 && k < (int)sizeof body - 80; i++)
        k += snprintf(body + k, sizeof body - k, "%s\"%s\":[%.0f,%.0f]", i ? "," : "", rn[i],
                      (b.role_blend[i] - a.role_blend[i]) * per, (b.role_us[i] - a.role_us[i]) * per);
    if (k > 0 && k < (int)sizeof body - 80) k += snprintf(body + k, sizeof body - k,
        "},\"pace10\":%d,\"gif_every\":%d,\"refresh_us\":%u,\"presented\":%u,"
        "\"interval_ms\":[%.2f,%.2f],\"hold\":[", pace10, gevery, (unsigned)hper, (unsigned)hn,
        hm / 1000.0, hsd / 1000.0);
    for (int i = 1; i <= 12 && k > 0 && k < (int)sizeof body - 16; i++)
        k += snprintf(body + k, sizeof body - k, "%s%u", i > 1 ? "," : "", (unsigned)hold[i]);
    if (k > 0 && k < (int)sizeof body - 16) k += snprintf(body + k, sizeof body - k, "],\"gear_hold\":[");
    for (int i = 1; i <= 24 && k > 0 && k < (int)sizeof body - 16; i++)
        k += snprintf(body + k, sizeof body - k, "%s%u", i > 1 ? "," : "", (unsigned)ghold[i]);
    if (k > 0 && k < (int)sizeof body - 300) k += snprintf(body + k, sizeof body - k,
        "],\"prep\":{\"mode\":%d,\"rows_ahead\":%llu,\"rows_sync\":%llu,\"swaps_ready\":%llu,"
        "\"swaps_late\":%llu,\"rebuilds\":%llu,\"mismatch_px\":%llu,\"checked_px\":%llu,"
        "\"live_px\":%llu,\"copy_px\":%llu", prep,
        (unsigned long long)(pb.rows_ahead - pa.rows_ahead), (unsigned long long)(pb.rows_sync - pa.rows_sync),
        (unsigned long long)(pb.swaps_ready - pa.swaps_ready), (unsigned long long)(pb.swaps_late - pa.swaps_late),
        (unsigned long long)(pb.rebuilds - pa.rebuilds), (unsigned long long)(pb.mismatch_px - pa.mismatch_px),
        (unsigned long long)(pb.checked_px - pa.checked_px), (unsigned long long)(pb.live_px - pa.live_px),
        (unsigned long long)(pb.copy_px - pa.copy_px));
    if (k > 0 && k < (int)sizeof body - 4) snprintf(body + k, sizeof body - k, "}}");
    return httpd_resp_sendstr(req, body);
}
#endif /* CONFIG_ORB_DEBUG_HTTP */

/* POST /api/v1/sd/rescan — the card-detect replacement. With no detect line wired,
 * this is the only way a card inserted after boot becomes visible without opening the
 * case or rebooting. */
static esp_err_t h_sd_rescan(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    const esp_err_t e = orb_sd_remount();
    char b[176];
    snprintf(b, sizeof b, "{\"mounted\":%s,\"card\":\"%.40s\"}",
             e == ESP_OK ? "true" : "false", e == ESP_OK ? orb_sd_card_id() : "");
    return httpd_resp_sendstr(req, b);
}

/* GET /api/v1/apps — the /sd/apps drop zone, listed with its reasons (P4).
 *
 * The shown-with-reason rule is h_sd's, inherited whole: every file the walk
 * surfaces gets a row, refused ones with the reader's own sentence in "why"
 * and not one word re-cut here. The owner's problem is different for "copied
 * nothing" and "copied four, all refused", and only the row can say which.
 *
 * The rows STREAM instead of assembling into one big buffer — a deliberate
 * departure from h_sd's single static json[6144]. The drop zone lists up to
 * ORB_APP_SCAN_MAX (16) candidates where themes list 12, and each row's
 * "why" escapes to 510 B at worst, so the single-buffer version would cost
 * ~9 KB of static internal DRAM on a device whose post-boot internal free
 * the plan measures in tens of KB (§15). Here each row builds in its own
 * scratch and a per-row overflow is arithmetic, not luck: every field's
 * escape bound is pinned by tools/host_orbapp_scan_test.py, which
 * recomputes row_worst() from the shipped headers and goes red when the
 * row outgrows its scratch. A format that cannot overflow needs no
 * all-or-nothing error body, because there is no partial to protect. */
/* One streamed row. The widest form is a card row's and every field in it is bounded:
 * slug and title are capped by ORB_APP_*_MAX with JSON escapes doubled (64 B each), cap
 * names top out at ORBAPP_CAPS_NAMES_MAX, and D37's five identity words cost
 * 5 * (10 digits + 14 B of key, quotes and comma) = 120 B. 1024 carried the row before
 * those words with room to spare; the macro below carries this one, and the handler's
 * PSRAM block sizing follows the macro.
 *
 * S6 added a sixth word to the installed tier — "version", a 32-byte field whose grammar
 * admits no character needing an escape beyond '-' and '.', so its worst cell is
 * 2 * 31 + 13 = 75 B and the row's total is 496 B. §63's "built" adds 13 of them, and
 * the row answers "installed, and standing on the dial" apart from "walkable", which is
 * only the module's answer. The scratch did not move: the CARD
 * tier's row (stem, slug, title and a 128-byte why) is the wider of the two, and the
 * sentinel recomputes that one from the shipped headers. D38 gave the CARD tier that
 * same word — the Update button answers "is the card copy older than the shelf", and
 * only the device can read a container header on the card — and the sentinel term
 * moved with it: the card row's total is 1083 B and the scratch still carries it.
 * gal46 put a sixth word on the INSTALLED tier: "editor" costs its row at most 15 B
 * (comma, the 10-byte key, and `false`), the installed row stays under the card row,
 * and the scratch does not move.
 *
 * K1-3 measured the installed tier again, as this comment always asked, and grew the
 * scratch: eight installed rows at the longest fields, by term — slug/title/version
 * doubled 48 + 64 + 62 B, caps 40, reason 162, secrets 259, the five identity words
 * (10 digits + key, quotes and comma each) 134, the five bools 99, slot/n_settings
 * 30, skeleton (leading comma, braces, literal words) ~314 — a card row at 1050 B.
 * K1-3's three cells worst-case 71 B more (sig 16: worst "builtin"; sig_role 23:
 * worst "release"; held 55: key, quotes, comma, and the cell's own %.44s cap on the
 * sentence, which admits no escapable character). 1050 + 71 = 1121 < 1152: the row
 * bound was re-measured and does not move. The integration-9 merge puts both words on the
 * row: gal46's "editor" (at most 15 B) beside K1-3's 71 B, 1050 + 71 + 15 = 1136 < 1152.
 * M1f adds `,"paid":true` (12 B) to a paid row: 1136 + 12 = 1148 < 1152.
 *
 * D53 moves the caps term, and this time the row moves with it. The cell was sized 40 while
 * the owner's nine cap names joined by ", " are 65 B, so an app that declares them all
 * printed an EMPTY caps string — a disclosure that reads as "uses nothing beyond its own
 * screen". Both buffers now read ORBAPP_CAPS_NAMES_MAX (72), and the scratch is re-measured
 * at that term: the card tier 2 * (56 + 24 + 32 + 256) = 736, caps 72, hex 8, five digits 50,
 * ok 12, skeleton 162, version cell 2 * 31 + 13 = 75 — 1115 B; the INSTALLED tier, which
 * K1-3 last priced with caps at 40, is 1148 - 40 + 72 = 1180 B. 1216 carries the wider of
 * the two with the three words of the tail owed after it, and the handler's PSRAM block
 * sizing follows the macro. tools/host_orbapp_scan_test.py recomputes the card tier from the
 * shipped headers and goes red if this arithmetic ever stops holding. */
#define APPS_ROW_MAX 1216

/* P4a's installed tier — streamed by h_apps_list on every response, card or
 * no card: what is ON the dial does not depend on what is in the socket. One
 * row per used table position (the span is positional — NULL answers are
 * holes, and a hole is a free slot, not the end of the list). The row carries
 * everything the page needs to draw its two buttons: identity for the POST,
 * state for the labels, and on_glass for the one refusal the page should warn
 * about before the device does. */
static void apps_send_installed(httpd_req_t *req, char *row, size_t rowsz)
{
    char e_slug[2 * ORB_APP_SLUG_MAX], e_title[2 * ORB_APP_TITLE_MAX],
         caps[ORBAPP_CAPS_NAMES_MAX];
    /* S6: the version's escape bound is the slug's rule at the version's width. The
     * grammar refuses every character JSON would need to escape except '-' and '.',
     * both escape-free, so the doubled width is arithmetic headroom and not a
     * expectation — the same reason the row bound below is a bound. */
    char e_version[2 * ORB_APP_VERSION_MAX];
    /* K1-3's signature cells answer from the row's own words: `sig` is one of five
     * fixed lowercase keys (worst word "builtin": 2 + 7 + 6 + 1 = 16 B), `sig_role`
     * one of two (worst "release": 2 + 11 + 9 + 1 = 23 B), and `held` carries the
     * load rule's sentence — none of which contains a character JSON escapes, so the
     * literal bound is the sentence's length, and the cell's %.44s precision caps it
     * however it arrived. Worst case added to a row: sig + held = 16 + 55 = 71 B;
     * the row bound below carries it, rounded. */
    char sig[8], sig_role[24];
    char held[56];
    int seen = 0;
    /* The compiled tier first (indices 0..ORB_APP_BASE-1). P4a streamed only
     * cards; a built-in that C2 quarantined at boot is exactly the row an owner
     * must see and clear, and it answers installed=false (init_all skipped it),
     * so the card loop below would hide it. A built-in is always on and never
     * togglable, so drawInst shows only a Clear button for a failed one, and the
     * reason rides along so the fault is named rather than a bare FAILED chip. */
    for (size_t i = 0; i < ORB_APP_BASE; i++) {
        const orb_app_t *a = orb_app_row(i);
        if (!a) continue;
        json_put(e_slug, sizeof e_slug, a->slug);
        json_put(e_title, sizeof e_title, a->title ? a->title : "");
        if (orbapp_caps_names(orb_svc_grants(a), caps, sizeof caps) < 0)
            caps[0] = '\0';
        char e_reason[2 * 96];
        json_put(e_reason, sizeof e_reason, orb_svc_fault_reason(a));
        /* K1-3: a compiled row was never a container and never checked — the
         * word says so rather than leaving the key off, because the Manager's
         * Apps face sorts on it and silence would read as damage. */
        snprintf(sig, sizeof sig, "%s", "builtin");
        sig_role[0] = '\0';
        held[0] = '\0';
        const int w = snprintf(row, rowsz,
            "%s{\"slug\":\"%s\",\"title\":\"%s\",\"slot\":%d,\"caps\":\"%s\","
            "\"period_ms\":%" PRIu32 ",\"n_settings\":%d,"
            "\"failed\":%s,\"walkable\":%s,\"on_glass\":%s,"
            "\"built\":%s,\"compiled\":true,\"reason\":\"%s\""
            ",\"sig\":\"%s\"%s%s}",
            seen++ ? "," : "", e_slug, e_title, (int)i, caps,
            a->period_ms, a->n_settings,
            orb_app_failed_live(a) ? "true" : "false",
            a->iface ? "true" : "false",
            (a == orb_app_current() || a->active) ? "true" : "false",
            a->init_done ? "true" : "false", e_reason,
            sig, sig_role, held);
        if (w < 0 || (size_t)w >= rowsz) {
            ESP_LOGE(TAG, "compiled app row exceeded %d B", (int)rowsz);
            httpd_resp_send_chunk(req, "{}", HTTPD_RESP_USE_STRLEN);
            continue;
        }
        httpd_resp_send_chunk(req, row, HTTPD_RESP_USE_STRLEN);
    }
    for (size_t i = ORB_APP_BASE; i < orb_app_rows(); i++) {
        const orb_app_t *a = orb_app_row(i);
        if (!a || !a->installed) continue;
        json_put(e_slug, sizeof e_slug, a->slug);
        json_put(e_title, sizeof e_title, a->title ? a->title : "");
        json_put(e_version, sizeof e_version, a->version ? a->version : "");
        if (orbapp_caps_names(a->caps, caps, sizeof caps) < 0)
            caps[0] = '\0';                       /* same rule as the card tier */
        /* D36: no row carries a shipping label. The hub seeds the clock and the
         * picker as ordinary .orbapp files through this page’s own doors, so a
         * row’s history is not a fact about the row — the ledger is the ledger. */
        /* §43: the ids of the app's secret settings, so the hub can draw a write-only
         * field for each without knowing the app. Ids are [a-z0-9_] by the reader's
         * grammar, so they need no escape; 16 of 15 B is 288 B of the row's headroom. */
        char secrets[16 * 18 + 3];
        size_t sn = 0;
        secrets[sn++] = '[';
        for (int k = 0; k < a->n_settings; k++) {
            if (a->settings[k].type != ORB_SET_SECRET) continue;
            const int m = snprintf(secrets + sn, sizeof secrets - sn, "%s\"%s\"",
                                   sn > 1 ? "," : "", a->settings[k].id);
            if (m < 0 || (size_t)m >= sizeof secrets - sn - 1) break;
            sn += (size_t)m;
        }
        secrets[sn++] = ']';
        secrets[sn] = '\0';
        /* why a failed row failed: its fault record, or its load refusal this boot */
        char e_why[2 * 96];
        json_put(e_why, sizeof e_why, orb_svc_fault_reason(a));
        /* D37: the identity tuple rides the card tier and only the card tier. A
         * compiled row was never a container, so its five words are zero, and printing
         * that zero would tell an operator reading the field on the hub that their clock
         * ships no editor — an answer about a file that does not exist. Omitting the
         * keys says the true thing: there is nothing here to compare.
         *
         * gal46 adds the word beside the checksum that says what the checksum cannot: the
         * region's bytes hold an EDITOR. G5 put an app's web page in this same region, so a
         * shipped app verifies 14 KB of page and has nothing to author, and a hub reading the
         * checksum alone would offer it a Themes pane, a Compose button and an Edit link that
         * opens nothing. orb_page_editor_has answers 1, 0 or -1; a -1 — the card is the
         * computer's disk, or busy, or gone — prints the OLD answer, because a card that
         * cannot say now must never be the reason an app loses a pane it plainly has. */
        const int ed_has = orb_page_editor_has(a->slug);
        const char *ed_word = (ed_has == 1 || (ed_has < 0 && a->editor_crc != 0))
                                  ? "true" : "false";
        /* K1-3: the seal's answer for this row. `sig` names what the install-time
         * check recorded — signed, dev, legacy, or held (a seal the load rule did
         * not allow to run, whose sentence then rides in `held`); `sig_role` is
         * the verifying key's role and belongs to signed rows alone. */
        switch (a->sig_state) {
            case ORB_APP_SIG_SIGNED:  snprintf(sig, sizeof sig, "%s", "signed"); break;
            case ORB_APP_SIG_DEV:     snprintf(sig, sizeof sig, "%s", "dev"); break;
            case ORB_APP_SIG_LEGACY:  snprintf(sig, sizeof sig, "%s", "legacy"); break;
            case ORB_APP_SIG_HELD:    snprintf(sig, sizeof sig, "%s", "held"); break;
            default:                  snprintf(sig, sizeof sig, "%s", "builtin"); break;
        }
        if (a->sig_state == ORB_APP_SIG_SIGNED)
            snprintf(sig_role, sizeof sig_role,
                     ",\"sig_role\":\"%s\"", a->sig_role == 1 ? "release" : "app");
        else
            sig_role[0] = '\0';
        if (a->sig_state == ORB_APP_SIG_HELD && a->failed) {
            /* the held sentence, straight off the load rule — the refused word
             * carries it prefixed with "held: "; the cell carries the fact */
            const char *r = orb_svc_fault_reason(a);
            const char *p = !strncmp(r, "held: ", 6) ? r + 6 : r;
            snprintf(held, sizeof held, ",\"held\":\"%.44s\"", p);
        } else
            held[0] = '\0';
        const int w = snprintf(row, rowsz,
            "%s{\"slug\":\"%s\",\"title\":\"%s\",\"slot\":%d,\"caps\":\"%s\","
            "\"period_ms\":%" PRIu32 ",\"n_settings\":%d,"
            "\"failed\":%s,\"walkable\":%s,\"on_glass\":%s,\"built\":%s,"
            "\"geom_crc\":%" PRIu32 ",\"code_crc\":%" PRIu32 ","
            "\"code_size\":%" PRIu32 ",\"serial\":%" PRIu32 ","
            "\"editor_crc\":%" PRIu32 ",\"editor\":%s,\"version\":\"%s\",\"secrets\":%s,"
            "\"reason\":\"%s\",\"sig\":\"%s\"%s%s%s}",
            seen++ ? "," : "", e_slug, e_title, (int)(i - ORB_APP_BASE), caps,
            a->period_ms, a->n_settings,
            orb_app_failed_live(a) ? "true" : "false",
            a->iface ? "true" : "false",
            (a == orb_app_current() || a->active) ? "true" : "false",
            a->init_done ? "true" : "false",
            a->geom_crc, a->code_crc, a->code_size, a->serial, a->editor_crc,
            ed_word, e_version, secrets, e_why, sig, sig_role, held,
            a->paid ? ",\"paid\":true" : "");   /* M1f: a paid app (an OSEAL2 row) */
        if (w < 0 || (size_t)w >= rowsz) {        /* cannot: bounds are arithmetic;
                                                  * a placeholder keeps the body valid */
            ESP_LOGE(TAG, "installed app row exceeded %d B", (int)rowsz);
            httpd_resp_send_chunk(req, "{}", HTTPD_RESP_USE_STRLEN);
            continue;
        }
        httpd_resp_send_chunk(req, row, HTTPD_RESP_USE_STRLEN);
    }
}

/* ---- D37: GET /api/v1/apps/editor?id=<stem> — an app's editor, off the card ---
 *
 * The one read-only door onto a container region the firmware installs nothing
 * from (§5.2). The hub opens an installed app's editor by asking for these bytes,
 * unpacks the ZIP they carry, and serves it as the app's authoring surface; the
 * dial never runs them, and this handler is why the posture holds: it streams a
 * region out of a header the install ladder already passed, and it has no path to
 * a partition, a slot, or the registry.
 *
 * It addresses a container by CARD STEM and not by installed slot, which is the
 * same handle h_apps_install takes. That is deliberate rather than an oversight:
 * the editor lives in the card file, because the installed prefix does not carry
 * it — the one place the two views of an app genuinely differ, and the hub's
 * Themes face knows the stem from the row it is already listing. A slug with no
 * card file behind it answers 404 with the install ladder's own sentence.
 *
 * The body is the raw region: a ZIP archive, self-identifying, and NOT wrapped in
 * JSON. Content-Length comes from the header the door already verified, so a hub
 * can size its unpack before it asks for a byte. Errors stay JSON, matching
 * h_sd_preview's split between a plane and a refusal. */
#define EDITOR_BUDGET_MS 30000        /* a 2 MiB region at a real radio's pace */

typedef struct {
    httpd_req_t *req;
    uint32_t total;               /* the region's length, for Content-Length */
    char len[16];                 /* the Content-Length value, alive till send.
                                   * httpd_resp_set_hdr stores the POINTER, not a
                                   * copy; a stack local here serialized as garbage
                                   * MIME bytes the first real chunk went out (the
                                   * 2026-10-27 bench saw "Content-Length: \x98]…").
                                   * The header's value must outlive every call
                                   * between the framing and the last send. */
    bool sent;                    /* a chunk is on the wire; the status line is spent */
    esp_err_t err;
} editor_sink_t;

static esp_err_t editor_chunk(const uint8_t *bytes, size_t n, void *vctx)
{
    editor_sink_t *k = (editor_sink_t *)vctx;
    if (bytes == NULL) {
        /* The framing call, and the only one that arrives with NULL bytes. It
         * carries the region's length in n — set here, before any header is
         * touched, because Content-Length is the one number the reader had and
         * the sink would otherwise invent. Headers are set here and not
         * earlier: until the door has read a verified header it does not know
         * the region's length, and a Content-Length guessed from anything else
         * is a response that lies. If the door then refuses, nothing has been
         * sent and the handler still owns the status line — so this sets pending
         * headers, overridable, which is exactly what httpd_resp_set_* is. */
        k->total = (uint32_t)n;
        httpd_resp_set_type(k->req, "application/octet-stream");
        httpd_resp_set_hdr(k->req, "Cache-Control", "no-store");
        snprintf(k->len, sizeof k->len, "%u", (unsigned)k->total);
        httpd_resp_set_hdr(k->req, "Content-Length", k->len);
        return ESP_OK;
    }
    if (k->err != ESP_OK) return k->err;   /* already stopped; send nothing more */
    if (httpd_resp_send_chunk(k->req, (const char *)bytes, n) != ESP_OK) {
        k->err = ESP_FAIL;            /* peer gone; the rest of the card is moot */
        k->sent = true;
        return ESP_FAIL;
    }
    k->sent = true;
    return ESP_OK;
}

static esp_err_t h_app_editor(httpd_req_t *req)
{
    char stem[ORB_SD_NAME_MAX + 1] = "";
    if (!q_param(req, "id", stem, sizeof stem)) {
        httpd_resp_set_type(req, "application/json");
        httpd_resp_set_hdr(req, "Cache-Control", "no-store");
        httpd_resp_set_status(req, "400 Bad Request");
        return httpd_resp_sendstr(req, "{\"error\":\"id is missing\"}");
    }
    if (scan_on_air() || orb_jobs_busy()) {   /* the preview door's two rules */
        httpd_resp_set_type(req, "application/json");
        httpd_resp_set_hdr(req, "Cache-Control", "no-store");
        httpd_resp_set_status(req, "503 Service Unavailable");
        return httpd_resp_sendstr(req, orb_jobs_busy()
            ? "{\"error\":\"a theme job holds the card\",\"retry\":\"later\"}"
            : "{\"error\":\"the radio is scanning\",\"retry\":\"later\"}");
    }
    uint32_t total = 0;
    const char *why = NULL;
    editor_sink_t sink = { .req = req, .err = ESP_OK };
    const esp_err_t e = orb_app_editor_read(stem, editor_chunk, &sink, &total, &why);
    if (e == ESP_OK && sink.sent)
        (void)httpd_resp_send_chunk(req, NULL, 0);   /* close the chunked body */
    if (e != ESP_OK) {
        /* Once a byte is on the wire the 200 is spent and cannot be walked back,
         * so the honest end is to name the shortfall where the bench reads it and
         * stop — h_sd_preview's rule for a plane torn mid-flight, for the same
         * reason: a silently short body is damage nobody can see. */
        if (!sink.sent) {
            httpd_resp_set_type(req, "application/json");
            httpd_resp_set_hdr(req, "Cache-Control", "no-store");
            httpd_resp_set_status(req, e == ESP_ERR_NOT_FOUND ? "404 Not Found"
                                 : e == ESP_ERR_INVALID_STATE ? "503 Service Unavailable"
                                 : "422 Unprocessable Entity");
            char b[224];
            snprintf(b, sizeof b, "{\"error\":\"%s\"}",
                     why && *why ? why : "the editor region did not read");
            return httpd_resp_sendstr(req, b);
        }
        ESP_LOGE(TAG, "editor %s: torn after %u B (%s)", stem,
                 (unsigned)sink.total, why && *why ? why : "reader gone");
        sock_abort_on_close(req);
        return e;
    }
    return e;
}

static esp_err_t h_apps_list(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");

    /* The rows array AND the row scratch live in PSRAM, not in .bss. This
     * file's own heap ladders log internal free in double digits by the time
     * httpd starts, and the task's 8 kB stack (cfg.stack_size, sized for the
     * FatFs chain) plus the card's AES scratch both draw from what is left:
     * the internal-static version of these buffers starved one or the other
     * on orb-A the day it shipped (ESP_ERR_HTTPD_TASK 2026-10-12 — the boot
     * window here is a two-way squeeze, and every static this page adds
     * bids against both). One PSRAM block carries the 16 rows and, appended
     * past them, the row scratch; the escapes are stack locals, the
     * h_sd convention for buffers under ~1 kB (its d_id/d_why sit on the
     * same 8 kB task this handler runs on). */
    static orbapp_scan_entry_t *ent;
    static char *row;                      /* tail bytes of the same block */
    if (!ent) {
        ent = heap_caps_malloc(ORB_APP_SCAN_MAX * sizeof *ent + APPS_ROW_MAX,
                               MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
        if (ent)
            row = (char *)(ent + ORB_APP_SCAN_MAX);
        if (!ent) {
            ESP_LOGE(TAG, "apps listing: no PSRAM for the row block");
            httpd_resp_set_status(req, "503 Service Unavailable");
            return httpd_resp_sendstr(req, "{\"error\":\"out of memory\",\"code\":\"out_of_memory\"}");
        }
    }
    const int n = orb_app_scan(ent, ORB_APP_SCAN_MAX);
    /* Read AFTER the scan: the walk asks the volume to mount itself
     * (orb_files.c:185), so a card inserted after boot answers true here and
     * the listing needs no rescan press to know about it. */
    const bool mounted = orb_sd_mounted();
    char closer[8];
    snprintf(closer, sizeof closer, "]}");
    char card[83], head[208];
    json_put(card, sizeof card, mounted ? orb_sd_card_id() : "");
    if (n < 0 && !mounted) {
        /* The reason travels with the refusal: a card that answered in a format the orb
         * cannot read is a different fix from a socket nothing answered in. */
        char why[200];
        json_put(why, sizeof why, orb_sd_why());
        httpd_resp_send_chunk(req, "{\"mounted\":false,\"live_install\":true,\"why\":\"", HTTPD_RESP_USE_STRLEN);
        httpd_resp_send_chunk(req, why, HTTPD_RESP_USE_STRLEN);
        httpd_resp_send_chunk(req, "\",\"count\":-1,\"apps\":[],\"installed\":[",
                              HTTPD_RESP_USE_STRLEN);
        apps_send_installed(req, row, APPS_ROW_MAX);
        httpd_resp_send_chunk(req, closer, HTTPD_RESP_USE_STRLEN);
        return httpd_resp_send_chunk(req, NULL, 0);
    }
    if (n < 0) {
        /* The card answered and the walk still refused: what it refused is
         * the apps DIRECTORY. An absent directory is not the same answer as
         * an empty one (orb_files.c:196), and this distinction is the whole
         * difference for the owner between "the folder is misnamed" and "the
         * files are there but all refused" — the second lists rows. */
        snprintf(head, sizeof head,
                 "{\"mounted\":true,\"live_install\":true,\"card\":\"%s\","
                 "\"count\":-1,\"apps\":[],\"installed\":[",
                 card);
        httpd_resp_send_chunk(req, head, HTTPD_RESP_USE_STRLEN);
        apps_send_installed(req, row, APPS_ROW_MAX);
        httpd_resp_send_chunk(req, closer, HTTPD_RESP_USE_STRLEN);
        return httpd_resp_send_chunk(req, NULL, 0);
    }
    snprintf(head, sizeof head,
             "{\"mounted\":true,\"card\":\"%s\",\"count\":%d,\"apps\":[",
             card, n);
    httpd_resp_send_chunk(req, head, HTTPD_RESP_USE_STRLEN);

    char e_stem[2 * sizeof ent[0].stem], e_slug[2 * sizeof ent[0].slug],
         e_title[2 * sizeof ent[0].title], e_why[2 * sizeof ent[0].why],
         e_version[2 * sizeof ent[0].version];
    char caps[ORBAPP_CAPS_NAMES_MAX];
    for (int i = 0; i < n; i++) {
        /* stem is the handle every later call comes back with — the same
         * device-issued-name rule as a theme id. The three escape buffers
         * stay filled but empty on a pre-CRC refusal (row_decide's blanking
         * rule), and the claimed app_id/caps ride along post-CRC so the
         * owner can name the file that lied about itself. */
        const orbapp_scan_entry_t *const e = &ent[i];
        json_put(e_stem,  sizeof e_stem,  e->stem);
        json_put(e_slug,  sizeof e_slug,  e->slug);
        json_put(e_title, sizeof e_title, e->title);
        json_put(e_why,   sizeof e_why,   e->why);
        json_put(e_version, sizeof e_version, e->version);   /* D38 */
        if (orbapp_caps_names(e->caps, caps, sizeof caps) < 0)
            caps[0] = '\0';        /* a belt, not a door: the buffer is
                                    * ORBAPP_CAPS_NAMES_MAX, which is the whole
                                    * owner list joined, so an answer that fits
                                    * the header's caps word fits this one too.
                                    * Never show a torn-off disclosure line, and
                                    * never an empty one for an app that declared
                                    * everything (D53). */
        const int w = snprintf(row, APPS_ROW_MAX,
            "%s{\"stem\":\"%s\",\"slug\":\"%s\",\"title\":\"%s\",\"app_id\":\"0x%08" PRIx32 "\","
            "\"caps\":\"%s\",\"period_ms\":%" PRIu32 ",\"serial\":%" PRIu32 ","
            "\"n_settings\":%" PRIu32 ",\"art_size\":%" PRIu32 ",\"file_size\":%" PRIu32 ","
            "\"version\":\"%s\","
            "\"ok\":%s,\"why\":\"%s\"}",
            i ? "," : "", e_stem, e_slug, e_title, e->app_id, caps,
            e->period_ms, e->serial, e->n_settings, e->art_size, e->file_size,
            e_version,
            e->err == ESP_OK ? "true" : "false", e_why);
        if (w < 0 || (size_t)w >= APPS_ROW_MAX) {
            /* The bound check says it cannot; a placeholder keeps the body
             * valid JSON if someone disproves the arithmetic anyway, and the
             * log names the row so the sentinel's omission shows up red. */
            ESP_LOGE(TAG, "apps row %d exceeded %d B — host_orbapp_scan_test "
                          "row bound is stale", i, APPS_ROW_MAX);
            httpd_resp_send_chunk(req, "{}", HTTPD_RESP_USE_STRLEN);
            continue;
        }
        httpd_resp_send_chunk(req, row, HTTPD_RESP_USE_STRLEN);
    }
    /* Close the card tier, then the installed tier (P4a), then the object.
     * §63's "live_install" says what this firmware does with an arrival: an install
     * lands on the dial, an uninstall frees its engine, and neither asks for a reboot.
     * It is a capability bit and not a state — the hub's Apps face reads it to decide
     * whether an empty restart_owed list means "nothing to reload" or "this orb is
     * older than the rule", and it is true on every response, including the two
     * no-card answers above, because an orb with no card still reboots for nothing. */
    httpd_resp_send_chunk(req, "],\"installed\":[", HTTPD_RESP_USE_STRLEN);
    apps_send_installed(req, row, APPS_ROW_MAX);
    /* The installs holding their restart (?defer=1): the hub reads a stem here as
     * copied, and the key's presence as this firmware taking defer at all. */
    httpd_resp_send_chunk(req, "],\"live_install\":true,\"restart_owed\":[", HTTPD_RESP_USE_STRLEN);
    {
        const char *owed[16];
        const int n = orb_app_install_owed(owed, 16);
        for (int i = 0; i < n && i < 16; i++) {
            snprintf(row, APPS_ROW_MAX, "%s\"%s\"", i ? "," : "", owed[i]);
            httpd_resp_send_chunk(req, row, HTTPD_RESP_USE_STRLEN);
        }
        /* and the last install that failed, so a deferred one that will never be
         * owed is named rather than waited on */
        char t_stem[ORB_SD_NAME_MAX + 1], t_why[160], t_err[40];
        json_put(t_stem, sizeof t_stem, orb_app_install_try_stem());
        json_put(t_why, sizeof t_why, orb_app_install_try_why());
        json_put(t_err, sizeof t_err, orb_app_install_try_error());
        snprintf(row, APPS_ROW_MAX, "],\"try_stem\":\"%s\",\"try_why\":\"%s\",\"try_error\":\"%s",
                 t_stem, t_why, t_err);
        httpd_resp_send_chunk(req, row, HTTPD_RESP_USE_STRLEN);
        snprintf(closer, sizeof closer, "\"}");
    }
    /* the chunked-encoding contract (esp_http_server.h:1129): finish by calling
     * the chunk API with length 0 — that is the terminating chunk. */
    httpd_resp_send_chunk(req, closer, HTTPD_RESP_USE_STRLEN);
    return httpd_resp_send_chunk(req, NULL, 0);
}

/* POST /api/v1/apps/install?id=X — queue a card .orbapp onto the worker (P4).
 *
 * The browser names a container by the card stem the /api/v1/apps listing gave
 * it, never by a path it typed: orb_app_install resolves that stem by walking the
 * registered ("orb","apps") source and re-verifying the header under the card lock,
 * so a crafted id can only ever select a real .orbapp in the drop zone. The route
 * itself only validates the stem is a legal FATFS name (orb_sd_name_ok) and queues
 * the job; the multi-second card-to-flash copy is the worker's, exactly as a theme
 * install's is. i6-1 F7: the reply now waits up to ORB_APP_ANSWER_WAIT_MS for the
 * job's FIRST decision and carries it — a refusal answers with its real status and
 * the ladder's sentence, the knob with confirming, and a passed ladder with
 * installing checked:true. A job that has not decided inside the bound answers
 * installing checked:false, exactly as the 202-style reply did: the outcome is in
 * the /apps row's try_* words when the poll lands. */
EXT_RAM_BSS_ATTR static orb_app_answer_t s_ans_door;   /* httpd is one task (spec §4) */
EXT_RAM_BSS_ATTR static char s_ans_body[768];
EXT_RAM_BSS_ATTR static char s_ans_status[40];   /* PSRAM (integration-9) */
static esp_err_t h_apps_install(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    char stem[ORB_SD_NAME_MAX + 1] = "";
    if (!q_param(req, "id", stem, sizeof stem) || !orb_sd_name_ok(stem)) {
        httpd_resp_set_status(req, "400 Bad Request");
        return httpd_resp_sendstr(req, "{\"error\":\"id is missing or not a usable app name\",\"code\":\"bad_app_id\"}");
    }
    /* defer=1: copy now, restart later (the hub's batched update ends its run with
     * one /api/v1/reboot, or with an install that does not defer) */
    char dv[4] = "";
    const bool defer = q_param(req, "defer", dv, sizeof dv) && dv[0] == '1';
    const esp_err_t e = orb_app_install_post(stem, defer, &s_ans_door, ORB_APP_ANSWER_WAIT_MS);
    if (e == ESP_ERR_INVALID_STATE) {
        /* F19 (bench integration-7): the job that holds the worker is often an older
         * install waiting on its knob ask — a question on the glass. That answer is
         * F14's, byte for byte (orb_app_answer_reply over a confirm_busy refusal), so
         * Orb Manager and the SDK say the same sentence whichever door met the card. */
        const bool on_glass = orb_confirm_would_busy();
        if (on_glass) {
            memset(&s_ans_door, 0, sizeof s_ans_door);
            s_ans_door.state = ORB_APP_ANS_REFUSED;
            s_ans_door.code = "confirm_busy";
            s_ans_door.http = 409;
            strlcpy(s_ans_door.why, "another question is on the orb's glass; try again",
                    sizeof s_ans_door.why);
            if (orb_app_answer_reply(&s_ans_door, stem, s_ans_status, sizeof s_ans_status,
                                     s_ans_body, sizeof s_ans_body) >= 0) {
                httpd_resp_set_status(req, s_ans_status);
                return httpd_resp_sendstr(req, s_ans_body);
            }
        }
        /* One job at a time (orb_jobs' gate): a second press while a copy runs is
         * 409, not 422 — the app may be perfectly installable and the answer is to
         * wait for the first to finish and reload. */
        httpd_resp_set_status(req, "409 Conflict");
        return httpd_resp_sendstr(req, "{\"error\":\"a card job is already running\",\"code\":\"card_job_running\"}");
    }
    if (e == ESP_ERR_NO_MEM) {
        httpd_resp_set_status(req, "503 Service Unavailable");
        return httpd_resp_sendstr(req, "{\"error\":\"the install queue is full\",\"code\":\"install_queue_full\"}");
    }
    if (e != ESP_OK) {
        httpd_resp_set_status(req, "500 Internal Server Error");
        char b[144];                      /* the coded answer at the longest esp_err name */
        snprintf(b, sizeof b, "{\"error\":\"job refused: %s\",\"code\":\"job_refused\","
                 "\"vars\":{\"err\":\"%s\"}}", esp_err_to_name(e), esp_err_to_name(e));
        return httpd_resp_sendstr(req, b);
    }
    /* i6-1: the answer is s_ans_door's — rendered pure, so the host test can
     * re-render the same struct and see the same bytes. */
    const int n = orb_app_answer_reply(&s_ans_door, stem, s_ans_status, sizeof s_ans_status,
                                       s_ans_body, sizeof s_ans_body);
    if (n < 0) {
        httpd_resp_set_status(req, "500 Internal Server Error");
        return httpd_resp_sendstr(req, "{\"error\":\"the install answer does not fit\",\"code\":\"install_answer_too_large\"}");
    }
    httpd_resp_set_status(req, s_ans_status);
    return httpd_resp_sendstr(req, s_ans_body);
}

/* ---- P4a's owner doors: /api/v1/apps/uninstall and /apps/clear ---------------
 * There is no enable door: an app is installed or it is not (§43.3).
 * Both are synchronous — the opposite of the install POST, and for the same
 * reason inverted: install is a multi-second card copy that must not sit on
 * this task, while these touch a few NVS keys or one 4 KB header sector, so the
 * handler can answer with the TRUTH of the attempt instead of a 202 the page
 * has to reload to discover. The id is the app's SLUG (the identity the
 * reader validated as FATFS-safe), never a path; orb_app_uninstall
 * re-validate it and own every refusal sentence the body echoes. The slugs
 * and the reason texts here are device-authored (no quotes, no backslashes),
 * so the bodies need no json_put — same rule h_apps_install cites. */
static const char *door_http_status(esp_err_t e)
{
    switch (e) {
        case ESP_ERR_NOT_FOUND:       return "404 Not Found";
        case ESP_ERR_INVALID_ARG:     return "400 Bad Request";
        case ESP_ERR_NOT_SUPPORTED:   return "400 Bad Request";
        case ESP_ERR_INVALID_STATE:   return "409 Conflict";
        case ESP_ERR_INVALID_SIZE:    return "400 Bad Request"; /* v1.1.18's rm: a tree over ORB_SD_FM_RM_MAX is a too-big request, not a server fault */
        default:                      return "500 Internal Server Error";
    }
}

/* POST /api/v1/apps/face?id=<slug> — the glass door. An install puts a row in the
 * carousel; it does not put it on the glass. Until now the resume record that
 * names the face a boot returns to had exactly one network writer: the theme
 * store's own job (orb_theme.c's bundle_job), and the hub's seed skips that store
 * whenever the card already carries themes — the owner-shelf rule. A board that
 * took the skip finished provisioning installed, card-backed and themed while
 * still showing the menu: verified green, and half set up (bench, owner,
 * 2026-10-29). This door is the missing primitive — park the glass on a row the
 * dial already runs, and reboot onto it, without touching the shelf.
 *
 * The gate is the two bits the Apps face gates its own buttons on: a row must be
 * un-faulted and walkable. An already-parked row
 * answers without arming a boot nobody needed. */
static esp_err_t h_app_face(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    char id[ORB_APP_SLUG_MAX + 1] = "";
    if (!q_param(req, "id", id, sizeof id)) {
        httpd_resp_set_status(req, "400 Bad Request");
        return httpd_resp_sendstr(req, "{\"error\":\"id is missing\"}");
    }
    const orb_app_t *a = orb_app_find_slug(id);
    if (!a) {
        httpd_resp_set_status(req, "404 Not Found");
        return httpd_resp_sendstr(req,
            "{\"error\":\"no app by that name is installed on this dial\"}");
    }
    /* A faulted row cannot wear the glass: its activate would refuse the boot's resume
     * and the dial would fall back home, spending a reboot to prove the point. The clear
     * door (apps/clear) is the step that belongs before this one. */
    if (a->failed) {
        httpd_resp_set_status(req, "409 Conflict");
        return httpd_resp_sendstr(req,
            "{\"error\":\"the row carries a fault — clear it before parking the glass on it\"}");
    }
    if (!a->iface) {
        httpd_resp_set_status(req, "409 Conflict");
        return httpd_resp_sendstr(req,
            "{\"error\":\"no firmware module implements this app's behaviour — it cannot be shown\"}");
    }
    if (a == orb_app_current() || a->active) {
        char ok[96];
        snprintf(ok, sizeof ok, "{\"state\":\"parked\",\"slug\":\"%s\"}", id);
        return httpd_resp_sendstr(req, ok);
    }
    input_router_remember_slug(a->slug);
    /* Armed before the body leaves, exactly as h_reboot does it: the 750 ms is the
     * response's own flush window, and a failure to arm is the one case the caller
     * must hear about — the record is written, so the face lands on the NEXT boot,
     * which is a different promise than the one this request made. */
    const esp_err_t e = orb_jobs_reboot_soon("apps: the face");
    if (e != ESP_OK) {
        httpd_resp_set_status(req, "500 Internal Server Error");
        return httpd_resp_sendstr(req,
            "{\"error\":\"the face is stored but no reboot could be armed\"}");
    }
    char b[96];
    snprintf(b, sizeof b, "{\"state\":\"rebooting\",\"slug\":\"%s\"}", id);
    return httpd_resp_sendstr(req, b);
}
/* POST /api/v1/apps/clear?id=<slug> — the fault-record door, the third owner
 * door (P4a's set). A built-in app that failed twice at boot reads
 * installed=false, and the only other way back was RESET ALL — which
 * wipes the owner's WiFi with it. This clears just the fault record; a reboot
 * rebuilds the app into the carousel. Card rows are accepted too, so an owner
 * can clear a failed card app without uninstalling it. */
static esp_err_t h_app_clear(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    char id[ORB_APP_SLUG_MAX + 1] = "";
    if (!q_param(req, "id", id, sizeof id)) {
        httpd_resp_set_status(req, "400 Bad Request");
        return httpd_resp_sendstr(req, "{\"error\":\"id is missing\",\"code\":\"id_missing\"}");
    }
    char why[144] = "";
    const esp_err_t e = orb_app_clear_faults(id, why, sizeof why);
    if (e != ESP_OK) {
        httpd_resp_set_status(req, door_http_status(e));
        char b[208];
        err_why_json(b, sizeof b, why);
        return httpd_resp_sendstr(req, b);
    }
    char b[224];
    snprintf(b, sizeof b, "{\"state\":\"cleared\",\"slug\":\"%s\",\"reboot\":true}", id);
    return httpd_resp_sendstr(req, b);
}

/* POST /api/v1/apps/cfg?id=<slug>&key=<setting>&value=<v> — write one of an
 * app's DECLARED settings, the way the app itself would: through the service
 * table's cfg entries, so the manifest's type, its min..max and the per-app
 * quota all apply, and the owner's config revocation still holds. The hub's
 * app editor is the caller (the flight tracker's home position is the first
 * setting nobody can type on a knob); the app notices through its row's cfg
 * generation (orb_svc_cfg_gen) and re-reads. */
static esp_err_t h_app_cfg(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    char id[ORB_APP_SLUG_MAX + 1] = "", key[16] = "", val[ORB_APP_CRED_MAX + 1] = "";
    if (!q_param(req, "id", id, sizeof id) || !q_param(req, "key", key, sizeof key)) {
        httpd_resp_set_status(req, "400 Bad Request");
        return httpd_resp_sendstr(req, "{\"error\":\"id and key are required\",\"code\":\"id_and_key_required\"}");
    }
    (void)q_param(req, "value", val, sizeof val);          /* absent = "" (a STRING clear) */
    orb_app_t *a = (orb_app_t *)orb_app_find_slug(id);
    if (!a) {
        httpd_resp_set_status(req, "404 Not Found");
        return httpd_resp_sendstr(req, "{\"error\":\"no such app\",\"code\":\"app_unknown\"}");
    }
    const orb_setting_desc_t *d = NULL;
    for (int i = 0; i < a->n_settings && !d; i++)
        if (!strcmp(a->settings[i].id, key)) d = &a->settings[i];
    if (!d) {
        httpd_resp_set_status(req, "404 Not Found");
        return httpd_resp_sendstr(req, "{\"error\":\"the app declares no such setting\",\"code\":\"no_such_setting\"}");
    }
    if (d->type == ORB_SET_SECRET) {
        /* §43: the value goes to the credential store, never the app's settings. It may
         * arrive as a JSON body {"value":"...","header":"..."} (keeps it out of URLs)
         * or as the query's value/header. An empty value clears it. */
        char hdr[ORB_APP_CRED_HDR_MAX + 1] = "";
        (void)q_param(req, "header", hdr, sizeof hdr);
        static char body[ORB_APP_CRED_MAX + ORB_APP_CRED_HDR_MAX + 64];
        const int clen = (int)req->content_len;
        if (clen > (int)sizeof body - 1) {
            httpd_resp_set_status(req, "413 Payload Too Large");
            return httpd_resp_sendstr(req, "{\"error\":\"body too large\",\"code\":\"body_too_large\"}");
        }
        int got = 0;
        while (got < clen) {
            /* K2's commit audit: a body that stops arriving is a body whose declared hash can
             * never be checked, and what lands here goes into the credential store. This used to
             * break with a short buffer and parse the prefix; the other fourteen readers refuse,
             * and a SETTINGS caller's signed digest is what says whether to write anything. */
            const int r = httpd_req_recv(req, body + got, (size_t)(clen - got));
            if (r <= 0) {
                memset(body, 0, sizeof body);
                httpd_resp_set_status(req, "400 Bad Request");
                return httpd_resp_sendstr(req, "{\"error\":\"body read failed\",\"code\":\"body_read_failed\"}");
            }
            got += r;
        }
        body[got] = 0;
        if (got > 0) {
            if (strchr(body, '\\')) {
                memset(body, 0, sizeof body);
                httpd_resp_set_status(req, "400 Bad Request");
                return httpd_resp_sendstr(req, "{\"error\":\"no escapes\",\"code\":\"no_escapes\"}");
            }
            if (!json_str(body, (size_t)got, "value", val, sizeof val)) val[0] = 0;
            if (json_find(body, (size_t)got, "header")) (void)json_str(body, (size_t)got, "header", hdr, sizeof hdr);
            memset(body, 0, sizeof body);
        }
        const char *why = orb_app_cred_set(a, key, val, hdr[0] ? hdr : NULL);
        memset(val, 0, sizeof val);
        if (why) {
            httpd_resp_set_status(req, "400 Bad Request");
            char b[160];
            err_why_json(b, sizeof b, why);
            return httpd_resp_sendstr(req, b);
        }
        char b[96];
        snprintf(b, sizeof b, "{\"state\":\"set\",\"slug\":\"%s\",\"key\":\"%s\"}", id, key);
        return httpd_resp_sendstr(req, b);
    }
    if (strlen(val) >= 40) {                                /* a STRING's own width */
        httpd_resp_set_status(req, "400 Bad Request");
        return httpd_resp_sendstr(req, "{\"error\":\"value too long\",\"code\":\"value_too_long\"}");
    }
    const orb_svc_t *svc = orb_svc_table();
    esp_err_t e;
    if (d->type == ORB_SET_STRING) {
        e = svc->cfg_set_str(a, key, val);
    } else {
        char *end;
        const long v = strtol(val, &end, 10);
        e = (end == val || *end) ? ESP_ERR_INVALID_ARG : svc->cfg_set(a, key, (int32_t)v);
    }
    if (e != ESP_OK) {
        httpd_resp_set_status(req, door_http_status(e));
        char b[192];                      /* a 15-byte key and the longest esp_err name, coded */
        snprintf(b, sizeof b, "{\"error\":\"%s refused: %s\",\"code\":\"setting_refused\","
                 "\"vars\":{\"key\":\"%s\",\"err\":\"%s\"}}",
                 key, esp_err_to_name(e), key, esp_err_to_name(e));
        return httpd_resp_sendstr(req, b);
    }
    char b[96];
    snprintf(b, sizeof b, "{\"state\":\"set\",\"slug\":\"%s\",\"key\":\"%s\"}", id, key);
    return httpd_resp_sendstr(req, b);
}

/* GET /api/v1/apps/cfg?id=<slug>&key=<setting> — one declared setting's value, for
 * the hub's app options page. A secret (§43) answers whether it is set, the header it
 * travels in, its last four characters and the one host it may go to — never itself. */
/* GET/POST /api/v1/carousel — §59: the apps in the carousel's order, and the rotation.
 *
 * GET  {"apps":[{"slug","title","rotate"}...],"rotate":{"on","every_s"}}, the installed
 *      apps in the order the knob walks them, each saying whether it takes part.
 * POST a form body, any of: order=<slug,slug,...> (the new order), rotate=0|1,
 *      every_s=<10..86400>, apps=<slug,...> (the apps that take part). Slugs are
 *      [a-z0-9_], so the body needs no escaping. Answers the GET body. */
static esp_err_t carousel_send(httpd_req_t *req)
{
    orb_rotation_t r;
    orb_rotation_get(&r);
    httpd_resp_send_chunk(req, "{\"apps\":[", HTTPD_RESP_USE_STRLEN);
    bool first = true;
    for (size_t i = 0; i < orb_app_count(); i++) {
        const orb_app_t *a = orb_app_at(i);
        if (!a || a->kind != ORB_APP_KIND_APP) continue;
        char b[224], e_slug[2 * ORB_APP_SLUG_MAX], e_title[2 * 40];
        json_put(e_slug, sizeof e_slug, a->slug);
        json_put(e_title, sizeof e_title, a->title ? a->title : a->slug);
        snprintf(b, sizeof b, "%s{\"slug\":\"%s\",\"title\":\"%s\",\"rotate\":%s}", first ? "" : ",",
                 e_slug, e_title, orb_rotation_takes_part(a->slug) ? "true" : "false");
        httpd_resp_send_chunk(req, b, HTTPD_RESP_USE_STRLEN);
        first = false;
    }
    char t[96 + 2 * ORB_ROTATION_SLUG], e_idle[2 * ORB_ROTATION_SLUG];
    json_put(e_idle, sizeof e_idle, r.idle);                 /* §68: the idle app, "" = none */
    snprintf(t, sizeof t, "],\"rotate\":{\"on\":%s,\"every_s\":%lu},\"idle\":\"%s\"}",
             r.on ? "true" : "false", (unsigned long)r.every_s, e_idle);
    httpd_resp_send_chunk(req, t, HTTPD_RESP_USE_STRLEN);
    return httpd_resp_send_chunk(req, NULL, 0);
}

static esp_err_t h_carousel_get(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    return carousel_send(req);
}

static esp_err_t h_carousel_post(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    /* PSRAM statics, not the httpd task's stack (stack_budget.py, 2 KB a frame): the server runs
     * every handler on its one task, one request at a time, so one set serves them all. */
    EXT_RAM_BSS_ATTR static char body[640];
    EXT_RAM_BSS_ATTR static char v[ORB_ROTATION_MAX * ORB_ROTATION_SLUG];
    EXT_RAM_BSS_ATTR static char apps[ORB_ROTATION_MAX * ORB_ROTATION_SLUG];
    if (req->content_len >= sizeof body) {
        httpd_resp_set_status(req, "413 Payload Too Large");
        return httpd_resp_sendstr(req, "{\"error\":\"the form is too long\",\"code\":\"form_too_long\"}");
    }
    int got = 0;
    while (got < (int)req->content_len) {
        const int r = httpd_req_recv(req, body + got, req->content_len - got);
        if (r <= 0) { httpd_resp_set_status(req, "400 Bad Request");
                      return httpd_resp_sendstr(req, "{\"error\":\"the form did not arrive\",\"code\":\"form_missing\"}"); }
        got += r;
    }
    body[got] = '\0';
    const char *why = NULL;
    if (httpd_query_key_value(body, "order", v, sizeof v) == ESP_OK)
        why = orb_rotation_set_order(v);
    orb_rotation_t r;
    orb_rotation_get(&r);
    bool touched = false, on = r.on;
    uint32_t every = r.every_s;
    /* "apps=" with nothing after it is a real answer: no app takes part. */
    const bool have_apps = strncmp(body, "apps=", 5) == 0 || strstr(body, "&apps=") != NULL;
    if (have_apps && httpd_query_key_value(body, "apps", apps, sizeof apps) != ESP_OK) apps[0] = '\0';
    if (httpd_query_key_value(body, "rotate", v, sizeof v) == ESP_OK) { on = v[0] == '1'; touched = true; }
    if (httpd_query_key_value(body, "every_s", v, sizeof v) == ESP_OK) { every = (uint32_t)strtoul(v, NULL, 10); touched = true; }
    if (!why && (touched || have_apps)) why = orb_rotation_set(on, every, have_apps ? apps : NULL);
    /* §68: idle=<slug> names the idle app (it turns the rotation off), idle= clears it. A slug
     * must be an installed app: the setting never names one that is not there. */
    const bool have_idle = strncmp(body, "idle=", 5) == 0 || strstr(body, "&idle=") != NULL;
    if (!why && have_idle) {
        if (httpd_query_key_value(body, "idle", v, sizeof v) != ESP_OK) v[0] = '\0';
        const orb_app_t *ia = v[0] ? orb_app_find_slug(v) : NULL;
        if (v[0] && (!ia || !ia->installed || ia->kind != ORB_APP_KIND_APP))
            why = "the idle app is not an installed app";
        else
            orb_rotation_set_idle(v);
    }
    if (why) {
        char b[160], e[120];
        json_put(e, sizeof e, why);
        err_why_json(b, sizeof b, e);
        httpd_resp_set_status(req, "400 Bad Request");
        return httpd_resp_sendstr(req, b);
    }
    return carousel_send(req);
}

/* GET /api/v1/apps/settings?id=<slug> — an app's settings as the hub draws them
 * (app-platform-plan §57): its schema region verbatim (each setting's type, label,
 * help, how it shows, its range, choices, unit) and every value now. A secret answers
 * whether it is set and its last four characters, never itself. Writes stay
 * POST /api/v1/apps/cfg. */
static esp_err_t h_app_settings(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    char id[ORB_APP_SLUG_MAX + 1] = "";
    if (!q_param(req, "id", id, sizeof id)) {
        httpd_resp_set_status(req, "400 Bad Request");
        return httpd_resp_sendstr(req, "{\"error\":\"id is required\",\"code\":\"id_required\"}");
    }
    const orb_app_t *a = orb_app_find_slug(id);
    if (!a || !a->installed) {
        httpd_resp_set_status(req, "404 Not Found");
        return httpd_resp_sendstr(req, "{\"error\":\"no such app\",\"code\":\"app_unknown\"}");
    }
    char b[256], e_slug[2 * ORB_APP_SLUG_MAX], e_title[2 * 40];
    json_put(e_slug, sizeof e_slug, a->slug);
    json_put(e_title, sizeof e_title, a->title ? a->title : "");
    /* gal5-design §3.7: an app whose card region holds page/index.html gets a page key the
     * settings page draws an Open button from. orb_page_has answers 1, 0 or -1 (the card
     * cannot say); only 1 adds the key, and the path is the entry URL — the 302 to the
     * tokened directory is the page server's, not this route's. Worst case the line below
     * carries is fixed(43) + slug(47) + title(80) + page(65) + dist(12) = 247, inside b. */
    char pg[ORB_APP_SLUG_MAX * 2 + 24] = "";
    if (orb_page_has(a->slug) == 1)
        snprintf(pg, sizeof pg, ",\"page\":\"/apps/%s/\"", e_slug);
    orb_units_t u;
    orb_units_get(&u);
    snprintf(b, sizeof b, "{\"slug\":\"%s\",\"title\":\"%s\"%s,\"dist\":\"%s\",\"settings\":", e_slug,
             e_title, pg, orb_units_key(ORB_UNITS_DIST, u.dist));
    httpd_resp_send_chunk(req, b, HTTPD_RESP_USE_STRLEN);
    if (a->schema && a->schema_len) httpd_resp_send_chunk(req, a->schema, (ssize_t)a->schema_len);
    else httpd_resp_send_chunk(req, "[]", 2);
    httpd_resp_send_chunk(req, ",\"values\":{", HTTPD_RESP_USE_STRLEN);
    const orb_svc_t *svc = orb_svc_table();
    for (int i = 0; i < a->n_settings; i++) {
        const orb_setting_desc_t *d = &a->settings[i];
        const char *sep = i ? "," : "";
        if (d->type == ORB_SET_SECRET) {
            char hdr[ORB_APP_CRED_HDR_MAX + 1] = "", tail[5] = "";
            const bool set = orb_app_cred_info(a, d->id, hdr, sizeof hdr, tail);
            snprintf(b, sizeof b, "%s\"%s\":{\"set\":%s,\"tail\":\"%s\",\"host\":\"%s\",\"header\":\"%s\"}",
                     sep, d->id, set ? "true" : "false", set ? tail : "", d->def_str, set ? hdr : "");
        } else if (d->type == ORB_SET_STRING) {
            char v[40] = "", ev[80];
            if (svc->cfg_get_str((orb_app_t *)a, d->id, v, sizeof v) != ESP_OK)
                snprintf(v, sizeof v, "%s", d->def_str);
            json_put(ev, sizeof ev, v);
            snprintf(b, sizeof b, "%s\"%s\":\"%s\"", sep, d->id, ev);
        } else {
            int32_t v = d->def;
            (void)svc->cfg_get((orb_app_t *)a, d->id, &v);
            snprintf(b, sizeof b, "%s\"%s\":%ld", sep, d->id, (long)v);
        }
        httpd_resp_send_chunk(req, b, HTTPD_RESP_USE_STRLEN);
    }
    httpd_resp_send_chunk(req, "}}", 2);
    return httpd_resp_send_chunk(req, NULL, 0);
}

static esp_err_t h_app_cfg_get(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    char id[ORB_APP_SLUG_MAX + 1] = "", key[16] = "";
    if (!q_param(req, "id", id, sizeof id) || !q_param(req, "key", key, sizeof key)) {
        httpd_resp_set_status(req, "400 Bad Request");
        return httpd_resp_sendstr(req, "{\"error\":\"id and key are required\",\"code\":\"id_and_key_required\"}");
    }
    const orb_app_t *a = orb_app_find_slug(id);
    const orb_setting_desc_t *d = NULL;
    for (int i = 0; a && i < a->n_settings && !d; i++)
        if (!strcmp(a->settings[i].id, key)) d = &a->settings[i];
    if (!d) {
        httpd_resp_set_status(req, "404 Not Found");
        return httpd_resp_sendstr(req, "{\"error\":\"no such app or setting\",\"code\":\"no_such_app_or_setting\"}");
    }
    char b[224];
    if (d->type == ORB_SET_SECRET) {
        char hdr[ORB_APP_CRED_HDR_MAX + 1], tail[5];
        const bool set = orb_app_cred_info(a, key, hdr, sizeof hdr, tail);
        snprintf(b, sizeof b, "{\"slug\":\"%s\",\"key\":\"%s\",\"type\":\"secret\",\"host\":\"%s\","
                 "\"set\":%s,\"header\":\"%s\",\"tail\":\"%s\"}", id, key, d->def_str,
                 set ? "true" : "false", hdr, set ? tail : "");
    } else if (d->type == ORB_SET_STRING) {
        char v[40] = "";
        (void)orb_svc_table()->cfg_get_str((orb_app_t *)a, key, v, sizeof v);
        snprintf(b, sizeof b, "{\"slug\":\"%s\",\"key\":\"%s\",\"type\":\"string\",\"value\":\"%s\"}",
                 id, key, v);
    } else {
        int32_t v = d->def;
        (void)orb_svc_table()->cfg_get((orb_app_t *)a, key, &v);
        snprintf(b, sizeof b, "{\"slug\":\"%s\",\"key\":\"%s\",\"value\":%ld}", id, key, (long)v);
    }
    return httpd_resp_sendstr(req, b);
}

/* POST /api/v1/apps/uninstall?id=<slug> — the B4 door (P4a). Erases the slot
 * header (D9: no header, no app — no reboot, the card file untouched), forgets
 * every owner word the row owned, and frees the table entry that keeps the
 * slot's place in the quota. The page confirms first. Since D38 the door no
 * longer refuses an app that is on the glass: it homes the dial first and
 * carries on once the switch has landed (orb_app_uninstall owns the wait). */
static esp_err_t h_app_uninstall(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    char id[ORB_APP_SLUG_MAX + 1] = "";
    if (!q_param(req, "id", id, sizeof id)) {
        httpd_resp_set_status(req, "400 Bad Request");
        return httpd_resp_sendstr(req, "{\"error\":\"id is missing\",\"code\":\"id_missing\"}");
    }
    char why[144] = "";
    const esp_err_t e = orb_app_uninstall(id, why, sizeof why);
    if (e != ESP_OK) {
        httpd_resp_set_status(req, door_http_status(e));
        char b[208];
        err_why_json(b, sizeof b, why);
        return httpd_resp_sendstr(req, b);
    }
    char b[192];
    snprintf(b, sizeof b, "{\"state\":\"uninstalled\",\"slug\":\"%s\"}", id);
    return httpd_resp_sendstr(req, b);
}

/* ---- v1.1.18's file manager doors: /api/v1/sd/ls, /mkdir, /rm, /write ---------
 * The owner's own view of the card, path-based, over everything the theme and
 * app doors understood one artifact at a time. orb_sd.c holds every rule (path
 * shape, dot entries, the card lock); these four
 * handlers translate query to call and esp_err to HTTP, adding nothing of their
 * own. They are deliberately NOT folded into the theme doors: /themes and /apps
 * answer "what may the dial run or wear"; /sd/ls answers "what is on my card",
 * and a merge would put browser paths where the stores take validated ids.
 */
static esp_err_t h_sd_ls(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");

    char rel[ORB_SD_FM_PATH_MAX + 8] = "";
    q_param_path(req, "path", rel, sizeof rel);      /* absent = the root */
    char abs[ORB_SD_FM_PATH_MAX + 32];
    if (!orb_sd_fm_path(abs, sizeof abs, rel)) {
        httpd_resp_set_status(req, "400 Bad Request");
        return httpd_resp_sendstr(req, "{\"error\":\"bad path\",\"code\":\"bad_path\"}");
    }

    /* The entry block is PSRAM static, on h_apps_list's argument: the httpd
     * task's 8 kB stack is spoken for, and 128 entries weigh 9 kB. */
    static orb_sd_fm_ent_t *ents;
    if (!ents)
        ents = heap_caps_malloc(ORB_SD_FM_LIST_MAX * sizeof *ents,
                                MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (!ents) {
        httpd_resp_set_status(req, "503 Service Unavailable");
        return httpd_resp_sendstr(req, "{\"error\":\"out of memory\",\"code\":\"out_of_memory\"}");
    }
    int n = 0;
    bool trunc = false;
    const esp_err_t e = orb_sd_fm_list(rel, ents, ORB_SD_FM_LIST_MAX, &n, &trunc);
    if (e != ESP_OK) {
        httpd_resp_set_status(req, e == ORB_SD_FM_NO_CARD ? "503 Service Unavailable"
                                      : e == ESP_ERR_NOT_FOUND ? "404 Not Found"
                                      : e == ESP_ERR_INVALID_STATE ? "409 Conflict"
                                      : "500 Internal Server Error");
        return httpd_resp_sendstr(req, e == ORB_SD_FM_NO_CARD
            ? "{\"error\":\"no card\",\"code\":\"no_card\"}"
            : e == ESP_ERR_INVALID_STATE ? "{\"error\":\"the card is with the host\",\"code\":\"card_with_host\"}"
            : e == ESP_ERR_NOT_FOUND ? "{\"error\":\"no such directory\",\"code\":\"no_such_directory\"}"
            : "{\"error\":\"the card refused the read\",\"code\":\"card_refused_read\"}");
    }

    /* One array, dirs and files together — the manager sorts, the device
     * streams. Every leg is httpd_resp_send_chunk and the stream closes on its
     * own terminator: httpd_resp_sendstr is the FINAL send, and using it for a
     * middle leg ends the response there. v1.1.18 shipped exactly that and
     * every listing died at 9 bytes under an already-flown 200 header — the
     * live drill caught what orbfake cannot (the fake writes whole bodies, so
     * no proxy test can see the legs). */
    httpd_resp_set_status(req, "200 OK");        /* headers fly with the first chunk */
    /* ONE head leg, and it must be one: an empty rel (the root, the usual
     * first open) escaped to "", and a zero-length send_chunk IS the stream
     * terminator — splitting the header into three legs made the root listing
     * end after {"path":" even with the quoting fixed. The bound is arithmetic:
     * 21 fixed + 2*127 escaped, the same worst case json_put writes. */
    esp_err_t out;
    {
        char esc[ORB_SD_FM_PATH_MAX * 2 + 8], head[ORB_SD_FM_PATH_MAX * 2 + 32];
        json_put(esc, sizeof esc, rel);
        const int hn = snprintf(head, sizeof head, "{\"path\":\"%s\",\"entries\":[", esc);
        out = httpd_resp_send_chunk(req, head, (size_t)(hn > 0 ? hn : 0));
        if (out == ESP_OK && hn <= 0)
            out = ESP_FAIL;                      /* an unspellable head is a 500 */
    }
    for (int i = 0; i < n && out == ESP_OK; i++) {
        char esc[160], row[224];
        json_put(esc, sizeof esc, ents[i].name);
        const int rn = snprintf(row, sizeof row,
            "%s{\"name\":\"%s\",\"size\":%" PRIu32 ",\"dir\":%s}",
            i ? "," : "", esc, ents[i].size, ents[i].dir ? "true" : "false");
        if (rn > 0 && rn < (int)sizeof row)
            out = httpd_resp_send_chunk(req, row, (size_t)rn);
    }
    if (out == ESP_OK)
        out = httpd_resp_send_chunk(req, trunc ? "],\"truncated\":true}" : "],\"truncated\":false}",
                                    HTTPD_RESP_USE_STRLEN);
    if (out == ESP_OK) out = httpd_resp_send_chunk(req, NULL, 0);   /* the terminator */
    return out;
}

/* Shared by the mkdir and rm doors: the ?path= every mutation takes, or a 400
 * already sent. Returns NULL when the caller must stop. */
static const char *fm_query_path(httpd_req_t *req, char *buf, size_t bufsz)
{
    buf[0] = '\0';
    if (!q_param_path(req, "path", buf, bufsz) || buf[0] == '\0') {
        httpd_resp_set_status(req, "400 Bad Request");
        httpd_resp_sendstr(req, "{\"error\":\"path is missing\",\"code\":\"path_missing\"}");
        return NULL;
    }
    return buf;
}

/* POST /api/v1/sd/mkdir?path=REL — creates the directory and any missing
 * parents: the manager's "new folder" is a whole intention, and a half-built
 * tree is not an option it should have. */
static esp_err_t h_sd_mkdir(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    char rel[ORB_SD_FM_PATH_MAX + 8];
    if (!fm_query_path(req, rel, sizeof rel)) return ESP_OK;
    const esp_err_t e = orb_sd_fm_mkdir(rel);
    if (e != ESP_OK) {
        httpd_resp_set_status(req, e == ORB_SD_FM_NO_CARD ? "503 Service Unavailable"
                                                          : door_http_status(e));
        return httpd_resp_sendstr(req,
            e == ORB_SD_FM_NO_CARD ? "{\"error\":\"no card\",\"code\":\"no_card\"}"
          : e == ESP_ERR_INVALID_ARG ? "{\"error\":\"bad path\",\"code\":\"bad_path\"}"
          : e == ESP_ERR_INVALID_STATE ? "{\"error\":\"a file is in the way\",\"code\":\"file_in_the_way\"}"
          : "{\"error\":\"the card refused the mkdir\",\"code\":\"card_refused_mkdir\"}");
    }
    char esc[ORB_SD_FM_PATH_MAX * 2 + 8];
    json_put(esc, sizeof esc, rel);
    char b[sizeof esc + 40];
    const int bn = snprintf(b, sizeof b, "{\"state\":\"created\",\"path\":\"%s\"}", esc);
    return httpd_resp_sendstr(req, bn > 0 ? b : "{\"error\":\"bad path\",\"code\":\"bad_path\"}");
}

/* POST /api/v1/sd/rm?path=REL[&recursive=1] — one file, or one tree with the
 * word. A non-empty directory refuses without it, and the 409 sentence says so:
 * that asymmetry is the reason the UI asks twice before it sends this. */
static esp_err_t h_sd_rm(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    char rel[ORB_SD_FM_PATH_MAX + 8], r[4] = "";
    if (!fm_query_path(req, rel, sizeof rel)) return ESP_OK;
    const bool rec = q_param(req, "recursive", r, sizeof r) && strcmp(r, "1") == 0;
    int removed = 0;
    const esp_err_t e = orb_sd_fm_rm(rel, rec, &removed);
    if (e != ESP_OK) {
        httpd_resp_set_status(req, e == ORB_SD_FM_NO_CARD ? "503 Service Unavailable"
                                                          : door_http_status(e));
        return httpd_resp_sendstr(req,
            e == ORB_SD_FM_NO_CARD ? "{\"error\":\"no card\",\"code\":\"no_card\"}"
          : e == ESP_ERR_INVALID_ARG ? "{\"error\":\"bad path\",\"code\":\"bad_path\"}"
          : e == ESP_ERR_INVALID_SIZE ? "{\"error\":\"that tree is bigger than one rm may take\",\"code\":\"tree_too_big\"}"
          : e == ESP_ERR_INVALID_STATE ? "{\"error\":\"not empty — pass recursive to take the contents too\",\"code\":\"not_empty\"}"
          : "{\"error\":\"the card refused the delete\",\"code\":\"card_refused_delete\"}");
    }
    char esc[ORB_SD_FM_PATH_MAX * 2 + 8];
    json_put(esc, sizeof esc, rel);
    char b[sizeof esc + 64];
    const int bn = snprintf(b, sizeof b,
                            "{\"state\":\"deleted\",\"path\":\"%s\",\"removed\":%d}", esc, removed);
    return httpd_resp_sendstr(req, bn > 0 ? b : "{\"error\":\"bad path\",\"code\":\"bad_path\"}");
}

/* POST /api/v1/images/delete?id=<slug> — §71 ruling 6: an uninstalled photo app's photos stay
 * on the card, and this is the owner's door to take them too. Only an app that is NOT installed:
 * an installed app's photos are its own page's (its delete and delete-all routes). The folder is
 * built from the id by orb_photo_tree_dir alone, inside orb_photo_tree_delete and only after the
 * slug rule passed here — that is the boundary; the id is never echoed when it fails. The walk
 * takes and gives back the card lock between entries, so like the chunked writer it declares
 * itself (orb_sd_write_begin) and the USB hand-over waits for it. */
static void images_lock(void) { orb_sd_lock(); }
static void images_unlock(void) { orb_sd_unlock(); }

static esp_err_t h_images_delete(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    char id[ORB_APP_SLUG_MAX + 1] = "";
    if (!q_param(req, "id", id, sizeof id)) {
        httpd_resp_set_status(req, "400 Bad Request");
        return httpd_resp_sendstr(req, "{\"error\":\"id is missing\",\"code\":\"id_missing\"}");
    }
    if (!orb_page_slug_ok(id)) {
        httpd_resp_set_status(req, "400 Bad Request");
        return httpd_resp_sendstr(req, "{\"error\":\"bad id\",\"code\":\"bad_id\"}");
    }
    if (orb_app_find_slug(id) != NULL) {
        httpd_resp_set_status(req, "409 Conflict");
        return httpd_resp_sendstr(req, "{\"error\":\"the app is installed: uninstall it first\",\"code\":\"app_installed\"}");
    }
    if (orb_sd_ensure_mounted() != ESP_OK || !orb_sd_write_begin()) {
        httpd_resp_set_status(req, "503 Service Unavailable");
        return httpd_resp_sendstr(req, "{\"error\":\"no card\",\"code\":\"no_card\"}");
    }
    orb_photo_forget(id);                       /* harmless when it is not the owner */
    static const orb_photo_tree_lock_t lk = { images_lock, images_unlock };
    uint32_t removed = 0, kept = 0;
    const int r = orb_photo_tree_delete("", id, &lk, &removed, &kept);
    if (removed > 0) orb_sd_note_write();
    orb_sd_write_end();
    char b[160];
    if (r == 0) {
        snprintf(b, sizeof b, "{\"state\":\"deleted\",\"slug\":\"%s\",\"removed\":%" PRIu32 "}",
                 id, removed);
        return httpd_resp_sendstr(req, b);
    }
    if (r == 1) {
        snprintf(b, sizeof b, "{\"state\":\"partial\",\"slug\":\"%s\",\"removed\":%" PRIu32
                 ",\"kept\":%" PRIu32 "}", id, removed, kept);
        return httpd_resp_sendstr(req, b);
    }
    if (r == -2) {
        httpd_resp_set_status(req, "404 Not Found");
        return httpd_resp_sendstr(req, "{\"error\":\"no photos for that app\",\"code\":\"no_photos\"}");
    }
    httpd_resp_set_status(req, "500 Internal Server Error");
    return httpd_resp_sendstr(req, "{\"error\":\"the card refused the delete\",\"code\":\"card_refused_delete\"}");
}

/* POST /api/v1/sd/write?path=REL[&overwrite=1], body = the file's bytes.
 * The upload twin of h_app_upload, for a file the device has no idea what to
 * do with: no container is parsed, nothing is queued to flash, the bytes just
 * land on the card. Same shape for the same reasons — refuse a declared size
 * over the cap before reading a byte, map a failed recv to a deleted partial,
 * keep the receive buffer static. Anything above 128 MB belongs on the card
 * over USB, where the host owns the volume anyway. */
static esp_err_t h_sd_write(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    char rel[ORB_SD_FM_PATH_MAX + 8], ow[4] = "";
    if (!fm_query_path(req, rel, sizeof rel)) return ESP_OK;
    const bool over = q_param(req, "overwrite", ow, sizeof ow) && strcmp(ow, "1") == 0;

    const int clen = (int)req->content_len;
    if (clen <= 0 || clen > (int)ORB_SD_FM_WRITE_MAX) {
        httpd_resp_set_status(req, "413 Payload Too Large");
        char b[80];
        snprintf(b, sizeof b, "{\"error\":\"too large\",\"code\":\"file_too_large\",\"max\":%u}",
                 (unsigned)ORB_SD_FM_WRITE_MAX);
        return httpd_resp_sendstr(req, b);
    }

    void *w = NULL;
    esp_err_t e = orb_sd_fm_write_open(rel, over, (size_t)clen, &w);
    if (e != ESP_OK) {
        httpd_resp_set_status(req,
            e == ESP_ERR_NO_MEM ? "507 Insufficient Storage"
          : e == ESP_ERR_INVALID_STATE ? "409 Conflict"
          : e == ESP_ERR_NOT_FOUND ? "404 Not Found"
          : e == ESP_ERR_INVALID_SIZE ? "413 Payload Too Large"
          : "400 Bad Request");
        return httpd_resp_sendstr(req,
            e == ESP_ERR_NO_MEM ? "{\"error\":\"the card has no room for that\",\"code\":\"card_no_room\"}"
          : e == ESP_ERR_INVALID_STATE ? "{\"error\":\"it exists — pass overwrite to replace it\",\"code\":\"file_exists\"}"
          : e == ESP_ERR_NOT_FOUND ? "{\"error\":\"a parent directory is missing\",\"code\":\"no_parent_directory\"}"
          : e == ESP_ERR_INVALID_SIZE ? "{\"error\":\"too large\",\"code\":\"file_too_large\"}"
          : "{\"error\":\"bad path\",\"code\":\"bad_path\"}");
    }

    static char fm_rx[4096];                     /* h_app_upload's rx, one per door */
    int got = 0;
    while (got < clen) {
        const int room = clen - got;
        const int r = httpd_req_recv(req, fm_rx,
                                    (size_t)(room < (int)sizeof fm_rx ? room : (int)sizeof fm_rx));
        if (r <= 0) {
            orb_sd_fm_write_close(w, false);      /* no corpse behind, same rule */
            httpd_resp_set_status(req, "400 Bad Request");
            return httpd_resp_sendstr(req, "{\"error\":\"upload aborted by client\",\"code\":\"upload_aborted\"}");
        }
        const esp_err_t de = orb_sd_fm_write_data(w, fm_rx, (size_t)r);
        if (de != ESP_OK) {
            orb_sd_fm_write_close(w, false);
            httpd_resp_set_status(req, de == ESP_ERR_INVALID_SIZE ? "413 Payload Too Large"
                                          : de == ESP_ERR_NO_MEM ? "507 Insufficient Storage"
                                          : "500 Internal Server Error");
            return httpd_resp_sendstr(req, de == ESP_ERR_INVALID_SIZE
                ? "{\"error\":\"body outgrew the declared size\",\"code\":\"body_outgrew\"}"
                : de == ESP_ERR_NO_MEM ? "{\"error\":\"the card filled up\",\"code\":\"card_filled_up\"}"
                : "{\"error\":\"the card refused the write\",\"code\":\"card_refused_write\"}");
        }
        got += r;
    }
    e = orb_sd_fm_write_close(w, true);
    if (e != ESP_OK) {
        httpd_resp_set_status(req, "500 Internal Server Error");
        return httpd_resp_sendstr(req, "{\"error\":\"the card refused the closing flush\",\"code\":\"card_refused_flush\"}");
    }
    char esc[ORB_SD_FM_PATH_MAX * 2 + 8];
    json_put(esc, sizeof esc, rel);
    char b[sizeof esc + 64];
    const int bn = snprintf(b, sizeof b,
                            "{\"state\":\"written\",\"path\":\"%s\",\"bytes\":%d}", esc, got);
    return httpd_resp_sendstr(req, bn > 0 ? b : "{\"error\":\"bad path\",\"code\":\"bad_path\"}");
}



/* POST /api/v1/sd/app[?overwrite=1], body = the .orbapp bytes.
 * The apps twin of h_theme_upload, and the missing first step of the card ladder:
 * the owner's card socket is unreachable from the laptop that baked the file, and
 * the /apps install button can only act on a container already in /sd/apps. This
 * streams the bytes in so they CAN get there without a physical card read.
 *
 * Raw body, mandatory Content-Length, one upload at a time, and NO name from the
 * client — the file lands under <slug>.orbapp, the slug its OWN header carries,
 * decided in orb_app_upload_end() once the bytes arrive (h_theme_upload's rules,
 * inherited whole). The device cannot tell an .orbapp from a random blob until the
 * last byte is in and the reader's ladder plus the geometry CRC have run off the
 * card, so nothing is named, filed, or listed until that has passed; a half-upload
 * is cancelled to .part and never reaches a loadable name. ?overwrite=1 is the only
 * client decision, and only governs replacing a DIFFERENT app already filed under
 * the same slug. */
/* A copy to the card freezes the dial (owner, 2026-11-10): from v1.6.4 a copy ran under a
 * live dial, and the card now and then took a write error mid-copy and stopped answering until
 * the orb was power-cycled (it has no power switch: it sits on SPI, GPIO 1/2/3/41, on the bare
 * rail). Every copy before v1.6.4 parked the dial and none did. The ticks stop for the copy (no
 * frames go out but the arc's rows) and the dial comes back as it was; a dial something else had
 * stopped stays stopped. httpd task, one copy at a time (the doors' busy gates). */
static bool s_copy_froze;
static void copy_quiet_begin(void)
{
    orb_edge_arc_set(0);
    s_copy_froze = orb_sched_running();
    if (s_copy_froze) orb_sched_set_running(false);
}
static void copy_quiet_end(void)
{
    orb_edge_arc_set(-1);
    if (s_copy_froze) orb_sched_set_running(true);
    s_copy_froze = false;
}
/* O3: Studio Mode's download holds the bulk lane (orb_net_bulk_take), which is what keeps this
 * one-copy-at-a-time rule for it too. */
void orb_net_copy_quiet(bool on)
{
    if (on) copy_quiet_begin();
    else copy_quiet_end();
}

/* ---- Bench integration-9b F27: the bulk lane --------------------------------------------
 *
 * esp_http_server answers every session from ONE task, and an upload door used to read its whole
 * body inside its handler: the Pair seed's 3.5 MB Skeleton held that task for 27.8 s (the link
 * carries ~126 KB/s with this board's 2,880 B TCP window), so every other caller waited it out —
 * the bench's 2 s poller saw three 8 s timeouts and 5-11 s reads, and a connect that waited in the
 * backlog until its client gave up is the `httpd_accept_conn: error in accept (128)` line (128 is
 * lwIP's ENOTCONN: the peer had gone, not a socket table run out). Both doors now hand the body to
 * one worker task through httpd's async request (httpd_req_async_handler_begin): the handler does
 * its quick checks and opens the scratch on the httpd task, the worker reads the body in 16 KB
 * slices, files it and answers, and httpd goes back to select() for everyone else the moment the
 * handler returns. The doors also hold the card lock one slice at a time now (orb_theme.c and
 * orb_app_install.c), so a listing another caller asks for waits one ~16 KB card write (the blob
 * store measures ~65 ms for one), not the upload.
 *
 * Memory: the worker's 8 KB stack (the theme door's FatFs chain is sized for 8192, see
 * net_start_httpd) and its TCB are PSRAM's, made on the first upload and kept; the slice buffer is
 * one 16 KB PSRAM block shared by both doors, which retires the theme door's 4 KB internal static.
 * Nothing on the worker touches flash: the upload doors write and verify on the card only, and
 * the theme store they end in is queued to orb_jobs, so a PSRAM stack is safe here (the reason
 * orb_net's serial reader gives). The async copy itself is httpd's own heap ask, held for the
 * upload's length; with no worker or no copy, the body is read on the httpd task as before.
 *
 * One body at a time: bulk_claim() is taken before a door opens its scratch and given back only
 * after the worker has handed the socket back, so a theme and an app upload cannot interleave
 * (copy_quiet's frozen-dial state is one). A claim waits up to 2 s, because the seed sends its
 * app the moment its theme is answered and the worker gives the claim back a beat after it
 * answered; past that the door says an upload is in progress, as its own busy gate does. */
#define BULK_SLICE   (16u * 1024u)
#define BULK_STACK   8192
#define BULK_PRIO    3          /* under httpd (4): a status read preempts a slice */
#define BULK_WAIT_MS 2000

typedef esp_err_t (*bulk_body_fn)(httpd_req_t *req, const void *arg, bool *whole);

EXT_RAM_BSS_ATTR static struct {
    bulk_body_fn fn;
    uint8_t      arg[32];       /* the door's own arguments, copied: the handler's frame is gone */
} s_bulk;
EXT_RAM_BSS_ATTR static StaticSemaphore_t s_bulk_free_buf;
EXT_RAM_BSS_ATTR static SemaphoreHandle_t s_bulk_free;
EXT_RAM_BSS_ATTR static TaskHandle_t s_bulk_task;
EXT_RAM_BSS_ATTR static char *s_bulk_rx;

/* One slice of the body: reads until `cap` bytes or the `left` the declaration still owes,
 * whichever comes first, and never past it — the bytes after a body are the next request's. -1:
 * the client stopped, or its bytes stopped matching their signature (orb_gate_recv). */
static int bulk_recv_slice(httpd_req_t *req, char *rx, size_t cap, int left)
{
    const int want = left < (int)cap ? left : (int)cap;
    int fill = 0;
    while (fill < want) {
        const int r = httpd_req_recv(req, rx + fill, (size_t)(want - fill));
        if (r <= 0) return -1;
        fill += r;
    }
    return fill;
}

/* The lane is free, or becomes free within BULK_WAIT_MS. httpd task only (the doors). */
static bool bulk_claim(void)
{
    if (!s_bulk_free) {
        s_bulk_free = xSemaphoreCreateBinaryStatic(&s_bulk_free_buf);
        if (!s_bulk_free) return false;
        xSemaphoreGive(s_bulk_free);
    }
    if (xSemaphoreTake(s_bulk_free, pdMS_TO_TICKS(BULK_WAIT_MS)) != pdTRUE) return false;
    orb_reach_hold(ORB_REACH_BY_LAN);     /* SV 2a: one body on the card, and the wake's wait closed */
    return true;
}

static void bulk_release(void)
{
    orb_reach_release(ORB_REACH_BY_LAN);
    xSemaphoreGive(s_bulk_free);
}

/* O3: the same lane for Studio Mode's downloads (orb_net.h). */
bool orb_net_bulk_take(uint32_t wait_ms)
{
    if (!s_bulk_free) {
        s_bulk_free = xSemaphoreCreateBinaryStatic(&s_bulk_free_buf);
        if (!s_bulk_free) return false;
        xSemaphoreGive(s_bulk_free);
    }
    return xSemaphoreTake(s_bulk_free, pdMS_TO_TICKS(wait_ms)) == pdTRUE;
}
void orb_net_bulk_give(void) { if (s_bulk_free) xSemaphoreGive(s_bulk_free); }

/* The slice buffer, made once (both doors, one body at a time). */
static char *bulk_rx(void)
{
    if (!s_bulk_rx) s_bulk_rx = heap_caps_malloc(BULK_SLICE, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    return s_bulk_rx;
}

/* The worker's one turn: answer the handed request, give its socket back, free the lane. The
 * socket is closed when the body was not read whole (a refusal mid-body): httpd purges a short
 * read itself only for a handler that returned on its own task, and the rest of that body must
 * not be parsed as a request. */
static void bulk_serve_one(void)
{
    httpd_req_t *const r = s_bulk_req;
    if (!r) return;
    bool whole = false;
    (void)s_bulk.fn(r, s_bulk.arg, &whole);
    if (!whole) httpd_sess_trigger_close(r->handle, httpd_req_to_sockfd(r));
    s_bulk_req = NULL;                       /* orb_gate_recv: back to the gate's own digest */
    memset(&s_bulk_body, 0, sizeof s_bulk_body);
    httpd_req_async_handler_complete(r);
    bulk_release();
}

static void bulk_task(void *arg)
{
    (void)arg;
    for (;;) {
        ulTaskNotifyTake(pdTRUE, portMAX_DELAY);
        bulk_serve_one();
    }
}

static bool bulk_up(void)
{
    if (s_bulk_task) return true;
#if CONFIG_SPIRAM && CONFIG_FREERTOS_TASK_CREATE_ALLOW_EXT_MEM
    if (xTaskCreateWithCaps(bulk_task, "httpbulk", BULK_STACK, NULL, BULK_PRIO, &s_bulk_task,
                            MALLOC_CAP_SPIRAM) != pdPASS)
        s_bulk_task = NULL;
#endif
    if (s_bulk_task)
        ESP_LOGI(TAG, "bulk lane: worker up (%u B PSRAM stack); upload bodies leave the httpd task",
                 (unsigned)BULK_STACK);
    else
        ESP_LOGW(TAG, "bulk lane: no worker; this upload's body is read on httpd");
    return s_bulk_task != NULL;
}

/* Called by a door holding the claim, with its scratch open: the worker reads and answers, and
 * httpd is free when this returns. With no worker or no async copy, fn runs here as before F27. */
static esp_err_t bulk_handoff(httpd_req_t *req, bulk_body_fn fn, const void *arg, size_t n)
{
    httpd_req_t *a = NULL;
    if (n <= sizeof s_bulk.arg && bulk_up() && httpd_req_async_handler_begin(req, &a) == ESP_OK) {
        memcpy(s_bulk.arg, arg, n);
        s_bulk.fn = fn;
        s_bulk_body = s_gate_body;           /* the next request's h_gate resets the gate's */
        s_bulk_req = a;
        xTaskNotifyGive(s_bulk_task);
        return ESP_OK;
    }
    bool whole = false;
    const esp_err_t e = fn(req, arg, &whole);
    bulk_release();
    return e;
}

/* h_app_upload's body, read on the bulk worker (or inline, bulk_handoff): the scratch is open,
 * the arc is up, and every path below ends them. */
typedef struct { orb_app_up_t *up; int clen; bool overwrite; } app_up_arg_t;
static esp_err_t app_upload_body(httpd_req_t *req, const void *argp, bool *whole)
{
    const app_up_arg_t *const a = argp;
    orb_app_up_t *up = a->up;
    const int clen = a->clen;
    const bool overwrite = a->overwrite;
    char *const rx = s_bulk_rx;
    *whole = false;
    int got = 0;
    while (got < clen) {
        const int r = bulk_recv_slice(req, rx, BULK_SLICE, clen - got);
        if (r <= 0) {
            /* Client vanished: cancel() deletes the .part, so nothing survives on the
             * card to be listed as an app and fail to load. */
            orb_app_upload_cancel(&up);
            copy_quiet_end();
            httpd_resp_set_status(req, "400 Bad Request");
            return httpd_resp_sendstr(req, "{\"error\":\"upload aborted by client\"}");
        }
        const esp_err_t de = orb_app_upload_data(up, rx, (size_t)r);
        if (de != ESP_OK) {
            const int we = errno;          /* the write's own; the cancel's unlink may move it */
            orb_app_upload_cancel(&up);
            copy_quiet_end();
            if (de == ESP_ERR_INVALID_SIZE) {
                httpd_resp_set_status(req, "413 Payload Too Large");
                return httpd_resp_sendstr(req, "{\"error\":\"upload too large\"}");
            }
            if (de == ESP_ERR_INVALID_STATE) {
                httpd_resp_set_status(req, "409 Conflict");
                return httpd_resp_sendstr(req, "{\"error\":\"this upload is no longer current\"}");
            }
            /* The write FAILED — the card driver refused bytes, not the size gate.
             * §17.6 measured the exact shape: esp_dma_capable_malloc(125) refused on
             * a fragmented pool while the upload answered 413 with a live dial. A
             * size verdict was a lie that sent the next session down the wrong path
             * (plan §17.4 owed this mapping). 413 now means the body outgrew the
             * declared cap, and nothing else. */
            httpd_resp_set_status(req, de == ESP_ERR_NO_MEM ? "507 Insufficient Storage"
                                                            : "500 Internal Server Error");
            /* The card's own word and the internal DMA RAM at the refusal: an EIO here is
             * as often the driver's DMA ask refused as the card itself (Gold, 2026-11-09,
             * radar.orbapp refused once under a live dial and not in 13 tries after). */
            char eb[160];
            snprintf(eb, sizeof eb, "{\"error\":\"%s (%s)\",\"dma_free\":%u,\"dma_largest\":%u}",
                     de == ESP_ERR_NO_MEM ? "out of memory for the card write buffer"
                                          : "the card refused the write", strerror(we),
                     (unsigned)heap_caps_get_free_size(MALLOC_CAP_DMA | MALLOC_CAP_INTERNAL),
                     (unsigned)heap_caps_get_largest_free_block(MALLOC_CAP_DMA | MALLOC_CAP_INTERNAL));
            ESP_LOGW(TAG, "card upload refused: %s", eb);
            return httpd_resp_sendstr(req, eb);
        }
        got += r;
        orb_edge_arc_set((int)((int64_t)got * 1000 / clen));
    }
    *whole = true;

    const char *why = NULL;
    const esp_err_t ee = orb_app_upload_end(&up, overwrite, &why);
    copy_quiet_end();   /* the file is verified (or refused): the arc goes */
    if (ee == ORB_APP_UPLOAD_E_DUP) {
        /* A different app already lives under that slug. 409, not 422: nothing is
         * wrong with the upload — the owner decides, and the page re-sends with
         * ?overwrite=1 to keep the one they are pushing. */
        httpd_resp_set_status(req, "409 Conflict");
        return httpd_resp_sendstr(req,
            "{\"error\":\"a different app with that name is already on the card\","
            "\"overwrite\":false}");
    }
    if (ee == ORB_APP_UPLOAD_KEPT) {
        /* The card already held exactly these bytes under that name — "stored" is
         * true (they are on the card), and "unchanged":true tells the page no bytes
         * moved, so an owner re-sending a file they already pushed sees a quiet 200
         * instead of a 409 it would have to explain away. */
        char b[192];
        snprintf(b, sizeof b, "{\"state\":\"stored\",\"bytes\":%d,\"unchanged\":true}", got);
        return httpd_resp_sendstr(req, b);
    }
    if (ee != ESP_OK) {
        /* The reason goes in the body, not only the status line: whoever is at this
         * page has no serial cable and no reason to go and get one. */
        char b[256];
        httpd_resp_set_status(req, "422 Unprocessable Entity");
        snprintf(b, sizeof b, "{\"error\":\"rejected\",\"detail\":\"%s\"}",
                 why ? why : "not a valid app file");
        return httpd_resp_sendstr(req, b);
    }
    char b[192];
    snprintf(b, sizeof b, "{\"state\":\"stored\",\"bytes\":%d}", got);
    return httpd_resp_sendstr(req, b);
}

static esp_err_t h_app_upload(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");

    /* Only the overwrite flag is read; the destination is the header's own slug. */
    char ow[4] = "";
    const bool overwrite = q_param(req, "overwrite", ow, sizeof ow) && strcmp(ow, "1") == 0;

    const int clen = (int)req->content_len;
    if (clen <= 0) {
        httpd_resp_set_status(req, "411 Length Required");
        return httpd_resp_sendstr(req, "{\"error\":\"Content-Length required\"}");
    }
    if (clen > (int)ORB_APP_UPLOAD_MAX) {
        /* Refused on the declared length before a byte reaches the card. */
        httpd_resp_set_status(req, "413 Payload Too Large");
        char b[112];
        snprintf(b, sizeof b, "{\"error\":\"too large\",\"max\":%u}", (unsigned)ORB_APP_UPLOAD_MAX);
        return httpd_resp_sendstr(req, b);
    }
    if (orb_app_upload_busy() || !bulk_claim()) {
        httpd_resp_set_status(req, "409 Conflict");
        return httpd_resp_sendstr(req, "{\"error\":\"an upload is already in progress\"}");
    }
    /* The slice buffer lives in PSRAM, not internal .bss: a second internal-static rx starved
     * the httpd task's own stack on orb-A the day this route shipped (ESP_ERR_HTTPD_TASK, the
     * h_apps_list comment records it). Since F27 it is the bulk lane's, shared with the theme
     * door, BULK_SLICE long. (Its size is BULK_SLICE and never sizeof of the pointer: sizeof
     * read 8 B once, and every upload crawled in by 8-byte recvs until a big app's connection
     * was dropped mid-body, Bronze 2026-11-04.) */
    if (!bulk_rx()) {
        bulk_release();
        httpd_resp_set_status(req, "503 Service Unavailable");
        return httpd_resp_sendstr(req, "{\"error\":\"out of memory for the upload buffer\"}");
    }

    orb_app_up_t *up = NULL;
    const esp_err_t be = orb_app_upload_begin(&up);
    if (be != ESP_OK) {
        bulk_release();
        /* no card (503), no room for the card read buffer (507), a card that would
         * not open the file (500) — the page has to say which one it hit. */
        httpd_resp_set_status(req, be == ESP_ERR_NOT_FOUND ? "503 Service Unavailable"
                                       : be == ESP_ERR_NO_MEM ? "507 Insufficient Storage"
                                                              : "500 Internal Server Error");
        return httpd_resp_sendstr(req, be == ESP_ERR_NOT_FOUND
            ? "{\"error\":\"no card in the socket\"}"
            : be == ESP_ERR_NO_MEM
                ? "{\"error\":\"out of memory for the card read buffer\"}"
                : "{\"error\":\"could not open the app file on the card\"}");
    }

    /* The file is open: the copy shows as the system's edge arc over a running dial
     * (owner, 2026-11-09: "an arch around the edge while copying not a full blown
     * block"). The dial was parked for this from 2026-11-08: a card write under the
     * Clock competed with the panel for internal DMA RAM and Gold refused a clock.orbapp
     * twice with "card write failed (I/O error)". The card has its own DMA arena since
     * 2026-11-09 (orb_sd_dma.c) and radar's parks write under a live sweep (radar-plan
     * §7.7), so the park's reason is gone. */
    copy_quiet_begin();

    const app_up_arg_t args = { .up = up, .clen = clen, .overwrite = overwrite };
    return bulk_handoff(req, app_upload_body, &args, sizeof args);
}

/* h_theme_upload's body, read on the bulk worker (or inline, bulk_handoff): the scratch is open,
 * the arc is up, and every path below ends them. */
typedef struct { orb_theme_up_t *up; int clen; bool overwrite, keep; } theme_up_arg_t;
static esp_err_t theme_upload_body(httpd_req_t *req, const void *argp, bool *whole)
{
    const theme_up_arg_t *const a = argp;
    orb_theme_up_t *up = a->up;
    const int clen = a->clen;
    const bool overwrite = a->overwrite, keep = a->keep;
    char *const rx = s_bulk_rx;
    *whole = false;
    int got = 0;
    while (got < clen) {
        const int r = bulk_recv_slice(req, rx, BULK_SLICE, clen - got);
        if (r <= 0) {
            /* Client vanished: cancel() deletes the .part, so nothing is left on the
             * card that could later be listed as a theme and fail to load. */
            orb_theme_upload_cancel(&up);
            copy_quiet_end();
            httpd_resp_set_status(req, "400 Bad Request");
            return httpd_resp_sendstr(req, "{\"error\":\"upload aborted by client\"}");
        }
        const esp_err_t de = orb_theme_upload_data(up, rx, (size_t)r);
        if (de != ESP_OK) {
            const int we = errno;          /* the write's own; the cancel's unlink may move it */
            orb_theme_upload_cancel(&up);
            copy_quiet_end();
            if (de == ESP_ERR_INVALID_SIZE) {
                httpd_resp_set_status(req, "413 Payload Too Large");
                return httpd_resp_sendstr(req, "{\"error\":\"upload too large\"}");
            }
            if (de == ESP_ERR_INVALID_STATE) {
                httpd_resp_set_status(req, "409 Conflict");
                return httpd_resp_sendstr(req, "{\"error\":\"this upload is no longer current\"}");
            }
            /* Same rule as the app upload above: a refused write is not a size
             * verdict. §17.6 reproduced this exact mis-map live — the dma_utils
             * refusal and a 413 body in the same second. */
            httpd_resp_set_status(req, de == ESP_ERR_NO_MEM ? "507 Insufficient Storage"
                                                            : "500 Internal Server Error");
            /* The card's own word and the internal DMA RAM at the refusal: an EIO here is
             * as often the driver's DMA ask refused as the card itself (Gold, 2026-11-09,
             * radar.orbapp refused once under a live dial and not in 13 tries after). */
            char eb[160];
            snprintf(eb, sizeof eb, "{\"error\":\"%s (%s)\",\"dma_free\":%u,\"dma_largest\":%u}",
                     de == ESP_ERR_NO_MEM ? "out of memory for the card write buffer"
                                          : "the card refused the write", strerror(we),
                     (unsigned)heap_caps_get_free_size(MALLOC_CAP_DMA | MALLOC_CAP_INTERNAL),
                     (unsigned)heap_caps_get_largest_free_block(MALLOC_CAP_DMA | MALLOC_CAP_INTERNAL));
            ESP_LOGW(TAG, "card upload refused: %s", eb);
            return httpd_resp_sendstr(req, eb);
        }
        got += r;
        orb_edge_arc_set((int)((int64_t)got * 1000 / clen));
    }
    *whole = true;

    const char *why = NULL;
    char committed[ORB_THEME_HANDLE_MAX + 1] = "";
    const esp_err_t ee = orb_theme_upload_end(&up, overwrite, &why, committed);
    if (ee == ORB_THEME_UPLOAD_E_DUP) {
        /* A different theme already lives under that name. 409, not 422: nothing is
         * wrong with the upload — the owner has to decide. The verified bytes STAY
         * staged on the card (upload_end's DUP branch), and the body hands back the
         * one-shot commit token that names them: the confirmed answer is an empty
         * POST to this door with ?commit=<token>, not a second full crossing. The
         * old contract — re-send the whole file with ?overwrite=1 — still works for
         * any client too old or too new to know about the token. The upload armed
         * the slot invalid before it ran, so this refusal leaves the dial base-faced
         * until a store lands — the commit, the re-send, or a plain re-store. */
        copy_quiet_end();
        httpd_resp_set_status(req, "409 Conflict");
        char db[256];
        snprintf(db, sizeof db,
            "{\"error\":\"a different theme with that name is already on the card\","
            "\"overwrite\":false,\"reboot\":\"none\",\"commit\":\"%s\"}",
            orb_theme_staged_commit());
        return httpd_resp_sendstr(req, db);
    }
    /* ORB_THEME_UPLOAD_KEPT: the card already held exactly these bytes under that id, so
     * nothing was written — a success all the same (the owner sent it to wear it, and the
     * store below runs as for a fresh filing), told apart by "unchanged":true so the page
     * and the hub learn no bytes moved. Only a byte-identical file gets here (bench F3's
     * rule on this door): a same-identity file that differs is E_DUP above, or replaced. */
    const bool unchanged = (ee == ORB_THEME_UPLOAD_KEPT);
    if (ee != ESP_OK && !unchanged) {
        /* The reason goes in the body and not only the status line: whoever is at this
         * page has no serial cable and no reason to go and get one. The upload armed the
         * slot invalid before it ran, so a rejected upload leaves the base face — recover
         * by re-uploading or re-storing a good file. */
        copy_quiet_end();
        char b[256];
        httpd_resp_set_status(req, "422 Unprocessable Entity");
        snprintf(b, sizeof b, "{\"error\":\"rejected\",\"detail\":\"%s\",\"reboot\":\"none\"}",
                 why ? why : "not a valid theme file");
        return httpd_resp_sendstr(req, b);
    }
    /* The bytes are verified and on the card under `committed`. Queue the store door for
     * that id: the same press the Store button and the dial make, so the upload door
     * cannot hold a second opinion about what storing a theme does. The store chooses and
     * does not reboot (2026-11-09); the app wears the new theme as its fill lands. */
    copy_quiet_end();
    char b[192];
    if (keep && !orb_theme_chosen(committed)) {
        snprintf(b, sizeof b, "{\"state\":\"filed\",\"id\":\"%s\",\"bytes\":%d,\"reboot\":\"none\"%s}",
                 committed, got, unchanged ? ",\"unchanged\":true" : "");
        return httpd_resp_sendstr(req, b);
    }
    /* The one job worker may be busy (a boot's theme check, a fill): wait up to 10 s for its
     * slot rather than refuse a store whose file is already on the card (owner, Gold,
     * 2026-11-09: a setup's seed refused with ESP_ERR_INVALID_STATE). */
    esp_err_t pe = orb_theme_post_bundle(committed);
    for (int w = 0; pe == ESP_ERR_INVALID_STATE && w < 40; w++) {
        vTaskDelay(pdMS_TO_TICKS(250));
        pe = orb_theme_post_bundle(committed);
    }
    if (pe != ESP_OK) {
        /* On the card but not queued. The slot stays armed invalid; the page says so and
         * the owner re-presses Store. */
        httpd_resp_set_status(req, "500 Internal Server Error");
        snprintf(b, sizeof b, "{\"error\":\"stored on the card, store job refused: %s\","
                 "\"id\":\"%s\",\"reboot\":\"none\"}", esp_err_to_name(pe), committed);
        return httpd_resp_sendstr(req, b);
    }
    snprintf(b, sizeof b, "{\"state\":\"stored\",\"id\":\"%s\",\"bytes\":%d,"
             "\"reboot\":\"none\"%s}", committed, got, unchanged ? ",\"unchanged\":true" : "");
    return httpd_resp_sendstr(req, b);
}

/* POST /api/v1/sd/theme[?overwrite=1|?commit=TOK], body = the .orbtheme bytes.
 *
 * Raw body, not multipart: a boundary-following parser is ~200 lines of state machine
 * in a device that also renders a clock, and the page can set the request body to the
 * File object directly. Content-Length is mandatory for the reason h_ota gives for the
 * same rule — without it, a finished upload and a client that vanished are the same
 * request, and a partial file must never be reachable under a loadable name. The one
 * empty-body request is the ?commit= branch below, which is not an upload at all.
 *
 * No name comes from the client: the file lands under the id its OWN header name
 * hashes to, decided in orb_theme_upload_end() once the bytes have arrived. ?overwrite=1
 * is the only client-controlled body decision, and it only governs whether a verified
 * file replaces a different theme already filed under the same name. A duplicate
 * refusal now KEEPS the verified bytes staged and answers with a one-shot commit
 * token: the confirmed replace may then arrive as ?commit=<token> with no body at
 * all, and the staged copy is re-verified from the card and filed. The old re-upload
 * with ?overwrite=1 remains honored — every road ends with the same file on the card,
 * and no road re-sends bytes the card already holds. */
static esp_err_t h_theme_upload(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");

    /* The destination is not a client argument: an upload is filed by the name inside
     * its container, so there is no ?name= to validate here. Only the overwrite flag is
     * read, and it changes nothing unless a same-name/different-bytes file already sits
     * on the card. */
    char ow[4] = "";
    const bool overwrite = q_param(req, "overwrite", ow, sizeof ow) && strcmp(ow, "1") == 0;
    /* ?keep=1: an upgrade of a card copy, not a choice (owner, 2026-11-09). The file is
     * filed, and stored only when it is the theme its app already wears (the store then
     * rebuilds that app's copies from the newer bake); any other app keeps what it wears. */
    char kp[4] = "";
    const bool keep = q_param(req, "keep", kp, sizeof kp) && strcmp(kp, "1") == 0;

    /* The confirmed-duplicate answer: an empty-body POST carrying ?commit=<token>
     * files the copy the last refusal left staged, instead of making the owner
     * watch a second full upload cross the room for bytes the card already holds.
     * The token came from this device's own refusal and recommit re-verifies the
     * staged file from the card before anything is renamed — the query parameter
     * is an identifier, never a path. */
    char commit[20] = "";
    if (q_param(req, "commit", commit, sizeof commit)) {
        const char *why = NULL;
        char committed[ORB_THEME_HANDLE_MAX + 1] = "";
        uint32_t sz = 0;
        const esp_err_t ce = orb_theme_upload_recommit(commit, &why, committed, &sz);
        if (ce != ESP_OK) {
            /* The staged copy is gone, stale, or corrupt — an honest re-upload is
             * the only way forward, and the body says so. 410: what was offered
             * is no longer available, distinct from a fresh refusal's 409. */
            httpd_resp_set_status(req, "410 Gone");
            char b[224];
            snprintf(b, sizeof b, "{\"error\":\"commit refused\",\"detail\":\"%s\"}",
                     why ? why : "the staged copy is gone");
            return httpd_resp_sendstr(req, b);
        }
        char b[192];
        const esp_err_t pe = orb_theme_post_bundle(committed);
        if (pe != ESP_OK) {
            httpd_resp_set_status(req, "500 Internal Server Error");
            snprintf(b, sizeof b, "{\"error\":\"stored on the card, store job refused: %s\","
                     "\"id\":\"%s\",\"reboot\":\"none\"}", esp_err_to_name(pe), committed);
            return httpd_resp_sendstr(req, b);
        }
        snprintf(b, sizeof b, "{\"state\":\"stored\",\"id\":\"%s\",\"bytes\":%lu,"
                 "\"reboot\":\"none\",\"committed\":\"staged\"}", committed, (unsigned long)sz);
        return httpd_resp_sendstr(req, b);
    }

    const int clen = (int)req->content_len;
    if (clen <= 0) {
        httpd_resp_set_status(req, "411 Length Required");
        return httpd_resp_sendstr(req, "{\"error\":\"Content-Length required\"}");
    }
    if (clen > (int)ORB_THEME_UPLOAD_MAX) {
        /* Refused on the declared length before a byte is written. An unbounded upload
         * route is a way to fill somebody's card with junk from a browser tab. */
        httpd_resp_set_status(req, "413 Payload Too Large");
        char b[112];
        snprintf(b, sizeof b, "{\"error\":\"too large\",\"max\":%u}", (unsigned)ORB_THEME_UPLOAD_MAX);
        return httpd_resp_sendstr(req, b);
    }
    if (orb_theme_upload_busy() || !bulk_claim()) {
        httpd_resp_set_status(req, "409 Conflict");
        return httpd_resp_sendstr(req, "{\"error\":\"an upload is already in progress\"}");
    }
    /* F27: the bulk lane's PSRAM slice buffer, which retired this door's 4 KB internal static
     * (it was static only because the httpd stack could not hold it). */
    if (!bulk_rx()) {
        bulk_release();
        httpd_resp_set_status(req, "503 Service Unavailable");
        return httpd_resp_sendstr(req, "{\"error\":\"out of memory for the upload buffer\"}");
    }

    orb_theme_up_t *up = NULL;
    const esp_err_t be = orb_theme_upload_begin(&up);
    if (be != ESP_OK) {
        bulk_release();
        /* Three distinct refusals, because the page has to say which one it hit: no
         * card, no 4 KB for the card read buffer (orb_theme_upload_begin() checks that
         * before the radio carries anything, so the owner can free the memory by
         * closing the other tab rather than by retrying blindly), and a card that
         * would not open the file. */
        httpd_resp_set_status(req, be == ESP_ERR_NOT_FOUND ? "503 Service Unavailable"
                                       : be == ESP_ERR_NO_MEM ? "507 Insufficient Storage"
                                                              : "500 Internal Server Error");
        return httpd_resp_sendstr(req, be == ESP_ERR_NOT_FOUND
            ? "{\"error\":\"no card in the socket\"}"
            : be == ESP_ERR_NO_MEM
                ? "{\"error\":\"out of memory for the card read buffer\"}"
                : "{\"error\":\"could not open the theme file on the card\"}");
    }

    /* The file is open: the copy shows as the system's edge arc over the running dial,
     * as the app door's does (the park it replaced is told there). The slot itself is
     * NOT touched on this path (orb_theme.c, 2026-10-27): an aborted upload leaves the
     * live face exactly where it was. */
    copy_quiet_begin();

    const theme_up_arg_t args = { .up = up, .clen = clen, .overwrite = overwrite, .keep = keep };
    return bulk_handoff(req, theme_upload_body, &args, sizeof args);
}

/* The setup boot's page (§66), served from flash by h_index on the orb's own hotspot and
 * mostly read inside a phone's captive sign-in sheet: main/net/setup.html, its words filled in
 * from main/net/words.en.json by the build (tools/orb_page_words.py, main/CMakeLists.txt) and
 * embedded as TEXT, so the symbol ends in a NUL and h_index sends it with HTTPD_RESP_USE_STRLEN
 * exactly as it sent the array that lived here. Not gzipped: a captive sheet is the one reader
 * this page has, and it is sent once. tools/host_setup_page_test.py drives its script. */
extern const char HTML_LANDING[] asm("_binary_setup_html_start");

/* main/net/settings.html, gzipped by the build (§67.10: 46 KB -> ~12 KB on the air, a quarter
 * of the segments a stalled peer can pin). */
extern const uint8_t settings_html_gz_start[] asm("_binary_settings_html_gz_start");
extern const uint8_t settings_html_gz_end[]   asm("_binary_settings_html_gz_end");
extern const uint8_t icon_png_start[] asm("_binary_icon_png_start");
extern const uint8_t icon_png_end[]   asm("_binary_icon_png_end");

/* §67: the settings page as a home-screen app. A plain-http page cannot be a real PWA (no
 * service worker, no install prompt: browsers keep those for secure origins), but the
 * manifest and the icon still give iOS a full-screen home-screen app and Android a
 * shortcut with the orb's own name and icon. The name is the orb's (s_name, already safe
 * to echo: name_reject_reason refuses quotes and backslashes). */
static esp_err_t h_manifest(httpd_req_t *req)
{
    char out[400];
    const char *nm = s_name[0] ? s_name : "Orb";
    snprintf(out, sizeof out,
             "{\"name\":\"%s\",\"short_name\":\"%s\",\"start_url\":\"/\",\"scope\":\"/\","
             "\"display\":\"standalone\",\"background_color\":\"#0d0e11\",\"theme_color\":\"#0d0e11\","
             "\"icons\":[{\"src\":\"/icon.png\",\"sizes\":\"512x512\",\"type\":\"image/png\",\"purpose\":\"any\"}]}",
             nm, nm);
    httpd_resp_set_type(req, "application/manifest+json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    return httpd_resp_sendstr(req, out);
}

/* F3: the three flash blobs the browser refetches wholesale — the settings page,
 * the map kit, the icon — go out one segment per write (send_paced), not one
 * httpd_resp_send of the whole file. One write makes lwIP chain pbufs out of the
 * fragmented internal heap, and the chain is what dies under load; one segment
 * asks for one buffer. A short body is a truncated page, so the socket is
 * aborted rather than left for the client to cache half a file. */
static esp_err_t send_blob(httpd_req_t *req, const char *route, const void *blob, size_t len)
{
    size_t left = 0;
    bool budgeted = false;
    const esp_err_t r = send_paced(req, blob, len, &left, &budgeted);
    if (left) {
        ESP_LOGW(TAG, "%s: %s after %u of %u B (internal free %u B, largest %u B)",
                 route, budgeted ? "out of budget" : "socket refused more",
                 (unsigned)(len - left), (unsigned)len,
                 (unsigned)heap_caps_get_free_size(MALLOC_CAP_INTERNAL),
                 (unsigned)heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL));
        sock_abort_on_close(req);
        return ESP_FAIL;
    }
    return r;
}

extern const uint8_t orbmap_js_gz_start[] asm("_binary_orbmap_js_gz_start");
extern const uint8_t orbmap_js_gz_end[]   asm("_binary_orbmap_js_gz_end");

/* §67.8: the map kit, for the settings page's Make maps (the hub's maps@1/orbmap.js). */
static esp_err_t h_maps_js(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/javascript");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    httpd_resp_set_hdr(req, "Content-Encoding", "gzip");
    return send_blob(req, "GET /orbmap.js", orbmap_js_gz_start,
                     (size_t)(orbmap_js_gz_end - orbmap_js_gz_start));
}

static esp_err_t h_icon(httpd_req_t *req)
{
    httpd_resp_set_type(req, "image/png");
    httpd_resp_set_hdr(req, "Cache-Control", "max-age=86400");
    return send_blob(req, "GET /icon.png", icon_png_start,
                     (size_t)(icon_png_end - icon_png_start));
}

/* §67: one address, two pages. A setup boot (no working network, §66) serves the
 * provisioning page, which is all a phone on the orb's own hotspot needs; a connected
 * orb serves its settings page: the dial's SETTINGS menu and every app's settings. */
static esp_err_t h_index(httpd_req_t *req)
{
    /* gal8-1: no card lease here. The settings document is flash's, not the card's, and the
     * gallery yields the card to the page's card pieces, not to this one. */
    httpd_resp_set_type(req, "text/html; charset=utf-8");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    if (s_setup_boot) return httpd_resp_send(req, HTML_LANDING, HTTPD_RESP_USE_STRLEN);
    httpd_resp_set_hdr(req, "Content-Encoding", "gzip");
    return send_blob(req, "GET / settings", settings_html_gz_start,
                     (size_t)(settings_html_gz_end - settings_html_gz_start));
}



/* Captive-portal probes. A phone that joins an open AP with no internet
 * immediately fires these to decide whether the network is usable; if we do not
 * answer, it declares the AP dead and drops it, and the user's browser never
 * gets to the page. That failure looks identical to a broken config server, so
 * it is worth handling even though the PWA (Phase 4) will supersede the flow.
 * Redirect rather than return 204: the point is to land them on the page. */
static esp_err_t h_captive(httpd_req_t *req)
{
    /* Absolute, the hotspot's own address (F16): see gate_send_portal. */
    return gate_send_portal(req, s_ap_up ? NET_GATE_AP_IP : "");
}

/* GET /favicon.ico: the orb's icon. It used to ride the captive probes' 302, so a browser on the
 * setup hotspot followed it to / and got the 8,370 B setup page back as its icon, 200 (bench
 * integration-9b note). A browser's own icon fetch is not a probe that decides a network; the
 * PNG is what /icon.png serves (browsers take a PNG under this name). Still CAPTIVE in
 * orb_auth.c's table: a phone asks it under whatever Host it guessed. */
static esp_err_t h_favicon(httpd_req_t *req)
{
    httpd_resp_set_type(req, "image/png");
    httpd_resp_set_hdr(req, "Cache-Control", "max-age=86400");
    return send_blob(req, "GET /favicon.ico", icon_png_start,
                     (size_t)(icon_png_end - icon_png_start));
}

/* --------------------------------------------------------------------------
 * Bring-up
 * ------------------------------------------------------------------------ */
/* Push a station profile and associate. Called on boot with the stored
 * credentials and again from POST /api/v1/wifi/join.
 *
 * This is the ONLY way WiFi config is written. esp_wifi with
 * CONFIG_ESP_WIFI_NVS_ENABLED=y caches the last profile it is given in the
 * `nvs.net80211` namespace, but that copy is treated as write-only and is never
 * read or written by us — the source of truth is `storage`:/orb.net. */
static esp_err_t net_apply_sta_config_at(const char *ssid, const char *pass, const uint8_t *bssid)
{
    wifi_config_t wc = { 0 };
    snprintf((char *)wc.sta.ssid,     sizeof(wc.sta.ssid),     "%s", ssid);
    snprintf((char *)wc.sta.password, sizeof(wc.sta.password), "%s", pass ? pass : "");
    wc.sta.threshold.authmode = (pass && pass[0]) ? WIFI_AUTH_WPA2_PSK : WIFI_AUTH_OPEN;
    /* F12: one named access point (a try's return), else any of the network's */
    s_ret_pin = bssid != NULL;
    if (bssid) {
        wc.sta.bssid_set = true;
        memcpy(wc.sta.bssid, bssid, sizeof wc.sta.bssid);
    }

    esp_err_t e = esp_wifi_set_config(WIFI_IF_STA, &wc);
    if (e != ESP_OK) {
        ESP_LOGE(TAG, "set_config(%s): %s", ssid, esp_err_to_name(e));
        return e;
    }
    /* "If station interface is connected to an AP, call esp_wifi_disconnect to
     * disconnect" (esp_wifi.h, esp_wifi_connect attention 2). Re-joining from the
     * config page while already associated is the common case — user fixes a
     * password without rebooting — so drop the old association first. Called
     * unconditionally because the driver rejects connect() while an association
     * is live, and disconnect() on a never-connected station is a harmless
     * ESP_ERR_WIFI_NOT_CONNECT whose return there is not worth branching on. */
    esp_wifi_disconnect();
    s_sta_up = false;
    e = esp_wifi_connect();
    if (e != ESP_OK && e != ESP_ERR_WIFI_CONN) {
        ESP_LOGE(TAG, "connect(%s): %s", ssid, esp_err_to_name(e));
        return e;
    }
    return ESP_OK;
}

static esp_err_t net_apply_sta_config(const char *ssid, const char *pass)
{
    return net_apply_sta_config_at(ssid, pass, NULL);
}

static esp_err_t net_open_storage(void)
{
    /* Its own partition, so the default-NVS recovery erase in main.c cannot
     * reach these keys. See orb_net.h. */
    esp_err_t e = nvs_flash_init_partition(NET_NVS_PARTITION);
    if (e == ESP_ERR_NVS_NO_FREE_PAGES || e == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_LOGW(TAG, "re-formatting the `%s` partition", NET_NVS_PARTITION);
        ESP_RETURN_ON_ERROR(nvs_flash_erase_partition(NET_NVS_PARTITION), TAG, "erase");
        e = nvs_flash_init_partition(NET_NVS_PARTITION);
    }
    if (e != ESP_OK) return e;
    return nvs_open_from_partition(NET_NVS_PARTITION, NET_NVS_NAMESPACE,
                                   NVS_READWRITE, &s_nvs);
}

/* The shield against the headless boot of 2026-10-26: orb_theme_boot() runs
 * before orb_net_start() (main.c lines 95-106 vs 276), and a large theme's
 * boot-time allocations fragment the internal pool between the two. The ladder
 * below then fails every tier — a live dial behind a closed door. Reserving the
 * top rung's stack here, before anything big maps, holds the largest block
 * intact through the theme bring-up; net_start_httpd() frees it seconds before
 * xTaskCreate asks for exactly that size. Free-into-exact-reuse is not luck:
 * the block has one candidate taker in this window and it is the ladder. */
#define HTTPD_STACK_TOP 8192                    /* stack_ladder[0] — keep in step */
static void *s_httpd_stack_reserve;

esp_err_t orb_net_reserve_httpd_stack(void)
{
    if (s_httpd_stack_reserve) return ESP_OK;   /* already shielded */
    s_httpd_stack_reserve = heap_caps_malloc(HTTPD_STACK_TOP, MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
    if (!s_httpd_stack_reserve) {
        ESP_LOGE(TAG, "httpd stack reserve failed — internal free=%u largest=%u, headless boot at risk",
                 (unsigned)heap_caps_get_free_size(MALLOC_CAP_INTERNAL),
                 (unsigned)heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL));
        return ESP_ERR_NO_MEM;
    }
    ESP_LOGI(TAG, "httpd stack shielded: %u B internal held until the ladder",
             (unsigned)HTTPD_STACK_TOP);
    return ESP_OK;
}

/* A disk-mode boot never starts the network (main.c), so the ladder never comes
 * for this block: give it back to the window instead of holding it to the reboot. */
void orb_net_release_httpd_stack(void)
{
    if (!s_httpd_stack_reserve) return;
    heap_caps_free(s_httpd_stack_reserve);
    s_httpd_stack_reserve = NULL;
    ESP_LOGI(TAG, "shield released unused: no network this boot");
}

/* The ladder's last-resort healer. A boot that still finds no block after the
 * reserve (a theme big enough to hurt even a clean pool) leaves the orb headless
 * until someone reaches the wall — so the net task re-arms this on failure: at
 * +30 s the wifi reinit, the AP fallback and the retry's own first free have all
 * churned the heap, and a second try at a server task on a settled pool lands
 * more often than a first try on a churning one. Five attempts, then the orb
 * gives up logging about it and runs as the clock it is — the file's standing
 * never-fatal rule. */
#define HTTPD_RETRY_MAX 5
#define HTTPD_RETRY_US  (30 * 1000 * 1000)
static uint8_t s_httpd_retries;
static esp_timer_handle_t s_httpd_retry_timer;

static esp_err_t net_start_httpd(void);
static void httpd_retry_cb(void *arg);
static void httpd_retry_task(void *arg);

/* The callback runs on the esp_timer task — 3584 B per sdkconfig, far too thin a
 * stack for httpd_start plus 36 registrations, and a recovery path that overflows
 * the timer task is a worse failure than the one it answers. It only spawns the
 * work; httpd_retry_task carries the real stack. */
static void httpd_retry_cb(void *arg)
{
    (void)arg;
    if (s_httpd_retries >= HTTPD_RETRY_MAX) return;
    s_httpd_retries++;
    if (xTaskCreate(httpd_retry_task, "httpd_rt", 6144, NULL, 3, NULL) != pdPASS)
        ESP_LOGE(TAG, "httpd: retry task out of memory — no further retries this boot");
}

static void httpd_retry_task(void *arg)
{
    (void)arg;
    if (s_auth_mu == NULL) {           /* §9: the gate is not up, so the door stays shut */
        ESP_LOGE(TAG, "httpd retry skipped: auth core not ready");
        vTaskDelete(NULL);
        return;
    }
    if (net_start_httpd() == ESP_OK) {
        ESP_LOGW(TAG, "httpd up on retry %u — the orb has its head back",
                 (unsigned)s_httpd_retries);
    } else if (s_httpd_retries >= HTTPD_RETRY_MAX) {
        /* net_start_httpd's failure path re-armed the timer while budget
         * remained; reaching here at the cap means this boot is over. */
        ESP_LOGE(TAG, "httpd: %u retries spent — running as a clock without a door",
                 (unsigned)HTTPD_RETRY_MAX);
    }
    vTaskDelete(NULL);
}

static esp_err_t net_start_httpd(void)
{
    httpd_config_t cfg = HTTPD_DEFAULT_CONFIG();
    cfg.server_port      = CONFIG_ORB_NET_HTTPD_PORT;
    /* 5, up from the 3 this line shipped with. The old 3 sized the table for one
     * browser tab on the config page; the hub is not a tab. It polls /api/v1/status
     * on a ten-second sweep, streams a ~100 KB preview one MSS per write (seconds
     * per socket), and takes an operator's scan — three concurrent dials that
     * together held all three slots and starved the next SYN against a full accept
     * backlog. Measured 2026-10-26: wifi/scan took connect=0.000 total=9.00s under
     * two preview fetches, and 30ms the same board idle. lru_purge_enable reclaims
     * a slot a peer FINs or an idle LRU, never one a live stream still owns, so
     * more slots is the only lever that helps a stall like this. Two more let the
     * sweep, a scan and a preview coexist without any one paying for the others.
     * CONFIG_LWIP_MAX_SOCKETS must stay >= max_open_sockets + 3 (httpd_main.c
     * asserts it); lwIP is 16 here since the 2026-10-26 headless-boot fix, so 5
     * clears that floor (8) with room left for the SoftAP and mDNS sockets. */
    cfg.max_open_sockets = NET_HTTPD_MAX_SOCKETS;
    cfg.lru_purge_enable = true;
    cfg.open_fn = net_sock_open;          /* §67.10: a stalled send frees its RAM on close */
    /* HTTPD_DEFAULT_CONFIG() ships max_uri_handlers at 8 (httpd_config.h:61), and
     * httpd_register_uri_handler() fails SILENTLY past that — this table now has
     * more than 8 entries, so the tail of it would 404 with no log line at all.
     * Measured before the fix: the 9th handler (/favicon.ico, registered today)
     * already answers 404 on the running device while the 8 before it 302. Raise
     * it with room for the endpoints this feature needs, and check the return
     * below rather than trusting the count. The /timezone page brings the table
     * to 15 registered routes; the /apps pair brought it to 25, the /apps install
     * POST is the 26th, the /api/v1/sd/app upload POST is the 27th, and P4a's
     * uninstall door and its since-retired twin made 29 registered, and the /api/v1/name door
     * makes 30 — one over the old ceiling of 29 that line records, still inside
     * the 32 that keeps the headroom the plan's route budget (P5's APPS-page mirror
     * and the theme pair) was priced against touching this line again. The
     * /api/v1/wifi/mode door is the 31st and the /api/v1/reprov door the 32nd, so
     * the ceiling moves to 36: still one quiet 404 away from a mystery, and a route
     * that fails to register logs the line above rather than vanishing. P6.4's
     * /api/v1/sd/bundle store door is the 33rd; the ceiling stays 36 and the count
     * is re-checked by host_tz_test.py's textual table count, not by this sentence.
     * Migration 1 then deleted the /api/v1/sd/flip and /api/v1/sd/default doors: the
     * single slot makes the bundle store the only theme-changing press and it reboots,
     * so the flip and factory-default routes no longer exist and the count drops by two.
     *
     * The merge with the app-platform line makes one of those 32 conditional:
     * /api/v1/screen registers only under CONFIG_ORB_DEBUG_HTTP, default y on the
     * bench and off for a build that leaves for a shelf. Count is therefore 34 with
     * the door on and 32 with it off, and host_tz_test.py counts the table textually,
     * so it sees 32 either way. Both fit 36; the guard never pushes the count up.
     *
     * /api/v1/log is the 35th and sits under the same guard as /screen and /fb, for
     * the same reason: its only purpose is looking at the device. Textual count 36,
     * gated-off count 33 — and note the textual count now equals the cap exactly, so
     * the next door has to raise cfg.max_uri_handlers in the same change that adds
     * the table entry, or it registers nothing and logs the line below doing it.
     * v1.1.18 took up that offer: /api/v1/factory and the file manager's four doors
     * (ls, mkdir, rm, write) bring the textual count to 41 and the gated-off count
     * to 38, so the ceiling moves to 48 — the same one-quiet-404-away reasoning,
     * re-checked by host_tz_test.py's textual table count rather than by this. v1.1.20
     * (D36) deleted /api/v1/apps/factory with the factory tier: textual count 40,
     * gated-off 37; the ceiling stays 48. The flight tracker adds the debug
     * door's GET/POST pair (/api/v1/debug/flights) and /api/v1/apps/cfg, the
     * hub's settings write: textual 49, so the ceiling moves to 56. D43 P7 adds
     * /api/v1/sd/design, the card's design read-back: textual 50, the ceiling stays 56.
     * v1.2.17's bench door /api/v1/debug/units_forget brings the textual count to 55: one
     * from the ceiling, so the next door raises it. radar-plan R0's /api/v1/debug/map_bench
     * and v1.2.19's /api/v1/apps/settings (§57) each took the ceiling to 64; with the radar's
     * places, maps and bench doors (radar-plan R1-R3c) and §59's /api/v1/carousel the merged
     * table is 65 textual, so the ceiling moves to 72. §66/§67 (v1.8.2) retired three
     * pages and added the display pair, the manifest and the icon: 72 textual, so the
     * ceiling moves to 76 (a slot is one pointer in httpd's table). gal5's four page
     * routes (apps/ star, api/v1/apps/ star, as GET, GET, POST and OPTIONS) bring the
     * textual count to 77 — the 73 registered today, one over the figure design §1
     * quoted, counted the way host_tz_test.py counts — so the ceiling moves to 84. §67.11's
     * /api/v1/maps/source pair (2026-11-21) brings the textual count to 80, under it. K2
     * (k2-3) adds the pairing trio, the paired pair, the keys door and the control pair —
     * eight routes; with gal5 and §67.11 beside them (the integration-9 merge) the textual
     * count is 88, so the ceiling moves to 96, where the same one-quiet-404-away reasoning
     * has always put it. The clock bench's /api/v1/debug/frames (integration-9b) is the
     * 89th, §71.6's /api/v1/images/delete (v1.9.0) the 90th, page-auth's /api/v1/pages/open
     * the 91st, and Windows' two captive probes (/connecttest.txt, /redirect) make 93. Counted
     * textually, as host_tz_test.py counts the table (every row, debug ones included), the
     * v1.9.0 merge of all of them is 96 rows, exactly the old ceiling, so it moves to 104: the
     * same one-quiet-404-away margin (httpd's table is one pointer a slot, 32 B more). wm-1's
     * invite trio (wm-design §2.5) brings the textual count to 102, two under that: the cap stays
     * where it is, and the next three doors move it. v1.9.16's four (the studio pair and the
     * apps/perms pair, the dial's STUDIO MODE and Permissions pages moved to the phone page)
     * bring it to 106, so the ceiling moves to 112. */
    cfg.max_uri_handlers  = 112;
    /* gal5-design §3.4: the four page routes at the tail of the table are prefix routes
     * (apps/ star and api/v1/apps/ star), so httpd must match by wildcard. Every other
     * template here carries no trailing star or question mark, and
     * httpd_uri_match_wildcard matches such a template exactly, so the routes above match
     * as they always did. httpd answers the FIRST match in registration order, so the
     * wildcards stay the table's last entries. */
    cfg.uri_match_fn       = httpd_uri_match_wildcard;
    /* 8192, not the 4096 HTTPD_DEFAULT_CONFIG() ships (esp_http_server.h:57). The
     * theme routes put a FATFS file operation on this task: f_open/f_write walk the
     * FAT with their own buffers, and the OTA chunk and upload receive buffers are
     * static precisely so they do not stack-allocate — but the FatFs call chain itself
     * still burns stack, and the old comment beside the OTA buffer claiming this task
     * was 8 KB was simply wrong about the default. Doubling it costs 4 KB of internal
     * RAM once, against a stack overflow on the first theme upload — which presents as
     * a device that reboots when someone presses Upload. */
    cfg.stack_size         = 8192;
    /* Below the LVGL task's priority 5: a slow or chatty client must never
     * preempt a paint and show up as a dropped frame on the dial. */
    cfg.task_priority    = 4;
    /* 30 s, not the 5 s HTTPD_DEFAULT_CONFIG() ships (esp_http_server.h:65).
     * Measured on the bench at -76 dBm with a 3.87 MB theme: the radio stalled
     * past 5 s twice, httpd_req_recv() returned EAGAIN, and h_theme_upload()
     * deleted a .part whose client was still sending and said "upload aborted
     * by client". A stalled link is not a vanished client, and the difference
     * is the whole upload path: the delete-then-refuse branch is correct for
     * the real thing and wrong for this. Bounded because both POST-body routes
     * refuse a declared length over their cap before reading a byte, only the
     * two big-body routes block in recv at all, and lru_purge_enable reclaims
     * the slot the moment a new connection needs one. */
    cfg.recv_wait_timeout  = 30;
    /* 5 s — HTTPD_DEFAULT_CONFIG()'s own value (esp_http_server.h:66), stated here
     * because a first attempt at this bug raised it to 30 and that made things
     * worse, so the number now needs a reason attached. This timeout is a
     * SO_SNDTIMEO on every write, and httpd is ONE task: a chunk that cannot go
     * out blocks /api/v1/status, /config and every other route for the whole of
     * the wait. Measured on the bench with the hub polling live, a 30 s wait
     * turned one stalled preview chunk into a 45 s blackout that read as an
     * unreachable orb — the peer's own deadline expired over a socket that was
     * simply parked. The durable fix is the write size in h_sd_preview (one MSS,
     * so one segment asks for one buffer), not a longer permission to stall. */
    cfg.send_wait_timeout  = 2;   /* §67.10: was 5; a peer that takes no bytes for 2 s has
                                   * stalled (a locked phone), and the one web task waits on it */

    /* 2026-10-24 ESP_ERR_HTTPD_TASK ladder: the boot heap log says the block
     * is big enough and the call still says no, so this ladder makes the
     * disagreement visible instead of fatal — it tries the shipped 8192, then
     * 6144, then the IDF default 4096, logging the heap state with each miss.
     * A server on a reduced stack still answers /api/v1/status, /config and
     * the theme POST, but h_theme_upload's FatFs chain is sized for 8192 (see
     * the block above), so a tier below 8192 is a boot-time warning the log
     * carries loudly, not a steady state to design against. If 4096 still
     * fails, the failing allocation is not this stack and the print names
     * that too. */
    static const size_t stack_ladder[] = { 8192, 6144, 4096 };
    /* Hand back the reserved block before the first rung (see
     * orb_net_reserve_httpd_stack): this is the moment it was held for. */
    if (s_httpd_stack_reserve) {
        heap_caps_free(s_httpd_stack_reserve);
        s_httpd_stack_reserve = NULL;
        ESP_LOGI(TAG, "shield released: internal free=%u largest=%u at the ladder",
                 (unsigned)heap_caps_get_free_size(MALLOC_CAP_INTERNAL),
                 (unsigned)heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL));
    }
    esp_err_t e = ESP_ERR_HTTPD_TASK;
    for (unsigned try_i = 0; try_i < sizeof stack_ladder / sizeof stack_ladder[0]; try_i++) {
        cfg.stack_size = stack_ladder[try_i];
        e = httpd_start(&s_server, &cfg);
        if (e == ESP_OK) {
            if (try_i > 0)
                ESP_LOGE(TAG, "httpd up on degraded stack %u — theme-upload path at risk; internal free=%u largest=%u",
                         (unsigned)cfg.stack_size,
                         (unsigned)heap_caps_get_free_size(MALLOC_CAP_INTERNAL),
                         (unsigned)heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL));
            break;
        }
        ESP_LOGE(TAG, "httpd_start stack=%u: %s | internal free=%u largest=%u dma largest=%u",
                 (unsigned)cfg.stack_size, esp_err_to_name(e),
                 (unsigned)heap_caps_get_free_size(MALLOC_CAP_INTERNAL),
                 (unsigned)heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL),
                 (unsigned)heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL | MALLOC_CAP_DMA));
        /* A refused task create is a verdict on this instant, not on the stack
         * size: httpd_delete inside the failed httpd_start releases sockets and
         * the tcpip thread frees their PCBs asynchronously, so every further try
         * in the same millisecond measures the teardown, not the world — the
         * 2026-10-26 capture shows try-1 refused for task while tries 2-3 died
         * in listen(112) for sockets try-1 had just closed. One attempt per
         * instant; the retry timer below owns the next instant. */
        if (e == ESP_ERR_HTTPD_TASK)
            break;
    }
    if (e != ESP_OK) {
        ESP_LOGE(TAG, "httpd_start: %s (check LWIP_MAX_SOCKETS >= max_open_sockets+3)",
                 esp_err_to_name(e));
        /* Headless is a state to escape from, not to accept in one try: a heap
         * this crowded clears on retry more often than it clears on reboot, and
         * nobody is at the wall to press the reboot. See httpd_retry_cb. */
        if (s_httpd_retries < HTTPD_RETRY_MAX) {
            if (!s_httpd_retry_timer) {
                const esp_timer_create_args_t ta = {
                    .callback = httpd_retry_cb, .name = "httpd_retry"
                };
                if (esp_timer_create(&ta, &s_httpd_retry_timer) != ESP_OK)
                    s_httpd_retry_timer = NULL;
            }
            if (s_httpd_retry_timer &&
                esp_timer_start_once(s_httpd_retry_timer, HTTPD_RETRY_US) == ESP_OK)
                ESP_LOGW(TAG, "httpd: retry %u of %u armed for +%us",
                         (unsigned)(s_httpd_retries + 1), (unsigned)HTTPD_RETRY_MAX,
                         (unsigned)(HTTPD_RETRY_US / 1000000));
            else
                ESP_LOGE(TAG, "httpd: retry could not be armed — orb stays headless this boot");
        }
        return e;
    }

    static const httpd_uri_t uris[] = {
        { .uri = "/",                .method = HTTP_GET,  .handler = h_index },
        { .uri = "/manifest.webmanifest", .method = HTTP_GET, .handler = h_manifest },
        { .uri = "/icon.png",        .method = HTTP_GET,  .handler = h_icon },
        { .uri = "/maps.js",         .method = HTTP_GET,  .handler = h_maps_js },
        { .uri = "/api/v1/status",   .method = HTTP_GET,  .handler = h_status },
        { .uri = "/api/v1/wifi/scan",.method = HTTP_GET,  .handler = h_wifi_scan },
        { .uri = "/api/v1/wifi/join",.method = HTTP_POST, .handler = h_wifi_join },
        /* WM (§ docs/specs/wm-design.md §2.4): the try as one JSON object, 200 always. */
        { .uri = "/api/v1/wifi/try",  .method = HTTP_GET, .handler = h_wifi_try },
        { .uri = "/api/v1/wifi/ap",  .method = HTTP_POST, .handler = h_wifi_ap },
        /* The persistent reachability mode, and the page's only exit from an isolation
         * it can also be entered from. Reboots the orb, like the serial MODE verb. */
        { .uri = "/api/v1/wifi/mode", .method = HTTP_POST, .handler = h_wifi_mode },
        { .uri = "/api/v1/config",   .method = HTTP_GET,  .handler = h_config_get },
        { .uri = "/api/v1/config",   .method = HTTP_POST, .handler = h_config_post },
        { .uri = "/api/v1/maps/source", .method = HTTP_GET,  .handler = h_maps_source_get },
        { .uri = "/api/v1/maps/source", .method = HTTP_POST, .handler = h_maps_source_post },
        { .uri = "/api/v1/name",     .method = HTTP_POST, .handler = h_name_post },
        { .uri = "/api/v1/home",     .method = HTTP_GET,  .handler = h_home_get },
        { .uri = "/api/v1/places",   .method = HTTP_GET,  .handler = h_places_get },
        { .uri = "/api/v1/places",   .method = HTTP_POST, .handler = h_places_post },
        { .uri = "/api/v1/places/maps", .method = HTTP_POST, .handler = h_places_maps },
        { .uri = "/api/v1/home",     .method = HTTP_POST, .handler = h_home_post },
        { .uri = "/api/v1/sound",    .method = HTTP_GET,  .handler = h_sound_get },
        { .uri = "/api/v1/sound",    .method = HTTP_POST, .handler = h_sound_post },
        { .uri = "/api/v1/sound/test", .method = HTTP_POST, .handler = h_sound_test },
        { .uri = "/api/v1/units",    .method = HTTP_GET,  .handler = h_units_get },
        { .uri = "/api/v1/units",    .method = HTTP_POST, .handler = h_units_post },
        { .uri = "/api/v1/display",  .method = HTTP_GET,  .handler = h_display_get },
        { .uri = "/api/v1/display",  .method = HTTP_POST, .handler = h_display_post },
        { .uri = "/api/v1/ota",      .method = HTTP_POST, .handler = h_ota },
        { .uri = "/api/v1/reboot",   .method = HTTP_POST, .handler = h_reboot },
        /* One-shot: reboot into the provisioning branch with the stored credential
         * intact. Deliberately not folded into /api/v1/reboot — a caller has to be able
         * to say "I want this orb back in its AP" without wiping anything, and a route
         * that reboots a wall clock already needs the arm/disarm care plan 5.1 decision
         * 1 pins for /api/v1/menu. */
        { .uri = "/api/v1/reprov",  .method = HTTP_POST, .handler = h_reprov },
        /* om-fw F4 (§2 OM-R2, §5 F8): the settings page's Check for updates now. It opens a
         * Studio Mode session with ask and writes nothing itself — OM-R2's one delivery path is
         * the session's, so this door is a question and not an install. */
        { .uri = "/api/v1/studio/check", .method = HTTP_POST, .handler = h_studio_check },
        /* v1.9.16: the two Orb Studio switches the dial's STUDIO MODE page carried. */
        { .uri = "/api/v1/studio",   .method = HTTP_GET,  .handler = h_studio_get },
        { .uri = "/api/v1/studio",   .method = HTTP_POST, .handler = h_studio_post },
        /* K2b §3.1: a factory reset asked for over the LAN, through the gate like
         * every other v1 route — so the host check, the class and the caller all
         * come from orb_auth_classify and orb_auth_check rather than from this
         * table, and a person's signed ask buys a card rather than an erase.
         * `wait` is how the manager learns the knob answered; `cancel` is how it
         * takes the card back when the person at the wall changed their mind. */
        { .uri = "/api/v1/factory", .method = HTTP_POST, .handler = h_factory },
        { .uri = "/api/v1/factory/wait", .method = HTTP_POST, .handler = h_factory_wait },
        { .uri = "/api/v1/factory/cancel", .method = HTTP_POST, .handler = h_factory_cancel },
        /* sdw-design §2: the setup page's SD card erase ask; a card, never an erase. */
        { .uri = "/api/v1/setup/sdwipe", .method = HTTP_POST, .handler = h_setup_sdwipe },
        /* v1.1.18's file manager: one read door, three mutations. /ls answers
         * "what is on my card" for the whole volume, and the mutations reach the
         * whole volume too (orb_sd_fm_path): a row the page lists is a row it can
         * delete, /sd/apps and /sd/themes included. Both are re-created before the
         * next write lands, so clearing them costs a re-push, not the dial. */
        { .uri = "/api/v1/sd/ls",     .method = HTTP_GET,  .handler = h_sd_ls },
        { .uri = "/api/v1/sd/mkdir",  .method = HTTP_POST, .handler = h_sd_mkdir },
        { .uri = "/api/v1/sd/rm",     .method = HTTP_POST, .handler = h_sd_rm },
        { .uri = "/api/v1/images/delete", .method = HTTP_POST, .handler = h_images_delete },
        { .uri = "/api/v1/sd/write",  .method = HTTP_POST, .handler = h_sd_write },
#if CONFIG_ORB_DEBUG_HTTP
        { .uri = "/api/v1/screen",     .method = HTTP_GET,  .handler = h_screen },
        { .uri = "/api/v1/fb",         .method = HTTP_GET,  .handler = h_fb },
        { .uri = "/api/v1/log",        .method = HTTP_GET,  .handler = h_log },
        { .uri = "/api/v1/debug/panic", .method = HTTP_POST, .handler = h_debug_panic },
        { .uri = "/api/v1/debug/units_forget", .method = HTTP_POST, .handler = h_debug_units_forget },
        { .uri = "/api/v1/debug/fx",   .method = HTTP_GET,  .handler = h_debug_fx },
        { .uri = "/api/v1/debug/dial", .method = HTTP_GET,  .handler = h_debug_dial },
        { .uri = "/api/v1/debug/map_bench", .method = HTTP_GET, .handler = h_debug_map_bench },
        { .uri = "/api/v1/debug/map_view", .method = HTTP_GET, .handler = h_debug_map_view },
        { .uri = "/api/v1/debug/live", .method = HTTP_GET, .handler = h_debug_live },
        { .uri = "/api/v1/debug/png_bench", .method = HTTP_GET, .handler = h_debug_png_bench },
        { .uri = "/api/v1/debug/fill", .method = HTTP_GET, .handler = h_debug_fill },
        { .uri = "/api/v1/debug/time", .method = HTTP_GET, .handler = h_debug_time },
        { .uri = "/api/v1/debug/heap", .method = HTTP_GET, .handler = h_debug_heap },
        { .uri = "/api/v1/debug/usb",  .method = HTTP_GET,  .handler = h_debug_usb },
        { .uri = "/api/v1/debug/card_bench", .method = HTTP_GET, .handler = h_debug_card_bench },
        { .uri = "/api/v1/debug/frames", .method = HTTP_GET, .handler = h_debug_frames },
        { .uri = "/api/v1/debug/swap_band", .method = HTTP_GET, .handler = h_debug_swap_band },
#endif
        /* microSD + themes: the routes under /api/v1/sd are Orb Manager's (the orb's own
         * /themes page was retired in §67). Migration 1 deleted the flip and default
         * doors: under the single slot the bundle store is the only theme-changing press. */
        /* The apps drop zone: /api/v1/apps lists it (the /apps page was retired in §67).
         * Neither can touch anything but a read of the card. */
        { .uri = "/api/v1/apps",       .method = HTTP_GET,  .handler = h_apps_list },
        { .uri = "/api/v1/apps/editor", .method = HTTP_GET, .handler = h_app_editor },
        { .uri = "/api/v1/apps/install",.method = HTTP_POST, .handler = h_apps_install },
        { .uri = "/api/v1/apps/face", .method = HTTP_POST, .handler = h_app_face },
        { .uri = "/api/v1/apps/uninstall", .method = HTTP_POST, .handler = h_app_uninstall },
        { .uri = "/api/v1/apps/clear", .method = HTTP_POST, .handler = h_app_clear },
        /* v1.9.16: an app's permissions, which left the dial for the phone page. */
        { .uri = "/api/v1/apps/perms", .method = HTTP_GET,  .handler = h_app_perms_get },
        { .uri = "/api/v1/apps/cfg",  .method = HTTP_POST, .handler = h_app_cfg },
        { .uri = "/api/v1/apps/cfg",  .method = HTTP_GET,  .handler = h_app_cfg_get },
        { .uri = "/api/v1/carousel",    .method = HTTP_GET,  .handler = h_carousel_get },
        { .uri = "/api/v1/carousel",    .method = HTTP_POST, .handler = h_carousel_post },
        { .uri = "/api/v1/apps/settings", .method = HTTP_GET, .handler = h_app_settings },
        { .uri = "/api/v1/sd/app",      .method = HTTP_POST, .handler = h_app_upload },
        { .uri = "/api/v1/sd",          .method = HTTP_GET,  .handler = h_sd },
        { .uri = "/api/v1/sd/theme",    .method = HTTP_POST, .handler = h_theme_upload },
        { .uri = "/api/v1/sd/bundle",   .method = HTTP_POST, .handler = h_bundle_install },
        { .uri = "/api/v1/theme_cache", .method = HTTP_GET,  .handler = h_theme_cache },
        { .uri = "/api/v1/sd/delete",   .method = HTTP_POST, .handler = h_theme_del },
        { .uri = "/api/v1/sd/preview",  .method = HTTP_GET,  .handler = h_sd_preview },
        { .uri = "/api/v1/sd/design",   .method = HTTP_GET,  .handler = h_sd_design },
        { .uri = "/api/v1/sd/rescan",   .method = HTTP_POST, .handler = h_sd_rescan },
        /* Android + iOS/macOS captive-portal probes (see h_captive). The last two
         * are Firefox's network-check and the old-Chromium/Kindle endpoint: a phone
         * that finds them covered pops its own "Sign in to network" notification,
         * which is the whole point of the DNS responder above. Windows' NCSI asks
         * /connecttest.txt and, once it has decided there is a portal, opens /redirect:
         * both get the same 302 (bench integration-9b note: connecttest.txt was 404).
         * /favicon.ico is the icon (h_favicon), not a probe. */
        { .uri = "/generate_204",      .method = HTTP_GET, .handler = h_captive },
        { .uri = "/hotspot-detect.html", .method = HTTP_GET, .handler = h_captive },
        { .uri = "/favicon.ico",       .method = HTTP_GET, .handler = h_favicon },
        { .uri = "/gen_204",           .method = HTTP_GET, .handler = h_captive },
        { .uri = "/connect/test.php",  .method = HTTP_GET, .handler = h_captive },
        { .uri = "/connecttest.txt",   .method = HTTP_GET, .handler = h_captive },
        { .uri = "/redirect",          .method = HTTP_GET, .handler = h_captive },
        /* K2 (k2-3): the pairing handshake, the PAIRED list, API keys and the two
         * control doors.  Their classes live in orb_auth.c's ROUTES table, next to
         * these rows in every honest reading of the pairing. */
        { .uri = "/api/v1/pair/begin",     .method = HTTP_POST, .handler = h_pair_begin },
        { .uri = "/api/v1/pair/reveal",    .method = HTTP_POST, .handler = h_pair_reveal },
        { .uri = "/api/v1/pair/wait",      .method = HTTP_POST, .handler = h_pair_wait },
        /* wm-design §2.5 (W4): the invite's three doors, PAIRADMIN in orb_auth.c's ROUTES table
         * beside the pair rows these three belong to. */
        { .uri = "/api/v1/pair/invite",        .method = HTTP_POST, .handler = h_pair_invite },
        { .uri = "/api/v1/pair/invite/wait",   .method = HTTP_POST, .handler = h_pair_invite_wait },
        { .uri = "/api/v1/pair/invite/cancel", .method = HTTP_POST, .handler = h_pair_invite_cancel },
        { .uri = "/api/v1/paired",         .method = HTTP_GET,  .handler = h_paired_get },
        { .uri = "/api/v1/paired/remove",  .method = HTTP_POST, .handler = h_paired_remove },
        { .uri = "/api/v1/keys",           .method = HTTP_POST, .handler = h_keys_create },
        { .uri = "/api/v1/control/show",   .method = HTTP_POST, .handler = h_control_show },
        { .uri = "/api/v1/control/knob",   .method = HTTP_POST, .handler = h_control_knob },
        /* page-auth-design §3.1: the signed open, the only door that opens an app's page */
        { .uri = "/api/v1/pages/open",     .method = HTTP_POST, .handler = h_pages_open },
        /* gal5 (gallery-plan §2.8, gal5-design §3): app pages and their own routes. Prefix
         * routes, so they stay LAST: httpd answers the first match, and every exact route
         * above must win over them. Only these four are not wrapped by orb_page_os_gate (h_gate
         * dispatches every other row through it). K2 classes them ORB_AUTH_PAGE.
         * Two known side effects are accepted: a GET to a POST-only /api/v1/apps/<word>
         * route now answers the page dispatcher's 404 rather than httpd's 405, and an
         * OPTIONS to one of them answers 404 rather than 405 — the wildcard route stands
         * in front, and it is the dispatcher that says no. */
        { .uri = "/apps/*",        .method = HTTP_GET,     .handler = orb_page_h_page },
        { .uri = "/api/v1/apps/*", .method = HTTP_GET,     .handler = orb_page_h_api },
        { .uri = "/api/v1/apps/*", .method = HTTP_POST,    .handler = orb_page_h_api },
        { .uri = "/api/v1/apps/*", .method = HTTP_OPTIONS, .handler = orb_page_h_preflight },
    };
    /* Boot the page server's own tables first (tokens, routes, presence), register the
     * whole table through the gate, then seal the registry: nothing adds a route once the
     * server is answering (gal5-design §3.4). The gallery's routes go up between those two,
     * while the registry is still open (gal3-design §6 as ported by gal3-6). */
    orb_page_init();
    orb_photo_http_init();
    for (size_t i = 0; i < sizeof(uris) / sizeof(uris[0]); i++) {
        /* Every URI registers as the gate, not as itself: the copy handed to the
         * httpd carries h_gate and this table entry as its context, and h_gate
         * calls the row's real handler with that same entry as its ctx, once
         * orb_auth_check has passed.  That is what makes "one door, one guard" a
         * property of the registration rather than a habit of the table: a
         * handler cannot be reached by a route nobody registered, and a
         * registered route cannot skip the gate. */
        httpd_uri_t gated = uris[i];
        gated.handler  = h_gate;
        gated.user_ctx = (void *)&uris[i];         /* static: the httpd keeps this copy */
        /* Checked, not ignored: past max_uri_handlers this returns
         * ESP_ERR_NO_MEM and the endpoint simply 404s forever with nothing in the
         * log — which is how a nine-route server silently loses its ninth route. */
        const esp_err_t re = httpd_register_uri_handler(s_server, &gated);
        if (re != ESP_OK)
            ESP_LOGE(TAG, "uri %s: %s (raise max_uri_handlers)", uris[i].uri, esp_err_to_name(re));
    }
    orb_page_seal();

    return ESP_OK;
}

esp_err_t orb_net_start(void)
{
    stage_probe("pre-netif");

    ESP_RETURN_ON_ERROR(esp_netif_init(), TAG, "netif_init");
    /* The default loop may already exist if another module made it; that is not
     * an error for us. */
    const esp_err_t loop_err = esp_event_loop_create_default();
    if (loop_err != ESP_OK && loop_err != ESP_ERR_INVALID_STATE) {
        ESP_LOGE(TAG, "event_loop_create_default: %s", esp_err_to_name(loop_err));
        return loop_err;
    }

    ESP_RETURN_ON_ERROR(net_open_storage(), TAG, "open storage");

    /* K2: the auth core and its store come up after NVS is mounted and before
     * the httpd could accept a byte — §9's ordering, and the reason h_gate can
     * answer 503 instead of guessing: an orb whose gate could not initialise
     * leaves the server down (he below fails the same door shut) rather than
     * serving an unguarded API. */
    const bool auth_up = gate_auth_init();
    if (!auth_up)
        ESP_LOGE(TAG, "auth core not ready: no PSRAM or no mutex — refusing to serve");

    /* Zone before radio: the dial's first frames compose while the association is
     * still in flight, so loading + applying TZ here (rather than in on_ip()) is
     * what makes the very first render local instead of UTC-for-two-seconds. It
     * only reads NVS — nothing here touches the network. */
    net_tz_load();
    /* Same moment and same reason as the zone: the card reads a name off
     * /api/v1/status the first time it folds this board, and a name that only
     * appeared after the association completed would show as blank during the
     * one window an operator is watching most closely — a board that just joined.
     * NVS read only, no radio. */
    net_name_load();
    /* Mode after tz and name and before the branch that reads it: like those two it
     * is an NVS-only read that decides a boot behaviour, and reading it here is what
     * lets the AP-isolated choice survive a reboot without a radio ever having run. */
    net_mode_load();

    stage_probe("pre-sntp_init");

    /* SNTP is configured here and started from on_ip() — see the block comment
     * above the callback. start=false keeps the client off the wire until there
     * is a lease; wait_for_sync=false because nothing here may block on the
     * network: orb_net_start() runs on the app path in front of the display, and
     * a dead NTP server must not be able to hold up the clock. smooth_sync=false
     * deliberately: this is a wall clock, so stepping to the right time at boot
     * is more honest than slewing, and the sweep smoothness comes from the
     * esp_timer fraction in compose_now(), not from the clock discipline. */
    const esp_sntp_config_t sntp_cfg = {
        .smooth_sync   = false,
        .server_from_dhcp = false,
        .wait_for_sync = false,
        .start         = false,
        .sync_cb       = sntp_sync_cb,
        .renew_servers_after_new_IP = false,
        .ip_event_to_renew = IP_EVENT_STA_GOT_IP,
        .index_of_first_server = 0,
        .num_of_servers = NET_SNTP_SERVERS,
        .servers = ESP_SNTP_SERVER_LIST("pool.ntp.org", "time.google.com"),
    };
    const esp_err_t sne = esp_netif_sntp_init(&sntp_cfg);
    if (sne != ESP_OK) {
        /* Not fatal by design: the dial falls back to CLOCK_EPOCH + esp_timer
         * and stays a clock with the wrong time rather than no clock. */
        ESP_LOGE(TAG, "sntp_init: %s (clock will free-run)", esp_err_to_name(sne));
    }
    stage_probe("post-sntp_init");

    /* The web door opens BEFORE the radio wakes. Three records converge on
     * this ordering: the file's own ladder comment (2026-10-24) measured task
     * create failing at the wifi-connect instant with heap numbers that looked
     * sufficient; the same note measured every retry after one failure dying in
     * listen(112), because IDF's httpd_start frees the server struct but closes
     * its fds only on the clean stop path — one leak per failed attempt, and at
     * the old ten-socket table the leak budget was spent before the +30 s timer
     * could even try. Today's 00:2x capture is the third witness: auth-leave
     * one millisecond before the ladder, and the freed shield block gone to the
     * wifi re-init task on the other core before httpd reached it (largest read
     * 7424 where an 8192 free had just been handed back). Here, pre-wifi_init,
     * there is no radio churn to race, nothing to leak into, and bind() needs
     * no association — lwIP accepts it with every netif down. */
    const esp_err_t he = auth_up ? net_start_httpd() : ESP_FAIL;
    if (he != ESP_OK)
        ESP_LOGE(TAG, "httpd down (%s) — the orb is a clock with no web door; serial door open, retry armed",
                 esp_err_to_name(he));
    else
        ESP_LOGI(TAG, "config server listening on port %d", CONFIG_ORB_NET_HTTPD_PORT);
    stage_probe("post-httpd_start");

    wifi_init_config_t wic = WIFI_INIT_CONFIG_DEFAULT();
    const esp_err_t e = esp_wifi_init(&wic);
    if (e != ESP_OK) {
        /* The likeliest cause here is internal RAM, not a bad argument — this is
         * the first thing in the build that needs a few tens of KB of DMA-capable
         * memory. stage_probe above tells you what was actually available. */
        ESP_LOGE(TAG, "esp_wifi_init: %s", esp_err_to_name(e));
        return e;
    }
    stage_probe("post-wifi_init");

    ESP_RETURN_ON_ERROR(esp_event_handler_register(WIFI_EVENT, ESP_EVENT_ANY_ID, on_wifi, NULL),
                        TAG, "wifi handler");
    ESP_RETURN_ON_ERROR(esp_event_handler_register(IP_EVENT, IP_EVENT_STA_GOT_IP, on_ip, NULL),
                        TAG, "ip handler");
    /* Registered beside the STA's own lease handler rather than inside the AP
     * bring-up: the SoftAP opens from three places (provisioning boot, rescue,
     * manual), and the lease must be visible from whichever one a person at a
     * wall actually used. */
    ESP_RETURN_ON_ERROR(esp_event_handler_register(IP_EVENT, IP_EVENT_AP_STAIPASSIGNED,
                                                   on_ap_lease, NULL),
                        TAG, "ap lease handler");

    char ssid[NET_SSID_MAX + 1] = "";
    char pass[NET_PASS_MAX + 1] = "";
    size_t sz;
    sz = sizeof(ssid); nvs_get_str(s_nvs, "ssid", ssid, &sz);
    /* WM: the mirror of the stored ssid, filled from the same read the join uses — this is
     * why the busy answer's `from` survives a reboot while a try itself does not (the
     * NVS read refills the mirror every boot; only a factory reset empties it). */
    strlcpy(s_creds_ssid, ssid, sizeof s_creds_ssid);
    stored_pass_read(pass, sizeof pass);

    s_sta_netif = esp_netif_create_default_wifi_sta();

    /* D4's guard reads exactly like the branch it guards: "credentials exist"
     * means nothing more than "this boot would have taken the STA path". D2's RTC
     * intent flag forces the provisioning branch anyway, and is by definition a
     * recovery session with a network to go back to, so it gets the deadline. */
    const bool creds_in_flash = (ssid[0] != '\0');
    s_creds_stored = creds_in_flash;
#if CONFIG_ORB_NET_AP_FALLBACK
    const bool prov_forced = prov_intent_consume();
#else
    /* No SoftAP in this build, so there is nothing to force the branch onto. The
     * word is still scrubbed, and the request is reported as dropped rather than
     * silently ignored: an operator who pressed the knob should see why nothing
     * happened. */
    const bool prov_forced = false;
    if (prov_intent_consume())
        ESP_LOGE(TAG, "provisioning requested but ORB_NET_AP_FALLBACK is disabled; "
                      "booting into the stored network instead");
#endif
    const bool take_ap = (!creds_in_flash || prov_forced);
    if (creds_in_flash && !take_ap) {
        ESP_RETURN_ON_ERROR(esp_wifi_set_mode(WIFI_MODE_STA), TAG, "mode");
    } else {
#if CONFIG_ORB_NET_AP_FALLBACK
        /* §66: a setup boot — no credentials, or a requested/rescue session. The
         * glass shows a QR to join this AP (main/setup/setup_view.c) and nothing of
         * the dial was started; the boot ends by rebooting once a lease lands. */
        s_provisioning = true;
        s_setup_boot   = true;
        /* Latch the session kind here, once, where the decision is actually
         * derivable. The deadline itself is armed later in this function — the
         * timer handle does not exist yet at this point. A factory boot takes this
         * branch precisely because creds_in_flash is false, so it stays as it has
         * always been: AP open with no deadline, because there is nothing to fall
         * back to and rebooting would return here. */
        s_prov_recovery_session = creds_in_flash;
        /* BF §3: the cable CLAIM has no window any more (a linked orb asks on the glass, and
         * the setup screen paints that card), so only the boot kind is latched. */
        orb_claim_set_setup_boot(s_setup_boot);   /* the setup screen paints the claim's cards */
#if CONFIG_ORB_NET_MDNS
        /* Set before the AP comes up, so the very first announcement this boot
         * can make already says "provisioning" rather than making item 5's
         * browser show a factory-fresh orb as an ordinary one until the next
         * re-announce. */
        orb_mdns_set_provisioning(true);
#endif
        s_ap_netif     = esp_netif_create_default_wifi_ap();
        if (s_ap_netif) ap_portal_option();

        wifi_config_t ap;
        ap_fill_config(&ap);   /* the one builder; orb_net_ap_ssid() reads the same */

        /* AP, not APSTA, at this cold instant. The station is genuinely needed
         * later — the page must scan and the submitted pair must join — but NOT
         * here. Bringing the STA interface up inside this esp_wifi_start() puts
         * its buffers into the same fixed driver EB pool the softAP beacon draws
         * from, and on a clean flash that start also runs the first-boot RF
         * calibration; the beacon's management-TX EB loses that race, IDF returns
         * null and then dereferences it, and the board bootloops before
         * calibration is ever saved. Proven on the bench 2026-10-26; see the full
         * note on prov_promote_apsta(). The promotion to APSTA now happens on the
         * radio task, once, at the first scan or join — the already-started,
         * settled-driver regime bafcd4e proved opens the SoftAP without a Guru.
         * Until then this is a pure AP: it broadcasts, the page loads, and the
         * scan/join simply defer one radio-task hop. */
        ESP_RETURN_ON_ERROR(esp_wifi_set_mode(WIFI_MODE_AP), TAG, "mode");
        ESP_RETURN_ON_ERROR(esp_wifi_set_config(WIFI_IF_AP, &ap), TAG, "ap config");
        if (prov_forced)
            /* Deliberately not the factory wording: credentials ARE stored, and
             * saying otherwise would send an operator hunting for a pairing they
             * never lost. The request is good for this boot only. */
            ESP_LOGW(TAG, "provisioning requested — coming up as \"%s\" (open) for ONE "
                          "boot; the stored network is left untouched as the fallback",
                     (const char *)ap.ap.ssid);
        else
            ESP_LOGW(TAG, "no stored network — provisioning AP \"%s\" (open), "
                          "then open http://192.168.4.1/", (const char *)ap.ap.ssid);
#else
        ESP_LOGE(TAG, "no stored network and SoftAP fallback is disabled");
        return ESP_ERR_NOT_FOUND;
#endif
    }

    /* The radio-mutation task + its timers exist before esp_wifi_start(),
     * because the START event can arm the retry timer immediately. Priority 4
     * like httpd — under LVGL's 5, so neither a reconnect burst nor an AP
     * teardown can preempt a paint. 3 KB is enough for esp_wifi_set_mode(): it
     * waits on the driver, it does not compute. */
    const esp_timer_create_args_t retry_ta = { .callback = retry_timer_cb,
                                               .name = "netretry" };
    if (esp_timer_create(&retry_ta, &s_retry_timer) != ESP_OK)
        ESP_LOGE(TAG, "retry timer: creation failed — associations will not retry");
    const esp_timer_create_args_t ap_ta = { .callback = ap_timer_cb,
                                            .name = "apexpire" };
    if (esp_timer_create(&ap_ta, &s_ap_timer) != ESP_OK)
        ESP_LOGE(TAG, "ap expiry timer: creation failed — the SoftAP will stay up");
    const esp_timer_create_args_t watch_ta = { .callback = lease_watch_timer_cb,
                                               .name = "netlease" };
    if (esp_timer_create(&watch_ta, &s_watch_timer) != ESP_OK)
        ESP_LOGE(TAG, "lease watchdog timer: creation failed — a stalled association will not recover");
    const esp_timer_create_args_t nudge_ta = { .callback = lease_nudge_timer_cb,
                                               .name = "netnudge" };
    if (esp_timer_create(&nudge_ta, &s_nudge_timer) != ESP_OK)
        ESP_LOGE(TAG, "lease nudge timer: creation failed — the watchdog alone recovers a stalled lease");
    /* BF1 §2.2: the scan's one deadline timer — a deferral's 8 s, a retry's 2 s, a console
     * request's 15 s. The core holds all three and says which to arm, so one handle is enough;
     * without it a deferred scan never starts and a lost scan never ends in a line. */
    const esp_timer_create_args_t scan_ta = { .callback = scan_timer_cb, .name = "netscan" };
    if (esp_timer_create(&scan_ta, &s_scan_timer) != ESP_OK)
        ESP_LOGE(TAG, "scan timer: creation failed — a deferred scan will not start");
    orb_scan_core_init(&s_scan_core);

    /* WM (§2.4): the try's mutex and its 30 s one-shot, created HERE — before the net task
     * starts, before any handler or radio event can reach a try path, and before the httpd
     * serves the door. A boot that cannot create the mutex runs inert-by-design: every try
     * gate treats a NULL mutex as "no try possible" (the scan/join refusals, the GET's
     * zeroed idle answer), so the worst case is today's behaviour, not a crash. */
    s_wtry_mu = xSemaphoreCreateMutex();
    orb_wtry_init(&s_wtry);
    const esp_timer_create_args_t wtry_ta = { .callback = wtry_timer_cb, .name = "wifi-try" };
    if (esp_timer_create(&wtry_ta, &s_wtry_timer) != ESP_OK)
        ESP_LOGE(TAG, "wifi-try timer: creation failed — a try will settle only on its answer");
    s_net_q = xQueueCreate(8, sizeof(net_msg_t));
    /* 3 KB, unchanged since the file opened — and the serial door's verbs now run
     * here at that size ON PURPOSE. tz/name/mode are small nvs_set_str+commits,
     * the same call class NET_CMD_STORE_CREDS already proves at this depth.
     * RESET ALL's erase is the outlier needing the 8 KB the httpd ladder shields,
     * so the serial door defers the wipe to boot-top via
     * orb_net_apply_pending_factory_reset() rather than growing this stack: the
     * 2026-10-27 bench showed +1 KB here starves the SoftAP's driver allocations
     * (alloc eb fail → ieee80211_hostap_attach NULL-derefs) on an unprovisioned
     * boot, so every byte this task owns is spoken for.
     *
     * 4 KB since v1.8.2 (2026-11-16): at 3 KB a connected orb asked for its AP
     * (POST /api/v1/wifi/ap) overflowed this stack inside the promotion to APSTA and
     * panicked; v1.8.1 as shipped did it on Gold, on IDF 5.4.0 and 5.5.6 alike. The
     * extra 1 KB is paid by the static RX trim of the same release (6 -> 4, ~3.2 KB of
     * internal DMA RAM returned); 748 B was left after that open. §66 then removed the
     * open itself (the AP exists only in a setup boot), and the 4 KB stays as margin
     * for the setup boot's promotion and the rescue reboot that run here. */
    if (!s_net_q || xTaskCreate(net_task_loop, "orb_net", 4096, NULL, 4,
                                &s_net_task) != pdPASS) {
        /* Not fatal: without the queue the association retry simply stops
         * firing, which the log says plainly. The boot-path join below is
         * unaffected, so a correctly-configured orb still comes up. */
        ESP_LOGE(TAG, "radio task/queue: out of memory — retries and AP teardown disabled");
        s_net_q = NULL;
    }
    stage_probe("post-nettask");

    /* D4: the bounded sojourn, armed HERE and not in the provisioning branch
     * above. That branch runs before esp_timer_create() gives s_ap_timer a handle
     * and before the queue the expiry posts to exists, so arming there produced
     * "prov sojourn timer does not exist" and the session ran with no deadline at
     * all — invisible to every truth table in tools/host_tz_test.py, which pin the
     * predicate and cannot see the call site. Bench 2026-10-13. */
    if (sojourn_arms(s_prov_recovery_session, CONFIG_ORB_NET_PROV_SOJOURN_S)) {
        arm_oneshot(s_ap_timer, CONFIG_ORB_NET_PROV_SOJOURN_S, "prov sojourn");
        ESP_LOGW(TAG, "RECOVERY provisioning: credentials are stored but this boot "
                      "was forced into provisioning, so the AP gives up in %d s and "
                      "the stored network is retried",
                 CONFIG_ORB_NET_PROV_SOJOURN_S);
    }

    /* A clean-flash orb boots the provisioning AP, and the beacon's 752 B
     * management EB has nowhere to land: the measured internal DMA pool at this
     * point is dma_free=239, because the tile ring holds 2 x 18,640 B of it. The
     * driver returns null for the EB and ieee80211_hostap_attach dereferences it,
     * so the board panics before first-boot RF calibration is ever saved and
     * loops on every boot. Lend the ring across the start — the same loan
     * orb_sd_lock() makes for the card — and take it back the moment the driver
     * is up. The CO5300 keeps its own GRAM, so the glass holds the last frame
     * meanwhile and the page is re-sent on the return. Return the ring before the
     * error check: a stranded loan would freeze the dial for the whole boot. */
    const size_t ring_lease = s_provisioning ? display_dma_borrow() : 0;
    s_boot_join = !s_provisioning && s_net_q != NULL;   /* the JOIN below connects, not STA_START */
    /* BF1 §2.2.2: the same window, seen from the scan's side — the driver connects the pair in
     * flash as it starts, and a serial SCAN that lands inside it is the refusal BF1 is about. Both
     * endings of the join clear it (on_ip, and the STA_DISCONNECTED arm). */
    s_boot_connect_live = s_boot_join;
    const esp_err_t ws_err = esp_wifi_start();
    if (ring_lease) display_dma_return();
    ESP_RETURN_ON_ERROR(ws_err, TAG, "wifi_start");
    stage_probe("post-wifi_start");

    /* Radio stays awake: no modem sleep. The default WIFI_PS_MIN_MODEM parks the
     * receiver between beacon intervals, which measured ~200 ms round-trip on
     * this device (curl 0.171 s, ping 192-239 ms) — a config page that stutters
     * on every tap, and a scan that looks hung. The orb is wall-powered, so the
     * power that buys back is not a currency we are spending; the only cost is a
     * little heat inside the enclosure. Set once for the STA interface after
     * start so it covers both the connected and the APSTA provisioning paths.
     * Revisit (WIFI_PS_MIN_MODEM) if this ever ships on a battery. */
    ESP_RETURN_ON_ERROR(esp_wifi_set_ps(WIFI_PS_NONE), TAG, "set_ps");

    if (!s_provisioning && !net_post_join(ssid, pass, false)) {
        /* Queue missing (bring-up OOM): apply here so a correctly-configured
         * orb still reaches its network on first boot. */
        s_boot_join = false;
        const esp_err_t je = net_apply_sta_config(ssid, pass);
        if (je != ESP_OK) ESP_LOGW(TAG, "initial join failed: %s (will retry)",
                                   esp_err_to_name(je));
    }

    /* Warn, do not abort — the standing rule above the whole file: the display
     * is the product and a broken stage must not take its neighbours down.
     * The httpd start moved ABOVE esp_wifi_init (see the block there): the
     * radio's re-init churn steals the freed shield block and, per the
     * 2026-10-24 note, one failed attempt poisons the socket table for every
     * later one. Handlers read state at request time, so nothing downstream
     * depends on the old ordering. */

    /* The serial command door is open for the whole life of the app, on every boot and
     * in every state — not only a first-boot provisioning. A configured orb is exactly
     * the case that needs it: a hub with only a USB lead can still NAME it, SCAN the
     * air around it, switch it AP<->station, or factory-reset it, none of which reach it
     * over a LAN it may not be on. The reader blocks in select() until a line arrives, so
     * an orb whose console nobody touches pays nothing. Low priority, modest stack. */
    /* The serial command door is open for the whole life of the app, on every boot and
     * in every state — not only a first-boot provisioning. A configured orb is exactly
     * the case that needs it: a hub with only a USB lead can still NAME it, SCAN the
     * air around it, switch it AP<->station, or factory-reset it, none of which reach it
     * over a LAN it may not be on. The reader blocks in select() until a line arrives, so
     * an orb whose console nobody touches pays nothing. Low priority, modest stack.
     *
     * Stack comes from PSRAM, NOT the internal heap. This spawn runs right after
     * esp_wifi_start(), the single tightest point of the boot: the measured largest
     * internal block there is 3840 B (the post-wifi_start heap line), so a 4096 B
     * internal-stack xTaskCreate fails and the whole wired door dies —
     * "serial reader: out of memory" — silently taking PROV/NAME/SCAN/MODE/RESET with
     * it, which is how a board that only ever gets a USB lead (a clean flash that
     * booted into provisioning, a device off its LAN) becomes unrecoverable without a
     * reflash. The task only does select()/fgets on the console fd and hands the
     * line to the radio task (see s_serial_line): since 2026-10-27 it runs no
     * verb itself, because NAME, MODE and RESET write NVS,
     * and a flash op on a PSRAM stack is the esp_task_stack_is_sane_cache_disabled
     * abort, not a slow command. With the handoff the original claim holds again:
     * nothing here runs with the cache disabled, so a PSRAM stack is safe, and
     * CONFIG_FREERTOS_TASK_CREATE_ALLOW_EXT_MEM=y is what lets
     * xTaskCreateWithCaps route it there. (vTaskDelete(NULL) at the reader's exit does
     * not free a static-alloc stack, so provisioning's end leaks this one 4 KB PSRAM
     * buffer; the task is never respawned and PSRAM is 8 MB — cheaper than the door.) */
    /* O1-claim: the claim's state and its stored link, before the door can hand it a line. */
    static const orb_claim_hooks_t claim_hooks = {
        .leased = claim_leased, .post_store = claim_post_store, .post_load = claim_post_load,
        .post_done = claim_post_done, .linked = claim_linked,
        .owner_epoch = claim_owner_epoch, .owner_purge = claim_owner_purge,   /* BF §12 */
    };
    orb_claim_init(&claim_hooks);
    /* O3: Studio Mode and the check-in, after the link is loaded. A setup boot has no dial and
     * reboots soon: nothing calls the site from it but the claim. */
    static const orb_studio_hooks_t studio_hooks = {
        .leased = studio_leased, .post_nvs = studio_post_nvs,
    };
    orb_studio_init(&studio_hooks, s_setup_boot);
#if CONFIG_SPIRAM && CONFIG_FREERTOS_TASK_CREATE_ALLOW_EXT_MEM
    const bool reader_up = serial_mailbox_alloc() &&
        xTaskCreateWithCaps(prov_reader_task, "orbserial", 4096, NULL, 3, NULL,
                            MALLOC_CAP_SPIRAM) == pdPASS;
#else
    const bool reader_up = serial_mailbox_alloc() &&
        xTaskCreate(prov_reader_task, "orbserial", 4096, NULL, 3, NULL) == pdPASS;
#endif
    if (!reader_up)
        ESP_LOGE(TAG, "serial reader: out of memory — the serial command door is disabled");
    else
        ESP_LOGI(TAG, "serial door armed: PROV|NAME|SCAN|MODE|RESET|PING|CLAIM|FLASHING on the console");

    /* One line the hub greps to classify this board over the wire without a
     * reboot-probe. It is the same token PING returns, so a hub that missed boot can ask
     * for it later. State (a), a bare ESP32-S3, prints no such line because no gorb-os
     * app is running to print it — the hub infers (a) from a ROM that answers and a boot
     * banner that never comes. */
    ESP_LOGI(TAG, "GorbOS-STATE %s", orb_state_token());

    /* The same argument for the name. A board on a lead with no lease has no door the
     * hub can dial, and the serial command door only writes — so the name it holds was
     * unreadable from the cable, and a hub that never saw it online kept a blank card
     * for a board somebody had already named. The boot console is the one channel that
     * always runs. Printed only when named: an unnamed board prints nothing, which the
     * hub reads as no news rather than as a cleared name. */
    if (s_name[0] != '\0') {
        ESP_LOGI(TAG, "GorbOS-NAME %s", s_name);
    }
    return ESP_OK;
}

bool orb_net_is_up(void)
{
    return s_sta_up || s_provisioning;
}

bool orb_net_is_provisioning(void)
{
    return s_provisioning;
}

/* D2: request a provisioning boot. Sets the RTC intent word and returns true;
 * returns false and changes nothing when this build has no SoftAP to fall back
 * on, so a caller can report the refusal instead of rebooting into a dead end.
 *
 * It deliberately does NOT reboot. The caller owns the timing: a knob press must
 * let the panel show something first, and an HTTP caller must get its response
 * out before the connection dies — see reboot_timer_cb(), which defers for the
 * same reason. Nothing is written to flash: the whole point of D2 is that a
 * request which loses power before it boots disappears with the power. */
bool orb_net_request_provisioning(void)
{
#if CONFIG_ORB_NET_AP_FALLBACK
    s_prov_intent = PROV_INTENT_MAGIC;
    return true;
#else
    return false;
#endif
}

/* §66's gate, asked by app_main before anything expensive runs and before
 * orb_net_start(): would this boot take the setup branch? Read-only and side-effect
 * free — it peeks the RTC intent word (orb_net_start consumes it) and reads the one
 * key that decides it, so the two answers cannot disagree. */
bool orb_net_setup_boot(void)
{
#if CONFIG_ORB_NET_AP_FALLBACK
    if (prov_intent_armed(s_prov_intent)) return true;
    esp_err_t e = nvs_flash_init_partition(NET_NVS_PARTITION);
    if (e != ESP_OK) return true;            /* no readable credentials: setup */
    nvs_handle_t h;
    if (nvs_open_from_partition(NET_NVS_PARTITION, NET_NVS_NAMESPACE, NVS_READONLY, &h) != ESP_OK)
        return true;                         /* namespace never written: a fresh board */
    char ssid[NET_SSID_MAX + 1] = "";
    size_t sz = sizeof ssid;
    if (nvs_get_str(h, "ssid", ssid, &sz) != ESP_OK) ssid[0] = '\0';
    nvs_close(h);
    return ssid[0] == '\0';
#else
    return false;
#endif
}

/* The setup AP's SSID, from the same builder the radio uses. */
void orb_net_ap_ssid(char *out, size_t cap)
{
    wifi_config_t ap;
    ap_fill_config(&ap);
    snprintf(out, cap, "%s", (const char *)ap.ap.ssid);
}

int orb_net_setup_joined(char *ssid, size_t cap)
{
    const int ph = s_setup_boot && s_sta_up ? s_setup_phase : SETUP_PHASE_NONE;
    if (ssid && cap) snprintf(ssid, cap, "%s", ph ? s_setup_ssid : "");
    return ph;
}

const char *orb_net_ip_str(void)
{
    return s_ip;
}

/* OM F3 (F-D6): the station's own IPv4 as the gate sees it. The Studio Mode body builder
 * is what decides whether it may be sent (orb_studio_core_private_ipv4); this only copies. */
const char *orb_net_sta_ip(void)
{
    return s_ip;
}

bool orb_net_time_synced(void)
{
    return s_time_synced;
}

/* ---- K2 accessors (k2-4's pages) — every one goes through the gate's own lock,
 * and none of them decides anything: they read the core's list and answer the
 * core's state machine. */

bool orb_net_pair_on_glass(char code[7], char name[33], const char **kind)
{
    if (s_auth_mu == NULL) {          /* the httpd never came up: no card, nothing read */
        if (code) code[0] = '\0';
        if (name) name[0] = '\0';
        if (kind) *kind = "";
        return false;
    }
    uint8_t k = 0;
    xSemaphoreTake(s_auth_mu, portMAX_DELAY);
    const bool up = orb_auth_pair_on_glass(&s_auth, esp_timer_get_time() / 1000,
                                           code, name, &k);
    if (kind) *kind = up ? orb_auth_caller_word(k, s_auth.p_dev) : "";   /* v1.9.8: "computer" */
    xSemaphoreGive(s_auth_mu);
    /* The core fills both fields only on true (§its own doc): a page that asks on
     * no card gets the empty pair, not whatever the last card left in the buffer. */
    if (!up) {
        if (code) code[0] = '\0';
        if (name) name[0] = '\0';
    }
    return up;
}

void orb_net_pair_answer(bool yes)
{
    if (s_auth_mu == NULL) return;                 /* §9: no card can be on any glass */
    xSemaphoreTake(s_auth_mu, portMAX_DELAY);
    orb_auth_pair_answer(&s_auth, yes, esp_timer_get_time() / 1000);
    gate_store_dirty_locked();                     /* a full list at the cap ends it: that lands */
    xSemaphoreGive(s_auth_mu);
}

/* wm-design §2.3 and §3: the glass's own invite, and the one note an invited pairing leaves
 * behind. Like every accessor here these hold the gate's lock, read the monotonic clock the
 * routes stamp with, and decide nothing — whether an invite is live, whose it is, and whether a
 * note is up are the core's answers. Neither writes NVS: an invite is RAM only, so there is
 * nothing to store and nothing to forget on a reboot. */
bool orb_net_invite_glass(char hex[33])
{
    if (s_auth_mu == NULL) {          /* the httpd never came up: no core to mint from */
        hex[0] = '\0';
        return false;
    }
    xSemaphoreTake(s_auth_mu, portMAX_DELAY);
    const bool minted = orb_auth_invite_glass(&s_auth, esp_timer_get_time() / 1000, hex);
    xSemaphoreGive(s_auth_mu);
    if (!minted) hex[0] = '\0';       /* never what the last one left there */
    return minted;
}

bool orb_net_invite_glass_live(void)
{
    if (s_auth_mu == NULL) return false;
    xSemaphoreTake(s_auth_mu, portMAX_DELAY);
    const bool live = orb_auth_invite_glass_live(&s_auth, esp_timer_get_time() / 1000);
    xSemaphoreGive(s_auth_mu);
    return live;
}

void orb_net_invite_glass_cancel(void)
{
    if (s_auth_mu == NULL) return;
    xSemaphoreTake(s_auth_mu, portMAX_DELAY);
    orb_auth_invite_glass_cancel(&s_auth);         /* the glass's own, and only that one */
    xSemaphoreGive(s_auth_mu);
}

bool orb_net_paired_note_take(char name[33])
{
    if (s_auth_mu == NULL) { name[0] = '\0'; return false; }
    xSemaphoreTake(s_auth_mu, portMAX_DELAY);
    const bool up = orb_auth_paired_note_take(&s_auth, name);
    xSemaphoreGive(s_auth_mu);
    if (!up) name[0] = '\0';
    return up;
}

int orb_net_paired_count(void)
{
    if (s_auth_mu == NULL) return 0;
    xSemaphoreTake(s_auth_mu, portMAX_DELAY);
    const int n = s_auth.ncallers;
    xSemaphoreGive(s_auth_mu);
    return n;
}

/* Row i means the i-th used slot, in slot order — the same walk paired_json does,
 * so the page and the LAN list cannot disagree about what row 3 is.  Caller
 * holds s_auth_mu. */
static int paired_slot_locked(int i)
{
    if (i < 0) return -1;
    for (int slot = 0, seen = 0; slot < ORB_AUTH_MAX_CALLERS; slot++) {
        if (!s_auth.callers[slot].used) continue;
        if (seen++ == i) return slot;
    }
    return -1;
}

bool orb_net_paired_row(int i, char *name, size_t cap, const char **kind, uint32_t *last_use)
{
    if (name == NULL || cap == 0) return false;
    name[0] = '\0';
    if (kind) *kind = "";
    if (last_use) *last_use = 0;
    if (s_auth_mu == NULL) return false;
    xSemaphoreTake(s_auth_mu, portMAX_DELAY);
    const int slot = paired_slot_locked(i);
    if (slot >= 0) {
        strlcpy(name, s_auth.callers[slot].name, cap);
        if (kind) *kind = orb_auth_caller_word(s_auth.callers[slot].kind, s_auth.callers[slot].dev);
        if (last_use) *last_use = s_auth.callers[slot].last_use;
    }
    xSemaphoreGive(s_auth_mu);
    return slot >= 0;
}

bool orb_net_paired_remove_row(int i)
{
    if (s_auth_mu == NULL) return false;
    xSemaphoreTake(s_auth_mu, portMAX_DELAY);
    const int slot = paired_slot_locked(i);
    const bool gone = slot >= 0 && orb_auth_remove_index(&s_auth, slot);
    if (gone) gate_store_dirty_locked();           /* "removes and stores at once" */
    xSemaphoreGive(s_auth_mu);
    return gone;
}

/* ---- K2b's reset accessors (§3.4): the card's twin of the pairing one.  None of
 * them decides anything — the core's state machine does, and the only action here
 * is the one a confirmed press is allowed to have. */

/* Whether a factory reset is waiting on the glass, and whose card it is.  Both
 * facts are the core's: it records the requester's name and kind when the card
 * goes up, and it prunes the card against `now` before answering — so a card whose
 * 120 s ran out between two screens is off the glass here and unreachable over the
 * LAN in the same instant, and no page can keep offering an erase nobody can still
 * confirm.  A caller that left the list left the card too, which is why a name here
 * cannot go stale. */
bool orb_net_reset_on_glass(char name[33], const char **kind)
{
    if (name) name[0] = '\0';
    if (kind) *kind = "";
    if (s_auth_mu == NULL) return false;             /* the httpd never came up: no card */
    char who[ORB_AUTH_NAME_MAX + 1];
    uint8_t k = 0;
    xSemaphoreTake(s_auth_mu, portMAX_DELAY);
    const bool up = orb_auth_reset_on_glass(&s_auth, esp_timer_get_time() / 1000,
                                           who, &k) != ORB_RESET_NONE;
    xSemaphoreGive(s_auth_mu);
    /* The core fills both fields only on a card, as the pairing accessor beside it
     * does: a page that asked on no glass gets the empty pair, not the last card's
     * leftovers. */
    if (up) {
        if (name) strlcpy(name, who, 33);
        if (kind) *kind = orb_auth_kind_name(k);
    }
    return up;
}

/* The knob's answer, posted from the poll task.  The core decides whether this
 * press is the one that counts; this is the only place allowed to take a
 * confirmed card to net_reset_confirmed(), and the reset route that put the card
 * up never reaches that far — that is §3.4's wall, and it holds because the two
 * are separate functions with nothing in common but the word `reset`.  The lock
 * goes back before the intent is recorded: that path logs, notes the clean reboot
 * and arms a timer, with the glass waiting on the same lock. */
bool orb_net_reset_answer(bool yes)
{
    if (s_auth_mu == NULL) return false;
    xSemaphoreTake(s_auth_mu, portMAX_DELAY);
    const bool confirmed = orb_auth_reset_answer(&s_auth, yes, esp_timer_get_time() / 1000) == 1;
    xSemaphoreGive(s_auth_mu);
    if (confirmed) net_reset_confirmed();
    return confirmed;
}

/* v1.9.16: the dial's FACTORY RESET row. The menu asked its two physical presses; what follows
 * is exactly the knob card's yes, so the boot names the same door ("a factory reset confirmed on
 * the knob") and the erase is the boot top's, never this task's. */
void orb_net_factory_reset_local(void)
{
    ESP_LOGW(TAG, "factory: asked on the dial's FACTORY RESET row");
    net_reset_confirmed();
}

/* Either card is a card: the poll's cheap question before it asks which one, so
 * the knob stops meaning "next row" for as long as a card owns the glass.  One
 * lock, both questions — the same two answers the accessors give separately. */
bool orb_net_card_on_glass(void)
{
    char code[7], who[ORB_AUTH_NAME_MAX + 1];
    uint8_t kind;
    bool glass = false;

    if (s_auth_mu == NULL) return false;
    xSemaphoreTake(s_auth_mu, portMAX_DELAY);
    const int64_t ms = esp_timer_get_time() / 1000;
    if (orb_auth_pair_on_glass(&s_auth, ms, code, who, &kind) ||
        orb_auth_reset_on_glass(&s_auth, ms, who, &kind) != ORB_RESET_NONE)
        glass = true;
    xSemaphoreGive(s_auth_mu);
    return glass;
}

/* The address to type when mDNS is not on the path: the station IP once there is
 * one, the setup AP's fixed address while it broadcasts, and nothing while the orb
 * is on no network at all — an empty string, so a caller prints no URL rather than
 * a confident wrong one (§3.4).  A static buffer, like the accessor above it. */
const char *orb_net_page_url(void)
{
    EXT_RAM_BSS_ATTR static char url[48];   /* PSRAM (F2): a printed string, CPU-only */
    if (s_ip[0] == '\0' && !s_ap_up) return "";
    snprintf(url, sizeof url, "http://%s/", s_ip[0] != '\0' ? s_ip : NET_GATE_AP_IP);
    return url;
}

/* WM (§2.4): "did the orb move networks?" — the one-shot read for wm-3's glass card,
 * spelled as a take because a fact twice told is a story: TRUE only for the caller
 * that spends a finished try's moved flag, and the ip (when given) is the address the
 * lease vouched for. The state machine itself never moves. */
bool orb_net_wifi_moved_take(char ip[16])
{
    if (ip) ip[0] = '\0';
    if (!s_wtry_mu) return false;
    bool moved;
    xSemaphoreTake(s_wtry_mu, portMAX_DELAY);
    moved = orb_wtry_moved_take(&s_wtry, ip);
    xSemaphoreGive(s_wtry_mu);
    return moved;
}

#else /* !CONFIG_ORB_NET_ENABLE */

esp_err_t orb_net_start(void)
{
    ESP_LOGI(TAG, "networking disabled (CONFIG_ORB_NET_ENABLE=n); clock only");
    return ESP_OK;
}

bool orb_net_is_up(void) { return false; }

bool orb_net_is_provisioning(void) { return false; }

bool orb_net_setup_boot(void) { return false; }    /* no SoftAP in a disabled build */

void orb_net_ap_ssid(char *out, size_t cap) { if (cap) out[0] = '\0'; }
int orb_net_setup_joined(char *ssid, size_t cap) { if (ssid && cap) ssid[0] = '\0'; return 0; }

/* D2's setter, disabled build: there is no SoftAP to force, so this refuses the way
 * the enabled build refuses when ORB_NET_AP_FALLBACK=n. Without the stub any caller
 * fails to link the moment ORB_NET_ENABLE flips off, which is the one configuration
 * this file's own guards are written to survive. */
bool orb_net_request_provisioning(void) { return false; }

const char *orb_net_ip_str(void) { return ""; }

const char *orb_net_sta_ip(void) { return ""; }

bool orb_net_time_synced(void) { return false; }

/* Zone accessors, disabled build: the menu must still compile and must not offer
 * a picker over an empty table, so count 0 is the honest answer rather than a
 * fake UTC row the dial would let you "select" into nowhere. */
int orb_net_tz_count(void) { return 0; }
const char *orb_net_tz_key(int i) { (void)i; return ""; }
const char *orb_net_tz_label(int i) { (void)i; return ""; }
const char *orb_net_tz_current(void) { return ""; }
int orb_net_tz_current_index(void) { return -1; }
/* No zone machinery in a disabled build: UTC is the only honest answer, and
 * ESP_OK keeps the broker's tz_offset entry a plain pass-through. */
esp_err_t orb_net_tz_offset(time_t when, int32_t *offset_min)
{
    (void)when;
    if (!offset_min) return ESP_ERR_INVALID_ARG;
    *offset_min = 0;
    return ESP_OK;
}

/* Name accessors, disabled build: "" is the honest answer. The limit is a literal
 * 32 because NET_NAME_MAX is defined inside the enabled half of this file, so it
 * is not visible here — the one place in this feature where the two builds state
 * the same number twice. device_contract_test.go pins it against orbfleet.MaxName
 * and against the string in the enabled half, which is what keeps the duplication
 * from drifting. */
const char *orb_net_name(void) { return ""; }
int orb_net_name_max(void) { return 32; }
esp_err_t orb_net_name_set(const char *name) { return name ? ESP_ERR_NOT_SUPPORTED : ESP_ERR_INVALID_ARG; }
void orb_net_forget_network_on_radio(void) {}

/* K2 accessors, disabled build: nothing is paired on a board that cannot answer
 * for itself, and the pages that ask get the honest zero — an empty list, no
 * card, no URL. Same shapes so k2-4 compiles either way. */
bool orb_net_pair_on_glass(char code[7], char name[33], const char **kind)
{
    if (code) code[0] = '\0';
    if (name) name[0] = '\0';
    if (kind) *kind = "";
    return false;
}
void orb_net_pair_answer(bool yes) { (void)yes; }
int orb_net_paired_count(void) { return 0; }
bool orb_net_paired_row(int i, char *name, size_t cap, const char **kind, uint32_t *last_use)
{
    (void)i;
    if (name && cap) name[0] = '\0';
    if (kind) *kind = "";
    if (last_use) *last_use = 0;
    return false;
}
bool orb_net_paired_remove_row(int i) { (void)i; return false; }

/* K2b's reset accessors, disabled build: no card is on a glass this build can put
 * one there, nothing answers, and there is no address to print.  Same shapes, so
 * the menu compiles either way — which is the whole point of the guards. */
bool orb_net_reset_on_glass(char name[33], const char **kind)
{
    if (name) name[0] = '\0';
    if (kind) *kind = "";
    return false;
}
bool orb_net_reset_answer(bool yes) { (void)yes; return false; }
void orb_net_factory_reset_local(void) { ESP_LOGW(TAG, "factory: no network build, no reset path"); }

/* wm-design §2.3's invite accessors, disabled build: no core to mint from, no note to read, and
 * a menu that compiles either way — the same reason the two blocks above exist. */
bool orb_net_invite_glass(char hex[33]) { if (hex) hex[0] = '\0'; return false; }
bool orb_net_invite_glass_live(void) { return false; }
void orb_net_invite_glass_cancel(void) { }
bool orb_net_paired_note_take(char name[33]) { if (name) name[0] = '\0'; return false; }
bool orb_net_wifi_moved_take(char ip[16]) { if (ip) ip[0] = '\0'; return false; }
bool orb_net_card_on_glass(void) { return false; }
const char *orb_net_page_url(void) { return ""; }

#endif /* CONFIG_ORB_NET_ENABLE */
