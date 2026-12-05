"""Score detected events against the labelled anomalies of a run.

Event-level matching: a labelled anomaly is *detected* if at least one event on the same channel
overlaps its window, widened by a tolerance (events can start a little early because of the
detector's own memory, and end a little late because the anomaly's effect fades). An event is a
*true positive* if it overlaps some labelled anomaly on its channel, otherwise a false alarm.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from tad.calibration import Calibration
from tad.detectors import Event, Params, detect_run
from tad.frames import frames_from_run
from tad.signals import ANOMALY_KINDS, CHANNEL_NAMES, Anomaly, Run, generate_run

TOL_BEFORE = 10
TOL_AFTER = 30


@dataclass
class KindStats:
    total: int = 0
    detected: int = 0
    delays: list[int] = field(default_factory=list)
    typed_correctly: int = 0

    @property
    def recall(self) -> float:
        return self.detected / self.total if self.total else float("nan")

    @property
    def mean_delay(self) -> float:
        return float(np.mean(self.delays)) if self.delays else float("nan")


@dataclass
class Report:
    runs: int = 0
    samples: int = 0
    events: int = 0
    true_events: int = 0
    kinds: dict[str, KindStats] = field(
        default_factory=lambda: {k: KindStats() for k in ANOMALY_KINDS}
    )

    @property
    def false_events(self) -> int:
        return self.events - self.true_events

    @property
    def precision(self) -> float:
        return self.true_events / self.events if self.events else 1.0

    @property
    def recall(self) -> float:
        total = sum(k.total for k in self.kinds.values())
        return sum(k.detected for k in self.kinds.values()) / total if total else float("nan")

    @property
    def f1(self) -> float:
        p, r = self.precision, self.recall
        return 2 * p * r / (p + r) if p + r else 0.0

    @property
    def mean_delay(self) -> float:
        delays = [d for k in self.kinds.values() for d in k.delays]
        return float(np.mean(delays)) if delays else float("nan")

    @property
    def false_per_10k(self) -> float:
        return 10_000 * self.false_events / self.samples if self.samples else 0.0

    @property
    def type_accuracy(self) -> float:
        detected = sum(k.detected for k in self.kinds.values())
        return sum(k.typed_correctly for k in self.kinds.values()) / detected if detected else 0.0

    def merge(self, other: Report) -> None:
        self.runs += other.runs
        self.samples += other.samples
        self.events += other.events
        self.true_events += other.true_events
        for kind, stats in other.kinds.items():
            mine = self.kinds[kind]
            mine.total += stats.total
            mine.detected += stats.detected
            mine.typed_correctly += stats.typed_correctly
            mine.delays.extend(stats.delays)

    def to_markdown(self) -> str:
        lines = [
            "| Anomaly | Labelled | Detected | Recall | Mean delay (samples) | Typed correctly |",
            "|---|---:|---:|---:|---:|---:|",
        ]
        for kind in ANOMALY_KINDS:
            k = self.kinds[kind]
            typed = f"{k.typed_correctly / k.detected:.0%}" if k.detected else "n/a"
            delay = f"{k.mean_delay:.1f}" if k.delays else "n/a"
            lines.append(
                f"| {kind} | {k.total} | {k.detected} | {k.recall:.0%} | {delay} | {typed} |"
            )
        lines.append(
            f"| **all** | {sum(k.total for k in self.kinds.values())} "
            f"| {sum(k.detected for k in self.kinds.values())} | **{self.recall:.0%}** "
            f"| {self.mean_delay:.1f} | {self.type_accuracy:.0%} |"
        )
        lines += [
            "",
            f"Precision **{self.precision:.0%}** ({self.true_events} of {self.events} events), "
            f"F1 **{self.f1:.2f}**, false events per 10,000 samples **{self.false_per_10k:.1f}** "
            f"({self.runs} runs, {self.samples:,} samples).",
        ]
        return "\n".join(lines)


def _window(a: Anomaly) -> tuple[int, int]:
    return a.start - TOL_BEFORE, a.end + TOL_AFTER


def _overlaps(e: Event, a: Anomaly) -> bool:
    lo, hi = _window(a)
    return e.channel == a.channel and e.end >= lo and e.start < hi


def score(events: list[Event], run: Run) -> Report:
    report = Report(runs=1, samples=run.n * len(CHANNEL_NAMES), events=len(events))
    report.true_events = sum(any(_overlaps(e, a) for a in run.anomalies) for e in events)
    for a in run.anomalies:
        stats = report.kinds[a.kind]
        stats.total += 1
        hits = sorted((e for e in events if _overlaps(e, a)), key=lambda e: e.start)
        if hits:
            stats.detected += 1
            stats.delays.append(max(0, hits[0].start - a.start))
            stats.typed_correctly += any(e.kind_guess == a.kind for e in hits)
    return report


def evaluate_seeds(
    seeds, calibration: Calibration, params: Params | None = None, n: int = 4000
) -> Report:
    total = Report()
    for seed in seeds:
        run = generate_run(seed, n=n)
        total.merge(score(detect_run(frames_from_run(run), calibration, params), run))
    return total


# -- baseline: fixed alarm limits ------------------------------------------------------------


def fixed_limit_events(
    run: Run, limits: dict[str, tuple[float, float]], merge_gap: int = 15, bench: str = "bench-1"
) -> list[Event]:
    """What a plain alarm panel would do: flag any value outside fixed limits."""
    events: list[Event] = []
    for j, name in enumerate(CHANNEL_NAMES):
        lo, hi = limits[name]
        outside = np.flatnonzero((run.values[:, j] < lo) | (run.values[:, j] > hi))
        start = last = None
        for t in outside:
            if start is None:
                start = last = int(t)
            elif t - last >= merge_gap:
                events.append(Event(bench, name, start, last, ("limit",), 1.0, "closed"))
                start = last = int(t)
            else:
                last = int(t)
        if start is not None:
            events.append(Event(bench, name, start, last, ("limit",), 1.0, "closed"))
    return sorted(events, key=lambda e: (e.start, e.channel))


def fixed_limits(
    clean_runs: list[Run], margin_sigmas: float = 2.0
) -> dict[str, tuple[float, float]]:
    """Redline-style limits: extremes seen in clean runs, plus a margin of a few noise sigmas."""
    from tad.signals import CHANNELS

    out = {}
    for j, spec in enumerate(CHANNELS):
        y = np.concatenate([r.values[:, j] for r in clean_runs])
        out[spec.name] = (
            float(y.min() - margin_sigmas * spec.sigma),
            float(y.max() + margin_sigmas * spec.sigma),
        )
    return out


def evaluate_baseline(seeds, limits, n: int = 4000) -> Report:
    total = Report()
    for seed in seeds:
        run = generate_run(seed, n=n)
        total.merge(score(fixed_limit_events(run, limits), run))
    return total


def rolling_z_events(
    run: Run, window: int = 100, k: float = 4.0, merge_gap: int = 15, bench: str = "bench-1"
) -> list[Event]:
    """A common simple detector: robust z-score of the raw value against its own recent past.

    It has no model of the throttle, so every legitimate ramp or setpoint step looks anomalous.
    """
    events: list[Event] = []
    for j, name in enumerate(CHANNEL_NAMES):
        y = run.values[:, j]
        windows = np.lib.stride_tricks.sliding_window_view(y[:-1], window)
        med = np.median(windows, axis=1)
        mad = np.median(np.abs(windows - med[:, None]), axis=1) * 1.4826 + 1e-9
        z = (y[window:] - med) / mad
        outside = np.flatnonzero(np.abs(z) > k) + window
        start = last = None
        for t in outside:
            if start is None:
                start = last = int(t)
            elif t - last >= merge_gap:
                events.append(Event(bench, name, start, last, ("rolling_z",), 1.0, "closed"))
                start = last = int(t)
            else:
                last = int(t)
        if start is not None:
            events.append(Event(bench, name, start, last, ("rolling_z",), 1.0, "closed"))
    return sorted(events, key=lambda e: (e.start, e.channel))


def evaluate_rolling_z(seeds, n: int = 4000, **kwargs) -> Report:
    total = Report()
    for seed in seeds:
        run = generate_run(seed, n=n)
        total.merge(score(rolling_z_events(run, **kwargs), run))
    return total
