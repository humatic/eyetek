# flake8: noqa

from . import client
from .fastapi import get_openapi_yaml
from .uvicorn import threaded_web_server


from contextlib import contextmanager

@contextmanager
def get_api_client(host):
    """
    Shortcut context manager yields a default API client.
    """
    config = client.Configuration(host=host)
    with client.ApiClient(config) as api_client:
        api = client.DefaultApi(api_client)
        yield api
