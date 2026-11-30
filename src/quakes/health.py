"""Evaluation logic for ops/platform_check.py, kept pure so it is unit-tested.

Exit codes follow the Nagios convention so the check drops into any
monitoring system: 0 OK, 1 WARNING, 2 CRITICAL, 3 UNKNOWN.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import IntEnum
from typing import Any


class Status(IntEnum):
    OK = 0
    WARNING = 1
    CRITICAL = 2
    UNKNOWN = 3


@dataclass(frozen=True)
class Probe:
    name: str
    status: Status
    detail: str

    def __str__(self) -> str:
        return f"{self.status.name:<8} {self.name}: {self.detail}"


def parse_iso(value: str) -> datetime:
    # Airflow returns e.g. "2026-11-30T09:15:02.123456Z"
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def evaluate_airflow_health(body: dict[str, Any]) -> Probe:
    """Read the body of ``GET /api/v2/monitor/health``."""
    components = {
        name: (info or {}).get("status")
        for name, info in body.items()
        if isinstance(info, dict) and "status" in info
    }
    if not components:
        return Probe("airflow_health", Status.UNKNOWN, "health response had no components")
    # The triggerer reports "unhealthy"/null when it is not deployed; it is optional here.
    required = {k: v for k, v in components.items() if k in {"metadatabase", "scheduler"}}
    unhealthy = sorted(k for k, v in required.items() if v != "healthy")
    detail = ", ".join(f"{k}={v}" for k, v in sorted(components.items()))
    if unhealthy:
        return Probe("airflow_health", Status.CRITICAL, detail)
    return Probe("airflow_health", Status.OK, detail)


def evaluate_last_success(
    body: dict[str, Any], now: datetime, max_age: timedelta, dag_id: str
) -> Probe:
    """Read ``GET /api/v2/dags/{dag_id}/dagRuns?state=success&order_by=-end_date&limit=1``."""
    runs = body.get("dag_runs") or []
    if not runs or not runs[0].get("end_date"):
        return Probe("last_successful_run", Status.CRITICAL, f"{dag_id} has no successful run")
    age = now - parse_iso(runs[0]["end_date"])
    status = Status.OK if age <= max_age else Status.CRITICAL
    return Probe(
        "last_successful_run",
        status,
        f"{dag_id} last succeeded {age.total_seconds() / 60:.0f} min ago "
        f"(SLA {max_age.total_seconds() / 60:.0f} min)",
    )


_SEVERITY = (Status.CRITICAL, Status.UNKNOWN, Status.WARNING, Status.OK)


def overall(probes: Iterable[Probe]) -> Status:
    """Worst status wins. CRITICAL outranks UNKNOWN, which outranks WARNING."""
    seen = {p.status for p in probes}
    if not seen:
        return Status.UNKNOWN
    return next(s for s in _SEVERITY if s in seen)
