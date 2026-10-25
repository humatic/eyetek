# Eyetek Server Package

The core Eyetek backend server package.


## Install

Prerequisites:

    sudo apt install python3 python3-pip python3-venv

Configure a Python virtual environment at the root of the project:

    python3 -m venv .venv

Enable the virtual environment:

    source .venv/bin/activate

Upgrade `pip` before installing any dependencies:

    pip install -U pip

Install all development dependencies:

    pip install -r requirements.txt

Build the project into a Python wheel and install:

    python -m build
    pip install dist/*.whl

Alternatively, install the Python package in development mode:

    pip install -e .

Run unit suite:

    python -m unittest



## Python API Client

The Python API client code is auto-generated using [OpenAPI Generator](https://openapi-generator.tech/docs/installation). Use the following script to trigger a new client build:

    ./build_api_client.sh

The client code is very simple to use:

```python
from eyetek.server.api import get_api_client

host = 'http://localhost:8080'
with get_api_client(host) as api:

    response = api.get_status()
    print(response)

    response = api.get_platform_info()
    print(response)

    response = api.list_cameras()
    print(response)

    response = api.list_models()
    print(response)
```

Equivalently, here's how to use the auto-generated OpenAPI classes directly:

```python
from eyetek.server.api import client

host = 'http://localhost:8080'
config = client.Configuration(host=host)
with client.ApiClient(config) as api_client:
    api = client.DefaultApi(api_client)
    response = api.get_status()
```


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
