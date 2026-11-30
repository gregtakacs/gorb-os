# Moving an orb to another network, and pairing by invite (owner 2026-11-30, outstanding, v1.9.16)

Owner rulings, 2026-11-30. Ruled, not built.

## W1. A safe switch, never the hotspot first
- The orb's page (phone) and Orb Manager change networks the same way: the orb **scans while it
  stays connected**, the owner picks a network and types its password, and the orb **tries** it.
  A network is saved only once the orb has an address on it (today's join already waits for the
  lease). **If the try fails, the orb goes back to the network it was on**, and the page says so.
- The hotspot with a code on the glass ("Set up again") stays only as the last resort, for an orb
  that can reach no network.
- Moving to a network the caller's device is not on loses that device's reach to the orb; the
  page and Orb Manager say so before the owner confirms.

## W2. Orb Manager
- The orb's settings page shown inside Orb Manager has no Wi-Fi row.
- Orb Manager's Firmware tab gets a Wi-Fi panel: over the network first (W1's safe switch, through
  the paired relay), and over USB when the orb is on the cable (the setup's cable write), which is
  also the only route for an orb that can reach no network. Nobody is asked to plug in unless USB
  is the only way left.
- After a move Orb Manager finds the orb again by its MAC (its pairing is keyed by MAC,
  `pairings.json`, and the settings origin is per MAC), when the computer is on the new network.

## W3. The glass shows where the orb went
- After a network change succeeds, the glass shows a QR code for `http://<new address>/` and the
  address in words, for 2 minutes or until the knob is pressed or turned.
- The QR carries a **pairing invite** (W4) in its fragment, so the phone that scans it is paired at
  the new address in one step (a phone's pairing lives in that address's browser storage,
  `orbpair:v1`, so a new address needs a new pairing). Standing at the orb is the trust today's
  knob press already gives.

## W4. Pair a new device by invite, no press
- On a paired device's page (phone or Orb Manager), Paired devices gains **Pair new device**. The orb
  mints a one-time invite (random, at least 128 bits, usable once, valid 2 minutes) and gives it
  only to an already-paired caller (a signed request); closing the invite cancels it.
- The page shows a QR for `http://<orb address>/#invite=<invite>`. The invite rides the fragment,
  which a browser never sends, so it never crosses the network.
- The scanning phone runs today's X25519 pairing (k2-design §3) and, instead of the six-digit
  match and the knob press, proves it holds the invite (a MAC keyed by the invite over the
  handshake transcript). The orb checks it, pairs, and burns the invite. **No press** (owner).
- The glass briefly shows "Paired: <name>", and the device appears in Paired devices with Remove.
- Accepted risk: whoever photographs the QR within its 2 minutes can pair first.

## W5. Orb Manager's colours start in System
Orb Manager (and the editors that wear `ui@1/theme.js`) follows the computer's light or dark
setting until the owner picks one with the switch (today it starts in Light).
