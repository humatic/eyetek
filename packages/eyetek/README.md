# Eyetek

Webcam eye, head, and gesture tracking.


## Install

Requires Python 3.12 or newer:

    pip install eyetek

Include the transitional Qt demo app:

    pip install "eyetek[demo]"

Check that everything works, then start the server:

    eyetek doctor
    eyetek serve --open

`eyetek serve` runs the tracking engine and its HTTP API (with interactive
docs at `/docs`) on <http://127.0.0.1:8080>. It listens on localhost only;
`--public` opens it to the network, protected by an access token.

Other commands (see `eyetek --help`):

- `eyetek status` -- show a running server's status
- `eyetek cameras` / `eyetek models` -- list cameras and trained models
- `eyetek openapi` -- print the HTTP API's OpenAPI schema
- `eyetek demo` / `eyetek monitor` -- the transitional Qt apps (need the
  `demo` extra)
- `eyetek train-gestures` / `eyetek evaluate-gestures` -- gesture model tools

For development, see the README at the root of the repository.


## Python 3.12 on Raspberry Pi 5

The Raspberry Pi 5 ships with Python 3.13, which is too high a version for Mediapipe.

Safely install an older version of Python with [pyenv](https://github.com/pyenv/pyenv):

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

pyenv install 3.12
```

Note: If unable to install any of the dependencies via APT, try clearing the APT sources ([link](https://forums.raspberrypi.com/viewtopic.php?t=334841)):

```bash
cd /var/lib/apt
sudo rm -r lists
sudo apt update
ls -l /var/lib/apt/lists
```

Once Python is installed, create your virtual environment with the new binary:

```bash
~/.pyenv/versions/3.12.13/bin/python3 -m venv .venv --system-site-packages
```

Warning: later versions of Mediapipe are not yet supported on the ARM64 Raspberry Pi 5 (ARM64). Hopefully wheels will eventually be published: https://github.com/google-ai-edge/mediapipe/issues/5965
