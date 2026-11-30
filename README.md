# rift-quake-platform

A production-style data platform that pulls the live USGS earthquake feed every 15 minutes into a
Bronze/Silver/Gold PostGIS warehouse, with a focus on the East African Rift. Airflow 3 runs on
Kubernetes and is deployed by Argo CD from this repo.

[![ci](https://github.com/Ambuso/rift-quake-platform/actions/workflows/ci.yml/badge.svg)](https://github.com/Ambuso/rift-quake-platform/actions/workflows/ci.yml)

## Architecture

```mermaid
flowchart LR
    usgs["USGS GeoJSON feed<br/>all_day, regenerated every minute"]

    subgraph k8s["Kubernetes namespace: quakes"]
        subgraph airflow["Airflow 3.2 (official chart, LocalExecutor)"]
            direction TB
            m[migrate_schema] --> e[extract_bronze] --> g{quality_gate} --> s[load_silver] --> p[publish_gold]
        end
        subgraph pg["PostGIS 17 (chart in this repo)"]
            direction TB
            b[("bronze.feed_batches<br/>raw jsonb")]
            sv[("silver.events<br/>1 row per event, geometry")]
            gd[("gold.daily_counts<br/>gold.rift_events")]
        end
    end

    usgs -->|every 15 min| e
    e --> b
    s --> sv
    p --> gd
    g -. fails: stops run, nothing reaches silver or gold .-> b

    git["GitHub: this repo"] -->|app of apps| argo["Argo CD"]
    argo -->|sync wave 0| pg
    argo -->|sync wave 1| airflow
    ci["GitHub Actions<br/>ruff, pytest, helm, image"] -->|image digest PR| git

    check["ops/platform_check.py"] -.->|health, run age, gold lag, parity| airflow
    check -.-> pg
```

## What it shows

| Skill | Where |
|---|---|
| Medallion ELT with idempotent loads | Silver upserts only apply a newer USGS revision, so replays are safe (`src/quakes/db.py`) |
| Data-quality gate | Freshness SLA, duplicate ids, missing geometry, magnitude range; a failure stops the run before Silver (`src/quakes/checks.py`) |
| Geospatial | PostGIS points, a GiST index, and an East African Rift view (`sql/`) |
| Airflow 3 | TaskFlow DAG, `max_active_runs=1`, retries with backoff, a gate that fails fast (`dags/usgs_quakes.py`) |
| Kubernetes and Helm | A hand-written PostGIS chart plus the official Airflow chart (`deploy/`) |
| GitOps | Argo CD app of apps, automated sync with prune and self-heal, sync waves (`deploy/argocd/`) |
| Release safety | Images pinned by digest; rollback is `git revert` (`docs/decisions/0003-pin-images-by-digest.md`) |
| Operations | A health check with Nagios exit codes and a symptom → evidence → remedy runbook (`ops/`) |
| CI | Ruff, unit tests, SQL tests against real PostGIS, Helm lint and drift check, image build with DAG import test |

## Quickstart

Needs Docker, [kind](https://kind.sigs.k8s.io), kubectl, Helm 3 and [uv](https://docs.astral.sh/uv/).

```bash
make test            # unit tests, no database needed
make integration     # SQL tests against a throwaway PostGIS container
```

**Run it on a local cluster, without Argo CD** (quickest way to see it work):

```bash
make dev-install     # kind cluster, secrets, local image, both charts via helm
make airflow-ui      # http://localhost:8080  (user admin / admin; local only)
```

**Run it the GitOps way:**

```bash
make bootstrap       # kind cluster, Argo CD, secrets, then the root Application
make argocd-ui       # https://localhost:8443, prints the admin password
```

Argo CD then deploys PostGIS and Airflow from `main`. The Airflow image comes from GHCR, pinned by
the digest in `deploy/airflow/values.yaml`. Every push to `main` builds a new image and prints its
digest in the CI run summary; deploying it is a one-line pull request that moves the digest.

**Check health:**

```bash
kubectl -n quakes port-forward svc/postgis 5432:5432 &
make airflow-ui &
QUAKES_DB_DSN=postgresql://quakes:<pw>@localhost:5432/quakes \
  uv run python ops/platform_check.py --username admin --password admin
```

## Design decisions

- [0001: Medallion ELT in one PostGIS database](docs/decisions/0001-medallion-elt-in-postgres.md)
- [0002: Deploy with GitOps through Argo CD](docs/decisions/0002-gitops-with-argo-cd.md)
- [0003: Pin container images by digest](docs/decisions/0003-pin-images-by-digest.md)

## Repository layout

| Path | What is in it |
|---|---|
| `src/quakes/` | The pipeline as a plain Python package: `bronze`, `silver`, `gold`, `checks`, `health` (all pure) and `db` (the only module that touches Postgres) |
| `tests/` | Pytest suite and a fixture feed. `test_db_integration.py` runs only when `QUAKES_TEST_DSN` is set; `test_dag.py` only when Airflow is installed |
| `sql/` | Idempotent DDL for the bronze, silver and gold schemas, applied by the DAG's first task |
| `dags/` | The `usgs_quakes` Airflow DAG |
| `docker/` | The Airflow image: base image plus the package, DAGs and SQL |
| `deploy/charts/postgis/` | Helm chart for PostGIS: StatefulSet, Services, PVC template, init script |
| `deploy/airflow/` | Values for the official Apache Airflow chart |
| `deploy/argocd/` | Root Application and one Application per component |
| `deploy/bootstrap-secrets.sh` | Creates the secrets once, outside Git |
| `ops/` | `platform_check.py` health check and `RUNBOOK.md` |
| `ci/check_dag.py` | DAG import and shape test, run inside the built image |
| `docs/decisions/` | Architecture decision records |

## Data

Source: [USGS Earthquake Hazards Program GeoJSON summary feeds](https://earthquake.usgs.gov/earthquakes/feed/v1.0/geojson.php),
public domain. The East African Rift region is a bounding box from 16°S to 16°N and 26°E to 44°E.

## License

MIT. See [LICENSE](LICENSE).
