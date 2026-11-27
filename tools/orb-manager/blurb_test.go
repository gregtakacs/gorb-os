package main

import (
	"strings"
	"testing"
)

// v1.9.5 (owner request A7): app.json's blurb rides the editor region's stamp (orb-app.js, which
// apps/sdk/orbsdk.py writes), and extract-editors reports it as the row's `blurb` for the site.
// The stamp is a developer's bytes, so the reader takes only the SDK's own shape and a JSON
// string of a plausible size; everything else is no blurb, never an error and never a guess.
func TestStampBlurbReadsOnlyTheSDKsShape(t *testing.T) {
	long := strings.Repeat("a", blurbMaxBytes+1)
	for _, c := range []struct {
		name, stamp, want string
	}{
		{"the SDK's stamp", `window.__ORB_APP = {"blurb": "A clock with chimes.", "slug": "clock", "version": "v1.9.4"};` + "\n", "A clock with chimes."},
		// the SDK escapes { } ; < > & so the stamp stays one statement; JSON decodes them back
		{"escaped braces and markup", `window.__ORB_APP = {"blurb": "a}; <b> &", "slug": "x", "version": "v1.0.0"};` + "\n", "a}; <b> &"},
		{"no blurb", `window.__ORB_APP = {"slug": "x", "version": "v1.0.0"};` + "\n", ""},
		{"a number", `window.__ORB_APP = {"blurb": 7, "slug": "x"};` + "\n", ""},
		{"an object", `window.__ORB_APP = {"blurb": {"text": "x"}, "slug": "x"};` + "\n", ""},
		{"null", `window.__ORB_APP = {"blurb": null};` + "\n", ""},
		{"too long", `window.__ORB_APP = {"blurb": "` + long + `"};` + "\n", ""},
		{"not JSON", `window.__ORB_APP = {"blurb": "x",};` + "\n", ""},
		{"not the statement", `var x = {"blurb": "x"};` + "\n", ""},
		{"code after it", `window.__ORB_APP = {"blurb": "x"}; alert(1);` + "\n", ""},
		{"no newline", `window.__ORB_APP = {"blurb": "x"};`, ""},
		{"empty", "", ""},
	} {
		if got := stampBlurb([]byte(c.stamp)); got != c.want {
			t.Errorf("%s: stampBlurb = %q, want %q", c.name, got, c.want)
		}
	}
}

// A container with no region, or bytes that are no container at all, has no blurb.
func TestAppBlurbOfNoRegionIsEmpty(t *testing.T) {
	for _, b := range [][]byte{nil, []byte("not an orbapp"), make([]byte, 4096)} {
		if got := appBlurb(b); got != "" {
			t.Errorf("appBlurb(%d bytes) = %q, want empty", len(b), got)
		}
	}
}
