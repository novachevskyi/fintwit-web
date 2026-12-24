"""Bounded, key-free Arctic Shift archive access (not Reddit's hot listing).

Only public submissions are collected. Failed/partial attempts never replace
the last successful cache, and trend analysis never consumes fallback data.
"""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import math
import os
import re
import time
from pathlib import Path
from typing import Any, Iterable

import httpx

logger = logging.getLogger(__name__)
BASE_URL = "https://arctic-shift.photon-reddit.com"
SOURCE_NOTE = (
    "Arctic Shift public archive, newest first. Collection can be delayed or "
    "interrupted; coverage is not guaranteed. Recent votes/comments may be "
    "incomplete for roughly 36 hours. Posts only; comments are not analyzed."
)


class ArchiveUnavailable(RuntimeError):
    pass


def _iso(value: float | None) -> str | None:
    from datetime import datetime, timezone

    return datetime.fromtimestamp(value, timezone.utc).isoformat() if value else None


def _number(value: Any) -> float:
    try:
        result = float(value)
        return result if math.isfinite(result) else 0.0
    except (ValueError, TypeError):
        return 0.0


def _public_post(row: Any, subreddit: str, now: float) -> bool:
    return (
        isinstance(row, dict)
        and bool(re.fullmatch(r"[a-z0-9]+", str(row.get("id", ""))))
        and str(row.get("subreddit", "")).lower() == subreddit.lower()
        and bool(str(row.get("title") or "").strip())
        and 0 < _number(row.get("created_utc")) <= now + 60
        and not row.get("removed_by_category")
        and row.get("selftext") not in ("[removed]", "[deleted]")
        and row.get("author") != "[deleted]"
        and not row.get("stickied")
    )


class ArcticShiftArchive:
    def __init__(
        self,
        client: httpx.AsyncClient | None = None,
        *,
        cache_path: Path | None = None,
        max_pages: int = 10,
        cache_seconds: int = 900,
    ):
        self._client = client
        self._owns_client = client is None
        self.cache_path = cache_path
        self.max_pages = max(1, min(max_pages, 20))
        self.cache_seconds = cache_seconds
        self.cache: dict[str, dict] = {}
        self.health: dict[str, dict] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._request_lock = asyncio.Lock()
        self._last_request = 0.0
        self._rate_limited_until = 0.0
        if cache_path and cache_path.exists():
            try:
                payload = json.loads(cache_path.read_text(encoding="utf-8"))
                if not isinstance(payload, dict):
                    raise ValueError("invalid archive cache")
                self.cache = payload.get("cache", {})
                self.health = payload.get("health", {})
                if not isinstance(self.cache, dict) or not isinstance(
                    self.health, dict
                ):
                    raise ValueError("invalid archive cache")
                for entry in self.cache.values():
                    if (
                        not isinstance(entry, dict)
                        or not isinstance(entry.get("posts"), list)
                        or not _number(entry.get("checked_at"))
                        or not _number(entry.get("hours"))
                        or "complete" not in entry
                    ):
                        raise ValueError("invalid archive cache entry")
                if not all(isinstance(entry, dict) for entry in self.health.values()):
                    raise ValueError("invalid archive health")
            except (OSError, ValueError, TypeError):
                self.cache, self.health = {}, {}
                logger.warning("[reddit] could not read archive cache")

    def _persist(self) -> None:
        if self.cache_path is None:
            return
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.cache_path.with_suffix(".tmp")
            temporary.write_text(
                json.dumps({"cache": self.cache, "health": self.health}),
                encoding="utf-8",
            )
            temporary.replace(self.cache_path)
        except OSError:
            logger.warning("[reddit] could not save archive cache", exc_info=True)

    async def _request(self, params: dict) -> list[dict]:
        if self._client is None:
            self._client = httpx.AsyncClient(
                headers={
                    "User-Agent": "fintwit-web/0.1 (public Reddit archive reader)"
                },
                follow_redirects=False,
            )
        # Serial requests, at most two per second, including concurrent UI calls.
        async with self._request_lock:
            if time.time() < self._rate_limited_until:
                raise ArchiveUnavailable(
                    "Arctic Shift rate limited; waiting before retry"
                )
            await asyncio.sleep(max(0, 0.5 - (time.monotonic() - self._last_request)))
            self._last_request = time.monotonic()
            response = await self._client.get(
                f"{BASE_URL}/api/posts/search",
                params=params,
                timeout=httpx.Timeout(25.0, connect=10.0),
            )
            if response.status_code == 429:
                delay = _number(response.headers.get("X-RateLimit-Reset")) or 900
                self._rate_limited_until = time.time() + max(60, delay)
                raise ArchiveUnavailable(
                    "Arctic Shift rate limited; collection will retry later"
                )
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict) or not isinstance(
                payload.get("data"), list
            ):
                raise ArchiveUnavailable("Arctic Shift returned an unexpected response")
            return payload["data"]

    async def collect(
        self, subreddit: str, *, hours: float = 48, fallback: bool = False
    ) -> dict:
        if not re.fullmatch(r"[A-Za-z0-9_]{3,32}", subreddit):
            raise ValueError("Invalid subreddit")
        key = subreddit.lower()
        async with self._locks.setdefault(key, asyncio.Lock()):
            now = time.time()
            previous = self.cache.get(key)
            health = self.health.setdefault(key, {})
            if (
                previous
                and now - previous["checked_at"] < self.cache_seconds
                and previous["hours"] >= hours
            ):
                return copy.deepcopy(previous)
            if now < health.get("retry_at", 0):
                if fallback and previous:
                    return copy.deepcopy(previous)
                raise ArchiveUnavailable(health.get("error") or "Archive retry pending")
            health.update(attempt_at=now)
            after, before = int(now - hours * 3600), int(now)
            rows: dict[str, dict] = {}
            complete = False
            invalid = 0
            try:
                for _ in range(self.max_pages):
                    page = await self._request(
                        {
                            "subreddit": key,
                            "after": after,
                            "before": before,
                            "limit": 100,
                            "sort": "desc",
                        }
                    )
                    timestamps = [
                        _number(row.get("created_utc"))
                        for row in page
                        if isinstance(row, dict)
                    ]
                    timestamps = [t for t in timestamps if 0 < t <= before]
                    for row in page:
                        if _public_post(row, key, now):
                            if after <= _number(row["created_utc"]) <= now:
                                clean = dict(row)
                                for field in ("score", "num_comments", "created_utc"):
                                    clean[field] = int(_number(clean.get(field)))
                                clean["upvote_ratio"] = _number(
                                    clean.get("upvote_ratio")
                                )
                                if not clean.get("permalink"):
                                    clean["permalink"] = (
                                        f"/r/{key}/comments/{clean['id']}/"
                                    )
                                rows[row["id"]] = clean
                        elif not isinstance(row, dict) or not _number(
                            row.get("created_utc")
                        ):
                            invalid += 1
                    if len(page) < 100:
                        complete = True
                        break
                    if not timestamps or min(timestamps) >= before:
                        # A broken/non-advancing cursor cannot silently claim full coverage.
                        break
                    before = int(min(timestamps))
                    # Overlap a second to retain boundary submissions, then deduplicate by id.
                    before += 1
                if invalid:
                    complete = False
                result = {
                    "checked_at": now,
                    "hours": hours,
                    "complete": complete,
                    "posts": sorted(
                        rows.values(),
                        key=lambda p: _number(p["created_utc"]),
                        reverse=True,
                    ),
                }
                self.cache[key] = result
                health.update(success_at=now, error=None, retry_at=0)
                self._persist()
                return copy.deepcopy(result)
            except (httpx.HTTPError, ValueError, TypeError, ArchiveUnavailable) as exc:
                # Never cache a page fragment as a successful collection.
                message = (
                    f"Arctic Shift HTTP {exc.response.status_code}"
                    if isinstance(exc, httpx.HTTPStatusError)
                    else f"Arctic Shift collection failed ({type(exc).__name__}): {exc}"
                )
                health.update(
                    error=message,
                    retry_at=max(time.time() + 60, self._rate_limited_until),
                )
                self._persist()
                if fallback and previous:
                    return copy.deepcopy(previous)
                raise ArchiveUnavailable(message) from exc

    def metadata(self, subreddits: Iterable[str]) -> dict:
        now = time.time()
        warnings: list[str] = []
        details = []
        for name in dict.fromkeys(s.lower() for s in subreddits):
            entry, health = self.cache.get(name), self.health.get(name, {})
            newest = (
                entry["posts"][0]["created_utc"] if entry and entry["posts"] else None
            )
            state = "ok" if entry else "waiting"
            if health.get("error"):
                state = "unavailable"
                warnings.append(
                    f"r/{name}: {health['error']}. Showing saved data when available."
                )
            if entry:
                if now - entry["checked_at"] > max(1800, self.cache_seconds * 2):
                    state = "stale"
                    warnings.append(
                        f"r/{name}: collection has not succeeded for over 30 minutes; saved posts may be stale."
                    )
                if not entry["complete"]:
                    warnings.append(
                        f"r/{name}: archive sample reached its collection limit or had invalid records; coverage is partial."
                    )
                if newest is None or now - _number(newest) > 21600:
                    if state == "ok":
                        state = "delayed"
                    warnings.append(
                        f"r/{name}: no usable post newer than 6 hours. The community may be quiet or the archive delayed."
                    )
            details.append(
                {
                    "subreddit": name,
                    "state": state,
                    "last_success_at": _iso(entry["checked_at"]) if entry else None,
                    "last_attempt_at": _iso(health.get("attempt_at")),
                    "newest_post_at": _iso(_number(newest)),
                    "complete": entry["complete"] if entry else False,
                    "posts": len(entry["posts"]) if entry else 0,
                }
            )
        return {
            "provider": "arctic_shift",
            "label": "Arctic Shift archive",
            "note": SOURCE_NOTE,
            "state": "warning"
            if warnings
            else (
                "ok"
                if details and all(d["state"] == "ok" for d in details)
                else "waiting"
            ),
            "warnings": warnings,
            "subreddits": details,
            "comparison_available": bool(details)
            and all(d["complete"] and d["state"] == "ok" for d in details),
        }

    async def close(self) -> None:
        if self._client is not None and self._owns_client:
            await self._client.aclose()
            self._client = None


_archive: ArcticShiftArchive | None = None


def archive_enabled() -> bool:
    return os.getenv("REDDIT_SOURCE", "arctic_shift").lower() == "arctic_shift"


def get_archive() -> ArcticShiftArchive:
    global _archive
    if _archive is None:
        _archive = ArcticShiftArchive(
            cache_path=Path(__file__).resolve().parents[2]
            / ".local"
            / "reddit-archive-cache.json",
            max_pages=int(os.getenv("REDDIT_ARCHIVE_MAX_PAGES", "10")),
            cache_seconds=max(60, int(os.getenv("REDDIT_TREND_INTERVAL", "900"))),
        )
    return _archive


class ArcticShiftClient:
    """The analyzer package's client interface, using the shared archive collector."""

    def __init__(self, archive: ArcticShiftArchive):
        self.archive = archive
        self.last_source: dict = {}

    async def fetch_posts(
        self, subreddit: str, *, limit=50, max_age_hours=None, **_
    ) -> list:
        from reddit_stock_analyzer.client import normalize_submission

        result = await self.archive.collect(subreddit, hours=max_age_hours or 48)
        self.last_source = self.archive.metadata([subreddit])
        return [normalize_submission(p, subreddit) for p in result["posts"][:limit]]

    async def fetch_many(
        self, subreddits: Iterable[str], *, max_age_hours=None, **_
    ) -> list:
        from reddit_stock_analyzer.client import normalize_submission

        targets = list(dict.fromkeys(s.lower() for s in subreddits))
        posts: dict[str, Any] = {}
        failures = []
        for name in targets:
            try:
                result = await self.archive.collect(name, hours=max_age_hours or 48)
            except ArchiveUnavailable as exc:
                failures.append(str(exc))
                continue
            for row in result["posts"]:
                post = normalize_submission(row, name)
                posts[post.id] = post
        self.last_source = self.archive.metadata(targets)
        if len(failures) == len(targets):
            raise ArchiveUnavailable("; ".join(dict.fromkeys(failures)))
        return sorted(posts.values(), key=lambda p: p.created_utc, reverse=True)

    async def close(self) -> None:
        await self.archive.close()
