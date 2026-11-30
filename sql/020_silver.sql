-- Silver: one row per USGS event id, holding its newest revision.
CREATE SCHEMA IF NOT EXISTS silver;

CREATE TABLE IF NOT EXISTS silver.events (
    event_id        text PRIMARY KEY,
    magnitude       numeric(4, 2),          -- NULL when USGS has not computed one yet
    mag_type        text,
    place           text,
    event_time      timestamptz NOT NULL,
    updated_at      timestamptz NOT NULL,   -- USGS revision time; upserts only move forward
    depth_km        numeric(7, 2),          -- negative = above sea level
    status          text,                   -- automatic | reviewed
    event_type      text,                   -- earthquake | quarry blast | explosion | ...
    tsunami         boolean     NOT NULL DEFAULT false,
    significance    integer,
    url             text,
    geom            geometry(Point, 4326) NOT NULL,
    source_batch_id bigint      NOT NULL REFERENCES bronze.feed_batches (batch_id),
    loaded_at       timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS events_geom_gix       ON silver.events USING gist (geom);
CREATE INDEX IF NOT EXISTS events_event_time_idx ON silver.events (event_time);
