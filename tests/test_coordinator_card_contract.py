"""Smoke test of the HA-side card contract (device_attributes) and the panel feed
(overview_payload) with minimal Home Assistant stubs and a simulated house.

Skipped when real Home Assistant is installed (use pytest-homeassistant-custom-component there).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import importlib
import json
import sys
import types

import pytest

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("homeassistant") is not None, reason="real Home Assistant installed"
)

NOW = datetime(2026, 11, 26, 11, 20, tzinfo=timezone.utc)   # Thursday


def _stub_ha() -> None:
    def mod(name, **attrs):
        m = types.ModuleType(name)
        m.__dict__.update(attrs)
        sys.modules[name] = m
        return m

    class DataUpdateCoordinator:
        def __class_getitem__(cls, _):
            return cls

        def __init__(self, hass, logger, name=None, update_interval=None):
            self.hass = hass
            self.data = None

        def async_set_updated_data(self, data):
            self.data = data

    class Store:
        def __init__(self, *a, **k):
            pass

    class Registry:
        def async_get_entity_id(self, domain, platform, unique_id):
            return f"{domain}.uid_{unique_id}"

    mod("homeassistant")
    mod("homeassistant.config_entries", ConfigEntry=object)
    mod("homeassistant.core", Context=type("Context", (), {}), Event=object, HomeAssistant=object, callback=lambda f: f)
    mod("homeassistant.helpers")
    mod("homeassistant.helpers.event", async_track_state_change_event=None, async_track_time_change=None,
        async_track_time_interval=None)
    mod("homeassistant.helpers.entity_registry", async_get=lambda hass: Registry())
    sys.modules["homeassistant.helpers"].entity_registry = sys.modules["homeassistant.helpers.entity_registry"]
    mod("homeassistant.helpers.update_coordinator", DataUpdateCoordinator=DataUpdateCoordinator)
    mod("homeassistant.helpers.storage", Store=Store)
    dt = mod("homeassistant.util.dt", now=lambda: NOW, utcnow=lambda: NOW,
             parse_datetime=lambda s: datetime.fromisoformat(s) if s else None, as_local=lambda d: d)
    mod("homeassistant.util", dt=dt)


class _State:
    def __init__(self, state, attrs=None):
        self.state = str(state)
        self.attributes = attrs or {}
        self.last_updated = NOW


class _Entry:
    def __init__(self, entry_id, title, data):
        self.entry_id, self.title, self.data, self.options, self.version = entry_id, title, data, {}, 1


@pytest.fixture
def coordinator():
    saved = dict(sys.modules)
    _stub_ha()
    for name in [m for m in sys.modules if m.startswith("custom_components.power_controller.")]:
        if name.split(".")[-1] in ("coordinator", "storage"):
            sys.modules.pop(name)
    cmod = importlib.import_module("custom_components.power_controller.coordinator")
    from custom_components.power_controller.const import DeviceType, PhasePair
    from custom_components.power_controller.planner import EnergyPlanner

    states = {
        "sensor.room": _State(20.6, {"unit_of_measurement": "°C"}),
        "input_number.comfort": _State(21.5), "input_number.eco": _State(18.0),
        "sensor.soc": _State(46, {"unit_of_measurement": "%"}), "binary_sensor.plugged": _State("on"),
    }

    class Hass:
        data = {}
        bus = types.SimpleNamespace(async_fire=lambda *a, **k: None)

        class states_cls:
            pass

    hass = Hass()
    hass.states = types.SimpleNamespace(get=lambda e: states.get(e))
    hub = _Entry("HUB", "Power Controller", {"entry_type": "hub", "zone_id": "z1"})
    c = cmod.PowerControllerCoordinator(hass, hub)
    from custom_components.power_controller.thermodynamics import ThermalZoneModel
    c.zones["z1"] = ThermalZoneModel(zone_id="z1", alpha=1.4, beta=0.08)
    c.register_subentry(_Entry("HP", "Heat Pump", {
        "entry_type": "device", "device_type": DeviceType.CLIMATE_HEATING, "phase_pair": PhasePair.L1_L2,
        "nominal_power_kw": 1.5, "zone_id": "z1", "target_entity": "climate.heat_pump",
        "room_temp_sensor": "sensor.room", "comfort_temp_entity": "input_number.comfort",
        "eco_temp_entity": "input_number.eco", "comfort_during": ["home_awake", "home_office"]}))
    c.register_subentry(_Entry("EV", "Elbillader", {
        "entry_type": "device", "device_type": DeviceType.EV_CHARGER, "phase_pair": PhasePair.L2_L3,
        "nominal_power_kw": 7.36, "ev_soc_sensor": "sensor.soc", "ev_connected_sensor": "binary_sensor.plugged",
        "ev_battery_kwh": 75}))
    c.committed.update(HP=True, EV=True)
    c.finish_by["EV"] = NOW.replace(hour=7) + timedelta(days=1)
    # plan made at 10:59 -> start 10:00
    start = NOW.replace(minute=0) - timedelta(hours=1)
    c.plan_start = start
    c.plans_72h = {"HP": [0.0, 0.0, 1.5, 1.5] + [0.3] * 68, "EV": [0.0] * 12 + [6.0] * 6 + [0.0] * 54}
    c.plan_result.setpoints = {"HP": [18.0, 18.0, 22.0, 22.5] + [21.5] * 68}
    c.baseload_72h = [0.5] * 72
    # hourly fixture: the real-time slot plan equals the hourly plan
    c.plan_slots, c.plan_spp, c.plans_15m = c.plan_result, 1, c.plans_72h
    c.price_series = c.price_engine.build_72h_price_series(start, [1.0] * 72, [True] * 72, 0.0)
    c._update_occupancy(start)
    yield c
    sys.modules.clear()
    sys.modules.update(saved)


def test_device_attributes_contract(coordinator):
    a = coordinator.device_attributes("HP")
    assert a["name"] == "Heat Pump" and a["ui_status"] == "waiting"
    # index fix: at 11:20 a plan starting 10:00 is at index 1 -> window starts at plan[1]
    assert a["plan_24h"][:3] == [0.0, 1.5, 1.5]
    assert a["next_action"]["running_now"] is False
    assert a["next_action"]["start"].startswith("2026-11-26T12:00")
    assert a["next_action"]["setpoint"] == 22.5
    assert a["comfort_temp"] == 21.5 and a["eco_temp"] == 18.0 and a["current_temp"] == 20.6
    assert a["entities"]["committed"] == "switch.uid_HP_committed"
    assert a["entities"]["comfort_temp"] == "input_number.comfort"
    ev = coordinator.device_attributes("EV")
    assert ev["soc"] == 46 and ev["target_soc"] == 80.0 and ev["connected"] is True
    assert ev["entities"]["finish_by"] == "datetime.uid_EV_finish_by"
    json.dumps(a), json.dumps(ev)   # must be JSON serialisable (state attributes)


def test_planned_now_uses_index(coordinator):
    assert coordinator.plan_idx(NOW) == 1
    assert coordinator._planned_setpoint("HP") == 18.0      # plan[1], not plan[0] of the previous hour


def test_overview_payload_is_json_and_complete(coordinator):
    p = coordinator.overview_payload()
    s = json.dumps(p)
    assert len(s) > 1000
    assert p["plan"]["index_now"] == 1
    assert len(p["plan"]["price_72h"]) == 72 and p["plan"]["price_72h"][0] is not None
    assert {d["name"] for d in p["devices"]} == {"Heat Pump", "Elbillader"}
    assert len(p["occupancy_days"]) == 7 and len(p["occupancy_days"][0]["quarters"]) == 96
    assert p["occupancy_days"][1]["switch"] and p["occupancy_days"][2]["switch"] is None
    assert p["norgespris"]["volume_kwh"] == 5000 and "remaining_kwh" in p["norgespris"]
    assert {"grid_limiter", "tariff_limiter", "overload", "edges", "baseload_kw"} <= set(p["flow"])
    assert set(p["history_entities"]) >= {"grid_power", "currents", "voltages", "devices"}
    assert p["occupancy_days"][0]["home_office"] is False
    assert len(p["tariff"]["today"]) == 24 and p["tariff"]["capacity_steps"]
    assert set(p["phases"]) == {"L1", "L2", "L3"}
    assert p["kpi"]["price_now"]["total"] > 0
    pn = p["kpi"]["price_now"]
    assert abs(pn["energy"] + pn["grid"] - pn["total"]) < 1e-3
    assert set(pn["energy_by_model"]) == {"norgespris", "spot_support", "spot"} and "spot_forecast" in pn
    assert abs(pn["energy_by_model"][p["price_model_key"]] - pn["energy"]) < 0.02


def test_thermal_zones_and_settings_payload(coordinator):
    import asyncio
    p = coordinator.overview_payload()
    tz = {z["zone_id"]: z for z in p["thermal_zones"]}
    assert "z1" in tz
    z = tz["z1"]
    assert z["devices"][0]["name"] == "Heat Pump" and z["room_temp"] == 20.6
    assert {"heat_loss_w_per_c", "heat_capacity_kwh_per_c", "time_constant_h", "status", "seed"} <= set(z)
    # settings carry keys for the help texts
    first = p["settings"][0]["entities"][0]
    assert set(first) >= {"id", "key"} and first["key"] == "price_model"
    assert any(e["key"] == "regulated_interval" for g in p["settings"] for e in g["entities"])

    # manual values and reset through the coordinator (planner/refresh stubbed)
    async def _noop(*a, **k):
        return None
    coordinator.async_run_planner = _noop
    coordinator.async_request_refresh = _noop
    coordinator.schedule_save = lambda: None
    asyncio.run(coordinator.async_thermal_model("z1", "set", 3.0, 90.0))
    s = coordinator.zones["z1"].summary()
    assert s["heat_capacity_kwh_per_c"] == pytest.approx(3.0, rel=0.01)
    assert s["heat_loss_w_per_c"] == pytest.approx(90.0, rel=0.01) and s["frozen"]
    asyncio.run(coordinator.async_thermal_model("z1", "reset"))
    assert not coordinator.zones["z1"].frozen and coordinator.zones["z1"].samples == 0
    with pytest.raises(ValueError):
        asyncio.run(coordinator.async_thermal_model("nope", "reset"))


def test_regulated_heater_gets_long_command_interval(coordinator):
    coordinator.device_entries["HP"].data["enable_pi_governor"] = True
    coordinator._started_at = NOW - timedelta(hours=1)          # past the start-up grace period
    assert coordinator.command_interval_s("HP") == 1800.0
    assert coordinator.command_interval_s("EV") == 300.0


def test_ev_start_sequence_priority_now(coordinator):
    """Priority now: the current first (TxDefaultProfile, 2.23.0), then the charge switch on;
    never a current below the minimum; live power 0 while the charge switch is off."""
    import asyncio
    from custom_components.power_controller.const import DeviceAllocation, DistStatus

    calls = []

    class Services:
        def has_service(self, d, s):
            return True

        async def async_call(self, d, s, data, blocking=False, return_response=False, context=None):
            calls.append((d, s, data))

    st = {}
    old_get = coordinator.hass.states.get
    coordinator.hass.states = type("S", (), {"get": staticmethod(lambda e: st.get(e) or old_get(e))})()
    coordinator.hass.services = Services()
    coordinator.hass.async_create_task = lambda c: c.close()
    coordinator.schedule_save = lambda: None

    class _St:
        def __init__(self, s): self.state, self.attributes = s, {}
    st["switch.charge"] = _St("off")
    st["sensor.tx"] = _St("unknown")
    st["input_number.car_target"] = _St("70")
    entry = coordinator.device_entries["EV"]
    entry.data.update(ev_charge_switch="switch.charge", ev_transaction_sensor="sensor.tx",
                      ev_min_current_a=6, nominal_current_a=32, ev_target_soc_entity="input_number.car_target")
    assert coordinator.get_device_live_power_kw("EV") == 0.0          # off -> no phantom 5 kW
    assert coordinator.ev_target_soc("EV") == 70.0                     # car's own target
    coordinator.priority_now["EV"] = True
    coordinator.allocations["EV"] = DeviceAllocation("EV", 4.6, 20.0, DistStatus.PRIORITIZED)
    limits = {"L1": 32.0, "L2": 32.0, "L3": 32.0}
    coordinator.phase_currents = {"L1": 3.0, "L2": 3.0, "L3": 3.0}
    coordinator._last_ev_target_a["EV"] = 0
    asyncio.run(coordinator._actuate_ev_charger(NOW, "EV", coordinator.device_cfg("EV"), limits, 10.0))
    assert [x[:2] for x in calls] == [("ocpp", "set_charge_rate"), ("switch", "turn_on")]
    pre = __import__("json").loads(calls[0][2]["custom_profile"])
    assert pre["chargingProfilePurpose"] == "TxDefaultProfile" and pre["chargingSchedule"]["chargingSchedulePeriod"][0]["limit"] >= 6
    # charging started -> the current again at once, now on the running session
    calls.clear()
    st["switch.charge"] = _St("on")
    st["sensor.tx"] = _St("812")
    asyncio.run(coordinator._actuate_ev_charger(NOW, "EV", coordinator.device_cfg("EV"), limits, 10.0))
    prof = __import__("json").loads(calls[0][2]["custom_profile"])
    assert "transactionId" not in prof and prof["chargingSchedule"]["chargingSchedulePeriod"][0]["limit"] >= 6
    assert coordinator.device_attributes("EV")["target_soc_source"] == "car"


def test_fast_loop_closes_hour_with_its_own_energy(coordinator):
    """2.11.0 regression: the hour is booked with its own energy in the step that sees the
    new hour (previously ~0 kWh, so month/top-3/Norgespris never counted)."""
    import asyncio
    from custom_components.power_controller import coordinator as cmod

    class _St:
        def __init__(self, s, unit="kW"):
            self.state, self.attributes, self.last_updated = str(s), {"unit_of_measurement": unit}, NOW
    st = {"sensor.grid": _St(3.0)}
    old_get = coordinator.hass.states.get
    coordinator.hass.states = type("S", (), {"get": staticmethod(lambda e: st.get(e) or old_get(e))})()
    coordinator.hub_entry.data["active_power_sensor"] = "sensor.grid"
    tasks = []
    coordinator.hass.async_create_task = lambda c: tasks.append(c)
    coordinator.hass.services = type("Sv", (), {"has_service": lambda *a: False})()
    coordinator.schedule_save = lambda: None
    coordinator.committed.update(HP=False, EV=False)
    clock = {"t": NOW.replace(minute=59, second=0)}
    real_now = cmod.dt_util.now
    cmod.dt_util.now = lambda: clock["t"]
    cmod.dt_util.utcnow = lambda: clock["t"]
    try:
        for i in range(13):                               # 11:59:00 … 12:01:00 every 10 s
            clock["t"] = NOW.replace(minute=59, second=0) + timedelta(seconds=10 * i)
            st["sensor.grid"].last_updated = clock["t"]
            asyncio.run(coordinator._async_update_data())
    finally:
        cmod.dt_util.now = real_now
    rollovers = [t for t in tasks if getattr(t, "__name__", "") == "_async_process_hourly_rollover"
                 or "hourly_rollover" in repr(t)]
    assert rollovers, "the hour was not closed"
    closed = rollovers[0].cr_frame.f_locals["closed"]
    assert closed.hour_start.hour == 11 and closed.kwh == pytest.approx(3.0, abs=0.01)   # start-up estimate 59 min + 1 min
    async def _noop(*a, **k):
        return None
    coordinator._async_persist_state = _noop
    coordinator.async_run_price_update = _noop
    asyncio.run(rollovers[0])
    assert coordinator.price_engine.monthly_energy_kwh == pytest.approx(3.0, abs=0.01)
    assert coordinator.energy_this_hour_kwh == pytest.approx(3.0 * 60 / 3600, abs=0.005)
    for t in tasks:
        if t is not rollovers[0]:
            t.close()


def test_safe_mode_is_held_to_end_of_hour_and_tariff_selector_fixed(coordinator):
    import asyncio
    from custom_components.power_controller import coordinator as cmod

    class _St:
        def __init__(self, s):
            self.state, self.attributes, self.last_updated = str(s), {"unit_of_measurement": "kW"}, NOW
    st = {}
    old_get = coordinator.hass.states.get
    coordinator.hass.states = type("S", (), {"get": staticmethod(lambda e: st.get(e) or old_get(e))})()
    coordinator.hub_entry.data["active_power_sensor"] = "sensor.grid"
    coordinator.hass.async_create_task = lambda c: c.close()
    coordinator.hass.services = type("Sv", (), {"has_service": lambda *a: False})()
    coordinator.schedule_save = lambda: None
    coordinator.committed.update(HP=False, EV=False)
    clock = {"t": NOW.replace(minute=20)}
    real_now, real_utc = cmod.dt_util.now, cmod.dt_util.utcnow
    cmod.dt_util.now = lambda: clock["t"]
    cmod.dt_util.utcnow = lambda: clock["t"]
    try:
        # start-up grace: no reading yet right after a restart -> wait, no safe mode, no commands
        coordinator._started_at = clock["t"]
        asyncio.run(coordinator._async_update_data())
        assert coordinator.startup_wait and not coordinator.safe_mode_active
        # running for a while, reading lost: safe budget at once, latched after 2 minutes
        coordinator._started_at = NOW - timedelta(hours=2)
        coordinator._grid_seen_ok = True
        coordinator._grid_missing_since = None
        clock["t"] = NOW.replace(minute=20, second=10)
        asyncio.run(coordinator._async_update_data())
        assert coordinator.safe_mode_active and coordinator.limit_now_kw <= 3.0
        assert coordinator._safe_mode_hour is None                    # short gap: not latched yet
        clock["t"] = NOW.replace(minute=23)
        asyncio.run(coordinator._async_update_data())
        assert coordinator._safe_mode_hour is not None                # real outage: latched
        clock["t"] = NOW.replace(minute=30)
        st["sensor.grid"] = _St(2.0); st["sensor.grid"].last_updated = clock["t"]
        asyncio.run(coordinator._async_update_data())                 # sensor back -> still safe mode
        assert coordinator.safe_mode_active and coordinator.safe_mode_sensor_ok
        clock["t"] = NOW.replace(minute=0) + timedelta(hours=1, seconds=5)
        st["sensor.grid"].last_updated = clock["t"]
        asyncio.run(coordinator._async_update_data())                 # new hour -> released
        assert not coordinator.safe_mode_active
    finally:
        cmod.dt_util.now, cmod.dt_util.utcnow = real_now, real_utc
    pe = coordinator.price_engine
    pe.set_selected_tariff_kw(5.0)
    pe.active_tariff_kw = 10.0
    p = coordinator.overview_payload()
    assert p["kpi"]["step_locked"] and p["kpi"]["selected_step_kw"] == 5.0


def test_ev_status_sensor_and_car_limit(coordinator):
    class _St:
        def __init__(self, s, unit=""):
            self.state, self.attributes, self.last_updated = str(s), {"unit_of_measurement": unit}, NOW
    st = {"sensor.status": _St("SuspendedEV"), "number.car_limit": _St(10, "A"), "sensor.offered": _St(16, "A"),
          "sensor.session": _St(4.2, "kWh")}
    old_get = coordinator.hass.states.get
    coordinator.hass.states = type("S", (), {"get": staticmethod(lambda e: st.get(e) or old_get(e))})()
    entry = coordinator.device_entries["EV"]
    entry.data.update(ev_status_sensor="sensor.status", ev_car_current_limit_entity="number.car_limit",
                      ev_offered_current_sensor="sensor.offered", ev_session_energy_sensor="sensor.session",
                      nominal_current_a=32)
    d = coordinator.device_cfg("EV")
    assert coordinator.ev_plugged_in(d) and not coordinator.ev_is_charging("EV", d)
    st["sensor.status"] = _St("Charging")
    assert coordinator.ev_is_charging("EV", d)
    st["sensor.status"] = _St("Available")
    assert not coordinator.ev_plugged_in(d)
    assert coordinator.ev_max_current_a(d) == 10
    assert coordinator.device_nominal_kw(d) == pytest.approx(2.3)
    a = coordinator.device_attributes("EV")
    assert a["connector_status_text"] == "Not connected" and a["offered_current_a"] == 16
    assert a["session_energy_kwh"] == 4.2 and a["entities"]["car_current_limit"] == "number.car_limit"


def test_stable_power_reading_is_used_and_labelled(coordinator):
    """2.12.1: a sensor that reports the same value (last_updated old, last_reported fresh) or that
    only reports on change must still be MEASURED – not replaced by current x 230 V."""
    class _St:
        def __init__(self, s, unit="", age_s=0, reported_age_s=None):
            self.state, self.attributes = str(s), {"unit_of_measurement": unit}
            self.last_updated = NOW - timedelta(seconds=age_s)
            if reported_age_s is not None:
                self.last_reported = NOW - timedelta(seconds=reported_age_s)
    st = {"sensor.ev_power": _St(1730, "W", age_s=900, reported_age_s=5),
          "switch.charge": _St("on"), "sensor.status": _St("Charging"),
          "sensor.ev_current": _St(7.6, "A"), "sensor.offered": _St(8, "A")}
    old_get = coordinator.hass.states.get
    coordinator.hass.states = type("S", (), {"get": staticmethod(lambda e: st.get(e) or old_get(e))})()
    coordinator._last_ev_target_a["EV"] = 25
    entry = coordinator.device_entries["EV"]
    entry.data.update(power_sensor="sensor.ev_power", ev_charge_switch="switch.charge", ev_status_sensor="sensor.status",
                      ev_current_sensor="sensor.ev_current", ev_offered_current_sensor="sensor.offered")
    assert coordinator.device_power("EV") == (pytest.approx(1.73), "measured")       # not 25 A x 230 V = 5.75
    st["sensor.ev_power"] = _St(1730, "W", age_s=3600)                                # only reports on change
    assert coordinator.device_power("EV") == (pytest.approx(1.73), "measured")
    st["sensor.ev_power"] = _St("unavailable")
    assert coordinator.device_power("EV") == (pytest.approx(7.6 * 0.23), "measured_current")
    st.pop("sensor.ev_current")
    assert coordinator.device_power("EV") == (pytest.approx(8 * 0.23), "offered_current")
    st.pop("sensor.offered")
    assert coordinator.device_power("EV") == (pytest.approx(25 * 0.23), "commanded")
    st["sensor.status"] = _St("SuspendedEV")
    assert coordinator.device_power("EV") == (0.0, "off")
    a = coordinator.device_attributes("EV")
    assert a["power_source"] == "off" and a["entities"]["power"] == "sensor.ev_power"
    assert a["entities"]["charging_current"] is None or "charging_current" in a["entities"]


def test_appliance_device_end_to_end(coordinator):
    """Home Connect dishwasher: delayed start read from 'Start time', register learned from a
    power sensor of another device, expected load in the plan spec, read-only attributes."""
    from custom_components.power_controller.const import DeviceType

    class _St:
        def __init__(self, s, unit=""):
            self.state, self.attributes, self.last_updated = str(s), {"unit_of_measurement": unit}, NOW
    st = {"sensor.dw_state": _St("Delayed Start"), "sensor.dw_start": _St("17:42"), "sensor.dw_prog": _St("Super 60°C"),
          "sensor.plug_power": _St(0, "W")}
    old_get = coordinator.hass.states.get
    coordinator.hass.states = type("S", (), {"get": staticmethod(lambda e: st.get(e) or old_get(e))})()
    coordinator.hass.async_create_task = lambda c: c.close()
    coordinator.schedule_save = lambda: None
    coordinator.register_subentry(_Entry("DW", "Siemens Dishwasher", {
        "entry_type": "device", "device_type": DeviceType.APPLIANCE, "phase_pair": "L1-L2", "nominal_power_kw": 2.0,
        "power_sensor": "sensor.plug_power", "appliance_default_kwh": 1.1, "appliance_default_duration_h": 3.0,
        "appl_operation_state": "sensor.dw_state", "appl_start_in": "sensor.dw_start",
        "appl_selected_program": "sensor.dw_prog", "committed": True}))
    assert coordinator.committed["DW"] is False
    s = coordinator.appliance_status("DW", NOW)
    assert s["state_class"] == "delayed" and s["program"] == "Super 60°C"
    assert s["start_at"] == NOW + timedelta(hours=17.7)
    spec = coordinator._device_spec("DW", {})
    assert spec["committed"] is False and sum(spec["fixed_load_15m"]) * 0.25 == pytest.approx(1.1, abs=0.01)
    a = coordinator.device_attributes("DW")
    assert a["appliance_state_class"] == "delayed" and a["entities"]["committed"] is None
    assert a["start_at"].startswith((NOW + timedelta(hours=17.7)).isoformat()[:16])
    # run it: 1.5 kW for 1 h measured on the plug, then finished -> register
    st["sensor.dw_state"] = _St("Run")
    st["sensor.dw_start"] = _St("0:00")
    st["sensor.plug_power"] = _St(1500, "W")
    for i in range(361):
        coordinator._update_appliances(NOW + timedelta(seconds=10 * i))
    st["sensor.dw_state"] = _St("Finished")
    coordinator._update_appliances(NOW + timedelta(hours=1, seconds=20))
    reg = coordinator.appliances["DW"].stats("Super 60°C")
    assert reg.runs == 1 and reg.kwh == pytest.approx(1.5, abs=0.02) and reg.duration_h == pytest.approx(1.0, abs=0.01)
    p = coordinator.overview_payload()
    row = next(x for x in p["appliances"] if x["device_id"] == "DW")
    assert row["programs"][0]["program"] == "Super 60°C" and row["programs"][0]["runs"] == 1


def test_v2131_ev_warning_after_delay_sensors_and_appliance_names_and_tariff_edit(coordinator):
    """2.13.1 end-to-end on the coordinator: EV status/measurement warning only after 2 minutes,
    configured sensors in the card contract, appliance program names, grid-tariff period edit."""
    import asyncio
    from custom_components.power_controller.const import DeviceType

    class _St:
        def __init__(self, s, unit=""):
            self.state, self.attributes, self.last_updated = str(s), {"unit_of_measurement": unit}, NOW
    st = {"sensor.status": _St("Charging"), "sensor.ev_power": _St(0, "W"), "switch.charge": _St("on"),
          "sensor.tx": _St("77")}
    old_get = coordinator.hass.states.get
    coordinator.hass.states = type("S", (), {"get": staticmethod(lambda e: st.get(e) or old_get(e))})()
    coordinator.device_entries["EV"].data.update(ev_status_sensor="sensor.status", power_sensor="sensor.ev_power",
                                                 ev_charge_switch="switch.charge", ev_transaction_sensor="sensor.tx")
    coordinator._update_ev_checks(NOW)
    assert coordinator.device_attributes("EV")["ev_warnings"] == []          # not yet: may be ramping up
    coordinator._update_ev_checks(NOW + timedelta(seconds=130))
    a = coordinator.device_attributes("EV")
    assert len(a["ev_warnings"]) == 1 and "Charging" in a["ev_warnings"][0]
    assert a["entities"]["charge_switch"] == "switch.charge" and a["entities"]["transaction"] == "sensor.tx"
    st["sensor.ev_power"] = _St(7200, "W")
    coordinator._update_ev_checks(NOW + timedelta(seconds=140))
    assert coordinator.device_attributes("EV")["ev_warnings"] == []          # resolved -> gone at once

    async def _noop(*a, **k):
        return None
    coordinator.async_run_planner = _noop
    coordinator.async_run_price_update = _noop
    coordinator.async_request_refresh = _noop
    coordinator.schedule_save = lambda: None
    st.update({"sensor.wm_state": _St("Run"), "sensor.wm_prog": _St("22")})
    coordinator.register_subentry(_Entry("WM", "Washer", {
        "entry_type": "device", "device_type": DeviceType.APPLIANCE, "phase_pair": "L1-L2", "nominal_power_kw": 2.0,
        "appl_operation_state": "sensor.wm_state", "appl_active_program": "sensor.wm_prog"}))
    assert coordinator.device_attributes("WM")["program_name"] == "22"
    asyncio.run(coordinator.async_appliance_program("WM", "name", "22", name="Bomull 40"))
    assert coordinator.device_attributes("WM")["program_name"] == "Bomull 40"
    row = next(x for x in coordinator.overview_payload()["appliances"] if x["device_id"] == "WM")
    assert row["program_name"] == "Bomull 40" and row["names"] == {"22": "Bomull 40"}

    te = coordinator.overview_payload()["tariff_editor"]
    v = next(x for x in te["versions"] if x["id"] == te["active_id"])
    pid = v["periods"][0]["id"]
    asyncio.run(coordinator.async_edit_tariff_period(v["id"], pid, {"start_hour": 7, "end_hour": 21, "months": [11, 12]}))
    p2 = coordinator.tariff_editor_payload()["versions"][0]["periods"][0]
    assert (p2["start_hour"], p2["end_hour"], p2["months"]) == (7, 21, [11, 12])
    with pytest.raises(ValueError, match="at least one day"):
        asyncio.run(coordinator.async_edit_tariff_period(v["id"], pid, {"days": []}))


def test_v2140_capacity_step_waits_for_approval(coordinator):
    import asyncio
    c = coordinator
    calls = []

    async def _call(*a, **k):
        calls.append(a)
        return True

    async def _changed(**_k):
        calls.append(("settings_changed",))

    c._safe_call = _call
    c.async_settings_changed = _changed
    c.schedule_save = lambda: None
    pe = c.price_engine
    pe.set_selected_tariff_kw(5.0)
    for d, kwh in [(2, 5.6), (3, 5.4), (4, 5.2)]:
        pe.record_hourly_consumption(NOW.replace(day=d, hour=18), kwh)
    cond = c._notification_conditions(NOW)
    key = f"step_pending:{NOW:%Y-%m}"
    assert key in cond and "10 kW step" in cond[key]["message"]
    assert [a["action"] for a in cond[key]["actions"]] == ["PC_ACCEPT_STEP|10", f"PC_IGNORE_TODAY|{key}"]
    k = c.overview_payload()["kpi"]
    assert k["pending_step_kw"] == 10.0 and k["active_step_kw"] == 5.0 and not k["step_locked"]
    assert asyncio.run(c.async_capacity_step("keep")) is True and pe.active_tariff_kw == 5.0
    assert asyncio.run(c.async_capacity_step("accept")) is True
    assert pe.active_tariff_kw == 10.0 and ("settings_changed",) in calls
    assert key not in c._notification_conditions(NOW)
    assert c._collect_store_data()["approved_tariff_kw"] == 10.0
    with pytest.raises(ValueError):
        asyncio.run(c.async_capacity_step("bogus"))


def test_v2140_on_off_climate_power_from_hvac_action(coordinator):
    c = coordinator
    st = {}
    old_get = c.hass.states.get
    c.hass.states = type("S", (), {"get": staticmethod(lambda e: st.get(e) or old_get(e))})()
    c.allocations.clear()
    assert c.device_power("HP") == (0.0, "off")                     # no attribute: old behaviour
    st["climate.heat_pump"] = _State("heat", {"hvac_action": "heating", "temperature": 21})
    assert c.device_power("HP") == (1.5, "hvac_action")             # heating = nominal power
    st["climate.heat_pump"] = _State("heat", {"hvac_action": "idle"})
    assert c.device_power("HP") == (0.0, "hvac_action")
    st["climate.heat_pump"].last_updated = NOW - timedelta(minutes=6)  # nothing reported for 6 min
    assert c.device_power("HP") == (0.0, "off")
    st["climate.heat_pump"].last_reported = NOW - timedelta(minutes=1)  # same value re-reported
    assert c.device_power("HP")[1] == "hvac_action"
    st["climate.heat_pump"] = _State("heat", {"hvac_action": "heating"})
    c.device_entries["HP"].data["heater_kind"] = "stepless"         # only for on/off devices
    assert c.device_power("HP")[1] != "hvac_action"
    st["sensor.hp_power"] = _State(800, {"unit_of_measurement": "W"})
    c.device_entries["HP"].data.update(heater_kind="on_off", power_sensor="sensor.hp_power")
    assert c.device_power("HP") == (0.8, "measured")                 # a power sensor always wins


def test_v2140_hotwater_sensor_watch_and_safe_mode(coordinator):
    import asyncio
    from custom_components.power_controller.const import DeviceType, PhasePair
    c = coordinator
    st = {}
    old_get = c.hass.states.get
    c.hass.states = type("S", (), {"get": staticmethod(lambda e: st.get(e) or old_get(e))})()
    c.register_subentry(_Entry("HW", "Varmtvann", {
        "entry_type": "device", "device_type": DeviceType.CLIMATE_HOTWATER, "phase_pair": PhasePair.L1_L3,
        "nominal_power_kw": 2.0, "target_entity": "switch.vvb", "water_temp_sensor": "sensor.vvb_temp"}))
    c.committed["HW"] = True
    c._started_at = NOW - timedelta(days=1)
    st["switch.vvb"] = _State("off")
    st["sensor.vvb_temp"] = _State(70, {"unit_of_measurement": "°C"})
    h = c.hotwater_health("HW", NOW)
    assert not (h["temp_dead"] or h["switch_dead"] or h["safe_mode"])
    assert c.water_temp_c(c.device_cfg("HW"), 7200) == 70.0
    # 45 min without a new temperature -> warning only
    st["sensor.vvb_temp"].last_updated = NOW - timedelta(minutes=45)
    cond = c._notification_conditions(NOW)
    assert "hw_sensor_dead:HW" in cond and "hw_safe_mode:HW" not in cond
    assert "45 min" in cond["hw_sensor_dead:HW"]["message"]
    # 4 h old 70 °C reading: not the tank temperature any more -> safe mode, value ignored
    st["sensor.vvb_temp"].last_updated = NOW - timedelta(hours=4)
    assert c.hotwater_safe_mode("HW", NOW)
    assert c.water_temp_c(c.device_cfg("HW"), 7200) is None
    cond = c._notification_conditions(NOW)
    assert "hw_safe_mode:HW" in cond and "hw_sensor_dead:HW" not in cond
    assert c.device_attributes("HW")["device_warnings"][0].startswith("Safe mode")
    # actuation: switched on although the plan has nothing and the old reading says 70 °C
    from custom_components.power_controller.const import DeviceAllocation, DistStatus
    calls = []

    async def _call(domain, service, data, blocking=False):
        calls.append((domain, service, data["entity_id"]))
        return True
    c._safe_call = _call
    c.warning_active = False
    c.allocations["HW"] = DeviceAllocation("HW", 0.0, 0.0, DistStatus.HOLD, reason="not_planned")
    asyncio.run(c._actuate_device(NOW, "HW", {}, 10.0))
    assert ("switch", "turn_on", "switch.vvb") in calls
    # an overload may still hold it back
    calls.clear()
    c.warning_active = True
    asyncio.run(c._actuate_device(NOW, "HW", {}, 10.0))
    assert ("switch", "turn_on", "switch.vvb") not in calls
    # a fresh reading ends safe mode; an unavailable switch is reported after 30 min
    st["sensor.vvb_temp"] = _State(48, {"unit_of_measurement": "°C"})
    st["switch.vvb"] = _State("unavailable")
    st["switch.vvb"].last_updated = NOW - timedelta(minutes=40)
    h = c.hotwater_health("HW", NOW)
    assert not h["safe_mode"] and h["switch_dead"] and not h["temp_dead"]
    # uncommitted devices are watched too
    c.committed["HW"] = False
    assert "hw_sensor_dead:HW" in c._notification_conditions(NOW)


def test_v2140_commit_grace_for_regulated_heater(coordinator):
    import asyncio
    c = coordinator
    c.device_entries["HP"].data["enable_pi_governor"] = True
    c._started_at = NOW - timedelta(hours=3)
    sent = []

    async def _call(domain, service, data, blocking=False):
        sent.append(data["temperature"])
        return True
    c._safe_call = _call
    st = {"climate.heat_pump": _State("heat", {"temperature": 20.0})}
    old_get = c.hass.states.get
    c.hass.states = type("S", (), {"get": staticmethod(lambda e: st.get(e) or old_get(e))})()
    c._last_switch_ts["HP"] = NOW - timedelta(minutes=10)
    asyncio.run(c._set_climate(NOW, "HP", "climate.heat_pump", 22.0, force=False))
    assert sent == []                                   # normal operation: 30 min between setpoints
    c.mark_committed("HP")                              # just committed: corrections allowed after 5 min
    assert c.command_interval_s("HP", NOW) == 300.0
    t = NOW
    for temp in (22.0, 21.0, 22.5, 21.5):
        st["climate.heat_pump"].attributes["temperature"] = sent[-1] if sent else 20.0
        t += timedelta(minutes=6)
        asyncio.run(c._set_climate(t, "HP", "climate.heat_pump", temp, force=False))
    assert sent == [22.0, 21.0, 22.5]                    # max 3 in the grace period, then 30 min again
    assert c.command_interval_s("HP", t) == 1800.0
    c.mark_committed("HP")
    assert c.command_interval_s("HP", NOW + timedelta(minutes=31)) == 1800.0   # grace lasts 30 min


def test_v2140_ev_finish_time_from_plan(coordinator):
    c = coordinator
    # fixture plan: EV charges 6 kW in hours 12..17 after plan_start (10:00) -> done at 04:00 tomorrow
    fin, kwh = c.planned_finish("EV", NOW)
    assert fin == c.plan_start + timedelta(hours=18) and kwh == 36.0
    a = c.device_attributes("EV")
    assert a["planned_finish"] == fin.isoformat() and a["planned_kwh"] == 36.0
    c.plans_15m = {**c.plans_15m, "EV": [0.0] * 72}
    assert c.planned_finish("EV", NOW) == (None, 0.0)


def test_v2140_bedroom_state_and_room_type(coordinator):
    import asyncio
    c = coordinator
    c.schedule_save = lambda: None

    async def _changed(**_k):
        return None
    c.async_settings_changed = _changed
    assert c.room_type("HP") == "living_room"
    assert "room_state" not in c.device_attributes("HP")["entities"]
    c.device_entries["HP"].data["room_type"] = "bedroom"
    c.occupancy_selected = "home_awake"
    house = c.occupancy_state_now()
    assert house != "sleep"
    asyncio.run(c.async_set_bedroom_state("HP", "sleeping"))      # goes to bed before the house
    assert c.bedroom_state("HP") == "sleeping" and c.room_state_now("HP") == "sleep"
    a = c.device_attributes("HP")
    assert a["room_type"] == "bedroom" and a["room_state"] == "sleeping" and "room_state" in a["entities"]
    assert c._collect_store_data()["runtime"]["room_state"]["HP"]["state"] == "sleeping"
    # 2.25.0: the choice stays when the house goes to sleep too, and after 12 h – only the user
    # (or an automation) switches it back to following the house
    c.occupancy_selected = "sleep"
    assert c.bedroom_state("HP") == "sleeping" and "HP" in c.room_state
    c.occupancy_selected = "home_awake"
    c.room_state["HP"] = {"state": "sleeping", "since": (NOW - timedelta(hours=13)).isoformat()}
    assert c.bedroom_state("HP") == "sleeping" and c.room_state_now("HP") == "sleep"
    asyncio.run(c.async_set_bedroom_state("HP", "follow_house"))
    assert c.bedroom_state("HP") == "follow_house" and "HP" not in c.room_state
    with pytest.raises(ValueError):
        asyncio.run(c.async_set_bedroom_state("HP", "napping"))
    # real time: a sleeping bedroom is not pushed to comfort although the house is awake
    sent = []

    async def _call(domain, service, data, blocking=False):
        sent.append(data.get("temperature"))
        return True
    c._safe_call = _call
    c._started_at = NOW - timedelta(hours=3)
    c.plan_result.setpoints = {"HP": [18.0] * 72}
    c.room_state["HP"] = {"state": "sleeping", "since": NOW.isoformat()}
    asyncio.run(c._actuate_climate_heating(NOW, "HP", c.device_cfg("HP"), "climate.heat_pump", False))
    assert sent == [18.0]
    c.room_state.clear()
    c._last_switch_ts.clear()
    asyncio.run(c._actuate_climate_heating(NOW, "HP", c.device_cfg("HP"), "climate.heat_pump", False))
    assert sent[-1] == 21.5                                         # house awake -> comfort floor


def test_v2140_tariff_actions_reload_only_when_entities_change(coordinator):
    import asyncio
    c = coordinator
    reloads, changed = [], []

    async def _apply(sched):
        reloads.append(1)

    async def _changed(**_k):
        changed.append(1)
    c.async_apply_grid_tariff = _apply
    c.async_settings_changed = _changed
    te = c.tariff_editor_payload()
    active = te["active_id"]
    assert te["versions"][0]["status"] == "in_use" and "capacity_steps" in te["versions"][0]
    assert te["next_holidays"] and all(h >= NOW.date().isoformat() for h in te["next_holidays"])
    res = asyncio.run(c.async_tariff_action("add_version", {"version_id": active, "name": "Next year",
                                                            "valid_from": f"{date.today().year + 1}-01-01"}))
    new_id = res["new_id"]
    assert any(v["id"] == new_id and v["status"] == "upcoming" for v in res["versions"])
    assert reloads == [] and changed == [1]             # an upcoming list changes no entity today
    asyncio.run(c.async_tariff_action("add_period", {"version_id": new_id}))
    assert reloads == []
    asyncio.run(c.async_tariff_action("add_period", {"version_id": active}))
    assert reloads == [1]                               # new period in the list in use -> new entity
    with pytest.raises(ValueError, match="in use"):
        asyncio.run(c.async_tariff_action("delete_version", {"version_id": active}))
    assert all(g["title"] != "Grid tariff (active price list)" for g in c._settings_entities())


def test_v2140_several_window_sensors_per_zone(coordinator):
    from custom_components.power_controller.coordinator import window_list
    c = coordinator
    assert window_list(None) == [] and window_list("binary_sensor.a") == ["binary_sensor.a"]
    assert window_list(["binary_sensor.a", "", "binary_sensor.b"]) == ["binary_sensor.a", "binary_sensor.b"]
    st = {"binary_sensor.a": _State("off", {"friendly_name": "Kitchen window"}),
          "binary_sensor.b": _State("on", {"friendly_name": "Terrace door"})}
    old_get = c.hass.states.get
    c.hass.states = type("S", (), {"get": staticmethod(lambda e: st.get(e) or old_get(e))})()
    c.register_subentry(_Entry("Z1", "Stue", {"entry_type": "thermal_zone", "zone_id": "z1", "zone_name": "Stue",
                                             "window_sensor": ["binary_sensor.a", "binary_sensor.b"]}))
    assert c.zone_windows["z1"] == ["binary_sensor.a", "binary_sensor.b"]
    assert c.open_windows(c.zone_windows["z1"]) == ["Terrace door"]
    z = next(x for x in c.thermal_zones_payload() if x["zone_id"] == "z1")
    assert z["window_open"] and z["windows_open"] == ["Terrace door"] and len(z["window_sensors"]) == 2
    st["binary_sensor.b"] = _State("off")
    assert not c.open_windows(c.zone_windows["z1"])


def test_v2140_simple_appliance_short_run_does_not_trigger_protection(coordinator):
    from custom_components.power_controller.const import DeviceType, PhasePair
    c = coordinator
    st = {}
    old_get = c.hass.states.get
    c.hass.states = type("S", (), {"get": staticmethod(lambda e: st.get(e) or old_get(e))})()
    c.register_subentry(_Entry("CM", "Kaffetrakter", {
        "entry_type": "device", "device_type": DeviceType.SIMPLE_APPLIANCE, "phase_pair": PhasePair.L1_L3,
        "nominal_power_kw": 2.0, "simple_run_kwh": 0.2, "simple_runs_per_day": 3,
        "power_sensor": "sensor.cm_power"}))
    assert c.committed["CM"] is False                                  # read only
    # a smart plug is always ON: only the measured power says whether it is in use
    c.device_entries["CM"].data["simple_state_entity"] = "switch.cm_plug"
    st["switch.cm_plug"] = _State("on")
    st["sensor.cm_power"] = _State(2, {"unit_of_measurement": "W"})
    assert not c.simple_status("CM", NOW)["running"]
    st["sensor.cm_power"] = _State("unavailable")
    assert c.simple_status("CM", NOW)["running"]                     # no power reading: the entity decides
    st["sensor.cm_power"] = _State(5, {"unit_of_measurement": "W"})
    s0 = c.simple_status("CM", NOW)
    assert not s0["running"] and s0["duration_h"] == pytest.approx(0.1) and s0["short"] and s0["daily_kwh"] == pytest.approx(0.6)
    st["sensor.cm_power"] = _State(1950, {"unit_of_measurement": "W"})
    c._update_simple_appliances(NOW - timedelta(minutes=2))            # started 2 min ago
    s1 = c.simple_status("CM", NOW)
    assert s1["running"] and s1["remaining_h"] == pytest.approx(0.1 - 2 / 60, abs=1e-3)
    # 1.95 kW for 4 more minutes is ~0.13 kWh, not 1.95 kW x 40 min = 1.3 kWh
    corr = c.short_run_correction_kw(NOW)
    rest = 1.95 * (0.1 - 2 / 60)
    assert corr == pytest.approx(1.95 - rest / (40 / 60), abs=0.01)
    a = c.device_attributes("CM")
    assert a["running"] and a["remaining_min"] == 4 and a["entities"]["committed"] is None
    spec = c._device_spec("CM", {})
    assert spec["committed"] is False and spec["daily_kwh"] == pytest.approx(0.6) and spec["running_rest_kwh"] > 0


def test_v2140_simple_appliance_forecast_in_plan(base_timestamp):
    from custom_components.power_controller.const import DeviceType, PhasePair
    from custom_components.power_controller.planner import EnergyPlanner
    dev = {"entry_id": "cm", "device_type": DeviceType.SIMPLE_APPLIANCE, "phase_pair": PhasePair.L1_L3,
           "nominal_power_kw": 2.0, "committed": False, "daily_kwh": 0.6, "running_rest_kwh": 0.1,
           "occupied_mask_72h": ([False] * 6 + [True] * 18) * 3}
    p = EnergyPlanner()
    plan = p.optimize_72h(now=base_timestamp, mode="Home", prices_72h=[1.0] * 72, outdoor_temps_72h=[5.0] * 72,
                          baseload_72h=[0.3] * 72, tariff_limit_kw=10.0, phase_limit_a=63.0, devices=[dev])
    assert "cm" in p.last_result.forecast_only
    assert plan["cm"][0] == pytest.approx(0.1)                       # rest of the run now
    assert plan["cm"][6] == pytest.approx(0.6 / 18, abs=1e-3)        # spread over awake hours
    assert sum(plan["cm"][24:48]) == pytest.approx(0.6, abs=0.01)


def test_v2140_status_text_from_coordinator(coordinator):
    c = coordinator
    lines = c.status_lines(NOW)
    ev = [x for x in lines if x["text"].startswith("Elbillader")]
    assert ev and "kopla til" in ev[0]["text"]        # fixture: plugged in, charging planned later
    assert c.planned_next_start("EV", NOW) == c.plan_start + timedelta(hours=12)


def test_v2140_own_schedule_wins_and_is_saved(coordinator):
    import asyncio
    c = coordinator

    async def _changed(**_k):
        return None
    c.async_settings_changed = _changed
    res = asyncio.run(c.async_schedule_action("save", {"name": "Stue", "devices": ["HP", "EV"],
                                                       "days": {d: [[18 * 60, 20 * 60]] for d in
                                                                ("mon", "tue", "wed", "thu", "fri", "sat", "sun")}}))
    sid = res["new_id"]
    sch = next(s for s in res["schedules"] if s["id"] == sid)
    assert sch["devices"] == ["HP"]                       # EV chargers do not use schedules
    assert next(x for x in res["devices"] if x["entry_id"] == "HP")["source"] == "own"
    spec = c._device_spec("HP", {})
    start = c.occ_start
    expect = [(start + timedelta(hours=t)).hour in (18, 19) for t in range(72)]
    comfort = 21.5
    assert [t >= comfort - 1e-6 for t in spec["target_temps_72h"]] == expect
    assert c._collect_store_data()["settings"]["schedules"]["assignments"] == {"HP": sid}
    asyncio.run(c.async_schedule_action("assign", {"device_id": "HP", "schedule_id": None}))
    assert c.schedules.for_device("HP") is None
    with pytest.raises(ValueError):
        asyncio.run(c.async_schedule_action("delete", {"id": "missing"}))
    assert "schedules" in json.loads(json.dumps(c.overview_payload(), default=str))


def test_v2141_ev_start_charge_control_first_and_retries(coordinator):
    """Charger that rejects a current before a session (as the owner's): Charge Control is switched
    on, PC waits for the session, then sends the current again; no false 'not accepted' alarm; retries
    and a clear notification when the charger does not start."""
    import asyncio
    from custom_components.power_controller.const import DeviceAllocation, DistStatus

    calls = []

    class Services:
        def has_service(self, d, s):
            return True

        async def async_call(self, d, s, data, blocking=False, return_response=False, context=None):
            calls.append((d, s, data, blocking))
            if s == "set_charge_rate" and st["sensor.status"].state != "Charging":
                raise RuntimeError("Rejected: no transaction")          # the charger's answer

    class _St:
        def __init__(self, s): self.state, self.attributes = s, {}
    c = coordinator
    st = {"switch.charge": _St("off"), "sensor.tx": _St("unknown"), "sensor.status": _St("Preparing")}
    old_get = c.hass.states.get
    c.hass.states = type("S", (), {"get": staticmethod(lambda e: st.get(e) or old_get(e))})()
    c.hass.services = Services()
    c.hass.async_create_task = lambda co: co.close()
    c.schedule_save = lambda: None
    c.device_entries["EV"].data.update(ev_charge_switch="switch.charge", ev_transaction_sensor="sensor.tx",
                                       ev_status_sensor="sensor.status", ev_min_current_a=6, nominal_current_a=32)
    c.allocations["EV"] = DeviceAllocation("EV", 4.6, 20.0, DistStatus.PRIORITIZED)
    c.phase_currents = {"L1": 3.0, "L2": 3.0, "L3": 3.0}
    limits = {"L1": 32.0, "L2": 32.0, "L3": 32.0}
    d = c.device_cfg("EV")
    run = lambda t: asyncio.run(c._actuate_ev_charger(t, "EV", d, limits, 10.0))  # noqa: E731

    run(NOW)                                                    # start
    # 2.23.0: the current (TxDefaultProfile) is tried first – refused here – then Charge Control
    assert [x[1] for x in calls] == ["set_charge_rate", "turn_on"]
    assert calls[1][2] == {"entity_id": "switch.charge"} and calls[1][3] is True
    assert "EV" not in c._ocpp_rejected                         # an expected rejection is no alarm
    calls.clear()
    run(NOW + timedelta(seconds=20))                            # still Preparing: just wait
    assert calls == []
    run(NOW + timedelta(seconds=70))                            # no session after 60 s: try again, no pre-limit
    assert [x[1] for x in calls] == ["turn_on"]
    calls.clear()
    st["sensor.status"], st["sensor.tx"] = _St("Charging"), _St("812")   # the session started
    run(NOW + timedelta(seconds=90))
    assert len(calls) == 1 and "custom_profile" in calls[0][2]
    assert __import__("json").loads(calls[0][2]["custom_profile"])["chargingProfilePurpose"] == "TxDefaultProfile"
    assert "EV" not in c._ocpp_rejected and "EV" not in c._ev_start

    # a car that never starts: 3 tries, then a notification and the normal pause
    st["sensor.status"], st["sensor.tx"] = _St("Preparing"), _St("unknown")
    c._last_switch_ts.pop("EV", None)
    calls.clear()
    t = NOW + timedelta(hours=1)
    for k in range(4):
        run(t + timedelta(seconds=61 * k))
    assert [x[1] for x in calls].count("turn_on") == 3
    assert [x[1] for x in calls].count("set_charge_rate") == 1     # once, before the first try
    assert "EV" not in c._ocpp_rejected
    assert "EV" in c._ev_start_failed and f"ev_start_failed:EV" in c._notification_conditions(t + timedelta(minutes=4))
    calls.clear()
    run(t + timedelta(minutes=5))                                    # restart pause (10 min) applies now
    assert calls == []


def test_v2143_stale_transaction_does_not_hide_charge_control_off(coordinator):
    """Owner's report: Charge Control off for hours, PC kept sending '12 A' because the OCPP
    integration still showed the last transaction id (and SuspendedEVSE). Charge Control off now
    means no session: PC switches it on instead of sending a current."""
    import asyncio
    from custom_components.power_controller.const import DeviceAllocation, DistStatus

    calls = []

    class Services:
        def has_service(self, d, s):
            return True

        async def async_call(self, d, s, data, blocking=False, return_response=False, context=None):
            calls.append((d, s, data))

    class _St:
        def __init__(self, s): self.state, self.attributes = s, {}
    c = coordinator
    st = {"switch.charge": _St("off"), "sensor.tx": _St("812"), "sensor.status": _St("SuspendedEVSE")}
    old_get = c.hass.states.get
    c.hass.states = type("S", (), {"get": staticmethod(lambda e: st.get(e) or old_get(e))})()
    c.hass.services = Services()
    c.hass.async_create_task = lambda co: co.close()
    c.schedule_save = lambda: None
    c.device_entries["EV"].data.update(ev_charge_switch="switch.charge", ev_transaction_sensor="sensor.tx",
                                       ev_status_sensor="sensor.status", ev_min_current_a=6, nominal_current_a=32)
    c.allocations["EV"] = DeviceAllocation("EV", 4.6, 20.0, DistStatus.PRIORITIZED)
    c.priority_now["EV"] = True
    c.phase_currents = {"L1": 3.0, "L2": 3.0, "L3": 3.0}
    d = c.device_cfg("EV")
    assert c.ev_session_active(d) is False
    asyncio.run(c._actuate_ev_charger(NOW, "EV", d, {"L1": 32.0, "L2": 32.0, "L3": 32.0}, 10.0))
    assert ("switch", "turn_on", {"entity_id": "switch.charge"}) in calls
    assert not any("transactionId" in x[2].get("custom_profile", "") for x in calls)   # not on the old transaction
    # energy really flowing with the switch showing off still counts as a session
    st["sensor.status"] = _St("Charging")
    assert c.ev_session_active(d) is True
    # Charge Control on + transaction = session (unchanged)
    st["switch.charge"], st["sensor.status"] = _St("on"), _St("SuspendedEVSE")
    assert c.ev_session_active(d) is True


def test_v2144_only_tx_default_profiles_are_sent(coordinator):
    """Owner's rule: never the charger's Maximum Current (limit_amps = ChargePointMaxProfile).
    2.23.0: every current is a TxDefaultProfile with the same profile id (a TxProfile at 0 A ended
    the session on the owner's Wallbox)."""
    import asyncio
    from custom_components.power_controller.const import DeviceAllocation, DistStatus

    calls = []

    class Services:
        def has_service(self, d, s):
            return True

        async def async_call(self, d, s, data, blocking=False, return_response=False, context=None):
            calls.append((d, s, data))

    class _St:
        def __init__(self, s): self.state, self.attributes = s, {}
    c = coordinator
    st = {"switch.charge": _St("off"), "sensor.tx": _St("unknown"), "sensor.status": _St("Preparing")}
    old_get = c.hass.states.get
    c.hass.states = type("S", (), {"get": staticmethod(lambda e: st.get(e) or old_get(e))})()
    c.hass.services = Services()
    c.hass.async_create_task = lambda co: co.close()
    c.schedule_save = lambda: None
    c.device_entries["EV"].data.update(ev_charge_switch="switch.charge", ev_transaction_sensor="sensor.tx",
                                       ev_status_sensor="sensor.status", ev_min_current_a=6, nominal_current_a=32)
    c.allocations["EV"] = DeviceAllocation("EV", 4.6, 20.0, DistStatus.PRIORITIZED)
    c.priority_now["EV"] = True
    c.phase_currents = {"L1": 3.0, "L2": 3.0, "L3": 3.0}
    d = c.device_cfg("EV")
    run = lambda t: asyncio.run(c._actuate_ev_charger(t, "EV", d, {"L1": 32.0, "L2": 32.0, "L3": 32.0}, 10.0))  # noqa: E731
    run(NOW)
    st["switch.charge"], st["sensor.status"] = _St("on"), _St("Charging")     # session, no transaction id yet
    run(NOW + timedelta(seconds=10))
    st["sensor.tx"] = _St("812")
    run(NOW + timedelta(seconds=20))
    for k in range(3):                                                         # later changes
        c.allocations["EV"] = DeviceAllocation("EV", 2.0 + k, 9.0 + 4 * k, DistStatus.PRIORITIZED)
        run(NOW + timedelta(minutes=10 * (k + 1)))
    c.allocations["EV"] = DeviceAllocation("EV", 0.0, 0.0, DistStatus.PRIORITIZED)   # stop: charging done
    c.plans_15m["EV"] = []
    c.ev_energy_needed_kwh = lambda eid, d: 0.0                                       # target reached (2.23.2)
    run(NOW + timedelta(hours=1))
    rates = [x[2] for x in calls if x[1] == "set_charge_rate"]
    assert rates and all("limit_amps" not in r and "limit_watts" not in r for r in rates)
    profs = [__import__("json").loads(r["custom_profile"]) for r in rates]
    assert all(p["chargingProfilePurpose"] == "TxDefaultProfile" and p["chargingProfileId"] == 1
               and "transactionId" not in p for p in profs)
    assert profs[-1]["chargingSchedule"]["chargingSchedulePeriod"][0]["limit"] == 0      # stop: 0 A, then off
    assert calls[-1] == ("switch", "turn_off", {"entity_id": "switch.charge"})
    assert not any(x[0] == "number" for x in calls)                            # never a number entity


def test_v2145_rejected_setpoint_is_reported_with_the_reason(coordinator):
    import asyncio
    from custom_components.power_controller.const import DeviceType
    from datetime import timedelta

    c = coordinator
    now = c._started_at + timedelta(hours=2) if getattr(c, "_started_at", None) else None

    class Services:
        def has_service(self, d, s):
            return True

        async def async_call(self, d, s, data, blocking=False, return_response=False, context=None):
            raise ValueError("Provided temperature 19.0 is not valid. Accepted range is 5 to 18")

    class _St:
        def __init__(self): self.state, self.attributes = "heat", {"temperature": 18.0}
    old_get = c.hass.states.get
    c.hass.states = type("S", (), {"get": staticmethod(lambda e: _St() if e == "climate.bed" else old_get(e))})()
    c.hass.services = Services()
    eid = next(e for e, en in c.device_entries.items() if en.data.get("device_type") == DeviceType.CLIMATE_HEATING)
    c.device_entries[eid].data["target_entity"] = "climate.bed"
    c.committed[eid] = True
    from datetime import datetime, timezone
    t = now or datetime(2026, 11, 29, 21, 0, tzinfo=timezone.utc)
    asyncio.run(c._set_climate(t, eid, "climate.bed", 19.0, force=True))
    assert eid in c._climate_error and "Accepted range" in c._climate_error[eid]
    cond = c._notification_conditions(t)
    msg = cond[f"setpoint_ignored:{eid}"]["message"]
    assert "rejected the setpoint" in msg and "climate.bed" in msg


def test_v2145_bedroom_spec_carries_its_sleeping_hours(coordinator):
    """The planner learns per hour whether the bedroom sleeps (no cheap pre-heat then) – from the
    house's occupancy plus the bedroom's own selector, also with an own schedule."""
    import asyncio
    c = coordinator
    c.schedule_save = lambda: None

    async def _changed(**_k):
        return None
    c.async_settings_changed = _changed
    c.device_entries["HP"].data["room_type"] = "bedroom"
    c.occ_hour_states = [{"sleep"}] * 3 + [{"home_awake"}] * 69
    c.occupancy_selected = None
    spec = c._device_spec("HP", {})
    assert spec["sleep_72h"][:4] == [True, True, True, False]
    c.occ_hour_states = [{"home_awake"}] * 72
    c.occupancy_selected = "home_awake"
    asyncio.run(c.async_set_bedroom_state("HP", "sleeping"))       # sleeps while the house is awake
    assert c._device_spec("HP", {})["sleep_72h"][:3] == [True, True, False]   # selector covers the next 2 h
    c.device_entries["HP"].data["room_type"] = "living_room"
    assert c._device_spec("HP", {})["sleep_72h"] is None


def test_v2150_bedroom_own_schedule_decides_the_wake_up(coordinator):
    """2.15.0 (owner): a bedroom with its own schedule wakes up when its comfort block starts, not
    at the house's wake-up time; its own Sleeping selector still holds the heating back."""
    import asyncio
    from custom_components.power_controller.schedules import Schedule
    c = coordinator
    c.schedule_save = lambda: None

    async def _changed(**_k):
        return None
    c.async_settings_changed = _changed
    c.device_entries["HP"].data["room_type"] = "bedroom"
    c.occ_hour_states = [{"sleep"}] * 3 + [{"home_awake"}] * 69
    c.occupancy_selected = None
    s = Schedule(name="all day", days={k: [[0, 1440]] for k in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")})
    c.schedules.schedules[s.id] = s
    c.schedules.assign("HP", s.id)
    spec = c._device_spec("HP", {})
    eco, tg = spec["eco_temp"], spec["target_temps_72h"]
    assert all(t > eco for t in tg[:4]) and not any(spec["sleep_72h"][:4])     # the schedule decides
    c.occ_hour_states = [{"home_awake"}] * 72
    c.occupancy_selected = "home_awake"
    asyncio.run(c.async_set_bedroom_state("HP", "sleeping"))                   # someone still sleeps there
    spec = c._device_spec("HP", {})
    assert spec["target_temps_72h"][:3] == [eco, eco, spec["target_temps_72h"][2]] and spec["target_temps_72h"][2] > eco


def test_v2145_ev_pause_keeps_charge_control_on_until_done(coordinator):
    """Owner: a pause between charging slots is 0 A on the session – Charge Control stays on (the
    session energy keeps counting). Charge Control goes off only when no more charging is planned."""
    import asyncio
    import json
    from custom_components.power_controller.const import DeviceAllocation, DistStatus

    calls = []

    class Services:
        def has_service(self, d, s):
            return True

        async def async_call(self, d, s, data, blocking=False, return_response=False, context=None):
            calls.append((d, s, data))

    class _St:
        def __init__(self, s): self.state, self.attributes = s, {}
    c = coordinator
    st = {"switch.charge": _St("on"), "sensor.tx": _St("812"), "sensor.status": _St("Charging")}
    old_get = c.hass.states.get
    c.hass.states = type("S", (), {"get": staticmethod(lambda e: st.get(e) or old_get(e))})()
    c.hass.services = Services()
    c.hass.async_create_task = lambda co: co.close()
    c.schedule_save = lambda: None
    c.device_entries["EV"].data.update(ev_charge_switch="switch.charge", ev_transaction_sensor="sensor.tx",
                                       ev_status_sensor="sensor.status", ev_min_current_a=6, nominal_current_a=32)
    c.plan_start, c.plan_spp = NOW, 4
    c.plans_15m["EV"] = [0.0] * 8 + [7.0] * 8 + [0.0] * 272               # charging again in 2 h
    c.allocations["EV"] = DeviceAllocation("EV", 0.0, 0.0, DistStatus.HOLD)
    c._last_ev_target_a["EV"] = 16
    c._last_switch_ts.pop("EV", None)
    d = c.device_cfg("EV")
    run = lambda t: asyncio.run(c._actuate_ev_charger(t, "EV", d, {"L1": 32.0, "L2": 32.0, "L3": 32.0}, 10.0))  # noqa: E731
    run(NOW)
    assert len(calls) == 1 and calls[0][1] == "set_charge_rate"
    assert json.loads(calls[0][2]["custom_profile"])["chargingSchedule"]["chargingSchedulePeriod"][0]["limit"] == 0
    assert "pause" in c._ev_last_action["EV"]
    st["sensor.status"] = _St("SuspendedEVSE")
    calls.clear()
    run(NOW + timedelta(minutes=30))                                       # still paused: nothing more
    assert calls == []
    # the plan is done (no more charging, target reached): 0 A already, Charge Control off
    c.plans_15m["EV"] = [0.0] * 288
    c.ev_energy_needed_kwh = lambda eid, d: 0.0
    run(NOW + timedelta(minutes=45))
    assert calls == [("switch", "turn_off", {"entity_id": "switch.charge"})]


def test_v2145_occupancy_change_skips_command_patience(coordinator):
    """Owner: house set to sleep -> the heat pump goes 26 -> 21 at once, not after the 30 min wait."""
    import asyncio
    c = coordinator
    c.schedule_save = lambda: None
    c.device_entries["HP"].data["enable_pi_governor"] = True
    c._started_at = NOW - timedelta(hours=2)
    c._last_switch_ts["HP"] = NOW - timedelta(minutes=5)
    assert c.command_interval_s("HP", NOW) == 1800.0

    async def _noop(*_a, **_k):
        return None
    c.async_run_price_update = _noop
    c.async_run_planner = _noop
    c.async_request_refresh = _noop
    asyncio.run(c.async_set_occupancy("sleep"))
    assert c.command_interval_s("HP", NOW) == 0.0                         # first command after the change
    c._last_switch_ts["HP"] = c._user_change_ts + timedelta(seconds=10)  # that command went out
    assert c.command_interval_s("HP", NOW) == 1800.0


def test_v2150_transaction_id_remembered_while_the_session_runs(coordinator):
    """Owner's screenshot: charging at 13 A, Charge Control on, transaction id 0 -> 'waiting for the
    transaction id'. The last valid id of this plug-in is used while the session runs."""
    import asyncio
    import json
    from custom_components.power_controller.const import DeviceAllocation, DistStatus

    calls = []
    reject = {"on": False}

    class Services:
        def has_service(self, d, s):
            return True

        async def async_call(self, d, s, data, blocking=False, return_response=False, context=None):
            calls.append((d, s, data))
            if reject["on"] and s == "set_charge_rate":
                raise RuntimeError("Rejected: unknown transaction")

    class _St:
        def __init__(self, s): self.state, self.attributes = s, {}
    c = coordinator
    st = {"switch.charge": _St("on"), "sensor.tx": _St("812"), "sensor.status": _St("Charging")}
    old_get = c.hass.states.get
    c.hass.states = type("S", (), {"get": staticmethod(lambda e: st.get(e) or old_get(e))})()
    c.hass.services = Services()
    c.hass.async_create_task = lambda co: co.close()
    c.schedule_save = lambda: None
    c.device_entries["EV"].data.update(ev_charge_switch="switch.charge", ev_transaction_sensor="sensor.tx",
                                       ev_status_sensor="sensor.status", ev_min_current_a=6, nominal_current_a=32)
    d = c.device_cfg("EV")
    assert c.ev_transaction_id(d, "EV") == 812                      # seen once -> remembered
    st["sensor.tx"] = _St("0")                                       # the OCPP integration lost it
    assert c.ev_transaction_id(d) is None and c.ev_transaction_id(d, "EV") == 812
    assert c._collect_store_data()["runtime"]["ev_tx_cache"]["EV"] == 812   # survives an HA restart
    c.allocations["EV"] = DeviceAllocation("EV", 3.0, 13.0, DistStatus.PRIORITIZED)
    c.phase_currents = {"L1": 3.0, "L2": 3.0, "L3": 3.0}
    c._last_ev_cmd_kind.pop("EV", None)                              # as after a restart
    asyncio.run(c._actuate_ev_charger(NOW, "EV", d, {"L1": 32.0, "L2": 32.0, "L3": 32.0}, 10.0))
    # 2.23.0: the current does not need the id any more – sent while the sensor shows 0
    assert json.loads(calls[-1][2]["custom_profile"])["chargingProfilePurpose"] == "TxDefaultProfile"
    assert c.ev_session_active(d)
    # a new session: new id; the session ends (Available) -> forgotten
    reject["on"] = False
    st["sensor.tx"] = _St("900")
    assert c.ev_transaction_id(d, "EV") == 900
    st["sensor.tx"], st["sensor.status"] = _St("0"), _St("Available")
    assert c.ev_transaction_id(d, "EV") is None and "EV" not in c.ev_tx_cache


def test_v2150_temperature_setting_change_replans_soon(coordinator):
    from datetime import timedelta
    c = coordinator
    vals = {"input_number.comfort": "21.0"}

    class _St:
        def __init__(self, s): self.state, self.attributes, self.last_updated = s, {}, NOW
    old_get = c.hass.states.get
    c.hass.states = type("S", (), {"get": staticmethod(lambda e: _St(vals[e]) if e in vals else old_get(e))})()
    c.device_entries["HP"].data["comfort_temp_entity"] = "input_number.comfort"
    started = []
    c.hass.async_create_task = lambda co: (started.append(co), co.close())
    c._watch_temperature_settings(NOW)                               # baseline
    vals["input_number.comfort"] = "22.0"
    c._watch_temperature_settings(NOW + timedelta(seconds=10))       # changed: wait until it settles
    c._watch_temperature_settings(NOW + timedelta(seconds=20))
    assert started == []
    c._watch_temperature_settings(NOW + timedelta(seconds=30))       # stable for 15 s -> replan
    assert len(started) == 1
    c._watch_temperature_settings(NOW + timedelta(seconds=40))
    assert len(started) == 1


def test_v2150_cold_comfort_start_moves_the_warmup_earlier(coordinator):
    from datetime import timedelta
    c = coordinator
    c.schedule_save = lambda: None
    vals = {"input_number.comfort": "22.0", "sensor.room": "20.6"}

    class _St:
        def __init__(self, s): self.state, self.attributes, self.last_updated, self.last_reported = s, {}, NOW, NOW
    old_get = c.hass.states.get
    c.hass.states = type("S", (), {"get": staticmethod(lambda e: _St(vals[e]) if e in vals else old_get(e))})()
    c.device_entries["HP"].data.update(comfort_temp_entity="input_number.comfort", room_temp_sensor="sensor.room")
    c.committed["HP"] = True
    c.warning_active = False
    start = NOW.replace(minute=0, second=0, microsecond=0)
    c._comfort_series["HP"] = (start, [False] * 6 + [True] * 66)           # comfort from start + 6 h
    zid = c.device_cfg("HP").get("zone_id") or "default_zone"
    c._learn_warmup(start + timedelta(hours=6, minutes=2))
    assert c.warmup_margin.get(zid) == 30                                   # 1.4 °C short: 2 steps
    c._learn_warmup(start + timedelta(hours=6, minutes=5))                  # same start: once only
    assert c.warmup_margin[zid] == 30
    spec = c._device_spec("HP", {})
    assert spec["comfort_lead_min"] >= 30


def test_v2150_temperature_correction_and_reset_at_sleep(coordinator):
    """± correction: added to comfort and eco (which stay as set), max ±2.5 °C, reset when the house
    goes to sleep (living room) or the bedroom itself goes to sleep."""
    import asyncio
    c = coordinator
    c.schedule_save = lambda: None

    async def _changed(**_k):
        return None
    c.async_settings_changed = _changed
    started = []
    c.hass.async_create_task = lambda co: (started.append(co), co.close())
    c.occ_hour_states = [{"home_awake"}] * 72
    c.occupancy_selected = "home_awake"
    base = c._device_spec("HP", {})["target_temps_72h"][0]
    asyncio.run(c.async_set_temp_offset("HP", 1.2))                     # rounded to 0.5 steps
    assert c.temp_offset["HP"] == 1.0
    assert c._device_spec("HP", {})["target_temps_72h"][0] == base + 1.0
    asyncio.run(c.async_set_temp_offset("HP", 9))
    assert c.temp_offset["HP"] == 2.5
    a = c.device_attributes("HP")
    assert a["temp_offset"] == 2.5 and a["entities"]["temp_offset"]
    assert c._collect_store_data()["runtime"]["temp_offset"]["HP"] == 2.5
    c._reset_offsets_at_sleep()                                          # awake: kept
    assert c.temp_offset["HP"] == 2.5
    c.occupancy_selected = "sleep"
    c._reset_offsets_at_sleep()                                          # the house goes to sleep
    assert "HP" not in c.temp_offset and started


def test_v2150_notification_receivers_from_the_panel(coordinator):
    import asyncio
    c = coordinator
    c.schedule_save = lambda: None

    class Sv:
        def has_service(self, d, s):
            return d == "notify" and s in ("mobile_app_a", "mobile_app_b")

        def async_services(self):
            return {"notify": {"mobile_app_a": 1, "mobile_app_b": 1, "send_message": 1}}
    c.hass.services = Sv()
    res = asyncio.run(c.async_notify_action("add", {"service": "mobile_app_a"}))
    assert res["receivers"] == [{"service": "notify.mobile_app_a", "errors_only": False}]
    assert res["available"] == ["notify.mobile_app_a", "notify.mobile_app_b"]
    asyncio.run(c.async_notify_action("add", {"service": "notify.mobile_app_b"}))
    asyncio.run(c.async_notify_action("errors_only", {"service": "notify.mobile_app_b", "value": True}))
    assert c.notifier.receivers()[1]["errors_only"] is True
    assert c._collect_store_data()["settings"]["notify_receivers"][1]["service"] == "notify.mobile_app_b"
    with pytest.raises(ValueError):
        asyncio.run(c.async_notify_action("add", {"service": "notify.unknown"}))
    asyncio.run(c.async_notify_action("remove", {"service": "notify.mobile_app_a"}))
    assert [r["service"] for r in c.notifier.receivers()] == ["notify.mobile_app_b"]
    # the capacity-step selector is shown under Grid tariff, not under Price
    groups = c._settings_entities()
    assert not any(e["key"] == "tariff" for g in groups if g["title"] == "Price" for e in g["entities"])
    assert any(g.get("section") == "tar" and g["title"] == "Capacity step" for g in groups)


def test_v2152_presence_input_text_sets_mode_and_occupancy(coordinator):
    import asyncio
    c = coordinator
    c.schedule_save = lambda: None
    calls = []

    async def _changed(**k):
        calls.append(k)
    c.async_settings_changed = _changed
    c.async_update_listeners = lambda: None
    tasks = []
    c.hass.async_create_task = lambda co: tasks.append(co)
    c.hub_entry.data["presence_entity"] = "input_text.presence"
    states = {"input_text.presence": _State("home")}
    old_get = c.hass.states.get
    c.hass.states.get = lambda e: states.get(e) or old_get(e)

    asyncio.run(c.async_presence_action("set_states", {"selector": "mode", "option": "Away", "states": ["away"]}))
    asyncio.run(c.async_presence_action("set_states", {"selector": "occupancy", "option": "away_work", "states": ["away"]}))
    asyncio.run(c.async_presence_action("set_states", {"selector": "occupancy", "option": "sleep", "states": ["sleep"]}))
    assert not calls                                                   # Auto change off: nothing set

    ev = lambda old, new: types.SimpleNamespace(data={"old_state": _State(old), "new_state": _State(new)})  # noqa: E731
    c._handle_presence_event(ev("home", "away"))
    assert not tasks and c.mode.value == "Home" and c.presence.seen[0] == "away"

    states["input_text.presence"] = _State("sleep")
    p = asyncio.run(c.async_presence_action("auto", {"value": True}))  # on: the current text applies at once
    assert c.occupancy_selected == "sleep" and calls[-1] == {"immediate": True}
    assert p["auto"] and p["matches"] == {"occupancy": "sleep"} and p["last"]["changed"] == {"occupancy": "sleep"}

    c._handle_presence_event(ev("sleep", "Away "))
    asyncio.run(tasks.pop())
    assert c.mode.value == "Away" and c.occupancy_selected == "away_work"
    n = len(calls)
    c._handle_presence_event(ev("Away ", "Away "))                     # attribute change only
    assert not tasks and len(calls) == n
    assert c._collect_store_data()["settings"]["presence"]["auto"] is True
    assert c.overview_payload()["presence"]["entity"] == "input_text.presence"


def test_v2160_price_lists_and_target_on_the_card(coordinator):
    import asyncio
    c = coordinator

    async def _changed(**_k):
        return None
    c.async_settings_changed = _changed
    res = asyncio.run(c.async_price_list_action("add", {"valid_from": "2027-01-01", "name": "Prices 2027"}))
    nid = res["new_id"]
    res = asyncio.run(c.async_price_list_action("save", {"list_id": nid, "data": {"norgespris_nok": 0.5}}))
    assert [x["name"] for x in res["lists"]] == ["Prices", "Prices 2027"] and res["active_id"] != nid
    with pytest.raises(ValueError):
        asyncio.run(c.async_price_list_action("save", {"list_id": nid, "data": {"valid_from": "nope"}}))
    stored = c._collect_store_data()["settings"]
    assert stored["price_lists"][1]["norgespris_nok"] == 0.5
    c._restore_settings(stored)
    assert len(c.price_engine.price_lists.lists) == 2
    c.plan_result.targets["HP"] = [21.0] * 72
    a = c.device_attributes("HP")
    assert a["target_24h"] and a["target_24h"][0] == 21.0
    assert "price_lists" in json.loads(json.dumps(c.overview_payload(), default=str))


def test_v2172_status_text_names_in_nynorsk(coordinator):
    c = coordinator
    c.device_entries["EV"].title = "EV charger"
    assert any(x["text"].startswith("Elbillader er kopla til") for x in c.status_lines(NOW))
    c.device_entries["EV"].data["status_name"] = "Tesla-laderen"           # own name wins
    assert any(x["text"].startswith("Tesla-laderen er kopla til") for x in c.status_lines(NOW))


def test_v2172_supplier_markup_kept_from_a_2170_store_and_fee_in_month_cost(coordinator):
    c = coordinator
    stored = c._collect_store_data()["settings"]
    old = {k: v for k, v in stored.items() if k != "supplier_lists"}
    old["supplier_markup_nok"] = 0.07
    c._restore_settings(old)                                 # 2.17.0/2.17.1 store: no supplier lists yet
    assert c.price_engine.supplier_markup_nok == pytest.approx(0.07)
    assert len(c.price_engine.supplier_lists.lists) == 1
    c.price_engine.supplier_monthly_fee_nok = 40.0
    c.price_engine.monthly_cost_nok = 100.0
    snap = c._build_state_snapshot()
    assert snap["monthly_cost_nok"] == pytest.approx(150.0) and snap["supplier_fee_nok"] == pytest.approx(50.0)


def test_v2172_prices_tab_sections_and_supplier_agreements(coordinator):
    import asyncio
    c = coordinator

    async def _changed(**_k):
        return None
    c.async_settings_changed = _changed
    groups = {g["title"]: g for g in c._settings_entities()}
    assert groups["Price model"]["section"] == "price" and groups["Norgespris vs. spot comparison"]["section"] == "price"
    assert groups["Capacity step"]["section"] == "tar" and "section" not in groups["House"]
    res = asyncio.run(c.async_price_list_action("add", {"kind": "supplier", "valid_from": "2027-03-01"}))
    assert res["kind"] == "supplier" and res["lists"][1]["name"] == "Supplier agreement from 2027-03-01"
    asyncio.run(c.async_price_list_action("save", {"kind": "supplier", "list_id": res["new_id"],
                                                   "data": {"supplier_markup_nok": 0.03, "supplier_monthly_fee_nok": 29}}))
    pe = c.price_engine
    from datetime import date as _d
    assert pe.supplier_list(_d(2027, 3, 2)).supplier_monthly_fee_nok == 29 and len(pe.price_lists.lists) == 1
    stored = c._collect_store_data()["settings"]
    c._restore_settings(stored)
    assert len(c.price_engine.supplier_lists.lists) == 2
    assert c.overview_payload()["supplier_lists"]["kind"] == "supplier"


def test_v2172_shadow_hour_uses_the_plan_from_the_hours_start(coordinator):
    c = coordinator
    h = NOW.replace(minute=0, second=0, microsecond=0)
    c.shadow_plan_start = h - timedelta(hours=1)               # solved at (h-1):59
    c.shadow_plans = {"HP": [9.0, 1.5, 2.0]}
    c._take_shadow_hour_plan(h)                                # hour h starts
    assert c._shadow_hour_plan == {"HP": 1.5}
    c.shadow_plan_start = h                                    # a later plan (h:59) knows the real heat …
    c.shadow_plans = {"HP": [0.0, 0.0]}
    assert c._shadow_hour_plan == {"HP": 1.5} and c._shadow_hour_ts == h   # … but is not used for hour h


def test_v2173_shadow_on_but_no_hour_booked_is_not_shown_as_off(coordinator):
    c = coordinator
    c.shadow.reset()                                           # e.g. restarted once by the 2.17.2 update
    assert c.shadow.enabled and not c.shadow.month
    sh = c.overview_payload()["shadow"]
    assert sh and sh["waiting"] is True


def test_v2180_heater_mode_fan_watch(coordinator):
    import asyncio
    c = coordinator
    calls = []

    async def _call(domain, service, data, **_k):
        calls.append((service, data.get("hvac_mode") or data.get("fan_mode")))
        return True
    c._safe_call = _call
    states = {"climate.heat_pump": _State("heat", {"hvac_modes": ["off", "heat"], "fan_modes": ["auto", "low", "silent"],
                                                    "fan_mode": "silent", "current_temperature": 21.0})}
    old_get = c.hass.states.get
    c.hass.states.get = lambda e: states.get(e) or old_get(e)
    c.committed["HP"] = True
    c.plan_result.targets["HP"] = [21.0] * 72
    c.control.climate_reset_hour = 3
    assert c.climate_mode_deviation("HP") == ["fan"] and c.zone_modes_off_normal("z1")   # learning paused
    t = NOW.replace(hour=12, minute=0)
    asyncio.run(c._async_watch_climate_modes(t))                      # room 20.6 vs 21.0: within 0.5 -> quiet is fine
    assert not calls
    states["sensor.room"] = _State(20.0, {"unit_of_measurement": "°C"})
    c.hass.states.get = lambda e: states.get(e) or old_get(e)
    asyncio.run(c._async_watch_climate_modes(t))                      # too cold – starts the 30 min
    asyncio.run(c._async_watch_climate_modes(t + timedelta(minutes=20)))
    assert not calls
    asyncio.run(c._async_watch_climate_modes(t + timedelta(minutes=31)))
    assert calls == [("set_fan_mode", "auto")]
    msg = c._notification_conditions(t + timedelta(minutes=32))["climate_restored:HP"]["message"]
    assert "fan Silent" in msg and "20.0 °C" in msg
    # nightly reset: mode off by hand -> heat again at 03:00, once
    calls.clear()
    states["climate.heat_pump"] = _State("off", {"hvac_modes": ["off", "heat"], "fan_modes": ["auto", "low"], "fan_mode": "auto"})
    night = (NOW + timedelta(days=1)).replace(hour=3, minute=5)
    asyncio.run(c._async_watch_climate_modes(night))
    asyncio.run(c._async_watch_climate_modes(night + timedelta(minutes=1)))
    assert calls == [("set_hvac_mode", "heat")]
    # "never change": an emptied field
    calls.clear()
    c.device_entries["HP"].data["control_hvac_mode"] = None
    c.device_entries["HP"].data["control_fan_mode"] = None
    assert c.climate_mode_deviation("HP") == []
    asyncio.run(c.async_restore_climate_modes("HP", "committed"))
    assert not calls


def test_v2190_step_advice_runs_and_can_be_accepted(coordinator):
    import asyncio
    c = coordinator

    async def _exec(fn, *a):
        return fn(*a)
    c.hass.async_add_executor_job = _exec

    async def _changed(**_k):
        return None
    c.async_settings_changed = _changed
    c.schedule_save = lambda: None
    c.price_engine.set_selected_tariff_kw(5.0)
    specs = [c._device_spec(e, {}) for e in c.device_entries]
    now = NOW.replace(hour=14, minute=0)
    prices = [1.0] * 72
    asyncio.run(c._async_step_advice(now, [0.0] * 72, specs, prices, dict(c.plans_72h)))
    adv = c.step_advice
    assert adv["verdict"] in ("worth_it", "comfort", "not_worth", "not_limiting") and adv["next_kw"] > 5
    assert c._step_advice_day == now.date().isoformat()
    assert c.overview_payload()["step_advice"]["next_kw"] == adv["next_kw"]
    adv["verdict"] = "worth_it"
    adv.setdefault("saving_rest_of_month_nok", 300.0); adv.setdefault("saving_avg_day_nok", 20.0)
    adv.setdefault("extra_cost_nok", 200.0)
    assert any(k.startswith("step_advice:") for k in c._notification_conditions(now))
    asyncio.run(c.async_step_advice_action("accept", adv["next_kw"]))
    assert c.price_engine.active_tariff_kw == adv["next_kw"] and c.step_advice["accepted_kw"] == adv["next_kw"]
    assert not any(k.startswith("step_advice:") for k in c._notification_conditions(now))
    rt = c._collect_store_data()["runtime"]
    assert rt["step_advice"]["accepted_kw"] == adv["next_kw"]


def test_v2200_report_and_benchmark_from_the_coordinator(coordinator):
    import asyncio
    c = coordinator

    async def _exec(fn, *a):
        return fn(*a)
    c.hass.async_add_executor_job = _exec
    c.energy_this_hour_kwh = 4.0
    c._hour_dev_kwh = {"HP": 1.5, "EV": 2.0}
    h = NOW.replace(minute=0, second=0, microsecond=0)
    c._record_consumption(h)
    rep = c.report_payload("day")
    b = rep["report"]["buckets"][-1]
    assert b["kwh"] == 4.0 and b["categories"]["Heating"] == 1.5 and b["categories"]["EV charging"] == 2.0
    assert rep["report"]["devices"]["HP"]["name"] == "Heat Pump"
    assert rep["benchmark"]["waiting"] and len(rep["benchmark"]["sources"]) >= 3
    # reference plan for the next hour, then book it
    specs = [c._device_spec(e, {}) for e in c.device_entries]
    asyncio.run(c._async_run_reference_planner(h - timedelta(hours=1), [0.0] * 72, specs))
    assert c.reference_plans and c.reference_plan_start == h - timedelta(hours=1)
    c._take_reference_hour_plan(h)
    assert c._ref_hour_ts == h and c._ref_hour_plan is not None
    c._book_reference_hour(h)
    bm = c.benchmark_payload()
    assert not bm.get("waiting") and bm["hours"] == 1 and "saving_nok" in bm and "extra_kwh" in bm
    stored = c._collect_store_data()
    assert stored["consumption"] and stored["reference"]["hours"] == 1


def test_v2201_arrival_departure_can_be_cleared_and_departure_comes_first(coordinator):
    import asyncio
    c = coordinator

    async def _changed(**_k):
        return None
    c.async_settings_changed = _changed
    c.arrival_time = NOW + timedelta(days=2)
    c.departure_time = NOW + timedelta(hours=5)
    asyncio.run(c.async_clear_time("arrival"))
    assert c.arrival_time is None and c.departure_time is not None
    asyncio.run(c.async_clear_time("both"))
    assert c.departure_time is None
    house = next(g for g in c._settings_entities() if g["title"] == "House")
    keys = [e["key"] for e in house["entities"]]
    assert keys.index("departure_time") < keys.index("arrival_time")


def test_v2210_device_dead_notification(coordinator):
    from custom_components.power_controller.const import DeviceType, PhasePair
    c = coordinator
    st = {}
    old_get = c.hass.states.get
    c.hass.states = type("S", (), {"get": staticmethod(lambda e: st.get(e) or old_get(e))})()
    c.register_subentry(_Entry("HX", "Stue", {
        "entry_type": "device", "device_type": DeviceType.CLIMATE_HEATING, "phase_pair": PhasePair.L1_L2,
        "nominal_power_kw": 1.0, "target_entity": "climate.stue", "room_temp_sensor": "sensor.stue_temp"}))
    c._started_at = NOW - timedelta(days=1)
    st["climate.stue"] = _State("heat", {"temperature": 21})
    st["sensor.stue_temp"] = _State(21.0, {"unit_of_measurement": "°C"})
    assert c.device_dead("HX", NOW) == []
    assert "device_dead:HX" not in c._notification_conditions(NOW)
    # a heater that only reports on change is fine however long it is quiet
    st["climate.stue"].last_updated = NOW - timedelta(hours=10)
    assert c.device_dead("HX", NOW) == []
    # unavailable for 10 min: not yet; for 40 min: warning (also for an uncommitted device)
    st["climate.stue"] = _State("unavailable")
    st["climate.stue"].last_updated = NOW - timedelta(minutes=10)
    assert c.device_dead("HX", NOW) == []
    st["climate.stue"].last_updated = NOW - timedelta(minutes=40)
    cond = c._notification_conditions(NOW)
    assert "device_dead:HX" in cond and "cannot control it" in cond["device_dead:HX"]["message"]
    assert "40 min" in cond["device_dead:HX"]["message"]
    # a room thermometer that has not reported for 4 h
    st["climate.stue"] = _State("heat", {"temperature": 21})
    st["sensor.stue_temp"].last_updated = NOW - timedelta(hours=4)
    dead = c.device_dead("HX", NOW)
    assert [d[0] for d in dead] == ["the room thermometer"] and not dead[0][2]
    msg = c._notification_conditions(NOW)["device_dead:HX"]["message"]
    assert "no new reading" in msg and "4.0 h" in msg and "last value" in msg


def test_v2211_zone_learning_guards(coordinator):
    import asyncio
    from custom_components.power_controller.const import DeviceType, PhasePair
    c = coordinator
    st = {}
    old_get = c.hass.states.get
    c.hass.states = type("S", (), {"get": staticmethod(lambda e: st.get(e) or old_get(e))})()
    c.register_subentry(_Entry("BX", "Bad", {
        "entry_type": "device", "device_type": DeviceType.CLIMATE_HEATING, "phase_pair": PhasePair.L1_L2,
        "nominal_power_kw": 0.95, "zone_id": "zb", "target_entity": "climate.bad", "room_temp_sensor": "sensor.floor"}))
    from custom_components.power_controller.thermodynamics import ThermalZoneModel
    zid = "zb"
    zone = c.zones[zid] = ThermalZoneModel(zone_id=zid, alpha=2.0, beta=0.08)
    st["climate.bad"] = _State("heat", {"temperature": 22})          # no hvac_action, no power sensor
    st["sensor.floor"] = _State(29.0, {"unit_of_measurement": "°C"})
    st["sensor.air"] = _State(21.0, {"unit_of_measurement": "°C"})
    from custom_components.power_controller.const import DeviceAllocation, DistStatus
    c.allocations["BX"] = DeviceAllocation("BX", 0.95, 0.95, DistStatus.HOLD, reason="planned")
    assert c.device_power("BX")[1] == "assumed"
    c._async_watch_climate_modes = lambda now: asyncio.sleep(0)
    c.schedule_save = lambda: None
    c.async_run_planner = lambda *a, **k: asyncio.sleep(0)
    zone.samples, skipped = 0, zone.skipped
    asyncio.run(c._async_run_slow_loop(NOW))
    asyncio.run(c._async_run_slow_loop(NOW + timedelta(minutes=16)))
    assert zone.samples == 0 and zone.skipped > skipped              # assumed power teaches nothing
    assert c.zone_sensors[zid] == ["sensor.floor"]
    # another room sensor -> model reset
    zone.samples, zone.alpha = 250, 0.05
    c.device_entries["BX"].data["room_temp_sensor"] = "sensor.air"
    asyncio.run(c._async_run_slow_loop(NOW + timedelta(minutes=32)))
    assert zone.samples == 0 and zone.alpha == zone.seed_alpha
    assert c.zone_sensors[zid] == ["sensor.air"]


def test_v2220_floor_zone_learning(coordinator):
    import asyncio
    from custom_components.power_controller.const import DeviceType, PhasePair
    from custom_components.power_controller.thermodynamics import ThermalZoneModel, seed_floor_parameters
    c = coordinator
    st = {}
    old_get = c.hass.states.get
    c.hass.states = type("S", (), {"get": staticmethod(lambda e: st.get(e) or old_get(e))})()
    c.zone_cfg["zf"] = {"name": "Bad", "area": 10.0, "insulation": "standard", "window": []}
    zone = c.zones["zf"] = ThermalZoneModel(zone_id="zf", alpha=2.857, beta=0.08)   # a room's seed
    c.register_subentry(_Entry("FX", "Bad", {
        "entry_type": "device", "device_type": DeviceType.CLIMATE_HEATING, "phase_pair": PhasePair.L1_L2,
        "nominal_power_kw": 0.95, "zone_id": "zf", "target_entity": "climate.bad",
        "room_temp_sensor": "sensor.floor", "floor_sensor_mode": True, "air_temp_sensor": "sensor.air"}))
    st["climate.bad"] = _State("heat", {"temperature": 28, "hvac_action": "heating"})
    st["sensor.floor"] = _State(27.0, {"unit_of_measurement": "°C"})
    st["sensor.air"] = _State(21.5, {"unit_of_measurement": "°C"})
    c._async_watch_climate_modes = lambda now: asyncio.sleep(0)
    c.schedule_save = lambda: None
    assert c.zone_is_floor("zf") and c.zone_ref_temp("zf", -5.0) == 21.5
    # the zone switches to the floor model's start values
    asyncio.run(c._async_run_slow_loop(NOW))
    assert (zone.seed_alpha, zone.seed_beta) == seed_floor_parameters(10.0) and zone.alpha == zone.seed_alpha
    assert c.zone_sensors["zf"] == ["sensor.floor", "floor"]
    # heating: the floor rises 0.3 °C in a step -> learned, against the AIR (not outdoors)
    import custom_components.power_controller.coordinator as cm
    seen = {}
    orig = zone.update_rls
    zone.update_rls = lambda *a, **k: seen.setdefault("args", a)
    for i in range(1, 16):
        st["sensor.floor"].state = str(27.0 + 0.02 * i)
        st["sensor.floor"].last_updated = NOW
        asyncio.run(c._async_run_slow_loop(NOW + cm.timedelta(minutes=i)))
    assert seen["args"][2] == 21.5 and abs(seen["args"][3] - 0.95) < 1e-6
    # thermostat holding the floor: no step learned
    zone.update_rls = orig
    seen.clear()
    zone.update_rls = lambda *a, **k: seen.setdefault("args", a)
    sk = zone.skipped
    for i in range(16, 32):
        st["climate.bad"].attributes["hvac_action"] = "heating" if i % 2 else "idle"
        asyncio.run(c._async_run_slow_loop(NOW + cm.timedelta(minutes=i)))
    assert "args" not in seen and zone.skipped > sk
    # the plan spec carries the floor flag and the air temperature
    a = c.device_attributes("FX")
    assert a["floor_sensor_mode"] is True and a["air_temp"] == 21.5
    tz = next(z for z in c.thermal_zones_payload() if z["zone_id"] == "zf")
    assert tz["floor"] is True and tz["air_temp"] == 21.5


def test_v2220_overview_tiles_and_grid_age(coordinator):
    p = coordinator.overview_payload()
    assert set(p["tile_entities"]) >= {"energy_this_hour", "monthly_max", "energy_price", "monthly_cost"}
    assert "grid_seen_age_s" in p["kpi"]


def test_v2222_relay_guard(coordinator):
    """Hot-water relay: 15 min between changes by anyone; a relay others keep switching back is
    left alone for an hour with a notification; an overload may still switch it off."""
    import asyncio
    from custom_components.power_controller.const import DeviceType, PhasePair
    c = coordinator
    st = {}
    old_get = c.hass.states.get
    c.hass.states = type("S", (), {"get": staticmethod(lambda e: st.get(e) or old_get(e))})()
    c.register_subentry(_Entry("HW", "Hot Water Tank", {
        "entry_type": "device", "device_type": DeviceType.CLIMATE_HOTWATER, "phase_pair": PhasePair.L1_L2,
        "nominal_power_kw": 2.0, "target_entity": "switch.relay"}))
    calls = []

    async def fake_call(domain, service, data, blocking=False):
        calls.append(service)
        st["switch.relay"] = _State("on" if service == "turn_on" else "off")
        st["switch.relay"].entity_id = "switch.relay"
        st["switch.relay"].last_changed = clock[0]
        return True
    c._safe_call = fake_call
    clock = [NOW]

    def relay(state, at):
        st["switch.relay"] = _State(state)
        st["switch.relay"].entity_id = "switch.relay"
        st["switch.relay"].last_changed = at

    def act(t, allowed):
        clock[0] = t
        asyncio.run(c._actuate_hotwater(t, "HW", c.device_cfg("HW"), "switch.relay", allowed, False))

    relay("on", NOW - timedelta(hours=1))
    act(NOW, False)
    assert calls == ["turn_off"]
    # something else switches it on 10 s later; Power Controller waits 15 min from that change
    for k in range(3):
        t_on = NOW + timedelta(minutes=16 * k, seconds=10)
        relay("on", t_on)
        act(t_on + timedelta(minutes=5), False)
        assert len(calls) == 1 + k                       # too soon after the other's change
        if k < 2:
            act(t_on + timedelta(minutes=15, seconds=5), False)
            assert len(calls) == 2 + k
    # third time within the hour: left alone, notification
    assert c.relay_backed_off("HW", clock[0])
    act(clock[0] + timedelta(minutes=30), False)
    assert len(calls) == 3
    cond = c._notification_conditions(clock[0])
    assert "relay_conflict:HW" in cond and "switch.relay" in cond["relay_conflict:HW"]["message"]
    # an overload still switches it off
    c.warning_active = True
    clock[0] += timedelta(minutes=1)
    asyncio.run(c._actuate_hotwater(clock[0], "HW", c.device_cfg("HW"), "switch.relay", False, True))
    assert len(calls) == 4 and calls[-1] == "turn_off"


def _ev_rig(c, states, fail=None):
    """2.23.0 helpers: fake services (recording calls) and states for the EV tests."""
    calls = []

    class Services:
        def has_service(self, d, s):
            return True

        async def async_call(self, d, s, data, blocking=False, return_response=False, context=None):
            calls.append((d, s, data))
            if fail and fail(d, s, data):
                raise RuntimeError("Rejected")

    old_get = c.hass.states.get
    c.hass.states = type("S", (), {"get": staticmethod(lambda e: states.get(e) or old_get(e))})()
    c.hass.services = Services()
    c.hass.async_create_task = lambda co: co.close()
    c.schedule_save = lambda: None
    return calls


class _EvSt:
    def __init__(self, s, unit=None):
        self.state, self.attributes = str(s), ({"unit_of_measurement": unit} if unit else {})
        self.last_updated = NOW


def _limit(call):
    import json
    p = json.loads(call[2]["custom_profile"])
    return p["chargingProfilePurpose"], p["chargingSchedule"]["chargingSchedulePeriod"][0]["limit"]


def test_v2230_pause_keeps_session_and_charge_control_on_when_followed(coordinator):
    import asyncio
    from custom_components.power_controller.const import DeviceAllocation, DistStatus
    c = coordinator
    st = {"switch.charge": _EvSt("on"), "sensor.tx": _EvSt("812"), "sensor.status": _EvSt("Charging"),
          "sensor.evp": _EvSt(7.2, "kW")}
    calls = _ev_rig(c, st)
    c.device_entries["EV"].data.update(ev_charge_switch="switch.charge", ev_transaction_sensor="sensor.tx",
                                       ev_status_sensor="sensor.status", power_sensor="sensor.evp",
                                       ev_min_current_a=6, nominal_current_a=32)
    d = c.device_cfg("EV")
    c._last_ev_target_a["EV"] = 16
    c.allocations["EV"] = DeviceAllocation("EV", 0.0, 0.0, DistStatus.HOLD)
    run = lambda t: asyncio.run(c._actuate_ev_charger(t, "EV", d, {"L1": 32.0, "L2": 32.0, "L3": 32.0}, 10.0))  # noqa: E731
    run(NOW)                                                     # EV plan charges later today -> pause
    assert [_limit(x) for x in calls] == [("TxDefaultProfile", 0)]
    assert "pause" in c._ev_last_action["EV"]
    st["sensor.evp"], st["sensor.status"] = _EvSt(0.0, "kW"), _EvSt("SuspendedEVSE")   # the charger follows
    calls.clear()
    run(NOW + timedelta(minutes=10))
    assert calls == [] and "EV" not in c._ev_pause_failed      # Charge Control stays on, session kept


def test_v2230_safe_mode_pause_not_followed_switches_charge_control_off(coordinator):
    """Owner's report: safe mode, 0 A sent, the car kept charging. Charge Control off after 60 s."""
    import asyncio
    from custom_components.power_controller.const import DeviceAllocation, DistStatus
    c = coordinator
    st = {"switch.charge": _EvSt("on"), "sensor.tx": _EvSt("812"), "sensor.status": _EvSt("Charging"),
          "sensor.evp": _EvSt(7.2, "kW")}
    calls = _ev_rig(c, st)
    c.device_entries["EV"].data.update(ev_charge_switch="switch.charge", ev_transaction_sensor="sensor.tx",
                                       ev_status_sensor="sensor.status", power_sensor="sensor.evp",
                                       ev_min_current_a=6, nominal_current_a=32)
    d = c.device_cfg("EV")
    c._last_ev_target_a["EV"] = 16
    c.safe_mode_active = True
    c._last_switch_ts["EV"] = NOW - timedelta(minutes=2)     # restart pause does not hold back safe mode
    c.allocations["EV"] = DeviceAllocation("EV", 0.0, 0.0, DistStatus.HOLD)
    run = lambda t: asyncio.run(c._actuate_ev_charger(t, "EV", d, {"L1": 32.0, "L2": 32.0, "L3": 32.0}, 10.0))  # noqa: E731
    run(NOW)
    assert [_limit(x) for x in calls] == [("TxDefaultProfile", 0)]
    calls.clear()
    run(NOW + timedelta(seconds=30))                         # still charging, but give it a minute
    assert calls == []
    run(NOW + timedelta(seconds=65))
    assert calls == [("switch", "turn_off", {"entity_id": "switch.charge"})]
    assert "EV" in c._ev_pause_failed and "Charge Control off" in c._ev_last_action["EV"]
    assert "ev_pause_failed:EV" in c._notification_conditions(NOW + timedelta(minutes=2))


def test_v2230_urgent_pause_refused_switches_charge_control_off_at_once(coordinator):
    import asyncio
    from custom_components.power_controller.const import DeviceAllocation, DistStatus
    c = coordinator
    st = {"switch.charge": _EvSt("on"), "sensor.tx": _EvSt("0"), "sensor.status": _EvSt("Charging")}
    calls = _ev_rig(c, st, fail=lambda d, s, data: s == "set_charge_rate")
    c.device_entries["EV"].data.update(ev_charge_switch="switch.charge", ev_transaction_sensor="sensor.tx",
                                       ev_status_sensor="sensor.status", ev_min_current_a=6, nominal_current_a=32)
    d = c.device_cfg("EV")
    c._last_ev_target_a["EV"] = 16
    c.safe_mode_active = True
    c.allocations["EV"] = DeviceAllocation("EV", 0.0, 0.0, DistStatus.HOLD)
    asyncio.run(c._actuate_ev_charger(NOW, "EV", d, {"L1": 32.0, "L2": 32.0, "L3": 32.0}, 10.0))
    assert [x[1] for x in calls] == ["set_charge_rate", "turn_off"]
    assert c._ev_pause_failed["EV"][1] == "did not accept 0 A"


def test_v2230_manual_control_while_uncommitted(coordinator):
    import asyncio
    import pytest
    c = coordinator
    st = {"switch.charge": _EvSt("off"), "switch.avail": _EvSt("off")}
    calls = _ev_rig(c, st)

    async def _noop():
        return None
    c.async_request_refresh = _noop
    c.device_entries["EV"].data.update(ev_charge_switch="switch.charge", ev_availability_switch="switch.avail",
                                       ev_min_current_a=6, nominal_current_a=32)
    with pytest.raises(ValueError):                              # committed: Power Controller decides
        asyncio.run(c.async_ev_manual("EV", "pause"))
    c.committed["EV"] = False
    asyncio.run(c.async_ev_manual("EV", "set_current", 3))       # below the minimum -> minimum
    assert _limit(calls[-1]) == ("TxDefaultProfile", 6) and c.ev_manual_a["EV"] == 6
    asyncio.run(c.async_ev_manual("EV", "set_current", 40))      # above the maximum -> maximum
    assert _limit(calls[-1])[1] == 32
    asyncio.run(c.async_ev_manual("EV", "set_current", 13))
    calls.clear()
    asyncio.run(c.async_ev_manual("EV", "start"))
    assert [x[1] for x in calls] == ["turn_on", "set_charge_rate", "turn_on"]   # availability, current, Charge Control
    assert _limit(calls[1])[1] == 13
    calls.clear()
    asyncio.run(c.async_ev_manual("EV", "pause"))
    asyncio.run(c.async_ev_manual("EV", "resume"))
    assert [_limit(x)[1] for x in calls] == [0, 13]              # pause = 0 A (session kept), resume = manual current
    calls.clear()
    asyncio.run(c.async_ev_manual("EV", "stop"))
    assert calls == [("switch", "turn_off", {"entity_id": "switch.charge"})]
    assert c.device_attributes("EV")["manual_current_a"] == 13
    assert c._collect_store_data()["runtime"]["ev_manual_a"]["EV"] == 13
    calls.clear()
    asyncio.run(c.async_release_device("EV"))                   # handed back at the manual current, not paused
    assert _limit(calls[-1]) == ("TxDefaultProfile", 13)


def test_v2230_chart_baseload_follows_the_plan_not_the_hourly_rebuild(coordinator):
    """Owner's chart: Mon 05:00 showed 5.05 kWh against a 4.85 kWh allowance. The plan used 0.41
    (sleeping), the chart drew 0.60 – baseload_72h had been rebuilt from the next hour at the
    rollover while the plan still started an hour earlier."""
    c = coordinator
    c.plan_baseload_72h = [0.41] + [0.6] * 71                  # what the plan was made with
    c.baseload_72h = [0.6] * 72                                 # rebuilt one hour later
    assert c.overview_payload()["plan"]["baseload_72h"][0] == 0.41


def test_v2230_peak_correction_only_for_finished_days_this_month(coordinator):
    import asyncio
    import pytest
    c = coordinator                                             # NOW = 2026-11-26 11:20
    c.hass.async_create_task = lambda co: co.close()
    c.schedule_save = lambda: None
    c.price_engine.measured_peaks = {"2026-11-25": 4.77}
    c.price_engine.daily_peaks = {"2026-11-25": 4.77, "2026-11-24": 4.0, "2026-11-23": 4.2}
    for day in ("2026-11-26", "2026-10-30", "2026-11-27"):    # today, last month, future
        with pytest.raises(ValueError):
            asyncio.run(c.async_peak_override("set", day, 4.0))
    with pytest.raises(ValueError):
        asyncio.run(c.async_peak_override("set", "2026-11-25", 99.0))   # above what the fuse allows
    tbl = asyncio.run(c.async_peak_override("set", "2026-11-25", 4.13))
    assert tbl["top3_mean_kw"] == round((4.13 + 4.0 + 4.2) / 3, 3)
    assert c._collect_store_data()["peak_overrides"] == {"2026-11-25": 4.13}
    assert c.overview_payload()["daily_peaks"]["top3_mean_kw"] == tbl["top3_mean_kw"]


def test_v2230_inner_door_and_window_eco_hold(coordinator):
    import asyncio
    from custom_components.power_controller.const import DeviceType, PhasePair
    from custom_components.power_controller.thermodynamics import ThermalZoneModel
    c = coordinator
    c.schedule_save = lambda: None
    c.hass.async_create_task = lambda co: co.close()

    class _St:
        def __init__(self, s, changed=NOW, attrs=None):
            self.state, self.attributes, self.last_changed, self.last_updated = str(s), attrs or {}, changed, changed
    st = {"binary_sensor.win": _St("off"), "binary_sensor.door": _St("off"), "sensor.hall": _St(20.5, attrs={"unit_of_measurement": "°C"})}
    old_get = c.hass.states.get
    c.hass.states = type("S", (), {"get": staticmethod(lambda e: st.get(e) or old_get(e))})()
    # zone z1 (heat pump, room 20.6 °C) has a window and the hall door; zone z2 = hall
    c.zone_windows["z1"] = ["binary_sensor.win", "binary_sensor.door"]
    c.zones["z2"] = ThermalZoneModel(zone_id="z2", alpha=1.4, beta=0.08)
    c.zone_cfg["z2"] = {"name": "Hall"}

    class _E:
        entry_id, title, options, version = "HALL", "Hall heater", {}, 1
        data = {"entry_type": "device", "device_type": DeviceType.CLIMATE_HEATING, "phase_pair": PhasePair.L1_L2,
                "nominal_power_kw": 1.0, "zone_id": "z2", "target_entity": "climate.hall", "room_temp_sensor": "sensor.hall"}
    c.register_subentry(_E())
    asyncio.run(c.async_set_inner_doors([{"sensor": "binary_sensor.door", "zones": ["z1", "z2"]}]))
    assert c.zone_outer_sensors("z1") == ["binary_sensor.win"]
    st["binary_sensor.door"] = _St("on")
    assert c.zone_opening_block("z1") is None                        # 20.6 vs 20.5 °C: learning goes on
    st["sensor.hall"] = _St(18.0, attrs={"unit_of_measurement": "°C"})
    assert "Hall" in c.zone_opening_block("z1") and c.zone_opening_block("z2")   # both zones pause
    assert c.zone_window_hold("z1", NOW) is False                    # an inner door never holds at eco
    # outdoor window: open 2 min -> no hold yet; 6 min -> eco
    st["binary_sensor.win"] = _St("on", changed=NOW - timedelta(minutes=2))
    assert c.zone_window_hold("z1", NOW) is False
    st["binary_sensor.win"] = _St("on", changed=NOW - timedelta(minutes=6))
    assert c.zone_window_hold("z1", NOW) is True
    sent = []

    async def _set(now, eid, entity, temp, force):
        sent.append(temp)
    c._set_climate = _set
    c.plan_result.setpoints["HP"] = [22.0] * 72                      # the plan wants 22 °C now
    c._last_switch_ts["HP"] = NOW                                    # a command just went out – still sent at once
    asyncio.run(c._actuate_climate_heating(NOW, "HP", c.device_cfg("HP"), "climate.heat_pump", False))
    assert sent == [18.0] and "HP" not in c._last_switch_ts            # eco (input_number.eco)
    assert c.device_attributes("HP")["window_hold"] is True
    # 2.23.0: a window left open for airing – unticked: no eco, the plan's 22 °C; learning still pauses
    asyncio.run(c.async_set_inner_doors(c.inner_doors, ["binary_sensor.win"]))
    assert c.zone_window_hold("z1", NOW) is False and c.zone_opening_block("z1")
    asyncio.run(c._actuate_climate_heating(NOW, "HP", c.device_cfg("HP"), "climate.heat_pump", False))
    assert sent[-1] == 22.0
    assert c._collect_store_data()["settings"]["eco_hold_off"] == ["binary_sensor.win"]
    z = next(z for z in c.thermal_zones_payload() if z["zone_id"] == "z1")
    assert z["outer"] == [{"sensor": "binary_sensor.win", "name": "binary_sensor.win", "eco_hold": False}]
    asyncio.run(c.async_set_inner_doors(c.inner_doors, []))          # ticked again
    asyncio.run(c._actuate_climate_heating(NOW, "HP", c.device_cfg("HP"), "climate.heat_pump", False))
    assert sent[-1] == 18.0
    st["binary_sensor.win"] = _St("off")
    c._last_switch_ts["HP"] = NOW
    asyncio.run(c._actuate_climate_heating(NOW, "HP", c.device_cfg("HP"), "climate.heat_pump", False))
    assert sent[-1] == 22.0 and "HP" not in c._last_switch_ts        # closed: back to the plan at once
    assert c._window_hold_dev["HP"] is False
    assert c._collect_store_data()["settings"]["inner_doors"] == [{"sensor": "binary_sensor.door", "zones": ["z1", "z2"]}]
    z1 = next(z for z in c.thermal_zones_payload() if z["zone_id"] == "z1")
    assert z1["outer_sensors"] == ["binary_sensor.win"] and z1["inner_doors"][0]["neighbour_name"] == "Hall"


def test_v2230_operator_diff_notification(coordinator):
    c = coordinator                                                    # NOW = 2026-11-26 11:20
    c.operator_diffs = [{"hour": "2026-11-25T22:00:00+00:00", "meter_kwh": 0.0, "operator_kwh": 2.4},
                        {"hour": "2026-11-25T23:00:00+00:00", "meter_kwh": 5.4, "operator_kwh": 2.6},
                        {"hour": "2026-11-10T08:00:00+00:00", "meter_kwh": 1.0, "operator_kwh": 2.0}]   # old: no message
    cond = c._notification_conditions(NOW)
    keys = [k for k in cond if k.startswith("operator_diff:")]
    assert keys == ["operator_diff:2026-11-25"]
    assert "22:00 meter 0.00 / operator 2.40 kWh" in cond[keys[0]]["message"]


def test_v2232_stale_power_after_pause_does_not_end_the_session(coordinator):
    """A paused Wallbox stops sending meter values; the
    power sensor keeps e.g. 1.4 kW from the ramp-down. That must not end the session."""
    import asyncio
    from custom_components.power_controller.const import DeviceAllocation, DistStatus
    c = coordinator
    st = {"switch.charge": _EvSt("on"), "sensor.tx": _EvSt("812"), "sensor.status": _EvSt("Charging"),
          "sensor.evp": _EvSt(1.4, "kW")}
    calls = _ev_rig(c, st)
    c.device_entries["EV"].data.update(ev_charge_switch="switch.charge", ev_transaction_sensor="sensor.tx",
                                       ev_status_sensor="sensor.status", power_sensor="sensor.evp",
                                       ev_min_current_a=6, nominal_current_a=32)
    d = c.device_cfg("EV")
    c._last_ev_target_a["EV"] = 16
    c._last_switch_ts["EV"] = NOW - timedelta(hours=1)
    c.planned_next_start = lambda eid, now: NOW + timedelta(hours=3)
    c.ev_plugged_in = lambda d: True
    c.allocations["EV"] = DeviceAllocation("EV", 0.0, 0.0, DistStatus.HOLD)
    run = lambda t: asyncio.run(c._actuate_ev_charger(t, "EV", d, {"L1": 32.0, "L2": 32.0, "L3": 32.0}, 10.0))  # noqa: E731
    run(NOW)
    assert [_limit(x) for x in calls] == [("TxDefaultProfile", 0)]
    st["sensor.status"] = _EvSt("SuspendedEVSE")             # power sensor not reported again: 1.4 kW stays
    calls.clear()
    run(NOW + timedelta(minutes=6))
    assert calls == [] and "EV" not in c._ev_pause_failed    # session kept
    # a real reading after the pause that still shows charging does end it
    st["sensor.status"] = _EvSt("Charging")
    st["sensor.evp"] = _EvSt(7.2, "kW"); st["sensor.evp"].last_updated = NOW + timedelta(minutes=6)
    run(NOW + timedelta(minutes=7))
    assert calls == [("switch", "turn_off", {"entity_id": "switch.charge"})]


def test_v2232_ev_below_target_is_paused_not_stopped_when_the_plan_has_no_slot(coordinator):
    """79 % of 80 %, nothing planned right now: 0 A with Charge Control on – the session is kept."""
    import asyncio
    from custom_components.power_controller.const import DeviceAllocation, DistStatus
    c = coordinator
    st = {"switch.charge": _EvSt("on"), "sensor.tx": _EvSt("812"), "sensor.status": _EvSt("Charging"),
          "sensor.soc": _EvSt(79.0, "%")}
    calls = _ev_rig(c, st)
    c.device_entries["EV"].data.update(ev_charge_switch="switch.charge", ev_transaction_sensor="sensor.tx",
                                       ev_status_sensor="sensor.status", ev_soc_sensor="sensor.soc",
                                       ev_min_current_a=6, nominal_current_a=32)
    d = c.device_cfg("EV")
    c.ev_target_soc = lambda eid: 80.0
    c.planned_next_start = lambda eid, now=None: None
    c._last_ev_target_a["EV"] = 16
    c._last_switch_ts["EV"] = NOW - timedelta(hours=1)
    c.allocations["EV"] = DeviceAllocation("EV", 0.0, 0.0, DistStatus.HOLD)
    run = lambda t: asyncio.run(c._actuate_ev_charger(t, "EV", d, {"L1": 32.0, "L2": 32.0, "L3": 32.0}, 10.0))  # noqa: E731
    run(NOW)
    assert [_limit(x) for x in calls] == [("TxDefaultProfile", 0)] and "pause" in c._ev_last_action["EV"]
    st["sensor.soc"], st["sensor.status"] = _EvSt(80.0, "%"), _EvSt("SuspendedEVSE")   # target reached: done
    calls.clear()
    run(NOW + timedelta(minutes=15))
    assert calls == [("switch", "turn_off", {"entity_id": "switch.charge"})]


def test_v2233_a_running_charge_goes_on_to_the_target(coordinator):
    """Owner's nights: the plan gave the last percent one 15-min block (0.75 kWh); the cold battery
    took it without the level rising, and the charger was paused at 79 % of 80 %."""
    c = coordinator
    st = {"sensor.status": _EvSt("Charging"), "sensor.soc": _EvSt(79.0, "%")}
    _ev_rig(c, st)
    c.device_entries["EV"].data.update(ev_status_sensor="sensor.status", ev_soc_sensor="sensor.soc",
                                       nominal_power_kw=2.4)
    d = c.device_cfg("EV")
    c.committed["EV"] = True
    c.ev_target_soc = lambda eid: 80.0
    assert c.ev_planned_kw_now("EV", d, 0.0) == pytest.approx(2.4)      # block over, still charging: go on
    assert c.ev_planned_kw_now("EV", d, 1.5) == 1.5                     # inside a block: the plan
    c._last_ev_target_a["EV"] = 10
    st["sensor.status"] = _EvSt("SuspendedEV")                          # the car pauses a moment: go on
    assert c.ev_planned_kw_now("EV", d, 0.0) == pytest.approx(2.4)
    c._ev_car_pause_since["EV"] -= timedelta(minutes=16)                # ... but not for ever
    assert c.ev_planned_kw_now("EV", d, 0.0) == 0.0
    st["sensor.status"] = _EvSt("SuspendedEVSE")
    assert c.ev_planned_kw_now("EV", d, 0.0) == 0.0                     # not charging now: the plan decides
    assert "EV" not in c._ev_car_pause_since
    st["sensor.status"], st["sensor.soc"] = _EvSt("Charging"), _EvSt(60.0, "%")
    assert c.ev_planned_kw_now("EV", d, 0.0) == 0.0                     # 15 kWh left: the plan places it
    st["sensor.soc"] = _EvSt(80.0, "%")
    assert c.ev_planned_kw_now("EV", d, 2.4) == 0.0                     # target reached: done
    c.committed["EV"] = False
    st["sensor.soc"] = _EvSt(79.0, "%")
    assert c.ev_planned_kw_now("EV", d, 0.0) == 0.0                     # uncommitted: not Power Controller's


def test_v2240_decision_log_minutes_plan_and_export(coordinator, tmp_path):
    """2.24.0: one averaged line per minute with plan / grant / reality per device, a plan snapshot,
    gzip export of the last days, old days removed."""
    import asyncio
    import gzip
    from datetime import date
    from custom_components.power_controller import coordinator as cmod
    from custom_components.power_controller.decision_log import DecisionLog

    class _St:
        def __init__(self, s, unit="kW"):
            self.state, self.attributes, self.last_updated = str(s), {"unit_of_measurement": unit}, NOW
    st = {"sensor.grid": _St(3.0)}
    old_get = coordinator.hass.states.get
    coordinator.hass.states = type("S", (), {"get": staticmethod(lambda e: st.get(e) or old_get(e))})()
    coordinator.hub_entry.data["active_power_sensor"] = "sensor.grid"
    coordinator.hass.async_create_task = lambda c: getattr(c, "close", lambda: None)()
    coordinator.hass.async_add_executor_job = lambda f, *a: f(*a)
    coordinator.hass.services = type("Sv", (), {"has_service": lambda *a: False})()
    coordinator.schedule_save = lambda: None
    coordinator.committed.update(HP=False, EV=False)
    coordinator.decision_log = DecisionLog(str(tmp_path), 14)
    clock = {"t": NOW}
    real_now = cmod.dt_util.now
    cmod.dt_util.now = lambda: clock["t"]
    cmod.dt_util.utcnow = lambda: clock["t"]
    try:
        for i in range(14):                               # 11:20:00 … 11:22:10 every 10 s
            clock["t"] = NOW + timedelta(seconds=10 * i)
            st["sensor.grid"].last_updated = clock["t"]
            asyncio.run(coordinator._async_update_data())
        coordinator._log_plan(NOW, [4.85] * 72, [1.0] * 72, [-3.0] * 72)
        coordinator.ev_event("EV", NOW, "pause", "hour allowance used by the rest of the house")
        coordinator.decision_log.write(coordinator.decision_log.take_lines(), NOW.date())
    finally:
        cmod.dt_util.now = real_now
    path = tmp_path / "power_controller_log" / f"{NOW.date().isoformat()}.jsonl"
    lines = [json.loads(x) for x in path.read_text().splitlines()]
    mins = [x for x in lines if x["k"] == "min"]
    assert [m["t"][-5:] for m in mins] == ["11:20", "11:21"]            # 11:22 still open
    m = mins[0]
    assert m["grid_kw"] == pytest.approx(3.0) and "allow" in m and "ph" in m
    hp = m["dev"]["Heat Pump"]
    assert hp["room_c"] == pytest.approx(20.6) and "plan_kw" in hp and "grant_kw" in hp and "live_kw" in hp
    assert "soc" in m["dev"]["Elbillader"]
    plan = next(x for x in lines if x["k"] == "plan")
    assert plan["caps"][0] == 4.85 and "Heat Pump" in plan["dev"] and plan["settings"]["log_days"] == 14.0
    ev = next(x for x in lines if x["k"] == "event")
    assert ev["kind"] == "ev_pause" and ev["dev"] == "Elbillader"
    # export and cleanup
    data = gzip.decompress(coordinator.decision_log.export_gz(3, NOW.date())).decode()
    assert data.count("\n") == len(lines)
    old = tmp_path / "power_controller_log" / "2026-10-01.jsonl"
    old.write_text("{}\n")
    coordinator.decision_log.cleanup(NOW.date())
    assert not old.exists() and path.exists()
    assert date.fromisoformat(coordinator.decision_log.files()[0]["day"]) == NOW.date()


def test_v2241_hh59_plan_uses_prices_and_baseload_of_the_planned_hour(coordinator):
    """The hh:59 plan starts with the next hour but used the ending hour's price series
    and baseload – every price one hour late (06:00 planned at the night price)."""
    import asyncio
    from custom_components.power_controller import coordinator as cmod
    coordinator.hass.async_create_task = lambda c: getattr(c, "close", lambda: None)()
    coordinator.hass.async_add_executor_job = lambda f, *a: asyncio.sleep(0, f(*a))
    coordinator.schedule_save = lambda: None
    clock = {"t": NOW.replace(minute=59, second=0)}
    real_now, real_utc = cmod.dt_util.now, cmod.dt_util.utcnow
    cmod.dt_util.now = lambda: clock["t"]
    cmod.dt_util.utcnow = lambda: clock["t"]
    seen = {}
    real_opt = coordinator.planner.optimize_72h

    def _opt(now, mode, prices, outdoor, base, *a, **k):
        seen.update(now=now, prices=list(prices), base=list(base))
        return real_opt(now, mode, prices, outdoor, base, *a, **k)
    coordinator.planner.optimize_72h = _opt
    try:
        asyncio.run(coordinator.async_run_price_update())
        live = coordinator.price_series
        asyncio.run(coordinator.async_run_planner())
        next_hour = NOW.replace(minute=0, second=0) + timedelta(hours=1)
        assert seen["now"] == next_hour and coordinator.plan_start == next_hour
        base_next, series_next, _ = asyncio.run(coordinator._async_price_inputs(next_hour))
        want = series_next.total_price_15m or series_next.total_price_72h
        assert seen["prices"] == pytest.approx(want)
        old = live.total_price_15m or live.total_price_72h
        assert old[:len(want)] != pytest.approx(want)                   # the ending hour's series differs
        assert seen["base"] == pytest.approx(base_next)
        assert coordinator.plan_baseload_72h == pytest.approx(base_next)
        assert coordinator.price_series is live and live.timestamps[0] == NOW.replace(minute=0, second=0)
    finally:
        cmod.dt_util.now, cmod.dt_util.utcnow = real_now, real_utc


def test_v2250_booking_calendar_drives_mode_and_keeps_manual_change(coordinator):
    import asyncio
    from custom_components.power_controller import booking
    from custom_components.power_controller.const import GridMode
    c = coordinator
    c.schedule_save = lambda: None
    replans = []

    async def _replan():
        replans.append(1)
    c._async_reprice_and_replan = _replan
    # without a booking calendar nothing changes
    assert c.booking_entity() is None and c.plan_stays() is None and c.booking_payload() is None
    assert not c._apply_booking(NOW)
    c.hub_entry.data["booking_calendar"] = "calendar.bookings"
    h = lambda n: NOW + timedelta(hours=n)  # noqa: E731
    events = [{"summary": "A", "start": h(2).isoformat(), "end": h(10).isoformat()},
              {"summary": "B", "start": h(14).isoformat(), "end": h(30).isoformat()},     # 4 h gap -> eco
              {"summary": "C", "start": h(50).isoformat(), "end": h(60).isoformat()}]

    async def _resp(domain, service, data):
        assert (domain, service) == ("calendar", "get_events") and data["entity_id"] == "calendar.bookings"
        return {"calendar.bookings": {"events": events}}
    c._call_with_response = _resp
    c.mode = GridMode.HOME
    asyncio.run(c._async_update_booking(NOW))
    assert replans and len(c.booking_blocks) == 2
    # before the first stay: Away, arrival = its start (pre-heat as with Arriving); 2.25.7: departure = its end
    assert c.mode == GridMode.AWAY and c.arrival_time == h(2) and c.departure_time == h(30)
    assert c.plan_stays() == [(h(2), h(30)), (h(50), h(60))]
    # a manual change lasts until the next booking boundary
    c.booking_manual_change()
    c.mode = GridMode.HOME
    assert c.plan_stays() is None and not c._apply_booking(h(1))
    assert c._apply_booking(h(3)) and c.mode == GridMode.HOME and c.departure_time == h(30)
    assert c.booking_override is False
    # in the gap between two stays: eco (away at work), not Away; comfort again for the next arrival
    c._update_occupancy(NOW.replace(minute=0))
    assert c.occ_hour_states[11] == {"away_work"} and c.occ_hour_states[15] != {"away_work"}
    p = c.booking_payload()
    assert p["read"] and p["now"] in ("stay", "empty") and p["blocks"][0]["gaps"]
    # after the block: Away until the next one
    assert c._apply_booking(h(31)) and c.mode == GridMode.AWAY and c.arrival_time == h(50) and c.departure_time == h(60)
    store = c._collect_store_data()["runtime"]
    assert store["booking_sig"][0] == "out" and store["booking_override"] is False


def test_v2250_pipe_heating_cable(coordinator):
    import asyncio
    from custom_components.power_controller.const import DeviceType, PhasePair
    c = coordinator
    states = {}
    orig_get = c.hass.states.get
    c.hass.states.get = lambda e: states.get(e) or orig_get(e)
    c.register_subentry(_Entry("PIPE", "Pipe heating", {
        "entry_type": "device", "device_type": DeviceType.PIPE_HEATING, "phase_pair": PhasePair.L1_L2,
        "nominal_power_kw": 0.3, "target_entity": "switch.pipe", "pipe_temp_sensor": "sensor.pipe",
        "pipe_max_switch_hour": 2, "pipe_max_switch_day": 0}))
    c.committed["PIPE"] = True
    states["switch.pipe"] = _State("off")
    # without a pipe reading: hours per day from the table (0 °C -> 2 h)
    c._plan_outdoor, c.wind_72h = [0.0] * 72, [0.0] * 72
    c._forecast_ok = True
    spec = c._device_spec("PIPE", {})
    assert spec["pipe_mode"] == "hours" and abs(spec["pipe_fraction_72h"][0] - 2 / 24) < 1e-3
    # with a pipe reading: the thermostat decides
    states["sensor.pipe"] = _State(1.5, {"unit_of_measurement": "°C"})
    assert c.pipe_mode(c.device_cfg("PIPE")) == "thermostat"
    assert c.pipe_wants_on("PIPE", c.device_cfg("PIPE"), NOW)
    states["sensor.pipe"] = _State(6.0, {"unit_of_measurement": "°C"})
    assert not c.pipe_wants_on("PIPE", c.device_cfg("PIPE"), NOW)
    a = c.device_attributes("PIPE")
    assert a["pipe_mode"] == "thermostat" and a["pipe_temp"] == 6.0 and a["pipe_max_switch_hour"] == 2
    # actuation: the switching limit holds the cable (2 per hour) ...
    calls = []

    async def _call(domain, service, data, *a, **k):
        calls.append((service, NOW))
        states["switch.pipe"] = _State("on" if service == "turn_on" else "off")
        return True
    c._safe_call = _call
    c.schedule_save = lambda: None
    c._pipe_switch_ts["PIPE"] = [NOW - timedelta(minutes=30), NOW - timedelta(minutes=20)]
    c.warning_active = False
    states["sensor.pipe"] = _State(3.0, {"unit_of_measurement": "°C"})
    asyncio.run(c._actuate_pipe(NOW, "PIPE", c.device_cfg("PIPE"), "switch.pipe", True))
    assert calls == [] and c._pipe_held["PIPE"] == "off"
    # ... except that a pipe below its critical temperature may always be switched ON
    states["sensor.pipe"] = _State(0.5, {"unit_of_measurement": "°C"})
    asyncio.run(c._actuate_pipe(NOW, "PIPE", c.device_cfg("PIPE"), "switch.pipe", True))
    assert calls == [("turn_on", NOW)] and "PIPE" not in c._pipe_held
    # critical and held off (no room under the capacity step) -> warning after 5 minutes
    states["switch.pipe"] = _State("off")
    c._update_pipes(NOW - timedelta(minutes=6))
    c._update_pipes(NOW)
    cond = c._notification_conditions(NOW)
    assert "pipe_frost:PIPE" in cond and "0.5 °C" in cond["pipe_frost:PIPE"]["message"]
    states["switch.pipe"] = _State("on")
    c._update_pipes(NOW)
    assert "pipe_frost:PIPE" not in c._notification_conditions(NOW)
    assert c.get_device_live_power_kw("PIPE") == 0.3


def test_v2250_occupancy_follows_the_schedule(coordinator):
    import asyncio
    c = coordinator
    c.schedule_save = lambda: None

    async def _changed(**_k):
        return None
    c.async_settings_changed = _changed
    sched = {"v": "sleep"}
    c.occupancy_scheduled_now = lambda: sched["v"]
    c.occupancy_selected = "home_awake"
    # manual (default): nothing follows
    assert not c._follow_schedule() and c.occupancy_selected == "home_awake"
    asyncio.run(c.async_presence_action("source", {"value": "schedule"}))
    assert c.presence.source == "schedule" and c.occupancy_selected == "sleep"
    # a change by hand lasts until the next scheduled change
    c.occupancy_selected = "home_awake"
    assert not c._follow_schedule() and c.occupancy_selected == "home_awake"
    sched["v"] = "home_office"
    assert not c._follow_schedule() and c.occupancy_selected == "home_awake"    # home office = home and awake: already set
    sched["v"] = "away_work"
    assert c._follow_schedule() and c.occupancy_selected == "away_work"
    assert c._collect_store_data()["runtime"]["occupancy_sched_last"] == "away_work"
    assert c.presence_payload()["source"] == "schedule"


def test_v2250_single_phase_it_grid(coordinator):
    c = coordinator
    states = {"sensor.l1": _State(12.5, {"unit_of_measurement": "A"}), "sensor.l3": _State(9.0, {"unit_of_measurement": "A"})}
    orig_get = c.hass.states.get
    c.hass.states.get = lambda e: states.get(e) or orig_get(e)
    c.hub_entry.data.update(current_l1_sensor="sensor.l1", current_l3_sensor="sensor.l3")
    # three-phase (default, as before): every sensor counts, devices keep their pair
    assert not c.single_phase and c.phases_used() == ["L1", "L2", "L3"]
    assert c.read_phase_currents(None) == {"L1": 12.5, "L2": 0.0, "L3": 9.0}
    assert c.device_phase_pair(c.device_cfg("EV")) == "L2-L3"
    # single-phase 230 V IT: one conductor pair, both carry the L1 current; no L3
    c.hub_entry.data["grid_system"] = "it_1ph"
    assert c.single_phase and c.phases_used() == ["L1", "L2"]
    assert c.read_phase_currents(None) == {"L1": 12.5, "L2": 12.5, "L3": 0.0}
    assert c.device_phase_pair(c.device_cfg("EV")) == "L1-L2"
    assert c.device_attributes("EV")["phase_pair"] == "L1-L2"
    assert c._device_spec("EV", {})["phase_pair"] == "L1-L2"


def test_v2250_outdoor_openings_saved_from_the_panel(coordinator):
    import asyncio
    c = coordinator
    hub = c.hub_entry
    hub.data.update(entry_type="hub", zone_id="z1")
    updated = []

    def _update(entry, options):
        entry.options = options
        updated.append(entry)
    c.hass.config_entries = types.SimpleNamespace(async_entries=lambda domain: [hub], async_update_entry=_update)
    asyncio.run(c.async_set_outer_openings({"z1": ["binary_sensor.window_a", "binary_sensor.window_a", "light.x"]}))
    assert hub.options["window_sensor"] == ["binary_sensor.window_a"] and c.zone_windows["z1"] == ["binary_sensor.window_a"]
    asyncio.run(c.async_set_outer_openings({"z1": ["binary_sensor.window_a"]}))
    assert len(updated) == 1                                   # unchanged: the entry is not written again
    with pytest.raises(ValueError):
        asyncio.run(c.async_set_outer_openings({"nope": []}))


def test_v2251_house_card_payload(coordinator):
    c = coordinator
    p = c.house_payload()
    json.dumps(p)
    assert p["modes"] == ["Home", "Away", "Arriving"] and p["mode"] in p["modes"]
    assert set(p["occupancy_labels"]) == {"home_awake", "sleep", "away_work"}
    assert p["entities"]["mode_select"] and p["entities"]["occupancy_select"] and p["entities"]["arrival_time"]
    plan = p["plan"]
    # 11:20 with a plan from 10:00: hours 11..10 next day, the first hour weighted 40/60 (heat pump is 0 then)
    cats = {x["name"]: x["kwh"] for x in plan["categories"]}
    assert abs(sum(cats.values()) - (1.5 + 1.5 + 0.3 * 21 + 6.0 * 6)) < 0.05
    assert abs(plan["kwh"] - sum(cats.values())) < 0.05 and plan["nok"] > 0
    assert [x["name"] for x in plan["upcoming"]] == ["Heat Pump", "Elbillader"]
    assert plan["upcoming"][0]["start"].startswith("2026-11-26T12:00") and not plan["upcoming"][0]["running"]
    assert len(plan["occupancy_24h"]) == 24 and len(plan["price_24h"]) == 24
    assert p["booking"] is None
    # 2.25.2: the status text (the same lines as the status sensor) for the card's info section
    assert isinstance(p["status"], list) and all({"icon", "text", "level"} <= set(x) for x in p["status"])
    assert [x["text"] for x in p["status"]] == [x["text"] for x in c.status_lines()]


def test_v2254_panel_mode_and_occupancy_controls(coordinator):
    c = coordinator
    c.schedule_save = lambda: None
    assert c.overview_payload()["panel_ui"] == {
        "head_mode": True, "head_occupancy": True, "ov_mode": False, "ov_occupancy": False,
        "head_priority": True, "ov_priority": False}
    # a cabin: Mode as buttons on the Overview, no Occupancy in the header; unknown keys are ignored
    ui = c.set_panel_ui({"ov_mode": True, "head_occupancy": False, "bogus": True})
    assert ui == {"head_mode": True, "head_occupancy": False, "ov_mode": True, "ov_occupancy": False,
                  "head_priority": True, "ov_priority": False}
    assert c.overview_payload()["panel_ui"] == ui
    stored = c._collect_store_data()["settings"]["panel_ui"]
    assert stored == ui and json.dumps(stored)
    assert c._parse_panel_ui(stored) == ui and c._parse_panel_ui(None)["head_mode"] is True
    # 2.29.1: settings saved before Priority had its own switch: it is shown where Mode is
    old = c._parse_panel_ui({"head_mode": False, "head_occupancy": True, "ov_mode": True, "ov_occupancy": False})
    assert old["ov_priority"] is True and old["head_priority"] is False


def test_v2293_pipe_cable_uses_the_weather_entity(coordinator):
    """Outdoor sensor 5.6 °C, weather entity -6.8 °C: the cable must heat for -6.8 °C."""
    import asyncio
    c = coordinator
    get, extra = c.hass.states.get, {}
    c.hass.states.get = lambda e: extra.get(e) or get(e)
    hub = dict(c._hub_cfg(), outdoor_temp_sensor="sensor.out_x", weather_entity="weather.x")
    c._hub_cfg = lambda: hub
    extra["sensor.out_x"] = _State(5.6, {"unit_of_measurement": "°C"})
    extra["weather.x"] = _State("cloudy", {"temperature": -6.8, "wind_speed": 3.11, "wind_speed_unit": "m/s"})
    d = {"device_type": "pipe_heating"}
    start = NOW.replace(minute=0)

    async def forecast(*_a):
        return {"weather.x": {"forecast": [{"datetime": (start + timedelta(hours=h)).isoformat(), "temperature": -8.0}
                                           for h in range(1, 72)]}}
    c._call_with_response = forecast
    c._plan_outdoor = asyncio.run(c._async_outdoor_forecast(start))
    assert c.pipe_outdoor_now(d) == (-6.8, "weather")
    assert c.pipe_outdoor_72h(d)[:3] == [-6.8, -8.0, -8.0]
    frac, t_eff = c.pipe_fractions(d)
    assert abs(t_eff[0] - (-6.8 - 0.3 * 3.11)) < 0.01 and frac[0] * 24 > 8
    # a colder local sensor counts too, and the cable's own sensor before both
    extra["sensor.out_x"] = _State(-11.0, {"unit_of_measurement": "°C"})
    assert c.pipe_outdoor_now(d) == (-11.0, "sensor")
    extra["sensor.own"] = _State(-2.8, {"unit_of_measurement": "°C"})
    own = c.pipe_outdoor_72h({**d, "pipe_outdoor_sensor": "sensor.own"})
    assert own[0] == -2.8 and abs(own[1] - (-4.0)) < 1e-6
    # no hourly forecast: the coming hours as now, not as the warm sensor
    extra["sensor.out_x"] = _State(5.6, {"unit_of_measurement": "°C"})

    async def nothing(*_a):
        return None
    c._call_with_response = nothing
    c._plan_outdoor = asyncio.run(c._async_outdoor_forecast(start))
    assert set(c.pipe_outdoor_72h(d)) == {-6.8}


def test_v2293_plan_made_before_the_outdoor_sensor_is_ready(coordinator):
    """After a restart: no sensor and no weather entity yet. Never 5 degrees for a pipe, and a new plan when they are back."""
    import asyncio
    c = coordinator
    get, extra = c.hass.states.get, {}
    c.hass.states.get = lambda e: extra.get(e) or get(e)
    hub = dict(c._hub_cfg(), outdoor_temp_sensor="sensor.out_x", weather_entity="weather.x")
    c._hub_cfg = lambda: hub
    d, start = {"device_type": "pipe_heating"}, NOW.replace(minute=0)
    answer = {}

    async def forecast(*_a):
        return answer
    c._call_with_response = forecast
    c._outdoor_last = None
    c._plan_outdoor = asyncio.run(c._async_outdoor_forecast(start))
    assert set(c.pipe_outdoor_72h(d)) == {-5.0}
    # the forecast is there but starts with the next hour
    answer["weather.x"] = {"forecast": [{"datetime": (start + timedelta(hours=h)).isoformat(), "temperature": -8.0}
                                        for h in range(1, 72)]}
    c._plan_outdoor = asyncio.run(c._async_outdoor_forecast(start))
    assert c._plan_outdoor[0] == -8.0 and c.pipe_outdoor_72h(d)[0] == -8.0
    # nothing new: no new plan; the sensor is back: exactly one
    plans = []

    async def plan():
        plans.append(1)
    c.async_run_planner = plan
    c.hass.async_create_task = lambda coro: asyncio.run(coro)
    c._planner_running = False
    c._replan_when_outdoor_is_back()
    assert not plans
    extra["sensor.out_x"] = _State(-4.0, {"unit_of_measurement": "°C"})
    c._replan_when_outdoor_is_back()
    c._replan_when_outdoor_is_back()
    assert len(plans) == 1
    # lost again: the last known temperature is used
    c._plan_outdoor = asyncio.run(c._async_outdoor_forecast(start))
    extra.clear()
    answer.clear()
    assert asyncio.run(c._async_outdoor_forecast(start))[0] == -4.0


def test_v2293_mild_hour_before_cold_ones_gives_no_long_gap():
    from custom_components.power_controller import pipe_heating as ph
    table = ph.parse_table(ph.DEFAULT_TABLE)
    frac = [ph.hours_per_day(t, table) / 24 for t in [4.7] + [-7.0] * 23 for _ in range(4)]
    text = "".join("#" if x else "." for x in ph.plan_quarters(frac, None, 4, 10))
    assert abs(text.count("#") - sum(frac)) <= 1.5
    assert max(len(x) for x in text.split("#")) <= 20                 # was 31 quarters without heat


def test_v2292_priority_profiles_can_be_turned_off(coordinator):
    import asyncio
    from custom_components.power_controller.const import PriorityProfile
    c = coordinator
    c.schedule_save = lambda: None
    c.async_update_listeners = lambda: None
    replans = []

    async def changed(**kw):
        replans.append(kw)
    c.async_settings_changed = changed
    assert c.overview_payload()["priority_off"] == []
    # Normal can never be turned off; unknown names are ignored
    assert asyncio.run(c.async_set_priority_off(["EV Boost", "Normal", "bogus"])) == ["EV Boost"]
    assert c.overview_payload()["priority_off"] == ["EV Boost"] and not replans
    stored = json.loads(json.dumps(c._collect_store_data()["settings"]))["priority_off"]
    assert c._parse_priority_off(stored) == ["EV Boost"] and c._parse_priority_off(None) == []
    # the profile in use is turned off: back to Normal, with a new plan
    c.priority_profile = PriorityProfile.ECONOMY
    asyncio.run(c.async_set_priority_off(["EV Boost", "Economy"]))
    assert c.priority_profile == PriorityProfile.NORMAL and len(replans) == 1


def test_v2291_card_gets_the_target_of_this_quarter(coordinator):
    c = coordinator
    now = NOW
    eid = next(e for e in c.device_entries if c.device_attributes(e)["device_type"] == "climate_heating")
    idx = c.slot_idx(now)
    c.plan_slots.targets[eid] = [21.0 if i == idx else 18.0 for i in range(288)]
    c._window_hold_dev[eid] = False
    assert c.target_now(eid, now) == 21.0
    assert c.device_attributes(eid)["target_now"] == 21.0
    c._window_hold_dev[eid] = True                       # window open: held at eco
    assert c.target_now(eid, now) < 21.0
    c.plan_slots.targets.pop(eid)
    assert c.target_now(eid, now) is None


def test_v2256_manual_change_released_back_to_the_booking_calendar(coordinator):
    import asyncio
    from custom_components.power_controller.const import GridMode
    c = coordinator
    c.schedule_save = lambda: None
    changed = []

    async def _changed(**kw):
        changed.append(kw)

    async def _replan():
        pass
    c.async_settings_changed = _changed
    c._async_reprice_and_replan = _replan
    assert asyncio.run(c.async_booking_release()) is False and not changed     # no calendar: nothing to release
    c.hub_entry.data["booking_calendar"] = "calendar.bookings"
    h = lambda n: NOW + timedelta(hours=n)  # noqa: E731
    events = [{"summary": "A", "start": h(2).isoformat(), "end": h(10).isoformat()}]

    async def _resp(domain, service, data):
        return {"calendar.bookings": {"events": events}}
    c._call_with_response = _resp
    asyncio.run(c._async_update_booking(NOW))
    assert c.mode == GridMode.AWAY and c.arrival_time == h(2)
    # changed by hand: the calendar is out of control until the next boundary ...
    c.booking_manual_change()
    c.mode, c.arrival_time = GridMode.HOME, None
    assert c.booking_override and c.plan_stays() is None and not c._apply_booking(h(1))
    # ... or until it is released: the calendar's state applies at once
    assert asyncio.run(c.async_booking_release()) is True
    assert c.booking_override is False and c.mode == GridMode.AWAY and c.arrival_time == h(2) and c.departure_time == h(10)
    assert c.plan_stays() == [(h(2), h(10))] and changed == [{"immediate": True}]
    assert c.booking_payload()["override"] is False


def test_v2260_uncontrolled_load_blocks_a_running_heater(coordinator):
    """The rest of the house uses the hour budget: the heater is set to eco instead of running on top."""
    import asyncio
    from custom_components.power_controller import coordinator as cmod
    c = coordinator

    class _St:
        def __init__(self, s, unit="kW", **attrs):
            self.state, self.last_updated, self.last_changed = str(s), NOW, NOW - timedelta(hours=1)
            self.attributes = {"unit_of_measurement": unit, **attrs}
    st = {"sensor.grid": _St(2.0), "sensor.hp_kw": _St(1.5)}
    old_get = c.hass.states.get
    c.hass.states = type("S", (), {"get": staticmethod(lambda e: st.get(e) or old_get(e))})()
    c.hub_entry.data["active_power_sensor"] = "sensor.grid"
    c.device_entries["HP"].data.update(power_sensor="sensor.hp_kw", heater_kind="on_off")
    c.hass.async_create_task = lambda x: x.close()
    c.schedule_save = lambda: None
    c.committed.update(HP=True, EV=False)
    c.plans_15m = {**c.plans_15m, "HP": [1.5] * 72}
    calls = []

    async def _call(domain, service, data, blocking=False):
        calls.append((service, data))
        return True
    c._safe_call = _call
    clock = {"t": NOW}
    real = cmod.dt_util.now, cmod.dt_util.utcnow
    cmod.dt_util.now = cmod.dt_util.utcnow = lambda: clock["t"]
    try:
        def run(minutes):
            for _ in range(minutes * 6):
                clock["t"] += timedelta(seconds=10)
                for x in st.values():
                    x.last_updated = clock["t"]
                asyncio.run(c._async_update_data())
        run(2)
        assert c.allocations["HP"].allowed_kw == 1.5 and c.uncontrolled_kw == pytest.approx(0.5)
        calls.clear()
        st["sensor.grid"] = _St(8.5)                                   # 7 kW outside Power Controller
        run(6)
        assert c.allocations["HP"].reason == "blocked" and c.uncontrolled_kw == pytest.approx(7.0)
        temps = [d["temperature"] for s, d in calls if s == "set_temperature"]
        assert temps and temps[-1] == 18.0                             # eco
    finally:
        cmod.dt_util.now, cmod.dt_util.utcnow = real


def test_v2260_running_appliance_is_on_time_in_the_hh59_plan(coordinator):
    from custom_components.power_controller import coordinator as cmod
    from custom_components.power_controller.appliance_model import ApplianceModel
    c = coordinator
    c.appliances["W"] = ApplianceModel("W", default_kwh=2.0, default_duration_h=2.0)
    c.appliance_status = lambda eid, now=None: {"state_class": "running", "program": None, "start_at": None,
                                                "remaining_h": 1.0, "progress": None}
    real = cmod.dt_util.now
    cmod.dt_util.now = lambda: NOW.replace(minute=59)
    try:
        c.occ_start = NOW.replace(minute=0) + timedelta(hours=1)      # the plan starts with the next hour
        load = c.appliance_expected_15m("W")
    finally:
        cmod.dt_util.now = real
    assert load[0] > 0.5 and load[3] > 0.5 and load[4] == 0.0


def test_v2260_residence_type_order_and_ev_ready_by_departure(coordinator):
    from custom_components.power_controller import coordinator as cmod
    c = coordinator

    def order():
        g = next(g for g in c.overview_payload()["settings"] if g["title"] == "House")
        return [e["key"] for e in g["entities"] if e["key"].endswith("_time")]
    real = cmod.dt_util.now
    cmod.dt_util.now = lambda: NOW
    try:
        c.mode, c.departure_time = cmod.GridMode.HOME, NOW + timedelta(hours=20)
        assert c.overview_payload()["residence"] == c.house_payload()["residence"] == "primary"
        assert order() == ["departure_time", "arrival_time"]
        c.ev_deadline_enabled["EV"] = False
        assert c._device_spec("EV", {})["finish_by"] is None
        c.hub_entry.data["residence_type"] = "part_time"
        assert c.overview_payload()["residence"] == c.house_payload()["residence"] == "part_time"
        assert order() == ["arrival_time", "departure_time"]
        assert c._device_spec("EV", {})["finish_by"] == NOW + timedelta(hours=20)
        c.ev_deadline_enabled["EV"] = True                             # an own Ready by time wins
        assert c._device_spec("EV", {})["finish_by"] == c.finish_by["EV"]
        c.ev_deadline_enabled["EV"], c.departure_time = False, NOW - timedelta(hours=1)
        assert c._device_spec("EV", {})["finish_by"] is None
    finally:
        cmod.dt_util.now = real


def test_v2270_high_hour_after_an_outage_asks_first(coordinator):
    import asyncio
    from custom_components.power_controller.energy_meter import ClosedHour
    from custom_components.power_controller.notifier import ACTION_HOUR_OK
    c = coordinator                                                    # NOW = 2026-11-26 11:20
    tasks = []
    c.hass.async_create_task = tasks.append
    c.schedule_save = lambda: None

    async def _nop(*a, **k):
        return None
    c.async_run_price_update = c.async_run_planner = c._async_persist_state = c._safe_call = _nop
    pe = c.price_engine
    pe.set_selected_tariff_kw(5.0)
    pe.daily_peaks = {"2026-11-24": 4.9, "2026-11-25": 4.9, "2026-11-23": 4.9}
    hour = NOW.replace(minute=0) - timedelta(hours=1)
    w = c.meter_watch["power"]
    w.update(hour - timedelta(minutes=30), 2.0)
    w.update(hour + timedelta(minutes=30), 2.0)                        # out 09:30–10:30
    asyncio.run(c._async_process_hourly_rollover(NOW, ClosedHour(hour, 9.0, "integrated")))
    assert "2026-11-26" not in pe.daily_peaks and pe.pending_tariff_kw == 0.0
    p = c.overview_payload()["daily_peaks"]
    assert [(x["hour"], x["kwh"], x["decision"]) for x in p["hour_checks"]] == [(hour.isoformat(), 9.0, None)]
    key = f"hour_check:{hour.isoformat()}"
    cond = c._notification_conditions(NOW)
    assert "9.00 kWh" in cond[key]["message"]
    assert not any(k.startswith("step_pending") for k in cond)
    # stored and restored
    saved = json.loads(json.dumps(c._collect_store_data()))
    assert saved["hour_checks"][0]["kwh"] == 9.0 and saved["own_uncertain"]
    # confirmed from the phone: only now the higher step is proposed
    c._handle_notify_action(types.SimpleNamespace(data={"action": f"{ACTION_HOUR_OK}|{hour.isoformat()}"}))

    async def _stats(start, end):
        return [(NOW.replace(day=d, hour=h, minute=0), v) for d in (23, 24, 25) for h, v in ((7, 1.0), (8, 4.9))] + [(hour, 9.0)]
    c._async_meter_hour_stats = _stats
    asyncio.run(tasks[-1])
    assert pe.daily_peaks["2026-11-26"] == 9.0 and pe.pending_tariff_kw == 10.0
    cond = c._notification_conditions(NOW)
    assert key not in cond and any(k.startswith("step_pending") for k in cond)
    # changed to wrong on the panel
    p = asyncio.run(c.async_hour_check("hour_wrong", [hour.isoformat()]))
    assert p["hour_checks"][0]["decision"] == "rejected" and pe.pending_tariff_kw == 0.0
    with pytest.raises(ValueError):
        asyncio.run(c.async_hour_check("hour_ok", ["2026-11-01T00:00:00+00:00"]))
    for t in tasks:
        if hasattr(t, "close"):
            t.close()


def test_v2270_acknowledge_from_phone_and_panel(coordinator):
    import asyncio
    c = coordinator
    c.schedule_save = lambda: None
    c.notifier.evaluate({"safe_mode": {"message": "x"}}, NOW)
    c._handle_notify_action(types.SimpleNamespace(data={"action": "PC_ACK|safe_mode"}))
    assert c.notifications_payload()["open"][0]["acked_at"] == NOW.isoformat()
    assert c._collect_store_data()["notifier"]["acked"] == {"safe_mode": NOW.isoformat()}
    p = asyncio.run(c.async_notify_action("unack", {"key": "safe_mode"}))
    assert p["open"][0]["acked_at"] is None and p["open"][0]["can_ack"]
    with pytest.raises(ValueError):
        asyncio.run(c.async_notify_action("ack", {"key": "device_dead:gone"}))


def test_v2270_legionella_symbol(coordinator):
    c = coordinator
    c.store.data["legionella_last_ok"] = {"T": (NOW - timedelta(days=6)).isoformat()}
    assert c.legionella_status("T") == {"legionella_interval_days": 7, "legionella_ok": True, "legionella_warn_days": 8,
                                        "legionella_overdue": False, "legionella_warn": False,
                                        "legionella_seen": False}
    c.store.data["legionella_last_ok"]["T"] = (NOW - timedelta(days=7)).isoformat()
    assert c.legionella_status("T")["legionella_ok"] is False
    assert c.legionella_status("never")["legionella_ok"] is False


def _car_rig(c, **data):
    st = {"switch.charge": _EvSt("on"), "sensor.tx": _EvSt("812"), "sensor.status": _EvSt("SuspendedEVSE"),
          "sensor.evp": _EvSt(0.0, "kW"), "device_tracker.car": _EvSt("home"), "switch.timer": _EvSt("off"),
          "time.start": _EvSt("22:00:00"), "time.stop": _EvSt("06:00:00"), "switch.climate": _EvSt("off"),
          "sensor.req": _EvSt("no_request"), "sensor.left": _EvSt(0, "min"), "sensor.car_out": _EvSt(-4.0, "°C")}
    calls = _ev_rig(c, st)
    c.device_entries["EV"].data.update(
        ev_charge_switch="switch.charge", ev_transaction_sensor="sensor.tx", ev_status_sensor="sensor.status",
        power_sensor="sensor.evp", ev_min_current_a=6, nominal_current_a=32, ev_location_entity="device_tracker.car",
        ev_timer_switch="switch.timer", ev_timer_start="time.start", ev_timer_stop="time.stop",
        ev_climate_entity="switch.climate", ev_climate_request_sensor="sensor.req",
        ev_climate_time_left_sensor="sensor.left", ev_outdoor_sensor="sensor.car_out", **data)
    return st, calls


def test_v2280_away_and_timer_block_charging(coordinator):
    c = coordinator
    st, _ = _car_rig(c)
    d = c.device_cfg("EV")
    assert c.ev_charge_block("EV", d, NOW) is None and c.ev_planned_kw_now("EV", d, 6.0) == 6.0
    spec = c._device_spec("EV", {})
    assert spec["connected"] and spec["charge_mask_15m"] is None and spec["outdoor_temps_72h"][0] == -4.0
    st["switch.timer"] = _EvSt("on")                                   # 11:20 is outside 22–06
    assert "22:00–06:00" in c.ev_charge_block("EV", d, NOW) and c.ev_planned_kw_now("EV", d, 6.0) == 0.0
    assert sum(c._device_spec("EV", {})["charge_mask_15m"]) == 3 * 32
    st["switch.timer"] = _EvSt("unavailable")                          # the last known window counts
    assert c.ev_timer_window("EV", d) == (1320, 360)
    st["switch.timer"] = _EvSt("off")
    assert c.ev_timer_window("EV", d) is None
    st["device_tracker.car"] = _EvSt("not_home")
    assert c._device_spec("EV", {})["connected"] is False and c.ev_planned_kw_now("EV", d, 6.0) == 0.0
    st["device_tracker.car"] = _EvSt("unavailable")                    # unknown: the plug decides, as before
    assert c._device_spec("EV", {})["connected"] is True
    st["sensor.car_out"].last_updated = NOW - timedelta(hours=5)
    assert c.ev_car_temp(d) is None
    json.dumps(c.device_attributes("EV"))


def test_v2280_preheating_gets_power_when_the_car_is_full(coordinator):
    import asyncio
    from custom_components.power_controller.const import DeviceAllocation, DistStatus
    c = coordinator
    st, calls = _car_rig(c)
    d = c.device_cfg("EV")
    c.target_soc["EV"] = 40.0                                          # 46 %: target reached
    c._device_spec("EV", {})
    c._update_ev_cars(NOW, 10.0)
    assert not c.ev_preheating("EV")
    st["switch.climate"] = _EvSt("on")                                 # on, but asked for from inside the car
    c._update_ev_cars(NOW, 10.0)
    assert not c.ev_preheating("EV")
    st["sensor.req"], st["sensor.left"], st["switch.timer"] = _EvSt("now_from_remote"), _EvSt(25, "min"), _EvSt("on")
    planned = []
    c.hass.async_create_task = lambda co: (planned.append(co.__name__), co.close())
    c._update_ev_cars(NOW, 10.0)
    assert c.ev_preheating("EV") and "async_run_planner" in planned
    assert c.ev_preheat_until("EV", d, NOW) == NOW + timedelta(minutes=25)
    kw = c.ev_planned_kw_now("EV", d, 0.0)                             # also outside the car's charge timer
    assert 3.5 < kw < 4.5
    spec = c._device_spec("EV", {})
    assert sum(spec["preheat_15m"]) / 4 == pytest.approx(c.ev_preheat_kw("EV", d) * 25 / 60, abs=0.05)
    # a paused session is resumed at once, not after the restart pause
    c._last_ev_target_a["EV"] = 0
    c._last_ev_cmd_kind["EV"] = "tx_default"
    c._last_switch_ts["EV"] = NOW - timedelta(minutes=1)
    c.allocations["EV"] = DeviceAllocation("EV", kw, kw / 0.23, DistStatus.PRIORITIZED)
    run = lambda t: asyncio.run(c._actuate_ev_charger(t, "EV", d, {"L1": 32.0, "L2": 32.0, "L3": 32.0}, 10.0))  # noqa: E731
    run(NOW)
    assert [_limit(x) for x in calls] == [("TxDefaultProfile", int(kw / 0.23))]
    # an old "running" value from the car is dropped after an hour, until it changes
    c._update_ev_cars(NOW + timedelta(minutes=61), 10.0)
    assert not c.ev_preheating("EV")
    c._update_ev_cars(NOW + timedelta(minutes=62), 10.0)
    assert not c.ev_preheating("EV")


def test_v2280_full_car_keeps_the_session_for_a_planned_preheating(coordinator):
    import asyncio
    from custom_components.power_controller.const import DeviceAllocation, DistStatus
    c = coordinator
    st, calls = _car_rig(c)
    d = c.device_cfg("EV")
    c.target_soc["EV"] = 40.0
    c.plans_15m = {**c.plans_15m, "EV": [0.0] * 72}
    c.allocations["EV"] = DeviceAllocation("EV", 0.0, 0.0, DistStatus.HOLD)
    run = lambda t: asyncio.run(c._actuate_ev_charger(t, "EV", d, {"L1": 32.0, "L2": 32.0, "L3": 32.0}, 10.0))  # noqa: E731
    c.ev_ready_times["EV"] = [NOW + timedelta(hours=20)]
    c._last_ev_target_a["EV"] = 16
    run(NOW)
    assert [_limit(x) for x in calls] == [("TxDefaultProfile", 0)]      # paused, Charge Control stays on
    calls.clear()
    c.ev_ready_times["EV"] = []
    c._last_switch_ts.pop("EV", None)
    run(NOW + timedelta(hours=1))
    assert ("switch", "turn_off", {"entity_id": "switch.charge"}) in calls


def test_v2280_calendar_replans_confirms_and_learns(coordinator):
    import asyncio
    c = coordinator
    st, _ = _car_rig(c, ev_preheat_calendar="calendar.heat")
    d = c.device_cfg("EV")
    c.target_soc["EV"] = 40.0
    ready = NOW + timedelta(minutes=20)

    async def _resp(dom, svc, data):
        return {"calendar.heat": {"events": [{"start": ready.isoformat(), "end": (ready + timedelta(hours=1)).isoformat()}]}}
    c._call_with_response = _resp
    c._device_spec("EV", {})
    asyncio.run(c._async_read_preheat_calendar("EV", "calendar.heat", NOW))
    assert c.ev_ready_times["EV"] == [ready]
    tasks = []
    c.hass.async_create_task = lambda co: (tasks.append(co.__name__), co.close())
    c._update_ev_cars(NOW, 10.0)                                       # should have started 10 min ago, not confirmed
    assert not c.ev_preheating("EV") and "async_run_planner" in tasks
    c._update_ev_cars(NOW - timedelta(minutes=5), 10.0)                 # within 10 min: offered in advance
    assert c.ev_preheating("EV")
    # measured: 3.9 kW with room to spare
    st["switch.climate"], st["sensor.req"], st["sensor.evp"] = _EvSt("on"), _EvSt("timer"), _EvSt(3.9, "kW")
    c._last_ev_target_a["EV"] = 20
    for i in range(120):
        c._update_ev_cars(NOW + timedelta(seconds=10 * i), 10.0)
    st["switch.climate"] = _EvSt("off")
    c._update_ev_cars(NOW + timedelta(minutes=21), 10.0)
    assert c.ev_preheat_learned["EV"] == [[-4.0, 3.9]]
    assert c._collect_store_data()["ev_preheat_learned"] == {"EV": [[-4.0, 3.9]]}
    tasks.clear()                                                      # ready time passed: no new plan for that
    c._update_ev_cars(NOW + timedelta(minutes=22), 10.0)
    assert "async_run_planner" not in tasks
