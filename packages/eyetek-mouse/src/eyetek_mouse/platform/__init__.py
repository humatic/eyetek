"""
Moving the system's pointer and pressing its buttons, one backend per kind
of desktop: XTest on X11, /dev/uinput on Linux under Wayland (or X11),
SendInput on Windows, and Quartz events on macOS. `create()` picks one.
"""

from .base import BackendError, PointerBackend
from .select import available_backends, create, default_backend_name

__all__ = [
    "BackendError",
    "PointerBackend",
    "available_backends",
    "create",
    "default_backend_name",
]
