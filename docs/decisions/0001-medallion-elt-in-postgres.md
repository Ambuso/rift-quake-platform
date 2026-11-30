# 0001. Medallion ELT in one PostGIS database

- Status: accepted
- Date: 2026-11-30

## Context

The source is a public GeoJSON feed of a few hundred events a day. USGS
revises events after publishing them (magnitude, location, review status), so
the latest document is not the whole story, and a bad document must never
overwrite good data. Consumers want daily counts and a regional map view.

## Decision

Keep three layers in one PostgreSQL database with PostGIS:

- **Bronze** (`bronze.feed_batches`): every fetch as raw `jsonb`, append-only.
- **Silver** (`silver.events`): one typed row per event id with a PostGIS point.
  Upserts only apply a revision whose `updated` timestamp is newer, so replays
  and out-of-order batches are harmless.
- **Gold** (`gold.daily_counts`, `gold.rift_events`): rebuilt for a rolling
  7-day window in one transaction per run, plus a `gold.publications` log.

Transforms live in a plain Python package (`src/quakes`) and are unit-tested
without Airflow or a database. A quality gate between Bronze and Silver stops
bad batches.

## Consequences

- Any Silver or Gold table can be rebuilt from Bronze.
- Postgres is enough at this volume and gives spatial queries for free. At
  millions of events a day this would move to object storage and a columnar
  engine; the layer boundaries would stay the same.
- Bronze grows by ~96 rows a day and needs pruning (see the runbook).
