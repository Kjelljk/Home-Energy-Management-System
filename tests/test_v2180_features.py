"""2.18.0: heater mode / fan while controlled."""
from custom_components.power_controller.climate_modes import describe, deviations, match_option, normal_modes


def test_normal_modes_follow_the_devices_own_options():
    attrs = {"hvac_modes": ["off", "heat", "cool"], "fan_modes": ["Auto", "Low", "Silent"], "fan_mode": "Silent"}
    assert normal_modes("heat", "auto", attrs) == ("heat", "Auto")          # the device's own spelling
    assert normal_modes("heat", "auto", {"hvac_modes": ["off", "heat"]}) == ("heat", None)   # no fan
    assert normal_modes(None, "", attrs) == (None, None)                    # empty = never changed
    assert match_option("AUTO", ["auto"]) == "auto" and match_option("turbo", ["auto"]) is None
    assert deviations("heat", attrs, "heat", "Auto") == ["fan"]
    assert deviations("off", attrs, "heat", "Auto") == ["mode", "fan"]
    assert deviations("heat", {**attrs, "fan_mode": "Auto"}, "heat", "Auto") == []
    assert describe("off", attrs, ["mode", "fan"]) == "mode Off, fan Silent"
