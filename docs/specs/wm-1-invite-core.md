# wm-1: invites in the auth core and the firmware doors (W4's orb side)

## Goal

Slice WM (`docs/specs/wm-design.md`), W4's orb half. In the pure C auth core
(`main/net/orb_auth.c` / `.h`) add the one-live-invite state machine (mint, wait, cancel, the
glass's own invite, the "paired" note) and the invite-proving reveal (`proof`), with the two new
refusal codes and the three new `PAIRADMIN` routes. In `main/net/orb_net.c` / `.h` serve the three
routes and expose the glass accessors (used by wm-3). The Python twin (`apps/sdk/orbauth.py`) gains
the proof and the 16-byte unwrap, and the shared vectors file gains an invite vector. Every
hostile case of `wm-design.md` §8 that the core and the gate can show is a host test with a
mutation behind it.

## Read first

- `docs/specs/wm-design.md` — all of it; §2, §2.4, §2.5 and §8 are this step's contract.
- `docs/specs/k2-design.md` §3 (pairing), §5 (the wrap), §8 (the gate and its codes).
- `main/net/orb_auth.h` — the whole header: `orb_auth_t`, the pairing and reset APIs to imitate.
- `main/net/orb_auth.c`:
  - ~37–78 `MSGS[]`; ~272–357 `ROUTES[]`; ~393–420 `scope_of_class`, `orb_auth_may`;
  - ~471–533 `pair_drop`, `reset_drop`, `reset_prune`, `orb_auth_init`, `orb_auth_clear`;
  - ~1044–1140 `deny`, `body_pre`, `cap_hit`, `body_scan_opt`, `body_scan`, `say`;
  - ~1142–1381 the pairing (`P_*`, `pair_prune`, begin, reveal, wait, `pair_secret`,
    `orb_auth_pair_answer` — the caller creation an invite pairing repeats);
  - ~1383–1500 the reset card (the caller-id-not-index pattern, `reset_id_body`);
  - ~1498–1530 `orb_auth_purge_epoch`, `orb_auth_remove_index`; ~1568–1650 `orb_auth_keys_create`
    (the wrap with the request nonce).
- `main/net/orb_net.c`: ~3283 `s_gate_idx`, ~3851–3930 `h_pair_*`, `h_keys_create` (the nonce echo),
  ~6490–6580 `h_factory*` (a caller-index handler), ~11160–11175 the URI table's pair rows,
  ~11690–11850 the K2 accessors (`orb_net_pair_on_glass`, `orb_net_reset_on_glass`, the
  `s_auth_mu` discipline, `esp_timer` ms), ~11853–11945 the disabled-network stubs.
- `main/net/orb_net.h` ~230–290 — the accessor declarations.
- `apps/sdk/orbauth.py` — `unwrap`, `pair_secret`, `vectors()`; `tests/fixtures/k2-auth-vectors.json`
  is its `--vectors` output.
- `tools/host_auth_test.py` — the C driver (verb lines), `t_pair`, `t_pair_refusals`, `t_keys`,
  `t_reset_card`, `t_one_card`, and the `MUTATIONS` table (~3001) whose entries string-match lines
  of `orb_auth.c`.
- `tools/host_auth_gate_test.py` — the class table it compiles and its route checks.
- `tools/host_err_words_test.py` — what a new code needs (`orb.err.<code>`, same sentence).
- `tools/orb-manager/internal/orbauth/orbauth.go` ~140–200 (the refusal table), ~686–760 (classes,
  the route table) and `internal/orbfake/auth_test.go` ~748 (it compares the Go table with
  `ROUTES[]`).

## Files owned

- modify: `main/net/orb_auth.h`, `main/net/orb_auth.c` — the invite state machine, the proof, codes, routes
- modify: `main/net/orb_net.c`, `main/net/orb_net.h` — three handlers, three URI rows, glass accessors, stubs
- modify: `main/net/words.en.json` — `orb.err.no_invite`, `orb.err.bad_proof`
- modify: `apps/sdk/orbauth.py` — `invite_proof`, `unwrap16`, the invite vector
- modify: `tests/fixtures/k2-auth-vectors.json` — regenerated with the invite vector
- modify: `tools/host_auth_test.py` — invite tests and mutations
- modify: `tools/host_auth_gate_test.py` — the new routes' classes
- modify: `tools/orb-manager/internal/orbauth/orbauth.go` — the two codes and the three route rows only
- modify: `tools/orb-manager/internal/orbauth/orbauth_test.go`, `tools/orb-manager/internal/orbfake/auth_test.go`, `tools/orb-manager/device_contract_test.go` — only the guards that pin the Go refusal table, the design docs it reads (add `wm-design.md`) and the device route set, for this step's new rows

## Contract

### The core: exactly `wm-design.md` §2.1–§2.5

- Header: `ORB_AUTH_INVITE_TTL_S` (120), `ORB_INVITE_NONE/LIVE/USED`, the seven functions of §2.3
  with those exact signatures, and the fields of §2.3 **appended at the end** of `orb_auth_t`.
- `MSGS[]`: `{ "no_invite", 410, "that invite is not valid any more" }`,
  `{ "bad_proof", 403, "the invite did not check out; ask for a new one" }`.
- `ROUTES[]`: POST `/api/v1/pair/invite`, `/api/v1/pair/invite/wait`, `/api/v1/pair/invite/cancel`
  → `ORB_AUTH_PAIRADMIN`.
- Mint: body exactly `{}` (any key → 400 `bad_request`); the caller must be a person caller
  (`kind` manager, phone or sdk) else 403 `forbidden`; answer `{"id":"<16 hex>","wrapped":"<32
  hex>","expires":120}`; the wrap is K2 §5's mask (`WRAP_LABEL` ‖ minter secret ‖ invite id as 16
  ASCII hex ‖ nonce as 32 ASCII hex) cut to its first 16 bytes, XORed with the 16 invite bytes.
- Wait / cancel: body exactly `{"id":"<16 lower hex>"}`; §2.1's answers. The owner check is by the
  minter's 8-byte **id**, never the caller's list index.
- Reveal: `{"pair","pub"}` with optional `"proof"` (64 lower hex). The order of §2.2 exactly. The
  proof label is the 13 ASCII bytes `GORB-INVITE-1` (a `static const` beside `CODE_LABEL` /
  `PAIR_LABEL`), and the name is `a->p_name` as begin stored it. Comparison with `orb_ct_eq`.
- A successful proof creates the caller by the same code path as `orb_auth_pair_answer`'s yes
  (factor it into one static helper both call; the record must be identical: kind, `dev`, person
  scopes, secret, `epoch`), sets `P_PAIRED` with `p_answer = now` and `p_cid`, marks the invite
  `USED` with `i_name` and `i_used_at`, wipes the invite key, and raises the note (`n_name`, `n_up`).
- Prune rules of §2.3 in one `invite_prune(a, now)` called at the top of every invite function and
  of the proof path. `orb_auth_clear` drops the invite and the note; `orb_auth_purge_epoch` and
  every caller removal drop an invite whose minter is gone (the prune does it on next use too).

### The firmware doors (`main/net/orb_net.c`)

- `h_pair_invite`, `h_pair_invite_wait`, `h_pair_invite_cancel`, each shaped as `h_keys_create` /
  `h_factory_wait` (gate_body, `s_auth_mu`, the core, `gate_answer_refusal` / `gate_send_json`).
  Mint passes `s_gate_nonce` and echoes `X-Orb-Nonce` on 200, as `h_keys_create` does. Time: the
  monotonic ms clock (the same one the pairing handlers pass). The invite never reaches a log line.
- URI rows beside the pair rows; the URI table's handler count limit (`max_uri_handlers`) raised if
  it is exact.
- Accessors in `orb_net.h` (under `s_auth_mu`, monotonic ms), each with a disabled-network stub:
  ```c
  bool orb_net_invite_glass(char hex[33]);          /* false: no invite (stub: false) */
  bool orb_net_invite_glass_live(void);              /* stub: false */
  void orb_net_invite_glass_cancel(void);            /* stub: nothing */
  bool orb_net_paired_note_take(char name[33]);      /* stub: false */
  ```

### The Python twin (`apps/sdk/orbauth.py`)

```python
INVITE_LABEL = b"GORB-INVITE-1"
def invite_proof(invite: bytes, pair_id: bytes, pk_caller: bytes, pk_orb: bytes, name: str) -> bytes
def unwrap16(wrapped_hex, creator_secret: bytes, invite_id_hex: str, nonce_hex: str) -> bytes
```
`vectors()` gains `"invite": {"creator_secret", "invite_id", "nonce", "invite", "wrapped",
"pair_id", "pk_caller", "pk_orb", "name", "proof"}` (deterministic: the invite is
`sha256(b"k2 vector invite")[:16]`, the pair id `bytes.fromhex("1122334455667788")`, the keys and
secret the existing pairing vector's, the name `"Kitchen phone"`). Regenerate the fixture with
`python3 apps/sdk/orbauth.py --vectors > tests/fixtures/k2-auth-vectors.json`; the C suite checks
the invite vector through the core (a mint with a queued rng gives that `wrapped`; a reveal with
that proof pairs).

### Go (`internal/orbauth/orbauth.go`, this step only)

The two refusal rows and the three route rows (`ClassPairAdmin`), so the Go table still equals
`ROUTES[]`. Nothing else in Go (the Session mirror is wm-4's).

## Behaviour and edge cases (each a test in `tools/host_auth_test.py`)

Every row of `wm-design.md` §8 marked "C core" or "C gate", plus:
- mint → wait `waiting` → a reveal with the right proof → 200 `paired` with an id; the new caller
  signs a request that passes the gate; wait answers `used` with the name; a second reveal with
  the same invite (a new begin) → 410 `no_invite`; `pair/wait` on the pairing answers `paired`;
  `orb_auth_paired_note_take` is true once, then false.
- a proof-less reveal while an invite is live is K2's ordinary pairing (the card, the code), and
  the invite stays live.
- the glass invite: `orb_auth_invite_glass` gives 32 hex, a proof built from it pairs; a mint by a
  caller after it kills it (`orb_auth_invite_glass_live` false); `orb_auth_invite_glass_cancel`
  kills only the glass's own invite (a caller's invite survives it).
- expiry at 120 s exactly as the pairing's clock (alive at 120 000 ms, dead past it); `used` kept
  30 s.
- removing the minter (`orb_auth_remove_index`, `/paired/remove`), `orb_auth_clear`, an epoch purge
  → the invite is gone.
- the blob never carries an invite field (write a blob with an invite live, read it back: none).
- mutations (each must make the suite fail): proof compared with `memcmp` length 0 / always true;
  the burn on a wrong proof removed; the 120 s check removed; the owner check removed in wait or
  cancel; mint allowed for a key; the name left out of the proof; the replace-on-mint removed.

## Acceptance criteria

1. `python3 tools/host_auth_test.py | tail -2` → all passed.
2. `python3 tools/host_auth_test.py --mutations | tail -3` → every mutation caught.
3. `python3 tools/host_auth_gate_test.py | tail -2`, `python3 tools/host_err_words_test.py | tail -1`,
   `python3 tools/host_page_auth_test.py | tail -1` → pass.
4. `python3 apps/sdk/orbauth.py --vectors | diff - tests/fixtures/k2-auth-vectors.json` → no output.
5. `cd tools/orb-manager && go test ./internal/orbauth/ ./internal/orbfake/` → ok.
6. `make check-sandbox` → green apart from its named skips (the firmware builds).

## Out of scope

- The glass card and note painting (wm-3), the page (wm-5), Go Session and orbfake (wm-4), the
  Wi-Fi try (wm-2).
- Do not modify: `main/menu/`, `main/input/`, `main/net/settings.html`, `tools/orb-manager/*.go`
  outside `internal/orbauth/orbauth.go`.

## Notes

- While you work, run only this step's own tests; run the verify command once at the end of the round, and again only after a fix.
- `orb_auth.c` is pure C compiled by the host suite with the system compiler: no IDF include, no
  `esp_*` call, no allocation.
- Keep every existing test passing; a test that pinned the exact `orb_auth_t` size or field order
  is updated only for the appended fields.
- If you need a tool or library the image lacks, stop and ask under QUESTIONS; never vendor or
  download it at runtime as a workaround.
