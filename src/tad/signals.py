"""Synthetic test-bench telemetry with labelled anomalies.

A bench is driven by a commanded throttle. Five sensors follow the throttle through a first-order
lag and carry correlated measurement noise. Anomalies are injected into the *measured* signal and
returned as labels, so every detector can be scored against ground truth.

Everything is generated from a seed: the same seed gives the same run.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

SAMPLE_RATE_HZ = 10.0
ANOMALY_KINDS = ("spike", "level_shift", "drift", "stuck", "noise_burst")


@dataclass(frozen=True)
class ChannelSpec:
    name: str
    unit: str
    base: float  # value at zero throttle
    gain: float  # change at full throttle
    sigma: float  # standard deviation of the measurement noise
    tau: float  # sensor and plant lag, in samples


CHANNELS: tuple[ChannelSpec, ...] = (
    ChannelSpec("chamber_pressure", "bar", base=1.0, gain=30.0, sigma=0.30, tau=4.0),
    ChannelSpec("tank_pressure", "bar", base=40.0, gain=-6.0, sigma=0.20, tau=12.0),
    ChannelSpec("feed_temperature", "K", base=290.0, gain=-25.0, sigma=0.80, tau=15.0),
    ChannelSpec("vibration", "g", base=0.2, gain=2.0, sigma=0.08, tau=3.0),
    ChannelSpec("flow_rate", "kg/s", base=0.0, gain=5.0, sigma=0.05, tau=5.0),
)
CHANNEL_NAMES: tuple[str, ...] = tuple(c.name for c in CHANNELS)
NOISE_PHI = 0.5  # AR(1) coefficient of the measurement noise
WARMUP = 300  # no anomaly starts before this sample

# Duration and magnitude ranges per kind (magnitude is in units of the channel's sigma).
_RANGES: dict[str, tuple[tuple[int, int], tuple[float, float]]] = {
    "spike": ((1, 3), (5.0, 10.0)),
    "level_shift": ((150, 300), (2.5, 6.0)),
    "drift": ((250, 500), (3.0, 8.0)),
    "stuck": ((60, 200), (0.0, 0.0)),
    "noise_burst": ((40, 120), (2.0, 4.5)),
}


@dataclass(frozen=True)
class Anomaly:
    """A labelled anomaly on one channel, over samples [start, end)."""

    kind: str
    channel: str
    start: int
    end: int
    magnitude: float = 0.0  # in sigma of the channel
    sign: int = 1

    def __post_init__(self) -> None:
        if self.kind not in ANOMALY_KINDS:
            raise ValueError(f"unknown anomaly kind: {self.kind}")
        if self.channel not in CHANNEL_NAMES:
            raise ValueError(f"unknown channel: {self.channel}")
        if not 0 <= self.start < self.end:
            raise ValueError("anomaly needs 0 <= start < end")


@dataclass(frozen=True)
class Run:
    seed: int
    throttle: np.ndarray  # (n,)
    clean: np.ndarray  # (n, channels), measured, no anomalies
    values: np.ndarray  # (n, channels), measured, with anomalies
    anomalies: tuple[Anomaly, ...]

    @property
    def n(self) -> int:
        return len(self.throttle)


def throttle_profile(n: int) -> np.ndarray:
    """A test burn: idle, ramp up, hold, a legitimate step down and up, ramp down, idle."""
    u = np.full(n, 0.1)

    def at(fraction: float) -> int:
        return int(round(fraction * n))

    u[at(0.16) : at(0.45)] = 1.0
    u[at(0.08) : at(0.16)] = np.linspace(0.1, 1.0, at(0.16) - at(0.08))
    u[at(0.45) : at(0.65)] = 0.6
    u[at(0.65) : at(0.85)] = 1.0
    u[at(0.85) : at(0.92)] = np.linspace(1.0, 0.1, at(0.92) - at(0.85))
    return u


def _ar_noise(rng: np.random.Generator, n: int, sigma: float) -> np.ndarray:
    """AR(1) noise with marginal standard deviation `sigma`."""
    innovation = rng.normal(0.0, sigma * np.sqrt(1 - NOISE_PHI**2), n)
    noise = np.empty(n)
    noise[0] = rng.normal(0.0, sigma)
    for i in range(1, n):
        noise[i] = NOISE_PHI * noise[i - 1] + innovation[i]
    return noise


UNIT_GAIN_SD = 0.006  # unit-to-unit spread of the sensor gain (relative)
UNIT_TAU_SPREAD = 0.10  # unit-to-unit spread of the lag (relative, uniform)
UNIT_OFFSET_SD = 0.3  # unit-to-unit sensor offset, in sigmas


def clean_measurements(seed: int, n: int) -> tuple[np.ndarray, np.ndarray]:
    """Return the throttle command and the measured channels without anomalies.

    Every run is a slightly different unit: gain, lag and offset vary a little from run to run,
    so a detector calibrated on other runs is never an exact model of the one it is watching.
    """
    rng = np.random.default_rng(seed)
    u = throttle_profile(n)
    out = np.empty((n, len(CHANNELS)))
    for j, spec in enumerate(CHANNELS):
        gain = spec.gain * rng.normal(1.0, UNIT_GAIN_SD)
        tau = spec.tau * rng.uniform(1 - UNIT_TAU_SPREAD, 1 + UNIT_TAU_SPREAD)
        offset = rng.normal(0.0, UNIT_OFFSET_SD * spec.sigma)
        state = spec.base + gain * u[0]
        plant = np.empty(n)
        for i in range(n):
            state += (spec.base + gain * u[i] - state) / tau
            plant[i] = state + offset
        out[:, j] = plant + _ar_noise(rng, n, spec.sigma)
    return u, out


def random_anomalies(
    seed: int, n: int, count: int = 8, kinds: tuple[str, ...] = ANOMALY_KINDS
) -> tuple[Anomaly, ...]:
    """Place `count` non-overlapping anomalies, cycling through `kinds` so each appears."""
    rng = np.random.default_rng(seed + 10_000)
    order = [kinds[i % len(kinds)] for i in range(count)]
    rng.shuffle(order)
    gap = 200
    placed: list[Anomaly] = []
    cursor = WARMUP
    slots = []
    for kind in order:
        (dmin, dmax), (mmin, mmax) = _RANGES[kind]
        duration = int(rng.integers(dmin, dmax + 1))
        slots.append((kind, duration, float(rng.uniform(mmin, mmax)) if mmax else 0.0))
    needed = sum(d for _, d, _ in slots) + gap * len(slots)
    free = n - WARMUP - needed
    if free < 0:
        raise ValueError("run too short for the requested anomalies")
    cuts = np.sort(rng.integers(0, free + 1, len(slots)))
    previous = 0
    for (kind, duration, magnitude), cut in zip(slots, cuts, strict=True):
        cursor += int(cut - previous) + gap
        previous = int(cut)
        channel = CHANNEL_NAMES[int(rng.integers(0, len(CHANNEL_NAMES)))]
        sign = int(rng.choice([-1, 1]))
        placed.append(Anomaly(kind, channel, cursor, cursor + duration, magnitude, sign))
        cursor += duration
    return tuple(placed)


def apply_anomalies(clean: np.ndarray, anomalies: tuple[Anomaly, ...], seed: int) -> np.ndarray:
    """Return a copy of `clean` with the anomalies injected."""
    rng = np.random.default_rng(seed + 20_000)
    values = clean.copy()
    n = len(values)
    for a in anomalies:
        j = CHANNEL_NAMES.index(a.channel)
        sigma = CHANNELS[j].sigma
        start, end = a.start, min(a.end, n)
        if start >= n:
            continue
        length = end - start
        if a.kind in ("spike", "level_shift"):
            values[start:end, j] += a.sign * a.magnitude * sigma
        elif a.kind == "drift":
            values[start:end, j] += a.sign * a.magnitude * sigma * np.linspace(0, 1, length)
        elif a.kind == "stuck":
            frozen = values[start - 1, j] if start > 0 else values[start, j]
            values[start:end, j] = frozen + rng.normal(0.0, 0.01 * sigma, length)
        elif a.kind == "noise_burst":
            values[start:end, j] += rng.normal(0.0, a.magnitude * sigma, length)
    return values


def generate_run(
    seed: int,
    n: int = 4000,
    anomalies: tuple[Anomaly, ...] | None = None,
    count: int = 8,
) -> Run:
    """One bench run. Pass `anomalies=()` for a clean run or your own list to inject."""
    u, clean = clean_measurements(seed, n)
    labels = random_anomalies(seed, n, count) if anomalies is None else anomalies
    return Run(seed, u, clean, apply_anomalies(clean, labels, seed), tuple(labels))
