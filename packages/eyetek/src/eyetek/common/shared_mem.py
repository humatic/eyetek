import logging
import numpy as np
import struct

from multiprocessing.shared_memory import SharedMemory, _SHM_SAFE_NAME_LENGTH

from .utils import ExitStackServer


logger = logging.getLogger(__name__)


# Expected max length of SharedMemory.name in bytes
SHM_NAME_MAX_LEN = _SHM_SAFE_NAME_LENGTH


def _validate_shm_name(name):
    """
    Sanity check that SharedMemory names do not exceed a known length.
    Knowing a max length for name makes IPC message code much cleaner.
    """
    if len(name.encode()) > SHM_NAME_MAX_LEN:
        raise ValueError(
            "SharedMemory name more than %i bytes" % SHM_NAME_MAX_LEN
        )


class ShmBuffer:
    def __init__(self, name=None, create=False, size=0):
        self._name = name
        self._size = size
        self._create = create
        self.data = None

    def __enter__(self):
        if self.data:
            raise ValueError("SharedMemory object already set")
        self.data = SharedMemory(
            create=self._create, size=self._size, name=self._name
        )
        _validate_shm_name(self.data.name)
        return self

    def __exit__(self, *args):
        if self.data:
            logger.debug("Closing handle to shared memory: %s", self.data.name)
            self.data.close()
            if self._create:
                logger.debug("Deleting shared memory: %s", self.data.name)
                self.data.unlink()
        self.data = None

    def _assert_set(self):
        if self.data is None:
            raise ValueError("SharedMemory object not set")

    @property
    def name(self):
        self._assert_set()
        return self.data.name

    @property
    def size(self):
        """
        At least the size asked for: some systems (e.g. macOS) round shared
        memory up to whole pages.
        """
        self._assert_set()
        return self.data.size

    def as_ndarray(self):
        self._assert_set()
        dtype = np.uint8  # TODO: support larger data types
        shape = [self.data.size]
        return np.ndarray(shape, dtype=dtype, buffer=self.data.buf)


class ShmRotatingBuffer(ShmBuffer):
    """
    New data is appended in a rotating fashion. Each new data block starts
    with a unique integer identifier (e.g. timestamp) to allow consumers to
    verify correctness. All other header information must be handled externally
    by other means.
    """

    # 8-byte integer identifier
    IDENT_FORMAT = "<Q"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._buf_idx = 0

    def _pack_ident(self, ident):
        return struct.pack(self.IDENT_FORMAT, ident)

    def append_data(self, data, ident):
        assert isinstance(data, bytes)
        assert isinstance(ident, int)

        # Get ident in bytes
        ident = self._pack_ident(ident)

        # Check if new data will fit
        size = len(ident) + len(data)
        assert size <= self.size
        if self.size - self._buf_idx < size:
            # Reset the index; not enough space to fit new data
            self._buf_idx = 0

        # Flash data and ident bytes to buffer
        i = self._buf_idx
        self.data.buf[i : i + len(ident)] = ident
        self.data.buf[i + len(ident) : i + size] = data

        # Update index
        self._buf_idx = i + size

        return i

    def get_data(self, i, size, ident):
        """
        Return byte string at given index and size. Return None if given ident
        fails to match that found at the index.
        """
        assert isinstance(ident, int)

        # Verify that identifiers match
        ident = self._pack_ident(ident)
        buf_ident = self.data.buf[i : i + len(ident)]
        if ident != buf_ident:
            return None

        # Wrap shared memory into ndarray
        i = i + len(ident)
        data = self.data.buf[i : i + size]
        assert len(data) == size

        return data


class ShmCacheServer(ExitStackServer):
    SHM_BUFFER_CLASS = None

    def __init__(self):
        super().__init__()
        self._shm_cache = {}

    def has_shm(self, shm_name):
        return shm_name in self._shm_cache

    def get_shm(self, shm_name):
        return self._shm_cache.get(shm_name, None)

    def set_shm(self, shm):
        self._shm_cache[shm.name] = shm

    def get_shm_buffer_class(self):
        cls_ = self.SHM_BUFFER_CLASS
        if not cls_:
            raise ValueError("Must define a shared memory buffer class")
        assert issubclass(cls_, ShmBuffer)
        return cls_

    def connect_shm(self, shm_name):
        cls_ = self.get_shm_buffer_class()
        logger.debug("Connecting to %s: %s", cls_.__name__, shm_name)
        shm = self.enter_context(cls_(create=False, name=shm_name))
        self.set_shm(shm)
        return shm

    def get_or_connect(self, shm_name):
        shm = self.get_shm(shm_name)
        if shm is None:
            shm = self.connect_shm(shm_name)
        return shm
