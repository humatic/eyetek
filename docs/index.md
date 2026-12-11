# Eyetek documentation

Eyetek is an open-source engine for webcam eye, head and gesture
tracking. It follows your head and eyes to tell where on the screen you're
looking, and recognizes facial and body gestures that you teach it. Apps
built on it turn those into actions, like Eyetek Mouse, which moves the
mouse pointer and clicks. New here? Start with the
[README](https://github.com/humatic/eyetek#readme).

> **Eyetek is beta software, still in development.** Expect bugs, and
> changes between releases, including to its API and settings. See
> [Status and roadmap](status.md) for what works where.


## Get started

- [Installation](installation.md): requirements, the desktop app,
  installing from PyPI, and where Eyetek keeps your data.
- [User guide](user-guide.md): the web app, calibrating tracking,
  teaching gestures, moving the mouse pointer with [Eyetek
  Mouse](user-guide.md#eyetek-mouse), and starting Eyetek at login.
- [Raspberry Pi 5](raspberry-pi.md): installing on a Raspberry Pi.


## Evaluating Eyetek

- [FAQ](faq.md): what Eyetek is and isn't, who it's for, accuracy,
  privacy and hardware.
- [Status and roadmap](status.md): supported platforms, what works, what's
  stable, and what's planned.
- [Your data](user-guide.md#your-data) and [security and remote
  access](integration.md#security-and-remote-access).
- [Changelog](https://github.com/humatic/eyetek/blob/main/CHANGELOG.md)
  and [license](https://github.com/humatic/eyetek/blob/main/LICENSE)
  (Apache 2.0).

<!-- Add here: performance and accuracy, comparison with alternatives,
     model card, assistive use. -->


## Using Eyetek

- [Troubleshooting](troubleshooting.md): what to do when something doesn't
  work, and how to get help.
- [Command line](cli.md): every `eyetek` command and environment variable.
- [Glossary](glossary.md): the terms these docs use, and their other
  names.


## Building on Eyetek

- [Integration](integration.md): events, gesture names, converting
  positions to pixels, the Python client, settings and data (what Eyetek
  keeps, and what apps keep), the client reference, WebSocket,
  ZeroMQ, the HTTP API, recording, and remote access.

<!-- Add here: a tutorial, examples, recipes. -->


## Working on Eyetek

- [Architecture](architecture.md): how Eyetek works inside, from video
  frames to events.
- [Development](development.md): setting up, running, testing, and
  contributing.
- [Repository and builds](repository.md): the repository's layout,
  packaging, versions, generated code, and CI.
- [Release QA](release-qa.md): the checklists to run before tagging a
  release.
