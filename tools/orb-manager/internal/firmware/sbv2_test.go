package firmware

// Tests for reading an image's SBv2 signature sector (spec BF19, A19.1 and A19.2).
//
// The hostile fixtures are built here rather than committed: a signed app image is
// 2.8 MB, and what a test needs is the sector, which is 4 KB of it. Signing in the test
// is the same operation tools/orbsign.py performs — EMSA-PSS encode over the image
// digest with a 32-byte salt, RSA-3072, the block written little-endian with the CRC
// over its first 1196 bytes — so a fixture cannot quietly disagree with the release tool
// about what a signature is. Go's crypto/rsa will not sign a digest it did not hash
// itself, which is what a prehash signature is, so the padding is built here. It is
// short, and it is the same padding the C code on the orb checks.

import (
	"bytes"
	"crypto"
	"crypto/rand"
	"crypto/rsa"
	"crypto/sha256"
	"crypto/x509"
	"encoding/binary"
	"encoding/pem"
	"hash/crc32"
	"math/big"
	"os"
	"path/filepath"
	"testing"
)

// release2026KeyID is the id of keys/release/release-2026.pem, the key the shipped bundle
// is signed with. It is spelled out here, as the spec spells it out, so a rotation that
// renames the key without saying so fails a test rather than a release.
const release2026KeyID = "6f4d993783ebadab926f361c5eaaf1c77a4633314325ac5b932406c46da513d1"

// repoRoot walks up from the test's directory to the checkout, for reading the key files
// a test compares the embedded copies against.
func repoRoot(t *testing.T) string {
	t.Helper()
	p, err := filepath.Abs(".")
	if err != nil {
		t.Fatal(err)
	}
	for i := 0; i < 8; i++ {
		if _, err := os.Stat(filepath.Join(p, "keys", "release")); err == nil {
			return p
		}
		p = filepath.Dir(p)
	}
	t.Fatal("no checkout with keys/release above " + t.Name())
	return ""
}

// TestTrustedKeysMatchCheckout is the drift guard for the embedded copy of the release
// public keys: the Manager answers from what it embedded, the release tool answers from
// the checkout, and an orb trusts what is on the bench.
func TestTrustedKeysMatchCheckout(t *testing.T) {
	root := repoRoot(t)
	names, err := filepath.Glob(filepath.Join(root, "keys", "release", "*.pem"))
	if err != nil || len(names) == 0 {
		t.Fatalf("no release keys in the checkout: %v", err)
	}
	embedded := TrustedKeyNames()
	for _, f := range names {
		raw, err := os.ReadFile(f)
		if err != nil {
			t.Fatal(err)
		}
		id, err := KeyIDOfPEM(raw)
		if err != nil {
			t.Fatalf("%s: %v", f, err)
		}
		if _, ok := embedded[id]; !ok {
			t.Errorf("%s (key id %s) is in the checkout but not in the copy the Manager embeds, "+
				"so the tab would call its signatures other-key: copy it into "+
				"internal/firmware/trusted_keys/", filepath.Base(f), id)
		}
		cp, err := os.ReadFile(filepath.Join("trusted_keys", filepath.Base(f)))
		if err != nil {
			t.Errorf("trusted_keys/%s: %v", filepath.Base(f), err)
			continue
		}
		if !bytes.Equal(cp, raw) {
			t.Errorf("trusted_keys/%s is not the checkout's key: copy it from keys/release", filepath.Base(f))
		}
	}
}

// TestShippedBundleIsSignedWithTheReleaseKey is A19.1: the firmware the Manager carries
// reads as signed with the release key, and names the right one.
//
// Only a release build embeds a release-signed bundle (the sign-embeds job's): the release
// workflow runs the suite with ORB_RELEASE_SIGNED=1, which makes an unsigned bundle a failure
// here; any other build embeds its own unsigned firmware, and the test says so and skips.
func TestShippedBundleIsSignedWithTheReleaseKey(t *testing.T) {
	b, err := BuiltIn()
	if err != nil {
		t.Fatal(err)
	}
	app := b.AppImage()
	if os.Getenv("ORB_RELEASE_SIGNED") != "1" && SignatureOfAppImage(app).State != SigRelease {
		t.Skip("the built-in bundle is this build's own unsigned firmware; ORB_RELEASE_SIGNED=1 (a release build) requires the release signature")
	}
	v := SignatureOfAppImage(app)
	if v.State != SigRelease {
		t.Errorf("the shipped bundle reads %q: A19.1 wants it signed with the release key", v.State)
	}
	if v.Key != release2026KeyID {
		t.Errorf("key = %s, want %s", v.Key, release2026KeyID)
	}
	if name := TrustedKeyNames()[v.Key]; name != "release-2026" {
		t.Errorf("the key the bundle is signed with is named %q, want release-2026", name)
	}
}

// TestSignatureOfHostileImages is A19.2: what each kind of bad sector reads as.
func TestSignatureOfHostileImages(t *testing.T) {
	app := shippedApp(t)
	other := mustKey(t, filepath.Join(repoRoot(t), "tests", "fixtures", "keys", "private",
		"TEST-ONLY-untrusted-release.pem"))

	signed := signImage(t, app, other) // a bundle signed by a key no orb trusts
	// Cut into the sector, not the whole sector off: a sector that is absent entirely
	// is a different row of the table, and reads unsigned.
	truncated := append([]byte{}, signed[:len(signed)-1024]...)

	tests := []struct {
		name string
		app  []byte
		want SigVerdict
	}{
		{"a bundle signed by a fresh key", signed,
			SigVerdict{State: SigOtherKey, Key: other.id}},
		{"a truncated sector", truncated, SigVerdict{State: SigDamaged}},
		{"a zeroed sector", zeroedSector(app), SigVerdict{State: SigUnsigned}},
		{"a sector whose digest field was edited", editedDigest(t, app),
			SigVerdict{State: SigDamaged, Key: shippedKeyID(t)}},
	}
	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got := SignatureOfAppImage(tc.app)
			if got.State != tc.want.State {
				t.Fatalf("state = %q, want %q", got.State, tc.want.State)
			}
			if tc.want.Key != "" && got.Key != tc.want.Key {
				t.Errorf("key = %s, want %s", got.Key, tc.want.Key)
			}
		})
	}
}

// TestSignatureOfUntouchedImage covers the ways an image arrives with no sector at all,
// which the tab must not confuse with a broken one.
func TestSignatureOfUntouchedImage(t *testing.T) {
	app := shippedApp(t)
	off, err := espImageLen(app)
	if err != nil {
		t.Fatal(err)
	}
	if len(app) != off+sigSector {
		t.Fatalf("the shipped app is %d bytes: the test expects an image of %d plus a sector", len(app), off)
	}
	t.Run("no sector appended", func(t *testing.T) {
		if v := SignatureOfAppImage(app[:off]); v.State != SigUnsigned {
			t.Errorf("state = %q, want unsigned", v.State)
		}
	})
	t.Run("a blank flash where the sector would be", func(t *testing.T) {
		padded := append(append([]byte{}, app[:off]...), bytes.Repeat([]byte{0xFF}, sigSector)...)
		if v := SignatureOfAppImage(padded); v.State != SigUnsigned {
			t.Errorf("state = %q, want unsigned", v.State)
		}
	})
	t.Run("not an image at all", func(t *testing.T) {
		if v := SignatureOfAppImage([]byte("not an image, not a header")); v.State != SigDamaged {
			t.Errorf("state = %q, want damaged: a file we cannot walk is not evidence of nothing", v.State)
		}
	})
	t.Run("a sector on its own cannot claim a release signature", func(t *testing.T) {
		// The upload path hands us a whole file, but a lone sector proves only that
		// some image was signed with this key, not that it is the one in front of us.
		v := SignatureOfSector(app[len(app)-sigSector:])
		if v.State == SigRelease {
			t.Errorf("state = %q for a sector without its image", v.State)
		}
	})
}

func shippedApp(t *testing.T) []byte {
	t.Helper()
	b, err := BuiltIn()
	if err != nil {
		t.Fatal(err)
	}
	app := b.AppImage()
	if len(app) == 0 {
		t.Fatal("the built-in bundle has no app image")
	}
	if SignatureOfAppImage(app).State == SigRelease {
		return app
	}
	// A dev or CI build embeds this run's own, unsigned firmware (the release flow commits no
	// bundle, docs/specs/release-flow-design.md §4): the hostile cases below need a release
	// signature to break, so the app gets one from a TEST-ONLY key that is trusted for the
	// length of the test (release-b: TestSwappedSectorIsNotAResigning trusts release-a itself).
	key := mustKey(t, filepath.Join(repoRoot(t), "tests", "fixtures", "keys", "private",
		"TEST-ONLY-release-b.pem"))
	if _, ok := trustedKeyIDs[key.id]; !ok {
		t.Cleanup(trustKeyForTest(t, key.id))
	}
	return signImage(t, app, key)
}

// shippedKeyID is the key id the shipped app's release signature names: release-2026's on a
// release build, the TEST-ONLY stand-in's otherwise (shippedApp).
func shippedKeyID(t *testing.T) string {
	t.Helper()
	return SignatureOfAppImage(shippedApp(t)).Key
}

// testKey is a private key from the fixture directory, with the key id its public half
// carries — the string the tab prints.
type testKey struct {
	priv *rsa.PrivateKey
	id   string
}

func mustKey(t *testing.T, path string) testKey {
	t.Helper()
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatalf("no fixture key: %v", err)
	}
	blk, _ := pem.Decode(raw)
	if blk == nil {
		t.Fatalf("%s is not PEM", path)
	}
	parsed, err := x509.ParsePKCS8PrivateKey(blk.Bytes)
	if err != nil {
		t.Fatalf("%s: %v", path, err)
	}
	rsaKey, ok := parsed.(*rsa.PrivateKey)
	if !ok {
		t.Fatalf("%s is not an RSA key", path)
	}
	if n := rsaKey.N.BitLen(); n != 3072 {
		t.Fatalf("%s is RSA-%d: an SBv2 firmware signature is RSA-3072", path, n)
	}
	spki, err := x509.MarshalPKIXPublicKey(&rsaKey.PublicKey)
	if err != nil {
		t.Fatal(err)
	}
	sum := sha256.Sum256(spki)
	return testKey{priv: rsaKey, id: hexOf(sum[:])}
}

// signImage puts a real SBv2 sector on the end of an app image with key, the way
// `orbsign.py sign` does: the digest field holds SHA-256 of the aligned image, the block
// is written little-endian, and the same block fills all three slots of an erased sector.
func signImage(t *testing.T, app []byte, key testKey) []byte {
	t.Helper()
	off, err := espImageLen(app)
	if err != nil {
		t.Fatal(err)
	}
	signed := (off + sigSector - 1) &^ (sigSector - 1)
	image := append(append([]byte{}, app[:off]...), bytes.Repeat([]byte{0xFF}, signed-off)...)
	digest := sha256.Sum256(image[:signed])
	// crypto/rsa is given the digest and told which hash produced it, which is what
	// a prehash signature is; the salt is the 32 bytes docs/signing.md §2 fixes.
	sig, err := rsa.SignPSS(rand.Reader, key.priv, crypto.SHA256, digest[:],
		&rsa.PSSOptions{SaltLength: sha256.Size})
	if err != nil {
		t.Fatal(err)
	}
	return append(image, signSector(digest[:], key.priv, sig)...)
}

// signSector builds the 4096-byte sector around a signature the caller produced, so a
// test can also build a block whose fields are individually wrong.
func signSector(digest []byte, priv *rsa.PrivateKey, sig []byte) []byte {
	sector := bytes.Repeat([]byte{0xFF}, sigSector)
	one := big.NewInt(1)
	n := priv.N
	rinv := new(big.Int).Exp(new(big.Int).Lsh(one, 3072), big.NewInt(2), n)
	b32 := new(big.Int).Lsh(one, 32)
	mdash := new(big.Int).Mod(new(big.Int).Neg(new(big.Int).ModInverse(n, b32)), b32)
	for i := 0; i < sigBlocks; i++ {
		blk := make([]byte, sigBlockSize)
		blk[sigMagicOff] = sbMagic
		blk[sigVersionOff] = sbVersionRSA
		copy(blk[sigDigestOff:], digest)
		copy(blk[sigNOff:sigNOff+384], leBytes(n, 384))
		binary.LittleEndian.PutUint32(blk[sigEOff:], uint32(priv.E))
		copy(blk[sigRinvOff:sigRinvOff+384], leBytes(rinv, 384))
		binary.LittleEndian.PutUint32(blk[sigMDashOff:], uint32(mdash.Int64()))
		copy(blk[sigSigOff:sigSigOff+384], leBytes(new(big.Int).SetBytes(sig), 384))
		binary.LittleEndian.PutUint32(blk[sigBlockCRC:], crc32.ChecksumIEEE(blk[:sigBlockCRC]))
		copy(sector[i*sigBlockSize:], blk) // the rest of the slot stays erased
	}
	return sector
}

// leBytes is a big integer in fixed-width little-endian, the order espsecure writes.
func leBytes(v *big.Int, width int) []byte {
	out := make([]byte, width)
	raw := v.Bytes()
	for i := range raw {
		out[i] = raw[len(raw)-1-i]
	}
	return out
}

// zeroedSector returns the shipped image with its signature sector wiped to zeros: a
// partition that was erased and never signed into.
func zeroedSector(app []byte) []byte {
	out := append([]byte{}, app...)
	copy(out[len(out)-sigSector:], bytes.Repeat([]byte{0x00}, sigSector))
	return out
}

// editedDigest returns the shipped image with one byte of each block's digest field
// flipped and the block's CRC recomputed over the edit, so what fails is the digest
// itself and not the checksum that covers it.
func editedDigest(t *testing.T, app []byte) []byte {
	return patchSector(t, app, func(blk []byte) { blk[sigDigestOff+20] ^= 0x01 }, true)
}

// TestSignatureOfOtherDamage holds the refusals the spec's four rows do not name but the
// same rules produce: a block that does not add up, a signature that does not verify
// under a trusted key's name, and a block of a key type no orb takes for firmware.
func TestSignatureOfOtherDamage(t *testing.T) {
	tests := []struct {
		name string
		app  []byte
		want SigVerdict
	}{
		{"a block whose CRC no longer covers its bytes", brokenCRC(t, shippedApp(t)),
			SigVerdict{State: SigDamaged}},
		{"a forged signature under the release key's name", forgedSig(t, shippedApp(t)),
			SigVerdict{State: SigDamaged, Key: shippedKeyID(t)}},
		{"a block of another key type", foreignBlock(t, shippedApp(t)),
			SigVerdict{State: SigOtherKey}},
		{"a block claiming a firmware key with the wrong exponent", foreignExponent(t, shippedApp(t)),
			SigVerdict{State: SigOtherKey}},
	}
	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got := SignatureOfAppImage(tc.app)
			if got.State != tc.want.State {
				t.Fatalf("state = %q, want %q", got.State, tc.want.State)
			}
			if got.Key != tc.want.Key {
				// Strict both ways: a verdict that was told to name no key must not
				// print an id, or the refusal of a malformed block would dress its
				// computed string up as the fact the refusal said we cannot have.
				t.Errorf("key = %q, want %q", got.Key, tc.want.Key)
			}
		})
	}
}

// brokenCRC returns the shipped image with the blocks intact and their CRCs wrong: the
// sector was written into flash that was not erased, or the file was cut and rejoined.
func brokenCRC(t *testing.T, app []byte) []byte {
	return patchSector(t, app, func(blk []byte) { blk[sigDigestOff] ^= 0x01 }, false)
}

// forgedSig keeps the digest field truthful and breaks the signature under it, with the
// CRC recomputed: the block still names the release key, and it does not carry the
// release key's word about this image.
func forgedSig(t *testing.T, app []byte) []byte {
	return patchSector(t, app, func(blk []byte) { blk[sigSigOff+100] ^= 0xFF }, true)
}

// foreignBlock is a sector whose blocks are well-formed SBv2 but of a key type no orb
// trusts for firmware — the v1 ECDSA block docs/signing.md §2 refuses: signed, not with
// anything that boots, and with no RSA key to print an id for.
func foreignBlock(t *testing.T, app []byte) []byte {
	return patchSector(t, app, func(blk []byte) { blk[sigVersionOff] = 0x01 }, true)
}

// foreignExponent keeps the block a well-formed v2 RSA block and breaks the one field
// the key-shape rule reads: the public exponent. SBv2 firmware keys are RSA-3072 with
// e=65537, and an id computed from a (n, e=3) pair would be a fact about a key no orb
// could ever hold, so the refusal must come without one.
func foreignExponent(t *testing.T, app []byte) []byte {
	return patchSector(t, app, func(blk []byte) {
		blk[sigEOff], blk[sigEOff+1], blk[sigEOff+2], blk[sigEOff+3] = 3, 0, 0, 0
	}, true)
}

// releaseKey is the private half of a key the fixtures sign with. There is no release
// private key in this checkout and none is wanted: the fixtures that need to be trusted
// by the code under test say so themselves, below.
func releaseKey(t *testing.T) testKey {
	return mustKey(t, filepath.Join(repoRoot(t), "tests", "fixtures", "keys", "private",
		"TEST-ONLY-release-a.pem"))
}

// TestSwappedSectorIsNotAResigning is the one hostile case nothing else catches: a real
// sector, signed by a key the hub trusts, lifted off a different image. The block
// verifies over the digest it names, so only comparing that digest with the bytes in
// front of us says "this signature is not about this file". The fixture trusts its own
// signing key for the length of the test, which an internal test may do and nothing else
// can: the release private keys are not in this checkout.
func TestSwappedSectorIsNotAResigning(t *testing.T) {
	key := releaseKey(t)
	restore := trustKeyForTest(t, key.id)
	defer restore()

	app := shippedApp(t)
	edited := append([]byte{}, app...)
	edited[len(edited)/2] ^= 0x20 // a different build, the same length
	forged := signImage(t, edited, key)
	v := SignatureOfAppImage(forged)
	if v.State != SigRelease {
		t.Fatalf("the fixture does not read as a release signature: %q", v.State)
	}
	// Now the same sector, on the image it did not sign.
	out := append([]byte{}, app...)
	copy(out[len(out)-sigSector:], forged[len(forged)-sigSector:])
	v = SignatureOfAppImage(out)
	if v.State != SigDamaged {
		t.Errorf("state = %q, want damaged: the sector signs another image", v.State)
	}
	if v.Key != key.id {
		t.Errorf("key = %s, want the key the block names so the line can say whose signature it is", v.Key)
	}
}

// trustKeyForTest adds id to the set of keys this package trusts and returns the function
// that takes it back out.
func trustKeyForTest(t *testing.T, id string) func() {
	t.Helper()
	if _, ok := trustedKeyIDs[id]; ok {
		t.Fatalf("the fixture key %s is already trusted in production", id)
	}
	trustedKeyIDs[id] = "test-only"
	return func() { delete(trustedKeyIDs, id) }
}

// patchSector rebuilds a sector over the same image with each block edited by f, and
// with the CRC recomputed when reseal is set. The blocks are rebuilt rather than poked
// in place so a fixture is a file a signer could have written, not a pile of bytes.
func patchSector(t *testing.T, app []byte, f func(blk []byte), reseal bool) []byte {
	t.Helper()
	out := append([]byte{}, app...)
	for i := 0; i < sigBlocks; i++ {
		blk := out[len(out)-sigSector+i*sigBlockSize:]
		f(blk)
		if reseal {
			binary.LittleEndian.PutUint32(blk[sigBlockCRC:], crc32.ChecksumIEEE(blk[:sigBlockCRC]))
		}
	}
	return out
}
