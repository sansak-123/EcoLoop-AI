from __future__ import annotations

import math
from dataclasses import asdict

from .controller import Guardrails, GridAwareController, apply
from .grid import grid_signal
from .models import Decision, Telemetry, ZoneState

ZONE_NAMES = ["Core", "North", "South", "East", "West"]


class DigitalTwin:
    """Deterministic five-zone thermal model for CI/demo when EnergyPlus is unavailable."""
    def __init__(self, mode: str):
        self.mode = mode
        self.zones = [ZoneState(name, 23.5, 0.0, False, 21.0, 24.0) for name in ZONE_NAMES]
        self.controller = GridAwareController()
        self.guardrails = Guardrails()
        self.ledger: list[Decision] = []
        self.rows: list[dict] = []

    @staticmethod
    def _outdoor(hour: int) -> float:
        return 28 + 7 * math.sin((hour % 24 - 8) * math.pi / 12)

    @staticmethod
    def _occupied(hour: int) -> bool:
        return (hour % 24) in range(8, 18) and (hour // 24) % 7 < 5

    def run(self, hours: int) -> dict:
        total_kwh = total_co2 = total_cost = 0.0
        comfort_hours = 0
        for hour in range(hours):
            outdoor = self._outdoor(hour)
            carbon, tariff = grid_signal(hour)
            occupied = self._occupied(hour)
            for i, zone in enumerate(self.zones):
                zone.occupied = occupied
                solar = (0.55 if zone.name in {"South", "West"} and 10 <= hour % 24 <= 17 else 0.08)
                internal = 0.35 if occupied else 0.03
                # HVAC capacity acts before the next reporting point; this keeps the
                # surrogate numerically stable while retaining thermal inertia.
                cooling = max(0, zone.temperature_c - zone.cooling_setpoint_c + 0.8) * 1.15
                heating = max(0, zone.heating_setpoint_c - zone.temperature_c + 0.5) * 0.8
                zone.temperature_c += 0.10 * (outdoor - zone.temperature_c) + solar + internal - cooling + heating
                zone.pmv = round((zone.temperature_c - 23.5) / 3.0, 3)
                kwh = cooling * 2.1 + heating * 1.7 + (0.35 if occupied else 0.08)
                total_kwh += kwh
                total_co2 += kwh * carbon / 1000
                total_cost += kwh * tariff
                if occupied and abs(zone.pmv) > 0.5:
                    comfort_hours += 1
                self.rows.append({"hour": hour, "zone": zone.name, "temperature_c": round(zone.temperature_c, 2), "pmv": zone.pmv, "occupied": occupied, "kwh": round(kwh, 3), "cooling_setpoint_c": zone.cooling_setpoint_c, "carbon_g_per_kwh": carbon, "tariff_per_kwh": tariff})
            telemetry = Telemetry(hour, outdoor, total_kwh, self.zones, carbon, tariff)
            decisions = []
            if self.mode == "agent" and hour % 1 == 0:
                decisions = self.controller.decide(telemetry)
            elif self.mode == "baseline":
                decisions = [Decision(hour, z.name, 21, 24, "Static ASHRAE-style baseline schedule.", "baseline") for z in self.zones]
            # Safety actions are deliberately last, so an AI proposal can never
            # override a hard occupied-zone comfort intervention.
            decisions += self.guardrails.enforce(telemetry)
            apply(decisions, self.zones)
            self.ledger.extend(decisions)
        return {"mode": self.mode, "total_kwh": round(total_kwh, 2), "total_cost": round(total_cost, 2), "total_co2_kg": round(total_co2, 2), "occupied_comfort_violation_zone_hours": comfort_hours, "hours": hours}
