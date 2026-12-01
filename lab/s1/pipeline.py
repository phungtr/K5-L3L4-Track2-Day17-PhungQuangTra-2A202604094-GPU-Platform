"""Section 1 · the pipeline you optimise.

This file trains ResNet-18 for one epoch on 10k parcel-sized images and then
serves batched predictions. It is correct, and it is slow ON PURPOSE in
several places. Do not guess which: profile first (`python run.py s1 profile`),
name the bottleneck, change ONE thing, re-measure (`python run.py s1 bench --tag ...`).

Contract with the frozen benchmark (lab/s1/bench.py) — keep these names:
    build_model() -> nn.Module
    make_optimizer(model) -> torch.optim.Optimizer
    train_loader() / infer_loader() -> iterable of (x, y)   x: uint8 or float, any layout
    train_one_epoch(model, opt, loader, device) -> list[float]  (per-step losses)
    prepare_for_inference(model, device) -> nn.Module
    infer_step(model, x_on_device) -> logits   (x already moved by the bench)
"""
from __future__ import annotations

import numpy as np
import torch
import torch.nn.functional as F
import torchvision

from lab.common import DATA

IMAGE_SIZE = 64          # the camera crop size used at the sorting station
BATCH_SIZE = 64
INFER_BATCH = 256
NUM_WORKERS = 0
MEAN, STD = (0.491, 0.482, 0.447), (0.247, 0.243, 0.262)

_NORM_CACHE: dict[tuple[torch.device, torch.dtype], tuple[torch.Tensor, torch.Tensor]] = {}


def _norm_stats(device: torch.device, dtype: torch.dtype):
    key = (device, dtype)
    if key not in _NORM_CACHE:
        mean = torch.tensor(MEAN, device=device, dtype=dtype).view(1, 3, 1, 1)
        std = torch.tensor(STD, device=device, dtype=dtype).view(1, 3, 1, 1)
        _NORM_CACHE[key] = (mean, std)
    return _NORM_CACHE[key]


def _preprocess(x: torch.Tensor) -> torch.Tensor:
    if x.dtype == torch.uint8:
        x = x.float().div_(255.0)
    if x.shape[-2:] != (IMAGE_SIZE, IMAGE_SIZE):
        x = F.interpolate(x, size=(IMAGE_SIZE, IMAGE_SIZE), mode="bilinear", align_corners=False)
    mean, std = _norm_stats(x.device, x.dtype)
    return x.sub_(mean).div_(std)


class ParcelImages(torch.utils.data.Dataset):
    def __init__(self, split: str):
        d = np.load(DATA / "cifar10k.npz")
        self.x = torch.from_numpy(d[f"x_{split}"]).permute(0, 3, 1, 2).contiguous()
        self.y = torch.from_numpy(d[f"y_{split}"]).long()

    def __len__(self):
        return len(self.y)

    def __getitem__(self, i):
        return self.x[i], self.y[i]


def _make_loader(split: str, batch_size: int, shuffle: bool):
    ds = ParcelImages(split)
    base = torch.utils.data.RandomSampler(ds) if shuffle else torch.utils.data.SequentialSampler(ds)
    sampler = torch.utils.data.BatchSampler(base, batch_size=batch_size, drop_last=False)
    return torch.utils.data.DataLoader(
        ds,
        batch_size=None,
        sampler=sampler,
        num_workers=NUM_WORKERS,
        pin_memory=torch.cuda.is_available(),
    )


def build_model() -> torch.nn.Module:
    return torchvision.models.resnet18(num_classes=10).to(memory_format=torch.channels_last)


def make_optimizer(model):
    return torch.optim.SGD(model.parameters(), lr=0.05, momentum=0.9, weight_decay=5e-4)


def train_loader():
    return _make_loader("train", BATCH_SIZE, shuffle=True)


def infer_loader():
    return _make_loader("test", INFER_BATCH, shuffle=False)


def train_one_epoch(model, opt, loader, device) -> list[float]:
    model.train()
    use_amp = device.type == "cuda"
    scaler = torch.amp.GradScaler("cuda", enabled=use_amp)
    losses_t = []
    for step, (x, y) in enumerate(loader):
        x = _preprocess(x.to(device, non_blocking=True)).to(memory_format=torch.channels_last)
        y = y.to(device, non_blocking=True)
        opt.zero_grad(set_to_none=True)
        with torch.amp.autocast("cuda", dtype=torch.float16, enabled=use_amp):
            loss = F.cross_entropy(model(x), y)
        scaler.scale(loss).backward()
        scaler.step(opt)
        scaler.update()
        losses_t.append(loss.detach())
        if step % 100 == 0:
            recent = torch.stack(losses_t[-100:]).mean().item()
            print(f"  step {step:4d}  loss {recent:.3f}")
    return torch.stack(losses_t).cpu().tolist()


def prepare_for_inference(model, device):
    model = model.to(device, memory_format=torch.channels_last).eval()
    return model.half() if device.type == "cuda" else model


@torch.no_grad()
def infer_step(model, x):
    x = _preprocess(x)
    if x.device.type == "cuda":
        x = x.half()
    return model(x.to(memory_format=torch.channels_last))