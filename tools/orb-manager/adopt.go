package main

// Adopting a board the hub cannot hear.
//
// The fleet is normally built by ears: an mDNS announce lands, a cable sweep
// attributes a MAC, a row appears without anyone pressing anything. Both ears can
// fail at once for reasons that have nothing to do with the orb — a network that
// blocks multicast, a board that took a new lease while its announce stayed
// broken — and the board is sitting right there at an address the operator can
// read off their router. These two routes are the mouth: the operator names an
// address, the hub asks it who it is, and only the orb's own answer decides
// whether a row is created or the dialog says no.
//
//  1. POST /api/orb/add {ip} — ask one address to identify itself. Only an orb
//     answering its own /api/v1 status earns a fleet row and a grant, and the
//     row is written with the identity in the reply, not with whatever was typed.
//  2. POST /api/orb/update {ip, force} — move one orb onto the firmware this hub
//     carries, over the LAN, through the device's own staging endpoint. The page
//     never posts a raw image, so the proxy's standing refusal of /api/v1/ota
//     stays exactly where the security comment wants it: the only route that
//     pushes an image is this one, it dials addresses the hub already grants, it
//     flashes bytes from the hub's own verified bundle, and the device still
//     validates the image before it will boot it.

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"net"
	"net/http"
	"strings"
	"sync"
	"time"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/firmware"
	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbfleet"
	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbmdns"
	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbnet"
)

// handleOrbAdd is the Add-by-IP dialog's door. The address must be a plain IPv4
// literal, and the addresses this machine could never meaningfully dial are
// refused in words here, so the dialog reports them as its own refusals rather
// than as a mysterious timeout eight seconds later.
func (s *Server) handleOrbAdd(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, hubSay("hub.http.post-only"), http.StatusMethodNotAllowed)
		return
	}
	var req struct {
		IP string `json:"ip"`
	}
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		s.jsonErrOf(w, refuse("hub.refuse.bad-request", "err", err.Error()))
		return
	}
	ip := strings.TrimSpace(req.IP)
	if !isIPv4(ip) {
		s.jsonRefuse(w, refuse("hub.refuse.that-is-not-an-ipv4-address", "ip", ip), nil)
		return
	}
	// The addresses that can never be a board: the wildcard, multicast, and the
	// broadcast address. Loopback is deliberately absent from this list — the
	// bench fake orb is served from here, and the token-gated dialog was always
	// as trustworthy pointed at 127.0.0.1 as the typed box it replaces.
	if ip == "0.0.0.0" || strings.HasPrefix(ip, "224.") || strings.HasPrefix(ip, "255.") {
		s.jsonRefuse(w, refuse("hub.refuse.not-an-address-an-orb-can-hold", "ip", ip), nil)
		return
	}
	st, err := s.device.Status(ip)
	if err != nil {
		// The one sentence the dialog needs: nothing was learned, nothing was
		// granted, try another address. A wrong typing costs a round-trip and
		// nothing else — the grant set does not move on a failed check.
		s.jsonRefuse(w, refuse("hub.refuse.no-orb-answering-at-ip", "ip", ip, "why", plainDialError(err)), nil)
		return
	}
	// A board that answers as an orb but reports no MAC gets a grant and no row:
	// the fleet keys on the chip, and a row with no key is two boards fighting
	// over one address-book entry the day the second one appears.
	mac, badMac := orbmdns.CanonicalMAC(st.MAC)
	known := false
	if badMac == "" {
		_, known = s.fleetKnown(mac)
	}
	if badMac == "" && !known {
		if _, err := s.fleet.Observe(orbfleet.Observation{
			MAC: mac, IP: ip, FW: st.FW, State: st.State,
			Instance: "orb-" + mac[len(mac)-6:], At: time.Now(),
		}); err != nil {
			s.jsonRefuse(w, refuse("hub.refuse.the-orb-refused-to-join-the-fleet", "ip", ip, "why", err.Error()), nil)
			return
		}
	}
	if badMac == "" && st.Name != "" {
		if _, _, err := s.fleet.NoteDeviceName(mac, st.Name); err != nil {
			s.jsonRefuse(w, refuse("hub.refuse.its-name-would-not-fold", "ip", ip, "why", err.Error()), nil)
			return
		}
	}
	// A grant bound to a MAC is a commitment to THIS board at this address, which
	// is the only kind worth making from a typed one: the cross-lock in mayDial
	// refuses the moment the lease moves to a different board. A board with no
	// MAC still earns an unbound grant — dial-able and honest about being
	// unverified, exactly like the typed address of the old Load box.
	bind := ""
	if badMac == "" {
		bind = mac
	}
	s.grants.learnAs(ip, bind)
	s.setOrbIP(ip)
	s.saveState()
	s.wakeOrbs()
	row := map[string]any{"ip": ip, "mac": bind, "fw": st.FW, "name": st.Name,
		"inFleet": known}
	if badMac != "" {
		note := refuse("hub.line.update.reported-no-mac") // the English, and its words for a page
		row["note"], row["code"], row["vars"] = note.Error(), note.Code, note.Vars
	}
	s.jsonOK(w, row)
}

// plainDialError trims the package prefix off an orbnet error so the dialog's
// sentence is a refusal an operator can read, not a Go string.
func plainDialError(err error) string {
	msg := err.Error()
	if i := strings.Index(msg, ": "); i >= 0 && strings.HasPrefix(msg, "orbnet:") {
		msg = msg[i+2:]
	}
	return msg
}

// netWhy says why a dial to an orb got no answer, in the owner's words (bench v1.9.16c:
// "orb unreachable: Post "http://…/api/v1/wifi/join": context deadline exceeded" reached
// the page). The raw error stays in the hub's log; the page gets one of five sentences.
func netWhy(err error) string {
	if err == nil {
		return hubSay("hub.refuse.why-net-failed")
	}
	msg := strings.ToLower(err.Error())
	var ne net.Error
	switch {
	case errors.Is(err, context.DeadlineExceeded) || (errors.As(err, &ne) && ne.Timeout()) ||
		strings.Contains(msg, "timeout") || strings.Contains(msg, "deadline exceeded"):
		return hubSay("hub.refuse.why-net-timeout")
	case strings.Contains(msg, "connection refused"):
		return hubSay("hub.refuse.why-net-refused")
	case strings.Contains(msg, "no route to host") || strings.Contains(msg, "network is unreachable") ||
		strings.Contains(msg, "host is down") || strings.Contains(msg, "unreachable"):
		return hubSay("hub.refuse.why-net-no-route")
	case strings.Contains(msg, "connection reset") || strings.Contains(msg, "broken pipe") ||
		strings.Contains(msg, "eof") || strings.Contains(msg, "forcibly closed"):
		return hubSay("hub.refuse.why-net-dropped")
	}
	return hubSay("hub.refuse.why-net-failed")
}

// handleOrbUpdate stages this hub's app image into the orb's spare slot over the
// LAN, and reboots only after the device has validated it — the same two-request
// shape orb_net.c's h_ota documents, kept as two requests server-side so a bad
// upload never costs a household its clock.
func (s *Server) handleOrbUpdate(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, hubSay("hub.http.post-only"), http.StatusMethodNotAllowed)
		return
	}
	if strings.Contains(r.Header.Get("Accept"), "application/x-ndjson") {
		s.streamOrbUpdate(w, r)
		return
	}
	s.orbUpdate(w, r)
}

// updStreamEvery is how often a streamed update reports the bytes the orb has taken.
var updStreamEvery = 400 * time.Millisecond

// streamOrbUpdate is the update the page can watch (bench v1.9.16d, M2: the bar sat at 0%
// for the whole 76 s upload). The page used to poll /api/orb/update/progress beside the
// POST, and a poll in a background tab or behind the browser's own connection limit never
// came back until the POST had ended. Asked with Accept: application/x-ndjson, the POST
// itself answers a line {"progress":{phase,sent,total,pct}} whenever the figures move,
// and then one {"status":<code>,"final":<the reply the plain POST gives>}.
func (s *Server) streamOrbUpdate(w http.ResponseWriter, r *http.Request) {
	raw, err := io.ReadAll(io.LimitReader(r.Body, 64<<10))
	if err != nil {
		s.jsonErrOf(w, refuse("hub.refuse.bad-request", "err", err.Error()))
		return
	}
	var peek struct {
		IP string `json:"ip"`
	}
	_ = json.Unmarshal(raw, &peek)
	ip := strings.TrimSpace(peek.IP)
	rc := http.NewResponseController(w)
	w.Header().Set("Content-Type", "application/x-ndjson")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(http.StatusOK)
	var wmu sync.Mutex
	send := func(ev map[string]any) {
		wmu.Lock()
		defer wmu.Unlock()
		_ = json.NewEncoder(w).Encode(ev)
		_ = rc.Flush()
	}
	stop := make(chan struct{})
	ticked := make(chan struct{})
	go func() {
		defer close(ticked)
		t := time.NewTicker(updStreamEvery)
		defer t.Stop()
		last := ""
		for {
			if snap := s.uploadSnapshot(ip); snap != nil {
				if key := fmt.Sprint(snap["phase"], snap["sent"], snap["total"]); key != last {
					last = key
					send(map[string]any{"progress": snap})
				}
			}
			select {
			case <-stop:
				return
			case <-r.Context().Done():
				return
			case <-t.C:
			}
		}
	}()
	inner := r.Clone(r.Context())
	inner.Body = io.NopCloser(bytes.NewReader(raw))
	inner.ContentLength = int64(len(raw))
	inner.Header.Del("Accept")
	rec := &capturedReply{code: http.StatusOK, hdr: http.Header{}}
	s.orbUpdate(rec, inner)
	close(stop)
	<-ticked
	final := json.RawMessage(rec.body.Bytes())
	if !json.Valid(final) {
		b, _ := json.Marshal(map[string]any{"ok": false, "error": strings.TrimSpace(rec.body.String())})
		final = b
	}
	send(map[string]any{"status": rec.code, "final": final})
}

// capturedReply holds one handler's whole reply so a stream can carry it as its last line.
type capturedReply struct {
	hdr  http.Header
	code int
	body bytes.Buffer
}

func (c *capturedReply) Header() http.Header         { return c.hdr }
func (c *capturedReply) Write(b []byte) (int, error) { return c.body.Write(b) }
func (c *capturedReply) WriteHeader(code int)        { c.code = code }

// orbUpdate is the update itself, answered as one JSON reply.
func (s *Server) orbUpdate(w http.ResponseWriter, r *http.Request) {
	var req struct {
		IP    string `json:"ip"`
		Force bool   `json:"force"`
	}
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		s.jsonErrOf(w, refuse("hub.refuse.bad-request", "err", err.Error()))
		return
	}
	ip := strings.TrimSpace(req.IP)
	if !isIPv4(ip) {
		s.jsonRefuse(w, refuse("hub.refuse.not-an-ipv4-address", "ip", ip), nil)
		return
	}
	// The same gate every other off-box dial passes: granted, and not contradicted
	// by the fleet. /api/orb/update is the one route that may reach /api/v1/ota,
	// and it reaches no address this hub has not already committed to.
	if ok, why := s.mayDialSaid(ip); !ok {
		s.jsonErrOf(w, why)
		return
	}
	b := s.firmwareBundle()
	if b == nil {
		s.jsonRefuse(w, refuse("hub.refuse.this-hub-carries-no-firmware"), nil)
		return
	}
	app := b.AppImage()
	if len(app) == 0 {
		// Two different reasons, and the operator can only act on the right one:
		// a bundle whose manifest names no app image is a broken file, while a
		// whole-flash image is exactly what it claims and simply has no separable
		// slot to push. Say which, so the fix is in the message.
		if b.Merged {
			s.jsonRefuse(w, refuse("hub.refuse.whole-flash-has-no-app-slot"), nil)
			return
		}
		s.jsonRefuse(w, refuse("hub.refuse.no-app-image-to-push"), nil)
		return
	}
	// The device answers for itself before anything is written, and its reply is
	// the input to the version gate: the hub refuses a downgrade or a no-op on
	// the orb's own reported stamp, not the fleet's cached one.
	st, err := s.device.Status(ip)
	if err != nil {
		s.jsonRefuse(w, refuse("hub.refuse.no-orb-answering-at-ip", "ip", ip, "why", plainDialError(err)), nil)
		return
	}
	verdict := firmware.Compare(firmware.Release{Version: st.FW}, b.Release())
	// The gate itself is the orb's order, not the hub's older release comparison
	// (docs/signing.md §5, ruling 56): identical is refused with or without
	// force, and everything the orb would take only after a knob press is refused
	// without it. Compare stays because the refusal reports the case in the
	// verdict word the page already reads.
	order := firmware.Order(st.FW, b.Version)
	switch order {
	case firmware.OrderIdentical:
		// The one refusal on this route that force does not reach. Two builds of
		// one release are not this pair — they differ byte for byte, the orb
		// takes the second under force — and an orb that reports the stamp we
		// carry has nothing to gain from a reboot.
		s.jsonRefuse(w, refuse("hub.refuse.already-runs-this-firmware", "ip", ip, "fw", st.FW), map[string]any{
			"verdict": string(order), "overridable": false,
		})
		return
	case firmware.OrderAsk:
		if req.Force {
			break
		}
		// The refusal that has a second press behind it. The verdict travels as
		// a field rather than only as prose so the page can offer that press
		// without parsing a sentence, and so a scripted caller sees the same
		// structure; the old Compare word names the case where it has one
		// ("downgrade", or "same-version" for another build of one release), and
		// a stamp no parser read is the third word, "unknown". Rollback is
		// enabled in the bootloader, which is what makes pushing anyway a
		// recoverable act rather than a leap of faith — but the orb still asks,
		// and the sentence says so before anyone spends a reboot.
		word := string(firmware.VerdictUnknown)
		switch verdict {
		case firmware.VerdictDowngrade, firmware.VerdictSameVersion:
			word = string(verdict)
		}
		s.jsonRefuse(w, refuse("hub.refuse.pushing-it-needs-a-knob-press", "ip", ip, "fw", st.FW, "version", b.Version), map[string]any{
			"verdict": word, "overridable": true,
			"from": st.FW, "to": b.Version,
		})
		return
	}

	// h_ota takes Content-Length and erases exactly that much, so the client must
	// be the patient one: the 8-second management budget would cancel every
	// honest update while the flash is still writing. s.ota is that budget.
	//
	// The tracker is this push's shadow: every phase transition and every byte
	// the transport consumes lands here, and the page reads it back over
	// /api/orb/update/progress while this POST is still open. The orb itself
	// cannot carry that report — h_ota holds the one httpd task for the whole
	// upload, so the board answers no status request while its flash is written
	// — which leaves the writer's byte count as the only live figure on the wire.
	ctx, cancel := context.WithTimeout(r.Context(), otaTimeout)
	defer cancel()
	if order == firmware.OrderAsk {
		// Forced, so the hub posts — but the yes is not the hub's to give: the
		// orb paints a card and waits for the knob. Ruling 56 records every
		// allowed downgrade on both sides of the wire, so the hub logs its half
		// here, and the tracker carries the phase the page shows while the POST
		// is open: an upload that will not finish until someone touches the orb
		// is a different wait than one that is writing flash.
		log.Printf("orb-manager: downgrade over Wi-Fi %s: %s -> %s (forced; the orb asks for a knob press)",
			ip, st.FW, b.Version)
		s.updSet(ip, "confirm on the orb", st.FW, b.Version, 0, int64(len(app)))
	}
	// i8 bench F24: a question card on the glass refuses the OTA (F18), and a refused
	// upload still makes the orb drain the whole image on its one server task. Read the
	// orb's status first and refuse here, with its own sentence, before a byte is sent.
	if fresh, ferr := s.device.Status(ip); ferr == nil && fresh.Question {
		s.updSet(ip, "failed", st.FW, b.Version, 0, int64(len(app)))
		s.jsonRefuse(w, refuse("hub.refuse.the-dial-refused-the-update", "why", orbnet.GlassBusySentence), nil)
		return
	}
	s.updSet(ip, "uploading", st.FW, b.Version, 0, int64(len(app)))
	res, err := s.ota.PostImageProgress(ctx, ip, "/api/v1/ota", "application/octet-stream", app,
		func(sent, total int64) { s.updSent(ip, sent, total) })
	if err != nil {
		// A stalled or refused upload never touched the running image: staging is
		// all-or-nothing (esp_ota_end validates, set_boot_partition commits), so
		// the honest report is "nothing moved" plus the device's own reason.
		s.updSet(ip, "failed", st.FW, b.Version, 0, int64(len(app)))
		s.jsonRefuse(w, refuse("hub.refuse.the-orb-refused-the-update", "why", plainDialError(err), "reason", deviceReasonWords(res)), nil)
		return
	}
	s.updSet(ip, "staged", st.FW, b.Version, int64(len(app)), int64(len(app)))
	// Staged and committed as next-to-boot. The reboot fires here because the
	// operator clicked Update on this very orb. A reboot POST that never
	// lands is not a reboot that never happened: a board that took the commit
	// and fell into the boot cannot pay the ack — the race this hub once
	// reported as a failure was the board already running the new image. The
	// slot is committed either way, so the honest follow-up to a lost ack is
	// the board's own next answer, not a verdict the dead POST wrote.
	acked := true
	if _, err := s.device.Reboot(ip); err != nil {
		acked = false
		s.updSet(ip, "confirming", st.FW, b.Version, int64(len(app)), int64(len(app)))
		if !s.confirmBootAfterLostAck(ip, b.Version) {
			s.updSet(ip, "staged, no reboot ack", st.FW, b.Version, int64(len(app)), int64(len(app)))
			s.jsonRefuse(w, refuse("hub.refuse.staged-but-no-reboot-ack", "why", plainDialError(err)), nil)
			return
		}
	}
	s.updSet(ip, "rebooting", st.FW, b.Version, int64(len(app)), int64(len(app)))
	// A new image can carry new app containers, which is the one event besides a
	// rescan that moves editor region bytes — and the reboot rewrites the answer
	// of every other door on the board. Everything the hub remembered about this
	// address is now about a board that no longer exists until it comes back.
	s.dropThemeCache(ip)
	dropEditorRegions(ip)
	// Fold the stamp this hub just wrote into the slot and committed as
	// next-to-boot. The row's amber badge is a comparison of the cached stamp
	// against the bundle, and a board mid-reboot cannot answer for itself yet:
	// without the fold the card keeps promising the update it just took until
	// the next announce or the ten-second sweep re-dials it. The board's next
	// real answer overwrites this one through NoteAnswer either way, so a
	// rollback that reverts the boot rewrites the row back within a sweep.
	if s.fleet != nil && st.MAC != "" {
		if _, ch, ferr := s.fleet.NoteAnswer(st.MAC, b.Version, ""); ferr == nil && ch {
			s.saveState()
			s.wakeOrbs()
		}
	}
	// The update just made every serial answer about this chip wrong, and the
	// sweep that first read it will never read it again on its own — that is
	// the rule this call exists to lift: an orb updated under this hub is
	// asked over its lead once more, and the running stamp comes back off the
	// wire while the radio is still rejoining. Async and silent by design;
	// a board with no cable, or one still booting past the budget, loses
	// nothing the Wi-Fi probe will not fold moments later.
	go s.rereadCableAfterUpdate(st.MAC)
	note := refuse("hub.line.update.leaves-the-wire-for-one-boot")
	if !acked {
		note = refuse("hub.line.update.the-reboot-ack-died")
	}
	s.jsonOK(w, map[string]any{
		"ip": ip, "mac": st.MAC, "from": st.FW, "to": b.Version,
		"verdict": string(verdict), "rebooting": true,
		"note": note.Error(), "code": note.Code, "vars": note.Vars,
	})
}

// confirmBootAfterLostAck is the second half of the reboot's contract. A POST
// /api/v1/reboot that dies on the wire is ambiguous by construction: the same
// silence falls out of a board that refused the request and a board that took
// it and fell into the boot before the bytes could leave. So the hub waits on
// the board's own next answer. The dial itself says which of the two happened:
// silence means the board left the wire — the reboot is what does that — and
// an answer stamped with the pushed version means the boot it was waiting for
// already landed. Only an answer on the old stamp after the budget is a real
// refusal, and only that path gets the failure sentence.
var (
	rebootConfirmBudget = 60 * time.Second
	rebootConfirmEvery  = 3 * time.Second
)

func (s *Server) confirmBootAfterLostAck(ip, want string) bool {
	deadline := time.Now().Add(rebootConfirmBudget)
	askedAgain := false
	for time.Now().Before(deadline) {
		time.Sleep(rebootConfirmEvery)
		if st2, err := s.device.Status(ip); err == nil {
			if st2.FW == want {
				return true
			}
			// Answering, unchanged: it never left, so the POST really was
			// lost before it landed. Ask once more — arming is idempotent —
			// and only once, so a board that swallows reboots gets one
			// press's worth of insistence, not a hammer.
			if !askedAgain {
				askedAgain = true
				if _, err := s.device.Reboot(ip); err == nil {
					return true
				}
			}
		}
	}
	return false
}

// ---- the upload tracker -------------------------------------------------------
//
// upd is the live state of the hub's Wi-Fi pushes, keyed by address. One update
// per board at a time is already the law (h_ota answers 409 to a second upload,
// and the route dials one address per request), so one entry per ip is all the
// map ever holds for a board. Entries are kept until an hour after the push
// ended — a page opened on the progress route an hour later is asking about a
// done push, and "done" is the answer, not a 404 about a bookkeeping detail.

type uploadState struct {
	phase       string
	sent, total int64
	from, to    string
	at          time.Time
}

func (s *Server) updSet(ip, phase, from, to string, sent, total int64) {
	s.updMu.Lock()
	defer s.updMu.Unlock()
	if s.uploads == nil {
		s.uploads = map[string]*uploadState{}
	}
	u := s.uploads[ip]
	if u == nil {
		u = &uploadState{}
		s.uploads[ip] = u
	}
	u.phase, u.from, u.to, u.at = phase, from, to, time.Now()
	if total > 0 {
		u.total = total
	}
	if phase == "uploading" {
		u.sent = sent
	} else if sent > 0 {
		u.sent = sent
	}
}

func (s *Server) updSent(ip string, sent, total int64) {
	s.updMu.Lock()
	defer s.updMu.Unlock()
	if u := s.uploads[ip]; u != nil {
		u.sent, u.total, u.at = sent, total, time.Now()
	}
}

// handleOrbUpdateProgress answers the one question the flash modal cannot ask
// the orb while the hub is mid-upload: how far in is it. Read of hub state
// alone — no dial, no token past the control gate, no address permission
// beyond naming a well-formed ip — because during an upload the board answers
// nothing at all, which is the whole reason this route exists.
func (s *Server) handleOrbUpdateProgress(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		s.jsonErrOf(w, refuse("hub.http.get-only"))
		return
	}
	ip := strings.TrimSpace(r.URL.Query().Get("ip"))
	if !isIPv4(ip) {
		s.jsonRefuse(w, refuse("hub.refuse.not-an-ipv4-address", "ip", ip), nil)
		return
	}
	out := s.uploadSnapshot(ip)
	if out == nil {
		out = map[string]any{"phase": "idle", "sent": 0, "total": 0, "pct": 0}
	}
	s.jsonOK(w, out)
}

// uploadSnapshot is one push's tracker as the page reads it, or nil with no push on record.
func (s *Server) uploadSnapshot(ip string) map[string]any {
	s.updMu.Lock()
	defer s.updMu.Unlock()
	u := s.uploads[ip]
	if u == nil {
		return nil
	}
	pct := 0
	if u.total > 0 {
		pct = int(u.sent * 100 / u.total)
		if pct > 100 {
			pct = 100
		}
	}
	return map[string]any{
		"phase": u.phase, "sent": u.sent, "total": u.total, "pct": pct,
		"from": u.from, "to": u.to, "ago": int(time.Since(u.at).Seconds()),
	}
}

// deviceReason appends the orb's own refusal text when it sent one, because
// h_ota always answers with a reason and the operator deserves the device's
// sentence rather than a bare HTTP status.
//
// Since k1-2 the device refuses in codes, not prose — {"error":"same_version"},
// {"error":"signature","verdict":…,"detail":…} — because a machine-written reason
// is a stable contract and a prose one is a string to translate by accident. The
// codes therefore get sentences here, in the owner's words, and only an error this
// hub has never seen falls through to the old form of quoting the device verbatim.
// Every clause lands inside a message that already says nothing changed on the orb;
// the sentences below do not contradict it: each names a refusal that left the
// running image where it was.
func deviceReason(body json.RawMessage) string { return fmt.Sprint(deviceReasonWords(body)) }

// deviceReasonWords is deviceReason as the hub's words: "" for a body with no reason, else the
// clause as a sentence (a *hubRefusal) the refusal carries in its vars, so the page draws it.
func deviceReasonWords(body json.RawMessage) any {
	if len(body) == 0 {
		return ""
	}
	var j struct {
		Error   string `json:"error"`
		Detail  string `json:"detail"`
		Version string `json:"version"`
		Verdict string `json:"verdict"`
		Max     int64  `json:"max"`
	}
	if json.Unmarshal(body, &j) != nil || j.Error == "" {
		return ""
	}
	// the orb's own detail, or the hub's word that it gave none
	detail := func() any {
		if j.Detail == "" {
			return refuse("hub.refuse.update-why-no-reason")
		}
		return j.Detail
	}
	switch j.Error {
	case "too large":
		// Layout E (docs/specs/layout-e-design.md §4b): the image is bigger than the orb's
		// spare slot, refused before a byte was staged. A partition table never arrives over
		// Wi-Fi, so an orb cabled before v1.9.0 keeps 2.75 MB slots until one cable install.
		// Firmware since Layout E says so itself; an older one answers only the slot's size.
		if j.Detail != "" {
			return refuse("hub.refuse.update-why-detail", "detail", j.Detail)
		}
		var slot any = refuse("hub.refuse.update-why-slot-smaller")
		if j.Max > 0 {
			slot = refuse("hub.refuse.update-why-slot-bytes", "size", j.Max)
		}
		return refuse("hub.refuse.update-why-too-large", "slot", slot)
	case "same_version":
		var v any = j.Version
		if j.Version == "" {
			v = refuse("hub.refuse.update-why-that-firmware")
		}
		return refuse("hub.refuse.update-why-same-version", "version", v)
	case "downgrade_not_confirmed":
		return refuse("hub.refuse.update-why-downgrade-not-confirmed")
	case "confirm_busy":
		if j.Detail != "" { // F18: the orb's own sentence, as the install door shows it
			return refuse("hub.refuse.update-why-the-dial-refused-it", "detail", j.Detail)
		}
		return refuse("hub.refuse.update-why-confirm-busy")
	case "signature":
		return refuse("hub.refuse.update-why-signature", "verdict", j.Verdict, "detail", detail())
	case "not_an_image":
		return refuse("hub.refuse.update-why-not-an-image", "detail", detail())
	}
	if j.Detail != "" {
		return refuse("hub.refuse.update-why-device-code-detail", "error", j.Error, "detail", j.Detail)
	}
	return refuse("hub.refuse.update-why-device-code", "error", j.Error)
}
