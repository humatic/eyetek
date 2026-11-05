# Troubleshooting

Start with `eyetek doctor`: it checks the most common problems, and says
what's wrong. To see more of what Eyetek is doing, run it with `eyetek
serve -v`, which logs in detail to the terminal.

- [Starting Eyetek](#starting-eyetek)
- [The web app](#the-web-app)
- [Cameras](#cameras)
- [Tracking](#tracking)
- [Gestures](#gestures)
- [Performance](#performance)
- [Apps and the API](#apps-and-the-api)
- [Starting over](#starting-over)
- [Getting help](#getting-help)


## Starting Eyetek

**"Eyetek is already running (only one can run at a time)"**: another
Eyetek is running, perhaps in another terminal, or as the demo app
(`eyetek demo`). Stop it first. To run a second Eyetek on
purpose (e.g. for testing), give it its own ports and data folder:

```bash
EYETEK_PORT_BASE=25570 EYETEK_HOME=~/eyetek-test eyetek serve --port 8081
```

(On Windows, set the variables [in PowerShell](installation.md#on-windows).)

**"Can't serve on port 8080: is another program using it?"**: another
program uses port 8080. Choose another port with `eyetek serve --port 8081`
(and use that address in the web app and your apps).

**"Ports" fails in `eyetek doctor`**: Eyetek's ports are in use, usually by
an Eyetek that's already running.

**"… is from a newer Eyetek"**: a newer version of Eyetek saved that
settings or profile file, in a format this one can't read, so it was left
as it is. That happens when two versions share the data folder, for
example an app's own Eyetek and one you installed. Either:

- Upgrade this Eyetek, or give each version its own data folder with
  `EYETEK_HOME`.
- Go back to your settings from before the newer Eyetek updated them:
  move the file elsewhere, and rename the copy it kept, which the message
  names (e.g. `settings.json.v3`), to the file's name.
- Start without them: move the file elsewhere. Eyetek starts with the
  default settings, or without that profile.

Keep the file you moved to use it with the newer Eyetek again.

**Settings are back to their defaults after using another version of
Eyetek**: Eyetek 0.8.0 and older set aside settings and profile files from
newer versions as if they were invalid, and start with the default
settings. The files are still in the data folder, renamed with
`.invalid-` and a number, e.g. `settings.json.invalid-1793600000`. Stop
Eyetek, and rename them back (e.g. to `settings.json`) to use them with
the newer version. To go back to your settings in the older version
instead, rename the copy the newer one kept when it updated them, if any
(e.g. `settings.json.v3`), to `settings.json`. To keep using both
versions, give each its own data folder with `EYETEK_HOME`.


## The web app

**The page doesn't load**: check that `eyetek serve` is still running, and
that the address matches the one it printed.

**"Connecting…" at the top right**: the web app has lost its connection to
Eyetek, usually because `eyetek serve` stopped. It reconnects by itself
once Eyetek runs again.

**"Eyetek is busy with a tracking calibration"** (or a gesture
calibration): a calibration is running, perhaps in another browser tab.
Other changes wait until it ends; finish or cancel it there. Closing that
tab cancels it too.

**A placeholder page ("Eyetek is running") instead of the web app**: this
copy of Eyetek was built without its web app, such as a source install
that skipped `npm --prefix webui run build`. See [Install from
source](installation.md#install-from-source).

**Calibration waits for the screen to be filled**: with **Fullscreen** on,
targets wait until the page fills the screen. If the browser doesn't switch
to fullscreen by itself, the page says how; in most browsers on Windows and
Linux, press F11. Or turn **Fullscreen** off.


## Cameras

**No cameras found**: check that the camera is connected, and works in
another app. Then:

- **Linux**: your user needs access to `/dev/video*`, usually by being in
  the `video` group.
- **macOS**: allow camera access for the app that starts Eyetek, usually
  your terminal app, such as Terminal or iTerm (System Settings → Privacy &
  Security → Camera). This applies however Eyetek was installed.
- **Windows**: allow desktop apps to use the camera (Settings → Privacy &
  security → Camera).

**"The camera didn't start. Is it in use?"**: another app (e.g. a video
call) may be using the camera; most cameras serve one app at a time. Close
that app, and start tracking again.

**"Stopped unexpectedly"**: part of the pipeline crashed. Eyetek restarts
it, but gives up after three crashes in two minutes. Run `eyetek serve -v`
to see why in the log.

**The wrong camera is used**: choose the camera on the **Tracking** page.
Calibrations belong to a camera, so the other camera needs its own.

**Calibrations or gesture models are missing after moving the data
folder**: cameras' IDs include the data folder's `.instance-id` file. Copy
it along with the rest (see [Where Eyetek keeps your
data](installation.md#where-eyetek-keeps-your-data)).


## Tracking

**The face isn't found** (the calibration or test shows a hint): light
your face from the front, keep it fully in view, and avoid a bright window
behind you.

**Calibration targets won't complete**: choose a more lenient **Dwell
sensitivity**, and keep your face in view and your head still while
looking at each target.

**The position is offset from where you look**: calibrate again, sitting
as you will when using Eyetek. A calibration only fits the seat, camera
position and screen it was made with. Without a calibration (*None (base
model)* on the overview), tracking is much less accurate.

**Positions are scaled wrong in your app** (too small or too large, more so
far from the top-left corner): your app may convert centimeters to pixels
with a different density than Eyetek. See [Positions in
pixels](integration.md#positions-in-pixels). If you changed the
[screen size](user-guide.md#tracking) since calibrating,
calibrate again.

**The position jitters**: raise **Steadiness**, or use the **Head + Eyes**
mode. Eye-only tracking is the jitteriest.

**The position lags**: lower **Steadiness**, and see
[Performance](#performance).

**Glasses**: reflections on the lenses can make eye tracking less
reliable. Avoid lights reflecting in them, or rely more on the head with
the **Head + Eyes** or **Head** mode.


## Gestures

**A gesture isn't recognized**: check on the **Gestures** page that:

- **Detect gestures** is on.
- The gesture is trained: it doesn't say **Not recorded** or **Needs
  training**.
- Its **Report** switch is on.
- The gesture camera is the one you face.

Then try **Test gestures**: if its bar barely moves when you make the
gesture, record it again, making it clearly and the same way you'll use
it, and train the model.

**A gesture triggers by accident**: record it again with a clearer, larger
movement, and also record the gestures it's confused with (gestures in the
same group learn from each other's recordings). Turn off **Report** for
gestures you don't use, so they can't trigger.

**Shoulder gestures don't work**: the camera needs to see your shoulders.


## Performance

Eyetek runs fastest with an NVIDIA GPU. `eyetek doctor` shows the device
it uses (*Model device*):

- **It says `cpu`, but there's an NVIDIA GPU**: PyTorch may be a CPU-only
  build, or the GPU driver may be missing. Reinstall PyTorch with GPU
  support (see [Installation](installation.md)), and check the driver with
  `nvidia-smi`.
- **"CUDA requested but not available"**: `EYETEK_DEVICE=cuda` is set, but
  PyTorch can't use the GPU. Unset it to let Eyetek choose.

**High CPU use, or a loud fan**: tracking runs models on every video
frame, which keeps the processor busy, most of all without an NVIDIA GPU.
Close other demanding apps. If you don't use gestures, turn off **Detect
gestures**. Stop tracking when you don't need it.


## Apps and the API

**"Can't reach Eyetek at http://127.0.0.1:8080"**: Eyetek isn't running,
or runs at another address. Set the client's address (`Eyetek(url)`, or
`$EYETEK_URL`).

**HTTP 401 or 403** (`Unauthorized` in the Python client): Eyetek runs with
`--public` or a token, and the request lacks it; or it came from a web page
on another site, which Eyetek refuses. See [Security and remote
access](integration.md#security-and-remote-access).

**HTTP 409** (`Busy`): a calibration is running, and changes wait until it
ends.

**The web app works, but your app gets no events**: check that:

- Tracking runs. Start it (e.g. with `eyetek.start()`), and check that the
  camera sees a face: without one, there are no position events. In the
  Body tracking mode there are none either: listen for `joystick` events.
- Your app asks for the right event types. For example,
  `events(["gesture"])` only gets gesture events.
- Your app isn't a web page served from elsewhere: those can't connect
  (see [Browser apps](integration.md#browser-apps)).
- Your app sends the token, if Eyetek runs with `--public`.


## Starting over

To reset Eyetek's settings, stop it and delete `settings.json` from its
data folder. Deleting the whole data folder also removes all calibrations,
gesture models and recordings. See [where it
is](installation.md#where-eyetek-keeps-your-data).


## Getting help

If none of this helps, [open an issue on
GitHub](https://github.com/humatic/eyetek/issues), or write to
[hello@humaticlabs.com](mailto:hello@humaticlabs.com). Please include:

- The output of `eyetek doctor`.
- The log of `eyetek serve -v`, from start until the problem.
- Your operating system, and your camera's model.
- What you did, what you expected, and what happened instead.
