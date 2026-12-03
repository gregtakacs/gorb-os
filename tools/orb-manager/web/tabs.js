// tabs.js — the orb view's faces, dormant until opened.
//
// app.js owns the page's bones; this file owns the tab SHAPE: the router, the
// one-request-per-tab-per-board discipline, the apps ledger with its sub-tabs,
// the card file manager, and the LAN arm of the reset dialog. It loads after
// app.js and rebinds the few handlers whose old single-tab behavior it replaces
// (the reset button). Every request this file makes answers to a tab the
// operator opened for THIS board — no face prefetches another's data.
"use strict";

let tabNow = "settings";
const tabLoaded = new Set();
let badgesFor = "";   // the board warmBadges last counted for
let fwStamp = "";              // status's fw line, for the doors that gate on it

// tabOffered is the smaller question tabPaneVisible never answers: does this
// board have the means to serve this face at all? Orb settings is the only face
// with an outward requirement — with no address there is no page to frame — and
// the button is withdrawn rather than opened onto a dead relay. A cable-only
// board is provisioned from the New Orb flow over the lead, which is a different
// door on a different face, and it stays reachable there.
function tabOffered(name) {
  // The Orb settings face is the orb's own page, reached over the LAN through the hub's
  // relay: a board with no address has no page to frame.
  if (name === "settings") return !!current.ip;
  return true;
}

// showTab is the whole router: it withdraws unofferable buttons, keeps the
// operator's choice when it can be honored, and falls back to the Orb settings face
// when it cannot, or to Firmware for a board with no address (the common arrival is
// a board losing its lease under an open settings face, which orbTabsStatus reports
// here on the next status read).
function showTab(name) {
  if (!tabOffered(name)) name = tabOffered("settings") ? "settings" : "fw";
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
  // Leaving the orb's own page closes it, so the way back is a fresh load (owner 2026-11-30: an
  // app installed under the Apps face left the page listing no apps and no themes). Whatever the
  // page itself changed (an app uninstalled, a theme deleted there) the Apps and Themes faces read
  // fresh too.
  if (tabNow === "settings" && name !== "settings") {
    settingsClose();
    cardChanged();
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
  else if (name === "settings") lazyTab("settings", settingsOpen);
}

// themeOpen is the Themes face's first request. The listing is the device's own
// (the hub's /api/theme/list wraps GET /api/v1/sd), and app.js owns the card:
// previews, the store press, the refusal witnesses. This face only decides WHEN
// the read happens — on a press, never on the Apps face's coattails.
function themeOpen() {
  // The theme library's directory under the list, in startup's own words, as the Apps face
  // names the app library's (owner 2026-11-30). A hub that will not answer leaves the line off.
  getJSON("/api/library").then((d) => {
    if (typeof libWhere === "function") libWhere($("#th-where"), d, "themes");
  }, () => {});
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
  stopPairPoll();                 // nor is a handshake watched across a board change
  settingsClose();                // nor is the last orb's settings page, still live in the frame
  settingsLeftFor = "";
  $("#mn-settings-state").textContent = "";
  pairKnownFor = "";
  pairBar(false);
  $("#mn-pairbar-code").hidden = true;
  $("#mn-pairbar-msg").textContent = "";
  themeFaceReset();
  appList = null; appsSub = "clock"; cardApps = []; appData = null;
  fwStamp = "";
  tabNow = tabOffered("settings") ? "settings" : "fw";
  document.querySelectorAll("#orb .tabpane").forEach((p) => { p.hidden = true; });
  document.querySelectorAll("#orb-tabs .tab").forEach((b) => {
    b.hidden = !tabOffered(b.dataset.tab);
    b.classList.toggle("on", b.dataset.tab === tabNow);
  });
}

// orbTabsStatus is loadOrb's hook: the stamp gates the LAN reset door, the
// open faces refresh themselves against the truth this read carries, and the
// shape re-asserts — a board that lost its address loses the settings face out
// from under whoever was standing on it, and lands back on the face that is
// offered (on Firmware, for a board with no address).
function orbTabsStatus(st) {
  fwStamp = (st && st.fw) || "";
  pairAuthSeen(!!(st && st.auth === 1));   // the switch-over bar reads the same line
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
// ---- the search box: a city or coordinates ----
// The join dialog's "Where is this orb?" reads this list (app.js); the city
// search that once fed the Orb face's home card is gone, the dialog stays.
let homeCities = null;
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
  // greg 2026-12-03: the three caps that read "uses …" until then (same words as the site's caps.ts).
  ring: "lights the ring around the glass",
  press: "can take knob presses while another app is on the glass",
  photos: "shows your photos",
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

// D53: the caps the approval dialog quotes are the ones of the file the run installs.
// Card-first (the same rule installRun passes to streamInstall): the card's file when a
// card is in the slot and readable, the shelf copy otherwise. The card row's caps arrive
// as a comma-space joined string from /api/v1/apps — split on exactly that. `null` means
// THIS PAGE CANNOT KNOW — no lib entry, or an entry that never named its caps — and the
// dialog says hub.apps.caps-unknown. It must never render CAP_EMPTY_SENTENCE for an
// unknown: a disclosure that reads "uses nothing beyond its own screen" is the exact
// blanking D53 exists to stop.
function runCaps(e, force) {
  if (!force && e.card && e.card.ok) {
    const raw = e.card.caps;
    if (typeof raw !== "string" || raw === "") return raw === "" ? [] : null;
    return raw.split(", ");
  }
  if (!e.lib) return null;
  return Array.isArray(e.lib.caps) ? e.lib.caps : [];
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

// ---- the dial's order: read, not edited ------------------------------------------------
// The apps on the dial come first in the list below, in the order the knob walks them —
// that order, and the rotation, are set in Orb settings (owner, 2026-11-30). This face
// only READS the carousel so its rows can honor the dial's order; carApps() is the
// honest view of the answer, and a board that will not answer says so and the list
// falls back to name order.
let carData = null;

async function loadCarousel() {
  carData = null;
  if (!current.ip || fwBelow("v1.2.20")) return;
  try {
    carData = await readDeviceJSON(await hubFetch("/orb/" + encodeURIComponent(current.ip) + "/api/v1/carousel"));
  } catch (e) { carData = { error: String(e && e.message || e) }; }
}

function carApps() {
  return carData && !carData.error && Array.isArray(carData.apps) ? carData.apps : null;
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
  const list = document.createElement("div");
  list.className = "applist";
  for (const e of onDial) list.appendChild(appRow(e));
  if (onDial.length && rest.length) {
    const sep = document.createElement("p");
    sep.className = "hint sep";
    sep.textContent = W("hub.apps.not-on-this-orb");
    list.appendChild(sep);
  }
  for (const e of rest) list.appendChild(appRow(e));
  body.appendChild(list);
  const ups = rows.filter((e) => updateGate(e)).length;
  tabBadge("apps", ups, W("hub.apps.n-app-updates-in-the-hub-library", { n: ups }));
  const st = $("#mn-appstate");
  // The list redraws on every change: one chip, replaced, never one per redraw.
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

function appRow(e) {
  const a = e.installed, c = e.card, f = e.lib;
  // The row is the face's table (owner, 2026-11-04): the name over its chips, then the
  // presses in fixed columns, the same verb in the same column on every row. An update is
  // a filled chip and a filled button, not a clause inside a sentence; the whole sentence
  // stays on hover.
  const row = document.createElement("div");
  row.className = "arow";
  row.dataset.slug = e.slug;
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
  // A shipped app's row has no Remove: the hub's library is what a shipped app ships in, so
  // there is no file here for a press to take away (vendored-shelf-design.md §11.5). Its slot
  // stays empty, like any other press a row does not offer, so the buttons keep their columns
  // (owner, v1.9.16 bench 20: the "ships with Orb Manager" note sat out of line and told an
  // owner nothing they could act on).
  if (f && !f.shipped)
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
// The button's face follows the row's state, not the caller's moment: a re-render swaps
// the label between press and completion, and the completion line would verb the wrong
// word. The label is re-derived from data-args (the same spine app.js' buttons grew in
// v1.9.13 K5.3), so updateLabel reads the CURRENT force state off the entry.
function updateLabel(btn) {
  const args = btn.getAttribute("data-args");
  if (!args) return;
  let p;
  try { p = JSON.parse(args); } catch (err) { return; }
  const e = (typeof appList !== "undefined" && appList.find((x) => x && x.slug === p.slug)) || p;
  const force = !!p.force || updateGate(e);
  btn.textContent = force ? W("hub.apps.update") : W("hub.apps.install");
}

function installButton(e, txt, name, force) {
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "ghost";
  btn.textContent = name;
  btn.setAttribute("data-args", JSON.stringify({ slug: e.slug, force: !!force }));
  btn.onclick = () => { updateLabel(btn); installRun(e, btn, txt, btn.textContent, force); };
  btn.title = (force ? W("hub.apps.push-the-hub-s-newer-release-onto") : W("hub.apps.put-this-app-on-the-orb-in-hand"));
  return btn;
}

// installRun is installButton's press itself, spelled out so §7.4's site Update and the
// banner's Update can walk the exact same ladder after the add door has put newer bytes
// on the shelf: one run, one progress panel, one re-read. The install path does not fork,
// it gains a step — which is the whole shape of ruling 18's "the site adds no install
// path of its own".
async function installRun(e, btn, txt, name, force) {
  if (!orbIP) { txt.textContent = W("hub.apps.no-orb-in-hand-connect-one-first"); return false; }
  // D53: the owner approves the capability disclosure BEFORE this hub puts a byte
  // on the wire. Cancel returns without fpOpen(), without streamInstall(), without
  // a re-read — the row simply stays as it was. The caps quoted are those of the
  // file the run installs (runCaps: card file first, exactly like the run itself);
  // a source this page cannot read says so rather than showing "uses nothing".
  {
    const caps = runCaps(e, force);
    const detail = caps === null ? W("hub.apps.caps-unknown") : capSentence(caps);
    // The card-file roads ask with hub.apps.caps-confirm - the question names the
    // caps and asks "Install anyway?", because the thing being approved is THIS file;
    // the shelf roads name the orb instead, because the same hub copy could land on
    // any board. One source, one sentence.
    const fromCard = !force && e.card && e.card.ok;
    const go = await askConfirm({
      title: W("hub.apps.install-update-confirm-title", { name: e.title || e.slug }),
      body: fromCard ? W("hub.apps.caps-confirm", { caps: detail })
                     : W("hub.apps.install-update-confirm-body", { orb: (current && current.name) || orbIP, caps: detail }),
      danger: false,
    });
    if (!go) {
      txt.textContent = W(force ? "hub.apps.updating-title-on-orbip" : "hub.apps.installing-title-on-orbip",
                          { title: e.title || e.slug, orbip: orbIP }) + " - " + W("hub.apps.install-not-started");
      return false;
    }
  }
  btn.dataset.run = name;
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
  // The label follows the verb the press confirmed, not the toggle's current face:
  // a flip of Install/Update between press and completion leaves the WRONG word
  // (app.js' install flow already obeys this; appsTab was the exception).
  btn.textContent = ok ? (btn.dataset.run || name) + "ed" : was;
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
  // OM-a (bench v1.9.16e): over the network the firmware erase is not offered, and nothing
  // said why. One line, whichever LAN plan stands.
  const needsCable = (p.path === "lan" || p.path === "lan-old") && !p.firmware && !p.port
    ? " " + W("hub.reset.erase-firmware-needs-the-cable") : "";
  if ($("#rt-firmware").checked && p.firmware) {
    sub.textContent = W("hub.reset.over-the-cable-port-erases-the", { port: p.port });
  } else if (p.path === "lan") {
    sub.textContent = (p.firmware ? W("hub.reset.over-the-lan-at-ip-erases-wi-fi", { ip: p.ip }) : W("hub.reset.over-the-lan-at-ip-erases-wi-fi-2", { ip: p.ip })) + needsCable;
  } else if (p.path === "lan-old") {
    sub.textContent = W("hub.reset.over-the-lan-at-ip-erases-wi-fi-and", { ip: p.ip }) + needsCable;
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

// ---- face: Orb settings -------------------------------------------------------
// The orb's own settings page, served by the orb and framed on an origin of its own
// (om-settings-design §6.2). The hub answers the origin and the page's token; the page
// asks the hub's relay, which signs for it, so the hub's pairing secret never comes
// near the frame. An unpaired hub frames nothing: the pair bar is the way forward, and
// the face reopens on its own once a pairing lands.

let settingsGen = 0;        // which open an answer belongs to; a close or a newer open retires it
let settingsOrigin = "";    // the origin this page framed, the only one the listener hears
let settingsLeftFor = "";   // the board whose face was showing when the orb view was left

// settingsOpen is the face's first request: the hub's answer for this board, then the
// frame's src. A refusal says why on the state line and leaves the frame blank; the
// next press of the tab asks again.
async function settingsOpen() {
  const gen = ++settingsGen;
  const state = $("#mn-settings-state"), veil = $("#mn-settings-veil");
  state.textContent = "";
  veil.textContent = W("hub.page.settings-opening");
  veil.hidden = false;
  let r = null, j = null;
  try {
    r = await hubFetch("/api/orb/settings-frame?mac=" + encodeURIComponent(current.mac));
    j = await r.json().catch(() => null);
  } catch (e) {
    j = { error: String(e.message || e) };
  }
  if (gen !== settingsGen) return;
  if (!r || !r.ok || !j || j.ok !== true || !j.data || !j.data.origin || !j.data.token) {
    state.textContent = W("hub.settings.unreachable",
      { why: said(j) || W("hub.pair.http-status", { status: r ? r.status : 0 }) });
    veil.hidden = true;
    tabLoaded.delete("settings");
    return;
  }
  if (j.data.paired === false) {
    pairBar(true);
    state.textContent = W("hub.settings.pair-first");
    veil.hidden = true;
    return;
  }
  settingsOrigin = j.data.origin;
  const T = window.OrbUI && window.OrbUI.theme;
  const look = T ? T.get() : "light";
  settingsUnfit();                          // the new page says its own height again
  $("#mn-settings-frame").src = settingsOrigin + "/?st=" + encodeURIComponent(j.data.token) +
    "&look=" + (look === "dark" ? "dark" : "light") + "#settings";
}

// settingsClose blanks the frame: the orb's page stops, its calls stop, and an answer
// still on its way to an earlier open is retired. The next showing of the face asks
// the hub again.
function settingsClose() {
  const frame = $("#mn-settings-frame");
  if (frame && frame.getAttribute("src") && frame.getAttribute("src") !== "about:blank") frame.src = "about:blank";
  settingsOrigin = "";
  settingsUnfit();
  settingsGen++;
  tabLoaded.delete("settings");
  const veil = $("#mn-settings-veil");
  if (veil) veil.hidden = true;
}

// settingsViewShown is app.js's show() telling this face whether the orb view is on
// screen. Leaving the view closes the frame; coming back to the same board with the
// face still chosen opens it again.
function settingsViewShown(on) {
  if (!on) {
    if (tabNow === "settings" && tabLoaded.has("settings")) settingsLeftFor = current.mac;
    settingsClose();
    return;
  }
  const back = settingsLeftFor;
  settingsLeftFor = "";
  if (back && back === current.mac && tabNow === "settings") lazyTab("settings", settingsOpen);
}

// The frame's load lifts the veil. A cross-origin document reads as null here (as
// edVeil reasons in app.js), so any load is the answer; the about:blank a close
// leaves behind lifts a veil that is already down.
(function settingsVeil() {
  const frame = $("#mn-settings-frame");
  if (!frame) return;
  frame.addEventListener("load", () => { $("#mn-settings-veil").hidden = true; });
})();

// One scroll bar at every window size (bench 16c and 16d M8, greg asked three times). Round 3 fitted
// the frame to the window's height under the view's header, tabs and card, with a 280 px floor: below
// a window about 625 px tall the floor pushed this page into scrolling around a frame that still
// scrolled itself, two bars. Now the orb's page says how tall it is ("size") and the frame takes
// exactly that height, so the frame never scrolls and this window is the one scroller, at any height
// and width. The page is told which band of the frame is in view ("view"), on every scroll and
// resize, so its sticky tab bar and its question boxes keep to what is seen; a question box about
// to show ("asking") brings the frame's top up to the window's top when the header still takes so
// much of a short window that the band left is too short for the box.
// Until the page has said its height (an orb page from before this, or the first paint) the frame
// fills the window under the view as round 3 did (settingsFit), the floor kept for that page alone.
const SETTINGS_FIT_MIN = 280;
let settingsTall = 0;                 // the page's own height, once it has said it; 0 before
let settingsBand = "";                // the band last told to the page, so a scroll that moves nothing sends nothing
function settingsFit() {
  const frame = $("#mn-settings-frame");
  if (!frame || frame.offsetParent === null) return;      // the face (or the view) is not shown
  if (settingsTall > 0) {
    if (Math.abs(frame.getBoundingClientRect().height - settingsTall) >= 1) frame.style.height = settingsTall + "px";
    settingsView();
    return;
  }
  const doc = document.documentElement;
  const fr = frame.getBoundingClientRect(), b = document.body.getBoundingClientRect();
  const above = fr.top - b.top, below = b.bottom - fr.bottom;
  const h = Math.max(SETTINGS_FIT_MIN, Math.floor(doc.clientHeight - above - below));
  if (Math.abs(h - fr.height) >= 1) frame.style.height = h + "px";
}
// settingsView tells the page the band of its frame that is in the window: from the frame's top
// (0 when the frame's top is in view) and how tall, both in the frame's own pixels.
function settingsView(force) {
  const frame = $("#mn-settings-frame");
  if (!frame || !settingsOrigin || !frame.contentWindow || settingsTall <= 0) return;
  const r = frame.getBoundingClientRect(), win = document.documentElement.clientHeight;
  const top = Math.max(0, Math.round(-r.top));
  const height = Math.max(0, Math.round(Math.min(r.height, win - r.top)) - top);
  const band = top + "/" + height;
  if (band === settingsBand && !force) return;
  settingsBand = band;
  frame.contentWindow.postMessage({ orbSettings: "view", top, height }, settingsOrigin);
}
function settingsUnfit() {
  settingsTall = 0;
  settingsBand = "";
  const frame = $("#mn-settings-frame");
  if (frame) frame.style.height = "";
}
(function settingsFitWatch() {
  let queued = 0;
  const soon = () => { if (!queued) queued = requestAnimationFrame(() => { queued = 0; settingsFit(); }); };
  window.addEventListener("resize", soon);
  window.addEventListener("scroll", soon, { passive: true });
  const frame = $("#mn-settings-frame");
  if (frame) frame.addEventListener("load", soon);
  // the page around the frame changing height (a bar shown, a line wrapping, the face shown)
  if (typeof ResizeObserver === "function") new ResizeObserver(soon).observe(document.body);
})();

// Orb Manager's look reaches the orb's page while it is open: the page has no switch of its own
// inside Orb Manager (owner 2026-11-30), so a flip of the hub's switch is sent to the one window
// this page framed, on the origin it opened.
(function settingsLook() {
  const T = window.OrbUI && window.OrbUI.theme;
  if (!T) return;
  T.on((look) => {
    const frame = $("#mn-settings-frame");
    if (!frame || !settingsOrigin || !frame.contentWindow) return;
    frame.contentWindow.postMessage({ orbSettings: "look", look: look === "dark" ? "dark" : "light" }, settingsOrigin);
  });
})();

// The one message the framed page may send the hub page: its relay said this hub is
// no longer paired. Only the window this page framed, on the origin this page opened,
// is heard, and only that one exact value; nothing else in the message is read.
window.addEventListener("message", (ev) => {
  const frame = $("#mn-settings-frame");
  if (!frame || !settingsOrigin) return;
  if (ev.source !== frame.contentWindow || ev.origin !== settingsOrigin) return;
  // Three exact values, read off the one message: M8's "size" (the page's height, a number and
  // nothing else; the frame takes it at once) and "asking", and the relay's "pair-needed".
  const m = ev.data;
  if (!m) return;
  if (m.orbSettings === "size") {
    const h = Number(m.h);
    if (!Number.isFinite(h) || h <= 0 || h > 200000) return;
    settingsTall = Math.ceil(h);
    frame.style.height = settingsTall + "px";
    settingsView(true);
    return;
  }
  if (m.orbSettings === "asking") {
    // only when the band in view is too short for a box (a short window, the header showing)
    const r = frame.getBoundingClientRect(), win = document.documentElement.clientHeight;
    const seen = Math.min(r.bottom, win) - Math.max(r.top, 0);
    if (settingsTall > 0 && r.top > 0 && seen < Math.min(win, 420)) window.scrollBy(0, r.top);
    settingsView(true);
    return;
  }
  if (m.orbSettings !== "pair-needed") return;
  settingsClose();
  pairKnownFor = "";
  pairBar(true);
  $("#mn-settings-state").textContent = W("hub.settings.pair-first");
});

// ---- pairing: the switch-over bar carries it --------------------------------------
// This hub's standing with this one orb. The bar offers the LAN handshake with its six
// digits and one knob press, and the cable verb when this hub holds the lead. The orb's
// list of callers and its keys are the orb's own page's (the Orb settings face), not
// this hub's. The hub's doors answer raw JSON — no ok/data envelope — so every fetch
// here parses the reply itself and reads the sentence out of a refusal.

let pairPoll = 0;                    // the code watch's timer, if one is running
let pairBarOn = false;               // what the switch-over bar is showing
let pairKnownFor = "";               // ip whose unpaired verdict we last read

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

// pairRecheck is pairAuthSeen's question asked again after a handshake moved: the hub
// reads whether it holds a pairing the orb answers to, and a yes takes the bar down.
async function pairRecheck() {
  try {
    await pairDoor("GET", "/api/orb/paired?ip=" + encodeURIComponent(current.ip));
  } catch (e) {
    return;   // no yes: the bar stays as it is, and the press is still there
  }
  pairKnownFor = current.ip;
  pairBar(false);
}

// pairSay is the bar's message line. A sentence can outlive the ask (paired over the
// cable, the clock going back on a wiped card), so the bar re-reads whether to stand.
function pairSay(text) {
  $("#mn-pairbar-msg").textContent = text;
  pairBar(pairBarOn);
}

// pairStart is the LAN handshake: Pair now on the bar. The press answers as soon as
// the hub has the code, and the bar then watches for the knob: paired lands, none says
// the glass went dark under us.
async function pairStart() {
  const btn = $("#mn-pairbar-go");
  btn.disabled = true;
  pairSay("");
  try {
    const d = await pairDoor("POST", "/api/orb/pair", { ip: current.ip });
    if (d.state === "confirm") pairShowCode(d.code);
    else if (d.state === "paired") await pairLanded();
    pairWatch();
  } catch (e) {
    const say = String(e.message || e);
    pairSay(say);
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
  $("#mn-pairbar-code-what").replaceChildren(...W.rich("hub.pair.check-the-orb-shows-code", { code: bold }));
  $("#mn-pairbar-code").hidden = false;
  $("#mn-pairbar-code-state").textContent = W("hub.pair.waiting-for-the-press");
}

// pairWatch follows a handshake already in flight — a 409 that says one is running
// finds the session here and reads the code.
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
    $("#mn-pairbar-code").hidden = true;
    pairSay(String(e.message || e));
    return;
  }
  if (d.state === "starting") return;
  if (d.state === "confirm") {
    if ($("#mn-pairbar-code").hidden) pairShowCode(d.code);
    return;
  }
  stopPairPoll();
  if (d.state === "paired") await pairLanded();
  else { $("#mn-pairbar-code").hidden = true; pairRecheck(); }   // none: the glass moved on
}

function stopPairPoll() {
  if (pairPoll) { clearInterval(pairPoll); pairPoll = 0; }
}

async function pairLanded() {
  $("#mn-pairbar-code").hidden = true;
  pairSay("");
  pairKnownFor = current.ip;
  pairBar(false);
  await pairRecheck();
  // The Orb settings face asked while this hub was unpaired and framed nothing; now
  // that the orb answers to it, the face opens paired.
  if (tabNow === "settings" && !$("#orb").hidden) {
    settingsClose();
    showTab("settings");
  }
  await pairSeedWiped(current.ip);
}

// i8 bench note (owner, 2026-11-21): "if sd card is wiped, seed it" — the clock and its
// face, nothing else. A phone setup plus Pair never ran the join-time seed, so an orb whose
// card the setup erase just emptied came back with no clock.
//
// Bench v1.9.16c (M4): the orb's sd.wipe "erased" is a boot-scoped word, and it stood on a
// card that already held four themes again; the seed then ran the join's AUTOMATIC arm,
// which ignores `only` and sends the whole starter set with its second faces and a parking
// reboot, while the line said only the clock was going back. So the seed runs only on a card
// that really is empty (cardReallyErased: the orb's word AND no theme AND no app on it), it
// runs the hand install of exactly the clock (which brings the clock's own face when the card
// holds none), and the closing line names what the card holds afterwards. Once per orb per
// page load.
const pairSeeded = new Set();

// cardReallyErased is the seed's gate, pure for the suite: the orb said its card was erased
// on this boot, the card is mounted, and it holds no theme and no app container.
function cardReallyErased(st, sd, apps) {
  if (!st || !st.sd || st.sd.wipe !== "erased") return false;
  if (!sd || !Array.isArray(sd.themes) || sd.themes.length !== 0) return false;
  if (!apps || apps.mounted === false || !Array.isArray(apps.apps) || apps.apps.length !== 0) return false;
  return true;
}

// clockFaceOn names the face the clock wears on the card read after the seed, "" if none.
function clockFaceOn(sd) {
  const themes = (sd && Array.isArray(sd.themes)) ? sd.themes : [];
  const mine = themes.filter((t) => t && t.app === "clock");
  const worn = mine.find((t) => t.chosen || t.active || t.stored) || mine[0];
  return worn ? String(worn.name || "") : "";
}

async function pairSeedWiped(ip) {
  if (!ip || pairSeeded.has(ip)) return;
  const read = async (route) => readDeviceJSON(await hubFetch("/orb/" + encodeURIComponent(ip) + route));
  let st = null, sd = null, apps = null;
  try {
    st = await read("/api/v1/status");
    if (!st || !st.sd || st.sd.wipe !== "erased") return;
    sd = await read("/api/v1/sd");
    apps = await read("/api/v1/apps");
  } catch (e) { return; }   // no answer is no verdict: the owner can still press Install on Clock
  if (!cardReallyErased(st, sd, apps)) return;
  pairSeeded.add(ip);
  pairSay(W("hub.pair.the-sd-card-was-just-erased-putting"));
  let ok = false, why = "";
  try { ok = await streamInstall(ip, "clock", false, null, false, false); why = gLastRefusal; }
  catch (e) { ok = false; why = String(e.message || e); }
  // Bench integration-9b F29: the run's own sentence, not a guess. The closing line says what
  // the card holds now, read back from the orb, rather than what the seed meant to put there.
  let face = "";
  if (ok) { try { face = clockFaceOn(await read("/api/v1/sd")); } catch (e) { face = ""; } }
  pairSay(ok ? (face ? W("hub.pair.the-clock-is-back-wearing-face", { face })
                     : W("hub.pair.the-clock-is-back-with-no-face"))
    : why ? W("hub.pair.the-clock-didn-t-go-back-on-why", { why })
    : W("hub.pair.the-clock-didn-t-go-back-on-press"));
}

async function pairCablePress() {
  pairSay("");
  try {
    const d = await pairDoor("POST", "/api/orb/pair",
      { ip: current.ip, cable: true, port: current.port });
    await pairLanded();
    pairSay(W("hub.pair.paired-over-the-cable-as-name", { name: d.name || W("hub.page.orb-manager") }));
  } catch (e) {
    const say = String(e.message || e);
    pairSay(say);
    pairNoticed(say);
  }
}

// --- the switch-over bar ---------------------------------------------------------
// The one sentence that means the rules changed under this hub's feet: the orb
// went from open to K2-enforcing, or a pair was removed from the orb itself.

// The bar stands while the ask is true, or while its message line still has something
// to say after the ask came down; the "done" shape shows that line alone. The cable
// press is offered to a board on this hub's lead.
function pairBar(on) {
  pairBarOn = !!on;
  const bar = $("#mn-pairbar");
  bar.hidden = !pairBarOn && !$("#mn-pairbar-msg").textContent;
  bar.classList.toggle("done", !pairBarOn);
  $("#mn-pairbar-cable").hidden = !current.port;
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
// surface that renders a refusal calls this — the pair bar's line, the fleet card's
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

$("#mn-pairbar-go").onclick = pairStart;
$("#mn-pairbar-cable").onclick = pairCablePress;

// The library import lives on the Apps card, whose markup is static, so it binds once
// at load rather than per render — a rebind on every render would stack handlers on the one
// file input and install a picked file twice.
wireLibraryImport();
showTab("settings");






