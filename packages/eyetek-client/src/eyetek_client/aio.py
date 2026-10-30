"""The asyncio client: the same API as Eyetek, with coroutines."""

import asyncio
import json
import time

import httpx

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

from ._base import (
    DEFAULT_EVENT_TYPES,
    API_PREFIX,
    Connection,
    EyetekError,
    Requests,
    UNSET,
    error_for,
    ingest_message,
    parse_event,
)


class AsyncEyetek:
    """
    Asyncio client for an Eyetek server; see Eyetek for the arguments.
    Use as an async context manager, or await aclose() when done.
    """

    def __init__(self, url=None, token=None, timeout=30):
        self._conn = Connection.create(url, token)
        self._http = httpx.AsyncClient(
            base_url=self._conn.url + API_PREFIX,
            headers=self._conn.headers,
            timeout=timeout,
        )

    @property
    def url(self):
        return self._conn.url

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        await self.aclose()

    async def aclose(self):
        await self._http.aclose()

    async def _send(self, request):
        try:
            response = await self._http.request(
                request.method,
                request.path,
                params=request.params or None,
                json=request.json(),
            )
        except httpx.HTTPError as e:
            raise EyetekError(f"Can't reach Eyetek at {self.url}: {e}")
        if response.is_error:
            try:
                detail = response.json().get("detail")
            except ValueError:
                detail = response.text
            raise error_for(response.status_code, detail)
        data = response.json() if response.content else None
        return request.parse(response.status_code, data)

    # --- Server -------------------------------------------------------------

    async def health(self):
        return await self._send(Requests.health())

    async def info(self):
        return await self._send(Requests.info())

    async def status(self):
        return await self._send(Requests.status())

    async def meta(self):
        return await self._send(Requests.meta())

    async def cameras(self):
        return await self._send(Requests.cameras())

    async def is_running(self):
        try:
            await self.health()
        except EyetekError:
            return False
        return True

    # --- Pipeline -----------------------------------------------------------

    async def pipeline(self):
        return await self._send(Requests.pipeline())

    async def apply(self, config=None):
        return await self._send(Requests.apply(config))

    async def start(self, overrides=UNSET, client=UNSET):
        return await self._send(Requests.start(overrides, client))

    async def stop(self):
        return await self._send(Requests.stop())

    async def wait_until_running(self, timeout=60, interval=0.25):
        deadline = time.monotonic() + timeout
        while True:
            pipeline = await self.pipeline()
            if pipeline.state == "running":
                return pipeline
            if pipeline.state in ("error", "stopped"):
                raise EyetekError(
                    pipeline.error or f"The pipeline is {pipeline.state}"
                )
            if time.monotonic() > deadline:
                raise EyetekError("Timed out waiting for the pipeline")
            await asyncio.sleep(interval)

    # --- Recording ----------------------------------------------------------

    async def recording(self):
        return await self._send(Requests.recording())

    async def start_recording(self, kind="record", extra=None, plugins=None):
        return await self._send(Requests.start_recording(kind, extra, plugins))

    async def stop_recording(self):
        return await self._send(Requests.stop_recording())

    # --- Models -------------------------------------------------------------

    async def models(self, kind, camera_uid=None):
        return await self._send(Requests.models(kind, camera_uid))

    async def model(self, kind, model_id):
        return await self._send(Requests.model(kind, model_id))

    async def active_model(self, kind, camera_uid, profile_id=None):
        return await self._send(
            Requests.active_model(kind, camera_uid, profile_id)
        )

    async def label_model(self, kind, model_id, label):
        return await self._send(Requests.label_model(kind, model_id, label))

    async def delete_model(self, kind, model_id):
        return await self._send(Requests.delete_model(kind, model_id))

    # --- Gestures -----------------------------------------------------------

    async def camera_gestures(self, camera_uid, profile_id=None):
        """A camera's gesture model, and the recordings training uses."""
        return await self._send(
            Requests.camera_gestures(camera_uid, profile_id)
        )

    async def train_gestures(self, camera_uid, activate=True, label=None):
        """Retrain a camera's gesture model on its newest recordings."""
        return await self._send(
            Requests.train_gestures(camera_uid, activate, label)
        )

    # --- Jobs ---------------------------------------------------------------

    async def jobs(self):
        return await self._send(Requests.jobs())

    async def job(self, job_id):
        return await self._send(Requests.job(job_id))

    async def cancel_job(self, job_id):
        return await self._send(Requests.cancel_job(job_id))

    # --- Settings -----------------------------------------------------------

    async def settings(self):
        return await self._send(Requests.settings())

    async def update_settings(self, patch):
        return await self._send(Requests.update_settings(patch))

    # --- Profiles -----------------------------------------------------------

    async def profiles(self):
        return await self._send(Requests.profiles())

    async def create_profile(self, name, profile_id=None, copy_from=None):
        return await self._send(
            Requests.create_profile(name, profile_id, copy_from)
        )

    async def rename_profile(self, profile_id, name):
        return await self._send(Requests.rename_profile(profile_id, name))

    async def delete_profile(self, profile_id):
        return await self._send(Requests.delete_profile(profile_id))

    async def profile_settings(self, profile_id):
        return await self._send(Requests.profile_settings(profile_id))

    async def update_profile_settings(self, profile_id, patch):
        return await self._send(
            Requests.update_profile_settings(profile_id, patch)
        )

    async def activate_profile(self, profile_id):
        return await self._send(Requests.activate_profile(profile_id))

    # --- Streams ------------------------------------------------------------

    async def events(self, types=DEFAULT_EVENT_TYPES):
        """Async-iterate over events; see Eyetek.events."""
        url = self._conn.ws_url("/events", types=",".join(types))
        try:
            async with connect(
                url, additional_headers=self._conn.headers
            ) as ws:
                async for message in ws:
                    yield parse_event(json.loads(message))
        except ConnectionClosed:
            return
        except OSError as e:
            raise EyetekError(f"Can't reach Eyetek at {self.url}: {e}")

    def ingest(self):
        """
        A connection for sending targets and stream samples:
        `async with client.ingest() as ingest: await ingest.send_target(...)`
        """
        url = self._conn.ws_url("/ingest")
        return AsyncIngest(connect(url, additional_headers=self._conn.headers))


class AsyncIngest:
    def __init__(self, connecting):
        self._connecting = connecting
        self._ws = None

    async def __aenter__(self):
        self._ws = await self._connecting
        return self

    async def __aexit__(self, *args):
        await self._ws.close()

    async def send_target(self, origin, coord, vel=(0, 0), timestamp=None):
        await self._ws.send(
            json.dumps(
                ingest_message(
                    "target",
                    origin=list(origin),
                    coord=list(coord),
                    vel=list(vel),
                    timestamp=timestamp,
                )
            )
        )

    async def send_stream(self, name, values, timestamp=None):
        await self._ws.send(
            json.dumps(
                ingest_message(
                    "stream",
                    name=name,
                    values=list(values),
                    timestamp=timestamp,
                )
            )
        )
