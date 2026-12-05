"""Streaming detectors. Pure Python: no Kafka, no I/O, one `update` per frame.

Per channel, the whitened residual `z` of the digital twin feeds four detectors:

    spike     |z| above a threshold
    cusum     two-sided CUSUM on z (level shifts and drift)
    flatline  almost no movement in the raw value over a window (stuck sensor)
    noise     windowed mean of z^2 well above 1 (noise burst)

Flags from the same channel that are close in time are merged into one event.
"""

from __future__ import annotations

import json
from collections import deque
from dataclasses import asdict, dataclass, field
from pathlib import Path

from tad.calibration import Calibration
from tad.frames import Frame
from tad.signals import CHANNEL_NAMES

DETECTORS = ("spike", "cusum", "flatline", "noise")
SPIKE_MAX_SAMPLES = 8  # an event this short is a spike
ONSET_SAMPLES = 3  # a spike this close to the start marks an abrupt change
BIAS_SPLIT = 0.45  # below this the residual has no consistent sign: noise, not a shift


@dataclass(frozen=True)
class Params:
    spike_k: float = 5.0
    cusum_slack: float = 0.5
    cusum_h: float = 8.0
    flat_len: int = 10
    flat_thr: float = 0.2  # value range over flat_len samples, in residual sigmas
    noise_win: int = 20
    noise_thr: float = 3.0
    noise_clip: float = 25.0  # winsorise z^2 so one spike cannot look like a noise burst
    merge_gap: int = 15  # flags closer than this (in samples) belong to one event

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2)

    @classmethod
    def from_json(cls, text: str) -> Params:
        return cls(**json.loads(text))

    @classmethod
    def load(cls, path: str | Path) -> Params:
        return cls.from_json(Path(path).read_text())


@dataclass(frozen=True)
class Event:
    bench: str
    channel: str
    start: int
    end: int
    detectors: tuple[str, ...]
    severity: float
    status: str  # "open" or "closed"
    bias: float = 0.0  # |mean z| / rms z over the event: near 1 for a shift, near 0 for noise
    onset_spike: bool = False  # a spike flag in the first samples (an abrupt change)

    @property
    def id(self) -> str:
        return f"{self.bench}:{self.channel}:{self.start}"

    @property
    def kind_guess(self) -> str:
        if "flatline" in self.detectors:
            return "stuck"
        if self.end - self.start <= SPIKE_MAX_SAMPLES:
            return "spike"
        if self.bias < BIAS_SPLIT:
            return "noise_burst"
        return "level_shift" if self.onset_spike else "drift"

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "bench": self.bench,
            "channel": self.channel,
            "start": self.start,
            "end": self.end,
            "detectors": list(self.detectors),
            "severity": round(self.severity, 3),
            "status": self.status,
            "bias": round(self.bias, 3),
            "onset_spike": self.onset_spike,
            "kind_guess": self.kind_guess,
        }

    @classmethod
    def from_dict(cls, raw: dict) -> Event:
        return cls(
            raw["bench"],
            raw["channel"],
            int(raw["start"]),
            int(raw["end"]),
            tuple(raw["detectors"]),
            float(raw["severity"]),
            raw["status"],
            float(raw.get("bias", 0.0)),
            bool(raw.get("onset_spike", False)),
        )


@dataclass
class _ChannelState:
    x: float | None = None  # digital twin state
    r_prev: float = 0.0  # previous residual
    seen: int = 0  # frames since the cold start
    s_pos: float = 0.0
    s_neg: float = 0.0
    recent: deque = field(default_factory=deque)  # raw values for the flatline check
    squares: deque = field(default_factory=deque)  # clipped z^2 for the noise check
    open_start: int | None = None
    open_last: int = 0
    open_detectors: set = field(default_factory=set)
    open_severity: float = 0.0
    open_onset_spike: bool = False
    z_sum: float = 0.0
    z_sq: float = 0.0
    z_n: int = 0


class BenchDetector:
    """Detects anomalies in the frames of ONE bench. Frames must arrive in order."""

    def __init__(self, bench: str, calibration: Calibration, params: Params | None = None):
        self.bench = bench
        self.calibration = calibration
        self.params = params or Params()
        self._state = {name: _ChannelState() for name in CHANNEL_NAMES}
        self.last_t = -1
        self.gaps = 0

    def update(self, frame: Frame) -> list[Event]:
        """Consume one frame; return events opened or closed by it."""
        if frame.bench != self.bench:
            raise ValueError(f"frame for {frame.bench} sent to detector of {self.bench}")
        if frame.t <= self.last_t:
            raise ValueError(f"frame t={frame.t} is not after t={self.last_t}")
        out: list[Event] = []
        if self.last_t >= 0 and frame.t != self.last_t + 1:
            # frames are missing: the twin cannot be advanced across the gap, so start over
            out.extend(self.flush())
            self._state = {name: _ChannelState() for name in CHANNEL_NAMES}
            self.gaps += 1
        self.last_t = frame.t
        for name in CHANNEL_NAMES:
            out.extend(self._update_channel(name, frame))
        return out

    def flush(self) -> list[Event]:
        """Close every open event (end of stream)."""
        return [e for name in CHANNEL_NAMES if (e := self._close(name)) is not None]

    # -- per channel -------------------------------------------------------------------------

    def _update_channel(self, name: str, frame: Frame) -> list[Event]:
        p, st = self.params, self._state[name]
        model = self.calibration.models[name]
        y, u = frame.values[name], frame.cmd
        flags: dict[str, float] = {}
        z = 0.0

        st.recent.append(y)
        if len(st.recent) > p.flat_len:
            st.recent.popleft()

        if st.x is None:
            st.x = y  # cold start: the twin begins at the measurement and converges
        else:
            st.x = model.step(st.x, u)
            r = y - st.x
            z = (r - model.phi * st.r_prev) / model.scale
            st.r_prev = r
            st.seen += 1
            if st.seen <= model.settle:
                z = 0.0  # the twin is still converging
            if abs(z) > p.spike_k:
                flags["spike"] = abs(z) / p.spike_k

            st.s_pos = max(0.0, st.s_pos + z - p.cusum_slack)
            st.s_neg = max(0.0, st.s_neg - z - p.cusum_slack)
            peak = max(st.s_pos, st.s_neg)
            if peak > p.cusum_h:
                flags["cusum"] = peak / p.cusum_h
                st.s_pos = st.s_neg = 0.0

            st.squares.append(min(z * z, p.noise_clip))
            if len(st.squares) > p.noise_win:
                st.squares.popleft()
            if len(st.squares) == p.noise_win:
                mean_sq = sum(st.squares) / p.noise_win
                if mean_sq > p.noise_thr:
                    flags["noise"] = mean_sq / p.noise_thr

        if len(st.recent) == p.flat_len and st.seen > model.settle:
            spread = max(st.recent) - min(st.recent)
            if spread < p.flat_thr * model.scale:
                flags["flatline"] = 1.0

        return self._track(name, frame.t, flags, z)

    def _track(self, name: str, t: int, flags: dict[str, float], z: float) -> list[Event]:
        p, st = self.params, self._state[name]
        out: list[Event] = []
        if flags and st.open_start is None:
            st.open_start, st.open_last = t, t
            st.open_detectors = set(flags)
            st.open_severity = max(flags.values())
            st.open_onset_spike = False
            st.z_sum = st.z_sq = 0.0
            st.z_n = 0
            self._accumulate(st, flags, t, z)
            out.append(self._snapshot(name, "open"))
            return out
        if st.open_start is not None:
            self._accumulate(st, flags, t, z)
            if flags:
                st.open_last = t
                st.open_detectors.update(flags)
                st.open_severity = max(st.open_severity, *flags.values())
            elif t - st.open_last >= p.merge_gap:
                closed = self._close(name)
                if closed is not None:
                    out.append(closed)
        return out

    @staticmethod
    def _accumulate(st: _ChannelState, flags: dict[str, float], t: int, z: float) -> None:
        st.z_sum += z
        st.z_sq += z * z
        st.z_n += 1
        if "spike" in flags and t - (st.open_start or t) <= ONSET_SAMPLES:
            st.open_onset_spike = True

    def _snapshot(self, name: str, status: str) -> Event:
        st = self._state[name]
        assert st.open_start is not None
        rms = (st.z_sq / st.z_n) ** 0.5 if st.z_n else 0.0
        bias = abs(st.z_sum / st.z_n) / rms if rms else 0.0
        return Event(
            self.bench,
            name,
            st.open_start,
            st.open_last,
            tuple(sorted(st.open_detectors)),
            st.open_severity,
            status,
            bias,
            st.open_onset_spike,
        )

    def _close(self, name: str) -> Event | None:
        st = self._state[name]
        if st.open_start is None:
            return None
        event = self._snapshot(name, "closed")
        st.open_start = None
        st.open_detectors = set()
        st.open_severity = 0.0
        return event


def detect_run(
    frames, calibration: Calibration, params: Params | None = None, bench: str = "bench-1"
) -> list[Event]:
    """Run the detector over a finite stream and return the CLOSED events."""
    detector = BenchDetector(bench, calibration, params)
    events: list[Event] = []
    for frame in frames:
        events.extend(e for e in detector.update(frame) if e.status == "closed")
    events.extend(detector.flush())
    return sorted(events, key=lambda e: (e.start, e.channel))
