// Package lanonly is the hub's one way out, and the rule that door enforces:
// Orb Manager is a standalone product, so every connection it opens goes to
// this computer or to a machine on the network it sits on (SA1, orb-os-net
// design ruling 58). There is no update check, no store, no tile host and no
// telemetry behind any other address, and this package is what makes that a
// property of the code rather than of what happens to be left in it: a hub
// built here cannot contact the internet even when a bug in a caller asks it
// to.
//
// The rule is written once, as a net.Dialer Control func, because Control runs
// after the dialer has resolved a name and before connect(2): the refusal is
// therefore cheaper than a packet, and it lands on the address actually being
// dialed rather than on whatever a hostname happened to mean at some other
// moment. nointernet_test.go is the other half — the static check that fails
// the build if code linked into the hub opens a socket any other way, so this
// file cannot be routed around by growing a second dialer elsewhere.
//
// It is standard library only and imports nothing from this module, so any
// package here can reach it without a cycle, including the ones a caller might
// otherwise have to bypass.
package lanonly

import (
	"crypto/tls"
	"net"
	"net/http"
	"syscall"
	"time"
)

// IsLAN reports whether ip is an address on this computer or its local network:
// loopback (127.0.0.0/8, ::1), private (10/8, 172.16/12, 192.168/16, fc00::/7)
// or link-local unicast (169.254/16, fe80::/10). An IPv4-mapped IPv6 address is
// judged as its IPv4 address. Everything else is false: public addresses,
// 0.0.0.0 and ::, multicast, 255.255.255.255, 100.64.0.0/10 (carrier-grade
// NAT), nil.
//
// Carrier-grade NAT is deliberately not a local network. A hub dialing
// 100.64.0.0/10 dials its provider's carrier, not a board in the room.
func IsLAN(ip net.IP) bool {
	if ip == nil {
		return false
	}
	// Every test below is the IPv4 test whenever the address is a v4 one wearing
	// v6 clothes; ::ffff:8.8.8.8 is 8.8.8.8, and it is refused as such.
	if v4 := ip.To4(); v4 != nil {
		ip = v4
	}
	if ip.IsLoopback() { // 127.0.0.0/8 and ::1: this machine, and the bench fake orb
		return true
	}
	if ip.IsPrivate() { // RFC 1918 and RFC 4193: 10/8, 172.16/12, 192.168/16, fc00::/7
		return true
	}
	return ip.IsLinkLocalUnicast() // 169.254/16 and fe80::/10: a board with no DHCP yet
}

// Refused is the error a refused dial returns. It names the address rather than
// the rule so a caller's sentence — "no orb answering at …", the maps
// forwarder's 502 — still says what was tried.
type Refused struct{ Addr string }

func (e *Refused) Error() string {
	return "refused to connect to " + e.Addr +
		": not a local-network address (Orb Manager never contacts the internet)"
}

// Control is a net.Dialer Control func: it splits address with
// net.SplitHostPort, parses the host as an IP literal (the dialer has already
// resolved names by then), and returns *Refused when the host is not an IP
// literal or IsLAN says false. It runs before connect(2).
//
// It never resolves a name, and so a name is a refusal: the hub dials orbs and
// tile hosts by IP literal, and an address that has to be looked up to be
// judged is an address this product has no business dialing. Keep this cheap —
// it runs on every dial of every connection the hub opens.
func Control(network, address string, _ syscall.RawConn) error {
	host, _, err := net.SplitHostPort(address)
	if err != nil {
		// No port to speak of: not a TCP address this hub dials, and the shape a
		// hand-built or mangled address arrives looking like.
		return &Refused{Addr: address}
	}
	if ip := net.ParseIP(host); ip == nil || !IsLAN(ip) {
		return &Refused{Addr: address}
	}
	return nil
}

// Dialer is a net.Dialer that can only reach the local network, with the whole
// connect bounded by timeout. This is the only net.Dialer in the hub, which is
// why it lives here: the composite literal is the thing the static check
// counts, so the exemption is a file, not a call site.
func Dialer(timeout time.Duration) *net.Dialer {
	return &net.Dialer{Timeout: timeout, Control: Control}
}

// Transport is an *http.Transport that dials through Dialer and never through a
// proxy: Proxy is nil, so an HTTP_PROXY in the environment is not a way for a
// machine's settings to put the hub on the internet. It does not negotiate
// HTTP/2 — an orb's httpd and every tile server worth talking to here answer
// HTTP/1.1, and h2 is reached only over TLS, which the hub never dials anyway —
// and it has no TLS dial hook of its own, so there is no path that connects
// first and checks the address later.
//
// dialcheck: exempt — the one door. Rule 2 is written for callers outside this
// file: a Transport written down anywhere else picks its own DialContext, and
// the one below is pinned to Dialer in the line below it. A Transport is a
// field-by-field literal here, not a copy of http.DefaultTransport, so nothing
// carried from the default can reopen what these fields close.
func Transport(dialTimeout time.Duration) *http.Transport {
	return &http.Transport{
		DialContext:       Dialer(dialTimeout).DialContext,
		Proxy:             nil, // read the line above: this is deliberate, not the default
		ForceAttemptHTTP2: false,
		// A non-nil, empty map is http.Transport's documented way to say "no
		// protocol negotiation beyond HTTP/1.1", and it survives a Clone, which
		// is how orbnet's preempting transport keeps the promise.
		TLSNextProto: map[string]func(authority string, c *tls.Conn) http.RoundTripper{},
	}
}

// Client is an *http.Client whose every request goes out through Transport —
// the one client shape the hub has. timeout is the whole-request budget; the
// dial inside it gets its own, shorter one, because a connect to a board that
// is not answering should fail while the caller still cares.
func Client(timeout time.Duration) *http.Client {
	return &http.Client{Timeout: timeout, Transport: Transport(3 * time.Second)}
}
