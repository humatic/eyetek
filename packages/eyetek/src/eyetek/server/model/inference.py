import numpy as np
import rich  # noqa: F401
import threading
import time
import torch

from collections import deque

from .data import extract_blendshapes, unpack_camera_result
from .dwell import DwellFilter
from .gestures import GestureProcessor
from .model import load_model
# from .utils import get_screen_intersect


class SmoothCoords:

    def __init__(self, smoothing=7):
        self.disabled = not smoothing
        if smoothing:
            self.window = deque(maxlen=smoothing)

    def __call__(self, coords):
        if self.disabled:
            return coords
        self.window.extend([(x, y) for x, y in coords])
        loc_x, loc_y = 0, 0
        for _loc in self.window:
            loc_x += _loc[0]
            loc_y += _loc[1]
        loc_x /= len(self.window)
        loc_y /= len(self.window)
        return (loc_x, loc_y)


class BaseInferenceProcessor:

    # TODO: move processing logic here so it can be replaced per context

    def __init__(self, model_path):
        self._model_path = model_path

    def load_model(self):
        """Load model into memory (defaults to GPU if available)."""
        return load_model(path=self._model_path)

    def __call__(self, face_result, pose_result):
        """
        Return a dict with any arbitrary predictions derived from the
        given face and pose results.
        """
        raise NotImplementedError


class InferenceThread(threading.Thread):

    def __init__(
            self,
            model_path,
            get_face_result,
            get_pose_result,
            smooth_eyes=7,
            smooth_head=3,
            dwell_kwargs=None,
            reset_intrinsics=False,
            ):
        super().__init__(daemon=True, name='inference')
        self._model_path = model_path
        self._get_face_result = get_face_result
        self._get_pose_result = get_pose_result
        self._stopping = False
        self.latest_pred = {}

        self._max_recency = 3

        self._smooth_eyes = SmoothCoords(smoothing=smooth_eyes)
        self._smooth_head = SmoothCoords(smoothing=smooth_head)

        if dwell_kwargs is None:
            self._dwell_filter = lambda x: None
        else:
            rich.print(dwell_kwargs)
            self._dwell_filter = DwellFilter(**dwell_kwargs)

        self._reset_dwell = False  # flag to avoid threading issues

        self._reset_intrinsics = reset_intrinsics

    def stop(self):
        self._stopping = True

    def reset_dwell(self):
        self._reset_dwell = True

    def _run_model(self, model, device, landmarks, blendshapes, transforms):

        # Extract eye probabilities
        blendshapes = extract_blendshapes(blendshapes)

        # Convert to pytorch tensors
        landmarks = torch.tensor(landmarks.astype(np.float32))
        blendshapes = torch.tensor(blendshapes.astype(np.float32))
        transforms = torch.tensor(transforms.astype(np.float32))

        # Add batch dim and send to device
        landmarks = landmarks[None].to(device)
        blendshapes = blendshapes[None].to(device)
        transforms = transforms[None].to(device)

        # Model inference
        with torch.no_grad():
            output = model(
                landmarks=landmarks,
                blendshapes=blendshapes,
                transforms=transforms,
                )

        return output

    def run(self):

        # Load model into memory (defaults to GPU if available)
        model = load_model(path=self._model_path)
        device = next(model.parameters()).device

        if self._reset_intrinsics:
            # TODO: replace this with a call to reset the default run ID
            model.system.init_parameters()
            model.system.to(device)
            # model.system.reset_default_run_id()

        gest_proc = GestureProcessor()

        face_result_recency = 0
        pose_result_recency = 0

        while not self._stopping:

            # Get latest camera data
            face_result = self._get_face_result()
            pose_result = self._get_pose_result()

            # Throttle loop speed
            if not (face_result or pose_result):
                time.sleep(0.001)

            # If new face result available
            if face_result:

                # Try to extract face landmarks, etc
                try:
                    landmarks, blendshapes, transforms = (
                        unpack_camera_result(face_result['face_result']))
                except IndexError:
                    pass
                else:

                    # Track latest valid data time
                    face_result_recency = time.time()

                    output = self._run_model(
                        model, device, landmarks, blendshapes, transforms)

                    # TODO: queue the raw output directly into ZMQ socket to
                    # allow consumer to decide how to process it.

                    # Extract screen positions of eyes and head
                    screen = output['screen'].cpu().numpy()
                    eyes = screen[:, :2].mean(1)
                    head = screen[:, 2]

                    # Track dwell activation
                    if self._reset_dwell:
                        try:
                            # print('Resetting!!!!')
                            self._dwell_filter.reset()
                        except AttributeError:
                            pass
                        self._reset_dwell = False
                    eyes_dwell = self._dwell_filter(eyes)

                    # Apply optional location smoothing
                    eyes = self._smooth_eyes(eyes)
                    head = self._smooth_head(head)

                    # Compute gestures
                    gestures = gest_proc(
                        face_blendshapes=blendshapes,
                        face_transforms=transforms,
                        )

                    # Save predictions
                    self.latest_pred.update(
                        eyes=eyes,
                        head=head,
                        face_gest=gestures,
                        eyes_dwell=eyes_dwell,
                        )

            else:
                # Clear positions if now stale
                if time.time() - face_result_recency > self._max_recency:
                    self.latest_pred.update(
                        eyes=None,
                        head=None,
                        face_gest=None,
                        eyes_dwell=None,
                        )

            # If new pose result available
            if pose_result:

                # Track latest data time
                pose_result_recency = time.time()
                try:
                    landmarks = pose_result['pose_result'].pose_landmarks[0]
                except IndexError:
                    pass
                else:
                    gestures = gest_proc(pose_landmarks=landmarks)
                    self.latest_pred['pose_gest'] = gestures

            else:
                # Clear positions if now stale
                if time.time() - pose_result_recency > self._max_recency:
                    self.latest_pred['pose_gest'] = None
