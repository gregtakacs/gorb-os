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
	b, err := firmware.BuiltIn()
	if err != nil {
		t.Fatalf("BuiltIn: %v", err)
	}
	s.adoptFirmware(b)
	payload, err := s.describeFirmware(nil)
	if err != nil {
		t.Fatalf("describeFirmware: %v", err)
	}
	sig := sigOf(t, jsonKeys(t, payload))
	if str(sig["state"]) != "release" {
		t.Errorf("state = %q, want release: the shipped firmware is signed with the release key", sig["state"])
	}
	if str(sig["short"]) != "6f4d9937…a513d1" {
		t.Errorf("short = %q, want the release-2026 id cut for the panel", sig["short"])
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
	code, resp := uploadBundle(t, s, "upload-me.zip", builtInZip(t))
	if code != http.StatusOK || resp["ok"] != true {
		t.Fatalf("upload rejected: %d %v", code, resp)
	}
	if got := str(sigOf(t, resp)["state"]); got != "release" {
		t.Errorf("upload answer says %q, want release for the shipped firmware", got)
	}

	rec := httptest.NewRecorder()
	s.handleFirmwareReset(rec, httptest.NewRequest(http.MethodPost, "/api/firmware/reset", nil))
	var staged map[string]any
	if err := json.Unmarshal(rec.Body.Bytes(), &staged); err != nil {
		t.Fatalf("staged answer is not json: %v (%s)", err, rec.Body)
	}
	if got := str(sigOf(t, staged)["state"]); got != "release" {
		t.Errorf("the answer after a reset says %q, want release for the firmware just put up", got)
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

// --- the fixture signer -------------------------------------------------------

// resignBuiltInZip swaps the bundle's app image for the same bytes re-signed
// with keyPath: a fresh SBv2 sector at the end, the manifest and every other
// member left exactly as they shipped.
func resignBuiltInZip(t *testing.T, keyPath string) []byte {
	t.Helper()
	const appMember = "images/gorb-os.bin"
	blob := builtInZip(t)
	zr, err := zip.NewReader(bytes.NewReader(blob), int64(len(blob)))
	if err != nil {
		t.Fatalf("read zip: %v", err)
	}
	var out bytes.Buffer
	zw := zip.NewWriter(&out)
	for _, f := range zr.File {
		w, err := zw.Create(f.Name)
		if err != nil {
			t.Fatal(err)
		}
		data := bundleZipMember(t, blob, f.Name)
		if f.Name == appMember {
			data = resignImage(t, data, keyPath)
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

// resignImage cuts the shipped app image at its packed header length, keeps the
// image bytes, and puts a new sector on the end signed with keyPath.
func resignImage(t *testing.T, app []byte, keyPath string) []byte {
	t.Helper()
	key := mustFixtureKey(t, keyPath)
	off := sbImageLen(t, app)
	image := append([]byte{}, app[:off]...)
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
	if pos > len(data) || len(data)-pos < sbSector {
		t.Fatalf("fixture has %d bytes after the image, want at least one signature sector", len(data)-pos)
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
