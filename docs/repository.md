# Repository and builds

How the repository is organized, how its packages are built and versioned,
and what CI checks. For releases and the GitHub repository's settings,
see
[MAINTAINING.md](https://github.com/humatic/eyetek/blob/main/MAINTAINING.md);
for the checks before a release, [Release QA](release-qa.md).

- [Layout](#layout)
- [Packages](#packages)
- [The workspace](#the-workspace)
- [Building](#building)
- [Versions](#versions)
- [Generated code](#generated-code)
- [Dependencies](#dependencies)
- [Continuous integration](#continuous-integration)
- [Bundled assets](#bundled-assets)
- [History](#history)


## Layout

```text
eyetek/
├── packages/
│   ├── eyetek/              # the eyetek package: server, CLI, web app
│   │   ├── src/eyetek/
│   │   └── tests/
│   ├── eyetek-client/       # the eyetek-client package: Python client
│   │   ├── src/eyetek_client/
│   │   └── tests/
│   ├── eyetek-demo/         # the eyetek-demo package: Qt demo app
│   │   └── src/eyetek_demo/
│   ├── eyetek-mouse/        # the eyetek-mouse package: Eyetek Mouse
│   │   ├── src/eyetek_mouse/
│   │   └── tests/
│   └── eyetek-app/          # the eyetek-app package: the desktop app
│       ├── src/eyetek_app/
│       └── tests/
├── webui/                   # the web app's source (React, TypeScript)
├── site/                    # the landing page and docs site (eyetek.io)
├── api/openapi.json         # the HTTP API's schema: the clients' contract
├── docs/                    # documentation
├── .github/workflows/       # CI
├── pyproject.toml           # the uv workspace, and shared tool settings
├── uv.lock                  # locked Python dependencies
├── justfile                 # development tasks
├── MAINTAINING.md           # GitHub setup and release notes
└── LICENSE, NOTICE
```


## Packages

The repository builds five Python packages, which share a version:

- **`eyetek`**: the server, the `eyetek` command and the built web app. It
  needs PyTorch, MediaPipe and OpenCV, and Python 3.12 or newer.
- **`eyetek-client`**: a small client for the HTTP API, with only `httpx`,
  `pydantic` and `websockets` as dependencies, for Python 3.10 or newer. It
  lets apps use Eyetek without its heavy dependencies, on the same machine
  or another one. `eyetek` depends on it, and uses it for `eyetek status`.
- **`eyetek-demo`**: the Qt desktop demo app (`eyetek demo`), with
  PySide6. It uses the server's internals, so it depends on `eyetek`.
- **`eyetek-mouse`**: Eyetek Mouse (`eyetek mouse`, or `eyetek-mouse`),
  the desktop app that moves the mouse pointer and clicks, for Python 3.10
  or newer. It's an app on the API, so it depends on `eyetek-client`, not
  `eyetek`, plus PySide6-Essentials (for the circle, the menu and the tray
  icon), python-xlib on Linux (XTest) and pyobjc's Quartz on macOS.
  Windows needs nothing more. Its tests are in
  `packages/eyetek-mouse/tests`, which pytest runs with the others.
- **`eyetek-app`**: the desktop app (`eyetek-app`), a tray icon that runs
  the server and Eyetek Mouse as child processes, for installers to
  start, and isn't published to PyPI. It depends on both, so on Python
  3.12 or newer. Its tests are in
  `packages/eyetek-app/tests`; their files' names mustn't repeat the
  mouse's (`test_app.py`), as neither folder is a Python package.

All use the `src/` layout, and are built with
[hatchling](https://hatch.pypa.io/).


## The workspace

The root `pyproject.toml` makes the repository a
[uv workspace](https://docs.astral.sh/uv/concepts/projects/workspaces/):
`uv sync` installs all five packages in editable mode into one `.venv`, with
the development tools (the `dev` dependency group: pytest, ruff, and
friends). `uv.lock` locks every dependency for reproducible environments;
update it with `uv lock`.

Tool settings shared by the packages live in the root `pyproject.toml`
too: ruff (79-character lines) and pytest (which tests to run, and
warnings as errors).


## Building

```bash
just build
```

builds the web app, then wheels and source distributions of every
package into `dist/`.

The web app isn't committed: Vite builds it from `webui/` straight into
the `eyetek` package, at `packages/eyetek/src/eyetek/webui/` (`just
webui-build`), which git ignores. The package's build configuration lists
that folder as an *artifact*, so the wheel and source distribution include
it even though git ignores it. A package built without it serves a
placeholder page (`eyetek/api/placeholder.html`) instead; CI checks that
the wheel includes the web app.


## Versions

All five packages take their version from git tags, with
[hatch-vcs](https://github.com/ofek/hatch-vcs):

- A tag `vX.Y.Z` on a commit makes that commit version X.Y.Z.
- Commits after it get a development version, like `0.6.1.dev3+g1234abc`
  (3 commits after `v0.6.0`, at commit `1234abc`), plus a date when the
  working tree has uncommitted changes.

Builds therefore need the git history with its tags (`fetch-depth: 0` in
CI). A clone missing the newer tags would quietly build an old version, so
`just build` and `just check` first run `scripts/check_version.py`: it
fetches the tags from `origin` (only warning if it can't), then fails if
the newest tag is behind the latest release in `CHANGELOG.md`. While a
release is being prepared, its changelog heading comes before its tag, so
the previous release's tag also passes. How releases are tagged is in
[MAINTAINING.md](https://github.com/humatic/eyetek/blob/main/MAINTAINING.md).

The HTTP API has a version of its own, separate from the packages': it's
part of the API's paths (`/api/v1`), and in the schema, so the schema only
changes when the API does.


## Generated code

The HTTP API's OpenAPI schema, `api/openapi.json`, is generated from the
server, and committed: it's the contract that clients are built against.
Two clients' types are generated from it:

| Generated | From | By |
|---|---|---|
| `api/openapi.json` | The FastAPI app | `eyetek openapi` |
| `packages/eyetek-client/src/eyetek_client/models.py` | The schema | [datamodel-code-generator](https://github.com/koxudaxi/datamodel-code-generator), pinned in the `justfile` |
| `webui/src/api/schema.d.ts` | The schema | [openapi-typescript](https://openapi-ts.dev/) |

`just codegen` regenerates all three; commit the results with the change
that caused them. The WebSocket events aren't REST responses, so the
server adds their models to the schema explicitly (`EVENT_MODELS` in
`eyetek/api/app.py`).

Two checks keep them in sync: a test fails when the committed schema
differs from the server's, and CI fails when `just codegen` changes any
generated file.


## Dependencies

- **Python**: each package declares its dependencies in its
  `pyproject.toml`; `uv.lock` pins them for development and CI.
- **PyTorch**: development environments get PyTorch with CUDA (on Linux).
  CI installs the CPU-only build instead, which is much smaller, pinning
  every other dependency to `uv.lock` (see `.github/workflows/ci.yml`).
- **The web app**: `webui/package.json` and `package-lock.json`, with the
  Node version in `webui/.nvmrc`. TypeScript stays on 5.x until
  openapi-typescript and typescript-eslint support version 7.


## Continuous integration

GitHub Actions runs these workflows (`.github/workflows/`):

- **CI** (`ci.yml`), on pushes to `main` and `dev`, and on pull requests:
  linting, the web app's checks and build, the site's build, the tests,
  the generated-code check, and the distributions' build, on Linux.
- **Platforms** (`platforms.yml`), by hand: the tests on every supported
  Python version, and on macOS and Windows.
- **Installers** (`installers.yml`), by hand and on release tags: the
  desktop installers, which a tag publishes as its GitHub release.
- **PyPI** (`pypi.yml`), on release tags: publishes `eyetek`,
  `eyetek-client`, `eyetek-mouse` and `eyetek-demo` to PyPI. On pull
  requests into `main`, and by hand, it only builds them.
- **Site** (`site.yml`), by hand: deploys the website.


## Bundled assets

The `eyetek` package includes model files, in
`packages/eyetek/src/eyetek/assets/`:

- `base.pt`: Eyetek's generic gaze model.
- `mediapipe/`: MediaPipe's face and pose landmarker models (Apache
  License 2.0, as noted in `NOTICE`).

The web app bundles the [Inter](https://rsms.me/inter/) font (SIL Open Font
License).


## History

This repository replaced the former `eyetek-meta` repository and its
`common`, `server` and `demo` submodules. Their histories are merged in
here, and their tags are prefixed with their name (e.g. `server-0.4.0`).
Version tags of this repository start at `v0.5.0`.
