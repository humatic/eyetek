# Frequently asked questions

- [What is Eyetek?](#what-is-eyetek)
- [Who is it for?](#who-is-it-for)
- [Can I use it to control my computer?](#can-i-use-it-to-control-my-computer)
- [What do I need?](#what-do-i-need)
- [How accurate is it?](#how-accurate-is-it)
- [Does it record me, or send anything over the internet?](#does-it-record-me-or-send-anything-over-the-internet)
- [Does it work with glasses, in the dark, or with several people?](#does-it-work-with-glasses-in-the-dark-or-with-several-people)
- [Is it free?](#is-it-free)
- [Is it a medical or communication device?](#is-it-a-medical-or-communication-device)
- [How can I help?](#how-can-i-help)


## What is Eyetek?

Software that turns an ordinary webcam into a hands-free input device. It
follows your head and eyes to tell where on the screen you're looking, and
recognizes facial and body gestures, like a smile, raised eyebrows, a wink
or a shrug, that you teach it.


## Who is it for?

Eyetek was made for people who can't easily use a mouse, keyboard or
touchscreen, so that they can navigate and communicate with a computer
using only their eyes, head and face. It's the engine behind Humatic Labs'
work on [webcam-powered assistive
communication](https://humaticlabs.com/projects/gesture-to-voice/).

It's also for anyone building something that reacts to where people look
or how they move: developers of accessible apps and games, researchers
studying gaze and gestures, and makers of interactive installations.


## Can I use it to control my computer?

Not on its own yet. Eyetek is the engine underneath: it reports where you
look and which gestures you make, and an app decides what those do. The
demo app that comes with Eyetek shows the idea, with an on-screen keyboard
you type on by looking at letters and picking them with gestures ([watch
it](https://share.humaticlabs.com/site/videos/eyetek-keyboard-typing-1280x780.webm)).

For developers, connecting an app to Eyetek takes a few lines of code: see
[Integration](integration.md).


## What do I need?

- A computer running Linux, macOS or Windows (Linux is the tested one), or
  a Raspberry Pi 5.
- A webcam: a built-in one or any USB webcam.
- Optionally, an NVIDIA graphics card, which makes Eyetek faster. It runs
  without one too.

See [Installation](installation.md).


## How accurate is it?

Less precise than a dedicated eye tracker, which uses special cameras and
infrared light: think large buttons rather than small links. Webcam eye
tracking alone is easily thrown off by lighting and head position, so
Eyetek combines where your eyes point with where your head points, which
makes it steady enough to reliably hit reasonably sized targets.

Accuracy depends a lot on the setup: an even light on your face, the
camera at the top of the screen, and a calibration made in your usual
seat. See [Tips for good results](user-guide.md#tips-for-good-results).


## Does it record me, or send anything over the internet?

Eyetek processes the video on your computer, and nothing is sent over the
internet: it doesn't need an internet connection at all once installed.

It saves video only when you calibrate, record gestures, or an app asks it
to record, and keeps those recordings in its data folder on your computer.
See [Your data](user-guide.md#your-data).


## Does it work with glasses, in the dark, or with several people?

- **Glasses**: usually, yes. Reflections on the lenses can make eye
  tracking less reliable; tracking that relies more on the head helps.
- **In the dark**: no. The camera needs to see your face, so the room
  needs some light, ideally in front of you.
- **Several people**: Eyetek follows one face at a time, so it works best
  with only its user in view.


## Is it free?

Yes. Eyetek is open source, under the [Apache License
2.0](https://www.apache.org/licenses/LICENSE-2.0): you can use, change and
share it, including in commercial products.


## Is it a medical or communication device?

No. Eyetek is early-stage software that provides input, not a complete
communication system, and it isn't certified as a medical device. It's a
building block for such systems.


## How can I help?

Try it, and tell us what works and what doesn't: open an issue on
[GitHub](https://github.com/humatic/eyetek/issues), or write to
[hello@humaticlabs.com](mailto:hello@humaticlabs.com). Developers can find
how to work on Eyetek in [Development](development.md).
