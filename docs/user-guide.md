# User guide

How to set up and use Eyetek with its web app: calibrating tracking,
teaching it your gestures, and keeping it running for the apps that use it.

- [How Eyetek works](#how-eyetek-works)
- [Start Eyetek](#start-eyetek)
- [The overview](#the-overview)
- [Tracking](#tracking)
- [Calibrate tracking](#calibrate-tracking)
- [Test tracking](#test-tracking)
- [Gestures](#gestures)
- [Tips for good results](#tips-for-good-results)
- [Your data](#your-data)
- [The demo app](#the-demo-app)


## How Eyetek works

Eyetek watches you through a webcam. For every video frame, it finds your
face and shoulders, estimates where your eyes and head point, and works out
which spot on the screen they point at. It also watches for the gestures
you've taught it, like a smile or raised eyebrows.

What it finds goes out as a stream of *events*: the position on the screen
many times a second, and a message whenever a gesture starts or stops.
Eyetek itself doesn't move your mouse pointer or press keys: apps built on
it decide what a gaze position or a gesture does. See
[Integration](integration.md) for how apps connect.

Everything runs on your computer. Video is processed as it arrives and
isn't sent anywhere.


## Start Eyetek

```bash
eyetek serve --open
```

This starts Eyetek and opens its web app in your browser, at
<http://127.0.0.1:8080>. Keep the command running while you use Eyetek; stop
it with Ctrl+C.

Starting Eyetek doesn't turn on the camera yet. Tracking starts from the
web app, or right away with `eyetek serve --start`. To have tracking start
whenever Eyetek starts, turn on **System → Start tracking with the server**.

Only one Eyetek runs at a time. Its web app only answers on this computer,
unless you start it with `--public` (see [Security and remote
access](integration.md#security-and-remote-access)).


## The overview

![The overview page, with a notice about untrained gesture recordings](images/overview.png)

The overview shows whether tracking is running, and with which camera,
calibration, mode and gestures. **Start tracking** runs it with your saved
settings; **Test tracking** lets you try it. While a model trains or a
recording runs, its progress shows here under **Activity**.

When you've recorded gestures that the gesture model hasn't been trained on
yet, the overview says so, with a button to train it.


## Tracking

![The tracking page](images/tracking.png)

The **Tracking** page sets what moves the cursor:

- **Camera**: the webcam to track with.
- **Mode**: what steers the cursor.
    - **Head + Eyes** (recommended): head movement steers, eye movement
      refines. Steady and precise.
    - **Head**: only head movement steers.
    - **Eyes**: only eye movement steers. Fast, but harder to hold still.
- **Steadiness**: filters out small jitters. Higher is steadier, but less
  responsive to fine movements. *Off* turns the filter off.
- **Calibrations**: the calibrations made for this camera. The *Active* one
  is used whenever tracking runs with this camera; **Use** makes another
  one active. Each shows its *fit error*, how far off (on average, in
  centimeters) it was on its own calibration targets: lower is better. The
  pencil renames a calibration; the trash can deletes it.

Changes apply right away, also while tracking runs.


## Calibrate tracking

A calibration teaches Eyetek where you sit relative to the camera and the
screen. Without one, Eyetek uses a generic model that is much less
accurate. Calibrate once per camera and seat, and again when you move the
camera, the screen, or where you sit.

1. Open **Tracking → New calibration**.
2. Choose the options, or keep the defaults:
    - **Dwell sensitivity**: how steadily your eyes must hold on each
      target. If targets won't complete, try a more lenient setting.
    - **Rounds**: each round shows a target in every corner. More rounds
      take longer, but are more accurate.
    - **Fullscreen**: use the whole screen (recommended).
3. Select **Start**, and sit as you normally would. Once the camera is
   ready, a circle appears in each corner of the screen in turn: look at
   the cross in its center until the circle shrinks away.
4. Eyetek trains the calibration, which takes a few seconds, and uses it
   right away.

![Calibrating: a target in a corner of the screen](images/calibration.png)

If the camera can't see your face, a hint says so; a target only completes
while it can. Escape, or the **Exit** button, stops a calibration without
saving, and so does switching to another window or tab.


## Test tracking

**Tracking → Test** (or **Test tracking** on the overview) shows a bubble
that follows your gaze, and targets to steer it onto. Hold the bubble on a
target until it pops. It's a good way to try modes, steadiness and
calibrations. Escape or **Exit** ends the test.

![Testing tracking: a bubble follows your gaze onto targets](images/tracking-test.png)


## Gestures

![The gestures page](images/gestures.png)

Eyetek can recognize 18 gestures, in four groups:

| Group | Gestures |
|---|---|
| Eyes and brows | Blink left, Blink right, Blink both, Brows up, Brows down |
| Mouth | Pucker, Smile, Smirk left, Smirk right |
| Head | Head turn left, Head turn right, Head nod up, Head nod down, Head tilt left, Head tilt right |
| Shoulders | Shoulder up left, Shoulder up right, Shoulder up both |

Within a group, only one gesture is recognized at a time; gestures from
different groups can happen together. Two more gestures combine others:
*Blink either* (left or right) and *Head tilt either*.

Each camera has one gesture model, trained on recordings of you doing each
gesture. Using a gesture takes two steps: record it, then train the model.

### Record a gesture

1. On the **Gestures** page, select **Record** next to the gesture.
2. Choose how many **Repetitions** to record (more is more reliable), and
   select **Start**.
3. A circle moves from the center of the screen toward its edge, in the
   direction of the arrow shown before you start, and back, several times.
   Do the gesture as it moves out, and relax as it comes back. A countdown
   in the circle shows when the next one starts.

A recording takes about half a minute. Afterwards, **Train now** trains the
model straight away, or **Record another gesture** goes back to record more
first.

![Recording a gesture: a circle sweeps out and back](images/gesture-recording.png)

### Train the model

Training uses the newest recording of every gesture, so record all the
gestures you want first, then train once. Gestures recorded since the last
training show **Needs training**, and the **Train model** button trains
them all together. Training takes a moment; its progress shows on the
page and the overview.

Recording a gesture again replaces its old recording at the next training.

### Choose and test gestures

- **Detect gestures** turns gesture recognition on or off.
- **Camera** chooses which camera watches for gestures. It's usually the
  tracking camera, but can be a second one (setups with several cameras
  are still largely untested).
- **Report**, next to each trained gesture, chooses which gestures Eyetek
  reports to apps.
- **Test gestures** shows a tile for each reported gesture, which lights up
  while the gesture is recognized, with a bar showing how sure Eyetek is.

![Testing gestures: tiles light up as gestures are recognized](images/gesture-test.png)


## Tips for good results

- **Light your face evenly** from the front. Avoid a bright window behind
  you.
- **Put the camera at the top of the screen**, centered, facing you. Keep
  it in place after calibrating.
- **Sit at your usual distance**, with your face fully in view; for the
  shoulder gestures, your shoulders too.
- **Calibrate in the seat you'll use**, and recalibrate when that changes.
- **Make gestures clearly** when recording them, and the same way you'll
  make them later.
- **If the cursor jitters**, raise the steadiness, or use the Head + Eyes
  mode.

More in [Troubleshooting](troubleshooting.md).


## Your data

Eyetek processes video on your computer and doesn't send it anywhere.
Calibrating and recording gestures save recordings, which include webcam
video, in Eyetek's data folder (see [where](installation.md#where-eyetek-keeps-your-data)).
Gesture recordings are needed to train the gesture model again; tracking
calibrations keep the recordings they were made from.

Deleting a calibration in the web app deletes the calibration, but not its
recording. To remove recordings, delete them from the data folder's
`calib/` and `gesture/` folders, or delete the whole folder to start over.


## The demo app

The desktop demo app shows what Eyetek can drive, including an on-screen
keyboard you type on with gaze and gestures. It's installed with
`pip install "eyetek[demo]"` and started with `eyetek demo`. Its main
screen offers:

- **Calibrate**: tracking and gesture calibration, as in the web app.
- **Keyboard**: type by looking at groups of letters and picking one with a
  gesture.
- **Test Cursor** and **Test Grid**: try pointing, and selecting cells of a
  grid.

![The demo app's keyboard](images/demo.png)

The demo app is transitional, while the web app takes over its setup
tasks. It runs its own tracking, so stop `eyetek serve` before starting it.
