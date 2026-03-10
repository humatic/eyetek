import logging
import numpy as np

from multiprocessing.shared_memory import SharedMemory


logger = logging.getLogger(__name__)


class ShmBuffer:

    def __init__(self, name=None, create=False, size=0):
        self._name = name
        self._size = size
        self._create = create
        self.data = None

    def __enter__(self):
        if self.data:
            raise ValueError('SharedMemory object already set')
        self.data = SharedMemory(
            create=self._create, size=self._size, name=self._name)
        return self

    def __exit__(self, *args):
        if self.data:
            logger.debug('Closing handle to shared memory: %s', self.data.name)
            self.data.close()
            if self._create:
                logger.debug('Deleting shared memory: %s', self.data.name)
                self.data.unlink()
        self.data = None

    def _assert_set(self):
        if self.data is None:
            raise ValueError('SharedMemory object not set')

    @property
    def name(self):
        self._assert_set()
        return self.data.name

    @property
    def size(self):
        self._assert_set()
        return self.data.size

    def as_ndarray(self):
        self._assert_set()
        dtype = np.uint8  # TODO: support larger data types
        shape = [self.data.size]
        return np.ndarray(shape, dtype=dtype, buffer=self.data.buf)
