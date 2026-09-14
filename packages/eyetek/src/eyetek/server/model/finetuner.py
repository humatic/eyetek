import logging
import numpy as np
import os
import rich
import time
import torch

from .data_manager import prep_input_data
from .model import Model, AccLoss, load_model
from .run_data import RunData
from .torch import (
    OneCycleLearner, freeze_params, unfreeze_params, generic_epoch, quick_eval)


logger = logging.getLogger(__name__)


class DataFilter:

    def __init__(self, drop=0.3, model_path=None):
        assert 0 <= drop <= 1
        self._drop = drop
        self._model_path = model_path
        self._model = None

    def get_model(self):
        if not self._model:
            self._model = load_model(path=self._model_path)
        return self._model

    def __call__(self, run_data: RunData):

        # TODO: look at run_data.raw.data['positions']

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
        screen = results['screen']  # [batch, (left, right, head), (x, y)]
        assert len(targets) == len(screen)
        assert targets.shape[1] == 2
        assert screen.shape[1:] == (3, 2)

        # Combine left and right eye coords; discard head coord
        coords = torch.stack([
            (screen[:, 0, 0] + screen[:, 1, 0]) / 2,  # x
            (screen[:, 0, 1] + screen[:, 1, 1]) / 2,  # y
            ], 1)

        # Build list of unique target coords
        uniq, idx = torch.unique(
            targets.round(decimals=6),
            return_inverse=True,
            sorted=False,
            dim=0)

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
            thresh = torch.quantile(err, 1-self._drop, dim=0)
            keep[mask] = err < thresh

        # Replace RunData data with filtered arrays
        kwargs = run_data._asdict()
        kwargs.update(
            timestamps=run_data.timestamps[keep],
            face_landmarks=run_data.face_landmarks[keep],
            face_blendshapes=run_data.face_blendshapes[keep],
            face_transforms=run_data.face_transforms[keep],
            target_origin=run_data.target_origin[keep],
            target_coord=run_data.target_coord[keep],
            target_vel=run_data.target_vel[keep],
            target_moving=run_data.target_moving[keep],
            )
        run_data = RunData(**kwargs)
        assert isinstance(run_data.timestamps, np.ndarray)

        return run_data


class Finetuner:

    def __init__(self, src_path, out_path, data_paths, callback=None):
        self.src_path = src_path
        self.out_path = out_path
        self.data_paths = data_paths
        self.callback = callback

    def __call__(self):

        # Load eyetek model
        logger.info('Finetuning model')
        device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
        model, _ = Model.load(self.src_path, device=device)
        model.to(device)
        model.eval()

        # TODO: reset intrinsics?

        # Load training data
        batch_size = 5000
        epochs = 400
        max_lr = 0.9
        data_filter = DataFilter()
        loader, _ = model.data_manager.get_data_loaders(
            data_paths=self.data_paths,
            data_filter=data_filter,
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
            callback=self.callback,
            )

        # Quick eval run to get final loss
        results = list(generic_epoch(
            model=model,
            criterion=criterion,
            loader=loader,
            train=False,
            device=device,
            ))
        loss = float(torch.tensor([x.loss for x in results]).mean())
        logger.info('Final loss: %0.3f', loss)

        # Save model
        out_path = self.out_path
        if os.path.isdir(out_path):
            # Auto-name the output model
            loss_str = str(int(100*loss)).zfill(4)
            model_name = f'model_{int(time.time())}_{loss_str}.pt'
            out_path = os.path.join(out_path, model_name)
        model.save(out_path, loss=loss)

        return out_path



def _old_finalize(self):

    # rich.print(self.dwell_results)

    # TODO: context was originally set like this:
    # self.set_context({
    #     'origin': get_abs_origin(self.main_window, widget),
    #     'target': loc,
    #     'moving': False,
    #     'activated': self.activated,
    #     'dwell_uid': dwell and dwell.uid,
    #     'dwell_err': dwell and dwell.err,
    # })
    # But now it will be recorded seperately from the events stream.
    # The data loader for calibration will now be responsible for the
    # following dwell filtering.

    results = self.results.get_all(clear=True)

    # Filter out events without context data
    results = {t: d for t, d in results.items() if 'activated' in d}

    # Find first occurence of each dwell event
    events = {}
    for t, d in results.items():
        uid = d['dwell_uid']
        t_old = events.get(uid, None)
        if t_old is None or t < t_old:
            events[uid] = t
    rich.print(f'{len(events)} dwell locations saved', list(events.keys()))

    # Infer dwell start times to produce time ranges for each event
    events = [(uid, t-self.dwell_time, t) for uid, t in events.items()]

    # Only record results that meaningfully contribute to events
    def filter_(item):
        t, d = item
        if d.get('activated') and d['dwell_err'] <= self.err_thresh:
            # Result happened within a grace period (after dwell starts)
            return True
        for _, t0, t1 in events:
            if t0 <= t <= t1:
                # Result happened within a dwell period
                return True
        return False
    results = dict(filter(filter_, results.items()))



if __name__ == '__main__':
    from eyetek.server.assets import get_base_model_path
    finetune = Finetuner(
        src_path=get_base_model_path(),
        out_path='/home/rtaylor/Desktop/finetune.pt',
        data_paths='/home/rtaylor/.local/share/eyetek/record/record_1775136505107',
        )
    finetune()
