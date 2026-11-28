# gorb-os

**Greg's Orb OS**: firmware for a round desktop display, the "orb", and the desktop
program that looks after it. An orb is a Waveshare ESP32-S3-Touch-AMOLED-1.75 board
(466×466 AMOLED) with a rotary knob. It shows animated watch faces you design yourself
and runs small installable apps.

- **Animated clock faces**, designed in the Theme Editor and sent to the orb over Wi-Fi.
- **Apps**, sandboxed WebAssembly modules with a permission for each thing they touch,
  installable from the desktop or the orb's microSD card.
- **Orb Manager**, one executable for Windows, macOS and Linux. It flashes a blank board,
  puts it on Wi-Fi, installs apps and themes, and updates the firmware. There is nothing
  else to install.

<p align="center"><img src="docs/img/gallery/skeleton.gif" width="300" alt="The Skeleton dial with its geartrain turning behind the hands"></p>

## What it looks like

Every face below is a preset in the Theme Editor, drawn by the editor at 10:09:36. Open one,
change anything, and send it to the orb.

**Steampunk classics.** Exposed geartrains, tourbillon carriages that sweep the seconds, a
regulator with its hours on a sub-dial.

<table><tr>
<td align="center"><img src="docs/img/gallery/skeleton.png" width="190" alt="Skeleton"><br>Skeleton</td>
<td align="center"><img src="docs/img/gallery/kitetour.png" width="190" alt="Kite tourbillon"><br>Kite tourbillon</td>
<td align="center"><img src="docs/img/gallery/orbital.png" width="190" alt="Orbital arrow"><br>Orbital arrow</td>
<td align="center"><img src="docs/img/gallery/regulator.png" width="190" alt="Regulator"><br>Regulator</td>
</tr></table>

**Contemporary and wild.** Forged carbon, neon, exposed rings and rolling drums.

<table><tr>
<td align="center"><img src="docs/img/gallery/neon.png" width="190" alt="Neon moon"><br>Neon moon</td>
<td align="center"><img src="docs/img/gallery/orbit.png" width="190" alt="Orbit"><br>Orbit: wandering hour, jumping minute</td>
<td align="center"><img src="docs/img/gallery/speedster.png" width="190" alt="Speedster"><br>Speedster: odometer drums</td>
<td align="center"><img src="docs/img/gallery/opentour.png" width="190" alt="Open tourbillon"><br>Open tourbillon</td>
</tr></table>

**Retrograde, jumping and moon.** Hands that fly back, a railway clock's stop-to-go seconds, a
moon that follows the real one.

<table><tr>
<td align="center"><img src="docs/img/gallery/flux.png" width="190" alt="Flux"><br>Flux: retrograde fans, sliding seconds</td>
<td align="center"><img src="docs/img/gallery/station.png" width="190" alt="Station"><br>Station: stop-to-go seconds</td>
<td align="center"><img src="docs/img/gallery/luna.png" width="190" alt="Luna"><br>Luna</td>
<td align="center"><img src="docs/img/gallery/sector.png" width="190" alt="Sector"><br>Sector</td>
</tr></table>

## Start here

| You want to | Read |
|---|---|
| set up and use an orb | [docs/user-guide.md](docs/user-guide.md), then download Orb Manager from [Releases](https://github.com/gregtakacs/gorb-os/releases/latest) |
| write an app | [apps/README.md](apps/README.md). Apps can live in their own repo, built against the SDK each release attaches |
| build the firmware or the hub | [BUILDING.md](BUILDING.md) |
| fix something or add a feature | [CONTRIBUTING.md](CONTRIBUTING.md) |
| cut a release | [BUILDING.md § Cutting a release](BUILDING.md#cutting-a-release) and [RELEASING.md](RELEASING.md) (signing) |
| find your way around the code | [docs/architecture.md](docs/architecture.md) |

Bugs and feature requests go in [Issues](https://github.com/gregtakacs/gorb-os/issues/new/choose);
questions and show-and-tell go in [Discussions](https://github.com/gregtakacs/gorb-os/discussions).

## Hardware

| Component | Details |
|-----------|---------|
| Board     | Waveshare ESP32-S3-Touch-AMOLED-1.75 |
| MCU       | ESP32-S3R8, dual core at 240 MHz, 8 MB OPI PSRAM, 16 MB flash |
| Display   | CO5300 AMOLED, 466×466, QSPI (CS=12, RST=39, SCLK=38, D0–D3=4/5/6/7, TE=13) |
| Knob      | KY-040 on header H2 (A=18, B=17, SW=16): the orb's input |
| IMU       | QMI8658 on the shared I2C bus (SDA=15, SCL=14): wakes the display when moved |
| Audio     | ES8311 codec and NS4150B amplifier: clock ticks and chimes |
| microSD   | SPI mode (MOSI=1, SCK=2, MISO=3, CS=41); shared over USB as a disk. Use a name-brand 4–32 GB FAT32 card (PNY verified): see [the user guide](docs/user-guide.md#which-microsd-card) |
| USB       | native USB-Serial-JTAG on the USB-C port: flashing, console, SD sharing |

The panel's touch layer is present but not driven yet. `main/board_config.h` is the pin
source of record.

## What is in the tree

```
main/                 the firmware (ESP-IDF v5.5.6 + LVGL 9): display, compositor, theme
                      store, app platform and wasm3 host, Wi-Fi, HTTP API, OTA, SD, USB, audio
apps/                 the apps (one directory each) and the app SDK (apps/sdk/)
  clock/editor/       the Theme Editor, which ships inside the clock app
tools/orb-manager/    Orb Manager, the Go desktop hub, with the firmware, apps and
                      default theme it carries
tools/                format writers and readers, bakers, the host test suites, bench tools
components/           vendored wasm3 (PROVENANCE.md)
docs/                 architecture, the user guide, the living design ledgers; finished
                      plans in docs/history/
tests/                fixtures shared by the host suites and the editor (a real composer kit in tests/fixtures/av-kit/)
```

## Quick build

```sh
make check                      # every check that needs no board
make hub                        # tools/orb-manager/bin/orb-manager (Go only)
. ~/esp/esp-idf/export.sh && idf.py build    # the firmware
```

[BUILDING.md](BUILDING.md) has the prerequisites and the full workflow.

## Versions

The firmware's version is `version.txt` (`vMAJOR.MINOR.PATCH`). The image stamp adds the
commit, as `v1.2.6+05f54c6`, plus `-dirty` for an uncommitted tree
([docs/firmware-versioning.md](docs/firmware-versioning.md)). Each app carries its own
`apps/<slug>/version.txt`, independent of the firmware. A release tag names the firmware
version, and its Orb Manager carries that firmware.

## Licence

MIT. See [LICENSE](LICENSE), with one exception: the vendored shelf apps and default themes
listed in `tools/orb-manager/apps/vendored.json` and `tools/orb-manager/themes/vendored.json`
(built files whose source is not in this repository) are not covered by it and carry the licence
named in their row — see [NOTICE](NOTICE) and
[docs/specs/vendored-shelf-design.md](docs/specs/vendored-shelf-design.md). The clock and the
flight tracker, the OS, the SDK and Orb Manager are MIT. The gallery, radar, weather, pomodoro
and HSB apps are proprietary, free to use with gorb-os; the radar, weather, pomodoro and HSB
versions released before v1.9.0 were MIT, and their source is in this repository's history.
Their default themes (radar, weather and pomodoro's Scope) are CC0 1.0, shared by @gregtakacs
on Orb Studio; the apps' code stays proprietary.
gorb-os began as a rewrite of the Arduino
[Orb OS](https://github.com/gregtakacs/orb-os) (also MIT) onto ESP-IDF. Comments that
cite `orb-os/src/...` point at that upstream. Third-party licences for what Orb Manager
ships are in `tools/orb-manager/packaging/THIRD_PARTY_NOTICES.txt`.
