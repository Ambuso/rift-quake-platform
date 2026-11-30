"""Silver: typed, de-duplicated events, one row per USGS event id."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from quakes.bronze import ms_to_utc
from quakes.config import BBox


@dataclass(frozen=True)
class QuakeEvent:
    event_id: str
    magnitude: float | None
    mag_type: str | None
    place: str | None
    event_time: datetime
    updated_at: datetime
    longitude: float | None
    latitude: float | None
    depth_km: float | None
    status: str | None
    event_type: str | None
    tsunami: bool
    significance: int | None
    url: str | None

    @property
    def has_geometry(self) -> bool:
        return self.longitude is not None and self.latitude is not None

    def in_bbox(self, bbox: BBox) -> bool:
        return self.has_geometry and bbox.contains(self.longitude, self.latitude)  # type: ignore[arg-type]


def _coords(feature: dict[str, Any]) -> tuple[float | None, float | None, float | None]:
    geometry = feature.get("geometry") or {}
    coords = geometry.get("coordinates") or []
    if geometry.get("type") != "Point" or len(coords) < 2:
        return None, None, None
    lon, lat = coords[0], coords[1]
    depth = coords[2] if len(coords) > 2 else None
    return lon, lat, depth


def parse_feature(feature: dict[str, Any]) -> QuakeEvent:
    """Turn one GeoJSON feature into a :class:`QuakeEvent`.

    Missing geometry is kept as ``None`` so the quality gate can count it,
    instead of the parser silently dropping the row.
    """
    props = feature.get("properties") or {}
    lon, lat, depth = _coords(feature)
    mag = props.get("mag")
    return QuakeEvent(
        event_id=str(feature["id"]),
        magnitude=float(mag) if mag is not None else None,
        mag_type=props.get("magType"),
        place=props.get("place"),
        event_time=ms_to_utc(props["time"]),
        updated_at=ms_to_utc(props.get("updated") or props["time"]),
        longitude=float(lon) if lon is not None else None,
        latitude=float(lat) if lat is not None else None,
        depth_km=float(depth) if depth is not None else None,
        status=props.get("status"),
        event_type=props.get("type"),
        tsunami=bool(props.get("tsunami")),
        significance=props.get("sig"),
        url=props.get("url"),
    )


def parse_features(payload: dict[str, Any]) -> list[QuakeEvent]:
    return [parse_feature(f) for f in payload.get("features", [])]


def latest_by_id(events: Iterable[QuakeEvent]) -> list[QuakeEvent]:
    """Keep one row per event id: the one with the newest ``updated_at``.

    On a tie the first one seen wins, which keeps the result deterministic.
    The database upsert applies the same rule, so replaying an older batch
    never overwrites a newer revision.
    """
    best: dict[str, QuakeEvent] = {}
    for event in events:
        current = best.get(event.event_id)
        if current is None or event.updated_at > current.updated_at:
            best[event.event_id] = event
    return sorted(best.values(), key=lambda e: (e.event_time, e.event_id))
