package orbfake

import (
	"archive/zip"
	"bytes"
	"net/http"
	"strings"
	"testing"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbauth"
)

// pageRegion is an editor region whose zip holds page/index.html (or not), the one fact the open
// route's orb_page_has reads.
func pageRegion(t *testing.T, withPage bool) []byte {
	t.Helper()
	var b bytes.Buffer
	z := zip.NewWriter(&b)
	name := "editor.json"
	if withPage {
		name = "page/index.html"
	}
	w, err := z.Create(name)
	if err != nil {
		t.Fatal(err)
	}
	_, _ = w.Write([]byte("<p>x</p>"))
	if err := z.Close(); err != nil {
		t.Fatal(err)
	}
	return b.Bytes()
}

// TestPageOpenIsTheVerifiers is page-auth-design §6's orbfake line: POST /api/v1/pages/open is
// answered by the same Verifier the firmware's tests mirror, over the wire, and an app route is
// gated by the session it hands out (cases 2, 4, 5, 16).
func TestPageOpenIsTheVerifiers(t *testing.T) {
	f, srv := enforced(t)
	f.WithCardApps(CardApp{Stem: "gallery", Installed: true, Editor: pageRegion(t, true)},
		CardApp{Stem: "notes", Installed: true, Editor: pageRegion(t, false)})
	id, sec := pair(t, srv, f, "Phone", "phone")

	p := dial(t, srv, http.MethodPost, orbauth.PageOpenPath, []byte(`{"slug":"gallery"}`), nil)
	p.refusal(t, 401, "unpaired", "pair with this orb first")

	p = signedBy(t, srv, id, sec, http.MethodPost, orbauth.PageOpenPath, []byte(`{"slug":"gallery"}`))
	if p.status != 200 {
		t.Fatalf("the phone's open: %d %s", p.status, p.body)
	}
	u, _ := fieldOf(p.body, "url").(string)
	parts := strings.Split(u, "/")
	if len(parts) != 5 || parts[1] != "apps" || parts[2] != "gallery" || len(parts[3]) != 32 ||
		fieldOf(p.body, "idle_s") != float64(1800) || fieldOf(p.body, "max_s") != float64(43200) {
		t.Fatalf("the open's answer: %s", p.body)
	}
	again := signedBy(t, srv, id, sec, http.MethodPost, orbauth.PageOpenPath, []byte(`{"slug":"gallery"}`))
	if fieldOf(again.body, "url") != u {
		t.Errorf("a re-open from the same address is a new session: %s", again.body)
	}

	p = signedBy(t, srv, id, sec, http.MethodPost, orbauth.PageOpenPath, []byte(`{"slug":"notes"}`))
	p.refusal(t, 404, "no_page", "this app has no page on this orb")
	p = signedBy(t, srv, id, sec, http.MethodPost, orbauth.PageOpenPath, []byte(`{"slug":"absent"}`))
	p.refusal(t, 404, "no_page", "this app has no page on this orb")
	f.mu.Lock()
	f.JobBusy = true
	f.mu.Unlock()
	p = signedBy(t, srv, id, sec, http.MethodPost, orbauth.PageOpenPath, []byte(`{"slug":"gallery"}`))
	p.refusal(t, 503, "sd_busy", "the card is busy: try again in a moment")
	if p.hdr.Get("Retry-After") != "5" {
		t.Errorf("sd_busy without Retry-After: 5: %v", p.hdr)
	}
	f.mu.Lock()
	f.JobBusy = false
	f.mu.Unlock()

	// An app route: no token and a stranger's token are page_closed; the session's own passes the
	// gate (the double serves no page routes of its own, so what follows the gate is its 404).
	p = dial(t, srv, http.MethodPost, "/api/v1/apps/gallery/delete-all", nil, nil)
	p.refusal(t, 403, "page_closed",
		"this page has closed: open the page from the orb's settings or from Orb Manager")
	p = dial(t, srv, http.MethodPost, "/api/v1/apps/gallery/delete-all", nil,
		map[string]string{"X-Orb-Page": strings.Repeat("0", 32)})
	p.refusal(t, 403, "page_closed",
		"this page has closed: open the page from the orb's settings or from Orb Manager")
	p = dial(t, srv, http.MethodGet, "/api/v1/apps/gallery/list", nil,
		map[string]string{"X-Orb-Page": parts[3]})
	if p.code == "page_closed" || p.status == 403 {
		t.Errorf("the session's own token was refused: %d %s", p.status, p.body)
	}
	// Removing the phone closes its page at the next request.
	if r := signedBy(t, srv, id, sec, http.MethodPost, "/api/v1/paired/remove", []byte(`{"id":"`+id+`"}`)); r.status != 200 {
		t.Fatalf("remove: %d %s", r.status, r.body)
	}
	p = dial(t, srv, http.MethodGet, "/api/v1/apps/gallery/list", nil,
		map[string]string{"X-Orb-Page": parts[3]})
	p.refusal(t, 403, "page_closed",
		"this page has closed: open the page from the orb's settings or from Orb Manager")
}
