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


# ---------------------------------------------------------------- #8 price lists with valid-from dates
from datetime import date  # noqa: E402

from custom_components.power_controller.grid_tariff import (  # noqa: E402
    GridTariffSchedule, add_period, add_version, delete_period, delete_version, edit_version, move_period,
    preset, version_status, version_valid_to)


def test_price_list_for_next_year_entered_in_advance():
    sched = GridTariffSchedule([preset("day_night", "2026-01-01")])
    cur = sched.versions[0]
    today = date(2026, 11, 29)
    new_id, err = add_version(sched, cur.id, "Grid tariff 2027", "2027-01-01")
    assert err == [] and new_id
    new = sched.get(new_id)
    assert [p.name for p in new.periods] == [p.name for p in cur.periods]
    assert {p.id for p in new.periods}.isdisjoint({p.id for p in cur.periods})   # own entities later
    assert version_status(sched, cur, today) == "in_use" and version_status(sched, new, today) == "upcoming"
    assert version_valid_to(sched, cur) == "2026-12-31" and version_valid_to(sched, new) is None
    assert sched.version_for(date(2027, 1, 1)).id == new_id                       # takes over by itself
    assert add_version(sched, cur.id, "x", "2027-01-01")[1] == ["duplicate_date"]
    assert edit_version(sched, new_id, {"default_price": 0.31, "capacity_steps": [
        {"upper_kw": 5, "monthly_nok": 300}, {"upper_kw": 0, "monthly_nok": 900}, {"upper_kw": 2, "monthly_nok": 150}]}) == []
    assert new.default_price == 0.31 and new.step_uppers() == [2.0, 5.0]
    assert [s.upper_kw for s in new.capacity_steps] == [2.0, 5.0, 0.0]          # "and above" last
    assert edit_version(sched, new_id, {"capacity_steps": [{"upper_kw": 5, "monthly_nok": 1}, {"upper_kw": 5, "monthly_nok": 2}]}) == ["duplicate_steps"]
    assert edit_version(sched, new_id, {"valid_from": "2026-01-01"}) == ["duplicate_date"]
    assert edit_version(sched, new_id, {"valid_from": "1.1.2027"}) == ["invalid_date"]
    assert new.default_price == 0.31                                             # nothing changed on error
    # the list in use and the only list cannot be deleted
    assert delete_version(sched, cur.id, today) == ["in_use"]
    assert delete_version(sched, new_id, today) == [] and len(sched.versions) == 1
    assert delete_version(sched, cur.id, today) == ["last_version"]


def test_periods_add_delete_and_order():
    sched = GridTariffSchedule([preset("day_night", "2026-01-01")])
    v = sched.versions[0]
    n = len(v.periods)
    pid, err = add_period(sched, v.id)
    assert err == [] and len(v.periods) == n + 1 and v.periods[-1].id == pid
    assert v.periods[-1].price == v.default_price
    assert move_period(sched, v.id, pid, -1) == [] and v.periods[-2].id == pid
    assert move_period(sched, v.id, v.periods[0].id, -1) == []                  # top stays top
    assert delete_period(sched, v.id, pid) == [] and len(v.periods) == n
    assert delete_period(sched, v.id, pid) == ["unknown_period"]


# ---------------------------------------------------------------- #9 no hard-coded operator / year
def test_default_price_list_is_neutral_and_this_year():
    from custom_components.power_controller.grid_tariff import DEFAULT_PRESET, PRESETS
    v = GridTariffSchedule.from_list(None).versions[0]
    assert "BKK" not in v.name and "BKK" not in PRESETS[DEFAULT_PRESET]
    assert v.valid_from == date.today().replace(month=1, day=1).isoformat()
    assert preset("bkk_2026").name == v.name        # old key still accepted


# ---------------------------------------------------------------- #11 notification icons
def test_notifications_carry_icon_and_colour_by_category():
    from custom_components.power_controller.notifier import EVENTS, EVENT_STYLE, event_style
    assert set(EVENTS) <= set(EVENT_STYLE)                      # every event has a style
    n = Notifier(NotifySettings(service="notify.phone"))
    msg = n.evaluate({"hw_safe_mode:HW": {"message": "m"}}, ts(26, 12))[0]
    assert msg["category"] == "alarm" and msg["icon"] == "mdi:water-boiler-alert"
    _, _, data = n.service_call(msg)
    assert data["data"]["notification_icon"] == "mdi:water-boiler-alert" and data["data"]["color"].startswith("#")
    assert data["data"]["icon_url"] == "/power_controller_frontend/img/notify_alarm.png"   # large icon (Android)
    import pathlib
    from custom_components.power_controller.notifier import CATEGORY_STYLE
    www = pathlib.Path(__file__).parents[1] / "custom_components/power_controller/www/img"
    assert all((www / f"notify_{c}.png").exists() for c in CATEGORY_STYLE)
    assert event_style("step_pending")["category"] == "decision"
    assert event_style("unknown_kind", "error")["category"] == "error"


# ---------------------------------------------------------------- #15 washing temperature
def test_washer_program_register_per_temperature():
    from custom_components.power_controller.appliance_model import (
        ApplianceModel, detect_roles, pretty_temperature, program_key)
    assert pretty_temperature("LaundryCare.Washer.EnumType.Temperature.GC40") == "40 °C"
    assert pretty_temperature("60") == "60 °C" and pretty_temperature("Cold") == "Cold"
    assert pretty_temperature("unavailable") is None
    cotton = "LaundryCare.Washer.Program.Cotton"
    k40, k60 = program_key(cotton, "LaundryCare.Washer.EnumType.Temperature.GC40"), program_key(cotton, "GC60")
    assert k40 != k60 and program_key(cotton, None) == cotton
    m = ApplianceModel(device_id="wm", default_kwh=1.0, default_duration_h=2.0)
    assert m.label(k40) == "Cotton 40 °C"
    m.set_manual(cotton, 0.9, 2.5)                     # learned before 2.14.0 without temperature
    assert m.stats(k60).kwh == pytest.approx(0.9)      # falls back to the program as a whole
    m.set_manual(k60, 1.6, 2.8)
    assert m.stats(k60).kwh == pytest.approx(1.6) and m.stats(k40).kwh == pytest.approx(0.9)
    m.set_name(cotton, "Bomull")
    assert m.label(k40) == "Bomull 40 °C"
    roles = detect_roles([("select.washer_laundrycare_washer_option_temperature", "Temperature"),
                          ("sensor.washer_operation_state", "Operation state"),
                          ("select.washer_active_program", "Active program")])
    assert roles["temperature"] == "select.washer_laundrycare_washer_option_temperature"


# ---------------------------------------------------------------- #16 status text
def test_status_text_tells_what_the_household_notices():
    from custom_components.power_controller.status_text import build_status, fmt_duration, summarize
    now = datetime(2026, 11, 29, 4, 30, tzinfo=timezone.utc)
    assert fmt_duration(0.04) == "2 min" and fmt_duration(2 + 10 / 60) == "2 h 10 min" and fmt_duration(1) == "1 h"
    assert summarize(build_status({"mode": "Home"}, now)) == "All normal."
    lines = build_status({
        "mode": "Home", "step_pending_kw": 10.0,
        "evs": [{"name": "Elbil", "plugged": True, "charging": True, "kw": 7.2,
                 "finish": now + timedelta(hours=2, minutes=10), "target_reached": True}],
        "appliances": [{"name": "Vaskemaskin", "state_class": "running", "program": "Cotton 40 °C",
                        "finish_at": now + timedelta(minutes=65)},
                       {"name": "Oppvask", "state_class": "delayed", "program": "Eco 50",
                        "start_at": now + timedelta(days=1, hours=-2)},
                       {"name": "Ovn", "state_class": "idle"}],
        "simple": [{"name": "Kaffetrakter", "running": True, "remaining_min": 3}],
    }, now)
    texts = [x["text"] for x in lines]
    assert texts[0].startswith("Capacity step: your approval")          # decisions before the rest
    assert "Elbil is charging at 7.2 kW, done in 2 h 10 min (at 06:40)." in texts
    assert "Vaskemaskin is running (Cotton 40 °C) – done in 1 h 5 min (at 05:35)." in texts
    assert "Oppvask starts at Mon 02:30 (Eco 50)." in texts
    assert not any("Ovn" in t for t in texts)                            # idle: nothing to tell
    assert "Kaffetrakter is on (about 3 min left)." in texts
    state = summarize(lines)
    assert len(state) <= 255 and state.endswith(".")
    waiting = build_status({"evs": [{"name": "Elbil", "plugged": True, "charging": False,
                                     "next_start": now.replace(hour=23, minute=0), "finish": now + timedelta(hours=24),
                                     "target_reached": False}]}, now)
    assert waiting[0]["text"] == ("Elbil is plugged in – charging starts at 23:00, done at Mon 04:30"
                                  " – the target will not be reached in time.")
    alarm = build_status({"safe_mode": True, "hotwater": [{"name": "VVB", "safe_mode": True}]}, now)
    assert [x["level"] for x in alarm] == ["alarm", "alarm"]


# ---------------------------------------------------------------- #17 own schedules
def test_own_schedule_blocks_mask_and_summary():
    from custom_components.power_controller.schedules import Schedule, ScheduleStore, normalize_blocks
    assert normalize_blocks([[360, 480], [420, 540], [1320, 1440]]) == [[360, 540], [1320, 1440]]
    assert normalize_blocks([[480, 360]]) is None and normalize_blocks([[0, 1500]]) is None
    store = ScheduleStore()
    wd = [[390, 480], [960, 1320]]                       # 06:30–08:00, 16:00–22:00
    sid, err = store.save({"name": "Stue", "days": {k: wd for k in ("mon", "tue", "wed", "thu", "fri")}
                           | {"sat": [[480, 1380]], "sun": [[480, 1380]]}})
    assert err == [] and sid
    s = store.schedules[sid]
    assert s.summary() == "Mon–Fri 06:30–08:00, 16:00–22:00 · Sat–Sun 08:00–23:00"
    mon = datetime(2026, 11, 30, 0, 0, tzinfo=timezone.utc)   # a Monday
    m = s.mask(mon, 48)
    assert m[6] and m[7] and not m[8] and m[16] and m[21] and not m[22]    # 06:30 -> the 06 hour is on
    assert store.save({"name": "", "days": {}})[1] == ["empty_name"]
    assert store.save({"id": "nope", "name": "x"})[1] == ["unknown_schedule"]
    assert store.assign("HP", sid) == [] and store.for_device("HP") is s
    again = ScheduleStore.from_dict(store.to_dict())
    assert again.for_device("HP").summary() == s.summary()
    assert store.delete(sid) == [] and store.for_device("HP") is None      # assignment removed too
    late = Schedule(name="x", days={"mon": [[1410, 1440]], "tue": [[0, 30]]})
    assert late.covers(datetime(2026, 11, 30, 23, 30, tzinfo=timezone.utc), 60)
