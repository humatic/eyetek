# Development

How to set up Eyetek for development, run it, test it, and contribute. See
[Architecture](architecture.md) for how the code is organized, and
[Repository and builds](repository.md) for the repository's layout and
packaging.

- [Set up](#set-up)
- [Run Eyetek from source](#run-eyetek-from-source)
- [Tests](#tests)
- [Code style](#code-style)
- [The web app](#the-web-app)
- [Changing the API](#changing-the-api)
- [Documentation](#documentation)
- [Branches and pull requests](#branches-and-pull-requests)
- [Debugging tips](#debugging-tips)


## Set up

You need:

- [git](https://git-scm.com/)
- [uv](https://docs.astral.sh/uv/), which also installs Python if needed
- [just](https://just.systems/), which runs the project's tasks
- [Node](https://nodejs.org/), for the web app, in the version in
  `webui/.nvmrc` (with [nvm](https://github.com/nvm-sh/nvm): `nvm use` in
  `webui/`)

A webcam and a GPU are optional: the tests need neither.

```bash
git clone https://github.com/humatic/eyetek.git
cd eyetek
uv sync             # .venv with all packages (editable) and dev tools
just webui-setup    # the web app's dependencies
```

On Linux, `uv sync` installs PyTorch with CUDA (several gigabytes). CI
sets up a CPU-only environment instead; see `.github/workflows/ci.yml`.

`just` lists all tasks:

| Task | Does |
|---|---|
| `just setup` | Create or refresh `.venv` (`uv sync`) |
| `just serve -v` | Run Eyetek (arguments go to `eyetek serve`) |
| `just check` | Lint and test, as CI does |
| `just test` | Run the tests (arguments go to pytest) |
| `just cov` | Run the tests with a coverage report |
| `just lint` / `just fmt` | Check / fix linting and formatting |
| `just codegen` | Regenerate code from the API schema |
| `just webui-setup` | Install the web app's dependencies |
| `just webui-dev` | Run the web app's development server |
| `just webui-check` | Lint, typecheck and test the web app |
| `just webui-build` | Build the web app into the `eyetek` package |
| `just site-dev` | Run the landing and docs site's development server (`site/`) |
| `just site-build` | Build the site into `site/dist` |
| `just build` | Build the distributions into `dist/`, with the web app |
| `just doctor`, `just demo` | `eyetek doctor`, `eyetek demo` |
| `just clean` | Remove build and test artifacts |


## Run Eyetek from source

```bash
just serve -v
```

Run commands in the environment with `uv run`, e.g. `uv run eyetek
cameras`. To keep your own Eyetek data apart while developing, give it
another data folder:

```bash
EYETEK_HOME=~/eyetek-dev just serve -v
```

To run it next to another Eyetek, also move its ports:
`EYETEK_PORT_BASE=25570 just serve --port 8081`.

To work on the web app, run its development server alongside `just
serve`, which reloads as you edit:

```bash
just webui-dev      # then open http://localhost:5173/
```

It passes API calls through to Eyetek at `http://127.0.0.1:8080` (or
`$EYETEK_URL`). Without a built web app (`just webui-build`), Eyetek's own
address shows a placeholder page.


## Tests

```bash
just test                   # everything
just test -k gesture        # tests whose names match
just test packages/eyetek/tests/test_engine.py
just cov                    # with a coverage report
```

The tests live in `packages/eyetek/tests/`,
`packages/eyetek-client/tests/`, `packages/eyetek-mouse/tests/` and
`packages/eyetek-app/tests/`, and use pytest. Fixtures in
`packages/eyetek/tests/conftest.py` keep them self-contained:

- **`app_dir`** (automatic): points Eyetek's data folder at a temporary
  one, so tests never touch your real data.
- **`video_camera`**: a camera that plays a short synthetic video from a
  file, so no webcam is needed.
- **`bus_ports`**: moves the ZeroMQ ports to a free block, so tests don't
  collide with a running Eyetek.
- **`make_engine`**: running engines with given cameras, stopped
  afterwards.

Warnings fail the tests, so fix new ones rather than letting them pile up.
Training is replaced by quick stand-ins where a test is about something
else (see `tests/test_sessions.py`).

A test's outcome mustn't depend on how fast the machine is: CI's runners
can be many times slower than a laptop, and a test that passes there only
most of the time hides real failures. So:

- Wait for what should happen, not for a time: a loop until a condition
  holds, with a deadline far longer than it needs (30 to 60 s), that
  only a broken test reaches. The same for safety timers that end an
  event loop.
- Never sleep to let a ZeroMQ subscription "propagate": send until
  something comes back (`subscribe_engine_events` in
  `tests/test_engine.py`, `test_ingest_websocket`).
- Drive a sequence by what the code under test did, not by a timeline
  (the publisher in `eyetek-mouse/tests/test_end_to_end.py`).
- Where the code under test reads the clock, give it a fake one
  (`test_atspi_stops_at_its_deadline_with_what_it_found`).

To shake out such tests, run them on one busy CPU core:

```bash
taskset -c 0 sh -c 'while :; do :; done' &
taskset -c 0 just test
kill %1
```


## Code style

- **Python**: [ruff](https://docs.astral.sh/ruff/) checks and formats,
  with 79-character lines. `just fmt` fixes most issues; `just lint` checks
  as CI does.
- **TypeScript**: ESLint and TypeScript's own checks (`just
  webui-check`); formatting follows the existing code.
- **Comments** say why, not what. Docstrings describe what a module,
  class or function is for.

To have `git blame` skip bulk formatting commits:

```bash
git config blame.ignoreRevsFile .git-blame-ignore-revs
```


## The web app

The web app (`webui/`) is a [React](https://react.dev/) single-page app in
TypeScript, built with [Vite](https://vite.dev/), styled with
[Tailwind CSS](https://tailwindcss.com/), with components from
[shadcn/ui](https://ui.shadcn.com/).

| Folder | Contents |
|---|---|
| `src/api/` | The API's generated types (`schema.d.ts`), the typed client, the event stream, and the calibration sessions |
| `src/state/` | Shared state: the server's status, settings, data loading, training |
| `src/stimulus/` | The full-screen stages for calibration and tests |
| `src/pages/` | One component per page |
| `src/components/` | Shared components; `ui/` holds the shadcn/ui ones |
| `public/` | Icons and the web app manifest |

Conventions:

- **Only the API**: the web app talks to Eyetek through `src/api/` only,
  with the types generated from the API schema.
- **Accessible sizes**: controls are at least 44 pixels tall, and the base
  font size is 17 pixels. Give every control a label, for screen readers
  too.
- **Colors** come from the theme in `src/index.css`, which has light and
  dark versions. Use the accent color sparingly.
- **New shadcn/ui components** (`npx shadcn@latest add NAME`, in `webui/`)
  go into `src/components/ui/`. Check that their imports use
  `@/lib/utils`, and match their sizes to the other components.

`just webui-check` lints, typechecks and runs the unit tests (Vitest);
CI also builds it.


## Changing the API

The API's OpenAPI schema (`api/openapi.json`) is the contract between the
server and its clients, so a change to the API takes a few steps:

1. Change the endpoints (`api/routes.py`, `api/ws.py`) or the models they
   use, and test them (`tests/test_api.py`).
2. For a new event type, add it to `EVENT_TYPES` and `EventTypeName` in
   `events.py` (an assert keeps them in step), give it a model in
   `api/schemas.py`, and list that in `EVENT_MODELS` in `api/app.py`,
   which puts the WebSocket events into the schema.
3. For a change to the settings' shape, bump `SETTINGS_VERSION` and
   `PROFILE_FILE_VERSION` in `settings.py` and the `version` literals of
   `Settings` and `ProfileData`, add a step in `_migrate` and
   `_migrate_profile` that brings older files up to date, and test that a
   file of the previous version loads (`tests/test_config.py`).
4. Regenerate the schema and the code generated from it:
   `just codegen`.
5. Add the call to the Python client (`eyetek_client/_base.py`,
   `client.py` and `aio.py`), and to the web app's client
   (`webui/src/api/client.ts`) if it uses it. A new event type goes in
   the client's `EVENT_MODELS` (`eyetek_client/_base.py`) and its exports
   (`__init__.py`), and in `EventType` and `ServerEvent` in
   `webui/src/api/events.ts`.
6. Document the change in [`docs/integration.md`](integration.md) (the
   events and endpoint tables) and in the
   [changelog](https://github.com/humatic/eyetek/blob/main/CHANGELOG.md),
   under *Unreleased*.
7. Commit the regenerated files with the change.

The tests fail when the committed schema is out of date, and CI fails when
the generated code is. Response models derive from `ResponseModel`
(`config.py`), which marks every field as required in the schema, so that
generated types don't make them optional.


## Documentation

User and developer documentation lives in `docs/`, as Markdown that reads
well on GitHub and on the site, [eyetek.io](https://eyetek.io), which is
built from it (see [`site/README.md`](https://github.com/humatic/eyetek/blob/main/site/README.md)).
To keep it portable:

- Link between pages with relative links (`[Install](installation.md)`),
  and to files outside `docs/` with absolute GitHub URLs.
- Keep images in `docs/images/`.
- Stick to standard Markdown, tables, and Mermaid diagrams; avoid
  GitHub-only syntax such as `> [!NOTE]`.
- Indent content nested in a list item (code blocks, sub-lists) by four
  spaces, which every Markdown renderer understands.

To keep the docs easy to extend:

- [Status and roadmap](status.md) is the one place that says what works on
  which platform. Other pages link to it rather than repeating it.
- Notable changes go into the
  [changelog](https://github.com/humatic/eyetek/blob/main/CHANGELOG.md),
  under *Unreleased*.
- Where content is still to come, leave an HTML comment
  (`<!-- Add here: ... -->`), not visible "to do" text.

Some screenshots are still placeholders: their alt text starts with
"Screenshot coming soon".


## Packaging the desktop app

The installers start the desktop app, `eyetek-app`: a tray icon that runs
the server and Eyetek Mouse. `installers/build.py` builds the installer
for the system it runs on, with [Velopack](https://velopack.io): a
Setup.exe (Windows), `.pkg` (macOS) or AppImage (Linux). The
**Installers** workflow (`installers.yml`) builds and tries all three.

[`installers/README.md`](https://github.com/humatic/eyetek/blob/main/installers/README.md)
has what you need to build one, how an installer works, and what a bundle
of Eyetek Mouse needs on each system.


## Branches and pull requests

- Work on a branch made from `dev`, and open the pull request into `dev`.
- Keep commits small and focused, with messages that say what changed and
  why.
- `just check` and `just webui-check` (if you changed the web app) should
  pass before you push; CI runs them too.

Releases go from `dev` to `main`, after [Release QA](release-qa.md); see
[MAINTAINING.md](https://github.com/humatic/eyetek/blob/main/MAINTAINING.md).


## Debugging tips

- **Logs**: `eyetek serve -v` logs in detail, with each message's process.
- **State**: `eyetek status --json`, or the web app's **System** page.
- **The API**: try endpoints from the interactive docs at
  <http://127.0.0.1:8080/docs>.
- **Events**: watch them from Python:

    ```bash
    uv run python -c "from eyetek_client import Eyetek; [print(e) for e in Eyetek().events(['gesture', 'status'])]"
    ```

- **Landmarks**: the web app's **Monitor** page shows the cameras with the
  landmarks MediaPipe finds.
- **The GPU**: `EYETEK_DEVICE=cpu` rules it out.
- **Data**: record a session (see [Recording
  data](integration.md#recording-data)) and inspect it with NumPy.
