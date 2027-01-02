"""Household appliances that can be started from the card (2.31.0): reads the machine and sends the commands.

A mixin for the coordinator, without Home Assistant imports. appliance_control.py knows which entities do what and
when a program should run. Power Controller never starts a machine by itself: everything here begins with a user's tap,
or with an action in the user's own automation. (The limiters may pause a running program: appliance_limiter.py.)"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
import logging
from typing import Any

from .appliance_control import (
    DELAY_FINISH_CLOCK, DELAY_FINISH_S, DELAY_START_S, DISHWASHER, HC_DIAL_FIELDS, MAX_DELAY_H, MIN_DELAY_S, PLATFORM_HC,
    PLATFORM_LT, WHEN_CHEAPEST, WHEN_FINISH, WHEN_NOW, WHENS, Control, cheapest_start, choose_start, detect, find_program,
    later, next_clock, run_cost, seconds_until,
)
from .appliance_model import (
    ApplianceModel, classify, norm, parse_duration_h, parse_timestamp, pretty_program, pretty_temperature, program_key,
    split_key,
)
from .const import CONF_APPLIANCE_DEVICE, GridMode
from .occupancy import OCCUPIED_STATES

_LOGGER = logging.getLogger(__name__)

POLL_S = 0.5
ACCEPT_S = 180          # the machine must show the new start within this time
ERROR_HOURS = 12        # how long "did not start" is shown
DIALS = (("temperature", "Temperature"), ("spin", "Spin"), ("rinses", "Rinses"), ("dry_level", "Dryness"))
NO_STATE = ("unknown", "unavailable")
SUPER_60_H = 2 + 25 / 60        # typical time of a dishwasher's Super 60, until one is measured


class ApplianceActions:
    """Needs from the coordinator: hass, appliances, device_cfg, _safe_call, schedule_save, async_request_refresh."""

    def appliance_id(self, device: str) -> str:
        """An action may name the machine by its id or by its name in Power Controller."""
        if device in self.device_entries:
            return device
        want = str(device).strip().lower()
        hits = [e for e, entry in self.device_entries.items() if entry.title.strip().lower() == want and e in self.appliances]
        if len(hits) != 1:
            raise ValueError(f"Power Controller has {'several machines' if hits else 'no machine'} called {device}")
        return hits[0]

    # ------------------------------------------------------------------ the machine's entities
    def appliance_control(self, eid: str) -> Control | None:
        """What can be done with this machine; None when Power Controller only reads it."""
        dev = self.device_cfg(eid).get(CONF_APPLIANCE_DEVICE)
        if not dev:
            return None
        now = self._local_now()
        seen = self._appl_controls.get(eid)
        if seen is None or seen[0] != dev or not 0 <= (now - seen[1]).total_seconds() < 60:
            try:
                seen = (dev, now, detect(self._appliance_entities(dev)))
            except Exception:  # noqa: BLE001
                _LOGGER.debug("Could not read the entities of device %s", dev, exc_info=True)
                return seen[2] if seen else None
            self._appl_controls[eid] = seen
        return seen[2]

    def _appl_state(self, ctl: Control, role: str):
        ent = ctl.roles.get(role)
        st = self.hass.states.get(ent) if ent else None
        return st if st is not None and st.state not in NO_STATE else None

    def _appl_options(self, entity_id: str | None, known: tuple[str, ...] = ()) -> list[str]:
        st = self.hass.states.get(entity_id) if entity_id else None
        return [str(x) for x in ((st.attributes.get("options") if st is not None else None) or known)]

    def _appl_programs(self, ctl: Control) -> tuple[str, ...]:
        return tuple(self._appl_options(ctl.roles.get("selected_program"), ctl.programs))

    async def _async_appliance_names(self, platform: str) -> None:
        """The integration's own names for programs and choices, once per start of Home Assistant."""
        try:
            from homeassistant.helpers.translation import async_get_translations

            self._appl_names[platform] = dict(await async_get_translations(
                self.hass, self.hass.config.language, "entity", {platform}))
        except Exception:  # noqa: BLE001 – readable names are made from the keys instead
            _LOGGER.debug("No names from %s", platform, exc_info=True)

    def _appl_name(self, ctl: Control, domain: str, key: str, value: str) -> str | None:
        return (self._appl_names.get(ctl.platform) or {}).get(f"component.{ctl.platform}.entity.{domain}.{key}.state.{value}")

    def _appl_choice_name(self, ctl: Control, role: str, value: str) -> str:
        name = self._appl_name(ctl, "select", ctl.keys.get(ctl.roles.get(role) or "", ""), value)
        if name:
            return name
        if role == "temperature":
            return pretty_temperature(value) or value
        return pretty_program(str(value).rsplit("enum_type_", 1)[-1]) or value

    def appliance_device_missing(self, eid: str) -> str | None:
        """The chosen device gives nothing any more, e.g. when its integration was disabled or set up again."""
        dev = self.device_cfg(eid).get(CONF_APPLIANCE_DEVICE)
        if not dev:
            return None
        try:
            if self._appliance_entities(dev):
                return None
        except Exception:  # noqa: BLE001
            return None
        return "The chosen Home Assistant device has no entities in use. Choose the device again in the settings of this machine."

    # ------------------------------------------------------------------ status
    def _control_status(self, eid: str, ctl: Control, now: datetime) -> dict[str, Any]:
        model: ApplianceModel | None = self.appliances.get(eid)
        st = lambda role: self._appl_state(ctl, role)  # noqa: E731
        num = lambda s_: _float(s_.state) if s_ is not None else None  # noqa: E731
        op, phase = st("operation_state"), st("phase")
        raw = op.state if op else None
        n, p = norm(raw), norm(phase.state) if phase else ""
        in_run = bool(model and model.run_start)
        machine = classify(raw)
        if p == "delaywash" and n == "active":
            machine = "delayed"
        elif p == "finish":
            machine = "finished"
        paused = n in ("pause", "paused") and (in_run or ctl.platform == PLATFORM_HC)
        attention = n == "actionrequired" and in_run
        if paused or attention or (raw is None and in_run):       # still the same run
            machine = "running"
        own = model.sent if model else None
        sent = {k: datetime.fromisoformat(own[k]) for k in ("start_at", "finish_at", "set_at")} if own else {}
        cls, pending = machine, False
        if own and machine in ("idle", "finished"):
            if raw is None and own.get("seen"):        # no contact: the machine still waits with the start it was given
                cls = "delayed" if seconds_until(sent["start_at"], now) > -900 else machine
            elif not own.get("seen") and (now - sent["set_at"]).total_seconds() < ACCEPT_S:
                cls, pending = "delayed", True
        active, selected, temp = st("active_program"), st("selected_program"), st("temperature")
        base = (active or selected).state if active or selected else None
        if own and (pending or base is None) and cls == "delayed":
            program = own["key"]
        else:
            program = program_key(base, temp.state if temp else None)
        stats = model.stats(program) if model else None
        hours = stats.duration_h if stats else 0.0
        fin = st("finish_at")
        reported = parse_timestamp(fin.state, now) if fin else None
        if reported is not None:
            reported = reported.astimezone(now.tzinfo)
        rem = st("remaining")
        rest = parse_duration_h(rem.state, rem.attributes.get("unit_of_measurement")) if rem else None
        start_at = finish_at = remaining_h = None
        if cls == "delayed":
            relative = {r: parse_duration_h(s_.state, s_.attributes.get("unit_of_measurement") or "s")
                        for r in ("start_in", "finish_in") if (s_ := st(r)) is not None}
            if own and norm(split_key(own["key"])[0]) == norm(split_key(program)[0]):
                start_at, finish_at = sent["start_at"], sent["finish_at"]
                # the washer's finish time is exact: it was changed on the machine
                if not pending and ctl.delay == DELAY_FINISH_CLOCK and reported and abs(seconds_until(reported, finish_at)) > 900:
                    start_at, finish_at = later(reported, -hours), reported
            elif relative.get("start_in"):
                start_at = later(self._appl_since(st("start_in"), now), relative["start_in"])
                finish_at = later(start_at, hours)
            elif relative.get("finish_in"):
                finish_at = later(self._appl_since(st("finish_in"), now), relative["finish_in"])
                start_at = later(finish_at, -hours)
            else:
                finish_at = reported or (later(now, rest) if rest else None)
                start_at = later(finish_at, -hours) if finish_at else None
        elif cls == "running":
            finish_at = reported or (later(now, rest) if rest else None)
            if finish_at is None and in_run and hours:
                finish_at = later(now, hours - model.run_hours(now)) if model.run_start else None
            remaining_h = max(0.0, seconds_until(finish_at, now) / 3600) if finish_at else None
            if paused and model and model.pause_rest_h is not None:       # the time left stands still
                remaining_h = model.pause_rest_h
                finish_at = later(now, remaining_h)
        return {"state": raw, "state_class": cls, "machine_class": machine, "program": program,
                "program_name": model.label(program) if model else program, "start_at": start_at, "finish_at": finish_at,
                "remaining_h": remaining_h, "progress": num(st("progress")) if cls == "running" else None,
                "roles": dict(ctl.roles), "pending": pending, "paused": paused, "attention": attention,
                "offline": raw is None, "phase": phase.state if phase and cls == "running" else None,
                "expected_kwh": round(stats.kwh, 3) if stats else None,
                "expected_duration_h": round(stats.duration_h, 3) if stats else None,
                "learned": bool(stats and stats.runs),
                "source": ("manual" if stats and stats.manual else "learned" if stats and stats.runs else "default")}

    @staticmethod
    def _appl_since(st, now: datetime) -> datetime:
        """When a relative time was reported."""
        ts = getattr(st, "last_updated", None)
        return ts.astimezone(now.tzinfo) if ts is not None and ts <= now else now

    def _update_appliance_control(self, eid: str, ctl: Control, model: ApplianceModel, s_: dict, now: datetime) -> None:
        """Every cycle: did the machine take the start it was sent? Names and the first start button."""
        names = self._appl_names.get(ctl.platform)
        if names is None:
            self._appl_names[ctl.platform] = {}
            self.hass.async_create_task(self._async_appliance_names(ctl.platform))
        programs = self._appl_programs(ctl)
        if names and not model.labels:
            model.labels = {p: n for p in programs if (n := self._appl_name(ctl, "select", ctl.program_key, p))}
        if programs and model.adopted != programs:
            model.adopted = programs
            if model.adopt(programs):
                self.schedule_save()
        if model.buttons is None and programs:
            model.buttons = []
            sup = next((p for p in programs if norm(p).endswith("programsuper60")), None)
            if ctl.kind == DISHWASHER and ctl.delay and sup:
                model.buttons.append({"id": "super60-0600", "name": "Super 60 · done 06:00", "program": sup, "when": WHEN_FINISH,
                                      "time": "06:00"})
                if not model.stats(sup).runs and not model.stats(sup).manual:
                    model.set_manual(sup, None, SUPER_60_H)
            self.schedule_save()
        err = model.start_error
        if err and (s_["state_class"] in ("running", "delayed")
                    or (now - datetime.fromisoformat(err["ts"])).total_seconds() > ERROR_HOURS * 3600):
            model.start_error = None
            self.schedule_save()
        own = model.sent
        if not own or eid in self._appl_busy:
            return
        machine, age = s_["machine_class"], (now - datetime.fromisoformat(own["set_at"])).total_seconds()
        if machine == "delayed":
            if own.get("seen"):
                return
            own["seen"] = True
        elif machine == "running":
            model.sent = None
        elif own.get("seen"):
            if s_["offline"] and seconds_until(datetime.fromisoformat(own["finish_at"]), now) > 0:
                return
            model.sent = None           # cancelled on the machine, or done
        elif age >= ACCEPT_S:
            model.sent = None
            model.start_error = {"ts": now.isoformat(), "text": f"{own['name']} did not start: the machine did not answer the command "
                                                                f"at {own['set_at'][11:16]}. Look at the machine and try again."}
            _LOGGER.warning("Appliance %s: %s", self.device_entries[eid].title, model.start_error["text"])
        else:
            return
        self.schedule_save()

    # ------------------------------------------------------------------ what the card needs
    def appliance_control_view(self, eid: str, ctl: Control, s_: dict) -> dict[str, Any]:
        model = self.appliances.get(eid) or ApplianceModel(device_id=eid)
        cls = s_["state_class"]
        sel = self._appl_state(ctl, "selected_program") or self._appl_state(ctl, "active_program")
        dials = []
        for role, name in DIALS:
            ent = ctl.roles.get(role)
            st, options = self._appl_state(ctl, role), self._appl_options(ent)
            if ent and options and st is not None:
                dials.append({"key": role, "name": name, "entity": ent, "value": st.state,
                              "options": [[v, self._appl_choice_name(ctl, role, v)] for v in options]})
        toggles = []
        for ent, name, fld in ctl.toggles:
            st = self.hass.states.get(ent)
            usable = st is not None and st.state not in NO_STATE and st.attributes.get("course_supported") is not False
            if usable and (fld or ctl.platform == PLATFORM_LT or cls == "running"):
                toggles.append({"entity": ent, "name": name, "on": st.state == "on", "now": not fld and ctl.platform == PLATFORM_HC})
        notes = []
        for ent, name in ctl.notices:
            st = self.hass.states.get(ent)
            if st is not None and st.state in ("present", "confirmed", "on") and name not in notes:
                notes.append(name)
        phase = None
        if s_["phase"]:
            phase = self._appl_name(ctl, "sensor", "progress", s_["phase"]) or pretty_program(s_["phase"])
        door, remote, cost = self._appl_state(ctl, "door"), self._appl_state(ctl, "remote_start"), None
        st = model.stats(s_["program"])
        if cls == "delayed" and s_["start_at"]:
            cost = run_cost(s_["start_at"], st.duration_h, st.kwh, st.profile, self._appl_price_at)
        return {
            "kind": ctl.kind, "delay": bool(ctl.delay), "live_choices": ctl.platform == PLATFORM_LT or not self._appl_is_off(ctl),
            "programs": [[p, model.label(p)] for p in self._appl_programs(ctl)],
            "selected": sel.state if sel else None, "program_entity": ctl.roles["selected_program"],
            "dials": dials, "toggles": toggles, "needs": notes, "door": door.state if door else None,
            "remote": None if remote is None else f"{'Smart Control' if ctl.platform == PLATFORM_LT else 'remote start'} {remote.state}",
            "blocked": self._appl_blocked(ctl), "pending": s_["pending"], "paused": s_["paused"], "attention": s_["attention"],
            "offline": s_["offline"], "phase": phase, "busy": eid in self._appl_busy,
            "can": [c for c in ("stop", "pause", "resume") if self._appl_button(ctl, c)],
            "buttons": [{**b, "program_name": model.label(b["program"])} for b in model.buttons or []],
            "error": model.start_error["text"] if model.start_error else None,
            "kwh_known": bool(st.runs or st.manual) and not st.kwh_guess, "cost": None if cost is None else round(cost, 2),
            "run_kwh": round(sum(model.run_buckets), 2) if model.run_start and model.run_measured else None,
            "limiter": self._limiter_view(eid, ctl, model, s_),
        }

    def _appl_blocked(self, ctl: Control) -> str | None:
        """Why the machine would refuse a start now, and what to do about it."""
        if self._appl_state(ctl, "operation_state") is None:
            return "The machine does not answer. Check that it has power and is connected."
        what = {DISHWASHER: "dishwasher", "dryer": "dryer"}.get(ctl.kind, "washer")
        remote = self._appl_state(ctl, "remote_start")
        if ctl.platform == PLATFORM_LT:
            off = (st := self._appl_state(ctl, "power_state")) is not None and st.state == "off"
            if remote is not None and remote.state == "off":
                return f"Turn on the {what}, and then Smart Control on it." if off else f"Turn on Smart Control on the {what}."
            return f"Turn on the {what}." if off else None
        door = self._appl_state(ctl, "door")
        if door is not None and door.state == "open":
            return "Close the door."
        if remote is not None and remote.state == "off" and not self._appl_is_off(ctl):
            return f"Turn on remote start on the {what}."
        return None

    def _appl_is_off(self, ctl: Control) -> bool:
        st = self._appl_state(ctl, "power")
        return st is not None and st.state == "off"

    def _appl_button(self, ctl: Control, action: str) -> str | None:
        """The machine's button for stop / pause / resume, when it has one."""
        ent = ctl.roles.get("start" if action == "resume" and ctl.platform == PLATFORM_LT else action)
        st = self.hass.states.get(ent) if ent else None
        return ent if st is not None and st.state != "unavailable" else None

    # ------------------------------------------------------------------ when, and what it costs
    def _appl_price_at(self, t: datetime) -> float | None:
        ps = self.price_series
        if ps is None or not ps.timestamps:
            return None
        s = seconds_until(t, ps.timestamps[0])
        series, step = (ps.total_price_15m, 900) if ps.total_price_15m else (ps.total_price_72h, 3600)
        i = int(s // step)
        return float(series[i]) if 0 <= i < len(series) else None

    def _appl_awake(self, t: datetime) -> bool:
        """Is someone home and awake at ``t``? The house's schedule, the selector for the hours it covers, and the
        arrival when the house is empty."""
        if self.mode in (GridMode.AWAY, GridMode.ARRIVING) and (self.arrival_time is None or t < self.arrival_time):
            return False
        state = self.occupancy.state_at(t, self.is_workday)
        if self.occ_start is not None:
            i = int(seconds_until(t, self.occ_start) // 3600)
            hour = self.occ_hour_states[i] if 0 <= i < len(self.occ_hour_states) else set()
            if len(hour) == 1:
                state = next(iter(hour))
        return state in OCCUPIED_STATES

    def _appl_request(self, eid: str, data: dict[str, Any]) -> tuple[Control, ApplianceModel, dict[str, Any]]:
        """The request with the button's choices filled in and the program found. ValueError with a text for the user."""
        ctl = self.appliance_control(eid) if eid in self.device_entries else None
        if ctl is None:
            raise ValueError("Power Controller can only read this machine, not start it")
        model = self.appliances.setdefault(eid, ApplianceModel(device_id=eid))
        req = {k: v for k, v in data.items() if v is not None}
        if req.get("button"):
            saved = next((b for b in model.buttons or [] if req["button"] in (b["id"], b["name"])), None)
            if saved is None:
                raise ValueError(f"There is no start button called {req['button']}")
            req = {**{k: v for k, v in saved.items() if k not in ("id", "name")}, **req}
        programs = self._appl_programs(ctl)
        sel = self._appl_state(ctl, "selected_program") or self._appl_state(ctl, "active_program")
        wanted = req.get("program") or (sel.state if sel else None)
        if not wanted:
            raise ValueError("Choose a program")
        program = find_program(wanted, programs, model.label)
        if program is None:
            raise ValueError(f"The machine has no program called {wanted}")
        req["program"] = program
        req.setdefault("when", WHEN_NOW)
        if req["when"] not in WHENS:
            raise ValueError(f"Unknown start {req['when']}")
        req["options"] = self._appl_named_options(ctl, req.get("options") or {})
        return ctl, model, req

    def _appl_named_options(self, ctl: Control, options: dict[str, Any]) -> dict[str, Any]:
        """Options by role ('temperature') or entity id. Only what belongs to this machine is sent."""
        out: dict[str, Any] = {}
        for key, value in options.items():
            role = next((r for r, _n in DIALS if key in (r, ctl.roles.get(r)) and ctl.roles.get(r)), None)
            tog = next((e for e, n, _f in ctl.toggles if key in (e, n)), None)
            if role:
                known = self._appl_options(ctl.roles[role])
                value = str(value)
                hit = next((v for v in known if value in (v, self._appl_choice_name(ctl, role, v))), None)
                out[role] = hit or value
            elif tog:
                out[tog] = value is True or str(value).lower() in ("on", "true", "1")
            else:
                raise ValueError(f"The machine has no choice called {key}")
        return out

    def _appl_times(self, ctl: Control, model: ApplianceModel, req: dict[str, Any], now: datetime) -> dict[str, Any]:
        """Start, finish, energy and cost for a request. ValueError when it does not fit."""
        temp = self._appl_state(ctl, "temperature")
        key = program_key(req["program"], req["options"].get("temperature") or (temp.state if temp else None))
        st = model.stats(key)
        hours, when = st.duration_h, req["when"]
        if when != WHEN_NOW and not ctl.delay:
            raise ValueError("This machine cannot wait with the start")
        # the delay the machine can take: until the start, or until it is done
        limit = later(now, MAX_DELAY_H if ctl.delay == DELAY_START_S else MAX_DELAY_H - hours)
        if when == WHEN_CHEAPEST:
            latest = later(limit, hours)
            if req.get("done_by"):
                done_by = next_clock(now, req["done_by"], not_before=later(now, hours))
                latest = min(latest, done_by, key=lambda t: t.timestamp())
            awake = req.get("awake_only", True)
            start = cheapest_start(now, hours, st.kwh, st.profile, self._appl_price_at, latest,
                                   self._appl_awake if awake else lambda _t: True)
            if start is None:
                raise ValueError("No time fits" + (f" before {req['done_by']}" if req.get("done_by") else "") + (
                    " while someone is home and awake. Choose a later time, or turn off the rule." if awake
                    else ". Choose a later time." if req.get("done_by") else ": the prices are not known."))
        else:
            start = choose_start(when, now, hours, req.get("time"))
        if seconds_until(start, limit) > 0:
            raise ValueError("The machine can only wait 24 hours" + ("" if ctl.delay == DELAY_START_S else ", until it is done"))
        if seconds_until(start, now) < MIN_DELAY_S:
            start = now
        cost = run_cost(start, hours, st.kwh, st.profile, self._appl_price_at)
        cost_now = run_cost(now, hours, st.kwh, st.profile, self._appl_price_at)
        return {"key": key, "start_at": start, "finish_at": later(start, hours), "now": start == now, "hours": hours, "kwh": st.kwh,
                "kwh_known": bool(st.runs or st.manual) and not st.kwh_guess, "hours_known": bool(st.runs or st.manual),
                "cost": cost, "cost_now": cost_now}

    def appliance_preview(self, eid: str, data: dict[str, Any]) -> dict[str, Any]:
        """For the card: when would it run, and what does it cost? With the price of the next 24 hours."""
        now = self._local_now()
        ctl, model, req = self._appl_request(eid, data)
        hour0, bars = now.replace(minute=0, second=0, microsecond=0), []
        for i in range(24):
            t = later(hour0, i)
            q = [p for k in range(4) if (p := self._appl_price_at(later(t, k / 4 + 0.01))) is not None]
            bars.append({"t": t.isoformat(), "price": round(sum(q) / len(q), 4) if q else None, "awake": self._appl_awake(later(t, 0.5))})
        out: dict[str, Any] = {"bars": bars, "error": None}
        try:
            r = self._appl_times(ctl, model, req, now)
        except ValueError as err:
            st = model.stats(program_key(req["program"], req["options"].get("temperature")))
            return {**out, "error": str(err), "kwh": round(st.kwh, 2), "hours": round(st.duration_h, 3),
                    "kwh_known": bool(st.runs or st.manual) and not st.kwh_guess, "hours_known": bool(st.runs or st.manual)}
        rnd = lambda v: None if v is None else round(v, 2)  # noqa: E731
        return {**out, "start_at": r["start_at"].isoformat(), "finish_at": r["finish_at"].isoformat(), "now": r["now"],
                "kwh": rnd(r["kwh"]), "hours": round(r["hours"], 3), "kwh_known": r["kwh_known"], "hours_known": r["hours_known"],
                "cost": rnd(r["cost"]),
                "saving": rnd(r["cost_now"] - r["cost"]) if None not in (r["cost"], r["cost_now"]) else None}

    # ------------------------------------------------------------------ commands
    async def async_appliance_start(self, eid: str, data: dict[str, Any]) -> dict[str, Any]:
        """Start a program now or later. Raises ValueError with what the user can do about it."""
        ctl, model, req = self._appl_request(eid, data)
        now = self._local_now()
        status = self._control_status(eid, ctl, now)
        if status["state_class"] == "running":
            raise ValueError("The machine is running. Stop the program first.")
        if (why := self._appl_blocked(ctl)) is not None:
            raise ValueError(why)
        run = self._appl_times(ctl, model, req, now)
        if eid in self._appl_busy:
            raise ValueError("The machine is still being sent the last command. Wait a moment.")
        self._appl_busy.add(eid)
        name = model.label(run["key"])
        text = f"starts {name}" if run["now"] else f"sets {name} to run {run['start_at']:%H:%M}–{run['finish_at']:%H:%M}"
        try:
            model.start_error = None
            waiting = status["machine_class"] == "delayed"
            if ctl.platform == PLATFORM_HC:
                await self._hc_start(eid, ctl, req, run, text, waiting, status)
            else:
                await self._lt_start(eid, ctl, req, run, text, waiting)
            model.sent = {"program": req["program"], "key": run["key"], "name": name, "start_at": run["start_at"].isoformat(),
                          "finish_at": run["finish_at"].isoformat(), "set_at": now.isoformat(), "seen": False}
        finally:
            self._appl_busy.discard(eid)
            self.schedule_save()
        _LOGGER.info("Appliance %s: %s", self.device_entries[eid].title, text)
        await self.async_request_refresh()
        return run

    async def _appl_call(self, ctl: Control, domain: str, service: str, data: dict[str, Any], text: str, what: str) -> None:
        if not self.hass.services.has_service(domain, service):
            raise ValueError(f"The machine did not get {what}: its integration is not loaded in Home Assistant.")
        if not await self._safe_call(domain, service, data, blocking=True, text=text, log_entity=ctl.roles.get("operation_state")):
            why = str(self.last_call_error or "no reason given").strip().rstrip(".")
            raise ValueError(f"The machine did not accept {what}: {why}.")

    async def _appl_wait(self, cond, seconds: float) -> bool:
        for _ in range(int(seconds / POLL_S)):
            if cond():
                return True
            await asyncio.sleep(POLL_S)
        return bool(cond())

    async def _appl_cancel_waiting(self, eid: str, ctl: Control, text: str) -> None:
        stop = self._appl_button(ctl, "stop")
        if stop is None:
            raise ValueError("The machine is already waiting to start, and has no stop button to change it with. Change it on the machine.")
        await self._appl_call(ctl, "button", "press", {"entity_id": stop}, text, "the stop")
        self.appliances[eid].sent = None
        if not await self._appl_wait(lambda: self._control_status(eid, ctl, self._local_now())["machine_class"] not in ("delayed", "running"), 20):
            raise ValueError("The machine was asked to drop the waiting start, but it still waits. Look at the machine.")

    async def _hc_start(self, eid: str, ctl: Control, req: dict, run: dict, text: str, waiting: bool, status: dict) -> None:
        device = self.device_cfg(eid).get(CONF_APPLIANCE_DEVICE)
        fld = "b_s_h_common_option_" + ("start_in_relative" if ctl.delay == DELAY_START_S else "finish_in_relative")

        def delay() -> dict[str, int]:
            if run["now"]:
                return {}
            at = run["start_at"] if ctl.delay == DELAY_START_S else run["finish_at"]
            return {fld: int(max(MIN_DELAY_S, min(MAX_DELAY_H * 3600, seconds_until(at, self._local_now()))))}

        dropped = ""
        if waiting:
            same = norm(split_key(status["program"])[0]) == norm(req["program"])
            if same and not run["now"] and not req["options"]:       # only another time: change the waiting program
                if await self._safe_call("home_connect", "set_program_and_options",
                                         {"device_id": device, "affects_to": "active_program", **delay()}, blocking=True,
                                         text=text, log_entity=ctl.roles.get("operation_state")):
                    return
            await self._appl_cancel_waiting(eid, ctl, "drops the waiting start to set a new one")
            dropped = " The start that was waiting is cancelled."
        try:
            if self._appl_is_off(ctl):
                await self._safe_call("switch", "turn_on", {"entity_id": ctl.roles["power"]}, blocking=True, text="switched on to start a program")
                await self._appl_wait(lambda: not self._appl_is_off(ctl), 15)
                await self._appl_wait(lambda: self._appl_blocked(ctl) is None, 10)      # it tells about remote start a little later
            if (why := self._appl_blocked(ctl)) is not None:
                raise ValueError(why)
            data = {"device_id": device, "affects_to": "active_program", "program": req["program"], **delay()}
            fields = {ent: f for ent, _n, f in ctl.toggles}
            for key, value in req["options"].items():
                f = HC_DIAL_FIELDS.get(key) or fields.get(key)
                if f:
                    data[f] = value
            await self._appl_call(ctl, "home_connect", "set_program_and_options", data, text, "the start")
        except ValueError as err:
            raise ValueError(f"{err}{dropped}") from err

    async def _lt_start(self, eid: str, ctl: Control, req: dict, run: dict, text: str, waiting: bool) -> None:
        dropped = ""
        if waiting:
            await self._appl_cancel_waiting(eid, ctl, "drops the waiting start to set a new one")
            dropped = " The start that was waiting is cancelled."
        prep = "prepares the start"
        try:
            sel = ctl.roles["selected_program"]
            value = lambda ent: getattr(self.hass.states.get(ent), "state", None)  # noqa: E731
            if value(sel) != req["program"]:
                await self._appl_call(ctl, "select", "select_option", {"entity_id": sel, "option": req["program"]}, prep, "the program")
                if not await self._appl_wait(lambda: value(sel) == req["program"], 15):
                    raise ValueError("The machine did not change to the chosen program. Look at the machine and try again.")
                await asyncio.sleep(POLL_S)               # the program's own temperature, spin … follow right after
            for role, name in DIALS:
                want, ent = req["options"].get(role), ctl.roles.get(role)
                if want is None or ent is None or value(ent) == want:
                    continue
                if want not in self._appl_options(ent):
                    raise ValueError(f"{name} {self._appl_choice_name(ctl, role, want)} cannot be used with this program.")
                await self._appl_call(ctl, "select", "select_option", {"entity_id": ent, "option": want}, prep, f"the {name.lower()}")
            for ent, name, _f in ctl.toggles:
                want = req["options"].get(ent)
                if want is not None and value(ent) != ("on" if want else "off"):
                    await self._appl_call(ctl, "switch", "turn_on" if want else "turn_off", {"entity_id": ent}, prep, name.lower())
            if not run["now"]:
                # to the minute, and as the last thing before the start: it counts from the start
                await self._appl_call(ctl, "time", "set_value", {"entity_id": ctl.roles["finish_by"],
                                                                 "time": f"{run['finish_at']:%H:%M}:00"}, prep, "the finish time")
            elif (ent := ctl.roles.get("delay")) and (_float(value(ent)) or 0) > 0:
                await self._appl_call(ctl, "number", "set_value", {"entity_id": ent, "value": 0}, prep, "a start without delay")
            await self._appl_call(ctl, "button", "press", {"entity_id": ctl.roles["start"]}, text, "the start")
        except ValueError as err:
            raise ValueError(f"{err}{dropped}") from err

    async def async_appliance_command(self, eid: str, action: str) -> None:
        """stop (also a waiting start) | pause | resume."""
        ctl = self.appliance_control(eid) if eid in self.device_entries else None
        if ctl is None:
            raise ValueError("Power Controller can only read this machine, not control it")
        if action not in ("stop", "pause", "resume"):
            raise ValueError(f"Unknown action {action}")
        if eid in self._appl_busy:
            raise ValueError("The machine is still being sent the last command. Wait a moment.")
        ent = self._appl_button(ctl, action)
        if ent is None:
            raise ValueError(f"This machine has no {action} button in Home Assistant")
        waiting = self._control_status(eid, ctl, self._local_now())["state_class"] == "delayed"
        text = {"stop": "cancels the waiting start" if waiting else "stops the program", "pause": "pauses the program",
                "resume": "resumes the program"}[action]
        await self._appl_call(ctl, "button", "press", {"entity_id": ent}, text, f"the {action}")
        model = self.appliances.get(eid)
        if action == "stop" and model is not None:
            model.sent = model.start_error = None
            self.schedule_save()
        await self.async_request_refresh()

    async def async_appliance_button(self, eid: str, action: str, name: str, data: dict[str, Any] | None = None) -> None:
        """Save or delete one of the machine's start buttons."""
        ctl, model, req = self._appl_request(eid, data or {}) if action == "save" else (None, self.appliances.get(eid), {})
        if model is None:
            raise ValueError("Not a household appliance")
        name = str(name or "").strip()[:40]
        buttons = [b for b in model.buttons or [] if name not in (b["id"], b["name"])]
        if action == "delete":
            if len(buttons) == len(model.buttons or []):
                raise ValueError(f"There is no start button called {name}")
        elif action == "save":
            if not name:
                raise ValueError("Give the button a name")
            if len(buttons) >= 8:
                raise ValueError("A machine can have 8 start buttons. Delete one first.")
            keep = {k: req[k] for k in ("program", "when", "time", "done_by", "awake_only", "options") if req.get(k) not in (None, {}, "")}
            if req["when"] not in (WHEN_NOW, WHEN_CHEAPEST):
                choose_start(req["when"], self._local_now(), 1.0, req.get("time"))      # a time is needed
            used, n = {b["id"] for b in buttons}, 1
            while f"b{n}" in used:
                n += 1
            buttons.append({"id": f"b{n}", "name": name, **keep})
        else:
            raise ValueError(f"Unknown action {action}")
        model.buttons = buttons
        self.schedule_save()
        await self.async_request_refresh()


def _float(v) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None
