import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from app.services.arctic_shift import (
    ArcticShiftArchive,
    ArcticShiftClient,
    ArchiveUnavailable,
)
from app.services import reddit_service


def post(index=1, **kwargs):
    return {
        "id": f"{index:x}",
        "subreddit": "stocks",
        "title": "NVDA earnings",
        "selftext": "Positive outlook",
        "author": "trader",
        "score": 1,
        "created_utc": int(time.time()) - index,
        "permalink": f"/r/stocks/comments/{index:x}/",
        **kwargs,
    }


def archive(handler, **kwargs):
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return ArcticShiftArchive(client, **kwargs)


@pytest.mark.asyncio
async def test_filters_removed_deleted_stickied_and_deduplicates(tmp_path):
    rows = [
        post(),
        post(),
        post(2, removed_by_category="moderator"),
        post(3, selftext="[removed]"),
        post(4, author="[deleted]"),
        post(5, stickied=True),
        post(6, subreddit="other"),
        post(7, created_utc=time.time() + 3600),
    ]
    service = archive(
        lambda _: httpx.Response(200, json={"data": rows}),
        cache_path=tmp_path / "archive.json",
    )
    result = await service.collect("stocks")
    assert [p["id"] for p in result["posts"]] == ["1"]
    restored = ArcticShiftArchive(cache_path=tmp_path / "archive.json")
    assert restored.cache["stocks"]["posts"] == result["posts"]


@pytest.mark.asyncio
async def test_pages_cover_baseline_and_filter_outside_window():
    calls = []
    first = [post(i) for i in range(1, 101)]
    baseline = post(101, created_utc=int(time.time()) - 30 * 3600)

    def handle(request):
        calls.append(dict(request.url.params))
        return httpx.Response(
            200, json={"data": first if len(calls) == 1 else [first[-1], baseline]}
        )

    service = archive(handle)
    result = await service.collect("stocks")
    assert result["complete"]
    assert len(result["posts"]) == 101
    assert int(calls[1]["before"]) == first[-1]["created_utc"] + 1
    assert "after" in calls[0]
    assert service.metadata(["stocks"])["comparison_available"]


@pytest.mark.asyncio
async def test_page_cap_marks_partial_instead_of_fake_full_coverage():
    service = archive(
        lambda _: httpx.Response(200, json={"data": [post(i) for i in range(1, 101)]}),
        max_pages=1,
    )
    assert not (await service.collect("stocks"))["complete"]
    status = service.metadata(["stocks"])
    assert not status["comparison_available"]
    assert any("partial" in warning for warning in status["warnings"])


@pytest.mark.asyncio
async def test_failure_preserves_good_cache_but_analysis_does_not_use_fallback(
    tmp_path,
):
    failing = False

    def handle(_):
        return (
            httpx.Response(503)
            if failing
            else httpx.Response(200, json={"data": [post()]})
        )

    service = archive(handle, cache_seconds=0, cache_path=tmp_path / "archive.json")
    good = await service.collect("stocks")
    failing = True
    cached = await service.collect("stocks", fallback=True)
    assert cached == good
    with pytest.raises(ArchiveUnavailable):
        await service.collect("stocks")
    assert service.cache["stocks"]["checked_at"] == good["checked_at"]
    restored = ArcticShiftArchive(cache_path=tmp_path / "archive.json")
    assert restored.metadata(["stocks"])["state"] == "warning"


@pytest.mark.asyncio
async def test_page_failure_does_not_save_a_successful_fragment():
    count = 0

    def handle(_):
        nonlocal count
        count += 1
        return (
            httpx.Response(200, json={"data": [post(i) for i in range(1, 101)]})
            if count == 1
            else httpx.Response(502)
        )

    service = archive(handle)
    with pytest.raises(ArchiveUnavailable):
        await service.collect("stocks")
    assert not service.cache


@pytest.mark.asyncio
@pytest.mark.parametrize("payload", [{"data": {}}, {"error": "timeout"}, [post()]])
async def test_invalid_api_shape_is_a_visible_failure(payload):
    service = archive(lambda _: httpx.Response(200, json=payload))
    with pytest.raises(ArchiveUnavailable):
        await service.collect("stocks")
    assert service.metadata(["stocks"])["warnings"]


@pytest.mark.asyncio
async def test_rate_limit_is_respected_across_communities():
    calls = []

    def handle(request):
        calls.append(request)
        return httpx.Response(429, headers={"X-RateLimit-Reset": "120"})

    service = archive(handle)
    for name in ("stocks", "options"):
        with pytest.raises(ArchiveUnavailable):
            await service.collect(name)
    assert len(calls) == 1
    assert service.metadata(["stocks", "options"])["state"] == "warning"


@pytest.mark.asyncio
async def test_timeout_is_visible_and_sets_retry():
    def handle(request):
        raise httpx.ReadTimeout("test timeout", request=request)

    service = archive(handle)
    with pytest.raises(ArchiveUnavailable):
        await service.collect("stocks")
    assert service.health["stocks"]["retry_at"] > time.time()
    assert "ReadTimeout" in service.metadata(["stocks"])["warnings"][0]


def test_stale_collection_and_quiet_or_delayed_source_are_distinct():
    service = ArcticShiftArchive()
    service.cache["stocks"] = {
        "checked_at": time.time() - 4000,
        "hours": 48,
        "complete": True,
        "posts": [post(created_utc=time.time() - 25000)],
    }
    messages = service.metadata(["stocks"])["warnings"]
    assert any("stale" in message for message in messages)
    assert any("quiet or the archive delayed" in message for message in messages)


def test_invalid_disk_cache_recovers_instead_of_breaking_startup(tmp_path):
    path = tmp_path / "cache.json"
    path.write_text("[]", encoding="utf-8")
    assert ArcticShiftArchive(cache_path=path).cache == {}


@pytest.mark.asyncio
async def test_status_warns_if_local_analysis_stops_progressing(
    async_client, monkeypatch
):
    import app.services.arctic_shift as source

    monkeypatch.setattr(source, "get_archive", ArcticShiftArchive)
    monkeypatch.setenv("REDDIT_SOURCE", "arctic_shift")
    with (
        patch(
            "app.api.main.REDDIT_TREND_REPO.latest_run", AsyncMock(return_value=None)
        ),
        patch("app.api.main.reddit_worker_status", return_value={"state": "scraping"}),
        patch(
            "app.api.main.reddit_trends_service.analysis_progress",
            return_value={
                "total": 100,
                "cached": 0,
                "new_done": 16,
                "new_total": 100,
                "last_progress_at": time.time() - 301,
            },
        ),
    ):
        response = await async_client.get(
            "/api/reddit/status", headers={"X-API-Key": "test-api-key"}
        )
    assert any("no progress" in warning for warning in response.json()["warnings"])


@pytest.mark.asyncio
async def test_posts_endpoint_adapter_retains_legacy_shape(monkeypatch):
    service = archive(lambda _: httpx.Response(200, json={"data": [post()]}))
    monkeypatch.setenv("REDDIT_SOURCE", "arctic_shift")
    monkeypatch.setattr(reddit_service, "get_archive", lambda: service)
    result = await reddit_service.get_reddit_hot_posts(None, "stocks", limit=1)
    assert result[0]["url"] == "https://www.reddit.com/r/stocks/comments/1/"
    assert result[0]["description"] == "Positive outlook"


@pytest.mark.asyncio
async def test_partial_community_failure_is_not_silenced(monkeypatch):
    import sys

    monkeypatch.setitem(
        sys.modules,
        "reddit_stock_analyzer.client",
        SimpleNamespace(
            normalize_submission=lambda row, _: SimpleNamespace(
                id=row["id"], created_utc=row["created_utc"]
            )
        ),
    )
    service = archive(
        lambda request: (
            httpx.Response(503)
            if request.url.params["subreddit"] == "options"
            else httpx.Response(200, json={"data": [post()]})
        )
    )
    client = ArcticShiftClient(service)
    assert len(await client.fetch_many(["stocks", "options"])) == 1
    assert not client.last_source["comparison_available"]
    assert any("options" in message for message in client.last_source["warnings"])


@pytest.mark.asyncio
async def test_status_api_warns_about_old_report_without_scraping(
    async_client, monkeypatch
):
    import app.services.arctic_shift as source

    service = ArcticShiftArchive()
    monkeypatch.setenv("REDDIT_SOURCE", "arctic_shift")
    monkeypatch.setattr(source, "get_archive", lambda: service)
    with (
        patch(
            "app.api.main.REDDIT_TREND_REPO.latest_run",
            AsyncMock(
                return_value={
                    "captured_at": "2020-01-01T00:00:00+00:00",
                    "source": {"comparison_available": False},
                }
            ),
        ),
        patch.object(service, "collect", AsyncMock()) as collect,
    ):
        response = await async_client.get(
            "/api/reddit/status", headers={"X-API-Key": "test-api-key"}
        )
    assert response.status_code == 200
    assert any("stale" in message for message in response.json()["warnings"])
    collect.assert_not_called()
