// Command orbpack turns an ESP-IDF build directory into the firmware bundle the
// hub embeds. It runs at release time, on the machine that has the toolchain —
// never on the machine that flashes an orb. With -flashjson it writes the release's
// flash plan (docs/specs/o0-design.md) into that bundle beside the images it names,
// generated from the same manifest the packer read.
//
//	orbpack -build ../../build -out internal/firmware/bundle/orb-firmware.zip -flashjson
package main

import (
	"flag"
	"fmt"
	"os"
	"path/filepath"
	"strings"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/firmware"
)

func main() {
	build := flag.String("build", "", "ESP-IDF build dir (has flasher_args.json)")
	out := flag.String("out", "", "bundle zip to write")
	force := flag.Bool("force", false, "ship a build with no declared version")
	flashJSON := flag.Bool("flashjson", false, "write the release's flash plan (flash.json) into the bundle beside the images")
	flag.Parse()

	if *build == "" || *out == "" {
		fmt.Fprintln(os.Stderr, "orbpack: -build and -out are both required")
		flag.Usage()
		os.Exit(2)
	}
	os.Exit(pack(*build, *out, *force, *flashJSON))
}

// pack is main's body with the exit code returned rather than raised, so a test can
// drive the whole release step — including the version gate below — without a
// subprocess and without a toolchain.
func pack(buildDir, outPath string, force, flashJSON bool) int {
	// The manifest's own paths are the only thing read here, and only at release
	// time. ../assets/clock_assets.bin resolves against the build dir exactly as
	// idf.py means it to, and lands inside the bundle as a plain entry.
	open := func(rel string) ([]byte, error) {
		full, err := safeJoin(buildDir, rel)
		if err != nil {
			return nil, err
		}
		return os.ReadFile(full)
	}
	manifest, err := os.ReadFile(filepath.Join(buildDir, firmware.ManifestName))
	if err != nil {
		fmt.Fprintf(os.Stderr, "orbpack: %v - run idf.py build first\n", err)
		return 1
	}
	blob, err := firmware.WriteBundle(manifest, open)
	if err != nil {
		fmt.Fprintln(os.Stderr, "orbpack:", err)
		return 1
	}
	// Round-trip through the loader the hub actually uses: a bundle that will not
	// parse is worse than no bundle, and nothing else would notice until a flash.
	// Every check runs before the write, so a refusal leaves the committed bundle as
	// it was.
	b, err := firmware.Load(blob, filepath.Base(outPath))
	if err != nil {
		fmt.Fprintln(os.Stderr, "orbpack: wrote a bundle the hub cannot load:", err)
		return 1
	}
	// A bundle with no declared version cannot be ordered against the one running,
	// which would leave the hub guessing upgrades from build timestamps again.
	v, ok := firmware.ParseVersion(b.Version)
	if !ok {
		if !force {
			fmt.Fprintf(os.Stderr, "orbpack: refusing to ship %q as a release: not a v<major>.<minor>.<patch> version.\n"+
				"         Write version.txt, reconfigure, rebuild. -force overrides this for a bench build.\n", b.Version)
			return 1
		}
		fmt.Fprintf(os.Stderr, "orbpack: shipping unversioned build %q by request\n", b.Version)
	}
	// A -dirty stamp names a tree nobody can check out, and the bundle is what every
	// user flashes: v1.2.9 shipped as 197adaa-dirty this way.
	if ok && v.Dirty {
		if !force {
			fmt.Fprintf(os.Stderr, "orbpack: refusing to ship %q as a release: built from a tree with uncommitted edits.\n"+
				"         Commit, reconfigure, rebuild. -force overrides this for a bench build.\n", b.Version)
			return 1
		}
		fmt.Fprintf(os.Stderr, "orbpack: shipping dirty build %q by request\n", b.Version)
	}
	// -flashjson is the release step's switch: the same invocation that packs the
	// images writes the plan that describes them, beside them. It runs after the two
	// refusals above, because the version it records is the fact they just read — the
	// app image's own stamp, in the one form a reader can see it: Declared() answers
	// v1.8.3 for a stamp of v1.8.3+e1a2b3c, nothing stripped and nothing re-added. A
	// -force bench build whose stamp is not a version at all keeps its raw stamp, so
	// the file never claims a release the bundle does not declare.
	if flashJSON {
		declared := b.Version
		if ok {
			declared = v.Declared()
		}
		blob, err = firmware.WriteBundleRelease(manifest, open, declared, firmware.ReleaseChip)
		if err != nil {
			fmt.Fprintln(os.Stderr, "orbpack:", err)
			return 1
		}
		// Round-tripped again for the same reason as the first pass: the member is in
		// the file the hub loads, so it is checked as part of the file, and a refusal
		// still leaves the committed bundle as it was.
		b, err = firmware.Load(blob, filepath.Base(outPath))
		if err != nil {
			fmt.Fprintln(os.Stderr, "orbpack: wrote a bundle the hub cannot load:", err)
			return 1
		}
	}
	planNote := ""
	if flashJSON {
		planNote = ", flash.json written"
	}
	if err := os.WriteFile(outPath, blob, 0o644); err != nil {
		fmt.Fprintln(os.Stderr, "orbpack:", err)
		return 1
	}
	fmt.Printf("orbpack: %s - %d image(s), %s %s, %d B -> %s (%d B)%s\n",
		filepath.Base(outPath), len(b.Images), b.Project, b.Version, len(manifest), outPath, len(blob), planNote)
	return 0
}

// safeJoin resolves a manifest-relative path under the build dir. The
// ../assets/clock_assets.bin form idf.py uses for the clock art is expected, so
// one level up is allowed; an absolute path, a drive letter, or a traversal past
// that parent is not.
func safeJoin(buildDir, rel string) (string, error) {
	if filepath.IsAbs(rel) || strings.ContainsRune(rel, ':') {
		return "", fmt.Errorf("image path %q must be relative to the build dir", rel)
	}
	root := filepath.Clean(buildDir)
	allowed := filepath.Dir(root)
	full := filepath.Clean(filepath.Join(root, rel))
	if full != root && !within(full, root) && !within(full, allowed) {
		return "", fmt.Errorf("image path %q escapes the build dir", rel)
	}
	return full, nil
}

// within reports whether child sits inside parent, without any ".." left over.
func within(child, parent string) bool {
	rel, err := filepath.Rel(parent, child)
	if err != nil || rel == "." || rel == ".." {
		return false
	}
	return !strings.HasPrefix(rel, ".."+string(filepath.Separator)) && rel != ".."
}
