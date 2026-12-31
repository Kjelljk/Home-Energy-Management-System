"""2.30.0: COP table of heat pumps, legionella warning, cause of the logbook line."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from custom_components.power_controller.const import DeviceType, GridMode, PhasePair
from custom_components.power_controller.heat_pump import CopCurve, heat_per_kw
from custom_components.power_controller.planner import EnergyPlanner
from custom_components.power_controller.status_text import build_status
from custom_components.power_controller.thermodynamics import ThermalZoneModel
from test_coordinator_card_contract import NOW as CNOW, _Entry, coordinator  # noqa: F401

NOW = datetime(2026, 12, 7, 0, 0, tzinfo=timezone.utc)
TABLE = {"cop_minus15": 1.8, "cop_minus7": 2.6, "cop_plus2": 3.8, "cop_plus7": 5.0, "cop_plus12": 6.0}
CURVE = CopCurve.from_config(TABLE)


def test_curve():
    assert CopCurve.from_config({"cop_plus2": None}) is None
    assert CURVE.at(-7) == 2.6 and CURVE.at(12) == 6.0 and CURVE.at(20) == 6.0
    assert CURVE.at(-2.5) == pytest.approx(3.2)
    assert CURVE.at(-20) == pytest.approx(1.3) and CURVE.at(-40) == 1.0
    one = CopCurve.from_config({"cop_plus7": 4})
    assert one.at(-20) == one.at(20) == 4
    dip = CopCurve.from_config({"cop_minus7": 3.0, "cop_plus2": 2.5})
    assert dip.at(-20) == 3.0                       # never better than the coldest point
    assert heat_per_kw(3.0, None, 0) == 3.0 and heat_per_kw(3.0, one, 0) == 4.0 and heat_per_kw(0.5, one, 0) == 2.0


def _room(**k):
    return {"entry_id": "HP", "device_type": DeviceType.CLIMATE_HEATING, "phase_pair": PhasePair.L1_L2,
            "nominal_power_kw": 4.0, "plan_priority": 1, "committed": True, "zone_id": "z", "alpha": 0.5, "beta": 0.02,
            "current_temp": 21.0, "oot_temp": 10.0, "target_temps_72h": [21.0] * 72, "eco_temp": 21.0,
            "comfort_temp": 21.0, "comfort_tolerance_c": 0.5, "room_type": "living_room", "heater_kind": "stepless", **k}


def _kwh(dev, t_out):
    p = EnergyPlanner()
    p.optimize_72h(NOW, GridMode.HOME, [1.0] * 288, [t_out] * 72, [0.3] * 72, 10.0, 63.0, [dev])
    return sum(p.last_result.plans["HP"]) / 4


@pytest.mark.parametrize("committed", [True, False])
def test_plan_divides_the_heat_by_the_cop(committed):
    for t_out in (-7.0, 7.0):
        heat, power = _kwh(_room(committed=committed), t_out), _kwh(_room(committed=committed, cop_curve=CURVE), t_out)
        assert heat > 10 and heat / power == pytest.approx(CURVE.at(t_out), rel=0.03)


def test_learned_values_are_converted_once(coordinator):  # noqa: F811
    c = coordinator
    eid = next(e for e in c.device_entries if c.device_cfg(e).get("device_type") == DeviceType.CLIMATE_HEATING)
    zid = c.device_cfg(eid)["zone_id"]
    c.outdoor_now = lambda: 2.0
    c.cop_tables = {}
    c.schedule_save = lambda: None
    zone = c.zones[zid] = ThermalZoneModel(zid, alpha=3.8, beta=0.03, seed_alpha=1.0, seed_beta=0.03, samples=300)
    others = [e for e in c.device_entries if e != eid and c.device_cfg(e).get("zone_id") == zid
              and c.device_cfg(e).get("device_type") == DeviceType.CLIMATE_HEATING]
    assert not others
    c.sync_cop_tables()
    assert zone.alpha == 3.8                         # first look: only noted
    real = c.device_cfg
    c.device_cfg = lambda e: {**real(e), **(TABLE if e == eid else {})}
    c.sync_cop_tables()
    c.sync_cop_tables()
    assert zone.alpha == pytest.approx(1.0) and c.cop_now(eid) == 3.8
    assert zone.alpha * c.heat_per_kw_now(eid) == pytest.approx(3.8)     # same warming per kWh as before
    c.device_cfg = real
    c.sync_cop_tables()
    assert zone.alpha == pytest.approx(3.8)


def test_start_and_manual_values_are_not_converted():
    z = ThermalZoneModel("z", alpha=0.7)
    z.rescale_heat(3)
    assert z.alpha == 0.7
    z.set_manual(0.9, 0.03)
    z.samples = 50
    z.rescale_heat(3)
    assert z.alpha == 0.9


def test_legionella_warning(coordinator):  # noqa: F811
    c = coordinator
    eid = "T"
    c.register_subentry(_Entry("T", "Varmtvann", {"entry_type": "device", "device_type": DeviceType.CLIMATE_HOTWATER,
                                                  "phase_pair": PhasePair.L1_L2, "nominal_power_kw": 2.0,
                                                  "target_entity": "switch.t"}))
    last = c.store.data.setdefault("legionella_last_ok", {})
    c.committed[eid] = True

    def says():
        return any("legionella" in x["text"] for x in c.status_lines(CNOW))
    last[eid] = (CNOW - timedelta(days=7, hours=23)).isoformat()        # day 7: time to run the cycle
    st = c.legionella_status(eid, CNOW)
    assert not st["legionella_ok"] and not st["legionella_overdue"] and not says()
    last[eid] = (CNOW - timedelta(days=8)).isoformat()
    for mode, text in ((GridMode.HOME, True), (GridMode.ARRIVING, True), (GridMode.AWAY, False)):
        c.mode = mode
        assert c.legionella_status(eid, CNOW)["legionella_overdue"] and says() is text
    c.mode, c.committed[eid] = GridMode.HOME, False         # nothing that could tell: no warning
    st = c.legionella_status(eid, CNOW)
    assert st["legionella_overdue"] and not st["legionella_warn"] and not says()        # red on the card only
    c.committed[eid] = True
    del last[eid]                                           # a new tank: due at once, a day before the warning
    assert not says()
    for h, late in ((0, False), (23, False), (24, True)):
        c.store.data["legionella_first_seen"] = {eid: (CNOW - timedelta(hours=h)).isoformat()}
        assert c.legionella_status(eid, CNOW)["legionella_overdue"] is late and says() is late
    line = build_status({"hotwater": [{"name": "Varmtvatn", "legionella_due": True}]}, CNOW)[0]
    assert line["level"] == "alarm" and "vent med å bruke varmtvatn" in line["text"]


def test_normal_operation_resets_the_count(coordinator):  # noqa: F811
    c = coordinator
    c.schedule_save = lambda: None

    async def nothing():
        return None
    c.async_run_planner = nothing
    c.hass.async_create_task = lambda coro: coro.close()
    water = [71.0]
    c.water_temp_c = lambda d, age=0: water[0]
    c.register_subentry(_Entry("T", "Varmtvann", {
        "entry_type": "device", "device_type": DeviceType.CLIMATE_HOTWATER, "phase_pair": PhasePair.L1_L2,
        "nominal_power_kw": 2.0, "target_entity": "switch.t", "water_temp_sensor": "sensor.w",
        "legionella_temp_c": 70, "legionella_hold_min": 5}))
    old = (CNOW - timedelta(days=9)).isoformat()
    last = c.store.data["legionella_last_ok"] = {"T": old}

    def minutes(a, b):
        for i in range(a, b):
            asyncio.run(c._async_run_slow_loop(CNOW + timedelta(minutes=i)))
    minutes(0, 4)
    assert last["T"] == old and c.legionella_status("T", CNOW)["legionella_warn"]
    minutes(4, 8)
    assert last["T"] == (CNOW + timedelta(minutes=7)).isoformat()                # met for as long as it stays hot
    assert not c.legionella_status("T", CNOW)["legionella_overdue"]
    water[0] = 60.0
    minutes(8, 20)
    assert last["T"] == (CNOW + timedelta(minutes=7)).isoformat()                # counts from when it cooled


def test_due_cycle_is_not_put_off():
    prices = [2.0 - i / 200 for i in range(288)]                # always cheaper later
    tank = {"entry_id": "T", "device_type": DeviceType.CLIMATE_HOTWATER, "phase_pair": PhasePair.L2_L3, "committed": True,
            "nominal_power_kw": 2.0, "plan_priority": 1, "current_temp": 60.0, "nominal_temp": 65.0, "min_temp": 50.0,
            "tank_volume_l": 200.0, "daily_quota_hours": 3.0}

    def start(days):
        p = EnergyPlanner()
        p.optimize_72h(NOW, GridMode.HOME, prices, [0.0] * 72, [0.3] * 72, 10.0, 63.0,
                       [{**tank, "last_legionella_ts": NOW - timedelta(days=days)}])
        slots = p.last_result.legionella_slots["T"]
        return slots[0] if slots else None
    p = EnergyPlanner()                                     # done well before the warning on day 8
    p.optimize_72h(NOW, GridMode.HOME, prices, [0.0] * 72, [0.3] * 72, 10.0, 63.0,
                   [{**tank, "last_legionella_ts": NOW - timedelta(days=7)}])
    assert p.last_result.legionella_slots["T"][-1] < 22 * 4
    assert start(6.9) is None and start(7) > start(7.5) > 0 and start(8) == start(30) == 0


def test_logbook_line_has_the_context(coordinator):  # noqa: F811
    c = coordinator
    fired = []
    c.hass.bus = SimpleNamespace(async_fire=lambda t, d, context=None: fired.append((t, context)))

    async def call(*a, **k):
        fired.append(("call", k["context"]))
    c.hass.services = SimpleNamespace(has_service=lambda *a: True, async_call=call)
    asyncio.run(c._safe_call("switch", "turn_off", {"entity_id": "switch.x"}))
    assert [t for t, _ in fired] == ["power_controller_command", "logbook_entry", "call"]
    assert fired[0][1] is fired[1][1] is fired[2][1] is not None
