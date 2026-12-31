"""A heated floor in a room that other heaters heat too (2.30.1, pure Python, unit-tested).

One room has one temperature, one heat loss and one heat storage, whatever heats it. A floor heater whose
thermostat measures the FLOOR keeps that floor at its own temperature, so it never describes the room: its
heat counts in the room's model, and the other heaters give the rest. What the plan must know about it is
how much power holding the floor takes. That follows how much warmer the floor is than the room (kW per °C),
learned from the measured power; before that, full power is taken to hold the floor 10 °C above the room."""
from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

START_KW_PER_C = 0.10          # x nominal power
STORE_KWH_PER_C = 0.25         # x nominal power: the heat it takes to warm the floor itself 1 °C
MEMORY_H = 48.0                # older measurements fade away
MIN_DEGREE_HOURS = 12.0        # measured before the learned value counts (e.g. 4 °C warmer than the room for 3 h)
RANGE = (0.25, 8.0)            # allowed: this many times the start value


@dataclass
class FloorRate:
    """Learned power per °C the floor is warmer than the room."""

    kwh: float = 0.0
    degree_h: float = 0.0

    def update(self, kw: float, floor_c: float, room_c: float, hours: float) -> None:
        if not 0.0 < hours <= 1.0:
            return
        keep = math.exp(-hours / MEMORY_H)
        self.kwh = self.kwh * keep + max(0.0, float(kw)) * hours
        self.degree_h = self.degree_h * keep + max(0.0, float(floor_c) - float(room_c)) * hours

    def kw_per_c(self, nominal_kw: float) -> float:
        start = START_KW_PER_C * max(0.05, float(nominal_kw))
        if self.degree_h < MIN_DEGREE_HOURS:
            return start
        return max(RANGE[0] * start, min(RANGE[1] * start, self.kwh / self.degree_h))


def hold_floor(targets: Sequence[float], floor_c: float, room_c: Sequence[float], nominal_kw: float,
               kw_per_c: float, dt: float) -> tuple[list[float], list[float]]:
    """(power per slot, floor temperature at the end of each slot) of a thermostat keeping the floor at ``targets``."""
    p_nom, ua = max(0.05, float(nominal_kw)), max(1e-4, float(kw_per_c))
    decay = math.exp(-ua * dt / (STORE_KWH_PER_C * p_nom))
    power, temps, floor = [], [], float(floor_c)
    for target, room in zip(targets, room_c):
        need = ua * ((float(target) - floor * decay) / (1.0 - decay) - float(room))
        kw = max(0.0, min(p_nom, need))
        steady = float(room) + kw / ua
        floor = steady + (floor - steady) * decay
        power.append(kw)
        temps.append(floor)
    return power, temps


def floor_temps(power: Sequence[float], floor_c: float, room_c: Sequence[float], nominal_kw: float,
                kw_per_c: float, dt: float) -> list[float]:
    """The floor's temperature with the power the plan gave it."""
    ua = max(1e-4, float(kw_per_c))
    decay = math.exp(-ua * dt / (STORE_KWH_PER_C * max(0.05, float(nominal_kw))))
    out, floor = [], float(floor_c)
    for kw, room in zip(power, room_c):
        steady = float(room) + float(kw) / ua
        floor = steady + (floor - steady) * decay
        out.append(floor)
    return out
