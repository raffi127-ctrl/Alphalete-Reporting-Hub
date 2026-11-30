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

## Run it

```bash
.venv/bin/python -m automations.ad_ledger.run                     # daily: last 3 days + any missed day
.venv/bin/python -m automations.ad_ledger.run --from 2026-10-01   # backfill
.venv/bin/python -m automations.ad_ledger.run --sheet-only        # rewrite the tabs from the local file
.venv/bin/python -m unittest automations.ad_ledger.test_parse
```

Scheduled on the office Mac by `deploy/com.alphalete.carlos-ad-ledger.plist`
(6:15am, 2:15pm and 9:15pm — clear of the 5am / 1pm Octo run) through `deploy/ad_ledger.sh`.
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
