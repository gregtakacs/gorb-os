package main

import (
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"regexp"
	"sync"
)

// The hub's refusals as codes (clock-bench-phase1-design §4.2, P1-11c). A refusal the pages
// show answers {ok:false, error, code, vars}: code is a key of web/words.en.js (words:hub@en),
// vars its placeholders' values, and error the same sentence in English, read from that very
// entry, so a caller that only prints error reads what it always read and the pages draw the
// code through the words, in whatever language the page speaks. The English lives once, in the
// words file. Go's plain-text error pages (http.Error) stay plain pages, their sentence read from
// the same words (hubSay), and a streamed run's lines carry {code, vars} beside their English
// (sayFrame, installStep's and planStep's Code and Vars), so every sentence the hub writes for a
// person is an entry of the words.

// hubRefusal is an error that is a coded refusal.
type hubRefusal struct {
	Code string
	Vars map[string]any
}

func (r *hubRefusal) Error() string { return hubSentence(r.Code, r.Vars) }

// MarshalJSON writes a sentence as {code, vars}: a sentence riding inside another's vars (a
// stream line's reason, say) reaches the page as words too, and said() draws it there.
func (r *hubRefusal) MarshalJSON() ([]byte, error) {
	return json.Marshal(map[string]any{"code": r.Code, "vars": r.Vars})
}

// hubSay is a sentence's English from the hub's words, for an answer that stays plain text:
// Go's plain-text error pages (http.Error) and the English a frame carries beside its code.
func hubSay(code string, kv ...any) string { return refuse(code, kv...).Error() }

// sayFrame is a stream frame whose one sentence is words: {kind: the English, code, vars}. The
// page draws code and vars through the words (said(ev, kind)); a reader that is not a page, such
// as orbflash or a script, reads kind's English as it always did.
func sayFrame(kind, code string, kv ...any) map[string]any {
	r := refuse(code, kv...)
	return map[string]any{kind: r.Error(), "code": r.Code, "vars": r.Vars}
}

// refuse builds a refusal from a code and its vars as name, value pairs.
func refuse(code string, kv ...any) *hubRefusal {
	vars := map[string]any{}
	for i := 0; i+1 < len(kv); i += 2 {
		vars[fmt.Sprint(kv[i])] = kv[i+1]
	}
	return &hubRefusal{Code: code, Vars: vars}
}

// a words file the hub embeds, read once: the entries' texts by key
type embeddedWords struct {
	path, id string
	once     sync.Once
	run      map[string]struct {
		Text json.RawMessage `json:"text"`
	}
	bad error
}

var (
	hubWordsFile = &embeddedWords{path: "web/words.en.js", id: "words:hub@en"}
	// the kit's words (web/runtime/studio@1/words.en.js): the sentences of the doors only an
	// editor's session reads, such as the journal's, are the kit's, which every editor loads
	kitWordsFile = &embeddedWords{path: "web/runtime/studio@1/words.en.js", id: "words:kit@en"}
	hubPlaceRe   = regexp.MustCompile(`\{([a-z]+)\}`)
)

// hubSentence is a refusal's English: its entry's text (a plural's form by vars["n"]), each
// {placeholder} filled from vars as ui@1/words.js fills it (a value as fmt prints it, a
// placeholder with no value as nothing). A code the words lack answers the code itself, which
// TestHubRefusalCodesAreWords makes impossible for every code the hub answers.
func hubSentence(code string, vars map[string]any) string { return hubWordsFile.sentence(code, vars) }

// kitSentence is hubSentence over the kit's words.
func kitSentence(code string, vars map[string]any) string { return kitWordsFile.sentence(code, vars) }

func (f *embeddedWords) sentence(code string, vars map[string]any) string {
	f.once.Do(func() {
		raw, err := webFS.ReadFile(f.path)
		if err != nil {
			f.bad = err
			return
		}
		m := regexp.MustCompile(`(?s)\["` + regexp.QuoteMeta(f.id) + `"\] = (\{.*\});\s*$`).FindSubmatch(raw)
		if m == nil {
			f.bad = errors.New(f.path + " is missing or not one " + f.id + " assignment")
			return
		}
		f.bad = json.Unmarshal(m[1], &f.run)
	})
	e, ok := f.run[code]
	if f.bad != nil || !ok {
		return code
	}
	var text string
	if json.Unmarshal(e.Text, &text) != nil {
		var forms map[string]string
		_ = json.Unmarshal(e.Text, &forms)
		text = forms["other"]
		if n, ok := vars["n"]; ok && fmt.Sprint(n) == "1" && forms["one"] != "" {
			text = forms["one"]
		}
	}
	return hubPlaceRe.ReplaceAllStringFunc(text, func(p string) string {
		if v, ok := vars[p[1:len(p)-1]]; ok {
			return fmt.Sprint(v)
		}
		return ""
	})
}

// jsonRefuse answers a coded refusal in the JSON envelope, with any named additions.
func (s *Server) jsonRefuse(w http.ResponseWriter, r *hubRefusal, extra map[string]any) {
	out := map[string]any{"code": r.Code, "vars": r.Vars}
	for k, v := range extra {
		out[k] = v
	}
	s.jsonErrFields(w, r.Error(), out)
}

// jsonErrOf answers an error: a coded refusal with its code, any other error as its message.
func (s *Server) jsonErrOf(w http.ResponseWriter, err error) {
	var r *hubRefusal
	if errors.As(err, &r) {
		s.jsonRefuse(w, r, nil)
		return
	}
	s.jsonErr(w, err.Error())
}
