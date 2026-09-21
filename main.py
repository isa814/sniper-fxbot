"""Main entry point for Forex Bot.

The bot is safe by default. Real-money trading is available only through the
explicitly armed REAL_AUTO path.
"""

from __future__ import annotations

from typing import Any

from backtests.backtest_engine import prepare_backtest_output_files, run_backtest, write_po3_rejection_summary
from config.settings import (
    ACTIVE_STRATEGY,
    BACKTEST_CANDLE_COUNT,
    BACKTEST_SYMBOLS,
    BACKTEST_TIMEFRAME,
    BOT_MODE,
    CANDLE_COUNT,
    DEFAULT_TIMEFRAME,
    DEMO_AUTO_TRADING_ENABLED,
    DEMO_SAFE_MODE,
    LIVE_TRADING_ENABLED,
    MAX_OPEN_PAPER_TRADES,
    PAPER_TRADING_ENABLED,
    RUN_CONTINUOUSLY,
    SYMBOLS,
)
from execution.mt5_connector import connect_to_mt5, disconnect_from_mt5, print_account_info
from execution.safety_layer import get_safety_status, print_safety_status
from execution.trade_executor import place_demo_trade, place_live_trade
from logs.bot_logger import (
    ensure_log_files,
    log_bot_run,
    log_safety_block,
    log_signal,
    log_trade_execution,
)
from logs.po3_diagnostics import signal_score
from notifications.telegram_notifier import notify_bot_error
from paper_trading.paper_trade_manager import (
    create_paper_trade,
    load_open_paper_trades,
    save_paper_trade,
    update_paper_trades,
)
from scanner.market_scanner import scan_markets


VALID_BOT_MODES = {"BACKTEST", "SCANNER", "PAPER", "DEMO_AUTO", "REAL_AUTO"}


def _account_login(account_info: Any) -> str:
    return str(getattr(account_info, "login", "UNKNOWN"))


def _account_type(safety_status: dict[str, Any]) -> str:
    return "DEMO" if safety_status.get("is_demo_account") else "REAL_OR_UNKNOWN"


def _open_trade_key(trade) -> tuple[str, str, str]:
    """Build a key used to prevent duplicate simulated trades."""
    return (trade["symbol"], trade["timeframe"], trade["direction"])


def _signal_reason(signal: dict[str, Any]) -> str:
    reasons = signal.get("reasons", [])
    if isinstance(reasons, list) and reasons:
        return " | ".join(str(reason) for reason in reasons)
    return str(signal.get("reason_for_entry") or signal.get("rejection_reason") or "")


def log_signals(bot_mode: str, signals: list[dict[str, Any]]) -> None:
    """Save scanner signals to logs/signal_log.csv."""
    for signal in signals:
        log_signal(
            {
                "bot_mode": bot_mode,
                "strategy": signal.get("strategy", ACTIVE_STRATEGY),
                "symbol": signal.get("symbol"),
                "timeframe": signal.get("timeframe"),
                "direction": signal.get("direction"),
                "score": signal_score(signal),
                "risk_level": signal.get("risk_level", ""),
                "reason": _signal_reason(signal),
            }
        )


def print_market_scan_results(signals) -> None:
    """Print a beginner-friendly ranking table for scanner results."""
    print("\nMarket Scan Results:\n")
    if not signals:
        print("No symbols were scanned successfully.")
        return
    for rank, signal in enumerate(signals, start=1):
        print(
            f"{rank}. {signal['symbol']} | {signal['timeframe']} | "
            f"{signal['direction']} | Score: {signal_score(signal)} | "
            f"Risk: {signal.get('risk_level', 'N/A')}"
        )


def scan_configured_markets(bot_mode: str) -> list[dict[str, Any]]:
    """Run the configured market scanner and log its signals."""
    signals = scan_markets(
        symbols=SYMBOLS,
        timeframe=DEFAULT_TIMEFRAME,
        candle_count=CANDLE_COUNT,
    )
    print_market_scan_results(signals)
    log_signals(bot_mode, signals)
    return signals


def build_current_market_data(signals) -> dict:
    """Create the price map used to update open paper trades."""
    market_data = {}
    for signal in signals:
        if "latest_price" in signal:
            market_data[signal["symbol"]] = {"price": signal["latest_price"]}
    return market_data


def create_new_paper_trades(signals):
    """Create paper trades from strong signals while respecting safety limits."""
    if not PAPER_TRADING_ENABLED:
        return []

    open_trades = load_open_paper_trades()
    open_keys = {_open_trade_key(trade) for trade in open_trades}
    new_trades = []

    for signal in signals:
        if len(open_trades) + len(new_trades) >= MAX_OPEN_PAPER_TRADES:
            break

        trade_key = (signal["symbol"], signal["timeframe"], signal["direction"])
        if trade_key in open_keys:
            continue

        trade = create_paper_trade(
            signal=signal,
            latest_price=signal.get("latest_price"),
            atr_value=signal.get("atr_value"),
        )
        if trade is None:
            continue

        save_paper_trade(trade)
        open_keys.add(trade_key)
        new_trades.append(trade)
        log_trade_execution(
            {
                "bot_mode": "PAPER",
                "strategy": signal.get("strategy", ACTIVE_STRATEGY),
                "symbol": trade["symbol"],
                "timeframe": trade["timeframe"],
                "direction": trade["direction"],
                "entry": trade["entry"],
                "stop_loss": trade["stop_loss"],
                "take_profit": trade["take_profit"],
                "status": "PAPER_OPENED",
                "reason": "Simulated paper trade only.",
            }
        )

    return new_trades


def run_backtest_mode() -> dict[str, Any]:
    """Run PO3+iFVG backtest only."""
    print("Running BACKTEST MODE.")
    print("This is historical simulation only. No live trades will be placed.")
    prepare_backtest_output_files()
    results = []

    for symbol in BACKTEST_SYMBOLS:
        result = run_backtest(symbol=symbol, timeframe=BACKTEST_TIMEFRAME, candle_count=BACKTEST_CANDLE_COUNT)
        results.append(result)
        print(
            f"{symbol} | Trades: {result['total_trades']} | Wins: {result['wins']} | "
            f"Losses: {result['losses']} | Win Rate: {result['win_rate']:.2f}% | "
            f"Net Profit: {result['net_profit_loss']:.2f}"
        )

    if ACTIVE_STRATEGY == "PO3_IFVG":
        write_po3_rejection_summary(print_summary=True)

    return {
        "symbols_scanned": len(BACKTEST_SYMBOLS),
        "signals_found": sum(result["total_trades"] for result in results),
        "trades_placed": 0,
        "trades_blocked": 0,
        "blocked_reason": "Backtest simulation only.",
    }


def run_scanner_mode() -> dict[str, Any]:
    """Scan markets and print signals only."""
    signals = scan_configured_markets("SCANNER")
    return {
        "symbols_scanned": len(SYMBOLS),
        "signals_found": sum(1 for signal in signals if signal.get("direction") in {"BUY", "SELL"}),
        "trades_placed": 0,
        "trades_blocked": 0,
        "blocked_reason": "Scanner mode prints signals only.",
    }


def run_paper_mode() -> dict[str, Any]:
    """Scan markets and simulate paper trades only."""
    signals = scan_configured_markets("PAPER")
    current_market_data = build_current_market_data(signals)
    closed_updates = update_paper_trades(current_market_data)
    new_trades = create_new_paper_trades(signals)
    open_trades = load_open_paper_trades()

    print("\nPaper Mode:")
    print(f"Closed paper trades this run: {len(closed_updates)}")
    print(f"New paper trades opened: {len(new_trades)}")
    print(f"Open paper trades: {len(open_trades)}")

    return {
        "symbols_scanned": len(SYMBOLS),
        "signals_found": sum(1 for signal in signals if signal.get("direction") in {"BUY", "SELL"}),
        "trades_placed": len(new_trades),
        "trades_blocked": 0,
        "blocked_reason": "Paper trading is simulated only.",
    }


def run_demo_auto_mode(account_info: Any, safety_status: dict[str, Any]) -> dict[str, Any]:
    """Safety-gated demo-auto mode that can send MT5 demo orders only."""
    signals = scan_configured_markets("DEMO_AUTO")
    accepted_signals = [signal for signal in signals if signal.get("direction") in {"BUY", "SELL"}]

    if not accepted_signals:
        return {
            "symbols_scanned": len(SYMBOLS),
            "signals_found": 0,
            "trades_placed": 0,
            "trades_blocked": 0,
            "blocked_reason": "No valid signal found",
        }

    if not safety_status["demo_trading_allowed"]:
        reason = safety_status["reason"]
        log_safety_block(
            {
                "symbol": "ALL",
                "reason": reason,
                "signal_direction": "N/A",
                "score": "",
                "account_mode": _account_type(safety_status),
                "live_trading_enabled": LIVE_TRADING_ENABLED,
            }
        )
        return {
            "symbols_scanned": len(SYMBOLS),
            "signals_found": len(accepted_signals),
            "trades_placed": 0,
            "trades_blocked": len(accepted_signals),
            "blocked_reason": reason,
        }

    trades_placed = 0
    trades_blocked = 0
    messages = []
    for signal in accepted_signals:
        result = place_demo_trade(signal, account_info=account_info)
        messages.append(str(result.get("reason", "")))
        if result.get("success"):
            trades_placed += 1
        else:
            trades_blocked += 1

    return {
        "symbols_scanned": len(SYMBOLS),
        "signals_found": len(accepted_signals),
        "trades_placed": trades_placed,
        "trades_blocked": trades_blocked,
        "blocked_reason": " | ".join(message for message in messages if message),
    }


def run_real_auto_mode(account_info: Any, safety_status: dict[str, Any]) -> dict[str, Any]:
    """Safety-gated real-auto mode that can send MT5 live orders only."""
    signals = scan_configured_markets("REAL_AUTO")
    accepted_signals = [signal for signal in signals if signal.get("direction") in {"BUY", "SELL"}]

    if not accepted_signals:
        return {
            "symbols_scanned": len(SYMBOLS),
            "signals_found": 0,
            "trades_placed": 0,
            "trades_blocked": 0,
            "blocked_reason": "No valid signal found",
        }

    if not safety_status["live_trading_allowed"]:
        reason = safety_status["reason"]
        log_safety_block(
            {
                "symbol": "ALL",
                "reason": reason,
                "signal_direction": "N/A",
                "score": "",
                "account_mode": _account_type(safety_status),
                "live_trading_enabled": LIVE_TRADING_ENABLED,
            }
        )
        return {
            "symbols_scanned": len(SYMBOLS),
            "signals_found": len(accepted_signals),
            "trades_placed": 0,
            "trades_blocked": len(accepted_signals),
            "blocked_reason": reason,
        }

    trades_placed = 0
    trades_blocked = 0
    messages = []
    for signal in accepted_signals:
        result = place_live_trade(signal, account_info=account_info)
        messages.append(str(result.get("reason", "")))
        if result.get("success"):
            trades_placed += 1
        else:
            trades_blocked += 1

    return {
        "symbols_scanned": len(SYMBOLS),
        "signals_found": len(accepted_signals),
        "trades_placed": trades_placed,
        "trades_blocked": trades_blocked,
        "blocked_reason": " | ".join(message for message in messages if message),
    }


def print_dashboard(account_info: Any, safety_status: dict[str, Any], run_summary: dict[str, Any]) -> None:
    """Print the final V1 run dashboard."""
    print("\nFinal V1 Dashboard:")
    print(f"Bot mode: {BOT_MODE}")
    print(f"Active strategy: {ACTIVE_STRATEGY}")
    print(f"Live trading enabled: {LIVE_TRADING_ENABLED}")
    print(f"Demo auto trading enabled: {DEMO_AUTO_TRADING_ENABLED}")
    print(f"Connected account login: {_account_login(account_info)}")
    print(f"Account type: {_account_type(safety_status)}")
    print(f"Symbols scanned: {run_summary.get('symbols_scanned', 0)}")
    print(f"Signals found: {run_summary.get('signals_found', 0)}")
    print(f"Trades placed: {run_summary.get('trades_placed', 0)}")
    print(f"Trades blocked: {run_summary.get('trades_blocked', 0)}")
    print(f"Reason if blocked: {run_summary.get('blocked_reason', '')}")


def log_final_run(account_info: Any, safety_status: dict[str, Any], run_summary: dict[str, Any]) -> None:
    """Save the final dashboard values to logs/bot_run_log.csv."""
    log_bot_run(
        {
            "bot_mode": BOT_MODE,
            "active_strategy": ACTIVE_STRATEGY,
            "live_trading_enabled": LIVE_TRADING_ENABLED,
            "demo_auto_trading_enabled": DEMO_AUTO_TRADING_ENABLED,
            "account_login": _account_login(account_info),
            "account_type": _account_type(safety_status),
            "symbols_scanned": run_summary.get("symbols_scanned", 0),
            "signals_found": run_summary.get("signals_found", 0),
            "trades_placed": run_summary.get("trades_placed", 0),
            "trades_blocked": run_summary.get("trades_blocked", 0),
            "blocked_reason": run_summary.get("blocked_reason", ""),
        }
    )


def dispatch_mode(account_info: Any, safety_status: dict[str, Any]) -> dict[str, Any]:
    """Run the configured bot mode."""
    mode = BOT_MODE.upper().strip()
    if mode not in VALID_BOT_MODES:
        return {
            "symbols_scanned": 0,
            "signals_found": 0,
            "trades_placed": 0,
            "trades_blocked": 0,
            "blocked_reason": f"Invalid BOT_MODE: {BOT_MODE}",
        }
    if mode == "BACKTEST":
        return run_backtest_mode()
    if mode == "SCANNER":
        return run_scanner_mode()
    if mode == "PAPER":
        return run_paper_mode()
    if mode == "DEMO_AUTO":
        return run_demo_auto_mode(account_info, safety_status)
    return run_real_auto_mode(account_info, safety_status)


def main() -> None:
    """Run the selected safe V1 workflow."""
    ensure_log_files()
    print("Forex Bot V1 Started - DEMO/SAFE MODE")
    print(f"Bot mode: {BOT_MODE}")
    print(f"Run continuously: {RUN_CONTINUOUSLY}")
    print(f"Safe mode enabled: {DEMO_SAFE_MODE}")
    print(f"Active strategy: {ACTIVE_STRATEGY}")
    print(f"Live trading enabled: {LIVE_TRADING_ENABLED}")
    print(f"Demo auto trading enabled: {DEMO_AUTO_TRADING_ENABLED}")
    print("Real-money trading requires REAL_AUTO plus explicit confirmation.\n")

    if RUN_CONTINUOUSLY and BOT_MODE.upper().strip() in {"SCANNER", "PAPER", "DEMO_AUTO", "REAL_AUTO"}:
        from runner.bot_runner import run_demo_auto_loop, run_paper_loop, run_real_auto_loop, run_scanner_loop

        mode = BOT_MODE.upper().strip()
        if mode == "SCANNER":
            run_scanner_loop()
            return
        if mode == "PAPER":
            run_paper_loop()
            return
        if mode == "DEMO_AUTO":
            run_demo_auto_loop()
            return
        run_real_auto_loop()
        return

    connected = connect_to_mt5()
    if not connected:
        print("Could not connect to MetaTrader 5. Check that MT5 is installed and logged in.")
        return

    try:
        account_info = print_account_info()
        safety_status = print_safety_status(account_info)
        run_summary = dispatch_mode(account_info, safety_status)
        print_dashboard(account_info, safety_status, run_summary)
        log_final_run(account_info, safety_status, run_summary)
        if BOT_MODE.upper().strip() != "REAL_AUTO":
            print("\nSAFE MODE: no real-money trades were placed.")
    except Exception as error:
        print(f"Unexpected error in bot workflow: {error}")
        notify_bot_error(error)
    finally:
        disconnect_from_mt5()


if __name__ == "__main__":
    main()
