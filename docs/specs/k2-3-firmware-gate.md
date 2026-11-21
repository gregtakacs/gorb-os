# k2-3: the orb enforces it — every route through the gate, the new routes, the cable verb

## Goal

Slice K2 (ruling 55). Wire k2-2's pure core into the firmware: every route in `orb_net.c`
registers through one gate (design §8), every body read is hashed against its signature, the
paired list persists in NVS on the partition a factory reset erases, the pairing, paired-list,
key and `control` routes exist, status says `auth` and `boot`, the LAN factory reset is refused,
the cable can pair (`PAIR`), and the knob's input path gets a control channel that only an app on
the glass ever hears. The glass itself (the pairing card, the PAIRED page, the `.local` QR) is
k2-4; this step exports what it needs.

## Read first

- `docs/specs/k2-design.md` — §3 (pairing routes, cable verb), §4 (headers, body integrity),
  §6 (classes, setup boot), §7 (control), §8 (the gate's order, the recv wrapper, the refusal
  table), §9 (paired list), §10 (status).
- `main/net/orb_auth.h` (k2-2) — the only place decisions are made; the glue never re-decides.
- `main/net/orb_net.c`:
  - 8612–8900 `net_start_httpd` and the `uris[]` table (the `max_uri_handlers` comment's
    route-count history; `tools/host_tz_test.py` counts `{ .uri = "` textually against it);
  - 2282–2480 and ~2677–2760 `h_status`'s two bodies;
  - 1124–1240 `net_factory_reset`, `orb_net_apply_pending_factory_reset`;
  - 3760–3870 `dispatch_serial_cmd` (`NAME`'s hex operand via `prov_hex`, the ACK/NAK lines);
  - 4811–4900 `h_factory`; 4960–5094 `h_screen` (the debug knob injection);
  - 8462 `h_index` and `s_setup_boot`; 8526 `net_open_storage` and `NET_NVS_PARTITION`;
  - every `httpd_req_recv` call site (grep): the handlers whose body a mismatch must abort.
- `main/net/orb_mdns.c` ~700–730 — how the host name `orb-xxxxxx.local` is made.
- `main/input/input_router.c` 500–560 (`poll_timer_cb`'s request/inject consumption), 686–775
  (`input_router_show`, `input_router_request`, `input_router_inject`), and
  `main/input/input_router.h`.
- `main/app/orb_app.h` — `orb_app_find_slug`, `ORB_APP_KIND_APP`, `orb_app_t`.
- `tools/host_tz_test.py` ~955–970 and ~1075 (the route-count lint and its mutation).

## Files owned

- modify: `main/net/orb_net.c` — the gate, the recv wrapper, the store, the new routes, status, factory, `PAIR`
- modify: `main/net/orb_net.h` — the glass accessors below
- modify: `main/net/orb_mdns.c`, `main/net/orb_mdns.h` — only to export the host name (`const char *orb_mdns_hostname(void)`)
- modify: `main/input/input_router.c`, `main/input/input_router.h` — the control channel
- create: `tools/host_auth_gate_test.py` — textual and compiled checks on the glue
- modify: `tools/host_tz_test.py` — only if the route-count regex no longer sees the table (keep the lint's meaning; say why)

## Contract

### The gate (in `orb_net.c`)

- One static `orb_auth_t s_auth` in PSRAM (`EXT_RAM_BSS_ATTR`), one FreeRTOS mutex
  `s_auth_mu` taken around every `orb_auth_*` call from any task (httpd, the serial reader,
  the LVGL task via the accessors). Never held across a handler or an NVS write of more than
  the blob.
- `orb_auth_init(&s_auth, net_auth_rng)` (rng = `esp_fill_random`) and the NVS load happen in
  `orb_net_start` after `net_open_storage`, before `net_start_httpd`. The store: namespace
  `orb.pair`, key `callers`, opened with `nvs_open_from_partition(NET_NVS_PARTITION, …)`;
  written (blob in a static buffer) after any request or glass/cable call for which
  `orb_auth_dirty` is true, then `orb_auth_saved`.
- Registration: the loop registers a copy of each `uris[i]` with `.handler = h_gate` and
  `.user_ctx = (void *)&uris[i]`. `h_gate` reads `Host`, `X-Orb-Caller`, `X-Orb-Boot`,
  `X-Orb-Time`, `X-Orb-Nonce`, `X-Orb-Body`, `X-Orb-Sig`, `Authorization` with
  `httpd_req_get_hdr_value_len/str` into bounded buffers (a header longer than its buffer is
  absent → the core refuses), fills `orb_auth_req_t` (station IP `s_ip` when up, `192.168.4.1`
  while the hotspot is up, `orb_mdns_hostname()`, `CONFIG_ORB_NET_HTTPD_PORT`, `s_setup_boot`,
  `time(NULL)`), calls `orb_auth_check` under the lock, answers a refusal with
  `orb_auth_refusal_json` (status line from the verdict, `Content-Type: application/json`,
  `Cache-Control: no-store`, `Retry-After: 1` for `slow_down`), or arms the body context, sets
  `s_gate_caller`/`s_gate_bearer` for the handler, and calls the original handler.
- After the includes: `#define httpd_req_recv(r, b, n) orb_gate_recv((r), (b), (n))`.
  `orb_gate_recv` calls `(httpd_req_recv)(r, b, n)`; on a positive count it feeds
  `orb_auth_body_feed`; a false answer logs one line (`ESP_LOGW(TAG, "gate: body does not
  match its signature")`) and returns `HTTPD_SOCK_ERR_FAIL`. The body context is reset at the
  top of every `h_gate`.
- **Commit audit.** For every route whose handler reads a body, the last chunk's failure must
  leave nothing committed. Check each (`h_ota`/`h_ota_body`, `h_theme_upload`, `h_app_upload`,
  `h_sd_write`, `h_bundle_install`, and every small JSON POST that reads its body fully before
  acting); where a handler writes in place and only cleans up on some errors, make the
  recv-failure branch clean up too. List each handler and what its failure path does in your
  report.

### New routes (all in the table, each classed by `orb_auth_route_class`)

| Route | Handler | Body |
|---|---|---|
| POST `/api/v1/pair/begin` | `h_pair_begin` | `orb_auth_pair_begin` |
| POST `/api/v1/pair/reveal` | `h_pair_reveal` | `orb_auth_pair_reveal` |
| POST `/api/v1/pair/wait` | `h_pair_wait` | `orb_auth_pair_wait` |
| GET `/api/v1/paired` | `h_paired_get` | `orb_auth_paired_json(you = s_gate_caller)` |
| POST `/api/v1/paired/remove` | `h_paired_remove` | `orb_auth_paired_remove` |
| POST `/api/v1/keys` | `h_keys_create` | `orb_auth_keys_create(creator = s_gate_caller, nonce = the request's X-Orb-Nonce)` |
| POST `/api/v1/control/show` | `h_control_show` | `orb_auth_parse_show`, then design §7 |
| POST `/api/v1/control/knob` | `h_control_knob` | `orb_auth_parse_knob`, the bucket, then design §7 |

- Each reads at most `ORB_AUTH_BODY_MAX` bytes: a declared `content_len` over it is answered
  413 without reading; otherwise read fully (partial reads looped like `h_config_post`), then
  hand to the core. `json_ct` = the `Content-Type` header starts with `application/json`.
- `max_uri_handlers` rises by the routes added (keep one comment sentence in the existing
  history saying K2 added eight routes and what the ceiling is now).
- `h_control_show`: slug → `orb_app_find_slug`; NULL → 404 `no_such_app`;
  `kind != ORB_APP_KIND_APP` → 409 `not_walkable`; pairing on the glass → 409
  `pairing_on_glass`; else `input_router_request(app)` and 200.
- `h_control_knob`: pairing on the glass → 409 `pairing_on_glass`; `input_router_current()`
  not an `ORB_APP_KIND_APP` → 409 `not_app_on_glass`; a turn while `!input_router_armed()` →
  409 `not_armed`; bucket empty → 429 `slow_down`; else `input_router_control(...)` and 200.
  (`input_router_current/armed` are read from the httpd task; they are a pointer and a bool,
  as `h_screen` already relies on.)
- Answers for errors use the same `orb_auth_refusal_json` shape.

### Changed routes

- `h_factory` answers 403 `not_over_lan` and erases nothing (the gate already refuses it as
  `NEVER`; the handler refuses too, so a table mistake cannot reopen it). The serial `RESET ALL`
  path is unchanged.
- `net_factory_reset` calls `orb_auth_clear(&s_auth)` under the lock (the NVS erase already
  takes the `orb.pair` namespace with the partition).
- Both status bodies gain `"auth":1,"boot":"<orb_auth_boot_hex>"` (enlarge the buffers if the
  snprintf guard would trip; keep the guard).
- `h_screen` (debug) is unchanged in behaviour; its class `DEBUG` now needs a manager/sdk caller.

### The cable

- `dispatch_serial_cmd` gains `PAIR <hex name>`: decode with `prov_hex` (bad → `PAIR-NAK bad-hex`),
  `orb_auth_cable_pair` (NAK word → `PAIR-NAK <word>`), store the blob, then
  `printf("PAIR-ACK %s %s\n", id_hex, secret_hex); fflush(stdout);` and wipe the hex buffers.
  The secret never goes through `ESP_LOG*`. Stack: the serial reader runs on a small stack, so
  every buffer here is static.

### `orb_net.h` accessors (for k2-4)

```c
/* A pairing waiting for the knob: its 6-digit code, the caller's name and kind word. */
bool orb_net_pair_on_glass(char code[7], char name[33], const char **kind);
void orb_net_pair_answer(bool yes);        /* the physical knob only */
int  orb_net_paired_count(void);
/* Row i of the paired list (0..count-1): name, kind word, last use (orb epoch, 0 never). */
bool orb_net_paired_row(int i, char *name, size_t cap, const char **kind, uint32_t *last_use);
bool orb_net_paired_remove_row(int i);     /* removes and stores at once */
/* "http://orb-xxxxxx.local/" — the page's address that survives a new IP. "" before the MAC is known. */
const char *orb_net_local_url(void);
```

### `input_router` control channel

```c
/* From /api/v1/control/knob: the same consumption as a real detent or tap, but applied by
 * the poll only while the current entry is an ORB_APP_KIND_APP and no pairing card or share
 * window holds the glass; otherwise the queued events are dropped. */
void input_router_control(int32_t delta, bool press, bool hold);
```
- Its own counters (not `s_inj_*`). In `poll_timer_cb`, before anything consumes `s_inj_*` or
  `s_ctl_*`: if `orb_net_pair_on_glass(...)` is true, zero **both** the control and the debug
  inject counters (a synthetic event never reaches the pairing card). The control counters are
  then consumed exactly where the inject counters are, only under the app-on-glass condition.

## Behaviour and edge cases

- A setup boot (`s_setup_boot`) serves the landing page and `WIFI_SETUP` open, exactly as today.
- `/api/v1/status` stays open, unsigned, host-checked.
- Captive probes answer any `Host` (they only redirect), to the absolute `http://192.168.4.1/`.
- A setup boot with the hotspot up sends a foreign-`Host` GET to that page with a 302 (F16,
  k2-design §8 step 1); a foreign-`Host` POST is still 421.
- A request with no `Host` header to any non-captive route → 421.
- Debug builds: the bench scripts that dial `/api/v1/screen` unsigned now get 401 (design §12).

## `tools/host_auth_gate_test.py`

Textual and compiled checks on the glue (no device):
- Extract every `{ .uri = "…", .method = HTTP_…` from the `uris[]` table (including the
  `CONFIG_ORB_DEBUG_HTTP` block), compile `orb_auth.c` with a tiny probe, and assert each one's
  class equals the design §6 table, none is `NEVER` except POST `/api/v1/factory`, every design
  §6 route exists in the table, and the table holds the eight new routes.
- `h_gate` is the only handler passed to `httpd_register_uri_handler`; the `#define
  httpd_req_recv` line is present and precedes the first handler; `orb_gate_recv` calls
  `(httpd_req_recv)`.
- No `ESP_LOG` call's format contains `PAIR-ACK`; the `PAIR-ACK` printf exists.
- The store opens `NET_NVS_PARTITION` with namespace `"orb.pair"`; `net_factory_reset` calls
  `orb_auth_clear`; `h_factory` contains no erase call.
- Both status formats contain `\"auth\":1` and `\"boot\":`.
- `input_router.c`'s poll zeroes the inject and control counters when a pairing is on the glass
  (a textual check of the guard, plus `input_router_control` exists and is not under
  `CONFIG_ORB_DEBUG_HTTP`).
- `max_uri_handlers` ≥ the table's textual count.
- `--mutations`: at least 6 (drop the recv `#define`, register a raw handler, route a debug
  path as `READ`, remove the factory guard in `h_factory`, drop the pairing-on-glass zeroing,
  print the secret with `ESP_LOGI`), each caught.

## Acceptance criteria

1. `python3 tools/host_auth_gate_test.py` and `--mutations` → all passed / all caught, rc 0.
2. `python3 tools/host_auth_test.py && python3 tools/host_tz_test.py` → rc 0.
3. `make check-sandbox` → green (the firmware builds with `idf.py build`; a warning-as-error
   in the new code fails it).
4. In your report: the commit audit list (handler → what a failed last read leaves behind).

## Out of scope

- The pairing card, the PAIRED page, the QR (k2-4); the orb page (k2-5); any Go or Python client.
- Do not modify `main/net/orb_auth.c` or `orb_crypto.c` except for a bug shown by a failing test.
- Do not touch `tools/orb-manager/internal/firmware/`, `tools/orb-manager/cmd/orbpack`,
  `tools/orb-manager/packaging`, `.github/workflows/release.yml`, `sdkconfig*`.
- No flashing, no device.
