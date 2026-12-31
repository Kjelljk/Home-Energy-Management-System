"""A heated floor in a room that other heaters heat too (2.30.1, pure Python, unit-tested).

One room has one temperature, one heat loss and one heat storage, whatever heats it. A floor heater whose
thermostat measures the FLOOR keeps that floor at its own temperature, so it never describes the room: its
heat counts in the room's model, and the other heaters give the rest. What the plan must know about it is
how much power holding the floor takes. The floor gives heat to the room above it, and loses heat down and
out: a floor that is colder than the room still needs power. Both are learned from the measured power:

    power = up x (floor - room) + down x (floor - outdoors) + what warms the floor itself
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field

START_UP = 0.10                # x nominal power, kW per °C the floor is warmer than the room
START_DOWN = 0.015             # x nominal power, kW per °C the floor is warmer than outdoors
STORE_KWH_PER_C = 0.30         # x nominal power: the heat it takes to warm the floor itself 1 °C
MAX_UP, MAX_DOWN = 0.8, 0.2    # x nominal power
WINDOW_H = 1.0                 # one measurement: long enough for an on/off thermostat to average out
MAX_STEP_H = 0.25              # a longer gap in the readings starts a new measurement
MEMORY_H = 96.0                # older measurements fade away
PRIOR = (3.0 * 4.0 ** 2, 3.0 * 25.0 ** 2)      # the start values count as 3 hours at 4 °C over the room, 25 °C over outdoors


@dataclass
class FloorModel:
    """Learned heat loss of the floor, up to the room and down / out."""

    sums: list[float] = field(default_factory=lambda: [0.0] * 5)      # weighted: aa, ab, bb, ay, by
    _window: list[float] | None = None                                # hours, kWh, °C·h over room, over outdoors, floor at start

    def update(self, kw: float, floor_c: float, room_c: float, out_c: float, hours: float, nominal_kw: float) -> None:
        if not 0.0 < hours <= MAX_STEP_H:
            self._window = None
            return
        w = self._window = self._window or [0.0, 0.0, 0.0, 0.0, float(floor_c)]
        w[0] += hours
        w[1] += max(0.0, float(kw)) * hours
        w[2] += (float(floor_c) - float(room_c)) * hours
        w[3] += (float(floor_c) - float(out_c)) * hours
        if w[0] < WINDOW_H - 1e-9:
            return
        a, b = w[2], w[3]
        y = w[1] - STORE_KWH_PER_C * max(0.05, float(nominal_kw)) * (float(floor_c) - w[4])
        keep = math.exp(-w[0] / MEMORY_H)
        self.sums = [s * keep + x for s, x in zip(self.sums, (a * a, a * b, b * b, a * y, b * y))]
        self._window = None

    def params(self, nominal_kw: float) -> tuple[float, float]:
        """(up, down) in kW per °C: the start values, moved as far as the measurements show."""
        nom = max(0.05, float(nominal_kw))
        up0, down0 = START_UP * nom, START_DOWN * nom
        aa, ab, bb, ay, by = self.sums
        aa, bb, ay, by = aa + PRIOR[0], bb + PRIOR[1], ay + PRIOR[0] * up0, by + PRIOR[1] * down0
        det = aa * bb - ab * ab
        up, down = (ay * bb - by * ab) / det, (by * aa - ay * ab) / det
        if up < 0.0:
            up, down = 0.0, by / bb
        elif down < 0.0:
            up, down = ay / aa, 0.0
        return max(0.0, min(MAX_UP * nom, up)), max(0.0, min(MAX_DOWN * nom, down))

    def hold_kw(self, floor_c: float, room_c: float, out_c: float, nominal_kw: float) -> float:
        """The power that keeps the floor at ``floor_c``."""
        up, down = self.params(nominal_kw)
        return max(0.0, min(float(nominal_kw), up * (floor_c - room_c) + down * (floor_c - out_c)))


def _coeffs(nominal_kw: float, up: float, down: float, dt: float) -> tuple[float, float, float, float]:
    p_nom = max(0.05, float(nominal_kw))
    ua = max(1e-3 * p_nom, float(up) + float(down))
    return p_nom, ua, float(down) / ua, math.exp(-ua * dt / (STORE_KWH_PER_C * p_nom))


def hold_floor(targets: Sequence[float], floor_c: float, room_c: Sequence[float], out_c: Sequence[float],
               nominal_kw: float, up: float, down: float, dt: float) -> tuple[list[float], list[float]]:
    """(power per slot, floor temperature at the end of each slot) of a thermostat keeping the floor at ``targets``."""
    p_nom, ua, share, decay = _coeffs(nominal_kw, up, down, dt)
    power, temps, floor = [], [], float(floor_c)
    for target, room, out in zip(targets, room_c, out_c):
        ref = float(room) + share * (float(out) - float(room))
        kw = max(0.0, min(p_nom, ua * ((float(target) - floor * decay) / (1.0 - decay) - ref)))
        steady = ref + kw / ua
        floor = steady + (floor - steady) * decay
        power.append(kw)
        temps.append(floor)
    return power, temps


def floor_temps(power: Sequence[float], floor_c: float, room_c: Sequence[float], out_c: Sequence[float],
                nominal_kw: float, up: float, down: float, dt: float) -> list[float]:
    """The floor's temperature with the power the plan gave it."""
    _p, ua, share, decay = _coeffs(nominal_kw, up, down, dt)
    temps, floor = [], float(floor_c)
    for kw, room, out in zip(power, room_c, out_c):
        steady = float(room) + share * (float(out) - float(room)) + float(kw) / ua
        floor = steady + (floor - steady) * decay
        temps.append(floor)
    return temps
