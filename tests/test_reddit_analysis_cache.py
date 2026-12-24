from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.services.reddit_analysis_cache import CachedRedditAnalyzer


@pytest.fixture
def base(monkeypatch):
    monkeypatch.setattr("app.services.reddit_analysis_cache.version", lambda _: "test")

    def result(posts):
        return [
            SimpleNamespace(
                tickers=["NVDA"],
                sentiment="bullish",
                sentiment_score=0.8,
                sentiment_confidence=0.9,
                ticker_sentiment={},
            )
            for _ in posts
        ]

    return SimpleNamespace(
        analyze=Mock(side_effect=result),
        sentiment=SimpleNamespace(_load_failed=False),
        warm_up=Mock(),
    )


def post(text="NVDA is rising", score=1):
    return SimpleNamespace(text=text, score=score)


@pytest.mark.asyncio
async def test_unchanged_text_reuses_analysis_with_current_metadata(base, tmp_path):
    analyzer = CachedRedditAnalyzer(
        base, tmp_path / "cache.json", factory=SimpleNamespace
    )
    await analyzer.analyze_async([post()])
    second = await analyzer.analyze_async([post(score=10)])
    assert base.analyze.call_count == 1
    assert second[0].post.score == 10
    assert analyzer.progress["cached"] == 1


@pytest.mark.asyncio
async def test_edited_posts_get_new_analysis_and_cache_survives_restart(base, tmp_path):
    path = tmp_path / "cache.json"
    first = CachedRedditAnalyzer(base, path, factory=SimpleNamespace)
    await first.analyze_async([post()])
    restored = CachedRedditAnalyzer(base, path, factory=SimpleNamespace)
    await restored.analyze_async([post()])
    assert base.analyze.call_count == 1
    await restored.analyze_async([post("NVDA is falling")])
    assert base.analyze.call_count == 2


@pytest.mark.asyncio
async def test_repeated_text_is_analyzed_once_and_results_keep_distinct_posts(
    base, tmp_path
):
    analyzer = CachedRedditAnalyzer(
        base, tmp_path / "cache.json", factory=SimpleNamespace
    )
    result = await analyzer.analyze_async([post(score=1), post(score=9)])
    assert len(base.analyze.call_args.args[0]) == 1
    assert [p.post.score for p in result] == [1, 9]


@pytest.mark.asyncio
async def test_missing_model_does_not_cache_fake_neutral_results(base, tmp_path):
    base.sentiment._load_failed = True
    analyzer = CachedRedditAnalyzer(
        base, tmp_path / "cache.json", factory=SimpleNamespace
    )
    with pytest.raises(RuntimeError, match="unavailable"):
        await analyzer.analyze_async([post()])
    assert not analyzer.entries


def test_corrupt_cache_is_ignored_and_can_be_rebuilt(base, tmp_path):
    path = tmp_path / "cache.json"
    path.write_text("[]", encoding="utf-8")
    assert CachedRedditAnalyzer(base, path).entries == {}
