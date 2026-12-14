//+------------------------------------------------------------------+
//| SignalBoardTrader.mq5                                            |
//| Takes the trades from the NAS100 Signal Board and places them    |
//| in MetaTrader 5: maximum lots, the signal's SL and TP1.          |
//|                                                                  |
//| SAFETY: runs on DEMO accounts only. On a real-money account it   |
//| refuses to trade and removes itself.                             |
//+------------------------------------------------------------------+
#property copyright "Trading-signals-by-Zain"
#property version   "1.00"
#property description "Copies NAS100 Signal Board trades into MT5 (demo accounts only): max lots, SL, TP1."

#include <Trade\Trade.mqh>

enum BRIDGE_MODE { BRIDGE_FILES = 0,   // Files (board runs on this computer)
                   BRIDGE_WEB   = 1 }; // Web (board online, e.g. on Render)

input BRIDGE_MODE Bridge           = BRIDGE_FILES;  // How to reach the board
input string      BoardUrl         = "";            // Web mode: board address, e.g. https://xyz.onrender.com
input string      BotToken         = "";            // Web mode: the BOT_TOKEN from the board's settings
input double      MarginUsePercent = 90.0;          // "Max lots" = use this % of free margin (and never above the broker's max)
input double      EntryTolerance   = 0.5;           // Market order if price is within this x (entry-SL distance) of the entry
input bool        UseLimitWhenFar  = true;          // Price moved away: place a limit order at the entry instead of skipping
input int         LimitHours       = 4;             // Cancel unfilled limit orders after this many hours
input int         MaxOrderAgeSec   = 180;           // Ignore signals older than this (e.g. MT5 was closed)
input int         SlippagePoints   = 50;            // Max slippage for market orders
input string      SymbolMap        = "";            // Optional: NAS100=USTEC;US30=DJ30;XTIUSD=USOIL
input long        MagicNumber      = 26012026;      // Marks this bot's trades

#define FOLDER   "SignalBoard"
#define EA_VER   "1.00"

CTrade trade;

// one row per board order the EA has handled
string ex_id[], ex_sym[], ex_side[], ex_kind[], ex_status[], ex_reason[];
double ex_lots[], ex_price[], ex_sl[], ex_tp[];
long   ex_time[], ex_ticket[];

bool   g_enabled   = true;
bool   g_loading   = false;
string g_lastError = "";
datetime g_lastReport = 0, g_lastDeals = 0;
string g_dealsText = "";
int    g_trades = 0, g_wins = 0, g_losses = 0;
double g_net = 0;

//+------------------------------------------------------------------+
bool IsDemo() { return AccountInfoInteger(ACCOUNT_TRADE_MODE) == ACCOUNT_TRADE_MODE_DEMO; }

string D(double v, int digits = 5)
{
   string s = DoubleToString(v, digits);
   if(StringFind(s, ".") >= 0)
   {
      while(StringLen(s) > 1 && StringSubstr(s, StringLen(s) - 1) == "0") s = StringSubstr(s, 0, StringLen(s) - 1);
      if(StringSubstr(s, StringLen(s) - 1) == ".") s = StringSubstr(s, 0, StringLen(s) - 1);
   }
   return s;
}

string Clean(string s) { StringReplace(s, "|", "/"); StringReplace(s, "\r", " "); StringReplace(s, "\n", " "); return s; }

//+------------------------------------------------------------------+
int FindExec(string id)
{
   for(int i = 0; i < ArraySize(ex_id); i++) if(ex_id[i] == id) return i;
   return -1;
}

void SetExec(string id, string sym, string side, string kind, double lots, double price, double sl, double tp,
             long ticket, string status, string reason)
{
   int i = FindExec(id);
   if(i < 0)
   {
      i = ArraySize(ex_id);
      ArrayResize(ex_id, i + 1); ArrayResize(ex_sym, i + 1); ArrayResize(ex_side, i + 1); ArrayResize(ex_kind, i + 1);
      ArrayResize(ex_status, i + 1); ArrayResize(ex_reason, i + 1); ArrayResize(ex_lots, i + 1); ArrayResize(ex_price, i + 1);
      ArrayResize(ex_sl, i + 1); ArrayResize(ex_tp, i + 1); ArrayResize(ex_time, i + 1); ArrayResize(ex_ticket, i + 1);
      ex_time[i] = (long)TimeGMT();
   }
   ex_id[i] = id; ex_sym[i] = sym; ex_side[i] = side; ex_kind[i] = kind; ex_lots[i] = lots; ex_price[i] = price;
   ex_sl[i] = sl; ex_tp[i] = tp; ex_ticket[i] = ticket; ex_status[i] = status; ex_reason[i] = Clean(reason);
   if(!g_loading) PrintFormat("SignalBoard order %s: %s %s %s — %s", id, status, side, sym, reason);
}

string ExecText()
{
   string out = "";
   int n = ArraySize(ex_id), from = MathMax(0, n - 300);
   for(int i = from; i < n; i++)
      out += StringFormat("EXEC|%s|%I64d|%s|%s|%s|%s|%s|%s|%s|%I64d|%s|%s\r\n", ex_id[i], ex_time[i], ex_sym[i], ex_side[i],
                          ex_kind[i], D(ex_lots[i], 2), D(ex_price[i]), D(ex_sl[i]), D(ex_tp[i]), ex_ticket[i],
                          ex_status[i], ex_reason[i]);
   return out;
}

//+------------------------------------------------------------------+
//| Files                                                            |
//+------------------------------------------------------------------+
string ReadCommon(string name)
{
   int h = FileOpen(FOLDER + "\\" + name, FILE_READ | FILE_TXT | FILE_ANSI | FILE_COMMON | FILE_SHARE_READ | FILE_SHARE_WRITE);
   if(h == INVALID_HANDLE) return "";
   string out = "";
   while(!FileIsEnding(h)) out += FileReadString(h) + "\n";
   FileClose(h);
   return out;
}

void WriteCommon(string name, string text)
{
   string tmp = FOLDER + "\\" + name + ".tmp";
   int h = FileOpen(tmp, FILE_WRITE | FILE_TXT | FILE_ANSI | FILE_COMMON);
   if(h == INVALID_HANDLE) return;
   FileWriteString(h, text);
   FileClose(h);
   FileMove(tmp, FILE_COMMON, FOLDER + "\\" + name, FILE_COMMON | FILE_REWRITE);
}

void LoadExecs()
{
   g_loading = true;
   string text = ReadCommon("executions.txt");
   string lines[];
   int n = StringSplit(text, '\n', lines);
   for(int k = 0; k < n; k++)
   {
      string line = lines[k]; StringTrimLeft(line); StringTrimRight(line);
      string f[];
      if(StringSplit(line, '|', f) < 13 || f[0] != "EXEC") continue;
      SetExec(f[1], f[3], f[4], f[5], StringToDouble(f[6]), StringToDouble(f[7]), StringToDouble(f[8]),
              StringToDouble(f[9]), StringToInteger(f[10]), f[11], f[12]);
      ex_time[ArraySize(ex_time) - 1] = StringToInteger(f[2]);
   }
   g_loading = false;
}

//+------------------------------------------------------------------+
//| Web                                                              |
//+------------------------------------------------------------------+
string WebGet(string path)
{
   char data[], result[]; string headers;
   string h = "X-Bot-Token: " + BotToken + "\r\n";
   ResetLastError();
   int code = WebRequest("GET", BoardUrl + path, h, 8000, data, result, headers);
   if(code != 200)
   {
      g_lastError = (code == -1)
         ? StringFormat("Can't reach the board (error %d). Add %s under Tools > Options > Expert Advisors > Allow WebRequest.", GetLastError(), BoardUrl)
         : StringFormat("The board answered %d (check BotToken / BOT_TOKEN).", code);
      return "";
   }
   g_lastError = "";
   return CharArrayToString(result, 0, WHOLE_ARRAY, CP_UTF8);
}

void WebPost(string path, string text)
{
   char data[], result[]; string headers;
   int len = StringToCharArray(text, data, 0, WHOLE_ARRAY, CP_UTF8);
   if(len > 0) ArrayResize(data, len - 1);          // drop the trailing zero
   string h = "Content-Type: text/plain\r\nX-Bot-Token: " + BotToken + "\r\n";
   WebRequest("POST", BoardUrl + path, h, 8000, data, result, headers);
}

//+------------------------------------------------------------------+
//| Symbols                                                          |
//+------------------------------------------------------------------+
string Aliases(string canon)
{
   if(canon == "NAS100") return "NAS100,USTEC,US100,NDX100,NAS,NASDAQ,USTECH,NQ100,TECH100";
   if(canon == "US30")   return "US30,DJ30,DOW30,WS30,USA30,DJI30,DOWJONES,WALLST30";
   if(canon == "US500")  return "US500,SPX500,SP500,USA500,SPX";
   if(canon == "GER40")  return "GER40,DE40,DAX40,GER30,DE30,DAX";
   if(canon == "UK100")  return "UK100,FTSE100,FTSE";
   if(canon == "JP225")  return "JP225,JPN225,NIKKEI225,NIKKEI";
   if(canon == "XAUUSD") return "XAUUSD,GOLD";
   if(canon == "XAGUSD") return "XAGUSD,SILVER";
   if(canon == "XTIUSD") return "XTIUSD,USOIL,WTI,WTIUSD,OILUSD,CL";
   if(canon == "XBRUSD") return "XBRUSD,UKOIL,BRENT,BRENTUSD";
   if(canon == "XNGUSD") return "XNGUSD,NATGAS,NGAS";
   if(canon == "BTCUSD") return "BTCUSD,BTCUSDT,BITCOIN";
   if(canon == "ETHUSD") return "ETHUSD,ETHUSDT,ETHEREUM";
   return canon;
}

bool Usable(string name)
{
   if(!SymbolSelect(name, true)) return false;
   return SymbolInfoInteger(name, SYMBOL_TRADE_MODE) != SYMBOL_TRADE_MODE_DISABLED;
}

string ResolveSymbol(string canon)
{
   // 1) the user's own map
   string pairs[];
   int n = StringSplit(SymbolMap, ';', pairs);
   for(int i = 0; i < n; i++)
   {
      string kv[];
      if(StringSplit(pairs[i], '=', kv) == 2)
      {
         string k = kv[0], v = kv[1];
         StringTrimLeft(k); StringTrimRight(k); StringTrimLeft(v); StringTrimRight(v);
         if(StringCompare(k, canon, false) == 0 && Usable(v)) return v;
      }
   }
   // 2) known names, exact first, then with a broker suffix/prefix (e.g. US30.cash, mNAS100)
   string names[];
   int a = StringSplit(Aliases(canon), ',', names);
   for(int i = 0; i < a; i++) if(Usable(names[i])) return names[i];
   int total = SymbolsTotal(false);
   for(int i = 0; i < a; i++)
   {
      string want = names[i]; StringToUpper(want);
      if(StringLen(want) < 4) continue;
      for(int s = 0; s < total; s++)
      {
         string sym = SymbolName(s, false), up = sym; StringToUpper(up);
         if(StringFind(up, want) >= 0 && StringLen(up) <= StringLen(want) + 6 && Usable(sym)) return sym;
      }
   }
   return "";
}

//+------------------------------------------------------------------+
//| Lots                                                             |
//+------------------------------------------------------------------+
double MaxLots(string sym, ENUM_ORDER_TYPE type, double price, double shrink)
{
   double margin1 = 0;
   if(!OrderCalcMargin(type, sym, 1.0, price, margin1) || margin1 <= 0) return 0;
   double freeM = AccountInfoDouble(ACCOUNT_MARGIN_FREE) * MarginUsePercent / 100.0 * shrink;
   double step = SymbolInfoDouble(sym, SYMBOL_VOLUME_STEP);
   double vmin = SymbolInfoDouble(sym, SYMBOL_VOLUME_MIN);
   double vmax = SymbolInfoDouble(sym, SYMBOL_VOLUME_MAX);
   double vlim = SymbolInfoDouble(sym, SYMBOL_VOLUME_LIMIT);
   if(step <= 0) step = vmin > 0 ? vmin : 0.01;
   double lots = MathFloor(freeM / margin1 / step) * step;
   if(lots > vmax) lots = vmax;
   if(vlim > 0 && lots > vlim) lots = vlim;
   if(lots < vmin) return 0;
   int dig = (int)MathMax(0, MathCeil(-MathLog10(step) - 1e-9));
   return NormalizeDouble(lots, dig);
}

//+------------------------------------------------------------------+
//| One board order                                                  |
//+------------------------------------------------------------------+
void Handle(string id, string canon, string side, double eLow, double eHigh, double sl, double tp, long createdUnix)
{
   if(FindExec(id) >= 0) return;                                           // already handled
   if((long)TimeGMT() - createdUnix > MaxOrderAgeSec)
   { SetExec(id, canon, side, "-", 0, 0, sl, tp, 0, "SKIPPED", "Too old — MT5 was not running when it arrived."); return; }
   if(!IsDemo())
   { SetExec(id, canon, side, "-", 0, 0, sl, tp, 0, "SKIPPED", "Not a demo account — the bot never trades real money."); return; }
   if(!TerminalInfoInteger(TERMINAL_TRADE_ALLOWED) || !MQLInfoInteger(MQL_TRADE_ALLOWED))
   { SetExec(id, canon, side, "-", 0, 0, sl, tp, 0, "SKIPPED", "Algo Trading is switched off in MT5."); return; }

   string sym = ResolveSymbol(canon);
   if(sym == "")
   { SetExec(id, canon, side, "-", 0, 0, sl, tp, 0, "SKIPPED", "This broker has no " + canon + " (add it to SymbolMap)."); return; }

   MqlTick tk;
   if(!SymbolInfoTick(sym, tk) || tk.bid <= 0)
   { SetExec(id, sym, side, "-", 0, 0, sl, tp, 0, "SKIPPED", "No price for " + sym + " (market closed?)."); return; }

   int    digits = (int)SymbolInfoInteger(sym, SYMBOL_DIGITS);
   double point  = SymbolInfoDouble(sym, SYMBOL_POINT);
   double minDist = (double)MathMax(SymbolInfoInteger(sym, SYMBOL_TRADE_STOPS_LEVEL),
                                    SymbolInfoInteger(sym, SYMBOL_TRADE_FREEZE_LEVEL)) * point;
   sl = NormalizeDouble(sl, digits); tp = NormalizeDouble(tp, digits);
   bool buy = (side == "BUY");
   double eMid = (eLow + eHigh) / 2.0, tol = EntryTolerance * MathAbs(eMid - sl);

   // Too late? (price already beyond TP1 or SL)
   if(buy  && tk.bid <= sl) { SetExec(id, sym, side, "-", 0, tk.bid, sl, tp, 0, "SKIPPED", "Price is already at/below the SL."); return; }
   if(buy  && tk.bid >= tp) { SetExec(id, sym, side, "-", 0, tk.bid, sl, tp, 0, "SKIPPED", "Price already reached TP1."); return; }
   if(!buy && tk.ask >= sl) { SetExec(id, sym, side, "-", 0, tk.ask, sl, tp, 0, "SKIPPED", "Price is already at/above the SL."); return; }
   if(!buy && tk.ask <= tp) { SetExec(id, sym, side, "-", 0, tk.ask, sl, tp, 0, "SKIPPED", "Price already reached TP1."); return; }

   bool market = buy ? (tk.ask <= eHigh + tol) : (tk.bid >= eLow - tol);
   double price = market ? (buy ? tk.ask : tk.bid) : NormalizeDouble(buy ? eHigh : eLow, digits);
   if(!market && !UseLimitWhenFar)
   { SetExec(id, sym, side, "-", 0, price, sl, tp, 0, "SKIPPED", "Price moved away from the entry."); return; }

   // Broker's minimum distance for SL/TP
   if(MathAbs(price - sl) < minDist || MathAbs(tp - price) < minDist)
   { SetExec(id, sym, side, "-", 0, price, sl, tp, 0, "SKIPPED", "SL/TP are closer than the broker allows."); return; }

   trade.SetExpertMagicNumber(MagicNumber);
   trade.SetDeviationInPoints(SlippagePoints);
   trade.SetTypeFillingBySymbol(sym);
   string comment = "SB#" + id;
   ENUM_ORDER_TYPE mType = buy ? ORDER_TYPE_BUY : ORDER_TYPE_SELL;

   double shrink = 1.0;
   for(int attempt = 0; attempt < 8; attempt++)
   {
      double lots = MaxLots(sym, mType, price, shrink);
      if(lots <= 0)
      { SetExec(id, sym, side, market ? "MARKET" : "LIMIT", 0, price, sl, tp, 0, "SKIPPED",
                "Not enough free margin for even the smallest lot (another trade is using it)."); return; }
      bool ok;
      if(market) ok = buy ? trade.Buy(lots, sym, 0, sl, tp, comment) : trade.Sell(lots, sym, 0, sl, tp, comment);
      else       ok = buy ? trade.BuyLimit(lots, price, sym, sl, tp, ORDER_TIME_GTC, 0, comment)
                          : trade.SellLimit(lots, price, sym, sl, tp, ORDER_TIME_GTC, 0, comment);
      uint rc = trade.ResultRetcode();
      if(ok && (rc == TRADE_RETCODE_DONE || rc == TRADE_RETCODE_PLACED || rc == TRADE_RETCODE_DONE_PARTIAL))
      {
         double filled = market ? trade.ResultPrice() : price;
         if(filled <= 0) filled = price;
         long ticket = market ? (long)trade.ResultDeal() : (long)trade.ResultOrder();
         SetExec(id, sym, side, market ? "MARKET" : "LIMIT", trade.ResultVolume() > 0 ? trade.ResultVolume() : lots,
                 filled, sl, tp, ticket, market ? "OPENED" : "PENDING",
                 market ? "Max lots, SL and TP1 set." : StringFormat("Price moved away: limit order at the entry, cancelled after %d h if not filled.", LimitHours));
         return;
      }
      if(rc == TRADE_RETCODE_NO_MONEY) { shrink *= 0.85; continue; }   // margin estimate too high: try a bit smaller
      SetExec(id, sym, side, market ? "MARKET" : "LIMIT", lots, price, sl, tp, 0, "FAILED",
              StringFormat("MT5 refused: %s (%u)", trade.ResultRetcodeDescription(), rc));
      return;
   }
   SetExec(id, sym, side, market ? "MARKET" : "LIMIT", 0, price, sl, tp, 0, "FAILED", "Not enough margin after several tries.");
}

//+------------------------------------------------------------------+
void ReadFeed()
{
   string text = (Bridge == BRIDGE_WEB) ? WebGet("/api/bot/feed") : ReadCommon("orders.txt");
   if(text == "") return;
   string lines[];
   int n = StringSplit(text, '\n', lines);
   for(int k = 0; k < n; k++)
   {
      string line = lines[k]; StringTrimLeft(line); StringTrimRight(line);
      string f[];
      int c = StringSplit(line, '|', f);
      if(c >= 2 && f[0] == "ENABLED") { g_enabled = (f[1] == "1"); continue; }
      if(c >= 10 && f[0] == "ORDER" && g_enabled)
         Handle(f[1], f[2], f[3], StringToDouble(f[4]), StringToDouble(f[5]), StringToDouble(f[6]),
                StringToDouble(f[7]), StringToInteger(f[9]));
   }
}

//+------------------------------------------------------------------+
//| Pending orders: cancel old ones, notice fills                    |
//+------------------------------------------------------------------+
void CheckPending()
{
   for(int i = OrdersTotal() - 1; i >= 0; i--)
   {
      ulong t = OrderGetTicket(i);
      if(t == 0 || OrderGetInteger(ORDER_MAGIC) != MagicNumber) continue;
      datetime setup = (datetime)OrderGetInteger(ORDER_TIME_SETUP);
      if(TimeCurrent() - setup > LimitHours * 3600)
      {
         string c = OrderGetString(ORDER_COMMENT);
         if(trade.OrderDelete(t) && StringFind(c, "SB#") == 0)
         {
            int e = FindExec(StringSubstr(c, 3));
            if(e >= 0) { ex_status[e] = "EXPIRED"; ex_reason[e] = "The limit order was not filled in time and was cancelled."; }
         }
      }
   }
   for(int i = PositionsTotal() - 1; i >= 0; i--)
   {
      ulong t = PositionGetTicket(i);
      if(t == 0 || PositionGetInteger(POSITION_MAGIC) != MagicNumber) continue;
      string c = PositionGetString(POSITION_COMMENT);
      if(StringFind(c, "SB#") != 0) continue;
      int e = FindExec(StringSubstr(c, 3));
      if(e >= 0 && ex_status[e] == "PENDING")
      { ex_status[e] = "OPENED"; ex_price[e] = PositionGetDouble(POSITION_PRICE_OPEN); ex_reason[e] = "The limit order was filled."; }
   }
}

//+------------------------------------------------------------------+
//| Closed trades and stats (from MT5's own history)                 |
//+------------------------------------------------------------------+
void BuildDeals()
{
   if(!HistorySelect(TimeCurrent() - 90 * 86400, TimeCurrent() + 86400)) return;
   int n = HistoryDealsTotal();
   long   posIds[]; string posComment[], posSym[]; double posOpen[], posVol[]; long posTime[]; long posType[];
   // 1) entries made by this bot
   for(int i = 0; i < n; i++)
   {
      ulong d = HistoryDealGetTicket(i);
      if(HistoryDealGetInteger(d, DEAL_MAGIC) != MagicNumber || HistoryDealGetInteger(d, DEAL_ENTRY) != DEAL_ENTRY_IN) continue;
      int k = ArraySize(posIds);
      ArrayResize(posIds, k + 1); ArrayResize(posComment, k + 1); ArrayResize(posOpen, k + 1);
      ArrayResize(posVol, k + 1); ArrayResize(posTime, k + 1); ArrayResize(posType, k + 1); ArrayResize(posSym, k + 1);
      posSym[k] = HistoryDealGetString(d, DEAL_SYMBOL);
      posIds[k] = HistoryDealGetInteger(d, DEAL_POSITION_ID);
      posComment[k] = HistoryDealGetString(d, DEAL_COMMENT);
      posOpen[k] = HistoryDealGetDouble(d, DEAL_PRICE);
      posVol[k] = HistoryDealGetDouble(d, DEAL_VOLUME);
      posTime[k] = HistoryDealGetInteger(d, DEAL_TIME);
      posType[k] = HistoryDealGetInteger(d, DEAL_TYPE);
   }
   // 2) their exits
   string out = "";
   int trades = 0, wins = 0, losses = 0; double net = 0;
   for(int k = 0; k < ArraySize(posIds); k++)
   {
      double profit = 0, closePrice = 0; long closeTime = 0; string reason = "OTHER"; bool closed = false;
      for(int i = 0; i < n; i++)
      {
         ulong d = HistoryDealGetTicket(i);
         if(HistoryDealGetInteger(d, DEAL_POSITION_ID) != posIds[k]) continue;
         profit += HistoryDealGetDouble(d, DEAL_PROFIT) + HistoryDealGetDouble(d, DEAL_SWAP) + HistoryDealGetDouble(d, DEAL_COMMISSION);
         long entry = HistoryDealGetInteger(d, DEAL_ENTRY);
         if(entry == DEAL_ENTRY_OUT || entry == DEAL_ENTRY_OUT_BY)
         {
            closed = true;
            closePrice = HistoryDealGetDouble(d, DEAL_PRICE);
            closeTime = HistoryDealGetInteger(d, DEAL_TIME);
            long r = HistoryDealGetInteger(d, DEAL_REASON);
            reason = (r == DEAL_REASON_TP) ? "TP" : (r == DEAL_REASON_SL) ? "SL" : (r == DEAL_REASON_SO) ? "STOP-OUT" : "OTHER";
         }
      }
      if(!closed) continue;
      string oid = (StringFind(posComment[k], "SB#") == 0) ? StringSubstr(posComment[k], 3) : "";
      trades++; net += profit;
      if(profit > 0) wins++; else losses++;
      out += StringFormat("DEAL|%s|%I64d|%s|%s|%s|%I64d|%s|%I64d|%s|%s|%s\r\n", oid, posIds[k], posSym[k],
                          posType[k] == DEAL_TYPE_BUY ? "BUY" : "SELL", D(posVol[k], 2), posTime[k], D(posOpen[k]),
                          closeTime, D(closePrice), D(profit, 2), reason);
   }
   g_dealsText = out; g_trades = trades; g_wins = wins; g_losses = losses; g_net = net;
}

int OpenPositions()
{
   int c = 0;
   for(int i = PositionsTotal() - 1; i >= 0; i--)
      if(PositionGetTicket(i) > 0 && PositionGetInteger(POSITION_MAGIC) == MagicNumber) c++;
   return c;
}

string StatusText()
{
   bool algo = TerminalInfoInteger(TERMINAL_TRADE_ALLOWED) && MQLInfoInteger(MQL_TRADE_ALLOWED);
   string s = "";
   s += "EA_VERSION=" + EA_VER + "\r\n";
   s += StringFormat("TIME=%I64d\r\n", (long)TimeGMT());
   s += "ACCOUNT_DEMO=" + (IsDemo() ? "1" : "0") + "\r\n";
   s += "SERVER=" + AccountInfoString(ACCOUNT_SERVER) + "\r\n";
   s += "CURRENCY=" + AccountInfoString(ACCOUNT_CURRENCY) + "\r\n";
   s += "BALANCE=" + D(AccountInfoDouble(ACCOUNT_BALANCE), 2) + "\r\n";
   s += "EQUITY=" + D(AccountInfoDouble(ACCOUNT_EQUITY), 2) + "\r\n";
   s += "FREE_MARGIN=" + D(AccountInfoDouble(ACCOUNT_MARGIN_FREE), 2) + "\r\n";
   s += "ALGO_TRADING=" + (algo ? "1" : "0") + "\r\n";
   s += "BOT_ENABLED=" + (g_enabled ? "1" : "0") + "\r\n";
   s += StringFormat("OPEN_POSITIONS=%d\r\nTRADES=%d\r\nWINS=%d\r\nLOSSES=%d\r\nNET=%s\r\n",
                     OpenPositions(), g_trades, g_wins, g_losses, D(g_net, 2));
   s += "LAST_ERROR=" + Clean(g_lastError) + "\r\n";
   return s;
}

void Report()
{
   if(Bridge == BRIDGE_WEB) WebPost("/api/bot/report", StatusText() + ExecText() + g_dealsText);
   else
   {
      WriteCommon("executions.txt", ExecText());
      WriteCommon("deals.txt", g_dealsText);
      WriteCommon("status.txt", StatusText());          // written last: the board reads when this changes
   }
   double rate = g_trades > 0 ? 100.0 * g_wins / g_trades : 0;
   Comment(StringFormat("SignalBoardTrader %s  —  %s\nBot: %s   Trades: %d   Wins: %d   Losses: %d   Win rate: %s   Net: %s %s\n%s",
           EA_VER, IsDemo() ? "DEMO account" : "REAL ACCOUNT: NOT TRADING", g_enabled ? "ON" : "OFF (switched off on the board)",
           g_trades, g_wins, g_losses, g_trades > 0 ? DoubleToString(rate, 0) + "%" : "-", D(g_net, 2),
           AccountInfoString(ACCOUNT_CURRENCY), g_lastError));
}

//+------------------------------------------------------------------+
int OnInit()
{
   if(!IsDemo())
   {
      Alert("SignalBoardTrader only runs on DEMO accounts. This is a real-money account, so it will not trade.");
      return INIT_FAILED;
   }
   if(Bridge == BRIDGE_WEB && (BoardUrl == "" || BotToken == ""))
   {
      Alert("SignalBoardTrader: web mode needs BoardUrl and BotToken.");
      return INIT_PARAMETERS_INCORRECT;
   }
   FolderCreate(FOLDER, FILE_COMMON);
   LoadExecs();
   BuildDeals();
   EventSetMillisecondTimer(1000);
   PrintFormat("SignalBoardTrader %s started (%s mode). Common folder: %s", EA_VER,
               Bridge == BRIDGE_WEB ? "web" : "files", TerminalInfoString(TERMINAL_COMMONDATA_PATH));
   Report();
   return INIT_SUCCEEDED;
}

void OnDeinit(const int reason)
{
   EventKillTimer();
   Comment("");
}

void OnTimer()
{
   if(!IsDemo())
   {
      g_lastError = "Not a demo account — the bot stopped and removed itself.";
      Report();
      ExpertRemove();
      return;
   }
   ReadFeed();
   CheckPending();
   if(TimeLocal() - g_lastDeals >= 10) { BuildDeals(); g_lastDeals = TimeLocal(); }
   if(TimeLocal() - g_lastReport >= 3) { Report(); g_lastReport = TimeLocal(); }
}

void OnTradeTransaction(const MqlTradeTransaction &trans, const MqlTradeRequest &request, const MqlTradeResult &result)
{
   if(trans.type == TRADE_TRANSACTION_DEAL_ADD) g_lastDeals = 0;      // refresh closed trades soon
}
//+------------------------------------------------------------------+
