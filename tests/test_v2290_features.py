"""2.29.0: extra heating time before an arrival, automatic mode changes, legionella settings per tank,
other heat sources, signed commands, EV default time, target notifications."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from custom_components.power_controller.arrival import LeadCurve, arrivals, lead_slots, warmup_start
from custom_components.power_controller.const import DeviceType, GridMode, PhasePair
from custom_components.power_controller.external_heat import ExternalHeatWatch
from custom_components.power_controller.planner import EnergyPlanner
from custom_components.power_controller.thermodynamics import ThermalZoneModel
from test_coordinator_card_contract import NOW as CNOW, _Entry, _State, coordinator  # noqa: F401

NOW = datetime(2026, 12, 7, 0, 0, tzinfo=timezone.utc)


# ---------------------------------------------------------------- arrival curve
def test_curve_points_line_cap_and_short_absence():
    c = LeadCurve()
    assert c.hours(15) == 0 and c.hours(25) == 0 and c.hours(-10) == pytest.approx(6)
    assert c.hours(2.5) == pytest.approx(3)
    assert c.hours(-20) == pytest.approx(8.4) and c.hours(-60) == 12
    assert c.hours(-10, 12) == pytest.approx(3) and c.hours(-10, 48) == pytest.approx(6)
    assert LeadCurve(0, 1, 0, 5).hours(-1) == 5          # no line: no division by zero


def test_arrivals_in_the_horizon():
    away = [True] * 4 + [False] * 4 + [True] * 8 + [False] * 2
    assert arrivals(away, 0.25, 10.0) == [(4, 11.0), (16, 2.0)]
    assert arrivals(away, 0.25, None)[0] == (4, None)
    assert arrivals([False] * 4, 1, None) == []
    assert lead_slots(LeadCurve(), [-10.0] * 96, 40, None, 0.25) == 24


def test_warmup_start():
    assert warmup_start([10, 10, 10, 13, 17, 21], 10, 6) == 3
    assert warmup_start([12, 10, 10, 12, 10, 10, 15, 21], 12, 8) == 6      # cheap heat stored earlier is no warm-up
    assert warmup_start([20, 20, 20], 20, 3) is None


def _room(**k):
    return {"entry_id": "HP", "device_type": DeviceType.CLIMATE_HEATING, "phase_pair": PhasePair.L1_L2,
            "nominal_power_kw": 4.0, "plan_priority": 1, "committed": True, "zone_id": "z", "alpha": 0.8, "beta": 0.02,
            "current_temp": 10.0, "oot_temp": 10.0, "target_temps_72h": [21.0] * 72, "eco_temp": 17.0,
            "comfort_temp": 21.0, "comfort_tolerance_c": 0.5, "room_type": "living_room", "heater_kind": "stepless", **k}


def _plan(dev, t_out, arrival_h=40):
    p = EnergyPlanner()
    p.optimize_72h(NOW, GridMode.AWAY, [1.0] * 288, [t_out] * 72, [0.3] * 72, 10.0, 63.0, [dev],
                   arrival_time=NOW + timedelta(hours=arrival_h))
    assert p.last_result.solver == "lp"
    return p.last_result


def test_room_is_warm_hours_before_a_cold_arrival():
    r = _plan(_room(arrival_curve=LeadCurve()), -10.0)
    assert r.predicted_temps["HP"][34 * 4 - 1] >= 20.4           # 6 h before the arrival at 40 h
    assert 0 < r.warmup_start["HP"] < 34 * 4
    plain = _plan(_room(), -10.0)
    assert plain.predicted_temps["HP"][34 * 4 - 1] < 19.5 and plain.predicted_temps["HP"][40 * 4 - 1] >= 20.4
    assert r.warmup_start["HP"] < plain.warmup_start["HP"]


def test_no_extra_time_when_mild_and_night_arrival_gets_comfort():
    mild = _plan(_room(arrival_curve=LeadCurve()), 15.0)
    assert mild.targets["HP"][39 * 4] == 10.0
    night = _room(arrival_curve=LeadCurve(), target_temps_72h=[17.0] * 72)
    r = _plan(night, 15.0)
    assert r.targets["HP"][40 * 4] == 21.0 and r.targets["HP"][43 * 4] == 17.0
    bed = _plan({**night, "room_type": "bedroom"}, 15.0)
    assert max(bed.targets["HP"]) == 17.0


# ---------------------------------------------------------------- legionella
def _tank(**k):
    return {"entry_id": "T", "device_type": DeviceType.CLIMATE_HOTWATER, "phase_pair": PhasePair.L1_L2,
            "nominal_power_kw": 2.0, "plan_priority": 1, "committed": True, "current_temp": 60.0, "nominal_temp": 65.0,
            "tank_volume_l": 200.0, "last_legionella_ts": None, **k}


def test_legionella_cycle_length_and_setpoint_follow_the_tank():
    assert EnergyPlanner.legionella_hours(_tank(legionella_temp=60, legionella_hold_min=0), 2.0, 200.0) == 1
    assert EnergyPlanner.legionella_hours(_tank(), 2.0, 200.0) == 4          # 1.4 h heating + 2 h
    assert EnergyPlanner.legionella_hours(_tank(current_temp=None, legionella_hold_min=0), 2.0, 200.0) == 2
    p = EnergyPlanner()
    p.optimize_72h(NOW, GridMode.HOME, [1.0] * 72, [0.0] * 72, [0.3] * 72, 10.0, 63.0,
                   [_tank(legionella_temp=75, legionella_hold_min=60)])
    r = p.last_result
    assert max(r.setpoints["T"]) == 77.0 and max(r.predicted_temps["T"]) >= 75.0


# ---------------------------------------------------------------- other heat
def test_hot_water_profile():
    """2.29.3: the tank stays near its nominal temperature and goes before the room when capacity is short."""
    def run(profile, cap, mode=GridMode.HOME, **room):
        p = EnergyPlanner()
        p.optimize_72h(NOW, mode, [1.0, 1.0, 1.0, 1.0, 3.0, 3.0, 3.0, 3.0] * 36, [-10.0] * 72, [0.3] * 72, cap, 63.0,
                       [_room(plan_priority=5, current_temp=20.0, **room),
                        _tank(plan_priority=5, current_temp=55.0, last_legionella_ts=NOW)], priority_profile=profile)
        assert p.last_result.solver == "lp"
        t = p.last_result.predicted_temps
        return min(t["T"][24:192]), max(t["T"][:192]), sum(t["HP"][:192]) / 192
    normal, hot = run("Normal", 10.0), run("Hot Water", 10.0)
    assert normal[0] < 52.0 and hot[0] >= 59.5 and hot[1] <= 65.5       # nominal 65 °C is still the ceiling
    # nobody home: no hot water for comfort
    assert run("Hot Water", 10.0, GridMode.AWAY)[0] < 55.0
    # not enough for both (a weak heater needs all of it): the room pays for the hot water
    normal, hot = run("Normal", 2.2, alpha=0.3), run("Hot Water", 2.2, alpha=0.3)
    assert hot[0] > normal[0] + 5.0 and hot[2] < normal[2]


def _run(watch, rows, zone):
    seen = []
    for i, (a, b, kw) in enumerate(rows):
        if watch.observe(NOW + timedelta(minutes=15 * i), a, b, 0.0, kw, 0.25, zone.alpha, zone.beta,
                         zone.seed_alpha, zone.seed_beta):
            seen.append(i)
    return seen


def test_fireplace_is_noticed_heaters_are_not():
    zone = ThermalZoneModel("z", alpha=0.8, beta=0.03)
    w = ExternalHeatWatch()
    rows = [(20.0, 20.0, 1.0), (20.0, 20.4, 0.2), (20.4, 21.2, 0.0), (21.2, 22.0, 0.0)]
    assert _run(w, rows, zone)
    assert w.active(NOW + timedelta(hours=3)) and not w.active(NOW + timedelta(hours=13))
    # the heater warms the room 1.4 times faster than the model thinks: still the heater
    t, rows = 15.0, []
    for _ in range(12):
        n = t + (0.8 * 1.4 * 2.0 - 0.03 * t) * 0.25
        rows.append((t, n, 2.0)); t = n
    assert _run(ExternalHeatWatch(), rows, zone) == []
    # cooling and sensor noise
    assert _run(ExternalHeatWatch(), [(20, 19.9, 0), (19.9, 20.0, 0), (20.0, 19.8, 0), (19.8, 19.7, 0)], zone) == []


def test_steps_with_the_fire_are_taken_back():
    zone, w = ThermalZoneModel("z", alpha=0.8, beta=0.03), ExternalHeatWatch()
    w.snapshot(zone)
    zone.update_rls(20.0, 20.4, 0.0, 0.3, 0.25)
    assert zone.alpha != 0.8
    assert w.roll_back(zone) and zone.alpha == 0.8 and zone.beta == 0.03


# ---------------------------------------------------------------- coordinator
def _quiet(c):
    async def noop(*a, **k):
        return None
    c.async_run_planner = c.async_request_refresh = c.async_run_price_update = noop
    c.schedule_save = lambda: None
    c.hass.async_create_task = lambda x: x.close()
    c.startup_wait = False


def test_away_arriving_home_with_notification(coordinator):  # noqa: F811
    c = coordinator
    _quiet(c)
    c.mode, c.arrival_time = GridMode.AWAY, CNOW + timedelta(hours=5)
    c.plan_slots.warmup_start = {"HP": 3}
    c._update_mode_transitions(CNOW)
    assert c.mode == GridMode.AWAY                       # slot 1 now, warm-up from slot 3
    c._update_mode_transitions(CNOW + timedelta(hours=2))
    assert c.mode == GridMode.ARRIVING
    msg = [v["message"] for k, v in c._notification_conditions(CNOW).items() if k.startswith("mode_changed")]
    assert len(msg) == 1 and "Away to Arriving" in msg[0]
    c._update_mode_transitions(CNOW + timedelta(hours=5))
    assert c.mode == GridMode.HOME and c.arrived_at and c.arrival_time is None
    assert "Arriving to Home" in c.auto_mode["text"]


def test_mode_message_waits_for_the_quiet_hours(coordinator):  # noqa: F811
    c = coordinator
    _quiet(c)
    night = CNOW.replace(hour=3, minute=0)
    c.auto_mode = {"ts": night.isoformat(), "text": "x"}
    sent = lambda now: [m for m in c.notifier.evaluate(  # noqa: E731
        {k: v for k, v in c._notification_conditions(now).items() if k.startswith("mode_")}, now)]
    assert sent(night) == []
    morning = night.replace(hour=7, minute=1)
    assert len(sent(morning)) == 1 and sent(morning + timedelta(minutes=5)) == []
    assert sent(morning + timedelta(hours=2)) == [] and sent(morning + timedelta(hours=3)) == []


def test_legionella_counts_normal_operation(coordinator):  # noqa: F811
    c = coordinator
    _quiet(c)
    states = {"sensor.water": _State(62, {"unit_of_measurement": "°C"})}
    old = c.hass.states.get
    c.hass.states = SimpleNamespace(get=lambda e: states.get(e) or old(e))
    c.register_subentry(_Entry("T", "Tank", {
        "entry_type": "device", "device_type": DeviceType.CLIMATE_HOTWATER, "phase_pair": PhasePair.L1_L2,
        "nominal_power_kw": 2.0, "target_entity": "switch.tank", "water_temp_sensor": "sensor.water",
        "legionella_temp_c": 60, "legionella_hold_min": 30}))
    for i in range(29):
        asyncio.run(c._async_run_slow_loop(CNOW + timedelta(minutes=i)))
    assert not c.legionella_status("T")["legionella_ok"]
    asyncio.run(c._async_run_slow_loop(CNOW + timedelta(minutes=29)))
    assert c.legionella_status("T")["legionella_ok"]
    assert c.legionella_cfg({}) == (70.0, 120.0) and c.legionella_cfg({"legionella_hold_min": 0})[1] == 0


def test_learning_only_when_empty(coordinator):  # noqa: F811
    c = coordinator
    c.zone_cfg["z1"] = {"name": "Cabin", "other_heat": "empty"}
    assert "empty" in c.zone_other_heat_block("z1", CNOW)
    c.mode, c.away_since = GridMode.AWAY, CNOW - timedelta(hours=2)
    assert c.zone_other_heat_block("z1", CNOW)
    c.away_since = CNOW - timedelta(hours=7)
    assert c.zone_other_heat_block("z1", CNOW) is None
    c.zone_cfg["z1"]["other_heat"] = "none"
    c.mode = GridMode.HOME
    assert c.zone_other_heat_block("z1", CNOW) is None


def test_commands_are_signed(coordinator):  # noqa: F811
    c = coordinator
    fired, calls = [], []
    c.hass.bus = SimpleNamespace(async_fire=lambda t, d, context=None: fired.append((t, d, context)))

    async def call(d, s, data, blocking=False, context=None):
        calls.append(context)
    c.hass.services = SimpleNamespace(has_service=lambda *a: True, async_call=call)
    c.mode = GridMode.ARRIVING
    asyncio.run(c._safe_call("climate", "set_temperature", {"entity_id": "climate.heat_pump", "temperature": 21.0}))
    (t1, d1, ctx), (t2, d2, _) = fired
    assert t1 == "power_controller_command" and ctx is calls[0] and ctx is not None
    assert t2 == "logbook_entry" and d2["entity_id"] == "climate.heat_pump" and d2["name"] == "Power Controller"
    assert d1["message"] == "set 21 °C – heating for the arrival"
    asyncio.run(c._safe_call("notify", "phone", {"message": "x"}))
    assert len(fired) == 2 and calls[1] is None


def test_ev_ready_by_default(coordinator):  # noqa: F811
    c = coordinator
    _quiet(c)
    morning = (CNOW + timedelta(days=1)).replace(hour=8, minute=0)
    for old in (None, CNOW - timedelta(days=3)):
        c.finish_by["EV"] = old
        c.ev_default_finish_by("EV")
        assert c.finish_by["EV"] == morning
    later = CNOW + timedelta(hours=3)
    c.finish_by["EV"] = later
    c.ev_default_finish_by("EV")
    assert c.finish_by["EV"] == later
    c.finish_by["EV"] = None
    c.ev_default_finish_by("EV", only_past=True)
    assert c.finish_by["EV"] is None


def test_target_notifications(coordinator):  # noqa: F811
    c = coordinator
    _quiet(c)
    c.plan_result.targets = {"HP": [21.5] * 72}
    c.plan_result.predicted_temps = {"HP": [18.0] * 72}
    c.plan_result.comfort_starts = {"HP": [(5, 21.5)]}
    states = {"sensor.room": _State(18.0, {"unit_of_measurement": "°C"}), "sensor.hp": _State(0.0, {"unit_of_measurement": "kW"}),
              "climate.heat_pump": _State("heat", {"temperature": 22.0, "current_temperature": 18.0})}
    old = c.hass.states.get
    c.hass.states = SimpleNamespace(get=lambda e: states.get(e) or old(e))
    c.device_entries["HP"].data["power_sensor"] = "sensor.hp"
    kinds = lambda now: {k.split(":")[0] for k in c._target_conditions(now)}  # noqa: E731
    assert kinds(CNOW) == set()
    assert kinds(CNOW + timedelta(minutes=20)) == {"room_unmet"}
    assert kinds(CNOW + timedelta(minutes=35)) == {"room_unmet", "no_response"}
    assert kinds(CNOW + timedelta(minutes=95)) == {"room_unmet", "no_response", "room_behind"}
    assert any("brukar ikkje straum" in x["text"] or "temperatur i tide" in x["text"] for x in c.status_lines(CNOW))
    states["sensor.room"] = _State(21.4, {"unit_of_measurement": "°C"})
    states["sensor.hp"] = _State(1.2, {"unit_of_measurement": "kW"})
    c.plan_result.predicted_temps = {"HP": [21.5] * 72}
    assert kinds(CNOW + timedelta(minutes=96)) == set() and c._target_problems == {}
