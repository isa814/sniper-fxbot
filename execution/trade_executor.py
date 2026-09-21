"""MT5 order execution for Forex Bot.

Demo and live execution are intentionally exposed as separate entry points.
Live orders require explicit real-account confirmation before order_send().
"""

from __future__ import annotations

import math
from typing import Any

import MetaTrader5 as mt5

from config.settings import (
    ACCOUNT_MODE,
    AUTO_TRADING_ENABLED,
    BOT_MODE,
    DEMO_AUTO_TRADING_ENABLED,
    FIXED_LOT_SIZE,
    FORCE_FIXED_LOT_SIZE,
    LIVE_TRADING_ENABLED,
    MAGIC_NUMBER,
    MAX_LOT_SIZE,
    MAX_LOT_SIZE_BY_SYMBOL,
    MIN_LOT_SIZE,
    MIN_TRADE_SCORE,
    ORDER_DEVIATION,
    PO3_MIN_RISK_REWARD_RATIO,
    PO3_OBSERVATION_MODE,
    REAL_ACCOUNT_CONFIRMATION,
    RISK_PERCENT_PER_TRADE,
    SYMBOLS,
)
from execution.order_manager import can_open_new_trade
from execution.safety_layer import REAL_TRADING_CONFIRMATION_TEXT, can_place_order, is_demo_account
from logs.bot_logger import log_demo_execution_decision, log_safety_block, log_trade_execution
from logs.po3_diagnostics import refresh_po3_daily_summary
from notifications.telegram_notifier import notify_trade_alert
from risk.risk_manager import calculate_risk_amount


DEMO_ORDER_COMMENT = "PO3_IFVG_DEMO"
LIVE_ORDER_COMMENT = "PO3_IFVG_LIVE"
SUCCESS_RETCODES = {
    getattr(mt5, "TRADE_RETCODE_DONE", 10009),
    getattr(mt5, "TRADE_RETCODE_PLACED", 10008),
}
INVALID_FILL_RETCODE = 10030
NO_MONEY_RETCODE = 10019


def _mt5_constant(name: str, default: int) -> int:
    """Return an integer MT5 constant, including when MT5 is mocked in tests."""
    value = getattr(mt5, name, default)
    return value if isinstance(value, int) else default


def _safe_filling_modes() -> list[int]:
    """Return unique order filling modes in the preferred retry order."""
    modes = [
        _mt5_constant("ORDER_FILLING_IOC", 1),
        _mt5_constant("ORDER_FILLING_FOK", 0),
        _mt5_constant("ORDER_FILLING_RETURN", 2),
    ]
    return list(dict.fromkeys(modes))


def _filling_mode_name(mode: int | None) -> str:
    names = {
        _mt5_constant("ORDER_FILLING_IOC", 1): "IOC",
        _mt5_constant("ORDER_FILLING_FOK", 0): "FOK",
        _mt5_constant("ORDER_FILLING_RETURN", 2): "RETURN",
    }
    return names.get(mode, f"UNKNOWN({mode})")


def get_supported_filling_mode(symbol: str) -> int:
    """Choose the first broker-advertised filling mode, preferring IOC.

    MT5 exposes symbol filling support as SYMBOL_FILLING bit flags, which are
    different from ORDER_FILLING request values. If the broker does not expose
    usable flags, IOC is the conservative first attempt and retry handles any
    broker disagreement.
    """
    symbol_info = mt5.symbol_info(symbol)
    if symbol_info is None:
        return _mt5_constant("ORDER_FILLING_IOC", 1)

    advertised = getattr(symbol_info, "filling_mode", None)
    if isinstance(advertised, int):
        symbol_ioc = _mt5_constant("SYMBOL_FILLING_IOC", 2)
        symbol_fok = _mt5_constant("SYMBOL_FILLING_FOK", 1)
        symbol_return = _mt5_constant("SYMBOL_FILLING_RETURN", 0)
        if advertised & symbol_ioc:
            return _mt5_constant("ORDER_FILLING_IOC", 1)
        if advertised & symbol_fok:
            return _mt5_constant("ORDER_FILLING_FOK", 0)
        if symbol_return and advertised & symbol_return:
            return _mt5_constant("ORDER_FILLING_RETURN", 2)

    return _mt5_constant("ORDER_FILLING_IOC", 1)


def describe_mt5_retcode(retcode: int | None) -> str:
    """Return a beginner-friendly description for common MT5 trade retcodes."""
    descriptions = {
        10009: "TRADE_RETCODE_DONE",
        10008: "TRADE_RETCODE_PLACED",
        10030: "TRADE_RETCODE_INVALID_FILL / Unsupported filling mode",
        10016: "TRADE_RETCODE_INVALID_STOPS / Invalid stops",
        10019: "TRADE_RETCODE_NO_MONEY / No money",
        10027: "TRADE_RETCODE_CLIENT_DISABLES_AT / Auto trading disabled",
        10013: "TRADE_RETCODE_INVALID / Invalid request",
    }
    return descriptions.get(retcode, f"UNKNOWN_RETCODE_{retcode}")


def _score(signal: dict[str, Any]) -> float:
    """Read either score field used by the bot."""
    return float(signal.get("score") or signal.get("confidence_score") or 0)


def _reasons(signal: dict[str, Any]) -> str:
    reasons = signal.get("reasons", [])
    if isinstance(reasons, list):
        return " | ".join(str(reason) for reason in reasons)
    return str(reasons or signal.get("reason_for_entry") or "")


def _risk_to_reward(signal: dict[str, Any]) -> float:
    """Read or derive the signal's risk-to-reward ratio."""
    explicit_rr = signal.get("risk_to_reward")
    if explicit_rr is not None:
        try:
            return float(explicit_rr)
        except (TypeError, ValueError):
            return 0.0

    try:
        entry = float(signal["entry"])
        stop_loss = float(signal["stop_loss"])
        take_profit = float(signal["take_profit"])
    except (KeyError, TypeError, ValueError):
        return 0.0

    risk = abs(entry - stop_loss)
    reward = abs(take_profit - entry)
    if risk <= 0:
        return 0.0
    return reward / risk


def _decision_row(
    signal: dict[str, Any],
    *,
    status: str,
    reason: str = "",
    volume: Any = "",
    filling_mode: str = "",
    retcode: Any = "",
    retcode_description: str = "",
    broker_comment: str = "",
    order_id: Any = "",
    risk_to_reward: Any = "",
) -> dict[str, Any]:
    rr = risk_to_reward if risk_to_reward != "" else signal.get("risk_to_reward", "")
    return {
        "bot_mode": BOT_MODE,
        "account_mode": ACCOUNT_MODE,
        "symbol": signal.get("symbol", ""),
        "direction": signal.get("direction", ""),
        "volume": volume,
        "entry": signal.get("entry", ""),
        "stop_loss": signal.get("stop_loss", ""),
        "take_profit": signal.get("take_profit", ""),
        "tp1": signal.get("tp1", ""),
        "tp2": signal.get("tp2", ""),
        "score": _score(signal),
        "risk_to_reward": rr,
        "status": status,
        "reason": reason,
        "filling_mode": filling_mode,
        "retcode": retcode,
        "retcode_description": retcode_description,
        "broker_comment": broker_comment,
        "order_id": order_id,
    }


def _log_decision(
    signal: dict[str, Any],
    *,
    status: str,
    reason: str = "",
    volume: Any = "",
    filling_mode: str = "",
    retcode: Any = "",
    retcode_description: str = "",
    broker_comment: str = "",
    order_id: Any = "",
    risk_to_reward: Any = "",
    notify: bool = False,
) -> None:
    log_demo_execution_decision(
        _decision_row(
            signal,
            status=status,
            reason=reason,
            volume=volume,
            filling_mode=filling_mode,
            retcode=retcode,
            retcode_description=retcode_description,
            broker_comment=broker_comment,
            order_id=order_id,
            risk_to_reward=risk_to_reward,
        )
    )
    if notify:
        notify_trade_alert(
            signal,
            status=status,
            reason=reason,
            volume=volume,
            risk_to_reward=risk_to_reward if risk_to_reward != "" else signal.get("risk_to_reward", ""),
        )


def _block(signal: dict[str, Any], reason: str, status: str = "BLOCKED_RR_INVALID") -> dict[str, Any]:
    """Return and log a blocked execution decision."""
    symbol = signal.get("symbol", "")
    direction = signal.get("direction", "")
    score = _score(signal)
    print(f"Trade blocked: {reason}")
    log_safety_block(
        {
            "symbol": symbol,
            "reason": reason,
            "signal_direction": direction,
            "score": score,
            "account_mode": ACCOUNT_MODE,
            "live_trading_enabled": LIVE_TRADING_ENABLED,
        }
    )
    log_trade_execution(
        {
            "symbol": symbol,
            "direction": direction,
            "volume": "",
            "entry": signal.get("entry", ""),
            "stop_loss": signal.get("stop_loss", ""),
            "take_profit": signal.get("take_profit", ""),
            "score": score,
            "risk_level": signal.get("risk_level", ""),
            "status": "BLOCKED",
            "retcode": "",
            "order_id": "",
            "comment": reason,
            "reasons": _reasons(signal),
        }
    )
    _log_decision(signal, status=status, reason=reason, notify=direction in {"BUY", "SELL"})
    return {"success": False, "status": status, "reason": reason, "retcode": None, "order_id": None}


def _normalize_volume(raw_volume: float, symbol: str, symbol_info: Any) -> float:
    """Clamp lot size to V1 safety caps and broker volume settings."""
    broker_min = float(getattr(symbol_info, "volume_min", MIN_LOT_SIZE) or MIN_LOT_SIZE)
    broker_max = float(getattr(symbol_info, "volume_max", broker_min) or broker_min)
    volume_step = float(getattr(symbol_info, "volume_step", MIN_LOT_SIZE) or MIN_LOT_SIZE)
    symbol_max = float(MAX_LOT_SIZE_BY_SYMBOL.get(str(symbol).upper(), MAX_LOT_SIZE))

    volume_min = max(float(MIN_LOT_SIZE), broker_min)
    volume_max = min(float(MAX_LOT_SIZE), symbol_max, broker_max)
    if volume_min > volume_max:
        return 0.0

    target = max(volume_min, min(volume_max, float(raw_volume)))
    stepped = math.floor(target / volume_step) * volume_step
    if stepped < volume_min:
        stepped = volume_min
    clamped = max(volume_min, min(volume_max, stepped))
    decimals = max(0, len(str(volume_step).split(".")[-1].rstrip("0")))
    return round(clamped, decimals)


def _calculate_volume(symbol: str, entry: float, stop_loss: float, symbol_info: Any, account_info: Any) -> float:
    """Calculate demo lot size from account risk and stop distance."""
    if FORCE_FIXED_LOT_SIZE:
        return _normalize_volume(FIXED_LOT_SIZE, symbol, symbol_info)

    balance = float(getattr(account_info, "balance", 0) or 0)
    risk_amount = calculate_risk_amount(balance, RISK_PERCENT_PER_TRADE)
    price_risk = abs(float(entry) - float(stop_loss))
    tick_size = float(getattr(symbol_info, "trade_tick_size", 0) or getattr(symbol_info, "point", 0) or 0)
    tick_value = float(getattr(symbol_info, "trade_tick_value", 0) or 1)

    if balance <= 0 or risk_amount <= 0 or price_risk <= 0 or tick_size <= 0 or tick_value <= 0:
        return 0.0

    risk_per_lot = (price_risk / tick_size) * tick_value
    if risk_per_lot <= 0:
        return 0.0
    return _normalize_volume(risk_amount / risk_per_lot, symbol, symbol_info)


def _has_sufficient_margin(symbol: str, order_type: int, volume: float, price: float, account_info: Any) -> tuple[bool, str, float | None]:
    """Check free margin before order_send when MT5 can calculate it."""
    margin_calculator = getattr(mt5, "order_calc_margin", None)
    if not callable(margin_calculator):
        return True, "Margin calculator unavailable; allowing MT5 to validate.", None

    required_margin = margin_calculator(order_type, symbol, volume, price)
    if required_margin is None:
        return True, "MT5 did not return required margin; allowing order_send to validate.", None
    if not isinstance(required_margin, (int, float)):
        return True, "MT5 returned an unreadable margin value; allowing order_send to validate.", None

    margin_free = getattr(account_info, "margin_free", None)
    if margin_free is None:
        margin_free = getattr(account_info, "equity", None)
    if margin_free is None:
        margin_free = getattr(account_info, "balance", 0)

    if float(required_margin) > float(margin_free or 0):
        return False, f"Insufficient margin. Required: {required_margin}, free: {margin_free}.", float(required_margin)
    return True, f"Required margin {required_margin} is within free margin {margin_free}.", float(required_margin)


def _place_mt5_trade(signal: dict[str, Any], account_info: Any | None, *, live_order: bool) -> dict[str, Any]:
    """Send one MT5 order after mode-specific safety gates pass."""
    direction = signal.get("direction")
    symbol = signal.get("symbol")
    score = _score(signal)
    order_label = "live" if live_order else "demo"
    order_comment = LIVE_ORDER_COMMENT if live_order else DEMO_ORDER_COMMENT

    if live_order:
        if not LIVE_TRADING_ENABLED:
            return _block(signal, "LIVE_TRADING_ENABLED is False.", "BLOCKED_AUTO_TRADING_DISABLED")
        if REAL_ACCOUNT_CONFIRMATION != REAL_TRADING_CONFIRMATION_TEXT:
            return _block(
                signal,
                "REAL_ACCOUNT_CONFIRMATION is missing or invalid.",
                "BLOCKED_REAL_CONFIRMATION_MISSING",
            )
    elif LIVE_TRADING_ENABLED:
        return _block(signal, "LIVE_TRADING_ENABLED is True. V1 blocks live orders.", "BLOCKED_AUTO_TRADING_DISABLED")
    if not live_order and not DEMO_AUTO_TRADING_ENABLED:
        return _block(signal, "DEMO_AUTO_TRADING_ENABLED is False.", "BLOCKED_AUTO_TRADING_DISABLED")
    if not AUTO_TRADING_ENABLED:
        return _block(signal, "AUTO_TRADING_ENABLED is False.", "BLOCKED_AUTO_TRADING_DISABLED")
    if PO3_OBSERVATION_MODE and signal.get("observation_only"):
        return _block(signal, "Observation-only PO3 near-miss signals cannot execute trades.", "BLOCKED_INSIDE_ACCUMULATION")
    if direction not in {"BUY", "SELL"}:
        return _block(signal, "No valid BUY/SELL signal.", "BLOCKED_RR_INVALID")
    if score < MIN_TRADE_SCORE:
        return _block(signal, f"Signal score below minimum: {score} < {MIN_TRADE_SCORE}.", "BLOCKED_RR_INVALID")
    if signal.get("risk_level") == "HIGH":
        return _block(signal, "Signal risk level is HIGH.", "BLOCKED_RR_INVALID")
    if symbol not in SYMBOLS:
        return _block(signal, f"Symbol is not allowed: {symbol}.", "BLOCKED_RR_INVALID")
    if signal.get("entry") is None or signal.get("stop_loss") is None or signal.get("take_profit") is None:
        return _block(signal, "Signal is missing entry, stop_loss, or take_profit.", "BLOCKED_MISSING_ENTRY_SL_TP")

    risk_to_reward = _risk_to_reward(signal)
    if risk_to_reward < PO3_MIN_RISK_REWARD_RATIO:
        return _block(
            signal,
            f"Risk-to-reward is below minimum: {risk_to_reward:.2f} < {PO3_MIN_RISK_REWARD_RATIO}.",
            "BLOCKED_RR_INVALID",
        )

    account_info = account_info or mt5.account_info()
    if live_order and is_demo_account(account_info):
        return _block(signal, "Connected MT5 account is demo. Live trading requires a real account.", "BLOCKED_NOT_REAL_ACCOUNT")
    if not live_order and not is_demo_account(account_info):
        return _block(signal, "Connected MT5 account is not demo. Trading blocked.", "BLOCKED_NOT_DEMO_ACCOUNT")
    if not can_place_order(account_info, live_order=live_order):
        return _block(signal, f"Safety layer blocked {order_label} trading.", "BLOCKED_SAFETY_LAYER")

    can_open, slot_reason = can_open_new_trade(symbol)
    if not can_open:
        return _block(signal, slot_reason, "BLOCKED_RR_INVALID")

    symbol_info = mt5.symbol_info(symbol)
    if symbol_info is None:
        return _block(signal, f"MT5 symbol not found: {symbol}.", "BLOCKED_RR_INVALID")
    if not mt5.symbol_select(symbol, True):
        return _block(signal, f"Could not enable symbol in Market Watch: {symbol}.", "BLOCKED_RR_INVALID")

    entry = float(signal["entry"])
    stop_loss = float(signal["stop_loss"])
    take_profit = float(signal["take_profit"])
    volume = _calculate_volume(symbol, entry, stop_loss, symbol_info, account_info)
    if volume <= 0:
        return _block(signal, "Could not calculate a valid lot size within V1 safety caps.", "BLOCKED_RR_INVALID")

    order_type = mt5.ORDER_TYPE_BUY if direction == "BUY" else mt5.ORDER_TYPE_SELL
    margin_ok, margin_reason, required_margin = _has_sufficient_margin(symbol, order_type, volume, entry, account_info)
    if not margin_ok:
        _log_decision(
            signal,
            status="BLOCKED_INSUFFICIENT_MARGIN",
            reason=margin_reason,
            volume=volume,
            risk_to_reward=f"{risk_to_reward:.2f}",
            notify=True,
        )
        return {
            "success": False,
            "status": "BLOCKED_INSUFFICIENT_MARGIN",
            "reason": margin_reason,
            "retcode": None,
            "order_id": None,
            "volume": volume,
            "required_margin": required_margin,
        }

    _log_decision(
        signal,
        status="SENT_TO_EXECUTOR",
        reason=margin_reason,
        volume=volume,
        risk_to_reward=f"{risk_to_reward:.2f}",
        notify=True,
    )
    base_request = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": symbol,
        "volume": volume,
        "type": order_type,
        "price": entry,
        "sl": stop_loss,
        "tp": take_profit,
        "deviation": ORDER_DEVIATION,
        "magic": MAGIC_NUMBER,
        "comment": order_comment,
        "type_time": mt5.ORDER_TIME_GTC,
    }

    initial_filling_mode = get_supported_filling_mode(symbol)
    filling_modes = [initial_filling_mode] + [
        mode for mode in _safe_filling_modes() if mode != initial_filling_mode
    ]
    result = None
    retcode = None
    order_id = ""
    result_comment = ""
    success = False
    attempt_number = 0
    attempted_filling_mode = initial_filling_mode

    # Retry exactly once, and only when the broker rejects the filling mode.
    for attempt_number, attempted_filling_mode in enumerate(filling_modes[:2], start=1):
        request = {**base_request, "type_filling": attempted_filling_mode}
        try:
            result = mt5.order_send(request)
            retcode = getattr(result, "retcode", None)
            order_id = getattr(result, "order", "") or getattr(result, "deal", "")
            result_comment = getattr(result, "comment", "") or ""
        except Exception as error:
            result = None
            retcode = None
            order_id = ""
            result_comment = f"order_send exception: {error}"

        success = retcode in SUCCESS_RETCODES
        no_money = retcode == NO_MONEY_RETCODE
        will_retry = (
            retcode == INVALID_FILL_RETCODE
            and not no_money
            and attempt_number == 1
            and len(filling_modes) > 1
        )
        status = "SENT" if success else ("RETRY" if will_retry else "FAILED")
        retcode_description = describe_mt5_retcode(retcode)
        filling_mode_name = _filling_mode_name(attempted_filling_mode)

        print(
            f"MT5 {order_label} order attempt {attempt_number}: filling={filling_mode_name}, "
            f"retcode={retcode}, description={retcode_description}, "
            f"order={order_id}, comment={result_comment}"
        )
        log_trade_execution(
            {
                "symbol": symbol,
                "direction": direction,
                "volume": volume,
                "entry": entry,
                "stop_loss": stop_loss,
                "take_profit": take_profit,
                "score": score,
                "risk_level": signal.get("risk_level", ""),
                "status": status,
                "filling_mode": filling_mode_name,
                "attempt_number": attempt_number,
                "retcode": retcode,
                "retcode_description": retcode_description,
                "broker_comment": result_comment,
                "order_id": order_id,
                "comment": f"{order_comment} {MAGIC_NUMBER}",
                "reasons": _reasons(signal),
            }
        )
        decision_status = (
            "ORDER_SEND_SUCCESS"
            if success
            else ("ORDER_SEND_FAILED_NO_MONEY" if no_money else "ORDER_SEND_FAILED")
        )
        if success or not will_retry:
            _log_decision(
                signal,
                status=decision_status,
                reason=result_comment or retcode_description,
                volume=volume,
                filling_mode=filling_mode_name,
                retcode=retcode,
                retcode_description=retcode_description,
                broker_comment=result_comment,
                order_id=order_id,
                risk_to_reward=f"{risk_to_reward:.2f}",
                notify=True,
            )

        if success or not will_retry:
            break

    if success:
        try:
            refresh_po3_daily_summary()
        except Exception as error:
            print(f"Warning: Could not refresh PO3 daily summary: {error}")
        return {
            "success": True,
            "status": "ORDER_SEND_SUCCESS",
            "reason": f"{order_label.title()} order sent successfully",
            "retcode": retcode,
            "order_id": order_id,
            "volume": volume,
            "filling_mode": _filling_mode_name(attempted_filling_mode),
            "attempt_number": attempt_number,
            "risk_to_reward": risk_to_reward,
        }
    final_status = "ORDER_SEND_FAILED_NO_MONEY" if retcode == NO_MONEY_RETCODE else "ORDER_SEND_FAILED"
    return {
        "success": False,
        "status": final_status,
        "reason": f"{order_label.title()} order failed: MT5 retcode {retcode}",
        "retcode": retcode,
        "retcode_description": describe_mt5_retcode(retcode),
        "order_id": order_id,
        "volume": volume,
        "filling_mode": _filling_mode_name(attempted_filling_mode),
        "attempt_number": attempt_number,
        "risk_to_reward": risk_to_reward,
    }


def place_demo_trade(signal: dict[str, Any], account_info: Any | None = None) -> dict[str, Any]:
    """Send one MT5 demo order for a valid PO3+iFVG signal."""
    return _place_mt5_trade(signal, account_info, live_order=False)


def place_live_trade(signal: dict[str, Any], account_info: Any | None = None) -> dict[str, Any]:
    """Send one MT5 live order only after explicit real-money safety gates."""
    return _place_mt5_trade(signal, account_info, live_order=True)
