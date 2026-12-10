# Trading Signals by Zain — NAS100 Signal Board

A website that shows a live chart next to trading signals read from Telegram channels, and tracks
every signal with live prices. It runs **online on Render** (deployed from this GitHub repo,
password-protected) or locally on a Mac.

**Read-only by design:** it never places trades, never connects to a broker and never sends
Telegram messages.

## Features

- **Live chart** (TradingView widget) for NAS100, XAUUSD and US30
- **Signals from several Telegram channels** via Telethon (your own Telegram login), parsed to
  BUY/SELL, Entry, SL and TP1 — adverts, "TP1 hit" updates, crypto and FX pairs are skipped
- **Today only**, newest first, with copies across channels detected
- **Trade tracking** with live prices (Finnhub WebSocket): ACTIVE, TP1 HIT, STOP LOSS HIT,
  UNCLEAR (order of TP/SL unknown) or UNKNOWN (no reliable prices) — it never guesses
- **Channel ranking** by measured results (average R and win rate over 30 days), not by followers
- **Channel search** through Telegram's own search; channels Telegram flags as scam/fake can't be added
- **Voice alerts** ("NASDAQ BUY NOW!" / "NASDAQ SELL NOW!") with mute and no repeats

## Run it online (Render, free plan)

The board runs 24/7 on Render and re-deploys by itself after every push to `main`.

1. **Make the values Render needs** — on a Mac that has this project, its `.venv` and a `.env`
   with `TELEGRAM_API_ID` / `TELEGRAM_API_HASH`:
   ```bash
   .venv/bin/python render_setup.py
   ```
   It creates a *separate* Telegram login for Render (Telegram sends you a code), makes a board
   password, and copies each value to the clipboard one at a time. Nothing is uploaded by the script.
2. **Create the services** — open
   [this Render link](https://dashboard.render.com/blueprint/new?repo=https://github.com/ibrahimalayah/Trading-signals-by-Zain), sign in with
   GitHub, pick this repository and click through. `render.yaml` creates:
   - `nas100-signal-board` — the website (free web service, Frankfurt)
   - `signal-board-data` — a free Key Value store for the board's data
   Render then asks for `TELEGRAM_API_ID`, `TELEGRAM_API_HASH`, `TELEGRAM_SESSION`,
   `BOARD_PASSWORD` and (optional) `FINNHUB_API_KEY`: paste them from step 1. Click **Apply**.
3. **Open the board** at `https://<your-service>.onrender.com` — your browser asks for a user name
   (type anything) and the board password.
4. **Keep it awake** — free services sleep after 15 minutes without visitors. In GitHub:
   *Settings → Secrets and variables → Actions → Variables → New repository variable*,
   name `BOARD_URL`, value = your board's address. The workflow
   `.github/workflows/keep-awake.yml` then visits `/healthz` every 10 minutes.

Free-plan limits, honestly:
- GitHub sometimes runs scheduled jobs late, so the board can still nap now and then. After waking
  it reloads recent Telegram messages; trades that were open while it slept show **UNKNOWN**.
- GitHub turns scheduled jobs off after 60 days without a commit — re-enable under **Actions**.
- Free Key Value data can be wiped if Render restarts that store (channel list falls back to
  `TELEGRAM_CHANNELS`, rankings start over). A paid plan with a disk avoids all of this.
- Render allows 750 free hours a month — enough for one board running all month.

Change settings later in Render → *nas100-signal-board* → **Environment** (it restarts by itself).
To revoke the online board's Telegram access: Telegram → Settings → Devices →
“NAS100 Signal Board (Render)” → Terminate.

## Run it on a Mac

```bash
bash start.command        # first run creates .venv, installs requirements and copies .env.example to .env
```

Then fill in `.env` (Telegram API ID/hash from https://my.telegram.org, optional Finnhub key from
https://finnhub.io) and start again. The first start asks for your Telegram phone number and code in
the terminal. The page opens at `http://127.0.0.1:<PORT>` (8765 by default).

Step-by-step instructions for non-developers are in [README.txt](README.txt).

## Develop in VS Code

1. Open this folder in VS Code (`File → Open Folder…`, or `code .` in the folder).
2. Install the recommended extensions when VS Code asks (Python, Pylance, Python Debugger).
3. Run `bash start.command` once so `.venv` exists; VS Code then uses `.venv/bin/python` automatically.
4. **Run and Debug** (▶ in the sidebar): *Run Signal Board*, *Telegram login*, or the tests.
5. **Terminal → Run Task…**: *Start Signal Board*, *Run tests*, *Install / update requirements*.

Tests:

```bash
.venv/bin/python tests/test_parser.py     # signal parsing, incl. real channel messages
.venv/bin/python tests/test_tracker.py    # TP/SL tracking, gaps, ambiguous cases, restarts
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python tests/test_hosted.py     # online mode: password, /healthz, Key Value storage
```

## Project layout

| File | What it does |
|------|--------------|
| `app.py` | Flask server, signal store, start-up, JSON API for the page |
| `telegram_reader.py` | Telethon login and multi-channel reader, channel search |
| `signal_parser.py` | Turns a message into a NAS100 / XAUUSD / US30 signal |
| `price_feed.py` | Finnhub WebSocket live prices (+ optional 1-minute bars to fill gaps) |
| `price_tracker.py` | Decides ACTIVE / TP1 HIT / STOP LOSS HIT / UNCLEAR / UNKNOWN |
| `results.py` | Per-channel track record and ranking (average R, win rate) |
| `channels.py` | The list of followed channels (`channels.json`) |
| `templates/index.html` | The whole web page (HTML, CSS, JS) |
| `storage.py` | Saves data to files (Mac) or Render Key Value (online, `REDIS_URL`) |
| `render.yaml` | Render Blueprint: free web service + free Key Value store |
| `render_setup.py` | One-time Mac helper: Telegram login + password for Render |
| `.github/workflows/keep-awake.yml` | Visits the online board every 10 min so it doesn't sleep |
| `login.py` | Telegram login / `--reset` helper |
| `start.command` | macOS launcher (venv + install + run) |

## Private files — never commit

`.env` (API keys), `telegram_session.session` (your Telegram login), and the app's data files
(`signals.json`, `trades.json`, `results.json`, `channels.json`) are listed in `.gitignore`.

## Disclaimer

Signals come from third-party channels and may be wrong or fraudulent. Measured past results do not
guarantee future results. This software is for information only and is not financial advice.
