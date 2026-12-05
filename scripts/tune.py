"""Random search for detector thresholds on the TRAINING seeds only.

Writes the best parameters to models/params.json. The held-out seeds are never touched here;
see scripts/final_test.py.
"""

import random
import sys
from dataclasses import replace
from pathlib import Path

from tad.calibration import Calibration
from tad.detectors import Params
from tad.evaluate import evaluate_seeds

ROOT = Path(__file__).resolve().parent.parent
TRAIN_SEEDS = range(3000, 3016)
SPACE = {
    "spike_k": [4.5, 5.0, 5.5, 6.0, 7.0],
    "cusum_slack": [0.5, 0.75, 1.0],
    "cusum_h": [6.0, 8.0, 10.0, 12.0, 15.0],
    "noise_thr": [2.0, 2.5, 3.0, 4.0],
    "noise_clip": [9.0, 12.0, 16.0, 25.0],
    "flat_len": [8, 10, 15],
}


def objective(report) -> float:
    return report.f1 - 0.0005 * report.mean_delay


if __name__ == "__main__":
    trials = int(sys.argv[1]) if len(sys.argv) > 1 else 60
    calibration = Calibration.load(ROOT / "models" / "calibration.json")
    rng = random.Random(0)
    best_params, best_score = Params(), None
    candidates = [Params()] + [
        replace(Params(), **{k: rng.choice(v) for k, v in SPACE.items()}) for _ in range(trials)
    ]
    for i, params in enumerate(candidates):
        report = evaluate_seeds(TRAIN_SEEDS, calibration, params)
        score = objective(report)
        if best_score is None or score > best_score:
            best_params, best_score = params, score
            print(
                f"[{i}] F1={report.f1:.3f} P={report.precision:.3f} R={report.recall:.3f} "
                f"delay={report.mean_delay:.1f} {params}",
                flush=True,
            )
    (ROOT / "models" / "params.json").write_text(best_params.to_json() + "\n")
    print("saved models/params.json")
