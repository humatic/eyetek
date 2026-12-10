# Changelog

Notable changes to Eyetek, newest first. Its packages, `eyetek`,
`eyetek-client`, `eyetek-demo`, `eyetek-mouse` and `eyetek-app`, share
these versions, which come from the repository's `v*` tags. See
[Status and roadmap](docs/status.md) for what's planned.


## 0.11.0 (2026-12-10)

### Added

- **Installers**: a Setup.exe for Windows, a `.pkg` for macOS and an
  AppImage for Linux, attached to each release on GitHub. They install
  Eyetek App (below); its first run downloads Python, PyTorch (built for
  the computer's NVIDIA GPU, if any) and the rest, with a window showing
  how it's going. They aren't signed yet, so Windows and macOS warn before
  the first run.
- **On PyPI**: `eyetek`, `eyetek-client`, `eyetek-mouse` and
  `eyetek-demo` install with `uv tool install` or `pip install`. With uv,
  `--torch-backend auto` picks PyTorch's build for the computer.
- **Eyetek Mouse**, a desktop app in a package of its own (`eyetek-mouse`),
  moves the computer's mouse pointer where you point and clicks with your
  gestures. A semi-transparent circle follows where you point (from
  `position` events, or `joystick` events in the Body mode), and the pointer
  follows it, or only moves to click. A click lands where you pointed just
  before the gesture began, since making a face moves it. Clicks are holds:
  a short gesture clicks, and one held about a second drags once the circle
  moves away, following the circle and dropping where you looked as it
  ended. The circle goes past the calibrated monitor's edges onto the
  monitors beside it. While a scroll gesture
  lasts, looking above or below where it started scrolls. The pause gesture
  pauses and resumes; held for a second, it opens a menu of four big tiles
  (Resume, Settings, Calibrate, Quit), chosen by looking at one until it
  fills. While your face is lost, held buttons are let go and gestures don't
  click. Moving a real mouse pauses it for 3 seconds (except under Wayland),
  and a tray icon, where the desktop has one, pauses and quits it too. Its
  settings are on the web app's **Mouse** page, and changes apply while it
  runs. A click goes to the likeliest control near where you pointed: the
  one you pointed at, else the nearest the circle reaches, outlined a
  moment. The controls come from the system's accessibility tree (UI
  Automation on Windows, the AX API on macOS, AT-SPI on Linux), else from
  shapes in the screen's pixels. When two are about as near, a zoom
  magnifies what's around the circle, and the click gesture made again
  clicks what you point at in it. Dwell clicking, if turned on, clicks
  where the circle stays still a moment (a ring fills meanwhile), once per
  look, as a toolbar at the screen's edge chooses: left, double, right,
  drag (a dwell presses, the next drops), or off. Run it with `eyetek mouse` (or
  `eyetek-mouse`) while `eyetek serve` runs: it starts tracking if it isn't
  running, and stops it again on quit (`--no-start` leaves it alone).
  `eyetek mouse doctor` checks the pointer backend and its permission, the
  monitors, the server, calibration and the bound gestures; `--dry-run`
  draws the circle and logs clicks without moving the pointer or clicking.
  It moves the pointer with SendInput on Windows, Quartz events on macOS
  (with the Accessibility permission), XTest on Linux with X11, and
  `/dev/uinput` on Wayland (with permission to write it). Where the circle
  can't be drawn (Wayland, X11 without a compositor), desktop
  notifications say what its badge would, and the menu opens full screen. It's been tried on Windows, macOS, and
  Linux with X11. A source install includes it; with pip, `pip install
  eyetek-mouse`.
- **Eyetek App** (`eyetek-app`, a package of its own) runs Eyetek as one
  desktop app, for installers to start: a tray icon (a menu bar item on
  macOS) that starts Eyetek's server and Eyetek Mouse as its child
  processes, opens the web app once the server answers, and stops both on
  **Quit**. Its menu opens Eyetek, pauses or resumes the mouse, turns
  **Mouse control** on or off (remembered), opens the mouse's settings,
  turns **Start at login** on or off (an XDG autostart entry, a
  LaunchAgent, or the registry's Run key, with `--login`: no browser), and
  opens the logs folder (the app's, the server's and the mouse's logs, in
  Eyetek's data folder). A server or the mouse that crashes starts again,
  until it has crashed three times in a minute. A server already running,
  or starting, is used and left running. Starting the app again while it
  runs opens the web app. Where there's no tray, a small window has the
  same actions. The installers install it; from source, run
  `eyetek-app`.
- **Mouse** in the web app, a new page after Gestures, holds the settings
  of Eyetek Mouse. **Mouse → Gestures** chooses the gesture for each
  action (left, double, right and middle click, scroll, pause and
  settings; a gesture triggers at most one), **Mouse → Cursor** the circle
  the mouse draws where you point (diameter, opacity, color, crosshair),
  **Mouse → Clicking** when the pointer follows the circle, where a click
  lands (the likeliest control within the circle, or its crosshair) and
  whether a click first zooms in and by how much, and how long without a
  position counts as lost, **Mouse → Dwell clicking** whether holding the
  circle still clicks, after how long, and with the toolbar, and **Mouse →
  Screen** the monitor tracking was calibrated on. Over the API, it's the
  `mouse` section of the settings, kept per profile like `tracking` and
  `gestures` (`bindings`, `cursor`, `follow`, `targeting`, `monitor`,
  `lost_after_ms` and `dwell`), with the actions and the
  section's defaults in `/meta` (`mouse`). The overview has a Mouse card.
- **The site**, [eyetek.io](https://eyetek.io): a landing page, and these
  docs for the current release.
- A security policy (`SECURITY.md`): report vulnerabilities privately,
  through GitHub.
- `settings` events: the settings in use (the machine's with the active
  profile's, as `GET /api/v1/settings` returns them), sent whenever the
  saved settings change or another profile becomes active. Ask for them
  by name over the WebSocket (the default types are unchanged), where the
  current settings come first; the ZeroMQ relay forwards them like the
  rest. Python client: `SettingsEvent`.

### Changed

- Eyetek is beta software now, tested on Linux, macOS (Apple Silicon),
  Windows and the Raspberry Pi 5.
- The settings file is version 7, and profiles version 6; older ones are
  updated, gaining the `mouse` section with its defaults (dwell clicking
  off).
- Dependencies updated, with security fixes.


## 0.10.0 (2026-11-06)

### Added

- **Tracking → Record targets** in the web app records you looking at a
  sequence of fixed targets (a grid, rounds, dwell and random positions to
  choose), on every connected camera at once, as training data for the
  base gaze model; nothing is trained. Over the API, it's the
  `/api/v1/sessions/target-recording` session, with its defaults and
  limits in `/meta` (`target_recording`). `eyetek train-tracking` trains
  on these recordings by default, when given no paths.
- Several cameras can track at once, each through its own calibration,
  with their estimates combined, and any cameras can detect gestures:
  **Tracking → Cameras** and **Gestures → Cameras** in the web app are
  lists of switches, one per connected camera. A tracking camera that
  isn't connected is skipped, as long as one is.
- One calibration calibrates every tracking camera, one after another:
  the targets appear once for each camera, which runs alone with a
  recording of its own, exactly as when it's calibrated by itself. Then a
  model is trained for each camera from its own recording, and made its
  active calibration. **Tracking → New calibration** in the web app has a
  **Cameras** checklist in place of the single camera choice, starting
  with the tracking cameras; with several, each camera's name shows
  before its targets.
- With several tracking cameras, each camera's estimate counts more where
  its calibration is more accurate. A calibration's error at each corner
  of the screen is measured on its own recording (once, then kept in the
  calibration's metadata as `error_map`), and interpolated between the
  corners; combining the cameras weighs each one's error where they're
  looking. One camera tracks as before, and so does mixing the eyes and
  head.

### Changed

- The pipeline config and the settings take a list of cameras per role:
  `tracking.cameras` and `gestures.cameras` (UIDs, names, device paths or
  indexes) replace the config's `camera` and the settings' `tracking.camera`
  and `gestures.camera`. The settings file is version 5, and profiles
  version 4; older ones are updated, their one camera becoming the list.
- The pipeline status says which cameras track (`tracking_cameras`), which
  detect gestures (`gesture_cameras`), and the calibration each tracking
  camera uses (`models`, by camera UID; `"base"` for none), replacing
  `tracking_camera_uid`, `gesture_camera_uid` and `model_id`.
- The tracking calibration session
  (`/api/v1/sessions/tracking-calibration`) calibrates a list of cameras.
  Its `start` takes `cameras` (a single `camera` still works), it sends a
  `camera` message before each camera's targets, even with only one, and
  takes a `finish` after them. Its `saved` message has `calibrations`, a
  list, replacing `calibration`. A tracking finetune job's `result` is
  `{"calibrations": [...]}` rather than the calibration itself, and its
  `params` have `camera_uids` and `recordings` (by camera UID), replacing
  `camera_uid` and `recording`.
- `eyetek status` shows each camera's roles on that camera's line, with
  the calibration each tracking camera uses (`Camera: Name (uid):
  tracking, model ID; gestures`, `model base` for none). The `Pipeline:`
  line no longer names a model.
- In the Body tracking mode, **Tracking → Test** says that leaning moves
  the circle, and that the calibration isn't used.
- The pose landmarker's segmentation masks, never used, are no longer
  computed.

### Fixed

- On Linux, camera UIDs could change when several cameras were connected:
  they were made from the camera's `/dev/videoN` device, whose number
  follows the order cameras are plugged in or found at startup. Booting
  with another camera unplugged, or plugging them in another order, could
  turn a camera into a new one, without its calibrations, gesture models
  or settings. Now they're made from the camera's USB port instead, so a
  camera keeps its UID however many other cameras are connected; moved to
  another port, it's another camera. Each Linux camera's UID therefore
  changes once: the first time Eyetek sees it, whatever was stored under
  its former UIDs (settings in every profile, calibrations, gesture models
  and recordings) moves to the new one. Windows and macOS UIDs don't
  change. A client that kept a Linux camera's former UID, in a pipeline
  config's `tracking.cameras` or `gestures.cameras` or in settings it
  sends, needs the new one, from `/api/v1/cameras` or `eyetek cameras`.
- `eyetek evaluate-tracking` measured a calibration made before Eyetek
  0.9 through its camera's run, which that calibration never trained, so
  its figures were wrong. Now it measures the default run, which tracking
  uses for such calibrations.
- A gesture camera that wasn't a tracking camera also fed the position: its
  estimates were combined with the tracking camera's. Now only the
  tracking cameras do.


## 0.9.0 (2026-11-05)

### Added

- A Body tracking mode: leaning moves the cursor like a joystick, faster
  the farther you lean from your resting posture, with no calibration. A
  lean held for about half a minute becomes the new resting posture. Its
  settings, `tracking.joystick`, are in the web app's tracking settings,
  with a live view of your lean against the dead zone: `sensitivity`,
  `deadzone` (degrees), `invert_y` (API only), and `landmarks`: what
  measures the lean, by default the head's pose from face landmarking
  (where the head pivots on the neck, which turning or nodding the head
  hardly moves), or pose landmarks (the head's, the head's and
  shoulders', or the shoulders').
- `joystick` events: a joystick's angle from rest and its velocity, which
  apps move the cursor with in the Body mode, since it sends no positions.
  The web app's tracking test follows them. Python client:
  `JoystickEvent`.
- Body assist, in the Head + Eyes, Head and Eyes modes: leaning offsets
  the cursor from where the head and eyes put it, the farther the more,
  up to a few cm (6 at the default sensitivity, and in proportion to it);
  at rest, they move it as before. Turn it on in its section of the web
  app's tracking settings, where it's marked experimental, or with
  `tracking.joystick.assist`.
- Updating a settings or profile file from an older version keeps a copy
  of the old file for older versions of Eyetek, named with the file's
  version: `settings.json.v3`, for example.
- `eyetek train-tracking`: trains the base gaze model from scratch, from
  recordings of fixed targets by any number of users, cameras and
  computers, in any of Eyetek's recording formats, with the recipe the
  shipped model was trained with. A JSON file can describe the cameras of
  older recordings (angles of view, fixed to the screen, aliases).
  Recordings whose screen density was guessed are refused unless allowed.
- `eyetek evaluate-tracking`: measures a gaze model's accuracy on
  recordings, per camera: the training loss, and the distance from the
  estimate to the target in cm and pixels, optionally after the
  pipeline's position filter.

### Changed

- `GET /api/v1/meta`: a tracking mode's `weights` are `null` when it has
  no positions, and `joystick` says whether it uses the body joystick.
- The settings file is version 4, and profiles version 3. Older ones are
  updated.
- `--public` no longer opens Eyetek's internal ZeroMQ ports to the network:
  the event bus (ports 15575 and 15576) and the video broadcast (15577)
  always listen on `127.0.0.1`. They have no authentication, so anyone on
  the network could read every internal message, or send fake gestures,
  positions and calibration targets. With `--public`, only the HTTP API,
  which needs the access token, and the JSON event relay (15578), which
  only sends, listen on the network.

### Removed

- The demo app's `--public` option, which only opened the internal ZeroMQ
  ports to the network.
- The legacy server (`python -m eyetek.server`) and its older HTTP API,
  which had no access token. Use `eyetek serve`.

### Fixed

- The gaze model ignored which camera a frame came from: calibration
  trained the base model's default run (its first camera's geometry) no
  matter the camera, and tracking inferred every camera through it, so a
  second tracking camera was projected through the first one's screen,
  and a camera's measured angle of view and built-in flag went unused.
  Now each camera's frames go through its own run, in training and in
  tracking alike: a camera the model doesn't know gets a run seeded with
  a neutral screen geometry (and its angle of view from the settings when
  known), and a calibration made by an older Eyetek, whose camera's run
  was never trained, keeps going through the default run as it did.
- A target moving along one axis only counted as still, so purely
  horizontal or vertical transits went into training as fixations.
- Python client: `px_per_cm()` failed with a `TypeError` when the screen
  size was set, because it indexed the settings model's `size_mm` like a
  list.
- A settings or profile file from a newer version of Eyetek was set aside
  as invalid, and Eyetek started with the default settings, which lost
  them for both versions. Eyetek now leaves the file as it is, and won't
  start: `eyetek serve` says which file it is, and both versions. Nor does
  it save over one that a newer Eyetek writes while it runs (the API
  answers 409). Eyetek 0.8.0 and older still set such files aside: see
  [Troubleshooting](docs/troubleshooting.md#starting-eyetek) to get them
  back.
- A gesture that was active when the face left the camera's view (or the
  body, for shoulder gestures) stayed active until the face was back, so
  an app holding a key or mouse button down for it kept holding it. Now
  the gesture ends 0.4 s after the face leaves the view of every camera
  watching for it.
- Stopping or restarting tracking (e.g. when another profile becomes
  active) while a gesture was active never ended it: apps got no
  `INACTIVE`. Now active gestures end as tracking stops.


## 0.8.0 (2026-10-30)

### Added

- Settings for the physical setup, unset until known: `screen` (the
  screen's size in mm) and `cameras` (per camera UID: its angles of view,
  and whether it's built into the screen).
- Recordings save what was known about the setup in `record.json`, as
  `system`, with `null` for what wasn't set.
- The web app's tracking settings set the screen's size: from its
  diagonal, by matching a bank card's size on screen, or measured.
- Python client: `px_per_cm()` converts positions to pixels.
- Each camera has a details page in the web app (from the Monitor page),
  to set its angles of view and whether it's built into the screen. The
  angles can be measured with a chessboard shown on a phone or printed
  (`/chessboard`), over the new `/api/v1/sessions/camera-fov` session.
- Profiles: several people's tracking and gesture settings on one
  computer, while the screen, the cameras' details, extra cameras and
  startup stay the computer's. The Default profile is active unless
  another is chosen: in the web app's header, with `eyetek serve
  --profile ID`, or over the API (`/api/v1/profiles`, and the Python
  client's `profiles()`, `create_profile()`, `rename_profile()`,
  `delete_profile()` and `activate_profile()`). The status reports the
  active profile. Settings changes, and the new models of calibrations
  and trainings, go to the active profile; tracking that follows the
  settings restarts with a profile's when it becomes active. The System
  page manages profiles, and settings every profile shares are marked
  **All profiles**.
- A profile's settings can be read and changed without activating it:
  `GET` and `PATCH /api/v1/profiles/{id}/settings` (Python client:
  `profile_settings()`, `update_profile_settings()`), and `?profile=` on
  `/api/v1/models/{kind}/active/{camera_uid}` and
  `/api/v1/gestures/{camera_uid}` (`profile_id` in `active_model()` and
  `camera_gestures()`).
- `/api/v1/meta` gives each gesture's calibration `instruction`, and the
  calibration sessions' default settings and accepted ranges
  (`tracking_calibration`, `gesture_calibration`), for apps with
  calibration screens of their own.
- A page of the web app that fails shows the error, with ways to try again
  or move on, instead of a blank window. The header keeps working, and
  another page or profile starts afresh.

### Changed

- The connection status in the web app's header is only a green dot while
  connected; it says "Connecting…" otherwise.
- MediaPipe 1.0 or newer is needed. It's the first since 0.10.18 with
  builds for Linux on ARM64, so a Raspberry Pi 5 no longer needs Python
  3.12 or an older MediaPipe. The Raspberry Pi 5 is now tested: Eyetek
  runs there on the CPU, and its test suite passes.
- `eyetek models` marks with `*` the models any profile uses.
- The settings file is now version 3. Older files are updated
  automatically.
- Reported gestures (`gestures.gestures`, in the settings and in pipeline
  configs): null reports every trained gesture, and an empty list now
  reports none. An empty list used to mean every gesture, so settings files
  that have one are updated to null.
- Calibration's pixel density comes from the screen size setting (or 96
  pixels per inch, when not set), instead of the operating system through
  Qt. Eyetek no longer needs PySide6 for it.

### Removed

- The demo app's calibration and data recording screens. The web app
  calibrates, and its Monitor page records.
- The `demo` extra. The Qt demo app is now its own package,
  `eyetek-demo` (`pip install eyetek-demo`), and `eyetek` no longer needs
  PySide6.
- The bundled `cameras.json` of known cameras. Training takes cameras'
  angles of view, and whether they're built into the screen, from each
  recording's `system` block instead.
- `POST /api/v1/screen`. Apps convert positions to pixels with the screen
  size setting instead (see Positions in pixels).
- The demo app's unused `--advanced` option.

### Fixed

- Turning off the last reported gesture in the web app no longer turns
  every gesture back on.
- A ZMQ socket that fails to bind or connect is closed, instead of being
  left open.


## 0.7.0 (2026-10-28)

### Added

- Gestures can be recorded first and trained together later. Recording a
  gesture in the web app no longer retrains the model after each one; the
  **Train model** button trains them all at once.
- HTTP API: `GET /api/v1/gestures/{camera_uid}` lists a camera's gesture
  recordings and which ones its model was trained on, and
  `POST /api/v1/gestures/{camera_uid}/train` trains it. Gesture
  calibration sessions can finish with `train: false`.
- Python client: `camera_gestures()` and `train_gestures()`.
- The web app's overview points out gesture recordings that haven't been
  trained yet.
- The web app's **Monitor** page: live video of each camera, with the face
  and body landmarks Eyetek finds, extra cameras to watch and record, and
  recording with a note and recorder plugins.
- The `/api/v1/video` WebSocket: a camera's live video, with landmarks.
- The `extra_cameras` setting (and pipeline option): more cameras to stream
  while tracking runs, which don't affect tracking or gestures.
- Recordings can take recorder plugins: `plugins` in
  `POST /api/v1/recording`, and in the Python client's
  `start_recording()`.
- Apps can run tracking with settings of their own:
  `POST /api/v1/pipeline/start` takes `overrides` (a partial settings
  object) for one run, without changing the saved settings, and a `client`
  name. The status reports both, as `pipeline.overrides` and
  `pipeline.client`. Python client: `start(overrides=..., client=...)`.
- The web app says when an app runs tracking with its own settings, marks
  the settings it overrides, and can switch back to the saved ones.
- Calibration sessions take `activate` (to leave the camera's active
  model as it is) and `label` in their `start` message, and so does
  `POST /api/v1/gestures/{camera_uid}/train` (Python client:
  `train_gestures(..., activate=..., label=...)`).
- Documentation, in `docs/`.

### Changed

- `eyetek serve` stops with a clear message when its HTTP port is taken,
  instead of running without a web server.
- Starting a second Eyetek says that Eyetek is already running.

### Removed

- The Qt camera monitor (`eyetek monitor`, `eyetek-monitor`). The web
  app's Monitor page replaces it. To watch another computer's cameras, open
  that computer's web app.

### Fixed

- After an update or a new build, browsers could keep showing the old web
  app. Its pages are now always checked with the server.
- The Monitor page no longer briefly shows the video of a camera that a
  test or calibration has just stopped.
- Gesture recording keeps Cancel and its instructions on the left, out of
  the moving circle's way.
- A gesture recording too short to hold any video failed with an unclear
  error; it now says so, and the recording is discarded.
- On Windows, the event, ingest, video and calibration WebSockets failed,
  and unknown `/api` addresses returned the web app instead of 404.
- Recorder plugins given as a list of import paths (as `PipelineConfig`
  takes them) failed to load.
- Clickable controls in the web app show the pointer cursor.
- The gesture test page uses the same width as the other pages.


## 0.6.0 (2026-10-25)

### Added

- The web app, served by `eyetek serve`: choose the camera and tracking
  mode, calibrate tracking, train gestures, and test both.
- The `eyetek-client` package: a Python client for the HTTP API, for
  regular and asyncio code, with models generated from the API schema.
- `POST /api/v1/screen`: the screen's pixel density.
- The API's schema is committed as `api/openapi.json`, the contract for
  generated clients.

### Changed

- `eyetek status` uses the Python client.
- The API schema marks every field of a response as required.

### Removed

- `PUT /api/v1/settings`. Use `PATCH /api/v1/settings` instead.


## 0.5.0 (2026-10-25)

The first release from this repository, which merges the former
`eyetek-meta` repository and its `common`, `server` and `demo`
submodules.

### Added

- The engine, and version 1 of the HTTP API: REST endpoints, an event
  WebSocket, data ingest, calibration sessions, and request security.
- The `eyetek` command: `serve`, `status`, `cameras`, `models`, `doctor`,
  `openapi`, `demo`, `monitor`, `train-gestures` and `evaluate-gestures`.
- Public JSON events over ZeroMQ.
- Recording samples of external data streams.
- The `EYETEK_HOME`, `EYETEK_PORT_BASE` and `EYETEK_DEVICE` environment
  variables.

### Changed

- Recorded video is written with PyAV, instead of a system FFmpeg.
