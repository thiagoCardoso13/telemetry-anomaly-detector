# Telemetry Anomaly Detector — Project Plan

Working name: `telemetry-anomaly-detector`.

## 1. Problem

A test bench streams many sensor channels at once. Fixed alarm limits catch a pressure that crosses a
line, but miss the failures that matter early: a sensor that freezes, a slow drift, a sudden noise
burst, a level shift that stays inside the limits. This project builds a **streaming anomaly
detector** that reads telemetry from Kafka, flags those failures as they happen, and measures how
good it is against labelled ground truth.

It complements `telemetry-test-station` (which shows and commands the bench) by answering a different
question: *is the data itself behaving normally?*

## 2. What a visitor can do

1. Replay a synthetic test run and watch five channels with detected anomalies highlighted.
2. Inject an anomaly (spike, level shift, drift, stuck sensor, noise burst) and see which detector
   catches it and how many samples later.
3. Read the evaluation: precision, recall and detection delay per anomaly type, on held-out runs.
4. Run the real pipeline locally with Docker Compose (Kafka, producer, detector, alert store).

## 3. Scope

**In:** deterministic simulator with labelled anomalies, streaming detectors, event grouping,
evaluation harness, Kafka pipeline (producer, detector, alert sink), dead-letter topic, dashboard,
CI, public demo.

**Out:** real hardware or real data, deep learning, multi-site deployment, authentication.

All data is synthetic and generated from a seed. No company name or branding appears in the
repository.

## 4. Architecture

```
 producer ──> telemetry.raw ──> detector ──> telemetry.anomalies ──> alert sink ──> SQLite + HTTP API
 (simulator)       │                │
                   └─ invalid ──> telemetry.dead-letter
```

- Messages are keyed by channel, so one channel always lands in one partition and keeps its order.
- The detector keeps one small state object per channel and holds no other state.
- Offsets are committed **after** the result is produced (at-least-once). Anomaly events carry a
  deterministic id, so the sink drops duplicates.
- The detection logic is a pure library with no Kafka imports. The same code runs in the pipeline,
  in the evaluation harness and in the dashboard.

## 5. Stack

| Part | Choice |
|---|---|
| Language | Python 3.12, type hints |
| Streaming | Apache Kafka 4 (KRaft) with `confluent-kafka` |
| Detection | NumPy, own streaming detectors, scikit-learn Isolation Forest as a multivariate check |
| Alert store and API | SQLite, FastAPI |
| Dashboard | Streamlit (public demo runs the same detector in-process) |
| Tests | pytest, integration tests against a real broker |
| Delivery | Docker Compose, GitHub Actions |
| Demo | Free tier only: Streamlit Community Cloud |

## 6. Anomaly types and detectors

| Anomaly | What it looks like | Detector |
|---|---|---|
| Spike | one or a few samples far from the trend | rolling median and MAD (robust z-score) |
| Level shift | the mean jumps and stays | two-sided CUSUM on the robust residual |
| Drift | the mean ramps slowly | CUSUM with slack, slower reference |
| Stuck sensor | the value stops changing | flatline run length |
| Noise burst | variance grows | ratio of short to long rolling deviation |

Flags from the same channel that touch or are close in time are merged into one **event** with start,
end, severity and the detectors that fired. The Isolation Forest scores windows of all channels
together to catch the case where each channel looks fine alone.

## 7. Evaluation

- Event-level matching: a detected event counts if it overlaps a labelled anomaly (with a small
  tolerance before the start). Metrics: precision, recall, F1 and mean detection delay, overall and
  per anomaly type.
- Thresholds are tuned on **training seeds** only. A **held-out set of seeds** is run **once**, at the
  end of phase 3, and never used to tune. Numbers go in `docs/evaluation.md`.
- Baseline to beat: a fixed-limit alarm (mean ± 4 standard deviations of a clean run).

## 8. Phases

| # | Phase | Done when |
|---|---|---|
| 0 | Skeleton | repo, CI green, one test |
| 1 | Simulator | five channels, five anomaly types, labels, deterministic, tested |
| 2 | Detectors | streaming detectors, event grouping, unit tests per anomaly type |
| 3 | Evaluation | harness, tuning on train seeds, one run on held-out seeds, baseline comparison |
| 4 | Kafka pipeline | producer, detector service, topics, dead-letter, integration tests |
| 5 | Alert sink | SQLite store, dedupe, HTTP API, end-to-end test through Kafka |
| 6 | Dashboard | Streamlit app with replay, injection and evaluation views |
| 7 | Delivery | Docker Compose, CI with broker, demo deployed |
| 8 | Showcase | README with diagram and GIF, portfolio card, LinkedIn entry, post text |

## 9. Risks

- Synthetic data can flatter the detectors. Mitigation: label every anomaly, report per type, keep
  the held-out run honest, and say in the README that the data is synthetic.
- Kafka does not fit free hosting. Mitigation: the live demo runs the detector in-process; the full
  pipeline is shown with Compose, a diagram and a GIF, as in other projects of this portfolio.
