"""Presence interface (2.15.2): an input_text written by the owner's presence automation.

Each option of the Mode select (Home / Away / Arriving) and of the Occupancy select (Home and
awake / Sleeping / Away) can have a list of input_text states that mean that option. With
*Auto change* on, Power Controller sets the selects when the input_text changes to such a state.
Matching ignores case and surrounding spaces. Within one select a state belongs to one option only.

2.25.0: where the Occupancy comes from (``source``) – *manual* (only by hand), *input* (the
input_text above; what *Auto change* was) or *schedule* (no presence input, e.g. a house used now
and then: the Occupancy select follows the house schedule at every scheduled change; a change by
hand lasts until the next scheduled change).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .const import GridMode, OCCUPANCY_LABELS

PRESENCE_SELECTORS: dict[str, dict[str, str]] = {
    "mode": {m.value: m.value for m in GridMode},
    "occupancy": dict(OCCUPANCY_LABELS),
}
MAX_STATE_LEN = 255          # input_text maximum
MAX_SEEN = 20
SOURCE_MANUAL = "manual"
SOURCE_INPUT = "input"
SOURCE_SCHEDULE = "schedule"
SOURCES = (SOURCE_MANUAL, SOURCE_INPUT, SOURCE_SCHEDULE)


def norm(value: Any) -> str:
    return str(value or "").strip().casefold()


def clean_states(states: list[Any] | None) -> list[str]:
    """Trimmed, non-empty, unique (ignoring case) states in the given order."""
    out: list[str] = []
    for s in states or []:
        v = str(s or "").strip()[:MAX_STATE_LEN]
        if v and norm(v) not in {norm(x) for x in out}:
            out.append(v)
    return out


def schedule_select_state(scheduled: str) -> str:
    """The Occupancy select option for a scheduled state (home office now = Home and awake)."""
    return "home_awake" if scheduled == "home_office" else scheduled


@dataclass
class PresenceSettings:
    source: str = SOURCE_MANUAL
    mapping: dict[str, dict[str, list[str]]] = field(
        default_factory=lambda: {sel: {opt: [] for opt in opts} for sel, opts in PRESENCE_SELECTORS.items()})
    seen: list[str] = field(default_factory=list)     # recent input_text values, newest first

    @property
    def auto(self) -> bool:
        """Auto change from the presence input_text (source *input*)."""
        return self.source == SOURCE_INPUT

    @auto.setter
    def auto(self, value: bool) -> None:
        self.source = SOURCE_INPUT if value else SOURCE_MANUAL

    def set_source(self, source: str) -> None:
        if source not in SOURCES:
            raise ValueError(f"Unknown source {source!r}")
        self.source = source

    def set_states(self, selector: str, option: str, states: list[Any]) -> None:
        if selector not in PRESENCE_SELECTORS:
            raise ValueError(f"Unknown selector {selector!r}")
        if option not in PRESENCE_SELECTORS[selector]:
            raise ValueError(f"Unknown option {option!r} for {selector}")
        new = clean_states(states)
        keys = {norm(s) for s in new}
        sel = self.mapping.setdefault(selector, {})
        for opt in PRESENCE_SELECTORS[selector]:      # one option per state within a select
            sel[opt] = [s for s in sel.get(opt, []) if norm(s) not in keys]
        sel[option] = new

    def match(self, value: Any) -> dict[str, str]:
        """selector -> option for an input_text value ({} when nothing matches)."""
        key = norm(value)
        if not key:
            return {}
        out: dict[str, str] = {}
        for selector, opts in self.mapping.items():
            for opt, states in opts.items():
                if opt in PRESENCE_SELECTORS.get(selector, {}) and key in {norm(s) for s in states}:
                    out[selector] = opt
                    break
        return out

    def remember(self, value: Any) -> None:
        v = str(value or "").strip()[:MAX_STATE_LEN]
        if not v or v.lower() in ("unknown", "unavailable"):
            return
        self.seen = [v] + [s for s in self.seen if norm(s) != norm(v)]
        self.seen = self.seen[:MAX_SEEN]

    def to_dict(self) -> dict[str, Any]:
        return {"auto": self.auto, "source": self.source, "map": {k: {o: list(v) for o, v in opts.items()} for k, opts in self.mapping.items()},
                "seen": list(self.seen)}

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "PresenceSettings":
        ps = cls()
        if not isinstance(data, dict):
            return ps
        src = data.get("source")
        ps.source = src if src in SOURCES else (SOURCE_INPUT if data.get("auto") else SOURCE_MANUAL)
        for sel, opts in (data.get("map") or {}).items():
            if sel in PRESENCE_SELECTORS and isinstance(opts, dict):
                for opt, states in opts.items():
                    if opt in PRESENCE_SELECTORS[sel] and isinstance(states, list):
                        ps.set_states(sel, opt, states)
        ps.seen = clean_states(data.get("seen"))[:MAX_SEEN]
        return ps
