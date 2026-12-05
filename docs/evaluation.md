# Evaluation method and limits

Numbers: [final_test.md](final_test.md) (held-out seeds, run once) and
[evaluation.md](evaluation.md) (training seeds, optimistic).

## How the data is split

| Purpose | Seeds | Used by |
|---|---|---|
| Calibration (clean runs) | 1000-1009 | `scripts/fit_calibration.py`, fixed-limit baseline |
| Tuning | 3000-3015 | `scripts/tune.py` (random search, objective F1 minus a small delay penalty) |
| Held-out test | 9000-9029 | `scripts/final_test.py`, run once; the script refuses to overwrite its report |

## What counts as detected

A labelled anomaly is detected when an event on the same channel overlaps its window, widened by 10
samples before and 30 after. An event that overlaps no labelled anomaly on its channel is a false
alarm. Delay is the first matching event's start minus the anomaly's start, never negative.

## Baselines

- **Fixed limits**: the extremes seen in clean runs plus 2 noise sigmas, what an alarm panel does.
- **Rolling z-score on raw values**: median and MAD of the last 100 samples. No model of the
  throttle, so every legitimate ramp and setpoint step looks like an anomaly.

## Limits of this evaluation

- **The data is synthetic.** The simulator and the detector's digital twin have the same structure
  (first-order lag, AR(1) noise), so the model is correctly specified. This is the easy case. Run
  to run, gain, lag and offset vary a little, so the twin is never exact, but real sensors also
  fail in ways nobody wrote down.
- **Persistent calibration error is the weak spot.** A unit whose gain is off by a few percent
  makes CUSUM alarm now and then on a clean run. Earlier in the project a larger gain spread
  produced many false alarms; the spread was reduced to 0.6 % and the limit is documented here
  rather than hidden. An online re-baselining step would be the next improvement.
- **Drift is detected late** (around 170 samples on average, a third to half of its length). Slow
  change is hard to tell from noise without accepting false alarms.
- **Type attribution is a hint.** Spikes and level shifts are told apart mostly by whether a
  spike flag appears at the start; small level shifts are often called drift.
- Only five anomaly types, one anomaly per channel at a time, one failure mode per type.
