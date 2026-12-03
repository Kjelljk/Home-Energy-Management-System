"""2.22.0: floor heating with the thermostat's floor sensor as the zone temperature."""
from datetime import datetime, timezone

from custom_components.power_controller.const import DeviceType, GridMode, PhasePair
from custom_components.power_controller.planner import EnergyPlanner
from custom_components.power_controller.thermodynamics import (
    ThermalZoneModel, derived_parameters, seed_floor_parameters)

T0 = datetime(2026, 12, 7, 0, 0, tzinfo=timezone.utc)


def test_floor_seed_values():
    a, b = seed_floor_parameters(10.0)
    p = derived_parameters(a, b)
    assert p["heat_capacity_kwh_per_c"] == 0.25 and p["heat_loss_w_per_c"] == 100.0
    assert 2.0 <= p["time_constant_h"] <= 3.0


def _floor(**kw):
    a, b = seed_floor_parameters(10.0)
    dev = {"entry_id": "bad", "device_type": DeviceType.CLIMATE_HEATING, "phase_pair": PhasePair.L1_L2,
           "nominal_power_kw": 0.95, "plan_priority": 1, "committed": True, "zone_id": "zb",
           "alpha": a, "beta": b, "current_temp": 28.0, "target_temps_72h": [28.0] * 72,
           "oot_temp": 20.0, "heater_kind": "on_off", "floor": True, "ref_temp_c": 21.0}
    dev.update(kw)
    return dev


def test_floor_plan_holds_with_part_of_each_hour_not_full_power():
    p = EnergyPlanner()
    p.optimize_72h(T0, GridMode.HOME, [1.0] * 72, [-5.0] * 72, [0.3] * 72, 10.0, 63.0, [_floor()])
    r = p.last_result
    spp = len(r.plans["bad"]) // 72
    hourly = [sum(r.plans["bad"][h * spp:(h + 1) * spp]) / spp for h in range(72)]
    # 100 W/°C × (28 − 21 °C) = 0.7 kWh per hour – from the room air, not from −5 °C outside
    assert 0.6 < sum(hourly[1:]) / 71 < 0.8
    assert min(r.predicted_temps["bad"]) > 27.5


def test_floor_preheat_is_limited():
    prices = [0.2 if h % 24 < 6 else 3.0 for h in range(72)]
    p = EnergyPlanner()
    p.optimize_72h(T0, GridMode.HOME, prices, [-5.0] * 72, [0.3] * 72, 10.0, 63.0, [_floor()])
    assert max(p.last_result.predicted_temps["bad"]) <= 28.0 + 1.5 + 0.05


def test_floor_without_floor_flag_would_use_outdoor():
    p = EnergyPlanner()
    p.optimize_72h(T0, GridMode.HOME, [1.0] * 72, [-5.0] * 72, [0.3] * 72, 10.0, 63.0,
                   [_floor(floor=False, ref_temp_c=None)])
    r = p.last_result
    spp = len(r.plans["bad"]) // 72
    # 100 W/°C × 33 °C = 3.3 kW > 0.95 kW: full power in every hour – the old behaviour
    assert sum(r.plans["bad"]) / spp / 72 > 0.9


def test_v2222_energy_price_for_each_model():
    from custom_components.power_controller.const import PriceModel
    from custom_components.power_controller.price_engine import EnergyPriceEngine as PriceEngine
    pe = PriceEngine()
    pe.price_model = PriceModel.NORGESPRIS
    pl = pe.price_list()
    raw = pl.support_threshold_nok + 1.0
    assert pe.energy_price_after_support(raw, 0.0) == pl.norgespris_nok
    # the other models are priced whatever model is chosen
    assert abs(pe.energy_price_for_model(PriceModel.SPOT_SUPPORT, raw, 0.0) - (raw - pl.support_rate * 1.0)) < 1e-9
    assert pe.energy_price_for_model(PriceModel.SPOT, raw, 0.0) == raw
    assert pe.energy_price_for_model(PriceModel.SPOT_SUPPORT, raw, pl.support_volume_kwh + 1) == raw   # volume used up
    assert pe.energy_price_for_model(PriceModel.NORGESPRIS, raw, pl.norgespris_volume_kwh + 1) == raw
    assert pe.energy_price_for_model(PriceModel.SPOT_SUPPORT, 0.5, 0.0) == 0.5                         # below the threshold
