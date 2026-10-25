import logging
import logging.handlers
import multiprocessing as mp
import os
import pickle
import sys
import threading
import traceback

from contextlib import contextmanager
from logging import _defaultFormatter, makeLogRecord
from queue import Empty as QueueEmpty


DEFAULT_THROTTLED = [
    'botocore',
    'urllib3',
    'asyncio',
    'httpcore',
    'httpx',
    'numba',
    'matplotlib',
    'zmq.auth',
    'pydub',
    ]


def config_logging(verbose=False, file_name=None, app_dir=None):
    """
    General purpose logging configuration helper.
    """

    # Config root logger
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.DEBUG)
    root_logger.handlers.clear()  # reset any previous handlers

    # Formatter
    formatter = logging.Formatter(
        # '%(asctime)s %(levelname)s: %(message)s',
        # '%(name)s %(asctime)s %(levelname)s: (%(processName)s) %(message)s',
        '%(levelname)s %(asctime)s %(name)s %(processName)s: %(message)s',
        datefmt='%H:%M:%S')

    # Log to stderr
    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)
    stream_handler.setLevel(logging.DEBUG if verbose else logging.INFO)
    root_logger.addHandler(stream_handler)

    # Optionally log to file
    if app_dir:
        log_dir = os.path.join(app_dir, 'log')
        os.makedirs(log_dir, exist_ok=True)
        log_file_path = os.path.join(log_dir, file_name)

        file_handler = logging.handlers.RotatingFileHandler(
            log_file_path,
            maxBytes=5e6,
            backupCount=5,
            encoding='utf-8')
        file_handler.setFormatter(formatter)
        file_handler.setLevel(logging.DEBUG)
        root_logger.addHandler(file_handler)

    # Prevent certain 3rd party loggers from cluttering up the log
    for name in DEFAULT_THROTTLED:
        other_logger = logging.getLogger(name)
        other_logger.setLevel(logging.WARNING)


def serialize_record(record):
    """
    Serialize a log record into a byte string. Adapted from:
    https://github.com/python/cpython/blob/main/Lib/logging/handlers.py
    """
    if record.exc_info and not record.exc_text:
        # Just to get traceback text into record.exc_text
        # https://github.com/python/cpython/blob/main/Lib/logging/__init__.py
        record.exc_text = _defaultFormatter.formatException(record.exc_info)
    # See issue #14436: If msg or args are objects, they may not be
    # available on the receiving end. So we convert the msg % args
    # to a string, save it as msg and zap the args.
    d = dict(record.__dict__)
    d['msg'] = record.getMessage()
    d['args'] = None
    d['exc_info'] = None
    # Issue #25685: delete 'message' if present: redundant with 'msg'
    d.pop('message', None)
    return pickle.dumps(d)


def deserialize_record(record_bytes):
    """
    Deserialize a byte string into a log record.
    """
    return makeLogRecord(pickle.loads(record_bytes))


def config_logging_to_queue(log_queue):
    """
    Configure the root logger to route all log records to a multiprocessing
    or threading queue, to be processed later by a listener. Call this from
    sub-processes in a multiprocessing environment.
    """

    # Reset root logger
    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    root_logger.setLevel(logging.DEBUG)

    # Add built-in handler for queues
    if log_queue:
        queue_handler = logging.handlers.QueueHandler(log_queue)
        root_logger.addHandler(queue_handler)


def handle_queued_log_records(log_queue, timeout=0.1):
    """
    Loop that pulls and processes any log records from the given queue.
    The loop only exits when a None objects is encountered.
    """

    while True:
        try:
            record = log_queue.get(timeout=timeout)
            if record is None:
                # Use None as a sentinel to tell the handler to exit.
                # Note that we don't want to use the shutdown event used
                # elsewhere due to the fact that logging should continue
                # working up to the very last moment.
                break
            logging.getLogger(record.name).handle(record)
        except QueueEmpty:
            pass
        except KeyboardInterrupt:
            break
        except Exception:
            print('Exception while handling log record:', file=sys.stderr)
            traceback.print_exc(file=sys.stderr)


@contextmanager
def multiproc_logging(*args, **kwargs):
    """
    Context manager intended for use from the main process.
    """

    # Main process logging configuration
    config_logging(*args, **kwargs)
    _logger = logging.getLogger(__name__)
    _logger.debug('Starting log queue')

    # Multiprocess queue for logging records
    log_queue = mp.Queue()

    # Start listener thread
    thread = threading.Thread(
        target=handle_queued_log_records,
        args=[log_queue],
        daemon=True,
        )
    thread.start()

    # Yield control to calling process
    try:
        yield log_queue
    finally:

        # Shutdown logging stuff
        _logger.debug('Stopping log queue')
        log_queue.put_nowait(None)  # signal to exit
        thread.join()
