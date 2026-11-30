from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from quakes.checks import (
    QualityGateError,
    batch_checks,
    check_duplicate_ids,
    check_freshness,
    check_magnitude_range,
    check_null_geometry,
    check_parity,
    check_publication_lag,
    run_gate,
)
from quakes.silver import parse_features

NOW = datetime(2026, 11, 29, 9, 10, tzinfo=UTC)
SLA = timedelta(minutes=30)


def test_freshness_passes_inside_sla():
    assert check_freshness(NOW - timedelta(minutes=10), NOW, SLA).passed


def test_freshness_fails_outside_sla():
    result = check_freshness(NOW - timedelta(minutes=31), NOW, SLA)
    assert not result.passed
    assert "31 min" in result.detail


def test_publication_lag_never_published():
    result = check_publication_lag(None, NOW, SLA)
    assert not result.passed
    assert "never" in result.detail


def test_publication_lag_boundaries():
    assert check_publication_lag(NOW - SLA, NOW, SLA).passed
    assert not check_publication_lag(NOW - SLA - timedelta(seconds=1), NOW, SLA).passed


def test_duplicate_ids(day_feed):
    events = parse_features(day_feed)
    assert check_duplicate_ids(events).passed
    result = check_duplicate_ids([*events, events[0]])
    assert not result.passed
    assert "us7000afar1" in result.detail


def test_null_geometry(day_feed):
    events = parse_features(day_feed)
    assert check_null_geometry(events).passed
    broken = replace(events[1], longitude=None, latitude=None)
    result = check_null_geometry([events[0], broken])
    assert not result.passed
    assert broken.event_id in result.detail


def test_magnitude_range_allows_missing_but_not_absurd(day_feed):
    events = parse_features(day_feed)  # includes a null magnitude
    assert check_magnitude_range(events).passed
    absurd = replace(events[0], magnitude=12.5)
    assert not check_magnitude_range([absurd]).passed
    assert not check_magnitude_range([replace(events[0], magnitude=-3.0)]).passed


def test_parity():
    assert check_parity(["a", "b"], ["b", "a", "c"]).passed
    result = check_parity(["a", "b", "c"], ["a"])
    assert not result.passed
    assert "2 missing" in result.detail


def test_gate_passes_on_clean_batch(day_feed):
    events = parse_features(day_feed)
    generated = NOW - timedelta(minutes=10)
    results = run_gate(batch_checks(events, generated, NOW, SLA))
    assert all(r.passed for r in results)
    assert {r.name for r in results} == {
        "feed_freshness",
        "duplicate_ids",
        "null_geometry",
        "magnitude_range",
    }


def test_gate_raises_with_every_failure(day_feed):
    events = parse_features(day_feed)
    bad = [*events, replace(events[0], longitude=None, latitude=None)]
    stale = NOW - timedelta(hours=2)
    with pytest.raises(QualityGateError) as excinfo:
        run_gate(batch_checks(bad, stale, NOW, SLA))
    names = {f.name for f in excinfo.value.failures}
    assert names == {"feed_freshness", "duplicate_ids", "null_geometry"}
