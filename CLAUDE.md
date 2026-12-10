# Notes for Claude (and other developers)

## Hard rules
- The app is read-only: no automatic trading, no broker connections, no order placement, no sending
  Telegram messages. Price data comes from a market-data feed (Finnhub), never from a broker account.
- Never commit or print secrets: `.env`, `*.session`, and the data files listed in `.gitignore`.
- Trade tracking must never guess: if prices are missing, show UNKNOWN; if TP1 and SL could both have
  been hit and the order isn't known, show UNCLEAR.
- Keep the website local (Flask on 127.0.0.1; `local_only()` in `app.py` blocks other hosts and
  cross-site POST/DELETE without the `X-Board: 1` header).

## Conventions
- Python 3.9 compatible (macOS Command Line Tools Python): no `match`, no `X | Y` type hints.
- User-facing text is plain, simple English (the user is not a developer).
- Signal keys are `"<channel>/<message id>"`.
- After changing `signal_parser.py` or `price_tracker.py`, run:
  `.venv/bin/python tests/test_parser.py && .venv/bin/python tests/test_tracker.py`
- New real-world message formats go into `tests/test_parser.py` as test cases.
- The page (`templates/index.html`) is one file; keep the existing dark design.
