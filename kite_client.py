"""
Kite Connect client — loads credentials from kiteHelpers/.env
"""

import os
from dotenv import load_dotenv
from kiteconnect import KiteConnect
import redis

r = redis.Redis(host='localhost', port=6379, db=0, decode_responses=True)
ENV_PATH = os.path.join(os.path.dirname(__file__), "..", "kiteHelpers", ".env")
load_dotenv(ENV_PATH)

_kite = None


def get_kite() -> KiteConnect:
    global _kite
    if _kite is None:
        api_key = r.get("kite:api_key")
        access_token = r.get("kite:access_token")
        if not api_key or not access_token:
            raise RuntimeError("API_KEY or ACCESS_TOKEN missing in kiteHelpers/.env")
        _kite = KiteConnect(api_key=api_key)
        _kite.set_access_token(access_token)
    return _kite


def reload_token():
    """Force reload access token from .env (call after token refresh)."""
    global _kite
    load_dotenv(ENV_PATH, override=True)
    _kite = None
    return get_kite()


def fetch_positions() -> list[dict]:
    """Return net positions from Kite. Each position is a flat dict."""
    kite = get_kite()
    data = kite.positions()
    return data.get("net", [])


def fetch_closed_and_open(prev_symbols: set[str]) -> tuple[list, list]:
    """
    Compare current positions against `prev_symbols`.
    Returns (closed_positions, open_positions).
    `closed_positions` are positions that were open before but now have qty == 0.
    """
    positions = fetch_positions()
    current = {}
    for p in positions:
        key = f"{p['tradingsymbol']}:{p['exchange']}:{p['product']}"
        current[key] = p

    closed, open_pos = [], []
    for p in positions:
        qty = p.get("quantity", 0)
        key = f"{p['tradingsymbol']}:{p['exchange']}:{p['product']}"
        if qty == 0 and key in prev_symbols:
            closed.append(p)
        elif qty != 0:
            open_pos.append(p)

    return closed, open_pos


def fetch_all_positions_raw() -> dict:
    """Return raw positions dict with 'day' and 'net' keys."""
    return get_kite().positions()
