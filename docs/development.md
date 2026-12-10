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
well on GitHub and can later become a documentation website. To keep it
portable:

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

What installers start is the desktop app, `eyetek-app` (the entry point
`eyetek_app.cli:main`): a tray icon that runs the server and Eyetek Mouse
as child processes (see its package's modules). `installers/build.py`
builds the installer for the system it runs on, in `installers/out/Releases`:
a [Velopack](https://velopack.io) Setup.exe (Windows), `.pkg` (macOS) or
AppImage (Linux). The **Installers** workflow (`installers.yml`) runs it on
all three, then tries each installer as a user would
(`installers/smoke.py`): install, first run (with PyTorch for the CPU, as
runners have no GPU), the server answering, and quitting. To build one here, you need uv, Rust (`cargo`), the .NET SDK
and Velopack's `vpk` (`dotnet tool install -g vpk`), and the web app built:

```bash
just webui-build
python installers/build.py
```

What's in an installer, about 18 MB:

- **PyApp's executable** (`eyetek-pyapp`), built by the script from
  [PyApp](https://ofek.dev/pyapp/)'s source. It embeds one wheel, merged
  from eyetek's, eyetek-client's, eyetek-mouse's and eyetek-app's
  (`installers/merge_wheels.py`, as PyApp embeds a single one; not the
  demo's),
  whose dependencies are pinned to `uv.lock`'s versions. On first
  run it installs Python and those dependencies into a hidden folder
  (`~/.local/share/pyapp`, `~/Library/Application Support/pyapp`,
  `%LOCALAPPDATA%\pyapp`), with uv's `--torch-backend auto`: PyTorch built
  for the machine's NVIDIA GPU and driver if it has one, else for its CPU.
  That's minutes, and gigabytes with CUDA, which uv downloads into
  `eyetek-app/uv-cache` there (kept: an update's setup reuses them).
- **The launcher** (`installers/launcher`, in Rust), the installed app's
  executable, in front of PyApp's. Velopack runs it with its install,
  update and uninstall arguments, which it handles (Velopack's own
  `VelopackApp`) and exits, before PyApp would start a download that
  Velopack kills after 30 s. Otherwise it starts PyApp's executable and
  waits for it, passing signals on: PyApp replaces itself with Python, and
  on macOS the process at the top is the one the permissions are asked
  for, the only one with the `.app`'s `Info.plist`. It puts its own path
  in `$EYETEK_LAUNCHER`, which **Start at login** registers
  (`autostart.launch_command`).
- **The setup window** (`installers/launcher/src/setup.rs`, with
  [egui](https://github.com/emilk/egui)): when PyApp's install isn't
  complete (the first run, after an update, after a setup that was
  stopped), the launcher runs PyApp's `self restore` in a process of its
  own, `eyetek --eyetek-setup`, whose window says what it's getting, how
  much so far, and for how long; or why it failed, with PyApp's output
  (also in `setup.log`). It marks the install complete (`.eyetek-ready`
  in it: PyApp only looks for the folder). Without a display or OpenGL,
  it runs without the window, and on Windows prints to a console instead.

Known gaps:

- After an update, launching the new version asks the old one, if it
  still runs, to open the web app: the update takes effect after Quit.
- Uninstalling leaves PyApp's folder (gigabytes, with uv's downloads):
  `eyetek-pyapp self remove` removes the install, not the downloads.
- On Windows the app installs into `%LOCALAPPDATA%\eyetek-app` (Velopack's
  pack id there; `eyetek` elsewhere). `%LOCALAPPDATA%\eyetek` would be
  Eyetek's data folder, as Windows ignores case, and uninstalling empties
  the install's folder.
- Nothing is signed yet: macOS and Windows warn before the first run
  (macOS: **System Settings → Privacy & Security → Open Anyway**;
  Windows: **More info → Run anyway**).

**macOS**

- `Info.plist` (`build.py`'s `info_plist`): `CFBundleIdentifier`
  `com.humaticlabs.eyetek` (the LaunchAgent's label, `autostart.APP_ID`),
  `NSCameraUsageDescription` (without it, the camera fails without a
  prompt), and `LSUIElement` (the app and the mouse also hide their Dock
  icons themselves, being Pythons with no bundle of their own).
- Unsigned, permissions belong to each build (see below): keep the native
  launcher byte for byte the same between releases, or sign with one
  self-signed certificate kept for CI.
- Started from Downloads or a disk image, the app runs from a random
  place: **Start at login** asks to move it to Applications first.

**Windows**

- Still to do: the server child in a Job Object (kill on close, and
  `TerminateJobObject` when it doesn't quit in time), so that killing it
  doesn't leave its workers holding the camera. On Linux and macOS each
  child leads a process group, which the app kills (`processes.py`). A
  venv's python.exe is a redirector whose children break away from jobs:
  start the base Python with `__PYVENV_LAUNCHER__`, as multiprocessing
  does.

**Linux**

- Velopack's AppImage doesn't add a menu entry: still to do, write
  `~/.local/share/applications/eyetek.desktop` (the app's Qt desktop file
  name is `eyetek`) and its icon, unless something else did.
- It's packed with the id `eyetek`: the app trusts `$APPIMAGE` only when
  `$APPDIR` has `eyetek.desktop` (`autostart.PACK_ID`), as other
  AppImages' processes have theirs.
- Velopack's AppImage runtime (AppImageKit's) needs libfuse2, which recent
  Ubuntu and Fedora don't install (`libfuse2t64` on Ubuntu 24.04).
- Qt 6.5 and later need libxcb-cursor0 under X11: the app tries Qt in
  another process first, and says what's missing in a notification.

### What Eyetek Mouse needs from a bundle

These notes are what the mouse needs, whatever runs it.

**Everywhere**

- The doctor runs two checks in a child process, so that a crash there
  doesn't take it down: Qt's start (`QT_PROBE` in `doctor.py`) and the
  accessibility finder (`probe()` in `platform/a11y.py`). Both run
  `sys.executable -c ...`, but in a frozen app `sys.executable` is the app
  itself, not Python. Give the app a hidden way to run them (e.g. a
  `--probe` argument that `cli.main` handles first), and point both at it.
- Include Qt's platform plugins (`xcb`, `cocoa`, `windows`, and
  `offscreen` for the tests) and its tray icon support. The mouse is a
  tray app: no window of its own in the Dock or the taskbar.

**macOS**

- Permissions belong to the app that runs the mouse: Terminal (or
  whatever runs `eyetek-mouse`) today, the bundle then. It needs two:
  Accessibility, to post events and read the AX tree (it asks with
  `CGRequestPostEventAccess` in `platform/macos.py`), and Screen
  Recording, for pixel snapping and the zoom (it asks with
  `CGRequestScreenCaptureAccess` in `ui/capture.py`).
- macOS ties those permissions to the bundle's identifier and signature:
  keep the identifier, and sign every build with the same identity, or
  users are asked again after each update (an ad-hoc signature changes
  with every build).
- Set `LSUIElement` in `Info.plist`: a menu bar app has no Dock icon.
- Include pyobjc's Quartz, ApplicationServices (HIServices), Cocoa and
  CoreFoundation.
- Screen grabs go through `QScreen.grabWindow`, which Qt 6.8 to 6.11 do
  with `CGDisplayCreateImageForRect`: obsolete since macOS 15, and
  reportedly gone in macOS 26. For macOS 26, the grab needs ScreenCaptureKit
  (`SCScreenshotManager`, macOS 14 and later), or a Qt that uses it.
- AX calls run on a thread of their own (`ThreadedFinder` in
  `platform/a11y.py`), each query in an autorelease pool: keep both if
  the threading changes.

**Windows**

- Don't declare DPI awareness in the app's manifest. Qt makes the process
  per-monitor DPI aware (v2) itself; when a manifest sets another mode
  first, Qt's call fails with only a warning, and every coordinate the
  mouse sends (SendInput) and reads (UI Automation) is off.
- To click into the windows of programs running as administrator, the app
  needs `uiAccess="true"` in its manifest, a trusted signature, and to be
  installed under Program Files.
- UI Automation is called through ctypes (`platform/a11y_uia.py`): there's
  nothing to bundle for it. The circle is left out of screen captures
  (`SetWindowDisplayAffinity`, Windows 10 version 2004 and later), which
  also hides it from screen recordings and shared screens.

**Linux**

- Under Wayland the pointer moves through `/dev/uinput`: install the udev
  rule from the [user guide](user-guide.md#set-up-your-computer) with the
  package.
- Sandboxes (Flatpak, Snap) get in the way: they block `/dev/uinput`; they
  give the app its own process numbers, so the X window's `_NET_WM_PID` no
  longer matches the applications on the accessibility bus (which
  `platform/a11y_atspi.py` relies on); and the app needs permission to talk
  to the accessibility bus (`org.a11y.Bus`). A plain package or an AppImage
  has none of these problems.
- jeepney (AT-SPI, notifications) and python-xlib (XTest) are pure
  Python.
- Install a desktop file named `eyetek-mouse.desktop`: notifications name
  it (`DESKTOP_ENTRY` in `ui/notify.py`), and GNOME calls their sender
  "Unknown" without it.

Started at login, the mouse has to run in the desktop session, not as a
service: the desktop app's **Start at login** does that (an XDG autostart
entry, a LaunchAgent, the registry's Run key).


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
