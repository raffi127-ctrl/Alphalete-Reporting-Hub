#!/bin/zsh
# Ad mirror -- copies the Ad Sales Board's feed (hub -> Vantura) and Carlos's live-ads
# tracker (Vantura -> hub) as plain values. Carlos's office Mac, every 10 minutes
# (launchd: com.alphalete.carlos-ad-mirror). Same clean clone as deploy/ad_ledger.sh,
# which is the one that pulls new code.
cd "$HOME/alphalete-ad-ledger" || exit 1
mkdir -p output/logs
exec "$HOME/recruiting-report/.venv/bin/python" -W ignore -u -m automations.ad_ledger.mirror >> output/logs/ad_mirror.log 2>&1
