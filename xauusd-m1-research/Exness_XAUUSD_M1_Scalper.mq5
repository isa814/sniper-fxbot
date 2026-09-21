//+------------------------------------------------------------------+
//| Exness XAUUSD M1 Scalper [Research]                              |
//| BUY/SELL research indicator for MetaTrader 5 / Exness XAUUSD     |
//+------------------------------------------------------------------+
#property copyright "Research indicator"
#property version   "1.00"
#property indicator_chart_window
#property indicator_buffers 2
#property indicator_plots   2

#property indicator_label1  "BUY"
#property indicator_type1   DRAW_ARROW
#property indicator_color1  clrLime
#property indicator_width1  2

#property indicator_label2  "SELL"
#property indicator_type2   DRAW_ARROW
#property indicator_color2  clrRed
#property indicator_width2  2

input int FastEmaPeriod = 9;
input int SlowEmaPeriod = 21;
input int RsiPeriod = 7;
input double RsiBuyTrigger = 55.0;
input double RsiSellTrigger = 45.0;
input int AdxPeriod = 14;
input double MinAdx = 18.0;
input int AtrPeriod = 14;
input double MinAtrPercent = 0.015;
input int CooldownBars = 5;
input bool UseVwapFilter = true;
input bool UseAdxFilter = true;
input bool UseAtrFilter = true;
input bool AllowAsiaSignals = false;
input bool AllowLondonSignals = true;
input bool AllowNewYorkSignals = true;
input int AsiaStartHour = 0;
input int AsiaEndHour = 7;
input int LondonStartHour = 7;
input int LondonEndHour = 12;
input int NewYorkStartHour = 12;
input int NewYorkEndHour = 17;
input bool DrawSessionDividers = true;
input bool ShowStatusComment = true;

double BuyBuffer[];
double SellBuffer[];

int fastEmaHandle = INVALID_HANDLE;
int slowEmaHandle = INVALID_HANDLE;
int rsiHandle = INVALID_HANDLE;
int adxHandle = INVALID_HANDLE;
int atrHandle = INVALID_HANDLE;

double fastEma[];
double slowEma[];
double rsiValues[];
double adxValues[];
double plusDi[];
double minusDi[];
double atrValues[];
double vwapValues[];

bool IsXauSymbol()
{
   string symbol = _Symbol;
   StringToUpper(symbol);
   return StringFind(symbol, "XAUUSD") >= 0 || StringFind(symbol, "GOLD") >= 0;
}

bool HourInSession(const int hour, const int startHour, const int endHour)
{
   if(startHour == endHour)
      return true;

   if(startHour < endHour)
      return hour >= startHour && hour < endHour;

   return hour >= startHour || hour < endHour;
}

bool IsAllowedSession(const datetime barTime)
{
   MqlDateTime dt;
   TimeToStruct(barTime, dt);

   bool inAsia = HourInSession(dt.hour, AsiaStartHour, AsiaEndHour);
   bool inLondon = HourInSession(dt.hour, LondonStartHour, LondonEndHour);
   bool inNewYork = HourInSession(dt.hour, NewYorkStartHour, NewYorkEndHour);

   return (AllowAsiaSignals && inAsia) ||
          (AllowLondonSignals && inLondon) ||
          (AllowNewYorkSignals && inNewYork);
}

void DrawDivider(const datetime barTime, const string name, const color lineColor)
{
   if(!DrawSessionDividers)
      return;

   if(ObjectFind(0, name) >= 0)
      return;

   ObjectCreate(0, name, OBJ_VLINE, 0, barTime, 0);
   ObjectSetInteger(0, name, OBJPROP_COLOR, lineColor);
   ObjectSetInteger(0, name, OBJPROP_STYLE, STYLE_DOT);
   ObjectSetInteger(0, name, OBJPROP_WIDTH, 1);
   ObjectSetInteger(0, name, OBJPROP_BACK, true);
}

void DrawSessionDividersForBar(const datetime currentTime, const datetime previousTime)
{
   if(!DrawSessionDividers)
      return;

   MqlDateTime currentDt;
   MqlDateTime previousDt;
   TimeToStruct(currentTime, currentDt);
   TimeToStruct(previousTime, previousDt);

   if(currentDt.hour == previousDt.hour)
      return;

   string prefix = "Exness_XAU_Session_";
   string stamp = IntegerToString(currentDt.year) + "_" +
                  IntegerToString(currentDt.mon) + "_" +
                  IntegerToString(currentDt.day) + "_" +
                  IntegerToString(currentDt.hour);

   if(currentDt.hour == AsiaStartHour)
      DrawDivider(currentTime, prefix + "Asia_" + stamp, clrSilver);
   if(currentDt.hour == LondonStartHour)
      DrawDivider(currentTime, prefix + "London_" + stamp, clrDodgerBlue);
   if(currentDt.hour == NewYorkStartHour)
      DrawDivider(currentTime, prefix + "NewYork_" + stamp, clrOrange);
}

int OnInit()
{
   SetIndexBuffer(0, BuyBuffer, INDICATOR_DATA);
   SetIndexBuffer(1, SellBuffer, INDICATOR_DATA);

   PlotIndexSetInteger(0, PLOT_ARROW, 233);
   PlotIndexSetInteger(1, PLOT_ARROW, 234);
   PlotIndexSetDouble(0, PLOT_EMPTY_VALUE, EMPTY_VALUE);
   PlotIndexSetDouble(1, PLOT_EMPTY_VALUE, EMPTY_VALUE);

   fastEmaHandle = iMA(_Symbol, PERIOD_CURRENT, FastEmaPeriod, 0, MODE_EMA, PRICE_CLOSE);
   slowEmaHandle = iMA(_Symbol, PERIOD_CURRENT, SlowEmaPeriod, 0, MODE_EMA, PRICE_CLOSE);
   rsiHandle = iRSI(_Symbol, PERIOD_CURRENT, RsiPeriod, PRICE_CLOSE);
   adxHandle = iADX(_Symbol, PERIOD_CURRENT, AdxPeriod);
   atrHandle = iATR(_Symbol, PERIOD_CURRENT, AtrPeriod);

   if(fastEmaHandle == INVALID_HANDLE ||
      slowEmaHandle == INVALID_HANDLE ||
      rsiHandle == INVALID_HANDLE ||
      adxHandle == INVALID_HANDLE ||
      atrHandle == INVALID_HANDLE)
   {
      Print("Failed to create indicator handles.");
      return INIT_FAILED;
   }

   IndicatorSetString(INDICATOR_SHORTNAME, "Exness XAUUSD M1 Scalper [Research]");
   return INIT_SUCCEEDED;
}

void OnDeinit(const int reason)
{
   if(fastEmaHandle != INVALID_HANDLE)
      IndicatorRelease(fastEmaHandle);
   if(slowEmaHandle != INVALID_HANDLE)
      IndicatorRelease(slowEmaHandle);
   if(rsiHandle != INVALID_HANDLE)
      IndicatorRelease(rsiHandle);
   if(adxHandle != INVALID_HANDLE)
      IndicatorRelease(adxHandle);
   if(atrHandle != INVALID_HANDLE)
      IndicatorRelease(atrHandle);

   Comment("");
}

int OnCalculate(const int rates_total,
                const int prev_calculated,
                const datetime &time[],
                const double &open[],
                const double &high[],
                const double &low[],
                const double &close[],
                const long &tick_volume[],
                const long &volume[],
                const int &spread[])
{
   int minBars = MathMax(SlowEmaPeriod, MathMax(AdxPeriod, AtrPeriod)) + 5;
   if(rates_total < minBars)
      return 0;

   ArraySetAsSeries(time, false);
   ArraySetAsSeries(open, false);
   ArraySetAsSeries(high, false);
   ArraySetAsSeries(low, false);
   ArraySetAsSeries(close, false);
   ArraySetAsSeries(tick_volume, false);
   ArraySetAsSeries(volume, false);
   ArraySetAsSeries(spread, false);

   ArrayResize(fastEma, rates_total);
   ArrayResize(slowEma, rates_total);
   ArrayResize(rsiValues, rates_total);
   ArrayResize(adxValues, rates_total);
   ArrayResize(plusDi, rates_total);
   ArrayResize(minusDi, rates_total);
   ArrayResize(atrValues, rates_total);
   ArrayResize(vwapValues, rates_total);

   ArraySetAsSeries(fastEma, false);
   ArraySetAsSeries(slowEma, false);
   ArraySetAsSeries(rsiValues, false);
   ArraySetAsSeries(adxValues, false);
   ArraySetAsSeries(plusDi, false);
   ArraySetAsSeries(minusDi, false);
   ArraySetAsSeries(atrValues, false);
   ArraySetAsSeries(vwapValues, false);

   if(CopyBuffer(fastEmaHandle, 0, 0, rates_total, fastEma) <= 0 ||
      CopyBuffer(slowEmaHandle, 0, 0, rates_total, slowEma) <= 0 ||
      CopyBuffer(rsiHandle, 0, 0, rates_total, rsiValues) <= 0 ||
      CopyBuffer(adxHandle, 0, 0, rates_total, adxValues) <= 0 ||
      CopyBuffer(adxHandle, 1, 0, rates_total, plusDi) <= 0 ||
      CopyBuffer(adxHandle, 2, 0, rates_total, minusDi) <= 0 ||
      CopyBuffer(atrHandle, 0, 0, rates_total, atrValues) <= 0)
   {
      return prev_calculated;
   }

   double cumulativePriceVolume = 0.0;
   double cumulativeVolume = 0.0;
   int previousDay = -1;
   int lastSignalIndex = -100000;

   for(int i = 0; i < rates_total; i++)
   {
      BuyBuffer[i] = EMPTY_VALUE;
      SellBuffer[i] = EMPTY_VALUE;

      MqlDateTime dt;
      TimeToStruct(time[i], dt);
      if(dt.day_of_year != previousDay)
      {
         cumulativePriceVolume = 0.0;
         cumulativeVolume = 0.0;
         previousDay = dt.day_of_year;
      }

      double typicalPrice = (high[i] + low[i] + close[i]) / 3.0;
      double barVolume = (double)MathMax(tick_volume[i], 1);
      cumulativePriceVolume += typicalPrice * barVolume;
      cumulativeVolume += barVolume;
      vwapValues[i] = cumulativePriceVolume / cumulativeVolume;

      if(i > 0)
         DrawSessionDividersForBar(time[i], time[i - 1]);
   }

   int lastClosedBar = rates_total - 2;
   for(int i = minBars; i <= lastClosedBar; i++)
   {
      bool sessionAllowed = IsAllowedSession(time[i]);
      bool cooldownOk = i - lastSignalIndex > CooldownBars;

      double atrPercent = 0.0;
      if(close[i] != 0.0)
         atrPercent = atrValues[i] / close[i] * 100.0;

      bool bullishTrend = fastEma[i] > slowEma[i] &&
                          fastEma[i] > fastEma[i - 1] &&
                          slowEma[i] >= slowEma[i - 1];
      bool bearishTrend = fastEma[i] < slowEma[i] &&
                          fastEma[i] < fastEma[i - 1] &&
                          slowEma[i] <= slowEma[i - 1];
      bool bullishLocation = !UseVwapFilter || close[i] > vwapValues[i];
      bool bearishLocation = !UseVwapFilter || close[i] < vwapValues[i];
      bool bullishImpulse = rsiValues[i - 1] <= RsiBuyTrigger && rsiValues[i] > RsiBuyTrigger;
      bool bearishImpulse = rsiValues[i - 1] >= RsiSellTrigger && rsiValues[i] < RsiSellTrigger;
      bool bullishStrengthOk = !UseAdxFilter || (adxValues[i] >= MinAdx && plusDi[i] > minusDi[i]);
      bool bearishStrengthOk = !UseAdxFilter || (adxValues[i] >= MinAdx && minusDi[i] > plusDi[i]);
      bool volatilityOk = !UseAtrFilter || atrPercent >= MinAtrPercent;

      bool buySignal = sessionAllowed &&
                       cooldownOk &&
                       bullishTrend &&
                       bullishLocation &&
                       bullishImpulse &&
                       bullishStrengthOk &&
                       volatilityOk;
      bool sellSignal = sessionAllowed &&
                        cooldownOk &&
                        bearishTrend &&
                        bearishLocation &&
                        bearishImpulse &&
                        bearishStrengthOk &&
                        volatilityOk;

      if(buySignal)
      {
         BuyBuffer[i] = low[i] - atrValues[i] * 0.25;
         lastSignalIndex = i;
      }
      else if(sellSignal)
      {
         SellBuffer[i] = high[i] + atrValues[i] * 0.25;
         lastSignalIndex = i;
      }
   }

   if(ShowStatusComment)
   {
      string status = "Exness XAUUSD M1 Scalper [Research]\n";
      status += "Symbol: " + _Symbol + "\n";
      status += "Timeframe: " + EnumToString((ENUM_TIMEFRAMES)_Period) + "\n";
      status += "Use XAUUSD on M1. Signals appear after candle close.\n";
      status += IsXauSymbol() ? "Symbol check: OK" : "Symbol check: use Exness XAUUSD/GOLD";
      Comment(status);
   }

   return rates_total;
}
