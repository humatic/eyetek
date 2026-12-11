# Eyetek App

[Eyetek](https://github.com/humatic/eyetek) as one desktop app, for people
who want to install Eyetek and use it, not set it up. It puts an icon in
the system tray (the menu bar on macOS) and runs Eyetek's server and
[Eyetek Mouse](https://pypi.org/project/eyetek-mouse/) for you. Settings
stay in Eyetek's web app, which the icon opens.

Install it with Eyetek's installers, from the [latest
release](https://github.com/humatic/eyetek/releases/latest). From a
source checkout, `uv run eyetek-app` starts the same thing. From the icon's menu:

- **Open Eyetek**: Eyetek's web app, in your browser. Starting the app
  again while it runs does the same.
- **Pause or resume the mouse**, and **Mouse control** to turn Eyetek
  Mouse on or off. **Mouse settings** opens its page in the web app.
- **Start at login**: start Eyetek whenever you log in.
- **Open the logs folder**: what to send along with a bug report.
- **Quit**: stops the mouse and the server.

If an Eyetek server is already running (say, `eyetek serve` in a terminal,
or a service), the app uses it, and leaves it running when it quits.
Where the desktop has no tray (GNOME without an extension), a small window
holds the same controls. The app keeps its logs, and whether the mouse
runs, in Eyetek's data folder.

See [Eyetek's documentation](https://github.com/humatic/eyetek/tree/main/docs)
for the rest.
