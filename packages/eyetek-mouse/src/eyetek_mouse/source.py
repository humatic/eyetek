"""
Eyetek's events, received in a thread of their own: the connection is kept
up (and made again after the server restarts), and every event goes into a
queue that the app empties on its clock.

Queue items are (kind, value):

- ("meta", Meta): the server's metadata, on each connection
- ("connected", bool): the event stream came up (its first event arrived),
  or went down
- ("error", str): why the server can't be reached
- ("incompatible", str): the server answers, but in another version of
  the API than this client's (an older or newer Eyetek)
- ("start_failed", str): tracking was off, and the server refused to start
  it (e.g. no camera); the mouse waits for someone to start it
- ("event", event): a status, settings, position, joystick or gesture
  event (eyetek_client's models)
"""

import asyncio
import logging
import os
import queue
import threading

from pydantic import ValidationError

from eyetek_client import AsyncEyetek, Eyetek, EyetekError

from . import __version__


logger = logging.getLogger(__name__)

# The name the status shows for tracking the mouse started
CLIENT_NAME = "Eyetek Mouse"
EVENT_TYPES = ("status", "settings", "position", "joystick", "gesture")
RETRY_S = (0.5, 1, 2, 5)

# Where the client looks for the server, when not told
DEFAULT_URL = "http://127.0.0.1:8080"
URL_ENV_VAR = "EYETEK_URL"
TOKEN_ENV_VAR = "EYETEK_TOKEN"


def address(url=None, token=None):
    """(url, token) of the server, found as eyetek_client finds them."""
    url = (url or os.environ.get(URL_ENV_VAR) or DEFAULT_URL).rstrip("/")
    return url, token or os.environ.get(TOKEN_ENV_VAR)


def incompatible_message(server_version=None):
    """Why a server whose answers don't fit the client's models fails."""
    server = "This Eyetek"
    if server_version:
        server += f" ({server_version})"
    return (
        f"{server} doesn't work with Eyetek Mouse {__version__}: "
        "use the same version of both"
    )


class Source:
    def __init__(self, url=None, token=None, start_tracking=True):
        self.url = url
        self.token = token
        self.queue = queue.Queue()
        self._start_tracking = start_tracking
        self.started_tracking = False  # by us, so we stop it on the way out
        self.server_version = None
        self._loop = None
        self._task = None
        self._stopping = threading.Event()
        self._thread = threading.Thread(
            target=self._run, name="eyetek-events", daemon=True
        )

    def start(self):
        self._thread.start()

    def stop(self, timeout=3):
        self._stopping.set()  # in case its loop isn't running yet
        loop, task = self._loop, self._task
        if loop is not None and task is not None:
            try:
                loop.call_soon_threadsafe(task.cancel)
            except RuntimeError:
                pass  # stopped already: its loop is closed
        if self._thread.ident is not None:  # started
            self._thread.join(timeout)

    def stop_tracking_if_started(self):
        """Stop tracking if the mouse started it and it still runs it."""
        if not self.started_tracking:
            return
        try:
            with Eyetek(self.url, self.token, timeout=5) as client:
                if client.pipeline().client == CLIENT_NAME:
                    client.stop()
        except (EyetekError, ValidationError) as e:
            logger.warning("Couldn't stop tracking: %s", e)

    def _post(self, kind, value=None):
        self.queue.put((kind, value))

    def _run(self):
        if self._stopping.is_set():
            return
        self._loop = asyncio.new_event_loop()
        try:
            self._task = self._loop.create_task(self._serve())
            if self._stopping.is_set():  # stopped while starting
                self._task.cancel()
            self._loop.run_until_complete(self._task)
        except asyncio.CancelledError:
            pass
        finally:
            self._loop.close()

    async def _serve(self):
        attempt = 0
        while True:
            try:
                async with AsyncEyetek(self.url, self.token) as client:
                    await self._connected(client)
                    up = False
                    seen = set()
                    async for event in client.events(EVENT_TYPES):
                        if not up:
                            # The stream is up: it answered
                            up = True
                            self._post("connected", True)
                        seen.add(getattr(event, "type", None))
                        if {"status", "settings"} <= seen:
                            # Both of the server's first events parsed: a
                            # server whose events don't keeps backing off
                            attempt = 0
                        self._post("event", event)
            except asyncio.CancelledError:
                raise
            except ValidationError:
                # Its responses or events don't fit this client's models
                logger.debug("Not this client's API", exc_info=True)
                self._post(
                    "incompatible", incompatible_message(self.server_version)
                )
            except Exception as e:  # unreachable, refused, a bad event...
                self._post("error", str(e) or type(e).__name__)
            self._post("connected", False)
            await asyncio.sleep(RETRY_S[min(attempt, len(RETRY_S) - 1)])
            attempt += 1

    async def _connected(self, client):
        self.server_version = None
        self.server_version = (await client.info()).version
        self._post("meta", await client.meta())
        if self._start_tracking and not self.started_tracking:
            state = (await client.pipeline()).state
            if state == "stopped":
                try:
                    await client.start(client=CLIENT_NAME)
                except EyetekError as e:
                    if e.status_code is None:
                        raise  # unreachable after all
                    # Refused (no camera, a calibration running...): the
                    # events still come, and tell when tracking starts
                    logger.warning("Can't start tracking: %s", e)
                    self._post("start_failed", str(e) or type(e).__name__)
                else:
                    self.started_tracking = True
                    logger.info("Started tracking")
