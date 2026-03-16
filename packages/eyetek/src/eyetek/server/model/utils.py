import json
import os
import rich  # noqa: F401
import torch

from torch import nn


def get_screen_intersect(pos, ori):

    # Project orientation vector from position onto screen coords (z=0)
    pos_z = pos[:, 2]
    ori_z = ori[:, 2]
    t = (-pos_z / ori_z)[:, None]
    loc = (pos + t * ori)[:, :2]

    return loc


def freeze_params(mod):
    if isinstance(mod, nn.Parameter):
        mod.requires_grad = False
    else:
        for param in mod.parameters():
            param.requires_grad = False


def unfreeze_params(mod):
    if isinstance(mod, nn.Parameter):
        mod.requires_grad = True
    else:
        for param in mod.parameters():
            param.requires_grad = True


class SaveMixin:

    @classmethod
    def from_file(cls, model_path, *args, device=None, **kwargs):
        """
        Create a new instance from a state dict loaded from file.
        Also return any additional data from file.
        """

        # Load torch file
        data = torch.load(model_path, map_location=device, weights_only=True)
        model_data = data.pop('model', {})
        model_kwargs = data.pop('kwargs', {})

        # Update kwargs with in-code overrides
        model_kwargs.update(kwargs)

        # Instantiate model
        model = cls(*args, **model_kwargs)
        model.load_state_dict(model_data)

        # Send to CPU or GPU
        if device:
            model = model.to(device)

        return model, data

    @classmethod
    def load(cls, *args, **kwargs):
        return cls.from_file(*args, **kwargs)[0]

    def save(self, model_path, save_json=False, **data):
        """
        Save state dict to file.
        """
        model_path = os.path.expanduser(model_path)
        data['model'] = self.state_dict()
        if hasattr(self, 'model_kwargs'):
            data['kwargs'] = self.model_kwargs

            # Also save to JSON file for readability
            if save_json:
                with open(model_path + '.json', 'w') as f:
                    json.dump(self.model_kwargs, f, indent=2)

        torch.save(data, model_path)
