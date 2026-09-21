"""Tests for the V1 safety layer."""

from types import SimpleNamespace
import unittest
from unittest.mock import patch

from execution.safety_layer import can_place_order, can_run_demo_auto, get_safety_status, is_demo_account


class TestSafetyLayer(unittest.TestCase):
    def test_demo_account_is_detected_from_server_name(self):
        account = SimpleNamespace(server="MetaQuotes-Demo", trade_mode=None)

        self.assertTrue(is_demo_account(account))

    def test_demo_account_allows_demo_order_gate(self):
        account = SimpleNamespace(server="MetaQuotes-Demo", trade_mode=None)
        with patch("execution.safety_layer.DEMO_AUTO_TRADING_ENABLED", True):
            status = get_safety_status(account)

        self.assertTrue(status["demo_trading_allowed"])
        self.assertFalse(status["live_trading_allowed"])
        with patch("execution.safety_layer.DEMO_AUTO_TRADING_ENABLED", True):
            self.assertTrue(can_place_order(account, live_order=False))

    def test_real_account_is_blocked_by_default(self):
        account = SimpleNamespace(server="RealBroker-Live", trade_mode=None)
        status = get_safety_status(account)

        self.assertFalse(status["is_demo_account"])
        self.assertFalse(status["demo_trading_allowed"])
        self.assertFalse(status["live_trading_allowed"])
        self.assertFalse(can_place_order(account, live_order=True))

    def test_demo_auto_refuses_real_account(self):
        account = SimpleNamespace(server="RealBroker-Live", trade_mode=None)

        self.assertFalse(can_run_demo_auto(account))

    def test_live_account_requires_confirmation(self):
        account = SimpleNamespace(server="RealBroker-Live", trade_mode=None)
        with patch("execution.safety_layer.LIVE_TRADING_ENABLED", True), patch(
            "execution.safety_layer.REAL_ACCOUNT_CONFIRMATION", ""
        ):
            status = get_safety_status(account)

        self.assertFalse(status["live_trading_allowed"])
        self.assertFalse(can_place_order(account, live_order=True))

    def test_live_account_allowed_with_explicit_confirmation(self):
        account = SimpleNamespace(server="RealBroker-Live", trade_mode=None)
        with patch("execution.safety_layer.LIVE_TRADING_ENABLED", True), patch(
            "execution.safety_layer.REAL_ACCOUNT_CONFIRMATION", "I_ACCEPT_REAL_TRADING_RISK"
        ):
            status = get_safety_status(account)
            allowed = can_place_order(account, live_order=True)

        self.assertTrue(status["live_trading_allowed"])
        self.assertTrue(allowed)


if __name__ == "__main__":
    unittest.main()
