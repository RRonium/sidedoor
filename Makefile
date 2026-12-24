# SideDoor. `make help` lists the targets.
PY ?= $(shell command -v python3.13 || command -v python3.12 || command -v python3.11 || command -v python3)
VENV := backend/.venv
BIN := $(VENV)/bin

.PHONY: help setup dev api web build test lint ui-check clean live-check

help:
	@echo "make setup     install everything (Python venv + web packages)"
	@echo "make dev       run the API (:8000) and the web app (:5173)"
	@echo "make build     build the web app; then 'make api' serves everything on :8000"
	@echo "make test      lint + backend tests + web type-check and build"
	@echo "make ui-check  browser walkthrough with screenshots (needs Chrome + playwright)"

setup:
	@$(PY) -c 'import sys; assert sys.version_info >= (3, 11), "Python 3.11+ needed (brew install python@3.12)"'
	$(PY) -m venv $(VENV)
	$(BIN)/pip install -q -U pip
	cd backend && .venv/bin/pip install -q -e ".[dev]"
	cd web && npm install --silent
	@test -f .env || (cp .env.example .env && echo "Created .env: put your TINYFISH_API_KEY in it")
	@echo "Setup done. Next: make dev"

dev:
	@./scripts/dev.sh

api:
	$(BIN)/sidedoor-api

web:
	cd web && npm run dev

build:
	cd web && npm run build

lint:
	cd backend && .venv/bin/ruff check sidedoor tests

# Reads every source from the real web through TinyFish and prints what it found (free calls only).
# `make live-check AGENT=1` also runs one paid TinyAgent on Devfolio.
live-check:
	cd backend && .venv/bin/python -m sidedoor.live_check $(if $(AGENT),--agent,)

test: lint
	cd backend && .venv/bin/python -m pytest -q
	cd web && npm run build

# Built against a made-up Supabase address that the tests answer themselves, so no real account is
# touched; the normal build is put back afterwards.
ui-check:
	cd web && VITE_SUPABASE_URL=http://supabase.test VITE_SUPABASE_PUBLISHABLE_KEY=test-only npm run build
	cd backend && (.venv/bin/python -m tests.ui_harness & echo $$! > /tmp/sidedoor-harness.pid) && sleep 3 && \
	  .venv/bin/python -m tests.ui_check /tmp/sidedoor-ui && .venv/bin/python -m tests.ui_accounts_check /tmp/sidedoor-ui; \
	  status=$$?; kill $$(cat /tmp/sidedoor-harness.pid); $(MAKE) -C .. build || status=1; exit $$status

clean:
	rm -rf web/dist backend/.pytest_cache backend/.ruff_cache .sidedoor backend/.sidedoor
