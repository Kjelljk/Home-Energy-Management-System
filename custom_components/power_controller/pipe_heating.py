"""Heating cable for water pipes (2.25.0, pure Python, unit-tested).

A frost-protection cable on a switch. Two ways to run it:

* **With a pipe thermometer** – a virtual thermostat: on below ``on_c``, off above ``off_c``.
* **Without one** – a number of hours per day from the outdoor temperature (and wind), from a small
  table in the object's settings, as 15-minute blocks spread evenly over the day (2 h = 8 blocks of
  15 min, one about every 3 h). Each block may move within the middle of its own window to the
  cheapest quarter. When a thermometer is configured but not reporting, this is the fallback.

The number of switchings per hour and per day can be limited: blocks then become longer and fewer.

2.30.1: the plan says *when* the cable heats, an account says *how long*. Every minute the table asks for heat
is owed, every minute the cable is on pays it back. So a cable that was held off, or whose block was moved
by a new plan, gets the same hours – in fewer, longer blocks – and the switching limit is never exceeded:
the cable is only switched on when there is a switching left to switch it off again.

2.30.2: only the plan's and the thermostat's switchings count. When the limiter (capacity step, fuse) cuts a cable
and lets it on again, that is a pause within the block: free, never refused, and the block goes on afterwards.
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import datetime, timedelta

MODE_THERMOSTAT = "thermostat"
MODE_HOURS = "hours"

DEFAULT_TABLE = "5:0, 0:2, -5:6, -10:12, -15:24"
UNKNOWN_OUTDOOR_C = -5.0           # 2.29.3: no outdoor temperature at all: heat as in light frost
DEFAULT_WIND_FACTOR = 0.3          # °C colder per m/s of wind
DEFAULT_ON_C = 2.0
DEFAULT_OFF_C = 5.0
DEFAULT_CRITICAL_C = 1.0
DEFAULT_MAX_SWITCH_HOUR = 4        # 0 = no limit
DEFAULT_MAX_SWITCH_DAY = 48        # 0 = no limit
CRITICAL_WARN_S = 300              # pipe below critical and the cable held off this long -> notification
OWED_MAX_H = 12.0                  # 2.30.1: heat not given is made up for at most this long
PREPAID_MAX_H = 3.0                # heat given in advance when no switching is left to come on again
OWED_WARN_H = 1.0                  # no pipe thermometer: this much more than a normal pause is missing …
OWED_WARN_S = 3600                 # … for this long -> notification
MIN_BLOCK_H = 0.25
QUARTERS_PER_DAY = 96


def parse_table(text: str | None) -> list[tuple[float, float]]:
    """``"5:0, 0:2, -5:6"`` -> [(temp °C, hours per day)] sorted by temperature (warmest last).
    Hours are 0–24. An empty or unreadable table gives the default."""
    pts: list[tuple[float, float]] = []
    for part in str(text or "").replace(";", ",").split(","):
        if ":" not in part:
            continue
        a, b = part.split(":", 1)
        try:
            pts.append((float(a.strip().replace("−", "-")), max(0.0, min(24.0, float(b.strip())))))
        except ValueError:
            continue
    if not pts:
        return parse_table(DEFAULT_TABLE) if text != DEFAULT_TABLE else [(5.0, 0.0), (0.0, 2.0)]
    return sorted(set(pts))


def table_text(points: Sequence[tuple[float, float]]) -> str:
    return ", ".join(f"{t:g}:{h:g}" for t, h in sorted(points, reverse=True))


def effective_temp(t_out: float, wind_ms: float | None, factor: float = DEFAULT_WIND_FACTOR) -> float:
    """Outdoor temperature made colder by wind (a simple linear wind correction)."""
    return float(t_out) - max(0.0, float(factor)) * max(0.0, float(wind_ms or 0.0))


def hours_per_day(t_eff: float, table: Sequence[tuple[float, float]]) -> float:
    """Hours per day at ``t_eff`` – straight lines between the table's points, flat beyond them."""
    pts = sorted(table)
    if not pts:
        return 0.0
    if t_eff <= pts[0][0]:
        return pts[0][1]
    if t_eff >= pts[-1][0]:
        return pts[-1][1]
    for (t0, h0), (t1, h1) in zip(pts, pts[1:]):
        if t0 <= t_eff <= t1:
            return h0 + (h1 - h0) * (t_eff - t0) / (t1 - t0) if t1 > t0 else h1
    return pts[-1][1]


def min_period_quarters(max_switch_hour: int, max_switch_day: int) -> int:
    """Shortest on/off cycle (quarters) the switching limits allow: one cycle = 2 switchings."""
    p = 1
    if max_switch_hour and max_switch_hour > 0:
        p = max(p, math.ceil(4 * 2 / max_switch_hour))
    if max_switch_day and max_switch_day > 0:
        p = max(p, math.ceil(QUARTERS_PER_DAY * 2 / max_switch_day))
    return p


def block_hours(fraction: float, max_switch_hour: int, max_switch_day: int) -> float:
    """2.30.1: length of one heating block when the cable must be on ``fraction`` of the time. Neither the
    block nor the pause after it is shorter than a quarter of an hour."""
    f = max(0.0, min(1.0, float(fraction)))
    if f <= 1e-6 or f >= 0.999:
        return 0.0
    period = max(min_period_quarters(max_switch_hour, max_switch_day),
                 min(QUARTERS_PER_DAY, max(int(round(1.0 / f)), math.ceil(1.0 / (1.0 - f)))))
    return max(MIN_BLOCK_H, f * period / 4.0)


def owed_after(owed_h: float, fraction: float, is_on: bool, hours: float) -> float:
    """2.30.1: the heat account (h of cable time) after ``hours``. Nothing is owed when no heat is needed."""
    f = max(0.0, min(1.0, float(fraction)))
    if f <= 1e-6:
        return 0.0
    owed = float(owed_h) + (f - (1.0 if is_on else 0.0)) * max(0.0, float(hours))
    return max(-OWED_MAX_H, min(OWED_MAX_H, owed))


def overdue_h(fraction: float, block_h: float) -> float:
    """The account is never above this when the blocks come on time."""
    return block_h * (1.0 - max(0.0, min(1.0, float(fraction)))) / 2.0 + MIN_BLOCK_H


def wants_heat(fraction: float, owed_h: float, planned_on: bool, block_h: float, on_h: float | None) -> bool:
    """2.30.1: a cable without a pipe thermometer. ``on_h``: hours this block has heated, None = no block running.
    Off -> on in its planned block when heat is owed, or as soon as heat is overdue. On -> off when a whole
    block is done and nothing is owed any more (short blocks would use up the switchings)."""
    f = float(fraction)
    if f <= 1e-6:
        return False
    if f >= 0.999:
        return True
    if on_h is not None:
        return owed_h > 0.0 or on_h < block_h - 1e-6
    return (planned_on and owed_h > 0.0) or owed_h >= overdue_h(f, block_h)


def may_pause(times: Sequence[datetime], now: datetime, pause_h: float, max_hour: int, max_day: int) -> bool:
    """2.30.1: is there a switching left to come on again after a pause of ``pause_h``? If not, the cable stays
    on a little longer: the heat is paid in advance, and the next pause becomes longer."""
    back = now + timedelta(hours=max(0.0, float(pause_h)))
    for limit, seconds in ((max_hour, 3600), (max_day, 86400)):
        if limit and limit > 0:
            used = switches_within([*times, now], back, seconds)          # with this switching off
            if used + 2 > max(3, limit):                                  # on and off again
                return False
    return True


def plan_quarters(fraction_q: Sequence[float], prices_q: Sequence[float] | None = None,
                  max_switch_hour: int = DEFAULT_MAX_SWITCH_HOUR, max_switch_day: int = DEFAULT_MAX_SWITCH_DAY,
                  carry: float = 0.0) -> list[bool]:
    """On/off per quarter hour. ``fraction_q`` is the share of time the cable must be on in each
    quarter (hours per day / 24). Windows of P quarters (P = 1 / share, at least the switching
    limit's cycle) each get one contiguous block of the window's need; the block sits in the middle
    half of the window (an even spread), at its cheapest position."""
    n = len(fraction_q)
    out = [False] * n
    p_min = min_period_quarters(max_switch_hour, max_switch_day)
    i = 0
    while i < n:
        f = max(0.0, min(1.0, float(fraction_q[i])))
        if f <= 1e-6:
            i += 1
            carry = 0.0
            continue
        if f >= 0.999:
            out[i] = True
            i += 1
            continue
        period = max(p_min, min(QUARTERS_PER_DAY, int(round(1.0 / f))))
        # 2.29.3: it gets colder within the window: end it when one block is needed, so a mild hour now
        # does not collect a whole cold day in one long block
        got = 0.0
        for k in range(i, min(n, i + period)):
            got += max(0.0, min(1.0, float(fraction_q[k])))
            if got >= 1.0 - 1e-6 and k + 1 - i >= p_min:
                period = k + 1 - i
                break
        win = list(range(i, min(n, i + period)))
        need = sum(max(0.0, min(1.0, float(fraction_q[q]))) for q in win) + carry
        on = max(0, min(len(win), int(math.floor(need + 0.5))))
        carry = need - on
        if on >= len(win):
            for q in win:
                out[q] = True
        elif on > 0:
            span = len(win) - on                      # possible offsets 0..span
            lo, hi = span // 4, span - span // 4      # middle half of the window
            best, best_cost = (lo + hi) // 2, None
            if prices_q:
                for off in range(lo, hi + 1):
                    cost = sum(float(prices_q[min(len(prices_q) - 1, win[0] + off + k)]) for k in range(on))
                    if best_cost is None or cost < best_cost - 1e-9:
                        best, best_cost = off, cost
            for k in range(on):
                out[win[0] + best + k] = True
        i += len(win)
    return out


def thermostat(pipe_c: float, is_on: bool, on_c: float = DEFAULT_ON_C, off_c: float = DEFAULT_OFF_C) -> bool:
    """Virtual thermostat with hysteresis."""
    if pipe_c < on_c:
        return True
    if pipe_c >= off_c:
        return False
    return is_on


def switches_within(times: Sequence[datetime], now: datetime, seconds: float) -> int:
    return sum(1 for t in times if (now - t).total_seconds() < seconds)


def may_switch(times: Sequence[datetime], now: datetime, max_hour: int, max_day: int, on: bool = False) -> bool:
    """True while the switching limits leave room for one more switching. 2.30.1: switching ``on`` also needs
    room for the switching off that follows, so a cable is never left on, or off in the frost, by the limit."""
    for limit, seconds in ((max_hour, 3600), (max_day, 86400)):
        if limit and limit > 0 and switches_within(times, now, seconds) + min(2 if on else 1, limit) > limit:
            return False
    return True


def prune(times: list[datetime], now: datetime) -> list[datetime]:
    return [t for t in times if (now - t) < timedelta(days=1)]
