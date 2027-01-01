# Run `make help` to list the commands.
.DEFAULT_GOAL := help
.PHONY: help venv env up down ps logs bootstrap load dbt evidence metric-values powerbi test semantic-check check-dags lint agent-role agent ask mcp agent-eval scan

PYTHON   := .venv/bin/python
AIRFLOW  := docker compose exec -T airflow-scheduler airflow
LOAD_ENV := set -a && . ./.env && set +a
CI_DIR   := $(CURDIR)/.ci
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

metric-values: ## Print every metric for a month from serving (parity with Power BI): MONTH=2016-12
	docker compose exec -T -w /opt/airflow airflow-scheduler python -m semantic.metric_values --month $(MONTH)

powerbi: ## Generate the Power BI model in powerbi/ from the Ossie file (no Docker)
	$(PYTHON) -m semantic.build_powerbi

# --- Checks ---

test: ## Run the tests (no Docker or network needed)
	.venv/bin/pytest

semantic-check: ## Build Gold on the one-day fixture, then test the Ossie model against it (no Docker)
	mkdir -p $(CI_DIR)
	cd dbt && DBT_CI_DIR=$(CI_DIR) DBT_SEND_ANONYMOUS_USAGE_STATS=false ../.venv/bin/dbt build --target ci \
	  --target-path $(CI_DIR)/target --log-path $(CI_DIR)/logs --event-time-start 2016-11-25 --event-time-end 2016-11-26 -q
	DBT_CI_DIR=$(CI_DIR) .venv/bin/pytest semantic/tests

check-dags: ## Check that every DAG file imports in Airflow
	docker compose exec -T airflow-scheduler sh -c 'for f in dags/*.py; do python "$$f" || exit 1; done'

lint: ## Check code style
	.venv/bin/ruff check .
	.venv/bin/ruff format --check .

agent-role: ## Create or update the AI analyst's read-only database role (existing volumes)
	docker compose up -d postgres
	docker compose exec -T postgres sh -c 'psql -q -U postgres -d postgres -v pw="$$AGENT_DB_PASSWORD" -f /opt/agent-role.sql'

agent: ## Start the AI analyst's chat page on http://localhost:$${AGENT_PORT:-8501}
	mkdir -p ai_agent/.logs
	docker compose up -d --build --wait agent

ask: ## Ask the AI analyst one question: make ask Q="What was revenue last month?"
	@test -n "$(Q)" || { echo 'usage: make ask Q="your question"'; exit 1; }
	docker compose run --rm agent python -m ai_agent ask "$(Q)"

mcp: ## Run the analyst's MCP server on stdio (for an MCP client's command)
	@docker compose run --rm -i -T agent python -m ai_agent mcp

agent-eval: ## Score the AI analyst on ai_agent/evals/questions.yaml (calls Groq; slow on the free tier)
	mkdir -p ai_agent/.logs
	docker compose run --rm -v ./ai_agent/evals:/app/ai_agent/evals agent python -m ai_agent.evals.run

scan: ## Scan the git history for secrets
	docker run --rm -v "$(CURDIR):/repo:ro" $(GITLEAKS) git /repo --redact --verbose
