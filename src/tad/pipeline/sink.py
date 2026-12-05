"""Alert sink: consumes anomaly events into SQLite and serves them over HTTP."""

from __future__ import annotations

import json
import logging
import os
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query

from tad.pipeline.kafka_io import Topics, ensure_topics, make_consumer, topics_from_env
from tad.pipeline.store import EventStore

log = logging.getLogger("tad.sink")
GROUP = "alert-sink"


class SinkConsumer:
    """Reads the anomalies topic and writes every event to the store."""

    def __init__(self, store: EventStore, topics: Topics, consumer=None):
        self.store, self.topics = store, topics
        self.consumer = consumer or make_consumer(GROUP)
        self.received = self.invalid = 0

    def run(self, stop: threading.Event, batch_size: int = 200, timeout: float = 0.5) -> None:
        self.consumer.subscribe([self.topics.anomalies])
        try:
            while not stop.is_set():
                messages = self.consumer.consume(batch_size, timeout)
                if not messages:
                    continue
                for message in messages:
                    if message.error() is not None:
                        continue
                    self._handle(message.value())
                self.consumer.commit(asynchronous=False)
        finally:
            self.consumer.close()

    def _handle(self, payload: bytes) -> None:
        try:
            raw = json.loads(payload)
            self.store.upsert(raw)
            self.received += 1
        except (ValueError, KeyError, TypeError) as exc:
            self.invalid += 1
            log.warning("ignoring malformed event: %s", exc)


def create_app(store: EventStore | None = None, consumer: SinkConsumer | None = None) -> FastAPI:
    store = store or EventStore(os.environ.get("TAD_DB", "events.db"))
    stop = threading.Event()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        thread = None
        if consumer is not None:
            thread = threading.Thread(target=consumer.run, args=(stop,), daemon=True)
            thread.start()
        yield
        stop.set()
        if thread is not None:
            thread.join(timeout=10)

    app = FastAPI(title="Telemetry anomaly alerts", lifespan=lifespan)

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    @app.get("/events")
    def list_events(
        bench: str | None = None,
        status: str | None = Query(None, pattern="^(open|closed)$"),
        channel: str | None = None,
        limit: int = Query(100, ge=1, le=1000),
        offset: int = Query(0, ge=0),
    ) -> list[dict]:
        return store.list(bench, status, channel, limit, offset)

    @app.get("/events/{event_id}")
    def get_event(event_id: str) -> dict:
        event = store.get(event_id)
        if event is None:
            raise HTTPException(404, "event not found")
        return event

    @app.get("/metrics")
    def metrics() -> dict:
        out = {"events": store.counts()}
        if consumer is not None:
            out["received"] = consumer.received
            out["malformed"] = consumer.invalid
        return out

    return app


def app_from_env() -> FastAPI:
    store = EventStore(os.environ.get("TAD_DB", "events.db"))
    topics = topics_from_env()
    ensure_topics(topics)
    return create_app(store, SinkConsumer(store, topics))
