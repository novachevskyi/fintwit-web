"""Reuse expensive text analysis; always attach the current post metadata."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import threading
import time
from importlib.metadata import version
from pathlib import Path

logger = logging.getLogger(__name__)
FIELDS = (
    "tickers",
    "sentiment",
    "sentiment_score",
    "sentiment_confidence",
    "ticker_sentiment",
)


class CachedRedditAnalyzer:
    def __init__(self, analyzer, path: Path, *, factory=None):
        self.base = analyzer
        self.path = path
        self.factory = factory
        self.progress: dict = {}
        self._model_lock = threading.Lock()
        self._async_lock = asyncio.Lock()
        self.signature = "v1:" + ":".join(
            version(p) for p in ("reddit-stock-analyzer", "stock-recognizer")
        )
        self.entries: dict = {}
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("invalid analysis cache")
            if payload.get("signature") == self.signature:
                self.entries = {
                    key: item
                    for key, item in payload["entries"].items()
                    if item["at"] > time.time() - 30 * 86400
                    and all(field in item["analysis"] for field in FIELDS)
                }
        except (OSError, ValueError, TypeError, KeyError):
            self.entries = {}

    def warm_up(self):
        with self._model_lock:
            self.base.warm_up()

    def _save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix(".tmp")
            temporary.write_text(
                json.dumps({"signature": self.signature, "entries": self.entries}),
                encoding="utf-8",
            )
            temporary.replace(self.path)
        except OSError:
            logger.warning("[reddit] could not save analysis cache", exc_info=True)

    def _analyze(self, posts):
        with self._model_lock:
            result = self.base.analyze(posts)
            sentiment = self.base.sentiment
            if getattr(sentiment, "_load_failed", False) or getattr(
                sentiment, "_warned_generic", False
            ):
                raise RuntimeError(
                    "Reddit sentiment model is unavailable or its labels are unsupported; saved report retained"
                )
            if len(result) != len(posts) or not any(
                p.sentiment_confidence > 0 for p in result
            ):
                raise RuntimeError(
                    "Reddit analysis returned no valid sentiment scores; saved report retained"
                )
            return result

    async def analyze_async(self, posts):
        if self.factory is None:
            from reddit_stock_analyzer.models import AnalyzedPost

            self.factory = AnalyzedPost
        async with self._async_lock:
            keys = [
                hashlib.sha256(post.text.encode("utf-8")).hexdigest() for post in posts
            ]
            missing = list(
                dict.fromkeys(key for key in keys if key not in self.entries)
            )
            inputs = dict(zip(keys, posts))
            self.progress = {
                "total": len(posts),
                "cached": len(posts) - sum(key not in self.entries for key in keys),
                "new_done": 0,
                "new_total": len(missing),
                "last_progress_at": time.time(),
            }
            for start in range(0, len(missing), 16):
                batch_keys = missing[start : start + 16]
                results = await asyncio.to_thread(
                    self._analyze, [inputs[key] for key in batch_keys]
                )
                for key, result in zip(batch_keys, results):
                    self.entries[key] = {
                        "at": time.time(),
                        "analysis": {field: getattr(result, field) for field in FIELDS},
                    }
                self._save()
                self.progress.update(
                    new_done=start + len(batch_keys), last_progress_at=time.time()
                )
                logger.info(
                    "[reddit-analysis] %d/%d new texts; %d cached posts",
                    self.progress["new_done"],
                    len(missing),
                    self.progress["cached"],
                )
            # Votes, authors and comment counts come from this fetch, never the cache.
            analyzed = [
                self.factory(post=post, **self.entries[key]["analysis"])
                for post, key in zip(posts, keys)
            ]
            self.entries = dict(
                sorted(self.entries.items(), key=lambda item: item[1]["at"])[-10000:]
            )
            self._save()
            return analyzed
