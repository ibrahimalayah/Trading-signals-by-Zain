#!/bin/bash
# Keeps this Mac working with the lid closed, so the board and MetaTrader 5 keep running.
#   bash keep_awake.command        -> stay awake with the lid closed
#   bash keep_awake.command off    -> normal sleep again
# Your Mac asks for its login password (this changes a power setting).
# Keep the Mac on its charger, on a hard surface — never closed in a bag while it runs.

if [ "$1" = "off" ]; then
  sudo pmset -a disablesleep 0 && echo "Done: your Mac sleeps normally again when you close the lid."
else
  echo "Your Mac will keep running with the lid closed (screen off), so the board and MT5 keep working."
  echo "Keep it on the charger and on a desk. To undo later:  bash keep_awake.command off"
  sudo pmset -a disablesleep 1 && echo "Done."
fi
