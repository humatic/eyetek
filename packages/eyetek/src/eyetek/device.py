import logging
import os
import torch


logger = logging.getLogger(__name__)


# Environment variable that forces a torch device: "auto" (default), "cpu",
# "cuda", or "mps"
DEVICE_ENV_VAR = "EYETEK_DEVICE"

DEVICE_TYPES = ("cpu", "cuda", "mps")


def _mps_available():
    mps = getattr(torch.backends, "mps", None)
    return bool(mps and mps.is_available())


def get_device(device=None):
    """
    Return the torch device for models: the given device (a torch.device or
    one of DEVICE_TYPES), else the one named by EYETEK_DEVICE, else CUDA when
    available, else the CPU.

    Apple's MPS backend is used only when requested explicitly; it hasn't
    been validated with Eyetek's models yet.
    """
    if isinstance(device, torch.device):
        return device
    device = device or os.getenv(DEVICE_ENV_VAR) or "auto"
    if device == "auto":
        device = "cuda" if torch.cuda.is_available() else "cpu"
    if device not in DEVICE_TYPES:
        raise ValueError(f"Unknown device: {device!r}")
    if device == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("CUDA requested but not available")
    if device == "mps" and not _mps_available():
        raise RuntimeError("MPS requested but not available")
    return torch.device(device)
