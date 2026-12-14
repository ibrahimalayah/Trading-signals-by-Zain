"""
Turns a Telegram message into a trading signal: market, BUY/SELL, Entry, SL and TP1.

Works for any market a channel trades: indices (NAS100, US30, US500, GER40, ...),
metals (XAUUSD, XAGUSD), oil (XTIUSD, XBRUSD), forex pairs (EURUSD, GBPJPY, ...)
and crypto (BTCUSD, ETHUSD, ...).

Returns None when the message is not a complete signal (adverts, "TP1 hit" updates,
"looking bearish" without levels, ...). A signal needs BUY/SELL, an entry, an SL and a TP.
"""
import re

# Canonical market name -> the ways channels write it.
SYMBOL_PATTERNS = {
    "NAS100": r"NAS\s*-?\s*100|NASDAQ(?:\s*-?\s*100)?|NSDQ\s*100|US\s*-?\s*100|USTEC|US\s*TECH\s*100|NDX|NQ",
    "US30": r"US\s*-?\s*30|USA\s*30|DJ\s*30|DJI|DOW(?:\s*JONES)?|WALL\s*STREET(?:\s*30)?|YM",
    "US500": r"US\s*-?\s*500|SPX\s*500|SP\s*500|S&P(?:\s*500)?|SPX",
    "GER40": r"GER\s*-?\s*40|GER\s*-?\s*30|DE\s*-?\s*40|DAX(?:\s*40)?",
    "UK100": r"UK\s*-?\s*100|FTSE(?:\s*100)?",
    "JP225": r"JP\s*-?\s*225|JPN\s*225|NIKKEI(?:\s*225)?",
    "XAUUSD": r"XAU\s*/?\s*USD|XAU|GOLD",
    "XAGUSD": r"XAG\s*/?\s*USD|XAG|SILVER",
    "XTIUSD": r"XTI\s*/?\s*USD|XTI|USOIL|US\s*OIL|WTI|CRUDE(?:\s*OIL)?|OIL",
    "XBRUSD": r"XBR\s*/?\s*USD|XBR|UKOIL|UK\s*OIL|BRENT",
    "XNGUSD": r"XNG\s*/?\s*USD|NATGAS|NAT\s*GAS|NATURAL\s*GAS",
    "BTCUSD": r"BTC\s*/?\s*USDT?|BTC|BITCOIN",
    "ETHUSD": r"ETH\s*/?\s*USDT?|ETH|ETHEREUM",
}
CURRENCIES = "EUR|GBP|AUD|NZD|USD|CAD|CHF|JPY|SEK|NOK|DKK|SGD|HKD|ZAR|MXN|TRY|PLN|CNH"
FX_RE = re.compile(r"(?<![A-Z0-9])((?:%s))\s*/?\s*((?:%s))(?![A-Z0-9])" % (CURRENCIES, CURRENCIES))
CRYPTO_RE = re.compile(r"(?<![A-Z0-9])([A-Z]{2,6})\s*/?\s*USDT(?![A-Z0-9])")


def _word(p):
    return r"(?<![A-Z0-9])(?:" + p + r")(?![A-Z0-9])"


SYMBOL_RES = {sym: re.compile(_word(p)) for sym, p in SYMBOL_PATTERNS.items()}
ANY_SYMBOL_RE = re.compile(_word("|".join(SYMBOL_PATTERNS.values())))

# If a message names no market, guess it from the price (only for these, only if allowed).
PRICE_RANGES = {"XAUUSD": (1500, 9999.99), "NAS100": (10000, 37999.99), "US30": (38000, 75000)}
MAX_LEVEL_DISTANCE = 0.25    # SL and TP must be within 25% of the entry price (catches misreads)

SIDE_RE = re.compile(r"(?<![A-Z])(BUY|SELL|LONG|SHORT)(?![A-Z])")
NUM = r"(\d+(?:\.\d+)?)"
GAP = r"[^\d\n]{0,20}?"                   # ": ", " = ", " 👉 ", ".." ... on the same line
RANGE = NUM + r"(?:\s*(?:-|/|~|TO)\s*" + NUM + r")?"

ENTRY_LABELS = [
    r"ENTRY(?:\s*(?:PRICE|ZONE|POINT|LEVEL|AREA))?",
    r"(?<![A-Z])OPEN(?:\s*PRICE)?(?![A-Z])",
    r"(?<![A-Z])PRICE(?![A-Z])",
    r"@",
    r"(?<![A-Z])AT(?![A-Z])",
]
SL_LABELS = [
    r"STOP\s*-?\s*LOSS",
    r"STOPLOSS",
    r"S\s*/\s*L",
    r"S\.\s*L\.?",
    r"(?<![A-Z])SL(?![A-Z])",
]
TP1_LABELS = [
    r"(?<![A-Z])T\s*\.?\s*P\s*\.?\s*-?\s*1(?![\d.])",
    r"TAKE\s*-?\s*PROFIT\s*-?\s*1(?![\d.])",
    r"TARGET\s*-?\s*1(?![\d.])",
    # Only one target given ("TP: 21480")
    r"(?<![A-Z])TP(?![A-Z0-9])",
    r"TAKE\s*-?\s*PROFIT(?![A-Z])",
    r"(?<![A-Z])TARGET(?![A-Z])",
]


def _normalize(text):
    t = (text or "").upper()
    for dash in ("–", "—", "−", "‒"):
        t = t.replace(dash, "-")
    t = t.replace(" ", " ").replace(" ", " ").replace("：", ":")
    t = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", t)                    # 21,450 -> 21450 (thousands)
    t = re.sub(r"(?<=\d),(?=(?:\d{1,2}|\d{4,6})(?!\d))", ".", t)     # 1,0850 -> 1.0850 (decimal comma)
    t = re.sub(r"(?<=\d)'(?=\d{3}(?!\d))", "", t)                    # 21'450 -> 21450
    return t


def _find(t, labels, value_re):
    for label in labels:
        m = re.search(label + GAP + value_re, t)
        if m:
            return m
    return None


def _fmt(x):
    return ("%.5f" % x).rstrip("0").rstrip(".")


def find_symbol(text):
    """The market named first in the text, as a canonical name (e.g. 'XTIUSD', 'EURUSD'), or None."""
    t = text if text.isupper() else _normalize(text)
    found = [(m.start(), sym) for sym, rx in SYMBOL_RES.items() for m in [rx.search(t)] if m]
    m = FX_RE.search(t)
    if m and m.group(1) != m.group(2):
        found.append((m.start(), m.group(1) + m.group(2)))
    m = CRYPTO_RE.search(t)
    if m:
        found.append((m.start(), {"BTC": "BTCUSD", "ETH": "ETHUSD"}.get(m.group(1), m.group(1) + "USD")))
    return min(found)[1] if found else None


def make_signal(symbol, side, entry_low, entry_high, sl, tp1, guessed=False):
    """Builds and checks a signal from numbers (also used for chart pictures). None if it doesn't add up."""
    try:
        lo, hi = sorted((float(entry_low), float(entry_high)))
        sl, tp1 = float(sl), float(tp1)
    except (TypeError, ValueError):
        return None
    side = (side or "").upper()
    if side not in ("BUY", "SELL") or min(lo, sl, tp1) <= 0:
        return None
    mid = (lo + hi) / 2
    if any(abs(v - mid) / mid > MAX_LEVEL_DISTANCE for v in (sl, tp1, lo, hi)):
        return None                                   # a number was probably misread
    if sl == mid or tp1 == mid or sl == tp1:
        return None
    if side == "BUY":
        levels_ok = sl < lo and tp1 > hi
    else:
        levels_ok = sl > hi and tp1 < lo
    return {
        "symbol": symbol,
        "symbol_guessed": guessed,
        "side": side,
        "entry": _fmt(lo) if lo == hi else "%s – %s" % (_fmt(lo), _fmt(hi)),
        "entry_low": lo,
        "entry_high": hi,
        "entry_mid": mid,
        "sl": _fmt(sl),
        "tp1": _fmt(tp1),
        "levels_ok": levels_ok,
    }


def parse_signal(text, guess_symbol_from_price=True):
    t = _normalize(text)
    if not t.strip():
        return None

    symbol = find_symbol(t)
    if symbol is None and not guess_symbol_from_price:
        return None

    side_m = SIDE_RE.search(t)
    if not side_m:
        return None
    side = {"LONG": "BUY", "SHORT": "SELL"}.get(side_m.group(1), side_m.group(1))

    # Remove market names so "NAS100" or "US30" is never read as a price.
    body = ANY_SYMBOL_RE.sub(" ", t)
    body = FX_RE.sub(" ", body)
    body = CRYPTO_RE.sub(" ", body)

    entry_m = _find(body, ENTRY_LABELS, RANGE)
    if not entry_m:
        # "NAS100 BUY 21450" / "SELL LIMIT 21450-21460"
        entry_m = re.search(r"(?<![A-Z])(?:BUY|SELL|LONG|SHORT)(?![A-Z])[^\d\n]{0,30}?" + RANGE, body)
    sl_m = _find(body, SL_LABELS, NUM)
    tp_m = _find(body, TP1_LABELS, NUM)
    if not (entry_m and sl_m and tp_m):
        return None

    e1 = float(entry_m.group(1))
    e2 = float(entry_m.group(2)) if entry_m.group(2) else e1
    sl, tp1 = float(sl_m.group(1)), float(tp_m.group(1))

    guessed = False
    if symbol is None:
        for sym, (pmin, pmax) in PRICE_RANGES.items():
            if all(pmin <= v <= pmax for v in (e1, e2, sl, tp1)):
                symbol, guessed = sym, True
                break
        if symbol is None:
            return None
    return make_signal(symbol, side, e1, e2, sl, tp1, guessed)
