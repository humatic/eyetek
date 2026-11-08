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
| [`eyetek mouse`](#eyetek-mouse) | Move the mouse pointer and click with gestures (Eyetek Mouse) |
| [`eyetek demo`](#eyetek-demo) | Run the demo app |
| [`eyetek train-gestures`](#eyetek-train-gestures) | Retrain a camera's gesture model |
| [`eyetek evaluate-gestures`](#eyetek-evaluate-gestures) | Test how well a camera's gesture model works |
| [`eyetek train-tracking`](#eyetek-train-tracking) | Train the base gaze model from recordings |
| [`eyetek evaluate-tracking`](#eyetek-evaluate-tracking) | Measure a gaze model's accuracy on recordings |

Also: [environment variables](#environment-variables).


## eyetek serve

Runs Eyetek until stopped with Ctrl+C, and prints its address:

```console
$ eyetek serve
Eyetek 0.7.0 is running: http://127.0.0.1:8080/
```

| Option | |
|---|---|
| `--open` | Open the web app in a browser |
| `--profile ID` | Use this profile's settings (default: the Default profile) |
| `--start` | Start tracking right away, with the settings |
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
Eyetek 0.7.0 at http://127.0.0.1:8080
Pipeline: stopped
```

While tracking runs, it also shows the cameras, what each does and each
tracking camera's calibration, and any recording, calibration session or
training job.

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
models tracking`, `eyetek models gesture`). `*` marks the ones a profile
uses. `--json` prints JSON.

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


## eyetek mouse

Eyetek Mouse: moves the mouse pointer where you point, and clicks with
your gestures, while `eyetek serve` runs. Set it up on the web app's
**Mouse** page; changes there apply while it runs. It starts tracking if
it isn't running, and then stops it again when it quits. Ctrl+C quits.
See
[Eyetek Mouse](user-guide.md#eyetek-mouse) in the user guide.

It needs the `eyetek-mouse` package, which a source install includes
(`pip install eyetek-mouse` otherwise). `eyetek-mouse` is the same
command.

```bash
eyetek mouse doctor     # check that everything's ready
eyetek mouse --dry-run  # try the gestures: nothing moves or clicks
eyetek mouse
```

`eyetek mouse doctor` checks the way it moves the pointer and its
permission, the monitors and the one tracking was calibrated on, whether
the circle can be drawn, the server (reachable, and the same version),
the profile, tracking and calibration, the screen size, and each bound
gesture (trained and reported, and gestures on). It exits with code 1
when something must be fixed. It takes `--url`, `--token` and
`--backend`.

| Option | |
|---|---|
| `--url URL` | Eyetek's address (default: `$EYETEK_URL`, else `http://127.0.0.1:8080`) |
| `--token TOKEN` | Access token, for an Eyetek started with `--public` (default: `$EYETEK_TOKEN`) |
| `--backend NAME` | How to move the pointer: `auto` (default: the first that works here), `xtest` (Linux, X11), `uinput` (Linux, Wayland), `win32` or `macos` |
| `--dry-run` | Draw the circle and log the clicks, without moving the pointer or clicking |
| `--no-start` | Don't start tracking if it isn't running |
| `--no-overlay` | Don't draw the circle |
| `-v`, `--verbose` | Log more detail |


## eyetek demo

The desktop demo app, built with Qt: a gaze-and-gesture keyboard, and
cursor and grid tests. Calibrate in the web app first. It needs the
`eyetek-demo` package (`pip install eyetek-demo`), and runs tracking of
its own, so stop `eyetek serve` first. `--help` lists its options. `eyetek-demo` is the same command.

To watch the cameras with their landmarks, or record them, use the web
app's [Monitor](user-guide.md#monitor) page. It replaces the former
`eyetek monitor` command.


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


## eyetek train-tracking

Trains the base gaze model from scratch, the model that ships with Eyetek
and that every calibration starts from. It learns from recordings of
fixed targets by as many users, cameras and computers as you have: each
recording's camera becomes a run with its own screen geometry, so that
what the network learns is the gaze itself rather than one setup.
Recordings in all of Eyetek's formats can be mixed, including the folders
`eyetek serve` records.

```bash
eyetek train-tracking -o base.pt
eyetek train-tracking old-recordings/ --camera-specs cameras.json -o base.pt
```

Without paths, it trains on the target recordings in the data folder's
`record/`, those the web app's [Record targets](user-guide.md#record-targets)
makes; other recordings there are left out.

| Option | |
|---|---|
| `-o OUT`, `--out OUT` | Model file to write (default: `base_<time>.pt`) |
| `--camera-specs FILE` | JSON file describing the recordings' cameras (below) |
| `--default-camera CAMERA` | Camera whose first run is the model's default, by ID or the start of it (default: the first camera fixed to its screen, else the first) |
| `--epochs N`, `--max-lr LR`, `--batch-size N`, `--split RATIO`, `--seed N` | The training recipe (defaults: 300, 0.03, 5000, 0.75, 0: the shipped model's) |
| `--allow-assumed-density` | Also train on recordings whose screen density was guessed (their targets' positions in cm are guesses too; measure the screen in the settings before recording) |
| `--device DEVICE` | `cpu`, `cuda` or `mps` (default: `$EYETEK_DEVICE`) |
| `-q`, `--quiet` | Don't print each epoch's losses |

Current recordings carry what the settings knew about their cameras.
Older ones don't, so a specs file can describe them, keyed by camera ID
or by the identifying string an older recording used:

```json
{
  "93adc8f1e2b4c6d7": {
    "fov": {"640x480": [54.4, 41.9]},
    "fixed": false
  },
  "laptop Linux x86_64 V4L2 Integrated Camera": {
    "fov": {"640x480": [55.4, 43.1]},
    "fixed": true,
    "aliases": ["laptop Linux 6.8.0-48-generic x86_64 V4L2"]
  }
}
```

`fov` gives the angles of view at a frame size, which are then fixed
rather than learned; `fixed` says the camera is built into the screen, so
that all its runs share one screen geometry; `aliases` are other
identifiers of the same camera.


## eyetek evaluate-tracking

Measures a gaze model's accuracy on recordings: for each recording's
camera, the error between the model's estimates and the targets over the
recording's fixations (as training measures it, and as the distance from
the two eyes' average to the target in cm and pixels). Recordings the
model was trained on go through their own run; any other goes through
the run tracking would use for its camera, so a calibration recording
measures the camera's calibration, and a recording from a new setup
shows what a model gives before calibration.

```bash
eyetek evaluate-tracking ~/.local/share/eyetek/record --model base.pt
```

| Option | |
|---|---|
| `--model MODEL` | The model to evaluate (default: the base model) |
| `--camera-specs FILE` | JSON file describing the recordings' cameras (see `train-tracking`) |
| `--fused` | Also measure the position after the pipeline's filter, in time order with its lag, which is what an app sees |
| `--json` | Print JSON |
| `--device DEVICE` | `cpu`, `cuda` or `mps` (default: `$EYETEK_DEVICE`) |


## Environment variables

These change where and how Eyetek runs. Set them before a command, e.g.
`EYETEK_HOME=~/eyetek-test eyetek serve`. On Windows, see [how to set
them in PowerShell](installation.md#on-windows).

| Variable | Effect |
|---|---|
| `EYETEK_HOME` | Data folder (default: see [Installation](installation.md#where-eyetek-keeps-your-data)) |
| `EYETEK_DEVICE` | Device for the models: `auto` (default: the NVIDIA GPU if there is one, else the CPU), `cpu`, `cuda`, or `mps` (Apple GPUs; not yet validated) |
| `EYETEK_PORT_BASE` | Moves Eyetek's ZeroMQ ports (normally 15574–15578) to start at this port, e.g. to run a second Eyetek |
| `EYETEK_TOKEN` | Access token for `eyetek serve`, `eyetek status`, `eyetek mouse` and the Python client |
| `EYETEK_URL` | Eyetek's address for `eyetek status`, `eyetek mouse` and the Python client |
| `EYETEK_WEBUI_DIR` | Serve the web app from this folder instead of the one installed with Eyetek |
