# Eyetek

Webcam eye, head, and gesture tracking.

This repository is the Eyetek monorepo. It replaces the former `eyetek-meta`
repository and its `common`, `server`, and `demo` submodules, whose histories
have been merged in here (their tags are prefixed, e.g. `server-0.4.0`).

| Path | Contents |
|---|---|
| `packages/eyetek/` | The `eyetek` distribution: tracking server, API, Qt demo |
| `packages/eyetek-client/` | The `eyetek-client` distribution: lightweight Python client |
| `api/openapi.json` | The HTTP API's schema, the contract clients are generated from |


## Development setup

Install [uv](https://docs.astral.sh/uv/), then from the repository root:

    uv sync

This creates `.venv/` with every workspace package installed in editable
mode, plus the development tools. Run commands inside it with `uv run`, for
example:

    uv run eyetek serve -v

Common tasks are wrapped in a [justfile](justfile) (run `just` to list them):

    just check    # lint, format check, and tests (what CI runs)
    just fmt      # fix lint and formatting
    just test -k dwell   # run a subset of tests
    just build    # build all distributions into dist/
    just serve -v # run the server
    just doctor   # check this machine's setup

Tests never touch your real Eyetek data: they run against a temporary app
directory.

To have `git blame` skip bulk formatting commits:

    git config blame.ignoreRevsFile .git-blame-ignore-revs


## API changes and generated code

The HTTP API's schema is committed as `api/openapi.json`, and the client's
models (`eyetek_client/models.py`) are generated from it. After changing the
API, regenerate both and commit the result:

    just codegen

The tests fail if the committed schema is out of date, and CI also fails if
the generated models are.


## Versioning

All packages share one version, taken from `v*` git tags (e.g. `v0.8.0`).
Between tags, builds get a development version such as `0.8.1.dev3+g1234abc`.
