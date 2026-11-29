/*
 * main/app/orb_app_install.h — the app installer (plan P4, §2/§3.2/D9).
 *
 * The one implementation of "put this .orbapp on the dial", reached through an
 * orb_jobs posting from the /apps page's install button, so the page and any
 * later dial picker cannot disagree about whether the multi-second card-to-flash
 * copy runs on a task allowed to take the card lock. It mirrors
 * orb_theme_install_bundle() (orb_theme.c:1456): resolve, re-verify identity inside the
 * card lock, checksum the WHOLE payload OFF the card before the first flash
 * write, copy the geometry into the app's slot, read it back and CRC it THERE,
 * and only then write the slot header — the single thing that makes a slot live
 * (D9). A copy torn by a power cut or a pulled card has no header, so its slot
 * reads as an ABSENT app, never as corrupt art.
 *
 * The apps partition (partitions.csv, offset 0xF30000 size 0xD0000 since §43) holds,
 * per app, ONE slot of a header sector (written last) plus a geometry blob. It
 * holds NO pixels and never will: ruling D21 (§0.9) voided the container's art
 * claim, so art_size is always 0 and art_slot always -1 — the bank machinery
 * that P4 wired art-light stays for the compiled tier's banked clock and is
 * dead code for every card row until a container's payload is code (P6/P7).
 * The re-sliced assets install targets this header once described are
 * withdrawn (D21/D26); nothing here erases or maps a bank.
 *
 * Identity, the cap and the quota are the installer's three gates, all applied
 * BEFORE the first erase so a refusal costs a sentence, not a slot. Grants are
 * NOT the installer's to write (D19): the installer fills orb_app_t.caps from
 * the manifest, never from a scan row and never a stored grant word, so an
 * absent or stale orb.grants can only ever under-grant. P4a's two owner doors
 * in this file (uninstall, the fault clear) still never WRITE a grant — uninstall only
 * ERASES the removed row's owner words through orb_svc_forget_row(), and a
 * fresh install wipes a reused slot's stale ones for the same reason.
 *
 * install_decide() — the pure decision — is lifted verbatim by
 * tools/host_orbapp_install_test.py the way host_orbapp_scan_test.py lifts
 * row_decide(); the ordering of the device-only side effects is pinned by that
 * suite's structural lint, the way host_sd_test.py's arena lint pins
 * orb_theme.c's free/publish order.
 */
#ifndef ORB_APP_INSTALL_H
#define ORB_APP_INSTALL_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "esp_err.h"
#include "orb_app.h"              /* orb_app_t, ORB_APP_CAP — the resident slot */
#include "orb_app_manifest.h"     /* orbapp_hdr_t, the caps/settings caps */

#ifdef __cplusplus
extern "C" {
#endif

/* The apps partition's internal layout — how the owner's approved row is used,
 * not a table change. Sector-granular (D6): every region starts and is sized on
 * a 4 KB boundary so an erase never suspends the cache across a live read, and
 * the geometry read back CRCs whole sectors as the writer emitted them. */
#define APPS_PARTITION_NAME  "apps"                       /* partitions.csv label */
#define APPS_SECTOR          0x1000u                      /* NOR erase granularity */
#define APPS_SLOT_HDR_BYTES  0x1000u                      /* one header sector, written last */
/* The payload one slot holds after its header: manifest, settings, geometry and the
 * wasm module (§43). It was ORBAPP_GEOM_BYTES_MAX (256 KB) while the ledger was sized
 * for geometry blobs no shipped app carries; the apps as built use 20-40 KB, so a
 * slot is 100 KB and the eight of them are partitions.csv's 0xD0000. The manifest's
 * own geometry ceiling stays a format bound; this is the installer's. */
#define APPS_SLOT_GEOM_CAP   0x00019000u                  /* 100 KB */
#define APPS_SLOT_STRIDE     (APPS_SLOT_HDR_BYTES + APPS_SLOT_GEOM_CAP)  /* 0x1A000 */
#define APPS_N_SLOTS         ORB_APP_CAP                  /* B5: 8 slots, one per app */

/* install_decide()'s inputs: the slot state the caller read under the lock, plus
 * the unpacked declared-settings table (the header carries n_settings but not the
 * per-row TYPES, and the quota prices a STRING at its 32-byte descriptor, an
 * int/enum/toggle at the 4 bytes NVS stores — so the gate needs the real rows).
 * Value-only so the host suite builds one on the stack. */
typedef struct {
    bool     slot_used[APPS_N_SLOTS];    /* each slot's header read valid */
    uint32_t slot_serial[APPS_N_SLOTS];  /* its header's serial, 0 when unused */
    int      existing_slot;              /* slot already holding this slug, or -1 */
    int      installed_count;            /* distinct installed apps (B5 tally) */
    const orb_setting_desc_t *settings;  /* unpacked declared settings, or NULL */
    int      n_settings;                 /* rows in it, <= ORBAPP_SETTINGS_MAX */
} orbapp_install_slots_t;


/* install_decide()'s verdict. */
typedef struct {
    bool        accept;          /* false → refuse; .why names it */
    int         slot;            /* slot to write, 0..APPS_N_SLOTS-1; -1 refused */
    bool        reinstall;       /* slug already installed → reuse its slot */
    uint32_t    serial;          /* prior+1 on a first install, kept on reuse */
    uint32_t    cfg_worst;       /* declared-settings worst-case NVS bytes */
    char        why[128];        /* refusal sentence, "" when accept */
} orbapp_install_verdict_t;

/* The pure decision over a header the reader already accepted. Never touches a
 * partition, an fd, or NVS. */
bool install_decide(const orbapp_hdr_t *h, const orbapp_install_slots_t *sl,
                    orbapp_install_verdict_t *v);

/* v1.9.8: the build a slot held before an install over it, as its registry row says
 * (the D37/S6 identity tuple). known false = no row to say. */
typedef struct {
    bool     known;
    uint32_t geom_crc;
    uint32_t code_crc;
    uint32_t code_size;
    uint32_t editor_crc;
    char     version[ORBAPP_VERSION_MAX];
} orbapp_build_t;

/* True when `h` is a different build from `was` (or `was` is unknown): the install
 * then clears the slot's fault record (orb_svc_clear_faults). PURE. */
bool install_new_build(const orbapp_build_t *was, const orbapp_hdr_t *h);

/* M1f: the first n bytes of a card app file as the scan reads them, decrypted when the
 * file is a paid app's encrypted copy (*plain_size then its plaintext length, else 0).
 * The caller holds the card lock (the walk's callback). -1 with *why (the orb.lic.card-*
 * words) for an encrypted file this orb cannot read. */
int orb_app_card_head(int fd, const char *stem, void *hdr, size_t n, uint32_t *plain_size,
                      const char **why);

/* Install /sd/apps/<stem>.orbapp. Worker task only. On success the app is
 * resident: slot header live, caps/settings in the registry. On failure the slot
 * is headerless (reads absent) and `why` carries the row's sentence. */
esp_err_t orb_app_install(const char *stem, char *why, size_t whysz);

/** Rebuild the registry's card table from the apps-partition slots, on the boot
 *  ladder. Call once, after orb_app_scan_init() and BEFORE orb_svc_init(), so the
 *  broker preloads a grant word for every installed card app and masks it against
 *  the caps the slot's header declares (D19: the header is the only grant source,
 *  and an absent slot is an absent app, never a corrupt one). Reads only the
 *  partition — no card, no lock. A slot whose header fails to parse, or whose
 *  settings table will not unpack, is SKIPPED (reads absent) rather than installed
 *  half-valid. Returns the number of apps resolved. */
int orb_app_install_resolve_boot(void);

/* ==ANSWER-HDR-BEGIN== i6-1 F7: the install door waits a bounded moment for the
 * job's FIRST decision and answers with it. tools/host_app_install_answer_test.py
 * lifts this block verbatim between the markers and rewrites the bound to a
 * test-sized wait. */

/* What the job had decided by the time the door's wait ended. */
typedef enum {
    ORB_APP_ANS_PENDING = 0,  /* no decision inside the wait: the job runs on */
    ORB_APP_ANS_COPYING,      /* every check passed; the slot copy is about to start */
    ORB_APP_ANS_CONFIRMING,   /* the knob card is going up (K1-3's LAN downgrade ask) */
    ORB_APP_ANS_REFUSED,      /* refused before anything was erased */
} orb_app_ans_state_t;

typedef struct {
    orb_app_ans_state_t state;
    const char *code;                 /* REFUSED: a static code word (table below); else NULL */
    int         http;                 /* REFUSED: the status number (403, 404, …) */
    char        why[128];             /* REFUSED: the ladder's sentence, verbatim (s_try_why's text) */
    char        version[ORBAPP_VERSION_MAX]; /* same_version: the incoming stamp; CONFIRMING: "to" */
    char        from[ORBAPP_VERSION_MAX];    /* CONFIRMING: the installed stamp */
    char        verdict[12];          /* code "signature": "unsigned" | "damaged" | "tampered" */
} orb_app_answer_t;

#define ORB_APP_ANSWER_WAIT_MS 3000   /* the door's bound; see the spec's Notes */

/* Queue an install onto the worker and wait up to wait_ms for its first decision,
 * written into *ans (state PENDING when none came). ESP_ERR_INVALID_STATE when one
 * job is outstanding; ESP_ERR_NO_MEM when the queue refused; ESP_ERR_INVALID_ARG
 * for a bad stem — ans is untouched on all three. defer holds back the reboot a
 * code install ends in: the stem joins the restart-owed list instead, so a hub
 * updating several apps copies them all and restarts the orb once (owner,
 * 2026-11-09). An install that does not defer reboots when anything is owed.
 * ans may be NULL (post and go). */
esp_err_t orb_app_install_post(const char *stem, bool defer,
                               orb_app_answer_t *ans, uint32_t wait_ms);

/* The code word of the last failed install (empty after a success or a fresh
 * post), beside orb_app_install_try_stem()/_try_why(). */
const char *orb_app_install_try_error(void);

/* Render an answer as h_apps_install's reply: writes the full status line (e.g.
 * "403 Forbidden") into status and the JSON body into body. Pure: no globals,
 * host-testable. Returns the body length, or -1 when bodysz is too small (the
 * caller then answers a fixed 500 body). */
int orb_app_answer_reply(const orb_app_answer_t *a, const char *stem,
                         char *status, size_t statussz, char *body, size_t bodysz);
/* ==ANSWER-HDR-END== */

/* The stems installed with defer since this boot, waiting on a restart to load:
 * up to `max` of them into `out`, and the count owed. A reboot clears the list. */
int orb_app_install_owed(const char **out, int max);

/* The last install attempted and the sentence it failed with, for the /apps
 * refresh to show the same words the dial would. */
const char *orb_app_install_try_stem(void);
const char *orb_app_install_try_why(void);

/** §63 2b: load one installed row's module back from its flash slot, so a row that
 *  ARRIVED while the dial was running can be built and put on the glass. It is the
 *  boot ladder's own load rung (the slot base, the header parse, the CRC verify and
 *  the engine hand-over all live in orb_app_install.c) with the partition it uses,
 *  opened for the live landing's callback: ESP_OK when the engine now holds the
 *  module (already resident counts), and `why` says what refused when it did not.
 *  Call on the LVGL task or the install worker, never on the httpd task. */
esp_err_t orb_app_install_load_row(orb_app_t *row, char *why, size_t whysz);

/* ---- P4a: the owner's doors — uninstall and the fault clear ------------------------
 * An app is installed or it is not (§43.3): there is no enable door. Both doors take
 * the app's SLUG (not a card stem — an installed app has left the card; its identity
 * is the header's slug, which is FATFS-safe by the reader's own rule, so it passes
 * orb_sd_name_ok too), and both refuse while a card job owns the queue.
 *
 * Uninstall: a row on the glass is UNINSTALLABLE — the door first asks the router
 * for the NEXT app in the carousel order (task-safe, applied on the LVGL poll; §63
 * moved the destination off home, and home is the answer only when there is no
 * neighbour to name) and waits, bounded,
 * for the switch to land, so the knob never holds a row that vanishes under it
 * (D38). Then: erase the slot's HEADER sector first — from that byte the D9
 * rule makes it no app at all — then forget the row's owner words (grants,
 * faults, settings) and its secrets, then free the registry entry, so a later
 * install of the same app is a fresh provisioning. A power cut after the erase
 * costs an app the owner had already ordered gone and grants nothing: the next
 * fresh install wipes the leftover words anyway. The blob bytes stay behind,
 * unreferenced, until the slot's next copy_prefix erases them. The card is never
 * touched: the owner's /sd/apps file stays exactly where it was, ready to
 * reinstall from. */
esp_err_t orb_app_uninstall(const char *slug, char *why, size_t whysz);

/* Clear: one app's fault record, compiled tier included — the door ON cannot
 * be for a built-in. Enable revives a failed CARD app (its is_card/installed
 * gates a quarantined built-in fails), so a boot-faulted menu had only RESET
 * ALL — which also wipes WiFi. This clears the broker's fault word and mirrors
 * it into RAM, touching nothing else; a built-in app rebuilds into the carousel
 * on the next reboot (re-running its init off this task is the widget race the
 * input rules forbid). Card apps are accepted too: a clear without an uninstall. */
esp_err_t orb_app_clear_faults(const char *slug, char *why, size_t whysz);


/** Boot ladder, AFTER orb_svc_init() and BEFORE orb_app_init_all()
 *  (P7.4): read every ENABLED wasm-kind row's module back from its flash slot,
 *  CRC it against the header word the installer wrote, and hand it to the engine.
 *  Disabled and C2-quarantined rows are never read — an app off at the toggle
 *  must not cost its D27 memory or a runtime. A refused read-back drops that row
 *  exactly as init_all already drops an app whose init refuses; the boot stands. */
void orb_app_install_apply_code(void);

/* ---- uploading an .orbapp FROM the browser TO the card (P4) ------------------
 *
 * The owner's card socket is unreachable from a laptop that is not the one the
 * file was baked on, and the install button can only act on a file already in
 * /sd/apps. This is the missing first step: the /apps page streams the container
 * bytes in, and they land in <apps dir>/upload.part. The scratch deliberately does
 * NOT carry ORB_APP_EXT, so orb_files_walk never lists it and the install can never
 * select a half-arrived file (orb_theme_upload's rule, orb_theme.h:326).
 *
 * Chunked, not buffered: a FORMAT 1 app is header+settings+geometry+art and the
 * httpd worker has no business holding that in RAM. Nothing is verified — and
 * nothing can be, because the container's own bytes decide its name — until the
 * last byte has arrived. Then, exactly as the theme upload: re-open the .part and
 * run the reader's FULL ladder (parse, identity with the derived <slug>.orbapp
 * stem, file layout) and the payload CRCs OFF the card, and only a file that
 * survives all of it is rename()d into <slug>.orbapp. A half-uploaded or damaged
 * container is deleted, never left to be listed as an app that cannot load.
 *
 * The destination name is never a client argument: it is the header's OWN slug
 * (already validated by orbapp_check_header to be FATFS-safe and equal the stem),
 * so no ?name= reaches a path. ?overwrite=1 is the only client decision, and it
 * only governs whether a verified file replaces a DIFFERENT app already filed
 * under the same slug. Duplicate policy: an existing file is "unchanged" only when it is
 * BYTE-IDENTICAL to the one that arrived — same size and every byte — and then the scratch
 * is dropped and orb_app_upload_end returns ORB_APP_UPLOAD_KEPT (nothing was written; the
 * card already holds exactly these bytes). The header's identity tuple is a cheap first
 * test only: a mismatch is already "different" without reading the old bytes, but a match
 * must still pass the byte comparison, because the tuple cannot see a K1 signature trailer
 * or any byte the region CRCs do not cover (bench F3: an unsigned container and its signed
 * twin of the same stamp compared equal and the signed bytes were silently dropped). A
 * DIFFERENT file under an existing slug is refused with ORB_APP_UPLOAD_E_DUP unless
 * overwrite=1 replaces it.
 *
 * One upload at a time, holding the one card lock for its whole duration — so
 * orb_app_scan() reports busy instead of blocking the httpd task behind a
 * multi-second card write (the reason orb_theme_scan has the same gate). */
typedef struct orb_app_up orb_app_up_t;

/* D37 (§5.2): read one app's EDITOR region back off the card. The firmware never
 * installs these bytes and never executes them, so this is the only door that
 * reaches them, and it is read-only by construction: it opens the container the
 * same verified way an install does, checks the region's CRC over the bytes it
 * streams, and hands the caller the ZIP's opening sector.
 *
 * `chunk(NULL, total, ctx)` is called first so the caller can frame the response
 * before any byte moves, exactly as orb_app_up_progress's first call lets the
 * upload page set its bar — and with the region's length in `n`, because a
 * response that lies about Content-Length is no framing at all (the bench found
 * exactly that on 2026-10-27: a sink that filled its length after the framing
 * call shipped `Content-Length: 0` and curl truncated the body to nothing). The
 * framing call is the only one with NULL bytes; every data call then repeats as
 * `chunk(bytes, n, ctx)` over the region,
 * each n at most ORB_APP_EDITOR_CHUNK, and the caller returns ESP_FAIL to stop —
 * a browser that closed the tab mid-region is ordinary here, not damage. The
 * checksum is verified as it streams, so a refusal can name the offset it died
 * at; the region's CRC covers the whole thing, so a torn copy cannot be served
 * one sector at a time and read as sound.
 *
 * Returns ESP_ERR_NOT_FOUND with `*why` naming the reason a card row has no
 * editor to serve (no card, no such app, an app that ships none), ESP_ERR_INVALID
 * STATE when a store holds the lock, and ESP_FAIL when the region's own bytes
 * refused to arrive or to match. `*total` is the region's length whenever the
 * header was readable, zero otherwise. */
#define ORB_APP_EDITOR_CHUNK 1460u
typedef esp_err_t (*orb_app_editor_chunk_t)(const uint8_t *bytes, size_t n, void *ctx);
esp_err_t orb_app_editor_read(const char *stem, orb_app_editor_chunk_t chunk, void *ctx,
                              uint32_t *total, const char **why);

#define ORB_APP_REGION_PIECE 32768u
/* G5 (gal5-design §3.3): one piece of an installed build's editor region, under one card lock.
 * Opens /sd/apps/<slug>.orbapp by its validated path, re-runs the header ladder, and refuses
 * a card file whose editor_crc is not `editor_crc` (the installed row's) — so every piece is
 * of the build that was installed, and a file swapped between two pieces stops the stream.
 * n == 0 only reports the region's size. The lock covers open, header, one pread of at most
 * ORB_APP_REGION_PIECE bytes, and close: never a network send. */
esp_err_t orb_app_region_pread(const char *slug, uint32_t editor_crc, uint32_t off, void *dst,
                               uint32_t n, uint32_t *region_size, const char **why);

/* The writer's real ceilings, not an invented cap: geometry + header block and
 * the alignment gap. D21 (§0.9) retired the art term — a container that carries
 * art bytes is refused by the reader, so the largest file that can legally exist
 * is header + settings + geometry, padded to the payload sector. A bigger body
 * is refused on Content-Length, before a byte of it reaches the card.
 *
 * D37 adds ONE term and it is the editor region, at its own cap rather than at the
 * slot's: the region never installs, so it never prices a slot, and the installed
 * bill above is unchanged at 393,216 B. This number is the largest FILE that can
 * legally exist, which is now the installed prefix plus 2 MiB of authoring bytes
 * plus the sector gap ahead of them — 393,216 + 2,097,152 + 4,096 rounded to the
 * writer's own worst-case layout. Measured rather than guessed: the writer emits
 * the region at editor_offset(code_off, code_size), so at most one sector of
 * padding separates the two, and the region's cap is ORBAPP_EDITOR_MAX. */
/* K1-3 grew this by the largest signature trailer a signed container can carry:
 * TRAILER_MAX (docs/signing.md §3) — a 4-record RSA block, 1700 B, the same
 * bound orb_sig.c and tools/orbsign.py price. The trailer sits after the editor
 * region and never installs, so it raises the largest legal FILE exactly as the
 * editor region did, and the slot's bill is untouched. */
#define ORB_APP_UPLOAD_MAX  (ORBAPP_GEOM_BYTES_MAX + 0x20000u + \
                             ORBAPP_EDITOR_MAX + 0x1000u + 1700u)

esp_err_t orb_app_upload_begin(orb_app_up_t **out);
esp_err_t orb_app_upload_data(orb_app_up_t *u, const void *buf, size_t n);
/* A distinct code so the page can offer overwrite on a name collision and re-send
 * with ?overwrite=1, and show a plain re-package message for every other refusal.
 * Chosen above the ESP common-error range so it cannot collide with an esp_err_t
 * the transport already assigns a meaning to (orb_theme.h:353's rule). */
#define ORB_APP_UPLOAD_E_DUP  ((esp_err_t)0x0101F3)
/* The card already holds EXACTLY these bytes under that name (same size, every byte
 * equal): nothing was written and the scratch was dropped. A success, not a refusal —
 * the owner's re-send of an unchanged file is idempotent — but distinct from ESP_OK so
 * h_app_upload can say "unchanged":true and the caller learns no bytes moved. Bench F3
 * (2026-11-19): an unsigned container and its signed twin share a header, so the old
 * identity-tuple test called the pair identical and kept the old file; "unchanged" now
 * means byte-identical, and only this code returns it. */
#define ORB_APP_UPLOAD_KEPT   ((esp_err_t)0x0101F4)
esp_err_t orb_app_upload_end(orb_app_up_t **u, bool overwrite, const char **why);
void      orb_app_upload_cancel(orb_app_up_t **u);

/* The first n bytes the open upload has written, read back off the card while it is still
 * open (Studio's staged-header check reads the container's own slug and version before
 * anything is filed). The scratch is synced first: FatFs writes a file's size into its
 * directory entry only at f_sync/f_close, so a second open of an unsynced scratch reads
 * the size its O_TRUNC create left, 0 B — the v1.9.7 bench's "The site's app file could
 * not be read" on a good container (Bronze, 2026-11-28). ESP_ERR_INVALID_STATE: not the
 * open upload; ESP_ERR_INVALID_SIZE: fewer than n bytes written; ESP_FAIL: the card did
 * not give them back. */
esp_err_t orb_app_upload_head(orb_app_up_t *u, void *buf, size_t n);

/* True while an upload owns the card, so orb_app_scan() and the status endpoint can
 * answer instead of blocking the httpd worker behind the write. */
bool orb_app_upload_busy(void);

/* D36 (§0.11): the firmware ships no apps. The clock and the HSB editor arrive
 * like every other app: the hub seeds their .orbapp files onto the card, and
 * the ordinary doors above install them. There is no in-image container, no
 * boot provisioning rung, and no Restore-from-firmware door. */

/* The raw ladder over an in-memory container: verify, decide, erase, copy, read
 * back, header last, upsert. Caller owns no card lock. The generic front stays
 * for the sentinel and any future in-image source; no shipped caller remains
 * since D36, deliberately. */
esp_err_t orb_app_install_image(const uint8_t *img, size_t len, char *why, size_t whysz);

#ifdef __cplusplus
}
#endif
#endif /* ORB_APP_INSTALL_H */
