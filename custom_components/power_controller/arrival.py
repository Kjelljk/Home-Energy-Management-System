"""Extra heating time before an arrival (2.29.0, pure Python, unit-tested).

After days at the out-of-town temperature the walls, floors and furniture are cold: the air reaches
the target long before the house feels warm. The target temperature is therefore wanted some hours
*before* the arrival. How many follows the outdoor temperature on a straight line through two points
(Settings → Schedules), e.g. +15 °C: 0 h and −10 °C: 6 h. Colder than the second point it goes on, up
to ``MAX_LEAD_H``. After a short absence only a part of it applies, growing to all of it after
``FULL_AFTER_H`` hours away."""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

MAX_LEAD_H = 12.0
FULL_AFTER_H = 24.0
NIGHT_COMFORT_H = 3.0        # an arrival while the schedule says sleeping or away: living rooms stay at comfort this long


@dataclass(frozen=True)
class LeadCurve:
    warm_c: float = 15.0
    warm_h: float = 0.0
    cold_c: float = -10.0
    cold_h: float = 6.0

    def hours(self, t_out: float, away_h: float | None = None) -> float:
        """Hours before the arrival the target must be reached. ``away_h`` None = away for long."""
        if self.warm_c - self.cold_c < 0.5:          # two points at the same temperature: no line
            full = self.cold_h if t_out <= self.cold_c else self.warm_h
        else:
            full = self.warm_h + (self.cold_h - self.warm_h) * (self.warm_c - t_out) / (self.warm_c - self.cold_c)
            if t_out >= self.warm_c:                 # "15 °C or above"
                full = self.warm_h
        share = 1.0 if away_h is None else max(0.0, min(1.0, away_h / FULL_AFTER_H))
        return max(0.0, min(MAX_LEAD_H, full)) * share


def arrivals(away: Sequence[bool], dt: float, away_elapsed_h: float | None) -> list[tuple[int, float | None]]:
    """[(slot of the arrival, hours away by then or None = unknown / long)] in the horizon."""
    out: list[tuple[int, float | None]] = []
    start: int | None = None
    for t, a in enumerate(away):
        if a and start is None:
            start = t
        elif not a and start is not None:
            hours: float | None = (t - start) * dt
            if start == 0:
                hours = None if away_elapsed_h is None else hours + away_elapsed_h
            out.append((t, hours))
            start = None
    return out


def lead_slots(curve: LeadCurve, t_out: Sequence[float], slot: int, away_h: float | None, dt: float) -> int:
    """Slots before ``slot`` the target must be reached – from the mean outdoor forecast of the last
    24 h before the arrival (what the walls have been standing in)."""
    window = list(t_out[max(0, slot - int(round(24 / dt))):slot]) or list(t_out[:1]) or [5.0]
    return int(round(curve.hours(sum(window) / len(window), away_h) / dt))


def warmup_start(temps: Sequence[float], temp0: float, slot: int) -> int | None:
    """Slot where the warm-up for the arrival at ``slot`` begins: after the last time the room is near
    its lowest temperature. None when the plan does not warm the room up for it."""
    series = [float(temp0), *(float(x) for x in temps[:slot])]      # series[i] = at the start of slot i
    if len(series) < 2:
        return None
    low = min(series)
    if series[-1] - low < 1.0:
        return None
    return max(i for i, v in enumerate(series) if v <= low + 0.3)
