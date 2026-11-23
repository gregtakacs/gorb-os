package firmware

import (
	"regexp"
	"strings"
)

// OrderVerdict is docs/signing.md §5's answer to one question — what does the
// incoming release do to the installed one — in the three words the orb itself
// uses. It is a smaller alphabet than Verdict on purpose: the orb's rule has no
// word for "upgrade by build timestamp" and no word for "same bytes", because
// neither is a fact a signature check can trust the sender about.
type OrderVerdict string

const (
	// OrderNewer: the incoming release outranks the installed one by
	// precedence, so the orb installs it without asking anyone.
	OrderNewer OrderVerdict = "newer"
	// OrderIdentical: the same stamp, byte for byte. Nobody installs this one,
	// not even under force: a rebuild of the running release is the push that
	// reboots an orb for nothing.
	OrderIdentical OrderVerdict = "identical"
	// OrderAsk: older, the same release built differently, or a stamp neither
	// side can parse. The act is possible, but it needs a human at the orb —
	// which is why this verdict, and only this verdict, is the one `force`
	// changes.
	OrderAsk OrderVerdict = "ask"
)

// ImageVersion reads the declared version stamp out of a raw app image — the
// string a running orb reports as its `fw` and as h_status's version, read from the
// esp_app_desc_t ESP-IDF stamps into the image rather than from the filename that
// describes it. ok is false when the blob carries no descriptor at all, which is the
// same fact the orb's orb_sig_fw_version reports when it refuses an upload with
// `not_an_image`: a body that is not an app image has no version to order against,
// and no push that reads no version may be staged.
//
// This is the exported half of the version gate: the fake orb reads an uploaded
// image with it, exactly as the hub's server reads its own bundle, so the two sides
// of k1-2's refusal cannot disagree about what the bytes said.
func ImageVersion(app []byte) (string, bool) {
	i, ok := findAppDesc(app)
	if !ok {
		return "", false
	}
	v := strings.TrimSpace(descriptorAt(app, i).Version)
	return v, v != ""
}

// Order is the same function as the orb's orb_version_order (main/sign/orb_version.c)
// and orbsign.py's ver_order, ported to the hub so the hub's server refuses in
// exactly the words the orb would (ruling 56). The three rules, in the orb's order:
//
//   - identical: byte-equal and non-empty. Byte-equal, not parsed-equal — a
//     pre-release tag or a commit suffix that precedence ignores is still a
//     different image, and "v1.2.3" versus "1.2.3" is a stamp nobody wrote twice.
//     An empty installed side is never identical to anything, not even to another
//     empty: that pair asks.
//   - newer: both sides parse as stamps and the incoming one has strictly higher
//     precedence. Build metadata (the commit, -dirty) never orders; it distinguishes.
//   - ask: everything else. Older asks; a differently-built same release asks; an
//     unparseable stamp asks. Guessing "newer" at an unparsed stamp would push a
//     working orb into a reboot on no evidence, and guessing "identical" at a
//     legacy git describe would hide the update that is really wanted.
//
// Parsing is the hub's ParseVersion, widened in exactly one place — see parseStamp,
// which is where the hub's stamp grammar and §5's differ and what that divergence
// is allowed to do. It stays ask-safe: the widening can settle a pair the orb
// installs as an upgrade, it can never talk the hub into a push the orb would ask
// about.
//
// The table both implementations are checked against is
// tests/fixtures/k1/version-order.json, shared with the orb's C driver and
// orbsign.py so no two readers of the order disagree (order_test.go runs it here,
// k1-6-verify.sh runs the same file through the C driver).
func Order(installed, incoming string) OrderVerdict {
	if installed != "" && installed == incoming {
		return OrderIdentical
	}
	iv, iok := parseStamp(installed)
	tv, tok := parseStamp(incoming)
	if iok && tok && iv.Compare(tv) < 0 {
		return OrderNewer
	}
	return OrderAsk
}

// buildMetaRe is §5's `+<build>`: semver build metadata, dot-separated identifiers
// of [0-9A-Za-z-], none empty — the same set orbsign.py's _VER_ALPHA and the orb's
// orb_version.c accept.
var buildMetaRe = regexp.MustCompile(`^[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*$`)

// parseStamp reads a §5 stamp through the hub's ParseVersion, and only when that
// refuses, once more with the `+<build>` tail cut. The one place the two grammars
// part: version.go's Commit group is the seven hex digits tools/orb_version.sh
// writes, while §5's metadata is any semver build string, so a hand-tagged dev
// image like v1.2.3+abc-dirty is firmware the orb parses and the hub's regex
// cannot name. §5 says that metadata never orders, so dropping it and parsing the
// release part is what the orb's parser does by ignoring the group, not a licence
// to invent a version. The fallback cannot turn the orb's ask into the hub's
// newer: what survives the cut is the part of the string both grammars already
// read the same way, and a tail that is not valid metadata at all is not cut.
func parseStamp(raw string) (Version, bool) {
	s := strings.TrimSpace(raw)
	if v, ok := ParseVersion(s); ok {
		return v, true
	}
	if i := strings.IndexByte(s, '+'); i >= 0 && buildMetaRe.MatchString(s[i+1:]) {
		return ParseVersion(s[:i])
	}
	return Version{}, false
}
