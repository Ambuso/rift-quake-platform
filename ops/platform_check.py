#!/usr/bin/env python3
"""Health check for the rift-quake platform.

Checks four things and prints one line each:

  airflow_health        GET /api/v2/monitor/health: metadatabase and scheduler healthy
  last_successful_run   newest successful usgs_quakes run is inside the SLA
  gold_publication_lag  gold.publications was written inside the SLA
  bronze_silver_parity  every event in the newest Bronze batch is in Silver

Exit codes (Nagios style): 0 OK, 1 WARNING, 2 CRITICAL, 3 UNKNOWN.

Examples
  # from a laptop, with port-forwards to the API server and PostGIS
  AIRFLOW_API_TOKEN=... QUAKES_DB_DSN=postgresql://quakes:...@localhost:5432/quakes \\
      python ops/platform_check.py --airflow-url http://localhost:8080

  # skip the database probes
  python ops/platform_check.py --airflow-url http://localhost:8080 --no-db

Getting a token: POST {airflow-url}/auth/token with {"username": ..., "password": ...}
or pass --username/--password and the script does it for you.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime, timedelta
from typing import Any

from quakes.checks import check_parity, check_publication_lag
from quakes.config import DAG_RUN_SLA, GOLD_PUBLICATION_SLA
from quakes.health import (
    Probe,
    Status,
    evaluate_airflow_health,
    evaluate_last_success,
    overall,
)


def _http_json(
    url: str, *, token: str | None = None, body: dict | None = None, timeout: float = 10.0
) -> Any:
    headers = {"Accept": "application/json"}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read())


def get_token(base: str, username: str, password: str) -> str:
    body = _http_json(f"{base}/auth/token", body={"username": username, "password": password})
    return body["access_token"]


def probe_health(base: str) -> Probe:
    try:
        return evaluate_airflow_health(_http_json(f"{base}/api/v2/monitor/health"))
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        return Probe("airflow_health", Status.CRITICAL, f"API unreachable: {exc}")


def probe_last_run(base: str, token: str | None, dag_id: str, now: datetime) -> Probe:
    if not token:
        return Probe("last_successful_run", Status.UNKNOWN, "no API token; pass --token")
    query = urllib.parse.urlencode({"state": "success", "order_by": "-end_date", "limit": 1})
    try:
        body = _http_json(f"{base}/api/v2/dags/{dag_id}/dagRuns?{query}", token=token)
    except urllib.error.HTTPError as exc:
        return Probe("last_successful_run", Status.UNKNOWN, f"HTTP {exc.code} from dagRuns")
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        return Probe("last_successful_run", Status.CRITICAL, f"API unreachable: {exc}")
    return evaluate_last_success(body, now, DAG_RUN_SLA, dag_id)


def probe_database(dsn: str, now: datetime) -> list[Probe]:
    from quakes import db

    try:
        with db.connect(dsn) as conn:
            last = db.last_publication(conn)
            bronze_ids, silver_ids = db.latest_batch_parity(conn)
    except Exception as exc:  # any DB failure is one CRITICAL line, not a traceback
        msg = f"database error: {exc.__class__.__name__}: {exc}".splitlines()[0]
        return [
            Probe("gold_publication_lag", Status.CRITICAL, msg),
            Probe("bronze_silver_parity", Status.CRITICAL, msg),
        ]
    lag = check_publication_lag(last, now, GOLD_PUBLICATION_SLA)
    parity = check_parity(bronze_ids, silver_ids)
    return [
        Probe(lag.name, Status.OK if lag.passed else Status.CRITICAL, lag.detail),
        Probe(parity.name, Status.OK if parity.passed else Status.WARNING, parity.detail),
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--airflow-url", default=os.environ.get("AIRFLOW_URL", "http://localhost:8080")
    )
    parser.add_argument("--dag-id", default="usgs_quakes")
    parser.add_argument("--token", default=os.environ.get("AIRFLOW_API_TOKEN"))
    parser.add_argument("--username", default=os.environ.get("AIRFLOW_USERNAME"))
    parser.add_argument("--password", default=os.environ.get("AIRFLOW_PASSWORD"))
    parser.add_argument("--dsn", default=os.environ.get("QUAKES_DB_DSN"))
    parser.add_argument("--no-db", action="store_true", help="skip the database probes")
    args = parser.parse_args(argv)

    base = args.airflow_url.rstrip("/")
    now = datetime.now(UTC)
    token = args.token
    if not token and args.username and args.password:
        try:
            token = get_token(base, args.username, args.password)
        except (urllib.error.URLError, KeyError, ValueError) as exc:
            print(f"warning: could not get an API token: {exc}", file=sys.stderr)

    probes = [probe_health(base), probe_last_run(base, token, args.dag_id, now)]
    if args.no_db:
        pass
    elif args.dsn:
        probes += probe_database(args.dsn, now)
    else:
        probes.append(Probe("database", Status.UNKNOWN, "no DSN; set QUAKES_DB_DSN or --no-db"))

    for probe in probes:
        print(probe)
    status = overall(probes)
    print(
        f"{status.name} at {now.isoformat(timespec='seconds')} "
        f"(SLAs: run {DAG_RUN_SLA // timedelta(minutes=1)} min, "
        f"gold {GOLD_PUBLICATION_SLA // timedelta(minutes=1)} min)"
    )
    return int(status)


if __name__ == "__main__":
    sys.exit(main())
