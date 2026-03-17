import json
import logging
import numpy as np
import os
import time

from contextlib import contextmanager, ExitStack


logger = logging.getLogger(__name__)


def get_now_ms():
    """
    Return the current time in milliseconds. Note that `time.time` returns
    the most accurate time reading available according to the docs.
    """
    return int(time.time() * 1000)


def abspath(path):
    return os.path.abspath(os.path.expanduser(path))


def keep_running(stop_event):
    """
    Check the given stop event (threading or multiprocessing event) and return
    False if it has been triggered. The event can be None, in which case
    always return True.
    """
    return not (stop_event and stop_event.is_set())


class ExitStackServer:

    """
    Wraps an ExitStack into a simple server.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._stack = None  # ExitStack

    def __enter__(self):
        if self._stack:
            raise RuntimeError('Exit stack server already started')
        self._stack = ExitStack().__enter__()  # returns self
        return self

    def __exit__(self, *args):
        if self._stack:
            assert isinstance(self._stack, ExitStack)
            self._stack.__exit__(*args)
        self._stack = None

    @contextmanager
    def new_exit_stack(self):
        with self:
            yield self

    def start_exit_stack(self):
        self.__enter__()

    def stop_exit_stack(self, *args):
        args = args or (None, None, None)
        self.__exit__(*args)

    def enter_context(self, obj):
        if not self._stack:
            raise RuntimeError('Exit stack server not yet started')
        return self._stack.enter_context(obj)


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
