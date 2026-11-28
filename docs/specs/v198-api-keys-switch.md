# v1.9.8: the API-key switch (firmware)

Owner, 2026-11-28: API keys become a feature an owner turns on (a paid unlock later). v1.9.8
disables them in the firmware without removing them.

## The switch

- `CONFIG_ORB_API_KEYS` (main/Kconfig, menu "Orb networking"), **default n**. orb_auth.h turns it
  into `ORB_AUTH_KEYS` (0 or 1); the host suites set `ORB_AUTH_KEYS` themselves.
- While it is off the orb does not answer to API keys at all:
  - `POST /api/v1/keys` is refused before its body is read: 403 `keys_off`.
  - A request carrying `Authorization: Bearer ...` is refused before any key is looked up: 403
    `keys_off`, whatever the token.
  - A signed request whose caller is a key is refused: 403 `keys_off`.
  - Pairing, phones, Orb Manager, orbsdk and every person caller are unchanged.
- `/api/v1/status` (both frames) says `"keys": false` (or `true` with the switch on). Older
  firmware says nothing, which every client reads as off.
- The orb's settings page shows no API keys section unless status says `"keys": true`; Orb
  Manager's Pairing face offers New API key on the same condition.
- The key code and the blob's key records are untouched, so turning the switch on is today's
  behaviour, byte for byte. No orb holds keys today (owner), so v1.9.8 adds no migration and no
  handling for stored keys: with the switch off an owner who stops paying simply stops being
  answered by keys.

## The refusal

| code | status | error |
|---|---|---|
| `keys_off` | 403 | `API keys are not available on this orb` |

Appended after BF §12's `paired_before_owner_change` in every table that mirrors the firmware's
MSGS[] (orb_auth.c, tools/host_auth_test.py, internal/orbauth, main/net/words.en.json).
