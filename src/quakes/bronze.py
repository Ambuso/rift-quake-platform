"""Bronze: fetch the USGS GeoJSON feed and keep it exactly as received."""

from __future__ import annotations

import json
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

USER_AGENT = "rift-quake-platform/0.1 (+https://github.com/Ambuso/rift-quake-platform)"


class FeedError(ValueError):
    """The feed response is not a usable USGS GeoJSON FeatureCollection."""


@dataclass(frozen=True)
class BronzeBatch:
    """One fetch of one feed. ``payload`` is the untouched JSON document."""

    feed_url: str
    fetched_at: datetime
    generated_at: datetime
    feature_count: int
    payload: dict[str, Any]


def ms_to_utc(ms: int | float) -> datetime:
    """USGS timestamps are milliseconds since the Unix epoch."""
    return datetime.fromtimestamp(ms / 1000, tz=UTC)


def validate_feed(payload: Any) -> None:
    """Raise :class:`FeedError` unless ``payload`` looks like a USGS summary feed."""
    if not isinstance(payload, dict):
        raise FeedError("feed is not a JSON object")
    if payload.get("type") != "FeatureCollection":
        raise FeedError(f"expected FeatureCollection, got {payload.get('type')!r}")
    if not isinstance(payload.get("features"), list):
        raise FeedError("feed has no 'features' list")
    generated = (payload.get("metadata") or {}).get("generated")
    if not isinstance(generated, int | float):
        raise FeedError("feed metadata has no 'generated' timestamp")


def to_bronze(payload: dict[str, Any], feed_url: str, fetched_at: datetime) -> BronzeBatch:
    validate_feed(payload)
    return BronzeBatch(
        feed_url=feed_url,
        fetched_at=fetched_at,
        generated_at=ms_to_utc(payload["metadata"]["generated"]),
        feature_count=len(payload["features"]),
        payload=payload,
    )


Opener = Callable[..., Any]


def fetch_feed(
    url: str,
    *,
    timeout: float = 30.0,
    opener: Opener = urllib.request.urlopen,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> BronzeBatch:
    """Download ``url`` and wrap it as a :class:`BronzeBatch`.

    ``opener`` and ``now`` are injectable so tests never touch the network.
    """
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with opener(request, timeout=timeout) as response:
        status = getattr(response, "status", 200)
        if status != 200:
            raise FeedError(f"{url} returned HTTP {status}")
        body = response.read()
    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        raise FeedError(f"{url} did not return JSON: {exc}") from exc
    return to_bronze(payload, feed_url=url, fetched_at=now())
