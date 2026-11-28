# v1.9.8: the dial's pace, the site's half (orb-os-net)

Owner, 2026-11-28: "Modern" was baked for a 12/s beat sweep, the orb stepped it down to 8 fps
(`RUNG 12->8`, measured floor 9), and nothing told the person. v1.9.8's firmware knows both numbers
(`orb_sched_pace()`, `main/gfx/orb_sched.c`) and the editor now quotes the rate the orb holds
(`budget()` in `apps/clock/editor/clock-logic.js`, pinned by `headless-pace.test.js`). This is the
part the site builds so it can say "runs at 8 fps" beside a design that asks for 12.

## Where the orb says it

1. **LAN, always (v1.9.8 and later):** `GET /api/v1/status?full=1` carries

       "pace":{"asks":12,"runs":8,"floor":9}

   `asks`: the rung the live theme's frame asks pick with no measured floor (what the bake asked
   for); `runs`: the rung the scheduler runs now; `floor`: the measured floor the last rung move
   answered. All three are integers, 0 before the first theme's asks are read (nothing to say yet).
   Orb Manager reads this one.

2. **To the site, the report (`POST /api/orb/v1/report`):** a report that carries `holds` can carry,
   just before `holds`,

       "pace":{"app":"clock","asks":12,"runs":8}

   - `app`: the slug of the app on the glass (the orb's slug grammar, as `app.slug`).
   - `asks`, `runs`: integers 1..60. The orb never sends 0: no known pace means no key.
   - No `floor` (diagnostic, LAN only).
   - Sent only by a firmware built with `CONFIG_ORB_STUDIO_REPORT_PACE=y`. It is **off (n)** in
     v1.9.8 because `parseReportBody()` (`src/lib/orb-delivery.ts`) refuses any key outside its
     `onlyKeys` list, and a refused report costs the whole report (holds included).

## What the site builds

- `parseReportBody()`: add `"pace"` to the report's `onlyKeys`; parse it as an object with
  `onlyKeys(["app","asks","runs"])`, `app` through the same slug check `asApp` uses, `asks` and
  `runs` through `asInt(.., 1, 60)`. Out of grammar is a 400, like every other field. Optional key:
  absent means "unknown", never "0 fps".
- `ReportBody.pace?: { app: string; asks: number; runs: number }`.
- Store the latest per orb (one row or columns on the orb: `paceApp`, `paceAsks`, `paceRuns`,
  `paceAt`), overwritten by each report that carries it. No history needed.
- Show it on the orb's page beside the app on the glass when `runs < asks`:
  "Runs at 8 fps (asks 12)". Equal rates say nothing. A pace older than the orb's last delivery of
  a different app is stale: hide it.
- Words in the site's word files (every word in word files).

## Turning it on

Once the site's reader takes `pace` and is live, the firmware flips `CONFIG_ORB_STUDIO_REPORT_PACE`
to `y` (one Kconfig default, `main/Kconfig`); `host_studio_test.py` pins today's default n and the
body's shape, and its check moves with that flip. An older site never sees the key from v1.9.8.
