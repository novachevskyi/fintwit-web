"""Regressions for the provider outage affecting both stock heatmap panels."""

import asyncio

import httpx
import pytest

from app.api.main import app
from app.services import spy_heatmap_service as service
from app.services.unusual_whales import summarize_spy_sectors


@pytest.fixture(autouse=True)
def fresh_cache(monkeypatch):
    monkeypatch.setattr(service, "_cache", {})
    monkeypatch.setattr(service, "_retry_after", {})
    monkeypatch.setattr(service, "_locks", {})


def scanner_payload(change=12.5, close=180):
    return {
        "totalCount": 1,
        "data": [
            {
                "s": "NASDAQ:AAPL",
                "d": [
                    "AAPL",
                    "Electronic Technology",
                    "Telecommunications Equipment",
                    3e12,
                    close,
                    change,
                ],
            },
        ],
    }


def provider_handler(payload=None, *, error=None, primary_status=500):
    def handler(request):
        if request.url.host == "phx.unusualwhales.com":
            assert request.extensions["timeout"]["read"] == 5
            if error is not None:
                raise error("upstream timed out", request=request)
            return httpx.Response(primary_status, json=payload or {})
        return httpx.Response(200, json=scanner_payload())

    return handler


@pytest.mark.parametrize(
    "date,price_column,change_column",
    [
        ("one_day", "close", "change"),
        ("one_week", "close", "Perf.W"),
        ("one_month", "close", "Perf.1M"),
        ("ytd", "close", "Perf.YTD"),
        ("one_year", "close", "Perf.Y"),
        ("yesterday", "close[1]", "change[1]"),
        ("after_hours", "postmarket_close", "postmarket_change"),
    ],
)
async def test_fallback_requests_sp500_and_correct_period(
    date, price_column, change_column
):
    requests = []
    base_handler = provider_handler()

    def handler(request):
        requests.append(request)
        return base_handler(request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await service.get_spy_heatmap(client, date)

    import json

    body = json.loads(requests[1].content)
    assert body["symbols"] == {"symbolset": ["SYML:SP;SPX"]}
    assert body["columns"][-2:] == [price_column, change_column]
    assert body["range"][1] >= 503
    assert result["source"] == "tradingview"
    assert result["data"][0]["close"] == 180
    assert result["data"][0]["prev_close"] is None
    assert result["data"][0]["change_percent"] == 12.5
    assert result["stale"] is False
    assert summarize_spy_sectors(result)[0]["change_percent"] == 12.5


async def test_timeout_uses_scanner():
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(provider_handler(error=httpx.ReadTimeout))
    ) as client:
        result = await service.get_spy_heatmap(client)
    assert result["source"] == "tradingview"


async def test_healthy_original_provider_is_preserved():
    row = {
        "ticker": "AAPL",
        "close": "110",
        "prev_close": "100",
        "marketcap": "3000000000000",
        "call_premium": "42",
    }
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={"data": [row]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await service.get_spy_heatmap(client)
    assert len(calls) == 1
    assert result["source"] == "unusual_whales"
    assert result["data"][0]["call_premium"] == "42"
    assert summarize_spy_sectors(result)[0]["change_percent"] == pytest.approx(10)


@pytest.mark.parametrize(
    "payload",
    [
        None,
        [],
        {},
        {"data": []},
        {"data": "broken"},
        {"data": [None, {"ticker": "AAPL", "marketcap": "NaN"}]},
    ],
)
async def test_empty_or_malformed_primary_triggers_fallback(payload):
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(provider_handler(payload, primary_status=200))
    ) as client:
        result = await service.get_spy_heatmap(client)
    assert result["source"] == "tradingview"


async def test_simultaneous_panels_share_one_upstream_snapshot():
    calls = []

    async def handler(request):
        calls.append(request)
        await asyncio.sleep(0)
        return provider_handler()(request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        first, second = await asyncio.gather(
            service.get_spy_heatmap(client), service.get_spy_heatmap(client)
        )
        third = await service.get_spy_heatmap(client)
    assert len(calls) == 2  # one failed primary, one successful scanner
    assert first == second == third


async def test_ranges_have_separate_caches():
    calls = []

    def handler(request):
        calls.append(request)
        return provider_handler()(request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        await service.get_spy_heatmap(client, "one_day")
        await service.get_spy_heatmap(client, "one_year")
        await service.get_spy_heatmap(client, "one_day")
    assert len(calls) == 4


async def test_stale_cache_is_marked_and_bounded_and_failure_is_backed_off(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(service.time, "monotonic", lambda: now[0])
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(provider_handler())
    ) as client:
        saved = await service.get_spy_heatmap(client)

    calls = []

    def unavailable(request):
        calls.append(request)
        return httpx.Response(503)

    async with httpx.AsyncClient(transport=httpx.MockTransport(unavailable)) as client:
        now[0] += 301
        stale = await service.get_spy_heatmap(client)
        assert stale == {**saved, "stale": True}
        assert await service.get_spy_heatmap(client) == stale
        assert len(calls) == 2
        assert await service.get_spy_heatmap(client, "one_year") is None
        now[0] += 3600
        assert await service.get_spy_heatmap(client) is None


@pytest.mark.parametrize(
    "payload",
    [
        {},
        [],
        {"data": []},
        {"data": [None, {"d": []}, {"d": ["BAD", None, None, "NaN", 100, 10]}]},
    ],
)
async def test_both_sources_unusable_returns_none(payload):
    def handler(request):
        return (
            httpx.Response(500)
            if request.method == "GET"
            else httpx.Response(200, json=payload)
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        assert await service.get_spy_heatmap(client) is None


def test_missing_performance_stays_unknown_and_does_not_dilute_sector():
    payload = {
        "data": [
            {
                "ticker": "A",
                "sector": "Technology",
                "marketcap": 100,
                "change_percent": 10,
            },
            {"ticker": "B", "sector": "Technology", "marketcap": 900},
            {
                "ticker": "C",
                "sector": "Energy",
                "marketcap": 100,
                "change_percent": None,
            },
        ]
    }
    sectors = summarize_spy_sectors(payload)
    assert sectors[0]["change_percent"] == 10
    assert sectors[0]["market_cap"] == 1000
    assert sectors[1]["change_percent"] is None
    assert sectors[1]["subsectors"][0]["change_percent"] is None


def test_explicit_return_including_zero_wins_over_daily_prices():
    payload = {
        "data": [
            {
                "ticker": "AAPL",
                "marketcap": 100,
                "change_percent": 0,
                "close": 110,
                "prev_close": 100,
            }
        ]
    }
    assert summarize_spy_sectors(payload)[0]["change_percent"] == 0


async def test_routes_return_the_same_fallback_and_metadata(async_client, monkeypatch):
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(provider_handler())
    ) as upstream:
        monkeypatch.setattr(app.state, "http_client", upstream, raising=False)
        heatmap = await async_client.get(
            "/api/spy-heatmap?date=one_week", headers={"X-API-Key": "test-api-key"}
        )
        sectors = await async_client.get(
            "/api/spy-heatmap/sectors?date=one_week",
            headers={"X-API-Key": "test-api-key"},
        )
    assert heatmap.status_code == sectors.status_code == 200
    for key in ("source", "as_of", "stale"):
        assert heatmap.json()[key] == sectors.json()[key]
    assert sectors.json()["sectors"][0]["change_percent"] == 12.5


@pytest.mark.parametrize("path", ["/api/spy-heatmap", "/api/spy-heatmap/sectors"])
async def test_routes_reject_invalid_ranges(async_client, path):
    response = await async_client.get(
        path + "?date=bad", headers={"X-API-Key": "test-api-key"}
    )
    assert response.status_code == 400


@pytest.mark.parametrize("path", ["/api/spy-heatmap", "/api/spy-heatmap/sectors"])
async def test_routes_report_unavailable_when_both_providers_fail(
    async_client, monkeypatch, path
):
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(503))
    ) as upstream:
        monkeypatch.setattr(app.state, "http_client", upstream, raising=False)
        response = await async_client.get(path, headers={"X-API-Key": "test-api-key"})
    assert response.status_code == 503
