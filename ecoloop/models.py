from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


@dataclass
class ZoneState:
    name: str
    temperature_c: float
    pmv: float
    occupied: bool
    cooling_setpoint_c: float
    heating_setpoint_c: float


@dataclass
class Telemetry:
    hour: int
    outdoor_c: float
    hvac_kwh: float
    zones: list[ZoneState]
    carbon_g_per_kwh: float
    tariff_per_kwh: float

    def json(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Decision:
    hour: int
    zone: str
    heating_c: float
    cooling_c: float
    reason: str
    source: str = "supervisory_agent"

    def json(self) -> dict[str, Any]:
        return asdict(self)
