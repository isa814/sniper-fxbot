# XAUUSD M1 Session Scalper Research Project

This project is a research framework for testing short-term XAUUSD signals on
TradingView. It is not financial advice and it does not promise profitability.
One-minute gold is noisy, spread-sensitive, and vulnerable to slippage and news
spikes. Validate every setting with your broker's own XAUUSD feed.

## Files

- `xauusd_m1_session_scalper_indicator.pine` — chart indicator with BUY/SELL
  markers, session dividers, trend overlays, alerts, and suggested ATR risk
  levels.
- `exness_xauusd_m1_scalper_indicator.pine` — Exness-branded version of the
  indicator for XAUUSD / XAUUSD suffix symbols on TradingView.
- `xauusd_m1_session_scalper_strategy.pine` — backtestable version with
  ATR-based stop-loss and take-profit.
- `RESEARCH.md` — design rationale, source material, test plan, and limitations.

## Signal model

A BUY requires all enabled conditions to agree:

1. The fast EMA is above the slow EMA and both are rising.
2. Price is above session VWAP.
3. RSI crosses above its bullish trigger.
4. ADX is above the minimum trend-strength threshold.
5. ATR is large enough relative to price to reject dead markets.
6. The bar belongs to an enabled trading session.
7. The bar has closed, and the cooldown since the prior signal has elapsed.

A SELL uses the exact inverse conditions. This is a trend/momentum continuation
model, not a reversal model.

## TradingView setup

1. Open an XAUUSD chart and select the 1-minute timeframe.
2. Open Pine Editor, paste the indicator file, and click **Add to chart**.
3. Keep the chart and script session timezone aligned. The defaults use UTC.
4. Set the London/New York hours to match the broker feed and daylight-saving
   regime. UTC market-open times shift seasonally.
5. Create alerts from `XAUUSD M1 BUY` and `XAUUSD M1 SELL`, selecting
   **Once Per Bar Close**.
6. Paste the strategy file separately to run Strategy Tester.

The indicator intentionally warns when used outside the 1-minute timeframe or
on a symbol whose ticker does not contain `XAU`.

## Starting settings

The defaults are hypotheses to test, not optimized claims:

- EMA: 9 / 21
- RSI: 7, bullish trigger 55, bearish trigger 45
- ADX: 14, minimum 18
- ATR: 14, minimum 0.015% of price
- Stop: 1.2 ATR
- Target: 1.8 ATR
- Signal cooldown: 5 bars
- Active sessions: London and New York

Broker XAUUSD specifications differ. Strategy Tester commission is set to a
percentage placeholder and slippage to ticks; update both under Strategy
Properties to approximate the actual venue. Spread is not modeled directly by
Pine strategies, so pessimistic slippage/commission assumptions are essential.

## Research workflow

Use at least 6–12 months of one-minute data where available:

1. Divide data chronologically into development, validation, and untouched
   forward-test periods.
2. Tune only on development data.
3. Select settings using validation data, not the best development profit.
4. Report trade count, profit factor, max drawdown, expectancy, and results by
   session and month.
5. Stress-test worse commission/slippage, nearby parameters, and delayed entry.
6. Paper trade before considering any live use.

Reject a configuration if performance depends on one month, a handful of
trades, one exact parameter value, or unrealistically frictionless fills.
