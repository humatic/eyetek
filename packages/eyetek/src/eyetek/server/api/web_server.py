import logging
import threading
import uvicorn

from contextlib import contextmanager

from ..addresses import WEB_API_ADDR
from .api_app import app

logger = logging.getLogger(__name__)


def split_addr(addr):
    try:
        host, port = addr.split(':')
        port = int(port)
    except ValueError:
        raise ValueError('Invalid address: %s', repr(addr))
    return host, port


def remove_all_handlers(logger):

    for h in logger.handlers[:]:
        try:
            h.flush()
            h.close()
        except Exception:
            pass
        logger.removeHandler(h)


def config_uvicorn_logging():
    """
    Configure uvicorn to use main app logging.
    """

    _logger = logging.getLogger('uvicorn')
    _logger.setLevel(logging.WARNING)
    _logger.propagate = True
    remove_all_handlers(_logger)

    _logger = logging.getLogger('uvicorn.access')
    _logger.setLevel(logging.WARNING)
    _logger.propagate = True 
    remove_all_handlers(_logger)


@contextmanager
def threaded_web_server(addr=None, join_timeout=None):

    addr = addr or WEB_API_ADDR
    host, port = split_addr(addr)
    server = uvicorn.Server(
        config=uvicorn.Config(
            app=app,
            host=host,
            port=port,
            log_level='warning',
            ),
        )
    config_uvicorn_logging()

    logger.info('Starting API web server: http://%s:%s', host, port)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    try:
        yield
    finally:
        logger.debug('Stopping API web server')
        server.should_exit = True
        thread.join(join_timeout)
        logger.debug('API web server thread joined')
