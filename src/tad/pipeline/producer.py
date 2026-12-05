"""Replay simulated benches into the raw telemetry topic."""

from __future__ import annotations

import argparse
import json
import logging
import time
from pathlib import Path

from tad.frames import frames_from_run
from tad.pipeline.kafka_io import (
    Topics,
    configure_logging,
    ensure_topics,
    make_producer,
    topics_from_env,
)
from tad.signals import generate_run

log = logging.getLogger("tad.producer")


def publish_runs(producer, topics: Topics, runs: dict, rate: float = 0.0) -> int:
    """Publish several benches interleaved, one frame per bench per tick.

    `rate` is frames per second per bench (0 = as fast as possible).
    """
    streams = {bench: frames_from_run(run, bench) for bench, run in runs.items()}
    sent = ticks = 0
    began = time.monotonic()
    while streams:
        for bench in list(streams):
            frame = next(streams[bench], None)
            if frame is None:
                del streams[bench]
                continue
            producer.produce(topics.raw, key=bench.encode(), value=frame.to_json())
            sent += 1
            producer.poll(0)
        ticks += 1
        if rate and ticks % 10 == 0:
            ahead = ticks / rate - (time.monotonic() - began)
            if ahead > 0:
                time.sleep(ahead)
    producer.flush()
    return sent


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--benches", type=int, default=2)
    parser.add_argument("--seed", type=int, default=9000, help="seed of the first bench")
    parser.add_argument("--samples", type=int, default=4000)
    parser.add_argument("--rate", type=float, default=0.0, help="frames per second per bench")
    parser.add_argument("--labels", type=Path, help="write the ground-truth labels here")
    args = parser.parse_args()

    configure_logging()
    topics = topics_from_env()
    ensure_topics(topics)
    producer = make_producer()
    runs = {
        f"bench-{i + 1}": generate_run(args.seed + i, n=args.samples) for i in range(args.benches)
    }
    labels = {bench: [vars(a) for a in run.anomalies] for bench, run in runs.items()}
    for bench, run in runs.items():
        log.info("%s: %d labelled anomalies", bench, len(run.anomalies))
    sent = publish_runs(producer, topics, runs, args.rate)
    log.info("published %d frames", sent)
    if args.labels:
        args.labels.write_text(json.dumps(labels, indent=2))


if __name__ == "__main__":
    main()
