"""The Python client (eyetek-client) against a real server and engine."""

import asyncio
import socket
import threading

import pytest

from fastapi import FastAPI

from eyetek.api.app import create_app
from eyetek.api.security import SecurityConfig
from eyetek.api.uvicorn import threaded_web_server
from eyetek.common import BadInput
from eyetek_client import (
    AsyncEyetek,
    BadRequest,
    Eyetek,
    NotFound,
    SettingsEvent,
    StatusEvent,
    Unauthorized,
)


TOKEN = "s3cret"


def test_web_server_reports_a_taken_port():
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        port = taken.getsockname()[1]
        with pytest.raises(BadInput, match=f"port {port}"):
            with threaded_web_server(f"127.0.0.1:{port}", app=FastAPI()):
                pass


@pytest.fixture
def server(make_engine, video_camera, tmp_path, free_port):
    engine = make_engine([video_camera])
    app = create_app(
        engine,
        security=SecurityConfig(token=TOKEN),
        webui_dir=str(tmp_path / "no-ui"),
    )
    port = free_port()
    with threaded_web_server(f"127.0.0.1:{port}", app=app, join_timeout=10):
        url = f"http://127.0.0.1:{port}"
        with Eyetek(url, token=TOKEN) as client:
            for _ in range(100):
                if client.is_running():
                    break
                threading.Event().wait(0.1)
            yield engine, url


def test_sync_client(server, video_camera):
    engine, url = server
    with Eyetek(url, token=TOKEN) as client:
        assert client.info().api_version == "1"
        assert client.status().pipeline.state == "stopped"
        assert [c.camera_uid for c in client.cameras()] == [
            video_camera.camera_uid
        ]
        assert any(g.name == "SMILE" for g in client.meta().gestures)

        status = client.apply(dict(tracking=dict(mode="head")))
        assert status.pipeline.config.tracking.mode == "head"
        pipeline = client.wait_until_running(timeout=60)
        assert list(pipeline.models.values()) == ["base"]

        info = client.start_recording(extra=dict(note="x"))
        assert client.recording().id == info.id
        assert client.stop_recording().stopped_ms

        assert client.models("tracking") == []
        uid = video_camera.camera_uid
        gestures = client.camera_gestures(uid)
        assert gestures.model is None and gestures.recordings == []
        settings = client.update_settings(dict(tracking=dict(mode="eyes")))
        assert settings.tracking.mode == "eyes"
        assert client.jobs() == []

        alex = client.create_profile("Alex", copy_from="default")
        settings = client.update_profile_settings(
            alex.id, dict(tracking=dict(mode="eyes"))
        )
        assert settings.tracking.mode == "eyes"
        assert client.profile_settings(alex.id).tracking.mode == "eyes"
        assert client.camera_gestures(uid, alex.id).model is None
        assert client.active_model("tracking", uid, alex.id) is None
        assert client.rename_profile(alex.id, "Alex B.").name == "Alex B."
        assert client.activate_profile(alex.id).profile.name == "Alex B."
        client.update_settings(dict(tracking=dict(mode="head")))
        assert [p.active for p in client.profiles()] == [False, True]
        client.delete_profile(alex.id)
        assert client.status().profile.id == "default"
        assert client.settings().tracking.mode == "eyes"

        client.stop()
        assert client.pipeline().state == "stopped"


def test_sync_client_errors(server, free_port):
    _, url = server
    with Eyetek(url, token=TOKEN) as client:
        with pytest.raises(BadRequest):
            client.apply(dict(tracking=dict(cameras=["nope"])))
        with pytest.raises(NotFound):
            client.model("tracking", "missing.pt")
        with pytest.raises(BadRequest):
            client.train_gestures("no-recordings")
        with pytest.raises(NotFound):
            client.activate_profile("nobody")
    with Eyetek(url, token="wrong") as client:
        with pytest.raises(Unauthorized):
            client.status()
    assert not Eyetek(f"http://127.0.0.1:{free_port()}").is_running()


def test_events_and_ingest(server):
    _, url = server
    received = []

    def listen():
        with Eyetek(url, token=TOKEN) as client:
            for event in client.events(["status", "settings", "target"]):
                received.append(event)
                if event.type == "target":
                    return

    listener = threading.Thread(target=listen, daemon=True)
    listener.start()
    with Eyetek(url, token=TOKEN) as client, client.ingest() as ingest:
        for _ in range(100):  # until the listener's subscription is live
            ingest.send_target(origin=(0, 0), coord=(5, 6))
            listener.join(0.1)
            if not listener.is_alive():
                break
    assert isinstance(received[0], StatusEvent)
    assert isinstance(received[1], SettingsEvent)  # the current settings
    assert received[1].settings.mouse.bindings.left_click == "PUCKER"
    assert received[-1].coord == (5.0, 6.0)


def test_async_client(server):
    _, url = server

    async def run():
        async with AsyncEyetek(url, token=TOKEN) as client:
            status = await client.status()
            assert status.pipeline.state == "stopped"
            await client.apply(dict(tracking=dict(mode="eyes")))
            await client.wait_until_running(timeout=60)

            async def first_target():
                async for event in client.events(["target"]):
                    return event

            task = asyncio.ensure_future(first_target())
            async with client.ingest() as ingest:
                while not task.done():
                    await ingest.send_target(origin=(0, 0), coord=(1, 2))
                    await asyncio.sleep(0.1)
            assert (await task).coord == (1.0, 2.0)
            await client.stop()

    asyncio.run(asyncio.wait_for(run(), timeout=90))


def test_serve_runs_a_child_server(bus_ports, free_port):
    # bus_ports moves the server's ZMQ ports (inherited by the child), so
    # this doesn't collide with a running Eyetek
    from eyetek_client import serve

    port = free_port()
    with serve(port=port, token=TOKEN, timeout=60) as client:
        assert client.status().pipeline.state == "stopped"
        url = client.url
        assert url == f"http://127.0.0.1:{port}"
    # Stopped on exit
    with Eyetek(url, token=TOKEN) as client:
        assert not client.is_running()


def test_eyetek_status_command(server, capsys):
    from eyetek import cli

    _, url = server
    assert cli.main(["status", "--url", url, "--token", TOKEN]) == 0
    assert "Pipeline: stopped" in capsys.readouterr().out
    assert cli.main(["status", "--url", url, "--token", "x"]) == 1
