"""Small helpers around confluent-kafka: configuration, topics, shutdown."""

from __future__ import annotations

import logging
import os
import signal
import threading
from dataclasses import dataclass

from confluent_kafka import Consumer, Producer
from confluent_kafka.admin import AdminClient, NewTopic

log = logging.getLogger("tad")


def bootstrap() -> str:
    return os.environ.get("KAFKA_BOOTSTRAP", "localhost:9094")


@dataclass(frozen=True)
class Topics:
    prefix: str = ""

    @property
    def raw(self) -> str:
        return f"{self.prefix}telemetry.raw"

    @property
    def anomalies(self) -> str:
        return f"{self.prefix}telemetry.anomalies"

    @property
    def dead_letter(self) -> str:
        return f"{self.prefix}telemetry.dead-letter"


def topics_from_env() -> Topics:
    return Topics(os.environ.get("TAD_TOPIC_PREFIX", ""))


def ensure_topics(topics: Topics, servers: str | None = None, partitions: int = 3) -> None:
    """Create the three topics if they do not exist (the broker has auto-create off)."""
    admin = AdminClient({"bootstrap.servers": servers or bootstrap()})
    wanted = [
        NewTopic(topics.raw, partitions, 1),
        NewTopic(topics.anomalies, partitions, 1),
        NewTopic(topics.dead_letter, 1, 1),
    ]
    for name, future in admin.create_topics(wanted).items():
        try:
            future.result(timeout=30)
        except Exception as exc:  # noqa: BLE001 - "already exists" is the normal case
            if "TOPIC_ALREADY_EXISTS" not in str(exc):
                raise RuntimeError(f"cannot create topic {name}: {exc}") from exc


def make_producer(servers: str | None = None) -> Producer:
    return Producer(
        {
            "bootstrap.servers": servers or bootstrap(),
            "enable.idempotence": True,
            "acks": "all",
            "linger.ms": 5,
            "compression.type": "lz4",
        }
    )


def make_consumer(group: str, servers: str | None = None) -> Consumer:
    return Consumer(
        {
            "bootstrap.servers": servers or bootstrap(),
            "group.id": group,
            "enable.auto.commit": False,  # commit only after the result has been produced
            "auto.offset.reset": "earliest",
            "session.timeout.ms": 10_000,
        }
    )


def stop_on_signals(stop: threading.Event) -> None:
    """Set `stop` on SIGINT/SIGTERM so a service can finish its batch and exit cleanly."""
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())


def configure_logging() -> None:
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
