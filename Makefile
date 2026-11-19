PYTHON ?= python
COMPOSE ?= docker compose

.PHONY: help run ingest status up down lint

help:
	@echo "run     - Run the local API and chat page"
	@echo "ingest  - Build or refresh the local policy index"
	@echo "status  - Inspect the local policy index"
	@echo "up      - Build and start containers in the background"
	@echo "down    - Stop containers, preserving named data volumes"
	@echo "lint    - Check Python lint and syntax (no automated tests)"

run:
	$(PYTHON) -m app

ingest:
	$(PYTHON) -m app.ingest ingest

status:
	$(PYTHON) -m app.ingest status

up:
	$(COMPOSE) up --build --detach

down:
	$(COMPOSE) --profile ollama down

lint:
	$(PYTHON) -m ruff check app utils
	$(PYTHON) -m compileall -q app utils
