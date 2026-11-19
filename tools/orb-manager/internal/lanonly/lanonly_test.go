package lanonly

import (
	"errors"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

// The table IsLAN has to get exactly right, because it is the whole policy in one
// predicate: the ranges a hub may talk to, and everything else. The v4-in-v6 row
// is the one a hand-written mask gets wrong, so it is a row and not a comment.

func TestIsLANAcceptsThisMachineAndItsNetwork(t *testing.T) {
	yes := []string{
		"127.0.0.1", "127.8.9.10", // loopback, all of /8 — the bench fake orb lives here
		"10.0.0.1", "172.16.0.1", "172.31.255.254", "192.168.4.1", // the three private ranges
		"169.254.1.1",               // link-local: a board that never got a lease
		"::1", "fd00::1", "fe80::1", // the same three stories in v6
		"::ffff:192.168.4.1", // a v4 private address wearing v6 clothes
	}
	for _, s := range yes {
		if !IsLAN(net.ParseIP(s)) {
			t.Errorf("IsLAN(%s) = false, want true", s)
		}
	}
}

func TestIsLANRefusesEverythingElse(t *testing.T) {
	no := []string{
		"172.15.0.1", "172.32.0.1", // just outside 172.16/12, the classic off-by-one
		"8.8.8.8", "1.1.1.1", "2606:4700::1111", // public
		"100.64.0.1",    // carrier-grade NAT: someone else's network
		"0.0.0.0", "::", // the wildcard is an address to listen on, not to dial
		"224.0.0.251",     // multicast — mDNS listens for this, never dials it
		"255.255.255.255", // the limited broadcast
		"::ffff:8.8.8.8",  // a public address in v6 clothes: still public
	}
	for _, s := range no {
		if IsLAN(net.ParseIP(s)) {
			t.Errorf("IsLAN(%s) = true, want false", s)
		}
	}
	if IsLAN(nil) {
		t.Error("IsLAN(nil) = true, want false")
	}
	if IsLAN(net.IP{}) {
		t.Error("an empty address is not local")
	}
}

func TestControlJudgesTheAddressItIsGiven(t *testing.T) {
	ok := []string{"127.0.0.1:80", "10.0.0.9:51234", "192.168.4.1:80", "169.254.9.9:12345",
		"[::1]:3779", "[fe80::1]:80", "[fd00::1234]:8080"}
	for _, a := range ok {
		if err := Control("tcp", a, nil); err != nil {
			t.Errorf("Control(%q) = %v, want nil", a, err)
		}
	}
	bad := []string{
		"8.8.8.8:53", "1.1.1.1:80", "100.64.0.1:80", "2606:4700::1111:443",
		"[::ffff:8.8.8.8]:80",   // judged as its v4 address, and refused as such
		"0.0.0.0:80", "[::]:80", // the wildcards
		"224.0.0.251:5353", "255.255.255.255:80",
		"example.com:80", // Control never resolves: a name is a refusal
		"orb.example.com:80",
		"1.2.3.4", // no port: not a dialable address
		"",        // malformed
		"garbage",
		"999.1.1.1:80",  // not an address at all
		"1.2.3.4:80:90", // two ports: the shape net.SplitHostPort calls malformed
	}
	for _, a := range bad {
		err := Control("tcp", a, nil)
		var ref *Refused
		if !errors.As(err, &ref) {
			t.Errorf("Control(%q) = %v, want a *Refused", a, err)
			continue
		}
		if ref.Addr != a {
			t.Errorf("Control(%q) refused %q", a, ref.Addr)
		}
		if !strings.Contains(err.Error(), a) || !strings.Contains(err.Error(), "never contacts the internet") {
			t.Errorf("the refusal says too little: %q", err.Error())
		}
	}
}

// The whole claim, end to end: the client reaches a server on loopback, and the
// instant it is pointed at a public address it fails with the refusal — in
// milliseconds, which is the proof that nothing was ever sent. A real connect
// attempt to 8.8.8.8 from a machine with no route there blocks or fails as a
// network error, not as this sentence.
func TestTheClientReachesLoopbackAndRefusesTheInternet(t *testing.T) {
	var hits int
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		hits++
		_, _ = io.WriteString(w, "hello")
	}))
	defer srv.Close()

	c := Client(2 * time.Second)
	res, err := c.Get(srv.URL)
	if err != nil {
		t.Fatalf("the hub cannot reach a server on this machine: %v", err)
	}
	body, _ := io.ReadAll(res.Body)
	res.Body.Close()
	if hits != 1 || string(body) != "hello" {
		t.Fatalf("loopback fetch: %d hits, body %q", hits, body)
	}

	start := time.Now()
	res, err = c.Get("http://8.8.8.8:80/")
	elapsed := time.Since(start)
	if err == nil {
		res.Body.Close()
		t.Fatal("a dial of 8.8.8.8 went out")
	}
	var ref *Refused
	if !errors.As(err, &ref) {
		t.Fatalf("the refusal is not ours: %T %v", err, err)
	}
	if !strings.Contains(ref.Addr, "8.8.8.8") {
		t.Errorf("the refusal does not name the address: %q", ref.Addr)
	}
	if elapsed > 100*time.Millisecond {
		t.Errorf("the refusal took %s: that is what a connect attempt costs, not a refusal", elapsed)
	}
}

// An HTTP_PROXY must not be a hole in the rule: the transport sets Proxy nil, so
// the environment's proxy is never dialed and the request dies at the address it
// names instead of riding somebody's proxy out to it.
func TestAnEnvironmentProxyIsNotADoor(t *testing.T) {
	t.Setenv("HTTP_PROXY", "http://127.0.0.1:1")
	req, err := http.NewRequest(http.MethodGet, "http://example.invalid/", nil)
	if err != nil {
		t.Fatal(err)
	}
	if p, err := http.ProxyFromEnvironment(req); err != nil || p == nil {
		t.Skipf("this build consults no proxy for %v (err %v): nothing for the transport to refuse", req.URL, err)
	}
	tr := Transport(time.Second)
	// The claim is about the transport, so read it off the transport: an explicit
	// nil is the promise, and it is different from the field never having been set.
	if tr.Proxy != nil {
		t.Error("Proxy must be nil so the environment is never consulted")
	}
	if _, err := Client(2 * time.Second).Get("http://8.8.8.8/"); err == nil {
		t.Fatal("a request riding somebody's proxy went out")
	} else if ref := (*Refused)(nil); !errors.As(err, &ref) {
		t.Errorf("8.8.8.8 with HTTP_PROXY set failed as %T, want *Refused", err)
	}
}

// The dialer's own budget is the dial's, not the caller's: a board that never
// answers costs the connect timeout and nothing else.
func TestTheDialerCarriesTheControlHookAndItsTimeout(t *testing.T) {
	d := Dialer(250 * time.Millisecond)
	if d.Control == nil {
		t.Fatal("a dialer without the Control hook is a dialer with no rule")
	}
	if d.Timeout != 250*time.Millisecond {
		t.Errorf("Timeout = %s", d.Timeout)
	}
	if err := d.Control("tcp", "8.8.8.8:80", nil); err == nil {
		t.Error("the dialer this package hands out must refuse the internet")
	}
	if tr := Transport(2 * time.Second); tr.DialContext == nil {
		t.Error("a transport with no DialContext dials the default way")
	}
}
