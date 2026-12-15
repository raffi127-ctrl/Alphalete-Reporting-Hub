# NDS reports for another office: how they work and how to build them

Written 12/15/2026 for a Claude session that is setting these reports up for another NDS office, on that office's LucyECO computer. Carlos Hidalgo's office gets them every morning; he wants a second office to have similar ones.

Everything you need is in this public repo. There are no passwords or customer names in this guide, and none should go in the repo.

## 1. The reports

The numbers are the ones in Carlos's request. His number 1 was blank, so ask him what it was.

| # | Report | What it shows | Where the numbers come from | For another office |
|---|---|---|---|---|
| 2 | NDS Activation Rate by Rep | Lines activated out of lines sold, per rep, for sales 0-30 and 31-60 days old | Tableau order log | Ready |
| 3 | NDS Activation Rate by Week Ending (SaraPlus) | The same rate for each of the last 6 sales weeks, per rep, newest week on the left | That office's SaraPlus | The drawing is ready. You build the pull (section 6) |
| 4 | NDS Activation Rate by Week Ending (Tableau) | The same board from Tableau | Tableau order log | Ready |
| 5 | NDS Customer Churn | Disconnects, activations, pending and churn by product, the payout tiers, and every disconnected account with the day it falls off | Tableau order log | Ready, as a picture. Carlos's own is a Google Sheet tab |
| 6 | NDS Churn by Rep | Disconnects out of activations per rep: Non-BYOD, BYOD, Internet Air | Tableau order log | Ready, without Carlos's "national average" row (section 8) |
| 7 | Owners: Activation Rate by Week Ending | One row per owner, last 6 weeks | Tableau order log | Ready, for owners this Tableau login can see |
| 8 | Owners: Wireless Churn | One row per owner: 0-30, 30, 60 and 90 day churn | Smart Circle's Churn Rates view | Ready, for owners this Tableau login can see |

"Ready" means `automations/nds_metrics/office_boards.py` makes the picture for any owner with one command. It sends nothing and writes no Google Sheet.

## 2. Ask Carlos first, all in one message

1. The office owner's first and last name, as Tableau spells them.
2. The Slack channel, and how the posts should get there (section 7).
3. Which owners go on reports 7 and 8.
4. The tiers on that office's latest Churn Notice, the monthly email from Smart Circle. They look like "3-3" and "4-3", Non-BYOD first. They set the dollars on the payout charts.
5. What time each morning.
6. What report 1 was.

Then check that the office doesn't already get some of this. Look for the owner in `automations/office_metrics/onboarded_offices.json` (`"campaign": "nds_d2d"`). Those offices already get Wireless Churn and Activation Rate by Rep in their own channel every morning from a Lucy, in a different layout. If the owner is there, tell Carlos before you build a second copy.

## 3. Set up the computer

**Leave LucyECO alone.** It runs the office's live sales and knock alerts.

- `~/.lucy-reports` is the program. It updates itself.
- `~/.config/lucy-reports` holds the office's logins and its signed-in Chrome profiles. Never delete, copy or reset those profiles. SaraPlus trusts that exact browser, and a new one gets stopped for an emailed code.

Put the new reports in their own folder:

```bash
git clone --depth 1 https://github.com/raffi127-ctrl/Alphalete-Reporting-Hub.git ~/nds-reports
```

```bash
cd ~/nds-reports && /usr/bin/python3 -m venv .venv && .venv/bin/pip install patchright==1.60.0 gspread google-auth slack_sdk certifi requests openpyxl Pillow pandas && .venv/bin/patchright install chromium
```

This was tested on 12/15 on a Mac with its built-in Python 3.9, from a clean folder with no logins. Don't use `pip install -r requirements.txt`: it fails there, because the pinned Streamlit needs Python 3.10.

## 4. The first run

```bash
cd ~/nds-reports && PYTHONPATH=$PWD .venv/bin/python -m automations.nds_metrics.office_boards --eco --owner "First Last" --check
```

- `--eco` signs in to OwnerVille, and through it to Tableau, with the login LucyECO already saved on this computer. Nothing is copied or printed.
- A Chrome window opens by itself for a minute or two. Leave it alone. The sign-in page clears its own security check after a 30-second wait, so never shorten that wait.
- The pictures land in `output/nds_office/first_last/`. Look at each one, then show them to Carlos in the chat.
- `--check` compares the office's 0-30 day churn with Smart Circle's own view. `CHECK OK` means the numbers match. On `MISMATCH`, post nothing until you know why.
- If it says the owner is not on the export, it lists the owners this login can see.

Add these once you have the answers from section 2:

```bash
cd ~/nds-reports && PYTHONPATH=$PWD .venv/bin/python -m automations.nds_metrics.office_boards --eco --owner "First Last" --check --tiers 3-3,4-3 --owners "First Last;Second Owner"
```

**What has been tested:** all six Tableau pictures, for all 66 NDS offices on an export saved 11/15. **What has not:** the live download with an office's own OwnerVille login. Tableau was down all day on 12/15. Carlos's login works this way on his machine, so it should, but the first live run is the real test.

If sign-in fails, stop after one try and find out why. Repeated failures can lock the owner's OwnerVille account, and LucyECO uses the same login.

If you see `status=200 bytes=5770 csv-like=False`, Tableau sent its sign-in page instead of the file. That was the 12/15 outage. It isn't your code; try again later.

To work without Tableau, add `--from-file saved.csv --today 2026-11-15`.

## 5. How each report counts

**One download feeds reports 2, 4, 5, 6 and 7.** It's the NDS order log in Tableau (workbook `NDS-SNRES-ATT-OOFWorkbook`, view `ORDERLOG`), 60 days of orders. It has every NDS office the login can see. An owner's own login usually sees their own office and any offices under them. Every line appears twice, once per measure, so the code keeps only the "Unit Count" rows.

**Activated** means AT&T posted the line (`DTR Status` is Posted), or it disconnected later (it was active first), or SaraPlus shows it Active and AT&T hasn't posted it yet (`spe.Status`). Canceled lines still count as sold.

**Report 2, by rep.** Goes by sale date. Counts phones, Internet Air and Internet. Tablets, watches and upgrades are left out. Green is 75% and up for 0-30 days, 80% and up for 31-60. Yellow is 65% and 70%.

**Reports 3, 4 and 7, by week.** Weeks run Monday to Sunday by sale date. They count every wireless line, tablets and upgrades included, so they won't match report 2 exactly. The week in progress has a `*`.

**Report 5, customer churn.** Goes by activation date, last 30 days. Churn is disconnected out of activated. BYOD is decided by the phone on the line, the way Smart Circle does it (`nds_churn/compute.py`, `is_byod`). "Days left" is when a disconnect ages out of the 30-day window. A row is red when the line disconnected in the last 7 days. Customers' names are on this one, so it only goes to that office's own channel.

**Report 6, churn by rep.** The same rules as report 5, so each table's total equals the matching row there. Worst churn first. Green is under 4%, yellow under 6%.

**Report 8, owners' churn.** These are Smart Circle's numbers, not ours: the `CHURNRATES` view, pulled three times (all phones, Non-BYOD, BYOD). All three pulls have to be taken together, or the columns stop adding up. There is no Internet Air on it.

The files: `nds_metrics/run.py` (2 and 6), `nds_metrics/activation_by_week.py` (3 and 4), `nds_churn/` (5), `nds_metrics/owner_weeks.py` (7), `nds_metrics/owner_churn.py` (8). The comments say why each rule is what it is.

## 6. Report 3: the SaraPlus board

Only this computer is signed in to that office's SaraPlus, so this pull has to run here. It hasn't been built or tested on an office computer yet.

The drawing half is done. Put two files in a folder each day and add `--sara-files FOLDER` to the command:

| File | SaraPlus page |
|---|---|
| `nds_soh_2026-12-16.csv` | Reporting Hub, Detail Reports, Sales Order History, CSV export |
| `nds_wireless_2026-12-16.html` | Reporting Hub, Wireless Dashboard, one row per phone line |

To build the pull, copy the page steps from Carlos's and swap in LucyECO's browser:

1. **Make LucyECO step back.** It opens the same Chrome profile every 2 minutes, and a profile can only be open once. Write the current time (`datetime.now().isoformat()`) to `SARA_SIGNIN_LOCK` in `icd_alerts/config.py`. LucyECO then skips SaraPlus for up to 15 minutes. Wait until `profile_busy(PROFILE_DIR)` from `nds_metrics/sale_revenue.py` is False. Always delete the lock when you finish, even after an error.
2. **Open the browser and sign in** with `_context()` and `_sign_in()` from `icd_alerts/sara_read.py`. They reuse the saved session. Set the page to 1600 x 1000.
3. **Wireless Dashboard:** follow `_pull_window()` in `nds_metrics/wireless_pull.py`, 10 days at a time. The grid shows 100 orders at most, so a longer window silently loses orders.
4. **Sales Order History:** follow `_pull_nds_soh()` in `nds_metrics/run.py`.
5. **Go back 50 days on both** (`SARA_DAYS`). Carlos's own pull goes back 31, which cuts his oldest week short.
6. **Keep every day's files.** A line that went active and then died is only known from the day it read Active.

Run it before the office starts selling, so live alerts don't miss a sweep.

If this has to wait, report 4 is close. It already counts lines SaraPlus shows Active.

## 7. Posting and the daily schedule

Don't post or schedule anything until Carlos has seen the pictures and said go.

**An office computer has no Slack key, on purpose.** The office's computer reads and our side posts. Ask Carlos which way he wants:

- **A key on this computer.** He saves it himself as `~/.config/recruiting-report/slack-user-token`, which is where `automations/shared/slack_metrics_post.py` looks. Never ask him to paste it in the chat. The Slack user behind the key has to be in the channel. Post with that file's `_client()` and `files_upload_v2`, as replies in one daily thread, about 3 seconds apart so they land in order.
- **A Lucy posts them.** The Lucys already post to other offices' channels, and Lucy 1, 3 and 4 have a Tableau login that sees every NDS office. They could make every report except number 3 without this computer. Only the Claude session on Carlos's laptop can set that up, so tell Carlos and he'll pass it on.

**Reports 7 and 8** probably belong on Lucy 1 either way. An owner's login usually can't see other owners, and Lucy 1 already makes both tables at 9:00 every morning.

**Schedule:** a LaunchAgent of its own, such as `com.nds-reports.morning`, separate from LucyECO's. Tableau usually has yesterday's numbers by about 6:00 am Central, so 7:00 is safe. Save what was posted each day so a rerun can't post twice. If the command exits with an error, post what is right and say what is missing. Never post a blank or old picture.

## 8. Traps that already cost us time

- **A download that "worked" can be a web page.** Tableau returns its sign-in page with status 200. The code checks the first line is a real header. Keep that check.
- **Find columns by name, never by position.** Smart Circle renamed and moved columns on 12/1/2026. `shared/order_log_columns.py` puts the old names back.
- **Names don't always match.** The export says "JUAN IGNACIO LUCIO" for Juan Lucio and "ZAID ARABYAT" for Zaid Arabiyat.
- **Carlos's builders drop other people's reps.** `load_crew()` in `nds_metrics/run.py` keeps only his roster, and several titles say "Carlos's crew". Use `office_boards.py`, which keeps everyone in the office.
- **The payout tiers in `nds_churn/comp.py` are Carlos's.** `office_boards.py` leaves the dollar charts out unless you pass `--tiers`.
- **"National average" isn't national on an owner's login.** It only averages the offices that login can see. Carlos's showed 4 offices on 12/14.
- **AT&T's posting can run late.** It froze from 12/4 to 12/10 for every office. That's why SaraPlus's status is read too.
- **This repo changes all day.** Don't update the copy automatically. Pull when you need something, then look at the pictures again.

## 9. How Carlos's own run works

For reference only. An office computer can't change these, and shouldn't try.

| What | Where and when | Code |
|---|---|---|
| SaraPlus pulls, the churn tab, then reports 2 to 6 | Lucy 2, from 6:00 am Central every day | `nds_metrics/wireless_pull.py`, `nds_churn/run.py`, `nds_metrics/run.py` |
| Reports 7 and 8 | Lucy 1, 9:00 am every day | `deploy/owner_tables_dm.sh`, `nds_metrics/probe.py` |
| The other NDS offices' morning reports | Lucy 1 and Lucy 4 | `office_metrics/runner.py`, `office_metrics/onboarded_offices.json` |

All code paths in this guide are under `automations/` unless they start with `deploy/`. Tests: `.venv/bin/python -m unittest automations.nds_metrics.test_office_boards`.
