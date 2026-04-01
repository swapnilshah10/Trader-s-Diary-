# Trader Diary - Deep Technical Summary

**Trader Diary** is a custom, automated trading journal and dashboard tailored for the Indian options and equity markets using the **Zerodha Kite API**. It is built on Python and Flask, utilizing a local SQLite database for persistence.

The core philosophy of the project is to bridge the gap between algorithmic trade execution and manual trade journaling. By automatically syncing closed trades at the end of the market day, the app ensures that every trade is tracked, allowing the trader to focus on journaling, reviewing setups, and strategy evaluation.

## 🏗️ Project Architecture & File Breakdown

### 1. `app.py` (The Web Core)
This is the main Flask application that serves the web UI and provides API endpoints.
- **Frontend Routes:**
  - `/` - **Dashboard**: Displays a quick overview of recent trades, open positions, daily journal entries, and high-level stats.
  - `/trades` - **Trade History**: A paginated view to analyze past trades, add custom notes, and rate trade setups (1-5 stars).
  - `/journal` - **Daily Journaling**: A built-in textual journal to record daily market views, biases (Bullish/Bearish/Neutral), key levels, and psychological mood tracking.
  - `/analytics` - **Charts & Stats**: Displays P&L over time, win rates, and underlying-specific performance.
  - `/strategies` - Groups open and closed trades into logical multi-leg strategies.
- **API Endpoints:**
  - Exposes manual sync triggers `/api/sync` and Telegram-compatible endpoints `/api/note` & `/api/rate`.
  - Supports dynamic price updates by routing local positions to `kite_client` for fetching Last Traded Prices (LTP).

### 2. `scheduler.py` (The Automation Engine)
This is arguably the most essential automated component. It leverages `APScheduler` to run a chron job Monday–Friday exactly at **3:30 PM IST** (Market Close).
- **Process:**
  - Calls Zerodha API for current positions.
  - Cross-references the fetched positions with heavily tracked local `open_positions` from the database.
  - When it spots a position where the quantity has become `0` but was locally tracked as open, it identifies it as a **"Closed Trade"**.
  - Automatically migrates the closed trade to the `trades` database table and sends a breakdown notification via Telegram.

### 3. `db.py` (The Database Layer)
Uses SQLite (`diary.db`) in WAL mode for quick reading and writing. Key tables include:
- `open_positions`: Keeps track of currently active Kite positions.
- `trades`: Persists the finalized trades with execution times, Buy/sell price, P&L, setup fields, labels, and ratings.
- `journal`: Logs the daily outlook notes and psychological entries.
- `strategies` & `strategy_legs`: Organizes multiple individual trades into cohesive groups (useful for spreads, straddles, iron condors).

### 4. `kite_client.py` (Market Data Interface)
A wrapper module over the official `kiteconnect` python package.
- It pulls API keys (`API_KEY` and `ACCESS_TOKEN`) from a shared `.env`.
- Provides helper functions `fetch_positions()` and `fetch_closed_and_open()` to abstract raw Kite JSON responses into usable Python dictionaries.

### 5. `symbol_parser.py` (Intelligent Options Analyzer)
A very specific, high-utility script designed to interpret complex Indian Options symbols (e.g., `NIFTY26APR23000CE`).
- **Parsing**: Uses regex to break down symbols into `Underlying` (NIFTY), `Expiry` (2026-04), `Strike` (23000), and `Type` (CE/PE).
- **Strategy Auto-Detection**: Given a cluster of 2, 3, or 4 options legs with their respective long/short quantities, it computationally guesses the strategy structure (e.g., deciding whether it's an *Iron Condor*, *Bull Put Spread*, or a *Risk Reversal*).

### 6. `telegram_notifier.py` (Alerts System)
Hooks into the Telegram Bot API using credentials from the `.env` file.
- Dispatches P&L summaries and real-time alerts whenever a trade is closed.
- Included in the Telegram message are quick copy-paste commands (like `/note <id>` or `/rate <id> 1-5`), hinting that a corresponding Telegram webhook might ping the Flask app to update trades remotely.

## 🔄 Workflow Summary
1. **Trading Phase**: The user trades normally throughout the day via Zerodha or an algorithmic platform.
2. **EOD Sync (3:30 PM)**: The `scheduler` kicks in. It captures everything that closed, logs the realized P&L, and alerts the user through Telegram.
3. **Journaling Phase**: The user logs into the Flask web UI (or replies to the Telegram bot) to attach subjective ratings, setups, tags, and psychological context to their automated P&L numbers.
4. **Analytics**: As time goes on, the `Analytics` and `Underlyings` modules provide feedback on what trade setups or specific instruments (e.g., NIFTY vs. CRUDEOIL) yield the highest success rates, promoting a refined trading edge.
