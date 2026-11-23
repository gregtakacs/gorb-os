package orbnet

import (
	"bytes"
	"encoding/binary"
	"hash/crc32"
)

// The hub's read of an .orbapp's signature trailer (docs/signing.md §3), the frame only:
// whether a trailer is there and well formed. Which key a record names and whether the orb
// trusts that key is the orb's question (orb_sig_app_check), and the orb never lists its
// keys, so this reader cannot answer it. What it can say before a byte moves is the half
// that decides an install on its own: an UNSIGNED app is refused unless the orb is in
// developer mode, and a DAMAGED trailer is refused always (bench integration-9b F29: the
// Pair seed stored Skeleton and uploaded an unsigned clock that the orb then refused).
//
// tools/orbsign.py parse_app_trailer is the authority; the rules and their order are its.

// AppSig words, as orbsign.py's Verdict words.
const (
	AppSigUnsigned = "unsigned" // no trailer: the whole file is the body
	AppSigDamaged  = "damaged"  // the magic is there and the trailer is not one
	AppSigTrailer  = "trailer"  // a well-formed trailer; whether its key is trusted is the orb's
)

const (
	appSigMagic      = "ORBSIG01"
	appSigTrailerMin = 120  // header(4) + one P-256 record(36+64) + footer(16)
	appSigTrailerMax = 1700 // header(4) + four release records(4*420) + footer(16)
)

// AppSignature reads body's trailer frame and answers one AppSig word.
func AppSignature(body []byte) string {
	n := len(body)
	if n < 16 || !bytes.Equal(body[n-8:], []byte(appSigMagic)) {
		return AppSigUnsigned
	}
	blockLen := int(binary.LittleEndian.Uint32(body[n-16:]))
	crc := binary.LittleEndian.Uint32(body[n-12:])
	if blockLen < appSigTrailerMin || blockLen > appSigTrailerMax || blockLen >= n {
		return AppSigDamaged
	}
	tr := body[n-blockLen:]
	if crc32.ChecksumIEEE(tr[:len(tr)-16]) != crc {
		return AppSigDamaged
	}
	count := int(tr[0])
	if count < 1 || count > 4 || tr[1] != 0 || tr[2] != 0 || tr[3] != 0 {
		return AppSigDamaged
	}
	pos := 4
	for i := 0; i < count; i++ {
		if pos+36 > blockLen-16 {
			return AppSigDamaged
		}
		role, alg := tr[pos], tr[pos+1]
		sigLen := int(binary.LittleEndian.Uint16(tr[pos+2:]))
		if pos+36+sigLen > blockLen-16 {
			return AppSigDamaged
		}
		if !(role == 1 && alg == 1 && sigLen == 384) && !(role == 2 && alg == 2 && sigLen == 64) {
			return AppSigDamaged
		}
		pos += 36 + sigLen
	}
	if pos != blockLen-16 {
		return AppSigDamaged
	}
	return AppSigTrailer
}
