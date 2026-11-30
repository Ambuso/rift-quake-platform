"""Constants shared by the pipeline, the DAG and the health check."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

FEED_BASE = "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary"
# The day feed is regenerated every minute. Pulling it every 15 minutes means
# each event is seen ~96 times, so later revisions (magnitude, location,
# review status) always reach Silver.
DAY_FEED_URL = f"{FEED_BASE}/all_day.geojson"
HOUR_FEED_URL = f"{FEED_BASE}/all_hour.geojson"


@dataclass(frozen=True)
class BBox:
    """A lon/lat bounding box in WGS84 (EPSG:4326)."""

    min_lon: float
    min_lat: float
    max_lon: float
    max_lat: float

    def contains(self, lon: float, lat: float) -> bool:
        return self.min_lon <= lon <= self.max_lon and self.min_lat <= lat <= self.max_lat


# The East African Rift, from the Afar triangle down to Lake Malawi.
# Keep in sync with the gold.rift_events view in sql/030_gold.sql.
EAST_AFRICAN_RIFT = BBox(min_lon=26.0, min_lat=-16.0, max_lon=44.0, max_lat=16.0)

REGION_GLOBAL = "global"
REGION_RIFT = "east_african_rift"

# Feed must have been generated within this window for the quality gate to pass.
FEED_FRESHNESS_SLA = timedelta(minutes=30)
# Gold must have been republished within this window for the health check to pass.
GOLD_PUBLICATION_SLA = timedelta(minutes=45)
# Last successful DAG run must be newer than this.
DAG_RUN_SLA = timedelta(minutes=45)
# How many days of Gold are rebuilt from Silver on each run.
GOLD_WINDOW_DAYS = 7

# Plausible magnitude range. USGS publishes small negative magnitudes for
# micro-quakes; anything outside this range is a feed error.
MAGNITUDE_MIN = -2.0
MAGNITUDE_MAX = 10.0
