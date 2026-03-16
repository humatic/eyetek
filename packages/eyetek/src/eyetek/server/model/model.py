import matplotlib.pyplot as plt
import numpy as np
import os
import rich  # noqa: F401
import torch
import sys

from copy import deepcopy
from os.path import dirname
from torch import nn

from ..utils import get_asset_path
from .camera import Camera
from .data import Database
from .learner import AccLoss, OneCycleLearner
from .preproc import head_unit_normal
from .utils import SaveMixin, freeze_params


# Add sandboxed models to python path.
# TODO: this is messy, but expedient. Replace with better system.
PROJECT_DIR = dirname(dirname(dirname(dirname(dirname(__file__)))))
SANDBOX_MODELS_DIR = os.path.join(PROJECT_DIR, 'sandbox', 'models_v3')
if SANDBOX_MODELS_DIR not in sys.path:
    sys.path.insert(0, SANDBOX_MODELS_DIR)

# Import sandboxed model
from model_03 import (
    Model3 as Model,
    ModelDataManager3 as ModelDataManager,
    AccLoss,
    )


# Exact midpoint between the two eye centers of the canonical face.
#   468: -3.18175 2.635786 3.826339 (right eye)
#   473: 3.181751 2.635786 3.826339 (left eye)
EYE_CENTER = [0, 2.635786, 3.826339]


BOTH_EYES = 0
LEFT_EYE_ONLY = 1
RIGHT_EYE_ONLY = 2


def load_model(
        path=None,
        model_cls=None,
        device=None,
        model_args=None,
        model_kwargs=None,
        return_data=False,
        ):
    """
    Convenience method to load a model from file in a variety of contexts.
    """

    # Use base model if none provided
    path = path if path else get_asset_path('base.pt')

    # Use default model class if none provided
    model_cls = model_cls or Model

    # Validate device (use GPU if available)
    if not device:
        device = 'cuda' if torch.cuda.is_available() else 'cpu'
    if isinstance(device, str):
        assert device in ('cpu', 'cuda')
        device = torch.device(device)

    # Load model from file
    args = model_args or []
    kwargs = model_kwargs or {}
    model, data = model_cls.from_file(path, *args, device=device, **kwargs)
    model.eval()

    # Optionally include extra data
    if return_data:
        return model, data

    return model


def evaluate_target_error(model, db):

    device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')

    model.eval()
    model.to(device)

    loader = db.load(10000, split=None)

    criterion = AccLoss(reduction='none')

    targ_arr = []
    loss_arr = []

    for data in loader:

        # Send batch data to device if provided
        assert isinstance(data, dict)
        data = {k: v.to(device) for k, v in data.items()}

        # Pull out targets
        targets = data.pop('targets')
        targ_arr.append(targets)

        # Forward pass
        outputs = model(**data)

        # Compute error
        loss = criterion(outputs, targets, data=data)
        loss_arr.append(loss.detach())

    targets = torch.concat(targ_arr, 0)
    errors = torch.concat(loss_arr, 0)

    return targets, errors


def plot_errors(targets, errors):

    targets = targets.cpu().numpy()
    errors = errors.cpu().numpy()

    # Calculate the mean x and y errors per bin
    bins = 8
    sum_x_error, _, _ = np.histogram2d(
        targets[:, 0], targets[:, 1], bins=bins, weights=errors[:, 0])
    sum_y_error, _, _ = np.histogram2d(
        targets[:, 0], targets[:, 1], bins=bins, weights=errors[:, 1])
    counts, xedges, yedges = np.histogram2d(
        targets[:, 0], targets[:, 1], bins=bins)

    # Avoid division by zero by masking bins with no data
    mean_x_error = np.divide(
        sum_x_error, counts,
        out=np.zeros_like(sum_x_error),
        where=counts > 0)
    mean_y_error = np.divide(
        sum_y_error, counts,
        out=np.zeros_like(sum_y_error),
        where=counts > 0)

    # Plot the heatmaps
    fig, axes = plt.subplots(1, 2, figsize=(12, 6))

    # Heatmap for x error
    c1 = axes[0].imshow(
        mean_x_error.T, origin='lower', cmap='viridis',
        extent=[xedges[0], xedges[-1], yedges[0], yedges[-1]])
    axes[0].set_title('X Error Heatmap')
    axes[0].set_xlabel('X Target Coordinate')
    axes[0].set_ylabel('Y Target Coordinate')
    fig.colorbar(c1, ax=axes[0], label='Mean X Error')

    # Heatmap for y error
    c2 = axes[1].imshow(
        mean_y_error.T, origin='lower', cmap='magma',
        extent=[xedges[0], xedges[-1], yedges[0], yedges[-1]])
    axes[1].set_title('Y Error Heatmap')
    axes[1].set_xlabel('X Target Coordinate')
    axes[1].set_ylabel('Y Target Coordinate')
    fig.colorbar(c2, ax=axes[1], label='Mean Y Error')

    plt.tight_layout()
    plt.show()


def train(data_dir):

    db = Database(data_dir)
    train_loader, test_loader = db.load(1000)
    # train_loader = db.load(200, split=None)
    cameras, camera_specs = db.get_cameras()
    model = Model(
        cameras=cameras,
        camera_specs=camera_specs,
        use_prob_weights=False,
        head_normal=False,
        eye_activ=False,
        adjust_linear=False,
        adjust_requires_grad=True,
        # head_ori_offset=[0, -0.25],
        which_eye=BOTH_EYES,
        # which_eye=LEFT_EYE_ONLY,
        # which_eye=RIGHT_EYE_ONLY,
        )
    criterion = AccLoss(order=1)
    learner = OneCycleLearner(
        max_epochs=50,
        max_lr=0.1,
        )
    # criterion = AccLoss(order=2)
    # learner = OneCycleLearner(
    #     max_epochs=100,
    #     max_lr=0.2,
    #     )
    learner(
        model=model,
        train_loader=train_loader,
        test_loader=test_loader,
        criterion=criterion,
        )

    return model


if __name__ == '__main__':

    data_dir = '/home/rtaylor/Transient/20240701 - PRC/Workspace/out_v2'
    model = train(data_dir)
    model_path = '/home/rtaylor/Desktop/model.pt'
    model.save(model_path)

    # print(model.adjust.scale)
    # print(model.adjust.bias)

    # db = Database(data_dir)
    # targets, errors = evaluate_target_error(model, db)
    # plot_errors(targets, errors)
