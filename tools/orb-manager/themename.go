package main

// S3b: the rule on a design's NAME, kept when SA1 step 3 took the rest of the site bounds out
// of the hub (it was sitelimits.go's).
//
// A design's name is shown back verbatim, is baked into a theme's orb name field and is
// the file an editor's draft lives under. Three places, three things that go wrong with
// the wrong characters in a name: a control character reaches the orb's display, a
// non-ASCII letter reaches the file system under a normalising unicode form and the
// draft and the theme are two files for one name, an emoji reaches all three and is a
// box on the card. So a new name is limited to the basic characters, everywhere a name
// is first chosen: a design save, and a keep.
// Names already in the library keep working under the old rules — open, list, forget and
// install all answer them — and a save that repeats a name exactly replaces what is
// under it, as it did.
//
// The shared form "<name> by @<handle>" stays legal here, and it has to: that is exactly
// what a design downloaded from the site is called, and step 5 imports one through the
// Themes tab's door. Nothing else about that site is spoken of any more.

import (
	"regexp"
	"strings"
)

// themeNameRe is S3b's character rule: letters, numbers, spaces, dots, underscores and
// dashes, and nothing else. A name must hold at least one of them; emptiness and leading
// and trailing space are the trimmer's and the empty refusal's business, not the rule's.
var themeNameRe = regexp.MustCompile(`^[A-Za-z0-9 ._-]+$`)

// themeNameRefusalChars is the sentence the character rule answers with, the allowed set
// written out because the rule refuses names the author can see are "letters".
const themeNameRefusalChars = "a design's name can use only letters (A–Z, a–z), numbers, spaces, dots, underscores and dashes"

// handleRe is the owner's handle inside a shared name: a lower-case word of
// 3 to 24 characters, the site's HANDLE_RE.
var handleRe = regexp.MustCompile(`^[a-z][a-z0-9_-]{2,23}$`)

// sharedNameSep is what a shared name puts between a theme's name and its author's handle.
const sharedNameSep = " by @"

// themeNameOK is S3b's character rule answering about a whole name, either form a name
// reaches the hub in: the plain name an editor's field holds, or the shared form
// "<name> by @<handle>" a bake carries after an import, whose separator is legal only
// with a legal name and a legal handle on its two sides.
func themeNameOK(n string) bool {
	if name, handle, found := strings.Cut(n, sharedNameSep); found {
		return name != "" && themeNameRe.MatchString(name) && handleRe.MatchString(handle)
	}
	return themeNameRe.MatchString(n)
}

// checkThemeName is S3b's rule for a name being chosen now: trimmed, not empty, and made
// only of the basic characters (or the shared form of them). It returns the name as it
// will be filed. It says nothing about length — a design's own 64-character bound still
// applies, and a downloaded theme's shared name carries the orb's 55-byte ceiling the
// container's own header check enforces.
func checkThemeName(raw string) (string, error) {
	n := strings.TrimSpace(raw)
	if n == "" {
		return "", refuse("hub.refuse.a-design-needs-a-name")
	}
	if !themeNameOK(n) {
		return "", refuse("hub.refuse.name-characters")
	}
	return n, nil
}
