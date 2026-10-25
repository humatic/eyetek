# Eyetek

Webcam eye, head, and gesture tracking.

This repository is the Eyetek monorepo. It replaces the former `eyetek-meta`
repository and its `common`, `server`, and `demo` submodules, whose histories
have been merged in here (their tags are prefixed, e.g. `server-0.4.0`).

| Path | Contents |
|---|---|
| `packages/eyetek/` | The `eyetek` distribution: tracking server, API, Qt demo |
| `packages/eyetek-client/` | The `eyetek-client` distribution: lightweight Python client |
| `webui/` | The web UI the server hosts (React, TypeScript), bundled into `eyetek` |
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
    just build    # build all distributions into dist/ (with the web UI)
    just serve -v # run the server
    just doctor   # check this machine's setup

Tests never touch your real Eyetek data: they run against a temporary app
directory.

To have `git blame` skip bulk formatting commits:

    git config blame.ignoreRevsFile .git-blame-ignore-revs


## Web UI

`eyetek serve` hosts a web UI at its root (http://127.0.0.1:8080/) for
choosing the camera and tracking mode, calibrating tracking, and training
and testing gestures. Its source is in `webui/`: Vite, React, TypeScript,
Tailwind, and [shadcn/ui](https://ui.shadcn.com/) components.

Working on it needs Node (the version in `webui/.nvmrc`; with nvm, run
`nvm use` in `webui/`). Install its dependencies once:

    just webui-setup

Then run the server and, alongside it, Vite's dev server, which reloads
as you edit and passes API calls through to the server:

    just serve -v
    just webui-dev    # then open http://localhost:5173/

Before committing, `just webui-check` lints, typechecks, and tests it.

`just webui-build` builds the UI into `packages/eyetek/src/eyetek/webui/`
(not committed), where `eyetek serve` picks it up; `just build` does this
before building the distributions. A package built without it serves a
placeholder page instead.


## API changes and generated code

The HTTP API's schema is committed as `api/openapi.json`. The Python
client's models (`eyetek_client/models.py`) and the web UI's types
(`webui/src/api/schema.d.ts`) are generated from it. After changing the
API, regenerate them all and commit the result (needs the web UI's
dependencies):

    just codegen

The tests fail if the committed schema is out of date, and CI also fails if
the generated code is.


## Maintaining

How the GitHub repository, its workflows and releases are set up, and
what's left for when it goes public: [MAINTAINING.md](MAINTAINING.md).


## Versioning

All packages share one version, taken from `v*` git tags (e.g. `v0.8.0`).
Between tags, builds get a development version such as `0.8.1.dev3+g1234abc`.
