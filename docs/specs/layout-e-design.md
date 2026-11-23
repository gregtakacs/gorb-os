# Layout E — the firmware slots grow back to 3.5 MB before the public release

Status: **design, then implemented on branch `layout-e`** (2026-11-23). Base: `release/v1.9.0-full`
at `c28fc135`.

The owner (2026-11-23): "Can we increase the flash storage? now is the time to do it before we go
public. Once it's out there it'll be much much harder." At `c28fc135` the signed image is 2,752,512 B
(0x2A0000: the app is padded to 64 KB for its signature sector; IDF build, `check_sizes.py`)
in a 2,883,584 B slot (Layout D's 0x2C0000), 131,072 B (4.5%) free, and O1 (claim) and F1 (flights arms) still have to land on
top of it. The owner's starting point: `ota_0`/`ota_1` 0x380000 each, `assets` 0x800000.

## 1. What the 9.5 MB `assets` partition holds today (measured)

`assets` is one thing: **the theme pool** (`main/art/orb_pool.*`, theme-pool-plan.md,
theme-cache-plan.md). There is no second slot (Migration 1 retired the A/B pair, §26 the factory
default), no reserved carry area and no other reader:

| Use | Where | Bytes |
|---|---|---|
| Pool pages (64 KB, the MMU page) | partition offset 0 up | `ORB_POOL_PAGES_IN(size)` = (size − 8 KB) / 64 KB: **151** at 9.5 MB, **127** at 8 MB |
| The pool's table, two 4 KB copies | its last two sectors | 8 KB (the rest of that last page is unusable) |
| Layout B's old `storage` copy (`orb_layout_carry.c`) | absolute 0xD60000, inside `assets` in both C/D and E | read once on a board that came from Layout B, then erased; reserves nothing |

What fills the pages (theme-cache-plan §2): per app, a **display entry** (one 64 KB header page +
the theme's art, `SLOT_ART_OFF + art_span` in `orb_theme.c`), a **voice bank** for a theme with
sounds (≤ 1 MB, always resident, never evicted), and a **preview** (2–4 pages, stored only into
free room and evicted first). Display entries are an LRU **cache** of the card: one that is
evicted comes back live, with no reboot, the next time its app opens.

The shelf's five default themes (`tools/orb-manager/themes/*.orbtheme`, measured with
`tools/orbbundle.py` on `c28fc135`):

| Theme | File | Art | Display pages |
|---|---|---|---|
| skeleton (clock) | 3,495,144 | 3,489,361 | 55 |
| radar-scope | 1,640,284 | 1,626,464 | 26 |
| weather-scope | 1,285,736 | 1,264,139 | 21 |
| flights-scope | 1,217,690 | 1,194,662 | 20 |
| pomodoro-scope | 1,071,207 | 1,054,171 | 18 |
| **all five** | | | **140** |

Plus Skeleton's and Pomodoro's voice banks and up to five previews.

## 2. What shrinking it costs, in user-visible terms

- **Layout D (151 pages):** the five display entries fit together (140) with 11 pages for voice
  banks and previews. On Bronze (2026-11-09, four apps then) all four themes were resident with
  256 KB free.
- **8 MB (127 pages):** the five display entries are **13 pages over** before any voice bank. With
  all five shelf apps installed, **one app's theme (two, if the voice banks and the LRU order make
  it so) lives on the card at any time**. Opening that app shows its preview with the blue
  progress ring while it fills, then zooms in (rulings 1–2): measured fills weather 6.8 s,
  radar 9.6 s, flights 6.5 s (theme-cache-plan.md, C7 on Bronze; Skeleton ~20 s at ~6.5 s/MB). Least recently on the glass
  goes first, so the evicted one is the app you have not looked at. Sounds are not affected: voice
  banks stay resident (ruling 6). With four or fewer shelf apps nothing changes.
- **The one-theme ceiling.** A single theme may take the pool less its header page: 126 pages of
  art (8,257,536 B) at 8 MB. The bundle format's cap, `ORB_THEME_SLOT_CAP`, is 0x7F0000
  (8,323,072 B): a theme in the 64 KB band between them parses and is then refused by the pool
  ("the theme area would not make room"). At 9.5 MB the whole cap fits. No shipped or measured
  theme is within 4.7 MB of it (Skeleton is the largest at 3.49 MB).
- **Nothing else moves:** apps (the `apps` ledger), settings, pairings, secrets, the card and the
  photo store are not in `assets`.

## 3. The split

`ota_0`/`ota_1` must be equal (either may receive the next image), 64 KB aligned, and `assets`
ends at 0xF20000 where `storage` starts (kept: secrets — K2 pairings, K1 sigstore, O1's token —
and `apps` stay byte for byte where they are, so nothing in them needs carrying).

| Split | Slots | Headroom for the 2,752,512 B image | `assets` | Pool pages | All five shelf themes resident? |
|---|---|---|---|---|---|
| D (today) | 2.75 MB | 131,072 B (4.5%) | 9.5 MB | 151 | yes, 11 pages spare |
| 3.0 MB | 0x300000 | 393,216 B (12.5%) | 9.125 MB | 143 | display entries only, 3 pages spare |
| 3.25 MB | 0x340000 | 655,360 B (19.2%) | 8.5 MB | 135 | no, 5 pages short |
| **E = owner's** | **0x380000** | **917,504 B (25.0%)** | **8 MB** | **127** | no, 13 pages short |

No middle split keeps all five themes resident *and* buys real headroom: 3.0 MB leaves 3 pages
beside the five display entries for two voice banks and the previews, so it is one theme or one
sound bank from evicting anyway, for less than half of E's headroom.
3.25 MB pays the same cost as E (one theme on the card) for 256 KB less headroom. **E is the
owner's split, chosen**:

```
ota_0     0x020000  0x380000   3.5 MB
ota_1     0x3A0000  0x380000   3.5 MB
assets    0x720000  0x800000   8 MB   (127 pool pages)
storage   0xF20000  0x006000   unchanged
apps      0xF30000  0x0D0000   unchanged
```

**This is Layout C's table, row for row** (v1.2.x through v1.2.37, 2026-11-01 to 11-09). The pool
already runs on it (`t_layouts` in `tools/host_pool_test.py` has carried the 8 MB layout since
Layout D), every orb last cabled before 2026-11-09 still has it, and its migration in both
directions has been on hardware (orb-A C, Bronze C → D by USB). No new geometry is introduced.

The ESP-IDF build refuses an image larger than the smallest app slot (`check_sizes.py`), so the
build itself is the 3.5 MB gate.

## 4. Migration, by kind of orb

A partition table cannot arrive over the air: it lives at 0x8000, outside the OTA image, and the
running firmware writes only the spare app slot. Rewriting the table from the orb itself (the IDF
`partitions_ota` pattern) is **not offered**: the running image sits in `ota_0` or `ota_1`, the new
`ota_1` (0x3A0000–0x720000) overlaps the old `ota_1` and `assets`, and a cut during the one-sector
table rewrite leaves an orb that cannot boot until it is cabled anyway. Every path below that
changes the table is a cable install.

**(a) Orb OS (Zion's firmware) → `/setup`.** The full plan: whole-chip erase, then the release's
images at `flash.json`'s offsets. A fresh table; nothing to carry. The site takes every offset from
`flash.json` (orb-os-net `o2-setup` `src/lib/firmware-plan.ts:92-103`, `flasher.ts:113`), so it
needs no change; its test fixture is O0's synthetic release and is independent of the real table.

**(b) gorb-os on Layout D (v1.7.0 to v1.8.3-2, and v1.9.0 test builds before this branch).**

- **Over Wi-Fi it keeps Layout D, and that is supported.** The image is table-agnostic, as it has
  been since Layout D (`orb_pool` sizes itself from the partition): a v1.9.0 image that fits
  2.75 MB installs over Wi-Fi and runs on Layout D with its 151-page pool. Today's image does.
- **When an image outgrows 2.75 MB, the orb refuses it before a byte is staged.** Every gorb-os
  firmware since the OTA door existed answers `413 {"error":"too large","max":2883584}` when the
  Content-Length exceeds the spare slot (`h_ota_body`; present in v1.2.37 and v1.8.3-2). Nothing
  is erased and nothing changes. What the owner reads is new:
  - **Orb Manager** (the sender) turns that answer into a sentence: the firmware is bigger than the
    orb's update slot, an orb set up before v1.9.0 has the smaller slots, install it once by USB
    cable with Orb Manager, and Wi-Fi, pairings, apps and themes stay.
  - **This firmware's own door** adds the same sentence as `detail` (and the image's `size`),
    for any future sender.
- **A cable install moves it to Layout E** (Orb Manager's cable install, or `/setup`'s update plan
  for a gorb-os orb). Both write the bootloader, the new table at 0x8000, `otadata` (initial, so
  the next boot is `ota_0`) and the app at 0x20000, and erase nothing else. What survives:
  - **Wi-Fi and settings** (`nvs` 0x9000 and `storage` 0xF20000: unmoved), **pairings and the
    sigstore** (`storage`), **installed apps** (`apps` 0xF30000: unmoved), **each app's theme
    choice** (NVS, theme-cache-plan §2.1) and the theme files on the card.
  - **The themes' flash copies do not**: the new `assets` ends where the old one did, so its table
    sits where the old one was, but Layout D's table counts 151 pages and the 8 MB pool refuses a
    table of another page count. The pool starts empty and each app's theme fills from the card
    the first time it opens (the clock's at boot, ~20 s for Skeleton). This is Bronze's C → D
    crossing (2026-11-09) in the other direction. If the new partition's first page happens to
    hold a whole, CRC-correct entry from the old pool, the boot carries it in under its own slug
    (`pool_carry`, which verifies every byte it adopts) — harmless either way.
  - **Power loss** during a cable install leaves an orb that needs the same cable install again;
    nothing on the orb is half-moved, because the orb itself moves nothing.
- **Not done: refusing a fitting image.** The OTA is received by the *old* firmware, which cannot
  be taught anything; only the new image could refuse itself (decline its own first-boot confirm
  and roll back). That would turn a working Wi-Fi update into a forced cable trip for the few
  gorb-os orbs in the field, for no safety gain. Owner question 1.

**(c) Layout C orbs (v1.2.x, last cabled before 2026-11-09).** Already on Layout E's table. Wi-Fi
updates go on working up to 3.5 MB.

**(d) Orb Manager's flasher and O0's `flash.json`.** Orb Manager takes its plan from the bundle's
`flasher_args.json` (offsets 0x0, 0x8000, 0x11000, 0x20000: unchanged by E) and its erase targets
(`NvsRegions`, `ThemePoolRegions`) from the partition table bytes inside the bundle it flashes. So
the code needs nothing; the **embedded bundle must be rebuilt** from a Layout E build (it carries
the table at 0x8000), and `api_test.go`'s pin of the bundled `assets` row moves to 0x720000 +
0x800000. `flash.json` is a projection of the same plan (`orbpack -flashjson`): its offsets are
unchanged; the table image it lists is the new one.

## 5. Implementation (this branch)

1. `partitions.csv`: Layout E, its comments rewritten.
2. `main/art/orb_pool.h`: the both-layouts sentence names E (8 MB) and D (9.5 MB).
3. `tools/host_pool_test.py`: 8 MB is the shipped layout; `t_layouts` adds the crossing this
   branch makes — a Layout D table (151 pages) refused under the 8 MB pool, which then works.
4. `main/net/orb_net.c` `h_ota_body`: the 413 keeps `error` and `max` and adds `size` and the
   cable sentence as `detail`.
5. Orb Manager: `deviceReason` gives `too large` its sentence (the firmware's `detail` when there
   is one, the hub's own with the slot size for an older orb); the fake orb mirrors the door's
   size check (`SetSlotBytes`), and a test drives an update into it end to end.
6. Orb Manager: the embedded bundle rebuilt from this branch; `api_test.go` pins the new row.
7. `tools/host_layout_carry_test.py`: its header says its Layout C rows are Layout E's.
8. Docs: theme-cache-plan.md (Layout E beside Layout D), docs/releases/v1.9.0.md (one line).

## 6. What the bench must verify (hardware only)

1. **Orb Manager cable install of a Layout D orb** with Wi-Fi, a pairing and the five shelf apps:
   boots, joins Wi-Fi, still paired, five apps present, the clock's theme fills at boot, each other
   app's theme fills on opening; `/api/v1/status` art and the boot log's pool line read 127 pages.
2. **`/setup` full plan on an Orb OS orb** (or an erased board): boots on Layout E.
3. **One Wi-Fi update of a Layout D orb with an image over 2.75 MB** (a bench build padded past
   it): refused, the orb unchanged, Orb Manager's sentence shown. Optional — the host suites cover
   the sentence and the door's check is unchanged since v1.2.

## 7. Owner questions, with recommendations

1. **Force Layout D orbs onto E now?** (The v1.9.0 image could refuse itself on a 2.75 MB slot and
   roll back.) *Recommend no*: they keep updating over Wi-Fi until an image outgrows 2.75 MB, then
   the clear refusal sends them to the cable once.
2. **Lower `ORB_THEME_SLOT_CAP` to what an 8 MB pool holds (0x7E0000)?** *Recommend no*: it is a
   format constant mirrored by the site, the editor and the tools, the band is 64 KB, and the pool
   already refuses with a sentence.
3. **Should the orb report its slot size in `/api/v1/status`,** so Orb Manager can say "this orb
   needs one cable install" before anyone presses Update? *Recommend later, with O5* (the site's
   OTA, whose design already plans "a release with a new partition table is refused with the cable
   sentence").
