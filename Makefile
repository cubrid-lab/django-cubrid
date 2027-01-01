.PHONY: help install test test-unittest lint format-check format typecheck build live-smoke live-test-runner upstream-tests try csql docker-down

# Every target runs through uv and the committed uv.lock; nothing uses the system pip.
UV ?= uv
PYTHON_VERSION ?= 3.12

help: ## Show the available targets
	@awk 'BEGIN {FS = ":.*?## "} /^[a-zA-Z_-]+:.*?## / {printf "  \033[36m%-12s\033[0m %s\n", $$1, $$2}' $(MAKEFILE_LIST)

install: ## Create .venv from uv.lock (fails if the lock is stale)
	$(UV) sync --locked --python $(PYTHON_VERSION)

test: ## Run the offline unit tests with pytest (no database or credentials needed)
	$(UV) run --locked pytest tests

test-unittest: ## Run the same offline tests with the standard-library unittest runner
	$(UV) run --locked python -m unittest discover -s tests

lint: ## Run the Ruff linter on src and tests (never modifies files)
	$(UV) run --locked ruff check src tests

format-check: ## Check Ruff formatting of src and tests (never modifies files)
	$(UV) run --locked ruff format --check src tests

format: ## Apply Ruff lint fixes and formatting to src and tests
	$(UV) run --locked ruff check --fix src tests
	$(UV) run --locked ruff format src tests

typecheck: ## Type-check the backend package with mypy (scope set in pyproject.toml)
	$(UV) run --locked mypy

build: ## Build the wheel and sdist into dist/
	$(UV) build

# The live smoke test provisions fixtures as dba and leaves django_migrations behind,
# so it needs an empty, disposable database for every run. This target never creates,
# starts or deletes a database. CUBRID_PASSWORD may be empty but must be set.
live-smoke: ## Run tests/live_smoke.py against a disposable CUBRID (needs CUBRID_DATABASE and CUBRID_PASSWORD)
	@if [ -z "$${CUBRID_DATABASE:-}" ]; then \
		echo "ERROR: set CUBRID_DATABASE to an empty, disposable CUBRID database" >&2; exit 2; \
	fi
	@if [ -z "$${CUBRID_PASSWORD+set}" ]; then \
		echo "ERROR: set CUBRID_PASSWORD for the dba account (use CUBRID_PASSWORD= for an empty password)" >&2; exit 2; \
	fi
	$(UV) run --locked python tests/live_smoke.py

live-test-runner: ## Run tests/live_test_runner.py (needs CUBRID_DATABASE, CUBRID_TEST_DATABASE and CUBRID_PASSWORD)
	@if [ -z "$${CUBRID_DATABASE:-}" ] || [ -z "$${CUBRID_TEST_DATABASE:-}" ]; then \
		echo "ERROR: set CUBRID_DATABASE and CUBRID_TEST_DATABASE to two empty, disposable CUBRID databases" >&2; exit 2; \
	fi
	@if [ -z "$${CUBRID_PASSWORD+set}" ]; then \
		echo "ERROR: set CUBRID_PASSWORD for the dba account (use CUBRID_PASSWORD= for an empty password)" >&2; exit 2; \
	fi
	$(UV) run --locked python tests/live_test_runner.py

upstream-tests: ## Run Django's own test modules from tests/upstream/modules.txt against CUBRID (see CONTRIBUTING.md)
	$(UV) run --locked python tests/upstream/run_upstream.py

# Local CUBRID in Docker. CUBRID_TEST_PORT and CUBRID_VERSION choose the port and the image.
CUBRID_TEST_PORT ?= 33000
LAB_COMPOSE = CUBRID_TEST_PORT=$(CUBRID_TEST_PORT) docker compose
CSQL = $(LAB_COMPOSE) exec -T --user cubrid cubrid csql -u dba testdb
# Pass SQL on as typed: without $(value) and unexport, Make would expand "$(...)" in the
# statement and could run it as a command on this machine.
export LAB_SQL = $(value SQL)
unexport SQL

try: ## Start CUBRID in Docker, wait until it answers and run a first query
	$(LAB_COMPOSE) up -d --wait
	@$(CSQL) -c "SELECT VERSION()"

csql: ## Open CUBRID's own SQL shell, or run one statement with SQL="..."
ifdef SQL
	@$(CSQL) -c "$$LAB_SQL"
else
	@$(LAB_COMPOSE) exec --user cubrid cubrid csql -u dba testdb
endif

docker-down: ## Stop CUBRID and keep the data
	$(LAB_COMPOSE) down
