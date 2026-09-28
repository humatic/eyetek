"""Regression checks for shared extraction and live gesture inference."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
import torch

from eyetek.server.data_loader import RawData
from eyetek.server.gestures import Gesture
from eyetek.server.gestures.data import (
    BaseExtractInput,
    ExtractShoulderInput,
)
from eyetek.server.gestures.model import MonotonicSensorModel
from eyetek.server.gestures.processor import GestureProcessor


class _FaceExtractor(BaseExtractInput):
    """Exercise an independent stream and a user-defined gesture key."""

    def extract_live(
        self,
        pose_landmarks=None,
        face_blendshapes=None,
        face_transforms=None,
        timestamp=None,
    ):
        self.timestamp = timestamp
        if face_blendshapes is None:
            return None
        return self.as_numpy(face_blendshapes).reshape(1, -1)


class ExtractorTests(unittest.TestCase):
    def setUp(self):
        self.landmarks = (
            np.random.default_rng(12)
            .normal(size=(8, 33, 3))
            .astype(np.float32)
        )

    def test_recorded_batch_matches_live_frames_and_original_layout(self):
        for side, k, j in (("left", 11, 12), ("right", 12, 11)):
            with self.subTest(side=side):
                extractor = ExtractShoulderInput(side)
                expected = np.stack(
                    [
                        self.landmarks[:, k] - self.landmarks[:, j],
                        self.landmarks[:, k]
                        - self.landmarks[:, [0, 9, 10]].mean(axis=1),
                    ],
                    axis=2,
                ).reshape(8, 6)
                timestamps = np.arange(8)
                ts, recorded = extractor.extract_signal(
                    {
                        "pose_ts": timestamps,
                        "pose_landmarks": self.landmarks,
                    }
                )
                live = np.concatenate(
                    [extractor.extract_live(frame) for frame in self.landmarks]
                )
                np.testing.assert_array_equal(ts, timestamps)
                np.testing.assert_array_equal(recorded, expected)
                np.testing.assert_array_equal(live, expected)
                tensor = torch.tensor(self.landmarks, requires_grad=True)
                np.testing.assert_array_equal(
                    extractor.extract_live(tensor), expected
                )

    def test_training_call_and_pathlike_remain_supported(self):
        extractor = ExtractShoulderInput("left")
        raw = RawData(data={}, path="record", ver=3)
        with patch(
            "eyetek.server.gestures.data.load_raw_data", return_value=[raw]
        ) as loader:
            self.assertIs(extractor._validate_raw_data(Path("record")), raw)
            loader.assert_called_once_with("record")
        with patch.object(extractor, "extract_recording") as recording:
            extractor(raw, cam_uid="camera")
            recording.assert_called_once_with(raw, cam_uid="camera")

    def test_missing_stream_and_bad_shapes(self):
        extractor = ExtractShoulderInput("right")
        self.assertIsNone(extractor.extract_live(face_transforms=np.eye(4)))
        for bad in (np.zeros(33), np.zeros((12, 3)), np.zeros((33, 2))):
            with self.assertRaises(ValueError):
                extractor.extract_live(bad)
        self.assertEqual(
            extractor.extract_live(np.empty((0, 33, 3))).shape, (0, 6)
        )


class ProcessorTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.landmarks = (
            np.random.default_rng(4).normal(size=(33, 3)).astype(np.float32)
        )

    def save_model(self, name, **kwargs):
        model = MonotonicSensorModel(**kwargs).eval()
        # Unequal slopes make loss of the saved bend width observable.
        if hasattr(model.experts, "raw_right"):
            with torch.no_grad():
                model.experts.raw_right.add_(1.0)
        path = Path(self.temp.name) / name
        model.save(path)
        return model, path

    def test_checkpoint_types_outputs_and_running_statistics(self):
        keys = [Gesture.SHOULDER_UP_LEFT, "SHOULDER_UP_RIGHT"]
        entries, models = [], []
        for key, kind in zip(keys, ("spline", "sqrt")):
            model, path = self.save_model(
                kind + ".pt",
                num_channels_in=6,
                num_channels_out=2,
                expert_type=kind,
                n_knots=7,
                s=0.25,
            )
            entries.append((key, path))
            models.append(model)
        processor = GestureProcessor(entries)
        results = processor(pose_landmarks=self.landmarks, timestamp=0)
        self.assertEqual([key for key, _ in results], keys)
        for (_, output), model, side in zip(
            results, models, ("left", "right")
        ):
            features = ExtractShoulderInput(side).extract_live(self.landmarks)
            with torch.no_grad():
                expected = model(torch.from_numpy(features))
            np.testing.assert_allclose(output.mean, expected[0][0].numpy())
            np.testing.assert_allclose(output.variance, expected[1][0].numpy())
            self.assertEqual(output.mean.shape, (2,))
            self.assertTrue((output.variance > 0).all())
        repeated = processor(torch.from_numpy(self.landmarks))
        for first, second in zip(results, repeated):
            np.testing.assert_array_equal(first[1].mean, second[1].mean)
        self.assertEqual(processor(), [])
        for entry in processor._models:
            self.assertFalse(entry.model.training)
            self.assertTrue(
                all(not p.requires_grad for p in entry.model.parameters())
            )
            self.assertEqual(
                int(entry.model.input_norm.num_batches_tracked), 0
            )

    def test_custom_extractor_separate_streams_and_timestamp_zero(self):
        _, shoulder = self.save_model("shoulder.pt", num_channels_in=6)
        _, face = self.save_model("face.pt", num_channels_in=2)
        extractor = _FaceExtractor()
        processor = GestureProcessor(
            [("wink", face), ("SHOULDER_UP_LEFT", shoulder)],
            extractors={"wink": extractor},
        )
        results = processor(face_blendshapes=torch.ones(2), timestamp=0)
        self.assertEqual([key for key, _ in results], ["wink"])
        self.assertEqual(extractor.timestamp, 0)
        results = processor(pose_landmarks=self.landmarks)
        self.assertEqual([key for key, _ in results], ["SHOULDER_UP_LEFT"])
        results = processor(self.landmarks, np.ones(2))
        self.assertEqual(
            [key for key, _ in results], ["wink", "SHOULDER_UP_LEFT"]
        )

    def test_bare_state_dict_requires_explicit_configuration(self):
        model, _ = self.save_model("full.pt", num_channels_in=6, s=2.5)
        path = Path(self.temp.name) / "weights.pt"
        torch.save(model.state_dict(), path)
        entries = [("SHOULDER_UP_RIGHT", path)]
        with self.assertRaisesRegex(ValueError, "model_kwargs"):
            GestureProcessor(entries)
        processor = GestureProcessor(
            entries,
            model_kwargs={"SHOULDER_UP_RIGHT": model.model_kwargs},
        )
        result = processor(self.landmarks)[0][1]
        x = ExtractShoulderInput("right").extract_live(self.landmarks)
        with torch.no_grad():
            mean, variance = model(torch.from_numpy(x))
        np.testing.assert_allclose(result.mean, mean[0].numpy())
        np.testing.assert_allclose(result.variance, variance[0].numpy())

    def test_configuration_errors(self):
        with self.assertRaises(ValueError):
            GestureProcessor([])
        entries = [("SHOULDER_UP_LEFT", "missing.pt")]
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            GestureProcessor(entries * 2)
        with self.assertRaisesRegex(ValueError, "No default extractor"):
            GestureProcessor([("unknown", "missing.pt")])
        with self.assertRaisesRegex(ValueError, "unloaded keys"):
            GestureProcessor(entries, extractors={"unused": _FaceExtractor()})

    def test_bad_features_fail_without_poisoning_future_frames(self):
        _, path = self.save_model("shoulder.pt", num_channels_in=6)
        processor = GestureProcessor([("SHOULDER_UP_LEFT", path)])
        landmarks = self.landmarks.copy()
        landmarks[11, 0] = np.nan
        with self.assertRaisesRegex(ValueError, "NaN"):
            processor(landmarks)
        self.assertTrue(
            np.isfinite(processor(self.landmarks)[0][1].mean).all()
        )
        _, wrong_path = self.save_model("wrong.pt", num_channels_in=5)
        wrong = GestureProcessor([("SHOULDER_UP_LEFT", wrong_path)])
        with self.assertRaisesRegex(ValueError, "expected live signals"):
            wrong(self.landmarks)
        with self.assertRaisesRegex(ValueError, "expected live signals"):
            processor(np.stack([self.landmarks, self.landmarks]))

    def test_version_rejection_and_strict_loading(self):
        _, path = self.save_model("model.pt", num_channels_in=6)
        checkpoint = torch.load(path, weights_only=True)
        self.assertEqual(checkpoint["format_version"], 1)
        checkpoint["format_version"] = 99
        torch.save(checkpoint, path)
        with self.assertRaisesRegex(ValueError, "format_version"):
            GestureProcessor([("SHOULDER_UP_LEFT", path)])
        checkpoint["format_version"] = 1
        del checkpoint["model"]["bias"]
        torch.save(checkpoint, path)
        with self.assertRaises(RuntimeError):
            GestureProcessor([("SHOULDER_UP_LEFT", path)])


if __name__ == "__main__":
    unittest.main()
