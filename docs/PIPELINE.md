# Pipeline

```
producer ──> telemetry.raw ──> detector ──> telemetry.anomalies ──> alert sink ──> SQLite + HTTP API
(simulator)       │                │
                  └─ invalid ──> telemetry.dead-letter
```

## Topics

| Topic | Key | Partitions | Value |
|---|---|---:|---|
| `telemetry.raw` | bench id | 3 | one frame: `{bench, t, cmd, values{channel: number}}` |
| `telemetry.anomalies` | bench id | 3 | an event: `{id, bench, channel, start, end, detectors, severity, status, ...}` |
| `telemetry.dead-letter` | bench id | 1 | `{reason, topic, partition, offset, payload}` |

The broker runs with topic auto-creation **off**; every service declares the topics it needs at
startup (`ensure_topics`).

A bench always lands in one partition, so its frames stay in order and one detector instance holds
all the state of that bench. More benches can be spread over more instances of the same consumer
group.

## Delivery

- The producer is idempotent (`enable.idempotence`, `acks=all`).
- The detector reads a batch, produces the events, **flushes the producer, then commits the input
  offsets**. A crash between flush and commit re-reads the batch: delivery is at-least-once.
- Event ids are deterministic (`bench:channel:start_sample`). The sink stores one row per id and
  never moves backwards (`closed` is final), so redelivery changes nothing.
- An event is published twice: `open` at the first flag and `closed` once the channel has been quiet
  for `merge_gap` samples.

## What happens when things go wrong

| Situation | Behaviour |
|---|---|
| Message is not JSON, a field is missing, a value is `NaN` or out of range | dead-letter with the reason and the original position; the service goes on |
| Frame arrives with `t` not greater than the last one of its bench | dead-letter (`out_of_order`) |
| Frames are missing (`t` jumps) | open events are closed and the digital twin restarts from the next measurement |
| Detector restarts | state is lost; the twin starts at the first measurement and is ignored for `5 x tau` samples while it converges, so a restart in the middle of a run raises no false alarm |
| Partition moves to another instance | open events are closed and the state of that instance is dropped (`on_revoke`) |
| Sink receives a malformed event | counted and skipped |

## Known limits

- State lives in memory. A restart costs about 75 samples of blind time per channel. Persisting the
  twin state would remove that, at the price of a state store.
- An `open` event whose detector dies before closing it stays `open` in the sink. A production
  system would age these out.
- One broker, no replication, no authentication: this is a local and demo setup.
- The twin is calibrated offline. Real sensors drift away from their calibration; see
  [EVALUATION.md](EVALUATION.md).
