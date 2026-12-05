import pytest

from tad.detectors import BenchDetector, Event, Params, detect_run
from tad.evaluate import score
from tad.frames import Frame, frames_from_run
from tad.signals import ANOMALY_KINDS, Anomaly, generate_run


def run_detector(run, calibration, params):
    return detect_run(frames_from_run(run), calibration, params)


@pytest.mark.parametrize("kind", ANOMALY_KINDS)
def test_each_anomaly_kind_is_detected_on_its_channel(kind, calibration, params):
    end = {"spike": 1502, "stuck": 1700}.get(kind, 1800)
    magnitude = 0.0 if kind == "stuck" else 8.0
    anomaly = Anomaly(kind, "chamber_pressure", 1500, end, magnitude, 1)
    run = generate_run(4242, anomalies=(anomaly,))
    events = run_detector(run, calibration, params)
    report = score(events, run)
    assert report.kinds[kind].detected == 1, events


def test_detection_delay_is_small_for_abrupt_anomalies(calibration, params):
    run = generate_run(4243, anomalies=(Anomaly("level_shift", "tank_pressure", 1500, 1700, 8.0),))
    events = [e for e in run_detector(run, calibration, params) if e.channel == "tank_pressure"]
    assert events and events[0].start - 1500 <= 5


def test_stuck_sensor_is_flagged_by_the_flatline_detector(calibration, params):
    run = generate_run(4244, anomalies=(Anomaly("stuck", "flow_rate", 1500, 1700),))
    events = [e for e in run_detector(run, calibration, params) if e.channel == "flow_rate"]
    assert any("flatline" in e.detectors for e in events)
    assert events[0].kind_guess == "stuck"


def test_legitimate_setpoint_steps_do_not_raise_alarms(calibration, params):
    # the profile steps down at 45% and up at 65% of the run; every channel moves, nothing is wrong
    quiet = 0
    for seed in range(4300, 4310):
        run = generate_run(seed, anomalies=())
        events = run_detector(run, calibration, params)
        near_steps = [e for e in events if 1750 <= e.start <= 1900 or 2550 <= e.start <= 2700]
        quiet += not near_steps
    assert quiet >= 8


def test_clean_runs_raise_few_false_alarms(calibration, params):
    total = sum(
        len(run_detector(generate_run(s, anomalies=()), calibration, params))
        for s in range(4400, 4410)
    )
    assert total <= 10  # 10 runs x 5 channels x 4000 samples


def test_cold_start_in_the_middle_of_a_run_is_quiet(calibration, params):
    run = generate_run(4500, anomalies=())
    frames = [f for f in frames_from_run(run) if f.t >= 1000]
    assert detect_run(frames, calibration, params) == []


def test_other_channels_are_not_flagged(calibration, params):
    run = generate_run(4501, anomalies=(Anomaly("spike", "vibration", 2000, 2002, 10.0),))
    events = run_detector(run, calibration, params)
    channels = {e.channel for e in events if 1990 <= e.start <= 2030}
    assert channels == {"vibration"}


def test_events_open_then_close(calibration, params):
    run = generate_run(4502, anomalies=(Anomaly("level_shift", "flow_rate", 1500, 1650, 8.0),))
    detector = BenchDetector("bench-1", calibration, params)
    seen = [e for f in frames_from_run(run) for e in detector.update(f)]
    seen += detector.flush()
    flow = [e for e in seen if e.channel == "flow_rate" and e.start >= 1400]
    assert [e.status for e in flow] == ["open", "closed"]
    assert flow[0].id == flow[1].id


def test_event_id_is_deterministic(calibration, params):
    run = generate_run(4503, anomalies=(Anomaly("spike", "flow_rate", 1500, 1502, 10.0),))
    a = run_detector(run, calibration, params)
    b = run_detector(run, calibration, params)
    assert [e.id for e in a] == [e.id for e in b]
    assert all(e.id.startswith("bench-1:") for e in a)


def test_event_dict_round_trip():
    e = Event("b", "flow_rate", 5, 9, ("cusum", "spike"), 1.5, "closed", 0.7, True)
    assert Event.from_dict(e.to_dict()).start == 5
    assert Event.from_dict(e.to_dict()).detectors == ("cusum", "spike")


def test_frames_must_arrive_in_order_for_the_right_bench(calibration, params):
    detector = BenchDetector("b1", calibration, params)
    values = {c: 1.0 for c in calibration.models}
    detector.update(Frame("b1", 5, 0.1, values))
    with pytest.raises(ValueError):
        detector.update(Frame("b1", 5, 0.1, values))
    with pytest.raises(ValueError):
        detector.update(Frame("other", 6, 0.1, values))


def test_params_json_round_trip():
    p = Params(spike_k=7.0)
    assert Params.from_json(p.to_json()) == p


def test_a_gap_in_the_frames_restarts_the_twin_instead_of_guessing(calibration, params):
    run = generate_run(4600, anomalies=())
    detector = BenchDetector("bench-1", calibration, params)
    frames = list(frames_from_run(run))
    for f in frames[:1000]:
        detector.update(f)
    for f in frames[1100:1700]:  # 100 frames lost
        detector.update(f)
    assert detector.gaps == 1


def test_explain_trace_agrees_with_the_streaming_detector(calibration, params):
    from tad.explain import trace

    anomaly = Anomaly("spike", "tank_pressure", 1500, 1502, 10.0)
    run = generate_run(4700, anomalies=(anomaly,))
    t = trace(run, "tank_pressure", calibration, params.cusum_slack)
    flagged = {int(i) for i in (abs(t.z) > params.spike_k).nonzero()[0]}
    events = [e for e in run_detector(run, calibration, params) if e.channel == "tank_pressure"]
    spike_starts = {e.start for e in events if "spike" in e.detectors}
    assert flagged & set(range(1500, 1504))
    assert spike_starts & set(range(1500, 1504))
