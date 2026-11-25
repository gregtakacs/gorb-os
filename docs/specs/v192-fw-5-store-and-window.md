# Store, don't switch: a send keeps the glass, and a link opens the full window

## Goal

D.4 and BF36 for v1.9.2: a studio delivery installs and reports `worn:false,
wornWhy:"store-only"` instead of hijacking the glass (ruling 7), and every link path — cable
claim, Wi-Fi link, glass press — leaves the standard 15-minute Studio Mode window open with the
ruling-5 sentence painted where the glass talks (docs/specs/v192-fw-design.md §6; rulings 5, 7).

## Read first

- `docs/specs/v192-fw-design.md` §6 + §1.1 — the wornWhy set change, the window row, the link
  copy; design Q1 (the claim seed still wears)
- `main/net/orb_studio.c` — `wait_worn()` (:760-792), `take_delivery()`'s success tail,
  `s_reopen` (:108, :434), the claim's `s_hooks.linked` call site (:1236 area)
- `main/net/orb_studio_core.c` — `WORN_WHYS` (:1320), `orb_studio_core_worn()` (:1343),
  `orb_studio_core_worn_why_ok()` (:1324); `main/net/orb_studio_core.h` — `ORB_STUDIO_IDLE_US`
  (:44) and the `has_worn` report struct (:309)
- `main/net/orb_claim.c` — the claim-completion tail (:606: `s_hooks.linked` — O3's one session)
- `docs/specs/bf-v191-bench-fixes-firmware.md` §7, §7.3, §13 — how BF7/BF8/BF13 built the
  wear machinery this step deliberately narrows

## Files owned

- modify: `main/net/orb_studio.c` — the delivery success tail reports store-only without
  `wait_worn()`; the relink-reopen path keeps working; the glass link-success paint added at
  the link-done hook (design §6)
- modify: `main/net/orb_studio_core.c` — `"store-only"` joins `WORN_WHYS`; the pure verdict
  functions unchanged otherwise
- modify: `main/net/orb_studio_core.h` — the report-struct comment for the new word
- modify: `main/net/words.en.json` — `orb.link.studio-on-15` = `Studio Mode is on for 15
  minutes; send a design now` (exact)
- modify: `tools/host_studio_test.py` — the word-set and report rows
- modify: `tools/host_claim_test.py` — only its session-opened-on-claim row, if it asserts the
  hook; no other claim file changes here
- modify: `tools/host_link_test.py` — the link-complete row's new glass answer, if the fake
  seam reaches it

## Contract

- A theme/app delivery that installs on a **linked** orb answers
  `worn:false, wornWhy:"store-only"`; no `orb_theme_show_fate` request is made for a send, so
  the request path cannot race it.
- The claim seed (BF13's starter clock) still wears on first boot: the seed path keeps its
  current wear call — Q1's pick. The app-install ladder (`orb_app_install`) is not a studio
  send and is untouched.
- `orb_studio_core_worn()` and `worn_verdict()` never *produce* `store-only`; only the report
  caller names it. `orb_studio_core_worn_why_ok("storeonly")` and any other near-miss stay
  false.
- The glass link-success overlay line is exactly the §5 sentence (folded by step 1's overlay);
  it holds ≤ 10 s like the store-done line family.
- No new idle constant: `ORB_STUDIO_IDLE_US` stays the single 15-minute figure, and no code
  path may open a session with a shorter deadline.

## Behaviour and edge cases

- Relink while a session runs (handover): `s_reopen` re-opens once; exactly one session open,
  fresh 15-min clock (bench row of design §6).
- Send to an orb already showing the theme's app: still `store-only` (the ruling is about
  sends switching faces, and a no-op switch answer would lie about what happened).
- Send while Settings/menu is the front (BF8's point D): `store-only`, not `glass-held` — the
  glass-held word keeps its meaning for the manual wear press.
- The report journal (step 4) sees the new word end to end: a journaled store-only resend decodes
  identically.

## Acceptance criteria

1. `python3 tools/host_studio_test.py` → green with rows: the new word accepted, near-misses
   refused, a successful studio send reports store-only with no show-request logged, the seed
   path still answers worn.
2. `python3 tools/host_err_words_test.py` + `python3 tools/host_orb_page_words_test.py` → green
   (the new `orb.link.studio-on-15` key round-trips).
3. `make check-sandbox` → green apart from named skips (hard step).
4. Bench (as-built note): clock worn, minute 1 of a claimed session → send Flights design →
   clock still on the glass, site's Holds shows it with `store-only`; claim Bronze → session
   open in the same second, site card says 15-minute window.

## Out of scope

- The menu row and the green pill (step 6); the check-in body (step 3); the site's words for
  store-only and the claim-TTL 900 change — orb-os-net's half against §1.1.
- Do not modify `main/menu/**`, `main/display/**`, `tools/orb-manager/**`.

## Notes

- This deliberately *removes* a v1.9.1 behaviour (auto-wear on send, BF7 §7.3) — the as-built
  note in the finding doc must be marked superseded by ruling 7, not deleted.
- If you need a tool or library the image lacks, stop and ask under QUESTIONS; never vendor or
  download it at runtime as a workaround.
