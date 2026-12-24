"""Shared, cached heatmap snapshots with a public S&P 500 scanner fallback."""

import asyncio
import logging
import math
import time
from datetime import datetime, timezone

import httpx

from .unusual_whales import get_spy_heatmap as get_unusual_whales_heatmap

logger = logging.getLogger(__name__)

_SCANNER_URL = "https://scanner.tradingview.com/america/scan"
# (price column, percentage return column). Returns are already percentages;
# a weekly/yearly return must never be reconstructed from yesterday's close.
_RANGE_COLUMNS = {
    "one_day": ("close", "change"),
    "after_hours": ("postmarket_close", "postmarket_change"),
    "yesterday": ("close[1]", "change[1]"),
    "one_week": ("close", "Perf.W"),
    "one_month": ("close", "Perf.1M"),
    "ytd": ("close", "Perf.YTD"),
    "one_year": ("close", "Perf.Y"),
}
_CACHE_TTL = 300
_MAX_STALE = 3600
_RETRY_DELAY = 30
_cache: dict[str, tuple[float, dict]] = {}
_retry_after: dict[str, float] = {}
_locks: dict[str, asyncio.Lock] = {}


def _number(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _normalize_primary(payload: object) -> list[dict]:
    rows = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return []
    result = []
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("ticker"), str):
            continue
        cap = _number(row.get("marketcap"))
        if not row["ticker"].strip() or cap is None or cap <= 0:
            continue
        result.append(
            {
                **row,
                "marketcap": cap,
                "close": _number(row.get("close")),
                "prev_close": _number(row.get("prev_close")),
                "change_percent": _number(row.get("change_percent")),
            }
        )
    return result


async def _fetch_scanner(client: httpx.AsyncClient, date: str) -> list[dict]:
    price_column, change_column = _RANGE_COLUMNS[date]
    columns = [
        "name",
        "sector",
        "industry",
        "market_cap_basic",
        price_column,
        change_column,
    ]
    try:
        response = await client.post(
            _SCANNER_URL,
            json={
                "symbols": {"symbolset": ["SYML:SP;SPX"]},
                "columns": columns,
                "range": [0, 1000],
            },
            timeout=15,
        )
        response.raise_for_status()
        payload = response.json()
    except (httpx.RequestError, httpx.HTTPStatusError, ValueError) as exc:
        logger.warning("Could not fetch heatmap from TradingView: %r", exc)
        return []

    rows = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return []
    result = []
    for row in rows:
        values = row.get("d") if isinstance(row, dict) else None
        if not isinstance(values, list) or len(values) != len(columns):
            continue
        ticker, sector, industry, cap, close, change = values
        cap = _number(cap)
        if not isinstance(ticker, str) or not ticker.strip() or cap is None or cap <= 0:
            continue
        result.append(
            {
                "ticker": ticker,
                "sector": sector if isinstance(sector, str) else None,
                "industry": industry if isinstance(industry, str) else None,
                "marketcap": cap,
                "close": _number(close),
                "prev_close": None,
                "change_percent": _number(change),
            }
        )
    return result


async def get_spy_heatmap(
    client: httpx.AsyncClient, date: str = "one_day"
) -> dict | None:
    """Return one snapshot per range for both widgets; bound stale fallback to 1h."""
    if date not in _RANGE_COLUMNS:
        raise ValueError(f"Unsupported heatmap date range: {date}")

    async with _locks.setdefault(date, asyncio.Lock()):
        now = time.monotonic()
        cached = _cache.get(date)
        if cached is not None and now - cached[0] < _CACHE_TTL:
            return cached[1]
        stale = (
            {**cached[1], "stale": True}
            if cached is not None and now - cached[0] < _MAX_STALE
            else None
        )
        if now < _retry_after.get(date, 0):
            return stale

        primary = await get_unusual_whales_heatmap(client, date=date)
        rows = _normalize_primary(primary)
        source = "unusual_whales"
        if not rows:
            rows = await _fetch_scanner(client, date)
            source = "tradingview"
        if not rows:
            _retry_after[date] = time.monotonic() + _RETRY_DELAY
            return stale

        payload = {
            "data": rows,
            "source": source,
            "as_of": datetime.now(timezone.utc).isoformat(),
            "stale": False,
        }
        _cache[date] = (time.monotonic(), payload)
        _retry_after.pop(date, None)
        return payload
