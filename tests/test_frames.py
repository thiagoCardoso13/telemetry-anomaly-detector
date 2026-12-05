import json

import pytest

from tad.frames import Frame, InvalidFrame, frames_from_run
from tad.signals import CHANNEL_NAMES, generate_run


def good():
    return {"bench": "b1", "t": 3, "cmd": 0.5, "values": {c: 1.0 for c in CHANNEL_NAMES}}


def test_round_trip():
    frame = Frame.from_dict(good())
    assert Frame.from_json(frame.to_json()) == frame
    assert frame.seconds == pytest.approx(0.3)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda d: d.pop("bench"),
        lambda d: d.update(bench=""),
        lambda d: d.update(t=-1),
        lambda d: d.update(t=1.5),
        lambda d: d.update(t=True),
        lambda d: d.update(cmd=1.5),
        lambda d: d.update(cmd="x"),
        lambda d: d.update(values=[1, 2]),
        lambda d: d["values"].pop("flow_rate"),
        lambda d: d["values"].update(flow_rate=float("nan")),
        lambda d: d["values"].update(flow_rate="1"),
        lambda d: d["values"].update(flow_rate=float("inf")),
    ],
)
def test_invalid_frames_are_rejected(mutate):
    raw = good()
    mutate(raw)
    with pytest.raises(InvalidFrame):
        Frame.from_dict(raw)


@pytest.mark.parametrize("payload", [b"", b"not json", b"[1,2]", b"\xff\xfe", b"null"])
def test_invalid_payloads_are_rejected(payload):
    with pytest.raises(InvalidFrame):
        Frame.from_json(payload)


def test_nan_in_json_is_rejected():
    raw = json.dumps(good()).replace("1.0", "NaN", 1)
    with pytest.raises(InvalidFrame):
        Frame.from_json(raw)


def test_extra_channels_are_ignored():
    raw = good()
    raw["values"]["extra"] = 3.0
    assert set(Frame.from_dict(raw).values) == set(CHANNEL_NAMES)


def test_frames_from_run_covers_every_sample():
    run = generate_run(1, n=500, anomalies=())
    frames = list(frames_from_run(run, "b9"))
    assert [f.t for f in frames] == list(range(500))
    assert {f.bench for f in frames} == {"b9"}
