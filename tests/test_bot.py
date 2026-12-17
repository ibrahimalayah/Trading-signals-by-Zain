"""MT5 bot bridge, chart-picture reader and web-mode endpoints — no MT5 or internet needed."""
import json, os, sys, tempfile, time
from pathlib import Path
from types import SimpleNamespace

PROJECT = str(Path(__file__).resolve().parents[1])
sys.path.insert(0, PROJECT)
os.chdir(tempfile.mkdtemp())
COMMON = Path(tempfile.mkdtemp()) / "Common" / "Files"
COMMON.mkdir(parents=True)
for k in list(os.environ):
    if k.startswith(("TELEGRAM_", "FINNHUB_", "BOARD_", "REDIS_", "HOSTED", "RENDER", "BOT_", "ANTHROPIC")):
        del os.environ[k]
os.environ.update({"MT5_COMMON_FILES": str(COMMON), "TELEGRAM_CHANNELS": "alpha_signals,beta_copy",
                   "ANTHROPIC_API_KEY": "test-key"})
for f in ("signals.json", "trades.json", "channels.json", "results.json", "bot_orders.json", "bot_state.json",
          "bot_settings.json", "markets.json"):
    try: os.remove(os.path.join(PROJECT, f))
    except FileNotFoundError: pass

fails = 0
def check(name, got, exp):
    global fails
    ok = got == exp; fails += not ok
    print(("OK  " if ok else "FAIL"), name, "->", got, "" if ok else "(expected %r)" % (exp,))

import app as A
iso = lambda ago=0: time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(time.time() - ago))
orders = lambda: (COMMON / "SignalBoard" / "orders.txt").read_text().splitlines() if (COMMON / "SignalBoard" / "orders.txt").exists() else []

# 1. history (not live) is never sent; a brand-new one is
A.store.on_text("alpha_signals", 1, "NAS100 BUY 21450 SL 21400 TP1 21500", iso(3600), "l", live=False)
check("history not sent", [l for l in orders() if l.startswith("ORDER")], [])
A.store.on_text("alpha_signals", 2, "XTIUSD SELL 70.45\nSL 71.20\nTP1 69.30", iso(5), "l", live=True)
o = [l for l in orders() if l.startswith("ORDER")]
check("new oil signal sent to MT5", [l.split("|")[1:8] for l in o], [["1", "XTIUSD", "SELL", "70.45", "70.45", "71.2", "69.3"]])
check("enabled line", orders()[0], "ENABLED|1")

# 2. a copy from another channel within 15 min is not sent twice
A.store.on_text("beta_copy", 9, "🔥 XTIUSD SELL 70.45\nSL 71.20\nTP1 69.30", iso(2), "l", live=True)
check("copy not sent", len([l for l in orders() if l.startswith("ORDER")]), 1)

# 3. switched off -> nothing sent, EA told
A.bridge.set_enabled(False)
A.store.on_text("alpha_signals", 3, "EURUSD BUY 1.0850 SL 1.0820 TP1 1.0900", iso(3), "l", live=True)
check("off: not sent", len([l for l in orders() if l.startswith("ORDER")]), 1)
check("off: EA told", orders()[0], "ENABLED|0")
A.bridge.set_enabled(True)

# 4. old orders drop out of the feed after 10 minutes
A.bridge.orders["orders"][0]["created_ts"] -= 11 * 60
A.bridge.publish()
check("old order dropped from feed", len([l for l in orders() if l.startswith("ORDER")]), 0)
A.bridge.orders["orders"][0]["created_ts"] += 11 * 60
A.bridge.publish()

# 4b. every market the channels trade gets a chart button, and MT5 is told about it
import markets as M
check("tabs: traded markets first", A.seen_markets.tabs(), ["XTIUSD", "EURUSD", "NAS100", "XAUUSD", "US30"])
A.store.on_text("alpha_signals", 4, "GBPJPY looking bearish 📉 watch 191.20", iso(1), "l", live=True)
A.store.on_text("alpha_signals", 5, "Join our VIP silver team, 500 members!", iso(1), "l", live=True)
check("'looking bearish' post adds its chart", A.store.snapshot()["markets"][:2], ["GBPJPY", "XTIUSD"])
check("advert adds nothing", "XAGUSD" in A.seen_markets.tabs(), False)
check("charts", [A.CHARTS.get(m) for m in ("GBPJPY", "XTIUSD", "NAS100")] + [M.chart_symbol("USDSEK"), M.chart_symbol("SOLUSD")],
      ["OANDA:GBPJPY", "OANDA:WTICOUSD", "OANDA:NAS100USD", "FX_IDC:USDSEK", "BINANCE:SOLUSDT"])
A.bridge.publish()
mk = [l for l in orders() if l.startswith("MARKETS|")]
check("MT5 told the markets", (len(mk), mk[0].split("|")[1].split(",")[:2], "GER40" in mk[0]), (1, ["GBPJPY", "XTIUSD"], True))
A.bridge.ingest("BALANCE=1\r\nSYMBOLS=NAS100:USTEC:25130.5;XTIUSD:-:0;GBPJPY:GBPJPY:191.2;\r\n")
A.bridge.ingest("CAND|XTIUSD|WTI|Crude Oil WTI|Energies\\WTI\r\nCAND|XTIUSD|WTI.NYSE|W&T Offshore|Stocks\\WTI\r\n")
check("MT5's answer", [(x["market"], x["mt5"], x["price"], [c["name"] for c in x["candidates"]]) for x in A.bridge.overview()["symbols"]],
      [("NAS100", "USTEC", 25130.5, []), ("XTIUSD", "", None, ["WTI", "WTI.NYSE"]), ("GBPJPY", "GBPJPY", 191.2, [])])
check("pick MT5 name: needs the page header", A.app.test_client().post("/api/bot", json={"symbol": {"market": "XTIUSD", "mt5": "WTI"}},
      headers={"Host": "127.0.0.1:%d" % A.PORT}).status_code, 403)
r = A.app.test_client().post("/api/bot", json={"symbol": {"market": "XTIUSD", "mt5": "WTI"}}, headers={"Host": "127.0.0.1:%d" % A.PORT, "X-Board": "1"})
check("pick MT5 name", (r.status_code, A.bridge.enabled(), [l for l in orders() if l.startswith("MAP|")]), (200, True, ["MAP|XTIUSD=WTI"]))
check("bad MT5 name refused", A.app.test_client().post("/api/bot", json={"symbol": {"market": "XTIUSD", "mt5": "a|b;c=d"}},
      headers={"Host": "127.0.0.1:%d" % A.PORT, "X-Board": "1"}).status_code, 400)
A.bridge.set_symbol("XTIUSD", "")
check("name removed", [l for l in orders() if l.startswith("MAP|")], [])
check("page knows what MT5 lacks", A.store.snapshot()["bot"]["symbols"], {"NAS100": "USTEC", "XTIUSD": "", "GBPJPY": "GBPJPY"})
A.bridge.ingest("BALANCE=1\r\nSYMBOLS=US30:!US30:0;NAS100:USTEC:25130.5;XTIUSD:-:0;GBPJPY:GBPJPY:191.2;\r\n")
check("view-only market is not tradable", [(x["market"], x["mt5"], x["view_only"]) for x in A.bridge.overview()["symbols"]][:2],
      [("US30", "", "US30"), ("NAS100", "USTEC", "")])

# 4c. no price key needed: MT5's prices track the signals (ACTIVE -> TP1 HIT), for any market
check("prices come from MT5", (A.PRICES_FROM_MT5, A.tracker.source), (True, "mt5"))
A.bridge.on_prices = A._mt5_prices
A.store.on_text("alpha_signals", 6, "GBPJPY BUY 207.80 SL 207.40 TP1 208.20", iso(0), "l", live=True)
A.bridge.ingest("BALANCE=1\r\nPRICES=GBPJPY:207.85:207.82:207.86:1000;EURUSD:1.0742:1.0741:1.0743:1000;\r\n")
A.tracker.set_feed("connected", "Live", "Live prices from MetaTrader 5")
gj = lambda: next(s for s in A.store.snapshot()["signals"] if s["symbol"] == "GBPJPY" and s["side"] == "BUY")["trade"]
check("signal tracked with MT5 prices", (gj()["status"], gj()["price"]), ("ACTIVE", 207.85))
A.bridge.ingest("BALANCE=1\r\nPRICES=GBPJPY:207.85:207.82:207.86:1000;\r\n")       # same tick again = market not moving
check("repeated tick is not a new price", len(A.tracker.mk["GBPJPY"]["ticks"]), 3)
time.sleep(1.1)
A.bridge.ingest("BALANCE=1\r\nPRICES=GBPJPY:208.10:207.90:208.25:2000;\r\n")       # the high touched TP1 between reports
check("TP1 seen between two reports", gj()["status"], "TP1 HIT")
check("price shown on the page", A.store.snapshot()["prices"]["markets"]["GBPJPY"]["price"], 208.1)
check("feed says MT5", A.store.snapshot()["prices"]["feed"]["source"], "mt5")

# 4d. the "Start the bot" button is only offered on a Mac with MetaTrader 5, and needs the page header
check("start button: not offered here", (A.CAN_START_MT5, A.store.snapshot()["bot"]["can_start"]), (False, False))
check("start: refused without MT5 on this computer", A.app.test_client().post("/api/bot/start", json={},
      headers={"Host": "127.0.0.1:%d" % A.PORT, "X-Board": "1"}).status_code, 400)
check("start: other websites can't press it", A.app.test_client().post("/api/bot/start", json={},
      headers={"Host": "127.0.0.1:%d" % A.PORT}).status_code, 403)

# 5. the EA's reports become stats (simulate what SignalBoardTrader writes)
d = COMMON / "SignalBoard"
(d / "executions.txt").write_text("EXEC|1|%d|XTIUSD|SELL|MARKET|42.5|70.44|71.2|69.3|123456|OPENED|Max lots, SL and TP1 set.\r\n" % time.time())
(d / "deals.txt").write_text(
    "DEAL|1|555|XTIUSD|SELL|42.5|%d|70.44|%d|69.3|4845.00|TP\r\n" % (time.time() - 600, time.time() - 60) +
    "DEAL|0|556|US30|BUY|10|%d|44500|%d|44400|-1000.00|SL\r\n" % (time.time() - 9000, time.time() - 8000) +
    "DEAL|0|557|XAUUSD|BUY|5|%d|4210|%d|4225|750.50|TP\r\n" % (time.time() - 7000, time.time() - 6000))
(d / "status.txt").write_text("EA_VERSION=1.00\r\nACCOUNT_DEMO=1\r\nSERVER=MetaQuotes-Demo\r\nCURRENCY=USD\r\n"
                              "BALANCE=104595.50\r\nEQUITY=104595.50\r\nFREE_MARGIN=104595.50\r\nALGO_TRADING=1\r\n"
                              "OPEN_POSITIONS=0\r\nLAST_ERROR=\r\n")
A.bridge.poll_files()
ov = A.bridge.overview()
check("connected", ov["connected"], True)
check("stats", ov["stats"], {"trades": 3, "wins": 2, "losses": 1, "win_rate": 67, "net": 4595.5, "tp_hits": 2, "sl_hits": 1})
act = A.bridge.action_for("alpha_signals/2")
check("signal card shows the bot's action", (act["status"], act["lots"], act.get("closed"), act.get("profit")), ("OPENED", "42.5", True, 4845.0))
snap = A.store.snapshot()
check("snapshot carries bot info", (snap["bot"]["connected"], snap["bot"]["stats"]["trades"]), (True, 3))

# 6. chart picture -> signal (Anthropic API mocked)
import image_signals
JPEG = b"\xff\xd8\xff\xe0" + b"0" * 100
class R:
    def __init__(self, payload): self.status_code = 200; self._p = payload; self.text = ""
    def json(self): return {"content": [{"type": "text", "text": json.dumps(self._p)}]}
def fake(payload):
    image_signals.requests.post = lambda *a, **k: R(payload)
fake({"is_trade": True, "symbol": "XTIUSD", "side": "SELL", "entry_low": 70.2, "entry_high": 70.2, "sl": 71.0, "tp1": 68.9, "confidence": 0.9, "note": "SL and TP drawn"})
check("picture worth reading (oil bearish)", image_signals.worth_reading("xtiusd looking bearish"), True)
check("screenshot not worth reading", image_signals.worth_reading("I have send the 1,500 dollar to the wallet"), False)
A.store.on_picture("alpha_signals", 20, JPEG, "XTIUSD looking bearish", iso(4), "l")
s20 = A.store.signals.get("alpha_signals/20")
check("chart signal stored", (s20["symbol"], s20["side"], s20["sl"], s20["tp1"], s20["source"]), ("XTIUSD", "SELL", "71", "68.9", "chart"))
check("chart signal sent to MT5", any(l.split("|")[2] == "XTIUSD" and l.split("|")[6] == "71" for l in orders() if l.startswith("ORDER")), True)
fake({"is_trade": True, "symbol": "XTIUSD", "side": "BUY", "entry_low": 70.2, "entry_high": 70.2, "sl": 69.5, "tp1": 71.5, "confidence": 0.9})
check("bearish text vs BUY picture rejected", image_signals.read_chart(JPEG, "XTIUSD looking bearish", "k", "m")[0], None)
fake({"is_trade": True, "symbol": "NAS100", "side": "SELL", "entry_low": 21450, "entry_high": 21450, "sl": 21500, "tp1": 21400, "confidence": 0.4})
check("unsure reading rejected", image_signals.read_chart(JPEG, "NAS100 sell idea", "k", "m")[0], None)
fake({"is_trade": False, "note": "a chat screenshot"})
check("non-trade picture rejected", image_signals.read_chart(JPEG, "NAS100", "k", "m")[0], None)

# 7. web mode endpoints need the BOT_TOKEN
A.BOT_MODE, A.BOT_TOKEN = "web", "tok123"
c = A.app.test_client()
H = {"Host": "127.0.0.1:8766"}
check("feed without token", c.get("/api/bot/feed", headers=H).status_code, 403)
r = c.get("/api/bot/feed", headers=dict(H, **{"X-Bot-Token": "tok123"}))
check("feed with token", (r.status_code, r.get_data(as_text=True).splitlines()[0]), (200, "ENABLED|1"))
r = c.post("/api/bot/report", data="BALANCE=1\r\nACCOUNT_DEMO=1\r\nDEAL|9|999|US30|SELL|1|1|44000|2|43900|100|TP\r\n",
           headers=dict(H, **{"X-Bot-Token": "tok123"}))
check("report accepted", (r.status_code, A.bridge.overview()["stats"]["trades"]), (200, 1))
check("switch needs page header", c.post("/api/bot", json={"enabled": False}, headers=H).status_code, 403)
check("switch from page", c.post("/api/bot", json={"enabled": False}, headers=dict(H, **{"X-Board": "1"})).get_json()["enabled"], False)

for f in ("signals.json", "trades.json", "channels.json", "results.json", "bot_orders.json", "bot_state.json", "bot_settings.json", "markets.json"):
    try: os.remove(os.path.join(PROJECT, f))
    except FileNotFoundError: pass
print("FAILS:", fails)
sys.exit(1 if fails else 0)
