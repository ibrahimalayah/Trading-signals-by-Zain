"""Open MetaTrader 5 on the Mac with the Signal Board bot already attached to a chart.

MT5 can start with a small settings file that says "open this chart and put this Expert Advisor
on it". We build that file from MT5's own settings (so the saved account and options stay the same)
and start MT5 with it. Nothing here logs in, changes the account or places trades.

    python3 mt5_launch.py            # open MT5 with the bot attached (does nothing if MT5 is open)
    python3 mt5_launch.py --attach   # same, and if MT5 is open WITHOUT the bot (opened from the Dock),
                                     # close it and reopen it with the bot

After a Mac restart MetaTrader 5 sometimes reopens itself a few seconds after starting and loses the
bot. So --attach also checks again after a minute, and reattaches the bot if it is not running.
"""
import os
import re
import subprocess
import sys
import time

APP = "/Applications/MetaTrader 5.app"
WINE = APP + "/Contents/SharedSupport/wine/bin/wine"
PREFIX = os.path.expanduser("~/Library/Application Support/net.metaquotes.wine.metatrader5")
MT5 = PREFIX + "/drive_c/Program Files/MetaTrader 5"
START_DIR = PREFIX + "/drive_c/SignalBoard"          # no spaces: MT5 can't read /config paths with spaces
EXPERT = "SignalBoardTrader"
CHART_SYMBOL = os.environ.get("MT5_BOT_CHART", "EURUSD")


def running():
    """Is MetaTrader 5 open? (However it was started: from the Dock or by this script.)"""
    out = subprocess.run(["ps", "-axo", "comm="], capture_output=True, text=True).stdout
    return any(line.strip().lower().endswith("terminal64.exe") for line in out.splitlines())


def bot_alive():
    """The bot writes a small status file every few seconds while it is attached to a chart."""
    try:
        import mt5_bridge
        newest = max((d / mt5_bridge.SUBFOLDER / "status.txt").stat().st_mtime
                     for d in mt5_bridge.common_files_dirs()
                     if (d / mt5_bridge.SUBFOLDER / "status.txt").exists())
    except Exception:
        return False
    return time.time() - newest < 15


def close_mt5():
    """Ask MetaTrader 5 to close the normal way (it saves its charts) and wait for it."""
    env = dict(os.environ, WINEPREFIX=PREFIX, WINEDEBUG="-all")
    subprocess.call([WINE, "taskkill", "/IM", "terminal64.exe"], env=env,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(45):
        if not running():
            time.sleep(2)
            return True
        time.sleep(1)
    return False


def _set(text, section, key, value):
    m = re.search(r"(?ms)^\[%s\]\r?\n(.*?)(?=^\[|\Z)" % section, text)
    if not m:
        return text.rstrip("\r\n") + "\r\n[%s]\r\n%s=%s\r\n" % (section, key, value)
    body = m.group(1)
    if re.search(r"(?m)^%s=" % key, body):
        body = re.sub(r"(?m)^%s=[^\r\n]*" % key, "%s=%s" % (key, value), body)
    else:
        body = "%s=%s\r\n" % (key, value) + body
    return text[:m.start(1)] + body + text[m.end(1):]


def build_config():
    raw = open(MT5 + "/config/common.ini", "rb").read()
    text = raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8", "replace")
    text = re.sub(r"(?ms)^\[StartUp\].*?(?=^\[|\Z)", "", text)
    text = _set(text, "Experts", "AllowLiveTrading", "1")
    text = _set(text, "Experts", "Enabled", "1")
    text = text.rstrip("\r\n") + "\r\n[StartUp]\r\nExpert=%s\r\nSymbol=%s\r\nPeriod=H1\r\n" % (EXPERT, CHART_SYMBOL)
    os.makedirs(START_DIR, exist_ok=True)
    with open(START_DIR + "/start.ini", "wb") as f:
        f.write(b"\xff\xfe" + text.encode("utf-16-le"))


def launch():
    build_config()
    env = dict(os.environ, WINEPREFIX=PREFIX, WINEDEBUG="-all")
    subprocess.Popen([WINE, "terminal64.exe", "/portable", "/config:C:\\SignalBoard\\start.ini"],
                     cwd=MT5, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     stdin=subprocess.DEVNULL, start_new_session=True)


def ensure():
    """Runs quietly in the background after a start: is the bot really running? If not, reattach it once."""
    for _ in range(18):                      # give MetaTrader 5 up to 90 seconds to bring the bot up
        time.sleep(5)
        if bot_alive():
            return 0
    if running() and not close_mt5():
        return 1
    launch()
    return 0


def main():
    if "--ensure" in sys.argv:
        return ensure()
    if not os.path.isdir(APP):
        print("MetaTrader 5 is not installed in Applications.")
        return 1
    have_bot = os.path.exists(WINE) and os.path.exists(MT5 + "/MQL5/Experts/%s.ex5" % EXPERT)
    if running():
        if bot_alive():
            print("MetaTrader 5 is open and the Signal Board bot is running in it.")
            return 0
        if "--attach" not in sys.argv or not have_bot:
            print("MetaTrader 5 is open, but WITHOUT the Signal Board bot. To add it:  python3 mt5_launch.py --attach")
            return 0
        print("MetaTrader 5 is open without the Signal Board bot: closing it and reopening it with the bot…")
        if not close_mt5():
            print("MetaTrader 5 did not close. Close it yourself, then run this again.")
            return 1
    if not have_bot:
        subprocess.call(["open", "-g", "-a", "MetaTrader 5"])       # plain start; attach the bot by hand
        print("Opened MetaTrader 5 (bot not found in MQL5/Experts, attach it by hand).")
        return 0
    launch()
    if "--attach" in sys.argv:           # check again in a minute (see the note at the top)
        subprocess.Popen([sys.executable, os.path.abspath(__file__), "--ensure"], cwd=os.path.dirname(os.path.abspath(__file__)),
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                         start_new_session=True)
    print("Opening MetaTrader 5 with the Signal Board bot attached…")
    return 0


if __name__ == "__main__":
    sys.exit(main())
