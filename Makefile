# Developer workflow shortcuts. Run `make help` for the list of targets.
# Everything here wraps uv commands; see CONTRIBUTING.md for details.

UV := uv
PY := $(UV) run python

.DEFAULT_GOAL := help

.PHONY: help
help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'

.PHONY: install
install: ## Sync all dependency groups (dev + docs)
	$(UV) sync --group dev --group docs

.PHONY: test
test: ## Run the test suite with the coverage gate
	$(UV) run pytest

.PHONY: test-example
test-example: ## Run the todo-axi example's test suite
	cd examples/todo_axi && $(UV) sync --group dev && $(UV) run pytest

.PHONY: lint
lint: ## Run ruff check and basedpyright
	$(UV) run ruff check
	$(UV) run basedpyright

.PHONY: format
format: ## Auto-fix ruff issues and format the codebase
	$(UV) run ruff check --fix
	$(UV) run ruff format

.PHONY: precommit
precommit: ## Run all pre-commit hooks against every file
	pre-commit run --all-files

.PHONY: docs
docs: ## Build the docs site strictly (output in site/)
	$(UV) run --group docs zensical build --strict

.PHONY: docs-serve
docs-serve: ## Serve the docs site locally with live reload
	$(UV) run --group docs zensical serve

.PHONY: check
check: lint test test-example docs ## Run every gate CI runs (except the version matrix)

.PHONY: clean
clean: ## Remove build and cache artifacts
	rm -rf dist site .ruff_cache .pytest_cache .coverage
	find . -type d -name __pycache__ -not -path './.venv/*' -exec rm -rf {} +