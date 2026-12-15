# NDS reports for another office: how they work and how to build them

Written 12/15/2026 for a Claude session on Carlos Hidalgo's laptop that is setting these reports up for another NDS office. Carlos's office gets them every morning. The other office already has a LucyECO computer, which Carlos calls "the relay".

This file is public. There are no passwords or customer names in it, and none should go in the repo.

## 1. Which machine does what

Carlos wants to talk to Claude on his laptop and have everything else run on other machines.

| Machine | Its part |
|---|---|
| Carlos's laptop | The chat, code changes, and making the new spreadsheet. Nothing scheduled runs here: it sleeps when the lid is shut |
| A Lucy (Lucy 1) | Every day: downloads Tableau, draws the reports, updates the spreadsheet, posts to Slack |
| The office's LucyECO computer | Reads that office's SaraPlus, because only that computer is signed in to it, and hands the numbers over through the relay |

The LucyECO computer can't update a spreadsheet or post to Slack by itself. It has no Google or Slack key, on purpose: the office's computer reads, and our side does the rest. It also never gets a copy of this repo (`automations/icd_alerts/package.py` says why). So "through the relay" means their computer reads and a Lucy finishes the job.

Six of the seven reports don't need their computer at all.

## 2. The reports

The numbers are the ones in Carlos's request. His number 1 was blank, so ask him what it was.

| # | Report | What it shows | Where the numbers come from | For another office |
|---|---|---|---|---|
| 2 | NDS Activation Rate by Rep | Lines activated out of lines sold, per rep, for sales 0-30 and 31-60 days old | Tableau order log | Ready |
| 3 | NDS Activation Rate by Week Ending (SaraPlus) | The same rate for each of the last 6 sales weeks, per rep, newest week on the left | That office's SaraPlus | Only the drawing is ready. Do this one last (section 7) |
| 4 | NDS Activation Rate by Week Ending (Tableau) | The same board from Tableau | Tableau order log | Ready |
| 5 | NDS Customer Churn | Disconnects, activations, pending and churn by product, the payout tiers, and every disconnected account with the day it falls off | Tableau order log | Ready, as a picture. Carlos's own is a Google Sheet tab |
| 6 | NDS Churn by Rep | Disconnects out of activations per rep: Non-BYOD, BYOD, Internet Air | Tableau order log | Ready, without Carlos's "national average" row (section 8) |
| 7 | Owners: Activation Rate by Week Ending | One row per owner, last 6 weeks | Tableau order log | Lucy 1 already makes it every morning |
| 8 | Owners: Wireless Churn | One row per owner: 0-30, 30, 60 and 90 day churn | Smart Circle's Churn Rates view | Lucy 1 already makes it every morning |

"Ready" means `automations/nds_metrics/office_boards.py` draws it for any owner with one command. It posts nothing and writes no Google Sheet. It was tested on 12/15: on Lucy 1 for one office, with the order log from 12/14, and on this laptop for all 66 NDS offices, with one from 11/15. The live download is untested, because Tableau was down that day.

## 3. Ask Carlos first, all in one message

1. The office owner's first and last name, as Tableau spells them.
2. The Slack channel. Lucy has to be in it.
3. What goes on the new spreadsheet, and who should see it.
4. The tiers on that office's latest Churn Notice, the monthly email from Smart Circle. They look like "3-3" and "4-3", Non-BYOD first. They set the dollars on the payout charts.
5. Which owners go on reports 7 and 8.
6. What time each morning.
7. What report 1 was.

Then check that the office doesn't already get some of this. Look for the owner in `automations/office_metrics/onboarded_offices.json` (`"campaign": "nds_d2d"`). Those offices already get Wireless Churn and Activation Rate by Rep in their own channel every morning, in a different layout. If the owner is there, tell Carlos before you build a second copy.

## 4. Make the pictures on Lucy 1

Work in your own copy of the code. `~/recruiting-report` is an old checkout that other jobs use, so never commit or pull there:

```bash
cd ~/recruiting-report && git fetch -q origin main && git worktree add --detach ~/nds-office-work origin/main
```

Lucy 1 is the right machine because its Tableau login sees every NDS office. You send it work by adding a row to its queue, and it answers on the same row. Save this as `~/scratch/send.py`:

```python
import sys, time
from automations.day_orchestrator import mini_control as mc
lucy, action, args = sys.argv[1:4]
ws = mc._open(False, lucy, legacy=False)
ws.append_row([mc._now_tz(), action, args, "Claude (laptop)", "queued", "", ""], value_input_option="RAW")
n = len(ws.col_values(1))
while True:
    time.sleep(15)
    row = (ws.row_values(n) + [""] * 7)[:7]
    if row[4] in ("done", "failed"):
        print(row[4], "|", row[5])
        break
```

Then, for the office's four main pictures:

```bash
cd ~/nds-office-work && PYTHONPATH=$PWD ~/recruiting-report/.venv/bin/python ~/scratch/send.py "Lucy 1" rerun 'nds_office_boards --owner "First Last" --check'
```

Lucy 1 runs one job at a time, so a busy morning can hold it up. Don't use `mini_control --enqueue` from this laptop: it opens an old, slow workbook first and hangs. `docs/operating-lucy2.md` explains the queue's other actions, such as `update` and `logtail`.

- `--check` compares the office's 0-30 day churn with Smart Circle's own view. On `MISMATCH`, post nothing until you know why.
- `--tiers 3-3,4-3` adds the payout charts. They are left out until you have that office's own tiers.
- If the owner isn't on the export, the error lists the owners who are.
- `--from-file output/nds_metrics/nds_orderlog_2026-12-14.csv --today 2026-12-14` uses a day Lucy 1 already downloaded. Use this while Tableau is down (it was down all day on 12/15).

The pictures land on Lucy 1 in `output/nds_office/first_last/`. To show Carlos one, bring it back here and put it in the chat, never in Slack:

```bash
cd ~/nds-office-work && PYTHONPATH=$PWD ~/recruiting-report/.venv/bin/python ~/scratch/send.py "Lucy 1" rerun "preview_tab output/nds_office/first_last/customer_churn.png"
```

```bash
cd ~/nds-office-work && PYTHONPATH=$PWD ~/recruiting-report/.venv/bin/python -c 'from automations.shared import preview_tab as p; n, b = p.read(); open(n, "wb").write(b); print(n)'
```

## 5. The daily run, the spreadsheet and Slack

Don't post, share or schedule anything until Carlos has seen it and said go.

**Code changes:** commit in your own copy, `git push origin HEAD:main`, then queue `update` on that Lucy. Other sessions push to the same repo all day, so pull with rebase first.

**The daily job** is a small module of its own that draws the pictures, updates the sheet and posts. Lucy 1 already downloads the order log by about 6:00 am Central for Carlos's reports, so read that day's file (`--from-file`) instead of signing in to Tableau again. Schedule it with an entry in `day_orchestrator/schedule_config.json`. `owner_weeks_pdf` is a good one to copy.

**Slack:** post with `shared/slack_metrics_post.py`, as replies in one thread a day, about 3 seconds apart so they land in order. Save what was posted each day, so a rerun can't post twice. If one report fails, post the others and say what is missing. Never post a blank or old picture.

**The spreadsheet:** make it from the laptop. The Lucy that updates it needs to be an editor on it. Each Lucy writes as the Google account listed for it in `shared/fleet.py` (`google_account`), and Lucy 1's is different from the others. Sharing is Carlos's call, so ask him. Then have that Lucy write one test cell before you build on it.

**Reports 7 and 8:** don't rebuild them. `deploy/owner_tables_dm.sh` on Lucy 1 makes both at 9:00 am every day. Add the new channel as another place to post, and leave Carlos's own posts as they are.

## 6. How each report counts

**One download feeds reports 2, 4, 5, 6 and 7.** It's the NDS order log in Tableau (workbook `NDS-SNRES-ATT-OOFWorkbook`, view `ORDERLOG`), 60 days of orders, every NDS office in one file. Every line appears twice, once per measure, so the code keeps only the "Unit Count" rows.

**Activated** means AT&T posted the line (`DTR Status` is Posted), or it disconnected later (it was active first), or SaraPlus shows it Active and AT&T hasn't posted it yet (`spe.Status`). Canceled lines still count as sold.

**Report 2, by rep.** Goes by sale date. Counts phones, Internet Air and Internet. Tablets, watches and upgrades are left out. Green is 75% and up for 0-30 days, 80% and up for 31-60. Yellow is 65% and 70%.

**Reports 3, 4 and 7, by week.** Weeks run Monday to Sunday by sale date. They count every wireless line, tablets and upgrades included, so they won't match report 2 exactly. The week in progress has a `*`.

**Report 5, customer churn.** Goes by activation date, last 30 days. Churn is disconnected out of activated. BYOD is decided by the phone on the line, the way Smart Circle does it (`nds_churn/compute.py`, `is_byod`). "Days left" is when a disconnect ages out of the 30-day window. A row is red when the line disconnected in the last 7 days. Customers' names are on this one, so it only goes to that office's own channel.

**Report 6, churn by rep.** The same rules as report 5, so each table's total equals the matching row there. Worst churn first. Green is under 4%, yellow under 6%.

**Report 8, owners' churn.** These are Smart Circle's numbers, not ours: the `CHURNRATES` view, pulled three times (all phones, Non-BYOD, BYOD). All three pulls have to be taken together, or the columns stop adding up. There is no Internet Air on it.

The files: `nds_metrics/run.py` (2 and 6), `nds_metrics/activation_by_week.py` (3 and 4), `nds_churn/` (5), `nds_metrics/owner_weeks.py` (7), `nds_metrics/owner_churn.py` (8). The comments say why each rule is what it is.

## 7. Report 3: their SaraPlus, through the relay

Do this last, and only with Carlos's OK and Megan's, who runs LucyECO. It changes the program on **every** office's computer, and those computers run live sales alerts. Until then, report 4 is close: it already counts lines SaraPlus shows Active.

How it fits together:

1. **A new job for the office's computer.** A Lucy puts a job on the relay's "Office Jobs" list, that one office's computer picks it up, does it with its own login, and answers. Copy how `bg_services` works: `work()` in `icd_alerts/office_jobs.py`, and the Lucy side in `online_presence/relay.py`. A new kind of job also has to be added to `OJ_KINDS` in the relay's own script (`resources/icd-alerts-relay.gs`) and that script redeployed.
2. **What the job reads.** SaraPlus, Reporting Hub, Wireless Dashboard: one row per phone line. Sign in with `_heal_and_login()` from `icd_alerts/sara_read.py`, which uses the browser SaraPlus already trusts. Never delete or reset that browser's profile. The page steps are in `_pull_window()` and `parse()` in `nds_metrics/wireless_pull.py`.
3. **How far back.** 50 days, 10 days at a time. The page shows 100 orders at most, so a longer window silently loses orders. Carlos's own pull goes back 31 days, which cuts his oldest week short.
4. **What it sends.** Five columns: `Order, Rep, Order Date, Line, Line Status`. Scramble the order number the same way every day. No customer names, phones or addresses leave the office's computer. The answer has to fit in one sheet cell (50,000 characters), so compress it.
5. **On the Lucy.** Save each day's answer as `sara_lines_2026-12-16.csv` in one folder and add `--sara-files FOLDER` to the command in section 4. Keep every day's file: a line that went active and was canceled later is only known from the day it read Active.

To ship it: add the new file to `AGENT_FILES` in `icd_alerts/package.py`, rebuild `agent_files.txt`, and raise the release number in **both** `agent_release.txt` and line 3 of `agent_files.txt`. If only one changes, no computer updates and nothing says so. Run all the `icd_alerts` tests, release outside selling hours, and check it landed with `python -m automations.icd_alerts.fleet_release`.

## 8. Traps that already cost us time

- **A download that "worked" can be a web page.** When Tableau is down it returns its sign-in page with status 200. The code checks that the first line is a real header. Keep that check.
- **Find columns by name, never by position.** Smart Circle renamed and moved columns on 12/1/2026. `shared/order_log_columns.py` puts the old names back.
- **Names don't always match.** The export says "JUAN IGNACIO LUCIO" for Juan Lucio and "ZAID ARABYAT" for Zaid Arabiyat.
- **Carlos's builders drop other people's reps.** `load_crew()` in `nds_metrics/run.py` keeps only his roster, and several titles say "Carlos's crew". Use `office_boards.py`, which keeps everyone in the office.
- **The payout tiers in `nds_churn/comp.py` are Carlos's.** That's why the dollar charts need `--tiers`.
- **"National average" depends on the login.** It only averages the offices that login can see. On Lucy 2 that was 4 offices on 12/14.
- **AT&T's posting can run late.** It froze from 12/4 to 12/10 for every office. That's why SaraPlus's status is read too.
- **`rerun nds_metrics` always posts to Carlos's thread.** Never use it to test.

## 9. How Carlos's own run works

For reference. Don't change these for the new office.

| What | Where and when | Code |
|---|---|---|
| SaraPlus pulls, the churn tab, then reports 2 to 6 | Lucy 2, from 6:00 am Central every day | `nds_metrics/wireless_pull.py`, `nds_churn/run.py`, `nds_metrics/run.py` |
| Reports 7 and 8 | Lucy 1, 9:00 am every day | `deploy/owner_tables_dm.sh`, `nds_metrics/probe.py` |
| The other NDS offices' morning reports | Lucy 1 and Lucy 4 | `office_metrics/runner.py`, `office_metrics/onboarded_offices.json` |

Code paths in this guide are under `automations/` unless they start with `deploy/`, `docs/` or `resources/`. Tests: `python -m unittest automations.nds_metrics.test_office_boards`.
