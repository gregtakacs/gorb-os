// wifi.js — the Firmware tab's Wi-Fi panel (wm-design §6, slice wm-6).
//
// The panel lives under the firmware rows of the manage view's Firmware face and
// moves this orb to another network by whichever route the board answers on:
// proxied doors over LAN, the serial door over the cable, and the orb's own
// hotspot as the last resort. A try is the orb's promise (wm-design §1.2): the
// new pair is committed only once it has a lease, so every flow here ends on a
// state the board itself reported — joined, back, or an honest timeout.
//
// One flow at a time, the pairFlow rule: every watcher carries wfGen, and any
// cancel, board switch or new flow bumps it, making the old watcher's next
// answer belong to nobody. The password lives in one variable inside a running
// flow, is never rendered, never logged, and is dropped the moment the flow ends.

let wfGen = 0;
let wfTimer = null;        // the pending wake-up, when a watch is running
let wfPass = "";           // one flow's password, kept out of the DOM after send
let wfScanTimer = null;    // the scan poll, while the orb is still looking
let wfScanTime = 0;        // when the running scan's first "still looking" came back
let wfRoute = "net";       // which route the running flow took, for the MAC hunt
let wfLastMac = "";        // the board the last paint drew
let wfRoutesOpen = false;  // the Change network press is showing its routes
let wfJoined = null;       // the last "joined" state the orb reported in this flow
let wfOldIp = "";          // the address the orb answered at when the move began
let wfResultMac = "";      // the board the result line speaks about

function wfStop() {
  wfGen++;                 // any answer still in flight belongs to the old flow
  wfPass = "";
  if (wfTimer) { clearTimeout(wfTimer); wfTimer = null; }
  if (wfScanTimer) { clearTimeout(wfScanTimer); wfScanTimer = null; }
  wfScanTime = 0;
}

// wifiPassOk is the try's password rule, told before anything is sent
// (wm-design §1.3, and the orb itself enforces the same rule): 8 to 63
// characters, or exactly 64 hex digits for a WPA3 enterprise pair. The empty
// password is open, which is legal and what an open network must carry.
function wifiPassOk(p) {
  if (p === "") return true;
  if (p.length >= 8 && p.length <= 63) return true;
  return p.length === 64 && /^[0-9a-fA-F]{64}$/.test(p);
}

// wifiOutcome is the ending a try state carries: back, joined or returning are
// the three the panel has a sentence for, and everything else (no answer, idle,
// a try still running) is not an ending yet.
function wifiOutcome(s) {
  if (!s || !s.state) return null;
  if (s.state === "back" || s.state === "joined" || s.state === "returning") return s.state;
  return null;
}

// wifiTryLine reads one console line. A running orb answers TRY with exactly one
// `TRY-STATE <json>` line (wm-design §1.1); wifiTryLine returns that line's
// decoded state, and null for every other line the console carries, so a whole
// captured console can be read for its verdict without trusting anything else.
function wifiTryLine(line) {
  const i = String(line).indexOf("TRY-STATE ");
  if (i < 0) return null;
  try { return JSON.parse(String(line).slice(i + 10)); } catch (e) { return null; }
}

function wfSay(text) {
  $("#mn-wifi-status").textContent = text;
}

// wfResult is a flow's ending, said under the Change network press where it outlives the
// flow (bench v1.9.16c, M6: the cable route closed back to the bare button and said nothing,
// because its last line sat in the chooser the ending hid). "" clears it. A result speaks
// about one board, and another board's card does not show it.
function wfResult(text) {
  const el = $("#mn-wifi-result");
  el.textContent = text || "";
  el.hidden = !text;
  wfResultMac = text ? wfMacKey(current.mac) : "";
}

function wfMacKey(mac) { return String(mac || "").toLowerCase().replace(/[^0-9a-f]/g, ""); }

// wifiJoinSilent reads the join door's answer for the one case that is not a failure: the
// orb starts the try at once and leaves this network, so the reply never arrives and the
// hub's proxy answers that the orb did not answer (502, or 504 from a gateway in between),
// or the request itself dies (null). Pure, for the suite.
function wifiJoinSilent(c) {
  return !c || c.status === 502 || c.status === 504;
}

// wfOrbCall is one proxied call to the board on view — GET with body undefined,
// POST with it — answered as {status, d} so the caller can read the code behind
// the sentence (409 while a try runs is a fact with its own words here). budgetMs, when
// given, is the most this one call may take: a poll that waits out the hub's whole
// device budget on an orb that is between networks is a poll that cannot see it land.
async function wfOrbCall(route, body, budgetMs) {
  const opts = body === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
  if (budgetMs && typeof AbortSignal !== "undefined" && AbortSignal.timeout) opts.signal = AbortSignal.timeout(budgetMs);
  const r = await hubFetch("/orb/" + encodeURIComponent(current.ip) + route, opts);
  let d = null;
  try { d = await r.json(); } catch (e) { d = null; }
  return { status: r.status, d: d };
}

// wfRefusal is the sentence a door's answer carries, or null when it answered well.
function wfRefusal(c) {
  if (c.status === 409) return W("hub.wifi.busy");
  if (c.status >= 200 && c.status < 300) return null;
  return said(c.d) || W("hub.pair.http-status", { status: c.status });
}

// wifiRoutes is the set of routes the card offers right now (v1.9.16 bench round 2,
// owner: one Change network flow that offers the route as it goes): this network while
// the hub has an address, the cable while one is attached, and the orb's own hotspot,
// which the network door asks for, while the address stands. Pure, for the suite.
function wifiRoutes(c) {
  const out = [];
  if (c && c.ip) out.push("net");
  if (c && c.port) out.push("usb");
  if (c && c.ip) out.push("hotspot");
  return out;
}

// wifiPaint answers the panel from the card as it stands. Until the board's first status
// read has answered (current.answered, app.js's loadOrb) the panel says it is checking,
// rather than popping in late; then one Change network press, or the plug-in sentence when
// the board answers on neither route. The routes under the press follow the card live: a
// cable plugged in while the routes are up shows its route on the next fleet frame
// (paintFound -> gateFwButtons -> here), not only after a reload. Opening another board or
// pressing a tab re-runs it; a running flow is stopped when the board under it changes.
function wifiPaint() {
  const pane = $("#mn-fwcard");
  if (!pane || pane.hidden) return;              // dormancy: an unseen face says nothing
  if (!current.mac && !current.ip && !current.port) { $("#mn-wifi").hidden = true; return; }
  if (wfLastMac && wfLastMac !== current.mac) wfCloseFlow();
  wfLastMac = current.mac;
  if (wfResultMac && current.mac && wfMacKey(current.mac) !== wfResultMac) wfResult("");
  $("#mn-wifi").hidden = false;
  const routes = wifiRoutes(current);
  const has = (r) => routes.indexOf(r) >= 0;
  const loading = !current.answered && !has("usb");
  $("#mn-wifi-loading").hidden = !loading;
  $("#mn-wifi-change").hidden = loading || wfRoutesOpen || !routes.length;
  $("#mn-wifi-plug").hidden = loading || routes.length > 0;
  $("#mn-wifi-routes").hidden = !wfRoutesOpen;
  $("#mn-wifi-netroute").hidden = !has("net");
  $("#mn-wifi-usb").hidden = !has("usb");
  $("#mn-wifi-hotspot").hidden = !has("hotspot");
  const flowing = !$("#mn-wifi-chooser").hidden;
  $("#mn-wifi-netroute").setAttribute("aria-pressed", String(flowing && wfRoute === "net"));
  $("#mn-wifi-usb").setAttribute("aria-pressed", String(flowing && wfRoute === "usb"));
  if (wfRoutesOpen && !routes.length) wfCloseFlow();   // every route went away under the press
}

// The card's headline is what app.js repaints when the board on view changes, so
// its text is the seam: a change there re-fires the paint without app.js knowing. The
// Firmware face's own hidden flag is the other seam: a face shown by the tab router (not
// by a press) used to keep the panel unpainted until the tab was left and re-entered.
new MutationObserver(wifiPaint).observe($("#mn-orbname"), { childList: true, characterData: true, subtree: true });
new MutationObserver(wifiPaint).observe($("#mn-fwcard"), { attributes: true, attributeFilter: ["hidden"] });
document.querySelectorAll("#orb-tabs .tab").forEach((b) => b.addEventListener("click", wifiPaint));
wifiPaint();

// wfShowChooser opens the fold under whichever route the press came from, and
// wfCloseFlow is the only way out of it — cancel, an ending, or a board switch —
// so the password field is cleared on every exit (the pairFlow rule).
function wfShowChooser(route) {
  wfRoute = route;
  $("#mn-wifi-chooser").hidden = false;
  $("#mn-wifi-pass").value = "";
  $("#mn-wifi-net").textContent = "";
  wfSay(W("hub.wifi.scanning"));
}

function wfCloseFlow() {
  wfStop();
  wfRoutesOpen = false;
  $("#mn-wifi-chooser").hidden = true;
  $("#mn-wifi-routes").hidden = true;
  $("#mn-wifi-pass").value = "";
  $("#mn-wifi-pass").type = "password";
  $("#mn-wifi-net").textContent = "";
  $("#mn-wifi-rescan").disabled = false;
  wifiPaint();
}

// wfDrawNets fills the picker: every SSID once, a lock's word for a closed one,
// and the closed network keeping focus for the password rule's sake.
function wfDrawNets(nets) {
  const sel = $("#mn-wifi-net");
  sel.textContent = "";
  const seen = new Set();
  for (const n of nets || []) {
    if (seen.has(n.ssid)) continue;
    seen.add(n.ssid);
    const o = document.createElement("option");
    o.value = o.textContent = n.ssid;
    o.dataset.wifiOpen = n.open ? "1" : "";
    sel.appendChild(o);
  }
  if (!sel.children.length) wfSay(W("hub.wifi.none"));
  else wfSay("");
}

// wifiScanStill reads the scan door's answer: true while the orb says it is still
// looking. The orb's word is {"status":"scanning"} (h_wifi_scan in orb_net.c, the
// phone page reads the same key); v1.9.16 read `state`, so the first answer of every
// scan was taken as the list and drew "No networks found" (bench 6 and 7).
function wifiScanStill(d) {
  return !!(d && d.status === "scanning");
}

// wfScan runs the network route's look: the proxy's scan door, polled while the
// orb says it is still looking, and a Rescan asking for a fresh one. A scan
// during a try is the orb's 409, which is this panel's own busy sentence.
async function wfScan(gen, fresh) {
  if (gen !== wfGen) return;
  wfSay(W("hub.wifi.scanning"));
  $("#mn-wifi-rescan").disabled = true;          // bench round 2: no second look during a look
  let c;
  try {
    c = await wfOrbCall("/api/v1/wifi/scan" + (fresh ? "?fresh=1" : ""));
  } catch (e) {
    if (gen === wfGen) { wfSay(String((e && e.message) || e)); $("#mn-wifi-rescan").disabled = false; }
    return;
  }
  if (gen !== wfGen) return;
  const refused = wfRefusal(c);
  if (refused) { wfSay(refused); $("#mn-wifi-rescan").disabled = false; return; }
  if (wifiScanStill(c.d)) {
    if (!wfScanTime) wfScanTime = Date.now();
    if (Date.now() - wfScanTime < wfScanMax) {
      wfScanTimer = setTimeout(() => wfScan(gen, false), wfScanEvery);
      return;
    }
    wfScanTime = 0;
    wfSay(W("hub.wifi.none"));          // still looking after 20 s: Rescan asks again
    $("#mn-wifi-rescan").disabled = false;
    return;
  }
  wfScanTime = 0;
  $("#mn-wifi-rescan").disabled = false;
  wfDrawNets(c.d && c.d.networks);
}
const wfScanEvery = 1500;          // while the orb says "scanning", ask again (wm-design §4.1)
const wfScanMax = 20000;           // for at most this long
const wfTryEvery = 2000;           // the try's outcome poll on the network route
const wfTryMax = 90000;            // for at most this long
const wfUsbEvery = 3000;           // the cable route's answers cost a round-trip each
const wfFindEvery = 3000;          // the MAC hunt, after a joined or a silence
const wfFindMax = 90000;
const wfReadBudget = 2500;         // one try-state read: the orb answers in well under a second
const wfProbeAfter = 2000;         // a silent try door this long into the move: ask the old address

// wfTry runs the shared Try press for either route: the password rule first,
// then the move ask (§7's warning, through the hub's own modal), then the
// network's own join door or the cable's PROV line. What follows is a watch:
// §4.1's outcomes, in hub.wifi.* words, and §6's MAC hunt when a joined or a
// silence says the board is on the new network now.
async function wfTry() {
  const sel = $("#mn-wifi-net");
  const ssid = sel.value;
  // Bench v1.9.16d (OM-b): a Try with the list still filling did nothing and said nothing.
  if (!ssid) { wfSay(W("hub.wifi.pick-first")); return; }
  const pass = $("#mn-wifi-pass").value;
  if (!wifiPassOk(pass)) { wfSay(W("hub.wifi.pass-rule")); return; }
  wfStop();                          // one flow at a time: an old watch does not outrank this press
  const gen = wfGen;                 // this press speaks for the new epoch only
  if (!(await askConfirm({ body: W("hub.wifi.move-ask", { ssid: ssid }) }))) return;
  if (gen !== wfGen) return;               // the ask was dismissed after this line went away
  wfPass = pass;
  $("#mn-wifi-pass").value = "";
  wfJoined = null;
  wfOldIp = current.ip || "";
  wfResult("");
  wfSay(W("hub.wifi.moving", { ssid: ssid }));
  if (wfRoute === "usb") { await wfUsbTry(gen, ssid); return; }
  let c = null;
  try { c = await wfOrbCall("/api/v1/wifi/join", { ssid: ssid, pass: wfPass }); } catch (e) { c = null; }
  wfPass = "";
  if (gen !== wfGen) return;
  // Bench v1.9.16c (M5): a move that worked was reported as "orb unreachable: Post …
  // context deadline exceeded", because the join's reply never comes back once the orb
  // has left. That silence is the expected answer: the watch below finds out how it ended.
  if (!wifiJoinSilent(c)) {
    const refused = wfRefusal(c);
    if (refused) { wfSay(refused); return; }
  }
  wfWatchTry(gen, ssid, () => wfNetTryState(gen));
}

// wfWatchTry is §4.1's one watch, shared by both routes: a state read every so
// often, for at most wfTryMax, network errors and refusals both counted as the
// silence they are — the board is off this network during a try, so an orb that
// does not answer yet is the expected answer. `back` and `joined` end it;
// `returning` ends it too, in the panel's words.
//
// The orb's own word is not the only one (bench v1.9.16d, M5: the orb said joined at 2.7 s
// and the panel said Moving for 80 s): while the try door is silent, the hub asks the
// address the orb left for a status carrying this board's MAC, and a status that names the
// network asked for is the move done.
function wfWatchTry(gen, ssid, read) {
  const start = Date.now();
  const stop = start + wfTryMax;
  let last = null;
  const step = async () => {
    wfTimer = null;
    if (gen !== wfGen) return;
    // Bench v1.9.16e (M5): the orb said joined and the panel said Moving 32 s on, a try read
    // hung to its budget, then a probe behind it. Once the probe's turn has come it goes
    // FIRST (it is the hub dialling the address the orb left, answered in a fraction of a
    // second) and the try door's read, which can hang to its budget, only after it. They
    // are not asked together: a read of the orb's own door takes the orb's lane from any
    // hub dial in flight, the probe's included.
    let s = null;
    if (wfOldIp && Date.now() - start >= wfProbeAfter) {
      const d = await wfWhere([wfOldIp]);
      if (gen !== wfGen) return;
      if (d && d.ssid && d.ssid === ssid) s = { state: "joined", ssid: ssid, ip: d.ip };
    }
    if (!s) {
      s = await read();
      if (gen !== wfGen) return;
    }
    if (s) last = s;
    const end = wifiOutcome(last);
    if (end) { wfReport(gen, last); return; }
    if (Date.now() >= stop) { wfRanOut(gen, last); return; }
    wfTimer = setTimeout(step, wfTryEvery);
  };
  step();
}

function wfNetTryState() {
  return wfOrbCall("/api/v1/wifi/try", undefined, wfReadBudget).then((c) => (c.status === 200 ? c.d : null), () => null);
}

// wfWhere asks the hub for the board on view at the named addresses, live: the hub dials
// each (and the fleet's address for this MAC) and answers the first whose status carries
// this board's MAC, {ip, mac, ssid}. null when nothing answered as this board. The answer
// is the hub's envelope, {ok, data}; v1.9.16d read `d.ip` off the envelope itself, so the
// hunt never found anything (M5, M6).
async function wfWhere(tries) {
  const url = (current.mac ? "/api/orb/where?mac=" + encodeURIComponent(current.mac)
    : "/api/orb/where?ip=" + encodeURIComponent(current.ip || "")) +
    "&try=" + encodeURIComponent(tries.filter(Boolean).join(","));
  try {
    const r = await hubFetch(url);
    const f = await r.json().catch(() => null);
    if (r.status !== 200 || !f || f.ok !== true || !f.data || !f.data.ip) return null;
    return f.data;
  } catch (e) { return null; }
}

// wfReport speaks an ending the board itself reported (§4.1): back keeps the
// chooser open for another go, joined starts the MAC hunt, and returning says
// what the board said it was doing.
function wfReport(gen, s) {
  if (s.state === "back") {
    wfPass = "";
    wfSay(W("hub.wifi.back", { ssid: s.ssid, why: s.why, from: s.from }));
    return;
  }
  if (s.state === "joined") {
    wfJoined = s;
    wfSay(W("hub.wifi.joined", { ssid: s.ssid, ip: s.ip }));
    wfFind(gen);
    return;
  }
  wfSay(W("hub.wifi.returning", { ssid: s.ssid, why: s.why, from: s.from }));
}

// wfRanOut is the watch's deadline: the board never said. A board that last said
// returning is going back (the ladder keeps working); a board silent all along
// most likely joined and is simply out of reach from here (§4.1's lost, told as
// §6's hunt).
function wfRanOut(gen, last) {
  if (last && last.state === "returning") {
    wfSay(W("hub.wifi.returning", { ssid: last.ssid, why: last.why, from: last.from }));
    return;
  }
  wfFind(gen, null);
}

// wfFind is §6's hunt, live: every 3 s for at most 90 the hub dials the address the orb
// reported (joined.ip), the one it left, and the fleet's address for its MAC, and the first
// that answers as this board ends it (bench v1.9.16d, M5/M6: the orb answered at the same
// address in 0.2 s and the panel said it was not on this network). Found, the card opens
// at the address and the result says so; only when nothing answered in the whole hunt does
// the result say the orb does not answer this computer.
function wfFind(gen) {
  wfPass = "";
  const target = $("#mn-wifi-net").value || "";
  const stop = Date.now() + wfFindMax;
  const step = async () => {
    wfTimer = null;
    if (gen !== wfGen) return;
    wfSay(W("hub.wifi.looking"));
    const joined = wfJoined;
    const d = await wfWhere([joined && joined.ip, wfOldIp, current.ip]);
    if (gen !== wfGen) return;
    if (d && d.ip) {
      // Same address: the card stays as it is and re-reads the board. Another address
      // reopens the card there and comes back to this face, where the result is said.
      if (d.ip !== current.ip) {
        openOrbByIP(d.ip, current.mac, current.row);
        if (typeof showTab === "function") showTab("fw");
      } else if (typeof loadOrb === "function") loadOrb(true);
      wfCloseFlow();
      wfResult(W("hub.wifi.moved", { ssid: d.ssid || (joined && joined.ssid) || target, ip: d.ip }));
      return;
    }
    if (Date.now() >= stop) {
      wfCloseFlow();
      wfResult(joined && joined.ip
        ? W("hub.wifi.moved-not-here", { ssid: joined.ssid || target, ip: joined.ip })
        : W("hub.wifi.not-found", { ssid: target }));
      return;
    }
    wfTimer = setTimeout(step, wfFindEvery);
  };
  step();
}

// wfUsbCmd drives one serial command through the hub's wired door and returns its
// result frame — the same NDJSON stream the forget dialog and the join form read,
// read here for the one frame that carries the verdict. A stream error (a hub
// answer of "log" frames with no result, a refused port) comes back as null.
async function wfUsbCmd(command, extra) {
  let result = null, error = null;
  await streamPost("/api/orb/cmd", Object.assign({ port: current.port, command: command }, extra || {}), (ev) => {
    if (ev.result) result = ev.result;
    else if (ev.error) error = said(ev) || String(ev.error);
  });
  if (!result && error) throw new Error(error);
  return result;
}

// wfUsbScan is the cable's look: one SCAN round-trip, its answer the PROVSCAN
// rows the hub already parsed.
async function wfUsbScan(gen) {
  if (gen !== wfGen) return;
  wfSay(W("hub.wifi.scanning"));
  $("#mn-wifi-rescan").disabled = true;
  let res;
  try { res = await wfUsbCmd("scan"); }
  finally { if (gen === wfGen) $("#mn-wifi-rescan").disabled = false; }
  if (gen !== wfGen) return;
  wfDrawNets(res && res.networks);
}

// wfUsbTry writes the pair over the lead and watches TRY on the same door: the
// board's own PROV-NAK is the only refusal it gives, `trying` among them.
async function wfUsbTry(gen, ssid) {
  const res = await wfUsbCmd("try", { mac: current.mac, ssid: ssid, pass: wfPass });
  wfPass = "";
  if (gen !== wfGen) return;
  if (!res || !res.ack) {
    wfSay(res && res.nak === "trying" ? W("hub.wifi.busy")
      : W("hub.wifi.failed", { why: (res && res.nak) || W("hub.pair.http-status", { status: 0 }) }));
    return;
  }
  wfWatchTry(gen, ssid, () => wfUsbTryState());
}

function wfUsbTryState() {
  return wfUsbCmd("trystate").then((res) => (res && res.try) || null, () => null);
}

// The hotspot is the last resort, and it is the orb page's own door: restart as
// its own access point with a code on the glass. The hub only relays it, and the
// ask is the panel's (§7), never the browser's.
async function wfHotspot() {
  wfStop();                    // the last resort outranks a running flow, and takes its watchers down
  const gen = wfGen;
  if (!(await askConfirm({ body: W("hub.wifi.hotspot-ask") }))) return;
  if (gen !== wfGen) return;
  const c = await wfOrbCall("/api/v1/reprov", {});
  if (gen !== wfGen) return;
  const refused = wfRefusal(c);
  wfSay(refused || (said(c.d) || W("hub.wifi.looking")));
}

// wfStartRoute opens the network chooser on one route; pressing the other route while
// it runs starts over on that one (the generation retires the old flow's answers).
function wfStartRoute(route) {
  wfStop();
  const gen = wfGen;
  wfShowChooser(route);
  wifiPaint();
  const look = route === "usb" ? wfUsbScan(gen) : wfScan(gen, true);
  look.catch((e) => { if (gen === wfGen) wfSay(String((e && e.message) || e)); });
}

// The one Change network press: it offers the routes the card has, and goes straight on
// when there is only one way to the orb (a board on a cable with no address).
$("#mn-wifi-change").onclick = () => {
  wfStop();
  wfResult("");
  wfRoutesOpen = true;
  wifiPaint();
  const routes = wifiRoutes(current);
  if (routes.length === 1 && routes[0] !== "hotspot") wfStartRoute(routes[0]);
};
$("#mn-wifi-netroute").onclick = () => wfStartRoute("net");
$("#mn-wifi-usb").onclick = () => wfStartRoute("usb");
$("#mn-wifi-hotspot").onclick = wfHotspot;
$("#mn-wifi-rescan").onclick = () => {
  const gen = wfGen;
  if (wfRoute === "usb") wfUsbScan(gen).catch((e) => { if (gen === wfGen) wfSay(String((e && e.message) || e)); });
  else wfScan(gen, true).catch((e) => { if (gen === wfGen) wfSay(String((e && e.message) || e)); });
};
$("#mn-wifi-try").onclick = () => wfTry().catch((e) => {
  wfPass = "";
  wfSay(String((e && e.message) || e));
});
$("#mn-wifi-cancel").onclick = wfCloseFlow;
// The password's reveal is the join form's (app.js wires #mn-wifi-pass-show with it).
// The password is hidden until a closed network is picked; an open one says so
// by hiding the field, which is §4.1's rule kept in the DOM rather than a sentence.
$("#mn-wifi-net").onchange = () => {
  const o = $("#mn-wifi-net").selectedOptions[0];
  $("#mn-wifi-pass").hidden = !!(o && o.dataset.wifiOpen === "1");
};
