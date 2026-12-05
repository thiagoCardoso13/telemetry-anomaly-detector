"""Fit the calibration on clean training runs and write models/calibration.json."""

from pathlib import Path

from tad.calibration import fit_calibration
from tad.signals import generate_run

TRAIN_SEEDS = range(1000, 1010)

if __name__ == "__main__":
    runs = [generate_run(seed, anomalies=()) for seed in TRAIN_SEEDS]
    calibration = fit_calibration(runs)
    out = Path(__file__).resolve().parent.parent / "models" / "calibration.json"
    out.parent.mkdir(exist_ok=True)
    calibration.save(out)
    for name, model in calibration.models.items():
        print(
            f"{name:18s} tau={model.tau:.2f} gain={model.gain:.2f} "
            f"phi={model.phi:.2f} scale={model.scale:.4f}"
        )
