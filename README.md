# Trader Diary

A personal trading journal built on top of your Zerodha Kite account. It automatically syncs your closed positions at market close, stores every trade with full entry/exit data, and gives you a clean web UI to review performance, journal your thoughts, and identify which assets you actually have an edge in.

---

## What It Does

| Feature                    | Details                                                                                                                    |
| -------------------------- | -------------------------------------------------------------------------------------------------------------------------- |
| **Auto-sync at 3:30 PM**   | Fetches your Kite positions every market close (Mon–Fri). Detects what closed, records the trade, notifies you on Telegram |
| **Trade journal**          | Per-trade notes, setup categorisation, 1–5 star rating, tags                                                               |
| **Strategy grouping**      | Auto-detects spreads/condors from your option legs — groups them and shows combined P&L                                    |
| **Underlying analysis**    | Aggregates all historical trades by underlying (NIFTY, SENSEX, etc.) with win rate, avg P&L, and an edge verdict           |
| **Daily market journal**   | Pre-market thesis, Nifty bias, key levels, watchlist, outcome (fill next day)                                              |
| **Analytics**              | Equity curve, win/loss doughnut, per-symbol P&L table                                                                      |
| **Telegram notifications** | Notified on every closed trade with commands to add notes/rating directly from Telegram                                    |

---
## UI For Reference
![alt text](image.png)
![alt text](image-1.png)
![alt text](image-2.png)
---
## Prerequisites

- Python 3.11+
- A Zerodha Kite Connect account with API access (`API_KEY` + `ACCESS_TOKEN`)
- A Telegram bot (`TELEGRAM_TOKEN` + `TELEGRAM_CHAT_ID`)
- The following in your environment:

```
API_KEY=your_kite_api_key
ACCESS_TOKEN=your_kite_access_token
TELEGRAM_TOKEN=your_bot_token
TELEGRAM_CHAT_ID=your_chat_id
```

These are loaded from a `.env` file — see **Configuration** below.

---

## Setup

### 1. Install dependencies

```bash
pip install flask kiteconnect python-dotenv apscheduler requests
```

Or if you have a virtualenv:

```bash
/path/to/env/bin/pip install flask kiteconnect python-dotenv apscheduler requests
```

### 2. Configure credentials

Create a `.env` file in the project root:

```env
API_KEY=your_kite_api_key
ACCESS_TOKEN=your_access_token
TELEGRAM_TOKEN=123456:ABCdef...
TELEGRAM_CHAT_ID=987654321
```

The access token is refreshed daily via Kite's login flow. After generating a new token each morning, update `ACCESS_TOKEN` in `.env` — the app picks it up on the next sync without restart.

### 3. Initialise the database

```bash
python db.py
```

This creates `diary.db` (SQLite) with all required tables.

### 4. Start the app

```bash
python app.py
```

The server starts on **http://localhost:8080**. Open that in your browser.

## How the Sync Works

At **3:30 PM IST, Monday–Friday**, the app:

1. Fetches all net positions from Kite
2. For each position with `qty == 0` (closed):
   - If it was previously tracked as open → records buy price, sell price, PnL, buy date, sell date
   - If first sync (new install, DB empty) → uses Kite's `buy_price` / `sell_price` fields directly
3. Upserts all open positions (qty ≠ 0)
4. Sends a Telegram summary + individual notification per closed trade

**First-run note:** If you install mid-day after already closing some trades, trigger a manual sync via the "Sync Manually" button in the sidebar or:

```bash
curl -X POST http://localhost:8080/api/sync
```

---

## Pages

### Dashboard `/`

Overview of all stats (total P&L, win rate, reward:risk), open positions table, recent trades, and today's journal entry.

### Strategies `/strategies`

Groups your option legs into strategies (Iron Condor, Bull Put Spread, etc.). Click **Auto-Detect** to automatically group open positions by underlying + expiry. Shows combined P&L across all legs.

### Trades `/trades`

Full trade history, filterable by symbol. Click any row to open the trade detail page and add notes, setup type, rating, and tags.

### Underlyings `/underlyings`

Aggregates all historical trades by underlying asset. Each card shows:

- Win rate, total P&L, avg P&L, W/L ratio
- Best and worst individual trade
- Sparkline of cumulative P&L over time
- **Verdict**: Edge Found / Inconclusive / Negative Edge

Use this to decide which assets to keep trading and which to avoid.

### Journal `/journal`

Daily market view log. Each entry captures:

- **Nifty Bias** — Bullish / Bearish / Neutral / Sideways
- **Pre-market thesis** — your analysis before the session
- **Key levels** — support/resistance to watch
- **Watchlist** — stocks/instruments on radar
- **Outcome** — fill next day to check if the thesis was right
- **Mood** — track your psychological state over time

### Analytics `/analytics`

Equity curve (cumulative P&L over time), win/loss doughnut chart, and per-symbol P&L breakdown table.

---

## Telegram Commands

After a trade closes, you receive a notification like:

```
📕 Trade Closed

Symbol: NIFTY2640722950PE
P&L: +₹2349.75

Reply: /note 5 your thoughts here
Rate:  /rate 5 1-5
```

These commands save directly to the trade in the database.

---

## Strategy Auto-Detection

The app parses Kite option symbols to extract underlying, expiry, strike, and type:

```
NIFTY2640722950PE  →  NIFTY | 2026-04-07 | 22950 PE
SENSEX2640272300PE →  SENSEX | 2026-04-02 | 72300 PE
JSWSTEEL26APR1150CE → JSWSTEEL | APR 2026 | 1150 CE
```

Positions sharing the same underlying + expiry are suggested as a group. The strategy type (Iron Condor, Bear Put Spread, etc.) is inferred from the leg directions and option types. You can rename and adjust before saving.

---

## Project Structure

```
traderDiary/
├── app.py               # Flask web app — all routes
├── db.py                # SQLite layer — all queries
├── scheduler.py         # APScheduler — 3:30 PM sync job
├── kite_client.py       # Kite Connect wrapper
├── symbol_parser.py     # Option symbol parser + strategy detector
├── telegram_notifier.py # Telegram message helpers
├── diary.db             # SQLite database (auto-created)
├── requirements.txt
└── templates/
    ├── base.html         # Dark theme layout + sidebar
    ├── index.html        # Dashboard
    ├── strategies.html   # Strategy list + auto-detect modal
    ├── strategy_detail.html
    ├── trades.html       # Trade history table
    ├── trade.html        # Trade detail + journal form
    ├── underlyings.html  # Per-underlying edge analysis
    ├── journal.html      # Journal list
    ├── journal_entry.html
    └── analytics.html    # Charts + stats
```

---

## Database Tables

| Table            | Purpose                                                    |
| ---------------- | ---------------------------------------------------------- |
| `open_positions` | Currently open Kite positions (upserted each sync)         |
| `trades`         | Closed trades with full entry/exit data and journal fields |
| `strategies`     | Named multi-leg strategy groups                            |
| `strategy_legs`  | Links open positions and trades to a strategy              |
| `journal`        | Daily market view entries                                  |

---

## Tech Stack

- **Backend**: Python, Flask, APScheduler, kiteconnect SDK
- **Database**: SQLite (single file, zero config)
- **Frontend**: Tailwind CSS (CDN), Chart.js (CDN), vanilla JS
- **Notifications**: Telegram Bot API
