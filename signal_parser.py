"""
Turns a Telegram message into a trading signal for NAS100, XAUUSD or US30:
BUY/SELL, Entry, SL and TP1.

Returns None when the message is not a complete signal for one of these
markets (for example adverts, "TP1 hit" updates, or EURUSD signals).
"""
import re

# Names channels use for each market.
SYMBOL_PATTERNS = {
    "NAS100": r"NAS\s*-?\s*100|NASDAQ(?:\s*-?\s*100)?|NSDQ\s*100|US\s*-?\s*100|USTEC|US\s*TECH\s*100|NDX|NQ",
    "XAUUSD": r"XAU\s*/?\s*USD|XAU|GOLD",
    "US30": r"US\s*-?\s*30|USA\s*30|DJ\s*30|DJI|DOW(?:\s*JONES)?|WALL\s*STREET(?:\s*30)?|YM",
}
# Other markets. A message naming only these is skipped.
OTHER = (r"XAG\s*/?\s*USD|SILVER|US\s*500|SPX\s*500|SPX|S&P(?:\s*500)?|GER\s*40|GER\s*30|DAX|UK\s*100|"
         r"FTSE|JP\s*225|NIKKEI|BTC(?:\s*/?\s*USDT?)?|BITCOIN|ETH(?:\s*/?\s*USDT?)?|ETHEREUM|CRYPTO|"
         r"[A-Z]{2,6}USDT|"                                   # crypto pairs like SOLUSDT
         r"(?:EUR|GBP|AUD|NZD|CAD|CHF|JPY|USD|XAG|XPT|BTC|ETH)\s*/?\s*(?:USD|JPY|CHF|CAD|EUR|GBP|AUD|NZD)|"
         r"[A-Z]{3}/[A-Z]{3}|OIL|WTI|BRENT|USOIL|UKOIL|NATGAS")


def _word(p):
    return r"(?<![A-Z0-9])(?:" + p + r")(?![A-Z0-9])"


SYMBOL_RES = {sym: re.compile(_word(p)) for sym, p in SYMBOL_PATTERNS.items()}
OTHER_RE = re.compile(_word(OTHER))
ANY_SYMBOL_RE = re.compile(_word("|".join(list(SYMBOL_PATTERNS.values()) + [OTHER])))

# If a message names no market, guess it from the price (only if allowed in .env).
PRICE_RANGES = {"XAUUSD": (1500, 9999.99), "NAS100": (10000, 37999.99), "US30": (38000, 75000)}

SIDE_RE = re.compile(r"(?<![A-Z])(BUY|SELL|LONG|SHORT)(?![A-Z])")
NUM = r"(\d{4,6}(?:\.\d{1,3})?)"          # all three markets have 4-6 digit prices
GAP = r"[^\d\n]{0,20}?"                   # ": ", " = ", " 👉 " ... on the same line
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
    r"(?<![A-Z])T\s*\.?\s*P\s*\.?\s*-?\s*1(?!\d)",
    r"TAKE\s*-?\s*PROFIT\s*-?\s*1(?!\d)",
    r"TARGET\s*-?\s*1(?!\d)",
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
    t = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", t)   # 21,450 -> 21450
    t = re.sub(r"(?<=\d)'(?=\d{3}(?!\d))", "", t)   # 21'450 -> 21450
    return t


def _find(t, labels, value_re):
    for label in labels:
        m = re.search(label + GAP + value_re, t)
        if m:
            return m
    return None


def _fmt(x):
    return ("%.3f" % x).rstrip("0").rstrip(".")


def _which_symbol(t):
    """The tracked market named first in the message, or None."""
    found = [(m.start(), sym) for sym, rx in SYMBOL_RES.items() for m in [rx.search(t)] if m]
    return min(found)[1] if found else None


def parse_signal(text, guess_symbol_from_price=True):
    t = _normalize(text)
    if not t.strip():
        return None

    symbol = _which_symbol(t)
    if symbol is None and (OTHER_RE.search(t) or not guess_symbol_from_price):
        return None

    side_m = SIDE_RE.search(t)
    if not side_m:
        return None
    side = {"LONG": "BUY", "SHORT": "SELL"}.get(side_m.group(1), side_m.group(1))

    # Remove market names so "NAS100" or "US30" is never read as a price.
    body = ANY_SYMBOL_RE.sub(" ", t)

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
    lo, hi = min(e1, e2), max(e1, e2)
    sl = float(sl_m.group(1))
    tp1 = float(tp_m.group(1))
    prices = (lo, hi, sl, tp1)

    guessed = False
    if symbol is None:
        for sym, (pmin, pmax) in PRICE_RANGES.items():
            if all(pmin <= v <= pmax for v in prices):
                symbol, guessed = sym, True
                break
        if symbol is None:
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
        "entry_mid": (lo + hi) / 2,
        "sl": _fmt(sl),
        "tp1": _fmt(tp1),
        "levels_ok": levels_ok,
    }
