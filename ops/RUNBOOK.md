# Runbook: rift-quake platform

Every entry runs **symptom → evidence → remedy**. Start with the health check;
its output names the failing probe, and each probe has a section below.

```bash
kubectl -n quakes port-forward svc/airflow-api-server 8080:8080 &
kubectl -n quakes port-forward svc/postgis 5432:5432 &
QUAKES_DB_DSN=postgresql://quakes:<pw>@localhost:5432/quakes \
  uv run python ops/platform_check.py --username admin --password <pw>
echo $?   # 0 OK, 1 WARNING, 2 CRITICAL, 3 UNKNOWN
```

The quakes password is in the `quakes-db` secret:
`kubectl -n quakes get secret quakes-db -o jsonpath='{.data.dsn}' | base64 -d`.

---

## 1. `airflow_health` CRITICAL: scheduler unhealthy

**Evidence**
- `kubectl -n quakes get pods -l component=scheduler` shows restarts or `CrashLoopBackOff`.
- `kubectl -n quakes logs statefulset/airflow-scheduler --tail=200`. With LocalExecutor
  the scheduler also runs the tasks, so task errors show up here too.
- The health body shows an old `latest_scheduler_heartbeat`.

**Remedy**
- `OOMKilled` in `kubectl describe pod`: raise `scheduler.resources.limits.memory`
  in `deploy/airflow/values.yaml`, open a PR, let Argo CD sync.
- Cannot reach the metadata DB: go to section 2.
- After a bad deploy: roll back (section 7).

## 2. `airflow_health` CRITICAL: metadatabase unhealthy

**Evidence**
- `kubectl -n quakes get pods -l app.kubernetes.io/name=postgis`: is the pod Ready?
- `kubectl -n quakes logs statefulset/postgis --tail=100`: look for `FATAL`,
  `no space left on device`, `password authentication failed`.
- `kubectl -n quakes get pvc`: check the volume is Bound.

**Remedy**
- Disk full: grow `persistence.size` (if the StorageClass allows expansion) or
  prune old Bronze batches (section 6).
- Password mismatch after someone recreated a secret: the password in
  `postgis-auth` must match the one the database was initialised with. Restore
  the old secret, or `ALTER ROLE airflow PASSWORD ...` as `postgres` and update
  `airflow-metadata` to match.

## 3. `last_successful_run` CRITICAL

**Evidence**
- Airflow UI, DAG `usgs_quakes`, Grid view: which task is red?
- Task log for that try. Each task logs one summary line.

**Remedy by failing task**

| Task | Typical cause | What to do |
|---|---|---|
| `migrate_schema` | DDL error after a change to `sql/` | Fix the SQL, or roll back (section 7). |
| `extract_bronze` | USGS down, DNS, egress blocked | It retries 3 times with backoff. Check `curl -I https://earthquake.usgs.gov` from a pod. Nothing to clean up: no row is written on failure. |
| `quality_gate` | Feed stale or malformed | See section 4. Does not retry by design. |
| `load_silver` | DB locked or full | Section 2. Re-run the failed task from the UI: the upsert is idempotent. |
| `publish_gold` | DB error mid-swap | The swap is one transaction, so Gold still holds the previous version. Clear and re-run the task. |

- If runs are not being *created* at all: the DAG may be paused, or a previous
  run is stuck holding the single slot (`max_active_runs=1`). Mark the stuck run
  failed in the UI; the next schedule tick starts a fresh one.

## 4. `quality_gate` failed

**Evidence**: the task log prints every check as `[PASS]` or `[FAIL]` with numbers.

| Failed check | Meaning | Remedy |
|---|---|---|
| `feed_freshness` | USGS has not regenerated the feed for 30+ min | Usually theirs. Check https://earthquake.usgs.gov. Runs recover on their own. |
| `duplicate_ids` | One document lists an event twice | Feed bug. Inspect: `SELECT payload FROM bronze.feed_batches WHERE batch_id = <id>`. If it persists, raise it with USGS; Silver is protected meanwhile. |
| `null_geometry` | Events without coordinates | Same as above. |
| `magnitude_range` | Magnitude outside [-2, 10] | Same as above. |

The bad batch stays in Bronze for inspection. Silver and Gold are untouched.

## 5. `gold_publication_lag` CRITICAL

**Evidence**
- `SELECT * FROM gold.publications ORDER BY publication_id DESC LIMIT 5;`
- Compare with recent runs in the UI: is the gate failing (section 4) or is
  `publish_gold` failing (section 3)?

**Remedy**: fix the upstream cause. Gold catches up on the next good run,
since every run rebuilds the whole 7-day window.

## 6. `bronze_silver_parity` WARNING

**Evidence**
- The newest Bronze batch has events Silver lacks. Normal for a few minutes
  if the latest run is between `extract_bronze` and `load_silver`, or if the
  latest batch failed the gate.
- `SELECT batch_id, fetched_at, feature_count FROM bronze.feed_batches ORDER BY batch_id DESC LIMIT 3;`

**Remedy**: if it persists past one run, check whether `load_silver` failed (section 3).

**Bronze growth**: Bronze keeps every fetch (~96 per day). To prune:
`DELETE FROM bronze.feed_batches WHERE fetched_at < now() - interval '30 days'
AND batch_id NOT IN (SELECT source_batch_id FROM silver.events UNION SELECT source_batch_id FROM gold.publications WHERE source_batch_id IS NOT NULL);`

## 7. Roll back a bad deploy

Everything the cluster runs comes from Git: chart versions, values, and the
Airflow image digest. Rolling back is reverting the commit.

```bash
git log --oneline -- deploy/                  # find the change
git revert <sha>                              # new commit that undoes it
git push origin main                          # Argo CD syncs within ~3 min
argocd app sync airflow                       # or sync now (optional)
argocd app wait airflow --health --timeout 600
```

Then re-run the health check. Notes:
- Do **not** `kubectl edit` or `helm upgrade` by hand. `selfHeal: true` reverts
  manual changes to match Git.
- A revert of a schema change in `sql/` does not drop what was created. DDL is
  additive by convention; write a new forward migration instead.
- To stop Argo CD while you investigate:
  `argocd app set airflow --sync-policy none`, and set it back to automated afterwards.
