"""Multi-symbol market scanner for the safe V1 Forex bot.

The scanner loops through symbols, prepares the market data, and asks the
signal engine for a score. It does not place, modify, or close trades.
"""

from __future__ import annotations

from typing import Any

import MetaTrader5 as mt5

from config.settings import (
    ACTIVE_STRATEGY,
    PO3_BIAS_CANDLE_COUNT,
    PO3_BIAS_TIMEFRAME,
    PO3_OBSERVATION_MODE,
    PO3_ENTRY_CANDLE_COUNT,
    PO3_ENTRY_TIMEFRAME,
    PO3_STRUCTURE_CANDLE_COUNT,
    PO3_STRUCTURE_TIMEFRAME,
)
from execution.market_data import fetch_ohlc_data
from logs.po3_diagnostics import enrich_po3_diagnostics, log_po3_scan_diagnostics, signal_score
from strategies.candlestick_patterns import add_candlestick_patterns
from strategies.po3_ifvg_strategy import calculate_directional_bias, generate_po3_ifvg_signal
from strategies.signal_engine import generate_signal
from strategies.smc_engine import run_smc_checks
from strategies.technical_analysis import add_technical_indicators


TIMEFRAME_MAP = {
    "M1": mt5.TIMEFRAME_M1,
    "M2": mt5.TIMEFRAME_M2,
    "M3": mt5.TIMEFRAME_M3,
    "M4": mt5.TIMEFRAME_M4,
    "M5": mt5.TIMEFRAME_M5,
    "M6": mt5.TIMEFRAME_M6,
    "M10": mt5.TIMEFRAME_M10,
    "M12": mt5.TIMEFRAME_M12,
    "M15": mt5.TIMEFRAME_M15,
    "M20": mt5.TIMEFRAME_M20,
    "M30": mt5.TIMEFRAME_M30,
    "H1": mt5.TIMEFRAME_H1,
    "H2": mt5.TIMEFRAME_H2,
    "H3": mt5.TIMEFRAME_H3,
    "H4": mt5.TIMEFRAME_H4,
    "D1": mt5.TIMEFRAME_D1,
    "W1": mt5.TIMEFRAME_W1,
    "MN1": mt5.TIMEFRAME_MN1,
}


def _to_mt5_timeframe(timeframe: str | int) -> int:
    """Convert a friendly timeframe like M5 into the MT5 timeframe constant."""
    if isinstance(timeframe, int):
        return timeframe

    normalized_timeframe = str(timeframe).upper().strip()
    if normalized_timeframe not in TIMEFRAME_MAP:
        raise ValueError(f"Unsupported timeframe: {timeframe}")

    return TIMEFRAME_MAP[normalized_timeframe]


def _signal_error(symbol: str, timeframe: str, message: str) -> dict[str, Any]:
    """Build a safe NO_TRADE result when one symbol cannot be scanned."""
    signal = {
        "strategy": "PO3_IFVG" if ACTIVE_STRATEGY == "PO3_IFVG" else ACTIVE_STRATEGY,
        "symbol": symbol,
        "timeframe": timeframe,
        "direction": "NO_TRADE",
        "score": 0,
        "confidence_score": 0,
        "risk_level": "HIGH",
        "reasons": [message],
        "rejection_reason": message,
        "latest_price": "",
        "accumulation_detected": False,
        "sweep_detected": False,
        "displacement_confirmed": False,
        "fvg_detected": False,
        "ifvg_flip_confirmed": False,
        "ifvg_retest_confirmed": False,
        "bias_valid": False,
        "session_valid": False,
        "spread_valid": False,
        "rr_valid": False,
    }
    return enrich_po3_diagnostics(signal) if ACTIVE_STRATEGY == "PO3_IFVG" else signal


def _symbol_is_available(symbol: str) -> bool:
    """Make sure the symbol is available in MT5 Market Watch before scanning."""
    if mt5.symbol_info(symbol) is not None:
        return True

    # Some brokers hide symbols until they are selected in Market Watch.
    if mt5.symbol_select(symbol, True) and mt5.symbol_info(symbol) is not None:
        return True

    print(f"Warning: {symbol} is not available in MT5 Market Watch. Skipping.")
    return False


def _add_smc_results_to_candles(candles, smc_results):
    """Attach SMC outputs to each candle so the signal engine can read them."""
    data = candles.copy()
    column_names = {
        "BOS": "bos",
        "CHOCH": "choch",
        "Liquidity Sweep": "liquidity_sweep",
        "Order Block": "order_block",
        "FVG": "fvg",
    }

    for smc_name, smc_value in smc_results.items():
        column_name = column_names.get(smc_name, smc_name.lower().replace(" ", "_"))
        data[column_name] = smc_value

    return data


def _fetch_timeframe_candles(symbol: str, timeframe: str, candle_count: int):
    """Fetch candles for one friendly timeframe label such as M1, M5, or M15."""
    return fetch_ohlc_data(
        symbol=symbol,
        timeframe=_to_mt5_timeframe(timeframe),
        candle_count=candle_count,
    )


def _scan_po3_ifvg_symbol(symbol: str) -> dict[str, Any]:
    """Scan one symbol using M15/M5/M1 PO3+iFVG workflow.

    M15 or H1 bias keeps the bot aligned with the larger move, M5 detects the
    PO3 structure, and M1 checks the final iFVG retest/entry refinement.
    """
    bias_timeframe = str(PO3_BIAS_TIMEFRAME).upper().strip()
    structure_timeframe = str(PO3_STRUCTURE_TIMEFRAME).upper().strip()
    entry_timeframe = str(PO3_ENTRY_TIMEFRAME).upper().strip()

    structure_candles = _fetch_timeframe_candles(symbol, structure_timeframe, PO3_STRUCTURE_CANDLE_COUNT)
    if structure_candles.empty:
        return _signal_error(symbol, structure_timeframe, "No M5 structure candles returned.")

    bias_candles = _fetch_timeframe_candles(symbol, bias_timeframe, PO3_BIAS_CANDLE_COUNT)
    if bias_candles.empty:
        print(f"Warning: No {bias_timeframe} bias candles for {symbol}. Falling back to {structure_timeframe}.")
        bias_candles = structure_candles

    entry_candles = _fetch_timeframe_candles(symbol, entry_timeframe, PO3_ENTRY_CANDLE_COUNT)
    if entry_candles.empty:
        print(f"Warning: No {entry_timeframe} entry candles for {symbol}. Falling back to {structure_timeframe}.")
        entry_candles = structure_candles

    bias = calculate_directional_bias(bias_candles)
    signal = generate_po3_ifvg_signal(
        candles=structure_candles,
        symbol=symbol,
        timeframe=structure_timeframe,
        directional_bias=bias,
        entry_candles=entry_candles,
    )
    signal["score"] = signal_score(signal)
    signal["risk_level"] = "LOW" if signal["direction"] in {"BUY", "SELL"} else "HIGH"
    signal["reasons"] = [signal["reason_for_entry"] or signal["rejection_reason"]]
    signal["bias_timeframe"] = bias_timeframe
    signal["structure_timeframe"] = structure_timeframe
    signal["entry_timeframe"] = entry_timeframe
    signal["directional_bias"] = bias or "NONE"
    signal["observation_mode"] = PO3_OBSERVATION_MODE

    latest = entry_candles.iloc[-1]
    structure_latest = structure_candles.iloc[-1]
    signal["latest_price"] = float(latest["close"])
    signal["atr_value"] = float(structure_latest["atr"]) if "atr" in structure_candles.columns else 0
    return enrich_po3_diagnostics(signal)


def scan_markets(symbols, timeframe, candle_count):
    """Scan many symbols and return signal dictionaries sorted by score.

    One failed symbol is handled safely, so the rest of the scan can continue.
    """
    timeframe_label = str(timeframe).upper().strip()
    mt5_timeframe = _to_mt5_timeframe(timeframe)
    signals = []

    for symbol in symbols:
        try:
            if not _symbol_is_available(symbol):
                signals.append(_signal_error(symbol, timeframe_label, "Symbol is unavailable in MT5 Market Watch."))
                continue

            if ACTIVE_STRATEGY == "PO3_IFVG":
                signal = _scan_po3_ifvg_symbol(symbol)
            else:
                candles = fetch_ohlc_data(
                    symbol=symbol,
                    timeframe=mt5_timeframe,
                    candle_count=candle_count,
                )
                if candles.empty:
                    print(f"Warning: No candle data returned for {symbol}. Skipping.")
                    continue

                candles = add_technical_indicators(candles)
                candles = add_candlestick_patterns(candles)
                smc_results = run_smc_checks(candles)
                candles = _add_smc_results_to_candles(candles, smc_results)
                signal = generate_signal(candles, symbol, timeframe_label)
                latest = candles.iloc[-1]
                signal["latest_price"] = float(latest["close"])
                signal["atr_value"] = float(latest["atr"]) if "atr" in candles.columns else 0
            signals.append(signal)
        except Exception as error:
            print(f"Warning: Could not scan {symbol}: {error}")
            signals.append(_signal_error(symbol, timeframe_label, str(error)))

    if ACTIVE_STRATEGY == "PO3_IFVG":
        log_po3_scan_diagnostics(signals)

    return sorted(signals, key=signal_score, reverse=True)
