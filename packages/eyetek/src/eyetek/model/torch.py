import json
import os
import rich
import torch
import torch.nn as nn

from contextlib import ExitStack
from torch import optim
from typing import NamedTuple

from ..device import get_device


class StepResult(NamedTuple):
    step: int
    max_steps: int
    loss: float | int
    outputs: dict
    metrics: dict


class EpochResult(NamedTuple):
    epoch: int
    max_epochs: int
    train_results: list[StepResult] | None
    test_results: list[StepResult] | None


class SaveMixin:
    """
    For saving and loading PyTorch models to/from file.
    """

    @classmethod
    def load(cls, model_path, *args, device=None, **kwargs):
        """
        Create a new instance from a state dict loaded from file.
        Also return any additional data from file.
        """

        # Load torch file
        data = torch.load(model_path, map_location=device, weights_only=True)
        model_data = data.pop("model", {})
        model_kwargs = data.pop("kwargs", {})

        # Update kwargs with in-code overrides
        model_kwargs.update(kwargs)

        # Instantiate model
        model = cls(*args, **model_kwargs)
        model.load_state_dict(model_data)

        # Send to CPU or GPU
        if device:
            model = model.to(device)

        return model, data

    def save(self, model_path, save_json=False, **data):
        """
        Save state dict to file.
        """
        model_path = os.path.expanduser(model_path)
        data["model"] = self.state_dict()
        if hasattr(self, "model_kwargs"):
            data["kwargs"] = self.model_kwargs

            # Also save to JSON file for readability
            if save_json:
                kwargs_path = model_path
                if kwargs_path.endswith(".pt"):
                    kwargs_path = kwargs_path[:-3]
                kwargs_path += ".kwargs.json"
                with open(kwargs_path, "w") as f:
                    json.dump(self.model_kwargs, f, indent=2)

        torch.save(data, model_path)


def generic_epoch(
    model=None,
    optimizer=None,
    criterion=None,
    loader=None,
    train=False,
    max_steps=None,
    scheduler=None,
    metrics=None,
    device=None,
    **kwargs,
):
    if not model:
        raise RuntimeError("model required")
    if train and not optimizer:
        raise RuntimeError("optimizer required")
    if not criterion:
        raise RuntimeError("criterion required")
    if not loader:
        raise RuntimeError("loader required")

    # Optionally limit the number of steps, otherwise exhaust the loader
    max_steps = len(loader) if max_steps is None else max_steps
    if len(loader) < max_steps:
        raise ValueError("Insufficient data")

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

            # Track the current learning rate for display purposes
            current_lr = scheduler.get_last_lr()[0] if scheduler else None

            # A cache to enable the passing of expensive sub-computations
            # from loss function to metrics function
            cache = {}

            # Forward pass
            outputs = model(**data)
            loss = criterion(
                outputs, data=data, model=model, train=train, cache=cache
            )

            # Backward pass
            if train:
                loss.backward()
                optimizer.step()
                optimizer.zero_grad()
                if scheduler:
                    scheduler.step()

            # Detach loss and other outputs
            loss = loss.detach()
            outputs = {k: v.detach() for k, v in outputs.items()}
            cache = {k: v.detach() for k, v in cache.items()}

            # Compute additional metrics
            metrics_result = {}
            if metrics:
                metrics_result = metrics(
                    outputs, data=data, model=model, train=train, cache=cache
                )
                assert isinstance(metrics_result, dict)
            if current_lr is not None:
                metrics_result["lr"] = current_lr

            # Yield loss
            yield StepResult(
                step=step,
                max_steps=max_steps,
                loss=loss,
                outputs=outputs,
                metrics=metrics_result,
            )


def quick_eval(model, loader):
    """
    Use model to evaluate all rows from the loader and return results.
    """

    # Set model to evaluation mode
    model.eval()
    device = next(model.parameters()).device

    # Evaluate all batches
    batch_results = []
    for data in loader:
        assert isinstance(data, dict)
        data = {k: v.to(device) for k, v in data.items()}
        out = model(**data)
        out = {k: v.detach() for k, v in out.items()}
        batch_results.append(out)

    # Concat tensors from different batches along batch dim
    results = {}
    if batch_results:
        results = {k: [] for k in batch_results[0].keys()}
        for batch in batch_results:
            for k, arr in batch.items():
                results[k].append(arr)
        for k, group in list(results.items()):
            results[k] = torch.cat(group, 0)

    return results


def generic_learn(
    model=None,
    max_epochs=None,
    optimizer=None,
    criterion=None,
    train_loader=None,
    test_loader=None,
    scheduler=None,
    metrics=None,
    callback=None,
    **kwargs,
):
    if not model:
        raise RuntimeError("model required")
    if max_epochs is None:
        raise RuntimeError("max_epochs required")

    # Prepare model
    device = get_device()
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
                    metrics=metrics,
                    train=True,
                    scheduler=scheduler,
                    device=device,
                )
            )

        # Validation
        test_results = None
        if test_loader:
            test_results = list(
                generic_epoch(
                    model=model,
                    optimizer=optimizer,
                    criterion=criterion,
                    loader=test_loader,
                    metrics=metrics,
                    train=False,
                    scheduler=None,
                    device=device,
                )
            )

        # Final results for epoch
        epoch_result = EpochResult(
            epoch=epoch,
            max_epochs=max_epochs,
            train_results=train_results,
            test_results=test_results,
        )

        # Print progress
        if callback:
            callback(epoch_result, model=model)

        yield epoch_result


class BaseCallback:
    def __init__(self, save_hook=None, **kwargs):
        self.save_hook = save_hook

    def __call__(self, result, model=None, **kwargs):
        if model and self.save_hook:
            # For saving model mid-training
            self.save_hook(model, result)


class DefaultCallback(BaseCallback):
    def __init__(self, step=None, **kwargs):
        super().__init__(**kwargs)
        self.step = step or 1

    def __call__(self, result, **kwargs):
        if (result.epoch + 1) % self.step == 0:
            self.print_epoch_result(result, **kwargs)
        super().__call__(result, **kwargs)

    def print_epoch_result(self, result, **kwargs):
        parts = self.format_epoch_result(result, **kwargs)
        rich.print(", ".join(parts), flush=True)

    def get_mean_loss(self, results):
        return torch.tensor([x.loss for x in results]).mean()

    def wrap_bold(self, s):
        return f"[bold]{s}[/bold]"

    def wrap_red_green(self, x, fmt, red=None):
        if red is None:
            red = x < 0
        s = f"[red]{fmt}[/red]" if red else f"[green]{fmt}[/green]"
        return s % x

    def format_epoch_result(self, result, **kwargs):

        train_loss = self.get_mean_loss(result.train_results)
        test_loss = 0
        if result.test_results:
            test_loss = self.get_mean_loss(result.test_results)
        b = self.wrap_bold
        z = self.wrap_red_green
        parts = [
            f"{b('Epoch')}: {result.epoch + 1}/{result.max_epochs}",
            f"{b('Loss')}: T={z(train_loss, '%.3f')} V={z(test_loss, '%.3f')}",
        ]
        return parts


class BaseLearner:
    def __init__(
        self,
        max_epochs=None,
        criterion=None,
    ):
        super().__init__()
        self.max_epochs = max_epochs or 100
        self.criterion = criterion

    def __call__(self, **kwargs):

        callback = kwargs.get("callback", None)
        if callback is False:
            pass
        elif not callback:
            kwargs["callback"] = DefaultCallback()

        kwargs.setdefault("max_epochs", self.max_epochs)
        kwargs.setdefault("criterion", self.criterion)

        # Iterate over epochs. Note that each result object may include large
        # matrices, either in memory or on the GPU. By default we discard
        # them to free memory. Custom learners can do otherwise if needed.
        for _ in generic_learn(**kwargs):
            pass


class OneCycleLearner(BaseLearner):
    """
    OneCycleLR + Adam
    """

    def __init__(
        self, max_lr=0.01, div_factor=10, final_div_factor=1000, **kwargs
    ):
        super().__init__(**kwargs)
        self.max_lr = max_lr
        self.div_factor = div_factor
        self.final_div_factor = final_div_factor

    def __call__(self, **kwargs):

        model = kwargs["model"]
        train_loader = kwargs["train_loader"]

        optimizer = kwargs.setdefault(
            "optimizer", optim.Adam(model.parameters(), lr=self.max_lr)
        )

        max_epochs = kwargs.setdefault("max_epochs", self.max_epochs)
        kwargs.setdefault(
            "scheduler",
            optim.lr_scheduler.OneCycleLR(
                optimizer,
                max_lr=self.max_lr,
                steps_per_epoch=len(train_loader),
                epochs=max_epochs,
                div_factor=self.div_factor,
                final_div_factor=self.final_div_factor,
            ),
        )

        super().__call__(**kwargs)


def freeze_params(mod):
    if isinstance(mod, torch.nn.Parameter):
        mod.requires_grad = False
    else:
        for param in mod.parameters():
            param.requires_grad = False


def unfreeze_params(mod):
    if isinstance(mod, torch.nn.Parameter):
        mod.requires_grad = True
    else:
        for param in mod.parameters():
            param.requires_grad = True


def change_model_class(model_path, model_cls, target_cls):
    """
    Attempt to convert a model of a given class into one of a target class.
    """

    # Load base model onto CPU
    base_model = model_cls.load(model_path, device=torch.device("cpu"))
    base_kwargs = base_model.model_kwargs

    # Instantiate target model and transfer weights
    model = target_cls(**base_kwargs)
    model.load_state_dict(base_model.state_dict())

    return model


class TensorMap:
    """
    Wrapper around a uint8 (bytes) tensor to facilitate easier index mapping.
    """

    def __init__(self, tensor):
        assert tensor.ndim == 2
        assert tensor.dtype == torch.uint8
        self.tensor = tensor

    def _matches(self, value):
        assert isinstance(value, bytes)
        assert self.tensor.shape[1] == len(value)
        t = torch.frombuffer(bytearray(value), dtype=torch.uint8)
        t = t.to(self.tensor.device)
        return torch.all(self.tensor == t, 1)

    def find(self, value):
        """
        Return first row index in bytes tensor matching the given value.
        """
        matches = torch.nonzero(self._matches(value))
        if len(matches) == 0:
            raise ValueError("Item not found")
        return int(matches[0, 0])

    def contains(self, value):
        """Whether a row holds the value."""
        return bool(torch.any(self._matches(value)))

    def find_empty(self):
        """
        Return first empty row index in bytes tensor.
        """
        empty = torch.nonzero(torch.all(self.tensor == 0, 1))
        if len(empty) == 0:
            raise ValueError("No empty rows found")
        return int(empty[0, 0])

    def set(self, i, value):
        """
        Set value to index.
        """
        assert isinstance(value, bytes)
        assert self.tensor.shape[1] == len(value)
        arr = list(value)  # convert to list of ints
        t = torch.tensor(arr, dtype=torch.uint8)
        self.tensor[i] = t

    def register(self, value):
        """
        Return the value's index if it exists, otherwise assign it
        to an empty slot.
        """
        try:
            i = self.find(value)
        except ValueError:
            i = self.find_empty()
            self.set(i, value)
        assert self.find(value) == i
        return i


class SoftClamp(nn.Module):
    def __init__(self, min_, max_, temp=1):
        super().__init__()
        assert min_ <= max_
        self.register_buffer("a", max_ - min_)
        self.register_buffer("b", min_)

        # Optional temperature to facilitate slower or faster learning.
        # Larger temps will flatten the sigmoid, slowing down learning.
        assert temp > 0
        self.register_buffer("temp", temp)

    def forward(self, x):
        return torch.sigmoid(x / self.temp) * self.a + self.b
