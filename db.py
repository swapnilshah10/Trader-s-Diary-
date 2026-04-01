"""
SQLite database layer for Trader Diary.
Tables:
  - open_positions  : currently open Kite positions (synced at 3:30 PM)
  - trades          : closed trades with journal fields
  - strategies      : named strategy groups (spreads, condors, etc.)
  - strategy_legs   : open position legs belonging to a strategy
  - journal         : daily market view / next-day outlook entries
"""

import sqlite3
import os
from contextlib import contextmanager
from datetime import date, datetime

DB_PATH = os.path.join(os.path.dirname(__file__), "diary.db")


def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


@contextmanager
def db():
    conn = get_connection()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    with db() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS open_positions (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            tradingsymbol   TEXT NOT NULL,
            exchange        TEXT NOT NULL,
            instrument_token INTEGER,
            product         TEXT,
            quantity        INTEGER NOT NULL,
            average_price   REAL NOT NULL,
            last_price      REAL,
            pnl             REAL,
            buy_date        TEXT NOT NULL,
            first_seen      TEXT NOT NULL,
            last_updated    TEXT NOT NULL,
            UNIQUE(tradingsymbol, exchange, product)
        );

        CREATE TABLE IF NOT EXISTS trades (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            tradingsymbol   TEXT NOT NULL,
            exchange        TEXT NOT NULL,
            product         TEXT,
            quantity        INTEGER NOT NULL,
            buy_price       REAL NOT NULL,
            sell_price      REAL NOT NULL,
            pnl             REAL NOT NULL,
            buy_date        TEXT NOT NULL,
            sell_date       TEXT NOT NULL,
            setup           TEXT,
            rating          INTEGER CHECK(rating BETWEEN 1 AND 5),
            notes           TEXT,
            tags            TEXT,
            created_at      TEXT NOT NULL DEFAULT (datetime('now','localtime'))
        );

        CREATE TABLE IF NOT EXISTS journal (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            entry_date      TEXT NOT NULL UNIQUE,
            market_view     TEXT,
            nifty_bias      TEXT CHECK(nifty_bias IN ('bullish','bearish','neutral','sideways')),
            key_levels      TEXT,
            watchlist       TEXT,
            outcome         TEXT,
            mood            TEXT CHECK(mood IN ('confident','anxious','neutral','greedy','fearful')),
            created_at      TEXT NOT NULL DEFAULT (datetime('now','localtime')),
            updated_at      TEXT NOT NULL DEFAULT (datetime('now','localtime'))
        );

        CREATE TABLE IF NOT EXISTS strategies (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            name         TEXT NOT NULL,
            strategy_type TEXT,
            underlying   TEXT,
            expiry       TEXT,
            status       TEXT NOT NULL DEFAULT 'open'
                         CHECK(status IN ('open','closed')),
            notes        TEXT,
            created_at   TEXT NOT NULL DEFAULT (datetime('now','localtime')),
            closed_at    TEXT
        );

        -- Links open_positions rows to a strategy
        CREATE TABLE IF NOT EXISTS strategy_legs (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            strategy_id     INTEGER NOT NULL REFERENCES strategies(id) ON DELETE CASCADE,
            open_position_id INTEGER REFERENCES open_positions(id) ON DELETE SET NULL,
            trade_id        INTEGER REFERENCES trades(id) ON DELETE SET NULL,
            tradingsymbol   TEXT NOT NULL,
            exchange        TEXT,
            product         TEXT,
            quantity        INTEGER,
            average_price   REAL,
            leg_type        TEXT    -- 'open' or 'closed'
        );

        CREATE INDEX IF NOT EXISTS idx_trades_symbol    ON trades(tradingsymbol);
        CREATE INDEX IF NOT EXISTS idx_trades_selldate  ON trades(sell_date DESC);
        CREATE INDEX IF NOT EXISTS idx_journal_date     ON journal(entry_date DESC);
        CREATE INDEX IF NOT EXISTS idx_strategy_legs_sid ON strategy_legs(strategy_id);
        """)


# ── open_positions helpers ────────────────────────────────────────────────────

def upsert_open_position(pos: dict):
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    today = date.today().isoformat()
    with db() as conn:
        conn.execute("""
        INSERT INTO open_positions
            (tradingsymbol, exchange, instrument_token, product, quantity,
             average_price, last_price, pnl, buy_date, first_seen, last_updated)
        VALUES (:tradingsymbol, :exchange, :instrument_token, :product, :quantity,
                :average_price, :last_price, :pnl, :buy_date, :first_seen, :last_updated)
        ON CONFLICT(tradingsymbol, exchange, product) DO UPDATE SET
            quantity      = excluded.quantity,
            average_price = excluded.average_price,
            last_price    = excluded.last_price,
            pnl           = excluded.pnl,
            last_updated  = excluded.last_updated
        """, {
            "tradingsymbol":   pos["tradingsymbol"],
            "exchange":        pos.get("exchange", ""),
            "instrument_token": pos.get("instrument_token"),
            "product":         pos.get("product", ""),
            "quantity":        pos["quantity"],
            "average_price":   pos["average_price"],
            "last_price":      pos.get("last_price", 0),
            "pnl":             pos.get("pnl", 0),
            "buy_date":        today,
            "first_seen":      now,
            "last_updated":    now,
        })


def get_open_positions():
    with db() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM open_positions ORDER BY buy_date DESC"
        ).fetchall()]


def get_open_position(tradingsymbol, exchange, product):
    with db() as conn:
        row = conn.execute(
            "SELECT * FROM open_positions WHERE tradingsymbol=? AND exchange=? AND product=?",
            (tradingsymbol, exchange, product)
        ).fetchone()
        return dict(row) if row else None


def remove_open_position(tradingsymbol, exchange, product):
    with db() as conn:
        conn.execute(
            "DELETE FROM open_positions WHERE tradingsymbol=? AND exchange=? AND product=?",
            (tradingsymbol, exchange, product)
        )


# ── trades helpers ────────────────────────────────────────────────────────────

def add_trade(trade: dict) -> int:
    with db() as conn:
        cur = conn.execute("""
        INSERT INTO trades
            (tradingsymbol, exchange, product, quantity,
             buy_price, sell_price, pnl, buy_date, sell_date,
             setup, rating, notes, tags)
        VALUES
            (:tradingsymbol, :exchange, :product, :quantity,
             :buy_price, :sell_price, :pnl, :buy_date, :sell_date,
             :setup, :rating, :notes, :tags)
        """, trade)
        return cur.lastrowid


def update_trade(trade_id: int, fields: dict):
    allowed = {"setup", "rating", "notes", "tags"}
    sets = ", ".join(f"{k}=:{k}" for k in fields if k in allowed)
    if not sets:
        return
    fields["id"] = trade_id
    with db() as conn:
        conn.execute(f"UPDATE trades SET {sets} WHERE id=:id", fields)


def get_trade(trade_id: int):
    with db() as conn:
        row = conn.execute("SELECT * FROM trades WHERE id=?", (trade_id,)).fetchone()
        return dict(row) if row else None


def get_trades(symbol=None, limit=100, offset=0):
    with db() as conn:
        if symbol:
            rows = conn.execute(
                "SELECT * FROM trades WHERE tradingsymbol=? ORDER BY sell_date DESC LIMIT ? OFFSET ?",
                (symbol, limit, offset)
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM trades ORDER BY sell_date DESC LIMIT ? OFFSET ?",
                (limit, offset)
            ).fetchall()
        return [dict(r) for r in rows]


def get_trade_stats():
    with db() as conn:
        row = conn.execute("""
        SELECT
            COUNT(*)                                      AS total_trades,
            SUM(CASE WHEN pnl > 0 THEN 1 ELSE 0 END)    AS wins,
            SUM(CASE WHEN pnl < 0 THEN 1 ELSE 0 END)    AS losses,
            SUM(CASE WHEN pnl = 0 THEN 1 ELSE 0 END)    AS breakeven,
            SUM(pnl)                                      AS total_pnl,
            AVG(pnl)                                      AS avg_pnl,
            MAX(pnl)                                      AS best_trade,
            MIN(pnl)                                      AS worst_trade,
            AVG(CASE WHEN pnl > 0 THEN pnl END)          AS avg_win,
            AVG(CASE WHEN pnl < 0 THEN pnl END)          AS avg_loss
        FROM trades
        """).fetchone()
        return dict(row) if row else {}


def get_pnl_over_time():
    with db() as conn:
        rows = conn.execute("""
        SELECT sell_date, SUM(pnl) AS daily_pnl
        FROM trades
        GROUP BY sell_date
        ORDER BY sell_date ASC
        """).fetchall()
        return [dict(r) for r in rows]


def get_pnl_by_symbol():
    with db() as conn:
        rows = conn.execute("""
        SELECT tradingsymbol,
               COUNT(*) AS trades,
               SUM(pnl) AS total_pnl,
               AVG(pnl) AS avg_pnl
        FROM trades
        GROUP BY tradingsymbol
        ORDER BY total_pnl DESC
        """).fetchall()
        return [dict(r) for r in rows]


# ── journal helpers ───────────────────────────────────────────────────────────

def upsert_journal(entry: dict):
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    entry.setdefault("entry_date", date.today().isoformat())
    with db() as conn:
        conn.execute("""
        INSERT INTO journal
            (entry_date, market_view, nifty_bias, key_levels, watchlist, outcome, mood, updated_at)
        VALUES
            (:entry_date, :market_view, :nifty_bias, :key_levels, :watchlist, :outcome, :mood, :updated_at)
        ON CONFLICT(entry_date) DO UPDATE SET
            market_view = excluded.market_view,
            nifty_bias  = excluded.nifty_bias,
            key_levels  = excluded.key_levels,
            watchlist   = excluded.watchlist,
            outcome     = excluded.outcome,
            mood        = excluded.mood,
            updated_at  = excluded.updated_at
        """, {**entry, "updated_at": now})


def get_journal_entry(entry_date: str):
    with db() as conn:
        row = conn.execute("SELECT * FROM journal WHERE entry_date=?", (entry_date,)).fetchone()
        return dict(row) if row else None


def get_journal_entries(limit=30, offset=0):
    with db() as conn:
        rows = conn.execute(
            "SELECT * FROM journal ORDER BY entry_date DESC LIMIT ? OFFSET ?",
            (limit, offset)
        ).fetchall()
        return [dict(r) for r in rows]


# ── underlying stats ─────────────────────────────────────────────────────────

def get_stats_by_underlying() -> list[dict]:
    """
    Return per-underlying aggregated stats across all closed trades.
    The underlying is stored in a helper column; we derive it on the fly
    using a simple CASE so it works without schema changes.
    Returns rows sorted by total_pnl desc.
    """
    with db() as conn:
        rows = conn.execute("SELECT * FROM trades ORDER BY sell_date DESC").fetchall()

    # Import here to avoid circular at module load
    from symbol_parser import parse_symbol

    buckets: dict[str, dict] = {}
    for row in rows:
        r = dict(row)
        ul = parse_symbol(r["tradingsymbol"]).underlying
        if ul not in buckets:
            buckets[ul] = {
                "underlying": ul,
                "trades":     [],
                "total_pnl":  0.0,
                "wins":       0,
                "losses":     0,
                "breakeven":  0,
                "best":       None,
                "worst":      None,
            }
        b = buckets[ul]
        pnl = r["pnl"]
        b["trades"].append(r)
        b["total_pnl"] += pnl
        if pnl > 0:
            b["wins"] += 1
        elif pnl < 0:
            b["losses"] += 1
        else:
            b["breakeven"] += 1
        if b["best"] is None or pnl > b["best"]["pnl"]:
            b["best"] = r
        if b["worst"] is None or pnl < b["worst"]["pnl"]:
            b["worst"] = r

    result = []
    for b in buckets.values():
        n = len(b["trades"])
        pnls = [t["pnl"] for t in b["trades"]]
        result.append({
            "underlying":  b["underlying"],
            "trade_count": n,
            "wins":        b["wins"],
            "losses":      b["losses"],
            "breakeven":   b["breakeven"],
            "win_rate":    round(b["wins"] / n * 100, 1) if n else 0,
            "total_pnl":   round(b["total_pnl"], 2),
            "avg_pnl":     round(b["total_pnl"] / n, 2) if n else 0,
            "best_pnl":    round(b["best"]["pnl"], 2) if b["best"] else 0,
            "worst_pnl":   round(b["worst"]["pnl"], 2) if b["worst"] else 0,
            "best_symbol":  b["best"]["tradingsymbol"] if b["best"] else "",
            "worst_symbol": b["worst"]["tradingsymbol"] if b["worst"] else "",
            "recent_trades": sorted(b["trades"], key=lambda t: t["sell_date"], reverse=True)[:5],
            # simple daily pnl series for sparkline
            "daily_pnl": _daily_pnl_series(b["trades"]),
        })

    result.sort(key=lambda x: x["total_pnl"], reverse=True)
    return result


def _daily_pnl_series(trades: list[dict]) -> list[dict]:
    from collections import defaultdict
    daily: dict[str, float] = defaultdict(float)
    for t in trades:
        daily[t["sell_date"]] += t["pnl"]
    return [{"date": d, "pnl": round(p, 2)}
            for d, p in sorted(daily.items())]


# ── strategies helpers ────────────────────────────────────────────────────────

def create_strategy(name: str, strategy_type: str, underlying: str, expiry: str,
                    leg_position_ids: list[int], notes: str = "") -> int:
    """
    Create a strategy and link existing open_position rows as legs.
    Returns new strategy id.
    """
    with db() as conn:
        cur = conn.execute("""
        INSERT INTO strategies (name, strategy_type, underlying, expiry, notes)
        VALUES (?, ?, ?, ?, ?)
        """, (name, strategy_type, underlying, expiry, notes))
        sid = cur.lastrowid

        for pos_id in leg_position_ids:
            row = conn.execute(
                "SELECT * FROM open_positions WHERE id=?", (pos_id,)
            ).fetchone()
            if row:
                conn.execute("""
                INSERT INTO strategy_legs
                    (strategy_id, open_position_id, tradingsymbol, exchange,
                     product, quantity, average_price, leg_type)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'open')
                """, (sid, pos_id, row["tradingsymbol"], row["exchange"],
                      row["product"], row["quantity"], row["average_price"]))
        return sid


def get_strategy(sid: int) -> dict | None:
    with db() as conn:
        row = conn.execute("SELECT * FROM strategies WHERE id=?", (sid,)).fetchone()
        return dict(row) if row else None


def get_strategies(status: str = None) -> list[dict]:
    with db() as conn:
        if status:
            rows = conn.execute(
                "SELECT * FROM strategies WHERE status=? ORDER BY created_at DESC", (status,)
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM strategies ORDER BY created_at DESC"
            ).fetchall()
        return [dict(r) for r in rows]


def get_strategy_legs(sid: int) -> list[dict]:
    with db() as conn:
        rows = conn.execute(
            "SELECT * FROM strategy_legs WHERE strategy_id=?", (sid,)
        ).fetchall()
        return [dict(r) for r in rows]


def update_strategy(sid: int, fields: dict):
    allowed = {"name", "strategy_type", "notes", "status", "closed_at"}
    sets = ", ".join(f"{k}=:{k}" for k in fields if k in allowed)
    if not sets:
        return
    fields["id"] = sid
    with db() as conn:
        conn.execute(f"UPDATE strategies SET {sets} WHERE id=:id", fields)


def delete_strategy(sid: int):
    with db() as conn:
        conn.execute("DELETE FROM strategies WHERE id=?", (sid,))


def link_trade_to_strategy(strategy_id: int, trade_id: int):
    """When a leg closes (trade recorded), link it in strategy_legs."""
    with db() as conn:
        trade = conn.execute("SELECT * FROM trades WHERE id=?", (trade_id,)).fetchone()
        if not trade:
            return
        conn.execute("""
        INSERT INTO strategy_legs
            (strategy_id, trade_id, tradingsymbol, exchange,
             product, quantity, average_price, leg_type)
        VALUES (?, ?, ?, ?, ?, ?, ?, 'closed')
        """, (strategy_id, trade_id, trade["tradingsymbol"], trade["exchange"],
              trade["product"], trade["quantity"], trade["buy_price"]))


def get_strategy_combined_pnl(sid: int, live_ticks: dict = None) -> dict:
    """
    Compute combined PnL for a strategy.
    For closed legs: uses recorded pnl from trades table.
    For open legs: uses live ltp from live_ticks if provided, else last_price from open_positions.
    Returns dict with total_pnl, open_pnl, closed_pnl, legs detail.
    """
    with db() as conn:
        legs = conn.execute(
            "SELECT * FROM strategy_legs WHERE strategy_id=?", (sid,)
        ).fetchall()

        closed_pnl = 0.0
        open_pnl   = 0.0
        legs_detail = []

        for leg in legs:
            if leg["leg_type"] == "closed" and leg["trade_id"]:
                trade = conn.execute(
                    "SELECT pnl FROM trades WHERE id=?", (leg["trade_id"],)
                ).fetchone()
                pnl = trade["pnl"] if trade else 0
                closed_pnl += pnl
                legs_detail.append({**dict(leg), "pnl": pnl, "ltp": None})
            else:
                # Open leg
                pos = None
                if leg["open_position_id"]:
                    pos = conn.execute(
                        "SELECT * FROM open_positions WHERE id=?",
                        (leg["open_position_id"],)
                    ).fetchone()

                ltp = None
                if live_ticks and leg["tradingsymbol"] in live_ticks:
                    ltp = live_ticks[leg["tradingsymbol"]]
                elif pos:
                    ltp = pos["last_price"]

                if ltp is not None and leg["average_price"]:
                    qty = leg["quantity"] or (pos["quantity"] if pos else 0)
                    pnl = (ltp - leg["average_price"]) * qty
                else:
                    pnl = pos["pnl"] if pos else 0

                open_pnl += pnl
                legs_detail.append({**dict(leg), "pnl": pnl, "ltp": ltp})

    return {
        "closed_pnl": round(closed_pnl, 2),
        "open_pnl":   round(open_pnl, 2),
        "total_pnl":  round(closed_pnl + open_pnl, 2),
        "legs":       legs_detail,
    }


if __name__ == "__main__":
    init_db()
    print(f"Database initialised at {DB_PATH}")
