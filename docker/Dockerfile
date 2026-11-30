# syntax=docker/dockerfile:1
#
# Custom Airflow image: the quakes package, the DAGs and the SQL are baked in,
# so a deploy is "change one image digest" and a rollback is "git revert".
#
# Build from the repo root:
#   docker build -f docker/Dockerfile -t rift-quake-airflow:dev .

ARG AIRFLOW_VERSION=3.2.2
ARG PYTHON_VERSION=3.12

FROM apache/airflow:${AIRFLOW_VERSION}-python${PYTHON_VERSION}

ARG AIRFLOW_VERSION
ARG PYTHON_VERSION

LABEL org.opencontainers.image.source="https://github.com/Ambuso/rift-quake-platform" \
      org.opencontainers.image.description="Airflow ${AIRFLOW_VERSION} with the usgs_quakes pipeline" \
      org.opencontainers.image.licenses="MIT"

# Install the package against Airflow's own constraints so nothing in the
# base image is upgraded or downgraded by accident.
COPY --chown=airflow:0 pyproject.toml /opt/quakes/pyproject.toml
COPY --chown=airflow:0 src /opt/quakes/src
RUN pip install --no-cache-dir \
      "apache-airflow==${AIRFLOW_VERSION}" \
      /opt/quakes \
      --constraint "https://raw.githubusercontent.com/apache/airflow/constraints-${AIRFLOW_VERSION}/constraints-${PYTHON_VERSION}.txt"

COPY --chown=airflow:0 sql /opt/airflow/sql
COPY --chown=airflow:0 dags /opt/airflow/dags

ENV QUAKES_SQL_DIR=/opt/airflow/sql
