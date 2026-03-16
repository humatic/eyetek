import logging
import os
import time
import torch

from .model import Model, AccLoss
from .torch import (
    OneCycleLearner, freeze_params, unfreeze_params, generic_epoch)


logger = logging.getLogger(__name__)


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
        model = Model.load(self.src_path, device=device)
        model.to(device)
        model.eval()

        # Load training data
        batch_size = 5000
        epochs = 400
        max_lr = 0.9
        loader, _ = model.data_manager.get_data_loaders(
            data_paths=self.data_paths,
            batch_size=batch_size,
            split_ratio=1.0,
            update_default_run_id=True,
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
