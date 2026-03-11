import logging
import zmq

from contextlib import contextmanager, ExitStack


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
        ('Binding' if bind else 'Connecting'), type_.name, addr)
    socket = context.socket(type_)
    if bind:
        socket.bind(addr)
    else:
        socket.connect(addr)

    # Yield control to calling process
    try:
        yield socket
    finally:
        logger.debug(
            'Closing %s %s socket at "%s" (linger %s)',
            ('bound' if bind else 'connected'), type_.name, addr, linger)
        socket.close(linger)


class ZmqManager:

    # TODO: inherit from ExitStackServer?

    """
    Helper for managing a ZMQ environment consisting of multiple sockets.
    """

    def __init__(self, context=None, auto_term=False, linger=0):

        # The ZMQ context might originate from calling routine or be created
        # by this class. If created here, then do so in the __enter__ method.
        # Also provide a mechanism to auto-terminate the context upon exit.
        # Auto-terminate must be set explicitly.
        self.context = context
        self.auto_term = auto_term

        # Default linger for socket closing
        self.linger = linger

        # Exit stack stuff
        self._stack_obj = ExitStack()
        self._stack = None

    def __enter__(self):
        if not self.context:
            logger.debug('Acquiring global ZMQ context')
            self.context = zmq.Context.instance()
        self._stack = self._stack_obj.__enter__()
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self._stack = None
        self._stack_obj.__exit__(exc_type, exc_value, traceback)
        if self.auto_term:
            logger.debug('Terminating ZMQ context')
            self.context.term()
        self.context = None

    def _new_socket(self, *args, **kwargs):
        if not self._stack:
            raise RuntimeError('ZMQ manager context not entered')
        kwargs.setdefault('context', self.context)
        kwargs.setdefault('linger', self.linger)
        return self._stack.enter_context(zmq_socket(*args, **kwargs))

    def bind(self, type_, addr, **kwargs):
        kwargs['bind'] = True
        return self._new_socket(type_, addr, **kwargs)

    def connect(self, type_, addr, **kwargs):
        kwargs['bind'] = False
        return self._new_socket(type_, addr, **kwargs)

    def subscribe(self, addr, filter_=b''):
        socket = self.connect(zmq.SUB, addr)
        socket.setsockopt(zmq.SUBSCRIBE, filter_)
        return socket

    def get_poller(self, *sockets, flags=zmq.POLLIN):
        poller = zmq.Poller()
        for sock in sockets:
            poller.register(sock, flags)
        return poller
