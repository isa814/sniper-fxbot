"""Tests for Telegram trade alert formatting."""

import unittest
from unittest.mock import patch

from notifications.telegram_notifier import notify_trade_alert


class TelegramNotifierTests(unittest.TestCase):
    def test_trade_alert_uses_required_format(self) -> None:
        signal = {
            "symbol": "EURUSD",
            "direction": "BUY",
            "entry": 1.1,
            "stop_loss": 1.099,
            "take_profit": 1.102,
            "tp1": 1.101,
            "tp2": 1.102,
        }

        with patch("notifications.telegram_notifier.send_telegram_message", return_value=True) as send:
            sent = notify_trade_alert(
                signal,
                status="ORDER_SEND_SUCCESS",
                reason="done",
                volume=0.01,
                risk_to_reward=2.0,
            )

        self.assertTrue(sent)
        message = send.call_args.args[0]
        self.assertIn("\U0001f6a8 SNIPER BOT TRADE SIGNAL", message)
        self.assertIn("Symbol/Pair: EURUSD", message)
        self.assertIn("Direction: BUY", message)
        self.assertIn("Lot Size: 0.01", message)
        self.assertIn("Risk-to-Reward: 2.0", message)
        self.assertIn("Strategy: PO3+iFVG", message)
        self.assertIn("Status: ORDER_SEND_SUCCESS", message)
        self.assertIn("Reason: done", message)

    def test_no_trade_signal_does_not_notify(self) -> None:
        with patch("notifications.telegram_notifier.send_telegram_message") as send:
            sent = notify_trade_alert({"direction": "NO_TRADE"}, status="NO_TRADE")

        self.assertFalse(sent)
        send.assert_not_called()


if __name__ == "__main__":
    unittest.main()
