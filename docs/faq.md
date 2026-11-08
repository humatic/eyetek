# Frequently asked questions

**About Eyetek**

- [What is Eyetek?](#what-is-eyetek)
- [Who is it for?](#who-is-it-for)
- [Can I use it to control my computer?](#can-i-use-it-to-control-my-computer)
- [Does it work with my AAC software?](#does-it-work-with-my-aac-software)
- [Is it a medical or communication device?](#is-it-a-medical-or-communication-device)
- [Is it free?](#is-it-free)
- [Who makes it?](#who-makes-it)

**Setting it up**

- [What do I need?](#what-do-i-need)
- [Does it work on a tablet, phone or Chromebook?](#does-it-work-on-a-tablet-phone-or-chromebook)
- [Can someone else set it up for me?](#can-someone-else-set-it-up-for-me)
- [Does it start by itself when the computer starts?](#does-it-start-by-itself-when-the-computer-starts)
- [What languages is it in?](#what-languages-is-it-in)

**Using it**

- [How accurate is it?](#how-accurate-is-it)
- [Does it work with glasses, in the dark, or with several people?](#does-it-work-with-glasses-in-the-dark-or-with-several-people)
- [Does it record me, or send anything over the internet?](#does-it-record-me-or-send-anything-over-the-internet)
- [Is my video used to train Eyetek's models?](#is-my-video-used-to-train-eyeteks-models)
- [How can I help?](#how-can-i-help)

<!-- Add questions here as people ask them. -->


## What is Eyetek?

Software that turns an ordinary webcam into a hands-free input device. It
follows your head and eyes to tell where on the screen you're looking. It
also recognizes facial and body gestures that you teach it, like a smile,
raised eyebrows, a wink or a shrug.


## Who is it for?

Eyetek is made for people who can't easily use a mouse, keyboard or
touchscreen. With it, they can navigate and communicate with a computer
using only their eyes, head and face. It's the engine behind Humatic Labs'
work on [webcam-powered assistive
communication](https://humaticlabs.com/projects/gesture-to-voice/).

Today, it's mainly for the people who build such software: developers of
accessible apps and games, researchers who study gaze and gestures, and
makers of interactive installations.


## Can I use it to control my computer?

Yes, with Eyetek Mouse, which comes with Eyetek. It's new and
experimental, and has only been tried on Linux with X11 so far. It moves
your mouse pointer where you point, and clicks when you make a gesture:
to start with, pucker your lips to click (hold it to drag), smile to
double-click, and blink to right-click. Raised eyebrows pause it. Start
Eyetek, then run `eyetek mouse`, and choose the gestures on the web
app's **Mouse** page. See [Eyetek Mouse](user-guide.md#eyetek-mouse).

Eyetek itself is the engine underneath. It reports where you look and
which gestures you make, and an app decides what those do.

The demo app that comes with Eyetek shows the idea. It has an on-screen
keyboard you type on by looking at letters and picking them with gestures
([watch
it](https://share.humaticlabs.com/site/videos/eyetek-keyboard-typing-1280x780.webm)).

For developers, connecting an app to Eyetek takes a few lines of code: see
[Integration](integration.md).


## Does it work with my AAC software?

Software that takes mouse input, such as many communication boards, can
be used through [Eyetek Mouse](user-guide.md#eyetek-mouse), which moves
the mouse pointer and clicks. There's no direct integration with AAC
software yet, and Eyetek doesn't act as a switch or press keys.


## Is it a medical or communication device?

No. Eyetek is early-stage software that provides input. It isn't a
complete communication system, and it isn't certified as a medical device.
It's a building block for such systems.


## Is it free?

Yes. Eyetek is open source, under the [Apache License
2.0](https://www.apache.org/licenses/LICENSE-2.0). You can use it, change
it and share it, including in commercial products.


## Who makes it?

[Humatic Labs](https://humaticlabs.com). Eyetek is alpha software; see
[Status and roadmap](status.md) for what works today and what's planned.


## What do I need?

- **A computer** running Linux, or a Raspberry Pi 5. On macOS (Apple
  Silicon) and Windows, Eyetek's tests pass, but it hasn't been used
  there with a real webcam yet. See [Status and
  roadmap](status.md#platforms).
- **A webcam**: a built-in one, or any USB webcam.
- **Optionally, an NVIDIA graphics card**, which makes Eyetek faster. It
  runs without one too.

See [Installation](installation.md).


## Does it work on a tablet, phone or Chromebook?

Eyetek itself needs a computer (see [What do I need?](#what-do-i-need)).
Its web app, though, opens in any browser. Once Eyetek runs on a
computer, a phone or tablet on the same network can change its settings
(see the next question).


## Can someone else set it up for me?

Yes. A helper can use Eyetek's web app from another device on the same
network, after starting Eyetek with `eyetek serve --public`. Calibration
still happens on your own screen. See [Set it up for someone
else](user-guide.md#set-it-up-for-someone-else).


## Does it start by itself when the computer starts?

Not by default. Eyetek can be set to start at login with your system's
own tools: see [Start Eyetek at login](user-guide.md#start-eyetek-at-login).
Steps for Linux are there; macOS and Windows aren't documented yet.


## What languages is it in?

The web app and the documentation are in English only, for now.


## How accurate is it?

Less precise than a dedicated eye tracker, which uses special cameras and
infrared light. Think large buttons rather than small links.

Webcam eye tracking alone is easily thrown off by lighting and head
position. So Eyetek combines where your eyes point with where your head
points. That makes it steady enough to reliably hit reasonably sized
targets.

Accuracy depends a lot on the setup: an even light on your face, the
camera at the top of the screen, and a calibration made in your usual
seat. See [Tips for good results](user-guide.md#tips-for-good-results).

<!-- Link measured accuracy figures here (docs/performance.md) once they
     exist. -->


## Does it work with glasses, in the dark, or with several people?

- **Glasses**: usually, yes. Reflections on the lenses can make eye
  tracking less reliable. Tracking that relies more on the head helps.
- **In the dark**: no. The camera needs to see your face, so the room
  needs some light, ideally in front of you.
- **Several people**: Eyetek follows one face at a time. It works best
  with only its user in view.


## Does it record me, or send anything over the internet?

Eyetek processes the video on your computer. Nothing is sent over the
internet, and once installed, Eyetek doesn't need an internet connection
at all.

It saves video only in these cases, in its data folder on your computer:

- When you calibrate tracking.
- When you record gestures.
- When an app asks it to record.

See [Your data](user-guide.md#your-data).


## Is my video used to train Eyetek's models?

Only your own, on your computer. Your calibrations and your gesture model
are trained from your recordings, and stay on your computer. Nothing is
sent to Humatic Labs or anyone else.


## How can I help?

Try it, and tell us what works and what doesn't. Open an issue on
[GitHub](https://github.com/humatic/eyetek/issues), or write to
[hello@humaticlabs.com](mailto:hello@humaticlabs.com). Developers can read
how to work on Eyetek in [Development](development.md), and
[CONTRIBUTING.md](https://github.com/humatic/eyetek/blob/main/CONTRIBUTING.md).
