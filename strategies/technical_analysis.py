"""Technical analysis indicators for the Forex bot."""

import pandas as pd
from ta.momentum import RSIIndicator
from ta.trend import EMAIndicator
from ta.volatility import AverageTrueRange


def add_technical_indicators(candles: pd.DataFrame) -> pd.DataFrame:
    """Add EMA 20, EMA 50, EMA 200, RSI, and ATR columns."""
    data = candles.copy()

    required_columns = {"high", "low", "close"}
    if not required_columns.issubset(data.columns):
        raise ValueError(f"Missing required columns: {required_columns - set(data.columns)}")

    data["ema_20"] = EMAIndicator(close=data["close"], window=20).ema_indicator()
    data["ema_50"] = EMAIndicator(close=data["close"], window=50).ema_indicator()
    data["ema_200"] = EMAIndicator(close=data["close"], window=200).ema_indicator()
    data["rsi"] = RSIIndicator(close=data["close"], window=14).rsi()
    data["atr"] = AverageTrueRange(
        high=data["high"],
        low=data["low"],
        close=data["close"],
        window=14,
    ).average_true_range()

    return data
