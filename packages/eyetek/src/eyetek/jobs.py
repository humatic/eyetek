"""
Background jobs (model training) that run in their own subprocesses.

A job reports progress as it goes and can be cancelled at any time: first
cooperatively (the next progress report raises), then by terminating the
process. Running training out of process also keeps its CPU load away from
the API server and the tracking pipeline.
"""

import logging
import signal
import threading
import time
import uuid

from queue import Empty
from typing import Literal

from pydantic import Field

from .common import get_now_ms, mp_context
from .config import ResponseModel
from .common.logging import config_logging_to_queue


logger = logging.getLogger(__name__)


JobState = Literal["running", "succeeded", "failed", "cancelled"]

# Seconds a cancelled job gets to stop by itself before it is terminated
CANCEL_TIMEOUT = 5


class JobInfo(ResponseModel):
    id: str
    kind: str
    state: JobState = "running"
    step: int | None = Field(default=None, description="Progress so far.")
    total: int | None = Field(default=None, description="Steps in total.")
    result: dict | None = None
    error: str | None = None
    created_ms: int
    finished_ms: int | None = None
    params: dict = Field(default_factory=dict)

    @property
    def done(self):
        return self.state != "running"


class Cancelled(Exception):
    pass


def _job_main(target, kwargs, events, stop_event, log_queue):
    """Entry point of a job's subprocess."""
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # stopped via stop_event
    if log_queue is not None:
        config_logging_to_queue(log_queue)

    def progress(step, total):
        if stop_event.is_set():
            raise Cancelled()
        events.put(("progress", int(step), int(total)))

    try:
        result = target(progress=progress, **kwargs)
    except Cancelled:
        events.put(("cancelled", None))
    except Exception as e:
        logger.exception("Job failed")
        events.put(("error", str(e) or type(e).__name__))
    else:
        events.put(("done", result))


class _Job:
    def __init__(self, info, on_done):
        self.info = info
        self.on_done = on_done
        self.events = mp_context.Queue()
        self.stop_event = mp_context.Event()
        self.proc = None
        self.thread = None
        self.cancel_requested = False


class JobManager:
    """
    Runs jobs and keeps their status. `on_update(info)` is called (from a
    monitor thread) whenever a job's progress or state changes.
    """

    def __init__(self, log_queue=None, on_update=None):
        self._log_queue = log_queue
        self._on_update = on_update
        self._jobs = {}
        self._lock = threading.Lock()

    def submit(self, kind, target, kwargs=None, params=None, on_done=None):
        """
        Start `target(progress=..., **kwargs)` in a subprocess. The target
        must be importable (a module-level function). `on_done(result)` runs
        in this process once the target succeeds; its return value (a dict)
        becomes the job's result.
        """
        info = JobInfo(
            id=uuid.uuid4().hex[:12],
            kind=kind,
            created_ms=get_now_ms(),
            params=dict(params or {}),
        )
        job = _Job(info, on_done)
        job.proc = mp_context.Process(
            target=_job_main,
            args=(target, kwargs or {}, job.events, job.stop_event),
            kwargs=dict(log_queue=self._log_queue),
            name=f"job-{kind}",
            daemon=True,
        )
        with self._lock:
            self._jobs[info.id] = job
        logger.info("Starting %s job %s", kind, info.id)
        job.proc.start()
        job.thread = threading.Thread(
            target=self._monitor, args=(job,), daemon=True
        )
        job.thread.start()
        self._notify(job)
        return info.model_copy()

    def _notify(self, job):
        if self._on_update:
            try:
                self._on_update(job.info.model_copy())
            except Exception:
                logger.exception("Job update callback failed")

    def _finish(self, job, state, result=None, error=None):
        with self._lock:
            job.info.state = state
            job.info.result = result
            job.info.error = error
            job.info.finished_ms = get_now_ms()
        logger.info("%s job %s %s", job.info.kind, job.info.id, state)
        self._notify(job)

    def _monitor(self, job):
        """Follow a job's reports until it ends."""
        while True:
            try:
                kind, *values = job.events.get(timeout=0.2)
            except Empty:
                if job.proc.is_alive():
                    continue
                # Exited without a final report (crashed or terminated)
                if job.cancel_requested:
                    self._finish(job, "cancelled")
                else:
                    code = job.proc.exitcode
                    self._finish(job, "failed", error=f"exited ({code})")
                break

            if kind == "progress":
                with self._lock:
                    job.info.step, job.info.total = values
                self._notify(job)
            elif kind == "cancelled":
                self._finish(job, "cancelled")
                break
            elif kind == "error":
                self._finish(job, "failed", error=values[0])
                break
            elif kind == "done":
                try:
                    result = values[0]
                    if job.on_done:
                        result = job.on_done(result)
                except Exception as e:
                    logger.exception("Finishing job %s failed", job.info.id)
                    self._finish(job, "failed", error=str(e))
                else:
                    if result is not None and not isinstance(result, dict):
                        result = dict(value=result)
                    self._finish(job, "succeeded", result=result)
                break
        job.proc.join(1)

    def get(self, job_id):
        with self._lock:
            return self._jobs[job_id].info.model_copy()

    def list(self):
        with self._lock:
            return [j.info.model_copy() for j in self._jobs.values()]

    def running(self):
        return [j for j in self.list() if not j.done]

    def cancel(self, job_id, timeout=CANCEL_TIMEOUT):
        """Cancel a job and wait (up to `timeout`) for it to stop."""
        with self._lock:
            job = self._jobs[job_id]
        if job.info.done:
            return job.info.model_copy()
        job.cancel_requested = True
        job.stop_event.set()
        job.proc.join(timeout)
        if job.proc.is_alive():
            logger.warning("Terminating job %s", job_id)
            job.proc.terminate()
            job.proc.join()
        job.thread.join(5)
        return self.get(job_id)

    def wait(self, job_id, timeout=None):
        """Wait for a job to end and return its info."""
        with self._lock:
            job = self._jobs[job_id]
        job.thread.join(timeout)
        return self.get(job_id)

    def shutdown(self):
        """Cancel every running job."""
        for info in self.running():
            self.cancel(info.id)


# --- Job targets -----------------------------------------------------------
# These run in the job's subprocess, so they import the heavy modules there.


def finetune_tracking(progress, recordings, out_dir, dwell_time):
    """
    Fine-tune the base gaze model on dwell calibration recordings,
    {camera UID: recording path}, each camera on its own: the models'
    paths, in the recordings' order.
    """
    from .model.finetuner import DwellDataFilter, finetune_model

    paths = []
    for i, (camera_uid, data_path) in enumerate(recordings.items()):

        def callback(result, **kwargs):
            progress(
                i * result.max_epochs + result.epoch + 1,
                len(recordings) * result.max_epochs,
            )

        paths.append(
            finetune_model(
                data_path,
                out_dir,
                data_filter=DwellDataFilter(window_dur=dwell_time),
                camera_uids=[camera_uid],
                callback=callback,
            )
        )
    return paths


def train_gestures(progress, camera_uid, recordings, gesture_dir, out_dir):
    """Retrain a camera's gesture model with new recordings added."""
    from .gestures.train import train_camera_model

    started = time.monotonic()
    path = train_camera_model(
        camera_uid,
        recordings=recordings,
        out_path=out_dir,
        gesture_dir=gesture_dir,
        progress=progress,
        verbose=False,
    )
    logger.info("Gesture training took %0.1fs", time.monotonic() - started)
    return path
