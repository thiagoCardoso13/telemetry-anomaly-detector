"""Shared helpers for the evaluation scripts."""

from pathlib import Path

from tad.config import default_calibration, default_params
from tad.evaluate import (
    Report,
    evaluate_baseline,
    evaluate_rolling_z,
    evaluate_seeds,
    fixed_limits,
)
from tad.signals import generate_run

ROOT = Path(__file__).resolve().parent.parent
CALIBRATION_SEEDS = range(1000, 1010)


def compare(seeds) -> dict[str, Report]:
    limits = fixed_limits([generate_run(s, anomalies=()) for s in CALIBRATION_SEEDS])
    return {
        "Fixed limits (clean min/max ± 2σ)": evaluate_baseline(seeds, limits),
        "Rolling z-score on raw values": evaluate_rolling_z(seeds),
        "Digital twin + CUSUM (this project)": evaluate_seeds(
            seeds, default_calibration(), default_params()
        ),
    }


def comparison_table(reports: dict[str, Report]) -> str:
    lines = [
        "| Method | Recall | Precision | F1 | Mean delay (samples) | False events / 10k samples |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for name, r in reports.items():
        delay = f"{r.mean_delay:.1f}" if r.mean_delay == r.mean_delay else "n/a"
        lines.append(
            f"| {name} | {r.recall:.0%} | {r.precision:.0%} | {r.f1:.2f} | {delay} "
            f"| {r.false_per_10k:.1f} |"
        )
    return "\n".join(lines)
