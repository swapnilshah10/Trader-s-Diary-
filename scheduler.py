"""
APScheduler job: runs at 3:30 PM Mon-Fri.
- Fetches current Kite positions
- Detects newly closed positions (qty == 0 but were open)
- Adds closed trades to DB, removes from open_positions
- Upserts open positions
- Sends Telegram summary
"""

import logging
from datetime import date, datetime

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

import db
import kite_client as kc
import telegram_notifier as tg

logger = logging.getLogger(__name__)


def run_market_close_sync():
    logger.info("3:30 PM sync started")
    try:
        _do_sync()
    except Exception as e:
        logger.exception(f"Sync failed: {e}")
        tg.send(f" Diary sync error: {e}")


def _already_recorded_today(sym, exch, prod, today):
    """Return True if this trade was already saved in the DB for today."""
    trades = db.get_trades(symbol=sym, limit=5)
    for t in trades:
        if t["exchange"] == exch and t["product"] == prod and t["sell_date"] == today:
            return True
    return False


def _do_sync():
    existing = {
        f"{p['tradingsymbol']}:{p['exchange']}:{p['product']}": p
        for p in db.get_open_positions()
    }

    raw_positions = kc.fetch_positions()
    today = date.today().isoformat()
    new_closed = 0
    open_count = 0

    for pos in raw_positions:
        sym   = pos["tradingsymbol"]
        exch  = pos.get("exchange", "")
        prod  = pos.get("product", "")
        qty   = pos.get("quantity", 0)
        key   = f"{sym}:{exch}:{prod}"

        if qty == 0:
            # Skip if already recorded today (idempotent re-runs)
            if _already_recorded_today(sym, exch, prod, today):
                continue

            if key in existing:
                # Was tracked as open — use our recorded avg as buy price
                old        = existing[key]
                buy_price  = old["average_price"]
                sell_price = pos.get("last_price") or pos.get("sell_price") or buy_price
                raw_qty    = abs(old["quantity"])
                buy_date   = old["buy_date"]
                db.remove_open_position(sym, exch, prod)
            else:
                # Not tracked (closed before first sync) — use Kite's buy/sell fields
                buy_price  = pos.get("buy_price", 0)
                sell_price = pos.get("sell_price", 0)
                raw_qty    = pos.get("buy_quantity") or pos.get("sell_quantity") or 0
                buy_date   = today
                if raw_qty == 0 or (buy_price == 0 and sell_price == 0):
                    continue  # not enough data

            pnl = pos.get("pnl", 0)
            trade = {
                "tradingsymbol": sym,
                "exchange":      exch,
                "product":       prod,
                "quantity":      raw_qty,
                "buy_price":     buy_price,
                "sell_price":    sell_price,
                "pnl":           pnl,
                "buy_date":      buy_date,
                "sell_date":     today,
                "setup":         None,
                "rating":        None,
                "notes":         None,
                "tags":          None,
            }
            trade_id = db.add_trade(trade)
            trade["id"] = trade_id
            tg.notify_trade_closed(trade)
            new_closed += 1
            logger.info(f"Recorded closed: {sym} PnL={pnl}")
        else:
            db.upsert_open_position(pos)
            open_count += 1

    tg.notify_sync_summary(open_count, new_closed)
    logger.info(f"Sync done: {open_count} open, {new_closed} closed")


def start_scheduler():
    scheduler = BackgroundScheduler(timezone="Asia/Kolkata")
    scheduler.add_job(
        run_market_close_sync,
        CronTrigger(hour=16, minute=30, day_of_week="mon-fri", timezone="Asia/Kolkata"),
        id="market_close_sync",
        replace_existing=True,
    )
    scheduler.start()
    logger.info("Scheduler started — market close sync at 15:30 Mon-Fri IST")
    return scheduler


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    logger.info("Running manual sync now...")
    run_market_close_sync()
