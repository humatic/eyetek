import os
import rich
import threading
import time
import torch

from ..assets import get_asset_path
from ..utils import get_finetune_dir
from ..torchsandbox import OneCycleLearner

# from .learner import OneCycleLearner
from .model import Model, AccLoss
from .utils import freeze_params, unfreeze_params


def change_model_class(model_path, model_cls, target_cls):
    """
    Attempt to convert a model of a given class into one of a target class.
    """

    # Load base model onto CPU
    base_model = model_cls.load(model_path, device=torch.device('cpu'))
    base_kwargs = base_model.model_kwargs

    # Instantiate target model and transfer weights
    model = target_cls(**base_kwargs)
    model.load_state_dict(base_model.state_dict())

    return model


# TODO: remove this

class CalibratedModel(Model):

    @classmethod
    def from_base_model(cls, model_path, device=None):

        model = change_model_class(model_path, Model, cls)
        model.migrate()

        # Optionally send to device
        if device:
            model = model.to(device)

        return model

    def __init__(self, *args, migrate=False, **kwargs):
        super().__init__(*args, **kwargs)
        if migrate:
            self.migrate()

    def migrate(self):
        # TODO: Add or adjust modules here.
        pass

    def forward(self, *args, **kwargs):
        output = super().forward(*args, **kwargs)

        # TODO: Execute any extra processing here.

        return output


def selective_freeze(model, freeze=None, unfreeze=None):

    # Selectively freeze layers
    unfreeze_params(model)
    if freeze is True:
        freeze_params(model)
    elif isinstance(freeze, (list, tuple)):
        for mod in freeze:
            freeze_params(mod)
    if unfreeze is True:
        unfreeze_params(model)
    elif isinstance(unfreeze, (list, tuple)):
        for mod in unfreeze:
            unfreeze_params(mod)
    # for name, param in model.named_parameters():
    #     print(name, param.requires_grad)
    # print(model)


class Finetuner(threading.Thread):

    def __init__(self, data_path, callback=None):
        super().__init__(daemon=True, name='finetuner')
        self._stop_event = threading.Event()
        self._data_path = data_path
        self._callback = callback
        self._model_name = 'base.pt'
        self._last_result = None

    def stop(self):
        self._stop_event.set()

    @property
    def stopping(self):
        return self._stop_event and self._stop_event.is_set()

    def _get_callback(self, total_epochs, offset):
        if not self._callback:
            return None

        def callback(result, **kwargs):
            # Inject information about total progress
            kwargs['progress'] = (total_epochs, offset)

            # Save last result
            self._last_result = result

            return self._callback(result, **kwargs)

        return callback

    def run(self):

        # Load eyetek model
        rich.print('[green]Loading base model[/green]')
        model_path = get_asset_path(self._model_name)
        device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
        model = Model.load(model_path, device=device)
        model.to(device)
        model.eval()

        # params = model.system.screen_eqn.weight[:1]
        # normal = params[:, :2]
        # origin = params[:, 2:3]
        # affine = params[:, 3:]
        # normal = model.system.screen_normal_range(normal)
        # origin = model.system.screen_origin_range(origin)
        # A = affine[:, :4].reshape(-1, 2, 2)
        # b = affine[:, 4:].unsqueeze(1)
        # rich.print('normal', normal)
        # rich.print('origin', origin)
        # rich.print('A', A)
        # rich.print('b', b)
        # raise

        # Load training data
        batch_size = 5000
        epochs = 400
        max_lr = 0.9

        if not self.stopping:
            loader, _ = model.data_manager.get_data_loaders(
                data_paths=self._data_path,
                batch_size=batch_size,
                split_ratio=1.0,
                update_default_run_id=True,
                )
            unfreeze = [model.system]
            selective_freeze(model, freeze=True, unfreeze=unfreeze)
            learner = OneCycleLearner(
                max_epochs=epochs,
                max_lr=max_lr,
                )
            learner(
                model=model,
                train_loader=loader,
                criterion=AccLoss(),
                callback=self._get_callback(epochs, 0),
                )

        # Retrieve most recent loss
        loss = 0
        if self._last_result:
            loss = self._last_result.train_results[-1].loss.item()
            print('Final loss: %0.3f' % loss)

        # Save model
        if not self.stopping:
            loss_str = str(int(100*loss)).zfill(4)
            model_name = f'model_{int(time.time())}_{loss_str}.pt'
            model_path = os.path.join(get_finetune_dir(), model_name)
            model.save(model_path, loss=loss)


if __name__ == '__main__':
    data_path = [
        # os.path.join(get_finetune_dir(), 'record_1769365524.npz'),
        # os.path.join(get_finetune_dir(), 'record_1769538002.npz'),
        # os.path.join(get_finetune_dir(), 'record_1769555249.npz'),
        # os.path.join(get_finetune_dir(), 'record_1769618306.npz'),
        os.path.join(get_finetune_dir(), 'record_1769621908.npz'),
        ]
    ft = Finetuner(data_path)
    ft.start()
    try:
        ft.join()
    except KeyboardInterrupt:
        ft.stop()
