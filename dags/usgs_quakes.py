"""
### usgs_quakes

Pulls the USGS "all earthquakes, past day" feed every 15 minutes and moves it
through three layers in PostGIS:

1. **migrate_schema** applies the idempotent DDL in `sql/`.
2. **extract_bronze** stores the raw GeoJSON document in `bronze.feed_batches`.
3. **quality_gate** checks the batch: feed freshness, duplicate ids, missing
   coordinates, magnitude range. A failure stops the run here, so neither
   Silver nor Gold sees bad data. It does not retry; the next run in 15
   minutes is the retry.
4. **load_silver** upserts one row per event id, keeping the newest USGS
   revision (`updated` timestamp).
5. **publish_gold** rebuilds the last 7 days of daily counts by region
   (global, East African Rift) and magnitude band, in one transaction, and
   records the publication.

Runbook: `ops/RUNBOOK.md`. Health check: `ops/platform_check.py`.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, time, timedelta

from airflow.sdk import dag, task

DAG_ID = "usgs_quakes"
log = logging.getLogger(__name__)

default_args = {
    "owner": "data-platform",
    "retries": 3,
    "retry_delay": timedelta(minutes=1),
    "retry_exponential_backoff": True,
    "max_retry_delay": timedelta(minutes=5),
}


@dag(
    dag_id=DAG_ID,
    schedule="*/15 * * * *",
    start_date=datetime(2026, 11, 1, tzinfo=UTC),
    catchup=False,
    max_active_runs=1,
    dagrun_timeout=timedelta(minutes=14),
    default_args=default_args,
    tags=["usgs", "medallion", "postgis"],
    doc_md=__doc__,
)
def usgs_quakes():
    # Imports of the quakes package stay inside the tasks so the DAG file
    # parses fast and never opens a DB connection at parse time.

    @task
    def migrate_schema() -> list[str]:
        from quakes import db

        with db.connect() as conn:
            applied = db.apply_schema(conn)
        log.info("applied %s", ", ".join(applied))
        return applied

    @task
    def extract_bronze() -> int:
        from quakes import db
        from quakes.bronze import fetch_feed
        from quakes.config import DAY_FEED_URL

        batch = fetch_feed(DAY_FEED_URL)
        with db.connect() as conn:
            batch_id = db.insert_bronze(conn, batch)
        log.info(
            "bronze batch %s: %s features, feed generated %s",
            batch_id,
            batch.feature_count,
            batch.generated_at.isoformat(),
        )
        return batch_id

    @task(retries=0)
    def quality_gate(batch_id: int) -> int:
        from airflow.sdk.exceptions import AirflowFailException

        from quakes import checks, db
        from quakes.config import FEED_FRESHNESS_SLA
        from quakes.silver import parse_features

        with db.connect() as conn:
            batch = db.load_bronze(conn, batch_id)
        results = checks.batch_checks(
            parse_features(batch.payload),
            batch.generated_at,
            datetime.now(UTC),
            FEED_FRESHNESS_SLA,
        )
        for result in results:
            log.info("%s", result)
        try:
            checks.run_gate(results)
        except checks.QualityGateError as exc:
            # Fail without retrying: the data will not change on a retry.
            raise AirflowFailException(str(exc)) from exc
        return batch_id

    @task
    def load_silver(batch_id: int) -> int:
        from quakes import db
        from quakes.silver import latest_by_id, parse_features

        with db.connect() as conn:
            batch = db.load_bronze(conn, batch_id)
            events = latest_by_id(parse_features(batch.payload))
            sent = db.upsert_silver(conn, events, batch_id)
        log.info("silver: %s events upserted from batch %s", sent, batch_id)
        return batch_id

    @task
    def publish_gold(batch_id: int) -> int:
        from quakes import db
        from quakes.config import GOLD_WINDOW_DAYS
        from quakes.gold import summarise

        today = datetime.now(UTC).date()
        start = today - timedelta(days=GOLD_WINDOW_DAYS - 1)
        with db.connect() as conn:
            events = db.silver_events_between(
                conn,
                datetime.combine(start, time.min, UTC),
                datetime.combine(today + timedelta(days=1), time.min, UTC),
            )
            rows = summarise(events, start, today)
            published = db.replace_gold(conn, rows, start, today, batch_id)
        log.info("gold: %s rows for %s..%s", published, start, today)
        return published

    batch_id = extract_bronze()
    migrate_schema() >> batch_id
    publish_gold(load_silver(quality_gate(batch_id)))


usgs_quakes_dag = usgs_quakes()
