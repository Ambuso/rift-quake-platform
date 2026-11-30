"""End-to-end run of the SQL against a real PostGIS.

Skipped unless QUAKES_TEST_DSN is set. Locally:

    docker run -d --name quakes-test -e POSTGRES_PASSWORD=test -p 55432:5432 postgis/postgis:17-3.5
    QUAKES_TEST_DSN=postgresql://postgres:test@localhost:55432/postgres uv run pytest -m integration

The test drops and recreates the bronze, silver and gold schemas, so never
point it at a database you care about.
"""

from __future__ import annotations

import copy
import os
from datetime import date, datetime, timedelta

import pytest

from quakes import db
from quakes.bronze import to_bronze
from quakes.checks import check_parity
from quakes.gold import summarise
from quakes.silver import latest_by_id, parse_features

DSN = os.environ.get("QUAKES_TEST_DSN")
pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not DSN, reason="QUAKES_TEST_DSN not set"),
]


@pytest.fixture
def conn():
    with db.connect(DSN) as connection:
        connection.execute("DROP SCHEMA IF EXISTS gold, silver, bronze CASCADE")
        db.apply_schema(connection)
        db.apply_schema(connection)  # DDL must be idempotent
        connection.commit()
        yield connection


def _load(conn, payload, fetched_at):
    batch = to_bronze(payload, feed_url="fixture://all_day", fetched_at=fetched_at)
    batch_id = db.insert_bronze(conn, batch)
    db.upsert_silver(conn, latest_by_id(parse_features(batch.payload)), batch_id)
    conn.commit()
    return batch_id


def _magnitude(conn, event_id):
    return conn.execute(
        "SELECT magnitude::float8 FROM silver.events WHERE event_id = %s", (event_id,)
    ).fetchone()[0]


def test_bronze_round_trip(conn, day_feed, fetched_at):
    batch_id = _load(conn, day_feed, fetched_at)
    loaded = db.load_bronze(conn, batch_id)
    assert loaded.payload == day_feed
    assert loaded.feature_count == 6
    assert loaded.generated_at.isoformat().startswith("2026-11-29T09:00")


def test_silver_applies_newer_revisions_and_ignores_older(conn, day_feed, fetched_at):
    _load(conn, day_feed, fetched_at)
    assert conn.execute("SELECT count(*) FROM silver.events").fetchone()[0] == 6

    revised = copy.deepcopy(day_feed)
    afar = revised["features"][0]["properties"]
    afar["mag"] = 4.8
    afar["updated"] += 3_600_000
    revised["metadata"]["generated"] += 900_000
    _load(conn, revised, fetched_at + timedelta(minutes=15))
    assert _magnitude(conn, "us7000afar1") == 4.8

    # Replaying the original, older document must not roll the revision back.
    _load(conn, day_feed, fetched_at + timedelta(minutes=30))
    assert _magnitude(conn, "us7000afar1") == 4.8
    assert conn.execute("SELECT count(*) FROM silver.events").fetchone()[0] == 6


def test_gold_publication_is_repeatable(conn, day_feed, fetched_at):
    batch_id = _load(conn, day_feed, fetched_at)
    start, end = date(2026, 11, 28), date(2026, 11, 29)
    events = db.silver_events_between(
        conn, datetime(2026, 11, 28, tzinfo=fetched_at.tzinfo), fetched_at + timedelta(days=1)
    )
    assert len(events) == 6

    rows = summarise(events, start, end)
    for _ in range(2):
        db.replace_gold(conn, rows, start, end, batch_id)
        conn.commit()

    assert conn.execute("SELECT count(*) FROM gold.daily_counts").fetchone()[0] == 7
    assert conn.execute("SELECT count(*) FROM gold.publications").fetchone()[0] == 2
    assert db.last_publication(conn) is not None
    rift = conn.execute("SELECT event_id FROM gold.rift_events ORDER BY event_id").fetchall()
    assert [r[0] for r in rift] == ["us7000afar1", "us7000tang1"]


def test_parity_after_load(conn, day_feed, fetched_at):
    _load(conn, day_feed, fetched_at)
    bronze_ids, silver_ids = db.latest_batch_parity(conn)
    assert len(bronze_ids) == 6
    assert check_parity(bronze_ids, silver_ids).passed
