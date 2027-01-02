"""2.31.0: the limiters may pause a running program and let it go on, in the order of the distribution priority. The whole
control loop runs here, with a washer, two heaters on relays and the rest of the house."""
from __future__ import annotations

import asyncio
from datetime import timedelta
import sys
import types

import pytest

from custom_components.power_controller.appliance_control import Ent
from custom_components.power_controller.appliance_model import ApplianceModel
from custom_components.power_controller.const import DeviceType, power_kw_to_it_phase_amps
from custom_components.power_controller.distributor import PowerDistributor
from test_coordinator_card_contract import NOW, _Entry, coordinator  # noqa: F401 – the fixture
from test_v2310_features import W, House, _hc_entities, _St, dish, wash  # noqa: F401 – the fixtures

PAUSE, START = f"button.{W}pause", f"button.{W}start"


class Loop:
    """One call of ``run`` is some minutes of the real control loop, one step per 10 s."""

    def __init__(self, h: House, monkeypatch, prio=9, sensor=True, allow=50.0, fuse=63.0, heat=2.0):
        self.h, self.c, self.base, self.heat, self.tasks = h, h.c, 0.5, heat, []
        c = h.c
        for e in ("HP", "EV"):
            c.unregister_subentry(e)
        dt = sys.modules[type(c).__module__].dt_util
        monkeypatch.setattr(dt, "now", lambda: h.now)
        monkeypatch.setattr(dt, "utcnow", lambda: h.now)
        c._started_at = h.now - timedelta(hours=2)
        c.hub_entry.data.update(active_power_sensor="sensor.grid", current_l1_sensor="sensor.l1", current_l2_sensor="sensor.l2",
                                current_l3_sensor="sensor.l3")
        c.limiters.internal_limit_a = fuse
        self.allow = allow
        monkeypatch.setattr(c.price_engine, "hourly_energy_allowance_kwh", lambda *a, **k: self.allow)
        c.hass.async_create_task = self.tasks.append

        async def saved():
            return None
        c._async_persist_state = saved
        c.device_entries["M"].data.pop("power_sensor", None)
        if sensor:
            c.device_entries["M"].data["power_sensor"] = "sensor.wash_kw"
        self.sensor = sensor
        self.may_pause(True)
        c.dist_priority["M"] = prio
        self.on = {}
        for e, p, kw in (("A", 2, 1.5), ("B", 4, 1.5)):
            ent = h.e(f"switch.{e.lower()}")
            h.st[ent] = _St("on", h.now - timedelta(hours=1))
            c.register_subentry(_Entry(e, e, {"entry_type": "device", "device_type": DeviceType.SWITCH, "phase_pair": "L1-L2",
                                              "nominal_power_kw": kw, "target_entity": ent, "power_sensor": f"sensor.{e}"}))
            c.committed[e], c.dist_priority[e], self.on[e] = True, p, (ent, kw)
            c.plans_15m[e] = c.plans_72h[e] = [kw] * 72
        self.measure()

    def may_pause(self, on):
        """The choice in the machine's settings, saved while everything runs."""
        entry = self.c.device_entries["M"]
        entry.data["appliance_may_pause"] = on
        self.c.register_subentry(entry)

    def kw(self):
        on = self.h.look()["state_class"] == "running" and not self.h.look()["paused"]
        return (self.heat if on else 0.003), {e: kw if self.h.st[ent].state == "on" else 0.0 for e, (ent, kw) in self.on.items()}

    def measure(self):
        m, dev = self.kw()
        total = self.base + m + sum(dev.values())
        put = lambda e, v, u: self.h.st.__setitem__(e, _St(round(v, 4), self.h.now, unit_of_measurement=u))  # noqa: E731
        put("sensor.grid", total, "kW")
        if self.sensor:
            put("sensor.wash_kw", m, "kW")
        for e, v in dev.items():
            put(f"sensor.{e}", v, "kW")
        for ph, v in (("l1", total), ("l2", total), ("l3", 0.0)):
            put(f"sensor.{ph}", power_kw_to_it_phase_amps(v), "A")

    def run(self, minutes=0.0, until=None):
        """Until a condition is met, or for some minutes. Returns the minutes it took."""
        t0 = self.h.now
        for _ in range(max(1, int(minutes * 6))):
            self.h.now += timedelta(seconds=10)
            self.measure()
            asyncio.run(self.c._async_update_data())
            while self.tasks:
                asyncio.run(self.tasks.pop(0))
            if until and until():
                break
        else:
            assert until is None, "it did not happen"
        return (self.h.now - t0).total_seconds() / 60

    @property
    def paused(self):
        return self.h.look()["paused"]

    @property
    def relays(self):
        return {e: self.h.st[ent].state for e, (ent, _kw) in self.on.items()}

    def pressed(self, what):
        return [d["entity_id"] for s, d in self.h.calls if s == "button.press"].count(what)


@pytest.fixture
def loop(wash, monkeypatch):  # noqa: F811
    """A washer that heats with 2 kW, and has just been started."""
    def make(**kw):
        x = Loop(wash, monkeypatch, **kw)
        wash.start(when="now")
        x.run(1)
        assert wash.look()["state_class"] == "running" and not x.paused
        wash.calls.clear()
        return x
    return make


# ---------------------------------------------------------------------- the order
@pytest.mark.parametrize("sensor", [True, False])
@pytest.mark.parametrize("prio, first", [(5, "M"), (3, "B"), (1, "B")])
def test_the_lowest_priority_goes_first_when_the_fuse_is_overloaded(loop, prio, first, sensor):
    x = loop(prio=prio, fuse=25.0, sensor=sensor)                     # 1.5 + 1.5 + 2.0 + 0.5 kW = 23.9 A on two phases
    x.run(5)
    assert not x.paused and x.relays == {"A": "on", "B": "on"}
    x.base = 2.0                                       # 30.4 A: tolerated for a while, then brought down
    x.run(30, until=lambda: x.paused or "off" in x.relays.values())
    x.run(0.5)
    assert x.paused == (first == "M") and x.relays == {"A": "on", "B": "off" if first == "B" else "on"}


def test_all_of_them_go_when_one_is_not_enough_and_come_back_in_order(loop):
    x = loop(prio=5, fuse=25.0)
    x.base = 3.5                                       # only A has room next to this
    order = []

    def watch():
        now = {**{k: v == "off" for k, v in x.relays.items()}, "M": x.paused}
        order.extend(k for k, v in now.items() if v and k not in order)
        return len(order) == 2
    x.run(30, until=watch)
    assert order == ["M", "B"]
    x.run(6)
    x.base = 1.6                                       # room for B (1.5 kW), not for the washer (2 kW)
    x.run(40, until=lambda: x.relays["B"] == "on")
    x.run(6)
    assert x.paused and x.relays == {"A": "on", "B": "on"}
    x.base = 0.3
    x.run(60, until=lambda: not x.paused)
    x.run(12)
    assert not x.paused and x.pressed(START) == 1 and x.h.model.hold is None


def test_the_hour_allowance_pauses_it_until_the_hour_has_room_again(loop):
    x = loop()                                         # 11:21: 5.5 kW in all, and about 1.9 kWh used
    x.allow = 5.0
    took = x.run(5, until=lambda: x.paused)
    assert took <= 1.5 and x.relays == {"A": "on", "B": "on"}
    held = x.h.view()["limiter"]["held"]
    assert held["why"] == "no room in this hour's energy" and held["error"] is None
    assert x.run(30, until=lambda: not x.paused) > 5   # the heaters use less than the hour allows: room again at 11:36
    x.run(60, until=lambda: x.h.now.minute == 59)
    assert 4.5 < x.c.energy_this_hour_kwh <= 5.0 and x.pressed(PAUSE) == x.pressed(START) == 1


def test_the_next_hour_lets_it_go_on(loop):
    x = loop()
    x.allow, x.base = 5.0, 2.0                         # nothing to spare in the rest of this hour
    x.run(5, until=lambda: x.paused)
    x.run(40, until=lambda: x.h.now.minute == 56)
    x.allow = 6.0                                      # room for some minutes, but it waits for the new hour
    x.base = 0.5
    x.run(10, until=lambda: not x.paused)
    assert x.h.now.hour == 12 and x.h.now.minute < 2 and x.pressed(PAUSE) == 1


def test_never_paused_unless_it_is_allowed(loop):
    x = loop(fuse=25.0)
    x.may_pause(False)
    x.base = 2.0
    x.run(30)
    assert x.pressed(PAUSE) == 0 and x.relays == {"A": "on", "B": "off"}      # the others make room, as before


# ---------------------------------------------------------------------- not too often
def test_short_peaks_do_not_pause_it_and_a_pause_is_not_short(loop):
    x = loop()
    real = x.c.distributor.distribute
    block = {"on": False}

    def dist(devs, budget, *a, **k):                   # the budget as if the hour were nearly used up
        return real(devs, 3.9 if block["on"] else 9.0, *a, **k)
    x.c.distributor.distribute = dist
    for _ in range(4):
        block["on"] = True
        x.run(0.7)
        block["on"] = False
        x.run(0.3)
    assert x.pressed(PAUSE) == 0
    block["on"] = True
    x.run(3, until=lambda: x.paused)
    block["on"] = False
    assert x.run(10, until=lambda: not x.paused) == pytest.approx(5, abs=0.6)
    block["on"] = True                                 # it then runs for ten minutes before the next pause
    assert x.run(20, until=lambda: x.paused) >= 9.5


def test_a_machine_that_draws_little_is_left_alone(loop):
    x = loop(fuse=25.0)
    x.heat = 0.15                                      # rinsing
    x.base = 4.5
    x.run(30)
    assert x.pressed(PAUSE) == 0 and x.relays["B"] == "off"
    assert x.c.device_attributes("M")["dist_note"] == "cannot be paused now: it uses little power"


def test_without_a_power_sensor_the_phase_tells(loop):
    x = loop(fuse=25.0, sensor=False)
    x.h.set("sensor.progress", "rinse")
    x.base = 3.0
    x.run(20)
    assert x.pressed(PAUSE) == 0
    x.h.set("sensor.progress", "wash")
    x.run(20, until=lambda: x.paused)
    assert x.h.model.hold["kw"] == 2.0                 # not measured: it goes on when its nominal power has room
    x.base = 1.0
    x.run(5)
    assert x.paused


def test_without_a_power_sensor_the_grid_meter_tells_what_the_pause_gave(loop):
    x = loop(fuse=25.0, sensor=False, heat=1.6)
    x.base = 2.5
    x.run(20, until=lambda: x.paused)
    x.run(1)
    assert x.h.model.hold["kw"] == pytest.approx(1.6, abs=0.01) and not x.h.model.hold.get("useless")
    assert x.relays == {"A": "on", "B": "on"}


def test_without_a_power_sensor_a_pause_that_gives_nothing_is_short(loop):
    """The washer only turns the drum, but that cannot be seen: it is tried, and then the heater has to go."""
    x = loop(fuse=25.0, sensor=False, heat=0.1)
    x.base = 3.5
    x.run(20, until=lambda: x.paused)
    assert x.run(5, until=lambda: not x.paused) < 1.5 and x.pressed(START) == 1
    x.run(3, until=lambda: x.relays["B"] == "off")
    x.run(25)
    assert x.pressed(PAUSE) == 1 and not x.paused and x.relays["A"] == "on"
    x.heat = 2.0                                       # now it heats
    x.run(20, until=lambda: x.paused)


def test_only_the_heating_counts_for_the_hour_when_the_program_has_been_measured(loop):
    x = loop()
    m = x.h.model
    m.programs.clear()
    key = x.h.look()["program"]
    m.record_run(key, 0.8, 2.0, [0.4, 0.2] + [0.0333] * 6, NOW.isoformat())
    s = x.h.look()
    now = x.h.now.replace(minute=30)
    assert x.c._limiter_rate(m, {**s, "remaining_h": 1.9, "progress": 5.0}, 2.0, now) == pytest.approx(1.0, abs=0.15)
    assert x.c._limiter_rate(m, {**s, "remaining_h": 0.5, "progress": 75.0}, 2.0, now) == 1.0      # never less than half of it
    m.programs.clear()
    assert x.c._limiter_rate(m, s, 2.0, now) == 2.0


def test_the_hour_projection_knows_that_the_heating_ends(loop):
    x = loop()
    m = x.h.model
    m.programs.clear()
    m.record_run(x.h.look()["program"], 0.8, 2.0, [0.4, 0.2] + [0.0333] * 6, NOW.isoformat())
    x.run(0.5)
    rate = x.c._appl_rate["M"]
    assert 1.0 <= rate < 1.6 and x.c.on_off_correction_kw == pytest.approx(2.0 - rate, abs=0.02)


def test_without_a_power_sensor_a_running_heater_waits_for_the_pause(loop):
    """A large overload: everything must go down at once. One of the heaters can stay when the washer goes."""
    x = loop(fuse=25.0, sensor=False)
    x.base = 3.9                                       # 38.7 A, more than 1.5 x the fuse
    x.run(1)
    assert x.paused and x.relays == {"A": "on", "B": "off"}


def test_a_program_about_to_go_on_does_not_lend_its_place():
    dev = lambda e, kind, p, kw: {"entry_id": e, "device_type": kind, "phase_pair": "L1-L2", "nominal_power_kw": kw,  # noqa: E731
                                  "planned_kw": kw, "dist_priority": p, "committed": True, "live_power_kw": 0.0}
    a = dev("M", DeviceType.APPLIANCE, 1, 2.0)
    got = PowerDistributor().distribute([a, dev("B", DeviceType.SWITCH, 2, 1.5)], 2.5, dict.fromkeys(("L1", "L2", "L3"), 63.0),
                                        dict.fromkeys(("L1", "L2", "L3"), 2.0))
    assert got["M"].allowed_kw == 2.0 and got["B"].allowed_kw == 0.0 and got["M"].lent_kw == 0.0


# ---------------------------------------------------------------------- whose machine is it?
def _hold(x):
    x.base = 2.0
    x.run(30, until=lambda: x.paused)
    x.run(1)
    assert x.h.view()["limiter"]["held"]["state"] == "paused"


def test_the_users_own_pause_is_not_touched(loop):
    x = loop(fuse=25.0)
    x.h.command("pause")
    x.h.calls.clear()
    x.run(20)
    assert x.paused and not x.h.calls and x.h.view()["limiter"]["held"] is None


@pytest.mark.parametrize("by", ["card", "machine"])
def test_a_program_the_user_resumes_is_not_paused_again(loop, by):
    x = loop(fuse=25.0)
    _hold(x)
    x.h.calls.clear()
    if by == "card":
        x.h.command("resume")
    else:
        x.h.set("sensor.machine_state", "active")
    x.run(20)
    assert not x.paused and x.pressed(PAUSE) == 0 and x.relays["B"] == "off"      # the next one goes instead
    assert x.h.view()["limiter"]["leave"] == "user"
    x.h.command("stop")
    x.run(1)
    assert x.h.model.leave is None                                                # the next program may be paused


def test_a_stopped_program_is_forgotten(loop):
    x = loop(fuse=25.0)
    _hold(x)
    x.h.command("stop")
    x.base = 0.1
    x.run(15)
    assert x.pressed(START) == 0 and x.h.model.hold is None and x.h.look()["state_class"] == "idle"


def test_not_allowed_any_more_during_the_pause_lets_it_go_on(loop):
    x = loop(fuse=25.0)
    _hold(x)
    x.may_pause(False)                                 # no room yet, but it is the user's own now
    x.run(1)
    assert not x.paused and x.pressed(START) == 1


# ---------------------------------------------------------------------- when it does not work
def test_never_paused_without_a_way_back(loop):
    x = loop(fuse=25.0)
    x.h.set("binary_sensor.smart_control", "off")      # then it cannot be resumed from Home Assistant either
    x.base = 2.0
    x.run(30)
    assert x.pressed(PAUSE) == 0 and x.relays["B"] == "off"
    assert x.c.device_attributes("M")["dist_note"] == "cannot be paused now: turn on Smart Control on the washer"


def test_a_machine_without_a_start_button_cannot_be_paused(wash, monkeypatch):  # noqa: F811
    ents = [e for e in wash.c._appliance_entities("ha-device") if e.entity_id != START]
    monkeypatch.setattr(type(wash.c), "_appliance_entities", lambda s, dev: ents)
    wash.now += timedelta(minutes=2)
    assert not wash.c.appliance_can_pause("M") and not wash.view()["limiter"]["on"]


def test_a_resume_that_fails_is_tried_again_and_reported(loop):
    x = loop(fuse=25.0)
    _hold(x)
    x.base = 0.1
    x.h.refuse = "_start"
    x.run(50, until=lambda: x.pressed(START) >= 1)
    x.run(8)
    assert x.paused and 2 <= x.pressed(START) <= 4
    held = x.h.view()["limiter"]["held"]
    assert "it said no" in held["error"]
    msg = x.c._notification_conditions(x.h.now)["appliance_stuck:M"]["message"]
    assert msg.startswith("Washer: Power Controller paused the program at") and "it said no" in msg
    x.h.refuse = None
    x.run(5, until=lambda: not x.paused)
    x.run(0.5)
    assert "appliance_stuck:M" not in x.c._notification_conditions(x.h.now)


def test_smart_control_turned_off_during_the_pause(loop):
    x = loop(fuse=25.0)
    _hold(x)
    x.h.set("binary_sensor.smart_control", "off")
    x.base = 0.1
    x.run(60, until=lambda: x.h.view()["limiter"]["held"]["error"])
    assert x.pressed(START) == 0 and x.h.view()["limiter"]["held"]["error"] == "Turn on Smart Control on the washer."
    x.h.set("binary_sensor.smart_control", "on")
    x.run(3, until=lambda: not x.paused)


def test_a_machine_that_ignores_the_pause_is_a_load_like_any_other(loop):
    x = loop(fuse=25.0)
    x.h.deaf = "button"
    real = x.h.call

    async def call(domain, service, data, **k):        # only the washer is deaf
        x.h.deaf = domain == "button"
        await real(domain, service, data, **k)
    x.c.hass.services.async_call = call
    x.base = 2.0
    x.run(30, until=lambda: x.relays["B"] == "off")    # the next in the order makes room
    assert x.pressed(PAUSE) == 1 and x.h.model.hold["state"] == "lost" and x.h.view()["limiter"]["held"] is None
    x.run(10)
    assert x.pressed(PAUSE) == 1


def test_a_restart_during_the_pause(loop):
    x = loop(fuse=25.0)
    _hold(x)
    x.c.appliances["M"] = x.h.model = ApplianceModel.from_dict(x.h.model.to_dict())
    for d in (x.c._appl_rate, x.c._appl_short, x.c._appl_rest):
        d.clear()
    x.h.set("sensor.machine_state", "unavailable")     # the integration starts later
    x.run(20)
    assert x.h.model.hold["state"] == "paused" and x.h.model.run_start
    x.h.set("sensor.machine_state", "pause")
    x.base = 0.1
    x.run(60, until=lambda: not x.paused)
    assert x.pressed(START) == 1


def test_no_contact_with_the_grid_meter_does_not_pause_it(loop, monkeypatch):
    x = loop()
    real = x.measure
    monkeypatch.setattr(x, "measure", lambda: (real(), x.h.st.pop("sensor.grid")))
    x.run(20)
    assert x.c.safe_mode_active and x.pressed(PAUSE) == 0


# ---------------------------------------------------------------------- what is learned, planned and shown
def test_the_time_stands_still_and_the_pause_is_not_learned(loop):
    x = loop(fuse=25.0)
    x.h.set("sensor.estimated_finish", (x.h.now + timedelta(minutes=90)).isoformat())
    x.run(10)
    _hold(x)
    left = x.h.look()["remaining_h"]
    assert 1.0 < left < 1.35
    ran = x.h.model.run_hours(x.h.now)
    x.run(10)
    s = x.h.look()
    assert s["remaining_h"] == left and s["finish_at"] - x.h.now == pytest.approx(timedelta(hours=left), abs=timedelta(seconds=1))
    assert x.h.model.run_hours(x.h.now) == pytest.approx(ran, abs=0.01)
    a = x.c.device_attributes("M")
    assert a["committed"] and a["ui_status"] == "paused" and a["dist_note"].endswith("no room on the main fuse")
    assert a["entities"]["committed"] is None and a["entities"]["priority_now"] is None      # no switch: it is a setting
    assert a["control"]["paused"] and a["control"]["limiter"]["on"] and a["control"]["limiter"]["held"]
    # the next hour is planned with room for it: what it needs to go on, not the average of the program
    load = x.c.appliance_expected_15m("M")
    i = next(k for k, v in enumerate(load) if v)
    assert load[i:i + 4] == [2.0] * 4 and load[i + 4] < 1.0


def test_the_status_text_tells(loop):
    from custom_components.power_controller.status_text import build_status
    base = {"name": "Vaskemaskina", "state_class": "running", "program": None, "start_at": None, "finish_at": None}
    say = lambda **k: [x["text"] for x in build_status({"appliances": [{**base, **k}]}, NOW) if "Vaskemaskina" in x["text"]]  # noqa: E731
    assert say(paused=True, held=True) == ["Vaskemaskina er sett på pause – held fram når det er ledig kapasitet."]
    assert say(paused=True) == ["Vaskemaskina står på pause."] and say() == ["Vaskemaskina går."]


def test_the_logbook_says_why(loop):
    x, said = loop(fuse=25.0), []
    x.c.hass.bus = types.SimpleNamespace(async_fire=lambda ev, d, **k: said.append(d))
    _hold(x)
    x.base = 0.1
    x.run(60, until=lambda: not x.paused)
    text = " | ".join(str(v) for d in said for v in d.values())
    assert "pauses the program – no room on the main fuse" in text and "resumes the program – there is room again" in text


# ---------------------------------------------------------------------- Home Connect
def test_the_dishwasher_has_no_pause_as_it_is_listed(dish, monkeypatch):  # noqa: F811
    x = Loop(dish, monkeypatch, fuse=25.0)
    dish.start(program="Eco 50")
    x.run(1)
    x.base = 2.0
    x.run(30)
    lim, a = dish.view()["limiter"], x.c.device_attributes("M")
    assert not lim["on"] and "no pause button" in lim["missing"] and not x.h.model.hold and x.relays["B"] == "off"
    assert not a["committed"] and a["dist_note"].startswith("no pause button in Home Assistant")      # allowed, but not possible
    x.may_pause(False)
    assert dish.view()["limiter"]["missing"] is None and "dist_note" not in x.c.device_attributes("M")  # nothing to tell


def test_a_dishwasher_with_a_pause_button(dish, monkeypatch):  # noqa: F811
    """Home Connect makes the pause button when the machine offers it, and the resume button when it is paused."""
    ents = [*_hc_entities(), Ent("button.dishwasher_pause_program", "home_connect", "pause_program")]
    monkeypatch.setattr(type(dish.c), "_appliance_entities", lambda s, dev: ents)
    dish.set("button.dishwasher_pause_program", "unknown")
    real = dish.call

    async def call(domain, service, data, **k):
        ent = data.get("entity_id") or ""
        if ent.endswith("pause_program"):
            dish.calls.append(("button.press", dict(data)))
            dish.set("sensor.dishwasher_operation_state", "pause")
            ents.append(Ent("button.dishwasher_resume_program", "home_connect", "resume_program"))
            dish.set("button.dishwasher_resume_program", "unknown")
        elif ent.endswith("resume_program"):
            dish.calls.append(("button.press", dict(data)))
            dish.set("sensor.dishwasher_operation_state", "run")
        else:
            await real(domain, service, data, **k)
    x = Loop(dish, monkeypatch, fuse=25.0)
    dish.c.hass.services.async_call = call
    dish.start(program="Eco 50")
    x.run(1)
    x.base = 2.0
    x.run(30, until=lambda: x.paused)
    x.run(1)
    x.base = 0.1
    x.run(60, until=lambda: not x.paused)
    assert x.pressed("button.dishwasher_resume_program") == 1
    x.run(1)
    # the door is opened during the next pause: somebody is there, and it does not start by itself
    x.base = 2.0
    x.run(60, until=lambda: x.paused)
    dish.set("sensor.dishwasher_door", "open")
    x.run(1)
    dish.set("sensor.dishwasher_door", "closed")
    x.base = 0.1
    x.run(20)
    assert x.paused and x.pressed("button.dishwasher_resume_program") == 1 and dish.view()["limiter"]["leave"] == "door"
    assert "door was opened" in x.c._notification_conditions(dish.now)["appliance_stuck:M"]["message"]


# ---------------------------------------------------------------------- the setting
def test_the_setting_is_the_machines_own_and_off_at_first(wash):  # noqa: F811
    c, entry = wash.c, wash.c.device_entries["M"]
    assert c.committed["M"] is False and c.appliance_can_pause("M")
    c.committed["M"] = True                            # left in the storage: the settings decide
    c.register_subentry(entry)
    assert c.committed["M"] is False
    entry.data["appliance_may_pause"] = True
    c.register_subentry(entry)
    assert c.committed["M"] is True and c.device_attributes("M")["committed"]
    entry.data.pop("appliance_device")                 # a machine Power Controller does not know has no pause
    c.register_subentry(entry)
    assert c.committed["M"] is False and not c.appliance_can_pause("M")


@pytest.mark.parametrize("fuse, allow, says, silent", [(25.0, 50.0, "hovudsikringa", "kapasitetstrinnet"),
                                                       (63.0, 2.0, "kapasitetstrinnet", "hovudsikringa")])
def test_the_status_text_names_the_limit_that_is_broken(loop, fuse, allow, says, silent):
    x = loop(prio=5, fuse=fuse)
    x.run(5)
    x.base, x.allow = 2.0, allow
    x.run(30, until=lambda: x.c.warning_active)
    text = " ".join(line["text"] for line in x.c.status_lines())
    assert says in text and silent not in text
