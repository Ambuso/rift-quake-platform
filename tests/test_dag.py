"""Runs ci/check_dag.py when Airflow is importable; skipped otherwise.

The default dev environment does not install Airflow (it is large and pinned
by the image). CI runs the same check inside the built Docker image.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

pytest.importorskip("airflow.sdk")

ROOT = Path(__file__).resolve().parents[1]


def test_dag_shape():
    spec = importlib.util.spec_from_file_location("check_dag", ROOT / "ci" / "check_dag.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.check(ROOT / "dags" / "usgs_quakes.py")
