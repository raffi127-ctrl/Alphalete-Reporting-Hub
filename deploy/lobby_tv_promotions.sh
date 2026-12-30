#!/bin/bash
# "This week's promotions" on the lobby TV, Tuesday mornings. See automations/lobby_tv/promotions.py.
# The later passes only matter if the first one failed or nobody had entered anything yet.
cd "$(dirname "$0")/.." || exit 1
export PYTHONPATH="$PWD"
mkdir -p output/logs
exec nice -n 10 .venv/bin/python -W ignore -m automations.lobby_tv.promotions --if-needed "$@"
