# v1916-approve-1: the core reads `approved`, advertises it, and decides the restart notice

## Goal

Slice v1916-approve, ruling D53 (`docs/app-platform-plan.md` §0.17, read it whole first): the owner
approves app installs, app updates and firmware updates on the page that requested them (the studio
site or Orb Manager), and the approval rides the work item as `"approved": true`. This step is the
PURE half, all in `main/net/orb_studio_core.{c,h}` plus words and host tests: read `approved` from
a work item as untrusted input, add `"approved"` to the session body's `fetch` list, add the restart
notice's words, and two small pure decisions the glue (step 2) will call. `main/net/orb_studio.c`
does not change in this step; the firmware must still build.

## Read first

- `docs/app-platform-plan.md` §0.17 (D53) — the ruling; this spec implements its wire half.
- `main/net/orb_studio_core.h` lines 130-182 (`orb_studio_delivery_t`, `orb_studio_work_t`,
  `orb_studio_core_work`) and 330-345 (`orb_studio_holds_t.fetch`).
- `main/net/orb_studio_core.c` lines 410-535 (`read_delivery`: note how `name` and `licence` are
  optional keys that cost only themselves, never the item, and how they are read BEFORE the
  unknown-kind skip; the end of the function drops `licence` from a non-app item), line 1242 (the
  session body's `fetch`), lines 1899-1945 (`s_link_words`, `orb_studio_core_word`).
- `main/app/orb_confirm.h` — `orb_confirm_t` (YES, NO, TIMEOUT, BUSY, BAD) and the limits
  (`ORB_CONFIRM_TITLE_MAX` 15, `ORB_CONFIRM_BODY_MAX` 160, printable ASCII only).
- `tools/host_studio_test.py` — the HARNESS C string's `A` and `q` ops (lines ~195-235: how a work
  answer is fed and its fields printed), `core_checks` (the F1/OM F1 work blocks, lines ~586-760:
  `work()`, `d()`, `APP_IT`, `FW_IT`, `ck()`), the session-body check at ~1045-1066 that pins
  `fetch`, the mutation table entry at ~2769 that names the `fetch` line, and `OM_WORDS_N`.
- `tools/host_om_words_test.py` — the `PIN` table and the family filter at ~line 102.
- `main/net/words.en.json` lines ~620-660 — the `orb.link.*` rows.

## Files owned

- modify: `main/net/orb_studio_core.h` — the `approved` field, the notice constants, two declarations
- modify: `main/net/orb_studio_core.c` — the reader, the `fetch` list, the words, the two functions
- modify: `main/net/words.en.json` — three new `orb.link.*` words
- modify: `tools/host_studio_test.py` — a new harness op and checks; the `fetch` pins; `OM_WORDS_N`
- modify: `tools/host_om_words_test.py` — the three new words in `PIN`

## Contract

### The wire (orb-os-net implements the other side; these names are exact)

- The session body's `fetch` becomes exactly `"fetch":["app","firmware","licence","approved"]`
  (four entries, that order; the site allows at most four). Still the session body only; the
  check-in body never carries `fetch`.
- A work item (kind `app` or `firmware`) the owner approved carries `"approved": true`.

### `orb_studio_delivery_t` gains

```c
    /* D53 (app-platform-plan §0.17): the owner approved this item on the page that queued it.
     * True only for the literal JSON true, once, on an app or firmware item; anything else
     * costs the approval, never the item (it is asked on the glass as before). */
    bool     approved;
```

### The reader (`read_delivery`)

- Key `approved`, handled like `licence`: before the unknown-kind skip, for every kind.
- `approved` = true only when the value token is `ORB_JSON_TRUE` and it is the first `approved`
  key in this item. A second `approved` key (whatever either value is) leaves `approved` false.
- Any other value (`"true"`, `1`, `0`, `false`, `null`, `{}` or `{"a":true}`, `[]` or `[true]`)
  leaves `approved` false and the item is read exactly as without the key (still takeable, the
  whole answer still `A_WORK`). A container value must be skipped whole (`skip_value`) so the
  rest of the item parses.
- At the end, an item whose kind is not app or firmware has `approved` forced false (as `licence`
  is dropped from a non-app item). An unknown kind's item stays untakeable and unapproved.
- The `approved` key never sets a `seen` bit that would make a known kind's answer `A_BAD`.

### Words (`s_link_words` in orb_studio_core.c AND `main/net/words.en.json`, byte for byte)

| key | text |
|---|---|
| `orb.link.fw-notice-title` | `Firmware update` |
| `orb.link.fw-notice` | `Restarting to update in 10 s. Turn to cancel.` |
| `orb.link.work-cancelled` | `The restart was cancelled on the orb. Nothing was changed.` |

(The title is 15 characters, the glass's limit. No em dash anywhere. The notice text is the owner's
own words; do not change a character.) Add all three to `PIN` in `tools/host_om_words_test.py`
(extend its family filter if `orb.link.fw-notice` is not already matched) and raise `OM_WORDS_N`
in `tools/host_studio_test.py` by 3.

### Constants and functions (orb_studio_core.h)

```c
#define ORB_STUDIO_NOTICE_MS 10000   /* D53: the approved firmware's restart notice, on the glass */

/* D53: what the glue does with an item. True when the item carries the owner's approval and
 * is an app or firmware item: the glue then does not ask on the glass (an app) or shows the
 * restart notice instead of the question (a firmware). NULL is false. */
bool orb_studio_core_work_approved(const orb_studio_delivery_t *dv);

/* D53: the restart notice's answer, read. `answer` is an orb_confirm_t value as an int (the
 * core includes no orb_confirm.h). */
enum { ORB_STUDIO_NOTICE_GO = 0, ORB_STUDIO_NOTICE_DECLINE, ORB_STUDIO_NOTICE_DEFER };
int orb_studio_core_notice_verdict(int answer);
```

`orb_studio_core_notice_verdict`: 1 (YES, a press) → GO; 3 (TIMEOUT, nobody turned) → GO;
2 (NO, a turn or a long press) → DECLINE; 4 (BUSY), 5 (BAD) and every other value, including 0
and negatives → DEFER. Pin the numeric values in a host check against `main/app/orb_confirm.h`'s
enum (read the header text in the test and compare), so a reordered enum fails the test.

## Behaviour and edge cases (each is a host check)

1. App item with `"approved": true` → `A_WORK`, takeable, approved 1.
2. Firmware item with `"approved": true` → approved 1.
3. Theme item with `"approved": true` → `A_WORK`, takeable, approved 0.
4. Unknown kind (`"widget"`) with `"approved": true` → kept untakeable, approved 0.
5. `"approved": "true"`, `1`, `0`, `false`, `null`, `{}`, `{"x":[1,{"y":2}]}`, `[]`, `[true]` on an
   app item → `A_WORK`, takeable, approved 0, every other field as without the key.
6. `"approved": true, "approved": true` → approved 0, item kept. `"approved": false, "approved":
   true` → approved 0.
7. No `approved` key → approved 0 (and the `0x5a` fill of the harness never leaks: the reader
   zeroes it).
8. Two items, one approved and one not → each keeps its own value.
9. The session body's `fetch` is exactly `["app","firmware","licence","approved"]`; the check-in
   body still has no `fetch`; the existing size-budget check on the session body still passes.
10. `orb_studio_core_work_approved`: NULL → false; approved app → true; approved firmware → true;
    a delivery struct with `approved` true but `k` theme or other → false.
11. `orb_studio_core_notice_verdict` for every value -1..6 as listed in the Contract.
12. The three words are in the C table and the json byte for byte; the notice body fits
    `ORB_CONFIRM_BODY_MAX`, the title fits `ORB_CONFIRM_TITLE_MAX`, both printable ASCII.

## Tests

- Add a harness op (pattern of the `q` op, a new letter not yet used) that feeds a work body and
  prints, per item, `approved` and `takeable` (for example `WAPR <r> <n> <approved>:<takeable> ...`).
  Do NOT change the existing `WORK` line format: many checks compare it as a string.
- Add the checks above to `core_checks` in a block labelled `D53`, each with `ck()`.
- Update the two existing `fetch` pins (the session-body check and the mutation table entry) to the
  new list. Add at least one `--mutations` mutant for the new reader (for example: accept any
  non-false value as approved) and one for the notice verdict (TIMEOUT read as DEFER); the battery
  must go red for each.

## Acceptance criteria

1. `python3 tools/host_studio_test.py --mutations 2>&1 | tail -6` → passes, mutants killed.
2. `python3 tools/host_om_words_test.py --mutations 2>&1 | tail -3` → passes.
3. The firmware builds (`idf.py build` through the step's verify) and `tools/stack_budget.py build` passes.
4. `git diff --stat` touches only the files owned.

While you work, run only this step's own tests; run the verify once at the end of the round, and
again only after a fix.

## Out of scope

- `main/net/orb_studio.c` (step 2 wires the glue), `main/net/orb_ota_stage.*`, Orb Manager.
- Any change to the existing `WORK` print format, to how `licence` or `name` are read, or to the
  check-in body.
- The site (orb-os-net). Do not add any other fetch kind.

## Notes

- `approved` is untrusted input from the network: the reader's only job is to say whether the
  literal JSON true came once on an app or firmware item. It must never make a bad item good or a
  good item bad.
- Commit your work before the verify runs: `make dev` refuses a dirty tree.
- If you need a tool or library the image lacks, stop and ask under QUESTIONS; never vendor or
  download it at runtime as a workaround.
