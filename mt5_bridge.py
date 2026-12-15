"""
Hands brand-new signals to the MetaTrader 5 Expert Advisor (SignalBoardTrader) and shows
what it did: trades opened or skipped, closed trades, wins, losses and win rate.

Two ways to talk to the EA:
  FILES  (MT5 on the same Mac): text files in MT5's shared "Common/Files/SignalBoard" folder.
         MT5 can't call http://127.0.0.1:8766 (its web function only allows ports 80/443).
  WEB    (EA on a VPS, board online): the EA calls /api/bot/feed and /api/bot/report over https,
         with the BOT_TOKEN secret.

File/feed format (one item per line, fields separated by |):
  board -> EA:  ENABLED|1
                ORDER|<id>|<symbol>|<BUY/SELL>|<entry_low>|<entry_high>|<sl>|<tp1>|<posted_unix>|<created_unix>
  EA -> board:  status.txt      KEY=VALUE lines (account, balance, stats ...)
                executions.txt  EXEC|<id>|<unix>|<broker_symbol>|<side>|<MARKET/LIMIT>|<lots>|<price>|<sl>|<tp>|<ticket>|<status>|<reason>
                deals.txt       DEAL|<id>|<position>|<symbol>|<side>|<lots>|<open_unix>|<open_price>|<close_unix>|<close_price>|<profit>|<TP/SL/OTHER>

The board itself never places a trade. The EA does, and only on demo accounts.
"""
import glob
import json
import re
import os
import threading
import time
from pathlib import Path

ORDER_MAX_AGE = 10 * 60          # orders older than this are not offered to the EA
CONNECTED_SECONDS = 20           # EA heartbeat younger than this = connected
SUBFOLDER = "SignalBoard"


def _num(x):
    return ("%.5f" % float(x)).rstrip("0").rstrip(".")


def common_files_dirs():
    """MT5's shared Common/Files folders on this computer (Mac/Wine and Windows)."""
    override = (os.getenv("MT5_COMMON_FILES") or "").strip()
    if override:
        return [Path(override)]
    pats = [os.path.expanduser("~/Library/Application Support/net.metaquotes.wine.metatrader5/drive_c/users/*/"
                               "AppData/Roaming/MetaQuotes/Terminal/Common/Files")]
    if os.getenv("APPDATA"):
        pats.append(os.path.join(os.getenv("APPDATA"), "MetaQuotes", "Terminal", "Common", "Files"))
    out = []
    for pat in pats:
        out += [Path(p) for p in glob.glob(pat)]
    # Common/Files may not exist yet if the EA never ran; its parent does.
    for pat in [p[: -len("/Files")] for p in pats]:
        for parent in glob.glob(pat):
            f = Path(parent) / "Files"
            if f not in out:
                out.append(f)
    return out


def _symbols(text):
    """'NAS100:USTEC:25130.5;XTIUSD:-:0;' from the EA -> [{market, mt5, price}] ('' = MT5 doesn't have it)."""
    out = []
    for part in (text or "").split(";"):
        f = part.split(":")
        if len(f) == 3 and f[0]:
            try:
                price = float(f[2])
            except ValueError:
                price = 0.0
            view_only = f[1][1:] if f[1].startswith("!") else ""     # in MT5, but trading it is switched off
            out.append({"market": f[0], "mt5": "" if f[1] == "-" or view_only else f[1], "price": price or None,
                        "view_only": view_only})
    return out


class Bridge:
    def __init__(self, blob_orders, blob_state, blob_settings, mode="files"):
        self.lock = threading.Lock()
        self.mode = mode                         # "files", "web" or "off"
        self.b_orders, self.b_state, self.b_settings = blob_orders, blob_state, blob_settings
        self.orders = self._load(blob_orders, {"next_id": 1, "orders": []})
        self.state = self._load(blob_state, {"status": {}, "execs": {}, "deals": {}, "seen_at": 0, "where": ""})
        self.settings = self._load(blob_settings, {"enabled": True})
        self.market_names = None                 # set by the app: a function returning the board's markets
        self.on_prices = None                    # set by the app: gets [(market, price, low, high)] from MT5
        self._tick_seen = {}                     # market -> time of the last tick we passed on
        self.prices_at = 0                       # when MT5 last sent a new price

    @staticmethod
    def _load(blob, default):
        try:
            return json.loads(blob.read_text())
        except Exception:
            return default

    def _save(self, blob, data):
        try:
            blob.write_text(json.dumps(data))
        except OSError:
            pass

    # ------------------------------------------------------------ orders --
    def enabled(self):
        return bool(self.settings.get("enabled", True))

    def symbol_map(self):
        with self.lock:
            return dict(self.settings.get("symbol_map") or {})

    def set_symbol(self, market, mt5_name):
        """'NAS100 is called USTEC in my MT5'. An empty name removes the entry. Returns True if accepted."""
        market, mt5_name = str(market or "").strip().upper(), str(mt5_name or "").strip()
        if not re.fullmatch(r"[A-Z0-9]{2,12}", market) or not re.fullmatch(r"[A-Za-z0-9._#+!$&-]{0,32}", mt5_name):
            return False
        with self.lock:
            m = dict(self.settings.get("symbol_map") or {})
            if mt5_name:
                m[market] = mt5_name
            else:
                m.pop(market, None)
            self.settings["symbol_map"] = m
            self._save(self.b_settings, self.settings)
        self.publish()
        return True

    def set_enabled(self, on):
        with self.lock:
            self.settings["enabled"] = bool(on)
            self._save(self.b_settings, self.settings)
        self.publish()

    def offer(self, sig, signal_key, posted_ts):
        """Queue a brand-new signal for the EA. Returns the order id (or None if the bot is off)."""
        if self.mode == "off" or not self.enabled():
            return None
        with self.lock:
            if any(o["key"] == signal_key for o in self.orders["orders"]):
                return None
            oid = self.orders["next_id"]
            self.orders["next_id"] += 1
            self.orders["orders"].append({
                "id": oid, "key": signal_key, "symbol": sig["symbol"], "side": sig["side"],
                "entry_low": sig["entry_low"], "entry_high": sig["entry_high"],
                "sl": float(sig["sl"]), "tp1": float(sig["tp1"]),
                "posted_ts": posted_ts, "created_ts": time.time()})
            self.orders["orders"] = self.orders["orders"][-300:]
            self._save(self.b_orders, self.orders)
        self.publish()
        return oid

    def feed_text(self):
        """What the EA reads: on/off switch + recent orders."""
        now = time.time()
        lines = ["ENABLED|%d" % (1 if self.enabled() else 0)]
        try:
            names = [n for n in (self.market_names() if self.market_names else []) if n.isalnum()][:80]
        except Exception:
            names = []
        smap = self.symbol_map()
        if smap:         # names the user chose on the Bot tab: "this market is called ... in my MT5"
            lines.append("MAP|" + ";".join("%s=%s" % kv for kv in sorted(smap.items())))
        if names:        # so the EA can find these markets in MT5 ahead of time and report what it found
            lines.append("MARKETS|" + ",".join(names))
        with self.lock:
            for o in self.orders["orders"]:
                if now - o["created_ts"] <= ORDER_MAX_AGE:
                    lines.append("ORDER|%d|%s|%s|%s|%s|%s|%s|%d|%d" % (
                        o["id"], o["symbol"], o["side"], _num(o["entry_low"]), _num(o["entry_high"]),
                        _num(o["sl"]), _num(o["tp1"]), int(o["posted_ts"]), int(o["created_ts"])))
        return "\r\n".join(lines) + "\r\n"

    def publish(self):
        """FILES mode: write the feed into every MT5 shared folder (atomically)."""
        if self.mode != "files":
            return
        text = self.feed_text()
        for files_dir in common_files_dirs():
            d = files_dir / SUBFOLDER
            try:
                d.mkdir(parents=True, exist_ok=True)
                tmp = d / "orders.tmp"
                tmp.write_text(text, encoding="ascii", errors="replace")
                os.replace(tmp, d / "orders.txt")
            except OSError:
                continue

    # ----------------------------------------------------------- reports --
    def ingest(self, text, where=""):
        """Reads the EA's report lines (status, executions, deals)."""
        status, execs, deals, cands = {}, {}, {}, {}
        for raw in (text or "").splitlines():
            line = raw.strip().lstrip("﻿")
            if not line:
                continue
            if line.startswith("EXEC|"):
                f = line.split("|")
                if len(f) >= 13:
                    execs[f[1]] = {"order_id": f[1], "time": int(float(f[2] or 0)), "symbol": f[3], "side": f[4],
                                   "kind": f[5], "lots": f[6], "price": f[7], "sl": f[8], "tp": f[9],
                                   "ticket": f[10], "status": f[11], "reason": "|".join(f[12:])}
            elif line.startswith("CAND|"):          # a symbol in MT5 that could be this market
                f = line.split("|")
                if len(f) >= 5:
                    cands.setdefault(f[1], []).append({"name": f[2], "description": f[3], "path": f[4],
                                                       "mode": f[5] if len(f) > 5 else ""})
            elif line.startswith("DEAL|"):
                f = line.split("|")
                if len(f) >= 12:
                    deals[f[2]] = {"order_id": f[1], "position": f[2], "symbol": f[3], "side": f[4], "lots": f[5],
                                   "open_time": int(float(f[6] or 0)), "open_price": f[7],
                                   "close_time": int(float(f[8] or 0)), "close_price": f[9],
                                   "profit": float(f[10] or 0), "reason": f[11]}
            elif "=" in line:
                k, v = line.split("=", 1)
                status[k.strip()] = v.strip()
        self._prices(status.pop("PRICES", ""))
        with self.lock:
            if cands:
                self.state["candidates"] = cands
            if status:
                self.state["status"] = status
                self.state["seen_at"] = time.time()
                self.state["where"] = where
            if execs:
                self.state["execs"].update(execs)
                keep = sorted(self.state["execs"].values(), key=lambda e: e["time"])[-300:]
                self.state["execs"] = {e["order_id"]: e for e in keep}
            if deals:
                self.state["deals"] = deals          # the EA always sends its full closed-trade list
            self._save(self.b_state, self.state)

    def _prices(self, text):
        """'NAS100:25130.5:25128:25133.2:1765812345678;' -> the app. Only ticks we have not seen yet:
        when a market is closed MT5 keeps repeating its last price, and that is not a new price."""
        rows = []
        for part in (text or "").split(";"):
            f = part.split(":")
            if len(f) != 5 or not f[0].isalnum():
                continue
            try:
                price, low, high, tick = float(f[1]), float(f[2]), float(f[3]), int(f[4])
            except ValueError:
                continue
            if price <= 0 or self._tick_seen.get(f[0]) == tick:
                continue
            self._tick_seen[f[0]] = tick
            rows.append((f[0], price, min(low, price) if low > 0 else price, max(high, price)))
        if rows:
            self.prices_at = time.time()
            if self.on_prices:
                try:
                    self.on_prices(rows)
                except Exception as e:
                    print("  MT5 prices: %s" % e)

    def poll_files(self):
        """FILES mode: read what the EA wrote (the freshest MT5 folder wins)."""
        best = None
        for files_dir in common_files_dirs():
            st = files_dir / SUBFOLDER / "status.txt"
            try:
                m = st.stat().st_mtime
            except OSError:
                continue
            if best is None or m > best[0]:
                best = (m, files_dir / SUBFOLDER)
        if not best or best[0] <= self.state.get("file_mtime", 0):
            return
        d = best[1]
        text = ""
        for name in ("status.txt", "executions.txt", "deals.txt", "candidates.txt"):
            try:
                text += (d / name).read_text(encoding="utf-8", errors="replace") + "\n"
            except OSError:
                pass
        self.ingest(text, where=str(d))
        self.state["file_mtime"] = best[0]

    def run_file_loop(self):
        while True:
            try:
                self.poll_files()
                self.publish()                      # keeps orders.txt fresh (old orders drop off)
            except Exception as e:
                print("  Bot bridge: %s" % e)
            time.sleep(2)

    # ------------------------------------------------------------- views --
    def order_for(self, signal_key):
        with self.lock:
            return next((o for o in self.orders["orders"] if o["key"] == signal_key), None)

    def action_for(self, signal_key):
        """What the EA did with this signal (for the signal cards)."""
        o = self.order_for(signal_key)
        if not o:
            return None
        with self.lock:
            e = self.state["execs"].get(str(o["id"]))
            d = next((x for x in self.state["deals"].values() if x["order_id"] == str(o["id"])), None)
        out = {"order_id": o["id"], "status": "SENT", "reason": "Waiting for MT5…"}
        if e:
            out.update(status=e["status"], reason=e["reason"], lots=e["lots"], price=e["price"],
                       symbol=e["symbol"], kind=e["kind"])
        if d:
            out.update(closed=True, profit=d["profit"], close_reason=d["reason"])
        return out

    def overview(self):
        with self.lock:
            st = dict(self.state.get("status", {}))
            seen = self.state.get("seen_at", 0)
            execs = sorted(self.state["execs"].values(), key=lambda e: -e["time"])[:40]
            deals = sorted(self.state["deals"].values(), key=lambda d: -d["close_time"])
            cands = dict(self.state.get("candidates") or {})
            smap = dict(self.settings.get("symbol_map") or {})
        symbols = _symbols(st.get("SYMBOLS"))
        for x in symbols:
            x["candidates"] = cands.get(x["market"], [])[:15]
            x["chosen"] = smap.get(x["market"], "")
        age = time.time() - seen if seen else None
        connected = age is not None and age < CONNECTED_SECONDS
        wins = sum(1 for d in deals if d["profit"] > 0)
        losses = sum(1 for d in deals if d["profit"] <= 0)
        net = round(sum(d["profit"] for d in deals), 2)
        return {
            "mode": self.mode, "enabled": self.enabled(), "connected": connected,
            "last_seen_age": int(age) if age is not None else None,
            "account": {k: st.get(k) for k in ("SERVER", "CURRENCY", "BALANCE", "EQUITY", "FREE_MARGIN",
                                               "ACCOUNT_DEMO", "ALGO_TRADING", "OPEN_POSITIONS", "LAST_ERROR",
                                               "EA_VERSION")},
            "stats": {"trades": len(deals), "wins": wins, "losses": losses,
                      "win_rate": round(100.0 * wins / len(deals)) if deals else None, "net": net,
                      "tp_hits": sum(1 for d in deals if d["reason"] == "TP"),
                      "sl_hits": sum(1 for d in deals if d["reason"] == "SL")},
            "execs": execs, "deals": deals[:40], "symbols": symbols,
        }
