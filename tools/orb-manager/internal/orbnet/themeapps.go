package orbnet

// D37's enumeration of theme surfaces (§7). One app per pane on the Themes face,
// and the list of panes is a device answer: an app that can take themes is one the
// LEDGER says is installed, enabled, and declares the `themes` cap. The card's
// theme rows then say how many themes sit under each. The old face enumerated the
// rows, so a theme-aware app with none written yet had no pane at all and looked
// theme-blind to whoever was trying to author its first theme. This is the inversion.
//
// Two device reads, both already implemented and already gated, and no new firmware
// verb: GET /api/v1/apps for the capability, GET /api/v1/themes for the rows. The
// firmware is the only place that knows the capability table; this module does not
// keep a second copy of it, and no app slug is hard-coded here.

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"sort"
	"strings"
)

// ThemeApp is one entry in the theme enumeration: an installed, enabled app that
// declares the `themes` cap, with the count of theme rows the card holds under it.
type ThemeApp struct {
	Slug   string `json:"slug"`
	Title  string `json:"title"`
	Caps   string `json:"caps"`
	Count  int    `json:"count"`
	Active bool   `json:"active"`
	Failed bool   `json:"failed"`
	// OnGlass is the dial's own answer that this app is the face it shows now (the
	// installed row's on_glass); the Themes page opens on that app's tab (H1).
	OnGlass bool `json:"on_glass,omitempty"`
	// Wearing names the theme this app wears: under the theme pool every app keeps its own
	// stored theme (theme-pool-plan P4/P5), and the card row whose `stored` witness is set
	// under this app is it. Empty when the app has none stored. The page says it per app
	// rather than reading one OS-wide `active` name, which is whichever app bound last.
	Wearing string `json:"wearing,omitempty"`
	// HasEditor reports whether an editor opens for this app. A device that reports an
	// editor region decides it — D37's premise is that the payload travels inside the
	// container. Where none is reported the hub falls back to any editor it hosts for the
	// slug (editorAvailability), because an app with no region can still have a working
	// editor, and this field answers "can I author themes for this app here".
	HasEditor bool   `json:"has_editor"`
	EditorURL string `json:"editor_url,omitempty"`
	// HasPage and PageURL are gal7-5's pair beside the editor's (ruling 27): the device
	// says this app ships a page — GET /api/v1/apps/settings?id=<slug> answers a non-empty
	// "page" — and the hub can host that page in the pane through its /apps/ door, with the
	// same data the phone's copy reaches. PageURL names the hub's door, not the device's:
	// /apps/<ip>/<slug>/ carries the board's address for the same reason EditorURL's
	// /editor/<ip>/<slug>/ does — a path built from the slug alone names no orb to dial.
	// An app with both an editor and a page has both pairs set, and the pane shows a press
	// for each; the two solo branches (page-in-place-of-editor, editor-alone) never do.
	HasPage bool   `json:"has_page"`
	PageURL string `json:"page_url,omitempty"`
	// EditorEval is ruling 38's answer for this app's editor: the hub shelf copy's
	// editor.json names a runtime that needs 'unsafe-eval', so the editor listener
	// serves it that allowance and every other app's editor does not get it. The
	// Themes face shows it because it is the one place the operator chooses whose
	// editor to open, and an author deciding whether to trust a stranger's package
	// with an editor session deserves to see what that package asked for.
	EditorEval bool `json:"editor_eval"`
	// Drift names the identity words on which the orb's installed container and the
	// container the hub is serving disagree, empty when they match. It needs a copy on
	// the hub's side to compare against, so it stays empty wherever Client.Containers is
	// nil — a hub holding no first-party container has no opinion about freshness, and
	// saying "up to date" would be the same lie in the other direction.
	Drift      []string `json:"drift,omitempty"`
	Comparable bool     `json:"comparable"`
}

// ThemeApps is the payload GET /api/theme/apps returns.
type ThemeApps struct {
	IP    string     `json:"ip"`
	Apps  []ThemeApp `json:"apps"`
	Mount bool       `json:"mounted"`
	// AppErr carries the app-ledger read's failure without discarding the theme
	// rows, and vice versa. A half-answer beats a lost pane: the face can still
	// show what the card holds while it says the ledger could not be read.
	AppErr string `json:"app_error,omitempty"`
	// ThemeErr is the same concession on the other half.
	ThemeErr string `json:"theme_error,omitempty"`
	Active   string `json:"active,omitempty"`
	FreeMB   uint32 `json:"free_mb,omitempty"`
}

// ThemeAppsFor reads both halves and intersects them. A device with no SD card is
// not an error here: it answers with the apps and zero counts, which is exactly
// the state an author standing on a bare board needs to see.
//
// The hub's own Theme page read wants these same two facts and the rows half is
// the expensive one: /api/v1/sd walks the card on the device's one httpd task.
// So the walk is a parameter here, not a dial this function owes — see
// ThemeAppsFrom, which lets a caller that already holds the rows intersect them
// without opening a second walk for the same answer.
func (c *Client) ThemeAppsFor(ip string) (*ThemeApps, error) {
	apps, appErr := c.AppsList(ip)
	list, themeErr := c.ThemeList(ip)
	return c.ThemeAppsFrom(ip, apps, appErr, list, themeErr)
}

// ThemeAppsFrom intersects a ledger read and a row read that the caller already
// holds. It is ThemeAppsFor with the two dials taken out: a hub that read the
// card a moment ago, or that read it for the other half of the same page paint,
// answers the enumeration from what it has. Both reads may arrive failed — the
// shape is the same concession ThemeAppsFor makes, one half's failure reported in
// the body rather than the whole answer lost — but a caller that hands a nil list
// and no error is asking for a lie, so that pair is refused.
func (c *Client) ThemeAppsFrom(ip string, apps *AppList, appErr error, list *ThemeList, themeErr error) (*ThemeApps, error) {
	if list == nil && themeErr == nil {
		return nil, fmt.Errorf("orbnet: no theme rows and no failure to explain them for %s", ip)
	}
	out := &ThemeApps{IP: ip, Apps: []ThemeApp{}}
	if appErr != nil {
		out.AppErr = appErr.Error()
	} else if apps != nil {
		out.Mount = apps.Mounted
	}
	if themeErr != nil {
		out.ThemeErr = themeErr.Error()
	} else if list != nil {
		out.Active = list.Active
		out.FreeMB = list.FreeMB
	}
	if appErr != nil && themeErr != nil {
		return nil, fmt.Errorf("theme enumeration: %s; and themes: %s", appErr, themeErr)
	}

	// Count rows per owning app, including rows filed under an app the ledger does
	// not list — an orphan. Those themes are real bytes on the card, and a face that
	// only showed ledger apps would hide them with nowhere to delete them from.
	type appGroup struct {
		count   int
		active  bool
		wearing string
		chosen  bool // wearing came from the app's choice, not a stored row
	}
	groups := map[string]*appGroup{}
	if list != nil {
		for _, t := range list.Themes {
			app := t.App
			if app == "" {
				// A device too old to answer `app` on a row. The stems this
				// firmware files are all clock's, so attributing the row is a
				// fact about the device, not a guess about the theme.
				app = "clock"
			}
			g := groups[app]
			if g == nil {
				g = &appGroup{}
				groups[app] = g
			}
			if !t.OK {
				continue
			}
			g.count++
			if t.Active {
				g.active = true
			}
			// the app's choice names what it wears, in the pool or not (theme-cache-plan
			// C6); the stored row stands in for it on firmware that has no choices
			if t.Chosen {
				g.wearing, g.chosen = t.Name, true
			} else if t.Stored && !g.chosen && g.wearing == "" {
				g.wearing = t.Name
			}
		}
	}

	if apps != nil {
		for _, a := range apps.Installed {
			// Theme-aware: the app declares `themes`, or the device reports a verified
			// editor for it, or the card already holds themes filed under it, or — the
			// fourth case gal7-5 adds, ruling 27 — the device answers that the app
			// ships a page, which is what the pane is now for: an app with a page is
			// theme-aware FOR ITS PAGE. The answer is the device's own (AppPageAt below:
			// the same /apps/settings row the orb's settings page draws its Open button
			// from), and it is read before the skip because it can be the only reason a
			// row exists — a page-only app has no `themes` cap and no editor, and its
			// page is the pane. The wasm clock (§43) declares only `sound` -- the OS picks its
			// themes now -- and keyed on the cap alone the hub lost its pane and its
			// Compose button.
			// Since gal46 the middle test is the device's EDITOR answer and not its region
			// answer: an app that ships a page in that region is not theme-aware for it.
			//
			// AppPageAt answers (value, answered), and the second half is load-bearing
			// here and at the page door: a board that would not answer at all is NOT
			// theme-aware-by-its-page — inventing a page row for a silent device would
			// be the pane lying — while a board that answers without the page key says
			// the ordinary no that keeps the row by the other three tests.
			//
			// A fifth (bench integration-9b note): the hub's library holds a theme for it. The
			// device's editor answer needs the app's container on the card, and a card the setup
			// erase emptied (or one that never held the copy) left every installed app but the
			// clock — which had themes filed — with no pane, so the face offered no Pomodoro
			// theme to send though the shelf carries one. Asked last: it is the hub's fact, and
			// the device's own answers above outrank it.
			page, pageAnswered := c.AppPageAt(ip, a.Slug)
			libTheme := c.LibraryTheme != nil && c.LibraryTheme(a.Slug)
			if ed, answered := editorFromRow(a); !a.HasCap("themes") && !(answered && ed) && groups[a.Slug] == nil && !(pageAnswered && page != "") && !libTheme {
				continue
			}
			g := groups[a.Slug]
			ta := ThemeApp{
				Slug: a.Slug, Title: a.Title, Caps: a.Caps, Failed: a.Failed, OnGlass: a.OnGlass,
			}
			if g != nil {
				ta.Count, ta.Active, ta.Wearing = g.count, g.active, g.wearing
				delete(groups, a.Slug)
			}
			ta.HasEditor, ta.EditorURL = editorAvailability(a.Slug)
			// A nonzero editor_crc is the device reporting a region it verified on the
			// card, and that beats any hub-side table: the app carries its own editor, so
			// the pane opens on the app's bytes and not on a hub copy that may be older
			// than the app. The URL carries the dial's address because the hub's loader
			// route is /editor/<ip>/<slug>/ — a path built from the slug alone names no
			// board, and the first real click of the slice found exactly that: the pane
			// asked, the route read "clock" as an address, and the editor never opened.
			//
			// A zero one does NOT take the pane away. "No region in this container" and
			// "no editor anywhere for this app" are different answers, and the fallback
			// carries a dial whose firmware predates the identity fields — its row cannot
			// answer, and the hub still knows the one editor that predates the whole
			// system. A board at the tuple firmware with a genuinely regionless container
			// answers zero, and editorFromRow's `answered` split keeps that case honest —
			// and since gal46 it answers zero for a container whose region is a page, which
			// is the same nothing to draw a pane with.
			if ed, answered := editorFromRow(a); answered && ed {
				ta.HasEditor, ta.EditorURL = true, "/editor/"+ip+"/"+a.Slug+"/"
			}
			ta.HasPage = pageAnswered && page != ""
			if ta.HasPage {
				ta.PageURL = "/apps/" + ip + "/" + a.Slug + "/"
			}
			if c.Containers != nil {
				if body, err := c.Containers(a.Slug); err == nil {
					if mine, perr := ParseApp(body); perr == nil {
						ta.Drift, ta.Comparable = mine.IdentityDiff(a)
					}
				}
			}
			out.Apps = append(out.Apps, ta)
		}
	}
	// Whatever is left is a card group with no ledger row. Show it, uneditable,
	// so the themes are reachable and deletable.
	for slug, g := range groups {
		out.Apps = append(out.Apps, ThemeApp{Slug: slug, Title: slug, Count: g.count, Active: g.active, Wearing: g.wearing})
	}
	sort.Slice(out.Apps, func(i, j int) bool { return out.Apps[i].Slug < out.Apps[j].Slug })
	return out, nil
}

// editorAvailability answers, hub-side, whether an editor can open for one app and
// at what URL. This is a stopgap with an explicit end: the moment an orb reports an
// editor region from its container (§4), the answer comes from the device and this
// function is deleted. It exists so D37's inversion ships without waiting on the
// firmware slice, and it stays honest by returning a URL the hub can actually serve.
// editorFromRow reads an app's editor presence off the row's identity tuple, and reports
// whether the row could answer at all. editor_crc is the region's checksum, and the writer
// refuses a container that declares a region whose checksum is zero, so a nonzero word here
// is a device saying "this app ships an authoring payload". A row with no tuple (a compiled
// app, or a dial predating the fields) answers neither way, and the caller must not read its
// zero as "no editor".
//
// Since gal46 the tuple carries a second, sharper word beside the checksum: `editor`, the
// dial's answer to "is what that region holds an editor?". The two are not the same question.
// G5 put an app's web page in the container's editor region, so a shipped app can report a
// verified nonzero region and still have nothing to author: Gallery's 14,711 B are page
// members, and the hub's own rule for opening an editor — a root editor.json, or a root
// index.html with no manifest — says that region holds no editor. Reading the checksum alone
// would give that app a Themes pane, a Compose button and an Edit link that opens nothing,
// which is the same dead-button lie D37's inversion exists to stop. So a present key is the
// device settling the matter and the checksum alone is only ever "there is something there".
// An absent key is older firmware, which could not tell the two apart and whose honest
// reading remains the checksum.
func editorFromRow(a AppInstalledRow) (has bool, answered bool) {
	if !a.CarriesIdentity() {
		return false, false
	}
	if a.Editor != nil {
		return a.EditorCRC != 0 && *a.Editor, true
	}
	return a.EditorCRC != 0, true
}

// editorAvailability answers, hub-side, whether an editor can open for one app and at what
// URL.
//
// D37 made the truthful answer a device answer — the row's editor_crc says whether a
// container carries a region — and that path goes through editorFromRow above. This is the
// fallback for a row that could not answer: a dial predating the identity fields, where the
// hub still knows the one editor that predates the whole system. It is a stopgap with an
// explicit end: when every dial in the fleet reports a tuple, delete this and take the
// device's answer unconditionally.
//
// D43 retired the hub-hosted /composer/ this used to name for the clock, so a dial
// that cannot answer has no editor to offer: the editor now travels only inside the
// app's container, and the device's row is the only source of truth for it.
func editorAvailability(slug string) (has bool, url string) {
	return false, ""
}

// AppPageAt asks one board the gal7-5 question: does this app ship a page, and what is
// its entry URL? The answer is the device's own — GET /api/v1/apps/settings?id=<slug>
// carries a "page" key naming /apps/<slug>/ for exactly the apps whose region holds
// page/index.html, which is the same read the orb's settings page draws its Open button
// from (orb_net.c's h_app_settings). No hub-side table of which apps have pages exists,
// and none is kept here: an app earns the key by shipping the region.
//
// Any failure is "" — no such app, a firmware with no page key, a device that would not
// answer, a client with no transport (a &Client{} built in a unit test dials nothing).
// A failed read never claims a page and never claims its absence loudly: the row simply
// carries no page pair, the same concession AppErr documents for the ledger half.
func (c *Client) AppPageAt(ip, slug string) (string, bool) {
	raw, err := c.AppSettingsRowCtx(context.Background(), ip, slug)
	if err != nil {
		var dev *DeviceError
		if !errors.As(err, &dev) {
			return "", false // silence is not an answer, and never claims an absent page
		}
		return "", true // the board answered, and its answer is no
	}
	var doc map[string]json.RawMessage
	if json.Unmarshal(raw, &doc) != nil {
		return "", true
	}
	var at string
	if json.Unmarshal(doc["page"], &at) != nil {
		return "", true
	}
	return at, true
}

// AppSettingsRowCtx fetches GET /api/v1/apps/settings?id=<slug> with the caller's
// context and returns the device's own row. Every non-answer is an error, including
// the 404 for an app the board does not hold — which the firmware phrases as an
// answer, and the page door reads DeviceError.Status to tell the two apart. A client
// with no transport is an error too: a caller that means to ask must not be told the
// app has no page because the asker has no hands.
//
// The request is composed here rather than through deviceGet because a hub response
// must stop waiting when its browser goes away and the counted GET carries no context
// (orbStatusOnce and PostImageProgress are the same precedent: one ctx-carrying read
// composed at the call site's own file). The reply follows roundTrip's rules exactly:
// one maxDeviceReply window, DeviceError for every status over the wire, silence for
// anything the transport could not carry.
func (c *Client) AppSettingsRowCtx(ctx context.Context, ip, slug string) (json.RawMessage, error) {
	if c == nil || c.h == nil || ip == "" || slug == "" {
		return nil, fmt.Errorf("orbnet: asking a settings row of a client with no transport")
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodGet,
		c.url(ip, "/api/v1/apps/settings?id="+url.QueryEscape(slug)), nil)
	if err != nil {
		return nil, err
	}
	resp, err := c.h.Do(req)
	if err != nil {
		return nil, fmt.Errorf("orbnet: %s unreachable: %w", req.URL.Host, err)
	}
	defer resp.Body.Close()
	raw, err := io.ReadAll(io.LimitReader(resp.Body, maxDeviceReply+1))
	if err != nil {
		return nil, fmt.Errorf("orbnet: reading %s from %s: %w", req.URL.Path, req.URL.Host, err)
	}
	if int64(len(raw)) > maxDeviceReply {
		return nil, fmt.Errorf("orbnet: %s sent more than the %d B a device reply may be", req.URL.Host, maxDeviceReply)
	}
	if resp.StatusCode >= 300 {
		return nil, deviceError(req, resp.StatusCode, raw)
	}
	if !json.Valid(raw) {
		return nil, fmt.Errorf("orbnet: %s answered %s with something that is not JSON: %.120s",
			req.URL.Host, req.URL.Path, strings.TrimSpace(string(raw)))
	}
	return raw, nil
}
