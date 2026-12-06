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


# ---------------------------------------------------------------- corrected daily peaks (top-3)
def test_peak_correction_survives_the_statistics_rebuild():
    from custom_components.power_controller.energy_meter import rebuild_month
    from custom_components.power_controller.price_engine import EnergyPriceEngine
    now = datetime(2026, 12, 6, 12, 20, tzinfo=timezone.utc)
    ms = now.replace(day=1, hour=0, minute=0)
    peaks = {1: 4.6, 2: 4.2, 3: 3.9, 4: 4.0, 5: 4.77}          # the 5th: meter outage, wrong hour
    rows = []
    t = ms
    while t < now.replace(minute=0):
        rows.append((t, peaks.get(t.day, 2.0) if t.hour == 17 else 1.0))
        t += timedelta(hours=1)
    e = EnergyPriceEngine()
    rebuild_month(e, rows, lambda ts, kwh: 1.0, now)
    assert round(e.monthly_max_kw, 3) == round((4.77 + 4.6 + 4.2) / 3, 3)
    e.set_peak_override("2026-12-05", 4.13, "2026-12")             # the grid operator's value
    assert round(e.monthly_max_kw, 3) == round((4.6 + 4.2 + 4.13) / 3, 3)
    rebuild_month(e, rows, lambda ts, kwh: 1.0, now)               # hourly rebuild: correction kept
    assert e.daily_peaks["2026-12-05"] == 4.13 and e.measured_peaks["2026-12-05"] == 4.77
    tbl = e.peaks_table()
    row = next(r for r in tbl["days"] if r["day"] == "2026-12-05")
    assert row == {"day": "2026-12-05", "kwh": 4.13, "measured_kwh": 4.77, "override_kwh": 4.13, "top3": True}
    assert sum(r["top3"] for r in tbl["days"]) == 3
    e.set_peak_override("2026-12-05", None, "2026-12")             # back to the measurement
    assert e.daily_peaks["2026-12-05"] == 4.77 and not e.peak_overrides
    e.set_peak_override("2026-12-05", 4.13, "2026-12")
    e.apply_peak_overrides("2027-01")                              # a new month: corrections dropped
    assert e.peak_overrides == {}


# ---------------------------------------------------------------- outdoor openings and inner doors
def test_inner_doors_parse_and_validate():
    import pytest
    from custom_components.power_controller import zone_doors as zd
    zones = {"living", "bed", "hall"}
    ok = zd.parse_doors([{"sensor": "binary_sensor.bed_door", "zones": ["bed", "hall"]}], zones)
    assert ok == [{"sensor": "binary_sensor.bed_door", "zones": ["bed", "hall"]}]
    for bad in ([{"sensor": "binary_sensor.x", "zones": ["bed", "bed"]}],          # same zone twice
                [{"sensor": "sensor.x", "zones": ["bed", "hall"]}],                  # not a binary sensor
                [{"sensor": "binary_sensor.x", "zones": ["bed", "attic"]}],          # unknown zone
                [{"sensor": "binary_sensor.x", "zones": ["bed", "hall"]}] * 2):       # listed twice
        with pytest.raises(ValueError):
            zd.parse_doors(bad, zones)
    assert zd.parse_doors([{"sensor": "binary_sensor.x", "zones": ["bed"]}]) == []   # restore: skip bad ones
    # a door listed as a zone's window sensor too: it is an inner door, not an outdoor opening
    assert zd.outer_sensors(["binary_sensor.win", "binary_sensor.bed_door"], ok) == ["binary_sensor.win"]
    assert zd.zone_doors("hall", ok) == [("binary_sensor.bed_door", "bed")]


def test_learning_block_and_window_hold():
    from custom_components.power_controller import zone_doors as zd
    assert zd.learning_block(["Window"], [], 21.0) == "Window open"
    assert zd.learning_block([], [("Bedroom door", "Hall", 20.4)], 21.0) is None          # 0.6 °C: learn on
    assert "2.5 °C" in zd.learning_block([], [("Bedroom door", "Hall", 18.5)], 21.0)
    assert "unknown" in zd.learning_block([], [("Bedroom door", "Hall", None)], 21.0)
    assert zd.window_hold([299.0], 300.0) is False and zd.window_hold([10.0, 301.0], 300.0) is True
    assert zd.window_hold([9999.0], 0.0) is False                                          # 0 = off


def test_catch_up_hour_after_a_short_meter_outage_is_spread():
    """Owner's case: the meter offline ~2 h on 5 Dec evening; the first hour after it held the whole
    outage (≈5.4 kWh) – below the fuse limit, so it became a false peak (allowance 5.42, top-3 4.52
    instead of the grid operator's 4.31)."""
    import pytest
    from custom_components.power_controller.energy_meter import clean_hours, rebuild_month
    from custom_components.power_controller.price_engine import EnergyPriceEngine
    now = datetime(2026, 12, 6, 11, 20, tzinfo=timezone.utc)
    ms = now.replace(day=1, hour=0, minute=0)

    def month(missing=(), zero=(), lump=None):
        rows, t = [], ms
        while t < now.replace(minute=0):
            if t in zero:
                rows.append((t, 0.0))
            elif t not in missing:
                rows.append((t, (lump or {}).get(t, 1.8)))
            t += timedelta(hours=1)
        return rows
    gap = [datetime(2026, 12, 5, 22, tzinfo=timezone.utc), datetime(2026, 12, 5, 23, tzinfo=timezone.utc)]
    after = datetime(2026, 12, 6, 0, tzinfo=timezone.utc)
    for kind in ("missing", "zero"):                     # no rows, or rows without change
        rows = month(missing=gap if kind == "missing" else (), zero=gap if kind == "zero" else (), lump={after: 5.4})
        out, rep = clean_hours(rows, ms, now.replace(minute=0), 14.0)
        d = {ts: k for ts, k, _ in out}
        assert d[after] == pytest.approx(1.8) and d[gap[0]] == pytest.approx(1.8), kind
        assert rep["spread_from"] == [after.isoformat()] and rep["spread_hours"] == 2
        e = EnergyPriceEngine()
        rebuild_month(e, rows, lambda ts, kwh: 1.0, now, 14.0)
        assert e.daily_peaks["2026-12-06"] == pytest.approx(1.8)              # no false 5.4 peak
        assert e.monthly_energy_kwh == pytest.approx(sum(k for _, k in rows))  # energy kept
    # a meter added mid-month: its first hour is real, not spread back to the 1st
    late = [(ts, k) for ts, k in month() if ts >= datetime(2026, 12, 3, tzinfo=timezone.utc)]
    out, rep = clean_hours(late, ms, now.replace(minute=0), 14.0)
    assert rep["spread_from"] == [] and out[0] == (datetime(2026, 12, 3, tzinfo=timezone.utc), 1.8, True)


def test_grid_operator_values_win_up_to_their_last_hour():
    """Elvia-style operator statistics: the bill's values. Up to the operator's last published hour
    they replace the meter; after it the meter (cleaned) fills in; differences are reported."""
    import pytest
    from custom_components.power_controller.energy_meter import clean_hours, rebuild_month
    from custom_components.power_controller.price_engine import EnergyPriceEngine
    now = datetime(2026, 12, 6, 11, 20, tzinfo=timezone.utc)
    ms = now.replace(day=1, hour=0, minute=0)
    meter, t = [], ms
    while t < now.replace(minute=0):
        meter.append((t, 2.0))
        t += timedelta(hours=1)
    bad = datetime(2026, 12, 5, 22, tzinfo=timezone.utc)
    meter = [(ts, 0.0 if ts == bad else (6.0 if ts == bad + timedelta(hours=1) else k)) for ts, k in meter]
    until = datetime(2026, 12, 5, 23, tzinfo=timezone.utc)            # published up to 5 Dec 23:00
    op = {ts: 2.1 for ts, _ in meter if ts <= until}
    out, rep = clean_hours(meter, ms, now.replace(minute=0), 14.0, operator=op)
    d = {ts: k for ts, k, _ in out}
    assert d[bad] == 2.1 and d[bad + timedelta(hours=1)] == 2.1         # the outage and its catch-up: operator
    assert d[datetime(2026, 12, 6, 5, tzinfo=timezone.utc)] == 2.0       # after the operator: meter
    assert rep["operator_hours"] == len(op) and rep["operator_until"] == until.isoformat()
    assert [x["hour"] for x in rep["operator_diffs"]] == [bad.isoformat(), (bad + timedelta(hours=1)).isoformat()]
    assert len(out) == len(meter)                                        # every hour exactly once
    e = EnergyPriceEngine()
    s = rebuild_month(e, meter, lambda ts, kwh: 1.0, now, 14.0, operator=op)
    assert e.daily_peaks["2026-12-05"] == pytest.approx(2.1) and s["operator_hours"] == len(op)
    # a meter outage after the operator's last hour is still spread
    late_bad = datetime(2026, 12, 6, 3, tzinfo=timezone.utc)
    meter2 = [(ts, 0.0 if ts == late_bad else (4.0 if ts == late_bad + timedelta(hours=1) else k)) for ts, k in meter]
    out2, rep2 = clean_hours(meter2, ms, now.replace(minute=0), 14.0, operator=op)
    assert {ts: k for ts, k, _ in out2}[late_bad + timedelta(hours=1)] == pytest.approx(2.0)
