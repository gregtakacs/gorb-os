// auth_race_test.go is the -race regression for the paired list's copy on disk. The enforcing
// double saves that list from its HTTP handlers (after, auth.go), from the factory reset's own
// two-second timer (applyReset) and from the menu's FactoryReset, and a save reads k.sum, writes
// it back and rewrites the one .tmp file the -paired-file renames through. Two of those at once is
// a real bug in the double — the file can end up holding the older list — and not only something
// the detector complains about.

package orbfake

import (
	"encoding/json"
	"os"
	"path/filepath"
	"sync"
	"testing"
)

// TestSaveIsSerialised drives save the way the handlers and the reset timer drive it: eight
// callers, fifty forced writes each, so every one of them takes the snapshot and rewrites the
// file. Under -race this reports a data race before the save lock exists and is clean after it.
// The three things checked once the callers are done are the file they owed: it is there, it
// parses as the list, and nobody left a half-written temp file behind. No sleeps — the wait group
// is the only ordering.
func TestSaveIsSerialised(t *testing.T) {
	path := filepath.Join(t.TempDir(), "paired.json")
	f, _ := enforced(t, func(o *Orb) { o.SetPairedFile(path) })
	f.mu.Lock()
	k := f.k2
	f.mu.Unlock()
	if k == nil {
		t.Fatal("the enforcing double has no K2 state to save")
	}

	var wg sync.WaitGroup
	for i := 0; i < 8; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for j := 0; j < 50; j++ {
				k.save(true)
			}
		}()
	}
	wg.Wait()

	b, err := os.ReadFile(path)
	if err != nil {
		t.Fatalf("the paired file: %v", err)
	}
	var pf pairedFile
	if err := json.Unmarshal(b, &pf); err != nil {
		t.Fatalf("the paired file is not the JSON a save writes: %v\n%s", err, b)
	}
	if pf.Boot != k.v.Boot() {
		t.Errorf("the paired file names boot %q, want this boot %q", pf.Boot, k.v.Boot())
	}
	if fi, err := os.Stat(path + ".tmp"); err == nil {
		t.Errorf("a save left its temp file behind: %s (%d bytes)", fi.Name(), fi.Size())
	}
}
