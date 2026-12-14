import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # the project folder
from signal_parser import parse_signal

cases = [
    # NAS100
    ("NAS100 BUY NOW\nEntry: 21450\nSL: 21400\nTP1: 21480\nTP2: 21520", ("NAS100", "BUY", "21450", "21400", "21480")),
    ("🔴 SELL NAS100 @ 21,450\nStop Loss : 21,500\nTake Profit 1 : 21,400\nTake Profit 2 : 21,350", ("NAS100", "SELL", "21450", "21500", "21400")),
    ("#NASDAQ SELL LIMIT 21450-21460\nSL 21510\nTP1 21400\nTP2 21350", ("NAS100", "SELL", "21450 – 21460", "21510", "21400")),
    ("US100 Buy\nEntry zone 21440 - 21450\nS/L 21390\nTP 1 = 21490", ("NAS100", "BUY", "21440 – 21450", "21390", "21490")),
    ("NAS100 BUY 21450\nSL 21400\nTP 21480", ("NAS100", "BUY", "21450", "21400", "21480")),
    ("USTEC LONG\nEntry 21450\nStoploss 21400\nTarget 1: 21480", ("NAS100", "BUY", "21450", "21400", "21480")),
    ("📈 NASDAQ 100 BUY\nEntry Price ➡️ 21450\nSL ➡️ 21400\nTP1 ➡️ 21480", ("NAS100", "BUY", "21450", "21400", "21480")),
    # XAUUSD
    ("XAUUSD BUY 4210\nSL 4195\nTP1 4225\nTP2 4240", ("XAUUSD", "BUY", "4210", "4195", "4225")),
    ("GOLD SELL NOW @ 4,215.50\nSL: 4,230\nTP1: 4,200", ("XAUUSD", "SELL", "4215.5", "4230", "4200")),
    ("XAU/USD Buy limit 4205/4200\nStop loss 4190\nTake profit 1 4220", ("XAUUSD", "BUY", "4200 – 4205", "4190", "4220")),
    # US30
    ("US30 SELL 44500\nSL 44600\nTP1 44400", ("US30", "SELL", "44500", "44600", "44400")),
    ("DOW JONES BUY\nEntry: 44,480 - 44,500\nSL: 44,400\nTP1: 44,600", ("US30", "BUY", "44480 – 44500", "44400", "44600")),
    ("#US30 🟢 BUY @44500 SL 44420 TP1 44580", ("US30", "BUY", "44500", "44420", "44580")),
    # No symbol: guessed from price
    ("BUY NOW 21450\nSL: 21400\nTP1: 21480", ("NAS100", "BUY", "21450", "21400", "21480")),
    ("SELL NOW 4215\nSL 4230\nTP1 4200", ("XAUUSD", "SELL", "4215", "4230", "4200")),
    # Not signals
    ("NAS100 BUY 21450\nSL 21400\nTP1 hit ✅ +30 pips", None),
    ("EURUSD BUY 1.0850 SL 1.0820 TP1 1.0900", ("EURUSD", "BUY", "1.085", "1.082", "1.09")),
    ("GER40 BUY 24100 SL 24050 TP1 24150", ("GER40", "BUY", "24100", "24050", "24150")),
    # Real messages from the channel (Dec 2026)
    ("SELL BTCUSD 4855_ 4984\nSL..5300\nTP..4260\nTp..3585", ("BTCUSD", "SELL", "4855", "5300", "4260")),
    ("US30 BUY 50600\n\nTP 50630\nTP 50700\nTP 50800\nTP 51100\n\nSL 50470", ("US30", "BUY", "50600", "50470", "50630")),
    ("XAUUSD SELL 3750  \n\nTP   3746 \nTP   3742 \nTP   3738 \nTP   3728 \n\nSL   3759", ("XAUUSD", "SELL", "3750", "3759", "3746")),
    ("NAS100 BUY 26633.3\n\nSL  26523.3\n\nTP  26933.3\n\n--Trade by David", ("NAS100", "BUY", "26633.3", "26523.3", "26933.3")),
    ("US30 SELL 50499.5\n\nSL:  50609.5\n\nTP:  50199.5\n\n--Trade by David", ("US30", "SELL", "50499.5", "50609.5", "50199.5")),
    ("BUY ETHUSDT 3120\nSL 3050\nTP1 3200", ("ETHUSD", "BUY", "3120", "3050", "3200")),
    ("SOLUSDT SELL 1450 SL 1500 TP1 1400", ("SOLUSD", "SELL", "1450", "1500", "1400")),
    ("GBPJPY BUY 195.50 SL 194.80 TP1 196.40", ("GBPJPY", "BUY", "195.5", "194.8", "196.4")),
    # More markets
    ("XTIUSD SELL 70.45\nSL 71.20\nTP1 69.30", ("XTIUSD", "SELL", "70.45", "71.2", "69.3")),
    ("USOIL looking bearish 📉", None),
    ("🛢 WTI SELL NOW @ 70.40\nStop loss: 71.10\nTake profit 1: 69.50", ("XTIUSD", "SELL", "70.4", "71.1", "69.5")),
    ("EURUSD BUY 1,0850 SL 1,0820 TP 1,0900", ("EURUSD", "BUY", "1.085", "1.082", "1.09")),
    ("USDJPY SELL 156.20\nSL 156.80\nTP 1: 155.40\nTP 2: 154.90", ("USDJPY", "SELL", "156.2", "156.8", "155.4")),
    ("GBP/USD buy limit 1.2650/1.2640\nSL 1.2600\nTP 1.2720", ("GBPUSD", "BUY", "1.264 – 1.265", "1.26", "1.272")),
    ("XAGUSD BUY 31.20 SL 30.80 TP1 31.90", ("XAGUSD", "BUY", "31.2", "30.8", "31.9")),
    ("US500 SELL 6850 SL 6880 TP1 6800", ("US500", "SELL", "6850", "6880", "6800")),
    ("NAS100 BUY 21450 SL 21400 TP1 2150", None),   # TP misread/typo -> rejected, never traded
    ("100% GUARANTEED PROFITS! Deposit $100 get $2000. DM admin to BUY in", None),
    ("TP1 HIT ✅✅ 50 pips secured", None),
    ("GOLD running +120 pips 🔥 Who took the BUY?", None),
]

fails = 0
for msg, exp in cases:
    got = parse_signal(msg)
    got_t = (got["symbol"], got["side"], got["entry"], got["sl"], got["tp1"]) if got else None
    ok = got_t == exp
    fails += not ok
    print("OK " if ok else "FAIL", repr(msg[:42]), "->", got_t, "" if ok else "(expected %s)" % (exp,))
    if got and not got["levels_ok"]:
        print("     levels_ok=False")

print("guessed flag:", parse_signal("BUY NOW 21450 SL 21400 TP1 21480")["symbol_guessed"] is True)
print("no-guess mode:", parse_signal("BUY NOW 21450 SL 21400 TP1 21480", guess_symbol_from_price=False) is None)
print("flag check:", parse_signal("NAS100 BUY 21450 SL 21500 TP1 21480")["levels_ok"] is False)
print("FAILS:", fails)
sys.exit(1 if fails else 0)
