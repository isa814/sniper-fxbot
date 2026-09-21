"""Paper trade manager for Forex Bot V1.

Paper trades are simulated trades saved to a CSV file. This module never sends
orders to MetaTrader 5, so it is safe for DEMO/SAFE MODE testing.
"""

from __future__ import annotations

import csv
import json
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from config.settings import (
    ACCOUNT_START_BALANCE,
    DEFAULT_RISK_REWARD_RATIO,
    MIN_TRADE_SCORE,
    RISK_PERCENT_PER_TRADE,
)
from risk.risk_manager import calculate_risk_amount


LOG_FILE = Path(__file__).with_name("paper_trade_log.csv")
CSV_COLUMNS = [
    "trade_id",
    "symbol",
    "timeframe",
    "direction",
    "entry",
    "stop_loss",
    "take_profit",
    "score",
    "risk_level",
    "status",
    "opened_at",
    "closed_at",
    "result",
    "profit_loss",
    "reasons",
]


def _now() -> str:
    """Return a simple timestamp for the trade log."""
    return datetime.now().isoformat(timespec="seconds")


def _ensure_log_file() -> None:
    """Create the CSV log with headers if it does not exist yet."""
    if LOG_FILE.exists():
        return

    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    with LOG_FILE.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=CSV_COLUMNS)
        writer.writeheader()


def _read_all_trades() -> list[dict[str, str]]:
    """Read every paper trade row from the CSV log."""
    _ensure_log_file()
    with LOG_FILE.open("r", newline="", encoding="utf-8") as file:
        return list(csv.DictReader(file))


def _write_all_trades(trades: list[dict[str, str]]) -> None:
    """Rewrite the CSV log after trade statuses have changed."""
    _ensure_log_file()
    with LOG_FILE.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(trades)


def _round_price(price: float) -> float:
    """Round prices neatly for the CSV log."""
    return round(float(price), 5)


def create_paper_trade(signal, latest_price, atr_value):
    """Create a simulated trade from a high-quality signal.

    Returns None when the signal is not good enough for a paper trade.
    """
    direction = signal.get("direction")
    score = int(signal.get("score", 0))
    risk_level = signal.get("risk_level")

    if direction not in {"BUY", "SELL"}:
        return None
    if score < MIN_TRADE_SCORE:
        return None
    if risk_level == "HIGH":
        return None
    if latest_price is None or atr_value is None:
        return None

    entry = float(latest_price)
    atr_distance = abs(float(atr_value))
    if atr_distance <= 0:
        return None

    if direction == "BUY":
        stop_loss = entry - atr_distance
        take_profit = entry + (atr_distance * DEFAULT_RISK_REWARD_RATIO)
    else:
        stop_loss = entry + atr_distance
        take_profit = entry - (atr_distance * DEFAULT_RISK_REWARD_RATIO)

    return {
        "trade_id": str(uuid4()),
        "symbol": signal.get("symbol"),
        "timeframe": signal.get("timeframe"),
        "direction": direction,
        "entry": _round_price(entry),
        "stop_loss": _round_price(stop_loss),
        "take_profit": _round_price(take_profit),
        "score": score,
        "risk_level": risk_level,
        "status": "OPEN",
        "opened_at": _now(),
        "closed_at": "",
        "result": "",
        "profit_loss": "",
        "reasons": json.dumps(signal.get("reasons", [])),
    }


def save_paper_trade(trade) -> None:
    """Append one simulated trade to the paper trade CSV log."""
    _ensure_log_file()
    with LOG_FILE.open("a", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=CSV_COLUMNS)
        writer.writerow(trade)


def load_open_paper_trades():
    """Return all trades that are still marked OPEN."""
    trades = _read_all_trades()
    return [trade for trade in trades if trade.get("status") == "OPEN"]


def update_paper_trades(current_market_data):
    """Close paper trades when the latest price hits stop loss or take profit.

    current_market_data should look like:
    {"EURUSD": {"price": 1.08500}, "GBPUSD": {"price": 1.27000}}
    """
    trades = _read_all_trades()
    closed_updates = []
    risk_amount = calculate_risk_amount(ACCOUNT_START_BALANCE, RISK_PERCENT_PER_TRADE)

    for trade in trades:
        if trade.get("status") != "OPEN":
            continue

        symbol = trade.get("symbol")
        market_info = current_market_data.get(symbol, {})
        latest_price = market_info.get("price") if isinstance(market_info, dict) else market_info
        if latest_price is None:
            continue

        latest_price = float(latest_price)
        direction = trade.get("direction")
        stop_loss = float(trade.get("stop_loss", 0))
        take_profit = float(trade.get("take_profit", 0))
        result = None

        if direction == "BUY" and latest_price <= stop_loss:
            result = "LOSS"
            profit_loss = -risk_amount
        elif direction == "BUY" and latest_price >= take_profit:
            result = "WIN"
            profit_loss = risk_amount * DEFAULT_RISK_REWARD_RATIO
        elif direction == "SELL" and latest_price >= stop_loss:
            result = "LOSS"
            profit_loss = -risk_amount
        elif direction == "SELL" and latest_price <= take_profit:
            result = "WIN"
            profit_loss = risk_amount * DEFAULT_RISK_REWARD_RATIO
        else:
            continue

        trade["status"] = "CLOSED"
        trade["closed_at"] = _now()
        trade["result"] = result
        trade["profit_loss"] = round(profit_loss, 2)
        closed_updates.append(trade.copy())

    if closed_updates:
        _write_all_trades(trades)

    return closed_updates
