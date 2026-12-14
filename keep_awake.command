#!/bin/bash
# Keeps this Mac working with the lid closed, so the board and MetaTrader 5 keep running.
# No password needed. You normally don't need this file: "bash start.command" already does it
# for as long as the board runs. Use this one only to keep the Mac awake without the board.
#   bash keep_awake.command        -> stay awake with the lid closed; press Ctrl+C to stop
# It only works while the charger is plugged in (on battery the Mac sleeps as usual).
# Keep the Mac on a hard surface — never closed in a bag while it runs.
cd "$(dirname "$0")" || exit 1
PY=python3; [ -x .venv/bin/python ] && PY=.venv/bin/python
exec "$PY" keep_awake.py
