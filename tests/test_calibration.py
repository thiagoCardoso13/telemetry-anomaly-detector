import numpy as np
import pytest

from tad.calibration import Calibration, fit_calibration, lagged
from tad.signals import CHANNELS, generate_run


def test_lagged_starts_at_equilibrium_and_converges():
    u = np.concatenate([np.full(50, 0.2), np.full(200, 1.0)])
    f = lagged(u, 5.0)
    assert f[0] == pytest.approx(0.2) and f[49] == pytest.approx(0.2)
    assert f[-1] == pytest.approx(1.0, abs=1e-6)
    assert 0.2 < f[55] < 1.0


def test_fit_recovers_the_simulated_plant():
    runs = [generate_run(s, anomalies=()) for s in range(100, 106)]
    cal = fit_calibration(runs)
    for spec in CHANNELS:
        m = cal.models[spec.name]
        assert m.gain == pytest.approx(spec.gain, rel=0.05)
        assert m.tau == pytest.approx(spec.tau, rel=0.25)
        assert 0.3 < m.phi < 0.9
        assert 0.5 * spec.sigma < m.scale < 1.2 * spec.sigma


def test_fit_rejects_dirty_or_empty_input():
    with pytest.raises(ValueError):
        fit_calibration([])
    with pytest.raises(ValueError):
        fit_calibration([generate_run(1)])


def test_json_round_trip(calibration):
    assert Calibration.from_json(calibration.to_json()) == calibration


def test_settle_grows_with_the_lag(calibration):
    slow = calibration.models["feed_temperature"].settle
    fast = calibration.models["vibration"].settle
    assert slow > fast >= 15
