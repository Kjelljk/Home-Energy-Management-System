"""Heater mode and fan speed while Power Controller controls a heater (2.18.0).

The owner's rules:
* While a heater is committed, Power Controller may set its mode (e.g. *heat*) and fan speed
  (e.g. *auto*) – the "normal" values chosen per device.
* Someone may set the fan to *low* / *silent* (noise) or change the mode by hand. That is allowed
  to stay – as long as the room keeps its temperature.
* If the room falls clearly below its target while the heater is not in its normal mode / fan,
  Power Controller sets them back and sends a warning.
* Every night (at a set hour) the normal mode and fan are set again on every committed heater.
* While a heater is in another mode / fan, the room's thermal model does not learn (the heat it
  delivers is not what the model assumes).

Pure functions here; the coordinator does the timing and the service calls.
"""
from __future__ import annotations

from typing import Any

SHORTFALL_MINUTES = 30          # the room must be too cold this long before Power Controller acts
DEFAULT_HVAC_MODE = "heat"
DEFAULT_FAN_MODE = "auto"


def match_option(wanted: str | None, options: Any) -> str | None:
    """The device's own spelling of ``wanted`` (case-insensitive), or None if it has no such option."""
    w = str(wanted or "").strip().casefold()
    if not w or not isinstance(options, (list, tuple)):
        return None
    return next((o for o in options if str(o).casefold() == w), None)


def normal_modes(hvac_wanted: str | None, fan_wanted: str | None, attrs: dict) -> tuple[str | None, str | None]:
    """(mode, fan) Power Controller keeps the heater in – each None when not set or not supported."""
    return (match_option(hvac_wanted, attrs.get("hvac_modes")),
            match_option(fan_wanted, attrs.get("fan_modes")))


def deviations(state: str | None, attrs: dict, hvac: str | None, fan: str | None) -> list[str]:
    """What differs from normal right now: [] or e.g. ["fan"], ["mode", "fan"]."""
    out = []
    if hvac and str(state or "") != hvac:
        out.append("mode")
    if fan and str(attrs.get("fan_mode") or "") != fan:
        out.append("fan")
    return out


def describe(state: str | None, attrs: dict, devs: list[str]) -> str:
    """'mode Off' / 'fan Low' / 'mode Cool, fan Silent' for messages."""
    nice = lambda v: str(v or "?").replace("_", " ").capitalize()  # noqa: E731
    parts = []
    if "mode" in devs:
        parts.append(f"mode {nice(state)}")
    if "fan" in devs:
        parts.append(f"fan {nice(attrs.get('fan_mode'))}")
    return ", ".join(parts)
