# 0002. Deploy with GitOps through Argo CD

- Status: accepted
- Date: 2026-11-30

## Context

The platform has two moving parts on Kubernetes: PostGIS and Airflow. Changes
should be reviewable, repeatable, and easy to undo, and the cluster should not
drift from what was reviewed.

## Decision

- Git is the source of truth. `deploy/argocd/root.yaml` is the only manifest
  applied by hand; it points Argo CD at `deploy/argocd/apps/`, which holds one
  Application per component (app of apps).
- Every Application syncs automatically with `prune` and `selfHeal`, so manual
  `kubectl` edits are reverted.
- Airflow uses the official Apache chart through a multi-source Application:
  the chart from `https://airflow.apache.org` at a pinned version, values from
  this repo. PostGIS uses a small chart written here, so every resource is
  visible and owned.
- Sync waves order the rollout: database (wave 0) before Airflow (wave 1).
- Secrets stay out of Git. A bootstrap script creates them once. The next step
  is External Secrets or Sealed Secrets so they are declarative too.
- The Airflow chart's random-secret generation is replaced by fixed secret
  names, so renders are identical between syncs and Argo CD shows no drift.

## Consequences

- Rollback is `git revert` and a sync (see `ops/RUNBOOK.md`, section 7).
- Helm hooks do not run under Argo CD, so the chart's migration and user jobs
  are configured as plain resources, with the migration job as a Sync hook.
- Anyone with merge rights can change production; branch protection and CI
  are the controls.
