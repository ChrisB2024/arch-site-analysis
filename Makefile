# Day-to-day commands. `make check` runs the same gates as CI, minus the Docker stack.
.PHONY: help env setup lint fmt test test-db test-stack golden-update typecheck audit check up down logs ps smoke spec-pdf

help:
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-10s %s\n", $$1, $$2}'

env: ## write .env with fresh random secrets (refuses to overwrite)
	./infra/scripts/gen-env.sh

setup: ## install Python (uv) and web (pnpm) dependencies from the lockfiles
	uv sync --frozen --all-packages
	pnpm install --frozen-lockfile

lint: ## ruff + eslint
	uv run ruff check .
	uv run ruff format --check .
	pnpm --filter web lint

fmt: ## auto-fix lint and formatting
	uv run ruff check --fix .
	uv run ruff format .

test: ## Python tests
	uv run pytest

test-db: ## schema and auth tests against real Postgres (starts the db container and migrates it)
	docker compose -f compose.yaml -f compose.test.yaml up -d --wait --wait-timeout 300 db
	# The tests share this database: a running worker would claim the runs they queue.
	docker compose stop worker
	docker compose -f compose.yaml -f compose.test.yaml run --rm --build migrate
	set -a && . ./.env && set +a && \
	TEST_DB_ADDR=127.0.0.1:55432 uv run pytest services/api/tests services/worker/tests

test-stack: ## integration tests: the compose stack over HTTP, nothing faked (spec §12)
	docker compose -f compose.yaml -f compose.test.yaml up -d --build --wait --wait-timeout 300 api worker
	set -a && . ./.env && set +a && \
	STACK_API=http://127.0.0.1:8000 TEST_DB_ADDR=127.0.0.1:55432 uv run pytest tests/integration

golden-update: ## re-record the golden site's expected output; review the diff
	GOLDEN_UPDATE=1 uv run pytest packages/sitekit/tests/test_golden.py
	git diff --stat -- packages/sitekit/tests/golden

typecheck: ## web typecheck
	pnpm --filter web typecheck

audit: ## known-vulnerability scan of every pinned dependency
	@tmp=$$(mktemp -d) && \
	uv export --frozen --all-packages --no-emit-workspace -q -o $$tmp/req.txt && \
	uvx --from pip-audit==2.10.1 pip-audit --disable-pip -r $$tmp/req.txt; \
	status=$$?; rm -rf $$tmp; exit $$status
	pnpm audit --audit-level high

check: lint test typecheck audit ## everything CI checks except the Docker stack

up: ## build and start the stack; returns once api + worker are healthy
	docker compose up -d --build --wait --wait-timeout 300 api worker

down: ## stop the stack (data volumes kept; add -v to wipe them)
	docker compose down

logs: ## follow logs
	docker compose logs -f

ps: ## container status
	docker compose ps -a

smoke: ## readiness through the published API port
	curl -fsS http://127.0.0.1:8000/health/ready && echo

spec-pdf: ## render docs/specs/*.md to PDF (needs pandoc + Chrome)
	./docs/tools/spec-pdf.sh docs/specs/00-v1-spec.md
