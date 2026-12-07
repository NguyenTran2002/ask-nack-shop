# Every Python command runs through uv. `make help` lists the targets.
.DEFAULT_GOAL := help
.PHONY: help venv lint fmt test progress up down test-atlas raw-2020 raw-2023

help:  ## List targets
	@grep -E '^[a-z0-9-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-12s %s\n", $$1, $$2}'

venv:  ## Create .venv with uv (the exact packages in uv.lock)
	uv sync

lint:  ## Ruff lint and format check
	uv run ruff check .
	uv run ruff format --check .

fmt:  ## Ruff autofix and format
	-uv run ruff check --fix .
	uv run ruff format .

test:  ## Every test, offline (no network, no paid calls; atlas tests skip without make up)
	uv run pytest

progress:  ## Acceptance tests per seat: passed, failed, STUB: skips [SEAT=name]
	@echo "make progress: not available yet; it lands later in the setup phase."; exit 1

up:  ## Start the local Atlas container (localhost:27019)
	@echo "make up: not available yet; local Atlas lands later in the setup phase."; exit 1

down:  ## Stop the local Atlas container
	@echo "make down: not available yet; local Atlas lands later in the setup phase."; exit 1

test-atlas:  ## make up, then the tests marked atlas
	@echo "make test-atlas: not available yet; local Atlas lands later in the setup phase."; exit 1

raw-2020:  ## The pinned 2020 Parquet file to data/raw/2020/ (sha256 checked)
	uv run tools/fetch_raw.py raw-2020

raw-2023:  ## The 2023 raw records to data/raw/2023/ from the private release (needs gh)
	uv run tools/fetch_raw.py raw-2023
