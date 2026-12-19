# Common commands. Run `make help` to list them.
.DEFAULT_GOAL := help
.PHONY: help env up down ps logs

help:  ## List available commands
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-8s %s\n", $$1, $$2}'

env:   ## Create local .env with random passwords (never overwrites)
	@bash scripts/make_env.sh

up:    ## Build and start the stack in the background
	docker compose up -d --build

down:  ## Stop the stack (data volumes are kept)
	docker compose down

ps:    ## Show service status and health
	docker compose ps

logs:  ## Follow logs of all services
	docker compose logs -f
