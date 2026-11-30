-- Bronze: every feed fetch, stored exactly as received.
-- Nothing downstream edits these rows, so any Silver or Gold table can be
-- rebuilt from here.
CREATE SCHEMA IF NOT EXISTS bronze;

CREATE TABLE IF NOT EXISTS bronze.feed_batches (
    batch_id      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    feed_url      text        NOT NULL,
    fetched_at    timestamptz NOT NULL,
    generated_at  timestamptz NOT NULL,  -- metadata.generated from USGS
    feature_count integer     NOT NULL CHECK (feature_count >= 0),
    payload       jsonb       NOT NULL
);

CREATE INDEX IF NOT EXISTS feed_batches_fetched_at_idx
    ON bronze.feed_batches (fetched_at DESC);
