"""Tests for V1 mode selection and safe defaults."""

from types import SimpleNamespace
import unittest
from unittest.mock import patch

from config.settings import ACTIVE_STRATEGY, LIVE_TRADING_ENABLED
import main


class TestV1Modes(unittest.TestCase):
    def test_po3_ifvg_is_active(self):
        self.assertEqual(ACTIVE_STRATEGY, "PO3_IFVG")

    def test_live_trading_is_disabled_by_default(self):
        self.assertFalse(LIVE_TRADING_ENABLED)

    def test_scanner_mode_does_not_place_orders(self):
        fake_signal = {
            "symbol": "EURUSD",
            "timeframe": "M5",
            "direction": "BUY",
            "score": 85,
            "risk_level": "LOW",
            "reasons": ["test"],
        }

        with patch.object(main, "scan_markets", return_value=[fake_signal]), patch.object(main, "log_signal"):
            summary = main.run_scanner_mode()

        self.assertEqual(summary["trades_placed"], 0)
        self.assertEqual(summary["trades_blocked"], 0)
        self.assertEqual(summary["signals_found"], 1)

    def test_demo_auto_mode_refuses_real_account(self):
        fake_account = SimpleNamespace(login=123, server="RealBroker-Live", trade_mode=None)
        safety_status = {
            "is_demo_account": False,
            "demo_trading_allowed": False,
            "live_trading_allowed": False,
            "reason": "Real account blocked.",
        }
        fake_signal = {
            "strategy": "PO3_IFVG",
            "symbol": "EURUSD",
            "timeframe": "M5",
            "direction": "BUY",
            "score": 100,
            "risk_level": "LOW",
            "entry": 1.1,
            "stop_loss": 1.09,
            "take_profit": 1.12,
            "reasons": ["test"],
        }

        with (
            patch.object(main, "scan_markets", return_value=[fake_signal]),
            patch.object(main, "log_signal"),
            patch.object(main, "log_safety_block") as safety_log,
            patch.object(main, "place_demo_trade") as place_demo_trade,
        ):
            summary = main.run_demo_auto_mode(fake_account, safety_status)

        self.assertEqual(summary["trades_placed"], 0)
        self.assertEqual(summary["trades_blocked"], 1)
        safety_log.assert_called_once()
        place_demo_trade.assert_not_called()


if __name__ == "__main__":
    unittest.main()
