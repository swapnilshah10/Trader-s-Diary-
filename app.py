"""
Trader Diary — Flask web application.
Routes:
  GET  /                   Dashboard
  GET  /trades             Trade history (filterable)
  GET  /trades/<id>        Trade detail
  POST /trades/<id>/update Update notes/rating/setup/tags
  GET  /journal            Journal list
  GET  /journal/<date>     Journal entry form
  POST /journal/<date>     Save journal entry
  GET  /analytics          Charts & stats
  POST /api/sync           Manual sync trigger
  POST /api/note           Telegram note command (/note <id> <text>)
  POST /api/rate           Telegram rate command (/rate <id> <1-5>)
"""

import atexit
import fcntl
import logging
import os
from datetime import date
from flask import Flask, render_template, request, redirect, url_for, jsonify, flash

import db
import scheduler
import telegram_notifier as tg
from symbol_parser import strategy_key, detect_strategy_type, parse_symbol

app = Flask(__name__)
app.secret_key = os.urandom(24)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(os.path.join(os.path.dirname(__file__), "diary.log")),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger(__name__)


def _start_scheduler_once():
    """Run on module import. With gunicorn -w N, only first worker grab lock."""
    lock_path = os.path.join(os.path.dirname(__file__), ".scheduler.lock")
    fp = open(lock_path, "w")
    try:
        fcntl.flock(fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        logger.info("Scheduler already running in another worker; skipping.")
        fp.close()
        return None
    app._scheduler_lock_fp = fp  # keep alive so lock held
    db.init_db()
    sched = scheduler.start_scheduler()
    logger.info("Scheduler started (pid=%s)", os.getpid())
    atexit.register(lambda: sched.shutdown(wait=False))
    return sched


_scheduler = _start_scheduler_once()


# ── Dashboard ─────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    stats = db.get_trade_stats()
    recent_trades = db.get_trades(limit=5)
    open_positions = db.get_open_positions()
    today_journal = db.get_journal_entry(date.today().isoformat())
    recent_journal = db.get_journal_entries(limit=3)
    return render_template("index.html",
        stats=stats,
        recent_trades=recent_trades,
        open_positions=open_positions,
        today_journal=today_journal,
        recent_journal=recent_journal,
        today=date.today().isoformat(),
    )


# ── Trades ────────────────────────────────────────────────────────────────────

@app.route("/trades")
def trades():
    symbol = request.args.get("symbol", "").upper() or None
    page   = int(request.args.get("page", 1))
    limit  = 20
    offset = (page - 1) * limit
    trade_list = db.get_trades(symbol=symbol, limit=limit, offset=offset)
    stats = db.get_trade_stats()
    return render_template("trades.html",
        trades=trade_list,
        stats=stats,
        symbol=symbol or "",
        page=page,
        has_next=len(trade_list) == limit,
    )


@app.route("/trades/<int:trade_id>")
def trade_detail(trade_id):
    trade = db.get_trade(trade_id)
    if not trade:
        flash("Trade not found.", "error")
        return redirect(url_for("trades"))
    return render_template("trade.html", trade=trade)


@app.route("/trades/<int:trade_id>/update", methods=["POST"])
def update_trade(trade_id):
    fields = {
        "notes":  request.form.get("notes", ""),
        "setup":  request.form.get("setup", ""),
        "rating": request.form.get("rating") or None,
        "tags":   request.form.get("tags", ""),
    }
    if fields["rating"]:
        try:
            fields["rating"] = int(fields["rating"])
        except ValueError:
            fields["rating"] = None
    db.update_trade(trade_id, fields)
    flash("Trade updated.", "success")
    return redirect(url_for("trade_detail", trade_id=trade_id))


# ── Journal ───────────────────────────────────────────────────────────────────

@app.route("/journal")
def journal():
    page    = int(request.args.get("page", 1))
    limit   = 20
    offset  = (page - 1) * limit
    entries = db.get_journal_entries(limit=limit, offset=offset)
    return render_template("journal.html",
        entries=entries,
        page=page,
        has_next=len(entries) == limit,
        today=date.today().isoformat(),
    )


@app.route("/journal/<entry_date>", methods=["GET", "POST"])
def journal_entry(entry_date):
    if request.method == "POST":
        entry = {
            "entry_date":   entry_date,
            "market_view":  request.form.get("market_view", ""),
            "nifty_bias":   request.form.get("nifty_bias", "neutral"),
            "key_levels":   request.form.get("key_levels", ""),
            "watchlist":    request.form.get("watchlist", ""),
            "outcome":      request.form.get("outcome", ""),
            "mood":         request.form.get("mood", "neutral"),
        }
        db.upsert_journal(entry)
        flash("Journal saved.", "success")
        return redirect(url_for("journal_entry", entry_date=entry_date))

    existing = db.get_journal_entry(entry_date) or {}
    return render_template("journal_entry.html", entry=existing, entry_date=entry_date)


# ── Analytics ─────────────────────────────────────────────────────────────────

@app.route("/analytics")
def analytics():
    stats         = db.get_trade_stats()
    pnl_over_time = db.get_pnl_over_time()
    pnl_by_symbol = db.get_pnl_by_symbol()
    return render_template("analytics.html",
        stats=stats,
        pnl_over_time=pnl_over_time,
        pnl_by_symbol=pnl_by_symbol,
    )


# ── API endpoints ─────────────────────────────────────────────────────────────

@app.route("/api/sync", methods=["POST"])
def api_sync():
    try:
        scheduler.run_market_close_sync()
        return jsonify({"status": "ok", "message": "Sync complete"})
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500


@app.route("/api/note", methods=["POST"])
def api_note():
    """
    Called from Telegram bot webhook or directly.
    Body: {"trade_id": 5, "notes": "great breakout setup"}
    """
    data = request.get_json(force=True, silent=True) or {}
    trade_id = data.get("trade_id")
    notes    = data.get("notes", "").strip()
    if not trade_id or not notes:
        return jsonify({"error": "trade_id and notes required"}), 400
    db.update_trade(int(trade_id), {"notes": notes})
    trade = db.get_trade(int(trade_id))
    if trade:
        tg.send(f" Note saved for <b>{trade['tradingsymbol']}</b> (trade #{trade_id})")
    return jsonify({"status": "ok"})


@app.route("/api/rate", methods=["POST"])
def api_rate():
    """Body: {"trade_id": 5, "rating": 4}"""
    data = request.get_json(force=True, silent=True) or {}
    trade_id = data.get("trade_id")
    rating   = data.get("rating")
    if not trade_id or rating is None:
        return jsonify({"error": "trade_id and rating required"}), 400
    db.update_trade(int(trade_id), {"rating": int(rating)})
    trade = db.get_trade(int(trade_id))
    if trade:
        stars = "" * int(rating)
        tg.send(f"{stars} Rated <b>{trade['tradingsymbol']}</b> {rating}/5 (trade #{trade_id})")
    return jsonify({"status": "ok"})


@app.route("/api/open_positions")
def api_open_positions():
    return jsonify(db.get_open_positions())


@app.route("/health")
def health():
    return "Diary: running", 200


# ── Strategies ────────────────────────────────────────────────────────────────

@app.route("/strategies")
def strategies():
    strats = db.get_strategies()
    enriched = []
    for s in strats:
        pnl_data = db.get_strategy_combined_pnl(s["id"])
        enriched.append({**s, **pnl_data, "leg_count": len(pnl_data["legs"])})
    return render_template("strategies.html", strategies=enriched)


@app.route("/strategies/<int:sid>")
def strategy_detail(sid):
    strat = db.get_strategy(sid)
    if not strat:
        flash("Strategy not found.", "error")
        return redirect(url_for("strategies"))
    pnl_data = db.get_strategy_combined_pnl(sid)
    return render_template("strategy_detail.html", strat=strat, pnl_data=pnl_data)


@app.route("/strategies/<int:sid>/update", methods=["POST"])
def update_strategy(sid):
    db.update_strategy(sid, {
        "name":          request.form.get("name", ""),
        "strategy_type": request.form.get("strategy_type", ""),
        "notes":         request.form.get("notes", ""),
    })
    flash("Strategy updated.", "success")
    return redirect(url_for("strategy_detail", sid=sid))


@app.route("/strategies/<int:sid>/delete", methods=["POST"])
def delete_strategy(sid):
    db.delete_strategy(sid)
    flash("Strategy deleted.", "success")
    return redirect(url_for("strategies"))


@app.route("/api/strategies/detect")
def detect_strategies():
    """
    Auto-detect strategy groups from current open positions.
    Returns suggested groupings — user confirms via /api/strategies/create.
    """
    positions = db.get_open_positions()
    groups: dict[str, list] = {}
    for p in positions:
        key = strategy_key(p["tradingsymbol"])
        groups.setdefault(key, []).append(p)

    suggestions = []
    for key, legs in groups.items():
        if len(legs) < 2:
            continue  # single-leg, not a strategy
        parsed = parse_symbol(legs[0]["tradingsymbol"])
        stype  = detect_strategy_type(legs)
        suggestions.append({
            "key":           key,
            "underlying":    parsed.underlying,
            "expiry":        parsed.expiry_label,
            "strategy_type": stype,
            "suggested_name": f"{parsed.underlying} {parsed.expiry_label} {stype}",
            "legs": [{
                "id":            p["id"],
                "tradingsymbol": p["tradingsymbol"],
                "quantity":      p["quantity"],
                "average_price": p["average_price"],
                "pnl":           p.get("pnl", 0),
            } for p in legs],
        })
    return jsonify(suggestions)


@app.route("/api/strategies/create", methods=["POST"])
def create_strategy():
    """
    Body: {
      "name": "NIFTY Apr7 Put Spread",
      "strategy_type": "Bull Put Spread",
      "underlying": "NIFTY",
      "expiry": "2026-04-07",
      "leg_ids": [1, 2],
      "notes": ""
    }
    """
    data = request.get_json(force=True, silent=True) or {}
    leg_ids = data.get("leg_ids", [])
    if not leg_ids:
        return jsonify({"error": "leg_ids required"}), 400

    sid = db.create_strategy(
        name          = data.get("name", "Unnamed Strategy"),
        strategy_type = data.get("strategy_type", ""),
        underlying    = data.get("underlying", ""),
        expiry        = data.get("expiry", ""),
        leg_position_ids = [int(i) for i in leg_ids],
        notes         = data.get("notes", ""),
    )
    return jsonify({"status": "ok", "strategy_id": sid})


@app.route("/underlyings")
def underlyings():
    stats = db.get_stats_by_underlying()
    return render_template("underlyings.html", stats=stats)


@app.route("/api/open_positions/pnl")
def api_open_positions_pnl():
    """Return open positions with live pnl from Kite."""
    try:
        import kite_client as kc
        raw = kc.fetch_positions()
        by_key = {f"{p['tradingsymbol']}:{p['exchange']}:{p['product']}": p for p in raw}
        positions = db.get_open_positions()
        for p in positions:
            key = f"{p['tradingsymbol']}:{p['exchange']}:{p['product']}"
            if key in by_key:
                p["last_price"] = by_key[key].get("last_price", 0)
                p["pnl"]        = by_key[key].get("pnl", 0)
        return jsonify(positions)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ── Startup ───────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    logger.info("Trader Diary starting on http://0.0.0.0:8080")
    app.run(host="0.0.0.0", port=8080, debug=False)
