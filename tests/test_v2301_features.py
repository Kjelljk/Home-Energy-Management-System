"""2.30.1: heating cables within their switching limit, Arriving follows the plan, own schedules before Occupancy,
young room models, one model per room (also with a floor heater in it), a tank that stops itself."""
from __future__ import annotations

import asyncio
import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from custom_components.power_controller import pipe_heating as ph
from custom_components.power_controller.const import DeviceType, GridMode, PhasePair
from custom_components.power_controller.floor_heat import FloorModel, floor_temps, hold_floor
from custom_components.power_controller.planner import EnergyPlanner
from custom_components.power_controller.thermodynamics import ALPHA_MAX, BETA_MIN, ThermalZoneModel
from test_coordinator_card_contract import NOW as CNOW, _Entry, _State, coordinator  # noqa: F401

NOW = datetime(2026, 12, 7, 0, 0, tzinfo=timezone.utc)
C = {"unit_of_measurement": "°C"}
KW = {"unit_of_measurement": "kW"}


def _states(c, **extra):
    """Own states on top of the fixture's; keys with __ for the dot."""
    own, old = {k.replace("__", "."): v for k, v in extra.items()}, c.hass.states.get
    c.hass.states.get = lambda e: own.get(e) or old(e)
    return own


def _quiet(c):
    async def noop(*a, **k):
        return None
    c.async_run_planner = c.async_request_refresh = c.async_run_price_update = noop
    c.schedule_save = lambda: None
    c.hass.async_create_task = lambda x: x.close()
    c.startup_wait = False


# ---------------------------------------------------------------- 1: heating cables
def test_cable_account():
    assert ph.owed_after(1.0, 0.25, False, 2.0) == 1.5 and ph.owed_after(1.0, 0.25, True, 2.0) == -0.5
    assert ph.owed_after(5.0, 0.0, False, 1.0) == 0.0                    # no heat needed: nothing owed
    assert ph.owed_after(11.9, 0.5, False, 5.0) == ph.OWED_MAX_H and ph.owed_after(-11.9, 0.5, True, 5.0) == -ph.OWED_MAX_H
    # 10 switchings a day = 5 blocks: 7 h a day in blocks of about 1.4 h
    assert 1.3 <= ph.block_hours(7 / 24, 4, 10) <= 1.5
    assert ph.block_hours(0, 4, 10) == 0 and ph.block_hours(1, 4, 10) == 0


def test_cable_starts_in_its_block_and_finishes_it():
    f, b = 7 / 24, 1.4
    assert ph.wants_heat(f, 0.2, True, b, None) and not ph.wants_heat(f, 0.2, False, b, None)
    assert not ph.wants_heat(f, -0.2, True, b, None)                     # already paid for
    assert ph.wants_heat(f, 2.0, False, b, None)                         # overdue: does not wait for the plan
    assert ph.wants_heat(f, -0.5, False, b, 0.5)                         # a started block is not cut short
    assert not ph.wants_heat(f, -0.1, True, b, 1.5) and ph.wants_heat(f, 0.1, False, b, 1.5)
    assert ph.wants_heat(1.0, -9, False, 0, None) and not ph.wants_heat(0.0, 9, True, 0, 1.0)


def test_cable_goes_on_only_when_it_can_go_off_again():
    used = [NOW - timedelta(hours=h) for h in range(2, 11)]              # 9 of 10 used today
    assert not ph.may_switch(used, NOW, 4, 10, on=True) and ph.may_switch(used, NOW, 4, 10)
    assert ph.may_switch(used[:8], NOW, 4, 10, on=True)
    assert ph.may_switch([], NOW, 1, 0, on=True) and ph.may_switch(used, NOW, 0, 0, on=True)
    # no switching left to come back on: it stays on
    assert not ph.may_pause(used, NOW, 1.0, 4, 10) and ph.may_pause(used, NOW, 20.0, 4, 10) and ph.may_pause([], NOW, 1.0, 4, 10)


def _cable(c, hours, max_hour=4, max_day=10, days=2, blocked=lambda t: False, step_s=60):
    """The cable run by the control loop, with a new plan at every xx:59. Per day: hours on, switchings;
    and the highest number of switchings in any hour and any 24 hours."""
    _quiet(c)
    st = _State("off")
    st.last_changed = CNOW - timedelta(days=9)
    _states(c, switch__cable=st)
    c.register_subentry(_Entry("P", "Cable", {
        "entry_type": "device", "device_type": DeviceType.PIPE_HEATING, "phase_pair": PhasePair.L1_L2,
        "target_entity": "switch.cable", "nominal_power_kw": 0.1, "pipe_max_switch_hour": max_hour, "pipe_max_switch_day": max_day}))
    c.committed["P"], c.warning_active = True, False
    frac = [hours / 24.0] * 72
    c.pipe_fractions = lambda d: (frac, [-3.0] * 72)
    d, clock, switched = c.device_cfg("P"), {}, []

    async def call(domain, service, data, **_k):
        st.state, st.last_changed = ("on" if service == "turn_on" else "off"), clock["t"]
        switched.append(clock["t"])
        return True
    c._safe_call = call
    spec = {"nominal_power_kw": 0.1, "pipe_fraction_72h": frac, "pipe_max_switch_hour": max_hour, "pipe_max_switch_day": max_day}

    def plan(start):
        c.plan_start = start
        c.pipe_quarters["P"] = EnergyPlanner.pipe_profile(spec, start, 288, 4, [1.0, 2.0, 1.5, 1.0] * 72)[1]
    t = CNOW.replace(hour=0, minute=0)
    plan(t)
    on, loop = [], asyncio.new_event_loop()
    c.sim = []                                     # (time, on, wants heat, no room, planned / limiter switching)
    try:
        for i in range(days * 86400 // step_s):
            clock["t"] = t
            if t.minute == 59 and t.second == 0:
                plan(t + timedelta(minutes=1))
            c._update_pipes(t)
            want, full = bool(c._pipe_want["P"]), blocked(t)
            loop.run_until_complete(c._actuate_pipe(t, "P", d, "switch.cable", want and not full, want and full))
            on.append(st.state == "on")
            kind = next((k for k, x in (("planned", c._pipe_switch_ts), ("limiter", c._pipe_limiter_ts)) if x["P"][-1:] == [t]), None)
            c.sim.append((t, on[-1], want, full, kind))
            t += timedelta(seconds=step_s)
    finally:
        loop.close()
    n = 86400 // step_s
    most = lambda s: max((sum(1 for y in switched if 0 <= (x - y).total_seconds() < s) for x in switched), default=0)  # noqa: E731
    return [sum(on[k * n:(k + 1) * n]) * step_s / 3600 for k in range(days)], switched, most(3600), most(86400)


@pytest.mark.parametrize("hours", [1.0, 1.5, 7.0, 14.0, 24.0])
def test_cable_gets_its_heat_within_the_limit(coordinator, hours):  # noqa: F811
    on, switched, hour, day = _cable(coordinator, hours)
    assert hour <= 4 and day <= 10
    assert sum(on) / 2 == pytest.approx(hours, abs=max(0.5, 0.08 * hours))
    # no one-minute pulse when a new plan is made at xx:59: every heating period is at least a quarter of an hour
    assert switched and all((off - start).total_seconds() >= 895 for start, off in zip(switched[::2], switched[1::2]))


def test_cable_makes_up_for_time_without_capacity(coordinator):  # noqa: F811
    c, start = coordinator, CNOW.replace(hour=0, minute=0)
    on, _sw, hour, day = _cable(c, 7.0, blocked=lambda t: 6 <= (t - start).total_seconds() / 3600 < 16)
    assert hour <= 4 and day <= 10 and sum(on) == pytest.approx(14.0, abs=1.5)


def test_cable_held_off_in_the_frost_is_reported_without_a_thermometer(coordinator):  # noqa: F811
    c, start = coordinator, CNOW.replace(hour=0, minute=0)
    _cable(c, 14.0, days=1, blocked=lambda t: t >= start + timedelta(hours=16))
    now = start + timedelta(days=1)
    c.warning_active = False
    msg = c._notification_conditions(now)["pipe_frost:P"]["message"]
    assert "14.0 h a day" in msg and "capacity step has no room" in msg
    a = c.pipe_attributes("P", c.device_cfg("P"), now)
    assert a["pipe_owed_h"] > 2 and a["pipe_block_min"] >= 120
    assert a["pipe_want_on"] and a["pipe_next_change"] is None      # held off: not "off at ..."
    c.committed["P"] = False
    c._update_pipes(now)
    assert "pipe_frost:P" not in c._notification_conditions(now)


# ---------------------------------------------------------------- 2-4: Arriving, Away and own schedules
def _sent(c, planned, now=CNOW):
    out = []

    async def record(_now, _eid, _entity, temp, force=False):
        out.append(temp)
    c._set_climate = record
    c.plan_result.setpoints = c.plan_slots.setpoints = {"HP": [planned] * 72}
    asyncio.run(c._actuate_climate_heating(now, "HP", c.device_cfg("HP"), "climate.heat_pump", False))
    return out[-1]


def _away(c, oot=15.0, comfort=21.5):
    _quiet(c)
    _states(c, input_number__oot=_State(oot), input_number__comfort=_State(comfort))
    c.device_entries["HP"].data["oot_temp_entity"] = "input_number.oot"
    c.occupancy_selected = "home_awake"


@pytest.mark.parametrize("mode,arrival_h", [(GridMode.AWAY, None), (GridMode.AWAY, 40), (GridMode.ARRIVING, 40), (GridMode.ARRIVING, None)])
def test_nobody_home_follows_the_plan(coordinator, mode, arrival_h):  # noqa: F811
    c = coordinator
    _away(c)
    c.mode, c.arrival_time = mode, CNOW + timedelta(hours=arrival_h) if arrival_h else None
    assert _sent(c, 15.0) == 15.0
    c.mode = GridMode.HOME
    assert _sent(c, 15.0) == 21.5                      # home and awake: comfort


@pytest.mark.parametrize("oot,comfort,stored", [(18.0, 21.0, 20.0), (15.0, 18.0, 17.0), (15.0, 22.5, 20.0)])
def test_heat_stored_in_a_cheap_hour_is_not_arriving(coordinator, oot, comfort, stored):  # noqa: F811
    c = coordinator
    _away(c, oot, comfort)
    c.mode = c._mode_seen = GridMode.AWAY
    c.arrival_time, c.plan_slots.setpoints, c.plan_slots.warmup_start = CNOW + timedelta(hours=200), {"HP": [stored] * 72}, {}
    c._update_mode_transitions(CNOW)
    assert c.mode == GridMode.AWAY


def _arriving(c, hours=5):
    _away(c)
    c.mode = c._mode_seen = GridMode.AWAY
    c.arrival_time, c.plan_slots.warmup_start = CNOW + timedelta(hours=hours), {"HP": 0}
    c.plan_slots.setpoints, c.plan_slots.solver = {"HP": [20.0] * 72}, "lp"
    c._update_mode_transitions(CNOW)
    assert c.mode == GridMode.ARRIVING and c.arriving_auto


def test_automatic_arriving_goes_back_to_away(coordinator):  # noqa: F811
    c = coordinator
    _arriving(c)
    c.arrival_time = None
    c._update_mode_transitions(CNOW)
    assert c.mode == GridMode.AWAY and "arrival time was removed" in c.auto_mode["text"] and not c.arriving_auto
    _arriving(c)
    c.arrival_time, c.plan_slots.warmup_start = CNOW + timedelta(hours=60), {"HP": 50}
    c._update_mode_transitions(CNOW)
    assert c.mode == GridMode.AWAY and "not until" in c.auto_mode["text"]


def test_arriving_stays_when_it_should(coordinator):  # noqa: F811
    c = coordinator
    _arriving(c)
    c.plan_slots.warmup_start = {}                     # close to the arrival: no matter what the plan says
    c._update_mode_transitions(CNOW)
    assert c.mode == GridMode.ARRIVING
    c.arrival_time, c.plan_slots.solver = CNOW + timedelta(hours=60), "fallback"      # no proper plan: wait
    c._update_mode_transitions(CNOW)
    assert c.mode == GridMode.ARRIVING
    # chosen by a person: never changed back
    c.mode = c._mode_seen = GridMode.HOME
    c._update_mode_transitions(CNOW)
    c.mode, c.arrival_time, c.plan_slots.solver = GridMode.ARRIVING, None, "lp"
    c._update_mode_transitions(CNOW)
    assert c.mode == GridMode.ARRIVING and not c.arriving_auto


def test_own_schedule_goes_before_occupancy(coordinator):  # noqa: F811
    c = coordinator
    _away(c)
    c.mode = GridMode.HOME
    assert _sent(c, 18.0) == 21.5                      # no schedule: Occupancy says comfort
    c.device_entries["HP"].data["schedule_entity"] = "schedule.room"
    assert _sent(c, 18.0) == 21.5                      # a helper that could not be read does not count
    c._sched_masks = {"schedule.room": [False] * 72}
    assert _sent(c, 18.0) == 18.0
    c._sched_masks = {}
    c.schedules.for_device = lambda eid: object() if eid == "HP" else None
    assert _sent(c, 18.0) == 18.0
    # a bedroom: what someone chose on its own selector goes first
    c.device_entries["HP"].data["room_type"] = "bedroom"
    c.bedroom_state = lambda eid: "home_awake"
    assert c.bedroom_state_or_none("HP") == "home_awake" and not c.has_own_schedule("EV")
    c.room_state_now = lambda eid: "home_awake"
    assert _sent(c, 18.0) == 21.5


# ---------------------------------------------------------------- 5: a room model with few samples
def test_young_model_moves_from_start_values_to_learned_values():
    z = lambda n: ThermalZoneModel("z", alpha=1.2, beta=0.12, seed_alpha=0.6, seed_beta=0.06, samples=n)  # noqa: E731
    assert z(0).plan_params == (1.2, 0.12)                       # nothing learned yet: whatever was set
    a = [z(n).plan_params[0] for n in (1, 10, 20, 29, 30)]
    assert a == sorted(a) and a[0] < 0.65 and a[-1] == 1.2
    assert z(15).plan_params == (pytest.approx(0.6 * 2 ** 0.5), pytest.approx(0.06 * 2 ** 0.5))
    manual = ThermalZoneModel("z", alpha=0.7, seed_alpha=0.5, seed_beta=0.05, samples=5)
    manual.set_manual(0.9, 0.03)
    assert manual.plan_params == (0.9, 0.03)


def test_young_model_with_impossible_values_is_not_used():
    far = ThermalZoneModel("z", alpha=ALPHA_MAX, beta=0.05, seed_alpha=0.7, seed_beta=0.05, samples=5)
    assert far.unreliable and far.plan_params == (0.7, 0.05) and far.status == "learning"
    stuck = ThermalZoneModel("z", alpha=0.7, beta=BETA_MIN, seed_alpha=0.7, seed_beta=0.05, samples=3)
    assert stuck.plan_params == (0.7, 0.05)
    # a very well insulated room starts at the limit: that is no fault until it has learned for a while
    tight = ThermalZoneModel("z", alpha=0.7, beta=BETA_MIN, seed_alpha=0.7, seed_beta=BETA_MIN, samples=3)
    assert not tight.at_limit


# ---------------------------------------------------------------- 6: one room = one model
def test_floor_physics():
    room, out = [22.0] * 400, [-8.0] * 400
    kw, temp = hold_floor([26.0] * 400, 26.0, room, out, 1.0, 0.1, 0.0, 0.25)
    assert kw[-1] == pytest.approx(0.4) and temp[-1] == pytest.approx(26.0)       # 4 °C x 0.1 kW per °C
    kw, temp = hold_floor([26.0] * 400, 20.0, room, out, 1.0, 0.1, 0.01, 0.25)
    assert kw[0] == 1.0 and max(kw) <= 1.0 and temp[0] < 26.0 and temp[-1] == pytest.approx(26.0)
    assert kw[-1] == pytest.approx(0.1 * 4 + 0.01 * 34)
    assert floor_temps(kw, 20.0, room, out, 1.0, 0.1, 0.01, 0.25) == pytest.approx(temp)
    # a floor that is colder than the room still needs power: it loses heat downwards
    assert hold_floor([21.0] * 400, 21.0, room, out, 1.0, 0.1, 0.02, 0.25)[0][-1] == pytest.approx(-0.1 + 0.02 * 29)
    assert hold_floor([20.0] * 4, 26.0, room[:4], out[:4], 1.0, 0.1, 0.01, 0.25)[0] == [0.0] * 4


@pytest.mark.parametrize("floor,room,kw", [(26.0, 22.0, 0.8), (22.0, 24.0, 0.55)])
def test_floor_loss_is_learned(floor, room, kw):
    """Also as measured in a cabin: the floor 2 °C colder than the air, and still 0.55 kW."""
    m = FloorModel()
    assert m.params(1.2) == (pytest.approx(0.12), pytest.approx(0.018))
    for i in range(24 * 60):                                      # an on/off thermostat
        m.update(1.2 if (i % 20) < 20 * kw / 1.2 else 0.0, floor, room, -3.0, 1 / 60, 1.2)
    assert m.hold_kw(floor, room, -3.0, 1.2) == pytest.approx(kw, rel=0.12)
    assert all(x > 0 for x in m.params(1.2))
    before = list(m.sums)
    m.update(1.2, floor, room, -3.0, 5.0, 1.2)                    # a gap in the data teaches nothing
    assert m.sums == before


COMFORT = [7 <= h % 24 < 23 for h in range(72)]


def _heater(eid, comfort, eco, **k):
    return {"entry_id": eid, "device_type": DeviceType.CLIMATE_HEATING, "phase_pair": PhasePair.L1_L2, "plan_priority": 3,
            "committed": True, "zone_id": "z", "alpha": 0.5, "beta": 0.05, "current_temp": 22.0, "oot_temp": 10.0,
            "comfort_tolerance_c": 0.5, "room_type": "living_room", "heater_kind": "stepless", "nominal_power_kw": 2.0,
            "target_temps_72h": [comfort if m else eco for m in COMFORT], "eco_temp": eco, "comfort_temp": comfort, **k}


def _pump(**k):
    return _heater("HP", 23.0, 21.0, heating_coefficient=3.0, **k)


def _floor(**k):
    return _heater("FLOOR", 26.0, 24.0, **{"nominal_power_kw": 1.2, "floor_in_room": True, "floor_temp": 24.0,
                                           "floor_loss": (0.12, 0.012), **k})


def _room_plan(*devs, mode=GridMode.HOME, cap=10.0, t_out=-5.0, fallback=False):
    p = EnergyPlanner()
    if fallback:
        def fail(*a, **k):
            raise RuntimeError("no solver")
        p._solve_lp = fail
    p.optimize_72h(NOW, mode, [1.0] * 288, [t_out] * 72, [0.3] * 72, cap, 63.0, [dict(d) for d in devs])
    assert p.last_result.solver == ("fallback" if fallback else "lp")
    return p.last_result


def _day(r, eid):
    return sum(r.plans[eid][96:192]) / 4


def test_floor_heater_and_heat_pump_heat_the_same_room():
    alone, both = _room_plan(_pump()), _room_plan(_pump(), _floor())
    # each thermostat gets its own setpoint: the floor's 26 °C is not the room's
    assert max(both.setpoints["HP"]) <= 23.5 and max(both.setpoints["FLOOR"]) == 26.0
    assert max(both.targets["HP"]) == 23.0 and max(both.predicted_temps["HP"][96:]) < 23.6
    assert max(both.predicted_temps["FLOOR"][96:]) == pytest.approx(26.0, abs=0.5)
    # the same heat in the room: what the floor gives, the heat pump does not have to
    assert _day(both, "FLOOR") > 5
    assert 3 * _day(both, "HP") + _day(both, "FLOOR") == pytest.approx(3 * _day(alone, "HP"), rel=0.03)
    # and the heat pump is still the main heater of the room
    assert 3 * _day(both, "HP") > 2 * _day(both, "FLOOR")


def test_floor_that_is_not_controlled_still_heats_the_room():
    alone, both = _room_plan(_pump()), _room_plan(_pump(), _floor(committed=False, hold_setpoint=26.0))
    assert _day(both, "FLOOR") > 5
    assert 3 * _day(both, "HP") + _day(both, "FLOOR") == pytest.approx(3 * _day(alone, "HP"), rel=0.03)


def test_floor_keeps_its_temperature_when_the_heat_pump_is_not_controlled():
    r = _room_plan(_pump(committed=False, hold_setpoint=23.0), _floor())
    assert max(r.setpoints["FLOOR"]) == 26.0 and _day(r, "FLOOR") > 5


def test_floor_away_and_short_capacity():
    away = _room_plan(_pump(), _floor(), mode=GridMode.AWAY)
    assert max(away.setpoints["FLOOR"]) == 10.0 and _day(away, "FLOOR") < 5         # what it loses downwards at 10 °C
    short = _room_plan(_pump(), _floor(), cap=1.2)                # not enough for both: still a plan, never over the step
    hours = [sum(short.plans[e][t] for e in ("HP", "FLOOR") for t in range(h * 4, h * 4 + 4)) / 4 for h in range(72)]
    assert max(hours) <= 0.91 and min(hours[24:48]) > 0.5


def test_heaters_of_a_room_keep_their_own_targets():
    r = _room_plan(_pump(), _heater("PANEL", 21.0, 19.0))
    assert max(r.setpoints["HP"]) == 23.0 and max(r.setpoints["PANEL"]) == 21.0
    assert _day(r, "PANEL") < 0.05 * _day(r, "HP")


def test_fallback_counts_the_heat_of_the_other_heaters():
    alone, both = _room_plan(_pump(), fallback=True), _room_plan(_pump(), _floor(), fallback=True)
    assert 3 * _day(both, "HP") + _day(both, "FLOOR") == pytest.approx(3 * _day(alone, "HP"), rel=0.03)
    two = _room_plan(_pump(), _pump() | {"entry_id": "HP2"}, fallback=True)
    assert _day(two, "HP") + _day(two, "HP2") == pytest.approx(_day(alone, "HP"), rel=0.03)


def _shared_room(c):
    """A heat pump with a room thermometer and a floor heater with a floor sensor, both in zone z1. The floor thermostat
    regulates on its floor sensor, but shows the air as its current temperature."""
    _quiet(c)
    own = _states(c, sensor__room=_State(21.0, C), sensor__floor=_State(26.0, C), sensor__floor_kw=_State(0.6, KW),
                  climate__floor=_State("heat", {"temperature": 26.0, "current_temperature": 21.1}))
    c.register_subentry(_Entry("FL", "Floor", {
        "entry_type": "device", "device_type": DeviceType.CLIMATE_HEATING, "phase_pair": PhasePair.L1_L2,
        "nominal_power_kw": 1.0, "zone_id": "z1", "target_entity": "climate.floor", "room_temp_sensor": "sensor.floor",
        "power_sensor": "sensor.floor_kw", "floor_sensor_mode": True, "comfort_temp_entity": "input_number.comfort",
        "eco_temp_entity": "input_number.eco"}))
    c.committed["FL"] = True
    assert c.is_floor("FL") and not c.is_floor("HP")
    return own


def test_a_floor_heater_does_not_turn_the_room_into_a_floor(coordinator):  # noqa: F811
    c = coordinator
    _shared_room(c)
    assert not c.zone_is_floor("z1") and c.floor_in_room("FL") and not c.floor_in_room("HP")
    assert c.zone_room_temp("z1") == 21.0                         # not the mean of room and floor
    hp, fl = c._device_spec("HP", {}), c._device_spec("FL", {})
    assert hp["current_temp"] == fl["current_temp"] == 21.0       # one room, one temperature
    assert (hp["alpha"], hp["beta"]) == (fl["alpha"], fl["beta"])
    assert fl["floor_in_room"] and fl["floor_temp"] == 26.0 and not hp["floor_in_room"] and hp["ref_temp_c"] is None
    assert next(z for z in c.thermal_zones_payload() if z["zone_id"] == "z1")["room_temp"] == 21.0


def test_a_bathroom_with_only_floor_heating_is_as_before(coordinator):  # noqa: F811
    c = coordinator
    _shared_room(c)
    c.device_entries["FL"].data["zone_id"] = "bath"
    c.zones["bath"] = ThermalZoneModel(zone_id="bath", alpha=1.0, beta=0.4)
    assert c.zone_is_floor("bath") and not c.floor_in_room("FL") and not c.zone_is_floor("z1")
    assert c.zone_room_temp("bath") == 26.0 and c._device_spec("FL", {})["floor"]


def test_floor_without_a_value_uses_the_thermostat_and_still_gives_a_plan(coordinator):  # noqa: F811
    c = coordinator
    own = _shared_room(c)
    own["sensor.floor"] = _State("unavailable")
    assert c.floor_temp_c("FL") == 21.1
    own["climate.floor"] = _State("heat", {"temperature": 26.0})
    assert c._device_spec("FL", {})["floor_temp"] is None
    r = _room_plan(_pump(), _floor(floor_temp=None))
    assert max(r.setpoints["FLOOR"]) == 26.0


def test_a_warm_floor_without_power_is_not_a_dead_heater(coordinator):  # noqa: F811
    c = coordinator
    own = _shared_room(c)
    own["sensor.floor_kw"] = _State(0.0, KW)
    dead = lambda m: "no_response:FL" in c._target_conditions(CNOW + timedelta(minutes=m))  # noqa: E731
    assert not dead(0) and not dead(31)                   # floor 26 °C = setpoint; the thermostat shows the air, 21.1 °C
    own["sensor.floor"] = _State(22.0, C)
    assert not dead(40) and dead(75)


def test_one_model_learns_from_the_heat_of_all_heaters(coordinator):  # noqa: F811
    """A simulated room (2.5 kWh/°C, 112 W/°C) with a heat pump and a floor heater, run through the learning loop.
    The floor holds 0.3 kWh/°C and loses 20 W/°C downwards, so the whole room holds 2.8 kWh/°C and loses 132 W/°C."""
    c = coordinator
    own = _shared_room(c)
    c.device_entries["HP"].data.update(power_sensor="sensor.hp_kw", heating_coefficient=3.0)
    zone = c.zones["z1"] = ThermalZoneModel("z1", alpha=0.7143, beta=0.1286, seed_alpha=0.7143, seed_beta=0.1286)

    async def nop(now):
        return None
    c._async_watch_climate_modes = nop
    alpha, beta, up, down, room, floor = 0.40, 0.045, 0.12, 0.02, 21.0, 25.0

    async def run():
        nonlocal room, floor
        for i in range(36 * 60):
            now, h = CNOW + timedelta(minutes=i), i / 60 % 24
            out = -3 + 4 * math.sin((h - 9) / 24 * 2 * math.pi)
            c.outdoor_now = lambda out=out: out
            goal, floor_goal = (22.5, 26.0) if 6 <= h < 23 else (20.0, 24.0)
            hp, fl = max(0.0, min(2.0, 0.9 * (goal - room) + 0.45)), 1.0 if floor < floor_goal else 0.0
            room += (alpha * (3 * hp + up * (floor - room)) - beta * (room - out)) / 60
            floor += (fl - up * (floor - room) - down * (floor - out)) / 0.30 / 60
            own.update({"sensor.room": _State(round(room, 2), C), "sensor.floor": _State(round(floor, 1), C),
                        "sensor.hp_kw": _State(round(hp, 3), KW), "sensor.floor_kw": _State(fl, KW),
                        "climate.floor": _State("heat", {"temperature": floor_goal, "current_temperature": round(room, 1)})})
            for st in own.values():
                st.last_updated = st.last_reported = now
            await c._async_run_slow_loop(now)
    asyncio.run(run())
    a, b = zone.plan_params
    assert zone.samples > 100 and 1000 * b / a == pytest.approx(132, rel=0.1) and 1 / a == pytest.approx(2.8, rel=0.2)
    assert c.floor_models["FL"].hold_kw(26.0, 22.5, -3.0, 1.0) == pytest.approx(up * 3.5 + down * 29, rel=0.1)
    shown = next(x for x in next(z for z in c.thermal_zones_payload() if z["zone_id"] == "z1")["devices"] if x["entry_id"] == "FL")
    assert shown["floor_now"] == round(floor, 1) and shown["floor_hold_kw"] > 0.4


def test_saved_and_restored(coordinator):  # noqa: F811
    c = coordinator
    _quiet(c)
    c._pipe_owed["P"], c.floor_models["FL"], c.arriving_auto, c.mode = 2.5, FloorModel([1.0, 2.0, 3.0, 4.0, 5.0]), True, GridMode.ARRIVING
    rt = json.loads(json.dumps(c._collect_store_data()["runtime"]))
    c._pipe_owed, c.floor_models, c.arriving_auto = {}, {}, False
    c._restore_runtime(rt)
    assert c._pipe_owed == {"P": 2.5} and c.floor_models["FL"].sums == [1.0, 2.0, 3.0, 4.0, 5.0] and c.arriving_auto
    # saved by an older version, which did not know who chose Arriving: treated as automatic
    old = {k: v for k, v in rt.items() if k not in ("arriving_auto", "pipe_owed", "floor_models")}
    c.arriving_auto = False
    c._restore_runtime(old)
    assert c.mode == GridMode.ARRIVING and c.arriving_auto


# ---------------------------------------------------------------- 7: a tank that stops itself
def _tank(c, water=63.0, setpoint=None, kw=0.0, legionella=None):
    _quiet(c)
    data = {"entry_type": "device", "device_type": DeviceType.CLIMATE_HOTWATER, "phase_pair": PhasePair.L1_L2,
            "nominal_power_kw": 2.0, "tank_volume_l": 200, "target_entity": "switch.tank", "water_temp_sensor": "sensor.water",
            "power_sensor": "sensor.tank_kw", "nominal_temp_entity": "input_number.nominal"}
    own = _states(c, switch__tank=_State("on"), sensor__water=_State(water, C), sensor__tank_kw=_State(kw, KW),
                  input_number__nominal=_State(70.0))
    if setpoint is not None:
        data["target_entity"] = "water_heater.tank"
        own["water_heater.tank"] = _State("electric", {"temperature": setpoint})
    if legionella is not None:
        c.legionella_cfg = lambda d: (legionella, 60)
    c.register_subentry(_Entry("T", "Tank", data))
    c.committed["T"] = True
    return own


def _stops(c, minutes):
    return c._target_conditions(CNOW + timedelta(minutes=minutes)).get("tank_stops:T", {}).get("message")


def test_tank_that_stops_below_its_target_is_reported(coordinator):  # noqa: F811
    c = coordinator
    own = _tank(c, legionella=65.0)
    assert _stops(c, 0) is None and _stops(c, 19) is None
    msg = _stops(c, 21)
    assert "63 °C" in msg and "70 °C (nominal temperature)" in msg and "65 °C (legionella)" in msg
    own["switch.tank"] = _State("off")                   # still true while the tank rests
    assert _stops(c, 200)
    own["input_number.nominal"], c.legionella_cfg = _State(63.0), lambda d: (63.0, 60)     # the settings ask for less
    assert _stops(c, 210) is None


def test_tank_message_goes_when_the_water_gets_warmer(coordinator):  # noqa: F811
    c = coordinator
    own = _tank(c, legionella=65.0)
    _stops(c, 0)
    assert _stops(c, 21)
    own["sensor.water"], own["sensor.tank_kw"] = _State(68.0, C), _State(2.0, KW)
    assert _stops(c, 60) is None


@pytest.mark.parametrize("k", [{"water": 69.0}, {"kw": 2.0}, {"setpoint": 63.0}])
def test_tank_without_the_fault_is_not_reported(coordinator, k):  # noqa: F811
    """Warm enough / heating / told to stop there by Power Controller itself."""
    c = coordinator
    _tank(c, legionella=65.0, **k)
    _stops(c, 0)
    assert _stops(c, 30) is None


# ---------------------------------------------------------------- help texts in the configuration
def test_each_sensor_field_says_which_sensor_it_wants():
    root = Path(__file__).parents[1] / "custom_components" / "power_controller"
    text = (root / "strings.json").read_text(encoding="utf-8")
    assert text == (root / "translations" / "en.json").read_text(encoding="utf-8")
    j = json.loads(text)
    for step in (j["config"]["step"]["device_details"], j["options"]["step"]["init"]):
        h = step["data_description"]
        assert set(h) <= set(step["data"])
        assert "AIR" in h["room_temp_sensor"] and "FLOOR sensor" in h["room_temp_sensor"]
        assert "heat pump" in h["floor_sensor_mode"] and "Leave it empty" in h["air_temp_sensor"]
    # the choice stands right after the sensor it is about
    flow = (root / "config_flow.py").read_text(encoding="utf-8")
    heating = flow[flow.index("if device_type == DeviceType.CLIMATE_HEATING:"):]
    at = [heating.index(x) for x in ("CONF_ROOM_TEMP_SENSOR, default", "CONF_FLOOR_SENSOR_MODE, default", "_opt(CONF_AIR_TEMP_SENSOR", "_opt(CONF_POWER_SENSOR")]
    assert at == sorted(at)
