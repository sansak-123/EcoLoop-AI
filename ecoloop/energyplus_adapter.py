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
import sys
import urllib.error
import urllib.request
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .controller import GridAwareController, Guardrails, apply, clamp
from .grid import grid_signal, outlook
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
    """
    def __init__(self, model: str = "qwen3:4b") -> None:
        self.model = model

    def decide(self, telemetry: Telemetry) -> Decision | None:
        state = {"hour": telemetry.hour, "outdoor_c": round(telemetry.outdoor_c, 2), "grid": outlook(telemetry.hour),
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
        self.previous_electricity_joules: float | None = None
        self.total_kwh = 0.0
        self.total_cost = 0.0
        self.total_co2_kg = 0.0
        self.occupied_comfort_violations = 0
        self.guardrails, self.fallback = Guardrails(), GridAwareController()
        self.llm = None if use_baseline else (OllamaSupervisor() if use_llm else None)
        self.current_heat, self.current_cool = 21.0, 24.0
        self.electricity_is_meter = True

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

    def _get_meter_handle(self, api, state, candidates: list[str]) -> int:
        for candidate in candidates:
            if not candidate:
                continue
            handle = api.exchange.get_meter_handle(state, candidate)
            if handle >= 0:
                return handle
        for line in self._list_api_data_lines(api, state):
            if not line.startswith("OutputMeter,") or "Electricity" not in line:
                continue
            parts = [p.strip() for p in line.split(",")]
            if len(parts) < 2:
                continue
            candidate = parts[1]
            if not candidate:
                continue
            handle = api.exchange.get_meter_handle(state, candidate)
            if handle >= 0:
                return handle
        return -1

    def _request_variables(self, api, state) -> None:
        # Variables must be requested before handle lookup so they are available in the running simulation.
        api.exchange.request_variable(state, "Site Outdoor Air Drybulb Temperature", "Environment")
        api.exchange.request_variable(state, "Facility Total Purchased Electricity Energy", "WHOLE BUILDING")
        api.exchange.request_variable(state, "Facility Net Purchased Electricity Energy", "WHOLE BUILDING")
        for zone in ZONES:
            api.exchange.request_variable(state, "Zone Mean Air Temperature", zone_api_key(zone))
            api.exchange.request_variable(state, "Zone Thermal Comfort Fanger Model PMV", zone_pmv_key(zone))
            api.exchange.request_variable(state, "Zone People Occupant Count", zone_api_key(zone))

    def _init_handles(self, api, state) -> None:
        self.handles["cool"] = api.exchange.get_actuator_handle(state, "Schedule:Compact", "Schedule Value", "CLGSETP_SCH")
        self.handles["heat"] = api.exchange.get_actuator_handle(state, "Schedule:Compact", "Schedule Value", "HTGSETP_SCH")

        self.electricity_is_meter = True
        self.handles["electricity"] = self._get_meter_handle(api, state, ["Electricity:Facility", "Electricity Facility", "ElectricityFacility"])
        if self.handles["electricity"] < 0:
            self.handles["electricity"] = self._get_variable_handle(api, state, "Facility Total Purchased Electricity Energy", "WHOLE BUILDING")
            self.electricity_is_meter = False
        if self.handles["electricity"] < 0:
            self.handles["electricity"] = self._get_variable_handle(api, state, "Facility Net Purchased Electricity Energy", "WHOLE BUILDING")
            self.electricity_is_meter = False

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
        self.current_heat, self.current_cool = clamp(decision.heating_c, decision.cooling_c)
        api.exchange.set_actuator_value(state, self.handles["heat"], float(self.current_heat))
        api.exchange.set_actuator_value(state, self.handles["cool"], float(self.current_cool))
        self.ledger.append(decision)

    def callback(self, state, api) -> None:
        if not api.exchange.api_data_fully_ready(state):
            return
        if not self.handles_ready:
            self._init_handles(api, state)
        if self.use_baseline:
            if self.handles.get("heat", -1) >= 0 and self.handles.get("cool", -1) >= 0:
                api.exchange.set_actuator_value(state, self.handles["heat"], 21.0)
                api.exchange.set_actuator_value(state, self.handles["cool"], 24.0)
        elif self.handles.get("heat", -1) >= 0 and self.handles.get("cool", -1) >= 0:
            api.exchange.set_actuator_value(state, self.handles["heat"], float(self.current_heat))
            api.exchange.set_actuator_value(state, self.handles["cool"], float(self.current_cool))
        hour = api.exchange.hour(state)
        tick = (api.exchange.day_of_year(state), hour)
        carbon, tariff = grid_signal(hour)
        zones = []
        for zone in ZONES:
            temp = api.exchange.get_variable_value(state, self.handles[f"temp:{zone}"]) if self.handles[f"temp:{zone}"] >= 0 else 0.0
            pmv = api.exchange.get_variable_value(state, self.handles[f"pmv:{zone}"]) if self.handles[f"pmv:{zone}"] >= 0 else 0.0
            occ = api.exchange.get_variable_value(state, self.handles[f"occ:{zone}"]) > 0 if self.handles[f"occ:{zone}"] >= 0 else False
            zones.append(ZoneState(zone, temp, pmv, occ, self.current_cool, self.current_heat))
        outdoor_c = api.exchange.get_variable_value(state, self.handles["outdoor"]) if self.handles["outdoor"] >= 0 else zones[0].temperature_c
        if self.handles["electricity"] >= 0:
            electricity_joules = (
                api.exchange.get_meter_value(state, self.handles["electricity"])
                if self.electricity_is_meter
                else api.exchange.get_variable_value(state, self.handles["electricity"])
            )
        else:
            electricity_joules = 0.0
        if self.last_telemetry_tick != tick:
            if self.previous_electricity_joules is None or self.handles["electricity"] < 0:
                hour_kwh = 0.0
            else:
                hour_kwh = max(0.0, (electricity_joules - self.previous_electricity_joules) / 3_600_000)
            self.previous_electricity_joules = electricity_joules
            self.total_kwh += hour_kwh
            self.total_cost += hour_kwh * tariff
            self.total_co2_kg += hour_kwh * carbon / 1000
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
                    "electricity_kwh": round(hour_kwh, 4),
                    "carbon_g_per_kwh": carbon,
                    "tariff_per_kwh": tariff,
                    "outdoor_c": round(outdoor_c, 2),
                }
                for zone in zones
            ])
            self.last_telemetry_tick = tick
        telemetry = Telemetry(hour, outdoor_c, (electricity_joules - (self.previous_electricity_joules or electricity_joules)) / 3_600_000 if self.previous_electricity_joules is not None else 0.0, zones, carbon, tariff)
        if self.use_baseline:
            return
        safety = self.guardrails.enforce(telemetry)
        if safety:
            self._set(api, state, safety[0])
            return
        if tick == self.last_tick or hour % self.decision_every_hours:
            return
        self.last_tick = tick
        decision = self.llm.decide(telemetry) if self.llm else None
        if decision is None:
            decision = self.fallback.decide(telemetry)[0]
        self._set(api, state, decision)

    def save_outputs(self) -> None:
        self.output.mkdir(parents=True, exist_ok=True)
        with (self.output / "decision_ledger.jsonl").open("w", encoding="utf-8") as file:
            for decision in self.ledger:
                file.write(json.dumps(decision.json()) + "\n")
        fieldnames = ["day_of_year", "hour", "zone", "temperature_c", "pmv", "occupied", "heating_setpoint_c", "cooling_setpoint_c", "electricity_kwh", "carbon_g_per_kwh", "tariff_per_kwh", "outdoor_c"]
        with (self.output / "telemetry.csv").open("w", newline="", encoding="utf-8") as file:
            writer = csv.DictWriter(file, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(self.telemetry_rows)
        summary = {
            "source": "live_agent",
            "mode": "baseline" if self.use_baseline else "agent",
            "total_kwh": round(self.total_kwh, 4),
            "total_co2_kg": round(self.total_co2_kg, 4),
            "total_cost": round(self.total_cost, 4),
            "occupied_comfort_violation_zone_hours": self.occupied_comfort_violations,
            "rows": len(self.telemetry_rows),
        }
        with (self.output / "metrics.json").open("w", encoding="utf-8") as file:
            json.dump(summary, file, indent=2)


def run_energyplus(idf: str, weather: str, output: str = "outputs/energyplus/live_agent", use_llm: bool = False, decision_every_hours: int = 4, use_baseline: bool = False) -> int:
    home = Path(os.environ.get("ENERGYPLUS_HOME", r"C:\EnergyPlusV26-1-0"))
    if not (home / "pyenergyplus").exists(): raise RuntimeError("Set ENERGYPLUS_HOME to your EnergyPlus installation.")
    sys.path.insert(0, str(home))
    from pyenergyplus.api import EnergyPlusAPI
    api, state = EnergyPlusAPI(), None
    state = api.state_manager.new_state()
    controller = LiveEnergyPlusController(Path(output), use_llm, decision_every_hours, use_baseline)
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
    args = parser.parse_args()
    use_llm = args.llm and not args.baseline
    raise SystemExit(run_energyplus(args.idf, args.weather, args.output, use_llm, args.decision_every_hours, args.baseline))
