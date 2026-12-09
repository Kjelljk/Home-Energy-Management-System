"""2.23.2: the month's later days are capped so the top-3 average stays inside the step."""
from datetime import date, datetime, timezone

import pytest

from custom_components.power_controller.price_engine import EnergyPriceEngine


def _engine(peaks):
    e = EnergyPriceEngine()
    e.set_selected_tariff_kw(5.0)
    for d, k in peaks:
        e.record_hourly_consumption(datetime(2026, 12, d, 18, tzinfo=timezone.utc), k)
    return e


def test_high_earlier_day_lowers_the_cap_of_the_rest_of_the_month():
    # owner's December: Sunday 5.42 kWh after a pause the charger ignored in safe mode
    e = _engine([(1, 3.15), (2, 3.69), (3, 3.57), (4, 4.45), (5, 3.36), (6, 5.42), (7, 4.04)])
    cap = e.hourly_energy_allowance_kwh(date(2026, 12, 7))
    assert cap == pytest.approx((3 * 4.85 - 5.42) / 2, abs=1e-3)       # 4.565, was 5.42
    caps = e.hourly_cap_series_72h(datetime(2026, 12, 7, 16, tzinfo=timezone.utc))
    assert max(caps) == pytest.approx(cap, abs=1e-3)
    # two more days at that cap keep the top-3 average at the step minus buffer
    assert (5.42 + 2 * cap) / 3 <= 4.85 + 1e-3


def test_low_month_keeps_the_step_minus_buffer_and_today_peak_is_paid():
    e = _engine([(1, 3.0), (2, 3.2), (3, 3.1)])
    assert e.hourly_energy_allowance_kwh(date(2026, 12, 4)) == pytest.approx(4.85)
    e.record_hourly_consumption(datetime(2026, 12, 4, 7, tzinfo=timezone.utc), 4.95)
    assert e.hourly_energy_allowance_kwh(date(2026, 12, 4)) == pytest.approx(4.95)
    caps = e.hourly_cap_series_72h(datetime(2026, 12, 4, 12, tzinfo=timezone.utc))
    assert caps[0] == pytest.approx(4.95) and caps[30] == pytest.approx(4.8, abs=1e-3)   # 4.95 + 2c <= 14.55


def test_last_day_of_month_does_not_spend_unused_headroom():
    e = _engine([(d, 3.0) for d in range(1, 31)])
    assert e.hourly_energy_allowance_kwh(date(2026, 12, 31)) == pytest.approx(4.85)   # never above the step − buffer


def test_capacity_buffer_is_a_setting():
    from custom_components.power_controller.actuation import ControlSettings
    assert ControlSettings.from_dict({"tariff_buffer_kwh": 0.3}).tariff_buffer_kwh == 0.3
    assert ControlSettings.from_dict(None).tariff_buffer_kwh == 0.15
    e = _engine([(1, 3.0), (2, 3.2), (3, 3.1)])
    e.buffer_kwh = 0.3
    assert e.hourly_energy_allowance_kwh(date(2026, 12, 4)) == pytest.approx(4.7)
    caps = e.hourly_cap_series_72h(datetime(2026, 12, 30, 12, tzinfo=timezone.utc))
    assert caps[0] == pytest.approx(4.7) and caps[-1] == pytest.approx(4.7)     # next month too
    e2 = _engine([(6, 5.42)])
    e2.buffer_kwh = 0.0
    assert e2.hourly_energy_allowance_kwh(date(2026, 12, 7)) == pytest.approx((15 - 5.42) / 2, abs=1e-3)


def test_small_ev_need_is_not_planned_into_a_past_quarter():
    """Owner's night: 0.75 kWh left at 00:30. The plan starts at 00:00, and the need went into the
    first quarter (sooner is better) – already over, so nothing was charged and the session ended."""
    from custom_components.power_controller.const import DeviceType, GridMode, PhasePair
    from custom_components.power_controller.planner import EnergyPlanner
    now = datetime(2026, 12, 7, 0, tzinfo=timezone.utc)
    ev = {"entry_id": "ev", "device_type": DeviceType.EV_CHARGER, "phase_pair": PhasePair.L2_L3,
          "nominal_power_kw": 7.36, "min_power_kw": 1.38, "plan_priority": 2, "committed": True,
          "connected": True, "energy_needed_kwh": 0.75, "finish_by": None}
    prices = [0.75] * 24 + [0.95] * 64 + [0.75] * 32 + [0.95] * 64 + [0.75] * 32 + [0.95] * 72
    run = lambda m: [i for i, v in enumerate(EnergyPlanner().optimize_72h(      # noqa: E731
        now, GridMode.HOME, prices, [0.0] * 72, [1.5] * 72, 5.0, 63.0, [ev],
        hourly_cap_kwh_72h=[4.85] * 72, elapsed_min=m)["ev"]) if v > 0.01]
    assert run(0) == [0]
    assert run(31) == [2]                       # 00:30–00:45, the quarter that is running
    assert run(59) == [4]                       # 1 min left of the hour: next hour, not a 1-min start
    assert run(12) == [1]                       # 3 min left of the quarter: the next quarter
    assert EnergyPlanner.past_slots(31, 4) == 2 and EnergyPlanner.past_slots(31, 1) == 0
