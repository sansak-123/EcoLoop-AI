from ecoloop.controller import GridAwareController, clamp
from ecoloop.energyplus_adapter import zone_pmv_key
from ecoloop.models import Telemetry, ZoneState


def test_setpoints_are_clamped():
    assert clamp(3, 99) == (18.0, 30.0)


def test_peak_policy_coasts_occupied_zone():
    zone = ZoneState("Core", 24, 0.2, True, 21, 24)
    actions = GridAwareController().decide(Telemetry(18, 30, 1, [zone], 720, 0.31))
    assert actions[0].cooling_c == 26


def test_zone_pmv_key_uses_energyplus_people_suffix():
    assert zone_pmv_key("Core_bottom") == "CORE_BOTTOM PEOPLE"
