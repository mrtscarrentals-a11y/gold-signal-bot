"""Telegram alerts. Needs two secrets: TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID.
If they are missing the bot simply skips alerts.

    python -m bot.notify "test message"
"""
import os
import sys

import requests


def send(text: str) -> bool:
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat:
        print("Telegram not configured, skipping alert")
        return False
    try:
        r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                          data={"chat_id": chat, "text": text}, timeout=15)
        ok = r.ok and r.json().get("ok", False)
        if not ok:
            print("Telegram error:", r.status_code, r.text[:200])
        return ok
    except Exception as e:  # never let an alert problem break the signal run
        print("Telegram failed:", type(e).__name__)
        return False


def new_signal_text(s: dict) -> str:
    icon = "🟢" if s["direction"] == "BUY" else "🔴"
    reasons = "\n".join("• " + r for r in s.get("reasons", [])[:4])
    return (f"{icon} {s['direction']} XAUUSD (DEMO)\n"
            f"Strategy: {s.get('strategy', '')}\n"
            f"Entry (near): {s['entry']}\n"
            f"Stop loss: {s['sl']}\n"
            f"Take profit: {s['tp']}\n"
            f"Lot size: {s['lot']} (risk ${s['risk_usd']})\n"
            f"Confidence: {s['confidence']}/100\n\n{reasons}\n\n"
            "Check your broker's live price before entering.")


def closed_text(s: dict) -> str:
    icon = {"tp": "✅", "sl": "❌"}.get(s["status"], "⏱")
    word = {"tp": "Take profit hit", "sl": "Stop loss hit", "expired": "Closed after 8 hours"}[s["status"]]
    return f"{icon} {word}: {s['direction']} from {s['entry']} ended at {s['exit']} ({s['r']:+.2f}R)"


if __name__ == "__main__":
    send(" ".join(sys.argv[1:]) or "Test alert from gold-signal-bot")
