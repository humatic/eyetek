"""
Source against a fake client: who starts and stops tracking, and how it
connects again. The queue is waited on with timeouts, never slept on.
"""

import asyncio
import queue

from types import SimpleNamespace

import pytest

from eyetek_client import BadRequest, EyetekError, models

from eyetek_mouse import source as source_module
from eyetek_mouse.source import CLIENT_NAME, Source, address


class Server:
    """What the fake clients see and do."""

    def __init__(self, state="stopped", client=None):
        self.pipeline = SimpleNamespace(state=state, client=client)
        self.starts = []
        self.stops = 0
        self.connections = 0
        self.refuse_connections = 0  # the first this many fail
        self.start_error = None
        self.events = ["an event"]
        self.stream_error = None  # raised by events(), instead of them


class FakeAsyncEyetek:
    server = None

    def __init__(self, url=None, token=None, timeout=30):
        pass

    async def __aenter__(self):
        server = self.server
        server.connections += 1
        if server.connections <= server.refuse_connections:
            raise ConnectionError("refused")
        return self

    async def __aexit__(self, *args):
        pass

    async def info(self):
        return SimpleNamespace(version="0.10.0")

    async def meta(self):
        return "meta"

    async def pipeline(self):
        return self.server.pipeline

    async def start(self, client=None):
        if self.server.start_error:
            raise self.server.start_error
        self.server.starts.append(client)
        self.server.pipeline.state = "running"
        self.server.pipeline.client = client

    async def events(self, types):
        if self.server.stream_error:
            raise self.server.stream_error()
        for event in self.server.events:
            if isinstance(event, Exception):
                raise event
            yield event
        await asyncio.Event().wait()  # then nothing more, until stopped


class FakeEyetek:
    server = None

    def __init__(self, url=None, token=None, timeout=30):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def pipeline(self):
        return self.server.pipeline

    def stop(self):
        self.server.stops += 1


class Delays(tuple):
    """RETRY_S, noting which delay each retry waited."""

    def __new__(cls, values):
        delays = super().__new__(cls, values)
        delays.taken = []
        return delays

    def __getitem__(self, index):
        self.taken.append(index)
        return super().__getitem__(index)


@pytest.fixture
def server(monkeypatch):
    server = Server()
    monkeypatch.setattr(FakeAsyncEyetek, "server", server)
    monkeypatch.setattr(FakeEyetek, "server", server)
    monkeypatch.setattr(source_module, "AsyncEyetek", FakeAsyncEyetek)
    monkeypatch.setattr(source_module, "Eyetek", FakeEyetek)
    # Short, but not zero: a failing test mustn't spin flat out while
    # pytest reports it
    monkeypatch.setattr(source_module, "RETRY_S", Delays((0.005,) * 4))
    return server


@pytest.fixture
def running():
    """Runs a Source; stops it after the test."""
    sources = []

    def run(**kwargs):
        s = Source(**kwargs)
        sources.append(s)
        s.start()
        return s

    yield run
    for s in sources:
        s.stop()


def take(q, count, timeout=30):
    """The next `count` items of the queue."""
    items = []
    for _ in range(count):
        try:
            items.append(q.get(timeout=timeout))
        except queue.Empty:
            pytest.fail(f"Only {items} came")
    return items


def take_until(q, kind, timeout=30):
    """The items up to the first of `kind` (included)."""
    items = []
    while not items or items[-1][0] != kind:
        items += take(q, 1, timeout)
    return items


def test_it_starts_tracking_when_stopped(server, running):
    s = running()
    items = take(s.queue, 3)
    assert items == [
        ("meta", "meta"),
        ("connected", True),
        ("event", "an event"),
    ]
    assert server.starts == [CLIENT_NAME]
    assert s.started_tracking
    s.stop()
    s.stop_tracking_if_started()
    assert server.stops == 1


def test_it_leaves_running_tracking_alone(server, running):
    server.pipeline.state = "running"
    server.pipeline.client = "Someone else"
    s = running()
    take(s.queue, 3)
    assert server.starts == []
    assert not s.started_tracking
    s.stop()
    s.stop_tracking_if_started()
    assert server.stops == 0


def test_it_doesnt_start_tracking_if_told_not_to(server, running):
    s = running(start_tracking=False)
    take(s.queue, 3)
    assert server.starts == [] and not s.started_tracking


def test_it_stops_only_the_tracking_it_still_runs(server):
    s = Source()
    s.stop_tracking_if_started()  # didn't start it
    assert server.stops == 0
    s.started_tracking = True
    server.pipeline.client = "Someone else"  # who restarted it since
    s.stop_tracking_if_started()
    assert server.stops == 0
    server.pipeline.client = CLIENT_NAME
    s.stop_tracking_if_started()
    assert server.stops == 1


def test_it_connects_again(server, running):
    server.refuse_connections = 1
    s = running()
    items = take(s.queue, 5)
    assert items == [
        ("error", "refused"),
        ("connected", False),
        ("meta", "meta"),
        ("connected", True),
        ("event", "an event"),
    ]


def test_a_refused_start_still_gets_the_events(server, running):
    server.start_error = BadRequest("No camera connected", 400)
    s = running()
    items = take(s.queue, 4)
    assert items == [
        ("meta", "meta"),
        ("start_failed", "No camera connected"),
        ("connected", True),
        ("event", "an event"),
    ]
    assert not s.started_tracking


def test_an_unreachable_start_connects_again(server, running):
    server.start_error = EyetekError("Can't reach Eyetek")  # no status
    s = running()
    items = take_until(s.queue, "connected")
    assert items[-2:] == [
        ("error", "Can't reach Eyetek"),
        ("connected", False),
    ]


def test_a_failing_stream_backs_off(server, running):
    # The server answers, but its event stream fails at once: the stream
    # never counts as up, so each retry waits longer
    server.stream_error = lambda: EyetekError("Unknown event types")
    s = running()
    items = []
    while len(source_module.RETRY_S.taken) < 4:
        items += take(s.queue, 1)
    assert ("connected", True) not in items
    taken = list(source_module.RETRY_S.taken[:4])  # a snapshot: it grows
    assert taken == [0, 1, 2, 3]


def invalid_event():
    """The error a client gets for an event it can't parse."""
    try:
        models.GestureEvent.model_validate({"type": "gesture"})
    except Exception as e:
        return e


def test_a_stream_whose_later_events_fail_backs_off(server, running):
    # Its status parses, its settings don't: still backing off
    server.events = [SimpleNamespace(type="status"), invalid_event()]
    s = running()
    while len(source_module.RETRY_S.taken) < 4:
        take(s.queue, 1)
    taken = list(source_module.RETRY_S.taken[:4])  # a snapshot: it grows
    assert taken == [0, 1, 2, 3]


def test_a_stream_that_was_up_retries_at_once(server, running):
    # Both first events parsed: it worked, so a later drop retries quickly
    server.events = [
        SimpleNamespace(type="status"),
        SimpleNamespace(type="settings"),
        ConnectionError("dropped"),
    ]
    s = running()
    while len(source_module.RETRY_S.taken) < 3:
        take(s.queue, 1)
    taken = list(source_module.RETRY_S.taken[:3])  # a snapshot: it grows
    assert taken == [0, 0, 0]


def test_stopping_before_it_runs(server):
    s = Source()
    s.stop()
    s.start()
    s._thread.join(5)
    assert not s._thread.is_alive() and server.connections == 0


def test_another_version_of_eyetek_is_incompatible(server, running):
    def invalid():
        try:
            models.GestureEvent.model_validate({"type": "gesture"})
        except Exception as e:
            return e

    server.stream_error = invalid
    s = running()
    items = take_until(s.queue, "incompatible")
    assert "doesn't work with Eyetek Mouse" in items[-1][1]
    assert "0.10.0" in items[-1][1]  # the server's version


def test_address(monkeypatch):
    monkeypatch.delenv("EYETEK_URL", raising=False)
    monkeypatch.delenv("EYETEK_TOKEN", raising=False)
    assert address() == ("http://127.0.0.1:8080", None)
    monkeypatch.setenv("EYETEK_URL", "http://host:9000/")
    monkeypatch.setenv("EYETEK_TOKEN", "t")
    assert address() == ("http://host:9000", "t")
    assert address("http://other", "u") == ("http://other", "u")
