"""Async adapter for TradingView's public US earnings calendar scanner."""

import logging
import math
from datetime import datetime, timedelta, timezone

import httpx

from ..schemas.earnings import EarningsRow

logger = logging.getLogger(__name__)

_URL = "https://scanner.tradingview.com/global/scan?label-product=calendar-earnings"
_COLUMNS = [
    "name",
    "description",
    "earnings_release_date",
    "earnings_release_next_date",
    "earnings_per_share_fq",
    "earnings_per_share_forecast_fq",
    "earnings_per_share_forecast_next_fq",
    "eps_surprise_percent_fq",
    "market_cap_basic",
    "earnings_release_time",
    "earnings_release_next_time",
    "fundamental_currency_code",
]
_MAX_ROWS = 10000


def _number(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _date_of(value: object) -> str | None:
    timestamp = _number(value)
    if timestamp is None:
        return None
    try:
        return datetime.fromtimestamp(timestamp, timezone.utc).date().isoformat()
    except (ValueError, OverflowError, OSError):
        return None


def _parse_row(raw: object, date_str: str) -> dict | None:
    values = raw.get("d") if isinstance(raw, dict) else None
    if not isinstance(values, list) or len(values) != len(_COLUMNS):
        return None
    fields = dict(zip(_COLUMNS, values))
    symbol = fields["name"]
    if not isinstance(symbol, str) or not symbol.strip():
        return None

    # The scanner returns BOTH the last report and the next scheduled one.
    # Never attach last quarter's actual EPS or surprise to an upcoming date.
    reported = _date_of(fields["earnings_release_date"]) == date_str
    if not reported and _date_of(fields["earnings_release_next_date"]) != date_str:
        return None
    timing = fields[
        "earnings_release_time" if reported else "earnings_release_next_time"
    ]
    session, emoji = {
        -1: ("pre-market", "🌅"),
        1: ("after-hours", "🌙"),
    }.get(
        timing
        if isinstance(timing, (int, float)) and not isinstance(timing, bool)
        else None,
        ("unknown", None),
    )
    estimate = fields[
        "earnings_per_share_forecast_fq"
        if reported
        else "earnings_per_share_forecast_next_fq"
    ]
    currency = fields["fundamental_currency_code"]
    full_symbol = raw.get("s")
    website = (
        f"https://www.tradingview.com/symbols/{full_symbol.replace(':', '-')}/financials-earnings/"
        if isinstance(full_symbol, str) and ":" in full_symbol
        else None
    )
    return EarningsRow(
        symbol=symbol.strip().upper(),
        name=fields["description"] if isinstance(fields["description"], str) else None,
        date=date_str,
        session=session,
        session_emoji=emoji,
        market_cap=_number(fields["market_cap_basic"]),
        eps_forecast=_number(estimate),
        eps_actual=_number(fields["earnings_per_share_fq"]) if reported else None,
        surprise_pct=_number(fields["eps_surprise_percent_fq"]) if reported else None,
        eps_currency=currency if isinstance(currency, str) and currency else None,
        website=website,
    ).model_dump()


async def get_earnings_for_date(
    client: httpx.AsyncClient, date_str: str
) -> list[dict] | None:
    """Return rows (including a valid empty day), or None on provider failure."""
    start = datetime.fromisoformat(date_str).replace(tzinfo=timezone.utc)
    try:
        response = await client.post(
            _URL,
            json={
                "filter": [
                    {
                        "left": "earnings_release_date,earnings_release_next_date",
                        "operation": "in_range",
                        "right": [
                            int(start.timestamp()),
                            int((start + timedelta(days=1)).timestamp()) - 1,
                        ],
                    },
                    {
                        "left": "exchange",
                        "operation": "in_range",
                        "right": ["NASDAQ", "NYSE", "AMEX"],
                    },
                ],
                "columns": _COLUMNS,
                "markets": ["america"],
                "options": {"lang": "en"},
                "sort": {"sortBy": "market_cap_basic", "sortOrder": "desc"},
                "range": [0, _MAX_ROWS],
            },
            timeout=15,
        )
        if response.status_code != 200:
            logger.warning(
                "[earnings] TradingView request failed for %s: status=%s",
                date_str,
                response.status_code,
            )
            return None
        payload = response.json()
    except (httpx.RequestError, ValueError) as exc:
        logger.warning(
            "[earnings] TradingView request failed for %s: %r", date_str, exc
        )
        return None

    rows = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return None
    total = _number(payload.get("totalCount"))
    if total is not None and total > len(rows):
        # A truncated scan must not masquerade as a complete daily total.
        return None
    parsed = [_parse_row(row, date_str) for row in rows]
    unique = {row["symbol"]: row for row in parsed if row is not None}
    if rows and not unique:
        return None
    return sorted(unique.values(), key=lambda row: row["market_cap"] or 0, reverse=True)
