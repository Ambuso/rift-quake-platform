"""Gold: daily earthquake counts by region and magnitude band."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from quakes.config import EAST_AFRICAN_RIFT, REGION_GLOBAL, REGION_RIFT
from quakes.silver import QuakeEvent

# Lower bound (inclusive) and label, highest first. Labels follow the usual
# "micro / minor / light / moderate / strong+" split used in USGS summaries.
MAGNITUDE_BANDS: tuple[tuple[float, str], ...] = (
    (6.0, "6.0+"),
    (5.0, "5.0-5.9"),
    (4.0, "4.0-4.9"),
    (2.5, "2.5-3.9"),
    (float("-inf"), "<2.5"),
)
UNKNOWN_BAND = "unknown"


@dataclass(frozen=True)
class GoldRow:
    day: date
    region: str
    magnitude_band: str
    event_count: int
    max_magnitude: float | None


def magnitude_band(magnitude: float | None) -> str:
    if magnitude is None:
        return UNKNOWN_BAND
    for lower, label in MAGNITUDE_BANDS:
        if magnitude >= lower:
            return label
    return UNKNOWN_BAND  # pragma: no cover - the last band is -inf


def regions_for(event: QuakeEvent) -> list[str]:
    regions = [REGION_GLOBAL]
    if event.in_bbox(EAST_AFRICAN_RIFT):
        regions.append(REGION_RIFT)
    return regions


def summarise(events: Iterable[QuakeEvent], window_start: date, window_end: date) -> list[GoldRow]:
    """Count earthquakes per UTC day, region and magnitude band.

    Only ``event_type == "earthquake"`` counts: the feed also carries quarry
    blasts, explosions and ice quakes. Days outside ``[window_start,
    window_end]`` are ignored so a rebuild only touches its own window.
    """
    counts: dict[tuple[date, str, str], int] = {}
    max_mag: dict[tuple[date, str, str], float | None] = {}
    for event in events:
        if event.event_type != "earthquake":
            continue
        day = event.event_time.date()
        if not window_start <= day <= window_end:
            continue
        band = magnitude_band(event.magnitude)
        for region in regions_for(event):
            key = (day, region, band)
            counts[key] = counts.get(key, 0) + 1
            if event.magnitude is not None:
                prev = max_mag.get(key)
                max_mag[key] = event.magnitude if prev is None else max(prev, event.magnitude)
            else:
                max_mag.setdefault(key, None)
    return [
        GoldRow(day=d, region=r, magnitude_band=b, event_count=n, max_magnitude=max_mag[(d, r, b)])
        for (d, r, b), n in sorted(counts.items())
    ]
