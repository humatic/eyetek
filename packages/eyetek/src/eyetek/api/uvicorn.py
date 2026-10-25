import logging
import threading
import uvicorn

from contextlib import contextmanager


logger = logging.getLogger(__name__)


def split_addr(addr):
    try:
        host, port = addr.split(":")
        port = int(port)
    except ValueError:
        raise ValueError("Invalid address: %s", repr(addr))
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

    _logger = logging.getLogger("uvicorn")
    _logger.setLevel(logging.WARNING)
    _logger.propagate = True
    remove_all_handlers(_logger)

    _logger = logging.getLogger("uvicorn.access")
    _logger.setLevel(logging.WARNING)
    _logger.propagate = True
    remove_all_handlers(_logger)


@contextmanager
def threaded_web_server(addr, init_state=None, join_timeout=None, app=None):
    """
    Serve an ASGI app (default: the legacy API app) from a background thread
    until the context exits.
    """
    if app is None:
        from .fastapi import app

    # Add extra keys to FastAPI app state
    for k, v in (init_state or {}).items():
        if k in app.state:
            logger.warning("App state already has key: %s", repr(k))
        app.state[k] = v

    host, port = split_addr(addr)
    server = uvicorn.Server(
        config=uvicorn.Config(
            app=app,
            host=host,
            port=port,
            log_level="warning",
            workers=1,
        ),
    )
    config_uvicorn_logging()

    logger.info("Starting API web server: http://%s:%s", host, port)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    try:
        yield
    finally:
        logger.debug("Stopping API web server")
        server.should_exit = True
        thread.join(join_timeout)
        logger.debug("API web server thread joined")
