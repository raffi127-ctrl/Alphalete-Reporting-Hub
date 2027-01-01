# R&C Weekly Financials — Friday runbook

Tabs: **Carlos' Finances** (Monthly PNL - Carlos' Accounts `1HYnm…`) and **Hidalgo's finances** (Monthly PNL - Raf's Accounts `1M2Vy…`).
New column = the coming Sunday (Friday 10/23 → `WE 10.25`). From `~/recruiting-report` with the Hub venv python.
Run the Friday ARS PNL check first — Raf's ARS rows read that week's ARS PNL.

```
python -m automations.rc_weekly_financials.run pull                # all sources -> output/rc_weekly_financials/values_<we>.json  (outside the sandbox: Tableau)
python -m automations.rc_weekly_financials.run fill --who carlos --dry-run
python -m automations.rc_weekly_financials.run fill --who carlos
python -m automations.rc_weekly_financials.run fill --who raf --set "Indeed=-14471.90" --prior "Indeed=-14454.06"
python -m automations.rc_weekly_financials.run shot --who raf      # PNG: labels + 4 newest weeks
```
Test run: `dup --who X` makes `<tab> (TEST WE M.D)`, then add `--tab "<that name>"` to fill/shot.
Re-running fill for a week that already has its column refreshes it in place (no second column).

## Where each number comes from

| Carlos row | Source |
|---|---|
| Maud | 0 from now on |
| Local Office Profits (week prior) | Vantura Master Sales Board → P&L 2026 → "Total Gross Profit (no captain)", WE one week back |
| Captainship (week prior) | same tab → "Captainship Bonus", WE one week back |
| Overrides | 0 for the new week; Tableau ORG Override Summary (Carlos) re-checks the 4 prior weeks (period-edge weeks summed across both periods) |
| Total CC Debt | −(Business CC 44K + Business CC 2 + Personal CC + Amex + BOFA + Capital) from Carlos's Tiller; while Tiller's Capital is more than 2 days old, Capital comes from the number Maud types on Mondays in 'Weekly Totals 24-26' (newest column) |
| Money in the Bank | Alphalete Marketing + Personal + Personal Savings (Tiller) |
| Money in Security | Tableau SFDC Total Balance |
| Personal Pay, NPA - Owner's Draw, Nico's / Sebastian's / Cinthya's Bonus | Apex, via the Thursday `carlos_payroll_pull` → Carlos Business & Personal P&L (`1ngQt…`) tab **Apex Net Pay Detail**, pay period ending one week before the WE: Personal Pay = −(owner gross × 1.12), NPA = −(owner net-pay additions), bonus = −(Nicolas Murrugarra / Sebastian Avellaneda / Cinthya Reyes net-pay addition). No Apex login (Apex forces a 2FA setup screen). Maud's Bonus kept. |
| Admin rows (Taylor, Val, Erika, Sandy, Elena, Andrea, Maria) | Apex, same pay period: **−(gross × 1.12 + net pay additions)** (pay + 12% for taxes; extras count as pay too — Maud 2026-12-05); 0 for anyone not paid that week (e.g. Erika WE 12.6). Names come from 'Apex Net Pay Detail' (first name), which only lists people with an extra — the run checks the period's admin gross total in 'Payroll (Apex)' and flags any pay it can't put a name to; set those rows by hand. |
| Nico's Management Fee | Carlos's month tab, the week one back: Carlos-only rows from High Value Acquisitions with "management fee"/"mngmt" (credits), plus any unmarked "Security Transfer FROM Nicolas Murrugarra" (ledger) dated 11/23/2026 or later (taken out of Outside Deals). Shown positive; x-marked ones are taken back out of Investment. Fee is **7,000/week** from the 12/23 payment on (WE 1.3; Maud 2027-01-01) — it was 6,000 from the 12/4 payment (WE 12.13) — it was 5,000 the week of 11/23, via ledger; the run flags any other amount. The 11/18 $5,000 ledger transfer is an OUTSIDE DEAL (WE 11.29), not the fee. History: WE 11.8 1,400 · 11.15 1,500 · 11.22 1,500 · 11.29 3,000 |
| Maud's Bonus | Carlos's Tiller: Online ACH Payments to **Alphaletemarketinggroupinc** in the month-tab week one back (the month tab labels them "Maudy's Bonus" — so are some rent payments, so go by payee). Shown negative; x-marked ones are backed out of Investment. First: 11/17 −224.52 → WE 11.29 |
| Money from Raf's company | Carlos month tab "ALPHALETE MARKET - Raf" (x-marked credit, e.g. 20K on 11/27): kept OUT of Investment, and NOT added to Total Debt to Raf (Maud 2026-12-04). |
| Other money in by security transfer | x-marked "Security Transfer FROM <name>" credits from anyone but Nico: NOT an outside deal and NOT counted in Investment (Maud 2026-12-11); the run notes each one. |
| Indeed Charges, Outside Deals, ARS (what he really paid: x-marked "Payment To ARS" in that week, 0 if none — Maud 2027-01-01), Rent, Food, Travel, Investment into local office | Carlos's month tab (e.g. "September 2026"), the week one back: Indeed/Food/Travel from the summary block, Outside Deal + CARLOS ONLY Weekly from the bottom table; Investment = −(Carlos-only − travel − indeed − 850 − rent); Rent/Utilities = every payment to the landlord (CCINorthHwy360LP) that week, read from his Tiller — catches split payments (Nov 2026: 2 × $2,161.25) even before they're in the month tab; Investment only backs out the rent that's in his Carlos-only total. If that week isn't finished in the month tab, last week's placeholders stay + a NOTE |

| Raf row | Source |
|---|---|
| Support Staff Bonus (Maud, Twaddle) | **manual** — Slack Dylan↔Raf "captainship" bonus, WE two weeks back |
| Indeed | Every Indeed charge on Raf's cards (incl. Amex 1009) **except 1909** (other owners' ads), Mon–Sun week one back — same reader as RAF PNL (NEW) and NEW Focus Report (`raf_daily_expenses/weekly.py`), so all three match (Maud 2026-12-18; was Double Entry). The 5 weeks before are re-checked each Friday. |
| Recruiting Bonuses (Aisha) | **manual** (Apex) |
| Zach's Pay (both rows) | no longer needed — left blank (Maud 2026-12-18) |
| ARS (PNL Shows) | All in One - ARS → ARS PNL → Gross Profit, SAME week; the 5 prior weeks are re-checked and updated if the ARS PNL changed |
| Captainship | Tableau ORG DD Detail → Captain Bonus (Raf), DD week ending the Saturday 8 days before the WE (WE 10.25 = DD wk 10/17 = 18,806.50, Maud 2026-10-23); blank if that DD week isn't there |
| Local Office Gross Profits | All in One Raf → RAF PNL (NEW) → "Raf's Net Profit from Local Office", week back |
| NC over rides | 0 new week; Tableau ORG Override Summary (Raf) re-checks the 4 prior weeks. A week on a period edge shows in both periods — the number is the SUM (WE 10.11 = 14,588.59 + 74.70) |
| ATT Program over ride | 0 new week; Tableau Raf Override Bonus ("Raf Payout Total") fills last week + the week before |
| Bas Overrides | 0, except every 4th week (8.2, 8.30, 9.27, 10.25 …) left blank for Maud |
| ATT - NDS 2% Profit Share | Raf sheet → Running TOTALS 2026 → 2026 PERIODS table → 'Profit Sharing' (filled once per 4-week period), put in the WE of the week it was paid — date from the 'Profit Sharing Override 2026-N' row in Raf's month tab (P10 24,246 paid 11/9 → WE 11.15). 0 every other week (Maud 2026-11-20) |
| Money Given for Interviewers | −ARS PNL "Raf covers", same week; 5 prior weeks re-checked too |
| Total CC Debt | −(5 Chase CCs + BOFA - LTD + AMEX - Local Office CC) from Raf's Tiller |
| Money in the Bank | Chase total minus ARS = Local Office + LTD + Personal + Personal Savings + STR Carrollton |
| Money in Security | Tableau SFDC Total Balance |
| Kia / Lambo | **Raf's Tiller** → Balance History, latest balance of the Kia Finance and Mobility CU loan accounts (linked 2026-12-02) = what the lender sites show (Kia principal balance; Mobility CU current balance incl. fees). NOT the Running TOTALS loan tables (no interest/fees — Maud's Loom 2026-12-02). If a loan is missing from Tiller or its balance is >7 days old the run says so: then read it off kiafinance.com / online.mobilitycu.com (someone signs in by hand) and fill `--set "Kia=-…"` |

## Raf Friday checks (Maud's Loom 2026-11-27) — printed after `fill --who raf`, never auto-changed
- **Personal Pay** = −(Apex Owner salary × 1.12 + owner's draw), filled by the pull. Source: the Raf Admin Pay workbook (Thursday, from Apex **Admins**), line 'Rafael Hidalgo (Owner)', Apex week one back. The draw varies — it's read from the **Apex Notes** column (Apex's note says how much of the net pay addition was owner's draw); the rest of the net pay addition doesn't count (Maud 2026-12-11). No note / no draw in it → flagged, set by hand. 'Rafael Hidalgo' without (Owner) is Raf's dad — never counted.
- **Aptel - Call Center** = what Raf's Tiller shows paid to Aptel the week prior (week ending the Sunday before the WE), not a flat 1,800. Changing it also changes Recruiter Spend on RAF PNL (NEW) → update that too.
- **Interviewer #1–#5** total = ARS sheet → Check Payments → row "Raf Hidalgo", same WE column − Aisha's pay (1,120). E.g. 3,245 − 1,120 = 2,125.
- Parents, Megan's Budget, Personal Trainer, Maud stay the same week to week.

## Slack
- Raf's PNG → **Maud first** to double-check; Maud sends to Raf + Megan.
- Carlos's PNG → Carlos + Raf.
Confirm before sending.

Raf's tab: empty cells on labelled rows in the 4 newest weeks turn turquoise (conditional format, re-applied each run) and go back to normal once something is typed.
