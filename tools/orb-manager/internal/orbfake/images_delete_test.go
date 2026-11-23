package orbfake

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

// TestImagesDeleteMatchesTheDevice pins the double's /api/v1/images/delete (§71.6) to
// h_images_delete: the same four refusal sentences, scraped from orb_net.c (each now followed
// by its words code, words-all), and the same effect on the card — the tree of an app that is
// not installed goes, and only that tree.
func TestImagesDeleteMatchesTheDevice(t *testing.T) {
	net := glueC.ReplaceAllString(firmwareSrc(t, "net", "orb_net.c"), "")
	for _, s := range []string{"id is missing", "bad id", "the app is installed: uninstall it first",
		"no photos for that app"} {
		if !strings.Contains(net, `{\"error\":\"`+s+`\",\"code\":\"`) {
			t.Errorf("orb_net.c no longer answers %q: the double's wording has nothing to match", s)
		}
	}

	o := New()
	srv := httptest.NewServer(o)
	defer srv.Close()
	for _, d := range []string{"images", "images/zz_app", "images/zz_app/Beach", "images/keep_app"} {
		if code, body := appDo(t, srv, http.MethodPost, "/api/v1/sd/mkdir?path="+d, nil); code != 200 {
			t.Fatalf("mkdir %s: %d %s", d, code, body)
		}
	}
	for _, p := range []string{"images/zz_app/a.jpg", "images/zz_app/Beach/b.jpg", "images/keep_app/k.jpg"} {
		if code, body := appDo(t, srv, http.MethodPost, "/api/v1/sd/write?path="+p, []byte("x")); code != 200 {
			t.Fatalf("seed %s: %d %s", p, code, body)
		}
	}
	if code, body := appDo(t, srv, http.MethodPost, "/api/v1/images/delete", nil); code != 400 ||
		!strings.Contains(body, "id is missing") {
		t.Errorf("no id = %d %s, want 400 id is missing", code, body)
	}
	if code, body := appDo(t, srv, http.MethodPost, "/api/v1/images/delete?id=..%2Fkeep_app", nil); code != 400 ||
		!strings.Contains(body, "bad id") {
		t.Errorf("a traversal id = %d %s, want 400 bad id", code, body)
	}
	if code, body := appDo(t, srv, http.MethodPost, "/api/v1/images/delete?id=zz_app", nil); code != 200 ||
		!strings.Contains(body, `"state":"deleted"`) || !strings.Contains(body, `"slug":"zz_app"`) {
		t.Errorf("an uninstalled app's tree = %d %s, want 200 deleted", code, body)
	}
	_, ls := appDo(t, srv, http.MethodGet, "/api/v1/sd/ls?path=images", nil)
	if strings.Contains(ls, "zz_app") || !strings.Contains(ls, "keep_app") {
		t.Errorf("after the delete the card lists %s: zz_app must be gone and keep_app untouched", ls)
	}
	if code, body := appDo(t, srv, http.MethodPost, "/api/v1/images/delete?id=zz_app", nil); code != 404 ||
		!strings.Contains(body, "no photos for that app") {
		t.Errorf("a second delete = %d %s, want 404", code, body)
	}
}
