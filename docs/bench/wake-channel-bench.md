# Wake channel bench (slices 2a and 2b)

This kit measures the wake channel on a real orb (Bronze) before any Remote or Photos UI is built
(orb-os-net `docs/specs/services-design.md` §5.3, SV15, SV39). The orb holds one long request to the
site, `GET /api/orb/v1/wait`. When the site signals the orb, the orb asks for its work at once. The
question for this bench: can the orb hold that request around the clock, beside the dial and the
radio, without running out of internal memory, losing frames or resetting?

Sections 1 to 5 are slice 2a: the channel's cost, over two 24 h runs. Section 6 is slice 2b: seven
runs, and what one press of Send costs the owner (orb-os-net `docs/specs/wake2b-design.md` §7). The
parser and the thresholds are the same for both; 2b reads them one reason word at a time.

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

## 6. Slice 2b: the seven runs, one press of Send at a time

2a asked what the channel costs the orb. 2b asks the question the owner actually waits on: **you
press Send in the browser, and how long until the dial shows it?** (orb-os-net
`docs/specs/wake2b-design.md` §7.) So the kit measures a send, not just a woken orb: the firmware
prints the site's own reason word on every wake line, and `--reason WORD` runs the latency
thresholds over that word alone.

    WAKE1 ev=wake reason=send_theme site_ms=41 work_ms=558 work=204

The words this slice sees, exactly as the site sends them and the firmware echoes them:
`send_theme` (Send on a design) and `send_work` (Send on a work), which are 2b's; `bench`, which is
2a's (§3's own example line, and the wake-test switch's road); and `test`, which the firmware's own
suites carry as a wake's word. A wake the site gave no word for prints as `reason=-`, and the kit
counts it under `""`. Nothing is folded or recased: `Send_Theme` in a log is a second key, not the
first one with a stray shift, and a reason that leaves the grammar the core checks (lowercase
letters, digits, `-`, `_`, at most 32) never reaches the log at all - the orb drops it and wakes
anyway. If you find a word here that is not in the list above, that is a finding for the site, and
the split is what makes it visible.

**Deploy order, once, plainly.** This firmware sends its switch as `reach` in the session body and
the last wake it obeyed as `wake` in the check-in. Against a site that does not carry the `reach`
key yet, its session answers **400** and **Studio Mode will not start** on that orb. That is deploy
order, not a bug: the site goes first, and a mixed fleet - a new orb on an old site - is supposed to
look exactly like that. Meanwhile the dial says what it knows: the STUDIO MODE page's reach row
wears *reachable remotely: on - asleep*, the same word an orb the site has never polled wears.

### 6.1 The instrument, before the orb

None of this needs hardware, and a bench host with nothing but python3 runs all of it:

    python3 tools/wake_bench.py --self-test

It builds a serial log out of strings and runs the parser, the per-reason split and every threshold
over it and over its edge cases: two reasons interleaved, a wake with no word, a wake whose work
fetch never answered (`work_ms=-1`), a `code=` stop line, a last line cut off mid-pair, and a log
with no `WAKE1` at all. It prints `ok` per assertion and exits 0. If it is not green, do not start
the runs below: the numbers you file would be the instrument's, not the orb's.

### 6.2 The seven runs

Capture every run the way §2 says, to its own file. In the commands, `r<n>-*.log` is that run's
capture. Do them in this order - cheap and synthetic first, the claim next, the two cases that
owe a word rather than a number last.

**0 - the instrument, on the synthetic log.** Asserts `send_theme`. Nothing to change on the orb or
the site.

    python3 tools/wake_bench.py --self-test --emit /tmp/wake2b-selftest.log
    python3 tools/wake_bench.py /tmp/wake2b-selftest.log --reason send_theme --json

The second command is the one you will run on the orb's log, run against a log nobody captured: it
prints the reason's `n`, the p95 check line and the sample-count check. Fill row `0 self-test`
before you flash anything - its `build` cell is this kit, not a firmware build. An unfinished run 0
means the six rows after it are unfalsifiable.

**1 - send_theme: the claim.** Asserts `send_theme`, and with it `n >= 8`. Setting: *reachable
remotely: on*, Studio Mode **closed** on the orb (a held channel answers nothing - run 5 is that
run), the site carrying the `reach` key and `ORB_WAKE=on`, the wake-test switch on for Bronze.
Press Send on the design in the editor **eight times or more**, at least a minute apart, changing
one small thing each time so the site has something to deliver.

    python3 tools/wake_bench.py r1-send-theme.log --reason send_theme --json

Row `1 send_theme`. Eight is the slice's, not 2a's: two samples that came back in 200 ms are not a
run, and the kit refuses to call them one. The number the design's claim lives on is this row's p95.

**2 - send_work: the other delivery.** Asserts `send_work`. Same setting, and a work to send - a
photo in the site's library for this orb. Eight sends or more, a minute apart, the same face on the
dial.

    python3 tools/wake_bench.py r2-send-work.log --reason send_work --json

Row `2 send_work`. The sample floor is `send_theme`'s alone: this row asserts the p95 and reports
its `n`, and the run sheet's own judgement of a thin `n` is yours, written in the date cell.

**3 - the storm, and the one-fetch rule.** Asserts `send_theme`, and asserts something about it that
the p95 alone cannot: that five sends are not five fetches (orb-os-net `services-design.md` §5.3,
§5.5). Same setting as run 1. Press Send five times in about ten seconds - the same design, five
small changes, queued as they come.

    python3 tools/wake_bench.py r3-storm.log --reason send_theme --json
    grep -c 'WAKE1 ev=wake' r3-storm.log
    grep -n 'WAKE1 up=' r3-storm.log | tail -1        # the minute line's wakes= and works= across the storm

Row `3 storm`, whose `n` is the number of wake lines the storm printed. One fetch for five sends is
the rule holding; five fetches of a queue that was empty four times is the rule broken, and the
dial redrawing five times in two seconds is what the owner would have felt. Record which it was in
the date cell, and take the p95 anyway - it is what the last of the five cost.

**4 - no reason: 2a's recipe, on the 2b build.** Asserts `""`, the empty word, and it is the
regression run: the site's test wake carries no reason, so the firmware prints `reason=-` and the
kit files it under `""`.

    docker exec -it <site> ./node_modules/.bin/tsx scripts/orb-wake.ts wake <orbId>   # eight times, a minute apart
    python3 tools/wake_bench.py r4-bare-wake.log --reason '' --json
    python3 tools/wake_bench.py r4-bare-wake.log --baseline bronze-off.log             # 2a's command, unchanged

Row `4 no reason`. The second command is how this slice proves it changed nothing: its pooled
`n`, `p50`, `p95` and `max` must read exactly as the 2a verdict's do for the same build of the
channel - the split adds keys, it does not move a pooled number.

**5 - held: a send while Studio Mode has the channel.** Asserts `send_theme`, and expects `n: 0`.
Setting: open Studio Mode on the orb and leave it open; the row reads *leave Studio Mode (14:xx
left)*. Press Send twice, a minute apart, then close Studio Mode and wait one minute.

    python3 tools/wake_bench.py r5-held.log --reason send_theme --json

Row `5 held`. Expect no wake line at all and a FAIL on the p95 with `n: 0` - the channel is closed
for a session (`st=held`, `held_by=1`), and the kit will not invent a number for a wake that never
happened. The design lands anyway, on Studio Mode's own 15 s poll. That is 2a's finding, and this
row is where 2b writes it down: **a send is not the only road to the dial, so a fast p95 on a closed
channel is not a fast dial.** Leave p50/p95/max empty and write `n 0` and what you saw.

**6 - not covered: the standing refusal.** Asserts no word reached the log as a wake; the word this
run owes is in a stop line. Setting: an orb the plan does not cover (on the beta, an account whose
plan does not include it) - nothing to change on the orb. Leave it five minutes, then read the dial
and the capture.

    grep -n 'WAKE1 ev=stop' r6-not-covered.log
    python3 tools/wake_bench.py r6-not-covered.log --reason send_theme --json   # fails by design

Row `6 not covered`. You want `WAKE1 ev=stop code=not_covered` in the log and *reachable remotely:
not covered by your plan* on the STUDIO MODE page, and outranking *asleep* even on an orb that has
not polled in an hour. The `--reason` run fails, and that is the pass: no wake, no latency. Write
`n 0` and the word.

### 6.3 The results table

| run | n | p50 | p95 | max | build | floor | date |
|---|---|---|---|---|---|---|---|
| 0 self-test | | | | | | | |
| 1 send_theme | | | | | | | |
| 2 send_work | | | | | | | |
| 3 storm | | | | | | | |
| 4 no reason | | | | | | | |
| 5 held | | | | | | | |
| 6 not covered | | | | | | | |

`n`, `p50`, `p95`, `max` are the four numbers the `--reason` run prints, in ms (`n` counts answered
wakes of that one reason). `build` is the firmware on the orb: `version.txt` beside the tree it was
flashed from. `floor` is that run's lowest internal low in bytes - the `lowest %s B` the parser
prints - which is what a send costs beside what a download costs, and the reason rows 1 to 3 are
worth more than a stopwatch. `date` is the day you stood at the bench, and where a row's reading is
a word rather than a number, the word goes here.

**Every cell above is empty, and an unfilled table is an unfinished slice.** No Remote or Photos UI
starts on 2b's numbers until a human has read them off this table.

### 6.4 What the flags do, and what they do not touch

- `summary()` reports `wake_latency_by_reason` next to the pooled `wake_latency_ms`, each entry the
  same `{n, p50, p95, max}`; `wakes_without_work_by_reason` names which reason lost its work answer.
- `--reason WORD` restricts the latency thresholds and the `--json` latency views to that word. The
  reset, memory and fps checks are still the whole run's, and the pooled `wake_latency_ms` field
  keeps its place in the JSON so 2a's readers read a number where they always read one - it says the
  run it names.
- One threshold is new: `send_theme` at n >= 8 (`SEND_THEME_MIN_N`). With `--reason` and no
  `--baseline`, the fps check reports SKIP, not FAIL: a send run is minutes long and the frame rate
  is 2a's 24 h pair's, so give `--baseline` if you want the comparison - it works as 2a used it.
- SV39's memory and fps thresholds are where 2a left them. This slice measures itself against them
  and does not get to move them.
