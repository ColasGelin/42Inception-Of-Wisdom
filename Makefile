# Entry points for the whole project. Everything runs in Docker.

# Use "docker compose" (plugin) if it exists, otherwise the standalone "docker-compose".
COMPOSE_BIN := $(shell docker compose version >/dev/null 2>&1 && echo "docker compose" || echo "docker-compose")
COMPOSE     := $(COMPOSE_BIN) -f p1/docker-compose.yml -p iow

.DEFAULT_GOAL := help

help: ## List the targets
	@grep -E '^[a-zA-Z_-]+:.*## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*## "}; {printf "  \033[36m%-12s\033[0m %s\n", $$1, $$2}'

up: ## Build and start everything (agent, ollama, target)
	$(COMPOSE) up -d --build
	@echo "Dashboard: http://localhost:$${IOW_PORT:-4242}   Target: http://localhost:$${TARGET_PORT:-8000}"

down: ## Stop everything (keeps volumes: model, code, index)
	$(COMPOSE) down

logs: ## Follow the logs of every container
	$(COMPOSE) logs -f

ps: ## Show container states
	$(COMPOSE) ps -a

test: ## Run the agent's unit tests inside Docker
	$(COMPOSE) run --rm --no-deps --build agent python -m pytest -q tests

shell: ## Open a shell in the agent (the target code is in /target)
	$(COMPOSE) exec -u iow agent sh

config: ## Edit iow.config.yml (in the code volume); the agent applies it live
	$(COMPOSE) exec -it -u iow agent /app/p1/agent/edit_config.sh

reset: ## Throw away the target code (and auto-heal commits), re-seed clean code
	$(COMPOSE) rm -sf agent target target-init
	docker volume rm -f iow_target-src
	$(COMPOSE) up -d

bug-import: ## Plant a bug: missing import (crash)
	$(COMPOSE) exec -u iow agent /app/p1/target/bugs/plant.sh import

bug-env: ## Plant a bug: required environment variable missing (crash)
	$(COMPOSE) exec -u iow agent /app/p1/target/bugs/plant.sh env

bug-syntax: ## Plant a bug: syntax error (crash)
	$(COMPOSE) exec -u iow agent /app/p1/target/bugs/plant.sh syntax

bug-route: ## Plant a gap: remove a route, so it returns 404 (suggestion only)
	$(COMPOSE) exec -u iow agent /app/p1/target/bugs/plant.sh route

unbug: ## Put the original target code back (as a new commit) and restart it
	$(COMPOSE) exec -u iow agent /app/p1/target/bugs/plant.sh clean

fclean: ## Remove everything, including the downloaded model and volumes
	$(COMPOSE) down -v --rmi local

.PHONY: help up down logs ps test shell config reset bug-import bug-env bug-syntax bug-route unbug fclean
