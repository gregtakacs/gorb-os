package orbnet

// K2 signed requests (docs/specs/k2-design.md §4): every hub→orb call stands behind
// a pairing, so every request this package sends to a paired orb carries the six
// X-Orb-* headers. The hub installs a lookup with SetSigner — dial host to pairing —
// and this file's signRT answers it at the transport, the one place every hub dial
// passes through: the hub's own calls and the page's proxy share these clients.
//
// The transport never invents trust: a host the signer does not know is sent
// exactly the request it was given, unsigned — which is what a pre-K2 orb and an
// unpaired K2 orb both read the same way, and an unpaired K2 orb answers 401, the
// truth rather than a hub-side guess about it.
//
// Per dial host this keeps one piece of state: the orb's clock (offset plus boot
// id, folded from every passing GET /api/v1/status and from the epoch+boot a 401
// stale_time/stale_boot answer carries, per §4's "sync from the answer you got").
// Secrets never land here: the pairing is re-read from the signer per request and
// used and dropped within the call.

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"net"
	"net/http"
	"os"
	"strconv"
	"sync"
	"sync/atomic"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbauth"
)

// SetSigner installs (or with nil, removes) the pairing lookup: dial host
// (ip:port as the URL carries it) to the pairing this hub holds for that orb. A
// Pairing with an empty id or secret reads as none. Like SetTrace, it takes effect
// at once for every client, including the ones main already built: the hub pairs
// and un-pairs across its whole life without rebuilding transports.
func SetSigner(f func(host string) (orbauth.Pairing, bool)) {
	if f == nil {
		signFn.Store(nil)
		return
	}
	signFn.Store(&f)
}

var signFn atomic.Pointer[func(host string) (orbauth.Pairing, bool)]

// spoolMax is the line between "hold the body and sign it" and "spill it to a
// file": the device gate holds no body larger than this, and an upload the hub has
// already streamed once cannot be re-read for §4's one stale retry unless it went
// to disk — so above this size bodies ride a temp file that RoundTrip removes when
// the answer's body is closed. It matches orbfake's gateBodyMax and the firmware's
// own read ceiling on purpose: every caller that is refused for size is refused by
// the orb, not quietly cut down by the hub.
const spoolMax = 8 << 20

// --- per-host orb clocks ------------------------------------------------------

type hostClock struct {
	mu    sync.Mutex
	clock orbauth.Clock
}

var hostClocks sync.Map // dial host -> *hostClock

func clockFor(host string) *hostClock {
	hc, _ := hostClocks.LoadOrStore(host, &hostClock{})
	return hc.(*hostClock)
}

// fold syncs one host's clock from a decoded status body, or from a stale answer's
// {"epoch":…,"boot":…} — the two carry the same keys. Absent fields leave the
// clock alone: a pre-K2 status has no boot, and a caller that synced "" would sign
// a boot id no request can carry.
func (hc *hostClock) fold(m map[string]any) {
	hc.mu.Lock()
	defer hc.mu.Unlock()
	hc.clock.Sync(m)
}

func (hc *hostClock) stamp() (t int64, boot string) {
	hc.mu.Lock()
	defer hc.mu.Unlock()
	return hc.clock.Now(), hc.clock.Boot
}

// --- the transport ------------------------------------------------------------

// signRT sits OUTSIDE traceRT and owns the §4 work; traceRT, and the lane gate
// under it, see exactly the request that goes on the wire — signed, so the trace's
// line carries the truth of what the orb was sent.
type signRT struct {
	base http.RoundTripper // the *traceRT
}

func (t *signRT) RoundTrip(r *http.Request) (*http.Response, error) {
	fn := signFn.Load()
	if fn == nil || r.Header.Get(orbauth.Names[5]) != "" {
		// No signer installed, or this request was signed deliberately upstream
		// (the keys route needs the nonce it signed with, so it signs itself).
		return t.unsigned(r)
	}
	pr, ok := (*fn)(r.URL.Host)
	if !ok || pr.CallerID == "" || len(pr.Secret) == 0 {
		return t.unsigned(r)
	}
	body, err := capture(r)
	if err != nil {
		return nil, err
	}
	target := r.URL.RequestURI()
	hc := clockFor(r.URL.Host)

	send := func() (*http.Response, error) {
		nonce, err := orbauth.NewNonce()
		if err != nil {
			return nil, err
		}
		tm, boot := hc.stamp()
		headers := signHeaders(pr, r.Method, target, body.hash, tm, nonce, boot)
		rc, err := body.reader()
		if err != nil {
			return nil, err
		}
		r.Body = rc
		r.ContentLength = body.size
		for k, v := range headers {
			r.Header.Set(k, v)
		}
		return t.base.RoundTrip(r)
	}

	resp, err := send()
	if err != nil {
		body.remove()
		return nil, err
	}
	foldStatus(r, resp)
	if resp.StatusCode == http.StatusUnauthorized {
		if m := stale401(resp); m != nil {
			// §4's one retry: the answer names the orb's epoch and boot, the
			// clock syncs from the refusal it just got, and the request goes
			// once more with a fresh nonce. A second answer, whatever it is, is
			// the answer.
			hc.fold(m)
			body.rewind()
			resp, err = send()
			if err != nil {
				body.remove()
				return nil, err
			}
			foldStatus(r, resp)
		}
	}
	if body.file != "" {
		resp.Body = &spoolClean{ReadCloser: resp.Body, b: body}
	}
	return resp, nil
}

// unsigned sends a request this transport does not sign, and still folds a passing status into
// the host's clock: the hub reads an orb's status long before it pairs, and a clock learned only
// from signed dials met the first signed request after a pairing with no boot id at all — 401
// stale_boot and the one retry, every pairing (bench integration-7, om-hub-01 08:32:37).
func (t *signRT) unsigned(r *http.Request) (*http.Response, error) {
	resp, err := t.base.RoundTrip(r)
	if err == nil {
		foldStatus(r, resp)
	}
	return resp, err
}

// signHeaders is §4's six for one request whose body hash is already known — the
// same Headers orbauth.Sign returns, built from the hash instead of the bytes so
// an eight-megabyte spool is never held twice.
func signHeaders(pr orbauth.Pairing, method, target, bodyHex string, t int64, nonce, boot string) map[string]string {
	sig := hex.EncodeToString(orbauth.MAC(pr.Secret, []byte(orbauth.Canonical(method, target, bodyHex,
		t, nonce, boot, pr.CallerID))))
	return map[string]string{
		orbauth.Names[0]: pr.CallerID, orbauth.Names[1]: boot, orbauth.Names[2]: itoa(t),
		orbauth.Names[3]: nonce, orbauth.Names[4]: bodyHex, orbauth.Names[5]: sig,
	}
}

// statusFoldMax bounds what the fold will hold: a K2 status is under a kilobyte,
// and the one body that grows past a sane ceiling is the full=1 app ledger, whose
// extra keys Clock.Sync ignores anyway.
const statusFoldMax = 64 << 10

// foldStatus syncs the host's clock from a passing GET /api/v1/status — the reply
// is small and bounded, so it is read whole here and put back on the response for
// the caller, which must not be able to tell the difference.
func foldStatus(r *http.Request, resp *http.Response) {
	if r.Method != http.MethodGet || r.URL.Path != "/api/v1/status" ||
		resp.StatusCode != http.StatusOK {
		return
	}
	if resp.ContentLength > statusFoldMax {
		return
	}
	buf, err := io.ReadAll(io.LimitReader(resp.Body, statusFoldMax+1))
	resp.Body.Close()
	if err != nil || int64(len(buf)) > statusFoldMax {
		resp.Body = io.NopCloser(bytes.NewReader(buf))
		return
	}
	var m map[string]any
	if json.Unmarshal(buf, &m) == nil {
		clockFor(r.URL.Host).fold(m)
	}
	resp.Body = io.NopCloser(bytes.NewReader(buf))
}

// stale401 is the §4 retry fuel inside a 401: the body as a map when its code is
// stale_time or stale_boot, nil for every other answer. The body is read once and
// put back on the response; the peek is bounded because a refusal is one line, and
// whatever else comes back reaches the caller as the orb sent it.
func stale401(resp *http.Response) map[string]any {
	buf, err := io.ReadAll(io.LimitReader(resp.Body, 4096))
	resp.Body.Close()
	resp.Body = io.NopCloser(bytes.NewReader(buf))
	if err != nil {
		return nil
	}
	var m map[string]any
	if json.Unmarshal(buf, &m) != nil {
		return nil
	}
	code, _ := m["code"].(string)
	if code != "stale_time" && code != "stale_boot" {
		return nil
	}
	return m
}

// --- body capture -------------------------------------------------------------

// bodyCapture is a request body as §4 needs it: hashed, counted, and re-readable —
// in RAM up to spoolMax, on disk above it.
type bodyCapture struct {
	buf  []byte // in-memory body; nil once spooled
	file string // temp path once spooled
	size int64
	hash string // hex SHA-256 of the whole body; the empty body's hash included
}

func capture(r *http.Request) (*bodyCapture, error) {
	b := &bodyCapture{}
	h := sha256.New()
	if r.Body != nil && r.Body != http.NoBody {
		defer r.Body.Close()
		chunk := make([]byte, 64<<10)
		for {
			n, err := r.Body.Read(chunk)
			if n > 0 {
				h.Write(chunk[:n])
				if b.file == "" && int64(len(b.buf))+int64(n) <= spoolMax {
					b.buf = append(b.buf, chunk[:n]...)
				} else if serr := b.spillWrite(chunk[:n]); serr != nil {
					b.remove()
					return nil, serr
				}
				b.size += int64(n)
			}
			if err == io.EOF {
				break
			}
			if err != nil {
				b.remove()
				return nil, err
			}
		}
	}
	b.hash = hex.EncodeToString(h.Sum(nil))
	if b.file != "" {
		b.buf = nil // the file is the body now; RAM gets the upload's bytes back
	}
	return b, nil
}

// spillWrite moves the capture onto disk the first time a chunk would not fit in
// RAM, and writes the chunk that did not fit. It is idempotent about the move.
func (b *bodyCapture) spillWrite(p []byte) error {
	if b.file == "" {
		f, err := os.CreateTemp("", "orb-manager-spool-")
		if err != nil {
			return err
		}
		b.file = f.Name()
		if len(b.buf) > 0 {
			if _, err := f.Write(b.buf); err != nil {
				f.Close()
				return err
			}
		}
		if _, err := f.Write(p); err != nil {
			f.Close()
			return err
		}
		return f.Close()
	}
	f, err := os.OpenFile(b.file, os.O_WRONLY|os.O_APPEND, 0)
	if err != nil {
		return err
	}
	if _, err := f.Write(p); err != nil {
		f.Close()
		return err
	}
	return f.Close()
}

// reader is a fresh body for one send: the buffer from its start, the file from
// its start, each as many times as the retry rule allows.
func (b *bodyCapture) reader() (io.ReadCloser, error) {
	if b.file != "" {
		return os.Open(b.file)
	}
	return io.NopCloser(bytes.NewReader(b.buf)), nil
}

// rewind re-arms the capture for §4's one stale retry. A file needs nothing (the
// next reader opens it again); an in-memory one was never spent by being read.
func (b *bodyCapture) rewind() {}

func (b *bodyCapture) remove() {
	if b.file != "" {
		os.Remove(b.file)
		b.file = ""
	}
}

// spoolClean deletes the temp file with the response body it rode, so an upload's
// copy on the hub lives exactly as long as the exchange that needed it. A caller
// that never closes the body keeps the file; every caller in this hub defers the
// Close, and http.Client itself closes on the paths that never hand the body back.
type spoolClean struct {
	io.ReadCloser
	b    *bodyCapture
	once sync.Once
}

func (s *spoolClean) Close() error {
	err := s.ReadCloser.Close()
	s.once.Do(s.b.remove)
	return err
}

// --- one-off signing for the keys route ---------------------------------------

// ErrNoPairing is what SignRequest answers when the hub holds no pairing for the
// host — the same fact signRT rides past, named for a caller that must answer for
// it in a sentence.
var ErrNoPairing = errors.New("orbnet: this hub holds no pairing for that orb")

// SignRequest signs r in place the way signRT would, and returns the nonce it
// signed with. It exists for POST /api/v1/keys alone: §5 wraps a new key's secret
// with the creator's secret XOR a hash naming the request's own nonce, so the
// caller that unwraps must be the caller that signed — and must say the nonce out
// loud while it still has it. signRT then leaves the request alone: one that
// already carries X-Orb-Sig was signed on purpose.
func SignRequest(r *http.Request, body []byte) (nonce string, err error) {
	fn := signFn.Load()
	if fn == nil {
		return "", ErrNoPairing
	}
	pr, ok := (*fn)(r.URL.Host)
	if !ok || pr.CallerID == "" || len(pr.Secret) == 0 {
		return "", ErrNoPairing
	}
	nonce, err = orbauth.NewNonce()
	if err != nil {
		return "", err
	}
	tm, boot := clockFor(r.URL.Host).stamp()
	headers := signHeaders(pr, r.Method, r.URL.RequestURI(),
		hex.EncodeToString(orbauth.Sum(body)), tm, nonce, boot)
	for k, v := range headers {
		r.Header.Set(k, v)
	}
	if len(body) > 0 {
		r.Body = io.NopCloser(bytes.NewReader(body))
		r.ContentLength = int64(len(body))
	}
	return nonce, nil
}

// FoldStatus syncs a host's orb clock from a status body the caller already read,
// in the same words Clock.Sync takes. It exists for the pair flow, whose own last
// read was a status: the first signed call should not have to pay a stale retry to
// learn what the handshake just said.
func FoldStatus(host string, m map[string]any) { clockFor(host).fold(m) }

// DialIP names the ip a dial host is written as: "192.168.1.5:80" or "192.168.1.5"
// both answer "192.168.1.5". A signer's lookup is keyed on the address, and the
// transport hands it the URL host with the port on it.
func DialIP(host string) string {
	if h, _, err := net.SplitHostPort(host); err == nil {
		return h
	}
	return host
}

func itoa(v int64) string { return strconv.FormatInt(v, 10) }
