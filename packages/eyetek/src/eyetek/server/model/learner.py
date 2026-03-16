# import numpy as np
# import os
import rich  # noqa: F401
import torch

from collections import namedtuple
from contextlib import ExitStack
from torch import nn, optim

from .utils import get_screen_intersect


StepResult = namedtuple('StepResult', [
    'step',
    'max_steps',
    'outputs',
    'targets',
    'loss',
    ])
EpochResult = namedtuple('EpochResult', [
    'epoch',
    'max_epochs',
    'train_results',
    'test_results',
    ])


def generic_epoch(
        model=None,
        optimizer=None,
        criterion=None,
        loader=None,
        train=False,
        max_steps=None,
        scheduler=None,
        device=None,
        **kwargs
        ):
    if not model:
        raise RuntimeError('model required')
    if not optimizer:
        raise RuntimeError('optimizer required')
    if not criterion:
        raise RuntimeError('criterion required')
    if not loader:
        raise RuntimeError('loader required')

    # Optionally limit the number of steps, otherwise exhaust the loader
    max_steps = len(loader) if max_steps is None else max_steps
    if len(loader) < max_steps:
        raise ValueError('Insufficient data')

    # Put model into appropriate mode
    if train:
        # Training mode
        model.train()
        optimizer.zero_grad()
    else:
        # Evaluation/ validation/ testing mode
        model.eval()

    # Enter different contexts dynamically with ExitStack
    with ExitStack() as stack:

        # Disable gradient tracking if not training
        if not train:
            stack.enter_context(torch.no_grad())

        # Iterate through mini-batches
        for step, data in zip(range(max_steps), loader):

            # Send batch data to device if provided
            assert isinstance(data, dict)
            if device:
                data = {k: v.to(device) for k, v in data.items()}

            # Pull out targets
            targets = data.pop('targets')

            # Forward pass
            outputs = model(**data)
            loss = criterion(
                outputs, targets, data=data, model=model, train=train)

            # Backward pass
            if train:
                loss.backward()
                optimizer.step()
                optimizer.zero_grad()
                if scheduler:
                    scheduler.step()

            # Yield loss
            outputs = {k: v.detach() for k, v in outputs.items()}
            yield StepResult(
                step=step,
                max_steps=max_steps,
                outputs=outputs,
                targets=targets,
                loss=loss.detach(),
                )


def generic_learn(
        model=None,
        max_epochs=None,
        optimizer=None,
        criterion=None,
        train_loader=None,
        test_loader=None,
        scheduler=None,
        **kwargs
        ):
    if not model:
        raise RuntimeError('model required')
    if max_epochs is None:
        raise RuntimeError('max_epochs required')

    # Prepare model
    device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
    model.to(device)
    model.train()

    # Iterate epochs
    for epoch in range(max_epochs):

        # Training
        train_results = None
        if train_loader:
            train_results = list(
                generic_epoch(
                    model=model,
                    optimizer=optimizer,
                    criterion=criterion,
                    loader=train_loader,
                    train=True,
                    scheduler=scheduler,
                    device=device,
                    ))

        # Validation
        test_results = None
        if test_loader:
            test_results = list(
                generic_epoch(
                    model=model,
                    optimizer=optimizer,
                    criterion=criterion,
                    loader=test_loader,
                    train=False,
                    scheduler=None,
                    device=device,
                    ))

        yield EpochResult(
            epoch=epoch,
            max_epochs=max_epochs,
            train_results=train_results,
            test_results=test_results,
            )


class BaseLearner:

    def __init__(
            self,
            max_epochs=None,
            criterion=None,
            callback=None,
            callback_step=None,
            ):
        super().__init__()
        self.max_epochs = max_epochs or 100
        self.criterion = criterion
        self.callback = callback
        self.callback_step = callback_step or 1

    def format_epoch_result(self, result, **kwargs):

        losses = [x.loss for x in result.train_results]
        train_loss = sum(losses) / len(losses)

        test_loss = 0
        if result.test_results:
            losses = [x.loss for x in result.test_results]
            test_loss = sum(losses) / len(losses)

        parts = [
            f'Epoch: {result.epoch + 1}/{result.max_epochs}',
            f'Loss: {train_loss:.3f} (train) {test_loss:.3f} (test)'
            ]

        stage = kwargs.get('stage')
        max_stages = kwargs.get('max_stages')
        if None not in (stage, max_stages):
            parts.insert(0, f'Stage: {stage + 1}/{max_stages}')

        return ', '.join(parts)

    def print_epoch_result(self, *args, **kwargs):
        print(self.format_epoch_result(*args, **kwargs), flush=True)

    def __call__(self, **kwargs):

        if self.callback is False:
            callback = None
        elif self.callback:
            callback = self.callback
        else:
            callback = self.print_epoch_result

        max_epochs = kwargs.get('max_epochs')

        kwargs['max_epochs'] = self.max_epochs if max_epochs is None else max_epochs  # noqa: E501
        kwargs['criterion'] = kwargs.get('criterion') or self.criterion

        for result in generic_learn(**kwargs):
            if callback and (result.epoch + 1) % self.callback_step == 0:
                callback(result, **kwargs)


class OneCycleLearner(BaseLearner):

    """
    OneCycleLR + Adam
    """

    def __init__(
            self,
            max_lr=0.01,
            div_factor=10,
            final_div_factor=1000,
            **kwargs
            ):
        super().__init__(**kwargs)
        self.max_lr = max_lr
        self.div_factor = div_factor
        self.final_div_factor = final_div_factor

    def format_epoch_result(self, result, **kwargs):
        s = super().format_epoch_result(result, **kwargs)
        lr = kwargs['optimizer'].param_groups[0]['lr']
        return ', '.join([s, f'LR: {lr:.8f}'])

    def __call__(self, **kwargs):

        model = kwargs['model']
        train_loader = kwargs['train_loader']

        optimizer = kwargs.setdefault(
            'optimizer', optim.Adam(model.parameters(), lr=self.max_lr))

        max_epochs = kwargs.setdefault('max_epochs', self.max_epochs)

        kwargs.setdefault(
            'scheduler', optim.lr_scheduler.OneCycleLR(
                optimizer,
                max_lr=self.max_lr,
                steps_per_epoch=len(train_loader),
                epochs=max_epochs,
                div_factor=self.div_factor,
                final_div_factor=self.final_div_factor,
                ))

        super().__call__(**kwargs)


class MultiStageLearner:

    def __init__(
            self,
            main_learner=None,
            post_learner=None,
            pre_learner=None,
            main_repeat=1,
            ):
        self.main_learner = main_learner
        self.post_learner = post_learner
        self.pre_learner = pre_learner
        self.main_repeat = main_repeat

    def __call__(self, **kwargs):

        kwargs['max_stages'] = sum([
            1 if self.pre_learner else 0,
            1 if self.post_learner else 0,
            max(self.main_repeat, 0) if self.main_learner else 0,
            ])
        stage = 0

        # Warmup round
        if self.pre_learner:
            self.pre_learner(stage=stage, **kwargs)
            stage += 1

        # Main training
        if self.main_learner:
            for i in range(self.main_repeat):
                self.main_learner(stage=stage, **kwargs)
                stage += 1

        # Finisher round
        if self.post_learner:
            self.post_learner(stage=stage, **kwargs)
            stage += 1


class AccLoss(nn.Module):

    def __init__(self, order=2, reduction='mean', ori_mode='eyes'):
        super().__init__()

        assert order in (1, 2)
        assert ori_mode in ('eyes', 'head')

        self.lossfunc = (
            nn.L1Loss(reduction=reduction)
            if order == 1 else
            nn.MSELoss(reduction=reduction))
        self.ori_mode = ori_mode

    def __call__(self, outputs, targets, **kwargs):

        # Output consists of position and orientation vectors
        pos = outputs['pos']
        ori_eyes = outputs['ori_eyes']
        ori_head = outputs['ori_head']
        ori = ori_eyes if self.ori_mode == 'eyes' else ori_head

        # Compute screen intersection given position and orientation
        coords = get_screen_intersect(pos, ori)

        # Targets are relative to upper left corner of the screen. This is
        # where we place the virtual camera pointing in the -z direction.
        # Consequently, by the right-hand rule, the horizontal and vertical
        # screen coordinates of the target must be in the negative x and y
        # directions.
        targets = -targets

        # Compute loss
        loss = self.lossfunc(targets, coords)

        return loss


class TargetWeightedAccLoss(AccLoss):

    def __init__(
            self,
            x_ord=2,
            y_ord=2,
            x_scale=10,
            y_scale=100,
            **kwargs
            ):
        self._reduce_final = kwargs.pop('reduction', None) != 'none'
        super().__init__(reduction='none', **kwargs)
        self.x_ord = x_ord
        self.y_ord = y_ord
        self.x_scale = x_scale
        self.y_scale = y_scale

    def __call__(self, outputs, targets, data={}, **kwargs):

        # Find per-sample squared error
        loss_arr = super().__call__(outputs, targets, **kwargs)

        if kwargs.get('train', False):

            # Compute distance of target from center of the physical screen
            screen_dims = data['screen_dims']
            screen_center = screen_dims / 2
            dists = (targets - screen_center).abs()

            # Convert to weights
            weights = dists / screen_center
            weights[:, 0] = self.x_scale * weights[:, 0] ** self.x_ord
            weights[:, 1] = self.y_scale * weights[:, 1] ** self.y_ord

            # Apply weights
            loss_arr = loss_arr * (1 + weights)

        if self._reduce_final:
            loss = loss_arr.sum() / loss_arr.numel()
        else:
            loss = loss_arr

        return loss


class CenterPenaltyLoss(AccLoss):

    def __init__(self, penalty=50, **kwargs):
        super().__init__(**kwargs)
        self.penalty = penalty

    def __call__(self, outputs, targets, data={}, **kwargs):

        # Output consists of position and orientation vectors
        pos = outputs['pos']
        ori_eyes = outputs['ori_eyes']
        ori_head = outputs['ori_head']
        ori = ori_eyes if self.ori_mode == 'eyes' else ori_head

        # Compute screen intersection given position and orientation
        coords = get_screen_intersect(pos, ori)

        # Targets are relative to upper left corner of the screen. This is
        # where we place the virtual camera pointing in the -z direction.
        # Consequently, by the right-hand rule, the horizontal and vertical
        # screen coordinates of the target must be in the negative x and y
        # directions.
        targets = -targets

        # Compute loss
        loss = self.lossfunc(targets, coords)

        if kwargs.get('train', False):

            # Compute distance of target from center of the physical screen
            screen_dims = data['screen_dims']
            screen_center = screen_dims / 2

            dist = torch.mean((coords + screen_center).abs() / screen_center)
            penalty = -self.penalty * dist

            return loss + penalty

        else:
            return loss
