import os
import uuid

import pytest

from tad.pipeline.kafka_io import Topics, ensure_topics


def pytest_collection_modifyitems(config, items):
    if os.environ.get("KAFKA_BOOTSTRAP"):
        return
    skip = pytest.mark.skip(reason="set KAFKA_BOOTSTRAP to run the integration tests")
    for item in items:
        if "integration" in item.keywords:
            item.add_marker(skip)


@pytest.fixture
def topics():
    """Fresh topics for each test, so tests do not see each other's messages."""
    t = Topics(prefix=f"t{uuid.uuid4().hex[:8]}.")
    ensure_topics(t, partitions=2)
    return t
