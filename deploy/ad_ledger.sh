#!/bin/zsh
# Ad ledger -- every Indeed posting's real spend / applies per day -> hub workbook
# ('Ad Ledger', 'Ad Daily'). Carlos's office Mac, 4:00am and 9:00pm (launchd:
# com.alphalete.carlos-ad-ledger; Carlos 2026-12-01: "lets do once at 4am, once at 12pm,
# and then 7pm"; 2026-12-02: "lets move the 12pm to 230pm and the 7pm to 8pm";
# 2026-12-17: "moving forward lets do 4:00am and 9:00PM"). --billing: the same opening of each account also does the Octo run's
# billing check, so nothing is opened twice (see ad_ledger/run.py). Runs from its OWN clean clone, ~/alphalete-ad-ledger
# (NOT ~/Desktop: macOS blocks scheduled jobs there; NOT ~/recruiting-report: other
# work sits uncommitted in that checkout and it cannot fast-forward), and borrows
# ~/recruiting-report's virtualenv for patchright + gspread.
cd "$HOME/alphalete-ad-ledger" || exit 1
mkdir -p output/logs
git pull -q --ff-only origin main >> output/logs/ad_ledger.log 2>&1   # a failed pull runs yesterday's code
exec "$HOME/recruiting-report/.venv/bin/python" -W ignore -u -m automations.ad_ledger.run --billing --max-min 50 >> output/logs/ad_ledger.log 2>&1
