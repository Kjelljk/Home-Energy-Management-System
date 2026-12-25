"""Which hours follow a meter outage? (pure Python, unit-tested, 2.27.0)

When a meter sensor has been unavailable and comes back, the hour it comes back in can hold the
energy of the whole outage. The recorder's statistics only show that when whole hours are missing;
an outage from 10:20 to 11:40 leaves no empty hour. :class:`MeterWatch` therefore follows the sensor
itself and marks every hour an outage touched. Hours are only *marked* here – whether such an hour is
unlikely (above the capacity step minus buffer) is decided in ``energy_meter.clean_hours``.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

MIN_OUTAGE_S = 300.0       # shorter gaps (a normal Home Assistant restart) are not an outage
HOUR = timedelta(hours=1)


def hour_key(ts: datetime) -> str:
    """The clock hour of ``ts`` as a UTC key (the same for every time zone representation)."""
    return ts.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0).isoformat()


@dataclass
class MeterWatch:
    # a cumulative register (kWh): many meters send it only once an hour, so after an outage the
    # missing energy arrives with the first CHANGED value – the hours until then are marked too
    cumulative: bool = False
    last_ok: datetime | None = None         # last time the sensor had a value
    last_value: float | None = None
    since: datetime | None = None           # outage start, until the first new value
    hours: set[str] = field(default_factory=set)

    def update(self, now: datetime, value: float | None) -> None:
        """Every control cycle, with the sensor's value (None = unavailable / stale)."""
        if value is None:
            return
        if self.last_ok is not None and (now - self.last_ok).total_seconds() >= MIN_OUTAGE_S:
            self.since = min(self.since or self.last_ok, self.last_ok)
        if self.since is not None:
            t = self.since.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)
            while t <= now:
                self.hours.add(t.isoformat())
                t += HOUR
            if not self.cumulative or value != self.last_value:
                self.since = None
        self.last_ok, self.last_value = now, value

    def affects(self, hour_start: datetime, now: datetime) -> bool:
        """Did an outage (also one that is still going on) touch this hour?"""
        if hour_key(hour_start) in self.hours:
            return True
        return (self.last_ok is not None and (now - self.last_ok).total_seconds() >= MIN_OUTAGE_S
                and self.last_ok < hour_start + HOUR)

    def prune(self, keep_from: datetime) -> None:
        first = hour_key(keep_from)
        self.hours = {h for h in self.hours if h >= first}

    def to_dict(self) -> dict:
        return {"last_ok": self.last_ok.isoformat() if self.last_ok else None, "last_value": self.last_value,
                "since": self.since.isoformat() if self.since else None, "hours": sorted(self.hours)}

    def restore(self, data: dict | None) -> None:
        """Time without Home Assistant counts as an outage as well (``last_ok`` is stored)."""
        data = data or {}
        for attr in ("last_ok", "since"):
            try:
                setattr(self, attr, datetime.fromisoformat(data[attr]) if data.get(attr) else None)
            except (TypeError, ValueError):
                setattr(self, attr, None)
        self.last_value = data.get("last_value")
        self.hours = {str(h) for h in data.get("hours") or []}
