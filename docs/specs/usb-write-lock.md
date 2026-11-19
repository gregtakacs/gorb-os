# USB disk mode waits for no write: the card's open-writes count

> **Revised 2026-11-19 (`gorb-os-2-gal48`, owner rulings, usb-sd-msc-plan.md §15).** The
> press below is no longer a runtime entry: it arms the one-shot claim and reboots, and the
> MSC window belongs to the claimed boot alone. Everything this spec won on 2026-11-18
> stands — the open-writes count, the refusal's words, the handover's own guard, and the
> arm's refusal — and the live-handover paths it described at the press are deleted, with
> the server-side shared-card answers dead alongside them.

## Goal

The dial's USB disk press (runtime entry, `orb_usb_msc_start` → `orb_sd_hand_to_usb`)
unmounts `/sd` under the card mutex, on the comment's assumption that "nothing else holds the
card open, because every reader goes through this mutex". That is false for every writer that
keeps a file open ACROSS lock holds (open, then write piece by piece, releasing the mutex
between pieces): with `FATFS_FS_LOCK=0`, an unmount under such a writer loses the clusters the
temp file already took (the host sees lost chains), the writer's next `write()` fails with
EBADF, and its cleanup `unlink` does nothing. Owner ruling (2026-11-18): **USB disk mode is
locked out while data is being written onto the card.** The press is refused with a reason the
dial shows, and the owner presses again when the copy has landed. The same lock-out applies
to arming disk mode for the next boot (that path reboots, which kills a write just as surely).

## Read first

- `main/sd/orb_sd.h` / `orb_sd.c`: `orb_sd_lock`, `orb_sd_hand_to_usb` (and its comment),
  `orb_sd_usb_owned`, `orb_sd_note_write`, `orb_sd_fm_write_open/_data/_close`, the
  `!CONFIG_ORB_SD_ENABLE` stubs at the bottom.
- `main/usb/orb_usb_msc.c`: `orb_usb_msc_start`, `job_start`, `job_arm`,
  `orb_usb_msc_set_armed`, `s_reason` / `orb_usb_msc_reason`, and how the menu row shows a
  failure (`st[0] == 'f'` … `"%.14s: %.20s"`).
- Every writer that holds a file open across lock holds — these are the ones to wire:
  - `main/art/orb_theme.c` (the theme upload, `u->fd = open(u->tmp, …)`),
  - `main/app/orb_app_install.c` (the app upload, `u->fd = open(u->tmp, …)`),
  - `main/app/orb_app_blob.c` (an app's kept bodies, `open(path, O_WRONLY | O_CREAT …)`),
  - `main/sd/orb_sd.c`'s file manager writer (`orb_sd_fm_write_open` … `_close`),
  - `main/gallery/orb_photo.c` (the worker's cache writes: the `PB_O_RDWR_ALL` opens and the
    `fopen(path, "wb")` near crops).
  Read each one's whole open → write → close/abort path, including every error exit.
- `tools/host_fm_path_test.py` (how an `orb_sd.c` piece is compiled on the host), and
  `tools/host_photo_test.py` (how `orb_photo.c` is compiled with fakes; its fake `orb_sd_*`).

## Files owned

`main/sd/orb_sd.h`, `main/sd/orb_sd.c`, `main/usb/orb_usb_msc.c`, `main/art/orb_theme.c`,
`main/app/orb_app_install.c`, `main/app/orb_app_blob.c`, `main/gallery/orb_photo.c`,
`tools/host_photo_test.py` (only to give its fakes the two new calls), a new
`tools/host_card_writes_test.py`, and any existing host suite that fails only because a fake
lacks the new calls (add the fake, nothing else). NOT `main/gallery/orb_photo_http.c` and NOT
`main/net/orb_net.c` (another task owns them; the orchestrator wires the gallery upload).

## Contract

1. **The count, in `orb_sd.h`:**
   ```c
   /** A write that holds a file open across card-lock holds declares itself: begin before the
    *  open, end after the close (or the abort's unlink), on EVERY path. begin answers false —
    *  and the caller must not open — when the card is handed to USB or being handed: the
    *  caller answers as it does for orb_sd_usb_owned() today. */
   bool orb_sd_write_begin(void);
   void orb_sd_write_end(void);
   int  orb_sd_writes_open(void);    /* for /status and the tests */
   ```
   The count and the "being handed" decision are one atomic section (a `portMUX` critical
   section, not the card mutex: writers call begin with or without the mutex held, and a
   critical section cannot deadlock against it). `end` below zero is a bug: clamp at 0 and
   `ESP_LOGE` once. The `!CONFIG_ORB_SD_ENABLE` build gets stubs (begin false, end no-op, 0).

2. **The handover refuses.** `orb_sd_hand_to_usb`: in the same atomic section, if
   `writes_open > 0` it does not unmount, leaves `s_usb_owns` false, and returns
   `ESP_ERR_INVALID_STATE`; otherwise it marks the card as being handed (so every later
   `begin` answers false) BEFORE it unmounts. A refused handover clears nothing and changes
   nothing else. Fix the function's comment to say what is now true. `orb_usb_msc_start` maps
   `ESP_ERR_INVALID_STATE` to the reason `"card busy: copying"` (fits the dial's 20 chars) and
   goes back to `MSC_OFF` exactly as its other refusals do. `job_arm` (arming disk mode for the
   next boot) refuses the same way while `orb_sd_writes_open() > 0`, with the same reason, and
   neither arms nor reboots. Nothing waits or retries: the owner presses again.

3. **Every listed writer is wired.** begin before its open (a false begin = the writer's
   existing "card is with USB" answer: e.g. 503 for an upload route, the worker's existing
   NOCARD/park path for `orb_photo.c`), end exactly once after its final close or its abort's
   unlink, on every exit including errors, client hang-ups and a card pulled mid-write. A
   writer that opens and closes within ONE lock hold with no write in between other tasks can
   see (e.g. a small file written whole under `orb_sd_lock`) may stay unwired — list each such
   case and why in your report.

4. **Tests.** `tools/host_card_writes_test.py` (add it to the host suites the Makefile runs the
   way the others are listed):
   - the count's rules, compiled from `orb_sd.c`'s real code (follow `host_fm_path_test.py`'s
     approach, or move the count and the handover decision into a small IDF-free helper file
     both use — your call, say which): begin/end balance; handover refused while one write is
     open, nothing unmounted; handover allowed at zero and every begin after it false; end
     below zero clamps and logs once;
   - a text lint over each wired writer: every `orb_sd_write_begin()` call site has an
     `orb_sd_write_end()` on each return path of that function (structured as the existing
     lints in this repo are: read the function body, check), with a mutant per writer that
     deletes one `end` and must be caught, and a mutant that removes the handover's refusal;
   - `orb_photo.c`'s writes keep passing `host_photo_test.py` with the new fakes.

## Acceptance criteria

- `python3 tools/host_card_writes_test.py` and its `--mutations` (if you add the flag the way
  other suites do) pass with every mutant caught.
- `make check-sandbox` passes, the firmware builds from `sdkconfig.defaults`, and
  `dependencies.lock` is untouched.

## Out of scope

Readers (a read under an unmount fails, it does not corrupt the volume); the MTP build; the
debug card bench in `orb_net.c`; the gallery's routes (the orchestrator wires them); any change
to how disk mode is left (reboot).
