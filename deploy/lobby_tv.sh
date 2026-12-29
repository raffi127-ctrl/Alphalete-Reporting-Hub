#!/bin/bash
# The lobby TV's videos. See automations/lobby_tv/run.py.
cd "$(dirname "$0")/.." || exit 1
export PYTHONPATH="$PWD"
exec nice -n 5 .venv/bin/python -W ignore -m automations.lobby_tv.run
