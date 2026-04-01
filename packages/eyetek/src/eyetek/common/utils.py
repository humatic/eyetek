import json
import logging
import numpy as np
import os
import time

from contextlib import contextmanager, ExitStack
from datetime import datetime, UTC


logger = logging.getLogger(__name__)


def get_now_ms():
    """
    Return the current time in milliseconds. Note that `time.time` returns
    the most accurate time reading available according to the docs.
    """
    return int(time.time() * 1000)


def get_now_str():
    return datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")


def abspath(path):
    return os.path.abspath(os.path.expanduser(path))


def is_hex(s):
    try:
        int(s, 16)
        return True
    except (ValueError, TypeError):
        return False


class ExitStackServer:

    """
    Wraps an ExitStack into a simple server.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._stack = None  # ExitStack

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *args):
        self.stop(exit_args=args)

    def start(self):
        self.start_exit_stack()

    def stop(self, exit_args=None):
        self.stop_exit_stack(exit_args=exit_args)

    def start_exit_stack(self):
        if self._stack:
            raise RuntimeError('Exit stack server already started')
        self._stack = ExitStack().__enter__()  # returns self

    def stop_exit_stack(self, exit_args=None):
        if self._stack:
            assert isinstance(self._stack, ExitStack)
            exit_args = exit_args or (None, None, None)
            self._stack.__exit__(*exit_args)
        self._stack = None

    @contextmanager
    def new_exit_stack(self):
        self.start_exit_stack()
        try:
            yield
        finally:
            self.stop_exit_stack()

    def enter_context(self, obj):
        if not self._stack:
            raise RuntimeError('Exit stack server not yet started')
        return self._stack.enter_context(obj)

    def add_finalizer(self, callback, *args, **kwargs):
        if not self._stack:
            raise RuntimeError('Exit stack server not yet started')
        return self._stack.callback(callback, *args, **kwargs)


def np_save(path, extra=None, compress=False, **kwargs):
    if extra is not None:
        kwargs['extra'] = json.dumps(extra)
    # Open file manually to preserve file extension
    with open(path, 'wb') as f:
        if compress:
            np.savez_compressed(f, **kwargs)
        else:
            np.savez(f, **kwargs)


def np_load(path, as_dict=True, allow_pickle=False):
    data = np.load(path, allow_pickle=allow_pickle)
    k = 'extra'
    extra = data.get(k, None)
    if as_dict:
        data = dict(data)
        data.pop(k, None)
    if extra:
        extra = json.loads(extra.item())
    return data, extra
