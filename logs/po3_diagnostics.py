"""PO3+iFVG near-miss diagnostics and daily summaries.

This module observes signals only. It never changes a signal direction and
never authorizes an order.
"""

from __future__ import annotations

import csv
from collections import Counter, defaultdict
from datetime import datetime
from typing import Any

from config.settings import (
    PO3_DIAGNOSTICS_ENABLED,
    PO3_OBSERVATION_MODE,
    PO3_PRINT_CLOSEST_SETUP,
)
from logs.bot_logger import (
    LOG_COLUMNS,
    PO3_DAILY_SUMMARY_LOG,
    PO3_DIAGNOSTICS_LOG,
    TRADE_EXECUTION_LOG,
    ensure_log_files,
    log_po3_diagnostic,
)


PO3_FLAG_WEIGHTS = {
    "accumulation_detected": 15,
    "sweep_detected": 20,
    "displacement_confirmed": 20,
    "fvg_detected": 15,
    "ifvg_flip_confirmed": 20,
    "ifvg_retest_confirmed": 20,
    "bias_valid": 10,
    "session_valid": 10,
    "spread_valid": 10,
    "rr_valid": 10,
}


def _is_true(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() == "true"


def signal_score(signal: dict[str, Any]) -> float:
    """Prefer a positive score, then fall back to PO3 confidence."""
    return float(signal.get("score") or signal.get("confidence_score") or 0)


def calculate_near_miss_score(signal: dict[str, Any]) -> int:
    """Score completed PO3 stages without converting a near miss into a trade."""
    return sum(weight for flag, weight in PO3_FLAG_WEIGHTS.items() if _is_true(signal.get(flag, False)))


def missing_po3_conditions(signal: dict[str, Any]) -> list[str]:
    """Return every required diagnostic condition that is currently false."""
    return [flag for flag in PO3_FLAG_WEIGHTS if not _is_true(signal.get(flag, False))]


def enrich_po3_diagnostics(signal: dict[str, Any]) -> dict[str, Any]:
    """Attach score and observation metadata while preserving trade direction."""
    signal["score"] = signal_score(signal)
    signal["near_miss_score"] = calculate_near_miss_score(signal)
    signal["missing_conditions"] = missing_po3_conditions(signal)
    signal["observation_only"] = bool(
        PO3_OBSERVATION_MODE and signal.get("direction") not in {"BUY", "SELL"}
    )
    return signal


def _diagnostic_row(signal: dict[str, Any]) -> dict[str, Any]:
    return {
        "symbol": signal.get("symbol", ""),
        "timeframe": signal.get("timeframe", ""),
        "current_price": signal.get("latest_price", ""),
        **{flag: _is_true(signal.get(flag, False)) for flag in PO3_FLAG_WEIGHTS},
        "near_miss_score": signal.get("near_miss_score", calculate_near_miss_score(signal)),
        "rejection_reason": signal.get("rejection_reason", ""),
        "fvg_type": signal.get("fvg_type", ""),
        "fvg_low": signal.get("fvg_low", ""),
        "fvg_high": signal.get("fvg_high", ""),
        "ifvg_type": signal.get("ifvg_type", ""),
        "ifvg_low": signal.get("ifvg_low", ""),
        "ifvg_high": signal.get("ifvg_high", ""),
        "flip_close": signal.get("flip_close", ""),
        "retest_price": signal.get("retest_price", ""),
        "accumulation_high": signal.get("accumulation_high", ""),
        "accumulation_low": signal.get("accumulation_low", ""),
        "range_atr_multiplier": signal.get("range_atr_multiplier", ""),
    }


def print_closest_po3_setup(signals: list[dict[str, Any]]) -> None:
    """Print the highest-scoring strict setup, accepted or rejected."""
    if not PO3_PRINT_CLOSEST_SETUP or not signals:
        return
    closest = max(signals, key=calculate_near_miss_score)
    missing = missing_po3_conditions(closest)
    print("\nClosest PO3+iFVG Setup:")
    print(f"Symbol: {closest.get('symbol', 'UNKNOWN')}")
    print(f"Near-miss score: {calculate_near_miss_score(closest)}")
    print(f"Missing: {', '.join(missing) if missing else 'None - strict setup is valid'}")
    if closest.get("rejection_reason"):
        print(f"Reason: {closest['rejection_reason']}")


def _count_sent_trades(date: str) -> Counter:
    counts: Counter = Counter()
    if not TRADE_EXECUTION_LOG.exists():
        return counts
    with TRADE_EXECUTION_LOG.open("r", newline="", encoding="utf-8") as file:
        for row in csv.DictReader(file):
            if row.get("timestamp", "").startswith(date) and row.get("status") == "SENT":
                counts[row.get("symbol", "")] += 1
    return counts


def refresh_po3_daily_summary(date: str | None = None) -> None:
    """Rebuild today's summary from diagnostics and successful order logs."""
    ensure_log_files()
    summary_date = date or datetime.now().date().isoformat()
    diagnostics_by_symbol: dict[str, list[dict[str, str]]] = defaultdict(list)

    with PO3_DIAGNOSTICS_LOG.open("r", newline="", encoding="utf-8") as file:
        for row in csv.DictReader(file):
            if row.get("timestamp", "").startswith(summary_date):
                diagnostics_by_symbol[row.get("symbol", "")].append(row)

    sent_trades = _count_sent_trades(summary_date)
    current_rows: list[dict[str, Any]] = []
    for symbol, rows in sorted(diagnostics_by_symbol.items()):
        rejections = Counter(row.get("rejection_reason", "") for row in rows if row.get("rejection_reason"))
        current_rows.append(
            {
                "date": summary_date,
                "symbol": symbol,
                "scans": len(rows),
                "accumulation_count": sum(_is_true(row.get("accumulation_detected")) for row in rows),
                "sweep_count": sum(_is_true(row.get("sweep_detected")) for row in rows),
                "displacement_count": sum(_is_true(row.get("displacement_confirmed")) for row in rows),
                "fvg_count": sum(_is_true(row.get("fvg_detected")) for row in rows),
                "ifvg_flip_count": sum(_is_true(row.get("ifvg_flip_confirmed")) for row in rows),
                "ifvg_retest_count": sum(_is_true(row.get("ifvg_retest_confirmed")) for row in rows),
                "valid_signals": sum(not row.get("rejection_reason") for row in rows),
                "trades_sent": sent_trades[symbol],
                "most_common_rejection": rejections.most_common(1)[0][0] if rejections else "",
            }
        )

    historical_rows: list[dict[str, Any]] = []
    if PO3_DAILY_SUMMARY_LOG.exists():
        with PO3_DAILY_SUMMARY_LOG.open("r", newline="", encoding="utf-8") as file:
            historical_rows = [row for row in csv.DictReader(file) if row.get("date") != summary_date]

    columns = LOG_COLUMNS[PO3_DAILY_SUMMARY_LOG]
    with PO3_DAILY_SUMMARY_LOG.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=columns)
        writer.writeheader()
        writer.writerows(historical_rows + current_rows)


def log_po3_scan_diagnostics(signals: list[dict[str, Any]]) -> None:
    """Log every symbol from one scan and print the closest strict setup."""
    if not PO3_DIAGNOSTICS_ENABLED:
        return
    for signal in signals:
        enrich_po3_diagnostics(signal)
        log_po3_diagnostic(_diagnostic_row(signal))
    refresh_po3_daily_summary()
    print_closest_po3_setup(signals)
