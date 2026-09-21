"""Final V1 safety checks for demo and live trading.

This module is intentionally conservative. It does not place orders; it only
answers whether a trading action should be allowed.
"""

from __future__ import annotations

from typing import Any

import MetaTrader5 as mt5

from config.settings import (
    DEMO_AUTO_TRADING_ENABLED,
    LIVE_TRADING_ENABLED,
    REAL_ACCOUNT_CONFIRMATION,
)


REAL_TRADING_CONFIRMATION_TEXT = "I_ACCEPT_REAL_TRADING_RISK"


def is_demo_account(account_info: Any) -> bool:
    """Return True when the connected account appears to be a demo account."""
    if account_info is None:
        return False

    trade_mode = getattr(account_info, "trade_mode", None)
    if trade_mode == getattr(mt5, "ACCOUNT_TRADE_MODE_DEMO", None):
        return True

    server = str(getattr(account_info, "server", "")).lower()
    return "demo" in server


def get_safety_status(account_info: Any) -> dict[str, Any]:
    """Return a human-readable safety decision for the current account."""
    demo_account = is_demo_account(account_info)
    live_confirmation_ok = REAL_ACCOUNT_CONFIRMATION == REAL_TRADING_CONFIRMATION_TEXT

    if demo_account:
        demo_allowed = DEMO_AUTO_TRADING_ENABLED
        live_allowed = False
        reason = "Demo account detected. Demo automation is allowed only if DEMO_AUTO_TRADING_ENABLED is True."
    else:
        demo_allowed = False
        live_allowed = LIVE_TRADING_ENABLED and live_confirmation_ok
        if live_allowed:
            reason = "Real account detected with explicit live-trading confirmation."
        else:
            reason = "Real account detected. Trading is blocked unless live trading and confirmation are both enabled."

    return {
        "is_demo_account": demo_account,
        "demo_auto_trading_enabled": DEMO_AUTO_TRADING_ENABLED,
        "live_trading_enabled": LIVE_TRADING_ENABLED,
        "real_account_confirmation_ok": live_confirmation_ok,
        "demo_trading_allowed": demo_allowed,
        "live_trading_allowed": live_allowed,
        "trading_allowed": demo_allowed or live_allowed,
        "reason": reason,
    }


def print_safety_status(account_info: Any) -> dict[str, Any]:
    """Print the safety gate result and return it for callers that need it."""
    status = get_safety_status(account_info)
    print("\nFinal safety layer:")
    print(f"Demo account detected: {status['is_demo_account']}")
    print(f"Demo auto trading enabled: {status['demo_auto_trading_enabled']}")
    print(f"Live trading enabled: {status['live_trading_enabled']}")
    print(f"Real account confirmation OK: {status['real_account_confirmation_ok']}")
    print(f"Demo trading allowed: {status['demo_trading_allowed']}")
    print(f"Live trading allowed: {status['live_trading_allowed']}")
    print(f"Safety decision: {status['reason']}")
    return status


def can_place_order(account_info: Any, live_order: bool = False) -> bool:
    """Gate any future order placement behind V1 safety checks."""
    status = get_safety_status(account_info)
    if live_order:
        return bool(status["live_trading_allowed"])
    return bool(status["demo_trading_allowed"])


def can_run_demo_auto(account_info: Any) -> bool:
    """Return True only when DEMO_AUTO can safely run on a demo account."""
    status = get_safety_status(account_info)
    return bool(status["is_demo_account"] and status["demo_trading_allowed"])
