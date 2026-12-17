# Ad Ledger — every Indeed posting, tracked on its own

**What it is.** One permanent record per Indeed posting for office 11580
(Carlos), plus that posting's numbers for every day it ran. Written to two
tabs of the **Vantura Master Sales Board** workbook (Carlos, 2026-11-29: "where I do
everything else"): **Ad Ledger** (one row per posting) and **Ad Daily**
(one row per posting per day).

**Why (2026-11-29).** The Ad Sales Board matched an ad by title + city. A
close-and-repost wore the old ad's row, last week's numbers changed when this
week's ad went up, weeks older than two went blank, and cost was a guess:
daily budget × days live − billing-hold days. Checked against Indeed that
night, the guess was 17–25% low on the three biggest ads (Indeed kept charging
close to the full budget across the hold days).

**Where the numbers come from.** Indeed itself, read through each account's
Octo profile on the office computer:

| Page | What is read |
|---|---|
| Jobs list (open + paused + closed) | the posting's Indeed id, title, zip, date posted, status, plan, daily budget, applicants |
| Analytics → Jobs and campaigns | per posting, for any date range: impressions, clicks, apply starts, applies, **spend** |

The jobs list also shows a "$ total" per ad. It is **month-to-date** (the job
page labels it "November 1 – Today"), so it is never used.

**A repost is a new posting.** Indeed gives it a new id and a new posted date;
the ledger key is `title|zip|posted date|account`, so versions never share a row
(and neither do two accounts that post the same ad on the same day). An
ad that is paused, held for billing, or closed and reopened keeps its id: the
days it was dark simply show $0 and no applies — nothing has to be subtracted.

**Funnel columns** (sent to call list → 2nd round → training booked) are
joined from `SL History`, the daily Source Report snapshot `since_live.py`
keeps. A replaced version's funnel stops the day before its repost (the
*Funnel As Of* column says which day).

## The score

`Score` (second column of **Ad Scorecard**) is
what the ad costs to get one new start to show up: spend ÷ (applies × the
chance an applicant becomes a new start who shows). The chance is the ad's
rate at each of the seven funnel steps (call list → 1st booked → 1st showed →
2nd booked → 2nd showed → new start booked → new start showed) multiplied
together, each step steadied with 10 applicants at the office's pooled rate
so one lucky hire cannot put a small ad on top. Views, clicks and started
applications are already inside the spend. Lower is better. An ad is scored
once it has 20 applies and is 7 days old.

`2nd Round Score` (last column of **Ad Ledger**, third column of **Ad
Scorecard**; Carlos 2026-11-30) is the same math stopped at the fourth step:
what the ad costs to get one second round BOOKED. It rests on far more people
than the Score and moves weeks sooner, so it is the early read on a newer ad.
New ledger columns always go at the END -- the tracker and the scorecard read
'Ad Ledger' by column number.

## The bridge between the two workbooks (`mirror.py`)

Carlos's tracker (`carlos' live ads`) and his Ad Sales Board live in the
Vantura workbook; the jobs that feed and read them still work in the
recruiting hub. Hub → Vantura is live (`IFERROR(IMPORTRANGE(...), '<tab> (sync)')`
in `Ad Sales Data`, `SL Funnel`, `Billing Holds`). Vantura → hub is a plain
copy of the tracker every 2 minutes (`com.alphalete.carlos-ad-mirror`), because
a formula still loading at 5am is how a job reads an empty tracker. The same
job refills the `(sync)` fallback copies. Un-flip: clear the tracker's hidden
cell Q1 (`home: vantura`).

`Ad Sales Data` has a second lock (2026-12-03). Twice that day the import came
back with no error but with columns G onward blank, header included, while the
hub tab was complete (about 9:17 to 9:20 and 12:36 to 12:49): every Ad Pull on
the tracker read 0 and `IFERROR` had nothing to catch. The formula now shows
the live import only when its header says `Pull` in column G and that column
holds at least one number; otherwise it shows the `(sync)` copy. Why the import
arrives half-empty is not known. The formula as it was before the change:
same LET, ending `HSTACK(...)` with no `IF` around it.

And a third (2026-12-07): the import can go stale with no error and no blank
column. The hub answered slowly all day (500s, timed-out reads), the import
stopped refreshing, and Carlos's board sat on that morning's pull, 5, until
3:55 PM while the hub and the `(sync)` copy both held 83. No formula can see
that, so the mirror does. Each pass it compares the live tab with the rows it
just copied (ad title, city, Pull, To Call List, week). Three passes in a row
that differ, about six minutes, and it re-fetches the import by moving the
three hub ranges to the next set in `FEED_RANGES`: the same rows 1 to 20000, a
new range string, which is what makes Sheets fetch again. One pass that
differs is normal (the hub was written a moment ago). Log lines start `feed:`
in `output/logs/ad_mirror.log`; the count lives in
`output/ad_ledger/feed_watch.json`. A formula that is not in one of the known
shapes is left alone and the log says so.

## Run it

```bash
.venv/bin/python -m automations.ad_ledger.run                     # daily: last 3 days + any missed day
.venv/bin/python -m automations.ad_ledger.run --from 2026-10-01   # backfill
.venv/bin/python -m automations.ad_ledger.run --sheet-only        # rewrite the tabs from the local file
.venv/bin/python -m unittest automations.ad_ledger.test_parse
```

Scheduled on the office Mac by `deploy/com.alphalete.carlos-ad-ledger.plist`
(4:00am and 9:00pm — see "One sweep" below) through `deploy/ad_ledger.sh`.
About 20–40 seconds per account. Local copy of everything read:
`output/ad_ledger/office_11580.json` — a Google outage loses nothing, and
`--sheet-only` writes it up later.

## Rules it keeps

Read-only on Indeed. Never clicks a verify wall (waits, then skips the
account). Never downloads — so never the report's Export button. Types nothing
but two dates. Shares the Octo run's lock, so the two never open one profile
at once. A profile open on another computer is skipped, never stopped; the
next run reads the days it missed. No email address, applicant name or phone
number is read into a row, a log or a tracked file.

## Applicants that never reach ApplicantStream (2026-12-01)

`intake_watch.py` -- Carlos: "can you send a message to Maddie Buck and I on
Slack together when something like this happens", after Hawk's 'AT&T Sales
Representative' (Dallas 75211) took 21 applicants on Indeed and ApplicantStream
got none.

* Per open ad on the newest block of his tracker it compares Indeed's side
  ('Ad Ledger' applicants, 'Ad Daily' applies per day) with ApplicantStream's
  side (the tracker's Ad Pull, the per-day pull in 'Ad Sales Data' AC..AI).
* **never**: 5+ applicants on Indeed, ad 3+ hours old, pull 0.
  **stopped**: 5+ applies on Indeed yesterday, pull 0 yesterday and 0 today.
* **Lucy says it, in one group message with Carlos and Maddie Buck** (Carlos,
  an hour after the first cut posted from his own Slack to a second, unused
  "Maddie Buck" account: "wrong maddie. and i dont want it coming from me. i
  want it from you in a group message like you send to megan eve and i"). It
  is the last step of `deploy/ad_sales_board_carlos.sh` on Lucy 2 (every 30
  min, 7:05am-9:35pm), `--send`; nothing goes out before 8am. An ad is said
  once when first seen, once each following day while still broken, and once
  when it comes back or is closed. Maddie's id is `PEOPLE` in the module --
  there are two Slack accounts with her name and a name search finds the
  silent one.
* Not judged: an ad that is not on the ledger yet (posted since the last
  ledger run, or its Octo profile is open on another computer), an Indeed read
  over 18 hours old, a tracker whose Ad Pull column is still loading.
* State: `output/ad_ledger/intake_watch.json` on Lucy 2. Tests: `test_intake_watch.py`.
* On this Mac (no Slack sign-in) run it with no flag: it prints what it would say.

## One sweep, billing included (2026-12-01; 4am and 9pm only since 2026-12-17)

**Since 2026-12-17 his accounts are opened at 4:00 and 21:00 and at no other
time.** Carlos: "moving forward lets do 4:00am and 9:00PM. lets stop the number
look up. it can do it 4 and 9 if needed". `octo_lookup.SWEEP_ONLY_OFFICES` keeps
every slot of the Octo run (1:20 / 2:20 / 3:20, 5:00, 15:30) shut for his office;
the sweep does the phone lookups in its own opening. A sweep that fails is not
made up for by a slot: the next sweep is. What follows is how it got here.

Carlos, told his accounts were opened five times a day (the Octo run's billing
check at 5am and 1pm, this ledger at 6:15, 2:15 and 9:15): "why so often? lets
do once at 4am, once at 12pm, and then 7pm". The next day (2026-12-02): "lets
move the 12pm to 230pm and the 7pm to 8pm".

* launchd `com.alphalete.carlos-ad-ledger` fires at **4:00 and 21:00**
  and runs `run --billing`.
* `--billing` reads each account's billing in the SAME opening the ledger
  uses: `octo_lookup.billing_on(ctx, ...)` is the Octo run's own read (All
  Jobs page scan, screenshot, the account's billing mail), split out of
  `check_billing` so it can run on a context somebody else holds. It runs
  first, on its own tab, so a ledger read that fails does not cost the check.
* The sweep files the same `probe-octo-lookup` tally the Octo run files
  (`billing_summary`, `ran.by = "ad_ledger"`), so Lucy 1's `billing_holds`,
  the 'Billing Holds' tab and the Slack notes are unchanged.
* Then `octo_lookup.mark_billing_swept()`. The office agent's own slots
  (`octo_lookup.SLOTS`: 5:00-7:00 and 15:30-17:30) are the fallback: a slot
  that starts within `BILLING_FRESH_H` (3) hours of a whole sweep skips the
  billing -- 5am keeps its phone lookups (which only open an account with a
  name to find), 3:30pm opens nothing. No sweep, or a partial one
  (`--accounts`, or more than 3 accounts unread), and the slots do the billing
  check exactly as before.
* An account open on another computer does not make a sweep partial
  (`run.whole_sweep`, 2026-12-03): the agent's slot would skip it too, so
  reopening every other account an hour later buys nothing. Only accounts this
  computer could have opened and did not read count toward the 3.
* An account signed out of Indeed is filed `signed out`, never `ok`
  (`octo_lookup.billing_on`, 2026-12-06). Its All Jobs tab lands on Indeed's
  sign-in page, which has no payment alert on it, so 16 signed-out accounts
  were each filed `ok` for two sweeps -- and an `ok` closes an open hold on
  Lucy 1. `signed out` neither opens nor closes a hold, is not counted as
  read, and (like an account open elsewhere) does not make the sweep partial:
  the agent's slot would meet the same sign-in page. Signing back in is the
  owner's to do; nothing here types a password.
* **Move a sweep and you move its slot.** Each slot has to open AFTER its
  sweep ends (the sweep is capped at 50 minutes) and within `BILLING_FRESH_H`
  of it. The afternoon slot was 1pm while the sweep was at noon; left there
  with the sweep at 2:30pm it would have read the billing itself at 1pm and
  the accounts would have been opened four times a day.
  `test_billing_sweep.test_every_slot_opens_after_its_sweep_and_inside_the_fresh_window`
  reads the plist and fails if the two drift apart.
* The slot times live in agent code, so a change to them reaches the office
  computer with the next agent release; the sweep times are this Mac's launchd
  and change the moment the plist is reloaded. `mark_billing_swept` also
  stamps the afternoon slot done in the agent's own state (`last_day_pm`),
  which every release understands.
* `--no-report` reads and prints, files nothing (how it was tried on one
  account before the schedule moved). Tests: `test_billing_sweep.py`.

## The phone lookups ride the same opening (2026-12-02)

Carlos: "why don't you see what indeed account the ad came from and go
straight to the octobrowser account to grab the phone number?" ... "check it
at the new times". Until now the numbers were looked up once, at 5am, off
yesterday's list, so anyone the day's walks flagged "no number" waited a day
(7 of the 10 on the 12/2 noon to-do list had been flagged after 5am).

* Every sweep now reads the walk's newest flagged list (`octo_lookup.wanted`,
  less anyone already found this week) from the WALK's folder
  (`walk_out_dir()`: `~/.lucy-reports/app/output`, not this clone's), puts
  each person under the Octo profile of the account they applied through,
  opens those accounts first, and on each reads the numbers off Indeed's Call
  pop-up (`octo_lookup.lookup_names_on`, the 5am run's own steps on the
  context the sweep already holds) -- after the billing read, before the
  ledger read.
* Found numbers merge into that folder's `phone-lookups.csv`; the next walk
  types them in and clicks Send to AI. Same rules: never removes anyone, a
  +52 is saved but never typed.
* The tally it files (`probe-octo-lookup`, `ran.by = "ad_ledger"`) now carries
  found / missing / listed like the 5am row. An account open on another
  computer leaves its people "account in use" for the next sweep.
* So the lookups run at whatever times the sweep runs. `--no-lookups` turns
  them off for one run; a backfill (`--from`) never looks anyone up;
  `--no-report` reads but writes no CSV. (The 5am Octo slot looked up too until 2026-12-17.)
* Tests: `test_billing_sweep.Lookups`.

## The live-ads picture, on request (`live_ads_post.py`)

Carlos, 2026-12-03: a screenshot of every live ad (city, daily budget, account)
and of the accounts with nothing live, sent to him and Maddie Buck by Lucy, not
from his own Slack. This Mac holds no Slack token, so the request is one dated
line in `live_ads_post_request.txt`; Lucy 2's 30-minute board pass pulls the
repo and `intake_watch --send` calls `live_ads_post.deliver_if_asked()`. One
send per line, at most two tries, never for a line over a day old. Preview here:
`python -m automations.ad_ledger.live_ads_post` (writes the PNG, prints the
caption, sends nothing). Log lines start `live ads picture:` in
`output/logs/ad_sales_board_carlos_YYYYMMDD.log` on Lucy 2.
