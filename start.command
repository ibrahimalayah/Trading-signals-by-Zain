#!/bin/bash
# NAS100 Signal Board — starts the app on your Mac.
# The first start takes about a minute (it installs what the app needs). Later starts are quick.

cd "$(dirname "$0")" || exit 1
echo ""
echo "=== NAS100 Signal Board ==="

if ! command -v python3 >/dev/null 2>&1 || ! python3 -c "import sys" >/dev/null 2>&1; then
  echo "Python 3 is missing. A window may ask to install 'command line developer tools':"
  echo "click Install, wait until it finishes, then start this again."
  read -r -p "Press Enter to close." _
  exit 1
fi

if [ ! -d ".venv" ]; then
  echo "First start: preparing the app (about a minute)…"
  python3 -m venv .venv || { echo "Could not create .venv"; read -r -p "Press Enter to close." _; exit 1; }
fi
source .venv/bin/activate

# Install or update the app's parts only when requirements.txt changed
if [ ! -f .venv/.installed ] || ! cmp -s requirements.txt .venv/.installed; then
  echo "Installing the app's parts…"
  python3 -m pip install --quiet --upgrade pip
  if python3 -m pip install --quiet -r requirements.txt; then
    cp requirements.txt .venv/.installed
  else
    echo "Install failed. Check your internet connection and try again."
    read -r -p "Press Enter to close." _
    exit 1
  fi
fi

[ -f .env ] || cp .env.example .env

# Open MetaTrader 5 too, with the Signal Board bot attached to a chart.
if [ -d "/Applications/MetaTrader 5.app" ]; then
  # Opens MetaTrader 5 with the bot. If it is already open without the bot (opened from the Dock),
  # it is closed and reopened with the bot.
  python3 mt5_launch.py --attach || open -g -a "MetaTrader 5"
fi

# Keep the Mac running with the lid closed while the board runs (charger plugged in; no password).
# It stops by itself when the board stops. What it did is written to keep_awake.log.
if [ "$(uname)" = "Darwin" ]; then
  python3 keep_awake.py --watch $$ --quiet >> keep_awake.log 2>&1 &
fi

python3 app.py
