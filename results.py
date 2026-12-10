"""
Each channel's track record, measured by this app (saved in results.json).

For every signal the app sees, it remembers the outcome the trade tracker found:
TP1 HIT, STOP LOSS HIT or UNCLEAR. Trades the tracker couldn't follow (UNKNOWN)
don't count for or against a channel.

The ranking uses "average R" — the average result per trade measured in risk units:
  TP1 hit  -> + (distance to TP1 / distance to SL)    e.g. +1.5R
  SL hit   -> -1R
A channel with +0.3R gained on average 0.3 times its risk per trade.
"""
import json
import threading
import time

KEEP_DAYS = 90
WINDOW_DAYS = 30            # ranking looks at the last 30 days
MIN_DECIDED = 10            # a channel needs this many finished trades before it is ranked


class ResultsBook:
    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()
        try:
            self.records = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            self.records = {}

    def _save(self):
        cutoff = time.time() - KEEP_DAYS * 86400
        self.records = {k: r for k, r in self.records.items() if r["posted_ts"] >= cutoff}
        try:
            self.path.write_text(json.dumps(self.records), encoding="utf-8")
        except OSError:
            pass

    def record_signal(self, key, channel, symbol, side, posted_ts, rr):
        with self.lock:
            old = self.records.get(key)
            self.records[key] = {"channel": channel, "symbol": symbol, "side": side,
                                 "posted_ts": posted_ts, "rr": rr,
                                 "outcome": old["outcome"] if old else None}
            self._save()

    def set_outcome(self, key, outcome):
        with self.lock:
            if key in self.records and self.records[key]["outcome"] != outcome:
                self.records[key]["outcome"] = outcome
                self._save()

    def stats(self, days=WINDOW_DAYS):
        """{channel: {...}} for the last `days` days."""
        cutoff = time.time() - days * 86400
        out = {}
        with self.lock:
            recs = [r for r in self.records.values() if r["posted_ts"] >= cutoff]
        for r in recs:
            s = out.setdefault(r["channel"].lower(), {"signals": 0, "tp": 0, "sl": 0, "unclear": 0, "r_sum": 0.0})
            s["signals"] += 1
            if r["outcome"] == "TP1":
                s["tp"] += 1
                s["r_sum"] += r["rr"] or 0
            elif r["outcome"] == "SL":
                s["sl"] += 1
                s["r_sum"] -= 1
            elif r["outcome"] == "UNCLEAR":
                s["unclear"] += 1
        for s in out.values():
            decided = s["tp"] + s["sl"]
            s["decided"] = decided
            s["win_rate"] = round(100.0 * s["tp"] / decided) if decided else None
            s["avg_r"] = round(s["r_sum"] / decided, 2) if decided else None
            s["rated"] = decided >= MIN_DECIDED
            s["top"] = s["rated"] and s["avg_r"] > 0
            del s["r_sum"]
        return out
