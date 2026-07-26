# EcoLoop AI architecture

## Pitch

**EcoLoop is a grid-aware building agent with an explainable decision ledger.** It reduces energy while keeping occupied spaces within PMV ±0.5, shifts load away from dirty/expensive grid periods, and makes every action auditable through the same MCP tool that actually applies it.

```mermaid
flowchart LR
  EP[EnergyPlus 26.1 + EMS actuators] -->|zone telemetry, every timestep| CTL[LiveEnergyPlusController]
  GRID[grid.py carbon/tariff signal] --> CTL
  CTL --> SAFE[Fast comfort guardrails]
  CTL -->|hourly tick| AGENT[Ollama qwen3 tool-call / deterministic fallback]
  AGENT -->|set_zone_setpoints| MCP[FastMCP tool surface]
  SAFE -->|set_zone_setpoints| MCP
  MCP -->|clamped setpoint| EP
  MCP --> LEDGER[decision_ledger.jsonl]
  EP -->|eplusout.sql, post-run| ENERGY[Authoritative kWh/CO2/cost accounting]
  LEDGER --> DASH[Streamlit dashboard]
  ENERGY --> DASH
  ERR[eplusout.err] -.-> MCP2[read_simulation_errors / patch_idf — tools exist, not yet auto-triggered]
```

## Closed loop

1. EnergyPlus reports zone temperature, PMV, and occupancy after every zone timestep via `pyenergyplus` callbacks (`callback_begin_zone_timestep_before_init_heat_balance`) — genuine live coupling, not a restart/file-swap loop.
2. **Fast layer, every callback:** `Guardrails.enforce()` restores occupied zones if PMV leaves ±0.7 or temperature leaves 20–27°C. A guardrail intervention is only logged when it actually changes the applied setpoint, so a sustained violation doesn't write the same ledger line on every one of the ~36 sub-timestep callbacks inside a simulated hour.
3. **Slow layer, every `--decision-every-hours` tick:** compact telemetry, occupancy, and grid context reach the supervisory controller — either the OSS LLM (Ollama, tool-calling) or the deterministic `GridAwareController` fallback.
4. Every accepted action — from either layer — is validated and clamped by the real `mcp_server.set_zone_setpoints` **MCP tool**, not a parallel copy of the same logic. That tool is the single place that writes `decision_ledger.jsonl`, so the ledger and the actual applied setpoint can never disagree.
5. The clamped setpoint is written through EMS actuators (`Schedule:Compact` / `Schedule Value` on `HTGSETP_SCH`/`CLGSETP_SCH`) into the running EnergyPlus instance.

## MCP tools and autonomy

`ecoloop/mcp_server.py` exposes `get_building_state`, `get_grid_context`, `set_zone_setpoints`, `read_simulation_errors`, and `patch_idf` via FastMCP. As of this pass, **`get_grid_context` and `set_zone_setpoints` are in the live control path** — `energyplus_adapter.py` calls the tool functions directly rather than duplicating their logic. `read_simulation_errors` and `patch_idf` are implemented and independently testable (whitelisted fields, automatic `.bak` backup) but nothing in the loop yet detects an `.err` failure and invokes them automatically — self-healing is a demonstrable tool, not yet a demonstrated autonomous recovery. That is the top remaining gap against the "self-healing" pillar of the pitch.

## Prompt strategy and latency

The controller receives compact JSON: rounded zone temp/PMV/occupancy plus a six-hour grid outlook (`get_grid_context`) — never raw `.eso`/`.err` text. One decision prompt is small (under ~500 tokens).

**Latency is hardware-bound, and this matters more than it looks.** On a CPU-only host (no CUDA/ROCm), `qwen3:4b` took 30s+ for a trivial completion and exceeded a 120s budget on a real tool-call payload — it would never return before any reasonable timeout, and every decision would silently fall back to the deterministic policy. `qwen3:1.7b` returns a valid tool call in ~9s on the same machine and is the default model for that reason. This is the concrete answer to "prompt latency management": pick the smallest model that reliably tool-calls within budget, not the largest one that might, and never let a slow/unavailable LLM block the fast guardrail path (it can't — guardrails run in pure Python with no LLM in the loop).

Practical consequence: an annual run with an hourly LLM decision cadence would need on the order of 2,000+ LLM calls. At even 9s each that is hours of wall-clock time for no additional evidentiary value over the deterministic policy (which implements the same tool-call-compatible interface). EcoLoop therefore runs the **large-scale kWh/CO2/cost comparison on the deterministic policy** (a legitimate, documented part of the two-speed design) and runs the **LLM live over a short, `--demo-days`-truncated window** to produce and capture real `ollama_tool_call` ledger entries for the video, rather than pretending an hours-long background run is a three-minute demo.

## Handling lengthy simulation logs

- Telemetry is never streamed raw: `Guardrails`/`GridAwareController` see rounded per-zone temp, PMV, occupancy, and a six-hour grid outlook — one decision tick, not a timestep firehose.
- `.err` files are parsed by `read_simulation_errors`: grouped by de-duplicated message signature with counts, since EnergyPlus repeats identical warnings thousands of times over a long run.
- **Energy accounting is read from `eplusout.sql` after the run completes**, not accumulated from live meter callbacks. On this EnergyPlus build, `get_meter_value` returned `0.0` at every callback hook tested (`begin_zone_timestep_before_init_heat_balance` and `end_zone_timestep_after_zone_reporting`), and `Electricity:Facility`'s meter handle didn't resolve at all — so any live-metered "kWh" number would be fabricated. `eplusout.sql` is what EnergyPlus's own tabular reports are built from, so post-run SQL extraction (`LiveEnergyPlusController._energy_from_sql`) is the trustworthy source, filtered to the correct `EnvironmentPeriodIndex` so sizing/design days never contaminate the annual total.

## Known limitations (honest, as of this pass)

- Actuation is a single building-wide `HTGSETP_SCH`/`CLGSETP_SCH` schedule pair, not truly independent per-zone setpoints — the `zone` field in a `Decision` is informational, not a separate actuator.
- Self-healing (`patch_idf`) is untriggered; it needs a detector that watches `read_simulation_errors` output and decides to call it.
- This repo lives under OneDrive on the dev machine; OneDrive's real-time sync has previously wiped an entire `outputs/energyplus/*` run directory mid-write (EnergyPlus writes many small files fast). Move the repo outside a synced folder, or exclude `outputs/` from sync, before any run whose output matters.

## Running with EnergyPlus

Set `ENERGYPLUS_HOME` to the EnergyPlus install directory, then:

```powershell
# Baseline: native IDF schedule, no actuation at all — the honest comparison anchor
python -m ecoloop.energyplus_adapter --idf models/medium_office_agent.idf --output outputs/energyplus/baseline --baseline

# Agent: deterministic grid-aware policy (fast enough for a full annual run)
python -m ecoloop.energyplus_adapter --idf models/medium_office_agent.idf --output outputs/energyplus/live_agent

# Live LLM demo: short window, real Ollama tool calls, safe to capture on video
python -m ecoloop.energyplus_adapter --idf models/medium_office_agent.idf --output outputs/energyplus/demo_llm --llm --demo-days 3 --decision-every-hours 3
```

`--demo-days N` truncates the model's `RunPeriod` to N days from Jan 1 in a generated `*_demo.idf`, purely so the LLM path can be exercised and captured in minutes instead of hours.

## 3-minute demo storyboard

| Time | Show | Claim |
|---|---|---|
| 0:00–0:25 | Architecture + problem | Buildings need grid-aware autonomy |
| 0:25–1:20 | `--demo-days` run: terminal streams EnergyPlus timesteps; dashboard ledger shows a live `ollama_tool_call` entry with its rationale; setpoint visibly changes | The LLM is genuinely deciding, routed through the real MCP tool |
| 1:20–2:00 | Decision ledger during a peak window | The building explains why it coasts/pre-cools |
| 2:00–2:25 | `read_simulation_errors` / `patch_idf` called directly against a deliberately broken field | The repair tool works even though it isn't autonomously triggered yet — say so on camera |
| 2:25–3:00 | Baseline vs agent dashboard, from `eplusout.sql` | Quantified, audited energy/cost/carbon/comfort outcome |

## Evidence caveat

`ecoloop/run.py`'s `DigitalTwin` is a deterministic surrogate for CI/portable demo only — always label its output as such in the dashboard, never as the EnergyPlus result. The EnergyPlus baseline/agent pair under `outputs/energyplus/{baseline,live_agent}` is the number that goes in the submission.
