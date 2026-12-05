"""The telemetry frame: one message with every parameter of one bench at one sample."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Any

from tad.signals import CHANNEL_NAMES, SAMPLE_RATE_HZ, Run


class InvalidFrame(ValueError):
    """The payload is not a valid telemetry frame."""


@dataclass(frozen=True)
class Frame:
    bench: str
    t: int  # sample index within the run
    cmd: float  # commanded throttle, 0..1
    values: dict[str, float]

    @property
    def seconds(self) -> float:
        return self.t / SAMPLE_RATE_HZ

    def to_json(self) -> bytes:
        body = {"bench": self.bench, "t": self.t, "cmd": self.cmd, "values": self.values}
        return json.dumps(body, separators=(",", ":")).encode()

    @classmethod
    def from_dict(cls, raw: Any) -> Frame:
        if not isinstance(raw, dict):
            raise InvalidFrame("frame must be an object")
        bench, t, cmd, values = raw.get("bench"), raw.get("t"), raw.get("cmd"), raw.get("values")
        if not isinstance(bench, str) or not bench:
            raise InvalidFrame("bench must be a non-empty string")
        if isinstance(t, bool) or not isinstance(t, int) or t < 0:
            raise InvalidFrame("t must be a non-negative integer")
        if not _is_number(cmd) or not 0.0 <= cmd <= 1.0:
            raise InvalidFrame("cmd must be a number between 0 and 1")
        if not isinstance(values, dict):
            raise InvalidFrame("values must be an object")
        missing = [c for c in CHANNEL_NAMES if c not in values]
        if missing:
            raise InvalidFrame(f"missing channels: {', '.join(missing)}")
        if not all(_is_number(values[c]) for c in CHANNEL_NAMES):
            raise InvalidFrame("every channel value must be a finite number")
        return cls(bench, t, float(cmd), {c: float(values[c]) for c in CHANNEL_NAMES})

    @classmethod
    def from_json(cls, payload: bytes | str) -> Frame:
        try:
            raw = json.loads(payload)
        except (ValueError, UnicodeDecodeError) as exc:
            raise InvalidFrame(f"not valid JSON: {exc}") from exc
        return cls.from_dict(raw)


def _is_number(x: Any) -> bool:
    return isinstance(x, int | float) and not isinstance(x, bool) and math.isfinite(x)


def frames_from_run(run: Run, bench: str = "bench-1"):
    """Yield the frames of a run, in order."""
    for t in range(run.n):
        values = {name: float(run.values[t, j]) for j, name in enumerate(CHANNEL_NAMES)}
        yield Frame(bench, t, float(run.throttle[t]), values)
