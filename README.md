# Eyetek

Webcam eye, head, and gesture tracking.

This repository is the Eyetek monorepo. It replaces the former `eyetek-meta`
repository and its `common`, `server`, and `demo` submodules, whose histories
have been merged in here (their tags are prefixed, e.g. `server-0.4.0`).

| Path | Contents |
|---|---|
| `packages/eyetek/` | The `eyetek` distribution: tracking server, API, Qt demo |


## Development setup

Install [uv](https://docs.astral.sh/uv/), then from the repository root:

    uv sync

This creates `.venv/` with every workspace package installed in editable
mode, plus the development tools. Run commands inside it with `uv run`, for
example:

    uv run eyetek-server -v

Build the distributions into `dist/`:

    uv build --all-packages


## Versioning

All packages share one version, taken from `v*` git tags (e.g. `v0.8.0`).
Between tags, builds get a development version such as `0.8.1.dev3+g1234abc`.
