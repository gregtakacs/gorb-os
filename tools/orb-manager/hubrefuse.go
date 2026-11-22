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
// words file. Go's plain-text error pages (http.Error) stay English: people opening a broken
// link read them, not the pages.

// hubRefusal is an error that is a coded refusal.
type hubRefusal struct {
	Code string
	Vars map[string]any
}

func (r *hubRefusal) Error() string { return hubSentence(r.Code, r.Vars) }

// refuse builds a refusal from a code and its vars as name, value pairs.
func refuse(code string, kv ...any) *hubRefusal {
	vars := map[string]any{}
	for i := 0; i+1 < len(kv); i += 2 {
		vars[fmt.Sprint(kv[i])] = kv[i+1]
	}
	return &hubRefusal{Code: code, Vars: vars}
}

var (
	hubWordsRunOnce sync.Once
	hubWordsRun     map[string]struct {
		Text json.RawMessage `json:"text"`
	}
	hubWordsRe  = regexp.MustCompile(`(?s)\["words:hub@en"\] = (\{.*\});\s*$`)
	hubPlaceRe  = regexp.MustCompile(`\{([a-z]+)\}`)
	errNoWords  = errors.New("the hub's words file is missing or not one words:hub@en assignment")
	hubWordsBad error
)

// hubSentence is a refusal's English: its entry's text (a plural's form by vars["n"]), each
// {placeholder} filled from vars as ui@1/words.js fills it (a value as fmt prints it, a
// placeholder with no value as nothing). A code the words lack answers the code itself, which
// TestHubRefusalCodesAreWords makes impossible for every code the hub answers.
func hubSentence(code string, vars map[string]any) string {
	hubWordsRunOnce.Do(func() {
		raw, err := webFS.ReadFile("web/words.en.js")
		if err != nil {
			hubWordsBad = err
			return
		}
		m := hubWordsRe.FindSubmatch(raw)
		if m == nil {
			hubWordsBad = errNoWords
			return
		}
		hubWordsBad = json.Unmarshal(m[1], &hubWordsRun)
	})
	e, ok := hubWordsRun[code]
	if hubWordsBad != nil || !ok {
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
