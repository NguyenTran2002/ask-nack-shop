# Every Python command runs through uv. `make help` lists the targets.
.DEFAULT_GOAL := help
.PHONY: help venv lint fmt test progress up down down-clean test-atlas raw-2020 raw-2023 ask api web-dev web-test web-build web-local deploy-check deploy-api deploy-web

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

progress:  ## Unfinished work per seat: acceptance tests, @stub entry points [SEAT=cecilia|adi|kevin|lead]
	@uv run tools/progress.py $(if $(SEAT),--seat $(SEAT))

# Local Atlas (docker-compose.yml): one container, waited on through its healthcheck.
ATLAS_WAIT_S := 90

up:  ## Start local Atlas on localhost:27019 and wait until it is healthy (90 s at most)
	@docker compose up -d atlas || { echo "Hint: is Docker running? Is port 27019 free?"; exit 1; }
	@echo "Waiting for local Atlas ($(ATLAS_WAIT_S) s at most)..."; \
	cid=$$(docker compose ps -a -q atlas); deadline=$$(( $$(date +%s) + $(ATLAS_WAIT_S) )); \
	while :; do \
	  state=$$(docker inspect --format '{{.State.Status}} {{.State.Health.Status}}' $$cid 2>/dev/null); \
	  case "$$state" in \
	    "running healthy") echo "Local Atlas is up: mongodb://localhost:27019/?directConnection=true"; exit 0;; \
	    "running starting") [ "$$(date +%s)" -lt "$$deadline" ] || break;; \
	    *) break;; \
	  esac; \
	  sleep 1; \
	done; \
	echo "Local Atlas is not healthy (state: $${state:-no container})."; \
	echo "Hint: 'docker compose logs atlas' says why; 'make down-clean' then 'make up' starts fresh (deletes local Atlas data)."; \
	exit 1

down:  ## Stop local Atlas (keeps its data)
	docker compose down

down-clean:  ## Stop local Atlas and delete its data volumes
	docker compose down -v

test-atlas: up  ## make up, then the tests marked atlas
	uv run pytest -m atlas

raw-2020:  ## The pinned 2020 Parquet file to data/raw/2020/ (sha256 checked)
	uv run tools/fetch_raw.py raw-2020

raw-2023:  ## The 2023 raw records to data/raw/2023/ from the private release (needs gh)
	uv run tools/fetch_raw.py raw-2023

.PHONY: index
index:  ## Build a catalog's search index from the real records: make index CATALOG=project-2020|extended-2023 [DIM=512] [DRY_RUN=1] [LIMIT=N with DRY_RUN=1] [YES=1] (Voyage, then the catalog's Atlas cluster; YES=1 replaces the live catalog)
	@case "$(CATALOG)" in project-2020|extended-2023) ;; *) echo 'Usage: make index CATALOG=project-2020|extended-2023 [DIM=512] [DRY_RUN=1] [LIMIT=N] [YES=1]'; exit 1;; esac
	uv run python -m nackshop.retrieval.build --catalog $(CATALOG) $(if $(DIM),--dim $(DIM)) $(if $(filter 1,$(DRY_RUN)),--dry-run) $(if $(LIMIT),--limit $(LIMIT)) $(if $(filter 1,$(YES)),--yes)

ask:  ## Ask NACK in the terminal: make ask Q="..." [PHOTO=path] [PARTNERS=1] [NO_LLM=1] (on the make command line write $$ for a dollar sign, or pass Q through the environment)
	@case "$$Q" in *[![:space:]]*) ;; *) echo 'Usage: make ask Q="your question" [PHOTO=path] [PARTNERS=1] [NO_LLM=1]'; exit 1;; esac
	@uv run python -m nackshop.agent.ask $${PHOTO:+--photo "$$PHOTO"} $(if $(PARTNERS),--partners) $(if $(NO_LLM),--no-llm) -- "$$Q"

API_PORT ?= 8000

api:  ## The API on :8000 (API_PORT=8010 moves it) for make web-dev (reads .env; reloads on code changes)
	uv run uvicorn --factory nackshop.api.app:create_app --reload --port $(API_PORT)

web-dev:  ## Web UI dev server on :5173, /api proxied to the API (same API_PORT; ?api=scripted plays scripted turns, here and in a production build)
	cd web && npm install && API_PORT=$(API_PORT) npm run dev

web-test:  ## Web unit tests (Vitest), the texture check, then the offline tests of web/scripts
	cd web && npm ci && npm test
	node web/scripts/make-textures.mjs --check
	uv run pytest web/scripts -q

web-build:  ## Type-check and build the web UI into web/dist
	cd web && npm ci && npm run build

# Cloud Run (docs/deploy.md, docker/deploy.py): the lead's trigger only. deploy.env is git-ignored;
# its values are never printed, and gcloud runs with its logging off. DRY_RUN=1 prints the gcloud
# commands and runs none.
DEPLOY_ENV ?= deploy.env

deploy-check:  ## Check deploy.env: names, values present, RETRIEVER=atlas; prints no values [DEPLOY_ENV=path]
	@uv run python docker/deploy.py check --env-file "$(DEPLOY_ENV)"

deploy-api:  ## Build and deploy the API to Cloud Run, first (a clean main == origin/main) [DRY_RUN=1]
	@uv run python docker/deploy.py api --env-file "$(DEPLOY_ENV)" $(if $(DRY_RUN),--dry-run)

deploy-web:  ## Build and deploy the web UI with the film (../presentation); the API's CORS only if the web URLs changed [DRY_RUN=1] [CORS=1 forces it]
	@uv run python docker/deploy.py web --env-file "$(DEPLOY_ENV)" $(if $(DRY_RUN),--dry-run) $(if $(CORS),--cors)

web-local:  ## Build the web image as deploy-web would (the film included) and run it at http://localhost:8088 against the live API; Ctrl-C stops it [DRY_RUN=1]
	@uv run python docker/deploy.py local --env-file "$(DEPLOY_ENV)" $(if $(DRY_RUN),--dry-run)
