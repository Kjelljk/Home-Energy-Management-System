"""2.25.0: large live attributes are kept out of the recorder database."""
import ast
from pathlib import Path

SENSOR = Path(__file__).resolve().parents[1] / "custom_components" / "power_controller" / "sensor.py"

BIG = {"DevicePlanSensor", "HubTotalPlanSensor", "HubEnergyPriceSensor", "HubGridTariffSensor",
       "HubShadowBenefitSensor", "HubOccupancySensor", "HubStatusTextSensor"}


def _unrecorded(cls: ast.ClassDef) -> str | None:
    for node in cls.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "_unrecorded_attributes" for t in node.targets):
            return ast.unparse(node.value)
    return None


def test_sensors_with_large_attributes_are_not_recorded():
    tree = ast.parse(SENSOR.read_text())
    classes = {n.name: n for n in tree.body if isinstance(n, ast.ClassDef)}
    assert BIG <= set(classes)
    for name in BIG:
        assert _unrecorded(classes[name]) == "frozenset({MATCH_ALL})", name
    # the per-device power / current sensors carry no attributes and keep normal recording
    assert _unrecorded(classes["DevicePowerSensor"]) is None


# ---------------------------------------------------------------- booking calendar
from datetime import date, datetime, timedelta, timezone  # noqa: E402

from custom_components.power_controller import booking  # noqa: E402
from custom_components.power_controller import pipe_heating as ph  # noqa: E402

TZ = timezone.utc
T0 = datetime(2026, 12, 4, 8, 0, tzinfo=TZ)


def _parse(events, **kw):
    return booking.parse_events(events, lambda s: datetime.fromisoformat(s) if s else None,
                                lambda d: d.replace(tzinfo=TZ), **kw)


def test_booking_timed_and_all_day_events():
    stays = _parse([
        {"summary": "A", "start": "2026-12-04T15:00:00+00:00", "end": "2026-12-06T11:00:00+00:00"},
        {"summary": "B", "start": "2026-12-10", "end": "2026-12-11"},          # one all-day event
        {"summary": "C", "start": "2026-12-12", "end": "2026-12-15"},          # three days
        {"summary": "bad", "start": "2026-12-20T10:00:00+00:00", "end": "2026-12-20T09:00:00+00:00"},
    ])
    assert [s.title for s in stays] == ["A", "B", "C"]
    assert stays[1].start == datetime(2026, 12, 10, 12, 0, tzinfo=TZ) and stays[1].end == datetime(2026, 12, 10, 16, 0, tzinfo=TZ)
    assert stays[2].start == datetime(2026, 12, 12, 12, 0, tzinfo=TZ) and stays[2].end == datetime(2026, 12, 14, 16, 0, tzinfo=TZ)
    other = _parse([{"start": "2026-12-10", "end": "2026-12-11"}], allday_arrival="14:00", allday_departure="nonsense")
    assert other[0].start.hour == 14 and other[0].end.hour == 16


def test_booking_overlap_merges_and_short_gap_is_eco():
    h = lambda n: T0 + timedelta(hours=n)  # noqa: E731
    stays = [booking.Stay(h(0), h(10)), booking.Stay(h(8), h(20)),       # overlap -> one stay
             booking.Stay(h(24), h(30)),                                   # 4 h gap -> same block, eco
             booking.Stay(h(50), h(60))]                                   # 20 h gap -> new block
    blocks = booking.merge_stays(stays, 12)
    assert [(b.start, b.end) for b in blocks] == [(h(0), h(30)), (h(50), h(60))]
    assert blocks[0].gaps == [(h(20), h(24))]
    assert booking.in_eco_gap(blocks, h(22)) and not booking.in_eco_gap(blocks, h(26))
    cur, nxt = booking.state_at(blocks, h(35))
    assert cur is None and nxt is blocks[1]
    assert booking.signature(blocks, h(35)) == ("out", h(50).isoformat(), h(60).isoformat())
    # 2.25.7: a moved departure of the next stay is a change too
    moved = booking.merge_stays(stays[:3] + [booking.Stay(h(50), h(70))], 12)
    assert booking.signature(moved, h(35)) != booking.signature(blocks, h(35))
    assert booking.signature(blocks, h(22))[0] == "in"
    assert booking.merge_stays(stays, 0)[1].start == h(24)                 # no eco gaps at all


# ---------------------------------------------------------------- pipe heating
def test_pipe_table_wind_and_hours():
    tbl = ph.parse_table(ph.DEFAULT_TABLE)
    assert tbl[0] == (-15.0, 24.0) and tbl[-1] == (5.0, 0.0)
    assert ph.hours_per_day(10, tbl) == 0 and ph.hours_per_day(-20, tbl) == 24
    assert ph.hours_per_day(0, tbl) == 2 and abs(ph.hours_per_day(-2.5, tbl) - 4.0) < 1e-9
    assert ph.effective_temp(0, 10, 0.3) == -3.0 and ph.effective_temp(0, None) == 0.0
    assert ph.parse_table("garbage") == tbl
    assert ph.table_text(ph.parse_table("0:2, 5:0")) == "5:0, 0:2"


def test_pipe_two_hours_become_eight_spread_quarters():
    q = ph.plan_quarters([2 / 24] * 96, None, 0, 0)
    on = [i for i, x in enumerate(q) if x]
    assert len(on) == 8
    assert max(b - a for a, b in zip(on, on[1:])) <= 18      # evenly spread (about every 3 h)
    # cheap quarters are used inside each window
    prices = [1.0] * 96
    prices[4] = 0.1
    assert ph.plan_quarters([2 / 24] * 96, prices, 0, 0)[4]


def test_pipe_switching_limit_makes_longer_blocks():
    q = ph.plan_quarters([2 / 24] * 96, None, 0, 8)          # 8 switchings a day = 4 on/off cycles
    on = sum(q)
    starts = sum(1 for i, x in enumerate(q) if x and (i == 0 or not q[i - 1]))
    assert on == 8 and starts <= 4
    assert ph.min_period_quarters(4, 0) == 2 and ph.min_period_quarters(0, 48) == 4
    assert all(ph.plan_quarters([1.0] * 8, None)) and not any(ph.plan_quarters([0.0] * 8, None))


def test_pipe_thermostat_and_switch_counter():
    assert ph.thermostat(1.0, False) and not ph.thermostat(6.0, True)
    assert ph.thermostat(3.0, True) and not ph.thermostat(3.0, False)       # hysteresis band
    times = [T0 - timedelta(minutes=m) for m in (5, 20, 40, 50)]
    assert not ph.may_switch(times, T0, 4, 0) and ph.may_switch(times, T0, 5, 0)
    assert not ph.may_switch(times, T0, 0, 4) and ph.may_switch(times, T0, 0, 0)
    assert ph.prune(times + [T0 - timedelta(days=2)], T0) == times


def test_planner_pipe_is_a_fixed_load_and_stays_drive_away():
    from custom_components.power_controller.const import DeviceType, PhasePair
    from custom_components.power_controller.planner import EnergyPlanner
    pl = EnergyPlanner()
    start = datetime(2026, 12, 4, 0, 0, tzinfo=TZ)
    pipe = {"entry_id": "P", "device_type": DeviceType.PIPE_HEATING, "phase_pair": PhasePair.L1_L2,
            "nominal_power_kw": 0.4, "committed": True, "pipe_fraction_72h": [2 / 24] * 72,
            "pipe_max_switch_hour": 4, "pipe_max_switch_day": 48}
    plans = pl.optimize_72h(start, "Home", [1.0] * 288, [0.0] * 72, [0.5] * 72, 5.0, 25.0, [pipe])
    r = pl.last_result
    assert abs(sum(plans["P"][:96]) * 0.25 - 0.8) < 1e-6           # 2 h x 0.4 kW on the first day
    assert sum(r.pipe_quarters["P"][:96]) == 8 and "P" not in r.forecast_only
    assert abs(r.uncontrolled_72h[r.pipe_quarters["P"].index(True)] - 0.4) < 1e-9
    # hourly prices: the same quarters, as a share of each hour
    plans_h = pl.optimize_72h(start, "Home", [1.0] * 72, [0.0] * 72, [0.5] * 72, 5.0, 25.0, [pipe])
    assert abs(sum(plans_h["P"][:24]) - 0.8) < 1e-6
    # booking stays: Away outside them, whatever Mode says
    stays = [(start + timedelta(hours=10), start + timedelta(hours=20))]
    away = pl._away_mask(start, 24, "Home", None, None, 1.0, stays)
    assert away[9] and not away[10] and not away[19] and away[20]
    assert not any(pl._away_mask(start, 24, "Home", None, None, 1.0))      # without a calendar: as before


# ---------------------------------------------------------------- presence source
def test_presence_source_and_old_auto_setting():
    from custom_components.power_controller.presence import PresenceSettings, schedule_select_state
    assert PresenceSettings.from_dict({"auto": True}).source == "input"           # old stores
    assert PresenceSettings.from_dict({"auto": False}).source == "manual"
    ps = PresenceSettings.from_dict({"source": "schedule", "auto": False})
    assert ps.source == "schedule" and not ps.auto and ps.to_dict()["source"] == "schedule"
    ps.auto = True
    assert ps.source == "input"
    import pytest
    with pytest.raises(ValueError):
        ps.set_source("gps")
    assert schedule_select_state("home_office") == "home_awake" and schedule_select_state("sleep") == "sleep"
