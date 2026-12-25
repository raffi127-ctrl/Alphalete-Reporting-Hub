#!/bin/bash
# Exit 0 when today is listed in knocks_days_off.txt, 1 otherwise.
# Called by every wrapper that sends knock boards, gaps or call-outs, before it
# touches the Hub, so a day off never publishes a "ran" that sent nothing.
# A day can be passed in to check it: bash deploy/knocks_day_off.sh 2026-12-25
grep -qxF "${1:-$(date +%F)}" "$(dirname "$0")/knocks_days_off.txt" 2>/dev/null
