from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta

from quakes.config import EAST_AFRICAN_RIFT
from quakes.silver import latest_by_id, parse_feature, parse_features


def test_parse_feature_types_every_field(day_feed):
    event = parse_feature(day_feed["features"][0])
    assert event.event_id == "us7000afar1"
    assert event.magnitude == 4.6
    assert event.mag_type == "mb"
    assert event.place == "48 km NE of Semera, Ethiopia"
    assert event.event_time == datetime(2026, 11, 29, 2, 40, tzinfo=UTC)
    assert event.updated_at == datetime(2026, 11, 29, 3, 40, tzinfo=UTC)
    assert (event.longitude, event.latitude, event.depth_km) == (41.32, 12.05, 10.0)
    assert event.status == "reviewed"
    assert event.event_type == "earthquake"
    assert event.tsunami is False
    assert event.significance == 326


def test_parse_feature_keeps_missing_magnitude(day_feed):
    event = parse_feature(day_feed["features"][5])
    assert event.event_id == "nc75nomag"
    assert event.magnitude is None
    assert event.significance is None


def test_parse_feature_keeps_missing_geometry_as_none(day_feed):
    feature = dict(day_feed["features"][0], geometry=None)
    event = parse_feature(feature)
    assert event.longitude is None and event.latitude is None
    assert not event.has_geometry
    assert not event.in_bbox(EAST_AFRICAN_RIFT)


def test_updated_defaults_to_time_when_absent(day_feed):
    feature = day_feed["features"][0]
    feature["properties"].pop("updated")
    event = parse_feature(feature)
    assert event.updated_at == event.event_time


def test_rift_bbox_membership(day_feed):
    events = {e.event_id: e for e in parse_features(day_feed)}
    assert events["us7000afar1"].in_bbox(EAST_AFRICAN_RIFT)
    assert events["us7000tang1"].in_bbox(EAST_AFRICAN_RIFT)
    assert not events["ak0260xyz"].in_bbox(EAST_AFRICAN_RIFT)
    assert not events["us7000chile"].in_bbox(EAST_AFRICAN_RIFT)


def test_latest_by_id_keeps_newest_revision(day_feed):
    events = parse_features(day_feed)
    original = events[0]
    revised = replace(original, magnitude=4.8, updated_at=original.updated_at + timedelta(hours=2))
    stale = replace(original, magnitude=4.1, updated_at=original.updated_at - timedelta(hours=1))

    result = latest_by_id([stale, *events, revised])

    by_id = {e.event_id: e for e in result}
    assert len(result) == len(events)
    assert by_id[original.event_id].magnitude == 4.8


def test_latest_by_id_tie_keeps_first_seen(day_feed):
    original = parse_features(day_feed)[0]
    same_time = replace(original, place="different text, same revision time")
    assert latest_by_id([original, same_time])[0].place == original.place


def test_latest_by_id_orders_by_event_time(day_feed):
    result = latest_by_id(parse_features(day_feed))
    times = [e.event_time for e in result]
    assert times == sorted(times)
