# User guide

How to set up and use Eyetek with its web app. It covers calibrating
tracking, teaching Eyetek your gestures, and keeping it running for the
apps that use it.

- [How Eyetek works](#how-eyetek-works)
- [Start Eyetek](#start-eyetek)
- [The overview](#the-overview)
- [Tracking](#tracking)
- [Calibrate tracking](#calibrate-tracking)
- [Test tracking](#test-tracking)
- [Record targets](#record-targets)
- [Gestures](#gestures)
- [Eyetek Mouse](#eyetek-mouse)
- [Monitor](#monitor)
- [Tips for good results](#tips-for-good-results)
- [Start Eyetek at login](#start-eyetek-at-login)
- [Set it up for someone else](#set-it-up-for-someone-else)
- [Profiles](#profiles)
- [Your data](#your-data)
- [Accessibility](#accessibility)
- [The demo app](#the-demo-app)


## How Eyetek works

Eyetek watches you through a webcam. In every video frame, it finds your
face and shoulders. It estimates where your eyes and head point, and works
out which spot on the screen they point at. It also watches for the
gestures you've taught it, like a smile or raised eyebrows.

Eyetek sends what it finds to apps as a stream of *events*. A position
event comes many times a second. A gesture event comes whenever a gesture
starts or stops.

Eyetek itself doesn't move your mouse pointer or press keys. Apps built on
it decide what a position or a gesture does. [Eyetek
Mouse](#eyetek-mouse), which comes with Eyetek, is one: it moves the
pointer where you point, and clicks with your gestures. See
[Integration](integration.md) for how apps connect.

Everything runs on your computer. Video is processed as it arrives, and
isn't sent anywhere.


## Start Eyetek

```bash
eyetek serve --open
```

This starts Eyetek, and opens its web app in your browser at
<http://127.0.0.1:8080>. Keep the command running while you use Eyetek.
Stop it with Ctrl+C.

Starting Eyetek doesn't turn on the camera yet. You start tracking from the
web app, or right away with `eyetek serve --start`. To start tracking
whenever Eyetek starts, turn on **System → Start tracking with the
server**.

Only one Eyetek runs at a time. Its web app only answers on this computer,
unless you start it with `--public` (see [Set it up for someone
else](#set-it-up-for-someone-else)).


## The overview

![The overview page, with a notice about untrained gesture recordings](images/overview.png)

The overview shows whether tracking is running. It also shows the camera,
calibration, mode and gestures in use.

- **Start tracking** runs it with your saved settings.
- **Test tracking** lets you try it.
- **Activity** shows the progress of training and recordings.

An app that uses Eyetek can start tracking with some settings of its own,
for example a different mode for one of its users. While it does, every
page says which app is running tracking and what it changes, and marks
those settings **Overridden**. Your saved settings stay as they are: you
can still change them, and they apply again when the app stops tracking.
**Use my settings** switches to them right away.

When some gesture recordings haven't been trained yet, the overview says
so, with a button to train them.


## Tracking

![The tracking page](images/tracking.png)

The **Tracking** page sets what moves the position on the screen. (The web
app calls it the *cursor*. Apps often draw it as one.)

- **Cameras**: the webcams to track with. With several, each one's
  estimate of where you look is combined with the others', which steadies
  the position; each camera needs its own calibration.
- **Mode**: what steers the position.
    - **Head + Eyes** (recommended): head movement steers, and eye movement
      refines. Steady and precise.
    - **Head**: only head movement steers.
    - **Eyes**: only eye movement steers. Fast, but less accurate.
    - **Body**: leaning pushes the cursor, like a joystick: lean left,
      right, forward (up) or back (down), and the farther you lean from how
      you usually sit, the faster it moves. Small leans, within a few
      degrees, don't move it. It needs no calibration, and it learns your
      resting posture as you go: a lean held for about half a minute
      becomes the new rest.
- **Steadiness**: damps cursor movements smaller than this many
  centimeters on the screen, such as jitter; larger ones pass through
  unchanged. Higher holds the cursor stiller, but makes small, deliberate
  moves sluggish. *Off* turns the filter off.
- **Screen size**: the size of the screen you track on, which turns
  positions in centimeters into pixels. Select **Set**, then enter its
  diagonal, match a bank card's size on screen, or enter its measured width
  and height. Until it's set, Eyetek assumes 96 pixels per inch: tracking
  still works once calibrated, but centimeters are only nominal. After
  changing it, calibrate again.
- **Body assist** (experimental; in the Head + Eyes, Head and Eyes modes,
  in its own section): lean to move the cursor onto the exact spot when
  the head and eyes put it a little off. Your head and eyes move the
  cursor as before; leaning past the dead zone shifts it from where they
  put it, the farther you lean the more, up to 6 cm at the default
  sensitivity (and in proportion to it). Sit back up and it's where your
  head and eyes put it again, so hold the lean while you click. Leaning
  moves your head too, which moves the cursor as well: lean until it's on
  the spot.
- **Body joystick** (in the Body mode), or Body assist's section once it's
  on, sets how leaning works. Changing these restarts tracking, which
  learns your resting posture again.
    - **Dead zone**: how far you can lean, in degrees, before the cursor
      moves.
    - **Sensitivity**: how much faster it moves for each degree past the
      dead zone; with Body assist, how much farther it shifts, which the
      section spells out in centimeters.
    - **Lean measured from**: *Head pose* (recommended) measures where
      your head pivots on your neck, so turning or nodding your head
      hardly counts; the others follow body landmarks.
    - **Your lean**: while tracking runs, how far you lean from rest,
      against the dead zone.
- **Calibrations**: the calibrations made for this camera.
    - The *Active* one is used whenever tracking runs with this camera.
      **Use** makes another one active.
    - Each shows its *fit error*: how far off it was on its own targets, on
      average, in centimeters. Lower is better.
    - The pencil renames a calibration. The trash can deletes it.

Changes apply right away, also while tracking runs.


## Calibrate tracking

A calibration teaches Eyetek where you sit, relative to the camera and the
screen. Without one, Eyetek uses a generic model, which is much less
accurate. Calibrate once per camera and seat. Calibrate again when you move
a camera, the screen, or where you sit. With several tracking cameras, one
calibration does them all, one camera after another, each getting its own.

1. Open **Tracking → New calibration**.
2. Choose the options, or keep the defaults:
    - **Cameras**: the tracking cameras, unless you leave some out.
    - **Dwell sensitivity**: how steadily your eyes must hold on each
      target. If targets won't complete, try a more lenient setting.
    - **Rounds**: each round shows a target in every corner. More rounds
      take longer, but are more accurate.
    - **Fullscreen**: use the whole screen (recommended).
3. Select **Start**, and sit as you normally would. Once the camera is
   ready, a circle appears in each corner of the screen in turn. Look at
   the cross in its center until the circle shrinks away. With several
   cameras, the circles then appear again for the next camera, whose name
   shows before they start: stay seated as you are.
4. Eyetek trains the calibration, which takes a few seconds. It's used
   right away.

<!-- Screenshot to come: replace docs/images/calibration.png. -->
![Screenshot coming soon: calibrating tracking](images/calibration.png)

If the camera can't see your face, a hint says so. A target only completes
while the camera can see your face. To stop a calibration without saving
it, press Escape or select **Exit**. Switching to another window or tab
stops it too.


## Test tracking

**Tracking → Test**, or **Test tracking** on the overview, shows a bubble
that follows your gaze, and targets to steer it onto. Hold the bubble on a
target until it pops. It's a good way to try modes, steadiness and
calibrations. Press Escape or select **Exit** to end the test.

<!-- Screenshot to come: replace docs/images/tracking-test.png. -->
![Screenshot coming soon: testing tracking](images/tracking-test.png)


## Record targets

**Tracking → Record targets** records you looking at a sequence of
targets, on every connected camera at once. It changes nothing in your
tracking: the recording is kept, in the data folder's `record/`, as
training data for Eyetek's base model, the generic model every
calibration starts from (see [`eyetek
train-tracking`](cli.md#eyetek-train-tracking)). The more people, cameras
and screens the base model is trained on, the better it starts for
everyone.

Set the [screen size](#tracking) first: without it, the targets' positions
in centimeters are guesses, and training refuses the recording unless told
otherwise. Then choose the grid the targets are spread over, the rounds
(targets per cell), how long each target holds still, and whether the
targets take random positions within their cells, in random order.
Select **Start**, and after a countdown, follow the circle with your eyes
as it pauses at each spot and glides to the next, keeping your head as it
is. The recording is saved when the sequence ends; to stop without saving
it, press Escape or select **Cancel**.


## Gestures

![The gestures page](images/gestures.png)

Eyetek can recognize 18 gestures, in four groups:

| Group | Gestures |
|---|---|
| Eyes and brows | Blink left, Blink right, Blink both, Brows up, Brows down |
| Mouth | Pucker, Smile, Smirk left, Smirk right |
| Head | Head turn left, Head turn right, Head nod up, Head nod down, Head tilt left, Head tilt right |
| Shoulders | Shoulder up left, Shoulder up right, Shoulder up both |

Within a group, Eyetek recognizes only one gesture at a time. Gestures from
different groups can happen together. Two more gestures combine others:
*Blink either* (left or right) and *Head tilt either*. Apps see these
gestures by their [event names](integration.md#gesture-names).

Each camera has one gesture model, trained on recordings of you doing each
gesture. Using a gesture takes two steps: record it, then train the model.

### Record a gesture

1. On the **Gestures** page, select **Record** next to the gesture.
2. Choose how many **Repetitions** to record. More is more reliable. Then
   select **Start**.
3. A circle moves from the center of the screen toward its edge, in the
   direction of the arrow shown before you start. Then it moves back. This
   repeats several times. Do the gesture as the circle moves out, and relax
   as it comes back. A countdown in the circle shows when the next one
   starts.

A recording takes about half a minute. Afterwards, **Train now** trains the
model straight away. **Record another gesture** lets you record more first.

<!-- Screenshot to come: replace docs/images/gesture-recording.png. -->
![Screenshot coming soon: recording a gesture](images/gesture-recording.png)

### Train the model

Training uses the newest recording of every gesture. So record all the
gestures you want first, then train once.

- Gestures recorded since the last training show **Needs training**.
- **Train model** trains them all together. Its progress shows on the page
  and on the overview.
- Recording a gesture again replaces its old recording at the next
  training.

### Choose and test gestures

- **Detect gestures** turns gesture recognition on or off.
- **Cameras** chooses which cameras watch for gestures, with a switch per
  connected camera. With every switch off, the tracking cameras watch.
  (Setups with several cameras are still little tested with real webcams.)
- **Report**, next to each trained gesture, chooses which gestures Eyetek
  sends to apps.
- **Test gestures** shows a tile for each reported gesture. A tile lights
  up while its gesture is recognized. Its bar shows how sure Eyetek is.

<!-- Screenshot to come: replace docs/images/gesture-test.png. -->
![Screenshot coming soon: testing gestures](images/gesture-test.png)


## Eyetek Mouse

Eyetek Mouse moves your computer's mouse pointer where you point, and
clicks when you make a gesture. It's a desktop app that comes with
Eyetek, and runs while `eyetek serve` does. You set it up on the web
app's [Mouse page](#the-mouse-page). It's new and experimental: so far,
it has only been tried on Linux with X11.

### Start Eyetek Mouse

1. **Get Eyetek ready**: [calibrate tracking](#calibrate-tracking), and
   [record and train](#gestures) the gestures you want to click with. To
   start with, Pucker left-clicks, Smile double-clicks, Blink either
   right-clicks and Brows up pauses; the **Mouse** page changes that.
2. **Check your setup**, with `eyetek serve` running:

    ```bash
    eyetek mouse doctor
    ```

    It checks that the pointer can be moved, with any permission it
    needs (see [Set up your computer](#set-up-your-computer)), your
    monitors, that the circle can be drawn, that Eyetek is running and
    the same version, tracking and its calibration, the screen size,
    that each gesture you've chosen is trained and reported, and whether
    clicks can find controls (the accessibility tree, and grabbing the
    screen). Fix what it marks as a problem.

3. **Try your gestures safely**: `eyetek mouse --dry-run` draws the
   circle and writes each click in the terminal, without moving the
   pointer or clicking.
4. **Start it**:

    ```bash
    eyetek mouse
    ```

    It starts tracking if it isn't running, and then stops it again when
    it quits (`--no-start` leaves tracking alone). If Eyetek isn't
    running yet, it keeps trying to connect. A badge at the top of the
    screen says what's wrong, if anything: e.g. that tracking is off, or
    that gestures are off for the profile, so the circle moves but
    nothing clicks.

A source install includes Eyetek Mouse; with pip, install it with `pip
install eyetek-mouse`. `eyetek-mouse` is the same command. Its options
are in [Command line](cli.md#eyetek-mouse).

### Point and click

A semi-transparent circle follows where you point, with a small crosshair
at its center. It goes on past the edges of the monitor you calibrated on,
onto your other monitors, as your display settings arrange them (at the
calibrated monitor's pixel density, so it's most accurate when they're
alike). With **Mouse → Clicking → Pointer follows** set to
*Always*, the pointer follows the circle; with *On clicks*, it only moves
to click. In the Body tracking mode, leaning moves the circle like a
joystick.

- **Click**: make the left-click gesture. The click lands where you
  pointed just before the gesture began, since making a face moves your
  head a little.
- **Drag**: hold the left-click gesture for about a second while you
  look away from where it went down (by the circle's radius, and at
  least 5 mm), then look where to drop. The button stays down while the
  gesture lasts, and what you drag follows the circle. Eyetek notices a
  gesture's end about half a second late, so the drop goes back to where
  the circle was then: where you looked when you ended the gesture. A
  shorter gesture is a click, wherever you look as it ends.
- **Double click**: two left clicks where you point.
- **Right click** and **middle click** work like the left click, and hold
  too.
- **Scroll**, if you give it a gesture: hold the gesture, and look above
  or below where it started, beyond the circle's edge. The farther you
  look, the faster it scrolls.
- **Settings**, if you give it a gesture, opens the Mouse page in your
  browser.

### Where a click lands

A click goes to the likeliest control near where you pointed, so that it
needn't be exact:

- **On a control** (a button, link, field, check box, tab, menu item, list
  row...): there, kept a little inside its edges.
- **Beside one**: on the nearest control the circle reaches. It's outlined
  a moment, so you see what was clicked.
- **Between two about as near**: the **zoom** opens instead. It shows
  what's around the circle, magnified, in a box with a colored border.
  Point at what you want in it, and make the click gesture again: it
  clicks there. Look before you click: a gesture made the instant the zoom
  appears is ignored, as your eyes hadn't reached it yet. Any click gesture works in the zoom (a double click, a
  right click). The pause gesture closes it, as does pointing outside it
  or leaving it for 10 seconds.
- **Anywhere else**: on the crosshair.

The controls come from the system's accessibility tree, which apps keep
for screen readers. It says what can be clicked, and where. Where an app
has none, Eyetek Mouse looks at the screen's pixels for shapes the size
of a control. On Linux, GTK apps publish their controls, but browsers,
Electron and Qt apps only once the desktop's accessibility is on. On
GNOME:

```bash
gsettings set org.gnome.desktop.interface toolkit-accessibility true
```

Restart those apps after turning it on. Under Wayland, neither the
accessibility tree nor the screen's pixels can be read, so clicks land on
the crosshair, and there's no zoom. While Eyetek Mouse looks at the
screen's pixels, or opens the zoom, the circle disappears for an instant,
so that it isn't in the picture.

To always click on the crosshair, or to use the zoom never or every time,
see **Clicking** on [the Mouse page](#the-mouse-page).

While your face is lost, while Eyetek Mouse is paused, and while tracking
is off or Eyetek can't be reached, it lets go of any button held, and
gestures don't click. When you resume, or your face is found again,
gestures wait a moment (0.3 seconds) before they click again.

Settings you change on the Mouse page apply right away, while Eyetek
Mouse runs.

### Dwell clicking

With **Dwell click** on (on the Mouse page, under **Dwell clicking**),
holding the circle still also clicks, for when gestures are tiring, or
aren't trained yet. A ring around the circle fills while it stays still;
when it's full (after 0.8 seconds, to start with), it clicks where the
circle was, on the likeliest control there, as a gesture would. To click
again, move the circle at least its own width away first: one look, one
click. A gesture's click counts too, so holding still after one doesn't
click twice. When Eyetek Mouse starts or resumes, or your face comes
back, the circle needs to move before a dwell clicks, and none count
while you make the pause gesture.

A toolbar at the screen's right edge chooses what the next dwell click
does: dwell on one of its tiles (or click it) to pick **Left** (the
usual), **Double**, **Right**, or **Drag**: a dwell presses, the pointer
follows the circle, and the next dwell drops. Double, right and drag are
for one click, then it's back to left. **Off** stops dwell clicking until
you pick another. **Toolbar** on the Mouse page hides it, if it's in the
way; dwell clicks are then left clicks.

In the zoom, a dwell on what it shows picks it, as the click that opened
it (a gesture's, or the toolbar's kind), once you've looked at it.
Under Wayland the toolbar can't be shown, nor the ring: dwell clicks are
left clicks there.

### Pause, the menu, and quitting

- **Pause**: make the pause gesture (Brows up, to start with). The circle
  dims, and a badge says how to resume. Make the gesture again to resume.
- **The menu**: hold the pause gesture for a second. Four big tiles
  appear: **Resume**, **Settings** (opens the Mouse page), **Calibrate**
  (opens a new calibration in the web app, and pauses) and **Quit**. Look
  at a tile for 1.5 seconds, until it fills, or look at it and make the
  left-click gesture. The pause gesture closes the menu.
- **Take over with a real mouse**: moving it pauses Eyetek Mouse for 3
  seconds ("Paused while you use the mouse"), so that you or a helper can
  use it. Under Wayland, Eyetek Mouse can't tell, so pause it first.
- **The tray icon**, where your desktop has a tray, has **Pause** (or
  **Resume**), **Open the menu**, **Settings** and **Quit**. GNOME shows
  tray icons only with an extension.
- **Quit** from the menu or the tray, or with Ctrl+C in its terminal.
  Eyetek Mouse lets go of any button held as it quits.

### Set up your computer

| Platform | Moves the pointer with | Finds controls with | Setup | The circle |
|---|---|---|---|---|
| Windows | SendInput | UI Automation | None | Yes |
| macOS | Quartz events | The AX API | The Accessibility permission, and Screen Recording for the zoom | Yes |
| Linux, X11 | XTest | AT-SPI | None (the desktop's accessibility for browsers) | Yes, with a compositing manager |
| Linux, Wayland | `/dev/uinput` | Nothing: clicks land on the crosshair | Permission to write `/dev/uinput` | No: notifications say what it would |

Linux with X11 has been tried, and GNOME under Wayland in part (the menu
and the notifications); Windows and macOS are untested. `eyetek mouse doctor` says what's missing on yours.

- **Windows**: the windows of programs running as administrator ignore
  Eyetek Mouse, unless it runs as administrator too. The circle is left
  out of screen captures (from Windows 10 version 2004), so that it's not
  in the zoom's picture: it doesn't show in screen recordings or shared
  screens either.
- **macOS**: the app that runs Eyetek Mouse, such as Terminal, needs the
  Accessibility permission, in System Settings > Privacy & Security >
  Accessibility. `eyetek mouse doctor` asks for it. Start Eyetek Mouse
  again after allowing it. To find controls in the screen's pixels where
  an app doesn't publish them, and for the zoom, it needs the Screen
  Recording permission too, in the same place: Eyetek Mouse and its
  doctor ask for it. Chrome and Electron apps
  may not publish their web pages' controls until a screen reader has
  asked them; there, clicks snap from the pixels.
- **Linux, X11**: browsers, Electron and Qt apps publish their controls
  only once the desktop's accessibility is on (see [Where a click
  lands](#where-a-click-lands)).
- **Linux, Wayland**: Eyetek Mouse moves the pointer through a virtual
  input device, `/dev/uinput`, which needs permission to write it. A udev
  rule gives it to the person logged in at the computer. Create
  `/etc/udev/rules.d/60-eyetek-uinput.rules` containing:

    ```text
    KERNEL=="uinput", SUBSYSTEM=="misc", TAG+="uaccess", OPTIONS+="static_node=uinput"
    ```

    Then load the module and apply the rule:

    ```bash
    sudo modprobe uinput
    sudo udevadm control --reload && sudo udevadm trigger
    ```

    Note that any program you run can then send input as a mouse.

The circle needs a desktop that can draw see-through windows over the
others: Windows, macOS, or X11 with a compositing manager (GNOME, KDE and
most desktops have one). Under Wayland, and on X11 without a compositor,
the pointer still moves and clicks, but the circle isn't drawn. What its
badge would say (paused, resumed, Eyetek out of reach, tracking off)
comes as desktop notifications instead, and the menu opens full screen.
Under Wayland, clicks also land on the crosshair, with no zoom, as apps
there can't tell where their controls are, nor the screen be grabbed.

### Start Eyetek Mouse at login

Eyetek Mouse has to run in your desktop session, where it can reach the
screen. Start it with your desktop's own startup applications (an
autostart entry that runs `eyetek mouse`), not as a service like the one
for `eyetek serve` in [Start Eyetek at login](#start-eyetek-at-login). It
connects once Eyetek is up.

### The Mouse page

<!-- Screenshot to come: docs/images/mouse.png, once the page is final. -->

The **Mouse** page in the web app holds Eyetek Mouse's settings.

- **Gestures**: the gesture that triggers each action, or none. A gesture
  can trigger only one action. To start with, Pucker left-clicks, Smile
  double-clicks, Blink either right-clicks and Brows up pauses. A
  combined gesture fires with its parts, so while *Blink either* has an
  action, *Blink left* and *Blink right* can't have another. At the top
  of the card, the page says when gestures are off, or a gesture you've
  chosen isn't trained or reported, with a button to turn them on,
  report them, or go and record them.
    - **Left click**, **Right click** and **Middle click** hold the
      button down while the gesture lasts: a short gesture clicks, a long
      one drags.
    - **Double click**: two left clicks where you point.
    - **Scroll**: while the gesture lasts, looking above or below where it
      started scrolls up or down.
    - **Pause**: stops the mouse from moving and clicking until you make
      the gesture again. Held, it opens the mouse's menu.
    - **Settings**: opens this page in your browser. The mouse's menu
      offers it too.
- **Cursor**: the circle the mouse draws where you point, with a preview:
  its **Diameter** on the screen, in millimeters (a click lands within
  it), its **Opacity** and **Color**, and whether a **Crosshair** marks
  its center.
- **Clicking**: how the pointer and clicks follow the circle.
    - **Pointer follows**: *Always* keeps the system's pointer on the
      circle, so hovering works; *On clicks* moves it only when a click
      fires, so looking around doesn't open menus.
    - **Click lands**: *On the likeliest control* near where you pointed
      (see [Where a click lands](#where-a-click-lands)), or *On the
      crosshair*, the circle's center, whatever is there.
    - **Zoom**: whether a click first magnifies what's around the
      circle, for you to point at what you want and click again:
      *Never*, *When unsure* (when two controls are about as near) or
      *Always*. **Magnification** sets how much.
    - **Lost after**: without a position for this long, the circle shows
      that your face is lost, and clicks are ignored.
- **Dwell clicking**: **Dwell click** turns it on, **Hold still for**
  sets how long the circle stays still to click (0.3 to 3 seconds), and
  **Toolbar** shows or hides its toolbar of click types. See [Dwell
  clicking](#dwell-clicking).
- **Screen**: the **Monitor** your tracking was calibrated on, by name
  (empty for the main one; the circle goes onto the others too), and the
  **Screen size**, which turns Eyetek's centimeters into pixels and so
  sets the circle's size (96 pixels per inch until it's set); **Set**
  takes you to where you measure it.
- **Reset to defaults** puts every setting on the page back.

Changes are saved right away, in the active profile.


## Monitor

The **Monitor** page shows what the cameras see, live, while tracking
runs. It's the place to check that Eyetek finds your face and body, and to
record sessions.

<!-- Screenshot to come: replace docs/images/monitor.png. -->
![Screenshot coming soon: the Monitor page](images/monitor.png)

- **Face landmarks** and **Body landmarks** draw what MediaPipe finds over
  the video: red points on the face, green points on the body. If none
  appear, Eyetek can't see you well; see [Tips for good
  results](#tips-for-good-results).
- **Cameras** lists the connected cameras. The tracking cameras always
  stream while tracking runs, and so do the gesture cameras when gestures
  are on. Turn on **Stream** for any other camera to watch and record
  it too. These extra cameras don't affect tracking or gestures, and stay
  on until you turn them off. **Details** opens what's known about a
  camera (see [Camera details](#camera-details)).
- **Recording** saves every streaming camera's video, with the landmarks
  and positions Eyetek finds, in the data folder's `record/` folder. An
  optional note is saved with it. Under **Show advanced options**,
  recorder plugins can add data of their own. See [Recording
  data](integration.md#recording-data) for what a recording contains.

The page starts tracking only when you select **Start tracking**. To watch
another computer's cameras, open that computer's web app: start Eyetek
there with `eyetek serve --public` (see [Set it up for someone
else](#set-it-up-for-someone-else)).


### Camera details

A camera's details page, from **Details** on the Monitor page, holds
two facts about it. Neither is needed for tracking: calibration estimates
what isn't set. They make recordings more useful for training models from
many recordings, which note them, or note them as unknown.

- **Angle of view**: how wide the camera sees, horizontally and
  vertically, at a frame size. To measure it, select **Open the
  chessboard**. Print it, or select **Download image** and send the image
  to a phone or tablet (by message or email, say) to show it there at full
  brightness. Then select **Measure** and hold the chessboard up to the
  camera, whole and flat, at different angles and distances, holding it
  fairly still at each: views of a board on the move don't count. Once
  Eyetek has 15 different views, it fits the angles, leaving out corners
  (and views) that fit badly. Save the result if
  the fit error is small (under a pixel). Or enter the angles from the
  camera's specifications. Measuring pauses tracking until it's done.
- **Built into the screen**: whether the camera never moves relative to
  the screen, like a laptop's.


## Tips for good results

- **Light your face evenly** from the front. Avoid a bright window behind
  you.
- **Put the camera at the top of the screen**, centered and facing you.
  Keep it in place after calibrating.
- **Sit at your usual distance**, with your face fully in view. For the
  shoulder gestures, keep your shoulders in view too.
- **Calibrate in the seat you'll use**, and calibrate again when that
  changes.
- **Make gestures clearly** when you record them, the same way you'll make
  them later.
- **If the position jitters**, raise the steadiness, or use the Head + Eyes
  mode.

More in [Troubleshooting](troubleshooting.md).


## Start Eyetek at login

Eyetek doesn't install itself as a service. To run it whenever you log
in, use your system's own tools. Combine this with **System → Start
tracking with the server**, or add `--start` to the command, to start
tracking too.

### Linux

On Linux with systemd (most distributions), create a user service:

1. Find the `eyetek` command's full path: run `command -v eyetek` where
   `eyetek` works (e.g. with its virtual environment active).
2. Create `~/.config/systemd/user/eyetek.service` with this content, with
   your path in `ExecStart`:

    ```ini
    [Unit]
    Description=Eyetek

    [Service]
    ExecStart=/home/me/eyetek/.venv/bin/eyetek serve --start
    Restart=on-failure

    [Install]
    WantedBy=default.target
    ```

3. Enable and start it:

    ```bash
    systemctl --user daemon-reload
    systemctl --user enable --now eyetek
    ```

Eyetek then starts whenever you log in. `systemctl --user status eyetek`
shows whether it runs, and `journalctl --user -u eyetek` shows its log.

### macOS and Windows

Not documented yet. A LaunchAgent (macOS) or a Task Scheduler task
(Windows) that runs `eyetek serve` at login should work, but hasn't been
tested.

<!-- Add tested macOS and Windows steps here. -->


## Set it up for someone else

A caregiver or helper can change Eyetek's settings from another device,
such as a phone, tablet or laptop on the same network:

1. On the user's computer, start Eyetek with `eyetek serve --public`. It
   prints an address with an access token, like
   `http://192.168.1.20:8080/?token=...`.
2. Open that address on the other device. The token is remembered there.

Calibrate tracking in a browser on the user's own screen, since a
calibration fits the screen it's made on. Record gestures on a screen the
user can see. Settings, training and testing work from any device.

Only use `--public` on a network you trust, such as your home network:
see [Security and remote access](integration.md#security-and-remote-access).


## Profiles

Profiles let several people share one computer, each with their own
tracking, gesture and mouse settings: the camera, mode, steadiness, active
calibration, gestures, and the [Mouse](#the-mouse-page) page's settings.
The header shows the active profile; choose another there. Everything you
change applies to the active profile.

Some settings belong to the computer, and every profile shares them: the
screen size, the cameras' details, extra cameras on the Monitor page, and
startup. Once there's more than one profile, these are marked **All
profiles**. Calibrations, gesture recordings and gesture models are shared
too: each profile chooses which calibration and gesture model it uses.
Gesture recordings belong to the camera, so training uses the newest
recording of each gesture, whoever made it.

**System → Profiles** adds, renames and deletes profiles. A new profile
starts with the active profile's settings. The Default profile is active
when Eyetek starts, unless it's started with `eyetek serve --profile ID`.
Apps built on Eyetek can choose the profile too.


## Your data

Eyetek processes video on your computer and doesn't send it anywhere. Some
things save recordings, which include webcam video, in Eyetek's data
folder (see [where](installation.md#where-eyetek-keeps-your-data)):

- **Calibrating tracking** saves a recording. The calibration keeps it.
- **Recording a gesture** saves a recording. Training the gesture model
  needs it, now and later.
- **Apps** can ask Eyetek to record.

Deleting a calibration in the web app doesn't delete its recording. To
remove recordings, delete them from the data folder's `calib/` and
`gesture/` folders. To start over, delete the whole data folder.


## Accessibility

The web app is built to be easy to see and use:

- Buttons and other controls are at least 44 pixels tall, and the base
  text size is 17 pixels.
- It follows your system's light or dark setting.
- Every control has a label for screen readers, and works with the
  keyboard.
- It's tested in Chrome. Calibration and the tests use fullscreen.
- It's in English only, for now.

If something gets in your way, please [open an
issue](https://github.com/humatic/eyetek/issues), or write to
[hello@humaticlabs.com](mailto:hello@humaticlabs.com).


## The demo app

The desktop demo app shows what Eyetek can drive. It includes an on-screen
keyboard you type on with gaze and gestures. It uses the calibrations and
gesture models made in the web app. Its main screen offers:

- **Keyboard**: type by looking at a group of letters, then picking one
  with a gesture.
- **Test Cursor** and **Test Grid**: try pointing, and selecting the cells
  of a grid.

<!-- Screenshot to come: replace docs/images/demo.png. -->
![Screenshot coming soon: the demo app's keyboard](images/demo.png)

To start it, stop `eyetek serve` first, since the demo app runs its own
tracking. Then run `eyetek demo`. A source install includes it. With
`pip`, it needs the `eyetek-demo` package (`pip install eyetek-demo`).

The demo app is transitional: the web app is taking over its setup tasks.
