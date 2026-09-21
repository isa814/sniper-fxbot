"""Simple backtest placeholder.

This file provides a beginner-friendly starting point for future strategy tests.
It does not run real trading logic yet.
"""

import pandas as pd


def run_simple_backtest(candles: pd.DataFrame) -> dict[str, int]:
    """Return basic information about the candle data being tested."""
    if candles.empty:
        return {"candles_tested": 0}

    return {"candles_tested": len(candles)}
