package orbnet

import (
	"io"
	"net/http"
	"net/http/httptest"
	"sync/atomic"
	"testing"
	"time"
)

// i8 bench F24: a theme upload under a question card is refused by the hub from the orb's
// plain status, before a byte is sent, and the refusal reads like the orb's own F18 409.
func TestThemeUploadUnderQuestionSendsNothing(t *testing.T) {
	for _, question := range []bool{true, false} {
		var posts atomic.Int32
		srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			switch {
			case r.URL.Path == "/api/v1/status":
				q := "false"
				if question {
					q = "true"
				}
				w.Header().Set("Content-Type", "application/json")
				_, _ = w.Write([]byte(`{"state":"connected","ip":"127.0.0.1","mac":"02cafe00fa4e",` +
					`"rssi":-50,"fw":"v1.8.4+844af9f","idf":"v5.5.6","auth":1,"question":` + q + `}`))
			case r.Method == http.MethodPost && r.URL.Path == "/api/v1/sd/theme":
				posts.Add(1)
				_, _ = io.Copy(io.Discard, r.Body)
				w.Header().Set("Content-Type", "application/json")
				_, _ = w.Write([]byte(`{"state":"stored"}`))
			default:
				http.NotFound(w, r)
			}
		}))
		c := NewClient(2 * time.Second)
		body := fixture(t, "format3-pair.orbtheme")
		_, err := c.ThemeUploadProgress(fakeIP(srv), body, true, nil)
		srv.Close()
		if question {
			de, ok := err.(*DeviceError)
			if !ok {
				t.Fatalf("question up: want a *DeviceError, got %v", err)
			}
			if d, ok := de.GlassBusy(); !ok || d != GlassBusySentence {
				t.Fatalf("question up: GlassBusy = %q, %v; want the orb's sentence", d, ok)
			}
			if n := posts.Load(); n != 0 {
				t.Fatalf("question up: the hub sent %d theme upload(s); want none", n)
			}
		} else {
			if err != nil {
				t.Fatalf("no question: upload failed: %v", err)
			}
			if n := posts.Load(); n != 1 {
				t.Fatalf("no question: %d uploads; want 1", n)
			}
		}
	}
}

// A status the hub can't read is no answer: the upload goes ahead and the door decides.
func TestGlassBusyBeforeUnreadableStatusLetsTheDoorDecide(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		http.Error(w, "boom", http.StatusInternalServerError)
	}))
	defer srv.Close()
	if err := NewClient(2*time.Second).GlassBusyBefore(fakeIP(srv), "/api/v1/sd/theme"); err != nil {
		t.Fatalf("unreadable status: want nil, got %v", err)
	}
}
