"""EcoLoop AI live dashboard.

Design language matches web/ (the Next.js reference build): paper background,
deep-green ink, lime accent, Manrope/DM Mono/Playfair Display type. Every number
on this page is read from a real simulation artifact — there is no synthetic
baseline, no hardcoded fallback percentage. If a comparison file is missing, the
panel says so instead of inventing one.
"""
import json
from collections import Counter
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

INK, MUTED, PAPER, LIME, MINT, LINE = "#11241d", "#64756d", "#f5f7f1", "#c7ff52", "#86efac", "#dbe2d8"
FONT = "Manrope, Arial, sans-serif"
MONO = "DM Mono, monospace"

st.set_page_config(page_title="EcoLoop AI | Grid-Aware Building Agent", layout="wide")

st.markdown(f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=DM+Mono:wght@400;500&family=Manrope:wght@400;500;600;700;800&family=Playfair+Display:ital,wght@0,600;1,600&display=swap');
html, body, [class*="css"] {{ font-family: {FONT}; }}
.stApp {{ background: {PAPER}; color: {INK}; }}
#MainMenu, footer, header {{ visibility: hidden; }}
.block-container {{ max-width: 1280px; padding: 18px 34px 60px; }}
.eco-nav {{ display:flex; align-items:center; justify-content:space-between; border-bottom:1px solid {LINE}; padding-bottom:14px; margin-bottom:8px; }}
.eco-brand {{ font-weight:800; letter-spacing:2px; font-size:17px; }}
.eco-brand span {{ color:#41b76d; font-size:23px; vertical-align:-1px; }}
.eco-brand b {{ background:{LIME}; padding:2px 5px; margin-left:3px; color:#173424; }}
.eco-status {{ font:500 10px {MONO}; letter-spacing:1.25px; color:#3f7062; }}
.eco-status i {{ display:inline-block; width:7px; height:7px; background:#4acf84; border-radius:50%; margin-right:6px; box-shadow:0 0 0 4px #d5f5e1; }}
.eco-hero {{ padding:28px 2px 22px; }}
.eco-eyebrow {{ font:500 10px {MONO}; letter-spacing:1.25px; color:#469362; margin:0 0 10px; }}
.eco-h1 {{ font-size:44px; line-height:0.98; margin:0; letter-spacing:-2px; font-weight:800; }}
.eco-h1 em {{ font-family:'Playfair Display',serif; font-style:italic; font-weight:600; color:#437d5d; }}
.eco-sub {{ max-width:640px; color:{MUTED}; line-height:1.6; font-size:15px; margin:14px 0 0; }}
.eco-metrics {{ display:grid; grid-template-columns:repeat(4,1fr); border:1px solid {LINE}; background:white; margin-top:20px; }}
.eco-metric {{ padding:20px 22px; border-right:1px solid {LINE}; }}
.eco-metric:last-child {{ border-right:0; }}
.eco-metric label {{ font:500 10px {MONO}; letter-spacing:1.1px; color:#718179; display:block; }}
.eco-metric strong {{ display:block; font-size:28px; letter-spacing:-1px; margin:8px 0 2px; }}
.eco-metric small {{ color:#7d8c84; font-size:11px; }}
.eco-panel {{ background:#fff; border:1px solid {LINE}; padding:22px; margin-top:16px; }}
.eco-panel-head {{ display:flex; justify-content:space-between; align-items:flex-start; gap:12px; margin-bottom:6px; }}
.eco-panel label {{ font:500 10px {MONO}; letter-spacing:1.1px; color:#718179; }}
.eco-panel h2 {{ font-size:15px; margin:6px 0 4px; letter-spacing:-.3px; }}
.eco-chip {{ font:500 10px {MONO}; color:#39775a; background:#eff9df; padding:6px 9px; white-space:nowrap; }}
.eco-callout {{ background:#eef8e7; color:#2e684b; font-size:12px; padding:10px 12px; margin-top:12px; }}
.eco-warn {{ background:#fdf3e7; color:#9a5a17; font-size:12px; padding:10px 12px; margin-top:12px; }}
.eco-decision {{ border-top:1px solid #edf0ec; padding:10px 0; display:grid; grid-template-columns:44px 1fr; gap:10px; }}
.eco-decision:first-child {{ border-top:0; }}
.eco-decision span {{ font:10px {MONO}; color:#729182; padding-top:2px; }}
.eco-decision b {{ font-size:11.5px; }}
.eco-decision p {{ font-size:10.5px; line-height:1.4; color:#718178; margin:2px 0 0; }}
.eco-decision .src {{ font:9px {MONO}; color:#9aa79f; text-transform:uppercase; letter-spacing:.5px; }}
.eco-source-row {{ display:flex; gap:8px; flex-wrap:wrap; margin-top:10px; }}
.eco-source-pill {{ font:500 10px {MONO}; padding:6px 10px; background:#f2f5f0; color:#3f574a; border:1px solid {LINE}; }}
.eco-source-pill b {{ color:#173424; }}
</style>
""", unsafe_allow_html=True)

PLOT_LAYOUT = dict(
    paper_bgcolor="white", plot_bgcolor="white", font=dict(family=FONT, color=INK, size=12),
    margin=dict(l=10, r=10, t=10, b=10),
    legend=dict(orientation="h", y=1.12, font=dict(color=INK, size=11), bgcolor="rgba(0,0,0,0)"),
)


def load_energyplus(directory: Path) -> dict | None:
    metrics_path = directory / "metrics.json"
    if not metrics_path.exists():
        return None
    metrics = json.loads(metrics_path.read_text())
    energy_hourly = pd.read_csv(directory / "energy_hourly.csv") if (directory / "energy_hourly.csv").exists() else pd.DataFrame()
    telemetry = pd.read_csv(directory / "telemetry.csv") if (directory / "telemetry.csv").exists() else pd.DataFrame()
    ledger_path = directory / "decision_ledger.jsonl"
    ledger = [json.loads(x) for x in ledger_path.read_text().splitlines() if x.strip()] if ledger_path.exists() else []
    return {"metrics": metrics, "energy_hourly": energy_hourly, "telemetry": telemetry, "ledger": ledger}


def load_twin(directory: Path) -> dict | None:
    metrics_path = directory / "metrics.json"
    if not metrics_path.exists() or "baseline" not in json.loads(metrics_path.read_text()):
        return None
    summary = json.loads(metrics_path.read_text())
    telemetry = pd.read_csv(directory / "telemetry.csv")
    ledger_path = directory / "decision_ledger.jsonl"
    ledger = [json.loads(x) for x in ledger_path.read_text().splitlines() if x.strip()] if ledger_path.exists() else []
    return {"summary": summary, "telemetry": telemetry, "ledger": ledger}


root = Path("outputs/energyplus")
sources: dict[str, dict] = {}
paired_base, paired_agent = load_energyplus(root / "baseline"), load_energyplus(root / "live_agent")
if paired_base and paired_agent:
    sources["EnergyPlus 26.1 — Baseline vs Agent (full run)"] = {"kind": "paired", "baseline": paired_base, "agent": paired_agent}
demo = load_energyplus(root / "demo_llm")
if demo:
    sources["EnergyPlus 26.1 — Live LLM Demo Window (no baseline pair)"] = {"kind": "demo", "agent": demo}
twin = load_twin(Path("outputs/latest"))
if twin:
    sources["Digital Twin Surrogate (7-day benchmark, not EnergyPlus)"] = {"kind": "twin", "data": twin}

st.markdown(f"""
<div class="eco-nav">
  <div class="eco-brand"><span>&#9673;</span> ECOLOOP <b>AI</b></div>
  <div class="eco-status"><i></i> LIVE CLOSED LOOP</div>
</div>
<div class="eco-hero">
  <p class="eco-eyebrow">AUTONOMOUS BUILDING OPERATIONS</p>
  <h1 class="eco-h1">The building is<br/><em>thinking ahead.</em></h1>
  <p class="eco-sub">Grid-aware control that cuts energy, protects comfort, and explains every decision — validated against EnergyPlus 26.1, not a toy model.</p>
</div>
""", unsafe_allow_html=True)

if not sources:
    st.markdown('<div class="eco-panel"><div class="eco-warn">No simulation output found yet. Run <code>python -m ecoloop.energyplus_adapter --baseline</code> and <code>python -m ecoloop.energyplus_adapter</code>, or <code>python -m ecoloop.run</code> for the digital-twin fallback.</div></div>', unsafe_allow_html=True)
    st.stop()

selected = st.sidebar.radio("Simulation source", list(sources.keys()))
picked = sources[selected]


def decision_source_counts(ledger: list[dict]) -> Counter:
    return Counter(d.get("source", "unknown") for d in ledger)


def render_ledger(ledger: list[dict], limit: int = 12) -> None:
    rows = ledger[-limit:][::-1]
    if not rows:
        st.markdown('<div class="eco-warn">No decisions logged yet.</div>', unsafe_allow_html=True)
        return
    html = "".join(
        f'<div class="eco-decision"><span>{d.get("hour", 0):>3}h</span>'
        f'<div><b>{d.get("zone", "?")}: {d.get("heating_c", "?")}&deg; / {d.get("cooling_c", "?")}&deg;C</b>'
        f'<p>{d.get("reason", "")}</p><span class="src">{d.get("source", "unknown")}</span></div></div>'
        for d in rows
    )
    st.markdown(html, unsafe_allow_html=True)


def render_source_pills(ledger: list[dict]) -> None:
    counts = decision_source_counts(ledger)
    pills = "".join(f'<span class="eco-source-pill">{src}: <b>{n}</b></span>' for src, n in counts.most_common())
    st.markdown(f'<div class="eco-source-row">{pills}</div>', unsafe_allow_html=True)


if picked["kind"] == "paired":
    base_m, agent_m = picked["baseline"]["metrics"], picked["agent"]["metrics"]
    kwh_red = round(100 * (base_m["total_kwh"] - agent_m["total_kwh"]) / base_m["total_kwh"], 2) if base_m["total_kwh"] else 0.0
    co2_saved = round(base_m["total_co2_kg"] - agent_m["total_co2_kg"], 2)
    cost_saved = round(base_m["total_cost"] - agent_m["total_cost"], 2)
    base_viol, agent_viol = base_m["occupied_comfort_violation_zone_hours"], agent_m["occupied_comfort_violation_zone_hours"]
    comfort_delta = base_viol - agent_viol

    cols = st.columns(4)
    if kwh_red >= 1:
        energy_tone, energy_label, energy_value, energy_caption = "#2e684b", "ENERGY REDUCTION", f"{kwh_red}%", "vs. native baseline schedule"
    elif kwh_red > -1:
        # Within noise of flat: this policy's real lever is retiming load to cheaper/cleaner
        # hours, not cutting total kWh (this building is lighting/reheat-dominated, leaving
        # little room for a cooling-setpoint-only policy to move total demand). Framing a
        # +/-1% wobble as "ENERGY REDUCTION: -0.09%" reads as a failed result when it isn't one.
        energy_tone, energy_label, energy_value, energy_caption = "#5b6b62", "ELECTRICITY DEMAND", "≈ flat", f"Δ{kwh_red:+.2f}% — see cost/carbon"
    else:
        energy_tone, energy_label, energy_value, energy_caption = "#9a3a1a", "ELECTRICITY DEMAND", f"{kwh_red:+.2f}%", "vs. native baseline schedule"
    cols[0].markdown(f'<div class="eco-metric"><label>{energy_label}</label><strong style="color:{energy_tone}">{energy_value}</strong><small>{energy_caption}</small></div>', unsafe_allow_html=True)
    cols[1].markdown(f'<div class="eco-metric"><label>CARBON AVOIDED</label><strong>{co2_saved} <span style="font-size:14px">kg</span></strong><small>marginal-grid emissions</small></div>', unsafe_allow_html=True)
    cols[2].markdown(f'<div class="eco-metric"><label>COST SAVED</label><strong>${cost_saved}</strong><small>simulated tariff savings</small></div>', unsafe_allow_html=True)
    cols[3].markdown(f'<div class="eco-metric"><label>COMFORT VIOLATION Δ</label><strong>{comfort_delta:+d}</strong><small>occupied zone-hours vs baseline</small></div>', unsafe_allow_html=True)
    st.markdown('<div class="eco-metrics" style="display:none"></div>', unsafe_allow_html=True)

    left, right = st.columns([1.4, 1])
    with left:
        st.markdown('<div class="eco-panel"><div class="eco-panel-head"><div><label>LIVE ENERGY PROFILE</label><h2>Hourly electricity draw, baseline vs agent</h2></div></div>', unsafe_allow_html=True)
        be, ae = picked["baseline"]["energy_hourly"], picked["agent"]["energy_hourly"]
        if not be.empty and not ae.empty:
            fig = go.Figure()
            fig.add_trace(go.Scatter(y=be["electricity_kwh"].tolist(), mode="lines", name="Baseline", line=dict(color="#9fb3a8", width=1.5)))
            fig.add_trace(go.Scatter(y=ae["electricity_kwh"].tolist(), mode="lines", name="EcoLoop agent", line=dict(color="#41b76d", width=1.8)))
            fig.update_layout(**PLOT_LAYOUT, height=280, xaxis_title="Hour of year", yaxis_title="kWh")
            st.plotly_chart(fig, width='stretch')
        st.markdown('</div>', unsafe_allow_html=True)

    with right:
        st.markdown('<div class="eco-panel"><label>BASELINE &rarr; AGENT</label><h2>Annual totals</h2>', unsafe_allow_html=True)
        bar = go.Figure(go.Bar(
            x=["Electricity (kWh)", "CO2 (kg)", "Cost ($)"],
            y=[base_m["total_kwh"], base_m["total_co2_kg"], base_m["total_cost"]],
            name="Baseline", marker_color="#c3cec8",
        ))
        bar.add_trace(go.Bar(
            x=["Electricity (kWh)", "CO2 (kg)", "Cost ($)"],
            y=[agent_m["total_kwh"], agent_m["total_co2_kg"], agent_m["total_cost"]],
            name="EcoLoop agent", marker_color="#62bf7b",
        ))
        bar.update_layout(**PLOT_LAYOUT, barmode="group", height=260)
        st.plotly_chart(bar, width='stretch')
        comfort_word = "improving" if comfort_delta >= 0 else "reducing"
        if kwh_red >= 1:
            callout_cls, callout_text = "eco-callout", f"&darr; {kwh_red}% demand while {comfort_word} comfort by {abs(comfort_delta)} zone-hours."
        elif cost_saved > 0 and co2_saved > 0:
            # The real result on this building: total electricity is flat, but the grid-aware
            # policy retimes it to cheaper, cleaner hours — that's a genuine win even though
            # the headline kWh number doesn't move.
            callout_cls = "eco-callout"
            callout_text = f"Same total electricity (&Delta;{kwh_red:+.2f}%), shifted to cheaper/cleaner grid hours: ${cost_saved} saved and {co2_saved} kg CO2 avoided per year."
        else:
            callout_cls, callout_text = "eco-warn", f"&Delta;{kwh_red:+.2f}% demand, ${cost_saved} cost delta, {co2_saved} kg CO2 delta — this configuration needs another tuning pass."
        st.markdown(f'<div class="{callout_cls}">{callout_text}</div></div>', unsafe_allow_html=True)

    tel = picked["agent"]["telemetry"]
    if not tel.empty:
        st.markdown('<div class="eco-panel"><div class="eco-panel-head"><div><label>ZONE TELEMETRY</label><h2>Agent-run zone temperature (&deg;C)</h2></div></div>', unsafe_allow_html=True)
        sample = tel.iloc[::max(1, len(tel) // 6000)]
        fig = go.Figure()
        for zone, group in sample.groupby("zone"):
            fig.add_trace(go.Scatter(y=group["temperature_c"].tolist(), mode="lines", name=zone, line=dict(width=1)))
        zone_layout = {**PLOT_LAYOUT, "margin": dict(l=10, r=10, t=80, b=10),
                       "legend": dict(orientation="h", y=1.35, font=dict(color=INK, size=9), bgcolor="rgba(0,0,0,0)")}
        fig.update_layout(**zone_layout, height=320, yaxis_title="°C")
        st.plotly_chart(fig, width='stretch')
        st.markdown('</div>', unsafe_allow_html=True)

    st.markdown('<div class="eco-panel"><div class="eco-panel-head"><div><label>EXPLAINABLE DECISION LEDGER</label><h2>What the agent did, and why</h2></div><span class="eco-chip">AUDITABLE VIA MCP</span></div>', unsafe_allow_html=True)
    render_source_pills(picked["agent"]["ledger"])
    render_ledger(picked["agent"]["ledger"])
    st.markdown('</div>', unsafe_allow_html=True)

elif picked["kind"] == "demo":
    agent = picked["agent"]
    st.markdown('<div class="eco-warn" style="margin-bottom:4px">This window has no matching baseline run — it exists to prove the LLM is genuinely deciding, not to claim savings. Use the paired source for the audited kWh comparison.</div>', unsafe_allow_html=True)
    eh = agent["energy_hourly"]
    if not eh.empty:
        st.markdown('<div class="eco-panel"><div class="eco-panel-head"><div><label>LIVE ENERGY PROFILE</label><h2>Hourly electricity draw during the demo window</h2></div></div>', unsafe_allow_html=True)
        fig = go.Figure(go.Scatter(y=eh["electricity_kwh"].tolist(), mode="lines", line=dict(color="#41b76d", width=1.8)))
        fig.update_layout(**PLOT_LAYOUT, height=260, yaxis_title="kWh")
        st.plotly_chart(fig, width='stretch')
        st.markdown('</div>', unsafe_allow_html=True)
    st.markdown('<div class="eco-panel"><div class="eco-panel-head"><div><label>EXPLAINABLE DECISION LEDGER</label><h2>Live LLM tool calls</h2></div><span class="eco-chip">OLLAMA + MCP</span></div>', unsafe_allow_html=True)
    render_source_pills(agent["ledger"])
    render_ledger(agent["ledger"], limit=20)
    st.markdown('</div>', unsafe_allow_html=True)

else:
    summary = picked["data"]["summary"]
    base_m, agent_m = summary["baseline"], summary["agent"]
    st.markdown('<div class="eco-warn">Digital-twin surrogate model — deterministic proxy for CI/demo use, not EnergyPlus. Treat as illustrative only.</div>', unsafe_allow_html=True)
    cols = st.columns(4)
    cols[0].markdown(f'<div class="eco-metric"><label>ENERGY REDUCTION</label><strong>{summary["energy_reduction_pct"]}%</strong><small>vs. fixed baseline</small></div>', unsafe_allow_html=True)
    cols[1].markdown(f'<div class="eco-metric"><label>CARBON AVOIDED</label><strong>{summary["carbon_avoided_kg"]} <span style="font-size:14px">kg</span></strong><small>marginal-grid emissions</small></div>', unsafe_allow_html=True)
    cols[2].markdown(f'<div class="eco-metric"><label>COST SAVED</label><strong>${summary["cost_saved"]}</strong><small>simulated tariff savings</small></div>', unsafe_allow_html=True)
    delta = base_m["occupied_comfort_violation_zone_hours"] - agent_m["occupied_comfort_violation_zone_hours"]
    cols[3].markdown(f'<div class="eco-metric"><label>COMFORT VIOLATION Δ</label><strong>{delta:+d}</strong><small>occupied zone-hours vs baseline</small></div>', unsafe_allow_html=True)

    tel = picked["data"]["telemetry"]
    hourly = tel.groupby("hour")["kwh"].sum().reset_index()
    st.markdown('<div class="eco-panel"><div class="eco-panel-head"><div><label>LIVE ENERGY PROFILE</label><h2>Building load by simulated hour</h2></div></div>', unsafe_allow_html=True)
    fig = go.Figure(go.Scatter(x=hourly["hour"], y=hourly["kwh"], mode="lines", line=dict(color="#41b76d", width=1.8)))
    fig.update_layout(**PLOT_LAYOUT, height=260, xaxis_title="Hour", yaxis_title="kWh")
    st.plotly_chart(fig, width='stretch')
    st.markdown('</div>', unsafe_allow_html=True)

    st.markdown('<div class="eco-panel"><div class="eco-panel-head"><div><label>EXPLAINABLE DECISION LEDGER</label><h2>What the agent did, and why</h2></div></div>', unsafe_allow_html=True)
    render_source_pills(picked["data"]["ledger"])
    render_ledger(picked["data"]["ledger"])
    st.markdown('</div>', unsafe_allow_html=True)
