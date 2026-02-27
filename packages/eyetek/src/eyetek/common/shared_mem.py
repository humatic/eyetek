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
            self.data.close()
            if self._create:
                logger.debug('Unlinking shared memory: %s', self.data.name)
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


class ShmBufferList:

    def __init__(
            self,
            count=None,
            names=None,
            create=False,
            buf_size=0,
            shm_cls=None,
            ):
        if create:
            if not (isinstance(count, int) and count >= 0):
                raise TypeError('Integer count required')
        else:
            if not isinstance(names, (list, tuple)):
                raise TypeError('List of names required')
        self._shm_cls = shm_cls or ShmBuffer
        assert issubclass(ShmBuffer, self._shm_cls)
        self._count = count
        self._names = names
        self._create = create
        self._buf_size = buf_size
        self._list = None

    def __enter__(self):
        if self._list is not None:
            raise ValueError('SharedMemory list already set')
        kwargs = dict(
            create=self._create,
            size=self._buf_size,
            )
        if self._create:
            self._list = [
                self._shm_cls(**kwargs).__enter__()
                for i in range(self._count)]
        else:
            self._list = [
                self._shm_cls(name=name, **kwargs).__enter__()
                for name in self._names]
        return self

    def __exit__(self, *args):
        if self._list:
            for shm in self._list:
                shm.__exit__(*args)
        self._list = None

    def get_names(self):
        if self._list is None:
            raise ValueError('SharedMemory list not set')
        return [shm.name for shm in self._list]
