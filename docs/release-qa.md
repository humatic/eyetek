# Release QA

Run one of these checklists on the `dev` → `main` release pull request,
before merging and tagging it (step 2 of
[Releasing](https://github.com/humatic/eyetek/blob/main/MAINTAINING.md#releasing)).
Copy the list into the pull request and tick it off there; merge and tag
only once every item is checked.

- **Quick QA**: development builds and low-risk changes (docs, small
  fixes).
- **In-depth QA**: production releases. It includes Quick QA.

Platforms are those in [Status and roadmap](status.md#platforms). Each
item runs once, on the platform it names; "any" means one of them.


## Quick QA

- [ ] CI is green on the commit (`ci.yml`).
- [ ] `just check` and `just webui-check` pass locally.
- [ ] `just codegen` leaves no diff.
- [ ] `just build` succeeds; the `eyetek` wheel contains `eyetek/webui/`.
- [ ] Linux: `eyetek doctor` is clean; `eyetek serve` tracks a real webcam
      in the web app.
- [ ] `CHANGELOG.md` lists the changes under the new version.


## In-depth QA

All of Quick QA, then:

**Developer checks**

- [ ] Platforms is green on the commit (`platforms.yml`: macOS, Windows,
      every supported Python).
- [ ] Installers is green when run by hand on the commit
      (`installers.yml`: all three smoke tests).
- [ ] `just site-build` succeeds and the docs read right in
      `just site-dev`.

**Python packages** (any, in a clean virtual environment)

- [ ] The wheels from `just build` install together with `pip`, and
      `eyetek --version` shows the expected version.
- [ ] `eyetek-client` talks to a running `eyetek serve`.

**Installers** (each on its platform, from the workflow's artifacts)

- [ ] Windows `Setup.exe`, macOS `.pkg`, Linux AppImage: install, first
      run completes, the web app opens, quitting stops the server.
- [ ] Any: updating from the previous release keeps settings,
      calibrations and gesture models.
- [ ] Any: uninstalling removes the app and leaves the data folder.

**Features, with a real webcam** (each item once, on the platform named)

- [ ] Linux x86-64, NVIDIA GPU: calibrate tracking; gaze follows the eyes
      in the web app.
- [ ] Linux: teach a gesture, retrain, and see it recognized.
- [ ] Linux, X11: Eyetek Mouse moves, clicks, dwell-clicks and pauses.
- [ ] Linux, Wayland: Eyetek Mouse moves and clicks through
      `/dev/uinput`.
- [ ] Windows: Eyetek Mouse moves and clicks.
- [ ] macOS: camera and accessibility permissions are asked for, then
      Eyetek Mouse moves and clicks.
- [ ] Two cameras at once: each tracks with its own profile.
- [ ] Raspberry Pi 5: install per [the guide](raspberry-pi.md);
      `eyetek serve` tracks.
- [ ] Any: `eyetek demo` runs.
- [ ] Any: settings and profiles from the previous release load.

**Release**

- [ ] `README.md`, [Installation](installation.md) and
      [Status](status.md) match what ships.
- [ ] The site's dev deploy (`site.yml`, `dev.eyetek.io`) looks right.
