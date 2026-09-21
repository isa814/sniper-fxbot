"""Manual Telegram notification smoke test.

Run from the project root after setting TELEGRAM_BOT_TOKEN and
TELEGRAM_CHAT_ID in .env.
"""

from __future__ import annotations

from notifications.telegram_notifier import send_telegram_message, telegram_is_configured


def main() -> None:
    if not telegram_is_configured():
        print("Telegram is not configured. Check TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in .env.")
        return

    sent = send_telegram_message("SNIPER BOT TELEGRAM TEST\n\nDesktop master copy is configured.")
    if sent:
        print("Telegram test message sent successfully.")
    else:
        print("Telegram test message failed. Check the bot token, chat ID, and network connection.")


if __name__ == "__main__":
    main()
