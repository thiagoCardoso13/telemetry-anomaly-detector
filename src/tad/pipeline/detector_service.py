"""Consume telemetry frames, run the detector, produce anomaly events.

Delivery is at-least-once: offsets are committed only after the events of the batch have been
delivered to the broker. After a crash the batch is read again, and the sink drops the duplicate
events because their ids are deterministic.

Bad input never stops the service: a frame that cannot be parsed, or that arrives out of order,
goes to the dead-letter topic with the reason and its position.
"""

from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass, field

from confluent_kafka import Consumer, KafkaError, Message, Producer

from tad.calibration import Calibration
from tad.detectors import BenchDetector, Event, Params
from tad.frames import Frame, InvalidFrame
from tad.pipeline.kafka_io import (
    Topics,
    configure_logging,
    ensure_topics,
    make_consumer,
    make_producer,
    stop_on_signals,
    topics_from_env,
)

log = logging.getLogger("tad.detector")
GROUP = "anomaly-detector"


@dataclass
class Stats:
    frames: int = 0
    events: int = 0
    dead_letters: int = 0
    batches: int = 0


@dataclass
class DetectorService:
    calibration: Calibration
    params: Params
    topics: Topics
    consumer: Consumer
    producer: Producer
    stats: Stats = field(default_factory=Stats)
    benches: dict[str, BenchDetector] = field(default_factory=dict)

    def run(self, stop: threading.Event, batch_size: int = 200, timeout: float = 0.5) -> None:
        self.consumer.subscribe([self.topics.raw], on_revoke=self._on_revoke)
        log.info("detector started: topic=%s group=%s", self.topics.raw, GROUP)
        try:
            while not stop.is_set():
                messages = self.consumer.consume(batch_size, timeout)
                if not messages:
                    continue
                self.handle_batch(messages)
        finally:
            self._close_all()
            self.producer.flush(10)
            self.consumer.close()
            log.info("detector stopped: %s", self.stats)

    def handle_batch(self, messages: list[Message]) -> None:
        for message in messages:
            error = message.error()
            if error is not None:
                if error.code() != KafkaError._PARTITION_EOF:
                    log.warning("consumer error: %s", error)
                continue
            self._handle(message)
        # results must be on the broker before the input offsets move
        remaining = self.producer.flush(30)
        if remaining:
            raise RuntimeError(f"{remaining} results were not delivered; not committing")
        self.consumer.commit(asynchronous=False)
        self.stats.batches += 1

    def _handle(self, message: Message) -> None:
        self.stats.frames += 1
        try:
            frame = Frame.from_json(message.value() or b"")
        except InvalidFrame as exc:
            self._dead_letter(message, f"invalid_frame: {exc}")
            return
        detector = self.benches.get(frame.bench)
        if detector is None:
            detector = self.benches[frame.bench] = BenchDetector(
                frame.bench, self.calibration, self.params
            )
        try:
            events = detector.update(frame)
        except ValueError as exc:
            self._dead_letter(message, f"out_of_order: {exc}")
            return
        for event in events:
            self._emit(event)

    def _emit(self, event: Event) -> None:
        self.producer.produce(
            self.topics.anomalies,
            key=event.bench.encode(),
            value=json.dumps(event.to_dict(), separators=(",", ":")).encode(),
        )
        self.stats.events += 1
        self.producer.poll(0)

    def _dead_letter(self, message: Message, reason: str) -> None:
        raw = message.value() or b""
        body = {
            "reason": reason,
            "topic": message.topic(),
            "partition": message.partition(),
            "offset": message.offset(),
            "payload": raw[:2000].decode("utf-8", errors="replace"),
        }
        self.producer.produce(
            self.topics.dead_letter,
            key=message.key(),
            value=json.dumps(body, separators=(",", ":")).encode(),
        )
        self.stats.dead_letters += 1
        log.warning(
            "dead letter: %s (partition %s offset %s)", reason, body["partition"], body["offset"]
        )
        self.producer.poll(0)

    def _on_revoke(self, consumer: Consumer, partitions) -> None:
        """Partitions are moving to another instance: close open events and forget the state."""
        self._close_all()
        self.producer.flush(10)
        self.benches.clear()

    def _close_all(self) -> None:
        for detector in self.benches.values():
            for event in detector.flush():
                self._emit(event)


def main() -> None:
    from tad.config import default_calibration, default_params

    configure_logging()
    stop = threading.Event()
    stop_on_signals(stop)
    topics = topics_from_env()
    ensure_topics(topics)
    service = DetectorService(
        default_calibration(),
        default_params(),
        topics,
        make_consumer(GROUP),
        make_producer(),
    )
    service.run(stop)


if __name__ == "__main__":
    main()
