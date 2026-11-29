"""Household status text (pure Python, unit-tested) – 2.14.0.

One short, plain-English text for an everyday dashboard: what is going on in the house that the
people living there notice or need to know. Internal work that nobody should notice (lending,
small setpoint corrections, plan details) is left out on purpose.

Order: alarms and decisions first, then what is running (EV, appliances), then the house mode.
"""
from __future__ import annotations

from datetime import datetime

STATE_MAX = 255           # Home Assistant limit for a state


def fmt_duration(hours: float) -> str:
    """0.05 -> '3 min', 2.17 -> '2 h 10 min', 1.0 -> '1 h'."""
    minutes = max(1, int(round(max(0.0, float(hours)) * 60)))
    h, m = divmod(minutes, 60)
    if not h:
        return f"{m} min"
    return f"{h} h {m} min" if m else f"{h} h"


def fmt_at(ts: datetime, now: datetime) -> str:
    """'06:40', or 'Tue 06:40' when it is not today."""
    hhmm = f"{ts.hour:02d}:{ts.minute:02d}"
    return hhmm if ts.date() == now.date() else f"{ts.strftime('%a')} {hhmm}"


def build_status(facts: dict, now: datetime) -> list[dict]:
    """``facts`` (all keys optional):
    safe_mode, limiting (bool), step_pending_kw, mode ('Home'|'Away'|'Arriving'), arrival (datetime),
    evs [{name, charging, kw, plugged, finish, next_start, target_reached}],
    appliances [{name, state_class, program, start_at, finish_at}],
    simple [{name, running, remaining_min}], hotwater [{name, safe_mode}].
    Returns [{"icon", "text", "level"}] with level 'alarm' | 'decision' | 'info'."""
    out: list[dict] = []

    def add(icon: str, text: str, level: str = "info") -> None:
        out.append({"icon": icon, "text": text, "level": level})

    if facts.get("safe_mode"):
        add("mdi:transmission-tower-off", "Safe mode: the electricity meter is not reporting – consumption is limited.", "alarm")
    for hw in facts.get("hotwater", []):
        if hw.get("safe_mode"):
            add("mdi:water-boiler-alert", f"{hw['name']}: no temperature reading – heating to be safe.", "alarm")
    if facts.get("limiting"):
        add("mdi:gauge-full", "Power is limited to stay within the capacity step – heating and charging are reduced for now.", "alarm")
    if facts.get("step_pending_kw"):
        add("mdi:stairs-up", f"Capacity step: your approval is needed for the {facts['step_pending_kw']:g} kW step "
                             "(Power Controller panel).", "decision")

    for ev in facts.get("evs", []):
        name, fin = ev["name"], ev.get("finish")
        done = f", done in {fmt_duration((fin - now).total_seconds() / 3600)} (at {fmt_at(fin, now)})" if fin and fin > now else ""
        short = "" if ev.get("target_reached", True) else " – the target will not be reached in time"
        if ev.get("charging"):
            add("mdi:ev-station", f"{name} is charging at {float(ev.get('kw') or 0):.1f} kW{done}{short}.")
        elif ev.get("plugged") and ev.get("next_start"):
            fin_txt = f", done at {fmt_at(fin, now)}" if fin else ""
            add("mdi:ev-plug-type2", f"{name} is plugged in – charging starts at {fmt_at(ev['next_start'], now)}{fin_txt}{short}.")

    for ap in facts.get("appliances", []):
        name, prog = ap["name"], ap.get("program")
        p = f" ({prog})" if prog else ""
        cls = ap.get("state_class")
        fin, start = ap.get("finish_at"), ap.get("start_at")
        if cls == "running":
            when = f" – done in {fmt_duration((fin - now).total_seconds() / 3600)} (at {fmt_at(fin, now)})" if fin and fin > now else ""
            add("mdi:washing-machine", f"{name} is running{p}{when}.")
        elif cls == "delayed" and start:
            add("mdi:timer-sand", f"{name} starts at {fmt_at(start, now)}{p}.")
        elif cls == "finished":
            add("mdi:check-circle-outline", f"{name} has finished.")

    for sa in facts.get("simple", []):
        if sa.get("running"):
            left = f" (about {max(1, int(sa['remaining_min']))} min left)" if sa.get("remaining_min") else ""
            add("mdi:coffee-maker-outline", f"{sa['name']} is on{left}.")

    mode = facts.get("mode")
    arr = facts.get("arrival")
    if mode == "Away":
        add("mdi:home-export-outline", "Away – the house is kept at the out-of-town temperature"
                                       + (f" until the warm-up for {fmt_at(arr, now)}." if arr else "."))
    elif mode == "Arriving" and arr:
        add("mdi:home-import-outline", f"Arriving – the house is warmed up for {fmt_at(arr, now)}.")
    return out


def summarize(lines: list[dict]) -> str:
    """The sensor state: the sentences in order, cut at a whole sentence to fit 255 characters."""
    if not lines:
        return "All normal."
    text = ""
    for ln in lines:
        nxt = f"{text} {ln['text']}".strip()
        if len(nxt) > STATE_MAX:
            break
        text = nxt
    return text or lines[0]["text"][: STATE_MAX - 1] + "…"
