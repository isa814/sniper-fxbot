"""Continuous runner loops for Forex Bot.

The runner keeps MT5 connected, scans repeatedly, logs heartbeats, and shuts
down cleanly on Ctrl+C. Real trading is routed only through REAL_AUTO gates.
"""

from __future__ import annotations

import time
from datetime import datetime, timedelta
from typing import Any

import MetaTrader5 as mt5

from config.settings import (
    ACTIVE_STRATEGY,
    BOT_MODE,
    CANDLE_COUNT,
    DAILY_LOSS_LIMIT_PERCENT,
    DEFAULT_TIMEFRAME,
    DEMO_AUTO_TRADING_ENABLED,
    HEARTBEAT_LOG_ENABLED,
    LIVE_TRADING_ENABLED,
    MAX_RUNTIME_MINUTES,
    RUN_ONLY_ON_NEW_CANDLE,
    SCAN_INTERVAL_SECONDS,
    SYMBOLS,
)
from execution.mt5_connector import connect_to_mt5, disconnect_from_mt5, print_account_info
from execution.safety_layer import get_safety_status, print_safety_status
from execution.trade_executor import place_demo_trade, place_live_trade
from logs.bot_logger import log_heartbeat, log_safety_block, log_signal, log_trade_execution
from logs.po3_diagnostics import signal_score
from notifications.telegram_notifier import notify_bot_error
from paper_trading.paper_trade_manager import load_open_paper_trades
from scanner.market_scanner import _to_mt5_timeframe


_LAST_CANDLE_TIMES: dict[tuple[str, str], Any] = {}


def wait_for_next_scan() -> None:
    """Pause until the next scan interval."""
    time.sleep(SCAN_INTERVAL_SECONDS)


def is_new_candle(symbol, timeframe) -> bool:
    """Return True when MT5 has a new latest candle for symbol/timeframe."""
    mt5_timeframe = _to_mt5_timeframe(timeframe)
    rates = mt5.copy_rates_from_pos(symbol, mt5_timeframe, 0, 1)
    if rates is None or len(rates) == 0:
        return False

    latest_time = int(rates[0]["time"])
    key = (symbol, str(timeframe).upper())
    previous_time = _LAST_CANDLE_TIMES.get(key)
    _LAST_CANDLE_TIMES[key] = latest_time
    return previous_time is None or latest_time > previous_time


def print_heartbeat(summary: dict[str, Any]) -> None:
    """Print and log one heartbeat row after each scan."""
    timestamp = datetime.now().isoformat(timespec="seconds")
    print("\nHeartbeat:")
    print(f"Time: {timestamp}")
    print(f"Symbols scanned: {summary.get('symbols_scanned', 0)}")
    print(f"Signals found: {summary.get('signals_found', 0)}")
    print(f"Trades placed: {summary.get('trades_placed', 0)}")
    print(f"Trades blocked: {summary.get('trades_blocked', 0)}")
    print(f"Reason: {summary.get('blocked_reason', '')}")

    if HEARTBEAT_LOG_ENABLED:
        log_heartbeat(
            {
                "timestamp": timestamp,
                "bot_mode": BOT_MODE,
                "symbols_scanned": summary.get("symbols_scanned", 0),
                "signals_found": summary.get("signals_found", 0),
                "trades_placed": summary.get("trades_placed", 0),
                "trades_blocked": summary.get("trades_blocked", 0),
                "reason": summary.get("blocked_reason", ""),
            }
        )


def _print_runner_banner(safety_status: dict[str, Any]) -> None:
    print("\nForex Bot V1 Running")
    print(f"Mode: {BOT_MODE}")
    print(f"Strategy: {ACTIVE_STRATEGY}")
    print(f"Live Trading: {LIVE_TRADING_ENABLED}")
    print(f"Demo Account: {safety_status.get('is_demo_account')}")
    print(f"Scanning every {SCAN_INTERVAL_SECONDS} seconds...")


def _mt5_connected() -> bool:
    return mt5.account_info() is not None


def _reconnect_if_needed() -> bool:
    """Reconnect safely if MT5 drops. Return False if reconnect fails."""
    if _mt5_connected():
        return True
    print("MT5 connection lost. Attempting safe reconnect...")
    return connect_to_mt5()


def _should_scan_now() -> bool:
    """Honor RUN_ONLY_ON_NEW_CANDLE without scanning every symbol twice."""
    if not RUN_ONLY_ON_NEW_CANDLE:
        return True
    return any(is_new_candle(symbol, DEFAULT_TIMEFRAME) for symbol in SYMBOLS)


def _log_signals(bot_mode: str, signals: list[dict[str, Any]]) -> None:
    for signal in signals:
        reason = signal.get("reason_for_entry") or signal.get("rejection_reason") or ""
        if not reason and signal.get("reasons"):
            reason = " | ".join(str(item) for item in signal["reasons"])
        log_signal(
            {
                "bot_mode": bot_mode,
                "strategy": signal.get("strategy", ACTIVE_STRATEGY),
                "symbol": signal.get("symbol"),
                "timeframe": signal.get("timeframe"),
                "direction": signal.get("direction"),
                "score": signal_score(signal),
                "risk_level": signal.get("risk_level", ""),
                "reason": reason,
            }
        )


def _scan_once(bot_mode: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Run one market scan using the existing scanner."""
    from scanner.market_scanner import scan_markets

    signals = scan_markets(SYMBOLS, DEFAULT_TIMEFRAME, CANDLE_COUNT)
    _log_signals(bot_mode, signals)
    valid_signals = [signal for signal in signals if signal.get("direction") in {"BUY", "SELL"}]
    return signals, {
        "symbols_scanned": len(SYMBOLS),
        "signals_found": len(valid_signals),
        "trades_placed": 0,
        "trades_blocked": 0,
        "blocked_reason": f"{bot_mode} scan complete.",
    }


def _daily_loss_limit_hit() -> bool:
    """Placeholder daily-loss protection for V1.

    Paper-trade accounting is intentionally simple in V1. This function blocks
    nothing until richer account/day PnL tracking is added, but the guard exists
    so future execution must pass through it.
    """
    return DAILY_LOSS_LIMIT_PERCENT <= 0


def _run_loop(mode: str) -> None:
    """Shared loop driver for scanner, paper, and demo-auto modes."""
    connected = connect_to_mt5()
    if not connected:
        print("Could not connect to MT5. Runner stopped.")
        return

    start_time = datetime.now()
    account_info = None
    try:
        account_info = print_account_info()
        safety_status = print_safety_status(account_info)
        _print_runner_banner(safety_status)

        while True:
            if MAX_RUNTIME_MINUTES > 0 and datetime.now() - start_time >= timedelta(minutes=MAX_RUNTIME_MINUTES):
                print("Maximum runtime reached. Runner stopping safely.")
                break

            if not _reconnect_if_needed():
                print("Reconnect failed. Runner stopping safely.")
                break

            if not _should_scan_now():
                print("No new candle yet. Waiting for next scan.")
                wait_for_next_scan()
                continue

            if _daily_loss_limit_hit():
                summary = {
                    "symbols_scanned": 0,
                    "signals_found": 0,
                    "trades_placed": 0,
                    "trades_blocked": 0,
                    "blocked_reason": "Daily loss limit reached.",
                }
                print_heartbeat(summary)
                break

            signals, summary = _scan_once(mode)

            if mode == "PAPER":
                from main import build_current_market_data, create_new_paper_trades
                from paper_trading.paper_trade_manager import update_paper_trades

                update_paper_trades(build_current_market_data(signals))
                new_trades = create_new_paper_trades(signals)
                open_trades = load_open_paper_trades()
                summary["trades_placed"] = len(new_trades)
                summary["blocked_reason"] = f"Paper trades simulated. Open paper trades: {len(open_trades)}."

            if mode == "DEMO_AUTO":
                accepted = [signal for signal in signals if signal.get("direction") in {"BUY", "SELL"}]
                if not accepted:
                    summary["trades_placed"] = 0
                    summary["trades_blocked"] = 0
                    summary["blocked_reason"] = "No valid signal found"
                if not safety_status.get("demo_trading_allowed"):
                    reason = safety_status.get("reason", "Demo auto blocked by safety layer.")
                    summary["trades_blocked"] = len(accepted)
                    summary["blocked_reason"] = reason
                    log_safety_block(
                        {
                            "symbol": "ALL",
                            "reason": reason,
                            "signal_direction": "N/A",
                            "score": "",
                            "account_mode": "DEMO" if safety_status.get("is_demo_account") else "REAL_OR_UNKNOWN",
                            "live_trading_enabled": LIVE_TRADING_ENABLED,
                        }
                    )
                elif accepted:
                    messages = []
                    trades_placed = 0
                    trades_blocked = 0
                    for signal in accepted:
                        result = place_demo_trade(signal, account_info=account_info)
                        messages.append(str(result.get("reason", "")))
                        if result.get("success"):
                            trades_placed += 1
                        else:
                            trades_blocked += 1
                    summary["trades_placed"] = trades_placed
                    summary["trades_blocked"] = trades_blocked
                    summary["blocked_reason"] = " | ".join(message for message in messages if message)

            if mode == "REAL_AUTO":
                accepted = [signal for signal in signals if signal.get("direction") in {"BUY", "SELL"}]
                if not accepted:
                    summary["trades_placed"] = 0
                    summary["trades_blocked"] = 0
                    summary["blocked_reason"] = "No valid signal found"
                if not safety_status.get("live_trading_allowed"):
                    reason = safety_status.get("reason", "Real auto blocked by safety layer.")
                    summary["trades_blocked"] = len(accepted)
                    summary["blocked_reason"] = reason
                    log_safety_block(
                        {
                            "symbol": "ALL",
                            "reason": reason,
                            "signal_direction": "N/A",
                            "score": "",
                            "account_mode": "DEMO" if safety_status.get("is_demo_account") else "REAL_OR_UNKNOWN",
                            "live_trading_enabled": LIVE_TRADING_ENABLED,
                        }
                    )
                elif accepted:
                    messages = []
                    trades_placed = 0
                    trades_blocked = 0
                    for signal in accepted:
                        result = place_live_trade(signal, account_info=account_info)
                        messages.append(str(result.get("reason", "")))
                        if result.get("success"):
                            trades_placed += 1
                        else:
                            trades_blocked += 1
                    summary["trades_placed"] = trades_placed
                    summary["trades_blocked"] = trades_blocked
                    summary["blocked_reason"] = " | ".join(message for message in messages if message)

            print_heartbeat(summary)
            wait_for_next_scan()
    except KeyboardInterrupt:
        print("\nCtrl+C received. Shutting down Forex Bot V1 safely.")
    except Exception as error:
        print(f"Unexpected runner error: {error}")
        notify_bot_error(error)
    finally:
        disconnect_from_mt5()


def run_scanner_loop() -> None:
    """Continuously scan markets and never place trades."""
    _run_loop("SCANNER")


def run_paper_loop() -> None:
    """Continuously scan markets and manage paper trades only."""
    _run_loop("PAPER")


def run_demo_auto_loop() -> None:
    """Continuously scan markets with demo-auto safety checks."""
    _run_loop("DEMO_AUTO")


def run_real_auto_loop() -> None:
    """Continuously scan markets with real-auto safety checks."""
    _run_loop("REAL_AUTO")
