# 0003. Pin container images by digest

- Status: accepted
- Date: 2026-11-30

## Context

A tag such as `0.1.0` or `latest` can be pushed again and point at different
bytes. Then the cluster may run something CI never tested, two pods of one
Deployment may run different code, and "roll back to what we had" is not
well defined.

## Decision

- The Airflow image is referenced as `repository@sha256:<digest>` in
  `deploy/airflow/values.yaml`. The chart gives the digest precedence over the tag.
- CI builds the image from `docker/Dockerfile`, prints its digest, and a
  pull request moves the digest. The tag is kept for humans.
- DAGs, the `quakes` package and the SQL are baked into the image, so a digest
  identifies the whole pipeline version. There is no git-sync sidecar.
- Third-party images are pinned to exact versions (`postgis/postgis:17-3.5`,
  Airflow chart `1.22.0`), and can move to digests the same way.

## Consequences

- Deploying a DAG change needs an image build and a values PR. That is slower
  than git-sync, and in exchange every deploy is one reviewed, revertible commit.
- A merged code change does not reach the cluster until its digest is moved, so
  `main` can be ahead of what is running. The digest in Git says exactly what is.
