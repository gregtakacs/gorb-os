package orbfake

import (
	"encoding/json"
	"fmt"
	"net/http"
)

// --- studio switches (h_studio_get / h_studio_post, v1.9.16) -----------------------
//
// The two Orb Studio switches the dial's STUDIO MODE page carried until v1.9.16: the
// daily check for updates and the Pro always-connected switch. The double keeps both as
// device state (both on, the firmware's defaults, at the zero value) and reports the
// reach state the way an orb that has not heard from the site lately does: "asleep" while
// the switch is on, "off" while it is off.

func (o *Orb) studioJSON() string {
	o.mu.Lock()
	d := o.deviceLocked()
	ck, rc, linked := !d.StudioCheckinOff, !d.StudioReachOff, !d.StudioUnlinked
	o.mu.Unlock()
	word := "asleep"
	if !rc {
		word = "off"
	}
	return fmt.Sprintf(`{"linked":%t,"checkin":%d,"reach_on":%d,"reach":%q}`, linked, b2i(ck), b2i(rc), word)
}

func b2i(b bool) int {
	if b {
		return 1
	}
	return 0
}

func (o *Orb) serveStudio(w http.ResponseWriter) { writeJSON(w, 200, o.studioJSON()) }

// serveStudioPost is h_studio_post: either key or both, each 0 or 1 (or false/true); a body
// naming neither, or a value that is not one of those, is refused and changes nothing.
func (o *Orb) serveStudioPost(w http.ResponseWriter, r *http.Request) {
	body, ok := readBoundedBody(w, r, 64)
	if !ok {
		return
	}
	var m map[string]json.RawMessage
	if json.Unmarshal(body, &m) != nil {
		writeJSON(w, 400, `{"error":"no studio setting in body","code":"no_studio_setting"}`)
		return
	}
	read := func(k string) (int, bool, bool) {
		raw, has := m[k]
		if !has {
			return 0, false, true
		}
		switch string(raw) {
		case "0", "false":
			return 0, true, true
		case "1", "true":
			return 1, true, true
		}
		return 0, true, false
	}
	ck, hasCk, okCk := read("checkin")
	rc, hasRc, okRc := read("reach")
	if !okCk || !okRc {
		writeJSON(w, 400, `{"error":"checkin and reach are 0 or 1","code":"studio_switch_range"}`)
		return
	}
	if !hasCk && !hasRc {
		writeJSON(w, 400, `{"error":"no studio setting in body","code":"no_studio_setting"}`)
		return
	}
	o.mu.Lock()
	d := o.deviceLocked()
	if hasCk {
		d.StudioCheckinOff = ck == 0
	}
	if hasRc {
		d.StudioReachOff = rc == 0
	}
	o.mu.Unlock()
	writeJSON(w, 200, o.studioJSON())
}

// --- app permissions (h_app_perms_get / h_app_perms_post, v1.9.16) ----------------
//
// One installed app's owner caps. The double's apps declare none, so the list is empty and
// every toggle is the firmware's refusal for a permission the app never declared; an id the
// double does not hold is the firmware's 404, a cap name that is no owner cap its 400.

var ownerCaps = map[string]bool{"power": true, "net": true, "sd_read": true, "themes": true,
	"sound": true, "location": true, "ring": true, "press": true, "photos": true}

func (o *Orb) permsApp(w http.ResponseWriter, r *http.Request) (string, bool) {
	slug := appID(r)
	if slug == "" {
		writeJSON(w, 400, `{"error":"id is missing","code":"id_missing"}`)
		return "", false
	}
	o.mu.Lock()
	a := o.apps[slug]
	o.mu.Unlock()
	if a == nil || !a.Installed {
		writeJSON(w, 404, `{"error":"no app by that name is installed on this dial","code":"not_installed"}`)
		return "", false
	}
	return slug, true
}

func (o *Orb) serveAppPerms(w http.ResponseWriter, r *http.Request) {
	if slug, ok := o.permsApp(w, r); ok {
		writeJSON(w, 200, fmt.Sprintf(`{"slug":%q,"caps":[]}`, jsonSafe(slug)))
	}
}

func (o *Orb) serveAppPermsPost(w http.ResponseWriter, r *http.Request) {
	if _, ok := o.permsApp(w, r); !ok {
		return
	}
	q := r.URL.Query()
	if !ownerCaps[q.Get("cap")] {
		writeJSON(w, 400, `{"error":"no such permission","code":"no_such_permission"}`)
		return
	}
	if on := q.Get("on"); on != "0" && on != "1" {
		writeJSON(w, 400, `{"error":"on is 0 or 1","code":"on_range"}`)
		return
	}
	writeJSON(w, 409, `{"error":"the app never declared that permission","code":"not_declared"}`)
}
