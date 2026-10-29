import logging
import sys
import zmq

from contextlib import contextmanager

from .utils import ExitStackServer


logger = logging.getLogger(__name__)


@contextmanager
def zmq_socket(type_, addr, context=None, bind=False, linger=None):
    """
    Context manager wrapper for typical ZMQ socket lifecycle.
    """

    # Default to global context
    context = context or zmq.Context.instance()

    # Allow strings for socket type for convenience
    type_ = getattr(zmq, type_) if isinstance(type_, str) else type_

    # Init new socket
    logger.debug(
        '%s %s socket at "%s"',
        ("Binding" if bind else "Connecting"),
        type_.name,
        addr,
    )
    socket = context.socket(type_)
    try:
        if bind:
            socket.bind(addr)
        else:
            socket.connect(addr)

        # Yield control to calling process
        yield socket
    finally:
        logger.debug(
            'Closing %s %s socket at "%s" (linger %s)',
            ("bound" if bind else "connected"),
            type_.name,
            addr,
            linger,
        )
        socket.close(linger)


def recv_all(socket, max_count=None):
    """
    Receive all available multipart messages from the socket's buffer in a
    non-blocking fashion. Return the messages as a list of byte string lists.
    Optionally set a maximum number of full messages to receive and return.
    """
    arr = []
    for _ in range(max_count or sys.maxsize):
        try:
            arr.append(socket.recv_multipart(flags=zmq.NOBLOCK))
        except zmq.ZMQError:
            break
    return arr


class ZmqManager(ExitStackServer):
    """
    Helper for managing a ZMQ environment consisting of multiple sockets.
    """

    def __init__(
        self, *args, context=None, auto_term=False, linger=0, **kwargs
    ):
        super().__init__(*args, **kwargs)

        # The ZMQ context might originate from calling routine or be created
        # by this class. If created here, then do so in the __enter__ method.
        # Also provide a mechanism to auto-terminate the context upon exit.
        # Auto-terminate must be set explicitly.
        self.context = context
        self.auto_term = auto_term

        # Default linger for socket closing
        self.linger = linger

    def start(self):
        if not self.context:
            logger.debug("Acquiring global ZMQ context")
            self.context = zmq.Context.instance()
        super().start()

    def stop(self, **kwargs):
        super().stop(**kwargs)
        if self.auto_term:
            logger.debug("Terminating ZMQ context")
            self.context.term()
        self.context = None

    def _new_socket(self, *args, **kwargs):
        kwargs.setdefault("context", self.context)
        kwargs.setdefault("linger", self.linger)
        return self.enter_context(zmq_socket(*args, **kwargs))

    def bind(self, type_, addr, **kwargs):
        kwargs["bind"] = True
        return self._new_socket(type_, addr, **kwargs)

    def connect(self, type_, addr, **kwargs):
        kwargs["bind"] = False
        return self._new_socket(type_, addr, **kwargs)

    def subscribe(self, addr, filter_=b""):
        if not isinstance(filter_, (list, tuple)):
            filter_ = [filter_]
        if not all(isinstance(x, bytes) for x in filter_):
            raise TypeError(
                "Subscription filter must be bytes or list of bytes"
            )
        socket = self.connect(zmq.SUB, addr)
        for f in filter_:
            socket.setsockopt(zmq.SUBSCRIBE, f)
        return socket

    def get_poller(self, *sockets, flags=zmq.POLLIN):
        poller = zmq.Poller()
        for sock in sockets:
            poller.register(sock, flags)
        return poller

    @staticmethod
    def recv_all(*args, **kwargs):
        """Convenience wrapper."""
        return recv_all(*args, **kwargs)
