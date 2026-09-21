"""Tests for PO3 near-miss diagnostics."""

from __future__ import annotations

import csv
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import logs.po3_diagnostics as diagnostics
from logs.po3_diagnostics import (
    calculate_near_miss_score,
    enrich_po3_diagnostics,
    log_po3_scan_diagnostics,
    missing_po3_conditions,
    signal_score,
)


class Po3DiagnosticsTests(unittest.TestCase):
    def test_near_miss_score_uses_required_weights(self) -> None:
        signal = {
            "accumulation_detected": True,
            "sweep_detected": True,
            "displacement_confirmed": False,
            "fvg_detected": True,
            "ifvg_flip_confirmed": False,
            "ifvg_retest_confirmed": False,
            "bias_valid": True,
            "session_valid": True,
            "spread_valid": True,
            "rr_valid": False,
        }
        self.assertEqual(calculate_near_miss_score(signal), 80)
        self.assertIn("ifvg_retest_confirmed", missing_po3_conditions(signal))

    def test_confidence_score_is_used_when_score_is_zero(self) -> None:
        self.assertEqual(signal_score({"score": 0, "confidence_score": 85}), 85)

    def test_near_miss_is_observation_only_and_stays_no_trade(self) -> None:
        signal = {"direction": "NO_TRADE", "score": 0, "confidence_score": 0}
        enriched = enrich_po3_diagnostics(signal)
        self.assertEqual(enriched["direction"], "NO_TRADE")
        self.assertTrue(enriched["observation_only"])

    def test_each_scanned_symbol_is_logged(self) -> None:
        signals = [
            {"symbol": "EURUSD", "direction": "NO_TRADE"},
            {"symbol": "XAUUSD", "direction": "NO_TRADE"},
        ]
        with patch("logs.po3_diagnostics.log_po3_diagnostic") as log_row, patch(
            "logs.po3_diagnostics.refresh_po3_daily_summary"
        ), patch("logs.po3_diagnostics.print_closest_po3_setup"):
            log_po3_scan_diagnostics(signals)
        self.assertEqual(log_row.call_count, 2)

    def test_daily_summary_aggregates_diagnostics(self) -> None:
        summary_columns = [
            "date", "symbol", "scans", "accumulation_count", "sweep_count",
            "displacement_count", "fvg_count", "ifvg_flip_count",
            "ifvg_retest_count", "valid_signals", "trades_sent",
            "most_common_rejection",
        ]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            diagnostic_log = root / "diagnostics.csv"
            trade_log = root / "trades.csv"
            summary_log = root / "summary.csv"

            with diagnostic_log.open("w", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(file, fieldnames=[
                    "timestamp", "symbol", "accumulation_detected", "sweep_detected",
                    "displacement_confirmed", "fvg_detected", "ifvg_flip_confirmed",
                    "ifvg_retest_confirmed", "rejection_reason",
                ])
                writer.writeheader()
                writer.writerow({
                    "timestamp": "2026-06-19T08:00:00", "symbol": "EURUSD",
                    "accumulation_detected": True, "sweep_detected": True,
                    "displacement_confirmed": False, "fvg_detected": True,
                    "ifvg_flip_confirmed": False, "ifvg_retest_confirmed": False,
                    "rejection_reason": "No strong displacement.",
                })
            with trade_log.open("w", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(file, fieldnames=["timestamp", "symbol", "status"])
                writer.writeheader()

            with patch.object(diagnostics, "PO3_DIAGNOSTICS_LOG", diagnostic_log), patch.object(
                diagnostics, "TRADE_EXECUTION_LOG", trade_log
            ), patch.object(diagnostics, "PO3_DAILY_SUMMARY_LOG", summary_log), patch.object(
                diagnostics, "ensure_log_files"
            ), patch.dict(diagnostics.LOG_COLUMNS, {summary_log: summary_columns}):
                diagnostics.refresh_po3_daily_summary("2026-06-19")

            with summary_log.open("r", newline="", encoding="utf-8") as file:
                row = next(csv.DictReader(file))
            self.assertEqual(row["scans"], "1")
            self.assertEqual(row["accumulation_count"], "1")
            self.assertEqual(row["most_common_rejection"], "No strong displacement.")


if __name__ == "__main__":
    unittest.main()
