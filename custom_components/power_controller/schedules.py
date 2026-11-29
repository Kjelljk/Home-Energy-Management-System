"""Power Controller's own schedules (pure Python, unit-tested) – 2.14.0.

An easier alternative to Home Assistant's schedule helper: a schedule is a name plus time blocks
per weekday, edited on the panel's Schedules page and assigned to devices. For the planner it
means the same as a schedule helper on that device:

* heating   – comfort temperature inside the blocks, eco outside
* hot water – nominal temperature inside the blocks, minimum outside
* switch    – the hours the runtime may be placed in

A device's own schedule wins over a Home Assistant schedule entity, which wins over occupancy.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
import uuid

DAY_KEYS: tuple[str, ...] = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
DAY_LABELS = {"mon": "Mon", "tue": "Tue", "wed": "Wed", "thu": "Thu", "fri": "Fri", "sat": "Sat", "sun": "Sun"}
STEP_MIN = 15
DAY_MIN = 24 * 60

ERRORS: dict[str, str] = {
    "empty_name": "The schedule needs a name.",
    "invalid_blocks": "Blocks must be [from, to] in minutes 0–1440 with from < to.",
    "unknown_schedule": "The schedule no longer exists – reload the page.",
    "unknown_device": "Unknown device.",
}


def _new_id() -> str:
    return uuid.uuid4().hex[:8]


def hhmm(minutes: int) -> str:
    minutes = max(0, min(DAY_MIN, int(minutes)))
    return "24:00" if minutes == DAY_MIN else f"{minutes // 60:02d}:{minutes % 60:02d}"


def normalize_blocks(blocks) -> list[list[int]] | None:
    """[[from, to], ...] in minutes -> rounded to 15 min, sorted, overlaps merged. None if invalid."""
    out: list[list[int]] = []
    try:
        for b in blocks or []:
            a, z = int(round(float(b[0]) / STEP_MIN) * STEP_MIN), int(round(float(b[1]) / STEP_MIN) * STEP_MIN)
            if not (0 <= a < z <= DAY_MIN):
                return None
            out.append([a, z])
    except (TypeError, ValueError, IndexError):
        return None
    out.sort()
    merged: list[list[int]] = []
    for a, z in out:
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], z)
        else:
            merged.append([a, z])
    return merged


@dataclass
class Schedule:
    name: str
    days: dict[str, list[list[int]]] = field(default_factory=dict)   # day key -> [[from_min, to_min], ...]
    id: str = field(default_factory=_new_id)

    def blocks(self, day_key: str) -> list[list[int]]:
        return self.days.get(day_key, [])

    def covers(self, ts: datetime, minutes: int = 60) -> bool:
        """True if any part of [ts, ts + minutes) is inside a block (an hour needs comfort as soon
        as part of it does – so the room is warm when the block starts)."""
        a = ts.hour * 60 + ts.minute
        z = a + minutes
        day = DAY_KEYS[ts.weekday()]
        if any(f < min(z, DAY_MIN) and t > a for f, t in self.blocks(day)):
            return True
        if z > DAY_MIN:                                     # spills into the next day
            nxt = DAY_KEYS[(ts.weekday() + 1) % 7]
            return any(f < z - DAY_MIN for f, _ in self.blocks(nxt))
        return False

    def mask(self, start: datetime, hours: int = 72) -> list[bool]:
        base = start.replace(minute=0, second=0, microsecond=0)
        return [self.covers(base + timedelta(hours=t)) for t in range(hours)]

    def summary(self) -> str:
        """'Mon–Fri 06:00–08:00, 16:00–22:00 · Sat–Sun 08:00–23:00' (days with equal blocks grouped)."""
        groups: list[tuple[list[str], list[list[int]]]] = []
        for d in DAY_KEYS:
            b = self.blocks(d)
            if groups and groups[-1][1] == b:
                groups[-1][0].append(d)
            else:
                groups.append(([d], b))
        parts = []
        for days, b in groups:
            if not b:
                continue
            label = DAY_LABELS[days[0]] if len(days) == 1 else f"{DAY_LABELS[days[0]]}–{DAY_LABELS[days[-1]]}"
            parts.append(f"{label} " + ", ".join(f"{hhmm(f)}–{hhmm(t)}" for f, t in b))
        return " · ".join(parts) or "No time blocks"

    def to_dict(self) -> dict:
        return {"id": self.id, "name": self.name, "days": {k: [list(b) for b in v] for k, v in self.days.items() if v}}

    @classmethod
    def from_dict(cls, data: dict) -> Schedule:
        days = {k: normalize_blocks(v) or [] for k, v in (data.get("days") or {}).items() if k in DAY_KEYS}
        return cls(name=str(data.get("name") or "Schedule"), days=days, id=str(data.get("id") or _new_id()))


class ScheduleStore:
    """All own schedules and which device uses which (one schedule per device)."""

    def __init__(self, schedules: list[Schedule] | None = None, assignments: dict[str, str] | None = None) -> None:
        self.schedules: dict[str, Schedule] = {s.id: s for s in schedules or []}
        self.assignments: dict[str, str] = {k: v for k, v in (assignments or {}).items() if v in self.schedules}

    def save(self, data: dict) -> tuple[str | None, list[str]]:
        """Create (no id) or update a schedule from {id?, name, days: {mon: [[from, to], ...]}}."""
        name = str(data.get("name") or "").strip()
        errors = [] if name else ["empty_name"]
        days: dict[str, list[list[int]]] = {}
        for k, v in (data.get("days") or {}).items():
            if k not in DAY_KEYS:
                errors.append("invalid_blocks")
                continue
            nb = normalize_blocks(v)
            if nb is None:
                errors.append("invalid_blocks")
            elif nb:
                days[k] = nb
        sid = data.get("id")
        if sid and sid not in self.schedules:
            errors.append("unknown_schedule")
        if errors:
            return None, sorted(set(errors))
        if sid:
            s = self.schedules[sid]
            s.name, s.days = name[:40], days
        else:
            s = Schedule(name=name[:40], days=days)
            self.schedules[s.id] = s
        return s.id, []

    def delete(self, sid: str) -> list[str]:
        if sid not in self.schedules:
            return ["unknown_schedule"]
        del self.schedules[sid]
        self.assignments = {k: v for k, v in self.assignments.items() if v != sid}
        return []

    def assign(self, device_id: str, sid: str | None) -> list[str]:
        if sid and sid not in self.schedules:
            return ["unknown_schedule"]
        if sid:
            self.assignments[device_id] = sid
        else:
            self.assignments.pop(device_id, None)
        return []

    def for_device(self, device_id: str) -> Schedule | None:
        sid = self.assignments.get(device_id)
        return self.schedules.get(sid) if sid else None

    def to_dict(self) -> dict:
        return {"schedules": [s.to_dict() for s in self.schedules.values()], "assignments": dict(self.assignments)}

    @classmethod
    def from_dict(cls, data: dict | None) -> ScheduleStore:
        data = data or {}
        return cls([Schedule.from_dict(s) for s in data.get("schedules", [])], data.get("assignments", {}))
