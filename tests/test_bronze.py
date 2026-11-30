from __future__ import annotations

import io
import json
from datetime import UTC, datetime

import pytest

from quakes.bronze import FeedError, fetch_feed, ms_to_utc, to_bronze, validate_feed


def test_ms_to_utc():
    assert ms_to_utc(1795942800000) == datetime(2026, 11, 29, 9, 0, tzinfo=UTC)


def test_to_bronze_keeps_payload_untouched(day_feed, fetched_at):
    batch = to_bronze(day_feed, feed_url="https://example.test/feed", fetched_at=fetched_at)
    assert batch.payload is day_feed
    assert batch.feature_count == 6
    assert batch.generated_at == datetime(2026, 11, 29, 9, 0, tzinfo=UTC)
    assert batch.fetched_at == fetched_at


@pytest.mark.parametrize(
    "payload, message",
    [
        ([], "not a JSON object"),
        ({"type": "Feature"}, "expected FeatureCollection"),
        ({"type": "FeatureCollection"}, "no 'features' list"),
        ({"type": "FeatureCollection", "features": []}, "no 'generated'"),
    ],
)
def test_validate_feed_rejects_bad_documents(payload, message):
    with pytest.raises(FeedError, match=message):
        validate_feed(payload)


class _FakeResponse(io.BytesIO):
    def __init__(self, body: bytes, status: int = 200):
        super().__init__(body)
        self.status = status


def test_fetch_feed_uses_injected_opener(day_feed, fetched_at):
    seen = {}

    def opener(request, timeout):
        seen["url"] = request.full_url
        seen["ua"] = request.get_header("User-agent")
        seen["timeout"] = timeout
        return _FakeResponse(json.dumps(day_feed).encode())

    batch = fetch_feed(
        "https://example.test/all_day.geojson", opener=opener, now=lambda: fetched_at
    )
    assert seen["url"] == "https://example.test/all_day.geojson"
    assert seen["ua"].startswith("rift-quake-platform/")
    assert seen["timeout"] == 30.0
    assert batch.feature_count == 6


def test_fetch_feed_rejects_non_200():
    def opener(request, timeout):
        return _FakeResponse(b"{}", status=503)

    with pytest.raises(FeedError, match="HTTP 503"):
        fetch_feed("https://example.test/x", opener=opener)


def test_fetch_feed_rejects_non_json():
    def opener(request, timeout):
        return _FakeResponse(b"<html>maintenance</html>")

    with pytest.raises(FeedError, match="did not return JSON"):
        fetch_feed("https://example.test/x", opener=opener)
