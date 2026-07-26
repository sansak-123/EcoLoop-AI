# EcoLoop AI architecture

## Pitch

**EcoLoop is a grid-aware, self-healing building agent with an explainable decision ledger.** It reduces energy while keeping occupied spaces within PMV ±0.5, shifts load away from dirty/expensive grid periods, and makes every action auditable.

```mermaid
flowchart LR
  EP[EnergyPlus + EMS actuators] -->|zone telemetry| BUS[Async telemetry bus]
  GRID[Carbon, tariff, occupancy] --> AGENT[OSS LLM / supervisory policy]
  BUS --> AGENT --> SAFE[Fast comfort guardrails] -->|setpoint overrides| EP
  BUS --> DASH[Streamlit dashboard]
  AGENT --> LEDGER[Decision ledger JSONL]
  ERR[EnergyPlus .err] --> MCP[MCP repair tools] --> IDF[Validated IDF patch]
```

## Closed loop

1. EnergyPlus reports zone temperature, PMV, energy, and IAQ after every zone timestep.
2. The fast layer applies deterministic hard constraints immediately: occupied zones are restored if PMV leaves ±0.7 or temperature leaves 20–27°C.
3. Once an hour, compact telemetry, occupancy, and six-hour grid context reach the supervisory controller. The production controller is an OSS LLM (Qwen via Ollama); the included deterministic policy lets the repository run without GPU/model dependencies.
4. The action is clamped to heating 18–23°C and cooling 22–30°C, then injected through EnergyPlus EMS schedule actuators.
5. The action and its mandatory reason are persisted as JSONL and displayed in the dashboard.

## MCP tools and autonomy

`ecoloop/mcp_server.py` exposes a FastMCP surface with `get_building_state`, `get_grid_context`, `set_zone_setpoints`, `read_simulation_errors`, and `patch_idf`. Tools are narrow and validate all setpoints. Error output is severity-filtered and de-duplicated before it reaches the model. The IDF repair flow only allows a whitelist of fields and creates a backup first.

## Prompt strategy and latency

The controller receives compact JSON: min/max/trend zone state, current occupancy, energy, and six grid hours. It never receives raw `.eso` or repeated `.err` lines. The system asks for decisions hourly rather than every timestep; this bounds prompt latency and cost. The deterministic guardrail owns the fast path, so delayed or unavailable LLM calls cannot compromise comfort.

Suggested system prompt:

> Keep PMV in [-0.5, 0.5] for occupied zones. Minimize kWh, cost and carbon. Pre-cool only during clean, low-cost periods; widen deadbands only when unoccupied. Do not move a setpoint by more than 2°C. Use `set_zone_setpoints` with a concise reason for every change.

## Running with EnergyPlus

The included `models/*.idf` files are lightweight scaffolds. For final annual evidence, import the DOE MediumOffice prototype, attach `EcoLoop Cooling Override` and `EcoLoop Heating Override` to `ZoneControl:Thermostat` schedules, then run `ecoloop.energyplus_adapter`. Set `ENERGYPLUS_HOME` to the EnergyPlus installation directory. The adapter uses `callback_begin_zone_timestep_before_init_heat_balance` and `set_actuator_value`, which is live forward injection—not restart-based file swapping.

## 3-minute demo storyboard

| Time | Show | Claim |
|---|---|---|
| 0:00–0:25 | Architecture + problem | Buildings need grid-aware autonomy |
| 0:25–1:20 | Terminal simulation and live dashboard | Metrics flow to the agent; setpoints return to the model |
| 1:20–2:00 | Decision ledger during peak | The building explains why it coasts/pre-cools |
| 2:00–2:25 | `.err` tool and validated patch | Self-healing without manual code edits |
| 2:25–3:00 | Baseline/agent charts | Quantified energy, cost, carbon, and comfort outcome |

## Evidence caveat

The included `DigitalTwin` is deterministic and intended for portable development/demo. Report its results as a PoC simulation. Before final submission, run the identical baseline and agent models against the same EPW in EnergyPlus and replace the dashboard artifacts with that annual output.
