# EcoLoop AI

**A building that thinks ahead of the grid, explains every decision, and repairs its own simulation.**

EcoLoop AI is a closed-loop building operations proof of concept. It compares a fixed-schedule baseline against a grid-aware supervisory agent, while maintaining occupied-zone comfort. Every action is recorded in an explainable decision ledger.

## Quick start

```powershell
python -m ecoloop.run --days 7 --output outputs/demo
python -m streamlit run dashboard.py
```

The first command runs a deterministic five-zone digital twin (no EnergyPlus installation required) and writes `metrics.json`, `telemetry.csv`, and `decision_ledger.jsonl`. The dashboard reads those artifacts.

For a real EnergyPlus run, install EnergyPlus and point `ENERGYPLUS_HOME` at its install folder. `ecoloop/energyplus_adapter.py` shows the official `pyenergyplus` callback and EMS-actuator coupling used by the production path.

### Live EnergyPlus with local Qwen

Run a live closed-loop EnergyPlus simulation with local Ollama/Qwen and decision logging:

```powershell
setx ENERGYPLUS_HOME "C:\EnergyPlusV26-1-0"
python -m ecoloop.energyplus_adapter --idf models/medium_office_agent.idf --weather weather/USA_IL_Chicago-OHare.Intl.AP.725300_TMY3.epw --output outputs/energyplus/live_agent --llm --decision-every-hours 1
```

If Ollama/Qwen is unavailable, omit `--llm` to use the deterministic fallback policy.

To start the MCP tool server for self-healing or external tool calls:

```powershell
python -m ecoloop.mcp_server
```

## What makes it different

- **Grid-aware pre-conditioning:** shifts cooling to lower-cost, lower-carbon windows.
- **Two-speed safety:** instant deterministic comfort guardrails; slower supervisory decision cycles.
- **Explainable ledger:** each control action includes targets, grid context, and a human-readable reason.
- **Self-healing tools:** a narrow, validated IDF patch workflow and de-duplicated error-log parser.

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the design, demo script, and EnergyPlus setup.
