package main

import (
	"regexp"
	"strings"
	"testing"
)

// v1.9.17 (bench 16c M8, greg asked twice): the orb's own page inside the Orb settings face wore
// two vertical scroll bars, the frame's and Orb Manager's window's, because the frame was at
// least 70% of the window tall under a header, the tabs and the card's padding. Round 3 fitted the
// frame to the height left under them with a 280 px floor, which still wore two bars in a window
// under about 625 px (bench 16d: 952 in 520 outside, a 607 px frame with its own bar). Since round
// 4 the page says its height and the frame takes it (the window is the one scroller); the window
// fit below stays only for a page that never says its height. settingslayout_test.go measures the
// whole of it in Chromium at window sizes from 400x480 to 1600x1200; these pins hold the shapes.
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

// TestSettingsFrameTakesThePagesHeight pins round 4's half: the frame's height is the page's own
// ("size", from the framed origin only, a bounded number), the page is told the band in view on
// every scroll and resize ("view", to the framed origin only), and a new page or a closed face
// forgets the old height.
func TestSettingsFrameTakesThePagesHeight(t *testing.T) {
	raw, err := readPage("web/tabs.js")
	if err != nil {
		t.Fatalf("tabs.js: %v", err)
	}
	js := string(raw)
	for _, want := range []string{
		"if (ev.source !== frame.contentWindow || ev.origin !== settingsOrigin) return;",
		`if (m.orbSettings === "size") {`,
		"if (!Number.isFinite(h) || h <= 0 || h > 200000) return;",
		`frame.style.height = settingsTall + "px";`,
		`frame.contentWindow.postMessage({ orbSettings: "view", top, height }, settingsOrigin);`,
		`window.addEventListener("scroll", soon, { passive: true });`,
	} {
		if !strings.Contains(js, want) {
			t.Errorf("tabs.js lacks %q", want)
		}
	}
	fit := jsFuncBody(t, js, "function settingsFit()")
	if !strings.Contains(fit, "if (settingsTall > 0) {") || strings.Index(fit, "if (settingsTall > 0) {") > strings.Index(fit, "SETTINGS_FIT_MIN") {
		t.Errorf("settingsFit fits the window (with its floor) before it looks for the page's own height:\n%s", fit)
	}
	for _, fn := range []string{"async function settingsOpen()", "function settingsClose()"} {
		if !strings.Contains(jsFuncBody(t, js, fn), "settingsUnfit();") {
			t.Errorf("%s keeps the last page's height", fn)
		}
	}
}
