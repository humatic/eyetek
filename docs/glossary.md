# Glossary

The terms the documentation uses, and the other names the same things go
by in the web app, the command line and the API.

**Angle of view**: how wide a camera sees, horizontally and vertically, at
a frame size. Also called field of view (FOV), as in the settings
(`cameras.<uid>.fov`). See [Camera details](user-guide.md#camera-details).

**Base model**: the generic gaze model that ships with Eyetek. Tracking
uses it until a camera is calibrated; it's much less accurate than a
calibration. Shown as *None (base model)* in the web app, and as the model
id `base` in the API.

**Calibration**: a copy of the base model fine-tuned for one camera and
seat, made by [calibrating tracking](user-guide.md#calibrate-tracking).
The command line and API call it a *tracking model* (`eyetek models
tracking`, `/api/v1/models/tracking`).

**Camera UID**: the ID Eyetek gives each camera, from the camera and the
instance ID (below). Calibrations and gesture models belong to a camera
through it. `eyetek cameras` lists it. It's the same each time the camera
is connected, whatever other cameras are connected and in whatever order.
On Linux and macOS it includes the USB port: the same camera plugged into
another port is another camera, to calibrate again. On Windows it includes
the camera's serial number if it has one, else its port.

**Combined gesture**: a gesture that fires when any of its parts does,
such as *Blink either* (blink left or blink right). It has no recording of
its own.

**Data folder**: where Eyetek keeps settings, calibrations, gesture models
and recordings. `EYETEK_HOME` moves it. See [where it
is](installation.md#where-eyetek-keeps-your-data).

**Dwell**: looking steadily at one spot. Calibration measures dwell on
each target; the dwell sensitivity sets how steady is steady enough.

**Engine**: the part of `eyetek serve` that runs tracking, records,
trains models and keeps settings. See [Architecture](architecture.md#the-engine).

**Event**: a message Eyetek sends to apps, such as a `position` or a
`gesture`. See [Events](integration.md#events).

**Extra camera**: a camera that streams while tracking runs, only to be
watched or recorded. Extra cameras don't affect tracking or gestures.
Chosen on the web app's Monitor page; `extra_cameras` in the settings and
API.

**Eyetek Mouse**: the desktop app, in its own package (`eyetek-mouse`),
that moves the system's mouse pointer where you point and clicks with
gestures. It's an app on Eyetek's API, run with `eyetek mouse`; its
settings are the `mouse` section, on the web app's Mouse page. See
[Eyetek Mouse](user-guide.md#eyetek-mouse).

**Fit error**: how far off a calibration was on its own calibration
targets, on average, in centimeters. Lower is better. The command line
calls it `loss`.

**Gesture**: a facial, head or shoulder movement Eyetek recognizes once
it's been trained on it, such as *Smile* (`SMILE` in events). See the
[list of gestures](integration.md#gesture-names).

**Gesture group**: gestures that can't happen at once, because they use
the same part of the body, such as the mouth gestures. Eyetek recognizes
at most one gesture per group at a time.

**Gesture model**: what recognizes a camera's gestures. Each camera has
one, trained on the newest recording of each gesture.

**Gesture recording**: a recording of you doing one gesture in time with
a moving target, which the gesture model is trained on.

**Instance ID**: an ID of your Eyetek installation, kept in the data
folder as `.instance-id`. It's part of every camera UID.

**Joystick**: a signal that sets how fast the cursor moves, rather than
where it is. The body joystick is driven by leaning, in the *Body*
tracking mode; apps move the cursor with its `joystick` events. With
*Body assist*, it offsets the position from the head and eyes instead.

**Mode** (tracking mode): what steers the position: *Head + Eyes*,
*Head*, *Eyes*, or *Body* (leaning, as a joystick).

**Pipeline**: what runs while tracking: the camera, face and body
landmarking, the models, and filtering. Starting and stopping tracking
starts and stops the pipeline.

**Position**: where on the screen the user points, in centimeters from
the screen's top-left corner. The web app calls it the *cursor*, as apps
often draw it as one; Eyetek itself doesn't move the system's mouse
pointer, but Eyetek Mouse does.

**Profile**: a named set of tracking, gesture and mouse settings, so
that several people can share one computer. One is active at a time, the
Default one unless chosen otherwise. See [Profiles](user-guide.md#profiles).

**Report**: whether Eyetek sends events for a trained gesture. Each
gesture has a **Report** switch on the web app's Gestures page.

**Session**: a calibration in progress. While one runs, Eyetek refuses
other changes (HTTP 409, *busy*).

**Steadiness**: how strongly Eyetek smooths the position to remove
jitter. The settings and API call it `smoothing`.

**Web app**: the setup app in your browser that `eyetek serve` provides.
The command line's help calls it the *web UI*.
