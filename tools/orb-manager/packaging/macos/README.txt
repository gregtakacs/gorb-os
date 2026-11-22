Orb Manager @VERSION@ for macOS
===============================

1. Drag "Orb Manager" into Applications.
2. Open it. It opens its own window; close the window to quit.

If macOS says it could not verify Orb Manager (a build that is not notarized):
choose Done, open System Settings > Privacy & Security, press Open Anyway beside
Orb Manager, then open it again. On macOS 14 and earlier, right-click Orb Manager,
choose Open, then Open again. You do this once.

Needs: macOS 12 or later, and Google Chrome, Microsoft Edge, Brave or Chromium.
Orb Manager draws its window with that browser; it does not install one.

The first time it runs, macOS asks whether Orb Manager may find devices on your
local network. Allow it: that is how it finds your orbs on your Wi-Fi. (Changed
your mind? System Settings > Privacy & Security > Local Network.)

Your library (the apps and themes Orb Manager puts on an orb, and anything you
import) lives in ~/Library/Application Support/orb-manager. The first run fills
it with the apps and the default theme that come with this release. Delete
something there and it stays deleted; a later release only updates files you
have not changed. To get the shipped set back, delete that folder.

Plug an orb in with a USB-C data cable to flash or set it up. No driver is
needed.

Using it, step by step: https://github.com/gregtakacs/gorb-os/blob/main/docs/user-guide.md
Problems and ideas: https://github.com/gregtakacs/gorb-os/issues

Licences: LICENSE.txt (Orb Manager), THIRD_PARTY_NOTICES.txt, and NOTICE.txt
(the built-in shelf apps that are not under LICENSE, each with its own licence).
