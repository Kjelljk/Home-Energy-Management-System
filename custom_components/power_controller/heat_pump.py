"""COP of a heat pump over the outdoor temperature (2.30.0).

The owner enters the COP values of the data sheet (test points of EN 14825). Between two points the COP is
a straight line, above the warmest it stays the same, and below the coldest the fall goes on (never below 1).
The heat a room gets is electric power x share x COP, in the plan and in the learning."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

COP_POINTS: dict[str, float] = {          # config key -> outdoor temperature °C
    "cop_minus15": -15.0, "cop_minus7": -7.0, "cop_plus2": 2.0, "cop_plus7": 7.0, "cop_plus12": 12.0}
COP_MIN, COP_MAX = 1.0, 10.0


@dataclass(frozen=True)
class CopCurve:
    points: tuple[tuple[float, float], ...]        # ((outdoor °C, COP), …), coldest first

    @classmethod
    def from_config(cls, d: dict[str, Any]) -> CopCurve | None:
        """None when no value is entered (a direct electric heater, or a heat pump without a table)."""
        pts = []
        for key, t in COP_POINTS.items():
            try:
                val = float(d.get(key))
            except (TypeError, ValueError):
                continue
            if val > 0:
                pts.append((t, max(COP_MIN, min(COP_MAX, val))))
        return cls(tuple(sorted(pts))) if pts else None

    def at(self, t_out: float) -> float:
        p, t = self.points, float(t_out)
        if t >= p[-1][0]:
            return p[-1][1]
        if len(p) == 1:
            return p[0][1]
        i = next((k for k in range(1, len(p)) if t <= p[k][0]), len(p) - 1)
        (t0, c0), (t1, c1) = p[i - 1], p[i]
        cop = c0 + (c1 - c0) * (t - t0) / (t1 - t0)
        if t < p[0][0]:
            cop = min(cop, c0)                     # colder than the table: never better than its coldest point
        return max(COP_MIN, min(COP_MAX, cop))


def heat_per_kw(coefficient: float, curve: CopCurve | None, t_out: float) -> float:
    """Heat (kW) to the room per kW of electricity. With a table the heating coefficient is only the share
    that warms this room (at most 1), so a coefficient used as a fixed COP is not counted twice."""
    return float(coefficient) if curve is None else min(1.0, float(coefficient)) * curve.at(t_out)
