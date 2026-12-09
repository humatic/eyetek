# Eyetek Mouse

Hands-free mouse for [Eyetek](https://github.com/humatic/eyetek), the
open-source eye, head and gesture tracking engine. Eyetek Mouse moves your
computer's mouse pointer where you point with your head and eyes, and
clicks when you make a gesture: by default, pucker your lips to click
(hold it to drag), smile to double-click, blink one eye to right-click,
and raise your eyebrows to pause.

A semi-transparent circle shows where Eyetek thinks you point, with a
small crosshair at its center. A click lands where you pointed just before
the gesture began, since making a face moves it a little, on the likeliest
control there: the system's accessibility tree says where buttons, links
and fields are. When two are about as near, a zoom magnifies them, for you
to pick one.

```bash
pip install eyetek-mouse
eyetek serve            # Eyetek itself, in another terminal or as a service
eyetek-mouse doctor     # check that everything's ready
eyetek-mouse            # start moving the pointer
```

`eyetek mouse` runs it too, once installed. Set it up in Eyetek's web app:
calibrate on the **Tracking** page, record and train your gestures on the
**Gestures** page, and choose what each gesture does on the **Mouse**
page. Changes there apply while the mouse runs.

- **Pause**: make the pause gesture (Brows up, to start with). Make it
  again to resume.
- **The menu**: hold the pause gesture for a second. Look at a tile until
  it fills to resume, open the settings, calibrate again, or quit.
- **Take over with a real mouse**: moving it pauses Eyetek Mouse for a few
  seconds (not under Wayland, where it can't tell: pause it first). The
  tray icon, where your desktop has one, pauses and quits too.

| Platform | Moves the pointer with | The circle |
|---|---|---|
| Windows | SendInput | Yes |
| macOS | Quartz events (needs the Accessibility permission) | Yes |
| Linux, X11 | XTest | Yes |
| Linux, Wayland | `/dev/uinput` (needs permission to write it) | No: Wayland doesn't let apps draw over others. The pointer still moves |

`eyetek-mouse doctor` says what's missing on yours. `--dry-run` draws the
circle and logs the clicks without moving the pointer or clicking, to try
your gestures safely.

Eyetek Mouse is alpha software, like Eyetek: see [Status and
roadmap](https://github.com/humatic/eyetek/blob/main/docs/status.md). It
needs the same version of Eyetek.


## License

Apache License 2.0. Copyright 2026 Humatic Labs.
