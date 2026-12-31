# Copyright 2026 Cody Fincher and litestar-skills contributors
#
# Licensed under the MIT License. See LICENSE for details.

SHELL := /bin/bash

# =============================================================================
# Configuration and Environment Variables
# =============================================================================

.DEFAULT_GOAL:=help
.ONESHELL:
.SHELLFLAGS := -ec
.EXPORT_ALL_VARIABLES:
MAKEFLAGS += --no-print-directory

ifneq ($(shell grep -s -q "rodete" /etc/os-release && echo "yes"),)
export NPM_CONFIG_REGISTRY=https://registry.npmjs.org
export PIP_INDEX_URL=https://pypi.org/simple
export UV_INDEX_URL=https://pypi.org/simple
endif

# -----------------------------------------------------------------------------
# Display Formatting and Colors
# -----------------------------------------------------------------------------
BLUE := $(shell printf "\033[1;34m")
GREEN := $(shell printf "\033[1;32m")
RED := $(shell printf "\033[1;31m")
YELLOW := $(shell printf "\033[1;33m")
NC := $(shell printf "\033[0m")
INFO := $(shell printf "$(BLUE)ℹ$(NC)")
OK := $(shell printf "$(GREEN)✓$(NC)")
WARN := $(shell printf "$(YELLOW)⚠$(NC)")
ERROR := $(shell printf "$(RED)✖$(NC)")

# =============================================================================
# Help and Documentation
# =============================================================================

.PHONY: help
help:                                               ## Display this help text for Makefile
	@awk 'BEGIN {FS = ":.*##"; printf "\nUsage:\n  make \033[36m<target>\033[0m\n"} /^[a-zA-Z0-9_-]+:.*?##/ { printf "  \033[36m%-20s\033[0m %s\n", $$1, $$2 } /^##@/ { printf "\n\033[1m%s\033[0m\n", substr($$0, 5) } ' $(MAKEFILE_LIST)

# =============================================================================
# Installation and Environment Setup
# =============================================================================

.PHONY: install-uv
install-uv:                                         ## Install latest version of uv
	@echo "${INFO} Installing uv..."
	@curl -LsSf https://astral.sh/uv/install.sh | sh >/dev/null 2>&1
	@echo "${OK} uv installed successfully"

.PHONY: install-bun
install-bun:                                        ## Install latest version of bun
	@echo "${INFO} Installing bun..."
	@curl -fsSL https://bun.sh/install | bash >/dev/null 2>&1
	@echo "${OK} bun installed successfully"

.PHONY: install-prek
install-prek:                                       ## Install prek (Rust pre-commit alternative)
	@echo "${INFO} Installing prek..."
	@uv tool install prek --quiet
	@echo "${OK} prek installed successfully"

.PHONY: setup-env
setup-env:                                          ## Configure local package manager overrides for internal environment
	@bash tools/scripts/setup-env.sh

.PHONY: install
install: destroy clean setup-env                    ## Install the project, dependencies, and pre-commit hooks
	@echo "${INFO} Starting fresh installation... 🚀"
	@uv python pin 3.11 >/dev/null 2>&1
	@uv venv >/dev/null 2>&1
	@uv sync --extra dev
	@bun install
	@uv tool install prek --quiet 2>/dev/null || true
	@prek install --overwrite >/dev/null 2>&1 || echo "${WARN} prek install failed (run 'uv tool install prek' and retry)"
	@echo "${OK} Installation complete! 🎉"

.PHONY: destroy
destroy:                                            ## Destroy the virtual environment and node_modules
	@echo "${INFO} Destroying virtual environment... 🗑️"
	@rm -rf .venv node_modules
	@echo "${OK} Virtual environment destroyed 🗑️"

# =============================================================================
# Dependency Management
# =============================================================================

.PHONY: upgrade
upgrade: setup-env                                  ## Upgrade all dependencies to latest stable versions
	@echo "${INFO} Updating all dependencies... 🔄"
	@uv lock --upgrade
	@uv sync --extra dev
	@bun update
	@echo "${OK} Dependencies updated 🔄"
	@uv run prek autoupdate || true
	@uv run prek install-hooks || true
	@echo "${OK} Updated pre-commit hooks 🔄"

.PHONY: lock
lock: setup-env                                     ## Rebuild lockfiles from scratch
	@echo "${INFO} Rebuilding lockfiles... 🔄"
	@uv lock --upgrade >/dev/null 2>&1
	@bun install >/dev/null 2>&1
	@echo "${OK} Lockfiles updated"

# =============================================================================
# Cleaning and Maintenance
# =============================================================================

.PHONY: clean
clean:                                              ## Cleanup temporary build artifacts
	@echo "${INFO} Cleaning working directory... 🧹"
	@rm -rf .pytest_cache .ruff_cache .mypy_cache .cache build/ dist/ docs/_build/ .eggs/ .coverage coverage.xml coverage.json htmlcov/ >/dev/null 2>&1
	@find . \( -path ./.venv -o -path ./.git -o -path ./node_modules \) -prune -o -name '*.egg-info' -exec rm -rf {} + >/dev/null 2>&1
	@find . \( -path ./.venv -o -path ./.git -o -path ./node_modules \) -prune -o -name '*.pyc' -exec rm -f {} + >/dev/null 2>&1
	@find . \( -path ./.venv -o -path ./.git -o -path ./node_modules \) -prune -o -type d -name '__pycache__' -exec rm -rf {} + >/dev/null 2>&1
	@echo "${OK} Working directory cleaned"

# =============================================================================
# Testing and Quality Checks
# =============================================================================

.PHONY: test
test:                                               ## Run Python tests
	@echo "${INFO} Running test cases... 🧪"
	@uv run pytest tests
	@echo "${OK} Tests complete ✨"

.PHONY: coverage
coverage:                                           ## Run tests with coverage report
	@echo "${INFO} Running tests with coverage... 📊"
	@uv run pytest --cov --cov-report=term --cov-report=html --cov-report=xml
	@echo "${OK} Coverage report generated ✨"

# -----------------------------------------------------------------------------
# Type Checking
# -----------------------------------------------------------------------------

.PHONY: mypy
mypy:                                               ## Run mypy
	@echo "${INFO} Running mypy... 🔍"
	@uv run mypy tools tests
	@echo "${OK} mypy checks passed ✨"

.PHONY: pyright
pyright:                                            ## Run pyright
	@echo "${INFO} Running pyright... 🔍"
	@uv run pyright tools tests
	@echo "${OK} pyright checks passed ✨"

.PHONY: type-check
type-check: mypy pyright                            ## Run all type checking

.PHONY: typecheck
typecheck: type-check                               ## Alias for type-check

# -----------------------------------------------------------------------------
# Linting and Formatting
# -----------------------------------------------------------------------------

.PHONY: fix
fix:                                                ## Run code formatters
	@echo "${INFO} Running code formatters... 🔧"
	@uv run ruff check --fix --unsafe-fixes
	@uv run ruff format
	@echo "${OK} Code formatting complete ✨"

.PHONY: pre-commit
pre-commit:                                         ## Run pre-commit hooks via prek
	@echo "${INFO} Running pre-commit checks... 🔎"
	@prek run --color=always --all-files
	@echo "${OK} Pre-commit checks passed ✨"

.PHONY: ruff
ruff:                                               ## Run ruff linter and format check
	@echo "${INFO} Running ruff... 🔍"
	@uv run ruff check .
	@uv run ruff format --check .
	@echo "${OK} ruff checks passed ✨"

.PHONY: markdownlint
markdownlint:                                       ## Run markdownlint on all markdown files
	@echo "${INFO} Running markdownlint... 🔍"
	@bunx markdownlint-cli2 "**/*.md" "#node_modules" "#.agents" "#.beads" "#docs/_build"
	@echo "${OK} markdownlint checks passed ✨"

.PHONY: lint
lint: ruff markdownlint                             ## Run all linters
	@echo "${OK} All linting checks passed ✨"

.PHONY: docs
docs:                                               ## Build Sphinx documentation with warnings as errors
	@echo "${INFO} Building Sphinx docs... 📚"
	@uv run --group docs sphinx-build -W -b html docs docs/_build/html
	@echo "${OK} Documentation build complete ✨"

# -----------------------------------------------------------------------------
# Skills and Repository Validation
# -----------------------------------------------------------------------------

.PHONY: validate-skills
validate-skills:                                    ## Validate manifests, OpenCode plugin, subagent, skills, packs, and links
	@echo "${INFO} Validating repository... 🔍"
	@uv run python tools/validate.py
	@echo "${OK} Repository validation complete ✨"

.PHONY: check-skills
check-skills:                                       ## Check skill imports, sample kwargs, Python/TS snippets, and prose hygiene
	@echo "${INFO} Checking skills... 🔍"
	@uv run python tools/check_skills.py
	@echo "${OK} Skill checks passed ✨"

.PHONY: check-skills-strict
check-skills-strict:                                ## CI skill check; fail when any represented upstream package is missing
	@echo "${INFO} Strictly checking skills... 🔍"
	@uv run python tools/check_skills.py --strict-missing
	@echo "${OK} Strict skill checks passed ✨"

.PHONY: check-upstream-releases
check-upstream-releases:                            ## Verify audited releases match PyPI, validation floors, and uv.lock
	@echo "${INFO} Checking audited upstream releases... 🔍"
	@uv run python tools/check-upstream-releases.py
	@echo "${OK} Upstream releases are current ✨"

.PHONY: upstream-contracts
upstream-contracts:                                 ## Run tagged package contracts and retired-token regressions
	@echo "${INFO} Running upstream package contracts... 🧪"
	@uv run pytest tests/upstream_contracts tests/test_upstream_stale_tokens.py -q
	@echo "${OK} Upstream package contracts passed ✨"

.PHONY: validate
validate: validate-skills check-skills              ## Run all repo-integrity validators
	@echo "${OK} All validators passed ✨"

# -----------------------------------------------------------------------------
# Aggregate Targets
# -----------------------------------------------------------------------------

.PHONY: check
check: lint type-check test validate                ## Run all checks (lint, type-check, test, validate) — CI parity
	@echo "${OK} All checks passed successfully ✨"

# =============================================================================
# Build and Release
# =============================================================================

.PHONY: build
build:                                              ## Build the package
	@echo "${INFO} Building package... 📦"
	@uv build >/dev/null 2>&1
	@echo "${OK} Package build complete"

.PHONY: release
release:                                            ## Bump version and create release tag (e.g. make release bump=patch)
	@if [ -z "$(bump)" ]; then \
		echo "${ERROR} Usage: make release bump=patch|minor|major"; \
		exit 1; \
	fi
	@echo "${INFO} Preparing for release... 📦"
	@make clean
	@uv run bump-my-version bump $(bump)
	@make build
	@echo "${OK} Release complete 🎉"

.PHONY: pre-release
pre-release:                                        ## Start/advance a pre-release (e.g. make pre-release version=0.1.0a1)
	@if [ -z "$(version)" ]; then \
		echo "${ERROR} Usage: make pre-release version=X.Y.Z{a|b|rc}N"; \
		exit 1; \
	fi
	@echo "${INFO} Preparing pre-release $(version)... 🧪"
	@make clean
	@uv run bump-my-version bump --new-version $(version) pre_l
	@make build
	@echo "${OK} Pre-release $(version) complete 🧪"
