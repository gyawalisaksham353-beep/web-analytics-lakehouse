# Run `make help` to list the commands.
.DEFAULT_GOAL := help
.PHONY: help venv env up down ps logs bootstrap load dbt evidence test check-dags lint scan

PYTHON   := .venv/bin/python
AIRFLOW  := docker compose exec -T airflow-scheduler airflow
LOAD_ENV := set -a && . ./.env && set +a
GITLEAKS := zricethezav/gitleaks:v8.30.1@sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f

help: ## List the commands
	@grep -E '^[a-z-]+: +## ' $(MAKEFILE_LIST) | awk -F': +## ' '{printf "  %-11s %s\n", $$1, $$2}'

# --- Setup ---

venv: ## Create .venv with the pinned tools
	uv venv --python 3.12 .venv
	uv pip install --python $(PYTHON) -r requirements-dev.lock

env: ## Create .env, or add missing settings
	@bash scripts/make_env.sh

bootstrap: ## Prepare storage and the Iceberg catalog
	@$(LOAD_ENV) && bash scripts/bootstrap_storage.sh
	@$(LOAD_ENV) && $(PYTHON) scripts/bootstrap_catalog.py

# --- Stack ---

up: ## Build and start all services
	docker compose up -d --build --wait

down: ## Stop all services, keeping their data
	docker compose down

ps: ## Show the state of the services
	docker compose ps

logs: ## Follow the logs of all services
	docker compose logs -f

# --- Pipeline ---

# DATE is short for the same FROM and TO.
FROM ?= $(DATE)
TO   ?= $(DATE)

load: ## Load dates into Bronze: DATE=2016-11-25, or FROM=2016-11-25 TO=2016-12-01
	@test -n "$(FROM)" -a -n "$(TO)" || { echo "usage: make load DATE=YYYY-MM-DD, or FROM=YYYY-MM-DD TO=YYYY-MM-DD"; exit 1; }
	@$(AIRFLOW) dags unpause ingest_ga --yes >/dev/null
	@$(AIRFLOW) backfill create --dag-id ingest_ga --from-date $(FROM) --to-date $(TO) \
	  --reprocess-behavior completed --max-active-runs 2 >/dev/null
	@echo "Loading $(FROM) to $(TO). Follow the runs in the Airflow UI."

dbt: ## Run dbt in Airflow: make dbt ARGS="build --select silver"
	@docker compose exec -T airflow-scheduler dbt $(ARGS)

evidence: ## Print Iceberg evidence: partition pruning, schema versions, time travel (read only)
	@docker compose exec -T -w /opt/airflow airflow-scheduler python - < scripts/show_evidence.py

# --- Checks ---

test: ## Run the tests (no Docker or network needed)
	.venv/bin/pytest

check-dags: ## Check that every DAG file imports in Airflow
	docker compose exec -T airflow-scheduler sh -c 'for f in dags/*.py; do python "$$f" || exit 1; done'

lint: ## Check code style
	.venv/bin/ruff check .
	.venv/bin/ruff format --check .

scan: ## Scan the git history for secrets
	docker run --rm -v "$(CURDIR):/repo:ro" $(GITLEAKS) git /repo --redact --verbose
