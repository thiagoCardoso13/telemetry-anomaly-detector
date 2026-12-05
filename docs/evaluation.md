# Evaluation on the training seeds

These are the seeds the thresholds were tuned on (`scripts/tune.py`, seeds 3000-3015), so the
numbers are optimistic. The honest numbers are in [final_test.md](final_test.md).

| Method | Recall | Precision | F1 | Mean delay (samples) | False events / 10k samples |
|---|---:|---:|---:|---:|---:|
| Fixed limits (clean min/max ± 2σ) | 21% | 100% | 0.35 | 83.5 | 0.0 |
| Rolling z-score on raw values | 89% | 34% | 0.49 | 93.0 | 9.6 |
| Digital twin + CUSUM (this project) | 98% | 100% | 0.99 | 53.9 | 0.0 |

## Per anomaly type (digital twin + CUSUM)

| Anomaly | Labelled | Detected | Recall | Mean delay (samples) | Typed correctly |
|---|---:|---:|---:|---:|---:|
| spike | 32 | 31 | 97% | 0.2 | 71% |
| level_shift | 32 | 31 | 97% | 11.4 | 23% |
| drift | 32 | 32 | 100% | 194.6 | 91% |
| stuck | 16 | 16 | 100% | 5.9 | 100% |
| noise_burst | 16 | 16 | 100% | 6.5 | 100% |
| **all** | 128 | 126 | **98%** | 53.9 | 71% |

Precision **100%** (163 of 163 events), F1 **0.99**, false events per 10,000 samples **0.0** (16 runs, 320,000 samples).
