"""
Engine tests with real worker processes, driven by a file-backed camera on
a private block of ports.
"""

import json
import os
import shutil
import threading
import time

import pytest

from pydantic import ValidationError

from eyetek import engine as engine_module
from eyetek.addresses import get_event_sink_addr, get_port
from eyetek.assets import get_base_model_path
from eyetek.common import ZmqManager, get_now_ms
from eyetek.config import PipelineConfig
from eyetek.engine import EngineBusy, EngineError
from eyetek.event_proxy import (
    ENGINE_EVENT,
    send_event,
    subscribe_events,
    unpack_event_message,
)
from eyetek.events import bus_to_event
from eyetek.gestures import Gesture, GestureState
from eyetek.messages import DiscreteGesture, EngineEvent, RawGesture
from eyetek.pipeline import PipelineError
from eyetek.settings import ProfileNotFound


def wait_for(predicate, timeout=60, interval=0.1):
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            raise TimeoutError("Condition not met")
        time.sleep(interval)


def subscribe_engine_events(zmq_mgr):
    """
    The engine's events from the bus, once the subscription is known to
    work: ZMQ drops what's published before it reaches the publisher (its
    "slow joiner"), so a probe goes through the bus until it comes back,
    rather than a sleep that a slow runner can outlast. Read with
    engine_events(), which leaves out the probes still to arrive.
    """
    socket = subscribe_events(zmq_mgr, filters=[ENGINE_EVENT])
    sink = zmq_mgr.connect("PUB", get_event_sink_addr())
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        send_event(sink, EngineEvent(dict(type="probe")))
        if socket.poll(100) and any(
            e["type"] == "probe" for e in engine_events(zmq_mgr, socket)
        ):
            return socket
    raise TimeoutError("The bus passes nothing on")


def engine_events(zmq_mgr, socket):
    events = [bus_to_event(*parts) for parts in zmq_mgr.recv_all(socket)]
    return [e for e in events if e]


def state(engine):
    return engine.status().pipeline.state


def test_idle_status(make_engine, video_camera):
    engine = make_engine([video_camera])
    status = engine.status()
    assert status.pipeline.state == "stopped"
    assert status.recording is None and status.session is None
    assert status.ports.event_pub == int(os.environ["EYETEK_PORT_BASE"]) + 2


def test_pipeline_runs_and_records(make_engine, video_camera):
    engine = make_engine([video_camera])
    status = engine.apply(PipelineConfig())
    pipeline = status.pipeline
    assert pipeline.state == "starting"
    assert pipeline.tracking_cameras == [video_camera.camera_uid]
    assert pipeline.models == {video_camera.camera_uid: "base"}  # no calib
    wait_for(lambda: state(engine) == "running")

    # Re-applying the same config doesn't restart anything
    started = engine.status().pipeline.started_ms
    engine.apply(PipelineConfig())
    assert engine.status().pipeline.started_ms == started

    info = engine.start_recording(extra=dict(note="test"))
    assert info.kind == "record"
    with pytest.raises(EngineError):
        engine.start_recording()
    wait_for(lambda: engine.status().recording.ready)
    time.sleep(1)
    info = engine.stop_recording()
    assert info.stopped_ms and engine.status().recording is None
    with open(os.path.join(info.path, "record.json")) as f:
        meta = json.load(f)
    assert meta["extra"] == dict(note="test")
    # What's known about the setup: nothing yet
    assert meta["system"] == dict(
        screen=dict(size_mm=None, source=None),
        cameras={video_camera.camera_uid: dict(fov=None, built_in=None)},
    )
    assert [c["camera_uid"] for c in meta["cameras"]] == [
        video_camera.camera_uid
    ]
    assert os.path.isfile(
        os.path.join(
            info.path, "camera_" + video_camera.camera_uid[:6] + ".mp4"
        )
    )

    engine.discard_recording(info)
    assert not os.path.exists(info.path)

    engine.stop_pipeline()
    assert state(engine) == "stopped"


def test_unknown_camera_is_rejected(make_engine, video_camera):
    engine = make_engine([video_camera])
    with pytest.raises(PipelineError):
        engine.apply(PipelineConfig(tracking=dict(cameras=["Nope"])))
    assert state(engine) == "stopped"


def test_failing_camera_is_restarted_then_reported(
    make_engine, video_camera, monkeypatch
):
    monkeypatch.setattr(engine_module, "MAX_RESTARTS", 1)
    broken = video_camera._replace(index=9999, path="", name="Broken")
    engine = make_engine([broken])
    engine.apply(PipelineConfig())
    wait_for(lambda: state(engine) == "error", timeout=90)
    error = engine.status().pipeline.error
    assert "camera Broken" in error
    # A new config clears the error
    engine.stop_pipeline()
    assert engine.status().pipeline.error is None


def test_claims(make_engine, video_camera):
    engine = make_engine([video_camera])
    claim = engine.claim("a calibration")
    assert engine.status().session.owner == "a calibration"
    with pytest.raises(EngineBusy):
        engine.claim("another")
    with pytest.raises(EngineBusy):
        engine.stop_pipeline()
    with pytest.raises(EngineBusy):
        engine.start_recording()
    engine.stop_pipeline(claim=claim)  # the holder may
    engine.release(claim)
    assert engine.status().session is None
    engine.stop_pipeline()  # anyone may again


def test_release_stops_a_pipeline_started_by_the_session(
    make_engine, video_camera
):
    engine = make_engine([video_camera])
    claim = engine.claim("a calibration")
    engine.apply(PipelineConfig(), claim=claim)
    engine.release(claim)
    status = engine.status()
    assert status.pipeline.state == "stopped"
    assert status.pipeline.config is None


def test_release_restores_previous_pipeline(make_engine, video_camera):
    engine = make_engine([video_camera])
    engine.apply(PipelineConfig(tracking=dict(mode="head")))
    claim = engine.claim("a calibration")
    engine.apply(PipelineConfig(tracking=dict(mode="eyes")), claim=claim)
    assert engine.status().pipeline.config.tracking.mode == "eyes"
    engine.release(claim)
    assert engine.status().pipeline.config.tracking.mode == "head"


def test_overrides_last_while_the_pipeline_runs(make_engine, video_camera):
    engine = make_engine([video_camera])
    uid = video_camera.camera_uid
    # A calibration made for another camera: only a pin makes this one use it
    path = os.path.join(
        engine.registry.model_dir("tracking"), "model_1_0100.pt"
    )
    shutil.copyfile(get_base_model_path(), path)
    engine.registry.register("tracking", path, camera_uid="other")
    engine.settings.update(dict(tracking=dict(mode="eyes")))
    saved = engine.settings.get()

    overrides = dict(
        tracking=dict(mode="head", calibrations={uid: "model_1_0100.pt"})
    )
    pipeline = engine.start_pipeline(overrides, "Test app").pipeline
    assert pipeline.config.tracking.mode == "head"
    assert pipeline.models == {uid: "model_1_0100.pt"}
    assert pipeline.overrides == overrides
    assert pipeline.client == "Test app"
    assert engine.settings.get() == saved  # nothing saved

    # Starting again (e.g. after a settings change) keeps them
    engine.settings.update(dict(tracking=dict(smoothing=1.0)))
    pipeline = engine.start_pipeline().pipeline
    assert pipeline.config.tracking.smoothing == 1.0
    assert pipeline.config.tracking.mode == "head"
    assert pipeline.client == "Test app"

    # A session's pipeline runs without them, and they come back after it
    claim = engine.claim("a calibration")
    engine.apply(PipelineConfig(tracking=dict(model="base")), claim=claim)
    assert engine.status().pipeline.overrides is None
    engine.release(claim)
    pipeline = engine.status().pipeline
    assert pipeline.overrides == overrides
    assert pipeline.client == "Test app"
    assert pipeline.models == {uid: "model_1_0100.pt"}

    # None clears them: the saved settings again
    pipeline = engine.start_pipeline(None, None).pipeline
    assert pipeline.overrides is None and pipeline.client is None
    assert pipeline.config.tracking.mode == "eyes"
    assert pipeline.models == {uid: "base"}

    # So do describing a pipeline, and stopping
    engine.start_pipeline(overrides, "Test app")
    pipeline = engine.apply(PipelineConfig()).pipeline
    assert pipeline.overrides is None and pipeline.client is None
    engine.start_pipeline(overrides, "Test app")
    pipeline = engine.stop_pipeline().pipeline
    assert pipeline.overrides is None and pipeline.client is None


def test_invalid_overrides_change_nothing(make_engine, video_camera):
    engine = make_engine([video_camera])
    with pytest.raises(ValidationError):
        engine.start_pipeline(dict(tracking=dict(mode="feet")))
    with pytest.raises(ValidationError):
        engine.start_pipeline(dict(autostart=True))
    pipeline = engine.status().pipeline
    assert pipeline.state == "stopped" and pipeline.overrides is None


def test_profiles_switch_what_runs(make_engine, video_camera):
    engine = make_engine([video_camera])
    engine.settings.update(dict(tracking=dict(mode="eyes")))
    engine.create_profile("Alex")
    status = engine.activate_profile("alex")
    assert (status.profile.id, status.profile.name) == ("alex", "Alex")
    engine.settings.update(dict(tracking=dict(mode="head")))

    # Tracking that runs as the settings describe follows the profile
    pipeline = engine.start_pipeline().pipeline
    assert pipeline.config.tracking.mode == "head"
    status = engine.activate_profile("default")
    assert status.profile.id == "default"
    assert status.pipeline.config.tracking.mode == "eyes"
    assert status.pipeline.state in ("starting", "running")

    # A described pipeline keeps its own options
    engine.apply(PipelineConfig(tracking=dict(mode="head_eyes")))
    pipeline = engine.activate_profile("alex").pipeline
    assert pipeline.config.tracking.mode == "head_eyes"

    # Not during a session
    claim = engine.claim("a calibration")
    with pytest.raises(EngineBusy):
        engine.activate_profile("default")
    with pytest.raises(EngineBusy):
        engine.delete_profile("alex")
    engine.release(claim)

    # Deleting the active profile activates the Default one
    engine.start_pipeline()
    engine.delete_profile("alex")
    status = engine.status()
    assert status.profile.id == "default"
    assert status.pipeline.config.tracking.mode == "eyes"
    with pytest.raises(ProfileNotFound):
        engine.activate_profile("alex")
    engine.stop_pipeline()


def test_profile_switch_reports_what_cant_run(make_engine, video_camera):
    engine = make_engine([video_camera])
    engine.create_profile("Elsewhere")
    engine.activate_profile("elsewhere")
    engine.settings.update(dict(tracking=dict(cameras=["Not connected"])))
    engine.activate_profile("default")
    engine.start_pipeline()
    pipeline = engine.activate_profile("elsewhere").pipeline
    assert pipeline.state == "error"
    assert "Not connected" in pipeline.error


def test_status_events_reach_the_bus(make_engine, video_camera):
    engine = make_engine([video_camera])
    with ZmqManager() as zmq_mgr:
        socket = subscribe_engine_events(zmq_mgr)
        engine.apply(PipelineConfig())
        events = []
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if socket.poll(200):
                events += [
                    e
                    for e in engine_events(zmq_mgr, socket)
                    if e["type"] != "probe"
                ]
                if events and (
                    events[-1]["status"]["pipeline"]["state"] == "running"
                ):
                    break
    assert {e["type"] for e in events} == {"status"}
    states = [e["status"]["pipeline"]["state"] for e in events]
    assert states[0] == "starting" and states[-1] == "running"


def test_settings_events_reach_the_bus(make_engine, video_camera):
    engine = make_engine([video_camera])
    with ZmqManager() as zmq_mgr:
        socket = subscribe_engine_events(zmq_mgr)
        # A change to the settings in use; another profile's own settings
        # changing isn't one, until that profile becomes active
        engine.settings.update(dict(tracking=dict(mode="head")))
        engine.create_profile("Alex")
        engine.settings.update(dict(tracking=dict(mode="eyes")), "alex")
        engine.activate_profile("alex")
        events = []
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and len(events) < 2:
            if socket.poll(200):
                events += [
                    e
                    for e in engine_events(zmq_mgr, socket)
                    if e["type"] == "settings"
                ]
    modes = [e["settings"]["tracking"]["mode"] for e in events]
    assert modes == ["head", "eyes"]
    assert events[-1]["settings"] == engine.settings.get().model_dump(
        mode="json"
    )


def test_stopping_ends_active_gestures(make_engine, video_camera):
    """
    A gesture active when tracking stops ends (INACTIVE), so that apps
    don't keep holding it: the inference worker ends it on its way out.
    """
    engine = make_engine([video_camera])
    engine.apply(PipelineConfig())
    wait_for(lambda: state(engine) == "running")
    received = []

    with ZmqManager() as zmq_mgr:
        bus = subscribe_events(zmq_mgr, raw_gesture=True, gesture=True)
        sink = zmq_mgr.connect("PUB", get_event_sink_addr())

        def receive(timeout_ms):
            if bus.poll(timeout_ms):
                for parts in zmq_mgr.recv_all(bus):
                    received.append(unpack_event_message(*parts))

        def frame(signal):
            # A frame's smile signal, as the camera's gesture model sends it
            msg = RawGesture(
                video_camera.camera_uid,
                get_now_ms(),
                Gesture.SMILE.value,
                signal,
                0.0,
            )
            send_event(sink, msg)
            receive(33)

        def states():
            return [
                GestureState(m.state)
                for m in received
                if isinstance(m, DiscreteGesture)
            ]

        # No smile until the bus passes the frames back to us: then we get
        # all the worker sends (ZMQ's "slow joiner" drops the first)
        deadline = time.monotonic() + 30
        while not received and time.monotonic() < deadline:
            frame(0.0)
        while not states() and time.monotonic() < deadline:
            frame(1.0)
        assert states() == [GestureState.ACTIVE]

        # Tracking stops while the smile goes on (so it's not for want of
        # signals that the gesture ends)
        stopper = threading.Thread(target=engine.stop_pipeline)
        stopper.start()
        while stopper.is_alive():
            frame(1.0)
        while len(states()) < 2 and time.monotonic() < deadline:
            receive(100)
    assert states() == [GestureState.ACTIVE, GestureState.INACTIVE]
    assert state(engine) == "stopped"


def test_public_engine_keeps_the_bus_and_video_on_loopback(
    make_engine, video_camera, monkeypatch
):
    # What the engine's threads bind (the worker processes only connect)
    bound = []
    bind = ZmqManager.bind

    def recording_bind(self, type_, addr, **kwargs):
        bound.append(addr)
        return bind(self, type_, addr, **kwargs)

    monkeypatch.setattr(ZmqManager, "bind", recording_bind)
    engine = make_engine([video_camera], public=True)
    engine.apply(PipelineConfig(broadcast_video=True))
    wait_for(lambda: state(engine) == "running")
    wait_for(lambda: len(bound) >= 4)

    # Only the JSON relay listens beyond this computer
    loopback = [
        f"tcp://127.0.0.1:{get_port(name)}"
        for name in ("event_sink", "event_pub", "video")
    ]
    relay = f"tcp://*:{get_port('public_events')}"
    assert sorted(bound) == sorted([*loopback, relay])


# Stand-ins for the training targets (run in the job's subprocess)


def fake_finetune(progress, recordings, out_dir, dwell_time):
    # A model per camera, each from its own recording, as the real training
    paths = []
    for i, camera_uid in enumerate(recordings):
        progress(i + 1, len(recordings))
        path = os.path.join(out_dir, f"model_{1790000000 + i}_0123.pt")
        open(path, "wb").close()
        paths.append(path)
    return paths


def fake_train_gestures(progress, camera_uid, recordings, gesture_dir,
                        out_dir):  # fmt: skip
    from eyetek.gestures.train import new_camera_model

    path = os.path.join(out_dir, "gestures_test.pt")
    new_camera_model(camera_uid).save(
        path, cam_uid=camera_uid, time_ms=1, recordings=recordings
    )
    return path


def test_finetune_registers_and_activates(
    make_engine, video_camera, monkeypatch, tmp_path
):
    monkeypatch.setattr(engine_module, "finetune_tracking", fake_finetune)
    engine = make_engine([video_camera])
    uid = video_camera.camera_uid
    job = engine.finetune(
        {uid: str(tmp_path / "record_1")}, 2.5, settings=dict(repeat=1)
    )
    job = engine.jobs.wait(job.id, timeout=60)
    assert job.state == "succeeded", job.error
    [result] = job.result["calibrations"]
    assert result["id"] == "model_1790000000_0123.pt"
    assert result["camera_uid"] == uid
    info = engine.registry.get("tracking", result["id"])
    assert info.meta == dict(settings=dict(repeat=1), recording="record_1")
    calibrations = engine.settings.get().tracking.calibrations
    assert calibrations == {uid: result["id"]}
    # The next pipeline uses the new calibration
    status = engine.apply(PipelineConfig())
    assert status.pipeline.models == {uid: result["id"]}

    # Several cameras: a model each, from its own recording, all activated
    recordings = {
        uid: str(tmp_path / "record_2"),
        "other": str(tmp_path / "record_3"),
    }
    job = engine.finetune(recordings, 2.5)
    job = engine.jobs.wait(job.id, timeout=60)
    assert job.state == "succeeded", job.error
    results = job.result["calibrations"]
    assert [r["camera_uid"] for r in results] == [uid, "other"]
    assert [r["meta"]["recording"] for r in results] == [
        "record_2",
        "record_3",
    ]
    assert job.params["camera_uids"] == [uid, "other"]
    calibrations = engine.settings.get().tracking.calibrations
    assert calibrations == {uid: results[0]["id"], "other": results[1]["id"]}


def test_training_can_leave_the_active_model_alone(
    make_engine, video_camera, monkeypatch, tmp_path
):
    monkeypatch.setattr(engine_module, "finetune_tracking", fake_finetune)
    monkeypatch.setattr(engine_module, "train_gestures", fake_train_gestures)
    engine = make_engine([video_camera])
    uid = video_camera.camera_uid
    job = engine.finetune(
        {uid: str(tmp_path / "record_1")}, 2.5, activate=False, label="Desk"
    )
    job = engine.jobs.wait(job.id, timeout=60)
    assert job.state == "succeeded", job.error
    assert job.result["calibrations"][0]["label"] == "Desk"
    job = engine.train_gestures(uid, activate=False, label="Evening")
    job = engine.jobs.wait(job.id, timeout=60)
    assert job.state == "succeeded", job.error
    assert job.result["label"] == "Evening"
    settings = engine.settings.get()
    assert settings.tracking.calibrations == {}
    assert settings.gestures.models == {}


def slow_finetune(progress, recordings, out_dir, dwell_time):
    time.sleep(3)
    return fake_finetune(progress, recordings, out_dir, dwell_time)


def test_training_activates_in_its_own_profile(
    make_engine, video_camera, monkeypatch, tmp_path
):
    monkeypatch.setattr(engine_module, "finetune_tracking", slow_finetune)
    engine = make_engine([video_camera])
    uid = video_camera.camera_uid
    engine.create_profile("Alex")
    engine.activate_profile("alex")
    job = engine.finetune({uid: str(tmp_path / "record_1")}, 2.5)
    assert job.params["profile"] == "alex"
    engine.activate_profile("default")  # while it trains
    job = engine.jobs.wait(job.id, timeout=60)
    assert job.state == "succeeded", job.error
    assert engine.settings.get().tracking.calibrations == {}
    engine.activate_profile("alex")
    assert engine.settings.get().tracking.calibrations == {
        uid: job.result["calibrations"][0]["id"]
    }


def slow_train_gestures(progress, **kwargs):
    time.sleep(30)


def test_one_gesture_training_per_camera(make_engine, video_camera,
                                         monkeypatch):  # fmt: skip
    monkeypatch.setattr(engine_module, "train_gestures", slow_train_gestures)
    engine = make_engine([video_camera])
    uid = video_camera.camera_uid
    job = engine.train_gestures(uid)
    try:
        with pytest.raises(EngineBusy):
            engine.train_gestures(uid)
    finally:
        engine.jobs.cancel(job.id)


def test_gesture_training_registers_and_activates(
    make_engine, video_camera, monkeypatch
):
    monkeypatch.setattr(engine_module, "train_gestures", fake_train_gestures)
    engine = make_engine([video_camera])
    uid = video_camera.camera_uid
    job = engine.train_gestures(uid, recordings={"SMILE": "/r"})
    job = engine.jobs.wait(job.id, timeout=60)
    assert job.state == "succeeded", job.error
    assert job.result["gestures"] == ["SMILE"]
    assert engine.settings.get().gestures.models == {uid: "gestures_test.pt"}
