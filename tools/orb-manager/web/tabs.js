// tabs.js — the orb view's six faces, dormant until opened.
//
// app.js owns the page's bones; this file owns the tab SHAPE: the router, the
// one-request-per-tab-per-board discipline, the /timezone picker ported to the
// manager, the apps ledger with its sub-tabs, the card file manager, and the
// LAN arm of the reset dialog. It loads after app.js and rebinds the few
// handlers whose old single-tab behavior it replaces (the reset button, the
// Wi-Fi face's availability). Every request this file makes answers to a tab the
// operator opened for THIS board — no face prefetches another's data.
"use strict";

let tabNow = "orb";
const tabLoaded = new Set();
let badgesFor = "";   // the board warmBadges last counted for
let fwStamp = "";              // status's fw line, for the doors that gate on it

// tabOffered is the smaller question tabPaneVisible never answers: does this
// board have the means to serve this face at all? Wi-Fi is the only face with
// an outward requirement — with no address there is nothing to point a scan or
// a join at, and the button is withdrawn rather than opened onto a dead picker.
// A cable-only board is provisioned from the New Orb flow over the lead, which
// is a different door on a different face, and it stays reachable there.
function tabOffered(name) {
  if (name === "wifi") return !!current.ip;
  return true;
}

// showTab is the whole router: it withdraws unofferable buttons, keeps the
// operator's choice when it can be honored, and falls back to the Orb face when
// it cannot (the common arrival is a board losing its lease under an open Wi-Fi
// face, which orbTabsStatus reports here on the next status read).
function showTab(name) {
  if (!tabOffered(name)) name = "orb";
  // Leaving the Themes face retires its preview queue. A queued plane is a page
  // dial the hub may not cut, so a queue left streaming under the Wi-Fi face
  // holds the lane against the scan the operator just asked for, and the scan
  // comes back "orb busy" (bench, 2026-10-31). Un-loading the face makes the
  // way back a fresh read; the planes already fetched answer from the hub's
  // cache, so the return costs the list read and nothing more.
  if (tabNow === "themes" && name !== "themes") {
    clearPreviewQueue();
    tabLoaded.delete("themes");
  }
  tabNow = name;
  document.querySelectorAll("#orb .tabpane").forEach((p) => {
    p.hidden = !tabPaneVisible(p, name);
  });
  document.querySelectorAll("#orb-tabs .tab").forEach((b) => {
    b.hidden = !tabOffered(b.dataset.tab);
    b.classList.toggle("on", b.dataset.tab === name);
  });
  // The press itself is news to the hub's read-ahead pass, even when the face
  // needs no fetch here to draw it (the tab was already loaded for this board).
  // The POST carries which face the hand just chose; the pass reorders its
  // remaining card reads around it at its next dial. Fire and forget at face
  // value: a lost beat means one pass keeps its old order, never a broken face.
  if (current.ip) {
    themePost("/api/theme/warm", { ip: current.ip, face: name }, 8000).catch(() => {});
  }
  if (name === "apps") lazyTab("apps", loadApps);
  else if (name === "themes") lazyTab("themes", themeOpen);
  else if (name === "wifi") lazyTab("wifi", wifiOpen);
  else if (name === "orb") lazyTab("home", () => {
    loadPlaces().catch(() => {});
    loadMaps().catch(() => {});
    return loadHome();
  });
  else if (name === "pair") lazyTab("pair", pairOpen);
}

// wifiOpen is the Wi-Fi face's first request, and it asks for the cached table
// rather than fresh: the board runs a scan at boot and holds the result until
// someone re-arms it, so opening the face costs one cheap read, and the Rescan
// button is what pays for a new sweep of the air.
function wifiOpen() {
  return loadNetworks(false);
}

// themeOpen is the Themes face's first request. The listing is the device's own
// (the hub's /api/theme/list wraps GET /api/v1/sd), and app.js owns the card:
// previews, the store press, the refusal witnesses. This face only decides WHEN
// the read happens — on a press, never on the Apps face's coattails.
function themeOpen() {
  return loadThemes(current.ip);
}

function tabPaneVisible(p, name) {
  return p.dataset.tab === name;
}

function lazyTab(key, fn) {
  if (tabLoaded.has(key) || !current.ip) return;
  tabLoaded.add(key);
  Promise.resolve().then(fn).catch(() => tabLoaded.delete(key));
}

// cardChanged is the aftertaste of every flow that moves bytes off or onto the
// card. The Apps and Themes faces both draw the card's own contents, so a file
// erased under the Files face — or an .orbapp pulled off the dial — leaves their
// ledgers describing a card that no longer exists, and the operator watches a
// stale "Remove from card" button until a page reload says otherwise. Un-load
// both faces here, the same ledger tabRearm clears across a reboot: the next
// press pays one fresh read and shows the truth. The face already on screen is
// refreshed by its own flow, which calls this beside that refresh.
function cardChanged() {
  tabLoaded.delete("apps");
  tabLoaded.delete("themes");
}

// tabRearm is the answer to "the orb just came back". A board that went silent
// and now answered was rebooted by somebody — an update the hub staged, a
// factory reset, a radio that dropped. Every face loaded across that silence
// holds facts about a boot that has ended, so app.js's return-from-wake clears
// the ledger here and re-fires the face under the operator's hand. The other
// faces are simply un-loaded: they fetch fresh the moment they are pressed.
function tabRearm() {
  tabLoaded.clear();
  badgesFor = "";
  showTab(tabNow);
}

// orbTabsReset re-arms dormancy whenever a DIFFERENT board opens: last orb's
// apps, zones, files and themes are this orb's facts, and a stale paint is a
// wrong paint. app.js calls it from openOrbByIP before the first loadOrb.
function orbTabsReset() {
  tabLoaded.clear();
  badgesFor = "";
  stopHomeWake();                 // last orb's home wait is not this orb's promise
  homeClearPend();                // nor is a point proposed to it
  stopPairPoll();                 // nor is a handshake watched across a board change
  pairKnownFor = "";
  pairBar(false);
  $("#pr-code").hidden = true;
  $("#pr-form").hidden = true;
  $("#pr-newkey").hidden = true;  // until this board's status says its keys are on
  $("#pr-key").hidden = true;
  $("#pr-key-value").textContent = "";
  themeFaceReset();
  appList = null; appsSub = "clock"; cardApps = []; appData = null;
  fwStamp = "";
  tabNow = "orb";
  // A typed SSID from the last board is that board's intent, not this one's.
  $("#j-manual").value = "";
  document.querySelectorAll("#orb .tabpane").forEach((p) => { p.hidden = true; });
  document.querySelectorAll("#orb-tabs .tab").forEach((b) => {
    b.hidden = !tabOffered(b.dataset.tab);
    b.classList.toggle("on", b.dataset.tab === "orb");
  });
}

// orbTabsStatus is loadOrb's hook: the stamp gates the LAN reset door, the
// open faces refresh themselves against the truth this read carries, and the
// shape re-asserts — a board that lost its address loses the Wi-Fi face out
// from under whoever was standing on it, and lands back on Orb.
function orbTabsStatus(st) {
  fwStamp = (st && st.fw) || "";
  pairAuthSeen(!!(st && st.auth === 1));   // the switch-over bar reads the same line
  pairKeysSeen(!!(st && st.keys === true));
  showTab(tabNow);   // re-assert the shape; the faces themselves refresh on press
  warmBadges();
}

// warmBadges counts the Apps and Themes updates once per opened board, so the tabs
// carry their amber numbers before either face is pressed (owner, 2026-11-09). The
// Apps face is cheap and loads whole; Themes counts from data and paints nothing,
// since its face queues previews that must not run under another face.
function warmBadges() {
  if (!current.ip || badgesFor === current.ip) return;
  badgesFor = current.ip;
  lazyTab("apps", loadApps);
  if (tabNow !== "themes" && typeof themeBadgePass === "function") themeBadgePass(current.ip).catch(() => {});
}

document.querySelectorAll("#orb-tabs .tab").forEach((b) => {
  b.onclick = () => showTab(b.dataset.tab);
});

// ---- face: Orb — the home location (flight-tracker-design §6.4) --------------
// One OS setting: where the orb is. It sets the zone, and every app that needs a
// position reads it (the flight tracker through its location cap). There is no
// zone picker here any more (owner ruling 2026-11-01): the location drives the
// zone.
//
// Two steps. Every source only PROPOSES a point:
//   * a city from the orb's own list (web/cities.json, baked by
//     tools/make_cities.py from the rows orb_cities.c is baked from),
//   * this browser's location,
//   * a click on the map,
//   * typed coordinates.
// The orb previews it (GET /api/v1/home?lat=&lon=): the place and zone it would
// store, and the point itself, which is what the map pins. Set home then posts that
// point, and the orb takes the zone with it. (Plus codes were accepted until v1.8.2;
// the owner dropped them, app-platform-plan §67.1: nobody will type one.)
const homeURL = (q) => "/orb/" + encodeURIComponent(current.ip) + "/api/v1/home" + (q || "");
let homeMap = null;
let homeMark = null;
let homePend = null;          // the orb's preview of the proposed point, or null
let homeAsk = 0;              // the newest preview asked for; older answers are dropped
let homeCities = null;

// The zone's offset now, from this browser's IANA data: the orb's newlib has
// none, and every desktop browser has all of it.
const _tzoc = {};
function tzOffAt(zn, ms) {
  const k = zn + "|" + Math.floor(ms / 864e5), c = _tzoc[k];
  if (c !== undefined) return c;
  let o = null;
  try {
    const a = new Intl.DateTimeFormat("en-US", { timeZone: zn, hourCycle: "h23", year: "numeric",
      month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit"
    }).formatToParts(new Date(ms));
    const p = {};
    for (const x of a) p[x.type] = x.value;
    let h = parseInt(p.hour, 10); if (h === 24) h = 0;
    o = Math.round((Date.UTC(+p.year, p.month - 1, +p.day, h, +p.minute, +p.second) - ms) / 60000);
  } catch (e) { o = null; }
  _tzoc[k] = o;
  return o;
}
function tzHm(m) {
  if (m == null || isNaN(m)) return "GMT?";
  const s = m < 0 ? "-" : "+";
  m = Math.abs(m);
  return "GMT" + s + String("0" + Math.floor(m / 60)).slice(-2) + ":" + String("0" + (m % 60)).slice(-2);
}
const homeZone = (zone, off) => W("hub.loc.zone-tzhm-now", { zone: zone, tzhm: tzHm(off) });
const homeAt = (lat, lon) => (+lat).toFixed(6) + ", " + (+lon).toFixed(6);

function homeLine(d) {
  const h = d && d.home;
  if (!h || !h.set) return W("hub.loc.no-location-set-the-clock-shows", { homezone: homeZone(d && d.zone_label || "UTC", d && d.tz_offset) });
  return (h.follows ? W("hub.loc.place-homeat-homezone", { place: h.place, homeat: homeAt(h.lat, h.lon), homezone: homeZone(d.zone_label || d.tz, d.tz_offset) }) : W("hub.loc.place-homeat-homezone-set-apart-from", { place: h.place, homeat: homeAt(h.lat, h.lon), homezone: homeZone(d.zone_label || d.tz, d.tz_offset) }));
}

// The home read can die the way every slow read of a booting board dies: the
// dial mid-boot or mid-theme-draw, its httpd accepting and answering nothing
// until the 8 s device budget gives up (owner, 2026-10-28: connected onto an orb
// that had just rebooted onto a stored theme; status answered, this read timed
// out). app.js's orbWake only re-dials when the STATUS read fails, so a board
// that answers status and starves this read would leave the card parked on a
// promise no mechanism owned. This ladder is that mechanism — 5 s a beat,
// retired the moment the card opens another orb or the read lands.
let homeWakeTmr = 0;
let homeWakeTok = "";
let homeWakeN = 0;
const HOME_WAKE_MAX = 24;   // ≈ a boot, SNTP and a big theme draw, at 5 s a beat

function stopHomeWake() {
  if (homeWakeTmr) { clearTimeout(homeWakeTmr); homeWakeTmr = 0; }
}

async function loadHome(retry) {
  if (!current.ip) return;
  if (!retry) { stopHomeWake(); homeWakeN = 0; }   // a fresh read starts a new wait
  const cur = $("#home-cur");
  try {
    const d = await readDeviceJSON(await hubFetch(homeURL()));
    cur.textContent = homeLine(d);
    tabLoaded.add("home");   // a wake re-dial that lands restores the mark lazyTab dropped
    stopHomeWake();
    homeShow(d);
    return d;
  } catch (e) {
    // Name the failure, re-dial on the boot's clock, and re-throw so lazyTab
    // drops its mark and a press works even mid-ladder.
    const say = e && e.message ? e.message : String(e);
    if (pairRefused(say)) {
      // v1.9.2 §9 (ruling 10): the board answered, and what it answered was a refusal. A refusal
      // is not the mid-boot this ladder was built to wait out, and every beat of it holds one of
      // the orb's five httpd sessions — the engine behind the `5 of 5 sessions open` flood. So
      // the ladder retires here and the card says the orb's own sentence; opening this card again,
      // or reloading the page, is what starts a fresh read.
      stopHomeWake();
      cur.textContent = pairRefusalText(say);
      throw e;
    }
    cur.textContent = W("hub.loc.the-location-did-not-load-message", { message: say });
    const tok = current.mac || current.ip;
    if (tok !== homeWakeTok) { homeWakeTok = tok; homeWakeN = 0; }   // a different card resets the wait
    if (homeWakeN < HOME_WAKE_MAX && !homeWakeTmr) {
      homeWakeTmr = setTimeout(() => {
        homeWakeTmr = 0;
        if ((current.mac || current.ip) !== homeWakeTok) return;     // a different card is open now
        if (++homeWakeN > HOME_WAKE_MAX) {
          cur.textContent = W("hub.loc.the-location-stopped-re-reading");
          return;
        }
        loadHome(true).catch(() => {});
      }, 5000);
    }
    throw e;
  }
}

// Leaflet (BSD-2, vendored under web/vendor/leaflet) loads with the face, so a
// hub that never opens it never parses it. Tiles are OpenStreetMap's, fetched by
// this browser; the attribution is theirs to require.
function homeLeaflet() {
  if (window.L) return Promise.resolve(window.L);
  return new Promise((ok, bad) => {
    const css = document.createElement("link");
    css.rel = "stylesheet"; css.href = "/web/vendor/leaflet/leaflet.css";
    document.head.appendChild(css);
    const js = document.createElement("script");
    js.src = "/web/vendor/leaflet/leaflet.js";
    js.onload = () => ok(window.L);
    js.onerror = () => bad(new Error(W("hub.loc.the-map-library-did-not-load")));
    document.head.appendChild(js);
  });
}

async function homeMapReady() {
  if (homeMap) { homeMap.invalidateSize(); return homeMap; }
  const L = await homeLeaflet();
  if (homeMap) return homeMap;     // two callers raced the first load
  L.Icon.Default.imagePath = "/web/vendor/leaflet/images/";
  homeMap = L.map($("#home-map")).setView([20, 0], 2);
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 18,
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
  }).addTo(homeMap);
  homeMap.on("click", (ev) => homePropose("?lat=" + (+ev.latlng.lat.toFixed(6)) +
    "&lon=" + (+(((ev.latlng.lng + 540) % 360) - 180).toFixed(6)), W("hub.loc.the-pin"), false));
  return homeMap;
}

// One marker, always the point in question: the proposal while there is one,
// else the stored home. A map that shows anything else is lying about what Set
// home would do.
async function homePin(lat, lon, recentre) {
  let map;
  try { map = await homeMapReady(); } catch (e) { $("#home-msg").textContent = e.message; return; }
  if (lat == null) {
    if (homeMark) { homeMark.remove(); homeMark = null; }
    return;
  }
  if (homeMark) homeMark.setLatLng([lat, lon]); else homeMark = window.L.marker([lat, lon]).addTo(map);
  if (recentre) map.setView([lat, lon], Math.max(map.getZoom(), 9));
}

function homeShow(d) {
  if (homePend) return;            // the proposal owns the map until it is set or replaced
  const h = d && d.home;
  homePin(h && h.set ? h.lat : null, h && h.set ? h.lon : null, true);
}

function homeClearPend() {
  homePend = null;
  homeAsk++;
  $("#home-next").hidden = true;
}

// Step one, for every source: ask the orb what this point would become, pin
// that point, and show it beside the Set button with its zone and the zone's
// offset today.
// name: a city picked from the hub's list keeps its own name; the orb's table only knows
// the big ones and would call a town "200 km N of Grand Rapids"
async function homePropose(query, what, recentre, name) {
  const ask = ++homeAsk;
  const msg = $("#home-msg");
  msg.textContent = W("hub.loc.asking-the-orb-about-what", { what: what });
  try {
    const d = await readDeviceJSON(await hubFetch(homeURL(query)));
    if (ask !== homeAsk) return;   // a newer proposal won
    const p = d && d.proposal;
    if (!p) throw new Error(W("hub.loc.the-orb-sent-no-preview"));
    if (name) { p.place = fitUtf8(String(name).replace(/["\\]/g, ""), 39); p.named = true; }
    homePend = p;
    await homePin(p.lat, p.lon, recentre);
    $("#home-pend").textContent = (p.exact ? W("hub.loc.place-homeat-zone-homezone", { place: p.place, homeat: homeAt(p.lat, p.lon), homezone: homeZone(p.zone, tzOffAt(p.zone, Date.now())) }) : W("hub.loc.place-homeat-zone-homezone-the-orb", { place: p.place, homeat: homeAt(p.lat, p.lon), homezone: homeZone(p.zone, tzOffAt(p.zone, Date.now())) }));
    $("#home-next").hidden = false;
    msg.textContent = "";
  } catch (e) {
    if (ask === homeAsk) msg.textContent = W("hub.loc.the-orb-could-not-place-what-message", { what: what, message: e.message });
  }
}

// Step two: store the previewed point. The zone comes with it.
$("#home-set").onclick = async () => {
  const p = homePend;
  if (!p) return;
  const msg = $("#home-msg");
  msg.textContent = W("hub.loc.setting-place", { place: p.place });
  try {
    const d = await readDeviceJSON(await hubFetch(homeURL(), {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(p.named ? { lat: p.lat, lon: p.lon, place: p.place } : { lat: p.lat, lon: p.lon }),
    }));
    homeClearPend();
    $("#home-cur").textContent = homeLine(d);
    homeShow(d);
    msg.textContent = W("hub.loc.location-set-place-clock-on-homezone", { place: d.home.place, homezone: homeZone(d.zone_label || d.tz, d.tz_offset) });
    pullFound();
    mapsFailed = "";
    autoMaps();                                   /* its new maps are made now, the old ones go */
  } catch (e) {
    msg.textContent = W("hub.apps.the-orb-refused-it-message", { message: e.message });
  }
};

$("#home-clear").onclick = async () => {
  const msg = $("#home-msg");
  try {
    const d = await readDeviceJSON(await hubFetch(homeURL(), {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ clear: true }),
    }));
    homeClearPend();
    $("#home-cur").textContent = homeLine(d);
    homeShow(d);
    msg.textContent = W("hub.loc.location-forgotten-the-clock-keeps");
    autoMaps();
  } catch (e) {
    msg.textContent = W("hub.apps.the-orb-refused-it-message", { message: e.message });
  }
};

$("#home-loc").onclick = () => {
  const msg = $("#home-msg");
  if (!navigator.geolocation || !window.isSecureContext) {
    msg.textContent = W("hub.loc.this-browser-will-only-share-its");
    return;
  }
  msg.textContent = W("hub.loc.asking-this-browser-where-it-is");
  navigator.geolocation.getCurrentPosition(
    (p) => homePropose("?lat=" + (+p.coords.latitude.toFixed(6)) + "&lon=" + (+p.coords.longitude.toFixed(6)),
      W("hub.loc.this-browser-s-location"), true),
    (e) => { msg.textContent = W("hub.loc.the-browser-did-not-say-message-2", { message: e.message || "denied" }); },
    { enableHighAccuracy: false, timeout: 15000, maximumAge: 600000 });
};

function fitUtf8(s, max) {
  const enc = new TextEncoder();
  let out = "";
  for (const ch of String(s)) {
    if (enc.encode(out + ch).length > max) break;
    out += ch;
  }
  return out;
}
// a place setting's stored form: "Name|lat,lon", the name giving way to the coordinates
const PLACE_MAX = 31;
function placeValue(name, lat, lon) {
  const c = "|" + (+lat).toFixed(2) + "," + (+lon).toFixed(2);
  const nm = String(name || "").replace(/[|"\\]/g, "").trim() || W("hub.loc.place");
  return fitUtf8(nm, Math.max(1, PLACE_MAX - c.length)) + c;
}
// Typing lists the matching cities at once; Enter takes the first, or reads coordinates,
// which the orb names the way it names a home (GET /api/v1/home's
// proposal, which stores nothing); this browser's location works the same. A pick waits
// beside its Save with its name editable, as Home's waits beside Set location.
function placeSearch(app, id, help, write, msg, encode) {
  encode = encode || placeValue;
  const side = document.createElement("div");
  side.className = "locside";
  const q = document.createElement("input");
  q.placeholder = W("hub.page.a-city-or-33-4484-112-074");
  q.autocomplete = "off";
  q.setAttribute("aria-label", W("hub.loc.app-field-find-a-city-or-type", { app: app.title || app.slug, field: help.label || id }));
  const hits = document.createElement("div");
  hits.className = "tzlist"; hits.setAttribute("role", "listbox"); hits.hidden = true;
  const btns = document.createElement("div");
  btns.className = "locbtns";
  const here = document.createElement("button"), clr = document.createElement("button");
  here.type = clr.type = "button";
  here.className = clr.className = "ghost";
  here.textContent = W("hub.page.use-this-browser-s-location"); here.title = W("hub.page.ask-this-browser-where-it-is");
  clr.textContent = W("hub.loc.clear"); clr.title = W("hub.loc.forget-this-place");
  btns.append(here, clr);
  const next = document.createElement("div");
  next.className = "locnext"; next.hidden = true;
  const pendAt = document.createElement("span"), nm = document.createElement("input"), save = document.createElement("button");
  nm.size = 16; nm.autocomplete = "off"; nm.style.width = "12em";
  nm.setAttribute("aria-label", W("hub.loc.the-name-the-orb-shows-for-this-place"));
  nm.title = W("hub.loc.the-name-the-orb-shows-the-orb-keeps", { placemax: PLACE_MAX });
  save.type = "button"; save.className = "primary"; save.textContent = W("hub.page.save");
  next.append(nm, pendAt, save);
  side.append(q, hits, btns, next, msg);
  let pend = null, ask = 0;
  const show = (list) => {
    hits.innerHTML = "";
    hits.hidden = !list.length;
    for (const c of list) {
      const b = document.createElement("button");
      b.type = "button"; b.className = "tzrow"; b.setAttribute("role", "option");
      b.textContent = cityLabel(c);
      b.onclick = () => { q.value = cityLabel(c); show([]); propose(c[2], c[3], c[0]); };
      hits.appendChild(b);
    }
  };
  const propose = (lat, lon, name) => {
    pend = { lat: +lat, lon: +lon };
    nm.value = name;
    pendAt.textContent = pend.lat.toFixed(2) + ", " + pend.lon.toFixed(2);   /* what the orb keeps */
    next.hidden = false;
    msg.textContent = "";
    nm.focus();
  };
  // coordinates: the orb's proposal names the point ("near Lansing")
  const ask_orb = async (query, what) => {
    const my = ++ask;
    msg.textContent = W("hub.loc.asking-the-orb-about-what", { what: what });
    try {
      const d = await readDeviceJSON(await hubFetch(homeURL(query)));
      if (my !== ask) return;
      const p = d && d.proposal;
      if (!p) throw new Error(W("hub.loc.the-orb-sent-no-preview"));
      propose(p.lat, p.lon, p.place);
    } catch (e) {
      if (my === ask) msg.textContent = W("hub.loc.the-orb-could-not-place-what-message", { what: what, message: e.message });
    }
  };
  q.addEventListener("input", async function () {
    const v = this.value.trim();
    if (v.length < 2 || v.includes("+") || HOME_COORDS.test(v) || /^[-+\d.,\s]+$/.test(v)) { show([]); return; }
    try { await homeCityList(); } catch (e) { msg.textContent = e.message; return; }
    if (this.value.trim() === v) show(homeFind(v));
  });
  q.addEventListener("keydown", function (ev) {
    if (ev.key === "Escape") { show([]); return; }
    if (ev.key !== "Enter") return;
    ev.preventDefault();
    const v = this.value.trim();
    if (!v) return;
    const m = v.match(HOME_COORDS);
    if (m) { show([]); ask_orb("?lat=" + encodeURIComponent(m[1]) + "&lon=" + encodeURIComponent(m[2]), v); return; }
    const first = hits.firstChild;
    if (first) first.click();
    else msg.textContent = W("hub.loc.no-city-by-that-name-in-the-orb-s-2");
  });
  here.onclick = () => {
    if (!navigator.geolocation) { msg.textContent = W("hub.loc.this-browser-cannot-say-where-it-is"); return; }
    msg.textContent = W("hub.loc.asking-this-browser-where-it-is");
    navigator.geolocation.getCurrentPosition(
      (pos) => ask_orb("?lat=" + pos.coords.latitude.toFixed(5) + "&lon=" + pos.coords.longitude.toFixed(5), W("hub.loc.this-browser-s-location")),
      (e) => { msg.textContent = W("hub.loc.the-browser-did-not-say-message", { message: e.message }); },
      { timeout: 15000 });
  };
  save.onclick = () => {
    if (!pend) return;
    write(encode(nm.value.trim() || W("hub.loc.place"), pend.lat, pend.lon), "saving").then((ok) => {
      if (ok) { pend = null; next.hidden = true; q.value = ""; }
    });
  };
  nm.addEventListener("keydown", (ev) => { if (ev.key === "Enter") { ev.preventDefault(); save.click(); } });
  clr.onclick = () => { pend = null; next.hidden = true; show([]); write("", "clearing"); };
  return side;
}
// The OS's three places beside home (radar-plan §2.1): POST /api/v1/places with
// {"i", "lat", "lon", "name"} or {"i", "clear": 1}. The orb keeps 39 bytes of name (UTF-8)
// on its own, so the row passes the searcher an encoder that keeps the name whole.
const placesURL = () => "/orb/" + encodeURIComponent(current.ip) + "/api/v1/places";
// a set place, its position and its zone (OS v1.2.38 answers each place's zone: the one
// named, else its nearest city's), the zone marked when the orb's rule only approximates it
function placesLine(p) {
  if (!p || !p.set) return W("hub.loc.not-set");
  const zone = (p.zone ? (p.exact === false ? (" · " + W("hub.loc.zone-approximate", { zone: p.zone })) : (" · " + W("hub.loc.zone", { zone: p.zone }))) : "");
  return p.name + " (" + (+p.lat).toFixed(2) + ", " + (+p.lon).toFixed(2) + ")" + zone;
}
async function loadPlaces() {
  if (!current.ip) return;
  const box = $("#places");
  const d = await readDeviceJSON(await hubFetch(placesURL()));
  box.innerHTML = "";
  for (const p of d.places || []) {
    const row = document.createElement("div");
    row.className = "apsset";
    const head = document.createElement("div"), name = document.createElement("strong"), cur = document.createElement("span"), msg = document.createElement("span");
    head.className = "apshead";
    cur.className = msg.className = "hint";
    name.textContent = W("hub.maps.place-i", { i: p.i + 1 });
    cur.textContent = placesLine(p);
    head.append(name, cur);
    row.appendChild(head);
    const write = async (v, what) => {
      msg.textContent = what + "\u2026";
      const body = v ? { i: p.i, lat: v.lat, lon: v.lon, name: v.name } : { i: p.i, clear: 1 };
      try {
        const r = await readDeviceJSON(await hubFetch(placesURL(), {
          method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }));
        cur.textContent = placesLine((r.places || [])[p.i]);
        msg.textContent = (v ? W("hub.loc.saved-every-app-reads-it-at-once") : W("hub.loc.cleared"));
        mapsFailed = "";
        autoMaps();                                 /* a moved place gets its maps now */
        return true;
      } catch (e) {
        msg.textContent = W("hub.apps.the-orb-refused-it-message", { message: e.message });
        return false;
      }
    };
    const encode = (nm, lat, lon) => ({ name: fitUtf8(String(nm).replace(/["\\]/g, "").trim(), 39) || W("hub.loc.place"),
                                        lat: +(+lat).toFixed(4), lon: +(+lon).toFixed(4) });
    row.appendChild(placeSearch({ title: W("hub.maps.place-i", { i: p.i + 1 }), slug: "orb" }, "place" + p.i, { label: W("hub.maps.place-i", { i: p.i + 1 }) },
                                write, msg, encode));
    box.appendChild(row);
  }
}
// ---- radar-plan §2.4 (R4): the OS maps -------------------------------------------------
//
// Home (place 0) and each place (1-3) get six levels, z6-z11, as /System/Maps/<place>-
// <lat_e4>_<lon_e4>-z<z>.orbmap on the orb's card. They are made here: vector tiles from
// the Map tiles source, fetched by the hub as gorb-os (/api/maps/fetch), decoded, clipped,
// simplified and written by maps@1 (the same bytes tools/orbmap.py writes), then sent with
// the card's own write door. A moved place has new names, so its old maps are never drawn
// for it; the files no place names are removed. The OS hears POST /api/v1/places/maps.
const MAPS_DIR = "System/Maps";
const MAPS_CACHE = "gorb-maps-tiles-v1";
let mapsKit = null;
let mapsBusy = false;
let mapsState = null;
let mapsRemovedSaid = "";   // the removal note the card last said, kept until something else is said
function loadMapsKit() {
  if (mapsKit) return mapsKit;
  mapsKit = new Promise((ok, no) => {
    if (window.GorbMaps) return ok(window.GorbMaps);
    const el = document.createElement("script");
    el.src = "/runtime/maps@1/orbmap.js";
    el.onload = () => (window.GorbMaps ? ok(window.GorbMaps) : no(new Error(W("hub.maps.the-map-kit-did-not-load"))));
    el.onerror = () => { mapsKit = null; no(new Error(W("hub.maps.the-hub-did-not-serve-the-map-kit"))); };
    document.head.appendChild(el);
  });
  return mapsKit;
}
const orbURL = (path, ip) => "/orb/" + encodeURIComponent(ip || current.ip) + path;
async function hubData(url, opts) {
  const r = await hubFetch(url, opts);
  const j = await r.json();
  if (!j.ok) throw new Error(said(j) || (W("hub.maps.the-hub-refused-url", { url: url })));
  return j.data;
}
// Home and the places as the OS names their maps: [{place, label, latE6, lonE6}] (set ones).
async function mapsPlaces(ip) {
  const [h, p] = await Promise.all([readDeviceJSON(await hubFetch(orbURL("/api/v1/home", ip))),
                                    readDeviceJSON(await hubFetch(orbURL("/api/v1/places", ip)))]);
  const out = [];
  const e6 = (v) => Math.round(+v * 1e6);
  if (h.home && h.home.set) out.push({ place: 0, label: W("hub.maps.home"), latE6: e6(h.home.lat), lonE6: e6(h.home.lon) });
  for (const q of p.places || [])
    if (q.set) out.push({ place: q.i + 1, label: q.name || W("hub.maps.place-i", { i: q.i + 1 }), latE6: e6(q.lat), lonE6: e6(q.lon) });
  return out;
}
async function mapsListing(ip) {
  const r = await hubFetch(orbURL("/api/v1/sd/ls?path=" + encodeURIComponent(MAPS_DIR), ip));
  const d = await r.json().catch(() => ({}));
  if (!r.ok) {
    if (/no such directory/.test(d.error || "")) return {};
    throw new Error(said(d) || (W("hub.maps.the-orb-s-card-answered-status", { status: r.status })));
  }
  const files = {};
  for (const e of d.entries || []) if (!e.dir) files[e.name] = e.size;
  return files;
}
// What the card holds against what home and the places need.
async function mapsCompute(ip) {
  const G = await loadMapsKit();
  const [places, files] = await Promise.all([mapsPlaces(ip), mapsListing(ip)]);
  const want = {};
  for (const pl of places) {
    pl.names = G.ZOOMS.map((z) => G.mapName(pl.place, pl.latE6, pl.lonE6, z));
    pl.have = pl.names.filter((n) => files[n]).length;
    pl.bytes = pl.names.reduce((a, n) => a + (files[n] || 0), 0);
    pl.names.forEach((n) => { want[n] = 1; });
  }
  const stale = Object.keys(files).filter((n) => /\.orbmap$/.test(n) && !want[n]);
  return { places, stale, need: places.filter((pl) => pl.have < pl.names.length) };
}
async function loadMaps() {
  if (!current.ip) return;
  const rows = $("#maps-rows"), msg = $("#maps-msg"), make = $("#maps-make");
  try {
    mapsState = await mapsCompute();
  } catch (e) {
    rows.innerHTML = "";
    msg.textContent = W("hub.maps.the-maps-could-not-be-read-message", { message: e.message });
    return;
  }
  const st = mapsState;
  /* Maps no place uses go as soon as they are seen (owner, 2026-11-08: a moved or cleared
   * place kept its old maps on the card until the next Make maps). */
  if (st.stale.length && !mapsBusy) {
    try {
      for (const name of st.stale)
        await readDeviceJSON(await hubFetch(orbURL("/api/v1/sd/rm?path=" + encodeURIComponent(MAPS_DIR + "/" + name)), { method: "POST" }));
      await readDeviceJSON(await hubFetch(orbURL("/api/v1/places/maps"), { method: "POST" }));
      msg.textContent = mapsRemovedSaid = W("hub.maps.n-old-map-files-removed", { n: st.stale.length });
      st.stale = [];
    } catch (e) {
      msg.textContent = W("hub.maps.old-maps-could-not-be-removed", { message: e.message });
    }
  }
  rows.innerHTML = "";
  for (const pl of st.places) {
    const row = document.createElement("div");
    const name = document.createElement("strong");
    const where = document.createElement("span");
    const tag = document.createElement("span");
    row.className = "maprow";
    where.className = "hint";
    name.textContent = pl.label;
    where.textContent = (pl.have ? W("hub.maps.value-valuex-bytes-kb-on-the-card", { value: (pl.latE6 / 1e6).toFixed(4), valuex: (pl.lonE6 / 1e6).toFixed(4), bytes: Math.round(pl.bytes / 1024) }) : W("hub.maps.value-valuex", { value: (pl.latE6 / 1e6).toFixed(4), valuex: (pl.lonE6 / 1e6).toFixed(4) }));
    const done = pl.have === pl.names.length;
    tag.className = "tag " + (done ? "on" : "upd");
    tag.textContent = (done ? W("hub.maps.maps-made-2") : (pl.have ? W("hub.maps.maps-out-of-date") : W("hub.maps.no-maps-yet")));
    row.append(name, where, tag);
    rows.appendChild(row);
  }
  if (!st.places.length) { rows.innerHTML = '<div class="hint"></div>'; rows.firstChild.textContent = W("hub.maps.set-home-to-make-maps"); }
  const out = st.need.length > 0;
  make.className = out ? "upd" : "";
  make.disabled = mapsBusy || !st.places.length;
  if (out && !mapsBusy && mapsFailed !== current.ip) setTimeout(autoMaps, 0);   /* missing: made now */
  tabBadge("orb", st.need.length, W("hub.maps.n-places-without-maps", { n: st.need.length }));
  if (!mapsBusy && !st.stale.length && (!mapsRemovedSaid || msg.textContent !== mapsRemovedSaid))
    msg.textContent = (st.need.length ? "" : W("hub.maps.every-place-has-its-maps"));
  const sel = $("#maps-place"), keep = sel.value;
  sel.innerHTML = "";
  for (const pl of st.places) {
    const o = document.createElement("option");
    o.value = String(pl.place); o.textContent = pl.label;
    sel.appendChild(o);
  }
  if (keep && st.places.some((pl) => String(pl.place) === keep)) sel.value = keep;
  await mapsZooms().catch(() => {});
  try {
    const src = await hubData("/api/maps/source");
    if (document.activeElement !== $("#maps-src")) $("#maps-src").value = src.tilejson;
    $("#maps-src").placeholder = src.default;
  } catch (e) { $("#maps-srcmsg").textContent = e.message; }
}
// A tile, from this browser's cache or through the hub; null for a tile the host has not
// got (open ocean at some sources is a 204 or 404). Gzipped bodies are unwrapped.
async function mapsTile(url) {
  const cache = window.caches ? await caches.open(MAPS_CACHE).catch(() => null) : null;
  let r = cache ? await cache.match(url) : null;
  if (!r) {
    r = await hubFetch("/api/maps/fetch?u=" + encodeURIComponent(url));
    if (r.status === 204 || r.status === 404) return null;
    if (!r.ok) throw new Error((await r.text()).trim() || W("hub.maps.the-tile-host-answered-status", { status: r.status }));
    if (cache) await cache.put(url, r.clone()).catch(() => {});
  }
  let b = new Uint8Array(await r.arrayBuffer());
  if (b.length > 1 && b[0] === 0x1f && b[1] === 0x8b)
    b = new Uint8Array(await new Response(new Blob([b]).stream().pipeThrough(new DecompressionStream("gzip"))).arrayBuffer());
  return b;
}
async function mapsTemplate() {
  const src = (await hubData("/api/maps/source")).tilejson;
  const r = await hubFetch("/api/maps/fetch?u=" + encodeURIComponent(src));
  if (!r.ok) throw new Error((await r.text()).trim() || W("hub.maps.the-map-tiles-source-answered-status", { status: r.status }));
  const tj = await r.json();
  if (!tj.tiles || !tj.tiles.length) throw new Error(W("hub.maps.the-map-tiles-source-names-no-tiles"));
  return { url: tj.tiles[0], maxzoom: tj.maxzoom === undefined ? 14 : +tj.maxzoom };
}
// One level of one place: its tiles, four at a time, then the builder.
async function mapsLevel(G, tmpl, pl, z, onTile) {
  const lat = pl.latE6 / 1e6, lon = pl.lonE6 / 1e6;
  if (z > tmpl.maxzoom) throw new Error(W("hub.maps.the-map-tiles-source-stops-at-z", { maxzoom: tmpl.maxzoom }));
  const want = G.tilesFor(lat, lon, z), tiles = [];
  let next = 0;
  const worker = async () => {
    while (next < want.length) {
      const t = want[next++];
      const url = tmpl.url.replace("{z}", t.z).replace("{x}", t.x).replace("{y}", t.y);
      const b = await mapsTile(url);
      if (b) tiles.push({ x: t.ox, y: t.y, layers: G.readTile(b) });
      onTile();
    }
  };
  await Promise.all([worker(), worker(), worker(), worker()]);
  return G.build(tiles, lat, lon, z).bytes;
}
// buildPlaceMaps makes the maps the orb at ip lacks (every place's again when none is
// missing, or always with all), writes them to its card, removes the ones no place names and
// tells the OS. say(text) hears each step. It answers null when the orb has no home or place
// set, else what it did. The Orb face's Make maps and the setup journey both run it (owner,
// 2026-11-09: "the initial install should also make the home maps").
async function buildPlaceMaps(ip, say, all, auto) {
  const G = await loadMapsKit();
  const st = await mapsCompute(ip);
  if (!st.places.length && !st.stale.length) return null;
  /* auto (a location changed): only what is missing; by hand, everything when nothing is */
  const todo = auto ? st.need : (all || !st.need.length ? st.places : st.need);
  const n = todo.length * G.ZOOMS.length;
  let step = 0, tiles = 0;
  say((todo.length ? W("hub.maps.reading-the-map-tiles-source") : W("hub.maps.removing-the-old-maps")));
  const tmpl = todo.length ? await mapsTemplate() : null;
  await readDeviceJSON(await hubFetch(orbURL("/api/v1/sd/mkdir?path=" + encodeURIComponent(MAPS_DIR), ip), { method: "POST" }));
  for (const pl of todo) {
    for (const z of G.ZOOMS) {
      step++;
      const tell = () => say(W("hub.maps.step-step-of-n-label-level-z-z-tiles", { step: step, n: n, label: pl.label, z: z, tiles: tiles }), { step: step, n: n });
      tell();
      const bytes = await mapsLevel(G, tmpl, pl, z, () => { tiles++; tell(); });
      const name = G.mapName(pl.place, pl.latE6, pl.lonE6, z);
      say(W("hub.maps.step-step-of-n-writing-name-bytes-kb", { step: step, n: n, name: name, bytes: Math.round(bytes.length / 1024) }), { step: step, n: n, writing: true });
      await readDeviceJSON(await hubFetch(orbURL("/api/v1/sd/write?overwrite=1&path=" +
        encodeURIComponent(MAPS_DIR + "/" + name), ip), { method: "POST", body: bytes }));
    }
  }
  for (const name of st.stale)
    await readDeviceJSON(await hubFetch(orbURL("/api/v1/sd/rm?path=" + encodeURIComponent(MAPS_DIR + "/" + name), ip), { method: "POST" }));
  await readDeviceJSON(await hubFetch(orbURL("/api/v1/places/maps", ip), { method: "POST" }));
  return { places: todo.length, levels: n, tiles, removed: st.stale.length };
}
// The preview draws the level the orb would use at the chosen radius, built from the
// tiles (this browser's cache first), so it never reads the card.
// by role (FORMAT 2): primary road 5, motorway 6, secondary 13, tertiary 14
const MAPS_PREVIEW_PAL = [0xff0b2a3c, 0xff1b2228, 0xff2c3138, 0xff123a52, 0xff2f6f99, 0xff8a929c, 0xffc9ced6,
  0xff8a7fb0, 0xffd0d0d0, 0xff3d7fa8, 0xffffffff, 0xffffc040, 0xffe0e0e0, 0xff5f6771, 0xff4a5059, 0];
// The radar app's six zooms (its rd_radius_m and rd_scale), named as on the dial and
// each with the scale bar's round length in the orb's own unit, so the preview and the orb
// agree (owner, 2026-11-08: the list was always km, and its radii were not the app's).
const MAPS_ZOOMS = [W("hub.zoom.wide"), W("hub.zoom.region"), W("hub.zoom.local"), W("hub.zoom.area"), W("hub.zoom.city"), W("hub.zoom.close")];
const MAPS_UNIT_M = { km: 1000, mi: 1609.344, nm: 1852 };
const mapsRadius = (step, latE6) => Math.floor(156543.03392 * Math.cos(latE6 / 1e6 * Math.PI / 180) / Math.pow(2, 6 + step) * 233 + 0.5);
function mapsScale(radiusM, unit, maxPx) {
  const u = MAPS_UNIT_M[unit] || 1000, mpp = radiusM / 233;
  let best = 1;
  for (const n of [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000]) if (n * u / mpp <= maxPx) best = n;
  return { len: best, px: Math.floor(best * u / mpp + 0.5) };
}
// the orb's distance unit, for the preview's scale (the Units card is the orb page's now)
const unitsURL = () => "/orb/" + encodeURIComponent(current.ip) + "/api/v1/units";
let mapsDist = "km";
async function mapsZooms() {
  try { mapsDist = (await readDeviceJSON(await hubFetch(unitsURL()))).dist || "km"; } catch (e) { /* km */ }
  const sel = $("#maps-radius"), keep = sel.value || "3";
  const pl = mapsState && mapsState.places.find((q) => String(q.place) === $("#maps-place").value);
  const lat = pl ? pl.latE6 : 0;
  sel.innerHTML = "";
  MAPS_ZOOMS.forEach((nm, i) => {
    const o = document.createElement("option"), sc = mapsScale(mapsRadius(i, lat), mapsDist, 150);
    o.value = String(i); o.textContent = nm + "  " + sc.len + " " + mapsDist;
    sel.appendChild(o);
  });
  sel.value = keep;
}
$("#maps-place").addEventListener("change", () => { mapsZooms().catch(() => {}); });
async function mapsPreview() {
  const pm = $("#maps-prevmsg");
  const pl = mapsState && mapsState.places.find((q) => String(q.place) === $("#maps-place").value);
  if (!pl) { pm.textContent = W("hub.maps.set-home-or-a-place-first"); return; }
  try {
    const G = await loadMapsKit();
    const step = +$("#maps-radius").value || 0, radius = mapsRadius(step, pl.latE6), lv = G.pickLevel(pl.latE6, radius);
    pm.textContent = W("hub.maps.fetching-level-z-z", { z: lv.z });
    const tmpl = await mapsTemplate();
    const bytes = await mapsLevel(G, tmpl, pl, lv.z, () => {});
    const st = { scale: lv.scale, rot_rad: 0, role_on: 0xffff, mark_on: 0x0b,
                 width: [0, 0, 0, 0, 1, 1, 2, 1, 2, 1, 0, 0, 2, 1, 1, 0], dash: new Array(16).fill(0) };
    const r = G.render(bytes, st);
    const cv = $("#maps-canvas"), ctx = cv.getContext("2d"), img = ctx.createImageData(G.W, G.W);
    G.paint(r.raster, MAPS_PREVIEW_PAL, img.data);
    ctx.putImageData(img, 0, 0);
    const sc = mapsScale(radius, mapsDist, 150);              /* the orb's scale bar, as it draws it */
    const x0 = Math.round(233 - sc.px / 2);
    ctx.fillStyle = "#05090d"; ctx.fillRect(x0 - 2, 439, sc.px + 4, 4); ctx.fillRect(x0 - 2, 430, 4, 13); ctx.fillRect(x0 + sc.px - 2, 430, 4, 13);
    ctx.fillStyle = "#d8f4ee"; ctx.fillRect(x0, 440, sc.px, 2); ctx.fillRect(x0, 431, 2, 11); ctx.fillRect(x0 + sc.px - 2, 431, 2, 11);
    ctx.font = "26px 'IBM Plex Sans', sans-serif"; ctx.textAlign = "center"; ctx.textBaseline = "middle";
    ctx.lineWidth = 4; ctx.strokeStyle = "#05090d"; ctx.strokeText(sc.len + " " + mapsDist, 233, 414);
    ctx.fillText(sc.len + " " + mapsDist, 233, 414);
    pm.textContent = W("hub.maps.label-at-mapszooms-scale-bar-len", { label: pl.label, mapszooms: MAPS_ZOOMS[step], len: sc.len, mapsdist: mapsDist, z: lv.z, value: lv.scale.toFixed(2), bytes: Math.round(bytes.length / 1024), marks: r.marks.length });
  } catch (e) {
    pm.textContent = W("hub.maps.no-preview-message", { message: e.message });
  }
}
$("#maps-make").onclick = () => { mapsFailed = ""; autoMaps(); };

// The maps follow the locations (owner, 2026-11-21: "there is no reason to ask the user to do it
// ever, it's a requirement ... make it modal"): every location save, and the Orb tab finding a
// place without maps, runs this. It shows the maps modal while it works; a change made meanwhile
// queues one more run; a failure stops the automatic runs for that orb until Try again.
let autoMapsAgain = false;
let mapsFailed = "";
async function autoMaps() {
  if (!current || !current.ip) return;
  if (mapsBusy) { autoMapsAgain = true; return; }
  const ip = current.ip;
  let st = null;
  try { st = await mapsCompute(ip); } catch (e) { return; }
  if (!st.need.length && !st.stale.length) return;
  mapsBusy = true;
  const bar = $("#mm-bar").firstElementChild, step = $("#mm-step");
  $("#mm-title").textContent = W("hub.page.making-maps");
  $("#mm-btns").hidden = true;
  bar.style.width = "0%";
  step.textContent = "";
  $("#maps-mask").hidden = false;
  window.onbeforeunload = () => W("hub.maps.the-maps-are-still-being-made");
  let ok = false;
  try {
    const r = await buildPlaceMaps(ip, (t, at) => {
      step.textContent = t;
      if (at) bar.style.width = Math.round(100 * (at.step - (at.writing ? 0.5 : 1)) / at.n) + "%";
    }, false, true);
    bar.style.width = "100%";
    step.textContent = (r && r.levels ? W(r.removed ? "hub.maps.done-removed" : "hub.maps.done", { places: W("hub.maps.n-places", { n: r.places }), levels: r.levels, tiles: r.tiles, removed: W("hub.maps.n-old-files", { n: r.removed }) }) : W("hub.maps.done-the-old-maps-are-removed"));
    ok = true;
    mapsFailed = "";
  } catch (e) {
    step.textContent = W("hub.maps.the-maps-were-not-made-message", { message: e.message });
    mapsFailed = ip;
  } finally {
    window.onbeforeunload = null;
    mapsBusy = false;
    $("#mm-title").textContent = (ok ? W("hub.maps.maps-made") : W("hub.maps.maps-not-made"));
    $("#mm-retry").hidden = ok;
    $("#mm-ok").textContent = (ok ? W("hub.page.ok") : W("hub.page.close"));
    $("#mm-btns").hidden = false;
    $("#maps-make").hidden = ok;
    (ok ? $("#mm-ok") : $("#mm-retry")).focus();
  }
}
$("#mm-ok").onclick = async () => {
  $("#maps-mask").hidden = true;
  if (autoMapsAgain) { autoMapsAgain = false; await autoMaps(); }
  await loadMaps().catch(() => {});
};
$("#mm-retry").onclick = async () => { $("#maps-mask").hidden = true; mapsFailed = ""; await autoMaps(); };
$("#maps-preview").onclick = () => { mapsPreview(); };
$("#maps-src-save").onclick = async () => {
  const m = $("#maps-srcmsg");
  try {
    const d = await hubData("/api/maps/source", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ tilejson: $("#maps-src").value.trim() }) });
    $("#maps-src").value = d.tilejson;
    m.textContent = (d.tilejson === d.default ? W("hub.maps.openfreemap-s-planet-the-default") : W("hub.maps.saved-make-maps-uses-it"));
  } catch (e) { m.textContent = e.message; }
};
// ---- the search box: a city or coordinates ----
const HOME_COORDS = /^\s*([-+]?\d*\.?\d+)\s*[, ]\s*([-+]?\d*\.?\d+)\s*$/;

async function homeCityList() {
  if (homeCities) return homeCities;
  const r = await fetch("/web/cities.json");
  if (!r.ok) throw new Error(W("hub.loc.the-city-list-did-not-load-status", { status: r.status }));
  homeCities = (await r.json()).cities;
  return homeCities;
}

// A row is [name, country, lat, lon, admin1]: "Traverse City, MI, US".
const cityLabel = (c) => c[0] + (c[4] && /^[A-Z]{2,3}$/.test(c[4]) ? ", " + c[4] : "") + ", " + c[1];

// Names that start with the words typed first, then names that contain them;
// biggest first within each, which is the file's order. A trailing ", XX" narrows to
// a country or a state: "Portland, US", "Springfield, MO", "Lansing, MI".
function homeFind(q) {
  let f = q.toLowerCase(), within = "";
  const m = f.match(/^(.*?)\s*,\s*([a-z]{2,3})$/);
  if (m) { f = m[1]; within = m[2].toUpperCase(); }
  const head = [], rest = [];
  for (const c of homeCities) {
    if (within && c[1] !== within && c[4] !== within) continue;
    const n = c[0].toLowerCase();
    if (n.startsWith(f)) head.push(c); else if (n.includes(f) && rest.length < 8) rest.push(c);
    if (head.length >= 8) break;
  }
  return head.concat(rest).slice(0, 8);
}

function homeHits(list) {
  const box = $("#home-hits");
  box.innerHTML = "";
  box.hidden = !list.length;
  for (const c of list) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "tzrow";
    b.setAttribute("role", "option");
    b.textContent = cityLabel(c);
    b.onclick = () => homeCity(c);
    box.appendChild(b);
  }
}

function homeCity(c) {
  $("#home-q").value = cityLabel(c);
  homeHits([]);
  homePropose("?lat=" + c[2] + "&lon=" + c[3], c[0], true, c[0]);
}

$("#home-q").addEventListener("input", async function () {
  const v = this.value.trim();
  if (v.length < 2 || v.includes("+") || HOME_COORDS.test(v) || /^[-+\d.,\s]+$/.test(v)) { homeHits([]); return; }
  try { await homeCityList(); } catch (e) { $("#home-msg").textContent = e.message; return; }
  if (this.value.trim() === v) homeHits(homeFind(v));
});

$("#home-q").addEventListener("keydown", function (ev) {
  if (ev.key === "Escape") { homeHits([]); return; }
  if (ev.key !== "Enter") return;
  ev.preventDefault();
  const v = this.value.trim();
  if (!v) return;
  const m = v.match(HOME_COORDS);
  if (m) { homeHits([]); homePropose("?lat=" + encodeURIComponent(m[1]) + "&lon=" + encodeURIComponent(m[2]), v, true); return; }
  const first = $("#home-hits").firstChild;
  if (first) first.click();
  else $("#home-msg").textContent = W("hub.loc.no-city-by-that-name-in-the-orb-s");
});

// ---- face: Apps — one sub-tab per app the LEDGER carries --------------------
// GET /api/v1/apps answers with two arrays, and the first cut of this face read
// the wrong one. `installed` is what stands on the dial — every used slot, the
// built-in shell rows included; `apps` is only the /sd/apps drop zone, and it is
// empty precisely when the dial is full. Reading `apps` as the ledger is why a
// board running clock, HSB and menu reported "0 installed apps" to its owner.
// The button matrix mirrors the device's own /apps page: a compiled row is never
// togglable or uninstallable, a failed row gets Clear fault, the face grows a hub
// Install row for the starter pair (D36), and the drop zone is the only place an
// Install button lives.
// Every verb is the device's own door; the face renders and asks, and the door's
// answer is the last word.
let appList = null;   // the installed tier, in ledger order
let cardApps = [];    // the drop-zone candidates sitting on the card
let appData = null;   // the whole answer, re-read after every press
let appsSub = "clock";
// D36 §7: `menu` left this table when the shell stopped being an app the face offers.
// A label table for rows the operator can never act on was the second half of the lie —
// it made the shell look like a fourth app of the same kind as the other three.
const APP_TITLES = { clock: "Clock", color_picker: "HSB" };

// A1 §6 (ruling 18): every cap in plain words, this table the hub's half of a pair it
// shares with the site's src/lib/caps.ts. Both chains grep the same constant names and
// the same six lines, so the two wordings cannot drift apart; a store row and an orb's
// own ledger say the permission the same way.
const APP_CAP_WORDS = {
  net: "uses the network",
  location: "reads your location",
  sound: "plays sounds",
  power: "can ask the orb to stay awake or sleep",
  sd_read: "reads files on the orb's card",
  themes: "uses your themes",
};
// A cap outside the table is the token through the same prefix, never a bare word: a
// future cap must never read as a lie and never vanish, and `glow` alone is not a
// permission a person can read. The name is pinned by both chains' tests for exactly
// this reason.
const CAP_UNKNOWN_PREFIX = "uses ";
// An empty list is not blank and not a shrug: it is the one sentence below, on both
// sides of the fence.
const CAP_EMPTY_SENTENCE = "uses nothing beyond its own screen";

function capWords(caps) {
  const out = [];
  for (const c of Array.isArray(caps) ? caps : []) out.push(APP_CAP_WORDS[c] || (CAP_UNKNOWN_PREFIX + c));
  return out;
}

// capSentence joins with ", " and a final ", and ": one item is just that item, and the
// empty list is CAP_EMPTY_SENTENCE. The same joining as the site's capsSentence.
function capSentence(caps) {
  const w = capWords(caps);
  if (!w.length) return CAP_EMPTY_SENTENCE;
  if (w.length === 1) return w[0];
  return w.slice(0, -1).join(", ") + ", and " + w[w.length - 1];
}

async function loadApps() {
  const state = $("#mn-appstate");
  if (!current.ip) { state.textContent = W("hub.apps.no-address-to-read"); return; }
  state.textContent = W("hub.apps.reading-the-app-ledger");
  const d = await readDeviceJSON(await hubFetch("/orb/" + encodeURIComponent(current.ip) + "/api/v1/apps"));
  if (!d || d.error) throw new Error(said(d) || W("hub.apps.the-app-list-did-not-answer"));
  appData = d;
  // §7: the shell leaves the button matrix. D35 left ONE compiled row and it is always on,
  // never togglable and never uninstallable, so a sub-tab for it could only ever hold the
  // words "built into the firmware" — a row that answers no question. It stays visible when
  // it FAILED, because a quarantined row is the one firmware state an owner can act on:
  // Clear fault. The reader still reports the ledger whole; only this face filters.
  const rows = Array.isArray(d.installed) ? d.installed : [];
  appList = rows.filter((a) => !a.compiled || a.failed);
  cardApps = Array.isArray(d.apps) ? d.apps : [];
  // The one honest sentence the header gets: what the dial runs and what the
  // card holds. Built-ins are not counted, directories are not named, and the
  // hub's shelf inventory has no business being half of a status line.
  state.textContent = W(cardApps.length ? "hub.apps.n-apps-on-the-dial-and-card" : "hub.apps.n-apps-on-the-dial", { n: appList.length, card: cardApps.length });
  // The shelf is read BEFORE the rows are built, not after. renderAppsTab merges
  // libCache into the row set, and a cache that is still null on the first paint
  // drops every "in the hub library" row -- the face showed a shelf it had not
  // read yet, and an operator who knew color_picker.orbapp was on the disk saw a
  // tab that quietly denied it (bench, owner, 2026-10-29). The same ordering rule
  // the Themes face already obeys: enumeration first, rows second.
  if (typeof renderLibrary === "function") {
    try { await renderLibrary(); } catch (e) { /* renderLibrary reports its own failure */ }
  }
  await loadCarousel();
  renderAppsTab();
}

// appPost is the one leg every apps mutation walks: the proxy's orb path, an
// empty JSON body (the device reads only the query), and the device's own
// sentence as the thrown error — the face never re-cuts a refusal.
async function appPost(path) {
  const r = await hubFetch("/orb/" + encodeURIComponent(current.ip) + path, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: "{}",
  });
  const d = await readDeviceJSON(r);
  // F18: a question card on the orb's glass refuses with its own sentence; show that, not the code
  if (d && d.error === "confirm_busy" && d.detail) throw new Error(d.detail);
  if (!d || d.error) throw new Error(said(d) || (W("hub.pair.http-status", { status: r.status })));
  return d;
}

// ---- §59: the carousel is the app list -------------------------------------------------
// The list IS the carousel (owner, 2026-11-08: "the app list itself draggable, then select
// the ones with a checkbox that we want in the auto rotation"): the apps on the dial come
// first, in the order the knob walks them, each moved by dragging its grip; the apps only
// on the card or in the hub library follow. Rotation is one switch and an interval above
// the list, and while it is on every app on the dial carries a checkbox for whether the
// rotation stops on it. The order is set only here (owner, 2026-11-07); the rotation is
// also on the dial. Every change posts and redraws from the orb's answer, so the face
// never shows an order the orb did not take.
const ROT_CHOICES = [[15, W("hub.apps.15-seconds")], [30, W("hub.apps.30-seconds")], [60, W("hub.apps.1-minute")], [120, W("hub.apps.2-minutes")],
  [300, W("hub.apps.5-minutes")], [600, W("hub.apps.10-minutes")], [900, W("hub.apps.15-minutes")], [1800, W("hub.apps.30-minutes")], [3600, W("hub.apps.1-hour")]];
let carData = null;
let carFocus = "";          // the slug whose grip keeps the keyboard's focus across a redraw

async function loadCarousel() {
  carData = null;
  if (!current.ip || fwBelow("v1.2.20")) return;
  try {
    carData = await readDeviceJSON(await hubFetch("/orb/" + encodeURIComponent(current.ip) + "/api/v1/carousel"));
  } catch (e) { carData = { error: String(e && e.message || e) }; }
}

async function carouselPost(form, say) {
  const state = $("#mn-rot-state");
  if (state) state.textContent = W("hub.apps.saving");
  let msg;
  try {
    const r = await hubFetch("/orb/" + encodeURIComponent(current.ip) + "/api/v1/carousel", {
      method: "POST", headers: { "Content-Type": "application/x-www-form-urlencoded" },
      // Spelled by hand, not URLSearchParams: that encodes the commas as %2C, and the
      // device's form reader decodes nothing, so "a%2Cb" was one unknown slug and every
      // reorder and every second rotation box was silently ignored (Gold, 2026-11-08).
      // Slugs are [a-z0-9_] and the numbers are digits: nothing here needs escaping.
      body: Object.entries(form).map(([k, v]) => k + "=" + v).join("&"),
    });
    const d = await readDeviceJSON(r);
    if (!d || d.error) throw new Error(said(d) || (W("hub.pair.http-status", { status: r.status })));
    carData = d;
    msg = say || "saved";
  } catch (e) {
    msg = W("hub.apps.the-orb-refused-e", { e: e && e.message || e });
  }
  // A refusal redraws too: the rows go back to the order the orb still holds.
  renderAppsTab();
  const st = $("#mn-rot-state");
  if (st) st.textContent = msg;
}

function carApps() {
  return carData && !carData.error && Array.isArray(carData.apps) ? carData.apps : null;
}

function renderRotation() {
  const box = $("#mn-apps-rot");
  if (!box) return;
  box.innerHTML = "";
  if (!appList) return;
  const hint = (t) => { const p = document.createElement("p"); p.className = "hint"; p.textContent = t; box.appendChild(p); };
  if (fwBelow("v1.2.20")) {
    hint(W("hub.apps.putting-the-apps-in-your-own-order"));
    return;
  }
  if (!carApps()) {
    hint((carData && carData.error ? W("hub.apps.the-orb-did-not-answer-its-app-order", { error: carData.error }) : W("hub.apps.the-orb-did-not-answer-its-app-order-2")));
    return;
  }
  const rot = carData.rotate || { on: false, every_s: 60 };
  const bar = document.createElement("div");
  bar.className = "row toolbar";
  const on = document.createElement("label");
  on.className = "check inline";
  const cb = document.createElement("input");
  cb.type = "checkbox"; cb.id = "mn-rot-on"; cb.checked = !!rot.on;
  on.append(cb, document.createTextNode(W("hub.apps.rotate-apps")));
  const every = document.createElement("label");
  every.className = "inline";
  const sel = document.createElement("select");
  sel.id = "mn-rot-every";
  sel.disabled = !rot.on;
  const choices = ROT_CHOICES.slice();
  if (!choices.some(([s]) => s === rot.every_s)) choices.push([rot.every_s, W("hub.apps.everys-seconds", { everys: rot.every_s })]);
  for (const [s, t] of choices) {
    const o = document.createElement("option");
    o.value = String(s); o.textContent = t; o.selected = s === rot.every_s;
    sel.appendChild(o);
  }
  every.append(...W.rich("hub.apps.every-interval", { interval: sel }));
  cb.onchange = () => carouselPost(cb.checked ? { rotate: "1", every_s: sel.value } : { rotate: "0" },
    (cb.checked ? W("hub.apps.rotation-on-tick-the-apps-it-stops") : W("hub.apps.rotation-off")));
  sel.onchange = () => carouselPost({ rotate: "1", every_s: sel.value },
    W("hub.apps.the-dial-moves-on-after-textcontent", { textcontent: sel.options[sel.selectedIndex].textContent }));
  const state = document.createElement("span");
  state.className = "hint"; state.id = "mn-rot-state";
  state.textContent = (rot.on ? W("hub.apps.drag-to-order-the-apps-rotation") : W("hub.apps.drag-to-set-the-order-the-knob-and"));
  bar.append(on, every, state);
  box.appendChild(bar);
}

// sortable lets a row be dragged by its grip. It is pointer events, not HTML5 drag and
// drop, so a mouse, a pen and a finger behave alike: the row follows the pointer into its
// slot as it crosses the others' midlines (the others slide aside), and a drop that moved
// it posts the whole order once. The grip is a button, so the arrow keys move a row too.
function sortable(list, commit) {
  const rows = () => Array.from(list.querySelectorAll(".arow[data-sort]"));
  const order = () => rows().map((r) => r.dataset.slug).join(",");
  // FLIP: the rows that moved slide from where they were instead of jumping.
  const glide = (fn, skip) => {
    const before = new Map(rows().map((r) => [r, r.getBoundingClientRect().top]));
    fn();
    for (const r of rows()) {
      if (r === skip) continue;
      const dy = before.get(r) - r.getBoundingClientRect().top;
      if (!dy) continue;
      r.style.transition = "none";
      r.style.transform = "translateY(" + dy + "px)";
      requestAnimationFrame(() => { r.style.transition = "transform .15s ease"; r.style.transform = ""; });
    }
  };
  for (const row of rows()) {
    const grip = row.querySelector(".grip");
    grip.addEventListener("pointerdown", (ev) => {
      if (ev.button !== 0) return;
      ev.preventDefault();
      // The window hears the drag, not the grip: moving the row in the document releases
      // the grip's pointer capture, and a grip that stopped hearing never saw the drop.
      const pid = ev.pointerId;
      const from = order();
      const grab = ev.clientY - row.getBoundingClientRect().top;
      row.classList.add("dragging");
      list.classList.add("sorting");
      // The lifted row follows the pointer, held inside the span of the rows it sorts among.
      const follow = (y) => {
        row.style.transform = "";
        const rs = rows(), h = row.getBoundingClientRect().height;
        const lo = rs[0].getBoundingClientRect().top, hi = rs[rs.length - 1].getBoundingClientRect().bottom - h;
        const top = row.getBoundingClientRect().top;
        row.style.transform = "translateY(" + (Math.min(Math.max(y - grab, lo), hi) - top) + "px)";
      };
      const move = (e) => {
        if (e.pointerId !== pid) return;
        const others = rows().filter((r) => r !== row);
        let before = null;
        for (const o of others) {
          const b = o.getBoundingClientRect();
          if (e.clientY < b.top + b.height / 2) { before = o; break; }
        }
        const last = others[others.length - 1];
        const want = before ? row.nextElementSibling !== before : last && last.nextElementSibling !== row;
        if (want) glide(() => { if (before) list.insertBefore(row, before); else last.after(row); }, row);
        follow(e.clientY);
      };
      const end = (e) => {
        if (e.pointerId !== pid) return;
        window.removeEventListener("pointermove", move);
        window.removeEventListener("pointerup", end);
        window.removeEventListener("pointercancel", end);
        row.classList.remove("dragging");
        list.classList.remove("sorting");
        row.style.transition = "transform .12s ease";
        row.style.transform = "";
        const to = order();
        if (to !== from) commit(to, row.dataset.slug);
      };
      window.addEventListener("pointermove", move);
      window.addEventListener("pointerup", end);
      window.addEventListener("pointercancel", end);
    });
    grip.addEventListener("keydown", (ev) => {
      const d = ev.key === "ArrowUp" ? -1 : ev.key === "ArrowDown" ? 1 : 0;
      if (!d) return;
      ev.preventDefault();
      const rs = rows(), i = rs.indexOf(row), j = i + d;
      if (j < 0 || j >= rs.length) return;
      glide(() => { if (d < 0) list.insertBefore(row, rs[j]); else rs[j].after(row); });
      carFocus = row.dataset.slug;
      commit(order(), row.dataset.slug);
    });
  }
}

// appRows is D38's one list: every app the hub can see in any of its three homes — the
// dial's ledger, the card's folder, the hub's shelf — merged by slug. The section labels
// are gone because they were the same fact three times: an app is one thing, and the row
// says where it stands and what the press would do.
function appRows() {
  const seen = new Map();
  for (const a of appList || [])
    seen.set(a.slug, { slug: a.slug, title: a.title || APP_TITLES[a.slug] || a.slug, installed: a });
  for (const c of cardApps) {
    const k = c.slug || c.stem;
    const e = seen.get(k) || { slug: k, title: c.title || c.stem };
    e.card = c;
    seen.set(k, e);
  }
  for (const f of (libCache && libCache.apps) || []) {
    const e = seen.get(f.slug) || { slug: f.slug, title: f.title || f.slug };
    e.lib = f;
    seen.set(f.slug, e);
  }
  return Array.from(seen.values()).sort((x, y) => String(x.title).localeCompare(String(y.title)));
}


function renderAppsTab() {
  const body = $("#mn-apps-body");
  $("#mn-apps-tabs").innerHTML = "";
  body.innerHTML = "";
  renderRotation();
  if (!appList) return;
  const rows = appRows();
  if (!rows.length) {
    const p = document.createElement("p");
    p.className = "hint";
    p.textContent = W("hub.apps.nothing-to-install-the-dial-has-no");
    body.appendChild(p);
  }
  // The dial's apps in the carousel's order, then everything else by name.
  const car = carApps();
  let onDial = [], rest = rows;
  if (car) {
    const by = new Map(rows.map((e) => [e.slug, e]));
    onDial = car.map((c) => Object.assign(by.get(c.slug) || { slug: c.slug, title: c.title || c.slug }, { car: c }));
    const inCar = new Set(car.map((c) => c.slug));
    rest = rows.filter((e) => !inCar.has(e.slug));
  }
  const rotOn = !!(car && carData.rotate && carData.rotate.on);
  const list = document.createElement("div");
  list.className = "applist";
  for (const e of onDial) list.appendChild(appRow(e, { sort: onDial.length > 1, rotOn }));
  if (onDial.length && rest.length) {
    const sep = document.createElement("p");
    sep.className = "hint sep";
    sep.textContent = W("hub.apps.not-on-this-orb");
    list.appendChild(sep);
  }
  for (const e of rest) list.appendChild(appRow(e, { sort: false, rotOn }));
  body.appendChild(list);
  if (onDial.length > 1) {
    sortable(list, (order, slug) => {
      const t = (onDial.find((e) => e.slug === slug) || {}).title || slug;
      carouselPost({ order }, W("hub.apps.t-is-now-number-indexof-in-the", { t: t, indexof: order.split(",").indexOf(slug) + 1 }));
    });
  }
  if (carFocus) {
    const g = list.querySelector('.arow[data-slug="' + carFocus + '"] .grip');
    if (g) g.focus();
    carFocus = "";
  }
  const ups = rows.filter((e) => updateGate(e)).length;
  tabBadge("apps", ups, W("hub.apps.n-app-updates-in-the-hub-library", { n: ups }));
  const st = $("#mn-appstate");
  // The list redraws on every carousel change: one chip, replaced, never one per redraw.
  if (st) st.querySelectorAll(".tag.upd").forEach((t) => t.remove());
  if (st && ups) {
    const u = document.createElement("span");
    u.className = "tag upd";
    u.style.marginLeft = "8px";
    u.textContent = W("hub.apps.n-updates-available", { n: ups });
    st.appendChild(u);
  }
  // Refused shelf files and the resolved directory lines print under the list:
  // they are the hub's own inventory report, not an app the operator can act on.
  renderLibrary();
}

// fwBelow: this orb's firmware is older than release v (vX.Y.Z); false when either is unread
function fwBelow(v) {
  const p = (x) => { const m = /v(\d+)\.(\d+)\.(\d+)/.exec(x || ""); return m ? (+m[1]) * 1e6 + (+m[2]) * 1e3 + (+m[3]) : null; };
  const have = p(fwStamp), need = p(v);
  return have != null && need != null && have < need;
}

// tabBadge puts a count on a face's tab (owner, 2026-11-04: updates are seen without
// opening the face): n > 0 shows it, 0 takes it away.
function tabBadge(tab, n, tip) {
  const t = document.querySelector('#orb-tabs .tab[data-tab="' + tab + '"]');
  if (!t) return;
  let b = t.querySelector(".badge");
  if (!n) { if (b) b.remove(); return; }
  if (!b) { b = document.createElement("span"); b.className = "badge"; t.appendChild(b); }
  b.textContent = String(n);
  b.title = tip || "";
}

// updateGate is D38's Update test, and it is strict by rule: the press is owed
// only when the shelf names a release and every copy already present (a card
// file's stamp, the dial slot's stamp) is older than it. A copy that states no
// stamp is silence, not agreement: it does not block the press, because the
// press overwrites it. No copy at all is NOT an update \u2014 that row's button is
// Install, and the face never shows two verbs for one fact.
function updateGate(e) {
  if (!e.lib || !e.lib.version) return false;
  if (!e.card && !e.installed) return false;
  // A card copy refused for its FORMAT is a release the firmware moved past: the library's
  // bytes replace it whatever the dial's slot says (owner, 2026-11-08; Gold showed the
  // amber "Update replaces it" chip with no Update to press).
  if (e.card && !e.card.ok && /^app format /.test(e.card.why || "")) return true;
  // Another build of the same release (the +hash tail differs): neither is newer, but the
  // shelf's bytes are not the dial's, and between releases that is how a rebuild reaches it.
  const have = e.installed ? e.installed.version : e.card && e.card.version;
  if (sameRelease(have, e.lib.version)) return true;
  if (e.card && e.card.version && verCompare(e.card.version, e.lib.version) >= 0) return false;
  if (e.installed && e.installed.version && verCompare(e.installed.version, e.lib.version) >= 0) return false;
  return true;
}

function appStateSentence(e) {
  const a = e.installed, c = e.card, f = e.lib;
  let t = (e.title || e.slug) + " \u00b7 " + e.slug;
  if (a) {
    if (a.compiled) t += (a.failed ? (" · " + W("hub.apps.built-in-quarantined-at-boot-2")) : (" · " + W("hub.apps.built-into-the-firmware")));
    else if (a.failed) t += (" · " + W("hub.apps.failed-reason", { reason: a.reason || a.status || W("hub.apps.the-dial-did-not-say-why") }));
    // A slot the dial holds is an INSTALLED app — on the rolodex, pressable.
    // The ledger's enabled word is the dial's own switch and not a hub state:
    // this face stopped offering a switch in D38, so nothing here turns a row
    // off, and a row that reads off on a board is a row this press will fix.
    else t += (a.version ? (" · " + W("hub.apps.installed-at-version-libupdatesuffix", { version: a.version, libupdatesuffix: libUpdateSuffix(a) })) : (" · " + W("hub.apps.installed-at-an-unstamped-release")));
    if (!a.compiled && a.caps) t += (" · " + W("hub.apps.may-use-caps", { caps: a.caps }));
  }
  if (c) t += (c.ok ? (c.version ? (" · " + W("hub.apps.on-the-card-at-version", { version: c.version })) : (" · " + W("hub.apps.on-the-card"))) : (" · " + W("hub.apps.the-card-refuses-it-why", { why: c.why || W("hub.apps.no-reason-given") })));
  if (f) t += (" · " + W("hub.apps.in-the-hub-library-at-version", { version: f.version || W("hub.apps.no-stamp") }));
  if (updateGate(e)) {
    // an installed row's own line already names another build (libUpdateSuffix)
    if (!sameRelease(a ? a.version : c && c.version, f.version)) t += (" · " + W("hub.apps.update-available-version", { version: f.version }));
    else if (!a) t += (" · " + W("hub.apps.the-hub-library-has-another-build", { version: f.version }));
  }
  return t;
}

function appRow(e, opt) {
  const a = e.installed, c = e.card, f = e.lib;
  opt = opt || {};
  // The row is the face's table (owner, 2026-11-04): the name over its chips, then the
  // presses in fixed columns, the same verb in the same column on every row. An update is
  // a filled chip and a filled button, not a clause inside a sentence; the whole sentence
  // stays on hover.
  const row = document.createElement("div");
  row.className = "arow";
  row.dataset.slug = e.slug;
  // §59: the grip that orders the carousel, and while rotation is on, whether it stops here.
  // A row off the dial keeps both cells empty so the columns still line up.
  const grip = document.createElement(opt.sort ? "button" : "span");
  grip.className = "grip" + (opt.sort ? "" : " none");
  grip.textContent = "\u283f";
  if (opt.sort) {
    row.dataset.sort = "1";
    grip.type = "button";
    grip.title = W("hub.apps.drag-to-move-title-in-the-carousel", { title: e.title || e.slug });
    grip.setAttribute("aria-label", W("hub.apps.move-title", { title: e.title || e.slug }));
  }
  const rc = document.createElement("span");
  rc.className = "rotcell";
  if (opt.rotOn && e.car) {
    const cb = document.createElement("input");
    cb.type = "checkbox"; cb.checked = !!e.car.rotate;
    cb.title = W("hub.apps.rotation-stops-on-title", { title: e.title || e.slug });
    cb.setAttribute("aria-label", cb.title);
    cb.onchange = () => {
      const inn = carApps().filter((x) => (x.slug === e.slug ? cb.checked : x.rotate)).map((x) => x.slug);
      carouselPost({ apps: inn.join(",") }, (cb.checked ? W("hub.apps.title-is-in-the-rotation", { title: e.title || e.slug }) : W("hub.apps.title-is-out-of-the-rotation", { title: e.title || e.slug })));
    };
    rc.appendChild(cb);
  }
  row.append(grip, rc);
  const info = document.createElement("div");
  info.className = "tinfo";
  info.title = appStateSentence(e);
  const name = document.createElement("b");
  name.textContent = e.title || e.slug;
  const slug = document.createElement("span");
  slug.className = "hint";
  slug.textContent = " " + e.slug;
  const chips = document.createElement("div");
  chips.className = "ttags";
  const chip = (text, cls, tip) => {
    const t = document.createElement("span");
    t.className = "tag" + (cls ? " " + cls : "");
    t.textContent = text;
    if (tip) t.title = tip;
    chips.appendChild(t);
  };
  if (a) {
    if (a.compiled) chip((a.failed ? W("hub.apps.built-in-quarantined-at-boot") : W("hub.apps.built-in")), a.failed ? "err" : "mut");
    else if (a.failed) chip(W("hub.apps.failed-reason", { reason: a.reason || a.status || W("hub.apps.the-dial-did-not-say-why") }), "err");
    else chip(W("hub.apps.installed-version", { version: a.version || "(unstamped)" }), "on");
  }
  // the amber "for older firmware" chip below already says it when the card copy is the only
  // thing behind and the dial runs the library's own release
  const staleOnly = !!(c && !c.ok && /^app format /.test(c.why || "") && f && a && a.version === f.version);
  if (updateGate(e) && !staleOnly) {
    const have = a ? a.version : c && c.version;
    chip((sameRelease(have, f.version) ? W("hub.apps.another-build-in-the-hub-library") : W("hub.apps.update-available-version-2", { version: f.version })), "upd",
      W("hub.apps.the-hub-library-holds-version-update", { version: f.version }));
  } else if (a && !a.compiled && f && verCompare(a.version, f.version) > 0) chip(W("hub.apps.ahead-of-the-hub-library"), "mut");
  // A card copy refused only for its FORMAT is an older release the firmware moved past,
  // not damage: amber, and Update (the library's bytes over it) is the fix (owner, 2026-11-08).
  const stale = !!(c && !c.ok && /^app format /.test(c.why || ""));
  if (c) chip((c.ok ? (c.version && !a ? W("hub.apps.on-the-card-version", { version: c.version }) : W("hub.apps.on-the-card")) : (stale ? (f ? W("hub.apps.for-older-firmware-update-replaces") : W("hub.apps.for-older-firmware-the-hub-library")) : W("hub.apps.the-card-refuses-it-why", { why: c.why || W("hub.apps.no-reason-given") }))), c.ok ? "mut" : stale ? "upd" : "err", c.ok ? "" : c.why);
  if (f) chip((a || c ? W("hub.apps.in-the-hub-library") : W("hub.apps.in-the-hub-library-version", { version: f.version || "" })), "mut");
  if (a && !a.compiled && a.caps) chip(W("hub.apps.uses-caps", { caps: a.caps }), "mut");
  // the app's own floor (app.json os_min): an older OS loads it as a failed row, so say so
  const tooOld = !!(f && f.os_min && fwBelow(f.os_min));
  if (tooOld) chip(W("hub.apps.needs-firmware-osmin-this-orb-runs", { osmin: f.os_min, split: fwStamp.split("+")[0] || "older" }), "err",
    W("hub.apps.update-this-orb-s-firmware-on-the"));
  const txt = document.createElement("div");
  txt.className = "hint";
  const line = document.createElement("div");
  line.append(name, slug);
  info.append(line, chips, txt);
  row.appendChild(info);
  const acts = document.createElement("div");
  acts.className = "acts";
  const slots = [null, null, null, null];
  let extra = null;
  // The button set IS the state, and Install and Uninstall are mutually
  // exclusive BY CONSTRUCTION: the dial holds a slot or it does not.
  //   Install          no slot, and the shelf or a readable card file can make one
  //   Update           a copy exists and the shelf provably holds a newer release
  //   Uninstall        a slot the dial holds (installed means on the rolodex —
  //                    the hub never keeps an installed-but-off state, D38)
  //   Clear fault      a quarantined row, built-in tier included
  //   Add to card      the shelf holds it and the card does not
  //   Remove from card the card holds it (and uninstalls first if the dial runs it)
  //   Remove from hub library the shelf holds it; no dial or card is touched
  // When the Update gate is true the row already offers to bring this app onto
  // the dial with the shelf's newer bytes, so Install stands down: one verb
  // per fact, never two buttons for one question. Columns: [Install | Update |
  // Clear fault] [Uninstall] [Add to card | Remove from card] [Remove from hub library].
  if (!a && (f || (c && c.ok)) && !updateGate(e))
    slots[0] = installButton(e, txt, W("hub.apps.install"), false);
  if (updateGate(e)) {
    slots[0] = installButton(e, txt, W("hub.apps.update"), true);
    slots[0].className = "upd";
  }
  if (tooOld && slots[0]) slots[0].disabled = true;
  if (a && !a.compiled)
    slots[1] = uninstallButton(e, txt);
  if (a && a.failed) {
    const cf = clearFaultButton(e, txt);
    if (!slots[0]) slots[0] = cf; else extra = cf;
  }
  if (f && !c)
    slots[2] = addToCardButton(e, txt);
  if (c)
    slots[2] = eraseCardButton(e, txt);
  if (f)
    slots[3] = removeFromLibraryButton(f, txt);
  for (const b of slots) {
    if (b) { acts.appendChild(b); continue; }
    const sp = document.createElement("span");
    sp.className = "slot";
    acts.appendChild(sp);
  }
  if (extra) acts.appendChild(extra);
  row.appendChild(acts);
  return row;
}



// installButton is the run that puts bytes on the dial: the shared progress
// panel opens BEFORE the first byte leaves, the hub streams NDJSON into it, and
// the press walks installRun's own doors. Update is the same run with force —
// the shelf's bytes cross again over older copies because the press was earned
// by the shelf being newer. A card-resident Install press is the same run with
// card=1: the hub skips the upload because the bytes already sit on the card,
// and the run still streams installing / installed / enabled so the owner sees
// the dial write and the roll-up rather than a spinner over a silent POST.
// EVERY press opens the progress panel BEFORE the first byte leaves: an
// install runs minutes, and "it looks stuck" is not an acceptable answer to
// a press that is working.
function installButton(e, txt, name, force) {
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "ghost";
  btn.textContent = name;
  btn.title = (force ? W("hub.apps.push-the-hub-s-newer-release-onto") : W("hub.apps.put-this-app-on-the-orb-in-hand"));
  btn.onclick = () => installRun(e, btn, txt, name, force);
  return btn;
}

// installRun is installButton's press itself, spelled out so §7.4's site Update and the
// banner's Update can walk the exact same ladder after the add door has put newer bytes
// on the shelf: one run, one progress panel, one re-read. The install path does not fork,
// it gains a step — which is the whole shape of ruling 18's "the site adds no install
// path of its own".
async function installRun(e, btn, txt, name, force) {
  if (!orbIP) { txt.textContent = W("hub.apps.no-orb-in-hand-connect-one-first"); return false; }
  btn.disabled = true;
  const was = btn.textContent;
  fpOpen();
  const ui = fpUI();
  ui.doing.textContent = W(force ? "hub.apps.updating-title-on-orbip" : "hub.apps.installing-title-on-orbip", { title: e.title || e.slug, orbip: orbIP });
  ui.log.textContent = ""; ui.bar.style.width = "0%"; ui.bar.title = ""; ui.op.textContent = "";
  ui.live.textContent = "";
  const fromCard = !force && !!(e.card && e.card.ok);
  const ok = await streamInstall(orbIP, e.slug, false, ui, force, fromCard);
  btn.disabled = false;
  btn.textContent = ok ? name + "ed" : was;
  if (ok) fpClose();
  libVerdict = { slug: e.slug, text: (ok ? (force ? W("hub.apps.title-updated-on-the-orb-in-hand", { title: e.title || e.slug }) : W("hub.apps.title-installed-on-the-orb-in-hand", { title: e.title || e.slug })) : W(force ? "hub.apps.title-update-refused" : "hub.apps.title-install-refused", { title: e.title || e.slug })) };
  // Re-read the ledger NOW: the run moved the state this face prints, and a
  // row that still shows the pre-press truth is a row whose buttons lie.
  try { await loadApps(); }
  catch (err) {
    // The run's own reboots routinely outlive this re-read: the board is usually
    // mid-boot, not broken. Say so, wait the tail of the boot out, and try the
    // read once more before printing a failure over an installed app (bench,
    // 2026-10-29 PM: "would not re-read" over a board that answered a minute later).
    // v1.9.2 §9: unless the board answered, which is what a refusal is. A refused
    // re-read gets the refusal's sentence, and no twenty-second second beat dials a
    // board that has already said no to this hub.
    const st = $("#mn-appstate");
    const say = err && err.message ? err.message : String(err);
    if (st && pairRefused(say)) st.textContent = pairRefusalText(say);
    else {
      if (st) st.textContent = W("hub.apps.text-the-board-is-not-answering-the", { text: libVerdict.text });
      setTimeout(async () => {
        try { await loadApps(); }
        catch (e2) {
          if (st) st.textContent = W("hub.apps.text-but-the-ledger-would-not-re", { text: libVerdict.text, message: e2.message });
        }
      }, 20000);
    }
  }
  return ok;
}

// uninstallButton is D38's honest verb: the door homes a shown app and erases
// the slot, and the confirm says so when the ledger says the row is on the
// glass. The card copy stays — Remove from card is the row's other half, and
// the row offers it beside this one whenever both are true.
function uninstallButton(e, txt) {
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "ghost";
  btn.textContent = W("hub.apps.uninstall");
  btn.title = W("hub.apps.erase-the-app-s-slot-on-the-orb-in");
  btn.onclick = async () => {
    if (!await askConfirm({
      title: W("hub.apps.uninstall-this-app"),
      body: (e.installed && e.installed.on_glass ? W("hub.apps.title-is-on-the-glass-the-dial-will", { title: e.title || e.slug }) : W("hub.apps.the-dial-erases-title-s-slot-and", { title: e.title || e.slug })),
      detail: W("hub.apps.the-orbapp-stays-on-your-card-so"),
      yes: W("hub.apps.uninstall"),
    })) return;
    btn.disabled = true;
    txt.textContent = W("hub.apps.title-uninstalling", { title: e.title || e.slug });
    try {
      await appPost("/api/v1/apps/uninstall?id=" + encodeURIComponent(e.slug));
      libVerdict = null;   // this row is about to change homes: do not remember it
      await loadApps();
    } catch (err) {
      txt.textContent = W("hub.apps.title-the-orb-refused-it-message", { title: e.title || e.slug, message: err.message });
      btn.disabled = false;
    }
  };
  return btn;
}

function clearFaultButton(e, txt) {
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "ghost";
  btn.textContent = W("hub.apps.clear-fault");
  btn.onclick = async () => {
    if (!await askConfirm({
      title: W("hub.apps.clear-the-fault-record"),
      body: W("hub.apps.the-hub-forgets-why-title-was", { title: e.title || e.slug }),
      detail: W("hub.apps.a-reboot-tries-the-same-load-and"),
      yes: W("hub.apps.clear-the-record"),
      safe: true,
    })) return;
    btn.disabled = true;
    txt.textContent = W("hub.apps.title-clearing", { title: e.title || e.slug });
    try { await appPost("/api/v1/apps/clear?id=" + encodeURIComponent(e.slug)); txt.textContent = W("hub.apps.title-fault-cleared-reboot-the-dial", { title: e.title || e.slug }); await loadApps(); }
    catch (err) { txt.textContent = W("hub.apps.the-orb-refused-it-message", { message: err.message }); btn.disabled = false; }
  };
  return btn;
}

// addToCardButton is the filing press: /api/library/push streams the shelf's
// own file to the device's upload door and stops. No slot, no reboot, no
// enable word \u2014 Install remains the only verb that moves bytes onto the dial.
function addToCardButton(e, txt) {
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "ghost";
  btn.textContent = W("hub.apps.add-to-card");
  btn.title = W("hub.apps.write-the-hub-library-s-slug-orbapp", { slug: e.slug });
  btn.onclick = async () => {
    if (!orbIP) { txt.textContent = W("hub.apps.no-orb-in-hand-connect-one-first"); return; }
    btn.disabled = true;
    // The push is a real transfer over the room Wi-Fi — a 660 KB container runs
    // seconds — so it gets the same progress panel an install gets, driven by
    // the hub's own streaming steps. No more one-line "adding\u2026" with nothing
    // behind it.
    fpOpen();
    const ui = fpUI();
    ui.doing.textContent = W("hub.apps.adding-title-to-the-card-on-orbip", { title: e.title || e.slug, orbip: orbIP });
    ui.log.textContent = ""; ui.bar.style.width = "0%"; ui.bar.title = ""; ui.op.textContent = "";
    ui.live.textContent = "";
    const ok = await streamSteps("/api/library/push?kind=app&name="
      + encodeURIComponent(e.slug) + "&ip=" + encodeURIComponent(orbIP), ui, orbIP);
    btn.disabled = false;
    if (ok) {
      fpClose();
      txt.textContent = W("hub.apps.title-added-to-the-card", { title: e.title || e.slug });
      await loadApps();
    } else {
      txt.textContent = W("hub.apps.title-the-hub-refused-it-read-the", { title: e.title || e.slug });
    }
  };
  return btn;
}

// removeFromLibraryButton deletes the hub's copy of a container. It is deliberately not the
// same verb as Remove from card, and the confirm says what it does NOT do: it touches no
// dial and no card. A library delete that quietly uninstalled a running app would be the
// worst surprise on the least reversible button in this face.
function removeFromLibraryButton(a, txt) {
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "ghost";
  btn.textContent = W("hub.apps.remove-from-hub-library");
  btn.title = W("hub.apps.delete-file-from-this-hub-s-library", { file: a.file });
  btn.onclick = async () => {
    if (!await askConfirm({
      title: W("hub.apps.delete-it-from-the-hub-library"),
      body: W("hub.apps.title-is-removed-from-libcache", { title: a.title || a.slug, libcache: (libCache && libCache.appsDir) || W("hub.apps.the-library") }),
      detail: W("hub.apps.a-dial-already-running-it-keeps"),
      yes: W("hub.apps.delete-from-library"),
    })) return;
    btn.disabled = true;
    const r = await hubFetch("/api/library/rm?kind=app&name=" + encodeURIComponent(a.slug),
      { method: "POST" });
    const d = await r.json().catch(() => null);
    if (!d || !d.ok) {
      btn.disabled = false;
      txt.textContent = W("hub.apps.title-the-hub-refused-d", { title: a.title || a.slug, d: said(d) || (W("hub.pair.http-status", { status: r.status })) });
      return;
    }
    txt.textContent = W("hub.apps.title-removed-from-the-hub-library", { title: a.title || a.slug });
    // Re-render both halves: the shelf row is gone, and the row above has lost
    // its Update/Install verdict. renderAppsTab re-reads libCache, which just
    // changed, and the ledger, which did not.
    await renderLibrary();
    renderAppsTab();
  };
  return btn;
}

// eraseCardButton is the verb that finishes a removal. The device splits the two
// halves and this face honours the split: Uninstall frees the slot and leaves the
// container on the card; erasing the file is the second door (POST /api/v1/sd/rm).
// One button walks both, uninstall first, because "gone from the dial AND the
// card" is one decision. The path is the card file's own stem, which can differ
// from the slug when a file arrived under another name — the row erases what the
// listing named.
function eraseCardButton(e, note) {
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "ghost";
  const stem = (e.card && e.card.stem) || e.slug;
  btn.textContent = W("hub.apps.remove-from-card");
  btn.title = W("hub.apps.delete-apps-stem-orbapp-from-the", { stem: stem });
  btn.onclick = async () => {
    const installed = !!e.installed && !e.installed.compiled;
    const named = e.title || e.slug;
    if (!await askConfirm({
      title: (installed ? W("hub.apps.uninstall-and-erase-from-the-card") : W("hub.apps.erase-it-from-the-card")),
      body: (installed ? W("hub.apps.named-is-uninstalled-from-the-dial", { named: named }) : W("hub.apps.the-orbapp-for-named-is-deleted-from", { named: named })),
      detail: W("hub.apps.nothing-in-the-hub-library-is"),
      yes: W("hub.apps.remove-from-card"),
    })) return;
    btn.disabled = true;
    note.textContent = (installed ? W("hub.apps.named-uninstalling", { named: named }) : W("hub.apps.named-erasing", { named: named }));
    try {
      if (installed) {
        await appPost("/api/v1/apps/uninstall?id=" + encodeURIComponent(e.slug));
      }
      await appPost("/api/v1/sd/rm?path=" + encodeURIComponent("apps/" + stem + ".orbapp"));
      libVerdict = null;   // this row is about to disappear: do not remember it as installed
      cardChanged();       // the Themes face drew the same card this press just changed
      await loadApps();
    } catch (err) {
      note.textContent = W("hub.apps.named-the-orb-refused-it-message", { named: named, message: err.message });
      btn.disabled = false;
    }
  };
  return btn;
}

// The hub's own inventory report (D38): the resolved directories and the files
// the shelf could not parse. The app rows themselves are in the face's list
// above; this is the half of /api/library that is NOT an actionable app.
let libCache = null;

async function renderLibrary() {
  const state = $("#lib-state"), list = $("#lib-list");
  if (!list) return;
  try {
    libCache = await getJSON("/api/library");
  } catch (e) {
    state.hidden = false;
    state.textContent = W("hub.apps.the-hub-would-not-answer-for-its", { message: e && e.message ? e.message : e });
    list.innerHTML = "";
    return;
  }
  list.innerHTML = "";
  if (typeof libWhere === "function") libWhere($("#lib-where"), libCache, "apps");
  const refused = libCache.refused || [];
  // The directories and the count are gone from this face (owner, 2026-10-28):
  // a path the operator cannot press and a number that restates the list above
  // are noise. What stays is only what asks for action — files the shelf could
  // not parse, each with the reader's own refusal.
  for (const r of refused) {
    const row = document.createElement("p");
    row.className = "hint";
    row.textContent = "\u2717 " + r.file + " \u2014 " + said(r, "why"); // the hub's words, or the reader's own
    list.appendChild(row);
  }
  syncRestoreButton();
  if (refused.length) {
    state.hidden = false;
    state.textContent = W("hub.apps.n-files-the-shelf-would-not-read", { n: refused.length });
  } else {
    state.hidden = true;
    state.textContent = "";
  }
}

// libVerdict remembers the sentence the last install press earned, keyed by slug, so the
// ledger refetch that follows can re-draw the row WITHOUT losing it. The first cut of this
// handler skipped the refetch precisely to protect the label, and that is what left an
// operator staring at "installed on the orb in hand" above a dial whose button matrix had
// never heard of the app — no row, no sub-tab, no Uninstall door. The verdict survives; the
// face tells the truth.
let libVerdict = null;

// libEntry finds the library's row for a slug, or null.
function libEntry(slug) {
  const apps = (libCache && libCache.apps) || [];
  for (const f of apps) if (f.slug === slug) return f;
  return null;
}

// verCompare mirrors the hub's orbnet.AppVersionCompare on the face side, clause for
// clause, and the two must stay in step: the row's sentence and its button come from this
// copy while the editor's source comes from the Go one, and a divergence would show an
// "update available" row whose Update button the hub then refused as a downgrade.
//
// Negative when a is behind, 0 for the same release, positive when a is ahead, and null
// when either side is unstamped or outside the grammar. Null is not zero: an unstamped
// file states nothing about its own age, and a face that read that silence as agreement
// would tell an operator their dial was current when the truth is that nobody knows. The
// leading v is mandatory because the device's grammar says so — a bare "1.2.3" is refused
// here and by AppVersionOK, rather than being quietly accepted on one side. A prerelease
// tail is OLDER than the release it leads to, which is the clause a raw string compare
// gets backwards.
// The +build tail is the container's content hash and never orders (semver; orbnet's
// AppVersionCompare): one build is equal to itself, and two builds of one release answer
// null — not equal, not ordered — which sameRelease names.
function verCompare(a, b) {
  const parse = (s) => {
    const m = /^v(\d+)\.(\d+)\.(\d+)(?:-([^+]*))?(?:\+(.*))?$/.exec(s || "");
    if (!m) return null;
    return { n: (+m[1]) * 10000 + (+m[2]) * 100 + (+m[3]), tail: m[4] || "", build: m[5] || "" };
  };
  const pa = parse(a), pb = parse(b);
  if (!pa || !pb) return null;
  if (pa.n !== pb.n) return pa.n - pb.n;
  if (pa.tail === pb.tail) return pa.build === pb.build ? 0 : null;
  if (pa.tail === "") return 1;
  if (pb.tail === "") return -1;
  return pa.tail < pb.tail ? -1 : 1;
}

// sameRelease: two stamps of one release in different builds (the +hash differs).
function sameRelease(a, b) {
  if (!a || !b || a === b || verCompare(a, a) !== 0 || verCompare(b, b) !== 0) return false;
  return a.split("+")[0] === b.split("+")[0];
}

// libUpdateSuffix is the shelf's verdict on a dial row's version line. Note the
// ordering: it is the LIBRARY that is ahead. A dial running newer than the shelf is
// not out of date, and the face does not say it is — it names the dial as ahead of the
// shelf, because that is the operator's own problem to notice and the sentence that
// lets them act on it.
function libUpdateSuffix(a) {
  const f = libEntry(a.slug);
  if (!f) return "";
  if (sameRelease(a.version, f.version)) return (" · " + W("hub.apps.the-hub-library-has-another-build", { version: f.version }));
  const cmp = verCompare(a.version, f.version);
  if (cmp === null) return "";
  if (cmp < 0) return (" · " + W("hub.apps.update-available-version", { version: f.version }));
  if (cmp > 0) return (" · " + W("hub.apps.ahead-of-the-hub-library"));
  return "";
}

// The Restore press (seed.go): the apps compiled into this hub, filed back into its library
// where one is missing or only an older copy is there. /api/library names them, so the button
// is live exactly when there is something to put back and says what that is. An app the
// library holds at the same or a newer version is the owner's and is never offered.
function syncRestoreButton() {
  const btn = $("#lib-restore");
  if (!btn) return;
  const want = (libCache && libCache.restorable) || [];
  btn.disabled = want.length === 0;
  btn.title = (want.length ? W("hub.apps.put-back-into-the-hub-library-map", { map: want.map(restoreLabel).join(", ") }) : W("hub.apps.every-app-that-ships-with-this-hub"));
}

function restoreLabel(r) {
  return (r.have ? W("hub.apps.title-version-the-library-has-have", { title: r.title || r.slug, version: r.version, have: r.have }) : W("hub.apps.title-version", { title: r.title || r.slug, version: r.version }));
}

function wireLibraryRestore() {
  const btn = $("#lib-restore"), state = $("#lib-import-state");
  if (!btn || !state) return;
  btn.onclick = async () => {
    const want = (libCache && libCache.restorable) || [];
    if (!want.length) return;
    if (!await askConfirm({
      title: W("hub.apps.restore-the-bundled-apps"),
      body: W("hub.apps.map-go-back-into-the-hub-library", { n: want.length, map: want.map(restoreLabel).join(", ") }),
      detail: W("hub.apps.only-missing-or-older-copies-are"),
      yes: W("hub.apps.restore"),
      safe: true,
    })) return;
    btn.disabled = true;
    state.textContent = W("hub.apps.restoring");
    let d = null, r;
    try {
      r = await hubFetch("/api/library/restore", { method: "POST" });
      d = await r.json().catch(() => null);
    } catch (e) {
      state.textContent = W("hub.apps.the-hub-did-not-answer-message", { message: e && e.message ? e.message : e });
      syncRestoreButton();
      return;
    }
    if (!d || !d.ok) {
      state.textContent = W("hub.apps.the-hub-refused-d", { d: said(d) || (W("hub.apps.http-r", { r: r && r.status })) });
      syncRestoreButton();
      return;
    }
    const got = (d.data && d.data.restored) || [];
    const named = got.map((slug) => {
      const w = want.find((x) => x.slug === slug);
      return w ? (w.title || slug) + " " + w.version : slug;
    });
    state.textContent = (got.length ? W("hub.apps.restored-named-to-the-hub-library", { named: named.join(", ") }) : W("hub.apps.nothing-needed-restoring"));
    await renderLibrary();
    if (appList) await loadApps();
  };
}

// The browser file door (S6 §4). One picked .orbapp, hub-parsed before anything moves,
// filed in the library, listed. It is import and nothing more: the press never installs,
// because moving bytes onto a board is always its own deliberate press on the row that
// results. The state line is the whole reporting surface on purpose — a press that filed
// nothing says so rather than reporting a success the library never got.
function wireLibraryImport() {
  const pick = $("#lib-pick"), file = $("#lib-file"), state = $("#lib-import-state");
  if (!pick || !file || !state) return;
  pick.onclick = () => file.click();
  file.onchange = async () => {
    const f = file.files && file.files[0];
    if (!f) return;
    const bad = pickedAs(f, [".orbapp"], W("hub.apps.an-app"));
    if (bad) { state.textContent = bad; file.value = ""; return; }
    pick.disabled = true;
    state.textContent = W("hub.apps.reading-name", { name: f.name });
    let body;
    try { body = await f.arrayBuffer(); }
    catch (e) {
      state.textContent = W("hub.apps.the-file-could-not-be-read-message", { message: e && e.message ? e.message : e });
      pick.disabled = false; file.value = ""; return;
    }
    let r;
    try {
      r = await hubFetch("/api/apps/import?keep=1",
        { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: body });
    } catch (e) {
      state.textContent = W("hub.apps.the-hub-did-not-answer-message", { message: e && e.message ? e.message : e });
      pick.disabled = false; file.value = ""; return;
    }
    let j = null;
    try { j = await r.json(); } catch (e) { /* a non-JSON error body is the sentence below */ }
    const msg = j && (said(j) || (j.data && j.data.keep_refused));
    if (!j || !j.ok) {
      state.textContent = "\u2717 " + f.name + " \u2014 " + (msg || (W("hub.pair.http-status", { status: r.status })));
      pick.disabled = false; file.value = ""; return;
    }
    const d = j.data;
    state.textContent = (d.kept ? (d.overwrote ? (d.keep_refused ? W("hub.apps.title-version-in-the-library-at-kept", { title: d.title || d.slug, version: d.version || "unstamped", kept: d.kept, keeprefused: d.keep_refused }) : W("hub.apps.title-version-in-the-library-at-kept-2", { title: d.title || d.slug, version: d.version || "unstamped", kept: d.kept })) : (d.keep_refused ? W("hub.apps.title-version-in-the-library-at-kept-3", { title: d.title || d.slug, version: d.version || "unstamped", kept: d.kept, keeprefused: d.keep_refused }) : W("hub.apps.title-version-in-the-library-at-kept-4", { title: d.title || d.slug, version: d.version || "unstamped", kept: d.kept }))) : (d.overwrote ? (d.keep_refused ? W("hub.apps.title-version-in-the-library", { title: d.title || d.slug, version: d.version || "unstamped", keeprefused: d.keep_refused }) : W("hub.apps.title-version-in-the-library-2", { title: d.title || d.slug, version: d.version || "unstamped" })) : (d.keep_refused ? W("hub.apps.title-version-in-the-library-but-the", { title: d.title || d.slug, version: d.version || "unstamped", keeprefused: d.keep_refused }) : W("hub.apps.title-version-in-the-library-3", { title: d.title || d.slug, version: d.version || "unstamped" }))));
    file.value = "";
    pick.disabled = false;
    // The listing re-reads rather than appending what this function assumed: the hub
    // resolved the directory, named the file after its header, and is the one that knows
    // whether the row now exists.
    await renderLibrary();
    if (appList) await loadApps();
  };
}

// ---- the Firmware face's reset button, LAN arm included ------------------------
// The reset modal's opener, gate and press, all of them: app.js keeps only the
// dismissals, and those route back through rtClose so a waiting card is put
// away. RESET ALL over a lead is the cable arm. A paired K2 board takes the
// same wipe over the LAN too — through the hub's signing proxy, but with the
// confirmation on its own glass: the panel asks, the knob answers, and a typed
// word plays no part. A v1.1.18 board has no card, so that arm keeps the typed
// ALL its door demands. The firmware erase stays cable-only: lonely is a whole
// reflash decision no network door should hold.
function tabFwAtLeast(major, minor, patch) {
  const m = /v(\d+)\.(\d+)\.(\d+)/.exec(fwStamp || "");
  if (!m) return false;   // an unreadable stamp gates the door closed, as everywhere else
  const v = [Number(m[1]), Number(m[2]), Number(m[3])];
  const w = [major, minor, patch];
  for (let i = 0; i < 3; i++) {
    if (v[i] > w[i]) return true;
    if (v[i] < w[i]) return false;
  }
  return true;
}

function rtAllowed() {
  return !$("#rt-choices").hidden
    && ($("#rt-settings").checked || $("#rt-firmware").checked);
}

// Which LAN arm the card stands on: "ask" is the factory flow — the orb shows a
// card on its glass and only its knob settles it, so nothing is typed here.
// "old" is v1.1.18's door, which wipes on the word in the query and so wants
// ALL typed as ever. A board that authenticates but has no plain address to
// reach (no answer, or an IPv6 one the lease never shows) gets neither arm:
// the cable still speaks.
function rtArmMode() {
  if ($("#rt-choices").hidden) return "";
  const ip = (current.ip || "").trim();
  const plain = !!ip && ip.indexOf(":") < 0;
  if (current.auth === true) return plain ? "ask" : "";
  return plain && tabFwAtLeast(1, 1, 18) ? "old" : "";
}

function rtLanSettings() {
  return rtArmMode() === "old" && $("#rt-settings").checked && !$("#rt-firmware").checked;
}

// The word box and the firmware row sit on rules app.css gives their own
// display — `.row{display:flex}`, `label{display:flex}` — which outrank the
// hidden attribute's rule from the user agent sheet, exactly the trap app.css
// answers with named [hidden] rules for a dozen other elements. These two are
// this dialog's own furniture, so the dialog says it to them itself: hidden
// for the truth, and the inline style to make the truth show.
function rtPutAway(el, away) {
  el.hidden = away;
  el.style.display = away ? "none" : "";
}

function rtGate() {
  const go = $("#rt-go");
  rtPutAway($("#rt-wordrow"), !(go.dataset.mode === "lan" && go.dataset.lanmode === "old"));
  if (go.dataset.mode === "none") { go.disabled = true; return; }
  if (go.dataset.mode === "lan" && go.dataset.lanmode === "ask") {
    // Once the card stands, the button belongs to the orb's answer; nothing
    // short of a settled card or a fresh dialog hands it back.
    go.disabled = rtWaitId !== "";
    return;
  }
  if (go.dataset.mode === "lan") {
    // The old door's arm: the word is the whole gate, as it has always been.
    go.disabled = !rtAllowed() || !rtLanSettings()
      || $("#rt-word").value.trim().toUpperCase() !== "ALL";
    return;
  }
  go.disabled = !rtAllowed();   // the cable card: the firmware row is the added gate
}

// The dialog's path is the hub's to choose (resetpath.go, F15): it holds the
// pairing and asks the orb. A paired orb that answers over the LAN is reset by
// the K2b ask — a card on its glass, settled by its knob — even when it is on
// the cable too; the cable keeps what only it can do: the firmware erase, and an
// orb the LAN cannot reach or that has not paired this hub.
var rtPlan = null;           // the hub's answer for the dialog now open
var rtOpenSeq = 0;           // which open that answer belongs to

// rtSay writes the one line that says which way the reset goes and what it
// erases, for the plan and the firmware box as they stand now.
function rtSay() {
  const p = rtPlan || { path: "none" };
  const sub = $("#rt-sub");
  const why = { unpaired: (" " + W("hub.reset.the-lan-reset-needs-orb-manager")),
    unreachable: (" " + W("hub.reset.the-orb-does-not-answer-over-the-lan")) }[p.why] || "";
  if ($("#rt-firmware").checked && p.firmware) {
    sub.textContent = W("hub.reset.over-the-cable-port-erases-the", { port: p.port });
  } else if (p.path === "lan") {
    sub.textContent = (p.firmware ? W("hub.reset.over-the-lan-at-ip-erases-wi-fi", { ip: p.ip }) : W("hub.reset.over-the-lan-at-ip-erases-wi-fi-2", { ip: p.ip }));
  } else if (p.path === "lan-old") {
    sub.textContent = W("hub.reset.over-the-lan-at-ip-erases-wi-fi-and", { ip: p.ip });
  } else if (p.path === "cable") {
    sub.textContent = W("hub.reset.over-the-cable-port-erases-wi-fi", { port: p.port }) + why;
  } else {
    sub.textContent = (p.ip ? W("hub.reset.plug-in-the-usb-cable-then-reload") : W("hub.reset.plug-in-the-usb-cable-then-reload-2"));
  }
}

$("#mn-resetbtn").onclick = async () => {
  // One flow at a time: a previous card's watch is stopped here, and a card
  // still waiting on its knob is cancelled and awaited now, so the hub is not
  // left holding a card this page forgot about.
  rtCloseFlow();
  await rtCancelPromise;
  const port = current.port || "";
  const ip = (current.ip || "").trim();
  const go = $("#rt-go");
  const row = $("#rt-firmwarew");
  row.querySelector("input").checked = false;
  $("#rt-firmware").checked = false;
  $("#rt-word").value = "";
  $("#rt-state").textContent = "";
  $("#rt-cancel").textContent = W("hub.page.cancel");       // a settled reset left it reading Close
  $("#rt-choices").hidden = false;
  $("#rt-settings").checked = true;
  $("#rt-settings").disabled = false;
  go.dataset.mode = "none";
  go.dataset.lanmode = "";
  go.disabled = true;
  rtPutAway(row, true);
  rtPutAway($("#rt-wordrow"), true);
  rtPlan = null;
  $("#rt-sub").textContent = W("hub.reset.checking-how-to-reach-the-orb");
  $("#rt-mask").hidden = false;
  const open = ++rtOpenSeq;
  let plan = null;
  try {
    const r = await hubFetch("/api/orb/reset/path?ip=" + encodeURIComponent(ip)
      + "&port=" + encodeURIComponent(port));
    const d = await r.json().catch(() => null);
    if (r.ok && d && typeof d.path === "string") plan = d;
  } catch (e) { /* the hub did not answer: the cable alone, below */ }
  if (open !== rtOpenSeq || $("#rt-mask").hidden) return;   // closed or reopened meanwhile
  rtPlan = plan || { path: port ? "cable" : "none", port, ip: "", firmware: !!port };
  const mode = { lan: ["lan", "ask"], "lan-old": ["lan", "old"], cable: ["erase", ""] }[rtPlan.path]
    || ["none", ""];
  go.dataset.mode = mode[0];
  go.dataset.lanmode = mode[1];
  $("#rt-choices").hidden = mode[0] === "none";
  rtPutAway(row, !rtPlan.firmware);           // an erase is a cable decision, always
  rtPutAway($("#rt-wordrow"), go.dataset.lanmode !== "old");
  rtSay();
  go.disabled = go.dataset.mode === "none";
};

for (const id of ["#rt-settings", "#rt-firmware"])
  $(id).onchange = () => {
    if ($("#rt-firmware").checked) $("#rt-settings").checked = true;
    $("#rt-settings").disabled = $("#rt-firmware").checked;
    rtGate();
  };
$("#rt-word").addEventListener("input", rtGate);

$("#rt-go").onclick = async () => {
  const state = $("#rt-state"), go = $("#rt-go");
  if (!rtAllowed() || go.disabled) return;
  const port = current.port, lan = go.dataset.lanmode;
  go.disabled = true;
  try {
    if ($("#rt-firmware").checked) {
      fpOpen();
      const { ok } = await streamFlash("/api/lonely", { port, confirm: "LONELY" }, fpUI());
      if (ok) {
        await refreshPorts();
        pullFound();
        // The progress panel closes with the modal, as every other flash door's does on
        // success; a refused erase never reaches here, so its reason stays on screen.
        fpClose();
        $("#rt-mask").hidden = true;
        show("manage");
        location.hash = "";
        $("#mn-find-note").textContent = "";
      }
    } else if (lan === "ask") {
      await rtAsk(go, state);   // the factory flow; it owns the button meanwhile
    } else if (lan === "old") {
      state.textContent = W("hub.reset.clearing-settings-over-the-lan");
      const r = await hubFetch("/orb/" + encodeURIComponent(current.ip) + "/api/v1/factory?confirm=ALL",
        { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
      const d = await r.json().catch(() => null);
      if (!r.ok || (d && d.error)) throw new Error(said(d) || (W("hub.pair.http-status", { status: r.status })));
      state.textContent = W("hub.reset.settings-cleared-the-orb-rebooted-as");
      pullFound();
    } else {
      state.textContent = W("hub.reset.clearing-settings");
      const r = await hubFetch("/api/orb/cmd", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ port, mac: current.mac, command: "reset", operand: "ALL" }),
      });
      const j = await r.json().catch(() => ({}));
      if (!r.ok || j.ok === false) throw new Error(said(j) || (W("hub.pair.http-status", { status: r.status })));
      state.textContent = W("hub.reset.settings-cleared-the-orb-is-ready-to");
      pullFound();
    }
  } catch (e) {
    state.textContent = e.message;
  } finally {
    rtGate();   // re-arms the button exactly where the flow now stands
  }
};

// The firmware row, on cable cards only: a whole reflash decision is too large
// for a checkbox buried under the choices, and the box it drives stays the one
// state every other reader knows. Unchecking restores the settings arm as it
// was; pressing Reset with it checked runs the very stream the old checkbox ran.
$("#rt-firmwarew-box").onchange = (e) => {
  const armed = e.target.checked;
  $("#rt-firmware").checked = armed;
  if (armed) $("#rt-settings").checked = true;
  $("#rt-settings").disabled = armed;
  rtSay();      // the line follows the box: the firmware erase is the cable's
  rtGate();
};

// ---- the factory flow: the panel asks, the orb's knob answers -----------------
// A paired K2 settles a factory card on its glass, not in this page. The press
// sends one POST; the answer is whatever the orb says, and the watching starts
// only once the card stands. One flow at a time: each carries a generation, and
// any dismissal takes the watch down with it — and a card still waiting on its
// knob is put back, best effort, before the panel lets the human walk.
var rtGen = 0;
var rtTimer = null;          // the pending wake-up, when a watch is running
var rtWaitId = "";           // the card being watched, empty once it has settled
var rtCancelPromise = Promise.resolve();

function rtOrbPost(route, body) {
  return hubFetch("/orb/" + encodeURIComponent(current.ip) + route, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

function rtStopWatch() {
  rtGen++;             // any answer still in flight belongs to the old flow
  rtWaitId = "";
  if (rtTimer) { clearTimeout(rtTimer); rtTimer = null; }
}

// Every path that closes the card comes through here, and so through the cancel.
function rtCloseFlow() {
  const id = rtWaitId;
  rtStopWatch();
  if (id) {
    rtCancelPromise = rtOrbPost("/api/v1/factory/cancel", { reset: id }).then(() => { }, () => { });
  }
}

// Stop watching, take a waiting card down, and hide the dialog.
function rtClose() {
  rtCloseFlow();
  $("#rt-mask").hidden = true;
}

$("#rt-cancel").onclick = () => rtClose();

async function rtAsk(btn, state) {
  const gen = rtGen;
  state.textContent = W("hub.reset.asking-the-orb");
  let r, d = null;
  try {
    r = await rtOrbPost("/api/v1/factory", { confirm: "ALL" });
    d = await r.json().catch(() => null);
  } catch (e) {
    state.textContent = W("hub.reset.the-orb-did-not-answer");
    btn.disabled = false;
    return;
  }
  if (gen !== rtGen) return;             // the card was dismissed while asking
  if (!r.ok || (d && d.error)) {
    // Any refusal speaks the orb's own sentence — the busy door included.
    state.textContent = said(d) || (W("hub.pair.http-status", { status: r.status }));
    btn.disabled = false;
    return;
  }
  rtWaitId = typeof d.reset === "string" ? d.reset : "";
  state.textContent = W("hub.reset.press-the-knob-on-the-orb-to-erase");
  btn.disabled = true;
  rtWatch(gen, state, btn);
}

function rtWatch(gen, state, btn) {
  rtTimer = setTimeout(async () => {
    rtTimer = null;
    if (gen !== rtGen) return;
    let r, d = null;
    try {
      r = await rtOrbPost("/api/v1/factory/wait", { reset: rtWaitId });
      d = await r.json().catch(() => null);
    } catch (e) {
      if (gen !== rtGen) return;
      state.textContent = W("hub.reset.the-orb-stopped-answering-if-you");
      return;
    }
    if (gen !== rtGen) return;
    const st = (d && (d.status || d.state)) || "";   // the core answers `state`
    if (r.status === 408 || st === "pending" || st === "confirm") {
      // Nothing settled yet. The core answers a live wait with a plain
      // confirm, not a long hang; this beat is one second of a watch whose
      // real ending is a press, a cancellation, or the card's two-minute
      // expiry — after which the wait turns to no_reset and the line below.
      rtWatch(gen, state, btn);
      return;
    }
    rtWaitId = "";                       // settled: a dismissal now owes no cancel
    if (st === "resetting") {
      state.textContent = W("hub.reset.the-orb-is-erasing-itself-and");
      pullFound();                       // the row must stop claiming its hub
      rtGone(gen, state, Date.now());    // the bench's "it just stays": watch it go, then say so
      return;
    }
    state.textContent = W("hub.reset.cancelled-on-the-orb-or-no-answer-in");
    btn.disabled = false;
  }, 1000);
}

// rtGone ends a confirmed LAN reset (bench integration-9b note: the modal "has no way of
// knowing it succeeded so it just stays"). The orb answers `resetting`, then restarts into its
// setup hotspot and leaves this LAN, so the end the panel can see is the orb going quiet: the
// first status that does not answer ends it with the result in words and Close in place of
// Cancel. An orb still answering after RT_GONE_MS says that instead — never a silent wait.
const RT_GONE_MS = 45000;
function rtGone(gen, state, since) {
  rtTimer = setTimeout(async () => {
    rtTimer = null;
    if (gen !== rtGen) return;
    let up = false;
    try {
      const r = await hubFetch("/orb/" + encodeURIComponent(current.ip) + "/api/v1/status");
      up = r.ok;
    } catch (e) { up = false; }
    if (gen !== rtGen) return;
    if (!up) {
      state.textContent = W("hub.reset.done-the-orb-erased-its-settings-and");
      $("#rt-cancel").textContent = W("hub.page.close");
      pullFound();
      return;
    }
    if (Date.now() - since >= RT_GONE_MS) {
      state.textContent = W("hub.reset.the-orb-said-it-would-erase-but-it", { s: Math.round(RT_GONE_MS / 1000) });
      $("#rt-cancel").textContent = W("hub.page.close");
      return;
    }
    rtGone(gen, state, since);
  }, 1500);
}

// The face's own test hook for the LAN factory flow, shared with the human's
// press: current.ip must be a plain address the hub can reach. The suite drives
// this against the enforcing fake; it answers null when this card stands on no
// LAN ask arm, and otherwise a promise kept once the flow reaches its verdict.
function rtOpenAskFlow() {
  if (rtArmMode() !== "ask") return null;
  const state = $("#rt-state"), go = $("#rt-go");
  go.dataset.mode = "lan";
  go.dataset.lanmode = "ask";
  go.disabled = true;                    // the press's lock, same as the press itself
  return rtAsk(go, state).then(() => ({
    waited: () => rtWaitId,
    state: () => state.textContent,
  }));
}

// app.js's loadThemes reports through these two instead of writing a flag across
// the file boundary: each classic script owns its own declarations, and the
// jscheck suite enforces exactly that. The Themes face owns its card outright —
// the reveal is the fetch's answer, the hide is the no-board answer's.
function orbThemeListShown() { $("#mn-themecard").hidden = false; }
function orbThemeListHidden() { $("#mn-themecard").hidden = true; }

// ---- face: Pairing ------------------------------------------------------------
// This hub's standing with this one orb. The card reads the orb's own §9 list
// through the hub (the orb is the authority on who may knock), offers the LAN
// handshake with its six digits and one knob press, the cable verb when this hub
// holds the lead, and the key door for callers that can do a handshake at all.
// A key's secret is on this page exactly once: the answer panel, then Done, then
// nowhere. The hub's doors answer raw JSON — no ok/data envelope — so every
// fetch here parses the reply itself and reads the sentence out of a refusal.

let pairPoll = 0;                    // the code watch's timer, if one is running
let pairBarOn = false;               // what the switch-over bar is showing
let pairKnownFor = "";               // ip whose unpaired verdict we last read

// pairOpen is the face's first read: the state line, the caller list, and the
// cable press if this hub holds a lead on this board.
function pairOpen() {
  return pairReadList();
}

// pairDoor is every pairing fetch: token attached, JSON both ways, the refusal's
// sentence surfaced as the Error's message so one shape covers state and press.
async function pairDoor(method, path, payload) {
  const opts = { method };
  if (payload !== undefined) {
    opts.headers = { "Content-Type": "application/json" };
    opts.body = JSON.stringify(payload);
  }
  const r = await hubFetch(path, opts);
  let d = null;
  try { d = await r.json(); } catch (e) { d = null; }
  if (!r.ok) throw new Error(said(d) || (W("hub.pair.http-status", { status: r.status })));
  return d || {};
}

async function pairReadList() {
  const state = $("#pr-state"), msg = $("#pr-msg");
  $("#pr-cable").hidden = !current.port;
  let d;
  try {
    d = await pairDoor("GET", "/api/orb/paired?ip=" + encodeURIComponent(current.ip));
  } catch (e) {
    const say = String(e.message || e);
    pairNoticed(say);
    // BF §12: an orb that changed owner signed this hub out with everything else paired before.
    // v1.9.2 §9: the sentence is pairRefusalText's, so this face says the same honest word the
    // fleet card, the location card and the console say for the same answer.
    state.textContent = pairRefusalText(say);
    pairRenderList(null, "");
    return;
  }
  const own = d.hub || d.you || "";
  const mine = (d.callers || []).find((c) => c.id === own);
  state.textContent = (mine ? W("hub.pair.paired-as-name", { name: mine.name }) : (own ? W("hub.pair.this-hub-has-a-caller-id-here-but") : W("hub.pair.orb-manager-is-not-paired-with-this")));
  pairKnownFor = own ? current.ip : "";
  pairRenderList(d.callers || [], own);
  stopPairPoll();
}

// pairRenderList draws the orb's callers: kind word, last use, this hub's own
// row marked, and a Remove on every row — the orb is the one that enforces it.
function pairRenderList(rows, own) {
  const ul = $("#pr-list");
  ul.textContent = "";
  if (rows === null) return;
  if (!rows.length) {
    const li = document.createElement("li");
    li.className = "hint";
    li.textContent = W("hub.pair.the-orb-lists-no-callers");
    ul.appendChild(li);
    return;
  }
  // Bench integration-9b note: re-pairing from a fresh config left the old caller listed
  // beside the new one (two "Orb Manager on Legion7Pro", two "bench-laptop"). The rule: the orb
  // keeps every pairing — a fresh config's pairing is a new caller with its own secret, and
  // neither the orb nor this hub can prove the old row's secret is gone (a backup, a second
  // checkout, another machine with the same name). The same device re-pairing from the config
  // that holds its old row has it retired by the hub on the spot (retireCaller); from a fresh
  // config the hub cannot know the old row, so this face names the pair of rows and the owner
  // removes the stale one, which its last use tells apart.
  const sameName = new Map();
  for (const c of rows) {
    const k = (c.kind || "") + "\u0000" + (c.name || "");
    sameName.set(k, (sameName.get(k) || 0) + 1);
  }
  for (const c of rows) {
    const li = document.createElement("li");
    const what = c.kind === "key" ? ((c.type === "bearer" ? W("hub.pair.bearer-key") : W("hub.pair.signed-key"))) : c.kind;
    const label = document.createElement("b");
    label.textContent = c.name || c.id;
    li.appendChild(label);
    const bits = [what];
    if (c.kind === "key" && Array.isArray(c.scopes) && c.scopes.length) bits.push(c.scopes.join(" "));
    bits.push((c.last_use ? W("hub.pair.used-pairago", { pairago: pairAgo(c.last_use) }) : W("hub.pair.never-used")));
    const span = document.createElement("span");
    span.className = "hint";
    span.textContent = " \u00b7 " + bits.join(" \u00b7 ");
    li.appendChild(span);
    if (own && c.id === own) {
      const tag = document.createElement("span");
      tag.className = "tag";
      tag.textContent = W("hub.pair.this-hub");
      li.appendChild(tag);
    } else if (c.name && sameName.get((c.kind || "") + "\u0000" + c.name) > 1) {
      const dup = document.createElement("span");
      dup.className = "hint";
      dup.textContent = " \u00b7 " + W("hub.pair.another-caller-has-this-name-if-this");
      li.appendChild(dup);
    }
    const off = document.createElement("button");
    off.type = "button";
    off.className = "ghost";
    off.textContent = W("hub.pair.remove");
    off.onclick = async () => {
      const who = (own && c.id === own ? W("hub.pair.this-hub-s-own-pair") : W("hub.pair.name", { name: c.name || c.id }));
      const gone = await askConfirm({
        title: W("hub.pair.remove-this-caller"),
        body: W("hub.pair.remove-who-from-this-orb", { who: who }),
        detail: W("hub.pair.writes-made-with-it-stop-working-at"),
        yes: W("hub.pair.remove"),
      });
      if (!gone) return;
      try {
        await pairDoor("POST", "/api/orb/paired/remove", { ip: current.ip, id: c.id });
      } catch (e) {
        $("#pr-msg").textContent = String(e.message || e);
        return;
      }
      if (own && c.id === own) pairBar(true);
      pairKnownFor = "";
      await pairReadList();
    };
    li.appendChild(off);
    ul.appendChild(li);
  }
}

function pairAgo(sec) {
  const s = Math.max(0, Math.floor(Date.now() / 1000) - Number(sec || 0));
  if (s < 45) return W("hub.pair.just-now");
  if (s < 5400) return W("hub.pair.s-m-ago", { s: Math.round(s / 60) });
  if (s < 172800) return W("hub.pair.s-h-ago", { s: Math.round(s / 3600) });
  return W("hub.pair.s-d-ago", { s: Math.round(s / 86400) });
}

// pairStart is the LAN handshake: Pair on the face, Pair now on the bar. The
// press answers as soon as the hub has the code, and the face then watches for
// the knob: paired lands the list, none says the glass went dark under us.
async function pairStart() {
  const btn = $("#pr-pair"), msg = $("#pr-msg");
  btn.disabled = true;
  msg.textContent = "";
  try {
    const d = await pairDoor("POST", "/api/orb/pair", { ip: current.ip });
    if (d.state === "confirm") pairShowCode(d.code);
    else if (d.state === "paired") await pairLanded();
    pairWatch();
  } catch (e) {
    const say = String(e.message || e);
    msg.textContent = say;
    // An already-running session answers 409: the code is on the glass and on
    // the watch below, not a failure to leave the operator standing at.
    if (/already pairing/.test(say)) pairWatch();
    else pairNoticed(say);
  } finally {
    btn.disabled = false;
  }
}

function pairShowCode(code) {
  const six = String(code || "").replace(/\D/g, "");
  const half = Math.ceil(six.length / 2);
  const digits = esc(six.slice(0, half)) + " " + esc(six.slice(half));
  const bold = document.createElement("b");
  bold.textContent = digits;
  $("#pr-code-what").replaceChildren(...W.rich("hub.pair.check-the-orb-shows-code", { code: bold }));
  $("#pr-code").hidden = false;
  $("#pr-code-state").textContent = W("hub.pair.waiting-for-the-press");
}

// pairWatch follows a handshake already in flight — a face opened mid-pair, or
// a 409 that says one is running, finds the session here and reads the code.
function pairWatch() {
  stopPairPoll();
  pairPoll = setInterval(() => {
    pairPollTick().catch(() => {});
  }, 1200);
}

async function pairPollTick() {
  let d;
  try {
    d = await pairDoor("GET", "/api/orb/pair/status?ip=" + encodeURIComponent(current.ip));
  } catch (e) {
    stopPairPoll();
    $("#pr-code").hidden = true;
    $("#pr-msg").textContent = String(e.message || e);
    return;
  }
  if (d.state === "starting") return;
  if (d.state === "confirm") {
    if ($("#pr-code").hidden) pairShowCode(d.code);
    return;
  }
  stopPairPoll();
  if (d.state === "paired") await pairLanded();
  else { $("#pr-code").hidden = true; pairReadList(); }   // none: the glass moved on
}

function stopPairPoll() {
  if (pairPoll) { clearInterval(pairPoll); pairPoll = 0; }
}

async function pairLanded() {
  $("#pr-code").hidden = true;
  $("#pr-msg").textContent = "";
  pairKnownFor = current.ip;
  pairBar(false);
  await pairReadList();
  await pairSeedWiped(current.ip);
}

// i8 bench note (owner, 2026-11-21): "if sd card is wiped, seed it" — the clock and its
// Skeleton face, nothing else. A phone setup plus Pair never ran the join-time seed, so an
// orb whose card the setup erase just emptied came back with no clock. The orb says so in
// its plain status (sd.wipe "erased", this boot only); the seed is the join's own
// only=clock auto run, which installs the clock and the theme that rides it and skips on
// its own when the card already holds themes. Once per orb per page load.
const pairSeeded = new Set();
async function pairSeedWiped(ip) {
  if (!ip || pairSeeded.has(ip)) return;
  let st = null;
  try { st = await readDeviceJSON(await hubFetch("/orb/" + encodeURIComponent(ip) + "/api/v1/status")); }
  catch (e) { return; }   // no answer is no verdict: the owner can still press Install on Clock
  if (!st || !st.sd || st.sd.wipe !== "erased") return;
  pairSeeded.add(ip);
  const msg = $("#pr-msg");
  msg.textContent = W("hub.pair.the-sd-card-was-just-erased-putting");
  let ok = false, why = "";
  try { ok = await streamInstall(ip, "clock", true, null, false, false); why = gLastRefusal; }
  catch (e) { ok = false; why = String(e.message || e); }
  // Bench integration-9b F29: the run's own sentence, not a guess. The hub checks the clock
  // will install before the Skeleton goes on, and takes a refused copy back off the card, so
  // the sentence says what is (and is not) on the orb.
  msg.textContent = ok ? W("hub.pair.the-clock-and-its-skeleton-face-are")
    : why ? W("hub.pair.the-clock-didn-t-go-back-on-why", { why })
    : W("hub.pair.the-clock-didn-t-go-back-on-press");
}

async function pairCablePress() {
  const msg = $("#pr-msg");
  msg.textContent = "";
  try {
    const d = await pairDoor("POST", "/api/orb/pair",
      { ip: current.ip, cable: true, port: current.port });
    await pairLanded();
    msg.textContent = W("hub.pair.paired-over-the-cable-as-name", { name: d.name || W("hub.page.orb-manager") });
  } catch (e) {
    msg.textContent = String(e.message || e);
    pairNoticed(msg.textContent);
  }
}

// v1.9.8 (owner, 2026-11-28): API keys are a feature an orb's firmware turns on, off by default.
// New API key is offered only to an orb whose status says "keys": true; any other orb (v1.9.8's
// default, and every older orb, which does not say) has no mint form here, and one left open
// from another orb closes.
function pairKeysSeen(on) {
  $("#pr-newkey").hidden = !on;
  if (!on) $("#pr-form").hidden = true;
}

// --- the key door: mint once, show once, forget on Done -------------------------

function pairForm(open) {
  $("#pr-form").hidden = !open;
  $("#pk-msg").textContent = "";
  if (!open) return;
  $("#pk-name").value = "";
  $("#pk-type").value = "signed";
  for (const box of $$("#pk-scopes input")) box.checked = false;
  pairTypeGate();
  $("#pk-name").focus();
}

// pairTypeGate is the form saying what the door will do anyway: a bearer key is
// replayable on the LAN, so the device answers it on the control doors and
// nowhere else, whatever the boxes say.
function pairTypeGate() {
  const bearer = $("#pk-type").value === "bearer";
  for (const box of $$("#pk-scopes input")) {
    box.disabled = bearer && box.value !== "control";
    if (bearer) box.checked = box.value === "control";
  }
}

async function pairMint() {
  const msg = $("#pk-msg");
  msg.textContent = "";
  const name = $("#pk-name").value.trim();
  if (!name) { msg.textContent = W("hub.pair.the-key-needs-a-name"); return; }
  const type = $("#pk-type").value;
  const scopes = $$("#pk-scopes input").filter((b) => b.checked).map((b) => b.value);
  if (!scopes.length) { msg.textContent = W("hub.pair.pick-at-least-one-scope"); return; }
  let d;
  try {
    d = await pairDoor("POST", "/api/orb/keys", { ip: current.ip, name, type, scopes });
  } catch (e) {
    msg.textContent = String(e.message || e);
    return;
  }
  $("#pr-form").hidden = true;
  $("#pr-key").hidden = false;
  $("#pr-key-name").textContent = d.name || name;
  $("#pr-key-kind").textContent = (d.type === "bearer" ? W("hub.pair.bearer-key-scopes-sent-as-the", { scopes: (d.scopes || []).join(" ") }) : W("hub.pair.signed-key-scopes-id-and-secret-for", { scopes: (d.scopes || []).join(" ") }));
  $("#pr-key-value").textContent = d.type === "bearer"
    ? (d.bearer || "")
    : W("hub.pair.id-id-secret-secret", { id: d.id, secret: d.secret || "" });
  pairReadList().catch(() => {});
}

// --- the switch-over bar ---------------------------------------------------------
// The one sentence that means the rules changed under this hub's feet: the orb
// went from open to K2-enforcing, or a pair was removed from the orb itself.

function pairBar(on) {
  pairBarOn = !!on;
  $("#mn-pairbar").hidden = !pairBarOn;
}

// pairAuthSeen is every status read's line about enforcement: off means the bar
// is a lie; on means the bar appears the moment the hub learns it has no pair.
function pairAuthSeen(on) {
  if (!on) { pairKnownFor = current.ip; pairBar(false); return; }
  if (pairBarOn || pairKnownFor === current.ip) return;
  pairKnownFor = current.ip;
  pairDoor("GET", "/api/orb/paired?ip=" + encodeURIComponent(current.ip))
    .then(() => pairBar(false))
    .catch(() => { pairKnownFor = ""; pairBar(true); });
}

// pairRefusalText is a pairing refusal's honest sentence, spelled from the answer that carried it
// (v1.9.2 §9, ruling 10). The two sentences a pairing refusal is made of are mapped here and
// nowhere else: the owner change says what it says, the never-paired answer says the hub is not
// paired, and anything that is not one of these two comes back exactly as it arrived. Every
// surface that renders a refusal calls this — the Pairing face's state line, the fleet card's
// reason, the location card, the console's error tail — so no surface composes its own excuse
// around a sentence the orb already said. Nothing is remembered and nothing is cached: the word
// is read off the answer each time, and a hub refused again shows the sentence again.
function pairRefusalText(say) {
  const s = String(say == null ? "" : say);
  if (/has a new owner since this was paired/.test(s)) return W("hub.pair.orb-no-longer-knows-this-computer");
  if (/pair with this orb first/.test(s)) return W("hub.pair.orb-manager-is-not-paired-with-this");
  return s;
}

// pairRefused is the retry ladders' one question, and it is the same exact pair of sentences, so
// it stays narrow on purpose: a handover path's 401 says something else and is not a pairing
// refusal. An orb that answered one of these two sentences ANSWERED — the ladder's mid-boot case
// is a read that timed out, and that case is unchanged. A refusal is final: the loc and status
// ladders retire, and re-arm only on a user action (opening the card again, reloading the page).
function pairRefused(say) {
  const s = String(say == null ? "" : say);
  return s !== "" && pairRefusalText(s) !== s;
}

// pairNoticed is the sentence hook: app.js's readDeviceJSON and this face's own
// refusals call it with anything the orb said, and one sentence means the bar.
function pairNoticed(say) {
  if (pairRefused(say)) {
    pairKnownFor = "";
    pairBar(true);
    // The bar's hint line is the refusal's own sentence rather than the generic switch-over
    // word while a refusal is what the hub actually heard (v1.9.2 §9); the markup's static
    // sentence returns whenever the next refusal is a different one.
    const what = $("#mn-pairbar-what");
    if (what) what.textContent = pairRefusalText(say);
  }
}

$("#pr-pair").onclick = pairStart;
$("#pr-cable").onclick = pairCablePress;
$("#pr-newkey").onclick = () => pairForm($("#pr-form").hidden);
$("#pk-type").onchange = pairTypeGate;
$("#pk-go").onclick = pairMint;
$("#pk-cancel").onclick = () => pairForm(false);
$("#pr-key-done").onclick = () => {
  $("#pr-key").hidden = true;
  $("#pr-key-value").textContent = "";
  pairReadList().catch(() => {});
};
$("#mn-pairbar-go").onclick = () => { showTab("pair"); pairStart(); };

// The library import lives on the Apps card, whose markup is static, so it binds once
// at load rather than per render — a rebind on every render would stack handlers on the one
// file input and install a picked file twice.
wireLibraryImport();
wireLibraryRestore();
showTab("orb");






