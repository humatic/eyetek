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
