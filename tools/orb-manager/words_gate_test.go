package main

import (
	"encoding/json"
	"strings"
	"testing"
	"time"
)

// the dial gate's and the Forget gate's refusals are the hub's words: the door answers the code,
// the row carries it beside the English, and the English reads as it always did
func TestDialAndForgetGatesSayTheirWords(t *testing.T) {
	s := proxyWith(t, nil)
	ok, why := s.mayDialSaid("192.0.2.9")
	if ok || why == nil || why.Code != "hub.refuse.dial-not-granted" || why.Vars["ip"] != "192.0.2.9" {
		t.Fatalf("an ungranted dial = %v %+v", ok, why)
	}
	const want = "the hub will not dial 192.0.2.9: it is not an orb address this hub learned over USB or was given. Enter the orb's address in the Manage card first."
	if _, s2 := s.mayDial("192.0.2.9"); s2 != want || why.Error() != want {
		t.Errorf("the dial refusal reads %q", s2)
	}
	if ok, why := s.forgetGateSaid("", time.Now(), true); ok || why.Code != "hub.refuse.forget-no-mac" {
		t.Errorf("a mac-less Forget = %v %+v", ok, why)
	}
	if _, w := s.forgetGate("  ", time.Now(), true); w != "this row has no mac yet, so there is no fleet entry to forget" {
		t.Errorf("the Forget refusal reads %q", w)
	}
	// a nested state phrase and a count word ride as {code, vars} and read in English
	r := cableProofRefusal("/dev/ttyACM0", "b")
	if r.Error() != "on a cable at /dev/ttyACM0, answering the orb console door, it waits for a network: provision it to give the row an address" {
		t.Errorf("the cable proof reads %q", r.Error())
	}
	var row orbRow
	row.refusal(r)
	b, _ := json.Marshal(row)
	if row.Refusal != r.Error() || !strings.Contains(string(b), `"refusalSaid":{"code":"hub.refuse.row-cable-proven","vars":{"port":"/dev/ttyACM0","state":{"code":"hub.line.cable-state-b","vars":{}}}}`) {
		t.Errorf("a row with a coded refusal marshals as %s", b)
	}
	row.refusal(nil)
	if row.Refusal != "" || row.RefusalSaid != nil {
		t.Errorf("a cleared refusal left %+v", row)
	}
	if got := refuse("hub.refuse.dial-contended", "ip", "10.0.0.5", "count", lenWord(3), "macs", "a, b, c").Error(); got != "10.0.0.5 is announced by three boards (a, b, c); the hub cannot tell which one the page meant, so it dials neither" {
		t.Errorf("a contended dial reads %q", got)
	}
}
