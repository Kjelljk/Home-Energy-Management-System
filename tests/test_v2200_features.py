"""2.20.0: consumption report (#19) and benchmark (#20)."""
from datetime import date, datetime, timedelta, timezone

import pytest

from custom_components.power_controller.const import DeviceType, PriceModel
from custom_components.power_controller.price_engine import EnergyPriceEngine
from custom_components.power_controller.report import OTHER, ConsumptionLedger
from custom_components.power_controller.shadow import ShadowEvaluator

DEVS = {"hp": {"name": "Heat pump", "type": "climate_heating"}, "ev": {"name": "Elbil", "type": "ev_charger"}}


def test_ledger_days_weeks_months_and_other():
    led = ConsumptionLedger()
    t0 = datetime(2026, 12, 1, 0, tzinfo=timezone.utc)                 # Tuesday
    for h in range(48):
        led.add_hour(t0 + timedelta(hours=h), 3.0, 1.5, {"hp": 1.0, "ev": 0.5 if h < 10 else 0.0})
    rep = led.report("day", date(2026, 12, 2), DEVS)
    today, yday = rep["buckets"][-1], rep["buckets"][-2]
    assert today["kwh"] == pytest.approx(72.0) and today["nok"] == pytest.approx(108.0) and today["peak"] == 3.0
    assert yday["categories"]["EV charging"] == pytest.approx(5.0)
    assert yday["categories"][OTHER] == pytest.approx(72.0 - 24.0 - 5.0)
    assert yday["devices"]["hp"] == [24.0, 36.0]
    wk = led.report("week", date(2026, 12, 2), DEVS)["buckets"][-1]
    assert wk["kwh"] == pytest.approx(144.0) and wk["days"] == 2 and wk["label"].startswith("Week 49")
    mo = led.report("month", date(2026, 12, 2), DEVS)
    assert len(mo["buckets"]) == 13 and mo["buckets"][-1]["label"] == "Dec 2026"


def test_backfilled_days_carry_the_total_only_and_are_replaced_by_real_hours():
    led = ConsumptionLedger()
    assert led.backfill_day(date(2026, 11, 30), 55.0)
    assert not led.backfill_day(date(2026, 11, 30), 99.0)               # never overwrites
    b = led.report("day", date(2026, 11, 30), DEVS)["buckets"][-1]
    assert b["kwh"] == 55.0 and b["backfilled_days"] == 1 and b["nok_complete"] is False and b["categories"] == {}
    led.add_hour(datetime(2026, 11, 30, 23, tzinfo=timezone.utc), 2.0, 1.0, {})
    b = led.report("day", date(2026, 11, 30), DEVS)["buckets"][-1]
    assert b["kwh"] == 2.0 and b["backfilled_days"] == 0                # real recording wins
    again = ConsumptionLedger.from_dict(led.to_dict())
    assert again.days == led.days


def test_reference_keeps_its_own_capacity_and_counts_shifted_kwh():
    real = EnergyPriceEngine(price_model=PriceModel.NORGESPRIS)
    ref = ShadowEvaluator(PriceModel.NORGESPRIS)
    ref.same_capacity = False
    specs = [{"entry_id": "ev", "device_type": DeviceType.EV_CHARGER, "committed": True, "connected": True}]
    t0 = datetime(2026, 12, 1, 0, tzinfo=timezone.utc)
    for h in range(8):
        # reality: 2 kWh/h spread over 8 h; the reference charges 8 kWh in each of the first 2 hours
        ref.close_hour(t0 + timedelta(hours=h), real, 1.0, False, True, 3.0, {"ev": 2.0},
                       {"ev": 8.0 if h < 2 else 0.0}, specs)
    m = ref.month_summary(real, t0.date(), same_capacity=False)
    assert m["optimised_spot"]["top3_mean_kw"] > m["actual"]["top3_mean_kw"]   # dumb charging peaks higher
    assert m["optimised_spot"]["capacity_nok"] >= m["actual"]["capacity_nok"]
    assert ref.shifted_kwh == pytest.approx(12.0)                     # |6|+|6| + 6×|−2| = 24 → /2
