# Wake channel bench (slice 2a)

This kit measures the wake channel on a real orb (Bronze) before any Remote or Photos UI is built
(orb-os-net `docs/specs/services-design.md` §5.3, SV15, SV39). The orb holds one long request to the
site, `GET /api/orb/v1/wait`. When the site signals the orb, the orb asks for its work at once. The
question for this bench: can the orb hold that request around the clock, beside the dial and the
radio, without running out of internal memory, losing frames or resetting?

What you need:

- **The firmware**: a bench build of `feat/wake-channel` (gorb-os), flashed on Bronze.
- **The site**: built from `feat/wake-door` (orb-os-net) and running with `ORB_WAKE=on`. Without
  that setting the wait door answers 404 and the orb never holds a wait.
- **A serial capture** of Bronze for the whole run.

The design says to bench against a local dev site on DOCKER-BOY. The steps below work the same on the
beta (`test.theorb.studio`) once it runs `feat/wake-door` with `ORB_WAKE=on`. Pick one and use it for
both runs.

## 1. Before you start

1. **Site setting.** Add `ORB_WAKE=on` to the site's environment and restart it. Two optional
   settings: `ORB_WAIT_HOLD_MS` (default 50000) and `ORB_WAIT_MAX` (default 2000). Leave them at the
   defaults. The beta's Traefik is v3.7, whose entrypoint `readTimeout` defaults to 60 s. A 50 s
   hold stays under it, so do not raise `ORB_WAIT_HOLD_MS` past about 55000.
2. **Find Bronze's orb id.** Run this in the site container (`<site>` is its container name):

       docker exec <site> ./node_modules/.bin/tsx scripts/orb-wake.ts find Bronze

3. **Turn on Bronze's wake-test switch**, with either door:
   - the script: `docker exec <site> ./node_modules/.bin/tsx scripts/orb-wake.ts test <orbId> on`
   - the admin door, signed in as an owner or admin (copy the session cookie from the browser):

         curl -sS -X POST -H 'content-type: application/json' -b '<cookie>' \
           -d '{"on":true}' https://test.theorb.studio/api/admin/orbs/<orbId>/wake-test

   `orb-wake.ts list` shows every orb with the switch on.
4. **On Bronze:** Settings, then STUDIO MODE, then check that the third row reads *reachable
   remotely: on* (on is the default).
5. **Tell the orb.** The orb learns that it may wait from its next session or check-in answer
   (`wait: true`), and remembers it across restarts. Start Studio Mode once from the menu, then leave
   it. Then check the orb's status:

       curl -s "http://<bronze-ip>/api/v1/status?full=1" | python3 -c 'import json,sys; print(json.load(sys.stdin)["wake"])'

   You want `site: true`, `reach: true` and `state: "hold"`, with `waits` going up by one about
   every 50 s.

## 2. The two runs

Do two 24 h runs on Bronze, each with the same face, carousel and apps:

1. **Baseline.** The bench build with *reachable remotely: off*. The minute line still prints, so
   both runs are measured the same way.
2. **Wake.** The same build with *reachable remotely: on* and the wake-test switch on.

In **each** run, include:

- **The notify:** a wake every 10 minutes. Start this on the site and leave it running (Ctrl-C stops
  it):

      docker exec -it <site> ./node_modules/.bin/tsx scripts/orb-wake.ts every 10 <orbId>

  In the baseline run the wakes reach nobody, which is expected.
- **One firmware download:** send a firmware update from the site, so it downloads from Studio Mode.
  The v1.9.11 bench saw about 3.3 KB of internal memory free at the lowest during this download.
- **One theme delivery:** send a design to Bronze from the editor. To have it fetched at once, wake
  the orb by hand: `orb-wake.ts wake <orbId>`. A wake that finds work opens Studio Mode, which
  fetches the design the normal way.
- **The default face for a few hours, and the carousel for an hour**, so both frame rates are in
  the log.

**Serial capture.** Capture the whole run to a file, with timestamps if your tool adds them (the
parser ignores anything before `WAKE1` on a line). For example:

    stty -F /dev/ttyACM0 115200 raw -echo && cat /dev/ttyACM0 | ts '%F %T' > bronze-wake.log

## 3. What to watch

The orb prints one line a minute, and one line for each wake:

    WAKE1 up=3600 on=1 site=1 reach=1 st=hold held_by=0 int=10432 int_min=3312 int_win_min=9800 largest=4096 psram=6123456 waits=70 rt=69 wakes=6 works=6 conns=2 skips=0 errs=0 closes=1 fps=29.8 site_ms=12 work_ms=340
    WAKE1 ev=wake reason=bench site_ms=12 work_ms=340 work=204

| Field | Meaning |
|---|---|
| `st` | `hold` (waiting), `work` (fetching after a wake), `held` (closed for a session, download or install), `later`, `backoff`, `room`, `stopped`, `off` |
| `held_by` | what holds the channel closed: 1 Studio Mode / check-in, 2 a LAN upload or install, 4 an orb job |
| `int` / `int_min` / `int_win_min` | internal heap free now / the lowest since boot / the lowest in this minute |
| `largest`, `psram` | the largest free internal block; PSRAM free |
| `waits` / `rt` | waits sent / answers read (round trips) |
| `wakes` / `works` | wake answers / work fetches answered after them |
| `conns` | connections opened (TLS handshakes); `conns - 1` is the reconnects |
| `skips` | re-opens skipped because the internal heap had no 1.5 KB block |
| `errs` / `closes` | transport failures / closes for a session, download or install |
| `fps` | frames sent to the panel per second over the minute |
| `site_ms` + `work_ms` | the last wake: notify to wait answer (site clock) + wait answer to work answered (orb clock) |

During the run, check that:

- **The orb does not reset.** A reset shows as a boot banner, or `up=` going back.
- **`int_win_min` stays at or above 8192** in quiet minutes, while the channel is holding.
- **`errs` and `conns` stay low.** A few reconnects a day (Wi-Fi, a site restart) are normal. A
  steady climb is not.
- **`skips` stays at or near 0.**
- **The firmware download and the theme delivery work.** `st=held` while they run, then `hold`
  again within a minute of the end.
- **The dial looks the same as the baseline:** no stutter at the 50 s re-asks.

## 4. The numbers

Run the parser on the host:

    python3 tools/wake_bench.py bronze-wake.log --baseline bronze-off.log

It prints the summary and one PASS or FAIL per threshold (SV39), and exits 0 only when every one
passes. Add `--json` to get the numbers for `docs/ops/`.

| Check | Pass |
|---|---|
| Resets | none |
| Idle internal low (minutes with nothing holding the channel) | ≥ 8 KB (8192 B) |
| Lowest internal low (the download's) | not below ~3.3 KB (3300 B), and no worse than the baseline's |
| Frame rate (mean of the minute lines) | within 5 % of the baseline |
| Wake latency p95 (`site_ms + work_ms`) | < 3 s |

Put the two summaries in orb-os-net `docs/ops/` as the design asks. No Remote or Photos UI starts
until the owner has read them.

## 5. When something looks wrong

- **`st=stopped`:** the site answered 404. Check `ORB_WAKE=on`, the wake-test switch, and that the
  orb's session answer said `wait: true` (start Studio Mode once more).
- **`st=off` with `site=0`:** the orb has not heard `wait: true` yet. Start Studio Mode once.
- **`st=later` again and again:** 409 means two waits from one token (a second orb on the same
  token?), 429 means the orb's call budget ran out, 503 means maintenance or a full site. The site's
  log names which.
- **`st=room` and `skips` climbing:** the internal heap had no 1.5 KB block for a new connection.
  Note the time and what was on the dial. That is a finding, not a fault in the kit.
