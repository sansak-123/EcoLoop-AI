# EcoLoop AI

**A building that thinks ahead of the grid, explains every decision, and repairs its own simulation.**

EcoLoop AI is a closed-loop building operations proof of concept. It compares a fixed-schedule baseline against a grid-aware supervisory agent, while maintaining occupied-zone comfort. Every action is recorded in an explainable decision ledger.

## Quick start

```powershell
python -m ecoloop.run --days 7 --output outputs/latest
python -m streamlit run dashboard.py
```

The first command runs a deterministic five-zone digital twin (no EnergyPlus installation required) and writes `metrics.json`, `telemetry.csv`, and `decision_ledger.jsonl`. The dashboard reads those artifacts and clearly labels this source as a surrogate, not EnergyPlus.

For the real result, install EnergyPlus, set `ENERGYPLUS_HOME`, and run the baseline/agent pair below — the dashboard will pick up whichever real sources exist.

### Real EnergyPlus baseline vs agent (the actual evidence)

```powershell
setx ENERGYPLUS_HOME "C:\EnergyPlusV26-1-0"

# Baseline: the model's own native schedule, untouched — no actuation at all
python -m ecoloop.energyplus_adapter --idf models/medium_office_agent.idf --output outputs/energyplus/baseline --baseline

# Agent: grid-aware deterministic policy, fast enough for a full annual run
python -m ecoloop.energyplus_adapter --idf models/medium_office_agent.idf --output outputs/energyplus/live_agent
```

Both write `metrics.json` (kWh/CO2/cost computed from `eplusout.sql`, not a live meter estimate), `energy_hourly.csv`, `telemetry.csv`, and `decision_ledger.jsonl`. Point the dashboard at `outputs/energyplus/` and it will show the real baseline-vs-agent comparison automatically once both exist.

### Live LLM demo (proves the model is actually deciding)

An hourly LLM decision cadence over a full annual run would take hours on CPU-only hardware, so use a short truncated window to capture real tool calls on video:

```powershell
python -m ecoloop.energyplus_adapter --idf models/medium_office_agent.idf --output outputs/energyplus/demo_llm --llm --demo-days 3 --decision-every-hours 3
```

Look for `"source": "ollama_tool_call"` entries in `decision_ledger.jsonl` — that's the real Ollama model deciding, routed through the MCP `set_zone_setpoints` tool, not the deterministic fallback. Omit `--llm` to use the fallback policy directly.

To exercise the MCP tool surface standalone (self-healing, external tool calls):

```powershell
python -m ecoloop.mcp_server
```

## What makes it different

- **Grid-aware pre-conditioning:** shifts cooling to lower-cost, lower-carbon windows.
- **Two-speed safety:** instant deterministic comfort guardrails; slower supervisory decision cycles.
- **Explainable ledger:** every control action is validated and logged through the same MCP tool that applies it, with a mandatory human-readable reason — the ledger and the real setpoint can never disagree.
- **Self-healing tools:** a narrow, validated IDF patch workflow and de-duplicated error-log parser exist and work standalone; wiring them to auto-trigger on a detected `.err` failure is the next step, not yet done.

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the design, latency findings, and known limitations.
