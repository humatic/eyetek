import logging
import numpy as np
import os
import rich
import threading
import time
import torch

from ..assets import get_base_model_path
from .data_manager import prep_input_data
from .model import Model, AccLoss, load_model
from .run_data import RunData
from .torch import (
    OneCycleLearner,
    freeze_params,
    unfreeze_params,
    generic_epoch,
    quick_eval,
)


logger = logging.getLogger(__name__)


def mask_run_data(run_data, mask):
    # Replace RunData data with filtered arrays
    kwargs = run_data._asdict()
    kwargs.update(
        timestamps=run_data.timestamps[mask],
        target_origin=run_data.target_origin[mask],
        target_coord=run_data.target_coord[mask],
        target_vel=run_data.target_vel[mask],
        target_moving=run_data.target_moving[mask],
    )
    if run_data.face_landmarks is not None:
        kwargs.update(
            face_landmarks=run_data.face_landmarks[mask],
            face_blendshapes=run_data.face_blendshapes[mask],
            face_transforms=run_data.face_transforms[mask],
        )

    run_data = RunData(**kwargs)
    assert isinstance(run_data.timestamps, np.ndarray)

    return run_data


class BaseDataFilter:
    def __call__(self, run_data: RunData):
        raise NotImplementedError


class ModelErrorThresholdFilter(BaseDataFilter):
    """
    Data filter that first runs the input data through the given model
    to produce predictions for each target. Then it removes outliers by
    taking the median prediction for each target location and dropping
    rows whose error exceed a given quantile.
    """

    def __init__(self, model_path, drop=0.3):
        super().__init__()
        assert 0 <= drop <= 1
        self._drop = drop
        self._model_path = model_path
        self._model = None

    def get_model(self):
        if not self._model:
            self._model = load_model(path=self._model_path)
        return self._model

    def __call__(self, run_data: RunData):

        # Lazy load model
        model = self.get_model()

        # Prepare run data for model input
        data = prep_input_data(run_data, run_ids=0)
        dataset = model.data_manager.ModelDataset(data)
        loader = model.data_manager.init_data_loader(dataset, shuffle=False)

        # Evaluate input data
        results = quick_eval(model, loader)
        results = {k: v.cpu() for k, v in results.items()}

        # Extract targets and model inferences
        targets = data[0]
        screen = results["screen"]  # [batch, (left, right, head), (x, y)]
        assert len(targets) == len(screen)
        assert targets.shape[1] == 2
        assert screen.shape[1:] == (3, 2)

        # Combine left and right eye coords; discard head coord
        coords = torch.stack(
            [
                (screen[:, 0, 0] + screen[:, 1, 0]) / 2,  # x
                (screen[:, 0, 1] + screen[:, 1, 1]) / 2,  # y
            ],
            1,
        )

        # Build list of unique target coords
        uniq, idx = torch.unique(
            targets.round(decimals=6), return_inverse=True, sorted=False, dim=0
        )

        # For each target, identify outliers with highest L1 error and
        # drop a portion of them
        keep = torch.zeros_like(idx, dtype=bool)
        for i, targ in enumerate(uniq):
            # Isolate coords for current target
            mask = idx == i
            assert torch.allclose(targ, targets[mask])
            _coords = coords[mask]

            # Use median value to compute L1 errors
            med = torch.median(_coords, 0).values
            err = (_coords - med).abs().mean(1)

            # Drop all outlier rows (errors above some threshold)
            thresh = torch.quantile(err, 1 - self._drop, dim=0)
            keep[mask] = err < thresh

        run_data = mask_run_data(run_data, keep)

        return run_data


class DwellDataFilter(BaseDataFilter):
    """
    Data filter intended for use on data that was captured using the dwell
    calibration routine. In this scenario, each target is displayed until
    the user has dwelled on the location to within a certain L1 error.
    This filter is responsible for filtering out all data rows that do not
    directly correspond to a dwell event. This is achieved by first scanning
    the saved targets and splitting the timeline into unique segments.
    For each target, the filter then works backwards to find a window of
    inferenced positions (i.e. FilteredPosition) with a minimum L1 error.
    Finally, the windows are filtered for outliers.
    """

    # Include only data points with errors up to this quantile
    DEFAULT_ERR_QUANT = 0.7

    # Range of window durations to consider (in seconds)
    DEFAULT_WINDOW_DUR = (1, 3)

    def __init__(
        self,
        err_thresh=None,  # in centimeters, not pixels
        err_quant=None,
        window_dur=None,  # in seconds
    ):
        self._err_thresh = err_thresh  # can be None
        self._err_quant = err_quant or self.DEFAULT_ERR_QUANT
        self._window_dur = self._validate_window_dur(window_dur)

    def _validate_window_dur(self, window_dur):
        if window_dur is None:
            window_dur = self.DEFAULT_WINDOW_DUR
        if isinstance(window_dur, (float, int)):
            window_dur = (float(window_dur), float(window_dur + 2))
        if not (
            isinstance(window_dur, (tuple, list))
            and len(window_dur) == 2
            and window_dur[1] >= window_dur[0]
        ):
            raise TypeError("Invalid window duration range")
        return window_dur

    def _extract_segments_per_target(self, run_data):

        # Extract target timestamps
        timestamps = run_data.timestamps
        assert np.all(timestamps[:-1] <= timestamps[1:])

        # Extract target coordinates and round to a reasonable decimal place.
        # Note that targets are in pixels, but we don't care about the
        # unit because we're just looking for unique timeline segments.
        targets = run_data.target_coord.round(decimals=3)

        # Split target stream into timeline segments of unique targets
        segments = []
        prev_ts = timestamps[0]
        prev_targ = targets[0]
        for i, targ in enumerate(targets):
            if i == 0:
                continue
            if np.any(targ != prev_targ):
                segments.append((prev_ts, timestamps[i - 1]))
                prev_ts = timestamps[i]
                prev_targ = targets[i]
        segments.append((prev_ts, timestamps[-1]))

        return segments

    def _extract_fpos(self, run_data):
        fpos_data = run_data.raw.data["positions"]
        fpos_ts = fpos_data.get("pos_ts", None)
        fpos_pos = fpos_data.get("mixed_pos", None)
        if fpos_ts is None or fpos_pos is None:
            raise ValueError("Filtered position data missing")
        assert len(fpos_ts) == len(fpos_pos)
        idx = np.argsort(fpos_ts)
        return fpos_ts[idx], fpos_pos[idx]

    def _distance_to_median(self, X):
        assert X.ndim == 2 and X.shape[1] == 2
        med = np.median(X, 0)
        dist = np.linalg.norm(X - med, axis=1)
        return dist

    def _find_best_dwell(self, ts_arr, pos_arr):
        """
        Calculate the error to median position at various window sizes.
        Return the window with the best error. Since the dwell event is
        known to complete nearing the end of each segment, we anchor the
        windows to the end.
        """
        assert np.all(ts_arr[:-1] <= ts_arr[1:])

        # Reverse order
        ts_arr = ts_arr[::-1]
        pos_arr = pos_arr[::-1]

        # Range or window durations in ms
        win_min, win_max = [x * 1000 for x in self._window_dur]

        # Iterate over increasing window sizes
        best = None
        best_err = None
        last_ts = ts_arr[0]  # oldest
        for i, ts in enumerate(ts_arr):
            td = last_ts - ts
            assert td >= 0
            if win_min <= td <= win_max:
                # Get all positions within window
                X = pos_arr[: i + 1]
                T = ts_arr[: i + 1]

                # Compute distances to median
                dist = self._distance_to_median(X)

                # Use mean distance as error
                err = dist.mean()

                if best is None or err <= best_err:
                    # Reverse order back to normal
                    best = T[::-1], X[::-1]
                    best_err = err

        return best

    def _exclude_outliers(self, ts_arr, pos_arr):

        dist = self._distance_to_median(pos_arr)

        thresh = self._err_thresh
        if thresh is None:
            # Auto-select a threshold based on quantiles
            thresh = np.quantile(dist, self._err_quant, axis=0)

        mask = dist <= thresh

        return mask

    def _split_segment(self, ts_arr, keep):
        assert len(ts_arr) == len(keep)

        # Find indices where the mask value changes
        split_indices = np.flatnonzero(np.diff(keep)) + 1

        # Split the array and filter for segments where the mask is True
        ts_split = np.split(ts_arr, split_indices)
        keep_split = np.split(keep, split_indices)
        true_segments = [seg for seg, m in zip(ts_split, keep_split) if m[0]]

        # Take min and max of each segment
        segments = [(seg.min(), seg.max()) for seg in true_segments]

        return segments

    def _find_best_segments(self, run_data):

        # Extract and sort FilteredPosition rows.
        # Note that these are fused data points originating from all cameras.
        # Given that camera feeds overlap, there is a chance that these
        # timestamps were saved out of order.
        fpos_ts, fpos_pos = self._extract_fpos(run_data)

        # TODO: Preliminary testing indicates enormous bias when training
        # with multiple cameras. This might be do to using the "fused"
        # positions to filter the original feeds. It might be better to
        # simply use the "raw" positions for this task. In which case it
        # would also simplify this filter. However it may also require a
        # corresponding adjustment to how the dwell calibration app registers
        # dwell activations (e.g. fused or a union of raw activations).

        # Split target stream into timeline segments of unique targets
        segments = self._extract_segments_per_target(run_data)

        # Further refine each segment into parts containing best dwell data
        final_segments = []
        for t0, t1 in segments:
            # Extract filtered positions that occur within segment
            idx = (t0 <= fpos_ts) & (fpos_ts <= t1)
            ts_arr = fpos_ts[idx]
            pos_arr = fpos_pos[idx]

            # Find the dwell portion of the segment with best error
            best = self._find_best_dwell(ts_arr, pos_arr)
            if best is None:
                # Zero satisfactory windows in this segment
                continue
            ts_arr, pos_arr = best

            # Find mask to exclude indices of outliers
            keep = self._exclude_outliers(ts_arr, pos_arr)
            # for ts, k in zip(ts_arr, keep):
            #     rich.print(ts, k)

            # Further split the segment into parts we want to keep
            final_segments += self._split_segment(ts_arr, keep)

        return final_segments

    def __call__(self, run_data: RunData):

        # Use the filtered position dwell events to compute a list of
        # best timeline segments to filter the data on
        segments = self._find_best_segments(run_data)

        # Filter run data to only include the chosen segments
        timestamps = run_data.timestamps
        mask = np.zeros_like(timestamps, dtype=bool)
        for t0, t1 in segments:
            # Union of masks for data that occur within segment
            mask |= (t0 <= timestamps) & (timestamps <= t1)

        # TODO: Either resampled the final results such that all targets are
        # represented evenly, or use better target weighting in loss func

        run_data = mask_run_data(run_data, mask)

        return run_data


def finetune_model(
    data_paths,
    out_model_path,
    base_model_path=None,
    data_filter=None,
    camera_uids=None,
    callback=None,
):
    # Load eyetek model
    base_model_path = base_model_path or get_base_model_path()
    logger.info("Finetuning model: %s", base_model_path)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model, _ = Model.load(base_model_path, device=device)
    model.to(device)
    model.eval()

    # TODO: reset intrinsics?

    # Load training data
    batch_size = 5000
    epochs = 400
    max_lr = 0.9
    loader, _ = model.data_manager.get_data_loaders(
        data_paths=data_paths,
        data_filter=data_filter,
        camera_uids=camera_uids,
        batch_size=batch_size,
        split_ratio=1.0,
    )
    learner = OneCycleLearner(
        max_epochs=epochs,
        max_lr=max_lr,
    )
    criterion = AccLoss()

    # Selectively freeze model layers
    freeze_params(model)
    unfreeze_params(model.system)

    # Train
    learner(
        model=model,
        train_loader=loader,
        criterion=criterion,
        callback=callback,
    )

    # Quick eval run to get final loss
    results = list(
        generic_epoch(
            model=model,
            criterion=criterion,
            loader=loader,
            train=False,
            device=device,
        )
    )
    loss = float(torch.tensor([x.loss for x in results]).mean())
    logger.info("Final loss: %0.3f", loss)

    # Save model
    if os.path.isdir(out_model_path):
        # Auto-name the output model
        loss_str = str(int(100 * loss)).zfill(4)
        model_name = f"model_{int(time.time())}_{loss_str}.pt"
        out_model_path = os.path.join(out_model_path, model_name)
    model.save(out_model_path, loss=loss)

    return out_model_path


class StopException(Exception):
    pass


class Finetuner(threading.Thread):
    def __init__(
        self,
        data_paths,
        out_model_path,
        **finetune_kwargs,
    ):
        super().__init__(name="finetuner", daemon=True)
        self._stopping = False
        self._user_callback = finetune_kwargs.pop("callback", None)
        self._data_paths = data_paths
        self._out_model_path = out_model_path
        self._finetune_kwargs = finetune_kwargs

    def stop(self):
        self._stopping = True

    def callback(self, *args, **kwargs):
        if self._stopping:
            raise StopException()
        if self._user_callback:
            self._user_callback(*args, **kwargs)

    def run(self):
        try:
            finetune_model(
                self._data_paths,
                self._out_model_path,
                callback=self.callback,
                **self._finetune_kwargs,
            )
        except StopException:
            pass


class DwellFinetuner(Finetuner):
    def __init__(self, *args, filter_kwargs=None, **kwargs):
        kwargs["data_filter"] = DwellDataFilter(**(filter_kwargs or {}))
        super().__init__(*args, **kwargs)


def _test():

    from pathlib import Path

    data_paths = "~/.local/share/eyetek/calib/record_1790020352162"
    # data_paths = '~/.local/share/eyetek/record/record_1790087930345'
    data_paths = str(Path(data_paths).expanduser())

    out_model_path = "~/Desktop/finetune.pt"
    out_model_path = str(Path(out_model_path).expanduser())

    def callback(result, **kwargs):
        step = result.epoch
        value = round(100 * (step + 1) / result.max_epochs)
        loss = result.train_results[-1].loss.item()
        rich.print(f"{value}% done; {loss:0.3f} loss")

    finetuner = DwellFinetuner(
        data_paths,
        out_model_path,
        # camera_uids=['a6dc3f27e6072bad'],
        callback=callback,
    )
    finetuner.start()

    try:
        while finetuner.is_alive():
            time.sleep(0.1)
    except KeyboardInterrupt:
        print("Stopping and joining")
        finetuner.stop()
        finetuner.join()


if __name__ == "__main__":
    _test()
