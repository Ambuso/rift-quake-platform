"""Data-quality checks. Each returns a :class:`CheckResult`; none raise.

:func:`run_gate` turns a list of results into a pass/fail decision for the
DAG's quality-gate task.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from quakes.config import MAGNITUDE_MAX, MAGNITUDE_MIN
from quakes.silver import QuakeEvent


@dataclass(frozen=True)
class CheckResult:
    name: str
    passed: bool
    detail: str

    def __str__(self) -> str:
        return f"[{'PASS' if self.passed else 'FAIL'}] {self.name}: {self.detail}"


class QualityGateError(RuntimeError):
    def __init__(self, failures: Sequence[CheckResult]):
        self.failures = list(failures)
        super().__init__("quality gate failed: " + "; ".join(str(f) for f in failures))


def _age(then: datetime, now: datetime) -> timedelta:
    return now - then


def check_freshness(generated_at: datetime, now: datetime, max_age: timedelta) -> CheckResult:
    """The feed itself must be recent: USGS stalls show up here first."""
    age = _age(generated_at, now)
    return CheckResult(
        "feed_freshness",
        age <= max_age,
        f"feed generated {_minutes(age)} ago (SLA {_minutes(max_age)})",
    )


def check_publication_lag(
    last_published_at: datetime | None, now: datetime, max_lag: timedelta
) -> CheckResult:
    """Gold must have been republished recently."""
    if last_published_at is None:
        return CheckResult("gold_publication_lag", False, "gold has never been published")
    lag = _age(last_published_at, now)
    return CheckResult(
        "gold_publication_lag",
        lag <= max_lag,
        f"last publication {_minutes(lag)} ago (SLA {_minutes(max_lag)})",
    )


def check_duplicate_ids(events: Iterable[QuakeEvent]) -> CheckResult:
    """A single feed document should list each event once."""
    dupes = sorted(i for i, n in Counter(e.event_id for e in events).items() if n > 1)
    return CheckResult(
        "duplicate_ids",
        not dupes,
        "no duplicate ids" if not dupes else f"{len(dupes)} duplicated: {', '.join(dupes[:5])}",
    )


def check_null_geometry(events: Iterable[QuakeEvent]) -> CheckResult:
    missing = sorted(e.event_id for e in events if not e.has_geometry)
    return CheckResult(
        "null_geometry",
        not missing,
        "all events have coordinates"
        if not missing
        else f"{len(missing)} without coordinates: {', '.join(missing[:5])}",
    )


def check_magnitude_range(
    events: Iterable[QuakeEvent], lo: float = MAGNITUDE_MIN, hi: float = MAGNITUDE_MAX
) -> CheckResult:
    """Magnitudes may be missing, but a present one must be physically plausible."""
    bad = sorted(
        f"{e.event_id}={e.magnitude}"
        for e in events
        if e.magnitude is not None and not lo <= e.magnitude <= hi
    )
    return CheckResult(
        "magnitude_range",
        not bad,
        f"all magnitudes within [{lo}, {hi}]" if not bad else f"out of range: {', '.join(bad[:5])}",
    )


def check_parity(bronze_ids: Iterable[str], silver_ids: Iterable[str]) -> CheckResult:
    """Every event in the latest Bronze batch must exist in Silver."""
    missing = sorted(set(bronze_ids) - set(silver_ids))
    return CheckResult(
        "bronze_silver_parity",
        not missing,
        "every bronze event is in silver"
        if not missing
        else f"{len(missing)} missing from silver: {', '.join(missing[:5])}",
    )


def batch_checks(
    events: Sequence[QuakeEvent], generated_at: datetime, now: datetime, max_age: timedelta
) -> list[CheckResult]:
    """The checks the DAG runs on every Bronze batch before it reaches Silver."""
    return [
        check_freshness(generated_at, now, max_age),
        check_duplicate_ids(events),
        check_null_geometry(events),
        check_magnitude_range(events),
    ]


def run_gate(results: Iterable[CheckResult]) -> list[CheckResult]:
    """Return the results, or raise :class:`QualityGateError` if any failed."""
    results = list(results)
    failures = [r for r in results if not r.passed]
    if failures:
        raise QualityGateError(failures)
    return results


def _minutes(delta: timedelta) -> str:
    return f"{delta.total_seconds() / 60:.0f} min"
