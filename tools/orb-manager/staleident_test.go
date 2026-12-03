//go:build linux || darwin

package main

// Bench v1.9.16e: Orb Manager's orb header kept "no orb answering at 192.168.2.32: ... did
// not answer in time." from a look during a reboot, above working tabs, for an hour. The
// line is the miss's; the next good answer from the same orb puts the ordinary line back.

import (
	"net/http"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbfake"
)

// downFor is an orb that answers nothing for its first d (the reboot the look met), then
// answers as the fake does.
type downFor struct {
	o     *orbfake.Orb
	d     time.Duration
	mu    sync.Mutex
	first time.Time
}

func (f *downFor) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	f.mu.Lock()
	if f.first.IsZero() {
		f.first = time.Now()
	}
	down := time.Since(f.first) < f.d
	f.mu.Unlock()
	if down && r.URL.Path == "/api/v1/status" {
		if hj, ok := w.(http.Hijacker); ok {
			if c, _, err := hj.Hijack(); err == nil {
				_ = c.Close()
				return
			}
		}
		w.WriteHeader(http.StatusBadGateway)
		return
	}
	f.o.ServeHTTP(w, r)
}

const staleIdentDriver = `(function(){` + omDriverHead + `
async function main(){
 try{
  setInterval(say,1000);
  if(!await pick())return;
  rep.first=$("#mn-orbident").textContent;
  var ok=await until(function(){return !/no orb answering/.test($("#mn-orbident").textContent) && $("#mn-orbident").textContent;},30000);
  rep.after=ok||$("#mn-orbident").textContent;
  rep.curfw=$("#mn-curfw").textContent;
  step("result");
 }catch(e){rep.errors.push(String(e&&e.stack||e));}
 finally{rep.done=true;await say();}
}
main();
})();`

func TestOrbHeaderClearsTheMissOnTheNextGoodAnswer(t *testing.T) {
	o := orbfake.New()
	o.SetAddress(moveMAC, "127.0.0.1")
	o.SetState("connected")
	s, _ := omLiveHub(t, &downFor{o: o, d: 3 * time.Second}, moveMAC, "v1.9.16")
	rep := omLiveRun(t, s, staleIdentDriver, nil, 90*time.Second)
	first, _ := rep["first"].(string)
	after, _ := rep["after"].(string)
	t.Logf("first %q after %q curfw %q", first, after, rep["curfw"])
	if !strings.Contains(first, "no orb answering") {
		t.Skipf("the first read did not meet the outage (%q); nothing to clear", first)
	}
	if strings.Contains(after, "no orb answering") || !strings.Contains(after, moveMAC) {
		t.Errorf("the header still reads %q after the orb answered; want the MAC and address line", after)
	}
}
