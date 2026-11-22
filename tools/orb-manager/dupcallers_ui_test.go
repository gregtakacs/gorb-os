package main

import (
	"os"
	"strings"
	"testing"
)

// Bench integration-9b note: re-pairing from a fresh config left the old caller listed beside
// the new one. The rule (pairRenderList's comment): the orb keeps every pairing; the hub retires
// its own old caller when its config knows it (retireCaller), and when it cannot, the Pairing
// face names the rows that share a name so the owner removes the stale one.
func TestThePairingFaceNamesCallersThatShareAName(t *testing.T) {
	tabs := readWebFile(t, "tabs.js")
	fn := webFn(t, tabs, "function pairRenderList(rows, own)")
	for _, want := range []string{"const sameName = new Map();", "sameName.get(", "> 1",
		"another caller has this name", "Remove it", "keeps every pairing", "retireCaller"} {
		if !strings.Contains(fn, want) {
			t.Errorf("pairRenderList lacks %q", want)
		}
	}
	// This hub's own row is never the one flagged: it is the row that is certainly live.
	own, dup := strings.Index(fn, "if (own && c.id === own) {"), strings.Index(fn, "another caller has this name")
	if own < 0 || dup < own || !strings.Contains(fn[own:dup], "} else if (c.name && sameName.get(") {
		t.Error("the same-name hint must be the else of this hub's own row")
	}
	// The hub half of the rule still stands: a re-pair that knows its old caller retires it.
	b, err := os.ReadFile("pairing.go")
	if err != nil {
		t.Fatal(err)
	}
	pair := string(b)
	if !strings.Contains(pair, "s.retireCaller(s.pairAddr(ip), mac, prev.ID, id)") {
		t.Error("the cable pair no longer retires this hub's previous caller")
	}
}
