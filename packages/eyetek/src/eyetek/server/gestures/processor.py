"""Model-based gesture inference using the training signal extractors.

Save models with ``model.save(path)`` before constructing a processor::

    processor = GestureProcessor([
        ("SHOULDER_UP_LEFT", "left.pt"),
        ("SHOULDER_UP_RIGHT", "right.pt"),
    ])
    results = processor(pose_landmarks=landmarks, timestamp=timestamp)

The call signature matches the legacy processor, but results are continuous
predictions rather than thresholded Signal events. The legacy processor and
its inference-loop integration remain available until consumers migrate.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import Enum
from os import PathLike
from typing import NamedTuple

import numpy as np
import torch

from eyetek.common import get_now_ms

from .data import BaseExtractInput, ExtractShoulderInput
from .model import MonotonicSensorModel

GestureKey = str | Enum
ModelPath = str | PathLike[str]


class GestureOutput(NamedTuple):
    """Mean and variance, each a NumPy vector of model output channels."""

    mean: np.ndarray
    variance: np.ndarray


@dataclass(frozen=True)
class _LoadedGesture:
    key: GestureKey
    model: MonotonicSensorModel
    extractor: BaseExtractInput


def _default_extractor(key: GestureKey) -> BaseExtractInput:
    """Resolve established gesture names without guessing feature layouts."""
    name = key.name if isinstance(key, Enum) else key
    sides = {
        "SHOULDER_UP_LEFT": ExtractShoulderInput.LEFT,
        "SHOULDER_UP_RIGHT": ExtractShoulderInput.RIGHT,
    }
    if name not in sides:
        raise ValueError(
            f"No default extractor for {key!r}; supply it in extractors"
        )
    return ExtractShoulderInput(sides[name])


def _load_model(path, device, model_kwargs=None) -> MonotonicSensorModel:
    """Load versioned checkpoints or explicitly configured bare weights."""
    checkpoint = torch.load(path, map_location=device, weights_only=True)
    if not isinstance(checkpoint, Mapping):
        raise ValueError("Expected a model checkpoint or state dictionary")

    if "model" in checkpoint:
        # Unversioned model/kwargs files follow the existing project format.
        if checkpoint.get("format_version", 1) != 1:
            raise ValueError("Unsupported gesture checkpoint format_version")
        kwargs = dict(checkpoint.get("kwargs", {}))
        state = checkpoint["model"]
    else:
        # Do not guess expert type or bend width from tensor shapes: width
        # is not stored in bare weights and a wrong value changes predictions.
        if model_kwargs is None:
            raise ValueError(
                "Bare state dictionaries require model_kwargs for their key"
            )
        kwargs = {}
        state = checkpoint
    if model_kwargs is not None:
        kwargs.update(model_kwargs)
    if "num_channels_in" not in kwargs or "expert_type" not in kwargs:
        raise ValueError("Model settings need num_channels_in and expert_type")
    if kwargs["expert_type"] == "sqrt" and "s" not in kwargs:
        raise ValueError("Sqrt model settings must specify bend width s")

    model = MonotonicSensorModel(**kwargs).to(device)
    model.load_state_dict(state, strict=True)
    return model


class GestureProcessor:
    """Run labeled models on a single live frame using paired extractors.

    ``model_paths`` is a nonempty sequence of unique ``(key, path)`` pairs.
    Keys may be strings or enum members and are retained in returned pairs.
    Model files use MonotonicSensorModel.save's ``model``/``kwargs`` format,
    which preserves the expert family and bend width along with the weights.
    For existing bare state dictionaries, supply constructor settings in
    ``model_kwargs[key]``, including ``num_channels_in``, ``expert_type``,
    and ``s`` for sqrt experts. These settings can also override checkpoints.

    Left/right shoulder keys have default extractors. Supply ``extractors``
    as a key-to-BaseExtractInput mapping to override these or add other types.
    Use the same extractor configuration as training. A missing stream skips
    that model; malformed or nonfinite features raise an error. No prior
    frame is reused when pose and face arrive separately.
    """

    def __init__(
        self,
        model_paths: Sequence[tuple[GestureKey, ModelPath]],
        *,
        extractors: Mapping[GestureKey, BaseExtractInput] | None = None,
        device: torch.device | str = "cpu",
        model_kwargs: Mapping[GestureKey, Mapping[str, object]] | None = None,
    ):
        entries = list(model_paths)
        if not entries:
            raise ValueError("model_paths must contain at least one model")
        overrides = {} if extractors is None else dict(extractors)
        settings = {} if model_kwargs is None else dict(model_kwargs)

        # Resolve keys and extractors before loading any files, so invalid
        # configurations fail without partially initializing model resources.
        resolved = []
        seen = set()
        for key, path in entries:
            if not isinstance(key, (str, Enum)):
                raise TypeError("gesture keys must be strings or enum members")
            if key in seen:
                raise ValueError(f"Duplicate gesture key: {key!r}")
            seen.add(key)
            extractor = overrides.get(key)
            if extractor is None:
                extractor = _default_extractor(key)
            if not isinstance(extractor, BaseExtractInput):
                raise TypeError(
                    f"Extractor for {key!r} must be BaseExtractInput"
                )
            resolved.append((key, path, extractor))
        unused = (overrides.keys() | settings.keys()) - seen
        if unused:
            raise ValueError(
                f"Configuration supplied for unloaded keys: {unused}"
            )

        # Running BN statistics are essential for single-frame inference.
        # Load only weights/configuration and require a strict state match.
        self.device = torch.device(device)
        self._models = []
        for key, path, extractor in resolved:
            model = _load_model(path, self.device, settings.get(key))
            model.eval()
            model.requires_grad_(False)
            self._models.append(_LoadedGesture(key, model, extractor))

    @torch.inference_mode()
    def __call__(
        self,
        pose_landmarks=None,
        face_blendshapes=None,
        face_transforms=None,
        timestamp=None,
    ) -> list[tuple[GestureKey, GestureOutput]]:
        """Return available predictions in configured model order.

        Arrays or tensors describe one frame, using the legacy processor's
        argument order. Each output retains its channel axis even for a
        single-output model. Means are unbounded and variances are positive;
        thresholding, clipping, and event generation belong to consumers.
        """
        if timestamp is None:
            timestamp = get_now_ms()

        results = []
        for entry in self._models:
            # Reuse training feature construction, without target alignment
            # or recording-wide normalization that would change live inputs.
            signals = entry.extractor.extract_live(
                pose_landmarks=pose_landmarks,
                face_blendshapes=face_blendshapes,
                face_transforms=face_transforms,
                timestamp=timestamp,
            )
            if signals is None:
                continue

            # Match model dtype/device and preserve the singleton batch axis.
            # Validate channel count before BN for a useful pairing error.
            parameter = next(entry.model.parameters())
            inputs = torch.as_tensor(
                signals, dtype=parameter.dtype, device=parameter.device
            )
            expected = (1, entry.model.input_norm.num_features)
            if tuple(inputs.shape) != expected:
                raise ValueError(
                    f"{entry.key!r}: expected live signals shaped {expected}, "
                    f"got {tuple(inputs.shape)}"
                )
            if not torch.isfinite(inputs).all():
                raise ValueError(
                    f"{entry.key!r}: signals contain NaN or infinity"
                )

            mean, variance = entry.model(inputs)
            output = GestureOutput(
                mean=mean[0].cpu().numpy(),
                variance=variance[0].cpu().numpy(),
            )
            results.append((entry.key, output))
        return results
