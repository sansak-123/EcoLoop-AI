from ecoloop.controller import GridAwareController, clamp
from ecoloop.models import Telemetry, ZoneState


def test_setpoints_are_clamped():
    assert clamp(3, 99) == (18.0, 30.0)


def test_peak_policy_coasts_occupied_zone():
    zone = ZoneState("Core", 24, 0.2, True, 21, 24)
    actions = GridAwareController().decide(Telemetry(18, 30, 1, [zone], 720, 0.31))
    assert actions[0].cooling_c == 26
