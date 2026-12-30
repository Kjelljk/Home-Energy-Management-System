"""Heat the controlled heaters did not give (2.29.0, pure Python, unit-tested) – a fireplace, mostly.

A room that gets clearly warmer than its heaters can explain teaches the thermal model nonsense
("the heater is very strong", "the room hardly cools"). Two settings per zone:

* ``empty`` – learn only while the house is empty (Away / Arriving), from some hours after everybody
  left (the fire has burnt out by then);
* ``pause`` – learn always, but stop while such heat is seen and for ``HOLD_H`` hours after it (warm
  walls keep giving heat). The last steps before it was noticed are taken back.

The test is deliberately generous to the heaters: they get 1.5 times the heat response known for the
room, and the room is assumed to lose only half the heat. So a model that is still learning does not
stop itself – but weak extra heat (embers, sun, guests) can go unnoticed."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta

OTHER_HEAT_NONE = "none"
OTHER_HEAT_EMPTY = "empty"
OTHER_HEAT_PAUSE = "pause"
OTHER_HEAT_OPTIONS = (OTHER_HEAT_NONE, OTHER_HEAT_EMPTY, OTHER_HEAT_PAUSE)

EMPTY_AFTER_H = 6.0          # hours after the house became empty before "empty" learns
WINDOW = 4                   # 15-minute steps looked at together
RISE_C = 0.6                 # the room must really get warmer …
EXCESS_C = 0.6               # … by this much more than the heaters explain
KEEP_C = 0.3                 # while paused: this much unexplained heat keeps the pause going
HOLD_H = 4.0
MAX_PAUSE_H = 12.0           # without a new clear rise the pause ends (a wrong model must be able to learn)


@dataclass
class ExternalHeatWatch:
    steps: deque = field(default_factory=lambda: deque(maxlen=WINDOW))        # (rise, excess)
    snapshots: deque = field(default_factory=lambda: deque(maxlen=WINDOW))    # model values before each step
    until: datetime | None = None
    seen: datetime | None = None
    last_heat_kw: float = 0.0

    def active(self, now: datetime) -> bool:
        return self.until is not None and now < self.until

    def observe(self, now: datetime, t_prev: float, t_curr: float, t_ref: float, heat_kw: float, dt_h: float,
                alpha: float, beta: float, seed_alpha: float | None = None, seed_beta: float | None = None) -> bool:
        """One learning step. True when external heat was noticed just now (it was not active before)."""
        was = self.active(now)
        gain = 1.5 * max(float(alpha), float(seed_alpha or alpha))
        loss = 0.5 * min(float(beta), float(seed_beta or beta))
        heat = max(0.0, float(heat_kw), self.last_heat_kw)        # a heater just switched off still gives heat
        self.last_heat_kw = max(0.0, float(heat_kw))
        rise = float(t_curr) - float(t_prev)
        self.steps.append((rise, rise - (gain * heat - loss * (float(t_prev) - float(t_ref))) * dt_h))
        rows = list(self.steps)
        for n in range(1, len(rows) + 1):
            if sum(r for r, _ in rows[-n:]) >= RISE_C and sum(e for _, e in rows[-n:]) >= EXCESS_C:
                self.seen, self.until = now, now + timedelta(hours=HOLD_H)
                self.steps.clear()
                return not was
        if was and self.seen is not None and sum(e for _, e in rows) >= KEEP_C:
            self.until = max(self.until, min(now + timedelta(hours=HOLD_H), self.seen + timedelta(hours=MAX_PAUSE_H)))
        return False

    def snapshot(self, zone) -> None:
        self.snapshots.append((zone.alpha, zone.beta, [list(r) for r in zone.cov_p]))

    def roll_back(self, zone) -> bool:
        """Take back what the model learned in the last steps (they already contained the other heat)."""
        if not self.snapshots or zone.frozen:
            return False
        zone.alpha, zone.beta, zone.cov_p = self.snapshots[0]
        self.snapshots.clear()
        return True
