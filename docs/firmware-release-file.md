# The firmware release file

Whoever points a hub at a firmware release — today the shelf hub's **Flash firmware**
screen, tomorrow another host app or a scripted rig — is a *reader* of a release, and
this page is the whole contract between the two. Read it before writing a reader; nothing
a reader must know lives anywhere else.

    ┌─ orb-firmware-v1.8.3.zip ────────────────────────┐
    │  manifest.json   version.txt   index.html        │   GitHub release asset
    │  flash.json  ◀── the contract                    │
    │  images/bootloader/bootloader.bin                │   every file
    │  images/... /images/orb.ino.bin                  │   named in it
    │  images/storage.bin                              │
    └──────────────────────────────────────────────────┘

## The file

`flash.json` is one flat member inside the bundle zip — a single JSON document, no
trailing data, nothing else of the kind in the archive. It is the machine contract for
one specific firmware version; `manifest.json` beside it is display text. A release
without the file isn't a release a hub can install.

    {
      "format": 1,
      "version": "v1.8.3+9f2c1ab",
      "chip": "esp32s3",
      "flash": { "mode": "dio", "size": "16MB", "freq": "80m" },
      "plans": {
        "full":   { "erase": "chip",  "images": [ ... ] },
        "update": { "erase": "none", "keep": [ "nvs", "phy_init", "storage",
                                               "assets", "apps" ],
                    "images": [ ... ] }
      }
    }

`format` is the discriminator: `1` is the only value a hub today understands, and an
unknown integer — `format 2` names a future this reader does not speak — is a hard
refusal, never a warning to plough on through. Both plans list every image the file
wants on the chip, in ascending offset order, each with a hex `offset` string, a decimal
`size`, and a lowercase `sha256` digest of the member's exact bytes. The `full` plan is
factory-reset safe — it erases the chip, so it can build a device from nothing — while
`update` is the day-to-day path and keeps everything it does not name. The stub in
`tools/orb-manager/testdata/o0/` is the baseline to test a reader against.

## Fetching it

A hub reaches a release over HTTPS and gets the asset whose name matches
`orb-firmware-<version>.zip`, where the glob — not a manifest — names the release.
That prefix is also what `orbpack` writes into a local file name, so the same picker
code accepts a downloaded asset and a file a person copied onto the device.

1. **Digest first.** The asset arrives beside a `sha256sums.txt`; the zip's bytes must
   match it before anything is unzipped. A mismatch stops there, and the hub says so.
2. **Version.** The `version` inside `flash.json` matches the asset's file-name version
   prefix. Two stamps disagreeing means the download is not what was selected.
3. **Unzip.** A bundle is unpacked through the same guard as any uploaded bundle, and
   the zip-slip and expanded-size rules are enforced at unzip time.
4. **Absent member.** A *bundle* with no `flash.json` is still loadable — the shipped
   built-in bundle is one, so a hub must stay able to read bundles that lack the file.
   It can never be installed as a release, and it has no plans. A `flash.json` that is
   present and wrong is always a refusal.

## Choosing a plan

The picker shows both plans with human sizes before anything is written: the full plan's
footprint covers the whole chip; an update plan's lists only the regions it will write.
The hub's own rule for the default:

- **Update** if a healthy `storage` partition is present and the `nvs` namespace reads
  cleanly — the device has something worth keeping.
- **Full** otherwise, and whenever the person picks **Erase all and install**, which
  uses the full plan even when the update plan would have loaded.

An update plan whose `keep` list omits `storage` is refused at load; a file that would
write over the unionfs payload is not a plan for this device, and no choice at the
picker can talk the hub into it.

## Writing it

The file is the writer's whole input; the serial facts never appear in it.

1. Enter download mode, using the hub's own reset and handshake tricks.
2. Erase as the plan says: the full plan erases the whole chip, the update plan erases
   exactly the regions its `images` cover.
3. For each image, in the order the file lists it: re-read the member from the archive,
   digest it again, and stop unless it matches the declared digest and length. Writing
   happens at the declared offset only. The flasher pads each write to its 4-byte
   boundary; the writer never guesses at placement.
4. Exit download mode and wait for the boot the new stamp prints.

Progress is per byte written over the plan's total, and any error at any step is fatal,
loud, and leaves the port closed — there is no partially-applied release.

## The keep promise

An update plan writes only the regions it names, and every byte outside them must be
identical when it finishes. `storage` is the orb's unionfs payload — photos, recordings,
files an app put there — and it, along with `nvs`, `phy_init`, `assets` and `apps`, is
the reason the update plan exists. `otadata` is not kept: the update writes
`ota_data_initial.bin` over it so the bootloader boots the new app in `ota_0`, as Orb
Manager's own app update does. A plan that violates the promise doesn't
look like corruption afterwards; it looks like a device that woke up with its pictures
freed. That is why it is refused at *load*: a full plan that does not erase the chip, an
update plan that does, an empty plan, an update keep without `storage`, or two plans
that disagree about the same entry.

## Refusals

The point of this section is that every refusal below is decided **before the port
opens** — a refused file leaves the attached orb running the firmware it ran before,
and a hub never opens a serial port for bytes it has not accepted. Each error names the
source path, the section at fault, and the exact fact read, because "invalid flash.json"
teaches a person nothing and "we read an offset of 1e400" does. The hub's own loader,
`firmware.Load` in `tools/orb-manager/internal/firmware`, implements the table; a
reader written in another language is written against this page, and the fixtures under
`tools/orb-manager/testdata/o0/` are the shared expectation.

| Cause | What the hub shows |
| --- | --- |
| top level not one object / trailing data | "flash.json is not a single JSON object" |
| duplicate keys, anywhere | names the key |
| `format` missing, non-integer, or not `1` | names the value read, points at `format 2` |
| `version` or `chip` missing/empty, or chip isn't `esp32s3` | names the field |
| `flash.mode`/`flash.size` unusable; offsets or sizes past `int64` (`1e400`, 20 digits) | names the token and its limit; the loader has no clamp |
| `plans.full`/`plans.update` missing, not objects, or `images` empty | names the plan |
| full plan `erase` not `chip`; update plan `erase` not `none` | the promise broken, in words |
| two plans disagree on the same entry | names the entry and both values |
| member missing from the bundle, or digest or length mismatch | names the member and both digests |
| offsets overlapping (after 4-byte pad) or ending past the declared flash size | all four numbers, in decimal |
| a `regions` array anywhere | reserved, refused |

Two more refusals come from the loader's zip rules rather than the file itself, and a
reader must enforce them too: a member path that escapes the archive, and a stated or
actual expanded size past the limits a bundle may have.

## Room reserved

`format 1` is the whole of it today, and the reserved parts exist so that a second,
uncoordinated writer can decide the *same* thing this page would, given the same bytes.
The list grows only by a change to this document, and a format bump means an integer
change, never a new key.

- **`format 2` (reserved).** A reader must refuse any unknown integer format and point
  at this file; it must not half-read a plan by skipping the keys it does not know.
- **`regions` (reserved).** The key is refused as a plan member and as a top-level
  member, today, so a future partition-table-derived plan can never be mistaken for
  one a format-1 hub flashes.
- **Plan lists (reserved).** An entry's partition-table name is the future join key for
  a per-partition story; offsets stay literal in the meantime, and the hub's own
  partition table and offsets live on the hub's side of the line.
- **Unknown keys (not reserved).** Anywhere else, a format-1 reader tolerates them and
  a format-1 writer may add them; that is what lets a future version add a field
  without a bump.

## Signatures

From the k1-5 release signing on (`docs/specs/k1-5-release-signing.md`), a release
bundle is signed: the `gorb-os.bin` member carries an SBv2 signature sector
([docs/signing.md](signing.md) §2) over the image the plan describes, made by a key
pinned in this repository's `keys/release/`, and `sign-bundle` rewrites the
`flash.json` plan first — each partition's `size` and `sha256` set to the app image
actually embedded in the signed bundle — so the plan the hub would flash and the image
the hash chain boots are the same bytes under one signature. Signing adds and removes
no member: a bundle that carries no plan (the built-in one) is signed by replacing the
app image alone, and a manifest that states the app's size and digest beside its role
entry is rewritten to match. The release's
`sha256sums.txt` is signed alongside, detached, as `sha256sums.txt.sig`
(docs/signing.md §4). An unsigned bundle arriving from the network is refused for
flashing; `unzip` shows none of this, only the checker reads it.

Verify a file before flashing it:

```sh
python3 tools/orbsign.py verify-bundle orb-firmware-7.4.2.zip --keys-dir keys
```

`ok <key-id> <digest>` on stdout and exit 0 is a release bundle: the signature verifies
over the app member under a pinned key, and every size and digest the bundle itself
records for that member — `flash.json`'s when it carries a plan, and any stated beside
a role entry in `flasher_args.json` — match the bytes in the zip beside them. Exit 1
with `tampered` (a flipped byte, a stale claim, a swapped app), `untrusted` (a key not
in `keys/`), or a refusal naming a bad `flash.json` claim; exit 3 `unsigned`.
The same tool checks an app with `verify-app`
and a release's `sha256sums.txt` with `verify-sums`.

What is actually signed is the app image inside the zip, not the zip container: the
`gorb-os.bin` member carries an SBv2 signature sector past its padding
([docs/signing.md](signing.md) §2), which is why `unzip` shows nothing interesting and
why `orbpack`'s hash chain (the partition digests in `flash.json`) covers the signed
bytes exactly. A release's `sha256sums.txt` signature is §4's detached form over the
sums file's own text.

A reader on the hub that pushes over Wi-Fi should expect the orb to refuse an unsigned
image outright (`unsigned` is a refusal at the gate): the field-updated bytes must
answer to a pinned key before they boot. The cable is unaffected — `idf.py flash` and
`tools/serflash.sh` write whatever they are given, and the boot chain checks signatures
only once the image is in the slot with the pinning policy in it.


