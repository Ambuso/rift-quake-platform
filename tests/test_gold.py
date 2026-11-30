from __future__ import annotations

from dataclasses import replace
from datetime import date

import pytest

from quakes.gold import GoldRow, magnitude_band, summarise
from quakes.silver import parse_features


@pytest.mark.parametrize(
    "magnitude, band",
    [
        (None, "unknown"),
        (-1.2, "<2.5"),
        (2.49, "<2.5"),
        (2.5, "2.5-3.9"),
        (3.99, "2.5-3.9"),
        (4.0, "4.0-4.9"),
        (5.0, "5.0-5.9"),
        (5.99, "5.0-5.9"),
        (6.0, "6.0+"),
        (9.1, "6.0+"),
    ],
)
def test_magnitude_band_edges(magnitude, band):
    assert magnitude_band(magnitude) == band


def test_summarise_counts_by_day_region_and_band(day_feed):
    rows = summarise(parse_features(day_feed), date(2026, 11, 28), date(2026, 11, 29))
    assert rows == [
        GoldRow(date(2026, 11, 28), "east_african_rift", "2.5-3.9", 1, 3.1),
        GoldRow(date(2026, 11, 28), "global", "2.5-3.9", 1, 3.1),
        GoldRow(date(2026, 11, 28), "global", "6.0+", 1, 6.2),
        GoldRow(date(2026, 11, 29), "east_african_rift", "4.0-4.9", 1, 4.6),
        GoldRow(date(2026, 11, 29), "global", "4.0-4.9", 1, 4.6),
        GoldRow(date(2026, 11, 29), "global", "<2.5", 1, 1.4),
        GoldRow(date(2026, 11, 29), "global", "unknown", 1, None),
    ]


def test_summarise_excludes_non_earthquakes(day_feed):
    rows = summarise(parse_features(day_feed), date(2026, 11, 28), date(2026, 11, 29))
    # The Utah quarry blast (M2.0 on 28 Nov) must not appear in the <2.5 band.
    assert not any(r.day == date(2026, 11, 28) and r.magnitude_band == "<2.5" for r in rows)


def test_summarise_respects_window(day_feed):
    rows = summarise(parse_features(day_feed), date(2026, 11, 29), date(2026, 11, 29))
    assert {r.day for r in rows} == {date(2026, 11, 29)}


def test_summarise_tracks_max_magnitude_within_a_bucket(day_feed):
    events = parse_features(day_feed)
    afar = events[0]

    bigger = replace(afar, event_id="us7000afar2", magnitude=4.9)
    rows = summarise([afar, bigger], date(2026, 11, 29), date(2026, 11, 29))
    rift = next(r for r in rows if r.region == "east_african_rift")
    assert (rift.event_count, rift.max_magnitude) == (2, 4.9)
