"""PostgreSQL/PostGIS access. The only module that talks to the database.

Functions here never commit. Callers open a connection with
``with connect() as conn:``, which commits when the block succeeds and rolls
back when it raises, so each Airflow task is one transaction.
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from datetime import date, datetime
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

from quakes.bronze import BronzeBatch
from quakes.gold import GoldRow
from quakes.silver import QuakeEvent

DSN_ENV = "QUAKES_DB_DSN"
SQL_DIR_ENV = "QUAKES_SQL_DIR"


def connect(dsn: str | None = None) -> psycopg.Connection:
    dsn = dsn or os.environ.get(DSN_ENV)
    if not dsn:
        raise RuntimeError(f"set {DSN_ENV} to a PostgreSQL connection string")
    return psycopg.connect(dsn)


def default_sql_dir() -> Path:
    env = os.environ.get(SQL_DIR_ENV)
    if env:
        return Path(env)
    return Path(__file__).resolve().parents[2] / "sql"


def apply_schema(conn: psycopg.Connection, sql_dir: Path | None = None) -> list[str]:
    """Run every ``*.sql`` file in name order. The DDL is idempotent."""
    files = sorted((sql_dir or default_sql_dir()).glob("*.sql"))
    if not files:
        raise FileNotFoundError(f"no .sql files in {sql_dir or default_sql_dir()}")
    for path in files:
        conn.execute(path.read_text())  # type: ignore[arg-type]
    return [p.name for p in files]


# --- Bronze -----------------------------------------------------------------


def insert_bronze(conn: psycopg.Connection, batch: BronzeBatch) -> int:
    row = conn.execute(
        """
        INSERT INTO bronze.feed_batches (feed_url, fetched_at, generated_at, feature_count, payload)
        VALUES (%s, %s, %s, %s, %s)
        RETURNING batch_id
        """,
        (
            batch.feed_url,
            batch.fetched_at,
            batch.generated_at,
            batch.feature_count,
            Jsonb(batch.payload),
        ),
    ).fetchone()
    assert row is not None
    return int(row[0])


def load_bronze(conn: psycopg.Connection, batch_id: int) -> BronzeBatch:
    row = conn.execute(
        """
        SELECT feed_url, fetched_at, generated_at, feature_count, payload
        FROM bronze.feed_batches WHERE batch_id = %s
        """,
        (batch_id,),
    ).fetchone()
    if row is None:
        raise LookupError(f"bronze batch {batch_id} not found")
    return BronzeBatch(*row)


# --- Silver -----------------------------------------------------------------

_UPSERT_SILVER = """
INSERT INTO silver.events (
    event_id, magnitude, mag_type, place, event_time, updated_at, depth_km,
    status, event_type, tsunami, significance, url, geom, source_batch_id
) VALUES (
    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
    ST_SetSRID(ST_MakePoint(%s, %s), 4326), %s
)
ON CONFLICT (event_id) DO UPDATE SET
    magnitude = EXCLUDED.magnitude,
    mag_type = EXCLUDED.mag_type,
    place = EXCLUDED.place,
    event_time = EXCLUDED.event_time,
    updated_at = EXCLUDED.updated_at,
    depth_km = EXCLUDED.depth_km,
    status = EXCLUDED.status,
    event_type = EXCLUDED.event_type,
    tsunami = EXCLUDED.tsunami,
    significance = EXCLUDED.significance,
    url = EXCLUDED.url,
    geom = EXCLUDED.geom,
    source_batch_id = EXCLUDED.source_batch_id,
    loaded_at = now()
-- Only a newer revision may overwrite. Replaying an old batch is a no-op.
WHERE silver.events.updated_at < EXCLUDED.updated_at
"""


def upsert_silver(conn: psycopg.Connection, events: Sequence[QuakeEvent], batch_id: int) -> int:
    """Insert new events and apply newer revisions. Returns the rows sent."""
    rows = [
        (
            e.event_id,
            e.magnitude,
            e.mag_type,
            e.place,
            e.event_time,
            e.updated_at,
            e.depth_km,
            e.status,
            e.event_type,
            e.tsunami,
            e.significance,
            e.url,
            e.longitude,
            e.latitude,
            batch_id,
        )
        for e in events
        if e.has_geometry
    ]
    with conn.cursor() as cur:
        cur.executemany(_UPSERT_SILVER, rows)
    return len(rows)


def silver_events_between(
    conn: psycopg.Connection, start: datetime, end: datetime
) -> list[QuakeEvent]:
    rows = conn.execute(
        """
        SELECT event_id, magnitude::float8, mag_type, place, event_time, updated_at,
               ST_X(geom), ST_Y(geom), depth_km::float8, status, event_type, tsunami,
               significance, url
        FROM silver.events
        WHERE event_time >= %s AND event_time < %s
        ORDER BY event_time, event_id
        """,
        (start, end),
    ).fetchall()
    return [QuakeEvent(*r) for r in rows]


# --- Gold -------------------------------------------------------------------


def replace_gold(
    conn: psycopg.Connection,
    rows: Sequence[GoldRow],
    window_start: date,
    window_end: date,
    source_batch_id: int | None,
) -> int:
    """Swap the Gold window in one transaction and record the publication."""
    conn.execute(
        "DELETE FROM gold.daily_counts WHERE day BETWEEN %s AND %s", (window_start, window_end)
    )
    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO gold.daily_counts (day, region, magnitude_band, event_count, max_magnitude)
            VALUES (%s, %s, %s, %s, %s)
            """,
            [(r.day, r.region, r.magnitude_band, r.event_count, r.max_magnitude) for r in rows],
        )
    conn.execute(
        """
        INSERT INTO gold.publications (window_start, window_end, row_count, source_batch_id)
        VALUES (%s, %s, %s, %s)
        """,
        (window_start, window_end, len(rows), source_batch_id),
    )
    return len(rows)


def last_publication(conn: psycopg.Connection) -> datetime | None:
    row = conn.execute("SELECT max(published_at) FROM gold.publications").fetchone()
    return row[0] if row else None


def latest_batch_parity(conn: psycopg.Connection) -> tuple[list[str], list[str]]:
    """Return (ids in the newest Bronze batch, those of them present in Silver)."""
    bronze_ids = [
        r[0]
        for r in conn.execute(
            """
            WITH latest AS (
                SELECT payload FROM bronze.feed_batches ORDER BY batch_id DESC LIMIT 1
            )
            SELECT f ->> 'id' FROM latest, jsonb_array_elements(latest.payload -> 'features') f
            """
        ).fetchall()
    ]
    silver_ids = [
        r[0]
        for r in conn.execute(
            "SELECT event_id FROM silver.events WHERE event_id = ANY(%s)", (bronze_ids,)
        ).fetchall()
    ]
    return bronze_ids, silver_ids
