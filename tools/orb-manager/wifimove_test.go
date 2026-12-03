//go:build linux || darwin

package main

// Bench v1.9.16d (M5, M6): after every one of four moves Orb Manager said "this computer is
// not on that network" or "the orb is not answering on this network" while the orb answered
// at the same address in 0.2 s. The hunt read `d.ip` off the hub's {ok, data} envelope, so it
// never found anything, and it never asked the address the orb itself reported or the one it
// left. These pin the hub's live answer (where?try=) and the page's whole move, end to end.

import (
	"fmt"
	"net"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbfake"
	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbnet"
)

const moveMAC = "a1b2c3d4e5f8"

// where?try= answers the address that answered as this chip, grants it, and refuses when
// nothing there carries the MAC; an unroutable address in the list costs no wrong answer.
func TestWhereTryAnswersTheBoardThatAnswers(t *testing.T) {
	s := newHub()
	o := orbfake.New()
	o.SetAddress(moveMAC, "127.0.0.1")
	ip, _ := fakeOrbServer(t, s, o)

	ask := func(q string) (int, map[string]any) {
		return getJSONHandlerRaw(t, s.h_orbWhere, q)
	}
	_, env := ask("?mac=" + moveMAC + "&try=192.0.2.1," + ip)
	d, _ := env["data"].(map[string]any)
	if env["ok"] != true || d["ip"] != ip || d["answered"] != true || d["ssid"] != "orbfake-net" {
		t.Fatalf("where?try= answered %v; want %s, answered, with the orb's network", env, ip)
	}
	if !s.grants.allowed(ip) {
		t.Error("an address that answered as the chip was not granted")
	}
	if alive, known := s.live.verdict(ip, time.Now()); !known || !alive {
		t.Error("an address that answered as the chip was not filed alive")
	}
	// Another chip at the address is not this board.
	if _, env := ask("?mac=aabbccddeeff&try=" + ip); env["ok"] == true {
		t.Errorf("a status with another MAC was taken as the board: %v", env)
	}
	// Nothing answering: a refusal, never the remembered address.
	s2 := newHub()
	s2.grants.learnAs("192.0.2.9", moveMAC)
	if _, env := getJSONHandlerRaw(t, s2.h_orbWhere, "?mac="+moveMAC+"&try=192.0.2.1"); env["ok"] == true {
		t.Errorf("where?try= answered a remembered address nobody answered at: %v", env)
	}
}

// moveOrb is the bench's orb on the wire: the join's reply dies with the connection the orb
// leaves (the orb starts the try first), and, when silentTry is set, the try door never
// answers this hub either (the 80 s "Moving" of M5). Status answers at the same address
// throughout, naming the network the orb is on.
type moveOrb struct {
	o         *orbfake.Orb
	nets      []orbfake.Net
	silentTry bool
	hangTry   bool // the try door takes the request and never answers it
	joins     int32
	tries     int32
}

func (m *moveOrb) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	kill := func() {
		if hj, ok := w.(http.Hijacker); ok {
			if c, _, err := hj.Hijack(); err == nil {
				_ = c.Close()
				return
			}
		}
		w.WriteHeader(http.StatusBadGateway)
	}
	switch r.URL.Path {
	case "/api/v1/wifi/scan":
		// The fake's scan stays "scanning" until a test settles it: the air answers at once.
		m.o.ServeHTTP(w, r)
		m.o.SetNetworks(m.nets...)
		return
	case "/api/v1/wifi/join":
		atomic.AddInt32(&m.joins, 1)
		m.o.ServeHTTP(httptest.NewRecorder(), r)
		// The orb settles the try on its own: one read of the door, off the wire.
		m.o.ServeHTTP(httptest.NewRecorder(), httptest.NewRequest(http.MethodGet, "/api/v1/wifi/try", nil))
		kill()
		return
	case "/api/v1/wifi/try":
		atomic.AddInt32(&m.tries, 1)
		if m.silentTry {
			kill()
			return
		}
		if m.hangTry {
			select {
			case <-r.Context().Done():
			case <-time.After(40 * time.Second):
			}
			return
		}
	}
	m.o.ServeHTTP(w, r)
}

const moveDriver = `(function(){` + omDriverHead + `
async function main(){
 try{
  var sc=await (await fetch("/__scenario")).json();
  setInterval(say,1000);
  if(!await pick())return;
  if(!await tab("fw"))return;
  rep.resetDisabled=$("#mn-resetbtn").disabled; rep.resetWhyHidden=$("#mn-resetwhy").hidden;
  var ch=await until(function(){var b=$("#mn-wifi-change");return b&&!b.hidden&&b;},10000);
  if(!ch){step("no-change");return;}
  ch.click();
  var nr=await until(function(){var b=$("#mn-wifi-netroute");return b&&!b.hidden&&b;},5000);
  if(!nr){step("no-route");return;}
  // OM-b first: Try with nothing picked says so.
  nr.click();
  $("#mn-wifi-net").textContent="";
  $("#mn-wifi-try").click();
  await sleep(200);
  rep.emptyTry=$("#mn-wifi-status").textContent;
  var opt=await until(function(){return Array.prototype.find.call($("#mn-wifi-net").options,function(o){return o.value===sc.ssid;});},15000);
  if(!opt){step("no-network");rep.nets=$("#mn-wifi-net").innerHTML;return;}
  $("#mn-wifi-net").value=sc.ssid;
  $("#mn-wifi-pass").value=sc.pass;
  $("#mn-wifi-try").click();
  var ok=await until(function(){return !$("#cf-mask").hidden&&$("#cf-ok");},5000);
  if(!ok){step("no-ask");return;}
  ok.click();
  var t1=Date.now(), last="";
  var res=await until(function(){
    var s=$("#mn-wifi-status").textContent;
    if(s&&s!==last){last=s;rep.lines.push(s+" @"+(Date.now()-t1));}
    var r=$("#mn-wifi-result");return r&&!r.hidden&&r.textContent;},sc.wait);
  rep.result=res||"";
  rep.ms=Date.now()-t1;
  step("result");
 }catch(e){rep.errors.push(String(e&&e.stack||e));}
 finally{rep.done=true;await say();}
}
main();
})();`

func runMove(t *testing.T, silentTry bool) (map[string]any, *moveOrb) {
	t.Helper()
	return runMoveWith(t, &moveOrb{silentTry: silentTry})
}

func runMoveWith(t *testing.T, m *moveOrb) (map[string]any, *moveOrb) {
	t.Helper()
	o := orbfake.New()
	o.SetAddress(moveMAC, "127.0.0.1")
	o.SetState("connected")
	nets := []orbfake.Net{{SSID: "Net-A", RSSI: -40, Ch: 1}, {SSID: "Net-B", RSSI: -50, Ch: 6}}
	o.SetNetworks(nets...)
	m.o, m.nets = o, nets
	s, _ := omLiveHub(t, m, moveMAC, "v1.9.16")
	rep := omLiveRun(t, s, moveDriver, map[string]any{"ssid": "Net-B", "pass": "password123", "wait": 60000}, 120*time.Second)
	t.Logf("steps %v\nlines %v\nresult %q in %v ms", rep["steps"], rep["lines"], rep["result"], rep["ms"])
	return rep, m
}

func wantMoved(t *testing.T, rep map[string]any, within time.Duration) {
	t.Helper()
	res, _ := rep["result"].(string)
	want := "Moved: the orb is on “Net-B” and answers at 127.0.0.1."
	if res != want {
		t.Errorf("the move ended %q, want %q", res, want)
	}
	if ms, _ := rep["ms"].(float64); time.Duration(ms)*time.Millisecond > within {
		t.Errorf("the result took %v ms, want under %v", ms, within)
	}
	for _, l := range rep["lines"].([]any) {
		if strings.Contains(fmt.Sprint(l), "not on that network") || strings.Contains(fmt.Sprint(l), "does not answer") {
			t.Errorf("the panel said %q about an orb that answered", l)
		}
	}
}

// The orb reports joined on its try door: the result names where it answers within seconds.
func TestWifiMoveSaysWhereTheOrbAnswers(t *testing.T) {
	rep, m := runMove(t, false)
	wantMoved(t, rep, 15*time.Second)
	if atomic.LoadInt32(&m.joins) != 1 {
		t.Errorf("the orb was asked to join %d times", m.joins)
	}
	if e, _ := rep["emptyTry"].(string); e != "Pick a network first." {
		t.Errorf("Try with no network picked said %q (OM-b)", e)
	}
	// OM-a: an orb on this network with no cable here can still be reset (the LAN path).
	if rep["resetDisabled"] != false || rep["resetWhyHidden"] != true {
		t.Errorf("Reset on a LAN orb with no cable: disabled=%v, reason hidden=%v; want enabled, no reason line",
			rep["resetDisabled"], rep["resetWhyHidden"])
	}
}

// The try door never answers this hub (the bench's 80 s "Moving"): the orb's status at the
// address it left names the new network, and that is the move done.
func TestWifiMoveLandsWhenTheTryDoorIsSilent(t *testing.T) {
	rep, m := runMove(t, true)
	wantMoved(t, rep, 20*time.Second)
	if atomic.LoadInt32(&m.tries) == 0 {
		t.Error("the watch never asked the try door")
	}
}

// OM-a: Reset is lit by either way to the orb, and when neither stands the page says why
// in words from the words file, beside the button rather than in a hover title.
func TestResetSaysWhyWhenItCannot(t *testing.T) {
	app := readWebFileRaw(t, "app.js")
	fn := webFn(t, app, "function gateFwButtons()")
	for _, want := range []string{`!!(current.port || current.ip)`, `reset.disabled = !canReset`, `resetWhy.hidden = canReset`} {
		if !strings.Contains(fn, want) {
			t.Errorf("gateFwButtons lost %s", want)
		}
	}
	page := readWebFileRaw(t, "index.html")
	if !strings.Contains(page, `id="mn-resetwhy"`) || !strings.Contains(page, `data-w="hub.page.reset-needs-a-route"`) {
		t.Error("the page has no reason line for a greyed Reset")
	}
	if w := hubWords(t)["hub.page.reset-needs-a-route"]; wordValue(w.Text) == "" {
		t.Error("the reason is not in the words file")
	}
}

// Bench v1.9.16e (M5): one of four moves held "Moving" 32 s after the orb said joined. A
// try door that hangs (takes the request, never answers) must not hold the panel: the
// address the orb left is asked beside it, and the result comes within seconds.
func TestWifiMoveLandsWhenTheTryDoorHangs(t *testing.T) {
	rep, m := runMoveWith(t, &moveOrb{hangTry: true})
	wantMoved(t, rep, 8*time.Second)
	if atomic.LoadInt32(&m.tries) == 0 {
		t.Error("the watch never asked the try door")
	}
}

// where?try= does not wait for a dead address once another has answered as the chip: an
// address that takes the dial and never replies (a network the orb has left) cost the whole
// device budget before this, on every look.
func TestWhereTryDoesNotWaitOnADeadAddress(t *testing.T) {
	good := orbfake.New()
	good.SetAddress(moveMAC, "127.0.0.1")
	lg, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Skip(err)
	}
	port := lg.Addr().(*net.TCPAddr).Port
	ld, err := net.Listen("tcp", fmt.Sprintf("127.0.0.2:%d", port))
	if err != nil {
		lg.Close()
		t.Skip("no second loopback address:", err)
	}
	gs := &http.Server{Handler: good}
	ds := &http.Server{Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		select {
		case <-r.Context().Done():
		case <-time.After(10 * time.Second):
		}
	})}
	go gs.Serve(lg)
	go ds.Serve(ld)
	t.Cleanup(func() { gs.Close(); ds.Close() })

	s := newHub()
	s.gate = orbnet.NewDialGate()
	s.orb = orbnet.NewGatedClient(5*time.Second, s.gate, orbnet.ClassControl)
	s.orb.DevicePort = fmt.Sprint(port)
	t0 := time.Now()
	hit := s.whereAnswering(moveMAC, "127.0.0.2,127.0.0.1")
	if hit == nil || hit["ip"] != "127.0.0.1" {
		t.Fatalf("where answered %v, want 127.0.0.1", hit)
	}
	if d := time.Since(t0); d > 2*time.Second {
		t.Errorf("the answer waited %v on the dead address", d)
	}
}
