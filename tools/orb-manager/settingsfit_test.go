package main

import (
	"regexp"
	"strings"
	"testing"
)

// v1.9.17 (bench 16c M8, greg asked twice): the orb's own page inside the Orb settings face wore
// two vertical scroll bars, the frame's and Orb Manager's window's, because the frame was at
// least 70% of the window tall under a header, the tabs and the card's padding. The frame now
// takes exactly the height left under them (tabs.js settingsFit), so the window has nothing to
// scroll and the orb page scrolls alone. Measured in Chromium on the real index.html, app.css and
// tabs.js with the orb page framed (1280x800: the window's scrollHeight 907 over 800 before, 800
// over 800 after; the frame's own 1838 over 452), which this suite cannot run without a hub: these
// pins hold the two halves of that fix.
func TestSettingsFrameIsTheOnlyScroll(t *testing.T) {
	css, err := readPage("web/app.css")
	if err != nil {
		t.Fatalf("app.css: %v", err)
	}
	rule := regexp.MustCompile(`(?m)^#mn-settings-frame\{[^}]*\}`).FindString(string(css))
	if rule == "" {
		t.Fatal("app.css has no #mn-settings-frame rule")
	}
	if strings.Contains(rule, "min-height") {
		t.Errorf("the settings frame keeps a min-height (%s): a floor of the window's height under the view's own header pushes Orb Manager's page into a second scroll bar", rule)
	}
	if !strings.Contains(rule, "height:70vh") {
		t.Errorf("the settings frame lost its first-paint height: %s", rule)
	}

	raw, err := readPage("web/tabs.js")
	if err != nil {
		t.Fatalf("tabs.js: %v", err)
	}
	js := string(raw)
	fit := jsFuncBody(t, js, "function settingsFit()")
	for _, want := range []string{
		`const frame = $("#mn-settings-frame");`,
		"if (!frame || frame.offsetParent === null) return;",                       // only while the face is shown
		"const above = fr.top - b.top, below = b.bottom - fr.bottom;",              // measured off the layout
		"Math.max(SETTINGS_FIT_MIN, Math.floor(doc.clientHeight - above - below))", // the window's height, exactly
		`frame.style.height = h + "px";`,
	} {
		if !strings.Contains(fit, want) {
			t.Errorf("settingsFit lacks %q", want)
		}
	}
	at := strings.Index(js, "(function settingsFitWatch() {")
	if at < 0 {
		t.Fatal("tabs.js never watches for the frame's room changing")
	}
	watch := js[at : at+strings.Index(js[at:], "})();")]
	for _, want := range []string{
		`window.addEventListener("resize", soon);`,
		`frame.addEventListener("load", soon);`,
		"new ResizeObserver(soon).observe(document.body);",
		"requestAnimationFrame(", // one fit a frame, after the layout settles, never a resize loop
	} {
		if !strings.Contains(watch, want) {
			t.Errorf("the fit watcher lacks %q", want)
		}
	}
}
