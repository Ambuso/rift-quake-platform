from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def day_feed() -> dict:
    return json.loads((FIXTURES / "all_day_sample.geojson").read_text())


@pytest.fixture
def fetched_at() -> datetime:
    # Ten minutes after the fixture's metadata.generated (2026-11-29 09:00 UTC).
    return datetime(2026, 11, 29, 9, 10, tzinfo=UTC)
