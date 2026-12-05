"""Traces for the dashboard: the digital twin, the whitened residual and the flags."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from tad.calibration import Calibration
from tad.signals import CHANNEL_NAMES, Run


@dataclass(frozen=True)
class Trace:
    twin: np.ndarray  # what the model expects, noise-free
    z: np.ndarray  # whitened residual in sigmas (0 while the twin settles)
    cusum: np.ndarray  # larger of the two CUSUM sums


def trace(run: Run, channel: str, calibration: Calibration, cusum_slack: float) -> Trace:
    """Replay one channel through the same arithmetic the streaming detector uses."""
    model = calibration.models[channel]
    y = run.values[:, CHANNEL_NAMES.index(channel)]
    n = len(y)
    twin, z, cusum = np.empty(n), np.zeros(n), np.zeros(n)
    x, r_prev, s_pos, s_neg = y[0], 0.0, 0.0, 0.0
    twin[0] = x
    for t in range(1, n):
        x = model.step(x, run.throttle[t])
        twin[t] = x
        r = y[t] - x
        if t > model.settle:
            z[t] = (r - model.phi * r_prev) / model.scale
        r_prev = r
        s_pos = max(0.0, s_pos + z[t] - cusum_slack)
        s_neg = max(0.0, s_neg - z[t] - cusum_slack)
        cusum[t] = max(s_pos, s_neg)
    return Trace(twin, z, cusum)
