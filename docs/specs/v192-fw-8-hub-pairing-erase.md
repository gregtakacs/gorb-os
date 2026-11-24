# Hub pairing hygiene: one refusal sentence everywhere, ladders stop at refusals, erase guards hold

## Goal

BF26 guards and the B-wording flood for v1.9.2 (docs/specs/v192-fw-design.md §9; rulings 1, 10):
the hub surfaces the owner-change refusal as one honest sentence on every surface and stops its
retry ladders when it hears it; the firmware stops refused keep-alives holding its five httpd
sessions; and the erase shape (no bare-wipe door, embedded lonely image) gets the tests that
keep it true.

## Read first

- `docs/specs/v192-fw-design.md` §9 — surfaces, stop rule, `Connection: close` half, the two
  guard tests; §1.2 for the contract rows
- `tools/orb-manager/web/tabs.js` — `pairReadList`'s existing mapping (:2404-2410),
  `homeWake` (:234-242, `HOME_WAKE_MAX`), `pairNoticed`, the status-poll ladder
  (:1597 area: "mid-boot, not broken")
- `tools/orb-manager/web/words.en.js` — `hub.pair.orb-no-longer-knows-this-computer` (:197, the
  ruling-10 sentence, already there), `hub.page.pairing-needed` (:47), the loc mid-boot line
  (:443)
- `tools/orb-manager/lonely.go` + `tools/orb-manager/README.md:992` — the door's contract and
  its one-door claim; `tools/orb-manager/wipe.go` header and `main.go:1401` — the no-wipe rule
  in prose today
- `main/net/orb_auth.c` — `deny()` (:1002) and `refuse()` (the caller that writes the response,
  :847/:882); `main/net/orb_net.c` — `gate_refuse()` (:3516) as the header-setting pattern

## Files owned

- modify: `tools/orb-manager/web/tabs.js` — `pairRefusalText(say)` extracted from
  `pairReadList`'s regex pair and used by every refusal renderer (pair tab, fleet card state,
  location card, console error tail); `homeWake` and the status poll stop on a refusal answer
  and show the sentence instead of the mid-boot excuse
- modify: `tools/orb-manager/web/app.js` — the status-poll/mid-boot path's refusal check, if it
  owns the ladder's decision point (read before writing; the ladder may live wholly in tabs.js)
- modify: `tools/orb-manager/web/words.en.js` — only if a refusal frame the sentence does not
  fit needs its own key (expected: none; it already exists)
- modify: `main/net/orb_auth.c` — the 401 refusal responses gain `Connection: close` where the
  response is written (the auth module's response writer; follow `gate_refuse`'s header idiom),
  with a comment naming this spec
- modify: `tools/orb-manager/ui_test.go` (or the web-suite file that drives tabs.js — the
  `web/` tests live in the Go table tests; the step picks the one that already exercises
  `pairReadList`) — refusal-sentence and ladder-stop rows
- create: `tools/orb-manager/erase_guards_test.go` — the two guards: (1) route inventory has no
  erase door except `/api/lonely` (walk the mux, assert on `wipe`/`erase`/`blank` paths), (2)
  the embedded `lonely.bin` is non-empty, starts `0xE9`, and matches a pinned sha256 (design
  Q3's pick)
- modify: `main/net/orb_auth.c` companion tests — `tools/host_auth_test.py` /
  `tools/host_auth_gate_test.py` rows: an owner-change refusal's response carries the close
  header; a non-refusal answer does not
- modify: `tools/orb-manager/README.md` — the `/api/lonely` row gains one sentence: it is the
  hub's only erase door, v1.9.2, and a stale pin note for the test

## Contract

- `pairRefusalText(say)`: maps `/has a new owner since this was paired/` →
  `W("hub.pair.orb-no-longer-knows-this-computer")` (text already exactly ruling 10's), and
  `/pair with this orb first/` → the existing not-paired word; anything else passes through.
  Every refusal surface calls it; no surface composes its own excuse around these sentences.
- Ladder stop: on any refusal answer the loc/status ladders retire (clear their timers), show
  the sentence, and re-arm only on a user action (a card re-select, a page reload) — a 401 is
  final; a timeout is still the mid-boot case they were built for.
- The orb's 401-with-close covers the pairing/auth refusals in `orb_auth.c`'s response path;
  403/409/410 refusals keep today's keep-alive behavior (a `full` answer is retryable).
- The sha256 pin file-headers `lonely.bin`'s origin (built by `lonely/build.sh`, stage date
  recorded); rebuilding lonely means updating the pin in the same commit — the test's failure
  message says so.

## Behaviour and edge cases

- A hub that gets the refusal once shows the sentence; a hub that gets it again on a later
  user action shows it again (no memory, no cache — the word is derived from the answer each
  time).
- A 401 from the handover path (B12) is not a pairing refusal — the ladder must not stop for
  it; the regex distinguishes the sentences, keep it exact.
- `Connection: close` on a refusal must not break the hub's own refusal reader (the sentence
  still parses from a closing connection — a Go test row).
- Route-inventory test runs before any board is needed: pure mux walk, no serial, no network.

## Acceptance criteria

1. `make -C tools/orb-manager check` → green with `erase_guards_test.go`'s two guards and the
   tabs refusal/ladder rows.
2. `python3 tools/host_auth_test.py` (and `tools/host_auth_gate_test.py`) → green with the
   close-header rows.
3. `grep -n "pairing-needed\|mid-boot" tools/orb-manager/web/tabs.js` → no refusal path renders
   either word for an owner-change answer.
4. `make check-sandbox` → green apart from named skips (hard step, last of the chain).
5. Bench (as-built note): owner-changed orb refused → card says exactly ruling 10's sentence,
   no second dial within 30 s, no `5 of 5 sessions open` line during the window.

## Out of scope

- The /setup site page's Erase button (orb-os-net's half of ruling 1 — §1.2 gives it the door);
  the lonely app's own code (`tools/orb-manager/lonely/**` untouched except the pin note); the
  firmware's full-table warning's 10 s throttle (keep it).
- Do not modify `main/menu/**`, `main/display/**`, `main/sd/**`.

## Notes

- README.md is in the owned list on purpose: ruling 1 deserves prose where the doors are
  documented, not only a test.
- If you need a tool or library the image lacks, stop and ask under QUESTIONS; never vendor or
  download it at runtime as a workaround.
