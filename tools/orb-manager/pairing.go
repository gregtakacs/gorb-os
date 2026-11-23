package main

// pairing.go — K2 (ruling 55) from the hub's side: the store of per-orb pairing
// secrets Orb Manager holds, the two doors that fill it (the LAN handshake and
// the cable verb), the doors that read and empty it, and the signer the orb
// clients consult for every dial (orbnet.SetSigner, wired beside the clients in
// main).
//
// The store is the hub's only credential file: pairings.json, mode 0600, written
// whole and renamed like state.json, keyed by the orb's lowercase MAC because
// the MAC is the board and an address is a lease. Every error this file writes
// says a sentence; none of them says a secret, and the secret never travels to
// the page — the Pairing card shows the ORB's own list of names, and a key's
// secret exactly once, at the moment its creator unwrapped it.

import (
	"bytes"
	"context"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"log"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"time"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/esprom"
	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbauth"
	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbnet"
)

// pairedOrb is one row of the hub's store: what the orb calls this hub, the
// secret that signs, the name the handshake showed on the glass, and when the
// press happened. The secret is hex text because the file is JSON; it is 32
// bytes on the wire and in RAM.
type pairedOrb struct {
	ID       string `json:"id"`
	Secret   string `json:"secret"`
	Name     string `json:"name"`
	PairedAt int64  `json:"paired_at"`
}

// pairingsFile is pairings.json: version 1, keyed by lowercase bare MAC.
type pairingsFile struct {
	Version int                  `json:"version"`
	Orbs    map[string]pairedOrb `json:"orbs"`
}

// pairingsPathFor is the file's home: the seam if one is set (every test), or
// beside state.json, which is where the hub keeps everything it remembers.
func (s *Server) pairingsPathFor() string {
	if s.pairPath != "" {
		return s.pairPath
	}
	if s.statePath != "" {
		return filepath.Join(filepath.Dir(s.statePath), "pairings.json")
	}
	p, err := statePath()
	if err != nil {
		return ""
	}
	return filepath.Join(filepath.Dir(p), "pairings.json")
}

// loadPairings reads the store once per process, lazily. A missing or broken
// file is an empty store, not a failure: the hub has secrets for nothing, which
// is the truth it can still serve — every orb it then dials answers the way an
// unpaired caller hears it.
func (s *Server) loadPairings() {
	if s.pairOrbs != nil {
		return
	}
	s.pairOrbs = map[string]pairedOrb{}
	path := s.pairingsPathFor()
	if path == "" {
		return
	}
	raw, err := os.ReadFile(path)
	if err != nil {
		return
	}
	var f pairingsFile
	if json.Unmarshal(raw, &f) != nil || f.Version != 1 {
		return
	}
	for mac, e := range f.Orbs {
		if !orbCallerIDOK(e.ID) || hexLen(e.Secret, 64) != nil {
			continue // a row that cannot sign is a row that should not exist
		}
		s.pairOrbs[macBare(mac)] = e
	}
}

// savePairings writes the store whole: same directory, 0700, file 0600, temp
// plus rename, so no crash leaves half a keystore that reads as none.
func (s *Server) savePairings() error {
	path := s.pairingsPathFor()
	if path == "" {
		return refuse("hub.refuse.pair-no-home")
	}
	if err := os.MkdirAll(filepath.Dir(path), 0o700); err != nil {
		return err
	}
	f := pairingsFile{Version: 1, Orbs: map[string]pairedOrb{}}
	for mac, e := range s.pairOrbs {
		f.Orbs[mac] = e
	}
	b, err := json.MarshalIndent(f, "", "  ")
	if err != nil {
		return err
	}
	tmp := path + ".tmp"
	if err := os.WriteFile(tmp, b, 0o600); err != nil {
		return err
	}
	if err := os.Rename(tmp, path); err != nil {
		_ = os.Remove(tmp)
		return err
	}
	return nil
}

// hexLen checks a hex field of an exact length and says nil when it holds.
func hexLen(s string, n int) error {
	if len(s) != n {
		return errors.New("bad length")
	}
	if _, err := hex.DecodeString(s); err != nil {
		return err
	}
	return nil
}

// pairEntry names this hub's stored row for an address, if the hub has one: the
// grant's MAC (or the single fleet row claiming that address, the same tiebreak
// foldNameWrite uses) and the store's row keyed by it.
func (s *Server) pairEntry(ip string) (string, pairedOrb, bool) {
	s.pairMu.Lock()
	defer s.pairMu.Unlock()
	return s.pairEntryLocked(ip)
}

func (s *Server) pairEntryLocked(ip string) (string, pairedOrb, bool) {
	s.loadPairings()
	mac := s.grants.bound(ip)
	if mac == "" && s.fleet != nil {
		if claims := s.fleet.ClaimedBy(ip); len(claims) == 1 {
			mac = macBare(claims[0].MAC)
		}
	}
	if mac == "" {
		return "", pairedOrb{}, false
	}
	e, ok := s.pairOrbs[macBare(mac)]
	return macBare(mac), e, ok
}

// pairingFor answers the question orbnet asks on every dial: what pairing signs
// for the orb at this dial host. The host arrives as the URL carries it; the ip
// inside it is what grants bind to a MAC, and the MAC is what keys the store.
// No binding, no row: the request goes unsigned and the orb's own gate gives the
// page its sentence.
func (s *Server) pairingFor(host string) (orbauth.Pairing, bool) {
	_, e, ok := s.pairEntry(orbnet.DialIP(host))
	if !ok {
		return orbauth.Pairing{}, false
	}
	secret, err := hex.DecodeString(e.Secret)
	if err != nil || len(secret) != 32 || e.ID == "" {
		return orbauth.Pairing{}, false
	}
	return orbauth.Pairing{CallerID: e.ID, Secret: secret}, true
}

// --- the LAN session -----------------------------------------------------------

// pairSession is one pairing handshake this hub is running with one orb: what the
// glass shows now, and what it ended as. The POST that starts it answers as soon
// as the code is known — the page must tell the operator to compare digits
// without waiting for the press — and GET /api/orb/pair/status carries the rest.
type pairSession struct {
	mu    sync.Mutex
	state string // starting, confirm, paired, ended
	code  string
	say   error // the sentence state ended carries: the hub's words, or the orb's own
	at    int   // the HTTP state ended carries
	done  time.Time
	base  string // the dial address, host:port
	ip    string // the dial ip, for the store key after the press
}

func (ss *pairSession) peek() (state, code string, say error, at int) {
	ss.mu.Lock()
	defer ss.mu.Unlock()
	return ss.state, ss.code, ss.say, ss.at
}

// pairSessions answers "may this hub start another handshake with that orb": one
// in flight per orb, and the second press is refused rather than racing the orb's
// own pairing_busy. A terminal session lingers only long enough for the page to
// read how it ended.
func (s *Server) pairSessions() map[string]*pairSession {
	s.pairSessMu.Lock()
	defer s.pairSessMu.Unlock()
	if s.pairSess == nil {
		s.pairSess = map[string]*pairSession{}
	}
	now := time.Now()
	for k, ss := range s.pairSess {
		if st, _, _, _ := ss.peek(); st == "paired" || st == "ended" {
			if now.Sub(ss.done) > time.Minute {
				delete(s.pairSess, k)
			}
		}
	}
	return s.pairSess
}

// --- the doors -----------------------------------------------------------------

// refusalRow looks an §8 row up by code so a relayed orb refusal keeps the orb's
// own status and sentence; an unknown code relays as a 502 with the body's own
// error text if it had one.
func refusalRow(code string, status int) (int, string) {
	for _, r := range orbauth.Refusals {
		if r.Code == code {
			if status != 0 {
				return status, r.Sentence
			}
			return r.Status, r.Sentence
		}
	}
	if status == 0 {
		return http.StatusBadGateway, "the orb did not answer that way"
	}
	return status, code
}

// writePairJSON answers one of the pairing doors: raw JSON, the sentence the
// design's table or this file gives, never an envelope and never a secret.
func writePairJSON(w http.ResponseWriter, status int, body string) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_, _ = w.Write([]byte(body))
}

func pairSay(w http.ResponseWriter, status int, sentence string) {
	writePairJSON(w, status, `{"error":`+jsonString(sentence)+`}`)
}

// pairRefuse is pairSay for a coded refusal (P1-11c): the sentence as error, read from its entry
// of web/words.en.js, and the entry's code and vars, which the page draws through said(j).
func pairRefuse(w http.ResponseWriter, status int, r *hubRefusal) {
	b, err := json.Marshal(map[string]any{"error": r.Error(), "code": r.Code, "vars": r.Vars})
	if err != nil {
		pairSay(w, status, r.Error())
		return
	}
	writePairJSON(w, status, string(b))
}

// pairErr answers an error: a coded refusal with its code (pairRefuse), any other — an orb's
// own sentence, orbauth's — as its message (pairSay).
func pairErr(w http.ResponseWriter, status int, err error) {
	if r := saidOf(err); r != nil {
		pairRefuse(w, status, r)
		return
	}
	pairSay(w, status, err.Error())
}

// jsonString is encoding/json for one string, falling back to the empty string
// the way every other hand-built body in this hub does.
func jsonString(s string) string {
	b, err := json.Marshal(s)
	if err != nil {
		return `""`
	}
	return string(b)
}

// pairAddr is the dial address a pairing door dials: the ip the page named, with
// the hub's one device port on it unless the page named a port itself.
func (s *Server) pairAddr(ip string) string {
	if strings.Contains(ip, ":") {
		return ip
	}
	return ip + ":" + s.device.Port()
}

// pairIP pulls {"ip"} out of a pairing door's body and checks it the way the
// proxy checks an address: an IPv4 literal, optionally with a port. Nothing that
// is not an address gets dialed, and nothing ungranted is refused here because
// the whole point of these doors is a board the hub has not been granted yet.
func pairIP(r *http.Request) (string, map[string]any, error) {
	var body map[string]any
	raw, err := io.ReadAll(io.LimitReader(r.Body, (1<<10)+1))
	if err != nil {
		return "", nil, refuse("hub.refuse.pair-body-unread")
	}
	if len(raw) > 1<<10 {
		return "", nil, refuse("hub.refuse.pair-body-over-a-kilobyte")
	}
	if len(raw) > 0 {
		if err := json.Unmarshal(raw, &body); err != nil {
			return "", nil, refuse("hub.refuse.pair-body-wants-an-ip")
		}
	}
	ip, _ := body["ip"].(string)
	host, _, hadPort := strings.Cut(ip, ":")
	if host == "" || !isIPv4(host) {
		return "", nil, refuse("hub.refuse.pair-ip-not-ipv4")
	}
	if hadPort {
		return ip, body, nil
	}
	return host, body, nil
}

// h_orbPaired answers GET /api/orb/paired?ip= with the orb's own §9 list, read
// signed, plus one key the orb's body does not carry: "hub", this hub's caller
// id, so the page can mark the row that is it. An unpaired hub passes the orb's
// own 401 sentence through — "pair with this orb first" — which is the fact the
// switch-over bar is built to notice.
func (s *Server) h_orbPaired(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		pairRefuse(w, http.StatusMethodNotAllowed, refuse("hub.http.get-only"))
		return
	}
	ip := r.URL.Query().Get("ip")
	host, _, hadPort := strings.Cut(ip, ":")
	if host == "" || !isIPv4(host) {
		pairRefuse(w, http.StatusBadRequest, refuse("hub.refuse.pair-ip-not-ipv4"))
		return
	}
	_ = hadPort
	body, err := s.orbGetRaw(r, s.pairAddr(ip), "/api/v1/paired")
	if err != nil {
		relayOrbError(w, err)
		return
	}
	var m map[string]any
	if json.Unmarshal(body, &m) != nil {
		pairRefuse(w, http.StatusBadGateway, refuse("hub.refuse.pair-list-not-json"))
		return
	}
	own := ""
	if _, e, ok := s.pairEntry(host); ok {
		own = e.ID
	}
	m["hub"] = own
	out, _ := json.Marshal(m)
	writePairJSON(w, http.StatusOK, string(out))
}

// h_orbPair starts one pairing. {"ip"} runs the §3 handshake over the LAN;
// {"cable":true} (with the ip or a port the hub holds) runs the cable verb, no
// press. The LAN answer lands as soon as the code is on the glass, because the
// operator has seconds to read six digits and press a knob.
func (s *Server) h_orbPair(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		pairRefuse(w, http.StatusMethodNotAllowed, refuse("hub.http.post-only"))
		return
	}
	ip, body, err := pairIP(r)
	if err != nil {
		pairErr(w, http.StatusBadRequest, err)
		return
	}
	if cable, _ := body["cable"].(bool); cable {
		port, _ := body["port"].(string)
		s.pairCableDoor(w, ip, port)
		return
	}
	if s.orb == nil {
		pairRefuse(w, http.StatusServiceUnavailable, refuse("hub.refuse.pair-not-dialing"))
		return
	}
	sessions := s.pairSessions()
	base := s.pairAddr(ip)
	host, _, _ := strings.Cut(base, ":")
	if old, busy := sessions[base]; busy {
		if st, _, _, _ := old.peek(); st == "starting" || st == "confirm" {
			pairRefuse(w, http.StatusConflict, refuse("hub.refuse.pair-already-pairing"))
			return
		}
		delete(sessions, base)
	}
	ss := &pairSession{state: "starting", base: base, ip: host}
	sessions[base] = ss
	go s.runPairLAN(ss)

	// The press waits on the glass; this answer waits only on the code. Fifteen
	// seconds of waiting is generous for a board that answers and says the
	// operator is too slow, and honest for one that does not answer at all.
	deadline := time.Now().Add(15 * time.Second)
	for time.Now().Before(deadline) {
		st, code, say, at := ss.peek()
		switch st {
		case "confirm":
			writePairJSON(w, http.StatusOK, `{"state":"confirm","code":`+jsonString(code)+`}`)
			return
		case "paired":
			writePairJSON(w, http.StatusOK, `{"state":"paired"}`)
			return
		case "ended":
			pairErr(w, at, say)
			return
		}
		time.Sleep(100 * time.Millisecond)
	}
	pairRefuse(w, http.StatusGatewayTimeout, refuse("hub.refuse.pair-no-handshake"))
}

// h_orbPairStatus answers GET /api/orb/pair/status?ip= for the page that is
// watching a code and a knob: confirm while the glass holds the digits, paired
// once the press landed, and the orb's sentence once the pairing ended any other
// way. A board this hub is not handshaking with answers "none".
func (s *Server) h_orbPairStatus(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		pairRefuse(w, http.StatusMethodNotAllowed, refuse("hub.http.get-only"))
		return
	}
	ip := r.URL.Query().Get("ip")
	host, _, ok := strings.Cut(ip, ":")
	if host == "" || !isIPv4(host) {
		pairRefuse(w, http.StatusBadRequest, refuse("hub.refuse.pair-ip-not-ipv4"))
		return
	}
	_ = ok
	ss := s.pairSessions()[s.pairAddr(ip)]
	if ss == nil {
		writePairJSON(w, http.StatusOK, `{"state":"none"}`)
		return
	}
	st, code, say, at := ss.peek()
	switch st {
	case "confirm":
		writePairJSON(w, http.StatusOK, `{"state":"confirm","code":`+jsonString(code)+`}`)
	case "paired":
		writePairJSON(w, http.StatusOK, `{"state":"paired"}`)
	case "ended":
		pairErr(w, at, say)
	default: // starting: the begin has not come back yet; there is no code to show
		writePairJSON(w, http.StatusOK, `{"state":"starting"}`)
	}
}

// --- the handshake behind the door ---------------------------------------------

// managerCallerName is this hub's caller name: kind manager, named for the
// machine it runs on, because an operator with two hubs on two laptops reads six
// digits on one orb and must know which laptop they are about to trust. §2 caps
// names at 32 characters and forbids the quote set; the host name gets clipped to
// the safe character set, and the whole thing gets truncated by runes, not bytes.
func managerCallerName() string {
	hn, err := os.Hostname()
	if err != nil {
		hn = ""
	}
	var b []rune
	for _, r := range hn {
		if r >= 'a' && r <= 'z' || r >= 'A' && r <= 'Z' || r >= '0' && r <= '9' ||
			r == '.' || r == '-' || r == '_' {
			b = append(b, r)
		} else if len(b) > 0 && b[len(b)-1] != '-' {
			b = append(b, '-')
		}
	}
	hn = strings.Trim(string(b), "-")
	if hn == "" {
		return "Orb Manager"
	}
	const head = "Orb Manager on "
	if runes := []rune(head + hn); len(runes) > orbauth.NameMax {
		hn = string(runes[len(head):orbauth.NameMax])
	}
	return head + hn
}

// runPairLAN is §3 end to end behind the door: the handshake, then the store row
// the press bought, then the grant and the clock fold that make the very next
// signed call land. The session carries whatever the flow ended as; nothing here
// logs a secret.
func (s *Server) runPairLAN(ss *pairSession) {
	ctx, cancel := context.WithTimeout(context.Background(),
		time.Duration(orbauth.PairTTLS+10)*time.Second)
	defer cancel()
	p, err := orbauth.PairOverLAN(ctx, "http://"+ss.base, managerCallerName(), "manager",
		func(code string) {
			ss.mu.Lock()
			ss.state, ss.code = "confirm", code
			ss.mu.Unlock()
		})
	if err != nil {
		var e *orbauth.Err
		if errors.As(err, &e) {
			st := e.Status
			if st == 0 {
				st = http.StatusConflict
			}
			ss.mu.Lock()
			ss.state, ss.say, ss.at, ss.done = "ended", errors.New(e.Say), st, time.Now()
			ss.mu.Unlock()
			return
		}
		ss.mu.Lock()
		ss.state, ss.say, ss.at, ss.done = "ended", refuse("hub.refuse.pair-orb-refused"), http.StatusBadGateway, time.Now()
		ss.mu.Unlock()
		return
	}
	// The press landed. The board's own status says which board it was — the MAC
	// keys the store — and the same read folds the orb clock so the first signed
	// call does not pay §4's stale retry to learn what the handshake just said.
	st, err := s.orb.Status(ss.base)
	if err != nil || st.MAC == "" {
		p.Wipe()
		say := refuse("hub.refuse.pair-no-address-and-mac")
		if err == nil {
			say = refuse("hub.refuse.pair-status-no-mac")
		}
		ss.mu.Lock()
		ss.state, ss.say, ss.at, ss.done = "ended", say, http.StatusBadGateway, time.Now()
		ss.mu.Unlock()
		return
	}
	mac := macBare(st.MAC)
	secret := hex.EncodeToString(p.Secret)
	p.Wipe()
	s.pairMu.Lock()
	s.loadPairings()
	prev := s.pairOrbs[mac]
	s.pairOrbs[mac] = pairedOrb{ID: p.CallerID, Secret: secret, Name: p.Name, PairedAt: time.Now().Unix()}
	serr := s.savePairings()
	s.pairMu.Unlock()
	if serr != nil {
		ss.mu.Lock()
		ss.state, ss.say, ss.at, ss.done = "ended", refuse("hub.refuse.pair-not-kept", "why", sayable(serr)), http.StatusInternalServerError, time.Now()
		ss.mu.Unlock()
		return
	}
	s.grants.learnAs(ss.ip, mac)
	s.saveState()
	ss.mu.Lock()
	ss.state, ss.done = "paired", time.Now()
	ss.mu.Unlock()
	log.Printf("orb-manager: paired with orb %s as caller %s", mac, p.CallerID)
	s.retireCaller(ss.base, mac, prev.ID, p.CallerID)
}

// retireCaller takes this hub's previous caller off an orb it has just paired with
// again, so a re-pair replaces the hub's row on the orb instead of adding one: the
// orb has eight caller slots, and every stale "Orb Manager on <host>" was one of
// them (F12, Bronze bench 2026-11-20). The removal is the orb's own §9 door, signed
// with the NEW pairing (a manager holds PAIRADMIN and may remove any caller). Only
// the id this hub's store held is removed: an older row the store never knew, or one
// with the same name, may be another hub's and is the operator's to remove on the
// Pairing card. A failure costs a slot, not the pairing, so it is logged and left.
func (s *Server) retireCaller(base, mac, oldID, newID string) {
	if oldID == "" || oldID == newID || !orbCallerIDOK(oldID) || s.orb == nil {
		return
	}
	status, say, err := s.removeCallerOnOrb(base, oldID, 8*time.Second)
	switch {
	case err != nil:
		log.Printf("orb-manager: orb %s still lists this hub's old caller %s: %v", mac, oldID, err)
	case status == http.StatusOK:
		log.Printf("orb-manager: removed this hub's old caller %s from orb %s", oldID, mac)
	case status == http.StatusNotFound:
		// no_such_caller: the orb had already forgotten it (a reset, or its own list).
	default:
		log.Printf("orb-manager: orb %s still lists this hub's old caller %s: %d %s", mac, oldID, status, say)
	}
}

// removeCallerOnOrb is the orb's §9 remove door, dialled by the hub for itself
// through the signing client: whatever pairing the signer holds for base's host
// signs it. It answers the orb's status and sentence, or the error that kept the
// request from being answered at all; it never retries.
func (s *Server) removeCallerOnOrb(base, id string, wait time.Duration) (int, string, error) {
	ctx, cancel := context.WithTimeout(context.Background(), wait)
	defer cancel()
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, "http://"+base+"/api/v1/paired/remove",
		strings.NewReader(`{"id":`+jsonString(id)+`}`))
	if err != nil {
		return 0, "", err
	}
	req.Header.Set("Content-Type", "application/json")
	resp, err := s.orb.HTTP().Do(req)
	if err != nil {
		return 0, "", err
	}
	b, _ := io.ReadAll(io.LimitReader(resp.Body, 1<<10))
	resp.Body.Close()
	return resp.StatusCode, bodySentence(b), nil
}

// forgetUnpairWait bounds the one dial the Forget button spends on the orb. The
// gate has usually just found the board gone, so this is a courtesy to an orb that
// came back, not a wait the operator should feel.
const forgetUnpairWait = 3 * time.Second

// unpairForgotten is the pairing's half of the operator's Forget: an orb the
// operator removed from this hub must not stay paired to it, on either side. The
// orb's side goes first and best-effort — this hub's own caller, removed through
// the orb's door and signed with the pairing being retired, while the address
// still resolves to this MAC for the signer — and only when the hub has no fresh
// verdict that the address is dead, because the Forget gate has usually just paid
// to learn exactly that. Whatever the orb answers, the hub's row goes: a failure
// costs the orb a caller slot the operator can clear on its Pairing card, never
// the forget.
func (s *Server) unpairForgotten(mac, ip string, now time.Time) {
	key := macBare(mac)
	s.pairMu.Lock()
	s.loadPairings()
	e, ok := s.pairOrbs[key]
	s.pairMu.Unlock()
	if !ok {
		return
	}
	if ip != "" && !softAPAddr(ip) && s.orb != nil && !s.dialledDead(ip, now) {
		if own, _, signs := s.pairEntry(ip); signs && own == key {
			status, say, err := s.removeCallerOnOrb(s.pairAddr(ip), e.ID, forgetUnpairWait)
			switch {
			case err != nil:
				log.Printf("orb-manager: forgetting orb %s: could not take caller %s off it: %v", key, e.ID, err)
			case status == http.StatusOK, status == http.StatusNotFound:
				log.Printf("orb-manager: forgetting orb %s: caller %s is off its list", key, e.ID)
			default:
				log.Printf("orb-manager: forgetting orb %s: it kept caller %s: %d %s", key, e.ID, status, say)
			}
		}
	}
	s.dropPairing(key, e.ID, "forgotten by the operator")
}

// dropPairing deletes this hub's row for an orb and writes the store, under the
// same lock every other writer holds. id, when set, is the row the caller decided
// about: a press that re-paired the orb meanwhile left a different row, and that
// one is not this decision's to burn. The log names the id and the MAC, never the
// secret.
func (s *Server) dropPairing(key, id, why string) {
	s.pairMu.Lock()
	s.loadPairings()
	e, ok := s.pairOrbs[key]
	if !ok || (id != "" && e.ID != id) {
		s.pairMu.Unlock()
		return
	}
	delete(s.pairOrbs, key)
	err := s.savePairings()
	s.pairMu.Unlock()
	if err != nil {
		log.Printf("orb-manager: dropped the pairing with orb %s (caller %s, %s) and could not write pairings.json: %v", key, e.ID, why, err)
		return
	}
	log.Printf("orb-manager: dropped the pairing with orb %s (caller %s): %s", key, e.ID, why)
}

// pairFoldStatus folds a freshly paired orb's clock into orbnet's per-host state
// through the same signed path every later call takes: one status GET, and
// sign.go does the arithmetic on the way past. A failed fold costs the first
// signed call one §4 retry, not the pairing.
func (s *Server) pairFoldStatus(base string) {
	if s.orb == nil {
		return
	}
	_, _ = s.orb.Status(base)
}

// h_orbKeys answers POST /api/orb/keys — §5 through the hub, and the one call in
// the hub that signs for itself: the wrap that carries the new key's secret is
// keyed by the NONCE of the request that asked for it, so whoever unwraps must
// be whoever signed. orbnet.SignRequest does exactly that, and the bearer form
// goes back as the wire sends it. The secret is in this answer and nowhere else:
// not the store, not the log, not a later read of the list.
func (s *Server) h_orbKeys(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		pairRefuse(w, http.StatusMethodNotAllowed, refuse("hub.http.post-only"))
		return
	}
	ip, body, err := pairIP(r)
	if err != nil {
		pairErr(w, http.StatusBadRequest, err)
		return
	}
	name, _ := body["name"].(string)
	if !orbauth.NameOK(name) {
		pairRefuse(w, http.StatusBadRequest, refuse("hub.refuse.pair-caller-name"))
		return
	}
	kind, _ := body["type"].(string)
	if kind != "signed" && kind != "bearer" {
		pairRefuse(w, http.StatusBadRequest, refuse("hub.refuse.pair-key-kind"))
		return
	}
	scopes, _ := body["scopes"].([]any)
	have := map[string]bool{}
	var list []string
	for _, v := range scopes {
		sc, ok := v.(string)
		if !ok || orbauth.ScopeOf[sc] == 0 || have[sc] {
			pairRefuse(w, http.StatusBadRequest, refuse("hub.refuse.pair-key-scopes"))
			return
		}
		have[sc] = true
		list = append(list, sc)
	}
	if kind == "bearer" {
		list = []string{"control"} // §5: a bearer token watches the LAN and reaches CONTROL only
	}
	if len(list) == 0 {
		pairRefuse(w, http.StatusBadRequest, refuse("hub.refuse.pair-no-scope"))
		return
	}
	host, _, _ := strings.Cut(ip, ":")
	if _, _, ok := s.pairEntry(host); !ok {
		pairSay(w, http.StatusUnauthorized, orbauth.Refusals[1].Sentence) // pair with this orb first
		return
	}

	payload := map[string]any{"name": name, "type": kind, "scopes": list}
	raw, err := json.Marshal(payload)
	if err != nil || len(raw) > orbauth.BodyMax {
		pairRefuse(w, http.StatusBadRequest, refuse("hub.refuse.pair-key-request-over-gate"))
		return
	}
	req, err := http.NewRequestWithContext(r.Context(), http.MethodPost,
		"http://"+s.pairAddr(ip)+"/api/v1/keys", strings.NewReader(string(raw)))
	if err != nil {
		pairSay(w, http.StatusBadGateway, err.Error())
		return
	}
	req.Header.Set("Content-Type", "application/json")
	// One status read first, through the same signed path: it folds the orb's epoch
	// and boot id into the clock §4 signs with, and the nonce this request is signed
	// with is the one the wrap underneath is keyed by.
	if _, err := s.orb.Status(host); err != nil {
		relayOrbError(w, err)
		return
	}
	nonce, err := orbnet.SignRequest(req, raw)
	if err != nil {
		pairSay(w, http.StatusUnauthorized, orbauth.Refusals[1].Sentence)
		return
	}
	resp, err := s.orb.HTTP().Do(req)
	if err != nil {
		relayOrbError(w, err)
		return
	}
	defer resp.Body.Close()
	out, _ := io.ReadAll(io.LimitReader(resp.Body, 1<<14))
	if resp.StatusCode != http.StatusOK {
		relayBodyError(w, resp.StatusCode, out)
		return
	}
	var m struct {
		ID      string   `json:"id"`
		Type    string   `json:"type"`
		Scopes  []string `json:"scopes"`
		Wrapped string   `json:"wrapped"`
	}
	if json.Unmarshal(out, &m) != nil || hexLen(m.ID, orbauth.IDHex) != nil ||
		hexLen(m.Wrapped, orbauth.SigHex) != nil {
		pairRefuse(w, http.StatusBadGateway, refuse("hub.refuse.pair-key-answer"))
		return
	}
	s.pairMu.Lock()
	s.loadPairings()
	creator := s.pairOrbs[macBare(s.grants.bound(host))].Secret
	s.pairMu.Unlock()
	creatorSecret, err := hex.DecodeString(creator)
	if err != nil {
		pairRefuse(w, http.StatusInternalServerError, refuse("hub.refuse.pair-secret-unreadable"))
		return
	}
	wrapped, _ := hex.DecodeString(m.Wrapped)
	idRaw, _ := hex.DecodeString(m.ID)
	secret := orbauth.Unwrap(wrapped, creatorSecret, idRaw, []byte(nonce))
	secretHex := hex.EncodeToString(secret)
	answer := `{"id":` + jsonString(m.ID) + `,"name":` + jsonString(name) +
		`,"type":` + jsonString(m.Type) +
		`,"scopes":` + string(mustJSON([]string(m.Scopes))) + `,"secret":` + jsonString(secretHex) +
		`,"bearer":` + jsonString(orbauth.BearerHeader(m.ID, secret)) + `}`
	writePairJSON(w, http.StatusOK, answer)
}

// h_orbPairedRemove answers POST /api/orb/paired/remove {"ip","id"}: the orb's
// own door, signed like every other write, with one hub-side follow-through —
// removing this hub's own id from an orb's list also burns this hub's secret for
// that orb, because keeping a key the orb has already forgotten would let the
// page go on pretending the pair still stands.
func (s *Server) h_orbPairedRemove(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		pairRefuse(w, http.StatusMethodNotAllowed, refuse("hub.http.post-only"))
		return
	}
	ip, body, err := pairIP(r)
	if err != nil {
		pairErr(w, http.StatusBadRequest, err)
		return
	}
	id, _ := body["id"].(string)
	if !orbCallerIDOK(id) {
		pairRefuse(w, http.StatusBadRequest, refuse("hub.refuse.pair-caller-id"))
		return
	}
	out, err := s.orbPostJSON(r, s.pairAddr(ip), "/api/v1/paired/remove",
		[]byte(`{"id":`+jsonString(id)+`}`))
	if err != nil {
		relayOrbError(w, err)
		return
	}
	if own, e, ok := s.pairEntry(ip); ok && e.ID == id {
		s.pairMu.Lock()
		s.loadPairings()
		delete(s.pairOrbs, own)
		serr := s.savePairings()
		s.pairMu.Unlock()
		if serr != nil {
			pairRefuse(w, http.StatusInternalServerError,
				refuse("hub.refuse.pair-forget-not-written", "why", sayable(serr)))
			return
		}
		log.Printf("orb-manager: unpaired from orb %s at its own request", own)
	}
	writePairJSON(w, http.StatusOK, string(out))
}

// orbCallerIDOK is the id shape the device answers with: 16 lowercase hex.
func orbCallerIDOK(id string) bool {
	_, ok := orbauth.Hex(id, orbauth.IDHex)
	return ok
}

// pairCableDoor pairs over the USB cable the orb sits on, the second half of §3:
// one line to the firmware's always-on serial door and the Pairing-ACK back. No
// code, no knob. The ack line carries the key, so it is never shown at the
// console, never logged and never sent to the page (§3, §11): what leaves here is
// the id, the name and a sentence, and the secret goes straight to the store.
func (s *Server) pairCableDoor(w http.ResponseWriter, ip, port string) {
	if s.cables == nil || s.cables.list == nil {
		pairRefuse(w, http.StatusConflict, refuse("hub.refuse.pair-no-cable"))
		return
	}
	// The store is keyed by the orb's MAC, and the cable is what names it: the
	// sighting on the port carries the MAC the USB bridge read. A caller id is
	// random (orb_auth.c new_caller) and says nothing about which orb issued it.
	var want string
	if ip != "" {
		s.pairMu.Lock()
		want, _, _ = s.pairEntryLocked(ip)
		s.pairMu.Unlock()
	}
	if port == "" && want != "" {
		port = s.cables.cablePortFor(want, time.Now())
	}
	mac := ""
	if port != "" {
		seen, _ := s.cables.refresh(time.Now())
		for _, c := range seen {
			if c.port == port {
				mac = macBare(c.mac)
				break
			}
		}
	}
	if port == "" || mac == "" {
		pairRefuse(w, http.StatusConflict, refuse("hub.refuse.pair-no-cable"))
		return
	}
	if want != "" && want != mac {
		pairRefuse(w, http.StatusConflict, refuse("hub.refuse.pair-other-orb-on-cable"))
		return
	}
	fn := s.pairCable
	if fn == nil {
		fn = pairOverCable
	}
	ctx, cancel := context.WithTimeout(context.Background(), 45*time.Second)
	defer cancel()
	name := managerCallerName()
	id, secretHex, nak, err := fn(ctx, port, name)
	if err != nil {
		if nak != "" {
			pairErr(w, http.StatusConflict, cableNakSentence(nak))
			return
		}
		pairRefuse(w, http.StatusConflict, refuse("hub.refuse.pair-cable-no-answer"))
		return
	}
	if !orbCallerIDOK(id) {
		pairRefuse(w, http.StatusConflict, refuse("hub.refuse.pair-cable-unreadable"))
		return
	}
	if _, ok := orbauth.Hex(secretHex, orbauth.SigHex); !ok {
		pairRefuse(w, http.StatusConflict, refuse("hub.refuse.pair-cable-unreadable"))
		return
	}
	s.pairMu.Lock()
	s.loadPairings()
	prev := s.pairOrbs[mac]
	s.pairOrbs[mac] = pairedOrb{ID: id, Secret: secretHex, Name: name, PairedAt: time.Now().Unix()}
	serr := s.savePairings()
	s.pairMu.Unlock()
	if serr != nil {
		pairRefuse(w, http.StatusInternalServerError, refuse("hub.refuse.pair-not-kept", "why", sayable(serr)))
		return
	}
	if ip != "" {
		s.grants.learnAt(ip, mac)
		s.saveState()
	}
	log.Printf("orb-manager: paired with orb %s over the cable as caller %s", mac, id)
	if ip != "" {
		s.retireCaller(s.pairAddr(ip), mac, prev.ID, id)
	} else if prev.ID != "" && prev.ID != id {
		log.Printf("orb-manager: orb %s still lists this hub's old caller %s: no LAN address to remove it over", mac, prev.ID)
	}
	writePairJSON(w, http.StatusOK, `{"state":"paired","id":`+jsonString(id)+`,"name":`+jsonString(name)+`}`)
}

// cableNakSentence turns the one word the orb sent after PAIR-NAK into the
// sentence the page shows, so the cable answers in the same words as the LAN.
func cableNakSentence(nak string) error {
	switch nak {
	case "full":
		return refuse("hub.refuse.pair-orb-full")
	case "busy":
		return refuse("hub.refuse.pair-orb-busy")
	case "confirm":
		return refuse("hub.refuse.pair-not-confirmed")
	}
	for _, r := range orbauth.Refusals {
		if r.Code == nak {
			return errors.New(r.Sentence) // orbauth's own table, which the site shares
		}
	}
	return refuse("hub.refuse.pair-orb-refused")
}

// pairOverCable is the real cable path: PAIR <hex name> down the held port, the
// ack back, the port closed. It is Server.pairCable's default, which tests
// replace. The ack line is read here, parsed here, and goes nowhere else.
func pairOverCable(ctx context.Context, port, name string) (id, secretHex, nak string, err error) {
	pt, oerr := esprom.OpenPort(port)
	if oerr != nil {
		return "", "", "", oerr
	}
	defer pt.Close()
	ctx, cancel := context.WithTimeout(ctx, 30*time.Second)
	defer cancel()
	line := esprom.SerialLine("PAIR", esprom.ProvField(name))
	var ack string
	res, err := esprom.RunCommand(ctx, pt, line, []string{"PAIR-ACK"}, func(l string) {
		if rest, ok := cutAckLine(l, "PAIR-ACK"); ok {
			ack = rest
		}
	})
	if err != nil {
		return "", "", "", err
	}
	if res == nil {
		return "", "", "", errors.New("the orb did not answer the cable pairing request")
	}
	if res.Nak != "" {
		return "", "", res.Nak, errors.New("the orb refused the cable pairing")
	}
	if !res.Ack || ack == "" {
		return "", "", "", errors.New("the orb did not answer the cable pairing request")
	}
	// The ack line is "<id> <secret>": split on the first space, §3.
	f := strings.SplitN(ack, " ", 2)
	if len(f) != 2 {
		return "", "", "", errors.New("the orb sent a cable pairing answer this hub could not read")
	}
	return f[0], f[1], "", nil
}

// cutAckLine reports whether a console line is one ack of the named verb and
// hands back the line's remainder, trimmed. The whole line is a secret.
func cutAckLine(line, prefix string) (string, bool) {
	if i := strings.Index(line, prefix); i >= 0 {
		return strings.TrimSpace(line[i+len(prefix):]), true
	}
	return "", false
}

// relayOrbError answers with what dialing the orb did not allow: an orb refusal
// keeps its own status and its own sentence (orbauth.Err), and anything else that
// went wrong on the wire is this hub's 502.
func relayOrbError(w http.ResponseWriter, err error) {
	var e *orbauth.Err
	if errors.As(err, &e) {
		st := e.Status
		if st == 0 {
			st = http.StatusBadGateway
		}
		if e.Say == "" {
			pairRefuse(w, st, refuse("hub.refuse.pair-orb-refused-that"))
			return
		}
		pairSay(w, st, e.Say)
		return
	}
	pairRefuse(w, http.StatusBadGateway, refuse("hub.refuse.pair-unreachable", "why", err.Error()))
}

// relayBodyError forwards what the orb answered on a door call: the same status
// and the same sentence, which is §8's rule for every refusal the page shows.
func relayBodyError(w http.ResponseWriter, status int, body []byte) {
	sent := bodySentence(body)
	pairSay(w, status, sent)
}

// orbPostJSON POSTs a small JSON body to one device door and hands back the bytes.
// The signing happens on the transport, like every other dial.
func (s *Server) orbPostJSON(r *http.Request, addr, path string, body []byte) ([]byte, error) {
	req, err := http.NewRequestWithContext(r.Context(), http.MethodPost, "http://"+addr+path,
		bytes.NewReader(body))
	if err != nil {
		return nil, err
	}
	req.Header.Set("Content-Type", "application/json")
	resp, err := s.orb.HTTP().Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	b, err := io.ReadAll(io.LimitReader(resp.Body, 1<<20))
	if err != nil {
		return nil, err
	}
	if resp.StatusCode != http.StatusOK {
		return nil, &orbauth.Err{Status: resp.StatusCode, Say: bodySentence(b)}
	}
	return b, nil
}

// bodySentence pulls the one sentence out of a device error body, and falls back
// to the plain text when the body was not the {"error":"…"} shape.
func bodySentence(b []byte) string {
	var v struct {
		Error string `json:"error"`
	}
	if json.Unmarshal(b, &v) == nil && v.Error != "" {
		return v.Error
	}
	if s := strings.TrimSpace(string(b)); s != "" {
		return s
	}
	// the orb's own sentence travels as orbauth.Err's Say, a string: this one is the hub's
	// English for a body that said nothing
	return hubSay("hub.reset.the-orb-did-not-answer")
}

// orbGetRaw GETs one device path with the hub's own signing client and hands back
// the body bytes. A non-2xx answers as an error holding the orb's own sentence.
func (s *Server) orbGetRaw(r *http.Request, addr, path string) ([]byte, error) {
	req, err := http.NewRequestWithContext(r.Context(), http.MethodGet, "http://"+addr+path, nil)
	if err != nil {
		return nil, err
	}
	resp, err := s.orb.HTTP().Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	b, err := io.ReadAll(io.LimitReader(resp.Body, 1<<20))
	if err != nil {
		return nil, err
	}
	if resp.StatusCode != http.StatusOK {
		return nil, &orbauth.Err{Status: resp.StatusCode, Say: bodySentence(b)}
	}
	return b, nil
}
