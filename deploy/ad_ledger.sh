#!/bin/zsh
# Ad ledger -- every Indeed posting's real spend / applies per day -> hub workbook
# ('Ad Ledger', 'Ad Daily'). Carlos's office Mac, 6:15am, 2:15pm, 9:15pm (launchd:
# com.alphalete.carlos-ad-ledger). Runs from its OWN clean clone, ~/alphalete-ad-ledger
# (NOT ~/Desktop: macOS blocks scheduled jobs there; NOT ~/recruiting-report: other
# work sits uncommitted in that checkout and it cannot fast-forward), and borrows
# ~/recruiting-report's virtualenv for patchright + gspread.
cd "$HOME/alphalete-ad-ledger" || exit 1
mkdir -p output/logs
git pull -q --ff-only origin main >> output/logs/ad_ledger.log 2>&1   # a failed pull runs yesterday's code
exec "$HOME/recruiting-report/.venv/bin/python" -W ignore -u -m automations.ad_ledger.run --max-min 45 >> output/logs/ad_ledger.log 2>&1
