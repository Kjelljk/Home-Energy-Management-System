"""Household status text (pure Python, unit-tested) – 2.14.0, Norwegian Nynorsk since 2.16.0.

One short text for an everyday dashboard (the owner's main dashboard is in Nynorsk, so this sensor
is the one part of the integration that is not in English): what is going on in the house that the
people living there notice or need to know. Internal work that nobody should notice (lending,
small setpoint corrections, plan details) is left out on purpose.

Order: alarms and decisions first, then what is running (EV, appliances), then the house mode.
"""
from __future__ import annotations

from datetime import datetime

STATE_MAX = 255           # Home Assistant limit for a state
ALL_NORMAL = ""          # 2.23.1: nothing to tell → empty state (was "Alt normalt.")
WEEKDAYS_NN = ("mån.", "tys.", "ons.", "tor.", "fre.", "lau.", "sun.")


# 2.17.2: device names are typed in English in the integration; the status text uses the Nynorsk
# word for the common ones. A device's own *Name in the status text* always wins (coordinator).
NN_NAMES = {
    "dishwasher": "Oppvaskmaskin", "washing machine": "Vaskemaskin", "washer": "Vaskemaskin",
    "washer dryer": "Vaske-tørkemaskin", "washer-dryer": "Vaske-tørkemaskin",
    "dryer": "Tørketrommel", "tumble dryer": "Tørketrommel", "oven": "Steikeomn", "cooker": "Komfyr",
    "stove": "Komfyr", "hob": "Koketopp", "microwave": "Mikrobølgjeomn", "coffee maker": "Kaffitraktar",
    "coffee machine": "Kaffimaskin", "kettle": "Vasskokar", "ev charger": "Elbillader",
    "car charger": "Elbillader", "charger": "Ladar", "electric car": "Elbil", "ev": "Elbil", "car": "Bil",
    "hot water tank": "Varmtvassberedar", "water heater": "Varmtvassberedar", "hot water": "Varmtvatn",
    "boiler": "Varmtvassberedar", "heat pump": "Varmepumpe", "heater": "Omn", "panel heater": "Panelomn",
    "floor heating": "Golvvarme", "sauna": "Badstove", "freezer": "Frysar", "fridge": "Kjøleskap",
    "refrigerator": "Kjøleskap", "pool pump": "Bassengpumpe", "controllable switch": "Styrbar brytar",
}
# common program words (Home Connect and similar), replaced as whole words
NN_PROGRAM_WORDS = {
    "cotton": "Bomull", "cottons": "Bomull", "synthetics": "Syntetisk", "synthetic": "Syntetisk",
    "easy care": "Lettstell", "easycare": "Lettstell", "mix": "Blanda", "mixed": "Blanda", "wool": "Ull",
    "delicates": "Finvask", "delicate": "Finvask", "quick": "Hurtig", "intensive": "Intensiv",
    "rinse": "Skylling", "pre-rinse": "Forskylling", "spin": "Sentrifugering", "glass": "Glas",
    "night": "Natt", "silence": "Stille", "shirts": "Skjorter", "towels": "Handklede", "bedding": "Sengetøy",
}


def nn_name(name: str) -> str:
    """'Dishwasher' -> 'Oppvaskmaskin'; names that are not known are kept as they are."""
    return NN_NAMES.get(str(name or "").strip().casefold(), str(name or ""))


def nn_program(program: str | None) -> str | None:
    """'Cotton 40 °C' -> 'Bomull 40 °C' (known words only; own program names are kept)."""
    import re

    if not program:
        return program
    out = str(program)
    for en, nn in sorted(NN_PROGRAM_WORDS.items(), key=lambda kv: -len(kv[0])):
        out = re.sub(rf"(?<![\w-]){re.escape(en)}(?![\w-])", nn, out, flags=re.IGNORECASE)
    return out


def fmt_duration(hours: float) -> str:
    """0.05 -> '3 min', 2.17 -> '2 t 10 min', 1.0 -> '1 t'."""
    minutes = max(1, int(round(max(0.0, float(hours)) * 60)))
    h, m = divmod(minutes, 60)
    if not h:
        return f"{m} min"
    return f"{h} t {m} min" if m else f"{h} t"


def fmt_at(ts: datetime, now: datetime) -> str:
    """'kl. 06:40', or 'tys. kl. 06:40' when it is not today."""
    hhmm = f"kl. {ts.hour:02d}:{ts.minute:02d}"
    return hhmm if ts.date() == now.date() else f"{WEEKDAYS_NN[ts.weekday()]} {hhmm}"


def fmt_kw(kw: float) -> str:
    """7.2 -> '7,2' (Norwegian decimal comma)."""
    return f"{float(kw or 0):.1f}".replace(".", ",")


def build_status(facts: dict, now: datetime) -> list[dict]:
    """``facts`` (all keys optional):
    safe_mode, limiting (False | 'fuse' | 'hour'), step_pending_kw, mode ('Home'|'Away'|'Arriving'), arrival (datetime),
    evs [{name, charging, kw, plugged, finish, next_start, target_reached}],
    appliances [{name, state_class, program, start_at, finish_at}],
    simple [{name, running, remaining_min}], hotwater [{name, safe_mode, legionella_due}],
    problems [{name, kind 'cold'|'dead'}].
    Returns [{"icon", "text", "level"}] with level 'alarm' | 'decision' | 'info'."""
    out: list[dict] = []

    def add(icon: str, text: str, level: str = "info") -> None:
        out.append({"icon": icon, "text": text, "level": level})

    if facts.get("safe_mode"):
        add("mdi:transmission-tower-off", "Tryggleiksmodus: straummålaren rapporterer ikkje – forbruket er avgrensa.", "alarm")
    for hw in facts.get("hotwater", []):
        if hw.get("safe_mode"):
            add("mdi:water-boiler-alert", f"{hw['name']}: manglar temperaturmåling – varmar opp for tryggleiks skuld.", "alarm")
        elif hw.get("legionella_due"):               # 2.30.0
            add("mdi:shield-alert", f"{hw['name']}: legionellasyklusen er ikkje fullført – vent med å bruke varmtvatn.", "alarm")
    if facts.get("limiting") == "fuse":               # 2.31.0: the fuse is not the capacity step
        add("mdi:gauge-full", "Ein fase på hovudsikringa er overbelasta – forbruket blir redusert no.", "alarm")
    elif facts.get("limiting"):
        add("mdi:gauge-full", "Effekten er avgrensa for å halde seg innanfor kapasitetstrinnet – oppvarming og lading "
                              "er redusert no.", "alarm")
    if facts.get("step_pending_kw"):
        add("mdi:stairs-up", f"Kapasitetstrinn: du må godkjenne trinnet på {facts['step_pending_kw']:g} kW "
                             "(Power Controller-panelet).", "decision")

    for p in facts.get("problems", []):            # 2.29.0
        if p["kind"] == "dead":
            add("mdi:radiator-off", f"{p['name']} skal varme, men brukar ikkje straum.", "alarm")
        else:
            add("mdi:thermometer-alert", f"{p['name']}: når ikkje ønskt temperatur i tide.", "alarm")

    for ev in facts.get("evs", []):
        name, fin = ev["name"], ev.get("finish")
        done = f", ferdig om {fmt_duration((fin - now).total_seconds() / 3600)} ({fmt_at(fin, now)})" if fin and fin > now else ""
        short = "" if ev.get("target_reached", True) else " – målet blir ikkje nådd i tide"
        if ev.get("charging"):
            add("mdi:ev-station", f"{name} ladar med {fmt_kw(ev.get('kw'))} kW{done}{short}.")
        elif ev.get("plugged") and ev.get("next_start"):
            fin_txt = f", ferdig {fmt_at(fin, now)}" if fin else ""
            add("mdi:ev-plug-type2", f"{name} er kopla til – ladinga startar {fmt_at(ev['next_start'], now)}{fin_txt}{short}.")

    for ap in facts.get("appliances", []):
        name, prog = ap["name"], nn_program(ap.get("program"))
        p = f" ({prog})" if prog else ""
        cls = ap.get("state_class")
        fin, start = ap.get("finish_at"), ap.get("start_at")
        if cls == "running" and ap.get("held"):           # 2.31.0: the limiter's pause
            add("mdi:washing-machine", f"{name} er sett på pause{p} – held fram når det er ledig kapasitet.")
        elif cls == "running" and ap.get("paused"):
            add("mdi:washing-machine", f"{name} står på pause{p}.")
        elif cls == "running":
            when = f" – ferdig om {fmt_duration((fin - now).total_seconds() / 3600)} ({fmt_at(fin, now)})" if fin and fin > now else ""
            add("mdi:washing-machine", f"{name} går{p}{when}.")
        elif cls == "delayed" and start:
            add("mdi:timer-sand", f"{name} startar {fmt_at(start, now)}{p}.")
        elif cls == "finished":
            add("mdi:check-circle-outline", f"{name} er ferdig.")

    for sa in facts.get("simple", []):
        if sa.get("running"):
            left = f" (om lag {max(1, int(sa['remaining_min']))} min att)" if sa.get("remaining_min") else ""
            add("mdi:coffee-maker-outline", f"{sa['name']} er på{left}.")

    mode = facts.get("mode")
    arr = facts.get("arrival")
    if mode == "Away":
        add("mdi:home-export-outline", "Borte – huset blir halde på bortetemperatur"
                                       + (f" til oppvarminga før {fmt_at(arr, now)}." if arr else "."))
    elif mode == "Arriving" and arr:
        add("mdi:home-import-outline", f"Kjem heim – huset blir varma opp til {fmt_at(arr, now)}.")
    return out


def summarize(lines: list[dict]) -> str:
    """The sensor state: the sentences in order, cut at a whole sentence to fit 255 characters."""
    if not lines:
        return ALL_NORMAL
    text = ""
    for ln in lines:
        nxt = f"{text} {ln['text']}".strip()
        if len(nxt) > STATE_MAX:
            break
        text = nxt
    return text or lines[0]["text"][: STATE_MAX - 1] + "…"
