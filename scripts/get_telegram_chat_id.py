"""Print Telegram chat IDs that recently messaged your bot.

Before running:
1. Add TELEGRAM_BOT_TOKEN to .env.
2. Open Telegram and send any message to your bot.
3. Run: python scripts/get_telegram_chat_id.py
"""

from __future__ import annotations

import json
import os
from urllib import request

from dotenv import load_dotenv


load_dotenv()


def main() -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        print("TELEGRAM_BOT_TOKEN is missing in .env.")
        return

    url = f"https://api.telegram.org/bot{token}/getUpdates"
    try:
        with request.urlopen(url, timeout=10) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception as error:
        print(f"Could not fetch Telegram updates: {error}")
        return

    results = payload.get("result", [])
    if not results:
        print("No Telegram updates found. Send a message to your bot, then run this again.")
        return

    seen = set()
    for update in results:
        message = update.get("message") or update.get("channel_post") or {}
        chat = message.get("chat", {})
        chat_id = chat.get("id")
        if chat_id in seen or chat_id is None:
            continue
        seen.add(chat_id)
        name = " ".join(str(chat.get(part, "")).strip() for part in ["first_name", "last_name"]).strip()
        title = chat.get("title") or name or chat.get("username") or "Unknown"
        print(f"TELEGRAM_CHAT_ID={chat_id}  # {title}")


if __name__ == "__main__":
    main()
