"""Load the fitted calibration and the tuned thresholds that ship with the repository."""

from __future__ import annotations

import os
from pathlib import Path

from tad.calibration import Calibration
from tad.detectors import Params

MODELS_DIR = Path(os.environ.get("TAD_MODELS_DIR", Path(__file__).resolve().parents[2] / "models"))


def default_calibration() -> Calibration:
    return Calibration.load(MODELS_DIR / "calibration.json")


def default_params() -> Params:
    return Params.load(MODELS_DIR / "params.json")
