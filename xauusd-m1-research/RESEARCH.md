# Research Notes

## Why these components

The model combines complementary measurements:

- **EMA 9/21:** a responsive direction filter. Moving averages and momentum are
  related trend-following tools, but crossovers alone lag and whipsaw.
- **VWAP:** requires entries to occur on the trend-consistent side of the
  volume-weighted intraday reference. On OTC/CFD feeds, volume may be tick
  volume, so results are broker-dependent.
- **RSI 7:** confirms a fresh momentum push rather than labeling every trend
  bar. RSI is treated as a trend confirmation around 50, not as a simplistic
  overbought/oversold reversal trigger.
- **ADX:** rejects low-directionality conditions.
- **ATR:** normalizes the volatility filter and stop/target to the current gold
  regime rather than assuming a fixed dollar or “pip” distance.
- **Sessions:** gold price discovery and volatility are not uniform throughout
  the day. London and New York deserve separate measurement.

More indicators do not automatically improve a strategy. Each added gate cuts
sample size and raises overfitting risk. Every filter is therefore optional.

## Source material

- TradingView Pine Script v6 sessions:
  https://www.tradingview.com/pine-script-docs/concepts/sessions/
- TradingView strategy behavior and testing:
  https://www.tradingview.com/pine-script-docs/concepts/strategies/
- TradingView strategy properties, including commission and slippage:
  https://www.tradingview.com/support/solutions/43000628599-strategy-properties/
- TradingView publishing guidance on realistic costs:
  https://www.tradingview.com/pine-script-docs/writing/publishing/
- Moskowitz, Ooi, and Pedersen, *Time Series Momentum*:
  https://doi.org/10.1016/j.jfineco.2011.11.003
- Marshall, Nguyen, and Visaltanachoti, *Time-Series Momentum and Moving Average
  Trading Rules*:
  https://papers.ssrn.com/sol3/papers.cfm?abstract_id=2225551 — moving-average
  filters are closely connected to time-series momentum.
- Lucey et al., *Who sets the price of gold? London or New York?*:
  https://acfr.aut.ac.nz/__data/assets/pdf_file/0009/29790/T-Putnis-GoldILS-v4.3.pdf

The sources support the research structure—trend, momentum, volatility,
sessions, and realistic test costs. They do not validate these exact default
parameters or establish a guaranteed XAUUSD M1 edge.

## Falsifiable hypotheses

1. Requiring EMA, VWAP, and RSI agreement improves out-of-sample expectancy
   over EMA crossover alone after costs.
2. ADX and ATR filters reduce low-quality trades enough to offset fewer trades.
3. London and New York results differ materially after equal cost assumptions.
4. ATR-scaled exits are more stable across volatility regimes than fixed exits.

## Minimum experiment matrix

Compare:

- Baseline EMA 9/21 only.
- EMA + VWAP.
- EMA + VWAP + RSI.
- Full model with ADX and ATR filters.
- London only, New York only, and both.
- Default costs, 1.5x costs, and 2x costs.
- Stops at 0.8/1.2/1.6 ATR and targets at 1.2/1.8/2.4 ATR.

Do not choose the single best cell. Look for a broad, stable plateau across
nearby settings and independent periods.

## Known limitations

- TradingView historical execution is bar-based and cannot reconstruct the
  exact tick sequence inside every M1 candle.
- CFD feeds, tick volume, spread, and XAUUSD tick size vary by broker.
- News events can produce fills much worse than modeled slippage.
- UTC session defaults do not automatically represent seasonal London/New York
  local opens. Adjust them when daylight-saving time changes.
- Confirmed-bar logic reduces repainting but adds up to one bar of latency.
- Backtests are vulnerable to selection bias, parameter overfitting, and regime
  change.
