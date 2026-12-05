# Telemetry Anomaly Detector

Streaming anomaly detection for simulated test-bench telemetry, built on Kafka.

A test bench streams pressure, temperature, vibration and flow. Fixed alarm limits catch a value
that crosses a line, but miss a sensor that freezes, a slow drift, a noise burst or a level shift
that stays inside the limits. This project detects those failures as they happen, and **measures
how well it does against labelled ground truth**.

![Dashboard demo: replay of a synthetic run, an injected stuck sensor, and the digital twin](docs/demo.gif)

**Live demo:** https://telemetry-anomaly-detector.streamlit.app/ · runs the same detector code in-process, on synthetic data.

## Result

Held-out runs (30 runs, 240 labelled anomalies, seeds never used for calibration or tuning, run
once). Details and method: [docs/final_test.md](docs/final_test.md),
[docs/EVALUATION.md](docs/EVALUATION.md).

| Method | Recall | Precision | F1 | Mean delay (samples) |
|---|---:|---:|---:|---:|
| Fixed limits (clean min/max ± 2σ) | 33% | 100% | 0.50 | 109.8 |
| Rolling z-score on raw values | 92% | 33% | 0.49 | 101.1 |
| **Digital twin + CUSUM (this project)** | **98%** | **100%** | **0.99** | **47.0** |

Per type, the twin detects spikes 95 %, level shifts 100 %, drift 97 %, stuck sensors 100 % and noise
bursts 100 %. Drift is the slow one: about 170 samples on average.

**Read this with care:** the data is synthetic and the detector's model has the same structure as
the simulator, so this is the easy case. The simulator makes every run a slightly different unit
(gain, lag and offset vary), so the model is never exact, but real telemetry would need
recalibration. Limits are listed in [docs/EVALUATION.md](docs/EVALUATION.md).

## How it works

Each sensor gets a **digital twin**: a first-order lag driven by the commanded throttle. The
measurement minus the twin is the residual: what is left once ramps, setpoint steps and sensor
lag are explained. The residual is whitened (AR(1)) and fed to four streaming detectors:

| Detector | Catches |
|---|---|
| spike: `abs(z)` above a threshold | spikes, abrupt jumps |
| two-sided CUSUM | level shifts, drift |
| flatline: almost no movement over a window | stuck sensor |
| windowed mean of `z²` (clipped) | noise burst |

Flags from one channel that are close in time are merged into one event with start, end, severity
and the detectors that fired.

Why a twin and not a rolling z-score? The throttle steps down and up in the middle of every run.
Every channel moves, nothing is wrong. A detector without the throttle flags it (precision 33 %
in the table above). The twin is also *open loop*: it never reads past measurements, so a drift
cannot be absorbed by the model.

## Pipeline

```
producer ──> telemetry.raw ──> detector ──> telemetry.anomalies ──> alert sink ──> SQLite + HTTP API
(simulator)       │                │
                  └─ invalid ──> telemetry.dead-letter
```

- Messages are keyed by bench, so one bench stays in one partition and in order.
- **At-least-once**: the detector flushes its results, then commits the input offsets. Event ids are
  deterministic, so the sink drops duplicates and never moves an event backwards.
- Bad input (not JSON, missing channel, `NaN`, out of order) goes to a **dead-letter topic** with the
  reason and position. The service keeps running.
- Missing frames or a restart reset the twin, which then ignores itself for `5 × tau` samples while
  it converges, so a restart mid-run raises no false alarm.

Full description and failure behaviour: [docs/PIPELINE.md](docs/PIPELINE.md).

## Run it

Everything in Docker (Kafka, detector, alert API, and a producer replaying three benches):

```bash
docker compose --profile demo up --build
curl localhost:8000/events?limit=5
curl localhost:8000/metrics
```

The dashboard, without Kafka:

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
streamlit run app.py
```

Tests (unit tests need nothing; the pipeline tests need a broker):

```bash
pytest -q
docker compose up -d --wait kafka
KAFKA_BOOTSTRAP=localhost:9094 pytest -q tests/pipeline
```

Reproduce the calibration, tuning and evaluation:

```bash
PYTHONPATH=src python scripts/fit_calibration.py
PYTHONPATH=src python scripts/tune.py
PYTHONPATH=src:scripts python scripts/evaluate.py
```

## Layout

```
src/tad/
  signals.py       simulator: five channels, five anomaly types, labels
  calibration.py   fits the digital twin of each channel from clean runs
  detectors.py     streaming detectors and event grouping (pure Python, no I/O)
  evaluate.py      event-level scoring, baselines
  pipeline/        Kafka producer, detector service, alert sink, SQLite store
app.py             Streamlit dashboard
models/            fitted calibration and tuned thresholds
docs/              plan, pipeline, evaluation
tests/             unit tests and Kafka integration tests
```

## Stack

Python 3.12, NumPy, SciPy, Apache Kafka 4 (KRaft) with `confluent-kafka`, FastAPI, SQLite,
Streamlit, pytest, Docker Compose, GitHub Actions.

All data is synthetic. No company data, names or branding are used.

## License

MIT
