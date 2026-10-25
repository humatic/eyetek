import os
import time

import pytest

from eyetek.jobs import JobManager


# Job targets must be importable by the job's subprocess


def quick(progress, n):
    for i in range(n):
        progress(i + 1, n)
    return {"n": n}


def slow(progress):
    for i in range(1000):
        time.sleep(0.02)
        progress(i + 1, 1000)


def stubborn(progress):
    time.sleep(60)  # never reports progress, so can't stop cooperatively


def boom(progress):
    raise RuntimeError("boom")


def crash(progress):
    os._exit(3)


@pytest.fixture
def manager(collect_semaphores):
    updates = []
    manager = JobManager(on_update=updates.append)
    manager.updates = updates
    yield manager
    manager.shutdown()


def test_job_succeeds_with_progress(manager):
    info = manager.submit("test", quick, dict(n=3), params=dict(n=3))
    assert info.state == "running"
    info = manager.wait(info.id, timeout=30)
    assert info.state == "succeeded"
    assert info.result == {"n": 3}
    assert (info.step, info.total) == (3, 3)
    assert info.params == {"n": 3}
    assert info.finished_ms >= info.created_ms
    states = [u.state for u in manager.updates]
    assert states[0] == "running" and states[-1] == "succeeded"


def test_on_done_transforms_result(manager):
    info = manager.submit(
        "test", quick, dict(n=1), on_done=lambda r: {"doubled": 2 * r["n"]}
    )
    assert manager.wait(info.id, timeout=30).result == {"doubled": 2}


def test_on_done_failure_fails_the_job(manager):
    def fail(result):
        raise ValueError("bad result")

    info = manager.submit("test", quick, dict(n=1), on_done=fail)
    info = manager.wait(info.id, timeout=30)
    assert info.state == "failed" and info.error == "bad result"


def test_job_error(manager):
    info = manager.wait(manager.submit("test", boom).id, timeout=30)
    assert info.state == "failed" and info.error == "boom"


def test_job_crash(manager):
    info = manager.wait(manager.submit("test", crash).id, timeout=30)
    assert info.state == "failed" and "3" in info.error


def test_cancel_cooperatively(manager):
    info = manager.submit("test", slow)
    while manager.get(info.id).step is None:
        time.sleep(0.05)
    info = manager.cancel(info.id)
    assert info.state == "cancelled"
    assert manager.running() == []


def test_cancel_terminates_unresponsive_job(manager):
    info = manager.submit("test", stubborn)
    started = time.monotonic()
    info = manager.cancel(info.id, timeout=1)
    assert info.state == "cancelled"
    assert time.monotonic() - started < 10


def test_list(manager):
    a = manager.submit("a", quick, dict(n=1))
    b = manager.submit("b", quick, dict(n=1))
    manager.wait(a.id, timeout=30)
    manager.wait(b.id, timeout=30)
    assert {j.kind for j in manager.list()} == {"a", "b"}
    with pytest.raises(KeyError):
        manager.get("nope")
