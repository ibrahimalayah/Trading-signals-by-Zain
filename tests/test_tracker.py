import sys, time, tempfile
from pathlib import Path
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # the project folder
from price_tracker import Tracker

SYMS = {"NAS100": "N", "XAUUSD": "G", "US30": "D"}
T0 = time.time() - 3600          # an hour ago today (tests run after 01:00 local)
fails = 0

def check(name, got, exp):
    global fails
    ok = got == exp
    fails += not ok
    print(("OK  " if ok else "FAIL"), name, "->", got, "" if ok else "(expected %r)" % (exp,))

def sig(i, side="BUY", e="21450", sl="21400", tp="21480", sym="NAS100"):
    return {"id": i, "symbol": sym, "side": side, "entry": e, "sl": sl, "tp1": tp}

def new(backfill=None):
    f = Path(tempfile.mktemp(suffix=".json"))
    tr = Tracker(SYMS, f, backfill=backfill)
    tr.set_feed("connected", "Live")
    return tr, f

# 1. covered BUY -> TP1
tr, _ = new()
tr.on_ticks("N", [(T0, 21450), (T0 + 1, 21451)])
tr.add_signal(sig(1), T0 + 2)
check("1 active", tr.view(1)["status"], "ACTIVE")
tr.on_ticks("N", [(T0 + 10, 21470), (T0 + 20, 21481)])
check("1 tp hit", tr.view(1)["status"], "TP1 HIT")
tr.on_ticks("N", [(T0 + 30, 21390)])
check("1 stays TP after", tr.view(1)["status"], "TP1 HIT")

# 2. SELL -> SL
tr, _ = new()
tr.on_ticks("N", [(T0, 21450)])
tr.add_signal(sig(2, "SELL", "21450", "21500", "21400"), T0 + 1)
tr.on_ticks("N", [(T0 + 5, 21480), (T0 + 6, 21500)])
check("2 sell SL", tr.view(2)["status"], "STOP LOSS HIT")

# 3. signal detected late; the hit happened between posting and detection (replay)
tr, _ = new()
tr.on_ticks("N", [(T0, 21450), (T0 + 5, 21460), (T0 + 8, 21399), (T0 + 12, 21420)])
tr.add_signal(sig(3), T0 + 3)
check("3 late replay SL", tr.view(3)["status"], "STOP LOSS HIT")

# 4. price already past TP when signal was posted
tr, _ = new()
tr.on_ticks("N", [(T0, 21490)])
tr.add_signal(sig(4), T0 + 1)
check("4 already past", (tr.view(4)["status"], "already past" in tr.view(4)["reason"]), ("UNCLEAR", True))

# 5. gap without backfill -> UNKNOWN, later TP crossing -> UNCLEAR
tr, _ = new()
tr.on_ticks("N", [(T0, 21450)])
tr.add_signal(sig(5), T0 + 1)
tr.on_ticks("N", [(T0 + 2, 21455)])
tr.on_disconnected()
check("5 during outage", tr.view(5)["status"], "UNKNOWN")
tr.on_ticks("N", [(T0 + 600, 21460)])
v = tr.view(5)
check("5 after gap", (v["status"], "missed" in v["reason"]), ("UNKNOWN", True))
tr.on_ticks("N", [(T0 + 700, 21485)])
check("5 tp after gap", tr.view(5)["status"], "UNCLEAR")

# 6. gap filled by 1-min bars with no hit -> ACTIVE, then TP
bars = lambda m, s, e: [(int(s) // 60 * 60 + 60 * k, 21470, 21420) for k in range(int((e - s) // 60) + 2)]
tr, _ = new(backfill=bars)
tr.on_ticks("N", [(T0, 21450)])
tr.add_signal(sig(6), T0 + 1)
tr.on_ticks("N", [(T0 + 2, 21455)])
tr.on_disconnected()
tr.on_ticks("N", [(T0 + 600, 21460)])
check("6 gap filled, active", tr.view(6)["status"], "ACTIVE")
tr.on_ticks("N", [(T0 + 610, 21480)])
check("6 tp", tr.view(6)["status"], "TP1 HIT")

# 7. bar with both TP and SL -> UNCLEAR
tr, _ = new(backfill=lambda m, s, e: [(int(s) // 60 * 60 + 120, 21490, 21390)])
tr.on_ticks("N", [(T0, 21450)])
tr.add_signal(sig(7), T0 + 1)
tr.on_disconnected()
tr.on_ticks("N", [(T0 + 900, 21450)])
v = tr.view(7)
check("7 both in one bar", (v["status"], "same minute" in v["reason"]), ("UNCLEAR", True))

# 8. bar with only SL -> STOP LOSS HIT
tr, _ = new(backfill=lambda m, s, e: [(int(s) // 60 * 60 + 120, 21460, 21395)])
tr.on_ticks("N", [(T0, 21450)])
tr.add_signal(sig(8), T0 + 1)
tr.on_disconnected()
tr.on_ticks("N", [(T0 + 900, 21450)])
check("8 SL from bars", tr.view(8)["status"], "STOP LOSS HIT")

# 9. old signal from history while no prices yet, no backfill -> UNKNOWN
tr, _ = new()
tr.add_signal(sig(9), T0 - 1200)
check("9 waiting", tr.view(9)["status"], "UNKNOWN")
tr.on_ticks("N", [(T0, 21450)])
check("9 not watched", tr.view(9)["status"], "UNKNOWN")

# 10. no feed configured
tr, _ = new(); tr.set_feed("off", "Not set up")
tr.add_signal(sig(10), T0)
check("10 no feed", (tr.view(10)["status"], tr.view(10)["reason"]), ("UNKNOWN", "No price feed set up."))

# 11. save + reload: open trade becomes a gap until prices return
tr, f = new()
tr.on_ticks("N", [(T0, 21450)])
tr.add_signal(sig(11), T0 + 1)
tr.add_signal(sig(12, sym="XAUUSD", e="4210", sl="4195", tp="4225"), T0 + 1)
tr.on_ticks("N", [(T0 + 5, 21481)])
tr.save_now()
tr2 = Tracker(SYMS, f)
tr2.set_feed("connected", "Live")
check("11 finished trade kept", tr2.view(11)["status"], "TP1 HIT")
tr2.on_ticks("G", [(T0 + 900, 4212)])
check("11 open trade after restart", tr2.view(12)["status"], "UNKNOWN")

# 12. edited message with same levels does not reset; changed levels do
tr, _ = new()
tr.on_ticks("N", [(T0, 21450)])
tr.add_signal(sig(13), T0 + 1)
tr.on_ticks("N", [(T0 + 5, 21481)])
tr.add_signal(sig(13), T0 + 1)
check("12 same levels kept", tr.view(13)["status"], "TP1 HIT")

# 13. bar starting before the signal minute -> UNCLEAR
sig_ts = (int(T0) // 60) * 60 + 30
tr, _ = new(backfill=lambda m, s, e: [(int(s) // 60 * 60, 21485, 21440)])
tr.add_signal(sig(14), sig_ts)
tr.on_ticks("N", [(sig_ts + 300, 21450)])
check("13 hit in signal minute", tr.view(14)["status"], "UNCLEAR")

m = tr.markets()["markets"]["NAS100"]
check("markets view", (m["state"], m["price"]), ("live", 21450))
print("FAILS:", fails)
sys.exit(1 if fails else 0)
