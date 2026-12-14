"""
Which markets to show on the board, and which TradingView chart belongs to each.

- chart_symbol("XTIUSD") -> "OANDA:WTICOUSD": the chart shown for a market.
- Seen: remembers every market the followed Telegram channels talk about (signals and
  "XTIUSD looking bearish" posts), so each of them gets its own chart button.
"""
import json
import re
import threading
import time

from signal_parser import CURRENCIES, find_symbol

CHARTS = {
    "NAS100": "OANDA:NAS100USD", "US30": "OANDA:US30USD", "US500": "OANDA:SPX500USD",
    "GER40": "OANDA:DE30EUR", "UK100": "OANDA:UK100GBP", "JP225": "OANDA:JP225USD",
    "XAUUSD": "OANDA:XAUUSD", "XAGUSD": "OANDA:XAGUSD",
    "XTIUSD": "OANDA:WTICOUSD", "XBRUSD": "OANDA:BCOUSD", "XNGUSD": "OANDA:NATGASUSD",
    "BTCUSD": "BITSTAMP:BTCUSD", "ETHUSD": "BITSTAMP:ETHUSD",
}
FOREX = ["EURUSD", "GBPUSD", "USDJPY", "USDCHF", "USDCAD", "AUDUSD", "NZDUSD",
         "EURGBP", "EURJPY", "EURCHF", "EURAUD", "EURCAD", "EURNZD",
         "GBPJPY", "GBPCHF", "GBPAUD", "GBPCAD", "GBPNZD",
         "AUDJPY", "AUDCAD", "AUDCHF", "AUDNZD", "NZDJPY", "NZDCAD", "NZDCHF",
         "CADJPY", "CADCHF", "CHFJPY"]
CRYPTO = ["BTCUSD", "ETHUSD", "SOLUSD", "XRPUSD"]
# Shown in the "More markets" list on the page, in this order.
CATALOG = [
    ("Indices", ["NAS100", "US30", "US500", "GER40", "UK100", "JP225"]),
    ("Gold, silver, oil, gas", ["XAUUSD", "XAGUSD", "XTIUSD", "XBRUSD", "XNGUSD"]),
    ("Forex", FOREX),
    ("Crypto", CRYPTO),
]
DEFAULT_TABS = ["NAS100", "XAUUSD", "US30"]
MAX_TABS = 16
KEEP_DAYS = 60                       # a market nobody mentioned for this long drops off the buttons

_CUR = set(CURRENCIES.split("|"))
_OK = re.compile(r"[A-Z0-9]{2,12}\Z")
# A market name only counts when the message also talks about trading it.
TALK_RE = re.compile(r"(?<![A-Z])(BUY|SELL|LONG|SHORT|BULLISH|BEARISH|ENTRY|TP\d?|SL|STOP\s*LOSS|TARGET|"
                     r"TAKE\s*PROFIT|BREAKOUT|SETUP|ANALYSIS|LOOKING|PIPS)(?![A-Z])")


def chart_symbol(sym, overrides=None):
    """The TradingView chart for a market name."""
    sym = (sym or "").upper()
    if overrides and overrides.get(sym):
        return overrides[sym]
    if sym in CHARTS:
        return CHARTS[sym]
    if len(sym) == 6 and sym[:3] in _CUR and sym[3:] in _CUR:
        return ("OANDA:" if sym in FOREX else "FX_IDC:") + sym
    if sym.endswith("USD") and len(sym) > 3:
        return "BINANCE:%sUSDT" % sym[:-3]              # other crypto
    return sym


def all_charts(overrides=None):
    out = {s: chart_symbol(s, overrides) for _, group in CATALOG for s in group}
    out.update(overrides or {})
    return out


def mentioned(text):
    """The market a message is about, if it talks about trading it. Otherwise None."""
    t = (text or "").upper()
    if not TALK_RE.search(t):
        return None
    sym = find_symbol(t)
    return sym if sym and _OK.match(sym) else None


class Seen:
    """Markets the followed channels trade, newest first. Saved so they survive a restart."""

    def __init__(self, blob):
        self.blob, self.lock, self.data = blob, threading.Lock(), {}
        try:
            self.data = {str(k): float(v) for k, v in json.loads(blob.read_text(encoding="utf-8")).items()
                         if _OK.match(str(k))}
        except Exception:
            self.data = {}

    def note(self, symbol, ts=None):
        symbol = (symbol or "").upper()
        if not _OK.match(symbol):
            return
        ts = float(ts or time.time())
        with self.lock:
            if self.data.get(symbol, 0) >= ts:
                return
            first = symbol not in self.data
            self.data[symbol] = ts
            old = time.time() - KEEP_DAYS * 86400
            self.data = {k: v for k, v in self.data.items() if v >= old or k == symbol}
            text = json.dumps(self.data)
        # Saving every message would be wasteful: save when a market is new, else at most once a minute.
        if first or time.time() - getattr(self, "_saved", 0) > 60:
            self._saved = time.time()
            try:
                self.blob.write_text(text, encoding="utf-8")
            except Exception:
                pass

    def tabs(self, extra=()):
        """Chart buttons: markets the channels trade (most recent first), then the usual three."""
        with self.lock:
            seen = sorted(self.data, key=self.data.get, reverse=True)
        out = []
        for s in list(extra) + seen + DEFAULT_TABS:
            if s and s not in out:
                out.append(s)
        return out[:MAX_TABS]
