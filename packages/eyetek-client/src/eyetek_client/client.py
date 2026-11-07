"""The synchronous client."""

import json
import time

import httpx

from websockets.exceptions import ConnectionClosed
from websockets.sync.client import connect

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


class Eyetek:
    """
    Client for an Eyetek server.

    `url` defaults to $EYETEK_URL, else http://127.0.0.1:8080; `token` (for
    servers started with --public or --token) to $EYETEK_TOKEN. Use as a
    context manager, or call close() when done.
    """

    def __init__(self, url=None, token=None, timeout=30):
        self._conn = Connection.create(url, token)
        self._http = httpx.Client(
            base_url=self._conn.url + API_PREFIX,
            headers=self._conn.headers,
            timeout=timeout,
        )

    @property
    def url(self):
        return self._conn.url

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def close(self):
        self._http.close()

    def _send(self, request):
        try:
            response = self._http.request(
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

    def health(self):
        return self._send(Requests.health())

    def info(self):
        """Versions, platform and model device."""
        return self._send(Requests.info())

    def status(self):
        return self._send(Requests.status())

    def meta(self):
        """Gestures, tracking modes and dwell presets."""
        return self._send(Requests.meta())

    def cameras(self):
        return self._send(Requests.cameras())

    def is_running(self):
        """Whether a server answers at the URL."""
        try:
            self.health()
        except EyetekError:
            return False
        return True

    # --- Pipeline -----------------------------------------------------------

    def pipeline(self):
        return self._send(Requests.pipeline())

    def apply(self, config=None):
        """
        Run the pipeline described by `config` (a PipelineConfig or dict),
        restarting it only if something changed.
        """
        return self._send(Requests.apply(config))

    def start(self, overrides=UNSET, client=UNSET):
        """
        Run the pipeline described by the server's settings, with
        `overrides` (a partial settings dict) for this run only. `client`
        names who is starting it, for the status. Either one left out keeps
        the running pipeline's; None clears it.
        """
        return self._send(Requests.start(overrides, client))

    def stop(self):
        return self._send(Requests.stop())

    def wait_until_running(self, timeout=60, interval=0.25):
        """Wait for the pipeline to deliver frames; raises on error."""
        deadline = time.monotonic() + timeout
        while True:
            pipeline = self.pipeline()
            if pipeline.state == "running":
                return pipeline
            if pipeline.state in ("error", "stopped"):
                raise EyetekError(
                    pipeline.error or f"The pipeline is {pipeline.state}"
                )
            if time.monotonic() > deadline:
                raise EyetekError("Timed out waiting for the pipeline")
            time.sleep(interval)

    # --- Recording ----------------------------------------------------------

    def recording(self):
        return self._send(Requests.recording())

    def start_recording(self, kind="record", extra=None, plugins=None):
        return self._send(Requests.start_recording(kind, extra, plugins))

    def stop_recording(self):
        return self._send(Requests.stop_recording())

    # --- Models -------------------------------------------------------------

    def models(self, kind, camera_uid=None):
        """Tracking calibrations ("tracking") or gesture models."""
        return self._send(Requests.models(kind, camera_uid))

    def model(self, kind, model_id):
        return self._send(Requests.model(kind, model_id))

    def active_model(self, kind, camera_uid, profile_id=None):
        """
        The model a camera uses, with the active profile's settings (or
        `profile_id`'s).
        """
        return self._send(Requests.active_model(kind, camera_uid, profile_id))

    def label_model(self, kind, model_id, label):
        return self._send(Requests.label_model(kind, model_id, label))

    def delete_model(self, kind, model_id):
        return self._send(Requests.delete_model(kind, model_id))

    # --- Gestures -----------------------------------------------------------

    def camera_gestures(self, camera_uid, profile_id=None):
        """
        A camera's gesture model (the active profile's, or `profile_id`'s),
        and the recordings training uses.
        """
        return self._send(Requests.camera_gestures(camera_uid, profile_id))

    def train_gestures(self, camera_uid, activate=True, label=None):
        """Retrain a camera's gesture model on its newest recordings."""
        return self._send(Requests.train_gestures(camera_uid, activate, label))

    # --- Jobs ---------------------------------------------------------------

    def jobs(self):
        return self._send(Requests.jobs())

    def job(self, job_id):
        return self._send(Requests.job(job_id))

    def cancel_job(self, job_id):
        return self._send(Requests.cancel_job(job_id))

    # --- Settings -----------------------------------------------------------

    def settings(self):
        return self._send(Requests.settings())

    def update_settings(self, patch):
        """
        Merge a partial settings dict (None removes a model id entry).
        Tracking, gesture and mouse settings go to the active profile.
        """
        return self._send(Requests.update_settings(patch))

    # --- Profiles -----------------------------------------------------------

    def profiles(self):
        """Every profile, the Default one first."""
        return self._send(Requests.profiles())

    def create_profile(self, name, profile_id=None, copy_from=None):
        """
        Add a profile, starting with the settings of `copy_from` (default:
        the Default profile). Its id comes from its name unless given.
        """
        return self._send(Requests.create_profile(name, profile_id, copy_from))

    def rename_profile(self, profile_id, name):
        return self._send(Requests.rename_profile(profile_id, name))

    def delete_profile(self, profile_id):
        return self._send(Requests.delete_profile(profile_id))

    def profile_settings(self, profile_id):
        """A profile's settings, whether or not it's active."""
        return self._send(Requests.profile_settings(profile_id))

    def update_profile_settings(self, profile_id, patch):
        """Merge a partial settings dict into a profile's settings."""
        return self._send(Requests.update_profile_settings(profile_id, patch))

    def activate_profile(self, profile_id):
        """Use a profile's settings from now on."""
        return self._send(Requests.activate_profile(profile_id))

    # --- Streams ------------------------------------------------------------

    def events(self, types=DEFAULT_EVENT_TYPES):
        """
        Iterate over events (PositionEvent, GestureEvent, StatusEvent, ...)
        until the server closes the stream or the loop breaks. `types` are
        event type names; the current status comes first if "status" is
        among them.
        """
        url = self._conn.ws_url("/events", types=",".join(types))
        try:
            with connect(url, additional_headers=self._conn.headers) as ws:
                for message in ws:
                    yield parse_event(json.loads(message))
        except ConnectionClosed:
            return
        except OSError as e:
            raise EyetekError(f"Can't reach Eyetek at {self.url}: {e}")

    def ingest(self):
        """A connection for sending targets and stream samples."""
        url = self._conn.ws_url("/ingest")
        return Ingest(connect(url, additional_headers=self._conn.headers))


class Ingest:
    """Sends data to the server; use as a context manager."""

    def __init__(self, ws):
        self._ws = ws.__enter__()  # websockets expects context management

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def close(self):
        self._ws.__exit__(None, None, None)

    def send_target(self, origin, coord, vel=(0, 0), timestamp=None):
        """An on-screen target in pixels (`origin`: the drawing area's
        offset on screen). Timestamps are in ms (default: on receipt)."""
        self._ws.send(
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

    def send_stream(self, name, values, timestamp=None):
        """A sample of an external data stream, recorded with the camera
        data as stream_<name>.npz."""
        self._ws.send(
            json.dumps(
                ingest_message(
                    "stream",
                    name=name,
                    values=list(values),
                    timestamp=timestamp,
                )
            )
        )
