import logging

from contextlib import ExitStack


logger = logging.getLogger(__name__)


def keep_running(stop_event):
    """
    Check the given stop event (threading or multiprocessing event) and return
    False if it has been triggered. The event can be None, in which case
    always return True.
    """
    if stop_event and stop_event.is_set():
        return False
    return True


class ExitStackServer:

    """
    Wraps an ExitStack into a simple server.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._stack = None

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

    def start(self):
        self.__enter__()

    def stop(self, *args):
        self.__exit__(None, None, None)

    def enter_context(self, obj):
        if not self._stack:
            raise RuntimeError('Exit stack server not yet started')
        return self._stack.enter_context(obj)
