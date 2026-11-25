# OM F1: the grammar — new body keys, app and firmware work items, the fetchable firmware offer

## Goal

Slice OM firmware step 1 of `docs/specs/om-fw-design.md` (§3, §4 F-D2 F-D4 F-D6 F-D7, §5 F1–F3): the pure core (`main/net/orb_studio_core.c`) learns every byte of the v1.9.3 wire contract — it writes `lan`, `fetch` and the report's `work` into the bodies, and reads app and firmware work items, the `cable: false` firmware offer and the check-in's `work: true`. No glue, no download, no install in this step: those are F2 and F3. Every hostile case is a host test.

## Read first

- `docs/specs/om-fw-design.md` (all of it; §3 is the contract, verbatim).
- `main/net/orb_studio_core.h` and `.c` — `orb_studio_delivery_t`, `read_delivery`, `orb_studio_core_work`, `read_fw`, `read_updates`, `read_answer`, `orb_studio_core_session_body`, `orb_studio_core_checkin_body`, `orb_studio_core_report_body`, `orb_studio_holds_t`, `orb_studio_report_t`, the grammar helpers (`orb_studio_id_ok`, `orb_studio_slug_ok`, `orb_studio_version_ok`, `sha_ok`, `once`, `take_str`, `take_size`, `skip_value`).
- `main/net/orb_studio.c` lines ~1479, ~1531, ~1632, ~1664 — the four callers whose arguments change.
- `tools/host_studio_test.py` — compiles the core verbatim; its harness (`kind` letters, `max` arguments) and its lints and `--mutations`.

## Files owned

- modify: `main/net/orb_studio_core.h`, `main/net/orb_studio_core.c` — the contract below.
- modify: `main/net/orb_studio.c` — only the changed call signatures (pass `ORB_APP_UPLOAD_MAX` and the OTA slot ceiling where the work reader now needs them; `NULL`/`false` for the new body fields — F3 fills them).
- modify: `tools/host_studio_test.py` — the new cases and mutants.

## Contract

Header additions (names verbatim):

```c
#define ORB_STUDIO_FW_IMG_MAX  0x00380000u   /* the largest image a v1.9.0+ OTA slot holds (3.5 MB) */
#define ORB_STUDIO_IP_MAX      15            /* "255.255.255.255"                                   */
#define ORB_STUDIO_REL_MAX     ORB_STUDIO_ID_MAX

/* the kinds of a work item the orb takes */
enum { ORB_STUDIO_K_OTHER = 0, ORB_STUDIO_K_THEME, ORB_STUDIO_K_APP, ORB_STUDIO_K_FIRMWARE };

typedef struct {   /* orb_studio_delivery_t gains: */
    ...
    int      k;                                /* ORB_STUDIO_K_*                                  */
    char     slug[ORB_STUDIO_SLUG_MAX + 1];    /* app                                              */
    char     version[ORB_STUDIO_FW_MAX + 1];   /* app (orb_studio_version_ok) / firmware (fw_ok)  */
    char     release[ORB_STUDIO_REL_MAX + 1];  /* app: the AppRelease id the container is fetched by */
} orb_studio_delivery_t;

/* orb_studio_updates_t gains, for a fetchable firmware offer: */
    uint32_t fw_size;      /* 0 unless !fw_cable                    */
    char     fw_sha256[65];
    bool     work;         /* the check-in answer said work: true   */

/* orb_studio_holds_t gains: */
    const char *lan_ip;    /* NULL or "" = leave `lan` out; else written only if private */
    bool        fetch;     /* write "fetch":["app","firmware"] (session body only)       */

/* orb_studio_report_t gains: */
    const char *work_id;   bool work_ok;  const char *work_sentence;  bool work_declined;   /* id NULL = absent */

/** RFC1918 or 169.254/16 in four decimal octets 0..255 without leading zeros, nothing else. */
bool orb_studio_core_private_ipv4(const char *s);

int orb_studio_core_work(const char *body, size_t len, bool over, uint32_t theme_max,
                         uint32_t app_max, uint32_t fw_max, orb_studio_work_t *w);
```

Reader rules:

- **Work items:** `kind` decides the required keys, each exactly once:
  - `theme`: `id kind size sha256 overwrite` (as today, size ≤ `theme_max`); `name` optional as today.
  - `app`: `id kind slug version size sha256 release`; `slug` passes `orb_studio_slug_ok`, `version` `orb_studio_version_ok`, `release` `orb_studio_id_ok`, size 1..`app_max`.
  - `firmware`: `id kind version size sha256`; `version` the firmware stamp grammar (`fw_ok`), size 1..`fw_max`.
  - any other kind with a valid `id` and `kind`: kept with `k = ORB_STUDIO_K_OTHER`, `takeable = false`; its other keys are skipped.
  - a missing or doubled required key, a value off grammar, a known key of another kind present on an item (`slug` on a theme, `overwrite` on an app) → the whole answer is A_BAD (the existing rule: a broken answer is ignored whole). A fifth item, two items with one id → A_BAD (existing).
  - `takeable` = `k` is THEME, APP or FIRMWARE.
- **`updates.firmware`:** `cable: false` with both `size` (1..`ORB_STUDIO_FW_IMG_MAX`) and a valid `sha256` → `fw_cable = false`, `fw_size`, `fw_sha256`; anything short of that → `fw_cable = true` (announced only, F2 of the design), the rest of the answer unchanged. `read_fw`'s old line that forces `fw_cable = true` goes.
- **Check-in answer:** `"work": true` → `u->work = true`; `false` or absent → false; another type, or twice → A_BAD.
- Body writers: `lan` (`{"ip":"..."}`) only when `lan_ip` passes `orb_studio_core_private_ipv4`; `fetch` only in the session body when `h->fetch`; both written before `themes` so the existing cut-to-fit keeps the body ≤ cap. Report `work` in §3.1's order after `app` (`{"id":..,"ok":..}` plus `"sentence"` when not ok — cut to 120 bytes with the existing sentence rule — and `"declined":true` only with `!ok && work_declined`).

## Behaviour and edge cases

As the design's §5 F1–F3, each a named host case:
- `F1 unknown kind kept untakeable`, `F1 app item missing release is A_BAD`, `F1 slug ../x is A_BAD`, `F1 slug a/b is A_BAD`, `F1 33-char slug is A_BAD`, `F1 theme with slug key is A_BAD`, `F1 app size over app_max is A_BAD`, `F1 firmware size over fw_max is A_BAD`, `F1 five items A_BAD`, `F1 duplicate id A_BAD`, `F1 bad sha A_BAD`.
- `F2 cable false without size reads as cable`, `F2 cable false with size and sha is fetchable`.
- `F3 no lan for NULL, "", 8.8.8.8, 0.0.0.0, 010.0.0.1, 10.0.0.256, "10.0.0.1 "`; `lan written for 10.0.0.1, 172.16.5.4, 192.168.1.23, 169.254.1.1`.
- `check-in work true/absent/false; work "yes" is A_BAD`.
- `report work ok / failed with sentence / declined; declined with ok writes no declined`.
- `session body with lan and fetch and 64 themes stays within 4096 bytes and parses back as JSON`.
- Every pre-existing case of `tools/host_studio_test.py` still passes unchanged; add a mutant for each new rule (`--mutations` proves each bites).

## Acceptance criteria

1. `python3 tools/host_studio_test.py` → rc 0, the new cases listed above among its `ok` lines.
2. `python3 tools/host_studio_test.py --mutations` → every mutant caught.
3. `make check-sandbox` → green apart from its named skips (the IDF build included).

## Out of scope

- The glue's behaviour (fetching, confirming, installing, reporting) — F3; the stager — F2; the settings page — F4.
- Do not modify: `main/net/orb_net.c`, `main/app/**`, `main/net/settings.html`, `main/net/words.en.json`, `tools/orb-manager/**`.

## Notes

- The core stays IDF-free and is compiled verbatim by the host test.
- If you need a tool or library the image lacks, stop and ask under QUESTIONS; never vendor or download it at runtime as a workaround.
