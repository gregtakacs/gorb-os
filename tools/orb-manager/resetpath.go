package main

// resetpath.go — which way the Reset dialog's settings reset travels (F15,
// Bronze bench 2026-11-20). An orb on the USB cable used to be reset over the
// cable whatever else held: serial RESET ALL, no card, no knob. K2b (docs/specs/
// k2b-design.md §3, §7) gives a paired caller the LAN factory reset that the
// orb's own knob confirms, and ruling 53's trusted cable stays for what only it
// can do. So the hub, which holds the pairing and can ask the orb, decides:
//
//   - the orb answers over the LAN, runs K2 firmware and accepts this hub's
//     signature → "lan": the K2b ask, even when the cable is also held;
//   - otherwise a held cable → "cable": serial RESET ALL;
//   - otherwise a K2 orb this hub is not paired with → "lan" still (the orb's
//     own refusal tells the page to pair first, as K2b-5 has it);
//   - otherwise v1.1.18+ firmware without pairing → "lan-old": the typed ALL;
//   - otherwise "none".
//
// The firmware erase (lonely) is never a LAN act: it is on offer exactly when a
// cable is held, whichever path the settings reset takes.

import (
	"encoding/json"
	"errors"
	"net/http"
	"regexp"
	"strconv"
	"strings"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbauth"
)

// What the hub learned about the orb's LAN side, in the order resetPath weighs it.
const (
	resetLANNone     = "none"     // no plain address, or the orb did not answer at it
	resetLANPaired   = "paired"   // K2 firmware, and a signed read from this hub was accepted
	resetLANUnpaired = "unpaired" // K2 firmware, and this hub's signature was not accepted
	resetLANOld      = "old"      // no K2 gate, firmware v1.1.18 or later (the typed-word door)
	resetLANNoDoor   = "nodoor"   // no K2 gate and older firmware: no LAN reset at all
)

type resetFacts struct {
	IP   string // the plain IPv4 the page names, or ""
	Port string // the cable the page holds for this orb, or ""
	LAN  string // one of the resetLAN* words
}

// resetPlan is the dialog's answer: which path the settings reset takes, and
// whether the firmware erase is on offer. Why says, for a cable path chosen while
// an address is known, what kept the LAN path out ("unpaired", "unreachable",
// "no_lan_door"), so the page can say it in one clause.
type resetPlan struct {
	Path     string `json:"path"`
	IP       string `json:"ip,omitempty"`
	Port     string `json:"port,omitempty"`
	Firmware bool   `json:"firmware"`
	Why      string `json:"why,omitempty"`
}

func resetPath(f resetFacts) resetPlan {
	p := resetPlan{IP: f.IP, Port: f.Port, Firmware: f.Port != ""}
	switch {
	case f.IP != "" && f.LAN == resetLANPaired:
		p.Path = "lan"
	case f.Port != "":
		p.Path = "cable"
		if f.IP != "" {
			switch f.LAN {
			case resetLANUnpaired:
				p.Why = "unpaired"
			case resetLANNone:
				p.Why = "unreachable"
			default:
				p.Why = "no_lan_door"
			}
		}
	case f.IP != "" && f.LAN == resetLANUnpaired:
		p.Path = "lan"
	case f.IP != "" && f.LAN == resetLANOld:
		p.Path = "lan-old"
	default:
		p.Path = "none"
	}
	if p.Path != "cable" {
		p.Why = ""
	}
	return p
}

var resetStampRe = regexp.MustCompile(`v(\d+)\.(\d+)\.(\d+)`)

// resetFwAtLeast is tabs.js's tabFwAtLeast: an unreadable stamp answers false.
func resetFwAtLeast(fw string, want [3]int) bool {
	m := resetStampRe.FindStringSubmatch(fw)
	if m == nil {
		return false
	}
	for i := 0; i < 3; i++ {
		v, _ := strconv.Atoi(m[i+1])
		if v != want[i] {
			return v > want[i]
		}
	}
	return true
}

// resetLAN asks the orb at ip what its LAN side can do: its open status read for
// the gate and the firmware, then — on a K2 orb — the signed paired list, which
// answers 200 exactly when this hub's pairing is accepted.
func (s *Server) resetLAN(r *http.Request, ip string) string {
	if ip == "" || s.orb == nil {
		return resetLANNone
	}
	raw, err := s.orbGetRaw(r, s.pairAddr(ip), "/api/v1/status")
	if err != nil {
		return resetLANNone
	}
	var st struct {
		Auth int    `json:"auth"`
		FW   string `json:"fw"`
	}
	if json.Unmarshal(raw, &st) != nil {
		return resetLANNone
	}
	if st.Auth != 1 {
		if resetFwAtLeast(st.FW, [3]int{1, 1, 18}) {
			return resetLANOld
		}
		return resetLANNoDoor
	}
	if _, err := s.orbGetRaw(r, s.pairAddr(ip), "/api/v1/paired"); err != nil {
		var e *orbauth.Err
		if errors.As(err, &e) && e.Status != 0 {
			return resetLANUnpaired
		}
		return resetLANNone
	}
	return resetLANPaired
}

// h_orbResetPath answers GET /api/orb/reset/path?ip=&port= with the resetPlan.
// It changes nothing: two reads of the orb, signed the way every hub dial is.
func (s *Server) h_orbResetPath(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		pairRefuse(w, http.StatusMethodNotAllowed, refuse("hub.http.get-only"))
		return
	}
	ip := strings.TrimSpace(r.URL.Query().Get("ip"))
	if ip != "" && !isIPv4(ip) {
		ip = "" // an IPv6 or a name: no LAN path, as the dialog has always had it
	}
	port := strings.TrimSpace(r.URL.Query().Get("port"))
	if len(port) > 256 {
		pairRefuse(w, http.StatusBadRequest, refuse("hub.refuse.reset-port-name-too-long"))
		return
	}
	plan := resetPath(resetFacts{IP: ip, Port: port, LAN: s.resetLAN(r, ip)})
	b, _ := json.Marshal(plan)
	writePairJSON(w, http.StatusOK, string(b))
}
