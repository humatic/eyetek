import argparse
import logging
import multiprocessing as mp
import rich
import sys
import threading
import time
import zmq

from contextlib import contextmanager
from multiprocessing.managers import SharedMemoryManager

from .logging import config_logging_to_queue
from .utils import keep_running
from .zmq import ZmqManager


logger = logging.getLogger(__name__)


class BaseProcMethod:

    def __init__(self, log_queue=None, stop_event=None):
        config_logging_to_queue(log_queue=log_queue)  # prioritize this
        self._stop_event = stop_event

    @classmethod
    def get_proc_target(cls):
        """
        Return a wrapper method for using with `mp.Process(target=...)`.
        """
        def target(*args, **kwargs):
            method = cls(*args, **kwargs)
            method()
        return target

    @classmethod
    def start_proc(cls, *args, **kwargs):
        target = cls.get_proc_target()
        proc = mp.Process(target=target, args=args, kwargs=kwargs)
        proc.start()
        return proc

    def keep_running(self):
        return keep_running(self._stop_event)

    def __call__(self):
        try:
            self.run()
        except KeyboardInterrupt:
            pass

    def run(self, *args, **kwargs):
        raise NotImplementedError


class ZmqProcMethod(BaseProcMethod):

    def __call__(self):
        try:
            with ZmqManager() as zmq_mgr:
                self.run(zmq_mgr)
        except KeyboardInterrupt:
            pass










@contextmanager
def single_instance(port=None, zmq_context=None):

    # Create a new ZMQ context if one is not supplied by calling proc
    own_zmq_context = not zmq_context
    if own_zmq_context:
        logger.debug('Creating ZMQ context')
        zmq_context = zmq.Context()

    # Bind a socket as an easy way to guarantee that out daemon is the
    # only daemon running on the host machine
    port = port or SINGLETON_PORT
    logger.debug(f'Binding singleton port: {port}')
    socket = zmq_context.socket(zmq.REQ)
    try:
        socket.bind(f'tcp://127.0.0.1:{port}')
    except zmq.error.ZMQError:
        raise BadInput('Daemon already running in another process')
    else:
        yield
    finally:
        logger.debug('Closing singleton socket')
        socket.close(0)
        if own_zmq_context:
            logger.debug('Terminating ZMQ context')
            zmq_context.term()



class CameraManagerThread(threading.Thread):

    def __init__(self):
        super().__init__(daemon=True, name='camera-manager')
        self._stopping = False

    def stop(self):
        self._stopping = True

    def run(self):
        while not self._stopping:
            time.sleep(1)
            print('cam')
        print('stopped')


class BaseArbiter:
    pass


class BadInput(Exception):
    pass


class MainProgram:

    def parse_args(self):
        return None

    def config_logger(self, args):
        pass

    def run(self, args):
        pass

    def _run(self):

        # Parse user args
        args = self.parse_args()

        # Configure logging
        self.config_logger(args)

        # Run main program
        try:
            sys.exit(self.run(args))
        except BadInput as e:
            logger.error(e)
            rich.print(f'[red]{e}')
            sys.exit(3)
        except KeyboardInterrupt:
            sys.exit(2)
        except Exception:
            logger.exception('Unhandled exception raised')
            sys.exit(1)

    def __call__(self):
        self._run()


class TestProgram(MainProgram):

    def run(self, args):
        t = CameraManagerThread()
        t.start()

        try:
            while True:
                time.sleep(0.1)
        finally:
            t.stop()
            t.join()


if __name__ == '__main__':
    # main = TestProgram()
    # main()


    from pydantic import BaseModel, TypeAdapter

    class User(BaseModel):
        id: int
        name: str
        num: bytes


    user = User(id=1, name="Test User", num=0x0012343232)

    # Use TypeAdapter to get bytes directly
    user_bytes = TypeAdapter(User).dump_json(user)

    print(f"Serialized bytes: {user_bytes}")
    print(f"Type: {type(user_bytes)}", len(user_bytes))


    import pickle
    from pydantic import BaseModel


    # Serialize the object to a bytes object
    user_bytes = pickle.dumps(user)

    print(f"Serialized bytes: {user_bytes}")
    print(f"Type: {type(user_bytes)}", len(user_bytes))

    # To deserialize back to a Pydantic object
    deserialized_user = pickle.loads(user_bytes)
    print(f"Deserialized object: {deserialized_user}")
