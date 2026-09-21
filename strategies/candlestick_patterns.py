"""Basic candlestick pattern detection.

These rules are intentionally simple for V1. They are useful for learning and
testing, but should be improved before any live trading decisions are made.
"""

import pandas as pd


def _body_size(row: pd.Series) -> float:
    return abs(row["close"] - row["open"])


def _candle_range(row: pd.Series) -> float:
    return max(row["high"] - row["low"], 0.00001)


def add_candlestick_patterns(candles: pd.DataFrame) -> pd.DataFrame:
    """Add bullish/bearish engulfing, doji, hammer, and shooting star columns."""
    data = candles.copy()

    required_columns = {"open", "high", "low", "close"}
    if not required_columns.issubset(data.columns):
        raise ValueError(f"Missing required columns: {required_columns - set(data.columns)}")

    data["bullish_engulfing"] = False
    data["bearish_engulfing"] = False
    data["doji"] = False
    data["hammer"] = False
    data["shooting_star"] = False

    for index in range(1, len(data)):
        previous = data.iloc[index - 1]
        current = data.iloc[index]

        previous_bearish = previous["close"] < previous["open"]
        previous_bullish = previous["close"] > previous["open"]
        current_bullish = current["close"] > current["open"]
        current_bearish = current["close"] < current["open"]

        data.at[data.index[index], "bullish_engulfing"] = (
            previous_bearish
            and current_bullish
            and current["open"] <= previous["close"]
            and current["close"] >= previous["open"]
        )

        data.at[data.index[index], "bearish_engulfing"] = (
            previous_bullish
            and current_bearish
            and current["open"] >= previous["close"]
            and current["close"] <= previous["open"]
        )

        body = _body_size(current)
        candle_range = _candle_range(current)
        upper_wick = current["high"] - max(current["open"], current["close"])
        lower_wick = min(current["open"], current["close"]) - current["low"]

        data.at[data.index[index], "doji"] = body <= candle_range * 0.1
        data.at[data.index[index], "hammer"] = lower_wick >= body * 2 and upper_wick <= body
        data.at[data.index[index], "shooting_star"] = upper_wick >= body * 2 and lower_wick <= body

    return data
