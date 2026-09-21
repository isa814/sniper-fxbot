"""Signal scoring engine for the safe V1 Forex bot.

The engine combines indicators, candlestick patterns, and available SMC outputs
into one simple score. It only returns a signal dictionary; it never places
trades.
"""

from __future__ import annotations

from typing import Any

import pandas as pd


def _empty_signal(symbol: str, timeframe: str, reason: str) -> dict[str, Any]:
    """Return a safe no-trade signal when analysis cannot continue."""
    return {
        "symbol": symbol,
        "timeframe": timeframe,
        "direction": "NO_TRADE",
        "score": 0,
        "trend_score": 0,
        "rsi_score": 0,
        "atr_score": 0,
        "candle_score": 0,
        "smc_score": 0,
        "final_score": 0,
        "reasons": [reason],
        "risk_level": "HIGH",
        "rejection_reason": reason,
    }


def _is_truthy(value: Any) -> bool:
    """Convert common dataframe values into a clean True/False answer."""
    if pd.isna(value):
        return False
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        cleaned = value.strip().lower()
        return cleaned not in {"", "false", "none", "no", "0", "not implemented"}
    return bool(value)


def _smc_direction(value: Any) -> str | None:
    """Read future SMC outputs and guess whether they support BUY or SELL.

    V1 SMC functions are placeholders today, but this helper allows later SMC
    code to return strings, dictionaries, or booleans without breaking the
    signal engine.
    """
    if isinstance(value, dict):
        for key in ("direction", "bias", "signal"):
            if key in value:
                return _smc_direction(value[key])

    text = str(value).lower()
    if "placeholder" in text or "not implemented" in text:
        return None

    buy_words = ("buy", "bullish", "long", "up", "demand", "support")
    sell_words = ("sell", "bearish", "short", "down", "supply", "resistance")

    if any(word in text for word in buy_words):
        return "BUY"
    if any(word in text for word in sell_words):
        return "SELL"
    return None


def _risk_level(score: int, atr_is_extreme: bool) -> str:
    """Classify risk using the project risk rules."""
    if atr_is_extreme:
        return "HIGH"
    if score >= 90:
        return "LOW"
    if score >= 60:
        return "MEDIUM"
    return "HIGH"


def generate_signal(df: pd.DataFrame, symbol: str, timeframe: str) -> dict[str, Any]:
    """Score the latest candle and return BUY, SELL, or NO_TRADE.

    The score is intentionally simple for V1:
    - 25 points for EMA trend alignment.
    - 15 points for RSI confirmation.
    - 10 points for normal ATR volatility.
    - 20 points for matching candlestick confirmation.
    - Up to 30 points for matching SMC confirmation.
    """
    if df is None or df.empty:
        return _empty_signal(symbol, timeframe, "No candle data available.")

    required_columns = {"close", "ema_20", "ema_50", "ema_200", "rsi", "atr"}
    missing_columns = sorted(required_columns - set(df.columns))
    if missing_columns:
        return _empty_signal(
            symbol,
            timeframe,
            f"Missing required columns for signal scoring: {', '.join(missing_columns)}",
        )

    latest = df.iloc[-1]
    trend_score = 0
    rsi_score = 0
    atr_score = 0
    candle_score = 0
    smc_score = 0
    reasons: list[str] = []
    direction_bias: str | None = None

    try:
        close = float(latest["close"])
        ema_20 = float(latest["ema_20"])
        ema_50 = float(latest["ema_50"])
        ema_200 = float(latest["ema_200"])
        rsi = float(latest["rsi"])
        atr = float(latest["atr"])
    except (TypeError, ValueError):
        return _empty_signal(symbol, timeframe, "Latest candle has invalid indicator values.")

    if pd.isna([close, ema_20, ema_50, ema_200, rsi, atr]).any():
        return _empty_signal(symbol, timeframe, "Latest candle has incomplete indicator values.")

    # EMA50 gives the relaxed V1 test direction. Full EMA stacking is a bonus.
    if close > ema_20 > ema_50 > ema_200:
        direction_bias = "BUY"
        trend_score = 25
        reasons.append("EMA trend aligned for BUY: close > EMA20 > EMA50 > EMA200.")
    elif close < ema_20 < ema_50 < ema_200:
        direction_bias = "SELL"
        trend_score = 25
        reasons.append("EMA trend aligned for SELL: close < EMA20 < EMA50 < EMA200.")
    elif close > ema_50:
        direction_bias = "BUY"
        trend_score = 25
        reasons.append("Relaxed BUY trend setup found: close > EMA50.")
    elif close < ema_50:
        direction_bias = "SELL"
        trend_score = 25
        reasons.append("Relaxed SELL trend setup found: close < EMA50.")
    else:
        reasons.append("EMA trend is not fully aligned.")

    # RSI confirms momentum without chasing overbought or oversold extremes.
    if direction_bias == "BUY" and 45 <= rsi <= 70:
        rsi_score = 15
        reasons.append("RSI confirms BUY momentum between 45 and 70.")
    elif direction_bias == "SELL" and 30 <= rsi <= 55:
        rsi_score = 15
        reasons.append("RSI confirms SELL momentum between 30 and 55.")
    else:
        reasons.append("RSI does not confirm the current direction bias.")

    # ATR is checked as a percentage of price so the rule adapts to symbols.
    atr_percent = atr / close if close else 0
    atr_is_very_low = atr_percent < 0.00015
    atr_is_extreme = atr_percent > 0.002

    if atr_is_extreme:
        reasons.append("ATR is extremely high, so risk is elevated.")
    elif atr_is_very_low:
        reasons.append("ATR is very low, so confidence is reduced.")
    else:
        atr_score = 10
        reasons.append("ATR volatility is normal.")

    # Candlestick patterns are optional, but they strengthen the latest signal.
    bullish_candle = any(
        _is_truthy(latest[column])
        for column in ("bullish_engulfing", "hammer")
        if column in df.columns
    )
    bearish_candle = any(
        _is_truthy(latest[column])
        for column in ("bearish_engulfing", "shooting_star")
        if column in df.columns
    )

    if direction_bias == "BUY" and bullish_candle:
        candle_score = 20
        reasons.append("Bullish candlestick confirmation found.")
    elif direction_bias == "SELL" and bearish_candle:
        candle_score = 20
        reasons.append("Bearish candlestick confirmation found.")
    else:
        reasons.append("No matching candlestick confirmation found.")

    # SMC confirmation is future-ready. Each aligned SMC clue adds 6 points.
    smc_columns = {
        "bos",
        "choch",
        "liquidity_sweep",
        "liquidity sweep",
        "order_block",
        "order block",
        "fvg",
    }
    for column in df.columns:
        normalized_column = column.lower().replace("-", "_")
        normalized_lookup = normalized_column.replace("_", " ")
        if normalized_column not in smc_columns and normalized_lookup not in smc_columns:
            continue

        smc_bias = _smc_direction(latest[column])
        if smc_bias == direction_bias:
            smc_score += 6
            reasons.append(f"SMC confirmation supports {direction_bias}: {column}.")
        elif smc_bias in {"BUY", "SELL"}:
            reasons.append(f"SMC output conflicts with {direction_bias or 'no bias'}: {column}.")

    if smc_score:
        smc_score = min(smc_score, 30)
    else:
        reasons.append("No matching SMC confirmation found. SMC is treated as optional bonus only.")

    score = min(trend_score + rsi_score + atr_score + candle_score + smc_score, 100)
    risk_level = _risk_level(score, atr_is_extreme)
    final_direction = direction_bias if score >= 60 and direction_bias in {"BUY", "SELL"} else "NO_TRADE"

    rejection_reason = ""
    if final_direction == "NO_TRADE":
        if direction_bias not in {"BUY", "SELL"}:
            rejection_reason = "No BUY or SELL direction bias."
        elif score < 60:
            rejection_reason = "Score below relaxed signal threshold."
        elif risk_level == "HIGH":
            rejection_reason = "Risk level is HIGH."
        else:
            rejection_reason = "Signal did not meet trade rules."

    return {
        "symbol": symbol,
        "timeframe": timeframe,
        "direction": final_direction,
        "score": score,
        "trend_score": trend_score,
        "rsi_score": rsi_score,
        "atr_score": atr_score,
        "candle_score": candle_score,
        "smc_score": smc_score,
        "final_score": score,
        "reasons": reasons,
        "risk_level": risk_level,
        "rejection_reason": rejection_reason,
    }
