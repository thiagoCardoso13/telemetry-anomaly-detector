import pytest
from fastapi.testclient import TestClient

from tad.pipeline.kafka_io import Topics
from tad.pipeline.sink import SinkConsumer, create_app
from tad.pipeline.store import EventStore


def event(status="open", end=100, severity=1.2, id_="b:c:90"):
    return {
        "id": id_, "bench": "b", "channel": "flow_rate", "start": 90, "end": end,
        "detectors": ["spike"], "severity": severity, "status": status, "kind_guess": "spike",
        "bias": 0.1, "onset_spike": True,
    }  # fmt: skip


def test_new_then_update_then_final():
    store = EventStore()
    assert store.upsert(event("open")) == "new"
    assert store.upsert(event("closed", end=120, severity=2.0)) == "updated"
    row = store.get("b:c:90")
    assert row["status"] == "closed" and row["end"] == 120 and row["severity"] == 2.0
    assert row["updates"] == 2


def test_redelivery_cannot_reopen_or_change_a_closed_event():
    store = EventStore()
    store.upsert(event("open"))
    store.upsert(event("closed", end=120, severity=2.0))
    assert store.upsert(event("open", end=100)) == "ignored"
    assert store.upsert(event("closed", end=120, severity=2.0)) == "ignored"
    row = store.get("b:c:90")
    assert row["status"] == "closed" and row["end"] == 120 and row["updates"] == 2


def test_duplicate_open_is_harmless():
    store = EventStore()
    store.upsert(event("open"))
    store.upsert(event("open"))
    assert len(store.list()) == 1


def test_severity_only_goes_up():
    store = EventStore()
    store.upsert(event("open", severity=3.0))
    store.upsert(event("closed", severity=1.0))
    assert store.get("b:c:90")["severity"] == 3.0


def test_list_filters_and_paging():
    store = EventStore()
    for i in range(5):
        e = event("closed", id_=f"b:c:{i}")
        e["start"] = i
        store.upsert(e)
    other = event("open", id_="x:c:1")
    other["bench"] = "x"
    store.upsert(other)
    assert len(store.list()) == 6
    assert len(store.list(bench="b")) == 5
    assert len(store.list(status="open")) == 1
    assert len(store.list(limit=2, offset=1)) == 2
    assert store.counts() == {"open": 1, "closed": 5}


@pytest.fixture
def client():
    store = EventStore()
    store.upsert(event("closed"))
    return TestClient(create_app(store))


def test_api_endpoints(client):
    assert client.get("/health").json() == {"status": "ok"}
    body = client.get("/events").json()
    assert len(body) == 1 and body[0]["detectors"] == ["spike"]
    assert client.get("/events/b:c:90").json()["channel"] == "flow_rate"
    assert client.get("/events/nope").status_code == 404
    assert client.get("/events", params={"status": "bogus"}).status_code == 422
    assert client.get("/events", params={"limit": 0}).status_code == 422
    assert client.get("/metrics").json() == {"events": {"open": 0, "closed": 1}}


def test_sink_ignores_malformed_messages():
    class Fake:
        pass

    sink = SinkConsumer(EventStore(), Topics(), consumer=Fake())
    for payload in (b"not json", b"{}", b"[]", b'{"id": 1}'):
        sink._handle(payload)
    assert sink.invalid == 4 and sink.received == 0
