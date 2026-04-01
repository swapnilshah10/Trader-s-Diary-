"""
Parse Kite option symbols into components for strategy auto-detection.

Kite F&O symbol format (NFO/BFO weekly options):
  {UNDERLYING}{YY}{M}{DD}{STRIKE}{TYPE}
  e.g. NIFTY2640722950PE  → underlying=NIFTY, expiry=2026-04-07, strike=22950, type=PE
       SENSEX2640272300PE → underlying=SENSEX, expiry=2026-04-02, strike=72300, type=PE

Monthly options format (Kite):
  {UNDERLYING}{YY}{MMM}{STRIKE}{TYPE}
  e.g. NIFTY26APR23000CE → underlying=NIFTY, expiry=2026-04, strike=23000, type=CE

Equity: no expiry/strike, just the symbol.
"""

import re
from dataclasses import dataclass
from typing import Optional

MONTH_ABBR = {
    "JAN": 1, "FEB": 2, "MAR": 3, "APR": 4,
    "MAY": 5, "JUN": 6, "JUL": 7, "AUG": 8,
    "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12,
}

# Known underlyings (add more as needed)
KNOWN_UNDERLYINGS = [
    "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "SENSEX", "BANKEX",
    "NIFTY", "CRUDEOIL", "GOLD", "SILVER",
]

# Weekly option: UNDERLYING + YY + M(1digit) + DD + STRIKE + CE/PE
_WEEKLY_RE = re.compile(
    r'^(?P<ul>[A-Z]+)(?P<yy>\d{2})(?P<m>\d)(?P<dd>\d{2})(?P<strike>\d+)(?P<otype>CE|PE)$'
)
# Monthly option: UNDERLYING + YY + MMM + STRIKE + CE/PE
_MONTHLY_RE = re.compile(
    r'^(?P<ul>[A-Z]+)(?P<yy>\d{2})(?P<mon>[A-Z]{3})(?P<strike>\d+)(?P<otype>CE|PE)$'
)


@dataclass
class ParsedSymbol:
    raw: str
    underlying: str
    expiry_label: str      # e.g. "2026-04-07" or "2026-APR"
    strike: Optional[int]
    option_type: Optional[str]   # CE / PE / None (equity)
    is_option: bool


def parse_symbol(symbol: str) -> ParsedSymbol:
    """Parse a Kite trading symbol into components."""
    s = symbol.strip().upper()

    # Try weekly
    m = _WEEKLY_RE.match(s)
    if m:
        ul = _resolve_underlying(m.group("ul"))
        year = 2000 + int(m.group("yy"))
        month = int(m.group("m"))
        day = int(m.group("dd"))
        return ParsedSymbol(
            raw=symbol,
            underlying=ul,
            expiry_label=f"{year}-{month:02d}-{day:02d}",
            strike=int(m.group("strike")),
            option_type=m.group("otype"),
            is_option=True,
        )

    # Try monthly
    m = _MONTHLY_RE.match(s)
    if m:
        ul = _resolve_underlying(m.group("ul"))
        year = 2000 + int(m.group("yy"))
        mon = m.group("mon")
        return ParsedSymbol(
            raw=symbol,
            underlying=ul,
            expiry_label=f"{year}-{mon}",
            strike=int(m.group("strike")),
            option_type=m.group("otype"),
            is_option=True,
        )

    # Equity / unknown
    return ParsedSymbol(
        raw=symbol,
        underlying=s,
        expiry_label="",
        strike=None,
        option_type=None,
        is_option=False,
    )


def _resolve_underlying(raw_ul: str) -> str:
    """Match raw underlying string against known underlyings (handles prefix ambiguity)."""
    for ul in KNOWN_UNDERLYINGS:
        if raw_ul.startswith(ul):
            return ul
    return raw_ul


def strategy_key(symbol: str) -> str:
    """Return a grouping key: underlying + expiry (same expiry = same strategy group)."""
    p = parse_symbol(symbol)
    if p.is_option:
        return f"{p.underlying}_{p.expiry_label}"
    return symbol  # equity: each is its own group


def detect_strategy_type(legs: list[dict]) -> str:
    """
    Given a list of position/trade dicts, guess the strategy name.
    Uses qty sign to determine direction (positive=long, negative=short).
    """
    parsed = [parse_symbol(l["tradingsymbol"]) for l in legs]
    if not all(p.is_option for p in parsed):
        return "Mixed"

    ce_legs = [p for p in parsed if p.option_type == "CE"]
    pe_legs = [p for p in parsed if p.option_type == "PE"]
    n = len(legs)

    # Determine long/short for each leg based on quantity
    def direction(leg):
        qty = leg.get("quantity", leg.get("qty", 0))
        return "long" if qty > 0 else "short"

    directions = [direction(l) for l in legs]
    long_count  = directions.count("long")
    short_count = directions.count("short")

    if n == 2:
        strikes = sorted(p.strike for p in parsed)
        types   = [p.option_type for p in parsed]
        if len(set(types)) == 1:
            # Same type, 2 strikes → vertical spread
            otype = types[0]
            if otype == "PE":
                return "Bull Put Spread" if short_count > long_count else "Bear Put Spread"
            else:
                return "Bull Call Spread" if long_count > short_count else "Bear Call Spread"
        else:
            # One CE one PE
            if long_count == 2:
                return "Long Strangle"
            elif short_count == 2:
                return "Short Strangle"
            return "Risk Reversal"

    if n == 4:
        if ce_legs and pe_legs:
            if long_count == 2 and short_count == 2:
                return "Iron Condor"
            if long_count == 4:
                return "Long Condor"
            if short_count == 4:
                return "Short Condor"
        return "4-Leg Strategy"

    if n == 3:
        return "Butterfly" if long_count == 1 or short_count == 1 else "3-Leg Strategy"

    return f"{n}-Leg Strategy"
