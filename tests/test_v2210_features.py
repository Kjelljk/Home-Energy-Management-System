"""2.21.0: the hot-water tank is used as a store between its minimum and nominal temperature."""
from datetime import datetime, timedelta, timezone

from custom_components.power_controller.const import DeviceType, GridMode, PhasePair
from custom_components.power_controller.planner import EnergyPlanner

T0 = datetime(2026, 12, 7, 0, 0, tzinfo=timezone.utc)      # Monday, legionella done just now


def _tank(**kw):
    dev = {"entry_id": "vvb", "device_type": DeviceType.CLIMATE_HOTWATER, "phase_pair": PhasePair.L2_L3,
           "nominal_power_kw": 2.0, "plan_priority": 1, "committed": True, "current_temp": 60.0,
           "tank_volume_l": 200, "min_temps_72h": [50.0] * 72, "nominal_temp": 65.0, "min_temp": 50.0,
           "daily_quota_hours": 3.0, "last_legionella_ts": T0}
    dev.update(kw)
    return dev


def _prices():
    # cheap 00–06, dear 06–22, medium 22–24, every day
    return [0.3 if h % 24 < 6 else (2.0 if h % 24 < 22 else 1.0) for h in range(72)]


def _run(dev):
    p = EnergyPlanner()
    p.optimize_72h(T0, GridMode.HOME, _prices(), [0.0] * 72, [0.3] * 72, 10.0, 63.0, [dev])
    r = p.last_result
    spp = len(r.plans["vvb"]) // 72
    plan, pr = r.plans["vvb"], _prices()
    cost = sum(plan[t] * pr[t // spp] / spp for t in range(len(plan)))
    dear = sum(plan[t] / spp for t in range(len(plan)) if 6 <= (t // spp) % 24 < 22)
    return r, spp, cost, dear


def test_tank_heats_in_cheap_hours_and_coasts_through_dear_ones():
    # before 2.21.0 the floor was the nominal temperature in every awake hour
    old_floor = [65.0 if 6 <= h % 24 < 23 else 50.0 for h in range(72)]
    _r0, _s0, cost_old, dear_old = _run(_tank(min_temps_72h=old_floor))
    r, spp, cost, dear = _run(_tank())
    temps = r.predicted_temps["vvb"]
    assert cost < 0.7 * cost_old and dear < 0.7 * dear_old
    assert max(temps) <= 65.0 + 0.05                      # never above the thermostat's nominal
    assert min(temps) >= 50.0 - 0.3                       # never below the minimum
    assert min(temps[6 * spp:22 * spp]) < 56.0            # the store is used during the day
    first_day = r.plans["vvb"][:24 * spp]
    assert sum(first_day[:6 * spp]) > 0                   # filled in the cheap night hours


def test_tank_ceiling_after_legionella_is_feasible():
    long_ago = T0 - timedelta(days=10)
    p = EnergyPlanner()
    p.optimize_72h(T0, GridMode.HOME, _prices(), [0.0] * 72, [0.3] * 72, 10.0, 63.0,
                   [_tank(last_legionella_ts=long_ago)])
    r = p.last_result
    assert r.solver != "fallback"
    assert r.legionella_slots["vvb"]
    assert max(r.predicted_temps["vvb"]) > 65.0            # the cycle goes above nominal


# ---------------------------------------------------------------- 2.21.1: thermal model guards
def test_zone_model_stuck_at_limit_is_unreliable_and_plans_with_start_values():
    from custom_components.power_controller.thermodynamics import ThermalZoneModel
    z = ThermalZoneModel("bad", alpha=2.857, beta=0.08)
    # a reading held constant (floor sensor under thermostat control) while the heater cycles
    for i in range(300):
        z.update_rls(29.0, 29.0, 3.0, 0.95 if i % 2 else 0.0, 0.25)
    assert z.at_limit and z.status == "unreliable"
    assert z.plan_params == (z.seed_alpha, z.seed_beta)
    assert z.summary()["at_limit"] is True
    # a real room: warms with heat, cools towards outside -> learns, trusted
    ok = ThermalZoneModel("ok", alpha=2.857, beta=0.08)
    t = 20.0
    for i in range(300):
        p = 0.95 if (i // 8) % 2 else 0.0
        nxt = t + (2.0 * p - 0.06 * (t - 3.0)) * 0.25
        ok.update_rls(t, nxt, 3.0, p, 0.25)
        t = nxt
    assert not ok.at_limit and ok.status == "stable"
    assert ok.plan_params == (ok.alpha, ok.beta)
    z.reset()
    assert not z.at_limit and z.status == "learning"
