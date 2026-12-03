// Orb Manager front-end. Talks only to same-origin endpoints (/api/*, /orb/*).
// The server is the only thing that reaches an orb; CORS never enters into it.
//
// The page is three views over one truth. Manage is the landing and the whole
// first screen: one card per board the hub has met as an orb, Forget only where
// the hub's own verdict says the board cannot come straight back, and nothing
// at all for a cable with no orb on it — a blank ESP32-S3 is a New Orb
// candidate, not an orb card, and it never reaches this list. Onboard is the
// single decision a blank chip gets: a name, and the firmware this app already
// carries. Orb is one board's manage state: firmware, name, Wi-Fi, time zone.
// A newly flashed board lands there the moment its firmware boots, which is the
// one place the two flash doors converge.
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];

// Orb Manager's words (clock-bench-phase1-design §4.2, P1-11). Every sentence the page shows is a
// keyed entry of web/words.en.js (words:hub@en), looked up through ui@1/words.js, the lookup the
// editors share: W(key, vars) is the text, a key no file holds draws as ‹key›. The page's own
// words are attributes: data-w names the entry an element's text is, data-w-title (and
// -placeholder, -aria-label, -alt) the entry an attribute is; a paragraph of several sentences
// names their keys in order, space-separated. An element with children names
// each one data-w-slot="<name>", and the entry places it as {name}, so a label and its control
// stay one sentence. fillWords runs before anything else reads the page.
const W = OrbStudio.words("hub");
function fillWords(root) {
  for (const el of root.querySelectorAll("[data-w]")) {
    const slots = {};
    for (const c of el.children) if (c.dataset.wSlot) slots[c.dataset.wSlot] = c;
    if (Object.keys(slots).length) el.replaceChildren(...W.rich(el.dataset.w, slots));
    else el.textContent = el.dataset.w.split(" ").map((k) => W(k)).join(" ");
  }
  for (const a of ["title", "placeholder", "aria-label", "alt"]) {
    for (const el of root.querySelectorAll("[data-w-" + a + "]")) el.setAttribute(a, W(el.getAttribute("data-w-" + a)));
  }
}
fillWords(document);

// said is a hub answer's sentence in words (P1-11c): a refusal, or a stream frame's line, with a
// code the words hold is drawn from the words with its vars (a var that is itself {code, vars} is
// drawn the same way), anything else (an orb's own answer, a line with no code) is field's text
// as sent: field is "error" for a refusal, the frame's kind ("log", "done", "note", "label"…)
// for a line.
function said(j, field) {
  if (j && j.code && W.has(j.code)) {
    const v = {};
    for (const [k, x] of Object.entries(j.vars || {})) v[k] = (x && typeof x === "object" && x.code) ? said(x) : x;
    return W(j.code, v);
  }
  return j ? j[field || "error"] : undefined;
}

// refusalWords renders a refusal through the one wording the Pairing face owns: tabs.js's
// pairRefusalText maps the two sentences a pairing refusal is made of, and every surface on this
// side of the page asks it — the fleet tile's refusal, the refused tail, the card's headline, the
// console's error line (v1.9.2 §9, ruling 10). So an orb that changed owner is refused with the
// true sentence everywhere it is visible, never with a composed excuse. Anything that is not a
// pairing refusal passes through untouched. The typeof guard is the idiom this file already uses
// for the pairing face's halves: app.js loads before tabs.js, and a page without that face prints
// the answer as it arrived.
function refusalWords(say) {
  const s = say == null ? "" : String(say);
  if (s === "") return say;                                  // nothing to map: the answer as sent
  const w = typeof pairRefusalText === "function" ? pairRefusalText(s) : s;
  return w === s ? say : w;                                  // not a pairing refusal: as sent
}

// refusalAnswered is the retry ladders' question in the same words: the orb ANSWERED, and what it
// answered was a refusal. A ladder's whole reason to exist is a board that has not answered, so a
// refusal retires it instead of spending another beat of the orb's five httpd sessions on a board
// that already said no (v1.9.2 §9: the second half of the session-line flood).
function refusalAnswered(say) {
  const s = String(say == null ? "" : say);
  return s !== "" && refusalWords(s) !== s;
}

// ORB_TOKEN arrives inlined into index.html by the hub at serve time, one value per
// launch. The hub demands it on every request that changes anything, alongside the
// HttpOnly cookie the browser attaches by itself: the cookie stops a cross-site form
// POST (SameSite=Strict withholds it), and this header is the half a scripted agent
// can supply and a cross-site page cannot forge. A page that never loaded from this
// hub has neither.
let ORB_TOKEN = (window.__ORB_TOKEN__ === "__ORB_TOKEN__" || !window.__ORB_TOKEN__)
  ? "" : String(window.__ORB_TOKEN__);

// A picker's accept list is a hint the dialog's "All files" escapes, so every import
// checks the chosen name too: null when it ends in one of exts, else the sentence to show.
// (No MIME types in those lists: application/octet-stream offers every binary, .exe included.)
function pickedAs(f, exts, what) {
  const n = String((f && f.name) || "").toLowerCase();
  if (exts.some((x) => n.endsWith(x))) return null;
  return W("hub.ui.f-is-not-what-pick-a-exts-file", { f: (f && f.name) || W("hub.ui.that-file"), what: what, exts: exts.join(" or ") });
}

// hubFetch is fetch() with the launch token attached, for every call that can alter
// something — a flash, a provision, a device route. GETs of /api/ports and the like
// use plain fetch, so a read never carries the credential it does not need.
//
// Bench integration-9b note: a tab left open across a hub restart kept sending the old launch's
// token, and every press and proxied read met "missing or wrong X-Orb-Token" until somebody
// reloaded it. The hub's refusal is recognised here, once per request: the page asks its own
// origin for this launch's page (what a reload would do: same origin, so only this page can
// read it), takes the token out of it and sends the request again. A hub that cannot be asked
// puts a line on the page that says to reload, rather than failing every press in silence.
async function hubFetch(url, opts = {}) {
  const send = () => {
    const h = Object.assign({}, opts.headers || {});
    if (ORB_TOKEN) h["X-Orb-Token"] = ORB_TOKEN;
    return fetch(url, Object.assign({}, opts, { headers: h }));
  };
  const r = await send();
  if (r.status !== 403) return r;
  const why = await r.clone().text().catch(() => "");
  if (!hubTokenRefused(why)) return r;
  if (await hubTokenRenew()) return send();
  hubTokenStale();
  return r;
}

// hubTokenRefused: the hub's own sentence for a request that carried no token or another
// launch's (security.go requireControl), and nothing else that says 403.
function hubTokenRefused(text) {
  return /missing or wrong X-Orb-Token/.test(String(text || ""));
}

// hubTokenRenew reads this launch's token out of this launch's page, once for any number of
// refused requests in flight together. True when the page carried a token, now ORB_TOKEN.
let hubTokenAsk = null;
function hubTokenRenew() {
  if (!hubTokenAsk) {
    hubTokenAsk = (async () => {
      try {
        const r = await fetch("/", { cache: "no-store", credentials: "same-origin" });
        if (!r.ok) return false;
        const m = /window\.__ORB_TOKEN__ = "([^"]+)"/.exec(await r.text());
        if (!m || m[1] === "__ORB_TOKEN__" || m[1] === ORB_TOKEN) return false;
        ORB_TOKEN = m[1];
        return true;
      } catch (e) { return false; }
    })().finally(() => { setTimeout(() => { hubTokenAsk = null; }, 2000); });
  }
  return hubTokenAsk;
}

// hubTokenStale: the one line that says what a reload fixes, put on the page once.
function hubTokenStale() {
  if (document.getElementById("hub-stale")) return;
  const d = document.createElement("div");
  d.id = "hub-stale";
  d.className = "row pairbar";
  d.setAttribute("role", "alert");
  d.textContent = W("hub.page.orb-manager-restarted-since-this-page");
  document.body.insertBefore(d, document.body.firstChild);
}

async function getJSON(url) {
  const r = await fetch(url);
  const j = await r.json();
  if (!j.ok) throw new Error(said(j) || (W("hub.ui.get-url-failed", { url: url })));
  return j.data;
}

// readDeviceJSON parses a /orb/<ip>/api/v1/... reply as the orb device API's
// JSON. It never lets a raw JSON.parse failure escape as a cryptic "is not
// valid JSON": a hub proxy error arrives as {"error":...} and is raised with
// that message, and any non-JSON body (a captive portal, an HTML 502 page) is
// reported as its own text instead.
async function readDeviceJSON(r) {
  const text = await r.text();
  let d = null;
  try { d = JSON.parse(text); } catch (e) { d = null; }
  if (d === null || typeof d !== "object") {
    throw new Error((text.trim() || (W("hub.pair.http-status", { status: r.status }))));
  }
  // K2's switch-over sentence, caught once at the one choke every proxied call
  // passes: any orb answer that says pair-first puts the bar up, wherever it
  // came from. The tabs face owns what the bar does; this only lifts it.
  if (!r.ok && typeof d.error === "string" && typeof pairNoticed === "function") pairNoticed(d.error);
  if (!r.ok) {
    const err = new Error(said(d) || (W("hub.pair.http-status", { status: r.status })));
    err.status = r.status;                 // the caller can tell the hub's own lane wait from the orb's no
    err.code = typeof d.code === "string" ? d.code : "";
    throw err;
  }
  return d;
}

// esc keeps a server or device string from closing the markup it is interpolated
// into. Rows built with createElement/textContent do not need it and must not
// reach for innerHTML at all; this is for the panel templates that remain.
function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"]/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
}

// ---- views ---------------------------------------------------------------
// The fleet is the landing. #onboard is reached only through the New Orb button,
// #orb only by opening one of the fleet's cards (or by the New Orb flow
// arriving at its manage state on its own). A pasted hash with no board loaded
// returns to the fleet rather than guessing at which board the visitor meant.
function show(view) {
  if (view && !document.getElementById(view)) return false;
  $$(".view").forEach((v) => (v.hidden = v.id !== view));
  if (view) location.hash = view;
  // The Orb settings face frames a live page on the orb, so it goes blank whenever the orb
  // view is not on screen, and comes back for the same board when the view does (tabs.js).
  if (typeof settingsViewShown === "function") settingsViewShown(view === "orb");
  return true;
}

document.addEventListener("click", (e) => {
  const card = e.target.closest("[data-view]");
  if (card) {
    // Intercept only a control naming a real in-page view: cancelling the
    // navigation of anything else is how a real link gets broken. The header once
    // carried a global Theme Editor link here; D37 retired it, because the editor
    // belongs to an app and opens inside the Themes pane, not beside the fleet.
    if (show(card.dataset.view)) e.preventDefault();
    return;
  }
  if (e.target.closest("[data-back]")) { show("manage"); location.hash = ""; }
});
window.addEventListener("hashchange", route);
function route() {
  const v = location.hash.replace("#", "");
  // #onboard is a dialog over the fleet, not a view: an old bookmark lands on
  // the list with the dialog open, which is where it belongs.
  if (v === "onboard") { show("manage"); openNewOrbDialog(); return; }
  if (v === "orb" && (current.mac || current.ip)) { show("orb"); return; }
  // A board opened by address is still the board this session picked: the serial
  // join door can finish knowing an IP and no MAC, and bouncing that operator
  // back to the fleet list loses the board they just provisioned (owner report,
  // 2026-10-29 PM). The MAC arrives with the first status reply and loadOrb
  // adopts it; an address that goes stale is re-located by the wake retry.
  show("manage");
}

// ---- meta ------------------------------------------------------------------
(async () => {
  try {
    const m = await getJSON("/api/status");
    $("#meta").textContent = W("hub.ui.platform-firmware-firmware", { platform: m.platform, firmware: m.firmware || "none" });
  } catch (e) { $("#meta").textContent = e.message; }
})();

// ---- ports, and the blank gate ---------------------------------------------
// The New Orb button is the only place a cable with no orb on it appears, and it
// opens on two verdicts the hub answers without touching the chip: "espressif"
// says a genuine Espressif device sits behind this tty, and "orbSeen" says the
// hub has evidence this MAC has been an orb — a name, an address, a stamp, an
// announcement, a chip that answered. A port that is Espressif and has no orb
// evidence is a blank candidate, and it is a candidate only here, never on the
// fleet list. The fleet's own filter (isBlankRow) reads the row twin of this
// same verdict, which is the point: the two floors are complements, so a board
// is always visible through exactly one door. Reading row existence instead —
// the inFleet field this gate first used — closed the door on any board ever
// plugged in, because a cable sighting alone writes a row, and a wiped orb then
// appeared nowhere on the page at all.
//
// The third field here, "notOrb", keeps those two verdicts honest about a board
// that has been reflashed out of gorb-os. orbSeen is built from history, and the
// history is keyed on a MAC the reflash cannot change, so left alone it holds a
// board shut in both doors at once. The hub clears it wherever it holds a paid
// verdict that the chip is running something else, and says so with notOrb so the
// label below can name what is actually on the lead.
let blanks = [];   // port entries a New Orb flash may target
let allPorts = []; // the last /api/ports payload, for labels and cached verdicts

function isBlankPort(e) {
  if (!e || typeof e !== "object") return false;
  if (!e.espressif) return false;
  if (e.orbSeen === true) return false;
  if (e.probed && e.isOrb) return false;
  return true;
}

async function refreshPorts() {
  try {
    const { ports } = await getJSON("/api/ports");
    allPorts = Array.isArray(ports) ? ports : [];
  } catch (e) { allPorts = []; }
  blanks = allPorts.filter(isBlankPort);
  const sel = $("#ob-port");
  sel.innerHTML = "";
  for (const entry of blanks) {
    const o = document.createElement("option");
    o.value = entry.port;
    o.textContent = blankLabel(entry);
    sel.appendChild(o);
  }
  renderBlankGate();
  renderIdentity(allPorts);
  fillConsolePorts();
}

// renderBlankGate is the button and the three honest states of the New Orb
// dialog: one blank (a line of text — a dropdown with one option asks
// nothing), several (pick a cable), none ("no orb is plugged in"). Ports
// enumerate themselves on the hub's own poll, so no state offers a refresh
// door and none needs one.
function renderBlankGate() {
  $("#mn-add").hidden = blanks.length === 0;
  $("#ob-blankpick").hidden = blanks.length < 2;
  $("#ob-blankone").hidden = blanks.length !== 1;
  $("#ob-blanknone").hidden = blanks.length !== 0;
  if (blanks.length === 1) {
    $("#ob-blankone").textContent = W("hub.ports.flashing-the-esp32-s3-on-blanklabel", { blanklabel: blankLabel(blanks[0]) });
  }
  gateFlashButton();
}

// gateFlashButton: no blank board, nothing to flash. The name is not asked here: it is the
// wizard's Name step, after the Wi-Fi, asked once (owner report on v1.9.15, 2026-11-30).
function gateFlashButton() {
  $("#ob-go").disabled = blanks.length === 0;
}

// openNewOrbDialog is the whole New Orb flow now: a frame on the page that is
// already showing the fleet, not a second page about the same bench. It is the
// wizard's Connect step: which board, then Flash. Every question after the write is
// the wizard's, each asked once.
function openNewOrbDialog() {
  renderBlankGate();
  $("#ob-blankstate").textContent = "";
  $("#nf-steps").hidden = true;
  newOrbStep("form");
  $("#no-mask").hidden = false;
  if (!$("#ob-go").disabled) $("#ob-go").focus();
}
$("#mn-add").onclick = (e) => { e.preventDefault(); openNewOrbDialog(); };
$("#no-close").onclick = closeNewOrbDialog;
// A dialog's backdrop closes it only when the press both starts AND ends on the backdrop. A
// click whose mousedown was inside the dialog (selecting text in a field, a drag that ends a
// little outside) reaches the backdrop as a click on it too, and closed the setup dialog
// mid-typing (owner, 2026-11-30: the location field). pressStart is where the last press began.
let pressStart = null;
document.addEventListener("pointerdown", (e) => { pressStart = e.target; }, true);
function scrimClick(e, mask) { return e.target === mask && pressStart === mask; }

$("#no-mask").addEventListener("click", (e) => { if (scrimClick(e, $("#no-mask"))) closeNewOrbDialog(); });
function closeNewOrbDialog() {
  // A running flash keeps going even when the dialog closes — the hub owns the
  // wire, not this frame — but Cancel is the door that stops it. Closing while
  // one runs is allowed and says so below the bar.
  $("#no-mask").hidden = true;
  newOrbStep("form");
}

// newOrbStep moves the dialog between its form (choose, name) and its progress
// (watch). The dialog never swaps out for another page mid-flash: this is the
// frame the button opened, still open, with the bar in it.
function newOrbStep(step) {
  $("#nf-form").hidden = step !== "form";
  $("#nf-run").hidden = step !== "run";
  $("#ob-go").hidden = step !== "form";
  $("#no-foot .ghost").textContent = (step === "run" ? W("hub.page.close") : W("hub.page.cancel"));
}

// blankLabel is all the New Orb panel says about a candidate board: the port
// it sits on and the MAC the host reads off the USB descriptor for free — the
// whole of what a blank JTAG board reveals. Whether the chip once was an orb
// changes nothing about the flash, so nothing says so here.
//
// One thing DOES change the flash, and it gets a word: a board the hub has proof
// is running firmware that is not gorb-os. The flash erases it either way, but the
// operator choosing this lead is choosing to overwrite something specific, and a
// picker that called it blank beside a genuinely blank board was describing the
// bench rather than what is on it.
function blankLabel(entry) {
  const who = entry.usbMac ? entry.port + "  ·  " + entry.usbMac : entry.port;
  if (entry.notOrb === true) {
    return W("hub.ports.who-runs-project-not-gorb-os", { who: who, project: entry.project || W("hub.ports.other-firmware") });
  }
  if (entry.lonely === true) return W("hub.ports.who-left-lonely", { who: who });
  return who;
}

// portLabel spells a port out. The MAC is free — the host reads it off the USB
// descriptor without opening the port — so two cables on the bench are tellable
// apart before anyone pays for a probe. The version only appears once one has
// been identified, and is never guessed at.
function portLabel(p, entry) {
  if (typeof entry === "string" || !entry) { return p; }
  if (entry.probed) {
    return entry.isOrb
      ? p + "  ·  " + (entry.mac || entry.usbMac || "orb") + "  ·  " + (entry.version || W("hub.orb.version-unknown"))
      : p + "  ·  " + (entry.reason || W("hub.ports.not-an-orb"));
  }
  // A board that answers its own network door has said the thing a reboot is bought to
  // hear, for one GET and no blank glass. It is not a probe and not a PING: the version
  // is the board's own quote, and the build stamp and ELF digest are facts this door
  // does not carry, so they are not printed as blanks. It sits above the cable branch
  // because a door answer outranks a console echo and must not be labelled "not
  // identified" — and it stays below the probe branch, which knows more.
  if (entry.lanProof && entry.isOrb) {
    return W("hub.ports.p-usbmac-version-answering-on-the", { p: p, usbmac: entry.usbMac || entry.mac || "orb", version: entry.version || W("hub.ports.an-orb") });
  }
  // The free cable answer, filed and never paid for with a reboot. It says the chip is
  // an orb and nothing else, so the label stops there: no version, no verdict, and not
  // the "not identified" a bare descriptor still earns.
  if (entry.cableProof && entry.isOrb) {
    return W("hub.ports.p-usbmac-an-orb-answered-over-the", { p: p, usbmac: entry.usbMac || entry.mac || "orb" });
  }
  if (entry.usbMac) { return W("hub.ports.p-usbmac-not-identified", { p: p, usbmac: entry.usbMac }); }
  if (entry.hint) { return W("hub.ports.p-hint-not-identified", { p: p, hint: entry.hint }); }
  return p;
}

// renderIdentity shows the cached verdict for the cable the manage view is
// looking at. It never probes: the whole point of the cache is that
// identifying an orb costs a reboot, and the hub is the one that decides when to pay
// it. This renders what that reboot already bought.
// idEl is one element of the identity card, its text set as text.
function idEl(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  e.textContent = text;
  return e;
}

function renderIdentity(list) {
  const card = $("#ob-idcard"), state = $("#ob-idstate");
  const chosen = (list || allPorts).find((e) => e && e.port === (current.port || ""));
  if (!chosen || !chosen.probed) { card.hidden = true; return; }
  card.hidden = false;
  const rows = [];
  if (chosen.isOrb) {
    rows.push([idEl("b", "", W("hub.ports.orb-mac", { mac: chosen.mac || W("hub.ports.mac-unknown") }))]);
    const run = [W("hub.ports.running-project-version", { project: chosen.project || "gorb-os", version: chosen.version || "?" })];
    if (chosen.compileTime) run.push(" ", idEl("span", "hint", W("hub.ports.built-when", { when: chosen.compileTime })));
    rows.push(run);
    if (chosen.ip) rows.push(W.rich("hub.ports.on-the-lan-at-ip", { ip: idEl("code", "", chosen.ip) }));
    rows.push([idEl("span", "verdict v-" + (chosen.verdict || "unknown"), verdictText(chosen.verdict))]);
  } else {
    rows.push(W.rich("hub.ports.not-an-orb-reason", { notorb: idEl("b", "", W("hub.ports.not-an-orb-title")), reason: chosen.reason || W("hub.ports.could-not-identify") }));
  }
  card.replaceChildren(...rows.flatMap((r, i) => (i ? [document.createElement("br")] : []).concat(r)));
  // The cost belongs on the card in every state, not only before the first answer: the
  // hub reboots this board on its own schedule, so "identified 20:31" without that
  // context reads like a fact the hub simply knew.
  state.textContent = (chosen.probedAt ? W("hub.ports.identified-when-the-hub-reboots", { when: esc(chosen.probedAt) }) : W("hub.ports.the-hub-reboots-this-board-to-read"));
}

// verdictText words the comparison for someone who did not build either image.
// An unknown verdict is said plainly: guessing "newer" here would push a user to
// replace a working orb on no evidence.
function verdictText(v) {
  switch (v) {
    case "upgrade": return W("hub.ports.the-firmware-ready-to-flash-is-newer");
    case "downgrade": return W("hub.ports.the-firmware-ready-to-flash-is-older");
    case "same": return W("hub.ports.this-orb-already-runs-the-firmware");
    case "same-version": return W("hub.ports.same-version-different-build-loading");
    default: return W("hub.ports.cannot-tell-which-is-newer-one-of");
  }
}

// ---- the firmware this hub carries ------------------------------------------
// One line on every card that could flash: what the bundle is, where it came
// from, and the door to replace it with a file. The New Orb flow and the cable
// Update button both flash what this panel describes, so it belongs to the hub,
// not to either button.
async function refreshBuild() {
  const el = $("#ob-build");
  try {
    const b = await getJSON("/api/build");
    if (!b.present) { el.textContent = W("hub.flash.no-firmware-is-loaded-restart-orb"); return; }
    // Same discipline as the port picker: .length and .map on a value the server
    // could hand back as null or undefined throws, and the catch below then
    // blames the browser for what is a payload-shape bug.
    const imgs = Array.isArray(b.images) ? b.images : [];
    // project and version are bytes out of the image, read from an esp_app_desc_t
    // in a file the operator picked off disk. They are not trusted text: esc them
    // like every other server string, and say so at the source of the value so the
    // next field added here is not added raw.
    const who = b.version ? esc((b.project || "gorb-os") + " " + b.version) : esc(b.source || W("hub.flash.unknown-firmware"));
    const whoText = b.version ? (b.project || "gorb-os") + " " + b.version : b.source || W("hub.flash.unknown-firmware");
    if (!imgs.length) { el.textContent = W("hub.flash.firmware-who-lists-no-images", { who: who }); return; }
    el.innerHTML = "<b>" + esc(W("hub.flash.firmware-who", { who: whoText })) + "</b> - " +
      esc(b.source === "built-in" ? W("hub.flash.built-into-this-app") : W("hub.flash.your-file-source", { source: b.source })) +
      (b.foreign ? ' <span class="tag err">' + esc(W("hub.flash.not-gorb-os")) + "</span>" : "") +
      (b.merged ? ' <span class="tag err">' + esc(W("hub.flash.whole-flash")) + "</span>" : "") +
      '<br><span class="hint">' + esc(W("hub.flash.n-images", { n: imgs.length })) + " - " +
      imgs.map((i) => esc(W("hub.flash.image-offset-name-bytes", { offset: i.offset, name: i.name, bytes: Number(i.bytes) || 0 }))).join(" - ") +
      (b.sha256 ? " - " + esc(W("hub.flash.sha256", { sha: String(b.sha256).slice(0, 16) })) : "") + "</span>" +
      // The signature line, last because it is the one the operator acts on: an orb
      // refuses an unsigned build over Wi-Fi, and a tab that stayed silent about it
      // cost someone an afternoon at the bench (spec BF19). The word is chosen from a
      // closed table of the four states the handler can answer with, and the key id
      // interpolated into it is server text like everything else here: escaped. An
      // answer that is not one of the four - an older hub, a field that has not
      // landed yet - shows no line at all rather than a guess about what it means.
      sigLine(b.signature);
    hubFirmware = b;
    gateFwButtons();
  } catch (e) { el.textContent = e.message; }
}

// hubFirmware is the last /api/build payload, kept so the flash modal can label its
// own first choice without asking again on every open. It is a cache of a server
// answer, never a substitute for one: refreshBuild is what runs after any change to
// what the hub carries.
let hubFirmware = null;

// sigLine renders the firmware's signature state as its own hint line. The table is
// closed on purpose: a state the handler does not answer with is a bug to be caught by
// a test, not a string to fall back to.
function sigLine(sig) {
  const words = {
    "release": "hub.flash.signed-with-the-release-key",
    "other-key": "hub.flash.signed-but-not-with-the",
    "unsigned": "hub.flash.not-signed-an-orb-takes-it",
    "damaged": "hub.flash.its-signature-is-damaged",
  };
  const k = sig && words[sig.state];
  if (!k) return "";
  // A release line names the key; the other three have nothing to name. A release
  // answer with no id to show is not a reason to print the placeholder, so it shows
  // no line: the same rule as an unknown state, read as "I cannot say this truly".
  if (sig.state === "release" && !sig.short) return "";
  const text = sig.state === "release" ? W(k, { key: sig.short }) : W(k);
  return '<br><span class="hint">' + esc(text) + "</span>";
}

// ---- the flash modal ---------------------------------------------------------
// One dialog answers "what should this board be running", and it offers only what
// the connection supports. The split is not a preference. A cable writes the whole
// manifest whatever the board ran before, so every direction is safe and every file
// is eligible; Wi-Fi can only push this hub's app slot into the spare partition. A
// foreign blob appears on the cable branch alone, which is what lets it exist with
// no warning paragraph attached to it.
let ffPicked = null;   // the probed file on the disk branch, cleared on every open

function openFlashModal() {
  const port = current.port, ip = current.ip;
  const sub = [];
  if (port) sub.push(W("hub.orb.on-cable-port", { port: port }));
  if (ip) sub.push(W("hub.orb.at-ip", { ip: ip }));
  $("#ff-sub").textContent = sub.length ? sub.join(" \u00b7 ") : W("hub.flash.not-reachable-from-here");
  $("#ff-none").hidden = !!(port || ip);
  $("#ff-choices").hidden = !(port || ip);
  if (!port && !ip) {
    $("#ff-none-msg").textContent = W("hub.flash.this-orb-is-neither-on-a-cable-of");
  }
  // Disk is a cable-only choice. It could be pushed over Wi-Fi in principle, and
  // there it would mean an unverified blob through a door the orb's rollback guards,
  // for nothing the hub's own bundle does not already supply.
  $("#ff-disk-row").hidden = !port;
  $("#ff-wipe-row").hidden = !port;
  $("#ff-filebox").hidden = true;
  $("#ff-file").textContent = "";
  $("#ff-wipe").checked = false;
  ffPicked = null;
  ffForced = false;
  ffFinished = false;
  // Idle wording on every open, whatever the last upload left behind.
  ffUploadOpen = false;
  ffCancelLabel();
  document.querySelectorAll('input[name="ff-src"]').forEach((r) => { r.checked = r.value === "hub"; });
  $("#ff-hub-label").textContent = W("hub.flash.this-hub-project", { project: hubFirmware && hubFirmware.version
    ? hubFirmware.project + " " + hubFirmware.version : (hubFirmware && hubFirmware.source) || W("hub.page.loading") });
  $("#ff-state").textContent = "";
  ffNote();
  $("#ff-mask").hidden = false;
  ffGate();
  // A same-release rebuild the hub offers (row.rebuild) is one the orb takes only after a
  // knob press (docs/signing.md §5). Say so once, before the press, and send the push with
  // force so the hub does not refuse it first and make the owner press twice (bench v1.9.16c).
  if (!port && ip && current.row && current.row.rebuild && fwUpdateDue()) {
    ffForced = true;
    $("#ff-go").textContent = W("hub.flash.update-over-wi-fi");
    $("#ff-state").textContent = W("hub.flash.rebuild-asks-the-knob",
      { version: hubFirmware.version, release: fwRelease(hubFirmware.version) });
  }
}

function ffSource() {
  const r = document.querySelector('input[name="ff-src"]:checked');
  return r ? r.value : "hub";
}

// ffNote states what the write costs, once, in the tense of the choice actually
// made. It is the only sentence in the dialog, because it is the only fact an
// operator cannot read off the row they just clicked.
function ffNote() {
  const src = ffSource(), el = $("#ff-note");
  if (src === "disk") {
    el.textContent = (ffPicked ? W("hub.flash.written-over-the-cable-this-replaces") : W("hub.flash.pick-a-zip-release-bundle-or-a-whole"));
    return;
  }
  if (current.port) {
    // The channel beats the radio choice: a board on a lead is written by the
    // cable no matter which source is picked, and a cable write runs esptool
    // INSTEAD of the app — the glass cannot report a transfer the firmware is
    // not executing. Say so here, where the operator can still unplug.
    el.textContent = W("hub.flash.written-over-the-cable-bootloader");
    return;
  }
  el.textContent = W("hub.flash.pushed-to-the-spare-slot-over-wi-fi");
}

// ffProbe asks the hub what a file is before anything is adopted, and the answer
// comes back as fields rather than as a sentence to parse. The button then names
// the project, which is the only warning shape that tells an operator something
// they can act on: a label that says brookesia is a decision made with information.
async function ffProbe(file) {
  const form = new FormData();
  form.append("firmware", file, file.name);
  form.append("allow_foreign", "1");
  form.append("probe", "1");
  const res = await hubFetch("/api/firmware", { method: "POST", body: form });
  const j = await res.json().catch(() => ({}));
  if (!res.ok || j.ok === false) {
    return { error: said(j) || (W("hub.pair.http-status", { status: res.status })) };
  }
  const d = j.data || {};
  return { file, name: file.name, project: d.project || "", version: d.version || "",
           foreign: !!d.foreign, merged: !!d.merged };
}

function ffGate() {
  const go = $("#ff-go");
  // A finished update leaves nothing to press but Close: a second press would only meet
  // the hub's "already runs this firmware".
  go.disabled = ffFinished || $("#ff-choices").hidden || (ffSource() === "disk" && !ffPicked);
  // The button names the channel before the press, not after. A board on a
  // lead takes the cable whatever else the dialog says; the label says so.
  // ffForced keeps its own wording ("Flash anyway over Wi-Fi"), set by the
  // downgrade branch of wifiUpdate and untouched by the ffGate that the
  // press's finally block runs afterwards.
  if (!ffForced) go.textContent = (current.port ? W("hub.flash.flash-over-cable") : W("hub.flash.update-over-wi-fi"));
}

// gateFwButtons lights the card's single Flash button. It is reachable whenever the
// board can be flashed at all: a cable, or an address to push to. The amber badge is
// the hub's own verdict from the pushed row, never a version comparison run here, so
// the badge and the flash gate cannot disagree about what "newer" means.
function gateFwButtons() {
  const btn = $("#mn-flashbtn");
  if (!btn) return;
  const reachable = !!(current.port || current.ip);
  btn.disabled = !reachable || !hubFirmware || !hubFirmware.present;
  // Reset reaches the orb over the LAN (K2b: the orb's knob confirms) or over the cable
  // (resetpath.go decides which), so either way in lights it. v1.9.16d bench (OM-a): it was
  // gated on the cable alone, and greyed with no reason while the cable was elsewhere.
  const reset = $("#mn-resetbtn"), resetWhy = $("#mn-resetwhy");
  const canReset = !!(current.port || current.ip);
  if (reset) reset.disabled = !canReset;
  if (resetWhy) resetWhy.hidden = canReset;
  // An update reads the way the Apps and Themes faces read one: amber chip, amber press,
  // a count on the tab. Without one the press is a plain door to the flash dialog.
  const update = fwUpdateDue();
  btn.textContent = (update ? W("hub.flash.update-firmware") : W("hub.page.flash-firmware"));
  btn.classList.toggle("upd", update);
  btn.title = (update ? W("hub.flash.install-this-hub-s-newer-firmware-on") : W("hub.page.flash-this-orb"));
  if (typeof tabBadge === "function") tabBadge("fw", update ? 1 : 0, W("hub.flash.a-firmware-update-is-available"));
  if (typeof wifiPaint === "function") wifiPaint();   // the Wi-Fi routes follow the same facts
  const hub = $("#mn-hubfw");
  if (hub) {
    const mine = fwRelease(hubFirmware && hubFirmware.version);
    const same = !!(hubFirmware && hubFirmware.version && current.fw === hubFirmware.version);
    hub.textContent = (!mine ? "" : (update && current.row && current.row.rebuild
      ? W("hub.flash.rebuild-ready", { version: hubFirmware.version, release: mine })
      : update ? W("hub.flash.mine-is-ready-to-install-from-this", { mine: mine })
      : same ? W("hub.flash.up-to-date-this-hub-carries-the-same")
      : W("hub.flash.this-hub-carries-mine", { mine: mine })));
  }
}

// fwUpdateDue is the hub's verdict on the orb in hand (its fleet row), checked against the
// stamp the orb last answered with: the row follows the orb's announcements, so for a beat
// after an update it still speaks for the image the orb just left.
function fwUpdateDue() {
  if (!current.row || current.row.update !== true) return false;
  // Whole stamps, not releases (bench v1.9.16c): another build of the release the orb
  // runs is an update the hub offers (row.rebuild), and only the identical stamp is not.
  const mine = hubFirmware && hubFirmware.version;
  return !(mine && current.fw && mine === current.fw);
}

// fwRelease is a stamp's release, "v1.2.11" out of "v1.2.11+1cb1341-dirty": the part an
// owner compares. "" when the stamp names none.
function fwRelease(stamp) {
  const m = /v\d+\.\d+\.\d+/.exec(stamp || "");
  return m ? m[0] : "";
}

$("#mn-flashbtn").onclick = openFlashModal;
// ffDismiss leaves the flash dialog. It stops nothing. The hub has no abort door
// for a Wi-Fi push (only the cable's /api/flash/cancel exists), so while bytes are
// in flight this button says Close: a label spelling Cancel would promise a stop
// nobody can perform, and the upload runs to its end either way.
let ffUploadOpen = false;
function ffDismiss() { $("#ff-mask").hidden = true; }
function ffCancelLabel() { $("#ff-cancel").textContent = (ffUploadOpen ? W("hub.page.close") : W("hub.page.cancel")); }
$("#ff-cancel").onclick = ffDismiss;
$("#ff-mask").addEventListener("click", (e) => { if (scrimClick(e, $("#ff-mask"))) ffDismiss(); });
$("#ff-pick").onclick = () => $("#ob-fwfile").click();
document.querySelectorAll('input[name="ff-src"]').forEach((r) => {
  r.onchange = () => {
    $("#ff-filebox").hidden = ffSource() !== "disk";
    ffNote(); ffGate();
  };
});
$("#ob-fwfile").onchange = async (e) => {
  const f = e.target.files && e.target.files[0];
  e.target.value = "";            // let the same file be picked again
  if (!f) return;
  const bad = pickedAs(f, [".zip", ".bin"], W("hub.flash.a-firmware-image"));
  if (bad) { ffPicked = null; $("#ff-file").textContent = ""; $("#ff-state").textContent = bad; ffNote(); ffGate(); return; }
  $("#ff-file").textContent = W("hub.apps.reading-name", { name: f.name });
  const r = await ffProbe(f);
  if (r.error) {
    ffPicked = null;
    $("#ff-file").textContent = "";
    $("#ff-state").textContent = r.error;
    ffNote(); ffGate();
    return;
  }
  ffPicked = r;
  $("#ff-filebox").hidden = false;
  // The row names the project the hub read, which is the one thing an operator
  // needs to spot a wrong file before pressing Flash rather than after.
  $("#ff-file").textContent = (r.foreign ? W("hub.flash.name-project-not-gorb-os", { name: r.name, project: r.project }) : (r.version ? W("hub.flash.name-version", { name: r.name, version: r.version }) : W("hub.flash.name", { name: r.name })));
  $("#ff-state").textContent = "";
  ffNote(); ffGate();
};

// ffGo commits. A disk pick was already parsed and rejected-or-accepted by the hub
// during ffProbe, so the second upload adopts bytes the hub has already read once;
// it is the same file, and the hub is still the thing that decides.
$("#ff-go").onclick = async () => {
  const go = $("#ff-go"), state = $("#ff-state");
  if (go.disabled) return;
  const src = ffSource();
  go.disabled = true;
  try {
    if (src === "disk") {
      state.textContent = W("hub.flash.loading-name", { name: ffPicked.name });
      const form = new FormData();
      form.append("firmware", ffPicked.file, ffPicked.name);
      form.append("allow_foreign", "1");
      const res = await hubFetch("/api/firmware", { method: "POST", body: form });
      const j = await res.json().catch(() => ({}));
      if (!res.ok || j.ok === false) throw new Error(said(j) || (W("hub.pair.http-status", { status: res.status })));
      await refreshBuild();
    } else if (hubFirmware && hubFirmware.source && hubFirmware.source !== "built-in") {
      // Choosing "this hub" while the hub still carries a previous disk pick means
      // the operator asked for the shipped release, not for whatever is loaded.
      await hubFetch("/api/firmware/reset", { method: "POST" });
      await refreshBuild();
    }
    if (current.port) {
      // Bench integration-9b note: with a RESET card up the Wi-Fi Update is refused (F18,
      // "another question is on the orb's glass") while the cable would flash straight
      // through it — the chip's bootloader answers no card. A cable is physical access, so
      // the orb cannot gate it; the hub asks the orb first and says the same sentence. An
      // orb that does not answer (hung, no Wi-Fi) is exactly what the cable is for: go on.
      if (await ffGlassBusy()) {
        throw new Error(W("hub.flash.nothing-was-flashed-and-nothing-changed"));
      }
      // The cable hands off to the progress panel and then the join dialog, so the
      // modal steps out of the way before either appears.
      $("#ff-mask").hidden = true;
      await cableFlash($("#ff-wipe").checked);
    } else {
      // The wireless path keeps the dialog open. A downgrade comes back asking for a
      // second press, and a confirm written into a hidden dialog is the dead end this
      // whole rewrite exists to remove. wifiUpdate closes it on success.
      await wifiUpdate();
    }
  } catch (e) {
    state.textContent = e.message;
  } finally {
    ffGate();
  }
};


// ffGlassBusy: the orb's own word that a question card is on its glass (status `question`,
// i8 F24). False whenever the orb cannot be asked: the cable then decides alone.
async function ffGlassBusy() {
  if (!current.ip) return false;
  try {
    const st = await readDeviceJSON(await hubFetch("/orb/" + encodeURIComponent(current.ip) + "/api/v1/status"));
    return !!(st && st.question === true);
  } catch (e) { return false; }
}

// ---- the streaming core ------------------------------------------------------
// streamPost POSTs payload to url and feeds each newline-delimited JSON event
// to onEvent. Its whole reason for existing is to keep a transport failure from
// surfacing as a bare "TypeError: Failed to fetch": fetch() rejecting (the
// manager was restarted, the page moved mid-request, the port is gone) and a
// non-2xx reply (the hub's http.Error paths answer plain text, not NDJSON) are
// BOTH turned into an {error:...} event the caller already knows how to render.
// Returns true only when the stream opened and drained without a transport
// fault; the caller uses that to decide whether a "done"/result was reached.
async function streamPost(url, payload, onEvent) {
  let r;
  try {
    r = await hubFetch(url, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
  } catch (e) {
    onEvent({ error: W("hub.flash.cannot-reach-the-orb-manager-message", { message: e.message }) });
    return false;
  }
  if (!r.ok || !r.body) {
    let t = await r.text().catch(() => "");
    // A door that refuses before its stream starts answers the hub's JSON refusal: a coded
    // one is drawn in the page's words, anything else is quoted as it came.
    try { const j = JSON.parse(t); if (j && j.code && W.has(j.code)) t = said(j); } catch (e) { /* a plain page */ }
    onEvent({ error: (t.trim() ? W("hub.flash.orb-manager-answered-http-status-t", { status: r.status, t: t.trim() }) : W("hub.flash.orb-manager-answered-http-status", { status: r.status })) });
    return false;
  }
  const reader = r.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let nl;
    while ((nl = buf.indexOf("\n")) >= 0) {
      const line = buf.slice(0, nl).trim(); buf = buf.slice(nl + 1);
      if (!line) continue;
      let ev;
      try { ev = JSON.parse(line); } catch (e) { onEvent({ error: W("hub.flash.malformed-reply-line", { line: line }) }); continue; }
      onEvent(ev);
    }
  }
  return true;
}



// streamFlash drives one POST /api/flash or /api/lonely and renders its NDJSON
// events into the shared flash panel: the bar is the story, the log is the
// detail, and the same Cancel door reaches both. It returns {mac, ok}: mac is
// the eFuse MAC the ROM reported, ok is whether the run reached its "done"
// event — the caller only runs onboarding after a real success, so a refused or
// mid-flash error never dumps the user into a Wi-Fi form for an orb that was
// not actually rewritten.
//
// The bar is ONE bar for the WHOLE flash: the hub weights the plan by bytes and sends
// the running percentage, so a 4 MB app moves the bar and a 12 kB otadata does not, and
// the count of images rides beside it as detail rather than as the story. Two rules keep
// the panel from twitching while it fills, both of them learned the hard way: nothing
// that changes length writes to the element the seconds counter writes to (two writers on
// one line alternated every two seconds), and nothing that grows the log writes to the
// log at all (the panel is anchored to the bottom of the screen, so every appended
// progress line pushed the bar itself upward). The depth behind a percentage lives in the
// bar's title, where wanting it costs a hover and nothing costs the layout.
// streamFlash drives one flash stream into WHATEVER ui is handed it, so the
// New Orb dialog and the manage view's panel share one reader and two frames.
// It returns the outcome rather than navigating anywhere: the caller decides
// what opening a dialog next means, and this function must never yank the page
// out from under a bar someone is watching. The panel the bar lives in must be
// visible BEFORE the call — a progress bar nobody sees is the bug this rewrite
// exists to kill.
async function streamFlash(url, payload, ui) {
  const log = ui.log, bar = ui.bar, opEl = ui.op, cancelBtn = ui.cancel;
  const liveEl = ui.live || opEl;
  log.textContent = ""; bar.style.width = "0%"; bar.title = ""; opEl.textContent = "";
  let mac = null;
  let ok = false;
  let ask = null;      // the hub's question before a same-version cable flash (F11)
  const port = payload.port || "";
  const loneling = url === "/api/lonely";
  ui.doing.textContent = (loneling ? W("hub.flash.freeing-port", { port: port }) : W("hub.flash.flashing-port", { port: port }));
  cancelBtn.hidden = false;
  cancelBtn.disabled = false;
  cancelBtn.onclick = async () => {
    cancelBtn.disabled = true;
    liveEl.textContent = W("hub.flash.cancelling-the-write-on-port-it", { port: port });
    try { await hubFetch("/api/flash/cancel", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ port }) }); }
    catch (e) { /* the stream's own log line says what happened */ }
  };
  const tick = setInterval(() => showLiveOp(port, liveEl), 2000);
  showLiveOp(port, liveEl);
  try {
    await streamPost(url, payload, (ev) => {
      if (ev.log) log.textContent += said(ev, "log") + "\n";
      else if (ev.error) log.textContent += "\n\u2717 " + said(ev) + "\n";
      else if (ev.done) { log.textContent += "\n\u2713 " + said(ev, "done") + "\n"; ok = true; }
      else if (ev.mac) mac = ev.mac;
      else if (ev.confirm) ask = ev;
      else if (ev.progress) {
        const p = JSON.parse(ev.progress);
        const pct = Number.isFinite(p.pct) ? p.pct
          : (p.total ? Math.round((p.written / p.total) * 100) : 0);
        bar.style.width = pct + "%";
        bar.title = W("hub.flash.image-image-of-at-offset-written", { image: p.image + 1, of: p.of, offset: p.offset, written: p.written, total: p.total, pct: pct, bytes: p.bytes });
        opEl.textContent = pct + "% \u00b7 " + (p.image + 1) + "/" + p.of;
      }
      log.scrollTop = log.scrollHeight;
    });
  } finally {
    clearInterval(tick);
    cancelBtn.hidden = true;
  }
  return { mac, ok, ask };
}

// The manage view's own flash frame: a dialog centered on the page mask for as
// long as a board is being written. fpOpen shows it the instant a door there is
// pressed; fpClose hides it once the work is over. Close hides the panel alone:
// the hub owns the wire, and a flash keeps going whether anyone is watching.
function fpUI() {
  return { log: $("#ob-log"), bar: $("#ob-bar > div"), doing: $("#ob-doing"),
           op: $("#ob-op"), live: $("#ob-liveop"), cancel: $("#ob-cancel"),
           steps: $("#ob-steps") };
}
// fpOpen shows the panel itself as well as its mask. The join dialog hides the panel on
// its way out (Open orb, Close), and an open that showed only the mask then greyed the
// page with nothing on it until a reload (owner, 2026-11-06: adding flights).
function fpOpen() {
  $("#ob-flashmask").hidden = false;
  $("#ob-flashpanel").hidden = false;
  $("#ob-steps").hidden = true;
  $("#ob-steps").textContent = "";
  $("#ob-bar").classList.remove("sweep");
  // The wizard's list rides with the panel only while a setup owns this window: the panel opens
  // for a theme and an update alike, and a row marking "Install" on those is a lie about a job
  // that has no steps (owner 2026-11-30: one step list, both windows).
  $("#ob-setupsteps").hidden = !setupPanel;
  if (setupPanel) renderSetupSteps($("#ob-setupsteps"), setupPanel);
}
function fpClose() { if (!fpBusy) $("#ob-flashmask").hidden = true; }
// fpHide puts the panel AND its mask away for the join dialog's exits (Open orb, Done): hiding the
// panel alone left the empty mask greying the page and eating every click (owner 2026-11-30, after
// Done on a finished setup), the twin of the 11-06 open that showed only the mask.
function fpHide() { $("#ob-flashpanel").hidden = true; $("#ob-flashmask").hidden = true; }
$("#fp-close").onclick = fpClose;
// fpBusy holds the panel open while an install or a push runs: the run is not over until
// the orb is back, and a panel closed halfway leaves the owner a page that says nothing
// about a board mid-reboot (owner, 2026-11-06). Close and the window both wait for it.
let fpBusy = false;
function fpLock(on) {
  fpBusy = on;
  const b = $("#fp-close");
  b.disabled = on;
  b.title = (on ? W("hub.flash.the-orb-is-still-working-this-closes") : W("hub.page.hide-this-panel-a-running-flash"));
}
window.addEventListener("beforeunload", (e) => {
  if (!fpBusy) return;
  e.preventDefault();
  e.returnValue = "";
});

// showLiveOp reports what the hub says is running on this port, so the panel
// states the truth about the cable rather than the client's guess about its own
// request — and a flash started in a second tab or by orbflash on the bench
// shows up too.
async function showLiveOp(port, el) {
  try {
    const { ops } = await getJSON("/api/ops");
    const mine = (ops || []).filter((o) => !port || o.port === port || o.asked === port);
    el.textContent = mine.length
      ? mine.map((o) => W("hub.flash.kind-running-on-port-seconds-s", { kind: o.kind, port: o.port, seconds: o.seconds })).join("; ")
      : "";
  } catch (e) { /* the flash bar is the primary voice here */ }
}



// ---- the orb under management ----------------------------------------------
// One board at a time lives in view: its row from the pushed card, the cable it
// is on if any, the address the hub dials if it has one. Everything the manage
// view writes is keyed on the MAC — the address is a lease, and a name write
// that trusted one would rename whoever holds it tomorrow.
let current = { mac: "", ip: "", port: "", name: "", row: null, fw: "", auth: false };

// paintOrbHead draws the card's headline: the name the board answers to, and only
// while nothing has said it, the most specific address on hand. It exists as a
// function because the name arrives late — a board opened straight from a flash
// has no row to read a name off, so the first paint is an address and the truth
// walks in with the status reply. Every door that learns the name paints through
// here (openOrbByIP, loadOrb, the Orb face's Save), which is what keeps the
// headline from going stale on a mac while the name field below it already
// reads "Kitchen" (bench 2026-10-27, the flash-to-manage path's one rough edge).
function paintOrbHead() {
  const el = $("#mn-orbname");
  const inst = (current.row && current.row.instance) || "";
  if (el) el.textContent = current.name || inst || current.mac || current.ip || "orb";
}

// isBlankRow is the fleet's doorkeeper, and it is the exact complement of the
// New Orb gate: the hub's own `orb` verdict decides, so a board the hub cannot
// yet call an orb is never a card here and is always a flash candidate over on
// the cable side. Reading the verdict rather than re-deriving it from fields is
// what keeps the two doors from disagreeing the way name/ip/fw/state-versus-
// inFleet once did — that pair left a wiped board on a lead invisible in both
// directions, which is how "plug in two orbs, see one" happened on this bench.
function isBlankRow(o) {
  if (!o || typeof o !== "object") return true;
  return o.orb !== true;
}

// openOrbByIP is the one door into the manage view. The ip may be empty — a
// board on a cable with no address is still openable, and its card is exactly
// where the cable-only truth earns its buttons.
// paintOrbIdent is the line under the orb's name: its MAC, address and cable. A failed
// read replaces it with "no orb answering ..."; the next good answer from the orb puts it
// back (bench v1.9.16e: the line from a look during a reboot stayed an hour over working tabs).
function paintOrbIdent() {
  $("#mn-orbident").textContent = [current.mac && (W("hub.orb.mac-mac", { mac: current.mac })), current.ip && (W("hub.orb.at-ip", { ip: current.ip })),
    current.port && (W("hub.orb.on-cable-port", { port: current.port }))].filter(Boolean).join("  \u00b7  ");
}

function openOrbByIP(ip, mac, row) {
  current = {
    mac: mac || "", ip: ip || "", name: (row && row.name) || "", row: row || null,
    port: (row && Array.isArray(row.ports) && row.ports[0]) || "",
    fw: (row && row.fw) || "",
    answered: false,                        // the Wi-Fi panel says "checking" until loadOrb has
  };
  orbIP = current.ip;                       // the scan/join doors dial this, one source
  paintOrbHead();                           // an address until the board says its name
  paintOrbIdent();
  $('#ob-identify').hidden = !current.port;
  gateFwButtons();
  $("#mn-curfw").textContent = W("hub.page.loading");
  $("#mn-fwtech").textContent = "";
  $("#mn-verdict").textContent = "";
  $("#ob-idcard").hidden = true;
  renderIdentity(allPorts);
  show("orb");
  // Dormancy: opening a board resets the faces (nothing carries over from the
  // last orb) and loads none of them beyond the status read loadOrb makes.
  orbTabsReset();
  loadOrb();
}

// loadOrb asks the board who it is. The reply is the manage view's headline and
// the input to the version gate; a board that answers nothing is said so on the
// firmware card, and the cable doors stay lit, because a cable answers to
// nothing on a DHCP lease.
//
// A board that does not answer on the first try is often a board mid-reboot, and
// the hub itself is the likeliest author of that reboot: the launch cable probe
// resets every attributable lead, and the reset that costs a dial its lease for a
// beat is the same event that made this card open saying "no orb answering" while
// the card behind it was simply booting. So a miss is not the end of the read:
// it re-dials on the boot's clock — a bounded run of slow retries, retired the
// moment the card opens another orb, this one answers, or the retries run out.
// The mDNS stream is the fast path (paintFound re-dials on the frame that says
// the board is back); this is the path for every board the stream does not know.
let orbWakeTmr = 0;
let orbWakeTok = "";
let orbWakeN = 0;
let orbWaking = false;                // the next loadOrb is a wake retry, not a fresh read
const ORB_WAKE_MAX = 30;

function stopOrbWake() {
  if (orbWakeTmr) { clearTimeout(orbWakeTmr); orbWakeTmr = 0; }
}

async function loadOrb(returned) {
  stopOrbWake();                      // one wake-wait at a time, whatever started it
  // wasBack is the page's one true word for "this answer is the board coming
  // back": the read is a wake retry, or the caller says it is re-reading a
  // board it had just written off (an update's boot wait, an mDNS return).
  // It decides below whether the dormant faces re-arm.
  const wasBack = orbWaking || returned === true;
  if (!current.ip) {
    $("#mn-curfw").textContent = W("hub.orb.not-on-the-lan-the-doors-that-work");
    current.answered = true;
    gateFwButtons();
    return;
  }
  const tok = current.mac || current.ip;
  if (!orbWaking) { orbWakeTok = tok; orbWakeN = 0; }   // a fresh read starts a new wait
  orbWaking = false;
  if (tok !== orbWakeTok) { orbWakeTok = tok; orbWakeN = 0; }
  try {
    await hubFetch("/api/orb/allow", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ip: current.ip }) });
  } catch (e) { /* the status read below reports the real failure */ }
  try {
    const st = await readDeviceJSON(await hubFetch("/orb/" + encodeURIComponent(current.ip) + "/api/v1/status"));
    current.name = st.name || current.name;
    // A join door that carried no MAC learns it here, off the board's own answer:
    // the mac is what the re-location calls consult after the next reboot moves
    // the lease, and a page that never adopted it is a page that cannot follow
    // its own board.
    if (!current.mac && st.mac) {
      current.mac = String(st.mac).replace(/[^0-9a-fA-F]/g, "").toLowerCase();
      orbWakeTok = current.mac || current.ip;
    }
    paintOrbHead();   // the name the board just gave is the headline's, too
    paintOrbIdent();  // and a "no orb answering" line from an earlier miss is over
    // The release is the owner's fact; the build tail, the link state and the signal
    // are the bench's, and live under Technical details.
    current.fw = st.fw || "";
    $("#mn-curfw").textContent = W("hub.orb.this-orb-runs-fwrelease", { fwrelease: fwRelease(st.fw) || W("hub.orb.an-unknown-version") });
    $("#mn-fwtech").textContent = (st.rssi ? W("hub.orb.running-fw-state-state-rssi-rssi", { fw: st.fw || W("hub.orb.version-unknown"), state: st.state || "?", rssi: st.rssi }) : W("hub.orb.running-fw-state-state", { fw: st.fw || W("hub.orb.version-unknown"), state: st.state || "?" }));
    // No tz paint here: the zone display is the Orb face's picker's own read
    // (its /api/v1/config fetch carries the truth), and the join form sends
    // no zone, so a status tick has nothing on this page it needs to draw.
    // K2 (ruling 55): the auth line is the board's own word on whether it now
    // demands a paired caller. The switch-over bar and the reset dialog's LAN
    // arm both read it off `current`, and the tab's gate decides the bar.
    current.auth = st.auth === 1;
    current.answered = true;
    gateFwButtons();
    // The themes are the Apps face's clock sub-tab now: no face prefetches them.
    // What a fresh status does instead is hand the stamp to the tab gate and let
    // the router re-assert the shape (a board that lost its address loses wifi).
    orbTabsStatus(st);
    // Across a reboot, every face already loaded is a report about a board
    // that no longer exists, and every face that failed its fetch while the
    // dial was dark is owed a retry. tabRearm (tabs.js) clears the ledger and
    // re-fires the face on screen; the rest load fresh on the next press.
    if (wasBack) tabRearm();
    startPolling(current.ip);
  } catch (e) {
    // "orb busy" is the hub's own bus saying a transfer holds this orb's lane for a
    // second or two: the board answered minutes ago at worst, so it is a wait, not
    // a silence. Re-read shortly without calling it gone and without spending the
    // wake-wait budget a real reboot is owed (bench, 2026-10-31: a hub start's
    // read-ahead made the very first status read say "no orb answering").
    if (String((e && e.message) || e).indexOf("orb busy") >= 0) {
      $("#mn-curfw").textContent = W("hub.orb.the-orb-is-finishing-a-transfer");
      orbWakeTmr = setTimeout(() => {
        orbWakeTmr = 0;
        if ((current.mac || current.ip) === tok) loadOrb(returned);
      }, 1500);
      return;
    }
    // v1.9.2 §9 (ruling 10): a refusal is an answer, and the pairRefusalText sentences are the
    // orb's own words for "this hub is not paired with you any more". The card says exactly that,
    // and the wake wait retires with it: the thirty beats below are what a board that has already
    // refused this hub used to collect, one of its five httpd sessions at a time. Opening the
    // card again, or reloading the page, is what re-arms a read.
    if (refusalAnswered((e && e.message) || e)) {
      stopOrbWake();
      const refused = refusalWords((e && e.message) || e);
      $("#mn-curfw").textContent = refused;
      $("#mn-orbident").textContent = refused;
      current.answered = true;
      gateFwButtons();
      return;
    }
    $("#mn-curfw").textContent = W("hub.orb.no-orb-answering-at-ip-message-it", { ip: current.ip, message: e.message });
    // The Firmware face owns the detailed line, but it is a tab now: the ident
    // row, always visible under the name, carries the failure too, so an open
    // but silent board says so on the face the operator is looking at.
    $("#mn-orbident").textContent = W("hub.orb.no-orb-answering-at-ip-message", { ip: current.ip, message: e.message });
    current.answered = true;
    gateFwButtons();
    orbWakeTmr = setTimeout(async () => {
      orbWakeTmr = 0;
      if ((current.mac || current.ip) !== orbWakeTok) return;   // a different card is open now
      // The silence that armed this retry is the same silence that can carry a new
      // lease: the fleet answers where the chip lives NOW, so the re-read follows
      // the board instead of timing out thirty times against the address the boot
      // left behind (owner report, 2026-10-29 PM).
      try {
        const q = current.mac ? "mac=" + encodeURIComponent(current.mac)
                              : "ip=" + encodeURIComponent(current.ip);
        const f = await (await hubFetch("/api/orb/where?" + q)).json();
        if (f && f.ok && f.data) {
          if (f.data.mac && !current.mac) current.mac = f.data.mac;
          if (f.data.ip && f.data.ip !== current.ip) {
            current.ip = f.data.ip;
            orbIP = f.data.ip;
            paintOrbHead();
            $("#mn-orbident").textContent = W("hub.orb.mac-mac-at-ip", { mac: current.mac, ip: current.ip });
            orbWakeTok = current.mac || current.ip;   // the handle moved; the wait is still this board's
          }
        }
      } catch (e) { /* the re-read below reports the real failure */ }
      if (++orbWakeN > ORB_WAKE_MAX) {
        $("#mn-curfw").textContent = W("hub.orb.no-orb-answering-at-ip-press-re-read", { ip: current.ip });
        return;
      }
      orbWaking = true;               // keep the count this wait has already spent
      loadOrb();
    }, 5000);
  }
}


// cableFlash is the one cable write, for the hub's own firmware and for a file from
// disk alike. The ROM conversation does not care which bytes it is carrying, and the
// UI should not either: both converge on the join dialog a fresh flash converges on,
// so every successful flash ends the same way. It writes the whole manifest, so the
// cable may put any version on a board (ruling 53) — but a board that already runs
// this firmware, or a newer one, is asked about first (F11): the hub refuses that
// flash until the request carries confirm, and its stream says what to ask. No
// flashes nothing; yes sends the same flash again with confirm.
async function cableFlash(wipe) {
  const port = current.port;
  // A door with no cable behind it is the wizard's first step, not a silent return: say what to
  // plug in, and leave the flash door here for when a cable does answer.
  if (!port) { showConnectStep(); return; }
  // A write that keeps the settings is not a setup: the orb keeps its Wi-Fi, name, pairing,
  // apps and themes, so it gets no wizard list and no question. A wipe is a setup from its
  // Install step on, and its Name step offers the name this card knew (owner 2026-11-30).
  const was = wipe ? (current.name || "") : "";
  if (wipe) setupGo("install");
  fpOpen();
  let { mac, ok, ask } = await streamFlash("/api/flash",
    { port, mode: "full", wipe: !!wipe }, fpUI());
  if (ask) {
    fpClose();                          // the question stands alone, not under the panel
    const yes = await askConfirm({ title: W("hub.orb.flash-this-orb-again"), body: said(ask, "confirm"),
      yes: W("hub.orb.flash-over-the-cable"), no: W("hub.page.cancel") });
    if (!yes) return;                   // nothing was written: the hub refused before the cable
    fpOpen();
    ({ mac, ok } = await streamFlash("/api/flash",
      { port, mode: "full", wipe: !!wipe, confirm: true }, fpUI()));
  }
  if (ok) {
    // The card's headline names the channel this stamp arrived on, until the
    // board's own next answer overwrites it with the truth of the boot.
    $("#mn-curfw").textContent = W("hub.orb.flashed-over-the-cable-on-port", { port: port });
    await refreshPorts();
    if (!current.mac && mac) current.mac = mac;
    // A reflash that kept its settings usually lands back on the network it was
    // already on, and that is the ending worth reporting. The join form exists to
    // give a board a network; asking for one again after an update that lost
    // nothing made a finished update read as one that had not finished.
    if (!wipe && await flashJoinedAgain(port, mac)) return;
    openJoinDialog(port, mac || current.mac, "", { keep: !wipe, name: was });
  } else {
    // A write that stopped before its end is not a setup in progress, and the panel that says
    // so is nobody's wizard until the next one opens it.
    setupPanel = "";
    $("#ob-setupsteps").hidden = true;
  }
}

// flashJoinedAgain asks the one question an updated board answers: is it back on
// the LAN. It runs /api/watch with skip_ap, so the hub dials the address it
// learned over the USB console during the flash instead of waiting on a
// provisioning AP, and it takes the firmware's own word: a status call answering
// state "connected". On that answer the update is over, the panel says so in its
// headline, and no form opens. Every other outcome (no address yet, the AP open
// instead, a refused passphrase, a budget that ran out) returns false, and the
// caller opens the join form, which re-runs this same watch and shows the
// operator what it found. A settings-wipe flash never asks: it took the
// credentials, so the form is its next step by definition.
async function flashJoinedAgain(port, mac) {
  const doing = $("#ob-doing");
  doing.textContent = W("hub.orb.waiting-for-the-orb-to-restart");
  let joined = null;
  await streamPost("/api/watch", { port, mac: mac || "", skip_ap: true, ip: "" }, (ev) => {
    if (ev.log) doing.textContent = said(ev, "log");
    const r = ev.result;
    if (r && r.mode === "lan" && r.status && r.status.state === "connected") joined = r;
  });
  if (!joined) return false;
  doing.textContent = W("hub.orb.back-on-wi-fi-at-ip", { ip: joined.ip });
  $("#mn-curfw").textContent = W("hub.orb.flashed-over-the-cable-back-on-wi-fi", { ip: joined.ip });
  pullFound();
  fpClose();
  return true;
}

// wifiUpdate is the OTA door, and the one place a version verdict is acted on. A push
// that is not provably newer is offered rather than refused: CONFIG_BOOTLOADER_APP_
// ROLLBACK_ENABLE=y means the bootloader reverts an image that never marks itself valid,
// so the hardware holds the safety a page cannot infer from a stamp. The confirm exists
// so stepping backwards is a deliberate press rather than a second click on an upgrade —
// and since K1 it is not the last press: the orb paints its own card and waits for the
// knob, which is what the button and the state line now say. An identical build has no
// press at all, offered or otherwise: the hub refuses it with or without force, because a
// rebuild of what a board runs reboots it to change nothing.
// ffForced is set only by a refusal the hub marked overridable, and cleared every
// time the modal opens, so a press that forces a downgrade can never leak into the
// next board opened in the same page.
let ffForced = false;
let ffFinished = false;   // the dialog's update went through to the new version

// The Wi-Fi update shows an animated back-and-forth bar and no figure (greg, bench v1.9.16e,
// M2: "the orb itself shows it and that is good enough"). The bytes cross hub-to-orb and the
// board is silent through the upload (h_ota holds the one httpd task), so the page cannot
// know a percentage and does not pretend to. What the hub CAN tell, in the progress lines
// of the update POST (adopt.go streamOrbUpdate), is the phase: an upload that waits for a
// knob press says so, and the line under the bar says it then.
let ffAsked = false;      // the hub said this push waits for a press of the orb's knob
function ffWatchStart() {
  const barBox = $("#ff-bar");
  ffAsked = false;
  if (barBox) { barBox.classList.add("sweep"); barBox.hidden = false; }
}

// ffShowProgress paints one phase frame: the line under the bar. The figures in it are not read.
function ffShowProgress(p) {
  if (!p || !p.phase || p.phase === "idle") return;
  if (p.phase === "confirm on the orb") ffAsked = true;
  const line = p.phase === "uploading"
    ? W(ffAsked ? "hub.orb.waiting-for-the-knob-press-it-on-the" : "hub.orb.sending-the-update-to-the-orb")
    : p.phase === "confirm on the orb" ? W("hub.orb.waiting-for-the-knob-press-it-on-the")
    : p.phase === "staged" ? W("hub.orb.staged-in-the-spare-slot-asking-the")
    : p.phase === "confirming" ? W("hub.orb.the-reboot-answer-died-on-the-wire")
    : p.phase === "staged, no reboot ack" ? W("hub.orb.staged-but-the-orb-never-answered")
    : p.phase === "rebooting" ? W("hub.orb.rebooting-into-the-new-image-it")
    : p.phase === "failed" ? W("hub.orb.the-orb-refused-the-upload")
    : p.phase || "";
  if (line) $("#ff-state").textContent = line;
}

// ffReadUpdate reads the update POST's answer, streamed or plain, as {status, j}: the
// progress lines paint as they land, and the last line carries the reply a plain POST
// would have given. A stream that ends with no last line is the hub gone mid-update.
async function ffReadUpdate(r) {
  const ct = (r.headers && r.headers.get("Content-Type")) || "";
  if (ct.indexOf("application/x-ndjson") < 0 || !r.body) {
    return { status: r.status, j: await r.json().catch(() => ({})) };
  }
  const rd = r.body.getReader(), dec = new TextDecoder();
  let buf = "", fin = null;
  for (;;) {
    const got = await rd.read();
    if (got.done) break;
    buf += dec.decode(got.value, { stream: true });
    let nl;
    while ((nl = buf.indexOf("\n")) >= 0) {
      const raw = buf.slice(0, nl).trim();
      buf = buf.slice(nl + 1);
      if (!raw) continue;
      let ev;
      try { ev = JSON.parse(raw); } catch (e) { continue; }
      if (ev.progress) ffShowProgress(ev.progress);
      else if (typeof ev.status === "number") fin = ev;
    }
  }
  if (!fin) return { status: 0, j: {} };
  return { status: fin.status, j: fin.final || {} };
}

async function wifiUpdate() {
  if (!current.ip) return;
  const state = $("#ff-state"), go = $("#ff-go");
  let finished = false;
  state.textContent = W("hub.orb.sending-the-update-to-the-orb");
  ffUploadOpen = true; ffCancelLabel();
  ffWatchStart();
  try {
    const r = await hubFetch("/api/orb/update", {
      method: "POST", headers: { "Content-Type": "application/json", Accept: "application/x-ndjson" },
      body: JSON.stringify({ ip: current.ip, force: ffForced }),
    });
    const { status, j } = await ffReadUpdate(r);
    if (!(status >= 200 && status < 300) || j.ok === false) {
      // A refusal the hub marks overridable is not an error to display, it is a second
      // click waiting to happen — and, since K1, a click that only opens the orb's own
      // card. The hub named the verdict, so the button changes and says what the extra
      // press costs and where the hand has to go next; the rollback flag in the
      // bootloader is what makes the press recoverable rather than hopeful.
      if (j.overridable && !ffForced) {
        ffForced = true;
        // The hub's sentence names the knob once; the button only says what it does
        // (bench v1.9.16c: the knob was said three times and the button wrapped).
        go.textContent = W("hub.orb.push-it-anyway");
        go.disabled = false;
        $("#ff-bar").hidden = true;
        state.textContent = said(j);
        return;
      }
      // Everything else, the identical version included, is the hub's last word: no
      // second press exists for it, so the button stays where it was and the sentence
      // the hub wrote is what the operator reads.
      throw new Error(said(j) || (W("hub.pair.http-status", { status: status })));
    }
    const d = j.data || {};
    $("#mn-curfw").textContent = W("hub.orb.staged-and-rebooting-over-wi-fi-from", { from: d.from, to: d.to });
    $("#mn-verdict").textContent = "";
    pullFound();
    // The dialog stays open through the restart (bench v1.9.16c: the owner saw no
    // progress anywhere). The bar keeps sweeping, the line says the orb is restarting, and
    // then it names the version the orb answers with.
    go.disabled = true;
    await ffAwaitBoot(current.ip, d.to || "");
    $("#ff-bar").hidden = true;
    finished = true;
    ffFinished = true;
  } catch (e) {
    state.textContent = e.message;
    go.disabled = false;
    $("#ff-bar").hidden = true;
  } finally {
    // Out of flight and back to idle wording: the dialog is a form again, and
    // its ghost button means leave, which is what Cancel says.
    ffUploadOpen = false; ffCancelLabel();
    if (finished) $("#ff-cancel").textContent = W("hub.page.close");   // nothing is left to cancel
  }
}

// ffAwaitBoot is the update's last two lines: "restarting", then the version the orb
// itself answers with once it is back. It asks the orb's status every two seconds for
// up to two minutes (a cold boot with an SD card takes 20 to 40 s), and the card's
// headline is re-read at the end, so the faces re-arm with the new image. A boot that
// came back on another stamp (the bootloader rolled back) is said as that, not as done.
const ffBootEvery = 2000, ffBootMax = 120000;
async function ffAwaitBoot(ip, to) {
  const state = $("#ff-state");
  state.textContent = W("hub.orb.restarting-into-to", { to: to });
  const stop = Date.now() + ffBootMax;
  let fw = "";
  await new Promise((r) => setTimeout(r, ffBootEvery * 2));    // the reboot itself
  while (Date.now() < stop && $("#ff-mask") && !$("#ff-mask").hidden) {
    try {
      const st = await readDeviceJSON(await hubFetch("/orb/" + encodeURIComponent(ip) + "/api/v1/status"));
      // An answer on the old stamp can still be the orb before its restart, so only the
      // new stamp ends the wait early; any other stamp is the verdict at the deadline.
      fw = (st && st.fw) || fw;
      if (fw && (!to || fw === to)) break;
    } catch (e) { /* still restarting: no answer is the expected answer */ }
    await new Promise((r) => setTimeout(r, ffBootEvery));
  }
  state.textContent = !fw ? W("hub.orb.restarted-not-answering-yet", { to: to })
    : (!to || fw === to) ? W("hub.orb.now-runs-to", { to: fw })
    : W("hub.orb.came-back-on-fw-not-to", { fw: fw, to: to });
  loadOrb(true); pullFound();
}



// The rotation moves the dial between apps on its own clock, and each move takes and gives
// back memory while the run is sending the orb its largest files. The run turns it off
// first and puts it back as it was at the end, whatever the end. A board older than the
// carousel (v1.2.20) has nothing to pause.
async function updAllRotation(ip, form) {
  try {
    const r = await hubFetch("/orb/" + encodeURIComponent(ip) + "/api/v1/carousel", form ? {
      method: "POST", headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: Object.entries(form).map(([k, v]) => k + "=" + v).join("&"),
    } : undefined);
    const d = await readDeviceJSON(r);
    return d && !d.error ? d : null;
  } catch (e) { return null; }
}




// ---- New Orb: the one flash a blank board gets -------------------------------
// A fresh flash is the one flash with nothing to preserve: full manifest, NVS
// cleared, exactly as a board leaves the factory. It carries no name: the board
// boots as orb-XXXXXX and the wizard's Name step names it over the LAN, once. The
// dialog stays open with its bar live through the whole write; when done lands, the
// dialog closes and the join dialog opens. The converged path for every flash door runs through
// openJoinDialog, and nothing else navigates.
$("#ob-go").onclick = async () => {
  const port = blanks.length === 1 ? blanks[0].port : $("#ob-port").value;
  if (!port || !blanks.some((b) => b.port === port)) {
    $("#ob-blankstate").textContent = W("hub.flash.that-cable-no-longer-reads-as-a");
    return;
  }
  newOrbStep("run");
  $("#ob-blankstate").textContent = "";
  const go = $("#ob-go"), close = $("#no-close");
  go.disabled = true; close.disabled = true;
  $("#no-foot").hidden = true;      // the flash has its own Cancel; a dead Close beside it read as stray
  let mac = null, ok = false;
  const ui = { log: $("#nf-log"), bar: $("#nf-bar > div"), doing: $("#nf-doing"),
               op: $("#nf-op"), live: $("#nf-liveop"), cancel: $("#nf-cancel") };
  // The journey starts here, so the count the owner reads during the flash is the one the
  // join dialog carries on; the flash's own bar stays the flash's.
  const nfSteps = stepList({ list: $("#nf-steps") });
  nfSteps.set(JOURNEY);
  nfSteps.enter("flash");
  try {
    const r = await streamFlash("/api/flash", { port, mode: "full", wipe: true, fresh: true }, ui);
    mac = r.mac; ok = r.ok;
    if (ok) {
      await refreshPorts();
      pullFound();
      $("#no-mask").hidden = true;
      newOrbStep("form");
      // The third argument is the /api/watch skip_ap flag, NOT the orb's name. A
      // name here is truthy, and a truthy skip_ap drops Phase A — the only phase
      // that returns the boot verdict and the boot scan — so a freshly flashed
      // board answered with mode no_ip and an empty picker: "the scan produced
      // nothing, it came up with nothing" (bench, 2026-10-15). A fresh flash is
      // precisely the case that MUST run Phase A: its NVS is empty, so the
      // provisioning AP and its scan are the whole story.
      openJoinDialog(port, mac, "");
    } else {
      $("#ob-blankstate").textContent = W("hub.flash.the-flash-stopped-before-its-end-the");
      nfSteps.finish(false);
    }
  } finally {
    clearInterval(nfSteps.tick);
    go.disabled = false; close.disabled = false;
    $("#no-foot").hidden = false;
    gateFlashButton();
  }
};


// ---- Erase flash completely: the full end of orb life this page offers ------
// One class of act lives here: the board stops being an orb. A plain chip erase
// is not offered — a blank S3 boot-loops, flaps its port, and reads as a broken
// cable. The base-image write does the same ending honestly: the board boots
// once, holds enumeration, wipes its own name, time zone and credentials, and
// shows it is waiting to be reflashed. The hub forgets the board on success and
// remembers the act, so the cable's MAC-shaped descriptor cannot rebuild the row
// (New Orb is the door back). The door is still served by /api/lonely under the
// hood; that name is internal and the page never shows it.
// ---- the reset modal ---------------------------------------------------------
// Two scopes, chosen independently, because "reset" named two different acts and the
// old card only offered the destructive one. Settings alone keeps the firmware and
// returns the board to its provisioning AP; firmware alone also happens to clear
// settings, because the base image is what re-provisions, so the two boxes are not
// four states and the modal says so rather than pretending they are. tabs.js owns the
// opener, the gate and the press (it adds the LAN arm); only the dismissals live
// here, and both of them hand the card back to tabs.js's rtClose: a factory card
// waiting on its knob must be put down, and its watch stopped, before this page
// lets the human walk. rtClose is declared by tabs.js, which classic scripts
// publish on the global object; the guard is for a page served half-migrated.
$("#rt-cancel").onclick = () => rtDismissed();
$("#rt-mask").addEventListener("click", (e) => { if (scrimClick(e, $("#rt-mask"))) rtDismissed(); });
function rtDismissed() {
  if (typeof window.rtClose === "function") {
    window.rtClose();
    return;
  }
  $("#rt-mask").hidden = true;
}




// ---- the forget dialog: three bodies, one row's current verdict --------------
// The dialog is what Forget opens, everywhere and always: no path on this card
// answers with a native browser popup any more. The body it shows is the hub's verdict
// on the row in the frame that just landed, never the frame that opened the
// dialog, so an orb unplugged with the dialog already on screen loses its cable
// endings on the next push instead of going on naming a lead the hub no longer
// sees. The three bodies:
//
//   • cable — the board sits on a lead of this hub, and deleting its row alone
//     would only hide it until the next sweep. Two endings actually end it:
//     /api/orb/cmd drives RESET ALL (firmware stays, every setting goes, the
//     board comes back as its own open provisioning AP, and the card takes the
//     default name "The Orb" when the ack lands — the dialog calls this Reset
//     settings), or /api/lonely writes the base image (the board stops being an
//     orb, wipes its name, time zone and credentials, boots, and holds its port
//     for an easy reflash later; the hub marks the chip, so it reads as a blank
//     Espressif board adoptable from New Orb — the dialog calls this Erase flash
//     completely). The /api/lonely name is internal and never surfaces in the UI.
//   • drop — no lead, and the hub will not rebuild this row. The press is the
//     plain /api/fleet/forget the popup used to gate.
//   • wait — the hub refused and has no lead to act over. The hub's own refusal
//     is the body, and there is nothing to press.
let fjRow = null;      // the <li> the dialog is acting on
let fjBusy = false;    // one action at a time, and no closing mid-write
let fjMode = "";       // the body on screen, so a repaint tells a mode change from a re-word

// forgetMode reads the row as it stands now. livePort is the hub's answer to "is this
// board on a lead of this machine at this instant", and it is the only port the cable
// body may name: the row's own port list is deliberately not consulted, so a lead that
// went quiet cannot reappear in the dialog as a stale string.
function forgetMode(li) {
  if (li._livePort) return "cable";
  if (li._forgettable) return "drop";
  return "wait";
}

// paintForgetDialog writes the whole dialog from the row's current verdicts. It runs on
// open and from paintFound on every frame that touches the row the dialog is showing —
// the reason an unplug moves an open dialog rather than leaving it as it was. A write in
// flight owns the dialog, so the paint stands down while fjBusy holds.
function paintForgetDialog() {
  const li = fjRow;
  if (!li || fjBusy) return;
  const mode = forgetMode(li);
  const shown = li._shown || li.dataset.mac || W("hub.forget.this-orb");
  const why = li._forgetWhy || "";
  const log = $("#fj-log"), note = $("#fj-note");
  if (mode !== fjMode) { log.hidden = true; log.textContent = ""; }
  fjMode = mode;
  $("#fj-title").textContent = (mode === "cable" ? W("hub.forget.what-do-you-want-to-do") : (mode === "drop" ? W("hub.forget.remove-this-orb") : W("hub.forget.this-orb-can-t-be-removed-yet")));
  $("#fj-cable").hidden = mode !== "cable";
  $("#fj-gone").hidden = mode !== "drop";
  $("#fj-wait").hidden = mode !== "wait";
  $("#fj-lonely").disabled = $("#fj-reset").disabled = mode !== "cable";
  $("#fj-forget").disabled = mode !== "drop";
  $("#fj-cancel").disabled = false;
  if (mode === "cable") {
    $("#fj-who").textContent = W("hub.forget.this-orb-is-plugged-in-and-still");
    note.textContent = W("hub.forget.your-choice-happens-right-away");
    return;
  }
  if (mode === "drop") {
    $("#fj-who").textContent = W("hub.forget.shown-isn-t-plugged-in-and-hasn-t", { shown: shown });
    $("#fj-gone-what").textContent = W("hub.forget.nothing-is-sent-to-the-orb-it-keeps");
    note.textContent = W("hub.forget.you-can-add-it-back-later-if-you");
    return;
  }
  $("#fj-who").textContent = W("hub.forget.shown-is-connected-right-now-so-this", { shown: shown });
  $("#fj-wait").textContent = why || W("hub.forget.the-orb-is-still-connected-somewhere");
  note.textContent = W("hub.forget.there-s-nothing-to-click-yet-this");
}

function openForgetDialog(li) {
  if (fjBusy || !li.dataset.mac) return;   // no chip to act on; the row's own line says why
  fjRow = li;
  fjMode = "";                             // force the paint and clear the last row's log
  paintForgetDialog();
  $("#fj-mask").hidden = false;
}

function closeForgetDialog() {
  if (fjBusy) return;
  $("#fj-mask").hidden = true;
  fjRow = null;
  fjMode = "";
}
$("#fj-cancel").onclick = closeForgetDialog;
// The same three exits the join dialog answers to: the named button, the backdrop,
// and Escape. All three stand down while a write is in flight, which is what
// closeForgetDialog's own guard is for.
$("#fj-mask").addEventListener("click", (e) => { if (scrimClick(e, $("#fj-mask"))) closeForgetDialog(); });
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !$("#fj-mask").hidden) closeForgetDialog();
});

// The buttons act on the press. Reaching this dialog already took two deliberate
// clicks — Forget, then the named ending — and a typed word after that punished the
// operator for the care they had just shown (bench, 2026-10-15). The port each press
// writes to is read off the row at press time rather than from what the dialog said
// when it opened: a board that left the lead mid-read gets a return, not a write to a
// socket the hub no longer holds. One press cannot re-fire while a write is in flight.
$("#fj-lonely").onclick = async () => {
  if (fjBusy || !fjRow) return;
  const port = fjRow._livePort;
  if (!port) { paintForgetDialog(); return; }   // the lead went quiet since the last frame
  fjBusy = true;
  $("#fj-lonely").disabled = true; $("#fj-reset").disabled = true;
  const log = $("#fj-log"); log.hidden = false; log.textContent = (W("hub.forget.erasing-this-orb-completely") + "\n");
  let ok = false;
  try {
    await streamPost("/api/lonely", { port, confirm: "LONELY" }, (ev) => {
      if (ev.log) log.textContent += said(ev, "log") + "\n";
      else if (ev.error) log.textContent += "\n\u2717 " + said(ev) + "\n";
      else if (ev.done) { log.textContent += "\n\u2713 " + said(ev, "done") + "\n"; ok = true; }
      log.scrollTop = log.scrollHeight;
    });
  } finally {
    fjBusy = false;
    $("#fj-cancel").disabled = false;
  }
  if (ok) {
    await refreshPorts();
    pullFound();
    closeForgetDialog();
    // Nothing to add: this dialog's own log just showed the write land, and the card
    // it re-renders onto lost the row. A sentence narrating the board's screen after
    // that only repeats a fact the list already states by being empty.
    $("#mn-find-note").textContent = "";
  }
};

$("#fj-reset").onclick = async () => {
  if (fjBusy || !fjRow) return;
  const port = fjRow._livePort, mac = fjRow.dataset.mac || "";
  if (!port) { paintForgetDialog(); return; }   // the lead went quiet since the last frame
  fjBusy = true;
  $("#fj-lonely").disabled = true; $("#fj-reset").disabled = true;
  const log = $("#fj-log"); log.hidden = false; log.textContent = (W("hub.forget.clearing-the-orb-s-settings") + "\n");
  let acked = false;
  try {
    await streamPost("/api/orb/cmd", { port, mac, command: "reset", operand: "ALL" }, (ev) => {
      if (ev.log) log.textContent += said(ev, "log") + "\n";
      else if (ev.error) log.textContent += "\n\u2717 " + said(ev) + "\n";
      else if (ev.result) {
        acked = ev.result.ack === true;
        log.textContent += ((acked ? ("\n" + W("hub.forget.done-the-orb-is-ready-to-set-up") + "\n") : (ev.result.crash ? ("\n" + W("hub.forget.the-orb-didn-t-accept-the-reset-it", { crash: ev.result.crash }) + "\n") : ("\n" + W("hub.forget.the-orb-didn-t-accept-the-reset") + "\n"))));
      }
      log.scrollTop = log.scrollHeight;
    });
  } finally {
    fjBusy = false;
  }
  if (acked) {
    pullFound();
    closeForgetDialog();
    $("#mn-find-note").textContent = W("hub.forget.settings-cleared-this-orb-is-ready");
  }
};

// The drop body: the row the hub will not rebuild, so the press is the plain fleet
// delete. It still re-reads the port-free verdict at press time, and it still expects a
// refusal — the door re-prices the gate on the way in, and a board that came back between
// the frame and the click is exactly the case the rule is about. A refusal stays in the
// dialog, which repaints from the row's new verdict on the way out; it does not close and
// it does not pretend.
$("#fj-forget").onclick = async () => {
  if (fjBusy || !fjRow) return;
  const li = fjRow, mac = li.dataset.mac || "";
  if (!mac || li._livePort || !li._forgettable) { paintForgetDialog(); return; }
  fjBusy = true;
  const go = $("#fj-forget"); go.disabled = true;
  const log = $("#fj-log"); log.hidden = false; log.textContent = (W("hub.forget.dropping-the-row-for-mac", { mac: mac }) + "\n");
  let dropped = false, refusal = "";
  try {
    const r = await hubFetch("/api/fleet/forget", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mac: li.dataset.mac }),
    });
    const j = await r.json().catch(() => ({}));
    dropped = r.ok && j.ok !== false;
    if (!dropped) refusal = said(j) || (W("hub.forget.the-hub-refused-with-http-status", { status: r.status }));
  } catch (e) { refusal = e.message; }
  finally { fjBusy = false; }
  await pullFound();                       // the row leaves the list, and that closes this
  if (dropped) {
    if (fjRow === li) closeForgetDialog();
    $("#mn-find-note").textContent = W("hub.forget.removed-from-your-list-the-orb");
    return;
  }
  log.textContent += "\n\u2717 " + refusal + "\n";
  if (fjRow === li) { paintForgetDialog(); $("#fj-note").textContent = W("hub.forget.the-hub-refused-this-press"); }
};


// ---- post-flash onboarding: the join dialog ----------------------------------
// The firmware decides the branch, not the UI and not the flash mode: a flash
// that leaves stored NVS lets the orb self-join in ~2.5 s, while a fresh or
// wiped orb opens its own open provisioning AP the moment boot finds NVS empty.
// The flash session reads the boot console while it still owns the port and
// records that verdict; /api/watch consumes it. One dialog, one set of outcomes
// — the name already reached the hub inside the flash, so the converged path
// after ANY flash (fresh or reflash) is this frame.
let orbIP = "";
let provPort = ""; // the serial port the wired-provision door writes to
let provMac = "";  // the flashed orb's MAC, the key back to its boot verdict
let provApSsid = ""; // the provisioning AP the boot verdict named, for the AP line
// seedBusy is the provisioning window's guard: true from the moment the join-time install is
// POSTed until that run streams its final verdict. While it stands the dialog refuses to close —
// by button, backdrop, or Escape — because leaving mid-seed is how an operator ends up with a
// board they believe is provisioned and a card the hub never finished writing (owner ruling,
// bench 2026-10-29). seedVerdict carries the truth the run reported so the done panel words its
// headline from it rather than assuming success the moment the join lands.
let seedBusy = false;
let seedVerdict = ""; // "", "verified", "skipped", "nocard", or a refusal sentence
// gLastRefusal is the sentence streamSteps last saw on a `refused` step. It is read by the
// join-time seed the moment its run returns, to word the done-panel verdict honestly. One run
// is in flight at a time behind the seedBusy guard, so this never races a second stream.
let gLastRefusal = "";
// gLastVerifyNote is the hub's own words from its `verified` step — "clock on the glass" or
// the honest lag note. The join headline quotes it rather than asserting the glass itself:
// the page cannot see the dial, the verify read can (bench, 2026-10-29, Bronze).
let gLastVerifyNote = "";
// Where the orb lives, as the join dialog proposed it: {lat, lon, place}. It survives the
// dialog closing, so the next orb set up from this page starts from the same place.
let joinHome = null;
// Watch is a read stream, so a closed dialog may drop its events but never the
// hub's view of the port: a generation counter, not an aborted fetch (the one
// abort allowed in this file belongs to the discovery watchdog). Stale events
// land on a frame the hub can no longer answer, and the guard drops them at
// the door — the hub-side tail ends on its own once the boot verdict lands.
let watchGen = 0;

function watchLog(text) {
  const el = $("#ob-console");
  el.textContent += text + "\n";
  el.scrollTop = el.scrollHeight;
  // Mirror the newest line onto the lock while the lock is up. The locked page
  // carries a spinner and one hardcoded sentence, and that sentence stays true
  // for a minute at a time — so a live wait behind it looked like a hang. The
  // newest hub line is the difference between "waiting" and "apparently stuck".
  const lock = $("#wj-lock");
  if (!lock.hidden) $("#wj-lock-msg").textContent = text;
}

// The sentence the markup ships with, taken once at load. watchLog mirrors each
// hub line onto the lock, which replaces it, and the next join must not inherit
// the last join's last word.
const lockIntro = $("#wj-lock-msg").textContent;

// openJoinDialog is the one destination for every converged flash path. SkipAp
// carries the /api/watch skip flag: after a provision the boot already showed a
// PROV-ACK, and re-announcing that open AP to a joining orb wastes the wait.
// The New Orb journey: every stage from a blank board to a clock on the glass, one list
// from the flash dialog to the join dialog's last check (owner, 2026-11-06: the same steps
// and status the install panel shows, and a clear sign when it is DONE). The seed row is a
// placeholder the hub's own plan replaces when the run says what it holds.
const JOURNEY = [
  { id: "flash", label: W("hub.join.write-the-firmware"), kind: "bytes" },
  { id: "boot", label: W("hub.join.start-up-and-look-for-wi-fi-networks"), kind: "wait" },
  { id: "choose", label: W("hub.join.choose-its-network-and-where-it"), kind: "you" },
  { id: "join", label: W("hub.join.join-the-network"), kind: "wait" },
  { id: "home", label: W("hub.join.set-its-home"), kind: "wait" },
  { id: "seed", label: W("hub.join.install-the-clock-and-its-face"), kind: "wait" },
  { id: "maps", label: W("hub.join.make-its-home-maps"), kind: "wait" },
];
let journey = null;
function journeyAt(id) { if (journey) journey.enter(id); }

// ---- the setup wizard's steps ---------------------------------------------------------------
// Six steps, one list, two windows (owner 2026-11-30: the hub's setup should read like the
// design site's /setup). The join dialog carries the step the owner stands in; the flash panel
// is this flow's window on two of them, Install's write and Done's run, and marks the same row
// the dialog would. Nothing else draws the list, and nothing but setupGo moves the wizard.
const SETUP_STEPS = [
  { name: "connect", word: "hub.setup.step.connect" },
  { name: "install", word: "hub.setup.step.install" },
  { name: "wifi", word: "hub.setup.step.wifi" },
  { name: "location", word: "hub.setup.step.location" },
  { name: "name", word: "hub.setup.step.name" },
  { name: "done", word: "hub.setup.step.done" },
];
// The step the flash panel's wizard list marks, or "" when that panel is not part of a setup.
let setupPanel = "";
// The wizard's two answers to the Wi-Fi step: joinWritten says the owner pressed Connect (so a
// LAN answer is the write landing, and the flow moves on), and joinReady is that answer kept for
// the run — the pair, the home, the name and the clock go to the address the watch named, and
// nothing runs until the two optional steps have had their turn.
let joinWritten = false;
let joinReady = null;
// joinRan says the run (pair, home, name, the starter apps, the maps) has started for this
// setup: it runs once, and a later LAN answer for the same board (a re-announce, a reboot, a
// second watch) walks no question and starts nothing again. joinKeep marks a join dialog opened
// after a firmware write that kept the settings: it is there only to find the board again, so
// it asks nothing beyond the Wi-Fi a board that lost its network needs, and sends nothing.
// joinConfirm is how many more LAN confirms an acknowledged Wi-Fi write gets before the Wi-Fi
// step is the owner's again: the orb took the network, and a board restarting onto it is not
// a question to ask twice.
let joinRan = false;
let joinKeep = false;
let joinConfirm = 0;

// renderSetupSteps draws the six names once: a numbered row each, the current one bold and said
// so to a screen reader. Both windows call it, so "3. Wi-Fi" is the same row in either.
function renderSetupSteps(el, active) {
  el.textContent = "";
  SETUP_STEPS.forEach((step, i) => {
    const li = document.createElement("li");
    li.textContent = (i + 1) + ". " + W(step.word);
    if (step.name === active) {
      li.className = "is-current";
      li.setAttribute("aria-current", "step");
    }
    el.appendChild(li);
  });
}

// setupStep reads where the wizard stands. The dialog's own attribute is the answer, and the
// markup's default is the flow's first step.
function setupStep() {
  const dlg = $("#wj-mask").firstElementChild;
  return (dlg && dlg.getAttribute("data-step")) || SETUP_STEPS[0].name;
}

// setupGo is the wizard's only mover: it names the step on the dialog, shows that ONE body and
// hides the rest, redraws both windows' lists from the same name, and hands the flash panel its
// step when the flow is standing in one the panel belongs to.
function setupGo(name) {
  if (!SETUP_STEPS.some((step) => step.name === name)) return;
  $("#wj-mask").firstElementChild.setAttribute("data-step", name);
  $$("#wj-mask .wj-body").forEach((body) => {
    body.hidden = body.getAttribute("data-step") !== name;
  });
  // The home and name fields are join fields like the other two, and they are the wizard's
  // questions now: they are up whenever the flow has reached the asking.
  if (name === "wifi" || name === "location" || name === "name") showWhereRow(true);
  renderSetupSteps($("#wj-setupsteps"), name);
  // The site's wizard drops its Start over / I'm done foot on Done (flow.tsx: phase.at !== "done"):
  // the step has its own exits (Open this orb, Done), and a second "done" beside them reads as two.
  $("#wj-foot").hidden = name === "done";
  setupPanel = (name === "install" || name === "done") ? name : "";
  $("#ob-setupsteps").hidden = !setupPanel;
  if (setupPanel) renderSetupSteps($("#ob-setupsteps"), setupPanel);
}

// joinLanded is the wizard's one answer to "this board is on the LAN": it keeps the address for
// the run, and then obeys the flow's own order. A board this wizard wrote walks on to the two
// optional questions, because the run sends what they answer. A board that was on the LAN when
// the wizard met it is offered the skip instead of a second write to a radio that works. A wizard
// already standing on its Done step is past its questions, so it runs.
function joinLanded(ip, st) {
  joinReady = { ip: ip, st: st };
  joinConfirm = 0;
  // The run has its answers already: a second answer from the same board (a re-announce after a
  // reboot, a "Change network" write landing) goes back to the run and starts nothing again.
  if (joinRan) { joinBackToRun(); return; }
  if (joinKeep) { joinKept(ip); return; }
  if (!joinWritten) {
    $("#wj-wifikept").hidden = false;
    $("#wj-skipwifi").hidden = false;
    return;
  }
  // Already past the Wi-Fi step: the owner is answering Location or Name, and a repeat answer
  // from the LAN must not walk them back to a question they answered (owner report, v1.9.15).
  const at = setupStep();
  if (at === "location" || at === "name" || at === "done") return;
  setupGo("location");
}

// joinBackToRun returns a finished (or running) setup to its Done step after a LAN answer, with
// the run's own panel as it stood: nothing is asked and nothing is sent again.
function joinBackToRun() {
  if (setupStep() !== "done") setupGo("done");
  $("#ob-done").hidden = false;
}

// joinKept ends a join dialog that a firmware write keeping the settings had to open: the board
// is back on the LAN with everything it had, so it is the same ending flashJoinedAgain gives,
// and the card stays the orb it was.
function joinKept(ip) {
  $("#ob-doing").textContent = W("hub.orb.back-on-wi-fi-at-ip", { ip: ip });
  $("#mn-curfw").textContent = W("hub.orb.flashed-over-the-cable-back-on-wi-fi", { ip: ip });
  closeJoinDialog();
  fpClose();
  pullFound();
}

// showConnectStep puts the wizard on the one step it cannot talk its way out of: no cable
// answers, so there is nothing to write to. It says what to plug in and carries the door that
// flashes the board when a cable does answer.
function showConnectStep(why) {
  const line = why || W("hub.setup.connect-gone");
  // The status line is where the step speaks: it is the dialog's one live sentence, and the
  // wait's words over a plug-it-in step read as the wait (owner 2026-11-30). The step's own
  // line then carries only what the hub actually said, so the standing sentence is never
  // written twice on one screen.
  $("#ob-watch").textContent = line;
  $("#wj-cable").textContent = why ? why : "";
  setupGo("connect");
}

function openJoinDialog(port, mac, skipAp, opts) {
  const plan = opts || {};
  provPort = port;
  provMac = mac || "";
  orbIP = "";
  const gen = ++watchGen;
  $("#ob-watch").textContent = W("hub.page.waiting-for-the-orb-to-boot");
  $("#ob-console").textContent = "";
  $("#wj-title").textContent = W("hub.page.setting-up-your-orb");
  $("#wj-ready").hidden = true;
  $("#wj-consoledetails").hidden = false;
  if (journey) clearInterval(journey.tick);
  journey = stepList({ list: $("#wj-steps"), head: $("#wj-stephead"), bar: $("#wj-bar > div") });
  journey.set(JOURNEY);
  journey.enter("flash");
  journey.enter("boot");
  journey.mark(journey.plan[0], "done", "done");
  provApSsid = "";
  // A new provisioning run starts with an unsealed window regardless of how the last one ended.
  // The guard is released by releaseSeed on the normal path, but openJoinDialog is the one place
  // that knows a fresh cycle has begun, so it clears the flag here rather than trusting it.
  seedBusy = false;
  seedVerdict = "";
  seedGateButtons(false);
  // This dialog opens only after a flash, and a flash ends whatever the last seed on that
  // board was: an orb erased and flashed again in the same page load comes back on the
  // same lease, and the memo below used to answer its join "already seeded" over a card the
  // hub's clean slate was waiting to wipe (bench, 2026-11-03: the second Gold run seeded
  // nothing and left the menu on the glass). The hub's own gate still guards owner content.
  installTried.clear();
  $("#sp-manual").value = "";
  $("#wj-apmsg").hidden = true;
  $("#ob-done").hidden = true;
  $("#sp-log").textContent = "";
  $("#sp-log").hidden = true;
  $("#sp-name").value = "";                          // each setup names its own orb
  // A wipe offers the name the card knew; the owner keeps it with Continue (owner 2026-11-30).
  if (plan.name) $("#sp-name").value = plan.name;
  // The wizard starts its own walk-over: no answer kept, no skip offered, nothing on the
  // Connect step's cable line (owner 2026-11-30: one flow, six steps, both windows).
  joinWritten = false;
  joinReady = null;
  joinRan = false;
  joinKeep = !!plan.keep;
  joinConfirm = 0;
  $("#wj-wifikept").hidden = true;
  $("#wj-skipwifi").hidden = true;
  $("#wj-cable").textContent = "";
  showWhereRow(false);
  joinLock(true);
  $("#wj-lock-msg").textContent = lockIntro;
  $("#wj-mask").hidden = false;
  joinWhereShow();
  streamWatch(gen, port, mac, skipAp, "");
}

// joinLock is the Install step's spinner, and nothing more. Until the orb's own scan is in
// there is nothing honest to show — an empty picker is the bug this replaces — so the dialog
// carries a spinner instead of a form, and the spinner is gone the moment the form has an
// answer. That wait is a step of the wizard now, so this lever moves the wizard rather than
// swapping two divs by hand, and the Cancel that used to live inside the form lives in the
// dialog's foot on every step: the wait keeps its exits, and so does every other step.
function joinLock(on, msg) {
  const lock = $("#wj-lock");
  if (on) setupGo("install");
  else if (lock && !lock.hidden && setupStep() === "install") setupGo("wifi");
  if (on && msg) $("#wj-lock-msg").textContent = msg;
}

function closeJoinDialog() {
  // A seed still crossing the room outranks every exit. The three ways out (Cancel, backdrop,
  // Escape) all come through this one door, so one guard here covers all of them; the #ob-manage
  // and #ob-close presses test the flag themselves and never arrive while it stands.
  if (seedGuard()) return;
  // Invalidate first: an answer arriving after the close belongs to a frame
  // nobody is looking at, and the orb keeps booting without an audience.
  watchGen++;
  $("#wj-mask").hidden = true;
  // The flash panel is nobody's wizard once this dialog is gone: an unrelated write that opens
  // it later must not inherit a step from a setup that ended.
  setupPanel = "";
  $("#ob-setupsteps").hidden = true;
}

async function streamWatch(gen, port, mac, skipAp, ip) {
  let again = false;
  await streamPost("/api/watch", { port, mac, skip_ap: !!skipAp, ip: ip || "" }, (ev) => {
    if (gen !== watchGen) return;
    if (ev.log) watchLog(said(ev, "log"));
    else if (ev.error) {
      // A watch that cannot answer is still an answer: the orb is on its own
      // AP or off the cable. The dropdown still carries its typed-name and
      // AP-mode answers, so unlocking onto one never shows a dead picker.
      $("#ob-watch").textContent = said(ev);
      populateSerialNetworks([]);
      joinLock(false);
      journeyAt("choose");
    }
    else if (ev.result) again = onWatchResult(ev.result) === "again";
  });
  // A Wi-Fi write the orb acknowledged with a lease is confirmed again, not asked again.
  if (again && gen === watchGen) await streamWatch(gen, port, mac, true, ip);
}

function onWatchResult(res) {
  const watch = $("#ob-watch");
  // The orb took the network and read a lease, and the confirm missed it: a board restarting onto
  // its new network (owner report, v1.9.15: Wi-Fi asked again over a write that had landed). The
  // Wi-Fi step stays answered and the hub looks again; only when the retries run out is the form
  // the owner's again, with the reason.
  if (joinConfirm > 0 && !(res.mode === "lan" && res.status && res.status.state === "connected")) {
    joinConfirm--;
    watch.textContent = W("hub.setup.wifi-restarting");
    return "again";
  }
  // A keep write's board found joined ends the dialog from its boot wait: no Wi-Fi form flashes up
  // in front of an owner who is asked nothing.
  const joined = res.mode === "lan" && res.status && res.status.state === "connected";
  if (!(joined && joinKeep)) joinLock(false);
  // Every answer but a joined board puts the form in front of the owner: their turn.
  if (!(res.mode === "lan" && res.status && res.status.state === "connected")) journeyAt("choose");
  if (res.mode === "lan") {
    if (res.status && res.status.state === "connected") {
      watch.textContent = W("hub.join.orb-is-on-the-lan-at-ip-already", { ip: res.ip });
      joinLanded(res.ip, res.status);
      return;
    } else {
      // Reachable but NOT connected — wrong passphrase after a router change —
      // is the case the form is for: wired door, boot-scan list, no AP hop.
      populateSerialNetworks(res.networks || []);
      watch.textContent = W("hub.join.orb-answered-at-ip-but-is-not-on-wi", { ip: res.ip, state: res.status ? res.status.state : "unknown" });
    }
  } else if (res.mode === "serial") {
    populateSerialNetworks(res.networks || []);
    watch.textContent = W("hub.join.the-boot-scan-read-networks-networks", { n: (res.networks || []).length });
    if (!(res.networks || []).length) serialRescan(true); // the boot window closed before the scan was read
  } else if (res.mode === "ap") {
    provApSsid = res.ap_ssid || "";
    populateSerialNetworks(res.networks || []);
    watch.textContent = W("hub.join.orb-opened-its-own-provisioning-ap");
    if (!(res.networks || []).length) serialRescan(true); // the flash missed the boot rows; drive a fresh scan now
  } else {
    // no_ip / unknown: the hub has no address for it. With a cable bound that is
    // never a dead end — the serial door answers in every state, including
    // joined-and-hidden — so re-drive the scan rather than leaving the picker
    // showing whatever the last round happened to leave, and say what the cable
    // can still do instead of pointing only at an address nobody has.
    if (provPort) {
      watch.textContent = W("hub.join.no-address-yet-reason-the-cable-is", { reason: said(res, "reason") || W("hub.join.it-has-not-announced-itself") });
      populateSerialNetworks([]);
      serialRescan(true);
      // F28: the pair needs only the cable, so it is not left for later. The seed needs the
      // address and runs when the join sees the orb on the LAN (joinDone, which finds it paired).
      joinPair("").then((why) => {
        if ($("#wj-mask").hidden) return;
        watch.textContent += " " + (why
          ? W("hub.join.orb-manager-could-not-pair-with-it-over", { why })
          : W("hub.join.orb-manager-paired-with-it-over-the"));
      });
    } else {
      const stuck = W("hub.join.orb-did-not-announce-itself-reason", { reason: said(res, "reason") || W("hub.join.it-is-flashed-and-holding-add-it-by") });
      watch.textContent = stuck;
      // No cable and no address is the one state the wizard cannot phrase its way past, and it
      // is stuck only when the flow never got off its boot wait: an owner already reading the
      // form's own answers (typed name, AP mode) keeps the form (owner 2026-11-30). The step
      // carries the hub's reason, so it never shrinks to the generic line on this road.
      if (setupStep() === "install") showConnectStep(stuck);
    }
  }
}

// serialRescan drives the firmware's serial SCAN verb over the bound cable: the
// orb runs its radio again, mirrors PROVSCAN rows to the console, and closes
// with PROVSCAN-END (the hub's own wait). It works in every state — fresh
// provisioning or joined-and-hidden — because the command door is armed for the
// life of the app. `auto` marks the silent retry the boot phase triggers when
// the flash captured no rows; a manual press always reports out loud.
let provScanBusy = false;
async function serialRescan(auto) {
  if (!provPort || provScanBusy) return;
  provScanBusy = true;
  const btn = $("#sp-rescan");
  const spin = $("#sp-scanspin");
  const gen = watchGen;
  btn.disabled = true;
  spin.hidden = false;
  try {
    await streamPost("/api/orb/cmd", { port: provPort, command: "scan" }, (ev) => {
      if (gen !== watchGen) return;
      if (ev.log) watchLog(said(ev, "log"));
      else if (ev.error) {
        const jlog = $("#sp-log");
        jlog.hidden = false;
        jlog.textContent += (W("hub.join.rescan-error", { error: said(ev) }) + "\n");
        if (!auto) $("#ob-watch").textContent = W("hub.join.the-rescan-did-not-complete-the");
      }
      else if (ev.result) {
        const nets = ev.result.networks || [];
        populateSerialNetworks(nets);
        // Only a press the operator made speaks on the watch line. The auto
        // retry exists to refill the picker, and it used to overwrite the
        // verdict the watch had just earned with a bare scan count — the owner
        // read "the orb's own scan read 7 networks" as a new mystery while the
        // real sentence, why the LAN answer died, was already gone (bench,
        // 2026-10-29). On auto the rows appear and the sentence stands.
        if (!auto) $("#ob-watch").textContent = W("hub.join.the-orb-s-own-scan-read-nets", { n: nets.length });
      }
    });
  } finally {
    provScanBusy = false;
    btn.disabled = false;
    spin.hidden = true;
  }
}
$("#sp-rescan").onclick = () => serialRescan(false);

function joinDone(ip, st) {
  orbIP = ip;
  // A watch that answers knows the chip: a door that carried only an address takes
  // the MAC from this reply, and every re-locating press from here on — Open orb,
  // wake retry, ledger re-read — asks for the board by the handle that survives
  // its next reboot (owner report, 2026-10-29 PM: the bounce off the orb page).
  if (!provMac && st && st.mac) provMac = String(st.mac).replace(/[^0-9a-fA-F]/g, "").toLowerCase();
  $("#ob-done-msg").textContent =
    W("hub.join.connected-at-ip-rssi-dbm-fw-fw", { ip: ip, rssi: st.rssi || "?", fw: st.fw || "?" });
  // The Wi-Fi step is behind the run: setupGo("done") already put it away, and no step body's
  // `hidden` is written anywhere but there (owner 2026-11-30).
  $("#ob-done").hidden = false;
  // The panel's headline says "Bring it onto Wi-Fi" right up until the moment the orb is
  // on Wi-Fi; after that it is a stale sign over a different job, and an operator reading
  // "Bring it onto Wi-Fi" above a multi-minute seed reasonably concludes the WiFi step is
  // stuck (owner report, 2026-10-29 PM). The title now names the phase actually running,
  // and openJoinDialog restores the original for the next board.
  // The step list carries the phase now; the title names the whole job until it is done.
  journeyAt("home");
  // The three finishes stay dark until the seed answers. A board that has joined but not been
  // seeded is not finished, and a button that opens the orb now would open one whose clock the
  // hub is still writing (owner ruling, bench 2026-10-29: the provisioning window must hold
  // until the baseline is on the glass). autoInstall lifts this once it has a verdict.
  seedGateButtons(true);
  $("#ob-watch").textContent = W("hub.join.connected-seeding-the-clock-and-its");
  // S6 restores the join-time install S5 deleted, narrowed to the clock. The hub holds the real
  // gate (firmware floor, mounted card, port claim, and now the post-write verify); this call is
  // the moment, not the decision. The home goes first, so the seed's reboot brings the
  // clock up on the orb's own zone.
  // F28 (owner ruling, 2026-11-22): a board this session flashed and put on Wi-Fi is paired
  // over the cable before anything signed goes to it — the erase took its pairing with it, so
  // the home and the seed both met 401 and the seed never ran (bench integration-9b). Then
  // the seed runs, every time: the clock and its Skeleton, a no-op the hub says out loud when
  // they are already there. A pair that does not land says why and how to pair by hand, and
  // releases the window; it is never a silent wait.
  $("#ob-watch").textContent = W("hub.join.connected-pairing-orb-manager-over-the");
  joinPair(ip).then((why) => {
    if (why) {
      seedVerdict = W("hub.join.not-paired-why", { why });
      installTried.set(ip, seedVerdict);
      releaseSeed($("#ob-watch"), W("hub.join.orb-manager-could-not-pair-with-the-orb", { why }));
      return;
    }
    $("#ob-watch").textContent = W("hub.join.paired-over-the-cable-setting-its");
    setJoinHome(ip).then(async (home) => {
      const line = home.line;
      // the row says how the home ended: a tick only for a home the orb stored
      if (journey && home.state === "failed") journey.fail(line);
      else if (journey && home.state === "skipped") journey.skip(W("hub.join.not-set"));
      $("#ob-done-msg").textContent += " " + line[0].toUpperCase() + line.slice(1) + ".";
      const named = await setJoinName(ip);
      if (named) $("#ob-done-msg").textContent += " " + named[0].toUpperCase() + named.slice(1) + ".";
      autoInstall(ip);
    });
  });
  pullFound();
}

// joinPair is F28's step between the Wi-Fi and the seed: "" once this hub signs for the orb at
// ip, else the sentence why not. A hub the orb already lists is left as it is (a second cable
// pair would only add a caller row); otherwise the cable verb pairs with no knob press, over the
// port this session flashed. No cable left is said, not waited on.
async function joinPair(ip) {
  if (ip) {
    try {
      const r = await hubFetch("/api/orb/paired?ip=" + encodeURIComponent(ip));
      if (r.ok) return "";
    } catch (e) { /* the pair below is the answer */ }
  }
  if (!provPort) return W("hub.join.the-cable-is-no-longer-connected");
  try {
    const r = await hubFetch("/api/orb/pair", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ip, cable: true, port: provPort }),
    });
    const d = await r.json().catch(() => null);
    if (r.ok && d && d.state === "paired") return "";
    return (d && said(d)) || W("hub.pair.http-status", { status: r.status });
  } catch (e) {
    return String((e && e.message) || e);
  }
}

// seedGateButtons opens or shuts the three done-panel exits together. On (true) the window is
// sealed mid-seed; off (false) the run has answered and the operator may leave by any of them.
function seedGateButtons(gated) {
  ["#ob-manage", "#ob-close", "#ob-rejoin"].forEach((s) => { const b = $(s); if (b) b.disabled = gated; });
}

// One install attempt per joined address per page load. A board that drops off WiFi and
// answers again is the same board, and re-installing a card the owner has been working on
// because the DHCP lease moved is the failure this map exists to prevent. The value is the
// verdict, not a bare flag: a refusal replayed must replay AS a refusal, because the old
// Set shape told a second join "already seeded — the baseline is on the board" over a run
// that had refused, which is the same lie the hub's skip gate just died of (2026-10-29).
const installTried = new Map(); // ip -> true, or the refusal sentence

async function autoInstall(ip) {
  const watch = $("#ob-watch");
  // One attempt per joined address per page load, so a board that drops off WiFi and answers
  // again mid-session is not re-seeded under an owner who may have edited its card since. If this
  // run's install is the already-attempted one, we still release the window below — a join that
  // has nothing left to write must not strand the done panel sealed.
  if (installTried.has(ip)) {
    const prior = installTried.get(ip);
    if (prior === true) {
      seedVerdict = "skipped";
      releaseSeed(watch, W("hub.join.already-seeded-this-session-the-hub"));
    } else {
      seedVerdict = prior || W("hub.join.the-starter-apps-did-not-install-on-join");
      releaseSeed(watch, W("hub.join.the-seed-did-not-finish-seedverdict-2", { seedverdict: seedVerdict }));
    }
    return;
  }
  // Pessimistic placeholder: a run killed by a page reload left standing no verdict, and the
  // next join must replay "died midway", not claim a seed. The real verdict overwrites it below.
  installTried.set(ip, W("hub.join.the-install-died-before-it-answered"));
  // The guard stands from here to the verdict. Every exit tests it, so the operator cannot
  // dismiss the window, hit Escape, or click the scrim until this line's twin below clears it.
  seedBusy = true;
  seedVerdict = "";
  // The page no longer gates this on the ledger. It used to read /api/v1/apps here and bail
  // when either tier looked non-empty, and that gate silently outranked the one case it must
  // not: a lonely-erased board keeps whatever the last orb life left on its SD card, because
  // a ROM chip erase does not touch the card, so the leftovers read as the owner's doing and
  // a first flash seeded nothing (bench, 2026-10-29). The hub holds that rule now, in
  // shelfHoldsOwnersContent, next to the adoption mark the page cannot see — and it streams
  // back a `skipped` step when the owner's shelf stands, which this line then shows.
  if (watch) watch.textContent = W("hub.join.installing-the-clock-news-and-flights-from-the");
  // The join dialog drives its own bar, the same bar the flash panel uses, from
  // the hub's `uploading` steps (owner ask, 2026-10-29: the seed showed only a
  // wall of KB text). The Library panel's streamSteps owns a frame it does not
  // exist here, so the relay paints the bar itself; the KB line keeps streaming
  // into the console fold below, which is where a byte count belongs.
  journeyAt("seed");
  // The window holds its buttons for exactly as long as the hub is saying something.
  // The seal exists so nobody walks away from a half-written card, and the hub now
  // speaks every ~20 s through its patient waits; a stream that has said nothing for
  // four minutes is a stream that died, and the old code let that dead stream own
  // the dialog forever (owner report, 2026-10-29 PM: "stuck right there with every
  // button blocked out"). The watchdog releases the seal with the truth — the hub
  // stopped answering, the card may be half-written — but it does NOT drop the fetch:
  // the file's own law allows exactly two client-side aborts, and a write in flight
  // is never one of them. The run keeps streaming on its own terms, and any step that
  // arrives after the release lands as a late verdict on the watch line.
  let lastBeatAt = Date.now();
  let stalled = false;
  let released = false;
  const watchdog = setInterval(() => {
    if (Date.now() - lastBeatAt < 4 * 60 * 1000) return;
    stalled = true;
    released = true;
    clearInterval(watchdog);
    installTried.set(ip, W("hub.join.the-hub-stopped-answering-mid-seed"));
    seedVerdict = W("hub.join.the-hub-stopped-answering-mid-seed-2");
    releaseSeed(watch, W("hub.join.the-hub-stopped-answering-this-seed"));
  }, 5000);
  // The journey is the seed's frame: the hub's plan replaces the seed row, the bar moves
  // with its bytes, and each step's sentence sits under its own row.
  const frame = journey ? { list: journey, splice: "seed" } : null;
  if (watch) watch.textContent = W("hub.join.keep-this-window-open-it-closes-its");
  let noCard = ""; // the hub's sentence when the orb has no usable SD card
  // The automatic arm ignores this one-app list: the hub rewrites it from its own
  // starter table (v1916-shelf §72), so this call answers for Clock, News and Flights
  // whatever the word in the list says. The page keeps saying "clock" because the
  // onboarding test pins that exact call, and pinning a page to a sentence the server
  // no longer obeys beats teaching every join page the server's table.
  const done = await streamInstall(ip, "clock", true, frame, false, false, (j, t) => {
    lastBeatAt = Date.now();
    if (j.action === "nocard") {
      noCard = j.note || W("hub.join.this-orb-has-no-sd-card-so-no-apps");
      if (journey) journey.skip(W("hub.join.waits-for-an-sd-card"));
    }
    if (released) {
      if (watch) watch.textContent = W("hub.join.t-the-hub-spoke-again-after-the", { t: t });
      return;
    }
    watchLog(t);
  });
  clearInterval(watchdog);
  if (stalled) {
    if (done) installTried.set(ip, true); // the late verdict was a real finish
    return;
  }
  installTried.set(ip, done ? true : (gLastRefusal || W("hub.join.the-starter-apps-did-not-install-on-join")));
  // A no-card ending wrote nothing, so the next join of this board runs the seed again: by
  // then the owner may have put a card in.
  if (done && noCard) installTried.delete(ip);
  // `done` is the hub's own verdict and, on the automatic arm, it only arrives after verifySeed
  // re-read the ledger and the theme count post-reboot — including a run that skipped, which
  // must now earn its skip by the same verify. The headline quotes the hub's verified note
  // rather than asserting the glass from the page, which cannot see it (bench, 2026-10-29: the
  // page said "on the glass" over an empty card; that sentence is never written here again
  // unless the dial itself was read enabled, backed by card bytes, and wearing a theme).
  // No card is a finished setup, not a failed one (owner, 2026-11-07): the firmware and the
  // WiFi are on the orb, and the hub's sentence names the one thing left for the owner.
  if (done && !noCard) await journeyMaps(ip);
  else if (done && journey) { journeyAt("maps"); journey.skip(W("hub.join.waits-for-an-sd-card")); }
  if (done && noCard) {
    seedVerdict = "nocard";
    releaseSeed(watch, noCard.charAt(0).toUpperCase() + noCard.slice(1) + ".");
  } else if (done) {
    seedVerdict = "verified";
    releaseSeed(watch, (gLastVerifyNote ? W("hub.join.clock-seeded-glastverifynote", { glastverifynote: gLastVerifyNote }) : W("hub.join.clock-seeded-and-verified-by-the-hub")));
  } else {
    seedVerdict = gLastRefusal || W("hub.join.the-starter-apps-did-not-install-on-join");
    // The hub's own refusal is printed whole when it already names what to do — the seeding
    // arm's sentence says "flick the knob onto the clock" (owner ruling, 2026-10-29: a verdict
    // an operator cannot act on reads as the hub failing). Only a refusal with no lever in it
    // gets the page's generic one appended, because "the seed did not finish" alone is a dead
    // end and the page cannot see which lever the dial needs.
    const lever = (/flick the knob|press Install/.test(seedVerdict) ? "" : (" " + W("hub.join.open-the-orb-and-press-install-on")));
    releaseSeed(watch, W("hub.join.the-seed-did-not-finish-seedverdict", { seedverdict: seedVerdict, lever: lever }));
  }
}

// journeyMaps makes the new orb's home maps once its clock is seeded (owner, 2026-11-09:
// "the initial install should also make the home maps"), so radar and the other map apps
// draw from the first time they open. The tiles come from the internet through the hub; a
// failure leaves setup complete and says where to make them later.
async function journeyMaps(ip) {
  if (!journey || typeof buildPlaceMaps !== "function") return;
  journeyAt("maps");
  const watch = $("#ob-watch");
  if (watch) watch.textContent = W("hub.join.making-its-home-maps-keep-this");
  try {
    const r = await buildPlaceMaps(ip, (t, at) => { journey.note(t); if (at && at.writing) watchLog(t); });
    if (!r) journey.skip(W("hub.join.no-home-set-make-maps-on-the-orb-tab"));
    else watchLog(W("hub.join.home-maps-made-levels-levels-from", { levels: r.levels, tiles: r.tiles }));
  } catch (e) {
    journey.skip(W("hub.join.not-made-message-make-maps-on-the", { message: e.message }));
    watchLog(W("hub.join.the-home-maps-were-not-made-message", { message: e.message }));
  }
}

// releaseSeed records the verdict, opens the exits, and words the watch line. It is the single
// place the guard is dropped, so no path can finish a seed and leave the window sealed.
function releaseSeed(watch, msg) {
  seedBusy = false;
  seedGateButtons(false);
  // A bar frozen at 40% next to a finished verdict is a lie about a run that stopped, so the
  // bar that reported the upload retires with the seal that held the buttons.
  const seedBar = $("#wj-bar");
  if (seedBar) seedBar.hidden = true;
  // The headline carries the verdict's shape, so a released window never still reads
  // as the job that sealed it. The watch line below it holds the sentence.
  // DONE is a state you can see from across the room (owner, 2026-11-06): every row
  // ticked, a green banner, and the title saying so.
  const ready = seedVerdict === "verified" || seedVerdict === "skipped" || seedVerdict === "nocard";
  const title = $("#wj-title");
  if (title) title.textContent = (ready ? W("hub.join.setup-complete") : W("hub.join.setup-did-not-finish"));
  if (journey) {
    journey.finish(ready);
    if (ready) $("#wj-stephead").textContent = (seedVerdict === "nocard" ? W("hub.join.set-up-the-apps-wait-for-an-sd-card") : W("hub.join.all-plans-steps-done", { plans: journey.plan.length }));
  }
  $("#wj-ready").hidden = !ready;
  if (ready) $("#wj-ready-msg").textContent = msg;
  if (watch) watch.textContent = ready ? "" : msg;
}

// streamInstall POSTs one install run and reads the hub's NDJSON steps, returning whether
// the run said done. It is the same shape watchOrbs uses for the same reason: an install
// crosses WiFi and takes minutes, and a spinner with no lines cannot be told apart from a
// hang.
//
// The optional frame is the shared flash panel's elements (fpUI()). A press from the Library
// card hands one in, and every step then lands there as it happens rather than in a `<pre>`
// under the fold that filled in only after the whole run: a 660 KB container takes long
// enough that the operator needs the panel's headline to change and the bar to move to know
// the hub is writing bytes and not stuck. Without a frame the card's own log is still
// written, which is what the automatic join-time run does — it has the join dialog as its
// frame already and must not steal it mid-provision.
// The optional force (D38) rides the query the hub's Update press sends: it
// tells installRun the shelf's copy must cross again even where the card and
// the dial already hold readable copies of their own — the press was made
// because those copies are older.
// Every install holds the rotation off for the copy and puts it back as it was, as Update
// everything does for its whole run (which leaves it off, so this finds nothing to pause): a
// rotation step mid-copy takes and gives back the memory the card's write is asking for, and
// moves the glass under the orb's own copying overlay (Gold, 2026-11-08: a clock update
// refused twice with "the card refused the write").
async function streamInstall(ip, only, auto, frame, force, card, onStep) {
  let q = "/api/library/install?ip=" + encodeURIComponent(ip);
  if (only) q += "&only=" + encodeURIComponent(only);
  if (auto) q += "&auto=1";
  if (force) q += "&force=1";
  if (card) q += "&card=1";
  const car = await updAllRotation(ip);
  const was = car && car.rotate && car.rotate.on && await updAllRotation(ip, { rotate: "0" }) ? car.rotate : null;
  try { return await streamSteps(q, frame, ip, onStep); }
  finally {
    if (was) {
      const back = { rotate: "1", every_s: String(was.every_s) };
      if (!await updAllRotation(ip, back)) await updAllRotation(ip, back);   // once more: the orb may be rescanning
    }
  }
}

// streamSteps is streamInstall's body, split out because D38's Add-to-card press runs the
// SAME kind of run — one streamed upload that answers with per-chunk facts and a final
// verdict — so it drives the same progress panel rather than a second, thinner dialect.
// q is the whole hub route with its query already assembled.
//
// onStep is the join dialog's door: the automatic join-time run has no flash panel to
// borrow, and its steps used to land in the Library view's hidden <pre> where nobody
// could see them (owner report, 2026-10-29 PM: "zero visible feedback for a really long
// time" while the dialog held every button). A caller that owns a visible frame passes a
// relay and every step reaches it the moment it arrives.
// stepList draws a plan into an <ol class="fp-steps">: one row per stage, what is done
// with its time, what is running with a spinner and its own clock, what is left. A stage
// of kind "bytes" drives the bar with a byte count; a "wait" turns the bar into a sweep,
// because only the orb ends it and a full green strip read as finished while the orb was
// still storing and rebooting (owner, 2026-11-06); a "you" stage is the owner's turn and
// carries no clock. The install panel and the New Orb journey share it, so the two never
// learn different words for the same run. ui is {list, head, bar, op}; all but list may
// be missing.
const STEP_MARKS = { done: "✓", skipped: "–", failed: "✗", pending: "○", you: "→" };
function stepClock(sec) { return Math.floor(sec / 60) + ":" + String(sec % 60).padStart(2, "0"); }
function stepList(ui) {
  const sl = { plan: [], at: -1, since: 0, tick: 0 };
  const elapsed = () => Math.round((Date.now() - sl.since) / 1000);
  const row = function (st) {
    const li = document.createElement("li");
    for (const c of ["fp-mark", "fp-label", "fp-time"]) {
      const sp = document.createElement("span");
      sp.className = c;
      li.appendChild(sp);
    }
    li.querySelector(".fp-label").textContent = st.label;
    const note = document.createElement("span");
    note.className = "fp-note";
    li.querySelector(".fp-label").appendChild(note);
    st.li = li;
  };
  const draw = function () {
    ui.list.textContent = "";
    sl.plan.forEach((st) => { if (!st.li) { row(st); sl.mark(st, "pending", ""); } ui.list.appendChild(st.li); });
    ui.list.hidden = false;
  };
  sl.mark = function (st, state, note) {
    st.state = state;
    st.li.className = state;
    const m = st.li.querySelector(".fp-mark");
    m.textContent = "";
    if (state === "active" && st.kind === "you") {
      m.textContent = STEP_MARKS.you;
    } else if (state === "active") {
      const sp = document.createElement("span");
      sp.className = "spinner mini";
      m.appendChild(sp);
    } else {
      m.textContent = STEP_MARKS[state];
    }
    if (note !== undefined) st.li.querySelector(".fp-time").textContent = note;
    // A finished stage keeps no running sentence; a failed one keeps its last word.
    if (state === "done" || state === "skipped" || state === "pending") st.li.querySelector(".fp-note").textContent = "";
  };
  sl.set = function (steps) {
    sl.plan = steps.map((p) => Object.assign({ state: "pending" }, p));
    sl.at = -1;
    draw();
    if (!sl.tick) sl.tick = setInterval(sl.ticker, 1000);
  };
  // splice puts a run's own plan where a placeholder stood, so the journey's count grows
  // into the real one the moment the hub says what its run holds.
  sl.splice = function (id, steps) {
    const k = sl.plan.findIndex((p) => p.id === id);
    if (k < 0) { sl.set(steps); return; }
    const was = sl.at === k;
    const fresh = steps.map((p) => Object.assign({ state: "pending" }, p));
    sl.plan.splice(k, 1, ...fresh);
    if (was) sl.at = k - 1;
    draw();
  };
  sl.ticker = function () {
    const st = sl.plan[sl.at];
    if (!st || st.state !== "active" || st.kind === "you") return;
    const t = stepClock(elapsed());
    st.li.querySelector(".fp-time").textContent =
      st.kind === "wait" && st.budget ? W("hub.join.t-gives-up-at-stepclock", { t: t, stepclock: stepClock(st.budget) }) : t;
    if (ui.op && st.kind === "wait") ui.op.textContent = t;
  };
  sl.headline = function () {
    const st = sl.plan[sl.at];
    if (ui.head && st) ui.head.textContent = W("hub.join.step-at-of-plans-label", { at: sl.at + 1, plans: sl.plan.length, label: st.label });
  };
  sl.enter = function (id) {
    const k = sl.plan.findIndex((p) => p.id === id);
    if (k < 0 || k === sl.at) return;
    const cur = sl.plan[sl.at];
    if (k < sl.at) {
      // Back to an earlier stage (a refused join returns to the network form): what it
      // had reached is open again, not done.
      for (let i = k + 1; i <= sl.at; i++) sl.mark(sl.plan[i], "pending", "");
    } else {
      if (cur && cur.state === "active") sl.mark(cur, "done", cur.kind === "you" ? "" : stepClock(elapsed()));
      for (let i = sl.at + 1; i < k; i++) if (sl.plan[i].state === "pending") sl.mark(sl.plan[i], "skipped", W("hub.join.not-needed"));
    }
    sl.at = k;
    sl.since = Date.now();
    const st = sl.plan[k];
    sl.mark(st, "active", (st.kind === "you" ? W("hub.join.your-turn") : ""));
    // A plan longer than its list scrolls; the running stage stays in view.
    st.li.scrollIntoView({ block: "nearest" });
    sl.headline();
    if (ui.bar) {
      const bar = ui.bar.parentElement;
      bar.hidden = st.kind === "you";
      bar.classList.toggle("sweep", st.kind === "wait");
      if (st.kind === "wait") ui.bar.title = W("hub.join.the-orb-ends-this-one-the-clock-says");
      if (st.kind === "bytes") ui.bar.style.width = "0%";
    }
    if (ui.op) ui.op.textContent = "";
    sl.ticker();
  };
  sl.skip = function (note) {
    const st = sl.plan[sl.at];
    if (st) sl.mark(st, "skipped", note);
  };
  // fail marks the running stage failed and keeps its sentence under it; the next enter()
  // leaves a failed row as it is (it only ticks an active one).
  sl.fail = function (note) {
    const st = sl.plan[sl.at];
    if (!st) return;
    sl.mark(st, "failed", stepClock(elapsed()));
    st.li.querySelector(".fp-note").textContent = note || "";
  };
  sl.note = function (text) {
    const st = sl.plan[sl.at];
    if (st && (st.state === "active" || st.state === "failed")) st.li.querySelector(".fp-note").textContent = text;
  };
  // bytes reads the hub's "N of M KB" — the only true statement mid-transfer.
  sl.bytes = function (note) {
    const m = /(\d+) of (\d+) KB/.exec(note || "");
    if (!m || !ui.bar) return;
    const pct = Math.min(100, Math.round(Number(m[1]) * 100 / Number(m[2])));
    ui.bar.parentElement.classList.remove("sweep");
    ui.bar.style.width = pct + "%";
    ui.bar.title = note;
    if (ui.op) ui.op.textContent = pct + "%";
  };
  sl.finish = function (ok) {
    clearInterval(sl.tick);
    sl.tick = 0;
    if (ui.bar) ui.bar.parentElement.classList.remove("sweep");
    const st = sl.plan[sl.at];
    if (st && st.state === "active") sl.mark(st, ok ? "done" : "failed", st.kind === "you" ? "" : stepClock(elapsed()));
    if (ok) sl.plan.forEach((p) => { if (p.state === "pending") sl.mark(p, "skipped", W("hub.join.not-needed")); });
    if (ui.op) ui.op.textContent = "";
    if (ok && ui.bar) ui.bar.style.width = "100%";
    if (!ok && st && ui.head) ui.head.textContent = W("hub.join.stopped-at-step-at-of-plans-label", { at: sl.at + 1, plans: sl.plan.length, label: st.label });
  };
  return sl;
}

// body, when given, is the request's bytes (the theme editor's container); without one the
// POST carries only its query.
async function streamSteps(q, frame, ip, onStep, body) {
  gLastRefusal = ""; // this run's verdict starts clean; the seed reads it the moment we return
  gLastVerifyNote = "";
  const out = $("#lib-install-log");
  const line = function (t) {
    const el = frame && frame.log ? frame.log : out;
    if (!el) return;
    el.textContent += (el.textContent ? "\n" : "") + t;
    el.scrollTop = el.scrollHeight;
  };
  // The frame's step list: the journey's own when the New Orb dialog hands one in (its
  // placeholder named by frame.splice), else the install panel's, drawn when the plan lands.
  const sl = frame ? (frame.list || (frame.steps
    ? stepList({ list: frame.steps, head: frame.doing, bar: frame.bar, op: frame.op }) : null)) : null;
  let planned = !!(frame && frame.list);
  const headline = function (j) {
    if (!frame) return;
    // With a plan, the hub's own sentence sits under the running stage, where it belongs.
    if (planned) { sl.note(describeStep(j)); return; }
    if (frame.doing) frame.doing.textContent = W("hub.join.working-on-ip-describestep", { ip: ip, describestep: describeStep(j) });
  };
  const panel = !!(frame && frame.steps);
  if (panel) fpLock(true);
  try {
    const headers = { Accept: "application/x-ndjson" };
    if (body) headers["Content-Type"] = "application/octet-stream";
    const r = await hubFetch(q, body ? { method: "POST", headers, body } : { method: "POST", headers });
    if (!r.ok || !r.body) {
      const t = await r.text().catch(() => "");
      line(W("hub.join.refused-http-status-t", { status: r.status, t: t }));
      // The hub's refusals before a stream starts are one JSON error; its sentence is the
      // headline, not a line in the fold (a v1.2.12 owner saw only "the hub refused it",
      // with the reason behind "the bytes behind the bar").
      let why = t.trim();
      try { const j = JSON.parse(why); if (j && j.error) why = said(j); } catch (e) { /* plain text */ }
      gLastRefusal = why || W("hub.pair.http-status", { status: r.status });
      if (frame && frame.doing) frame.doing.textContent = W("hub.join.refused-glastrefusal", { glastrefusal: gLastRefusal });
      return false;
    }
    const rd = r.body.getReader(), dec = new TextDecoder();
    let buf = "", ok = false, refusal = "";
    for (;;) {
      const got = await rd.read();
      if (got.done) break;
      buf += dec.decode(got.value, { stream: true });
      let nl;
      while ((nl = buf.indexOf("\n")) >= 0) {
        const raw = buf.slice(0, nl).trim();
        buf = buf.slice(nl + 1);
        if (!raw) continue;
        let j;
        try { j = JSON.parse(raw); } catch (e) { continue; }
        // A route that refused before its stream began answers one JSON error instead.
        if (j.ok === false && j.error) { refusal = said(j); gLastRefusal = refusal; line(W("hub.join.refused-error", { error: refusal })); continue; }
        // A step's note and a plan row's label arrive as words ({code, vars} beside the English):
        // drawn here once, every reader below (the headline, the rows, the join relay) reads them.
        if (j.code) j.note = said(j, "note");
        if (Array.isArray(j.plan)) j.plan = j.plan.map((p) => (p && p.code ? Object.assign({}, p, { label: said(p, "label") }) : p));
        if (j.action === "plan") {
          if (sl && Array.isArray(j.plan) && j.plan.length) {
            if (frame.splice) sl.splice(frame.splice, j.plan); else sl.set(j.plan);
            planned = true;
            if (j.phase) sl.enter(j.phase);
          }
          continue;
        }
        if (planned && j.phase) sl.enter(j.phase);
        if (planned && (j.action === "skipped" || j.action === "unchecked") && sl.plan[sl.at] && j.phase === sl.plan[sl.at].id) {
          // The hub's own note wins: "already there" is the wrong sentence for a stage the
          // orb skipped for a reason of its own (a live install's restart row, §63).
          sl.skip(j.note || ((j.action === "skipped" ? W("hub.join.already-there") : W("hub.join.not-checked"))));
        }
        const t = j.step + ": " + j.action + (j.note ? ": " + j.note : "");
        line(t);
        headline(j);
        // The relay is the join dialog's eyes. It gets every step the hub speaks, in
        // order, and decides what is worth a headline; the hidden Library log below it
        // stays exactly as it was for the press that owns that view.
        if (onStep) { try { onStep(j, t); } catch (e) { /* a dead panel never stops a run */ } }
        // Every byte-counted stage moves the bar: the upload, and the orb's own room-making
        // and move into flash.
        if (sl && (j.action === "uploading" || j.action === "making-room" || j.action === "moving")) sl.bytes(j.note);
        if (j.action === "done") ok = true;
        if (j.action === "refused") { refusal = j.note || W("hub.join.the-hub-refused-the-run"); gLastRefusal = refusal; }
        if (j.step === "verify" && j.action === "verified") gLastVerifyNote = j.note || "";
      }
    }
    if (frame) {
      if (frame.doing) frame.doing.textContent = (ok ? W("hub.join.done-the-orb-is-back") : W("hub.join.refused-refusal", { refusal: refusal || W("hub.join.the-run-ended-without-saying-why-the") }));
      if (sl && planned) sl.finish(ok);
      // A refusal leaves its own line as the panel's last word, and the panel open: the
      // rules for this panel say an operation never closes its own completion row.
      if (!ok && refusal) line("✗ " + refusal);
    }
    return ok;
  } catch (e) {
    line(W("hub.apps.the-hub-did-not-answer-message", { message: e && e.message ? e.message : e }));
    if (sl && planned) sl.finish(false);
    return false;
  } finally {
    if (sl && !frame.list) { clearInterval(sl.tick); sl.tick = 0; }
    if (panel) fpLock(false);
  }
}

// describeStep words one NDJSON step for a panel headline. It names what is happening, not
// the protocol's own field names, because the headline is the one line an operator reads
// while they wait.
function describeStep(j) {
  switch (j.action) {
    case "uploading": return W("hub.join.sending-step-note", { step: j.step, note: j.note || "" });
    case "uploaded": return W("hub.join.step-sent-asking-the-orb-to-install", { step: j.step });
    case "installing": return W("hub.join.the-orb-is-writing-step-to-its-app", { step: j.step });
    case "installed": return W("hub.join.step-installed", { step: j.step });
    // A live landing (§63): the app is on the glass and nothing rebooted, so the headline
    // says that instead of the reboot sentence an older orb's "restarted" earns.
    case "loaded": return j.note || W("hub.join.step-loaded-no-restart", { step: j.step });
    // The clean slate's three words. A panel that ran a wipe and printed nothing would
    // read as a hub that did something to an orb without saying what (owner rule,
    // 2026-10-29: every erase the hub performs is said on the panel).
    case "wiping": return (j.note ? W("hub.join.clearing-the-board-for-its-first", { note: j.note }) : W("hub.join.clearing-the-board-for-its-first-2"));
    case "uninstalled": return W("hub.join.step-uninstalled-clean-slate", { step: j.step });
    case "erased": return W("hub.join.step-erased-from-the-card-clean", { step: j.step });
    case "checking": return j.note || W("hub.join.checking-the-orb");
    case "restarting": return j.note || W("hub.join.the-orb-is-restarting");
    case "restarted": return j.note || W("hub.join.the-orb-restarted");
    case "storing": return W("hub.join.the-orb-is-checking-the-file-before");
    case "checking-file": return W("hub.join.the-orb-is-checking-the-theme-file");
    case "making-room": return (j.note ? W("hub.join.packing-the-other-apps-themes", { note: j.note }) : W("hub.join.packing-the-other-apps-themes-2"));
    case "moving": return (j.note ? W("hub.join.copying-the-theme-from-the-sd-card", { note: j.note }) : W("hub.join.copying-the-theme-from-the-sd-card-2"));
    case "stored": return W("hub.join.theme-stored");
    case "rebooting": return W("hub.join.the-orb-is-rebooting-after-the-store");
    case "skipped": return (j.note ? W("hub.join.step-was-already-there-note", { step: j.step, note: j.note }) : W("hub.join.step-was-already-there", { step: j.step }));
    // A wait's beat: the panel's own clock already counts, so the line keeps what the hub
    // is waiting for and the last error it took, not a second running count.
    case "waiting": return (j.note || W("hub.join.waiting-for-the-orb"))
      .replace(/ \u2014 still waiting for the orb: \d+s of \d+s/, "");
    // A step the hub could not decide, so it wrote nothing: not a failure of the run.
    case "unchecked": return W("hub.join.step-not-checked-note", { step: j.step, note: j.note || W("hub.reset.the-orb-did-not-answer") });
    case "reseeding": return W("hub.join.the-shelf-did-not-verify-refilling", { note: j.note || "" });
    case "verified": return W("hub.join.verified-note", { note: j.note || W("hub.join.the-board-answers-clean") });
    case "nocard": return j.note || W("hub.join.no-sd-card-the-apps-wait-for-one");
    case "refused": return W("hub.join.refused-note", { note: j.note || W("hub.apps.no-reason-given") });
    case "done": return "done";
    default: return j.step + " \u2014 " + j.action;
  }
}


// "Change network" on a finished setup is the wizard's Wi-Fi step again, not a bare form: the
// board this dialog holds is on the LAN, so the skip stays offered and the run re-answers when
// the write lands (or when the owner skips it).
$("#ob-rejoin").onclick = () => {
  $("#ob-done").hidden = true;
  joinWritten = false;                       // this walk has not written anything yet
  setupGo("wifi");
  $("#ob-watch").textContent = W("hub.join.pick-a-network-and-connect-again-the");
};
$("#ob-manage").onclick = async () => {
  if (seedGuard()) return;
  closeJoinDialog();
  fpHide();
  // The address this join was told about is a lease, not an identity, and the ladder this
  // panel just watched reboots the board twice on the way through (the theme lands with a
  // device reboot, D32). A DHCP renew during that window moves the address and leaves the
  // button dialing a host that no longer answers, which reads as "Open orb did nothing"
  // (bench, 2026-10-29). The MAC does not move, so the press asks the hub's fleet where that
  // chip is answering now, by MAC, and prefers that answer. orbIP is the fallback: a board the
  // hub has not re-announced yet is still the board this dialog just provisioned.
  let ip = orbIP;
  if (provMac) {
    try {
      const f = await (await hubFetch("/api/orb/where?mac=" + encodeURIComponent(provMac))).json();
      if (f && f.ok && f.data && f.data.ip) ip = f.data.ip;
    } catch (e) { /* no fresher answer than the one this dialog holds */ }
  }
  orbIP = ip;
  // Pass the name this join was just given as the row, so the headline reads
  // "Kitchen" on the first frame rather than a mac until the status reply
  // arrives a beat later. loadOrb confirms it against the board regardless.
  // The # matters: querySelector("sp-name") looks for a TAG, finds none, and the
  // throw killed this press AFTER the dialog had closed — the operator landed on
  // the fleet list with the button they pressed never having navigated anywhere
  // (owner report, 2026-10-29 PM, symptom three).
  openOrbByIP(ip, provMac, { name: ($("#sp-name").value || "").trim() });
};
// The third answer on a finished flash: stay here. A cable flash that worked and
// joined is a completed job, and the two buttons beside this one both move the
// operator somewhere — onto the orb's page, or back into the network form. The
// wait and the form keep their backdrop and Escape exits; the done panel covered
// the whole dialog in buttons, so closing it had to be one of them.
$("#ob-close").onclick = () => { closeJoinDialog(); fpHide(); pullFound(); };

// populateSerialNetworks fills the wired-provision door's scan list and the
// two standing answers that ride beside it in the same dropdown: a typed name
// and AP mode. A scan that saw nothing still offers both ways out, so the
// picker is never the dead end it once was. Firmware sorts strong→weak, so the
// first real network is the best one.
function populateSerialNetworks(nets) {
  const sel = $("#sp-ssid");
  const prev = sel.value;
  sel.innerHTML = "";
  nets.forEach((n) => {
    const o = document.createElement("option");
    o.value = n.ssid;
    o.textContent = (n.open ? W("hub.join.ssid-ch-ch-rssi-dbm-open", { ssid: n.ssid, ch: n.ch, rssi: n.rssi }) : W("hub.join.ssid-ch-ch-rssi-dbm", { ssid: n.ssid, ch: n.ch, rssi: n.rssi }));
    sel.appendChild(o);
  });
  const manual = document.createElement("option");
  manual.value = "__manual__";
  manual.textContent = W("hub.wifi.other-type-the-network-name");
  sel.appendChild(manual);
  const ap = document.createElement("option");
  ap.value = "__ap__";
  ap.textContent = W("hub.join.no-wi-fi-run-on-the-orb-s-own-ap");
  sel.appendChild(ap);
  if (nets.some((n) => n.ssid === prev)) sel.value = prev;
  else if (nets.length) sel.selectedIndex = 0;
  else sel.value = "__manual__";
  applySsidChoice();
}

// applySsidChoice draws the consequences of the dropdown's current answer:
// the typed box only under "Other", the one-line AP door only under AP mode.
function applySsidChoice() {
  const v = $("#sp-ssid").value;
  $("#sp-manual").hidden = v !== "__manual__";
  const msg = $("#wj-apmsg");
  msg.hidden = v !== "__ap__";
  if (v === "__ap__") {
    msg.textContent = (provApSsid ? W("hub.join.the-orb-answers-on-its-own-open", { provapssid: provApSsid }) : W("hub.join.the-orb-answers-on-its-own-open-2"));
  }
}
$("#sp-ssid").onchange = applySsidChoice;

// ---- where the orb lives: the join form's home -----------------------------------
// The orb takes its zone from its home location (owner ruling 2026-11-01), so the join
// asks where the orb is, never which zone. Two sources only propose a point: a city
// from the same web/cities.json the Orb face's Home search reads (homeCityList and
// homeFind, tabs.js), or this browser's location; typed coordinates work too. Nothing
// is previewed here, because the orb is not on the LAN yet: setJoinHome posts the
// point once it is, and the orb names the place and the zone itself.
function joinWhereShow(msg) {
  $("#sp-where").value = joinHome ? (joinHome.place || joinHome.lat + ", " + joinHome.lon) : "";
  $("#sp-wherestate").textContent = msg || ((joinHome ? W("hub.join.home-place-the-orb-takes-its-time", { place: joinHome.place || W("hub.join.these-coordinates") }) : W("hub.page.the-clock-s-time-zone-comes-from")));
}

function joinWhereHits(list) {
  const box = $("#sp-hits");
  box.innerHTML = "";
  box.hidden = !list.length;
  for (const c of list) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "tzrow";
    b.setAttribute("role", "option");
    b.textContent = cityLabel(c);
    b.onclick = () => { joinHome = { lat: c[2], lon: c[3], place: cityLabel(c), name: c[0] }; joinWhereHits([]); joinWhereShow(); };
    box.appendChild(b);
  }
}

$("#sp-where").addEventListener("input", async function () {
  joinHome = null;                                   // an edit unsets the old pick
  const v = this.value.trim();
  if (v.length < 2 || /^[-+\d.,\s]+$/.test(v)) { joinWhereHits([]); return; }
  try { await homeCityList(); } catch (e) { $("#sp-wherestate").textContent = e.message; return; }
  if (this.value.trim() === v) joinWhereHits(homeFind(v));
});

$("#sp-where").addEventListener("keydown", function (ev) {
  if (ev.key === "Escape") { joinWhereHits([]); return; }
  if (ev.key !== "Enter") return;
  ev.preventDefault();
  const m = this.value.trim().match(HOME_COORDS);
  if (m && Math.abs(+m[1]) <= 90 && Math.abs(+m[2]) <= 180) {
    joinHome = { lat: +m[1], lon: +m[2], place: "" };
    joinWhereHits([]);
    joinWhereShow();
    return;
  }
  const first = $("#sp-hits").firstChild;
  if (first) first.click();
  else $("#sp-wherestate").textContent = W("hub.join.no-city-by-that-name-in-the-orb-s");
});

$("#sp-loc").onclick = () => {
  if (!navigator.geolocation || !window.isSecureContext) {
    joinWhereShow(W("hub.join.this-browser-will-only-share-its"));
    return;
  }
  $("#sp-wherestate").textContent = W("hub.loc.asking-this-browser-where-it-is");
  navigator.geolocation.getCurrentPosition((p) => {
    joinHome = { lat: +p.coords.latitude.toFixed(4), lon: +p.coords.longitude.toFixed(4), place: "" };
    joinWhereShow(W("hub.join.home-this-browser-s-location-lat-lon", { lat: joinHome.lat, lon: joinHome.lon }));
  }, (e) => {
    joinWhereShow(W("hub.join.the-browser-did-not-say-message", { message: e.message || "denied" }));
  }, { enableHighAccuracy: false, timeout: 15000, maximumAge: 600000 });
};

// setJoinHome stores the join's home on the orb the moment it answers on the LAN, before
// the seed: the seed reboots the board, and the clock should come up on its own zone. The
// orb places the point itself (its own city list names it and picks the zone), so only
// the point travels. A refusal is reported and the seed still runs; the Orb face's Home
// sets it later. Answers the sentence the done panel shows.
// setJoinName sends the name the setup form carries (owner 2026-11-30), the same road as the home:
// the orb's POST /api/v1/name through this hub, now that it is paired. Blank sends nothing and
// says nothing (the orb keeps orb-XXXXXX); a refusal is said, never fatal: the seed goes on.
async function setJoinName(ip) {
  const name = ($("#sp-name").value || "").trim();
  if (!name) return "";
  let last = null;
  for (let i = 0; i < 3; i++) {
    try {
      const d = await readDeviceJSON(await hubFetch("/orb/" + encodeURIComponent(ip) + "/api/v1/name", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name }),
      }));
      return W("hub.join.named-name", { name: (d && d.name) || name });
    } catch (e) {
      last = e;
      await new Promise((r) => setTimeout(r, 2000));
    }
  }
  return W("hub.join.the-orb-did-not-take-its-name-last", { last: last && last.message });
}

// v1.9.16 bench step 1: the home write met "orb busy: another transfer is on its lane" (a
// transfer of this hub's own to the same orb), gave up after three quick tries, and the step
// still ticked. A busy lane is a wait, not the orb's answer: it is ridden out for up to
// joinHomeBusyMs, while any other failure still gets three tries. The answer says how the
// step ended, so the row ticks only for a home the orb stored.
const joinHomeBusyMs = 180000;
const joinHomeLaneBusy = "hub.refuse.proxy-orb-busy";

async function setJoinHome(ip) {
  if (!joinHome) return { state: "skipped", line: W("hub.join.no-home-set-the-clock-runs-on-utc") };
  let last = null, tries = 0;
  const t0 = Date.now();
  for (;;) {
    try {
      const d = await readDeviceJSON(await hubFetch("/orb/" + encodeURIComponent(ip) + "/api/v1/home", {
        method: "POST", headers: { "Content-Type": "application/json" },
        // a picked town keeps its own name: the orb's table names only the big cities
        body: JSON.stringify(joinHome.name ? { lat: joinHome.lat, lon: joinHome.lon, place: joinHome.name } : { lat: joinHome.lat, lon: joinHome.lon }),
      }));
      if (!d || !d.home || !d.home.set) throw new Error(W("hub.join.the-orb-did-not-store-it"));
      return { state: "done", line: W("hub.join.home-place-clock-on-zonelabel", { place: d.home.place, zonelabel: d.zone_label || d.tz }) };
    } catch (e) {
      last = e;
      const busy = !!(e && e.code === joinHomeLaneBusy);
      if (!busy) tries++;
      if (tries >= 3 || Date.now() - t0 >= joinHomeBusyMs) break;
      if (busy && journey) journey.note(W("hub.join.home-waits-for-a-transfer"));
      await new Promise((r) => setTimeout(r, busy ? 3000 : 2000));
    }
  }
  return { state: "failed", line: W("hub.join.the-orb-did-not-take-its-home-last", { last: last && last.message }) };
}

// The join dialog's own doors, wired here rather than inline: Cancel abandons
// this orb to its open AP — reachable at 192.168.4.1 from any device that
// joins it — and the next flash reopens this same frame for it or for any
// other. The boot wait keeps its exits through the backdrop and Escape.
$("#wj-cancel").onclick = closeJoinDialog;

// ---- the wizard's doors -----------------------------------------------------------------
// The foot carries the two standing exits on every step, as the site's /setup does: "Start over"
// ends this setup and hands back the door that begins one, "I'm done" is today's Cancel through
// today's door, so the seed guard still outranks it and a seed crossing the room is never walked
// out of. #wj-cancel keeps its id because every route that closes this dialog names it.
$("#wj-startover").onclick = async () => {
  if (seedGuard()) return;
  const stop = $("#ob-cancel");
  if (!stop.hidden && !stop.disabled) {
    // Bytes in the air: stopping is allowed, but it is said as what it costs.
    if (!await askConfirm({ title: W("hub.setup.start-over"), body: W("hub.setup.start-over-flashing"),
      detail: W("hub.setup.install-intro"), yes: W("hub.setup.stop-and-start-over"),
      no: W("hub.setup.keep-installing") })) return;
    stop.click();
  }
  closeJoinDialog();
  fpHide();
  pullFound();
  openNewOrbDialog();
};
// The Connect step's one door: a cable is on, so write the firmware and let the flow walk from
// its Install step. A board nobody flashed is a board with no steps to take.
$("#wj-reflash").onclick = () => {
  if (seedGuard()) return;
  closeJoinDialog();
  fpHide();
  cableFlash(true);
};

// joinRun is where the wizard stops asking and the hub's own list takes over: the Done step, and
// today's run against the address the watch named. The order the run keeps (the pair over the
// cable, the home, the name, then the clock and its face) is joinDone's and the hub's, not this
// door's.
function joinRun() {
  if (!joinReady) {
    // Nothing answered on the LAN, so there is no address to run against: the press belongs on
    // the step that gets one.
    setupGo("wifi");
    $("#ob-watch").textContent = W("hub.join.pick-a-network-and-connect-again-the");
    return;
  }
  // The run happens once per setup: a second press, or a door reached again, is the same run.
  if (joinRan) { joinBackToRun(); return; }
  joinRan = true;
  setupGo("done");
  joinDone(joinReady.ip, joinReady.st);
}

// The Wi-Fi step's skip, for the board the watch found on the LAN already: it says the radio was
// left alone and walks on to the two optional questions. The run those lead to still pairs, sets
// the home and seeds — the skip is about credentials, not about the setup.
$("#wj-skipwifi").onclick = () => {
  if (!joinReady) return;
  joinWritten = true;
  $("#ob-watch").textContent += " " + W("hub.setup.wifi-skipped");
  // A finished setup's "Change network" skipped back is the run it was, not two more questions.
  if (joinRan) { joinBackToRun(); return; }
  setupGo("location");
};
// Location (optional): Continue keeps the answer and asks the next question, and refuses only an
// owner who meant to answer and typed nothing — the clock's zone comes from the home, so that is
// worth saying before the run says it. "Not now" walks on with no home, and setJoinHome is the
// line that reports it.
$("#wj-loccont").onclick = () => {
  if (!joinHome) { joinWhereShow(W("hub.setup.no-home")); return; }
  setupGo("name");
};
$("#wj-locskip").onclick = () => setupGo("name");
// Name (optional): both doors run. Blank keeps the name made from the serial, which the orb's own
// settings can change later.
$("#wj-namecont").onclick = joinRun;
$("#wj-nameskip").onclick = joinRun;
$("#wj-mask").addEventListener("click", (e) => { if (scrimClick(e, $("#wj-mask"))) closeJoinDialog(); });
document.addEventListener("keydown", (e) => {
  // Escape from inside a field (closing a field's suggestions, or a reflex mid-typing) does not
  // throw away a half-filled setup; from anywhere else in the dialog it still closes it.
  if (e.key === "Escape" && !$("#wj-mask").hidden && !(e.target instanceof HTMLInputElement)) closeJoinDialog();
});

// seedGuard answers the one question every exit from the provisioning window now asks: is a
// join-time seed still crossing the room. closeJoinDialog is the single door all three exits
// (Cancel, backdrop, Escape) go through, so one check there covers every way out. While the
// guard stands it flashes the watch line instead of closing, so the operator sees why the
// dialog will not dismiss rather than thinking the button is dead.
function seedGuard() {
  if (!seedBusy) return false;
  const w = $("#ob-watch");
  if (w) w.textContent = W("hub.join.finishing-the-seed-first-the-hub-is");
  return true;
}

// showWhereRow is one lever, pulled by joinLock. The home row is a join field
// like the other two: a row that hid itself whenever the scan came back empty
// is how this form once read as "the picker is dead".
function showWhereRow(on) { $("#sp-whererow").hidden = !on; $("#sp-namerow").hidden = !on; }

$("#sp-go").onclick = async () => {
  const jlog = $("#sp-log");
  jlog.hidden = false;
  const picked = $("#sp-ssid").value;
  if (picked === "__ap__") { applySsidChoice(); return; } // the option's own line is the answer
  const ssid = (picked === "__manual__" ? $("#sp-manual").value.trim() : picked).trim();
  if (!ssid) { jlog.textContent = W("hub.join.pick-a-network-or-type-its-name"); return; }
  if (!provPort) { jlog.textContent = W("hub.join.no-bound-serial-port-flash-first"); return; }
  // No home gate here: the home is the Location step's question, the next one after this write
  // lands. Sending the owner there before the write and back here after it is how v1.9.15 asked
  // Wi-Fi and the name twice (owner report, 2026-11-30); the run still says when no home was set.
  const go = $("#sp-go");
  go.disabled = true;
  joinWritten = true;                       // a LAN answer from here is this write landing
  jlog.textContent = "";
  journeyAt("join");
  let confirm = null;
  try {
    await streamPost("/api/provision", { port: provPort, ssid, pass: $("#sp-pass").value }, (ev) => {
      if (ev.log) watchLog(said(ev, "log"));
      else if (ev.error) jlog.textContent += (W("hub.join.error-error", { error: said(ev) }) + "\n");
      else if (ev.result) {
        const n = ev.result;
        if (n.ack && n.ip) {
          jlog.textContent += (W("hub.join.accepted-ssid-joined-lease-ip-read", { ssid: ssid, ip: n.ip }) + "\n");
        } else {
          jlog.textContent += (n.ack ? (W("hub.join.accepted-ssid-the-hub-read-no-lease", { ssid: ssid }) + "\n") : (W("hub.join.no-prov-ack-for-ssid-check-the", { ssid: ssid }) + "\n"));
        }
        if (n.ack) {
          // confirm the USB lease, else re-probe the LAN; a lease read is the orb's word that it
          // joined, so a confirm that misses it (a reboot onto the network) looks again
          joinConfirm = n.ip ? 2 : 0;
          confirm = streamWatch(watchGen, provPort, provMac, true, n.ip || "");
        } else journeyAt("choose");
      }
      jlog.scrollTop = jlog.scrollHeight;
    });
    // Connect stays pressed until the hub says where the board is: a second press while the
    // confirm runs would write the same answer twice.
    if (confirm) await confirm;
  } finally {
    joinConfirm = 0;
    go.disabled = false;
  }
};

// ---- passphrase reveal ---------------------------------------------------------
// The join form's whole failure mode is one mistyped character, and the one that
// costs a re-provision is the one nobody can see.
for (const pair of [["#sp-pass", "#sp-pass-show"], ["#mn-wifi-pass", "#mn-wifi-pass-show"]]) {
  const inp = $(pair[0]), btn = $(pair[1]);
  if (!inp || !btn) continue;
  btn.onclick = () => {
    const show = inp.type === "password";
    inp.type = show ? "text" : "password";
    btn.textContent = show ? "hide" : "show";
    btn.setAttribute("aria-label", W(show ? "hub.page.hide-the-passphrase" : "hub.page.show-the-passphrase"));
    inp.focus();
  };
}

async function postOrb(ip, path, body, out) {
  out.hidden = false; out.textContent = W("hub.wifi.post-path", { path: path });
  try {
    const r = await hubFetch("/orb/" + ip + path, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    out.textContent += "\n\u2190 " + (await r.text());
  } catch (e) { out.textContent += "\n\u2717 " + e.message; }
}

// ---- discovered orbs --------------------------------------------------------------
//
// The hub listens for _orb._tcp check-ins and the hub alone: the page reads a server-side
// list and never touches 5353, because a browser cannot and a page must not pick its own
// targets. The list arrives pushed. /api/orbs/stream answers the moment the page opens and
// again whenever a check-in changes what the card says, so a row lands within a round-trip of
// the orb announcing itself instead of at the next tick of a timer, and there is no button to
// press for a fact the hub already has. A frame body is the same envelope GET /api/orbs
// answers, and applyFound renders either one: nothing on this card renders a row by a second
// path.
//
// What the list may not do is make any of them reachable. Choosing a row fills the IP box the
// operator then loads, so the click that authorises a dial stays a human one, exactly as it
// was when the only way to get an address was to type it.
//
// Rows are built with createElement/textContent, never interpolated markup: an instance name
// and a fw stamp arrive over UDP from a device on the LAN, which is the same trust level as a
// theme name off an SD card, and the same rule applies.

// foundRows keys the DOM by mac, which is the row's identity in the hub's own terms: an orb
// that took a new lease patches the same <li> rather than trading places with itself, and a
// row nobody announced any more is removed rather than left to age on screen.
const foundRows = new Map();
let refusedTail = "";
let orbAbort = null;
let orbBytesAt = 0;

// applyFound renders one snapshot of the card, from a stream frame or from the GET pull
// underneath it. Rows already on screen are patched in place, so a check-in cannot steal
// focus, wipe a half-typed name, or scroll a list the operator is reading.
function applyFound(d) {
  const list = $("#mn-find"), state = $("#mn-find-state");
  const raw = Array.isArray(d.orbs) ? d.orbs : [];
  const orbs = raw.filter((o) => !isBlankRow(o));
  // A board the hub can see on a lead and cannot prove is an orb is not a card, and
  // it is not nothing either. "None on a cable" while one sits there is the sentence
  // that sends an operator to wiggle the wire instead of reading the row's refusal.
  const unproven = raw.filter((o) => isBlankRow(o) && o && o.onCable).length;
  $("#mn-empty").hidden = orbs.length !== 0;
  const fresh = orbs.filter((o) => o.update === true).length;
  if (fresh) $("#mn-find-note").textContent = W("hub.fleet.fresh-orb-s-carry-older-firmware", { fresh: fresh });
  const live = new Set();
  for (const o of orbs) {
    // Keyed on the roster key, not the mac: a cable the host cannot attribute has no
    // mac, and two of them must not fight over one <li>.
    const k = o.key || o.mac;
    live.add(k);
    let li = foundRows.get(k);
    if (!li) {
      li = foundRow(o);
      foundRows.set(k, li);
      // Above the refusal tail, which is not a row and is rebuilt wholesale; below the
      // rows already there, which stay exactly where the operator left them.
      const tail = list.querySelector("li.refused");
      if (tail) list.insertBefore(li, tail); else list.appendChild(li);
    }
    paintFound(li, o);
  }
  for (const entry of foundRows) {
    if (!live.has(entry[0])) {
      // The row left the hub's view — forgotten, aged out, or never a board at all — so
      // the dialog has no subject left to act on and closes with it.
      if (entry[1] === fjRow) closeForgetDialog();
      entry[1].remove(); foundRows.delete(entry[0]);
    }
  }
  drawRefused(list, (d.refused || []).slice(-3).reverse());

  // The header describes what the list is a view of. A deaf mDNS listener no longer
  // empties it: rows on cables are as real as rows from packets, and the old card that
  // cleared itself on a bind failure is the bug the merge exists to fix.
  const beat = W("hub.fleet.check-ins-every-checkins-s", { checkins: d.checkinS || 60 });
  const onCable = orbs.filter((o) => o.onCable).length;
  const lanN = orbs.filter((o) => (o.via || []).indexOf("lan") >= 0).length;
  const parts = [];
  if (lanN) parts.push(W("hub.fleet.lann-by-lan", { lann: lanN }));
  if (onCable) parts.push(W("hub.fleet.oncable-on-cable", { oncable: onCable }));
  const head = !d.listening ? W("hub.fleet.no-lan-listener-error", { error: d.error || W("hub.fleet.unknown-reason") })
    : orbs.length ? (parts.length ? W("hub.fleet.n-orbs-parts-beat", { n: orbs.length, parts: parts.join(" + "), beat: beat })
      : W("hub.fleet.n-orbs-beat", { n: orbs.length, beat: beat }))
    : unproven ? W("hub.fleet.n-boards-on-a-cable-silent", { n: unproven })
    : W("hub.fleet.no-orb-seen-none-announced-and-none");
  state.textContent = head + (d.cableError ? "  \u00b7  " + W("hub.fleet.port-list-failed-error", { error: d.cableError }) : "");
}

// drawRefused replaces the refused tail, and only when its content moved. Those lines are the
// hub explaining why a packet did not become a row, and rebuilding them under an operator who
// was reading one is the mistake the old timer made to the rows.
function drawRefused(list, tail) {
  const sig = tail.map((f) => (f.name || "") + "|" + f.reason).join(";");
  if (sig === refusedTail) return;
  refusedTail = sig;
  for (const li of Array.prototype.slice.call(list.querySelectorAll("li.refused"))) li.remove();
  for (const f of tail) {
    const li = document.createElement("li");
    li.className = "found refused";
    li.textContent = W("hub.fleet.refused-name-reason", { name: f.name || W("hub.fleet.a-packet"), reason: refusalWords(f.reason) });
    list.appendChild(li);
  }
}

// pullFound is the one place this card asks, and it asks once: after a rename lands or a
// Forget, where the change came from the page itself and the hub has no reason to announce
// it. It is not a poll and it is not a button coming back — it is a write reading its result.
async function pullFound() {
  const state = $("#mn-find-state");
  try {
    applyFound(await getJSON("/api/orbs"));
  } catch (e) {
    state.textContent = W("hub.fleet.discovery-unread-message", { message: e.message });
  }
}


// watchOrbs holds the pushed card open, and reconnects: on loss after a beat, and on silence
// through the watchdog below. Silence matters because a hub that went away mid-connection —
// upgraded, rebooted, a laptop asleep — can leave the socket open with nothing ever arriving,
// and a card that keeps showing last night's fleet is worse than one that admits it stopped
// talking to the hub.
async function watchOrbs() {
  const ctrl = new AbortController();
  orbAbort = ctrl;
  const state = $("#mn-find-state");
  try {
    const r = await fetch("/api/orbs/stream", {
      signal: ctrl.signal, headers: { Accept: "application/x-ndjson" },
    });
    if (!r.ok || !r.body) throw new Error(W("hub.pair.http-status", { status: r.status }));
    const rd = r.body.getReader(), dec = new TextDecoder();
    let buf = "";
    for (;;) {
      const got = await rd.read();
      if (got.done) break;
      orbBytesAt = Date.now();
      buf += dec.decode(got.value, { stream: true });
      let nl;
      while ((nl = buf.indexOf("\n")) >= 0) {
        const line = buf.slice(0, nl).trim();
        buf = buf.slice(nl + 1);
        if (!line || line.charAt(0) === ":") continue;
        let j;
        try { j = JSON.parse(line); } catch (e) { continue; }
        if (!j.ok) { state.textContent = "\u2717 " + (said(j) || W("hub.fleet.the-hub-refused-the-stream")); continue; }
        applyFound(j.data);
      }
    }
  } catch (e) {
    if (!ctrl.signal.aborted) {
      // A lost stream is not a quiet LAN: the hub itself went away, and with it every
      // fact this card renders — packets and cable sightings alike. Clear the rows
      // rather than leaving last night's bench on screen, which is what the pin on
      // foundRows.clear() below guards.
      for (const entry of foundRows) entry[1].remove();
      foundRows.clear();
      // Every fact this card renders came off that stream, including the one the forget
      // dialog is acting on. A dialog over a fleet it can no longer see is a button with
      // no hub behind it, so it goes with the rows.
      closeForgetDialog();
      state.textContent = W("hub.fleet.discovery-stream-lost-message", { message: e.message });
    }
  }
  if (orbAbort === ctrl) {
    orbAbort = null;
    setTimeout(watchOrbs, 3000);
  }
}

// The watchdog. The hub's keepalive is 25 s, so three beats of no bytes at all is a dead pipe
// rather than a quiet LAN. Aborting is the reconnect: the read above rejects, the catch stays
// quiet because this side asked for it, and the tail reopens the stream.
setInterval(() => {
  if (!orbAbort || !orbBytesAt) return;
  if (Date.now() - orbBytesAt < 90000) return;
  $("#mn-find-state").textContent = W("hub.fleet.discovery-stream-went-quiet");
  orbAbort.abort();
}, 10000);

// foundRow builds one row's shell; paintFound writes onto it. The split is the point: the
// controls are wired to the row's mac rather than to a snapshot of the packet, so a frame
// that lands while the operator is reading the list cannot strand a handler on a stale
// address, and the patch has somewhere to put a new age without rebuilding the row under
// the eyes of whoever is on the page.
function foundRow(o) {
  const li = document.createElement("li");
  li.className = "found";
  li.dataset.key = o.key || o.mac;
  li.dataset.mac = o.mac || "";

  // The tile IS the door, so the tile carries the name and the hover. The button holds the
  // title line and is what a keyboard reaches; the row's own click listener below is what
  // makes a press anywhere on the tile open the orb.
  const label = document.createElement("button");
  label.className = "ghost found-pick";
  const title = document.createElement("span");
  title.className = "found-name";
  const upd = document.createElement("span");
  upd.className = "tag update"; upd.textContent = "update"; upd.hidden = true;
  upd.title = W("hub.fleet.this-hub-carries-newer-firmware-than");
  label.append(title, upd);

  // What the board is, in one muted line under the name: where to reach it, its mac,
  // what it runs, how fresh the fact is, and the exceptions that change what a press
  // does. Where the hub LEARNED each field is deliberately absent: the tile answers
  // the operator's question, it does not audit itself.
  const detail = document.createElement("span");
  detail.className = "found-detail";

  const badge = document.createElement("span");
  badge.className = "found-status";

  // There is no name field on a tile. The board owns its word: a rename goes onto the
  // device, and the hub only keeps a copy of what the device agreed to. The editing door
  // is the orb's own network page, and a box here could only repeat the title above it.

  // The tile is the door, so the row takes the press wherever it lands inside it. A click
  // on one of the row's own controls is that control's and does not open anything, and the
  // title button above stays the keyboard handle for the same action. The paint writes
  // li._open with the address of the frame that produced it, so a row that has not been
  // painted yet has no door to open and says so by doing nothing.
  li.addEventListener("click", (e) => {
    if (e.target.closest("button")) return;
    // A drag that ends inside the tile arrives here as a click too, and an operator who
    // just selected a MAC to copy it did not press the door.
    const sel = document.getSelection && document.getSelection();
    if (sel && String(sel).length) return;
    if (li._open) li._open();
  });

  const forget = document.createElement("button");
  forget.className = "ghost"; forget.textContent = W("hub.page.forget");
  // Forget is the one removal this list offers: the hub remembers every board it has
  // seen and never needs a press to add one. The press never answers with a browser
  // popup — it opens the page's own forget dialog, which says what the hub will accept
  // for THIS row and carries the action. Dropping a row costs the name the operator
  // chose and revokes any address the hub was willing to dial, so the dialog names both
  // before the press, and a row the hub will rebuild says that instead of a button.
  forget.onclick = () => {
    if (forget.disabled) return;   // the hub said no; the row's own line says what to do
    openForgetDialog(li);
  };

  // A cable the host cannot attribute is a row with a tty and nothing else, and the one
  // action that changes that is the probe: it costs a reboot, so the hub offers it here
  // and pays for it on the Onboard card, where the port is already the thing under test.
  const identify = document.createElement("button");
  identify.className = "ghost"; identify.textContent = W("hub.fleet.identify"); identify.hidden = true;
  identify.title = W("hub.fleet.open-this-board-and-read-the-chip");
  identify.onclick = () => {
    openOrbByIP(o.ip || "", o.mac, o);
  };

  const ident = document.createElement("span");
  ident.className = "row";
  // The Forget refusal, spelled out on the row whenever the button is dead. Created here
  // and filled by the paint, so a row that has not been annotated yet shows the reason
  // rather than a mystery.
  const fwhy = document.createElement("span");
  fwhy.className = "fwhy"; fwhy.hidden = true;
  ident.append(forget, identify, fwhy);
  li.append(label, detail, badge, ident);
  li._label = label; li._badge = badge; li._title = title; li._detail = detail;
  li._update = upd;
  li._forget = forget; li._identify = identify; li._fwhy = fwhy;
  return li;
}

// statusBadge spells the one verdict the tile makes about the present tense: is
// this board reachable right now, by the hub's own accounting. It deliberately says
// nothing about WHERE the hub's facts came from — announce, dial, console or cable
// descriptor are the hub's business, not the operator's, and the row that recited
// them was the tile arguing its provenance instead of answering the one question a
// fleet list is for. The port rides along on a lead row because it names where the
// cable actions run, which is an action, not a source.
function statusBadge(o) {
  // A factory reset the orb confirmed through this hub: it is its own setup hotspot now,
  // not on this network (bench v1.9.16c, M7).
  if (o.reset === true && !o.onCable) return W("hub.fleet.reset-needs-setup");
  if (o.connected !== true) {
    if (o.onCable) {
      const where = o.ports && o.ports.length ? " (" + o.ports.join(", ") + ")" : "";
      return W("hub.fleet.on-cable-where", { where: where });
    }
    return o.reachable === "unknown" ? W("hub.fleet.asking") : W("hub.fleet.not-answering");
  }
  if (o.onCable && (!Array.isArray(o.via) || o.via.indexOf("lan") < 0)) {
    const where = o.ports && o.ports.length ? " (" + o.ports.join(", ") + ")" : "";
    return W("hub.fleet.on-cable-where", { where: where });
  }
  return W("hub.fleet.connected");
}

// paintFound writes what the hub currently believes onto a row that already exists. It runs on
// every frame, so it patches text rather than rebuilding the row: a rebuild would drop the
// focus of whoever has a tile's title button under the cursor, and a frame whose address moved
// cannot be allowed to leave the old one behind in the confirm text.
function paintFound(li, o) {
  const label = li._label;
  // The open manage card reads its amber Update badge off current.row, and
  // that object is a snapshot of the frame the card was opened from. Without
  // this resync a pushed fold — a re-announce, a sweep answer, or the note the
  // update handler writes itself — repaints the tile and leaves the card below
  // it holding the stale frame: the board came back on the new firmware and
  // the card still promises the update it just took. When this frame is the
  // open board's, the card adopts it.
  if (current.mac && o.mac && o.mac === current.mac) {
    const wasWaiting = orbWakeTmr !== 0 && current.ip === o.ip;
    current.row = o;
    current.ip = o.ip || current.ip;
    // bench round 2: the cable is live news too. A lead plugged in after the card opened is the
    // Wi-Fi panel's USB route and the reset button's door now, not after a reload.
    current.port = (Array.isArray(o.ports) && o.ports[0]) || "";
    // Adopt a name this frame carries — it came from the board, so it outranks
    // an address, and it is the cheapest word that the board is answering again.
    // The name input below is left alone: unsaved typing is the operator's.
    if (o.name) current.name = o.name;
    paintOrbHead();
    gateFwButtons();
    // The stream says this board is answering again. If the open card is sitting
    // in its wake-wait for the same address, do not let the operator watch a
    // five-second timer for a fact the packet just proved: re-dial now.
    if (wasWaiting && o.connected === true) { stopOrbWake(); loadOrb(true); }
  }
  const softAP = !!o.provisioning && String(o.ip).indexOf("192.168.4.") === 0;
  const shown = o.name || o.instance || o.mac || o.key || "?";
  const addr = (o.ip ? W("hub.fleet.ip-port", { ip: o.ip, port: o.port }) : W("hub.fleet.no-address"));
  li.dataset.mac = o.mac || "";
  li._port = (o.ports && o.ports.length) ? o.ports[0] : "";
  // Every text write on this row is conditional. The frame arrives on whichever packet
  // moved, which for a fleet at rest means every row is repainted with the words it already
  // carried, and a textContent assignment kills a text selection wherever it lands. An
  // operator copying a MAC out of a tile to paste it somewhere should be able to finish the
  // copy before the next advertisement wipes it.
  if (li._shown !== shown) {
    li._shown = shown;
    li._title.textContent = shown;
  }
  const detailText = [addr, (o.mac ? W("hub.orb.mac-mac", { mac: o.mac }) : W("hub.fleet.no-mac")), (o.fw ? W("hub.fleet.fw-fw", { fw: o.fw }) : ""),
    typeof o.ageS === "number" ? o.ageS + "s" : "",
    // Only the exceptions ride this line. The orb's own TXT state is "normal" whenever it
    // is not provisioning (main/net/orb_mdns.c sends one or the other), so a token every
    // row carries is noise; provisioning, a contested address and a shared name are the
    // three that change what a press on this tile does. Whether the hub's word for the
    // address came from a packet, a dial or a cable is not on this list at all and not
    // on the tile anywhere: it is the hub's accounting, and the operator's one question
    // is answered by the status badge above it.
    o.state && o.state !== "normal" ? o.state.toUpperCase() : "",
    (o.contended ? W("hub.fleet.contested") : ""),
    (o.shared ? W("hub.fleet.shared-name") : "")].filter(Boolean).join("  \u00b7  ");
  if (li._detailText !== detailText) {
    li._detailText = detailText;
    li._detail.textContent = detailText;
  }
  const statusText = statusBadge(o);
  if (li._statusText !== statusText) {
    li._statusText = statusText;
    li._badge.textContent = statusText;
    li._badge.classList.toggle("ok", o.connected === true);
    li._badge.classList.toggle("bad", o.connected !== true && o.reachable !== "unknown");
  }
  // The verdict is the hub’s, and read fail-closed like Forget’s: the field is
  // pinned non-omitempty server-side precisely so an absent one means no.
  li._update.hidden = o.update !== true;
  // Four separate reasons a row cannot be dialed, and the button says which one it is rather
  // than letting a click discover it: the board has no address at all, its address is a SoftAP
  // the hub cannot route to, two boards both claim it, or it was never allowed.
  label.disabled = !!o.contended;   // a cable row opens too: its cable doors are the manage state
  // The tile is the click target, so the row itself carries whether a press does anything.
  li.classList.toggle("noclick", !!o.contended);
  // the refusal in the hub's words when the row carries them (refusalSaid), the pairing refusal's
  // one sentence when it is a pairing refusal (refusalWords, v1.9.2 §9), else as sent
  const refusal = refusalWords((o.refusalSaid && said(o.refusalSaid)) || o.refusal || "");
  label.title = !o.ip ? (refusal || W("hub.fleet.opens-over-the-cable-it-is-on"))
    : softAP ? W("hub.fleet.reachable-only-from-its-own-network")
    : o.contended ? W("hub.fleet.two-boards-both-announce-this")
    : (refusal || ((o.dialable ? W("hub.fleet.already-an-address-this-hub-dials") : W("hub.fleet.fills-the-orb-ip-box-the-hub-dials"))));
  // The frame carries the address, so the row's door is rewritten with it: a handler left
  // on the snapshot the row was built from dials whatever lease the board held then.
  li._open = () => { openOrbByIP(o.ip || "", o.mac, o); };
  label.onclick = () => { li._open(); };
  // Identity is what the naming controls key on. A cable with no mac has no row anywhere to
  // write a name against, so the Forget control goes dark and the Identify button takes its
  // place; the tile stays a tile.
  const nameable = !!o.mac;
  // Forget is disabled on its own axis: a row can have a mac and still be one the hub
  // will rebuild, and the reason has to be readable without a click that does nothing.
  //
  // The test is "literally true", not "not false". The verdict is the hub's answer, and a
  // hub that did not answer is not a hub that said yes: an old build, a truncated frame or
  // a row shape this page has never seen all read as an absent field, and reading those as
  // permission is how a gate ends up guarding nothing. Fail closed, and say that is what
  // happened, so a silent field is a visible state rather than a live button.
  const forget = li._forget;
  const why = (o.forgetSaid && said(o.forgetSaid)) || (typeof o.forgetWhy === "string" ? o.forgetWhy : "");
  const forgettable = nameable && o.forgettable === true;
  const liveForget = nameable && o.liveForget === true;
  li._forgettable = forgettable;
  li._liveForget = liveForget;
  li._livePort = typeof o.livePort === "string" ? o.livePort : "";
  li._forgetWhy = why;
  // A forgettable row drops itself from the dialog's drop body; a refused row opens the
  // body that says why. Only a row with neither — no mac, or a hub that sent no verdict
  // at all — is a dead button, and it says that too.
  forget.disabled = !(forgettable || liveForget);
  forget.title = !nameable ? W("hub.fleet.nothing-to-remove-yet-this-orb-hasn")
    : forgettable ? W("hub.fleet.remove-this-orb-from-the-list")
    : liveForget ? ((li._livePort ? W("hub.fleet.this-orb-is-plugged-in-so-choose") : W("hub.fleet.this-orb-is-still-connected-so-it")))
    : (why || W("hub.fleet.this-orb-can-t-be-removed-right-now"));
  // The reason goes on the row as well as in the title. A greyed button with no text is a
  // fault to diagnose rather than a rule to learn, and the operator should not have to
  // hover every row to find out which of the three facts is holding the button back.
  const fwhy = li._fwhy;
  fwhy.hidden = forgettable || liveForget || !nameable;
  fwhy.textContent = !nameable ? W("hub.fleet.nothing-to-remove-yet-this-orb-hasn")
    : (forgettable || liveForget) ? ""
    : (why || W("hub.fleet.this-orb-can-t-be-removed-right-now-2"));
  li._identify.hidden = o.identity !== "unknown";
  li._ip = o.ip;
  // The dialog reads its row, so the row's new verdict is the dialog's new body. This is
  // the whole of the unplug fix: a board that left the lead while its dialog was open
  // loses the cable endings on the frame that noticed, rather than keeping a promise
  // about a port the hub no longer holds.
  if (fjRow === li && !fjBusy) paintForgetDialog();
}


// ---- themes -----------------------------------------------------------------
// Everything here posts to a /api/theme/* endpoint; none of it builds a device URL.
// The one place the device theme API is spoken is internal/orbnet/themes.go on the
// server, which is what keeps the FORMAT-2 contract — address a theme by the id the orb
// issued for it — in one file instead of in six buttons.
let themeIP = "";
// The Themes face draws one app's rows at a time. Under D37 the chooser is the
// LEDGER's answer, not the listing's: an app that can take themes gets a pane the
// moment it is installed and enabled, whether or not the card holds one yet.
// themeAppsRows carries that enumeration; themeRowsAll carries the rows currently
// on the card. themeSub is the tab the operator pressed, "" until they press one
// (themeFaceScope then answers for them). tabs.js resets the face through
// themeFaceReset so a tab opened for the next board never paints the last board's
// choice of app.
let themeSub = "";
let themeRowsAll = [];
let themeAppsRows = [];
let themeAppsErr = "";
function themeFaceReset() {
  themeSub = ""; themeRowsAll = []; themeAppsRows = []; themeAppsErr = "";
  // A different board means a different card and a different set of containers, so
  // an editor frame left open on the last one would be offering to write themes
  // that this board has never heard of.
  closeThemeEditor();
}

// themeAppTitle labels a pane with the app's own ledger title when the hub sent
// one. The old version mapped three hard-coded slugs and fell through to the raw
// slug, which is how a fourth app would have arrived labelled "thermo"; the
// capability table lives on the device, so its labels come from there too.
function themeAppTitle(a) {
  const row = themeAppsRows.find((x) => x.slug === a);
  if (row && row.title) return row.title;
  return a;
}

// loadThemeApps is D37's inversion: ask the orb which of its apps can hold themes,
// rather than inferring it from the themes already filed there. The two reads it
// composes server-side are the app ledger and the card listing, so an installed,
// enabled, theme-capable app with an empty card still gets a pane.
async function loadThemeApps(ip) {
  themeAppsRows = [];
  themeAppsErr = "";
  try {
    // 45 s, the same daylight the list read gets: this route rides the same lane
    // behind the same cold card walk, and a hub that waits out its 30 s ride must
    // be allowed to report it rather than be aborted mid-wait. See
    // themeListWithRetry for the ordering this preserves.
    const d = await themeGet("/api/theme/apps?ip=" + encodeURIComponent(ip), 45000);
    themeAppsRows = Array.isArray(d.apps) ? d.apps : [];
    themeAppsErr = d.app_error || d.theme_error || "";
  } catch (e) {
    themeAppsErr = orbWaitWords(e);
  }
  if (themeSub && !themeAppsRows.some((a) => a.slug === themeSub)) themeSub = "";
}

// waitRanOut names the one error kind that says nothing about the orb: Chrome's
// AbortSignal.timeout arrives as a TimeoutError whose message reads "signal timed
// out", and it means only that this page stopped listening before the hub
// answered. The call behind it may be succeeding, failing, or still riding the
// lane — which is why a caller that has a witness to follow must follow it after
// one, instead of reporting a refusal it never received.
function waitRanOut(e) {
  return !!(e && (e.name === "TimeoutError" ||
    String((e && e.message) || e).indexOf("signal timed out") >= 0));
}

// orbWaitWords turns a failed hub call into words that name the real failure.
// waitRanOut's error is rewritten into the budget disagreement it actually is;
// every other error already carries the hub's or the device's own sentence, and
// that sentence is what the operator should read.
function orbWaitWords(e) {
  if (waitRanOut(e)) {
    return W("hub.themes.the-hub-was-still-waiting-on-the-orb");
  }
  return String((e && e.message) || e);
}

// themeGet is the GET twin of themePost: same envelope, same error discipline,
// same 20s cap on a hub that accepts a request and then stops answering.
// themeGet is the GET twin of themePost: same envelope, same error discipline,
// same cap on a hub that accepts a request and then stops answering. The cap is
// the caller's to raise, exactly as themePost's is: a route that rides the orb's
// one-lane transport needs the same daylight its hub-side budget promises.
async function themeGet(path, timeoutMs) {
  const opts = { method: "GET" };
  if (typeof AbortSignal !== "undefined" && AbortSignal.timeout) opts.signal = AbortSignal.timeout(timeoutMs || 20000);
  const r = await hubFetch(path, opts);
  const j = await r.json().catch(() => ({}));
  if (!r.ok || j.ok === false) throw new Error(said(j) || (W("hub.pair.http-status", { status: r.status })));
  return j.data;
}

// renderThemeTabs is the app chooser. It draws whenever the orb names at least one
// theme-capable app. Below two it once drew NOTHING — which is how a one-app dial showed
// an unlabelled pile of themes and left its owner unable to say whose themes those were.
// The chooser's job is naming the pane, not offering a choice, so a single app gets a
// single tab that says so; the choice only appears when there is one. A theme-aware app
// with zero themes on the card still gets its pane, showing that empty state and its Edit
// button, because that is the exact moment an author needs the door.
function renderThemeTabs() {
  const nav = $("#mn-themes-tabs");
  if (!nav) return;
  nav.innerHTML = "";
  const head = $("#mn-themes-app");
  const apps = themeAppsRows.slice();
  if (head) {
    const sc = apps.length ? themeFaceScope() : "";
    head.textContent = (sc ? W("hub.themes.themeapptitle-themes", { themeapptitle: themeAppTitle(sc) }) : "");
  }
  if (!apps.length) return;
  apps.sort((x, y) => (x.slug < y.slug ? -1 : 1));
  const mk = (slug, label, on) => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "tab sub" + (on ? " on" : "");
    b.dataset.slug = slug;
    b.textContent = label;
    // the list keeps its height while the other app's rows load, so the page does not
    // shrink, scroll to the top and pull the pill out from under the pointer (owner, 2026-11-04)
    b.onclick = () => themeChooseApp(slug);
    nav.appendChild(b);
  };
  // One themeable app: the pane needs its name and not a press. This branch drew a
  // BUTTON whose only job was to re-read the list already on screen — the second door
  // to one room, and the one thing an operator can never tell from the outside is that
  // pressing it costs a card read and changes nothing. A label says the same true
  // sentence and asks for nothing. The authoring door lives in the toolbar.
  if (apps.length === 1) {
    const n = apps[0].count | 0;
    const lab = document.createElement("span");
    lab.className = "tablabel";
    lab.textContent = (n ? W("hub.themes.themeapptitle-themes-n", { themeapptitle: themeAppTitle(apps[0].slug), n: n }) : W("hub.themes.themeapptitle-themes-none", { themeapptitle: themeAppTitle(apps[0].slug) }));
    lab.title = W("hub.themes.this-orb-s-only-theme-capable-app");
    lab.dataset.slug = apps[0].slug;
    nav.appendChild(lab);
    paintThemeSubBadges();
    paintThemeEvalNotice(nav, apps);
    return;
  }
  // H1 (owner, 2026-11-03): under Themes, each app has its own tab with its own themes and
  // its own editor. There is no tab that mixes them: since the theme pool every app wears
  // its own theme, so a pane of everyone's rows has no one answer to "what is it wearing".
  // Which app the orb is showing is not marked (owner, 2026-11-05): a theme's app does not
  // depend on it, and the mark went stale the moment the orb changed app.
  const scope = themeFaceScope();
  for (const a of apps) {
    const n = a.count | 0;
    mk(a.slug, (n ? W("hub.themes.themeapptitle-n", { themeapptitle: themeAppTitle(a.slug), n: n }) : W("hub.themes.themeapptitle-none", { themeapptitle: themeAppTitle(a.slug) })), scope === a.slug);
  }
  paintThemeSubBadges();
  paintThemeEvalNotice(nav, apps);
}

// paintThemeEvalNotice is ruling 38's sentence on the Themes tab: the app whose pane
// is open either has an editor this hub runs with 'unsafe-eval' — its own
// editor.json asks for a runtime that needs it — or it does not. The fact travels on
// the /api/theme/apps row the hub stamped from its own shelf copy, and it shows next
// to the app chooser because this is the page an operator stands on before pressing
// into someone's editor, and "what will this package be allowed to run here" is the
// question worth one line before the press. An app with no editor is no eval question
// at all: a row that does not offer the door says nothing about it.
function paintThemeEvalNotice(nav, apps) {
  const old = nav.querySelector(".edeval");
  if (old) old.remove();
  const slug = themeFaceScope();
  const row = slug ? apps.find((a) => a.slug === slug) : null;
  if (!row || !row.has_editor || !row.editor_eval) return;
  const s = document.createElement("span");
  s.className = "edeval on";
  s.textContent = W("hub.themes.this-app-s-editor-may-run-eval-it");
  s.title = W("hub.themes.its-editor-json-lists-a-runtime-that");
  nav.appendChild(s);
}

// themeUpsByApp is the Themes tab's count split by app ({slug: {ups, rebakes}}), so each
// app's own tab carries its share (owner, 2026-11-09: the Themes tab showed a count and no
// app tab said whose it was). themeBadgeFrom fills it; the tabs paint from it.
let themeUpsByApp = {};
function paintThemeSubBadges() {
  const nav = $("#mn-themes-tabs");
  if (!nav) return;
  nav.querySelectorAll("[data-slug]").forEach((t) => {
    const c = themeUpsByApp[t.dataset.slug] || { ups: 0, rebakes: 0 }, n = c.ups + c.rebakes;
    let b = t.querySelector(".badge");
    if (!n) { if (b) b.remove(); return; }
    if (!b) { b = document.createElement("span"); b.className = "badge"; t.appendChild(b); }
    b.textContent = String(n);
    b.title = [(c.ups ? W("hub.themes.ups-theme-updates", { n: c.ups }) : ""),
      (c.rebakes ? W("hub.themes.rebakes-themes-needing-a-rebake", { n: c.rebakes }) : "")].filter(Boolean).join(", ");
  });
}

// themeFaceScope answers the question every part of this face keeps having to ask: which
// app's themes is the operator looking at? It is the pressed tab when there is one, the
// orb's only theme-capable app when there is exactly one of those, and "" only when the
// pane really spans several apps. Returning "" for a one-app orb is what made the state
// line read "3 themes on the card" with no owner named, and made two different readers
// re-derive the same answer separately.
function themeFaceScope() {
  if (themeSub) return themeSub;
  if (themeAppsRows.length === 1) return themeAppsRows[0].slug;
  // H1: no pressed tab and several apps opens on the first tab, in the tabs' own order and not
  // on whichever app the orb showed when the list was read (owner, 2026-11-05); "" is left for
  // an orb whose app enumeration failed, where the rows are all there is
  const first = themeAppsRows.slice().sort((x, y) => (x.slug < y.slug ? -1 : 1))[0];
  return first ? first.slug : "";
}

// themeChooseApp is the app switch's own act, lifted out of the tab's click so that
// anything which has to move the face to another app — a pressed tab, an imported
// theme whose design names a different one — moves it the same way and pays the same
// card read.
function themeChooseApp(slug) {
  const L = $("#mn-themes");
  if (L) L.style.minHeight = L.offsetHeight + "px";
  themeSub = slug;
  Promise.resolve(loadThemes(themeIP)).finally(() => { if (L) L.style.minHeight = ""; });
}


async function themePost(path, payload, timeoutMs) {
  // AbortSignal.timeout so a hub that accepts the request and then stops
  // answering (a process mid-exit, a proxy stalled on a device) always ends
  // this wait with a visible error instead of leaving the panel frozen on
  // its loading line — the failure shape the owner saw at 10:22. The device
  // path itself is already capped by the hub (main.go deviceTimeout); this
  // line covers the hub's own half, and a caller that knows its route waits
  // longer than the default hands in the number. Older engines without the
  // static method get today's behavior, not a broken call.
  const opts = {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
  };
  if (typeof AbortSignal !== "undefined" && AbortSignal.timeout) opts.signal = AbortSignal.timeout(timeoutMs || 20000);
  const r = await hubFetch(path, opts);
  const j = await r.json().catch(() => ({}));
  if (!r.ok || j.ok === false) throw new Error(said(j) || (W("hub.pair.http-status", { status: r.status })));
  return j.data;
}

// The Theme card's preview unpack, mirroring the themes page on the orb itself:
// one GET per row, and the row answers itself by drawing or staying out of the
// way. The body is the device's own wire shape — [u16 w LE][u16 h LE][RGB565 LE]
// — which the hub relays without touching (docs/history/theme-preview-plan.md §4). A
// theme that carries NO plane (the device's own 404) keeps the design's quiet
// answer. Everything else — timeout, mid-body stall, refusal, unreachable orb —
// is a FAILED READ, and the row now says so with a "?" chip whose title names
// the reason. The silent hide is what made a stalled route indistinguishable
// from an empty card: "every thumbnail is a black square" was the page keeping
// a secret it could have told.
async function themePreviewPlane(el, t, mark) {
  const fail = (why) => {
    if (!mark) return;
    mark.className = "pvq";            /* stop the spinner: this read ended */
    mark.textContent = "?";
    mark.title = W("hub.themes.why-click-to-try-again", { why: why });
    mark.hidden = false;
    // The chip is the retry: a dial that timed out once usually lands on the
    // second try, and the hub's ten-minute cache makes a retried GOOD plane
    // free. Requeue rather than call directly so a retry never runs beside the
    // queue's own in-flight read — the device takes one preview at a time.
    mark.onclick = () => { mark.onclick = null; queuePreview(el, t, mark); };
  };
  // The in-flight read carries its own controller so clearPreviewQueue can
  // actually END it, not just ignore it: the hub holds the orb's lane for the
  // whole relay, so a zombie fetch from a retired render parks every control
  // call — including the redrawn page's own list read — behind a stream that
  // exists only because the page stopped caring about it.
  const ctrl = new AbortController();
  previewCtrl = ctrl;
  let r, b;
  try {
    r = await hubFetch("/api/theme/preview?ip=" + encodeURIComponent(themeIP) + "&id=" + encodeURIComponent(t.id), { signal: ctrl.signal });
    if (r.status === 404) {
      // Two different 404s wear this one status, and the device tells them apart
      // in the body: "this theme carries no preview" is the design's quiet answer,
      // while "no theme on the card answers that id" is h_sd_preview reporting
      // ORB_SD_MOUNTED FALSE — true for the whole window a remount takes, and after
      // a card swap. Reading the second as the first removes the row's preview
      // rectangle entirely, which is the 2026-10-28 report of themes vanishing
      // rather than showing a "?": the page mistook "I cannot look" for "there is
      // nothing to see". A 404 with no readable reason stays the quiet answer, so a
      // hub that speaks the old shape keeps the old behavior.
      const why = await r.json().catch(() => ({}));
      const msg = (why && why.error) ? String(why.error) : "";
      if (msg && !/carries no preview/i.test(msg)) {
        return fail(W("hub.themes.preview-read-failed-msg", { msg: msg }));
      }
      if (mark) { mark.hidden = true; mark.onclick = null; }
      return;
    }
    if (!r.ok) {
      let why = W("hub.pair.http-status", { status: r.status });
      try { const j = await r.json(); if (j && j.error) why = said(j); } catch (e) {}
      return fail(W("hub.themes.preview-read-failed-why", { why: why }));
    }
    b = await r.arrayBuffer().catch(() => null);
  } catch (e) {
    if (e && e.name === "AbortError") return;   // the page moved on; this read no longer belongs to anyone
    return fail(W("hub.themes.preview-read-failed-message", { message: e && e.message ? e.message : String(e) }));
  } finally {
    if (previewCtrl === ctrl) previewCtrl = null;
  }
  if (!b || b.byteLength < 4) return fail(W("hub.themes.preview-came-back-empty"));
  const bad = drawPlane(el, b);
  if (bad) return fail(bad);
  el.title = W("hub.themes.how-this-bake-poses-its-dial");
  el.hidden = false;
  if (mark) { mark.hidden = true; mark.onclick = null; }
}

// drawPlane unpacks a preview body — the device's own [u16 w][u16 h][RGB565 LE]
// wire shape, whether it arrived from /api/theme/preview off a card or
// /api/theme/shelf-preview off the hub's disk — into the canvas el. It returns a
// failure sentence naming what the body refused to be, or null once the pixels
// are down. Both callers share this one unpack so the two doors cannot drift on
// the byte order that makes a plane read as a face rather than noise.
function drawPlane(el, b) {
  const dv = new DataView(b);
  const w = dv.getUint16(0, true), h = dv.getUint16(2, true);
  if (w < 1 || h < 1) return W("hub.themes.preview-named-no-plane");
  if (dv.byteLength < 4 + w * h * 2) return W("hub.themes.preview-came-short-bytelength-of", { bytelength: dv.byteLength, value: 4 + w * h * 2 });
  el.width = w;
  el.height = h;
  const cx = el.getContext("2d");
  const im = cx.createImageData(w, h), p = im.data;
  for (let i = 0, n = w * h; i < n; i++) {
    const v = dv.getUint16(4 + i * 2, true);
    p[i * 4] = (v >> 11) << 3;
    p[i * 4 + 1] = ((v >> 5) & 63) << 2;
    p[i * 4 + 2] = (v & 31) << 3;
    p[i * 4 + 3] = 255;
  }
  cx.putImageData(im, 0, 0);
  return null;
}

// shelfPreviewPlane draws one hub-library theme's own baked plane beside its row, so a
// theme the card does not hold still pictures itself. The bytes come from
// /api/theme/shelf-preview — a disk read on the hub, so no card lane is held, no
// single-task queue is needed, and the retry just re-runs the fetch. The decode and the
// quiet-404-for-no-plane both match the device row's themePreviewPlane exactly: the
// Aviator's factory image and a planeless bake get the same hidden square and the same
// hover-reasoned "?" a card read would show. name is the shelf file's stem, the handle
// namedTheme reads the container under.
async function shelfPreviewPlane(el, mark, name) {
  const fail = (why) => {
    if (!mark) return;
    mark.className = "pvq";
    mark.textContent = "?";
    mark.title = W("hub.themes.why-click-to-try-again", { why: why });
    mark.hidden = false;
    mark.onclick = () => { mark.onclick = null; shelfPreviewPlane(el, mark, name); };
  };
  if (mark) { mark.className = "pvq spin"; mark.textContent = ""; mark.title = W("hub.themes.reading-this-plane"); mark.hidden = false; }
  let r, b;
  try {
    r = await hubFetch("/api/theme/shelf-preview?name=" + encodeURIComponent(name));
    if (r.status === 404) {
      const why = await r.json().catch(() => ({}));
      const msg = (why && why.error) ? String(why.error) : "";
      if (msg && !/carries no preview/i.test(msg)) return fail(W("hub.themes.preview-read-failed-msg", { msg: msg }));
      if (mark) { mark.hidden = true; mark.onclick = null; }
      return;
    }
    if (!r.ok) {
      let why = W("hub.pair.http-status", { status: r.status });
      try { const j = await r.json(); if (j && j.error) why = said(j); } catch (e) {}
      return fail(W("hub.themes.preview-read-failed-why", { why: why }));
    }
    b = await r.arrayBuffer().catch(() => null);
  } catch (e) {
    return fail(W("hub.themes.preview-read-failed-message", { message: e && e.message ? e.message : String(e) }));
  }
  if (!b || b.byteLength < 4) return fail(W("hub.themes.preview-came-back-empty"));
  const bad = drawPlane(el, b);
  if (bad) return fail(bad);
  el.title = W("hub.themes.how-this-bake-poses-its-dial");
  el.hidden = false;
  if (mark) { mark.hidden = true; mark.onclick = null; }
}

// The preview queue: one dial in flight, always. The device answers a preview on
// its single-task httpd and holds that task for the whole stream — up to 20 s on
// a cold card — so N rows fetched at once do not draw N thumbnails faster; they
// queue behind each other on three sockets and starve every other route on the
// board while the hub's liveness sweeper calls the stall dead and reboots it.
// The card of 2026-10-26 measured exactly that: the page stuck on loading and an
// orb mid-reboot with nothing but thumbnails asked of it. One at a time is the
// only honest concurrency against a one-task server. The generation counter
// retires every queued or in-flight job when loadThemes redraws the list, so a
// stale plane can never paint onto a row that no longer exists; the retry chip in
// themePreviewPlane re-enters through queuePreview and obeys the same rule.
let previewGen = 0;
let previewRunning = false;
let previewCtrl = null;            // the one in-flight preview's controller; see themePreviewPlane
const previewQueue = [];

function queuePreview(el, t, mark) {
  const gen = previewGen;
  if (mark) { mark.className = "pvq spin"; mark.textContent = ""; mark.title = W("hub.themes.waiting-its-turn-for-the-card"); mark.hidden = false; }
  previewQueue.push({ el, t, mark, gen });
  if (!previewRunning) runPreviewQueue();
}

function clearPreviewQueue() {
  previewGen++;
  previewQueue.length = 0;
  // Retire the stream too, not just the queue: the hub's lane for this orb
  // stays held by the relay until the socket closes, and a redraw that leaves
  // it open starves the fresh page's own list read behind a dead render's
  // thumbnail. The AbortError lands in themePreviewPlane's catch and is silent.
  if (previewCtrl) previewCtrl.abort();
}

function runPreviewQueue() {
  previewRunning = true;
  const next = () => {
    let job;
    while (previewQueue.length) {
      job = previewQueue.shift();
      if (job.gen === previewGen) break;
      job = null;
    }
    if (!job) { previewRunning = false; return; }
    if (job.mark) { job.mark.className = "pvq spin"; job.mark.textContent = ""; job.mark.title = W("hub.themes.reading-this-plane"); }
    const done = () => next();
    Promise.resolve(themePreviewPlane(job.el, job.t, job.mark)).then(done, done);
  };
  next();
}

// themeListWithRetry rides out the lane, because "orb busy" is a wait with a
// name, not a failure. The hub's control budget (1.5 s) deliberately expires
// before one honest preview stream does (up to ~4 s cold), so a list read that
// lands mid-stream is told "retry shortly" in 503 — and the right answer is to
// take the hint quietly instead of painting it on the card as if the orb had
// died. Three waits of 2.3 s covers the worst stream plus a boot; anything
// still busy after that is worth telling the person about.
// themeListWithRetry is the page's own patience on the card read: three tries,
// 2.3 s apart, at a 45 s per-request budget.
//
// The 45 s is the load-bearing number and it is not a guess. The hub rides a busy
// lane for up to pageRideBudget (30 s) before it reports the wait — that bound is
// priced over a cold FatFs walk of a big card, which is where the 30 s goes — and
// a read that takes the full ride must still arrive inside this fetch's window.
// Otherwise Chrome aborts first and the card prints the browser's "signal timed
// out" where the orb's real reason belongs: the failure this ordering kills.
// Fifteen seconds of daylight covers the hub's marshaling and a slow link.
//
// The rule, not the number: every hub-side wait must be smaller than the fetch
// budget of the route that carries it. TestTheHubAnswersBeforeThePageGivesUp
// checks the two files against each other so neither drifts alone.
async function themeListWithRetry(ip) {
  let last = null;
  for (let i = 0; i < 3; i++) {
    try { return await themePost("/api/theme/list", { ip }, 45000); }
    catch (e) {
      last = e;
      if (!e || !laneWaitMessage(e)) throw e;
      await new Promise((r) => setTimeout(r, 2300));
    }
  }
  throw last;
}

// laneWaitMessage says whether a failed call's words name a condition a second
// dial can clear. Three shapes qualify: the hub's busy refusal (the lane was
// held), a wait that ran out the hub's own budget, and a card walk that timed
// out part-way — the board was cold, the card was mid-mount, or the one httpd
// task was serving a plane, and the next dial usually lands. A card that is not
// mounted, an orb that refused the write, and a hub that is gone do not qualify,
// and the page must not retry those into a third failure.
function laneWaitMessage(e) {
  const m = String((e && e.message) || e);
  return m.indexOf("orb busy") >= 0
    || m.indexOf("budget for the lane") >= 0
    || m.indexOf("timed out") >= 0
    || m.indexOf("deadline") >= 0
    || m.indexOf("connection refused") >= 0
    || m.indexOf("no route to host") >= 0;
}

// themeLoadGen numbers each themes read so a superseded run retires instead of
// painting. A card write refreshes this face from its own flow, and cardChanged
// un-loads it. The status poll can then start a second read while the first has
// the card open. A run empties the pane before its awaits and appends rows after
// them, so overlapping reads draw every surviving theme twice. The token makes
// the older run quit at its next await boundary, so exactly one paint lands.
let themeLoadGen = 0;

// themeUpdateCounts is the Themes face's update arithmetic on data alone, for every app
// at once: a card row the firmware refuses for its bake needs a rebake; one whose slot
// draws an older copy (changed), or whose library entry is a later bake of the same
// name, has an update. themeRow and themeLibraryRows tag the same rows on the face.
function themeUpdateCounts(rows, libByApp) {
  let ups = 0, rebakes = 0;
  for (const t of rows) {
    if (!t.ok && /re-bake/i.test(t.why || "")) { rebakes++; continue; }
    if (t.changed) { ups++; continue; }
    const name = String(t.name || "").toLowerCase();
    const e = name && (libByApp[t.app || "clock"] || []).find((x) => String(x.name || "").toLowerCase() === name);
    const th = e && e.theme;
    if (th && !th.stale && t.serial > 0 && th.serial && th.serial !== t.serial &&
        th.baked > 0 && t.baked > 0 && th.baked > t.baked) ups++;
  }
  return { ups, rebakes };
}


// themeLibFor reads each named app's hub library (local, no orb dial).
async function themeLibFor(apps) {
  const lib = {};
  for (const a of apps) {
    try {
      const j = await (await hubFetch("/api/library/entries?app=" + encodeURIComponent(a))).json();
      lib[a] = j && j.ok && Array.isArray(j.data) ? j.data : [];
    } catch (e) { lib[a] = []; }
  }
  return lib;
}


// themeBadgeFrom puts the Themes tab's count up from a card listing, reading each app's
// hub library (local, no orb dial) so the tab is right before the face is ever opened.
async function themeBadgeFrom(ip, rows) {
  const lib = await themeLibFor(new Set(rows.map((t) => t.app || "clock")));
  if (ip !== current.ip || typeof tabBadge !== "function") return;
  const { ups, rebakes } = themeUpdateCounts(rows, lib);
  themeUpsByApp = {};
  for (const a of Object.keys(lib)) themeUpsByApp[a] = themeUpdateCounts(rows.filter((t) => (t.app || "clock") === a), lib);
  paintThemeSubBadges();
  tabBadge("themes", ups + rebakes, W("hub.themes.filter-for-this-orb", { filter: [(ups ? W("hub.themes.ups-theme-updates", { n: ups }) : ""), (rebakes ? W("hub.themes.rebakes-themes-needing-a-rebake", { n: rebakes }) : "")].filter(Boolean).join(", ") }));
}

// themeBadgePass is the unopened face's read: the card listing, then the count.
async function themeBadgePass(ip) {
  const d = await themeListWithRetry(ip);
  if (ip !== current.ip || !d || !d.mounted) return;
  await themeBadgeFrom(ip, Array.isArray(d.themes) ? d.themes : []);
}

async function loadThemes(ip) {
  const gen = ++themeLoadGen;
  const state = $("#mn-themestate"), list = $("#mn-themes"), card = $("#mn-themecard");
  if (!ip) { orbThemeListHidden(); return; }
  themeIP = ip;
  orbThemeListShown();          // the sub-tab owns the reveal, not this fetch
  state.textContent = W("hub.themes.reading-which-apps-on-this-orb-can");
  state.classList.add("spin-wait");
  list.innerHTML = "";
  renderThemeEditRow("");   // a stale door from the last read edits the last card
  clearPreviewQueue();
  hideOverlay();
  ovRows.length = 0;
  // Enumeration first, rows second, and never the other way round: the chooser's
  // membership is the ledger's answer (D37), so the rows cannot reset it. If the
  // enumeration is the half that failed, the face still lists the themes it can
  // reach and says which read it lost.
  await loadThemeApps(ip);
  if (gen !== themeLoadGen) return;   // a fresher read owns the pane now
  let d;
  try {
    d = await themeListWithRetry(ip);
  } catch (e) {
    if (gen !== themeLoadGen) return;   // the words belong to a read already retired
    state.classList.remove("spin-wait");
    state.textContent = (themeAppsErr ? W("hub.themes.no-theme-list-from-ip-orbwaitwords", { ip: ip, orbwaitwords: orbWaitWords(e), themeappserr: themeAppsErr }) : W("hub.themes.no-theme-list-from-ip-orbwaitwords-2", { ip: ip, orbwaitwords: orbWaitWords(e) }));
    return;
  }
  if (gen !== themeLoadGen) return;   // superseded mid-walk: the newer read paints
  state.classList.remove("spin-wait");
  const rows = Array.isArray(d.themes) ? d.themes : [];
  themeRowsAll = rows;
  renderThemeTabs();
  if (!d.mounted) {
    state.textContent = (themeAppsErr ? W("hub.themes.no-sd-card-mounted-on-this-orb", { themeappserr: themeAppsErr }) : W("hub.themes.no-sd-card-mounted-on-this-orb-2"));
    themeEmptyPane(list, null);
    return;
  }
  // The scope, not themeSub: a one-app dial has no pressed tab and still has exactly one
  // right answer for "whose themes are these", and every line below has to agree on it.
  const scope = themeFaceScope();
  const shown = scope ? rows.filter((t) => (t.app || "clock") === scope) : rows;
  // H1: under the theme pool every app wears its own theme, so the line names the app and
  // what IT wears (its row with the stored witness, which the hub reports as `wearing`);
  // the listing's one OS-wide `active` name is only the fallback for a face with no app
  const scopeRow = scope ? themeAppsRows.find((a) => a.slug === scope) : null;
  const wears = scopeRow ? (scopeRow.wearing || (shown.find((t) => t.chosen) || shown.find((t) => t.stored) || {}).name || "") : "";
  // the card's line: whole clauses (how many themes, for which app, on which card; what the face
  // wears; the room left), joined as a list
  const app = scope ? themeAppTitle(scope) : "";
  const onCard = d.card || W("hub.themes.the-card");
  const count = W(scope ? (themeAppsRows.length === 1 ? "hub.themes.n-themes-for-the-only-app" : "hub.themes.n-themes-for-app")
    : (themeAppsRows.length > 1 ? "hub.themes.n-themes-for-any-app" : "hub.themes.n-themes-on-card"), { n: shown.length, app, card: onCard });
  const wearing = scope ? (wears ? W("hub.themes.app-wears-name", { app, name: wears }) : W("hub.themes.app-wears-no-theme-yet", { app }))
    : W("hub.themes.drawing-name", { name: d.active || "?" });
  state.textContent = [count, wearing, d.free_mb ? W("hub.themes.n-mb-free", { n: d.free_mb }) : ""].filter(Boolean).join(", ")
    + (themeAppsErr ? " (" + themeAppsErr + ")" : "");
  // theme-cache-plan: why this app's theme is missing, in the orb's own sentence
  const absent = scope && Array.isArray(d.absent) ? d.absent.find((a) => a.app === scope) : null;
  if (absent && absent.why) state.textContent += " \u00b7 " + absent.why;
  // K10: the face is two lists, what this orb's card holds and what the hub's library holds
  if (shown.length) list.appendChild(themeSection(W("hub.themes.on-name", { name: current.name || ip }), null));
  for (const t of shown) list.appendChild(themeRow(t, state, d));
  // K10: the app's library on the hub — every draft and every shelf theme, one entry per
  // name — is the face's second list. A theme in it and not on the card offers Install,
  // which for a theme means the whole way onto the dial: the device's upload door queues
  // the store the moment the file verifies, so the board reboots onto it.
  let lib = [];
  const libApp = scope || (themeAppsRows.length === 1 ? themeAppsRows[0].slug : "");
  if (libApp) {
    try { const r = await hubFetch("/api/library/entries?app=" + encodeURIComponent(libApp)); const j = await r.json(); if (j && j.ok && Array.isArray(j.data)) lib = j.data; }
    catch (e) { /* the library rows just do not appear; the orb's own rows stand */ }
  }
  if (gen !== themeLoadGen) return;   // the newer read draws its own library rows
  libThemeCount = lib.length;
  // the count joins the line once this read has it (it used to print the last read's)
  if (libThemeCount) state.textContent += (" · " + W("hub.themes.libthemecount-in-the-hub-library", { libthemecount: libThemeCount }));
  const shelfN = themeLibraryRows(libApp, rows, state, lib);
  // updates: card rows with a newer shelf bake, or a card copy newer than the drawing
  const ups = Array.from(list.querySelectorAll("li.trow[data-name]:not([data-rebake])")).filter((r) => r.querySelector(".tag.upd")).length;
  // card themes this orb's firmware refuses for their bake: each needs a rebake (or the
  // library's newer bake), so the tab says so the way it says an update is waiting
  const rebakes = list.querySelectorAll("li.trow[data-rebake]").length;
  // the tab counts every app's themes, not just this sub-tab's (themeBadgeFrom)
  themeBadgeFrom(ip, rows).catch(() => {});
  if (ups) state.textContent += W("hub.themes.ups-updates-in-the-hub-library", { n: ups });
  if (rebakes) state.textContent += W("hub.themes.rebakes-need-a-rebake-for-this", { n: rebakes });
  if (!shown.length && !shelfN) themeEmptyPane(list, scope);
  renderThemeEditRow(scope);
  if (d.mounted) warmOrbCard(ip);   // the face is painted; the hub can read the rest ahead
}

// warmOrbCard asks the hub to read ahead on this orb: every row's plane, then
// every editable app's editor region, serially, through the same lane the page
// queue obeys. The kick is safe at any time — the hub dials nothing it already
// remembers, and a second press while a pass runs joins it for free. The poll
// exists only to word the state line while the pass lives; the answers reach
// the rows through the ordinary queue fetches, which find the hub's cache.
let warmPollGen = 0;
function warmOrbCard(ip) {
  const gen = ++warmPollGen;
  const state = $("#mn-themestate");
  if (state) { delete state.dataset.base; state.removeAttribute("data-base"); }
  // face "themes": the pass that answers this kick puts every plane's row, and
  // the active theme's plane before them, ahead of the region reads. The face
  // press is also what ends the pass's own plane phase — see the yield note —
  // because this page's queue is about to fetch those same planes through the
  // same caching door, one at a time, in the order the operator sees them.
  themePost("/api/theme/warm", { ip, face: "themes" }).catch(() => {});
  const tick = async () => {
    if (gen !== warmPollGen || themeIP !== ip) return;
    let st = null;
    try {
      const r = await hubFetch("/api/theme/warm-status?ip=" + encodeURIComponent(ip));
      const j = await r.json().catch(() => ({}));
      if (j && j.ok) st = j.data;
      else return;
    } catch (e) { return; }
    if (gen !== warmPollGen || themeIP !== ip) return;
    if (!state) return;
    if (st.phase === "planes" || st.phase === "regions" || st.phase === "listing") {
      if (!state.dataset.base) state.dataset.base = state.textContent;
      state.textContent = W("hub.themes.base-reading-ahead-done-of-total", { base: state.dataset.base, done: st.done, total: st.total });
      setTimeout(tick, 1500);
    } else if (state.dataset.base) {
      // The pass's closing words are the honest end of the line it started: a
      // stand-down in front of this queue, a card that stopped answering, or a
      // quiet done. The next ordinary state write replaces the sentence.
      const note = said(st, "note");
      const tail = (note && (st.phase === "done" || st.phase === "failed")) ? " \u00b7 " + note : "";
      state.textContent = state.dataset.base + tail;
      delete state.dataset.base;
    }
  };
  setTimeout(tick, 700);
}

// themeEmptyPane is the empty state D37 exists for. Under the old face an app with
// no themes had no pane to hold a message; now the pane is there and this is what
// fills it. The Edit button appears only when the hub reports an editor for the
// app, so a theme-capable app whose author ships nothing else reads as "no themes
// yet", not as a dead button.
function themeEmptyPane(list, sub) {
  // themeFaceScope, not a private guess: the chooser, the state line and this pane all
  // have to name the SAME app, and three copies of "how did we conclude it was clock" is
  // how one of them ends up saying something the other two contradict.
  const slug = sub || themeFaceScope();
  const row = slug ? themeAppsRows.find((a) => a.slug === slug) : null;
  const li = document.createElement("li");
  li.className = "hint";
  // The app is named in the sentence even when there is only one of them and no tab was
  // pressed: an operator reading a bare "this app" cannot tell whether the face knows
  // which app it is standing on.
  li.textContent = (row ? (row.has_page ? W("hub.themes.themeapptitle-takes-themes-and-this", { themeapptitle: themeAppTitle(slug) }) : (row.has_editor ? W("hub.themes.themeapptitle-takes-themes-and-this-2", { themeapptitle: themeAppTitle(slug) }) : W("hub.themes.themeapptitle-takes-themes-and-this-3", { themeapptitle: themeAppTitle(slug) }))) : (slug ? W("hub.themes.the-card-holds-no-themes-for-slug", { slug: slug }) : W("hub.themes.the-card-holds-no-themes-yet")));
  list.appendChild(li);
}

// themeEditButton builds the pane's per-app authoring door, or returns nothing when
// this app cannot author. The button has always belonged to ONE app — D37's whole
// point is that the editor rides inside the container and the hub is a loader —
// so there is no global "Theme Editor" affordance to build here, and the header
// that once carried one no longer does.
//
// The label says what the press starts. "Edit ... themes" fitted neither of the two
// states this button is the door to: an orb with no themes has nothing to edit, and
// the themes the orb already holds are not what the window you land in invites you
// to do. It composes a new one, so that is what the button says. Which app's editor
// it opens is the tooltip's job, and the pane's own label and state line already
// say it out loud.
function themeEditButton(sub) {
  const slug = sub || themeFaceScope();
  const row = slug ? themeAppsRows.find((a) => a.slug === slug) : null;
  if (!row || !row.has_editor || !row.editor_url) return null;
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "ghost";
  btn.textContent = W("hub.themes.compose-new-theme");
  btn.title = W("hub.themes.draw-a-new-theme-in-the", { themeapptitle: themeAppTitle(slug) });
  btn.onclick = () => openThemeEditor(row);
  return btn;
}

// renderThemeEditRow keeps the toolbar door honest about what "no editor here"
// means: no slot content at all, not a dead button. The toolbar sits over the list
// (owner, 2026-11-04), so the door is there whether the app has themes or not: an
// empty pane points up at it rather than drawing a second one.
function renderThemeEditRow(sub) {
  const slot = $("#mn-theme-editrow");
  if (!slot) return;
  slot.innerHTML = "";
  if (sub) {
    // gal7-5: an app's row may open a Compose door, a page door, both, or neither,
    // and the row says which. A page-only app sees no Compose here and no library
    // row under it: its author shipped a page, not an editor.
    slot.appendChild(themeEditButton(sub) || document.createTextNode(""));
    slot.appendChild(themePageButton(sub) || document.createTextNode(""));
  }
}

// Safari: app editors run on <app>.localhost (S2), which Safari doesn't open, so a Safari
// user is told once, up front, rather than meeting an editor pane that never loads (ruling 33).
function isSafariBrowser() {
  const ua = navigator.userAgent || "";
  return /Safari\//.test(ua) && !/(Chrome|Chromium|CriOS|Edg|OPR|Firefox|FxiOS)\//.test(ua);
}
function showSafariNotice() {
  if (!isSafariBrowser() || document.getElementById("mn-safari-note")) return;
  const n = document.createElement("div");
  n.id = "mn-safari-note";
  n.setAttribute("role", "status");
  n.className = "safari-notice";
  n.textContent = W("hub.themes.theme-editors-don-t-open-in-safari");
  document.body.prepend(n);
}
document.addEventListener("DOMContentLoaded", showSafariNotice);
if (document.readyState !== "loading") showSafariNotice();

// editorFrameSrc asks the hub where this app's editor lives (its own origin, s2) and the
// launch's token for it, and builds the frame's URL. pathAndQuery starts with /editor/.
// Nothing is cached: a token belongs to this hub launch, and one small call per open is
// what keeps a restart from leaving a stale credential in a bookmarked frame.
async function editorFrameSrc(slug, pathAndQuery) {
  const r = await hubFetch("/api/editor/origin?app=" + encodeURIComponent(slug));
  const j = await r.json().catch(() => ({}));
  if (!r.ok || !j || j.ok !== true || !j.data || !j.data.origin || !j.data.token) {
    throw new Error(said(j) || (W("hub.pair.http-status", { status: r.status })));
  }
  const origin = j.data.origin;
  return { origin: origin, src: origin + pathAndQuery + (pathAndQuery.includes("?") ? "&" : "?") + "et=" + encodeURIComponent(j.data.token) + uiThemeParam() };
}

// uiThemeParam hands this page's light or dark to the editor it opens (Clock Bench phase 1,
// §3.5): the editor lives on its own origin, whose storage this page's choice never reaches,
// so the choice rides in its address, always named so the editor's own memory cannot disagree.
function uiThemeParam() {
  const T = window.OrbUI && window.OrbUI.theme;
  return "&ui=" + (T ? T.get() : "light");
}

// editorOpenGen counts opens: each one (and each close) outranks the answer still on its
// way from a previous press, so a late origin+token can never frame the wrong app.
let editorOpenGen = 0;

// editorOpenRefused is an open whose address never arrived. The veil cannot stand
// forever over a frame that was never given a URL, so the pane says what failed in its
// own line and leaves the Close button — and the door's own ending — reachable.
function editorOpenRefused(gen, pane, state, e) {
  if (gen !== editorOpenGen) return;
  themeEditorBusy = false;
  if (pane) pane.classList.remove("loading");
  const why = W("hub.themes.the-editor-could-not-be-opened-e", { e: (e && e.message) || String(e) });
  const veil = $("#mn-theme-editor .edveil");
  if (veil) veil.textContent = why;
  if (state) state.textContent = why;
}

// openThemeEditor shows one app's editor inside the Themes face (D37 §6.2). Since S2 the
// frame is NOT same-origin with this page: it lives on the app's own origin, and this
// function asks the hub for that address and the launch's token for it (editorFrameSrc)
// before pointing the frame anywhere. The bridge still needs no MessageChannel — the pair
// of claims it checks, an origin this page itself opened and the window it opened there,
// is the strongest one a child across the boundary can be asked to make.
// D43 P7 (§8): Edit reopens a theme whose file carries its design. The app's editor opens
// with ?theme=<card stem> (or the shelf file's stem and src=shelf) and fetches the design
// through /api/theme/design itself; a theme without one offers no Edit at all.
function themeReopenButton(slug, theme) {
  const row = themeAppsRows.find((a) => a.slug === (slug || "clock"));
  if (!row || !row.has_editor || !row.editor_url) return null;
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "ghost";
  btn.textContent = W("hub.editor.edit");
  btn.title = W("hub.themes.open-this-theme-again-in-the", { themeapptitle: themeAppTitle(row.slug) });
  btn.onclick = () => openThemeEditor(row, theme);
  return btn;
}
// EDITOR_FROMS is this page's half of the arrow's destination (§ED1): the four `from` tokens a
// frame it opens may carry, and the only ones the close is allowed to act on. They are the hub's
// own view ids, the two answers its bridge already keeps, and the library the Themes face lists;
// a token a launcher invented for its own routes is not one of them, so a forged ?from= cannot
// move this page anywhere it would not otherwise go. It is a validator, not a list of
// destinations: closeThemeEditor still asks show(), and show() refuses a token with no view of
// its own — `page` and `library` have none, and the close lands where it always landed.
const EDITOR_FROMS = ["orb", "page", "manage", "library"];

// editorCloseFrom is how the arrow's token reaches the closer. The page's pins in the host's
// ui tests hold the closer to the empty-argument signature it has always had — the
// closer is one named place, and its name is its contract — so the bridge leaves the word the
// close message carried in this one slot, and the closer takes it on entry. It is read once and
// cleared there, so a close that happens for any other reason cannot inherit a stale token.
let editorCloseFrom = "";

// editorBackFrom names the view an editor press was made in, which is the view the arrow owes
// the owner a way back to: the pane's own themeEditorFrom says *whose* editor a frame holds,
// which is not the same question. No view on screen, or one that is not one of the four, is no
// token at all — and no token is the close this page has always done.
function editorBackFrom() {
  const v = $$(".view").find((x) => !x.hidden);
  return v && EDITOR_FROMS.includes(v.id) ? v.id : "";
}

async function openThemeEditor(row, theme) {
  const pane = $("#mn-theme-editor"), frame = $("#mn-theme-editor-frame");
  const title = $("#mn-theme-editor-title"), state = $("#mn-theme-editor-state");
  if (!pane || !frame || !row.editor_url) return;
  // Tell the read-ahead pass which app's region the next dial is about to
  // stream: this pane pays for its own region either way, and the hint is what
  // makes the SECOND editor press cheap — the pass has already queued that
  // app's region to the front of whatever it was warming.
  if (row.app) {
    themePost("/api/theme/warm", { ip: themeIP, face: "edit", slug: row.slug }, 8000).catch(() => {});
  }
  // The veil stands while the archive streams: the editor's source is read off the
  // card over Wi-Fi (measured 6 s cold, 8.7 s warm on a full clock bake), and a white
  // blank frame through all of it reads as a broken editor rather than a slow card.
  // The frame's own load event lifts it — the editor document and the hub's retry page
  // are both documents that load on the app's editor origin (S2), so one listener
  // covers every answer, including the refusal.
  pane.classList.add("loading");
  editorVeilSource(row.slug);
  const base = row.editor_url.replace(/\/$/, "") + "/";
  // D43 §4.2: the editor fills the window and names the orb in its own breadcrumb, so
  // it is handed the name the hub shows (label) beside the address it dials (orb).
  const orbName = current.name || (current.row && current.row.instance) || "";
  const fromView = editorBackFrom();
  const path = base + "?orb=" + encodeURIComponent(themeIP) + "&app=" + encodeURIComponent(row.slug) +
    (orbName ? "&label=" + encodeURIComponent(orbName) : "") +
    (theme && theme.id ? "&theme=" + encodeURIComponent(theme.id) + (theme.src === "shelf" ? "&src=shelf" : "") : "") +
    (theme && theme.entry ? "&entry=" + encodeURIComponent(theme.entry) : "") + (theme && theme.rebake ? "&rebake=1" : "") +
    // §ED1: the arrow's destination rides in with the address, one token for the view the press
    // came from. It comes back out on the close, and only this page's own validator reads it.
    (fromView ? "&from=" + encodeURIComponent(fromView) : "");
  title.textContent = W("hub.themes.themeapptitle-theme-editor", { themeapptitle: themeAppTitle(row.slug) });
  state.textContent = "";
  themeEditorFrom = "orb";
  themeEditorApp = row.slug;
  pane.hidden = false;
  document.body.classList.add("editing");
  const gen = ++editorOpenGen;
  let opened = null;
  try { opened = await editorFrameSrc(row.slug, path); }
  catch (e) { editorOpenRefused(gen, pane, state, e); return; }
  if (gen !== editorOpenGen) return;   // a newer open, or a close, outranks this answer
  themeEditorOrigin = opened.origin;
  frame.src = opened.src;
}

// --- the hosted page (gal7-5, ruling 27) ------------------------------------------------
//
// An app whose container carries a page instead of an editor still gets a pane: the hub
// hosts the board's own /apps/ directory through its editor port and the Themes face
// frames that. The document is the device's, CSP sandbox and all; the only rewrite is
// the one the hub's page door already performs on orb-page.js, so the page's fetch()
// lands on the /pageapi/ relay with the launch's token — the same pair of claims the
// phone's copy makes, read over the same socket the hub already dials. Nothing here is
// per-app: the row says has_page, the hub says where and with what.

// themePageButton is themeEditButton's sibling: the press that opens the app's own
// page in this pane, offered by the device's answer (has_page) and nobody else. An
// app with a page and an editor gets both presses; a page-only app gets this one and
// no Compose, because its author never shipped an editor to compose with.
function themePageButton(sub) {
  const slug = sub || themeFaceScope();
  const row = slug ? themeAppsRows.find((a) => a.slug === slug) : null;
  if (!row || !row.has_page || !row.page_url) return null;
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "ghost";
  btn.textContent = W("hub.editor.open-page");
  btn.title = W("hub.editor.see-the-themeapptitle-page-as-the", { themeapptitle: themeAppTitle(slug) });
  btn.onclick = () => openThemePage(row);
  return btn;
}

// pageFrameSrc is editorFrameSrc's neighbour: the same one small call for the origin
// and the launch's token, with the board's address named so the hub answers hosted —
// is this app's page hostable on this board right now. A false there is a card pulled
// or a page deleted since the row was read, and the pane says so in its own line
// rather than framing the hub's failure screen like a bug.
async function pageFrameSrc(slug, pathAndQuery) {
  const r = await hubFetch("/api/editor/origin?app=" + encodeURIComponent(slug) + "&ip=" + encodeURIComponent(themeIP));
  const j = await r.json().catch(() => ({}));
  if (!r.ok || !j || j.ok !== true || !j.data || !j.data.origin || !j.data.token) {
    throw new Error(said(j) || (W("hub.pair.http-status", { status: r.status })));
  }
  const origin = j.data.origin;
  const T = window.OrbUI && window.OrbUI.theme;
  return {
    origin: origin,
    hosted: j.data.hosted === true,
    src: pageFrameURL(origin, pathAndQuery, j.data.token, T ? T.get() : "light"),
  };
}

// pageFrameURL is the hosted page's address in the pane. The look rides in the fragment,
// #look=light|dark, the way the orb's own page opens one (settings.html's withLook) and the
// way a hosted page reads it (the gallery's index.html): a sandboxed page keeps no storage
// of its own, and the editors' ?ui= is a word no hosted page reads (owner B7, 2026-11-23).
// It is always named, so the page never falls back to the system's look over this page's.
// The fragment never reaches a server and outlives the hub's redirect off the ?et= entry.
function pageFrameURL(origin, pathAndQuery, token, look) {
  const i = pathAndQuery.indexOf("#");
  const base = i < 0 ? pathAndQuery : pathAndQuery.slice(0, i);
  const frag = i < 0 ? "" : pathAndQuery.slice(i + 1);
  return origin + base + (base.includes("?") ? "&" : "?") + "et=" + encodeURIComponent(token) +
    "#" + (frag ? frag + "&" : "") + "look=" + (look === "dark" ? "dark" : "light");
}

// openThemePage opens the pane on the page. The plumbing is the editor's — veil,
// generation counter, Close — because the pane owes an app's page the same care an
// app's editor got; the sentences differ because this is not an editor.
async function openThemePage(row) {
  const pane = $("#mn-theme-editor"), frame = $("#mn-theme-editor-frame");
  const title = $("#mn-theme-editor-title"), state = $("#mn-theme-editor-state");
  if (!pane || !frame || !row.page_url) return;
  const app = themeAppTitle(row.slug);
  const veil = $("#mn-theme-editor .edveil");
  if (veil) veil.textContent = W("hub.editor.opening-the-app-page", { app: app });
  title.textContent = W("hub.editor.app-s-page", { app: app });
  frame.setAttribute("title", W("hub.editor.app-s-page", { app: app }));
  state.textContent = "";
  pane.hidden = false;
  document.body.classList.add("editing");
  themeEditorFrom = "page";
  themeEditorApp = row.slug;
  const gen = ++editorOpenGen;
  let opened = null;
  try { opened = await pageFrameSrc(row.slug, row.page_url); }
  catch (e) { editorOpenRefused(gen, pane, state, e); return; }
  if (gen !== editorOpenGen) return;
  if (!opened.hosted) {
    editorOpenRefused(gen, pane, state, new Error(W("hub.editor.this-orb-does-not-host-app-s-page", { app: app })));
    return;
  }
  themeEditorOrigin = opened.origin;
  frame.src = opened.src;
  state.textContent = W("hub.editor.app-s-page-served-by-the-orb-and", { app: app });
}
// editorVeilSource says on the veil which editor is loading and why. The hub serves its own
// copy for the orb's release and reads the orb's off the card otherwise (editor.go,
// editorFromLibrary); /api/editor/source is the same rule's answer, so the sentence is the
// door's own. Until it answers the veil names only the app.
let editorVeilGen = 0;
async function editorVeilSource(slug) {
  const veil = $("#mn-theme-editor .edveil");
  if (!veil) return;
  const gen = ++editorVeilGen, app = themeAppTitle(slug), orb = current.name || themeIP || W("hub.editor.the-orb");
  veil.textContent = W("hub.editor.opening-the-app-editor", { app: app });
  let d = null;
  try {
    const r = await hubFetch("/api/editor/source?ip=" + encodeURIComponent(themeIP) + "&slug=" + encodeURIComponent(slug));
    const j = await r.json();
    if (j && j.ok) d = j.data;
  } catch (e) { /* the plain sentence stands */ }
  if (gen !== editorVeilGen || !d) return;
  if (d.source === "library") veil.textContent = W("hub.editor.opening-the-app-editor-hubversion", { app: app, hubversion: d.hub_version || "" });
  else if (d.relation === "newer" && d.orb_version && d.hub_version)
    veil.textContent = W("hub.editor.reading-the-app-editor-off-orb-s-3", { app: app, orb: orb, orbversion: d.orb_version, hubversion: d.hub_version });
  else veil.textContent = (d.orb_version ? W("hub.editor.reading-the-app-editor-off-orb-s", { app: app, orb: orb, orbversion: d.orb_version }) : W("hub.editor.reading-the-app-editor-off-orb-s-2", { app: app, orb: orb }));
}

// The veil's one release. A load event means a document arrived — but which one:
// closing sets src to about:blank, and that old document can fire its load AFTER a
// fresh open already set a new src, so frame.src at load time names the NEW editor,
// not the document that loaded. The loaded document answers for itself, and since S2 it
// answers across the boundary: the frame now sits on the app's own origin, so
// contentDocument is null for it (a cross-origin read yields null, not a throw — a throw
// is treated the same way). null means an editor document, or the hub's own editor error
// page, arrived on the editor origin: lift. A document we CAN see with no body children
// is the about:blank stray: ignore it. A visible document with content is any same-origin
// page still working: lift. An unanswered open leaves the veil standing, which is the truth.
(function edVeil() {
  const frame = $("#mn-theme-editor-frame");
  if (!frame) return;
  frame.addEventListener("load", () => {
    const pane = $("#mn-theme-editor"), state = $("#mn-theme-editor-state");
    let doc = null;
    try { doc = frame.contentDocument; } catch (e) { doc = null; }   // a throw is the same answer as null
    if (doc && (!doc.body || !doc.body.hasChildNodes())) return;     // the about:blank stray
    themeEditorBusy = false;   // a document that just loaded has no send under way
    if (pane) pane.classList.remove("loading");
    if (state && pane && !pane.hidden) state.textContent = "";
  });
})();

// themeEditorApp is which app the open frame belongs to, so a message from a frame
// that has since been replaced cannot file a theme under the previous app.
let themeEditorApp = "";
// themeEditorOrigin is the origin THIS PAGE opened for the app in the frame — the app's
// own origin since S2, never this page's. The bridge answers nothing from an origin it did
// not name, so the empty string between opens means "no frame is trusted here".
let themeEditorOrigin = "";
// themeEditorFrom says whose editor the open frame is: "orb" for the board in
// hand's own copy. The home view's hub copy went out with SA1's import door, so
// every frame this page opens now belongs to a board; the bridge and the close
// still ask it, so a stranger's message can never answer for an open editor.
let themeEditorFrom = "orb";
let themeSayTimer = 0;
// themeEditorBusy is the editor's own word (theme.busy) that a send is under way. The
// send is modal (owner ruling, 2026-11-03): until it answers, no door closes the pane,
// whether the editor asks, a board change resets the face, or the window is closed,
// because blanking the frame mid-send drops the upload wherever it had got to.
let themeEditorBusy = false;
window.addEventListener("beforeunload", (e) => {
  if (!themeEditorBusy) return;
  e.preventDefault();
  e.returnValue = "";
});

// closeThemeEditor puts the pane away. The arrow's token (§ED1) arrives in editorCloseFrom,
// not in an argument: the host's pins keep this closer's name exactly as the empty-argument
// contract it has always been, so the bridge writes the word the close message carried into
// that one slot and the closer reads it here. Every other way in (the operator's Close, a
// board change, the refusal page) leaves the slot empty, and gets the close this page has
// always done.
function closeThemeEditor() {
  const from = editorCloseFrom;
  editorCloseFrom = "";
  const pane = $("#mn-theme-editor"), frame = $("#mn-theme-editor-frame");
  if (!pane) return;
  if (themeEditorBusy) return;
  const wasOpen = !pane.hidden;
  pane.hidden = true;
  pane.classList.remove("loading");
  document.body.classList.remove("editing");
  const state = $("#mn-theme-editor-state");
  if (state) state.textContent = "";
  if (frame) frame.src = "about:blank";
  themeEditorApp = "";
  // Closing outranks any open still on its way to an answer (editorOpenGen) and untrusts
  // the origin it had been handed, so a late token cannot frame an editor behind a closed pane.
  themeEditorOrigin = "";
  editorOpenGen++;
  // §ED1: the arrow's way home, asked of the router before the re-read below — show() re-reads
  // the library of the view it lands on, and the card's own theme list follows either way. The
  // token must be one of this page's own four AND a view show() answers; that return value is
  // the guard, so `page` and `library`, which hold no view, leave the page standing where the
  // frame stood. Only a pane that was really open moves the page: the operator's Close, a board
  // change during boot and a click on the button that closes this pane are no destination.
  if (wasOpen && typeof from === "string" && EDITOR_FROMS.includes(from)) show(from);
  // The editor writes the card behind this page's back (its sends dial the hub
  // directly), so the list under the pane is whatever it was before the editor opened.
  // Closing re-reads it, so a theme sent from the editor is on the list the owner returns
  // to (owner report, 2026-11-03).
  if (wasOpen && themeIP) loadThemes(themeIP);
  else if (wasOpen && themeIP) loadThemes(themeIP);
}

// themeBridge is the hub page's half of the editor contract (§7.1). It is eight
// lines and it is the whole mechanism: a child asks to save, the hub dials the
// upload door it already owns, the child is told the answer.
//
// The origin check is not decoration. Since S2 the frame is a document on the APP's own
// origin, not on this page's, so "same origin as me" would now refuse the only child this
// page trusts. The check is the same claim in the new shape: the origin this page opened
// for this app (themeEditorOrigin, set from the hub's own answer) together with the window
// this page opened there. A page on another origin can postMessage here exactly as easily
// as an editor can, and this handler spends the hub's launch token on whatever it is
// handed — so it answers nothing from an origin it did not name.
async function themeBridge(ev) {
  const m = ev.data;
  if (!m || typeof m !== "object" || typeof m.type !== "string" || m.type.indexOf("theme.") !== 0) return;
  const frame = $("#mn-theme-editor-frame");
  if (!frame || ev.source !== frame.contentWindow) return;      // not our editor
  if (!themeEditorOrigin || ev.origin !== themeEditorOrigin) return;   // not this app's editor origin
  const state = $("#mn-theme-editor-state");
  // The corner note says what the hub is doing for the editor and then gets out of the
  // way: a line that is still the latest one after eight seconds is cleared.
  const say = (t) => {
    if (!state) return;
    state.textContent = t;
    clearTimeout(themeSayTimer);
    if (t) themeSayTimer = setTimeout(() => { if (state.textContent === t) state.textContent = ""; }, 8000);
  };
  const back = (payload) => {
    try { ev.source.postMessage(Object.assign({ type: "theme.status" }, payload), ev.origin); } catch (e) {}
  };
  // the editor's (or a hosted page's) own dark-mode switch: one switch for the hub and its
  // frame, so the hub follows. Only the two words are read; nothing is answered.
  if (m.type === "theme.ui") {
    const T = window.OrbUI && window.OrbUI.theme;
    if (T && (m.theme === "dark" || m.theme === "light")) T.set(m.theme, true);
    return;
  }
  // gal7-5: a hosted page's document is the app author's bytes exactly as an editor's
  // are, but it is not an editor. It may say it is ready, say it is busy, and ask the
  // pane away; save, update and import are claims it has no standing to make, because
  // opening a page never promised it the hub's send.
  if (themeEditorFrom === "page") {
    if (m.type === "theme.ready") { back({ state: "ok" }); return; }
    if (m.type === "theme.close") { editorCloseFrom = m.from; closeThemeEditor(); return; }
    if (m.type === "theme.busy") { themeEditorBusy = !!m.on; return; }
    back({ state: "error", message: W("hub.editor.this-frame-is-a-hosted-page-not-an") });
    return;
  }
  if (m.type === "theme.ready") { back({ state: "ok" }); return; }
  if (m.type === "theme.close") { editorCloseFrom = m.from; closeThemeEditor(); return; }
  if (m.type === "theme.busy") { themeEditorBusy = !!m.on; return; }
  // D43: the editor's refusal page found the orb running an older release of this app
  // than the hub's shelf carries and offers the fix. It is the Apps face's own Update
  // (the same streamed, forced install), run for the one app this pane opened, with its
  // steps in the pane's status line, and the editor reopened when it lands.
  if (m.type === "theme.update") {
    if (!themeEditorApp || m.app !== themeEditorApp || !themeIP) return;
    const pane = $("#mn-theme-editor");
    // The frame is untrusted content on its own origin (S2), so the act that writes a board
    // is asked of the person before it starts. The ask goes through the hub's own modal,
    // which is the one voice this page may ask in (jscheck_test.go), and which falls back
    // to a plain confirm when its markup is not on the page.
    if (!await askConfirm({
      title: W("hub.editor.update-the-app-app", { app: m.app }),
      body: W("hub.editor.update-the-app-app-on-name-now", { app: m.app, name: current.name || themeIP }),
      detail: W("hub.editor.the-editor-asked-for-it-orb-manager"),
      yes: W("hub.apps.update"), safe: true,
    })) { say(W("hub.editor.update-not-started")); return; }
    say(W("hub.editor.updating-app-on-themeip", { app: m.app, themeip: themeIP }));
    let ok = false;
    try {
      ok = await streamInstall(themeIP, m.app, false, null, true, false, (j, t) => { if (t) say(t); });
    } catch (e) { say(W("hub.editor.update-refused-message", { message: e.message })); return; }
    if (!ok) { say(W("hub.editor.the-update-did-not-finish-the-apps")); return; }
    // BF22: this is an install's end too, so it re-reads the Apps face like the other two
    // install-done handlers do. A row that still shows the pre-press button and a count that
    // stands until a reload is the hub contradicting the board it just wrote.
    try { await loadApps(); } catch (e) { /* the Apps face re-reads itself */ }
    say(W("hub.editor.updated-app-reopening-the-editor", { app: m.app }));
    if (pane) pane.classList.add("loading");
    frame.src = frame.src;   // a cross-origin frame cannot be reloaded from here (S2)
    return;
  }
  if (m.type !== "theme.save") return;
  if (!m.container || typeof m.container !== "string") {
    back({ state: "error", message: W("hub.editor.the-editor-sent-no-container") }); return;
  }
  const name = typeof m.name === "string" ? m.name : "";
  say(W("hub.editor.storing-name", { name: name }));
  try {
    // The bytes go to the SAME door the "Import a theme" button uses — the whole point
    // of the bridge: an app's editor buys nothing at the firmware boundary, and
    // D26/D28 verification stays where it already is.
    const bin = Uint8Array.from(atob(m.container), (c) => c.charCodeAt(0));
    const body = new Blob([bin], { type: "application/octet-stream" });
    // The send gets the install panel and its steps (owner, 2026-11-06): copied to the
    // card, checked, room made, moved into flash, restarted. The hub streams them when
    // asked for NDJSON; the last line names the id the theme was filed under.
    fpOpen();
    const ui = fpUI();
    ui.doing.textContent = W("hub.editor.sending-name-to-themeip", { name: name || W("hub.editor.the-theme"), themeip: themeIP });
    ui.log.textContent = ""; ui.bar.style.width = "0%"; ui.bar.title = ""; ui.op.textContent = "";
    ui.live.textContent = "";
    let id = "";
    const ok = await streamSteps("/api/theme/upload?ip=" + encodeURIComponent(themeIP) + "&overwrite=1",
      ui, themeIP, (j) => { if (j.action === "done") id = j.step || ""; }, body);
    if (!ok) throw new Error(gLastRefusal || W("hub.editor.the-orb-did-not-take-it-the-progress"));
    fpClose();
    say(W("hub.editor.stored-name-id", { name: name || "?", id: id || "?" }));
    back({ state: "stored", themeId: id });
    await loadThemes(themeIP);
  } catch (e) {
    say(W("hub.editor.refused-message", { message: e.message }));
    back({ state: "error", message: e.message });
  }
}

if (window.addEventListener) window.addEventListener("message", themeBridge);

// The header's dark-mode switch (ui@1/theme.js, Clock Bench phase 1 P1-10): light unless chosen,
// remembered per browser, and an editor open in the Themes pane is told of a change at once, on
// the origin this page opened it at and nowhere else.
(function wireThemeSwitch() {
  const T = window.OrbUI && window.OrbUI.theme, btn = document.getElementById("ui-theme");
  if (!T || !btn) return;
  const paint = () => { btn.textContent = W(T.get() === "dark" ? "hub.page.light-mode" : "hub.page.dark-mode"); btn.setAttribute("aria-pressed", String(T.get() === "dark")); };
  btn.onclick = () => T.toggle();
  T.on((t) => {
    paint();
    const f = $("#mn-theme-editor-frame");
    if (f && f.contentWindow && themeEditorOrigin) {
      try { f.contentWindow.postMessage({ type: "theme.ui", theme: t }, themeEditorOrigin); } catch (e) { /* the frame went away */ }
    }
  });
  paint();
})();



// themeRow builds one row with DOM APIs rather than a template string: theme names
// are bytes off the orb's card and must never be parsed as markup.
//
// FORMAT 2 gives the row two halves of one identity, and the card shows both because
// they answer different questions. The name is what the owner calls the theme — the
// string inside the container, the only thing a human types or reads. The id is
// theme_id(name), the 12 hex the orb filed it under, and it is the ONLY handle install
// and delete accept: the device has no route that takes a name, so a button that sent
// one would be refused by every orb on the market. The id goes on the row for the same
// reason try_id and staged_id match on it — when a theme fails to load, that is the
// string the orb and the operator can both point at.
function themeRow(t, state, list) {
  const li = document.createElement("li");
  // The ID photo the bake carried: the device unpacks nothing — it streams the
  // plane and this canvas does the work (themePreviewPlane). An absent preview is
  // the design's quiet answer (docs/history/theme-preview-plan.md §1): the canvas unhooks
  // itself and the row reads exactly as it did before planes existed.
  const pv = document.createElement("canvas");
  pv.className = "pv";
  pv.width = 44;
  pv.height = 44;
  pv.hidden = true;
  li.appendChild(pv);
  // The failure chip: same footprint as the plane, a "?" instead of pixels, and
  // the reason in its title. A theme with no plane shows neither chip nor canvas;
  // a theme whose read FAILED shows this and says why on hover.
  const pvq = document.createElement("span");
  pvq.className = "pvq";
  pvq.hidden = true;
  li.appendChild(pvq);
  queuePreview(pv, t, pvq);
  li.dataset.name = String(t.name || "").toLowerCase();
  li.dataset.id = t.id || "";
  const label = document.createElement("b");
  label.textContent = t.name || t.id;
  li.appendChild(label);
  const id = document.createElement("span");
  id.className = "tag id";
  id.textContent = t.id;
  id.title = W("hub.editor.the-orb-files-this-theme-under");
  li.appendChild(id);
  if (t.active) {
    const tag = document.createElement("span");
    tag.className = "tag on";
    tag.textContent = "active";
    li.appendChild(tag);
  }
  // theme-cache-plan C6: the app's choice, in the orb's flash pool or, evicted to make room
  // for another app's, on the card only until the app next opens
  if (t.chosen) {
    const pool = document.createElement("span");
    pool.className = "tag " + (t.stored ? "on" : "mut");
    pool.textContent = (t.stored ? W("hub.editor.in-the-pool") : W("hub.editor.on-the-card-only"));
    pool.title = (t.stored ? W("hub.editor.this-app-s-theme-has-a-copy-in-the") : W("hub.editor.this-app-s-theme-was-moved-out-of"));
    li.appendChild(pool);
  }
  // An overwrite leaves the name, and so the id, alone: the row can read active while
  // the card holds newer bytes than the glass is drawing. Saying so is the difference
  // between an operator who re-installs and one who waits for a face that never comes.
  if (t.changed) {
    const stale = document.createElement("span");
    stale.className = "tag upd";
    stale.textContent = W("hub.editor.update-ready-activate-to-draw-the");
    stale.title = W("hub.editor.the-installed-slot-holds-an-older");
    li.appendChild(stale);
  }
  if (!t.ok) {
    // The firmware ends the sentence with "re-bake it" when the bake is what it refuses —
    // its format, geometry version or dialect, the usual aftermath of a firmware update.
    // That row is flagged as needing a rebake; the library pass below finds its copy by
    // stem (the refused row has no name) and puts the fix in the row: Update when the
    // library's bake loads here, Rebake when it needs one too.
    const rebake = /re-bake/i.test(t.why || "");
    const bad = document.createElement("span");
    bad.className = "tag " + (rebake ? "warn" : "err");
    bad.textContent = (rebake ? W("hub.editor.needs-a-rebake") : W("hub.editor.not-loadable-why", { why: t.why || "unknown" }));
    if (rebake) {
      bad.title = W("hub.editor.this-orb-s-firmware-refuses-this", { why: t.why });
      li.dataset.rebake = "1";
    }
    li.appendChild(bad);
  }
  // The orb remembers the last install it refused and the copy boot could not load,
  // keyed by id. Without them on the row a press that did nothing looks like a press
  // that worked.
  // A refusal the theme has since outlived (it is chosen: its app wears it) is history, not a
  // fault: a first install's early seed was refused, then the theme landed (Gold, 2026-11-10).
  if (list && list.try_id === t.id && list.try_why && !t.chosen) {
    const why = document.createElement("span");
    why.className = "tag err";
    why.textContent = W("hub.editor.last-try-failed-trywhy", { trywhy: list.try_why });
    li.appendChild(why);
  }
  // Migration 1's torn-store witness, keyed by id. In owner words this is ONE
  // fact and nothing else: the last time this theme was put on the wall, the
  // store did not finish, so the wall is not wearing it. The dial draws its
  // base face, and the row's own Activate press completes the store — the
  // firmware re-files the staged copy rather than demanding a re-upload. The
  // face says that, and keeps the firmware's raw internal sentence on hover for
  // the one person who will ever need it.
  if (list && list.staged_id === t.id && list.staged_why) {
    const why = document.createElement("span");
    why.className = "tag warn";
    why.textContent = W("hub.editor.last-store-did-not-finish-press");
    why.title = list.staged_why;
    li.appendChild(why);
  }
  const use = document.createElement("button");
  use.className = "ghost";
  // D38: the verb is activate. The door behind it is still Migration 1's one
  // press — the store of a card file into the slot, and the reboot that draws
  // it — but the row is answering "put this on the wall", which is what
  // activate says and Store, beside an Install button, did not.
  use.textContent = W("hub.editor.activate");
  use.disabled = !t.ok || (t.active && !t.changed);   // a changed active row redraws on a press
  if (t.changed && t.ok) use.className = "upd";
  // Migration 1 made this the ONE press: the door answers once the copy is queued and
  // the orb reboots onto the new face when it verifies, so the press is not over when
  // the POST returns. watchThemeJob follows the row to its witness and the state line
  // says rebooting, stored, or refused — never a silent no-op.
  use.onclick = async () => {
    use.disabled = true;
    state.textContent = W("hub.editor.storing-name-queued-the-copy-takes-a", { name: t.name });
    // The POST carries the hub's whole wait: the queue ahead of the dial, the copy
    // of up to 8 MB, and the reboot witness — theme.go gives that 150 s, so the
    // page gives it 165. The order is the invariant (see the same rule on
    // pageRideBudget): when the page gives up first, the row prints Chrome's
    // "signal timed out" over an orb that is storing the theme just fine — owner,
    // 2026-10-28, on exactly this press while the page's own plane relays still
    // filled the dial's single-task httpd. The theme stored and drew; only the
    // sentence lied.
    let postRanOut = false;
    try {
      await themePost("/api/theme/install", { ip: themeIP, id: t.id }, 165000);
    } catch (e) {
      if (!waitRanOut(e)) {
        // The hub answered with its own refusal sentence — no lead held, the dial
        // unreachable at the dial. That sentence is the verdict; show it.
        state.textContent = W("hub.editor.store-refused-orbwaitwords", { orbwaitwords: orbWaitWords(e) });
        use.disabled = false;
        return;
      }
      postRanOut = true;
    }
    // Out of a wait that ran out there is no verdict yet, and the job is the orb's
    // own: follow it to its witness like every other path of this press does.
    if (postRanOut) state.textContent = W("hub.editor.storing-name-still-following-the-job", { name: t.name });
    await watchThemeJob(state, t);
    use.disabled = false;
  };
  li.appendChild(use);
  // D43 P7: a card theme that carries its design reopens in its app's editor
  const ed = t.design ? themeReopenButton(t.app, { id: t.id }) : null;
  if (ed) li.appendChild(ed);
  // The hover overlay (owner, 2026-10-26): this row is one page of the wheel,
  // and the store button is exactly what a click on the overlay presses.
  const ovEntry = { t, canvas: pv, chip: pvq, save: use };
  ovRows.push(ovEntry);
  pv.addEventListener("mouseenter", () => hoverOverlay(ovEntry));
  // Delete is the one theme action that cannot be undone from here, so it asks
  // first: the firmware's own delete is a plain unlink on the card. The ask names
  // the theme the way the operator knows it and quotes the id being removed, because
  // two rows can share a name across a re-bake and never share an id.
  const del = document.createElement("button");
  del.className = "ghost";
  del.textContent = W("hub.apps.remove-from-card");
  // D38 gives the active row's press a second consequence: removing the theme
  // its app wears lets it go (orb_theme_delete's clear tail), and the app draws
  // its base face (a reboot before v1.6.4). The ask says so BEFORE the press,
  // the answer's deactivated word drives the wait after it, and the row the
  // re-read paints shows the truth either way.
  //
  // The ask is the hub's own modal and not the browser's. A press this costly is
  // asked in the voice that knows what it costs — the browser dialog could not carry
  // the sentence below, and landed focus on OK so a stray Enter approved the deletion.
  del.onclick = async () => {
    const activeNow = !!t.active;
    if (!await askConfirm({
      title: W("hub.editor.remove-from-card"),
      body: W("hub.editor.name-id-comes-off-ip-s-card", { name: t.name, id: t.id, ip: t.ip || themeIP || W("hub.forget.this-orb") }),
      detail: (activeNow ? W("hub.editor.the-firmware-s-delete-is-a-plain") : W("hub.editor.the-firmware-s-delete-is-a-plain-2")),
      yes: W("hub.apps.remove-from-card"),
    })) return;
    del.disabled = true;
    state.textContent = W("hub.editor.removing-name", { name: t.name });
    try {
      const d = await themePost("/api/theme/delete", { ip: themeIP, id: t.id });
      // Firmware from v1.6.4 lets a worn theme go without a restart; the hub says
      // which (restarts), and only an older orb is waited for.
      if (d && d.deactivated && d.restarts !== false) {
        state.textContent = W("hub.editor.removed-name-the-dial-is-rebooting", { name: t.name });
        await themeWaitBack(state, t.name);
      }
      // Un-load the card faces BEFORE the re-read, the order the Apps face's own
      // erase button already keeps. cardChanged drops the themes mark this flow is
      // mid-way through re-drawing, so after the await the status poll's showTab
      // starts a second read over the one just painted, and the pane's rows land
      // twice. A later un-load costs nothing: the poll re-fires on the next tick.
      cardChanged();   // the Apps face draws the same card: its file listing is now this theme's shorter
      await loadThemes(themeIP);
    } catch (e) { state.textContent = W("hub.editor.remove-refused-message", { message: e.message }); del.disabled = false; }
  };
  li.appendChild(del);
  tidyRow(li, [use, ed, null, del]);
  return li;
}

// themeLibraryRows draws the app's library on the hub (K10): one row per name, a draft, a
// theme, or a theme with unsent changes, read from /api/library/entries — the same list
// the editor's Start step shows. A theme row matches a card row by the NAME inside its
// container, so a theme the card already holds says so instead of offering Install.
// Returns the number of rows drawn.
//
// A theme row's ID photo is the plane inside the hub's own copy, read off disk
// (shelfPreviewPlane), so no orb is dialed for it; a draft has no bake and so no photo.
let libThemeCount = 0;   // the state line's count, set by loadThemes with each read

// tidyRow lays a theme row out as the face's table (owner, 2026-11-04): the picture, the
// name over its tags, then the presses in fixed columns, the same verb in the same column
// on every row and an empty cell where a row has no such press. Card rows and library rows
// share the columns: [Activate | Install] [Edit] [Update | Discard changes] [Remove ...];
// a card row's Update is filled in by the library pass, which knows the newer bake.
const ROW_SLOTS = 4;
function tidyRow(li, slots) {
  li.classList.add("trow");
  const info = document.createElement("div"), tags = document.createElement("div"), acts = document.createElement("div");
  info.className = "tinfo"; tags.className = "ttags"; acts.className = "acts";
  for (const el of Array.from(li.children)) {
    if (el.tagName === "B") info.appendChild(el);
    else if (el.tagName === "SPAN" && el.classList.contains("tag")) tags.appendChild(el);
  }
  info.appendChild(tags);
  for (let i = 0; i < ROW_SLOTS; i++) {
    const b = slots[i];
    if (b) acts.appendChild(b);
    else { const e = document.createElement("span"); e.className = "slot"; acts.appendChild(e); }
  }
  for (const el of Array.from(li.children)) if (el.tagName === "BUTTON") acts.appendChild(el);   // any press no slot names
  li.append(info, acts);
}

function themeSection(title, extra) {
  const li = document.createElement("li");
  li.className = "sec";
  const h = document.createElement("b");
  h.textContent = title;
  li.appendChild(h);
  if (extra) li.appendChild(extra);
  return li;
}

function themeLibraryRows(app, deviceRows, state, entries) {
  entries = Array.isArray(entries) ? entries : [];
  const list = $("#mn-themes");
  if (!entries.length || !list || !app) return 0;
  const onCard = {};   // name -> the card copy's bake serial and bake time
  for (const t of deviceRows) if ((t.app || "clock") === app) onCard[String(t.name || "").toLowerCase()] = { serial: t.serial || -1, baked: t.baked || 0, worn: !!t.chosen };
  const edRow = themeAppsRows.find((a) => a.slug === app);
  const canEdit = !!(edRow && edRow.has_editor && edRow.editor_url);
  const stale = entries.filter((e) => e.theme && e.theme.stale);
  let rb = null;
  if (stale.length && canEdit) {
    rb = document.createElement("button");
    rb.className = "ghost";
    rb.textContent = W("hub.editor.rebake-all-stales", { stales: stale.length });
    rb.title = W("hub.editor.open-the-themeapptitle-editor-and", { themeapptitle: themeAppTitle(app) });
    rb.onclick = () => openThemeEditor(edRow, { rebake: true });
  }
  list.appendChild(themeSection(W("hub.editor.in-the-hub-library"), rb));
  const forget = async (e, what, btn) => {
    btn.disabled = true;
    try {
      const r = await hubFetch("/api/library/forget?app=" + encodeURIComponent(app) + "&name=" + encodeURIComponent(e.name) + "&what=" + what, { method: "POST" });
      const d = await r.json().catch(() => null);
      if (!d || !d.ok) throw new Error(said(d) || (W("hub.pair.http-status", { status: r.status })));
      state.textContent = (what === "draft" ? W("hub.editor.discarded-the-unsent-changes-to-name", { name: e.name }) : W("hub.editor.name-removed-from-the-hub-library", { name: e.name }));
      loadThemes(themeIP);
    } catch (x) {
      state.textContent = W("hub.editor.the-hub-refused-it-message", { message: x.message });
      btn.disabled = false;
    }
  };
  let n = 0;
  for (const e of entries) {
    n++;
    const th = e.theme || null;
    const f = th ? { file: th.file || th.stem + ".orbtheme", title: e.name, bytes: th.bytes } : null;
    const li = document.createElement("li");
    if (th) {
      const pv = document.createElement("canvas");
      pv.className = "pv";
      pv.width = 44;
      pv.height = 44;
      pv.hidden = true;
      li.appendChild(pv);
      const pvq = document.createElement("span");
      pvq.className = "pvq";
      pvq.hidden = true;
      li.appendChild(pvq);
      shelfPreviewPlane(pv, pvq, th.stem);
    } else {
      // a draft has no bake to read a plane from; its editor saved a picture beside it
      const tb = e.draft && e.draft.extra && e.draft.extra.thumb;
      if (typeof tb === "string" && /^data:image\/(jpeg|png);base64,/.test(tb)) {
        const im = document.createElement("img");
        im.className = "pv";
        im.src = tb;
        im.alt = "";
        li.appendChild(im);
      }
    }
    const label = document.createElement("b");
    label.textContent = e.name;
    li.appendChild(label);
    const tag = (text, cls, tip) => {
      const t = document.createElement("span");
      t.className = "tag" + (cls ? " " + cls : "");
      t.textContent = text;
      if (tip) t.title = tip;
      li.appendChild(t);
    };
    if (!th) tag("draft", "mut", W("hub.editor.saved-in-the-editor-never-baked-edit"));
    else if (th.stale) tag(W("hub.editor.needs-a-rebake"), "warn", W("hub.editor.an-orb-on-the-current-firmware-would", { stale: th.stale }));
    else tag((e.state === "changed" ? W("hub.editor.theme-unsent-changes") : W("hub.editor.theme")), e.state === "changed" ? "warn" : "",
      (e.state === "changed" ? W("hub.editor.changes-saved-in-the-editor-that") : W("hub.editor.baked-in-the-hub-library")));
    if (th && th.made_with) tag(W("hub.editor.made-with-madewith", { madewith: th.made_with }), "mut", W("hub.editor.the-editor-release-that-made-this"));
    const card = onCard[e.name.toLowerCase()], cardSerial = card ? card.serial : 0;
    const orbLabel = current.name || themeIP || W("hub.forget.this-orb");
    // A different serial is a different bake, not a newer one: a flights serial is its
    // content's hash. Which bake is newer is the header's bake time (word 10), which the orb
    // reports on each card row; Update is offered only when both carry one and the library's
    // is later. An older library copy says so and offers nothing (owner report, 2026-11-05:
    // the shelf's v1.2.4 Modern offered itself as an Update over the card's v1.2.6). When
    // either side has no bake time the hub cannot order them, and says only that they differ.
    // the card's copy of this entry when the orb refuses it for its bake (themeRow flags it)
    const refusedLi = e.id ? list.querySelector('li.trow[data-rebake][data-id="' + CSS.escape(e.id) + '"]') : null;
    const fixes = !!(refusedLi && th && !th.stale);   // this bake loads where the card's is refused
    const differs = !!(th && !th.stale && cardSerial > 0 && th.serial && th.serial !== cardSerial);
    const timed = differs && th.baked > 0 && card.baked > 0 && th.baked !== card.baked;
    const newer = (timed && th.baked > card.baked) || fixes;
    const older = timed && th.baked < card.baked;
    const unsure = differs && !timed;
    // Update belongs to the card's row (owner, 2026-11-04): that is the copy being updated,
    // from this one. The library row only says it is the newer of the two.
    const cardLi = refusedLi || (newer || unsure ? list.querySelector('li.trow[data-name="' + CSS.escape(e.name.toLowerCase()) + '"]') : null);
    if (refusedLi && !fixes) tag(W("hub.editor.needs-a-rebake-for-orblabel", { orblabel: orbLabel }), "warn", W("hub.editor.this-orb-s-firmware-refuses-its-copy"));
    else if (older) tag(W("hub.editor.older-than-orblabel-s-copy", { orblabel: orbLabel }), "mut", W("hub.editor.this-orb-s-card-holds-a-later-bake"));
    else if (unsure) tag(W("hub.editor.differs-from-orblabel-s-copy", { orblabel: orbLabel }), "mut", W("hub.editor.the-two-are-different-bakes-and-one"));
    else if (newer) {
      tag(W("hub.editor.newer-than-orblabel-s-copy", { orblabel: orbLabel }), "mut", W("hub.editor.this-orb-s-card-holds-an-older-bake"));
      if (cardLi) {
        const u = document.createElement("span");
        u.className = "tag upd";
        u.textContent = W("hub.editor.update-available");
        u.title = W("hub.editor.the-hub-library-holds-a-newer-bake");
        cardLi.querySelector(".ttags").appendChild(u);
      }
    } else if (th && cardSerial) tag(W("hub.editor.on-name", { name: current.name || themeIP || W("hub.forget.this-orb") }), "mut", W("hub.editor.this-orb-s-card-holds-a-theme-by"));
    if (th) tag(W("hub.editor.bytes-kb", { bytes: Math.round((th.bytes || 0) / 1024) }), "mut");
    let ed = null, dc = null;
    if (canEdit && (e.draft || (th && th.can_reopen))) {
      ed = document.createElement("button");
      ed.type = "button";
      ed.className = "ghost";
      ed.textContent = W("hub.editor.edit");
      ed.title = (e.state === "changed" ? W("hub.editor.open-it-in-the-themeapptitle-editor-2", { themeapptitle: themeAppTitle(app) }) : W("hub.editor.open-it-in-the-themeapptitle-editor-3", { themeapptitle: themeAppTitle(app) }));
      ed.onclick = () => openThemeEditor(edRow, { entry: e.name });
      li.appendChild(ed);
      // the refused card copy's own fix when this bake will not do: bake it again in the editor
      const cardActs = refusedLi && !fixes && refusedLi.querySelector(".acts");
      if (cardActs && cardActs.children[1] && cardActs.children[1].classList.contains("slot")) {
        const rb2 = document.createElement("button");
        rb2.type = "button";
        rb2.className = "upd";
        rb2.textContent = W("hub.editor.rebake");
        rb2.title = W("hub.editor.open-it-in-the-themeapptitle-editor", { themeapptitle: themeAppTitle(app) });
        rb2.onclick = () => openThemeEditor(edRow, { entry: e.name });
        cardActs.replaceChild(rb2, cardActs.children[1]);
      }
    }
    let inst = null;
    if (th && !th.stale && (!cardSerial || newer || unsure)) {
      const over = newer || unsure;   // both send over the card's copy
      // an upgrade of a card copy its app does not wear leaves the app on the one it wears
      const keep = over && card && !card.worn;
      // the button keeps its own name: `inst` is cleared below once it moves onto the card's row,
      // and a handler reading `inst` then threw on its first line after the confirm (owner, 2026-11-05)
      const btn = inst = document.createElement("button");
      inst.className = newer ? "upd" : "ghost";
      inst.textContent = newer ? W("hub.apps.update") : unsure ? W("hub.editor.replace") : W("hub.apps.install");
      // OS v1.6.0+: a store chooses the theme and the app wears it, no restart; an upgrade of
      // a theme its app does not wear (keep) only replaces the card's copy
      const wears = (keep ? (" " + W("hub.editor.its-app-keeps-the-theme-it-wears")) : (" " + W("hub.editor.themeapptitle-wears-it-with-no", { themeapptitle: themeAppTitle(app) })));
      inst.title = (newer ? W("hub.editor.replace-this-orb-s-copy-with-the-hub", { wears: wears }) : (unsure ? W("hub.editor.send-the-hub-library-s-bake-over", { wears: wears }) : W("hub.editor.send-this-theme-to-the-orb-in-hand", { wears: wears })));
      inst.onclick = async () => {
        if (!themeIP) { state.textContent = W("hub.apps.no-orb-in-hand-connect-one-first"); return; }
        const orbName = current.name || themeIP;
        if (typeof askConfirm === "function" && !await askConfirm({
          title: (newer ? W("hub.editor.update-title", { title: f.title || f.file }) : (unsure ? W("hub.editor.replace-title", { title: f.title || f.file }) : W("hub.editor.install-title", { title: f.title || f.file }))),
          body: (keep ? W("hub.editor.orbname-s-card-gets-the-newer-title", { orbname: orbName, title: f.title || f.file, themeapptitle: themeAppTitle(app) }) : (newer ? W("hub.editor.orbname-gets-the-newer-title", { orbname: orbName, title: f.title || f.file, themeapptitle: themeAppTitle(app) }) : (unsure ? W("hub.editor.orbname-s-copy-of-title-is-replaced", { orbname: orbName, title: f.title || f.file, themeapptitle: themeAppTitle(app) }) : W("hub.editor.orbname-gets-title-themeapptitle", { orbname: orbName, title: f.title || f.file, themeapptitle: themeAppTitle(app) })))),
          detail: W("hub.editor.no-restart-the-app-changes-its-look") + " " + W("hub.editor.theme-install-confirm-body", { orb: orbName, caps: (function () { const ta = ((libCache && libCache.apps) || []).find((x) => x.slug === app); if (!ta) return W("hub.apps.caps-unknown"); return Array.isArray(ta.caps) ? capSentence(ta.caps) : capSentence([]); })() }),
          yes: (newer ? W("hub.apps.update") : (unsure ? W("hub.editor.replace") : W("hub.apps.install"))),
        })) return;
        btn.disabled = true;
        fpOpen();
        const ui = fpUI();
        ui.doing.textContent = W("hub.editor.installing-title-on-themeip", { title: f.title || f.file, themeip: themeIP });
        ui.log.textContent = ""; ui.bar.style.width = "0%"; ui.bar.title = "";
        ui.op.textContent = "pushing"; ui.live.textContent = "";
        state.textContent = W("hub.editor.installing-title-the-file-is", { title: f.title || f.file });
        // The push streams its steps exactly like an app install: the bar moves
        // with the bytes, and the panel is the single place a refusal is read.
        // §63: a theme whose app is not on this orb files and chooses for later, and the
        // hub says so on its done line — the offer to install the app is this face's, so
        // the step is caught here rather than left in the log an operator has to unfold.
        let appMissing = "";
        const okPush = await streamSteps("/api/library/push?kind=theme&name="
          + encodeURIComponent(String(f.file).replace(/\.orbtheme$/i, ""))
          + "&ip=" + encodeURIComponent(themeIP) + (over ? "&overwrite=1" : "") + (keep ? "&keep=1" : ""),
          ui, themeIP, (j) => { if (j.app_missing) appMissing = j.app_missing; });
        if (!okPush) {
          state.textContent = W("hub.editor.install-refused-read-the-progress");
          btn.disabled = false;
          return;
        }
        try {
          // The push answers done only once the orb has stored the theme and come back from
          // its reboot, so this wait is a belt: it returns on the first answer.
          state.textContent = W("hub.editor.title-is-stored-and-the-orb-is-back", { title: f.title || f.file });
          await themeWaitBack(state, f.title || f.file);
          fpClose();
          await loadThemes(themeIP);
        } catch (e) {
          ui.doing.textContent = W("hub.editor.theme-install-refused");
          ui.log.textContent = "\u2717 " + e.message;   // the panel stays open with its reason
          state.textContent = W("hub.editor.install-refused-message", { message: e.message });
          btn.disabled = false;
        }
        if (appMissing) {
          // The hub names the app's title when its shelf carries the .orbapp; the slug is
          // the honest fallback when it does not, and the offer only stands when the shelf
          // HAS the app — the hub cannot install what it does not hold.
          const a = ((libCache && libCache.apps) || []).find((x) => x.slug === appMissing);
          const aTitle = (a && a.title) || appMissing;
          if (a && typeof askConfirm === "function" && await askConfirm({
            title: W("hub.editor.install-atitle-2", { atitle: aTitle }),
            body: W("hub.editor.title-is-on-orbname-s-card-but", { title: f.title || f.file, orbname: orbName, atitle: aTitle }),
            detail: W("hub.editor.installing-it-puts-atitle-on-the", { atitle: aTitle }) + " " + W("hub.editor.app-install-confirm-body", { orb: orbName, caps: a ? (Array.isArray(a.caps) ? capSentence(a.caps) : capSentence([])) : W("hub.apps.caps-unknown") }),
            yes: W("hub.editor.install-atitle", { atitle: aTitle }),
          })) {
            state.textContent = W("hub.editor.installing-atitle-on-themeip", { atitle: aTitle, themeip: themeIP });
            let okApp = false;
            try {
              okApp = await streamInstall(themeIP, appMissing, false, null, true, false,
                (j, t) => { if (t) state.textContent = t; });
            } catch (e) { state.textContent = W("hub.editor.atitle-install-refused-message", { atitle: aTitle, message: e.message }); }
            if (!okApp) { state.textContent = W("hub.editor.atitle-did-not-install-the-apps-face", { atitle: aTitle }); return; }
            state.textContent = W("hub.editor.atitle-installed-re-reading-the-card", { atitle: aTitle });
            await loadThemes(themeIP);
            try { await loadApps(); } catch (e) { /* the Apps face re-reads itself */ }
          }
        }
      };
      const cardActs = cardLi && cardLi.querySelector(".acts");
      if (over && cardActs && cardActs.children[2]) {
        cardActs.replaceChild(inst, cardActs.children[2]);   // the card row's empty third column
        inst = null;
      } else li.appendChild(inst);
    }
    if (e.state === "changed") {
      dc = document.createElement("button");
      dc.className = "ghost";
      dc.textContent = W("hub.editor.discard-changes");
      dc.title = W("hub.editor.drop-the-unsent-changes-and-keep-the");
      dc.onclick = () => forget(e, "draft", dc);
      li.appendChild(dc);
    }
    const rm = document.createElement("button");
    rm.className = "ghost";
    rm.textContent = W("hub.apps.remove-from-hub-library");
    rm.title = (th ? W("hub.editor.take-name-out-of-this-hub-s-library", { name: e.name }) : W("hub.editor.take-name-out-of-this-hub-s-library-2", { name: e.name }));
    rm.onclick = async () => {
      if (typeof askConfirm === "function" && !await askConfirm({
        title: W("hub.editor.remove-it-from-the-hub-library"),
        body: (th ? W("hub.editor.name-and-its-baked-theme-are-removed", { name: e.name }) : W("hub.editor.name-is-removed-from-the-hub", { name: e.name })),
        detail: W("hub.editor.an-orb-already-drawing-it-keeps"),
        yes: W("hub.editor.remove-from-library"),
      })) return;
      forget(e, "all", rm);
    };
    li.appendChild(rm);
    tidyRow(li, [inst, ed, dc, rm]);
    list.appendChild(li);
  }
  return n;
}

// themeWaitBack waits out a press that reboots the board: the silence IS the
// answer's second half, so the poll just asks for the list until the orb
// answers again. Two and a half minutes, then the caller re-reads anyway and
// the rows say whatever is true.
async function themeWaitBack(state, name) {
  for (let n = 0; n < 100; n++) {
    await new Promise((res) => setTimeout(res, 1500));
    try { await themePost("/api/theme/list", { ip: themeIP }, 45000); return; }
    catch (e) { state.textContent = W("hub.editor.name-is-away-the-orb-is-rebooting-n", { name: name, n: n * 1.5 | 0 }); }
  }
}

// watchThemeJob follows one row after a store, from the queue ack to the witness the
// firmware leaves behind. Migration 1 made store the one press: the door answers as soon
// as the job is queued, the device then spends seconds copying and reboots onto the new
// face. A press without this follow-up is the silent button this card shipped with: the
// row never changed on screen and the operator could not tell a running copy from a dead
// button. The outcome always names the firmware's own reason: the drawn name for a
// landing, the list's try witness for a refusal, the staged witness for a torn store, and
// a re-read prompt when the orb stays quiet past two minutes.
async function watchThemeJob(state, t) {
  for (let n = 0; n < 100; n++) {
    await new Promise((res) => setTimeout(res, n < 60 ? 1200 : 3000));
    let d;
    // 45 s, the same page budget loadThemes carries: this poll rides the same card
    // walk (hub budget 30 s on a cold FatFs cache), and at the old 20 s default a
    // slow walk on a live board read as the mid-reboot miss one line below.
    try { d = await themePost("/api/theme/list", { ip: themeIP }, 45000); }
    catch (e) { state.textContent = W("hub.editor.storing-name-the-orb-is-mid-reboot", { name: t.name }); continue; }
    if (d.job_busy) { state.textContent = W("hub.editor.storing-name-the-copy-is-running-n-s", { name: t.name, n: n }); continue; }
    if (d.try_id === t.id && d.try_why) {
      state.textContent = W("hub.editor.could-not-store-name-trywhy", { name: t.name, trywhy: d.try_why });
      // Re-read the rows: since §31 the orb marks an undrawable bundle not-loadable
      // at the list itself, so a refusal is very likely already a greyed Store button
      // and a reason tag on this row. An operator who watches only the state line
      // should not have to press Re-read to see the verdict that produced it.
      await loadThemes(themeIP);
      return;
    }
    if (d.staged_id === t.id) {
      state.textContent = W("hub.editor.the-last-store-of-name-did-not", { name: t.name });
      return;
    }
    if (d.active === t.name) {
      state.textContent = W("hub.editor.the-dial-is-drawing-name", { name: t.name });
      await loadThemes(themeIP);
      return;
    }
    const row = (d.themes || []).find((x) => x.id === t.id);
    if (row && row.chosen) {            // OS v1.6.0+: chosen, no restart
      state.textContent = W("hub.editor.name-is-chosen-its-app-wears-it", { name: t.name });
      await loadThemes(themeIP);
      return;
    }
    if (row && row.stored) {            // older firmware: the store reboots onto it
      state.textContent = W("hub.editor.stored-name-the-orb-is-rebooting", { name: t.name });
      continue;
    }
    state.textContent = W("hub.editor.storing-name-finished-without-its", { name: t.name });
    await loadThemes(themeIP);
    return;
  }
  state.textContent = W("hub.editor.storing-name-still-going-after-two", { name: t.name });
}

// The preview overlay: a thumbnail is 44 px and a bake is judged on a dial.
// Hovering a row's plane lifts it to 264 px in a fixed card over the panel,
// captioned with its own gestures: the wheel pages theme by theme through the
// list, a click stores the one on screen by pressing that row's own Store
// button — the same disabled states, the same watchThemeJob follow-up, one
// implementation and never a second copy of the press. It draws the row's own
// decoded canvas, so hovering asks the device for nothing; a plane still in
// the queue shows the overlay's spinner until the row lands its pixels.
const ovRows = [];        // { t, canvas, chip, save } in list order, rebuilt per load
let ovEl = null;
let ovCanvas = null;
let ovCap = null;
let ovIdx = -1;
let ovPoll = 0;

function ensureOverlay() {
  if (ovEl) return;
  ovEl = document.createElement("div");
  ovEl.id = "pvov";
  ovCanvas = document.createElement("canvas");
  const sp = document.createElement("div");
  sp.className = "spin";
  ovCap = document.createElement("div");
  ovCap.className = "cap";
  ovEl.appendChild(ovCanvas);
  ovEl.appendChild(sp);
  ovEl.appendChild(ovCap);
  document.body.appendChild(ovEl);
  ovEl.addEventListener("wheel", (e) => {
    e.preventDefault();
    const d = e.deltaY > 0 ? 1 : e.deltaY < 0 ? -1 : (e.deltaX > 0 ? 1 : e.deltaX < 0 ? -1 : 0);
    if (d) showOverlay(ovIdx + d);
  }, { passive: false });
  ovEl.addEventListener("click", () => {
    const r = ovRows[ovIdx];
    if (r && r.save && !r.save.disabled) r.save.click();
  });
  ovEl.addEventListener("mouseleave", hideOverlay);
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") hideOverlay(); });
}

function showOverlay(i) {
  if (!ovRows.length) return;
  ensureOverlay();
  ovIdx = ((i % ovRows.length) + ovRows.length) % ovRows.length;
  const r = ovRows[ovIdx];
  const ready = r.canvas && !r.canvas.hidden && r.canvas.width > 0;
  const failed = r.chip && !r.chip.hidden && r.chip.textContent.trim() === "?";
  ovEl.classList.add("on");
  ovEl.classList.toggle("waiting", !ready && !failed);
  if (ready) {
    ovCanvas.width = r.canvas.width;
    ovCanvas.height = r.canvas.height;
    ovCanvas.getContext("2d").drawImage(r.canvas, 0, 0);
  }
  const why = (r.t.active ? W("hub.editor.the-dial-is-already-drawing-it") : (!r.t.ok ? W("hub.editor.not-loadable-nothing-to-store") : (failed ? W("hub.editor.this-read-failed-retry-it-on-the-row") : W("hub.editor.scroll-previous-next-theme-click"))));
  ovCap.textContent = "";
  const b = document.createElement("b");
  b.textContent = r.t.name;
  const hint = document.createElement("span");
  hint.textContent = W("hub.editor.ovidx-of-ovrows-why", { ovidx: ovIdx + 1, ovrows: ovRows.length, why: why });
  ovCap.appendChild(b);
  ovCap.appendChild(hint);
}

function hideOverlay() {
  ovIdx = -1;
  if (ovPoll) { clearInterval(ovPoll); ovPoll = 0; }
  if (ovEl) { ovEl.classList.remove("on"); ovEl.classList.remove("waiting"); }
}

function hoverOverlay(row) {
  const i = ovRows.indexOf(row);
  if (i < 0) return;
  showOverlay(i);
  if (!ovPoll) ovPoll = setInterval(() => {
    if (ovIdx < 0 || !ovEl || !ovEl.classList.contains("on")) { hideOverlay(); return; }
    const r = ovRows[ovIdx];
    if (r && r.canvas && !r.canvas.hidden) showOverlay(ovIdx);   // the plane landed: stop waiting
  }, 350);
}

$("#mn-rescan").onclick = async () => {
  if (!themeIP) return;
  const state = $("#mn-themestate");
  state.textContent = W("hub.editor.asking-the-orb-to-re-read-its-card");
  // The hub's rescan now rides a lane held by its own streams, and the 45 s
  // window below prices that ride. The outer retry is the belt for the shape
  // the hub cannot wait out: a board that refused the press outright.
  for (let tries = 0; ; tries++) {
    try {
      await themePost("/api/theme/rescan", { ip: themeIP }, 45000);
      break;
    } catch (e) {
      const why = e && e.message ? e.message : String(e);
      if (tries >= 2 || why.indexOf("orb busy") < 0) {
        state.textContent = W("hub.editor.refused-why", { why: why });
        return;
      }
      state.textContent = W("hub.editor.the-card-is-mid-transfer-waiting-to");
      await new Promise((r) => setTimeout(r, 2300));
    }
  }
  await loadThemes(themeIP);
};

// A .orbtheme exported from the Theme Editor goes straight to the orb. The hub never
// writes it to disk, so there is no dropped-file state to reason about afterwards.
//
// There is no name to type. FORMAT 2 files an upload under the name baked INSIDE the
// container — the orb reads it out of the header and names the card file sha256(name)
// [:12] — so a name entered here would either be ignored by the device or, worse, be
// shown to the operator as the theme's name while the card filed it as something else.
// The hub reads the real name back out of the file and reports it in the reply, which is
// what this says after a send.
// §32: the send is watched end to end. The button PRECHECKS the container against the
// card before any bytes dial the orb — a duplicate asks here, inline, not after
// megabytes have crossed the room. A replacement press ships the SAME file the
// precheck just named (no dialog, no re-pick, no browser popup), and while the POST
// blocks, the status line polls /api/theme/upload-status so every phase — hub
// dialing, orb filing, store copying — says its own word. The final sentence quotes
// the hub's store witness: under Migration 1 a stored theme reboots the orb onto
// itself; a torn one boots the base face until one re-store.
let pendingReplace = null;   // {f} — the file the precheck stopped, awaiting the second press
let sendWatchTimer = null;
$("#mn-up-btn").onclick = () => {
  if (pendingReplace) {
    const f = pendingReplace.f;
    const tok = pendingReplace.commit || "";
    pendingReplace = null;
    // The short road when the refusal staged one: the bytes the orb refused are
    // already verified on its card, so the replace spends the token instead of
    // pushing the file again. A refused or stale commit falls back to the full
    // replace inside commitTheme — the press is for the theme, not for a road.
    if (tok) commitTheme(f, tok, $("#mn-up-state"));
    else uploadTheme(f, true, $("#mn-up-state"));
    return;
  }
  $("#mn-fw-file").click();
};

// #21: one line naming where a library is, in startup's own words (LibStatusLines, so the
// screen and the log cannot disagree), and where the hub writes when that is elsewhere (a
// read-only resolved directory falls back to the user config dir). kind: "themes" | "apps".
function libWhere(el, data, kind) {
  if (!el || !data) return;
  const line = (Array.isArray(data.status) ? data.status : []).find((l) => l.indexOf(kind + " =") >= 0 || l.indexOf("no " + kind + " directory") >= 0) || "";
  const dir = kind === "themes" ? data.themesDir : data.appsDir;
  const writes = kind === "themes" ? data.writableThemesDir : data.writableAppsDir;
  el.textContent = (writes && writes !== dir ? W("hub.library.replace-writes-to-writes", { replace: line.replace(/^library: /, ""), writes: writes }) : W("hub.library.replace", { replace: line.replace(/^library: /, "") }));
  el.hidden = !el.textContent;
}

function watchSendState(ip, st, f) {
  stopSendWatch();
  const words = {
    uploading: (d) => W("hub.library.sending-to-the-orb-sent-of-total-b", { sent: Math.floor((d.sent || 0) * 100 / (d.total || 1)), total: d.total || 0 }),
    queued: () => W("hub.library.on-the-orb-store-armed-copy-next"),
    storing: () => W("hub.library.storing-its-app-puts-it-on-the-dial"),
    duplicate: () => W("hub.library.the-card-holds-a-different-f-press", { f: f && f.name }),
    rejected: (d) => (d.note ? W("hub.library.the-orb-refused-the-upload-note", { note: said(d, "note") }) : W("hub.orb.the-orb-refused-the-upload"))
  };
  sendWatchTimer = setInterval(async () => {
    try {
      // hubFetch, not getJSON: /api/theme/upload-status is behind the control
      // gate, and a poll that carries no token dies in the catch below exactly
      // like the update bar once did.
      const r = await hubFetch("/api/theme/upload-status?ip=" + encodeURIComponent(ip));
      const j = await r.json().catch(() => ({}));
      if (!r.ok || !j || j.ok !== true) return;
      const d = j.data;
      if (d && words[d.phase]) st.textContent = words[d.phase](d);
    } catch (e) { /* a lost poll is noise; the POST's own answer settles it */ }
  }, 700);
}
function stopSendWatch() { if (sendWatchTimer) { clearInterval(sendWatchTimer); sendWatchTimer = null; } }
function storeVerdictSentence(d, f) {
  if (d.store === "torn")
    return W("hub.library.the-copy-tore-before-its-header-the");
  if (d.store === "refused") return W("hub.library.the-store-refused-storenote", { storenote: d.store_note || W("hub.library.no-reason-from-the-orb") });
  if (d.store === "lost") return W("hub.library.filed-on-the-card-the-store-outcome");
  return W("hub.library.stored-its-app-wears-it");
}
$("#mn-fw-file").onchange = async (e) => {
  const f = e.target.files && e.target.files[0];
  const st = $("#mn-up-state");
  e.target.value = "";
  if (!f) return;
  const bad = pickedAs(f, [".orbtheme"], W("hub.library.a-theme"));
  if (bad) { st.textContent = bad; return; }
  if (!themeIP) { st.textContent = W("hub.library.load-an-orb-first"); return; }
  pendingReplace = null;
  st.textContent = W("hub.library.asking-the-orb-about-name", { name: f.name });
  try {
    const pre = await hubFetch("/api/theme/upload?ip=" + encodeURIComponent(themeIP) + "&precheck=1",
      { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: f });
    const pj = await pre.json().catch(() => ({}));
    if (pre.ok && pj.ok && pj.data && pj.data.duplicate) {
      pendingReplace = { f };
      st.textContent = (pj.data.note ? W("hub.library.name-is-already-on-the-card-as-a", { name: pj.data.name || f.name, note: said(pj.data, "note") }) : W("hub.library.name-is-already-on-the-card-as-a-2", { name: pj.data.name || f.name }));
      return;
    }
  } catch (err) { /* a hub that cannot answer the question does not veto the send; the device still decides */ }
  st.textContent = W("hub.library.sending-size-b", { size: f.size });
  watchSendState(themeIP, st, f);
  try {
    const r = await hubFetch("/api/theme/upload?ip=" + encodeURIComponent(themeIP),
      { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: f });
    const j = await r.json().catch(() => ({}));
    stopSendWatch();
    if (!r.ok || j.ok === false) {
      // The late refusal the serial-only precheck cannot see (same name, same
      // serial, different payload CRCs). Same inline second press — the prompt
      // that used to be a browser dialog stealing the page. The refusal now
      // usually carries a commit token too: the orb verified these bytes, kept
      // the copy on its card, and offers to file the keep for an empty POST.
      // The token lives on the hold so the second press can take the short road;
      // a refusal without one (older firmware) keeps the re-upload it always was.
      const why = said(j) || (W("hub.pair.http-status", { status: r.status }));
      if (why.indexOf("already on the card") >= 0) {
        pendingReplace = { f, commit: j.commit || "" };
        st.textContent = (j.commit ? W("hub.library.the-orb-refused-why-press-import-a", { why: why }) : W("hub.library.the-orb-refused-why-press-import-a-2", { why: why }));
        return;
      }
      throw new Error(why);
    }
    const d = j.data || {};
    st.textContent = W("hub.library.stored-name-id-storeverdictsentence", { name: d.name || "?", id: d.id || "?", storeverdictsentence: storeVerdictSentence(d, f) });
    await loadThemes(themeIP);
  } catch (err) { stopSendWatch(); st.textContent = W("hub.library.upload-failed-message", { message: err.message }); }
};

// uploadTheme pushes the file, with the firmware's ?overwrite=1 set only on the second
// press of the inline replace prompt above. It watches the same status witness the
// button's first press armed, and reports the hub's store verdict, not a hope.
async function uploadTheme(f, overwrite, st) {
  st.textContent = W("hub.library.replacing-size-b", { size: f.size });
  watchSendState(themeIP, st, f);
  try {
    const r = await hubFetch("/api/theme/upload?ip=" + encodeURIComponent(themeIP) + (overwrite ? "&overwrite=1" : ""),
      { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: f });
    const j = await r.json().catch(() => ({}));
    stopSendWatch();
    if (!r.ok || j.ok === false) throw new Error(said(j) || (W("hub.pair.http-status", { status: r.status })));
    const d = j.data || {};
    st.textContent = W("hub.library.replaced-name-id", { name: d.name || "?", id: d.id || "?", storeverdictsentence: storeVerdictSentence(d, f) });
    await loadThemes(themeIP);
  } catch (err) { stopSendWatch(); st.textContent = W("hub.library.upload-failed-message", { message: err.message }); }
}

// commitTheme spends a duplicate refusal's one-shot token: POST /api/theme/commit
// with an empty crossing, which files the copy the orb already verified and staged,
// and queues the same store an overwrite upload would. The status line says which
// road is being taken and, when the token turns out stale (410: a reboot, a card
// swap, another upload since), the file ships the long way instead — the operator
// confirmed the replacement, and a dead token must not quietly cancel it.
async function commitTheme(f, tok, st) {
  st.textContent = W("hub.library.filing-the-copy-already-on-the-orb");
  try {
    const r = await hubFetch("/api/theme/commit", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ip: themeIP, commit: tok })
    });
    const j = await r.json().catch(() => ({}));
    if (!r.ok || j.ok === false) throw new Error(said(j) || (W("hub.pair.http-status", { status: r.status })));
    const d = j.data || {};
    st.textContent = (d.reboot === "automatic" ? W("hub.library.replaced-name-id-from-the-copy-on", { name: f.name, id: d.id || "?" }) : W("hub.library.replaced-name-id-from-the-copy-on-2", { name: f.name, id: d.id || "?" }));
    await loadThemes(themeIP);
  } catch (err) {
    st.textContent = W("hub.library.commit-refused-message-sending-the", { message: err.message });
    uploadTheme(f, true, st);
  }
}

// ---- remembered orb ---------------------------------------------------------
// The hub remembers the address it last had an orb at — learned over USB or typed in
// — so the operator does not retype it every launch. It is a pre-fill, not a
// decision: nothing is dialled until Load is pressed, which is the act that registers
// the address with the proxy in the first place.
async function prefillOrbIP() {
  const el = $("#mn-ip");
  if (!el || el.value.trim()) return;
  try {
    const d = await getJSON("/api/orb/known");
    if (d && d.ip && !el.value.trim()) el.value = d.ip;
    const ad = $("#ad-ip");
    if (ad && d && d.ip && !ad.value.trim()) ad.value = d.ip;
  } catch (e) { /* a hub with no history is the normal first run */ }
}

// ---- status polling, with backoff -------------------------------------------
// A fixed poll is rude to a device whose httpd is single-worker and busy, and it is
// also how a loop keeps hammering an orb that has left the network. So: poll while it
// answers, and double the gap on each miss up to a cap, resetting the moment it
// answers again.
let pollTimer = null;
let pollDelay = 15000;

function startPolling(ip) {
  clearTimeout(pollTimer);
  const tick = async () => {
    const row = $("#mn-curfw");
    if (!row) return; // the card was cleared; stop rather than dial unbidden
    try {
      const st = await readDeviceJSON(await hubFetch("/orb/" + ip + "/api/v1/status"));
      current.auth = st.auth === 1;
      if (typeof pairAuthSeen === "function") pairAuthSeen(current.auth);
      // A stamp that moved is a board that rebooted into other firmware (an update this
      // page started, or one from anywhere else). Every face drawn against the old stamp
      // is stale, the Apps face's "needs firmware" chips first among them: re-read the
      // board as a return, which re-arms the faces, and let loadOrb restart this poll.
      if (st.fw && current.ip === ip && st.fw !== current.fw) { loadOrb(true); pullFound(); return; }
      row.textContent = W("hub.orb.this-orb-runs-fwrelease", { fwrelease: fwRelease(st.fw) || W("hub.orb.an-unknown-version") });
      if (current.ip === ip) paintOrbIdent();
      pollDelay = 15000;
    } catch (e) {
      // v1.9.2 §9: a refusal is an answer, and a final one. Retire the poll on it and show the
      // sentence rather than backing off forever against a board that has already said no to this
      // hub; the next card open, a return-from-silence, or a reload is what starts the poll again.
      if (refusalAnswered((e && e.message) || e)) {
        row.textContent = refusalWords((e && e.message) || e);
        clearTimeout(pollTimer);
        return;
      }
      pollDelay = Math.min(pollDelay * 2, 240000);
    }
    pollTimer = setTimeout(tick, pollDelay);
  };
  pollTimer = setTimeout(tick, pollDelay);
}

// ---- USB console ------------------------------------------------------------
// Read-only: the hub opens the port, forwards lines for a bounded window, and closes.
// No reset and nothing written to the orb; the hub registers it as a port operation so
// it cannot overlap a flash and Stop reaches it.
let consoleLive = false;

async function readConsole() {
  const port = $("#mn-con-port").value;
  const log = $("#mn-con-log"), state = $("#mn-con-state");
  if (!port || port.startsWith("(")) { state.textContent = W("hub.console.no-port-selected"); return; }
  log.textContent = "";
  state.textContent = W("hub.console.listening-on-port", { port: port });
  $("#mn-con-go").disabled = true;
  $("#mn-con-stop").hidden = false;
  consoleLive = true;
  await streamPost("/api/console", { port }, (ev) => {
    if (!consoleLive) return;
    if (ev.line) log.textContent += ev.line + "\n";
    else if (ev.log) log.textContent += said(ev, "log") + "\n";
    else if (ev.done) state.textContent = said(ev, "done");
    else if (ev.error) state.textContent = refusalWords(said(ev));
    log.scrollTop = log.scrollHeight;
  });
  consoleLive = false;
  $("#mn-con-go").disabled = false;
  $("#mn-con-stop").hidden = true;
}

$("#mn-con-go").onclick = readConsole;
$("#mn-con-stop").onclick = () => {
  consoleLive = false;
  $("#mn-con-state").textContent = "stopped";
  $("#mn-con-go").disabled = false;
  $("#mn-con-stop").hidden = true;
};

// The console picker lists the same cables the Onboard card lists, so an operator
// who can flash an orb can always read it.
async function fillConsolePorts() {
  const sel = $("#mn-con-port");
  if (!sel) return;
  try {
    const { ports } = await getJSON("/api/ports");
    const list = Array.isArray(ports) ? ports : [];
    sel.innerHTML = "";
    if (!list.length) { const o = document.createElement("option"); o.textContent = W("hub.flash.no-serial-ports-found"); sel.appendChild(o); return; }
    for (const entry of list) {
      const o = document.createElement("option");
      const p = typeof entry === "string" ? entry : entry.port;
      o.value = p;
      o.textContent = portLabel(p, entry);
      sel.appendChild(o);
    }
    // The orb on the glass's own lead first: listing order is the host's, and a user
    // read COM4 (another device) while their orb sat on COM9 (2026-11-07).
    if (current.port && list.some((e) => (typeof e === "string" ? e : e.port) === current.port))
      sel.value = current.port;
  } catch (e) { sel.innerHTML = `<option>(${esc(e.message)})</option>`; }
}


// (The time zone is set from the ported /timezone picker in tabs.js now; the old
// type-a-string door left with the card it lived on.)

// orbAdoptName is how tabs.js's rename lets the page's own state follow the
// board: `current` is app.js's declaration, and writes to it stay in this file.
function orbAdoptName(n) { current.name = n; }

// ---- the Add-by-IP dialog -------------------------------------------------------
// For the orb the hub cannot hear: a network that blocks its broadcasts, a board
// that took a new lease. One POST asks the address who it is; only an orb
// answering earns a row, and the dialog keeps its own counsel until then — a
// wrong typing costs one sentence, Cancel costs nothing, and the fleet is
// untouched either way because the hub learns the grant only from the answer.
function openDialog() {
  $("#ad-err").hidden = true;
  $("#ad-mask").hidden = false;
  $("#ad-ip").focus();
}
function closeDialog() { $("#ad-mask").hidden = true; }
$("#ad-open").onclick = openDialog;
$("#ad-cancel").onclick = closeDialog;
$("#ad-mask").addEventListener("click", (e) => { if (scrimClick(e, $("#ad-mask"))) closeDialog(); });
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !$("#ad-mask").hidden) closeDialog();
});
$("#ad-check").onclick = async () => {
  const ip = $("#ad-ip").value.trim(), err = $("#ad-err"), go = $("#ad-check");
  if (!ip) { err.textContent = W("hub.dialog.type-the-address-the-orb-is"); err.hidden = false; return; }
  go.disabled = true;
  err.hidden = true;
  err.textContent = "";
  try {
    const r = await hubFetch("/api/orb/add", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ip }),
    });
    const j = await r.json().catch(() => ({}));
    if (!r.ok || j.ok === false) throw new Error(said(j) || (W("hub.pair.http-status", { status: r.status })));
    const d = j.data || {};
    closeDialog();
    $("#mn-find-note").textContent = W("hub.dialog.added-name-at-ip-the-hub-dials-it-as", { name: d.name || d.mac || "", ip: ip });
    await pullFound();
    openOrbByIP(ip, d.mac, null);
  } catch (e) {
    // The refusal stays in the dialog, which is where the typing happened: the
    // operator either corrects the address or cancels. Nothing else moved.
    err.textContent = W("hub.dialog.message-nothing-was-added-try", { message: e.message || String(e) });
    err.hidden = false;
    go.disabled = false;
    return;
  }
  go.disabled = false;
};
$("#ad-ip").addEventListener("keydown", (e) => { if (e.key === "Enter") $("#ad-check").click(); });

// ---- one themed confirmation, shared by every face ------------------------------
// Replaces the browser's confirm(), which could not be styled, could not name what
// it was about to cost, and landed focus on OK so a stray Enter approved a deletion.
// Here Cancel takes focus, Escape and a scrim click both mean no, and the caller
// supplies the sentence so the thing about to be destroyed is named in the window
// that destroys it. One dialog in the document, resolved through a promise, so a
// face can `if (!(await askConfirm(...))) return;` exactly as it did with confirm().
// Only one ask is ever live: a second call while one is open is refused as a
// cancel rather than stacking a second question the operator cannot see.
//
// No native dialog, ever (owner, bench v1.9.16c: "replace them"). The modal's markup is
// static in index.html, and jscheck_test.go holds the page to it, so the one degrade this
// function keeps is a refusal: a page without its modal is not one that may ask at all.
let askOpen = null;

function askConfirm(spec) {
  if (askOpen) return Promise.resolve(false);
  const mask = $("#cf-mask"), ok = $("#cf-ok"), no = $("#cf-no");
  if (!mask || !ok || !no) return Promise.resolve(false);
  return new Promise((done) => {
    const back = document.activeElement;
    $("#cf-title").textContent = spec.title || W("hub.page.are-you-sure");
    $("#cf-body").textContent = spec.body;
    const detail = $("#cf-detail");
    detail.textContent = spec.detail || "";
    detail.hidden = !spec.detail;
    ok.textContent = spec.yes || W("hub.page.confirm");
    ok.className = spec.safe ? "primary" : "danger";
    no.textContent = spec.no || W("hub.page.cancel");
    const settle = (v) => {
      mask.hidden = true;
      document.removeEventListener("keydown", onKey, true);
      mask.removeEventListener("click", onScrim);
      askOpen = null;
      if (back && back.focus) back.focus();   // home the caret came from
      done(v);
    };
    function onKey(ev) {
      if (ev.key === "Escape") { ev.preventDefault(); settle(false); }
      else if (ev.key === "Enter" && document.activeElement === no) {
        ev.preventDefault(); settle(false);
      }
    }
    function onScrim(ev) { if (scrimClick(ev, mask)) settle(false); }
    askOpen = settle;
    ok.onclick = () => settle(true);
    no.onclick = () => settle(false);
    document.addEventListener("keydown", onKey, true);
    mask.addEventListener("click", onScrim);
    mask.hidden = false;
    no.focus();
  });
}

// ---- boot -----------------------------------------------------------------------
// The stream is the card; the ports poll follows the physical bench, and the
// watchdog below reopens the stream, never the card. A blank board appearing on
// a cable is a port fact, and port facts only change because someone reached
// for a cable, which is exactly what a five-second poll is for.
route();
prefillOrbIP();
fillConsolePorts();
refreshPorts();
refreshBuild();
watchOrbs();
setInterval(() => { refreshPorts(); }, 5000);

// The Close button is the frame's only chrome. An editor that wants to be dismissed
// asks through the bridge (theme.close); this is for the operator, who should never
// have to hunt for a tab to close.
// Wired by direct lookup rather than a DOMContentLoaded hook: this file is a
// classic script at the end of the document, so the node already exists, and
// closeThemeEditor runs from themeFaceReset during boot before any event would
// have fired. A missing button is a hidden pane, not an error.
{
  const b = document.getElementById("mn-theme-editor-close");
  // Called with no token on purpose (§ED1): this is the operator putting the pane away, not the
  // arrow inside an editor, and the page has no destination to go to that the press named.
  if (b) b.onclick = () => closeThemeEditor();
}
