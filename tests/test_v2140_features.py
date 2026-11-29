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
