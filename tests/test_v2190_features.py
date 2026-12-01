"""2.19.0: better spot forecast (#22) and step advice (#21)."""
from datetime import date, datetime, timedelta, timezone

import pytest

from custom_components.power_controller import spot_forecast as sf
from custom_components.power_controller.const import DeviceType, GridMode, PhasePair, PriceModel
from custom_components.power_controller.planner import EnergyPlanner
from custom_components.power_controller.price_engine import EnergyPriceEngine
from custom_components.power_controller.step_advice import evaluate, plan_cost, split_unmet

WED = datetime(2026, 12, 2, 0, tzinfo=timezone.utc)
off = lambda d: d.weekday() >= 5  # noqa: E731


def _history(days=28, work=1.0, weekend=0.7, temp=None):
    hist, outdoor = {}, {}
    for back in range(1, days + 1):
        d = (WED - timedelta(days=back)).date()
        lvl = weekend if off(d) else work
        if temp:
            t = temp(back)
            outdoor[d.isoformat()] = t
            lvl += -0.05 * t                 # colder -> dearer
        hist[d.isoformat()] = [lvl * (0.8 + 0.4 * (8 <= h <= 20)) for h in range(24)]
    return hist, outdoor


def test_forecast_uses_the_weekend_shape_and_level():
    hist, _ = _history()
    known = hist[(WED - timedelta(days=1)).date().isoformat()] * 2       # Wed + Thu known at workday level
    prices, flags = sf.forecast(WED, known, 120, hist, off)
    sat = prices[72:96]                                                   # Saturday is forecast
    assert all(flags[72:96]) and sum(sat) / 24 < 0.9 * (sum(known[:24]) / 24)   # days off are cheaper
    assert sat[12] > sat[3]                                               # daytime dearer than night


def test_forecast_temperature_effect_and_external_values():
    hist, outdoor = _history(temp=lambda b: -10 + (b % 10))               # varied cold days
    assert sf.temperature_slope(hist, outdoor) < 0
    known = [1.0] * 48
    warm = sf.forecast(WED, known, 72, hist, off, outdoor, [0.0] * 48 + [10.0] * 24)[0]
    cold = sf.forecast(WED, known, 72, hist, off, outdoor, [0.0] * 48 + [-10.0] * 24)[0]
    assert sum(cold[48:]) > sum(warm[48:])                                # a colder day ahead -> dearer
    ext = sf.external_prices({"forecast": [{"start": (WED + timedelta(hours=50)).isoformat(), "value": 1234.0}]})
    assert list(ext.values()) == [pytest.approx(1.234)]                   # NOK/MWh converted
    with_ext = sf.forecast(WED, known, 72, hist, off, external=ext)[0]
    assert with_ext[50] == pytest.approx(1.234)


def test_forecast_error_is_recorded_when_prices_arrive():
    e = EnergyPriceEngine(price_model=PriceModel.SPOT)
    hist, _ = _history()
    e.spot_history = dict(hist)
    e.forecast_missing_spot_prices(WED, [1.0] * 24, 72)
    tomorrow = (WED + timedelta(days=1)).date()
    assert tomorrow.isoformat() in e.spot_forecasts
    e.update_spot_history(tomorrow, [1.1] * 24)
    assert e.forecast_accuracy()["days"] == 1 and tomorrow.isoformat() not in e.spot_forecasts


def test_step_helpers_on_the_price_engine():
    e = EnergyPriceEngine()
    e.set_selected_tariff_kw(5.0)
    nxt = e.next_step_kw()
    assert nxt and nxt > 5.0
    assert e.step_fee_nok(nxt) > e.step_fee_nok(5.0) > 0
    caps = e.hourly_cap_series_72h(datetime(2026, 12, 10, 12, tzinfo=timezone.utc), step_kw=nxt)
    assert max(caps) == pytest.approx(nxt - 0.15)
    assert e.accept_step(nxt) and e.active_tariff_kw == nxt and not e.accept_step(5.0)


def test_step_advice_verdicts():
    hist = []
    base = dict(current_kw=5, next_kw=10, current_fee=300, next_fee=500, avg_price=1.0, horizon_h=72)
    assert evaluate(**{**base, "next_kw": None}, cost_now=0, cost_next=0, unmet_now={}, unmet_next={},
                    days_left=20, history=[])["verdict"] == "no_next_step"
    same = evaluate(**base, cost_now=100, cost_next=100, unmet_now={}, unmet_next={}, days_left=20, history=hist)
    assert same["verdict"] == "not_limiting"
    hist = []
    worth = evaluate(**base, cost_now=130, cost_next=100, unmet_now={}, unmet_next={}, days_left=25, history=hist)
    assert worth["verdict"] == "worth_it" and worth["saving_per_day_nok"] == pytest.approx(10.0)   # 250 > 200
    hist = []
    late = evaluate(**base, cost_now=130, cost_next=100, unmet_now={}, unmet_next={}, days_left=5, history=hist)
    assert late["verdict"] == "not_worth"                                 # only 50 NOK left to save
    hist = []
    ev = evaluate(**base, cost_now=100, cost_next=115, unmet_now={"ev": 12.0}, unmet_next={"ev": 0.0},
                  days_left=5, history=hist)
    assert ev["verdict"] == "comfort" and ev["ev_missing_kwh"] == [12.0, 0.0]
    assert split_unmet({"ev": 2.0, "zone:z": 3.0}) == (2.0, 3.0)


def test_planner_with_the_next_step_delivers_more_and_costs_are_comparable():
    now = datetime(2026, 12, 2, 18, tzinfo=timezone.utc)
    ev = {"entry_id": "ev", "device_type": DeviceType.EV_CHARGER, "phase_pair": PhasePair.L2_L3,
          "nominal_power_kw": 7.36, "min_power_kw": 1.38, "plan_priority": 1, "committed": True,
          "connected": True, "energy_needed_kwh": 40.0, "finish_by": now + timedelta(hours=8)}
    prices = [1.0] * 72
    lo, hi = EnergyPlanner(), EnergyPlanner()
    p_lo = lo.optimize_72h(now, GridMode.HOME, prices, [0.0] * 72, [1.0] * 72, 5.0, 63.0, [ev],
                           hourly_cap_kwh_72h=[4.85] * 72)
    p_hi = hi.optimize_72h(now, GridMode.HOME, prices, [0.0] * 72, [1.0] * 72, 10.0, 63.0, [ev],
                           hourly_cap_kwh_72h=[9.85] * 72)
    assert lo.last_result.unmet["ev"] > 5 and hi.last_result.unmet["ev"] < 0.5
    a = evaluate(5, 10, 300, 500, plan_cost(p_lo, prices, 1.0), plan_cost(p_hi, prices, 1.0),
                 lo.last_result.unmet, hi.last_result.unmet, 1.0, 72, 3, [])
    assert a["verdict"] == "comfort" and a["ev_missing_kwh"][0] > 5
