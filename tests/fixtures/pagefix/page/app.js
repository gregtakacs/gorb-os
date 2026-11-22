/* pagefix: the fixture page's self-test (gal5-design §5). Four checks, in this order, each
   one line in #out — `ok: <what>` or `FAIL: <what> (<detail>)`:

   1. the app's own route answers, through orbPage.fetch, with the token the orb issued;
   2. the same route takes a JSON body, which costs a preflight the orb must grant;
   3. an OS route stays shut: this page has no claim on /api/v1/status;
   4. another app's route stays shut, even wearing a hand-made token.

   Plain script, no framework, no storage: a sandboxed page has no localStorage to reach
   for, and what it says must not depend on anything but the orb it came from. */
(function () {
  "use strict";

  var out = document.getElementById("out");

  function say(ok, what, detail) {
    var li = document.createElement("li");
    li.className = ok ? "ok" : "bad";
    li.textContent = ok ? "ok: " + what : "FAIL: " + what + " (" + detail + ")";
    out.appendChild(li);
  }

  /* The echo, both ways: the body's shape is the fixture's, the answer's is the firmware's
     (main/page/orb_page.c's debug fixture). */
  function ownGet() {
    return orbPage.fetch("echo").then(function (res) {
      if (res.status !== 200) return say(false, "own route GET", "HTTP " + res.status);
      return res.json().then(function (d) {
        say(d.ok === true && d.method === "GET", "own route GET",
            d.ok === true ? "method " + d.method : JSON.stringify(d));
      }, function () {
        say(false, "own route GET", "no JSON");
      });
    }, function (e) {
      say(false, "own route GET", String(e && e.name || e));
    });
  }

  function ownPost() {
    var body = '{"a":1}';
    return orbPage.fetch("echo", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: body
    }).then(function (res) {
      if (res.status !== 200) return say(false, "own route POST", "HTTP " + res.status);
      return res.json().then(function (d) {
        say(d.ok === true && d.bytes === 7, "own route POST",
            d.ok === true ? "bytes " + d.bytes : JSON.stringify(d));
      }, function () {
        say(false, "own route POST", "no JSON");
      });
    }, function (e) {
      say(false, "own route POST", String(e && e.name || e));
    });
  }

  /* A refused call is the pass: the promise rejecting (what an opaque origin gets when the
     preflight is refused) and a refused status both mean the door held. */
  function shut(what, url, init) {
    return fetch(url, init).then(function (res) {
      say(!res.ok, what, "HTTP " + res.status + " answered a page that owns nothing");
    }, function (e) {
      say(true, what);
    });
  }

  ownGet().then(ownPost)
    .then(function () { return shut("OS route refused", "/api/v1/status"); })
    .then(function () {
      /* a hand-made token is still not this page's: the orb issued one, and one of those
         does not belong to `clock`, whose route this asks for */
      return shut("other app's route refused", "/api/v1/apps/clock/echo",
                  { headers: { "X-Orb-Page": "0".repeat(32) } });
    });
})();
