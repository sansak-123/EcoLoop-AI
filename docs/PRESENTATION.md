# EcoLoop AI — Presentation Content

## 1. Title

**EcoLoop AI**  
A building that thinks ahead of the grid, explains every decision, and repairs its own simulation.

## 2. The problem

Buildings consume ~40% of global energy. Static BMS schedules waste energy because they do not adapt to occupancy, weather, or the grid.

## 3. Our solution

An autonomous closed loop: EnergyPlus telemetry → grid-aware AI reasoning → guarded EMS setpoint injection → measured outcomes.

## 4. Why we win: the USP

- Pre-cools in cheap, clean windows; coasts through grid peaks.
- Uses two-speed controls: instant safety plus hourly intelligence.
- Shows an explainable ledger, not a black box.
- Reads simulation errors and applies only validated, auditable repair actions.

## 5. Architecture

Use the architecture diagram in `ARCHITECTURE.md`. Highlight EnergyPlus callbacks, FastMCP, guardrails, and dashboard.

## 6. Live loop

Show one decision: grid peak → cooling setpoint 24→26°C in an occupied zone only when PMV headroom permits. The guardrail retains the authority to restore comfort.

## 7. Results

Run `python -m ecoloop.run --days 7`. Insert the generated values from `outputs/latest/metrics.json`: energy reduction, carbon avoided, cost saved, and comfort-violation zone-hours.

## 8. Impact and next steps

Deploy against DOE MediumOffice + local EPW, connect a live carbon feed and Ollama/Qwen, then integrate facility BACnet/EMS with operator approval gates.
