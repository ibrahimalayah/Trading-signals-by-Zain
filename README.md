# Trading Signals by Zain — NAS100 Signal Board

A website that shows a live chart next to trading signals read from Telegram channels, and tracks
every signal with live prices. It runs **online on Render** (deployed from this GitHub repo,
password-protected) or locally on a Mac.

The board itself never places trades and never logs into a broker. Trading is done only by the MT5
Expert Advisor, which refuses to run on real-money accounts.

## Features

- **Live chart** (TradingView widget) for NAS100, XAUUSD and US30
- **Signals from several Telegram channels** via Telethon (your own Telegram login), parsed to
  BUY/SELL, Entry, SL and TP1 — adverts, "TP1 hit" updates, crypto and FX pairs are skipped
- **Today only**, newest first, with copies across channels detected
- **Trade tracking** with live prices (from MetaTrader 5 when the bot is connected — no key needed —
  or a Finnhub WebSocket if `FINNHUB_API_KEY` is set): ACTIVE, TP1 HIT, STOP LOSS HIT,
  UNCLEAR (order of TP/SL unknown) or UNKNOWN (no reliable prices) — it never guesses
- **Channel ranking** by measured results (average R and win rate over 30 days), not by followers
- **Channel search** through Telegram's own search; channels Telegram flags as scam/fake can't be added
- **Voice alerts** ("NASDAQ BUY NOW!" / "NASDAQ SELL NOW!") with mute and no repeats
- **A chart button for every market your channels trade** (GBPJPY, XTIUSD, …), plus a list of all others;
  a new signal opens its chart
- **Any market** in text signals (indices, metals, oil, forex, crypto) and **chart pictures** with SL/TP
  drawn on them (read with Claude's vision, optional `ANTHROPIC_API_KEY`)
- **MT5 bot** (`mt5/SignalBoardTrader.mq5`): places every new signal in MetaTrader 5 with maximum lots,
  SL and TP1 — **demo accounts only** — and the **Bot** tab shows trades, wins, losses, win rate and profit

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

## MT5 bot (MetaTrader 5, demo only)

How it works: the board puts every **brand-new** complete signal (BUY/SELL, entry, SL, TP1) into
MT5's shared folder `Common/Files/SignalBoard/orders.txt`. The Expert Advisor **SignalBoardTrader** reads
it every second and, for each new order:

- finds the broker's name for the market (NAS100 → USTEC/US100/…, XTIUSD → USOIL/WTI/…; or set `SymbolMap`)
- skips it if price already passed TP1 or the SL, if it's older than 3 minutes, or if it isn't a demo account
- **market order** if price is at/near the entry, otherwise a **limit order** at the entry (cancelled after 4 h)
- **maximum lots**: the most the free margin allows (90% of it by default) and never above the broker's maximum
- always sets the signal's **SL** and **TP1**
- reports back: actions, closed trades (TP/SL/other), wins, losses, win rate, net profit → **Bot** tab
- the **Bot** tab also lists which of the board's markets this MT5 account has (and under which name);
  a signal for a market MT5 doesn't have is skipped, and a symbol whose price is far from the signal's
  entry is treated as a different market and not traded. Click a market there to type its MT5 name yourself.
  Shares and funds are never used (on big servers "WTI", "DAX" or "BTC" are also tickers), and a market the
  broker shows but doesn't let the account trade is marked *view-only* (MetaQuotes-Demo does this with
  all indices: use a broker's demo account that can trade NAS100, US30 and oil)

Setup in MetaTrader 5 (once):
1. *Tools → Options → Expert Advisors*: tick **Allow algorithmic trading**.
2. *Navigator → Expert Advisors → SignalBoardTrader* → drag it onto any chart → in *Common* tick
   **Allow Algo Trading** → OK.
3. Make sure the **Algo Trading** button in the toolbar is green. The board's “MT5 bot” box turns green.

On the Mac, `bash start.command` does this for you: it opens MetaTrader 5 through `mt5_launch.py`, which
starts MT5 with the bot already on a EURUSD chart. A chart opened this way is not saved by MT5: if MT5
was reopened from the Dock the bot is gone, and `start.command` (or `python3 mt5_launch.py --attach`)
closes MT5 and reopens it with the bot. Attach it once by hand as above to keep it in your profile.

To build from source: open `mt5/SignalBoardTrader.mq5` in MetaEditor (copy it to `MQL5/Experts/`), press
**Compile** (F7).

Good to know:
- **Max lots** means one losing trade can lose a large part of the (demo) balance, and a small move
  against you can reach the broker's stop-out level before the SL. While one trade uses the margin, new
  signals are skipped with “Not enough free margin”.
- Copies of the same trade (another channel, or a repeated post within 15 minutes) are traded once.
- The **ON/OFF** switch on the Bot tab stops new orders; open trades keep their SL/TP.

### Keep it running with the lid closed

The board and MT5 run on the Mac, so the Mac must not sleep. `bash start.command` takes care of it:
while the board runs **and the charger is plugged in**, `keep_awake.py` asks macOS not to sleep when the
lid closes (no password, nothing is changed permanently; it ends when the board stops). On battery the
Mac sleeps as usual. `keep_awake.log` shows what it did, including a line if the Mac slept anyway.
Keep the Mac on a desk — never closed in a bag while it runs.
For true 24/7 without the Mac: run the board on Render (above) and the EA on a VPS (for example MT5's
built-in *Virtual Hosting*) with `Bridge = Web`, `BoardUrl` = the board's https address and `BotToken`
= the board's `BOT_TOKEN` (add the address under *Allow WebRequest for listed URL*).

### Chart pictures

With `ANTHROPIC_API_KEY` set, new pictures that come with trading words (a market name, BUY/SELL,
"bearish", TP/SL…) are read with Claude's vision. A picture becomes a signal only if BUY/SELL, entry,
SL and TP are readable and agree with the text; anything unsure is skipped. Screenshots of chats and
"proof of profit" adverts are never sent.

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
.venv/bin/python tests/test_bot.py        # MT5 bridge, chart pictures, web-mode endpoints
```

## Project layout

| File | What it does |
|------|--------------|
| `app.py` | Flask server, signal store, start-up, JSON API for the page |
| `telegram_reader.py` | Telethon login and multi-channel reader, channel search |
| `signal_parser.py` | Turns a message into a NAS100 / XAUUSD / US30 signal |
| `price_feed.py` | Finnhub WebSocket live prices (+ optional 1-minute bars to fill gaps) |
| `price_tracker.py` | Decides ACTIVE / TP1 HIT / STOP LOSS HIT / UNCLEAR / UNKNOWN |
| `image_signals.py` | Reads trades from chart pictures (Claude vision, optional) |
| `mt5_bridge.py` | Hands new signals to the MT5 EA and reads its reports (files or web) |
| `mt5/SignalBoardTrader.mq5` | The MT5 Expert Advisor: demo only, max lots, SL + TP1, stats |
| `keep_awake.py` | Keeps the Mac running with the lid closed (charger in, no password) |
| `markets.py` | The chart for every market, and which markets the channels trade |
| `mt5_launch.py` | Opens MetaTrader 5 on the Mac with the bot already attached |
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
