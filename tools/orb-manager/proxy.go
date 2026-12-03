package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"log"
	"net/http"
	"strings"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbnet"
)

// proxyOrb forwards /orb/<ipv4>/api/v1/... to http://<ipv4>/api/v1/... on the same
// origin, so the browser never needs the orb to send CORS headers (it sends none).
//
// Three gates stand between a request and the dial, because this is the only route
// in the hub that reaches off the box:
//
//  1. The address must be an IPv4 LITERAL the hub has LEARNED — over the USB console
//     during a flash or a provision, or from the operator committing to it in the
//     Manage card. An arbitrary address in that box used to be dialled, which made
//     the hub an SSRF pivot out of 127.0.0.1: any page the browser visited could
//     have the hub knock on 192.168.1.1, on a neighbour's laptop, or on a cloud
//     metadata address, and read what came back through the same-origin reply.
//  2. The path must be a route the firmware actually registers, and the method one
//     that route accepts. The old check was a /api/v1/ prefix, which left the
//     device's /api/v1/ota — the raw-image write the hub's own policy forbids — one
//     URL away.
//  3. The exchange is byte-bounded in both directions, so a route that streams turns
//     into a truncated reply rather than an unbounded proxy.
func (s *Server) proxyOrb(w http.ResponseWriter, r *http.Request) {
	rest := strings.TrimPrefix(r.URL.Path, "/orb/")
	host, apiPath, ok := strings.Cut(rest, "/")
	if !ok || !isIPv4(host) {
		proxyError(w, http.StatusBadRequest, refuse("hub.refuse.expected-shape", "shape", "/orb/<ipv4>/api/v1/..."))
		return
	}
	// Normalise the path before matching: the allowlist is exact, so a trailing
	// slash or a doubled one must not smuggle a route past it.
	route := "/" + strings.Trim(apiPath, "/")
	if !strings.HasPrefix(route, "/api/v1/") || route == "/api/v1/" {
		proxyError(w, http.StatusBadRequest, refuse("hub.refuse.expected-shape", "shape", "/orb/<ipv4>/api/v1/..."))
		return
	}
	// One gate, one answer: the grant set decides reachability and the fleet may still
	// take it away when the board at that address is no longer the board that was
	// allowed. Keep the call here rather than re-testing grants.allowed above: the two
	// checks read the same state at different times, and a route that consulted only one
	// of them is how a rebind becomes a successful dial of the wrong orb.
	if ok, why := s.mayDialSaid(host); !ok {
		proxyError(w, http.StatusForbidden, why)
		return
	}
	if !routeAllowed(route, r.Method) {
		proxyError(w, http.StatusForbidden, refuse("hub.refuse.proxy-route-not-forwarded", "method", r.Method, "route", route))
		return
	}
	// A proxied device read IS the page dialing the orb — the zone table on the
	// Orb face, the file manager's card walk, a wifi scan — so the lane belongs
	// to it before anything else does. demandLane closes the socket of any hub
	// background dial holding the lane and tells the read-ahead pass to stand
	// down; the page must never queue behind insurance. GET and POST alike: a
	// name write the operator just pressed outranks a speculative plane exactly
	// as a config read does. /api/v1/status is exempt, and only status: the
	// stream route polls it every ten seconds for every board, and a pass
	// parked by the heartbeat that discovers a page is open would never run for
	// the page at all. The poll still gets the interrupt's QUEUE benefit through
	// the gate's own priority when it contends; it just does not claim the lane
	// for the next ninety seconds.
	ctx := r.Context()
	if route != "/api/v1/status" {
		s.demandLane(host)
		ctx = orbnet.WithPreempt(ctx)
	}
	target := "http://" + host + ":" + s.device.Port() + route
	if r.URL.RawQuery != "" {
		target += "?" + r.URL.RawQuery
	}
	// The body is copied under a cap rather than streamed: io.LimitReader would
	// silently truncate an upload, so a too-large one is refused outright. The
	// device's multipart theme upload is the only big body the UI sends, and the
	// hub's own upload cap (firmware.MaxAssetBytes) is smaller than this.
	//
	// v1.1.18's /api/v1/sd/write is the exception, and the old sentence is the
	// reason it needs one: the file manager uploads ARBITRARY files, up to the
	// device's own 128 MB gate, and holding that in hub RAM to re-serve it is
	// the bad shape. The browser declares a length (fetch with a File body
	// always does), the device refuses a chunked body, so the declared number
	// is forwarded, not recomputed — and an undeclared one dies here with a
	// sentence rather than at the device with one.
	streaming := route == "/api/v1/sd/write" && r.Method == http.MethodPost
	if streaming {
		if r.ContentLength <= 0 {
			proxyError(w, http.StatusBadRequest, refuse("hub.refuse.proxy-write-wants-length"))
			return
		}
		if r.ContentLength > fmUploadCap {
			proxyError(w, http.StatusRequestEntityTooLarge, refuse("hub.refuse.proxy-file-over-write-gate"))
			return
		}
	}
	var body io.Reader
	if !streaming && r.Body != nil && r.Method != http.MethodGet && r.Method != http.MethodDelete {
		raw, rerr := io.ReadAll(io.LimitReader(r.Body, proxyRequestCap+1))
		if rerr != nil {
			proxyError(w, http.StatusBadGateway, refuse("hub.refuse.proxy-body-unread", "err", rerr.Error()))
			return
		}
		if int64(len(raw)) > proxyRequestCap {
			proxyError(w, http.StatusRequestEntityTooLarge, refuse("hub.refuse.proxy-body-over-cap"))
			return
		}
		body = bytes.NewReader(raw)
	}
	req, err := http.NewRequestWithContext(ctx, r.Method, target, body)
	if err != nil {
		proxyError(w, http.StatusBadGateway, err)
		return
	}
	if streaming {
		req.Body = r.Body
		req.ContentLength = r.ContentLength // exact, declared, never chunked
	}
	if ct := r.Header.Get("Content-Type"); ct != "" && (body != nil || streaming) {
		req.Header.Set("Content-Type", ct)
	} else if body != nil {
		req.Header.Set("Content-Type", "application/json")
	}
	resp, err := s.device.HTTP().Do(req)
	if err != nil {
		// The bus declined, the orb did not. A 503 in under two seconds with
		// the real reason beats an 8-second wait ending in the same lie — and
		// it must not be dressed as "unreachable": a board streaming a plane
		// to this hub is reachable by definition.
		if errors.Is(err, orbnet.ErrLaneBusy) {
			proxyError(w, http.StatusServiceUnavailable, refuse("hub.refuse.proxy-orb-busy"))
			return
		}
		// A wired-only hub cannot reach an orb sitting on its own provisioning
		// AP (192.168.4.1), or the orb is simply down. Report that as JSON, not
		// the plaintext http.Error body — the client parses every /orb reply as
		// the device API's JSON, and a bare string there surfaces only as a
		// cryptic "is not valid JSON" parse error instead of this reason.
		log.Printf("orb-manager: proxy %s %s%s: %v", r.Method, host, route, err)
		// The page's own dial is a probe too: an address that does not answer it is not
		// answering, and the tile says so now rather than after the sweep finds out
		// (bench v1.9.16c, M7: a factory-reset orb read "connected" off the LAN).
		// A request the browser itself dropped proves nothing about the orb.
		if r.Context().Err() == nil && !errors.Is(err, context.Canceled) {
			s.noteDialSilence(host)
		}
		proxyError(w, http.StatusBadGateway, refuse("hub.refuse.proxy-orb-unreachable", "ip", host, "err", netWhy(err)))
		return
	}
	defer resp.Body.Close()
	copyProxyHeaders(w, resp)
	w.WriteHeader(resp.StatusCode)
	// Copy under a cap that is one byte larger than what may be forwarded, so a
	// reply that overflows is DETECTED rather than silently trimmed: the loop this
	// replaced broke on any read error and dropped it, so half a JSON body reached
	// the client looking complete.
	buf := make([]byte, 8192)
	var n int64
	// One status reply a poll is worth a copy of. The card's Manage panel polls
	// /api/v1/status through here and nothing else in the hub sees that reply, so
	// without this fold the device's authority over its own name would be real only
	// when somebody happened to press a button. Accumulated for this one route and
	// method, under the same cap the copy already enforces; every other proxied
	// reply streams through untouched, because a theme list is 40 KiB of SD-card
	// filenames and copying it to refresh one string is a bad trade.
	var statusBody []byte
	foldStatus := route == "/api/v1/status" && r.Method == http.MethodGet &&
		resp.StatusCode == http.StatusOK
	// A reset the knob confirmed answers its requester's poll "resetting" until the orb
	// restarts as its own setup hotspot. That is the one word the orb says about it
	// before it leaves, so the hub keeps it for the tile (bench v1.9.16c, M7).
	foldReset := route == "/api/v1/factory/wait" && r.Method == http.MethodPost &&
		resp.StatusCode == http.StatusOK
	if foldReset {
		foldStatus = true // the same capped copy carries the body
	}
	// A name write the board accepted is worth a copy too, and for the mirror-image
	// reason: the status fold catches a name somebody ELSE wrote, this one catches the
	// rename this page just performed. See fleet.go's foldNameWrite for why the reply's
	// echo is the authority and not the word that was sent.
	foldName := route == "/api/v1/name" && r.Method == http.MethodPost &&
		resp.StatusCode == http.StatusOK
	if foldName {
		s.answerFoldedName(w, host, resp)
		return
	}
	for {
		if n >= proxyResponseCap {
			log.Printf("orb-manager: proxy reply from %s hit the %d B cap; the browser got a truncated body", host, proxyResponseCap)
			return
		}
		lim := int64(len(buf))
		if proxyResponseCap-n < lim {
			lim = proxyResponseCap - n
		}
		rn, rerr := resp.Body.Read(buf[:lim])
		if rn > 0 {
			if foldStatus && n+int64(rn) <= proxyResponseCap {
				statusBody = append(statusBody, buf[:rn]...)
			}
			if _, werr := w.Write(buf[:rn]); werr != nil {
				return // the browser went away; nothing left to report to
			}
			n += int64(rn)
		}
		if rerr == io.EOF {
			if foldReset {
				s.foldResetWait(host, statusBody)
				return
			}
			s.foldDeviceName(host, statusBody, foldStatus)
			return
		}
		if rerr != nil {
			log.Printf("orb-manager: proxy read from %s aborted after %d B: %v", host, n, rerr)
			return
		}
	}
}

// answerFoldedName returns the reply to an accepted name write, folded first.
//
// The order is the function. The page re-reads /api/orbs the instant this response
// lands (tabs.js's rename commit calls pullFound), so a reply streamed while the fold
// still had the body in hand lost that race on purpose and the row kept the word the
// board used to answer to. Buffering is affordable here and nowhere else in this loop:
// the device's own echo is {"state":"named","name":"…"} at under 80 B (orb_net.c's
// h_name_post), not the 40 KiB theme list the streaming rule above protects.
//
// A reply that overruns the proxy's cap is reported and forwarded truncated rather than
// swallowed, which is what the streaming path does with the same body — and a truncated
// JSON name is a body with no parseable name key, which foldNameWrite refuses to read
// as "no name".
func (s *Server) answerFoldedName(w io.Writer, host string, resp *http.Response) {
	body, rerr := io.ReadAll(io.LimitReader(resp.Body, proxyResponseCap+1))
	if rerr != nil {
		log.Printf("orb-manager: proxy name reply from %s aborted: %v", host, rerr)
		return
	}
	if int64(len(body)) > proxyResponseCap {
		log.Printf("orb-manager: proxy name reply from %s hit the %d B cap; the browser got a truncated body", host, proxyResponseCap)
		body = body[:proxyResponseCap]
	}
	s.foldNameWrite(host, body)
	if _, werr := w.Write(body); werr != nil {
		return // the browser went away; the fold already landed, and it was the point
	}
}

// devicePortOrDefault lived on the hub until the proxy and the device API were
// caught dialing different ports; the answer now comes from orbnet.Client, which both
// use. See Client.DevicePort.

// proxyError writes a hub-side proxy failure in the same {"error":...} envelope
// the device API uses, so /orb/... never hands the browser a non-JSON body to
// JSON.parse. The status still carries the real HTTP code for logging. The sentence is the
// hub's words when it is one of the hub's (refuse()), but the envelope stays the device's own:
// strings only, {"error"} and nothing else, so a client that reads /orb/ answers as the
// device API's (map[string]string) reads this one too. The page shows the English.
func proxyError(w http.ResponseWriter, code int, err error) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(code)
	out := map[string]any{"error": err.Error()}
	var r *hubRefusal
	if errors.As(err, &r) { // the hub's own words reach the page as words; a lower layer's text as sent
		out["code"], out["vars"] = r.Code, r.Vars
	}
	_ = json.NewEncoder(w).Encode(out)
}

// isIPv4 guards the proxy against open-proxy abuse.
func isIPv4(host string) bool {
	parts := strings.Split(host, ".")
	if len(parts) != 4 {
		return false
	}
	for _, p := range parts {
		if p == "" || len(p) > 3 {
			return false
		}
		for _, c := range p {
			if c < '0' || c > '9' {
				return false
			}
		}
	}
	return true
}

// copyProxyHeaders mirrors the device reply's content type and nothing else. It
// used to forward every header the orb sent, which is how a device-side
// Access-Control-Allow-* or a stale Server banner would reach the browser: the hub
// is the origin the page talks to, so only the payload's own type is the browser's
// business. Content-Length and Connection are excluded as before, since the hub's
// reply has its own framing.
//
// One more passes, by shape only: X-Orb-Nonce, the orb's echo of the nonce the hub signed a
// wrap-carrying request with (/api/v1/keys, /api/v1/pair/invite; k2-design §5, wm-design
// §2.1). It is no secret (the request carried it on the LAN), and the settings relay needs it
// to open the invite's wrap; that relay strips it before its page sees the answer.
func copyProxyHeaders(w http.ResponseWriter, resp *http.Response) {
	if ct := resp.Header.Get("Content-Type"); ct != "" {
		w.Header().Set("Content-Type", ct)
	}
	if n := resp.Header.Get("X-Orb-Nonce"); hexLen(n, 32) == nil && strings.ToLower(n) == n {
		w.Header().Set("X-Orb-Nonce", n)
	}
}
