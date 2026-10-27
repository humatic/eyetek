# Command line

Everything Eyetek does is available from the `eyetek` command. `eyetek
--help` lists the commands, and `eyetek COMMAND --help` describes one.

| Command | Does |
|---|---|
| [`eyetek serve`](#eyetek-serve) | Run Eyetek: tracking, its HTTP API and the web app |
| [`eyetek status`](#eyetek-status) | Show a running Eyetek's status |
| [`eyetek cameras`](#eyetek-cameras) | List the cameras Eyetek can use |
| [`eyetek models`](#eyetek-models) | List tracking calibrations and gesture models |
| [`eyetek doctor`](#eyetek-doctor) | Check that this machine can run Eyetek |
| [`eyetek openapi`](#eyetek-openapi) | Print the HTTP API's schema |
| [`eyetek demo`](#eyetek-demo-and-eyetek-monitor) | Run the demo app |
| [`eyetek monitor`](#eyetek-demo-and-eyetek-monitor) | Run the camera monitor |
| [`eyetek train-gestures`](#eyetek-train-gestures) | Retrain a camera's gesture model |
| [`eyetek evaluate-gestures`](#eyetek-evaluate-gestures) | Test how well a camera's gesture model works |

Also: [environment variables](#environment-variables).


## eyetek serve

Runs Eyetek until stopped with Ctrl+C, and prints its address:

```console
$ eyetek serve
Eyetek 0.6.0 is running: http://127.0.0.1:8080/
```

| Option | |
|---|---|
| `--open` | Open the web app in a browser |
| `--start` | Start tracking right away, with the saved settings |
| `--port PORT` | HTTP port (default: 8080) |
| `--public` | Listen on all network interfaces, not just this computer; requires a token (generated unless given) |
| `--token TOKEN` | Access token the API requires (default: `$EYETEK_TOKEN`) |
| `--dev` | Allow the web app's development server (`localhost:5173`) to call the API |
| `-v`, `--verbose` | Log more detail |

Tracking also starts by itself when the settings say so (**System → Start
tracking with the server** in the web app). See [Security and remote
access](integration.md#security-and-remote-access) before using
`--public`.

`eyetek-server` is a shortcut for `eyetek serve`.


## eyetek status

Shows what a running Eyetek is doing:

```console
$ eyetek status
Eyetek 0.6.0 at http://127.0.0.1:8080
Pipeline: stopped
```

While tracking runs, it also shows the calibration in use and the cameras,
and any recording, calibration session or training job.

| Option | |
|---|---|
| `--url URL` | Eyetek's address (default: `$EYETEK_URL`, else `http://127.0.0.1:8080`) |
| `--token TOKEN` | Access token (default: `$EYETEK_TOKEN`) |
| `--json` | Print the full status as JSON |


## eyetek cameras

Lists the cameras Eyetek can use, with their index, backend and unique ID
(`--json` for JSON). Calibrations and gesture models know their camera by
this ID. It's derived from the camera, and from an ID of this Eyetek
installation kept in its data folder.

```console
$ eyetek cameras
0: HD Webcam C615 [V4L2] 93adc8264c4a7a49
```

Listing cameras doesn't turn them on.


## eyetek models

Lists tracking calibrations and gesture models, or only one kind (`eyetek
models tracking`, `eyetek models gesture`). `*` marks the ones in use.
`--json` prints JSON.

```console
$ eyetek models
  tracking model_1792700000_0312.pt  2026-10-22 16:13  93adc8264c4a7a49 Desk, daylight loss=3.12
* tracking model_1792880000_0254.pt  2026-10-24 18:13  93adc8264c4a7a49 Desk, evening loss=2.54
* gesture  gestures_93adc8_1792890000.pt  2026-10-24 21:00  93adc8264c4a7a49  8 gestures
```

`loss` is the calibration's fit error, in centimeters.


## eyetek doctor

Checks Python, PyTorch and the GPU, MediaPipe, the cameras, video encoding,
the data folder, calibrations, free ports, and the demo app's
dependencies. See [Installation](installation.md#check-your-setup) for an
example.

| Option | |
|---|---|
| `--no-camera-test` | Don't open the first camera to check it delivers images |


## eyetek openapi

Prints the HTTP API's OpenAPI schema, or writes it to a file with `-o
FILE`. Eyetek doesn't need to be running.


## eyetek demo and eyetek monitor

The desktop demo app and a camera monitor, built with Qt. They need the
`demo` extra (`pip install "eyetek[demo]"`), and run tracking of their own,
so stop `eyetek serve` first.

- `eyetek demo` (also `eyetek-demo`): calibration, a gaze-and-gesture
  keyboard, and cursor and grid tests. `-a` enables advanced and
  experimental options.
- `eyetek monitor` (also `eyetek-monitor`): shows the cameras' video, with
  the face and pose landmarks Eyetek finds (`-l`), and can record it
  (`-o FOLDER`). `--list-cameras` lists the cameras.

Both take `--help` for their other options.


## eyetek train-gestures

Retrains a camera's gesture model from its existing recordings, as the
web app's **Train model** does. Takes the camera's ID, or the start of it:

```bash
eyetek train-gestures 93adc8
```

| Option | |
|---|---|
| `--gesture-dir DIR` | Folder of recordings and models (default: the data folder's `gesture/`) |
| `--out OUT` | Where to save the model: a file, or a folder for an automatic name |

Unlike the web app's **Train model**, it doesn't make the new model active:
a camera keeps using the model its settings name, if any.


## eyetek evaluate-gestures

Tests how well a camera's gesture model recognizes gestures: it trains on
the start of each recording, and checks the gestures it then finds in the
held-out rest.

```bash
eyetek evaluate-gestures 93adc8 --plot evaluation.png
```

| Option | |
|---|---|
| `--test-ratio RATIO` | Share of each recording held out for testing (default: 0.3) |
| `--steps STEPS` | Training steps (default: 1000) |
| `--gesture-dir DIR` | Folder of recordings and models (default: the data folder's `gesture/`) |
| `--plot FILE` | Save a plot of the held-out recordings and the model's output |


## Environment variables

These change where and how Eyetek runs. Set them before a command, e.g.
`EYETEK_HOME=~/eyetek-test eyetek serve`. On Windows, see [how to set
them in PowerShell](installation.md#on-windows).

| Variable | Effect |
|---|---|
| `EYETEK_HOME` | Data folder (default: see [Installation](installation.md#where-eyetek-keeps-your-data)) |
| `EYETEK_DEVICE` | Device for the models: `auto` (default: the NVIDIA GPU if there is one, else the CPU), `cpu`, `cuda`, or `mps` (Apple GPUs; not yet validated) |
| `EYETEK_PORT_BASE` | Moves Eyetek's ZeroMQ ports (normally 15574–15578) to start at this port, e.g. to run a second Eyetek |
| `EYETEK_TOKEN` | Access token for `eyetek serve`, `eyetek status` and the Python client |
| `EYETEK_URL` | Eyetek's address for `eyetek status` and the Python client |
| `EYETEK_WEBUI_DIR` | Serve the web app from this folder instead of the one installed with Eyetek |
