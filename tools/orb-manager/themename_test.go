package main

// S3b's name rules, moved out of sitelimits.go by SA1 step 3 (see themename.go). The rule stays
// because the doors that stay — a design save, an editor's keep — are the ones that ask it: a
// name reaches the orb's display and the library's file system, and the characters that would go
// wrong there have nothing to do with where the design came from.
//
// The shared form is pinned here for the reason SA1 keeps it at all: a design downloaded from
// the site is called "<name> by @<handle>", and step 5 brings one of those in by hand.

import (
	"strings"
	"testing"
)

func TestCheckThemeNameBasicCharacters(t *testing.T) {
	for _, n := range []string{
		"Grand Prix", "grand-prix", "Grand_Prix.2", "a", "7", "Sub Dial 01",
		"Grand Prix by @greg", "a by @abc", "z by @" + strings.Repeat("x", 24),
		// A downloaded design's own name, exactly as its file spells it.
		"Aurora by @zion",
	} {
		got, err := checkThemeName(n)
		if err != nil || got != n {
			t.Errorf("checkThemeName(%q) = %q, %v; want kept as written", n, got, err)
		}
	}
}

func TestCheckThemeNameRefusesBeyondTheBasics(t *testing.T) {
	for _, n := range []string{
		// Two of these are spelled with an escape on purpose: a no-break space and a
		// zero-width space look exactly like a legal name in a source listing, and the
		// whole point of the rule is that they are not the characters they appear to be.
		"Big—Sub", "Grüezi", "dial\u00a0one", "a/b", "sub#", "a@b", "zero\u200bwidth", "big<sub>",
		"tab\there", "newline\nhere", "Grand Prix by @Greg", "Grand Prix by @g", "Grand Prix by @greg!",
		" by @greg", "Grand Prix by @", "Grand Prix by @@greg",
		// The shared form both ways round: a handle with nothing before it, and a name
		// with nothing after it, are neither of them a name the site would have written.
		"Aurora by @", " by @zion",
	} {
		if got, err := checkThemeName(n); err == nil {
			t.Errorf("checkThemeName(%q) = %q, %v; want a refusal", n, got, err)
		}
	}
}

func TestCheckThemeNameTrimsAndRefusesEmpty(t *testing.T) {
	if got, err := checkThemeName("  Grand Prix  "); err != nil || got != "Grand Prix" {
		t.Errorf("checkThemeName(±space) = %q, %v; want %q", got, err, "Grand Prix")
	}
	if _, err := checkThemeName("   "); err == nil || err.Error() != "a design needs a name" {
		t.Errorf("empty name = %v; want the empty sentence", err)
	}
	if _, err := checkThemeName("Big—Sub"); err == nil || err.Error() != themeNameRefusalChars {
		t.Errorf("checkThemeName(Big—Sub) = %v; want the character sentence", err)
	}
}

// TestThemeNameAcceptsARealTitleRefusesJunkAndTruncates is the one-pass read of the rule, and it
// pins the third word honestly: checkThemeName TRIMS a name and never truncates one. Nothing in
// SA1's surviving doors shortens a name — the length bounds are the theme container's and the
// design's own, and a rule that quietly cut a name here would file a draft under a title nobody
// typed. So the third thing this checks is that a long legal name comes back whole.
func TestThemeNameAcceptsARealTitleRefusesJunkAndTruncates(t *testing.T) {
	long := strings.Repeat("Sub ", 40) // 160 characters, no rule of this file's about length
	if got, err := checkThemeName(long); err != nil || got != strings.TrimSpace(long) {
		t.Errorf("a long legal name = %q, %v; want it whole but trimmed, %d characters",
			got, err, len(strings.TrimSpace(long)))
	}
	for _, raw := range []string{"  Grand Prix  ", "\tAurora\n"} {
		want := strings.TrimSpace(raw)
		if got, err := checkThemeName(raw); err != nil || got != want {
			t.Errorf("checkThemeName(%q) = %q, %v; want %q", raw, got, err, want)
		}
	}
	for _, junk := range []string{"", "   ", "emoji \U0001f600", "a\bnul", "Aurora by @Zion", "Aurora by @zz"} {
		if got, err := checkThemeName(junk); err == nil {
			t.Errorf("checkThemeName(%q) = %q, %v; want a refusal", junk, got, err)
		}
	}
}

func TestThemeNameOKReadsBothForms(t *testing.T) {
	for _, n := range []string{"Aurora", "Aurora by @zion"} {
		if !themeNameOK(n) {
			t.Errorf("themeNameOK(%q) = false, want a name a design may carry", n)
		}
	}
	// The separator is legal only between a legal name and a legal handle, and only the
	// first one splits: a handle holding a space is not a handle.
	for _, n := range []string{" by @zion", "Aurora by @", "Aurora by @Zion", "by @ by @zion"} {
		if themeNameOK(n) {
			t.Errorf("themeNameOK(%q) = true, want a refusal", n)
		}
	}
}
