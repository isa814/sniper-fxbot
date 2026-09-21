"""Tests for PO3+iFVG multi-timeframe scanner wiring."""

from __future__ import annotations

import unittest
from unittest.mock import patch

import pandas as pd

from scanner.market_scanner import scan_markets


def candles(close: float) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "time": pd.date_range("2026-01-01", periods=3, freq="min"),
            "open": [close, close, close],
            "high": [close + 0.001, close + 0.001, close + 0.001],
            "low": [close - 0.001, close - 0.001, close - 0.001],
            "close": [close, close, close],
        }
    )


class MarketScannerTimeframeTests(unittest.TestCase):
    def test_po3_scanner_uses_bias_structure_and_entry_timeframes(self) -> None:
        bias_candles = candles(1.20)
        structure_candles = candles(1.10)
        entry_candles = candles(1.11)

        def fetch(symbol, timeframe, candle_count):
            if timeframe == "M15":
                return bias_candles
            if timeframe == "M1":
                return entry_candles
            return structure_candles

        generated_signal = {
            "symbol": "EURUSD",
            "timeframe": "M5",
            "direction": "NO_TRADE",
            "confidence_score": 0,
            "reason_for_entry": "",
            "rejection_reason": "test",
        }

        with patch("scanner.market_scanner._symbol_is_available", return_value=True), patch(
            "scanner.market_scanner._fetch_timeframe_candles", side_effect=fetch
        ), patch("scanner.market_scanner.calculate_directional_bias", return_value="BUY") as bias_mock, patch(
            "scanner.market_scanner.generate_po3_ifvg_signal", return_value=generated_signal
        ) as signal_mock, patch("scanner.market_scanner.log_po3_scan_diagnostics"):
            result = scan_markets(["EURUSD"], "M5", 300)

        bias_mock.assert_called_once_with(bias_candles)
        kwargs = signal_mock.call_args.kwargs
        self.assertIs(kwargs["candles"], structure_candles)
        self.assertIs(kwargs["entry_candles"], entry_candles)
        self.assertEqual(kwargs["directional_bias"], "BUY")
        self.assertEqual(result[0]["bias_timeframe"], "M15")
        self.assertEqual(result[0]["structure_timeframe"], "M5")
        self.assertEqual(result[0]["entry_timeframe"], "M1")


if __name__ == "__main__":
    unittest.main()
