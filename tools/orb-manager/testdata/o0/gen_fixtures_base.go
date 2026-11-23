//go:build ignore

// gen_fixtures_base.go builds the control bundle the hostile files are patched from,
// plus the zip surgery they share. Kept apart from main() so each file stays short
// enough to read.
package main

import (
	"archive/zip"
	"bytes"
	"fmt"
	"io"
	"path"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/esprom"
	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/firmware"
)

// testManifest is the repo's own test release shape: the manifest from
// internal/firmware's tests, verbatim, so a fixture is the same firmware the suite
// already proves packs and loads.
const testManifest = `{"flash_settings":{"flash_mode":"dio","flash_size":"16MB","flash_freq":"80m"},` +
	`"flash_files":{"0x0":"bootloader/bootloader.bin","0x8000":"partition_table/partition-table.bin",` +
	`"0x11000":"ota_data_initial.bin","0x20000":"gorb-os.bin","0x420000":"../assets/clock_assets.bin"}}`

// espImage builds bytes with a valid ESP image header so the loader's offset-0 and
// chip-ID gates pass, copied from the test helper rather than trusted to it: the
// fixtures are committed bytes, and this file is how they are rebuilt.
func espImage(extra []byte) []byte {
	head := make([]byte, 24)
	head[0], head[1], head[2], head[3] = 0xE9, 0x01, 0x02, 0x22
	head[12], head[13] = 0x09, 0x00
	out := make([]byte, 0, len(head)+len(extra))
	out = append(out, head...)
	return append(out, extra...)
}

func le32(b []byte, v uint32) {
	b[0], b[1], b[2], b[3] = byte(v), byte(v>>8), byte(v>>16), byte(v>>24)
}

// baseFiles is the image set from the suite's makeFiles, rebuilt here for the same
// reason: committed fixtures must not depend on test code that can move.
func baseFiles() map[string][]byte {
	desc := make([]byte, 176)
	desc[0], desc[1], desc[2], desc[3] = 0x32, 0x54, 0xCD, 0xAB
	copy(desc[16:48], "8eb4bf0-dirty")
	copy(desc[48:80], "gorb-os")
	copy(desc[80:96], "01:58:41")
	copy(desc[96:112], "Oct 12 2026")
	copy(desc[112:144], "v5.4")
	app := espImage(append(desc, bytes.Repeat([]byte{0x01}, 4096)...))

	table := make([]byte, 64)
	table[0], table[1], table[2], table[3] = 0xAA, 0x50, 0x01, 0x02
	le32(table[4:], 0x9000)
	le32(table[8:], 0x8000)
	copy(table[12:28], "nvs")

	return map[string][]byte{
		"bootloader/bootloader.bin":           espImage(nil),
		"partition_table/partition-table.bin": table,
		"ota_data_initial.bin":                bytes.Repeat([]byte{0xAA}, 8192),
		"gorb-os.bin":                         app,
		"../assets/clock_assets.bin":          bytes.Repeat([]byte("art"), 512),
	}
}

// baseBundle packs the control release the same way a release does, so its flash.json
// is real bytes from the generator, not a sketch of one.
func baseBundle() ([]byte, error) {
	files := baseFiles()
	open := func(rel string) ([]byte, error) {
		data, ok := files[rel]
		if !ok {
			return nil, fmt.Errorf("no such image %q", rel)
		}
		return data, nil
	}
	return firmware.WriteBundleRelease([]byte(testManifest), esprom.OpenImage(open), "v1.8.3", firmware.ReleaseChip)
}

// mustPatch rebuilds a bundle with one member rewritten, leaving the rest as stored.
func mustPatch(blob []byte, name string, edit func([]byte) []byte) []byte {
	zr, err := zip.NewReader(bytes.NewReader(blob), int64(len(blob)))
	if err != nil {
		exit(err)
	}
	var out bytes.Buffer
	zw := zip.NewWriter(&out)
	for _, f := range zr.File {
		rc, err := f.Open()
		if err != nil {
			exit(err)
		}
		data, err := io.ReadAll(rc)
		rc.Close()
		if err != nil {
			exit(err)
		}
		if f.Name == name {
			data = edit(data)
		}
		w, err := zw.Create(f.Name)
		if err != nil {
			exit(err)
		}
		if _, err := w.Write(data); err != nil {
			exit(err)
		}
	}
	if err := zw.Close(); err != nil {
		exit(err)
	}
	return out.Bytes()
}

func mustReplace(in []byte, from, to string) []byte {
	out := bytes.Replace(in, []byte(from), []byte(to), 1)
	if bytes.Equal(out, in) {
		exit(fmt.Errorf("nothing to replace: %q", from))
	}
	return out
}

func mustReplaceAll(in []byte, from, to string) []byte {
	out := bytes.ReplaceAll(in, []byte(from), []byte(to))
	if bytes.Equal(out, in) {
		exit(fmt.Errorf("nothing to replace: %q", from))
	}
	return out
}

// mustSlip takes the control bundle and makes the escape real twice over: the zip
// carries members whose names escape the bundle directory (../escape.bin holding the
// bootloader's bytes, /etc/passwd, and the Windows-spelling images\a\..), and the
// flash.json bootloader entry names the escaping one. Every subtest of the reader's
// zip-slip check patches the flash.json claim from these parts.
func mustSlip(base []byte) []byte {
	boot := baseFiles()["bootloader/bootloader.bin"]
	var out bytes.Buffer
	zr, err := zip.NewReader(bytes.NewReader(base), int64(len(base)))
	if err != nil {
		exit(err)
	}
	zw := zip.NewWriter(&out)
	for _, f := range zr.File {
		rc, _ := f.Open()
		data, _ := io.ReadAll(rc)
		rc.Close()
		if f.Name == "flash.json" {
			data = mustReplace(data, `"file": "images/bootloader/bootloader.bin"`, `"file": "../escape.bin"`)
		}
		w, _ := zw.Create(f.Name)
		w.Write(data)
	}
	for _, slip := range []struct {
		name string
		data []byte
	}{
		{"../escape.bin", boot},
		{"/etc/passwd", []byte("root::0:0::/root:/bin/sh\n")},
		{`images\a\..\b`, boot},
	} {
		w, err := zw.Create(slip.name)
		if err != nil {
			exit(err)
		}
		if _, err := w.Write(slip.data); err != nil {
			exit(err)
		}
	}
	if err := zw.Close(); err != nil {
		exit(err)
	}
	return out.Bytes()
}

// mustBomb writes count members that really do expand to size bytes each: the entry
// count and headers are honest, and only the aggregate is over the reader's ceiling,
// which is the shape a bomb actually has.
func mustBomb(count, size int) []byte {
	var out bytes.Buffer
	zw := zip.NewWriter(&out)
	zeros := make([]byte, size)
	for i := 0; i < count; i++ {
		w, err := zw.Create(path.Join("zeros", fmt.Sprintf("z%d.bin", i)))
		if err != nil {
			exit(err)
		}
		if _, err := w.Write(zeros); err != nil {
			exit(err)
		}
	}
	if err := zw.Close(); err != nil {
		exit(err)
	}
	return out.Bytes()
}
