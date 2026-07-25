import json
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

st.set_page_config(page_title="EcoLoop AI", layout="wide")
st.title("EcoLoop AI | Grid-Aware Building Agent")
path = Path("outputs/latest")
if not (path / "metrics.json").exists():
    st.info("Run `python -m ecoloop.run --days 7` first."); st.stop()
metrics = json.loads((path / "metrics.json").read_text())
cols = st.columns(4)
cols[0].metric("Energy reduction", f"{metrics['energy_reduction_pct']}%")
cols[1].metric("Carbon avoided", f"{metrics['carbon_avoided_kg']} kg")
cols[2].metric("Cost saved", f"${metrics['cost_saved']}")
cols[3].metric("Comfort violations", metrics['agent']['occupied_comfort_violation_zone_hours'])
comparison = pd.DataFrame([metrics['baseline'], metrics['agent']])[['mode', 'total_kwh', 'total_cost', 'total_co2_kg']]
st.plotly_chart(px.bar(comparison, x='mode', y='total_kwh', color='mode', title='Baseline vs closed-loop energy'), use_container_width=True)
telemetry = pd.read_csv(path / "telemetry.csv")
st.plotly_chart(px.line(telemetry, x='hour', y='temperature_c', color='zone', title='Zone temperature telemetry'), use_container_width=True)
st.subheader("Explainable decision ledger")
ledger = [json.loads(x) for x in (path / "decision_ledger.jsonl").read_text().splitlines()]
st.dataframe(pd.DataFrame(ledger).tail(25), use_container_width=True)
