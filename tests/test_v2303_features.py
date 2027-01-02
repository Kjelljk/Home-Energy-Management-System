"""2.30.3: the overload settings are explained – manual, help texts and form say the same; the old departure
no longer keeps the house out of town after the arrival; the regulator box and the values on the cards."""
import asyncio
import json
import re
from datetime import timedelta
from pathlib import Path

import pytest

from custom_components.power_controller.const import (
    DeviceType, DistStatus, GridMode, PhasePair, it_phase_amps_to_power_kw, phase_pair_conductors,
    power_kw_to_it_phase_amps,
)
from custom_components.power_controller.distributor import DeviceAllocation, PowerDistributor
from custom_components.power_controller.overload import STATE_ACCEPTING, STATE_LIMITING, OAParams, OverloadAcceptance
from test_coordinator_card_contract import NOW as CNOW, _State, coordinator  # noqa: F401
from test_v2290_features import _quiet

ROOT = Path(__file__).parents[1]
PC = ROOT / "custom_components" / "power_controller"
# form field -> (parameter, start of its row in the manual)
FIELDS = {
    "oa_delay_5_min": ("delay_5_min", "Acceptance time at 5 % overload"),
    "oa_delay_20_min": ("delay_20_min", "Acceptance time at 20 % overload"),
    "oa_ramp_5_min": ("ramp_5_min", "Ramp-down time at 5 % overload"),
    "oa_ramp_20_min": ("ramp_20_min", "Ramp-down time at 20 % overload"),
    "oa_recover_fast_min": ("recover_fast_min", "Recovery time at 80 % load or less"),
    "oa_recover_slow_min": ("recover_slow_min", "Recovery time at 100 % load"),
    "oa_hard_ratio": ("hard_ratio", "Immediate limit from"),
}


def _steps() -> list[dict]:
    text = (PC / "strings.json").read_text(encoding="utf-8")
    assert text == (PC / "translations" / "en.json").read_text(encoding="utf-8")
    j = json.loads(text)
    return [j["config"]["step"]["user"], j["options"]["step"]["hub_settings"]]


def _row(label: str) -> list[float]:
    """Default, B/C/D, K/Z and gG from the manual's table of values."""
    manual = (ROOT / "docs" / "USER_MANUAL.md").read_text(encoding="utf-8")
    line = re.search(rf"^\| {re.escape(label)} \| (\d.*)\|$", manual, re.M)
    assert line, label
    return [float(re.match(r"\s*([\d.]+)", c)[1]) for c in line[1].split("|")]


@pytest.mark.parametrize("field", FIELDS)
def test_manual_form_and_help_text_agree(field):
    attr, label = FIELDS[field]
    default, breaker, strict, fuse = _row(label)
    assert default == getattr(OAParams(), attr)
    lo, hi, step = map(float, re.search(rf'"{attr}", ([\d.]+), ([\d.]+), ([\d.]+)\)',
                                        (PC / "config_flow.py").read_text(encoding="utf-8")).groups())
    for v in (breaker, strict, fuse):          # the form accepts every recommended value
        assert lo <= v <= hi and abs(v / step - round(v / step)) < 1e-6
    for st in _steps():
        assert st["data"][field].startswith(label)
        h = st["data_description"][field]
        if "Breaker type" in h:
            assert f"B, C or D: {breaker:g}." in h and f"(K, Z): {strict:g}." in h and f"gG: {fuse:g}." in h
        else:
            assert breaker == strict == fuse and f"{fuse:g} suits most" in h


def test_the_examples_in_the_manual():
    p = OAParams()
    assert (p.delay_min(1.2), p.ramp_min(1.2)) == (2.0, 5.0)
    assert round(p.delay_min(1.10), 1) == 7.3 and round(p.ramp_min(1.10), 1) == 8.3


# ---------------------------------------------------------------- arrival at the end of a trip
def _trip(c):
    """The last minute of a trip: the Departure it began with has passed, the Arrival is now."""
    _quiet(c)
    c.mode = c._mode_seen = GridMode.ARRIVING
    c.departure_time, c.arrival_time = CNOW - timedelta(days=3), CNOW
    c.occupancy.house_week = {k: "A" * 48 for k in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")}   # nobody home
    c.occupancy_selected = "away_work"


def _away_hours(c, now=CNOW):
    return c.planner._away_mask(now, 72, c.mode, c.arrival_time, c.departure_time)


def test_the_departure_of_the_trip_is_over_at_the_arrival(coordinator):  # noqa: F811
    c = coordinator
    _trip(c)
    c._update_mode_transitions(CNOW)
    assert c.mode == GridMode.HOME and c.departure_time is None and c.arrival_time is None
    assert not any(_away_hours(c))                       # before 2.30.3: out of town for all 72 hours
    c._update_occupancy(CNOW)
    t = c._device_spec("HP", {})
    assert t["target_temps_72h"][:4] == [t["comfort_temp"]] * 3 + [t["eco_temp"]]      # also with nobody home yet


def test_a_later_departure_is_kept(coordinator):  # noqa: F811
    c = coordinator
    _trip(c)
    c.departure_time = CNOW + timedelta(hours=48)        # a stay at a cabin: it ends then
    c._update_mode_transitions(CNOW)
    assert c.mode == GridMode.HOME and c.departure_time == CNOW + timedelta(hours=48)
    assert _away_hours(c) == [False] * 48 + [True] * 24


@pytest.mark.parametrize("by", ["select", "presence"])
def test_home_by_hand_ends_the_trip_too(coordinator, by):  # noqa: F811
    c = coordinator
    _trip(c)
    c.arrival_time = CNOW + timedelta(hours=5)           # home earlier than planned
    c.async_update_listeners = lambda: None
    if by == "select":
        asyncio.run(c.async_set_mode(GridMode.HOME))     # what the Mode select calls
    else:
        c.presence.set_states("mode", "Home", ["home"])
        asyncio.run(c.async_apply_presence("home"))
    assert c.mode == GridMode.HOME and c.arrival_time is None and c.departure_time is None


def test_the_plan_made_a_minute_before_the_arrival_keeps_the_comfort(coordinator):  # noqa: F811
    c = coordinator
    _trip(c)
    c.occ_start = None
    c._update_occupancy(CNOW)                            # the hh:59 plan starts with the hour of the arrival
    spec = c._device_spec("HP", {})
    assert spec["target_temps_72h"][:4] == [spec["comfort_temp"]] * 3 + [spec["eco_temp"]]
    c.arrival_time = CNOW + timedelta(hours=10)          # before the arrival nothing changes
    spec = c._device_spec("HP", {})
    assert spec["target_temps_72h"][:10] == [spec["eco_temp"]] * 10


def _regulated(c, room=24.5, device=25.0, attrs=None):
    """A heat pump regulated by the room sensor, last setpoint sent ten minutes ago."""
    d = c.device_entries["HP"].data
    d["enable_pi_governor"] = True
    c._started_at = CNOW - timedelta(hours=3)            # past the grace period: 30 min between two setpoints
    old, sent = c.hass.states.get, []
    st = {"climate.heat_pump": _State("heat", {"temperature": device, "min_temp": 16, "max_temp": 30, **(attrs or {})}),
          "sensor.room": _State(room), "input_number.comfort": _State(24.0), "input_number.eco": _State(21.0)}
    c.hass.states.get = lambda e: st.get(e) or old(e)

    async def call(_domain, _service, data, blocking=False):
        sent.append(data["temperature"])
        return True
    c._safe_call = call
    c.plan_result.setpoints = {"HP": [24.0] * 72}
    c._last_switch_ts["HP"], c.commanded_setpoint["HP"] = CNOW - timedelta(minutes=10), device
    return d, st, sent


def test_the_card_tells_calculated_and_sent_setpoint_apart(coordinator):  # noqa: F811
    c = coordinator
    d, _, sent = _regulated(c)
    asyncio.run(c._actuate_climate_heating(CNOW, "HP", d, "climate.heat_pump", False))
    a = c.device_attributes("HP")
    g = a["governor"]
    assert sent == [] and g["setpoint_valid"] < 25.0                      # wanted, but not sent: the device keeps 25
    assert a["last_command"]["value"] == 25.0 and a["hold_remaining_s"] > 0
    assert g["paused"] is None and g["min_step"] == c.control.temp_min_delta_c
    later = CNOW + timedelta(minutes=25)
    asyncio.run(c._actuate_climate_heating(later, "HP", d, "climate.heat_pump", False))
    assert sent == [c.device_attributes("HP")["governor"]["setpoint_valid"]]


def test_the_calculated_setpoint_is_one_the_device_can_have(coordinator):  # noqa: F811
    c = coordinator
    d, _, _ = _regulated(c, attrs={"target_temp_step": 1.0})
    asyncio.run(c._actuate_climate_heating(CNOW, "HP", d, "climate.heat_pump", False))
    g = c.device_attributes("HP")["governor"]
    assert g["setpoint_out"] == 23.5 and g["setpoint_valid"] == 24.0


def test_the_card_knows_when_the_regulator_is_not_in_use(coordinator):  # noqa: F811
    c = coordinator
    d, st, _ = _regulated(c)
    run = lambda setback=False: asyncio.run(c._actuate_climate_heating(CNOW, "HP", d, "climate.heat_pump", setback))  # noqa: E731
    paused = lambda: c.device_attributes("HP")["governor"]["paused"]  # noqa: E731
    run()
    assert paused() is None
    run(setback=True)
    assert paused() == "limit"
    c.zone_window_hold = lambda zid, now=None: True
    run()
    assert paused() == "window"
    c.zone_window_hold = lambda zid, now=None: False
    st["sensor.room"] = _State("unavailable")
    run()
    assert paused() == "sensor"
    d["enable_pi_governor"] = False
    assert c.device_attributes("HP")["governor"] is None


def test_values_have_their_entity(coordinator):  # noqa: F811
    c = coordinator
    c.device_entries["HP"].data.update(oot_temp_entity="input_number.oot")
    e = c.device_attributes("HP")["entities"]
    assert e["room_temp"] == "sensor.room" and e["oot_temp"] == "input_number.oot"
    assert e["pc_power"] == "sensor.uid_HP_power" and e["pc_status"] == "sensor.uid_HP_dist_status"
    assert c.thermal_zones_payload()[0]["room_entity"] == "sensor.room"
    assert c.overview_payload()["tile_entities"]["status_text"] == "sensor.uid_HUB_status_text"
    h = c.house_payload()
    assert h["entities"]["total_plan"] == "sensor.uid_HUB_total_plan" and h["entities"]["occupancy"]
    assert {u["entity"] for u in h["plan"]["upcoming"]} <= {"sensor.uid_HP_plan", "sensor.uid_EV_plan"}


def test_the_status_lines_keep_their_own_style():
    """The list of stays had the same class name, and its rule put the icon above the text in the Status box."""
    js = (PC / "www" / "power-controller-panel.js").read_text(encoding="utf-8")
    assert re.findall(r"^\s*(\S*\s?)\.stl\{", js, re.M) == [".ovst "]
    card = (PC / "www" / "power-controller-object-card.js").read_text(encoding="utf-8")
    assert "Setpoint sent to device" not in card and "Setpoint on the device" in card


# ---- running devices keep running while an overload is tolerated ----
FUSE = 25.0


def _dev(name, amps, prio, kind="switch", **kw):
    """A committed device the plan wants on; ``amps`` = nominal current on L1 and L2."""
    dtype = {"switch": DeviceType.SWITCH, "ev": DeviceType.EV_CHARGER}.get(kind, DeviceType.CLIMATE_HEATING)
    p = it_phase_amps_to_power_kw(amps)
    return {"entry_id": name, "device_type": dtype, "heater_kind": kind, "phase_pair": PhasePair.L1_L2, "nominal_power_kw": p,
            "planned_kw": p, "dist_priority": prio, "committed": True, "min_current_a": 6, **kw}


class _House:
    """Real overload acceptance and distributor, one step per 10 s, other loads on L1 and L2."""

    def __init__(self, *devs, off=()):
        self.oa, self.dist = OverloadAcceptance(OAParams()), PowerDistributor()
        self.devs, self.on, self.idle = devs, {d["entry_id"]: d["entry_id"] not in off for d in devs}, set()

    def step(self, other, seconds=10):
        for _ in range(seconds // 10):
            live = {d["entry_id"]: d["nominal_power_kw"] if self.on[d["entry_id"]] and d["entry_id"] not in self.idle else 0.0
                    for d in self.devs}
            amps = other + sum(power_kw_to_it_phase_amps(v) for v in live.values())
            ph = {"L1": amps, "L2": amps, "L3": 0.0}
            lim = {p: self.oa.update(p, a, FUSE, 10) for p, a in ph.items()}
            al = self.dist.distribute([{**d, "live_power_kw": live[d["entry_id"]]} for d in self.devs], 50.0, lim, ph,
                                      oa_state={p: self.oa.state(p) for p in ph}, rated_a=dict.fromkeys(ph, FUSE))
            self.on = {k: a.allowed_kw > 0 for k, a in al.items()}
        return self.on


@pytest.mark.parametrize("amps, accepted_s", [(26.25, 600), (30.0, 120)])
def test_running_devices_keep_running_through_the_acceptance_time(amps, accepted_s):
    h = _House(_dev("A", 8, 1), _dev("B", 8, 2))
    assert h.step(5, 60) == {"A": True, "B": True}
    assert h.step(amps - 16, accepted_s - 10) == {"A": True, "B": True} and h.oa.state("L1") == STATE_ACCEPTING
    assert h.step(amps - 16, 300) == {"A": True, "B": False}        # the ramp-down takes the lowest priority first


def test_a_short_overload_switches_nothing_off():
    h = _House(_dev("A", 8, 1), _dev("B", 8, 2))
    for other in (5, 14, 5):
        assert h.step(other, 90) == {"A": True, "B": True}


def test_the_last_ampere_is_only_kept_before_a_start():
    h = _House(_dev("A", 8, 1), _dev("B", 8, 2))
    assert h.step(8.6, 1200) == {"A": True, "B": True}              # 24.6 A: running devices stay on
    h = _House(_dev("A", 8, 1), _dev("B", 8, 2), off=("B",))
    assert h.step(8.6, 60) == {"A": True, "B": False}               # it would be 24.6 A: not started
    assert h.step(7.9, 60) == {"A": True, "B": True}


def test_nothing_starts_while_an_overload_is_tolerated():
    h = _House(_dev("A", 8, 1), _dev("B", 8, 2), off=("A",))
    assert h.step(18, 60) == {"A": False, "B": True} and h.oa.state("L1") == STATE_ACCEPTING


def test_a_very_large_overload_is_not_tolerated():
    h = _House(_dev("A", 8, 1), _dev("B", 8, 2))
    h.step(5, 60)
    assert h.step(23, 10) == {"A": False, "B": False} and h.oa.state("L1") == STATE_LIMITING


def test_an_overload_by_our_own_devices_is_corrected_at_once():
    """B runs on the power A has reserved. A's thermostat switches it on: 29 A, and no other load has risen."""
    h = _House(_dev("A", 8, 1, "on_off"), _dev("B", 8, 2))
    h.idle = {"A"}
    assert h.step(13, 60) == {"A": True, "B": True}
    h.idle = set()
    assert h.step(13, 10) == {"A": True, "B": False}


def test_a_heat_pump_below_its_plan_does_not_push_a_running_device_out():
    """The heat pump keeps room to rise, but a device that runs already may use it: 24.6 A is below the fuse size."""
    hp = _dev("HP", 6.5, 1, "stepless", planned_kw=it_phase_amps_to_power_kw(4.5), live_power_kw=it_phase_amps_to_power_kw(2))
    b = _dev("B", 8, 2, live_power_kw=it_phase_amps_to_power_kw(8))
    al = PowerDistributor().distribute([hp, b], 50.0, dict.fromkeys(("L1", "L2", "L3"), FUSE), {"L1": 24.6, "L2": 24.6, "L3": 0.0})
    assert al["HP"].allowed_kw > 0 and al["B"].allowed_kw > 0


def test_the_charger_holds_its_current_while_an_overload_is_tolerated():
    dist, ph = PowerDistributor(), {"L1": 27.0, "L2": 27.0, "L3": 0.0}
    ev = _dev("EV", 12, 1, "ev", live_power_kw=it_phase_amps_to_power_kw(12))
    b = _dev("B", 8, 2, live_power_kw=it_phase_amps_to_power_kw(8))

    def run(state, limit):
        lim = {"L1": limit, "L2": limit, "L3": FUSE}
        al = dist.distribute([ev, b], 50.0, lim, ph, oa_state={"L1": state, "L2": state, "L3": "ok"}, rated_a=dict.fromkeys(ph, FUSE))
        hold = 12 if dist.tolerates(("L1", "L2")) else 0
        amps = dist.compute_ev_feedforward_amps(12, ev["live_power_kw"], PhasePair.L1_L2, ph, lim, 50.0, 0.0, ramp=False, hold_a=hold)
        return al["EV"].allowed_kw > 0, al["B"].allowed_kw > 0, amps
    assert run(STATE_ACCEPTING, 27.0) == (True, True, 12)
    assert run(STATE_LIMITING, 25.0)[2] == 9                        # 25 − 15 A house − 1 A margin
    assert dist.compute_ev_feedforward_amps(12, 2.76, PhasePair.L1_L2, ph, ph, 1.5, 0.0, ramp=False, hold_a=12) == 6   # hour budget


def test_the_control_loop_tells_the_distributor_about_the_overload(coordinator, monkeypatch):  # noqa: F811
    import custom_components.power_controller.coordinator as cmod
    c = coordinator
    _quiet(c)
    c.hass.services = type("Sv", (), {"has_service": lambda *a: False})()
    monkeypatch.setattr(cmod.dt_util, "now", lambda: CNOW)
    monkeypatch.setattr(cmod.dt_util, "utcnow", lambda: CNOW)
    c._started_at = CNOW - timedelta(hours=2)
    grid, old_get = _State(3.0), c.hass.states.get
    grid.last_updated = CNOW
    c.hub_entry.data["active_power_sensor"] = "sensor.grid"
    c.hass.states = type("S", (), {"get": staticmethod(lambda e: grid if e == "sensor.grid" else old_get(e))})()
    seen, real = {}, c.distributor.distribute
    monkeypatch.setattr(c.distributor, "distribute", lambda *a, **k: seen.update(k) or real(*a, **k))
    asyncio.run(c._async_update_data())
    assert seen["rated_a"] == c.limiters.effective_phase_limits_a() and set(seen["rated_a"]) == {"L1", "L2", "L3"}
    assert seen["oa_state"] == {ph: c.limiters.oa.state(ph) for ph in ("L1", "L2", "L3")}


@pytest.mark.parametrize("state, hold", [(STATE_ACCEPTING, 10), (STATE_LIMITING, 0)])
def test_the_charger_holds_its_current_in_the_control_loop(coordinator, monkeypatch, state, hold):  # noqa: F811
    c, seen = coordinator, {}
    _quiet(c)
    d = c.device_cfg("EV")
    pair = phase_pair_conductors(c.device_phase_pair(d))
    c.phase_currents = {ph: 27.0 if ph in pair else 3.0 for ph in ("L1", "L2", "L3")}
    monkeypatch.setattr(c, "get_device_live_power_kw", lambda eid: it_phase_amps_to_power_kw(10))
    c._last_ev_target_a["EV"] = 10
    c.allocations["EV"] = DeviceAllocation("EV", it_phase_amps_to_power_kw(16), 16.0, DistStatus.PRIORITIZED)
    c.distributor._oa_state = dict.fromkeys(pair, state)
    real = c.distributor.compute_ev_feedforward_amps
    monkeypatch.setattr(c.distributor, "compute_ev_feedforward_amps",
                        lambda **k: seen.update(k, result=real(**k)) or seen["result"])
    asyncio.run(c._actuate_ev_charger(CNOW, "EV", d, dict.fromkeys(c.phase_currents, FUSE), 20.0))
    assert seen["hold_a"] == hold and seen["result"] == (hold or 7)      # 25 − 17 A house − 1 A margin
