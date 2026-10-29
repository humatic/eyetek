# Raspberry Pi 5

Eyetek runs on a Raspberry Pi 5, on the CPU. This guide follows the
setup Eyetek has been run with. It isn't tested automatically, so details
may need adjusting for your Pi.

- [What to expect](#what-to-expect)
- [Check Python](#check-python)
- [Install Eyetek](#install-eyetek)


## What to expect

- **Raspberry Pi OS (64-bit), Trixie or newer.** Its Python 3.13 works.
  Eyetek needs Python 3.12 or newer, so the older Bookworm, with Python
  3.11, needs a newer Python (see [below](#check-python)).
- **CPU only.** Tracking runs on the Pi's processor, so it's slower than on
  a desktop computer.

<!-- Eyetek was last run on a Pi 5 with MediaPipe 0.10.18, which could
     hang in detect_async (mediapipe#5466). Eyetek now needs MediaPipe
     1.0 or newer, the first with ARM64 builds since then; confirm it on a
     Pi 5, then update docs/status.md and the README. -->

<!-- Add measured frame rates on a Pi 5 here, once known. -->


## Check Python

Check the system's Python version:

```bash
python3 --version
```

If it's older than 3.12, install a newer Python next to it, e.g. with
[pyenv](https://github.com/pyenv/pyenv) (`pyenv install 3.12`), and use it
instead of `python3` below.

<!-- uv's prebuilt Python (`uv python install 3.12`) may be simpler than
     pyenv; verify on a Pi 5 first. -->


## Install Eyetek

Create a virtual environment:

```bash
python3 -m venv ~/eyetek-venv --system-site-packages
source ~/eyetek-venv/bin/activate
```

`--system-site-packages` lets the environment also use Python packages
installed with `apt`, as in the setup this guide follows.

Then install Eyetek's packages. Until Eyetek is on PyPI, build them on
another computer with a [source install](installation.md#install-from-source)
(`uv build --all-packages`, after building the web app), copy the `dist`
folder's `.whl` files to the Pi, and install them there:

```bash
pip install eyetek_client-*.whl eyetek-*.whl
```

Once Eyetek is on PyPI, `pip install eyetek` replaces this step.

Finally, check the setup, and start Eyetek:

```bash
eyetek doctor
eyetek serve --open
```

Continue with the [user guide](user-guide.md).
