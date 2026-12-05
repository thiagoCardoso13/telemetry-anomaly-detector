from pathlib import Path

from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parent.parent / "app.py")


def test_app_renders_without_errors():
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception
    assert [m.label for m in at.metric] == ["Labelled anomalies", "Events flagged", "Detected"]


def test_injecting_an_anomaly_detects_it():
    at = AppTest.from_file(APP, default_timeout=60).run()
    at.radio[0].set_value("Inject one anomaly").run()
    assert not at.exception
    at.selectbox(key="kind").select_index(3).run()  # stuck
    assert not at.exception
    assert at.metric[0].value == "1"
    assert at.metric[2].value == "1/1"
