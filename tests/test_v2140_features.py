"""2.14.0: features from the first 24 h in operation."""
from datetime import datetime, timezone

import pytest

from custom_components.power_controller.energy_meter import rebuild_month
from custom_components.power_controller.notifier import ACTION_ACCEPT_STEP, ACTION_IGNORE, Notifier, NotifySettings
from custom_components.power_controller.price_engine import EnergyPriceEngine


def ts(d, h=18):
    return datetime(2026, 11, d, h, tzinfo=timezone.utc)


# ---------------------------------------------------------------- #1 capacity step needs approval
def _engine_over_5kw():
    e = EnergyPriceEngine()
    e.set_selected_tariff_kw(5.0)
    new = [e.record_hourly_consumption(ts(d), kwh) for d, kwh in [(2, 5.6), (3, 5.4), (4, 5.2)]]
    return e, new


def test_higher_step_is_pending_until_accepted():
    e, new = _engine_over_5kw()
    assert new == [False, False, True]                 # pending only once 3 days exist
    assert e.active_tariff_kw == 5.0 and e.pending_tariff_kw == 10.0
    # a 4th high day does not report the same pending step again
    assert e.record_hourly_consumption(ts(5), 5.5) is False
    # while pending, the house is kept inside the step in use (no cost-neutral extras)
    assert e.hourly_energy_allowance_kwh(ts(26).date()) == pytest.approx(4.85)
    assert e.hourly_cap_series_72h(ts(26, 0))[0] == pytest.approx(4.85)
    assert e.accept_pending_step() is True
    assert e.active_tariff_kw == 10.0 and e.pending_tariff_kw == 0.0
    assert e.accept_pending_step() is False            # nothing left to accept
    # selecting a lower step keeps the accepted one for the month; a new month resets it
    e.set_selected_tariff_kw(5.0)
    assert e.active_tariff_kw == 10.0
    e.reset_monthly_counters()
    assert e.active_tariff_kw == 5.0 and e.approved_tariff_kw == 0.0


def test_selecting_the_higher_step_yourself_clears_pending():
    e, _ = _engine_over_5kw()
    e.set_selected_tariff_kw(10.0)
    assert e.pending_tariff_kw == 0.0 and e.active_tariff_kw == 10.0


def test_statistics_rebuild_keeps_the_accepted_step():
    e, _ = _engine_over_5kw()
    e.accept_pending_step()
    hours = [(ts(d), kwh) for d, kwh in [(2, 5.6), (3, 5.4), (4, 5.2)]]
    rebuild_month(e, hours, lambda *_: 1.0, ts(26, 12))
    assert e.active_tariff_kw == 10.0 and e.pending_tariff_kw == 0.0
    e2, _ = _engine_over_5kw()
    rebuild_month(e2, hours, lambda *_: 1.0, ts(26, 12))  # not accepted: still pending after a rebuild
    assert e2.active_tariff_kw == 5.0 and e2.pending_tariff_kw == 10.0


def test_step_notification_has_accept_and_keep_without_duplicate_ignore():
    n = Notifier(NotifySettings(service="notify.phone"))
    key = "step_pending:2026-11"
    msgs = n.evaluate({key: {"message": "m", "actions": [
        {"action": f"{ACTION_ACCEPT_STEP}|10", "title": "Accept 10 kW step"},
        {"action": f"{ACTION_IGNORE}|{key}", "title": "Keep current step"}]}}, ts(26, 12))
    assert [a["title"] for a in msgs[0]["actions"]] == ["Accept 10 kW step", "Keep current step"]
    assert "approval" in msgs[0]["title"]
    # daily reminder, not hourly
    assert n.evaluate({key: {"message": "m"}}, ts(26, 15)) == []
    assert len(n.evaluate({key: {"message": "m"}}, ts(27, 13))) == 1


# ---------------------------------------------------------------- #5/#6 comfort at wake-up, room types
from datetime import timedelta  # noqa: E402

from custom_components.power_controller.const import DeviceType, GridMode, PhasePair  # noqa: E402
from custom_components.power_controller.occupancy import (  # noqa: E402
    ROOM_AWAKE, ROOM_BEDROOM, ROOM_LIVING, ROOM_SLEEPING, STATE_HOME, STATE_SLEEP,
    apply_room_state, apply_selector, comfort_lead_minutes, room_comfort_mask)
from custom_components.power_controller.planner import EnergyPlanner  # noqa: E402


def test_sleeping_selector_does_not_cancel_the_morning():
    # plan solved 05:59: hour 05 sleeping, hour 06 the house wakes (06:30), selector still "Sleeping"
    hs = [{STATE_SLEEP}, {STATE_SLEEP, STATE_HOME}, {STATE_HOME}]
    assert apply_selector(hs, STATE_SLEEP) == [{STATE_SLEEP}, {STATE_SLEEP, STATE_HOME}, {STATE_HOME}]
    assert room_comfort_mask(apply_selector(hs, STATE_SLEEP), None, ROOM_LIVING) == [False, True, True]
    # going to bed early still lowers the current hours when the schedule does not change
    assert apply_selector([{STATE_HOME}] * 3, STATE_SLEEP) == [{STATE_SLEEP}, {STATE_SLEEP}, {STATE_HOME}]


def test_bedroom_lowered_while_sleeping_and_own_selector():
    hs = [{STATE_SLEEP}, {STATE_SLEEP, STATE_HOME}, {STATE_HOME}, {STATE_HOME}]
    # living room: comfort from the start of the wake-up hour; bedroom: not before everyone is up
    assert room_comfort_mask(hs, None, ROOM_LIVING) == [False, True, True, True]
    assert room_comfort_mask(hs, None, ROOM_BEDROOM) == [False, False, True, True]
    # "sleep" among the comfort states is ignored for bedrooms (lowered while sleeping)
    assert room_comfort_mask(hs, ["home_awake", "sleep"], ROOM_BEDROOM) == [False, False, True, True]
    # someone sleeps longer than the house: the bedroom stays lowered in the current hours
    awake = [{STATE_HOME}] * 3
    assert room_comfort_mask(apply_room_state(awake, ROOM_SLEEPING), None, ROOM_BEDROOM) == [False, False, True]
    # someone is still up while the house sleeps
    assert room_comfort_mask(apply_room_state([{STATE_SLEEP}] * 3, ROOM_AWAKE), None, ROOM_BEDROOM) == [True, True, False]


def test_living_room_start_margin_while_model_learns(base_timestamp):
    assert comfort_lead_minutes("learning") == 60 and comfort_lead_minutes("stable") == 0

    def run(lead):
        dev = {"entry_id": "lr", "device_type": DeviceType.CLIMATE_HEATING, "phase_pair": PhasePair.L1_L2,
               "nominal_power_kw": 2.0, "plan_priority": 3, "committed": True, "alpha": 2.0, "beta": 0.05,
               "current_temp": 18.0, "target_temps_72h": [18.0] * 4 + [21.0] * 68, "comfort_lead_min": lead}
        p = EnergyPlanner()
        # cheap power right before the comfort period -> without margin it heats as late as possible
        p.optimize_72h(now=base_timestamp, mode=GridMode.HOME, prices_72h=[2.0] * 3 + [0.1] + [1.0] * 68,
                       outdoor_temps_72h=[5.0] * 72, baseload_72h=[0.3] * 72, tariff_limit_kw=10.0,
                       phase_limit_a=63.0, devices=[dev])
        return p.last_result.predicted_temps["lr"]
    late, early = run(0), run(60)
    assert late[3] >= 21.0 - 0.05            # comfort reached when the period starts (end of hour 3)
    assert late[2] < 21.0 - 0.3              # ... but not earlier
    assert early[2] >= 21.0 - 0.05           # 60 min margin: warm one hour before
