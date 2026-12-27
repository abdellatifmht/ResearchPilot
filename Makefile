SHELL := /bin/sh

UV ?= uv
PACKAGE ?= researchpilot
TEST_DIR ?= tests/unit

.DEFAULT_GOAL := help

.PHONY: help install sync test lint format format-check typecheck check run build clean

help: ## Show available targets
	@awk 'BEGIN {FS = ":.*## "; printf "Usage: make <target>\n\nTargets:\n"} /^[a-zA-Z0-9_-]+:.*## / {printf "  %-14s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

install: sync ## Create or update the virtual environment

sync: ## Synchronize dependencies from uv.lock
	$(UV) sync --locked

test: ## Run the unit test suite
	$(UV) run --locked python -m unittest discover -s $(TEST_DIR) -p 'test*.py' -v

lint: ## Run Ruff lint checks
	$(UV) run --locked ruff check .

format: ## Format Python files with Ruff
	$(UV) run --locked ruff format .

format-check: ## Check Python formatting without changing files
	$(UV) run --locked ruff format --check .

typecheck: ## Run the Pyright type checker
	$(UV) run --locked pyright

check: format-check lint typecheck test ## Run all quality checks and tests

run: ## Run the application
	$(UV) run --locked $(PACKAGE)

build: ## Build the distributable package
	$(UV) build

clean: ## Remove generated build and tool artifacts
	rm -rf build dist .pytest_cache .ruff_cache .mypy_cache .pyright
	rm -rf *.egg-info
