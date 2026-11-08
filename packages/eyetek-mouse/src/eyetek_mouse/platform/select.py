"""Choosing a pointer backend for this desktop."""

import logging
import sys

from .base import BackendError, wayland_session


logger = logging.getLogger(__name__)


def available_backends():
    """The backends that could work on this platform, likeliest first."""
    if sys.platform == "win32":
        return ["win32"]
    if sys.platform == "darwin":
        return ["macos"]
    if sys.platform.startswith("linux"):
        # Under Wayland, XTest (through XWayland) reaches only X11 programs:
        # it seems to work while most clicks go nowhere, so it's there only
        # when asked for by name
        return ["uinput"] if wayland_session() else ["xtest", "uinput"]
    return []


def default_backend_name():
    names = available_backends()
    return names[0] if names else None


def _class(name):
    if name == "xtest":
        from .xtest import XTestBackend

        return XTestBackend
    if name == "uinput":
        from .uinput import UinputBackend

        return UinputBackend
    if name == "win32":
        from .win32 import WindowsBackend

        return WindowsBackend
    if name == "macos":
        from .macos import MacBackend

        return MacBackend
    if name == "dry-run":
        from .fake import DryRunBackend

        return DryRunBackend
    raise BackendError(f"Unknown backend {name!r}")


def backend_class(name):
    return _class(name)


def create(name="auto", monitors=(), wayland=None):
    """
    A backend by name, or the first that works here ("auto"). Raises
    BackendError, saying why each one tried can't work. `wayland`: whether
    the app's windows are Wayland's (None: from the session), which sets
    uinput's coordinates.
    """
    names = available_backends() if name == "auto" else [name]
    if not names:
        raise BackendError(f"No pointer backend for {sys.platform}")
    errors = []
    for n in names:
        cls = _class(n)
        try:
            if n == "uinput":
                return cls(monitors=monitors, wayland=wayland)
            backend = cls()
        except BackendError as e:
            errors.append(f"{n}: {e}")
            continue
        if n == "xtest" and wayland_session():
            logger.warning(
                "XTest under Wayland moves the pointer only over X11 apps; "
                "the uinput backend reaches every app"
            )
        return backend
    if name == "auto" and names == ["uinput"]:  # Linux, under Wayland
        errors.append(
            "under Wayland only uinput reaches every app "
            "(--backend xtest reaches X11 apps only)"
        )
    raise BackendError("; ".join(errors))
