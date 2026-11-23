package main

import (
	"net/http"
	"net/http/httptest"
	"regexp"
	"strings"
	"testing"
)

// Bench integration-9b note: a tab left open across a hub restart kept hitting "missing or wrong
// X-Orb-Token" (11:27-11:34, 12:15-12:20) until somebody reloaded it. hubFetch now recognises
// the hub's refusal, reads this launch's token out of this launch's page, and sends the request
// again once; a hub it cannot ask gets a line on the page saying to reload.

// The contract between the page's two halves and the hub: the refusal hubFetch recognises is
// the sentence requireControl writes, and the token it reads back is where handleIndex puts it,
// in the shape the page's regex takes it out of.
func TestAStaleTabFindsThisLaunchsToken(t *testing.T) {
	app := readWebFile(t, "app.js")
	s := newHub()

	// 1. the refusal: an old launch's token on a control route
	h := s.requireControl(func(w http.ResponseWriter, r *http.Request) { w.WriteHeader(http.StatusOK) })
	req := httptest.NewRequest(http.MethodPost, "/api/orb/update", nil)
	req.Header.Set(tokenHeader, "an-earlier-launch")
	rec := httptest.NewRecorder()
	h.ServeHTTP(rec, req)
	if rec.Code != http.StatusForbidden {
		t.Fatalf("an old launch's token answered %d", rec.Code)
	}
	m := regexp.MustCompile(`function hubTokenRefused\(text\) \{\n  return /([^/]+)/\.test`).FindStringSubmatch(app)
	if m == nil {
		t.Fatal("hubTokenRefused's pattern is gone from app.js")
	}
	if !regexp.MustCompile(m[1]).MatchString(rec.Body.String()) {
		t.Errorf("the hub's refusal %q no longer matches the page's /%s/: a stale tab never recovers", rec.Body.String(), m[1])
	}

	// 2. the token, out of this launch's page, with the page's own regex
	rec = httptest.NewRecorder()
	s.handleIndex(rec, httptest.NewRequest(http.MethodGet, "/", nil))
	re := regexp.MustCompile(`/window\\\.__ORB_TOKEN__ = "\(\[\^"\]\+\)"/`)
	if !re.MatchString(app) {
		t.Fatal("hubTokenRenew's token pattern changed: update this test with it")
	}
	got := regexp.MustCompile(`window\.__ORB_TOKEN__ = "([^"]+)"`).FindStringSubmatch(rec.Body.String())
	if got == nil || got[1] != s.token {
		t.Fatalf("this launch's page carries %v, want the launch token in the shape the page reads", got)
	}

	// 3. hubFetch: refused -> renew -> the same request once more; else the reload line
	fn := webFn(t, app, "async function hubFetch(url, opts = {})")
	for _, want := range []string{"r.status !== 403", "hubTokenRefused(why)", "await hubTokenRenew()) return send();", "hubTokenStale();"} {
		if !strings.Contains(fn, want) {
			t.Errorf("hubFetch lacks %q", want)
		}
	}
	if strings.Count(fn, "send()") != 2 {
		t.Error("hubFetch must send at most twice: once, and once more with the renewed token")
	}
	if !strings.Contains(app, "reload the page") {
		t.Error("a tab that cannot renew its token does not say to reload")
	}
}
