"""2.15.0: second round of the owner's operating experience."""
from datetime import datetime, timezone

from custom_components.power_controller.appliance_model import pretty_state
from custom_components.power_controller.const import TARIFF_BUFFER_KWH
from custom_components.power_controller.price_engine import EnergyPriceEngine


def test_accepted_step_is_not_planned_into_the_next_month():
    e = EnergyPriceEngine()
    e.set_selected_tariff_kw(5.0)
    e.approved_tariff_kw = 10.0
    e._apply_active_step()
    start = datetime(2026, 11, 30, 20, 0, tzinfo=timezone.utc)
    caps = e.hourly_cap_series_72h(start, 72)
    # hour index of 1 December 00:00 is 4; from there the selected step applies
    assert caps[4] == 5.0 - TARIFF_BUFFER_KWH and caps[40] == 5.0 - TARIFF_BUFFER_KWH
    assert caps[3] >= 5.0 - TARIFF_BUFFER_KWH               # still November


def test_appliance_state_is_friendly():
    assert pretty_state("BSH.Common.EnumType.OperationState.DelayedStart") == "Delayed start"
    assert pretty_state("BSH.Common.EnumType.OperationState.Finished") == "Finished"
    assert pretty_state("Pause") == "Pause"
    assert pretty_state(None) is None and pretty_state("unknown") is None


def test_warmup_margin_learns_from_cold_starts():
    from custom_components.power_controller.occupancy import update_warmup_margin
    assert update_warmup_margin(0, 1.2) == 30          # 1.2 °C short -> 2 steps (max per start)
    assert update_warmup_margin(30, 0.4) == 45
    assert update_warmup_margin(110, 2.0) == 120       # capped at 2 h
    assert update_warmup_margin(30, 0.2) == 30         # close enough: unchanged
    assert update_warmup_margin(30, -0.5) == 25        # warm in time: a little later again
    assert update_warmup_margin(0, 0.0) == 0


# ---------------------------------------------------------------- house schedule
from datetime import date, timedelta  # noqa: E402

from custom_components.power_controller.occupancy import (  # noqa: E402
    OCC_SELECT_OPTIONS, OccupancyProfile, valid_house_day)


def _wd(d):
    return d.weekday() < 5 and d != date(2026, 12, 25)          # Christmas Day (Friday) is a holiday


def test_old_times_become_the_house_schedule_unchanged():
    old = OccupancyProfile()
    new = OccupancyProfile()
    assert new.ensure_house_week() and not new.ensure_house_week()
    t = datetime(2026, 12, 7)                                      # a Monday
    for i in range(7 * 48):
        ts = t + timedelta(minutes=30 * i + 15)
        exp = old._legacy_state_at(ts, lambda d: d.weekday() < 5)
        exp = "away_work" if exp == "home_office" else exp
        assert new.state_at(ts, lambda d: d.weekday() < 5) == exp, ts


def test_public_holiday_follows_sunday_and_home_office_any_day():
    p = OccupancyProfile()
    p.ensure_house_week()
    p.house_week["sun"] = "S" * 18 + "H" * 28 + "S" * 2           # Sunday: up 09:00
    p.house_week["fri"] = "S" * 12 + "H" * 3 + "A" * 18 + "H" * 13 + "S" * 2
    xmas = datetime(2026, 12, 25, 8, 0)                            # Friday, public holiday
    assert p.state_at(xmas, _wd) == "sleep"                        # like Sunday, not like a Friday
    assert p.state_at(datetime(2026, 12, 18, 10, 0), _wd) == "away_work"
    p.home_office_weekdays = ["fri", "sat"]
    assert p.state_at(datetime(2026, 12, 18, 10, 0), _wd) == "home_office"
    p.house_week["sat"] = "S" * 16 + "A" * 20 + "H" * 12
    assert p.state_at(datetime(2026, 12, 19, 10, 0), _wd) == "home_office"   # Saturday too
    assert not p.is_home_office(date(2026, 12, 25), False)                 # not on the holiday
    p.set_home_office(date(2026, 12, 25), True)
    assert p.is_home_office(date(2026, 12, 25), False)                     # unless chosen for that date


def test_house_week_validation_and_live_states():
    p = OccupancyProfile()
    p.ensure_house_week()
    assert p.set_house_week({"mon": "X" * 48}) == ["invalid_house_day"]
    assert p.set_house_week({"mon": "h" * 48}) == [] and p.house_week["mon"] == "H" * 48
    assert valid_house_day("H" * 47) is None
    assert "home_office" not in OCC_SELECT_OPTIONS and len(OCC_SELECT_OPTIONS) == 3
    back = OccupancyProfile.from_dict(p.to_dict())
    assert back.house_week == p.house_week


def test_notification_receivers_and_errors_only():
    from custom_components.power_controller.notifier import Notifier, NotifySettings
    n = Notifier(settings=NotifySettings(receivers=[{"service": "notify.mobile_app_a", "errors_only": False},
                                                    {"service": "notify.mobile_app_b", "errors_only": True}]))
    warn = {"key": "x", "level": "warning", "title": "t", "message": "m", "actions": []}
    err = {**warn, "level": "error"}
    assert [c[1] for c in n.service_calls(warn)] == ["mobile_app_a"]
    assert [c[1] for c in n.service_calls(err)] == ["mobile_app_a", "mobile_app_b"]
    assert len(n.service_calls(warn, everyone=True)) == 2               # the test message
    legacy = Notifier(settings=NotifySettings(service="notify.mobile_app_old"))
    assert [c[1] for c in legacy.service_calls(warn)] == ["mobile_app_old"]
    assert Notifier().service_calls(warn) == []                         # nothing hard-coded


def test_heating_plan_matches_setpoint_in_a_slowly_cooling_room():
    """2.15.1: no top-up heat in eco hours of a warm room; warm-up gets the comfort setpoint."""
    from custom_components.power_controller.const import DeviceType, GridMode, PhasePair
    from custom_components.power_controller.planner import EnergyPlanner

    now = datetime(2026, 11, 30, 20, tzinfo=timezone.utc)
    tg = ([30.0] * 4 + [22.0] * 8 + [30.0] * 2 + [22.0] * 6 + [30.0] * 4) * 3
    dev = {"entry_id": "b", "device_type": DeviceType.CLIMATE_HEATING, "zone_id": "z",
           "phase_pair": PhasePair.L1_L2, "nominal_power_kw": 1.0, "plan_priority": 1, "committed": True,
           "alpha": 8.0, "beta": 0.01, "current_temp": 30.0, "target_temps_72h": tg}
    prices = [1.0 + 0.3 * ((h % 24) in range(7, 21)) for h in range(72)]
    p = EnergyPlanner()
    plan = p.optimize_72h(now, GridMode.HOME, prices, [0.0] * 72, [0.3] * 72, 10.0, 63.0, [dev])["b"]
    sp = p.last_result.setpoints["b"]
    for h in range(24):
        if plan[h] > 0.05:
            # heat is only planned where the setpoint can deliver it
            assert sp[h] >= p.last_result.predicted_temps["b"][h] - 0.25
    assert all(plan[h] < 0.05 for h in range(4, 11))       # eco hours: the warm room just cools
    assert plan[11] > 0.05 and sp[11] == 30.0               # warm-up into comfort at the comfort setpoint


def test_presence_settings_map_and_match():
    from custom_components.power_controller.presence import PresenceSettings

    ps = PresenceSettings()
    ps.set_states("mode", "Away", ["away", " Ferie ", "AWAY", ""])
    ps.set_states("occupancy", "away_work", ["away", "at work"])
    ps.set_states("occupancy", "sleep", ["night"])
    assert ps.mapping["mode"]["Away"] == ["away", "Ferie"]                # trimmed, no duplicates
    assert ps.match("  AWAY ") == {"mode": "Away", "occupancy": "away_work"}
    assert ps.match("ferie") == {"mode": "Away"} and ps.match("x") == {} and ps.match("") == {}
    ps.set_states("occupancy", "sleep", ["night", "At Work"])            # a text belongs to one option
    assert ps.mapping["occupancy"]["away_work"] == ["away"]
    import pytest as _pt
    with _pt.raises(ValueError):
        ps.set_states("mode", "home_awake", ["x"])
    for v in ["a", "b", "A", "unknown"]:
        ps.remember(v)
    assert ps.seen == ["A", "b"]
    again = PresenceSettings.from_dict(ps.to_dict())
    assert again.to_dict() == ps.to_dict()
