# Raspberry Pi 5

Eyetek runs on a Raspberry Pi 5, on the CPU. This guide follows the
setup Eyetek has been run with. It isn't tested automatically, so details
may need adjusting for your Pi.

- [What to expect](#what-to-expect)
- [Install Python 3.12](#install-python-312)
- [Install Eyetek](#install-eyetek)
- [If tracking freezes](#if-tracking-freezes)


## What to expect

- **Python 3.12 is needed.** Raspberry Pi OS comes with Python 3.13, but
  MediaPipe's builds for the Pi need Python 3.12.
- **An older MediaPipe.** Newer MediaPipe versions aren't available for
  the Pi's processor (ARM64) yet; see
  [mediapipe#5965](https://github.com/google-ai-edge/mediapipe/issues/5965).
  The older version Eyetek uses there can hang now and then (see
  [below](#if-tracking-freezes)).
- **CPU only.** Tracking runs on the Pi's processor, so it's slower than on
  a desktop computer.

<!-- Add measured frame rates on a Pi 5 here, once known. -->


## Install Python 3.12

Install Python 3.12 next to the system's Python with
[pyenv](https://github.com/pyenv/pyenv). First, pyenv and the tools to
build Python:

```bash
curl -fsSL https://pyenv.run | bash

echo 'export PYENV_ROOT="$HOME/.pyenv"' >> ~/.bashrc
echo '[[ -d $PYENV_ROOT/bin ]] && export PATH="$PYENV_ROOT/bin:$PATH"' >> ~/.bashrc
echo 'eval "$(pyenv init - bash)"' >> ~/.bashrc

echo 'export PYENV_ROOT="$HOME/.pyenv"' >> ~/.profile
echo '[[ -d $PYENV_ROOT/bin ]] && export PATH="$PYENV_ROOT/bin:$PATH"' >> ~/.profile
echo 'eval "$(pyenv init - bash)"' >> ~/.profile

sudo apt update
sudo apt install -y libssl-dev zlib1g-dev libbz2-dev \
    libreadline-dev libsqlite3-dev llvm libncurses5-dev \
    libncursesw5-dev xz-utils tk-dev libgdbm-dev lzma tcl-dev \
    libxml2-dev libxmlsec1-dev libffi-dev liblzma-dev wget curl make \
    build-essential openssl
```

Then open a new terminal, and build Python 3.12:

```bash
pyenv install 3.12
```

If `apt` fails because its package lists are broken, clearing them can
help ([details](https://forums.raspberrypi.com/viewtopic.php?t=334841)).
This deletes apt's downloaded lists, which `apt update` downloads again:

```bash
sudo rm -r /var/lib/apt/lists
sudo apt update
```

<!-- uv's prebuilt Python (`uv python install 3.12`) may replace the steps
     above; verify on a Pi 5 first. -->


## Install Eyetek

Create a virtual environment with Python 3.12. Use the version that pyenv
installed (`pyenv versions` lists it):

```bash
~/.pyenv/versions/3.12.13/bin/python3 -m venv ~/eyetek-venv --system-site-packages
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

pip chooses the newest MediaPipe available for the Pi. Once Eyetek is on
PyPI, `pip install eyetek` replaces this step.

Finally, check the setup, and start Eyetek:

```bash
eyetek doctor
eyetek serve --open
```

Continue with the [user guide](user-guide.md).


## If tracking freezes

On the Pi, MediaPipe can occasionally hang. Tracking then stops updating,
but Eyetek doesn't crash, so it doesn't restart by itself. Stop Eyetek
with Ctrl+C, or `systemctl --user restart eyetek` if it [runs as a
service](user-guide.md#start-eyetek-at-login), and start it again.
