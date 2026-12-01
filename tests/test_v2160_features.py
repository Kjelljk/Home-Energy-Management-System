"""2.16.0: energy price lists with a valid-from date, target temperature in the plan."""
from datetime import date, datetime, timedelta, timezone

import pytest

from custom_components.power_controller.const import DeviceType, GridMode, PhasePair, PriceModel
from custom_components.power_controller.planner import EnergyPlanner
from custom_components.power_controller.price_engine import EnergyPriceEngine, build_workday_mask
from custom_components.power_controller.price_lists import PriceListSchedule


def test_price_lists_pick_the_list_valid_on_the_day():
    pls = PriceListSchedule()
    new = pls.add("2027-01-01", "Prices 2027")
    assert pls.update(new.id, {"norgespris_nok": 0.45, "norgespris_volume_kwh": 4000, "support_rate": 0.8}) == []
    assert pls.version_for(date(2026, 12, 31)).norgespris_nok == pytest.approx(0.40)
    assert pls.version_for(date(2027, 1, 1)).norgespris_nok == pytest.approx(0.45)
    assert pls.update(new.id, {"support_rate": 1.5}) and pls.get(new.id).support_rate == pytest.approx(0.8)
    with pytest.raises(ValueError):
        pls.add("2027-01-01")
    again = PriceListSchedule.from_list(pls.to_list())
    assert again.to_list() == pls.to_list()
    pls.remove(new.id)
    with pytest.raises(ValueError):
        pls.remove(pls.lists[0].id)


def test_price_series_uses_next_years_norgespris_after_new_year():
    e = EnergyPriceEngine(price_model=PriceModel.NORGESPRIS)
    e.grid_tariff.versions[0].periods = []
    new = e.price_lists.add("2027-01-01")
    e.price_lists.update(new.id, {"norgespris_nok": 0.60})
    start = datetime(2026, 12, 31, 12, tzinfo=timezone.utc)
    ps = e.build_72h_price_series(start, [1.0] * 72, build_workday_mask(start, 72), 100.0)
    assert ps.spot_after_support_72h[0] == pytest.approx(0.40)        # 31 Dec
    assert ps.spot_after_support_72h[20] == pytest.approx(0.60)       # 1 Jan 08:00
    # the number entities edit the list in effect today
    e.norgespris_nok = 0.41
    assert e.price_list().norgespris_nok == pytest.approx(0.41)


def test_planner_returns_the_target_temperature_per_device():
    now = datetime(2026, 12, 1, 6, tzinfo=timezone.utc)
    tg = ([21.0] * 8 + [18.0] * 16) * 3
    dev = {"entry_id": "h", "device_type": DeviceType.CLIMATE_HEATING, "zone_id": "z", "phase_pair": PhasePair.L1_L2,
           "nominal_power_kw": 2.0, "plan_priority": 1, "committed": True, "alpha": 1.4, "beta": 0.08,
           "current_temp": 20.0, "target_temps_72h": tg, "oot_temp": 12.0}
    p = EnergyPlanner()
    p.optimize_72h(now, GridMode.HOME, [1.0] * 72, [0.0] * 72, [0.3] * 72, 10.0, 63.0, [dev])
    assert p.last_result.targets["h"][:9] == [21.0] * 8 + [18.0]
    p.optimize_72h(now, GridMode.AWAY, [1.0] * 72, [0.0] * 72, [0.3] * 72, 10.0, 63.0, [dev],
                   arrival_time=now + timedelta(hours=30))
    assert p.last_result.targets["h"][0] == 12.0


def test_status_text_uses_nynorsk_device_and_program_names():
    from custom_components.power_controller.status_text import build_status, nn_name, nn_program
    assert nn_name("Dishwasher") == "Oppvaskmaskin" and nn_name(" washing machine ") == "Vaskemaskin"
    assert nn_name("Tesla") == "Tesla"                                  # unknown names are kept
    assert nn_program("Cotton 40 °C") == "Bomull 40 °C" and nn_program("Pre-rinse") == "Forskylling"
    assert nn_program("Eco 50") == "Eco 50" and nn_program(None) is None
    now = datetime(2026, 12, 1, 10, tzinfo=timezone.utc)
    lines = build_status({"appliances": [{"name": "Oppvaskmaskin", "state_class": "running", "program": "Intensive 70",
                                          "finish_at": now + timedelta(minutes=30)}]}, now)
    assert lines[0]["text"] == "Oppvaskmaskin går (Intensiv 70) – ferdig om 30 min (kl. 10:30)."


@pytest.mark.parametrize("model", [PriceModel.NORGESPRIS, PriceModel.SPOT_SUPPORT, PriceModel.SPOT])
def test_supplier_markup_on_top_of_every_price_model_and_monthly_fee(model):
    e = EnergyPriceEngine(price_model=model)
    e.grid_tariff.versions[0].periods = []
    start = datetime(2026, 12, 31, 12, tzinfo=timezone.utc)
    base = e.build_72h_price_series(start, [1.0] * 72, build_workday_mask(start, 72), 100.0)
    new = e.supplier_lists.add("2027-01-01")        # a new supplier agreement from New Year
    e.supplier_lists.update(new.id, {"supplier_markup_nok": 0.05, "supplier_monthly_fee_nok": 39.2})
    ps = e.build_72h_price_series(start, [1.0] * 72, build_workday_mask(start, 72), 100.0)
    vat = 1 + e.vat_percent / 100
    assert ps.total_price_72h[0] == pytest.approx(base.total_price_72h[0], abs=2e-5)                 # 31 Dec: old list
    assert ps.total_price_72h[20] == pytest.approx(base.total_price_72h[20] + 0.05 * vat, abs=2e-5)  # 1 Jan: + mark-up
    assert e.supplier_fee_month_nok(date(2026, 12, 15)) == 0.0
    assert e.supplier_fee_month_nok(date(2027, 1, 15)) == pytest.approx(39.2 * vat)


def test_shadow_counts_the_supplier_fee_on_both_sides():
    from custom_components.power_controller.shadow import Ledger
    e = EnergyPriceEngine()
    e.supplier_monthly_fee_nok = 40.0
    s = Ledger().summary(e, date.today(), extra_fee_nok=10.0)
    assert s["supplier_fee_nok"] == pytest.approx(50.0) and s["total_nok"] == pytest.approx(60.0)
