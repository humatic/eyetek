# Developer tasks. Run `just` to list them.

set shell := ["bash", "-euo", "pipefail", "-c"]

# List available recipes
default:
    @just --list

# Create or refresh the development environment (.venv)
setup:
    uv sync

# Check linting and formatting
lint:
    uv run ruff check
    uv run ruff format --check

# Fix linting and formatting in place
fmt:
    uv run ruff check --fix
    uv run ruff format

# Run the test suite (extra arguments are passed to pytest)
test *args:
    uv run pytest {{args}}

# Run the test suite with a coverage report
cov *args:
    uv run pytest --cov=eyetek --cov-report=term-missing {{args}}

# Lint and test, as CI does
check: lint test

# Build all distributions into dist/
build:
    uv build --all-packages

# Run the server (extra arguments are passed through)
serve *args:
    uv run eyetek serve {{args}}

# Check this machine's setup
doctor *args:
    uv run eyetek doctor {{args}}

# Write the API schema to api/openapi.json
openapi:
    mkdir -p api
    uv run eyetek openapi -o api/openapi.json

# Run the Qt demo app
demo *args:
    uv run eyetek demo {{args}}

# Remove build and test artifacts
clean:
    rm -rf dist build .pytest_cache .ruff_cache htmlcov .coverage coverage.xml
