"""
Live prices from Finnhub (free API key, https://finnhub.io).

Uses Finnhub's real-time WebSocket. The default symbols are OANDA's
NAS100, XAUUSD and US30 prices — the same source as the default chart.
Read-only data: this is not a broker connection and cannot trade.
"""
import json
import threading
import time

import requests

WS_URL = "wss://ws.finnhub.io"
REST_URL = "https://finnhub.io/api/v1"


class FinnhubFeed:
    def __init__(self, api_key, tracker, url=WS_URL):
        self.key = api_key.strip()
        self.tracker = tracker
        self.url = url
        self.symbols = list(tracker.symbols.values())
        self.ws = None

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        import websocket

        delay = 5
        while True:
            self.fatal = None
            self.tracker.set_feed("connecting", "Connecting…", "Connecting to Finnhub…")
            started = time.time()
            self.ws = websocket.WebSocketApp(
                "%s?token=%s" % (self.url, self.key),
                on_open=self._on_open, on_message=self._on_message, on_error=self._on_error)
            try:
                self.ws.run_forever(ping_interval=20, ping_timeout=10)
            except Exception as e:
                self._on_error(None, e)
            self.tracker.on_disconnected()
            if self.fatal:
                self.tracker.set_feed("error", self.fatal[0], self.fatal[1])
                time.sleep(300)
                continue
            if time.time() - started > 120:
                delay = 5
            self.tracker.set_feed("warning", "Reconnecting…",
                                  "Lost the price feed. Trying again in %d s…" % delay)
            time.sleep(delay)
            delay = min(delay * 2, 60)

    def _on_open(self, ws):
        for s in self.symbols:
            ws.send(json.dumps({"type": "subscribe", "symbol": s}))
        self.tracker.set_feed("connected", "Live", "Connected to Finnhub")

    def _on_message(self, ws, raw):
        try:
            msg = json.loads(raw)
        except ValueError:
            return
        kind = msg.get("type")
        if kind == "trade":
            by_symbol = {}
            for d in msg.get("data") or []:
                try:
                    by_symbol.setdefault(d["s"], []).append((d["t"] / 1000.0, float(d["p"])))
                except (KeyError, TypeError, ValueError):
                    continue
            for sym, ticks in by_symbol.items():
                self.tracker.on_ticks(sym, ticks)
        elif kind == "error":
            text = str(msg.get("msg", "unknown error"))
            if "key" in text.lower() or "token" in text.lower() or "auth" in text.lower():
                self.fatal = ("API key rejected", "Finnhub says: %s. Check FINNHUB_API_KEY in .env." % text)
                ws.close()
            else:
                self.tracker.set_feed("warning", "Feed message", "Finnhub says: %s" % text[:150])

    def _on_error(self, ws, err):
        code = getattr(err, "status_code", None)
        if code in (401, 403):
            self.fatal = ("API key rejected", "Finnhub refused the key (HTTP %s). Check FINNHUB_API_KEY in .env." % code)
        elif code == 429:
            self.fatal = ("Too many connections",
                          "Finnhub allows one connection per free key. Close other apps using this key.")


def finnhub_backfill(api_key, symbols):
    """
    Returns a function that fetches 1-minute bars to fill a gap, or None when
    bars are not available (then the trade is shown as UNKNOWN — never guessed).
    """
    def fetch(market, start, end):
        r = requests.get(REST_URL + "/forex/candle", timeout=6, params={
            "symbol": symbols[market], "resolution": "1",
            "from": int(start) - 60, "to": int(end) + 60, "token": api_key})
        if r.status_code != 200:
            return None
        d = r.json()
        if d.get("s") != "ok" or not d.get("t"):
            return None
        return list(zip(d["t"], d["h"], d["l"]))
    return fetch
