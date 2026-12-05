"""Integration tests against a real Kafka broker (set KAFKA_BOOTSTRAP, e.g. localhost:9094)."""

import json
import threading
import time
import uuid

import pytest
from fastapi.testclient import TestClient

from tad.detectors import Event
from tad.frames import frames_from_run
from tad.pipeline.detector_service import DetectorService
from tad.pipeline.kafka_io import make_consumer, make_producer
from tad.pipeline.producer import publish_runs
from tad.pipeline.sink import SinkConsumer, create_app
from tad.pipeline.store import EventStore
from tad.signals import Anomaly, generate_run

pytestmark = pytest.mark.integration

LEVEL_SHIFT = Anomaly("level_shift", "flow_rate", 1000, 1200, 8.0)


class Running:
    """A service running in a background thread."""

    def __init__(self, service):
        self.service = service
        self.stop = threading.Event()
        self.thread = threading.Thread(target=service.run, args=(self.stop,), daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.shutdown()

    def shutdown(self):
        self.stop.set()
        self.thread.join(timeout=30)
        assert not self.thread.is_alive(), "service did not stop"


def detector(topics, calibration, params, group=None):
    consumer = make_consumer(group or f"test-{uuid.uuid4().hex[:8]}")
    return DetectorService(calibration, params, topics, consumer, make_producer())


def collect(topic, done, timeout=60.0):
    """Read a topic from the start until `done(messages)` is true."""
    consumer = make_consumer(f"reader-{uuid.uuid4().hex[:8]}")
    consumer.subscribe([topic])
    messages, deadline = [], time.monotonic() + timeout
    try:
        while time.monotonic() < deadline:
            for m in consumer.consume(100, 0.5):
                if m.error() is None:
                    messages.append(json.loads(m.value()))
            if done(messages):
                return messages
    finally:
        consumer.close()
    return messages


def wait_for(condition, timeout=60.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.2)
    return False


def closed_for(channel):
    return lambda msgs: any(m["channel"] == channel and m["status"] == "closed" for m in msgs)


def test_an_injected_anomaly_comes_out_of_the_anomalies_topic(topics, calibration, params):
    run = generate_run(5000, n=1800, anomalies=(LEVEL_SHIFT,))
    producer = make_producer()
    publish_runs(producer, topics, {"bench-1": run})
    with Running(detector(topics, calibration, params)):
        events = collect(topics.anomalies, closed_for("flow_rate"))
    hits = [e for e in events if e["channel"] == "flow_rate" and e["status"] == "closed"]
    assert hits, events
    assert hits[0]["bench"] == "bench-1" and hits[0]["start"] - 1000 <= 10
    assert Event.from_dict(hits[0]).id == hits[0]["id"]


def test_two_benches_are_detected_independently(topics, calibration, params):
    a = generate_run(5001, n=1800, anomalies=(LEVEL_SHIFT,))
    b = generate_run(5002, n=1800, anomalies=(Anomaly("stuck", "vibration", 900, 1100),))
    publish_runs(make_producer(), topics, {"bench-a": a, "bench-b": b})
    with Running(detector(topics, calibration, params)):
        events = collect(
            topics.anomalies,
            lambda m: closed_for("flow_rate")(m) and closed_for("vibration")(m),
        )
    flow = [e for e in events if e["channel"] == "flow_rate" and e["start"] >= 900]
    vibration = [e for e in events if e["channel"] == "vibration" and e["start"] >= 800]
    assert {e["bench"] for e in flow} == {"bench-a"}
    assert {e["bench"] for e in vibration} == {"bench-b"}


def test_bad_messages_go_to_the_dead_letter_topic_and_the_service_keeps_going(
    topics, calibration, params
):
    run = generate_run(5003, n=1800, anomalies=(LEVEL_SHIFT,))
    producer = make_producer()
    producer.produce(topics.raw, key=b"bench-1", value=b"this is not json")
    producer.produce(topics.raw, key=b"bench-1", value=b'{"bench":"bench-1","t":1}')
    producer.produce(topics.raw, key=b"bench-1", value=b"")
    producer.flush()
    publish_runs(producer, topics, {"bench-1": run})
    with Running(detector(topics, calibration, params)):
        dead = collect(topics.dead_letter, lambda m: len(m) >= 3)
        events = collect(topics.anomalies, closed_for("flow_rate"))
    assert len(dead) == 3
    assert all(d["reason"].startswith("invalid_frame") for d in dead)
    assert {"topic", "partition", "offset", "payload"} <= set(dead[0])
    assert any(e["channel"] == "flow_rate" for e in events)


def test_an_out_of_order_frame_is_dead_lettered(topics, calibration, params):
    run = generate_run(5004, n=600, anomalies=())
    frames = list(frames_from_run(run, "bench-1"))
    producer = make_producer()
    for f in frames[:300] + [frames[100]] + frames[300:]:
        producer.produce(topics.raw, key=b"bench-1", value=f.to_json())
    producer.flush()
    with Running(detector(topics, calibration, params)) as running:
        dead = collect(topics.dead_letter, lambda m: len(m) >= 1)
        assert wait_for(lambda: running.service.stats.frames >= 601)
    assert dead[0]["reason"].startswith("out_of_order")


def test_restart_resumes_from_the_committed_offset_without_loss_or_replay(
    topics, calibration, params
):
    run = generate_run(5005, n=1800, anomalies=(LEVEL_SHIFT,))
    frames = list(frames_from_run(run, "bench-1"))
    producer = make_producer()
    for f in frames[:800]:
        producer.produce(topics.raw, key=b"bench-1", value=f.to_json())
    producer.flush()

    group = f"restart-{uuid.uuid4().hex[:8]}"
    first = detector(topics, calibration, params, group)
    with Running(first):
        assert wait_for(lambda: first.stats.frames >= 800)
    assert first.stats.frames == 800

    for f in frames[800:]:
        producer.produce(topics.raw, key=b"bench-1", value=f.to_json())
    producer.flush()
    second = detector(topics, calibration, params, group)
    with Running(second):
        assert wait_for(lambda: second.stats.frames >= 1000)
        events = collect(topics.anomalies, closed_for("flow_rate"))
    assert second.stats.frames == 1000  # only the frames after the committed offset
    assert any(e["channel"] == "flow_rate" and e["status"] == "closed" for e in events)


def test_events_reach_the_alert_api_through_kafka(topics, calibration, params):
    run = generate_run(5006, n=1800, anomalies=(LEVEL_SHIFT,))
    publish_runs(make_producer(), topics, {"bench-1": run})
    store = EventStore()
    sink = SinkConsumer(store, topics, make_consumer(f"sink-{uuid.uuid4().hex[:8]}"))
    app = create_app(store, sink)
    with Running(detector(topics, calibration, params)), TestClient(app) as client:
        assert wait_for(
            lambda: any(
                e["channel"] == "flow_rate" and e["status"] == "closed"
                for e in client.get("/events").json()
            )
        )
        body = client.get("/events", params={"channel": "flow_rate"}).json()
        assert client.get(f"/events/{body[0]['id']}").status_code == 200
        assert client.get("/metrics").json()["received"] >= 1
