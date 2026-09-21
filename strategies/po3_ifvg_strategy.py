"""Strict PO3 + inverse Fair Value Gap strategy for Forex Bot V1.

This module detects a complete ICT-style PO3 cycle:
accumulation -> manipulation sweep -> displacement -> iFVG flip -> retest.

It only returns strategy signals. It never places live trades.
"""

from __future__ import annotations

import logging
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd

from config.settings import (
    PO3_ACCUMULATION_LOOKBACK,
    PO3_ACCUMULATION_MAX_CANDLES,
    PO3_ACCUMULATION_MIN_CANDLES,
    PO3_ALLOW_SYMBOL_SPECIFIC_ACCUMULATION,
    PO3_ALLOWED_SESSIONS,
    PO3_AVOID_NEWS_ENABLED,
    PO3_COOLDOWN_CANDLES,
    PO3_FVG_LOOKBACK,
    PO3_IFVG_MIN_CONFIDENCE,
    PO3_IFVG_MIN_RR,
    PO3_IFVG_FLIP_LOOKBACK_CANDLES,
    PO3_IFVG_FLIP_REQUIRE_CLOSE,
    PO3_IFVG_RETEST_TOLERANCE_ATR,
    PO3_MAX_RANGE_ATR_MULTIPLIER,
    PO3_MAX_SPREAD_POINTS,
    PO3_MAX_TRADES_PER_SYMBOL_PER_SESSION,
    PO3_MIN_DISPLACEMENT_ATR_MULTIPLIER,
    PO3_MIN_VOLUME_RATIO,
    PO3_SESSION_TIMEZONE,
    PO3_SWEEP_LOOKBACK,
    PO3_XAUUSD_MAX_RANGE_ATR_MULTIPLIER,
)


logger = logging.getLogger(__name__)

DEBUG_FLAGS = {
    "accumulation_detected": False,
    "sweep_detected": False,
    "displacement_confirmed": False,
    "fvg_detected": False,
    "ifvg_flip_confirmed": False,
    "ifvg_retest_confirmed": False,
    "session_valid": False,
    "bias_valid": False,
    "spread_valid": False,
    "rr_valid": False,
}


def _signal_base(symbol: str, timeframe: str, flags: dict[str, bool] | None = None) -> dict[str, Any]:
    """Build the shared signal shape used for accepted and rejected setups."""
    debug_flags = DEBUG_FLAGS.copy()
    if flags:
        debug_flags.update(flags)

    return {
        "strategy": "PO3_IFVG",
        "symbol": symbol,
        "timeframe": timeframe,
        "direction": "NO_TRADE",
        "entry": None,
        "stop_loss": None,
        "take_profit": None,
        "risk_to_reward": 0,
        "accumulation_high": None,
        "accumulation_low": None,
        "manipulation_sweep_price": None,
        "ifvg_zone_high": None,
        "ifvg_zone_low": None,
        "fvg_type": None,
        "fvg_low": None,
        "fvg_high": None,
        "ifvg_type": None,
        "ifvg_low": None,
        "ifvg_high": None,
        "flipped_at": None,
        "flip_close": None,
        "retest_price": None,
        "range_atr_multiplier": None,
        "reason_for_entry": "",
        "confidence_score": 0,
        "rejection_reason": "",
        **debug_flags,
    }


def _reject(
    symbol: str,
    timeframe: str,
    reason: str,
    flags: dict[str, bool] | None = None,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return a rejected PO3+iFVG signal and log the reason."""
    signal = _signal_base(symbol, timeframe, flags)
    if details:
        signal.update(details)
    signal["rejection_reason"] = reason
    logger.info("PO3_IFVG rejected for %s %s: %s", symbol, timeframe, reason)
    return signal


def _validate_candles(candles: pd.DataFrame) -> None:
    required_columns = {"open", "high", "low", "close"}
    missing = sorted(required_columns - set(candles.columns))
    if missing:
        raise ValueError(f"Missing required candle columns: {', '.join(missing)}")


def _simple_atr(candles: pd.DataFrame, window: int = 14) -> pd.Series:
    if "atr" in candles.columns:
        return candles["atr"]
    high_low = candles["high"] - candles["low"]
    high_close = (candles["high"] - candles["close"].shift(1)).abs()
    low_close = (candles["low"] - candles["close"].shift(1)).abs()
    true_range = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
    return true_range.rolling(window=window, min_periods=1).mean()


def _position(candles: pd.DataFrame, label: Any) -> int:
    return int(candles.index.get_loc(label))


def _session_name(candle_time: Any) -> str | None:
    try:
        timestamp = pd.to_datetime(candle_time)
        if timestamp.tzinfo is None:
            # MT5 epoch candles are UTC even when pandas displays them as naive.
            timestamp = timestamp.tz_localize("UTC")
        else:
            timestamp = timestamp.tz_convert("UTC")
        timestamp = timestamp.tz_convert(ZoneInfo(PO3_SESSION_TIMEZONE))
        hour = int(timestamp.hour)
    except Exception:
        return None
    if 12 <= hour < 16:
        return "OVERLAP"
    if 7 <= hour < 16:
        return "LONDON"
    if 12 <= hour < 21:
        return "NEW_YORK"
    return None


def _spread_is_valid(candles: pd.DataFrame, current_spread: float | None) -> bool:
    spread = current_spread
    if spread is None and "spread" in candles.columns:
        spread = float(candles.iloc[-1]["spread"])
    return spread is None or spread <= PO3_MAX_SPREAD_POINTS


def _volume_is_valid(candles: pd.DataFrame) -> bool:
    if "tick_volume" not in candles.columns or len(candles) < 20:
        return True
    recent_volume = float(candles.iloc[-1]["tick_volume"])
    average_volume = float(candles["tick_volume"].tail(20).mean())
    return average_volume <= 0 or recent_volume >= average_volume * PO3_MIN_VOLUME_RATIO


def calculate_directional_bias(candles: pd.DataFrame) -> str | None:
    """Approximate M15/H1 bias from the supplied candles.

    In live mode this should be called with actual M15 or H1 candles. For
    backtesting, the engine can pass the current M5 history as a conservative
    proxy when higher timeframe candles are not being replayed.
    """
    if len(candles) < 50:
        return None

    bias_candles = candles.copy()
    if "time" in bias_candles.columns:
        try:
            bias_candles = bias_candles.set_index(pd.to_datetime(bias_candles["time"]))
            bias_candles = bias_candles["close"].resample("15min").last().dropna().to_frame("close")
        except Exception:
            bias_candles = candles

    if len(bias_candles) < 20:
        return None

    ema_50 = bias_candles["close"].ewm(span=50, adjust=False).mean().iloc[-1]
    close = float(bias_candles.iloc[-1]["close"])
    if close > ema_50:
        return "BUY"
    if close < ema_50:
        return "SELL"
    return None


def detect_accumulation_range(
    candles: pd.DataFrame,
    lookback: int = PO3_ACCUMULATION_LOOKBACK,
    exclude_recent: int = PO3_SWEEP_LOOKBACK,
    max_range_atr_multiplier: float = PO3_MAX_RANGE_ATR_MULTIPLIER,
    symbol: str = "",
) -> dict[str, Any] | None:
    """Find a balanced, non-trending range before the manipulation leg.

    Real accumulation does not always fit one exact window size, so this scans
    10-40 candle candidates and keeps the tightest valid range.
    """
    _validate_candles(candles)
    if len(candles) < PO3_ACCUMULATION_MIN_CANDLES + 5:
        return None

    atr_series = _simple_atr(candles)
    best_candidate = None
    best_score = None
    normalized_symbol = symbol.upper().strip()
    effective_max_range_atr = max_range_atr_multiplier
    if PO3_ALLOW_SYMBOL_SPECIFIC_ACCUMULATION and normalized_symbol.startswith("XAUUSD"):
        effective_max_range_atr = PO3_XAUUSD_MAX_RANGE_ATR_MULTIPLIER

    # JPY pairs are normally quoted to three decimals. Normalizing comparisons
    # avoids rejecting a range because of binary floating-point noise.
    price_precision = 3 if normalized_symbol.startswith("USDJPY") else 5
    comparison_tolerance = 10 ** (-(price_precision + 1))
    recent_gap = min(exclude_recent, max(5, len(candles) - PO3_ACCUMULATION_MIN_CANDLES))
    for recent_gap in [recent_gap]:
        for candidate_lookback in range(PO3_ACCUMULATION_MIN_CANDLES, PO3_ACCUMULATION_MAX_CANDLES + 1):
            start = len(candles) - candidate_lookback - recent_gap
            end = len(candles) - recent_gap
            if start < 0 or end <= start:
                continue

            window = candles.iloc[start:end]
            range_high = round(float(window["high"].max()), price_precision)
            range_low = round(float(window["low"].min()), price_precision)
            range_size = round(range_high - range_low, price_precision)
            if range_size <= comparison_tolerance:
                continue

            average_atr = float(atr_series.iloc[start:end].mean())
            if average_atr > 0 and range_size > average_atr * effective_max_range_atr + comparison_tolerance:
                continue

            first_close = float(window.iloc[0]["close"])
            last_close = float(window.iloc[-1]["close"])
            drift = abs(last_close - first_close)
            if drift > range_size * 0.65:
                continue

            midpoint = (range_high + range_low) / 2
            midpoint_balance = abs(float(window["close"].mean()) - midpoint)
            if midpoint_balance > range_size * 0.35:
                continue

            upper_touches = int((window["high"] >= range_high - range_size * 0.25).sum())
            lower_touches = int((window["low"] <= range_low + range_size * 0.25).sum())
            if upper_touches < 1 or lower_touches < 1:
                continue

            candidate_score = range_size / average_atr if average_atr > 0 else range_size
            if best_score is None or candidate_score < best_score:
                best_score = candidate_score
                best_candidate = {
                    "high": range_high,
                    "low": range_low,
                    "start_index": window.index[0],
                    "end_index": window.index[-1],
                    "start_position": start,
                    "end_position": end - 1,
                    "range_size": range_size,
                    "average_atr": average_atr,
                    "range_atr_multiplier": round(candidate_score, 3),
                    "max_range_atr_multiplier": effective_max_range_atr,
                }

    return best_candidate


def confirm_displacement(
    candles: pd.DataFrame,
    sweep: dict[str, Any],
    atr_multiplier: float = PO3_MIN_DISPLACEMENT_ATR_MULTIPLIER,
) -> bool:
    """Confirm a strong body candle away from the manipulation sweep."""
    if not sweep:
        return False
    atr = _simple_atr(candles)
    after_sweep = candles.iloc[sweep["position"] + 1 : sweep["position"] + 7]
    if after_sweep.empty:
        return False

    prior_atr = float(atr.iloc[max(0, sweep["position"] - 14) : sweep["position"]].mean())
    for label, candle in after_sweep.iterrows():
        candle_atr = prior_atr or float(atr.loc[label])
        body = abs(float(candle["close"]) - float(candle["open"]))
        if candle_atr <= 0 or body < candle_atr * atr_multiplier:
            continue
        if sweep["direction"] == "BUY" and float(candle["close"]) > float(candle["open"]):
            return True
        if sweep["direction"] == "SELL" and float(candle["close"]) < float(candle["open"]):
            return True
    return False


def detect_liquidity_sweep(
    candles: pd.DataFrame,
    accumulation_range: dict[str, Any],
    lookback: int = PO3_SWEEP_LOOKBACK,
) -> dict[str, Any] | None:
    """Detect manipulation, while rejecting ordinary breakouts."""
    if not accumulation_range:
        return None
    search_start = accumulation_range["end_position"] + 1
    search_window = candles.iloc[search_start:].tail(lookback)

    for label, candle in search_window.iterrows():
        pos = _position(candles, label)
        low = float(candle["low"])
        high = float(candle["high"])
        close = float(candle["close"])

        if low < accumulation_range["low"]:
            sweep = {"direction": "BUY", "side": "sell_side", "price": low, "index": label, "position": pos}
            returned = close >= accumulation_range["low"]
            if returned or confirm_displacement(candles, sweep):
                return sweep

        if high > accumulation_range["high"]:
            sweep = {"direction": "SELL", "side": "buy_side", "price": high, "index": label, "position": pos}
            returned = close <= accumulation_range["high"]
            if returned or confirm_displacement(candles, sweep):
                return sweep
    return None


def detect_fvg(candles: pd.DataFrame, lookback: int = PO3_FVG_LOOKBACK) -> list[dict[str, Any]]:
    """Detect normal bullish and bearish three-candle FVG zones."""
    _validate_candles(candles)
    fvgs: list[dict[str, Any]] = []
    start = max(2, len(candles) - lookback)
    for pos in range(start, len(candles)):
        first = candles.iloc[pos - 2]
        third = candles.iloc[pos]
        if float(first["high"]) < float(third["low"]):
            fvgs.append({
                "type": "bullish",
                "zone_low": float(first["high"]),
                "zone_high": float(third["low"]),
                "created_index": candles.index[pos],
                "created_position": pos,
            })
        if float(first["low"]) > float(third["high"]):
            fvgs.append({
                "type": "bearish",
                "zone_low": float(third["high"]),
                "zone_high": float(first["low"]),
                "created_index": candles.index[pos],
                "created_position": pos,
            })
    return fvgs


def _ifvg_source_candidates(
    fvgs: list[dict[str, Any]],
    sweep: dict[str, Any],
    lookback: int = PO3_IFVG_FLIP_LOOKBACK_CANDLES,
) -> list[dict[str, Any]]:
    """Return opposite FVGs close enough to participate in the sweep cycle."""
    if not sweep:
        return []
    required_type = "bearish" if sweep["direction"] == "BUY" else "bullish"
    first_position = max(2, sweep["position"] - lookback)
    last_position = sweep["position"] + lookback
    return [
        fvg
        for fvg in fvgs
        if fvg["type"] == required_type
        and first_position <= fvg["created_position"] <= last_position
    ]


def detect_ifvg_flip(
    candles: pd.DataFrame,
    fvgs: list[dict[str, Any]],
    sweep: dict[str, Any],
    lookback: int = PO3_IFVG_FLIP_LOOKBACK_CANDLES,
) -> dict[str, Any] | None:
    """Detect an opposite FVG invalidation after the manipulation sweep.

    A sell-side sweep can flip a bearish FVG bullish only after a close above
    its high. A buy-side sweep follows the mirrored rule for a bullish FVG.
    """
    if not sweep:
        return None

    search_end = min(len(candles), sweep["position"] + lookback + 1)
    for fvg in reversed(_ifvg_source_candidates(fvgs, sweep, lookback)):
        search_start = max(sweep["position"] + 1, fvg["created_position"] + 1)
        after_sweep_and_fvg = candles.iloc[search_start:search_end]
        for label, candle in after_sweep_and_fvg.iterrows():
            close = float(candle["close"])
            if sweep["direction"] == "BUY":
                flipped = close > fvg["zone_high"] if PO3_IFVG_FLIP_REQUIRE_CLOSE else float(candle["high"]) > fvg["zone_high"]
                ifvg_type = "bullish"
            else:
                flipped = close < fvg["zone_low"] if PO3_IFVG_FLIP_REQUIRE_CLOSE else float(candle["low"]) < fvg["zone_low"]
                ifvg_type = "bearish"
            if not flipped:
                continue

            flipped_at = candle["time"] if "time" in candle.index else label
            return {
                **fvg,
                "direction": sweep["direction"],
                "ifvg_type": ifvg_type,
                "ifvg_low": float(fvg["zone_low"]),
                "ifvg_high": float(fvg["zone_high"]),
                "flipped_at": flipped_at,
                "flipped_position": _position(candles, label),
                "flip_close": close,
            }
    return None


def _ifvg_retest_details(candles: pd.DataFrame, ifvg: dict[str, Any]) -> dict[str, Any]:
    """Evaluate the latest post-flip candle against an ATR-expanded zone."""
    details = {"confirmed": False, "retest_price": None}
    if not ifvg or candles.empty:
        return details

    post_flip = candles
    if "time" in candles.columns and ifvg.get("flipped_at") is not None:
        try:
            candle_times = pd.to_datetime(candles["time"], utc=True)
            flipped_at = pd.to_datetime(ifvg["flipped_at"], utc=True)
            post_flip = candles.loc[candle_times > flipped_at]
        except Exception:
            post_flip = candles
    elif ifvg.get("flipped_position") is not None and ifvg["flipped_position"] < len(candles):
        post_flip = candles.iloc[ifvg["flipped_position"] + 1 :]

    if post_flip.empty:
        return details

    latest = post_flip.iloc[-1]
    atr_value = float(_simple_atr(candles).iloc[-1])
    tolerance = max(0.0, atr_value * PO3_IFVG_RETEST_TOLERANCE_ATR)
    zone_low_value = ifvg.get("ifvg_low")
    zone_high_value = ifvg.get("ifvg_high")
    zone_low = float(zone_low_value if zone_low_value is not None else ifvg["zone_low"])
    zone_high = float(zone_high_value if zone_high_value is not None else ifvg["zone_high"])
    low = float(latest["low"])
    high = float(latest["high"])
    close = float(latest["close"])
    touched_or_near = low <= zone_high + tolerance and high >= zone_low - tolerance

    if ifvg["direction"] == "BUY":
        details["retest_price"] = low
        confirmed_reaction = close > zone_high
        not_chasing = atr_value <= 0 or close - zone_high <= atr_value
    else:
        details["retest_price"] = high
        confirmed_reaction = close < zone_low
        not_chasing = atr_value <= 0 or zone_low - close <= atr_value

    details["confirmed"] = bool(touched_or_near and confirmed_reaction and not_chasing)
    return details


def confirm_ifvg_retest(candles: pd.DataFrame, ifvg: dict[str, Any]) -> bool:
    """Require a post-flip return near the iFVG with directional reaction."""
    return bool(_ifvg_retest_details(candles, ifvg)["confirmed"])


def confirm_entry(
    candles: pd.DataFrame,
    accumulation_range: dict[str, Any],
    sweep: dict[str, Any],
    ifvg: dict[str, Any],
    directional_bias: str | None,
    current_spread: float | None = None,
    trades_this_session: int = 0,
    news_block_active: bool = False,
) -> tuple[bool, dict[str, bool], list[str]]:
    """Apply final strict filters before a PO3+iFVG entry."""
    latest = candles.iloc[-1]
    flags = {
        "session_valid": False,
        "bias_valid": False,
        "spread_valid": _spread_is_valid(candles, current_spread),
    }
    reasons: list[str] = []

    if trades_this_session >= PO3_MAX_TRADES_PER_SYMBOL_PER_SESSION:
        return False, flags, ["Maximum PO3 trades for this symbol/session reached."]

    if "time" in candles.columns:
        session = _session_name(latest["time"])
        flags["session_valid"] = session in PO3_ALLOWED_SESSIONS
        if not flags["session_valid"]:
            return False, flags, [f"Outside allowed session: {session or 'NONE'}."]
        reasons.append(f"Session valid: {session}.")
    else:
        flags["session_valid"] = True

    if PO3_AVOID_NEWS_ENABLED and news_block_active:
        return False, flags, ["High-impact news filter is active."]

    if not flags["spread_valid"]:
        return False, flags, ["Spread is too high."]

    if not _volume_is_valid(candles):
        return False, flags, ["Tick volume is too low."]

    close = float(latest["close"])
    if accumulation_range["low"] <= close <= accumulation_range["high"]:
        return False, flags, ["Price is still inside accumulation."]

    flags["bias_valid"] = directional_bias == sweep["direction"]
    if not flags["bias_valid"]:
        return False, flags, [f"Directional bias is not aligned. Bias={directional_bias}."]

    return True, flags, reasons + ["All strict PO3 entry filters passed."]


def calculate_po3_ifvg_sl_tp(
    direction: str,
    entry: float,
    accumulation_range: dict[str, Any],
    sweep: dict[str, Any],
    ifvg: dict[str, Any],
    minimum_rr: float = PO3_IFVG_MIN_RR,
) -> dict[str, float] | None:
    """Calculate SL/TP using manipulation extreme and minimum 1:2 RR."""
    if direction == "BUY":
        stop_loss = float(sweep["price"])
        risk = entry - stop_loss
        take_profit = max(float(accumulation_range["high"]), entry + risk * minimum_rr)
    elif direction == "SELL":
        stop_loss = float(sweep["price"])
        risk = stop_loss - entry
        take_profit = min(float(accumulation_range["low"]), entry - risk * minimum_rr)
    else:
        return None
    if risk <= 0:
        return None
    rr = abs(take_profit - entry) / risk
    if rr < minimum_rr:
        return None
    return {
        "entry": round(entry, 5),
        "stop_loss": round(stop_loss, 5),
        "take_profit": round(take_profit, 5),
        "risk_to_reward": round(rr, 2),
    }


def generate_po3_ifvg_signal(
    candles: pd.DataFrame,
    symbol: str = "",
    timeframe: str = "M5",
    directional_bias: str | None = None,
    entry_candles: pd.DataFrame | None = None,
    current_spread: float | None = None,
    trades_this_session: int = 0,
    news_block_active: bool = False,
) -> dict[str, Any]:
    """Generate a strict PO3+iFVG signal with detailed diagnostics."""
    try:
        _validate_candles(candles)
    except ValueError as error:
        return _reject(symbol, timeframe, str(error))

    execution_candles = entry_candles if entry_candles is not None else candles
    flags = DEBUG_FLAGS.copy()
    details: dict[str, Any] = {}
    latest_execution = execution_candles.iloc[-1]

    # Evaluate independent filters before stage-by-stage exits. This makes the
    # diagnostics useful without relaxing the strict setup sequence.
    if "time" in execution_candles.columns:
        flags["session_valid"] = _session_name(latest_execution["time"]) in PO3_ALLOWED_SESSIONS
    else:
        flags["session_valid"] = True
    flags["spread_valid"] = _spread_is_valid(execution_candles, current_spread)
    fvgs = detect_fvg(candles)
    flags["fvg_detected"] = bool(fvgs)
    if fvgs:
        latest_fvg = fvgs[-1]
        details.update({
            "fvg_type": latest_fvg["type"],
            "fvg_low": round(float(latest_fvg["zone_low"]), 5),
            "fvg_high": round(float(latest_fvg["zone_high"]), 5),
        })

    if len(candles) < PO3_ACCUMULATION_MIN_CANDLES + PO3_SWEEP_LOOKBACK + 5:
        return _reject(symbol, timeframe, "Not enough candles for strict PO3 detection.", flags, details)

    accumulation = detect_accumulation_range(candles, symbol=symbol)
    flags["accumulation_detected"] = accumulation is not None
    if not accumulation:
        return _reject(symbol, timeframe, "No clear balanced accumulation range detected.", flags, details)
    details.update({
        "accumulation_high": round(float(accumulation["high"]), 5),
        "accumulation_low": round(float(accumulation["low"]), 5),
        "range_atr_multiplier": accumulation.get("range_atr_multiplier"),
    })

    sweep = detect_liquidity_sweep(candles, accumulation)
    flags["sweep_detected"] = sweep is not None
    if not sweep:
        return _reject(symbol, timeframe, "No valid manipulation sweep detected.", flags, details)
    details["manipulation_sweep_price"] = round(float(sweep["price"]), 5)

    source_candidates = _ifvg_source_candidates(fvgs, sweep)
    if source_candidates:
        source_fvg = source_candidates[-1]
        details.update({
            "fvg_type": source_fvg["type"],
            "fvg_low": round(float(source_fvg["zone_low"]), 5),
            "fvg_high": round(float(source_fvg["zone_high"]), 5),
        })

    flags["bias_valid"] = directional_bias == sweep["direction"]

    displacement_ok = confirm_displacement(candles, sweep)
    flags["displacement_confirmed"] = displacement_ok
    if not displacement_ok:
        return _reject(symbol, timeframe, "No strong displacement after manipulation.", flags, details)

    if not fvgs:
        return _reject(symbol, timeframe, "No FVG detected.", flags, details)

    ifvg = detect_ifvg_flip(candles, fvgs, sweep)
    flags["ifvg_flip_confirmed"] = ifvg is not None
    if not ifvg:
        return _reject(symbol, timeframe, "No valid iFVG flip confirmed.", flags, details)
    details.update({
        "ifvg_type": ifvg["ifvg_type"],
        "ifvg_low": round(float(ifvg["ifvg_low"]), 5),
        "ifvg_high": round(float(ifvg["ifvg_high"]), 5),
        "ifvg_zone_low": round(float(ifvg["ifvg_low"]), 5),
        "ifvg_zone_high": round(float(ifvg["ifvg_high"]), 5),
        "flipped_at": ifvg["flipped_at"],
        "flip_close": round(float(ifvg["flip_close"]), 5),
    })

    latest_close = float(execution_candles.iloc[-1]["close"])
    if accumulation["low"] <= latest_close <= accumulation["high"]:
        return _reject(symbol, timeframe, "Price is still inside accumulation.", flags, details)

    retest = _ifvg_retest_details(execution_candles, ifvg)
    flags["ifvg_retest_confirmed"] = bool(retest["confirmed"])
    details["retest_price"] = retest["retest_price"]
    if not flags["ifvg_retest_confirmed"]:
        return _reject(symbol, timeframe, "No iFVG retest confirmation.", flags, details)

    entry = float(execution_candles.iloc[-1]["close"])
    sl_tp = calculate_po3_ifvg_sl_tp(sweep["direction"], entry, accumulation, sweep, ifvg)
    flags["rr_valid"] = sl_tp is not None

    entry_ok, entry_flags, entry_reasons = confirm_entry(
        candles=execution_candles,
        accumulation_range=accumulation,
        sweep=sweep,
        ifvg=ifvg,
        directional_bias=directional_bias,
        current_spread=current_spread,
        trades_this_session=trades_this_session,
        news_block_active=news_block_active,
    )
    flags.update(entry_flags)
    if not entry_ok:
        return _reject(symbol, timeframe, " ".join(entry_reasons), flags, details)

    if not sl_tp:
        return _reject(symbol, timeframe, "Risk-to-reward is below 1:2 or SL is invalid.", flags, details)

    confidence = 100 if all(flags.values()) else 85
    if confidence < PO3_IFVG_MIN_CONFIDENCE:
        return _reject(symbol, timeframe, "Confidence score below strict PO3 minimum.", flags, details)

    reason = " | ".join([
        "Strict PO3 cycle complete",
        f"{sweep['side']} liquidity sweep",
        "Displacement confirmed",
        "iFVG flip confirmed",
        "iFVG retest confirmed",
        *entry_reasons,
    ])
    logger.info("PO3_IFVG accepted for %s %s: %s", symbol, timeframe, reason)

    signal = _signal_base(symbol, timeframe, flags)
    signal.update(details)
    signal.update({
        "direction": sweep["direction"],
        "entry": sl_tp["entry"],
        "stop_loss": sl_tp["stop_loss"],
        "take_profit": sl_tp["take_profit"],
        "risk_to_reward": sl_tp["risk_to_reward"],
        "reason_for_entry": reason,
        "confidence_score": confidence,
    })
    return signal
