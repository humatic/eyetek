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

# Fetch the release tags, and check the version they give this checkout
version-check:
    uv run --no-project python scripts/check_version.py

# Check the version, lint and test
check: version-check lint test

# Build all distributions into dist/ (with the web UI)
build: version-check webui-build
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

# Regenerate everything derived from the API schema (commit the result)
codegen: openapi
    uvx --from 'datamodel-code-generator==0.86.0' datamodel-codegen \
        --input api/openapi.json --input-file-type openapi \
        --output packages/eyetek-client/src/eyetek_client/models.py \
        --output-model-type pydantic_v2.BaseModel \
        --target-python-version 3.10 \
        --use-standard-collections --use-union-operator --use-annotated \
        --field-constraints --use-schema-description --use-field-description \
        --enum-field-as-literal all --formatters builtin \
        --collapse-root-models --strict-nullable \
        --use-double-quotes --disable-timestamp \
        --custom-file-header '# Generated from api/openapi.json by `just codegen`; do not edit.'
    uv run ruff format -q packages/eyetek-client/src/eyetek_client/models.py
    uv run ruff check -q --fix packages/eyetek-client/src/eyetek_client/models.py
    cd webui && npm run --silent gen:api

# Install the web UI's dependencies (Node: see webui/.nvmrc)
webui-setup:
    cd webui && npm ci

# Run the web UI's dev server against `just serve` (extra arguments go to Vite)
webui-dev *args:
    cd webui && npm run dev -- {{args}}

# Lint, typecheck and test the web UI
webui-check:
    cd webui && npm run lint && npm run typecheck && npm test

# Build the web UI into the eyetek package, which serves it
webui-build:
    cd webui && npm run build

# Install the site's dependencies (Node: see site/.nvmrc)
site-setup:
    cd site && npm ci

# Run the site's dev server, with the docs copied from this checkout
site-dev *args:
    cd site && npm run dev -- {{args}}

# Build the site into site/dist, with the docs copied from this checkout
site-build:
    cd site && npm run build

# Deploy site/dist to S3 and CloudFront (SITE_BUCKET, SITE_DISTRIBUTION_ID)
site-deploy:
    cd site && npm run deploy

# Run the Qt demo app
demo *args:
    uv run eyetek demo {{args}}

# Remove build and test artifacts
clean:
    rm -rf dist build .pytest_cache .ruff_cache htmlcov .coverage coverage.xml
