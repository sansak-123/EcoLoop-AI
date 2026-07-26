"""Live EnergyPlus -> EcoLoop -> EnergyPlus closed-loop runner.

This module uses the official pyenergyplus callback API.  It reads real model
telemetry after each zone timestep and writes actuator values into the active
`HTGSETP_SCH` and `CLGSETP_SCH` schedules—there are no restart/file-swap loops.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sqlite3
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from .controller import GridAwareController, Guardrails, clamp
from .grid import grid_signal
from .models import Decision, Telemetry, ZoneState

ZONES = [
    "Core_bottom", "Core_mid", "Core_top",
    *[f"Perimeter_{level}_ZN_{number}" for level in ("bot", "mid", "top") for number in range(1, 5)],
]


def zone_api_key(zone: str) -> str:
    return zone.upper().replace(" ", "_")


def zone_pmv_key(zone: str) -> str:
    return f"{zone_api_key(zone)} PEOPLE"


class OllamaSupervisor:
    """Narrow tool-calling client for a local Ollama model.

    If Ollama is unavailable or the model declines a tool call, returning None
    cleanly hands control to the deterministic supervisory policy.

    Model default is qwen3:1.7b: on CPU-only hosts (no CUDA/ROCm device) qwen3:4b
    routinely exceeds a 35s tool-call budget and never actually decides anything;
    1.7b returns a valid tool call in ~9s on the same hardware.
    """
    def __init__(self, model: str = "qwen3:1.7b") -> None:
        self.model = model

    def decide(self, telemetry: Telemetry) -> Decision | None:
        from . import mcp_server as mcp_tools
        grid = mcp_tools.get_grid_context.fn(telemetry.hour)
        state = {"hour": telemetry.hour, "outdoor_c": round(telemetry.outdoor_c, 2), "grid": grid,
                 "zones": [{"name": z.name, "temp_c": round(z.temperature_c, 2), "pmv": round(z.pmv, 2), "occupied": z.occupied} for z in telemetry.zones]}
        tool = {"type": "function", "function": {"name": "set_building_setpoints", "description": "Apply one safe supervisory heating and cooling setpoint to the active office building.", "parameters": {"type": "object", "properties": {"heating_c": {"type": "number", "description": "18 to 23 C"}, "cooling_c": {"type": "number", "description": "22 to 30 C"}, "reason": {"type": "string", "description": "Concise explanation for the public decision ledger"}}, "required": ["heating_c", "cooling_c", "reason"]}}}
        payload = {"model": self.model, "stream": False, "think": False,
                   "messages": [{"role": "system", "content": "You supervise an office building. Keep occupied PMV within -0.5 to 0.5; minimize energy, tariff and carbon; never use unsafe values. You must call set_building_setpoints exactly once."}, {"role": "user", "content": json.dumps(state)}], "tools": [tool]}
        request = urllib.request.Request("http://127.0.0.1:11434/api/chat", data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=35) as response:
                message = json.loads(response.read())["message"]
            calls = message.get("tool_calls", [])
            if not calls: return None
            args = calls[0]["function"]["arguments"]
            heat, cool = clamp(float(args["heating_c"]), float(args["cooling_c"]))
            return Decision(telemetry.hour, "Whole Building", heat, cool, str(args["reason"]), "ollama_tool_call")
        except (urllib.error.URLError, TimeoutError, KeyError, ValueError, json.JSONDecodeError):
            return None


class LiveEnergyPlusController:
    def __init__(self, output: Path, use_llm: bool, decision_every_hours: int, use_baseline: bool = False) -> None:
        self.output, self.use_llm, self.decision_every_hours, self.use_baseline = output, use_llm, decision_every_hours, use_baseline
        self.handles: dict[str, int] = {}
        self.handles_ready = False
        self.last_tick: tuple[int, int] | None = None
        self.last_telemetry_tick: tuple[int, int] | None = None
        self.ledger: list[Decision] = []
        self.telemetry_rows: list[dict[str, Any]] = []
        self.occupied_comfort_violations = 0
        self.guardrails, self.fallback = Guardrails(), GridAwareController()
        self.llm = None if use_baseline else (OllamaSupervisor() if use_llm else None)
        self.current_heat, self.current_cool = 21.0, 24.0
        from . import mcp_server as mcp_tools
        mcp_tools.ROOT = output
        (output / "decision_ledger.jsonl").unlink(missing_ok=True)
        self.mcp_tools = mcp_tools

    def _list_api_data_lines(self, api, state) -> list[str]:
        try:
            raw = api.exchange.list_available_api_data_csv(state)
            return raw.decode("utf-8", errors="ignore").splitlines()
        except Exception:
            return []

    def _get_variable_handle(self, api, state, name: str, key: str) -> int:
        candidates = [
            key,
            key.upper(),
            key.lower(),
            key.replace("_", " "),
            key.replace("_", " ").upper(),
            f"{key} PEOPLE",
            f"{key.upper()} PEOPLE",
            f"{key.replace('_', ' ').upper()} PEOPLE",
        ]
        for candidate in candidates:
            if not candidate:
                continue
            handle = api.exchange.get_variable_handle(state, name, candidate)
            if handle >= 0:
                return handle
        for line in self._list_api_data_lines(api, state):
            if name not in line:
                continue
            parts = [p.strip() for p in line.split(",")]
            if len(parts) < 2:
                continue
            candidate = parts[1]
            if not candidate:
                continue
            handle = api.exchange.get_variable_handle(state, name, candidate)
            if handle >= 0:
                return handle
        return -1

    def _request_variables(self, api, state) -> None:
        # Variables must be requested before handle lookup so they are available in the running simulation.
        api.exchange.request_variable(state, "Site Outdoor Air Drybulb Temperature", "Environment")
        api.exchange.request_variable(state, "Schedule Value", "HTGSETP_SCH")
        api.exchange.request_variable(state, "Schedule Value", "CLGSETP_SCH")
        for zone in ZONES:
            api.exchange.request_variable(state, "Zone Mean Air Temperature", zone_api_key(zone))
            api.exchange.request_variable(state, "Zone Thermal Comfort Fanger Model PMV", zone_pmv_key(zone))
            api.exchange.request_variable(state, "Zone People Occupant Count", zone_api_key(zone))

    def _init_handles(self, api, state) -> None:
        self.handles["cool"] = api.exchange.get_actuator_handle(state, "Schedule:Compact", "Schedule Value", "CLGSETP_SCH")
        self.handles["heat"] = api.exchange.get_actuator_handle(state, "Schedule:Compact", "Schedule Value", "HTGSETP_SCH")
        self.handles["sched_heat"] = self._get_variable_handle(api, state, "Schedule Value", "HTGSETP_SCH")
        self.handles["sched_cool"] = self._get_variable_handle(api, state, "Schedule Value", "CLGSETP_SCH")

        self.handles["outdoor"] = self._get_variable_handle(api, state, "Site Outdoor Air Drybulb Temperature", "Environment")
        if self.handles["outdoor"] < 0:
            self.handles["outdoor"] = self._get_variable_handle(api, state, "Site Outdoor Air Drybulb Temperature", "")
        for zone in ZONES:
            self.handles[f"temp:{zone}"] = self._get_variable_handle(api, state, "Zone Mean Air Temperature", zone_api_key(zone))
            self.handles[f"pmv:{zone}"] = self._get_variable_handle(api, state, "Zone Thermal Comfort Fanger Model PMV", zone_pmv_key(zone))
            self.handles[f"occ:{zone}"] = self._get_variable_handle(api, state, "Zone People Occupant Count", zone_api_key(zone))

        for name, handle in sorted(self.handles.items()):
            print(f"ENERGYP+ handle {name}: {handle}")

        invalid = [name for name, handle in self.handles.items() if handle < 0 and name not in {"outdoor"}]
        if invalid:
            print(f"WARNING: EnergyPlus API handles unavailable, continuing with reduced telemetry: {invalid}")
            print("ENERGYP+ handle retry will continue until handles become available.")
            self.handles_ready = False
            for name in invalid:
                self.handles[name] = -1
        else:
            self.handles_ready = True
            print("EnergyPlus API handles initialized successfully.")

    def _set(self, api, state, decision: Decision) -> None:
        # Every actuation is validated and logged through the real MCP tool surface
        # (not a parallel, decorative copy of the same clamping logic) so the public
        # ledger and the actual setpoint always agree.
        result = self.mcp_tools.set_zone_setpoints.fn(decision.zone, decision.heating_c, decision.cooling_c, decision.reason, source=decision.source)
        action = result["action"]
        self.current_cool = action["cooling_c"]
        api.exchange.set_actuator_value(state, self.handles["cool"], float(self.current_cool))
        # Heating is only ever actuated by the guardrail (a genuine safety rescue).
        # The grid-aware policy never touches it: on this VAV-reheat model, chasing
        # occupancy timing with a heating setback/precondition trick cost more terminal
        # reheat at every transition than it saved overnight, turning "savings" negative.
        # Leaving heat on the model's own tuned native schedule (see reset_actuator below)
        # removes that failure mode entirely, and the real grid-aware lever — shifting
        # cooling load in time — is left fully intact.
        if decision.source == "guardrail":
            self.current_heat = action["heating_c"]
            api.exchange.set_actuator_value(state, self.handles["heat"], float(self.current_heat))
        self.ledger.append(Decision(decision.hour, decision.zone, action["heating_c"], self.current_cool, decision.reason, decision.source))

    def callback(self, state, api) -> None:
        if not api.exchange.api_data_fully_ready(state):
            return
        if not self.handles_ready:
            self._init_handles(api, state)
        if not self.use_baseline and self.handles.get("heat", -1) >= 0 and self.handles.get("cool", -1) >= 0:
            api.exchange.reset_actuator(state, self.handles["heat"])
            api.exchange.set_actuator_value(state, self.handles["cool"], float(self.current_cool))
        # Baseline mode deliberately never touches the actuators: the model's own
        # HTGSETP_SCH/CLGSETP_SCH schedules (with their native night setback) run untouched,
        # so it is a true apples-to-apples comparison instead of an inflated strawman.
        hour = api.exchange.hour(state)
        tick = (api.exchange.day_of_year(state), hour)
        carbon, tariff = grid_signal(hour)
        actual_heat = api.exchange.get_variable_value(state, self.handles["sched_heat"]) if self.handles.get("sched_heat", -1) >= 0 else self.current_heat
        actual_cool = api.exchange.get_variable_value(state, self.handles["sched_cool"]) if self.handles.get("sched_cool", -1) >= 0 else self.current_cool
        zones = []
        for zone in ZONES:
            temp = api.exchange.get_variable_value(state, self.handles[f"temp:{zone}"]) if self.handles[f"temp:{zone}"] >= 0 else 0.0
            pmv = api.exchange.get_variable_value(state, self.handles[f"pmv:{zone}"]) if self.handles[f"pmv:{zone}"] >= 0 else 0.0
            occ = api.exchange.get_variable_value(state, self.handles[f"occ:{zone}"]) > 0 if self.handles[f"occ:{zone}"] >= 0 else False
            zones.append(ZoneState(zone, temp, pmv, occ, actual_cool, actual_heat))
        outdoor_c = api.exchange.get_variable_value(state, self.handles["outdoor"]) if self.handles["outdoor"] >= 0 else zones[0].temperature_c
        # Tried and reverted: occupancy-linked lighting dimming (BLDG_LIGHT_SCH). It measurably
        # worsened cost/CO2 (+$312/+484kg avoided became -$717/-1419kg) because in this
        # heating-dominated Chicago climate, dimming lights removes "free" internal heat gain
        # that the VAV reheat coils then have to make up — the same reheat-penalty mechanism
        # that broke the heating-setback attempt, arriving through a different channel. See
        # ecoloop.controller.lighting_target / native_lighting_fraction if revisiting this.
        if self.last_telemetry_tick != tick:
            if any(z.occupied and (z.temperature_c > 27 or z.temperature_c < 20 or z.pmv > 0.7 or z.pmv < -0.7) for z in zones):
                self.occupied_comfort_violations += 1
            self.telemetry_rows.extend([
                {
                    "day_of_year": tick[0],
                    "hour": hour,
                    "zone": zone.name,
                    "temperature_c": round(zone.temperature_c, 2),
                    "pmv": round(zone.pmv, 2),
                    "occupied": zone.occupied,
                    "heating_setpoint_c": round(zone.heating_setpoint_c, 2),
                    "cooling_setpoint_c": round(zone.cooling_setpoint_c, 2),
                    "carbon_g_per_kwh": carbon,
                    "tariff_per_kwh": tariff,
                    "outdoor_c": round(outdoor_c, 2),
                }
                for zone in zones
            ])
            self.last_telemetry_tick = tick
        if self.use_baseline:
            return
        telemetry = Telemetry(hour, outdoor_c, 0.0, zones, carbon, tariff)
        safety = self.guardrails.enforce(telemetry)
        if safety:
            # The actuator is re-applied every callback regardless (top of this method),
            # so only write to the ledger when the guardrail is actually changing
            # something; otherwise a sustained violation logs the same intervention on
            # every one of the ~36 sub-timestep callbacks in that simulated hour.
            decision = safety[0]
            if clamp(decision.heating_c, decision.cooling_c) != (self.current_heat, self.current_cool):
                self._set(api, state, decision)
            return
        if tick == self.last_tick or hour % self.decision_every_hours:
            return
        self.last_tick = tick
        decision = self.llm.decide(telemetry) if self.llm else None
        if decision is None:
            decision = self.fallback.decide(telemetry)[0]
        self._set(api, state, decision)

    def _energy_from_sql(self) -> dict[str, Any]:
        """Authoritative post-run energy accounting straight from EnergyPlus's own SQL
        output. The live meter API returns 0.0 at every callback hook we tried on this
        EnergyPlus build, so per-timestep meter accumulation cannot be trusted; eplusout.sql
        is what E+'s own tabular reports are built from, so it is unimpeachable."""
        sql_path = self.output / "eplusout.sql"
        empty = {"total_kwh": 0.0, "total_gas_kwh": 0.0, "total_cost": 0.0, "total_co2_kg": 0.0, "hourly": []}
        if not sql_path.exists():
            return empty
        connection = sqlite3.connect(str(sql_path))
        try:
            environment_row = connection.execute(
                """SELECT t.EnvironmentPeriodIndex FROM ReportData rd
                   JOIN ReportDataDictionary rdd ON rd.ReportDataDictionaryIndex = rdd.ReportDataDictionaryIndex
                   JOIN Time t ON t.TimeIndex = rd.TimeIndex
                   WHERE rdd.Name = 'Electricity:Facility' AND rdd.ReportingFrequency = 'Hourly'
                   GROUP BY t.EnvironmentPeriodIndex ORDER BY COUNT(*) DESC LIMIT 1"""
            ).fetchone()
            if environment_row is None:
                return empty
            environment_index = environment_row[0]

            def hourly(meter: str) -> dict[tuple[int, int, int], float]:
                rows = connection.execute(
                    """SELECT t.Month, t.Day, t.Hour, SUM(rd.Value) FROM ReportData rd
                       JOIN ReportDataDictionary rdd ON rd.ReportDataDictionaryIndex = rdd.ReportDataDictionaryIndex
                       JOIN Time t ON t.TimeIndex = rd.TimeIndex
                       WHERE rdd.Name = ? AND rdd.ReportingFrequency = 'Hourly' AND t.EnvironmentPeriodIndex = ?
                       GROUP BY t.Month, t.Day, t.Hour""",
                    (meter, environment_index),
                ).fetchall()
                return {(m, d, h): joules / 3_600_000 for m, d, h, joules in rows}

            electricity_kwh = hourly("Electricity:Facility")
            gas_kwh = hourly("NaturalGas:Facility")
            total_kwh = total_gas_kwh = total_cost = total_co2_kg = 0.0
            hourly_rows = []
            for key in sorted(electricity_kwh):
                _, _, hour_of_day = key
                elec = electricity_kwh[key]
                gas = gas_kwh.get(key, 0.0)
                carbon, tariff = grid_signal(hour_of_day)
                total_kwh += elec
                total_gas_kwh += gas
                total_cost += elec * tariff
                total_co2_kg += elec * carbon / 1000
                hourly_rows.append({"month": key[0], "day": key[1], "hour": hour_of_day,
                                     "electricity_kwh": round(elec, 4), "gas_kwh": round(gas, 4),
                                     "carbon_g_per_kwh": carbon, "tariff_per_kwh": tariff})
            return {"total_kwh": total_kwh, "total_gas_kwh": total_gas_kwh, "total_cost": total_cost,
                    "total_co2_kg": total_co2_kg, "hourly": hourly_rows}
        finally:
            connection.close()

    def save_outputs(self) -> None:
        self.output.mkdir(parents=True, exist_ok=True)
        with (self.output / "decision_ledger.jsonl").open("w", encoding="utf-8") as file:
            for decision in self.ledger:
                file.write(json.dumps(decision.json()) + "\n")
        fieldnames = ["day_of_year", "hour", "zone", "temperature_c", "pmv", "occupied", "heating_setpoint_c", "cooling_setpoint_c", "carbon_g_per_kwh", "tariff_per_kwh", "outdoor_c"]
        with (self.output / "telemetry.csv").open("w", newline="", encoding="utf-8") as file:
            writer = csv.DictWriter(file, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(self.telemetry_rows)
        energy = self._energy_from_sql()
        with (self.output / "energy_hourly.csv").open("w", newline="", encoding="utf-8") as file:
            writer = csv.DictWriter(file, fieldnames=["month", "day", "hour", "electricity_kwh", "gas_kwh", "carbon_g_per_kwh", "tariff_per_kwh"])
            writer.writeheader()
            writer.writerows(energy["hourly"])
        summary = {
            "source": "live_agent",
            "mode": "baseline" if self.use_baseline else "agent",
            "total_kwh": round(energy["total_kwh"], 4),
            "total_gas_kwh": round(energy["total_gas_kwh"], 4),
            "total_co2_kg": round(energy["total_co2_kg"], 4),
            "total_cost": round(energy["total_cost"], 4),
            "occupied_comfort_violation_zone_hours": self.occupied_comfort_violations,
            "rows": len(self.telemetry_rows),
        }
        with (self.output / "metrics.json").open("w", encoding="utf-8") as file:
            json.dump(summary, file, indent=2)


def _truncate_run_period(idf_path: str, demo_days: int) -> str:
    """Write a temp copy of `idf_path` whose RunPeriod ends after `demo_days` days from
    Jan 1, so the LLM decision path can be exercised and captured on video in minutes
    instead of the hours a CPU-only annual run with hourly LLM calls would take."""
    import calendar
    text = Path(idf_path).read_text(encoding="utf-8")
    month, day, remaining = 1, demo_days, demo_days
    for month in range(1, 13):
        days_in_month = calendar.monthrange(2026, month)[1]
        if remaining <= days_in_month:
            day = remaining
            break
        remaining -= days_in_month
    pattern = re.compile(r"(RunPeriod,.*?)(\d{1,2}),(\s*!- End Month\s*\n\s*)(\d{1,2}),(\s*!- End Day of Month)", re.DOTALL)
    patched, count = pattern.subn(rf"\g<1>{month},\g<3>{day},\g<5>", text, count=1)
    if not count:
        raise ValueError("Could not find a RunPeriod End Month/End Day of Month pair to patch.")
    demo_path = Path(idf_path).with_name(Path(idf_path).stem + "_demo.idf")
    demo_path.write_text(patched, encoding="utf-8")
    return str(demo_path)


def run_energyplus(idf: str, weather: str, output: str = "outputs/energyplus/live_agent", use_llm: bool = False, decision_every_hours: int = 4, use_baseline: bool = False, demo_days: int | None = None) -> int:
    home = Path(os.environ.get("ENERGYPLUS_HOME", r"C:\EnergyPlusV26-1-0"))
    if not (home / "pyenergyplus").exists(): raise RuntimeError("Set ENERGYPLUS_HOME to your EnergyPlus installation.")
    sys.path.insert(0, str(home))
    from pyenergyplus.api import EnergyPlusAPI
    if demo_days:
        idf = _truncate_run_period(idf, demo_days)
    api, state = EnergyPlusAPI(), None
    state = api.state_manager.new_state()
    controller = LiveEnergyPlusController(Path(output), use_llm, decision_every_hours, use_baseline)
    # Must be called directly before run_energyplus, not only registered as a
    # begin-new-environment callback: by the time that callback fires, EnergyPlus
    # has already finalized which "Schedule Value" variables are queryable, so a
    # request issued only from the callback arrives one environment too late and
    # sched_heat/sched_cool never resolve, which starves handles_ready forever.
    controller._request_variables(api, state)
    api.runtime.callback_begin_new_environment(state, lambda s: controller._request_variables(api, s))
    api.runtime.callback_begin_zone_timestep_before_init_heat_balance(state, lambda s: controller.callback(s, api))
    result = api.runtime.run_energyplus(state, ["-w", weather, "-d", output, idf])
    controller.save_outputs()
    api.state_manager.delete_state(state)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run the real EcoLoop EnergyPlus closed loop.")
    parser.add_argument("--idf", default="models/medium_office_agent.idf")
    parser.add_argument("--weather", default="weather/USA_IL_Chicago-OHare.Intl.AP.725300_TMY3.epw")
    parser.add_argument("--output", default="outputs/energyplus/live_agent")
    parser.add_argument("--llm", action="store_true", help="Use local Qwen via Ollama; default is deterministic fallback.")
    parser.add_argument("--baseline", action="store_true", help="Run the baseline schedule without supervisory override.")
    parser.add_argument("--decision-every-hours", type=int, default=4)
    parser.add_argument("--demo-days", type=int, default=None, help="Truncate RunPeriod to N days from Jan 1 for a fast, capturable LLM demo run.")
    args = parser.parse_args()
    use_llm = args.llm and not args.baseline
    raise SystemExit(run_energyplus(args.idf, args.weather, args.output, use_llm, args.decision_every_hours, args.baseline, args.demo_days))
