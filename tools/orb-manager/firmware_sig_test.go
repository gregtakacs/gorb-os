package main

// Handler half of BF19 (§19): what the /api/build, upload and reset answers say
// about the app image's signature sector. The parser rules and their hostile
// fixtures live in internal/firmware (A19.1, A19.2); the words and their render
// are pinned by tools/host_firmware_sigline_test.py (A19.3). This file is the
// server-side half of A19.3: every payload that describes a firmware carries the
// signature state, and a hub with no bundle says "unsigned" rather than hiding
// the row.
//
// The re-signed fixture here is built in-test with the same block layout and
// PSS rules the release signer applies — internal/firmware/sbv2_test.go is the
// sibling reading of the format, and both are checked against the shipped image
// the release key signed.

import (
	"archive/zip"
	"bytes"
	"crypto"
	"crypto/rand"
	"crypto/rsa"
	"crypto/sha256"
	"crypto/x509"
	"encoding/binary"
	"encoding/hex"
	"encoding/json"
	"encoding/pem"
	"hash/crc32"
	"io"
	"math/big"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"testing"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/firmware"
)

// sbSector is the flash page a signature sector occupies; the block layout the
// fixture signer below writes is restated there with its own names, so a drift
// against internal/firmware's private constants fails the other-key test loudly
// instead of quietly agreeing.
const sbSector = 4096

// repoFile resolves a path at the repo root from the package directory the test
// runs in, and refuses to pretend a missing file is anything but fatal.
func repoFile(t *testing.T, parts ...string) string {
	t.Helper()
	all := append([]string{"..", ".."}, parts...)
	p, err := filepath.Abs(filepath.Join(all...))
	if err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(p); err != nil {
		t.Fatalf("no such file in this checkout: %s", p)
	}
	return p
}

func readRepoFile(t *testing.T, parts ...string) []byte {
	t.Helper()
	raw, err := os.ReadFile(repoFile(t, parts...))
	if err != nil {
		t.Fatal(err)
	}
	return raw
}

func sigOf(t *testing.T, keys map[string]any) map[string]any {
	t.Helper()
	// Handler answers arrive in the {ok,data} envelope; direct payload calls
	// do not wear one. Both carry the signature under the same key.
	if data, ok := keys["data"].(map[string]any); ok {
		keys = data
	}
	raw, ok := keys["signature"]
	if !ok {
		t.Fatalf("payload carries no signature: %v", keys)
	}
	sig, ok := raw.(map[string]any)
	if !ok {
		t.Fatalf("signature is %#v, want an object", raw)
	}
	return sig
}

func str(v any) string {
	s, _ := v.(string)
	return s
}

// builtInZip returns the exact bytes compiled into the hub binary: the file the
// go:embed reads, which is the bundle a reset returns to.
func builtInZip(t *testing.T) []byte {
	t.Helper()
	return readRepoFile(t, "tools", "orb-manager", "internal", "firmware", "bundle", "orb-firmware.zip")
}

func bundleZipMember(t *testing.T, blob []byte, name string) []byte {
	t.Helper()
	r, err := zip.NewReader(bytes.NewReader(blob), int64(len(blob)))
	if err != nil {
		t.Fatalf("read zip: %v", err)
	}
	for _, f := range r.File {
		if f.Name == name {
			rc, err := f.Open()
			if err != nil {
				t.Fatal(err)
			}
			defer rc.Close()
			data, err := io.ReadAll(rc)
			if err != nil {
				t.Fatal(err)
			}
			return data
		}
	}
	t.Fatalf("no %q member in the bundle", name)
	return nil
}

// --- A19.3 at the Go layer: the payload contract ------------------------------

// The build panel's payload carries the release verdict for the bundle it
// describes, with the short key id the words file's {key} placeholder is fed.
func TestBuildPayloadCarriesTheSignatureOfWhatIsLoaded(t *testing.T) {
	s := newHub()
	blob, short := releaseSignedZip(t)
	b, err := firmware.Load(blob, "release-signed")
	if err != nil {
		t.Fatalf("Load: %v", err)
	}
	s.adoptFirmware(b)
	payload, err := s.describeFirmware(nil)
	if err != nil {
		t.Fatalf("describeFirmware: %v", err)
	}
	sig := sigOf(t, jsonKeys(t, payload))
	if str(sig["state"]) != "release" {
		t.Errorf("state = %q, want release: the loaded firmware is signed with a trusted release key", sig["state"])
	}
	if str(sig["short"]) != short {
		t.Errorf("short = %q, want %q, the signing key's id cut for the panel", sig["short"], short)
	}
}

// The same panel for an image with no signature sector at all.
func TestBuildPayloadOfAnUnsignedBundleSaysUnsigned(t *testing.T) {
	s := newHub()
	b, err := firmware.Load(unsignedZip(t), "unsigned")
	if err != nil {
		t.Fatalf("Load: %v", err)
	}
	s.adoptFirmware(b)
	payload, err := s.describeFirmware(nil)
	if err != nil {
		t.Fatalf("describeFirmware: %v", err)
	}
	sig := sigOf(t, jsonKeys(t, payload))
	if str(sig["state"]) != "unsigned" {
		t.Errorf("state = %q, want unsigned for an image with no signature sector", sig["state"])
	}
	if str(sig["short"]) != "" {
		t.Errorf("short = %q, want none: an unsigned image names no key", sig["short"])
	}
}

// A hub with no bundle settled answers unsigned, so the panel always shows the
// row rather than leaving the question hanging.
func TestBuildPayloadWithoutFirmwareSaysUnsigned(t *testing.T) {
	s := newHub()
	payload, err := s.describeFirmware(nil)
	if err != nil {
		t.Fatalf("describeFirmware(nil): %v", err)
	}
	if got := str(sigOf(t, jsonKeys(t, payload))["state"]); got != "unsigned" {
		t.Errorf("state = %q, want unsigned", got)
	}
}

// Uploading a bundle answers with its signature state, and the reset that puts
// the built-in firmware back up answers the same way: every flow that ends with
// a firmware loaded tells the user how it is signed.
func TestUploadAndResetAnswerWithTheSignature(t *testing.T) {
	s := newHub()
	blob, _ := releaseSignedZip(t)
	code, resp := uploadBundle(t, s, "upload-me.zip", blob)
	if code != http.StatusOK || resp["ok"] != true {
		t.Fatalf("upload rejected: %d %v", code, resp)
	}
	if got := str(sigOf(t, resp)["state"]); got != "release" {
		t.Errorf("upload answer says %q, want release for a bundle a trusted release key signed", got)
	}

	code, resp = uploadBundle(t, s, "unsigned.zip", unsignedZip(t))
	if code != http.StatusOK || resp["ok"] != true {
		t.Fatalf("unsigned upload rejected: %d %v", code, resp)
	}
	if got := str(sigOf(t, resp)["state"]); got != "unsigned" {
		t.Errorf("upload answer says %q, want unsigned for an image with no signature sector", got)
	}

	// The reset puts the built-in bundle back: release-signed on a release build, TEST-ONLY
	// signed (other-key) on a release workflow test run, this build's own unsigned firmware
	// otherwise.
	want := builtInSignature(t)
	rec := httptest.NewRecorder()
	s.handleFirmwareReset(rec, httptest.NewRequest(http.MethodPost, "/api/firmware/reset", nil))
	var staged map[string]any
	if err := json.Unmarshal(rec.Body.Bytes(), &staged); err != nil {
		t.Fatalf("staged answer is not json: %v (%s)", err, rec.Body)
	}
	if got := str(sigOf(t, staged)["state"]); got != want {
		t.Errorf("the answer after a reset says %q, want %s for the built-in firmware just put up", got, want)
	}
}

// A19.2's other-key row at the upload boundary: the same image, re-signed with a
// fixture key the hub has no reason to trust.
func TestUploadOfAnOtherKeyBundleReportsOtherKey(t *testing.T) {
	s := newHub()
	keyPath := repoFile(t, "tests", "fixtures", "keys", "private", "TEST-ONLY-untrusted-release.pem")
	blob := resignBuiltInZip(t, keyPath)
	code, resp := uploadBundle(t, s, "resigned.zip", blob)
	if code != http.StatusOK || resp["ok"] != true {
		t.Fatalf("upload rejected: %d %v", code, resp)
	}
	if got := str(sigOf(t, resp)["state"]); got != "other-key" {
		t.Errorf("upload answer says %q, want other-key for a good signature by an untrusted key", got)
	}
}

// --- the fixtures: one image, three signature states ----------------------------

// shortID is the panel's cut of a key id: the first eight and the last six hex digits.
func shortID(id string) string { return id[:8] + "…" + id[len(id)-6:] }

// builtInSignature is what the embedded bundle's signature should read as, worked out with
// this file's own reading of the format rather than the parser under test: "release" for a
// sector whose key is one of keys/release/'s, "other-key" for a sector by any other key (a
// release workflow test run embeds a TEST-ONLY-signed bundle), "unsigned" for none (a dev or
// CI build's own firmware). ORB_RELEASE_SIGNED=1 (a release build) makes anything but
// "release" a failure.
func builtInSignature(t *testing.T) string {
	t.Helper()
	app := bundleZipMember(t, builtInZip(t), "images/gorb-os.bin")
	off := sbImageLen(t, app)
	aligned := (off + sbSector - 1) &^ (sbSector - 1)
	state := "unsigned"
	if len(app) == aligned+sbSector {
		// the first block's modulus and exponent (n at 36, little-endian; e at 420), as the
		// key id tools/orbsign.py prints: sha256 of the DER SubjectPublicKeyInfo
		blk := app[aligned : aligned+1216]
		le := blk[36 : 36+384]
		be := make([]byte, len(le))
		for i := range le {
			be[i] = le[len(le)-1-i]
		}
		pub := &rsa.PublicKey{N: new(big.Int).SetBytes(be), E: int(binary.LittleEndian.Uint32(blk[420:]))}
		spki, err := x509.MarshalPKIXPublicKey(pub)
		if err != nil {
			t.Fatalf("the built-in bundle's signature block holds no usable key: %v", err)
		}
		sum := sha256.Sum256(spki)
		state = "other-key"
		if releaseKeyIDs(t)[hex.EncodeToString(sum[:])] {
			state = "release"
		}
	}
	if os.Getenv("ORB_RELEASE_SIGNED") == "1" && state != "release" {
		t.Fatalf("ORB_RELEASE_SIGNED=1, and the built-in bundle reads %s, not signed by a key in keys/release/", state)
	}
	return state
}

// releaseKeyIDs are the ids of keys/release/*.pem, read from the checkout.
func releaseKeyIDs(t *testing.T) map[string]bool {
	t.Helper()
	files, err := filepath.Glob(filepath.Join(repoFile(t, "keys", "release"), "*.pem"))
	if err != nil || len(files) == 0 {
		t.Fatalf("no keys/release/*.pem: %v", err)
	}
	out := map[string]bool{}
	for _, f := range files {
		blk, _ := pem.Decode(readRepoFile(t, "keys", "release", filepath.Base(f)))
		if blk == nil {
			t.Fatalf("%s is not PEM", f)
		}
		sum := sha256.Sum256(blk.Bytes)
		out[hex.EncodeToString(sum[:])] = true
	}
	return out
}

// releaseSignedZip is the built-in bundle signed by a trusted release key, with that key's
// short id: the built-in as it is on a release build; otherwise the built-in re-signed with
// TEST-ONLY-release-b, whose id is trusted for the length of the test.
func releaseSignedZip(t *testing.T) ([]byte, string) {
	t.Helper()
	if builtInSignature(t) == "release" {
		return builtInZip(t), shortID("6f4d993783ebadab926f361c5eaaf1c77a4633314325ac5b932406c46da513d1")
	}
	keyPath := repoFile(t, "tests", "fixtures", "keys", "private", "TEST-ONLY-release-b.pem")
	key := mustFixtureKey(t, keyPath)
	t.Cleanup(firmware.TrustKeyForTest(key.id, "test-only-release-b"))
	return resignBuiltInZip(t, keyPath), shortID(key.id)
}

// unsignedZip is the built-in bundle with its app image cut at the packed image: no sector.
func unsignedZip(t *testing.T) []byte {
	t.Helper()
	return rewriteApp(t, func(app []byte) []byte { return append([]byte{}, app[:sbImageLen(t, app)]...) })
}

// --- the fixture signer -------------------------------------------------------

// resignBuiltInZip swaps the bundle's app image for the same bytes re-signed
// with keyPath: a fresh SBv2 sector at the end, the manifest and every other
// member left exactly as they shipped.
func resignBuiltInZip(t *testing.T, keyPath string) []byte {
	t.Helper()
	return rewriteApp(t, func(app []byte) []byte { return resignImage(t, app, keyPath) })
}

// rewriteApp is the built-in bundle with its app image replaced by f(app). A bundle that
// carries flash.json (the release file, and every bundle `make firmware` packs) has the app
// image's sha256 and size rewritten there to describe the new bytes, as orbsign.py
// sign-bundle does, so the reader's own member digest check still holds.
func rewriteApp(t *testing.T, f func([]byte) []byte) []byte {
	t.Helper()
	const appMember = "images/gorb-os.bin"
	blob := builtInZip(t)
	zr, err := zip.NewReader(bytes.NewReader(blob), int64(len(blob)))
	if err != nil {
		t.Fatalf("read zip: %v", err)
	}
	app := f(bundleZipMember(t, blob, appMember))
	var out bytes.Buffer
	zw := zip.NewWriter(&out)
	for _, zf := range zr.File {
		w, err := zw.Create(zf.Name)
		if err != nil {
			t.Fatal(err)
		}
		data := bundleZipMember(t, blob, zf.Name)
		switch zf.Name {
		case appMember:
			data = app
		case firmware.FlashJSONName:
			data = describeApp(t, data, appMember, app)
		}
		if _, err := w.Write(data); err != nil {
			t.Fatal(err)
		}
	}
	if err := zw.Close(); err != nil {
		t.Fatal(err)
	}
	return out.Bytes()
}

// describeApp rewrites every flash.json entry that names member so its sha256 and size
// describe app; any other entry and every other field is left as it was.
func describeApp(t *testing.T, raw []byte, member string, app []byte) []byte {
	t.Helper()
	var doc any
	if err := json.Unmarshal(raw, &doc); err != nil {
		t.Fatalf("flash.json: %v", err)
	}
	sum := sha256.Sum256(app)
	n := 0
	var walk func(v any)
	walk = func(v any) {
		switch x := v.(type) {
		case map[string]any:
			if x["file"] == member {
				x["sha256"] = hex.EncodeToString(sum[:])
				if _, ok := x["size"]; ok {
					x["size"] = len(app)
				}
				n++
			}
			for _, c := range x {
				walk(c)
			}
		case []any:
			for _, c := range x {
				walk(c)
			}
		}
	}
	walk(doc)
	if n == 0 {
		t.Fatalf("flash.json names no %s", member)
	}
	out, err := json.Marshal(doc)
	if err != nil {
		t.Fatal(err)
	}
	return out
}

// resignImage cuts the app image at its packed header length, pads it with erased flash to
// the sector boundary (as tools/orbsign.py does), and puts a new sector on the end signed
// with keyPath. The input may be signed already or carry no sector at all.
func resignImage(t *testing.T, app []byte, keyPath string) []byte {
	t.Helper()
	key := mustFixtureKey(t, keyPath)
	off := sbImageLen(t, app)
	aligned := (off + sbSector - 1) &^ (sbSector - 1)
	image := append(append([]byte{}, app[:off]...), bytes.Repeat([]byte{0xFF}, aligned-off)...)
	digest := sha256.Sum256(image)
	sig, err := rsa.SignPSS(rand.Reader, key.priv, crypto.SHA256, digest[:],
		&rsa.PSSOptions{SaltLength: sha256.Size})
	if err != nil {
		t.Fatal(err)
	}
	return append(image, sbSectorOf(digest[:], key.priv, sig)...)
}

// sbImageLen is the packed length an ESP image claims — header at 0, segments
// walked to their end — which is where the signature sector starts. Same reading
// internal/firmware/sbv2.go does, restated from the format so the fixture is not
// built by the parser that will later judge it.
func sbImageLen(t *testing.T, data []byte) int {
	t.Helper()
	if len(data) < 24 || data[0] != 0xE9 {
		t.Fatal("fixture app image is not an ESP image")
	}
	segs := int(data[1])
	if segs < 1 || segs > 16 {
		t.Fatalf("fixture header claims %d segments", segs)
	}
	pos := 24
	for i := 0; i < segs; i++ {
		if pos+8 > len(data) {
			t.Fatal("fixture segment table runs past the file")
		}
		dlen := int(binary.LittleEndian.Uint32(data[pos+4:]))
		pos += 8 + dlen
	}
	if data[23] == 1 {
		pos += 32
	}
	pos += ((pos + 1 + 15) &^ 15) - pos // the checksum byte, last, on a padded line
	if pos > len(data) {
		t.Fatalf("fixture image claims %d bytes, the file has %d", pos, len(data))
	}
	return pos
}

type fixtureKey struct {
	priv *rsa.PrivateKey
	id   string
}

func mustFixtureKey(t *testing.T, path string) fixtureKey {
	t.Helper()
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	blk, _ := pem.Decode(raw)
	if blk == nil {
		t.Fatalf("%s is not PEM", path)
	}
	parsed, err := x509.ParsePKCS8PrivateKey(blk.Bytes)
	if err != nil {
		t.Fatalf("%s: %v", path, err)
	}
	key, ok := parsed.(*rsa.PrivateKey)
	if !ok || key.N.BitLen() != 3072 {
		t.Fatalf("%s is not an RSA-3072 key", path)
	}
	spki, err := x509.MarshalPKIXPublicKey(&key.PublicKey)
	if err != nil {
		t.Fatal(err)
	}
	sum := sha256.Sum256(spki)
	return fixtureKey{priv: key, id: hex.EncodeToString(sum[:])}
}

// sbSectorOf writes a signature the way an erased SBv2 sector carries it: the
// same block three times over an erased field, little-endian, CRC at 1196.
func sbSectorOf(digest []byte, priv *rsa.PrivateKey, sig []byte) []byte {
	sector := bytes.Repeat([]byte{0xFF}, sbSector)
	one := big.NewInt(1)
	n := priv.N
	rinv := new(big.Int).Exp(new(big.Int).Lsh(one, 3072), big.NewInt(2), n)
	b32 := new(big.Int).Lsh(one, 32)
	mdash := new(big.Int).Mod(new(big.Int).Neg(new(big.Int).ModInverse(n, b32)), b32)
	for i := 0; i < 3; i++ {
		blk := make([]byte, 1216)
		blk[0] = 0xE7
		blk[1] = 0x02
		copy(blk[4:], digest)
		copy(blk[36:36+384], leWidth(n, 384))
		binary.LittleEndian.PutUint32(blk[420:], uint32(priv.E))
		copy(blk[424:424+384], leWidth(rinv, 384))
		binary.LittleEndian.PutUint32(blk[808:], uint32(mdash.Int64()))
		copy(blk[812:812+384], leWidth(new(big.Int).SetBytes(sig), 384))
		binary.LittleEndian.PutUint32(blk[1196:], crc32.ChecksumIEEE(blk[:1196]))
		copy(sector[i*1216:], blk)
	}
	return sector
}

func leWidth(v *big.Int, width int) []byte {
	out := make([]byte, width)
	raw := v.Bytes()
	for i := range raw {
		out[i] = raw[len(raw)-1-i]
	}
	return out
}
