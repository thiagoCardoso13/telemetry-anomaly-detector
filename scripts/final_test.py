"""Run the held-out seeds ONCE and write docs/final_test.md.

The seeds were never used for calibration or tuning. Running this again and tuning on the result
would defeat its purpose, so it refuses to overwrite an existing report.
"""

import sys

from _compare import ROOT, compare, comparison_table

SEEDS = range(9000, 9030)
OUT = ROOT / "docs" / "final_test.md"

if __name__ == "__main__":
    if OUT.exists() and "--force" not in sys.argv:
        sys.exit(
            f"{OUT.name} already exists: the held-out seeds are run once. Use --force to redo."
        )
    reports = compare(SEEDS)
    ours = reports["Digital twin + CUSUM (this project)"]
    text = f"""# Final test on held-out seeds

Seeds 9000-9029: never used for calibration (seeds 1000-1009) or tuning (seeds 3000-3015).
Generated once, after the thresholds were frozen.

{comparison_table(reports)}

## Per anomaly type (digital twin + CUSUM)

{ours.to_markdown()}
"""
    OUT.write_text(text)
    print(text)
