"""2.26.0: uncontrolled loads in the live distribution, EV charge over two nights, trips and stays in
the plan, residence type, thermal model plausibility."""
from datetime import datetime, timedelta, timezone

import pytest

from custom_components.power_controller.const import DeviceType, GridMode, PhasePair, residence_type
from custom_components.power_controller.distributor import PowerDistributor
from custom_components.power_controller.planner import EnergyPlanner, ev_delay_cost
from custom_components.power_controller.thermodynamics import ThermalZoneModel

NOW = datetime(2027, 1, 13, 6, 0, tzinfo=timezone.utc)
LIM = {"L1": 63.0, "L2": 63.0, "L3": 63.0}
CUR = {"L1": 5.0, "L2": 5.0, "L3": 5.0}


def _heater(eid, planned, live=0.0, prio=5, nominal=1.0, kind="on_off", **kw):
    return {"entry_id": eid, "device_type": DeviceType.CLIMATE_HEATING, "phase_pair": PhasePair.L1_L2,
            "nominal_power_kw": nominal, "live_power_kw": live, "dist_priority": prio, "committed": True,
            "planned_kw": planned, "heater_kind": kind, **kw}


def _ev(**kw):
    return {"entry_id": "ev", "device_type": DeviceType.EV_CHARGER, "phase_pair": PhasePair.L2_L3,
            "nominal_power_kw": 7.0, "min_power_kw": 1.38, "plan_priority": 5, "committed": True,
            "connected": True, **kw}


# ---------------------------------------------------------------- live distribution
def test_uncontrolled_load_leaves_no_room_for_the_last_heater():
    d = PowerDistributor()
    devs = [_heater("first", 1.5, live=1.0, prio=1, nominal=1.5, kind="stepless"), _heater("last", 1.0, live=1.0, prio=2)]
    before = d.distribute(devs, 4.0, LIM, CUR)
    assert before["last"].allowed_kw == 1.0
    a = d.distribute(devs, 4.0, LIM, CUR, uncontrolled_kw=2.5)       # washing machine + dishwasher
    assert a["first"].allowed_kw == 1.5
    assert a["last"].allowed_kw == 0.0 and a["last"].reason == "blocked"
    assert d.last_summary["uncontrolled_kw"] == 2.5 and d.last_summary["budget_kw"] == 4.0
    # the machines are done: the heater gets its power back
    assert d.distribute(devs, 4.0, LIM, CUR, uncontrolled_kw=0.4)["last"].allowed_kw == 1.0


def test_uncontrolled_load_above_the_budget_blocks_all_heaters_without_negative_room():
    d = PowerDistributor()
    a = d.distribute([_heater("a", 1.0), _heater("b", 1.0)], 3.0, LIM, CUR, uncontrolled_kw=5.0)
    assert all(x.allowed_kw == 0.0 for x in a.values())
    assert d.last_summary["unused_kw"] == 0.0


def test_ev_grant_is_not_reduced_twice_by_the_house_load():
    """The EV's current already gives way to the measured house load (feed-forward)."""
    d = PowerDistributor()
    ev = {**_ev(), "planned_kw": 3.0, "live_power_kw": 3.0, "dist_priority": 5, "min_current_a": 6.0}
    assert d.distribute([ev], 4.0, LIM, CUR, uncontrolled_kw=1.5)["ev"].allowed_kw == 3.0


# ---------------------------------------------------------------- EV: two cheap nights
def _day_night(start_h):
    return [0.7 if (start_h + h) % 24 >= 22 or (start_h + h) % 24 < 6 else 0.9 for h in range(72)]


def test_big_charge_waits_for_the_second_cheap_night():
    """Morning, more energy needed than one night has room for: nothing at the day price."""
    p = EnergyPlanner()
    prices = _day_night(6)
    p.optimize_72h(NOW, GridMode.HOME, prices, [15.0] * 72, [1.5] * 72, 5.0, 63.0,
                   [_ev(energy_needed_kwh=40.0, charging=True)], ev_delay_penalty=0.02, ev_pause_penalty=1.0,
                   ev_min_block_h=1.0)
    plan = p.last_result.plans["ev"]
    assert p.last_result.unmet["ev"] < 0.1
    assert sum(k for k, pr in zip(plan, prices) if pr > 0.8) < 1.0
    assert sum(plan[16:24]) > 20 and sum(plan[40:48]) > 10            # tonight first, then the next night


def test_delay_cost_steps():
    assert ev_delay_cost(20, 0.02) == 0.0
    assert ev_delay_cost(44, 0.02) == pytest.approx(0.08)
    assert ev_delay_cost(58, 0.02) == pytest.approx(0.096 + 0.2)


# ---------------------------------------------------------------- trips and stays
def test_trip_ends_at_the_arrival_and_stay_ends_at_the_departure():
    m = EnergyPlanner._away_mask
    h = lambda x: NOW + timedelta(hours=x)  # noqa: E731
    p = EnergyPlanner()
    trip = m(p, NOW, 48, GridMode.HOME, h(30), h(10))                 # leave in 10 h, back in 30 h
    assert not any(trip[:10]) and all(trip[10:30]) and not any(trip[30:])
    stay = m(p, NOW, 48, GridMode.AWAY, h(10), h(30))                 # arrive in 10 h, leave in 30 h
    assert all(stay[:10]) and not any(stay[10:30]) and all(stay[30:])
    # an old time before the first one is ignored (as before 2.26.0)
    assert m(p, NOW, 48, GridMode.HOME, h(-5), h(10)) == [False] * 10 + [True] * 38
    assert m(p, NOW, 48, GridMode.AWAY, h(10), h(-5)) == [True] * 10 + [False] * 38


def test_residence_type_default():
    assert residence_type({}) == "primary"
    assert residence_type({"booking_calendar": "calendar.stays"}) == "part_time"
    assert residence_type({"booking_calendar": "calendar.stays", "residence_type": "primary"}) == "primary"


# ---------------------------------------------------------------- thermal model
def test_far_too_weak_heat_response_is_not_used_by_the_plan():
    z = ThermalZoneModel("floor", alpha=5.0, beta=0.4)
    z.samples, z.alpha, z.beta = 100, 0.2, 0.43
    assert z.implausible and not z.at_limit and z.status == "unreliable"
    assert z.plan_params == (5.0, 0.4) and z.summary()["implausible"] is True
    z.alpha = 1.5                                                     # a normal difference is trusted
    assert not z.implausible and z.plan_params == (1.5, 0.43)
    z.set_manual(0.2, 0.43, freeze=True)
    assert not z.implausible and z.plan_params == (0.2, 0.43)


def test_full_power_warmup_uses_the_comfort_target_as_setpoint():
    f = EnergyPlanner._heating_setpoints
    plan, req, temps = [1.0] * 6, [20, 20, 20, 25, 25, 25], [22.0, 21.8, 21.6, 21.5, 21.4, 21.3]
    assert f(plan, req, temps, 1.0) == [25.0] * 6                      # never the falling prediction
    assert f(plan, req, temps)[0] == 22.0
    assert f([0.0] * 6, req, temps, 1.0)[:3] == [20.0] * 3             # not planned: eco
    far = f([1.0] * 12, [20] * 10 + [25] * 2, [22.0] * 12, 1.0)
    assert far[0] == 22.0 and far[9] == 25.0                          # only close to the comfort period
