import numpy as np
import pytest

from tad.signals import (
    ANOMALY_KINDS,
    CHANNEL_NAMES,
    CHANNELS,
    WARMUP,
    Anomaly,
    generate_run,
    random_anomalies,
    throttle_profile,
)


def test_same_seed_gives_same_run():
    a, b = generate_run(7), generate_run(7)
    assert np.array_equal(a.values, b.values)
    assert a.anomalies == b.anomalies


def test_different_seeds_differ():
    assert not np.array_equal(generate_run(1).values, generate_run(2).values)


def test_shapes_and_clean_run():
    run = generate_run(3, n=2000, anomalies=())
    assert run.values.shape == (2000, len(CHANNELS))
    assert np.array_equal(run.values, run.clean)
    assert run.anomalies == ()


def test_throttle_has_a_legitimate_step():
    u = throttle_profile(4000)
    assert u.min() == pytest.approx(0.1)
    assert u.max() == pytest.approx(1.0)
    assert 0.6 in set(np.round(u, 3))


def test_noise_matches_the_configured_sigma():
    run = generate_run(4, n=6000, anomalies=())
    # the plant follows the throttle, so look at the high-frequency part only
    for j, spec in enumerate(CHANNELS):
        diff = np.diff(run.clean[:, j])
        assert 0.3 * spec.sigma < diff.std() < 1.6 * spec.sigma


@pytest.mark.parametrize("seed", range(10))
def test_anomalies_do_not_overlap_and_respect_warmup(seed):
    labels = random_anomalies(seed, 4000)
    assert len(labels) == 8
    assert {a.kind for a in labels} <= set(ANOMALY_KINDS)
    ordered = sorted(labels, key=lambda a: a.start)
    assert ordered[0].start >= WARMUP
    for first, second in zip(ordered, ordered[1:], strict=False):
        assert second.start - first.end >= 100
    assert ordered[-1].end <= 4000


def test_every_kind_appears_with_enough_anomalies():
    labels = random_anomalies(0, 5000, count=10)
    assert {a.kind for a in labels} == set(ANOMALY_KINDS)


@pytest.mark.parametrize("kind", ANOMALY_KINDS)
def test_each_kind_changes_only_its_own_window_and_channel(kind):
    anomaly = Anomaly(kind, "flow_rate", 1000, 1200 if kind != "spike" else 1002, 8.0, 1)
    run = generate_run(5, n=2000, anomalies=(anomaly,))
    changed = ~np.isclose(run.values, run.clean)
    j = CHANNEL_NAMES.index("flow_rate")
    assert not changed[:, [k for k in range(len(CHANNELS)) if k != j]].any()
    rows = np.flatnonzero(changed[:, j])
    assert rows.min() >= 1000 and rows.max() < anomaly.end


def test_stuck_sensor_is_almost_constant():
    anomaly = Anomaly("stuck", "vibration", 800, 900)
    run = generate_run(6, n=2000, anomalies=(anomaly,))
    j = CHANNEL_NAMES.index("vibration")
    assert run.values[800:900, j].std() < 0.1 * CHANNELS[j].sigma


def test_invalid_anomaly_is_rejected():
    with pytest.raises(ValueError):
        Anomaly("explosion", "flow_rate", 1, 2)
    with pytest.raises(ValueError):
        Anomaly("spike", "nope", 1, 2)
    with pytest.raises(ValueError):
        Anomaly("spike", "flow_rate", 5, 5)
