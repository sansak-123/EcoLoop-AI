from __future__ import annotations

from .models import Decision, Telemetry, ZoneState

MIN_HEAT, MAX_HEAT = 18.0, 23.0
MIN_COOL, MAX_COOL = 22.0, 30.0


def clamp(heat: float, cool: float) -> tuple[float, float]:
    heat = max(MIN_HEAT, min(MAX_HEAT, heat))
    cool = max(MIN_COOL, min(MAX_COOL, cool))
    return min(heat, cool - 1.0), cool


class Guardrails:
    """Fast, non-LLM safety layer used every simulation timestep."""

    def enforce(self, telemetry: Telemetry) -> list[Decision]:
        decisions: list[Decision] = []
        for zone in telemetry.zones:
            if not zone.occupied:
                continue
            if zone.temperature_c > 27 or zone.pmv > 0.7:
                decisions.append(Decision(telemetry.hour, zone.name, 21, 24, "Fast comfort guardrail: warm occupied zone", "guardrail"))
            elif zone.temperature_c < 20 or zone.pmv < -0.7:
                decisions.append(Decision(telemetry.hour, zone.name, 22, 25, "Fast comfort guardrail: cool occupied zone", "guardrail"))
        return decisions


class GridAwareController:
    """Tool-call compatible supervisory policy; an OSS LLM can invoke the same action surface."""

    def decide(self, telemetry: Telemetry) -> list[Decision]:
        peak = telemetry.tariff_per_kwh >= 0.30 or telemetry.carbon_g_per_kwh >= 650
        clean_window = telemetry.tariff_per_kwh <= 0.10 and telemetry.outdoor_c > 22
        decisions: list[Decision] = []
        for zone in telemetry.zones:
            if not zone.occupied and telemetry.hour % 24 == 7:
                heat, cool = clamp(21, 23.0)
                reason = "Occupancy starts next hour: pre-condition zone to protect morning comfort."
            elif not zone.occupied:
                heat, cool = clamp(18, 28)
                reason = "Unoccupied: widen deadband to avoid conditioning empty space."
            elif clean_window:
                heat, cool = clamp(21, 23)
                reason = "Low-cost, low-carbon period: pre-cool occupied zone before evening peak."
            elif peak:
                heat, cool = clamp(21, 26.0)
                reason = "High-carbon/high-tariff period: coast occupied zone to reduce load while staying within comfort bounds."
            else:
                heat, cool = clamp(21, 24.0)
                reason = "Normal grid conditions: maintain comfort-optimal occupied setpoints."
            decisions.append(Decision(telemetry.hour, zone.name, heat, cool, reason))
        return decisions


def apply(decisions: list[Decision], zones: list[ZoneState]) -> None:
    by_zone = {d.zone: d for d in decisions}
    for zone in zones:
        if d := by_zone.get(zone.name):
            zone.heating_setpoint_c, zone.cooling_setpoint_c = clamp(d.heating_c, d.cooling_c)
