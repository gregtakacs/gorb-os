package orbauth

import (
	"encoding/hex"
	"encoding/json"
	"net/http"
	"os"
	"strconv"
	"strings"
	"testing"
)

// The page sessions (docs/specs/page-auth-design.md §3, §5), on the Go side of the shared cases.

const pageCasesPath = "../../../../tests/fixtures/page-auth-cases.json"

type pageCases struct {
	IdleMs  int64 `json:"idle_ms"`
	MaxMs   int64 `json:"max_ms"`
	Rows    int   `json:"rows"`
	Callers []struct {
		Name, ID, Kind string
	} `json:"callers"`
	Cases []struct {
		Name  string `json:"name"`
		Opens []struct {
			Caller  string `json:"caller"`
			Slug    string `json:"slug"`
			Peer    string `json:"peer"`
			AtMs    int64  `json:"at_ms"`
			Tok     string `json:"tok"`
			WantTok string `json:"want_tok"`
		} `json:"opens"`
		Remove  []string `json:"remove"`
		ClockMs int64    `json:"clock_ms"`
		Request struct {
			Method  string  `json:"method"`
			Target  string  `json:"target"`
			PageTok *string `json:"page_tok"`
			Peer    string  `json:"peer"`
			PeerOK  *bool   `json:"peer_ok"`
			Host    string  `json:"host"`
		} `json:"request"`
		Want struct {
			Status int    `json:"status"`
			Code   string `json:"code"`
			Page   int    `json:"page"`
		} `json:"want"`
		Rows *int `json:"rows"`
	} `json:"cases"`
}

// pageVerifier is a gate whose millisecond clock is *ms and whose page tokens come from *toks in
// order, so a test names every token the orb hands out.
func pageVerifier(t *testing.T) (*Verifier, *int64, *[][]byte) {
	t.Helper()
	v, _ := newTestVerifier(t, 1763450000)
	ms := int64(1_000_000)
	v.S.SetKnobClock(func() int64 { return ms })
	toks := &[][]byte{}
	v.S.SetPageRand(func(b []byte) error {
		if len(*toks) == 0 {
			t.Fatal("the orb drew a page token the test did not expect")
		}
		copy(b, (*toks)[0])
		*toks = (*toks)[1:]
		return nil
	})
	v.Pages = func(string) int { return 1 }
	return v, &ms, toks
}

// addCaller lays a record down with a known id, the way the C suite's setc does.
func addCaller(t *testing.T, v *Verifier, id, kind, ctype string, scopes uint8) *Caller {
	t.Helper()
	v.S.mu.Lock()
	c, e := v.S.add(kind, ctype, scopes, kind, make([]byte, 32))
	v.S.mu.Unlock()
	if e != nil {
		t.Fatal(e)
	}
	c.ID = id
	return c
}

func pageReq(method, target string, tok *string, peer string, peerOK bool) *Request {
	h := http.Header{}
	if tok != nil {
		h[PageHeader] = []string{*tok}
	}
	r := &Request{Method: method, Target: target, Host: testHost + ":" + strconv.Itoa(testPort),
		Headers: h, PeerOK: peerOK}
	if peer != "" {
		r.Peer = PeerIP(peer)
	}
	return r
}

func ptr(s string) *string { return &s }

func TestPageCases(t *testing.T) {
	raw, err := os.ReadFile(pageCasesPath)
	if err != nil {
		t.Fatal(err)
	}
	var fx pageCases
	if err := json.Unmarshal(raw, &fx); err != nil {
		t.Fatal(err)
	}
	if fx.IdleMs != PageIdleMs || fx.MaxMs != PageMaxMs || fx.Rows != PageSessions {
		t.Fatalf("the fixture's limits %d/%d/%d are not the gate's", fx.IdleMs, fx.MaxMs, fx.Rows)
	}
	if len(fx.Cases) < 40 {
		t.Fatalf("the fixture has %d cases", len(fx.Cases))
	}
	for _, cs := range fx.Cases {
		v, ms, toks := pageVerifier(t)
		who := map[string]*Caller{}
		for _, c := range fx.Callers {
			who[c.Name] = addCaller(t, v, c.ID, c.Kind, "", PersonScopes(c.Kind))
		}
		for _, op := range cs.Opens {
			*ms = op.AtMs
			want := op.Tok
			if op.Tok != "" {
				b, _ := hex.DecodeString(op.Tok)
				*toks = append(*toks, b)
			} else {
				want = op.WantTok
			}
			u, e := v.S.PageOpen(who[op.Caller], op.Slug, PeerIP(op.Peer), true)
			if e != nil || u != "/apps/"+op.Slug+"/"+want+"/" {
				t.Errorf("%s: the open answered %q, %v", cs.Name, u, e)
			}
		}
		for _, name := range cs.Remove { // a removal that skips the wipe hook
			v.S.mu.Lock()
			for i, c := range v.S.callers {
				if c == who[name] {
					v.S.callers = append(v.S.callers[:i], v.S.callers[i+1:]...)
					break
				}
			}
			v.S.mu.Unlock()
		}
		*ms = cs.ClockMs
		q := cs.Request
		ok := q.PeerOK == nil || *q.PeerOK
		r := pageReq(q.Method, q.Target, q.PageTok, q.Peer, ok)
		if q.Host != "" {
			r.Host = q.Host
		}
		d := v.Gate(r)
		st, code := 0, ""
		if d.Err != nil {
			st, code = d.Err.Status, d.Err.Code
		}
		if st != cs.Want.Status || code != cs.Want.Code || d.Page != cs.Want.Page {
			t.Errorf("%s: %d %q page %d, the fixture says %d %q page %d", cs.Name, st, code,
				d.Page, cs.Want.Status, cs.Want.Code, cs.Want.Page)
		}
		if cs.Rows != nil && v.S.PageCount() != *cs.Rows {
			t.Errorf("%s: %d rows, want %d", cs.Name, v.S.PageCount(), *cs.Rows)
		}
	}
}

// TestPageOpenRoute is §3.1 through Gate and Respond: cases 4, 5, 15, 16, 17, 18, 24.
func TestPageOpenRoute(t *testing.T) {
	v, _, toks := pageVerifier(t)
	phone := pairCaller(t, v, "phone", "phone", nil)
	bearer := pairKey(t, v, phone, "control")
	nonce := freshNonce(t)
	kid, _, _, _, e := v.S.Keys(phone, nonce, "kiosk", "signed", ScopeNames)
	if e != nil {
		t.Fatal(e)
	}
	key := v.S.Caller(kid)
	tok := strings.Repeat("c3", 16)
	b, _ := hex.DecodeString(tok)
	*toks = append(*toks, b)

	open := func(c *Caller, body string, peerOK bool) *Request {
		r := signed(v, c, http.MethodPost, PageOpenPath, []byte(body))
		r.Peer, r.PeerOK = PeerIP("192.168.1.20"), peerOK
		return r
	}
	if ClassOf(PageOpenPath, "POST") != ClassPageOpen || ClassOf(PageOpenPath, "GET") != ClassNever {
		t.Fatal("the open route's class")
	}
	a := respond(t, v, open(phone, `{"slug":"gallery"}`, true))
	if a.Status != 200 || string(a.Body) != `{"url":"/apps/gallery/`+tok+`/","idle_s":1800,"max_s":43200}` {
		t.Fatalf("5: the phone's open: %d %s", a.Status, a.Body)
	}
	// 14: again is the same row, and draws nothing (the rng queue is empty now).
	if a := respond(t, v, open(phone, `{"slug":"gallery"}`, true)); a.Status != 200 ||
		!strings.Contains(string(a.Body), tok) || v.S.PageCount() != 1 {
		t.Errorf("14: a re-open: %d %s, %d rows", a.Status, a.Body, v.S.PageCount())
	}
	// 5: the page and its route from the same address.
	if d := v.Gate(pageReq("GET", "/apps/gallery/"+tok+"/orb-page.js", nil, "192.168.1.20", true)); d.Err != nil || d.Page != 0 {
		t.Errorf("5: the page's file: %+v", d)
	}
	if d := v.Gate(pageReq("POST", "/api/v1/apps/gallery/list", ptr(tok), "192.168.1.20", true)); d.Err != nil || d.Page != 0 {
		t.Errorf("5: the page's route: %+v", d)
	}
	// An OS pass names no page row.
	if d := v.Gate(signed(v, phone, "GET", "/api/v1/apps", nil)); d.Err != nil || d.Page != -1 {
		t.Errorf("an OS pass: %+v", d)
	}
	for _, c := range []struct {
		name string
		r    *Request
		st   int
		code string
	}{
		{"4 unsigned", func() *Request {
			r := pageReq("POST", PageOpenPath, nil, "192.168.1.20", true)
			r.Body, r.ContentLen, r.ContentType = []byte(`{"slug":"gallery"}`), 18, "application/json"
			return r
		}(), 401, "unpaired"},
		{"17 a signed key", open(key, `{"slug":"gallery"}`, true), 403, "forbidden"},
		{"15 bad slug", open(phone, `{"slug":"Gallery"}`, true), 400, "bad_request"},
		{"15 long slug", open(phone, `{"slug":"`+strings.Repeat("a", 24)+`"}`, true), 400, "bad_request"},
		{"15 missing slug", open(phone, `{}`, true), 400, "bad_request"},
		{"15 extra key", open(phone, `{"slug":"gallery","x":1}`, true), 400, "bad_request"},
		{"15 not a string", open(phone, `{"slug":5}`, true), 400, "bad_request"},
		{"15 600 B", open(phone, `{"slug":"gallery","p":"`+strings.Repeat("p", 600)+`"}`, true), 413, "too_large"},
		{"24 peer unreadable", open(phone, `{"slug":"notes"}`, false), 503, "no_address"},
		{"18 a rebinding name", func() *Request {
			r := open(phone, `{"slug":"gallery"}`, true)
			r.Host = "evil.example"
			return r
		}(), 421, "wrong_host"},
	} {
		a := respond(t, v, c.r)
		var j struct{ Code string }
		_ = json.Unmarshal(a.Body, &j)
		if a.Status != c.st || j.Code != c.code {
			t.Errorf("%s: %d %s, want %d %s", c.name, a.Status, a.Body, c.st, c.code)
		}
	}
	// 15: non-JSON is 415.
	r := open(phone, `{"slug":"gallery"}`, true)
	r.ContentType = "text/plain"
	if a := respond(t, v, r); a.Status != 415 {
		t.Errorf("15: non-JSON: %d %s", a.Status, a.Body)
	}
	// 17: a bearer key is refused at step 5.
	br := &Request{Method: "POST", Target: PageOpenPath, Host: testHost + ":" + strconv.Itoa(testPort),
		Headers: http.Header{"Authorization": {BearerHeader(bearer.ID, bearer.Secret)}}, Peer: PeerIP("192.168.1.20"), PeerOK: true}
	if d := v.Gate(br); d.Err == nil || d.Err.Code != "forbidden" {
		t.Errorf("17: a bearer key: %+v", d.Err)
	}
	// 16: no page, a busy card, and a hub that does not say.
	for _, c := range []struct {
		has  func(string) int
		st   int
		code string
	}{{func(string) int { return 0 }, 404, "no_page"}, {func(string) int { return -1 }, 503, "sd_busy"}, {nil, 404, "no_page"}} {
		v.Pages = c.has
		a := respond(t, v, open(phone, `{"slug":"gallery"}`, true))
		if a.Status != c.st || !strings.Contains(string(a.Body), c.code) {
			t.Errorf("16: %d %s, want %d %s", a.Status, a.Body, c.st, c.code)
		}
		if c.st == 503 && a.Header["Retry-After"] != "5" {
			t.Errorf("16: sd_busy without Retry-After: %v", a.Header)
		}
	}
	if v.S.PageCount() != 1 {
		t.Errorf("a refused open left a row: %d", v.S.PageCount())
	}
}

// TestPageLifecycle is §3.2's table on the Go side: the removal paths wipe, a reset wipes, the LRU
// is by use, idle and max bite.
func TestPageLifecycle(t *testing.T) {
	v, ms, toks := pageVerifier(t)
	phone := addCaller(t, v, "0a0b0c0d0e0f1011", "phone", "", PersonScopes("phone"))
	desk := addCaller(t, v, "1112131415161718", "manager", "", PersonScopes("manager"))
	tk := func(i int) string { return strings.Repeat(strconv.FormatInt(int64(0xa0+i), 16), 16) }
	open := func(c *Caller, slug, ip string, i int) {
		b, _ := hex.DecodeString(tk(i))
		*toks = append(*toks, b)
		if _, e := v.S.PageOpen(c, slug, PeerIP(ip), true); e != nil {
			t.Fatal(e)
		}
	}
	gate := func(slug string, i int, ip string) Verdict {
		return v.Gate(pageReq("GET", "/api/v1/apps/"+slug+"/x", ptr(tk(i)), ip, true))
	}
	// 13: sixteen rows, row 0 used again, the 17th takes row 1 (least recently used).
	for i := 0; i < 16; i++ {
		*ms = 1_000_000 + int64(i)
		c, ip := phone, "192.168.1.20"
		if i%2 == 0 {
			c, ip = desk, "192.168.1.30"
		}
		open(c, "s"+strconv.Itoa(i/2), ip, i)
	}
	*ms += 100
	if d := gate("s0", 0, "192.168.1.30"); d.Page != 0 {
		t.Fatalf("row 0: %+v", d)
	}
	*ms++
	open(phone, "s9", "192.168.1.20", 16)
	if v.S.PageCount() != 16 || gate("s0", 0, "192.168.1.30").Page != 0 || gate("s0", 1, "192.168.1.20").Err == nil ||
		gate("s9", 16, "192.168.1.20").Page != 1 {
		t.Errorf("13: the eviction was not least-recently-used")
	}
	// 9: Remove wipes the phone's rows at once; the desk's stay.
	if e := v.S.Remove(phone.ID); e != nil {
		t.Fatal(e)
	}
	n := 0
	for _, p := range v.S.pages {
		if p.used {
			n++
			if p.caller == phone.ID {
				t.Errorf("9: a removed phone's row survived Remove")
			}
		}
	}
	if n != 8 || gate("s0", 0, "192.168.1.30").Page != 0 {
		t.Errorf("9: Remove took %d rows / the desk's tab", 16-n)
	}
	// 12: idle, then max.
	*ms += PageIdleMs
	if gate("s0", 0, "192.168.1.30").Page != 0 {
		t.Errorf("12: idle exactly IDLE")
	}
	*ms += PageIdleMs + 1
	if d := gate("s0", 0, "192.168.1.30"); d.Err == nil || d.Err.Code != "page_closed" {
		t.Errorf("12: idle past IDLE: %+v", d)
	}
	// 10: the factory reset empties the table.
	v.S.FactoryReset()
	if v.S.pages != ([PageSessions]pageSess{}) {
		t.Errorf("10: a row survived the factory reset")
	}
}

func TestPageTargetAndPeer(t *testing.T) {
	tok := strings.Repeat("ab", 16)
	for _, c := range []struct {
		target, slug, tok string
		kind              int
	}{
		{"/apps/gallery/", "gallery", "", 1}, {"/apps/gallery/" + tok + "/x.js", "gallery", tok, 1},
		{"/apps/gallery/" + tok + "?q", "gallery", tok, 1}, {"/apps/gallery/" + strings.ToUpper(tok) + "/", "gallery", "", 1},
		{"/apps/gallery/?" + tok + "/", "gallery", "", 1}, {"/apps/Gallery/", "", "", 0}, {"/apps/", "", "", 0},
		{"/api/v1/apps/gallery/list", "gallery", "", 2}, {"/api/v1/apps/install", "", "", 0},
		{"/api/v1/apps/gallery?/x", "", "", 0}, {"/x", "", "", 0},
	} {
		k, s, tk := PageTarget(c.target)
		if k != c.kind || s != c.slug || tk != c.tok {
			t.Errorf("PageTarget(%q) = %d %q %q", c.target, k, s, tk)
		}
	}
	if p, ok := PeerOf("192.168.1.20:5555"); !ok || p != PeerIP("::ffff:192.168.1.20") {
		t.Errorf("PeerOf v4: %x %v", p, ok)
	}
	if p, ok := PeerOf("[::ffff:192.168.1.20]:80"); !ok || p != PeerIP("192.168.1.20") {
		t.Errorf("PeerOf v4-mapped: %x %v", p, ok)
	}
	if _, ok := PeerOf("pipe"); ok {
		t.Errorf("PeerOf took a non-address")
	}
}
