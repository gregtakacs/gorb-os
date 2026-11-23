package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log"
	"net/http"
	"strings"
	"time"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/esprom"
	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/firmware"
	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbbind"
	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbfleet"
)

// flashRequest is the UI's flash job. Mode selects the image set; Port is the
// serial device to write to. The tool flashes whatever port the caller names —
// a user owns the orb on their own cable. The only automatic guard is a
// per-port lock, so a concurrent operation can't share the wire mid-flash.
type flashRequest struct {
	Port string `json:"port"`
	// Mode is accepted but fixed: an end user always writes the whole manifest.
	// The app-only reflash is bench behaviour and lives on in orbflash -mode app.
	Mode string `json:"mode"`
	Wipe bool   `json:"wipe"` // also ROM-erase the NVS partitions (factory reset)
	// Name is the word the operator chose for this board. The hub writes it onto
	// the chip over the same cable that carried the firmware, before the flash
	// reports done, so the orb is never loose with no name — not even while it
	// is still on the provisioning AP. Empty means leave the name alone, which
	// only a reflash of a board that already has one may do.
	Name string `json:"name"`
	// Fresh marks the New Orb flow's request: a blank board's first flash. The
	// name is mandatory on exactly this request, and this is where that rule is
	// enforced — a client-side gate alone is a gate a second tab walks around.
	Fresh bool `json:"fresh"`
	// Confirm is the operator's yes to flashing a board that already runs this
	// firmware, or a newer one (F11). Without it such a flash is refused before
	// the cable is touched and the stream says what to ask; see cableFlashAsk.
	Confirm bool `json:"confirm"`
}

// cableRunningFW is the firmware the board on this cable last reported: the
// sighting names the board's MAC, and the fleet row keeps the stamp its status
// reads, announcements and boot banners folded in. "" when nothing is known —
// a blank board, a stranger, a board this hub never heard from.
func (s *Server) cableRunningFW(port string) string {
	if s.cables == nil || s.cables.list == nil || s.fleet == nil {
		return ""
	}
	seen, _ := s.cables.refresh(time.Now())
	for _, c := range seen {
		if c.port == port && c.mac != "" {
			if row, ok := s.fleet.Look(c.mac); ok {
				return strings.TrimSpace(row.FW)
			}
		}
	}
	return ""
}

// cableFlashAsk is F11's rule (Bronze bench 2026-11-20; greg: "should probably
// prompt but allow over cable"). The cable may write anything (ruling 53), but a
// board that already runs the incoming firmware, or a newer one, is asked about
// first: the orb's own order (firmware.Order) says identical or ask, and the
// request must carry confirm. Over Wi-Fi the same pair is refused outright by
// /api/orb/update; nothing here changes that. The answer is the event the page
// turns into its prompt, or nil when the flash may go ahead.
func cableFlashAsk(running, incoming string, confirm bool) map[string]any {
	if confirm || running == "" || incoming == "" {
		return nil
	}
	order := firmware.Order(running, incoming)
	var ask map[string]any
	switch order {
	case firmware.OrderIdentical:
		ask = sayFrame("confirm", "hub.line.flash.ask-identical", "running", running)
	case firmware.OrderAsk:
		ask = sayFrame("confirm", "hub.line.flash.ask-older", "running", running, "incoming", incoming)
	default:
		return nil
	}
	ask["running"], ask["incoming"], ask["verdict"] = running, incoming, string(order)
	return ask
}

// handleFlash runs one flash, streaming newline-delimited JSON events so the UI
// can render progress. Before touching the wire it checks the plan resolves and
// the port is free — no identity is required: a user flashes the orb in front of
// them. The bundle's own sha256 and descriptor are what /api/build already showed
// the operator, and they are re-read from the same bytes this write sends.
func (s *Server) handleFlash(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, hubSay("hub.http.post-only"), http.StatusMethodNotAllowed)
		return
	}
	var req flashRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		http.Error(w, hubSay("hub.refuse.bad-request", "err", err.Error()), http.StatusBadRequest)
		return
	}
	flusher, ok := w.(http.Flusher)
	if !ok {
		http.Error(w, hubSay("hub.http.streaming-unsupported"), http.StatusInternalServerError)
		return
	}
	w.Header().Set("Content-Type", "application/x-ndjson")
	w.Header().Set("Cache-Control", "no-store")
	send := func(kind, msg string) {
		_ = json.NewEncoder(w).Encode(map[string]string{kind: msg})
		flusher.Flush()
	}
	// say sends a frame whose sentence is words (sayFrame, portErrFrame); send stays for
	// the frames that are data, and for the lines the flasher and the orb wrote themselves
	say := func(frame map[string]any) {
		_ = json.NewEncoder(w).Encode(frame)
		flusher.Flush()
	}

	if req.Port == "" {
		say(sayFrame("error", "hub.refuse.no-serial-port-selected"))
		return
	}

	// A blank board's first flash must name it. Enforced here, before any lock
	// is claimed or wire is touched, so the refusal costs nothing and cannot be
	// bypassed by any client — the button on the page is courtesy, this is the
	// rule. A name sent on any flash is checked against the DEVICE's rules
	// first, so an orb never accepts a word the page then cannot display.
	req.Name = strings.TrimSpace(req.Name)
	if req.Fresh && req.Name == "" {
		say(sayFrame("error", "hub.line.flash.new-orb-needs-a-name"))
		return
	}
	if req.Name != "" {
		clean, nerr := orbfleet.CleanName(req.Name)
		if nerr == nil {
			nerr = orbfleet.CheckNameASCII(clean)
		}
		if nerr != nil {
			say(sayFrame("error", "hub.line.flash.name-refused", "err", nerr.Error()))
			return
		}
		req.Name = clean
	}

	// F11: a same-version or older flash waits for the operator's yes, asked
	// before any lock is claimed, so a stale tab cannot skip the prompt. A blank
	// board's first flash has nothing to compare and is never asked.
	if !req.Fresh {
		if fb := s.firmwareBundle(); fb != nil {
			if ask := cableFlashAsk(s.cableRunningFW(req.Port), fb.Version, req.Confirm); ask != nil {
				_ = json.NewEncoder(w).Encode(ask)
				flusher.Flush()
				return
			}
		}
	}

	// Claim the cable. This is the in-process belt to orbbind's cross-process
	// flock: it gives the operation a cancel handle and a state the UI can show,
	// and it lets a second cable be flashed while this one is busy. The request
	// context is the parent, so closing the panel is itself a cancellation.
	job, ctx, oerr := s.ops.start(r.Context(), req.Port, opFlash, 0)
	if oerr != nil {
		say(portErrFrame(oerr))
		return
	}
	defer s.ops.finish(job)

	b, plan, err := s.planFor(req.Mode)
	if err != nil {
		say(portErrFrame(err))
		return
	}

	// One exclusive lock per physical port, keyed to the port itself — not to
	// who owns it. A concurrent flash/provision on the same cable would corrupt
	// the write, so it is refused; everything else (identity, ownership) is the
	// user's business, not the tool's. LockPort canonicalizes the by-id vs tty
	// spelling internally so both paths lock onto the same device.
	var opts esprom.Options
	// PressPort, not LockPort: a second hub's background sweep holds this flock for
	// the length of a round, and a refusal told the operator their own press was the
	// problem. The press flag stops every hub's sweep from starting a round; the wait
	// covers the one already in flight.
	portLock, perr := orbbind.PressPort(ctx, req.Port, pressWindow)
	if perr != nil {
		send("error", perr.Error())
		return
	}
	defer portLock.Release()

	pt, oerr := esprom.OpenPort(req.Port)
	if oerr != nil {
		send("error", oerr.Error())
		return
	}
	defer pt.Close()

	opts.Plan = plan
	opts.Ctx = ctx
	// The factory reset resolves its targets from the partition table inside the
	// very bundle being flashed, never from constants and never from a build dir.
	// A stale table could otherwise point the erase at a region the new layout
	// uses for something else. An ordinary flash must still keep the orb's
	// credentials and tz alive, so it erases nothing.
	if req.Wipe {
		regions, werr := esprom.NvsRegions(b.PartitionTable())
		if werr != nil {
			send("error", werr.Error())
			return
		}
		opts.Wipe = regions
	}
	opts.OnEvent = func(m string) { send("log", m) }
	// The chip's eFuse MAC is its station MAC, so it is the join key between
	// the flashed device and the LAN entry /api/watch looks for. Emit it as
	// soon as the ROM hands it over — a later failed write must not lose it.
	var flashedMAC string
	opts.OnMAC = func(m [6]byte) {
		flashedMAC = fmt.Sprintf("%02x:%02x:%02x:%02x:%02x:%02x", m[0], m[1], m[2], m[3], m[4], m[5])
		send("mac", flashedMAC)
	}
	opts.OnProgress = flashProgressSender(send, plan)
	// Read the boot console on the port still held across the reset (Session
	// calls this right after its HardReset). It yields the one-shot verdict the
	// AP/provisioning UI needs — a later /api/watch cannot re-reset a booted orb
	// — and is also the console pane the onboarding flow shows.
	var bootAP string
	var bootAssocSeen bool
	var bootIP string
	var bootName string
	var bootNetworks []esprom.ScanNet
	var provscanEnd bool
	opts.ObserveBoot = func(line string) bool {
		say(sayFrame("log", "hub.line.serial.console", "line", line))
		if bootAP == "" {
			bootAP = provisioningSSID(line)
		}
		if bootName == "" {
			if nm, ok := esprom.ParseOrbName(line); ok {
				bootName = nm
			}
		}
		if !bootAssocSeen && stationJoinedLine(line) {
			bootAssocSeen = true
			if ip, ok := esprom.ParseOrbIP(line); ok {
				bootIP = ip // the orb's lease, read off its own console over USB
			}
		}
		if sn, ok := esprom.ParsePROVSCAN(line); ok {
			bootNetworks = append(bootNetworks, sn)
		}
		if strings.Contains(line, "PROVSCAN-END") {
			provscanEnd = true
		}
		// Stop early on a definite outcome. A station that joined needs no
		// further reading; a provisioning orb we wait for its scan to close
		// (PROVSCAN-END) so the wired picker has the list — stopping at the AP
		// banner alone would cut the boot scan off before it printed anything.
		return bootAssocSeen || (bootAP != "" && provscanEnd)
	}

	say(sayFrame("log", "hub.line.flash.flashing-images", "n", len(plan.Images), "port", req.Port))
	if err := esprom.Session(pt, opts); err != nil {
		if esprom.IsCancelled(err) {
			// Say what happened, and say what state the orb is in: the chip is
			// still in the ROM, so a reflash is always safe and nothing half-
			// written will boot.
			say(sayFrame("error", "hub.line.flash.cancelled"))
			return
		}
		send("error", err.Error())
		return
	}
	if flashedMAC != "" {
		// A flash changes what the orb runs, so the identity cached for this
		// port is now stale: a re-probe must re-read it rather than repeat the
		// version from before the flash.
		s.identities.forget(req.Port)
		// Then record what this write actually installed, because the hub knows
		// it without paying a reboot and the descriptor does not: the eFuse MAC
		// and the USB product id survive any reflash, so a board written with
		// firmware that is not gorb-os keeps announcing itself to the host as an
		// orb on this lead. This record is the only thing that says otherwise,
		// and it is what lets the fleet drop the cable and the New Orb door reopen.
		s.identities.doneFlash(req.Port, esprom.OrbInfo{
			IsOrb:   !b.Foreign,
			Project: b.Project,
			Version: b.Version,
			Reason:  flashReason(b),
			MAC:     macNorm(flashedMAC),
		})
		if b.Foreign {
			// Nothing else about this chip is an orb fact. Stamping it remembered
			// or cable-confirmed would re-file the row the operator is about to
			// want gone, and would tell storeProvesOrb the chip has been an orb on
			// the strength of a flash that made it not one. The boot verdict goes
			// too: no orb printed that console, and /api/watch must not send
			// onboarding down a branch for a board running a demo. The cable
			// record in the store deliberately SURVIVES, because it is the lead a
			// later reflash back to gorb-os has to find.
			s.forgetBoot(macNorm(flashedMAC))
			say(sayFrame("log", "hub.line.flash.foreign-image", "project", b.Project))
		} else {
			s.setBoot(macNorm(flashedMAC), bootAP, bootAssocSeen, bootIP, bootNetworks)
			// The eFuse read that named this flash is a cable sighting too: the
			// board that was just written is the board the hub has proof of,
			// whatever a later announcement chooses to say about where it is.
			s.markCable(flashedMAC)
			// And a board this hub just wrote firmware into carries proof its chip
			// has been an orb. storeProvesOrb reads that mark, and it is what tells
			// this cable apart from a blank awaiting New Orb while the lead is in.
			// The mark buys no line in state.json: only an address does (the rule,
			// bench 2026-10-15), so a board left on provisioning with nothing to
			// dial is off the card until it speaks again.
			// Was this chip already an orb on this hub's books? If not, this flash is an
			// ADOPTION and the board is owed the shipped baseline and nothing else; if it
			// was, the flash is an upgrade and the registry, the enable words and the
			// owner's card files all stand exactly as they were. Nothing the board can
			// answer tells the two apart — a reflash leaves `apps` and `storage` standing
			// by design (the bundle writes 0x0, 0x8000, 0x11000, 0x20000 and nothing else),
			// and the read that would tell them apart has to happen BEFORE the mark below
			// files the chip as proven. Asked here, answered into the slate set, spent by
			// the join-time install. See cleanslate.go.
			if s.fleet != nil {
				if prior, known := s.fleetKnown(macNorm(flashedMAC)); !known || !storeProvesOrb(prior) {
					s.slate.mark(macNorm(flashedMAC))
					say(sayFrame("log", "hub.line.flash.first-flash-on-chip"))
				}
			}
			if s.fleet != nil {
				if werr := s.fleet.MarkRemembered(macNorm(flashedMAC)); werr != nil {
					log.Printf("orb-manager: %s was flashed but not remembered: %v", flashedMAC, werr)
				}
			}
			// And an orb flash is the evidence that ends a lonely mark: the chip
			// this hub left minding a display now runs an orb again.
			s.lonely.clear(macNorm(flashedMAC))
		}
	}
	// Name the board over the same lead, now that the app it just wrote is
	// booting. The serial command door (orb_net.c) is armed for the whole life
	// of the app, so the line lands whether the board came up provisioning or
	// station. A foreign image has no such door: asking it for a NAME-ACK buys a
	// guaranteed miss and a log line blaming the operator for a name the hub
	// never had any way to write. This happens BEFORE the done event so a client
	// that closes the dialog on done can never race the write out of existence,
	// and a refused name is said in the stream rather than discovered by the
	// fleet list.
	if req.Name != "" && !b.Foreign {
		nctx, ncancel := context.WithTimeout(context.Background(), 20*time.Second)
		defer ncancel()
		nline := esprom.SerialLine("NAME", esprom.ProvField(req.Name))
		nres, nerr := esprom.RunCommand(nctx, pt, nline, []string{"NAME-ACK"}, func(l string) {
			say(sayFrame("log", "hub.line.serial.console", "line", l))
		})
		if nerr == nil && nres != nil && nres.Ack && nres.Nak == "" {
			say(sayFrame("log", "hub.line.flash.named", "name", req.Name))
			// The chip holds the word; the card must not wait on a LAN poll to say
			// so. A flash-time name that lands only in NVS leaves the store row
			// nameless, and a nameless cable-only row proves nothing to
			// storeProvesOrb — which is how a board the operator has already set up
			// stays offered on the New Orb picker as a blank to adopt. This is the
			// same fold the /api/orb/cmd NAME ack performs; the flash dialog speaks
			// to the chip directly, so it owes the store the write itself.
			if flashedMAC != "" && s.fleet != nil {
				if _, _, werr := s.fleet.NoteDeviceName(macNorm(flashedMAC), req.Name); werr != nil {
					say(sayFrame("log", "hub.line.flash.name-not-on-card", "name", req.Name, "err", werr.Error()))
				} else {
					s.saveState()
				}
			}
		} else {
			// why is the lower layer's own error text, or a phrase of the hub's (a sentence of
			// its own, riding in the line's vars as words)
			var why any = refuse("hub.line.flash.no-name-ack")
			if nerr != nil {
				why = nerr.Error()
			} else if nres != nil && nres.Nak != "" {
				why = refuse("hub.line.flash.orb-refused-name", "nak", nres.Nak)
			}
			say(sayFrame("log", "hub.line.flash.name-missed", "name", req.Name, "why", why))
		}
	}
	// A re-flash preserves NVS, so a board that already had a name says it again on
	// its boot banner a moment after the reset. When the operator typed nothing, that
	// banner is the word the card was missing — the case the blank card came from: a
	// board named on one bench, plugged into another, and shown as unnamed forever
	// because nothing read the chip. A name the operator typed in this dialog already
	// went to the chip and was folded above, so the banner only speaks when they did not.
	if req.Name == "" && bootName != "" && flashedMAC != "" {
		if s.foldBootName(flashedMAC, bootName) {
			s.saveState()
			say(sayFrame("log", "hub.line.flash.introduced-itself", "name", bootName))
		}
	}
	say(sayFrame("done", "hub.line.flash.complete"))
}

// portErrFrame is a stream's error frame for err: a coded refusal (the cable's claim, the
// plan) carries its code and vars beside the English, so the page draws it through the
// words; any other error (the port lock's, the flasher's) is that layer's own text.
func portErrFrame(err error) map[string]any {
	var r *hubRefusal
	if errors.As(err, &r) {
		return map[string]any{"error": r.Error(), "code": r.Code, "vars": r.Vars}
	}
	return map[string]any{"error": err.Error()}
}

// flashReason words the identity record a flash leaves behind, in the voice of the
// hub that wrote the chip rather than of a banner it overheard. handlePorts puts it
// on the port entry as `reason`, so this is the sentence an operator reads when the
// card says what it thinks is running and why it thinks so.
func flashReason(b *firmware.Bundle) string {
	if b == nil {
		return hubSay("hub.line.flash.flashed-by-this-hub")
	}
	if b.Foreign {
		return hubSay("hub.line.flash.flashed-foreign", "project", b.Project)
	}
	return hubSay("hub.line.flash.flashed-by-this-hub")
}

// planFor resolves the flash manifest for a mode out of the selected firmware
// bundle — the bytes the binary shipped with, or the one the user picked. It
// returns the bundle beside the plan so a factory reset erases regions of the
// same artifact being written, even if a new firmware is picked mid-flash.
//
// It never consults an ESP-IDF build dir: offsets and geometry come from the
// manifest that travelled inside the same bundle, so they still cannot drift
// from the images they describe (the serflash.sh lesson), and an end user needs
// nothing installed but this app.
func (s *Server) planFor(mode string) (*firmware.Bundle, esprom.FlashPlan, error) {
	b := s.firmwareBundle()
	if b == nil {
		return nil, esprom.FlashPlan{}, refuse("hub.refuse.no-firmware-loaded")
	}
	// Always the full manifest. A partial write is the thing that leaves an orb
	// bricked-looking, and an end user has no way to know which half they asked
	// for; the bench keeps that rope on purpose, in orbflash -mode app.
	if mode != "" && mode != "full" {
		log.Printf("orb-manager: ignoring flash mode %q - the hub always writes the full manifest", mode)
	}
	return b, b.Plan(), nil
}
