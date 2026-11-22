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

// ORB_TOKEN arrives inlined into index.html by the hub at serve time, one value per
// launch. The hub demands it on every request that changes anything, alongside the
// HttpOnly cookie the browser attaches by itself: the cookie stops a cross-site form
// POST (SameSite=Strict withholds it), and this header is the half a scripted agent
// can supply and a cross-site page cannot forge. A page that never loaded from this
// hub has neither.
const ORB_TOKEN = (window.__ORB_TOKEN__ === "__ORB_TOKEN__" || !window.__ORB_TOKEN__)
  ? "" : String(window.__ORB_TOKEN__);

// A picker's accept list is a hint the dialog's "All files" escapes, so every import
// checks the chosen name too: null when it ends in one of exts, else the sentence to show.
// (No MIME types in those lists: application/octet-stream offers every binary, .exe included.)
function pickedAs(f, exts, what) {
  const n = String((f && f.name) || "").toLowerCase();
  if (exts.some((x) => n.endsWith(x))) return null;
  return "\u201c" + ((f && f.name) || "that file") + "\u201d is not " + what + " \u2014 pick a " + exts.join(" or ") + " file";
}

// hubFetch is fetch() with the launch token attached, for every call that can alter
// something — a flash, a provision, a device route. GETs of /api/ports and the like
// use plain fetch, so a read never carries the credential it does not need.
async function hubFetch(url, opts = {}) {
  const h = Object.assign({}, opts.headers || {});
  if (ORB_TOKEN) h["X-Orb-Token"] = ORB_TOKEN;
  return fetch(url, Object.assign({}, opts, { headers: h }));
}

async function getJSON(url) {
  const r = await fetch(url);
  const j = await r.json();
  if (!j.ok) throw new Error(j.error || ("GET " + url + " failed"));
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
    throw new Error((text.trim() || ("HTTP " + r.status)));
  }
  if (!r.ok) throw new Error(d.error || ("HTTP " + r.status));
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
  // The connect wait lives on the manage view only: leaving it stops the poll, so a hub
  // is never left dialing link-status for a page nobody is looking at.
  if (view && view !== "manage") stopSiteLinkPoll();
  // The home view's Theme library is the hub's own directory, and an import, an orb's
  // Install or a keep from a Themes tab can all have changed the shelf since the last
  // look, so the view that shows it re-reads it on the way in. The Updates list is read
  // beside it for the same reason and because Keep my version changes what this very
  // section draws: the two are one look at the hub's own shelf and the site above it.
  if (view === "manage") { loadLibThemes(); loadUpdates(); loadSiteInbox(); }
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
    $("#meta").textContent = `${m.platform} · firmware ${m.firmware || "none"}`;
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
    $("#ob-blankone").textContent = "Flashing the ESP32-S3 on " + blankLabel(blanks[0]);
  }
  gateFlashButton();
}

// gateFlashButton is the name requirement made physical: no word, no flash.
// The hub enforces the same rule server-side; this is the same truth at zero
// cost, and the button's title says so.
function gateFlashButton() {
  $("#ob-go").disabled = blanks.length === 0 || !($("#ob-name").value || "").trim();
}
$("#ob-name").addEventListener("input", gateFlashButton);

// openNewOrbDialog is the whole New Orb flow now: a frame on the page that is
// already showing the fleet, not a second page about the same bench. The name
// box is always empty on open — the last orb's name is a fact about the last
// orb, and pre-filling it is how two boards end up called "Gold".
function openNewOrbDialog() {
  renderBlankGate();
  $("#ob-name").value = "";
  $("#ob-blankstate").textContent = "";
  $("#nf-steps").hidden = true;
  newOrbStep("form");
  $("#no-mask").hidden = false;
  $("#ob-name").focus();
}
$("#mn-add").onclick = (e) => { e.preventDefault(); openNewOrbDialog(); };
$("#no-close").onclick = closeNewOrbDialog;
$("#no-mask").addEventListener("click", (e) => { if (e.target === $("#no-mask")) closeNewOrbDialog(); });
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
  $("#no-foot .ghost").textContent = step === "run" ? "Close" : "Cancel";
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
  const who = entry.usbMac ? entry.port + "  —  " + entry.usbMac : entry.port;
  if (entry.notOrb === true) {
    return who + "  ·  runs " + (entry.project || "other firmware") + ", not gorb-os";
  }
  if (entry.lonely === true) return who + "  ·  left lonely";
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
      ? p + "  —  " + (entry.mac || entry.usbMac || "orb") + "  ·  " + (entry.version || "version unknown")
      : p + "  —  " + (entry.reason || "not an orb");
  }
  // A board that answers its own network door has said the thing a reboot is bought to
  // hear, for one GET and no blank glass. It is not a probe and not a PING: the version
  // is the board's own quote, and the build stamp and ELF digest are facts this door
  // does not carry, so they are not printed as blanks. It sits above the cable branch
  // because a door answer outranks a console echo and must not be labelled "not
  // identified" — and it stays below the probe branch, which knows more.
  if (entry.lanProof && entry.isOrb) {
    return p + "  \u2014  " + (entry.usbMac || entry.mac || "orb") + "  \u00b7  " +
      (entry.version || "an orb") + ", answering on the LAN";
  }
  // The free cable answer, filed and never paid for with a reboot. It says the chip is
  // an orb and nothing else, so the label stops there: no version, no verdict, and not
  // the "not identified" a bare descriptor still earns.
  if (entry.cableProof && entry.isOrb) {
    return p + "  \u2014  " + (entry.usbMac || entry.mac || "orb") + "  \u00b7  an orb, answered over the cable";
  }
  if (entry.usbMac) { return p + "  —  " + entry.usbMac + "  ·  not identified"; }
  if (entry.hint) { return p + "  —  " + entry.hint + "  ·  not identified"; }
  return p;
}

// renderIdentity shows the cached verdict for the cable the manage view is
// looking at. It never probes: the whole point of the cache is that
// identifying an orb costs a reboot, and the hub is the one that decides when to pay
// it. This renders what that reboot already bought.
function renderIdentity(list) {
  const card = $("#ob-idcard"), state = $("#ob-idstate");
  const chosen = (list || allPorts).find((e) => e && e.port === (current.port || ""));
  if (!chosen || !chosen.probed) { card.hidden = true; return; }
  card.hidden = false;
  const rows = [];
  if (chosen.isOrb) {
    rows.push("<b>Orb " + esc(chosen.mac || "MAC unknown") + "</b>");
    rows.push("running " + esc(chosen.project || "gorb-os") + " " + esc(chosen.version || "?") +
      (chosen.compileTime ? ' <span class="hint">built ' + esc(chosen.compileTime) + "</span>" : ""));
    if (chosen.ip) rows.push('on the LAN at <code>' + esc(chosen.ip) + "</code>");
    rows.push('<span class="verdict v-' + esc(chosen.verdict || "unknown") + '">' + verdictText(chosen.verdict) + "</span>");
  } else {
    rows.push("<b>Not an orb</b> — " + esc(chosen.reason || "could not identify"));
  }
  card.innerHTML = rows.join("<br>");
  // The cost belongs on the card in every state, not only before the first answer: the
  // hub reboots this board on its own schedule, so "identified 20:31" without that
  // context reads like a fact the hub simply knew.
  state.textContent = (chosen.probedAt ? "identified " + esc(chosen.probedAt) + " \u2014 " : "")
    + "the hub reboots this board to read it, about 10 seconds";
}

// verdictText words the comparison for someone who did not build either image.
// An unknown verdict is said plainly: guessing "newer" here would push a user to
// replace a working orb on no evidence.
function verdictText(v) {
  switch (v) {
    case "upgrade": return "The firmware ready to flash is NEWER than this orb's — safe to load.";
    case "downgrade": return "The firmware ready to flash is OLDER than this orb's — loading it is a downgrade.";
    case "same": return "This orb already runs the firmware ready to flash.";
    case "same-version": return "Same version, different build — loading it replaces nothing meaningful.";
    default: return "Cannot tell which is newer: one of the builds has no usable timestamp.";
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
    if (!b.present) { el.textContent = "no firmware is loaded — restart orb-manager"; return; }
    // Same discipline as the port picker: .length and .map on a value the server
    // could hand back as null or undefined throws, and the catch below then
    // blames the browser for what is a payload-shape bug.
    const imgs = Array.isArray(b.images) ? b.images : [];
    // project and version are bytes out of the image, read from an esp_app_desc_t
    // in a file the operator picked off disk. They are not trusted text: esc them
    // like every other server string, and say so at the source of the value so the
    // next field added here is not added raw.
    const who = b.version ? esc((b.project || "gorb-os") + " " + b.version) : esc(b.source || "unknown firmware");
    if (!imgs.length) { el.textContent = "firmware " + who + " lists no images"; return; }
    el.innerHTML = "<b>Firmware " + who + "</b> - " + (b.source === "built-in" ? "built into this app" : "your file: " + esc(b.source)) +
      (b.foreign ? ' <span class="tag err">not gorb-os</span>' : "") +
      (b.merged ? ' <span class="tag err">whole-flash</span>' : "") +
      '<br><span class="hint">' + imgs.length + " image(s) - " +
      imgs.map((i) => esc(i.offset) + " " + esc(i.name) + " (" + (Number(i.bytes) || 0) + " B)").join(" - ") +
      (b.sha256 ? " - sha256 " + esc(String(b.sha256).slice(0, 16)) + "\u2026" : "") + "</span>";
    hubFirmware = b;
    gateFwButtons();
  } catch (e) { el.textContent = e.message; }
}

// hubFirmware is the last /api/build payload, kept so the flash modal can label its
// own first choice without asking again on every open. It is a cache of a server
// answer, never a substitute for one: refreshBuild is what runs after any change to
// what the hub carries.
let hubFirmware = null;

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
  if (port) sub.push("on cable " + port);
  if (ip) sub.push("at " + ip);
  $("#ff-sub").textContent = sub.length ? sub.join(" \u00b7 ") : "not reachable from here";
  $("#ff-none").hidden = !!(port || ip);
  $("#ff-choices").hidden = !(port || ip);
  if (!port && !ip) {
    $("#ff-none-msg").textContent = "This orb is neither on a cable of this computer nor answering on the LAN. Plug a cable in to flash it.";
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
  // Idle wording on every open, whatever the last upload left behind.
  ffUploadOpen = false;
  ffCancelLabel();
  document.querySelectorAll('input[name="ff-src"]').forEach((r) => { r.checked = r.value === "hub"; });
  $("#ff-hub-label").textContent = "This hub \u2014 " + (hubFirmware && hubFirmware.version
    ? hubFirmware.project + " " + hubFirmware.version : (hubFirmware && hubFirmware.source) || "loading\u2026");
  $("#ff-state").textContent = "";
  ffNote();
  $("#ff-mask").hidden = false;
  ffGate();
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
    el.textContent = ffPicked
      ? "Written over the cable. This replaces the bootloader, the partition table and both app slots."
      : "Pick a .zip release bundle or a whole-flash .bin.";
    return;
  }
  if (current.port) {
    // The channel beats the radio choice: a board on a lead is written by the
    // cable no matter which source is picked, and a cable write runs esptool
    // INSTEAD of the app — the glass cannot report a transfer the firmware is
    // not executing. Say so here, where the operator can still unplug.
    el.textContent = "Written over the cable: bootloader, partition table and app slots. " +
      "The dial shows nothing through a cable write: the chip is in its bootloader, and the updating overlay lives in the firmware the cable overwrites.";
    return;
  }
  el.textContent = "Pushed to the spare slot over Wi-Fi. The bootloader rolls back if the new image never marks itself valid.";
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
    return { error: j.error || ("HTTP " + res.status) };
  }
  const d = j.data || {};
  return { file, name: file.name, project: d.project || "", version: d.version || "",
           foreign: !!d.foreign, merged: !!d.merged };
}

function ffGate() {
  const go = $("#ff-go");
  go.disabled = $("#ff-choices").hidden || (ffSource() === "disk" && !ffPicked);
  // The button names the channel before the press, not after. A board on a
  // lead takes the cable whatever else the dialog says; the label says so.
  // ffForced keeps its own wording ("Flash anyway over Wi-Fi"), set by the
  // downgrade branch of wifiUpdate and untouched by the ffGate that the
  // press's finally block runs afterwards.
  if (!ffForced) go.textContent = current.port ? "Flash over cable" : "Update over Wi-Fi";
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
  const reset = $("#mn-resetbtn");
  if (reset) reset.disabled = !current.port;
  // An update reads the way the Apps and Themes faces read one: amber chip, amber press,
  // a count on the tab. Without one the press is a plain door to the flash dialog.
  const update = fwUpdateDue();
  const badge = $("#mn-updatebadge");
  if (badge) badge.hidden = !update;
  btn.textContent = update ? "Update firmware" : "Flash firmware\u2026";
  btn.classList.toggle("upd", update);
  btn.title = update ? "Install this hub's newer firmware on this orb" : "Flash this orb";
  if (typeof tabBadge === "function") tabBadge("fw", update ? 1 : 0, "a firmware update is available");
  if (typeof paintUpdateAll === "function") paintUpdateAll();
  const hub = $("#mn-hubfw");
  if (hub) {
    const mine = fwRelease(hubFirmware && hubFirmware.version);
    const theirs = fwRelease(current.fw);
    hub.textContent = !mine ? ""
      : update ? mine + " is ready to install from this hub."
      : theirs && theirs === mine ? "Up to date \u2014 this hub carries the same release."
      : "This hub carries " + mine + ".";
  }
}

// fwUpdateDue is the hub's verdict on the orb in hand (its fleet row), checked against the
// stamp the orb last answered with: the row follows the orb's announcements, so for a beat
// after an update it still speaks for the image the orb just left.
function fwUpdateDue() {
  if (!current.row || current.row.update !== true) return false;
  const mine = fwRelease(hubFirmware && hubFirmware.version), theirs = fwRelease(current.fw);
  return !(mine && theirs && mine === theirs);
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
function ffCancelLabel() { $("#ff-cancel").textContent = ffUploadOpen ? "Close" : "Cancel"; }
$("#ff-cancel").onclick = ffDismiss;
$("#ff-mask").addEventListener("click", (e) => { if (e.target === $("#ff-mask")) ffDismiss(); });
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
  const bad = pickedAs(f, [".zip", ".bin"], "a firmware image");
  if (bad) { ffPicked = null; $("#ff-file").textContent = ""; $("#ff-state").textContent = bad; ffNote(); ffGate(); return; }
  $("#ff-file").textContent = "reading " + f.name + "\u2026";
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
  $("#ff-file").textContent = r.name + (r.foreign ? " \u2014 " + r.project + ", not gorb-os"
    : (r.version ? " \u2014 " + r.version : ""));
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
      state.textContent = "loading " + ffPicked.name + "\u2026";
      const form = new FormData();
      form.append("firmware", ffPicked.file, ffPicked.name);
      form.append("allow_foreign", "1");
      const res = await hubFetch("/api/firmware", { method: "POST", body: form });
      const j = await res.json().catch(() => ({}));
      if (!res.ok || j.ok === false) throw new Error(j.error || ("HTTP " + res.status));
      await refreshBuild();
    } else if (hubFirmware && hubFirmware.source && hubFirmware.source !== "built-in") {
      // Choosing "this hub" while the hub still carries a previous disk pick means
      // the operator asked for the shipped release, not for whatever is loaded.
      await hubFetch("/api/firmware/reset", { method: "POST" });
      await refreshBuild();
    }
    if (current.port) {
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
    onEvent({ error: "cannot reach the orb-manager (" + e.message + ") — it may have restarted. Reload this page and retry." });
    return false;
  }
  if (!r.ok || !r.body) {
    const t = await r.text().catch(() => "");
    onEvent({ error: "orb-manager answered HTTP " + r.status + (t.trim() ? ": " + t.trim() : " — retry, or reload if it persists") });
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
      try { ev = JSON.parse(line); } catch (e) { onEvent({ error: "malformed reply: " + line }); continue; }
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
  const port = payload.port || "";
  const loneling = url === "/api/lonely";
  ui.doing.textContent = loneling ? "freeing " + port : "flashing " + port;
  cancelBtn.hidden = false;
  cancelBtn.disabled = false;
  cancelBtn.onclick = async () => {
    cancelBtn.disabled = true;
    liveEl.textContent = "cancelling the write on " + port +
      " — it stops at the next block boundary; the chip stays in its bootloader, and one flash of either image finishes cleanly";
    try { await hubFetch("/api/flash/cancel", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ port }) }); }
    catch (e) { /* the stream's own log line says what happened */ }
  };
  const tick = setInterval(() => showLiveOp(port, liveEl), 2000);
  showLiveOp(port, liveEl);
  try {
    await streamPost(url, payload, (ev) => {
      if (ev.log) log.textContent += ev.log + "\n";
      else if (ev.error) log.textContent += "\n\u2717 " + ev.error + "\n";
      else if (ev.done) { log.textContent += "\n\u2713 " + ev.done + "\n"; ok = true; }
      else if (ev.mac) mac = ev.mac;
      else if (ev.progress) {
        const p = JSON.parse(ev.progress);
        const pct = Number.isFinite(p.pct) ? p.pct
          : (p.total ? Math.round((p.written / p.total) * 100) : 0);
        bar.style.width = pct + "%";
        bar.title = "image " + (p.image + 1) + "/" + p.of + " at " + p.offset +
          " \u00b7 " + p.written + "/" + p.total + " B \u00b7 " + pct + "% of " + p.bytes + " B";
        opEl.textContent = pct + "% \u00b7 " + (p.image + 1) + "/" + p.of;
      }
      log.scrollTop = log.scrollHeight;
    });
  } finally {
    clearInterval(tick);
    cancelBtn.hidden = true;
  }
  return { mac, ok };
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
}
function fpClose() { if (!fpBusy) $("#ob-flashmask").hidden = true; }
$("#fp-close").onclick = fpClose;
// fpBusy holds the panel open while an install or a push runs: the run is not over until
// the orb is back, and a panel closed halfway leaves the owner a page that says nothing
// about a board mid-reboot (owner, 2026-11-06). Close and the window both wait for it.
let fpBusy = false;
function fpLock(on) {
  fpBusy = on;
  const b = $("#fp-close");
  b.disabled = on;
  b.title = on ? "The orb is still working — this closes when the run ends."
               : "Hide this panel. A running flash keeps going; Cancel is what stops it.";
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
      ? mine.map((o) => o.kind + " running on " + o.port + " (" + o.seconds + "s)").join("; ")
      : "";
  } catch (e) { /* the flash bar is the primary voice here */ }
}



// ---- the orb under management ----------------------------------------------
// One board at a time lives in view: its row from the pushed card, the cable it
// is on if any, the address the hub dials if it has one. Everything the manage
// view writes is keyed on the MAC — the address is a lease, and a name write
// that trusted one would rename whoever holds it tomorrow.
let current = { mac: "", ip: "", port: "", name: "", row: null, fw: "" };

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
function openOrbByIP(ip, mac, row) {
  current = {
    mac: mac || "", ip: ip || "", name: (row && row.name) || "", row: row || null,
    port: (row && Array.isArray(row.ports) && row.ports[0]) || "",
    fw: (row && row.fw) || "",
  };
  orbIP = current.ip;                       // the scan/join doors dial this, one source
  paintOrbHead();                           // an address until the board says its name
  $("#mn-orbident").textContent = [current.mac && ("mac " + current.mac), current.ip && ("at " + current.ip),
    current.port && ("on cable " + current.port)].filter(Boolean).join("  \u00b7  ");
  $('#ob-identify').hidden = !current.port;
  gateFwButtons();
  $("#mn-curfw").textContent = "loading\u2026";
  $("#mn-fwtech").textContent = "";
  $("#mn-verdict").textContent = "";
  $("#ob-idcard").hidden = true;
  renderIdentity(allPorts);
  show("orb");
  // Dormancy: opening a board resets the faces (nothing carries over from the
  // last orb) and loads none of them beyond the status read loadOrb makes.
  // The wifi picker starts empty; Rescan is what fills it, on this board, now.
  // The pending scan retry goes with it: a timer armed for the last board would
  // paint THIS board's picker without the operator having opened the face.
  clearTimeout(scanTimer);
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
    $("#mn-curfw").textContent = "not on the LAN: the doors that work over the cable stay lit";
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
    // The release is the owner's fact; the build tail, the link state and the signal
    // are the bench's, and live under Technical details.
    current.fw = st.fw || "";
    $("#mn-curfw").textContent = "This orb runs " + (fwRelease(st.fw) || "an unknown version");
    $("#mn-fwtech").textContent = "running " + (st.fw || "version unknown") +
      " \u00b7 state " + (st.state || "?") + (st.rssi ? " \u00b7 rssi " + st.rssi : "");
    // No tz paint here: the zone display is the Orb face's picker's own read
    // (its /api/v1/config fetch carries the truth), and the join form sends
    // no zone, so a status tick has nothing on this page it needs to draw.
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
      $("#mn-curfw").textContent = "the orb is finishing a transfer \u2014 reading it again";
      orbWakeTmr = setTimeout(() => {
        orbWakeTmr = 0;
        if ((current.mac || current.ip) === tok) loadOrb(returned);
      }, 1500);
      return;
    }
    $("#mn-curfw").textContent = "no orb answering at " + current.ip + " \u2014 " + e.message +
      "; it may be mid-reboot, re-reading as it comes back";
    // The Firmware face owns the detailed line, but it is a tab now: the ident
    // row, always visible under the name, carries the failure too, so an open
    // but silent board says so on the face the operator is looking at.
    $("#mn-orbident").textContent = "no orb answering at " + current.ip + " \u2014 " + e.message;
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
            $("#mn-orbident").textContent = "mac " + current.mac + "  \u00b7  at " + current.ip;
            orbWakeTok = current.mac || current.ip;   // the handle moved; the wait is still this board's
          }
        }
      } catch (e) { /* the re-read below reports the real failure */ }
      if (++orbWakeN > ORB_WAKE_MAX) {
        $("#mn-curfw").textContent = "no orb answering at " + current.ip +
          " \u2014 press Re-read when it is back";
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
// so every successful flash ends the same way. It writes the whole manifest, which is
// why no version comparison is consulted here: bootloader, partition table, otadata
// and both app slots are rewritten whatever the board ran before, so a downgrade over
// a cable is not a special case and needs no confirmation of its own.
async function cableFlash(wipe) {
  const port = current.port;
  if (!port) return;
  fpOpen();
  const { mac, ok } = await streamFlash("/api/flash",
    { port, mode: "full", wipe: !!wipe }, fpUI());
  if (ok) {
    // The card's headline names the channel this stamp arrived on, until the
    // board's own next answer overwrites it with the truth of the boot.
    $("#mn-curfw").textContent = "flashed over the cable on " + port;
    await refreshPorts();
    if (!current.mac && mac) current.mac = mac;
    // A reflash that kept its settings usually lands back on the network it was
    // already on, and that is the ending worth reporting. The join form exists to
    // give a board a network; asking for one again after an update that lost
    // nothing made a finished update read as one that had not finished.
    if (!wipe && await flashJoinedAgain(port, mac)) return;
    openJoinDialog(port, mac || current.mac, "");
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
  doing.textContent = "waiting for the orb to restart";
  let joined = null;
  await streamPost("/api/watch", { port, mac: mac || "", skip_ap: true, ip: "" }, (ev) => {
    if (ev.log) doing.textContent = ev.log;
    const r = ev.result;
    if (r && r.mode === "lan" && r.status && r.status.state === "connected") joined = r;
  });
  if (!joined) return false;
  doing.textContent = "back on Wi-Fi at " + joined.ip;
  $("#mn-curfw").textContent = "flashed over the cable, back on Wi-Fi at " + joined.ip;
  pullFound();
  fpClose();
  return true;
}

// wifiUpdate is the OTA door, and the one place a version verdict is acted on.
// A downgrade is offered rather than refused: CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE=y
// means the bootloader reverts an image that never marks itself valid, so the
// hardware holds the safety a page cannot infer from a stamp. The confirm exists so
// stepping backwards is a deliberate press rather than a second click on an upgrade.
// ffForced is set only by a downgrade refusal from the hub, and cleared every
// time the modal opens, so a press that forces an upgrade can never leak into the
// next board opened in the same page.
let ffForced = false;

// ffPoll drives the Wi-Fi update's progress bar. The hub's POST is one blocking
// upload the browser cannot watch — the bytes cross hub-to-orb, not page-to-hub
// — so the page polls /api/orb/update/progress while the POST is open, and the
// hub answers from the byte counter its HTTP writer keeps. The board itself is
// silent through the whole upload (h_ota holds the one httpd task), which is
// exactly why the hub has to be the one that knows.
let ffTimer = 0;
function ffWatchStop() { if (ffTimer) { clearInterval(ffTimer); ffTimer = 0; } }
function ffWatchStart(ip) {
  ffWatchStop();
  const bar = $("#ff-bar > div"), barBox = $("#ff-bar");
  if (barBox) barBox.hidden = false;
  if (bar) bar.style.width = "0%";
  ffTimer = setInterval(async () => {
    if (document.hidden) return;                    // a background tab owes nobody a dial
    try {
      // hubFetch, not getJSON: the route is behind the control gate, and getJSON
      // sends no token — a page whose polls died in a silent catch is exactly how
      // this bar shipped blank once. The envelope is {ok,data:{...}} in one layer.
      const r = await hubFetch("/api/orb/update/progress?ip=" + encodeURIComponent(ip));
      const j = await r.json().catch(() => ({}));
      if (!r.ok || !j || j.ok !== true) return;      // a hub mid-restart or a gate that refused
      const p = j.data || {};
      if (p.phase === "idle") return;               // the POST has not opened its tracker yet
      const fill = $("#ff-bar > div");
      if (fill && typeof p.pct === "number") fill.style.width = p.pct + "%";
      const kb = (n) => Math.round((n || 0) / 1024);
      const line = p.phase === "uploading"
        ? "sending " + kb(p.sent) + " of " + kb(p.total) + " KB \u2014 " + p.pct + "%"
        : p.phase === "staged" ? "staged in the spare slot; asking the orb to reboot\u2026"
        : p.phase === "confirming" ? "the reboot answer died on the wire; waiting for the orb to come back on the new stamp"
        : p.phase === "staged, no reboot ack" ? "staged, but the orb never answered the reboot; it boots the new image at its next restart"
        : p.phase === "rebooting" ? "rebooting into the new image; it leaves the wire for one boot"
        : p.phase === "failed" ? "the orb refused the upload"
        : p.phase || "";
      if (line) $("#ff-state").textContent = line;
    } catch (e) { /* a hub mid-restart: the POST's own outcome will land */ }
  }, 700);
}

async function wifiUpdate() {
  if (!current.ip) return;
  const state = $("#ff-state"), go = $("#ff-go");
  state.textContent = "uploading to " + current.ip + "\u2026";
  ffUploadOpen = true; ffCancelLabel();
  ffWatchStart(current.ip);
  try {
    const r = await hubFetch("/api/orb/update", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ip: current.ip, force: ffForced }),
    });
    const j = await r.json().catch(() => ({}));
    if (!r.ok || j.ok === false) {
      // A downgrade refusal is not an error to display, it is a second click
      // waiting to happen. The hub named the verdict, so the button changes and
      // says what the extra press costs; the rollback flag in the bootloader is
      // what makes the press recoverable rather than hopeful.
      if (j.overridable && (j.verdict === "downgrade" || j.verdict === "same-version") && !ffForced) {
        ffForced = true;
        go.textContent = j.verdict === "downgrade" ? "Flash anyway over Wi-Fi" : "Flash this hub's build over Wi-Fi";
        go.disabled = false;
        $("#ff-bar").hidden = true;
        state.textContent = j.error + " The bootloader rolls back if the new image never boots.";
        return;
      }
      throw new Error(j.error || ("HTTP " + r.status));
    }
    const d = j.data || {};
    $("#mn-curfw").textContent = "staged and rebooting over Wi-Fi: " + d.from + " \u2192 " + d.to;
    $("#mn-verdict").textContent = "";
    $("#ff-mask").hidden = true;   // the card carries the rest; it is not a dead end
    pullFound();
    // The board is mid-reboot; its stamp (and this card's whole headline) only
    // becomes true again once it answers. Re-read on the boot's own clock, and
    // say so — the read is a return, so the faces re-arm with it.
    setTimeout(() => { loadOrb(true); pullFound(); }, 8000);
  } catch (e) {
    state.textContent = e.message;
    go.disabled = false;
  } finally {
    ffWatchStop();
    $("#ff-bar").hidden = true;
    // Out of flight and back to idle wording: the dialog is a form again, and
    // its ghost button means leave, which is what Cancel says.
    ffUploadOpen = false; ffCancelLabel();
  }
}



// ---- Update everything (owner, 2026-11-08) ---------------------------------------------
// One press brings the orb in hand level with this hub: the firmware first when the hub
// carries a newer release, then every app the hub library holds newer. One panel, one plan:
// the firmware's bytes, the restart onto it, then each app's own run spliced in where its
// placeholder stood, so the head reads Step x of n across the whole thing. The apps are
// re-read after the firmware lands, because the new firmware is what lifts their floors.
let updAllBusy = false;

function updAllApps() {
  return appList && typeof appRows === "function" ? appRows().filter((e) => updateGate(e)) : [];
}

function paintUpdateAll() {
  const box = $("#mn-updall");
  if (!box) return;
  if (updAllBusy) { box.hidden = false; return; }
  const fw = !!current.ip && fwUpdateDue();
  const apps = current.ip ? updAllApps() : [];
  const themes = current.ip && themeDue.ip === current.ip ? themeDue.list : [];
  box.hidden = !(fw || apps.length || themes.length);
  const what = [];
  if (fw) what.push("firmware " + (fwRelease(hubFirmware && hubFirmware.version) || "update"));
  for (const e of apps) what.push(e.title || e.slug);
  if (themes.length) what.push(themes.length === 1 ? themes[0].name + " theme" : themes.length + " themes");
  $("#mn-updall-what").textContent = what.join(" · ");
  $("#mn-updall-go").disabled = false;
}

// updAllFirmware is wifiUpdate without its dialog: the hub's blocking upload, with the
// byte counter it keeps polled into the step's bar.
async function updAllFirmware(ip, sl, log) {
  const tm = setInterval(async () => {
    try {
      const r = await hubFetch("/api/orb/update/progress?ip=" + encodeURIComponent(ip));
      const j = await r.json().catch(() => ({}));
      if (!r.ok || !j || j.ok !== true) return;
      const p = j.data || {};
      if (p.phase === "uploading") sl.bytes(Math.round((p.sent || 0) / 1024) + " of " + Math.round((p.total || 0) / 1024) + " KB");
      else if (p.phase && p.phase !== "idle") sl.note(p.phase);
    } catch (e) { /* the POST's own outcome decides */ }
  }, 700);
  try {
    const r = await hubFetch("/api/orb/update", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ip, force: false }),
    });
    const j = await r.json().catch(() => ({}));
    // A retry after a cut that landed anyway finds the orb already on this release.
    if ((!r.ok || j.ok === false) && j.verdict === "same-version") {
      log("firmware: the orb already runs this release");
      return;
    }
    if (!r.ok || j.ok === false) throw new Error("firmware: " + (j.error || ("HTTP " + r.status)));
    const d = j.data || {};
    log("firmware: staged " + (d.from || "?") + " → " + (d.to || "?") + ", the orb restarts into it");
  } finally {
    clearInterval(tm);
  }
}

// updAllWaitStamp waits for the orb to answer on the release it was sent. Until it reboots
// it still answers on the old one, so an answer alone proves nothing.
async function updAllWaitStamp(ip, want, log) {
  const until = Date.now() + 240000;
  while (Date.now() < until) {
    await new Promise((res) => setTimeout(res, 3000));
    try {
      const st = await readDeviceJSON(await hubFetch("/orb/" + encodeURIComponent(ip) + "/api/v1/status"));
      if (fwRelease(st.fw) === want) { log("firmware: the orb is back on " + st.fw); return; }
    } catch (e) { /* mid-reboot */ }
  }
  throw new Error("the orb did not come back on firmware " + want + " within 4 minutes");
}

// updAllFirmwareRetry: a Wi-Fi upload into an orb short of memory can be cut mid-stream
// ("connection reset by peer", twice on Gold before a third press took, owner 2026-11-08).
// The image is staged in the spare slot and the orb only boots it after a whole, verified
// upload, so sending it again is safe; the run does that twice before it gives up.
async function updAllFirmwareRetry(ip, sl, log) {
  for (let n = 1; ; n++) {
    try { return await updAllFirmware(ip, sl, log); }
    catch (e) {
      const msg = (e && e.message) || String(e);
      if (n >= 3 || !/reset by peer|broken pipe|EOF|connection (was )?(closed|reset|refused)|timeout/i.test(msg)) throw e;
      log("firmware: the upload was cut (" + msg + "); nothing was staged, sending it again (try " + (n + 1) + " of 3)");
      sl.note("the upload was cut; sending it again (try " + (n + 1) + " of 3)");
      await new Promise((res) => setTimeout(res, 5000));
    }
  }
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

async function updateEverything() {
  const ip = current.ip;
  if (!ip || updAllBusy) return;
  updAllBusy = true;
  $("#mn-updall-go").disabled = true;
  fpOpen();
  fpLock(true);
  const ui = fpUI();
  ui.log.textContent = ""; ui.bar.style.width = "0%"; ui.bar.title = ""; ui.op.textContent = "";
  ui.live.textContent = "";
  ui.doing.textContent = "Checking what " + (current.name || ip) + " needs…";
  const sl = stepList({ list: ui.steps, head: ui.doing, bar: ui.bar, op: ui.op });
  const log = (t) => { ui.log.textContent += (ui.log.textContent ? "\n" : "") + t; ui.log.scrollTop = ui.log.scrollHeight; };
  let ok = false, why = "", none = false;
  let rotWas = null;          // the rotation as it was, while the run holds it off
  try {
    // The ledger as it stands now, not as a face last drew it.
    try { await loadApps(); } catch (e) { log("the app ledger did not answer: " + e.message); }
    const fw = fwUpdateDue();
    const target = fwRelease(hubFirmware && hubFirmware.version);
    const apps = updAllApps();
    const plan = [];
    if (fw) plan.push({ id: "fw", label: "Sending firmware " + target + " to the orb", kind: "bytes" },
      { id: "fwboot", label: "Restarting on firmware " + target, kind: "wait", budget: 240 });
    // every app in one run: the orb copies them all and restarts once (owner, 2026-11-09)
    if (apps.length)
      plan.push({ id: "apps", label: "Updating " + apps.map((e) => (e.title || e.slug) + " to " + e.lib.version).join(", "), kind: "wait" });
    // the themes a later hub bake updates, each its own push after the apps
    let themes = [];
    try { themes = await updAllThemes(ip); } catch (e) { log("the card's themes did not answer: " + e.message); }
    themes.forEach((t, k) => plan.push({ id: "theme" + k, label: "Updating the " + t.name + " theme", kind: "wait" }));
    if (!plan.length) { none = true; ok = true; return; }
    sl.set(plan);
    const car = await updAllRotation(ip);
    if (car && car.rotate && car.rotate.on && await updAllRotation(ip, { rotate: "0" })) {
      rotWas = car.rotate;
      log("rotation paused for the run (every " + rotWas.every_s + " s); it comes back at the end");
    }
    if (fw) {
      sl.enter("fw");
      await updAllFirmwareRetry(ip, sl, log);
      sl.enter("fwboot");
      await updAllWaitStamp(ip, target, log);
      await loadOrb(true);
      try { await loadApps(); } catch (e) { log("the app ledger did not answer after the restart: " + e.message); }
    }
    if (apps.length) {
      // re-read after the firmware: what it lifted may already be level
      const due = updAllApps().filter((e) => apps.some((a) => a.slug === e.slug));
      if (!due.length) { sl.enter("apps"); sl.skip("already up to date"); }
      else {
        // The run plans its own stages (check, send and install per app, one restart,
        // the themes): prefixed so they stay apart from this plan's, and its finish closes
        // its own stages, not the whole plan.
        const pre = "apps:";
        const inner = Object.create(sl);
        inner.splice = (pid, steps) => sl.splice(pid, steps.map((p) => Object.assign({}, p, { id: pre + p.id })));
        inner.enter = (pid) => sl.enter(pre + pid);
        inner.finish = (good) => {
          const st = sl.plan[sl.at];
          if (st && st.state === "active") sl.mark(st, good ? "done" : "failed", "");
        };
        const frame = { list: inner, splice: "apps", log: ui.log, doing: ui.doing, bar: ui.bar, op: ui.op };
        if (!await streamInstall(current.ip, due.map((e) => e.slug).join(","), false, frame, true, false))
          throw new Error(due.map((e) => e.title || e.slug).join(", ") + ": " + (gLastRefusal || "the update was refused"));
      }
    }
    for (let k = 0; k < themes.length; k++) {
      const t = themes[k], pre = "theme" + k + ":";
      const inner = Object.create(sl);
      inner.splice = (pid, steps) => sl.splice(pid, steps.map((p) => Object.assign({}, p, { id: pre + p.id })));
      inner.enter = (pid) => sl.enter(pre + pid);
      inner.finish = (good) => {
        const st = sl.plan[sl.at];
        if (st && st.state === "active") sl.mark(st, good ? "done" : "failed", "");
      };
      const frame = { list: inner, splice: "theme" + k, log: ui.log, doing: ui.doing, bar: ui.bar, op: ui.op };
      if (!await streamSteps("/api/library/push?kind=theme&name=" + encodeURIComponent(t.file.replace(/\.orbtheme$/i, ""))
          + "&ip=" + encodeURIComponent(ip) + "&overwrite=1" + (t.worn ? "" : "&keep=1"), frame, ip))
        throw new Error("the " + t.name + " theme: " + (gLastRefusal || "the update was refused"));
    }
    ok = true;
  } catch (e) {
    why = (e && e.message) || String(e);
    log("✗ " + why);
  } finally {
    sl.finish(ok);
    ui.doing.textContent = none ? "Nothing to update: this orb is level with the hub"
      : ok ? "Done · " + (current.name || "the orb") + " is up to date" : "Stopped: " + why;
    if (rotWas) {
      const back = await updAllRotation(current.ip || ip, { rotate: "1", every_s: String(rotWas.every_s) });
      log(back ? "rotation back on, every " + rotWas.every_s + " s"
        : "\u2717 the rotation could not be turned back on: set it again on the Apps tab");
    }
    fpLock(false);
    updAllBusy = false;
    try { await loadApps(); } catch (e) { /* the face says so itself */ }
    try { await themeBadgePass(current.ip || ip); } catch (e) { /* the face reads it when opened */ }
    pullFound();
    paintUpdateAll();
  }
}
$("#mn-updall-go").onclick = updateEverything;

// updAllThemes reads the card and the hub library afresh: the themes a run would update.
async function updAllThemes(ip) {
  const d = await themeListWithRetry(ip);
  if (!d || !d.mounted) return [];
  const rows = Array.isArray(d.themes) ? d.themes : [];
  const due = themeDueFrom(rows, await themeLibFor(new Set(rows.map((t) => t.app || "clock"))));
  themeDue = { ip, list: due };
  return due;
}



// ---- New Orb: the one flash a blank board gets -------------------------------
// A fresh flash is the one flash with nothing to preserve: full manifest, NVS
// cleared, exactly as a board leaves the factory. The name is mandatory — the
// hub refuses a nameless fresh flash in the request itself, so no client is
// trusted with that rule — and the hub writes it over the cable the moment the
// app boots, before the stream reports done. The dialog stays open with its
// bar live through the whole write; when done lands, the dialog closes and the
// join dialog opens. The converged path for every flash door runs through
// openJoinDialog, and nothing else navigates.
$("#ob-go").onclick = async () => {
  const port = blanks.length === 1 ? blanks[0].port : $("#ob-port").value;
  if (!port || !blanks.some((b) => b.port === port)) {
    $("#ob-blankstate").textContent = "that cable no longer reads as a blank board — the list follows the physical ports";
    return;
  }
  const name = ($("#ob-name").value || "").trim();
  if (!name) { $("#ob-blankstate").textContent = "the orb needs a name before it can be flashed"; return; }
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
    const r = await streamFlash("/api/flash", { port, mode: "full", wipe: true, name, fresh: true }, ui);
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
      $("#ob-blankstate").textContent = "the flash stopped before its end — the log under the bar says why";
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
// opener, the gate and the press (it adds the LAN arm); only the dismissals live here.
$("#rt-cancel").onclick = () => { $("#rt-mask").hidden = true; };
$("#rt-mask").addEventListener("click", (e) => { if (e.target === $("#rt-mask")) $("#rt-mask").hidden = true; });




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
  const shown = li._shown || li.dataset.mac || "this orb";
  const why = li._forgetWhy || "";
  const log = $("#fj-log"), note = $("#fj-note");
  if (mode !== fjMode) { log.hidden = true; log.textContent = ""; }
  fjMode = mode;
  $("#fj-title").textContent = mode === "cable" ? "What do you want to do?"
    : mode === "drop" ? "Remove this orb?" : "This orb can't be removed yet";
  $("#fj-cable").hidden = mode !== "cable";
  $("#fj-gone").hidden = mode !== "drop";
  $("#fj-wait").hidden = mode !== "wait";
  $("#fj-lonely").disabled = $("#fj-reset").disabled = mode !== "cable";
  $("#fj-forget").disabled = mode !== "drop";
  $("#fj-cancel").disabled = false;
  if (mode === "cable") {
    $("#fj-who").textContent = "This orb is plugged in and still yours to use, so hiding it from the list won't stick. Pick what to do with it instead.";
    note.textContent = "Your choice happens right away.";
    return;
  }
  if (mode === "drop") {
    $("#fj-who").textContent = shown + " isn't plugged in and hasn't been seen for a while, so this just removes it from your list.";
    $("#fj-gone-what").textContent = "Nothing is sent to the orb. It keeps its software, name and settings, and appears again the next time you plug it in or it comes online.";
    note.textContent = "You can add it back later if you change your mind.";
    return;
  }
  $("#fj-who").textContent = shown + " is connected right now, so this page waits for your next move.";
  $("#fj-wait").textContent = why || "The orb is still connected somewhere. Unplug it first, then try again.";
  note.textContent = "There's nothing to click yet. This card updates on its own, and Remove lights up when it's safe.";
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
$("#fj-mask").addEventListener("click", (e) => { if (e.target === $("#fj-mask")) closeForgetDialog(); });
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
  const log = $("#fj-log"); log.hidden = false; log.textContent = "Erasing this orb completely…\n";
  let ok = false;
  try {
    await streamPost("/api/lonely", { port, confirm: "LONELY" }, (ev) => {
      if (ev.log) log.textContent += ev.log + "\n";
      else if (ev.error) log.textContent += "\n\u2717 " + ev.error + "\n";
      else if (ev.done) { log.textContent += "\n\u2713 " + ev.done + "\n"; ok = true; }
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
  const log = $("#fj-log"); log.hidden = false; log.textContent = "Clearing the orb's settings…\n";
  let acked = false;
  try {
    await streamPost("/api/orb/cmd", { port, mac, command: "reset", operand: "ALL" }, (ev) => {
      if (ev.log) log.textContent += ev.log + "\n";
      else if (ev.error) log.textContent += "\n\u2717 " + ev.error + "\n";
      else if (ev.result) {
        acked = ev.result.ack === true;
        log.textContent += (acked ? "\n\u2713 Done — the orb is ready to set up again\n"
                                  : "\n\u2717 The orb didn't accept the reset" +
                                    (ev.result.crash ? " — it crashed taking it: " + ev.result.crash : "") + "\n");
      }
      log.scrollTop = log.scrollHeight;
    });
  } finally {
    fjBusy = false;
  }
  if (acked) {
    pullFound();
    closeForgetDialog();
    $("#mn-find-note").textContent = "Settings cleared — this orb is ready to set up again.";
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
  const log = $("#fj-log"); log.hidden = false; log.textContent = "dropping the row for " + mac + "\n";
  let dropped = false, refusal = "";
  try {
    const r = await hubFetch("/api/fleet/forget", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mac: li.dataset.mac }),
    });
    const j = await r.json().catch(() => ({}));
    dropped = r.ok && j.ok !== false;
    if (!dropped) refusal = j.error || ("the hub refused with HTTP " + r.status);
  } catch (e) { refusal = e.message; }
  finally { fjBusy = false; }
  await pullFound();                       // the row leaves the list, and that closes this
  if (dropped) {
    if (fjRow === li) closeForgetDialog();
    $("#mn-find-note").textContent = "Removed from your list. The orb itself wasn't changed.";
    return;
  }
  log.textContent += "\n\u2717 " + refusal + "\n";
  if (fjRow === li) { paintForgetDialog(); $("#fj-note").textContent = "\u2717 the hub refused this press"; }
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
  { id: "flash", label: "Write the firmware", kind: "bytes" },
  { id: "boot", label: "Start up and look for Wi-Fi networks", kind: "wait" },
  { id: "choose", label: "Choose its network and where it lives", kind: "you" },
  { id: "join", label: "Join the network", kind: "wait" },
  { id: "home", label: "Set its home", kind: "wait" },
  { id: "seed", label: "Install the clock and its face", kind: "wait" },
  { id: "maps", label: "Make its home maps", kind: "wait" },
];
let journey = null;
function journeyAt(id) { if (journey) journey.enter(id); }

function openJoinDialog(port, mac, skipAp) {
  provPort = port;
  provMac = mac || "";
  orbIP = "";
  const gen = ++watchGen;
  $("#ob-watch").textContent = "waiting for the orb to boot…";
  $("#ob-console").textContent = "";
  $("#wj-title").textContent = "Setting up your orb";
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
  showWhereRow(false);
  joinLock(true);
  $("#wj-lock-msg").textContent = lockIntro;
  $("#wj-mask").hidden = false;
  joinWhereShow();
  streamWatch(gen, port, mac, skipAp, "");
}

// joinLock is the boot phase of the join dialog. Until the orb's own scan is in
// there is nothing honest to show — an empty picker is the bug this replaces —
// so the dialog carries a spinner instead of a form, and the spinner is gone
// the moment the form has an answer. The wait keeps its exits: backdrop click
// and Escape, since Cancel lives inside the form.
function joinLock(on, msg) {
  $("#wj-lock").hidden = !on;
  $("#ob-join").hidden = on;
  if (!on) showWhereRow(true);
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
}

async function streamWatch(gen, port, mac, skipAp, ip) {
  await streamPost("/api/watch", { port, mac, skip_ap: !!skipAp, ip: ip || "" }, (ev) => {
    if (gen !== watchGen) return;
    if (ev.log) watchLog(ev.log);
    else if (ev.error) {
      // A watch that cannot answer is still an answer: the orb is on its own
      // AP or off the cable. The dropdown still carries its typed-name and
      // AP-mode answers, so unlocking onto one never shows a dead picker.
      $("#ob-watch").textContent = ev.error;
      populateSerialNetworks([]);
      joinLock(false);
      journeyAt("choose");
    }
    else if (ev.result) onWatchResult(ev.result);
  });
}

function onWatchResult(res) {
  joinLock(false);
  const watch = $("#ob-watch");
  // Every answer but a joined board puts the form in front of the owner: their turn.
  if (!(res.mode === "lan" && res.status && res.status.state === "connected")) journeyAt("choose");
  if (res.mode === "lan") {
    if (res.status && res.status.state === "connected") {
      watch.textContent = "orb is on the LAN at " + res.ip + ", already connected.";
      joinDone(res.ip, res.status);
      return;
    } else {
      // Reachable but NOT connected — wrong passphrase after a router change —
      // is the case the form is for: wired door, boot-scan list, no AP hop.
      populateSerialNetworks(res.networks || []);
      watch.textContent = "orb answered at " + res.ip +
        " but is not on Wi-Fi (state: " + (res.status ? res.status.state : "unknown") + ") — the form writes over the cable.";
    }
  } else if (res.mode === "serial") {
    populateSerialNetworks(res.networks || []);
    watch.textContent = "the boot scan read " + (res.networks || []).length +
      " network" + ((res.networks || []).length === 1 ? "" : "s") + " off the console — wired door, the form writes over the cable.";
    if (!(res.networks || []).length) serialRescan(true); // the boot window closed before the scan was read
  } else if (res.mode === "ap") {
    provApSsid = res.ap_ssid || "";
    populateSerialNetworks(res.networks || []);
    watch.textContent = "orb opened its own provisioning AP — the hub can still write over the cable.";
    if (!(res.networks || []).length) serialRescan(true); // the flash missed the boot rows; drive a fresh scan now
  } else {
    // no_ip / unknown: the hub has no address for it. With a cable bound that is
    // never a dead end — the serial door answers in every state, including
    // joined-and-hidden — so re-drive the scan rather than leaving the picker
    // showing whatever the last round happened to leave, and say what the cable
    // can still do instead of pointing only at an address nobody has.
    if (provPort) {
      watch.textContent = "no address yet: " + (res.reason || "it has not announced itself") +
        " — the cable is still a door; Rescan re-reads its network list and the form writes over the wire.";
      populateSerialNetworks([]);
      serialRescan(true);
    } else {
      watch.textContent = "orb did not announce itself: " +
        (res.reason || "it is flashed and holding — add it by address once you know where it lives") + ".";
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
      if (ev.log) watchLog(ev.log);
      else if (ev.error) {
        const jlog = $("#sp-log");
        jlog.hidden = false;
        jlog.textContent += "rescan: " + ev.error + "\n";
        if (!auto) $("#ob-watch").textContent = "the rescan did not complete — the console says why below; the typed SSID still works.";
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
        if (!auto) $("#ob-watch").textContent = "the orb's own scan read " + nets.length +
          " network" + (nets.length === 1 ? "" : "s") + " over the cable.";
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
    "connected at " + ip + " — " + (st.rssi || "?") + " dBm, fw " + (st.fw || "?") + ".";
  $("#ob-join").hidden = true;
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
  $("#ob-watch").textContent = "connected — seeding the clock and its face, keep this window open\u2026";
  // S6 restores the join-time install S5 deleted, narrowed to the clock. The hub holds the real
  // gate (firmware floor, mounted card, port claim, and now the post-write verify); this call is
  // the moment, not the decision. The home goes first, so the seed's reboot brings the
  // clock up on the orb's own zone.
  $("#ob-watch").textContent = "connected — setting its home\u2026";
  setJoinHome(ip).then((line) => {
    $("#ob-done-msg").textContent += " " + line[0].toUpperCase() + line.slice(1) + ".";
    autoInstall(ip);
  });
  pullFound();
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
      releaseSeed(watch, "already seeded this session — the hub verified it once this page load.");
    } else {
      seedVerdict = prior || "the clock did not install on join";
      releaseSeed(watch, "the seed did not finish: " + seedVerdict + " \u2014 open the orb and press Install on Clock on the Apps tab to run it again.");
    }
    return;
  }
  // Pessimistic placeholder: a run killed by a page reload left standing no verdict, and the
  // next join must replay "died midway", not claim a seed. The real verdict overwrites it below.
  installTried.set(ip, "the install died before it answered; nothing was verified");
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
  if (watch) watch.textContent = "installing the clock from the hub library\u2026";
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
    installTried.set(ip, "the hub stopped answering mid-seed");
    seedVerdict = "the hub stopped answering mid-seed \u2014 the card may be half-written";
    releaseSeed(watch, "the hub stopped answering this seed \u2014 the card may be half-written. " +
      "Open the orb and press Install on Clock on the Apps tab to finish it.");
  }, 5000);
  // The journey is the seed's frame: the hub's plan replaces the seed row, the bar moves
  // with its bytes, and each step's sentence sits under its own row.
  const frame = journey ? { list: journey, splice: "seed" } : null;
  if (watch) watch.textContent = "keep this window open \u2014 it closes its own steps as the orb finishes them";
  let noCard = ""; // the hub's sentence when the orb has no usable SD card
  const done = await streamInstall(ip, "clock", true, frame, false, false, (j, t) => {
    lastBeatAt = Date.now();
    if (j.action === "nocard") {
      noCard = j.note || "this orb has no SD card, so no apps were copied";
      if (journey) journey.skip("waits for an SD card");
    }
    if (released) {
      if (watch) watch.textContent = t + " \u2014 the hub spoke again after the window released; check the orb's Apps face";
      return;
    }
    watchLog(t);
  });
  clearInterval(watchdog);
  if (stalled) {
    if (done) installTried.set(ip, true); // the late verdict was a real finish
    return;
  }
  installTried.set(ip, done ? true : (gLastRefusal || "the clock did not install on join"));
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
  else if (done && journey) { journeyAt("maps"); journey.skip("waits for an SD card"); }
  if (done && noCard) {
    seedVerdict = "nocard";
    releaseSeed(watch, noCard.charAt(0).toUpperCase() + noCard.slice(1) + ".");
  } else if (done) {
    seedVerdict = "verified";
    releaseSeed(watch, gLastVerifyNote
      ? "clock seeded \u2014 " + gLastVerifyNote + "."
      : "clock seeded and verified by the hub.");
  } else {
    seedVerdict = gLastRefusal || "the clock did not install on join";
    // The hub's own refusal is printed whole when it already names what to do — the seeding
    // arm's sentence says "flick the knob onto the clock" (owner ruling, 2026-10-29: a verdict
    // an operator cannot act on reads as the hub failing). Only a refusal with no lever in it
    // gets the page's generic one appended, because "the seed did not finish" alone is a dead
    // end and the page cannot see which lever the dial needs.
    const lever = /flick the knob|press Install/.test(seedVerdict) ? ""
      : " Open the orb and press Install on Clock on the Apps tab to run it again.";
    releaseSeed(watch, "the seed did not finish: " + seedVerdict + "." + lever);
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
  if (watch) watch.textContent = "making its home maps \u2014 keep this window open\u2026";
  try {
    const r = await buildPlaceMaps(ip, (t) => { journey.note(t); if (/writing /.test(t)) watchLog(t); });
    if (!r) journey.skip("no home set: Make maps on the Orb tab once it has one");
    else watchLog("home maps made: " + r.levels + " levels from " + r.tiles + " tiles");
  } catch (e) {
    journey.skip("not made: " + e.message + " \u2014 Make maps on the Orb tab");
    watchLog("the home maps were not made: " + e.message);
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
  if (title) title.textContent = ready ? "Setup complete" : "Setup did not finish";
  if (journey) {
    journey.finish(ready);
    if (ready) $("#wj-stephead").textContent = seedVerdict === "nocard"
      ? "Set up \u00b7 the apps wait for an SD card"
      : "All " + journey.plan.length + " steps done";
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
      st.kind === "wait" && st.budget ? t + " · gives up at " + stepClock(st.budget) : t;
    if (ui.op && st.kind === "wait") ui.op.textContent = t;
  };
  sl.headline = function () {
    const st = sl.plan[sl.at];
    if (ui.head && st) ui.head.textContent = "Step " + (sl.at + 1) + " of " + sl.plan.length + " · " + st.label;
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
      for (let i = sl.at + 1; i < k; i++) if (sl.plan[i].state === "pending") sl.mark(sl.plan[i], "skipped", "not needed");
    }
    sl.at = k;
    sl.since = Date.now();
    const st = sl.plan[k];
    sl.mark(st, "active", st.kind === "you" ? "your turn" : "");
    // A plan longer than its list scrolls; the running stage stays in view.
    st.li.scrollIntoView({ block: "nearest" });
    sl.headline();
    if (ui.bar) {
      const bar = ui.bar.parentElement;
      bar.hidden = st.kind === "you";
      bar.classList.toggle("sweep", st.kind === "wait");
      if (st.kind === "wait") ui.bar.title = "the orb ends this one; the clock says how long it has taken";
      if (st.kind === "bytes") ui.bar.style.width = "0%";
    }
    if (ui.op) ui.op.textContent = "";
    sl.ticker();
  };
  sl.skip = function (note) {
    const st = sl.plan[sl.at];
    if (st) sl.mark(st, "skipped", note);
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
    if (ok) sl.plan.forEach((p) => { if (p.state === "pending") sl.mark(p, "skipped", "not needed"); });
    if (ui.op) ui.op.textContent = "";
    if (ok && ui.bar) ui.bar.style.width = "100%";
    if (!ok && st && ui.head) ui.head.textContent = "Stopped at step " + (sl.at + 1) + " of " + sl.plan.length + " · " + st.label;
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
    if (frame.doing) frame.doing.textContent = "working on " + ip + " — " + describeStep(j);
  };
  const panel = !!(frame && frame.steps);
  if (panel) fpLock(true);
  try {
    const headers = { Accept: "application/x-ndjson" };
    if (body) headers["Content-Type"] = "application/octet-stream";
    const r = await hubFetch(q, body ? { method: "POST", headers, body } : { method: "POST", headers });
    if (!r.ok || !r.body) {
      const t = await r.text().catch(() => "");
      line("refused: HTTP " + r.status + " — " + t);
      // The hub's refusals before a stream starts are one JSON error; its sentence is the
      // headline, not a line in the fold (a v1.2.12 owner saw only "the hub refused it",
      // with the reason behind "the bytes behind the bar").
      let why = t.trim();
      try { const j = JSON.parse(why); if (j && j.error) why = j.error; } catch (e) { /* plain text */ }
      gLastRefusal = why || "HTTP " + r.status;
      if (frame && frame.doing) frame.doing.textContent = "Refused: " + gLastRefusal;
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
        if (j.ok === false && j.error) { refusal = j.error; gLastRefusal = refusal; line("refused: " + j.error); continue; }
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
          sl.skip(j.note || (j.action === "skipped" ? "already there" : "not checked"));
        }
        const t = j.step + ": " + j.action + (j.note ? " — " + j.note : "");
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
        if (j.action === "refused") { refusal = j.note || "the hub refused the run"; gLastRefusal = refusal; }
        if (j.step === "verify" && j.action === "verified") gLastVerifyNote = j.note || "";
      }
    }
    if (frame) {
      if (frame.doing) frame.doing.textContent = ok ? "Done · the orb is back"
        : "Refused: " + (refusal || "the run ended without saying why \u2014 the log below has every line");
      if (sl && planned) sl.finish(ok);
      // A refusal leaves its own line as the panel's last word, and the panel open: the
      // rules for this panel say an operation never closes its own completion row.
      if (!ok && refusal) line("✗ " + refusal);
    }
    return ok;
  } catch (e) {
    line("the hub did not answer: " + (e && e.message ? e.message : e));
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
    case "uploading": return "sending " + j.step + " (" + (j.note || "") + ")";
    case "uploaded": return j.step + " sent; asking the orb to install it";
    case "installing": return "the orb is writing " + j.step + " to its app slot";
    case "installed": return j.step + " installed";
    // A live landing (§63): the app is on the glass and nothing rebooted, so the headline
    // says that instead of the reboot sentence an older orb's "restarted" earns.
    case "loaded": return j.note || j.step + " loaded \u2014 no restart";
    // The clean slate's three words. A panel that ran a wipe and printed nothing would
    // read as a hub that did something to an orb without saying what (owner rule,
    // 2026-10-29: every erase the hub performs is said on the panel).
    case "wiping": return "clearing the board for its first flash" + (j.note ? " (" + j.note + ")" : "");
    case "uninstalled": return j.step + " uninstalled (clean slate)";
    case "erased": return j.step + " erased from the card (clean slate)";
    case "checking": return j.note || "checking the orb";
    case "restarting": return j.note || "the orb is restarting";
    case "restarted": return j.note || "the orb restarted";
    case "storing": return "the orb is checking the file before it stores it";
    case "checking-file": return "the orb is checking the theme file and parking the dial";
    case "making-room": return "packing the other apps' themes together" + (j.note ? " (" + j.note + ")" : "");
    case "moving": return "copying the theme from the SD card into flash" + (j.note ? " (" + j.note + ")" : "");
    case "stored": return "theme stored";
    case "rebooting": return "the orb is rebooting after the store";
    case "skipped": return j.step + " was already there" + (j.note ? " (" + j.note + ")" : "");
    // A wait's beat: the panel's own clock already counts, so the line keeps what the hub
    // is waiting for and the last error it took, not a second running count.
    case "waiting": return (j.note || "waiting for the orb")
      .replace(/ \u2014 still waiting for the orb: \d+s of \d+s/, "");
    // A step the hub could not decide, so it wrote nothing: not a failure of the run.
    case "unchecked": return j.step + " not checked — " + (j.note || "the orb did not answer");
    case "reseeding": return "the shelf did not verify; refilling the baseline (" + (j.note || "") + ")";
    case "verified": return "verified: " + (j.note || "the board answers clean");
    case "nocard": return j.note || "no SD card: the apps wait for one";
    case "refused": return "refused: " + (j.note || "no reason given");
    case "done": return "done";
    default: return j.step + " \u2014 " + j.action;
  }
}


$("#ob-rejoin").onclick = () => {
  $("#ob-done").hidden = true;
  $("#ob-join").hidden = false;
  $("#ob-watch").textContent = "pick a network and connect again — the form writes over the cable.";
};
$("#ob-manage").onclick = async () => {
  if (seedGuard()) return;
  closeJoinDialog();
  $("#ob-flashpanel").hidden = true;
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
  // The # matters: querySelector("ob-name") looks for a TAG, finds none, and the
  // throw killed this press AFTER the dialog had closed — the operator landed on
  // the fleet list with the button they pressed never having navigated anywhere
  // (owner report, 2026-10-29 PM, symptom three).
  openOrbByIP(ip, provMac, { name: ($("#ob-name").value || "").trim() });
};
// The third answer on a finished flash: stay here. A cable flash that worked and
// joined is a completed job, and the two buttons beside this one both move the
// operator somewhere — onto the orb's page, or back into the network form. The
// wait and the form keep their backdrop and Escape exits; the done panel covered
// the whole dialog in buttons, so closing it had to be one of them.
$("#ob-close").onclick = () => { closeJoinDialog(); $("#ob-flashpanel").hidden = true; pullFound(); };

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
    o.textContent = n.ssid + "  (ch " + n.ch + ", " + n.rssi + " dBm" + (n.open ? ", open" : "") + ")";
    sel.appendChild(o);
  });
  const manual = document.createElement("option");
  manual.value = "__manual__";
  manual.textContent = "Other — type the network name";
  sel.appendChild(manual);
  const ap = document.createElement("option");
  ap.value = "__ap__";
  ap.textContent = "No Wi-Fi — run on the orb's own AP";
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
    msg.textContent = "The orb answers on its own open access point" +
      (provApSsid ? " " + provApSsid : "") +
      " — connect to it with your phone and configure the orb there, at http://192.168.4.1/.";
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
  $("#sp-wherestate").textContent = msg || (joinHome
    ? "Home: " + (joinHome.place || "these coordinates") + ". The orb takes its time zone from it."
    : "The clock's time zone comes from this.");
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
  else $("#sp-wherestate").textContent = "no city by that name in the orb's list — try a bigger one nearby, or type coordinates";
});

$("#sp-loc").onclick = () => {
  if (!navigator.geolocation || !window.isSecureContext) {
    joinWhereShow("this browser will only share its location with a page on localhost or https — search for a city instead");
    return;
  }
  $("#sp-wherestate").textContent = "asking this browser where it is…";
  navigator.geolocation.getCurrentPosition((p) => {
    joinHome = { lat: +p.coords.latitude.toFixed(4), lon: +p.coords.longitude.toFixed(4), place: "" };
    joinWhereShow("Home: this browser's location (" + joinHome.lat + ", " + joinHome.lon + "). The orb takes its time zone from it.");
  }, (e) => {
    joinWhereShow("the browser did not say (" + (e.message || "denied") + ") — search for a city instead");
  }, { enableHighAccuracy: false, timeout: 15000, maximumAge: 600000 });
};

// setJoinHome stores the join's home on the orb the moment it answers on the LAN, before
// the seed: the seed reboots the board, and the clock should come up on its own zone. The
// orb places the point itself (its own city list names it and picks the zone), so only
// the point travels. A refusal is reported and the seed still runs; the Orb face's Home
// sets it later. Answers the sentence the done panel shows.
async function setJoinHome(ip) {
  if (!joinHome) return "no home set — the clock runs on UTC until you set one on the Orb face";
  let last = null;
  for (let i = 0; i < 3; i++) {
    try {
      const d = await readDeviceJSON(await hubFetch("/orb/" + encodeURIComponent(ip) + "/api/v1/home", {
        method: "POST", headers: { "Content-Type": "application/json" },
        // a picked town keeps its own name: the orb's table names only the big cities
        body: JSON.stringify(joinHome.name ? { lat: joinHome.lat, lon: joinHome.lon, place: joinHome.name } : { lat: joinHome.lat, lon: joinHome.lon }),
      }));
      if (!d || !d.home || !d.home.set) throw new Error("the orb did not store it");
      return "home " + d.home.place + ", clock on " + (d.zone_label || d.tz);
    } catch (e) {
      last = e;
      await new Promise((r) => setTimeout(r, 2000));
    }
  }
  return "the orb did not take its home (" + (last && last.message) + ") — set it on the Orb face";
}

// The join dialog's own doors, wired here rather than inline: Cancel abandons
// this orb to its open AP — reachable at 192.168.4.1 from any device that
// joins it — and the next flash reopens this same frame for it or for any
// other. The boot wait keeps its exits through the backdrop and Escape.
$("#wj-cancel").onclick = closeJoinDialog;
$("#wj-mask").addEventListener("click", (e) => { if (e.target === $("#wj-mask")) closeJoinDialog(); });
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !$("#wj-mask").hidden) closeJoinDialog();
});

// seedGuard answers the one question every exit from the provisioning window now asks: is a
// join-time seed still crossing the room. closeJoinDialog is the single door all three exits
// (Cancel, backdrop, Escape) go through, so one check there covers every way out. While the
// guard stands it flashes the watch line instead of closing, so the operator sees why the
// dialog will not dismiss rather than thinking the button is dead.
function seedGuard() {
  if (!seedBusy) return false;
  const w = $("#ob-watch");
  if (w) w.textContent = "finishing the seed first — the hub is still writing to the orb\u2026";
  return true;
}

// showWhereRow is one lever, pulled by joinLock. The home row is a join field
// like the other two: a row that hid itself whenever the scan came back empty
// is how this form once read as "the picker is dead".
function showWhereRow(on) { $("#sp-whererow").hidden = !on; }

$("#sp-go").onclick = async () => {
  const jlog = $("#sp-log");
  jlog.hidden = false;
  const picked = $("#sp-ssid").value;
  if (picked === "__ap__") { applySsidChoice(); return; } // the option's own line is the answer
  const ssid = (picked === "__manual__" ? $("#sp-manual").value.trim() : picked).trim();
  if (!ssid) { jlog.textContent = "pick a network or type its name first"; return; }
  if (!provPort) { jlog.textContent = "no bound serial port — flash first"; return; }
  if (!joinHome) {
    jlog.textContent = "say where the orb lives first — the clock's time zone comes from it";
    $("#sp-where").focus();
    return;
  }
  const go = $("#sp-go");
  go.disabled = true;
  jlog.textContent = "";
  journeyAt("join");
  try {
    await streamPost("/api/provision", { port: provPort, ssid, pass: $("#sp-pass").value }, (ev) => {
      if (ev.log) watchLog(ev.log);
      else if (ev.error) jlog.textContent += "error: " + ev.error + "\n";
      else if (ev.result) {
        const n = ev.result;
        if (n.ack && n.ip) {
          jlog.textContent += `accepted "${ssid}" — joined, lease ${n.ip} read over USB.\n`;
        } else {
          jlog.textContent += (n.ack
            ? `accepted "${ssid}" — the hub read no lease on the console; waiting for the board to announce itself.`
            : `no PROV-ACK for "${ssid}" — check the passphrase, or the orb may already be configured (use its AP page).`) + "\n";
        }
        if (n.ack) streamWatch(watchGen, provPort, provMac, true, n.ip || ""); // confirm the USB lease, else re-probe the LAN
        else journeyAt("choose");
      }
      jlog.scrollTop = jlog.scrollHeight;
    });
  } finally {
    go.disabled = false;
  }
};

// ---- passphrase reveal ---------------------------------------------------------
// Every password field on this page gets a show/hide: the join form's whole
// failure mode is one mistyped character, and the one that costs a re-provision
// is the one nobody can see. Shared wiring, identical behaviour on both fields.
for (const pair of [["#sp-pass", "#sp-pass-show"], ["#j-pass", "#j-pass-show"]]) {
  const inp = $(pair[0]), btn = $(pair[1]);
  if (!inp || !btn) continue;
  btn.onclick = () => {
    const show = inp.type === "password";
    inp.type = show ? "text" : "password";
    btn.textContent = show ? "hide" : "show";
    btn.setAttribute("aria-label", (show ? "Hide" : "Show") + " the passphrase");
    inp.focus();
  };
}

$("#j-rescan").onclick = () => loadNetworks(true);

// The picker's standing answer, identical to the New Orb flow's: the scan shows
// what the radio could hear, and "Other — type the network name" is the way to a
// network that hides its SSID — the device's scan asks the driver not to return
// hidden ones, so no sweep will ever list it.
function applyWifiChoice() {
  $("#j-manual").hidden = $("#j-ssid").value !== "__manual__";
}
$("#j-ssid").onchange = applyWifiChoice;

let scanTimer = null;
// busyTries counts the waits this scan has already sat out. "orb busy" is the hub's
// bus saying a page transfer holds the lane for a second or two — a wait with a
// name, not a failed scan — so the picker takes the hint quietly, the way
// themeListWithRetry does. polling marks the follow-up reads after the orb said
// "scanning": its radio is off-channel sweeping, so a dial that cannot connect or
// a read that times out is the scan in progress, not a missing orb (bench,
// 2026-10-31: the first poll after a fresh scan printed "check the IP" against a
// healthy board). Those get eight waits; anything else still prints at once.
async function loadNetworks(fresh, busyTries, polling) {
  const jlog = $("#j-log");
  if (!orbIP) { jlog.textContent = "no orb selected yet"; return; }
  const sel = $("#j-ssid");
  jlog.textContent = "scanning " + orbIP + "…";
  clearTimeout(scanTimer);
  try {
    const r = await hubFetch(`/orb/${orbIP}/api/v1/wifi/scan` + (fresh ? "?fresh=1" : ""));
    const d = await readDeviceJSON(r);
    if (d.status === "scanning") {
      scanTimer = setTimeout(() => loadNetworks(false, 0, true), 1200);
      return;
    }
    const list = d.networks || [];
    const prev = sel.value;
    sel.innerHTML = "";
    for (const n of list) {
      const o = document.createElement("option");
      o.value = n.ssid;
      o.textContent = `${n.ssid}  (${n.rssi} dBm${n.open ? ", open" : ""})`;
      sel.appendChild(o);
    }
    const manual = document.createElement("option");
    manual.value = "__manual__";
    manual.textContent = "Other — type the network name";
    sel.appendChild(manual);
    // A scan that saw nothing still leaves the typed name as a way out, so the
    // picker is never the dead end it once was (same doctrine as the dialog's).
    if (list.some((n) => n.ssid === prev)) sel.value = prev;
    else if (list.length) sel.selectedIndex = 0;
    else sel.value = "__manual__";
    applyWifiChoice();
    jlog.textContent = list.length
      ? list.length + " network(s). Pick one, enter the password."
      : "no networks found — a hidden network can still be typed; or try Rescan";
  } catch (e) {
    const tries = busyTries || 0;
    const m = String((e && e.message) || e);
    const busy = m.indexOf("orb busy") >= 0;
    const sweeping = polling && (m.indexOf("unreachable") >= 0 || m.indexOf("timeout") >= 0
      || m.indexOf("timed out") >= 0);
    if ((busy && tries < 4) || (sweeping && tries < 8)) {
      jlog.textContent = sweeping ? "still scanning \u2014 the orb's radio is sweeping the channels\u2026"
                                  : "waiting for the orb \u2014 a transfer is finishing\u2026";
      scanTimer = setTimeout(() => loadNetworks(fresh, tries + 1, polling), 1500);
      return;
    }
    let msg = "\u2717 scan failed: " + e.message + " — check the IP; Rescan to retry.";
    // 192.168.4.1 is the orb's own AP; a hub wired to the LAN has no route to
    // it, so the honest instruction is to reach the orb's config page from a
    // machine that joined the AP — not to keep hammering an unreachable IP.
    if (orbIP === "192.168.4.1") {
      msg += "\nThis hub is wired to the LAN and cannot reach the orb's AP at 192.168.4.1. Join the orb's open AP from this laptop, or enter the orb's LAN IP once it is on your network, then Rescan.";
    }
    jlog.textContent = msg;
  }
}


$("#j-go").onclick = async () => {
  const log = $("#j-log");
  const ip = orbIP;   // the Wi-Fi card belongs to the orb under management; there is no other target
  const picked = $("#j-ssid").value;
  // The sentinel is never the answer sent: under "Other" the name is what the
  // operator typed, exactly as the New Orb flow reads its own write-in.
  const ssid = (picked === "__manual__" ? $("#j-manual").value.trim() : picked).trim();
  if (!ip) { log.textContent = "enter the orb's LAN IP"; return; }
  if (!ssid) { log.textContent = "pick or type a network first (Rescan if the list is empty)"; return; }
  orbIP = ip;
  // No tz key at all: the zone is the Orb face's picker's door, and the
  // firmware reads an absent key as "keep the stored one".
  const body = { ssid, pass: $("#j-pass").value };
  log.textContent = "→ joining " + ssid + "…";
  try {
    const r = await hubFetch(`/orb/${ip}/api/v1/wifi/join`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    log.textContent += "\n← " + (await r.text());
  } catch (e) { log.textContent += "\n\u2717 " + e.message; }
  // The reply is {"state":"joining"} sent before the radio moves: joining
  // drops the very TCP connection it arrives on, so confirmation is a status
  // poll, exactly like the orb's own page does it.
  const deadline = Date.now() + 30000;
  while (Date.now() < deadline) {
    await new Promise((res) => setTimeout(res, 1500));
    try {
      const r = await hubFetch(`/orb/${ip}/api/v1/status`);
      const s = await r.json();
      if (s.state === "connected") {
        log.textContent += "\n\u2713 connected — the orb is on " + ssid + " at " + ip + ".";
        // This door serves the join dialog when it is the one that knocked, and
        // the orb view's own card otherwise; the branch reads the open frame,
        // not the caller, so both roads land on the same sentence.
        if (!$("#wj-mask").hidden) joinDone(ip, s);
        orbIP = ip;
        pullFound();
        return;
      }
      log.textContent += "\n" + s.state + (s.wifi_reason_name ? " (" + s.wifi_reason_name + ")" : "");
      if (s.wifi_reason_name && /auth|wrong/.test(s.wifi_reason_name) && s.assoc_fails > 2) {
        log.textContent += "\n\u2717 the network refused the credentials — check the password and retry.";
        return;
      }
    } catch (e) { /* the join drops requests mid-flight; the next tick recovers */ }
  }
  log.textContent += "\nstill not connected after 30 s — check the Orbs list in a moment.";
};

async function postOrb(ip, path, body, out) {
  out.hidden = false; out.textContent = "\u2192 POST " + path;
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
  if (fresh) $("#mn-find-note").textContent = fresh + " orb(s) carry older firmware than this hub; the amber tag names them.";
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
  const beat = "check-ins every " + (d.checkinS || 60) + " s";
  const onCable = orbs.filter((o) => o.onCable).length;
  const lanN = orbs.filter((o) => (o.via || []).indexOf("lan") >= 0).length;
  const parts = [];
  if (lanN) parts.push(lanN + " by LAN");
  if (onCable) parts.push(onCable + " on cable");
  state.textContent = (!d.listening
    ? "\u2717 no LAN listener: " + (d.error || "unknown reason")
    : orbs.length
      ? orbs.length + " orb" + (orbs.length === 1 ? "" : "s") + " \u2014 " + parts.join(" + ") + " (" + beat + ")"
      : unproven
        // On the lead and silent, so not a card: the chip did not answer the one
        // question that costs it nothing. The line under the empty list names the
        // door that fits a board running no orb, which is the New Orb flash.
        ? unproven + " board" + (unproven === 1 ? "" : "s") + " on a cable, silent when asked: none announced, and none proven an orb"
        : "no orb seen: none announced, and none on a cable")
    + (d.cableError ? "  \u00b7  port list failed: " + d.cableError : "");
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
    li.textContent = "refused " + (f.name || "a packet") + ": " + f.reason;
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
    state.textContent = "\u2717 discovery unread: " + e.message;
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
    if (!r.ok || !r.body) throw new Error("HTTP " + r.status);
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
        if (!j.ok) { state.textContent = "\u2717 " + (j.error || "the hub refused the stream"); continue; }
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
      state.textContent = "\u2717 discovery stream lost: " + e.message;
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
  $("#mn-find-state").textContent = "\u2717 discovery stream went quiet \u2014 reopening";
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
  upd.title = "this hub carries newer firmware than this orb runs — open it to load";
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
  forget.className = "ghost"; forget.textContent = "Forget";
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
  identify.className = "ghost"; identify.textContent = "Identify"; identify.hidden = true;
  identify.title = "open this board and read the chip once; costs a reboot";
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
  if (o.connected !== true) {
    if (o.onCable) {
      const where = o.ports && o.ports.length ? " (" + o.ports.join(", ") + ")" : "";
      return "on cable" + where;
    }
    return o.reachable === "unknown" ? "asking" : "disconnected";
  }
  if (o.onCable && (!Array.isArray(o.via) || o.via.indexOf("lan") < 0)) {
    const where = o.ports && o.ports.length ? " (" + o.ports.join(", ") + ")" : "";
    return "on cable" + where;
  }
  return "connected";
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
  const addr = o.ip ? o.ip + ":" + o.port : "no address";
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
  const detailText = [addr, o.mac ? "mac " + o.mac : "no mac", o.fw ? "fw " + o.fw : "",
    typeof o.ageS === "number" ? o.ageS + "s" : "",
    // Only the exceptions ride this line. The orb's own TXT state is "normal" whenever it
    // is not provisioning (main/net/orb_mdns.c sends one or the other), so a token every
    // row carries is noise; provisioning, a contested address and a shared name are the
    // three that change what a press on this tile does. Whether the hub's word for the
    // address came from a packet, a dial or a cable is not on this list at all and not
    // on the tile anywhere: it is the hub's accounting, and the operator's one question
    // is answered by the status badge above it.
    o.state && o.state !== "normal" ? o.state.toUpperCase() : "",
    o.contended ? "CONTESTED" : "",
    o.shared ? "shared name" : ""].filter(Boolean).join("  \u00b7  ");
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
  label.title = !o.ip ? (o.refusal || "opens over the cable it is on")
    : softAP ? "reachable only from its own network; the hub cannot dial a SoftAP address"
    : o.contended ? "two boards both announce this address, so the hub will not dial either"
    : (o.refusal || (o.dialable ? "already an address this hub dials"
      : "fills the Orb IP box; the hub dials it only once you load it"));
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
  const why = typeof o.forgetWhy === "string" ? o.forgetWhy : "";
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
  forget.title = !nameable ? "Nothing to remove yet — this orb hasn't finished setting up."
    : forgettable ? "Remove this orb from the list. Nothing is sent to it."
    : liveForget ? (li._livePort
        ? "This orb is plugged in, so choose Reset settings or Erase flash completely."
        : "This orb is still connected, so it can't be removed yet. Open Forget to see why.")
    : (why || "This orb can't be removed right now.");
  // The reason goes on the row as well as in the title. A greyed button with no text is a
  // fault to diagnose rather than a rule to learn, and the operator should not have to
  // hover every row to find out which of the three facts is holding the button back.
  const fwhy = li._fwhy;
  fwhy.hidden = forgettable || liveForget || !nameable;
  fwhy.textContent = !nameable ? "Nothing to remove yet — this orb hasn't finished setting up."
    : (forgettable || liveForget) ? ""
    : (why || "This orb can't be removed right now. Reload the page.");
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
// siteImportPending is this face's word that an orb-studio.net import owns the door: it
// stands from the moment Import fetches the bundle until the editor reports the bake
// (theme.imported) or the pane closes without one. It is what keeps a second press
// out, and what closeThemeEditor reads to decide whether it owes a sentence.
let siteImportPending = false;
// applyPending is an Update press waiting on the other half of its bake: the hub held the
// design (needBake), the editor is open on it, and this is the {key, app, name} needed to
// press the apply door again once the bake is kept. It stands for exactly as long as that
// editor pane does: theme.imported spends it, closeThemeEditor drops it.
let applyPending = null;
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
    return "the hub was still waiting on the orb when this page's own wait ran out; the card walk is slow, not lost";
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
  if (!r.ok || j.ok === false) throw new Error(j.error || ("HTTP " + r.status));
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
    head.textContent = sc ? themeAppTitle(sc) + " themes" : "";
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
    lab.textContent = themeAppTitle(apps[0].slug) + " themes"
      + (n ? " (" + n + ")" : " (none)");
    lab.title = "This orb's only theme-capable app. Compose new theme in the toolbar draws one.";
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
    mk(a.slug, themeAppTitle(a.slug) + (n ? " (" + n + ")" : " (none)"), scope === a.slug);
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
  s.textContent = "This app's editor may run eval (it uses babel@7.29.0 or support@1).";
  s.title = "Its editor.json lists a runtime that compiles code in the browser, so this hub serves its editor, on its own origin only, with 'unsafe-eval'. Every other app's editor runs without it.";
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
    b.title = [c.ups ? c.ups + " theme update" + (c.ups === 1 ? "" : "s") : "",
      c.rebakes ? c.rebakes + " theme" + (c.rebakes === 1 ? "" : "s") + " needing a rebake" : ""].filter(Boolean).join(", ");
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
  if (!r.ok || j.ok === false) throw new Error(j.error || ("HTTP " + r.status));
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
    mark.title = why + " \u2014 click to try again";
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
        return fail("preview read failed: " + msg);
      }
      if (mark) { mark.hidden = true; mark.onclick = null; }
      return;
    }
    if (!r.ok) {
      let why = "HTTP " + r.status;
      try { const j = await r.json(); if (j && j.error) why = j.error; } catch (e) {}
      return fail("preview read failed: " + why);
    }
    b = await r.arrayBuffer().catch(() => null);
  } catch (e) {
    if (e && e.name === "AbortError") return;   // the page moved on; this read no longer belongs to anyone
    return fail("preview read failed: " + (e && e.message ? e.message : String(e)));
  } finally {
    if (previewCtrl === ctrl) previewCtrl = null;
  }
  if (!b || b.byteLength < 4) return fail("preview came back empty");
  const bad = drawPlane(el, b);
  if (bad) return fail(bad);
  el.title = "how this bake poses its dial";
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
  if (w < 1 || h < 1) return "preview named no plane";
  if (dv.byteLength < 4 + w * h * 2) return "preview came short: " + dv.byteLength + " of " + (4 + w * h * 2) + " B";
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
    mark.title = why + " \u2014 click to try again";
    mark.hidden = false;
    mark.onclick = () => { mark.onclick = null; shelfPreviewPlane(el, mark, name); };
  };
  if (mark) { mark.className = "pvq spin"; mark.textContent = ""; mark.title = "reading this plane"; mark.hidden = false; }
  let r, b;
  try {
    r = await hubFetch("/api/theme/shelf-preview?name=" + encodeURIComponent(name));
    if (r.status === 404) {
      const why = await r.json().catch(() => ({}));
      const msg = (why && why.error) ? String(why.error) : "";
      if (msg && !/carries no preview/i.test(msg)) return fail("preview read failed: " + msg);
      if (mark) { mark.hidden = true; mark.onclick = null; }
      return;
    }
    if (!r.ok) {
      let why = "HTTP " + r.status;
      try { const j = await r.json(); if (j && j.error) why = j.error; } catch (e) {}
      return fail("preview read failed: " + why);
    }
    b = await r.arrayBuffer().catch(() => null);
  } catch (e) {
    return fail("preview read failed: " + (e && e.message ? e.message : String(e)));
  }
  if (!b || b.byteLength < 4) return fail("preview came back empty");
  const bad = drawPlane(el, b);
  if (bad) return fail(bad);
  el.title = "how this bake poses its dial";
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
  if (mark) { mark.className = "pvq spin"; mark.textContent = ""; mark.title = "waiting its turn for the card"; mark.hidden = false; }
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
    if (job.mark) { job.mark.className = "pvq spin"; job.mark.textContent = ""; job.mark.title = "reading this plane"; }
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

// themeDueFrom is the card rows a later hub bake of the same name would update, with the
// library file that bake is: what Update everything sends (owner, 2026-11-09: after the run
// "the themes never lose their amber update warnings"). The same newer rule as the counts.
function themeDueFrom(rows, libByApp) {
  const due = [];
  for (const t of rows) {
    if (!t.ok) continue;
    const name = String(t.name || "").toLowerCase();
    const e = name && (libByApp[t.app || "clock"] || []).find((x) => String(x.name || "").toLowerCase() === name);
    const th = e && e.theme;
    if (th && !th.stale && t.serial > 0 && th.serial && th.serial !== t.serial &&
        th.baked > 0 && t.baked > 0 && th.baked > t.baked)
      due.push({ app: t.app || "clock", name: e.name, file: String(th.file || th.stem + ".orbtheme"), worn: !!t.chosen });
  }
  return due;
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

// the themes Update everything would send, for the orb they were read from
let themeDue = { ip: "", list: [] };

// themeBadgeFrom puts the Themes tab's count up from a card listing, reading each app's
// hub library (local, no orb dial) so the tab is right before the face is ever opened.
async function themeBadgeFrom(ip, rows) {
  const lib = await themeLibFor(new Set(rows.map((t) => t.app || "clock")));
  if (ip !== current.ip || typeof tabBadge !== "function") return;
  themeDue = { ip, list: themeDueFrom(rows, lib) };
  paintUpdateAll();
  const { ups, rebakes } = themeUpdateCounts(rows, lib);
  themeUpsByApp = {};
  for (const a of Object.keys(lib)) themeUpsByApp[a] = themeUpdateCounts(rows.filter((t) => (t.app || "clock") === a), lib);
  paintThemeSubBadges();
  tabBadge("themes", ups + rebakes, [ups ? ups + " theme update" + (ups === 1 ? "" : "s") : "", rebakes ? rebakes + " theme" + (rebakes === 1 ? "" : "s") + " needing a rebake" : ""].filter(Boolean).join(", ") + " for this orb");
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
  state.textContent = "reading which apps on this orb can take themes\u2026";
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
    state.textContent = "no theme list from " + ip + ": " + orbWaitWords(e)
      + (themeAppsErr ? " (and no app enumeration: " + themeAppsErr + ")" : "");
    return;
  }
  if (gen !== themeLoadGen) return;   // superseded mid-walk: the newer read paints
  state.classList.remove("spin-wait");
  const rows = Array.isArray(d.themes) ? d.themes : [];
  themeRowsAll = rows;
  renderThemeTabs();
  if (!d.mounted) {
    state.textContent = "no SD card mounted on this orb — themes live on the card"
      + (themeAppsErr ? "; " + themeAppsErr : "");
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
  state.textContent = shown.length + " theme" + (shown.length === 1 ? "" : "s")
    + (scope ? " for " + themeAppTitle(scope) + (themeAppsRows.length === 1 ? " \u2014 the only theme-capable app on this orb" : "")
             : (themeAppsRows.length > 1 ? " for any app on this orb" : ""))
    + " on " + (d.card || "the card") +
    (scope ? (wears ? ", " + themeAppTitle(scope) + " wears \"" + wears + "\"" : ", " + themeAppTitle(scope) + " wears no theme yet")
           : ", drawing \"" + (d.active || "?") + "\"")
    + (d.free_mb ? ", " + d.free_mb + " MB free" : "")
    + (themeAppsErr ? " (" + themeAppsErr + ")" : "");
  // theme-cache-plan: why this app's theme is missing, in the orb's own sentence
  const absent = scope && Array.isArray(d.absent) ? d.absent.find((a) => a.app === scope) : null;
  if (absent && absent.why) state.textContent += " \u00b7 " + absent.why;
  // K10: the face is two lists, what this orb's card holds and what the hub's library holds
  if (shown.length) list.appendChild(themeSection("On " + (current.name || ip), null));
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
  if (libThemeCount) state.textContent += " \u00b7 " + libThemeCount + " in the hub library";
  const shelfN = themeLibraryRows(libApp, rows, state, lib);
  // updates: card rows with a newer shelf bake, or a card copy newer than the drawing
  const ups = Array.from(list.querySelectorAll("li.trow[data-name]:not([data-rebake])")).filter((r) => r.querySelector(".tag.upd")).length;
  // card themes this orb's firmware refuses for their bake: each needs a rebake (or the
  // library's newer bake), so the tab says so the way it says an update is waiting
  const rebakes = list.querySelectorAll("li.trow[data-rebake]").length;
  // the tab counts every app's themes, not just this sub-tab's (themeBadgeFrom)
  themeBadgeFrom(ip, rows).catch(() => {});
  if (ups) state.textContent += " \u00b7 " + ups + " update" + (ups === 1 ? "" : "s") + " in the hub library";
  if (rebakes) state.textContent += " \u00b7 " + rebakes + " need" + (rebakes === 1 ? "s" : "") + " a rebake for this firmware";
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
      state.textContent = state.dataset.base + " \u00b7 reading ahead " + st.done + " of " + st.total + "\u2026";
      setTimeout(tick, 1500);
    } else if (state.dataset.base) {
      // The pass's closing words are the honest end of the line it started: a
      // stand-down in front of this queue, a card that stopped answering, or a
      // quiet done. The next ordinary state write replaces the sentence.
      const tail = (st.note && (st.phase === "done" || st.phase === "failed")) ? " \u00b7 " + st.note : "";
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
  li.textContent = row
    ? themeAppTitle(slug) + " takes themes and this orb has none for it yet."
      + (row.has_page ? " Its own page is the pane: press Open page to see it hosted."
        : row.has_editor ? " Use Compose new theme above to draw the first one."
                        : " Its container ships no editor, so themes for it arrive as .orbtheme files.")
    : (slug ? "the card holds no themes for " + slug + " yet" : "the card holds no themes yet");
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
  btn.textContent = "Compose new theme";
  btn.title = "Draw a new theme in the " + themeAppTitle(slug) + " editor. It lands on the hub's shelf; Install puts it on this orb.";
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
  n.style.cssText = "position:sticky;top:0;z-index:50;padding:8px 14px;background:#5c4a12;color:#fff3c4;font:14px system-ui,sans-serif";
  n.textContent = "Theme editors don't open in Safari. Use Chrome, Edge or Firefox to edit, import or rebake themes; everything else works here.";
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
    throw new Error((j && j.error) || ("HTTP " + r.status));
  }
  const origin = j.data.origin;
  return { origin: origin, src: origin + pathAndQuery + (pathAndQuery.includes("?") ? "&" : "?") + "et=" + encodeURIComponent(j.data.token) };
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
  const why = "The editor could not be opened: " + ((e && e.message) || String(e));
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
  btn.textContent = "Edit";
  btn.title = "Open this theme again in the " + themeAppTitle(row.slug) + " editor, from the design it carries. Send then replaces it on the card.";
  btn.onclick = () => openThemeEditor(row, theme);
  return btn;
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
  const path = base + "?orb=" + encodeURIComponent(themeIP) + "&app=" + encodeURIComponent(row.slug) +
    (orbName ? "&label=" + encodeURIComponent(orbName) : "") +
    (theme && theme.id ? "&theme=" + encodeURIComponent(theme.id) + (theme.src === "shelf" ? "&src=shelf" : "") : "") +
    (theme && theme.entry ? "&entry=" + encodeURIComponent(theme.entry) : "") + (theme && theme.rebake ? "&rebake=1" : "");
  title.textContent = themeAppTitle(row.slug) + " theme editor";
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
  btn.textContent = "Open page";
  btn.title = "See the " + themeAppTitle(slug) + " page as the orb serves it, hosted by the hub. The page keeps its own sandbox; the hub only relays what it asks for.";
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
    throw new Error((j && j.error) || ("HTTP " + r.status));
  }
  const origin = j.data.origin;
  return {
    origin: origin,
    hosted: j.data.hosted === true,
    src: origin + pathAndQuery + (pathAndQuery.includes("?") ? "&" : "?") + "et=" + encodeURIComponent(j.data.token),
  };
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
  if (veil) veil.textContent = "Opening the " + app + " page\u2026";
  title.textContent = app + "'s page";
  frame.setAttribute("title", app + "'s page");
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
    editorOpenRefused(gen, pane, state, new Error("this orb does not host " + app + "'s page right now"));
    return;
  }
  themeEditorOrigin = opened.origin;
  frame.src = opened.src;
  state.textContent = app + "'s page, served by the orb and hosted by the hub.";
}

// openLibraryEditor opens the same pane on Orb Manager's OWN copy of an app's editor
// (design ruling 32): /editor/hub/<app>/ is served out of the hub's app library, so the
// import needs no board in hand, no address, and no card to read an archive off. Since S2
// that door sits on the app's own origin, so the path is handed to editorFrameSrc like any
// other editor URL. The ticket is the one the hub answered the site's bundle with, and the
// editor bakes from it and reports back through the same bridge — with nothing to send to,
// which is what the hub half of themeBridge enforces.
async function openLibraryEditor(slug, ticket) {
  const pane = $("#mn-theme-editor"), frame = $("#mn-theme-editor-frame");
  const title = $("#mn-theme-editor-title"), state = $("#mn-theme-editor-state");
  if (!pane || !frame) return;
  const app = libAppTitle(slug);
  // The veil says what is loading without asking editorVeilSource, which reads an
  // orb's card and would name a board this import never dialed. The hub serves its
  // own bytes, so the wait is short and the sentence is plain.
  const veil = $("#mn-theme-editor .edveil");
  if (veil) veil.textContent = "Opening Orb Manager\u2019s " + app + " editor\u2026";
  pane.classList.add("loading");
  const path = "/editor/hub/" + encodeURIComponent(slug) + "/?app=" + encodeURIComponent(slug) +
    "&import=" + encodeURIComponent(ticket);
  title.textContent = app + " theme editor";
  state.textContent = "";
  themeEditorFrom = "hub";
  themeEditorApp = slug;
  pane.hidden = false;
  document.body.classList.add("editing");
  const gen = ++editorOpenGen;
  let opened = null;
  try { opened = await editorFrameSrc(slug, path); }
  catch (e) {
    editorOpenRefused(gen, pane, state, e);
    if (gen !== editorOpenGen) return;
    // The import door owns a sentence of its own and a button to re-press: this is the
    // ending for an editor that never answered, which is what siteImportClosed words.
    siteImportClosed();
    return;
  }
  if (gen !== editorOpenGen) return;   // a newer open, or a close, outranks this answer
  themeEditorOrigin = opened.origin;
  frame.src = opened.src;
}
// editorVeilSource says on the veil which editor is loading and why. The hub serves its own
// copy for the orb's release and reads the orb's off the card otherwise (editor.go,
// editorFromLibrary); /api/editor/source is the same rule's answer, so the sentence is the
// door's own. Until it answers the veil names only the app.
let editorVeilGen = 0;
async function editorVeilSource(slug) {
  const veil = $("#mn-theme-editor .edveil");
  if (!veil) return;
  const gen = ++editorVeilGen, app = themeAppTitle(slug), orb = current.name || themeIP || "the orb";
  veil.textContent = "Opening the " + app + " editor\u2026";
  let d = null;
  try {
    const r = await hubFetch("/api/editor/source?ip=" + encodeURIComponent(themeIP) + "&slug=" + encodeURIComponent(slug));
    const j = await r.json();
    if (j && j.ok) d = j.data;
  } catch (e) { /* the plain sentence stands */ }
  if (gen !== editorVeilGen || !d) return;
  if (d.source === "library") veil.textContent = "Opening the " + app + " editor " + (d.hub_version || "") + " from the hub\u2026";
  else if (d.relation === "newer" && d.orb_version && d.hub_version)
    veil.textContent = "Reading the " + app + " editor off " + orb + "'s card. It runs " + d.orb_version + " and the hub has " + d.hub_version +
      ", so its own editor opens until the app is updated on it. This takes a few seconds over Wi-Fi.";
  else veil.textContent = "Reading the " + app + " editor off " + orb + "'s card" + (d.orb_version ? " (" + d.orb_version + ")" : "") + ". This takes a few seconds over Wi-Fi.";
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
// themeEditorFrom says whose editor the open frame is: "orb" for the board in hand's own
// copy, "hub" for Orb Manager's copy opened from the home view's Theme library. The bridge
// and the close both ask it, because a hub editor has no orb to send a bake to and no card
// list to repaint when it closes.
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

function closeThemeEditor() {
  const pane = $("#mn-theme-editor"), frame = $("#mn-theme-editor-frame");
  if (!pane) return;
  if (themeEditorBusy) return;
  const wasOpen = !pane.hidden;
  const wasImport = siteImportPending;
  siteImportPending = false;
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
  // The editor writes the card behind this page's back (its sends dial the hub
  // directly), so the list under the pane is whatever it was before the editor opened.
  // Closing re-reads it, so a theme sent from the editor is on the list the owner returns
  // to (owner report, 2026-11-03). An editor opened from the home view's Theme library
  // wrote the hub's library instead of a card, and that is the list it returns to.
  if (wasOpen && themeEditorFrom === "hub") loadLibThemes();
  else if (wasOpen && themeIP) loadThemes(themeIP);
  if (wasImport) siteImportClosed();
  applyClosed();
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
  // H1b ruling 32: this frame is Orb Manager's own editor, opened from the home view's
  // Theme library. It may report itself ready, close, say it is busy, and say a bake
  // landed in the library — the four things that need no board — and it may not ask for
  // the two that do: there is no orb here to update, and no card to send to.
  if (themeEditorFrom === "hub") {
    if (m.type === "theme.update") return;
    if (m.type === "theme.save") {
      back({ state: "error", message: "this editor has no orb: open an orb\u2019s Themes tab to send a theme" });
      return;
    }
  }
  // gal7-5: a hosted page's document is the app author's bytes exactly as an editor's
  // are, but it is not an editor. It may say it is ready, say it is busy, and ask the
  // pane away; save, update and import are claims it has no standing to make, because
  // opening a page never promised it the hub's send.
  if (themeEditorFrom === "page") {
    if (m.type === "theme.ready") { back({ state: "ok" }); return; }
    if (m.type === "theme.close") { closeThemeEditor(); return; }
    if (m.type === "theme.busy") { themeEditorBusy = !!m.on; return; }
    back({ state: "error", message: "this frame is a hosted page, not an editor: it does not get the hub\u2019s send" });
    return;
  }
  if (m.type === "theme.ready") { back({ state: "ok" }); return; }
  if (m.type === "theme.close") { closeThemeEditor(); return; }
  if (m.type === "theme.busy") { themeEditorBusy = !!m.on; return; }
  // H1-3: an orb-studio.net import's own word that the bake landed in the hub's library.
  // The message is the editor's half of the door; the Theme library's link field is the
  // other, and this is the only place the two meet. An import for an app this frame
  // did not open is not this frame's news, so it is dropped like any other stranger.
  if (m.type === "theme.imported") {
    if (!themeEditorApp || m.app !== themeEditorApp) return;
    const kept = typeof m.name === "string" ? m.name : "";
    // An Update press holding this frame's bake finishes through that press rather than as a
    // plain import: the orbs and the removals are the hub's remaining steps, not this page's.
    if (applyPending) applyLanded(kept);
    else siteImportLanded(kept);
    say("imported " + (kept || "the theme"));
    return;
  }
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
      title: "Update the " + m.app + " app?",
      body: "Update the " + m.app + " app on " + (current.name || themeIP) + " now?",
      detail: "The editor asked for it. Orb Manager installs its own copy of the app.",
      yes: "Update", safe: true,
    })) { say("update not started"); return; }
    say("updating " + m.app + " on " + themeIP + "\u2026");
    let ok = false;
    try {
      ok = await streamInstall(themeIP, m.app, false, null, true, false, (j, t) => { if (t) say(t); });
    } catch (e) { say("update refused: " + e.message); return; }
    if (!ok) { say("the update did not finish \u2014 the Apps page shows why"); return; }
    say("updated " + m.app + "; reopening the editor\u2026");
    if (pane) pane.classList.add("loading");
    frame.src = frame.src;   // a cross-origin frame cannot be reloaded from here (S2)
    return;
  }
  if (m.type !== "theme.save") return;
  if (!m.container || typeof m.container !== "string") {
    back({ state: "error", message: "the editor sent no container" }); return;
  }
  const name = typeof m.name === "string" ? m.name : "";
  say("storing " + name + "\u2026");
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
    ui.doing.textContent = "sending " + (name || "the theme") + " to " + themeIP;
    ui.log.textContent = ""; ui.bar.style.width = "0%"; ui.bar.title = ""; ui.op.textContent = "";
    ui.live.textContent = "";
    let id = "";
    const ok = await streamSteps("/api/theme/upload?ip=" + encodeURIComponent(themeIP) + "&overwrite=1",
      ui, themeIP, (j) => { if (j.action === "done") id = j.step || ""; }, body);
    if (!ok) throw new Error(gLastRefusal || "the orb did not take it \u2014 the progress panel says why");
    fpClose();
    say("stored \u201c" + (name || "?") + "\u201d (" + (id || "?") + ")");
    back({ state: "stored", themeId: id });
    await loadThemes(themeIP);
  } catch (e) {
    say("refused: " + e.message);
    back({ state: "error", message: e.message });
  }
}

if (window.addEventListener) window.addEventListener("message", themeBridge);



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
  id.title = "the orb files this theme under sha256(name)[:12]; install and delete name it this way";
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
    pool.textContent = t.stored ? "in the pool" : "on the card only";
    pool.title = t.stored
      ? "This app's theme has a copy in the orb's theme memory: it opens at once."
      : "This app's theme was moved out of the orb's theme memory to make room for another app's. It is copied back from the card, with its preview on the glass, the next time the app opens.";
    li.appendChild(pool);
  }
  // An overwrite leaves the name, and so the id, alone: the row can read active while
  // the card holds newer bytes than the glass is drawing. Saying so is the difference
  // between an operator who re-installs and one who waits for a face that never comes.
  if (t.changed) {
    const stale = document.createElement("span");
    stale.className = "tag upd";
    stale.textContent = "update ready \u2014 Activate to draw the card's newer copy";
    stale.title = "the installed slot holds an older copy of this theme; use it again to draw this one";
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
    bad.textContent = rebake ? "needs a rebake" : "not loadable: " + (t.why || "unknown");
    if (rebake) {
      bad.title = "This orb's firmware refuses this bake: " + t.why + ". Rebake it from the hub library's copy, or make it again in the editor.";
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
    why.textContent = "last try failed: " + list.try_why;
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
    why.textContent = "last store did not finish \u2014 press Activate again";
    why.title = list.staged_why;
    li.appendChild(why);
  }
  const use = document.createElement("button");
  use.className = "ghost";
  // D38: the verb is activate. The door behind it is still Migration 1's one
  // press — the store of a card file into the slot, and the reboot that draws
  // it — but the row is answering "put this on the wall", which is what
  // activate says and Store, beside an Install button, did not.
  use.textContent = "Activate";
  use.disabled = !t.ok || (t.active && !t.changed);   // a changed active row redraws on a press
  if (t.changed && t.ok) use.className = "upd";
  // Migration 1 made this the ONE press: the door answers once the copy is queued and
  // the orb reboots onto the new face when it verifies, so the press is not over when
  // the POST returns. watchThemeJob follows the row to its witness and the state line
  // says rebooting, stored, or refused — never a silent no-op.
  use.onclick = async () => {
    use.disabled = true;
    state.textContent = "storing " + t.name + " \u2014 queued; the copy takes a few seconds";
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
        state.textContent = "store refused: " + orbWaitWords(e);
        use.disabled = false;
        return;
      }
      postRanOut = true;
    }
    // Out of a wait that ran out there is no verdict yet, and the job is the orb's
    // own: follow it to its witness like every other path of this press does.
    if (postRanOut) state.textContent = "storing " + t.name + " \u2014 still following the job";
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
  del.textContent = "Remove from card";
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
      title: "Remove from card?",
      body: "\u201c" + t.name + "\u201d (" + t.id + ") comes off " + (t.ip || themeIP || "this orb") + "'s card.",
      detail: "The firmware's delete is a plain unlink, so there is no undo from here."
        + (activeNow
          ? " It is the theme its app wears: the app goes back to its no-theme face "
            + "and stays there until a theme is stored again."
          : ""),
      yes: "Remove from card",
    })) return;
    del.disabled = true;
    state.textContent = "removing " + t.name + "\u2026";
    try {
      const d = await themePost("/api/theme/delete", { ip: themeIP, id: t.id });
      // Firmware from v1.6.4 lets a worn theme go without a restart; the hub says
      // which (restarts), and only an older orb is waited for.
      if (d && d.deactivated && d.restarts !== false) {
        state.textContent = "removed " + t.name + " \u2014 the dial is rebooting onto its base face";
        await themeWaitBack(state, t.name);
      }
      // Un-load the card faces BEFORE the re-read, the order the Apps face's own
      // erase button already keeps. cardChanged drops the themes mark this flow is
      // mid-way through re-drawing, so after the await the status poll's showTab
      // starts a second read over the one just painted, and the pane's rows land
      // twice. A later un-load costs nothing: the poll re-fires on the next tick.
      cardChanged();   // the Apps face draws the same card: its file listing is now this theme's shorter
      await loadThemes(themeIP);
    } catch (e) { state.textContent = "remove refused: " + e.message; del.disabled = false; }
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
    rb.textContent = "Rebake all (" + stale.length + ")";
    rb.title = "Open the " + themeAppTitle(app) + " editor and rebake every theme an orb on the current firmware would refuse, from the design each carries. The new bakes replace the old ones in the hub library; nothing is sent to an orb.";
    rb.onclick = () => openThemeEditor(edRow, { rebake: true });
  }
  list.appendChild(themeSection("In the hub library", rb));
  const forget = async (e, what, btn) => {
    btn.disabled = true;
    try {
      const r = await hubFetch("/api/library/forget?app=" + encodeURIComponent(app) + "&name=" + encodeURIComponent(e.name) + "&what=" + what, { method: "POST" });
      const d = await r.json().catch(() => null);
      if (!d || !d.ok) throw new Error((d && d.error) || ("HTTP " + r.status));
      state.textContent = what === "draft" ? "discarded the unsent changes to " + e.name : e.name + " \u00b7 removed from the hub library";
      loadThemes(themeIP);
    } catch (x) {
      state.textContent = "the hub refused it: " + x.message;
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
    if (!th) tag("draft", "mut", "Saved in the editor, never baked: Edit opens it, and Send to orb there bakes it into a theme");
    else if (th.stale) tag("needs a rebake", "warn", "An orb on the current firmware would refuse this bake: " + th.stale);
    else tag(e.state === "changed" ? "theme \u00b7 unsent changes" : "theme", e.state === "changed" ? "warn" : "",
      e.state === "changed" ? "Changes saved in the editor that have not been baked: Edit opens them, Send to orb there bakes them in" : "Baked, in the hub library");
    // H1-3: a theme the hub fetched off a site wears where it came from, beside what
    // it is. The tag names the host; the tooltip carries the design's own address and
    // the version that was baked, which is the pair an owner asks for next.
    if (th && th.origin) {
      tag("from " + siteHostOf(th.origin.site), "mut",
        "Imported from " + th.origin.site + "/t/" + th.origin.designId +
        " (version " + th.origin.version + ")");
    }
    if (th && th.made_with) tag("made with " + th.made_with, "mut", "The editor release that made this design; opening it in a newer editor updates it when saved or sent");
    const card = onCard[e.name.toLowerCase()], cardSerial = card ? card.serial : 0;
    const orbLabel = current.name || themeIP || "this orb";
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
    if (refusedLi && !fixes) tag("needs a rebake for " + orbLabel, "warn", "This orb's firmware refuses its copy, and this bake too would be refused: Rebake on the card's row bakes it again from its design");
    else if (older) tag("older than " + orbLabel + "'s copy", "mut", "This orb's card holds a later bake of this theme than the hub library does");
    else if (unsure) tag("differs from " + orbLabel + "'s copy", "mut", "The two are different bakes, and one carries no bake time, so the hub cannot say which is newer; the card row above can replace the orb's copy with this one");
    else if (newer) {
      tag("newer than " + orbLabel + "'s copy", "mut", "This orb's card holds an older bake of this theme; its row above has Update");
      if (cardLi) {
        const u = document.createElement("span");
        u.className = "tag upd";
        u.textContent = "update available";
        u.title = "The hub library holds a newer bake of this theme: Update sends it over this copy";
        cardLi.querySelector(".ttags").appendChild(u);
      }
    } else if (th && cardSerial) tag("on " + (current.name || themeIP || "this orb"), "mut", "This orb's card holds a theme by this name");
    if (th) tag(Math.round((th.bytes || 0) / 1024) + " KB", "mut");
    let ed = null, dc = null;
    if (canEdit && (e.draft || (th && th.can_reopen))) {
      ed = document.createElement("button");
      ed.type = "button";
      ed.className = "ghost";
      ed.textContent = "Edit";
      ed.title = "Open it in the " + themeAppTitle(app) + " editor" + (e.state === "changed" ? ", with its unsent changes" : "") + ". Send to orb there bakes it under the same name.";
      ed.onclick = () => openThemeEditor(edRow, { entry: e.name });
      li.appendChild(ed);
      // the refused card copy's own fix when this bake will not do: bake it again in the editor
      const cardActs = refusedLi && !fixes && refusedLi.querySelector(".acts");
      if (cardActs && cardActs.children[1] && cardActs.children[1].classList.contains("slot")) {
        const rb2 = document.createElement("button");
        rb2.type = "button";
        rb2.className = "upd";
        rb2.textContent = "Rebake";
        rb2.title = "Open it in the " + themeAppTitle(app) + " editor from the hub library's design. Send to orb there bakes it for this firmware and replaces the refused copy.";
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
      inst.textContent = newer ? "Update" : unsure ? "Replace" : "Install";
      // OS v1.6.0+: a store chooses the theme and the app wears it, no restart; an upgrade of
      // a theme its app does not wear (keep) only replaces the card's copy
      const wears = keep ? " Its app keeps the theme it wears." : " " + themeAppTitle(app) + " wears it, with no restart.";
      inst.title = newer ? "Replace this orb's copy with the hub library's newer bake." + wears
        : unsure ? "Send the hub library's bake over this orb's copy. One of the two carries no bake time, so the hub cannot tell which is newer." + wears
        : "Send this theme to the orb in hand. The orb stores it the moment it verifies." + wears;
      inst.onclick = async () => {
        if (!themeIP) { state.textContent = "no orb in hand \u2014 connect one first."; return; }
        const orbName = current.name || themeIP;
        if (typeof askConfirm === "function" && !await askConfirm({
          title: (newer ? "Update " : unsure ? "Replace " : "Install ") + (f.title || f.file) + "?",
          body: keep ? orbName + "'s card gets the newer " + (f.title || f.file) + "; " + themeAppTitle(app) + " keeps the theme it wears."
            : newer ? orbName + " gets the newer " + (f.title || f.file) + "; " + themeAppTitle(app) + " wears it."
            : unsure ? orbName + "'s copy of " + (f.title || f.file) + " is replaced with the hub's; " + themeAppTitle(app) + " wears it."
            : orbName + " gets " + (f.title || f.file) + "; " + themeAppTitle(app) + " wears it.",
          detail: "No restart: the app changes its look the next time it is on the dial, at once if it is there now.",
          yes: newer ? "Update" : unsure ? "Replace" : "Install",
        })) return;
        btn.disabled = true;
        fpOpen();
        const ui = fpUI();
        ui.doing.textContent = "installing " + (f.title || f.file) + " on " + themeIP;
        ui.log.textContent = ""; ui.bar.style.width = "0%"; ui.bar.title = "";
        ui.op.textContent = "pushing"; ui.live.textContent = "";
        state.textContent = "installing " + (f.title || f.file) + " \u2014 the file is crossing";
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
          state.textContent = "install refused \u2014 read the progress panel";
          btn.disabled = false;
          return;
        }
        try {
          // The push answers done only once the orb has stored the theme and come back from
          // its reboot, so this wait is a belt: it returns on the first answer.
          state.textContent = (f.title || f.file) + " is stored and the orb is back \u2014 re-reading the card";
          await themeWaitBack(state, f.title || f.file);
          fpClose();
          await loadThemes(themeIP);
        } catch (e) {
          ui.doing.textContent = "theme install refused";
          ui.log.textContent = "\u2717 " + e.message;   // the panel stays open with its reason
          state.textContent = "install refused: " + e.message;
          btn.disabled = false;
        }
        if (appMissing) {
          // The hub names the app's title when its shelf carries the .orbapp; the slug is
          // the honest fallback when it does not, and the offer only stands when the shelf
          // HAS the app — the hub cannot install what it does not hold.
          const a = ((libCache && libCache.apps) || []).find((x) => x.slug === appMissing);
          const aTitle = (a && a.title) || appMissing;
          if (a && typeof askConfirm === "function" && await askConfirm({
            title: "Install " + aTitle + "?",
            body: (f.title || f.file) + " is on " + orbName + "'s card, but " + aTitle + " isn't installed on it.",
            detail: "Installing it puts " + aTitle + " on the dial wearing this theme.",
            yes: "Install " + aTitle,
          })) {
            state.textContent = "installing " + aTitle + " on " + themeIP + "\u2026";
            let okApp = false;
            try {
              okApp = await streamInstall(themeIP, appMissing, false, null, true, false,
                (j, t) => { if (t) state.textContent = t; });
            } catch (e) { state.textContent = aTitle + " install refused: " + e.message; }
            if (!okApp) { state.textContent = aTitle + " did not install \u2014 the Apps face says why"; return; }
            state.textContent = aTitle + " installed; re-reading the card";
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
      dc.textContent = "Discard changes";
      dc.title = "Drop the unsent changes and keep the theme as it was baked";
      dc.onclick = () => forget(e, "draft", dc);
      li.appendChild(dc);
    }
    const rm = document.createElement("button");
    rm.className = "ghost";
    rm.textContent = "Remove from hub library";
    rm.title = "Take " + e.name + " out of this hub's library" + (th ? ", baked theme and all" : "") + ". No orb and no SD card is touched.";
    rm.onclick = async () => {
      if (typeof askConfirm === "function" && !await askConfirm({
        title: "Remove it from the hub library?",
        body: e.name + (th ? " and its baked theme are" : " is") + " removed from the hub.",
        detail: "An orb already drawing it keeps drawing it. This removes only the hub's copy.",
        yes: "Remove from library",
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
    catch (e) { state.textContent = name + " is away \u2014 the orb is rebooting (" + (n * 1.5 | 0) + " s)"; }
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
    catch (e) { state.textContent = "storing " + t.name + " \u2014 the orb is mid-reboot; waiting"; continue; }
    if (d.job_busy) { state.textContent = "storing " + t.name + " \u2014 the copy is running, " + n + " s"; continue; }
    if (d.try_id === t.id && d.try_why) {
      state.textContent = "could not store " + t.name + ": " + d.try_why;
      // Re-read the rows: since §31 the orb marks an undrawable bundle not-loadable
      // at the list itself, so a refusal is very likely already a greyed Store button
      // and a reason tag on this row. An operator who watches only the state line
      // should not have to press Re-read to see the verdict that produced it.
      await loadThemes(themeIP);
      return;
    }
    if (d.staged_id === t.id) {
      state.textContent = "the last store of " + t.name + " did not finish \u2014 press Activate again to complete it";
      return;
    }
    if (d.active === t.name) {
      state.textContent = "the dial is drawing " + t.name;
      await loadThemes(themeIP);
      return;
    }
    const row = (d.themes || []).find((x) => x.id === t.id);
    if (row && row.chosen) {            // OS v1.6.0+: chosen, no restart
      state.textContent = t.name + " is chosen \u2014 its app wears it";
      await loadThemes(themeIP);
      return;
    }
    if (row && row.stored) {            // older firmware: the store reboots onto it
      state.textContent = "stored " + t.name + " \u2014 the orb is rebooting onto it";
      continue;
    }
    state.textContent = "storing " + t.name + " finished without its witness \u2014 the rows were re-read";
    await loadThemes(themeIP);
    return;
  }
  state.textContent = "storing " + t.name + " still going after two minutes \u2014 re-read the card";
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
  const why = r.t.active ? "the dial is already drawing it"
            : !r.t.ok ? "not loadable \u2014 nothing to store"
            : failed ? "this read failed \u2014 retry it on the row"
            : "scroll = previous / next theme \u00b7 click = store it on the dial";
  ovCap.textContent = "";
  const b = document.createElement("b");
  b.textContent = r.t.name;
  const hint = document.createElement("span");
  hint.textContent = (ovIdx + 1) + " of " + ovRows.length + " \u2014 " + why;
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
  state.textContent = "asking the orb to re-read its card\u2026";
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
        state.textContent = "refused: " + why;
        return;
      }
      state.textContent = "the card is mid-transfer \u2014 waiting to ask again\u2026";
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

// ---- The Theme library on the home view ------------------------------------------
//
// Orb Manager's own shelf of themes, listed under the fleet (orb-os-net design ruling
// 32). The shelf belongs to the hub rather than to a board, so this is the one place
// themes are read with no orb in hand — which is also why the door onto orb-studio.net
// lives here and not in an orb's Themes tab: an import is fetched by the hub, baked by
// the hub's own copy of the app's editor, and kept on the hub's shelf, and none of that
// ever asks a board. Getting one ONTO a board stays that board's Themes tab's Install.
//
// libApps is the same listing's app rows, kept for two answers this view needs and has
// no orb to ask: what an app is called, and whether Orb Manager carries an editor for it.
let libApps = [];

function libAppTitle(slug) {
  const row = libApps.find((a) => a.slug === slug);
  if (row && row.title) return row.title;
  return String(slug == null ? "" : slug);
}

// loadLibThemes draws the shelf. A read that fails leaves the rows on screen standing —
// they were the truth a moment ago and are better than a blank list — and says so in
// the state line, which is the same rule every other read on this page keeps.
// #21: one line naming where a library is, in startup's own words (LibStatusLines, so the
// screen and the log cannot disagree), and where the hub writes when that is elsewhere (a
// read-only resolved directory falls back to the user config dir). kind: "themes" | "apps".
function libWhere(el, data, kind) {
  if (!el || !data) return;
  const line = (Array.isArray(data.status) ? data.status : []).find((l) => l.indexOf(kind + " =") >= 0 || l.indexOf("no " + kind + " directory") >= 0) || "";
  const dir = kind === "themes" ? data.themesDir : data.appsDir;
  const writes = kind === "themes" ? data.writableThemesDir : data.writableAppsDir;
  el.textContent = line.replace(/^library: /, "") + (writes && writes !== dir ? " \u00b7 writes to " + writes : "");
  el.hidden = !el.textContent;
}

async function loadLibThemes() {
  const list = $("#mn-lib-list"), state = $("#mn-lib-state");
  let data = null;
  try {
    const r = await hubFetch("/api/library");
    const j = await r.json().catch(() => ({}));
    if (!r.ok || !j || j.ok !== true) throw new Error((j && j.error) || ("HTTP " + r.status));
    data = j.data || {};
  } catch (e) {
    if (state) state.textContent = "the library could not be read: " + e.message;
    return;
  }
  libApps = Array.isArray(data.apps) ? data.apps : [];
  libWhere($("#mn-lib-where"), data, "themes");
  // the door onto orb-studio.net shows only on a hub that has it open (-site)
  const site = data.site === true;
  for (const id of ["#mn-site-btn", "#mn-lib-upload"]) { const b = $(id); if (b) b.hidden = !site; }
  if (!site && $("#mn-site-row")) $("#mn-site-row").hidden = true;
  // The site is open on this hub, so the manage view's render also reads the link: which
  // of the four states it is in, and — linked — the account's designs beside the shelf.
  if (site) loadSiteLink();
  const themes = (Array.isArray(data.themes) ? data.themes.slice() : []).sort((a, b) => {
    // App first, then theme, both case-insensitive: the shelf is scanned for a name
    // inside an app, and a shelf of one app must still read alphabetically.
    const ka = [libAppTitle(a.app).toLowerCase(), String(a.title || a.file || "").toLowerCase()];
    const kb = [libAppTitle(b.app).toLowerCase(), String(b.title || b.file || "").toLowerCase()];
    if (ka[0] !== kb[0]) return ka[0] < kb[0] ? -1 : 1;
    if (ka[1] !== kb[1]) return ka[1] < kb[1] ? -1 : 1;
    return 0;
  });
  if (list) {
    list.textContent = "";
    if (!themes.length) {
      const li = document.createElement("li");
      li.className = "hint";
      li.textContent = site ? "No themes yet. Import one from orb-studio.net, or keep one from an orb\u2019s Themes tab."
        : "No themes yet. Keep one from an orb\u2019s Themes tab.";
      list.appendChild(li);
    }
    for (const t of themes) {
      const li = document.createElement("li");
      li.className = "trow";
      li.dataset.file = String(t.file || "");
      const info = document.createElement("div");
      info.className = "tinfo";
      const tags = document.createElement("div");
      tags.className = "ttags";
      const name = document.createElement("b");
      name.textContent = t.title || t.file || "";
      // The same builder the Themes tab's library rows use, for the same reason: the
      // name and the host are bytes off disk, so they go in through the DOM and never
      // as markup.
      const tag = (text, cls, tip) => {
        const el = document.createElement("span");
        el.className = "tag" + (cls ? " " + cls : "");
        el.textContent = text;
        if (tip) el.title = tip;
        tags.appendChild(el);
      };
      tag(libAppTitle(t.app), "mut", "A theme for the " + libAppTitle(t.app) + " app");
      // An imported theme wears where it came from, exactly as it does on an orb's
      // Themes tab: the tag names the host, the tooltip carries the address and the
      // version that was baked.
      if (t.origin) {
        tag("from " + siteHostOf(t.origin.site), "mut",
          "Imported from " + t.origin.site + "/t/" + t.origin.designId + " (version " + t.origin.version + ")");
      }
      info.append(name, tags);
      li.appendChild(info);
      list.appendChild(li);
    }
  }
  if (state) {
    const n = themes.length;
    state.textContent = `${n} theme${n === 1 ? "" : "s"}`;
  }
}

// ---- Updates ------------------------------------------------------------------
//
// The one Updates list (orb-os-net design §7.6, ruling 26). It gathers every kind of
// update on the home view because the hub knows about them whether or not a board is in
// hand: the Orb Manager row comes from g3-1's cached release verdict and needs no orb, the
// firmware and app rows restate the reads the tabs already make, and the theme rows are the
// site's own answer about each imported design. It is a catalog — the amber buttons on a
// board's own tabs still do the acting.
//
// The rows go in through the DOM and never as markup: a shared name is bytes off a site,
// and a list that interpolated them would let a design's name write this page.
async function loadUpdates() {
  const list = $("#mn-updates-list"), state = $("#mn-updates-state"), count = $("#mn-updates-count");
  const section = $("#mn-updates");
  let data = null;
  try {
    const r = await hubFetch("/api/updates");
    // The Updates list asks the site, so it lives behind the same door as Import (-site):
    // with the door shut the hub has no /api/updates, and the section stays hidden rather
    // than telling everyone a list they were never offered could not be read.
    if (r.status === 404) { if (section) section.hidden = true; return; }
    if (section) section.hidden = false;
    const j = await r.json().catch(() => ({}));
    if (!r.ok || !j || j.ok !== true) throw new Error((j && j.error) || ("HTTP " + r.status));
    data = j.data || {};
  } catch (e) {
    // A failed read leaves the rows standing and says so beside them: they were the truth
    // a moment ago, and an empty list would be a claim the hub never made.
    if (state) state.textContent = "the update list could not be read: " + e.message;
    return;
  }
  const items = Array.isArray(data.items) ? data.items : [];
  if (state) state.textContent = "";
  if (count) count.textContent = String(items.length);
  if (!list) return;
  list.textContent = "";
  if (!items.length) {
    const li = document.createElement("li");
    li.className = "hint";
    li.textContent = "Nothing to update.";
    list.appendChild(li);
    return;
  }
  for (const it of items) list.appendChild(updateRow(it, data));
}

// The four kinds the §7.6 table names, in the words an operator reads rather than the
// token the endpoint carries. An unknown kind is drawn with its own token: a hub that
// grows a fifth row should show it rather than drop it.
const UPDATE_KIND_WORDS = { manager: "Orb Manager", firmware: "Firmware", app: "App", theme: "Theme" };

// updateRow is one offer: what it is, from what to what, and its choices at the row's end.
// The builder is the Theme library's own shape, for the reason the spec gives: same page,
// same list, same box around a row.
function updateRow(it, data) {
  const li = document.createElement("li");
  li.className = "trow";
  li.dataset.kind = String(it.kind || "");
  li.dataset.key = String(it.key || "");
  const info = document.createElement("div");
  info.className = "tinfo";
  const name = document.createElement("b");
  name.textContent = it.title || String(it.key || "");
  const tags = document.createElement("div");
  tags.className = "ttags";
  const kind = document.createElement("span");
  kind.className = "tag mut";
  kind.textContent = UPDATE_KIND_WORDS[it.kind] || String(it.kind || "update");
  tags.appendChild(kind);
  info.append(name, tags);
  li.appendChild(info);
  const acts = document.createElement("div");
  acts.className = "acts";
  li.appendChild(acts);
  updateRowLine(it, tags);
  updateRowActions(it, data, acts);
  return li;
}

// updateRowLine writes what a row states about itself besides its name: the version it is
// offered at, the rename it carries, or why it has no button at all.
function updateRowLine(it, tags) {
  const say = (text, cls, tip) => {
    const el = document.createElement("span");
    el.className = "tag" + (cls ? " " + cls : "");
    el.textContent = text;
    if (tip) el.title = tip;
    tags.appendChild(el);
  };
  if (it.gone === true) {
    // §7.4's sentence, with the theme's own name in it: the site has nothing to say about
    // the design any more, and the theme is not therefore a problem. One OK retires the
    // origin, which is the keep the operator would have pressed anyway.
    const n = document.createElement("span");
    n.className = "upnote";
    n.textContent = (it.title || "This theme") + " is no longer shared on orb-studio.net; the theme stays, and Orb Manager will stop checking it.";
    tags.appendChild(n);
    return;
  }
  if (it.renamed === true) say("renamed", "warn", "The design was renamed since this theme was imported.");
  if (it.from && it.to) {
    const both = document.createElement("span");
    both.className = "upfrom";
    both.textContent = it.from + " \u2192 " + it.to;
    tags.appendChild(both);
  }
  if (it.note) {
    const n = document.createElement("span");
    n.className = "upnote";
    n.textContent = it.note;
    tags.appendChild(n);
  }
}

// updateRowActions draws the buttons the endpoint offered. A choice the hub did not name
// gets no button, and an empty actions cell is the row saying "nothing to press here",
// which is a true answer rather than a broken one.
function updateRowActions(it, data, acts) {
  const choices = Array.isArray(it.choices) ? it.choices : [];
  const btn = (label, cls) => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = cls || "ghost";
    b.textContent = label;
    acts.appendChild(b);
    return b;
  };
  for (const c of choices) {
    if (c === "download") {
      const b = btn("Download");
      b.title = "Opens the site\u2019s download page in a new tab. Orb Manager never replaces its own running binary.";
      b.onclick = () => {
        const url = data && data.downloadUrl;
        if (url) window.open(url, "_blank", "noopener");
      };
    } else if (c === "skip") {
      const b = btn("Skip this version");
      b.title = "Hide this one version. The next newer one is offered again.";
      b.onclick = () => skipUpdate(it, b);
    } else if (c === "keep") {
      const b = btn("Keep my version");
      b.title = "Keep this copy exactly as it is, name included, and stop checking it for updates for good.";
      b.onclick = () => keepUpdate(it, b);
    } else if (c === "update") {
      // g3-3 wired this: the press bakes the newer version, installs it where the old one
      // was worn, and removes the old one last. A rename says so ON the button, because the
      // word that changes on an orb's face is the one thing no operator should learn from a
      // note read afterwards.
      const to = String(it.to || ""), from = String(it.title || "");
      const renamed = Boolean(to) && (it.renamed === true || to !== from);
      const u = btn(renamed ? "Update (renames to \u201c" + to + "\u201d)" : "Update", "primary");
      u.id = "upd-" + String(it.kind || "") + "-" + String(it.key || "");
      u.dataset.kind = String(it.kind || "");
      u.dataset.key = String(it.key || "");
      u.title = renamed
        ? "Bake the newer version as \u201c" + to + "\u201d, put it on every orb wearing \u201c" + from + "\u201d, and remove \u201c" + from + "\u201d only once they all have it."
        : "Bake the newer version and put it on every orb already wearing this one.";
      u.onclick = () => applyUpdate(it, u, "");
    }
  }
  if (it.gone === true) {
    const b = btn("OK");
    b.title = "Understood. Orb Manager stops checking this theme.";
    b.onclick = () => keepUpdate(it, b);
  }
}

async function skipUpdate(it, b) {
  await postUpdate("/api/updates/skip", { kind: it.kind, key: it.key, version: it.version || 0 }, b);
}

// keepUpdate also re-reads the shelf: the theme loses its "from <site>" tag the moment its
// origin is gone, and a library row still wearing it would be a lie the page kept.
async function keepUpdate(it, b) {
  await postUpdate("/api/updates/keep", { kind: it.kind, key: it.key }, b);
  loadLibThemes();
}

// postUpdate presses one refusal and repaints on the way back. The press is disabled while
// it is in flight, because a list that repainted twice under an operator who pressed once
// looks like a hub that did not listen.
async function postUpdate(url, body, b) {
  const state = $("#mn-updates-state");
  if (b) b.disabled = true;
  try {
    const r = await hubFetch(url, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    const j = await r.json().catch(() => ({}));
    if (!r.ok || !j || j.ok !== true) throw new Error((j && j.error) || ("HTTP " + r.status));
    if (state) state.textContent = "";
  } catch (e) {
    if (state) state.textContent = "that answer was not recorded: " + e.message;
    if (b) b.disabled = false;
    return;
  }
  await loadUpdates();
}

// applyUpdate presses one Update (§7.4, §7.6). The hub does the three steps in its own order
// and answers either their result or the bake it still needs: a hub whose baker is a browser
// answers needBake, and the editor door this page already uses for a pasted link does that
// half — this file remembers what was pressed, and the frame's own "imported" word finishes it.
// The button is disabled for the length of the press, which is the only moment the press owns
// it: a refusal hands it back, and a row that no longer offers the update is gone on the repaint.
async function applyUpdate(it, u, baked) {
  const state = $("#mn-updates-state");
  if (u) u.disabled = true;
  if (state) state.textContent = "applying \u201c" + (it.title || "this theme") + "\u201d\u2026";
  const body = { kind: it.kind, key: it.key };
  if (baked) body.baked = baked;
  let data = null, refusal = "";
  try {
    const r = await hubFetch("/api/updates/apply", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    const j = await r.json().catch(() => ({}));
    if (!r.ok || !j || j.ok !== true) refusal = (j && j.error) || ("HTTP " + r.status);
    else data = j.data;
  } catch (e) {
    refusal = "the hub did not answer: " + orbWaitWords(e);
  }
  if (refusal) {
    if (state) state.textContent = "\u2717 " + refusal;
    if (u) u.disabled = false;
    return;
  }
  if (data && data.needBake) {
    applyStart(it, data);
    return;
  }
  await loadUpdates();
  loadLibThemes();
  updateApplied(data, state);
}

// applyStart hands the held design to Orb Manager's own editor, in the words the import door
// uses for the same two refusals: an app this hub does not carry, or carries without an
// editor, cannot bake anything, and the update is still on the row to be pressed another way.
function applyStart(it, data) {
  const state = $("#mn-updates-state");
  const shared = data.newName || "the theme";
  if (!libApps.length) loadLibThemes();
  const app = libApps.find((a) => a.slug === data.app);
  if (!app) {
    applyRefused("\u201c" + shared + "\u201d is a theme for the " + libAppTitle(data.app) +
      " app, which Orb Manager doesn\u2019t carry");
    return;
  }
  if (!app.has_editor) {
    applyRefused("\u201c" + shared + "\u201d needs the " + libAppTitle(data.app) +
      " editor, and Orb Manager\u2019s copy of " + libAppTitle(data.app) + " has none");
    return;
  }
  applyPending = { key: String(it.key || ""), app: data.app, name: shared };
  if (state) state.textContent = "baking \u201c" + shared + "\u201d in Orb Manager\u2019s " +
    libAppTitle(data.app) + " editor\u2026";
  openLibraryEditor(data.app, data.ticket);
}

// applyRefused says why an update that was offered could not be applied here, and repaints so
// the row is not left holding a press that will not land.
function applyRefused(why) {
  applyPending = null;
  const state = $("#mn-updates-state");
  if (state) state.textContent = "\u2717 " + why;
  loadUpdates();
}

// updateApplied words the outcome the hub actually reported, including the half-landed case:
// the note is the old copy still standing somewhere, and it is read rather than smoothed over.
function updateApplied(data, state) {
  applyPending = null;
  if (!state || !data) return;
  const n = Array.isArray(data.installedOn) ? data.installedOn.length : 0;
  let line = data.renamed
    ? "\u2713 \u201c" + data.oldName + "\u201d is now \u201c" + data.newName + "\u201d"
    : "\u2713 \u201c" + (data.newName || "the theme") + "\u201d is updated";
  line += n ? " on " + n + (n === 1 ? " orb" : " orbs") : " in the theme library";
  if (data.note) line += " \u2014 " + data.note;
  state.textContent = line;
}

// applyLanded is the second half of a needBake apply: the editor kept the newer bake, so this
// presses the apply door again with its name and lets the hub finish the orbs and the removals.
function applyLanded(name) {
  const p = applyPending;
  if (!p) return;
  applyPending = null;
  applyUpdate({ kind: "theme", key: p.key, title: p.name }, null, name || p.name);
}

// applyClosed ends an apply whose editor went away without keeping a bake. The row is re-read
// rather than left mid-sentence: the update is still offered, and the next press starts over.
function applyClosed() {
  if (!applyPending) return;
  applyPending = null;
  const state = $("#mn-updates-state");
  if (state) state.textContent = "the editor closed without baking the update: press Update again";
  loadUpdates();
}

// ---- Import from orb-studio.net ------------------------------------------------------
//
// The Theme library's door onto the site (orb-os-net design §7.1, slices H1 and H1b).
// The hub does the fetching (h1-1's POST /api/site/import): it dials GET
// <site>/api/hub/theme/<id>, checks the bundle, and holds it under a one-time ticket.
// This page never speaks to the site — it hands the ticket to Orb Manager's OWN copy of
// the editor for the app the design names (h1b-1's /editor/hub/<app>/), and that editor
// bakes it under the shared name and keeps it in the library (h1b-2). What is left here
// is the part only the page can do: say which app the design turned out to be for, say
// whether Orb Manager can bake it at all, and say what came of it.

// siteHostOf names the site a library row came from off its origin record. An
// unparsable site is still a site: the row says where it came from in kind, and the
// tooltip carries the raw string for whoever wants the exact bytes.
function siteHostOf(site) {
  try {
    return new URL(String(site || "")).host || "a site";
  } catch (e) {
    return "a site";
  }
}

$("#mn-site-btn").onclick = () => {
  const row = $("#mn-site-row"), link = $("#mn-site-link");
  if (!row) return;
  row.hidden = !row.hidden;
  if (!row.hidden && link) link.focus();
  // Opening the door brings the My orb-studio.net section on screen with it: read its state so
  // a linked hub shows the list and an in-flight attempt resumes waiting.
  if (!row.hidden) loadSiteLink();
};
$("#mn-site-go").onclick = () => { siteImportPress(); };
$("#mn-site-link").onkeydown = (e) => { if (e.key === "Enter") siteImportPress(); };

// H3 §7.1 hub step 2: the "From orb-studio.net" tray, built here rather than in index.html
// so the Updates section keeps its markup of record and the block appears beside it at the
// first look. Rows come from /api/site/inbox, which reads the hub's disk and never the
// network, so the block opens on a plane's wifi. It refreshes with the tab's own idiom —
// loadSiteInbox runs where loadUpdates runs — and adds no polling of its own: the hub
// loop's minute is the poll. A hub whose doors are not there at all answers 404, and the
// section stays hidden rather than reporting a block nobody was offered.
async function loadSiteInbox() {
  const section = siteInboxSection();
  const list = document.getElementById("mn-inbox-list"), state = document.getElementById("mn-inbox-state"), count = document.getElementById("mn-inbox-count");
  let data = null;
  try {
    const r = await hubFetch("/api/site/inbox");
    if (r.status === 404) {
      if (section) section.hidden = true;
      const wrap = document.getElementById("mn-orbonly");
      if (wrap) wrap.hidden = true;
      return;
    }
    if (section) section.hidden = false;
    const j = await r.json().catch(() => ({}));
    if (!r.ok || !j || j.ok !== true) throw new Error((j && j.error) || ("HTTP " + r.status));
    data = j.data || {};
  } catch (e) {
    // A failed read leaves the rows standing, as the Updates list does: they were the
    // truth a moment ago, and an empty tray would be a claim the hub never made.
    if (state) state.textContent = "the inbox could not be read: " + e.message;
    return;
  }
  const items = Array.isArray(data.items) ? data.items : [];
  // §7.3: the block's refresh is the enumeration's cadence too — the walk dials orbs and the
  // site, so it happens on the tab's own idiom and never on a timer of its own.
  loadOrbOnlyThemes();
  if (state) state.textContent = "";
  if (count) count.textContent = String(items.length);
  if (!list) return;
  list.textContent = "";
  if (!items.length) {
    const li = document.createElement("li");
    li.className = "hint";
    li.textContent = "Nothing waiting.";
    list.appendChild(li);
    return;
  }
  for (const it of items) list.appendChild(siteInboxRow(it, data));
}

// siteInboxSection is the block's own little build-once, mirroring #mn-updates' shape:
// an h3 with a count, a themelist ul, a state span. It rides in beside the Updates
// section, which index.html owns untouched.
function siteInboxSection() {
  const existing = document.getElementById("mn-inbox");
  if (existing) return existing;
  const anchor = $("#mn-updates");
  if (!anchor || !anchor.parentNode) return null;
  const section = document.createElement("section");
  section.id = "mn-inbox";
  section.className = "fleet";
  section.hidden = true;
  const h = document.createElement("h3");
  h.textContent = "From orb-studio.net ";
  const c = document.createElement("span");
  c.id = "mn-inbox-count";
  c.className = "count";
  h.appendChild(c);
  const ul = document.createElement("ul");
  ul.id = "mn-inbox-list";
  ul.className = "themelist";
  const st = document.createElement("span");
  st.id = "mn-inbox-state";
  st.className = "hint";
  // §7.3 hub step 4: the orb-only sub-block rides inside this section rather than beside it,
  // because it is the same news about the same site — only the shelf is missing. It is built
  // hidden: a hub that cannot answer the door hides the sub-block and not the tray.
  const wrap = document.createElement("div");
  wrap.id = "mn-orbonly";
  wrap.hidden = true;
  const oh = document.createElement("h4");
  oh.textContent = "Themes on orbs only";
  const ol = document.createElement("ul");
  ol.id = "mn-orbonly-list";
  ol.className = "themelist";
  const ost = document.createElement("span");
  ost.id = "mn-orbonly-state";
  ost.className = "hint";
  wrap.append(oh, ol, ost);
  section.append(h, ul, st, wrap);
  anchor.parentNode.insertBefore(section, anchor);
  return section;
}

// loadOrbOnlyThemes reads §7.3's enumeration into the sub-block. The door dials the operator's
// orbs and asks the site about the names the shelf does not carry, so this runs when the block
// refreshes and not on a timer; a failed read leaves the rows standing, same rule as the tray —
// they were the truth a moment ago and an empty list would be a claim the hub never made.
async function loadOrbOnlyThemes() {
  const wrap = document.getElementById("mn-orbonly");
  const list = document.getElementById("mn-orbonly-list"), state = document.getElementById("mn-orbonly-state");
  if (!wrap || !list) return;
  let rows = null;
  try {
    const r = await hubFetch("/api/site/orb-themes");
    if (r.status === 404) { wrap.hidden = true; return; }
    const j = await r.json().catch(() => ({}));
    if (!r.ok || !j || j.ok !== true) throw new Error((j && j.error) || ("HTTP " + r.status));
    rows = j.data && Array.isArray(j.data.themes) ? j.data.themes : [];
  } catch (e) {
    // A door that exists and cannot answer shows its heading and its sentence rather than
    // hiding: an unreadable enumeration is news, and hiding the block would be a claim.
    wrap.hidden = false;
    if (state) state.textContent = "the orbs\u2019 cards could not be read: " + e.message;
    return;
  }
  wrap.hidden = false;
  if (state) state.textContent = "";
  list.textContent = "";
  if (!rows.length) {
    const li = document.createElement("li");
    li.className = "hint";
    li.textContent = "Nothing untracked.";
    list.appendChild(li);
    return;
  }
  for (const t of rows) list.appendChild(orbOnlyRow(t));
}

// orbOnlyRow is one enumeration row: name · app · the orbs wearing it, and the one button that
// does anything about it — or, for a gone answer, the sentence and nothing to press, because a
// name the site retired is news rather than an offer.
function orbOnlyRow(t) {
  const li = document.createElement("li");
  li.className = "trow";
  const name = String(t.name || "theme");
  const info = document.createElement("div");
  info.className = "tinfo";
  const b = document.createElement("b");
  b.textContent = name;
  const line = document.createElement("div");
  line.className = "ttags";
  const tag = document.createElement("span");
  tag.className = "tag mut";
  if (t.gone) {
    tag.textContent = name + " is gone from the site.";
    info.append(b, line);
    line.appendChild(tag);
    li.appendChild(info);
    return li;
  }
  const orbs = Array.isArray(t.orbs) ? t.orbs.map(String) : [];
  tag.textContent = name + " \u00b7 " + String(t.app || "?") + " \u00b7 on " + (orbs.length ? orbs.join(", ") : "an orb");
  line.appendChild(tag);
  info.append(b, line);
  li.appendChild(info);
  const acts = document.createElement("div");
  acts.className = "acts";
  const go = document.createElement("button");
  go.type = "button";
  go.textContent = "Track this theme";
  go.addEventListener("click", () => { orbOnlyAdopt(t, go); });
  acts.appendChild(go);
  li.appendChild(acts);
  return li;
}

// orbOnlyAdopt is the Track this theme press. The hub's answer is the apply door's own payload,
// so the outcome is said exactly the way an update row's apply result is said — and a needBake
// answer goes to the same editor door an update press opens, holding the theme NAME as its key:
// that is the key the settle press must arrive with, and the only one this row knows.
async function orbOnlyAdopt(t, go) {
  const state = document.getElementById("mn-orbonly-state");
  if (go) go.disabled = true;
  if (state) state.textContent = "asking orb-studio.net about \u201c" + String(t.name || "") + "\u201d\u2026";
  let data = null, refusal = "";
  try {
    const r = await hubFetch("/api/site/orb-themes/adopt", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: t.name }),
    });
    const j = await r.json().catch(() => ({}));
    if (!r.ok || !j || j.ok !== true) refusal = (j && j.error) || ("HTTP " + r.status);
    else data = j.data;
  } catch (e) {
    refusal = "the hub did not answer: " + orbWaitWords(e);
  }
  if (refusal) {
    if (state) state.textContent = "\u2717 " + refusal;
    if (go) go.disabled = false;
    return;
  }
  if (data && data.needBake) {
    applyStart({ kind: "theme", key: String(t.name || "") }, data);
    return;
  }
  updateApplied(data, state);
  loadSiteInbox();
  loadUpdates();
  loadLibThemes();
}

async function siteImportPress() {
  const link = $("#mn-site-link"), go = $("#mn-site-go"), st = $("#mn-site-state");
  if (!link || !go || !st) return;
  if (siteImportPending) return;
  const text = String(link.value || "").trim();
  if (!text) { st.textContent = "paste a theme\u2019s link from orb-studio.net first"; return; }
  siteImportPending = true;
  go.disabled = true;
  st.textContent = "fetching the theme\u2026";
  let data = null, refusal = "";
  try {
    const r = await hubFetch("/api/site/import", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ link: text }),
    });
    const j = await r.json().catch(() => ({}));
    if (!r.ok || j.ok === false) refusal = j.error || ("HTTP " + r.status);
    else data = j.data;
  } catch (e) {
    refusal = "the hub did not answer: " + orbWaitWords(e);
  }
  if (refusal) {
    st.textContent = "\u2717 " + refusal;
    siteImportEnded();
    return;
  }
  await finishSiteImport(data);
}

// siteInboxRow is one hold: §8's wording — `<name> · from <site> · waiting` or `… ·
// delivered <relative time>` — with the row's two acts. Rows are built from nodes, not
// markup, exactly as updateRow builds. The relative time is the send's: the tray knows
// when the item was sent, and a delivered row's age is the send's age.
function siteInboxRow(it, data) {
  const li = document.createElement("li");
  li.className = "trow";
  const info = document.createElement("div");
  info.className = "tinfo";
  const name = document.createElement("b");
  name.textContent = String(it.name || it.designId || it.itemId || "theme");
  const line = document.createElement("div");
  line.className = "ttags";
  const tag = document.createElement("span");
  tag.className = "tag mut";
  const siteName = data && data.site ? siteHostWords(String(data.site)) : "orb-studio.net";
  tag.textContent = String(it.name || "theme") + " \u00b7 from " + siteName
    + (it.claimed ? " \u00b7 delivered " + siteInboxAgo(it.sentAt) : " \u00b7 waiting");
  line.appendChild(tag);
  info.append(name, line);
  li.appendChild(info);
  const acts = document.createElement("div");
  acts.className = "acts";
  const add = document.createElement("button");
  add.type = "button";
  add.textContent = "Add to library";
  const bye = document.createElement("button");
  bye.type = "button";
  bye.className = "ghost";
  bye.textContent = "Dismiss";
  add.addEventListener("click", () => { siteInboxAdd(it, add, bye); });
  bye.addEventListener("click", () => { siteInboxDismiss(it, li); });
  acts.append(add, bye);
  li.appendChild(acts);
  return li;
}

// siteInboxAgo words an ISO instant the way a person reads a tray: minutes, hours, days.
function siteInboxAgo(iso) {
  const t = Date.parse(String(iso || ""));
  if (!isFinite(t)) return "\u2014";
  const s = Math.max(0, Math.floor((Date.now() - t) / 1000));
  if (s < 60) return "just now";
  if (s < 3600) return Math.floor(s / 60) + "m ago";
  if (s < 86400) return Math.floor(s / 3600) + "h ago";
  if (s < 86400 * 30) return Math.floor(s / 86400) + "d ago";
  return "a while ago";
}

// siteHostWords is the hub's site minus its scheme: the name §8's "from <site>" prints.
function siteHostWords(base) {
  return String(base).replace(/^https?:\/\//, "").replace(/\/+$/, "");
}

// siteInboxAdd hands the held bytes to the hub, and the hub's answer to the paste
// import's own tail: one editor path, one judgement about the app and its version. The
// row's buttons sit out of the way while the import is in flight.
async function siteInboxAdd(it, add, bye) {
  add.disabled = true;
  bye.disabled = true;
  let data = null, refusal = "";
  try {
    const r = await hubFetch("/api/site/inbox/add", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ itemId: it.itemId }),
    });
    const j = await r.json().catch(() => ({}));
    if (!r.ok || j.ok === false) refusal = j.error || ("HTTP " + r.status);
    else data = j.data;
  } catch (e) {
    refusal = "the hub did not answer: " + orbWaitWords(e);
  }
  if (refusal) {
    const st = document.getElementById("mn-inbox-state");
    if (st) st.textContent = "\u2717 " + refusal;
    add.disabled = false;
    bye.disabled = false;
    return;
  }
  await finishSiteImport(data);
  const st = document.getElementById("mn-inbox-state"), pst = $("#mn-site-state");
  if (st && pst && pst.textContent) st.textContent = pst.textContent;
  loadSiteInbox();
}

// siteInboxDismiss deletes the hold and leaves §8's "Dismissed." in the row's place until
// the repaint takes it; the re-read that follows is the repaint.
async function siteInboxDismiss(it, li) {
  let refusal = "";
  try {
    const r = await hubFetch("/api/site/inbox/dismiss", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ itemId: it.itemId }),
    });
    const j = await r.json().catch(() => ({}));
    if (!r.ok || j.ok === false) refusal = j.error || ("HTTP " + r.status);
  } catch (e) {
    refusal = "the hub did not answer: " + orbWaitWords(e);
  }
  if (refusal) {
    const st = document.getElementById("mn-inbox-state");
    if (st) st.textContent = "\u2717 " + refusal;
    return;
  }
  if (li) {
    li.textContent = "";
    const span = document.createElement("span");
    span.className = "hint";
    span.textContent = "Dismissed.";
    li.appendChild(span);
  }
  loadSiteInbox();
}

// finishSiteImport is the shared tail of an orb-studio.net import: the hub has fetched a
// bundle and held it under a ticket, and this decides whether Orb Manager can bake it and,
// if so, opens the hub's own copy of the app's editor on that ticket. It is reached from
// both doors H2 §7.2 opened — the pasted link (siteImportPress) and a signed-in owner's own
// design (siteDesignImport) — so the two share one copy of this judgement. It answers into
// #mn-site-state and frees the door itself on every refusal.
async function finishSiteImport(data) {
  const st = $("#mn-site-state");
  if (!st) return;
  const shared = (data && data.sharedName) || "the theme";
  // The two answers this needs are the library's, not any orb's, so the shelf is read
  // first when this page has not read it yet — which is exactly the state a home view
  // that has never left the fleet is in.
  if (!libApps.length) await loadLibThemes();
  const title = libAppTitle(data.app);
  const app = libApps.find((a) => a.slug === data.app);
  // A1 §7.5: the version the theme needs is the store's first live version that reads its
  // schema (ruling 21), never the version that saved it; null with no store or no schema.
  const need = await siteThemeNeeds(data);
  if (app && need && app.version && verCompare(app.version, need.version) < 0) {
    st.textContent = "\u2717 \u201c" + shared + "\u201d is for " + need.title + " " + need.version
      + " or later, and Orb Manager has " + app.version;
    const offer = await siteThemeGetApp(data);
    if (offer && st.parentNode) st.parentNode.insertBefore(offer, st.nextSibling);
    siteImportEnded();
    return;
  }
  if (!app) {
    st.textContent = need
      ? "\u2717 \u201c" + shared + "\u201d is for " + need.title + " " + need.version + " or later, which Orb Manager doesn\u2019t carry"
      : "\u2717 \u201c" + shared + "\u201d is a theme for the " + title + " app, which Orb Manager doesn\u2019t carry";
    // A1 §7.5: the sentence always implied an offer, and on a hub whose store is open
    // the offer now stands beside it — Get <Title> (the catalogue's title, never the
    // slug), the add door at newest live, and then this same tail runs again so the
    // bake proceeds. No catalogue, no door, no entry, no live version: null, and this
    // line is exactly what H1b wrote, with no ghost of a button.
    const offer = await siteThemeGetApp(data);
    if (offer && st.parentNode) st.parentNode.insertBefore(offer, st.nextSibling);
    siteImportEnded();
    return;
  }
  if (!app.has_editor) {
    st.textContent = "\u2717 \u201c" + shared + "\u201d needs the " + title + " editor, and Orb Manager\u2019s copy of " + title + " has none";
    siteImportEnded();
    return;
  }
  st.textContent = "baking \u201c" + shared + "\u201d in Orb Manager\u2019s " + title + " editor\u2026";
  openLibraryEditor(data.app, data.ticket);
}

// siteThemeNeeds answers {title, version}: the store's first live version of the theme's
// app whose editor reads the theme's schema (the catalogue's readers map), or null when the
// store is shut, unread, lacks the app, or the bundle named no schema.
async function siteThemeNeeds(data) {
  if (typeof siteApps !== "function" || siteAppsDoorShut || !data || !data.schema) return null;
  let cat = siteAppsCache;
  if (!cat) {
    try { cat = await siteApps(false); } catch (e) { return null; }
  }
  const ent = ((cat && cat.apps) || []).find((a) => a && a.slug === data.app);
  const v = ent && ent.readers && ent.readers[String(data.schema)];
  return v ? { title: ent.title || ent.slug, version: v } : null;
}

// siteThemeGetApp builds the §7.5 press for a theme whose app the shelf lacks, or
// returns null when there is nothing to offer. It reads the catalogue through the
// same face-level reader as the Apps tab — never dialing the site, and never asking a
// hub whose /api/site/apps is shut — and takes the entry's title for the button's
// words. The press is siteAppAdd (newest live, the door's own six checks) followed by
// a fresh shelf read and the ordinary import tail: add, bake, and only then the row's
// own Install, which this never touches.
async function siteThemeGetApp(data) {
  if (typeof siteApps !== "function" || siteAppsDoorShut) return null;
  let cat = siteAppsCache;
  if (!cat) {
    try { cat = await siteApps(false); } catch (e) { return null; }
  }
  const ent = ((cat && cat.apps) || []).find((a) => a && a.slug === data.app);
  if (!ent || !ent.version) return null;
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "ghost";
  btn.textContent = "Get " + (ent.title || ent.slug);
  btn.title = "Fetch " + (ent.title || ent.slug) + " " + ent.version
    + " from the store into the hub library and carry on with this import.";
  btn.onclick = async () => {
    const st = $("#mn-site-state");
    btn.disabled = true;
    if (st) st.textContent = "fetching " + (ent.title || ent.slug) + " " + ent.version + "\u2026";
    const got = await siteAppAdd(ent.slug, ent.version);
    if (!got.ok) {
      if (st) st.textContent = "\u2717 " + got.error;
      btn.disabled = false;
      return;
    }
    await loadLibThemes();   // the shelf now holds the app this theme was baked for
    await finishSiteImport(data);
  };
  return btn;
}

// siteImportEnded frees the door after a fetch that never reached an editor. The
// link keeps what was typed: the operator is about to read why it failed, and a
// field they can fix is worth more than a clean one.
function siteImportEnded() {
  siteImportPending = false;
  const go = $("#mn-site-go");
  if (go) go.disabled = false;
}

// siteImportLanded is the import's own success line, posted by the editor through
// themeBridge once the hub has kept the bake. The theme is in Orb Manager's library and
// not on any board yet, which is what the sentence says: opening that board's Themes tab
// and pressing Install is still its own step. The shelf is re-read so the new row is
// there before the operator looks for it.
function siteImportLanded(name) {
  siteImportPending = false;
  const st = $("#mn-site-state"), link = $("#mn-site-link"), go = $("#mn-site-go");
  if (st) st.textContent = "\u2713 \u201c" + (name || "?") + "\u201d is in the theme library. Open an orb\u2019s Themes tab to put it on the orb; Close the editor to see it in the list.";
  if (link) link.value = "";
  if (go) go.disabled = false;
  loadLibThemes();
}

// siteImportClosed words the ending the page cannot explain. The editor refused, or
// the operator closed it mid-bake, and the only account of why is the line the
// editor itself was painting when it went away — so this says whose sentence to read
// rather than inventing one. A ✓ already standing is the import's own answer and
// stays up.
function siteImportClosed() {
  const st = $("#mn-site-state");
  siteImportEnded();
  if (!st || String(st.textContent).indexOf("\u2713") === 0) return;
  st.textContent = "the editor closed without importing: its status line said why";
}

// ---- My orb-studio.net (H2 §7.2, hub step 3) ---------------------------------------------
//
// The human half of the site link. The hub owns the PKCE client, the token and every
// request that leaves the machine (steps 1 and 2); this page only reads /api/site/link-status
// to learn which of four states the link is in, draws the matching block, drives a Connect
// press and a Disconnect press through the hub's own doors, and — once linked — lists the
// account's designs with an Import that rides step 2's designId door. It never speaks to the
// site itself. Every name drawn here is foreign bytes off the site, so it goes in through
// textContent and createElement, exactly like the shelf rows beside it.

// The one poll is cheap and dumb on purpose: link-status reads one small file, and a
// websocket for one boolean is how projects die. Both the interval and the deadline live
// here, and every way the wait can end goes through stopSiteLinkPoll — a hub left polling
// forever after the view moved on is a leak no UI test can see.
const SITE_LINK_POLL_MS = 2000;
const SITE_LINK_POLL_MAX_MS = 10 * 60 * 1000;
let siteLinkPollTimer = null;
let siteLinkPollStart = 0;
// The URL a Connect press got back, kept so a redraw while the attempt is open can still
// offer it as the fallback link the lead review asks for. It is cleared the moment the
// attempt is no longer the state on screen.
let siteConnectUrl = "";

// stopSiteLinkPoll is the poll's only exit. A linked flip, the view leaving Manage, and the
// deadline all call it; calling it while nothing polls is a no-op.
function stopSiteLinkPoll() {
  if (siteLinkPollTimer) { clearInterval(siteLinkPollTimer); siteLinkPollTimer = null; }
  siteLinkPollStart = 0;
}

// startSiteLinkPoll begins the wait, timing the ten-minute deadline from this first call.
// A second call while one is running is ignored, so the draw and the press can both ask.
function startSiteLinkPoll() {
  if (siteLinkPollTimer) return;
  siteLinkPollStart = Date.now();
  siteLinkPollTimer = setInterval(siteLinkPollTick, SITE_LINK_POLL_MS);
}

// siteLinkOnScreen is the connect block being somewhere a person can actually see it: on
// the manage view, with the site row open and the connect block itself not hidden. The tick
// asks this and stops the instant it goes false, so a wait never outlives the view it was
// started on — which is the exit a UI test cannot observe and a reviewer will not forgive.
function siteLinkOnScreen() {
  const row = $("#mn-site-row"), blk = $("#mn-site-connect-block"), manage = $("#manage");
  return !!(row && blk && manage && !row.hidden && !blk.hidden && !manage.hidden);
}

async function siteLinkPollTick() {
  if (!siteLinkOnScreen()) { stopSiteLinkPoll(); return; }
  if (siteLinkPollStart && Date.now() - siteLinkPollStart >= SITE_LINK_POLL_MAX_MS) { stopSiteLinkPoll(); return; }
  await loadSiteLink();   // redraws; a linked draw stops the poll itself
}

// loadSiteLink asks the hub which state the link is in and draws it. A linked hub then
// reads the design list too; any other state puts the list away, and an open attempt starts
// the wait. A read that fails falls back to the connect block — the safest thing to offer a
// person when the truth about their link did not come back.
async function loadSiteLink() {
  let data = { state: "none" };
  try {
    const r = await hubFetch("/api/site/link-status");
    const j = await r.json().catch(() => ({}));
    if (!r.ok || !j || j.ok !== true) throw new Error((j && j.error) || ("HTTP " + r.status));
    data = j.data || { state: "none" };
  } catch (e) {
    // The library said the site door is open but this read did not come back; keep the
    // connect block up rather than freeze the section on a half-truth.
  }
  drawSiteLink(data);
  if (data.state === "linked") { stopSiteLinkPoll(); await loadSiteDesigns(); }
}

// siteAppsCache holds the store the hub read through GET /api/site/apps: the answer the
// hub's last successful read produced, so the Apps face can open without the page dialing
// the site (the hub already caches it for five minutes). It is face-level memory only: a
// reload, like a hub restart, forgets it and asks again. The zero value — null — is "never
// read", which is what makes the first open a real read rather than an empty state.
let siteAppsCache = null;

// siteAppsDoorShut records that this build has no /api/site/apps at all (a hub started
// without -site). Step 1 draws no Apps face of its own, so the shut door is remembered in a
// flag for step 3 to read rather than hidden on a section that is not in the page yet.
let siteAppsDoorShut = false;

// siteApps returns the catalogue, from the cache unless force is set, in which case it
// asks the hub to re-read the site (?refresh=1). It follows the same door rule as
// loadUpdates: a shut door (404, this build has no /api/site/apps) is not an error to
// report for a face the hub never offered — it sets siteAppsDoorShut and returns null. A
// refusal the hub did answer with (ok:false) throws so the caller can surface why, and
// clears the cache so the next open asks again. The caller is step 3's Apps face.
async function siteApps(force) {
  if (siteAppsCache && !force) return siteAppsCache;
  try {
    const r = await hubFetch("/api/site/apps" + (force ? "?refresh=1" : ""));
    if (r.status === 404) { siteAppsDoorShut = true; return null; }
    const j = await r.json().catch(() => ({}));
    if (!r.ok || !j || j.ok !== true) throw new Error((j && j.error) || ("HTTP " + r.status));
    siteAppsCache = j.data || { apps: [], stale: false };
    return siteAppsCache;
  } catch (e) {
    siteAppsCache = null;
    throw e;
  }
}

// siteAppAdd is the one press every Get-apps verb takes: POST /api/site/apps/add with
// {slug, version}, and the hub's sentence verbatim — the door owns the six checks of
// A1 §7.2 (newest live only, sha agreed, sidecar guard), and the face owns no check of
// its own. It answers {ok, error} or {ok, data} rather than throwing, because it is
// called from three presses on two faces and each stops with the same sentence on its
// own line. A success clears the catalogue cache: the shelf moved, so the store's rows
// the face prints have moved with it.
// A library copy that did not come from this store (a hand import, a bundled app) is not
// replaced silently: the hub answers held, this asks the owner in the hub's own dialog, and a
// yes is the same press again with replace (owner, 2026-11-11).
async function siteAppAdd(slug, version, replace) {
  try {
    const r = await hubFetch("/api/site/apps/add", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(replace ? { slug: slug, version: version, replace: true } : { slug: slug, version: version }),
    });
    const j = await r.json().catch(() => ({}));
    if (!replace && j && j.held === true) {
      const yes = await askConfirm({
        title: "Replace " + slug + "?",
        body: "Orb Manager's library already holds " + slug + " from somewhere else (imported by hand or bundled), not from orb-studio.net. Replace it with " + version + " from orb-studio.net?",
        yes: "Replace",
      });
      if (!yes) return { ok: false, error: "kept the library's own " + slug + "; nothing was replaced" };
      return siteAppAdd(slug, version, true);
    }
    if (!r.ok || j.ok !== true) return { ok: false, error: (j && j.error) || ("HTTP " + r.status) };
    siteAppsCache = null;
    return { ok: true, data: j.data || {} };
  } catch (e) {
    return { ok: false, error: "the hub did not answer: " + (e && e.message || e) };
  }
}

// drawSiteLink shows exactly one of the two blocks for the state it was handed — the connect
// block for none / pending / disconnected, the designs block for linked — and words the
// unlinked button and line with the four sentences the lead review bound. Nothing about the
// state is invented here that the hub's answer did not say.
function drawSiteLink(data) {
  const connect = $("#mn-site-connect"), conn = $("#mn-site-conn");
  const connectBlock = $("#mn-site-connect-block"), designsBlock = $("#mn-site-designs-block");
  const linked = $("#mn-site-linked");
  const state = (data && data.state) || "none";
  const isLinked = state === "linked";
  // H4: the scopes are part of the linked answer, and the upload door's life follows them.
  // Every draw recomputes this — the poll's included — so a relink that came back read-only
  // cannot leave a live Upload button standing, and a link that never names the write scope
  // never gets one. The site's own answer decides, not what this hub asked for.
  siteWritable = isLinked && Array.isArray(data.scopes) && data.scopes.indexOf("designs:write") >= 0;
  siteLinkHandle = (isLinked && data.handle) ? String(data.handle) : "";
  siteLinkSite = (isLinked && data.site) ? String(data.site) : "";
  if (connectBlock) connectBlock.hidden = isLinked;
  if (designsBlock) designsBlock.hidden = !isLinked;
  siteUploadLinkLine(isLinked && !siteWritable);
  if (isLinked) {
    siteConnectUrl = "";
    const handle = data.handle ? String(data.handle) : "";
    if (linked) linked.textContent = handle ? ("\u2014 Connected as @" + handle) : "\u2014 Connected to orb-studio.net";
    return;
  }
  if (connect) connect.textContent = state === "disconnected" ? "Reconnect" : "Connect to orb-studio.net";
  if (state === "pending") {
    if (conn) {
      conn.textContent = "Waiting for orb-studio.net\u2026";
      if (siteConnectUrl) appendSiteFallback(conn, siteConnectUrl);
    }
    startSiteLinkPoll();
  } else if (state === "disconnected") {
    siteConnectUrl = "";
    if (conn) conn.textContent = "Disconnected from orb-studio.net";
    stopSiteLinkPoll();
  } else {
    siteConnectUrl = "";
    if (conn) conn.textContent = "";
    stopSiteLinkPoll();
  }
}

// appendSiteFallback puts the connect URL a press got back under the waiting line as a
// clickable link. The bytes are the hub's own, built from siteReleaseBase, and they go in as
// an anchor's href property and text — never as markup.
function appendSiteFallback(conn, url) {
  const a = document.createElement("a");
  a.className = "site-fallback";
  a.href = url;
  a.textContent = url;
  a.target = "_blank";
  a.rel = "noopener noreferrer";
  conn.appendChild(document.createTextNode(" "));
  conn.appendChild(a);
}

// The two presses the section answers to. Connect starts an attempt (the hub opens the
// browser; this shows the URL and waits) and is named so the toolbar's Reconnect for a
// read-only link presses the very same door rather than a copy of it (H4); Disconnect ends the
// link and redraws unlinked.
function siteLinkWire() {
  const connect = $("#mn-site-connect"), disc = $("#mn-site-disconnect");
  if (connect) connect.onclick = siteLinkReconnectPress;
  if (disc) disc.onclick = siteDisconnectPress;
}

// siteDesignsSeq keeps the list honest under two asks in flight: boot reads a linked hub's
// designs and opening the row reads them again, and if the first reply lands after the second
// has already drawn, that stale list must not append a second copy of the truth beneath the
// fresh one. Each call takes the next number; a reply that is no longer the newest draws nothing.
let siteDesignsSeq = 0;

// loadSiteDesigns reads the account's designs through the hub (GET /api/site/designs,
// which proxies the site's list with the stored bearer) and draws them. Nothing is cached:
// the list is the page's claim about what is on the account right now, so an Import that
// the site has since refused should not still be offered. An answer saying the link is gone
// — "disconnected from orb-studio.net", the token already cleared hub-side — flips the whole
// section to the connect block with that sentence, because there is no state to invent: the
// hub has already forgotten the credential.
async function loadSiteDesigns() {
  const ul = $("#mn-site-designs");
  if (!ul) return;
  ul.textContent = "";
  const seq = ++siteDesignsSeq;
  let data = null, refusal = "";
  try {
    const r = await hubFetch("/api/site/designs");
    const j = await r.json().catch(() => ({}));
    if (!r.ok || !j || j.ok === false) refusal = (j && j.error) || ("HTTP " + r.status);
    else data = j.data;
  } catch (e) {
    refusal = "the hub did not answer: " + orbWaitWords(e);
  }
  // A newer read is already drawing this same list; this reply is the past.
  if (seq !== siteDesignsSeq) return;
  if (refusal) {
    if (refusal === "disconnected from orb-studio.net") {
      drawSiteLink({ state: "disconnected" });
      const conn = $("#mn-site-conn");
      if (conn) conn.textContent = "disconnected from orb-studio.net";
      return;
    }
    const li = document.createElement("li");
    li.className = "hint";
    li.textContent = "\u2717 the designs could not be read: " + refusal;
    ul.appendChild(li);
    return;
  }
  const designs = (data && Array.isArray(data.designs)) ? data.designs : [];
  if (!designs.length) {
    const li = document.createElement("li");
    li.className = "hint";
    li.textContent = "Nothing saved on orb-studio.net yet.";
    ul.appendChild(li);
    return;
  }
  for (const d of designs) ul.appendChild(siteDesignRow(d));
}

// siteDesignRow builds one row of the My orb-studio.net list through the DOM, the way the shelf
// rows are built: the design's name is bytes off the site and only ever lands in textContent,
// never in markup. Each row names the app and version it is, carries a private/unlisted hint
// word so a person sees why it is not public, and offers an Import button.
function siteDesignRow(d) {
  const li = document.createElement("li");
  li.className = "trow";
  const info = document.createElement("div");
  info.className = "tinfo";
  const name = document.createElement("b");
  name.textContent = (d && d.name) ? String(d.name) : "(untitled)";
  const tags = document.createElement("div");
  tags.className = "ttags";
  const tag = (text, cls, tip) => {
    const el = document.createElement("span");
    el.className = "tag" + (cls ? " " + cls : "");
    el.textContent = text;
    if (tip) el.title = tip;
    tags.appendChild(el);
  };
  const app = (d && d.app) ? String(d.app) : "";
  const ver = (d && d.version != null) ? ("v" + d.version) : "";
  // The site's row is a design's app and version; either can be absent, and the two join
  // with a separator rather than a run-on, so a clock at seven and a timer with no version
  // never collide into "timerunknown". A design with neither word reads just "unknown".
  let label, note;
  if (app && ver) { label = app + " \u00b7 " + ver; note = "A " + app + " design at " + ver; }
  else if (app) { label = app + " \u00b7 no version"; note = "A " + app + " design"; }
  else if (ver) { label = "no app \u00b7 " + ver; note = "A design at " + ver; }
  else { label = "unknown"; note = "A design whose app is not named"; }
  tag(label, "mut", note);
  const vis = (d && d.visibility) ? String(d.visibility) : "";
  if (vis === "private" || vis === "unlisted") tag(vis, "mut", "Only you" + (vis === "unlisted" ? " (anyone with the link)" : "") + " can see this design on orb-studio.net");
  info.append(name, tags);
  li.appendChild(info);
  const actions = document.createElement("div");
  actions.className = "acts";
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "ghost";
  btn.textContent = "Import";
  btn.onclick = () => { siteDesignImport(btn, String((d && d.id) || "")); };
  actions.appendChild(btn);
  li.appendChild(actions);
  return li;
}

// siteDesignImport presses the designId door for one row. It is the same siteImportPending
// claim the paste door uses (one import owns the hub at a time), the same fetch against
// /api/site/import — this time carrying {designId} instead of {link} — and the same tail
// (finishSiteImport) that decides whether the app can be baked and opens the editor. The
// button disables itself on press so a second click cannot fetch a second ticket.
async function siteDesignImport(btn, designId) {
  if (siteImportPending) return;
  if (!designId) return;
  siteImportPending = true;
  btn.disabled = true;
  const st = $("#mn-site-state");
  if (st) st.textContent = "fetching the theme\u2026";
  let data = null, refusal = "";
  try {
    const r = await hubFetch("/api/site/import", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ designId: designId }),
    });
    const j = await r.json().catch(() => ({}));
    if (!r.ok || j.ok === false) refusal = j.error || ("HTTP " + r.status);
    else data = j.data;
  } catch (e) {
    refusal = "the hub did not answer: " + orbWaitWords(e);
  }
  if (refusal) {
    if (st) st.textContent = "\u2717 " + refusal;
    siteImportPending = false;
    btn.disabled = false;
    return;
  }
  await finishSiteImport(data);
  // finishSiteImport frees the door itself on any refusal; if it opened the editor the
  // import is in flight and the row is replaced on the next redraw, so only a spent door
  // puts this button back up.
  if (!siteImportPending) btn.disabled = false;
}

// siteConnectPress asks the hub to start a connect. The hub opens the browser and hands back
// the same URL; this shows it as the fallback link the lead review asks for (a browser that
// stayed shut is not this press's failure) and starts the wait. The hub's own printed link,
// if any, is what the person is told to open.
async function siteConnectPress() {
  const st = $("#mn-site-conn");
  let url = "", refusal = "";
  try {
    const r = await hubFetch("/api/site/connect", { method: "POST" });
    const j = await r.json().catch(() => ({}));
    if (!r.ok || !j || j.ok === false) refusal = (j && j.error) || ("HTTP " + r.status);
    else url = (j.data && j.data.url) ? String(j.data.url) : "";
  } catch (e) {
    refusal = "the hub did not answer: " + orbWaitWords(e);
  }
  if (refusal) {
    if (st) st.textContent = "\u2717 " + refusal;
    return;
  }
  siteConnectUrl = url;
  if (st) {
    st.textContent = "open the link the hub printed if your browser stayed shut";
    appendSiteFallback(st, url);
  }
  startSiteLinkPoll();
}

// siteDisconnectPress ends the link through the hub's disconnect door and redraws the
// section unlinked. The hub tells the site first (best effort) and then forgets the token,
// so after this press the page must not keep a linked view standing for one more second.
async function siteDisconnectPress() {
  const disc = $("#mn-site-disconnect"), st = $("#mn-site-state");
  if (disc) disc.disabled = true;
  let refusal = "";
  try {
    const r = await hubFetch("/api/site/disconnect", { method: "POST" });
    const j = await r.json().catch(() => ({}));
    if (!r.ok || !j || j.ok === false) refusal = (j && j.error) || ("HTTP " + r.status);
  } catch (e) {
    refusal = "the hub did not answer: " + orbWaitWords(e);
  }
  if (disc) disc.disabled = false;
  if (refusal) {
    if (st) st.textContent = "\u2717 could not disconnect: " + refusal;
    return;
  }
  stopSiteLinkPoll();
  if (st) st.textContent = "disconnected from orb-studio.net";
  loadSiteLink();
}

// ---- Upload to orb-studio.net (H4 §6, hub step 3) ---------------------------------------
//
// The dialog the H2 UI left disabled: one design off this hub's shelf, one visibility, one
// press, one answer. It reads its picker from the hub (GET /api/site/local-designs) and
// dials through the hub (POST /api/site/upload) — this page still never speaks to the site,
// and nothing here dials before a human presses Upload. A name clash is three answers rather
// than the page's yes/no ask, and Replace asks a second time about what it costs, because it
// is the one answer that changes something already on the site.
//
// siteWritable is written only by drawSiteLink, so the scopes the site answered — not the
// scopes this hub asked for — decide whether the button is live. siteLinkHandle and
// siteLinkSite carry the same answer's two other upload facts: whether the account can hold
// a shared design at all, and where its /me page lives.
let siteWritable = false;
let siteLinkHandle = "";
let siteLinkSite = "";
let upDesigns = [];
let nameTaken = null;

// siteUploadLinkLine is the toolbar's one sentence about the upload door, and the only place
// upload is mentioned to a hub that cannot upload: a read-only link says the ruling's line and
// offers the Reconnect that fixes it. Every other state leaves #mn-lib-state as it found it —
// a library read that failed keeps its own sentence, and a writable link leaves the line empty
// rather than decorating it.
function siteUploadLinkLine(readOnly) {
  const btn = $("#mn-lib-upload"), again = $("#mn-lib-reconnect"), st = $("#mn-lib-state");
  if (btn) btn.disabled = !siteWritable;
  if (again) again.hidden = !readOnly;
  if (!st) return;
  if (readOnly) { st.textContent = "Reconnect to allow uploads"; return; }
  if (st.textContent === "Reconnect to allow uploads") st.textContent = "";
}

// siteLinkReconnectPress is what both Reconnect doors press: the connect block's own Connect
// and the toolbar's, for a link that reads designs only. One named handler, so the two can
// never grow two connect flows. The row opens first because the waiting line lives inside it:
// a press that showed nothing would read as a button that did not work.
function siteLinkReconnectPress() {
  const row = $("#mn-site-row");
  if (row) row.hidden = false;
  siteConnectPress();
}

// siteUploadOpen reads the picker fresh on every open rather than caching it: a design saved
// from an editor a minute ago should be uploadable without restarting the hub, and the read is
// small. A second open while one stands is a no-op, as askConfirm's rule is, so the page never
// holds two dialogs of the same kind.
async function siteUploadOpen() {
  const mask = $("#up-mask"), app = $("#up-app"), name = $("#up-name"), go = $("#up-go");
  if (!mask || !app || !name) return;
  if (!mask.hidden) return;
  mask.hidden = false;
  siteUploadClashAway();
  const nn = $("#up-newname");
  if (nn) { nn.hidden = true; nn.value = ""; }
  const st = $("#up-state");
  if (st) st.textContent = "";
  if (go) go.disabled = false;
  siteUploadVisSet("private");
  let rows = [];
  try {
    const r = await hubFetch("/api/site/local-designs");
    const j = await r.json().catch(() => ({}));
    if (!r.ok || !j || j.ok !== true) throw new Error((j && j.error) || ("HTTP " + r.status));
    rows = Array.isArray((j.data || {}).designs) ? j.data.designs : [];
  } catch (e) {
    // The dialog stands open with empty selects and the hub's own reason in its line: the
    // human closes it or retries, and the shelf beside it is untouched either way.
    upDesigns = [];
    siteUploadFillApps();
    siteUploadFillNames();
    if (st) st.textContent = "the library could not be read: " + e.message;
    if (go) go.disabled = true;
    return;
  }
  upDesigns = rows;
  siteUploadFillApps();
  siteUploadFillNames();
  if (!upDesigns.length) {
    if (st) st.textContent = "This hub has no designs to upload.";
    if (go) go.disabled = true;
  }
}

function siteUploadClose() {
  const mask = $("#up-mask");
  if (mask) mask.hidden = true;
}

// siteUploadFillApps draws the app select: one option per app the picker named, in the
// picker's own newest-first order, labelled with the app's title the way the shelf labels it.
function siteUploadFillApps() {
  const app = $("#up-app");
  if (!app) return;
  app.textContent = "";
  const seen = [];
  for (const d of upDesigns) {
    const a = String((d && d.app) || "");
    if (a && seen.indexOf(a) < 0) seen.push(a);
  }
  for (const a of seen) {
    const o = document.createElement("option");
    o.value = a;
    o.textContent = libAppTitle(a);
    app.appendChild(o);
  }
}

// siteUploadFillNames filters the name select to the app chosen above it, so the pair can only
// ever name one entry of one app — the pair the hub's door takes as {app, name}. The row's own
// size rides as the option's tooltip: the human sees how big the bytes are before sending them.
function siteUploadFillNames() {
  const app = $("#up-app"), name = $("#up-name");
  if (!app || !name) return;
  name.textContent = "";
  for (const d of upDesigns) {
    if (String((d && d.app) || "") !== String(app.value)) continue;
    const o = document.createElement("option");
    o.value = String((d && d.name) || "");
    o.textContent = o.value;
    if (d && d.bytes) o.title = Math.ceil(Number(d.bytes) / 1024) + " KB";
    name.appendChild(o);
  }
}

// siteUploadVis reads the three radios; siteUploadVisSet answers one of them, which is how an
// open returns the dialog to its default rather than leaving last time's Public standing.
function siteUploadVis() {
  const on = document.querySelector("input[name=\"up-vis\"]:checked");
  return on && on.value ? String(on.value) : "private";
}

function siteUploadVisSet(v) {
  for (const r of document.querySelectorAll("input[name=\"up-vis\"]")) r.checked = String(r.value) === String(v);
}

// siteUploadVisCheck is the visibility change's whole answer, and the guard the send path runs
// through first: the page learned from link-status whether this account has a handle at all, so
// an unlisted or public upload that §5 refuses before writing a byte is answered here rather
// than after a round trip. It returns true when the upload must not be dialed. The site's own
// no_handle refusal is still drawn when it arrives — another browser can take or set a handle
// between the two reads — so this shortcut is not the rule, and the anchor it draws is the same
// answer's site plus /me, the one page where a handle is set.
function siteUploadVisCheck() {
  const v = siteUploadVis();
  if (v !== "unlisted" && v !== "public") return false;
  if (siteLinkHandle) return false;
  const st = $("#up-state");
  if (st) {
    st.textContent = "Unlisted and public designs need a handle: set one on ";
    if (siteLinkSite) {
      const a = document.createElement("a");
      a.className = "site-fallback";
      a.href = siteLinkSite + "/me";
      a.textContent = siteLinkSite;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      st.appendChild(a);
    }
  }
  return true;
}

// siteUploadEntryName is the library entry this upload reads: the picker's own choice, always,
// however the name was typed over it. It is the one name the hub looks a file up with, so it
// never takes the typed field — that field names the site's copy, not this hub's.
function siteUploadEntryName() {
  const sel = $("#up-name");
  return sel ? String(sel.value) : "";
}

// siteUploadSiteName is the name the site is asked for: the clash answer's stored spelling when
// a Replace confirmed one, the typed field when it is standing, and null when the human chose
// neither and the entry's own name stands. The null is as load-bearing as the string — it is
// what keeps a plain upload's body at the two fields §6 names, so the design lands under the
// name the library already calls it. The field is read here rather than remembered, so editing
// it twice before pressing sends what the human can see.
function siteUploadSiteName(replaceName) {
  if (replaceName) return String(replaceName);
  const nn = $("#up-newname");
  if (nn && !nn.hidden) return String(nn.value);
  return null;
}

// siteUploadGo is the plain press: the picker's pair, no Replace, no stored name.
function siteUploadGo() { siteUploadSend("", ""); }

// siteUploadSend dials the hub's upload door once. One attempt, never a retry: a retry would
// turn one confirmed Replace into two versions. The body carries the picker's entry as `name`
// whatever the human typed, and the typed or confirmed name as `siteName` only when one was
// chosen — so "Upload as a new design" reads the entry the picker holds and posts it under the
// new name, instead of asking the hub for a file the typing never wrote. visibility is sent only
// when the answer is not the default, and replaceId only when a Replace confirmed it, so an
// ordinary private upload carries the two fields §6 calls for and nothing else. The button comes
// back on every ending, a stall included — a send that never answers must not leave a dead
// button over an open dialog.
async function siteUploadSend(replaceId, replaceName) {
  const go = $("#up-go"), st = $("#up-state"), app = $("#up-app");
  if (!app) return;
  if (siteUploadVisCheck()) return;
  const entry = siteUploadEntryName();
  const siteName = siteUploadSiteName(replaceName);
  const name = siteName === null ? entry : siteName;
  const body = { app: String(app.value), name: entry };
  if (siteName !== null) body.siteName = siteName;
  const vis = siteUploadVis();
  if (vis !== "private") body.visibility = vis;
  if (replaceId) body.replaceId = String(replaceId);
  siteUploadClashAway();
  if (go) go.disabled = true;
  if (st) st.textContent = "Uploading " + name + "\u2026";
  let j = null;
  try {
    const r = await hubFetch("/api/site/upload", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    j = await r.json().catch(() => ({}));
  } catch (e) {
    // The door shut between the draw and the press, or the hub went away: either way this is
    // the hub not answering, said in the words every other door on this page uses.
    j = { ok: false, error: "the hub did not answer: " + orbWaitWords(e) };
  }
  if (go) go.disabled = false;
  siteUploadAnswer(j || {});
}

// siteUploadAnswer is the one fork over the hub's envelope. ok draws what the site answered;
// name_taken hands the clash to the three answers; every other error is the hub's sentence
// verbatim — including the "Reconnect to allow uploads" a scope refusal and the "not connected
// to orb-studio.net" a door that closed — and the dialog stays open on all of them, because none of
// them is a reason to take away what the human was looking at.
function siteUploadAnswer(j) {
  if (j && j.ok === true) { siteUploadSuccess(j.data || {}); return; }
  if (j && j.error === "name_taken") { siteUploadClash(j); return; }
  siteUploadSay(String((j && (j.error || j.message)) || "orb-studio.net did not answer"));
}

function siteUploadSay(line) {
  const st = $("#up-state");
  if (st) st.textContent = line;
}

// siteUploadSuccess reports the site's answer, not the form's: the visibility word is the one
// the site sent (a Replace's 201 says public whatever the radio said, and the line must not
// contradict the site), and the link names the design as the site now answers to it rather than
// as this hub's folder calls it. A shareRefused is not a refusal — the design is on the site and
// only its share failed — so the same line says both facts with the site's sentence on the end.
// Foreign bytes reach textContent and an href property and never become markup: a site naming a
// design "<img src=x onerror=alert(1)>" gets that string as a label and nothing else.
function siteUploadSuccess(data) {
  const st = $("#up-state");
  const refused = data ? data.shareRefused : null;
  const vis = refused ? "private" : String((data && data.visibility) || "private");
  const line = refused
    ? "Uploaded to orb-studio.net as private: " + String(refused.message || "")
    : "Uploaded to orb-studio.net as " + vis;
  if (st) st.textContent = line;
  const url = (data && data.url) ? String(data.url) : "";
  if (!st || !url) return;
  const a = document.createElement("a");
  a.className = "site-fallback";
  a.href = url;
  a.textContent = "Open " + String((data && data.name) || "") + " on orb-studio.net";
  a.target = "_blank";
  a.rel = "noopener noreferrer";
  st.appendChild(document.createTextNode(" "));
  st.appendChild(a);
}

// siteUploadClash keeps the clash answer and offers the three: Replace, Upload as a new design,
// Cancel. A clash with no existing object — the race §3.2 names, the answer the site gives
// inside its own lock — names no design to Replace against, so it is the sentence alone, in the
// site's words, and the dialog stands open with nothing added to it.
function siteUploadClash(j) {
  const existing = j ? j.nameTaken : null;
  if (!existing || !existing.id) {
    siteUploadSay(String((j && j.message) || "orb-studio.net did not answer"));
    return;
  }
  nameTaken = existing;
  const line = $("#up-clash-line");
  if (line) line.textContent = "orb-studio.net already has a design called \u201c" + String(existing.name) + "\u201d.";
  siteUploadAskAway();
  const st = $("#up-state");
  if (st) st.textContent = "";
  const row = $("#up-clash");
  if (row) row.hidden = false;
}

// siteUploadReplaceAsk is Replace's first press, and it sends nothing: a Replace is the one
// clash answer that changes something already on the site, so the human reads what it does — a
// new version, the visibility kept, the version now on the site restorable — before the bytes
// move. Both names are the clash answer's own: the stored spelling, because §4's
// replace_mismatch compares the query's name with the stored one and a case-only difference
// here would refuse the confirmation the human just gave.
function siteUploadReplaceAsk() {
  const existing = nameTaken;
  if (!existing || !existing.id) return;
  const line = $("#up-replace-line");
  if (line) {
    line.textContent = "Replace adds a new version of \u201c" + String(existing.name) + "\u201d on orb-studio.net. "
      + "It stays " + String(existing.visibility) + " and keeps its link, and the current version can be restored on the site.";
  }
  const ask = $("#up-replace-ask");
  if (ask) ask.hidden = false;
}

// siteUploadReplaceYes is the second press, and the only door through which a Replace is ever
// dialed: the clash answer's id as the replace id, and the clash answer's stored name as the
// name, never this hub's spelling of it.
function siteUploadReplaceYes() {
  const existing = nameTaken;
  if (!existing || !existing.id) return;
  siteUploadSend(existing.id, existing.name);
}

// siteUploadReplaceNo takes the ask back and leaves the question standing: the clash is still
// unanswered, the design is still only on this hub, and the other two answers are still there.
function siteUploadReplaceNo() { siteUploadAskAway(); }

// siteUploadNewDesign is the second answer: the same design going out under a name the human
// types, prefilled with what they first chose so the edit starts from where they were. The
// clash row goes with the choice, and the field takes focus, being the thing to act on now.
function siteUploadNewDesign() {
  const nn = $("#up-newname"), sel = $("#up-name");
  if (!nn) return;
  if (nn.hidden) nn.value = sel ? String(sel.value) : "";
  nn.hidden = false;
  nameTaken = null;
  siteUploadClashAway();
  const st = $("#up-state");
  if (st) st.textContent = "";
  nn.focus();
}

// siteUploadCancel hides the clash and leaves the dialog open: the hub's design is untouched,
// the site's design is untouched, and the human is still where they were.
function siteUploadCancel() {
  nameTaken = null;
  siteUploadClashAway();
}

// siteUploadClashAway and siteUploadAskAway are the two put-aways, one named each, so no door
// can hide half of the confirm and leave a Replace button over no question.
function siteUploadClashAway() {
  const row = $("#up-clash");
  if (row) row.hidden = true;
  siteUploadAskAway();
}

function siteUploadAskAway() {
  const ask = $("#up-replace-ask");
  if (ask) ask.hidden = true;
}

// The dialog's wiring: one door each. The mask owns the scrim and Escape owns the dismiss, as
// the Add-by-IP dialog's wiring does, and pressing Upload is the only way anything in here
// leaves this machine — every handler above either draws or asks, and none of them fetches.
$("#mn-lib-upload").onclick = siteUploadOpen;
$("#up-close").onclick = siteUploadClose;
$("#up-app").onchange = siteUploadFillNames;
$("#up-go").onclick = siteUploadGo;
$("#up-replace").onclick = siteUploadReplaceAsk;
$("#up-replace-yes").onclick = siteUploadReplaceYes;
$("#up-replace-no").onclick = siteUploadReplaceNo;
$("#up-new").onclick = siteUploadNewDesign;
$("#up-cancel").onclick = siteUploadCancel;
$("#mn-lib-reconnect").onclick = siteLinkReconnectPress;
for (const r of document.querySelectorAll("input[name=\"up-vis\"]")) r.onchange = siteUploadVisCheck;
$("#up-mask").addEventListener("click", (e) => { if (e.target === $("#up-mask")) siteUploadClose(); });
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !$("#up-mask").hidden) siteUploadClose();
});

function watchSendState(ip, st, f) {
  stopSendWatch();
  const words = {
    uploading: (d) => "sending to the orb: " + Math.floor((d.sent || 0) * 100 / (d.total || 1)) +
      "% of " + (d.total || 0) + " B",
    queued: () => "on the orb \u2014 store armed, copy next",
    storing: () => "storing \u2014 its app puts it on the dial when the copy lands",
    duplicate: () => "the card holds a different \u201c" + (f && f.name) + "\u201d \u2014 press Upload again to replace",
    rejected: (d) => "the orb refused the upload" + (d.note ? ": " + d.note : "")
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
    return "the copy tore before its header \u2014 the base face boots until one re-store";
  if (d.store === "refused") return "the store refused: " + (d.store_note || "no reason from the orb");
  if (d.store === "lost") return "filed on the card; the store outcome stayed unreported \u2014 re-read the rows";
  return "stored \u2014 its app wears it";
}
$("#mn-fw-file").onchange = async (e) => {
  const f = e.target.files && e.target.files[0];
  const st = $("#mn-up-state");
  e.target.value = "";
  if (!f) return;
  const bad = pickedAs(f, [".orbtheme"], "a theme");
  if (bad) { st.textContent = bad; return; }
  if (!themeIP) { st.textContent = "load an orb first"; return; }
  pendingReplace = null;
  st.textContent = "asking the orb about \u201c" + f.name + "\u201d\u2026";
  try {
    const pre = await hubFetch("/api/theme/upload?ip=" + encodeURIComponent(themeIP) + "&precheck=1",
      { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: f });
    const pj = await pre.json().catch(() => ({}));
    if (pre.ok && pj.ok && pj.data && pj.data.duplicate) {
      pendingReplace = { f };
      st.textContent = "\u201c" + (pj.data.name || f.name) + "\u201d is already on the card as a different dial" +
        (pj.data.note ? " (" + pj.data.note + ")" : "") + " \u2014 press Import a theme again to replace it";
      return;
    }
  } catch (err) { /* a hub that cannot answer the question does not veto the send; the device still decides */ }
  st.textContent = "sending " + f.size + " B\u2026";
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
      const why = j.error || ("HTTP " + r.status);
      if (why.indexOf("already on the card") >= 0) {
        pendingReplace = { f, commit: j.commit || "" };
        st.textContent = "the orb refused: " + why + " \u2014 press Import a theme again to " +
          (j.commit ? "file the copy already on its card" : "replace it");
        return;
      }
      throw new Error(why);
    }
    const d = j.data || {};
    st.textContent = "stored \u201c" + (d.name || "?") + "\u201d (" + (d.id || "?") + ") \u2014 " + storeVerdictSentence(d, f);
    await loadThemes(themeIP);
  } catch (err) { stopSendWatch(); st.textContent = "upload failed: " + err.message; }
};

// uploadTheme pushes the file, with the firmware's ?overwrite=1 set only on the second
// press of the inline replace prompt above. It watches the same status witness the
// button's first press armed, and reports the hub's store verdict, not a hope.
async function uploadTheme(f, overwrite, st) {
  st.textContent = "replacing " + f.size + " B\u2026";
  watchSendState(themeIP, st, f);
  try {
    const r = await hubFetch("/api/theme/upload?ip=" + encodeURIComponent(themeIP) + (overwrite ? "&overwrite=1" : ""),
      { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: f });
    const j = await r.json().catch(() => ({}));
    stopSendWatch();
    if (!r.ok || j.ok === false) throw new Error(j.error || ("HTTP " + r.status));
    const d = j.data || {};
    st.textContent = "replaced \u201c" + (d.name || "?") + "\u201d (" + (d.id || "?") + ") \u2014 " + storeVerdictSentence(d, f);
    await loadThemes(themeIP);
  } catch (err) { stopSendWatch(); st.textContent = "upload failed: " + err.message; }
}

// commitTheme spends a duplicate refusal's one-shot token: POST /api/theme/commit
// with an empty crossing, which files the copy the orb already verified and staged,
// and queues the same store an overwrite upload would. The status line says which
// road is being taken and, when the token turns out stale (410: a reboot, a card
// swap, another upload since), the file ships the long way instead — the operator
// confirmed the replacement, and a dead token must not quietly cancel it.
async function commitTheme(f, tok, st) {
  st.textContent = "filing the copy already on the orb\u2026";
  try {
    const r = await hubFetch("/api/theme/commit", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ip: themeIP, commit: tok })
    });
    const j = await r.json().catch(() => ({}));
    if (!r.ok || j.ok === false) throw new Error(j.error || ("HTTP " + r.status));
    const d = j.data || {};
    st.textContent = "replaced \u201c" + f.name + "\u201d (" + (d.id || "?") + ") from the copy on the card \u2014 " +
      (d.reboot === "automatic" ? "the orb is rebooting onto it" : "chosen: the app wears it the next time it opens");
    await loadThemes(themeIP);
  } catch (err) {
    st.textContent = "commit refused (" + err.message + ") \u2014 sending the file again\u2026";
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
      // A stamp that moved is a board that rebooted into other firmware (an update this
      // page started, or one from anywhere else). Every face drawn against the old stamp
      // is stale, the Apps face's "needs firmware" chips first among them: re-read the
      // board as a return, which re-arms the faces, and let loadOrb restart this poll.
      if (st.fw && current.ip === ip && st.fw !== current.fw) { loadOrb(true); pullFound(); return; }
      row.textContent = "This orb runs " + (fwRelease(st.fw) || "an unknown version");
      pollDelay = 15000;
    } catch (e) {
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
  if (!port || port.startsWith("(")) { state.textContent = "no port selected"; return; }
  log.textContent = "";
  state.textContent = "listening on " + port + "\u2026";
  $("#mn-con-go").disabled = true;
  $("#mn-con-stop").hidden = false;
  consoleLive = true;
  await streamPost("/api/console", { port }, (ev) => {
    if (!consoleLive) return;
    if (ev.line) log.textContent += ev.line + "\n";
    else if (ev.log) log.textContent += ev.log + "\n";
    else if (ev.done) state.textContent = ev.done;
    else if (ev.error) state.textContent = ev.error;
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
    if (!list.length) { sel.innerHTML = "<option>(no serial ports found)</option>"; return; }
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
$("#ad-mask").addEventListener("click", (e) => { if (e.target === $("#ad-mask")) closeDialog(); });
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !$("#ad-mask").hidden) closeDialog();
});
$("#ad-check").onclick = async () => {
  const ip = $("#ad-ip").value.trim(), err = $("#ad-err"), go = $("#ad-check");
  if (!ip) { err.textContent = "type the address the orb is answering at"; err.hidden = false; return; }
  go.disabled = true;
  err.hidden = true;
  err.textContent = "";
  try {
    const r = await hubFetch("/api/orb/add", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ip }),
    });
    const j = await r.json().catch(() => ({}));
    if (!r.ok || j.ok === false) throw new Error(j.error || ("HTTP " + r.status));
    const d = j.data || {};
    closeDialog();
    $("#mn-find-note").textContent = "added " + (d.name || d.mac || "") + " at " + ip + " — the hub dials it as an orb.";
    await pullFound();
    openOrbByIP(ip, d.mac, null);
  } catch (e) {
    // The refusal stays in the dialog, which is where the typing happened: the
    // operator either corrects the address or cancels. Nothing else moved.
    err.textContent = (e.message || String(e)) + " — nothing was added. Try another address, or Cancel.";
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
// The degrade path below is the hub's last native dialog and the rule that keeps it so
// lives in jscheck_test.go. A page served without its modal markup asks plainly rather
// than refusing in silence, because the other fail-closed answer is a destructive
// button that does nothing at all and says nothing about why.
let askOpen = null;

function askConfirm(spec) {
  if (askOpen) return Promise.resolve(false);
  const mask = $("#cf-mask"), ok = $("#cf-ok"), no = $("#cf-no");
  if (!mask || !ok || !no) return Promise.resolve(window.confirm(spec.body));
  return new Promise((done) => {
    const back = document.activeElement;
    $("#cf-title").textContent = spec.title || "Are you sure?";
    $("#cf-body").textContent = spec.body;
    const detail = $("#cf-detail");
    detail.textContent = spec.detail || "";
    detail.hidden = !spec.detail;
    ok.textContent = spec.yes || "Confirm";
    ok.className = spec.safe ? "primary" : "danger";
    no.textContent = spec.no || "Cancel";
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
    function onScrim(ev) { if (ev.target === mask) settle(false); }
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
loadLibThemes();
siteLinkWire();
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
  if (b) b.onclick = closeThemeEditor;
}
