# Orb Manager user guide

Orb Manager is the desktop program that sets up and looks after your orbs. It flashes
a new orb, puts it on your Wi-Fi, installs apps and clock themes, and updates the
firmware. It is one file with nothing to install, and it runs on Windows, macOS and
Linux.

You only need this page to use an orb. To build the firmware or write code for the
project, see [BUILDING.md](../BUILDING.md) and [CONTRIBUTING.md](../CONTRIBUTING.md).

## What you need

- **An orb.** This is a Waveshare ESP32-S3-Touch-AMOLED-1.75 board (the round 466×466
  display) with a KY-040 rotary knob wired to its H2 header (A=GPIO18, B=GPIO17,
  push=GPIO16). The knob is how you work the orb itself.
- **A USB-C data cable.** A charge-only cable powers the board but Orb Manager cannot
  see it.
- **A 2.4 GHz Wi-Fi network.** The ESP32-S3 has no 5 GHz radio.
- **Chrome, Edge, Brave or Chromium.** Orb Manager draws its window with one of them.
  Edge is already on every Windows 10/11 PC. Orb Manager does not install a browser.

## Download and start

Get the file for your computer from the
[Releases page](https://github.com/gregtakacs/gorb-os/releases/latest):

| You have | Download | Start it |
|---|---|---|
| Windows 10/11 | `orb-manager-<version>-windows-amd64.zip` | Unzip it and double-click `orb-manager.exe` |
| macOS 12 or later | `orb-manager-<version>-macos.dmg` | Open the .dmg, drag **Orb Manager** to Applications, open it |
| Linux x86-64 | `orb-manager-<version>-linux-amd64.tar.gz` | Unpack it and run `./orb-manager` (`./install.sh` adds a menu entry) |

Orb Manager opens in its own window. Close the window to quit.

The first time it starts:

- **Windows:** the firewall asks whether Orb Manager may use private networks. Allow
  it, because that is how it finds your orbs. If the build is unsigned, SmartScreen
  warns first: choose **More info**, then **Run anyway**.
- **macOS:** if the release notes say the build is not notarized, macOS says it could
  not verify Orb Manager. Choose **Done**, open **System Settings → Privacy & Security**,
  press **Open Anyway** beside Orb Manager, then open it again and choose **Open Anyway**.
  On macOS 14 and earlier, right-click Orb Manager, choose **Open**, then **Open** again.
  macOS then asks whether Orb Manager may find devices on your local network. Allow it.
- **Linux:** to use the USB cable, your user needs access to the serial port. Run
  `./install.sh --udev` once (it needs sudo), or join the `dialout` group with
  `sudo usermod -aG dialout "$USER"` and log in again.

`sha256sums.txt` on the release page lists the checksum of every download, if you want
to check one.

## Set up a new orb

1. Plug the orb into the computer with the USB-C cable.
2. A **New orb** button appears in the **Orbs** list. Press it, give the orb a name and
   start the flash. The bar shows the whole flash, which takes about a minute.
3. When the orb reboots, the **Bring it onto Wi-Fi** dialog opens. Pick your network
   from the list (the orb scanned it itself), type the password, and say where the orb
   is: type a city, or press **Use my location**. The orb takes its time zone from that
   place, so there is no time zone to pick.
4. The orb joins the network and shows up in the **Orbs** list. From then on Orb
   Manager reaches it over Wi-Fi, and you can unplug the cable.

A new orb comes with the Clock app and the default theme. Apps live on the orb's microSD
card, so an orb set up without one finishes with a note instead: everything else is done.
Put a card in (FAT32), then press **Install** on Clock on the **Apps** tab. The theme
comes with it.

### Which microSD card

Use a **name-brand card of 4 to 32 GB, formatted FAT32**. A **PNY 32 GB** card is verified
working, on more than one orb.

Cheap no-name cards are the most common cause of "no card" trouble, and reformatting does
not help. They fail in two ways:

- **The card never answers.** The orb says *no card answered: push it fully into the
  socket, or try another card*. Bargain-bulk **Eastbull 4 GB** cards (three of them, on two
  orbs) and a **Cloudisk 4 GB** card did this.
- **The card is not the size it claims.** It mounts and takes files, then corrupts them a
  few megabytes in: themes go missing or fail to load. These cards report more space than
  they hold. Check a card you are unsure of with **H2testw** (Windows) or **f3** (macOS and
  Linux) before you trust it.

Since firmware v1.8.2 the orb also mounts cards that refuse the checksum command at start-up,
a quirk of some cheap cards that used to make the orb report no card at all.

### Erasing the card during setup

A card that came from another firmware (an orb that ran The Orb OS, say) still holds that
firmware's files. While the orb is in setup, its setup page has **Erase SD card**. Press it,
then press the knob on the orb to confirm, or turn the knob to keep the card. The card is
reformatted when the orb restarts after joining your Wi-Fi, and the orb shows *erasing sd
card* while it works. Apps you have installed keep running; their themes and the orb's maps
are on the card, so send them again from Orb Manager. An orb with no card in it, or a card the
orb cannot read, is left alone.

An orb that already runs gorb-os shows up on its own once it is on the same network as
your computer. If your network blocks the orb's announcements, use **Add an orb by
its address** and type the address the orb shows on its **ABOUT** page.

## Using the orb

### The knob

The orb has one control, a knob you turn and press. The same few gestures mean the same
things in every app, so once you know one app you know them all.

| Gesture | How | What it does |
|---|---|---|
| **Turn** | turn the knob | moves through what the app is showing |
| **Press** | press and let go | the app's one action |
| **Press and turn** | hold the knob down and turn it before the hold takes effect | the app's second control, where it has one (zoom, or the pomodoro's phases) |
| **Hold** | keep the knob pressed for a moment | leaves the app for the app list, in every app |
| **Double press** | press twice quickly, anywhere | only while a pomodoro is running: works the timer without leaving the app you are in (see below) |

A few things are true of every gesture:

- **The first touch wakes a dimmed display** and does nothing else, so a press that only
  woke the orb never changes anything. (Moving the orb wakes it too.)
- **Turning never needs a press first.** There are no modes to enter.
- **A slow turn moves one step per click; a quick spin moves several,** and a spin always
  stops on the home view, so one flick back from anywhere takes you home. Leave the knob for
  20 seconds and the app goes back to its home view by itself.
- **Every app has a home view,** and turning moves away from it both ways: one kind of thing
  lies clockwise, another anticlockwise.
- **Clockwise is forward**: later, closer, more.

### What the knob does in each app

| App | Home | Turn clockwise | Turn anticlockwise | Press | Press and turn |
|---|---|---|---|---|---|
| **Clock** | the watch face | opens the app list | opens the app list | nothing | — |
| **Weather** | the weather now | hour by hour, from the next hour | the next five days, from tomorrow | the next place | — (acts as a turn) |
| **Radar** | the rain now (left alone, the recent past plays as a loop) | ahead of now: the forecast | back from now: the past | the next place | zoom: clockwise closer, anticlockwise wider |
| **Flights** | the radar | aircraft, nearest first, each with its details | aircraft, farthest first | the next place | zoom: clockwise closer, anticlockwise wider |
| **Pomodoro** | the phase now | a minute more | a minute less | start, pause, resume; when a phase is over, the next one | move between phases (and **Reset**) |
| **Gallery** | the photo you left on | the next photo | the previous photo | start or stop the slideshow | — (acts as a turn) |

Weather keeps your hour or day when you press for the next place, so you can compare the same
afternoon in two places. In Radar and Flights the zoom lands when you let go, and the level
you reached is shown large on the screen while you turn.

### Pomodoro

Pomodoro is a focus timer: a focus, a short break, and after a set number of focuses a long
break. The lengths and the number of focuses are its settings.

- **Press** starts the phase, pauses it, and resumes it. When a phase ends the orb chimes and
  waits; a press starts the next one.
- **Turn** changes the time left. Clockwise gives a minute back, anticlockwise takes one off.
  While it runs the seconds stay as they are (1:48 becomes 0:48); stopped or paused it moves in
  whole minutes (1:48 becomes 1:00 or 2:00). It never goes past the length you set for the
  phase, and it never goes the wrong way. Turning down runs to **0:00 and pauses there**; a
  press at 0:00 goes straight to the next phase, with no chime. A phase that has ended can be
  turned up to give it time again.
- **Press and turn** moves between phases: clockwise to the next, anticlockwise back to this
  one's start and then to the phases before it. The header names the phase you have reached,
  and it lands when you let go. All the way anticlockwise is **Reset**: the cycle goes back to
  its first focus, stopped, and the ring disappears. That is how you turn the pomodoro off.

**The ring.** While a pomodoro is going, a ring round the edge of the screen shows it over
whatever app you are looking at:

| The ring | Means |
|---|---|
| drains steadily | a phase is running; the ring is the time left of the phase's length |
| breathes, dimming and brightening | paused |
| flashes, the whole ring | the phase is over and waiting for your press |
| pulses once | a double press on another app went to the timer |
| not there | the pomodoro is stopped (or its ring is turned off in its settings) |

The flash and the breathing are drawn solid on a black band so they show over any app; the
running ring uses the opacity you set. Its colour comes from the look, or one you pick for
when you are in the app and another for when you are not; its direction and starting point
are settings too.

### Gallery

Gallery shows the photographs on the microSD card, one at a time and filling the glass.
Turning the knob steps from photo to photo, and it stops at the ends; a press starts a
slideshow that turns the photos for you, and stops it again. What each one waits, which way
the list goes, and whether to start where you left off are Gallery's settings.

The photos come from Gallery's own page: press **Open** on its row in the orb's settings
page, at the address on **ABOUT**, and that is where you add photos, frame each one for the
round glass, and delete the ones you do not want any more. Nothing else about a photo needs
doing — the orb keeps the copies it needs and hands one over when the app asks for it.

- **A photo you leave up drifts.** After three minutes on one photo it moves by a pixel, a
  little more every three minutes after that, out to two pixels and slowly back to where it
  was. It is there to stop a still picture burning itself into the display, and it is small
  enough that you never see it happening. A new photo restarts the three minutes.
- **Resume remembers the place in the list, not the photo.** The orb knows a photo by its
  number in the list, so when photos have been added or removed since you left, that number
  can name the photo next along, or the nearest one still there if some went missing. It
  shows that one and says nothing, because it cannot tell which of the two happened. With
  Resume off, every visit starts at the first photo.

### The double press

While a pomodoro is running, you do not have to leave the app you are in to work the timer:
**press the knob twice quickly** on any other app. The double press does what a press would do
in the pomodoro itself (pause, resume, or start the next phase when one has ended), and the
ring pulses once to show it went there.

Everything else stays with the app in front of you: its press, its turn and its press and turn
work exactly as before. The one difference while a pomodoro is running is that a **single press
on another app arrives a moment later** (under half a second), because the orb waits to see
whether a second press follows. When no pomodoro is running, nothing is delayed. On the
pomodoro's own screen, its presses are immediate as always.

The pomodoro's setting **Borrow the press** decides when the double press goes to the timer:

| Setting | The double press works the timer |
|---|---|
| **Whenever it runs** (the default) | the whole time a phase is running, paused, or over and waiting |
| **When it's calling** | only when a phase has ended and is waiting for you |
| **Off** | never: every press stays with the app you are looking at |

A press that only wakes the display never counts toward a double press.

**The app list.** Hold the knob in any app, or turn it on the clock, and the list of
apps appears with the one you came from highlighted. Turn to choose, press to open,
hold to go back where you were. The last row, **settings**, opens the orb's own pages:

- **ABOUT**: the orb's network address, firmware version and SD card, with a QR code that opens
  the orb's own web page on a phone;
- **DISPLAY**: when the display dims;
- **UNITS**: temperature, speed, distance, time and pressure, for every app;
- **APPS**: every app, installed or waiting on the card. Press one to open its page,
  which holds everything about it: its settings (press one to change it with the knob,
  press again to keep it; settings you type, such as places and API keys, are in Orb
  Manager, and pressing "More on Orb Manager" says which), then **Themes**, showing the
  one on the dial. Open it to turn through the app's themes as pictures, each with its
  name; the one on the dial has its name in amber. Pictures fill in as you go, so you
  can spin fast and stop where you like. Press to put the theme on the dial (the orb
  restarts wearing it), or press the one already on the dial to go straight back to the
  app; hold, or press the **Back** card at the top, to go back to the app's page.
  **Permissions** follows, showing how many it may still use
  (open it to allow or revoke network, location, sound and so on, one press each),
  then retry (only when the orb stopped a failing app), uninstall and remove from card.
  A removal takes two presses. An app that was refused something leaves a `*` on APPS,
  on its own row and on its Permissions row;
- the USB drive and sound pages.

The USB drive page shares the card with a computer. Its one row says **Restart as card
reader**: press it and the orb restarts into a card reader — the whole card appears on
the computer as one ordinary drive you can read and write, and the orb is off the
network, a dial with a share card on the glass, until you press the knob again. That
press restarts it back into an orb. Nothing is formatted: what the computer leaves on
the card is what the orb comes back to. A press refuses politely while the orb is
copying photos onto the card (the row says *card busy: copying*); press again once the
copy has landed. Between a press and the restart, the same row can cancel it instead.

APPS also carries **Rotate apps**: off, or every 15 seconds up to every hour. While it is
on, each app's page has an **In rotation** row, and the orb moves on to the next app in
rotation once the knob has been left alone that long. It moves only from an app that is in
the rotation, so opening any other app keeps it there; touching the knob starts the wait
again.

The Clock's page starts with **Tick volume** and **Chime volume**: the ticking (with the
minute, hour and date clicks) and the chimes and strikes each have their own level, under
the orb's own volume on the Sound page.

In settings, a hold goes back to the app you came from.

The display dims when nobody has touched the orb for a while. Moving the orb wakes it.

## Managing an orb from Orb Manager

Click an orb in the **Orbs** list to open its card. The tabs are:

| Tab | What it does |
|---|---|
| **Orb** | the orb's name; its sound, with quiet hours in half-hour steps; its **Location**, set by search, this browser, or a click on the map beside it (the clock's time zone comes from it, and apps that need a place read it); and **App settings**, a page per installed app with every one of its settings, each with its help: the same ones the orb's menu shows, plus the ones you type (Weather's places, Flights' adsb.lol API key and where to get one) |
| **Wi-Fi** | move the orb to another network |
| **Apps** | the apps on this orb and in your library, one row each with its presses in fixed columns: **Install** or **Update** (amber when the library holds a newer build; the tab shows the count), **Uninstall**, the card copy, the library copy; **Import an app** (an `.orbapp` file) and **Restore bundled apps**. The apps on the orb come first, in the order the knob and the carousel walk them: drag a row by its ⠿ grip to move it (or focus the grip and use the arrow keys). Apps only on the card or in your library follow under **Not on this orb**. **Rotate apps** above the list turns rotation on, with how long the dial waits; while it is on, each app on the orb has a checkbox for whether the rotation stops on it. |
| **Themes** | each app's themes under its own tab, the app named over the list; **Refresh from Orb**, **Compose new theme** and **Import a theme** (an `.orbtheme` file) above it. A theme the library holds a newer bake of shows an amber **Update** |
| **Files** | the files on the orb's microSD card |
| **Firmware** | the version the orb runs; **Update firmware** lights up when Orb Manager carries a newer one |

When the orb is behind this Orb Manager, a strip above the tabs says what is out of date, and
**Update everything** brings it level in one go: the firmware first, then every app with an
update, in one progress panel that counts the steps. (App updates show once the Apps tab has
read the orb; the run checks them again before it starts.)

After any restart the orb opens the first app in your carousel order (set on the Apps tab).
Installing or removing an app reboots the orb, because apps load at startup. Uninstalling
an app also erases its settings and keys, so installing it again starts it fresh.

### The Theme Editor

The Theme Editor designs clock faces. Start from a preset, change the dial, hands,
complications, case and colours, and **Send to orb** on the Render step: it saves the design
to the library first, then bakes and sends it. **Save to library**, beside it, keeps the
design without sending; the start page only opens things. **Download .orbtheme** keeps a
file (the theme, with its design inside) that you can open again or share. Anything a theme can do, the editor can rebuild, so there is no "restore bundled
themes" button.

On the Finish step's **Sound** tab every sound (the tick, each quarter and the hour, the
strikes and the jumps) has its own **Your own** file and plays with ▶. **Back to built-in**
puts one sound back to the editor's own, and **Remove all your own sounds** clears every
file you added; either way the next Send carries none of those bytes. A **From scratch**
watch starts with its light **As designed**. Every theme carries a full-size, losslessly compressed picture of
itself, which the orb shows in the carousel and when you choose a theme; themes made before
firmware v1.2.20 need sending again from the editor (or **Rebake all** on the Themes tab). Sounds share the theme's room with the art, so
the tab counts what the bake stores and says when it is getting large (from 512 KB) or
excessive (from 2 MB, where the art may no longer fit); a single sound over ten seconds is
marked long on its own row.

## Your library

Orb Manager keeps the apps and themes it installs in a library folder:

| OS | Folder |
|---|---|
| Windows | `%AppData%\orb-manager` |
| macOS | `~/Library/Application Support/orb-manager` |
| Linux | `~/.config/orb-manager` |

The first run fills it with the apps and the default theme that come with that release.
After that it is yours:

- Delete something and it stays deleted. A new release does not put it back.
- A new release updates a shipped file only if you have not changed it.
- **Restore bundled apps** on the Apps tab puts back any shipped app you deleted.

## Updating

Download the new release and run it in place of the old one; your library stays where it
is. If the new release carries newer firmware, each orb's card lights **Update firmware**.
The update goes over Wi-Fi, and the orb keeps running its old firmware until the new
image has checked out.

## When something goes wrong

| Problem | Try |
|---|---|
| The orb is not in the list | Check that the orb and the computer are on the same network. On Windows, allow Orb Manager through the firewall. Use **Add an orb by its address** if your router blocks multicast. |
| **New orb** never appears for a plugged-in board | Try another cable (charge-only cables are common). On Linux, check the serial permission above. |
| The window does not open | Install Chrome, Edge, Brave or Chromium. Orb Manager needs one of them. |
| The orb says it has no card, or themes on the card go missing | Use a name-brand card: see [Which microSD card](#which-microsd-card). |
| An app shows as failed on the dial | The orb stopped an app that misbehaved twice. Press **retry** on the dial, or reinstall it from the Apps tab. |
| The orb is stuck or you want to start over | Plug it in by USB and use **Reset this orb** on its card. **Settings** forgets Wi-Fi and settings; **Firmware** also removes gorb-os, leaving a board you can set up again with **New orb**. |

On Windows the program's log is `%TEMP%\orb-manager.log`. On macOS and Linux, start it
from a terminal to see the log.

## Reporting a problem

Open an issue at <https://github.com/gregtakacs/gorb-os/issues/new/choose>. Say which
Orb Manager version you run (it is in the name of the file you downloaded), your
operating system, and the firmware version shown on the orb's Firmware tab. Questions and show-and-tell go in
[Discussions](https://github.com/gregtakacs/gorb-os/discussions).
