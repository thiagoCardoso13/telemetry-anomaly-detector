"""Streamlit demo: replay a synthetic test run and watch the detector work.

The page runs the same detector code as the Kafka pipeline, in-process. All data is synthetic.
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

import altair as alt  # noqa: E402
import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402

from tad.config import default_calibration, default_params  # noqa: E402
from tad.detectors import detect_run  # noqa: E402
from tad.evaluate import score  # noqa: E402
from tad.explain import trace  # noqa: E402
from tad.frames import frames_from_run  # noqa: E402
from tad.signals import ANOMALY_KINDS, CHANNEL_NAMES, CHANNELS, Anomaly, generate_run  # noqa: E402

LINE, DETECTED, TRUTH = "#257de0", "#f47230", "#ec4647"
DURATION = {"spike": 2, "level_shift": 200, "drift": 350, "stuck": 120, "noise_burst": 80}
HELP = {
    "spike": "a few samples far from the trend",
    "level_shift": "the mean jumps and stays",
    "drift": "the mean ramps slowly",
    "stuck": "the sensor freezes",
    "noise_burst": "the noise grows",
}

st.set_page_config(page_title="Telemetry anomaly detector", layout="wide")
calibration, params = default_calibration(), default_params()


@st.cache_data(show_spinner=False)
def run_scenario(seed: int, injected: tuple | None):
    anomalies = None if injected is None else (Anomaly(*injected),)
    run = generate_run(seed, anomalies=anomalies)
    events = detect_run(frames_from_run(run), calibration, params)
    return run, events


def channel_chart(run, events, channel, upto):
    j = CHANNEL_NAMES.index(channel)
    unit = CHANNELS[j].unit
    frame = pd.DataFrame({"t": range(upto), "value": run.values[:upto, j]})
    lo, hi = float(run.values[:, j].min()), float(run.values[:, j].max())
    span = (hi - lo) or 1.0
    y_scale = alt.Scale(domain=[lo - 0.09 * span, hi + 0.04 * span], nice=False)
    truth = pd.DataFrame(
        [
            {
                "start": a.start,
                "end": min(a.end, upto),
                "kind": a.kind,
                "lo": lo - 0.09 * span,
                "hi": hi + 0.04 * span,
            }
            for a in run.anomalies
            if a.channel == channel and a.start < upto
        ],
        columns=["start", "end", "kind", "lo", "hi"],
    )
    found = pd.DataFrame(
        [
            {
                "start": e.start,
                "end": max(e.end, e.start + 3),
                "lo": lo - 0.06 * span,
                "hi": lo - 0.01 * span,
                "what": f"{e.kind_guess} ({', '.join(e.detectors)})",
            }
            for e in events
            if e.channel == channel and e.start < upto
        ],
        columns=["start", "end", "lo", "hi", "what"],
    )
    x = alt.X("t:Q", title="sample", scale=alt.Scale(domain=[0, run.n]))
    line = (
        alt.Chart(frame)
        .mark_line(color=LINE, strokeWidth=1.5)
        .encode(x=x, y=alt.Y("value:Q", title=unit, scale=y_scale))
    )
    band = (
        alt.Chart(truth)
        .mark_rect(color=TRUTH, opacity=0.18)
        .encode(
            x="start:Q",
            x2="end:Q",
            y=alt.Y("lo:Q", scale=y_scale),
            y2="hi:Q",
            tooltip=["kind", "start", "end"],
        )
    )
    marks = (
        alt.Chart(found)
        .mark_rect(color=DETECTED, opacity=0.95)
        .encode(
            x="start:Q",
            x2="end:Q",
            y=alt.Y("lo:Q", scale=y_scale),
            y2="hi:Q",
            tooltip=["what", "start", "end"],
        )
    )
    return (band + line + marks).properties(height=190)


st.title("Telemetry anomaly detector")
st.caption(
    "Synthetic test-bench telemetry. Red bands are the injected anomalies (ground truth); "
    "orange strips are what the detector flagged."
)

with st.sidebar:
    st.header("Scenario")
    mode = st.radio("Run", ["Random anomalies", "Inject one anomaly"])
    seed = st.number_input("Seed", 0, 99_999, 9000, help="Same seed, same run.")
    injected = None
    if mode == "Inject one anomaly":
        kind = st.selectbox(
            "Type", ANOMALY_KINDS, format_func=lambda k: f"{k} - {HELP[k]}", key="kind"
        )
        channel = st.selectbox("Channel", CHANNEL_NAMES)
        start = st.slider("Start (sample)", 400, 3500, 1500, step=50)
        duration = st.slider("Duration (samples)", 1, 500, DURATION[kind], key=f"duration_{kind}")
        magnitude = 0.0
        if kind != "stuck":
            magnitude = st.slider("Size (x noise sigma)", 2.0, 14.0, 6.0, step=0.5)
        sign = st.radio("Direction", [1, -1], format_func=lambda s: "up" if s > 0 else "down")
        injected = (kind, channel, start, start + duration, magnitude, sign)

run, events = run_scenario(int(seed), injected)
upto = st.slider("Replay position (sample)", 600, run.n, run.n, step=50)

tab_run, tab_how, tab_eval = st.tabs(["Replay", "How it works", "Evaluation"])

with tab_run:
    visible = [e for e in events if e.start < upto]
    left, mid, right = st.columns(3)
    left.metric("Labelled anomalies", len([a for a in run.anomalies if a.start < upto]))
    mid.metric("Events flagged", len(visible))
    report = score(events, run)
    right.metric(
        "Detected", f"{sum(k.detected for k in report.kinds.values())}/{len(run.anomalies)}"
    )
    for name in CHANNEL_NAMES:
        st.markdown(f"**{name.replace('_', ' ')}** ({CHANNELS[CHANNEL_NAMES.index(name)].unit})")
        st.altair_chart(channel_chart(run, events, name, upto), use_container_width=True)
    rows = []
    for a in run.anomalies:
        hit = [
            e
            for e in events
            if e.channel == a.channel and e.end >= a.start - 10 and e.start < a.end + 30
        ]
        rows.append(
            {
                "labelled": a.kind,
                "channel": a.channel,
                "from": a.start,
                "to": a.end,
                "detected": "yes" if hit else "MISSED",
                "delay (samples)": max(0, hit[0].start - a.start) if hit else None,
                "flagged by": ", ".join(hit[0].detectors) if hit else "",
            }
        )
    st.subheader("Labelled anomalies vs. detections")
    st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)
    stray = report.false_events
    st.caption(f"Events that match no labelled anomaly in this run: {stray}.")

with tab_how:
    st.markdown(
        """
Every sensor gets a small **digital twin**: a first-order lag driven by the commanded throttle.
The difference between the measurement and the twin is what is left once ramps, setpoint steps
and sensor lag are explained. That residual is whitened and fed to four detectors:

| Detector | Catches |
|---|---|
| Spike: `abs(z)` above a threshold | spikes, abrupt jumps |
| Two-sided CUSUM | level shifts and slow drift |
| Flatline: almost no movement | stuck sensors |
| Windowed mean of `z^2` | noise bursts |

Because the twin is open loop (it never reads past measurements), a drift cannot be absorbed
by the model. The throttle is *also* what lets the detector ignore the legitimate step
down and up around samples 1800 and 2600.
"""
    )
    pick = st.selectbox("Channel", CHANNEL_NAMES, index=0, key="how_channel")
    tr = trace(run, pick, calibration, params.cusum_slack)
    j = CHANNEL_NAMES.index(pick)
    df = pd.DataFrame({"t": range(run.n), "measured": run.values[:, j], "twin": tr.twin, "z": tr.z})
    long = df.melt("t", ["measured", "twin"], var_name="series", value_name="value")
    top = (
        alt.Chart(long)
        .mark_line(strokeWidth=1.5)
        .encode(
            x="t:Q",
            y=alt.Y("value:Q", scale=alt.Scale(zero=False), title=CHANNELS[j].unit),
            color=alt.Color(
                "series:N", scale=alt.Scale(domain=["measured", "twin"], range=[LINE, DETECTED])
            ),
        )
        .properties(height=230)
    )
    bottom = (
        alt.Chart(df)
        .mark_line(color=LINE, strokeWidth=1)
        .encode(x="t:Q", y=alt.Y("z:Q", title="residual (sigma)"))
        .properties(height=190)
    )
    limit = (
        alt.Chart(pd.DataFrame({"y": [params.spike_k, -params.spike_k]}))
        .mark_rule(color=TRUTH, strokeDash=[4, 4])
        .encode(y="y:Q")
    )
    st.markdown("**Measurement and digital twin**")
    st.altair_chart(top, use_container_width=True)
    st.markdown("**Whitened residual** (in sigmas)")
    st.altair_chart(bottom + limit, use_container_width=True)
    st.caption("Dashed lines: the spike threshold. The twin follows the throttle, not the noise.")

with tab_eval:
    final = (
        (ROOT / "docs" / "final_test.md").read_text()
        if (ROOT / "docs" / "final_test.md").exists()
        else ""
    )
    if final:
        st.markdown(final.replace("# Final test", "### Final test", 1))
        table = re.findall(r"^\| (.+?) \| (\d+)% \| (\d+)% \| ([\d.]+) \|", final, re.M)
        if table:
            chart_df = pd.DataFrame([{"method": m, "F1": float(f1)} for m, _r, _p, f1 in table])
            st.markdown("**F1 on held-out runs**")
            st.altair_chart(
                alt.Chart(chart_df)
                .mark_bar(color=LINE, cornerRadiusEnd=4, size=22)
                .encode(
                    x=alt.X("F1:Q", scale=alt.Scale(domain=[0, 1])),
                    y=alt.Y("method:N", sort=None, title=None),
                )
                .properties(height=170),
                use_container_width=True,
            )
    else:
        st.info("Run scripts/final_test.py to generate the evaluation.")
    st.caption(
        "The data is synthetic and the detector's model has the same structure as the simulator, "
        "so these numbers are the easy case. Real telemetry needs recalibration."
    )
