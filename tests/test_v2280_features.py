"""2.28.0: the car's own data – charge timer, preheating, outdoor temperature."""
from datetime import datetime, timedelta, timezone

import pytest

from custom_components.power_controller import ev_car
from custom_components.power_controller.const import DeviceType, DistStatus, GridMode, PhasePair
from custom_components.power_controller.distributor import PowerDistributor
from custom_components.power_controller.planner import EnergyPlanner, ev_loss_shares

NOW = datetime(2026, 12, 9, 20, tzinfo=timezone.utc)
PRICES = [1.0 - 0.5 * ((20 + q // 4) % 24 in (2, 3, 4)) - 0.8 * ((20 + q // 4) % 24 in (13, 14)) for q in range(288)]


def _ev(need, **kw):
    return {"entry_id": "ev", "device_type": DeviceType.EV_CHARGER, "phase_pair": PhasePair.L2_L3,
            "nominal_power_kw": 7.36, "min_power_kw": 1.38, "plan_priority": 2, "committed": True,
            "connected": True, "energy_needed_kwh": need, "finish_by": None, **kw}


def _plan(ev, cap=9.0, solver="lp", **kw):
    p = EnergyPlanner()
    if solver != "lp":
        def fail(*a, **k):
            raise RuntimeError
        p._solve_lp = fail
    plans = p.optimize_72h(NOW, GridMode.HOME, PRICES, [0.0] * 72, [1.0] * 72, 10.0, 63.0, [ev],
                           hourly_cap_kwh_72h=[cap] * 72, ev_pause_penalty=3, ev_min_block_h=1, **kw)
    assert p.last_result.solver == solver
    return plans["ev"], p.last_result


def test_time_entities_and_window_across_midnight():
    assert ev_car.parse_hhmm("22:05:00") == 1325 and ev_car.parse_hhmm("2026-12-09 06:30:00") == 390
    assert ev_car.parse_hhmm("unknown") is None and ev_car.parse_hhmm(None) is None
    w = (22 * 60, 6 * 60)
    assert ev_car.in_window(23 * 60, w) and ev_car.in_window(0, w) and not ev_car.in_window(6 * 60, w)
    assert ev_car.in_window(700, None) and ev_car.in_window(700, (60, 60))
    m = ev_car.window_mask(NOW, 288, (22 * 60 + 5, 6 * 60))
    assert m[:10] == [False] * 9 + [True] and m[39] and not m[40]        # 22:05 -> from 22:15, to 06:00


@pytest.mark.parametrize("solver", ["lp", "fallback"])
def test_plan_only_charges_inside_the_cars_timer(solver):
    mask = ev_car.window_mask(NOW, 288, (22 * 60, 6 * 60))
    free, _ = _plan(_ev(20.0), solver=solver)
    assert any(kw > 0 and not mask[t] for t, kw in enumerate(free))          # the cheapest hours are at 13–15
    plan, res = _plan(_ev(20.0, charge_mask_15m=mask, charging=True), solver=solver)
    assert not any(kw > 0 and not mask[t] for t, kw in enumerate(plan))
    assert sum(plan) / 4 == pytest.approx(20.0, abs=0.2) and res.unmet["ev"] < 0.2
    # the deadline comes before the timer starts: reported, not planned outside
    plan, res = _plan(_ev(20.0, charge_mask_15m=mask, finish_by=NOW + timedelta(hours=1)), solver=solver)
    assert sum(plan) == 0 and res.unmet["ev"] == pytest.approx(20.0, abs=0.1)


@pytest.mark.parametrize("solver", ["lp", "fallback"])
def test_preheating_is_a_fixed_load_on_top_of_the_charge(solver):
    ready = NOW + timedelta(hours=11)                                        # 07:00
    pre = ev_car.preheat_profile(ev_car.preheat_intervals([ready], None, NOW), NOW, 288, lambda h: 4.0)
    assert [t for t, v in enumerate(pre) if v] == [42, 43] and pre[42] == 4.0
    plan, res = _plan(_ev(0.0, preheat_15m=pre), solver=solver)              # target reached: only the preheating
    assert [round(v, 2) for v in plan[40:46]] == [0, 0, 4.0, 4.0, 0, 0] and sum(plan) == pytest.approx(8.0)
    mask = ev_car.window_mask(NOW, 288, (22 * 60, 6 * 60))
    plan, res = _plan(_ev(30.0, preheat_15m=pre, charge_mask_15m=mask), solver=solver)
    assert plan[42] == plan[43] == 4.0 and (sum(plan) - 8.0) / 4 == pytest.approx(30.0, abs=0.3)
    plan, _ = _plan(_ev(60.0, preheat_15m=pre, finish_by=ready), solver=solver)
    assert max(plan) <= 7.36 + 1e-6                                           # never above the charger
    for h in range(72):
        assert 1.0 + sum(plan[h * 4:h * 4 + 4]) / 4 <= 9.0 + 1e-3
    assert sum(_plan(_ev(0.0, preheat_15m=pre, connected=False), solver=solver)[0]) == 0


def test_preheating_leaves_less_for_others_and_is_in_the_forecast_when_uncommitted():
    pre = [4.0, 4.0] + [0.0] * 286
    _, res = _plan(_ev(0.0, preheat_15m=pre))
    assert res.uncontrolled_72h[:3] == [4.0, 4.0, 0.0]
    p = EnergyPlanner()
    plan = p.optimize_72h(NOW, GridMode.HOME, PRICES, [0.0] * 72, [1.0] * 72, 10.0, 63.0,
                          [_ev(0.0, preheat_15m=pre, committed=False)])["ev"]
    assert plan[:3] == [4.0, 4.0, 0.0] and p.last_result.uncontrolled_72h[:3] == [4.0, 4.0, 0.0]


def test_intervals_merge_and_partial_quarters():
    t = NOW + timedelta(minutes=10)
    iv = ev_car.preheat_intervals([t + timedelta(minutes=20)], t + timedelta(minutes=25), t)
    assert iv == [(t - timedelta(minutes=10), t + timedelta(minutes=25))]
    assert ev_car.preheat_profile([(t, t + timedelta(minutes=20))], NOW, 3, lambda h: 3.0) == [1.0, 3.0, 0.0]


@pytest.mark.parametrize("on,req,out", [
    (True, "timer", True), (True, "now_from_remote", True), (True, "no_request", False), (True, "now_from_hmi", False),
    (True, "undefined", False), (True, "heater_from_hmi", False), (False, "timer", False), (True, None, True),
    (None, "timer", None), (None, None, None)])
def test_preheating_or_driving(on, req, out):
    assert ev_car.is_preheating(on, req) is out


def test_calendar_start_is_the_ready_time():
    ev = [{"start": "2026-12-10T07:00:00+00:00", "end": "2026-12-10T08:00:00+00:00"}, {"start": "2026-12-11"}]
    assert ev_car.ready_times(ev, datetime.fromisoformat) == [datetime(2026, 12, 10, 7, tzinfo=timezone.utc)]


def test_car_temperature_fades_into_the_forecast_and_changes_the_loss():
    s = ev_car.blend_outdoor([0.0] * 10, -6.0)
    assert s[0] == -6.0 and s[3] == -3.0 and s[6] == s[9] == 0.0
    assert ev_car.blend_outdoor([1.0, 2.0], None) == [1.0, 2.0]
    dev = {"loss_warm": 0.08, "loss_cold": 0.20}
    cold = ev_loss_shares({**dev, "outdoor_temps_72h": s}, [0.0] * 288, 288, 0.25)
    assert cold[0] > cold[12] > cold[30] == ev_loss_shares(dev, [0.0] * 288, 288, 0.25)[30]


def test_preheat_power_follows_temperature_and_measurements():
    assert ev_car.preheat_kw(15, 2.5, 4.0) == 2.5 and ev_car.preheat_kw(-20, 2.5, 4.0) == 4.0
    base = ev_car.preheat_kw(0, 2.5, 4.0)
    learned = ev_car.preheat_kw(0, 2.5, 4.0, [[0, 4.2]] * 6)
    assert base == pytest.approx(3.4) and 4.0 < learned < 4.2


def test_preheating_goes_before_heaters_but_never_above_the_budget():
    d = PowerDistributor()
    heater = {"entry_id": "h", "device_type": DeviceType.CLIMATE_HEATING, "phase_pair": PhasePair.L1_L2,
              "nominal_power_kw": 2.0, "planned_kw": 2.0, "live_power_kw": 0.0, "dist_priority": 1, "committed": True}
    car = {"entry_id": "ev", "device_type": DeviceType.EV_CHARGER, "phase_pair": PhasePair.L2_L3, "min_current_a": 6,
           "nominal_power_kw": 7.36, "planned_kw": 4.25, "live_power_kw": 0.0, "dist_priority": 9, "committed": True}
    lim = {"L1": 63.0, "L2": 63.0, "L3": 63.0}
    a = d.distribute([heater, {**car, "preheat": True}], 5.0, lim, {})
    assert a["ev"].allowed_kw == pytest.approx(4.25) and a["h"].allowed_kw == 0.0
    a = d.distribute([heater, car], 5.0, lim, {})
    assert a["h"].allowed_kw == 2.0 and a["ev"].allowed_kw <= 3.0
    a = d.distribute([heater, {**car, "preheat": True}], 1.0, lim, {})       # below 6 A: nothing
    assert a["ev"].allowed_kw == 0.0 and a["ev"].status == DistStatus.HOLD
