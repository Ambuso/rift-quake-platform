-- Gold: what dashboards and reports read.
CREATE SCHEMA IF NOT EXISTS gold;

-- Rebuilt for a rolling window on every run (see quakes.gold.summarise).
CREATE TABLE IF NOT EXISTS gold.daily_counts (
    day            date    NOT NULL,
    region         text    NOT NULL,  -- global | east_african_rift
    magnitude_band text    NOT NULL,  -- <2.5 | 2.5-3.9 | 4.0-4.9 | 5.0-5.9 | 6.0+ | unknown
    event_count    integer NOT NULL CHECK (event_count > 0),
    max_magnitude  numeric(4, 2),
    PRIMARY KEY (day, region, magnitude_band)
);

-- One row per successful Gold publication. The health check reads
-- max(published_at) to measure publication lag.
CREATE TABLE IF NOT EXISTS gold.publications (
    publication_id  bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    published_at    timestamptz NOT NULL DEFAULT now(),
    window_start    date        NOT NULL,
    window_end      date        NOT NULL,
    row_count       integer     NOT NULL,
    source_batch_id bigint REFERENCES bronze.feed_batches (batch_id)
);

-- Earthquakes inside the East African Rift box.
-- Keep the envelope in sync with quakes.config.EAST_AFRICAN_RIFT.
CREATE OR REPLACE VIEW gold.rift_events AS
SELECT event_id, magnitude, mag_type, place, event_time, depth_km, status, geom
FROM silver.events
WHERE event_type = 'earthquake'
  AND geom && ST_MakeEnvelope(26, -16, 44, 16, 4326);
