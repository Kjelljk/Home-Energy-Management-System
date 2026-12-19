"""Booking calendar (2.25.0, pure Python, unit-tested).

For a house that is rented out or used now and then: an optional ``calendar`` entity in the hub
settings says when someone stays there. Each event is one stay: its start is the arrival, its end
the departure. Without a booking calendar nothing here is used and Mode / Arrival / Departure work
as before.

* Events with times are used as they are. An all-day event is a default stay from
  ``allday_arrival`` (12:00) on its first day to ``allday_departure`` (16:00) on its last day.
* Overlapping or touching stays are one stay.
* Two stays with a gap shorter than ``eco_gap_h`` are one *block*: the house is not set to Away in
  the gap, it is kept at the eco level (occupancy *away at work*) and is warm again (comfort) for the
  next arrival. A longer gap is Away, with pre-heating for the next arrival as with Mode Arriving.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any, Callable

DEFAULT_ALLDAY_ARRIVAL = "12:00"
DEFAULT_ALLDAY_DEPARTURE = "16:00"
DEFAULT_ECO_GAP_H = 12.0
FETCH_INTERVAL_S = 300          # read the calendar every 5 minutes
FETCH_BACK_DAYS = 1             # events that started before now (a stay in progress)
FETCH_AHEAD_DAYS = 30           # 2.25.2: the lists show 30 days ahead; the planner uses its own 72 h


@dataclass(frozen=True)
class Stay:
    start: datetime
    end: datetime
    title: str = ""


@dataclass
class Block:
    """One or more stays the house is kept ready for, with the eco gaps between them."""
    start: datetime
    end: datetime
    stays: list[Stay] = field(default_factory=list)
    gaps: list[tuple[datetime, datetime]] = field(default_factory=list)

    def in_gap(self, ts: datetime) -> bool:
        return any(a <= ts < b for a, b in self.gaps)

    def to_dict(self) -> dict[str, Any]:
        return {"start": self.start.isoformat(), "end": self.end.isoformat(),
                "stays": [{"start": s.start.isoformat(), "end": s.end.isoformat(), "title": s.title} for s in self.stays],
                "gaps": [[a.isoformat(), b.isoformat()] for a, b in self.gaps]}


def _hhmm(value: Any, default: str) -> time:
    for v in (value, default):
        try:
            h, m = (int(x) for x in str(v).strip().split(":")[:2])
            if 0 <= h < 24 and 0 <= m < 60:
                return time(h, m)
        except (TypeError, ValueError):
            continue
    return time(12, 0)


def _as_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return None
    if isinstance(value, date):
        return value
    s = str(value or "").strip()
    if len(s) == 10:
        try:
            return date.fromisoformat(s)
        except ValueError:
            return None
    return None


def parse_events(events: list[dict], parse_dt: Callable[[str], datetime | None],
                 localize: Callable[[datetime], datetime],
                 allday_arrival: Any = DEFAULT_ALLDAY_ARRIVAL,
                 allday_departure: Any = DEFAULT_ALLDAY_DEPARTURE) -> list[Stay]:
    """Calendar events (``calendar.get_events``) -> stays. ``parse_dt`` parses an ISO time,
    ``localize`` turns a naive local time (all-day events) into an aware one."""
    arr_t, dep_t = _hhmm(allday_arrival, DEFAULT_ALLDAY_ARRIVAL), _hhmm(allday_departure, DEFAULT_ALLDAY_DEPARTURE)
    out: list[Stay] = []
    for ev in events or []:
        title = str(ev.get("summary") or "")
        d0, d1 = _as_date(ev.get("start")), _as_date(ev.get("end"))
        if d0 is not None:
            last = (d1 - timedelta(days=1)) if d1 is not None and d1 > d0 else d0   # the end date is exclusive
            start = localize(datetime.combine(d0, arr_t))
            end = localize(datetime.combine(last, dep_t))
        else:
            start = ev.get("start") if isinstance(ev.get("start"), datetime) else parse_dt(str(ev.get("start") or ""))
            end = ev.get("end") if isinstance(ev.get("end"), datetime) else parse_dt(str(ev.get("end") or ""))
            if start is None or end is None:
                continue
            if start.tzinfo is None:
                start = localize(start)
            if end.tzinfo is None:
                end = localize(end)
        if end > start:
            out.append(Stay(start, end, title))
    return sorted(out, key=lambda s: (s.start, s.end))


def merge_stays(stays: list[Stay], eco_gap_h: float = DEFAULT_ECO_GAP_H) -> list[Block]:
    """Overlapping stays merge; a gap shorter than ``eco_gap_h`` joins two stays in one block."""
    blocks: list[Block] = []
    gap_max = timedelta(hours=max(0.0, float(eco_gap_h)))
    for s in sorted(stays, key=lambda s: (s.start, s.end)):
        if blocks and s.start <= blocks[-1].end:
            b = blocks[-1]
            b.end = max(b.end, s.end)
            b.stays.append(s)
        elif blocks and s.start - blocks[-1].end < gap_max:
            b = blocks[-1]
            b.gaps.append((b.end, s.start))
            b.end = s.end
            b.stays.append(s)
        else:
            blocks.append(Block(s.start, s.end, [s], []))
    return blocks


def state_at(blocks: list[Block], now: datetime) -> tuple[Block | None, Block | None]:
    """(the block now, or None; the next block after now, or None)."""
    cur = next((b for b in blocks if b.start <= now < b.end), None)
    nxt = next((b for b in blocks if b.start > now), None)
    return cur, nxt


def signature(blocks: list[Block], now: datetime) -> tuple:
    """What Mode / Arrival / Departure should be now – changes only at a booking boundary or when
    the calendar changes the current / next stay. A manual change lasts until it changes."""
    cur, nxt = state_at(blocks, now)
    if cur is not None:
        return ("in", cur.start.isoformat(), cur.end.isoformat())
    return ("out", nxt.start.isoformat() if nxt else None, nxt.end.isoformat() if nxt else None)   # 2.25.7: + end


def stay_intervals(blocks: list[Block]) -> list[tuple[datetime, datetime]]:
    """Intervals the house is not Away (gaps inside a block included – they are eco, not Away)."""
    return [(b.start, b.end) for b in blocks]


def in_eco_gap(blocks: list[Block], ts: datetime) -> bool:
    return any(b.in_gap(ts) for b in blocks)
