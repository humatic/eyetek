"""
Camera UIDs: on Linux they follow the camera's USB port, not its
/dev/videoN number, which follows the order cameras appear in.
"""

import os
import sys

import cv2_enumerate_cameras as cv_enum_cams
import pytest

from cv2.videoio_registry import getBackendName

from eyetek import camera as camera_module
from eyetek.camera import (
    CameraInfo,
    create_camera_uid,
    get_camera_uid,
    legacy_camera_uids,
    linux_port_identity,
)

CONTROLLER = "pci0000:00/0000:00:01.2/0000:02:00.0"
V4L2 = 200  # cv2.CAP_V4L2
INSTANCE = dict(instance_uid="inst1")


@pytest.fixture
def sysfs(tmp_path, monkeypatch):
    """A fake /sys; attach(node, device path under devices/) adds a node."""
    if sys.platform == "win32":
        # Its names hold colons (e.g. 1-7:1.0), which Windows refuses; the
        # code it tests only runs on Linux
        pytest.skip("a fake Linux sysfs can't be made on Windows")
    root = tmp_path / "sys"
    monkeypatch.setattr(camera_module, "SYSFS", str(root))
    # OpenCV only names the V4L2 backend where it's built in (Linux)
    monkeypatch.setattr(
        camera_module,
        "getBackendName",
        lambda code: "V4L2" if code == V4L2 else getBackendName(code),
    )

    def attach(node, device, index=0):
        device_dir = root / "devices" / device
        device_dir.mkdir(parents=True, exist_ok=True)
        node_dir = root / "class" / "video4linux" / node
        node_dir.mkdir(parents=True)
        os.symlink(device_dir, node_dir / "device")
        (node_dir / "index").write_text(f"{index}\n")

    return attach


def test_port_identity(sysfs):
    sysfs("video2", f"{CONTROLLER}/usb1/1-7/1-7.2/1-7.2:1.0")
    assert linux_port_identity("/dev/video2") == f"usb:{CONTROLLER}:7.2:1.0#0"
    # The same port, found as another node on another bus number
    sysfs("video0", f"{CONTROLLER}/usb3/3-7/3-7.2/3-7.2:1.0")
    assert linux_port_identity("/dev/video0") == f"usb:{CONTROLLER}:7.2:1.0#0"
    # Another port
    sysfs("video4", f"{CONTROLLER}/usb1/1-1/1-1:1.2")
    assert linux_port_identity("/dev/video4") == f"usb:{CONTROLLER}:1:1.2#0"
    # Not USB (e.g. a Raspberry Pi's camera connector)
    sysfs("video6", "platform/soc/fe801000.csi/video4linux", index=1)
    assert (
        linux_port_identity("/dev/video6")
        == "sysfs:platform/soc/fe801000.csi/video4linux#1"
    )
    # Not a video node, or unknown to sysfs
    assert linux_port_identity("/dev/video9") is None
    assert linux_port_identity("/home/me/video.mp4") is None
    assert linux_port_identity(None) is None


def cv_info(path):
    return cv_enum_cams.CameraInfo(0, "Cam", path, 0xC40, 0x591, V4L2)


def test_linux_uids_follow_the_port(sysfs, monkeypatch):
    monkeypatch.setattr(camera_module.sys, "platform", "linux")
    sysfs("video0", f"{CONTROLLER}/usb1/1-7/1-7:1.0")
    sysfs("video2", f"{CONTROLLER}/usb1/1-7/1-7:1.0")  # renumbered
    sysfs("video4", f"{CONTROLLER}/usb1/1-8/1-8:1.0")  # another port
    uid = get_camera_uid(cv_info("/dev/video0"), INSTANCE)
    assert get_camera_uid(cv_info("/dev/video2"), INSTANCE) == uid
    assert get_camera_uid(cv_info("/dev/video4"), INSTANCE) != uid
    # Another installation's UIDs differ
    assert (
        get_camera_uid(cv_info("/dev/video0"), dict(instance_uid="x")) != uid
    )


def test_other_systems_keep_their_uids(monkeypatch):
    monkeypatch.setattr(camera_module.sys, "platform", "win32")
    path = r"\\?\usb#vid_0c40&pid_0591&mi_00#6&2a1b&0&0000#{e5323777}\global"
    info = cv_enum_cams.CameraInfo(0, "Cam", path, 0xC40, 0x591, 1400)
    assert get_camera_uid(info, INSTANCE) == create_camera_uid(
        name="Cam",
        backend_name=getBackendName(1400),
        vid=0xC40,
        pid=0x591,
        path=path,
        instance_uid="inst1",
    )


def test_former_uids(sysfs, monkeypatch):
    monkeypatch.setattr(camera_module.sys, "platform", "linux")
    sysfs("video2", f"{CONTROLLER}/usb1/1-7/1-7:1.0")
    uid = get_camera_uid(cv_info("/dev/video2"), INSTANCE)
    camera = CameraInfo(
        2, "Cam", V4L2, "V4L2", "/dev/video2", 0xC40, 0x591, "test", uid
    )

    def old(path):
        return create_camera_uid(
            name="Cam", backend_name="V4L2", vid=0xC40, pid=0x591,
            path=path, instance_uid="inst1",
        )  # fmt: skip

    former = legacy_camera_uids(camera, "inst1")
    assert list(former)[0] == old("/dev/video2")  # its present number first
    assert former[old("/dev/video0")] == "/dev/video0"
    assert len(former) == camera_module.LEGACY_VIDEO_NODES
    # A UID that didn't change (other systems, unplaced cameras) has none
    assert legacy_camera_uids(camera._replace(camera_uid=old("/dev/video2")),
                              "inst1") == {}  # fmt: skip
    assert legacy_camera_uids(camera._replace(path="/x/video.mp4"), "i") == {}
