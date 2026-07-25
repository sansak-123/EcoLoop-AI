from __future__ import annotations


def grid_signal(hour: int) -> tuple[float, float]:
    """Representative hourly marginal grid intensity and tariff.

    This deterministic feed can be replaced with a local utility or Electricity Maps adapter.
    """
    h = hour % 24
    if 17 <= h <= 21:
        return 720.0, 0.31
    if 10 <= h <= 16:
        return 520.0, 0.20
    if 0 <= h <= 5:
        return 290.0, 0.09
    return 390.0, 0.13


def outlook(hour: int, horizon: int = 6) -> list[dict[str, float | int]]:
    return [
        {"hour": hour + i, "carbon_g_per_kwh": grid_signal(hour + i)[0], "tariff_per_kwh": grid_signal(hour + i)[1]}
        for i in range(horizon)
    ]
