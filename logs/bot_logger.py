"""CSV logging helpers for Forex Bot V1."""

from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path
from typing import Any


LOG_DIR = Path(__file__).parent
BOT_RUN_LOG = LOG_DIR / "bot_run_log.csv"
SIGNAL_LOG = LOG_DIR / "signal_log.csv"
TRADE_EXECUTION_LOG = LOG_DIR / "trade_execution_log.csv"
DEMO_EXECUTION_DECISION_LOG = LOG_DIR / "demo_execution_decision_log.csv"
SAFETY_BLOCK_LOG = LOG_DIR / "safety_block_log.csv"
HEARTBEAT_LOG = LOG_DIR / "heartbeat_log.csv"
PO3_DIAGNOSTICS_LOG = LOG_DIR / "po3_ifvg_diagnostics.csv"
PO3_DAILY_SUMMARY_LOG = LOG_DIR / "po3_daily_summary.csv"


LOG_COLUMNS = {
    BOT_RUN_LOG: [
        "timestamp",
        "bot_mode",
        "active_strategy",
        "live_trading_enabled",
        "demo_auto_trading_enabled",
        "account_login",
        "account_type",
        "symbols_scanned",
        "signals_found",
        "trades_placed",
        "trades_blocked",
        "blocked_reason",
    ],
    SIGNAL_LOG: [
        "timestamp",
        "bot_mode",
        "strategy",
        "symbol",
        "timeframe",
        "direction",
        "score",
        "risk_level",
        "reason",
    ],
    TRADE_EXECUTION_LOG: [
        "timestamp",
        "symbol",
        "direction",
        "volume",
        "entry",
        "stop_loss",
        "take_profit",
        "score",
        "risk_level",
        "status",
        "filling_mode",
        "attempt_number",
        "retcode",
        "retcode_description",
        "broker_comment",
        "order_id",
        "comment",
        "reasons",
    ],
    DEMO_EXECUTION_DECISION_LOG: [
        "timestamp",
        "bot_mode",
        "account_mode",
        "symbol",
        "direction",
        "volume",
        "entry",
        "stop_loss",
        "take_profit",
        "tp1",
        "tp2",
        "score",
        "risk_to_reward",
        "status",
        "reason",
        "filling_mode",
        "retcode",
        "retcode_description",
        "broker_comment",
        "order_id",
    ],
    SAFETY_BLOCK_LOG: [
        "timestamp",
        "symbol",
        "reason",
        "signal_direction",
        "score",
        "account_mode",
        "live_trading_enabled",
    ],
    HEARTBEAT_LOG: [
        "timestamp",
        "bot_mode",
        "symbols_scanned",
        "signals_found",
        "trades_placed",
        "trades_blocked",
        "reason",
    ],
    PO3_DIAGNOSTICS_LOG: [
        "timestamp",
        "symbol",
        "timeframe",
        "current_price",
        "accumulation_detected",
        "sweep_detected",
        "displacement_confirmed",
        "fvg_detected",
        "ifvg_flip_confirmed",
        "ifvg_retest_confirmed",
        "bias_valid",
        "session_valid",
        "spread_valid",
        "rr_valid",
        "near_miss_score",
        "rejection_reason",
        "fvg_type",
        "fvg_low",
        "fvg_high",
        "ifvg_type",
        "ifvg_low",
        "ifvg_high",
        "flip_close",
        "retest_price",
        "accumulation_high",
        "accumulation_low",
        "range_atr_multiplier",
    ],
    PO3_DAILY_SUMMARY_LOG: [
        "date",
        "symbol",
        "scans",
        "accumulation_count",
        "sweep_count",
        "displacement_count",
        "fvg_count",
        "ifvg_flip_count",
        "ifvg_retest_count",
        "valid_signals",
        "trades_sent",
        "most_common_rejection",
    ],
}


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def ensure_log_files() -> None:
    """Create logs and safely migrate headers when diagnostic columns grow."""
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    for path, columns in LOG_COLUMNS.items():
        if not path.exists():
            with path.open("w", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(file, fieldnames=columns)
                writer.writeheader()
            continue

        with path.open("r", newline="", encoding="utf-8") as file:
            existing_columns = next(csv.reader(file), [])
        if existing_columns == columns:
            continue

        # Preserve matching historical values and leave new columns blank.
        with path.open("r", newline="", encoding="utf-8") as file:
            existing_rows = list(csv.DictReader(file))
        with path.open("w", newline="", encoding="utf-8") as file:
            writer = csv.DictWriter(file, fieldnames=columns)
            writer.writeheader()
            for row in existing_rows:
                writer.writerow({column: row.get(column, "") for column in columns})


def append_log(path: Path, row: dict[str, Any]) -> None:
    """Append one row to a V1 log file."""
    ensure_log_files()
    columns = LOG_COLUMNS[path]
    clean_row = {column: row.get(column, "") for column in columns}
    clean_row["timestamp"] = clean_row.get("timestamp") or _now()
    with path.open("a", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=columns)
        writer.writerow(clean_row)


def log_bot_run(row: dict[str, Any]) -> None:
    append_log(BOT_RUN_LOG, row)


def log_signal(row: dict[str, Any]) -> None:
    append_log(SIGNAL_LOG, row)


def log_trade_execution(row: dict[str, Any]) -> None:
    append_log(TRADE_EXECUTION_LOG, row)


def log_demo_execution_decision(row: dict[str, Any]) -> None:
    append_log(DEMO_EXECUTION_DECISION_LOG, row)


def log_safety_block(row: dict[str, Any]) -> None:
    append_log(SAFETY_BLOCK_LOG, row)


def log_heartbeat(row: dict[str, Any]) -> None:
    append_log(HEARTBEAT_LOG, row)


def log_po3_diagnostic(row: dict[str, Any]) -> None:
    append_log(PO3_DIAGNOSTICS_LOG, row)
