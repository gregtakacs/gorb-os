package orbnet

import (
	"context"
	"errors"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

// The dial scheduler's contract, pinned without a network so the ordering and
// cancellation races are forced rather than hoped for. The e2e test at the bottom
// then proves the wiring actually serializes two clients over one gate.

// acquireUntil blocks until the gate hands out host's lane or ctx expires.
func TestDialGateSerializesPerHost(t *testing.T) {
	g := NewDialGate()
	var inflight, maxInflight int32
	var wg sync.WaitGroup
	for i := 0; i < 12; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			release, err := g.Acquire(context.Background(), "10.0.0.1:80", ClassControl)
			if err != nil {
				t.Errorf("Acquire: %v", err)
				return
			}
			defer release()
			n := atomic.AddInt32(&inflight, 1)
			for {
				m := atomic.LoadInt32(&maxInflight)
				if n <= m || atomic.CompareAndSwapInt32(&maxInflight, m, n) {
					break
				}
			}
			time.Sleep(3 * time.Millisecond)
			atomic.AddInt32(&inflight, -1)
		}()
	}
	wg.Wait()
	if maxInflight > 1 {
		t.Fatalf("gate let %d dials to one host at once; wanted 1", maxInflight)
	}
}

func TestDialGateControlPassesQueuedBulk(t *testing.T) {
	g := NewDialGate()
	const host = "10.0.0.2:80"
	hold, err := g.Acquire(context.Background(), host, ClassControl)
	if err != nil {
		t.Fatal(err)
	}
	order := make(chan string, 8)

	// Queue one bulk holder's-wait first, then a control, while host is held.
	go func() {
		r, _ := g.Acquire(context.Background(), host, ClassBulk)
		order <- "bulk"
		time.Sleep(2 * time.Millisecond)
		r()
	}()
	time.Sleep(20 * time.Millisecond) // let the bulk ticket enqueue
	go func() {
		r, _ := g.Acquire(context.Background(), host, ClassControl)
		order <- "control"
		time.Sleep(2 * time.Millisecond)
		r()
	}()
	time.Sleep(20 * time.Millisecond) // let the control ticket enqueue

	hold() // release the holder; the control ticket must win over the bulk one
	first := <-order
	if first != "control" {
		t.Fatalf("after the holder released, %s got the lane first; control must pass bulk", first)
	}
}

func TestDialGateCancelFreesQueue(t *testing.T) {
	g := NewDialGate()
	const host = "10.0.0.3:80"
	hold, err := g.Acquire(context.Background(), host, ClassControl)
	if err != nil {
		t.Fatal(err)
	}
	// A queued control dial that is canceled must return the cancellation and
	// must NOT strand the lane: the next asker still gets served after release.
	ctx, cancel := context.WithCancel(context.Background())
	go func() {
		time.Sleep(15 * time.Millisecond)
		cancel()
	}()
	if _, err := g.Acquire(ctx, host, ClassControl); !errors.Is(err, context.Canceled) {
		t.Fatalf("canceled queue wait returned %v, want context.Canceled", err)
	}
	hold() // release the original holder
	done := make(chan error, 1)
	go func() {
		r, err := g.Acquire(context.Background(), host, ClassControl)
		if err == nil {
			r()
		}
		done <- err
	}()
	select {
	case err := <-done:
		if err != nil {
			t.Fatalf("lane stranded after a canceled waiter: %v", err)
		}
	case <-time.After(2 * time.Second):
		t.Fatal("lane never came free after a canceled waiter; queue stranded")
	}
}

func TestDialGateHostsAreIndependent(t *testing.T) {
	g := NewDialGate()
	a, err := g.Acquire(context.Background(), "10.0.0.4:80", ClassControl)
	if err != nil {
		t.Fatal(err)
	}
	defer a()
	// A different orb must not wait on the first one's lane.
	b, err := g.Acquire(context.Background(), "10.0.0.5:80", ClassControl)
	if err != nil {
		t.Fatalf("a second host was blocked by the first: %v", err)
	}
	b()
}

func TestDialGateReleaseIsIdempotent(t *testing.T) {
	g := NewDialGate()
	const host = "10.0.0.6:80"
	r, err := g.Acquire(context.Background(), host, ClassControl)
	if err != nil {
		t.Fatal(err)
	}
	r()
	r() // a double release must not over-promote into a two-holder lane
	n, err := g.Acquire(context.Background(), host, ClassControl)
	if err != nil {
		t.Fatalf("lane unusable after a double release: %v", err)
	}
	n()
}

// TestGatedClientsShareOneLane is the point of B over A: A caps each transport to
// one connection, but the hub has four, so one orb could still meet four at once.
// Two GATED clients — one control, one bulk, the same shape as the hub's status and
// preview clients — sharing one DialGate must show a single in-flight request even
// when both hammer the same server. Under A alone this would reach two.
func TestGatedClientsShareOneLane(t *testing.T) {
	var inflight, maxInflight int32
	srv := fakeOrbServer(t, func(w http.ResponseWriter, r *http.Request) {
		n := atomic.AddInt32(&inflight, 1)
		defer atomic.AddInt32(&inflight, -1)
		for {
			m := atomic.LoadInt32(&maxInflight)
			if n <= m || atomic.CompareAndSwapInt32(&maxInflight, m, n) {
				break
			}
		}
		time.Sleep(10 * time.Millisecond) // long enough that concurrent dials overlap
		_, _ = w.Write([]byte(`{}`))
	})
	host := fakeIP(srv)

	gate := NewDialGate()
	control := NewGatedClient(2*time.Second, gate, ClassControl)
	bulk := NewGatedClient(2*time.Second, gate, ClassBulk)

	var wg sync.WaitGroup
	for i := 0; i < 6; i++ {
		wg.Add(2)
		go func() { defer wg.Done(); _, _ = control.ThemeList(host) }()
		go func() { defer wg.Done(); _, _ = bulk.ThemeList(host) }()
	}
	wg.Wait()

	if maxInflight != 1 {
		t.Fatalf("one gate, one host: saw %d concurrent requests, wanted exactly 1 "+
			"(the two clients did not share the lane)", maxInflight)
	}
}

// The control queue budget, forced without a network: a control dial behind a
// holder that never frees must report ErrLaneBusy at the budget, poison nothing,
// and leave the holder's own release intact. This is the 8.001s status timeout
// of 2026-10-26 becoming a 1.5s honest busy.
func TestDialGateControlBudgetReportsBusy(t *testing.T) {
	g := NewDialGate()
	g.SetControlWait(60 * time.Millisecond)
	const host = "10.0.0.40:80"
	rel, err := g.Acquire(context.Background(), host, ClassBulk)
	if err != nil {
		t.Fatal(err)
	}
	defer rel()
	start := time.Now()
	_, err = g.Acquire(context.Background(), host, ClassControl)
	if !errors.Is(err, ErrLaneBusy) {
		t.Fatalf("queued control got %v, want ErrLaneBusy", err)
	}
	if d := time.Since(start); d > time.Second {
		t.Errorf("busy report took %s; the point of the budget is the fast, honest no", d)
	}
	rel()
	r2, err := g.Acquire(context.Background(), host, ClassControl)
	if err != nil {
		t.Fatalf("lane poisoned by a busy report: %v", err)
	}
	r2()
}

// A control dial queued behind a HEALTHY stream (it finishes inside the budget)
// must be served, not declined: the budget prices a stall, not ordinary
// queueing. 20 ms is the fast stand-in for a preview that closes in 2.3 s.
func TestDialGateServedInsideBudget(t *testing.T) {
	g := NewDialGate()
	g.SetControlWait(time.Second)
	const host = "10.0.0.41:80"
	rel, err := g.Acquire(context.Background(), host, ClassBulk)
	if err != nil {
		t.Fatal(err)
	}
	go func() { time.Sleep(20 * time.Millisecond); rel() }()
	r, err := g.Acquire(context.Background(), host, ClassControl)
	if err != nil {
		t.Fatalf("a control dial queued behind a closing stream was declined: %v", err)
	}
	r()
}

// The budget belongs to control traffic only: a bulk waiter behind another bulk
// holder waits its ctx, because a preview that eventually gets the lane still
// works and double-failing it buys nothing.
func TestDialGateBulkIgnoresControlBudget(t *testing.T) {
	g := NewDialGate()
	g.SetControlWait(30 * time.Millisecond)
	const host = "10.0.0.42:80"
	rel, err := g.Acquire(context.Background(), host, ClassBulk)
	if err != nil {
		t.Fatal(err)
	}
	go func() { time.Sleep(250 * time.Millisecond); rel() }()
	start := time.Now()
	r, err := g.Acquire(context.Background(), host, ClassBulk)
	if err != nil {
		t.Fatalf("bulk waiter got %v at %s; the control budget is not its deadline", err, time.Since(start))
	}
	r()
}

// The sentinel must survive all the way out of a client method, through the
// transport's wrapping: Status is what the liveness closure and lanProof both
// read, and a busy they cannot errors.Is is a silence they will file.
func TestStatusSurfacesLaneBusy(t *testing.T) {
	g := NewDialGate()
	g.SetControlWait(60 * time.Millisecond)
	c := NewGatedClient(5*time.Second, g, ClassControl)
	const host = "127.0.0.1:1" // nothing listens: reaching the wire would mean no decline
	rel, err := g.Acquire(context.Background(), host, ClassBulk)
	if err != nil {
		t.Fatal(err)
	}
	defer rel()
	start := time.Now()
	_, err = c.Status(host)
	if !errors.Is(err, ErrLaneBusy) {
		t.Fatalf("Status over a held lane: %v, want ErrLaneBusy", err)
	}
	if time.Since(start) > 2*time.Second {
		t.Errorf("Status burned %s before reporting busy", time.Since(start))
	}
}

// The stream client's first-byte budget: a server that accepts and then stalls
// must fail in roughly firstByte, not in the 45 s transfer budget, because
// every second it holds is a lane nothing else can use. A server that answers
// at once must still be served inside the same budget.
func TestStreamClientCutsStalledResponse(t *testing.T) {
	g := NewDialGate()
	hang := fakeOrbServer(t, func(w http.ResponseWriter, r *http.Request) {
		time.Sleep(400 * time.Millisecond) // answers nothing until the test is over
		_, _ = w.Write([]byte("late"))
	})
	stalled := NewGatedStreamClient(5*time.Second, 100*time.Millisecond, g, ClassBulk)
	start := time.Now()
	_, err := stalled.HTTP().Get("http://" + fakeIP(hang) + "/api/v1/sd/preview?id=1")
	if err == nil {
		t.Fatal("a stalled response was served, not cut")
	}
	if d := time.Since(start); d > time.Second {
		t.Errorf("stall took %s to fail; firstByte budget was 100ms", d)
	}

	ok := fakeOrbServer(t, func(w http.ResponseWriter, r *http.Request) {
		_, _ = w.Write([]byte("plane"))
	})
	resp, err := stalled.HTTP().Get("http://" + fakeIP(ok) + "/x")
	if err != nil {
		t.Fatalf("healthy reply over the stream client: %v", err)
	}
	defer resp.Body.Close()
	body, _ := io.ReadAll(resp.Body)
	if string(body) != "plane" {
		t.Errorf("healthy reply body = %q, want plane", body)
	}
}

// TestInterruptCutsABackgroundHolderAndNoOther is the gate's own half of the
// priority contract: a page-facing dial takes the lane back from the hub's
// speculative work by closing ITS socket — and only that socket, never a page
// relay's or an upload's. The slow server stands in for the wedge: a dial the
// holder would otherwise sit on for seconds.
func TestInterruptCutsABackgroundHolderAndNoOther(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		time.Sleep(5 * time.Second) // the cold walk, the big plane: a held lane
	}))
	defer srv.Close()
	host := strings.TrimPrefix(srv.URL, "http://") // host:port, as Acquire keys it
	ip, port := host[:strings.LastIndex(host, ":")], host[strings.LastIndex(host, ":")+1:]

	g := NewDialGate()
	c := NewGatedStreamClient(10*time.Second, 8*time.Second, g, ClassBackground)
	c.DevicePort = port

	errCh := make(chan error, 1)
	go func() {
		// GetConfig, not Status: Status retries, and a retrying wrapper can
		// hide a cut behind a second attempt. The cut must show on the first
		// dial's own error, because that dial is the one Interrupt closed.
		_, err := c.GetConfig(ip)
		errCh <- err
	}()
	// The socket is filed the instant it opens; a short settle beats polling
	// the unexported state, and Interrupt's own false answer is loud below.
	time.Sleep(150 * time.Millisecond)

	began := time.Now()
	if !g.Interrupt(host) {
		t.Fatal("Interrupt found no background holder to cut while one was mid-request")
	}
	select {
	case err := <-errCh:
		if err == nil {
			t.Fatal("the cut dial returned a success it never earned")
		}
		if !LaneCut(err) {
			t.Fatalf("the cut left an error the classifier does not know: %v", err)
		}
	case <-time.After(2 * time.Second):
		t.Fatal("Interrupt returned true but the holder is still streaming")
	}
	if !g.CutSince(host, began) {
		t.Fatal("Interrupt cut the socket and never stamped the cut")
	}

	// A page-class holder may NOT be cut: its stream is somebody's answer.
	// Same slow server, second round; Interrupt must report nothing to cut.
	ctrl := NewGatedClient(10*time.Second, g, ClassControl)
	ctrl.DevicePort = port
	done := make(chan error, 1)
	go func() {
		_, err := ctrl.GetConfig(ip)
		done <- err
	}()
	time.Sleep(150 * time.Millisecond)
	if g.Interrupt(host) {
		t.Fatal("Interrupt cut a CONTROL holder — the page's own dial is not the hub's to close")
	}
	select {
	case <-done:
	case <-time.After(6 * time.Second):
		t.Fatal("the control holder never returned — it died for a cut that refused to fire")
	}
}

// The 2026-10-31 bench order: the read-ahead pass holds the lane, the page's
// preview queue has a plane waiting, and the operator presses Wi-Fi. The scan
// must be the dial the cut hands the lane to. Interrupting before queueing gave
// it to the preview instead, and the scan came back "busy" at 1.5 s.
func TestPreemptGrantsThePreemptorNotTheQueue(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		time.Sleep(5 * time.Second) // the pass's cold plane
	}))
	defer srv.Close()
	host := strings.TrimPrefix(srv.URL, "http://")
	ip, port := host[:strings.LastIndex(host, ":")], host[strings.LastIndex(host, ":")+1:]

	g := NewDialGate()
	bg := NewGatedStreamClient(10*time.Second, 8*time.Second, g, ClassBackground)
	bg.DevicePort = port
	go func() { _, _ = bg.GetConfig(ip) }()
	time.Sleep(150 * time.Millisecond) // the holder's socket is filed

	order := make(chan string, 2)
	go func() { // the page's preview, queued behind the pass without preempting
		release, err := g.Acquire(context.Background(), host, ClassBulk)
		if err != nil {
			t.Errorf("bulk Acquire: %v", err)
			return
		}
		order <- "preview"
		time.Sleep(50 * time.Millisecond)
		release()
	}()
	time.Sleep(50 * time.Millisecond)

	began := time.Now()
	release, err := g.Acquire(WithPreempt(context.Background()), host, ClassControl)
	if err != nil {
		t.Fatalf("the preempting scan was declined: %v", err)
	}
	order <- "scan"
	release()
	if d := time.Since(began); d > time.Second {
		t.Fatalf("the preempting scan waited %v; the cut should grant it at once", d)
	}
	if first := <-order; first != "scan" {
		t.Fatalf("the cut handed the lane to the %s queued before the scan", first)
	}
	if !g.CutSince(host, began) {
		t.Fatal("the preempting dial cut the pass and never stamped the cut")
	}
}

// Background is insurance: it queues behind the page's bulk work, never ahead.
func TestBackgroundQueuesBehindBulk(t *testing.T) {
	g := NewDialGate()
	const host = "10.0.0.9:80"
	hold, err := g.Acquire(context.Background(), host, ClassControl)
	if err != nil {
		t.Fatal(err)
	}
	order := make(chan string, 3)
	take := func(name string, class Class) {
		release, err := g.Acquire(context.Background(), host, class)
		if err != nil {
			t.Errorf("%s: %v", name, err)
			return
		}
		order <- name
		release()
	}
	go take("background", ClassBackground)
	time.Sleep(20 * time.Millisecond)
	go take("bulk", ClassBulk)
	time.Sleep(20 * time.Millisecond)
	go take("control", ClassControl)
	time.Sleep(20 * time.Millisecond)
	hold()
	want := []string{"control", "bulk", "background"}
	for i, w := range want {
		if got := <-order; got != w {
			t.Fatalf("grant %d went to %s; wanted %s (order %v)", i, got, w, want)
		}
	}
}

// A Preempting client's dial carries the mark through the transport: the page's
// preview transport cuts the pass's in-flight plane rather than wait it out.
func TestPreemptingClientCutsABackgroundHolder(t *testing.T) {
	var slow atomic.Bool
	slow.Store(true)
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if slow.CompareAndSwap(true, false) {
			time.Sleep(5 * time.Second)
		}
		_, _ = io.WriteString(w, `{}`)
	}))
	defer srv.Close()
	host := strings.TrimPrefix(srv.URL, "http://")
	ip, port := host[:strings.LastIndex(host, ":")], host[strings.LastIndex(host, ":")+1:]

	g := NewDialGate()
	bg := NewGatedStreamClient(10*time.Second, 8*time.Second, g, ClassBackground)
	bg.DevicePort = port
	cut := make(chan error, 1)
	go func() { _, err := bg.GetConfig(ip); cut <- err }()
	time.Sleep(150 * time.Millisecond)

	page := NewGatedStreamClient(10*time.Second, 8*time.Second, g, ClassBulk).Preempting()
	page.DevicePort = port
	began := time.Now()
	if _, err := page.GetConfig(ip); err != nil {
		t.Fatalf("the page's dial failed: %v", err)
	}
	if d := time.Since(began); d > 2*time.Second {
		t.Fatalf("the page's dial waited %v behind the pass; it should have cut it", d)
	}
	if err := <-cut; err == nil || !LaneCut(err) {
		t.Fatalf("the pass's dial was not cut: %v", err)
	}
}

// B3 (docs/bugs.md), the gate's own half: a preempt cut that lands while the
// background holder is still DIALING — the socket has not opened, so the old
// cut found "nothing to close" and dropped the interrupt entirely: no stamp,
// no cut, and the pass's strike logic later met the failure with no cut to
// name. The cut is an intent, not a lookup: Interrupt reports it, stamps it,
// and the stamp reaches the socket one beat later.
func TestInterruptStampsACutWhileTheHolderIsStillDialing(t *testing.T) {
	g := NewDialGate()
	const host = "127.0.0.1:9" // never dialed: the holder below has the lane, not a socket
	rel, err := g.Acquire(context.Background(), host, ClassBackground)
	if err != nil {
		t.Fatal(err)
	}
	defer rel()

	began := time.Now()
	if !g.Interrupt(host) {
		t.Fatal("Interrupt dropped a cut aimed at a background holder whose socket had not opened (B3)")
	}
	if !g.CutSince(host, began) {
		t.Fatal("the cut-while-dialing left no stamp")
	}

	// Delivery: the socket the still-dialing holder opens AFTER the cut is the
	// one the cut was aimed at — noteConn must close it, and the stamp stands.
	sock, _ := net.Pipe()
	g.noteConn(host, sock)
	if _, rerr := sock.Read(make([]byte, 1)); rerr == nil {
		t.Fatal("the cut never reached the socket filed after it")
	}
	if !g.CutSince(host, began) {
		t.Fatal("delivering the cut lost the stamp")
	}

	// And the cut is generation-bound: the next holder on this host is born
	// clean — its socket registers and stays open. (This is the half that
	// keeps a stale stamp from eating the resumed pass's own dial.)
	rel()
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = w.Write([]byte("ok"))
	}))
	defer srv.Close()
	h2 := strings.TrimPrefix(srv.URL, "http://")
	ip2, port2 := h2[:strings.LastIndex(h2, ":")], h2[strings.LastIndex(h2, ":")+1:]
	c := NewGatedStreamClient(3*time.Second, 3*time.Second, g, ClassBackground)
	c.DevicePort = port2
	if _, cerr := c.GetConfig(ip2); cerr != nil {
		t.Fatalf("the generation after the cut failed anyway: %v", cerr)
	}
}

// B3's actual wound: the hub's spec-list read dies on its own budget while the
// warm pass's next dial queues behind it; the release hands the lane to that
// waiter WITHOUT clearing the dead holder's filed socket, and the next noteConn
// closes the NEW holder's fresh socket for a registration it never made. The
// pass saw a bare "use of closed network connection" with no cut stamp anywhere
// — and paid a plane strike for the hub's own bookkeeping. The handoff must
// register the next holder's socket, not close it.
func TestHandoffRegistersTheNextBackgroundHoldersSocket(t *testing.T) {
	var n int64
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if atomic.AddInt64(&n, 1) == 1 {
			time.Sleep(300 * time.Millisecond) // the spec-list read, about to be abandoned
			_, _ = w.Write([]byte("slow"))
			return
		}
		_, _ = w.Write([]byte("fast")) // the resumed pass's pick
	}))
	defer srv.Close()
	host := strings.TrimPrefix(srv.URL, "http://")
	ip, port := host[:strings.LastIndex(host, ":")], host[strings.LastIndex(host, ":")+1:]

	g := NewDialGate()
	c := NewGatedStreamClient(5*time.Second, 4*time.Second, g, ClassBackground)
	c.DevicePort = port

	first := make(chan error, 1)
	go func() {
		_, err := c.GetConfig(ip)
		first <- err
	}()
	time.Sleep(100 * time.Millisecond) // holder 1 owns the lane, socket filed

	// The resumed plane dial queues behind it — then holder 1's release hands
	// the lane over while its dead socket is still filed against the lane.
	second := make(chan error, 1)
	go func() {
		_, err := c.GetConfig(ip)
		second <- err
	}()
	time.Sleep(50 * time.Millisecond) // waiter is in line before the release

	if err := <-first; err != nil {
		t.Fatalf("the slow holder's own request failed: %v", err)
	}
	select {
	case err := <-second:
		if err != nil {
			t.Fatalf("the request granted by handoff failed — noteConn closed its fresh socket: %v", err)
		}
	case <-time.After(3 * time.Second):
		t.Fatal("the handoff never granted the waiting dial")
	}
}

// Bench v1.9.16d (M7): the liveness sweep's status read queued behind the read-ahead pass
// on a board that had gone, was declined busy every tick, and the tile read "checking" for
// minutes. A Preempting status read (the hub's second ask when no fresh verdict stands)
// cuts the background holder and gets its answer.
func TestAPreemptingStatusReadCutsTheReadAhead(t *testing.T) {
	var slow atomic.Bool
	slow.Store(true)
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/api/v1/status" && slow.CompareAndSwap(true, false) {
			time.Sleep(6 * time.Second)
		}
		_, _ = io.WriteString(w, `{"state":"connected","fw":"v1.9.16","slot":"a","mac":"a1b2c3d4e5f6"}`)
	}))
	defer srv.Close()
	host := strings.TrimPrefix(srv.URL, "http://")
	ip, port := host[:strings.LastIndex(host, ":")], host[strings.LastIndex(host, ":")+1:]

	g := NewDialGate()
	bg := NewGatedStreamClient(10*time.Second, 8*time.Second, g, ClassBackground)
	bg.DevicePort = port
	go func() { _, _ = bg.GetConfig(ip) }()
	time.Sleep(150 * time.Millisecond)

	sweep := NewGatedClient(2*time.Second, g, ClassControl)
	sweep.DevicePort = port
	if _, err := sweep.Status(ip); !errors.Is(err, ErrLaneBusy) {
		t.Fatalf("the plain sweep read behind the pass answered %v; want ErrLaneBusy (the bench's case)", err)
	}
	began := time.Now()
	st, err := sweep.Preempting().Status(ip)
	if err != nil || st.MAC != "a1b2c3d4e5f6" {
		t.Fatalf("the preempting read answered %+v, %v", st, err)
	}
	if d := time.Since(began); d > 2*time.Second {
		t.Errorf("the preempting read waited %v behind the pass", d)
	}
}
