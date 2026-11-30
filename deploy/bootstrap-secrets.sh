#!/usr/bin/env bash
# Creates the secrets the charts expect, with random values, in namespace
# $NAMESPACE. Existing secrets are left alone, so re-running is safe and never
# rotates a password out from under a running database.
#
# Secrets are deliberately not in Git. In a real environment, swap this script
# for External Secrets or Sealed Secrets (see docs/decisions/0002-gitops-with-argo-cd.md).
set -euo pipefail

NAMESPACE="${NAMESPACE:-quakes}"
PG_HOST="postgis.${NAMESPACE}.svc.cluster.local"

kubectl get namespace "$NAMESPACE" >/dev/null 2>&1 || kubectl create namespace "$NAMESPACE"

exists() { kubectl -n "$NAMESPACE" get secret "$1" >/dev/null 2>&1; }
rand() { openssl rand -hex 24; }
create() {
  local name="$1"; shift
  if exists "$name"; then
    echo "secret/$name exists, leaving it"
  else
    kubectl -n "$NAMESPACE" create secret generic "$name" "$@"
  fi
}

if exists postgis-auth; then
  echo "secret/postgis-auth exists, reading passwords from it"
  AIRFLOW_PW=$(kubectl -n "$NAMESPACE" get secret postgis-auth -o jsonpath='{.data.airflow-password}' | base64 -d)
  QUAKES_PW=$(kubectl -n "$NAMESPACE" get secret postgis-auth -o jsonpath='{.data.quakes-password}' | base64 -d)
else
  AIRFLOW_PW=$(rand)
  QUAKES_PW=$(rand)
  create postgis-auth \
    --from-literal=postgres-password="$(rand)" \
    --from-literal=airflow-password="$AIRFLOW_PW" \
    --from-literal=quakes-password="$QUAKES_PW"
fi

create airflow-metadata \
  --from-literal=connection="postgresql://airflow:${AIRFLOW_PW}@${PG_HOST}:5432/airflow"
create quakes-db \
  --from-literal=dsn="postgresql://quakes:${QUAKES_PW}@${PG_HOST}:5432/quakes"
create airflow-fernet \
  --from-literal=fernet-key="$(python3 -c 'import base64,os;print(base64.urlsafe_b64encode(os.urandom(32)).decode())')"
create airflow-api-secret --from-literal=api-secret-key="$(rand)"
create airflow-jwt --from-literal=jwt-secret="$(rand)"
