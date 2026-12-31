"""2.30.2: only planned switchings of a heating cable count against its limits; the limiter's do not."""
from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest

from custom_components.power_controller.const import PIPE_LIMITER_PAUSE_S, DeviceAllocation, DeviceType, DistStatus, PhasePair
from test_coordinator_card_contract import NOW as CNOW, _Entry, _State, coordinator  # noqa: F401
from test_v2301_features import C, _cable, _quiet, _states

START = CNOW.replace(hour=0, minute=0)


def _peak(t):
    """Morning and evening: a load that comes and goes takes the room for 5 of every 20 minutes."""
    return t.hour in (7, 8, 17, 18, 19, 20) and t.minute % 20 < 5


def _most(times, seconds):
    return max((sum(1 for y in times if 0 <= (x - y).total_seconds() < seconds) for x in times), default=0)


@pytest.mark.parametrize("hours", [3.0, 7.0, 14.0, 24.0])
def test_limiter_does_not_use_up_the_switchings(coordinator, hours):  # noqa: F811
    c = coordinator
    on, *_ = _cable(c, hours, days=3, blocked=_peak)
    planned, limiter = ([t for t, *_x, kind in c.sim if kind == k] for k in ("planned", "limiter"))
    assert _most(planned, 3600) <= 4 and _most(planned, 86400) <= 10
    assert limiter and (hours < 10 or len(planned) + len(limiter) > 30)              # far more than the limit in all
    # the cable gets its heat all the same, and is off within a minute when there is no room
    assert sum(on) / 3 == pytest.approx(min(hours, 24 - 6 * 0.5), abs=max(0.6, 0.1 * hours))
    assert not any(a[1] and a[3] and b[1] and b[3] for a, b in zip(c.sim, c.sim[1:]))
    # a limiter cut lasts ten minutes or more
    cuts = [(t, i) for i, (t, is_on, *_x, kind) in enumerate(c.sim) if kind == "limiter" and not is_on]
    for t, i in cuts:
        back = next((x[0] for x in c.sim[i + 1:] if x[1]), None)
        assert back is None or (back - t).total_seconds() >= PIPE_LIMITER_PAUSE_S


def test_block_goes_on_after_the_limiter(coordinator):  # noqa: F811
    """7 h a day in blocks of about 1.4 h: a cut in the middle is a pause, not the end of the block."""
    c = coordinator
    _cable(c, 7.0, days=1)
    first = next(t for t, *_x, kind in c.sim if kind)
    assert (first - START).total_seconds() > 0
    c2_block = [t for t, is_on, *_x in c.sim if is_on and t < first + timedelta(hours=4)]
    for d in (c._pipe_switch_ts, c._pipe_limiter_ts, c._pipe_owed, c._pipe_tick, c._pipe_on_since, c._pipe_cut):
        d.clear()
    c._last_switch_ts.clear()
    cut = (first + timedelta(minutes=30), first + timedelta(minutes=50))
    _cable(c, 7.0, days=1, blocked=lambda t: cut[0] <= t < cut[1])
    kinds = [(kind, is_on) for t, is_on, *_x, kind in c.sim if kind][:4]
    assert kinds == [("planned", True), ("limiter", False), ("limiter", True), ("planned", False)]
    got = [t for t, is_on, *_x in c.sim if is_on and t < first + timedelta(hours=4)]
    assert len(got) >= len(c2_block)                                                  # the whole block, and what was missed


def _pipe(c, pipe_c=None, max_hour=4, max_day=10):
    _quiet(c)
    own = _states(c, switch__pipe=_State("on"))
    if pipe_c is not None:
        own["sensor.pipe"] = _State(pipe_c, C)
    c.register_subentry(_Entry("P", "Cable", {
        "entry_type": "device", "device_type": DeviceType.PIPE_HEATING, "phase_pair": PhasePair.L1_L2, "nominal_power_kw": 0.3,
        "target_entity": "switch.pipe", "pipe_temp_sensor": "sensor.pipe", "pipe_max_switch_hour": max_hour, "pipe_max_switch_day": max_day}))
    c.committed["P"], c.warning_active = True, False
    c.sent = []

    async def call(domain, service, data, *a, text=None, **k):
        own["switch.pipe"] = _State("on" if service == "turn_on" else "off")
        c.sent.append((service, text))
        return True
    c._safe_call = call

    def step(t, room):
        c._update_pipes(t)
        want = c._pipe_want["P"]
        c.allocations["P"] = DeviceAllocation(
            entry_id="P", allowed_kw=0.3 if want and room else 0.0, allowed_amps=0.0,
            status=DistStatus.PRIORITIZED if want and room else DistStatus.HOLD,
            reason=None if want and room else "blocked" if want else "not planned")
        asyncio.run(c._actuate_device(t, "P", {}, 5.0))
        return own["switch.pipe"].state
    return own, step


def test_limiter_is_not_stopped_by_a_used_up_limit(coordinator):  # noqa: F811
    c = coordinator
    _own, step = _pipe(c, 1.5)
    c._pipe_switch_ts["P"] = used = [CNOW - timedelta(minutes=m) for m in (50, 40, 30, 20)]
    t = CNOW
    assert step(t, True) == "on"
    assert step(t + timedelta(minutes=1), False) == "off" and "P" not in c._pipe_held          # 2.30.1 left it on
    a = c.pipe_attributes("P", c.device_cfg("P"), t + timedelta(minutes=2))
    assert a["pipe_back_at"] == (t + timedelta(minutes=11)).isoformat() and a["pipe_limiter_day"] == 1 and a["pipe_held"] is None
    assert step(t + timedelta(minutes=5), True) == "off"                                       # not yet ten minutes
    assert step(t + timedelta(minutes=11), True) == "on"
    c._update_pipes(t + timedelta(minutes=12))
    a = c.pipe_attributes("P", c.device_cfg("P"), t + timedelta(minutes=12))
    assert a["pipe_back_at"] is None and a["pipe_limiter_day"] == 2 and a["pipe_switches_day"] == 4
    assert c._pipe_switch_ts["P"] == used
    assert c.sent == [("turn_off", "switched off – power is limited"), ("turn_on", "switched on – there is room again")]


def test_thermostat_heats_on_after_the_limiter(coordinator):  # noqa: F811
    """On below 2 °C, off above 5 °C: cut at 3.5 °C it goes on to 5 °C, and the start and stop count as two."""
    c = coordinator
    own, step = _pipe(c, 1.5)
    own["switch.pipe"], t = _State("off"), CNOW
    assert step(t, True) == "on" and len(c._pipe_switch_ts["P"]) == 1
    own["sensor.pipe"] = _State(3.5, C)
    assert step(t + timedelta(minutes=20), False) == "off" and c._pipe_want["P"]
    assert step(t + timedelta(minutes=40), True) == "on" and c._pipe_want["P"]
    own["sensor.pipe"] = _State(5.1, C)
    assert step(t + timedelta(minutes=60), True) == "off"
    assert len(c._pipe_switch_ts["P"]) == 2 and len(c._pipe_limiter_ts["P"]) == 2
    # warm enough while it is cut: the period is over, and the next start is a planned one
    own["sensor.pipe"] = _State(1.5, C)
    assert step(t + timedelta(minutes=80), True) == "on" and step(t + timedelta(minutes=90), False) == "off"
    own["sensor.pipe"] = _State(5.5, C)
    assert step(t + timedelta(minutes=95), False) == "off" and "P" not in c._pipe_cut
    own["sensor.pipe"] = _State(1.5, C)
    assert step(t + timedelta(minutes=100), True) == "on" and len(c._pipe_switch_ts["P"]) == 4


def test_critical_pipe_does_not_wait_for_the_pause(coordinator):  # noqa: F811
    c = coordinator
    _own, step = _pipe(c, 0.5)
    assert step(CNOW, False) == "off" and step(CNOW + timedelta(minutes=2), True) == "on"
    assert not c._pipe_switch_ts["P"] and len(c._pipe_limiter_ts["P"]) == 2


def test_cut_survives_a_restart_and_the_old_count_does_not(coordinator):  # noqa: F811
    c = coordinator
    _own, step = _pipe(c, 1.5)
    step(CNOW, False)
    rt = c._collect_store_data()["runtime"]
    assert rt["pipe_cut"]["P"][0] == CNOW.isoformat() and len(rt["pipe_limiter_switches"]["P"]) == 1
    c._pipe_cut.clear()
    c._pipe_limiter_ts.clear()
    c._restore_runtime(rt)
    assert c._pipe_cut["P"][0] == CNOW and len(c._pipe_limiter_ts["P"]) == 1
    # stored by 2.30.1: planned and limiter switchings in one count
    c._pipe_switch_ts.clear()
    c._restore_runtime({"pipe_switches": {"P": [CNOW.isoformat()] * 10}})
    assert not c._pipe_switch_ts.get("P")
