import logging
import multiprocessing as mp
import rich
import signal
# import sys
import threading
import zmq

from contextlib import contextmanager, ExitStack

from .logging import config_logging_to_queue, multiproc_logging
from .utils import keep_running
from .zmq import ZmqManager


logger = logging.getLogger(__name__)


class BadInput(Exception):
    pass


class ProcMethodTarget:

    """
    Wrapper that executes a BaseProcMethod subclass in a new thread or subproc.
    Responsible for executing critical sections of code prior to instantiating
    method class. Note that this class supports pickling (whereas a locally
    scoped ad-hoc methods may not), a possible requirement when spawning new
    subprocesses.
    """

    def __init__(self, proc_cls, thread=True):
        self.proc_cls = proc_cls
        self.thread = thread

    def __call__(self, *args, log_queue=None, **kwargs):

        # Threads should use the primary thread's logging config.
        # Only subprocs should reconfigure to use the logging queue.
        # If this is a subproc, then logging config is the first thing
        # we need to do.
        if log_queue and not self.thread:
            config_logging_to_queue(log_queue)

        # Disable CTRL-C handling for subprocs. It can interfere with
        # other preferred shutdown mechanisms.
        if not self.thread:
            signal.signal(signal.SIGINT, signal.SIG_IGN)

        # Instantiate and call the method
        method = self.proc_cls(*args, **kwargs)
        method()


class BaseProcMethod:

    def __init__(self, stop_event=None):
        self._stop_event = stop_event

    @classmethod
    def _get_target(cls, thread=True):
        """
        Return a wrapper method for using with threading or multiprocessing.
        """
        return ProcMethodTarget(cls, thread=thread)

    @classmethod
    def start_proc(cls, *args, **kwargs):
        logger.debug('Starting %s subprocess', cls.__name__)
        target = cls._get_target(thread=False)
        proc = mp.Process(target=target, args=args, kwargs=kwargs)
        proc.start()
        return proc

    @classmethod
    def start_thread(cls, *args, **kwargs):
        logger.debug('Starting %s thread', cls.__name__)
        target = cls._get_target(thread=True)
        thread = threading.Thread(target=target, args=args, kwargs=kwargs)
        thread.start()
        return thread

    def keep_running(self):
        return keep_running(self._stop_event)

    def __call__(self, *args, **kwargs):
        cls_name = type(self).__name__
        try:
            self.run(*args, **kwargs)
        except KeyboardInterrupt:
            # We don't want to see this message from subprocesses.
            # If the SIGINT signal is being propagated to subprocs, then
            # there's a chance that the `stop_event` (preferred mechanism)
            # will lock up and cause hanging.
            logger.debug('CTRL-C caught by %s', cls_name)
        except Exception:
            logger.exception('Unhandled exception in %s', cls_name)

    def run(self, *args, **kwargs):
        raise NotImplementedError


class ZmqProcMethod(BaseProcMethod):

    def __call__(self):
        with ZmqManager() as zmq_mgr:
            super().__call__(zmq_mgr)


@contextmanager
def single_instance(zmq_mgr, port):

    # Bind a socket as an easy way to guarantee that this program instance
    # is the only one running on the host machine
    addr = f'tcp://127.0.0.1:{port}'
    logger.debug('Asserting singleton on port %s', port)
    try:
        zmq_mgr.bind('REQ', addr)
    except zmq.error.ZMQError:
        raise BadInput('Singleton already running elsewhere')
    yield


@contextmanager
def join_later(thread_or_proc, timeout=None):
    try:
        yield
    finally:
        thread_or_proc.join(timeout)


class MainProgram:

    # TODO: inherit from ExitStackServer?

    def __init__(self):
        self._stop_event = mp.Event()
        self._stack = None  # ExitStack
        self._log_queue = None
        self._zmq_mgr = None
        self._join_timeout = None

    def __call__(self):
        # Note: Don't wrap in sys.exit(). Allow consumer to manage that.
        return self._run()

    def enter_context(self, obj):
        return self._stack.enter_context(obj)

    def _start_zmq_manager(self):
        self._zmq_mgr = self.enter_context(ZmqManager(auto_term=True))

    def _run(self):

        with ExitStack() as stack:
            self._stack = stack

            # Parse user args
            args = self.parse_args()

            # Configure logging
            self.config_logger(args=args)

            # Start up ZMQ manager
            self._start_zmq_manager()

            # Run main program
            try:
                return self.run(self._zmq_mgr, args=args)
            except BadInput as e:
                logger.error(e)
                rich.print(f'[red]{e}')
                return 3
            except KeyboardInterrupt:
                return 2
            except Exception:
                logger.exception('Unhandled exception raised')
                return 1
            finally:
                logger.debug('Firing stop event')
                self._stop_event.set()

    def run(self, zmq_mgr, args=None):
        raise NotImplementedError

    def config_logger(self, args=None):
        verbose = getattr(args, 'verbose', True)
        self._log_queue = self.enter_context(
            multiproc_logging(
                verbose=verbose,
                file_name='main.log',
                app_dir='/home/rtaylor/Desktop/log_temp',
                ))

    def get_arg_parser(self):
        return None

    def parse_args(self):
        parser = self.get_arg_parser()
        if parser:
            return parser.parse_args()
        return None

    def single_instance(self, port):
        self.enter_context(single_instance(self._zmq_mgr, port))

    def _start_thread_or_proc(self, start_meth, *args, **kwargs):
        obj = start_meth(
            *args,
            log_queue=self._log_queue,
            stop_event=self._stop_event,
            **kwargs,
            )
        self.enter_context(
            join_later(obj, timeout=self._join_timeout))
        return obj

    def start_thread(self, meth_cls, *args, **kwargs):
        assert issubclass(meth_cls, BaseProcMethod)
        start = meth_cls.start_thread
        return self._start_thread_or_proc(start, *args, **kwargs)

    def start_proc(self, meth_cls, *args, **kwargs):
        assert issubclass(meth_cls, BaseProcMethod)
        start = meth_cls.start_proc
        return self._start_thread_or_proc(start, *args, **kwargs)
