package firmware

import (
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
)

// orderTable is tests/fixtures/k1/version-order.json: the one version order as
// data, shared by the hub's Go, the orb's C (tools/host_sig_driver.c's `ver` verb)
// and orbsign.py, so "the hub agrees with the orb" is a fact a script checks
// rather than a promise two ports make separately.
type orderTable struct {
	Format int `json:"format"`
	Cases  []struct {
		Installed string `json:"installed"`
		Incoming  string `json:"incoming"`
		Want      string `json:"want"`
	} `json:"cases"`
}

func readOrderTable(t *testing.T) orderTable {
	t.Helper()
	// The table lives at the repo root's test-fixture directory; from this
	// package that is four levels up. Nothing else reads it by path — the C
	// driver is handed it by k1-6-verify.sh.
	p := filepath.Join("..", "..", "..", "..", "tests", "fixtures", "k1", "version-order.json")
	raw, err := os.ReadFile(p)
	if err != nil {
		t.Fatalf("read %s: %v", p, err)
	}
	var tab orderTable
	if err := json.Unmarshal(raw, &tab); err != nil {
		t.Fatalf("parse %s: %v", p, err)
	}
	if tab.Format != 1 {
		t.Fatalf("%s: format %d, want 1", p, tab.Format)
	}
	// k1-6-verify.sh checks the same floor through the C driver; a table that
	// quietly shrinks below it stops being the shared contract.
	if len(tab.Cases) < 15 {
		t.Fatalf("%s: %d cases, want at least 15", p, len(tab.Cases))
	}
	return tab
}

// TestOrderRunsTheSharedTable is the hub's half of ruling 56: every case the orb's
// driver is checked against, Order must answer the same word for. Identical,
// strictly-newer and every ask shape (older, same release another build, a stamp
// that does not parse at all) all come through here.
func TestOrderRunsTheSharedTable(t *testing.T) {
	tab := readOrderTable(t)
	for _, c := range tab.Cases {
		if got := Order(c.Installed, c.Incoming); string(got) != c.Want {
			t.Errorf("Order(%q, %q) = %s, want %s", c.Installed, c.Incoming, got, c.Want)
		}
	}
}

// TestOrderWordsAreTheContract pins the three words themselves. They travel in
// JSON to the page and back in a test's expectations; renaming one is a contract
// change that should fail here rather than in a browser.
func TestOrderWordsAreTheContract(t *testing.T) {
	for _, tc := range []struct {
		installed, incoming string
		want                OrderVerdict
	}{
		{"v1.2.3", "v1.2.3", OrderIdentical},
		{"", "", OrderAsk}, // two unknowns are not "the same version"
		{"v1.2.3", "v1.2.4", OrderNewer},
		{"v1.2.4", "v1.2.3", OrderAsk},
	} {
		if got := Order(tc.installed, tc.incoming); got != tc.want {
			t.Errorf("Order(%q, %q) = %q, want %q", tc.installed, tc.incoming, got, tc.want)
		}
	}
	if string(OrderNewer) != "newer" || string(OrderIdentical) != "identical" || string(OrderAsk) != "ask" {
		t.Errorf("the order's words changed: %q %q %q", OrderNewer, OrderIdentical, OrderAsk)
	}
}

// TestOrderMetadataNeverOrders pins parseStamp's one widening: build metadata the
// hub's own regex cannot name (§5's grammar is semver's, version.go's Commit group
// is seven hex digits) must not order and must not hide an ordering either. The
// first two pairs are the orb's answers; the last two are the ask-safe half — a
// tail that is not metadata at all stays unparsed, and so asks.
func TestOrderMetadataNeverOrders(t *testing.T) {
	for _, tc := range []struct {
		installed, incoming string
		want                OrderVerdict
	}{
		{"v1.2.3+abc-dirty", "v1.2.4", OrderNewer},   // §5: metadata never orders
		{"v1.2.3+a", "v1.2.3+b", OrderAsk},           // one release, two builds
		{"v1.2.3+", "v1.2.4", OrderAsk},              // empty metadata: not a stamp
		{"v1.2.3++zz", "v1.2.4", OrderAsk},           // malformed metadata: not a stamp
		{"v1.200.3", "v1.200.4", OrderAsk},           // 3-digit components are the orb's grammar, not the hub's; the hub asks
		{"  v1.2.3+aaaaaaa  ", "v1.2.4", OrderNewer}, // the trim is version.go's, and stays
	} {
		if got := Order(tc.installed, tc.incoming); got != tc.want {
			t.Errorf("Order(%q, %q) = %s, want %s", tc.installed, tc.incoming, got, tc.want)
		}
	}
}
