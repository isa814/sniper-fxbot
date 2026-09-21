"""Tests for DEMO_AUTO order execution safety.

The MT5 module is mocked here, so these tests never contact a broker.
"""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from execution import trade_executor


def valid_signal(direction: str = "BUY") -> dict:
    return {
        "strategy": "PO3_IFVG",
        "symbol": "EURUSD",
        "timeframe": "M5",
        "direction": direction,
        "score": 90,
        "confidence_score": 90,
        "risk_level": "LOW",
        "entry": 1.1000,
        "stop_loss": 1.0990,
        "take_profit": 1.1020,
        "risk_to_reward": 2.0,
        "reasons": ["PO3+iFVG confirmed"],
    }


def demo_account() -> SimpleNamespace:
    return SimpleNamespace(login=123456, balance=100.0, equity=100.0, margin_free=100.0, trade_mode=0, server="Demo")


def symbol_info(filling_mode=None) -> SimpleNamespace:
    info = SimpleNamespace(
        volume_min=0.01,
        volume_max=2.0,
        volume_step=0.01,
        trade_tick_size=0.00001,
        trade_tick_value=1.0,
        point=0.00001,
    )
    if filling_mode is not None:
        info.filling_mode = filling_mode
    return info


class TradeExecutorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.log_trade = patch("execution.trade_executor.log_trade_execution").start()
        self.log_decision = patch("execution.trade_executor.log_demo_execution_decision").start()
        self.log_block = patch("execution.trade_executor.log_safety_block").start()
        self.notify = patch("execution.trade_executor.notify_trade_alert", return_value=True).start()
        self.refresh_summary = patch("execution.trade_executor.refresh_po3_daily_summary").start()
        patch("execution.trade_executor.AUTO_TRADING_ENABLED", True).start()
        patch("execution.trade_executor.DEMO_AUTO_TRADING_ENABLED", True).start()
        patch("execution.trade_executor.LIVE_TRADING_ENABLED", False).start()
        patch("execution.trade_executor.can_place_order", return_value=True).start()
        self.addCleanup(patch.stopall)

    def test_demo_order_allowed_when_signal_valid_and_account_demo(self) -> None:
        with patch("execution.trade_executor.is_demo_account", return_value=True), patch(
            "execution.trade_executor.can_open_new_trade", return_value=(True, "ok")
        ), patch("execution.trade_executor.mt5") as mt5:
            mt5.ORDER_TYPE_BUY = 0
            mt5.ORDER_TYPE_SELL = 1
            mt5.TRADE_ACTION_DEAL = 1
            mt5.ORDER_TIME_GTC = 0
            mt5.ORDER_FILLING_IOC = 1
            mt5.symbol_info.return_value = symbol_info()
            mt5.symbol_select.return_value = True
            mt5.order_send.return_value = SimpleNamespace(retcode=10009, order=777, comment="done")

            result = trade_executor.place_demo_trade(valid_signal(), account_info=demo_account())

        self.assertTrue(result["success"])
        self.assertEqual(result["status"], "ORDER_SEND_SUCCESS")
        self.assertEqual(result["order_id"], 777)
        mt5.order_send.assert_called_once()
        self.assertEqual(mt5.order_send.call_args.args[0]["volume"], 0.01)
        self.assertEqual(self.notify.call_count, 2)
        self.assertEqual(self.log_decision.call_args_list[0].args[0]["status"], "SENT_TO_EXECUTOR")
        self.assertEqual(self.log_decision.call_args_list[-1].args[0]["status"], "ORDER_SEND_SUCCESS")

    def test_invalid_fill_retries_once_with_different_mode_and_succeeds(self) -> None:
        with patch("execution.trade_executor.is_demo_account", return_value=True), patch(
            "execution.trade_executor.can_open_new_trade", return_value=(True, "ok")
        ), patch("execution.trade_executor.mt5") as mt5:
            mt5.ORDER_TYPE_BUY = 0
            mt5.ORDER_TYPE_SELL = 1
            mt5.TRADE_ACTION_DEAL = 1
            mt5.ORDER_TIME_GTC = 0
            mt5.ORDER_FILLING_IOC = 1
            mt5.ORDER_FILLING_FOK = 0
            mt5.ORDER_FILLING_RETURN = 2
            mt5.SYMBOL_FILLING_IOC = 2
            mt5.SYMBOL_FILLING_FOK = 1
            mt5.symbol_info.return_value = symbol_info(filling_mode=2)
            mt5.symbol_select.return_value = True
            mt5.order_send.side_effect = [
                SimpleNamespace(retcode=10030, order=0, comment="Unsupported filling mode"),
                SimpleNamespace(retcode=10009, order=888, comment="done"),
            ]

            result = trade_executor.place_demo_trade(valid_signal(), account_info=demo_account())

        self.assertTrue(result["success"])
        self.assertEqual(result["attempt_number"], 2)
        self.assertEqual(mt5.order_send.call_count, 2)
        first_request = mt5.order_send.call_args_list[0].args[0]
        second_request = mt5.order_send.call_args_list[1].args[0]
        self.assertEqual(first_request["type_filling"], 1)
        self.assertEqual(second_request["type_filling"], 0)
        self.assertNotEqual(first_request["type_filling"], second_request["type_filling"])
        self.assertEqual(self.log_trade.call_args_list[0].args[0]["status"], "RETRY")
        self.assertEqual(self.log_trade.call_args_list[1].args[0]["status"], "SENT")
        self.assertIn("INVALID_FILL", self.log_trade.call_args_list[0].args[0]["retcode_description"])
        self.assertEqual(self.log_decision.call_args_list[-1].args[0]["filling_mode"], "FOK")

    def test_repeated_unsupported_filling_mode_fails_without_crashing(self) -> None:
        with patch("execution.trade_executor.is_demo_account", return_value=True), patch(
            "execution.trade_executor.can_open_new_trade", return_value=(True, "ok")
        ), patch("execution.trade_executor.mt5") as mt5:
            mt5.ORDER_TYPE_BUY = 0
            mt5.ORDER_TYPE_SELL = 1
            mt5.TRADE_ACTION_DEAL = 1
            mt5.ORDER_TIME_GTC = 0
            mt5.ORDER_FILLING_IOC = 1
            mt5.ORDER_FILLING_FOK = 0
            mt5.ORDER_FILLING_RETURN = 2
            mt5.SYMBOL_FILLING_IOC = 2
            mt5.SYMBOL_FILLING_FOK = 1
            mt5.symbol_info.return_value = symbol_info(filling_mode=2)
            mt5.symbol_select.return_value = True
            mt5.order_send.side_effect = [
                SimpleNamespace(retcode=10030, order=0, comment="Unsupported filling mode"),
                SimpleNamespace(retcode=10030, order=0, comment="Unsupported filling mode"),
            ]

            result = trade_executor.place_demo_trade(valid_signal(), account_info=demo_account())

        self.assertFalse(result["success"])
        self.assertEqual(result["status"], "ORDER_SEND_FAILED")
        self.assertEqual(result["attempt_number"], 2)
        self.assertEqual(mt5.order_send.call_count, 2)
        self.assertEqual(self.log_trade.call_args_list[-1].args[0]["status"], "FAILED")
        self.assertEqual(self.log_decision.call_args_list[-1].args[0]["status"], "ORDER_SEND_FAILED")

    def test_retcode_descriptions_cover_common_failures(self) -> None:
        self.assertEqual(trade_executor.describe_mt5_retcode(10009), "TRADE_RETCODE_DONE")
        self.assertIn("Unsupported filling mode", trade_executor.describe_mt5_retcode(10030))
        self.assertIn("Invalid stops", trade_executor.describe_mt5_retcode(10016))

    def test_real_account_is_blocked(self) -> None:
        with patch("execution.trade_executor.is_demo_account", return_value=False), patch(
            "execution.trade_executor.mt5"
        ) as mt5:
            result = trade_executor.place_demo_trade(valid_signal(), account_info=demo_account())

        self.assertFalse(result["success"])
        self.assertEqual(result["status"], "BLOCKED_NOT_DEMO_ACCOUNT")
        self.assertIn("not demo", result["reason"])
        mt5.order_send.assert_not_called()

    def test_no_trade_signal_is_blocked(self) -> None:
        signal = valid_signal(direction="NO_TRADE")
        with patch("execution.trade_executor.mt5") as mt5:
            result = trade_executor.place_demo_trade(signal, account_info=demo_account())

        self.assertFalse(result["success"])
        self.assertEqual(result["status"], "BLOCKED_RR_INVALID")
        mt5.order_send.assert_not_called()
        self.notify.assert_not_called()

    def test_live_trading_enabled_blocks_order(self) -> None:
        with patch("execution.trade_executor.LIVE_TRADING_ENABLED", True), patch(
            "execution.trade_executor.mt5"
        ) as mt5:
            result = trade_executor.place_demo_trade(valid_signal(), account_info=demo_account())

        self.assertFalse(result["success"])
        self.assertEqual(result["status"], "BLOCKED_AUTO_TRADING_DISABLED")
        self.assertIn("LIVE_TRADING_ENABLED", result["reason"])
        mt5.order_send.assert_not_called()

    def test_duplicate_position_blocks_order(self) -> None:
        with patch("execution.trade_executor.is_demo_account", return_value=True), patch(
            "execution.trade_executor.can_open_new_trade", return_value=(False, "Duplicate open position exists for EURUSD.")
        ), patch("execution.trade_executor.mt5") as mt5:
            result = trade_executor.place_demo_trade(valid_signal(), account_info=demo_account())

        self.assertFalse(result["success"])
        self.assertEqual(result["status"], "BLOCKED_RR_INVALID")
        self.assertIn("Duplicate", result["reason"])
        mt5.order_send.assert_not_called()

    def test_observation_only_near_miss_blocks_order(self) -> None:
        signal = valid_signal()
        signal["observation_only"] = True
        with patch("execution.trade_executor.mt5") as mt5:
            result = trade_executor.place_demo_trade(signal, account_info=demo_account())

        self.assertFalse(result["success"])
        self.assertEqual(result["status"], "BLOCKED_INSIDE_ACCUMULATION")
        self.assertIn("Observation-only", result["reason"])
        mt5.order_send.assert_not_called()

    def test_missing_entry_sl_tp_uses_specific_decision_status(self) -> None:
        signal = valid_signal()
        signal["take_profit"] = None
        with patch("execution.trade_executor.mt5") as mt5:
            result = trade_executor.place_demo_trade(signal, account_info=demo_account())

        self.assertFalse(result["success"])
        self.assertEqual(result["status"], "BLOCKED_MISSING_ENTRY_SL_TP")
        mt5.order_send.assert_not_called()
        self.assertEqual(self.log_decision.call_args.args[0]["status"], "BLOCKED_MISSING_ENTRY_SL_TP")

    def test_xauusd_fixed_lot_never_exceeds_point_zero_one(self) -> None:
        signal = valid_signal()
        signal.update({"symbol": "XAUUSD", "entry": 2300.0, "stop_loss": 2299.0, "take_profit": 2302.0})
        with patch("execution.trade_executor.is_demo_account", return_value=True), patch(
            "execution.trade_executor.can_open_new_trade", return_value=(True, "ok")
        ), patch("execution.trade_executor.mt5") as mt5:
            mt5.ORDER_TYPE_BUY = 0
            mt5.ORDER_TYPE_SELL = 1
            mt5.TRADE_ACTION_DEAL = 1
            mt5.ORDER_TIME_GTC = 0
            mt5.ORDER_FILLING_IOC = 1
            mt5.symbol_info.return_value = symbol_info()
            mt5.symbol_select.return_value = True
            mt5.order_calc_margin.return_value = 5.0
            mt5.order_send.return_value = SimpleNamespace(retcode=10009, order=999, comment="done")

            result = trade_executor.place_demo_trade(signal, account_info=demo_account())

        self.assertTrue(result["success"])
        self.assertEqual(mt5.order_send.call_args.args[0]["volume"], 0.01)

    def test_margin_check_blocks_before_order_send(self) -> None:
        account = demo_account()
        account.margin_free = 1.0
        with patch("execution.trade_executor.is_demo_account", return_value=True), patch(
            "execution.trade_executor.can_open_new_trade", return_value=(True, "ok")
        ), patch("execution.trade_executor.mt5") as mt5:
            mt5.ORDER_TYPE_BUY = 0
            mt5.ORDER_TYPE_SELL = 1
            mt5.symbol_info.return_value = symbol_info()
            mt5.symbol_select.return_value = True
            mt5.order_calc_margin.return_value = 2.0

            result = trade_executor.place_demo_trade(valid_signal(), account_info=account)

        self.assertFalse(result["success"])
        self.assertEqual(result["status"], "BLOCKED_INSUFFICIENT_MARGIN")
        mt5.order_send.assert_not_called()
        self.assertEqual(self.log_decision.call_args.args[0]["status"], "BLOCKED_INSUFFICIENT_MARGIN")

    def test_no_money_retcode_logs_specific_status_and_does_not_retry_volume(self) -> None:
        with patch("execution.trade_executor.is_demo_account", return_value=True), patch(
            "execution.trade_executor.can_open_new_trade", return_value=(True, "ok")
        ), patch("execution.trade_executor.mt5") as mt5:
            mt5.ORDER_TYPE_BUY = 0
            mt5.ORDER_TYPE_SELL = 1
            mt5.TRADE_ACTION_DEAL = 1
            mt5.ORDER_TIME_GTC = 0
            mt5.ORDER_FILLING_IOC = 1
            mt5.ORDER_FILLING_FOK = 0
            mt5.ORDER_FILLING_RETURN = 2
            mt5.symbol_info.return_value = symbol_info()
            mt5.symbol_select.return_value = True
            mt5.order_calc_margin.return_value = 1.0
            mt5.order_send.return_value = SimpleNamespace(retcode=10019, order=0, comment="No money")

            result = trade_executor.place_demo_trade(valid_signal(), account_info=demo_account())

        self.assertFalse(result["success"])
        self.assertEqual(result["status"], "ORDER_SEND_FAILED_NO_MONEY")
        mt5.order_send.assert_called_once()
        self.assertEqual(mt5.order_send.call_args.args[0]["volume"], 0.01)
        self.assertEqual(self.log_decision.call_args_list[-1].args[0]["status"], "ORDER_SEND_FAILED_NO_MONEY")

    def test_live_trade_requires_live_flag_and_confirmation(self) -> None:
        with patch("execution.trade_executor.mt5") as mt5:
            result = trade_executor.place_live_trade(valid_signal(), account_info=demo_account())

        self.assertFalse(result["success"])
        self.assertEqual(result["status"], "BLOCKED_AUTO_TRADING_DISABLED")
        mt5.order_send.assert_not_called()

    def test_live_trade_refuses_demo_account_even_when_armed(self) -> None:
        with patch("execution.trade_executor.LIVE_TRADING_ENABLED", True), patch(
            "execution.trade_executor.REAL_ACCOUNT_CONFIRMATION", "I_ACCEPT_REAL_TRADING_RISK"
        ), patch("execution.trade_executor.mt5") as mt5:
            result = trade_executor.place_live_trade(valid_signal(), account_info=demo_account())

        self.assertFalse(result["success"])
        self.assertEqual(result["status"], "BLOCKED_NOT_REAL_ACCOUNT")
        mt5.order_send.assert_not_called()

    def test_live_trade_sends_order_for_armed_real_account(self) -> None:
        account = SimpleNamespace(
            login=123456,
            balance=100.0,
            equity=100.0,
            margin_free=100.0,
            trade_mode=1,
            server="RealBroker-Live",
        )
        with patch("execution.trade_executor.LIVE_TRADING_ENABLED", True), patch(
            "execution.trade_executor.REAL_ACCOUNT_CONFIRMATION", "I_ACCEPT_REAL_TRADING_RISK"
        ), patch("execution.trade_executor.can_place_order", return_value=True), patch(
            "execution.trade_executor.can_open_new_trade", return_value=(True, "ok")
        ), patch("execution.trade_executor.mt5") as mt5:
            mt5.ORDER_TYPE_BUY = 0
            mt5.ORDER_TYPE_SELL = 1
            mt5.TRADE_ACTION_DEAL = 1
            mt5.ORDER_TIME_GTC = 0
            mt5.ORDER_FILLING_IOC = 1
            mt5.symbol_info.return_value = symbol_info()
            mt5.symbol_select.return_value = True
            mt5.order_calc_margin.return_value = 1.0
            mt5.order_send.return_value = SimpleNamespace(retcode=10009, order=1001, comment="done")

            result = trade_executor.place_live_trade(valid_signal(), account_info=account)

        self.assertTrue(result["success"])
        self.assertEqual(result["status"], "ORDER_SEND_SUCCESS")
        self.assertEqual(mt5.order_send.call_args.args[0]["comment"], "PO3_IFVG_LIVE")


if __name__ == "__main__":
    unittest.main()
