"""2.31.0: a dishwasher (built-in Home Connect) and a washer (LocalThings) can be started from their card. Only the
Home Assistant device is chosen; Power Controller finds the entities."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
import importlib
import importlib.util
import json
from pathlib import Path
import re
import sys
import types

import pytest

from custom_components.power_controller import appliance_actions as aa
from custom_components.power_controller.appliance_control import (
    DELAY_FINISH_CLOCK, DELAY_FINISH_S, DELAY_START_S, Ent, cheapest_start, choose_start, detect, find_program, next_clock,
)
from custom_components.power_controller.appliance_model import ApplianceModel, pretty_program
from custom_components.power_controller.const import DeviceType, GridMode

from custom_components.power_controller import planner  # noqa: F401 – numpy must be loaded before the fixture

from test_coordinator_card_contract import NOW, _Entry, coordinator  # noqa: F401 – the fixture
from test_options_flow_tariff import _install_stubs

PC = Path(__file__).resolve().parents[1] / "custom_components" / "power_controller"
DW = "dishcare_dishwasher_program_"
PROGRAMS = tuple(DW + p for p in ("intensiv_70", "auto_2", "eco_50", "pre_rinse", "night_wash", "kurz_60", "machine_care",
                                  "quick_45", "super_60", "intensiv_power", "glas_40", "mixed_load"))
CYCLES = ("1c", "34", "1b", "22", "1e", "3a")
SUPER = DW + "super_60"


def _hc_entities():
    e = lambda eid, key, *o: Ent(eid, "home_connect", key, o)  # noqa: E731
    return [
        e("binary_sensor.dishwasher_connectivity", ""), e("binary_sensor.dishwasher_remote_control", "remote_control"),
        e("binary_sensor.dishwasher_remote_start", "remote_start"), e("binary_sensor.dishwasher_door", "door"),
        e("button.dishwasher_stop_program", "stop_program"), e("number.dishwasher_start_in_relative", "start_in_relative"),
        e("select.dishwasher_active_program", "active_program", *PROGRAMS),
        e("select.dishwasher_selected_program", "selected_program", *PROGRAMS),
        e("sensor.dishwasher_door", "door"), e("sensor.dishwasher_operation_state", "operation_state"),
        e("sensor.dishwasher_program_progress", "program_progress"),
        e("sensor.dishwasher_remaining_program_time", "program_finish_time"),
        e("sensor.dishwasher_salt_nearly_empty", "salt_nearly_empty"),
        e("sensor.dishwasher_rinse_aid_nearly_empty", "rinse_aid_nearly_empty"),
        e("switch.dishwasher_power", "power"), e("switch.dishwasher_program_super60", "program_super60"),
        e("switch.dishwasher_vario_speed", "vario_speed_plus"), e("switch.dishwasher_intensive_zone", "intensiv_zone"),
        e("switch.dishwasher_silence_on_demand", "silence_on_demand"),
    ]


W = "samsung_washer_"


def _lt_entities():
    e = lambda eid, key, *o: Ent(eid.replace(".", "." + W), "localthings", key, o)  # noqa: E731
    return [
        e("binary_sensor.child_lock", "child_lock"), e("binary_sensor.detergent_low", "detergent_low"),
        e("binary_sensor.power", "power_switch"), e("binary_sensor.smart_control", "remote_control"),
        e("button.pause", "pause"), e("button.start", "start"), e("button.stop", "stop"), e("button.start_diagnosis", "start_diagnosis"),
        e("number.delay_start", "delay_end_hours"), e("select.cycle", "washer_cycle_table_02", *CYCLES),
        e("select.rinse_cycles", "rinse_cycles", "0", "1", "2"), e("select.spin_speed", "spin_speed", "no_spin", "800", "1400"),
        e("select.wash_temperature", "wash_temperature", "40"), e("sensor.completion_time", "completion_minutes"),
        e("sensor.energy", "energy_kwh"), e("sensor.estimated_finish", "finish_time"), e("sensor.machine_state", "machine_state"),
        e("sensor.progress", "progress"), e("sensor.progress_percent", "progress_percentage"),
        e("switch.bubble_soak", "bubble_soak"), e("switch.intensive", "intensive"), e("switch.pre_wash", "pre_wash"),
        e("time.finish_by", "delay_finish_at"),
    ]


class _St:
    def __init__(self, state, at, **attrs):
        self.state, self.attributes, self.last_updated, self.last_changed = str(state), attrs, at, at


class House:
    """A coordinator with one machine whose entities answer commands like the real ones."""

    def __init__(self, c, monkeypatch, kind):
        self.c, self.now, self.calls, self.refuse, self.deaf = c, NOW, [], None, False
        self.hc = kind == "dishwasher"
        self.st: dict[str, _St] = {}
        ents = _hc_entities() if self.hc else _lt_entities()
        if self.hc:
            self.set("sensor.dishwasher_operation_state", "ready")
            self.set("sensor.dishwasher_door", "closed")
            self.set("binary_sensor.dishwasher_remote_start", "on")
            self.set("binary_sensor.dishwasher_door", "unavailable")
            self.set("button.dishwasher_stop_program", "unknown")
            self.set("select.dishwasher_active_program", "unknown", options=list(PROGRAMS))
            self.set("select.dishwasher_selected_program", DW + "eco_50", options=list(PROGRAMS))
            self.set("switch.dishwasher_power", "on")
            self.set("switch.dishwasher_vario_speed", "off")
            self.set("switch.dishwasher_intensive_zone", "unavailable")
            self.set("switch.dishwasher_silence_on_demand", "unavailable")
            self.set("sensor.dishwasher_salt_nearly_empty", "off")
        else:
            for k, v in {"binary_sensor.smart_control": "on", "binary_sensor.power": "on", "binary_sensor.detergent_low": "off",
                         "button.pause": "unknown", "button.start": "unknown", "button.stop": "unknown",
                         "sensor.machine_state": "idle", "sensor.progress": "idle", "sensor.estimated_finish": "unknown",
                         "time.finish_by": "unknown", "switch.pre_wash": "off"}.items():
                self.set(k, v)
            self.set("switch.bubble_soak", "off", course_supported=False)
            self.set("number.delay_start", "0.0", unit_of_measurement="h")
            self.set("sensor.completion_time", "0", unit_of_measurement="min")
            self.set("sensor.energy", "931.0", unit_of_measurement="kWh")
            self.set("sensor.progress_percent", "0", unit_of_measurement="%")
            self.set("select.cycle", "1c", options=list(CYCLES))
            self.set("select.wash_temperature", "40", options=["40"])
            self.set("select.spin_speed", "1400", options=["no_spin", "800", "1400"])
            self.set("select.rinse_cycles", "2", options=["0", "1", "2"])
        old = c.hass.states.get
        c.hass.states = types.SimpleNamespace(get=lambda e: self.st.get(e) or old(e))
        c.hass.services = types.SimpleNamespace(has_service=lambda d, s: True, async_call=self.call)
        c.hass.async_create_task = lambda co: co.close()
        c.schedule_save = lambda: None

        async def noop(*a, **k):
            return None
        c.async_request_refresh = c.async_run_planner = noop
        monkeypatch.setattr(type(c), "_local_now", staticmethod(lambda: self.now))
        monkeypatch.setattr(type(c), "_appliance_entities", lambda s, dev: ents if dev == "ha-device" else [])
        monkeypatch.setattr(aa, "POLL_S", 0.001)
        c.register_subentry(_Entry("M", "Dishwasher" if self.hc else "Washer", {
            "entry_type": "device", "device_type": DeviceType.APPLIANCE, "phase_pair": "L1-L2", "nominal_power_kw": 2.0,
            "appliance_device": "ha-device", "appliance_default_kwh": 1.0, "appliance_default_duration_h": 2.0,
            # left over from the other integration: not used for a machine that is recognised
            "appl_operation_state": "sensor.old_state", "appl_selected_program": "select.old_program"}))
        self.model = c.appliances["M"]
        self.tick()

    def e(self, eid):
        return eid if self.hc else eid.replace(".", "." + W) if W not in eid else eid

    def set(self, eid, state, **attrs):
        eid = self.e(eid)
        keep = self.st[eid].attributes if eid in self.st else {}
        self.st[eid] = _St(state, self.now, **{**keep, **attrs})

    def value(self, eid):
        return self.st[self.e(eid)].state

    def tick(self, **dt):
        self.now += timedelta(**dt)
        self.c._update_appliances(self.now)
        return self.c.device_attributes("M") if not dt else self.look()

    def look(self):
        return self.c.appliance_status("M", self.now)

    def view(self):
        return self.c.appliance_control_view("M", self.c.appliance_control("M"), self.look())

    def start(self, **data):
        return asyncio.run(self.c.async_appliance_start("M", data))

    def command(self, action):
        asyncio.run(self.c.async_appliance_command("M", action))

    async def call(self, domain, service, data, blocking=False, context=None):
        self.calls.append((f"{domain}.{service}", dict(data)))
        if self.refuse and self.refuse in f"{domain}.{service} {data}":
            raise RuntimeError("it said no")
        if self.deaf:
            return
        ent = data.get("entity_id")
        if domain == "home_connect":
            if "program" in data:
                self.set("select.dishwasher_active_program", data["program"])
                self.set("select.dishwasher_selected_program", data["program"])
            s = data.get("b_s_h_common_option_start_in_relative")
            self.set("sensor.dishwasher_operation_state", "delayedstart" if s else "run")
        elif service == "press" and ent.endswith("stop_program"):
            self.set("sensor.dishwasher_operation_state", "ready")
            self.set("select.dishwasher_active_program", "unknown")
        elif service == "press" and ent.endswith("_start"):
            later = float(self.value("number.delay_start")) > 0
            self.set("sensor.machine_state", "active")
            self.set("sensor.progress", "delaywash" if later else "wash")
            if later:
                self.set("sensor.estimated_finish", (self.now + timedelta(hours=float(self.value("number.delay_start")))).isoformat())
        elif service == "press" and ent.endswith("_stop"):
            self.set("sensor.machine_state", "idle")
            self.set("sensor.progress", "idle")
        elif service == "press":
            self.set("sensor.machine_state", "pause")
        elif service == "select_option":
            self.set(ent, data["option"])
            if ent.endswith("_cycle") and data["option"] == "1b":
                self.set("select.wash_temperature", "60", options=["cold", "40", "60", "90"])
        elif domain == "switch":
            self.set(ent, "on" if service == "turn_on" else "off")
        elif domain == "time":
            h, m = (int(x) for x in data["time"].split(":")[:2])
            t = next_clock(self.now, f"{h}:{m}")
            self.set(ent, data["time"])
            self.set("number.delay_start", (t - self.now).total_seconds() / 3600)
        elif domain == "number":
            self.set(ent, data["value"])


@pytest.fixture
def dish(coordinator, monkeypatch):  # noqa: F811
    return House(coordinator, monkeypatch, "dishwasher")


@pytest.fixture
def wash(coordinator, monkeypatch):  # noqa: F811
    return House(coordinator, monkeypatch, "washer")


# ---------------------------------------------------------------------- which entity is what
def test_the_device_is_enough_for_a_home_connect_dishwasher():
    c = detect(_hc_entities())
    assert c.kind == "dishwasher" and c.delay == DELAY_START_S and len(c.programs) == 12
    assert c.roles["operation_state"] == "sensor.dishwasher_operation_state"
    assert c.roles["finish_at"] == "sensor.dishwasher_remaining_program_time"        # an old entity id, the right key
    assert c.roles["door"] == "sensor.dishwasher_door"                               # not the dead binary sensor
    assert c.roles["start_in"].startswith("number.") and c.roles["stop"].startswith("button.")
    assert [n for _e, n, _f in c.toggles] == ["Vario speed +", "Intensive zone", "Silence on demand"]


def test_the_device_is_enough_for_a_localthings_washer():
    c = detect(_lt_entities())
    assert c.kind == "washer" and c.delay == DELAY_FINISH_CLOCK and c.programs == CYCLES
    for role, end in {"operation_state": "machine_state", "phase": "progress", "progress": "progress_percent", "energy_total": "energy",
                      "finish_at": "estimated_finish", "remaining": "completion_time", "remote_start": "smart_control", "start": "start",
                      "finish_by": "finish_by", "delay": "delay_start", "power_state": "power"}.items():
        assert c.roles[role].endswith(W + end), role
    # the same without translation keys (an older version of the integration), apart from the cycle
    bare = [Ent(e.entity_id, e.platform, e.key if "cycle_table" in e.key else "", e.options) for e in _lt_entities()]
    assert {k: v for k, v in detect(bare).roles.items()} == c.roles


def test_only_machines_that_wash_or_dry_can_be_started():
    oven = [Ent("select.oven_selected_program", "home_connect", "selected_program", ("cooking_oven_program_heating_mode_hot_air",)),
            Ent("sensor.oven_operation_state", "home_connect", "operation_state")]
    assert detect(oven) is None
    assert detect([Ent(e.entity_id, "home_connect_alt", e.key, e.options) for e in _hc_entities()]) is None
    assert detect([]) is None
    washer = detect([Ent("select.w_selected_program", "home_connect", "selected_program", ("laundry_care_washer_program_cotton",))])
    assert washer.kind == "washer" and washer.delay == DELAY_FINISH_S


def test_programs_are_found_by_key_name_and_the_other_integrations_key():
    label = {DW + "intensiv_70": "Intensive 70ºC", DW + "kurz_60": "Speed 60ºC", SUPER: "Super 60ºC"}.get
    for w in (SUPER, "Dishcare.Dishwasher.Program.Super60", "Super 60", "super 60°C", "super60"):
        assert find_program(w, PROGRAMS, label) == SUPER, w
    assert find_program("Speed 60", PROGRAMS, label) == DW + "kurz_60"
    assert find_program("Super 70", PROGRAMS, label) is None and find_program("60", PROGRAMS, label) is None
    assert pretty_program(SUPER) == "Super 60" and pretty_program("laundry_care_washer_program_easy_care") == "Easy care"


# ---------------------------------------------------------------------- when
def test_times_are_the_next_ones_that_are_possible():
    tz = NOW.tzinfo
    now = datetime(2027, 1, 2, 20, 0, tzinfo=tz)
    f = lambda *a: choose_start(*a).strftime("%d %H:%M")  # noqa: E731
    assert f("finish_at", now, 2.5, "06:00") == "03 03:30" and f("start_at", now, 2.5, "06:00") == "03 06:00"
    assert f("finish_at", now.replace(hour=4), 2.5, "06:00") == "03 03:30"           # too late for today: the next morning
    assert f("finish_at", now.replace(hour=3, minute=30), 2.5, "06:00") == "02 03:30"
    assert f("now", now, 2.5, None) == "02 20:00"
    for bad in ("", None, "25:00", "x"):
        with pytest.raises(ValueError):
            choose_start("start_at", now, 1, bad)


def test_cheapest_is_done_in_time_and_only_in_allowed_hours():
    now = datetime(2027, 1, 2, 20, 10, tzinfo=NOW.tzinfo)
    price = lambda t: 0.2 if 2 <= t.hour < 5 else 0.5 if t.hour == 13 else 1.0  # noqa: E731
    end = now + timedelta(hours=24)
    go = lambda ok, latest=end, h=1.0: cheapest_start(now, h, 1.0, None, price, latest, ok)  # noqa: E731
    assert go(lambda t: True).strftime("%d %H:%M") == "03 02:00"
    awake = lambda t: 7 <= t.hour < 23  # noqa: E731
    assert go(awake).strftime("%d %H:%M") == "03 13:00"
    s = go(awake, now.replace(hour=12) + timedelta(days=1))
    assert s == now                                                                  # all the same: as early as possible
    assert go(awake, h=2.0) >= now and go(lambda t: 7 <= t.hour < 8, h=2.0) is None
    late = now.replace(hour=22, minute=10)                                           # "now" would end at 23:10
    assert cheapest_start(late, 1.0, 1.0, None, lambda t: 1.0, late + timedelta(hours=24), awake) > late
    for h in (0.5, 1.0, 2.4):                                                        # never one minute into a forbidden hour
        t = go(awake, h=h)
        assert all(awake(t + timedelta(hours=h) * i / 200) for i in range(200))


# ---------------------------------------------------------------------- the dishwasher
def test_the_super_60_button_is_there_and_finishes_at_six(dish):
    a = dish.tick()
    b = a["control"]["buttons"]
    assert [x["name"] for x in b] == ["Super 60 · done 06:00"] and a["control"]["kind"] == "dishwasher"
    dish.start(button="super60-0600")
    name, data = dish.calls[-1]
    assert name == "home_connect.set_program_and_options" and data["program"] == SUPER and data["affects_to"] == "active_program"
    assert data["device_id"] == "ha-device"
    start = dish.now + timedelta(seconds=data["b_s_h_common_option_start_in_relative"])
    assert isinstance(data["b_s_h_common_option_start_in_relative"], int)
    assert abs((start - dish.now.replace(hour=3, minute=35) - timedelta(days=1)).total_seconds()) < 2       # as the user's own script
    s = dish.tick(seconds=10)
    assert s["state_class"] == "delayed" and not s["pending"] and s["program"] == SUPER
    assert s["finish_at"].strftime("%H:%M") == "06:00" and s["start_at"].strftime("%H:%M") == "03:35"
    # the plan has the run there, and not before
    load = dish.c.appliance_expected_15m("M")
    at = [dish.c.occ_start + timedelta(minutes=15 * i) for i, v in enumerate(load) if v > 0]
    assert at[0].strftime("%H:%M") == "03:30" and at[-1].strftime("%H:%M") == "05:45" and sum(load) / 4 == pytest.approx(1.0, abs=0.01)
    assert dish.c.committed["M"] is False


def test_a_learned_duration_moves_the_start_also_when_the_other_integration_learned_it(dish):
    old = "Dishcare.Dishwasher.Program.Super60"
    dish.model.programs.clear()
    dish.model.record_run(old, 1.3, 1.5, [0.3] * 6, NOW.isoformat())
    dish.model.names = {old: "Kokevask"}
    run = dish.start(button="Super 60 · done 06:00")
    assert run["start_at"].strftime("%H:%M") == "04:30" and run["kwh"] == pytest.approx(1.3)
    assert dish.model.label(SUPER) == "Kokevask"
    dish.model.record_run(SUPER, 1.3, 1.5, [0.3] * 6, NOW.isoformat())
    assert list(dish.model.programs) == [old] and dish.model.stats(SUPER).runs == 2
    # after a restart the register uses the machine's own keys: one row per program on the panel
    dish.model.adopted = None
    dish.tick(seconds=10)
    assert list(dish.model.programs) == [SUPER] and dish.model.names == {SUPER: "Kokevask"}
    row = next(x for x in dish.c.appliances_payload() if x["device_id"] == "M")
    assert row["can_start"] and not row["energy_counter"] and [p["name"] for p in row["programs"]] == ["Kokevask"]


def test_a_removed_button_does_not_come_back(dish):
    asyncio.run(dish.c.async_appliance_button("M", "delete", "super60-0600"))
    dish.tick(seconds=10)
    m = ApplianceModel.from_dict(json.loads(json.dumps(dish.model.to_dict())))
    assert m.buttons == [] and dish.model.buttons == []
    asyncio.run(dish.c.async_appliance_button("M", "save", "Eco tonight", {"program": "Eco 50", "when": "start_at", "time": "23:00"}))
    assert dish.model.buttons == [{"id": "b1", "name": "Eco tonight", "program": DW + "eco_50", "when": "start_at", "time": "23:00"}]
    assert dish.start(button="Eco tonight")["start_at"].strftime("%H:%M") == "23:00"
    with pytest.raises(ValueError, match="Choose a time"):
        asyncio.run(dish.c.async_appliance_button("M", "save", "x", {"program": "Eco 50", "when": "start_at"}))


def test_start_now_with_an_option_and_the_power_switched_on_first(dish):
    dish.set("switch.dishwasher_power", "off")
    dish.start(program="Quick 45", options={"switch.dishwasher_vario_speed": True})
    assert [n for n, _d in dish.calls] == ["switch.turn_on", "home_connect.set_program_and_options"]
    d = dish.calls[-1][1]
    assert d["dishcare_dishwasher_option_vario_speed_plus"] is True and "b_s_h_common_option_start_in_relative" not in d
    dish.set("sensor.dishwasher_remaining_program_time", (dish.now + timedelta(minutes=45)).isoformat())
    dish.set("sensor.dishwasher_program_progress", "20", unit_of_measurement="%")
    s = dish.tick(seconds=10)
    assert s["state_class"] == "running" and s["remaining_h"] == pytest.approx(0.75, abs=0.01) and s["progress"] == 20
    assert dish.model.sent is None
    with pytest.raises(ValueError, match="running"):
        dish.start(program="Eco 50")


@pytest.mark.parametrize("ent,state,text", [
    ("binary_sensor.dishwasher_remote_start", "off", "remote start"), ("sensor.dishwasher_door", "open", "Close the door"),
    ("sensor.dishwasher_operation_state", "unavailable", "does not answer")])
def test_what_stops_a_start_is_said_and_nothing_is_sent(dish, ent, state, text):
    dish.set(ent, state)
    assert text in dish.view()["blocked"]
    with pytest.raises(ValueError, match=text):
        dish.start(button="super60-0600")
    assert dish.calls == [] and dish.model.sent is None


def test_a_refused_start_gives_the_machines_reason(dish):
    dish.refuse = "set_program_and_options"
    with pytest.raises(ValueError, match="did not accept the start: it said no"):
        dish.start(program="Eco 50")
    assert dish.model.sent is None and dish.c._appl_busy == set()


def test_remote_start_is_checked_again_after_the_power_came_on(dish):
    dish.set("switch.dishwasher_power", "off")
    dish.set("binary_sensor.dishwasher_remote_start", "off")
    assert dish.view()["blocked"] is None                       # not known while the machine is off
    with pytest.raises(ValueError, match="remote start"):
        dish.start(program="Eco 50")
    assert [n for n, _d in dish.calls] == ["switch.turn_on"]


def test_no_integration_is_told(dish):
    dish.c.hass.services.has_service = lambda d, s: d != "home_connect"
    with pytest.raises(ValueError, match="integration is not loaded"):
        dish.start(program="Eco 50")


def test_a_start_the_machine_never_answers_is_shown_as_an_error(dish):
    dish.deaf = True
    dish.start(button="super60-0600")
    s = dish.tick(seconds=10)
    assert s["pending"] and s["state_class"] == "delayed"
    s = dish.tick(seconds=180)
    assert s["state_class"] == "idle" and "did not start" in dish.view()["error"]
    dish.tick(hours=13)
    assert dish.view()["error"] is None


def test_another_time_changes_the_waiting_program_and_falls_back_to_a_new_start(dish):
    dish.start(button="super60-0600")
    dish.tick(seconds=10)
    dish.calls.clear()
    dish.start(program=SUPER, when="start_at", time="01:00")
    assert len(dish.calls) == 1 and "program" not in dish.calls[0][1]
    assert dish.tick(seconds=10)["start_at"].strftime("%H:%M") == "01:00"
    # the machine refuses that: cancel and start again
    dish.calls.clear()
    real = dish.call

    async def no_change(domain, service, data, blocking=False, context=None):
        if domain == "home_connect" and "program" not in data:
            dish.calls.append(("refused", data))
            raise RuntimeError("not now")
        await real(domain, service, data, blocking, context)
    dish.c.hass.services.async_call = no_change
    dish.start(program=SUPER, when="start_at", time="02:00")
    assert [n for n, _d in dish.calls] == ["refused", "button.press", "home_connect.set_program_and_options"]
    assert dish.tick(seconds=10)["start_at"].strftime("%H:%M") == "02:00"


def test_a_lost_waiting_start_is_told(dish):
    dish.start(button="super60-0600")
    dish.tick(seconds=10)
    dish.refuse = "'program':"
    with pytest.raises(ValueError, match="The start that was waiting is cancelled"):
        dish.start(program="Eco 50", when="start_at", time="02:00")
    assert dish.look()["state_class"] == "idle"


def test_cancel_on_the_card_and_on_the_machine(dish):
    dish.start(button="super60-0600")
    dish.tick(seconds=10)
    dish.command("stop")
    assert dish.calls[-1] == ("button.press", {"entity_id": "button.dishwasher_stop_program"})
    assert dish.tick(seconds=10)["state_class"] == "idle" and dish.view()["error"] is None
    dish.start(button="super60-0600")
    dish.tick(seconds=10)
    dish.set("sensor.dishwasher_operation_state", "ready")                            # cancelled at the machine
    dish.tick(seconds=10)
    assert dish.model.sent is None and dish.view()["error"] is None
    with pytest.raises(ValueError, match="no pause button"):
        dish.command("pause")


def test_a_lost_connection_keeps_the_waiting_start_in_the_plan(dish):
    dish.start(button="super60-0600")
    dish.tick(seconds=10)
    dish.set("sensor.dishwasher_operation_state", "unavailable")
    dish.set("select.dishwasher_active_program", "unavailable")
    dish.set("select.dishwasher_selected_program", "unavailable")
    s = dish.tick(minutes=30)
    assert s["state_class"] == "delayed" and s["offline"] and s["program"] == SUPER and s["start_at"].strftime("%H:%M") == "03:35"
    assert sum(dish.c.appliance_expected_15m("M")) / 4 == pytest.approx(1.0, abs=0.01)
    # a restart keeps it
    m = ApplianceModel.from_dict(json.loads(json.dumps(dish.model.to_dict())))
    assert m.sent == dish.model.sent and m.buttons == dish.model.buttons


def test_a_delay_set_on_the_machine_is_read_from_when_it_was_reported(dish):
    dish.set("select.dishwasher_active_program", DW + "eco_50")
    dish.set("number.dishwasher_start_in_relative", "36000", unit_of_measurement="s")
    dish.set("sensor.dishwasher_operation_state", "delayedstart")
    at = dish.now + timedelta(hours=10)
    assert dish.tick(seconds=10)["start_at"] == at and dish.tick(hours=3)["start_at"] == at


def test_duration_is_learned_without_a_power_sensor_but_not_from_a_stopped_run(dish):
    dish.start(program="Eco 50")
    dish.tick(seconds=10)
    for _ in range(6):
        dish.tick(minutes=30)
    dish.set("sensor.dishwasher_operation_state", "finished")
    dish.tick(seconds=10)
    st = dish.model.stats(DW + "eco_50")
    assert st.runs == 1 and st.duration_h == pytest.approx(3.0, abs=0.01) and st.kwh == 1.0 and st.kwh_guess
    p = dish.c.appliance_preview("M", {"program": "Eco 50"})
    assert p["hours_known"] and not p["kwh_known"]
    dish.model.default_kwh = 0.8                                 # the setting is changed: an energy never measured follows it
    assert dish.c.appliance_preview("M", {"program": "Eco 50"})["kwh"] == 0.8
    dish.set("sensor.dishwasher_operation_state", "ready")
    dish.start(program="Eco 50")
    dish.tick(seconds=10)
    dish.tick(minutes=30)
    dish.command("stop")
    dish.tick(seconds=10)
    assert dish.model.stats(DW + "eco_50").runs == 1


def test_a_pause_and_a_short_loss_of_contact_do_not_split_the_run(dish):
    dish.start(program="Eco 50")
    dish.tick(seconds=10)
    dish.tick(minutes=30)
    for state in ("pause", "unavailable", "actionrequired"):
        dish.set("sensor.dishwasher_operation_state", state)
        s = dish.tick(minutes=5)
        assert s["state_class"] == "running" and s["paused"] == (state == "pause"), state
    dish.set("sensor.dishwasher_operation_state", "run")
    dish.tick(minutes=30)
    dish.set("sensor.dishwasher_operation_state", "finished")
    dish.tick(seconds=10)
    assert dish.model.stats(DW + "eco_50").duration_h == pytest.approx(1.17, abs=0.02)      # the 5 min pause is not part of it
    # away for good: the run ends and nothing wrong is learned
    dish.set("sensor.dishwasher_operation_state", "run")
    dish.tick(seconds=10)
    dish.set("sensor.dishwasher_operation_state", "unavailable")
    for _ in range(20):
        dish.tick(minutes=1)
    assert dish.model.run_start is None and dish.model.stats(DW + "eco_50").runs == 1 and dish.look()["state_class"] == "idle"


def test_salt_and_silence_on_demand(dish):
    assert dish.view()["needs"] == [] and [t["name"] for t in dish.view()["toggles"]] == ["Vario speed +"]
    dish.set("sensor.dishwasher_salt_nearly_empty", "present")
    dish.set("sensor.dishwasher_operation_state", "run")
    dish.set("switch.dishwasher_silence_on_demand", "off")
    assert dish.view()["needs"] == ["Salt"]
    assert [t["name"] for t in dish.view()["toggles"] if t["now"]] == ["Silence on demand"]


# ---------------------------------------------------------------------- the washer
def test_the_washer_is_set_up_and_started_in_the_right_order(wash):
    run = wash.start(program="1b", when="finish_at", time="18:45", options={"temperature": "40", "spin": "800", "Pre-wash": True})
    e = wash.e
    assert wash.calls == [
        ("select.select_option", {"entity_id": e("select.cycle"), "option": "1b"}),
        ("select.select_option", {"entity_id": e("select.wash_temperature"), "option": "40"}),      # the cycle chose 60
        ("select.select_option", {"entity_id": e("select.spin_speed"), "option": "800"}),
        ("switch.turn_on", {"entity_id": e("switch.pre_wash")}),
        ("time.set_value", {"entity_id": e("time.finish_by"), "time": "18:45:00"}),                 # to the minute
        ("button.press", {"entity_id": e("button.start")})]
    assert run["key"] == "1b @ 40 °C"
    s = wash.tick(seconds=10)
    assert s["state_class"] == "delayed" and s["finish_at"].strftime("%H:%M") == "18:45" and s["start_at"].strftime("%H:%M") == "16:45"


def test_the_washer_starts_now_without_an_old_delay(wash):
    wash.set("number.delay_start", "3.0")
    wash.start()
    assert [n for n, _d in wash.calls] == ["number.set_value", "button.press"]
    assert wash.tick(seconds=10)["state_class"] == "running"


def test_only_choices_the_cycle_has_are_shown(wash):
    v = wash.view()
    assert [t["name"] for t in v["toggles"]] == ["Pre-wash"]                         # not Bubble soak: course_supported is False
    assert [(d["name"], d["value"]) for d in v["dials"]] == [("Temperature", "40"), ("Spin", "1400"), ("Rinses", "2")]


def test_smart_control_off_is_told(wash):
    wash.set("binary_sensor.smart_control", "off")
    assert wash.view()["blocked"] == "Turn on Smart Control on the washer."
    wash.set("binary_sensor.power", "off")
    assert wash.view()["blocked"] == "Turn on the washer, and then Smart Control on it."
    with pytest.raises(ValueError, match="Smart Control"):
        wash.start()
    assert wash.calls == []


def test_a_temperature_the_cycle_does_not_have_is_refused_before_the_start(wash):
    with pytest.raises(ValueError, match="Temperature 90 °C cannot be used with this program"):
        wash.start(program="1c", options={"temperature": "90"})
    assert not any(n == "button.press" for n, _d in wash.calls)


def test_the_washers_finish_time_wins_when_it_was_changed_there(wash):
    wash.start(when="finish_at", time="18:45")
    wash.tick(seconds=10)
    wash.set("sensor.estimated_finish", wash.now.replace(hour=21, minute=0).isoformat())
    s = wash.tick(seconds=10)
    assert s["finish_at"].strftime("%H:%M") == "21:00" and s["start_at"].strftime("%H:%M") == "19:00"


def test_the_washers_own_counter_gives_the_energy(wash):
    wash.start()
    wash.tick(seconds=10)
    assert wash.view()["run_kwh"] is None
    for i in range(8):
        wash.set("sensor.energy", 931.0 + 0.1 * (i + 1))
        wash.tick(minutes=15)
    assert wash.view()["phase"] == "Wash"
    wash.set("sensor.progress", "finish")
    wash.tick(seconds=10)
    st = wash.model.stats("1c @ 40 °C")
    assert st.runs == 1 and st.kwh == pytest.approx(0.8, abs=0.001) and st.duration_h == pytest.approx(2.0, abs=0.01) and not st.kwh_guess


def test_pause_and_resume_on_the_washer(wash):
    wash.start()
    wash.tick(seconds=10)
    assert set(wash.view()["can"]) == {"stop", "pause", "resume"}
    wash.command("pause")
    assert wash.tick(seconds=10)["paused"] and wash.c.get_device_live_power_kw("M") == 0
    wash.command("resume")
    assert wash.calls[-1] == ("button.press", {"entity_id": wash.e("button.start")})
    assert wash.tick(seconds=10)["state_class"] == "running" and wash.model.run_start


def test_more_than_24_hours_ahead_is_refused(wash):
    wash.now = wash.now.replace(hour=12, minute=0)
    with pytest.raises(ValueError, match="24 hours, until it is done"):
        wash.start(when="start_at", time="11:00")


# ---------------------------------------------------------------------- price and preview
def test_preview_cheapest_awake_and_away(dish):
    c = dish.c
    dish.now = NOW.replace(hour=20, minute=10)
    c._update_occupancy(NOW.replace(hour=20, minute=0))
    c.price_series.timestamps = [NOW.replace(hour=20, minute=0) + timedelta(hours=i) for i in range(72)]
    c.price_series.total_price_15m = [0.1 if 24 <= (20 + i // 4) < 29 else 1.0 for i in range(288)]
    any_time = c.appliance_preview("M", {"program": "Eco 50", "when": "cheapest", "awake_only": False})
    assert any_time["start_at"][11:16] == "00:00" and any_time["saving"] == pytest.approx(0.9, abs=0.01) and any_time["cost"] == pytest.approx(0.1)
    awake = c.appliance_preview("M", {"program": "Eco 50", "when": "cheapest"})
    at, end = datetime.fromisoformat(awake["start_at"]), datetime.fromisoformat(awake["finish_at"])
    while at < end:
        assert c.occupancy.state_at(at, c.is_workday) in ("home_awake", "home_office"), at
        at += timedelta(minutes=5)
    assert len(awake["bars"]) == 24 and {b["awake"] for b in awake["bars"]} == {True, False}
    c.mode, c.arrival_time = GridMode.AWAY, None
    p = c.appliance_preview("M", {"program": "Eco 50", "when": "cheapest"})
    assert "someone is home and awake" in p["error"] and p["hours"] == 2.0
    assert c.appliance_preview("M", {"program": "Eco 50", "when": "finish_at", "time": "06:00"})["error"] is None
    assert dish.calls == []                                                          # a preview sends nothing


def test_done_by_is_kept_at_every_time_of_day(dish):
    dish.c.price_series.timestamps = [NOW.replace(hour=0, minute=0) + timedelta(hours=i) for i in range(72)]
    for hour in range(24):
        for minute in (0, 7, 59):
            dish.now = NOW.replace(hour=hour, minute=minute)
            for when, extra in (("finish_at", {"time": "06:00"}), ("start_at", {"time": "06:00"}),
                                ("cheapest", {"done_by": "06:00", "awake_only": False})):
                run = dish.c._appl_times(*dish.c._appl_request("M", {"program": SUPER, "when": when, **extra}), dish.now)
                wait = (run["start_at"] - dish.now).total_seconds()
                assert 0 <= wait <= 86400, (hour, minute, when)
                if when == "finish_at":
                    assert abs((run["finish_at"] - run["finish_at"].replace(hour=6, minute=0, second=0)).total_seconds()) < 60
                if when == "cheapest":
                    assert run["finish_at"] <= next_clock(dish.now, "06:00", dish.now + timedelta(hours=run["hours"])) + timedelta(seconds=1)


# ---------------------------------------------------------------------- the rest
def test_old_appliances_still_work_and_a_lost_device_is_told(dish):
    c = dish.c
    dish.st["sensor.old_state"] = _St("Run", NOW)
    c.device_entries["M"].data["appliance_device"] = "gone"
    c._appl_controls.clear()
    a = c.device_attributes("M")
    assert "control" not in a and a["appliance_state_class"] == "running"            # the chosen entities are used again
    assert "no entities in use" in a["device_warnings"][0]
    for fn in (lambda: c.async_appliance_start("M", {}), lambda: c.async_appliance_command("M", "stop")):
        with pytest.raises(ValueError, match="only read this machine"):
            asyncio.run(fn())


def test_a_machine_is_named_by_id_or_name(dish):
    assert dish.c.appliance_id("M") == "M" and dish.c.appliance_id(" dishwasher ") == "M"
    for bad in ("Oven", "Heat Pump"):
        with pytest.raises(ValueError, match="no machine"):
            dish.c.appliance_id(bad)


@pytest.mark.parametrize("kind", ["dish", "wash"])
def test_attributes_are_json_and_small(kind, request):
    a = request.getfixturevalue(kind).c.device_attributes("M")
    assert len(json.dumps(a["control"])) < 6000
    assert {"appl_operation_state", "appl_selected_program"} <= set(a["entities"])


def test_setting_only_the_duration_keeps_the_default_energy():
    m = ApplianceModel(device_id="x", default_kwh=1.1)
    m.set_manual("p", None, 1.5)
    assert m.stats("p").kwh == 1.1 and m.stats("p").duration_h == 1.5
    m.record_run("p", 0.7, 1.4, [0.7], NOW.isoformat())
    assert m.stats("p").kwh == pytest.approx(0.7) and not m.stats("p").manual


def test_texts_and_version_follow_each_other():
    s = json.loads((PC / "strings.json").read_text(encoding="utf-8"))
    assert s == json.loads((PC / "translations" / "en.json").read_text(encoding="utf-8"))
    flow = (PC / "config_flow.py").read_text(encoding="utf-8")
    assert 'vol.Required("other_machine"): section(' in flow
    from custom_components.power_controller.const import APPLIANCE_ROLE_CONF
    for step in (s["config"]["step"]["device_details"], s["options"]["step"]["init"]):
        sec = step["sections"]["other_machine"]
        assert set(APPLIANCE_ROLE_CONF.values()) <= set(sec["data"]) and not set(sec["data"]) & set(step["data"])
    services = (PC / "services.yaml").read_text(encoding="utf-8")
    for name in ("appliance_start", "appliance_command", "appliance_button"):
        assert re.search(rf"^{name}:$", services, re.M)


@pytest.mark.skipif(importlib.util.find_spec("homeassistant") is not None, reason="real Home Assistant installed")
def test_the_collapsed_fields_are_stored_flat():
    saved = dict(sys.modules)
    try:
        _install_stubs()
        sys.modules.pop("custom_components.power_controller.config_flow", None)
        cf = importlib.import_module("custom_components.power_controller.config_flow")
        schema = cf._device_schema(DeviceType.APPLIANCE, [], {}, False)
        given = {"name": "Dishwasher", "appliance_device": "d", "other_machine": {"appl_progress": "sensor.p", "appliance_running_states": ""}}
        flat = cf._flat(schema, given)
        assert flat["appl_progress"] == "sensor.p" and "other_machine" not in flat
        out = cf._cleared(schema, given)
        assert out["appl_progress"] == "sensor.p" and out["appl_operation_state"] is None and "other_machine" not in out
        assert out["appliance_device"] == "d" and out["power_sensor"] is None
    finally:
        sys.modules.clear()
        sys.modules.update(saved)
