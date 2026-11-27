package main

import (
	"bytes"
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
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

// listingContainer writes one native .orbapp (no code, no editor, no page) whose region holds
// the SDK's stamp and the given icon member, through tools/orbapp.py's own writer, the one
// sanctioned writer of the format. It skips when python3 is not on the path.
func listingContainer(t *testing.T, dir, slug, blurb string, icon []byte) string {
	t.Helper()
	if _, err := exec.LookPath("python3"); err != nil {
		t.Skip("python3 writes the container; not on the path")
	}
	iconPath := filepath.Join(dir, slug+".icon")
	if err := os.WriteFile(iconPath, icon, 0o644); err != nil {
		t.Fatal(err)
	}
	script := `
import io, json, sys, zipfile
sys.path.insert(0, "../../tools")
import orbapp
slug, blurb, icon_path, out = sys.argv[1:5]
buf = io.BytesIO()
with zipfile.ZipFile(buf, "w") as zf:
    for name, data in [("orb-app.js", ("window.__ORB_APP = %s;\n" % json.dumps({"blurb": blurb, "slug": slug, "version": "v1.0.0"})).encode()),
                       ("orb-app-icon.png", open(icon_path, "rb").read())]:
        info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
        zf.writestr(info, data, compress_type=zipfile.ZIP_STORED)
orbapp.write_container(out + "/" + slug + ".orbapp", slug, "Listing", editor=buf.getvalue(), version="v1.0.0")
`
	cmd := exec.Command("python3", "-c", script, slug, blurb, iconPath, dir)
	if b, err := cmd.CombinedOutput(); err != nil {
		t.Fatalf("writing the container: %v\n%s", err, b)
	}
	return filepath.Join(dir, slug+".orbapp")
}

// v1.9.5: an app with neither an editor nor a page ships a region all the same (the stamp and
// the icon), and extract-editors reports both: the blurb in the row, the icon written to
// app-icons/<slug>.png and named by the row with its size and digest. The row is `no-editor`.
func TestExtractReportsANativeAppsIconAndBlurb(t *testing.T) {
	in := t.TempDir()
	png := append(append([]byte{}, pngMagic...), []byte("the rest of a tiny png")...)
	p := listingContainer(t, in, "listing", "Picks a colour.", png)
	body, err := os.ReadFile(p)
	if err != nil {
		t.Fatal(err)
	}
	if got := appIcon(body); !bytes.Equal(got, png) {
		t.Fatalf("appIcon = %d bytes, want the member's %d", len(got), len(png))
	}
	out := filepath.Join(t.TempDir(), "out")
	code, stdout, stderr := runCommand(t, "extract-editors", p, out)
	if code != 0 {
		t.Fatalf("extract-editors: exit %d\n%s\n%s", code, stdout, stderr)
	}
	raw, err := os.ReadFile(filepath.Join(out, "editors.json"))
	if err != nil {
		t.Fatal(err)
	}
	var rep extractReport
	if err := json.Unmarshal(raw, &rep); err != nil || len(rep.Apps) != 1 {
		t.Fatalf("report: %v %s", err, raw)
	}
	row := rep.Apps[0]
	if row.Status != "no-editor" || row.Reason != "this app ships no editor" || row.Blurb != "Picks a colour." || row.Icon == nil {
		t.Fatalf("row = %+v", row)
	}
	if row.Icon.Name != "app-icons/listing.png" || row.Icon.Bytes != len(png) || row.Icon.SHA256 != hexSha(png) {
		t.Errorf("icon = %+v", row.Icon)
	}
	written, err := os.ReadFile(filepath.Join(out, "app-icons", "listing.png"))
	if err != nil || !bytes.Equal(written, png) {
		t.Errorf("the icon file on disk: %v (%d bytes)", err, len(written))
	}
}

// A region member that is not a PNG, is empty, or is over the cap is no icon: the row names
// none and nothing is written, and the rest of the row is read as before.
func TestExtractIgnoresAHostileIcon(t *testing.T) {
	for name, icon := range map[string][]byte{
		"notpng": []byte("GIF89a this is not a png"),
		"empty":  {},
		"huge":   append(append([]byte{}, pngMagic...), make([]byte, iconMaxBytes)...),
	} {
		in := t.TempDir()
		p := listingContainer(t, in, name, "Still read.", icon)
		body, _ := os.ReadFile(p)
		if got := appIcon(body); got != nil {
			t.Errorf("%s: appIcon = %d bytes, want none", name, len(got))
		}
		out := filepath.Join(t.TempDir(), "out")
		if code, so, se := runCommand(t, "extract-editors", p, out); code != 0 {
			t.Fatalf("%s: exit %d\n%s\n%s", name, code, so, se)
		}
		raw, _ := os.ReadFile(filepath.Join(out, "editors.json"))
		var rep extractReport
		_ = json.Unmarshal(raw, &rep)
		if len(rep.Apps) != 1 || rep.Apps[0].Icon != nil || rep.Apps[0].Blurb != "Still read." {
			t.Errorf("%s: row = %+v", name, rep.Apps)
		}
		if _, err := os.Stat(filepath.Join(out, "app-icons")); !os.IsNotExist(err) {
			t.Errorf("%s: an icons folder was written for no icon (%v)", name, err)
		}
	}
}
