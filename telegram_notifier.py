"""
Telegram notification helper for Trader Diary.
Uses the same bot token / chat ID as kiteHelpers.
"""

import os
import logging
import requests
from dotenv import load_dotenv

ENV_PATH = os.path.join(os.path.dirname(__file__), "..", "kiteHelpers", ".env")
load_dotenv(ENV_PATH)

BOT_TOKEN = os.getenv("TELEGRAM_TOKEN", "")
CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")

logger = logging.getLogger(__name__)


def send(text: str, parse_mode: str = "HTML") -> bool:
    if not BOT_TOKEN or not CHAT_ID:
        logger.warning("Telegram credentials not configured.")
        return False
    try:
        for chunk in [text[i:i + 4000] for i in range(0, len(text), 4000)]:
            resp = requests.post(
                f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
                json={"chat_id": CHAT_ID, "text": chunk, "parse_mode": parse_mode},
                timeout=10,
            )
            if not resp.ok:
                logger.error(f"Telegram send failed: {resp.text}")
        return True
    except Exception as e:
        logger.error(f"Telegram send error: {e}")
        return False


def notify_trade_closed(trade: dict):
    pnl = trade["pnl"]
    emoji = "" if pnl >= 0 else ""
    pnl_str = f"+{pnl:.2f}" if pnl >= 0 else f"{pnl:.2f}"
    text = (
        f"{emoji} <b>Trade Closed</b>\n\n"
        f"<b>Symbol:</b> {trade['tradingsymbol']}\n"
        f"<b>Exchange:</b> {trade['exchange']}\n"
        f"<b>Product:</b> {trade.get('product','')}\n"
        f"<b>Qty:</b> {trade['quantity']}\n"
        f"<b>Buy @</b> {trade['buy_price']:.2f}  |  <b>Sell @</b> {trade['sell_price']:.2f}\n"
        f"<b>P&amp;L:</b> ₹{pnl_str}\n"
        f"<b>Date:</b> {trade['sell_date']}\n\n"
        f"Reply: <code>/note {trade['id']} your thoughts here</code>\n"
        f"Rate: <code>/rate {trade['id']} 1-5</code>"
    )
    send(text)


def notify_sync_summary(open_count: int, new_closed: int):
    text = (
        f" <b>3:30 PM Sync Done</b>\n\n"
        f"Open positions: <b>{open_count}</b>\n"
        f"Closed today: <b>{new_closed}</b>"
    )
    if new_closed == 0:
        text += "\n\nNo trades closed today."
    send(text)
