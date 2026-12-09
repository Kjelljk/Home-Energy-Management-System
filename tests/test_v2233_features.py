"""2.23.3: EV charging blocks – a pause penalty (NOK) and a minimum block length."""
from datetime import datetime, timezone

import pytest

from custom_components.power_controller.const import DeviceType, GridMode, PhasePair
from custom_components.power_controller.planner import EnergyPlanner

NOW = datetime(2026, 12, 9, 20, tzinfo=timezone.utc)     # plan from 20:00, 15-min slots


def _plan(prices, need, penalty, min_block, caps=None, p_nom=2.4):
    ev = {"entry_id": "ev", "device_type": DeviceType.EV_CHARGER, "phase_pair": PhasePair.L2_L3,
          "nominal_power_kw": p_nom, "min_power_kw": 1.38, "plan_priority": 2, "committed": True,
          "connected": True, "energy_needed_kwh": need, "finish_by": None}
    p = EnergyPlanner()
    plan = p.optimize_72h(NOW, GridMode.HOME, prices, [0.0] * 72, [0.5] * 72, 5.0, 63.0, [ev],
                          hourly_cap_kwh_72h=caps or [4.85] * 72,
                          ev_pause_penalty=penalty, ev_min_block_h=min_block)["ev"]
    return plan


def _prices(cheap: dict[int, float], base=1.0):
    """15-min prices from 20:00; ``cheap`` maps hours after 20:00 to their price."""
    return [cheap.get(q // 4, base) for q in range(288)]


def test_two_cheap_periods_are_one_block_when_the_split_saves_too_little():
    prices = _prices({2: 0.70, 3: 0.70, 7: 0.66, 8: 0.66})          # 22–24 and 03–05
    split = _plan(prices, 9.0, 0.0, 0.0)
    assert len(EnergyPlanner.ev_blocks(split)) == 2
    one = _plan(prices, 9.0, 3.0, 0.0)                               # the split saves ~0.2 NOK
    assert len(EnergyPlanner.ev_blocks(one)) == 1
    assert sum(one) * 0.25 == pytest.approx(9.0, abs=0.4)
    for h in range(72):                                              # hour room kept
        assert sum(one[h * 4:(h + 1) * 4]) * 0.25 + 0.5 <= 4.85 + 1e-6


def test_a_split_that_saves_more_than_the_penalty_stays():
    prices = _prices({2: 0.30, 3: 0.30, 7: 0.30, 8: 0.30}, base=3.0)
    plan = _plan(prices, 9.0, 3.0, 0.0)                              # merging costs ~6 NOK
    assert len(EnergyPlanner.ev_blocks(plan)) == 2


def test_a_short_block_is_merged_whatever_it_costs():
    prices = _prices({2: 0.70, 3: 0.70, 4: 0.70})
    prices[8 * 4] = 0.05                                             # one very cheap quarter at 04:00
    short = _plan(prices, 7.0, 0.0, 0.0)
    assert any(b - a == 1 for a, b in EnergyPlanner.ev_blocks(short))
    merged = _plan(prices, 7.0, 0.0, 1.0)
    assert len(EnergyPlanner.ev_blocks(merged)) == 1


def test_a_small_need_stays_one_short_block():
    plan = _plan(_prices({2: 0.7}), 0.75, 3.0, 1.0)
    assert len(EnergyPlanner.ev_blocks(plan)) == 1


def test_settings_default():
    from custom_components.power_controller.actuation import ControlSettings
    c = ControlSettings()
    assert c.ev_pause_penalty_nok == 3.0 and c.ev_min_block_h == 1.0
