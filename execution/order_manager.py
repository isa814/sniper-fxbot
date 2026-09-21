"""Order/position checks for Forex Bot V1 demo execution.

These helpers inspect MT5 state and local logs. They do not send orders.
"""

from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path

import MetaTrader5 as mt5

from config.settings import MAGIC_NUMBER, MAX_OPEN_TRADES, MAX_TRADES_PER_DAY


TRADE_LOG = Path(__file__).resolve().parent.parent / "logs" / "trade_execution_log.csv"


def get_open_positions(symbol: str | None = None) -> list:
    """Return current MT5 open positions, optionally filtered by symbol."""
    positions = mt5.positions_get(symbol=symbol) if symbol else mt5.positions_get()
    if positions is None:
        return []
    return list(positions)


def count_open_positions(symbol: str | None = None) -> int:
    """Count open MT5 positions."""
    return len(get_open_positions(symbol))


def has_open_position(symbol: str) -> bool:
    """Return True if this symbol already has an open position."""
    return count_open_positions(symbol) > 0


def count_today_trades_from_log() -> int:
    """Count successful demo orders recorded today in the trade execution log."""
    if not TRADE_LOG.exists():
        return 0

    today = datetime.now().date().isoformat()
    count = 0
    with TRADE_LOG.open("r", newline="", encoding="utf-8") as file:
        for row in csv.DictReader(file):
            timestamp = row.get("timestamp", "")
            status = row.get("status", "")
            comment = row.get("comment", "")
            if timestamp.startswith(today) and status == "SENT" and str(MAGIC_NUMBER) in comment:
                count += 1
    return count


def can_open_new_trade(symbol: str) -> tuple[bool, str]:
    """Check duplicate, max-open, and daily-limit protections."""
    if has_open_position(symbol):
        return False, f"Duplicate open position exists for {symbol}."
    if count_open_positions() >= MAX_OPEN_TRADES:
        return False, f"Max open trades reached: {MAX_OPEN_TRADES}."
    if count_today_trades_from_log() >= MAX_TRADES_PER_DAY:
        return False, f"Max trades per day reached: {MAX_TRADES_PER_DAY}."
    return True, "Trade slot available."
