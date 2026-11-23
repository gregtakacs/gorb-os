package main

import (
	"context"
	"io"
	"io/fs"
	"net/http"
	"net/http/httptest"
	"os"
	"path"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbfake"
	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbnet"
)

// Bench integration-9b F29: after the setup erase, the Pair seed stored Skeleton (200),
// uploaded clock.orbapp (200), and then the install answered 403 "not signed by a key this
// orb trusts". The run now asks whether the clock will install before anything goes on, and
// a refusal it could not foresee takes the uploaded copy back off the card.

// seedOrb is a board whose card the setup erase just emptied, wearing an installed clock older
// than the library's, with dev_mode as given ("" = an orb before K1, which sends none). It
// records every call.
func seedOrb(t *testing.T, devMode string) (*httptest.Server, func() []string) {
	t.Helper()
	var mu sync.Mutex
	var calls []string
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		mu.Lock()
		calls = append(calls, r.Method+" "+r.URL.Path)
		mu.Unlock()
		w.Header().Set("Content-Type", "application/json")
		switch {
		case r.URL.Path == "/api/v1/status":
			dm := ""
			if devMode != "" {
				dm = `,"dev_mode":` + devMode
			}
			w.Write([]byte(`{"state":"connected","ip":"127.0.0.1","fw":"v1.9.0+aaaaaaa"` + dm + `}`))
		case r.URL.Path == "/api/v1/sd" && r.Method == http.MethodGet:
			w.Write([]byte(`{"mounted":true,"card_count":0,"themes":[]}`))
		case r.URL.Path == "/api/v1/apps" && r.Method == http.MethodGet:
			w.Write([]byte(`{"mounted":true,"live_install":true,"apps":[],` +
				`"installed":[{"slug":"clock","version":"v1.0.0+0000001","built":true}]}`))
		case r.URL.Path == "/api/v1/sd/theme", r.URL.Path == "/api/v1/sd/app":
			io.Copy(io.Discard, r.Body)
			w.Write([]byte(`{"state":"stored","id":"clock-skeleton-000000000000","reboot":"none"}`))
		case r.URL.Path == "/api/v1/apps/install":
			w.WriteHeader(http.StatusForbidden)
			w.Write([]byte(`{"error":"signature","stem":"clock","verdict":"unsigned","detail":"this app is not signed by a key this orb trusts; turn on developer mode in Settings to install it"}`))
		default:
			w.Write([]byte(`{}`))
		}
	}))
	t.Cleanup(srv.Close)
	return srv, func() []string { mu.Lock(); defer mu.Unlock(); return append([]string(nil), calls...) }
}

func seedHub(t *testing.T, srv *httptest.Server) *Server {
	t.Helper()
	dir := t.TempDir()
	for _, src := range []string{path.Join(libAppsSubdir, "clock.orbapp"), path.Join(libThemesSubdir, "skeleton.orbtheme")} {
		b, err := fs.ReadFile(shippedLib, src)
		if err != nil {
			t.Skipf("no shipped %s: %v", src, err)
		}
		if err := os.WriteFile(filepath.Join(dir, filepath.Base(src)), b, 0o644); err != nil {
			t.Fatal(err)
		}
	}
	s := newHub()
	s.lib = &Library{AppsDir: dir, ThemesDir: dir}
	for _, cl := range []*orbnet.Client{s.device, s.ota, s.orb} {
		cl.DevicePort = portOf(srv.URL)
	}
	return s
}

func TestSeedRefusesAnUnsignedClockBeforeTheTheme(t *testing.T) {
	b, err := fs.ReadFile(shippedLib, path.Join(libAppsSubdir, "clock.orbapp"))
	if err != nil || orbnet.AppSignature(b) != orbnet.AppSigUnsigned {
		t.Skip("the shipped clock is signed here; the case needs an unsigned library copy")
	}
	srv, calls := seedOrb(t, "false")
	s := seedHub(t, srv)
	var steps []installStep
	err = s.installRun(context.Background(), "127.0.0.1", "clock", false, false,
		func(st installStep) { steps = append(steps, st) })
	if err == nil || !strings.Contains(err.Error(), "not signed") || !strings.Contains(err.Error(), "developer mode") ||
		!strings.Contains(err.Error(), "nothing was sent") {
		t.Fatalf("an unsigned clock onto an orb with developer mode off: %v; want the refusal in words, before anything", err)
	}
	for _, c := range calls() {
		if c == "POST /api/v1/sd/theme" || c == "POST /api/v1/sd/app" || c == "POST /api/v1/apps/install" {
			t.Errorf("the refused run still sent %s: the seed half-applies again (%v)", c, calls())
		}
	}
}

func TestSeedSendsAnUnsignedClockWhereTheOrbTakesIt(t *testing.T) {
	op, oh := installPoll, installHard
	tp, tb := themeStorePoll, themeStoreBudget
	installPoll, installHard, themeStorePoll, themeStoreBudget = 10*time.Millisecond, time.Second, 10*time.Millisecond, time.Second
	defer func() { installPoll, installHard, themeStorePoll, themeStoreBudget = op, oh, tp, tb }()
	for _, dm := range []string{"true", ""} { // developer mode on, and an orb before K1
		srv, calls := seedOrb(t, dm)
		s := seedHub(t, srv)
		_ = s.installRun(context.Background(), "127.0.0.1", "clock", false, false, func(installStep) {})
		sent := false
		for _, c := range calls() {
			sent = sent || c == "POST /api/v1/sd/app"
		}
		if !sent {
			t.Errorf("dev_mode %q: the preflight refused an install the orb would take: %v", dm, calls())
		}
	}
}

// A refusal the hub cannot foresee — a trailer from a key the orb does not trust — still comes
// from the orb; the copy this press uploaded is taken back off the card, and the run says so.
func TestARefusedInstallTakesItsUploadBackOffTheCard(t *testing.T) {
	blob, err := os.ReadFile(filepath.Join("..", "..", "tests", "fixtures", "k1", "app-untrusted.orbapp"))
	if err != nil {
		t.Fatal(err)
	}
	if orbnet.AppSignature(blob) != orbnet.AppSigTrailer {
		t.Fatal("app-untrusted.orbapp carries no trailer: the fixture moved")
	}
	o := orbfake.New()
	o.SetRefuseSignature("untrusted")
	s, ip := k1AppHub(t, o)
	var notes []string
	err = s.installOneApp(context.Background(), ip, "plain", blob, false, false,
		func(st installStep) { notes = append(notes, st.Action+" "+st.Note) })
	if err == nil || !strings.Contains(err.Error(), "not signed by a key this orb trusts") {
		t.Fatalf("the untrusted install -> %v, want the orb's sentence", err)
	}
	removed := false
	for _, c := range o.Calls() {
		removed = removed || strings.HasPrefix(c, "POST /api/v1/sd/rm")
	}
	if !removed {
		t.Errorf("the refused copy stayed on the card: %v", o.Calls())
	}
	list, lerr := s.device.AppsList(ip)
	if lerr != nil {
		t.Fatal(lerr)
	}
	for _, row := range list.Apps {
		if row.Stem == "plain" {
			t.Errorf("the card still lists the refused plain.orbapp: %+v", row)
		}
	}
	if !strings.Contains(strings.Join(notes, "\n"), "took the refused copy of plain back off the card") {
		t.Errorf("the run did not say it took the copy back: %v", notes)
	}

	// A copy that was already on the card before the press is not this press's to erase.
	o2 := orbfake.New().WithCardApps(orbfake.CardApp{Stem: "clock", Slug: "clock", Title: "Clock"})
	o2.SetRefuseSignature("unsigned")
	s2, ip2 := k1AppHub(t, o2)
	_ = s2.installOneApp(context.Background(), ip2, "clock", nil, false, false, func(installStep) {})
	for _, c := range o2.Calls() {
		if strings.HasPrefix(c, "POST /api/v1/sd/rm") {
			t.Errorf("a refusal of a card copy this press did not send erased it: %v", o2.Calls())
		}
	}
}
