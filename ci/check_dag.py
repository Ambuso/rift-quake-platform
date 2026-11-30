"""DAG import test. Runs wherever Airflow is installed (CI runs it in the built image).

    python ci/check_dag.py [path/to/usgs_quakes.py]

Fails if the file does not import, or if the DAG's shape drifts from what the
runbook and health check assume.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

DEFAULT = Path(__file__).resolve().parents[1] / "dags" / "usgs_quakes.py"
EXPECTED_TASKS = {"migrate_schema", "extract_bronze", "quality_gate", "load_silver", "publish_gold"}
EXPECTED_EDGES = {
    ("migrate_schema", "extract_bronze"),
    ("extract_bronze", "quality_gate"),
    ("quality_gate", "load_silver"),
    ("load_silver", "publish_gold"),
}


def check(path: Path) -> None:
    from airflow.sdk import DAG

    spec = importlib.util.spec_from_file_location("usgs_quakes_under_test", path)
    assert spec and spec.loader, f"cannot load {path}"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    dags = [v for v in vars(module).values() if isinstance(v, DAG)]
    assert len(dags) == 1, f"expected one DAG in {path}, found {len(dags)}"
    dag = dags[0]

    assert dag.dag_id == "usgs_quakes", dag.dag_id
    assert set(dag.task_dict) == EXPECTED_TASKS, sorted(dag.task_dict)
    edges = {(t.task_id, d) for t in dag.tasks for d in t.downstream_task_ids}
    assert edges == EXPECTED_EDGES, sorted(edges)
    assert dag.max_active_runs == 1
    assert dag.catchup is False
    assert dag.task_dict["quality_gate"].retries == 0, "the gate must not retry"
    assert dag.task_dict["extract_bronze"].retries == 3
    print(f"OK {dag.dag_id}: {len(dag.tasks)} tasks, edges {sorted(edges)}")


if __name__ == "__main__":
    check(Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT)
