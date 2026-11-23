package firmware

import (
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"testing"
)

// TestReleaseNameIsTheAssetName pins the shape the release attaches and the site
// links: the OS version as version.txt writes it, v kept (docs/specs/o0-design.md's
// owner question — the file, with the v, because orb-sdk-v1.2.6.tar.gz and
// orb-web-$ver.tar.gz already spell their asset that way and one name pattern on
// the site then covers all three).
//
// The rebuild case is the one that makes this a function and not a string append:
// v1.8.4-2 is a hub-only rebuild of the same OS, so its firmware bytes are identical
// to v1.8.4's and it must ship under the same file name. A name that moved would
// advertise a firmware that is not new, and every site page and cached link built
// against the first release would point at nothing.
func TestReleaseNameIsTheAssetName(t *testing.T) {
	for _, tc := range []struct{ in, want string }{
		{"v1.8.4", "orb-firmware-v1.8.4.zip"},   // version.txt's own spelling
		{"1.8.4", "orb-firmware-v1.8.4.zip"},    // the v-less form a caller may hold
		{"v1.8.4-2", "orb-firmware-v1.8.4.zip"}, // the hub-only rebuild keeps the name
		{"v1.8.4+e1a2b3c", "orb-firmware-v1.8.4.zip"},
		{"v1.8.4-2+e1a2b3c-dirty", "orb-firmware-v1.8.4.zip"},
		{"v0.0.0", "orb-firmware-v0.0.0.zip"},
		{"v1.20.3", "orb-firmware-v1.20.3.zip"}, // two-digit components, no zero padding
	} {
		got, err := ReleaseName(tc.in)
		if err != nil {
			t.Errorf("ReleaseName(%q) refused a real OS version: %v", tc.in, err)
			continue
		}
		if got != tc.want {
			t.Errorf("ReleaseName(%q) = %q, want %q", tc.in, got, tc.want)
		}
	}
}

// The name is version.txt's, verbatim: what the Makefile passes, what the workflow
// puts in $GITHUB_OUTPUT and what publish looks for in dist/ must be one string. A
// drift here means a release that builds its asset and then cannot find it to attach.
func TestReleaseNameCarriesTheRepoVersionVerbatim(t *testing.T) {
	raw, err := os.ReadFile(filepath.Join("..", "..", "..", "..", "version.txt"))
	if err != nil {
		t.Skipf("no version.txt to read from a test tree: %v", err)
	}
	v := strings.TrimSpace(string(raw))
	if v == "" {
		t.Skip("version.txt is empty")
	}
	got, err := ReleaseName(v)
	if err != nil {
		t.Fatalf("ReleaseName(%q from version.txt) refused the version being released: %v", v, err)
	}
	if want := "orb-firmware-" + v + ".zip"; got != want {
		t.Errorf("ReleaseName(%q) = %q, want %q — the asset name is version.txt with its v kept", v, got, want)
	}
}

// Everything that is not an OS version is an error, not a name. The argument lands in
// a file name, so a caller that got "" would produce orb-firmware-.zip and a caller
// that got "../x" would get a path out of it: both are refusals, and the message has
// to say what a version looks like rather than just "invalid".
func TestReleaseNameRefusesAnythingThatIsNotAVersion(t *testing.T) {
	for _, in := range []string{
		"", "   ", "1.8", "latest", "../x", "a/b", "v1.8.4-2/x",
		"1", "v1", "v1.8.4.5", "V1.8.4", "v1.8.4.zip", "/etc/passwd", "vabc.0.0",
	} {
		got, err := ReleaseName(in)
		if err == nil {
			t.Errorf("ReleaseName(%q) = %q, want an error: this is not an OS version", in, got)
			continue
		}
		if got != "" {
			t.Errorf("ReleaseName(%q) returned %q beside its error; a refusal writes no name", in, got)
		}
		if !strings.Contains(err.Error(), "version") {
			t.Errorf("ReleaseName(%q) error does not say what a version is: %v", in, err)
		}
	}
}

// The refusal set is what keeps a bad argument out of a file name, so the accepted
// set must produce something a path can hold: no separator, no traversal, and one
// shape — the glob release.yml uploads and publish asserts on.
func TestReleaseNameProducesOneSafeFileName(t *testing.T) {
	asset := regexp.MustCompile(`^orb-firmware-v[0-9]{1,2}\.[0-9]{1,2}\.[0-9]{1,2}\.zip$`)
	for _, in := range []string{"v1.8.4", "1.8.4", "v1.8.4-2", "v1.0.0", "v12.34.56"} {
		got, err := ReleaseName(in)
		if err != nil {
			t.Errorf("ReleaseName(%q): %v", in, err)
			continue
		}
		if !asset.MatchString(got) {
			t.Errorf("ReleaseName(%q) = %q, which is not the asset name the release workflow globs (%s)", in, got, asset)
		}
		if strings.ContainsAny(got, `/\`) || filepath.Base(got) != got {
			t.Errorf("ReleaseName(%q) = %q, which is not a plain file name", in, got)
		}
	}
}

// The embedded bundle keeps its name: //go:embed names the file, and the hub is not
// the release's download. ReleaseName exists beside DefaultName, not instead of it.
func TestReleaseNameLeavesTheEmbeddedNameAlone(t *testing.T) {
	if DefaultName != "orb-firmware.zip" {
		t.Errorf("DefaultName = %q: the committed bundle is embedded by name, so it does not move", DefaultName)
	}
	got, err := ReleaseName("v1.8.4")
	if err != nil {
		t.Fatal(err)
	}
	if got == DefaultName {
		t.Errorf("ReleaseName answered the embedded bundle's name, so a release would overwrite the committed file")
	}
	if !strings.HasPrefix(got, strings.TrimSuffix(DefaultName, ".zip")) {
		t.Errorf("ReleaseName(%q) = %q, which does not read like the same artifact DefaultName names", "v1.8.4", got)
	}
}
