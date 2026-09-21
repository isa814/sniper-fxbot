"""Tests for continuous runner helper functions."""

import unittest
from unittest.mock import patch

from runner.bot_runner import is_new_candle, print_heartbeat


class TestBotRunner(unittest.TestCase):
    def test_print_heartbeat_accepts_summary(self):
        summary = {
            "symbols_scanned": 4,
            "signals_found": 0,
            "trades_placed": 0,
            "trades_blocked": 0,
            "blocked_reason": "test",
        }

        with patch("runner.bot_runner.log_heartbeat") as log_heartbeat:
            print_heartbeat(summary)

        log_heartbeat.assert_called_once()

    def test_is_new_candle_false_when_mt5_has_no_rates(self):
        with patch("runner.bot_runner.mt5.copy_rates_from_pos", return_value=None):
            self.assertFalse(is_new_candle("EURUSD", "M5"))


if __name__ == "__main__":
    unittest.main()
