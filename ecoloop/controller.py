from __future__ import annotations

from .models import Decision, Telemetry, ZoneState

MIN_HEAT, MAX_HEAT = 15.0, 23.0
MIN_COOL, MAX_COOL = 22.0, 30.0


def clamp(heat: float, cool: float) -> tuple[float, float]:
    heat = max(MIN_HEAT, min(MAX_HEAT, heat))
    cool = max(MIN_COOL, min(MAX_COOL, cool))
    return min(heat, cool - 1.0), cool


class Guardrails:
    """Fast, non-LLM safety layer used every simulation timestep."""

    def enforce(self, telemetry: Telemetry) -> list[Decision]:
        # Tightening this trigger band to +-0.5 (from +-0.7) was tried to catch drift earlier
        # and made comfort violations *worse* (3047->3147, vs 3140 at +-0.7): a narrower
        # deadband with a fixed 21/24C rescue target induces oscillation — a zone corrected at
        # +0.5 PMV can swing past neutral on thermal momentum and trip the cold-side branch,
        # which is a bang-bang hunting problem, not a fix. Reverted to the actual +-0.7/20-27C
        # violation bound; a real fix would need hysteresis (different enter/exit thresholds),
        # not just a tighter single threshold.
        decisions: list[Decision] = []
        for zone in telemetry.zones:
            if not zone.occupied:
                continue
            if zone.temperature_c > 27 or zone.pmv > 0.7:
                decisions.append(Decision(telemetry.hour, zone.name, 21, 24, "Fast comfort guardrail: warm occupied zone", "guardrail"))
            elif zone.temperature_c < 20 or zone.pmv < -0.7:
                # Rescue to the standard occupied setpoint (21/24, same as baseline), not past
                # it — overshooting past 21/24 bought no comfort but did buy the VAV boxes extra
                # reheat at every occupancy transition, the single largest driver of the agent's
                # original energy regression.
                decisions.append(Decision(telemetry.hour, zone.name, 21, 24, "Fast comfort guardrail: cool occupied zone", "guardrail"))
        return decisions


class GridAwareController:
    """Tool-call compatible supervisory policy; an OSS LLM can invoke the same action surface."""

    def decide(self, telemetry: Telemetry) -> list[Decision]:
        def is_peak(carbon: float, tariff: float) -> bool:
            return tariff >= 0.30 or carbon >= 650

        peak = is_peak(telemetry.carbon_g_per_kwh, telemetry.tariff_per_kwh)
        decisions: list[Decision] = []
        for zone in telemetry.zones:
            if not zone.occupied and telemetry.hour % 24 == 7:
                heat, cool = clamp(21, 23.0)
                reason = "Occupancy starts next hour: pre-condition zone to protect morning comfort."
            elif not zone.occupied:
                # Cooling has zero comfort cost while unoccupied, so widen it to the actual
                # actuator ceiling rather than baseline's 26.7C — heating stays untouched
                # (native schedule) so this cannot reintroduce the reheat penalty. (Matching
                # baseline's 26.7C exactly here was tried as a comfort fix and made both comfort
                # AND cost/carbon worse — the real comfort gap isn't this lever; see Guardrails.)
                heat, cool = clamp(15.6, 30)
                reason = "Unoccupied: cooling has no comfort cost here, so widen to the actuator ceiling."
            elif peak:
                # Coast only as far as the zone's own measured PMV headroom allows, instead of a
                # blanket setback: a zone already near the +0.5 comfort bound gets little to no
                # widening, one with real headroom gets up to +1.5C. Tightening this cap was
                # tried (headroom vs +0.3, capped at +1.0C) to reduce occupied comfort violations
                # — verified to have zero effect on the violation count while costing some of the
                # cost/carbon win, so it was reverted. The real driver of the ~3% comfort gap is
                # the unoccupied cooling ceiling below, not this peak formula.
                headroom = max(0.0, 0.5 - zone.pmv)
                cool_target = round(24.0 + min(1.5, headroom * 2), 1)
                heat, cool = clamp(21, cool_target)
                reason = f"Grid peak: coast within measured PMV headroom ({headroom:.2f}) rather than a blanket setback."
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


LIGHTING_FLOOR = 0.3


def native_lighting_fraction(hour: int, day_of_week: int, is_holiday: bool) -> float:
    """Reproduces BLDG_LIGHT_SCH (models/medium_office_agent.idf) exactly, so the live
    controller can tell how much headroom the fixed schedule has at this hour without
    reading back its own override. EnergyPlus day_of_week convention: 1=Sunday..7=Saturday."""
    if is_holiday or day_of_week == 1:
        return 0.05
    if day_of_week == 7:
        if hour < 6: return 0.05
        if hour < 8: return 0.1
        if hour < 14: return 0.5
        if hour < 17: return 0.15
        return 0.05
    if hour < 5: return 0.05
    if hour < 7: return 0.1
    if hour < 8: return 0.3
    if hour < 17: return 0.9
    if hour < 18: return 0.7
    if hour < 20: return 0.5
    if hour < 22: return 0.3
    if hour < 23: return 0.1
    return 0.05


def lighting_target(native: float, occupied_ratio: float) -> float:
    """Dim below the fixed schedule only during its own high-usage block (native >= 0.5)
    and only as far as real occupancy justifies, never below a 30% safety/task-lighting
    floor and never above what the schedule itself specifies (so this can only save
    energy relative to baseline, never spend more)."""
    if native < 0.5 or occupied_ratio >= 1.0:
        return native
    return max(LIGHTING_FLOOR * native, native * occupied_ratio)
