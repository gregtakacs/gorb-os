# Route parsing for the gallery: names, parts, bodies, the crop body, the list row

## Goal

Slice gal3 step 3 of `docs/specs/gal3-design.md` §5: the pure C that turns what the network sends
(a query string, a Content-Length, a Transfer-Encoding header, a JSON body) into decided values,
and that formats the list's rows — so every hostile input of design §8 is judged by host-tested
code before any handler (steps 4-5) touches the card. New file pair, new host suite.

## Read first

- `docs/specs/gal3-design.md` §0, §5 (the API verbatim and the crop-body grammar), §6 (the list row
  shape the formatter makes), §8 (the hostile cases: the ones marked step 3 are this step's).
- `docs/gallery-plan.md` §0.3 ruling 20 (decode once).
- `/home/greg/.claude/projects/-home-greg-docker-Projects/memory/gorb-os-bench-ui-on-the-real-orb.md`
  — why the decode is ours: the test fake decoded `%2C` and the device did not.
- `main/net/orb_net.c` lines ~4905-4975 (`q_param_seg`) — the decoder's existing shape (refuse a bad
  escape outright, refuse NUL); yours differs in that a decoded `/` is left for the name rule to
  refuse and `+` is a literal.
- `main/gallery/orb_photo_fmt.h` — `gal_row_t`, `gal_crop_t`, `gal_crop_ent_t` (step 1),
  `gal_photo_name_ok`, `gal_status_t`, `gal_reason_t`, `ORB_GAL_NAME_MAX`.
- `main/app/orb_json.h` — the tokenizer the crop body goes through (`key_trunc`, `ORB_JSON_*`).
- `tools/host_photo_test.py` — the suite pattern to copy: the verbatim compile with `-Werror
  -fsanitize=address`, the line-protocol C driver, `check()`, the `MUTATIONS` runner printing
  `mutants caught N/N`.

## Files owned

- create: `main/gallery/orb_photo_req.h` — design §5's API verbatim.
- create: `main/gallery/orb_photo_req.c` — its implementation; no IDF include.
- create: `tools/host_photo_http_test.py` — the suite: part 1 (pure); steps 4-5 extend it.
- modify: `main/CMakeLists.txt` — `"gallery/orb_photo_req.c"` joins `SRCS` beside `orb_photo_fmt.c`.

## Contract

1. Design §5 verbatim: every name, enum value, signature and cap. `orb_photo_req.c` includes only
   `<stdbool.h> <stddef.h> <stdint.h> <string.h> <stdio.h> <math.h> <inttypes.h>`, `orb_photo_req.h`,
   `orb_photo_fmt.h`, `orb_json.h`.
2. `gal_list_row` makes exactly
   `{"name":"<esc>","size":<u32>,"key":"<12hex>","status":"<word>","reason":"<word>","fails":<u8>,"crop":null}`
   or with `"crop":{"cx":<%.9g>,"cy":<%.9g>,"zoom":<%.9g>,"rot":<0-3>}` when `crop` is non-NULL and
   `crop->crop.size == row->size`; a leading `,` when `first` is false. No spaces.
3. The suite `tools/host_photo_http_test.py`: `python3 tools/host_photo_http_test.py` runs every check
   and prints a last line `http: P/T checks, F failed`, exit 0 only when F is 0; `--mutations` runs
   every mutant (a `(label, old, new)` text replacement on a shipped file, each anchor present
   exactly once, a mutant that will not compile counts as caught) and prints `mutants caught C/N`,
   exit 0 only when C == N, a `MISSED  <label>` line per survivor. It compiles `orb_photo_req.c`,
   `orb_photo_fmt.c` and `orb_json.c` verbatim with `gcc -std=c11 -O1 -Wall -Wextra -Werror
   -fsanitize=address,undefined` and a C driver embedded in the .py (the `host_photo_test.py`
   pattern; arguments travel percent-encoded or hex on the line protocol so a space or a NUL survives).

## Behaviour and edge cases (each a named check)

- `gal_q_raw`: `name=a&part=orig` → `a` / `orig`; `xname=a` and `name2=a` → absent; `name` (no `=`) →
  present empty; `name=a&name=b` → -1; `name=` + 300 bytes into cap 200 → -1; `&&name=a&` → `a`;
  NULL query → -1.
- `gal_pct_decode`: `%20` `%2C` `%28` `%29` `%2c` (lower) decode; `%zz`, `%4`, `%`, `%g0` → false;
  `%00` → false; `%252F` → `%2F`; `+` → `+`; output exactly filling cap - 1 → true, one more → false.
- `gal_q_name` over the design §8 name rows: `a%2Fb.jpg` and `%2f` → BAD_NAME (decoded `/`);
  `%2e%2e` and `.` → BAD_NAME; `IMG%201%20(1).jpg` → `IMG 1 (1).jpg`; `a%252Fb.jpg` → `a%2Fb.jpg`
  (OK); 55 bytes → OK, 56 → BAD_NAME; trailing `%20` / trailing `.` → BAD_NAME; empty → BAD_NAME;
  absent → MISSING; twice → TWICE; `%zz` → BAD_ESCAPE; 166 raw bytes → BAD_NAME; a high byte `%C3%A9`
  → BAD_NAME.
- `gal_upload_name_ok`: `a.jpg` `A.JPEG` `IMG 1 (1).Jpg` yes; `a.png`, `a.jpg.part`, `a.tmp.jpg`,
  `a.TMP.jpg`, `.jpg` (leading dot), `jpg` no.
- `gal_q_part`: `orig` `preview` `crop` yes; absent, twice, `ORIG`, `orig%00`, `origx`, `%6Frig`
  (decodes to `orig`: yes — decode once, then compare), empty → NONE.
- `gal_body_gate`: (0, false) NO_LENGTH; (10, true) CHUNKED; (0, true) CHUNKED; cap+1 TOO_LARGE; cap OK.
- `gal_jpeg_head_ok`: `FF D8 FF E0` yes; `FF D8` (2 bytes) no; `FF D8 00` no; `89 50 4E 47` no.
- `gal_crop_body`, every row of design §5's grammar and §8's crop row: the canonical OK body; the
  AUTO body; `{"size":1,"auto":true,"cx":0.5}` UNKNOWN `auto`; `{"auto":true}` MISSING `size`; `1e999` BAD_VALUE
  `cx`; `1e308` for zoom BAD_VALUE; `-1` for cx BAD_VALUE; `NaN` BAD_JSON; `"0.5"` BAD_VALUE; missing
  rot MISSING `rot`; extra `x` UNKNOWN `x`; `{"size":1,"size":1,...}` DUPLICATE `size`; `[1]`
  NOT_OBJECT; `{}x` BAD_JSON; `{` BAD_JSON; a 40-byte key UNKNOWN; `rot` 1.5 / 4 BAD_VALUE; `size` 0 /
  4294967296 / 1.5 BAD_VALUE; `size` 4294967295 OK; zoom 16 OK, 16.0001 BAD_VALUE; `auto`:false
  BAD_VALUE; `{"size":1,"cx":{"a":1},...}` BAD_VALUE `cx`; whitespace and newlines around → OK.
- `gal_json_esc`: `a"b\c` → `a\"b\\c`; `\n` → `\n` escape; byte 0x01 → `\u0001`; short cap → 0.
- `gal_status_word` / `gal_reason_word`: every enum value, and 99 → `?`.
- `gal_list_row`: first and not-first; crop NULL; crop at another size → null; crop at the row's size
  → the object, floats `%.9g`; a short cap → 0.

## Acceptance criteria

1. `python3 tools/host_photo_http_test.py` → last line `http: P/P checks, 0 failed` with P ≥ 120.
2. `python3 tools/host_photo_http_test.py --mutations` → `mutants caught N/N`, no `MISSED`, N ≥ 25,
   among them: the duplicate-key refusal in `gal_q_raw` removed; whole-key match → prefix match; a
   second decode pass; `%00` accepted; a bad escape passed through; `+` decoded to space; the 3×55
   raw cap removed; `.tmp` check case-sensitive; extension check accepting `.jpg.part`; part compared
   before decoding; Transfer-Encoding ignored when Content-Length is set; `> cap` → `>= cap`; the JPEG
   head reading 2 bytes; the duplicate-member check removed; `isfinite` removed; the zoom upper bound
   removed; rot non-integer accepted; size 0 accepted; trailing bytes after the object accepted; the
   escape of `"` removed; the crop-size join removed in `gal_list_row`.
3. `grep -c 'esp_\|freertos\|httpd' main/gallery/orb_photo_req.c` → `0`.
4. The gate of design §9 (the suite is picked up by `make check-host`'s `tools/host_*_test.py` glob).

## Out of scope

- No handler, no httpd include, no card call, no change to `orb_photo.c`, `orb_photo_fmt.[ch]`,
  `orb_json.[ch]`, `main/net/`, `tools/host_photo_test.py`.

## Notes

- `orb_json` answers `ORB_JSON_END` after the root closes; check yourself that it does not treat
  trailing bytes as END silently — if it does, scan the rest of the buffer for non-whitespace in
  `gal_crop_body` (that is the reason the `{}x` case exists).
- `strtod` reads `inf`/`nan` words, but `orb_json`'s number grammar starts at `-` or a digit, so
  `NaN` is a JSON error, not a number: BAD_JSON.
