# The log door shows the kept downgrades and the last restart; an install gives its RAM back

## Goal

Two of bench finding F8's items (integration-16cdceba on Bronze, 2026-11-19):

- **Item 2.** After a reboot `/api/v1/log` no longer has the downgrade line; only the NVS copy
  printed at boot does (on the console). Cause: K1 decision 10 keeps the last four downgrades in
  NVS (`orb.sig`/`downlog`) and `orb_sigstore_print_downlog()` prints them once at boot
  (`main/main.c` ~335), into the log ring — but the ring is 2 KB (`ORB_LOG_BYTES`,
  `main/util/orb_log.h`) and `h_log` (`main/net/orb_net.c` ~6933) shows its newest 1 KB, so the
  boot ladder rolls the lines out within seconds. Fix: `h_log` reads the kept history from NVS on
  every request and prints it, and step i6-3's last-restart line, as header lines above the tail.
- **Item 3.** "For a while after an install, signed reads get connection resets even when nothing
  reboots." The lead found one definite cause by reading: `orb_app_install.c`'s read buffer
  `s_chunk` (`ensure_chunk()`, ~243: up to 4 KB of **internal** RAM) is allocated by the first LAN
  install and is never freed again — only the boot resolver frees it (~1510). The bench measured
  steady-state internal heap at 6–8 KB with a largest block of 3.3–3.8 KB, so one install can take
  half of what lwIP and the K2 gate allocate from until the next reboot. Fix: every install entry
  releases the buffer when it returns, on every path.

## Read first

- `main/sign/orb_sigstore.c` ~30–200 (the downlog blob: `dl_parse`, `dl_serialize`,
  `orb_sigstore_downlog`, `orb_sigstore_print_downlog`) and `orb_sigstore.h`.
- `main/net/orb_net.c` `h_log` (~6915–6955) and its route guard (`CONFIG_ORB_DEBUG_HTTP`).
- `main/util/orb_log.c` / `.h` (the ring, `orb_log_tail`, `orb_log_dropped`).
- `main/util/orb_restart.h` (step i6-3): `orb_restart_last()`.
- `main/app/orb_app_install.c`: `s_chunk`, `ensure_chunk` (~234–252), its users
  (`verify_payload`, `copy_prefix`, `verify_slot_geom`, `sig_gate`), the three entry points
  `orb_app_install`, `orb_app_install_image`, `install_job` (~1117–1290), and the boot resolver's
  release (~1507–1511).
- `tools/host_orbapp_install_test.py` ~750–760 and its mutation strings: pinned texts in
  `orb_app_install.c` that must stay byte-identical (e.g. `install_from_stem(stem, false, why, whysz)`,
  `install_from_stem(r->stem, true, why, sizeof why)`).
- `tools/host_app_install_answer_test.py` (step i6-1) — it lifts `install_job`/`orb_app_install`;
  it must keep passing (extend its shims if the release adds a call).
- `tools/host_app_upload_test.py` — the harness style.

## Files owned

- modify: `main/sign/orb_sigstore.c`, `main/sign/orb_sigstore.h` — the downlog as text
- modify: `main/net/orb_net.c` — `h_log`'s header lines (nothing else in this file)
- modify: `main/app/orb_app_install.c` — release the read buffer after every install
- modify: `tools/host_app_install_answer_test.py` — only if its shims need the release function
- create: `tools/host_log_door_test.py` — behavioural test of the log door's header
- create: `tools/host_install_chunk_test.py` — behavioural test of the buffer's lifetime

## Contract

1. `orb_sigstore.h`: `size_t orb_sigstore_downlog_text(char *out, size_t cap);` — reads the blob
   from NVS (read-only; nothing written) and writes one line per kept entry, newest first, in
   exactly the boot print's words with a `# ` prefix:
   `# downgrade #<i> (up +<s>s): <kind> <from> -> <to>\n`. No entries, no namespace, an
   unreadable blob → 0 bytes (and `out[0] = '\0'`). Never writes past `cap`; truncates on a line
   boundary. `orb_sigstore_print_downlog()` keeps its boot output, byte for byte (it may share the
   formatter).
2. `h_log`: after today's `# log ring: …` line it sends, when non-empty,
   `# kept in NVS (orb.sig/downlog), newest first:\n` and the downlog text, then
   `# <orb_restart_last()>\n` when that is non-empty, then the ring tail as today. The text
   buffer is PSRAM (`EXT_RAM_BSS_ATTR static`, ≤ 512 B); no new internal `.bss`.
3. `orb_app_install.c`: a `static void chunk_release(void)` frees `s_chunk` (and zeroes
   `s_chunk_bytes`) — the boot resolver's release uses it too. It runs when `orb_app_install()`,
   `orb_app_install_image()` and `install_job()` finish, on success AND on every refusal, before
   `install_job` posts a landing or a reboot. Keep the pinned call texts as they are (wrap the
   call: `const esp_err_t e = install_from_stem(stem, false, why, whysz); chunk_release(); return e;`).

## Behaviour and edge cases

- `/api/v1/log` right after a reboot that followed a confirmed downgrade shows the downgrade line
  however much the boot logged; a board with no downgrades shows no NVS header line.
- `heap_internal` after an install returns to what it was before it (± the allocator's noise):
  this is the figure the bench reads (see Notes).
- The buffer ladder (4 KB → 2 KB → 1 KB) is unchanged; a later install allocates it again.

## The host tests

`tools/host_log_door_test.py`: compile `orb_sigstore.c`'s downlog code (lifted or whole, with an
in-memory NVS shim: `nvs_flash_init_partition`, `nvs_open_from_partition`, `nvs_get_blob`,
`nvs_set_blob`, `nvs_commit`, `nvs_close`), the real `orb_log.c` ring (shim `esp_log_set_vprintf`
and the critical section), and `h_log` lifted from `orb_net.c` with httpd shims recording the
chunks; `orb_restart_last` shimmed. Cases: (1) two downgrades written through
`orb_sigstore_downlog`, then 8 KB of log lines through the ring → the door's text still shows
both, newest first, in the boot print's words; (2) five downgrades → four kept, the oldest gone;
(3) no namespace / garbage blob → no NVS header line, the door still answers; (4) a restart line
appears when `orb_restart_last()` is non-empty; (5) the boot print's output is unchanged
(compare with the lifted pre-change formatter's words). Against the pre-fix tree case 1 FAILS
(`--root`). `--mutations`: the NVS read skipped; newest-first reversed; the cap check removed
(ASan must catch an overflow with a small cap).

`tools/host_install_chunk_test.py`: lift `ensure_chunk`, `chunk_release`, `orb_app_install`,
`orb_app_install_image`, `install_job` (and whatever they call that is in this file, or shim it:
`install_from_stem`/`install_ladder` replaced by a shim that calls the real `ensure_chunk()` and
then succeeds or refuses as scripted); count live `heap_caps_malloc` blocks by capability.
Cases: success, refusal, refusal before any read, a second install after the first, the
1 KB rung (the 4 KB and 2 KB asks failing) → zero live internal blocks after each entry returns.
Against the pre-fix tree the first case FAILS (one live internal block). `--mutations`: the
release removed from `install_job`; the release only on success.

## Acceptance criteria

1. `python3 tools/host_log_door_test.py` and `--mutations` → pass / every mutant caught; `--root` on `git archive d052b5ed` → non-zero, case 1 FAIL.
2. `python3 tools/host_install_chunk_test.py` and `--mutations` → pass / every mutant caught; `--root` on `git archive d052b5ed` → non-zero, the success case FAIL.
3. `python3 tools/host_app_install_answer_test.py`, `python3 tools/host_orbapp_install_test.py`, `python3 tools/host_orbapp_wasm_test.py`, `python3 tools/host_app_upload_test.py`, `python3 tools/host_dev_mode_test.py` → pass.
4. `bash docs/specs/i6-gate.sh` → `i6-gate: green`.

## Out of scope

- `orb_theme.c` keeps its own `s_chunk` the same way (allocated once, never freed); that is the
  theme path, owned by another slice: do not touch it (the lead lists it as a follow-up).
- No change to the ring's size, to `/api/v1/status`, to the downlog's NVS format or to when it is
  written; no change to the install checks or replies (i6-1).
- Do not modify: `main/util/orb_restart.c`, `main/input/`, `tools/orb-manager/`,
  `tools/host_orbapp_install_test.py`, `tools/host_orbapp_wasm_test.py`,
  `tools/host_app_upload_test.py`, `docs/specs/i6-gate.sh`, `docs/specs/i4-dram-check.sh`.

## Notes

- What the bench must measure for item 3 (the host cannot): `GET /api/v1/status?full=1`'s
  `heap_internal` and its largest block just before an install and 10 s after it lands, with no
  other traffic, on the old kit and this one; then a signed `GET /api/v1/apps` every 2 s for a
  minute after the install, counting resets. The other suspect, which this step does not change:
  the install worker holds the card lock for the whole ladder (about a second for a 1 MB clock),
  and any request that needs the card (the apps list walks it) holds the one httpd task behind
  it, so concurrent requests queue behind a five-socket table with LRU purge on. A reset that
  lines up with the console's `installed "…" … in N ms` line and not with low heap is that one.
