from ecoloop.controller import GridAwareController, clamp, lighting_target, native_lighting_fraction
from ecoloop.energyplus_adapter import zone_pmv_key
from ecoloop.models import Telemetry, ZoneState


def test_setpoints_are_clamped():
    assert clamp(3, 99) == (15.0, 30.0)


def test_peak_policy_coasts_within_pmv_headroom():
    zone = ZoneState("Core", 24, 0.2, True, 21, 24)
    actions = GridAwareController().decide(Telemetry(18, 30, 1, [zone], 720, 0.31))
    assert actions[0].cooling_c == 24.6


def test_peak_policy_does_not_widen_a_zone_at_the_comfort_bound():
    zone = ZoneState("Core", 25, 0.5, True, 21, 24)
    actions = GridAwareController().decide(Telemetry(18, 30, 1, [zone], 720, 0.31))
    assert actions[0].cooling_c == 24.0


def test_zone_pmv_key_uses_energyplus_people_suffix():
    assert zone_pmv_key("Core_bottom") == "CORE_BOTTOM PEOPLE"


def test_native_lighting_fraction_matches_bldg_light_sch():
    assert native_lighting_fraction(10, 2, False) == 0.9   # Monday midday
    assert native_lighting_fraction(2, 2, False) == 0.05   # Monday, 2am
    assert native_lighting_fraction(10, 1, False) == 0.05  # Sunday
    assert native_lighting_fraction(10, 2, True) == 0.05   # holiday overrides weekday


def test_lighting_target_dims_only_below_full_occupancy_during_core_hours():
    assert lighting_target(0.9, 1.0) == 0.9      # fully occupied: no dimming
    assert lighting_target(0.9, 0.0) == 0.27     # empty building: floor, never fully off
    assert lighting_target(0.9, 0.5) == 0.45     # half-occupied: proportional
    assert lighting_target(0.3, 0.0) == 0.3      # below the 0.5 threshold: native untouched
