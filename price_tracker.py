"""
Trade tracking: follows each signal with live prices and decides
ACTIVE, TP1 HIT, STOP LOSS HIT, UNCLEAR or UNKNOWN.

Read-only. It never places orders and never talks to a broker.

How it stays honest
  * It only judges a trade for time periods where it actually received prices.
  * If prices are missing for a while (Mac asleep, internet down, app closed),
    that period is a "gap". The tracker tries to fill the gap with 1-minute
    price bars. If it can't, the trade becomes UNKNOWN — it does not guess.
  * If TP1 and SL were both reached inside the same 1-minute bar, or a level
    was reached after a gap, the order of events is unknown -> UNCLEAR.
"""
import json
import threading
import time
from collections import deque
from datetime import datetime

STALE_SECONDS = 60          # no tick for this long -> "no price movement"
BUFFER_SECONDS = 30 * 60    # keep recent ticks, to check signals that arrive late


def _hm(ts):
    return datetime.fromtimestamp(ts).strftime("%H:%M")


def _local_day(ts):
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d")


def _num(s):
    return float(str(s).replace(" ", ""))


class Tracker:
    def __init__(self, symbols, state_file, backfill=None, on_outcome=None, any_market=False, source="finnhub"):
        self.any_market = any_market                       # True: track every market that gets a price
        self.source = source                               # "finnhub" or "mt5": where prices come from
        self.symbols = dict(symbols)                       # market -> feed symbol
        self.state_file = state_file
        self.backfill = backfill                           # (market, start, end) -> [(t, high, low)] or None
        self.on_outcome = on_outcome                       # (trade_id, "TP1"/"SL"/"UNCLEAR") -> None
        self.lock = threading.RLock()
        self.trades = {}
        self.feed = {"state": "off", "title": "Not set up", "detail": ""}
        self.mk = {m: self._fresh_market() for m in self.symbols}
        self._dirty = False
        self._last_save = 0
        self._load()

    @staticmethod
    def _fresh_market():
        # cov_start: time of the first tick in the current connection (None = no live prices now)
        # buf_from:  oldest moment the tick buffer can replay from
        return {"price": None, "tick_at": None, "recv_at": None,
                "cov_start": None, "buf_from": None, "ticks": deque()}

    # ------------------------------------------------------------ signals --
    def add_signal(self, sig, signal_ts):
        """Start (or restart, if the message was edited) tracking a signal."""
        with self.lock:
            tid = str(sig["id"])
            old = self.trades.get(tid)
            levels = (sig["symbol"], sig["side"], sig["entry"], sig["sl"], sig["tp1"])
            if old and tuple(old["levels"]) == levels:
                return
            if not self._market(sig["symbol"]):
                return
            t = {"id": tid, "market": sig["symbol"], "side": sig["side"], "levels": list(levels),
                 "sl": _num(sig["sl"]), "tp": _num(sig["tp1"]), "signal_ts": signal_ts,
                 "outcome": None, "result_ts": None, "result_price": None, "reason": "",
                 "gap_from": None, "gaps": [], "uncertain": False, "covered_until": None}
            self.trades[tid] = t
            m = self.mk[t["market"]]

            if m["cov_start"] is not None and m["buf_from"] is not None and m["buf_from"] <= signal_ts:
                # We were receiving prices when the signal was posted: check from that moment.
                before = [p for (ts, p) in m["ticks"] if ts <= signal_ts]
                t["covered_until"] = signal_ts
                if before and self._crossed(t, before[-1]):
                    self._set_outcome(t, "UNCLEAR", signal_ts, before[-1],
                                      "Price was already past %s when the signal was posted."
                                      % self._crossed(t, before[-1]))
                else:
                    for ts, p in list(m["ticks"]):
                        if ts > signal_ts and t["outcome"] is None:
                            self._evaluate(t, ts, p)
            else:
                # We did not see prices from the signal's time.
                t["gap_from"] = signal_ts
                if m["cov_start"] is not None:
                    start_live = m["buf_from"]
                    self._resolve_gap(t, signal_ts, start_live)
                    for ts, p in list(m["ticks"]):
                        if ts >= start_live and t["outcome"] is None:
                            self._evaluate(t, ts, p)
            self._dirty = True
            self._save()

    # -------------------------------------------------------------- prices --
    def _market(self, market):
        """The market's price book. Markets are added as they come when any_market is on."""
        if market not in self.mk:
            if not self.any_market or not market:
                return None
            self.symbols.setdefault(market, market)
            self.mk[market] = self._fresh_market()
        return self.mk[market]

    def on_ticks(self, feed_symbol, ticks):
        """ticks: list of (timestamp_seconds, price) from the live feed."""
        market = next((m for m, s in self.symbols.items() if s == feed_symbol), None)
        self.on_market_ticks(market, ticks)

    def on_market_ticks(self, market, ticks):
        """Same, by market name ("NAS100")."""
        if market is None or not ticks:
            return
        with self.lock:
            m = self._market(market)
            if m is None:
                return
            for ts, p in sorted(ticks):
                if m["cov_start"] is None:
                    # First price since (re)connecting: settle the gap of every open trade.
                    m["cov_start"] = m["buf_from"] = ts
                    for t in self._open(market):
                        if t["gap_from"] is not None:
                            self._resolve_gap(t, t["gap_from"], ts)
                m["ticks"].append((ts, p))
                while m["ticks"] and m["ticks"][0][0] < ts - BUFFER_SECONDS:
                    m["ticks"].popleft()
                    m["buf_from"] = m["ticks"][0][0] if m["ticks"] else ts
                m["price"], m["tick_at"], m["recv_at"] = p, ts, time.time()
                for t in self._open(market):
                    if ts > t["signal_ts"] and t["gap_from"] is None:
                        self._evaluate(t, ts, p)
            self._save()

    def on_disconnected(self):
        """The feed dropped: from now on, open trades are in a gap until prices return."""
        with self.lock:
            for market, m in self.mk.items():
                for t in self._open(market):
                    if t["gap_from"] is None:
                        t["gap_from"] = t["covered_until"] or t["signal_ts"]
                        self._dirty = True
                ticks_were = m["price"], m["tick_at"]
                self.mk[market] = self._fresh_market()
                self.mk[market]["price"], self.mk[market]["tick_at"] = ticks_were
            self._save(force=True)

    def set_feed(self, state, title, detail=""):
        with self.lock:
            since = self.feed.get("since") if self.feed.get("state") == state else time.time()
            self.feed = {"state": state, "title": title, "detail": detail, "since": since, "source": self.source}

    # ------------------------------------------------------------- logic --
    def _open(self, market):
        return [t for t in self.trades.values() if t["market"] == market and t["outcome"] is None]

    @staticmethod
    def _crossed(t, p):
        if t["side"] == "BUY":
            return "TP1" if p >= t["tp"] else "SL" if p <= t["sl"] else None
        return "TP1" if p <= t["tp"] else "SL" if p >= t["sl"] else None

    def _set_outcome(self, t, outcome, ts, price, reason=""):
        t.update(outcome=outcome, result_ts=ts, result_price=price, reason=reason, gap_from=None)
        self._dirty = True
        if self.on_outcome:
            try:
                self.on_outcome(t["id"], outcome)
            except Exception:
                pass

    def _evaluate(self, t, ts, p):
        hit = self._crossed(t, p)
        t["covered_until"] = ts
        if not hit:
            return
        if t["uncertain"]:
            g = t["gaps"][0]
            other = "SL" if hit == "TP1" else "TP1"
            self._set_outcome(t, "UNCLEAR", ts, p,
                              "Price reached %s at %s, but prices were missing %s–%s, so %s may have "
                              "been hit first." % (hit, _hm(ts), _hm(g[0]), _hm(g[1]), other))
        else:
            self._set_outcome(t, hit, ts, p)

    def _resolve_gap(self, t, start, end):
        """Prices are missing between start and end. Fill with 1-minute bars if possible."""
        t["gap_from"] = None
        self._dirty = True
        if end - start < 1:
            return
        bars = None
        if self.backfill:
            try:
                bars = self.backfill(t["market"], start, end)
            except Exception:
                bars = None
        if bars is None:
            t["uncertain"] = True
            t["gaps"].append([start, end])
            return
        for bar_t, high, low in sorted(bars):
            if bar_t + 60 <= start or bar_t >= end:
                continue
            if t["side"] == "BUY":
                hit_tp, hit_sl = high >= t["tp"], low <= t["sl"]
            else:
                hit_tp, hit_sl = low <= t["tp"], high >= t["sl"]
            if hit_tp and hit_sl:
                self._set_outcome(t, "UNCLEAR", bar_t, None,
                                  "TP1 and SL were both reached in the same minute (%s). Without tick data "
                                  "the order is unknown." % _hm(bar_t))
                return
            if hit_tp or hit_sl:
                hit = "TP1" if hit_tp else "SL"
                if bar_t < t["signal_ts"]:
                    self._set_outcome(t, "UNCLEAR", bar_t, None,
                                      "%s was reached in the same minute the signal was posted (%s) — "
                                      "maybe before the signal." % (hit, _hm(bar_t)))
                else:
                    self._set_outcome(t, hit, bar_t, None, "Found in 1-minute price bars (exact time not known).")
                return
        t["covered_until"] = end

    # ----------------------------------------------------------- display --
    def view(self, tid):
        """Status for one signal, ready for the website."""
        with self.lock:
            t = self.trades.get(str(tid))
            if t is None:
                return None
            m = self._market(t["market"]) or self._fresh_market()
            live = m["cov_start"] is not None
            out = {"status": None, "reason": t["reason"], "result_ts": t["result_ts"],
                   "result_price": t["result_price"], "price": m["price"] if live else None,
                   "quiet_for": None}
            if t["outcome"] == "TP1":
                out["status"] = "TP1 HIT"
            elif t["outcome"] == "SL":
                out["status"] = "STOP LOSS HIT"
            elif t["outcome"] == "UNCLEAR":
                out["status"] = "UNCLEAR"
            elif t["uncertain"]:
                g = t["gaps"][0]
                out.update(status="UNKNOWN", reason="No price data %s–%s, so a TP1 or SL hit may have been "
                                                    "missed." % (_hm(g[0]), _hm(g[1])))
            elif t["gap_from"] is not None or not live:
                why = {"off": "No price feed set up.", "error": "The price feed is not working."}.get(
                    self.feed["state"], "No live %s price right now." % t["market"])
                if self.source == "mt5" and self.feed["state"] != "connected":
                    why = "Prices come from MetaTrader 5, and it is not connected right now."
                if self.feed["state"] == "connected" and time.time() - self.feed.get("since", 0) > 120:
                    why = ("The price feed has sent no %s prices since %s (market closed, or %s)."
                           % (t["market"], _hm(self.feed["since"]), "your MetaTrader 5 does not have this market"
                              if self.source == "mt5" else "this market is not in your Finnhub plan"))
                out.update(status="UNKNOWN", reason=why)
            else:
                out["status"] = "ACTIVE"
                if m["recv_at"] and time.time() - m["recv_at"] > STALE_SECONDS:
                    out["quiet_for"] = int(time.time() - m["recv_at"])
            return out

    def markets(self):
        with self.lock:
            now = time.time()
            res = {}
            for market, m in self.mk.items():
                if m["cov_start"] is None:
                    state = "none"
                elif m["recv_at"] and now - m["recv_at"] > STALE_SECONDS:
                    state = "quiet"
                else:
                    state = "live"
                res[market] = {"state": state, "price": m["price"],
                               "age": int(now - m["recv_at"]) if m["recv_at"] else None}
            return {"feed": dict(self.feed), "markets": res}

    # --------------------------------------------------------- save/load --
    def _save(self, force=False):
        if not self._dirty or (not force and time.time() - self._last_save < 5):
            return
        today = _local_day(time.time())
        keep = {k: v for k, v in self.trades.items() if _local_day(v["signal_ts"]) == today}
        self.trades = keep
        try:
            self.state_file.write_text(json.dumps({"day": today, "trades": keep}, indent=1))
        except OSError:
            pass
        self._dirty = False
        self._last_save = time.time()

    def save_now(self):
        with self.lock:
            self._dirty = True
            self._save(force=True)

    def _load(self):
        try:
            data = json.loads(self.state_file.read_text())
        except Exception:
            return
        today = _local_day(time.time())
        for k, t in data.get("trades", {}).items():
            if _local_day(t["signal_ts"]) != today:
                continue
            if t["outcome"] is None and t["gap_from"] is None:
                # The app was closed: prices since the last check are missing.
                t["gap_from"] = t["covered_until"] or t["signal_ts"]
            self.trades[k] = t
