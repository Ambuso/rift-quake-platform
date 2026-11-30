from __future__ import annotations

from datetime import UTC, datetime, timedelta

from quakes.health import (
    Probe,
    Status,
    evaluate_airflow_health,
    evaluate_last_success,
    overall,
)

NOW = datetime(2026, 11, 29, 9, 30, tzinfo=UTC)


def test_health_ok_ignores_missing_triggerer():
    body = {
        "metadatabase": {"status": "healthy"},
        "scheduler": {"status": "healthy", "latest_scheduler_heartbeat": "2026-11-29T09:29:58Z"},
        "triggerer": {"status": None, "latest_triggerer_heartbeat": None},
        "dag_processor": {"status": "healthy"},
    }
    assert evaluate_airflow_health(body).status is Status.OK


def test_health_critical_when_scheduler_down():
    body = {"metadatabase": {"status": "healthy"}, "scheduler": {"status": "unhealthy"}}
    probe = evaluate_airflow_health(body)
    assert probe.status is Status.CRITICAL
    assert "scheduler=unhealthy" in probe.detail


def test_health_unknown_on_unexpected_body():
    assert evaluate_airflow_health({"detail": "Not Found"}).status is Status.UNKNOWN


def test_last_success_recent():
    body = {"dag_runs": [{"end_date": "2026-11-29T09:16:00.123456Z"}], "total_entries": 1}
    probe = evaluate_last_success(body, NOW, timedelta(minutes=45), "usgs_quakes")
    assert probe.status is Status.OK
    assert "14 min ago" in probe.detail


def test_last_success_stale():
    body = {"dag_runs": [{"end_date": "2026-11-29T07:00:00Z"}]}
    assert evaluate_last_success(body, NOW, timedelta(minutes=45), "d").status is Status.CRITICAL


def test_last_success_none():
    assert evaluate_last_success({"dag_runs": []}, NOW, timedelta(minutes=45), "d").status is (
        Status.CRITICAL
    )


def test_overall_worst_wins():
    ok = Probe("a", Status.OK, "")
    unknown = Probe("b", Status.UNKNOWN, "")
    critical = Probe("c", Status.CRITICAL, "")
    assert overall([ok]) is Status.OK
    assert overall([ok, unknown]) is Status.UNKNOWN
    assert overall([unknown, critical, ok]) is Status.CRITICAL
    assert overall([]) is Status.UNKNOWN
