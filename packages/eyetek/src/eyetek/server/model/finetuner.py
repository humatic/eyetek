import logging
import os
import time
import torch

from .model import Model, AccLoss
from .torch import (
    OneCycleLearner, freeze_params, unfreeze_params, generic_epoch)
from .data_manager import prep_input_data


logger = logging.getLogger(__name__)


class DataFilter:

    def __call__(self, run_arr):

        # TODO: remove moving targets (if any)
        # Use the `moving` booleans to optionally mask out moving targets
        # if not inc_transit:
        #     targets = targets[~moving]
        #     landmarks = landmarks[~moving]
        #     blendshapes = blendshapes[~moving]
        #     transforms = transforms[~moving]
        #     origins = origins[~moving]
        #     image_dims = image_dims[~moving]

        data = prep_input_data(run_arr)
        # TODO: run data through base model
        # TODO: isolate dwell locations and remove outliers

        return run_arr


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


if __name__ == '__main__':
    from eyetek.server.assets import get_base_model_path
    finetune = Finetuner(
        src_path=get_base_model_path(),
        out_path='/home/rtaylor/Desktop/finetune.pt',
        data_paths='/home/rtaylor/.local/share/eyetek/record/record_1775136505107',
        )
    finetune()
