"""2.27.0: unlikely hour after a meter outage, acknowledged messages."""
from datetime import datetime, timedelta, timezone

import pytest

from custom_components.power_controller.energy_meter import rebuild_month
from custom_components.power_controller.meter_watch import MeterWatch, hour_key
from custom_components.power_controller.notifier import ACK_RESTART_HOLD, ACTION_ACK, Notifier
from custom_components.power_controller.price_engine import EnergyPriceEngine

NOW = datetime(2026, 11, 20, 12, 20, tzinfo=timezone.utc)
MS = NOW.replace(day=1, hour=0, minute=0)
H = timedelta(hours=1)


def _hours(over=None, holes=()):
    out, t = [], MS
    while t < NOW.replace(minute=0):
        if t not in holes:
            out.append((t, (over or {}).get(t, 2.0)))
        t += H
    return out


def _engine():
    e = EnergyPriceEngine()
    e.set_selected_tariff_kw(5.0)
    return e


def _rebuild(e, hours, **kw):
    return rebuild_month(e, hours, lambda ts, b: 1.0, NOW, 14.0, suspect_above=4.8, **kw)


HIGH = [datetime(2026, 11, d, 11, tzinfo=timezone.utc) for d in (5, 6, 7)]


def test_high_hours_after_an_outage_wait_and_do_not_raise_the_step():
    e, over = _engine(), {t: 9.0 for t in HIGH}
    marks = {hour_key(t) for t in HIGH}
    s = _rebuild(e, _hours(over), outage=marks)
    assert [(x["hour"], x["decision"]) for x in s["hour_checks"]] == [(t.isoformat(), None) for t in HIGH]
    assert e.pending_tariff_kw == 0.0 and e.monthly_max_kw == pytest.approx(2.0)
    assert e.monthly_energy_kwh == pytest.approx(len(_hours()) * 2.0 + 21.0)      # the energy counts
    # confirmed: now the peaks point to a higher step
    ok = {t.isoformat(): {"decision": "confirmed", "kwh": 9.0} for t in HIGH}
    _rebuild(e, _hours(over), outage=marks, decisions=ok)
    assert e.monthly_max_kw == pytest.approx(9.0) and e.pending_tariff_kw == 10.0
    # wrong: stays out, also when a higher step is in use
    bad = {t.isoformat(): {"decision": "rejected", "kwh": 9.0} for t in HIGH}
    e.set_selected_tariff_kw(10.0)
    rebuild_month(e, _hours(over), lambda ts, b: 1.0, NOW, 14.0, suspect_above=9.8, outage=marks, decisions=bad)
    assert e.monthly_max_kw == pytest.approx(2.0)


def test_ordinary_high_hours_and_low_hours_after_an_outage_are_not_questioned():
    e = _engine()
    s = _rebuild(e, _hours({t: 9.0 for t in HIGH}))
    assert s["hour_checks"] == [] and e.pending_tariff_kw == 10.0
    s = _rebuild(e, _hours({HIGH[0]: 4.7}), outage={hour_key(HIGH[0])})
    assert s["hour_checks"] == [] and e.daily_peaks["2026-11-05"] == pytest.approx(4.7)


def test_missing_hour_before_marks_the_spread_hours():
    e, t = _engine(), HIGH[0]
    s = _rebuild(e, _hours({t: 11.0}, holes={t - H}))                    # 5.5 kWh in each of the two
    assert [x["kwh"] for x in s["hour_checks"]] == [5.5, 5.5]
    assert e.daily_peaks["2026-11-05"] == pytest.approx(2.0)


def test_catch_up_is_found_although_own_measurement_fills_the_gap():
    e, t = _engine(), HIGH[0]
    s = _rebuild(e, _hours({t: 9.0}, holes={t - H}), trusted={t - H: 3.0, t: 3.5})
    assert s["hour_checks"] == [{"hour": t.isoformat(), "kwh": 9.0, "decision": None, "own_kwh": 3.5}]
    assert e.daily_peaks["2026-11-05"] == pytest.approx(3.0)


def test_uncertain_own_hour_and_operator_values():
    e, t = _engine(), NOW.replace(minute=0) - H
    own = {"trusted": {t: 7.0}, "own_uncertain": {hour_key(t)}}
    s = _rebuild(e, _hours(holes={t}), **own)
    assert [x["hour"] for x in s["hour_checks"]] == [t.isoformat()]
    s = _rebuild(e, _hours(holes={t}), trusted={t: 7.0})                 # measured without an outage
    assert s["hour_checks"] == [] and e.daily_peaks["2026-11-20"] == pytest.approx(7.0)
    s = _rebuild(e, _hours(holes={t}), operator={t: 7.0}, **own)         # the operator's value is the answer
    assert s["hour_checks"] == [] and e.daily_peaks["2026-11-20"] == pytest.approx(7.0)


def test_an_answer_is_for_the_value_that_was_shown():
    e, t = _engine(), HIGH[0]
    ans = {t.isoformat(): {"decision": "confirmed", "kwh": 6.0}}
    s = _rebuild(e, _hours({t: 9.0}), outage={hour_key(t)}, decisions=ans)
    assert s["hour_checks"][0]["decision"] is None
    s = _rebuild(e, _hours({t: 6.1}), outage={hour_key(t)}, decisions=ans)
    assert s["hour_checks"][0]["decision"] == "confirmed" and e.daily_peaks["2026-11-05"] == pytest.approx(6.1)


def test_meter_watch_marks_partial_hours_until_a_new_value():
    t0 = datetime(2026, 11, 5, 10, 20, tzinfo=timezone.utc)
    w = MeterWatch(cumulative=True)
    w.update(t0, 100.0)
    w.update(t0 + timedelta(minutes=3), 100.1)                           # a normal restart
    assert not w.hours
    t0 += timedelta(minutes=3)
    w.update(t0 + timedelta(minutes=30), None)
    assert w.affects(t0, t0 + timedelta(minutes=30)) and not w.affects(t0 - H, t0 + timedelta(minutes=30))
    w = _roundtrip(w)
    w.update(t0 + timedelta(minutes=80), 100.1)                          # back with the old value (11:43)
    w.update(t0 + timedelta(minutes=100), 106.0)                         # the lump (12:03)
    w.update(t0 + timedelta(minutes=170), 108.0)                         # reported all the time in between:
    base = t0.replace(minute=0)
    assert {hour_key(base + i * H) for i in range(3)} <= w.hours


def _roundtrip(w):
    x = MeterWatch(cumulative=w.cumulative)
    x.restore(w.to_dict())
    return x


KEY = "device_dead:X"


def _run(n, now, on=True, key=KEY):
    return [m for m in n.evaluate({key: {"message": "dead"}} if on else {}, now)]


def test_acknowledged_message_is_quiet_until_the_fault_has_been_gone():
    n, t = Notifier(), NOW
    first = _run(n, t)[0]
    assert [a["title"] for a in first["actions"]] == ["Acknowledge", "Ignore today"]
    assert first["actions"][0]["action"] == f"{ACTION_ACK}|{KEY}"
    assert _run(n, t + 1.1 * H)                                          # without: repeated
    assert n.acknowledge(KEY, t + 1.2 * H)
    for d in range(1, 6):
        assert _run(n, t + timedelta(days=d)) == []
    t += timedelta(days=6)
    assert [m["resolved"] for m in _run(n, t, on=False)] == [True]        # back to normal
    assert not n.acknowledge(KEY, t)                                      # an old message on the phone
    assert len(_run(n, t + timedelta(minutes=1))) == 1                    # a new fault


def test_acknowledgement_survives_a_restart():
    n = Notifier()
    _run(n, NOW)
    n.acknowledge(KEY, NOW)
    m = Notifier()
    m.restore(n.to_dict())
    assert _run(m, NOW + H, on=False) == []                               # not detected yet after the restart
    assert _run(m, NOW + 2 * H) == [] and KEY in m.acked
    _run(m, NOW + 3 * H, on=False)
    assert KEY not in m.acked
    m.restore(n.to_dict())                                                # healthy after the restart
    _run(m, NOW + H, on=False)
    _run(m, NOW + H + ACK_RESTART_HOLD, on=False)
    assert KEY not in m.acked and len(_run(m, NOW + 6 * H)) == 1


def test_decisions_cannot_be_acknowledged_and_safe_mode_is_no_recovery():
    n = Notifier()
    n.evaluate({"step_pending:2026-11": {"message": "x"}}, NOW)
    assert not n.acknowledge("step_pending:2026-11", NOW)
    n = Notifier()
    _run(n, NOW, key="hw_sensor_dead:T")
    out = _run(n, NOW + 2 * H, key="hw_safe_mode:T")
    assert [m["key"] for m in out] == ["hw_safe_mode:T"]                  # no false "sensor back"
