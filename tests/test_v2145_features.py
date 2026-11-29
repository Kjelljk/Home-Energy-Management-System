"""2.14.5: bedrooms stay cool while sleeping; climate setpoints the device accepts; rejected setpoints reported."""

from custom_components.power_controller.actuation import climate_valid_temp
from custom_components.power_controller.const import DeviceType, GridMode, PhasePair
from custom_components.power_controller.planner import EnergyPlanner


def _night_cheap(base_timestamp, room_type, sleep_hours=0):
    # eco 19 for 12 h, then comfort 22.5; very cheap power in hours 2-4, expensive later
    dev = {"entry_id": "br", "device_type": DeviceType.CLIMATE_HEATING, "phase_pair": PhasePair.L1_L2,
           "nominal_power_kw": 1.0, "plan_priority": 3, "committed": True, "alpha": 3.0, "beta": 0.02,
           "current_temp": 19.0, "eco_temp": 19.0, "room_type": room_type,
           "sleep_72h": [True] * sleep_hours + [False] * (72 - sleep_hours),
           "target_temps_72h": [19.0] * 12 + [22.5] * 3 + [19.0] * 57}
    p = EnergyPlanner()
    p.optimize_72h(now=base_timestamp, mode=GridMode.HOME, prices_72h=[1.0, 1.0, 0.05, 0.05, 0.05] + [3.0] * 67,
                   outdoor_temps_72h=[0.0] * 72, baseload_72h=[0.3] * 72, tariff_limit_kw=10.0,
                   phase_limit_a=63.0, devices=[dev])
    return p.last_result.predicted_temps["br"]


def test_bedroom_not_preheated_while_sleeping(base_timestamp):
    bed = _night_cheap(base_timestamp, "bedroom", sleep_hours=7)        # cheap hours 2-4 are sleeping hours
    assert max(bed[:7]) <= 19.0 + 0.1                   # cool while sleeping, no cheap-price pre-heat
    assert bed[11] >= 22.5 - 0.05                       # warm when the comfort period starts


def test_bedroom_may_preheat_when_awake(base_timestamp):
    # owner: awake (follow the house) from hour 2 – cheap heat may be stored before the comfort period
    bed = _night_cheap(base_timestamp, "bedroom", sleep_hours=2)
    assert max(bed[:2]) <= 19.0 + 0.1
    assert max(bed[2:10]) > 19.5
    living = _night_cheap(base_timestamp, "living_room")
    assert max(living[:10]) > 19.5                      # living rooms: unchanged


def test_climate_value_within_device_range_and_step():
    assert climate_valid_temp(19.0, 5, 35, 0.5) == 19.0
    assert climate_valid_temp(19.3, 5, 35, 0.5) == 19.5
    assert climate_valid_temp(19.3, 5, 35, 1) == 19.0
    assert climate_valid_temp(25.0, 5, 22, 0.5) == 22.0
    assert climate_valid_temp(3.0, 7, 30, None) == 7.0
    assert climate_valid_temp(21.0, None, "x", "bad") == 21.0


def test_sleeping_bedroom_does_not_warm_up_for_a_comfort_period(base_timestamp):
    """Owner: comfort from 07:00 in the schedule, but the bedroom sleeps until 07:00 -> no heating
    before it is awake (the room is cold at 07:00 and warms up after)."""
    dev = {"entry_id": "br", "device_type": DeviceType.CLIMATE_HEATING, "phase_pair": PhasePair.L1_L2,
           "nominal_power_kw": 1.0, "plan_priority": 3, "committed": True, "alpha": 3.0, "beta": 0.02,
           "current_temp": 19.0, "eco_temp": 19.0, "room_type": "bedroom",
           "sleep_72h": [True] * 7 + [False] * 65,
           "target_temps_72h": [19.0] * 7 + [22.0] * 4 + [19.0] * 61}
    p = EnergyPlanner()
    p.optimize_72h(now=base_timestamp, mode=GridMode.HOME, prices_72h=[1.0] * 72,
                   outdoor_temps_72h=[0.0] * 72, baseload_72h=[0.3] * 72, tariff_limit_kw=10.0,
                   phase_limit_a=63.0, devices=[dev])
    temps = p.last_result.predicted_temps["br"]
    assert max(temps[:7]) <= 19.0 + 0.1                 # no warm-up while sleeping
    assert max(temps[7:11]) > 19.5                      # heating once awake
    assert max(p.last_result.setpoints["br"][:7]) <= 19.0
