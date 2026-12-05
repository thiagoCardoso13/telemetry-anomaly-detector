import pytest

from tad.config import default_calibration, default_params


@pytest.fixture(scope="session")
def calibration():
    return default_calibration()


@pytest.fixture(scope="session")
def params():
    return default_params()
