# Nutriacción App — canonical dev commands.
# Run from the repo root. `make help` lists targets.

PY := $(abspath .venv/bin/python)
MANAGE := nutriapp/manage.py
PYTEST_BASE := cd nutriapp && $(PY) -m pytest -q -p no:cacheprovider
COMPOSE := docker compose
BACKUP_DIR ?= data/backups
BACKUP_STAMP := $(shell date -u +%Y%m%dT%H%M%SZ)

.DEFAULT_GOAL := help
.PHONY: help check test test-e2e cov run migrate makemigrations playwright i18n seed \
	docker-backup docker-backup-fixture docker-backup-db

help: ## Show available targets
	@grep -E '^[a-zA-Z0-9-]+:.*## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*## "}; {printf "  \033[36m%-24s\033[0m %s\n", $$1, $$2}'

check: ## Django system check
	$(PY) $(MANAGE) check

test: ## Unit tests (fast, no coverage)
	$(PYTEST_BASE) --no-cov --ignore=anthrocalc/tests_e2e

test-e2e: ## Playwright e2e tests (needs: make playwright)
	$(PYTEST_BASE) --no-cov anthrocalc/tests_e2e

cov: ## Full suite with HTML coverage (htmlcov/)
	$(PYTEST_BASE)

run: ## Dev server on :8000
	$(PY) $(MANAGE) runserver

makemigrations: ## Generate migrations (migrations are gitignored by design)
	$(PY) $(MANAGE) makemigrations

migrate: ## Apply migrations
	$(PY) $(MANAGE) migrate

playwright: ## One-time: install headless chromium for e2e tests
	$(PY) -m playwright install chromium-headless-shell

i18n: ## Compile translation catalogs (.po -> .mo)
	$(PY) $(MANAGE) compilemessages

seed: ## Load demo data
	$(PY) $(MANAGE) generate_demo_data

# Compose Postgres only. These do not read nutriapp/db.sqlite3.
# Both files land in $(BACKUP_DIR) and share one UTC timestamp. data/ is gitignored.
docker-backup: docker-backup-fixture docker-backup-db ## Compose Postgres: fixture and gzipped pg_dump

docker-backup-fixture: ## Compose Postgres: Django fixture (data/backups/)
	umask 077; mkdir -p $(BACKUP_DIR)
	./scripts/nutri_data.sh --mode compose export-fixtures \
		--output $(BACKUP_DIR)/nutriapp_$(BACKUP_STAMP).json

# /bin/sh is dash, and some builds reject `set -o pipefail`. bash so a
# failed pg_dump does not leave a gzip of an empty stream.
docker-backup-db: SHELL := /bin/bash
docker-backup-db: .SHELLFLAGS := -o pipefail -c
docker-backup-db: ## Compose Postgres: gzipped pg_dump (data/backups/)
	umask 077; mkdir -p $(BACKUP_DIR)
	$(COMPOSE) up -d --wait db
	umask 077; $(COMPOSE) exec -T db \
		sh -c 'pg_dump -U "$$POSTGRES_USER" -d "$$POSTGRES_DB" --no-owner --no-acl' \
		| gzip -c > $(BACKUP_DIR)/nutridb_$(BACKUP_STAMP).sql.gz.tmp \
		&& mv $(BACKUP_DIR)/nutridb_$(BACKUP_STAMP).sql.gz.tmp $(BACKUP_DIR)/nutridb_$(BACKUP_STAMP).sql.gz \
		|| { rm -f $(BACKUP_DIR)/nutridb_$(BACKUP_STAMP).sql.gz.tmp; exit 1; }
	chmod 600 $(BACKUP_DIR)/nutridb_$(BACKUP_STAMP).sql.gz
	@test -s $(BACKUP_DIR)/nutridb_$(BACKUP_STAMP).sql.gz
	@echo "wrote $(BACKUP_DIR)/nutridb_$(BACKUP_STAMP).sql.gz"
