"""Evaluate on the TRAINING seeds (the ones used for tuning) and write docs/evaluation.md."""

from _compare import ROOT, compare, comparison_table

SEEDS = range(3000, 3016)

if __name__ == "__main__":
    reports = compare(SEEDS)
    ours = reports["Digital twin + CUSUM (this project)"]
    text = f"""# Evaluation on the training seeds

These are the seeds the thresholds were tuned on (`scripts/tune.py`, seeds 3000-3015), so the
numbers are optimistic. The honest numbers are in [final_test.md](final_test.md).

{comparison_table(reports)}

## Per anomaly type (digital twin + CUSUM)

{ours.to_markdown()}
"""
    (ROOT / "docs" / "evaluation.md").write_text(text)
    print(text)
