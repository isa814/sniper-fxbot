"""Backtesting engine for Forex Bot V1.

The backtest engine replays historical candles and simulates trades from the
signal engine. It never places real MetaTrader 5 orders.
"""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

from config.settings import (
    ACTIVE_STRATEGY,
    BACKTEST_DEBUG,
    BACKTEST_MIN_TRADE_SCORE,
    BACKTEST_RISK_PERCENT,
    BACKTEST_RISK_REWARD_RATIO,
    BACKTEST_START_BALANCE,
    PO3_ACCUMULATION_MAX_CANDLES,
    PO3_BACKTEST_SCAN_STEP,
    PO3_COOLDOWN_CANDLES,
    PO3_MAX_TRADES_PER_SYMBOL_PER_SESSION,
)
from execution.market_data import fetch_ohlc_data
from risk.risk_manager import calculate_risk_amount
from scanner.market_scanner import _to_mt5_timeframe
from strategies.candlestick_patterns import add_candlestick_patterns
from strategies.po3_ifvg_strategy import calculate_directional_bias, generate_po3_ifvg_signal
from strategies.signal_engine import generate_signal
from strategies.smc_engine import run_smc_checks
from strategies.technical_analysis import add_technical_indicators


RESULTS_FILE = Path(__file__).with_name("backtest_results.csv")
TRADES_FILE = Path(__file__).with_name("backtest_trades.csv")
REJECTED_SIGNALS_FILE = Path(__file__).with_name("rejected_signals.csv")
ACCEPTED_SIGNALS_FILE = Path(__file__).with_name("accepted_signals.csv")
PO3_RESULTS_FILE = Path(__file__).with_name("po3_ifvg_backtest_results.csv")
PO3_TRADES_FILE = Path(__file__).with_name("po3_ifvg_backtest_trades.csv")
PO3_REJECTED_SETUPS_FILE = Path(__file__).with_name("po3_ifvg_rejected_setups.csv")
PO3_REJECTION_SUMMARY_FILE = Path(__file__).with_name("po3_ifvg_rejection_summary.csv")

RESULT_COLUMNS = [
    "symbol",
    "timeframe",
    "total_trades",
    "wins",
    "losses",
    "win_rate",
    "starting_balance",
    "ending_balance",
    "net_profit_loss",
    "maximum_drawdown",
    "profit_factor",
]

TRADE_COLUMNS = [
    "strategy",
    "symbol",
    "timeframe",
    "direction",
    "entry",
    "stop_loss",
    "take_profit",
    "score",
    "risk_level",
    "opened_at",
    "closed_at",
    "result",
    "profit_loss",
    "balance_after",
]

PO3_REJECTED_COLUMNS = [
    "symbol",
    "timeframe",
    "time",
    "direction",
    "accumulation_detected",
    "sweep_detected",
    "displacement_confirmed",
    "fvg_detected",
    "ifvg_flip_confirmed",
    "ifvg_retest_confirmed",
    "session_valid",
    "bias_valid",
    "spread_valid",
    "rr_valid",
    "rejection_reason",
]

PO3_REJECTION_SUMMARY_COLUMNS = [
    "filter",
    "rejected_false_count",
    "passed_true_count",
    "total_rejected_setups",
]

SIGNAL_COLUMNS = [
    "symbol",
    "timeframe",
    "time",
    "close",
    "score",
    "direction",
    "risk_level",
    "rejection_reason",
]


def _ensure_csv(path: Path, columns: list[str]) -> None:
    """Create a CSV file with headers when it does not exist yet."""
    if path.exists():
        return

    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=columns)
        writer.writeheader()


def _append_csv(path: Path, columns: list[str], rows: list[dict[str, Any]]) -> None:
    """Append rows to a CSV file using a fixed column order."""
    _ensure_csv(path, columns)
    if not rows:
        return

    with path.open("a", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=columns)
        writer.writerows(rows)


def _reset_csv(path: Path, columns: list[str]) -> None:
    """Start a debug CSV fresh for the current backtest run."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=columns)
        writer.writeheader()


def prepare_backtest_output_files() -> None:
    """Create fresh CSV files for the current backtest run."""
    if ACTIVE_STRATEGY == "PO3_IFVG":
        _reset_csv(PO3_RESULTS_FILE, RESULT_COLUMNS)
        _reset_csv(PO3_TRADES_FILE, TRADE_COLUMNS)
        _reset_csv(PO3_REJECTED_SETUPS_FILE, PO3_REJECTED_COLUMNS)
        _reset_csv(PO3_REJECTION_SUMMARY_FILE, PO3_REJECTION_SUMMARY_COLUMNS)
    else:
        _reset_csv(RESULTS_FILE, RESULT_COLUMNS)
        _reset_csv(TRADES_FILE, TRADE_COLUMNS)
        _reset_csv(REJECTED_SIGNALS_FILE, SIGNAL_COLUMNS)
        _reset_csv(ACCEPTED_SIGNALS_FILE, SIGNAL_COLUMNS)


def _add_smc_results_to_candles(candles):
    """Add SMC placeholder/future outputs as columns for the signal engine."""
    data = candles.copy()
    smc_results = run_smc_checks(data)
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


def _round_money(value: float) -> float:
    """Round money values for readable reports."""
    return round(float(value), 2)


def _round_price(value: float) -> float:
    """Round market prices for CSV output."""
    return round(float(value), 5)


def _create_open_trade(symbol: str, timeframe: str, candle, signal, balance: float):
    """Create one simulated open trade from a valid signal."""
    direction = signal.get("direction")
    atr_distance = abs(float(candle["atr"]))
    entry = float(candle["close"])

    if direction not in {"BUY", "SELL"} or atr_distance <= 0:
        return None

    if direction == "BUY":
        stop_loss = entry - atr_distance
        take_profit = entry + (atr_distance * BACKTEST_RISK_REWARD_RATIO)
    else:
        stop_loss = entry + atr_distance
        take_profit = entry - (atr_distance * BACKTEST_RISK_REWARD_RATIO)

    return {
        "strategy": "BASIC_SIGNAL",
        "symbol": symbol,
        "timeframe": timeframe,
        "direction": direction,
        "entry": entry,
        "stop_loss": stop_loss,
        "take_profit": take_profit,
        "score": signal["score"],
        "risk_level": signal["risk_level"],
        "opened_at": candle["time"],
        "risk_amount": calculate_risk_amount(balance, BACKTEST_RISK_PERCENT),
    }


def _close_trade(open_trade, candle, result: str, profit_loss: float, balance: float):
    """Convert an open simulated trade into a closed trade row."""
    return {
        "strategy": open_trade.get("strategy", "BASIC_SIGNAL"),
        "symbol": open_trade["symbol"],
        "timeframe": open_trade["timeframe"],
        "direction": open_trade["direction"],
        "entry": _round_price(open_trade["entry"]),
        "stop_loss": _round_price(open_trade["stop_loss"]),
        "take_profit": _round_price(open_trade["take_profit"]),
        "score": open_trade["score"],
        "risk_level": open_trade["risk_level"],
        "opened_at": open_trade["opened_at"],
        "closed_at": candle["time"],
        "result": result,
        "profit_loss": _round_money(profit_loss),
        "balance_after": _round_money(balance),
    }


def _update_drawdown(balance: float, peak_balance: float, max_drawdown: float) -> tuple[float, float]:
    """Track the largest percentage drop from the highest balance."""
    peak_balance = max(peak_balance, balance)
    if peak_balance <= 0:
        return peak_balance, max_drawdown

    drawdown = ((peak_balance - balance) / peak_balance) * 100
    return peak_balance, max(max_drawdown, drawdown)


def _build_result(symbol: str, timeframe: str, trades: list[dict[str, Any]], max_drawdown: float):
    """Create the final backtest summary dictionary."""
    total_trades = len(trades)
    wins = sum(1 for trade in trades if trade["result"] == "WIN")
    losses = sum(1 for trade in trades if trade["result"] == "LOSS")
    gross_profit = sum(float(trade["profit_loss"]) for trade in trades if float(trade["profit_loss"]) > 0)
    gross_loss = abs(sum(float(trade["profit_loss"]) for trade in trades if float(trade["profit_loss"]) < 0))
    ending_balance = (
        float(trades[-1]["balance_after"])
        if trades
        else BACKTEST_START_BALANCE
    )
    net_profit_loss = ending_balance - BACKTEST_START_BALANCE
    win_rate = (wins / total_trades) * 100 if total_trades else 0
    profit_factor = gross_profit / gross_loss if gross_loss else 0

    return {
        "symbol": symbol,
        "timeframe": timeframe,
        "total_trades": total_trades,
        "wins": wins,
        "losses": losses,
        "win_rate": round(win_rate, 2),
        "starting_balance": _round_money(BACKTEST_START_BALANCE),
        "ending_balance": _round_money(ending_balance),
        "net_profit_loss": _round_money(net_profit_loss),
        "maximum_drawdown": round(max_drawdown, 2),
        "profit_factor": round(profit_factor, 2) if profit_factor else 0,
    }


def _new_debug_stats(candles_fetched: int, valid_candles: int) -> dict[str, Any]:
    """Create counters used to explain why trades were or were not taken."""
    return {
        "candles_fetched": candles_fetched,
        "valid_candles": valid_candles,
        "scores": [],
        "highest_score": 0,
        "buy_signals": 0,
        "sell_signals": 0,
        "no_trade_signals": 0,
        "rejected_low_score": 0,
        "rejected_high_risk": 0,
        "accepted_signals": 0,
    }


def _signal_row(symbol: str, timeframe: str, candle, signal, rejection_reason: str) -> dict[str, Any]:
    """Create one accepted/rejected signal row for the debug CSV files."""
    return {
        "symbol": symbol,
        "timeframe": timeframe,
        "time": candle["time"],
        "close": _round_price(candle["close"]),
        "score": signal["score"],
        "direction": signal["direction"],
        "risk_level": signal["risk_level"],
        "rejection_reason": rejection_reason,
    }


def _print_debug_summary(symbol: str, timeframe: str, stats: dict[str, Any], trades_taken: int) -> None:
    """Print a compact debug summary for one symbol."""
    if not BACKTEST_DEBUG:
        return

    scores = stats["scores"]
    average_score = round(sum(scores) / len(scores), 2) if scores else 0

    print(f"\nDebug Summary - {symbol} {timeframe}")
    print(f"Candles fetched: {stats['candles_fetched']}")
    print(f"Valid candles: {stats['valid_candles']}")
    print(f"Highest score: {stats['highest_score']}")
    print(f"Average score: {average_score}")
    print(f"BUY signals: {stats['buy_signals']}")
    print(f"SELL signals: {stats['sell_signals']}")
    print(f"NO_TRADE signals: {stats['no_trade_signals']}")
    print(f"Rejected low score: {stats['rejected_low_score']}")
    print(f"Rejected high risk: {stats['rejected_high_risk']}")
    print(f"Trades taken: {trades_taken}")


def _session_key(candle_time: Any) -> str:
    """Return a simple date/session key for PO3 trade frequency limits."""
    timestamp = candle_time if hasattr(candle_time, "hour") else None
    if timestamp is None:
        try:
            import pandas as pd

            timestamp = pd.to_datetime(candle_time)
        except Exception:
            return "UNKNOWN"

    hour = int(timestamp.hour)
    if 12 <= hour < 16:
        session = "OVERLAP"
    elif 7 <= hour < 16:
        session = "LONDON"
    elif 12 <= hour < 21:
        session = "NEW_YORK"
    else:
        session = "OFF_SESSION"
    return f"{timestamp.date()}_{session}"


def _po3_rejected_row(symbol: str, timeframe: str, candle, signal: dict[str, Any]) -> dict[str, Any]:
    """Create one rejected PO3 setup row with all debug flags."""
    return {
        "symbol": symbol,
        "timeframe": timeframe,
        "time": candle["time"],
        "direction": signal.get("direction", "NO_TRADE"),
        "accumulation_detected": signal.get("accumulation_detected", False),
        "sweep_detected": signal.get("sweep_detected", False),
        "displacement_confirmed": signal.get("displacement_confirmed", False),
        "fvg_detected": signal.get("fvg_detected", False),
        "ifvg_flip_confirmed": signal.get("ifvg_flip_confirmed", False),
        "ifvg_retest_confirmed": signal.get("ifvg_retest_confirmed", False),
        "session_valid": signal.get("session_valid", False),
        "bias_valid": signal.get("bias_valid", False),
        "spread_valid": signal.get("spread_valid", False),
        "rr_valid": signal.get("rr_valid", False),
        "rejection_reason": signal.get("rejection_reason", ""),
    }


def write_po3_rejection_summary(print_summary: bool = True) -> list[dict[str, Any]]:
    """Summarize which PO3 filters rejected setups and save the summary CSV."""
    flags = [
        "accumulation_detected",
        "sweep_detected",
        "displacement_confirmed",
        "fvg_detected",
        "ifvg_flip_confirmed",
        "ifvg_retest_confirmed",
        "session_valid",
        "bias_valid",
        "spread_valid",
        "rr_valid",
    ]

    _ensure_csv(PO3_REJECTED_SETUPS_FILE, PO3_REJECTED_COLUMNS)
    with PO3_REJECTED_SETUPS_FILE.open("r", newline="", encoding="utf-8") as file:
        rejected_rows = list(csv.DictReader(file))

    summary_rows = []
    for flag in flags:
        false_count = sum(1 for row in rejected_rows if str(row.get(flag, "")).lower() != "true")
        true_count = len(rejected_rows) - false_count
        summary_rows.append(
            {
                "filter": flag,
                "rejected_false_count": false_count,
                "passed_true_count": true_count,
                "total_rejected_setups": len(rejected_rows),
            }
        )

    _reset_csv(PO3_REJECTION_SUMMARY_FILE, PO3_REJECTION_SUMMARY_COLUMNS)
    _append_csv(PO3_REJECTION_SUMMARY_FILE, PO3_REJECTION_SUMMARY_COLUMNS, summary_rows)

    if print_summary:
        print("\nPO3+iFVG Rejection Summary:")
        for row in summary_rows:
            print(
                f"{row['filter']}: rejected_false={row['rejected_false_count']} | "
                f"passed_true={row['passed_true_count']} | total={row['total_rejected_setups']}"
            )

    return summary_rows


def _create_po3_open_trade(symbol: str, timeframe: str, candle, signal: dict[str, Any], balance: float):
    """Create one simulated PO3 trade from an accepted PO3 signal."""
    return {
        "strategy": "PO3_IFVG",
        "symbol": symbol,
        "timeframe": timeframe,
        "direction": signal["direction"],
        "entry": float(signal["entry"]),
        "stop_loss": float(signal["stop_loss"]),
        "take_profit": float(signal["take_profit"]),
        "score": int(signal["confidence_score"]),
        "risk_level": "LOW",
        "opened_at": candle["time"],
        "risk_amount": calculate_risk_amount(balance, BACKTEST_RISK_PERCENT),
        "accumulation_key": (
            signal.get("accumulation_low"),
            signal.get("accumulation_high"),
            signal.get("manipulation_sweep_price"),
        ),
    }


def _run_po3_ifvg_backtest(symbol, timeframe, candle_count):
    """Run PO3+iFVG only. No fallback to the basic signal engine."""
    timeframe_label = str(timeframe).upper().strip()
    mt5_timeframe = _to_mt5_timeframe(timeframe)
    print(f"Testing strategy: PO3_IFVG on {symbol} {timeframe_label}")

    try:
        candles = fetch_ohlc_data(symbol=symbol, timeframe=mt5_timeframe, candle_count=candle_count)
        if candles.empty:
            raise ValueError(f"No historical candles returned for {symbol}.")
        candles = candles.copy()
        high_low = candles["high"] - candles["low"]
        high_close = (candles["high"] - candles["close"].shift(1)).abs()
        low_close = (candles["low"] - candles["close"].shift(1)).abs()
        candles["atr"] = (
            high_low.to_frame("high_low")
            .join(high_close.to_frame("high_close"))
            .join(low_close.to_frame("low_close"))
            .max(axis=1)
            .rolling(window=14, min_periods=1)
            .mean()
        )

        balance = BACKTEST_START_BALANCE
        peak_balance = BACKTEST_START_BALANCE
        max_drawdown = 0.0
        open_trade = None
        closed_trades = []
        rejected_setups = []
        cooldown_until = -1
        traded_accumulations = set()
        session_trade_counts: dict[str, int] = {}

        for index in range(
            PO3_ACCUMULATION_MAX_CANDLES + PO3_COOLDOWN_CANDLES,
            len(candles),
            PO3_BACKTEST_SCAN_STEP,
        ):
            candle = candles.iloc[index]

            if open_trade:
                high = float(candle["high"])
                low = float(candle["low"])
                result = None
                profit_loss = 0.0
                if open_trade["direction"] == "BUY" and low <= open_trade["stop_loss"]:
                    result = "LOSS"
                    profit_loss = -open_trade["risk_amount"]
                elif open_trade["direction"] == "BUY" and high >= open_trade["take_profit"]:
                    result = "WIN"
                    profit_loss = open_trade["risk_amount"] * BACKTEST_RISK_REWARD_RATIO
                elif open_trade["direction"] == "SELL" and high >= open_trade["stop_loss"]:
                    result = "LOSS"
                    profit_loss = -open_trade["risk_amount"]
                elif open_trade["direction"] == "SELL" and low <= open_trade["take_profit"]:
                    result = "WIN"
                    profit_loss = open_trade["risk_amount"] * BACKTEST_RISK_REWARD_RATIO

                if result:
                    balance += profit_loss
                    peak_balance, max_drawdown = _update_drawdown(balance, peak_balance, max_drawdown)
                    closed_trades.append(_close_trade(open_trade, candle, result, profit_loss, balance))
                    open_trade = None
                    cooldown_until = index + PO3_COOLDOWN_CANDLES
                    continue

            if open_trade or index < cooldown_until:
                continue

            bias_window = candles.iloc[: index + 1]
            structure_start = max(0, index - 140)
            historical_window = candles.iloc[structure_start : index + 1].copy()
            historical_window.reset_index(drop=True, inplace=True)
            bias = calculate_directional_bias(bias_window)
            session_key = _session_key(candle["time"])
            trades_this_session = session_trade_counts.get(session_key, 0)
            signal = generate_po3_ifvg_signal(
                candles=historical_window,
                symbol=symbol,
                timeframe=timeframe_label,
                directional_bias=bias,
                trades_this_session=trades_this_session,
            )

            if signal["direction"] not in {"BUY", "SELL"}:
                rejected_setups.append(_po3_rejected_row(symbol, timeframe_label, candle, signal))
                continue

            accumulation_key = (
                signal.get("accumulation_low"),
                signal.get("accumulation_high"),
                signal.get("manipulation_sweep_price"),
            )
            if accumulation_key in traded_accumulations:
                signal["rejection_reason"] = "This accumulation range already produced a trade."
                rejected_setups.append(_po3_rejected_row(symbol, timeframe_label, candle, signal))
                continue

            if trades_this_session >= PO3_MAX_TRADES_PER_SYMBOL_PER_SESSION:
                signal["rejection_reason"] = "Session trade limit reached."
                rejected_setups.append(_po3_rejected_row(symbol, timeframe_label, candle, signal))
                continue

            open_trade = _create_po3_open_trade(symbol, timeframe_label, candle, signal, balance)
            traded_accumulations.add(accumulation_key)
            session_trade_counts[session_key] = trades_this_session + 1

        result = _build_result(symbol, timeframe_label, closed_trades, max_drawdown)
        _append_csv(PO3_RESULTS_FILE, RESULT_COLUMNS, [result])
        _append_csv(PO3_TRADES_FILE, TRADE_COLUMNS, closed_trades)
        _append_csv(PO3_REJECTED_SETUPS_FILE, PO3_REJECTED_COLUMNS, rejected_setups)
        if BACKTEST_DEBUG:
            print(f"PO3 rejected setups saved: {len(rejected_setups)}")
            print(f"PO3 trades taken: {len(closed_trades)}")
        return result
    except Exception as error:
        print(f"PO3_IFVG backtest error for {symbol}: {error}")
        result = _build_result(symbol, timeframe_label, [], 0.0)
        _append_csv(PO3_RESULTS_FILE, RESULT_COLUMNS, [result])
        return result


def run_backtest(symbol, timeframe, candle_count):
    """Run a safe historical backtest for one symbol and timeframe."""
    if ACTIVE_STRATEGY == "PO3_IFVG":
        return _run_po3_ifvg_backtest(symbol, timeframe, candle_count)

    timeframe_label = str(timeframe).upper().strip()
    mt5_timeframe = _to_mt5_timeframe(timeframe)

    try:
        candles = fetch_ohlc_data(symbol=symbol, timeframe=mt5_timeframe, candle_count=candle_count)
        if candles.empty:
            raise ValueError(f"No historical candles returned for {symbol}.")

        candles_fetched = len(candles)
        candles = add_technical_indicators(candles)
        candles = add_candlestick_patterns(candles)
        candles = _add_smc_results_to_candles(candles)
        valid_candles = len(candles.dropna(subset=["ema_200", "rsi", "atr"]))
        debug_stats = _new_debug_stats(candles_fetched, valid_candles)

        balance = BACKTEST_START_BALANCE
        peak_balance = BACKTEST_START_BALANCE
        max_drawdown = 0.0
        open_trade = None
        closed_trades = []
        accepted_signals = []
        rejected_signals = []

        # Start after at least 250 candles so EMA200 has enough history.
        for index in range(250, len(candles)):
            candle = candles.iloc[index]

            if open_trade:
                high = float(candle["high"])
                low = float(candle["low"])
                result = None
                profit_loss = 0.0

                if open_trade["direction"] == "BUY" and low <= open_trade["stop_loss"]:
                    result = "LOSS"
                    profit_loss = -open_trade["risk_amount"]
                elif open_trade["direction"] == "BUY" and high >= open_trade["take_profit"]:
                    result = "WIN"
                    profit_loss = open_trade["risk_amount"] * BACKTEST_RISK_REWARD_RATIO
                elif open_trade["direction"] == "SELL" and high >= open_trade["stop_loss"]:
                    result = "LOSS"
                    profit_loss = -open_trade["risk_amount"]
                elif open_trade["direction"] == "SELL" and low <= open_trade["take_profit"]:
                    result = "WIN"
                    profit_loss = open_trade["risk_amount"] * BACKTEST_RISK_REWARD_RATIO

                if result:
                    balance += profit_loss
                    peak_balance, max_drawdown = _update_drawdown(balance, peak_balance, max_drawdown)
                    closed_trades.append(_close_trade(open_trade, candle, result, profit_loss, balance))
                    open_trade = None
                    continue

            if open_trade:
                continue

            # The signal engine receives candles only up to the current point.
            historical_window = candles.iloc[: index + 1]
            signal = generate_signal(historical_window, symbol, timeframe_label)
            debug_stats["scores"].append(signal["score"])
            debug_stats["highest_score"] = max(debug_stats["highest_score"], signal["score"])

            if signal["direction"] == "BUY":
                debug_stats["buy_signals"] += 1
            elif signal["direction"] == "SELL":
                debug_stats["sell_signals"] += 1
            else:
                debug_stats["no_trade_signals"] += 1

            if signal["score"] < BACKTEST_MIN_TRADE_SCORE:
                debug_stats["rejected_low_score"] += 1
                rejected_signals.append(
                    _signal_row(symbol, timeframe_label, candle, signal, "Score below BACKTEST_MIN_TRADE_SCORE.")
                )
                continue
            if signal["risk_level"] == "HIGH":
                debug_stats["rejected_high_risk"] += 1
                rejected_signals.append(
                    _signal_row(symbol, timeframe_label, candle, signal, "Risk level is HIGH.")
                )
                continue
            if signal["direction"] not in {"BUY", "SELL"}:
                rejected_signals.append(
                    _signal_row(
                        symbol,
                        timeframe_label,
                        candle,
                        signal,
                        signal.get("rejection_reason") or "Direction is NO_TRADE.",
                    )
                )
                continue

            open_trade = _create_open_trade(symbol, timeframe_label, candle, signal, balance)
            if open_trade:
                debug_stats["accepted_signals"] += 1
                accepted_signals.append(_signal_row(symbol, timeframe_label, candle, signal, ""))

        result = _build_result(symbol, timeframe_label, closed_trades, max_drawdown)
        _print_debug_summary(symbol, timeframe_label, debug_stats, len(closed_trades))
        _append_csv(RESULTS_FILE, RESULT_COLUMNS, [result])
        _append_csv(TRADES_FILE, TRADE_COLUMNS, closed_trades)
        _append_csv(REJECTED_SIGNALS_FILE, SIGNAL_COLUMNS, rejected_signals)
        _append_csv(ACCEPTED_SIGNALS_FILE, SIGNAL_COLUMNS, accepted_signals)
        return result
    except Exception as error:
        print(f"Backtest error for {symbol}: {error}")
        result = _build_result(symbol, timeframe_label, [], 0.0)
        _append_csv(RESULTS_FILE, RESULT_COLUMNS, [result])
        return result
