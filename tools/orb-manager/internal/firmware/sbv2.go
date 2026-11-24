package firmware

// Reading what an image is signed with (spec BF19).
//
// The Manager has always shown the file it carries and never whether an orb would
// accept it. The firmware's own boot contract (docs/signing.md §2) is that an image is
// trusted when its SBv2 signature sector carries a block whose public key digests to
// one of the release keys. That reading was only ever made by tools/orbsign.py at
// release time, so the firmware tab could not tell a signed build from an unsigned one.
// This is the same reading, in Go, over the bytes the panel is describing.
//
// The verdicts, in the words `/api/build` returns:
//
//	release     a block signed by a release key, verified — the orb boots it
//	other-key   blocks are present but none is a release key — USB only
//	unsigned    no signature sector at all
//	damaged     a sector is there but does not read: bad CRC, wrong length, the
//	            digest field not the digest of this image
//
// `key` is the key id: lowercase hex SHA-256 of the DER SubjectPublicKeyInfo of the
// block's public key — the same id tools/orbsign.py prints and the name of the PEM in
// keys/release. The rules follow docs/signing.md §2, kept in step with fw_check in
// tools/orbsign.py and fw_check_unlocked in main/sign/orb_sig.c. Where this is stricter
// than the panel needs and looser than an orb is: a block naming a key we do not trust
// is reported, not verified (we have nothing to check its signature against, and an orb
// would refuse it anyway), while a block naming a release key is fully verified before
// the tab is allowed to say *signed with the release key*.

import (
	"bytes"
	"crypto"
	"crypto/rsa"
	"crypto/sha256"
	"crypto/x509"
	"embed"
	"encoding/binary"
	"encoding/hex"
	"encoding/pem"
	"errors"
	"hash/crc32"
	"math/big"
	"strings"
)

//go:embed trusted_keys/*.pem
var trustedReleaseKeys embed.FS

const (
	sigSector    = 4096 // the flash page a signature sector occupies
	sigBlockSize = 1216 // one SBv2 RSA block inside it; there are three
	sigBlocks    = 3    // redundancy: any one intact block settles it
	sigBlockCRC  = 1196 // the CRC32 at 1196 covers blk[:1196]

	sigMagicOff   = 0   // u8 0xE7
	sigVersionOff = 1   // u8 0x02 for RSA-PSS-SHA256
	sigDigestOff  = 4   // 32 bytes: the prehash the signature runs over
	sigNOff       = 36  // 384 bytes, little-endian
	sigEOff       = 420 // u32, little-endian
	sigRinvOff    = 424 // 384 bytes: R^2 mod n, written by the signer, not read here
	sigMDashOff   = 808 // u32, little-endian: the Montgomery constant, likewise
	sigSigOff     = 812 // 384 bytes, little-endian

	sbMagic      = 0xE7
	sbVersionRSA = 0x02
	espImgMagic  = 0xE9
	espMaxSegs   = 16
)

// Signature states, as they travel in the `/api/build` payload.
const (
	SigRelease  = "release"
	SigOtherKey = "other-key"
	SigUnsigned = "unsigned"
	SigDamaged  = "damaged"
)

// SigVerdict is what reading the signature sector came to. Key is the key id of the
// block the verdict is about: the release key that signed the image, the non-release key
// that claims to, or "" when no block names a key worth showing.
type SigVerdict struct {
	State string
	Key   string
}

var (
	errNotPublicKey = errors.New("not a public key")
	errShortImage   = errors.New("too short to hold an image header")
	errNotImage     = errors.New("not an ESP image")
	errRunsOff      = errors.New("a segment runs past the end of the file")
)

// trustedKeyIDs are the ids of the bundled public halves of the release signing keys —
// the same files tools/orbsign.py checks a release against, embedded so the Manager
// binary carries the answer instead of needing a checkout. TestTrustedKeysMatchCheckout
// fails if the copy under trusted_keys/ ever stops matching keys/release.
var trustedKeyIDs = func() map[string]string {
	out := map[string]string{}
	entries, err := trustedReleaseKeys.ReadDir("trusted_keys")
	if err != nil {
		panic("firmware: the embedded release keys are missing: " + err.Error())
	}
	for _, e := range entries {
		raw, err := trustedReleaseKeys.ReadFile("trusted_keys/" + e.Name())
		if err != nil {
			panic("firmware: cannot read " + e.Name() + ": " + err.Error())
		}
		id, err := KeyIDOfPEM(raw)
		if err != nil {
			panic("firmware: " + e.Name() + ": " + err.Error())
		}
		out[id] = strings.TrimSuffix(e.Name(), ".pem")
	}
	if len(out) == 0 {
		panic("firmware: no embedded release key")
	}
	return out
}()

// TrustedKeyNames maps key id -> the name of the embedded release public key that
// carries it, for a line that wants to say which key of the rotation signed.
func TrustedKeyNames() map[string]string {
	out := make(map[string]string, len(trustedKeyIDs))
	for k, v := range trustedKeyIDs {
		out[k] = v
	}
	return out
}

// KeyIDOfPEM is the id tools/orbsign.py prints: lowercase hex SHA-256 of the DER
// SubjectPublicKeyInfo, whatever order the PEM's lines happen to be in.
func KeyIDOfPEM(raw []byte) (string, error) {
	blk, _ := pem.Decode(raw)
	if blk == nil || blk.Type != "PUBLIC KEY" {
		return "", errNotPublicKey
	}
	k, err := x509.ParsePKIXPublicKey(blk.Bytes)
	if err != nil {
		return "", err
	}
	der, err := x509.MarshalPKIXPublicKey(k)
	if err != nil {
		return "", err
	}
	sum := sha256.Sum256(der)
	return hexOf(sum[:]), nil
}

// hexOf is the lowercase hex of a digest — the form a key id travels in.
func hexOf(b []byte) string { return hex.EncodeToString(b) }

// Signature reads the SBv2 sector of the firmware in this bundle, in whatever shape the
// bundle carries it. It is the answer the firmware tab shows, and the answer a hub with
// no bundle at all gives is unsigned: nothing to flash, nothing signed.
func (b *Bundle) Signature() SigVerdict {
	if b == nil {
		return SigVerdict{State: SigUnsigned}
	}
	if app := b.AppImage(); len(app) > 0 {
		return SignatureOfAppImage(app)
	}
	// A merged image carries the app at the ota_0 slot of its own body. AppImage
	// refuses to slice it out for an OTA on the grounds that it would be trusting a
	// layout no manifest names — a label can read that layout, because the worst it
	// can get wrong is showing a line that says it could not read the file.
	for _, im := range b.Images {
		if im.Offset != 0 || len(im.Data) <= mergedAppOffset {
			continue
		}
		return SignatureOfAppImage(im.Data[mergedAppOffset:])
	}
	return SigVerdict{State: SigUnsigned}
}

// mergedAppOffset is the ota_0 slot inside a whole-flash image, from partitions.csv.
const mergedAppOffset = 0x20000

// SignatureOfAppImage reads the signature sector of an app image. app is gorb-os.bin on
// its own or the fused merged image a release asset carries: the sector always sits on
// the page after the app payload ends, wherever that is, so both read the same way.
func SignatureOfAppImage(app []byte) SigVerdict {
	length, err := espImageLen(app)
	if err != nil {
		// Not a walkable image. Guessing "no sector" here is how a torn file reads
		// as unsigned and gets offered to an orb, so it is damaged until proven
		// otherwise.
		return SigVerdict{State: SigDamaged}
	}
	signed := (length + sigSector - 1) &^ (sigSector - 1)
	switch {
	case len(app) == length:
		// The image stops where the payload stops: no sector was ever appended.
		return SigVerdict{State: SigUnsigned}
	case len(app) == signed && allSame(app[length:], 0xFF):
		// Padded to the sector's page, and the page is blank flash.
		return SigVerdict{State: SigUnsigned}
	case len(app) != signed+sigSector:
		// Some other size than an image plus a sector: fw_check calls this
		// malformed, and reading a sector at the wrong offset proves nothing.
		return SigVerdict{State: SigDamaged}
	}
	digest := sha256.Sum256(app[:signed])
	return signatureOfSector(app[signed:signed+sigSector], digest[:])
}

// SignatureOfSector classifies one 4096-byte signature sector whose image digest the
// caller does not have — the structural reading only. A digest field that is not the
// digest of the bytes in front of us is invisible here, so a caller holding the whole
// image must use SignatureOfAppImage; this is for showing a sector on its own.
func SignatureOfSector(sec []byte) SigVerdict {
	return signatureOfSector(sec, nil)
}

// signatureOfSector is §2 over one sector. imageDigest is sha256 of the aligned image
// the sector signs, or nil when the caller cannot know it.
func signatureOfSector(sec []byte, imageDigest []byte) SigVerdict {
	if len(sec) != sigSector {
		return SigVerdict{State: SigDamaged}
	}
	if allSame(sec, 0xFF) {
		return SigVerdict{State: SigUnsigned} // erased flash: nothing written
	}
	other := ""      // a block that reads, naming a key we do not trust
	foreign := false // a block that is a block, but not one this orb could take
	for i := 0; i < sigBlocks; i++ {
		blk := sec[i*sigBlockSize : (i+1)*sigBlockSize]
		key, why := readBlock(blk)
		switch why {
		case blockAbsent:
			continue
		case blockBadCRC:
			// A block that is there and does not add up. fw_check stops here
			// rather than falling through to the next slot, and so do we: an orb
			// refuses this image, and "unsigned" would hide that it is broken.
			return SigVerdict{State: SigDamaged}
		case blockForeign:
			// A real block from a key type or key size no orb can trust for
			// firmware. fw_check counts that as a signature it will not take.
			foreign = true
			continue
		case blockKeyDamaged:
			return SigVerdict{State: SigDamaged}
		}
		if _, trusted := trustedKeyIDs[key]; !trusted {
			// We have nothing to verify this against, and an orb would refuse it
			// whatever the signature says.
			if other == "" {
				other = key
			}
			continue
		}
		// A release key's block: check it signs this image, and that the signature
		// is real, before the tab is allowed to say it is signed with the release
		// key. fw_check calls either failure tampered; the user's word is damaged.
		if v := verifyReleaseBlock(blk, key, imageDigest); v.State != "" {
			return v
		}
		return SigVerdict{State: SigRelease, Key: key}
	}
	if other != "" {
		return SigVerdict{State: SigOtherKey, Key: other}
	}
	if foreign {
		// fw_check's untrusted, with no key id to name: signed, just not by anyone
		// this orb will boot.
		return SigVerdict{State: SigOtherKey}
	}
	// No block in any slot. The sector holds something, so the image was built with
	// one and the slots were never written. USB only, as fw_check words it.
	return SigVerdict{State: SigUnsigned}
}

// verifyReleaseBlock checks a block that names a trusted release key against the image
// in front of us. The empty verdict means it holds.
func verifyReleaseBlock(blk []byte, key string, imageDigest []byte) SigVerdict {
	// The block's digest field is the SHA-256 the PSS signature runs over — the same
	// 32 bytes docs/signing.md §2 puts there and orb_sig_unlocked compares against the
	// hash it computes of the flash page.
	blockDigest := blk[sigDigestOff : sigDigestOff+32]
	if imageDigest != nil && !bytes.Equal(blockDigest, imageDigest) {
		// The sector signs a different image than the one we are looking at: the
		// digest field was edited, or the sector was moved.
		return SigVerdict{State: SigDamaged, Key: key}
	}
	if imageDigest == nil {
		// Structural only, and we cannot claim a release signature for a sector we
		// cannot tie to an image.
		return SigVerdict{State: SigOtherKey, Key: key}
	}
	pub, err := x509.ParsePKIXPublicKey(spkiRSA(blk))
	if err != nil {
		return SigVerdict{State: SigDamaged, Key: key}
	}
	rsaPub, ok := pub.(*rsa.PublicKey)
	if !ok {
		return SigVerdict{State: SigDamaged, Key: key}
	}
	sig := leToBE(blk[sigSigOff : sigSigOff+384])
	// crypto/rsa is handed the digest, not the bytes it came from, which is exactly
	// what a prehash signature is; the salt is the 32 bytes docs/signing.md §2 fixes.
	if err := rsa.VerifyPSS(rsaPub, crypto.SHA256, blockDigest, sig,
		&rsa.PSSOptions{SaltLength: sha256.Size}); err != nil {
		return SigVerdict{State: SigDamaged, Key: key}
	}
	return SigVerdict{}
}

// How one block read.
const (
	blockAbsent     = "absent" // no block in this slot
	blockOK         = ""       // a block that reads
	blockBadCRC     = "crc"
	blockForeign    = "foreign" // a block, but not an RSA-3072 e=65537 one
	blockKeyDamaged = "key"
)

// readBlock reports the key id of one SBv2 block and how it read. An absent slot is not
// damage: the redundancy means two of the three can be unwritten and the image is fine.
func readBlock(blk []byte) (key, why string) {
	if blk[sigMagicOff] != sbMagic {
		return "", blockAbsent // never written, or written in another layout
	}
	if binary.LittleEndian.Uint32(blk[sigBlockCRC:]) != crc32.ChecksumIEEE(blk[:sigBlockCRC]) {
		// Checksum first, as fw_check does: what a damaged block claims to name is
		// not worth reporting as fact.
		return "", blockBadCRC
	}
	if blk[sigVersionOff] != sbVersionRSA {
		return "", blockForeign // some other key type
	}
	e := binary.LittleEndian.Uint32(blk[sigEOff:])
	n := new(big.Int).SetBytes(leToBE(blk[sigNOff : sigNOff+384]))
	if e != 65537 || n.BitLen() != 3072 {
		// Not a key an orb could ever trust; fw_check checks nothing more of it.
		return "", blockForeign
	}
	der, err := x509.MarshalPKIXPublicKey(&rsa.PublicKey{N: n, E: int(e)})
	if err != nil {
		return "", blockKeyDamaged
	}
	sum := sha256.Sum256(der)
	return hexOf(sum[:]), blockOK
}

// spkiRSA rebuilds the DER SubjectPublicKeyInfo of a block's own key, so a trusted PEM
// is compared with what the block actually says rather than with what its digest field
// claims.
func spkiRSA(blk []byte) []byte {
	e := binary.LittleEndian.Uint32(blk[sigEOff:])
	n := new(big.Int).SetBytes(leToBE(blk[sigNOff : sigNOff+384]))
	der, err := x509.MarshalPKIXPublicKey(&rsa.PublicKey{N: n, E: int(e)})
	if err != nil {
		return nil
	}
	return der
}

// leToBE reverses a fixed-width little-endian integer into the big-endian bytes the
// encoding tools use.
func leToBE(p []byte) []byte {
	out := make([]byte, len(p))
	for i := range p {
		out[i] = p[len(p)-1-i]
	}
	return out
}

func allSame(b []byte, v byte) bool {
	if len(b) == 0 {
		return false
	}
	for _, x := range b {
		if x != v {
			return false
		}
	}
	return true
}

// espImageLen is the app payload's length as the bootloader reads it — the same walk as
// orb_sig_fw_image_len and tools/orbsign.py's image_len, which is what decides where the
// signature sector belongs. Anything that is not a walkable ESP image is refused rather
// than guessed at.
func espImageLen(data []byte) (int, error) {
	if len(data) < 24 {
		return 0, errShortImage
	}
	if data[0] != espImgMagic {
		return 0, errNotImage
	}
	segs := int(data[1])
	if segs == 0 || segs > espMaxSegs {
		return 0, errNotImage
	}
	if data[23] > 1 {
		return 0, errNotImage
	}
	pos := 24
	for i := 0; i < segs; i++ {
		if len(data)-pos < 8 {
			return 0, errRunsOff
		}
		dlen := int(binary.LittleEndian.Uint32(data[pos+4:]))
		if dlen > len(data)-pos-8 {
			return 0, errRunsOff
		}
		pos += 8 + dlen
	}
	if data[23] == 1 {
		if len(data)-pos < 32 {
			return 0, errRunsOff
		}
		pos += 32
	}
	// The checksum byte, last, on a padded 16-byte line.
	pad := ((pos + 1 + 15) &^ 15) - pos
	if pad > len(data)-pos {
		return 0, errRunsOff
	}
	return pos + pad, nil
}
