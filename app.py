"""
NAS100 Signal Board — a local website for your Mac.

Left side:  live chart (NAS100, XAUUSD or US30) from TradingView.
Right side: today's BUY/SELL signals from several Telegram channels (Entry, SL, TP1),
            each tracked with live prices, and a Channels tab that ranks the channels
            by the results this app measured.

This app only READS and SHOWS information.
It never places trades and never connects to a broker.

Runs on your Mac (http://127.0.0.1) or online on Render (HOSTED mode, password-protected).
"""
import hmac
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
import webbrowser
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, Response, abort, jsonify, render_template, request

import image_signals
import markets
import mt5_bridge
import price_feed
import price_tracker
import telegram_reader
from channels import ChannelBook
from results import MIN_DECIDED, WINDOW_DAYS, ResultsBook
from signal_parser import parse_signal
from storage import Blob, backend_name

# ---------------------------------------------------------------- settings --
BASE = Path(__file__).resolve().parent
load_dotenv(BASE / ".env")


def _setting(name, default=""):
    return (os.getenv(name) or default).strip()


def _yes(name, default):
    return _setting(name, default).lower() in ("1", "yes", "true", "on")


# First-time channel list (after that, channels.json is used — edit it on the website).
START_CHANNELS = [c for c in _setting("TELEGRAM_CHANNELS", _setting("TELEGRAM_CHANNEL", "Free_Nasdaqsignals_team"))
                  .replace(";", ",").split(",") if c.strip()]
SOURCE = _setting("SIGNAL_SOURCE", "telegram").lower()         # telegram | web
PORT = int(_setting("PORT", "8765"))
# Online (Render sets RENDER=true): listen on the internet, require a password, no Terminal login.
HOSTED = _yes("HOSTED", "yes" if os.getenv("RENDER") else "no")
BOARD_PASSWORD = _setting("BOARD_PASSWORD")
POLL_SECONDS = max(10, int(_setting("POLL_SECONDS", "15")))
GUESS_SYMBOL = _yes("GUESS_SYMBOL_FROM_PRICE", "yes")
OPEN_BROWSER = _yes("OPEN_BROWSER", "no" if HOSTED else "yes")
# Every market has a chart (markets.py). CHART_<MARKET>=... in .env picks a different one.
_chart_choice = {"NAS100": _setting("CHART_SYMBOL")} if _setting("CHART_SYMBOL") else {}
_chart_choice.update({k[6:].upper(): v.strip() for k, v in os.environ.items()
                      if k.startswith("CHART_") and k != "CHART_SYMBOL" and v.strip()})
CHARTS = markets.all_charts(_chart_choice)
FINNHUB_API_KEY = _setting("FINNHUB_API_KEY")
PRICE_SYMBOLS = {
    "NAS100": _setting("PRICE_NAS100", "OANDA:NAS100_USD"),
    "XAUUSD": _setting("PRICE_XAUUSD", "OANDA:XAU_USD"),
    "US30": _setting("PRICE_US30", "OANDA:US30_USD"),
}
# Data: files on the Mac, Render Key Value online (see storage.py).
SIGNALS_FILE = Blob(BASE, "signals.json")
TRADES_FILE = Blob(BASE, "trades.json")
MAX_SIGNALS = 1500
ALERT_MAX_AGE = 10 * 60      # only messages posted in the last 10 min count as "brand new"
# Chart pictures (optional): read with Claude's vision through the Anthropic API.
ANTHROPIC_API_KEY = _setting("ANTHROPIC_API_KEY")
IMAGE_MODEL = _setting("IMAGE_MODEL", "claude-sonnet-5-5")
# MetaTrader 5 bot: "files" = MT5 on this Mac, "web" = EA on a VPS calling this board, "off".
BOT_MODE = _setting("BOT_MODE", "web" if HOSTED else "files").lower()
BOT_TOKEN = _setting("BOT_TOKEN")
DUP_WINDOW = 15 * 60         # same levels from another channel within 15 min = a copy

book = ChannelBook(Blob(BASE, "channels.json"), START_CHANNELS)
seen_markets = markets.Seen(Blob(BASE, "markets.json"))     # markets the channels trade -> chart buttons
results = ResultsBook(Blob(BASE, "results.json"))

TG = telegram_reader.TelegramConfig(
    api_id=_setting("TELEGRAM_API_ID"),
    api_hash=_setting("TELEGRAM_API_HASH"),
    channel=(book.names() or ["-"])[0],
    session_path=BASE / "telegram_session",
    session_string=_setting("TELEGRAM_SESSION"),
    device="Render" if HOSTED else "Mac",
    poll_seconds=POLL_SECONDS,
)


def _ts(iso):
    """ISO time text -> seconds since 1970 (None if missing)."""
    try:
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return None


def _is_today(iso):
    ts = _ts(iso)
    return ts is not None and datetime.fromtimestamp(ts).date() == datetime.now().date()


def _reward_risk(sig):
    """TP1 distance divided by SL distance (e.g. 1.5 = TP1 is 1.5x as far as the SL)."""
    try:
        mid, sl, tp = float(sig["entry_mid"]), float(sig["sl"]), float(sig["tp1"])
        risk = abs(mid - sl)
        return round(abs(tp - mid) / risk, 2) if risk else None
    except (KeyError, TypeError, ValueError):
        return None


bridge = mt5_bridge.Bridge(Blob(BASE, "bot_orders.json"), Blob(BASE, "bot_state.json"),
                           Blob(BASE, "bot_settings.json"), mode=BOT_MODE)

bridge.market_names = lambda: list(dict.fromkeys(
    seen_markets.tabs() + [n for _, group in markets.CATALOG for n in group]))

# Prices for trade tracking: Finnhub if a key is set, otherwise straight from MetaTrader 5 (no key needed).
PRICES_FROM_MT5 = not FINNHUB_API_KEY and BOT_MODE != "off"
tracker = price_tracker.Tracker(
    PRICE_SYMBOLS, TRADES_FILE,
    backfill=price_feed.finnhub_backfill(FINNHUB_API_KEY, PRICE_SYMBOLS) if FINNHUB_API_KEY else None,
    on_outcome=results.set_outcome, any_market=PRICES_FROM_MT5, source="mt5" if PRICES_FROM_MT5 else "finnhub")


def _mt5_prices(rows):
    """New prices from the MT5 bot: (market, price, lowest, highest since its last report)."""
    now = time.time()
    for market, price, low, high in rows:
        ticks = [(now, price)] if low == high == price else [(now - 0.002, low), (now - 0.001, high), (now, price)]
        tracker.on_market_ticks(market, ticks)


def _watch_mt5_prices():
    """Keeps the "Prices" box honest: live while MT5 sends prices, waiting when it stops."""
    wait = "Prices come from MetaTrader 5. Start it with: bash start.command"
    closed = "MetaTrader 5 is connected, but no market is moving right now."
    was_connected = False
    tracker.set_feed("connecting", "Waiting for MetaTrader 5", wait)
    while True:
        live = time.time() - bridge.prices_at < 30
        connected = live or time.time() - bridge.state.get("seen_at", 0) < 20
        if live:
            want = ("connected", "Live", "Live prices from MetaTrader 5")
        elif connected:
            want = ("warning", "Markets closed", closed)
        else:
            want = ("warning" if was_connected or tracker.feed.get("state") == "warning" else "connecting",
                    "Waiting for MetaTrader 5", wait)
        if was_connected and not connected:
            tracker.on_disconnected()          # open trades now have a gap until prices return
        if (tracker.feed.get("state"), tracker.feed.get("title")) != want[:2]:
            tracker.set_feed(*want)
        was_connected = connected
        time.sleep(3)



# ------------------------------------------------------------------ store --
class Store:
    """Keeps signals in memory and in signals.json, keyed by 'channel/message number'."""

    def __init__(self):
        self.lock = threading.Lock()
        self.signals = {}
        self.status = {"source": SOURCE, "state": "connecting", "title": "Starting…", "detail": "", "hosted": HOSTED}
        try:
            for s in json.loads(SIGNALS_FILE.read_text(encoding="utf-8")):
                if "/" not in str(s.get("id")):                      # from the one-channel version
                    s["msg_id"], s["id"] = s["id"], "%s/%s" % (s.get("channel"), s["id"])
                s.setdefault("symbol", "NAS100")
                s.setdefault("symbol_guessed", False)
                if s.get("raw") and s.get("source") != "chart":
                    # Read saved messages again with the current parser, so parser fixes
                    # also correct (or remove) signals saved earlier.
                    fresh = parse_signal(s["raw"], guess_symbol_from_price=GUESS_SYMBOL)
                    if fresh is None:
                        continue
                    s.update(fresh)
                    s["rr"] = _reward_risk(s)
                self.signals[s["id"]] = s
        except Exception:
            self.signals = {}

    def on_text(self, channel, msg_id, text, posted_at, link, live=True):
        """From the Telegram reader. Returns True if the text is a signal (new or already known)."""
        sig = parse_signal(text, guess_symbol_from_price=GUESS_SYMBOL)
        if not sig:
            # "XTIUSD looking bearish" is not a signal, but that market still gets a chart button.
            seen_markets.note(markets.mentioned(text), _ts(posted_at))
            return False
        self.add_signal(sig, channel, msg_id, text, posted_at, link, live)
        return True

    def on_picture(self, channel, msg_id, image, context, posted_at, link):
        """A new chart picture from Telegram: read the trade from it (if a picture key is set)."""
        if not ANTHROPIC_API_KEY:
            print("%s  @%s  chart picture skipped — add ANTHROPIC_API_KEY to read pictures" % (
                time.strftime("%H:%M:%S"), channel))
            return
        try:
            sig, note = image_signals.read_chart(image, context, ANTHROPIC_API_KEY, IMAGE_MODEL)
        except Exception as e:
            sig, note = None, "Picture reader failed: %s" % e
        if not sig:
            print("%s  @%s  chart picture: %s" % (time.strftime("%H:%M:%S"), channel, note))
            return
        sig["source"] = "chart"
        sig["note"] = note
        self.add_signal(sig, channel, msg_id, (context or "") + "\n[read from a chart picture]", posted_at, link,
                        live=True)

    def add_message(self, channel, msg_id, text, posted_at, link, live=True):
        """Parse a text and store it if it is a signal. Returns True if it was new or changed."""
        sig = parse_signal(text, guess_symbol_from_price=GUESS_SYMBOL)
        return bool(sig) and self.add_signal(sig, channel, msg_id, text, posted_at, link, live)

    def add_signal(self, sig, channel, msg_id, text, posted_at, link, live=True):
        """live=True: the message just arrived (alerts and the MT5 bot). False: loaded from history."""
        key = "%s/%s" % (channel, msg_id)
        posted_ts = _ts(posted_at)
        seen_markets.note(sig.get("symbol"), posted_ts)
        sig.setdefault("source", "text")
        sig.update({"id": key, "msg_id": msg_id, "channel": channel, "posted_at": posted_at,
                    "link": link, "raw": (text or "")[:1500], "rr": _reward_risk(sig),
                    "received_at": datetime.now(timezone.utc).isoformat(),
                    "live": bool(live and posted_ts and time.time() - posted_ts < ALERT_MAX_AGE)})
        with self.lock:
            old = self.signals.get(key)
            if old and all(old.get(k) == sig.get(k) for k in ("symbol", "side", "entry", "sl", "tp1")):
                return False
            if old:                       # an edited message is never "brand new" again
                sig["received_at"], sig["live"] = old.get("received_at"), old.get("live", False)
            # A copy of a signal another channel posted in the last 15 minutes?
            copy_of = None
            if posted_ts:
                for o in self.signals.values():
                    if (o["id"] != key           # the same trade again (another channel, or a repeat post)
                            and all(o.get(k) == sig.get(k) for k in ("symbol", "side", "entry", "sl", "tp1"))
                            and 0 <= posted_ts - (_ts(o.get("posted_at")) or 0) <= DUP_WINDOW):
                        copy_of = o["id"]
                        break
            self.signals[key] = sig
            keep = sorted(self.signals, key=lambda k: _ts(self.signals[k].get("posted_at")) or 0,
                          reverse=True)[:MAX_SIGNALS]
            self.signals = {k: self.signals[k] for k in keep}
            data = list(self.signals.values())
        SIGNALS_FILE.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
        if posted_ts:
            results.record_signal(key, channel, sig["symbol"], sig["side"], posted_ts, sig["rr"])
            tracker.add_signal(sig, posted_ts)
        sent = ""
        # Brand-new, complete signals go to the MT5 bot (copies of another channel's signal don't).
        if sig.get("live") and not old and not copy_of and posted_ts and sig.get("levels_ok"):
            oid = bridge.offer(sig, key, posted_ts)
            sent = "  -> MT5 bot (order %s)" % oid if oid else ""
        print("%s  @%s  %s %s  entry %s  SL %s  TP1 %s%s%s" % (
            time.strftime("%H:%M:%S"), channel, sig["symbol"], sig["side"], sig["entry"], sig["sl"], sig["tp1"],
            "  [chart picture]" if sig["source"] == "chart" else "", sent))
        return True

    def set_status(self, state, title, detail, **extra):
        if HOSTED:   # online there is no .env file or Terminal: point to Render's settings instead
            detail = detail.replace("the .env file, then restart the app", "Render → Environment (it restarts by itself)")
            detail = detail.replace("in .env", "in Render → Environment")
        with self.lock:
            self.status = dict(source=SOURCE, state=state, title=title, detail=detail, hosted=HOSTED,
                               updated_at=datetime.now(timezone.utc).isoformat(), **extra)

    def track_today(self):
        """At start-up: make sure every signal from today is being tracked and counted."""
        with self.lock:
            todays = [s for s in self.signals.values() if _is_today(s.get("posted_at"))]
        for s in todays:
            if s.get("entry_mid") is None:                  # saved by an older version
                nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", str(s.get("entry")))]
                s["entry_mid"] = sum(nums) / len(nums) if nums else None
                s["rr"] = _reward_risk(s)
            results.record_signal(s["id"], s["channel"], s["symbol"], s["side"], _ts(s["posted_at"]), s.get("rr"))
            tracker.add_signal(s, _ts(s["posted_at"]))
            t = tracker.trades.get(s["id"])
            if t and t["outcome"]:
                results.set_outcome(s["id"], t["outcome"])

    def snapshot(self):
        """Today's signals from followed channels (Mac's local day), newest first, with trade status."""
        fields = ("id", "channel", "symbol", "symbol_guessed", "side", "entry", "sl", "tp1", "rr",
                  "levels_ok", "posted_at", "received_at", "live", "link", "source", "note")
        followed = {n.lower(): n for n in book.names()}
        with self.lock:
            todays = [s for s in self.signals.values()
                      if _is_today(s.get("posted_at")) and str(s.get("channel")).lower() in followed]
            status = dict(self.status)
        todays.sort(key=lambda s: (_ts(s["posted_at"]) or 0, s["id"]), reverse=True)
        stats = results.stats()
        titles = {c["name"].lower(): c for c in book.list()}
        out = []
        for s in todays:
            item = {k: s.get(k) for k in fields}
            item["trade"] = tracker.view(s["id"])
            ch = titles.get(s["channel"].lower(), {})
            item["channel_title"] = ch.get("title") or s["channel"]
            item["channel_scam"] = ch.get("scam", False)
            item["rating"] = stats.get(s["channel"].lower())
            item["bot"] = bridge.action_for(s["id"])
            # Same signal already posted by another channel? (copy-paste channels are common)
            ts = _ts(s["posted_at"])
            earlier = [o for o in todays if o["channel"].lower() != s["channel"].lower()
                       and all(o.get(k) == s.get(k) for k in ("symbol", "side", "entry", "sl", "tp1"))
                       and 0 <= ts - (_ts(o["posted_at"]) or 0) <= DUP_WINDOW and o["id"] != s["id"]]
            if earlier:
                first = min(earlier, key=lambda o: _ts(o["posted_at"]))
                if (_ts(first["posted_at"]), first["id"]) < (ts, s["id"]):
                    item["dup_of"] = {"channel": first["channel"],
                                      "minutes": int((ts - _ts(first["posted_at"])) // 60)}
            out.append(item)
        b = bridge.overview()
        bot = {k: b[k] for k in ("mode", "enabled", "connected", "last_seen_age")}
        bot["can_start"] = CAN_START_MT5
        bot["stats"] = b["stats"]
        bot["symbols"] = {x["market"]: x["mt5"] for x in b["symbols"]} if b["connected"] else {}
        return {"signals": out, "status": status, "prices": tracker.markets(), "bot": bot,
                "markets": seen_markets.tabs(),
                "server_time": datetime.now(timezone.utc).isoformat()}


store = Store()

# Trades saved by the one-channel version used plain message numbers: give them their channel.
for _k in [k for k in tracker.trades if "/" not in k]:
    _t = tracker.trades.pop(_k)
    _match = [sid for sid, sg in store.signals.items() if str(sg.get("msg_id")) == _k]
    if len(_match) == 1:
        _t["id"] = _match[0]
        tracker.trades[_t["id"]] = _t


def channel_overview():
    """All followed channels with Telegram info and measured results, best first."""
    stats = results.stats()
    rows = []
    for c in book.list():
        s = stats.get(c["name"].lower()) or {"signals": 0, "tp": 0, "sl": 0, "unclear": 0, "decided": 0,
                                             "win_rate": None, "avg_r": None, "rated": False, "top": False}
        rows.append(dict(c, **s))
    rows.sort(key=lambda r: (not r["rated"], -(r["avg_r"] if r["avg_r"] is not None else -99), -r["decided"]))
    return {"channels": rows, "min_decided": MIN_DECIDED, "window_days": WINDOW_DAYS,
            "source": SOURCE, "can_search": SOURCE == "telegram"}


# ----------------------------- optional: public web pages, no Telegram login --
def _count(text):
    t = (text or "").strip().upper().replace(",", "")
    mult = 1000 if t.endswith("K") else 1000000 if t.endswith("M") else 1
    try:
        return int(float(t.rstrip("KM")) * mult)
    except ValueError:
        return None


def run_web_reader():
    import requests
    from bs4 import BeautifulSoup

    headers = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 "
                             "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"}
    seen_once = set()             # the first read of each channel is history: no alerts for it
    while True:
        names, ok = book.names(), 0
        for name in names:
            try:
                r = requests.get("https://t.me/s/" + name, headers=headers, timeout=20)
                r.raise_for_status()
                soup = BeautifulSoup(r.text, "html.parser")
                msgs = soup.select("div.tgme_widget_message[data-post]")
                if not msgs and "tgme_channel_info" not in r.text:
                    book.update(name, status="error", error="No public web page for this channel.")
                    continue
                info = {"status": "ok", "error": ""}
                title = soup.select_one(".tgme_channel_info_header_title")
                if title:
                    info["title"] = title.get_text(strip=True)
                for counter in soup.select(".tgme_channel_info_counter"):
                    kind = counter.select_one(".counter_type")
                    if kind and ("subscriber" in kind.get_text() or "member" in kind.get_text()):
                        info["followers"] = _count(counter.select_one(".counter_value").get_text())
                book.update(name, **info)
                for msg in msgs:
                    try:
                        msg_id = int(msg["data-post"].rsplit("/", 1)[1])
                    except (ValueError, IndexError):
                        continue
                    text_el = None
                    for el in msg.select("div.js-message_text"):
                        if not el.find_parent(class_="tgme_widget_message_reply"):
                            text_el = el
                    if text_el is None:
                        continue
                    for br in text_el.find_all("br"):
                        br.replace_with("\n")
                    t = msg.select_one("time[datetime]")
                    store.add_message(name, msg_id, text_el.get_text(), t["datetime"] if t else None,
                                      "https://t.me/%s/%d" % (name, msg_id), live=name in seen_once)
                seen_once.add(name)
                ok += 1
            except Exception as e:
                book.update(name, status="error", error="Can't reach this page (%s)" % type(e).__name__)
            time.sleep(1)
        if not names:
            store.set_status("warning", "No channels", "Add a channel in the Channels tab on the right.")
        elif ok:
            store.set_status("connected", "Public pages (no login)",
                             "Reading the public pages of %d channel%s every %d s. For a real Telegram "
                             "connection set SIGNAL_SOURCE=telegram." % (ok, "" if ok == 1 else "s", POLL_SECONDS),
                             last_check_at=datetime.now(timezone.utc).isoformat(), check_every=POLL_SECONDS + len(names))
        else:
            store.set_status("warning", "No connection", "Can't read any channel page right now. Retrying…")
        time.sleep(POLL_SECONDS)


# ------------------------------------------------------------- start-up --
reader = None


def start_prices():
    """Starts the live price feed used for trade tracking (read-only, no broker)."""
    store.track_today()
    if PRICES_FROM_MT5:
        bridge.on_prices = _mt5_prices
        threading.Thread(target=_watch_mt5_prices, daemon=True).start()
        print("  Prices: from MetaTrader 5 (live while the MT5 bot is connected).")
        return
    if not FINNHUB_API_KEY:
        tracker.set_feed("off", "Not set up",
                         "Add FINNHUB_API_KEY in %s to track trades." % ("Render → Environment" if HOSTED else ".env (README.txt, Part 4)"))
        print("  Prices: not set up — trades will show UNKNOWN. (How to: README.txt, Part 4)")
        return
    price_feed.FinnhubFeed(FINNHUB_API_KEY, tracker).start()


def start_bot_bridge():
    if BOT_MODE == "files":
        threading.Thread(target=bridge.run_file_loop, daemon=True).start()
        print("  MT5 bot: sharing trades through MT5's Common/Files/SignalBoard folder%s" % (
            "" if bridge.enabled() else " (switched OFF on the page)"))
    elif BOT_MODE == "web":
        print("  MT5 bot: web mode — %s" % ("ready" if BOT_TOKEN else "set BOT_TOKEN to allow the EA to connect"))


def start_reading(interactive):
    """Checks the setup, logs in if needed (in Terminal), then starts listening."""
    global reader
    start_prices()
    start_bot_bridge()
    if SOURCE == "web":
        threading.Thread(target=run_web_reader, daemon=True).start()
        return

    problem = TG.problem()
    if problem:
        help_key, title, detail = problem
        store.set_status("setup" if help_key == "setup" else "error", title, detail, help=help_key)
        print("\n  Telegram: %s\n  %s\n  (How to: README.txt, Part 1 and Part 2)\n" % (title, detail))
        return

    if interactive:
        ok, message = telegram_reader.interactive_login(TG)
        print("  Telegram: " + message)
        if not ok:
            help_key = "credentials" if "API" in message else "login"
            store.set_status("error", "Login failed", message, help=help_key)
            return

    store.set_status("connecting", "Connecting…", "Connecting to Telegram…")
    reader = telegram_reader.Reader(TG, book, store.on_text, store.set_status,
                                    on_picture=store.on_picture, picture_wanted=image_signals.worth_reading)
    threading.Thread(target=reader.run_forever, daemon=True).start()


# -------------------------------------------------------------- website --
app = Flask(__name__)


def _password_ok():
    auth = request.authorization
    given = (auth.password if auth and auth.password else "") or ""
    return bool(BOARD_PASSWORD) and hmac.compare_digest(given.encode(), BOARD_PASSWORD.encode())


@app.before_request
def guard():
    if request.path == "/healthz":                   # keep-awake pings and Render's health check
        return None
    if request.path in ("/api/bot/feed", "/api/bot/report"):
        # The MT5 EA (web mode) proves itself with BOT_TOKEN, not the board password.
        given = request.headers.get("X-Bot-Token", "")
        if BOT_MODE != "web" or not BOT_TOKEN or not hmac.compare_digest(given.encode(), BOT_TOKEN.encode()):
            abort(403)
        return None
    if HOSTED:
        # Online: everything needs the board password (any user name).
        if not BOARD_PASSWORD:
            return Response("This board is locked: set BOARD_PASSWORD in Render (Environment), then redeploy.",
                            status=503, mimetype="text/plain")
        if not _password_ok():
            return Response("Password required.", status=401, mimetype="text/plain",
                            headers={"WWW-Authenticate": 'Basic realm="NAS100 Signal Board", charset="UTF-8"'})
    else:
        # On the Mac: only this Mac's own browser may use the app.
        host = (request.host or "").split(":")[0]
        if host not in ("127.0.0.1", "localhost"):
            abort(403)
    # Changes must come from the board's own page (blocks other websites from sending them).
    if request.method != "GET" and request.headers.get("X-Board") != "1":
        abort(403)


@app.after_request
def no_cache_api(resp):
    if request.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


@app.route("/healthz")
def healthz():
    # Deliberately tiny: no signals, names or keys — anyone can call this.
    return jsonify({"ok": True})


@app.route("/")
def home():
    return render_template("index.html", charts=CHARTS, catalog=markets.CATALOG)


@app.route("/api/signals")
def api_signals():
    return jsonify(store.snapshot())


@app.route("/api/channels", methods=["GET"])
def api_channels():
    return jsonify(channel_overview())


@app.route("/api/channels", methods=["POST"])
def api_add_channel():
    ok, message = book.add((request.get_json(silent=True) or {}).get("name", ""))
    return jsonify({"ok": ok, "message": message}), (200 if ok else 400)


@app.route("/api/channels/<name>", methods=["DELETE"])
def api_remove_channel(name):
    ok, message = book.remove(name)
    return jsonify({"ok": ok, "message": message}), (200 if ok else 404)


# The "Start the bot" button: only on the Mac that runs the board and has MetaTrader 5 installed.
CAN_START_MT5 = (not HOSTED and BOT_MODE == "files" and sys.platform == "darwin"
                 and os.path.isdir("/Applications/MetaTrader 5.app"))
_mt5_started = {"at": 0}


def _bot_overview():
    out = bridge.overview()
    out["can_start"] = CAN_START_MT5
    return out


@app.route("/api/bot", methods=["GET"])
def api_bot():
    return jsonify(_bot_overview())


@app.route("/api/bot/start", methods=["POST"])
def api_bot_start():
    """Opens MetaTrader 5 with the bot attached (mt5_launch.py). If MT5 is open without the bot,
    it is closed and reopened with it. Places no trades by itself."""
    if not CAN_START_MT5:
        return jsonify({"error": "This only works on the Mac that runs the board."}), 400
    if time.time() - _mt5_started["at"] < 90:
        return jsonify({"ok": True, "message": "Already starting — give it a minute."})
    _mt5_started["at"] = time.time()
    subprocess.Popen([sys.executable, str(BASE / "mt5_launch.py"), "--attach"], cwd=str(BASE),
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                     start_new_session=True)
    print("%s  MetaTrader 5 started with the bot from the page" % time.strftime("%H:%M:%S"))
    return jsonify({"ok": True, "message": "Opening MetaTrader 5 with the bot — about a minute."})


@app.route("/api/bot", methods=["POST"])
def api_bot_switch():
    body = request.get_json(silent=True) or {}
    if "enabled" in body:
        on = bool(body.get("enabled"))
        bridge.set_enabled(on)
        print("%s  MT5 bot switched %s on the page" % (time.strftime("%H:%M:%S"), "ON" if on else "OFF"))
    if isinstance(body.get("symbol"), dict):            # "NAS100 is called USTEC in my MT5"
        sym = body["symbol"]
        if not bridge.set_symbol(sym.get("market"), sym.get("mt5")):
            return jsonify({"error": "That name can't be used."}), 400
        print("%s  MT5 name for %s set to %r on the page" % (time.strftime("%H:%M:%S"), sym.get("market"), sym.get("mt5")))
    return jsonify(_bot_overview())


@app.route("/api/bot/feed")
def api_bot_feed():
    return Response(bridge.feed_text(), mimetype="text/plain")


@app.route("/api/bot/report", methods=["POST"])
def api_bot_report():
    bridge.ingest(request.get_data(as_text=True)[:500000], where="web")
    return Response("OK", mimetype="text/plain")


@app.route("/api/discover")
def api_discover():
    q = (request.args.get("q") or "").strip()[:64]
    if len(q) < 3:
        return jsonify({"ok": False, "message": "Type at least 3 letters."}), 400
    if SOURCE != "telegram" or reader is None:
        return jsonify({"ok": False, "message": "Search needs the Telegram connection (SIGNAL_SOURCE=telegram)."}), 400
    try:
        found = reader.search(q)
    except Exception as e:
        return jsonify({"ok": False, "message": "Search failed: %s" % str(e)[:150]}), 502
    followed = {n.lower() for n in book.names()}
    for f in found:
        f["followed"] = f["name"].lower() in followed
    return jsonify({"ok": True, "results": found})


def run_online():
    """Render: listen on all addresses with a production web server (waitress)."""
    from waitress import serve
    print("NAS100 Signal Board (online) on port %d — storage: %s — password %s" % (
        PORT, backend_name(), "set" if BOARD_PASSWORD else "MISSING (board locked)"), flush=True)
    start_reading(interactive=False)
    serve(app, host="0.0.0.0", port=PORT, threads=8)


if __name__ == "__main__":
    if HOSTED:
        run_online()
        sys.exit(0)
    logging.getLogger("werkzeug").setLevel(logging.ERROR)   # keep Terminal quiet
    import flask.cli
    flask.cli.show_server_banner = lambda *a, **k: None

    url = "http://127.0.0.1:%d" % PORT
    start_reading(interactive=sys.stdin.isatty())
    print("")
    print("  NAS100 Signal Board is running:  %s" % url)
    print("  Following: %s" % ", ".join("@" + n for n in book.names()))
    print("  Keep this window open. To stop: press Control + C")
    print("")
    if OPEN_BROWSER:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    import atexit
    atexit.register(tracker.save_now)
    try:
        app.run(host="127.0.0.1", port=PORT, debug=False, threaded=True)
    except OSError as e:
        print("Could not start on port %d (%s). Change PORT in .env to e.g. 8766 and try again." % (PORT, e))
