"""Earnings provider outages must not fabricate empty days or old-quarter EPS."""

import asyncio
import json
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest

from app.api.main import app
from app.services import earnings_service as service
from app.services import tradingview_earnings as tradingview


@pytest.fixture(autouse=True)
def clean_cache(monkeypatch):
    service._reset_cache_for_tests()
    monkeypatch.setattr(service, "_RETRY_DELAY_SECONDS", 0)
    yield
    service._reset_cache_for_tests()


def timestamp(day):
    return int(datetime.fromisoformat(day + "T12:00:00+00:00").timestamp())


def tv_row(
    day,
    *,
    reported=False,
    symbol="NVDA",
    actual=2.22,
    forecast=2.09,
    next_estimate=2.47,
    surprise=6.3,
):
    previous = (date.fromisoformat(day) - timedelta(days=90)).isoformat()
    fields = {
        "name": symbol,
        "description": symbol + " Inc.",
        "earnings_release_date": timestamp(day if reported else previous),
        "earnings_release_next_date": timestamp(
            (date.fromisoformat(day) + timedelta(days=90)).isoformat()
            if reported
            else day
        ),
        "earnings_per_share_fq": actual,
        "earnings_per_share_forecast_fq": forecast,
        "earnings_per_share_forecast_next_fq": next_estimate,
        "eps_surprise_percent_fq": surprise,
        "market_cap_basic": 3e12,
        "earnings_release_time": -1,
        "earnings_release_next_time": 1,
        "fundamental_currency_code": "USD",
    }
    return {"s": "NASDAQ:" + symbol, "d": [fields[key] for key in tradingview._COLUMNS]}


def requested_day(request):
    body = json.loads(request.content)
    return (
        datetime.fromtimestamp(body["filter"][0]["right"][0], timezone.utc)
        .date()
        .isoformat()
    )


@pytest.mark.parametrize("reported", [False, True])
async def test_scanner_uses_the_event_period_and_session_without_leaking_old_actuals(
    reported,
):
    day = "2026-11-17"

    def handler(request):
        body = json.loads(request.content)
        assert body["markets"] == ["america"]
        assert body["filter"][1]["right"] == ["NASDAQ", "NYSE", "AMEX"]
        assert body["filter"][0]["right"] == [
            timestamp(day) - 43200,
            timestamp(day) + 43199,
        ]
        return httpx.Response(
            200, json={"totalCount": 1, "data": [tv_row(day, reported=reported)]}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        rows = await tradingview.get_earnings_for_date(client, day)
    row = rows[0]
    assert row["eps_actual"] == (2.22 if reported else None)
    assert row["eps_forecast"] == (2.09 if reported else 2.47)
    assert row["surprise_pct"] == (6.3 if reported else None)
    assert row["session"] == ("pre-market" if reported else "after-hours")
    assert row["website"].startswith("https://www.tradingview.com/")


def test_zero_eps_is_reported_and_missing_values_do_not_become_zero():
    row = tradingview._parse_row(
        tv_row("2026-11-17", reported=True, actual=0, forecast=-0.1, surprise=None),
        "2026-11-17",
    )
    assert row["eps_actual"] == 0
    assert service.classify_result(row)["outcome"] == "beat"
    missing = tradingview._parse_row(
        tv_row("2026-11-17", reported=True, actual=None), "2026-11-17"
    )
    assert service.classify_result(missing) is None


@pytest.mark.parametrize(
    "payload",
    [
        None,
        [],
        {},
        {"data": "invalid"},
        {"data": [None]},
        {"data": [], "totalCount": 12},
    ],
)
async def test_malformed_or_truncated_scanner_response_is_a_failure(payload):
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=payload))
    ) as client:
        assert await tradingview.get_earnings_for_date(client, "2026-11-17") is None


async def test_real_empty_day_is_successful():
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json={"data": [], "totalCount": 0})
        )
    ) as client:
        assert await tradingview.get_earnings_for_date(client, "2026-11-17") == []


async def test_calendar_and_results_recover_from_403_and_share_day_cache():
    nasdaq_calls = []
    scanner_days = []

    async def handler(request):
        await asyncio.sleep(0)
        if request.method == "GET":
            nasdaq_calls.append(request)
            return httpx.Response(403)
        day = requested_day(request)
        scanner_days.append(day)
        return httpx.Response(
            200, json={"totalCount": 1, "data": [tv_row(day, reported=True)]}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        calendar, results = await asyncio.gather(
            service.get_earnings_calendar(client, days=1),
            service.get_earnings_results(client, days=1),
        )
    assert calendar["source"] == results["source"] == "tradingview"
    assert calendar["days"][0]["count"] == results["summary"]["reported"] == 1
    assert results["results"][0]["eps_actual"] == 2.22
    # On weekends these windows refer to separate days; each day is fetched once.
    assert len(scanner_days) == len(set(scanner_days))
    assert len(nasdaq_calls) <= 2
    assert "failed_dates" not in calendar


async def test_partial_failure_is_explicit_and_retries_instead_of_caching_the_gap():
    today = date.today().isoformat()

    def handler(request):
        if request.method == "GET":
            return httpx.Response(500)
        day = requested_day(request)
        if day == today:
            return httpx.Response(503)
        return httpx.Response(200, json={"data": [], "totalCount": 0})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        calendar = await service.get_earnings_calendar(client, days=2)
    assert calendar["failed_dates"] == [today]
    assert service._CACHE == {}


async def test_results_partial_failure_is_exposed_and_not_cached():
    today = date.today()
    latest_weekday = today - timedelta(days=max(0, today.weekday() - 4))
    failed_day = latest_weekday.isoformat()

    def handler(request):
        if request.method == "GET":
            return httpx.Response(403)
        day = requested_day(request)
        return (
            httpx.Response(503)
            if day == failed_day
            else httpx.Response(
                200, json={"data": [tv_row(day, reported=True)], "totalCount": 1}
            )
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        results = await service.get_earnings_results(client, days=2)
    assert results["failed_dates"] == [failed_day]
    assert results["summary"]["reported"] == 1
    assert service._CACHE == {}


async def test_both_sources_fail_without_cache_returns_none_and_backs_off():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(503)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        assert await service.get_earnings_calendar(client, days=1) is None
        count = len(calls)
        assert await service.get_earnings_calendar(client, days=1) is None
        assert len(calls) == count


async def test_stale_data_is_labeled_keeps_its_timestamp_and_expires(monkeypatch):
    now = [10000.0]
    monkeypatch.setattr(service.time, "time", lambda: now[0])

    def handler(request):
        if request.method == "GET":
            return httpx.Response(403)
        day = requested_day(request)
        return httpx.Response(
            200, json={"data": [tv_row(day, reported=True)], "totalCount": 1}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        saved = await service.get_earnings_calendar(client, days=1)
    now[0] += 901
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(503))
    ) as client:
        stale = await service.get_earnings_calendar(client, days=1)
        assert stale["stale_dates"] == [date.today().isoformat()]
        assert stale["as_of"] == saved["as_of"]
        assert stale["source"] == "tradingview"
        now[0] += 86400
        assert await service.get_earnings_calendar(client, days=1) is None


@pytest.mark.parametrize(
    "path", ["/api/earnings/calendar?days=1", "/api/earnings/results?days=1"]
)
async def test_api_serializes_fallback_rows_and_metadata(
    async_client, monkeypatch, path
):
    def handler(request):
        if request.method == "GET":
            return httpx.Response(403)
        day = requested_day(request)
        return httpx.Response(
            200, json={"data": [tv_row(day, reported=True)], "totalCount": 1}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as upstream:
        monkeypatch.setattr(app.state, "http_client", upstream, raising=False)
        response = await async_client.get(path, headers={"X-API-Key": "test-api-key"})
    assert response.status_code == 200
    body = response.json()
    assert body["source"] == "tradingview"
    assert body["sources"] == ["tradingview"]
    assert body["failed_dates"] == body["stale_dates"] == []


def test_scanner_drops_out_of_window_rows_and_rejects_nonfinite_eps():
    assert tradingview._parse_row(tv_row("2026-11-17"), "2026-11-18") is None
    row = tradingview._parse_row(
        tv_row("2026-11-17", reported=True, actual=float("nan"), forecast=float("inf")),
        "2026-11-17",
    )
    assert row["eps_actual"] is row["eps_forecast"] is None
