"""2.30.3: the overload settings are explained – manual, help texts and form say the same; the old departure
no longer keeps the house out of town after the arrival."""
import asyncio
import json
import re
from datetime import timedelta
from pathlib import Path

import pytest

from custom_components.power_controller.const import GridMode
from custom_components.power_controller.overload import OAParams
from test_coordinator_card_contract import NOW as CNOW, coordinator  # noqa: F401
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
