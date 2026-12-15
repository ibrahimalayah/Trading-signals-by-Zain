NAS100 SIGNAL BOARD — runs on your MacBook
===========================================

What it does
  Left:  a live chart — NAS100, XAUUSD (gold) or US30 (Dow).
  Right: TODAY's BUY/SELL signals from ALL the Telegram channels you follow — Entry,
         SL and TP1 only, each with a live status: ACTIVE, TP1 HIT, STOP LOSS HIT,
         UNCLEAR or UNKNOWN, and which channel sent it.
         The Channels tab ranks your channels by the results this app measured.
  Top:   the Telegram status and the price-feed status (green = working).
  Voice: says "NASDAQ BUY NOW!" or "NASDAQ SELL NOW!" with a sound for each brand-new
         NAS100 signal (gold and US30 signals get the sound only).

What it does NOT do
  The board itself never places trades, never logs into a broker and never sends Telegram
  messages. Trading is done only by the MT5 bot (Part 5), and only on a DEMO account.


PART 1 — GET YOUR TELEGRAM API ID AND API HASH (once, 3 minutes)
----------------------------------------------------------------
These two values let the app read Telegram with your own account.

1. In your browser go to  https://my.telegram.org
2. Type your phone number with country code (e.g. +46701234567), click Next.
3. Telegram sends a code to your Telegram app (not SMS). Type it on the website.
4. Click  "API development tools".
5. Fill in the form (only the first time):
     App title:   Signal Board
     Short name:  signalboard
     Platform:    Desktop
   (Leave the rest empty.) Click "Create application".
6. You now see two values. Keep this page open:
     App api_id    -> a number, like 12345678
     App api_hash  -> 32 letters and numbers, like 0123456789abcdef0123456789abcdef

   If the website shows "ERROR" when you click Create: turn off any VPN or
   ad-blocker, or try another browser (Safari/Chrome), and try again.

Keep these private. Anyone with them AND your login file could read your Telegram.


PART 2 — PUT THEM IN THE .env FILE (once)
-----------------------------------------
The .env file is the app's settings file. It stays on your Mac only.

1. Unzip the download. You get a folder called  nas100-signal-board.
   (Tip: move it into your Documents folder.)

2. Open Terminal: press Command + Space, type  Terminal , press Enter.

3. Go into the folder: type  cd  and a space, drag the  nas100-signal-board
   folder from Finder into the Terminal window, then press Enter.

4. Create your settings file (only the first time):

       cp .env.example .env

5. Open it in TextEdit:

       open -e .env

6. Fill in the two lines at the top, right after the = sign, no spaces or quotes:

       TELEGRAM_API_ID=12345678
       TELEGRAM_API_HASH=0123456789abcdef0123456789abcdef

   (Use YOUR values from Part 1, not these examples.)

7. Save with Command + S and close TextEdit.


PART 3 — START THE APP
----------------------
1. In Terminal (still in the folder) type:

       bash start.command

   The first start takes about a minute (it installs what the app needs).
   If a window asks to install "command line developer tools", click Install,
   wait until it's done, then type  bash start.command  again.

2. The first time only, Terminal asks you to log in to Telegram:
     - your phone number with +46 at the start, press Enter
     - the code Telegram sends to your Telegram app, press Enter
     - your two-step password, if you have one (the letters don't show while typing)
   Never give this code to anyone else.

3. Your browser opens  http://127.0.0.1:8765  by itself.
   At the top you should see a green dot and  "Telegram: Connected".

The login is saved in the file  telegram_session.session , so next time it
starts straight away without asking.

To stop the app: click the Terminal window and press Control + C.
Next time: open Terminal, do the "cd + drag folder" step, then  bash start.command .


THE TELEGRAM STATUS (top left of the page)
------------------------------------------
  Green  Connected ............ Reading the channel. Shows when it last checked.
  Amber  Connecting / Reconnecting / No connection
                                Working on it, or your internet is down. It retries
                                by itself — you don't need to do anything.
  Blue   Not set up yet ....... API ID / API Hash missing in .env (see Part 2).
  Red    API ID looks wrong / Wrong API ID / API Hash
                                Check the two values in .env against my.telegram.org.
  Red    Login needed ......... Stop the app (Control + C) and start it again in
                                Terminal; it will ask for your phone and code.
  Red    Logged out ........... You ended this login in Telegram (Settings -> Devices).
                                Run  python3 login.py --reset  then start the app again.
  Amber  No working channel ... Open the Channels tab: it shows which channel has
                                a problem (wrong name, or a private channel).
  Red    App stopped .......... The Terminal window was closed. Start the app again.

The panel on the right also shows step-by-step help when something needs fixing.

Instant or every 15 seconds?
  If you have JOINED the channel in your Telegram app, new signals appear instantly.
  If not, the app checks the channel every 15 seconds. Both work; the status says which.


PART 4 — LIVE PRICES FOR TRADE TRACKING (once, 2 minutes)
---------------------------------------------------------
YOU CAN SKIP THIS PART if you use the MT5 bot (Part 5): the board then takes live prices
straight from MetaTrader 5, for every market MetaTrader 5 shows, and the "Prices" box at the
top says "Live from MT5". No key needed. Prices stop while MetaTrader 5 is closed.

Without MetaTrader 5:
The app follows each signal with live prices to show whether TP1 or the stop
loss was hit. For this it needs a free price-data key from Finnhub.
(Finnhub is a market-data company, not a broker. It cannot trade.)

1. Go to  https://finnhub.io  and click "Get free API key". Sign up with your email.
2. On your Finnhub dashboard, copy the "API key".
3. In Terminal, in the app folder, type  open -e .env  and press Enter.
4. Find the line  FINNHUB_API_KEY=  and paste your key right after the = sign.
   If your .env has no such line (it was made with an older version),
   add these 4 lines at the bottom:

       FINNHUB_API_KEY=yourkeyhere
       PRICE_NAS100=OANDA:NAS100_USD
       PRICE_XAUUSD=OANDA:XAU_USD
       PRICE_US30=OANDA:US30_USD

5. Save (Command + S), then restart the app (Control + C, then bash start.command).

At the top of the page you should now see "Prices: Live" with a green dot, and
prices next to NAS100 / XAUUSD / US30 above the chart.

If one market never gets a price (it stays "—" and its trades show UNKNOWN
while the market is open), your free Finnhub plan may not include that market.
The app then shows UNKNOWN for it — it never makes up a result.


PART 5 — THE MT5 BOT (MetaTrader 5, demo account only)
-----------------------------------------------------
The bot takes every NEW signal from the board and places it in MetaTrader 5:
maximum lots, the signal's stop loss (SL) and take profit 1 (TP1).
It only works on a DEMO account — on a real-money account it refuses to trade.

One-time setup in MetaTrader 5:
1. Menu Tools -> Options -> tab "Expert Advisors": tick "Allow algorithmic trading". OK.
2. Left side, "Navigator" -> "Expert Advisors" -> find "SignalBoardTrader".
   (If you don't see it, right-click "Expert Advisors" -> Refresh.)
3. Drag "SignalBoardTrader" onto any chart (for example EURUSD).
   In the window that opens, tab "Common": tick "Allow Algo Trading". Click OK.
4. In the top toolbar, the "Algo Trading" button must be green (click it if not).

That's it. On the board, the "MT5 bot" box at the top turns green, and the "Bot" tab
on the right shows: trades, wins, losses, win rate, net profit, and what the bot did
with each signal (opened, limit order, or skipped — with the reason).
The "Bot" tab also shows which markets your MetaTrader 5 account has. A signal is always
traded on its own market: NAS100 BUY buys NAS100, XAUUSD SELL sells XAUUSD. If MetaTrader 5
does not have a market, that signal is skipped and the Bot tab says so.
- "✗ … view-only in MT5" means MetaTrader 5 shows that market but your account is not allowed
  to trade it. The MetaQuotes-Demo account does this with NAS100, US30 and the other indices,
  and it has no oil or crypto. To trade those, open a free demo account with a broker that
  offers them (in MetaTrader 5: File -> Open an Account), then start the board again.
- If a market has another name in your MetaTrader 5, click it on the Bot tab and type the name.

Starting the board (bash start.command) also opens MetaTrader 5 WITH the bot already attached,
so you can skip the 4 steps above. MetaTrader 5 does not remember a bot attached this way: if you
close MetaTrader 5 and open it again from the Dock, the bot is gone. Just run "bash start.command"
again (or "python3 mt5_launch.py --attach"): it closes MetaTrader 5 and reopens it with the bot.
If you did the 4 steps by hand once, it is remembered.

What the bot does with a signal
- Price at or near the entry: buys/sells right away.
- Price moved away: places a limit order at the entry, cancelled after 4 hours if not filled.
- Price already past TP1 or the SL: skips it (too late).
- Signal older than 3 minutes (for example MT5 was closed): skips it.
- The same trade posted twice (or by a copy channel): trades it once.
- Switch the bot ON/OFF on the Bot tab. Open trades keep their SL and TP when it's off.

Be aware: "maximum lots" uses almost all of the free margin. One losing trade can take a
big part of the demo balance, and the broker may close the trade (stop-out) before the SL.
While one trade is open, new signals are skipped ("Not enough free margin").


PART 6 — KEEP IT RUNNING WITH THE LID CLOSED
--------------------------------------------
The board and MetaTrader 5 run on your Mac, so the Mac must stay awake.
You don't have to do anything: "bash start.command" switches this on by itself, with no
password, for as long as the board runs.

- It only works while the charger is plugged in. On battery the Mac sleeps as usual.
- Keep the Mac on a desk (never closed in a bag while it runs).
- When you stop the board, the Mac sleeps normally again.
- Test it once: close the lid for 2 minutes, open it, and look at the file keep_awake.log
  in the folder. If it says "The Mac was asleep", lid-closed mode does not work on your
  Mac: leave the lid open instead (the screen may go dark, that is fine).


PART 7 — TRADES FROM CHART PICTURES (optional)
----------------------------------------------
Some channels post "XTIUSD looking bearish" with a chart picture showing the stop loss
and target. The board can read those pictures with Claude (an AI that can see images).
1. Get a key at https://console.anthropic.com (it costs a little per picture read).
2. open -e .env   -> paste it after  ANTHROPIC_API_KEY=   -> save, restart the board.
Only new pictures that come with trading words are read (a market name, BUY/SELL,
bearish/bullish, TP/SL...). Screenshots of chats or "profit proof" adverts are never read.
A picture becomes a trade only if BUY/SELL, entry, SL and TP are clear and match the text.
Those signals show a "CHART PICTURE" tag on their card.


PART 8 — MORE CHANNELS AND THE RANKING
--------------------------------------
Follow several channels (up to 20). Click the "Channels" tab at the top of the
right side.

Add a channel you know
  Type its name or t.me link in the box and click Add.
  It starts reading it within a few seconds.

Find channels
  Type words like  NAS100 signals  or  gold signals  and click Search.
  This uses Telegram's own search. Results are sorted by followers.
  Channels that Telegram itself marks as SCAM or FAKE are labelled and can't be added.

Remove a channel
  Click × next to it. Its measured results are kept, in case you add it back.

How channels are ranked — and why NOT by followers
  Followers are easy to buy, and many of the biggest "signal" channels are scams.
  So the app ranks channels only by what it measured itself, with live prices,
  over the last 30 days:
    - Avg R:  the average result per trade, measured in "risk units".
              A TP1 hit counts +(TP1 distance / SL distance), e.g. +1.5R.
              A stop loss counts -1R.
              +0.40R means: on average you'd win 0.4x what you risked, per trade.
              This is the main ranking number.
    - Win:    how often TP1 was hit before the SL.
              A high win rate alone can still lose money (tiny wins, big losses),
              which is why Avg R decides the ranking.
    - Trades: finished trades (TP1 / SL). UNCLEAR and UNKNOWN don't count.
  A channel is ranked only after 10 finished trades. Before that it shows
  "x/10 trades measured". A channel with a positive Avg R gets a ⭐ (top-rated).
  The ranking needs the price feed (Part 4) and starts from the day you add a
  channel — the app can't check a channel's old messages.

Filters and alerts
  - "All channels" menu: show all, only ⭐ top-rated channels, or one channel.
  - "Alerts" menu: voice alerts from all channels, or only ⭐ top-rated ones.
  - Copies: if a channel posts the same signal another channel posted in the
    last 15 minutes, it is marked "Same signal as @..." and gets no second alert.

Many channels and Telegram limits
  Channels you have JOINED in your Telegram app arrive instantly and cost nothing.
  The others are checked in turn, so with many un-joined channels each is checked
  less often. If Telegram asks the app to wait ("Waiting for Telegram"), join the
  channels you keep, or follow fewer.

Past results don't guarantee future results. The app shows information; it
does not tell you to trade.


TRADE STATUS — WHAT EACH ONE MEANS
----------------------------------
  ACTIVE          Neither TP1 nor SL has been reached yet. Shows the live price.
  TP1 HIT         The live price reached TP1 first. Shows the time and price.
  STOP LOSS HIT   The live price reached the SL first. Shows the time and price.
  UNCLEAR         Both could have happened and the order is not known, e.g.:
                  - TP1 and SL were both touched inside the same 1-minute bar, or
                  - a level was reached after a period with missing prices, or
                  - the price was already past TP1/SL when the signal was posted.
  UNKNOWN         The app has no reliable price for this trade right now, or it
                  missed prices while the trade was open (Mac asleep, internet down,
                  app closed, or the signal came in before the app was running).

How it decides
- A trade counts from the moment the message was posted in Telegram, at the
  signal's levels (the app does not know when or if YOU entered).
- It checks every price it receives. If prices were missing for a while, it
  asks Finnhub for 1-minute bars to fill the gap. If those aren't available
  (they may need a paid Finnhub plan), the trade becomes UNKNOWN.
- Finished trades (TP1 HIT / STOP LOSS HIT / UNCLEAR) stay visible until midnight.
- Prices come from one data source. Your broker's prices (and its bid/ask
  spread) can differ by a few points, so a level that was only just touched
  may look different on your broker's platform.
- To keep tracking reliable: keep the Mac awake and the app running while trades
  are open (System Settings -> Lock Screen / Battery -> prevent sleep when plugged in).


VOICE ALERTS
------------
- Brand-new NAS100 BUY:  the page says "NASDAQ BUY NOW!"  (plus a beep)
  Brand-new NAS100 SELL: the page says "NASDAQ SELL NOW!" (plus a beep)
  New XAUUSD / US30 signals: beep only.
- Browsers only allow sound after you click the page once. If the button at the
  top right says "Click to enable alerts" (amber), click it — or anywhere on the
  page except the chart.
- The button mutes / unmutes alerts. Your choice is remembered.
- Alerts are never repeated: refreshing the page or restarting the app does not
  replay old signals. Messages loaded from history are never announced.
- Keep the page open in a browser tab (it can be in the background) and your
  Mac's volume up.


SIGNALS
-------
- Shown: NAS100, XAUUSD (gold) and US30 (Dow) — only messages that have
  BUY or SELL + Entry + SL + TP1. Adverts, "TP1 hit" updates and other
  markets are skipped.
- Use the buttons (All / NAS100 / XAUUSD / US30) to filter the list.
- Click a signal to show that market on the chart. Click ↗ to open the message in Telegram.
- "(guessed)" means the message had no market name; it was guessed from the price.
  Turn this off with GUESS_SYMBOL_FROM_PRICE=no in .env.
- A yellow ⚠ means the levels look odd (e.g. a BUY with the SL above the entry).
- Only TODAY's signals are shown (your Mac's date), newest at the top,
  from all channels you follow (each card says which channel).
- Signals are saved in  signals.json  and trade results in  trades.json ,
  so they stay after a restart.
- Every new signal is also printed in the Terminal window.
- Chart prices can differ by a few points from the channel's or your broker's.


KEEP THESE FILES PRIVATE
------------------------
  .env                       your API ID, API Hash and Finnhub key
  telegram_session.session   your Telegram login for this app
Never send them to anyone or upload them anywhere.
To remove the app's access at any time: in Telegram go to Settings -> Devices
and end the session called "NAS100 Signal Board (Mac)", or run
  python3 login.py --reset


TROUBLESHOOTING
---------------
"Address already in use" / page won't open
    In .env set PORT=8766, restart, open http://127.0.0.1:8766

"python3 login.py" says "No module named ..."
    First type  source .venv/bin/activate  in the folder, then run it again.

"Prices: API key rejected"
    Copy the key again from your Finnhub dashboard into FINNHUB_API_KEY in .env.

"Prices: Too many connections"
    A free Finnhub key allows one live connection. Close other apps or copies
    of this app that use the same key.

All trades say UNKNOWN
    Check the "Prices" status at the top. If it's not green, see Part 4.

A signal in the channel doesn't show up
    Its format may be unusual. Copy the message text and ask for
    signal_parser.py to be adjusted.
