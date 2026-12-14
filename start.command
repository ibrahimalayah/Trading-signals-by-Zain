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

# Open MetaTrader 5 too (the MT5 bot runs inside it), if it's installed and not open yet.
if [ -d "/Applications/MetaTrader 5.app" ] && ! pgrep -f "terminal64.exe" >/dev/null 2>&1; then
  echo "Opening MetaTrader 5…"
  open -g -a "MetaTrader 5"
fi

python3 app.py
