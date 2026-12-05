import math

from tad.detectors import Event
from tad.evaluate import TOL_AFTER, TOL_BEFORE, Report, fixed_limit_events, fixed_limits, score
from tad.signals import Anomaly, generate_run


def event(channel, start, end, guess_detectors=("spike",)):
    return Event("b", channel, start, end, guess_detectors, 1.0, "closed")


def run_with(*anomalies):
    return generate_run(1, n=2000, anomalies=tuple(anomalies))


def test_overlapping_event_on_same_channel_counts():
    run = run_with(Anomaly("level_shift", "flow_rate", 1000, 1200, 5.0))
    report = score([event("flow_rate", 1004, 1100)], run)
    assert report.kinds["level_shift"].detected == 1
    assert report.true_events == 1 and report.precision == 1.0
    assert report.kinds["level_shift"].delays == [4]


def test_event_on_another_channel_is_a_false_alarm_and_a_miss():
    run = run_with(Anomaly("level_shift", "flow_rate", 1000, 1200, 5.0))
    report = score([event("vibration", 1004, 1100)], run)
    assert report.kinds["level_shift"].detected == 0
    assert report.false_events == 1 and report.recall == 0.0


def test_tolerances_before_and_after():
    run = run_with(Anomaly("drift", "flow_rate", 1000, 1200, 5.0))
    early = event("flow_rate", 1000 - TOL_BEFORE - 5, 1000 - TOL_BEFORE - 1)
    late_enough = event("flow_rate", 1200 + TOL_AFTER - 1, 1200 + TOL_AFTER + 5)
    too_late = event("flow_rate", 1200 + TOL_AFTER, 1200 + TOL_AFTER + 5)
    assert score([early], run).kinds["drift"].detected == 0
    assert score([late_enough], run).kinds["drift"].detected == 1
    assert score([too_late], run).kinds["drift"].detected == 0


def test_delay_is_never_negative():
    run = run_with(Anomaly("drift", "flow_rate", 1000, 1200, 5.0))
    report = score([event("flow_rate", 995, 1100)], run)
    assert report.kinds["drift"].delays == [0]


def test_no_events_on_a_clean_run_is_perfect_precision():
    report = score([], generate_run(2, n=1000, anomalies=()))
    assert report.precision == 1.0 and report.false_per_10k == 0.0
    assert math.isnan(report.recall)


def test_reports_merge():
    run = run_with(Anomaly("spike", "flow_rate", 1000, 1002, 9.0))
    total = Report()
    total.merge(score([event("flow_rate", 1000, 1001)], run))
    total.merge(score([], run))
    assert total.runs == 2 and total.kinds["spike"].total == 2
    assert total.kinds["spike"].detected == 1 and total.recall == 0.5


def test_markdown_table_has_every_kind():
    text = Report().to_markdown()
    for kind in ("spike", "level_shift", "drift", "stuck", "noise_burst"):
        assert kind in text


def test_fixed_limits_catch_only_what_leaves_the_range():
    clean = [generate_run(s, anomalies=()) for s in range(5)]
    limits = fixed_limits(clean)
    inside = generate_run(9, n=2000, anomalies=(Anomaly("spike", "flow_rate", 60, 62, 6.0),))
    assert fixed_limit_events(inside, limits) == []
    outside = generate_run(
        9, n=2000, anomalies=(Anomaly("level_shift", "flow_rate", 800, 900, 400.0),)
    )
    assert fixed_limit_events(outside, limits)
