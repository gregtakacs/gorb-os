package orbnet

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// The trailer frame against the K1 vectors (tests/fixtures/k1/vectors.json, written by
// tools/host_sig_test.py --gen-vectors from orbsign.py): every app vector the orb calls
// damaged is damaged here, the unsigned one is unsigned, and every other one carries a
// trailer — including app-untrusted, which the ORB answers unsigned because it does not
// trust the key: the hub cannot see that, and must not claim it can.
func TestAppSignatureFrameMatchesTheK1Vectors(t *testing.T) {
	dir := filepath.Join("..", "..", "..", "..", "tests", "fixtures", "k1")
	raw, err := os.ReadFile(filepath.Join(dir, "vectors.json"))
	if err != nil {
		t.Fatal(err)
	}
	var v struct {
		Cases []struct{ Name, Kind, File, Expect string }
	}
	if err := json.Unmarshal(raw, &v); err != nil {
		t.Fatal(err)
	}
	seen := map[string]int{}
	for _, c := range v.Cases {
		if c.Kind != "app" {
			continue
		}
		b, err := os.ReadFile(filepath.Join(dir, c.File))
		if err != nil {
			t.Fatal(err)
		}
		want := AppSigTrailer
		switch {
		case c.Expect == "damaged":
			want = AppSigDamaged
		case c.Name == "app-unsigned":
			want = AppSigUnsigned
		}
		if got := AppSignature(b); got != want {
			t.Errorf("%s (orb says %q): AppSignature = %q, want %q", c.Name, c.Expect, got, want)
		}
		seen[want]++
	}
	if seen[AppSigUnsigned] != 1 || seen[AppSigDamaged] < 5 || seen[AppSigTrailer] < 5 {
		t.Errorf("the vectors no longer cover every word: %v", seen)
	}
	// Short and empty files are unsigned, never a panic.
	for _, b := range [][]byte{nil, []byte("ORBSIG01"), []byte(strings.Repeat("x", 15) + "ORBSIG01")} {
		if got := AppSignature(b); got != AppSigUnsigned && got != AppSigDamaged {
			t.Errorf("AppSignature(%d B) = %q", len(b), got)
		}
	}
}
