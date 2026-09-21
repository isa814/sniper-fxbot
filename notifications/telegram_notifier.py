"""Telegram notifications for Forex Bot V1.

Secrets are read from .env through config/settings.py. Do not hard-code bot
tokens or chat IDs in source files.
"""

from __future__ import annotations

import json
from typing import Any
from urllib import request

from config.settings import BOT_MODE, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, TELEGRAM_NOTIFICATIONS_ENABLED


def telegram_is_configured() -> bool:
    """Return True only when Telegram alerts have everything needed."""
    return bool(TELEGRAM_NOTIFICATIONS_ENABLED and TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID)


def send_telegram_message(message: str) -> bool:
    """Send a plain Telegram message. Fail safely if Telegram is not configured."""
    if not telegram_is_configured():
        return False

    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": message,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    data = json.dumps(payload).encode("utf-8")
    telegram_request = request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with request.urlopen(telegram_request, timeout=10) as response:
            return 200 <= response.status < 300
    except Exception as error:
        print(f"Telegram notification failed: {error}")
        return False


def _signal_reasons(signal: dict[str, Any]) -> str:
    reasons = signal.get("reasons", [])
    if isinstance(reasons, list):
        return " | ".join(str(reason) for reason in reasons)
    return str(reasons or signal.get("reason_for_entry") or signal.get("rejection_reason") or "")


def format_trade_alert(
    signal: dict[str, Any],
    *,
    status: str,
    reason: str = "",
    volume: Any = "",
    risk_to_reward: Any = "",
) -> str:
    """Build the standard Telegram trade alert message."""
    reason_text = reason or _signal_reasons(signal)
    message = "\n".join(
        [
            "🚨 SNIPER BOT TRADE SIGNAL",
            "",
            f"Symbol/Pair: {signal.get('symbol')}",
            f"Direction: {signal.get('direction')}",
            f"Entry: {signal.get('entry')}",
            f"SL: {signal.get('stop_loss')}",
            f"TP: {signal.get('take_profit')}",
            f"TP1: {signal.get('tp1', '')}",
            f"TP2: {signal.get('tp2', '')}",
            f"Lot Size: {volume}",
            f"Risk-to-Reward: {risk_to_reward}",
            "Strategy: PO3+iFVG",
            f"Mode: {BOT_MODE}",
            f"Status: {status}",
            f"Reason: {reason_text}",
        ]
    )
    return send_telegram_message(message)


def notify_trade_alert(
    signal: dict[str, Any],
    *,
    status: str,
    reason: str = "",
    volume: Any = "",
    risk_to_reward: Any = "",
) -> bool:
    """Send a trade-related Telegram alert for valid signal decisions only."""
    if signal.get("direction") not in {"BUY", "SELL"}:
        return False
    return format_trade_alert(
        signal,
        status=status,
        reason=reason,
        volume=volume,
        risk_to_reward=risk_to_reward,
    )


def notify_demo_order_sent(signal: dict[str, Any], result: dict[str, Any]) -> bool:
    """Backward-compatible success notification wrapper."""
    return notify_trade_alert(
        signal,
        status="ORDER_SEND_SUCCESS",
        reason="Demo order sent successfully",
        volume=result.get("volume", ""),
        risk_to_reward=result.get("risk_to_reward", signal.get("risk_to_reward", "")),
    )


def notify_bot_error(error: Exception | str) -> bool:
    """Notify only when the bot itself errors, not on normal no-trade scans."""
    return send_telegram_message(f"SNIPER BOT ERROR\n\nMode: {BOT_MODE}\nError: {error}")
