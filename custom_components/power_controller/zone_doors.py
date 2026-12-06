"""Doors and windows of thermal zones (2.23.0) – pure Python, unit-tested.

* **Outdoor openings** (a zone's window/door sensors): open -> the zone's learning pauses; open longer
  than the eco-hold delay -> the zone's heaters are held at eco.
* **Inner doors** between two zones (one door, defined once, belongs to both): open -> heat flows
  between the zones only if their temperatures differ. Within INNER_DOOR_DT_C learning carries on;
  above it, or with a temperature unknown, learning pauses in BOTH zones.
"""
from __future__ import annotations

INNER_DOOR_DT_C = 1.0


def parse_doors(raw, zone_ids=None) -> list[dict]:
    """Clean list of inner doors [{"sensor": "binary_sensor.x", "zones": [a, b]}]. With ``zone_ids``
    the doors are validated (ValueError on a bad entry): a binary_sensor, two different known zones,
    each sensor once."""
    out, seen = [], set()
    for d in raw or []:
        if not isinstance(d, dict):
            if zone_ids is not None:
                raise ValueError("A door needs a sensor and two zones")
            continue
        sensor = str(d.get("sensor") or "").strip()
        zones = [str(z) for z in (d.get("zones") or []) if z]
        ok = sensor.startswith("binary_sensor.") and len(zones) == 2 and zones[0] != zones[1]
        if zone_ids is not None:
            if not ok:
                raise ValueError(f"{sensor or 'A door'}: choose a door sensor and two different zones")
            unknown = [z for z in zones if z not in zone_ids]
            if unknown:
                raise ValueError(f"{sensor}: unknown zone {unknown[0]}")
            if sensor in seen:
                raise ValueError(f"{sensor} is listed twice")
        elif not ok:
            continue
        seen.add(sensor)
        out.append({"sensor": sensor, "zones": zones[:2]})
    return out


def outer_sensors(zone_sensors: list[str], doors: list[dict]) -> list[str]:
    """A zone's outdoor openings: its window/door sensors except those defined as inner doors."""
    inner = {d["sensor"] for d in doors}
    return [s for s in zone_sensors if s not in inner]


def zone_doors(zid: str, doors: list[dict]) -> list[tuple[str, str]]:
    """(sensor, neighbouring zone) for every inner door of ``zid``."""
    return [(d["sensor"], d["zones"][1] if d["zones"][0] == zid else d["zones"][0]) for d in doors if zid in d["zones"]]


def learning_block(outer_open: list[str], inner_open: list[tuple[str, str, float | None]],
                   own_temp: float | None, dt_c: float = INNER_DOOR_DT_C) -> str | None:
    """Why the zone must not learn now, or None. ``inner_open``: (door name, neighbour name,
    neighbour temperature) for each OPEN inner door."""
    if outer_open:
        return f"{', '.join(outer_open)} open"
    for name, other, t_other in inner_open:
        if own_temp is None or t_other is None:
            return f"{name} open to {other} (temperature unknown)"
        if abs(own_temp - t_other) > dt_c:
            return f"{name} open to {other} ({abs(own_temp - t_other):.1f} °C difference)"
    return None


def window_hold(open_for_s: list[float], delay_s: float) -> bool:
    """Hold at eco: an outdoor opening has been open at least ``delay_s`` (0 = the hold is off)."""
    return delay_s > 0 and any(s >= delay_s for s in open_for_s)
