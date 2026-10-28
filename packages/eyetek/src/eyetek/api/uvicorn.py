import logging
import threading
import time
import uvicorn

from contextlib import contextmanager

from ..common import BadInput


logger = logging.getLogger(__name__)


# Seconds the web server gets to start listening
STARTUP_TIMEOUT = 30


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

    def run():
        try:
            server.run()
        except SystemExit:
            pass  # uvicorn exits when it can't start (reported below)

    logger.info("Starting API web server: http://%s:%s", host, port)
    thread = threading.Thread(target=run, daemon=True)
    thread.start()

    # Wait until it listens, so that a failure to (e.g. the port is taken)
    # stops the caller instead of leaving it running without a web server
    deadline = time.monotonic() + STARTUP_TIMEOUT
    while not server.started and thread.is_alive():
        if time.monotonic() > deadline:
            break
        time.sleep(0.05)
    if not server.started:
        server.should_exit = True
        raise BadInput(
            f"Can't serve on port {port}: is another program using it?"
        )

    try:
        yield
    finally:
        logger.debug("Stopping API web server")
        server.should_exit = True
        thread.join(join_timeout)
        logger.debug("API web server thread joined")
