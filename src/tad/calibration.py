"""Calibration: what "normal" looks like, learned from clean runs.

Each channel gets a small *digital twin*: a first-order lag driven by the commanded throttle u,

    x[t] = x[t-1] + (base + gain * u[t] - x[t-1]) / tau

and the residual r = y - x is what is left of the measurement once ramps, setpoint steps and
sensor lag are explained. The residual still carries AR(1) measurement noise, so it is whitened:

    z[t] = (r[t] - phi * r[t-1]) / scale

`scale` is a robust (MAD) standard deviation, so a few bad samples in the calibration data do not
inflate it. Anything that makes z large or biased is suspicious.

The twin is open loop: it never looks at past measurements, so a drift or a level shift in a sensor
cannot be absorbed by the model.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy.signal import lfilter

from tad.signals import CHANNEL_NAMES, Run

MAD_TO_SIGMA = 1.4826
TAU_GRID = np.arange(1.0, 40.01, 0.25)


@dataclass(frozen=True)
class ChannelModel:
    base: float
    gain: float
    tau: float  # lag, in samples
    phi: float  # AR(1) coefficient of the residual
    scale: float  # robust sigma of the whitened residual on clean data

    @property
    def settle(self) -> int:
        """Samples the twin needs after a cold start before its output can be trusted."""
        return math.ceil(5 * self.tau)

    def step(self, x: float, u: float) -> float:
        """Advance the twin by one sample."""
        return x + (self.base + self.gain * u - x) / self.tau


@dataclass(frozen=True)
class Calibration:
    models: dict[str, ChannelModel]

    def to_json(self) -> str:
        body = {name: vars(m) for name, m in self.models.items()}
        return json.dumps(body, indent=2)

    @classmethod
    def from_json(cls, text: str) -> Calibration:
        raw = json.loads(text)
        return cls({name: ChannelModel(**raw[name]) for name in CHANNEL_NAMES})

    def save(self, path: str | Path) -> None:
        Path(path).write_text(self.to_json() + "\n")

    @classmethod
    def load(cls, path: str | Path) -> Calibration:
        return cls.from_json(Path(path).read_text())


def lagged(u: np.ndarray, tau: float) -> np.ndarray:
    """First-order lag of `u` with unit DC gain, starting at equilibrium."""
    return u[0] + lfilter([1.0 / tau], [1.0, -(1.0 - 1.0 / tau)], u - u[0])


def _mad_sigma(x: np.ndarray) -> float:
    return MAD_TO_SIGMA * float(np.median(np.abs(x - np.median(x))))


def fit_calibration(clean_runs: list[Run]) -> Calibration:
    """Fit one twin per channel on runs that contain no anomalies."""
    if not clean_runs:
        raise ValueError("need at least one run")
    if any(run.anomalies for run in clean_runs):
        raise ValueError("calibration runs must be clean")
    models: dict[str, ChannelModel] = {}
    for j, name in enumerate(CHANNEL_NAMES):
        y = np.concatenate([run.values[:, j] for run in clean_runs])
        best = None
        for tau in TAU_GRID:
            f = np.concatenate([lagged(run.throttle, tau) for run in clean_runs])
            design = np.column_stack([np.ones_like(f), f])
            (base, gain), *_ = np.linalg.lstsq(design, y, rcond=None)
            sse = float(np.sum((y - design @ np.array([base, gain])) ** 2))
            if best is None or sse < best[0]:
                best = (sse, float(tau), float(base), float(gain))
        _, tau, base, gain = best
        num = den = 0.0
        whitened = []
        # Each run is a slightly different unit (offset, gain, lag). Those differences stay in the
        # residual and raise the fitted autocorrelation, which makes the whitening conservative:
        # slow, small deviations are absorbed instead of raising false alarms.
        residuals = []
        for run in clean_runs:
            residuals.append(run.values[:, j] - (base + gain * lagged(run.throttle, tau)))
        for r in residuals:
            num += float(r[1:] @ r[:-1])
            den += float(r[:-1] @ r[:-1])
        phi = num / den
        for r in residuals:
            whitened.append(r[1:] - phi * r[:-1])
        scale = _mad_sigma(np.concatenate(whitened))
        models[name] = ChannelModel(base, gain, tau, float(phi), scale)
    return Calibration(models)
