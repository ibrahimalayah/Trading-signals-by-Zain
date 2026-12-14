"""
Reads trade ideas from chart pictures (e.g. "XTIUSD looking bearish" + a chart with the
stop loss and target drawn on it) using Claude's vision through the Anthropic API.

Needs ANTHROPIC_API_KEY in .env (https://console.anthropic.com). Without it, pictures are skipped.
Only NEW pictures that come with trading words are read, so screenshots of chats or
"proof of profit" adverts are never sent (and never cost anything).

A picture becomes a signal only if the model can read BUY/SELL, an entry, an SL and a TP as
numbers. Anything unclear is skipped — never guessed.
"""
import base64
import json
import re

import requests

from signal_parser import SIDE_RE, find_symbol, make_signal

API_URL = "https://api.anthropic.com/v1/messages"
MIN_CONFIDENCE = 0.7

# Words that make a picture worth reading.
TRADE_WORDS_RE = re.compile(
    r"(?<![A-Z])(BUY|SELL|LONG|SHORT|BEARISH|BULLISH|TP\d?|SL|TARGETS?|STOP\s*LOSS|ENTRY|SETUP|"
    r"BREAKOUT|BREAKDOWN|SIGNAL|ANALYSIS|IDEA)(?![A-Z])")

PROMPT = """You read trading signals that a Telegram channel posts as chart pictures.
Channel text that came with the picture: "{context}"

Look at the picture (price labels on the right axis, drawn lines/boxes, written labels such as
"SL", "TP", "Target", "Entry") and answer with ONLY one JSON object, no other text:
{{"is_trade": true or false,
  "symbol": "market name, e.g. XTIUSD, NAS100, XAUUSD, EURUSD (from the chart title or the text)",
  "side": "BUY" or "SELL",
  "entry_low": number, "entry_high": number,
  "sl": number,
  "tp1": number,
  "confidence": number from 0 to 1,
  "note": "one short sentence"}}

Rules:
- is_trade is true ONLY if a stop loss and at least one take-profit/target are readable as numbers.
- tp1 is the target closest to the entry. If there is one entry price, entry_low = entry_high.
- If no entry is marked, use the current/last price label shown on the chart.
- Never invent or estimate a number you cannot read. If unsure, set is_trade to false.
- A screenshot of a chat, a profit screenshot or an advert is not a trade."""


def worth_reading(context_text):
    t = (context_text or "").upper()
    return bool(find_symbol(t) or TRADE_WORDS_RE.search(t))


def _media_type(data):
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:3] == b"GIF":
        return "image/gif"
    return None


def read_chart(image_bytes, context_text, api_key, model, timeout=60):
    """Returns (signal_or_None, note). The signal has the same fields as parse_signal()."""
    media = _media_type(image_bytes or b"")
    if not media:
        return None, "Not a picture format the reader supports."
    if len(image_bytes) > 7 * 1024 * 1024:
        return None, "Picture too large."
    body = {
        "model": model,
        "max_tokens": 400,
        "messages": [{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": media,
                                         "data": base64.b64encode(image_bytes).decode()}},
            {"type": "text", "text": PROMPT.format(context=(context_text or "")[:500].replace('"', "'"))},
        ]}],
    }
    r = requests.post(API_URL, json=body, timeout=timeout, headers={
        "x-api-key": api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    if r.status_code != 200:
        return None, "Picture reader error (HTTP %s): %s" % (r.status_code, r.text[:150])
    text = "".join(b.get("text", "") for b in r.json().get("content", []) if b.get("type") == "text")
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None, "The picture reader gave no answer."
    try:
        d = json.loads(m.group(0))
    except ValueError:
        return None, "The picture reader's answer could not be read."
    note = str(d.get("note") or "")[:200]
    if not d.get("is_trade"):
        return None, "No complete trade in the picture. " + note
    try:
        if float(d.get("confidence", 0)) < MIN_CONFIDENCE:
            return None, "The picture reader was not sure enough. " + note
    except (TypeError, ValueError):
        return None, "The picture reader was not sure enough."
    symbol = find_symbol(str(d.get("symbol") or "").upper()) or find_symbol((context_text or "").upper())
    if not symbol:
        return None, "Could not tell which market the picture is about."
    side = str(d.get("side") or "").upper()
    text_side = SIDE_RE.search((context_text or "").upper())
    if text_side:          # the channel's own words win: "bearish"/"SELL" text and a BUY reading don't mix
        ts = {"LONG": "BUY", "SHORT": "SELL"}.get(text_side.group(1), text_side.group(1))
        if ts != side:
            return None, "The picture and the text disagree about BUY/SELL."
    if "BEARISH" in (context_text or "").upper() and side == "BUY":
        return None, "The text says bearish but the picture reads as BUY."
    if "BULLISH" in (context_text or "").upper() and side == "SELL":
        return None, "The text says bullish but the picture reads as SELL."
    sig = make_signal(symbol, side, d.get("entry_low"), d.get("entry_high", d.get("entry_low")),
                      d.get("sl"), d.get("tp1"))
    if not sig:
        return None, "The levels read from the picture don't add up."
    if not sig["levels_ok"]:
        return None, "The SL/TP read from the picture are on the wrong side of the entry."
    return sig, note
