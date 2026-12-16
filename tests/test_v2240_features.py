"""2.24.0: plan never above the hour allowance, comfort tolerance, EV charging losses and the
optimal current range, a running charge goes on, and calmer EV control in real time."""
from datetime import datetime, timezone

import pytest

from custom_components.power_controller.const import DeviceType, GridMode, PhasePair
from custom_components.power_controller.distributor import PowerDistributor
from custom_components.power_controller.planner import EnergyPlanner, ev_loss_shares

NOW = datetime(2026, 12, 9, 20, tzinfo=timezone.utc)


def _heater(eid, zone, p, temp, prio=1, tol=None, targets=None):
    d = {"entry_id": eid, "device_type": DeviceType.CLIMATE_HEATING, "zone_id": zone, "phase_pair": PhasePair.L1_L2,
         "nominal_power_kw": p, "plan_priority": prio, "committed": True, "alpha": 1.4, "beta": 0.08,
         "current_temp": temp, "target_temps_72h": targets or ([19] * 1 + [22] * 3 + [19] * 20) * 3}
    if tol is not None:
        d["comfort_tolerance_c"] = tol
    return d


def _ev(need, **kw):
    d = {"entry_id": "ev", "device_type": DeviceType.EV_CHARGER, "phase_pair": PhasePair.L2_L3,
         "nominal_power_kw": 7.36, "min_power_kw": 1.38, "plan_priority": 2, "committed": True,
         "connected": True, "energy_needed_kwh": need, "finish_by": None}
    d.update(kw)
    return d


def test_relays_are_never_rounded_up_above_the_hour_allowance():
    prices = [1.0 + 0.5 * ((q // 4) % 24 in range(7, 10)) - 0.4 * ((q // 4) % 24 in range(0, 6)) + (q % 7) * 0.01
              for q in range(288)]
    sw = {"entry_id": "sw", "device_type": DeviceType.SWITCH, "phase_pair": PhasePair.L1_L2, "nominal_power_kw": 2.0,
          "plan_priority": 3, "committed": True, "runtime_hours": 3.3, "runtime_done_today_h": 0.0,
          "schedule_mask_72h": [True] * 72}
    for elapsed in (0, 20):
        p = EnergyPlanner()
        plans = p.optimize_72h(NOW, GridMode.HOME, prices, [-5.0] * 72, [1.2] * 72, 5.0, 63.0,
                               [_heater("h1", "a", 3.0, 19.0), _heater("h2", "b", 2.0, 19.0), _ev(30), sw],
                               hourly_cap_kwh_72h=[4.85] * 72, elapsed_min=elapsed,
                               ev_pause_penalty=3, ev_min_block_h=1)
        for h in range(72):
            total = 1.2 + sum(sum(v[h * 4:(h + 1) * 4]) / 4 for v in plans.values())
            assert total <= 4.85 + 1e-3, (elapsed, h, total)


def test_comfort_tolerance_keeps_a_slow_heater_within_the_band_at_the_start():
    midnight = datetime(2026, 12, 9, 0, tzinfo=timezone.utc)
    targets = ([18] * 6 + [21] * 16 + [18] * 2) * 3          # comfort from 06:00
    prices = ([0.5] * 6 + [4.0] * 3 + [1.0] * 15) * 3        # dear morning
    temps = {}
    for tol in (None, 0.5):
        dev = _heater("hp", "z", 1.5, 21.0, prio=9, tol=tol, targets=targets)
        dev.update(alpha=1.2, beta=0.06)
        p = EnergyPlanner()
        p.optimize_72h(midnight, GridMode.HOME, prices, [-8.0] * 72, [0.5] * 72, 10.0, 63.0, [dev])
        temps[tol] = p.last_result.predicted_temps["hp"][5]   # end of 05:00–06:00
    assert temps[0.5] >= 21.0 - 0.5 - 1e-3
    assert temps[None] < temps[0.5]


def test_loss_share_warm_after_plug_in_cold_later():
    dev = {"loss_warm": 0.08, "loss_cold": 0.20, "plugged_h": 0.0}
    shares = ev_loss_shares(dev, [-10.0] * 12, 12, 1.0)
    assert shares[0] == pytest.approx(0.08)
    assert shares[3] == pytest.approx(0.20)
    assert ev_loss_shares({"loss_warm": 0.08, "loss_cold": 0.20}, [15.0], 1, 1.0)[0] == pytest.approx(0.08)
    assert ev_loss_shares({}, [0.0], 1, 1.0) == [0.0]


def test_ev_buys_the_charging_loss_from_the_grid():
    prices = [1.0] * 288
    plain = EnergyPlanner().optimize_72h(NOW, GridMode.HOME, prices, [-10.0] * 72, [0.5] * 72, 5.0, 63.0,
                                         [_ev(10.0)], hourly_cap_kwh_72h=[4.85] * 72)["ev"]
    lossy = EnergyPlanner().optimize_72h(NOW, GridMode.HOME, prices, [-10.0] * 72, [0.5] * 72, 5.0, 63.0,
                                         [_ev(10.0, loss_warm=0.1, loss_cold=0.2)], hourly_cap_kwh_72h=[4.85] * 72)["ev"]
    assert sum(plain) * 0.25 == pytest.approx(10.0, abs=0.1)
    assert sum(lossy) * 0.25 == pytest.approx(12.5, abs=0.4)     # 10 kWh into the battery at 20 % loss


def test_weak_slots_are_merged_into_fewer_slots_at_the_optimal_current():
    plan = [0.0, 2.0, 2.0, 2.0, 2.0, 0.0, 0.0, 0.0]
    out = EnergyPlanner._ev_prefer_power(plan, [1.0] * 8, None, 4, 7.36, 3.68, 5.75)
    assert sum(out) == pytest.approx(8.0)
    assert all(v == 0.0 or v >= 3.68 - 1e-6 for v in out)
    assert len(EnergyPlanner.ev_blocks(out)) == 1
    # no room for more power in the hour: the low power stays (charging on slowly beats a pause)
    across = [0.0, 0.0, 0.0, 2.0, 2.0, 0.0, 0.0, 0.0]               # 02:45–03:15, both hours full
    assert EnergyPlanner._ev_prefer_power(across, [1.0] * 8, [0.5, 0.5], 4, 7.36, 3.68, 5.75) == across


def test_a_running_charge_goes_on_instead_of_pausing_for_a_small_saving():
    prices = [1.0] * 12 + [0.9] * 8 + [1.0] * 268                 # 23:00–01:00 a little cheaper
    plans = {}
    for running in (False, True):
        plans[running] = EnergyPlanner().optimize_72h(
            NOW, GridMode.HOME, prices, [5.0] * 72, [0.5] * 72, 10.0, 63.0, [_ev(7.0, charging=running)],
            hourly_cap_kwh_72h=[9.5] * 72, ev_pause_penalty=3.0, ev_min_block_h=1.0)["ev"]
    assert plans[False][0] == 0.0                                  # not charging: waits for the cheaper hours
    assert plans[True][0] > 0.0                                    # charging: goes on from now
    assert len(EnergyPlanner.ev_blocks(plans[True])) == 1


def test_distributor_tops_a_charging_ev_up_to_the_optimal_current():
    dist = PowerDistributor()
    ev = {"entry_id": "ev", "device_type": DeviceType.EV_CHARGER, "phase_pair": PhasePair.L2_L3,
          "nominal_power_kw": 7.36, "min_current_a": 6, "live_power_kw": 1.4, "dist_priority": 1,
          "committed": True, "planned_kw": 1.5, "opt_min_kw": 3.68}
    al = dist.distribute([ev], 10.0, {"L1": 63.0, "L2": 63.0, "L3": 63.0}, {"L1": 5.0, "L2": 5.0, "L3": 5.0})["ev"]
    assert al.allowed_kw == pytest.approx(3.68, abs=0.01)
    tight = dist.distribute([ev], 2.0, {"L1": 63.0, "L2": 63.0, "L3": 63.0}, {"L1": 5.0, "L2": 5.0, "L3": 5.0})["ev"]
    assert tight.allowed_kw <= 2.0 + 1e-6                          # never above the hour budget


def test_resume_after_a_pause_needs_a_margin():
    dist = PowerDistributor()
    kw = dict(ev_live_power_kw=0.0, ev_phase_pair=PhasePair.L2_L3, grid_phase_currents_a={},
              phase_limits_a={"L1": 63.0, "L2": 63.0, "L3": 63.0}, min_ev_a=6, max_ev_a=16, ramp=False)
    # 7 A of room after a pause: stays paused with a 2 A margin, resumes without
    assert dist.compute_ev_feedforward_amps(0, tariff_limit_now_kw=1.61 + 1.0, house_non_ev_kw=1.0,
                                            resume_margin_a=2, **kw) == 0
    assert dist.compute_ev_feedforward_amps(0, tariff_limit_now_kw=1.61 + 1.0, house_non_ev_kw=1.0, **kw) == 7
    # running: no margin needed
    assert dist.compute_ev_feedforward_amps(10, tariff_limit_now_kw=1.61 + 1.0, house_non_ev_kw=1.0,
                                            resume_margin_a=0, **kw) == 7
    # a grant of only the minimum current still resumes (the margin is capped by the grant)
    kw["max_ev_a"] = 6
    assert dist.compute_ev_feedforward_amps(0, tariff_limit_now_kw=5.0, house_non_ev_kw=0.0,
                                            resume_margin_a=2, **kw) == 6


def test_new_settings_defaults():
    from custom_components.power_controller.actuation import ControlSettings
    c = ControlSettings()
    assert (c.ev_opt_min_a, c.ev_opt_max_a, c.ev_loss_warm_pct, c.ev_loss_cold_pct, c.comfort_tolerance_c) == \
        (16.0, 25.0, 8.0, 20.0, 0.5)


def test_small_hour_room_gives_one_even_charge_not_bursts():
    """Owner's night: about 2.3 kWh of room per hour for the EV. The LP put each hour's energy into one
    or two quarters at full power – on/off inside every hour. Now: one even current through the night."""
    prices = [1.0 - 0.2 * (4 <= q // 4 < 10) + ((q * 7) % 5) * 0.01 for q in range(288)]   # 00–06 cheaper
    plan = EnergyPlanner().optimize_72h(NOW, GridMode.HOME, prices, [-6.0] * 72, [2.5] * 72, 5.0, 63.0,
                                        [_ev(12.0)], hourly_cap_kwh_72h=[4.85] * 72,
                                        ev_pause_penalty=3.0, ev_min_block_h=1.0)["ev"]
    assert len(EnergyPlanner.ev_blocks(plan)) == 1
    on = [v for v in plan if v > 0.01]
    assert max(on) <= 2.35 + 1e-3                                  # even per hour, no full-power bursts
    for h in range(72):
        assert sum(plan[h * 4:(h + 1) * 4]) * 0.25 + 2.5 <= 4.85 + 1e-6


def test_running_charge_keeps_the_slot_that_starts_now():
    """2.24.1: about 3.6 kW of room per hour, just below 16 A. Each hourly
    plan cut its first quarter (below the optimal current) and moved it into the hour – the car
    paused at hh:59 and resumed at hh:15 every hour. A running charge keeps the slot of now."""
    prices = [0.75] * 288
    for running in (True, False):
        plan = EnergyPlanner().optimize_72h(NOW, GridMode.HOME, prices, [7.0] * 72, [1.25] * 72, 5.0, 63.0,
                                            [_ev(21.0, charging=running, opt_min_kw=3.68, opt_max_kw=5.75)],
                                            hourly_cap_kwh_72h=[4.85] * 72,
                                            ev_pause_penalty=3.0, ev_min_block_h=1.0)["ev"]
        if running:
            assert plan[0] > 0.0, plan[:8]
            assert len(EnergyPlanner.ev_blocks(plan)) == 1
        for h in range(72):
            assert sum(plan[h * 4:(h + 1) * 4]) * 0.25 + 1.25 <= 4.85 + 1e-6


def test_prefer_power_does_not_cut_now_for_a_running_charge():
    plan = [3.6] * 8
    cut = EnergyPlanner._ev_prefer_power(plan, [1.0] * 8, [3.6, 3.6], 4, 7.36, 3.68, 5.75)
    assert cut[0] == 0.0                                            # not charging: a later start is fine
    kept = EnergyPlanner._ev_prefer_power(plan, [1.0] * 8, [3.6, 3.6], 4, 7.36, 3.68, 5.75, running=True)
    assert kept[0] > 0.0
