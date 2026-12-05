# Final test on held-out seeds

Seeds 9000-9029: never used for calibration (seeds 1000-1009) or tuning (seeds 3000-3015).
Generated once, after the thresholds were frozen.

| Method | Recall | Precision | F1 | Mean delay (samples) | False events / 10k samples |
|---|---:|---:|---:|---:|---:|
| Fixed limits (clean min/max ± 2σ) | 33% | 100% | 0.50 | 109.8 | 0.0 |
| Rolling z-score on raw values | 92% | 33% | 0.49 | 101.1 | 9.9 |
| Digital twin + CUSUM (this project) | 98% | 100% | 0.99 | 47.0 | 0.0 |

## Per anomaly type (digital twin + CUSUM)

| Anomaly | Labelled | Detected | Recall | Mean delay (samples) | Typed correctly |
|---|---:|---:|---:|---:|---:|
| spike | 60 | 57 | 95% | 0.1 | 63% |
| level_shift | 60 | 60 | 100% | 7.8 | 32% |
| drift | 60 | 58 | 97% | 176.7 | 97% |
| stuck | 30 | 30 | 100% | 5.9 | 100% |
| noise_burst | 30 | 30 | 100% | 4.7 | 100% |
| **all** | 240 | 235 | **98%** | 47.0 | 73% |

Precision **100%** (290 of 291 events), F1 **0.99**, false events per 10,000 samples **0.0** (30 runs, 600,000 samples).
