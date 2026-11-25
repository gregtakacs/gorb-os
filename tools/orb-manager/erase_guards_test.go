package main

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"reflect"
	"regexp"
	"sort"
	"strings"
	"testing"
	"unsafe"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbauth"
)

// v1.9.2 §9 (docs/specs/v192-fw-design.md, rulings 1 and 10): the hub's erase shape, and the
// refusal contract the pairing hygiene rests on, pinned by tests rather than by memory.
//
// BF26's flood and the B-wording incident both end at the same place: a page that re-dials a
// refusal instead of saying it, and an erase door that outlives the one that replaced it. The
// guards here are the two things the design says must stay true — there is exactly one erase
// door, and the lonely image behind it is the bytes that were staged for it — plus one
// contract row for the close posture a 401 refusal now carries: the hub's own refusal reader
// must survive an orb hanging up the moment the sentence is sent.

// muxPatterns lists every pattern registered on an *http.ServeMux, as registered.
//
// The type has no enumeration API (Go 1.27 keeps its routes in a routing index that
// net/http publishes nothing about), and the inventory this file guards is exactly the one
// only the mux itself knows: routes() registers through wrappers, a helper can add rows, and
// a grep of main.go cannot see through either. So this reads the registration maps through
// reflect: the index maps hold *pattern values whose str field is the pattern as Handle
// received it. If a Go upgrade moves the fields, the walk yields nothing and the caller's
// floor check fails the test loudly rather than vacuously.
func muxPatterns(t *testing.T, mux *http.ServeMux) []string {
	t.Helper()
	// raw makes an unexported reflect.Value readable: same type, real address.
	raw := func(v reflect.Value) reflect.Value {
		return reflect.NewAt(v.Type(), unsafe.Pointer(v.UnsafeAddr())).Elem()
	}
	// patternStr reads pattern.str out of a *pattern index element. The element itself is
	// read-only, so the struct is rebuilt at the address the pointer carries.
	patternStr := func(p reflect.Value) string {
		target := reflect.NewAt(p.Type().Elem(), unsafe.Pointer(p.Pointer())).Elem()
		return raw(target.FieldByName("str")).String()
	}
	index := reflect.ValueOf(mux).Elem().FieldByName("index")
	if !index.IsValid() {
		t.Fatal("net/http.ServeMux has no routing index on this Go: the walk stopped matching the type")
	}
	seen := map[string]bool{}
	if seg := index.FieldByName("segments"); !seg.IsNil() {
		m := raw(seg)
		for _, k := range m.MapKeys() {
			lst := m.MapIndex(k)
			for i := 0; i < lst.Len(); i++ {
				if s := patternStr(lst.Index(i)); s != "" {
					seen[s] = true
				}
			}
		}
	}
	if multi := index.FieldByName("multis"); !multi.IsNil() {
		s := raw(multi)
		for i := 0; i < s.Len(); i++ {
			if str := patternStr(s.Index(i)); str != "" {
				seen[str] = true
			}
		}
	}
	if len(seen) == 0 {
		t.Fatal("the routing index holds no patterns on this Go: the walk stopped matching the type")
	}
	out := make([]string, 0, len(seen))
	for s := range seen {
		out = append(out, s)
	}
	sort.Strings(out)
	return out
}

// eraseDoorRe names the paths an end-of-orb-life door could hide under: the word the old door
// used (wipe), the word the hardware uses (erase), and the word the fleet calls the result
// (blank). A door nobody routes is none of these; /api/lonely is allowed to be the one.
var eraseDoorRe = regexp.MustCompile(`(?i)(wipe|erase|blank)`)

// TestHubHasOneEraseDoor walks the hub's own route table — the same s.routes(mux) call the
// binary makes at startup — and asserts that no path in it reads as an erase door except
// /api/lonely.
//
// This is ruling 1's shape made permanent: /api/wipe died in v1.6.35 and its page door died
// with it (main.go records the grave); v1.9.2 rules that the lonely write stays the hub's
// only erase door for the release. A second door is how an untyped, unconfirmed erase gets
// back onto the bench — an old bookmark, a scripted caller, a merge that resurrects a handler
// nobody re-read. The mux is the only inventory that answers without asking every request in
// turn, so this asks the mux.
func TestHubHasOneEraseDoor(t *testing.T) {
	s := newHub()
	mux := http.NewServeMux()
	s.routes(mux)
	pats := muxPatterns(t, mux)
	// A floor on the walk's own yield, so an internals change in net/http fails this test as
	// "the walk stopped seeing routes" instead of as a green nothing-to-see pass. The hub
	// registers well over fifty doors between main.go, the runtime, the editor and the maps.
	if len(pats) < 50 {
		t.Fatalf("only %d patterns walked — the ServeMux walk stopped matching the type", len(pats))
	}
	haveLonely := false
	var doors []string
	for _, p := range pats {
		path := p // strip a "METHOD " prefix down to the path part
		if i := strings.LastIndex(path, " /"); i >= 0 {
			path = path[i+1:]
		}
		if !strings.HasPrefix(path, "/") {
			continue // a host-only pattern names no path at all
		}
		if path == "/api/lonely" {
			haveLonely = true
			continue
		}
		if eraseDoorRe.MatchString(path) {
			doors = append(doors, p)
		}
	}
	if !haveLonely {
		t.Error("/api/lonely is not on the hub's mux: the one erase door is gone, not merely alone")
	}
	for _, p := range doors {
		t.Errorf("route %q reads as an erase door: v1.9.2 §9 ruling 1 leaves POST /api/lonely the hub's only one "+
			"(a board's end-of-life goes through the lonely write, confirm word and all)", p)
	}
}

// lonelyImageSHA256 is the exact content of the staged lonely image at the time of writing:
// bootloader, partition table, otadata and the lonely app, produced by
// tools/orb-manager/lonely/build.sh against ESP-IDF v5.4 and copied over
// tools/orb-manager/lonely/lonely.bin for the go:embed — staged 2026-10-15 (the last commit
// to touch the file). A rebuild legitimately changes the bytes; the pin says so in the same
// commit that bumps it, never in one that doesn't.
const lonelyImageSHA256 = "59aebd29ac2707fc66499add24722703d8bf84c874eaf4dcf2fdb6c2f7cfce99"

// TestEmbeddedLonelyImageIsTheStagedBuild pins the bytes behind the hub's only erase door.
//
// The embed is silent in both directions: an empty lonely.bin still embeds, and a truncated
// or hand-damaged one compiles and serves exactly as happily, right up to the press that
// erases a board and leaves it in the bootloader. The three checks are the cheap shape of
// "these are the built image": there is something, it starts the way an ESP32-S3 image
// starts (0xE9, the bootloader magic every esptool write also checks), and it is byte-for-byte
// the image that was staged. On a mismatch, rebuild with tools/orb-manager/lonely/build.sh —
// or move the pin in the same commit as the staged file, so the review shows both.
func TestEmbeddedLonelyImageIsTheStagedBuild(t *testing.T) {
	if len(lonelyImage) == 0 {
		t.Fatal("the embedded lonely.bin is empty: /api/lonely would erase a board and flash nothing. " +
			"Rebuild it with tools/orb-manager/lonely/build.sh.")
	}
	if lonelyImage[0] != 0xE9 {
		t.Errorf("the embedded lonely.bin starts 0x%02X: an ESP32-S3 image starts with the bootloader magic 0xE9. "+
			"Rebuild it with tools/orb-manager/lonely/build.sh.", lonelyImage[0])
	}
	sum := sha256.Sum256(lonelyImage)
	got := hex.EncodeToString(sum[:])
	if got != lonelyImageSHA256 {
		t.Errorf("the embedded lonely.bin is %d bytes hashing %s, not the staged build (%s): "+
			"rebuild with tools/orb-manager/lonely/build.sh, or move the pin beside a staged image in the same commit",
			len(lonelyImage), got, lonelyImageSHA256)
	}
}

// TestHubReadsARefusalOverAClosedConnection is the §9 contract row for the firmware's new
// close posture: a 401 refusal arrives over a connection the orb hangs up on the spot, and
// the hub's reader must still read it. The sentence, not the socket, is the answer.
//
// It drives the reader the status surface uses — internal/orbauth's Client, the same one
// behind the signed requests the pages proxy — against a double that behaves exactly as the
// post-§9 orb does: the status line, Cache-Control, Connection: close, and §8's JSON body.
// Before this row the closest test was one where the server kept the connection open, which
// is precisely the answer §9 changes.
func TestHubReadsARefusalOverAClosedConnection(t *testing.T) {
	sentence := "pair with this orb first"
	body, err := json.Marshal(map[string]string{"error": sentence, "code": "unpaired"})
	if err != nil {
		t.Fatal(err)
	}
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/api/v1/status" {
			http.NotFound(w, r)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		w.Header().Set("Cache-Control", "no-store")
		w.Header().Set("Connection", "close")
		w.WriteHeader(http.StatusUnauthorized)
		fmt.Fprint(w, string(body))
	}))
	defer srv.Close()

	c := orbauth.NewClient(srv.URL)
	_, err = c.Status()
	if err == nil {
		t.Fatal("a 401 answer read as success")
	}
	e, ok := err.(*orbauth.Err)
	if !ok {
		t.Fatalf("the reader surfaced %T (%v): §9 says a refusal over a closing connection arrives as a "+
			"refusal, not a transport failure", err, err)
	}
	if e.Status != http.StatusUnauthorized || e.Code != "unpaired" || e.Say != sentence {
		t.Errorf("the refusal read as %d %s %q, the orb said 401 unpaired %q",
			e.Status, e.Code, e.Say, sentence)
	}
}
