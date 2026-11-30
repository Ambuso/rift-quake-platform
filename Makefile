CLUSTER        ?= rift-quakes
NAMESPACE      ?= quakes
ARGOCD_VERSION ?= v3.6.1
AIRFLOW_CHART  ?= 1.22.0
IMAGE          ?= rift-quake-airflow:dev
TEST_DSN       ?= postgresql://postgres:test@localhost:55432/postgres

.DEFAULT_GOAL := help
.PHONY: help test lint fmt integration image kind-up kind-down argocd-install secrets \
        bootstrap dev-install argocd-ui airflow-ui check

help: ## List targets
	@grep -hE '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-16s %s\n", $$1, $$2}'

# --- Local development --------------------------------------------------------

test: ## Unit tests (no database, no Airflow)
	uv run pytest -m "not integration"

lint: ## Ruff lint and format check
	uv run ruff check .
	uv run ruff format --check .

fmt: ## Apply ruff fixes and formatting
	uv run ruff check --fix .
	uv run ruff format .

integration: ## SQL tests against a throwaway PostGIS container
	docker rm -f quakes-test >/dev/null 2>&1 || true
	docker run -d --name quakes-test -e POSTGRES_PASSWORD=test -p 55432:5432 postgis/postgis:17-3.5
	until docker exec quakes-test pg_isready -U postgres -h 127.0.0.1 >/dev/null 2>&1; do sleep 1; done
	sleep 3  # the image restarts Postgres once after loading PostGIS
	QUAKES_TEST_DSN=$(TEST_DSN) uv run pytest -m integration; status=$$?; \
	  docker rm -f quakes-test >/dev/null; exit $$status

image: ## Build the Airflow image and run the DAG import test in it
	docker build -f docker/Dockerfile -t $(IMAGE) .
	docker run --rm -v "$(CURDIR)/ci:/ci:ro" $(IMAGE) python /ci/check_dag.py /opt/airflow/dags/usgs_quakes.py

# --- Cluster -------------------------------------------------------------------

kind-up: ## Create a local kind cluster
	kind get clusters | grep -qx $(CLUSTER) || kind create cluster --name $(CLUSTER)

kind-down: ## Delete the local kind cluster
	kind delete cluster --name $(CLUSTER)

argocd-install: ## Install Argo CD into the cluster
	kubectl get namespace argocd >/dev/null 2>&1 || kubectl create namespace argocd
	kubectl apply -n argocd --server-side --force-conflicts \
	  -f https://raw.githubusercontent.com/argoproj/argo-cd/$(ARGOCD_VERSION)/manifests/install.yaml
	kubectl -n argocd rollout status deploy/argocd-server --timeout=300s

secrets: ## Create the database and Airflow secrets (idempotent)
	NAMESPACE=$(NAMESPACE) ./deploy/bootstrap-secrets.sh

bootstrap: kind-up argocd-install secrets ## Cluster + Argo CD + secrets + root app
	kubectl apply -f deploy/argocd/root.yaml
	@echo "Argo CD now syncs deploy/argocd/apps. Watch it with: make argocd-ui"

dev-install: kind-up secrets image ## Skip Argo CD: helm-install both charts with the local image
	kind load docker-image $(IMAGE) --name $(CLUSTER)
	helm upgrade --install postgis deploy/charts/postgis -n $(NAMESPACE) --wait
	helm repo add apache-airflow https://airflow.apache.org >/dev/null 2>&1 || true
	helm upgrade --install airflow apache-airflow/airflow --version $(AIRFLOW_CHART) \
	  -n $(NAMESPACE) -f deploy/airflow/values.yaml \
	  --set images.airflow.repository=$(word 1,$(subst :, ,$(IMAGE))) \
	  --set images.airflow.tag=$(word 2,$(subst :, ,$(IMAGE))) \
	  --set images.airflow.digest=null \
	  --set images.airflow.pullPolicy=Never \
	  --set createUserJob.useHelmHooks=true --set migrateDatabaseJob.useHelmHooks=true \
	  --timeout 15m

argocd-ui: ## Port-forward Argo CD to https://localhost:8443 and print the admin password
	@kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' | base64 -d; echo
	kubectl -n argocd port-forward svc/argocd-server 8443:443

airflow-ui: ## Port-forward Airflow to http://localhost:8080
	kubectl -n $(NAMESPACE) port-forward svc/airflow-api-server 8080:8080

check: ## Run the platform health check (needs airflow-ui and a DB port-forward)
	uv run python ops/platform_check.py
