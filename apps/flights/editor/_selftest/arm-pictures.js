/* arm-pictures.js — the picture arms the flights bake check turns (f1-arms-design §8), drawn
 * here on a canvas so the suite carries no binary art: the design doc's 960 × 960 sweep (pivot
 * at its centre), a gear hand with its pivot low and off its middle (the shape most Orb Studio
 * arms have), and a hand on a plain white ground saved as a JPEG (the cut). Each answers
 * {url, pivot, w, h}; the pivot is in the picture's own px. Needs a document. */
(function (root) {
  'use strict';
  function cv(w, h) { var c = document.createElement('canvas'); c.width = w; c.height = h; return c; }
  // a phosphor sweep: a 48° fan fading back from a bright leading edge to 11/24 of its side,
  // about its centre (960: the design doc's; larger: a picture past the 1024 px upload limit)
  function sweep960(n) {
    n = n || 960;
    var c = cv(n, n), x = c.getContext('2d'), k = n / 960, R = 440, up = -Math.PI / 2, fan = 48 * Math.PI / 180;
    x.scale(k, k);
    var g = x.createConicGradient(up - fan, 480, 480);
    g.addColorStop(0, 'rgba(61,255,142,0)');
    g.addColorStop(fan / (2 * Math.PI) * 0.6, 'rgba(61,255,142,0.18)');
    g.addColorStop(fan / (2 * Math.PI), 'rgba(61,255,142,0.62)');
    g.addColorStop(fan / (2 * Math.PI) + 0.0001, 'rgba(61,255,142,0)');
    x.fillStyle = g;
    x.beginPath(); x.moveTo(480, 480); x.arc(480, 480, R, up - fan, up); x.closePath(); x.fill();
    for (var r = 110; r < R; r += 110) {             // faint range marks the fan carries round
      x.strokeStyle = 'rgba(216,255,232,0.35)'; x.lineWidth = 3;
      x.beginPath(); x.arc(480, 480, r, up - fan, up); x.stroke();
    }
    x.strokeStyle = '#D8FFE8'; x.lineWidth = 7; x.lineCap = 'round';
    x.beginPath(); x.moveTo(480, 480); x.lineTo(480, 480 - R); x.stroke();
    x.fillStyle = '#D8FFE8'; x.beginPath(); x.arc(480, 480, 16, 0, 2 * Math.PI); x.fill();
    return { url: c.toDataURL('image/png'), pivot: [n / 2, n / 2], w: n, h: n };
  }
  // a brass gear hand: a blued blade to the tip, a toothed boss on the pivot, a counterweight
  function gearHand() {
    var c = cv(100, 300), x = c.getContext('2d'), px = 50, py = 236;
    var blade = x.createLinearGradient(42, 0, 58, 0);
    blade.addColorStop(0, '#1E2F55'); blade.addColorStop(0.5, '#5F82C4'); blade.addColorStop(1, '#1E2F55');
    x.fillStyle = blade;
    x.beginPath(); x.moveTo(px, 8); x.lineTo(px + 6, py - 20); x.lineTo(px - 6, py - 20); x.closePath(); x.fill();
    x.fillRect(px - 4, py, 8, 52);
    x.beginPath(); x.arc(px, py + 52, 9, 0, 2 * Math.PI); x.fill();
    var brass = x.createRadialGradient(px - 8, py - 8, 2, px, py, 34);
    brass.addColorStop(0, '#FFE7A6'); brass.addColorStop(0.55, '#C9A24E'); brass.addColorStop(1, '#6E4E1C');
    x.fillStyle = brass; x.beginPath();
    for (var i = 0; i < 28; i++) {
      var a = i * Math.PI / 14, r = i % 2 ? 26 : 31;
      x.lineTo(px + r * Math.cos(a - Math.PI / 28), py + r * Math.sin(a - Math.PI / 28));
      x.lineTo(px + r * Math.cos(a + Math.PI / 28), py + r * Math.sin(a + Math.PI / 28));
    }
    x.closePath(); x.fill();
    x.fillStyle = '#3A2A10'; x.beginPath(); x.arc(px, py, 11, 0, 2 * Math.PI); x.fill();
    x.fillStyle = '#E9DDBF'; x.beginPath(); x.arc(px, py, 5, 0, 2 * Math.PI); x.fill();
    return { url: c.toDataURL('image/png'), pivot: [px, py], w: 100, h: 300 };
  }
  // a dark hand on white, as a phone photo of a drawing arrives (the cut keys the white out)
  function jpegHand() {
    var c = cv(120, 320), x = c.getContext('2d');
    x.fillStyle = '#FFFFFF'; x.fillRect(0, 0, 120, 320);
    x.fillStyle = '#14202C';
    x.beginPath(); x.moveTo(60, 12); x.lineTo(68, 250); x.lineTo(52, 250); x.closePath(); x.fill();
    x.beginPath(); x.arc(60, 262, 16, 0, 2 * Math.PI); x.fill();
    x.fillStyle = '#C2187A'; x.beginPath(); x.arc(60, 262, 6, 0, 2 * Math.PI); x.fill();
    return { url: c.toDataURL('image/jpeg', 0.9), pivot: [60, 262], w: 120, h: 320 };
  }
  root.ArmPictures = { sweep960: sweep960, gearHand: gearHand, jpegHand: jpegHand };
})(typeof window !== 'undefined' ? window : globalThis);
