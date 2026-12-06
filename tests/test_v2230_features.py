"""2.23.0: pause check, "back to normal" notifications."""
from datetime import datetime, time, timedelta, timezone

from custom_components.power_controller.actuation import ev_pause_ignored
from custom_components.power_controller.notifier import Notifier, NotifySettings

T = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)


def test_pause_ignored_by_power_then_current_then_status():
    assert ev_pause_ignored(0, 7.2, None, False)               # power decides
    assert not ev_pause_ignored(0, 0.3, 16.0, True)            # power low: paused, whatever the rest says
    assert ev_pause_ignored(0, None, 10.0, False)              # no power sensor: current
    assert not ev_pause_ignored(0, None, 0.5, True)
    assert ev_pause_ignored(0, None, None, True)               # neither: status Charging
    assert not ev_pause_ignored(16, 7.2, 16.0, True)           # not a pause


def test_back_to_normal_after_safe_modes():
    n = Notifier(settings=NotifySettings(receivers=[{"service": "notify.a", "errors_only": True}]))
    assert len(n.evaluate({"safe_mode": {"message": "x"}, "hw_safe_mode:HW": {"message": "y"}}, T)) == 2
    out = n.evaluate({"hw_safe_mode:HW": {"message": "y"}}, T + timedelta(minutes=5))
    assert [(m["key"], m["resolved"], m["category"]) for m in out] == [("safe_mode", True, "resolved")]
    assert "back to normal" in out[0]["title"]
    out = n.evaluate({}, T + timedelta(minutes=6))
    assert [m["key"] for m in out] == ["hw_safe_mode:HW"]
    # same receivers (errors only gets it), same tag as the alarm (replaces it), no high priority, no buttons
    calls = n.service_calls(out[0])
    assert len(calls) == 1
    data = calls[0][2]["data"]
    assert data["tag"] == "power_controller_hw_safe_mode_HW" and "priority" not in data
    assert data["icon_url"].endswith("notify_resolved.png") and data["actions"] == []
    assert n.log[-1]["resolved"]
    assert n.evaluate({}, T + timedelta(minutes=7)) == []      # only once


def test_no_back_to_normal_without_alarm_or_when_ignored():
    n = Notifier(settings=NotifySettings(service="notify.a"))
    n.snooze_today("safe_mode", T)
    n.evaluate({"safe_mode": {"message": "x"}}, T)             # snoozed: never sent
    assert n.evaluate({}, T + timedelta(minutes=1)) == []
    n.evaluate({"ev_unmet:EV": {"message": "x"}}, T)           # no recovery text for this kind
    assert n.evaluate({}, T + timedelta(minutes=2)) == []
    # a warning that clears in quiet hours: no message at night
    q = Notifier(settings=NotifySettings(service="notify.a", quiet_start=time(23), quiet_end=time(7)))
    q.evaluate({"hw_sensor_dead:HW": {"message": "x"}}, T)
    assert q.evaluate({}, T.replace(hour=23, minute=30)) == []
